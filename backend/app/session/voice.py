"""The AI speaking on its own (not as a reply): Agora speak API, always mirrored to the transcript."""
import logging

from ..agora import agent as agora
from . import state

log = logging.getLogger("voice")


async def say(sid: str, text: str, interrupt: bool = False) -> None:
    """Proactive line. Default: wait for the AI to finish its sentence (APPEND), never cut it off."""
    sess = await state.get_session(sid)
    if not sess:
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
