"""Agent runs: each graph run is a document, and every node start/finish is pushed live to the browser.

The browser draws the graph and lights up the node that is working, so people can watch the agents think.
"""
import secrets
import time

from ..db import get_db
from ..ws import hub


async def start_run(graph: str, session_id: str, nodes: list[dict], subject: str = "") -> dict:
    run = {"_id": secrets.token_hex(5), "graph": graph, "session_id": session_id, "subject": subject,
           "status": "running", "nodes": {n["id"]: {"status": "waiting", "detail": ""} for n in nodes},
           "layout": nodes, "log": [], "usage": {}, "started_at": time.time(), "finished_at": None}
    await get_db().agent_runs.insert_one(run)
    await _push(run["_id"])
    return run


async def node(run: dict, node_id: str, status: str, detail: str = "") -> None:
    """status: working | done | failed | skipped."""
    entry = {"ts": time.time(), "node": node_id, "status": status, "detail": detail}
    await get_db().agent_runs.update_one({"_id": run["_id"]}, {
        "$set": {f"nodes.{node_id}": {"status": status, "detail": detail}}, "$push": {"log": entry}})
    await _push(run["_id"])


async def finish(run: dict, status: str = "done", result: dict | None = None) -> None:
    await get_db().agent_runs.update_one({"_id": run["_id"]}, {
        "$set": {"status": status, "finished_at": time.time(), "result": result or {}}})
    await _push(run["_id"])


async def _push(run_id: str) -> None:
    run = await get_db().agent_runs.find_one({"_id": run_id})
    if run:
        await hub.publish(run["session_id"], "agent_run", run)


def instrument(run: dict, node_id: str, fn):
    """Wrap a LangGraph node so its progress is shown live, and an error marks it failed instead of crashing."""
    async def wrapped(state):
        await node(run, node_id, "working")
        try:
            out = await fn(state)
        except Exception as e:
            await node(run, node_id, "failed", str(e)[:300])
            raise
        await node(run, node_id, "done", (out or {}).pop("_detail", "") if isinstance(out, dict) else "")
        return out
    return wrapped
