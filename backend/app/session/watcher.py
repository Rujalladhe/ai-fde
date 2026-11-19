"""The AI's eyes between turns: screen-share nags, typo catching, auto-advance when a step visibly succeeds."""
import asyncio
import logging
import random
import re
import time

from ..vision import ocr
from ..ws import fire
from . import escalation, observer, state, voice

log = logging.getLogger("watcher")
NAG_EVERY_S = 20
MISTAKE_COOLDOWN_S = 25

_loops: dict[str, asyncio.Task] = {}
_said: dict[tuple[str, str], float] = {}      # (sid, pattern) -> last time said
_busy: set[str] = set()                         # sessions with an auto-action in flight
_pending: set[tuple[str, str]] = set()          # mistakes seen, waiting for the customer to stop typing

SHARE_ASKS = [
    "Could you share your screen? Click the Share screen button at the bottom.",
    "I can only guide you if I can see your screen. Please click Share screen and pick the tab with the product.",
    "One more try: click Share screen, choose the product tab, then click Share. I need to see it to help you.",
]


def start(sid: str) -> None:
    if sid not in _loops or _loops[sid].done():
        _loops[sid] = asyncio.get_running_loop().create_task(_nag_loop(sid))


async def _nag_loop(sid: str) -> None:
    await asyncio.sleep(15)  # let the greeting finish
    last_ask = 0.0
    while True:
        sess = await state.get_session(sid)
        if not sess or sess["mode"] == "done" or (sess["mode"] == "handoff" and sess.get("human_joined")):
            return
        if time.time() - sess["created_at"] > 3 * 3600:
            return
        if not sess.get("agent_id") or state.listening(sess):
            # Nobody to speak (AI not in the call), or the customer's own bot / a voice sample is playing: stay quiet.
            last_ask = time.time()
            await asyncio.sleep(2)
            continue
        if await observer.check_unheard(sid):       # talking but not understood: fix that before anything else
            last_ask = time.time()
            await asyncio.sleep(4)
            continue
        tr = sess.get("transcript") or []
        if tr and time.time() - tr[-1]["ts"] < 8:
            last_ask = max(last_ask, tr[-1]["ts"] - NAG_EVERY_S + 8)   # someone just spoke: no reminder over it
        if sess["mode"] == "guiding" and not sess.get("screen_shared") and time.time() - last_ask > NAG_EVERY_S:
            n = sess.get("share_asks", 0)
            if n >= len(SHARE_ASKS):
                await voice.say(sid, "I still can't see your screen, so I'm bringing in a specialist to help. Please stay on the call.")
                await escalation.call_human(sid, "Customer could not share their screen after 3 requests")
                return
            await state.update(sid, {"share_asks": n + 1})
            await voice.say(sid, SHARE_ASKS[n])
            last_ask = time.time()
        elif sess["mode"] == "guiding" and sess.get("screen_shared"):
            await observer.tick(sid)
        await asyncio.sleep(4)


async def on_frame(sid: str, frame: dict) -> None:
    if frame.get("changed"):
        sess = await state.get_session(sid)
        if sess:
            from . import apps  # local import: avoid cycle
            fire(apps.on_text(sid, sess["pack_id"], frame["text"]))   # which app's tab is on screen (no extension)
    await _step_checks(sid, frame)
    if frame.get("changed"):
        # After the step checks, so an automatic step change (which marks the session busy) goes first.
        fire(observer.on_frame(sid, frame))


async def _step_checks(sid: str, frame: dict) -> None:
    if not frame.get("changed") or sid in _busy:
        return
    sess = await state.get_session(sid)
    if not sess or sess["mode"] != "guiding" or state.listening(sess):
        return
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if not step:
        return
    text = frame["text"]

    for m in step.get("mistakes", []):
        if re.search(m["pattern"], text, re.I):
            key = (sid, m["pattern"])
            if time.time() - _said.get(key, 0) > MISTAKE_COOLDOWN_S and key not in _pending:
                _pending.add(key)
                fire(_mistake_when_settled(sid, key, m, text))
            return

    if step.get("check"):
        # A step a plain text match can't judge (e.g. "this Murf voice speaks Hindi"): the product connector decides.
        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(sess["pack_id"])
        if conn and hasattr(conn, "step_check") and \
                await conn.step_check(step["check"], frame["items"], sess.get("account_id") or ""):
            _busy.add(sid)
            fire(_auto_advance(sid, sess["step_index"], guide))
        return

    if step.get("success_text") and ocr.find_text(frame["items"], step["success_text"], strict=True):
        _busy.add(sid)
        fire(_auto_advance(sid, sess["step_index"], guide))


