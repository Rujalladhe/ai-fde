"""Jira Cloud REST v3: create an issue, assign it, attach a screenshot."""
import httpx

from ..config import get_settings
from .common import not_connected


def _adf(text: str) -> dict:
    paras = [p for p in text.split("\n") if p.strip()]
    return {"type": "doc", "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paras]}


async def create_issue(summary: str, description: str, assignee_email: str = "",
                       screenshot: bytes | None = None) -> dict:
    s = get_settings()
    payload = {"summary": summary, "description": description, "assignee": assignee_email or s.jira_assignee_email}
    if not s.integrations()["jira"]:
        return not_connected("jira", payload)
    base = s.jira_base_url.rstrip("/")
    auth = (s.jira_email, s.jira_api_token)
    async with httpx.AsyncClient(timeout=20, auth=auth) as c:
        fields = {
            "project": {"key": s.jira_project_key},
            "summary": summary[:250],
            "description": _adf(description),
            "issuetype": {"name": "Task"},
        }
        email = assignee_email or s.jira_assignee_email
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
