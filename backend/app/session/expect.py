"""Watch, check, guide: what the AI is waiting for the customer to do, and reacting the way a person would.

Every instruction comes with an expectation: what will happen once it's done ("the tab 'Agent Analytics' closes",
"they click 'Models'", "the address has /models", "'Saved' appears", "they type in 'Email'"). Each action the
extension reports (session/actions.py) is checked against it here, with no model on the way. When it matches, the AI
says a short, varied "Hmm, nice." (an instant Murf clip) and what's next. The customer never has to say "done".

When their hand leaves the mouse and keyboard (1 s without any input after being busy), the AI checks, like a person
watching over their shoulder: it compares the screen now with the screen when it gave the instruction (keyframes),
and says what's next, or exactly what's still missing (on_pause). While their hand is on the mouse it watches quietly.

Conversational by default (Rujal, 2026-11-20): no arrows or circles in the normal flow. The pointer (arrow, red circle,
label; a red tab in the tab strip) appears when it helps: they say they don't understand or ask where, they click the
wrong thing, they look around for a while, or they're stuck (help ladder). POINTER_ALWAYS=true draws every instruction.
A popup that opens with the awaited button in it gets "In the box that opened, click ..." and the pointer moves there.

Guide steps set their expectation automatically; for anything else Claude asks ("close that tab") it calls `instruct`.
One expectation at a time: the latest instruction. Only one part of the AI speaks per moment (voice.claim).
"""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

from ..config import get_settings
from ..ws import fire, hub
from . import actions, clips, keyframes, state

log = logging.getLogger("expect")

KINDS = ("click", "tab_closed", "tab_open", "url", "text", "typed")
TAB_KINDS = ("tab_closed", "tab_open")
_ALIASES = {"close_tab": "tab_closed", "tab_close": "tab_closed", "closed_tab": "tab_closed", "close": "tab_closed",
            "open_tab": "tab_open", "switch_tab": "tab_open", "tab": "tab_open", "switch": "tab_open",
            "tab_switch": "tab_open", "go_to_tab": "tab_open", "type": "typed", "input": "typed", "fill": "typed",
            "appear": "text", "appears": "text", "visible": "text", "screen": "text", "page": "url", "address": "url",
            "press": "click", "tap": "click", "select": "click", "open": "click"}
# After the AI stops talking: bigger arrow, "see the red circle?", simpler words, a close look at what's blocking them.
LADDER_S = (4, 10, 20, 35)
DRIVE_S = 5.0                       # quiet this long after the AI's last line (and no expectation): it takes the lead
WRONG_GAP_S = 4
PAUSE_GAP_S = 5.0                   # at most one pause check this often, and MAX_PAUSE_CHECKS per instruction
MAX_PAUSE_CHECKS = 3
SEARCHING_MS = 2500                 # mouse moving this long without doing anything: they're looking for it
_SHARE = re.compile(r"\b(share|present)\b|screen ?shar|स्क्रीन|शेयर", re.I)
# The AI is working with the customer: guiding them, or the fix is done and they asked for more ("is it published?",
# "how do I make a campaign?"). Rujal, b1ec54af: after "It works!" every click it asked for got no reaction and 48 s
# of silence got nothing, because all of this ran only while "guiding".
LIVE = ("guiding", "done")
_BYE = re.compile(r"\b(bye|goodbye|thank(s| you)|that'?s all|nothing (else|more)|no more|done for (today|now)|"
                  r"dhanyavaad|dhanyawad|shukriya|alvida)\b|धन्यवाद|शुक्रिया|अलविदा", re.I)
_AI_BYE = re.compile(r"\b(bye|goodbye|have a (great|good|nice) (day|evening)|take care)\b|अलविदा", re.I)


def _says_bye(text: str) -> bool:
    """"Okay, thanks, bye." / "That's all." (not "Thank you. How do I make a campaign?")"""
    return bool(_BYE.search(text)) and "?" not in text and len(text.split()) <= 10


def going_on(sess: dict, tr: list[dict]) -> bool:
    """The fix is done: did they carry on (spoke since it finished), without saying goodbye? Only then does the AI take
    the lead after a silence (never after "thanks, bye")."""
    if sess.get("mode") != "done":
        return True
    last_c = next((l for l in reversed(tr) if l["role"] == "customer"), None)
    if not last_c or last_c["ts"] <= (sess.get("finished_at") or 0):
        return False
    last_ai = next((l for l in reversed(tr) if l["role"] == "ai"), None)
    return not _says_bye(last_c["text"]) and not (last_ai and _AI_BYE.search(last_ai["text"]))


@dataclass
class Expect:
    kind: str
    value: str
    target: str = ""              # what is drawn on the page (a button's text); tab kinds mark the tab instead
    say: str = ""                 # the instruction as it was said
    then_say: str = ""            # what to say the moment it's done, when the AI already knows
    source: str = "ai"            # "ai" (Claude's instruct) | "step" (a guide step)
    step_index: int = -1
    step_no: tuple[int, int] | None = None
    set_at: float = field(default_factory=time.time)
    level: int = 0                # how far up the help ladder we are
    paused_until: float = 0.0     # "wait a minute" from the customer
    done: bool = False
    shown: bool = False           # drawn on their screen (pointer / red tab)
    present_at_set: bool = False  # a "text" expectation whose words were already on screen: can't prove anything
    clicked_at: float = 0.0       # a guide step's button was clicked (the step itself finishes on its own check)
    checked_at: float = 0.0       # last pause check
    checks: int = 0
    there: bool = False           # "Are you there?" already asked for this instruction
    before: dict | None = None    # keyframe: the screen when the instruction was given
    new_tab_said: bool = False    # "Now type murf.ai at the top ..." already said for this instruction


_cur: dict[str, Expect] = {}
_wrong_at: dict[str, float] = {}
_visual_left: dict[str, int] = {}   # instructions still to draw because the customer needed it (confused / stuck)


def current(sid: str) -> Expect | None:
    e = _cur.get(sid)
    return e if e and not e.done else None


def drop(sid: str) -> None:
    """Nothing to wait for any more (a step's last action is done: the step's own check moves on)."""
    e = _cur.pop(sid, None)
    if e and e.shown:
        fire(_hide(sid))


def forget(sid: str) -> None:
    _cur.pop(sid, None)
    _wrong_at.pop(sid, None)
    _visual_left.pop(sid, None)
    _always.discard(sid)
    _always_read.discard(sid)


def visual(sid: str) -> bool:
    """Draw instructions on their screen right now? (always, they asked to be shown, or they needed it a moment ago)"""
    e = current(sid)
    return get_settings().pointer_always or sid in _always or _visual_left.get(sid, 0) > 0 or bool(e and e.shown)


def normalize(kind: str) -> str:
    k = re.sub(r"[^a-z_]", "", (kind or "").strip().lower().replace(" ", "_").replace("-", "_"))
    return _ALIASES.get(k, k)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9@.]", "", (s or "").lower())


def _alts(s: str) -> list[str]:
    return [a.strip() for a in (s or "").split("|") if a.strip()]


