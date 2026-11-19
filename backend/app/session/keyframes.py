"""Screen memory: what the screen looked like at the moments that matter, kept for the call.

A person helping you remembers what your screen looked like a minute ago. The AI keeps a keyframe (the screenshot, already
privacy-masked, plus its exact text) whenever something meaningful happens: it gives an instruction, the page or tab
changes, a popup opens or closes, the customer pauses after doing something, a step is done. Then:
- on a pause it compares the screen now with the screen when it gave the instruction ("+ Language: Hindi (India)",
  "- English (US)"), which is how it tells whether the instruction was done without asking (expect.on_pause);
- the specialist sees the call as a filmstrip;
- "where was it before?" can be answered from what was on screen earlier.

Kept in memory (last 40) and in MongoDB `keyframes` with a one-day expiry. A keyframe whose text is the same as the
previous one is not kept twice.
"""
import logging
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from bson import Binary

from ..db import get_db
from ..vision import ocr
from ..ws import fire, hub

log = logging.getLogger("keyframes")
KEEP = 40
MIN_GAP_S = 0.8                 # two keyframes for the same reason closer than this: keep the first
TTL_S = 24 * 3600

_mem: dict[str, deque] = {}


def frames(sid: str) -> deque:
    if sid not in _mem:
        _mem[sid] = deque(maxlen=KEEP)
    return _mem[sid]


def forget(sid: str) -> None:
    _mem.pop(sid, None)


def _lines(text: str) -> list[str]:
    out, seen = [], set()
    for line in (text or "").splitlines():
        line = " ".join(line.split())
        if len(line) >= 2 and line not in seen:
            seen.add(line)
            out.append(line)
    return out


async def capture(sid: str, why: str, note: str = "") -> dict | None:
    """Keep what's on screen now as a keyframe (if there is a screen, and it isn't the same as the last one)."""
    frame = await ocr.latest_frame(sid)
    if not frame:
        return None
    mem = frames(sid)
    now = time.time()
    text = frame.get("text") or ""
    if mem:
        last = mem[-1]
        if last["text"] == text and (last["why"] == why or now - last["ts"] < MIN_GAP_S):
            return last
    kf = {"id": f"{sid}-{int(now * 1000)}", "ts": now, "why": why, "note": note[:200], "text": text[:6000],
          "frame_ts": frame.get("ts", now), "source": frame.get("source") or frame.get("engine") or ""}
    mem.append(kf)
    fire(_persist(sid, kf, frame.get("jpeg")))
    fire(_embed(kf))                                 # ready for looking back (search), off the conversation's path
    await hub.publish(sid, "keyframe", {k: kf[k] for k in ("id", "ts", "why", "note")})
    return kf


async def _persist(sid: str, kf: dict, jpeg: bytes | None) -> None:
    try:
        doc = {"_id": kf["id"], "session_id": sid, **{k: v for k, v in kf.items() if k != "id"},
               "expire_at": datetime.now(timezone.utc) + timedelta(seconds=TTL_S)}
        if jpeg:
            doc["jpeg"] = Binary(jpeg)
        await get_db().keyframes.replace_one({"_id": kf["id"]}, doc, upsert=True)
    except Exception as e:  # memory is a nice-to-have; never break the call over it
        log.warning("could not store keyframe: %s", e)


async def _embed(kf: dict) -> None:
    try:
        from .. import vectors
        await vectors.documents([card(kf)])
    except Exception:
        pass


def at_or_before(sid: str, t: float) -> dict | None:
    """The keyframe that shows the screen as it was at time t."""
    best = None
    for kf in frames(sid):
        if kf["ts"] <= t + 0.05:
            best = kf
    return best


def diff(before: str, after: str, limit: int = 10) -> dict:
    """What changed on screen, line by line: {'added': [...], 'removed': [...]} (short lines first)."""
    a, b = _lines(before), _lines(after)
    sa, sb = set(a), set(b)
    added = [x for x in b if x not in sa]
    removed = [x for x in a if x not in sb]
    added.sort(key=len)
    removed.sort(key=len)
    return {"added": added[:limit], "removed": removed[:limit]}


def describe_change(before: dict | None, after_text: str) -> str:
    """For the prompt: what the screen gained and lost since `before`."""
    if not before:
        return ""
    d = diff(before["text"], after_text)
    if not d["added"] and not d["removed"]:
        return "Nothing on screen changed since then."
    parts = []
    if d["added"]:
        parts.append("now shows: " + " | ".join(f"\"{x[:80]}\"" for x in d["added"]))
    if d["removed"]:
        parts.append("no longer shows: " + " | ".join(f"\"{x[:80]}\"" for x in d["removed"]))
    return "; ".join(parts)


def listing(sid: str) -> list[dict]:
    return [{k: kf[k] for k in ("id", "ts", "why", "note")} for kf in frames(sid)]


async def jpeg(kf_id: str) -> bytes | None:
    doc = await get_db().keyframes.find_one({"_id": kf_id}, {"jpeg": 1})
    return bytes(doc["jpeg"]) if doc and doc.get("jpeg") else None


# ---------------- looking back: retrieval over the screen memory ----------------
# "Where was the Voice field?", "what did it say before I clicked?": the moments whose screen matches, found by exact
# words AND by meaning (the local EmbeddingGemma model, ~15 ms), fused by rank (reciprocal rank fusion, k=60, as used
# by hybrid search engines) and weighted towards recent moments (half-life 10 min). No model call: ~20 ms.

import math
import re as _re

RRF_K = 60
HALF_LIFE_S = 600
_WORD = _re.compile(r"[\w@.\-]{2,}", _re.UNICODE)


def _terms(s: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(s or "")}


def card(kf: dict) -> str:
    """A short description of a keyframe to rank it by meaning."""
    lines = [x for x in _lines(kf["text"]) if 3 <= len(x) <= 60][:12]
    return f"{kf['why']}: {kf.get('note', '')} | " + " | ".join(lines)


async def search(sid: str, query: str, k: int = 3) -> list[dict]:
    """The best-matching earlier moments: [{"ago_s", "why", "note", "lines"}], best first."""
    kfs = list(frames(sid))
    q = _terms(query)
    if not kfs or not q:
        return []
    kw = [len(q & _terms(kf["text"] + " " + kf.get("note", ""))) for kf in kfs]
    from .. import vectors
    try:
        sims = await vectors.similarities(query, [card(kf) for kf in kfs])
    except Exception:
        sims = None
    has = sims is not None
    score = [0.0] * len(kfs)
    for ranks in ([i for i in sorted(range(len(kfs)), key=lambda i: -kw[i]) if kw[i] > 0],
                  [i for i in sorted(range(len(kfs)), key=lambda i: -float(sims[i])) if float(sims[i]) > 0.2]
                  if has else []):
        for r, i in enumerate(ranks):
            score[i] += 1 / (RRF_K + r + 1)
    now = time.time()
    best = sorted((i for i in range(len(kfs)) if score[i] > 0),
                  key=lambda i: -score[i] * math.pow(0.5, (now - kfs[i]["ts"]) / HALF_LIFE_S))[:k]
    out = []
    for i in best:
        kf = kfs[i]
        hits = [x for x in _lines(kf["text"]) if q & _terms(x)][:4]
        out.append({"ago_s": round(now - kf["ts"]), "why": kf["why"], "note": kf.get("note", ""),
                    "lines": hits or _lines(kf["text"])[:3]})
    return out
