from ...db import get_db
from ...invoiceflow import service as invoiceflow
from .. import docs
from .content import ALL


async def seed(reset_invoiceflow: bool = True) -> dict:
    db = get_db()
    for bundle in ALL:
        pack = dict(bundle["pack"])
        pid = pack["_id"]
        await db.packs.replace_one({"_id": pid}, {**pack, "docs": []}, upsert=True)
        await db.doc_chunks.delete_many({"pack_id": pid})
        for title, text in bundle["docs"]:
            await docs.add_document(pid, title, text.strip())
        await db.guides.delete_many({"pack_id": pid})
        await db.guides.insert_many([dict(g) for g in bundle["guides"]])
    if reset_invoiceflow:
        await invoiceflow.reset()
    return {"packs": [b["pack"]["_id"] for b in ALL]}
