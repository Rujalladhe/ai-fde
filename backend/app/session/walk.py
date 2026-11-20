"""One action at a time (Rujal, call 8e9b1b94: "every step should be guided one by one, not together ... only when the
person does it, then the next prompt"; "it said click the Models tab when it was already open"; "as soon as I click
the wrong thing it should just say no, that's wrong").

A guide step can list its single actions in order ("actions"). Each is one short sentence and one thing that shows it
was done:
    {"click": "Agents|My Agents", "say": "Click Agents in the left menu.", "done_url": "/agents"}
    {"type": "Voice=en-IN-samar", "say": "In the Voice box, type en-IN-samar."}
    {"app": "murf"}                                     (the sentence is "Go to the Murf tab." / "Open murf.ai ...")
    {"pick": "Hindi - India", "say": "Pick Hindi - India in the list."}   (no event: the step's own check finishes it)

The AI says one action and waits for exactly that. The moment it happens: a short varied reaction and the next action,
as ONE line in the call's voice ("Nice. Click PizzaCo Hindi Bot."). Before saying an action it looks at their page:
one already done there (the address already has ?tab=models) is skipped. A click on a later action skips ahead to it.
Any other button or link in the step's app gets "No, that's not it." and the action again, with the arrow on it.
After the last action the step's own checks (watcher, tab address) move to the next step, as before.
Steps without "actions" work exactly as before.
"""
import asyncio
import logging
import re
import time

from pydantic import BaseModel, Field

from ..db import get_db
from ..ws import fire, hub
from . import actions, state, voice

log = logging.getLogger("walk")

WRONG_GAP_S = 4.0            # at most one "No, that's not it." this often
SAME_WRONG_S = 8.0           # ...and not twice for the same button
SETTLE_CLICK_S = 1.2         # after a wrong click: wait this long at most to see where it took them
OFF_ROUTE_WAIT_S = 1.5       # left the way without a click (Back button, typed address): say so if they stay
MAX_LOOKS = 3                # Claude looks at the screenshot at most this often per detour
LOOK_GAP_S = 4.0
AFTER_LAST_S = 2.5           # the last action was done but the step didn't move on: look again (then Claude looks)
BUTTONS = {"button", "a", "tab", "link", "menuitem", "treeitem", "switch", "checkbox", "radio", "summary"}

_cur: dict[str, dict] = {}   # sid -> {"step": index, "i": action index, "say": the sentence for it, "back"?: detour}
_wrong: dict[str, tuple[str, float]] = {}
_page_url: dict[str, str] = {}   # sid -> the address the walk last saw in front (on_page runs on every snapshot)
_looked: dict[str, float] = {}
_last_said: dict[str, tuple[int, int, float]] = {}   # sid -> (step, action, when): never the same line twice at once
_explained: dict[str, set[int]] = {}   # sid -> steps whose "explain" was said (a demo: what it is, said once)
SAME_LINE_S = 5.0
FRESH_FRAME_S = 6.0
_locks: dict[str, asyncio.Lock] = {}
# The page when the action being waited for was set: (step, action, address, the boxes on it). A box that shows up
# later means the panel opened (by an icon click the extension couldn't name); used by seen_on_page().
_set_page: dict[str, tuple[int, int, str, frozenset]] = {}


def _lock(sid: str) -> asyncio.Lock:
    if sid not in _locks:
        _locks[sid] = asyncio.Lock()
    return _locks[sid]


async def settled(sid: str, max_s: float = 1.5) -> None:
    """A click is still being reacted to (the guide looks at the new page first, ~0.3-1 s): wait for it, so an answer
    to what they said meanwhile fits the page they're on now (125f6af2 276 s: "Where is it? Can you show me?" 0.9 s
    after the click that opened the TTS panel got "Click the sliders icon on the Murf row" again)."""
    lock = _locks.get(sid)
    t0 = time.time()
    while lock is not None and lock.locked() and time.time() - t0 < max_s:
        await asyncio.sleep(0.05)


def forget(sid: str) -> None:
    _cur.pop(sid, None)
    _wrong.pop(sid, None)
    _last_said.pop(sid, None)
    _locks.pop(sid, None)
    _page_url.pop(sid, None)
    _looked.pop(sid, None)
    _set_page.pop(sid, None)
    _explained.pop(sid, None)


def explain_once(sid: str, idx: int, step: dict | None) -> str:
    """A step's explanation (product demos: "Phone number is the caller ID people see..."), the first time the step is
    said in this call; "" after that, so a repeat (after a question, a wrong click) is just the action."""
    exp = ((step or {}).get("explain") or "").strip()
    if not exp:
        return ""
    done = _explained.setdefault(sid, set())
    if idx in done:
        return ""
    done.add(idx)
    return exp


def own_proof(step: dict) -> bool:
    """Can anything but its own actions show this step is done (an address, a check, words on screen, a test)?"""
    return bool(step.get("url_done") or step.get("check") or step.get("success_text") or step.get("test_id")
                or step.get("done_when_gone"))


def of(step: dict | None) -> list[dict]:
    return list((step or {}).get("actions") or [])


def _alts(s: str) -> list[str]:
    return [a.strip() for a in (s or "").split("|") if a.strip()]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9@.]", "", (s or "").lower())


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9@.]+", (s or "").lower())


def _has_run(seq: list[str], sub: list[str]) -> bool:
    n = len(sub)
    return n > 0 and any(seq[k:k + n] == sub for k in range(len(seq) - n + 1))


def same_label(got: str, want: str) -> bool:
    """A click on `got` is one on `want` (alternatives with |). Strict, unlike the old containment match:
    'PizzaCo Hindi Bot  Live · 2 days ago' is 'PizzaCo Hindi Bot' (the row starts with its words), but 'Agent Studio'
    isn't 'Agents', 'Settings' isn't 'Open ASR settings' and 'Model' isn't 'Models'."""
    g, gw = _norm(got), _words(got)
    if not g:
        return False
    for alt in _alts(want):
        a, aw = _norm(alt), _words(alt)
        if not a:
            continue
        if g == a or (aw and gw[:len(aw)] == aw):
            return True
        if len(g) >= 0.6 * len(a) and _has_run(aw, gw):      # most of the label, as whole words
            return True
    return False


def _typed_ok(spec: str, field_: str, value: str) -> bool:
    f, _, want = spec.partition("=")
    f, want = f.strip(), want.strip()
    from .expect import label_match  # local import: avoid cycle
    if f and f != "*" and not label_match(field_, f):
        return False
    return not want or _norm(want) in _norm(value)


def _kind(a: dict) -> str:
    for k in ("app", "click", "type", "pick"):
        if a.get(k):
            return k
    return ""


# ---------------- their page, right now ----------------

def page_items(sid: str) -> list[dict]:
    """What's on the page in front right now: the extension's snapshot of the active tab (exact text, and every field
    with its label and value), else the shared screen's latest frame. Rujal (8cdfcfff): "first see the screen, then
    reply" (the Voice box already said en-IN-samar, and the AI still asked them to type it)."""
    from ..vision import dom, ocr
    snap = dom._snap.get(sid)
    front = ((actions.active_tab(sid) or {}).get("url") or "").split("#")[0]
    if snap and time.time() - snap["ts"] < 20 and (not front or snap["url"].split("#")[0] == front):
        return snap["items"]
    frame = ocr._latest.get(sid)
    if frame and not frame.get("ours") and time.time() - frame.get("ts", 0) < FRESH_FRAME_S:
        return frame.get("items") or []
    return []


