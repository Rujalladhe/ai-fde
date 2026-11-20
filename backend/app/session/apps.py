"""Which app (browser tab) the customer is on, and saying so at once, like a person looking over their shoulder.

A pack can span several apps (the Agora + Murf demo: Agora Console and the Murf dashboard). The pack lists them
("apps": id, name, url, markers) and each guide step says which app it happens in ("app"). Then:
- wrong app for this step -> "You're on Murf right now. This step is in the Agora Console tab: switch to it."
- back on the right app   -> "Now you're on Agora Console. <the step's instruction>"
Deterministic: the app comes from the tab's URL (the extension's page snapshot, ~0.2 s after the switch) or from
words only that app shows (the shared screen), never from a guess, so it can't name a tab that isn't there.
"""
import asyncio
import logging
import time

from ..db import get_db
from . import state, voice

log = logging.getLogger("apps")
STABLE_S = 0.6              # a screen-text detection must hold this long (a tab switch flickers through other pages)
PAGE_WAIT_S = 4.0           # on a page the step doesn't need for this long (and nobody guiding them there): say so

_last: dict[str, dict] = {}          # sid -> {"app", "ts", "said": {(step, app)}, "pending": (app, since)}
_packs: dict[str, tuple[float, dict]] = {}


async def _pack(pack_id: str) -> dict:
    hit = _packs.get(pack_id)
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    p = await get_db().packs.find_one({"_id": pack_id}) or {}
    _packs[pack_id] = (time.time(), p)
    return p


def from_url(pack: dict, url: str) -> str | None:
    u = (url or "").lower()
    for a in pack.get("apps") or []:
        if a.get("url") and a["url"].lower() in u:
            return a["id"]
    return None


def from_text(pack: dict, text: str) -> str | None:
    """The app whose own words are on screen (at least 2 markers, and clearly more than any other app)."""
    scores = []
    for a in pack.get("apps") or []:
        n = sum(1 for m in a.get("markers") or [] if m in text)
        scores.append((n, a["id"]))
    scores.sort(reverse=True)
    if not scores or scores[0][0] < 2 or (len(scores) > 1 and scores[0][0] < scores[1][0] + 2):
        return None
    return scores[0][1]


def name_of(pack: dict, app_id: str) -> str:
    return next((a.get("name", app_id) for a in pack.get("apps") or [] if a["id"] == app_id), app_id)


def go_line(sid: str, pack: dict, app_id: str) -> str:
    """How to get to app_id, for someone who may not have it open at all (Rujal: "think like the person hasn't opened
    anything yet"): its tab is open -> "Go to the Murf tab."; no tab for it -> "I don't see Murf open yet. Open murf.ai
    in a new tab." (from the extension's list of open tabs; without it we can't tell, so both)."""
    from . import actions  # local import: avoid cycle
    app = next((a for a in pack.get("apps") or [] if a["id"] == app_id), {"id": app_id})
    name, url = app.get("name", app_id), app.get("url", "")
    # In detail, for someone who has never done it (Rujal: "open, close, go left, go right: say it in detail"):
    # which tab, where; and how to open a new one (once it's open, expect.new_tab says what to type there).
    if not url:
        return f"Go to the {name} tab, at the top of your browser."
    if not actions.tabs_known(sid):
        return f"Go to the {name} tab at the top of your browser, or open {url} in a new tab."
    tab = actions.find_tab(sid, url)
    if tab:
        return f"Go to the {name} tab: {tab_place(sid, tab)}."
    return f"Let's open {url} in a new tab: click the plus sign at the top of your browser, right after your last tab."


_ORDINAL = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")


def tab_place(sid: str, tab: dict) -> str:
    """Where that tab is: "the third tab from the left, at the top of your browser" (and "in your other Chrome window"
    when it's not in the window in front)."""
    from . import actions  # local import: avoid cycle
    same = sorted((t for t in actions.mem(sid).tabs.values() if t.get("window") == tab.get("window")),
                  key=lambda t: t.get("index", 0))
    n = next((k for k, t in enumerate(same) if t.get("id") == tab.get("id")), None)
    where = "at the top of your browser"
    if n is not None and n < len(_ORDINAL) and len(same) > 1:
        where = f"the {_ORDINAL[n]} tab from the left, {where}"
    front = actions.active_tab(sid)
    if front and front.get("window") != tab.get("window"):
        where += ", in your other Chrome window"
    return where


def is_open(sid: str, pack: dict, app_id: str) -> bool:
    """Is there a tab for app_id? (True when we can't tell: no extension.)"""
    from . import actions  # local import: avoid cycle
    app = next((a for a in pack.get("apps") or [] if a["id"] == app_id), {})
    return not app.get("url") or not actions.tabs_known(sid) or bool(actions.find_tab(sid, app["url"]))


def current(sid: str) -> str | None:
    return (_last.get(sid) or {}).get("app")


def left_app(sid: str) -> None:
    """Nothing of the product is in front (the meeting page, a search): coming back to it is news again."""
    m = _last.get(sid)
    if m:
        m["app"] = None


def forget(sid: str) -> None:
    _last.pop(sid, None)


