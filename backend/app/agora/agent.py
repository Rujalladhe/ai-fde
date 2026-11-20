"""Agora Conversational AI REST calls: start (join), stop (leave), speak."""
import base64
import secrets
import logging

import httpx

from .. import i18n
from . import avatar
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


def build_join_body(session_id: str, channel: str, llm_secret: str, greeting: str, language: str = "en",
                    kind: str = "") -> dict:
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
            **({"geofence": {"area": s.agora_geofence.upper()}} if s.agora_geofence else {}),
            "turn_detection": turn_detection(language, kind),
            "interruption": interruption(),
            **speaker_lock(),
            "asr": {"language": i18n.asr_language(language), "vendor": "ares", "params": {}},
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
                    **({"rate": s.murf_rate} if s.murf_rate else {}),     # a little slower: first-time users
                },
            },
        },
    }


def interruption() -> dict:
    """Who may stop the AI mid-line (join.md `interruption`, checked 2026-11-20). Agora's own trigger is any sound on the
    customer's mic for 0.5 s: in call 295c52ef a fan/room noise with no words cut nearly every line (0 to 3 s played of
    1 to 9 s; the text showed, the voice didn't). So by default Agora never cuts it ("append": what the customer says
    meanwhile is answered right after the line) and the meeting page, which tells a voice from noise, asks the server
    to stop the AI when the customer really talks over it (voice.barge_in -> the interrupt API)."""
    if get_settings().agora_cuts_on_sound:
        return {"enable": True, "mode": "start_of_speech"}
    return {"enable": False, "disabled_config": {"strategy": "append"}}


def speaker_lock() -> dict:
    """Agora Selective Attention Locking, "locking" mode (join.md `sal`, checked 2026-11-19): the agent locks onto the
    customer's voice when they first speak clearly and blocks ~95% of other voices and noise. Measured in real calls
    (fake mic: the customer, then a TV + fan + keyboard + coughs while the AI talks): without it the TV cut the AI off
    within 1.2 s and was transcribed and answered as if the customer had said it; with it the TV, fan and keyboard were
    ignored (a loud cough can still stop the AI; session/resume.py carries on). Interrupt delay was ~0.8 s either way."""
    if not get_settings().voice_speaker_lock:
        return {}
    return {"advanced_features": {"enable_sal": True}, "sal": {"sal_mode": "locking"}}


def turn_detection(language: str = "en", kind: str = "") -> dict:
    """Agora join `turn_detection` (docs: api-ref/conversational-ai/join.md, checked 2026-11-18).
    Teach calls wait for a long pause (teach_end_of_speech_ms) before the AI answers, in any language."""
    s = get_settings()
    code = language or "en"
    teach = kind == "teach"
    semantic = code in ("en", "en-IN", "zh") and not teach   # Agora's semantic end-of-speech: English and Chinese only
    return {
        "mode": "default",
        "config": {
            "speech_threshold": s.vad_speech_threshold,
            "start_of_speech": {"mode": "vad", "vad_config": {
                "interrupt_duration_ms": s.interrupt_ms,
                "speaking_interrupt_duration_ms": s.interrupt_while_speaking_ms,
                "prefix_padding_ms": 800}},
            "end_of_speech": ({"mode": "semantic", "semantic_config": {"silence_duration_ms": 320, "max_wait_ms": 3000}}
                              if semantic else
                              {"mode": "vad", "vad_config": {"silence_duration_ms":
                                                    s.teach_end_of_speech_ms if teach else s.end_of_speech_silence_ms}}),
        },
    }


SPEAK_MAX_BYTES = 480       # Agora's speak API rejects text over 512 bytes (Hindi/Arabic: ~3 bytes per letter)


def split_for_speak(text: str, limit: int = SPEAK_MAX_BYTES) -> list[str]:
    """Split at sentence ends (then at commas/spaces) so each piece fits the speak API."""
    import re
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.!?।؟。])\s+", text.strip()):
        while len(sent.encode()) > limit:          # one very long sentence: cut at a space/comma
            cut = sent.encode()[:limit].decode("utf-8", "ignore")
            i = max(cut.rfind(" "), cut.rfind(","), cut.rfind("،"))
            cut = cut[:i] if i > len(cut) // 2 else cut
            parts.append(cut.strip())
            sent = sent[len(cut):].strip()
        joined = f"{cur} {sent}".strip()
        if len(joined.encode()) <= limit:
            cur = joined
        else:
            parts.append(cur)
            cur = sent
    if cur:
        parts.append(cur)
    return [p for p in parts if p]


_http: tuple[object, httpx.AsyncClient] | None = None