async def _settled(sid: str, after: float, max_s: float = 1.0) -> None:
    """Wait for a view of the page from after `after` (the extension sends one ~0.3 s after the page changes), so what
    the AI says fits the page as it is now: a click that opened a panel shows the panel's fields."""
    from ..vision import dom
    if not dom._snap.get(sid) and not actions.tabs_known(sid):
        return                                          # no extension: nothing will come
    t0 = time.time()
    while time.time() - t0 < max_s:
        snap = dom._snap.get(sid)
        if snap and snap["ts"] > after:
            return
        await asyncio.sleep(0.05)


def field_value(items: list[dict], label: str) -> str | None:
    """The value in the field called `label` on the page (None: no such field there)."""
    from .expect import label_match  # local import: avoid cycle
    for it in items:
        if it.get("field") and label_match(it["field"], label):
            return it["text"] if it.get("has_value") else ""
    return None


def seen(items: list[dict], text: str) -> bool:
    from ..vision import ocr
    return bool(items) and ocr.find_any(items, text, strict=True) is not None


# ---------------- off the way: where are they, and the way back ----------------
# Rujal (3df285eb): waiting for the sliders on the Models tab, they clicked "My Agents" by mistake and landed on the
# agents list. The AI said "No, that's not it. Click the sliders icon on the ASR row" (not on that page), and to "where
# is it?" "Okay, pointing at it now" (nothing to point at). "It should identify the screenshot first, then say: you're
# on the wrong page, go to this page, then Models, and point at that first."

def _label(a: dict) -> str:
    return a.get("click") or a.get("pick") or ""


def _say_click(a: dict) -> str:
    alts = _alts(_label(a))
    return a.get("say") or (f"Click {alts[0]}." if alts else "")


def route(guide: dict, idx: int, i: int) -> list[dict]:
    """The clicks that lead to action i of step idx, in order: the page-changing clicks (done_url) of earlier steps in
    the same app, this step's clicks before it, and the action itself (Agents -> PizzaCo Hindi Bot -> Models ->
    the sliders). A label that comes twice keeps its latest place."""
    steps = guide.get("steps") or []
    if not 0 <= idx < len(steps):
        return []
    step = steps[idx]
    out = []
    for s in steps[:idx]:
        if step.get("app") and s.get("app") != step["app"]:
            continue
        out += [a for a in of(s) if a.get("click") and a.get("done_url")]
    out += [a for a in of(step)[:i + 1] if _label(a)]
    keep, seen_labels = [], set()
    for a in reversed(out):
        k = _norm(_label(a))
        if k not in seen_labels:
            seen_labels.add(k)
            keep.append(a)
    return list(reversed(keep))


def url_now(sid: str) -> str:
    from ..vision import dom
    tab = actions.active_tab(sid)
    if tab and tab.get("url"):
        return tab["url"]
    snap = dom._snap.get(sid)
    return snap["url"] if snap and time.time() - snap["ts"] < 20 else ""


def page_sig(sid: str) -> str:
    """Which page is in front, to tell whether a click took them somewhere: its address, else its title on screen."""
    url = url_now(sid).split("#")[0]
    if url:
        return url
    from ..vision import ocr
    return ocr._compact(ocr.page_title(page_items(sid)))


def page_name(sid: str, items: list[dict] | None = None) -> str:
    """What the page they're on calls itself: its tab title ("Agents | Agora Console" -> "Agents"), else its heading."""
    from ..vision import dom, ocr
    url = url_now(sid).split("#")[0]
    snap = dom._snap.get(sid)
    title = ""
    if snap and (not url or snap["url"].split("#")[0] == url):
        title = snap.get("title") or ""
    title = title or (actions.active_tab(sid) or {}).get("title") or ""
    name = re.split(r"\s+[|–—]\s+|\s+-\s+", title)[0].strip() if title else ""
    if not name or len(name) > 40 or name.lower() in ("agora console", "murf", "murf ai"):
        name = ocr.page_title(items if items is not None else page_items(sid)).strip()
    return name[:40]


def _in_popup(popup: dict | None, label: str) -> bool:
    from .expect import label_match  # local import: avoid cycle
    return bool(popup and label) and any(label_match(x, label) for x in popup.get("labels") or [])


def _here(items: list[dict], a: dict, popup: dict | None = None) -> bool | None:
    """Is this action's button (or field) on the page? None: can't tell (nothing seen). A popup that's open counts
    (125f6af2 135 s: the ASR popup was open with 'Language' in it, a dropdown that isn't a form box, and to "where is
    it?" the AI said "That's not on this page. Click the sliders icon on the ASR row first.")."""
    if not items:
        return None
    if a.get("type"):
        f = a["type"].partition("=")[0].strip()
        return (field_value(items, f) is not None or _in_popup(popup, f)) if f and f != "*" else None
    lab = _label(a)
    return any(seen(items, x) or _in_popup(popup, x) for x in _alts(lab)) if lab else None


async def where_now(sid: str, sess: dict, guide: dict, idx: int, i: int, moved: bool = False) -> dict:
    """Where they are on the way to action i, from their page as it is now: the address first, then what's on the
    screen. moved: we know the page changed (a click took them somewhere, the address changed): then the screen alone
    may say they're off the way. Returns {"kind": "ok"} (the action can be done here, or we can't tell), "app" (another
    app or our own page: apps.py says where to go), "back" (+ the route item to click first, its line, the page name)
    or "unknown" (off the way, and nothing on the screen leads back: Claude looks)."""
    steps = guide.get("steps") or []
    acts = of(steps[idx]) if 0 <= idx < len(steps) else []
    if i >= len(acts) or acts[i].get("app"):
        return {"kind": "ok"}
    a, step = acts[i], steps[idx]
    from . import apps  # local import: avoid cycle
    url = url_now(sid)
    if step.get("app"):
        if apps.current(sid) not in (None, step["app"]):
            return {"kind": "app"}
        if url and apps.from_url(await apps._pack(sess["pack_id"]), url) != step["app"]:
            return {"kind": "app"}                      # our meeting page, another site: not a page of this app
    items = page_items(sid)
    here = _here(items, a, actions.open_dialog(sid))
    if here:
        return {"kind": "ok"}
    r = route(guide, idx, i)
    me = len(r) - 1 if r and r[-1] is a else len(r)
    pos = None
    if url:
        for k in range(len(r) - 1, -1, -1):
            if r[k].get("done_url") and any(p in url for p in _alts(r[k]["done_url"])):
                pos = k + 1
                break
    if pos is not None and pos >= me:
        return {"kind": "ok"}                           # the address is the action's page (it's just not in view)
    if pos is None:
        if not moved or here is None:
            return {"kind": "ok"}                       # no proof they left: as before
        on = [k for k in range(me) if any(seen(items, x) for x in _alts(_label(r[k])))]
        if not on:
            return {"kind": "unknown", "route": r, "url": url}
        pos = on[-1]
    item = r[pos]
    return {"kind": "back", "item": item, "label": _label(item), "say": _say_click(item),
            "page": page_name(sid, items), "url": url}


