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


def _items(snap: dict) -> tuple[list[dict], list[dict], str]:
    """(visible items, off-screen items, keys page name or ''), redacted, in page CSS pixels, with their states.
    Items whose text was hidden are marked "secret": their spot is blurred on the screen image too (see merge)."""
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
    page = redact.keys_page(str(snap.get("url", "")), "\n".join(i["text"] for i in raw))
    red, _ = redact.redact(raw, strict=bool(page))
    for a, b in zip(raw, red):           # redact() copies items; keep the states
        b.update({k: v for k, v in a.items() if k not in ("text", "box")})
        if b["text"] != a["text"]:
            b["secret"] = True
    return [i for i in red if not i.get("offscreen")], [i for i in red if i.get("offscreen")], page


async def on_snapshot(sid: str, snap: dict) -> None:
    """A page snapshot arrived from the extension."""
    try:
        visible, off, page = _items(snap)
    except Exception:
        log.exception("bad snapshot")
        return
    _snap[sid] = {"ts": time.time(), "url": str(snap.get("url", ""))[:300], "title": str(snap.get("title", ""))[:200],
                  "items": visible, "offscreen": off, "vw": _num(snap.get("vw")), "vh": _num(snap.get("vh")),
                  "keys_page": page}
    if not confirmed(sid) and not in_front(sid):
        return
    prev = await ocr.latest_frame(sid)
    if not prev:
        return                                          # (nothing shared yet: never guide blind)
    frame = await ocr.blur_more(sid, _as_frame(sid, prev, []))
    frame["changed"] = frame["text"] != prev.get("text")
    ocr.put_latest(sid, frame)
    ocr.keep_masked(sid, frame)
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


def _pairs(page_items: list[dict], screen_items: list[dict]) -> list[tuple[list, list]]:
    """(screen box, page box) of the words both have (4+ letters, the first time the page has them)."""
    dom = {}
    for it in page_items:
        k = _key(it["text"])
        if len(k) >= 4:
            dom.setdefault(k, it)
    pairs = []
    for it in screen_items:
        k = _key(it["text"])
        if len(k) >= 4 and k in dom:
            pairs.append((it["box"], dom[k]["box"]))
    return pairs


def _fit(pairs: list[tuple[list, list]]) -> dict:
    """Page CSS px -> screen pixels: screen = o + s * page (the medians shrug off a few wrong pairs)."""
    sx = statistics.median(o[2] / d[2] for o, d in pairs if d[2] > 0)
    sy = statistics.median(o[3] / d[3] for o, d in pairs if d[3] > 0)
    ox = statistics.median(o[0] - sx * d[0] for o, d in pairs)
    oy = statistics.median(o[1] - sy * d[1] for o, d in pairs)
    return {"sx": sx, "sy": sy, "ox": ox, "oy": oy}


def check_match(sid: str, frame: dict) -> bool:
    """Does the shared screen show the page we have a snapshot of? Also learns the page->screen mapping."""
    snap = _snap.get(sid)
    if not snap or time.time() - snap["ts"] > SNAP_MAX_AGE_S:
        return False
    pairs = _pairs(snap["items"], frame["items"])
    screen_words = {_key(i["text"]) for i in frame["items"] if len(_key(i["text"])) >= 4}
    if len(pairs) < 3 or len(pairs) < 0.35 * max(1, len(screen_words)):
        _link.pop(sid, None)                 # the shared screen is something else (another tab or app)
        return False
    _link[sid] = {"until": time.time() + MATCH_TTL_S, **_fit(pairs)}
    return True


def _unique_pairs(page_items: list[dict], screen_items: list[dict]) -> list[tuple[list, list]]:
    """(screen box, page box) of the words that both have exactly once ('Published' on two rows can't place anything)."""
    def once(items):
        seen: dict[str, list] = {}
        for it in items:
            k = _key(it["text"])
            if len(k) >= 4:
                seen.setdefault(k, []).append(it["box"])
        return {k: v[0] for k, v in seen.items() if len(v) == 1}
    page, screen = once(page_items), once(screen_items)
    return [(screen[k], page[k]) for k in screen if k in page][:60]


def _fit_uniform(pairs: list[tuple[list, list]]) -> dict | None:
    """screen = o + s * page, from the words' centres, with ONE scale for both directions (a picture of a screen is
    never stretched). The scale is the median of the slopes between every two words (Theil-Sen), so a few misread
    words don't move it. _fit's width and height ratios are too rough for pointing: OCR boxes hug the letters while
    the page's text boxes are whole lines (20-40 % taller), which puts a tap far down a long page off by a button or
    more. Only when most words agree (3+ within 14 px)."""
    pts = [((o[0] + o[2] / 2, o[1] + o[3] / 2), (d[0] + d[2] / 2, d[1] + d[3] / 2)) for o, d in pairs]
    slopes = []
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            (a, p), (b, q) = pts[i], pts[j]
            for k in (0, 1):
                if abs(q[k] - p[k]) >= 24:
                    slopes.append((b[k] - a[k]) / (q[k] - p[k]))
    if len(pts) < 3 or len(slopes) < 2:
        return None
    s = statistics.median(slopes)
    if not 0.2 < s < 5:
        return None
    ox = statistics.median(a[0] - s * p[0] for a, p in pts)
    oy = statistics.median(a[1] - s * p[1] for a, p in pts)
    good = sum(1 for a, p in pts if abs(ox + s * p[0] - a[0]) <= 14 and abs(oy + s * p[1] - a[1]) <= 14)
    return {"sx": s, "sy": s, "ox": ox, "oy": oy} if good >= 3 and good >= 0.5 * len(pts) else None


