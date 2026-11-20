"""The AI speaking on its own (not as a reply): Agora speak API, always mirrored to the transcript."""
import contextvars
import logging
import time

from ..agora import agent as agora
from . import state

log = logging.getLogger("voice")


async def say(sid: str, text: str, interrupt: bool = False, still=None) -> None:
    """Proactive line. Default: wait for the AI to finish its sentence (APPEND), never cut it off.
    still(): checked right before it goes out (after translating): False = out of date, say nothing (seen live,
    8e9b1b94 239.8 s: "You're still in Murf's voice library." after the customer had already moved on)."""
    sess = await state.get_session(sid)
    if not sess:
        return
    if state.listening(sess):
        log.info("not speaking while %s plays: %s", state.listening(sess).get("name"), text[:80])
        return
    from .. import i18n  # local import: avoid cycle
    text = await i18n.translate(text, sess.get("language"))
    if still is not None and not still():
        log.info("out of date, not said: %s", text[:80])
        return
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

# A reply being spoken by say_stream: what was actually said, and whether the rest was dropped (out of date). The
# reply's own code (brain.respond, the instruct tool) runs inside that iteration and reads it: a dropped reply isn't
# recorded beyond what was said, and its instruct isn't applied (seen in 8e9b1b94 203 s: two replies on screen, one
# heard, and the unheard one changed what the AI was waiting for).
_stream: contextvars.ContextVar = contextvars.ContextVar("voice_stream", default=None)


def stream_state() -> dict | None:
    return _stream.get()


def stream_dropped() -> bool:
    st = _stream.get()
    return bool(st and st["dropped"])


# ---------------- one voice at a time ----------------
# Several parts of the AI react to the same moment: the guide moving on, the tab checker, the "done" matcher, Claude's
# follow-up after a click, the help ladder. Seen live (2026-11-19, session 2608b83d): "Now in Murf: Open Voice Library"
# and, 4 s later, Claude's "Close that panel..."; "Yes, that's it!" x2 + "didn't open yet" + "Good. Now pick FALCON" in
# 3 s. Like a person, the AI says ONE thing per moment, the most important one (LiveKit Agents does the same with
# speech priorities). A reaction claims the moment; within CLAIM_S a lower priority is dropped, and the same priority
# from a different source within SAME_S too. A Claude follow-up that took a while is dropped if something else has
# spoken since it started.
P_STEP, P_REACT, P_FOLLOW = 3, 2, 1      # the guide moved on / a reaction to what they just did / an extra remark
CLAIM_S = 3.0
SAME_S = 1.5
_claims: dict[str, list[tuple[float, int, str]]] = {}


def claim(sid: str, priority: int, who: str) -> bool:
    """May `who` speak now? Records the claim if so. A reaction's own follow-up uses the same `who` (it's the same
    moment: "Yes, that's it!" then the next instruction), so it's never blocked by its own claim."""
    now = time.time()
    recent = [c for c in _claims.get(sid, []) if now - c[0] < CLAIM_S]
    for ts, pr, w in recent:
        if pr > priority or (pr == priority and w != who and now - ts < SAME_S):
            log.info("%s stays quiet: %s spoke %.1f s ago (priority %d vs %d)", who, w, now - ts, pr, priority)
            return False
    recent.append((now, priority, who))
    _claims[sid] = recent[-8:]
    return True


def spoken_since(sid: str, t0: float, who: str = "") -> bool:
    """Has anyone else claimed a moment since t0? (Then a slow follow-up is out of date.)"""
    return any(ts > t0 and w != who for ts, _, w in _claims.get(sid, []))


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


async def barge_in(sid: str, ms: int = 0) -> bool:
    """The customer is talking over the AI (the meeting page heard a voice for ms, not a noise): stop it now, like a
    person who hears "wait...". Agora no longer stops it on any sound (agent.interruption), so this is the only way a
    customer cuts the AI off. What they say is answered next. Returns True if the AI was stopped."""
    sess = await state.get_session(sid)
    if not sess or not sess.get("agent_id"):
        return False
    from . import talk  # local import: avoid cycle
    if not talk.ai_busy(sid, sess.get("transcript")):
        return False
    t = talk.get(sid)
    if sess.get("kind") == "teach" and t.ai_start and t.customer_start < t.ai_start - 0.2:
        # The "voice" was there before the AI started: a sound in the room, not the expert talking over it (seen
        # live, 8e80fbeb: the greeting was stopped 0.5 s in by 2.3 s of "voice" that had begun before it).
        log.info("barge-in ignored: the sound began %.1f s before the AI spoke", t.ai_start - t.customer_start)
        return False
    t0 = time.time()
    try:
        await agora.interrupt(sess["agent_id"], sess["channel"])
    except Exception as e:  # the page has turned the AI down anyway
        log.warning("barge-in interrupt failed: %s", e)
        await state.add_event(sid, "error", f"Interrupt failed: {str(e)[:200]}")
        return False
    await state.add_event(sid, "voice", f"✋ The customer talked over the AI ({ms} ms of voice), so it stopped and "
                                        f"listens ({round((time.time() - t0) * 1000)} ms)")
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


async def say_stream(sid: str, chunks, interrupt: bool = False, who: str = "follow-up",
                     priority: int = P_FOLLOW, started: float | None = None, still=None) -> str:
    """Speak a reply while it's being written: each sentence goes to Agora the moment it's complete, so the first one
    is heard ~0.5 s sooner than waiting for the whole reply. The brain records the transcript itself (only what was
    said: stream_state()). Returns the text. It claims the moment before its first sentence, and stops if someone else
    spoke since `started` or still() is False (the guide moved on while Claude was writing)."""
    import re
    started = started or time.time()
    buf, said, first, dropped = "", [], True, False
    st = {"said": said, "dropped": False}
    token = _stream.set(st)

    async def ok() -> bool:
        if spoken_since(sid, started, who) or (still and not await still()):
            return False
        return not first or claim(sid, priority, who)

    try:
        async for c in chunks:
            if dropped:
                continue                  # let the generator finish (it records only what was said), say nothing more
            buf += c
            while True:
                m = re.search(r"[.!?।](?=\s)", buf)
                if not m:
                    break
                sentence, buf = buf[:m.end()].strip(), buf[m.end():]
                if not sentence:
                    continue
                if not await ok():
                    dropped = st["dropped"] = True
                    log.info("%s dropped (out of date): %s", who, sentence[:80])
                    break
                await say_only(sid, sentence, interrupt=interrupt and first)
                said.append(sentence)
                first = False
        if buf.strip() and not dropped:
            if await ok():
                await say_only(sid, buf.strip(), interrupt=interrupt and first)
                said.append(buf.strip())
            else:
                st["dropped"] = True
    finally:
        _stream.reset(token)
    return " ".join(said)