async def _mistake_when_settled(sid: str, key: tuple[str, str], m: dict, text: str) -> None:
    """Point out a typo only once they've stopped typing (the screen stayed the same for a moment)."""
    try:
        if not await observer.settled(sid, text):
            return                        # still typing: the next frame checks again
        _said[key] = time.time()
        await state.add_event(sid, "mistake", f"Spotted on screen: {m['say']}")
        await voice.say(sid, m["say"])
    finally:
        _pending.discard(key)


def _after_click(sid: str) -> bool:
    """True if we just said 'thanks for clicking': then queue the next line instead of talking over it."""
    from .pinpoint import last_ack_at
    return time.time() - last_ack_at.get(sid, 0) < 8


_OPENER = re.compile(r"^(Nice, that worked\.|Great, that's saved\.|That looks right\.|Nice work!)\s*")
# What a person says when they stop mid-sentence because you've already done it.
CAUGHT = ["Oh, you've already done it, nice.", "Oh, you're already there. Great.", "Ah, perfect, you got there first."]


def _now(text: str) -> str:
    """'Next: Click the Email tab.' -> 'Now, click the Email tab.' (how a person carries on after 'Oh, you're there')."""
    m = re.match(r"Next: (\w+)(.*)", text, re.S)
    if not m:
        return text
    word = m.group(1)
    if word[1:] == word[1:].lower():           # Click, Look, At -> lowercase; keep names like InvoiceFlow, API
        word = word.lower()
    return f"Now, {word}{m.group(2)}"


async def _say_next(sid: str, text: str) -> None:
    if _after_click(sid):
        await voice.say(sid, _OPENER.sub("", text), interrupt=False)    # queue it after the thank-you
    elif await voice.cut_in(sid):
        # They did it while the AI was still explaining it: it stopped mid-sentence, now it reacts and moves on.
        await voice.say(sid, f"{random.choice(CAUGHT)} {_now(_OPENER.sub('', text))}".strip(), interrupt=True)
    else:
        await voice.say(sid, text)


async def _switch_to(sid: str, step: dict) -> str:
    """'switch to the Murf dashboard tab. ' when the next step happens in another app than the one on screen."""
    from . import apps  # local import: avoid cycle
    here = apps.current(sid)
    if not step.get("app") or not here or here == step["app"]:
        return ""
    sess = await state.get_session(sid)
    pack = await apps._pack(sess["pack_id"]) if sess else {}
    return f"switch to the {apps.name_of(pack, step['app'])} tab. Then "


def _why(step: dict) -> str:
    return f" {step['why']}" if step.get("why") else ""


def _test_intro(step: dict) -> str:
    """'Wait, I'll test it' plus what the test does (the step's why), so the customer knows what's happening."""
    return f"Wait, I'll test it.{_why(step)}" if step.get("why") else \
        "Wait, I'll test it. I'm running a real check on your account, it only takes a moment."


async def _test_and_finish(sid: str, idx: int, guide: dict) -> None:
    from ..llm import tools  # local import: avoid cycle
    res = await tools.run_test_core(sid, guide["steps"][idx]["test_id"])
    if res.get("passed"):
        await state.advance_if(sid, idx)
        await voice.say(sid, f"The test passed: {res['detail']} {guide.get('done_message', '')}")
        await escalation.finish(sid, "Resolved: test passed")
    elif res.get("fixable"):
        # The test says exactly what's still wrong: tell them, stay on this step (no escalation).
        await voice.say(sid, f"Almost. {res['detail']}")
    else:
        detail = f" It says: {res['detail']}" if res.get("detail") else ""
        await voice.say(sid, f"Hmm, the test didn't pass.{detail} Give me a moment, I'm looking into why "
                             "in our past cases and records.")


async def _auto_advance(sid: str, idx: int, guide: dict) -> None:
    try:
        step = guide["steps"][idx]
        if step.get("test_id"):
            await _say_next(sid, f"That looks right. {_test_intro(step)}")
            await _test_and_finish(sid, idx, guide)
            return
        if not await state.advance_if(sid, idx):
            return
        nxt_i = idx + 1
        if nxt_i >= len(guide["steps"]):
            await _say_next(sid, f"Nice work! {guide.get('done_message', '')}")
            await escalation.finish(sid, "Resolved")
            return
        nxt = guide["steps"][nxt_i]
        if nxt.get("test_id") and not nxt.get("success_text") and not nxt.get("check"):
            await _say_next(sid, f"Great, that's saved. {_test_intro(nxt)}")
            await _test_and_finish(sid, nxt_i, guide)
            return
        await _say_next(sid, f"Nice, that worked. Next: {await _switch_to(sid, nxt)}{nxt['instruction']}{_why(nxt)}")
    except Exception:
        log.exception("auto advance failed")
    finally:
        _busy.discard(sid)