def label_match(got: str, want: str) -> bool:
    """A click on 'PizzaCo Hindi Bot  Live · 2 days ago' counts for 'PizzaCo Hindi Bot' (and the other way round)."""
    g = _norm(got)
    if not g:
        return False
    for alt in _alts(want):
        a = _norm(alt)
        if a and (g == a or a in g or (g in a and len(g) >= max(3, len(a) // 2))):
            return True
    return False


def describe(e: Expect) -> str:
    v = e.value
    if e.kind == "click":
        return f"click '{_alts(v)[0] if _alts(v) else v}'"
    if e.kind == "tab_closed":
        return f"close the tab '{v}'" if v else "close a tab"
    if e.kind == "tab_open":
        return f"go to the '{v}' tab"
    if e.kind == "url":
        return f"open the page whose address has '{v}'"
    if e.kind == "text":
        return f"get '{_alts(v)[0] if _alts(v) else v}' to show on screen"
    fld, _, want = v.partition("=")
    return f"type in '{fld.strip()}'" + (f" (it should say '{want.strip()}')" if want.strip() else "")


# ---------------- labels drawn on the page (in the customer's language) ----------------

_LABELS: dict[str, dict[str, str]] = {
    "click": {"en": "Click here", "hi": "यहाँ क्लिक कीजिए"},
    "typed": {"en": "Type here", "hi": "यहाँ लिखिए"},
    "text": {"en": "Look here", "hi": "यहाँ देखिए"},
    "tab_open": {"en": "👉 CLICK THIS TAB", "hi": "👉 इस टैब पर क्लिक कीजिए"},
    "tab_closed": {"en": "✕ CLOSE THIS TAB", "hi": "✕ ये टैब बंद कीजिए"},
    "tab_open_hint": {"en": "Click the red tab at the top: {name}", "hi": "ऊपर लाल टैब पर क्लिक कीजिए: {name}"},
    "tab_closed_hint": {"en": "Close this tab: click the small ✕ on it, at the top", "hi": "ये टैब बंद कीजिए: ऊपर इसके छोटे ✕ पर क्लिक कीजिए"},
    "step": {"en": "Step {i} of {n}", "hi": "स्टेप {i} / {n}"},
}
_LINES: dict[str, dict[str, str]] = {
    "look_click": {"en": "Do you see the red circle on your screen? Just click right there.",
                   "hi": "स्क्रीन पर लाल गोला दिख रहा है? बस उसी पर क्लिक कीजिए।"},
    "look_typed": {"en": "See the red box? Click inside it and type.",
                   "hi": "लाल डिब्बा दिख रहा है? उसके अंदर क्लिक करके लिखिए।"},
    "look_tab_open": {"en": "See the red tab at the top of your browser? Click on it.",
                      "hi": "ब्राउज़र में ऊपर लाल टैब दिख रहा है? उस पर क्लिक कीजिए।"},
    "look_tab_closed": {"en": "At the top, on this tab, click the small cross to close it.",
                        "hi": "ऊपर इस टैब पर छोटे क्रॉस पर क्लिक कीजिए, टैब बंद हो जाएगा।"},
    "again": {"en": "Let me say it again: ", "hi": "एक बार फिर से: "},
    "wrong": {"en": "Oops, not that one. ", "hi": "अरे, वो वाला नहीं। "},
    "show_you": {"en": "Let me show you on your screen: the red circle. ", "hi": "देखिए, स्क्रीन पर लाल गोला दिखा दिया है। "},
    "in_popup": {"en": "In the box that opened, click \"{label}\".", "hi": "जो बॉक्स खुला है, उसमें \"{label}\" पर क्लिक कीजिए।"},
    "here_it_is": {"en": "Looking for it? ", "hi": "ढूँढ रहे हैं? "},
    "there": {"en": "Are you there?", "hi": "क्या आप वहाँ हैं?"},
}


async def _text(table: dict, key: str, lang: str | None, **kw) -> str:
    from .. import i18n
    row = table.get(key, {})
    if i18n.is_english(lang):
        out = row.get("en", "")
    else:
        out = row.get((lang or "en").split("-")[0]) or await i18n.translate(row.get("en", ""), lang)
    return out.format(**kw) if kw else out


async def _lang(sid: str) -> str:
    sess = await state.get_session(sid)
    return (sess or {}).get("language") or "en"


# ---------------- setting an expectation (and showing it) ----------------

async def set_expect(sid: str, kind: str, value: str, *, target: str = "", say: str = "", then_say: str = "",
                     source: str = "ai", step_index: int = -1, step_no: tuple[int, int] | None = None,
                     show: bool = True) -> Expect:
    kind = normalize(kind)
    if kind not in KINDS:
        raise ValueError(f"expect must be one of {', '.join(KINDS)}")
    value = (value or "").strip()[:200]
    if not value and kind != "tab_closed":
        raise ValueError("value is required (the button text, tab name, address part, words or field label)")
    old = current(sid)
    e = Expect(kind=kind, value=value, target=(target or "").strip()[:200], say=(say or "").strip()[:400],
               then_say=(then_say or "").strip()[:400], source=source, step_index=step_index, step_no=step_no)
    if kind == "text":
        from ..vision import ocr
        frame = await ocr.latest_frame(sid)
        # Already on screen: its appearing can't prove the instruction was done (seen live: "Hindi" was already
        # there, so "Yes, that's it!" came before they had done anything). A pause check decides instead.
        e.present_at_set = bool(frame and ocr.find_any(frame["items"], value, strict=True))
    _cur[sid] = e
    e.before = await keyframes.capture(sid, "instruction", describe(e))   # the screen as it was when asked
    fire(warm_next(sid, e))                         # what will be said next, made ready while they work on it
    await state.add_event(sid, "expect", f"👀 Waiting for the customer to {describe(e)}",
                          {"kind": kind, "value": value, "source": source})
    await hub.publish(sid, "expect", {"kind": kind, "value": value, "text": describe(e), "source": source,
                                      "ts": e.set_at})
    left = _visual_left.get(sid, 0)
    if show and (get_settings().pointer_always or left > 0 or await drawing_all(sid)):
        if left > 0:
            _visual_left[sid] = left - 1
        await _show(sid, e, old)
    else:
        await _hide(sid)                            # conversational: nothing drawn, and no old pointer left behind
    return e


async def for_step(sid: str) -> Expect | None:
    """The guide moved to a new step (or a guide was chosen): wait for that step, and draw it on the page."""
    from .watcher import spoken  # local import: avoid cycle
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess) if sess else None
    step = state.current_step(sess, guide) if sess else None
    if not step:
        await clear(sid)
        return None
    if step.get("actions"):
        from . import walk  # local import: avoid cycle
        return await walk.begin(sid, sess, guide, step, sess.get("step_index", 0))   # one action at a time
    target = (step.get("target_text") or "").strip()
    if step.get("url_done"):
        kind, value = "url", step["url_done"]
    elif target:
        kind, value = "click", target
    elif step.get("success_text"):
        kind, value = "text", step["success_text"]
    else:
        await clear(sid)
        return None
    idx = sess.get("step_index", 0)
    e = await set_expect(sid, kind, value, target=target, say=spoken(step), source="step", step_index=idx,
                         step_no=(idx + 1, len(guide.get("steps") or [])))
    if step.get("app") and e.shown:
        await mark_app_tab(sid, sess, step["app"])
    return e


async def from_ai(sid: str, kind: str, value: str, target: str = "", say: str = "", then_say: str = "") -> Expect:
    """Claude's `instruct`. If it's the current guide step's own action, the guide's checks finish it (source=step)."""
    if _SHARE.search(f"{value} {target}"):
        raise ValueError("Screen sharing is noticed by itself (the meeting page shows them the Present button): "
                         "don't call instruct for it.")
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess) if sess else None
    step = state.current_step(sess, guide) if sess else None
    k = normalize(kind)
    cur = current(sid)
    if cur and cur.source == "walk" and step and step.get("actions") and \
            (label_match(value, cur.value) or (target and label_match(target, cur.target or cur.value))):
        return cur                                  # the guide is already waiting for exactly this action
    source, idx, step_no = "ai", -1, None
    if step and ((k == "click" and step.get("target_text") and label_match(value, step["target_text"])) or
                 (k == "url" and step.get("url_done") and _norm(value) in _norm(step["url_done"]))):
        source, idx = "step", sess.get("step_index", 0)
        step_no = (idx + 1, len(guide.get("steps") or []))
        target = target or step.get("target_text", "")
        from . import pinpoint  # local import: avoid cycle
        named = pinpoint.alias(step, say)            # "Click the sliders icon ..." -> the icon, not the row's text
        if named and named not in _alts(target):
            target = f"{named}|{target}"
    return await set_expect(sid, k, value, target=target or (value if k in ("click", "typed") else ""), say=say,
                            then_say=then_say if source == "ai" else "", source=source, step_index=idx,
                            step_no=step_no)


def pause(sid: str, seconds: float = 40) -> None:
    e = current(sid)
    if e:
        e.paused_until = time.time() + seconds


async def clear(sid: str) -> None:
    e = _cur.pop(sid, None)
    if e and e.shown:
        await _hide(sid)


async def _hide(sid: str) -> None:
    """Take any pointer and red tab off their screen (a new instruction that isn't drawn mustn't leave the last one's
    pointer behind: seen live, an old arrow stayed on a button behind a popup)."""
    await hub.publish(sid, "unpoint", {"ts": time.time()})
    await hub.publish(sid, "clear_tab", {"ts": time.time()})


# ---------------- "guide me through the arrows": every instruction drawn from now on ----------------
# Rujal (b1ec54af 362 s and 520 s): "visually guide me, like with arrows" / "can you just guide me through the arrows"
# got "Arrows are on the way." and nothing was drawn: the request wasn't recognised (too long for the quick check)
# and Claude had nothing that turns arrows on. Now asking once draws the current instruction at once and every one
# after it, for the rest of the call.
_always: set[str] = set()
_always_read: set[str] = set()


async def show_always(sid: str) -> bool:
    """They asked to be shown: from now on every instruction is drawn (arrow + red circle), the current one right now.
    True if something was drawn now."""
    first = sid not in _always
    _always.add(sid)
    if first:
        await state.update(sid, {"visual": True}, publish=False)        # (kept across a server reload)
        await state.add_event(sid, "intent", "Customer asked to be shown: every instruction is drawn from now on")
    return await show_now(sid)


async def drawing_all(sid: str) -> bool:
    if sid in _always:
        return True
    if sid not in _always_read:
        _always_read.add(sid)
        if ((await state.get_session(sid)) or {}).get("visual"):
            _always.add(sid)
    return sid in _always


async def show_now(sid: str, more: int = 1) -> bool:
    """They need to see it (don't understand, asked where, looked around, clicked wrong): draw the current instruction
    now, and the next `more` instructions too. Returns True if something was drawn."""
    _visual_left[sid] = max(_visual_left.get(sid, 0), more)
    e = current(sid)
    if not e:
        return False
    if e.shown:
        await nudge(sid, 2)
        return True
    await _show(sid, e, None)
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess) if sess else None
    step = state.current_step(sess, guide) if sess else None
    if e.source == "step" and step and step.get("app"):
        await mark_app_tab(sid, sess, step["app"])
    return True


