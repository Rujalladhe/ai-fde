"""The AI's eyes between turns: screen-share nags, typo catching, auto-advance when a step visibly succeeds."""
import asyncio
import logging
import re
import time

from ..vision import ocr
from ..ws import fire
from . import clips, escalation, expect, observer, state, voice

log = logging.getLogger("watcher")
NAG_EVERY_S = 12
MISTAKE_COOLDOWN_S = 25

_loops: dict[str, asyncio.Task] = {}
_said: dict[tuple[str, str], float] = {}      # (sid, pattern) -> last time said
_busy: set[str] = set()                         # sessions with an auto-action in flight
_pending: set[tuple[str, str]] = set()          # mistakes seen, waiting for the customer to stop typing

SHARE_ASKS = [
    "Please share your screen: Present now, at the bottom.",
    "I need to see your screen to guide you. Click Present now.",
    "Share your screen when you're ready.",
]
SHARE_REMIND_EVERY_S = 30      # after the asks: a short reminder now and then (never a specialist for this)


def start(sid: str) -> None:
    if sid not in _loops or _loops[sid].done():
        _loops[sid] = asyncio.get_running_loop().create_task(_nag_loop(sid))


DONE_LEFT_S = 30           # the fix is done and the AI has been out of the call this long: the call is over


async def _nag_loop(sid: str) -> None:
    await asyncio.sleep(8)   # let the greeting finish
    last_ask = 0.0
    left_at = 0.0
    while True:
        sess = await state.get_session(sid)
        if not sess or (sess["mode"] == "handoff" and sess.get("human_joined")):
            return
        if sess["mode"] == "done":
            # The fix is done but the call goes on while the AI is in it ("is it published?", "how do I make a
            # campaign?"): keep watching (Rujal, b1ec54af: after "It works!" at 288 s this loop stopped, so clicks got
            # no reaction and 48 s of silence got nothing). It ends once the AI has left the call.
            if sess.get("agent_id"):
                left_at = 0.0
            elif not left_at:
                left_at = time.time()
            elif time.time() - left_at > DONE_LEFT_S:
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
        if tr and time.time() - tr[-1]["ts"] < 6:
            last_ask = max(last_ask, tr[-1]["ts"] - NAG_EVERY_S + 6)   # someone just spoke: no reminder over it
        n = sess.get("share_asks", 0)
        every = NAG_EVERY_S if n < len(SHARE_ASKS) else SHARE_REMIND_EVERY_S
        if sess.get("phase") == "confirm":
            last_ask = time.time()                  # the AI asked "is this the problem?": let them answer first
        elif sess["mode"] == "guiding" and not sess.get("screen_shared") and time.time() - last_ask > every:
            # Not sharing is not a reason to call a specialist (Rujal): keep asking, briefly.
            await state.update(sid, {"share_asks": n + 1})
            await voice.say(sid, SHARE_ASKS[min(n, len(SHARE_ASKS) - 1)])
            last_ask = time.time()
        elif sess["mode"] in ("guiding", "done") and sess.get("screen_shared"):
            await expect.tick(sid)                  # waiting for an instruction to be done: help a stuck customer
            if sess["mode"] == "guiding":
                await observer.tick(sid)
        await expect.drive(sid)                     # quiet for a few seconds: the AI takes the lead
        await asyncio.sleep(2)


_OUR_URL = re.compile(r"/(meet|agent|expert|teach|oncall)/")
_OUR_MARKS = ("presentingtotheassistant", "stoppresenting")     # the meeting page's banner while they share


def ours_in_front(sid: str, frame: dict) -> bool:
    """Is the shared screen showing our own meeting page (not the product)? Seen live (82d4f657): they shared their
    screen with the meeting tab in front, and the AI read its own Steps panel ("Find a Hindi voice on Murf FALCON")
    as proof that step 1 was done: "Oh, done already. Click the sliders on the ASR row"."""
    from ..vision import ocr as _ocr  # (module already imported; alias keeps it obvious)
    text = _ocr._compact(frame.get("text", ""))
    if not any(m in text for m in _OUR_MARKS):
        return False
    from . import actions  # local import: avoid cycle
    tab = actions.active_tab(sid)
    if actions.tabs_known(sid) and tab and not _OUR_URL.search(tab.get("url") or ""):
        return False                                # the product tab is in front (the meeting is just visible too)
    return True


