"""Learning from past calls: after every help session, a LangGraph team reviews it and improves the product pack.

  Analyst   -> (no AI) collects the facts: where the customer got stuck, retries per step, mistakes spotted,
               questions the AI couldn't answer, what the expert replied, the outcome
  Coach     -> (Claude) turns the facts into lessons: a better hint for a hard step, a new 'common mistake'
               warning, an FAQ answer, a note about the product
  Reviewer  -> (no AI) drops lessons that are invalid or already known
  Librarian -> saves the lessons; an answer a human expert gave is added to the knowledge base right away
               (so the AI never has to ask that question again), the rest waits for an admin's approval
  Memory    -> remembers the customer: language, what we did, how it ended
"""
import logging
import re
import secrets
import time
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from ..db import get_db
from ..packs import docs
from . import llm, progress

log = logging.getLogger("agents.reflect")

NODES = [
    {"id": "analyst", "label": "Analyst", "role": "Collects where the customer got stuck", "ai": False},
    {"id": "coach", "label": "Coach", "role": "Turns the call into lessons", "ai": True},
    {"id": "reviewer", "label": "Reviewer", "role": "Drops invalid or known lessons", "ai": False},
    {"id": "librarian", "label": "Librarian", "role": "Saves lessons; adds expert answers to the knowledge base", "ai": False},
    {"id": "case", "label": "Case writer", "role": "Stores how this problem was solved, for next time", "ai": True},
    {"id": "memory", "label": "Memory", "role": "Remembers this customer for next time", "ai": False},
]


class Lesson(BaseModel):
    kind: Literal["hint", "mistake", "faq", "product_note"]
    step_index: int | None = Field(None, description="0-based step this is about (hint/mistake), else null")
    title: str = Field(description="Short, e.g. 'Customers miss the Email tab'")
    proposal: str = Field("", description="hint: the new simpler hint to say. product_note: one fact about the product. "
                                      "faq: the answer. mistake: leave empty")
    question: str = Field("", description="faq only: the customer's question")
    pattern: str = Field("", description="mistake only: short case-insensitive regex for the wrong text on screen")
    say: str = Field("", description="mistake only: what the AI should say when it sees it")
    evidence: str = Field(description="What in this call shows the lesson is needed")


class Reflection(BaseModel):
    summary: str = Field(description="One sentence: what happened in this call")
    lessons: list[Lesson] = Field(description="0-4 lessons; only ones this call clearly supports")
    customer_note: str = Field(description="One sentence to remember about this customer for next time "
                                           "(preferences, setup, what's left to do); no sensitive data")


class Case(BaseModel):
    symptom: str = Field(description="What the customer saw or said, in their words (e.g. 'invoices not delivered, "
                                     "status Failed')")
    root_cause: str = Field(description="The real cause found (e.g. 'typo in the sender domain: acme-invoces.com')")
    fix: str = Field(description="How it was fixed, one or two sentences")
    steps: list[str] = Field(default_factory=list, description="The fix as short steps")
    keywords: str = Field(description="Words a future customer or error message might contain")


CASE_SYSTEM = """You write a short case note after a support call was RESOLVED, so the next time someone has the same
problem, the AI can say "we solved this before, here's how". Only facts from the call; no customer personal data."""


class ReflectState(TypedDict, total=False):
    session_id: str
    facts: dict
    reflection: dict
    lessons: list[dict]
    saved: list[dict]


def gather_facts(sess: dict, guide: dict | None, pack: dict) -> dict:
    steps = []
    for i, st in enumerate((guide or {}).get("steps", [])):
        steps.append({"index": i, "title": st["title"], "instruction": st["instruction"],
                      "simpler_hint": st.get("simpler_hint", ""),
                      "known_mistakes": [m.get("say") for m in st.get("mistakes", [])],
                      "tries": int((sess.get("tries") or {}).get(str(i), 0)),
                      "reached": i <= sess.get("step_index", 0)})
    ev = sess.get("events", [])
    pick = lambda kind: [e["text"] for e in ev if e["kind"] == kind]
    return {
        "customer": sess.get("customer_name"), "language": sess.get("language", "en"),
        "product": pack.get("name"), "guide": (guide or {}).get("title"), "steps": steps,
        "retries": pick("retry"), "mistakes_spotted": pick("mistake"), "unclear": pick("unclear"),
        "expert": sess.get("expert"), "tests": sess.get("test_results", []),
        "outcome": _outcome(sess.get("report") or ""),
        "human_called": any(e["kind"] == "human" for e in ev),
        "transcript": [f"{l['role']}: {l['text']}" for l in sess.get("transcript", [])[-40:]],
    }


