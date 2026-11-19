"""Pinpointing on the customer's real screen (drawn by the extension) + click acknowledgements.

Since 2026-11-19 (Rujal: "treat them like a 5-year-old"), every instruction is drawn on the page as it's said
(session/expect.py: arrow, red circle, label). This module still handles "where is it?" ("Okay, pointing at it
now." + the pointer again), right/wrong clicks on guide steps (with a green tick / red cross on the page and an
instant Murf clip), and the mouse resting on the right button ("Yes, that one. Click it.").
"""
import asyncio
import random
import re
import time

from ..vision import ocr
from ..ws import fire
from . import state, voice

# ---------- 1. "Where is X?" detection (runs before the model: instant, free) ----------

_TRIGGER = re.compile(
    r"(?:where\s+(?:is|are|was)|where's|where\s+do\s+i\s+(?:find|click|enter|put|type|go|see)|"
    r"where\s+can\s+i\s+(?:find|see|click)|(?:can't|cannot|couldn't|can\s+not|unable\s+to|not\s+able\s+to)\s+(?:find|see|locate)|"
    r"(?:can|could)\s+you\s+(?:show|point|highlight|pin\s*point|locate)(?:\s+(?:me|out|to|at))?|"
    r"show\s+me|point\s+(?:out|to|at)|pin\s*point|highlight|locate)\b",
    re.I,
)
_PRONOUNS = {"", "it", "that", "this", "them", "there", "those", "here", "one", "the thing", "thing"}
_LEAD = re.compile(r"^(?:the|a|an|my|that|this|me|out|to|at|is|are|where|where's|where is)\s+", re.I)
_TRAIL = re.compile(
    r"\s+(?:button|tab|link|option|menu|field|box|icon|toggle|switch|please|for me|on (?:the|my) screen|here|there|now|again|is|are)$",
    re.I,
)


def pinpoint_request(utterance: str) -> tuple[bool, str]:
    """(is this a 'show me where' request?, the thing they asked about or '' for it/that)."""
    if not utterance:
        return False, ""
    m = None
    for m in _TRIGGER.finditer(utterance):
        pass  # use the last trigger: "can you pinpoint where is it" -> "where is" -> "it"
    if not m:
        return False, ""
    phrase = utterance[m.end():]
    phrase = re.split(r"[?.!,;]| and | so | because ", phrase, maxsplit=1)[0].strip()
    for _ in range(4):
        phrase = _LEAD.sub("", phrase).strip()
        phrase = _TRAIL.sub("", phrase).strip()
    phrase = re.sub(r"^(?:where\s+(?:is|are)\s+)", "", phrase, flags=re.I).strip()
    if phrase.lower() in _PRONOUNS:
        phrase = ""
    return True, phrase


# ---------- 2. Which on-screen label does that mean? ----------

def _alts(target: str) -> list[str]:
    return [a.strip() for a in (target or "").split("|") if a.strip()]


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9@.]", "", (s or "").lower())


async def resolve_label(sid: str, phrase: str) -> tuple[str, bool]:
    """Map what the customer said to a button's visible text. Returns (label, is_it_on_screen_now)."""
    sess = await state.get_session(sid)
    frame = await ocr.latest_frame(sid)
    items = [i for i in frame["items"] if len(i["text"]) <= 40] if frame else []
    if not phrase:
        # "Where is it?" -> what the AI is waiting for them to click first, then what it last talked about, then the
        # step's button. Seen live: waiting for 'Deepgram - nova-3', the AI's last sentence started "Good, you're on
        # Models...", and the pointer went to Models.
        from . import expect  # local import: avoid cycle
        cur = expect.current(sid)
        cands = []
        if cur and cur.kind in ("click", "typed"):
            cands.append(cur.target or cur.value.partition("=")[0].strip())
        cands += [sess.get("focus_target") or "",
                  (state.current_step(sess, await state.get_guide(sess)) or {}).get("target_text", "")]
        cands = [c for c in cands if c]
        for label in cands:
            if not items or any(ocr.find_text(items, a) for a in _alts(label)):
                return label, True
        return (cands[0], False) if cands else ("", False)
    item = ocr.find_text(items, phrase) if items else None
    if item:
        return item["text"], True
    step = state.current_step(sess, await state.get_guide(sess))
    for alt in _alts((step or {}).get("target_text", "")):
        if _compact(phrase) in _compact(alt) or _compact(alt) in _compact(phrase):
            return step["target_text"], not items
    return phrase, False


