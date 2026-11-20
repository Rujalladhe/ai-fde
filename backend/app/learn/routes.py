"""Teach mode (learn-by-watching) and 'what the AI learned' (lessons, customer memory, agent runs)."""
import secrets

from bson import Binary
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from ..agents import learn, llm, reflect
from ..db import get_db
from ..packs import docs
from ..packs.routes import GuideIn, _slug
from ..session import state
from ..ws import fire
from . import curious, recorder

router = APIRouter(tags=["learning"])


class TeachIn(BaseModel):
    pack_id: str
    title: str = ""
    expert_name: str = "Expert"


class MarkIn(BaseModel):
    note: str = ""


class ActionIn(BaseModel):
    kind: str = "click"
    label: str = ""
    value: str = ""
    field: str = ""


class PublishIn(BaseModel):
    guide: GuideIn


class FinishIn(BaseModel):
    skip_questions: bool = False      # write the guide now, without the AI's remaining questions


async def _teach(sid: str) -> dict:
    s = await state.get_session(sid)
    if not s or s.get("kind") != "teach":
        raise HTTPException(404, "teach session not found")
    return s


@router.post("/api/teach")
async def create_teach(body: TeachIn):
    db = get_db()
    pack = await db.packs.find_one({"_id": body.pack_id})
    if not pack:
        raise HTTPException(404, "pack not found")
    # A product the AI knows nothing about yet: first it asks what the product itself is.
    new_product = not (pack.get("context") or "").strip() and not await db.guides.count_documents(
        {"pack_id": body.pack_id, "generated": {"$ne": True}})
    sess = await state.create_session(body.pack_id, body.expert_name or "Expert", None, None, kind="teach",
                                      teach={"title": body.title, "status": "recording", "run_id": None,
                                             "doubts": curious.seed(pack, body.title, new_product)})
    await state.add_event(sess["_id"], "session", f"Teach session: {body.title or 'new guide'}")
    return state.public(sess)


@router.post("/api/teach/{sid}/action")
async def add_action(sid: str, body: ActionIn):
    """Same as the extension's click events (for the page's 'mark step' button and for tests)."""
    await _teach(sid)
    res = await recorder.on_action(sid, body.model_dump())
    if res is None:
        raise HTTPException(409, "not recording, or the action was empty or a duplicate")
    return res


@router.post("/api/teach/{sid}/mark")
async def mark(sid: str, body: MarkIn):
    await _teach(sid)
    res = await recorder.on_action(sid, {"kind": "mark", "label": body.note})
    if res is None:
        raise HTTPException(409, "not recording")
    return res


@router.get("/api/teach/{sid}/actions")
async def actions(sid: str):
    return await recorder.list_actions(sid)