async def without_our_lines(sid: str, frame: dict) -> dict:
    """The frame without the lines our own meeting page shows (the Steps panel, the AI's captions): when the meeting is
    on screen next to the product, those words must not count as the product's ("Murf FALCON" in a step title)."""
    sess = await state.get_session(sid)
    if not sess:
        return frame
    guide = await state.get_guide(sess) or {}
    own = [ocr._compact(s.get(k, "")) for s in guide.get("steps") or [] for k in ("title", "instruction")]
    own += [ocr._compact(line["text"]) for line in (sess.get("transcript") or [])[-6:] if line["role"] == "ai"]
    own = [o for o in own if len(o) >= 12]

    def is_ours(text: str) -> bool:
        c = ocr._compact(text)
        return len(c) >= 12 and any((c in o and len(c) >= 0.6 * len(o)) or o in c for o in own)
    items = [it for it in frame["items"] if not is_ours(it["text"])]
    if len(items) == len(frame["items"]):
        return frame
    return {**frame, "items": items, "text": ocr.ocr_text(items)}


async def on_frame(sid: str, frame: dict) -> None:
    if ours_in_front(sid, frame):
        frame["ours"] = True                        # (the stored frame: Claude is told what it's looking at)
        from . import apps  # local import: avoid cycle
        apps.left_app(sid)
        return                                      # nothing on our own page proves or shows anything
    frame = await without_our_lines(sid, frame)
    if frame.get("changed") and frame.get("source") == "page":
        from . import actions  # local import: avoid cycle
        fire(actions.page_said(sid, frame["items"]))   # "Agent published successfully!": remembered for later
    if frame.get("changed"):
        sess = await state.get_session(sid)
        if sess:
            from . import apps  # local import: avoid cycle
            fire(apps.on_text(sid, sess["pack_id"], frame["text"]))   # which app's tab is on screen (no extension)
    await _step_checks(sid, frame)
    if frame.get("changed"):
        # Words that appear once an instruction worked ("Saved"): the AI's own instructions are matched here.
        fire(expect.on_event(sid, {"type": "screen", "items": frame["items"]}))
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

    if step.get("success_text") and ocr.find_any(frame["items"], step["success_text"], strict=True):
        _busy.add(sid)
        fire(_auto_advance(sid, sess["step_index"], guide))
        return

    if step.get("done_when_gone") and gone_done(sid, sess["step_index"], step, frame):
        _busy.add(sid)
        fire(_auto_advance(sid, sess["step_index"], guide))


_gone: dict[str, tuple[int, int]] = {}      # sid -> (step index, frames in a row showing the placeholder gone)


def gone_done(sid: str, idx: int, step: dict, frame: dict) -> bool:
    """A choice in a dropdown: the extension doesn't report picking an option (it skips comboboxes), so the screen
    says it's done: the box's placeholder ("Select deployed agent") is gone while the form (page_text) is still on
    screen. The page's own text (the extension) is exact: one view is enough; OCR can drop words: two in a row."""
    items = frame.get("items") or []
    on_form = ocr.find_any(items, step.get("page_text") or step.get("target_text") or "", strict=True)
    if not on_form or ocr.find_any(items, step["done_when_gone"], strict=True):
        _gone.pop(sid, None)
        return False
    prev = _gone.get(sid)
    n = prev[1] + 1 if prev and prev[0] == idx else 1
    _gone[sid] = (idx, n)
    return frame.get("source") == "page" or n >= 2


def step_proven(sid: str, idx: int, guide: dict, note: str = "") -> None:
    """Something other than a screen frame proved step idx done (e.g. the tab's address): advance as usual.
    note: said first when it was already done on their page ("The voice is already Hindi.")."""
    if sid in _busy:
        return
    _busy.add(sid)
    fire(_auto_advance(sid, idx, guide, note))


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


