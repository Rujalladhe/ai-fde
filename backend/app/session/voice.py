"""The AI speaking on its own (not as a reply): Agora speak API, always mirrored to the transcript."""
import logging
import time

from ..agora import agent as agora
from . import state

log = logging.getLogger("voice")


async def say(sid: str, text: str, interrupt: bool = False) -> None:
    """Proactive line. Default: wait for the AI to finish its sentence (APPEND), never cut it off."""
    sess = await state.get_session(sid)
    if not sess:
        return
    if state.listening(sess):
        log.info("not speaking while %s plays: %s", state.listening(sess).get("name"), text[:80])
        return
    from .. import i18n  # local import: avoid cycle
    text = await i18n.translate(text, sess.get("language"))
    await state.add_transcript(sid, "ai", text)
    await say_only(sid, text, interrupt, sess)


async def say_only(sid: str, text: str, interrupt: bool = False, sess: dict | None = None) -> None:
    """Speak via the agent without touching the transcript (caller already recorded it)."""
    sess = sess or await state.get_session(sid)
    if sess and sess.get("agent_id"):
        try:
            await agora.speak(sess["agent_id"], sess["channel"], text, interrupt=interrupt)
        except Exception as e:  # keep the session alive; show the problem to the operator
            log.warning("speak failed: %s", e)
            await state.add_event(sid, "error", f"Speak failed: {str(e)[:200]}")
    if _cutting.pop(sid, None):
        from ..ws import hub
        await hub.publish(sid, "hush", {"phase": "stopped"})    # the page brings the voice back once the old line is gone


_cutting: dict[str, float] = {}


async def cut_in(sid: str) -> bool:
    """The customer just did what the AI is talking about. If the AI is mid-line, it stops at once, like a person who
    sees it happen: the meeting page mutes its voice right away (Agora's own stop takes longer), and Agora stops the
    agent (speaking or thinking). Returns True if the AI was cut off; the caller then says what's next, INTERRUPT."""
    sess = await state.get_session(sid)
    if not sess or not sess.get("agent_id"):
        return False
    from . import talk  # local import: avoid cycle
    from ..ws import hub
    if not talk.ai_busy(sid, sess.get("transcript")):
        return False
    t0 = time.time()
    talk.get(sid).cut_at = t0                        # a deliberate stop: no "Sorry, as I was saying"
    await hub.publish(sid, "hush", {"phase": "now"})
    _cutting[sid] = t0                               # the caller's next line (INTERRUPT) ends the hush
    # Interrupt first, then the next line. Measured on real calls: this way Agora stops the old line 0.6-0.9 s after
    # the action and the next line starts at 1.2-1.3 s. Sending only the next line with INTERRUPT priority was slower
    # (old line stopped at 1.3-1.5 s, next line at 1.8-2.1 s).
    try:
        await agora.interrupt(sess["agent_id"], sess["channel"])
    except Exception as e:  # the page has muted it anyway; the next line is sent with INTERRUPT priority
        log.warning("interrupt failed: %s", e)
        await state.add_event(sid, "error", f"Interrupt failed: {str(e)[:200]}")
    await state.add_event(sid, "voice", f"✋ The customer did it while the AI was still talking, so it stopped at once "
                                        f"({round((time.time() - t0) * 1000)} ms)")
    return True