HEADER_Y = 70                # page CSS px: above this is the console's top bar (where the project selector is)


def missing_line(sid: str, a: dict) -> str | None:
    """The action's button should be on this page (the address says so) but isn't, and the guide knows the usual
    reason ("if_missing"). Seen live (3f247acc): the Agents list was empty because another Agora project was selected,
    and the AI guessed the bot was "probably in Agent Studio". Now: "I don't see PizzaCo Hindi Bot here, so you're
    probably in another project. Click the project name at the top, next to Project." and, once the list of projects is
    open, "Choose Default Project." None: it's there, we can't see the page, or something else is wrong."""
    m = a.get("if_missing")
    if not m:
        return None
    items = page_items(sid)
    if not items or _here(items, a) is not False:
        return None
    url = url_now(sid)
    if m.get("on_url") and not any(p in url for p in _alts(m["on_url"])):
        return None
    pick = m.get("pick", "")
    hits = [it for it in items if pick and same_label(it["text"], pick) and len(_norm(it["text"])) <= len(_norm(pick)) + 2]
    if any(it["box"][1] > HEADER_Y for it in hits):
        return m.get("pick_say") or f"Choose {pick}."   # the list of projects is open: the right one is in it
    if hits:
        return None                                     # already in that project: something else is wrong
    return m["say"]


def missing_point(sid: str, a: dict, line: str) -> str:
    """What to point at with the missing line: the right project in the open list, else the project selector."""
    m = a.get("if_missing") or {}
    return m.get("pick", "") if line == (m.get("pick_say") or "") else m.get("point", "")


def took_you(where: dict) -> str:
    page = (where.get("page") or "").strip()
    if not page:
        return "That took you to another page."
    return f"That took you to {page}." if page.lower().endswith("page") else f"That took you to the {page} page."


def not_here(where: dict) -> str:
    """For "where is it?" when it's on another page."""
    page = (where.get("page") or "").strip()
    first = where["say"].rstrip(".") + " first."
    if not page:
        return f"That's not on this page. {first}"
    return f"That's not on this page. You're on {page}. {first}" if page.lower().endswith("page") \
        else f"That's not on this page. You're on the {page} page. {first}"


async def after_click(sid: str, at: float, before: str, nav: bool, max_s: float | None = None) -> None:
    """Wait to see where a click took them: the page's next snapshot (for a link: once the address changed), or
    without the extension the next screen frame. At most max_s (SETTLE_CLICK_S)."""
    from ..vision import dom, ocr
    max_s = SETTLE_CLICK_S if max_s is None else max_s
    ext = bool(dom._snap.get(sid)) or actions.tabs_known(sid)
    t0 = time.time()
    while time.time() - t0 < max_s:
        if ext:
            snap = dom._snap.get(sid)
            if snap and snap["ts"] > at + 0.1 and (not nav or not before or page_sig(sid) != before):
                return
        else:
            f = ocr._latest.get(sid)
            if f and f.get("ts", 0) > at + 0.3:
                return
        await asyncio.sleep(0.05)


# ---------------- where are we ----------------

def current(sid: str, step_index: int | None = None) -> dict | None:
    """The action being waited for (with its sentence), if the session is walking a step's actions."""
    c = _cur.get(sid)
    if not c or (step_index is not None and c["step"] != step_index):
        return None
    return c


def _set(sid: str, c: dict) -> None:
    """Where we are, kept in the session too: a server reload mid-call (seen live, 8cdfcfff 175 s) must not send them
    back to an action they've already done."""
    _cur[sid] = c
    fields = frozenset(it["field"] for it in page_items(sid) if it.get("field"))
    _set_page[sid] = (c.get("step", -1), c.get("i", -1), page_sig(sid), fields, time.time())
    fire(state.update(sid, {"walk": c}, publish=False))


def _restore(sid: str, sess: dict, idx: int) -> None:
    w = sess.get("walk") or {}
    if sid not in _cur and w.get("step") == idx:
        _cur[sid] = dict(w)


def line_for(sid: str, step: dict, step_index: int | None = None) -> str:
    """What to say for this step right now: the action being waited for (never the whole step at once)."""
    c = current(sid, step_index)
    if c and c.get("title") == step.get("title"):
        return c.get("say", "")                     # "" = all done here: the step's own check is moving on
    acts = of(step)
    first = next((a for a in acts if a.get("say")), None)
    return (first or {}).get("say") or step.get("short") or step.get("instruction", "")


async def walking(sid: str, sess: dict | None = None) -> tuple[dict, dict, dict, int] | None:
    """(session, guide, step, step index) if the session is guiding through a step that has actions."""
    sess = sess or await state.get_session(sid)
    guiding = sess and (sess.get("mode") == "guiding" or (sess.get("mode") == "handoff" and not sess.get("human_joined")))
    if not guiding or not sess.get("agent_id") or state.listening(sess):
        return None                                     # (waiting for a specialist who hasn't come: keep guiding)
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if not of(step):
        return None
    return sess, guide, step, sess.get("step_index", 0)


def active(sid: str, step: dict | None) -> bool:
    return bool(of(step))


async def _done_now(sid: str, a: dict, was_in: str | None = None) -> bool:
    """Is this action already done on their page right now? (the app in front, or the address shows it).
    was_in: the app the previous step happened in; if we can't tell which app is in front (no extension, nothing
    recognised on screen yet), they're taken to still be there."""
    from . import apps  # local import: avoid cycle
    if a.get("app"):
        here = apps.current(sid)
        return here == a["app"] or (here is None and not actions.tabs_known(sid) and was_in == a["app"])
    url = ((actions.active_tab(sid) or {}).get("url") or "")
    if a.get("done_url") and url and any(p in url for p in _alts(a["done_url"])):
        return True
    items = page_items(sid)
    if a.get("type"):
        f, _, want = a["type"].partition("=")
        if f.strip() and f.strip() != "*" and want.strip():
            got = field_value(items, f.strip())
            return bool(got) and _norm(want) in _norm(got)          # the box already says it
        if f.strip() and f.strip() != "*":
            return bool(field_value(items, f.strip()))              # any value will do ("type a name"): it has one
        return False
    if a.get("while_seen"):
        return not seen(items, a["while_seen"])     # "Close this panel": done when no panel is open (or we can't tell)
    return False


async def _first_todo(sid: str, acts: list[dict], start: int = 0, was_in: str | None = None) -> int:
    """The first action from `start` that still needs doing: after the furthest one already done on their page
    (the address, the app in front), then a look at the screen itself (Rujal, bf5ec77d: "it should see the screen
    and say what fits it, not follow the steps by heart")."""
    i = start
    for j in range(len(acts) - 1, start - 1, -1):
        if await _done_now(sid, acts[j], was_in):
            i = j + 1
            break
    return await _past_on_screen(sid, acts, i)