def focus_from_reply(reply: str, frame_items: list[dict], step_target: str = "") -> str | None:
    """The first on-screen label the AI mentioned in its reply: that's what 'it' means next turn."""
    text = _compact(reply)
    if not text:
        return None
    best: tuple[int, int, str] | None = None
    labels = [i["text"] for i in frame_items if 3 <= len(_compact(i["text"])) and len(i["text"].split()) <= 4]
    labels += _alts(step_target)
    for label in labels:
        c = _compact(label)
        if len(c) < 4:
            continue
        pos = text.find(c)
        if pos >= 0 and (best is None or pos < best[0] or (pos == best[0] and len(c) > best[1])):
            best = (pos, len(c), label)
    return best[2] if best else None


async def show(sid: str, target: str, why: str) -> None:
    """Draw the pointer on the customer's screen and remember it as the current focus. They asked or got stuck: the
    next instruction is drawn too (expect._visual_left)."""
    if not target:
        return
    from ..llm.tools import point_at_core  # local import: avoid cycle
    from . import expect  # local import: avoid cycle
    await state.update(sid, {"focus_target": target}, publish=False)
    await point_at_core(sid, target, why=why, live=True)
    expect._visual_left[sid] = max(expect._visual_left.get(sid, 0), 1)
    e = expect.current(sid)
    if e and expect.label_match(target, e.target or e.value):
        e.shown = True                              # cleared when it's done


async def show_after_speaking(sid: str, target: str, why: str = "asked") -> None:
    """Point right after the AI has said "Okay, pointing at it now.": wait for its voice to start and stop (the
    meeting page reports it), at most a few seconds, then draw the border. Never before the words."""
    from . import talk  # local import: avoid cycle
    t = talk.get(sid)
    t0 = time.time()
    if not t.known:                                   # no meeting page reporting voices: allow for the line itself
        await asyncio.sleep(1.6)
    else:
        while time.time() - t0 < 2.0 and not (t.ai and t.ai_start >= t0 - 0.2):
            await asyncio.sleep(0.05)                 # the line starts (Agora + Murf take a moment)
        while time.time() - t0 < 4.0 and t.ai:
            await asyncio.sleep(0.05)                 # ...and ends
    await show(sid, target, why)
    await state.add_event(sid, "highlight", f"Pointed at '{target}' {time.time() - t0:.1f} s after saying so")


# ---------- 3. The customer clicked what we highlighted ----------

ACKS = ["Yes, that one.", "That's it.", "Correct."]
_last_click: dict[str, float] = {}
last_ack_at: dict[str, float] = {}


def _matches(target: str, step_target: str) -> bool:
    t = _compact(target)
    return bool(t) and any(t == _compact(a) or t in _compact(a) or _compact(a) in t for a in _alts(step_target))


# ---------- 3b. Clicks that did nothing, and praise only once ----------
# Seen live (call 9234775d): Re-Publish Agent was greyed out, they clicked it 7 times and heard "Yes, that's it!" 4 times.

_praised: dict[str, tuple] = {}          # sid -> (step_index, button) already praised: once per step's button
_greyed_said: dict[str, int] = {}        # sid -> step_index whose greyed-out button was explained


def greyed(sid: str, label: str) -> str | None:
    """The greyed-out control they just clicked (from the page snapshot's states), or None."""
    from ..vision import dom  # local import: avoid cycle
    lab = _compact(label)
    for d in dom.states(sid).get("disabled") or []:
        c = _compact(d)
        if c and lab and (lab == c or (c in lab and len(lab) <= 2 * len(c) + 15)):
            return d
    return None


