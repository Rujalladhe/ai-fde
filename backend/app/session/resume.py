"""False interruptions: a noise (a cough, a door, a dropped cup) stopped the AI mid-sentence and the customer said
nothing. A person would just carry on, and so does the AI: "Sorry, as I was saying: <the sentence it was cut off in>…".

The meeting page reports when the AI's voice starts and stops (Agora audio levels, see talk.py). When the voice stops
well before the line it was saying should have ended, wait a moment. A real interruption shows up as the customer
talking or a recognised line ("wait, where is it?"), and then the AI answers that instead. If nothing happens, it was
noise, so the AI picks up from the start of the sentence it was cut off in. If they did talk (the page heard
words) but recognition got nothing, the AI asks them to repeat instead of talking on. If a background voice (a TV)
got through and the AI asked "Sorry, was that for me?", silence means no: "Anyway, as I was saying: ...".
"""
import asyncio
import logging
import re
import time

from . import state, talk

log = logging.getLogger("resume")
CHARS_PER_S = 20.0        # Murf Falcon speaking speed: 112-201 character lines took 20-23 characters a second (calls, 2026-11-19)
RESUME_AFTER_S = 2.5      # quiet after the AI was cut off before it carries on
MIN_LEFT_S = 2.0          # only when at least this much of the line was still unsaid
MAX_PER_MINUTE = 2
SPOKE_MS = 300            # a customer sound at least this long is words ("stop!"); shorter is a cough, a click, a knock
HEARD_WAIT_S = 2.5        # after the customer's words end, how long recognition may take to deliver them
AFTER_ASKING_S = 3.0      # after "Sorry, was that for me?", this much silence means no: carry on

_recent: dict[str, list[float]] = {}


def unfinished(transcript: list[dict], started: float, stopped: float) -> str | None:
    """The rest of what the AI was saying when its voice stopped (from the start of the sentence it was cut in)."""
    lines = [l["text"] for l in transcript or [] if l["role"] == "ai" and started - 2.5 <= l["ts"] <= stopped]
    if not lines:
        return None
    text = " ".join(lines)
    played = max(0.0, stopped - started)
    if len(text) / CHARS_PER_S - played < MIN_LEFT_S:
        return None                                   # it finished, or nearly
    pos = int(played * CHARS_PER_S * 0.9)             # rather repeat a few words than skip some
    start = 0
    for m in re.finditer(r"[.!?।؟。]\s+", text):
        if m.end() > pos:
            break
        start = m.end()
    rest = text[start:].strip()
    return rest if len(rest) >= 12 else None


def ai_stopped(sid: str, started: float, stopped: float) -> None:
    """The AI's voice just stopped (from talk.report). Check in the background whether it was cut off by noise."""
    try:
        asyncio.get_running_loop().create_task(_maybe_resume(sid, started, stopped))
    except RuntimeError:          # no event loop (plain sync caller)
        pass


async def _after_was_that_for_me(t: "talk.Talk") -> bool:
    """A background voice got through and the AI asked "Sorry, was that for me?". True once the AI has asked and the
    customer then stayed quiet for a moment; False if the customer answered (the AI handles that) or it took too long."""
    asked_at, deadline = t.heard_at, time.time() + 25
    while time.time() < deadline:
        if t.heard_at > asked_at:
            return False                                  # the customer said something: a normal turn
        quiet_since = max(t.ai_end, t.customer_end)
        if not t.ai and not t.customer and t.ai_end > asked_at and time.time() - quiet_since > AFTER_ASKING_S:
            return True
        await asyncio.sleep(0.2)
    return False


ENABLED = False           # Rujal: too chatty. Lines are one short sentence now, so a cut-off one isn't repeated.


async def _maybe_resume(sid: str, started: float, stopped: float) -> None:
    if not ENABLED:
        return
    sess = await state.get_session(sid)
    if not sess or not sess.get("agent_id"):
        return
    agent_id, t = sess["agent_id"], talk.get(sid)
    if started - 0.5 <= t.cut_at <= stopped + 1.0:
        return                                    # we stopped it on purpose: the customer already did it
    rest = unfinished(sess.get("transcript"), started, stopped)
    if not rest:
        return
    while time.time() < stopped + RESUME_AFTER_S or t.customer:       # let a real interruption show itself
        if time.time() > stopped + 15:
            return
        await asyncio.sleep(0.2)
    spoke = t.customer_end > started and t.customer_ms >= SPOKE_MS    # words, not a cough or a click
    while spoke and time.time() < t.customer_end + HEARD_WAIT_S and t.heard_at <= started:
        await asyncio.sleep(0.2)                                      # recognition is still on its way
    background = t.heard_at > started and t.background_at >= t.heard_at
    if background and not await _after_was_that_for_me(t):
        return
    if not background and (t.ai or t.ai_start > stopped or t.heard_at > started):
        return                                    # the AI is answering, or the customer's words were recognised
    sess = await state.get_session(sid)
    if not sess or sess.get("agent_id") != agent_id or sess.get("mode") == "done":
        return
    now = time.time()
    recent = [x for x in _recent.get(sid, []) if now - x < 60]
    if len(recent) >= MAX_PER_MINUTE:
        return
    _recent[sid] = recent + [now]
    from .. import i18n  # local import: avoid cycle
    from . import voice
    if background:        # a TV/someone else cut in, the AI asked "was that for me?", and the customer stayed quiet
        line = f"{await i18n.translate('Anyway, as I was saying:', sess.get('language'))} {rest}"
        note = "📺 A background voice cut the AI off; the customer didn't answer, so the AI went back to what it was saying"
    elif spoke:           # they said something over the AI but recognition got nothing: ask, don't carry on
        line = await i18n.translate("Sorry, I didn't catch that. Could you say it again?", sess.get("language"))
        note = "🎙️ The customer talked over the AI but no words were recognised, so the AI asked them to repeat"
    else:
        line = f"{await i18n.translate('Sorry, as I was saying:', sess.get('language'))} {rest}"
        note = "🔇 A noise cut the AI off mid-sentence and nobody spoke, so it carried on"
    log.info("%s: AI cut off at %.1fs (%s)", sid, stopped - started, "asked to repeat" if spoke else "carrying on")
    await state.add_event(sid, "voice", note)
    await state.add_transcript(sid, "ai", line)
    await voice.say_only(sid, line, sess=sess)
