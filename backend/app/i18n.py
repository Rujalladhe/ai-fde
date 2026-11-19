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
    if l["asr"].endswith("-IN"):
        # Indian languages: also Hindi and Indian English, so a customer switching language mid-call is understood
        extra = [x for x in ("hi-IN", "en-IN") if x != l["asr"]]
        return ",".join([l["asr"], *extra])
    return f"{l['asr']},en-US"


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
    from pydantic import BaseModel

    from .agents.llm import client  # local import: avoid cycle

    class Spoken(BaseModel):
        translation: str

    try:
        # Structured output: only the translated words can come back (never the instructions).
        msg = await client().messages.parse(
            model=get_settings().claude_model, max_tokens=600, output_config={"effort": "low"}, output_format=Spoken,
            system="You translate one line that a friendly voice assistant will say out loud. Translate the text inside "
                   "<line> into the target language, naturally and warmly. Keep product button and field names "
                   "(like \"Settings\", \"Save changes\") in English inside quotes. Put only the translated line in "
                   "`translation`.",
            messages=[{"role": "user", "content": f"Target language: {lang(code)['name']}\n<line>{text}</line>"}])
        out = (msg.parsed_output.translation if msg.parsed_output else "").strip()
        if out and msg.stop_reason != "refusal":
            _cache[key] = out
            return out
    except Exception as e:
        log.warning("translate failed: %s", e)
    return text


_SWITCH = re.compile(
    r"\b(?:(?:speak|talk|switch(?:\s+to)?|change(?:\s+(?:the\s+)?language)?\s+to|use)(?:\s+in)?|in)\s+([A-Za-z]+)\b",
    re.I)
# Someone else as the subject just before "speak/in <language>": a report ("my customers speak Hindi", "what they say
# in Hindi", "the bot can't talk in Hindi", "it only speaks English"), not a request for the AI to speak it.
_ABOUT_OTHERS = re.compile(r"\b(they|customers?|users?|callers?|people|he|she|bots?|agents?|everyone|clients?|"
                           r"it (?:can|can't|cannot|does|doesn't|only|also|should|will|won't|just))\b", re.I)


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
        # "my customers speak Hindi", "what they say in Hindi", "the bot can't talk in Hindi": that's ABOUT a
        # language (someone else speaks it), not a request for the AI to speak it.
        before = " ".join(re.findall(r"[\w']+", text[:m.start()])[-4:])
        if code and not _ABOUT_OTHERS.search(before):
            return code
    if len(text.split()) <= 8:
        low = text.lower()
        for word, code in _NATIVE.items():
            if word in low and code != (current or "en").split("-")[0]:
                return code
    return None


# ---------------- which language is the customer speaking? (to OFFER a switch, never to switch silently) ----------------

_SCRIPTS = [  # (first, last, code or script name)
    (0x0900, 0x097F, "deva"), (0x0600, 0x06FF, "ar"), (0x0B80, 0x0BFF, "ta"), (0x0C00, 0x0C7F, "te"),
    (0x0C80, 0x0CFF, "kn"), (0x0980, 0x09FF, "bn"), (0xAC00, 0xD7AF, "ko"), (0x3040, 0x30FF, "ja"), (0x4E00, 0x9FFF, "zh"),
]
# Hindi and Marathi share the Devanagari script: tell them apart by their everyday words.
_HI_WORDS = {"है", "हैं", "नहीं", "मुझे", "मेरा", "मेरे", "मेरी", "क्या", "कैसे", "आप", "में", "और", "चाहिए", "करो", "कीजिए",
             "हो", "रहा", "रही", "रहे", "था", "थी", "हूँ", "हूं", "यह", "वह", "को", "से", "का", "की", "के", "पर", "बताइए", "हाँ"}
_MR_WORDS = {"आहे", "आहेत", "नाही", "मला", "माझा", "माझे", "माझी", "काय", "कसं", "कसे", "तुम्ही", "मध्ये", "आणि", "पाहिजे",
             "करा", "झालं", "झाले", "होत", "नाहीत", "हे", "ते", "ला", "ची", "चा", "चे", "वर", "सांगा", "होय", "आम्ही"}