async def seen(sid: str, app_id: str | None, source: str) -> None:
    """The customer is on app_id now (from the tab URL, or from the screen's words). Speak if it matters."""
    if not app_id:
        return
    m = _last.setdefault(sid, {"app": None, "ts": 0.0, "said": set()})
    if app_id == m["app"]:
        return
    prev, m["app"], m["ts"] = m["app"], app_id, time.time()
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess) \
            or sess.get("phase") == "confirm":
        # (While the AI is still asking "is this the problem?", tabs aren't talked about yet.)
        log.info("tab %s: on %s, not speaking (mode %s, agent %s, phase %s)", sid, app_id, (sess or {}).get("mode"),
                 bool((sess or {}).get("agent_id")), (sess or {}).get("phase"))
        return
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if not step or not step.get("app"):
        return
    pack = await _pack(sess["pack_id"])
    here, need = name_of(pack, app_id), name_of(pack, step["app"])
    key = (sess.get("step_index", 0), app_id)
    from .watcher import opening  # local import: avoid cycle
    from . import expect  # local import: avoid cycle
    if app_id != step["app"]:
        await expect.mark_app_tab(sid, sess, step["app"])        # the tab to go to turns red in the tab strip
        if key in m["said"]:
            return
        text = f"That's {here}. {go_line(sid, pack, step['app'])}"
    else:
        from ..ws import hub
        await hub.publish(sid, "clear_tab", {"ts": time.time()})  # they're there: the red tab mark goes
        if step.get("actions"):
            return            # one action at a time: session/walk.py reacts to arriving here ("Nice. Click ...")
        key = (sess.get("step_index", 0), app_id, "ok")
        if key in m["said"]:
            return
        text = ("Good. " if prev else f"I see {need}. ") + opening(step, sid, sess.get("step_index", 0))
    m["said"].add(key)
    await state.add_event(sid, "tab", f"On {here} ({source}): {'right' if app_id == step['app'] else 'wrong'} tab "
                                      f"for step {sess.get('step_index', 0) + 1}")
    from . import watcher  # local import: avoid cycle
    if sid in watcher._busy or not voice.claim(sid, voice.P_REACT, "tab"):
        return                                     # a step change (or another reaction) is being said: one voice
    await voice.cut_in(sid)                        # mid-sentence about the old tab? stop, like a person would
    await voice.say_fast(sid, text, interrupt=True)   # prepared in advance (expect.warm_next): heard at once


def no_page(url: str) -> bool:
    """about:blank and friends: the meeting's floating call box (a Picture-in-Picture window), never a page they're
    working on. Seen live (bf5ec77d): it counted as 'left the product', and four answers were dropped as stale."""
    u = (url or "").strip().lower()
    return not u or u.startswith("about:")


async def on_url(sid: str, pack_id: str, url: str) -> None:
    """Fast path: the extension's snapshot of the tab that just came to the front (~0.2 s after the switch)."""
    if no_page(url):
        return
    pack = await _pack(pack_id)
    app_id = from_url(pack, url)
    log.info("tab %s: %s -> %s", sid, (url or "")[:60], app_id)
    if not app_id:
        left_app(sid)
    await seen(sid, app_id, "tab")
    if app_id:
        await _page(sid, app_id, url)


async def _page(sid: str, app_id: str, url: str) -> None:
    """The page inside the app, from its address: the step's own page = done ("url_done", e.g. the Models tab);
    a step that needs a certain page ("url") and they're elsewhere in that app = say so at once."""
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id"):
        return
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if not step or step.get("app") != app_id:
        return
    from . import watcher  # local import: avoid cycle
    idx = sess.get("step_index", 0)
    if step.get("url_done") and step["url_done"] in url:
        watcher.step_proven(sid, idx, guide)
        return
    m = _last.setdefault(sid, {"app": app_id, "ts": 0.0, "said": set()})
    need = step.get("url")
    if step.get("actions"):
        need = None           # one action at a time: its own action takes them to the right page ("Click Models.")
    if need and need not in url:
        key = (idx, "page", url.split("?")[0], url.split("tab=")[-1][:20] if "tab=" in url else "")
        if key in m["said"] or sid in watcher._busy:
            return
        # Not at once: pages on the way there (Agents list -> the bot -> Models) aren't wrong. Seen live: "Not that
        # page" on every page while the AI was walking them there. Only if they stay on it, and nobody is guiding.
        await asyncio.sleep(PAGE_WAIT_S)
        from . import actions, expect  # local import: avoid cycle
        here = actions.active_tab(sid)
        e = expect.current(sid)
        sess = await state.get_session(sid)
        if (here and (here.get("url") or "").split("#")[0] != url.split("#")[0]) or (e and e.source == "ai") \
                or not sess or sess.get("step_index") != idx or key in m["said"]:
            return
        if not voice.claim(sid, voice.P_FOLLOW, "page"):
            return
        m["said"].add(key)
        await state.add_event(sid, "tab", f"Wrong page for step {idx + 1}: {url[:80]}")
        await voice.say(sid, f"Not that page. {step.get('url_hint') or watcher.spoken(step)}")


async def on_text(sid: str, pack_id: str, text: str) -> None:
    """Fallback (no extension): the shared screen's words. Only after they've held for a moment. With the extension
    the tab's address says which app is in front; the screen can show two apps at once (a whole screen shared), and
    reading it made the AI think they were on Agora while they were on Murf (bf5ec77d, 125.7 s)."""
    from . import actions  # local import: avoid cycle
    if actions.tabs_known(sid):
        return
    pack = await _pack(pack_id)
    app_id = from_text(pack, text)
    m = _last.setdefault(sid, {"app": None, "ts": 0.0, "said": set()})
    if not app_id or app_id == m["app"] or m.get("pending") == app_id:
        return
    m["pending"] = app_id
    import asyncio
    await asyncio.sleep(STABLE_S)                  # frames come only on change: re-check the latest one
    from ..vision import ocr
    latest = await ocr.latest_frame(sid)
    m.pop("pending", None)
    if latest and from_text(pack, latest["text"]) == app_id:
        await seen(sid, app_id, "screen")


def describe(sid: str, pack: dict) -> str:
    """For the AI's prompt: the app on screen, as a fact."""
    app_id = current(sid)
    return name_of(pack, app_id) if app_id else ""
