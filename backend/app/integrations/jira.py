"""Jira Cloud REST v3: create an issue, assign it, attach a screenshot."""
import httpx

from ..config import get_settings
from . import connections
from .common import not_connected


def _adf(text: str) -> dict:
    paras = [p for p in text.split("\n") if p.strip()]
    return {"type": "doc", "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paras]}


async def create_issue(summary: str, description: str, assignee_email: str = "",
                       screenshot: bytes | None = None, sid: str | None = None) -> dict:
    """sid: the call, so its workspace's own Jira is used when it connected one (connections.config)."""
    s = get_settings()
    cfg = await connections.config("jira", sid)
    if cfg and cfg["source"] == "server":
        assignee_email = assignee_email or s.jira_assignee_email
    payload = {"summary": summary, "description": description, "assignee": assignee_email}
    if not cfg:
        return not_connected("jira", payload)
    base = cfg["base_url"].rstrip("/")
    auth = (cfg["email"], cfg["api_token"])
    async with httpx.AsyncClient(timeout=20, auth=auth) as c:
        fields = {
            "project": {"key": cfg["project_key"]},
            "summary": summary[:250],
            "description": _adf(description),
            "issuetype": {"name": "Task"},
        }
        email = assignee_email
        if email:
            r = await c.get(f"{base}/rest/api/3/user/search", params={"query": email})
            if r.status_code == 200 and r.json():
                fields["assignee"] = {"accountId": r.json()[0]["accountId"]}
        r = await c.post(f"{base}/rest/api/3/issue", json={"fields": fields})
        if r.status_code >= 400:
            return {"ok": False, "error": f"Jira {r.status_code}: {r.text[:300]}"}
        key = r.json()["key"]
        if screenshot:
            await c.post(f"{base}/rest/api/3/issue/{key}/attachments",
                         headers={"X-Atlassian-Token": "no-check"},
                         files={"file": ("screen.jpg", screenshot, "image/jpeg")})
    return {"ok": True, "key": key, "url": f"{base}/browse/{key}"}


def adf_text(node) -> str:
    """Atlassian Document Format -> plain text (comments and descriptions)."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return " ".join(adf_text(n) for n in node)
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return node.get("text", "")
    return " ".join(t for t in (adf_text(c) for c in node.get("content", [])) if t)


def jql_for(text: str, project: str) -> str:
    words = " ".join(w for w in "".join(ch if ch.isalnum() or ch in " .-@" else " " for ch in text).split() if len(w) > 2)[:200]
    return f'project = "{project}" AND text ~ "{words}" ORDER BY updated DESC'


async def search_issues(text: str, limit: int = 5, sid: str | None = None) -> dict:
    """Past tickets about this problem, with status, resolution and the last comments (how it was solved)."""
    cfg = await connections.config("jira", sid)
    jql = jql_for(text, (cfg or {}).get("project_key") or "PROJECT")
    if not cfg:
        return not_connected("jira", {"jql": jql})
    base = cfg["base_url"].rstrip("/")
    async with httpx.AsyncClient(timeout=15, auth=(cfg["email"], cfg["api_token"])) as c:
        r = await c.get(f"{base}/rest/api/3/search/jql", params={
            "jql": jql, "maxResults": limit, "fields": "summary,status,resolution,resolutiondate,comment,description"})
        if r.status_code >= 400:
            return {"ok": False, "error": f"Jira {r.status_code}: {r.text[:200]}", "jql": jql}
        out = []
        for it in r.json().get("issues", []):
            f = it.get("fields", {})
            comments = (f.get("comment") or {}).get("comments", [])
            out.append({
                "key": it["key"], "url": f"{base}/browse/{it['key']}", "summary": f.get("summary"),
                "status": (f.get("status") or {}).get("name"), "resolution": (f.get("resolution") or {}).get("name"),
                "resolved_at": f.get("resolutiondate"),
                "description": adf_text(f.get("description"))[:500],
                "last_comments": [{"by": (cm.get("author") or {}).get("displayName"), "text": adf_text(cm.get("body"))[:500]}
                                  for cm in comments[-3:]],
            })
    return {"ok": True, "jql": jql, "issues": out}
