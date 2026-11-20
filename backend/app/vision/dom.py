"""Reading the product page directly (from the browser extension) instead of OCR'ing the screen.

The extension sends the page's real text with positions and states (greyed-out buttons, switches, field values,
headings, red text, what's above/below the visible area) ~250 ms after any change. That is exact and instant.

Trust, but verify: the snapshot comes from the customer's ACTIVE tab, which may not be the tab they share. So a
snapshot is only used once the shared screen's OCR matches it (same words on screen); the match also gives the
mapping from page coordinates to screen-image pixels (for circles on the screenshot). OCR keeps running as the
fallback (other apps, no extension) and as the check.
"""
import logging
import re
import statistics
import time

from . import ocr, redact

log = logging.getLogger("dom")
MATCH_TTL_S = 20          # a confirmed match holds this long without a new frame confirming it
SNAP_MAX_AGE_S = 15

_snap: dict[str, dict] = {}       # sid -> latest redacted snapshot
_link: dict[str, dict] = {}       # sid -> {"until", "sx", "sy", "ox", "oy"} page CSS px -> screen pixels


def _items(snap: dict) -> tuple[list[dict], list[dict]]:
    """(visible items, off-screen items), redacted, in page CSS pixels, with their states."""
    raw = []
    for it in (snap.get("items") or [])[:800]:
        if not isinstance(it, dict) or not isinstance(it.get("t"), str) or not isinstance(it.get("b"), list):
            continue
        item = {"text": it["t"][:200], "box": [int(v) for v in it["b"][:4]], "score": 1.0}
        for src, dst in (("d", "disabled"), ("c", "checked"), ("k", "kind"), ("h", "heading"), ("r", "red"),
                         ("f", "field"), ("v", "has_value"), ("req", "required"), ("o", "offscreen")):
            if it.get(src) is not None:
                item[dst] = it[src]
        raw.append(item)
    red, _ = redact.redact(raw)
    for a, b in zip(raw, red):           # redact() copies items; keep the states
        b.update({k: v for k, v in a.items() if k not in ("text", "box")})
    return [i for i in red if not i.get("offscreen")], [i for i in red if i.get("offscreen")]


async def on_snapshot(sid: str, snap: dict) -> None:
    """A page snapshot arrived from the extension."""
    try:
        visible, off = _items(snap)
    except Exception:
        log.exception("bad snapshot")
        return
    _snap[sid] = {"ts": time.time(), "url": str(snap.get("url", ""))[:300], "title": str(snap.get("title", ""))[:200],
                  "items": visible, "offscreen": off, "vw": _num(snap.get("vw")), "vh": _num(snap.get("vh"))}
    if not confirmed(sid) and not in_front(sid):
        return
    prev = await ocr.latest_frame(sid)
    if not prev:
        return                                          # (nothing shared yet: never guide blind)
    frame = _as_frame(sid, prev, [])
    frame["changed"] = frame["text"] != prev.get("text")
    ocr.put_latest(sid, frame)
    if frame["changed"]:
        from ..session import watcher  # local import: avoid cycle
        await watcher.on_frame(sid, frame)


def confirmed(sid: str) -> bool:
    link, snap = _link.get(sid), _snap.get(sid)
    return bool(link and snap and link["until"] > time.time() and time.time() - snap["ts"] < SNAP_MAX_AGE_S)


def in_front(sid: str) -> bool:
    """Is the latest snapshot the page of the tab in front of them right now (the extension knows their active tab)?
    Then it is what they're looking at, at once, before the shared screen's OCR has caught up. Rujal (125f6af2): "when
    I click Agents it should consider the Agents page immediately". Seen there: they clicked Outbound Campaigns, the
    address changed 0.3 s later, but the shared screen's text needed 2.3 s (the OCR words of the browser's own bars
    kept the page from being matched), so 3 s later the AI said "the page still shows the Agents list, click it once
    more", then 15 s later "great, you're on the Outbound Campaigns page"."""
    snap = _snap.get(sid)
    if not snap or time.time() - snap["ts"] > SNAP_MAX_AGE_S:
        return False
    from ..session import actions  # local import: avoid cycle
    tab = actions.active_tab(sid)
    return bool(tab and tab.get("url")) and tab["url"].split("#")[0] == snap["url"].split("#")[0]


def _key(t: str) -> str:
    return ocr._compact(t)


def check_match(sid: str, frame: dict) -> bool:
    """Does the shared screen show the page we have a snapshot of? Also learns the page->screen mapping."""
    snap = _snap.get(sid)
    if not snap or time.time() - snap["ts"] > SNAP_MAX_AGE_S:
        return False
    dom = {}
    for it in snap["items"]:
        k = _key(it["text"])
        if len(k) >= 4:
            dom.setdefault(k, it)
    pairs = []
    for it in frame["items"]:
        k = _key(it["text"])
        if len(k) >= 4 and k in dom:
            pairs.append((it["box"], dom[k]["box"]))
    screen_words = {_key(i["text"]) for i in frame["items"] if len(_key(i["text"])) >= 4}
    if len(pairs) < 3 or len(pairs) < 0.35 * max(1, len(screen_words)):
        _link.pop(sid, None)                 # the shared screen is something else (another tab or app)
        return False
    sx = statistics.median(o[2] / d[2] for o, d in pairs if d[2] > 0)
    sy = statistics.median(o[3] / d[3] for o, d in pairs if d[3] > 0)
    ox = statistics.median(o[0] - sx * d[0] for o, d in pairs)
    oy = statistics.median(o[1] - sy * d[1] for o, d in pairs)
    _link[sid] = {"until": time.time() + MATCH_TTL_S, "sx": sx, "sy": sy, "ox": ox, "oy": oy}
    return True


