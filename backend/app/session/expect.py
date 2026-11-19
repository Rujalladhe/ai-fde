"""Say it, show it, watch for it: what the AI is waiting for the customer to do, and reacting the moment they do.

Every instruction comes with an expectation: what will happen once it's done ("the tab 'Agent Analytics' closes",
"they click 'Models'", "the address has /models", "'Saved' appears", "they type in 'Email'"). Each action the
extension reports (session/actions.py) is checked against it here, with no model on the way. When it matches:
  - the page shows a green tick and a Murf clip says "Yes, that's it!" (session/clips.py, ~0.1 s), and
  - the next instruction follows at once: the one the AI prepared (then_say), the guide's next step, or Claude's.
The customer never has to say "done".

While waiting, the instruction is drawn on the real page (arrow, red circle, dimmed surroundings, a label), the tab to
go to (or close) is marked red in the tab strip, and a customer who seems lost gets more help, step by step: a bigger
arrow (8 s), "see the red circle?" (16 s), simpler words (28 s), a close look at what's blocking them (45 s).

Guide steps (from the admin form) set their expectation automatically; for anything else Claude asks ("close that
tab"), it calls the `instruct` tool. One expectation at a time: the latest instruction.
"""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

from ..config import get_settings
from ..ws import fire, hub
from . import actions, clips, state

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


_cur: dict[str, Expect] = {}
_wrong_at: dict[str, float] = {}


def current(sid: str) -> Expect | None:
    e = _cur.get(sid)
    return e if e and not e.done else None


def forget(sid: str) -> None:
    _cur.pop(sid, None)
    _wrong_at.pop(sid, None)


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
    _cur[sid] = e
    fire(warm_next(sid, e))                         # what will be said next, made ready while they work on it
    await state.add_event(sid, "expect", f"👀 Waiting for the customer to {describe(e)}",
                          {"kind": kind, "value": value, "source": source})
    await hub.publish(sid, "expect", {"kind": kind, "value": value, "text": describe(e), "source": source,
                                      "ts": e.set_at})
    if show:
        await _show(sid, e, old)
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
                         step_no=(idx + 1, len(guide.get("steps") or [])),
                         show=get_settings().pointer_always)
    if step.get("app"):
        await mark_app_tab(sid, sess, step["app"])
    return e


async def from_ai(sid: str, kind: str, value: str, target: str = "", say: str = "", then_say: str = "") -> Expect:
    """Claude's `instruct`. If it's the current guide step's own action, the guide's checks finish it (source=step)."""
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess) if sess else None
    step = state.current_step(sess, guide) if sess else None
    k = normalize(kind)
    source, idx, step_no = "ai", -1, None
    if step and ((k == "click" and step.get("target_text") and label_match(value, step["target_text"])) or
                 (k == "url" and step.get("url_done") and _norm(value) in _norm(step["url_done"]))):
        source, idx = "step", sess.get("step_index", 0)
        step_no = (idx + 1, len(guide.get("steps") or []))
        target = target or step.get("target_text", "")
    return await set_expect(sid, k, value, target=target or (value if k in ("click", "typed") else ""), say=say,
                            then_say=then_say if source == "ai" else "", source=source, step_index=idx,
                            step_no=step_no)


def pause(sid: str, seconds: float = 40) -> None:
    e = current(sid)
    if e:
        e.paused_until = time.time() + seconds


async def clear(sid: str) -> None:
    e = _cur.pop(sid, None)
    if e and not e.done and e.kind in TAB_KINDS:
        await hub.publish(sid, "clear_tab", {"ts": time.time()})


async def _show(sid: str, e: Expect, old: Expect | None) -> None:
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
    """The step happens in another app's tab than the one in front: mark that tab red in the tab strip."""
    from . import apps  # local import: avoid cycle
    here = apps.current(sid)
    if not here or here == app_id or not sess:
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
        if t != "screen":
            return False
        from ..vision import ocr
        return ocr.find_any(ev.get("items") or [], e.value, strict=True) is not None
    if e.kind == "typed":
        fld, _, want = e.value.partition("=")
        return t == "typed" and label_match(ev.get("field", ""), fld.strip()) and \
            (not want.strip() or _norm(want) in _norm(ev.get("value", "")))
    return False


async def on_event(sid: str, ev: dict) -> bool:
    """An action happened. True if it was what the AI asked for and the AI's own reaction is on its way.
    For a guide step, the guide's checks (watcher / pinpoint / apps) react instead, so this returns False."""
    e = current(sid)
    if not e or not matches(e, ev):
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
        if e.kind in TAB_KINDS:
            await hub.publish(sid, "clear_tab", {"ts": time.time()})
        elif e.kind != "click":
            await hub.publish(sid, "unpoint", {"ts": time.time()})     # (a clicked target hides by itself)
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") != "guiding" or state.listening(sess) or not sess.get("agent_id"):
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