async def _past_on_screen(sid: str, acts: list[dict], i: int) -> int:
    """They're further on than the address shows: the button this action needs isn't on their screen, but a later
    action's button is (e.g. the panel is already open). Start at the furthest such later action. Only clicks, and only
    from a fresh view of the tab in front (never our own meeting page)."""
    if i >= len(acts) or not (acts[i].get("click") or acts[i].get("pick")):
        return i
    from ..vision import ocr
    import time as _t
    frame = await ocr.latest_frame(sid)
    if not frame or frame.get("ours") or _t.time() - frame.get("ts", 0) > FRESH_FRAME_S:
        return i
    items = frame.get("items") or []

    def on_screen(label: str) -> bool:
        return ocr.find_any(items, label, strict=True) is not None
    if on_screen(acts[i].get("click") or acts[i].get("pick")):
        return i
    for j in range(len(acts) - 1, i, -1):
        a = acts[j]
        if a.get("app"):
            break                                   # another app comes first: can't be past that from here
        want = a.get("click") or a.get("pick")
        if want and on_screen(want):
            return j
    return i


async def _say_of(sid: str, sess: dict, a: dict) -> str:
    if a.get("app"):
        from . import apps  # local import: avoid cycle
        if a.get("say"):
            return a["say"]
        pack = await apps._pack(sess["pack_id"])
        if not actions.tabs_known(sid):                 # can't see their tabs: one action, not "go there, or open"
            app = next((x for x in pack.get("apps") or [] if x["id"] == a["app"]), {})
            name, url = app.get("name", a["app"]), app.get("url", "")
            return (f"Now open {name}, {url}, in a new tab: the plus sign at the top of your browser." if url
                    else f"Go to the {name} tab, at the top of your browser.")
        return apps.go_line(sid, pack, a["app"])
    say = a.get("say", "")
    if a.get("click") or a.get("pick"):
        # Where it is, from their page ("Click PizzaCo Hindi Bot, in the middle of the page."), unless the line
        # already says (Rujal: "it expects the person to know: left side, right side, it should say it in detail").
        # Guide lines are English and translated as they're said, so this works in every language.
        from ..vision import dom  # local import: avoid cycle
        say = dom.add_place(say, dom.place(sid, _label(a)))
    return say


async def _expect(sid: str, sess: dict, guide: dict, idx: int, a: dict, say: str):
    from . import apps, expect  # local import: avoid cycle
    k = _kind(a)
    n = len(guide.get("steps") or [])
    if k == "app":
        pack = await apps._pack(sess["pack_id"])
        app = next((x for x in pack.get("apps") or [] if x["id"] == a["app"]), {"id": a["app"]})
        value = "|".join(x for x in (app.get("url", ""), app.get("name", "")) if x) or a["app"]
        kind, target = "tab_open", ""
    elif k == "type":
        f, _, want = a["type"].partition("=")
        kind, value, target = "typed", f"{f.strip() or 'the box'}={want.strip()}", f.strip()
    else:
        kind, value = "click", a.get("click") or a.get("pick")
        target = value
    return await expect.set_expect(sid, kind, value, target=target, say=say, source="walk", step_index=idx,
                                   step_no=(idx + 1, n))


async def begin(sid: str, sess: dict, guide: dict, step: dict, idx: int):
    """A step starts (or is looked at again): wait for its first action not yet done. Says nothing (the caller
    speaks line_for(), with whatever comes before it). Returns the expectation, or None if all are done already."""
    async with _lock(sid):
        return await _begin(sid, sess, guide, step, idx)


async def _begin(sid: str, sess: dict, guide: dict, step: dict, idx: int):
    from . import expect  # local import: avoid cycle
    acts = of(step)
    _restore(sid, sess, idx)
    prev = current(sid, idx)
    steps = guide.get("steps") or []
    was_in = steps[idx - 1].get("app") if 0 < idx <= len(steps) else None
    i = await _first_todo(sid, acts, was_in=was_in)
    if prev:
        i = max(i, prev["i"])                       # never back to an action they've already done
    if i >= len(acts):
        _set(sid, {"step": idx, "i": len(acts), "say": "", "title": step.get("title")})
        expect.drop(sid)
        return None
    say = await _say_of(sid, sess, acts[i])
    miss = missing_line(sid, acts[i])
    _set(sid, {"step": idx, "i": i, "say": miss or say, "title": step.get("title"), **({"missing": True} if miss else {})})
    return await _expect(sid, sess, guide, idx, acts[i], miss or say)


def _still(sid: str, idx: int, i: int):
    def ok() -> bool:
        c = _cur.get(sid)
        return bool(c and c["step"] == idx and c["i"] == i)
    return ok


_OPENER = re.compile(r"^\s*((hmm+|oh|okay|ok|great|good|nice|yes|yeah|right|sure|alright|perfect|done)[,.!]?\s+)*",
                     re.I)
# Where it is, after the instruction itself: "at the top", "in the menu on the left", "on the right side", ", the X".
_WHERE_TAIL = re.compile(r",|\s+at\s+the\s+|\s+in\s+the\s+(?:menu|middle)\b|\s+on\s+the\s+(?:left|right)\s+side\b", re.I)
JUST_SAID_S = 3.0


def _core(line: str) -> str:
    """The instruction itself: no reaction in front, no "where" after it. "Hmm, nice. Click the Models tab at the
    top." and "Good. Click the Models tab at the top of the editor." -> "click the models tab"; "Click the sliders
    icon on the ASR row" stays different from "... on the Murf row"."""
    for sentence in re.split(r"(?<=[.!?])\s+", line or ""):
        body = _OPENER.sub("", sentence + " ").strip()
        if len(re.findall(r"[a-z0-9]+", body.lower())) > 2:      # (not just a reaction: "Hmm, nice.")
            return " ".join(re.findall(r"[a-z0-9]+", _WHERE_TAIL.split(body, 1)[0].lower()))
    return ""


async def _ai_just_said(sid: str, line: str) -> bool:
    """Another part of the AI gave this very instruction a moment ago (125f6af2 111 s: Claude's "Good. Click the
    Models tab at the top of the editor." and, 0.7 s later, the guide's "Hmm, nice. Click the Models tab at the
    top."): once is enough."""
    want = _core(line)
    if len(want.split()) < 2:
        return False
    sess = await state.get_session(sid)
    now = time.time()
    for l in reversed((sess or {}).get("transcript") or []):
        if now - l["ts"] > JUST_SAID_S:
            break
        if l["role"] == "ai" and _core(l["text"]) == want:
            return True
    return False


def _reaction(sid: str) -> str:
    from . import clips  # local import: avoid cycle
    if not clips.ack_due(sid):
        return ""
    text = clips.ack_en(sid)
    clips.used_ack(sid)
    return f"{text} "


async def _speak(sid: str, line: str, idx: int, i: int) -> bool:
    """One line, in the call's voice. It stops a line still being said (now out of date) and is dropped if the
    customer has moved on again before it goes out. The guide's own voice (P_STEP "step"): a quick next move right
    after a step line is still answered, and slower remarks about the moment before stay quiet."""
    from . import pinpoint  # local import: avoid cycle
    last = _last_said.get(sid)
    if last and last[:2] == (idx, i) and time.time() - last[2] < SAME_LINE_S:
        return False                                # said a moment ago (two signals for one move): once is enough
    if await _ai_just_said(sid, line):
        _last_said[sid] = (idx, i, time.time())
        return False
    if not voice.claim(sid, voice.P_STEP, "step"):
        return False
    _last_said[sid] = (idx, i, time.time())
    pinpoint.last_ack_at[sid] = time.time()
    await voice.cut_in(sid)
    await voice.say(sid, line, interrupt=True, still=_still(sid, idx, i))
    return True


