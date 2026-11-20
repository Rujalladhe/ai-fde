"""Session state: which step we're on, how many tries, the mode. Lives in MongoDB, not the model's memory."""
import secrets
import time
from typing import Any

from ..db import get_db
from ..ws import hub

MAX_TRIES = 3          # per step: normal -> simpler + location -> circled screenshot -> offer human
MAX_SHARE_ASKS = 3     # asks to share the screen before escalating
MAX_UNCLEAR = 2        # "can't understand / can't find answer" twice in a row -> human

MODES = ("guiding", "investigating", "waiting_expert", "handoff", "done")

PUBLIC_FIELDS = (
    "_id", "pack_id", "guide_id", "guide_type", "customer_name", "account_id", "channel", "agent_id",
    "step_index", "tries", "mode", "screen_shared", "share_asks", "unclear_count", "test_results",
    "events", "transcript", "highlight", "ticket", "report", "human_joined", "created_at", "expert", "usage",
    "focus_target", "kind", "language", "teach", "returning", "investigation", "page_title", "screen_error",
    "offered_tour", "lang_offer", "listening", "ticket_summary", "phase",
)


def now() -> float:
    return time.time()


async def create_session(pack_id: str, customer_name: str, guide_id: str | None, account_id: str | None,
                         kind: str = "help", language: str | None = None, teach: dict | None = None) -> dict:
    """kind: 'help' (AI guides a customer) or 'teach' (an expert shows the AI a task once, the AI learns it)."""
    db = get_db()
    guide = await db.guides.find_one({"_id": guide_id}) if guide_id else None
    sid = secrets.token_hex(4)
    doc = {
        "_id": sid,
        "pack_id": pack_id,
        "guide_id": guide["_id"] if guide else None,
        "guide_type": guide["type"] if guide else None,
        "customer_name": customer_name or "Customer",
        "account_id": account_id,
        "channel": f"room-{sid}",
        "agent_id": None,
        "llm_secret": secrets.token_urlsafe(24),
        "step_index": 0,
        "tries": {},
        "mode": "guiding",
        "screen_shared": False,
        "share_asks": 0,
        "unclear_count": 0,
        "test_results": [],
        "events": [],
        "transcript": [],
        "highlight": None,
        "ticket": None,
        "report": None,
        "expert": None,
        "human_joined": False,
        "created_at": now(),
        "kind": kind,
        "language": language,
        "teach": teach,
        "returning": None,
    }
    if kind == "help":
        # Learning from past calls: a returning customer gets their language back and the AI knows their history.
        from ..agents.reflect import remembered  # local import: avoid cycle
        mem = await remembered(doc)
        if mem:
            last = (mem.get("history") or [{}])[-1]
            doc["returning"] = {"calls": len(mem.get("history", [])), "last_topic": last.get("topic"),
                                "last_outcome": last.get("outcome"), "note": last.get("note", ""),
                                "language": mem.get("language")}
            doc["language"] = doc["language"] or mem.get("language")
        # A new call starts from what THIS call's screen shows. Seen live (b1ec54af): the product connector still
        # remembered an earlier call's screen ("voice is Hindi", "published"), so the guide skipped two steps and said
        # "It works!" while their screen said "Unpublished changes".
        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(pack_id)
        if conn is not None and hasattr(conn, "new_call") and account_id:
            conn.new_call(account_id)
    doc["language"] = doc["language"] or "en"
    await db.sessions.insert_one(doc)
    return doc


async def get_session(sid: str) -> dict | None:
    return await get_db().sessions.find_one({"_id": sid})


def listening(sess: dict | None) -> dict | None:
    """Someone else's voice is playing in the call (the customer's own bot, or a voice sample): our AI stays quiet.
    Returns that state, or None. Expires on its own, so a crash can never leave the AI mute."""
    ls = (sess or {}).get("listening") or {}
    return ls if ls.get("active") and ls.get("until", 0) > time.time() else None


def public(sess: dict) -> dict:
    return {k: sess.get(k) for k in PUBLIC_FIELDS}


async def update(sid: str, fields: dict[str, Any], publish: bool = True) -> dict:
    db = get_db()
    await db.sessions.update_one({"_id": sid}, {"$set": fields})
    sess = await get_session(sid)
    if publish:
        await hub.publish(sid, "state", public(sess))
    return sess


async def add_event(sid: str, kind: str, text: str, data: dict | None = None) -> None:
    ev = {"ts": now(), "kind": kind, "text": text, "data": data or {}}
    await get_db().sessions.update_one({"_id": sid}, {"$push": {"events": ev}})
    await hub.publish(sid, "event", ev)


