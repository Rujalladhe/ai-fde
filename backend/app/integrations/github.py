"""GitHub, read-only: search the product's code and issues so the AI knows where things live in the UI."""
import httpx

from ..config import get_settings
from .common import not_connected

API = "https://api.github.com"


def _headers() -> dict:
    s = get_settings()
    h = {"Accept": "application/vnd.github.text-match+json", "X-GitHub-Api-Version": "2022-11-28"}
    if s.github_token:
        h["Authorization"] = f"Bearer {s.github_token}"
    return h


async def search_code(query: str, repo: str = "") -> dict:
    s = get_settings()
    repo = repo or s.github_repo
    if not s.github_token:
        # GitHub code search requires authentication.
        return not_connected("github", {"code_search": query, "repo": repo})
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{API}/search/code", params={"q": f"{query} repo:{repo}", "per_page": 5}, headers=_headers())
    if r.status_code >= 400:
        return {"ok": False, "error": f"GitHub {r.status_code}: {r.text[:200]}"}
    items = []
    for it in r.json().get("items", []):
        frags = [m.get("fragment", "")[:300] for m in it.get("text_matches", [])][:2]
        items.append({"path": it["path"], "url": it["html_url"], "matches": frags})
    return {"ok": True, "results": items}


async def search_issues(query: str, repo: str = "") -> dict:
    s = get_settings()
    repo = repo or s.github_repo
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{API}/search/issues", params={"q": f"{query} repo:{repo}", "per_page": 5}, headers=_headers())
    if r.status_code >= 400:
        return {"ok": False, "error": f"GitHub {r.status_code}: {r.text[:200]}"}
    return {"ok": True, "results": [{"title": i["title"], "state": i["state"], "url": i["html_url"],
                                     "body": (i.get("body") or "")[:400]} for i in r.json().get("items", [])]}