def _client() -> httpx.AsyncClient:
    """One kept-alive connection to Agora, so interrupt/speak don't pay for a new TLS handshake each time
    (measured from here: 252-348 ms per call with a new connection, 59-221 ms reused)."""
    global _http
    import asyncio
    loop = asyncio.get_running_loop()
    if _http is None or _http[0] is not loop or _http[1].is_closed:
        _http = (loop, httpx.AsyncClient(timeout=20, limits=httpx.Limits(keepalive_expiry=120)))
    return _http[1]


async def _post(path: str, channel: str, body: dict | None = None) -> dict:
    s = get_settings()
    url = BASE.format(app_id=s.agora_app_id) + path
    r = await _client().post(url, json=body or {}, headers=_auth_header(channel))
    if r.status_code >= 400:
        raise AgoraError(f"Agora {path} failed {r.status_code}: {r.text[:500]}")
    return r.json() if r.content else {}


async def start_agent(session_id: str, channel: str, llm_secret: str, greeting: str, language: str = "en",
                      kind: str = "") -> str:
    body = build_join_body(session_id, channel, llm_secret, greeting, language, kind)
    face = await avatar.join_config(session_id, channel)            # the AI's face, when it's on
    if face:
        try:
            data = await _post("/join", channel, {**body, "properties": {**body["properties"], **face}})
            log.info("agent started with a face %s", data)
            return data["agent_id"]
        except AgoraError as e:                                    # a face problem must never keep the AI out
            log.warning("join with the face failed, joining voice-only: %s", e)
            await avatar.note(session_id, f"Face off: Agora refused it ({str(e)[:160]}); the AI joins voice-only")
    data = await _post("/join", channel, body)
    log.info("agent started %s", data)
    return data["agent_id"]


async def _get(path: str, channel: str) -> dict:
    s = get_settings()
    r = await _client().get(BASE.format(app_id=s.agora_app_id) + path, headers=_auth_header(channel))
    if r.status_code >= 400:
        raise AgoraError(f"Agora {path} failed {r.status_code}: {r.text[:500]}")
    return r.json() if r.content else {}


async def start_pipeline(pipeline_id: str, name: str, channel: str, uid: int, listen_to: list[str],
                         idle_timeout: int = 60) -> dict:
    """Start a PUBLISHED Agent Studio agent in this channel. Agora uses the saved agent as the base and `properties`
    override only where it joins (checked live 2026-11-19: 200 RUNNING in ~1.3 s)."""
    body = {"name": name, "pipeline_id": pipeline_id,
            "properties": {"channel": channel, "token": build_token(channel, uid), "agent_rtc_uid": str(uid),
                           "remote_rtc_uids": listen_to, "idle_timeout": idle_timeout}}
    return await _post("/join", channel, body)


async def query(agent_id: str, channel: str) -> dict:
    return await _get(f"/agents/{agent_id}", channel)


async def history(agent_id: str, channel: str) -> list[dict]:
    """What the agent heard and said so far ([{role, content}], newest last)."""
    data = await _get(f"/agents/{agent_id}/history", channel)
    return [c for c in data.get("contents") or [] if isinstance(c, dict)]


async def stop_agent(agent_id: str, channel: str) -> None:
    await _post(f"/agents/{agent_id}/leave", channel)


async def interrupt(agent_id: str, channel: str) -> None:
    """Stop the agent right now, while it's speaking or thinking (Agora's interrupt API)."""
    await _post(f"/agents/{agent_id}/interrupt", channel)


async def speak(agent_id: str, channel: str, text: str, interrupt: bool = False) -> None:
    """Make the agent say text by itself (bypasses the LLM).

    interrupt=False (default) uses APPEND: wait until the AI finishes its current sentence, so proactive lines never
    cut the AI off mid-sentence. interrupt=True (INTERRUPT) only for replies to something the customer just did.
    """
    for i, piece in enumerate(split_for_speak(text)):
        await _post(
            f"/agents/{agent_id}/speak",
            channel,
            {"text": piece, "priority": "INTERRUPT" if (interrupt and i == 0) else "APPEND", "interruptable": True},
        )


async def turns(agent_id: str, channel: str) -> list[dict]:
    """Agora's own per-turn latency for an agent (kept 7 days, also after it left): e2e and the segments
    algorithm_processing, asr_ttlw, llm_ttft, llm_ftfs, tts_ttfb, transport (ms). Docs: api-ref/conversational-ai/turns."""
    out: list[dict] = []
    for page in range(1, 6):
        r = await _get(f"/agents/{agent_id}/turns?page_index={page}&page_size=50", channel)
        out += r.get("turns") or []
        if (r.get("pagination") or {}).get("is_last_page", True):
            break
    return out


async def agents_in(channel: str, since: int) -> list[str]:
    """Agent ids that ran in a channel (also stopped ones) since a Unix time, newest first."""
    r = await _get(f"/agents?channel={channel}&state=4&from_time={since}&limit=50", channel)
    return [a["agent_id"] for a in ((r.get("data") or {}).get("list") or []) if a.get("agent_id")]
