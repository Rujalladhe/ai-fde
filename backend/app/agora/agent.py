"""Agora Conversational AI REST calls: start (join), stop (leave), speak."""
import base64
import secrets
import logging

import httpx

from .. import i18n
from ..config import get_settings
from .token import AGENT_UID, CUSTOMER_UID, build_token

log = logging.getLogger("agora")
BASE = "https://api.agora.io/api/conversational-ai-agent/v2/projects/{app_id}"


class AgoraError(RuntimeError):
    pass


def _auth_header(channel: str) -> dict:
    s = get_settings()
    if s.agora_customer_id and s.agora_customer_secret:
        raw = f"{s.agora_customer_id}:{s.agora_customer_secret}".encode()
        return {"Authorization": "Basic " + base64.b64encode(raw).decode()}
    # Token auth: an RTC token for the agent's uid in this channel.
    return {"Authorization": f'agora token="{build_token(channel, AGENT_UID)}"'}


def build_join_body(session_id: str, channel: str, llm_secret: str, greeting: str, language: str = "en") -> dict:
    s = get_settings()
    lang = i18n.lang(language)
    return {
        "name": f"implementai-{session_id}-{secrets.token_hex(2)}",   # unique: a language switch re-joins
        "properties": {
            "channel": channel,
            "token": build_token(channel, AGENT_UID),
            "agent_rtc_uid": str(AGENT_UID),
            "remote_rtc_uids": [str(CUSTOMER_UID)],
            "idle_timeout": 120,
            "asr": {"language": lang["asr"], "vendor": "ares", "params": {}},
            "llm": {
                "url": f"{s.public_base_url.rstrip('/')}/llm/{session_id}/chat/completions",
                "api_key": llm_secret,
                "vendor": "custom",
                "style": "openai",
                "system_messages": [{"role": "system", "content": "Server-side prompt is applied."}],
                "params": {"model": s.claude_model},
                "max_history": 20,
                "greeting_message": greeting,
                "failure_message": "Sorry, I had a hiccup. Could you say that again?",
            },
            "tts": {
                "vendor": "murf",
                "params": {
                    "api_key": s.murf_api_key,
                    **i18n.tts_params(language),
                    "model": "FALCON",
                    "sample_rate": 24000,
                },
            },
        },
    }


async def _post(path: str, channel: str, body: dict | None = None) -> dict:
    s = get_settings()
    url = BASE.format(app_id=s.agora_app_id) + path
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(url, json=body or {}, headers=_auth_header(channel))
    if r.status_code >= 400:
        raise AgoraError(f"Agora {path} failed {r.status_code}: {r.text[:500]}")
    return r.json() if r.content else {}


async def start_agent(session_id: str, channel: str, llm_secret: str, greeting: str, language: str = "en") -> str:
    data = await _post("/join", channel, build_join_body(session_id, channel, llm_secret, greeting, language))
    log.info("agent started %s", data)
    return data["agent_id"]


async def stop_agent(agent_id: str, channel: str) -> None:
    await _post(f"/agents/{agent_id}/leave", channel)


async def speak(agent_id: str, channel: str, text: str, interrupt: bool = True) -> None:
    """Make the agent say text by itself (bypasses the LLM)."""
    await _post(
        f"/agents/{agent_id}/speak",
        channel,
        {"text": text, "priority": "INTERRUPT" if interrupt else "APPEND", "interruptable": True},
    )