_OPENER = re.compile(r"^(Correct!|Nice, that worked\.|Great, that's saved\.|That looks right\.|Nice work!|All done!|"
                     + "|".join(re.escape(a) for a in clips.ACKS["en"]) + r")\s*")
# What a person says when they stop mid-sentence because you've already done it.
CAUGHT = ["Oh, done already.", "You got there first.", "Already done, nice."]


def _now(text: str) -> str:
    """'Next: Click the Email tab.' -> 'Now, click the Email tab.' (how a person carries on after 'Oh, you're there')."""
    m = re.match(r"Next: (\w+)(.*)", text, re.S)
    if not m:
        return text
    word = m.group(1)
    if word[1:] == word[1:].lower():           # Click, Look, At -> lowercase; keep names like InvoiceFlow, API
        word = word.lower()
    return f"Now, {word}{m.group(2)}"


def _ok(sid: str) -> str:
    """A short varied reaction to open the next line with ("Hmm, nice. "), unless one was just heard."""
    return f"{clips.ack_en(sid)} " if clips.ack_due(sid) else ""


async def _say_next(sid: str, text: str, caught: bool = True) -> None:
    # say_fast: these lines were prepared while the customer worked on the step (expect.warm_next), so the meeting page
    # plays them at once (~0.1 s); otherwise Agora speaks them (~1 s). The guide moving on outranks everything else
    # that wanted to speak about this moment (voice.claim).
    voice.claim(sid, voice.P_STEP, "step")
    if _after_click(sid) and clips.enabled():
        await voice.say_fast(sid, _OPENER.sub("", text), interrupt=False)    # right after the thank-you clip
    elif await voice.cut_in(sid):
        # They did it while the AI was still explaining it: it stopped mid-sentence, now it reacts and moves on.
        # (Not when the line already says it was done: "The voice is already Hindi." needs no "Oh, done already.")
        line = f"{CAUGHT[0]} {_now(_OPENER.sub('', text))}" if caught else text
        await voice.say_fast(sid, line.strip(), interrupt=True)
    else:
        await voice.say_fast(sid, text)
        if text.startswith(clips.ack_en(sid)):
            clips.used_ack(sid)


async def _switch_to(sid: str, step: dict) -> str:
    """'Now in Murf: ' when the next step happens in another app than the one on screen."""
    from . import apps  # local import: avoid cycle
    here = apps.current(sid)
    if not step.get("app") or not here or here == step["app"]:
        return ""
    sess = await state.get_session(sid)
    pack = await apps._pack(sess["pack_id"]) if sess else {}
    name = apps.name_of(pack, step["app"])
    if not apps.is_open(sid, pack, step["app"]):
        url = next((a.get("url", "") for a in pack.get("apps") or [] if a["id"] == step["app"]), "")
        # (in detail: how to open a tab; once it's open, expect.new_tab says what to type there)
        return (f"Now open {url} in a new tab: click the plus sign at the top of your browser, right after your last "
                "tab." if url else f"Now open {name} in a new tab, with the plus sign at the top of your browser.")
    return f"Now in {name}: "


def spoken(step: dict, sid: str | None = None) -> str:
    """What the AI says for a step: the short form (a few words), else the full instruction. A step with single
    actions (session/walk.py): only the action being waited for, never the whole step at once."""
    if sid and step.get("actions"):
        from . import walk  # local import: avoid cycle
        return walk.line_for(sid, step)
    return step.get("short") or step["instruction"]


def opening(step: dict, sid: str | None = None, idx: int | None = None) -> str:
    """What the AI says when a step starts: its explanation first (a product demo: what this is, with a real example),
    then the one action. The explanation is said once per step (with sid and idx; without them it isn't marked as
    said, e.g. for lines prepared in advance); what's repeated later (a wrong click, after a question) is only the
    action (spoken())."""
    line = spoken(step, sid)
    from . import walk  # local import: avoid cycle
    exp = walk.explain_once(sid, idx, step) if sid and idx is not None else (step.get("explain") or "")
    return f"{exp} {line}".strip() if exp else line


