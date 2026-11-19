"""Past cases: "we solved this issue like this before". Written by the reflection team after resolved calls,
searched by the investigator before anyone is asked. Keyword + meaning search, like the help docs (app/vectors.py)."""
import re
import secrets
import time
from collections import Counter

from .. import vectors
from ..db import get_db

# A past case found only by meaning must be at least this similar (measured: real matches 0.49-0.53, unrelated
# problems 0.10-0.18). The investigator's Analyst still decides whether it really explains this customer's problem.
CASE_MIN_SIM = 0.40

STOP = set("the a an and or to of in on for is are be it this that with you your how do does what can i my we at by "
           "from as not was were they them their customer customers".split())


def _terms(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9@.\-]+", (s or "").lower()) if w not in STOP and len(w) > 2]


async def add(pack_id: str, case: dict, session_id: str, guide_id: str | None = None) -> dict:
    doc = {"_id": secrets.token_hex(5), "pack_id": pack_id, "session_id": session_id, "guide_id": guide_id,
           "created_at": time.time(), "times_used": 0, **case}
    await get_db().cases.insert_one(doc)
    return doc


async def search(pack_id: str, text: str, k: int = 3, min_score: int = 2) -> list[dict]:
    """Keyword + meaning. `score` = keyword score (as before), `similarity` = meaning (None without the model)."""
    q = Counter(_terms(text))
    if not q and not (text or "").strip():
        return []
    rows = await get_db().cases.find({"pack_id": pack_id}).to_list(2000)
    kw = [sum(min(Counter(_terms(" ".join([c.get("symptom") or "", c.get("root_cause") or "",
                                            c.get("keywords") or ""])))[t], 3) for t in q) for c in rows]
    sims = await vectors.similarities(text, [vectors.case_text(c) for c in rows])
    rank = vectors.blend(sims, kw)
    keep = [i for i in range(len(rows))
            if kw[i] >= min_score or (sims is not None and sims[i] >= CASE_MIN_SIM)]
    keep.sort(key=lambda i: -rank[i])
    return [{"id": rows[i]["_id"], "score": kw[i], "similarity": None if sims is None else round(float(sims[i]), 3),
             "symptom": rows[i].get("symptom"), "root_cause": rows[i].get("root_cause"), "fix": rows[i].get("fix"),
             "steps": rows[i].get("steps", []), "solved_at": rows[i].get("created_at"),
             "session_id": rows[i].get("session_id")} for i in keep[:k]]


async def used(case_id: str) -> None:
    await get_db().cases.update_one({"_id": case_id}, {"$inc": {"times_used": 1}})