async def add_transcript(sid: str, role: str, text: str) -> None:
    if not text or not text.strip():
        return
    line = {"ts": now(), "role": role, "text": text.strip()}
    if role in ("customer", "expert"):
        from . import talk  # local import: avoid cycle
        talk.heard(sid)
    await get_db().sessions.update_one({"_id": sid}, {"$push": {"transcript": line}})
    await hub.publish(sid, "transcript", line)


async def get_guide(sess: dict) -> dict | None:
    if not sess.get("guide_id"):
        return None
    return await get_db().guides.find_one({"_id": sess["guide_id"]})


def current_step(sess: dict, guide: dict | None) -> dict | None:
    if not guide:
        return None
    steps = guide.get("steps", [])
    i = sess.get("step_index", 0)
    return steps[i] if 0 <= i < len(steps) else None


def tries_for(sess: dict, idx: int | None = None) -> int:
    idx = sess.get("step_index", 0) if idx is None else idx
    return int(sess.get("tries", {}).get(str(idx), 0))


async def select_guide(sid: str, guide_id: str) -> dict:
    guide = await get_db().guides.find_one({"_id": guide_id})
    if not guide:
        raise ValueError(f"unknown guide {guide_id}")
    await add_event(sid, "guide", f"Guide selected: {guide['title']}")
    sess = await update(sid, {"guide_id": guide_id, "guide_type": guide["type"], "step_index": 0, "tries": {}})
    await point_at_step(sid)
    return sess


async def bump_try(sid: str) -> int:
    sess = await get_session(sid)
    idx = str(sess.get("step_index", 0))
    n = tries_for(sess) + 1
    await update(sid, {f"tries.{idx}": n})
    return n


async def advance(sid: str) -> dict:
    sess = await get_session(sid)
    guide = await get_guide(sess)
    step = current_step(sess, guide)
    if step:
        await add_event(sid, "step_done", f"Step {sess['step_index'] + 1} done: {step['title']}")
    return await update(sid, {"step_index": sess.get("step_index", 0) + 1, "highlight": None, "unclear_count": 0})


async def advance_if(sid: str, idx: int) -> bool:
    """Advance only if we're still on step idx (guards the watcher and the LLM racing)."""
    sess = await get_session(sid)
    guide = await get_guide(sess)
    res = await get_db().sessions.update_one(
        {"_id": sid, "step_index": idx}, {"$set": {"step_index": idx + 1, "highlight": None, "unclear_count": 0}})
    if res.modified_count != 1:
        return False
    step = current_step({"step_index": idx}, guide)
    if step:
        await add_event(sid, "step_done", f"Step {idx + 1} done: {step['title']}")
    await hub.publish(sid, "state", public(await get_session(sid)))
    await point_at_step(sid)
    return True


async def add_usage(sid: str, usage) -> None:
    """Count Claude tokens per session so the spend is visible."""
    inc = {
        "usage.calls": 1,
        "usage.input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "usage.output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "usage.cache_read_tokens": int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        "usage.cache_write_tokens": int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
    }
    await get_db().sessions.update_one({"_id": sid}, {"$inc": inc})


async def point(sid: str, target_text: str, box: list[float] | None = None, why: str = "step",
                extra: dict | None = None) -> None:
    """Tell the extension to draw the pointer at a UI element (arrow, red circle, label). No model call: free."""
    if not target_text and not box:
        return
    await hub.publish(sid, "point", {"target": target_text, "box": box, "why": why, "ts": now(), **(extra or {})})


async def point_at_step(sid: str) -> None:
    """New step: remember its button as the focus ('where is it?'), wait for it to be done (session/expect.py) and
    draw it on the customer's real page (arrow, red circle, "Step 2 of 6"). With POINTER_ALWAYS=false only the side
    panel's screenshot is circled, and the border appears only when the customer asks (the old behaviour)."""
    sess = await get_session(sid)
    step = current_step(sess, await get_guide(sess))
    if step and step.get("target_text"):
        await get_db().sessions.update_one({"_id": sid}, {"$set": {"focus_target": step["target_text"]}})
    from ..config import get_settings
    from . import expect  # local import: avoid cycle
    await expect.for_step(sid)
    if step and step.get("target_text") and not get_settings().pointer_always:
        from ..llm.tools import point_at_core  # local import: avoid cycle
        await point_at_core(sid, step["target_text"], why="step", live=False)



