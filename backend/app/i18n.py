"""Languages the AI can speak, and switching between them mid-call.

Agora's /update API can't change the speech recognizer or the voice of a running agent, so a switch re-joins
the agent with the new language (about 2 s). Session state lives in MongoDB, so nothing is lost.
Voices checked against Murf's Falcon voice list (GET /v1/speech/voices) on 2026-11-18. Where one Murf voice
speaks several languages (Samar: English-India, Hindi, Arabic, Tamil, Telugu, Marathi, Kannada) we keep it,
so the customer hears the same person after the switch.
"""
import logging
import re

from .config import get_settings

log = logging.getLogger("i18n")

# code -> name (in English), native name, Agora ASR language, Murf voice, Murf locale
LANGS: dict[str, dict] = {
    "en": {"name": "English", "native": "English", "asr": "en-US", "voice": "", "locale": "en-US"},
    "en-IN": {"name": "English (India)", "native": "English (India)", "asr": "en-IN", "voice": "en-IN-samar", "locale": "en-IN"},
    "hi": {"name": "Hindi", "native": "हिन्दी", "asr": "hi-IN", "voice": "en-IN-samar", "locale": "hi-IN"},
    "ar": {"name": "Arabic", "native": "العربية", "asr": "ar-AE", "voice": "en-IN-samar", "locale": "ar-XA"},
    "ta": {"name": "Tamil", "native": "தமிழ்", "asr": "ta-IN", "voice": "en-IN-samar", "locale": "ta-IN"},
    "te": {"name": "Telugu", "native": "తెలుగు", "asr": "te-IN", "voice": "en-IN-samar", "locale": "te-IN"},
    "mr": {"name": "Marathi", "native": "मराठी", "asr": "mr-IN", "voice": "en-IN-samar", "locale": "mr-IN"},
    "kn": {"name": "Kannada", "native": "ಕನ್ನಡ", "asr": "kn-IN", "voice": "en-IN-samar", "locale": "kn-IN"},
    "bn": {"name": "Bengali", "native": "বাংলা", "asr": "bn-IN", "voice": "bn-IN-arnab", "locale": "bn-IN"},
    "es": {"name": "Spanish", "native": "Español", "asr": "es-ES", "voice": "es-MX-carlos", "locale": "es-MX"},
    "fr": {"name": "French", "native": "Français", "asr": "fr-FR", "voice": "es-MX-carlos", "locale": "fr-FR"},
    "de": {"name": "German", "native": "Deutsch", "asr": "de-DE", "voice": "es-MX-carlos", "locale": "de-DE"},
    "it": {"name": "Italian", "native": "Italiano", "asr": "it-IT", "voice": "es-MX-carlos", "locale": "it-IT"},
    "pt": {"name": "Portuguese", "native": "Português", "asr": "pt-BR", "voice": "pt-BR-heitor", "locale": "pt-BR"},
    "ja": {"name": "Japanese", "native": "日本語", "asr": "ja-JP", "voice": "ja-JP-denki", "locale": "ja-JP"},
    "ko": {"name": "Korean", "native": "한국어", "asr": "ko-KR", "voice": "ko-KR-hwan", "locale": "ko-KR"},
    "zh": {"name": "Chinese", "native": "中文", "asr": "zh-CN", "voice": "zh-CN-tao", "locale": "zh-CN"},
}

_ALIASES = {l["name"].lower(): c for c, l in LANGS.items()} | {
    "hindi": "hi", "arabic": "ar", "spanish": "es", "french": "fr", "german": "de", "tamil": "ta", "telugu": "te",
    "marathi": "mr", "kannada": "kn", "bengali": "bn", "bangla": "bn", "portuguese": "pt", "japanese": "ja",
    "korean": "ko", "chinese": "zh", "mandarin": "zh", "italian": "it", "english": "en",
}