async def step_done_now(sid: str, sess: dict, step: dict) -> bool:
    """Is this whole step already done on their page right now? Its own proof (the address; the product's check on
    the page, e.g. Voice en-IN-samar and Locale hi-IN), or every action already done there."""
    url = ((actions.active_tab(sid) or {}).get("url") or "")
    if step.get("url_done") and step["url_done"] in url:
        return True
    items = page_items(sid)
    if step.get("check") and items:
        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(sess["pack_id"])
        if conn and hasattr(conn, "step_check") and \
                await conn.step_check(step["check"], items, sess.get("account_id") or ""):
            return True
    acts = of(step)
    if not acts or own_proof(step):
        return False                                    # it has its own proof, and that isn't there yet
    for a in acts:
        if not await _done_now(sid, a):
            return False
    return True


async def _step_done(sid: str, sess: dict, guide: dict, step: dict, idx: int, why: str) -> bool:
    """The step is already done on their page: say so and move on ("The voice is already Hindi. Click Re-Publish
    Agent.") instead of the next action of a step that's finished (Rujal, 8cdfcfff)."""
    if not await step_done_now(sid, sess, step):
        return False
    from . import expect, watcher  # local import: avoid cycle
    _set(sid, {"step": idx, "i": len(of(step)), "say": "", "title": step.get("title")})
    expect.drop(sid)
    await state.add_event(sid, "walk", f"✓ Step {idx + 1} is already done on their page ({why})")
    watcher.step_proven(sid, idx, guide, note=step.get("already") or "That's done.")
    return True


async def _advance(sid: str, sess: dict, guide: dict, step: dict, idx: int, to: int, why: str,
                   at: float | None = None) -> None:
    """They did action to-1 (or a later one): look at their page as it is now, then react and say the next one, as
    one line, or that the step is done."""
    from . import expect  # local import: avoid cycle
    acts = of(step)
    await hub.publish(sid, "feedback", {"ok": True, "ts": time.time()})
    if at is not None:
        await _settled(sid, at)                         # see what the click opened before saying anything
    if await _step_done(sid, sess, guide, step, idx, why):
        return
    to = await _first_todo(sid, acts, to)
    await state.add_event(sid, "walk", f"✓ {why} (action {min(to, len(acts))} of {len(acts)} in step {idx + 1})")
    if to >= len(acts):
        # The step's last action: the step's own check (screen, address, tab) moves on and says what's next.
        _set(sid, {"step": idx, "i": len(acts), "say": "", "title": step.get("title")})
        expect.drop(sid)
        if not own_proof(step):
            # Nothing else could prove it (a demo's "Click Show Example"): doing the last action is the proof.
            from . import watcher  # local import: avoid cycle
            watcher.step_proven(sid, idx, guide)
            return
        fire(_after_last(sid, idx, time.time()))
        return
    say = await _say_of(sid, sess, acts[to])
    miss = missing_line(sid, acts[to])                  # (their page shows it can't be done here: say why first)
    _set(sid, {"step": idx, "i": to, "say": miss or say, "title": step.get("title"), **({"missing": True} if miss else {})})
    await _expect(sid, sess, guide, idx, acts[to], miss or say)
    if miss:
        await state.add_event(sid, "walk", f"'{_label(acts[to])}' isn't on their page: {miss}")
        fire(pinpoint_soon(sid, missing_point(sid, acts[to], miss)))
    exp = "" if miss else explain_once(sid, idx, step)     # (arrived at this step's app: its explanation first)
    await _speak(sid, f"{_reaction(sid) if not miss else ''}{exp + ' ' if exp else ''}{miss or say}", idx, to)


async def _after_last(sid: str, idx: int, t0: float) -> None:
    """The last action is done but the step hasn't moved on: check the page again, else let Claude look."""
    await asyncio.sleep(AFTER_LAST_S)
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("step_index") != idx or sess.get("mode") != "guiding":
            return
        guide = await state.get_guide(sess)
        step = state.current_step(sess, guide)
        url = ((actions.active_tab(sid) or {}).get("url") or "")
        from . import watcher  # local import: avoid cycle
        if step.get("url_done") and step["url_done"] in url:
            watcher.step_proven(sid, idx, guide)
            return
        if step.get("check"):
            from ..llm.tools import CONNECTORS  # local import: avoid cycle
            from ..vision import ocr
            conn = CONNECTORS.get(sess["pack_id"])
            frame = await ocr.latest_frame(sid)
            if conn and frame and hasattr(conn, "step_check") and \
                    await conn.step_check(step["check"], frame["items"], sess.get("account_id") or ""):
                watcher.step_proven(sid, idx, guide)
                return
        from . import expect  # local import: avoid cycle
        await expect.keep_going(sid, t0, f"They did the last part of this step ({step.get('title', '')}), but the "
                                          "screen doesn't show it's done yet.", wait=0.0)
    except Exception:
        log.exception("after the last action failed")


async def resume(sid: str, prefix: str = "") -> bool:
    """Back to the action being waited for (after something else was asked and done): wait for it and say it."""
    w = await walking(sid)
    if not w:
        return False
    sess, guide, step, idx = w
    if time.time() - actions.last_action_at(sid) < 1.5:
        await _settled(sid, time.time() - 0.05)         # a click just now: see the page it led to first
    async with _lock(sid):
        e = await _begin(sid, sess, guide, step, idx)
        c = current(sid, idx)
        if e and c and not c.get("back"):
            # Never an action that isn't on their page (Rujal, 3df285eb): if the address shows they're off the way,
            # the way back instead.
            where = await where_now(sid, sess, guide, idx, c["i"])
            if where["kind"] == "back":
                await _go_back(sid, sess, guide, idx, where, f"{prefix}{not_here_short(where)}".strip())
                return True
    if not e or not c:
        return False
    exp = "" if c.get("missing") else explain_once(sid, idx, step)
    return await _speak(sid, f"{prefix}{exp + ' ' if exp else ''}{c['say']}".strip(), idx, c["i"])


async def where_for_question(sid: str, label: str) -> dict | None:
    """ "Where is it?" about the action being waited for: if the address shows it's on another page, the way back
    (set as what's awaited now) and the line to say. None: it's here, we can't tell, or the question is about
    something else."""
    w = await walking(sid)
    if not w:
        return None
    sess, guide, step, idx = w
    acts = of(step)
    async with _lock(sid):
        c = current(sid, idx)
        if not c or c.get("back") or c["i"] >= len(acts):
            return None
        a = acts[c["i"]]
        want = _label(a) or a.get("type", "").partition("=")[0]
        if label and not ({_norm(x) for x in _alts(label)} & {_norm(x) for x in _alts(want)}):
            return None
        miss = missing_line(sid, a)
        if miss:                                        # not in this list at all (another project): say why
            return {"kind": "missing", "line": miss, "label": missing_point(sid, a, miss) or want}
        where = await where_now(sid, sess, guide, idx, c["i"])
        if where["kind"] != "back":
            return None
        await _go_back(sid, sess, guide, idx, where, "", speak=False)
        where["line"] = not_here(where)
        return where


