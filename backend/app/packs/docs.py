"""Pack documents: upload (PDF/text), chunk, search by keyword + meaning (app/vectors.py). Packs are small: Python."""
import io
import re
import secrets
import time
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
    """Paragraphs joined up to `size` characters; size=0 keeps every paragraph its own chunk."""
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


async def add_document(pack_id: str, title: str, text: str, doc_id: str | None = None, size: int = 900) -> int:
    doc_id = doc_id or secrets.token_hex(4)
    forget(pack_id)
    chunks = chunk(text, size)
    if chunks:
        await get_db().doc_chunks.insert_many(
            [{"pack_id": pack_id, "doc_id": doc_id, "title": title, "text": c, "n": i} for i, c in enumerate(chunks)]
        )
    await get_db().packs.update_one({"_id": pack_id}, {"$push": {"docs": {"id": doc_id, "title": title, "chunks": len(chunks)}}})
    return len(chunks)


def _terms(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9@.\-]+", s.lower()) if w not in STOP and len(w) > 1]


# A pack's chunks with their word counts and embedding texts, kept in memory: retrieval runs on every customer turn,
# and with the Agora + Murf knowledge base (~360 chunks) reading and counting them each time cost ~100 ms (measured
# 2026-11-20). Dropped on every write here (forget); a delete made elsewhere shows within SNAP_S anyway.
SNAP_S = 30
_snap: dict[str, tuple[float, list[dict], list[Counter], list[str]]] = {}


def forget(pack_id: str | None = None) -> None:
    if pack_id is None:
        _snap.clear()
    else:
        _snap.pop(pack_id, None)


async def _pack_chunks(pack_id: str) -> tuple[list[dict], list[Counter], list[str]]:
    hit = _snap.get(pack_id)
    if hit and time.monotonic() - hit[0] < SNAP_S:
        return hit[1], hit[2], hit[3]
    chunks = await get_db().doc_chunks.find({"pack_id": pack_id}, {"title": 1, "text": 1}).to_list(5000)
    counts = [Counter(_terms(c["title"] + " " + c["text"])) for c in chunks]
    texts = [vectors.doc_text(c["text"], c["title"]) for c in chunks]
    _snap[pack_id] = (time.monotonic(), chunks, counts, texts)
    return chunks, counts, texts


async def search(pack_id: str, query: str, k: int = 3) -> list[dict]:
    """Keyword + meaning (app/vectors.py). Without the embedding model it is keyword-only, as before."""
    q = Counter(_terms(query))
    if not q and not query.strip():
        return []
    chunks, counts, texts = await _pack_chunks(pack_id)
    kw = [sum(min(n[t], 3) for t in q) for n in counts]
    sims = await vectors.similarities(query, texts)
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
    chunks, counts, texts = await _pack_chunks(pack_id)
    if not chunks:
        return []
    kw = [sum(min(n[t], 3) for t in q) for n in counts]
    sims = await vectors.similarities(query, texts)
    if sims is None:
        good = [i for i in range(len(chunks)) if kw[i] >= 4]
        good.sort(key=lambda i: -kw[i])
        return [{"title": chunks[i]["title"], "text": chunks[i]["text"], "score": float(kw[i])} for i in good[:k]]
    rank = vectors.blend(sims, kw)
    good = [i for i in range(len(chunks)) if sims[i] >= REL_MIN_SIM]
    good.sort(key=lambda i: -rank[i])
    return [{"title": chunks[i]["title"], "text": chunks[i]["text"], "score": round(float(sims[i]), 3)} for i in good[:k]]
