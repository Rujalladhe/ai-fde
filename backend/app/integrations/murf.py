"""Murf voices: which voices work in a live Agora call, and which languages each one speaks.

Checked against Murf's API on 2026-11-19 (GET /v1/speech/voices and POST /v1/speech/stream):
- Agora streams speech from Murf FALCON. FALCON and Gen2 (studio) have SEPARATE voice catalogs: about 50 Gen2 voices
  are not on FALCON, and a Gen2-only voice in a stream fails with 400 "not supported for the selected model". Murf's
  voice library shows both tabs side by side, so it's an easy voice to copy by mistake. The bot then goes silent.
- The same voice can speak different languages on each model (en-IN-aarav: FALCON hi-IN + en-IN, Gen2 en-IN only).
- Murf does NOT reject a locale the voice can't speak (en-US-matthew + hi-IN -> 200): you get American English
  reading Hindi, with no error anywhere. That's why we check it ourselves.
- hi-LATN is Hinglish (Hindi written in English letters); Samar and Pooja speak it on FALCON.
"""
import hashlib
import logging
import time

import httpx

from ..config import get_settings

log = logging.getLogger("murf")
VOICES_URL = "https://api.murf.ai/v1/speech/voices"
STREAM_URL = "https://global.api.murf.ai/v1/speech/stream"
HINDI = ("hi-IN", "hi-LATN")
PREFERRED_HINDI = ("en-IN-samar", "en-IN-pooja")      # speak Hindi AND Hinglish AND Indian English on FALCON
CACHE_S = 3600
SAMPLE_RATE = 24000                                     # WAV, mono, 16-bit -> 48000 bytes per second

LANG_NAMES = {
    "en-US": "American English", "en-UK": "British English", "en-IN": "Indian English", "en-AU": "Australian English",
    "hi-IN": "Hindi", "hi-LATN": "Hinglish", "mr-IN": "Marathi", "ta-IN": "Tamil", "te-IN": "Telugu",
    "kn-IN": "Kannada", "bn-IN": "Bengali", "gu-IN": "Gujarati", "ar-XA": "Arabic", "es-ES": "Spanish",
    "es-MX": "Spanish", "fr-FR": "French", "de-DE": "German",
}

_cache: dict[str, tuple[float, dict]] = {}
_samples: dict[str, tuple[bytes, float, str]] = {}       # key -> (wav, seconds, label)


def lang_name(code: str) -> str:
    return LANG_NAMES.get(code or "", code or "?")


def _langs(codes: list[str]) -> str:
    names = list(dict.fromkeys(lang_name(c) for c in codes))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


async def voices(model: str = "FALCON") -> dict[str, dict]:
    """voiceId (lowercase) -> {voiceId, name, locale, locales}. Cached for an hour; {} without a key or on error."""
    hit = _cache.get(model)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1]
    key = get_settings().murf_api_key
    if not key:
        return {}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(VOICES_URL, headers={"api-key": key}, params={"model": model})
        r.raise_for_status()
        rows = r.json()
    except Exception as e:  # a voice check must never break the call
        log.warning("Murf voices (%s) failed: %s", model, e)
        return hit[1] if hit else {}
    out = {}
    for v in rows if isinstance(rows, list) else []:
        vid = str(v.get("voiceId") or "").strip()
        if not vid:
            continue
        locs = [l for l in (v.get("supportedLocales") or {}) if l] or [v.get("locale")]
        out[vid.lower()] = {"voiceId": vid, "name": str(v.get("displayName") or vid).split(" (")[0],
                            "locale": v.get("locale"), "locales": [l for l in locs if l]}
    _cache[model] = (time.time(), out)
    return out


def resolve(catalog: dict[str, dict], voice: str) -> dict | None:
    """A voice by id ('en-US-matthew') or by actor name ('Matthew', Agora's default), as Murf accepts both."""
    v = (voice or "").strip().lower()
    if not v:
        return None
    if v in catalog:
        return catalog[v]
    named = [x for k, x in catalog.items() if k.split("-")[-1] == v or x["name"].lower() == v]
    return sorted(named, key=lambda x: x["voiceId"])[0] if named else None