async def _show(sid: str, e: Expect, old: Expect | None) -> None:
    e.shown = True
    lang = await _lang(sid)
    if old and old.kind in TAB_KINDS:
        await hub.publish(sid, "clear_tab", {"ts": time.time()})
    if e.kind in TAB_KINDS:
        tab = actions.find_tab(sid, e.value) if e.value else actions.active_tab(sid)
        if e.kind == "tab_closed" and not e.value:
            tab = actions.active_tab(sid)
        name = actions.tab_name(tab) if tab else e.value
        await hub.publish(sid, "point_tab", {
            "match": e.value, "tab_id": (tab or {}).get("id"), "action": "close" if e.kind == "tab_closed" else "open",
            "group": await _text(_LABELS, e.kind, lang),
            "hint": await _text(_LABELS, f"{e.kind}_hint", lang, name=name), "ts": time.time()})
        return
    target = e.target or (e.value if e.kind in ("click", "typed") else "")
    if not target:
        return
    if e.kind == "typed":
        target = target.partition("=")[0].strip()
    extra = {"label": await _text(_LABELS, "typed" if e.kind == "typed" else "click", lang), "action": e.kind}
    if e.step_no and e.step_no[1] > 1:
        extra["step"] = await _text(_LABELS, "step", lang, i=e.step_no[0], n=e.step_no[1])
    from ..llm.tools import point_at_core  # local import: avoid cycle
    await point_at_core(sid, target, why=e.source, live=True, extra=extra)


async def mark_app_tab(sid: str, sess: dict | None, app_id: str) -> None:
    """The step happens in another app's tab than the one in front: mark that tab red in the tab strip (only when
    instructions are being drawn: conversational calls just say it)."""
    from . import apps  # local import: avoid cycle
    here = apps.current(sid)
    if not here or here == app_id or not sess or not visual(sid):
        return
    pack = await apps._pack(sess["pack_id"])
    app = next((a for a in pack.get("apps") or [] if a["id"] == app_id), None)
    if not app:
        return
    lang = await _lang(sid)
    match = "|".join(x for x in (app.get("url", ""), app.get("name", "")) if x)
    tab = actions.find_tab(sid, match)
    await hub.publish(sid, "point_tab", {
        "match": match, "tab_id": (tab or {}).get("id"), "action": "open",
        "group": await _text(_LABELS, "tab_open", lang),
        "hint": await _text(_LABELS, "tab_open_hint", lang, name=app.get("name", app_id)), "ts": time.time()})


async def nudge(sid: str, level: int) -> None:
    await hub.publish(sid, "nudge", {"level": level, "ts": time.time()})


# ---------------- matching ----------------