def praise_once(sid: str, sess: dict, target: str) -> bool:
    """True the first time this button is praised on this step (then never again on the same step)."""
    key = (sess.get("step_index", 0), _compact(target))
    if _praised.get(sid) == key:
        return False
    _praised[sid] = key
    return True


async def on_greyed_click(sid: str, sess: dict, what: str) -> None:
    """They clicked something greyed out: no praise. Once per step, say why it can't be clicked yet and what's next."""
    from ..ws import hub
    await state.add_event(sid, "click", f"Clicked greyed-out '{what}': nothing happens (not praised)")
    await hub.publish(sid, "feedback", {"ok": False, "ts": time.time()})
    idx = sess.get("step_index", 0)
    if _greyed_said.get(sid) == idx or not sess.get("agent_id") or state.listening(sess):
        return
    _greyed_said[sid] = idx
    if not voice.claim(sid, voice.P_REACT, f"greyed:{idx}"):
        return
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if step and step.get("check") and _matches(what, step.get("target_text", "")):
        # The step's own button is greyed out because the step is already done (e.g. nothing new to publish): say so
        # plainly and let the guide move on. No model: in the evals it rambled here ("Hmm... wait... actually").
        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(sess.get("pack_id"))
        frame = await ocr.latest_frame(sid)
        if conn and hasattr(conn, "step_check") and frame and \
                await conn.step_check(step["check"], frame["items"], sess.get("account_id") or ""):
            await voice.say_fast(sid, "It's greyed out because that's already done, so there's nothing to click.",
                                 interrupt=True)            # (translated into the call's language)
            from . import watcher  # local import: avoid cycle
            watcher.step_proven(sid, sess.get("step_index", 0), guide)
            return
    started = time.time()
    from ..llm import brain  # local import: avoid cycle
    note = (f"[Event] The customer clicked '{what}', but it is greyed out (disabled), so nothing happened. Don't praise "
            "them, and don't tell them to click it. At most two short sentences: what blocks it (something still "
            "missing on screen, or nothing new to save or publish because it's already done), then the single next "
            "action, with instruct. If nothing is missing, say it's already done and move on.")
    await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                           who=f"greyed:{idx}", priority=voice.P_REACT, started=started)


async def on_click(sid: str, target: str) -> None:
    now = time.time()
    if now - _last_click.get(sid, 0) < 2:
        return
    _last_click[sid] = now
    sess = await state.get_session(sid)
    if not sess or sess["mode"] not in ("guiding", "waiting_expert"):
        return
    what = greyed(sid, target)
    if what:
        await on_greyed_click(sid, sess, what)
        return
    await state.add_event(sid, "click", f"Customer clicked '{target}'")
    from ..ws import hub
    from . import clips  # local import: avoid cycle
    if praise_once(sid, sess, target) and voice.claim(sid, voice.P_REACT, "click"):
        last_ack_at[sid] = time.time()
        await hub.publish(sid, "feedback", {"ok": True, "ts": now})
        await voice.cut_in(sid)      # mid-sentence? stop at once (the page mutes it right away), then thank them
        if not await clips.play(sid, "ok"):
            await voice.say(sid, random.choice(ACKS), interrupt=True)

    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if step and _matches(target, step.get("target_text", "")) and \
            (step.get("success_text") or step.get("test_id") or step.get("check") or step.get("url_done")):
        return  # the step's own check (watcher / tab address) confirms it and says what's next: one voice
    fire(_continue_after_click(sid, target))