_HI_LATIN = {"hai", "hain", "nahi", "nahin", "mujhe", "mera", "mere", "kya", "kaise", "aap", "kijiye", "karo", "chahiye",
             "raha", "rahe", "rahi", "hoon", "haan", "bataiye", "matlab", "accha"}
_LATIN_STOP = {
    "en": {"the", "is", "are", "my", "i", "you", "not", "what", "how", "and", "to", "it", "can", "please", "where"},
    "es": {"el", "la", "los", "es", "mi", "no", "que", "cómo", "por", "favor", "está", "y", "de", "puedo"},
    "fr": {"le", "la", "les", "est", "mon", "ne", "pas", "que", "comment", "je", "vous", "et", "de", "merci"},
    "de": {"der", "die", "das", "ist", "mein", "nicht", "was", "wie", "ich", "sie", "und", "zu", "bitte"},
    "pt": {"o", "a", "os", "é", "meu", "não", "que", "como", "eu", "você", "e", "de", "por", "favor"},
    "it": {"il", "lo", "la", "è", "mio", "non", "che", "come", "io", "lei", "e", "di", "per", "favore"},
}


def detect_language(text: str) -> str | None:
    """Best guess of the language of one utterance, or None when it's too short or mixed to tell."""
    t = (text or "").strip()
    if not t:
        return None
    counts: dict[str, int] = {}
    latin = 0
    for ch in t:
        o = ord(ch)
        if ch.isascii() and ch.isalpha() or 0xC0 <= o <= 0x24F:
            latin += 1
            continue
        for lo, hi, name in _SCRIPTS:
            if lo <= o <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
    letters = latin + sum(counts.values())
    if letters < 6:
        return None
    top = max(counts, key=counts.get) if counts else None
    if top and counts[top] >= letters * 0.6:
        if top in ("ja", "zh"):
            return "ja" if counts.get("ja") else "zh"
        if top != "deva":
            return top
        words = set(re.findall(r"[ऀ-ॿ]+", t))
        hi, mr = len(words & _HI_WORDS), len(words & _MR_WORDS)
        if hi > mr:
            return "hi"
        if mr > hi:
            return "mr"
        return None                      # Devanagari, but can't tell Hindi from Marathi
    if latin >= letters * 0.8:
        words = re.findall(r"[a-zà-ÿ']+", t.lower())
        if len(words) < 3:
            return None
        if len(set(words) & _HI_LATIN) >= 2:
            return "hi"                  # Hindi written in Latin letters ("mujhe samajh nahi aa raha")
        scores = {code: len(set(words) & stop) for code, stop in _LATIN_STOP.items()}
        best = max(scores, key=scores.get)
        return best if scores[best] >= 2 else None
    return None


_YES = re.compile(r"\b(yes|yeah|yep|sure|ok(ay)?|please|haan?|ha|ji|sí|si|oui|ja|sim)\b|हाँ|हां|हो\b|होय|जी|ہاں|نعم|ஆம்|అవును|ಹೌದು|হ্যাঁ", re.I)
_NO = re.compile(r"\b(no|nope|nahi|nahin|nako|non|nein|não)\b|नहीं|नही|नाही|नको|لا|இல்லை|కాదు|ಇಲ್ಲ|না", re.I)


def offer_reply(text: str, offered: str, current: str) -> str | None:
    """The customer's answer to "continue in <offered>?": 'switch', 'stay', or None (not an answer)."""
    t = text or ""
    names = lambda code: {code, LANGS[code]["name"].lower(), LANGS[code]["native"].lower()} | \
        {w for w, c in _NATIVE.items() if c == code} | {a for a, c in _ALIASES.items() if c == code}
    low = t.lower()
    said_offered = any(n and n in low for n in names(offered) if len(n) > 2)
    said_current = any(n and n in low for n in names(current.split("-")[0] if current else "en") if len(n) > 2)
    if said_offered and not said_current:
        return "switch"
    if said_current and not said_offered:
        return "stay"
    if _NO.search(t):
        return "stay"
    if _YES.search(t):
        return "switch"
    return None