def matches(e: Expect, ev: dict) -> bool:
    t = ev.get("type")
    if e.kind == "click":
        return t == "click" and label_match(ev.get("label", ""), e.value)
    if e.kind == "tab_closed":
        return t == "tab_closed" and (not e.value or actions.tab_matches(ev.get("tab"), e.value))
    if e.kind == "tab_open":
        return t in ("tab_active", "url") and ev.get("active", True) and actions.tab_matches(ev.get("tab"), e.value)
    if e.kind == "url":
        url = (ev.get("tab") or {}).get("url", "")
        return t in ("tab_active", "url") and ev.get("active", True) and \
            any(_norm(a) and _norm(a) in _norm(url) for a in _alts(e.value))
    if e.kind == "text":
        if t != "screen" or e.present_at_set:
            return False
        from ..vision import ocr
        return ocr.find_any(ev.get("items") or [], e.value, strict=True) is not None
    if e.kind == "typed":
        fld, _, want = e.value.partition("=")
        return t == "typed" and label_match(ev.get("field", ""), fld.strip()) and \
            (not want.strip() or _norm(want) in _norm(ev.get("value", "")))
    return False


_NEW_TAB = re.compile(r"^((chrome|edge)://newtab|chrome-search://local-ntp|about:(newtab|blank))?/?$", re.I)


async def new_tab(sid: str, tab: dict | None) -> None:
    """They opened a new tab while the AI waits for a site ("Let's open murf.ai in a new tab: click the plus sign at
    the top of your browser."): the next small step at once, what to type there. One action at a time, in detail."""
    e = current(sid)
    if not e or e.kind != "tab_open" or e.new_tab_said:
        return
    site = next((a for a in _alts(e.value) if "." in a and " " not in a), "")
    if not site or not _NEW_TAB.match(((tab or {}).get("url") or "").strip()):
        return
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") not in LIVE or not sess.get("agent_id") or state.listening(sess):
        return
    from . import voice  # local import: avoid cycle
    if not voice.claim(sid, voice.P_REACT, "new-tab"):
        # The instruction itself was a moment ago (quick hands): once that moment has passed, if they're still on
        # the blank tab, say it then.
        await asyncio.sleep(voice.CLAIM_S)
        still = actions.active_tab(sid) or {}
        if current(sid) is not e or e.new_tab_said or not _NEW_TAB.match((still.get("url") or "").strip()) \
                or not voice.claim(sid, voice.P_REACT, "new-tab"):
            return
    e.new_tab_said = True
    await state.add_event(sid, "expect", f"A new tab is open: told them what to type there ({site})")
    await voice.say(sid, f"Good. Now type {site} in the bar at the top of the new tab, and press Enter.",
                    interrupt=True)


async def on_event(sid: str, ev: dict) -> bool:
    """An action happened. True if it was what the AI asked for and the AI's own reaction is on its way.
    For a guide step, the guide's checks (watcher / pinpoint / apps) react instead, so this returns False."""
    e = current(sid)
    if not e or e.source == "walk" or not matches(e, ev):
        return False                                # (a step's single actions: session/walk.py reacts)
    if e.source == "step" and e.kind == "click":
        # The guide step's button was clicked; the step finishes on its own check (watcher / pinpoint say it). Keep
        # waiting for it, so a popup that opens next ("Re-Publish Agent" again) or a pause is still handled.
        e.clicked_at = time.time()
        await hub.publish(sid, "feedback", {"ok": True, "ts": time.time()})
        return False
    e.done = True
    if _cur.get(sid) is e:
        _cur.pop(sid, None)
    fire(_on_done(sid, e, ev))
    return e.source == "ai"


async def _on_done(sid: str, e: Expect, ev: dict) -> None:
    try:
        took = time.time() - e.set_at
        await state.add_event(sid, "done", f"✓ The customer did it: {describe(e)} ({took:.1f} s after asking)")
        await hub.publish(sid, "feedback", {"ok": True, "ts": time.time()})
        if e.shown:
            await _hide(sid)
        fire(keyframes.capture(sid, "done", describe(e)))
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") not in LIVE or state.listening(sess) or not sess.get("agent_id"):
            return
        if e.source == "step":
            # Tab-level steps are proven by the tab itself; clicks and screens by the guide's own checks.
            if e.kind in TAB_KINDS + ("url",) and sess.get("step_index") == e.step_index:
                from . import watcher  # local import: avoid cycle
                watcher.step_proven(sid, e.step_index, await state.get_guide(sess))
            return
        await react_done(sid, e)
    except Exception:
        log.exception("reacting to a finished instruction failed")


async def ack(sid: str) -> bool:
    """The short, varied reaction to a right move ("Hmm, nice." / "Oh yeah."), at once. Skipped when one was heard a
    moment ago (then the next instruction comes straight away: no "nice, nice, nice"). True if one was played/said."""
    from . import voice  # local import: avoid cycle
    if not clips.ack_due(sid):
        return False
    if await clips.play(sid, "ok"):
        return True
    text = await clips.phrase(sid, "ok")
    clips.used_ack(sid)
    await state.add_transcript(sid, "ai", text)
    await voice.say_only(sid, text, interrupt=True)
    return True


_OWN_OPENER = re.compile(r"^\s*(great|nice|good|okay|ok|perfect|awesome|oh yeah|hmm|yes|alright|right|excellent|"
                         r"well done|cool|done)\b", re.I)


async def react_done(sid: str, e: Expect) -> None:
    """Like a person watching: a short "Hmm, nice." at once, then what's next."""
    from . import pinpoint, voice, watcher  # local import: avoid cycle
    if sid in watcher._busy or not voice.claim(sid, voice.P_REACT, "done"):
        return
    started = time.time()
    pinpoint.last_ack_at[sid] = started
    await voice.cut_in(sid)
    due = clips.ack_due(sid) and not _OWN_OPENER.match(e.then_say or "")   # ("Great. Click ..." has its own)
    if not e.then_say:
        from . import walk  # local import: avoid cycle
        if await walk.walking(sid):
            # Something extra the AI asked for ("close that dropdown") is done: back to the step's own action, in one
            # line ("Nice. Click the sliders icon on the Murf row."), not a new guess from Claude.
            prefix = ""
            if due:
                prefix = f"{clips.ack_en(sid)} "
                clips.used_ack(sid)
            if await walk.resume(sid, prefix):
                return
    if e.then_say:
        line = f"{await clips.phrase(sid, 'ok')} {e.then_say}" if due else e.then_say
        if clips.ready(sid, line):                  # prepared while they were doing it: heard in ~0.1 s
            if due:
                clips.used_ack(sid)
            await voice.say_fast(sid, line, interrupt=True, translate=False)
            fire(plan_next(sid, e.then_say))
            return
    secs = await clips.play(sid, "ok") if due else 0.0
    ack_text = ""
    if due and not secs:
        ack_text = await clips.phrase(sid, "ok")
        clips.used_ack(sid)
    if e.then_say:
        if secs:
            await asyncio.sleep(max(0.0, secs - 0.7))      # the clip is nearly over by the time Agora speaks
        line = f"{ack_text} {e.then_say}".strip()
        await state.add_transcript(sid, "ai", e.then_say if secs else line)
        await voice.say_only(sid, line, interrupt=True)
        fire(plan_next(sid, e.then_say))
        return
    if ack_text:
        await state.add_transcript(sid, "ai", ack_text)
        await voice.say_only(sid, ack_text, interrupt=True)
    await _settled(sid)                             # look at the page after it has changed, not the old one
    from ..llm import brain  # local import: avoid cycle
    note = (f"[Event] The customer just did what you asked: {describe(e)}. They already heard a short reaction "
            "(\"Hmm, nice.\"): don't thank or praise them again. Look at the screen and give the next single "
            "instruction, one short sentence (and call instruct for it). If everything is done, say so.")
    _following.add(sid)
    try:
        said = await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                                      who="done", priority=voice.P_REACT, started=started)
    finally:
        _following.discard(sid)
    if not said.strip():
        # Seen live (785e13b1, 431 s): Claude's follow-up came back empty and the call went quiet for 20 s.
        fire(keep_going(sid, started, f"They just did what you asked: {describe(e)}.", wait=0.0))


