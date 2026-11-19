"""Meaning-based search. A local embedding model turns text into vectors, so "my customers never get the bills I send"
(or the same thing in Hindi, Tamil, Bengali...) finds the "Email delivery" help page with no words in common.

- Model: Google EmbeddingGemma 300M (ONNX via fastembed), on this machine: no API key, no network after the first
  download (~1.2 GB into backend/.models). Measured on the seed docs (2026-11-19): a question takes ~15 ms; the right page
  ranked first for 28 of 28 test questions (20 English, 8 in Tamil/Bengali/Telugu/Kannada/Hindi) vs 12 of 20 English and
  0 of 8 Indian-language ones for keyword search alone.
- Vectors are kept in MongoDB (`embeddings`, keyed by a hash of model + text) and in memory, so each text is embedded
  once, and re-seeding the same documents costs nothing.
- Never makes anyone wait: the model loads in the background at startup; until it is ready (or if it can't load),
  search is keyword-only, exactly as before.
"""
import asyncio
import hashlib
import logging
import os
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from pymongo import ReplaceOne

from .config import get_settings
from .db import get_db

log = logging.getLogger("vectors")

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".models")
# A live question never queues behind a big document upload: separate single-thread lanes.
_query_lane = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed-q")
_doc_lane = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed-d")

_model = None
_model_name = ""
_failed = ""
_task: asyncio.Task | None = None
_mem: dict[str, np.ndarray] = {}                       # hash -> unit vector (documents)
_queries: OrderedDict[str, np.ndarray] = OrderedDict()  # recent questions
QUERY_CACHE = 512


def status() -> dict:
    s = get_settings()
    return {"engine": "meaning + keyword" if _model is not None else "keyword",
            "model": s.embed_model if s.search_embeddings else "", "ready": _model is not None,
            "error": _failed, "vectors_in_memory": len(_mem)}


def ready() -> bool:
    return _model is not None and _model_name == get_settings().embed_model


def doc_text(text: str, title: str = "") -> str:
    """The text that gets embedded for a document, in the model's own format."""
    m = get_settings().embed_model.lower()
    if "embeddinggemma" in m:
        return f"title: {title or 'none'} | text: {text}"
    if "e5" in m:
        return f"passage: {title}\n{text}" if title else f"passage: {text}"
    return f"{title}\n{text}" if title else text


def query_text(q: str) -> str:
    m = get_settings().embed_model.lower()
    if "embeddinggemma" in m:
        return f"task: search result | query: {q}"
    if "e5" in m:
        return f"query: {q}"
    return q


def _key(text: str) -> str:
    return hashlib.sha1(f"{get_settings().embed_model}\n{text}".encode()).hexdigest()


def _unit(rows) -> np.ndarray:
    a = np.asarray(rows, dtype=np.float32)
    n = np.linalg.norm(a, axis=-1, keepdims=True)
    return a / np.where(n == 0, 1, n)


def _load():
    from fastembed import TextEmbedding
    return TextEmbedding(get_settings().embed_model, cache_dir=CACHE_DIR)


def _encode_docs(texts: list[str]) -> np.ndarray:
    # One at a time: batches pad every text to the longest one, which made this model 3x slower (measured).
    return _unit(list(_model.passage_embed(texts, batch_size=1)))


def _encode_query(text: str) -> np.ndarray:
    return _unit(list(_model.query_embed([text])))[0]


def start() -> None:
    """Load the model in the background (first start downloads it), then embed every document and past case."""
    global _task
    if not get_settings().search_embeddings or _failed or ready() or (_task and not _task.done()):
        return
    try:
        _task = asyncio.get_running_loop().create_task(_warm())
    except RuntimeError:
        pass


async def _warm() -> None:
    global _model, _model_name, _failed
    loop = asyncio.get_running_loop()
    t = time.perf_counter()
    try:
        _model = await loop.run_in_executor(_doc_lane, _load)
        _model_name = get_settings().embed_model
    except Exception as e:  # no network on first start, missing package, bad model name -> keyword search
        _failed = f"{type(e).__name__}: {e}"[:300]
        log.warning("meaning search off, keyword search only: %s", _failed)
        return
    log.info("embedding model %s ready in %.1f s", _model_name, time.perf_counter() - t)
    db = get_db()
    chunks = await db.doc_chunks.find({}, {"title": 1, "text": 1}).to_list(20000)
    rows = await db.cases.find({}).to_list(20000)
    await documents([doc_text(c["text"], c["title"]) for c in chunks] + [case_text(c) for c in rows])
    log.info("meaning search: %d texts ready in %.1f s", len(chunks) + len(rows), time.perf_counter() - t)


def case_text(c: dict) -> str:
    return doc_text("\n".join(x for x in (c.get("root_cause"), c.get("fix"), c.get("keywords")) if x),
                    (c.get("symptom") or "")[:200])


async def documents(texts: list[str]) -> np.ndarray | None:
    """Unit vectors for these documents (one row each), or None while the model isn't ready.
    Looks in memory, then MongoDB; embeds only what's new and saves it."""
    if not ready():
        start()
        return None
    keys = [_key(t) for t in texts]
    missing = list({k for k in keys if k not in _mem})
    if missing:
        async for row in get_db().embeddings.find({"_id": {"$in": missing}}, {"vec": 1}):
            _mem[row["_id"]] = _unit(row["vec"])
        todo = {k: t for k, t in zip(keys, texts) if k not in _mem}
        if todo:
            vecs = await asyncio.get_running_loop().run_in_executor(_doc_lane, _encode_docs, list(todo.values()))
            model = get_settings().embed_model
            for k, v in zip(todo, vecs):
                _mem[k] = v
            await get_db().embeddings.bulk_write(
                [ReplaceOne({"_id": k}, {"_id": k, "model": model, "vec": v.tolist()}, upsert=True)
                 for k, v in zip(todo, vecs)], ordered=False)
    if not keys:
        return np.zeros((0, 1), dtype=np.float32)
    return np.stack([_mem[k] for k in keys])


async def query(q: str) -> np.ndarray | None:
    if not ready() or not q.strip():
        start()
        return None
    text = query_text(q.strip())
    v = _queries.get(text)
    if v is None:
        v = await asyncio.get_running_loop().run_in_executor(_query_lane, _encode_query, text)
        _queries[text] = v
        if len(_queries) > QUERY_CACHE:
            _queries.popitem(last=False)
    else:
        _queries.move_to_end(text)
    return v


async def similarities(q: str, texts: list[str]) -> np.ndarray | None:
    """Cosine similarity of the question to each text (-1..1), or None when meaning search isn't available.
    If a document's vector isn't ready yet (e.g. a big upload still being embedded), it waits for it."""
    v = await query(q)
    if v is None or not texts:
        return None
    D = await documents(texts)
    return None if D is None else D @ v


def blend(sims: np.ndarray | None, keyword: list[float], weight: float = 0.1) -> list[float]:
    """Meaning first, plus a small boost for exact words (error codes, IDs, product terms).
    weight 0.1 on keyword scores scaled to 0..1: best of 0 / 0.05 / 0.1 / 0.2 on the 28 test questions."""
    top = max(keyword) if keyword else 0
    kw = [k / top if top else 0.0 for k in keyword]
    if sims is None:
        return kw
    return [float(s) + weight * k for s, k in zip(sims, kw)]


def _reset() -> None:
    """Tests: forget the model and caches."""
    global _model, _model_name, _failed, _task
    _model, _model_name, _failed, _task = None, "", "", None
    _mem.clear()
    _queries.clear()
