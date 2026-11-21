"""Local OCR (RapidOCR, offline) + frame store + circle-on-screenshot."""
import asyncio
import difflib
import io
import re
import time
from functools import lru_cache

from bson import Binary
from PIL import Image, ImageDraw

from ..db import get_db

MAX_W = 1600


@lru_cache
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def _normalize(jpeg: bytes) -> tuple[bytes, int, int]:
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    if img.width > MAX_W:
        img = img.resize((MAX_W, int(img.height * MAX_W / img.width)))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue(), img.width, img.height


def ocr_sync(jpeg: bytes) -> list[dict]:
    result, _ = _engine()(jpeg)
    items = []
    for box, text, score in result or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({
            "text": text,
            "score": round(float(score), 3),
            "box": [int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys))],
        })
    # reading order: top to bottom, then left to right
    items.sort(key=lambda i: (i["box"][1] // 12, i["box"][0]))
    return items


async def recognize(jpeg: bytes) -> tuple[list[dict], str]:
    """Read the text on a screen image: Apple Vision when available (≈140 ms, exact), else RapidOCR (≈400 ms)."""
    from .macocr import helper  # local import: keeps this module importable anywhere
    items = await helper.recognize(jpeg)
    if items is not None:
        items.sort(key=lambda i: (i["box"][1] // 12, i["box"][0]))
        return items, "apple"
    return await asyncio.to_thread(ocr_sync, jpeg), "rapid"


def ocr_text(items: list[dict]) -> str:
    lines, last_y, cur = [], None, []
    for it in items:
        y = it["box"][1] // 12
        if last_y is not None and y != last_y:
            lines.append("  ".join(cur))
            cur = []
        cur.append(it["text"])
        last_y = y
    if cur:
        lines.append("  ".join(cur))
    return "\n".join(lines)


# In-memory cache of the latest frame per session (fast path for the LLM).
_latest: dict[str, dict] = {}


def _tab_url(sid: str) -> str:
    """The address of the tab in front of them. The extension reports it as soon as they switch or click, so it is
    known before the first frame of a new page arrives."""
    try:
        from ..session import actions  # local import: avoid cycle
        return (actions.active_tab(sid) or {}).get("url") or ""
    except Exception:
        return ""


async def store_frame(sid: str, jpeg: bytes) -> dict:
    """OCR + privacy masking. Everything downstream (Claude, reports, tickets, teach screenshots) sees only this.
    On a keys page (redact.keys_page) every key-looking value is hidden, also a key the OCR read in pieces."""
    from . import redact  # local import: keeps OCR importable on its own
    jpeg, w, h = await asyncio.to_thread(_normalize, jpeg)
    items, engine = await recognize(jpeg)
    page = redact.keys_page(_tab_url(sid), ocr_text(items))
    items, boxes = redact.redact(items, strict=bool(page))
    if boxes:
        jpeg = await asyncio.to_thread(redact.blur, jpeg, boxes)
    text = ocr_text(items)
    prev = _latest.get(sid)
    changed = prev is None or prev["text"] != text
    frame = {"jpeg": jpeg, "items": items, "text": text, "w": w, "h": h, "ts": time.time(), "changed": changed,
             "hidden": len(boxes), "keys_page": page, "engine": engine, "source": "screen"}
    _latest[sid] = frame
    await get_db().frames.update_one(
        {"_id": sid},
        {"$set": {"jpeg": Binary(jpeg), "items": items, "text": text, "w": w, "h": h, "ts": frame["ts"]}},
        upsert=True,
    )
    return frame


def put_latest(sid: str, frame: dict) -> None:
    """Replace what the AI currently 'sees' (used when the page's exact text replaces OCR)."""
    _latest[sid] = frame


async def blur_more(sid: str, frame: dict) -> dict:
    """Blur what the page's own text found secret but the OCR didn't (frame["blur"]: screen-image boxes, from
    dom.merge), before the frame is used. Saved too, so frame.jpg never shows it."""
    from . import redact
    boxes = frame.pop("blur", None)
    if boxes:
        frame["jpeg"] = await asyncio.to_thread(redact.blur, frame["jpeg"], boxes)
        await get_db().frames.update_one({"_id": sid}, {"$set": {"jpeg": Binary(frame["jpeg"])}})
    return frame


# The latest frame that had something hidden: the meeting page shows it small, "what the AI sees" (masked.jpg).
_masked: dict[str, dict] = {}


def keep_masked(sid: str, frame: dict) -> None:
    if frame.get("hidden"):
        _masked[sid] = {"jpeg": frame["jpeg"], "ts": frame["ts"], "hidden": frame["hidden"],
                        "page": frame.get("keys_page") or ""}


def masked_frame(sid: str) -> dict | None:
    return _masked.get(sid)


async def latest_frame(sid: str) -> dict | None:
    if sid in _latest:
        return _latest[sid]
    doc = await get_db().frames.find_one({"_id": sid})
    if not doc:
        return None
    frame = {"jpeg": bytes(doc["jpeg"]), "items": doc["items"], "text": doc["text"], "w": doc["w"],
             "h": doc["h"], "ts": doc["ts"], "changed": False}
    _latest[sid] = frame
    return frame


def _compact(s: str) -> str:
    # OCR often drops spaces ("Savechanges"), so compare without them.
    return re.sub(r"[^a-z0-9@.]", "", s.lower())


def find_text(items: list[dict], target: str, strict: bool = False) -> dict | None:
    """Best OCR item for target text. strict=True (used for 'is this step done?') allows no fuzzy guessing."""
    t = _compact(target)
    if not t:
        return None
    exact = [it for it in items if _compact(it["text"]) == t]
    if exact:
        return exact[0]
    contains = [it for it in items if t in _compact(it["text"])]
    if contains:
        return min(contains, key=lambda it: len(it["text"]))
    if strict:
        return None
    best, best_score = None, 0.0
    for it in items:
        c = _compact(it["text"])
        if c:
            score = difflib.SequenceMatcher(None, t, c).ratio()
            if score > best_score:
                best, best_score = it, score
    return best if best_score >= 0.8 else None


def find_any(items: list[dict], targets: str, strict: bool = False) -> dict | None:
    """find_text for "a|b|c": the first alternative that is on screen (a step's proof can look different)."""
    for alt in (targets or "").split("|"):
        alt = alt.strip()
        hit = find_text(items, alt, strict=strict) if alt else None
        if hit:
            return hit
    return None


def draw_circle(jpeg: bytes, box: list[int]) -> bytes:
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    x, y, w, h = box
    pad = max(12, int(max(w, h) * 0.25))
    d = ImageDraw.Draw(img)
    for i in range(5):
        d.ellipse([x - pad - i, y - pad - i, x + w + pad + i, y + h + pad + i], outline=(255, 40, 40))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


def page_title(items: list[dict]) -> str:
    """The page's heading: the tallest text in the top 45% of the screen (ignores tiny menu items)."""
    if not items:
        return ""
    bottom = max(it["box"][1] + it["box"][3] for it in items) or 1
    cands = [it for it in items if it["box"][1] < bottom * 0.45 and 3 <= len(it["text"].strip()) <= 60
             and not it["text"].strip().isdigit()]
    if not cands:
        return ""
    best = max(cands, key=lambda it: (it["box"][3], -it["box"][1]))
    others = sorted(it["box"][3] for it in items if it is not best)
    if not others:
        return best["text"].strip()
    median_h = others[len(others) // 2]
    return best["text"].strip() if best["box"][3] >= median_h * 1.25 else ""
