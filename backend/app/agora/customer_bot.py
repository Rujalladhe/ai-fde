"""The customer's own voice bot, brought into the meeting so everyone hears it (before and after the fix).

It's the customer's PUBLISHED Agora Agent Studio agent (demo: "PizzaCo Hindi Bot"). Agora's join with pipeline_id uses
the saved agent as the base; `properties` only say where it joins: our meeting channel, its own uid, listening to the
customer. While it's in the call our AI stays quiet (state.listening), so the two never talk over each other, and what
the customer says goes to the bot. The visit ends when the customer says they're done ("ok", "theek hai", "bas") or
after customer_bot_listen_s. Then Agora's history tells us what the bot heard and said.
"""
import asyncio
import logging
import re
import secrets
import time

from ..config import get_settings
from ..session import state
from ..ws import hub
from . import agent as agora
from .token import CUSTOMER_UID

log = logging.getLogger("customer_bot")
BOT_UID = 3001
JOIN_DELAY_S = 3.5            # let the AI finish its one-line intro before the bot greets

_end: dict[str, asyncio.Event] = {}

# "Thanks, that's enough" in English, Hindi (Devanagari and Roman) - ends the visit early.
_DONE = re.compile(r"\b(ok(ay)?|done|thanks?|thank you|that'?s (it|enough|fine)|stop|perfect|great|got it|bas|"
                   r"theek hai|thik hai|ho gaya|chalo|bye)\b|ठीक है|बस|हो गया|धन्यवाद|शुक्रिया", re.I)


def configured() -> bool:
    return bool(get_settings().customer_bot_pipeline_id)


def wants_to_end(text: str) -> bool:
    return bool(_DONE.search(text or ""))


def _forget_speech(sid: str) -> None:
    """What the mic picked up while the bot / sample played was for (or from) the bot, not a missed line for our AI:
    don't let it trigger "Sorry, I couldn't catch that" afterwards."""
    from ..session import talk  # local import: avoid cycle
    talk.get(sid).unheard.clear()


def end_now(sid: str) -> None:
    ev = _end.get(sid)
    if ev:
        ev.set()


async def visit(sid: str, reason: str = "listen", seconds: int | None = None) -> dict:
    """Bring the customer's bot into the meeting, keep our AI quiet, then send it away. Returns what happened."""
    s = get_settings()
    sess = await state.get_session(sid)
    if not sess or not configured():
        return {"joined": False, "error": "No customer bot is set up (CUSTOMER_BOT_PIPELINE_ID)."}
    seconds = seconds or s.customer_bot_listen_s
    _end[sid] = asyncio.Event()
    await asyncio.sleep(JOIN_DELAY_S)
    started = time.time()
    try:
        data = await agora.start_pipeline(s.customer_bot_pipeline_id, f"customer-bot-{sid}-{secrets.token_hex(2)}",
                                          sess["channel"], BOT_UID, [str(CUSTOMER_UID)], idle_timeout=30)
    except Exception as e:
        log.warning("customer bot join failed: %s", e)
        await state.add_event(sid, "bot", f"Couldn't bring {s.customer_bot_name} into the call: {str(e)[:200]}")
        return {"joined": False, "error": str(e)[:300]}
    agent_id = data.get("agent_id", "")
    await state.update(sid, {"bot_listened": True, "listening": {"active": True, "what": "bot", "name": s.customer_bot_name,
                                           "reason": reason, "agent_id": agent_id, "since": started,
                                           "until": started + seconds + 5}})
    await state.add_event(sid, "bot", f"🍕 {s.customer_bot_name} joined the call ({reason}): Agora status "
                                      f"{data.get('status', '?')} in {round((time.time() - started) * 1000)} ms")
    try:
        await asyncio.wait_for(_end[sid].wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass
    said = heard = []
    status = data.get("status", "")
    try:
        status = (await agora.query(agent_id, sess["channel"])).get("status", status)
        hist = await agora.history(agent_id, sess["channel"])
        said = [c.get("content", "") for c in hist if c.get("role") == "assistant" and c.get("content")]
        heard = [c.get("content", "") for c in hist if c.get("role") == "user" and c.get("content")]
    except Exception as e:
        log.warning("customer bot history failed: %s", e)
    try:
        await agora.stop_agent(agent_id, sess["channel"])
    except Exception as e:
        log.warning("customer bot leave failed: %s", e)
    await state.update(sid, {"listening": None})
    _end.pop(sid, None)
    _forget_speech(sid)
    res = {"joined": True, "status": status, "seconds": round(time.time() - started, 1), "said": said[-3:],
           "heard": heard[-3:]}
    await state.add_event(sid, "bot", f"🍕 {s.customer_bot_name} left the call after {res['seconds']} s", res)
    return res


async def play_sample(sid: str, voice: str, locale: str, text: str) -> dict:
    """Play a Murf voice sample in the meeting (the page plays it; our AI stays quiet meanwhile)."""
    from ..integrations import murf  # local import: keeps this module light
    key, secs = await murf.sample(voice, locale, text)
    now = time.time()
    await state.update(sid, {"listening": {"active": True, "what": "sample", "name": f"{voice} ({murf.lang_name(locale)})",
                                           "since": now, "until": now + secs + 1.5}})
    await hub.publish(sid, "play_audio", {"url": f"/api/sessions/{sid}/voice-sample/{key}", "seconds": secs,
                                          "label": f"Murf FALCON · {voice} · {murf.lang_name(locale)}", "ts": now})
    await state.add_event(sid, "voice", f"🔊 Played a Murf sample: {voice} speaking {murf.lang_name(locale)} ({secs:.1f} s)")
    await asyncio.sleep(secs + 1.5)
    await state.update(sid, {"listening": None})
    _forget_speech(sid)
    return {"played": True, "seconds": round(secs, 1)}