async def _continue_after_click(sid: str, target: str) -> None:
    """Once the page has changed after the click (not a fixed wait), say what changed and the next single instruction,
    sentence by sentence as Claude writes it. Dropped if anything else spoke meanwhile (a popup line, the guide)."""
    started = time.time()
    before = (await ocr.latest_frame(sid) or {}).get("text")
    t0 = time.time()
    while time.time() - t0 < 1.2:                     # the page snapshot / shared screen shows the change (~0.2-0.4 s)
        await asyncio.sleep(0.1)
        f = await ocr.latest_frame(sid)
        if f and f.get("text") != before:
            break
    from ..llm import brain  # local import: avoid cycle
    note = (f"[Event] The customer just clicked '{target}', which you highlighted. They were already thanked. "
            "Look at the screen now: in one short sentence give the next single instruction, and call instruct for it. "
            "If this finished the current step, call mark_step_done first.")
    await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                           who="click", priority=voice.P_REACT, started=started)   # the same moment as the thanks


# ---------- 4. Any click: say at once whether it was the right one ----------

_fb_at: dict[str, float] = {}
_fb_said: dict[str, tuple[str, float]] = {}


async def on_customer_click(sid: str, label: str, nav: bool) -> None:
    """Instant right/wrong for what they just clicked (no model): the step's own target -> "Yes, that one.";
    something on the way there (ok_clicks) -> nothing; another link/tab/menu item in the right app -> "Not that
    one. <the step, short>". Clicks in fields and dropdowns never get here (the extension skips them)."""
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
        return
    step = state.current_step(sess, await state.get_guide(sess))
    if not step:
        return
    now = time.time()
    if _matches(label, step.get("target_text", "")):
        what = greyed(sid, label)
        if what:
            await on_greyed_click(sid, sess, what)
            return
        if now - _fb_at.get(sid, 0) < 2 or not praise_once(sid, sess, step.get("target_text", "")):
            return
        _fb_at[sid] = now
        last_ack_at[sid] = now
        await state.add_event(sid, "click", f"Right click: '{label}'")
        from ..ws import hub
        from . import clips  # local import: avoid cycle
        await hub.publish(sid, "feedback", {"ok": True, "ts": now})
        if not voice.claim(sid, voice.P_REACT, "click"):
            return
        await voice.cut_in(sid)
        if not await clips.play(sid, "ok"):
            await voice.say(sid, random.choice(ACKS), interrupt=True)
        return
    if _matches(label, step.get("ok_clicks", "")) or not nav:
        return
    from . import apps  # local import: avoid cycle
    if step.get("app") and apps.current(sid) not in (None, step["app"]):
        return                                        # wrong tab altogether: apps.py says that
    prev = _fb_said.get(sid)
    if prev and prev[0] == _compact(label) and now - prev[1] < 8:
        return
    from .watcher import spoken  # local import: avoid cycle
    from ..ws import hub
    from . import clips, expect  # local import: avoid cycle
    if not voice.claim(sid, voice.P_REACT, "wrong"):
        return
    _fb_said[sid] = (_compact(label), now)
    _fb_at[sid] = now
    await hub.publish(sid, "feedback", {"ok": False, "ts": now})     # a red cross where they clicked
    await state.add_event(sid, "click", f"Wrong click: '{label}'")
    await voice.cut_in(sid)
    await expect.show_now(sid)                                       # unsure where it is: now it's drawn
    if await clips.play(sid, "wrong"):
        await voice.say_fast(sid, spoken(step), interrupt=True)      # right after "Oops, not that one." (prepared)
    else:
        await voice.say(sid, f"Not that one. {spoken(step)}", interrupt=True)


# ---------- 5. The mouse rests on the button we pointed at, but no click ----------

_hover_said: dict[str, str] = {}


async def on_hover(sid: str, label: str) -> None:
    """Like a person watching: "Yes, that one. Click it." (once per button)."""
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
        return
    from . import clips, talk  # local import: avoid cycle
    if _hover_said.get(sid) == _compact(label) or talk.get(sid).ai or talk.get(sid).customer:
        return
    _hover_said[sid] = _compact(label)
    await state.add_event(sid, "hover", f"Mouse on '{label}' without clicking: encouraged them")
    if not await clips.play(sid, "hover"):
        await voice.say(sid, "Yes, that one. Click it.")
