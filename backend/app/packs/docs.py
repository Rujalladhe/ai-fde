"""Pack documents: upload (PDF/text), chunk, keyword search. Packs are small, so search runs in Python."""
import io
import re
import secrets
from collections import Counter

from pypdf import PdfReader

from ..db import get_db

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


async def add_document(pack_id: str, title: str, text: str) -> int:
    doc_id = secrets.token_hex(4)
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
    q = Counter(_terms(query))
    if not q:
        return []
    chunks = await get_db().doc_chunks.find({"pack_id": pack_id}).to_list(2000)
    scored = []
    for c in chunks:
        words = Counter(_terms(c["title"] + " " + c["text"]))
        score = sum(min(words[t], 3) for t in q)
        if score:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [{"title": c["title"], "text": c["text"]} for _, c in scored[:k]]
