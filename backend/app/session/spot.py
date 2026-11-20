"""The specialist points by tapping the customer's screen: the red circle and arrow go on that very button.

Rujal (2026-11-20): "in the live video, if I zoom in on the video on mobile and click some button on that screen, it
should pop the red colour and the arrow should come at once; instead of typing the name". Before, the specialist view
had a box to type a button's text.

The tap comes as a spot on the shared screen (0..1 across and down). The extension's view of their page and the
screen's words give where that is on the page (dom.page_point); the extension then draws on whatever is there (a
button, a link, an icon with no text, a field), and says back what it drew, so the specialist's view puts the same
red box on it. Without the page (no extension view, another app), the words under the finger are pointed at by text.
A tap on one of their browser tabs marks that tab red.
"""
import difflib
import time

from ..db import get_db
from ..vision import dom, ocr
from ..ws import hub
from . import actions, state

_last: dict[str, dict] = {}            # sid -> the latest tap: its id and how the page maps onto the screen image


async def _screen(sid: str) -> dict | None:
    """The latest shared-screen image's size and its own OCR words (in its pixels). The frame the AI reads may be the
    page's words instead (dom.merge), placed with the very mapping we want to work out, so the stored one is used."""
    f = ocr._latest.get(sid)
    if f and f.get("source") == "screen":
        return f
    return await get_db().frames.find_one({"_id": sid}, {"w": 1, "h": 1, "items": 1})


def _tab_under(sid: str, word: dict | None) -> dict | None:
    """The one open tab whose title starts like the words under the finger. Titles are cut short in the tab strip and
    OCR misreads a letter now and then ('MurfAl' for 'Murf AI'), so the start is compared, a little loosely."""
    w = actions._norm(word["text"]) if word else ""
    if len(w) < 3:
        return None
    found = []
    for t in actions.mem(sid).tabs.values():
        if actions._OURS.search(t.get("url") or ""):
            continue
        title = actions._norm(t.get("title"))
        if w in title or difflib.SequenceMatcher(None, w, title[:len(w)]).ratio() >= 0.8:
            found.append(t)
    return found[0] if len(found) == 1 else None


def _short(text: str, n: int = 60) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


async def point_at(sid: str, u: float, v: float, tap: str = "") -> dict:
    """The specialist tapped (u, v) of the customer's shared screen. Draw the pointer there on their page.
    Returns what was pointed at, for the specialist's view: target (its words), box (0..1 of the screen, when known),
    exact (the very spot on the page, not a search for the words), extension (their browser can draw it at all)."""
    u, v = min(max(float(u), 0.0), 1.0), min(max(float(v), 0.0), 1.0)
    sess = await state.get_session(sid)
    screen = await _screen(sid)
    extension = hub.count(sid, "extension") > 0
    if not sess or not screen or not screen.get("w") or not screen.get("h"):
        return {"ok": False, "why": "no_screen", "extension": extension}
    w, h, words = int(screen["w"]), int(screen["h"]), screen.get("items") or []
    page = dom.page_point(sid, u, v, w, h, words)
    from .expect import _LABELS, _text  # local import: avoid cycle
    lang = sess.get("language") or "en"

    if page and page.get("outside"):
        # Above the page: their browser's tabs. A tab's title under the finger -> that tab turns red.
        word = dom.nearest(words, u * w, v * h, slop=12)
        tab = _tab_under(sid, word)
        if tab and not tab.get("active"):
            name = actions.tab_name(tab)
            await hub.publish(sid, "point_tab", {
                "match": tab.get("title") or word["text"].strip(), "tab_id": tab.get("id"), "action": "open",
                "group": await _text(_LABELS, "tab_open", lang),
                "hint": await _text(_LABELS, "tab_open_hint", lang, name=name), "ts": time.time()})
            await state.add_event(sid, "highlight", f"The specialist pointed at the tab '{name}'")
            return {"ok": True, "target": name, "tab": True, "box": None, "exact": True, "extension": extension}
        return {"ok": False, "why": "outside", "extension": extension}

    data = {"target": "", "box": None, "why": "specialist", "by": "specialist", "id": str(tap)[:40],
            "label": await _text(_LABELS, "click", lang), "action": "click", "ts": time.time()}
    box = None
    if page:
        it = dom.item_at(sid, page["x"], page["y"])
        data["target"] = it["text"] if it else ""
        data["spot"] = [round(page["x"] / page["vw"], 4), round(page["y"] / page["vh"], 4)]
        data["url"] = page["url"]
        if it:
            box = dom.to_screen(page["map"], it["box"], w, h)
        _last[sid] = {"id": data["id"], "map": page["map"], "vw": page["vw"], "vh": page["vh"], "w": w, "h": h,
                      "ts": time.time()}
    else:
        # Their page isn't known here (no extension view, or another app is shared): the words under the finger.
        word = dom.nearest(words, u * w, v * h, slop=12)
        if not word:
            return {"ok": False, "why": "nothing_here", "extension": extension}
        data["target"] = word["text"]
        x, y, bw, bh = word["box"]
        box = [round(x / w, 4), round(y / h, 4), round(bw / w, 4), round(bh / h, 4)]
        _last[sid] = {"id": data["id"], "map": None, "ts": time.time()}
    await hub.publish(sid, "point", data)
    what = _short(data["target"])
    await state.add_event(sid, "highlight", f"The specialist pointed at '{what}'" if what else
                          "The specialist pointed at a spot on their screen")
    return {"ok": True, "target": what, "box": box, "exact": "spot" in data, "extension": extension}


async def on_drawn(sid: str, msg: dict) -> None:
    """The extension drew the specialist's pointer: tell the specialist's view what it's on and where (the red box on
    their copy of the screen goes onto the very thing the customer sees circled)."""
    last = _last.get(sid) or {}
    tap = str(msg.get("id") or "")[:40]
    if tap and last.get("id") and tap != last["id"]:
        return                                              # an older tap: a newer one is on its way
    box = None
    rect = msg.get("rect")
    m = last.get("map")
    if m and isinstance(rect, list) and len(rect) == 4 and all(isinstance(n, (int, float)) for n in rect):
        page_box = [rect[0] * last["vw"], rect[1] * last["vh"], rect[2] * last["vw"], rect[3] * last["vh"]]
        box = dom.to_screen(m, page_box, last["w"], last["h"])
    label = _short(msg.get("label") if isinstance(msg.get("label"), str) else "")
    await hub.publish(sid, "spot", {"id": tap, "shown": True, "box": box, "label": label, "ts": time.time()})


async def clear(sid: str) -> None:
    """The specialist took the pointer away."""
    _last.pop(sid, None)
    await hub.publish(sid, "unpoint", {"ts": time.time(), "by": "specialist"})
    await hub.publish(sid, "clear_tab", {"ts": time.time()})
