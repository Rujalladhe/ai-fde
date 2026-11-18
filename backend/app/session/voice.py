"""The AI speaking on its own (not as a reply): Agora speak API, always mirrored to the transcript."""
import logging

from ..agora import agent as agora
from . import state

log = logging.getLogger("voice")


async def say(sid: str, text: str, interrupt: bool = True) -> None:
    sess = await state.get_session(sid)
    if not sess:
        return
    await state.add_transcript(sid, "ai", text)
    if sess.get("agent_id"):
        try:
            await agora.speak(sess["agent_id"], sess["channel"], text, interrupt=interrupt)
        except Exception as e:  # keep the session alive; show the problem to the operator
            log.warning("speak failed: %s", e)
            await state.add_event(sid, "error", f"Speak failed: {str(e)[:200]}")
