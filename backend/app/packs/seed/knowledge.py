"""The Agora + Murf knowledge base: markdown files in seed/kb/<folder>/, kept in the packs' help docs (RAG).

Why: in a live demo people ask anything about Agora and Murf (how they connect, a button, a setting, a price, an
error), and the AI must answer from facts, not guess. Sources (2026-11-20): the live Agora Console and Murf dashboards
read page by page (files 1xx-*-live.md, plus 100-judge-questions.md), real Murf API calls, and docs.agora.io /
murf.ai/api/docs (files 2xx-*.md, each with its source URLs).

- One chunk per paragraph: each paragraph starts with a bold "**Product, topic:**" label and stands on its own, so the
  passage that the turn retrieval (docs.relevant) puts in front of the model is one complete fact.
- Synced at every start (sync_all): a file that changed is replaced, a deleted file is removed, others are untouched.
  Docs are keyed by a hash of their text ("kb-..."), so learned docs and uploads are never touched.
"""
import hashlib
from pathlib import Path

from ...db import get_db
from .. import docs

KB_DIR = Path(__file__).parent / "kb"


def load(folders: list[str]) -> list[tuple[str, str]]:
    """(title, text) for each markdown file in these folders, in file-name order. Title = the file's '# ' line."""
    out = []
    for folder in folders:
        for f in sorted((KB_DIR / folder).glob("*.md")):
            lines = f.read_text(encoding="utf-8").strip().splitlines()
            if lines and lines[0].startswith("# "):
                title, body = lines[0][2:].strip(), "\n".join(lines[1:]).strip()
            else:
                title, body = f.stem, "\n".join(lines)
            if body:
                out.append((title, body))
    return out


def doc_id(title: str, text: str) -> str:
    return "kb-" + hashlib.sha1(f"{title}\n{text}".encode()).hexdigest()[:12]


async def sync(pack_id: str, folders: list[str]) -> dict:
    """Make the pack's kb-* docs match the files. Returns what changed."""
    db = get_db()
    wanted = {doc_id(t, x): (t, x) for t, x in load(folders)}
    have = set(await db.doc_chunks.distinct("doc_id", {"pack_id": pack_id, "doc_id": {"$regex": "^kb-"}}))
    stale = list(have - set(wanted))
    if stale:
        await db.doc_chunks.delete_many({"pack_id": pack_id, "doc_id": {"$in": stale}})
        docs.forget(pack_id)
        await db.packs.update_one({"_id": pack_id}, {"$pull": {"docs": {"id": {"$in": stale}}}})
    added = 0
    for did, (title, text) in wanted.items():
        if did not in have:
            added += await docs.add_document(pack_id, title, text, did, size=0)
    return {"pack": pack_id, "files": len(wanted), "chunks_added": added, "docs_removed": len(stale)}


async def sync_all() -> list[dict]:
    from .content import ALL
    return [await sync(b["pack"]["_id"], b["kb"]) for b in ALL if b.get("kb")]
