"""Pack documents: upload (PDF/text), chunk, search by keyword + meaning (app/vectors.py). Packs are small: Python."""
import io
import re
import secrets
from collections import Counter

from pypdf import PdfReader

from .. import vectors
from ..db import get_db

# A help page found only by meaning must be at least this similar. Measured on the seed docs: off-topic questions
# peaked at 0.27, the right page was never below 0.30.
DOC_MIN_SIM = 0.25

STOP = set("the a an and or to of in on for is are be it this that with you your how do does what can i my we at by from as".split())


def extract_text(filename: str, data: bytes) -> str:
    if filename.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((p.extract_text() or "") for p in reader.pages)
    return data.decode("utf-8", errors="replace")


def chunk(text: str, size: int = 900) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        if len(cur) + len(p) > size and cur:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


async def add_document(pack_id: str, title: str, text: str, doc_id: str | None = None) -> int:
    doc_id = doc_id or secrets.token_hex(4)
    chunks = chunk(text)
    if chunks:
        await get_db().doc_chunks.insert_many(
            [{"pack_id": pack_id, "doc_id": doc_id, "title": title, "text": c, "n": i} for i, c in enumerate(chunks)]
        )
    await get_db().packs.update_one({"_id": pack_id}, {"$push": {"docs": {"id": doc_id, "title": title, "chunks": len(chunks)}}})
    return len(chunks)


def _terms(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9@.\-]+", s.lower()) if w not in STOP and len(w) > 1]


async def search(pack_id: str, query: str, k: int = 3) -> list[dict]:
    """Keyword + meaning (app/vectors.py). Without the embedding model it is keyword-only, as before."""
    q = Counter(_terms(query))
    if not q and not query.strip():
        return []
    chunks = await get_db().doc_chunks.find({"pack_id": pack_id}, {"title": 1, "text": 1}).to_list(2000)
    kw = [sum(min(Counter(_terms(c["title"] + " " + c["text"]))[t], 3) for t in q) for c in chunks]
    sims = await vectors.similarities(query, [vectors.doc_text(c["text"], c["title"]) for c in chunks])
    if sims is None:
        scored = sorted(((s, c) for s, c in zip(kw, chunks) if s), key=lambda x: -x[0])
        return [{"title": c["title"], "text": c["text"]} for _, c in scored[:k]]
    rank = vectors.blend(sims, kw)
    keep = [i for i in range(len(chunks)) if sims[i] >= DOC_MIN_SIM or kw[i] > 0]
    keep.sort(key=lambda i: -rank[i])
    return [{"title": chunks[i]["title"], "text": chunks[i]["text"]} for i in keep[:k]]


REL_MIN_SIM = 0.45          # stricter than search(): these go into every turn's prompt unasked


async def relevant(pack_id: str, query: str, k: int = 2) -> list[dict]:
    """Help-doc chunks that clearly match a customer's words (meaning, or several exact words), best first, with their
    score. For automatic retrieval into a turn (RAG); empty when nothing clearly matches or the model isn't loaded."""
    q = Counter(_terms(query))
    if not q:
        return []
    chunks = await get_db().doc_chunks.find({"pack_id": pack_id}, {"title": 1, "text": 1}).to_list(2000)
    if not chunks:
        return []
    kw = [sum(min(Counter(_terms(c["title"] + " " + c["text"]))[t], 3) for t in q) for c in chunks]
    sims = await vectors.similarities(query, [vectors.doc_text(c["text"], c["title"]) for c in chunks])
    if sims is None:
        good = [i for i in range(len(chunks)) if kw[i] >= 4]
        good.sort(key=lambda i: -kw[i])
        return [{"title": chunks[i]["title"], "text": chunks[i]["text"], "score": float(kw[i])} for i in good[:k]]
    rank = vectors.blend(sims, kw)
    good = [i for i in range(len(chunks)) if sims[i] >= REL_MIN_SIM]
    good.sort(key=lambda i: -rank[i])
    return [{"title": chunks[i]["title"], "text": chunks[i]["text"], "score": round(float(sims[i]), 3)} for i in good[:k]]
