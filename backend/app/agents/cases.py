"""Past cases: "we solved this issue like this before". Written by the reflection team after resolved calls,
searched by the investigator before anyone is asked. Keyword search, like the help docs (small data, in Python)."""
import re
import secrets
import time
from collections import Counter

from ..db import get_db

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
    q = Counter(_terms(text))
    if not q:
        return []
    rows = await get_db().cases.find({"pack_id": pack_id}).to_list(2000)
    scored = []
    for c in rows:
        words = Counter(_terms(" ".join([c.get("symptom", ""), c.get("root_cause", ""), c.get("keywords", "")])))
        score = sum(min(words[t], 3) for t in q)
        if score >= min_score:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [{"id": c["_id"], "score": s, "symptom": c.get("symptom"), "root_cause": c.get("root_cause"),
             "fix": c.get("fix"), "steps": c.get("steps", []), "solved_at": c.get("created_at"),
             "session_id": c.get("session_id")} for s, c in scored[:k]]


async def used(case_id: str) -> None:
    await get_db().cases.update_one({"_id": case_id}, {"$inc": {"times_used": 1}})
