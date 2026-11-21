"""Microsoft Teams via a Workflows incoming webhook (send only, adaptive card)."""
import httpx

from . import connections
from .common import not_connected


async def post(title: str, text: str, link: str = "", sid: str | None = None) -> dict:
    """sid: the call, so its workspace's own Teams channel is used when it connected one (connections.config)."""
    cfg = await connections.config("teams", sid)
    if not cfg:
        return not_connected("teams", {"title": title, "text": text, "link": link})
    body = [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True},
            {"type": "TextBlock", "text": text, "wrap": True}]
    actions = [{"type": "Action.OpenUrl", "title": "Answer", "url": link}] if link else []
    card = {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                    "version": "1.4", "body": body, "actions": actions}}]}
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(cfg["webhook_url"], json=card)
    if r.status_code >= 400:
        return {"ok": False, "error": f"Teams {r.status_code}: {r.text[:200]}"}
    return {"ok": True}