def _outcome(report: str) -> str:
    m = re.search(r"\*\*Outcome:\*\*\s*(.+)", report)
    return m.group(1).strip() if m else ""


def interesting(facts: dict) -> bool:
    """Skip the Coach (and its tokens) when a call went perfectly: nothing to learn."""
    return bool(facts["retries"] or facts["mistakes_spotted"] or facts["unclear"] or facts["expert"]
                or facts["human_called"] or any(s["tries"] for s in facts["steps"])
                or not (facts.get("outcome") or "").lower().startswith("resolved"))


def review(lessons: list[dict], facts: dict, existing: list[dict], guide: dict | None) -> tuple[list[dict], list[str]]:
    """Pure checks: valid step, valid regex, not a duplicate of a lesson we already have. Returns (kept, why dropped)."""
    steps = (guide or {}).get("steps", [])
    seen = {(l["kind"], l.get("step_index"), _norm(l.get("title", "") + l.get("question", ""))) for l in existing}
    expert = facts.get("expert") or {}
    out, dropped = [], []
    for l in lessons:
        l = dict(l)
        why = ""
        if l["kind"] == "faq" and expert.get("status") == "answered":
            l["question"] = l.get("question") or expert.get("question", "")
            l["proposal"] = l.get("proposal") or expert.get("answer", "")
        if l["kind"] in ("hint", "mistake") and (l.get("step_index") is None or not (0 <= l["step_index"] < len(steps))):
            why = "it names a step that doesn't exist"
        elif l["kind"] == "hint" and len((l.get("proposal") or "").strip()) < 8:
            why = "the hint is empty"
        elif l["kind"] == "mistake" and not _valid_mistake(l):
            why = "the mistake pattern is not a safe regex"
        elif l["kind"] == "faq" and not (l.get("question") and l.get("proposal")):
            why = "the FAQ has no question or answer"
        elif l["kind"] == "product_note" and len((l.get("proposal") or "").strip()) < 8:
            why = "the product note is empty"
        key = (l["kind"], l.get("step_index"), _norm(l.get("title", "") + l.get("question", "")))
        if not why and key in seen:
            why = "we already know it"
        if why:
            dropped.append(f"'{l.get('title', l['kind'])}': {why}")
            continue
        seen.add(key)
        out.append(l)
    return out, dropped


def _valid_mistake(l: dict) -> bool:
    try:
        return bool(l.get("pattern")) and bool(l.get("say")) and re.search(l["pattern"], "", re.I) is None
    except re.error:
        return False


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())[:80]


def customer_key(sess: dict) -> str:
    """One memory per person in an account (several people can share one company account)."""
    return f"{sess['pack_id']}:{sess.get('account_id') or '-'}:{_norm(sess.get('customer_name') or 'customer')}"


COACH_SYSTEM = """You review a finished support call between a voice AI and a non-technical customer, and decide
what the AI should learn so the NEXT customer has an easier time. Be strict: propose a lesson only when this call
clearly shows the need (the customer retried a step, misunderstood, made a mistake, or asked something the AI
couldn't answer). A perfect call has zero lessons.
- hint: a better 'simpler_hint' for a step customers struggle with: where it is and what it looks like, in plain words.
- mistake: a wrong value you saw the customer type, as a regex + a gentle sentence to say.
- faq: a question the AI could not answer, with the answer a human expert gave (only if an expert answered).
- product_note: one durable fact about the product UI learned in the call."""


