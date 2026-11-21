"""Root-cause investigation: before anyone is asked, a LangGraph team looks for the answer (searches in parallel).

  Past cases -> "we solved this before like this" (written by the reflection team after resolved calls)
  Jira       -> past tickets about it: solved? how? (status, resolution, last comments)
  Sentry     -> this account's recent errors
  Grafana    -> this account's recent log lines (Loki)
        \\  all four at once  /
  Analyst    -> (Claude) reads the evidence: cause, fix, how sure, what to tell the customer

If the team finds a confident fix, the AI tells the customer and guides them. If not, the existing escalation
takes over: Slack question -> phone call after a minute -> a human joins (session/escalation.py).
"""
import logging
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from ..db import get_db
from ..integrations import grafana, jira, sentry
from . import cases, llm, progress

log = logging.getLogger("agents.investigate")

NODES = [
    {"id": "cases", "label": "Past cases", "role": "Did we solve this before?", "ai": False},
    {"id": "jira", "label": "Jira", "role": "Past tickets and how they were fixed", "ai": False},
    {"id": "sentry", "label": "Sentry", "role": "This account's recent errors", "ai": False},
    {"id": "grafana", "label": "Grafana logs", "role": "This account's recent log lines", "ai": False},
    {"id": "analyst", "label": "Analyst", "role": "Finds the cause and the fix", "ai": True},
]


class Verdict(BaseModel):
    found: bool = Field(description="True only if the evidence shows the cause AND a fix the customer can do")
    source: str = Field("", description="Where the answer came from, e.g. 'a past case', 'Jira ticket KAN-12', "
                                        "'Sentry', 'the logs'")
    cause: str = Field("", description="The cause in plain words")
    fix_steps: list[str] = Field(default_factory=list, description="Short steps the customer can do on screen")
    confidence: Literal["low", "medium", "high"] = "low"
    say: str = Field("", description="What the AI says to the customer now: 1-2 friendly spoken sentences, mention "
                                     "that we've seen this before when it came from a past case or ticket")
    question_for_expert: str = Field("", description="If not found: ONE short, precise question for the team (max 25 "
                                                     "words), e.g. 'Can Acme use acme.com as the sender, or only "
                                                     "acme-invoices.com?' No preamble, no mention of tools or "
                                                     "integrations.")


class InvState(TypedDict, total=False):
    session_id: str
    problem: str
    pack_id: str
    account: str
    cases: list
    jira: dict
    sentry: dict
    grafana: dict
    verdict: dict


def _n(res: dict, key: str) -> str:
    if res.get("not_connected"):
        return "not connected"
    if not res.get("ok", True):
        return f"error: {res.get('error', '')[:80]}"
    return f"{len(res.get(key) or [])} found"


ANALYST_SYSTEM = """You are a senior support engineer. A voice AI is on a live call with a non-technical customer and
couldn't solve their problem from the help docs. Below is evidence from past solved cases, Jira tickets (with their
last comments), Sentry errors and log lines for this customer's account. Decide the cause and a fix.
- found=true only when the evidence clearly explains THIS customer's problem and gives a fix they can do on screen.
- Prefer fixes that worked before (a past case, or a resolved ticket whose comments say how).
- Never invent facts that aren't in the evidence. If unsure, found=false and write a precise question_for_expert."""


def build(run: dict):
    async def find_cases(st: InvState):
        hits = await cases.search(st["pack_id"], st["problem"])
        return {"cases": hits, "_detail": f"{len(hits)} similar case(s)" if hits else "Nothing similar yet"}

    async def find_jira(st: InvState):
        res = await jira.search_issues(st["problem"], sid=st["session_id"])
        return {"jira": res, "_detail": _n(res, "issues")}

    async def find_sentry(st: InvState):
        res = await sentry.account_errors(st["account"], sid=st["session_id"])
        return {"sentry": res, "_detail": _n(res, "issues")}

    async def find_logs(st: InvState):
        res = await grafana.account_logs(st["account"], sid=st["session_id"])
        return {"grafana": res, "_detail": _n(res, "lines")}

    async def analyst(st: InvState):
        evidence = {"past_cases": st.get("cases") or [], "jira": st.get("jira"), "sentry": st.get("sentry"),
                    "logs": st.get("grafana")}
        if not llm.enabled():
            v = _rule_verdict(st)
        else:
            text = f"Customer's problem: {st['problem']}\nAccount: {st['account']}\n\nEvidence:\n{evidence}"
            v = await llm.ask(Verdict, ANALYST_SYSTEM, text[:30000], run=run, effort="low", max_tokens=2000)
        if v.found and st.get("cases"):
            await cases.used(st["cases"][0]["id"])
        return {"verdict": v.model_dump(),
                "_detail": (f"Found it ({v.confidence}): {v.cause}" if v.found else "No confident answer: ask the team")}

    g = StateGraph(InvState)
    for nid, fn in [("cases", find_cases), ("jira", find_jira), ("sentry", find_sentry), ("grafana", find_logs),
                    ("analyst", analyst)]:
        g.add_node(nid, progress.instrument(run, nid, fn))
    for nid in ("cases", "jira", "sentry", "grafana"):
        g.add_edge(START, nid)
        g.add_edge(nid, "analyst")
    g.add_edge("analyst", END)
    return g.compile()


def _rule_verdict(st: InvState) -> Verdict:
    """Without Claude: a strong past case is the only answer we trust."""
    hits = st.get("cases") or []
    if hits and (hits[0]["score"] >= 3 or (hits[0].get("similarity") or 0) >= 0.5):
        c = hits[0]
        return Verdict(found=True, source="a past case", cause=c["root_cause"] or "", fix_steps=c.get("steps") or [],
                       confidence="medium", say=f"We've seen this before: {c['root_cause']}. {c['fix']}")
    return Verdict(found=False, question_for_expert=st["problem"])


async def run_investigation(session_id: str, problem: str) -> dict:
    db = get_db()
    sess = await db.sessions.find_one({"_id": session_id})
    run = await progress.start_run("investigate", session_id, NODES, subject=problem[:120])
    try:
        out = await build(run).ainvoke({"session_id": session_id, "problem": problem, "pack_id": sess["pack_id"],
                                        "account": sess.get("account_id") or ""})
    except Exception as e:
        log.exception("investigation failed")
        await progress.finish(run, "failed", {"error": str(e)[:300]})
        return {"found": False, "error": str(e)[:300], "question_for_expert": problem}
    v = out["verdict"]
    await progress.finish(run, "done", {"found": v["found"], "source": v.get("source")})
    summary = {"problem": problem, **v, "evidence": {
        "cases": len(out.get("cases") or []),
        "jira": [i["key"] for i in (out.get("jira") or {}).get("issues", [])],
        "sentry": len((out.get("sentry") or {}).get("issues", []) or []),
        "logs": len((out.get("grafana") or {}).get("lines", []) or [])}}
    await db.sessions.update_one({"_id": session_id}, {"$set": {"investigation": summary}})
    return summary
