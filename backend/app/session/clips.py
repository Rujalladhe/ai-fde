"""Instant reactions: short Murf clips the meeting page plays itself, ~0.1 s after the customer does something.

A spoken line through Agora takes about a second to be heard (the speak API, Murf, the call). A person reacts faster:
"Yes, that's it!" while you're still clicking. So when the AI joins, these few lines are made once with the AI's own
Murf voice and language; the meeting page loads them, and plays one the moment it's told to (WebSocket, no Agora on
the way). The next instruction then follows through Agora as usual. Same voice, so it sounds like one person.

No Murf key, the setting off, or no meeting page connected -> play() returns 0 and the caller speaks the words instead.
"""
import logging

from .. import i18n
from ..config import get_settings
from ..ws import hub
from . import state

log = logging.getLogger("clips")

# Hindi lines are in Devanagari (Murf's hi-IN voices read it naturally) and avoid gendered verbs.
PHRASES: dict[str, dict[str, str]] = {
    "ok": {"en": "Yes, that's it!", "hi": "हाँ, बिल्कुल सही!"},
    "wrong": {"en": "Oops, not that one.", "hi": "अरे, वो वाला नहीं।"},
    "done": {"en": "Perfect!", "hi": "बहुत बढ़िया!"},
    "wait": {"en": "Sure, take your time.", "hi": "जी, आराम से।"},
    "look": {"en": "Look at the red circle.", "hi": "ये लाल गोला देखिए।"},
    "hover": {"en": "Yes, that one. Click it.", "hi": "हाँ, वही। उस पर क्लिक कीजिए।"},
}

_ready: dict[str, dict[str, dict]] = {}     # sid -> key -> {"url", "secs", "text", "lang"}


async def phrase(sid: str, key: str, lang: str | None = None) -> str:
    """The words of a clip in the session's language (Hindi from the table, others translated once and cached)."""
    if lang is None:
        sess = await state.get_session(sid)
        lang = (sess or {}).get("language") or "en"
    table = PHRASES.get(key, {})
    if i18n.is_english(lang):
        return table.get("en", "")
    base = lang.split("-")[0]
    if base in table:
        return table[base]
    return await i18n.translate(table.get("en", ""), lang)


def enabled() -> bool:
    s = get_settings()
    return bool(s.instant_clips and s.murf_api_key)


async def prepare(sid: str) -> dict:
    """Make the clips for this session's language and voice (called when the AI joins or changes language)."""
    if not enabled():
        return {}
    from ..integrations import murf  # local import: keeps this module light
    sess = await state.get_session(sid)
    if not sess:
        return {}
    lang = sess.get("language") or "en"
    tts = i18n.tts_params(lang)
    out: dict[str, dict] = {}
    for key in PHRASES:
        text = await phrase(sid, key, lang)
        if not text:
            continue
        try:
            k, secs = await murf.sample(tts["voiceId"], tts["locale"], text, rate=get_settings().murf_rate)
        except Exception as e:  # a clip we can't make is just spoken through Agora instead
            log.warning("clip %s for %s failed: %s", key, sid, e)
            continue
        out[key] = {"url": f"/api/sessions/{sid}/voice-sample/{k}", "secs": secs, "text": text, "lang": lang}
    if out:
        _ready[sid] = out
        await hub.publish(sid, "clips", {k: v["url"] for k, v in out.items()})
        await state.add_event(sid, "voice", f"Instant reactions ready ({len(out)} Murf clips, {i18n.lang(lang)['name']})")
    return out


def urls(sid: str) -> dict[str, str]:
    return {k: v["url"] for k, v in (_ready.get(sid) or {}).items()}


async def play(sid: str, key: str) -> float:
    """Play a clip on the meeting page now. Returns its length in seconds, or 0 if it can't be played (then the
    caller says the words through Agora). The clip's words go into the transcript like anything the AI says."""
    clip = (_ready.get(sid) or {}).get(key)
    if not clip or hub.count(sid, "page") == 0:
        return 0.0
    sess = await state.get_session(sid)
    if not sess or state.listening(sess) or (sess.get("language") or "en") != clip["lang"]:
        return 0.0
    import time
    await hub.publish(sid, "clip", {"key": key, "url": clip["url"], "secs": clip["secs"], "ts": time.time()})
    await state.add_transcript(sid, "ai", clip["text"])
    return float(clip["secs"])


def forget(sid: str) -> None:
    _ready.pop(sid, None)
