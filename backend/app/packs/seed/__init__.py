from ...db import get_db
from ...invoiceflow import service as invoiceflow
from .. import docs
from .content import ALL
from .knowledge import sync, sync_all  # noqa: F401  (sync_all: app startup)


async def seed(reset_invoiceflow: bool = True) -> dict:
    db = get_db()
    for bundle in ALL:
        pack = dict(bundle["pack"])
        pid = pack["_id"]
        await db.packs.replace_one({"_id": pid}, {**pack, "docs": []}, upsert=True)
        await db.doc_chunks.delete_many({"pack_id": pid})
        docs.forget(pid)
        for title, text in bundle["docs"]:
            await docs.add_document(pid, title, text.strip())
        if bundle.get("kb"):
            await sync(pid, bundle["kb"])          # the Agora + Murf knowledge base files (seed/kb/)
        await db.guides.delete_many({"pack_id": pid})
        await db.guides.insert_many([dict(g) for g in bundle["guides"]])
    if reset_invoiceflow:
        await invoiceflow.reset()
    return {"packs": [b["pack"]["_id"] for b in ALL]}


async def ensure_guides() -> list[str]:
    """At startup, without a full re-seed (which would also wipe guides learned in teach mode): add seed guides that
    aren't in the database yet, and keep the product demos (type "demo", written here, not edited in the admin) up to
    date with this file. Returns the ids written."""
    db = get_db()
    written = []
    for bundle in ALL:
        for g in bundle["guides"]:
            if g.get("type") == "demo" or not await db.guides.find_one({"_id": g["_id"]}, {"_id": 1}):
                await db.guides.replace_one({"_id": g["_id"]}, dict(g), upsert=True)
                written.append(g["_id"])
    return written
