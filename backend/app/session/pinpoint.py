"""Pinpointing on the customer's real screen (border drawn by the extension) + click acknowledgements.

Rules (from Rujal): the border appears ONLY when the customer asks ("can you pinpoint where it is?",
"where is Settings?", "I can't find it"). No arrow, no hover text. When they click the bordered element,
the AI thanks them and moves forward.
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
    if not phrase:   # "where is it?" -> what we were just talking about
        label = sess.get("focus_target") or (state.current_step(sess, await state.get_guide(sess)) or {}).get("target_text", "")
        return label, bool(label) and (not items or any(ocr.find_text(items, a) for a in _alts(label)))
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
    """Draw the border on the customer's screen and remember it as the current focus."""
    if not target:
        return
    from ..llm.tools import point_at_core  # local import: avoid cycle
    await state.update(sid, {"focus_target": target}, publish=False)
    await point_at_core(sid, target, why=why, live=True)


# ---------- 3. The customer clicked what we highlighted ----------

ACKS = ["Thanks for clicking! Let's move forward.", "Great, thanks for clicking. Let's keep going.",
        "Perfect, got it. Let's move forward."]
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
    await voice.cut_in(sid)          # mid-sentence? stop at once (the page mutes it right away), then thank them
    await voice.say(sid, random.choice(ACKS), interrupt=True)

    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if step and _matches(target, step.get("target_text", "")) and (step.get("success_text") or step.get("test_id")):
        return  # the screen check (watcher) confirms this step and says what's next
    fire(_continue_after_click(sid, target))


async def _continue_after_click(sid: str, target: str) -> None:
    """Let the screen update after the click, then say what changed and give the next single instruction."""
    await asyncio.sleep(1.8)
    from ..llm import brain  # local import: avoid cycle
    note = (f"[Event] The customer just clicked '{target}', which you highlighted. They were already thanked. "
            "Look at the screen now: in one or two short sentences, say what changed and give the next single "
            "instruction (with why, if it helps). "
            "If this finished the current step, call mark_step_done first.")
    text = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": note}], event=True)]).strip()
    if text:
        await voice.say_only(sid, text, interrupt=False)   # queue after the thank-you; transcript already added
