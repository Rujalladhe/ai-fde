import re
import secrets

from bson import Binary
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..db import get_db
from . import docs

router = APIRouter(prefix="/api/packs", tags=["packs"])


class Expert(BaseModel):
    topic: str
    name: str
    channel: str = "slack"   # slack | gmail | teams
    handle: str = ""         # slack user id or email


class Human(BaseModel):
    name: str = ""
    email: str = ""
    slack_id: str = ""
    phone: str = ""          # E.164, e.g. +919812345678: the AI rings this number when it escalates


class PackIn(BaseModel):
    name: str
    description: str = ""
    logo_url: str = ""
    product_url: str = ""
    screen_only: bool = True
    experts: list[Expert] = Field(default_factory=list)
    human: Human = Field(default_factory=Human)
    jira_assignee_email: str = ""
    github_repo: str = ""


class Step(BaseModel):
    title: str
    instruction: str
    simpler_hint: str = ""
    where: str = ""
    target_text: str = ""
    success_text: str = ""
    screenshot_id: str = ""
    test_id: str = ""
    mistakes: list[dict] = Field(default_factory=list)
    page_text: str = ""      # the page this step happens on (wrong-page and scroll hints, tours follow the screen)
    why: str = ""            # why it matters (the AI explains it with the step)


class Fact(BaseModel):
    topic: str           # e.g. "Compact layout"
    text: str            # what it is, what it's for, when a customer uses it (from the expert's answers)


class GuideIn(BaseModel):
    type: str = "fix"   # setup | fix | tour | demo (a product demo: seed/content.py DEMO_OUTBOUND)
    title: str
    keywords: str = ""
    steps: list[Step]
    done_message: str = ""
    account_id: str | None = None
    knowledge: list[Fact] = Field(default_factory=list)   # teach mode: what the expert explained


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or secrets.token_hex(3)


@router.get("")
async def list_packs():
    db = get_db()
    packs = await db.packs.find().to_list(100)
    for p in packs:
        # (+ step titles and length: the home page's Product demo card lists what a demo covers)
        p["guides"] = await db.guides.find({"pack_id": p["_id"], "generated": {"$ne": True}},
                                           {"title": 1, "type": 1, "minutes": 1, "steps.title": 1}).to_list(100)
    return packs


@router.get("/{pack_id}")
async def get_pack(pack_id: str):
    db = get_db()
    p = await db.packs.find_one({"_id": pack_id})
    if not p:
        raise HTTPException(404, "pack not found")
    p["guides"] = await db.guides.find({"pack_id": pack_id, "generated": {"$ne": True}}).to_list(100)
    return p


@router.post("")
async def create_pack(body: PackIn):
    db = get_db()
    pid = _slug(body.name)
    if await db.packs.find_one({"_id": pid}):
        pid = f"{pid}-{secrets.token_hex(2)}"
    doc = {"_id": pid, **body.model_dump(), "tests": [], "docs": []}
    await db.packs.insert_one(doc)
    return doc


@router.put("/{pack_id}")
async def update_pack(pack_id: str, body: PackIn):
    await get_db().packs.update_one({"_id": pack_id}, {"$set": body.model_dump()})
    return await get_pack(pack_id)


@router.post("/{pack_id}/docs")
async def upload_doc(pack_id: str, file: UploadFile = File(...), title: str = Form("")):
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    try:
        text = docs.extract_text(file.filename or "doc.txt", data)
    except Exception as e:
        raise HTTPException(400, f"could not read file: {e}")
    n = await docs.add_document(pack_id, title or file.filename or "Document", text)
    return {"chunks": n}


@router.get("/{pack_id}/search")
async def search_docs(pack_id: str, q: str):
    return await docs.search(pack_id, q)


@router.post("/{pack_id}/guides")
async def create_guide(pack_id: str, body: GuideIn):
    gid = f"{pack_id}-{_slug(body.title)}"
    doc = {"_id": gid, "pack_id": pack_id, **body.model_dump()}
    await get_db().guides.replace_one({"_id": gid}, doc, upsert=True)
    return doc


@router.delete("/{pack_id}/guides/{guide_id}")
async def delete_guide(pack_id: str, guide_id: str):
    await get_db().guides.delete_one({"_id": guide_id, "pack_id": pack_id})
    return {"ok": True}


@router.post("/{pack_id}/screenshots")
async def upload_screenshot(pack_id: str, file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    sid = secrets.token_hex(6)
    await get_db().screenshots.insert_one({"_id": sid, "pack_id": pack_id, "data": Binary(data),
                                           "type": file.content_type or "image/png"})
    return {"id": sid, "url": f"/api/packs/screenshots/{sid}"}


@router.get("/screenshots/{shot_id}")
async def get_screenshot(shot_id: str):
    doc = await get_db().screenshots.find_one({"_id": shot_id})
    if not doc:
        raise HTTPException(404)
    return Response(bytes(doc["data"]), media_type=doc["type"])
