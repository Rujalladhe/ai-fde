"""Meaning-based search (app/vectors.py): a fake encoder for the logic, plus one test with the real local model."""
import glob
import os
import re

import numpy as np
import pytest

from app import vectors
from app.agents import cases, investigate
from app.config import get_settings
from app.db import get_db
from app.packs import docs

PACK = "vtest"
# Fake meaning: each concept is one dimension; a text points at the concepts its words belong to.
CONCEPTS = [
    {"email", "sender", "address", "domain", "bills", "never", "deliver", "delivered", "invoices"},
    {"recurring", "repeat", "schedule", "monthly", "automatically"},
    {"invite", "colleagues", "team"},
]


def _fake_vec(text: str) -> np.ndarray:
    words = set(re.findall(r"[a-z]+", text.lower()))
    v = [float(len(words & c)) for c in CONCEPTS] + [0.1]  # small shared part so no vector is zero
    return np.asarray(v, dtype=np.float32)


@pytest.fixture
async def fake_model(monkeypatch):
    calls = {"docs": 0, "queries": 0}

    def enc_docs(texts):
        calls["docs"] += len(texts)
        return vectors._unit([_fake_vec(t) for t in texts])

    def enc_query(text):
        calls["queries"] += 1
        return vectors._unit([_fake_vec(text)])[0]

    s = get_settings()
    monkeypatch.setattr(s, "search_embeddings", True)
    monkeypatch.setattr(s, "embed_model", "fake-test-model")
    monkeypatch.setattr(vectors, "_encode_docs", enc_docs)
    monkeypatch.setattr(vectors, "_encode_query", enc_query)
    vectors._reset()
    vectors._model, vectors._model_name = object(), "fake-test-model"
    db = get_db()
    await db.doc_chunks.delete_many({"pack_id": PACK})
    await db.cases.delete_many({"pack_id": PACK})
    await docs.add_document(PACK, "Email delivery", "Invoices go out by email from your sender address. "
                                                    "The address must use a verified domain.")
    await docs.add_document(PACK, "Recurring invoices", "Recurring invoices repeat on a schedule you choose.")
    await docs.add_document(PACK, "Team members", "Invite colleagues from the Team page.")
    yield calls
    vectors._reset()
    await db.doc_chunks.delete_many({"pack_id": PACK})
    await db.cases.delete_many({"pack_id": PACK})
    await db.embeddings.delete_many({"model": "fake-test-model"})


async def test_paraphrase_with_no_shared_words_is_found(fake_model):
    q = "my clients never get the bills"
    assert not (set(docs._terms(q)) & set(docs._terms("Email delivery Invoices go out by email from your sender "
                                                       "address. The address must use a verified domain.")))
    hits = await docs.search(PACK, q)
    assert hits and hits[0]["title"] == "Email delivery"
    hits = await docs.search(PACK, "can it bill monthly automatically")
    assert hits[0]["title"] == "Recurring invoices"


async def test_keyword_only_when_meaning_search_is_off():
    assert get_settings().search_embeddings is False   # conftest: no model in the other tests
    assert await docs.search("invoiceflow", "என் வாடிக்கையாளர்களுக்கு இன்வாய்ஸ் மின்னஞ்சல்கள் வரவில்லை") == []
    hits = await docs.search("invoiceflow", "sender email verified domain")
    assert hits and hits[0]["title"] == "Email delivery and sender domains"
    assert vectors.status()["engine"] == "keyword"


async def test_a_model_that_cannot_load_leaves_keyword_search(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "search_embeddings", True)
    vectors._reset()

    def broken():
        raise OSError("no network for the first download")
    monkeypatch.setattr(vectors, "_load", broken)
    try:
        hits = await docs.search("invoiceflow", "sender email verified domain")   # starts loading, doesn't wait
        assert hits and hits[0]["title"] == "Email delivery and sender domains"
        await vectors._task
        st = vectors.status()
        assert st["engine"] == "keyword" and "no network" in st["error"]
        assert (await docs.search("invoiceflow", "sender email verified domain"))[0]["title"].startswith("Email")
    finally:
        vectors._reset()


async def test_vectors_are_saved_in_mongo_and_embedded_once(fake_model):
    await docs.search(PACK, "my clients never get the bills")
    assert fake_model["docs"] == 3
    assert await get_db().embeddings.count_documents({"model": "fake-test-model"}) == 3
    await docs.search(PACK, "invite colleagues")
    assert fake_model["docs"] == 3                     # in memory
    vectors._mem.clear()
    await docs.search(PACK, "recurring schedule")
    assert fake_model["docs"] == 3                     # back from MongoDB, not embedded again


async def test_off_topic_questions_find_nothing(fake_model):
    assert await docs.search(PACK, "how do I bake bread") == []


async def test_past_case_found_by_meaning(fake_model):
    await cases.add(PACK, {"symptom": "Invoices not delivered", "root_cause": "Typo in the sender address",
                           "fix": "Corrected the sender email in Settings", "keywords": "sender, email, domain"}, "s1")
    await cases.add(PACK, {"symptom": "Wants a colleague added", "root_cause": "Did not know the Team page",
                           "fix": "Invited them from the Team page", "keywords": "team, invite"}, "s2")
    q = "my clients never get the bills"
    hits = await cases.search(PACK, q)
    assert len(hits) == 1 and hits[0]["root_cause"] == "Typo in the sender address"
    assert hits[0]["score"] == 0 and hits[0]["similarity"] >= cases.CASE_MIN_SIM
    verdict = investigate._rule_verdict({"cases": hits, "problem": q})
    assert verdict.found is (hits[0]["similarity"] >= 0.5)


def test_rule_verdict_trusts_a_strong_meaning_match():
    case = {"score": 0, "similarity": 0.62, "root_cause": "sender typo", "fix": "fix the sender", "steps": []}
    assert investigate._rule_verdict({"cases": [case], "problem": "bills not arriving"}).found
    weak = {**case, "similarity": 0.45}
    assert not investigate._rule_verdict({"cases": [weak], "problem": "bills not arriving"}).found
    keyword = {**case, "similarity": None, "score": 3}
    assert investigate._rule_verdict({"cases": [keyword], "problem": "bills not arriving"}).found


MODEL_FILES = glob.glob(os.path.join(vectors.CACHE_DIR, "models--*embeddinggemma*", "snapshots", "*", "onnx"))


@pytest.mark.skipif(not MODEL_FILES, reason="EmbeddingGemma not downloaded into backend/.models")
async def test_real_model_finds_the_page_in_english_and_tamil(monkeypatch):
    monkeypatch.setattr(get_settings(), "search_embeddings", True)
    monkeypatch.setattr(get_settings(), "embed_model", "google/embeddinggemma-300m")
    vectors._reset()
    try:
        vectors.start()
        await vectors._task
        assert vectors.status()["ready"], vectors.status()
        for q in ("my customers never get the bills I send",
                  "என் வாடிக்கையாளர்களுக்கு இன்வாய்ஸ் மின்னஞ்சல்கள் வரவில்லை"):
            hits = await docs.search("invoiceflow", q)
            assert hits and hits[0]["title"] == "Email delivery and sender domains", (q, [h["title"] for h in hits])
    finally:
        vectors._reset()