@router.get("/api/teach/actions/{action_id}.jpg")
async def action_jpg(action_id: str):
    img = await recorder.action_image(action_id)
    if not img:
        raise HTTPException(404)
    return Response(img, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.post("/api/teach/{sid}/finish")
async def finish_teach(sid: str, body: FinishIn | None = None):
    """The demo is done. If the AI (in the call) still has questions, it asks them first, one by one, then writes
    (status 'questions'); otherwise the learning team starts now (in the background; progress over the WebSocket)."""
    sess = await _teach(sid)
    if not llm.enabled():
        raise HTTPException(503, "Learning needs Claude: set ANTHROPIC_API_KEY.")
    status = (sess.get("teach") or {}).get("status")
    if status == "drafting":
        return {"status": "drafting"}
    if not await get_db().teach_actions.count_documents({"session_id": sid}):
        raise HTTPException(409, "Nothing recorded yet: click through the task (or press Mark step) first.")
    doubts = (sess.get("teach") or {}).get("doubts") or []
    skip = bool(body and body.skip_questions)
    if not skip and status == "recording" and sess.get("agent_id") and any(curious.pending(d) for d in doubts):
        n = await curious.begin_round(sid)
        return {"status": "questions", "questions": n}
    if status == "questions":
        await curious.skip(sid)
        await curious.wrap_up(sid, curious.SKIP_LINE if skip else None)
    else:
        await curious.write_guide(sid)
    return {"status": "drafting"}


@router.post("/api/teach/{sid}/doubts/{did}/skip")
async def skip_doubt(sid: str, did: str):
    """The expert doesn't want to answer this one (or it doesn't matter)."""
    await _teach(sid)
    await curious.skip(sid, did)
    return {"ok": True}


@router.post("/api/teach/{sid}/resume")
async def resume_recording(sid: str):
    await _teach(sid)
    await state.update(sid, {"teach.status": "recording"})
    return {"status": "recording"}


@router.get("/api/teach/{sid}/draft")
async def draft(sid: str):
    d = await get_db().guide_drafts.find_one({"_id": sid})
    if not d:
        raise HTTPException(404, "no draft yet")
    return d


@router.post("/api/teach/{sid}/publish")
async def publish(sid: str, body: PublishIn):
    """The human approved the draft (maybe after edits): it becomes a live guide."""
    sess = await _teach(sid)
    db = get_db()
    g = body.guide.model_dump()
    g["knowledge"] = [k for k in g.get("knowledge") or [] if (k.get("topic") or "").strip() and (k.get("text") or "").strip()]
    d = await db.guide_drafts.find_one({"_id": sid}) or {}
    drafted = (d.get("guide") or {}).get("steps", [])
    for i, st in enumerate(g["steps"]):       # attach the expert's screenshot to each step
        aid = drafted[i].get("action_id") if i < len(drafted) else None
        img = await recorder.action_image(aid) if aid else None
        if img and not st.get("screenshot_id"):
            shot = secrets.token_hex(6)
            await db.screenshots.insert_one({"_id": shot, "pack_id": sess["pack_id"], "data": Binary(img), "type": "image/jpeg"})
            st["screenshot_id"] = shot
    gid = f"{sess['pack_id']}-{_slug(g['title'])}"
    doc = {"_id": gid, "pack_id": sess["pack_id"], **g, "learned_from": sid}
    await db.guides.replace_one({"_id": gid}, doc, upsert=True)
    await db.guide_drafts.update_one({"_id": sid}, {"$set": {"status": "published", "guide_id": gid}})
    await _publish_knowledge(sess, g)
    await state.update(sid, {"teach.status": "published", "teach.guide_id": gid})
    await state.add_event(sid, "guide", f"Published guide: {g['title']}")
    return {"guide_id": gid}


async def _publish_knowledge(sess: dict, g: dict) -> None:
    """What the expert explained (Q&A: what things are, what they're for) becomes a help document of the pack, so any
    customer call finds it ("what is Compact?") through the same doc search as the uploaded docs. Re-publishing
    replaces it."""
    db = get_db()
    doc_id = f"teach-{sess['_id']}"
    await db.doc_chunks.delete_many({"doc_id": doc_id})
    docs.forget(sess["pack_id"])
    await db.packs.update_one({"_id": sess["pack_id"]}, {"$pull": {"docs": {"id": doc_id}}})
    facts = g.get("knowledge") or []
    if not facts:
        return
    text = "\n\n".join(f"{k['topic'].strip()}: {k['text'].strip()}" for k in facts)
    n = await docs.add_document(sess["pack_id"], f"Learned from {sess['customer_name']}: {g['title']}", text,
                                doc_id=doc_id)
    await state.add_event(sess["_id"], "guide", f"{len(facts)} thing(s) the expert explained are now in the help docs "
                                               f"({n} part(s))")


# ---------------- what the AI learned ----------------

@router.get("/api/learning/lessons")
async def lessons(pack_id: str | None = None, status: str | None = None):
    q = {k: v for k, v in {"pack_id": pack_id, "status": status}.items() if v}
    return await get_db().lessons.find(q).sort("created_at", -1).to_list(200)


@router.post("/api/learning/lessons/{lid}/apply")
async def apply(lid: str):
    res = await reflect.apply_lesson(lid)
    if res.get("error"):
        raise HTTPException(409, res["error"])
    return res


@router.post("/api/learning/lessons/{lid}/dismiss")
async def dismiss(lid: str):
    await get_db().lessons.update_one({"_id": lid, "status": "pending"}, {"$set": {"status": "dismissed"}})
    return {"ok": True}


@router.get("/api/learning/customers")
async def customers():
    return await get_db().customers.find().sort("last_seen", -1).to_list(100)


@router.get("/api/learning/runs")
async def runs(session_id: str | None = None, graph: str | None = None):
    q = {k: v for k, v in {"session_id": session_id, "graph": graph}.items() if v}
    return await get_db().agent_runs.find(q).sort("started_at", -1).to_list(30)


@router.post("/api/learning/reflect/{sid}")
async def reflect_now(sid: str):
    """Re-run the reflection on a finished call (normally automatic)."""
    await get_db().agent_runs.delete_many({"graph": "reflect", "session_id": sid})
    fire(reflect.run_reflection(sid))
    return {"started": True}


@router.get("/api/learning/stats")
async def stats():
    db = get_db()
    return {
        "calls_reviewed": await db.agent_runs.count_documents({"graph": "reflect", "status": "done"}),
        "lessons_applied": await db.lessons.count_documents({"status": "applied"}),
        "lessons_pending": await db.lessons.count_documents({"status": "pending"}),
        "customers_remembered": await db.customers.count_documents({}),
        "guides_learned": await db.guides.count_documents({"learned_from": {"$exists": True}}),
    }


@router.get("/api/learning/graphs")
async def graphs():
    """Both agent teams as LangGraph draws them (Mermaid)."""
    return {"learn": {"nodes": learn.NODES, "mermaid": learn.mermaid()},
            "reflect": {"nodes": reflect.NODES, "mermaid": reflect.build({"_id": "preview"}).get_graph().draw_mermaid()}}
