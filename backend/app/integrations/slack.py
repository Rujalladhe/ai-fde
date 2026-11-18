"""Slack Web API: post a message, read thread replies."""
import re

import httpx

from ..config import get_settings
from .common import not_connected

API = "https://slack.com/api"


def plain(text: str) -> str:
    """Slack markup -> what a person typed: <http://gmail.com|gmail.com> -> gmail.com, <@U123> -> '', &amp; -> &."""
    text = re.sub(r"<(?:https?://|mailto:)[^|>]*\|([^>]*)>", r"\1", text or "")
    text = re.sub(r"<(?:https?://|mailto:)([^>]*)>", r"\1", text)
    text = re.sub(r"<[@#!][^>]*>", "", text)
    return re.sub(r"\s+", " ", text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")).strip()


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
    return [plain(m.get("text", "")) for m in data.get("messages", [])[1:] if not m.get("bot_id")]


async def answers_after(ts: str) -> list[str]:
    """The expert's answer to the question posted at ts: replies in its thread, or (people often just type in the
    channel) top-level human messages posted after it."""
    found = await replies(ts)
    if found:
        return found
    s = get_settings()
    if not s.integrations()["slack"]:
        return []
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(f"{API}/conversations.history", params={"channel": s.slack_channel_id, "oldest": ts, "limit": 20},
                        headers={"Authorization": f"Bearer {s.slack_bot_token}"})
    data = r.json()
    if not data.get("ok"):
        return []
    msgs = [m for m in data.get("messages", []) if not m.get("bot_id") and not m.get("subtype")
            and m.get("ts") != ts and m.get("thread_ts") in (None, m.get("ts"))]
    return [plain(m.get("text", "")) for m in sorted(msgs, key=lambda m: float(m["ts"]))]