# ---------------- never go quiet after a reaction ----------------
KEEP_GOING_S = 2.5          # after "Hmm, nice." nothing else said this long (and nobody talking): carry on
_following: set[str] = set()   # a follow-up (Claude writing the next instruction) is on its way: don't add another


async def keep_going(sid: str, since: float, what: str, wait: float = KEEP_GOING_S) -> None:
    """A person guiding you never stops after "nice": they say what's next. If, after a reaction at `since`, nothing
    else was said (the follow-up came back empty or was dropped, or a click on the way had no line), the AI carries
    on by itself: the instruction it set but nobody heard, else Claude's next step, else the guide step again."""
    try:
        from . import talk, voice, watcher  # local import: avoid cycle
        if wait:
            await asyncio.sleep(wait)
        for _ in range(12):                         # wait (up to ~6 s) for talking / a busy hand / a follow-up
            sess = await state.get_session(sid)
            if not sess or sess.get("mode") not in LIVE or not sess.get("agent_id") or state.listening(sess) \
                    or sess.get("phase") == "confirm" or not sess.get("screen_shared"):
                return
            tr = sess.get("transcript") or []
            if any(line["ts"] > since and (line["role"] != "ai" or not clips.is_ack(line["text"])) for line in tr):
                return                              # something real was said (or they spoke): not quiet
            if sid in watcher._busy or sid in _following or talk.get(sid).customer or talk.ai_busy(sid, tr) \
                    or actions.busy(sid):
                await asyncio.sleep(0.5)
                continue
            break
        else:
            return
        if not voice.claim(sid, voice.P_REACT, "keep"):
            return
        await state.add_event(sid, "drive", "Nothing was said after the reaction: the AI carries on")
        e = current(sid)
        if e and e.say and not e.done and e.set_at >= since - 1:
            await voice.say_fast(sid, e.say, translate=False)   # the instruction it set but nobody heard
            return
        from . import walk  # local import: avoid cycle
        if await walk.walking(sid):
            await walk.resume(sid)                  # a step's single actions: the one being waited for, not a guess
            return
        from ..llm import brain  # local import: avoid cycle
        note = (f"[Event] {what} Nothing has been said since. Look at the screen now and give the next single "
                "instruction in one short sentence (call instruct for it). Don't thank or praise them again.")
        _following.add(sid)
        try:
            said = await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                                          who="keep", priority=voice.P_REACT)
        finally:
            _following.discard(sid)
        if not said.strip():
            step = state.current_step(sess, await state.get_guide(sess))
            if step:
                await voice.say_fast(sid, watcher.spoken(step, sid))
    except Exception:
        log.exception("carrying on after a reaction failed")


async def _settled(sid: str, max_s: float = 1.5) -> None:
    """Wait until the screen has updated after an action (a new page snapshot or frame), at most max_s. Seen live:
    Claude looked right after a click, saw the old screen, and said "the Models tab hasn't opened yet". When the
    click changed the address, only a view of the NEW page counts (125f6af2: a view of the page they had just left
    arrived first, and Claude said "the click didn't open yet, click it once more")."""
    from ..vision import ocr
    before = (await ocr.latest_frame(sid) or {}).get("ts", 0)
    t0 = time.time()
    while time.time() - t0 < max_s:
        await asyncio.sleep(0.05)
        f = await ocr.latest_frame(sid)
        if not f or f.get("ts", 0) <= before:
            continue
        front = ((actions.active_tab(sid) or {}).get("url") or "").split("#")[0]
        if f.get("source") == "page" and front and (f.get("url") or "").split("#")[0] != front:
            continue                            # the page they've just left: the new one is on its way
        await asyncio.sleep(0.1)                # let it finish drawing
        return


async def plan_next(sid: str, said: str) -> None:
    """The AI said an instruction without setting what to watch for (its prepared next line, or it forgot to call
    instruct): work it out from the words and the screen, so this one is reacted to the moment it's done too."""
    try:
        from ..llm import brain  # local import: avoid cycle
        plan = await brain.plan_expect(sid, said)
        if plan and plan.get("expect") and plan.get("value"):
            await from_ai(sid, plan["expect"], plan["value"], target=plan.get("target", ""), say=said)
    except Exception as ex:
        log.warning("could not plan what to watch for: %s", ex)


async def on_wrong_click(sid: str, ev: dict) -> bool:
    """A navigation click that isn't what the AI (not a guide step) asked: say so at once and point again."""
    e = current(sid)
    if not e or e.source != "ai" or e.kind != "click" or ev.get("type") != "click" or not ev.get("nav"):
        return False
    now = time.time()
    if now - _wrong_at.get(sid, 0) < WRONG_GAP_S:
        return False
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
        return False
    step = state.current_step(sess, await state.get_guide(sess))
    if step and (label_match(ev.get("label", ""), step.get("target_text", "")) or
                 label_match(ev.get("label", ""), step.get("ok_clicks", ""))):
        return False                                # on the guide's own way there (seen live: "Streaming Voices")
    from . import voice  # local import: avoid cycle
    if not voice.claim(sid, voice.P_REACT, "wrong"):
        return False
    _wrong_at[sid] = now
    await hub.publish(sid, "feedback", {"ok": False, "ts": now})
    await state.add_event(sid, "click", f"Wrong click: '{ev.get('label', '')}' (asked: {describe(e)})")
    await voice.cut_in(sid)
    secs = await clips.play(sid, "wrong")
    lang = (sess.get("language") or "en")
    line = (("" if secs else await _text(_LINES, "wrong", lang)) + (e.say or describe(e))).strip()
    await show_now(sid)                              # unsure where it is: now it's drawn
    await voice.say_fast(sid, line, interrupt=True, translate=False)   # right after the clip (prepared: instant)
    return True


