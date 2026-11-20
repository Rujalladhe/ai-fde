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
# A right move gets a short, varied reaction like a person's ("Hmm, nice." / "Oh yeah."), never the same one twice
# in a row (Rujal, 2026-11-20: "don't always say 'that's it, that's it'"). "ok" picks one of these.
ACKS: dict[str, list[str]] = {
    "en": ["Hmm, nice.", "Oh yeah.", "Great.", "Okay, good.", "Nice."],
    "hi": ["हम्म, बढ़िया।", "हाँ, सही।", "बढ़िया।", "अच्छा, ठीक है।", "हाँ, बिल्कुल।"],
}
ACK_GAP_S = 5.0          # a reaction within this long of the last one is skipped: straight to what's next

PHRASES: dict[str, dict[str, str]] = {
    **{f"ok{i}": {"en": en, "hi": hi} for i, (en, hi) in enumerate(zip(ACKS["en"], ACKS["hi"]))},
    "wrong": {"en": "Oops, not that one.", "hi": "अरे, वो वाला नहीं।"},
    "done": {"en": "Perfect!", "hi": "बहुत बढ़िया!"},
    "wait": {"en": "Sure, take your time.", "hi": "जी, आराम से।"},
    "look": {"en": "Look at the red circle.", "hi": "ये लाल गोला देखिए।"},
    "hover": {"en": "Yes, that one. Click it.", "hi": "हाँ, वही। उस पर क्लिक कीजिए।"},
}

_ready: dict[str, dict[str, dict]] = {}     # sid -> key -> {"url", "secs", "text", "lang"}
_ack: dict[str, int] = {}                   # sid -> index of the reaction to use next
_ack_at: dict[str, float] = {}              # sid -> when the last reaction was heard


def ack_key(sid: str) -> str:
    return f"ok{_ack.get(sid, 0)}"


def ack_en(sid: str) -> str:
    """The next reaction, in English (for lines that are translated as a whole)."""
    return ACKS["en"][_ack.get(sid, 0)]


def used_ack(sid: str) -> None:
    """A reaction was heard: the next one is a different word, and none for a moment (ack_due)."""
    import random
    import time
    cur = _ack.get(sid, 0)
    _ack[sid] = random.choice([i for i in range(len(ACKS["en"])) if i != cur])
    _ack_at[sid] = time.time()


def ack_due(sid: str) -> bool:
    """False right after a reaction: a second "nice" a few seconds later sounds robotic, go straight on instead."""
    import time
    return time.time() - _ack_at.get(sid, 0) >= ACK_GAP_S


def is_ack(text: str) -> bool:
    t = " ".join((text or "").split())
    return any(t == a for lang in ACKS.values() for a in lang) or t in {p["en"] for p in PHRASES.values()}


async def phrase(sid: str, key: str, lang: str | None = None) -> str:
    """The words of a clip in the session's language (Hindi from the table, others translated once and cached).
    "ok" is the next varied reaction (ack_key)."""
    if key == "ok":
        key = ack_key(sid)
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
            async with _lock():                     # one Murf request at a time (the live voice comes first)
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


# ---------------- whole lines prepared in advance ----------------
# While the customer works on a step, the line the AI will most likely say next ("Correct! Now click Models.") is
# made with Murf already. When it's time, the meeting page plays it at once instead of Agora speaking it (~1 s).
# One Murf request at a time, so the AI's live voice (Agora streams from Murf too) never waits for these.
_lines: dict[str, dict[str, dict]] = {}       # sid -> text -> {"url", "secs", "lang"}
_making: set[tuple[str, str]] = set()
_murf_lock = None
MAX_LINES = 40


def _lock():
    global _murf_lock
    import asyncio
    if _murf_lock is None:
        _murf_lock = asyncio.Semaphore(1)
    return _murf_lock


def _key(text: str) -> str:
    return " ".join((text or "").split())


async def warm(sid: str, text: str) -> None:
    """Make `text` (final words, already in the session's language) ready to play instantly. Safe to call often."""
    k = _key(text)
    if not enabled() or not k or k in (_lines.get(sid) or {}) or (sid, k) in _making or len(k) > 400:
        return
    sess = await state.get_session(sid)
    if not sess:
        return
    lang = sess.get("language") or "en"
    tts = i18n.tts_params(lang)
    _making.add((sid, k))
    try:
        from ..integrations import murf  # local import: keeps this module light
        async with _lock():
            mk, secs = await murf.sample(tts["voiceId"], tts["locale"], k, rate=get_settings().murf_rate)
        lines = _lines.setdefault(sid, {})
        if len(lines) >= MAX_LINES:
            lines.pop(next(iter(lines)))
        lines[k] = {"url": f"/api/sessions/{sid}/voice-sample/{mk}", "secs": secs, "lang": lang}
        await hub.publish(sid, "clips", {k[:40]: lines[k]["url"]})        # the page loads it now
    except Exception as e:  # not ready = spoken through Agora as before
        log.info("could not prepare a line for %s: %s", sid, e)
    finally:
        _making.discard((sid, k))


def ready(sid: str, text: str) -> bool:
    return _key(text) in (_lines.get(sid) or {})


async def play_line(sid: str, text: str) -> float:
    """Play a prepared line on the meeting page now. Returns its length, or 0 (not ready: say it through Agora)."""
    line = (_lines.get(sid) or {}).get(_key(text))
    if not line or hub.count(sid, "page") == 0:
        return 0.0
    sess = await state.get_session(sid)
    if not sess or state.listening(sess) or (sess.get("language") or "en") != line["lang"]:
        return 0.0
    import time
    from . import talk  # local import: avoid cycle
    await hub.publish(sid, "clip", {"key": "line", "url": line["url"], "secs": line["secs"], "ts": time.time()})
    talk.get(sid).clip_until = time.time() + line["secs"] + 0.2
    return float(line["secs"])


async def play(sid: str, key: str) -> float:
    """Play a clip on the meeting page now. Returns its length in seconds, or 0 if it can't be played (then the
    caller says the words through Agora). The clip's words go into the transcript like anything the AI says.
    "ok" plays the next varied reaction and moves on to another one."""
    if key == "ok":
        secs = await play(sid, ack_key(sid))
        if secs:
            used_ack(sid)
        return secs
    clip = (_ready.get(sid) or {}).get(key)
    if not clip or hub.count(sid, "page") == 0:
        return 0.0
    sess = await state.get_session(sid)
    if not sess or state.listening(sess) or (sess.get("language") or "en") != clip["lang"]:
        return 0.0
    import time
    from . import talk  # local import: avoid cycle
    await hub.publish(sid, "clip", {"key": key, "url": clip["url"], "secs": clip["secs"], "ts": time.time()})
    talk.get(sid).clip_until = time.time() + clip["secs"] + 0.2
    await state.add_transcript(sid, "ai", clip["text"])
    return float(clip["secs"])


def forget(sid: str) -> None:
    _ready.pop(sid, None)
    _lines.pop(sid, None)
    _ack.pop(sid, None)
    _ack_at.pop(sid, None)
