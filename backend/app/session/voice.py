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


async def _after_clip(sid: str) -> None:
    """A prepared line or reaction is playing on the meeting page: start the next words when it ends, not over it."""
    import asyncio
    from . import talk  # local import: avoid cycle
    wait = talk.get(sid).clip_until - time.time()
    if wait > 0:
        await asyncio.sleep(min(wait, 3.0))


async def say_only(sid: str, text: str, interrupt: bool = False, sess: dict | None = None) -> None:
    """Speak via the agent without touching the transcript (caller already recorded it)."""
    await _after_clip(sid)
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


async def say_fast(sid: str, text: str, interrupt: bool = False, translate: bool = True) -> None:
    """Like say(), but when the line was prepared in advance (clips.warm), the meeting page plays it at once (~0.1 s)
    instead of Agora speaking it (~1 s). Not prepared -> Agora, as before (and it's prepared for next time).
    interrupt=False never plays over the AI: if it's talking, the line queues through Agora (APPEND)."""
    sess = await state.get_session(sid)
    if not sess or state.listening(sess):
        return
    from .. import i18n  # local import: avoid cycle
    from . import clips, talk  # local import: avoid cycle
    if translate:
        text = await i18n.translate(text, sess.get("language"))
    await _after_clip(sid)
    if interrupt or not talk.ai_busy(sid, sess.get("transcript")):
        if await clips.play_line(sid, text):
            await state.add_transcript(sid, "ai", text)
            if _cutting.pop(sid, None):
                from ..ws import hub
                await hub.publish(sid, "hush", {"phase": "stopped"})
            return
    await state.add_transcript(sid, "ai", text)
    await say_only(sid, text, interrupt, sess)
    from ..ws import fire
    fire(clips.warm(sid, text))


async def say_stream(sid: str, chunks, interrupt: bool = False) -> str:
    """Speak a reply while it's being written: each sentence goes to Agora the moment it's complete, so the first one
    is heard ~0.5 s sooner than waiting for the whole reply. The brain records the transcript itself. Returns the text."""
    import re
    buf, said, first = "", [], True
    async for c in chunks:
        buf += c
        while True:
            m = re.search(r"[.!?।](?=\s)", buf)
            if not m:
                break
            sentence, buf = buf[:m.end()].strip(), buf[m.end():]
            if sentence:
                await say_only(sid, sentence, interrupt=interrupt and first)
                said.append(sentence)
                first = False
    if buf.strip():
        await say_only(sid, buf.strip(), interrupt=interrupt and first)
        said.append(buf.strip())
    return " ".join(said)