async def verify_now(sid: str) -> bool | None:
    """The customer says "done": can we see that it is? True / False / None (can't tell from here)."""
    e = current(sid)
    if not e:
        return None
    if e.kind == "tab_closed":
        if not actions.tabs_known(sid) or not e.value:
            return None
        return actions.find_tab(sid, e.value) is None
    if e.kind == "tab_open":
        t = actions.active_tab(sid)
        return actions.tab_matches(t, e.value) if t else None
    if e.kind == "url":
        t = actions.active_tab(sid)
        return any(_norm(a) in _norm(t.get("url", "")) for a in _alts(e.value)) if t else None
    if e.kind == "text":
        from ..vision import ocr
        frame = await ocr.latest_frame(sid)
        return (ocr.find_any(frame["items"], e.value, strict=True) is not None) if frame else None
    return None


async def complete(sid: str, why: str = "") -> bool:
    """Treat the current expectation as done (it was verified another way)."""
    e = current(sid)
    if not e:
        return False
    e.done = True
    _cur.pop(sid, None)
    fire(_on_done(sid, e, {"type": "verified", "why": why}))
    return True


# ---------------- a customer who seems lost: more help, step by step ----------------

async def tick(sid: str) -> None:
    """Every couple of seconds while guiding (watcher loop)."""
    e = current(sid)
    if not e:
        return
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") not in LIVE or not sess.get("agent_id") or state.listening(sess):
            return
        if not sess.get("screen_shared"):
            return
        if e.source in ("step", "walk") and sess.get("step_index") != e.step_index:
            _cur.pop(sid, None)                     # the guide moved on another way
            return
        tr = sess.get("transcript") or []
        last_customer = next((l["ts"] for l in reversed(tr) if l["role"] == "customer"), 0.0)
        lang = sess.get("language") or "en"
        if not e.there and await _are_you_there(sid, sess, e, tr, last_customer, lang):
            return
        if actions.busy(sid):
            return                                  # their hand is on the mouse / keyboard: watch quietly
        t0 = max(e.set_at, _ai_done_at(sid, tr), actions.last_action_at(sid), last_customer, e.paused_until,
                 e.checked_at)
        idle = time.time() - t0
        if e.level >= len(LADDER_S) or idle < LADDER_S[e.level]:
            return
        if e.level == 0:
            if e.shown:
                await nudge(sid, 1)                 # silent: the arrow grows and bounces harder
            e.level = 1
            return
        if e.level == 1:
            # Stuck: now it's shown on their screen (conversational calls draw nothing until here).
            kind = e.kind if e.kind in ("typed", "tab_open", "tab_closed") else "click"
            line = await _text(_LINES, f"look_{kind}", lang) if e.shown else \
                (await _text(_LINES, "show_you", lang) + (e.say or "")).strip()
            if await _say_if_quiet(sid, sess, line, first=lambda: show_now(sid)):   # the arrow first, then the words
                e.level = 2
            return
        if e.level == 2:
            step = state.current_step(sess, await state.get_guide(sess)) if e.source == "step" else None
            simpler = (step or {}).get("simpler_hint") or e.say
            if not simpler:
                e.level = 3
                return
            from .. import i18n
            if step and step.get("simpler_hint") and not i18n.is_english(lang):
                simpler = await i18n.translate(simpler, lang)
            if await _say_if_quiet(sid, sess, await _text(_LINES, "again", lang) + simpler):
                await _show(sid, e, None)           # point again (it may have scrolled away)
                await nudge(sid, 2)
                e.level = 3
            return
        if e.level == 3:
            from . import observer  # local import: avoid cycle
            seen = await observer.inspect(sid, f"The customer has been stuck for a while. They were asked to "
                                               f"{describe(e)}. Is something on screen blocking them (a greyed-out "
                                               "button, an empty required field, a popup, a loading spinner, the "
                                               "wrong page)?")
            text = seen or "Still with me? I can bring in a person from the team if you'd like."
            from .. import i18n
            if not i18n.is_english(lang):
                text = await i18n.translate(text, lang)
            if await _say_if_quiet(sid, sess, text):
                e.level = 4
    except Exception:
        log.exception("help ladder failed")


THERE_S = 7.0           # no talk and no clicks this long after the AI's line: "Are you there?" (Rujal, 8e9b1b94)


async def _are_you_there(sid: str, sess: dict, e: Expect, tr: list[dict], last_customer: float, lang: str) -> bool:
    """7 s after the AI finished saying what to do, with no click, typing or tab change and not a word from them
    (recognised or not): "Are you there?", once per instruction. A moving mouse doesn't count (Rujal's choice)."""
    from . import talk  # local import: avoid cycle
    t = talk.get(sid)
    if t.customer or t.ai:
        return False
    heard = max(last_customer, t.customer_end if t.known else 0.0)
    quiet_since = max(e.set_at, _ai_done_at(sid, tr), actions.last_action_at(sid), heard, e.paused_until)
    if time.time() - quiet_since < THERE_S:
        return False
    if await _say_if_quiet(sid, sess, await _text(_LINES, "there", lang), mind_hand=False):
        e.there = True
        return True
    return False


async def _say_if_quiet(sid: str, sess: dict, text: str, mind_hand: bool = True, first=None) -> bool:
    """A nudge, only when nobody is talking (the observer's etiquette). The text is already in their language.
    mind_hand: not while their hand is on the mouse (False for "Are you there?": a moving mouse doesn't count).
    first(): run right before the words (drawing the arrow), so what's said is already on screen."""
    from . import observer, voice  # local import: avoid cycle
    if not text or not observer._quiet_enough(sid, sess) or (mind_hand and actions.busy(sid)):
        return False
    if not voice.claim(sid, voice.P_FOLLOW, "ladder"):
        return False
    if first is not None:
        await first()
    observer.mem(sid).last_remark = time.time()
    await state.add_event(sid, "remark", f"AI helps a stuck customer: {text}")
    await state.add_transcript(sid, "ai", text)
    await voice.say_only(sid, text)
    return True


# ---------------- for the prompt ----------------

def prompt_line(sid: str) -> str:
    e = current(sid)
    if not e:
        return ""
    ago = int(time.time() - e.set_at)
    said = f" (you said: \"{e.say[:160]}\")" if e.say else ""
    drawn = ("It's drawn on their screen (arrow + red circle)." if e.shown else
             "Nothing is drawn on their screen (conversational); it gets drawn if they're confused or stuck.")
    return (f"WAITING FOR: them to {describe(e)}, asked {ago} s ago{said}. {drawn} The moment they do it you get an "
            "[Event]; when they pause you get a check. They never have to tell you. Don't ask whether they've done it.")


