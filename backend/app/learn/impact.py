"""Business impact for growth / GTM: resolution without humans, time to value, languages, friction, revenue signals.

Numbers come from real finished calls. 'Sample' calls (clearly flagged, removable) exist only so an empty demo
database can show what the dashboard looks like at scale.
"""
import random
import secrets
import statistics
import time
from collections import Counter

from fastapi import APIRouter

from ..config import get_settings
from ..db import get_db

router = APIRouter(prefix="/api/impact", tags=["impact"])


def _help_calls(include_sample: bool) -> dict:
    q = {"kind": {"$ne": "teach"}, "mode": "done"}
    if not include_sample:
        q["sample"] = {"$ne": True}
    return q


def _resolved_by_ai(s: dict) -> bool:
    return (s.get("outcome") or "").lower().startswith("resolved") and not s.get("human_joined")


@router.get("")
async def impact(include_sample: bool = True):
    db = get_db()
    st = get_settings()
    calls = await db.sessions.find(_help_calls(include_sample), {"jpeg": 0, "events": 0, "transcript": 0}).to_list(5000)
    n = len(calls)
    resolved = [c for c in calls if _resolved_by_ai(c)]
    escalated = [c for c in calls if c.get("human_joined") or c.get("ticket")]
    mins = [((c.get("finished_at") or c["created_at"]) - c["created_at"]) / 60 for c in calls]
    res_mins = sorted(((c.get("finished_at") or c["created_at"]) - c["created_at"]) / 60 for c in resolved)

    # where customers get stuck: retries per guide step
    guides = {g["_id"]: g for g in await db.guides.find({}, {"title": 1, "steps.title": 1}).to_list(500)}
    stuck: Counter = Counter()
    for c in calls:
        for idx, t in (c.get("tries") or {}).items():
            if t and c.get("guide_id") in guides:
                stuck[(c["guide_id"], int(idx))] += int(t)
    friction = []
    for (gid, i), t in stuck.most_common(6):
        g = guides[gid]
        title = g["steps"][i]["title"] if i < len(g.get("steps", [])) else f"Step {i + 1}"
        friction.append({"guide": g["title"], "step": i + 1, "step_title": title, "retries": t})

    tokens_in = sum(int((c.get("usage") or {}).get("input_tokens", 0)) for c in calls)
    tokens_out = sum(int((c.get("usage") or {}).get("output_tokens", 0)) for c in calls)
    ai_cost = tokens_in / 1e6 * st.claude_input_usd_per_mtok + tokens_out / 1e6 * st.claude_output_usd_per_mtok

    sq = {} if include_sample else {"sample": {"$ne": True}}
    signals = await db.signals.find(sq).sort("ts", -1).to_list(500)
    requests = Counter(r.strip().capitalize() for s in signals for r in s.get("feature_requests", []) if r.strip())
    sentiments = [s["sentiment"] for s in signals if s.get("sentiment")]

    return {
        "calls": n,
        "sample_calls": sum(1 for c in calls if c.get("sample")),
        "resolved_by_ai": len(resolved),
        "escalated": len(escalated),
        "resolution_minutes_median": round(statistics.median(res_mins), 1) if res_mins else None,
        "resolution_minutes_p90": round(res_mins[int(0.9 * (len(res_mins) - 1))], 1) if res_mins else None,
        "voice_minutes": round(sum(mins), 1),
        "languages": Counter(c.get("language") or "en" for c in calls).most_common(),
        "friction": friction,
        "ai": {"input_tokens": tokens_in, "output_tokens": tokens_out, "usd": round(ai_cost, 4), "model": st.claude_model},
        "learning": {
            "lessons_applied": await db.lessons.count_documents({"status": "applied"}),
            "guides_learned": await db.guides.count_documents({"learned_from": {"$exists": True}}),
            "questions_answered_once": await db.lessons.count_documents({"kind": "faq", "status": "applied"}),
            "customers_remembered": await db.customers.count_documents({}),
        },
        "revenue": {
            "sentiment_avg": round(sum(sentiments) / len(sentiments), 2) if sentiments else None,
            "churn_high": sum(1 for s in signals if s.get("churn_risk") == "high"),
            "churn_medium": sum(1 for s in signals if s.get("churn_risk") == "medium"),
            "expansion": sum(1 for s in signals if s.get("expansion")),
            "feature_requests": requests.most_common(6),
            "feed": [{k: s.get(k) for k in ("customer", "account_id", "language", "ts", "topic", "sentiment", "churn_risk",
                                             "churn_reason", "expansion", "quote", "sample")}
                     for s in signals if s.get("churn_risk") in ("high", "medium") or s.get("expansion")][:12],
        },
    }