def _test_intro(step: dict) -> str:
    return "Checking it now."


async def _test_and_finish(sid: str, idx: int, guide: dict) -> None:
    from ..llm import tools  # local import: avoid cycle
    res = await tools.run_test_core(sid, guide["steps"][idx]["test_id"])
    voice.claim(sid, voice.P_STEP, "step")
    if res.get("passed"):
        await state.advance_if(sid, idx)
        await voice.say(sid, f"{res.get('say') or 'It works!'} {guide.get('done_message', '')}".strip())
        await escalation.finish(sid, "Resolved: test passed")
    elif res.get("fixable"):
        # The test says exactly what's still wrong: tell them, stay on this step (no escalation).
        await voice.say(sid, res.get("say") or f"Almost. {res['detail']}")
    else:
        await voice.say(sid, "Hmm, that didn't work. Let me check why.")


async def _skip_done(sid: str, i: int, guide: dict) -> tuple[int, str]:
    """Steps from i on that are already done (seen on their screen earlier in this call) are skipped, so the AI never
    asks them to redo work. Returns (the first step still to do, "Ears are already Hindi. " for each one skipped)."""
    from ..llm.tools import CONNECTORS  # local import: avoid cycle
    sess = await state.get_session(sid)
    conn = CONNECTORS.get(sess["pack_id"]) if sess else None
    if not conn or not hasattr(conn, "remembered"):
        return i, ""
    notes = []
    steps = guide["steps"]
    from . import walk  # local import: avoid cycle
    while i < len(steps) and not steps[i].get("test_id"):
        check = steps[i].get("skip_if") or steps[i].get("check")
        on_page = bool(steps[i].get("actions")) and await walk.step_done_now(sid, sess, steps[i])
        if not on_page and (not check or not await conn.remembered(check, sess.get("account_id") or "")):
            break
        if not await state.advance_if(sid, i):
            break
        if steps[i].get("already"):
            notes.append(steps[i]["already"])
        i += 1
    return i, "".join(f"{n} " for n in dict.fromkeys(notes))


async def _auto_advance(sid: str, idx: int, guide: dict, note: str = "") -> None:
    try:
        step = guide["steps"][idx]
        if step.get("test_id"):
            await _say_next(sid, f"{_ok(sid)}{_test_intro(step)}")
            await _test_and_finish(sid, idx, guide)
            return
        if not await state.advance_if(sid, idx):
            return
        nxt_i, already = await _skip_done(sid, idx + 1, guide)
        if note:
            already = f"{note} {already}"
        ok = (lambda: "") if note else (lambda: _ok(sid))     # "That's done." is the reaction: no "Hmm, nice." too
        if nxt_i >= len(guide["steps"]):
            await _say_next(sid, f"All done! {already}{guide.get('done_message', '')}".strip(), caught=not note)
            await escalation.finish(sid, "Resolved")
            return
        nxt = guide["steps"][nxt_i]
        if nxt.get("test_id") and not nxt.get("success_text") and not nxt.get("check"):
            await _say_next(sid, f"{ok()}{already}{_test_intro(nxt)}", caught=not note)
            await _test_and_finish(sid, nxt_i, guide)
            return
        if nxt.get("actions"):
            # One action at a time (session/walk.py): the next step's first action not done yet, which may be the
            # tab to open ("Open murf.ai in a new tab."). point_at_step (in advance_if) already waits for it.
            await _say_next(sid, f"{ok()}{already}{opening(nxt, sid, nxt_i)}", caught=not note)
            return
        switch = await _switch_to(sid, nxt)
        if switch.startswith("Now open"):
            # Their next app isn't open yet: just that, short. Once they're on it, apps.py says the step.
            await _say_next(sid, f"{ok()}{already}{switch}".strip(), caught=not note)
        else:
            await _say_next(sid, f"{ok()}{already}{switch}{opening(nxt, sid, nxt_i)}", caught=not note)
    except Exception:
        log.exception("auto advance failed")
    finally:
        _busy.discard(sid)