def resolve(code_or_name: str) -> str | None:
    """'hi', 'hi-IN', 'Hindi', 'हिन्दी' -> 'hi'."""
    s = (code_or_name or "").strip()
    if s in LANGS:
        return s
    low = s.lower()
    if low in _ALIASES:
        return _ALIASES[low]
    for c, l in LANGS.items():
        if low in (l["asr"].lower(), l["locale"].lower(), l["native"].lower()):
            return c
    base = low.split("-")[0]
    return base if base in LANGS else None


def lang(code: str | None) -> dict:
    return LANGS.get(code or "en") or LANGS["en"]


def asr_language(code: str | None) -> str:
    """What Agora ARES listens for. Non-English sessions ALSO recognise English (ARES accepts a comma-separated list,
    docs: ai/models/asr/ares.md), so a customer who answers in English isn't met with silence."""
    l = lang(code)
    if is_english(code):
        return l["asr"]
    english = "en-IN" if l["asr"].endswith("-IN") else "en-US"
    return f"{l['asr']},{english}"


def tts_params(code: str | None) -> dict:
    l = lang(code)
    return {"voiceId": l["voice"] or get_settings().murf_voice_id, "locale": l["locale"]}


def is_english(code: str | None) -> bool:
    return (code or "en") in ("en", "en-IN")


# ---- translation of fixed lines (nags, "wait, I'll test it", ...) the AI speaks without the model ----

_cache: dict[tuple[str, str], str] = {}


async def translate(text: str, code: str | None) -> str:
    """Translate a short spoken line. English and failures pass through unchanged (never block speech)."""
    if not text or is_english(code) or not get_settings().anthropic_api_key:
        return text
    key = (code or "en", text)
    if key in _cache:
        return _cache[key]
    from .agents.llm import client  # local import: avoid cycle
    try:
        msg = await client().messages.create(
            model=get_settings().claude_model, max_tokens=400, output_config={"effort": "low"},
            system="Translate the user's text for a friendly spoken voice assistant. Keep product button names "
                   "(like 'Save changes', 'Settings') in English inside quotes. Reply with the translation only.",
            messages=[{"role": "user", "content": f"Target language: {lang(code)['name']}\n\n{text}"}])
        out = "".join(b.text for b in msg.content if b.type == "text").strip()
        if out:
            _cache[key] = out
            return out
    except Exception as e:
        log.warning("translate failed: %s", e)
    return text


_SWITCH = re.compile(
    r"\b(?:speak|talk|switch(?:\s+to)?|change(?:\s+(?:the\s+)?language)?\s+to|in|use)\s+([A-Za-z]+)\b", re.I)


# Language names as people say them in their own language/script ("इंग्लिश मध्ये बोला", "انجليزي من فضلك").
_NATIVE = {
    "इंग्लिश": "en", "इंग्रजी": "en", "अंग्रेजी": "en", "अंग्रेज़ी": "en", "ইংরেজি": "en", "ஆங்கிலம்": "en",
    "ఇంగ్లీష్": "en", "ಇಂಗ್ಲಿಷ್": "en", "انجليزي": "en", "الإنجليزية": "en", "الانجليزية": "en", "inglés": "en",
    "anglais": "en", "englisch": "en",
    "हिंदी": "hi", "हिन्दी": "hi", "मराठी": "mr", "தமிழ்": "ta", "తెలుగు": "te", "ಕನ್ನಡ": "kn", "বাংলা": "bn",
    "عربي": "ar", "العربية": "ar", "عربية": "ar", "español": "es", "français": "fr", "deutsch": "de",
}


def requested_language(utterance: str, current: str | None = None) -> str | None:
    """'Can you speak Hindi?' / 'switch to Arabic' / 'इंग्लिश मध्ये बोला' -> 'hi' / 'ar' / 'en'.
    Only explicit language names; a native-script name counts in a short sentence that names another language."""
    text = utterance or ""
    for m in _SWITCH.finditer(text):
        code = _ALIASES.get(m.group(1).lower())
        if code:
            return code
    if len(text.split()) <= 8:
        low = text.lower()
        for word, code in _NATIVE.items():
            if word in low and code != (current or "en").split("-")[0]:
                return code
    return None