def build(run: dict):
    async def analyst(state: ReflectState):
        db = get_db()
        sess = await db.sessions.find_one({"_id": state["session_id"]})
        if not sess:
            raise llm.AgentError("session not found")
        guide = await db.guides.find_one({"_id": sess.get("guide_id")}) if sess.get("guide_id") else None
        pack = await db.packs.find_one({"_id": sess["pack_id"]}) or {}
        facts = gather_facts(sess, guide, pack)
        stuck = sum(s["tries"] for s in facts["steps"])
        return {"facts": facts, "_detail": f"{stuck} retries, {len(facts['mistakes_spotted'])} mistakes spotted, "
                                           f"expert asked: {'yes' if facts['expert'] else 'no'}"}

    async def coach(state: ReflectState):
        f = state["facts"]
        text = "Facts about the call:\n" + "\n".join(f"{k}: {v}" for k, v in f.items() if k != "transcript") + \
               "\n\nTranscript (last lines):\n" + "\n".join(f["transcript"])
        r = await llm.ask(Reflection, COACH_SYSTEM, text, run=run, effort="low", max_tokens=3000)
        return {"reflection": r.model_dump(), "lessons": [l.model_dump() for l in r.lessons],
                "_detail": f"{len(r.lessons)} lesson(s): {r.summary}"}

    async def reviewer(state: ReflectState):
        db = get_db()
        sess = await db.sessions.find_one({"_id": state["session_id"]})
        guide = await db.guides.find_one({"_id": sess.get("guide_id")}) if sess.get("guide_id") else None
        existing = await db.lessons.find({"pack_id": sess["pack_id"]}).to_list(1000)
        kept, dropped = review(state.get("lessons") or [], state["facts"], existing, guide)
        return {"lessons": kept, "_detail": f"kept {len(kept)}" + (f"; dropped {'; '.join(dropped)}" if dropped else "")}

    async def librarian(state: ReflectState):
        db = get_db()
        sess = await db.sessions.find_one({"_id": state["session_id"]})
        saved = []
        expert_answered = (sess.get("expert") or {}).get("status") == "answered"
        for l in state.get("lessons") or []:
            doc = {"_id": secrets.token_hex(5), "pack_id": sess["pack_id"], "guide_id": sess.get("guide_id"),
                   "session_id": sess["_id"], "status": "pending", "created_at": time.time(), **l}
            await db.lessons.insert_one(doc)
            if l["kind"] == "faq" and expert_answered:
                await apply_lesson(doc["_id"], by="auto: answered by a human expert")
                doc["status"] = "applied"
            saved.append(doc)
        auto = sum(1 for d in saved if d["status"] == "applied")
        return {"saved": saved, "_detail": f"{len(saved)} saved" + (f", {auto} added to the knowledge base" if auto else "")
                                            + (", waiting for approval" if len(saved) > auto else "")}

    async def memory(state: ReflectState):
        db = get_db()
        sess = await db.sessions.find_one({"_id": state["session_id"]})
        f = state.get("facts") or {}
        note = (state.get("reflection") or {}).get("customer_note", "")
        entry = {"session_id": sess["_id"], "ts": time.time(), "topic": f.get("guide") or "General help",
                 "outcome": f.get("outcome") or "", "note": note, "language": sess.get("language", "en")}
        await db.customers.update_one(
            {"_id": customer_key(sess)},
            {"$set": {"pack_id": sess["pack_id"], "name": sess.get("customer_name"), "account_id": sess.get("account_id"),
                      "language": sess.get("language", "en"), "last_seen": time.time()},
             "$push": {"history": {"$each": [entry], "$slice": -10}}},
            upsert=True)
        return {"_detail": f"Remembered {sess.get('customer_name')}" + (f": {note}" if note else "")}

    async def case(state: ReflectState):
        f = state["facts"]
        if not (f.get("outcome") or "").lower().startswith("resolved"):
            return {"_detail": "Not resolved, so there's no solution to store"}
        db = get_db()
        sess = await db.sessions.find_one({"_id": state["session_id"]})
        text = ("Facts:\n" + "\n".join(f"{k}: {v}" for k, v in f.items() if k != "transcript")
                + f"\nInvestigation: {sess.get('investigation') or '-'}\n\nTranscript:\n" + "\n".join(f["transcript"]))
        c = await llm.ask(Case, CASE_SYSTEM, text, run=run, effort="low", max_tokens=1200)
        from . import cases  # local import: keeps the graph module light
        await cases.add(sess["pack_id"], c.model_dump(), sess["_id"], sess.get("guide_id"))
        return {"_detail": f"Saved: {c.root_cause}"}

    def after_analyst(state: ReflectState) -> str:
        if not llm.enabled():
            return "memory"
        return "coach" if interesting(state["facts"]) else "case"

    g = StateGraph(ReflectState)
    for nid, fn in [("analyst", analyst), ("coach", coach), ("reviewer", reviewer), ("librarian", librarian),
                    ("case", case), ("memory", memory)]:
        g.add_node(nid, progress.instrument(run, nid, fn))
    g.add_edge(START, "analyst")
    g.add_conditional_edges("analyst", after_analyst, {"coach": "coach", "case": "case", "memory": "memory"})
    g.add_edge("coach", "reviewer")
    g.add_edge("reviewer", "librarian")
    g.add_edge("librarian", "case")
    g.add_edge("case", "memory")
    g.add_edge("memory", END)
    return g.compile()


