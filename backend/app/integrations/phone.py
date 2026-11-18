"""Phone escalation: the AI rings the specialist. Voice = Murf Falcon (same voice as in the meeting),
carrier = Twilio Programmable Voice (the free trial can call your own verified number).

Flow: Murf renders the message to MP3 -> served at PUBLIC_BASE_URL/audio/<id>.mp3 -> Twilio places the call and
<Play>s it inside a <Gather> -> the key the specialist presses comes back to /twilio/gather/<sid>/<nonce>.
"""
import base64
import hashlib
import hmac
import secrets
import time
from xml.sax.saxutils import escape

import httpx
from bson import Binary

from ..config import get_settings
from ..db import get_db
from .common import not_connected

MURF_STREAM = "https://global.api.murf.ai/v1/speech/stream"
TWILIO_CALLS = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"


async def murf_mp3(text: str) -> bytes:
    """Render text with Murf Falcon (same voice as the meeting agent)."""
    s = get_settings()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(MURF_STREAM, headers={"api-key": s.murf_api_key}, json={
            "voiceId": s.murf_voice_id, "text": text, "model": "FALCON", "format": "MP3",
            "sampleRate": 24000, "locale": "en-US"})
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("audio"):
        raise RuntimeError(f"Murf {r.status_code}: {r.text[:200]}")
    return r.content


async def store_audio(data: bytes) -> str:
    """Keep the MP3 so Twilio can fetch it; returns its public URL (unguessable id)."""
    aid = secrets.token_urlsafe(16)
    await get_db().audio.insert_one({"_id": aid, "data": Binary(data), "created_at": time.time()})
    return f"{get_settings().public_base_url.rstrip('/')}/audio/{aid}.mp3"


def twiml_call(message_url: str, after_url: str, gather_action: str) -> str:
    return ("<Response>"
            f'<Gather numDigits="1" timeout="8" action="{escape(gather_action)}" method="POST">'
            f"<Play>{escape(message_url)}</Play></Gather>"
            f"<Play>{escape(after_url)}</Play>"
            "</Response>")


def twiml_play(url: str) -> str:
    return f"<Response><Play>{escape(url)}</Play></Response>"


def valid_signature(url: str, params: dict, signature: str) -> bool:
    """Twilio request signing: base64(HMAC-SHA1(auth_token, url + sorted key/value pairs))."""
    token = get_settings().twilio_auth_token
    data = url + "".join(k + params[k] for k in sorted(params))
    expected = base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(expected, signature or "")


async def place_call(to: str, twiml: str) -> dict:
    s = get_settings()
    payload = {"to": to, "from": s.twilio_from_number}
    if not get_settings().integrations()["phone"]:
        return not_connected("phone", payload)
    async with httpx.AsyncClient(timeout=20, auth=(s.twilio_account_sid, s.twilio_auth_token)) as c:
        r = await c.post(TWILIO_CALLS.format(sid=s.twilio_account_sid),
                         data={"To": to, "From": s.twilio_from_number, "Twiml": twiml})
    if r.status_code >= 400:
        try:
            msg = r.json().get("message", r.text)
        except ValueError:
            msg = r.text
        return {"ok": False, "error": f"Twilio {r.status_code}: {str(msg)[:300]}"}
    return {"ok": True, "call_sid": r.json().get("sid")}
