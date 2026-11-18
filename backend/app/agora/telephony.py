"""Agora Conversational AI Platform API (Preview): the AGORA agent places the phone call.

Docs (read 2026-11-18): docs.agora.io/en/api-reference/api-ref/conversational-ai/platform
- POST /numbers               import a carrier number (SIP trunk: hostname, transport, auth)
- POST /sessions/ephemeral    start an agent session; transport.type="telephony" makes it dial `to`
- GET  /sessions/{id}         session status;  POST /sessions/{id}/stop
Telephony-only requests use Basic auth (Customer ID + Customer Secret), per Agora's auth guide.
Twilio is only the carrier (Elastic SIP Trunk); it does not place the call.
"""
import base64
import logging

import httpx

from ..config import get_settings

log = logging.getLogger("agora.telephony")
BASE = "https://preview.ai.agora.io/conversational-ai/v1/projects/{app_id}"


class TelephonyError(RuntimeError):
    pass


def _headers() -> dict:
    s = get_settings()
    if not (s.agora_customer_id and s.agora_customer_secret):
        raise TelephonyError("Agora Customer ID / Customer Secret are not set (Agora Console > RESTful API Keys).")
    raw = f"{s.agora_customer_id}:{s.agora_customer_secret}".encode()
    return {"Authorization": "Basic " + base64.b64encode(raw).decode()}


async def _req(method: str, path: str, body: dict | None = None, idem: str | None = None) -> dict:
    s = get_settings()
    headers = _headers()
    if idem:
        headers["Idempotency-Key"] = idem
    async with httpx.AsyncClient(timeout=25) as c:
        r = await c.request(method, BASE.format(app_id=s.agora_app_id) + path, json=body, headers=headers)
    if r.status_code >= 400:
        raise TelephonyError(f"Agora {method} {path} -> {r.status_code}: {r.text[:400]}")
    return r.json() if r.content else {}


async def list_numbers() -> list[dict]:
    return (await _req("GET", "/numbers")).get("data", [])


async def import_number(number: str, hostname: str, transport: str, username: str, password: str) -> dict:
    return await _req("POST", "/numbers", {
        "number": number,
        "description": "ImplementAI escalation line (outbound calls to the specialist)",
        "sip_trunk": {"name": "twilio-implementai", "hostname": hostname, "transport": transport,
                      "auth": {"username": username, "password": password}},
    })


def call_body(to: str, greeting: str, instructions: str, llm_url: str, llm_key: str) -> dict:
    s = get_settings()
    return {
        "agent": {
            "instructions": instructions,
            "greeting": {"mode": "text", "on": "first_join", "delay_ms": 600, "text": greeting},
            "pipeline": {
                "mode": "cascaded",
                # Our own brain (Claude) behind an OpenAI-compatible endpoint
                "llm": {"credential": {"mode": "byok", "fields": {"api_key": llm_key}},
                        "vendor": "openai", "style": "openai", "url": llm_url, "model": s.claude_model,
                        "max_history": 12,
                        "failure_message": "Sorry, I didn't catch that. Can you join the call?"},
                # Murf Falcon voice, same as in the meeting
                "tts": {"credential": {"mode": "byok", "fields": {"api_key": s.murf_api_key}},
                        "vendor": "murf",
                        "params": {"voiceId": s.murf_voice_id, "model": "FALCON", "locale": "en-US"}},
            },
        },
        "transport": {
            "type": "telephony",
            "from": s.agora_phone_number_id,
            "to": to,
            "call_policy": {"max_ring_duration_ms": 35000, "max_call_duration_seconds": 180,
                            "max_silence_duration_ms": 20000,
                            "end_call": {"on_user_request": True, "on_voicemail": True}},
        },
        "lifecycle": {"max_duration_ms": 240000},
    }


async def start_call(idem: str, to: str, greeting: str, instructions: str, llm_url: str, llm_key: str) -> dict:
    """The Agora agent dials `to` and speaks `greeting` when they answer. Returns {agent_session_id, status}."""
    return await _req("POST", "/sessions/ephemeral", call_body(to, greeting, instructions, llm_url, llm_key), idem=idem)


async def get_session(agent_session_id: str) -> dict:
    return await _req("GET", f"/sessions/{agent_session_id}")


async def stop_session(agent_session_id: str) -> dict:
    return await _req("POST", f"/sessions/{agent_session_id}/stop")