async def run_reflection(session_id: str) -> dict:
    db = get_db()
    if await db.agent_runs.find_one({"graph": "reflect", "session_id": session_id}):
        return {"already": True}
    sess = await db.sessions.find_one({"_id": session_id})
    run = await progress.start_run("reflect", session_id, NODES, subject=(sess or {}).get("customer_name", ""))
    try:
        out = await build(run).ainvoke({"session_id": session_id})
    except Exception as e:
        log.exception("reflection failed")
        await progress.finish(run, "failed", {"error": str(e)[:300]})
        return {"error": str(e)}
    for n in NODES:   # nodes the graph skipped (a perfect call skips the Coach)
        cur = (await db.agent_runs.find_one({"_id": run["_id"]}))["nodes"][n["id"]]
        if cur["status"] == "waiting":
            await progress.node(run, n["id"], "skipped", "Nothing to learn: the call went smoothly")
    await progress.finish(run, "done", {"lessons": len(out.get("saved") or [])})
    return {"lessons": len(out.get("saved") or [])}


# ---------------- applying a lesson (admin approval, or automatic for expert answers) ----------------

async def apply_lesson(lesson_id: str, by: str = "admin") -> dict:
    db = get_db()
    l = await db.lessons.find_one({"_id": lesson_id})
    if not l:
        return {"error": "lesson not found"}
    if l["status"] == "applied":
        return {"already": True}
    guide = await db.guides.find_one({"_id": l.get("guide_id")}) if l.get("guide_id") else None
    i = l.get("step_index")
    if l["kind"] == "hint":
        if not guide or i is None or i >= len(guide["steps"]):
            return {"error": "the guide or step no longer exists"}
        await db.guides.update_one({"_id": guide["_id"]}, {"$set": {f"steps.{i}.simpler_hint": l["proposal"]}})
    elif l["kind"] == "mistake":
        if not guide or i is None or i >= len(guide["steps"]):
            return {"error": "the guide or step no longer exists"}
        await db.guides.update_one({"_id": guide["_id"]},
                                   {"$push": {f"steps.{i}.mistakes": {"pattern": l["pattern"], "say": l["say"]}}})
    elif l["kind"] == "faq":
        await docs.add_document(l["pack_id"], f"Learned from a call: {l['question'][:80]}",
                                f"Question: {l['question']}\n\nAnswer: {l['proposal']}")
    elif l["kind"] == "product_note":
        pack = await db.packs.find_one({"_id": l["pack_id"]}) or {}
        ctx = (pack.get("context") or "").rstrip()
        await db.packs.update_one({"_id": l["pack_id"]},
                                  {"$set": {"context": f"{ctx}\nLearned: {l['proposal']}".strip()}})
    await db.lessons.update_one({"_id": lesson_id}, {"$set": {"status": "applied", "applied_by": by,
                                                              "applied_at": time.time()}})
    return {"applied": True}


async def remembered(sess: dict) -> dict | None:
    return await get_db().customers.find_one({"_id": customer_key(sess)})