async def hindi_voices() -> list[dict]:
    """FALCON voices that speak Hindi and Hinglish (best first)."""
    fal = await voices("FALCON")
    good = [v for v in fal.values() if all(l in v["locales"] for l in HINDI)]
    good.sort(key=lambda v: (v["voiceId"] not in PREFERRED_HINDI, PREFERRED_HINDI.index(v["voiceId"])
                             if v["voiceId"] in PREFERRED_HINDI else 0, v["voiceId"]))
    return [{"voiceId": v["voiceId"], "name": v["name"], "speaks": _langs(v["locales"])} for v in good[:4]]


async def check(voice: str, locale: str, want: tuple[str, ...] = HINDI) -> dict:
    """Will this voice + locale work in a live Agora call, in the wanted language? Returns ok, problem, say."""
    res: dict = {"voice": voice, "locale": locale, "ok": False, "problem": "", "say": ""}
    fal = await voices("FALCON")
    if not fal:
        res.update(problem="unchecked", say="I couldn't reach Murf to check that voice.")
        return res
    v = resolve(fal, voice)
    if not v:
        g = resolve(await voices("GEN2"), voice)
        sug = await hindi_voices()
        alt = f" For Hindi, {sug[0]['name']} ({sug[0]['voiceId']}) works." if sug else ""
        if g:
            res.update(problem="gen2_only", say=(
                f"{voice} is a Gen2 studio voice. Agora streams speech from Murf FALCON, and that voice isn't in the "
                f"FALCON catalog, so the bot would go silent. Pick one from the Streaming Voices FALCON tab.{alt}"))
        else:
            res.update(problem="unknown_voice", say=(
                f"Murf doesn't have a voice called {voice}. Copy the voice ID from Murf's voice library.{alt}"))
        res["suggest"] = sug
        return res
    res.update(voiceId=v["voiceId"], name=v["name"], speaks=v["locales"])
    if want and any(l in v["locales"] for l in want):
        if locale not in want:
            res.update(problem="locale_not_hindi", say=(
                f"{v['name']} can speak Hindi, but the locale is still {locale or 'empty'}, so it speaks "
                f"{lang_name(locale) if locale else 'its default language'}. Set Locale to hi-IN, or hi-LATN if your "
                "bot writes Hinglish in English letters."))
            return res
    elif want:
        sug = await hindi_voices()
        alt = f" {sug[0]['name']}, {sug[0]['voiceId']}, speaks Hindi and Hinglish." if sug else ""
        if locale and locale not in v["locales"]:
            res.update(problem="locale_unsupported", suggest=sug, say=(
                f"{v['name']} only speaks {_langs(v['locales'])}. Murf won't show an error for {lang_name(locale)}, "
                f"it just reads it in a {lang_name(v['locale'])} accent.{alt}"))
        else:
            res.update(problem="no_hindi", suggest=sug, say=(
                f"{v['name']} only speaks {_langs(v['locales'])}, so Hindi replies come out in a "
                f"{lang_name(v['locale'])} accent.{alt}"))
        return res
    elif locale and locale not in v["locales"]:
        res.update(problem="locale_unsupported", say=f"{v['name']} doesn't speak {lang_name(locale)}.")
        return res
    res.update(ok=True, say=f"{v['name']} on Murf FALCON speaks {lang_name(locale)}. That works in a live call.")
    return res


async def sample(voice: str, locale: str, text: str, rate: int = 0) -> tuple[str, float]:
    """Speak `text` with this voice (Murf FALCON, like the live call). Returns (key, seconds); the WAV is in memory.
    rate: Murf's speed (-50..50), the same as the live voice so instant clips sound like it."""
    key = hashlib.sha1(f"{voice}|{locale}|{text}|{rate}".encode()).hexdigest()[:16]
    if key in _samples:
        return key, _samples[key][1]
    body = {"text": text, "voiceId": voice, "locale": locale, "model": "FALCON",
            "format": "WAV", "sampleRate": SAMPLE_RATE, "channelType": "MONO"}
    if rate:
        body["rate"] = rate
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(STREAM_URL, headers={"api-key": get_settings().murf_api_key}, json=body)
    if r.status_code != 200 or "json" in r.headers.get("content-type", ""):
        raise RuntimeError(f"Murf {r.status_code}: {r.text[:200]}")
    wav = r.content
    secs = max(0.5, (len(wav) - 44) / (SAMPLE_RATE * 2))
    _samples[key] = (wav, secs, f"{voice} ({lang_name(locale)})")
    return key, secs


def get_sample(key: str) -> bytes | None:
    hit = _samples.get(key)
    return hit[0] if hit else None