def page_point(sid: str, u: float, v: float, w: int, h: int, screen_items: list[dict]) -> dict | None:
    """Where a spot of the shared screen is on their page. u, v: 0..1 across and down the screen image (w x h pixels,
    whose OCR words are screen_items). {"x", "y"} in page CSS px (+ the page's size and address, and the mapping used);
    {"outside": True} when the spot is off the page (the browser's own bars, another window, the desktop); None when
    the page isn't known, isn't what they're looking at, or can't be placed on the picture surely enough (then the
    words under the finger are pointed at instead: better no circle than one on the wrong button)."""
    snap = _snap.get(sid)
    if not snap or time.time() - snap["ts"] > SNAP_MAX_AGE_S or not snap.get("vw") or not snap.get("vh") or not w or not h:
        return None
    if not (confirmed(sid) or in_front(sid)):
        return None
    m = _fit_uniform(_unique_pairs(snap["items"], screen_items))
    if not m and abs(w / h - snap["vw"] / snap["vh"]) < 0.02:
        m = {"sx": w / snap["vw"], "sy": h / snap["vh"], "ox": 0.0, "oy": 0.0}   # a shared tab: the image IS the page
    if not m:
        return None
    x, y = (u * w - m["ox"]) / m["sx"], (v * h - m["oy"]) / m["sy"]
    if not (0 <= x < snap["vw"] and 0 <= y < snap["vh"]):
        return {"outside": True}
    return {"x": x, "y": y, "vw": snap["vw"], "vh": snap["vh"], "url": snap["url"], "map": m}


_CLICKABLE = ("button", "a", "input", "select", "textarea", "tab", "menuitem", "link", "option", "switch", "checkbox",
              "label")


def nearest(items: list[dict], x: float, y: float, slop: float = 16) -> dict | None:
    """The words at (x, y), or the nearest within `slop` px (a tap on a button's padding). Clickable things win a
    tie; then the smallest."""
    best = None
    for it in items:
        bx, by, bw, bh = it["box"]
        d = ((max(bx - x, 0, x - (bx + bw))) ** 2 + (max(by - y, 0, y - (by + bh))) ** 2) ** 0.5
        if d > slop:
            continue
        rank = (round(d / 4), 0 if it.get("kind") in _CLICKABLE else 1, bw * bh)
        if best is None or rank < best[0]:
            best = (rank, it)
    return best[1] if best else None


def item_at(sid: str, x: float, y: float, slop: float = 16) -> dict | None:
    """The words on their page at (x, y) page px (see nearest)."""
    snap = _snap.get(sid)
    return nearest(snap["items"], x, y, slop) if snap else None


def to_screen(m: dict, box: list[float], w: int, h: int) -> list[float]:
    """A page box (CSS px) -> 0..1 of the screen image, with page_point's mapping."""
    x, y, bw, bh = box
    return [round((m["ox"] + m["sx"] * x) / w, 4), round((m["oy"] + m["sy"] * y) / h, 4),
            round(m["sx"] * bw / w, 4), round(m["sy"] * bh / h, 4)]


def _map(sid: str, box: list[int]) -> list[int]:
    l = _link.get(sid)
    if not l:
        return list(box)                                # not matched to the screen image yet: page pixels
    x, y, w, h = box
    return [int(l["ox"] + l["sx"] * x), int(l["oy"] + l["sy"] * y), max(1, int(l["sx"] * w)), max(1, int(l["sy"] * h))]


def _as_frame(sid: str, screen: dict, ocr_items: list[dict]) -> dict:
    """The screen image with the page's exact text and states (plus any OCR text the page doesn't have, e.g. images)."""
    items = [{**i, "box": _map(sid, i["box"])} for i in _snap[sid]["items"]]
    # The page's secrets, blurred on the image too (ocr.blur_more): only where the page is placed on the image surely.
    blur = [i["box"] for i in items if i.get("secret")] if _link.get(sid) else []
    known = {_key(i["text"]) for i in items}
    items += [i for i in ocr_items if _key(i["text"]) not in known]
    items.sort(key=lambda i: (i["box"][1] // 12, i["box"][0]))
    frame = {"jpeg": screen["jpeg"], "items": items, "text": ocr.ocr_text(items), "w": screen["w"], "h": screen["h"],
             "ts": time.time(), "changed": True, "hidden": max(screen.get("hidden", 0), len(blur)), "engine": "page",
             "source": "page", "url": _snap[sid]["url"],
             "keys_page": screen.get("keys_page") or _snap[sid].get("keys_page") or ""}
    if blur:
        frame["blur"] = blur
    return frame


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
