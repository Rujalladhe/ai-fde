"""Learn-by-watching, part 1: record what the expert does.

Every click or typed field (from the browser extension) or a manual "mark step" becomes an action, stored with
the screen just before it and the screen a moment after it (from the shared-screen frames + OCR).
The expert's narration comes from the call transcript (Agora speech recognition), with timestamps.
"""
import asyncio
import logging
import time

from bson import Binary

from ..db import get_db
from ..session import state
from ..vision import ocr
from ..ws import fire, hub

log = logging.getLogger("learn.recorder")
AFTER_DELAY_S = 2.5          # wait for the page to react before taking the "after" screen
_last: dict[str, tuple[str, float]] = {}   # sid -> (label, ts): drop double events (pointerdown + change)


def _frame_doc(frame: dict | None) -> dict | None:
    if not frame:
        return None
    return {"jpeg": Binary(frame["jpeg"]), "items": frame["items"], "text": frame["text"],
            "w": frame["w"], "h": frame["h"], "ts": frame["ts"]}


async def is_recording(sid: str) -> bool:
    sess = await state.get_session(sid)
    return bool(sess and sess.get("kind") == "teach" and (sess.get("teach") or {}).get("status") == "recording")


async def on_action(sid: str, action: dict) -> dict | None:
    """action: {kind: click|input|mark, label, value?, field?, url?}"""
    if not await is_recording(sid):
        return None
    label = (action.get("label") or "").strip()[:160]
    kind = action.get("kind") if action.get("kind") in ("click", "input", "mark") else "click"
    if kind != "mark" and not label:
        return None
    key = f"{kind}:{label}:{action.get('value', '')}"
    prev = _last.get(sid)
    if prev and prev[0] == key and time.time() - prev[1] < 1.5:
        return None
    _last[sid] = (key, time.time())

    db = get_db()
    n = await db.teach_actions.count_documents({"session_id": sid})
    frame = await ocr.latest_frame(sid)
    doc = {
        "_id": f"{sid}-{n + 1}", "session_id": sid, "n": n + 1, "ts": time.time(), "kind": kind, "label": label,
        "value": (action.get("value") or "")[:200], "field": (action.get("field") or "")[:120],
        "url": (action.get("url") or "")[:300], "before": _frame_doc(frame), "after": None, "circled": None,
    }
    if frame and label:
        item = ocr.find_text(frame["items"], label)
        if item:
            doc["circled"] = Binary(await asyncio.to_thread(ocr.draw_circle, frame["jpeg"], item["box"]))
            doc["box"] = item["box"]
    await db.teach_actions.insert_one(doc)
    what = {"click": f"Clicked “{label}”", "input": f"Typed “{doc['value']}” in “{doc['field'] or label}”",
            "mark": "Marked a step"}[kind]
    await state.add_event(sid, "recorded", what, {"n": doc["n"]})
    await hub.publish(sid, "teach_action", public_action(doc))
    fire(_capture_after(sid, doc["_id"]))
    return public_action(doc)


async def _capture_after(sid: str, action_id: str) -> None:
    await asyncio.sleep(AFTER_DELAY_S)
    frame = await ocr.latest_frame(sid)
    if frame:
        await get_db().teach_actions.update_one({"_id": action_id}, {"$set": {"after": _frame_doc(frame)}})


def public_action(doc: dict) -> dict:
    return {"id": doc["_id"], "n": doc["n"], "ts": doc["ts"], "kind": doc["kind"], "label": doc["label"],
            "value": doc.get("value", ""), "field": doc.get("field", ""),
            "has_screen": bool(doc.get("before")),
            "image": f"/api/teach/actions/{doc['_id']}.jpg" if doc.get("before") else None}


async def list_actions(sid: str) -> list[dict]:
    rows = await get_db().teach_actions.find({"session_id": sid}, {"before.jpeg": 0, "after.jpeg": 0, "circled": 0}) \
        .sort("n", 1).to_list(500)
    for r in rows:
        r["before"] = bool(r.get("before"))
    return [public_action(r) for r in rows]


async def action_image(action_id: str) -> bytes | None:
    doc = await get_db().teach_actions.find_one({"_id": action_id})
    if not doc:
        return None
    if doc.get("circled"):
        return bytes(doc["circled"])
    if doc.get("before"):
        return bytes(doc["before"]["jpeg"])
    return None