def _map(sid: str, box: list[int]) -> list[int]:
    l = _link.get(sid)
    if not l:
        return list(box)                                # not matched to the screen image yet: page pixels
    x, y, w, h = box
    return [int(l["ox"] + l["sx"] * x), int(l["oy"] + l["sy"] * y), max(1, int(l["sx"] * w)), max(1, int(l["sy"] * h))]


def _as_frame(sid: str, screen: dict, ocr_items: list[dict]) -> dict:
    """The screen image with the page's exact text and states (plus any OCR text the page doesn't have, e.g. images)."""
    items = [{**i, "box": _map(sid, i["box"])} for i in _snap[sid]["items"]]
    known = {_key(i["text"]) for i in items}
    items += [i for i in ocr_items if _key(i["text"]) not in known]
    items.sort(key=lambda i: (i["box"][1] // 12, i["box"][0]))
    return {"jpeg": screen["jpeg"], "items": items, "text": ocr.ocr_text(items), "w": screen["w"], "h": screen["h"],
            "ts": time.time(), "changed": True, "hidden": screen.get("hidden", 0), "engine": "page",
            "source": "page", "url": _snap[sid]["url"]}


def merge(sid: str, frame: dict, prev: dict | None) -> dict:
    """Called for every new screen frame (after OCR): if it shows the snapshot's page, use the page's exact text."""
    if not check_match(sid, frame):
        return frame
    merged = _as_frame(sid, frame, frame["items"])
    merged["changed"] = prev is None or merged["text"] != prev.get("text")
    merged["ocr_engine"] = frame.get("engine")
    return merged


def where(sid: str, target: str) -> str | None:
    """'below' / 'above' when the page has this text outside the visible area (exact scroll hints)."""
    snap = _snap.get(sid)
    if not snap or not (confirmed(sid) or in_front(sid)):
        return None
    for alt in (target or "").split("|"):
        k = _key(alt)
        if not k:
            continue
        for it in snap["offscreen"]:
            if _key(it["text"]) == k or (len(k) >= 4 and k in _key(it["text"])):
                return it.get("offscreen")
    return None


def _num(v) -> float:
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        return 0.0


# Words that already say where something is: then nothing is added.
PLACE_WORDS = re.compile(r"\b(left|right|top|bottom|middle|cent(er|re)|corner|menu|sidebar|header|footer|below|above|"
                         r"under|underneath|next to|beside|panel|popup|pop-up|dialog|box that opened|row|column|"
                         r"list|tab bar|address bar|toolbar|further down|scroll)\b", re.I)


def place(sid: str, label: str) -> str:
    """Where `label` is on their page, in words a first-time user can follow ("in the menu on the left", "at the top
    right", "in the middle of the page"), from the page's own layout. '' when it isn't on the visible page.
    Rujal (2026-11-20): "it expects the person to know; open, close, go left, go right: it should say it in detail"."""
    snap = _snap.get(sid)
    if not snap or time.time() - snap["ts"] > SNAP_MAX_AGE_S or not snap.get("vw") or not snap.get("vh"):
        return ""
    it = ocr.find_any(snap["items"], label, strict=True) if label else None
    if not it:
        return ""
    x, y, w, h = it["box"]
    cx, cy = (x + w / 2) / snap["vw"], (y + h / 2) / snap["vh"]
    side = "left" if cx < 0.33 else "right" if cx > 0.67 else ""
    if cy < 0.12:
        return f"at the top {side}".strip()
    if cy > 0.88:
        return f"at the bottom {side}".strip()
    if cx < 0.2:
        return "in the menu on the left"
    if cx > 0.75:
        return "on the right side"
    if cx < 0.33:
        return "on the left side"
    return "in the middle of the page"


def add_place(line: str, where: str) -> str:
    """'Click PizzaCo Hindi Bot.' + 'in the middle of the page' -> 'Click PizzaCo Hindi Bot, in the middle of the
    page.' Unchanged when the line already says where, or nothing is known."""
    line = (line or "").rstrip()
    if not line or not where or PLACE_WORDS.search(line):
        return line
    end = line[-1] if line[-1] in ".!" else ""
    return f"{line[:-1] if end else line}, {where}{end or '.'}"


def states(sid: str) -> dict:
    """Greyed-out controls and empty required fields on the visible page (for the AI's prompt and the observer)."""
    snap = _snap.get(sid)
    if not snap or not (confirmed(sid) or in_front(sid)):
        return {}
    disabled = sorted({i["text"] for i in snap["items"] if i.get("disabled") and i.get("kind") in
                       ("button", "a", "input", "select", "textarea") and len(i["text"]) <= 40})
    empty = sorted({i.get("field") or i["text"] for i in snap["items"] if i.get("required") and not i.get("has_value")})
    return {"disabled": disabled[:8], "empty_required": empty[:8], "url": snap["url"]}