def not_here_short(where: dict) -> str:
    page = (where.get("page") or "").strip()
    lead = f"You're on {page}." if page.lower().endswith("page") else \
        (f"You're on the {page} page." if page else "You're on another page.")
    return f"{lead} {where['say']}"


# ---------------- what they did ----------------

async def on_click(sid: str, label: str, nav: bool, role: str = "", pointed: bool = False) -> bool:
    """A click. True if this step's actions decided what to say (right, ahead, wrong, or nothing at all)."""
    w = await walking(sid)
    if not w:
        return False
    sess, guide, step, idx = w
    acts = of(step)
    at, before = time.time(), page_sig(sid)
    from . import expect  # local import: avoid cycle
    e = expect.current(sid)
    if e and e.source == "ai" and e.kind == "click" and expect.label_match(label, e.value):
        return False                                    # Claude's own instruction: expect.py reacts, then resume()
    async with _lock(sid):
        c = current(sid, idx)
        if not c:
            await _begin(sid, sess, guide, step, idx)
            c = current(sid, idx)
        i = c["i"] if c else 0
        if c and c.get("missing") and i < len(acts) and not same_label(label, _label(acts[i])):
            fire(_missing_check(sid, idx, i, at))       # switching project: never "No", just what to do next
            return True
        back = (c or {}).get("back")
        if back and same_label(label, back["label"]):
            await hub.publish(sid, "feedback", {"ok": True, "ts": at})     # a green tick: that's the way back
            fire(back_on_track(sid, idx, at, before, nav))   # the way back: look where it took them, say what's next
            return True
        for j in range(i, len(acts)):
            want = acts[j].get("click") or acts[j].get("pick") or ""
            if want and same_label(label, want):
                if c and c.pop("back", None):
                    _set(sid, c)                        # straight to it from the detour
                await _advance(sid, sess, guide, step, idx, j + 1, f"Clicked '{label}'", at=at)
                return True
        if i < len(acts) and any(same_label(label, _label(a)) for a in route(guide, idx, i)
                                 if a is not acts[i] and _label(a)):
            # On the way to this action (also from an earlier step: PizzaCo Hindi Bot while on step 2): never "No".
            if back or nav:
                fire(back_on_track(sid, idx, at, before, nav))
            return True
        if same_label(label, step.get("ok_clicks", "")):
            return True                                 # harmless on this page
        from . import apps  # local import: avoid cycle
        if step.get("app") and apps.current(sid) not in (None, step["app"]):
            return True                                 # another app altogether: apps.py says where to go
        if i >= len(acts):
            return True                                 # all done here: the step's check is moving on
        if not (pointed or nav or (role or "").lower() in BUTTONS):
            return True                                 # not a button or a link (a click on the page itself)
        if acts[i].get("type") or _in_a_form(sid, label, acts):
            # Typing is what's asked, or they clicked a field / its label / its value: that's working on it, never
            # "No" (seen live, 8cdfcfff: a click in the Voice box got "No, that's not it.").
            fire(_check_soon(sid, idx))
            return True
        if not _wrong_ok(sid, label):
            return True
    await _wrong_click(sid, label, idx, i, at, before, nav)    # looks at where it took them first (not in the lock)
    return True


_checking: set[str] = set()


async def on_snapshot(sid: str) -> None:
    """A new view of their page. While the awaited button is missing (another project), the page itself says when it's
    fixed: choosing a project in a dropdown isn't reported as a click (the extension skips dropdown options)."""
    c = _cur.get(sid)
    if not c or sid in _checking:
        return
    _checking.add(sid)
    try:
        if c.get("missing"):
            await _missing_check(sid, c["step"], c["i"], 0.0)
        else:
            await seen_on_page(sid)
    finally:
        _checking.discard(sid)


async def seen_on_page(sid: str) -> bool:
    """Done on their page although no click or typing was reported, so they never have to say "done" (Rujal: "the AI
    should figure out it has been done and move forward, immediately"): the box already says what to type (a choice
    in a dropdown isn't reported), the panel to close is gone (its X is an icon with no text), or the box the next
    action types into has just appeared (the icon that opens the panel). Only on the page where it was asked."""
    c = _cur.get(sid)
    at = _set_page.get(sid)
    if not c or c.get("missing") or c.get("back") or not at or at[:2] != (c.get("step"), c.get("i")) \
            or page_sig(sid) != at[2]:
        return False                                    # (cheap checks first: this runs on every view of the page)
    w = await walking(sid)
    if not w:
        return False
    sess, guide, step, idx = w
    acts = of(step)
    from . import apps, expect  # local import: avoid cycle
    async with _lock(sid):
        c = current(sid, idx)
        if not c or c.get("missing") or c.get("back") or c["i"] >= len(acts) or _set_page.get(sid) != at:
            return False
        i = c["i"]
        a = acts[i]
        if a.get("app") or (step.get("app") and apps.current(sid) not in (None, step["app"])):
            return False                                # tabs and apps: on_page / apps.py
        items = page_items(sid)
        if not items:
            return False
        done = False
        if a.get("while_seen"):
            # The panel is closed only when its words are nowhere on the page: scrolled down inside it, its title is
            # out of view but the panel is still open. Only from the page's own text (the extension), not OCR.
            from ..vision import dom  # local import: avoid cycle
            snap = dom._snap.get(sid)
            if snap and snap.get("items") is items:
                done = not seen(items + (snap.get("offscreen") or []), a["while_seen"])
        elif a.get("type"):
            done = await _done_now(sid, a)
        elif (a.get("click") or a.get("pick")) and i + 1 < len(acts) and acts[i + 1].get("type"):
            f = acts[i + 1]["type"].partition("=")[0].strip()
            popup = actions.open_dialog(sid)
            done = bool(f) and f != "*" and (
                (field_value(items, f) is not None and not any(expect.label_match(x, f) for x in at[3])) or
                (bool(popup) and popup["ts"] > at[4] and _in_popup(popup, f)))   # a popup with its box opened
        if not done:
            return False
        await _advance(sid, sess, guide, step, idx, i + 1, "Seen on their page")
        return True


async def pinpoint_soon(sid: str, label: str) -> None:
    if not label:
        return
    from . import pinpoint  # local import: avoid cycle
    try:
        await pinpoint.show_after_speaking(sid, label, "missing")
    except Exception:
        log.exception("pointing at the way to fix a missing button failed")