async def after_share(sid: str) -> None:
    """They just started sharing their screen: like a person, say so and give the step they're on (once the tab
    awareness or the observer hasn't already said something), and draw it on the page now that it can be seen."""
    await asyncio.sleep(1.5)
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
            return
        if sess.get("phase") == "confirm":
            return                                   # still waiting for "is that the problem?"
        guide = await state.get_guide(sess)
        step = state.current_step(sess, guide)
        if not step:
            return
        from . import walk, watcher  # local import: avoid cycle
        if (guide or {}).get("type") == "demo" and step.get("actions") and \
                await walk.step_done_now(sid, sess, step):
            # A demo whose first page is already open (they're on Outbound Campaigns): on to what's next, said once.
            watcher.step_proven(sid, sess.get("step_index", 0), guide,
                                note=f"Thanks, I can see your screen. {step.get('already') or ''}".strip())
            return
        await for_step(sid)
        tr = sess.get("transcript") or []
        stale = bool(tr) and tr[-1]["role"] == "ai" and bool(_SHARE.search(tr[-1]["text"]))
        if tr and tr[-1]["role"] == "ai" and time.time() - tr[-1]["ts"] < 3 and not stale:
            return                                   # something was just said about the screen already
        from . import apps, voice  # local import: avoid cycle
        if sid in watcher._busy or not voice.claim(sid, voice.P_REACT, "share"):
            return
        if stale:
            await voice.cut_in(sid)                  # still asking them to share (seen live, 82d4f657): stop that
        here = apps.current(sid)
        if step.get("app") and here != step["app"]:
            # Not on the step's app (or on no app we know, like the meeting tab): assume they haven't opened it yet.
            pack = await apps._pack(sess["pack_id"])
            need = apps.name_of(pack, step["app"])
            seen_it = f"That's {apps.name_of(pack, here)}." if here else f"I can see your screen, but not {need} yet."
            line = f"{seen_it} {apps.go_line(sid, pack, step['app'])}"
        else:
            line = f"Thanks, I can see your screen. {watcher.opening(step, sid, sess.get('step_index', 0))}"
        await voice.say_fast(sid, line, interrupt=stale)
    except Exception:
        log.exception("after share failed")


def _ai_done_at(sid: str, tr: list[dict]) -> float:
    """When the AI's last words finished (the meeting page's audio, or an estimate from the line's length)."""
    from . import talk  # local import: avoid cycle
    t = talk.get(sid)
    last_ai = next((l["ts"] for l in reversed(tr) if l["role"] == "ai"), 0.0)
    end = t.ai_end if t.known and t.ai_end >= last_ai else talk.estimate_ai_end(tr)
    return max(end, last_ai, t.clip_until)


# ---------------- what will be said next, prepared in advance ----------------

async def warm_next(sid: str, e: Expect | None = None) -> None:
    """While the customer works on this instruction, make the lines that will most likely be said next ready to play
    (translated, and spoken by Murf in the AI's voice): heard ~0.1 s after the moment instead of ~1 s."""
    if not clips.enabled():
        return
    try:
        sess = await state.get_session(sid)
        if not sess or not sess.get("agent_id"):
            return
        from .. import i18n
        from . import apps, watcher  # local import: avoid cycle
        lang = sess.get("language") or "en"
        ready: list[str] = []                       # already in the session's language
        english: list[str] = []                     # to translate first (the guide is written in English)
        if e and e.source == "ai":
            if e.then_say:
                ready.append(f"{await clips.phrase(sid, 'ok')} {e.then_say}")
                ready.append(e.then_say)            # right after a reaction a moment ago (no second "nice")
            if e.say:
                ready.append(e.say)                 # after "Oops, not that one."
        guide = await state.get_guide(sess)
        step = state.current_step(sess, guide)
        if step and (not e or e.source == "step"):
            spoken = watcher.spoken(step)
            english.append(spoken)                  # after "Oops, not that one."
            if not sess.get("screen_shared"):
                english.append(f"Thanks, I can see your screen. {spoken}")
            if step.get("app"):
                pack = await apps._pack(sess["pack_id"])
                need = apps.name_of(pack, step["app"])
                english += [f"Good. {spoken}", f"I see {need}. {spoken}"]
                english += [f"That's {a.get('name', a['id'])}. Go to the {need} tab."
                            for a in pack.get("apps") or [] if a["id"] != step["app"]]
            steps = guide.get("steps") or []
            i = sess.get("step_index", 0)
            nxt = steps[i + 1] if i + 1 < len(steps) else None
            if nxt and not (nxt.get("test_id") and not nxt.get("success_text") and not nxt.get("check")):
                after = watcher.opening(nxt)        # (a demo's next step starts with its explanation)
                switch = ""
                if nxt.get("app") and step.get("app") and nxt["app"] != step["app"]:
                    pack = await apps._pack(sess["pack_id"])
                    switch = f"Now in {apps.name_of(pack, nxt['app'])}: "
                english += [f"{clips.ack_en(sid)} {switch}{after}", f"{switch}{after}", f"{watcher.CAUGHT[0]} {watcher._now(switch + after)}"]
        if not i18n.is_english(lang):
            english = list(await asyncio.gather(*(i18n.translate(t, lang) for t in english)))
        for text in dict.fromkeys(ready + english):
            await clips.warm(sid, text)
    except Exception:
        log.exception("preparing the next lines failed")


# ---------------- quiet for a few seconds: the AI takes the lead ----------------

_drive: dict[str, dict] = {}


async def drive(sid: str) -> None:
    """Like a person guiding a first-time user: if nobody says or does anything for a few seconds after the AI's last
    line, the AI carries on by itself (the step, again; or Claude's next move). At most twice in a row without any
    response, so it never nags; an instruction being waited for has its own help ladder (tick)."""
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") not in LIVE or not sess.get("agent_id") or state.listening(sess) \
                or sess.get("kind") == "teach":
            return
        from . import talk, voice, watcher  # local import: avoid cycle
        if sid in watcher._busy:
            return
        tr = sess.get("transcript") or []
        if not going_on(sess, tr):
            return                                  # the fix is done and they haven't asked for more (or said bye)
        last_ai = next((l for l in reversed(tr) if l["role"] == "ai"), None)
        last_customer = next((l["ts"] for l in reversed(tr) if l["role"] == "customer"), 0.0)
        if not last_ai or last_customer > last_ai["ts"]:
            return                                  # they spoke last: that's being answered
        if not talk.quiet(sid, tr, gap=0.5) or actions.busy(sid):
            return
        acted = actions.last_action_at(sid)
        if time.time() - max(_ai_done_at(sid, tr), acted, last_customer) < DRIVE_S:
            return
        st = _drive.setdefault(sid, {"after": 0.0, "n": 0, "seen": 0.0})
        if st["after"] >= last_ai["ts"]:
            return                                  # already took the lead after this line
        if max(last_customer, acted) > st["seen"]:
            st["n"] = 0                             # they responded since the last time
        if st["n"] >= 2:
            return
        if not voice.claim(sid, voice.P_FOLLOW, "drive"):
            return
        st.update(after=last_ai["ts"], n=st["n"] + 1, seen=max(last_customer, acted))
        lang = sess.get("language") or "en"
        if sess.get("phase") == "confirm":
            text = await _text_line("confirm_again", lang)
            await state.add_transcript(sid, "ai", text)
            await voice.say_only(sid, text)
            return
        if current(sid) or not sess.get("screen_shared"):
            return                                  # the help ladder / the share reminders take care of these
        step = state.current_step(sess, await state.get_guide(sess))
        await state.add_event(sid, "drive", "Quiet for a few seconds: the AI takes the lead")
        if step:
            await for_step(sid)
            line = f"{await _text_line('continue', lang)} {await i18n_translate(watcher.spoken(step, sid), lang)}"
            await voice.say_fast(sid, line, translate=False)
            return
        from ..llm import brain  # local import: avoid cycle
        note = ("[Event] The customer has been quiet for a few seconds after your last line. Take the lead: give the "
                "next single instruction and call instruct, or ask ONE short yes/no question if you need their answer.")
        await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                               who="drive", still=_same_page_since(sid))
    except Exception:
        log.exception("taking the lead failed")


