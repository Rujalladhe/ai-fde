"""Pinpointing on the customer's real screen (drawn by the extension) + click acknowledgements.

Since 2026-11-19 (Rujal: "treat them like a 5-year-old"), every instruction is drawn on the page as it's said
(session/expect.py: arrow, red circle, label). This module still handles "where is it?" ("Okay, pointing at it
now." + the pointer again), right/wrong clicks on guide steps (with a green tick / red cross on the page and an
instant Murf clip), and the mouse resting on the right button ("Yes, that one. Click it.").
"""
import asyncio
import re
import time

from ..vision import ocr
from ..ws import fire
from . import state, voice

# ---------- 1. "Where is X?" detection (runs before the model: instant, free) ----------

_TRIGGER = re.compile(
    r"(?:where\s+(?:is|are|was)|where's|where\s+(?:it|that|this)\s+(?:is|was)|where\s+it's|"
    r"where\s+do\s+i\s+(?:find|click|enter|put|type|go|see)|"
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


# "<thing> kahan hai" / "<thing> कहाँ है" / "point karo <thing>": Hinglish and Hindi put the thing first.
_THING_WHERE = re.compile(r"^\s*(?:(?:mujhe|ye|yeh|wo|woh|vo|the|ek|मुझे|ये|यह|वो|वह)\s+)?(?P<thing>[^?.!,]{2,40}?)\s+"
                          r"(?:kahan|kahaan|kaha|kidhar|kahan\s*pe|कहाँ|कहां|किधर)(?![\w\u0900-\u097F])", re.I)


# "point kar do" / "आप पॉइंट कर सकते हो?" / "दिख नहीं रहा": show what we're talking about (any length of sentence).
_POINT_HI = re.compile(r"पॉइंट|पोइंट|\bpoint\s*(kar|karo|kariye|kijiye|kar\s*do|kar\s*dijiye)\b|"
                       r"दिख\s*(रहा|रही)\s*नहीं|नहीं\s*दिख|\bdikh\s*(raha|rahi)?\s*(nahi|nahin)\b", re.I)


def pinpoint_request(utterance: str) -> tuple[bool, str]:
    """(is this a 'show me where' request?, the thing they asked about or '' for it/that)."""
    if not utterance:
        return False, ""
    m = _THING_WHERE.search(utterance)
    if m:
        thing = m.group("thing").strip()
        return True, "" if thing.lower() in _PRONOUNS or len(thing) < 3 else thing
    if _POINT_HI.search(utterance):
        return True, ""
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


_VAGUE = re.compile(r"^(?:the\s+)?(?:button|thing|option|place|one|link|tab|it|this|that|there)$", re.I)


def alias(step: dict | None, text: str) -> str:
    """What a word for an icon means on this step's page ("also_called": [["slider|sliders|settings icon", "Open ASR
    settings"]]): the sliders icon has no visible text, only its label, so "the slider" must find that label."""
    t = _compact(text)
    for pair in (step or {}).get("also_called") or []:
        if len(pair) == 2 and any(_compact(w) and _compact(w) in t for w in pair[0].split("|")):
            return pair[1]
    return ""


async def resolve_label(sid: str, phrase: str) -> tuple[str, bool]:
    """Map what the customer said to a button's visible text. Returns (label, is_it_on_screen_now).
    Only what was asked about (Rujal, 82d4f657: asked for the slider, got 'Models'): "where is it?" is what the AI is
    waiting for them to do right now, never another label from its last sentence or another part of the step; a thing
    they name ("the slider") is that thing."""
    from . import expect  # local import: avoid cycle
    sess = await state.get_session(sid)
    frame = await ocr.latest_frame(sid)
    ours = bool(frame and frame.get("ours"))      # the meeting page is in front: nothing can be pointed at there
    items = [i for i in frame["items"] if len(i["text"]) <= 40] if frame and not ours else []
    step = state.current_step(sess, await state.get_guide(sess))
    e = expect.current(sid)
    waiting = (e.target or e.value) if e and not e.done and e.kind in ("click", "typed") else ""
    if sess.get("mode") == "done":
        waiting, step = "", None                    # the guide is over: "where is it?" is what we talked about last
    if waiting and e.say and not phrase:
        named = alias(step, e.say)                  # "Click the sliders icon ..." -> the sliders icon itself
        if named and named not in _alts(waiting):
            waiting = f"{named}|{waiting}"

    def visible(label: str) -> bool:
        return bool(label) and (not items or any(ocr.find_text(items, a) for a in _alts(label)))
    if not phrase or _VAGUE.match(phrase):   # "where is it?" -> what we're waiting for them to do
        label = waiting or sess.get("focus_target") or (step or {}).get("target_text", "")
        return label, not ours and (visible(label) or (bool(waiting) and label == waiting))
    named = alias(step, phrase)
    if named:                                       # "the slider" -> the sliders icon (no visible text of its own)
        return named, not ours
    item = ocr.find_text(items, phrase) if items else None
    if item:
        return item["text"], True
    if waiting and (e.say and _compact(phrase) in _compact(e.say) or
                    any(_compact(phrase) in _compact(a) or _compact(a) in _compact(phrase) for a in _alts(waiting))):
        return waiting, not ours                    # the thing the AI just told them to click, in their words
    for alt in _alts((step or {}).get("target_text", "")):
        if _compact(phrase) in _compact(alt) or _compact(alt) in _compact(phrase):
            return alt, not items                   # that one thing, not every target of the step
    return phrase, False


_ACTION = re.compile(r"\b(click|open|select|choose|pick|press|tap|type|go to|switch to|set|change)\b", re.I)


def focus_from_reply(reply: str, frame_items: list[dict], step_target: str = "", step: dict | None = None) -> str | None:
    """What 'it' means next turn: the thing in the AI's last instruction ("Good, you're on the Models tab. Click the
    sliders icon on the Deepgram row." -> the sliders icon, not 'Models'), else the first label it mentioned."""
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", reply or "") if x.strip()]
    acts = [x for x in sentences if _ACTION.search(x)]
    for chunk in ([acts[-1]] if acts else []) + [reply or ""]:
        named = alias(step, chunk)
        if named:
            return named
        hit = _first_label(chunk, frame_items, step_target)
        if hit:
            return hit
    return None


def _first_label(reply: str, frame_items: list[dict], step_target: str = "") -> str | None:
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
    """Point as the AI says "Okay, pointing at it now.": the arrow appears when its voice starts (the meeting page
    reports it), not after the line plus the page's 0.7 s quiet window (Rujal, 8e9b1b94: "after speaking it should
    show at once"). Never before the words start: at most 1.2 s, or 0.5 s when no meeting page is reporting."""
    from . import talk  # local import: avoid cycle
    t = talk.get(sid)
    t0 = time.time()
    if not t.known:                                   # no meeting page reporting voices: the line is on its way
        await asyncio.sleep(0.5)
    else:
        while time.time() - t0 < 1.2 and not (t.ai and t.ai_start >= t0 - 0.2):
            await asyncio.sleep(0.05)                 # the line starts (Agora + Murf take a moment)
    await show(sid, target, why)
    await state.add_event(sid, "highlight", f"Pointed at '{target}' {time.time() - t0:.1f} s after saying so")


# ---------- 3. The customer clicked what we highlighted ----------

def next_after(step: dict | None, label: str) -> str:
    """The guide's own next line after clicking `label` ("next_after": [["Agents|My Agents", "Now click PizzaCo
    Hindi Bot."], ...]): a first-timer is walked through every click, right after it, without a model."""
    got = _compact(label)
    for pair in (step or {}).get("next_after") or []:
        if len(pair) != 2:
            continue
        # Stricter than _matches: "Agents" must not match "Agent Studio" (a different click, a different next line).
        for alt in pair[0].split("|"):
            a = _compact(alt)
            if a and (got == a or (len(a) >= 8 and a in got)):
                return pair[1]
    return ""
_last_click: dict[str, float] = {}
last_ack_at: dict[str, float] = {}


def _matches(target: str, step_target: str) -> bool:
    t = _compact(target)
    return bool(t) and any(t == _compact(a) or t in _compact(a) or _compact(a) in t for a in _alts(step_target))


async def on_click(sid: str, target: str) -> None:
    now = time.time()
    if now - _last_click.get(sid, 0) < 2:
        return
    _last_click[sid] = now
    sess = await state.get_session(sid)
    if not sess or sess["mode"] not in ("guiding", "waiting_expert"):
        return
    await state.add_event(sid, "click", f"Customer clicked '{target}'")
    last_ack_at[sid] = time.time()
    from ..ws import hub
    from . import clips  # local import: avoid cycle
    await hub.publish(sid, "feedback", {"ok": True, "ts": now})
    from . import expect  # local import: avoid cycle
    if voice.claim(sid, voice.P_REACT, "click"):
        await voice.cut_in(sid)      # mid-sentence? stop at once (the page mutes it right away), then react
        await expect.ack(sid)

    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    line = next_after(step, target)
    if line:
        await voice.say_fast(sid, line)               # the guide knows what comes after this click: at once
        return
    if step and _matches(target, step.get("target_text", "")) and \
            (step.get("success_text") or step.get("test_id") or step.get("check") or step.get("url_done")):
        # The step's own check (watcher / tab address) confirms it and says what's next: one voice. If it doesn't
        # (the click only opened a panel), the AI still carries on instead of going quiet.
        fire(expect.keep_going(sid, now, f"They clicked '{target}', the button you pointed at."))
        return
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
    from . import expect  # local import: avoid cycle
    note = (f"[Event] The customer just clicked '{target}', which you highlighted. They already heard a short "
            "reaction: don't thank or praise them again. Look at the screen now: in one short sentence give the next "
            "single instruction, and call instruct for it. If this finished the current step, call mark_step_done first.")
    expect._following.add(sid)
    try:
        said = await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                                      who="click", priority=voice.P_REACT, started=started)   # same moment as the ack
    finally:
        expect._following.discard(sid)
    if not said.strip():
        fire(expect.keep_going(sid, started, f"They clicked '{target}', the button you pointed at.", wait=0.0))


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
    line = next_after(step, label)
    on_target = _matches(label, step.get("target_text", ""))
    if on_target or line:
        # The step's button, or a click on the way that the guide knows what comes after ("Agents" -> "Now click
        # PizzaCo Hindi Bot."): react at once and say what's next, no need for them to say "I clicked it".
        if now - _fb_at.get(sid, 0) < 2:
            return
        _fb_at[sid] = now
        last_ack_at[sid] = now
        await state.add_event(sid, "click", f"Right click: '{label}'")
        from ..ws import hub
        from . import expect  # local import: avoid cycle
        await hub.publish(sid, "feedback", {"ok": True, "ts": now})
        if not voice.claim(sid, voice.P_REACT, "click"):
            return
        await voice.cut_in(sid)
        await expect.ack(sid)
        if line:
            await voice.say_fast(sid, line)
        else:
            fire(expect.keep_going(sid, now, f"They clicked '{label}', the button for this step."))
        return
    if _matches(label, step.get("ok_clicks", "")):
        # On the way there: no reaction now, but never leave them hanging if nothing follows.
        from . import expect  # local import: avoid cycle
        fire(expect.keep_going(sid, time.time(), f"They clicked '{label}' (on the way to this step's button).",
                               wait=3.5))
        return
    if not nav:
        return
    from . import apps  # local import: avoid cycle
    if step.get("app") and apps.current(sid) not in (None, step["app"]):
        return                                        # wrong tab altogether: apps.py says that
    prev = _fb_said.get(sid)
    if prev and prev[0] == _compact(label) and now - prev[1] < 8:
        return
    from .watcher import spoken  # local import: avoid cycle
    from ..ws import hub
    from . import clips, expect, walk  # local import: avoid cycle
    _fb_said[sid] = (_compact(label), now)
    _fb_at[sid] = now
    before = walk.page_sig(sid)
    await hub.publish(sid, "feedback", {"ok": False, "ts": now})     # a red cross where they clicked
    await state.add_event(sid, "click", f"Wrong click: '{label}'")
    # Look at where it took them before saying anything (Rujal, 3df285eb): another page without this step's button
    # -> Claude looks at the screen and says where they are and the one click back, not the step again.
    await walk.after_click(sid, now, before, nav)
    items = walk.page_items(sid)
    alts = _alts(step.get("target_text", ""))
    if items and alts and before and walk.page_sig(sid) != before and not any(walk.seen(items, a) for a in alts):
        fire(_way_back(sid, label, spoken(step)))
        return
    if not voice.claim(sid, voice.P_REACT, "wrong"):
        return
    await voice.cut_in(sid)
    await expect.show_now(sid)                                       # unsure where it is: now it's drawn
    if await clips.play(sid, "wrong"):
        await voice.say_fast(sid, spoken(step), interrupt=True)      # right after "Oops, not that one." (prepared)
    else:
        await voice.say(sid, f"Not that one. {spoken(step)}", interrupt=True)


