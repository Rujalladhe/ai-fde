"""Slack Web API: post a message, read thread replies."""
import httpx

from ..config import get_settings
from .common import not_connected

API = "https://slack.com/api"


async def post(text: str, thread_ts: str | None = None) -> dict:
    s = get_settings()
    if not s.integrations()["slack"]:
        return not_connected("slack", {"text": text})
    body = {"channel": s.slack_channel_id, "text": text, "unfurl_links": False}
    if thread_ts:
        body["thread_ts"] = thread_ts
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"{API}/chat.postMessage", json=body,
                         headers={"Authorization": f"Bearer {s.slack_bot_token}"})
    data = r.json()
    if not data.get("ok"):
        return {"ok": False, "error": data.get("error", "unknown")}
    return {"ok": True, "ts": data["ts"], "channel": data["channel"]}


async def replies(ts: str) -> list[str]:
    """Human replies in the thread (excluding the bot's own first message)."""
    s = get_settings()
    if not s.integrations()["slack"]:
        return []
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{API}/conversations.replies", params={"channel": s.slack_channel_id, "ts": ts},
                        headers={"Authorization": f"Bearer {s.slack_bot_token}"})
    data = r.json()
    if not data.get("ok"):
        return []
    return [m.get("text", "") for m in data.get("messages", [])[1:] if not m.get("bot_id")]
