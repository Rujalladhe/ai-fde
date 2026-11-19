"""Turn a call that's only in MongoDB (made before app/trace.py existed) into a log file the graders can read.

    cd backend && .venv/bin/python -m evals.export_call 9234775d        -> logs/sessions/9234775d.db.jsonl
    cd backend && .venv/bin/python -m evals.export_call --recent 10     (the last 10 calls that had a conversation)

From the session (transcript -> say, events -> event), the actions timeline (-> act, kept 1 day) and the screen
keyframes (-> screen). No prompts or tool results: those exist only in logs written live.
"""
import argparse
import asyncio
import json

from app import trace
from app.db import get_db


async def guide_steps(sess: dict) -> list[dict]:
    g = await get_db().guides.find_one({"_id": sess.get("guide_id")}) if sess.get("guide_id") else None
    return [{k: s.get(k, "") for k in ("title", "short", "target_text", "check", "app", "success_text")}
            for s in (g or {}).get("steps") or []]


async def export(sid: str) -> str | None:
    db = get_db()
    s = await db.sessions.find_one({"_id": sid})
    if not s:
        return None
    recs = [{"ts": s.get("created_at", 0), "kind": "call_start", "source": "mongodb", "pack": s.get("pack_id"),
             "guide": s.get("guide_id"), "customer": s.get("customer_name"), "language": s.get("language"),
             "steps": await guide_steps(s)}]
    recs += [{"ts": t["ts"], "kind": "say", "role": t.get("role"), "text": t.get("text", "")}
             for t in s.get("transcript") or []]
    recs += [{"ts": e["ts"], "kind": "event", "event": e.get("kind"), "text": e.get("text", ""), "data": e.get("data")}
             for e in s.get("events") or []]
    async for a in db.actions.find({"session_id": sid}):
        recs.append({"ts": a["ts"], "kind": "act", "act": a.get("kind"), "text": a.get("text", ""),
                     "data": a.get("data") or {}})
    async for k in db.keyframes.find({"session_id": sid}, {"jpeg": 0}):
        recs.append({"ts": k["ts"], "kind": "screen", "source": k.get("source", ""), "why": k.get("why", ""),
                     "text": k.get("text", "")})
    recs.sort(key=lambda r: r["ts"])
    path = trace.DIR / "sessions" / f"{sid}.db.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in recs), encoding="utf-8")
    return str(path)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sids", nargs="*")
    ap.add_argument("--recent", type=int, default=0)
    a = ap.parse_args()
    sids = list(a.sids)
    if a.recent:
        rows = await get_db().sessions.find({"transcript.3": {"$exists": True}}, {"_id": 1}) \
            .sort("created_at", -1).to_list(a.recent)
        sids += [r["_id"] for r in rows]
    for sid in sids:
        print(await export(sid) or f"{sid}: not found")


if __name__ == "__main__":
    asyncio.run(main())