async def _way_back(sid: str, label: str, step_line: str) -> None:
    """A wrong click took them to another page (a step without single actions): Claude looks at their screen."""
    from ..llm import brain  # local import: avoid cycle
    started = time.time()
    note = (f"[Event] The customer clicked '{label}' by mistake while you were waiting for them to do this: "
            f"{step_line} That click took them to another page, and what you asked for isn't on it. Look at their "
            "screen now. In one short line: say which page they're on (a few words), then the ONE click that gets "
            "them back on the way, and call instruct for that click. Don't repeat the old instruction.")
    await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                           who="wrong", priority=voice.P_REACT, started=started)


# ---------- 5. The mouse rests on the button we pointed at, but no click ----------

_hover_said: dict[str, str] = {}


async def on_hover(sid: str, label: str) -> None:
    """Like a person watching: "Yes, that one. Click it." (once per button). Also after the fix is done, when they
    asked for more (b1ec54af: the mouse rested on "Create Outbound Campaign", the button pointed at, in silence)."""
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") not in ("guiding", "done") or not sess.get("agent_id") or state.listening(sess):
        return
    from . import clips, talk  # local import: avoid cycle
    if _hover_said.get(sid) == _compact(label) or talk.get(sid).ai or talk.get(sid).customer:
        return
    _hover_said[sid] = _compact(label)
    await state.add_event(sid, "hover", f"Mouse on '{label}' without clicking: encouraged them")
    if not await clips.play(sid, "hover"):
        await voice.say(sid, "Yes, that one. Click it.")