async def _missing_check(sid: str, idx: int, i: int, at: float) -> None:
    """After a click while the action's button was missing: once the page has updated, the button is there now
    ("Nice. Click PizzaCo Hindi Bot."), or the next move to get it there ("Choose Default Project.")."""
    try:
        await _settled(sid, at)
        w = await walking(sid)
        if not w or w[3] != idx:
            return
        sess, guide, step, _ = w
        acts = of(step)
        async with _lock(sid):
            c = current(sid, idx)
            if not c or c["i"] != i or not c.get("missing"):
                return
            a = acts[i]
            miss = missing_line(sid, a)
            if miss and miss == c["say"]:
                return                                  # nothing changed yet
            if miss:
                _set(sid, {**c, "say": miss})
                fire(pinpoint_soon(sid, missing_point(sid, a, miss)))
                _last_said.pop(sid, None)               # (a new line for the same action: not a repeat)
                await _speak(sid, miss, idx, i)
                return
            if not _here(page_items(sid), a, actions.open_dialog(sid)):
                return                                  # can't tell yet
            say = await _say_of(sid, sess, a)
            _set(sid, {"step": idx, "i": i, "say": say, "title": step.get("title")})
            await _expect(sid, sess, guide, idx, a, say)
            _last_said.pop(sid, None)
            await state.add_event(sid, "walk", f"'{_label(a)}' is on their page now")
            await _speak(sid, f"{_reaction(sid)}{say}", idx, i)
    except Exception:
        log.exception("checking the page after a click failed")


def _in_a_form(sid: str, label: str, acts: list[dict]) -> bool:
    """Is this click on a field, a field's label or what a field says (on their page, or in this step's typing)?"""
    n = _norm(label)
    if not n:
        return True
    for a in acts:
        f, _, want = (a.get("type") or "").partition("=")
        if n in (_norm(f), _norm(want)):
            return True
    for it in page_items(sid):
        if it.get("field") and n in (_norm(it["field"]), _norm(it["text"])):
            return True
    return False


async def _check_soon(sid: str, idx: int) -> None:
    """After a click inside the form: once the page has settled, the step may already be done (both boxes filled)."""
    try:
        await _settled(sid, time.time())
        w = await walking(sid)
        if not w or w[3] != idx:
            return
        sess, guide, step, _ = w
        async with _lock(sid):
            await _step_done(sid, sess, guide, step, idx, "seen after a click in the form")
    except Exception:
        log.exception("checking the step after a click failed")


def _wrong_ok(sid: str, label: str) -> bool:
    """May a wrong click be answered now? (Not too often, not the same button twice, not while they talk.)"""
    from . import talk  # local import: avoid cycle
    now = time.time()
    last = _wrong.get(sid)
    if last and (now - last[1] < WRONG_GAP_S or (last[0] == _norm(label) and now - last[1] < SAME_WRONG_S)):
        return False
    if talk.get(sid).customer:
        return False                                    # they're saying something: that gets answered
    _wrong[sid] = (_norm(label), now)
    return True


async def _wrong_click(sid: str, label: str, idx: int, i: int, at: float | None = None, before: str = "",
                       nav: bool = False) -> None:
    """A wrong button. The red cross at once; then a look at where it took them, and only then the words: the same
    page -> "No, that's not it. <the action>"; another page -> where they are and the way back, the arrow on it first
    (Rujal, 3df285eb); a page off the guide's way -> Claude looks at the screenshot."""
    at = at or time.time()
    c = current(sid, idx)
    if not c or not c.get("say"):
        return
    await hub.publish(sid, "feedback", {"ok": False, "ts": at})      # a red cross where they clicked
    await state.add_event(sid, "click", f"Wrong click: '{label}' (waiting for: {c['say']})")
    await after_click(sid, at, before, nav)
    w = await walking(sid)
    if not w or w[3] != idx:
        return
    sess, guide, step, _ = w
    async with _lock(sid):
        c = current(sid, idx)
        if not c or c["i"] != i or c.get("back"):
            return                                      # moved on meanwhile (or already on the way back)
        moved = bool(before) and page_sig(sid) != before
        where = await where_now(sid, sess, guide, idx, i, moved=moved)
        if where["kind"] == "app":
            return                                      # another app or tab: apps.py says where to go
        if where["kind"] == "back":
            await _go_back(sid, sess, guide, idx, where, f"{took_you(where)} {where['say']}")
            return
        if where["kind"] == "unknown":
            fire(_look(sid, idx, i, label))
            return
        if await step_done_now(sid, sess, step) or (step.get("success_text") and seen(page_items(sid),
                                                                                       step["success_text"])):
            return                                      # it's done on their page: the step's own check says so
        if not voice.claim(sid, voice.P_STEP, "step"):
            return
        from . import expect  # local import: avoid cycle
        await voice.cut_in(sid)
        await expect.show_now(sid)                      # "No" points at the right one too
        await voice.say(sid, f"No, that's not it. {c['say']}", interrupt=True, still=_still(sid, idx, i))


def _still_back(sid: str, idx: int, label: str):
    def ok() -> bool:
        c = _cur.get(sid)
        return bool(c and c["step"] == idx and (c.get("back") or {}).get("label") == label)
    return ok


async def _go_back(sid: str, sess: dict, guide: dict, idx: int, where: dict, line: str, speak: bool = True) -> None:
    """Off the way: wait for the click that leads back (the arrow on it first), and say where they are and that click.
    The action itself stays the one being waited for; each click on the way back is looked at again."""
    from . import expect  # local import: avoid cycle
    c = current(sid, idx)
    if not c:
        return
    looks = (c.get("back") or {}).get("looks", 0)
    c["back"] = {"label": where["label"], "url": where.get("url", ""), "looks": looks + (1 if where.get("looked") else 0)}
    _set(sid, c)
    item = where.get("item") or {"click": where["label"]}
    await _expect(sid, sess, guide, idx, item, where["say"])
    await state.add_event(sid, "walk", f"↩ Off the way ({where.get('page') or 'another page'}): back via "
                                       f"'{_alts(where['label'])[0] if _alts(where['label']) else where['label']}'")
    if not speak:
        return
    last = _last_said.get(sid)
    key = (idx, f"back:{_norm(where['label'])}")
    if last and last[:2] == key and time.time() - last[2] < SAME_LINE_S:
        return
    if not voice.claim(sid, voice.P_STEP, "step"):
        return
    _last_said[sid] = (*key, time.time())
    await voice.cut_in(sid)
    await expect.show_now(sid)                          # the arrow on the way back first, then the words
    await voice.say(sid, line, interrupt=True, still=_still_back(sid, idx, where["label"]))


async def back_on_track(sid: str, idx: int, at: float | None = None, before: str = "", nav: bool = True,
                        moved: bool = False) -> None:
    """A click on the way back (or the address changed while off the way): look at the page again. Still off the
    way -> the next click back; back where the action is -> "Nice. <the action>"."""
    try:
        if at is not None:
            await after_click(sid, at, before, nav)
        w = await walking(sid)
        if not w or w[3] != idx:
            return
        sess, guide, step, _ = w
        async with _lock(sid):
            c = current(sid, idx)
            if not c or c["i"] >= len(of(step)):
                return
            i, back = c["i"], c.get("back")
            moved = moved or bool(back) or (bool(before) and page_sig(sid) != before)
            where = await where_now(sid, sess, guide, idx, i, moved=moved)
            if where["kind"] == "app":
                return
            if where["kind"] == "ok":
                if back:
                    c.pop("back", None)
                    _set(sid, c)
                    await _expect(sid, sess, guide, idx, of(step)[i], c["say"])
                    await state.add_event(sid, "walk", "✓ Back on the way")
                    await _speak(sid, f"{_reaction(sid)}{c['say']}", idx, i)
                return
            if where["kind"] == "back":
                if back and back["label"] == where["label"]:
                    return                              # still the same click back: already said
                line = f"{_reaction(sid)}{where['say']}" if back else f"{took_you(where)} {where['say']}"
                await _go_back(sid, sess, guide, idx, where, line)
                return
        fire(_look(sid, idx, i, ""))                    # off the way and nothing on screen leads back: Claude looks
    except Exception:
        log.exception("back on track failed")


