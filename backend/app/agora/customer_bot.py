"""The customer's own voice bot (their published Agora Agent Studio agent): checked for real, never in the meeting.

The check starts the PUBLISHED agent (Agora join with pipeline_id) in a private test channel nobody is in, waits for
Agora to report it RUNNING, and stops it. Nobody hears it, and the meeting stays between the customer and our AI.
Checked live 2026-11-19: 200 RUNNING in ~1.3 s, leave 200.
"""
import asyncio
import logging
import secrets
import time

from ..config import get_settings
from ..session import state
from ..ws import hub
from . import agent as agora

log = logging.getLogger("customer_bot")
BOT_UID = 3001
NOBODY_UID = "999999"          # the test channel's only "listener": nobody joins as it


def configured() -> bool:
    return bool(get_settings().customer_bot_pipeline_id)


def _forget_speech(sid: str) -> None:
    """What the mic picked up while a voice sample played wasn't a missed line for our AI: don't let it trigger
    "Sorry, I couldn't catch that" afterwards."""
    from ..session import talk  # local import: avoid cycle
    talk.get(sid).unheard.clear()


async def check_published(sid: str) -> dict:
    """Start the customer's published bot in a private test channel, confirm Agora runs it, stop it."""
    s = get_settings()
    if not configured():
        return {"started": False, "error": "No customer bot is set up (CUSTOMER_BOT_PIPELINE_ID)."}
    channel = f"bottest-{sid}-{secrets.token_hex(3)}"
    t0 = time.time()
    try:
        data = await agora.start_pipeline(s.customer_bot_pipeline_id, f"bottest-{sid}-{secrets.token_hex(2)}",
                                          channel, BOT_UID, [NOBODY_UID], idle_timeout=10)
    except Exception as e:
        log.warning("customer bot check failed: %s", e)
        return {"started": False, "error": str(e)[:300]}
    agent_id, status = data.get("agent_id", ""), data.get("status", "")
    ms = round((time.time() - t0) * 1000)
    for _ in range(6):
        if status == "RUNNING":
            break
        await asyncio.sleep(0.5)
        try:
            status = (await agora.query(agent_id, channel)).get("status", status)
        except Exception:
            pass
    try:
        await agora.stop_agent(agent_id, channel)
    except Exception as e:
        log.warning("customer bot test leave failed: %s", e)
    await state.add_event(sid, "bot", f"Started {s.customer_bot_name} in a private test channel: Agora status {status} "
                                      f"in {ms} ms, then stopped it")
    return {"started": status == "RUNNING", "status": status, "ms": ms}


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
