"""Which app (browser tab) the customer is on, and saying so at once, like a person looking over their shoulder.

A pack can span several apps (the Agora + Murf demo: Agora Console and the Murf dashboard). The pack lists them
("apps": id, name, url, markers) and each guide step says which app it happens in ("app"). Then:
- wrong app for this step -> "You're on Murf right now. This step is in the Agora Console tab: switch to it."
- back on the right app   -> "Now you're on Agora Console. <the step's instruction>"
Deterministic: the app comes from the tab's URL (the extension's page snapshot, ~0.2 s after the switch) or from
words only that app shows (the shared screen), never from a guess, so it can't name a tab that isn't there.
"""
import logging
import time

from ..db import get_db
from . import state, voice

log = logging.getLogger("apps")
STABLE_S = 0.6              # a screen-text detection must hold this long (a tab switch flickers through other pages)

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


def current(sid: str) -> str | None:
    return (_last.get(sid) or {}).get("app")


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
    if not sess or sess.get("mode") != "guiding" or not sess.get("agent_id") or state.listening(sess):
        log.info("tab %s: on %s, not speaking (mode %s, agent %s)", sid, app_id, (sess or {}).get("mode"),
                 bool((sess or {}).get("agent_id")))
        return
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)
    if not step or not step.get("app"):
        return
    pack = await _pack(sess["pack_id"])
    here, need = name_of(pack, app_id), name_of(pack, step["app"])
    key = (sess.get("step_index", 0), app_id)
    if app_id != step["app"]:
        if key in m["said"]:
            return
        text = f"You're on {here} right now. This step is in the {need} tab, so switch to that one."
    else:
        key = (sess.get("step_index", 0), app_id, "ok")
        if key in m["said"]:
            return
        text = (f"Now you're on {need}. " if prev else f"I can see {need} now. ") + step["instruction"]
    m["said"].add(key)
    await state.add_event(sid, "tab", f"On {here} ({source}): {'right' if app_id == step['app'] else 'wrong'} tab "
                                      f"for step {sess.get('step_index', 0) + 1}")
    from . import watcher  # local import: avoid cycle
    if sid in watcher._busy:
        return                                     # a step change is being announced: it covers this
    await voice.cut_in(sid)                        # mid-sentence about the old tab? stop, like a person would
    await voice.say(sid, text, interrupt=True)


async def on_url(sid: str, pack_id: str, url: str) -> None:
    """Fast path: the extension's snapshot of the tab that just came to the front (~0.2 s after the switch)."""
    pack = await _pack(pack_id)
    app_id = from_url(pack, url)
    log.info("tab %s: %s -> %s", sid, (url or "")[:60], app_id)
    await seen(sid, app_id, "tab")


async def on_text(sid: str, pack_id: str, text: str) -> None:
    """Fallback (no extension): the shared screen's words. Only after they've held for a moment."""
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