async def _off_way_soon(sid: str, idx: int, url: str) -> None:
    """The address changed with no click of ours to explain it (Back button, a typed address, a link we didn't see):
    if they stay on a page off the way, say where they are and the way back."""
    await asyncio.sleep(OFF_ROUTE_WAIT_S)
    from . import talk  # local import: avoid cycle
    if url_now(sid).split("#")[0] != url.split("#")[0] or talk.get(sid).customer:
        return
    c = current(sid, idx)
    if not c or (c.get("back") and c["back"].get("url", "").split("#")[0] == url.split("#")[0]):
        return
    await back_on_track(sid, idx, moved=True)


class WayBack(BaseModel):
    page: str = Field(description="The page they're on, 1-4 words, as the page calls itself (e.g. 'Account settings')")
    on_the_way: bool = Field(description="True if what they were asked to do can be done on this screen")
    target: str = Field("", description="The EXACT visible text of the ONE thing to click to get back on the way; "
                                        "empty if on_the_way")
    say: str = Field("", description="One short spoken instruction for that click, e.g. 'Click Agents in the left "
                                     "menu.'; empty if on_the_way")


LOOK_SYSTEM = """You help a non-technical customer on a live call in {product}. They were on their way to do one
thing, and a click took them to another page. Look at their screen (the screenshot and the page text) and find the
ONE click that gets them back on the way (usually a menu item, a tab, a 'back' link, or an item from the way there).
Use only what's really on this screen. Plain words."""


async def _look(sid: str, idx: int, i: int, label: str) -> None:
    """Off the guide's way and nothing on screen leads back by itself: Claude looks at the screenshot and says which
    page this is and the one click back (Rujal: "always see the screenshot, then figure it out"; a little more spent
    on vision is fine). At most MAX_LOOKS per detour."""
    from ..agents import llm
    from ..vision import ocr
    try:
        c = current(sid, idx)
        if not c or not llm.enabled() or (c.get("back") or {}).get("looks", 0) >= MAX_LOOKS \
                or time.time() - _looked.get(sid, 0) < LOOK_GAP_S:
            return
        _looked[sid] = time.time()
        sess = await state.get_session(sid)
        guide = await state.get_guide(sess)
        acts = of(state.current_step(sess, guide))
        if i >= len(acts):
            return
        r = route(guide, idx, i)
        items = page_items(sid)
        frame = await ocr.latest_frame(sid)
        content: list = []
        if frame and not frame.get("ours") and frame.get("jpeg"):
            content.append(await llm.image_block_async(frame["jpeg"]))
        pack = await get_db().packs.find_one({"_id": sess["pack_id"]}, {"name": 1}) or {}
        content.append({"type": "text", "text": (
            f"They were asked to: {c['say']}\n"
            f"The way there in the guide: {' -> '.join(_alts(_label(a))[0] for a in r if _label(a)) or '(none)'}\n"
            + (f"They clicked '{label}' by mistake.\n" if label else "They left that page.\n")
            + f"Page address: {url_now(sid) or '(unknown)'}\n"
            f"Page text: {' | '.join(it['text'] for it in items[:150])[:2500] or '(see the screenshot)'}")})
        await state.add_event(sid, "walk", "👀 Off the guide's way: Claude looks at the screen")
        res = await llm.ask(WayBack, LOOK_SYSTEM.format(product=pack.get("name", "the product")), content,
                            effort="low", max_tokens=800)
    except Exception as e:      # never stuck on a look: the help ladder still has the action
        log.warning("looking at the off-way screen failed: %s", e)
        return
    w = await walking(sid)
    if not w or w[3] != idx:
        return
    sess, guide, step, _ = w
    async with _lock(sid):
        c = current(sid, idx)
        if not c or c["i"] != i:
            return
        if res.on_the_way or not res.target.strip():
            if c.pop("back", None):
                _set(sid, c)
            await _expect(sid, sess, guide, idx, of(step)[i], c["say"])
            await _speak(sid, (f"No, that's not it. {c['say']}" if label else c["say"]), idx, i)
            return
        where = {"kind": "back", "label": res.target.strip(), "say": res.say.strip() or f"Click {res.target.strip()}.",
                 "page": res.page.strip(), "url": url_now(sid), "looked": True}
        back = c.get("back")
        line = f"{_reaction(sid)}{where['say']}" if back else f"{took_you(where)} {where['say']}"
        await _go_back(sid, sess, guide, idx, where, line)


async def on_typed(sid: str, field_: str, value: str) -> bool:
    """Typing or a choice in a field. True if it was this step's action (or a later one)."""
    w = await walking(sid)
    if not w:
        return False
    sess, guide, step, idx = w
    acts = of(step)
    async with _lock(sid):
        c = current(sid, idx)
        i = c["i"] if c else 0
        for j in range(i, len(acts)):
            if acts[j].get("type") and _typed_ok(acts[j]["type"], field_, value):
                await _advance(sid, sess, guide, step, idx, j + 1, f"Typed '{value}' in '{field_}'")
                return True
    return False


async def on_page(sid: str, url: str) -> bool:
    """The tab in front or its address changed. True if that did this step's action (or a later one)."""
    w = await walking(sid)
    if not w or not url:
        return False
    sess, guide, step, idx = w
    acts = of(step)
    prev = _page_url.get(sid)
    _page_url[sid] = url.split("#")[0]
    changed = bool(prev) and prev != url.split("#")[0]
    async with _lock(sid):
        c = current(sid, idx)
        if not c:
            return False
        i = c["i"]
        if i >= len(acts):
            return False
        from . import apps  # local import: avoid cycle
        pack = await apps._pack(sess["pack_id"])
        app = apps.from_url(pack, url)
        for j in range(len(acts) - 1, i - 1, -1):
            a = acts[j]
            if (a.get("app") and a["app"] == app) or \
                    (a.get("done_url") and any(p in url for p in _alts(a["done_url"]))):
                if j == len(acts) - 1 and (step.get("url_done") and step["url_done"] in url):
                    return False                        # the step itself is proven by this address (apps.py)
                if c.pop("back", None):
                    _set(sid, c)
                await _advance(sid, sess, guide, step, idx, j + 1,
                               f"On {apps.name_of(pack, app) if a.get('app') else url[:60]}")
                return True
        if changed and app and app == step.get("app"):
            # Another page of this app, and no action of this step explains it: on the way back (a detour), or
            # off the way without a click we saw (Back button, typed address). Look again, like after a click.
            if c.get("back"):
                fire(back_on_track(sid, idx, moved=True))
            else:
                fire(_off_way_soon(sid, idx, url))
    return False