async def react_done(sid: str, e: Expect) -> None:
    """Like a person watching: "Yes, that's it!" at once, then what's next."""
    from . import pinpoint, voice, watcher  # local import: avoid cycle
    if sid in watcher._busy:
        return
    pinpoint.last_ack_at[sid] = time.time()
    await voice.cut_in(sid)
    if e.then_say:
        line = f"{await clips.phrase(sid, 'ok')} {e.then_say}"
        if clips.ready(sid, line):                  # prepared while they were doing it: heard in ~0.1 s
            await voice.say_fast(sid, line, interrupt=True, translate=False)
            fire(plan_next(sid, e.then_say))
            return
    secs = await clips.play(sid, "ok")
    ack = "" if secs else await clips.phrase(sid, "ok")
    if e.then_say:
        if secs:
            await asyncio.sleep(max(0.0, secs - 0.7))      # the clip is nearly over by the time Agora speaks
        line = f"{ack} {e.then_say}".strip()
        if secs:
            await state.add_transcript(sid, "ai", e.then_say)
        else:
            await state.add_transcript(sid, "ai", line)
        await voice.say_only(sid, line, interrupt=True)
        fire(plan_next(sid, e.then_say))
        return
    if ack:
        await state.add_transcript(sid, "ai", ack)
        await voice.say_only(sid, ack, interrupt=True)
    from ..llm import brain  # local import: avoid cycle
    note = (f"[Event] The customer just did what you asked: {describe(e)}. They already heard \"Yes, that's it!\": "
            "don't thank them again. Look at the screen and give the next single instruction (and call instruct "
            "for it). If everything is done, say so.")
    text = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": note}], event=True)]).strip()
    if text:
        await voice.say_only(sid, text, interrupt=False)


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
    _wrong_at[sid] = now
    from . import voice  # local import: avoid cycle
    await hub.publish(sid, "feedback", {"ok": False, "ts": now})
    await state.add_event(sid, "click", f"Wrong click: '{ev.get('label', '')}' (asked: {describe(e)})")
    await voice.cut_in(sid)
    secs = await clips.play(sid, "wrong")
    lang = (sess.get("language") or "en")
    line = (("" if secs else await _text(_LINES, "wrong", lang)) + (e.say or describe(e))).strip()
    await _show(sid, e, None)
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
        if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
            return
        if not sess.get("screen_shared"):
            return
        if e.source == "step" and sess.get("step_index") != e.step_index:
            _cur.pop(sid, None)                     # the guide moved on another way
            return
        tr = sess.get("transcript") or []
        last_customer = next((l["ts"] for l in reversed(tr) if l["role"] == "customer"), 0.0)
        t0 = max(e.set_at, _ai_done_at(sid, tr), actions.last_action_at(sid), last_customer, e.paused_until)
        idle = time.time() - t0
        if e.level >= len(LADDER_S) or idle < LADDER_S[e.level]:
            return
        lang = sess.get("language") or "en"
        if e.level == 0:
            await nudge(sid, 1)                     # silent: the arrow grows and bounces harder
            e.level = 1
            return
        if e.level == 1:
            kind = e.kind if e.kind in ("typed", "tab_open", "tab_closed") else "click"
            if await _say_if_quiet(sid, sess, await _text(_LINES, f"look_{kind}", lang)):
                await nudge(sid, 2)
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


async def _say_if_quiet(sid: str, sess: dict, text: str) -> bool:
    """A nudge, only when nobody is talking (the observer's etiquette). The text is already in their language."""
    from . import observer, voice  # local import: avoid cycle
    if not text or not observer._quiet_enough(sid, sess):
        return False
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
    return (f"WAITING FOR: them to {describe(e)}, asked {ago} s ago{said}. It's drawn on their screen. The moment "
            "they do it you get an [Event]; they never have to tell you. Don't ask whether they've done it.")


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
        await for_step(sid)
        tr = sess.get("transcript") or []
        if tr and tr[-1]["role"] == "ai" and time.time() - tr[-1]["ts"] < 3:
            return                                   # something was just said about the screen already
        from . import apps, voice, watcher  # local import: avoid cycle
        if sid in watcher._busy:
            return
        here = apps.current(sid)
        if step.get("app") and here and here != step["app"]:
            pack = await apps._pack(sess["pack_id"])
            line = f"That's {apps.name_of(pack, here)}. Go to the {apps.name_of(pack, step['app'])} tab."
        else:
            line = watcher.spoken(step)
        await voice.say_fast(sid, f"Thanks, I can see your screen. {line}")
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
                after = watcher.spoken(nxt)
                switch = ""
                if nxt.get("app") and step.get("app") and nxt["app"] != step["app"]:
                    pack = await apps._pack(sess["pack_id"])
                    switch = f"Now in {apps.name_of(pack, nxt['app'])}: "
                english += [f"Correct! {switch}{after}", f"{switch}{after}", f"{watcher.CAUGHT[0]} {watcher._now(switch + after)}"]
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
        if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess) \
                or sess.get("kind") == "teach":
            return
        from . import talk, voice, watcher  # local import: avoid cycle
        if sid in watcher._busy:
            return
        tr = sess.get("transcript") or []
        last_ai = next((l for l in reversed(tr) if l["role"] == "ai"), None)
        last_customer = next((l["ts"] for l in reversed(tr) if l["role"] == "customer"), 0.0)
        if not last_ai or last_customer > last_ai["ts"]:
            return                                  # they spoke last: that's being answered
        if not talk.quiet(sid, tr, gap=0.5):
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
            line = f"{await _text_line('continue', lang)} {await i18n_translate(watcher.spoken(step), lang)}"
            await for_step(sid)
            await voice.say_fast(sid, line, translate=False)
            return
        from ..llm import brain  # local import: avoid cycle
        note = ("[Event] The customer has been quiet for a few seconds after your last line. Take the lead: give the "
                "next single instruction and call instruct, or ask ONE short yes/no question if you need their answer.")
        text = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": note}], event=True)]).strip()
        if text:
            await voice.say_only(sid, text)
    except Exception:
        log.exception("taking the lead failed")


async def _text_line(key: str, lang: str) -> str:
    from . import intents  # local import: avoid cycle
    return await intents.line(key, lang)


async def i18n_translate(text: str, lang: str) -> str:
    from .. import i18n
    return text if i18n.is_english(lang) else await i18n.translate(text, lang)
