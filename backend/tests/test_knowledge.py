"""The Agora + Murf knowledge base (packs/seed/kb, seed/knowledge.py): loaded into the packs, one fact per chunk,
kept in sync with the files, and found by the questions people ask in a demo."""
import re

from app.db import get_db
from app.packs import docs
from app.packs.seed import knowledge


def test_every_file_has_a_title_and_labelled_paragraphs():
    for folder in ("agora", "murf"):
        files = sorted((knowledge.KB_DIR / folder).glob("*.md"))
        assert len(files) >= 5, folder
        for f in files:
            text = f.read_text(encoding="utf-8")
            assert text.startswith("# "), f.name
            paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()][1:]
            for p in paras:
                assert p.startswith("**") or p.startswith("Sources:"), (f.name, p[:60])
            assert paras[-1].startswith("Sources:"), f.name


async def test_seeded_one_chunk_per_paragraph():
    db = get_db()
    agora = await db.doc_chunks.count_documents({"pack_id": "agora-console", "doc_id": {"$regex": "^kb-"}})
    murf = await db.doc_chunks.count_documents({"pack_id": "murf", "doc_id": {"$regex": "^kb-"}})
    expected = {}
    for pack, folders in (("agora-console", ["agora", "murf"]), ("murf", ["murf"])):
        expected[pack] = sum(len(docs.chunk(x, 0)) for _, x in knowledge.load(folders))
    assert agora == expected["agora-console"] and agora > 300
    assert murf == expected["murf"] and murf > 100


async def test_sync_only_changes_what_changed():
    assert (await knowledge.sync("murf", ["murf"]))["chunks_added"] == 0          # nothing new: nothing written
    out = await knowledge.sync("agora-console", ["murf"])                          # the Agora files "deleted"
    assert out["docs_removed"] >= 10 and out["chunks_added"] == 0
    assert not await get_db().doc_chunks.find_one({"pack_id": "agora-console", "title": {"$regex": "^Agora Console map"}})
    back = await knowledge.sync("agora-console", ["agora", "murf"])               # and back
    assert back["chunks_added"] > 100 and back["docs_removed"] == 0
    other = await get_db().doc_chunks.count_documents({"pack_id": "agora-console", "doc_id": {"$not": {"$regex": "^kb-"}}})
    assert other > 0                                                               # the hand-written docs are untouched


async def test_demo_questions_find_the_fact():
    """Keyword search (tests run without the embedding model): the answer's paragraph comes back."""
    cases = [
        ("Murf 429 concurrency limit reached", "concurrency"),
        ("Gen2 voice not supported for the selected model FALCON", "Gen2"),
        ("Murf only supports BYOK", "BYOK"),
        ("Recipients CSV phone_number 50,000 rows", "phone_number"),
        ("Session History Latency TTFA", "TTFA"),
        ("Idle for too long speech recognition service failed", "Idle for too long"),
        ("Pause Agent Duplicate Embed Agent", "Embed Agent"),
    ]
    for q, must in cases:
        hits = await docs.search("agora-console", q, k=3)
        assert any(must.lower() in h["text"].lower() for h in hits), (q, [h["text"][:80] for h in hits])