# ---------------- sample data (flagged, removable) ----------------

_NAMES = ["Priya", "Omar", "Aisha", "Rahul", "Fatima", "Arjun", "Layla", "Vikram", "Sara", "Karthik", "Noura", "Ananya",
          "Yusuf", "Meera", "Hassan", "Diego", "Kavya", "Zain", "Ishaan", "Mariam", "Lucas", "Sneha", "Khalid", "Rohan"]
_LANGS = ["en"] * 9 + ["hi"] * 6 + ["ar"] * 4 + ["ta"] * 2 + ["es"] * 2 + ["mr", "te", "bn", "fr"]
_EXPANSION = ["Wants recurring invoices for 3 more entities", "Asked about adding 5 more seats for the finance team",
              "Asked whether the higher plan includes multi-currency", "Wants the same setup for their second company"]
_CHURN = [("Invoices failed for a week before this call", "We almost moved to another tool because of this."),
          ("Second failed setup attempt this month", "If this breaks again we'll have to look elsewhere.")]
_REQUESTS = ["Bulk import customers from Excel", "WhatsApp invoice delivery", "Multi-currency invoices",
             "Reminder emails for overdue invoices", "Hindi invoice templates", "Arabic invoice templates"]


@router.post("/sample")
async def add_sample(count: int = 48):
    db = get_db()
    guides = await db.guides.find({"pack_id": "invoiceflow"}).to_list(50)
    if not guides:
        return {"added": 0}
    rng = random.Random(7)
    now = time.time()
    sessions, signals = [], []
    for i in range(min(count, 300)):
        g = rng.choice(guides)
        sid = "smp" + secrets.token_hex(3)
        start = now - rng.uniform(0, 14 * 86400)
        roll = rng.random()
        human = roll > 0.86
        outcome = "Resolved: test passed" if roll < 0.80 else ("Escalated to a specialist" if human else "Ended by the customer")
        steps = len(g.get("steps", []))
        tries = {}
        if steps and rng.random() < 0.45:
            tries[str(min(steps - 1, rng.choice([0, 0, 1, 2])))] = rng.choice([1, 1, 2, 3])
        dur = rng.uniform(2.5, 8.5) if outcome.startswith("Resolved") else rng.uniform(6, 14)
        name = rng.choice(_NAMES)
        calls_ = rng.randint(6, 18)
        sessions.append({
            "_id": sid, "sample": True, "kind": "help", "pack_id": "invoiceflow", "guide_id": g["_id"], "guide_type": g["type"],
            "customer_name": name, "account_id": f"acct-{name.lower()}", "language": rng.choice(_LANGS), "mode": "done",
            "outcome": outcome, "human_joined": human, "ticket": {"local_id": f"LOCAL-{sid.upper()}"} if human else None,
            "tries": tries, "step_index": steps if outcome.startswith("Resolved") else 0,
            "created_at": start, "finished_at": start + dur * 60, "channel": f"room-{sid}", "transcript": [], "events": [],
            "usage": {"calls": calls_, "input_tokens": calls_ * rng.randint(3200, 5200), "output_tokens": calls_ * rng.randint(60, 140)},
        })
        sig = {"_id": sid, "sample": True, "session_id": sid, "pack_id": "invoiceflow", "customer": name,
               "account_id": f"acct-{name.lower()}", "language": sessions[-1]["language"], "ts": start + dur * 60,
               "topic": g["title"], "sentiment": rng.choice([4, 4, 5, 5, 5, 3]) if outcome.startswith("Resolved") else rng.choice([2, 3, 3]),
               "churn_risk": "low", "churn_reason": "", "expansion": "", "feature_requests": [], "quote": ""}
        r = rng.random()
        if not outcome.startswith("Resolved") and r < 0.35:
            reason, quote = rng.choice(_CHURN)
            sig.update(churn_risk="high", churn_reason=reason, quote=quote, sentiment=2)
        elif r < 0.12:
            sig.update(churn_risk="medium", churn_reason="Confused by the settings page", quote="This took longer than it should.")
        elif r > 0.86:
            sig.update(expansion=rng.choice(_EXPANSION), quote="Can we do the same for our other teams?")
        if rng.random() < 0.3:
            sig["feature_requests"] = [rng.choice(_REQUESTS)]
        signals.append(sig)
    await db.sessions.insert_many(sessions)
    await db.signals.insert_many(signals)
    return {"added": len(sessions)}


@router.delete("/sample")
async def clear_sample():
    db = get_db()
    a = await db.sessions.delete_many({"sample": True})
    await db.signals.delete_many({"sample": True})
    return {"removed": a.deleted_count}
