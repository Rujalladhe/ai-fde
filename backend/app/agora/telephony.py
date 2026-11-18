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
    if s.agora_platform_auth == "token" and s.agora_app_certificate:
        from .token import build_convoai_token   # Agora's recommended login: a token with the ConvoAI service
        return {"Authorization": f'agora token="{build_convoai_token()}"'}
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
    data = (await _req("GET", "/numbers")).get("data", [])
    return data.get("list", []) if isinstance(data, dict) else data   # live API nests the list: data.list


async def import_number(number: str, hostname: str, transport: str, username: str, password: str) -> dict:
    return await _req("POST", "/numbers", {
        "number": number,
        "description": "ImplementAI escalation line (outbound calls to the specialist)",
        "sip_trunk": {"name": "twilio-implementai", "hostname": hostname, "transport": transport,
                      "auth": {"username": username, "password": password}},
    })


def call_body(to: str, greeting: str, instructions: str, tool_base: str, tool_secret: str, ask_mode: bool = False) -> dict:
    """Agora runs Claude itself (approved Anthropic endpoint; Agora rejects custom LLM URLs in this API) and
    speaks with Murf Falcon. The specialist's answer reaches us through the agent's tools (Agora calls tool_base)."""
    s = get_settings()

    def tool(name: str, desc: str, props: dict) -> dict:
        return {"type": "function", "name": name, "description": desc,
                "parameters": {"type": "object", "properties": props, "required": []},
                "execution": {"mode": "sync"},
                "server": {"method": "POST", "url": f"{tool_base}/{name}", "body": {"secret": tool_secret},
                           "timeout_ms": 8000}}

    return {
        "agent": {
            "instructions": instructions,
            "greeting": {"mode": "text", "on": "first_join", "delay_ms": 600, "text": greeting},
            "pipeline": {
                "mode": "cascaded",
                # Verified live 2026-11-18: vendor "anthropic", model at llm.model, max_tokens in params.
                "llm": {"credential": {"mode": "byok", "fields": {"api_key": s.anthropic_api_key}},
                        "vendor": s.phone_llm_vendor, "style": "anthropic", "model": s.claude_model,
                        "params": {"max_tokens": 300},
                        "max_history": 12,
                        "failure_message": "Sorry, I didn't catch that. Can you join the call?",
                        "tools": ([
                            tool("answer", "Call this as soon as the expert gives the answer to the customer's question.",
                                 {"answer": {"type": "string", "description": "The expert's answer, in plain words."}}),
                            tool("noanswer", "Call this when the expert doesn't know or can't answer now.",
                                 {"note": {"type": "string", "description": "What they said."}}),
                        ] if ask_mode else []) + [
                            tool("confirmjoining", "Call this when the specialist agrees to join the live customer call.",
                                 {"eta_minutes": {"type": "integer", "description": "Minutes until they join, if they said."}}),
                            tool("cannotjoin", "Call this when the specialist says they can't join the live call now.",
                                 {"note": {"type": "string", "description": "What they said, e.g. when they can follow up."}}),
                        ]},
                # Murf Falcon voice, same as in the meeting
                "tts": {"credential": {"mode": "byok", "fields": {"api_key": s.murf_api_key}},
                        "vendor": "murf",
                        "params": {"voiceId": s.murf_voice_id, "model": "FALCON", "locale": "en-US"}},
            },
        },
        # The Preview runtime rejected call_policy / lifecycle on telephony (InvalidModuleParameter), so they're omitted.
        "transport": {"type": "telephony", "from": s.agora_phone_number_id, "to": to},
    }


async def start_call(idem: str, to: str, greeting: str, instructions: str, tool_base: str, tool_secret: str,
                     ask_mode: bool = False) -> dict:
    """The Agora agent dials `to` and speaks `greeting` when they answer. Returns {agent_session_id, status}."""
    return await _req("POST", "/sessions/ephemeral",
                      call_body(to, greeting, instructions, tool_base, tool_secret, ask_mode), idem=idem)


async def get_session(agent_session_id: str) -> dict:
    return await _req("GET", f"/sessions/{agent_session_id}")


async def stop_session(agent_session_id: str) -> dict:
    return await _req("POST", f"/sessions/{agent_session_id}/stop")