async def _text_line(key: str, lang: str) -> str:
    from . import intents  # local import: avoid cycle
    return await intents.line(key, lang)


async def i18n_translate(text: str, lang: str) -> str:
    from .. import i18n
    return text if i18n.is_english(lang) else await i18n.translate(text, lang)


# ---------------- their hand left the mouse: check, like a person watching ----------------

async def on_pause(sid: str, busy_ms: int) -> None:
    """1 s without any input after being busy. If they did something since the instruction, check whether it's done:
    the deterministic checks first (tabs, address, words on screen), then Claude looks at the screen with what changed
    since the instruction (keyframes), and says what's next or exactly what's missing. If they only moved the mouse
    around for a while, they're looking for it: show it."""
    e = current(sid)
    if not e:
        return
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") not in LIVE or not sess.get("agent_id") or state.listening(sess) \
                or not sess.get("screen_shared") or sess.get("phase") == "confirm":
            return
        from . import talk, voice, watcher  # local import: avoid cycle
        if sid in watcher._busy or talk.get(sid).customer or talk.ai_busy(sid, sess.get("transcript")):
            return
        tr = sess.get("transcript") or []
        if any(l["role"] == "customer" and time.time() - l["ts"] < 3 for l in tr[-3:]):
            return                                  # they just said something: that's being answered
        now = time.time()
        if now - e.checked_at < PAUSE_GAP_S or e.checks >= MAX_PAUSE_CHECKS:
            return
        did = actions.since(sid, max(e.set_at, e.checked_at))
        lang = sess.get("language") or "en"
        if not did and e.source != "walk" and await _screen_changed(sid, e):
            # Nothing was reported (an icon with no text, a choice in a dropdown), but their screen changed: check it
            # anyway, so they never have to say "done" (seen live: "Yes. I've clicked it.", "I've clicked that row.",
            # with no click in the timeline). A step's own actions check their page on every view (walk.seen_on_page).
            did = ["(no click or typing was reported, but their screen changed)"]
        if not did:
            if busy_ms >= SEARCHING_MS and not e.shown and e.level < 2:
                # Mouse moving around for a while, nothing clicked: they're looking for it. Show it.
                if voice.claim(sid, voice.P_FOLLOW, "searching"):
                    e.checked_at = now
                    e.level = max(e.level, 2)
                    await show_now(sid)
                    line = (await _text(_LINES, "here_it_is", lang) + (e.say or "")).strip()
                    await state.add_transcript(sid, "ai", line)
                    await voice.say_only(sid, line)
            return
        if e.source == "walk":
            return          # a step's single actions: each one is reacted to the moment it's done (session/walk.py)
        e.checked_at, e.checks = now, e.checks + 1
        if await verify_now(sid) is True:
            await complete(sid, "seen when they paused")
            return
        await asyncio.sleep(0.4)                    # the guide's own checks may still be finishing this step
        if current(sid) is not e or sid in watcher._busy:
            return
        kf = await keyframes.capture(sid, "pause", describe(e))
        change = keyframes.describe_change(e.before, kf["text"]) if kf else ""
        note = (f"[Event] The customer was busy for {busy_ms / 1000:.1f} s and just stopped (hand off the mouse and "
                f"keyboard). You had asked them to {describe(e)}" + (f" (\"{e.say[:160]}\")" if e.say else "") +
                f". Since then they: {'; '.join(did[-6:])}." + (f" Compared with then, the screen {change}." if change
                                                                 else "") +
                " Look at the screen now. If what you asked is done: say so in 2-3 words and give the next single "
                "instruction (call mark_step_done first if a guide step is done, and call instruct). If it isn't "
                "done: say exactly what's still missing in one short sentence (quote the button or field). Don't ask "
                "whether they did it.")
        from ..llm import brain  # local import: avoid cycle
        await state.add_event(sid, "pause", f"⏸ The customer paused after: {'; '.join(did[-3:])}. Checking.")
        await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": note}], event=True),
                               who="pause-check", still=_same_page_since(sid))
    except Exception:
        log.exception("pause check failed")


def _same_page_since(sid: str):
    """For a reply Claude starts writing about the screen as it is now (a pause check, taking the lead): still worth
    saying only if they haven't clicked, typed or gone to another page meanwhile (seen live, 125f6af2 111 s: "The
    PizzaCo Hindi Bot is now showing in the list." was said after they had clicked it and its page had opened)."""
    t0 = time.time()
    url0 = ((actions.active_tab(sid) or {}).get("url") or "").split("#")[0]

    async def ok() -> bool:
        url = ((actions.active_tab(sid) or {}).get("url") or "").split("#")[0]
        return actions.last_action_at(sid) <= t0 and url == url0
    return ok


_CLOCK = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?!\d)")     # the menu bar's clock ("Fri20Nov5:29PM": OCR glues it)


async def _screen_changed(sid: str, e: Expect) -> bool:
    """Has their screen really changed since the instruction? (not just the clock in the menu bar)"""
    from ..vision import ocr
    frame = await ocr.latest_frame(sid)
    if not frame or frame.get("ours") or not e.before:
        return False
    d = keyframes.diff(e.before.get("text", ""), frame.get("text", ""))
    return len([x for x in d["added"] + d["removed"] if not _CLOCK.search(x)]) >= 2


async def on_dialog(sid: str, title: str, labels: list[str]) -> None:
    """A popup opened. If the button being waited for is in it (seen live: "Re-Publish Agent", then "Re-Publish Agent"
    again in the box that opens), say so at once and point there; the pointer never stays behind the popup."""
    fire(keyframes.capture(sid, "popup", title or "popup opened"))
    e = current(sid)
    if not e or not labels:
        return
    target = e.target or (e.value if e.kind in ("click", "typed") else "")
    hit = next((lab for lab in labels if target and label_match(lab, target)), None)
    if not hit:
        return                                      # what to do in it: the follow-up or the pause check says
    if e.source == "walk":
        # One action at a time already said it ("Click Re-Publish Agent again, in the box that opened."): just move
        # the arrow into the box if it's drawn, no second line.
        if e.shown:
            await _show(sid, e, None)
        return
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
            return
        from . import voice  # local import: avoid cycle
        if not voice.claim(sid, voice.P_REACT, "popup"):
            return
        e.set_at, e.level, e.clicked_at = time.time(), 0, 0.0      # a fresh wait, for the popup's button
        if e.shown:
            await _show(sid, e, None)               # the extension prefers the popup's own button
        line = await _text(_LINES, "in_popup", sess.get("language") or "en", label=hit)
        await state.add_event(sid, "popup", f"Popup '{title}' has '{hit}': told them to click it there")
        await voice.cut_in(sid)
        await voice.say_fast(sid, line, interrupt=True, translate=False)
    except Exception:
        log.exception("popup handling failed")
