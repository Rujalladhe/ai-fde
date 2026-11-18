import base64
import hashlib
import hmac

import httpx

from app.config import get_settings
from app.integrations import phone
from app.session import escalation, state


async def _sess():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    return s["_id"]


async def test_not_connected_is_honest(monkeypatch):
    monkeypatch.setattr(get_settings(), "escalation_phone", "+15550001111")
    sid = await _sess()
    res = await escalation.phone_specialist(sid, "invoices still failing after the fix")
    assert res["not_connected"] and res["would_call"] == "+15550001111"
    assert "within 5 minutes" in res["message"] and "Press 1" in res["message"]


async def test_call_flow_with_fake_twilio(monkeypatch):
    s = get_settings()
    for k, v in {"twilio_account_sid": "AC1", "twilio_auth_token": "tok", "twilio_from_number": "+15550002222",
                 "public_base_url": "https://pub.example", "murf_api_key": "k", "escalation_phone": "+15550001111"}.items():
        monkeypatch.setattr(s, k, v)
    placed = {}

    async def fake_mp3(text):
        return b"ID3" + text.encode()

    async def fake_call(to, twiml):
        placed.update(to=to, twiml=twiml)
        return {"ok": True, "call_sid": "CA1"}

    monkeypatch.setattr(phone, "murf_mp3", fake_mp3)
    monkeypatch.setattr(phone, "place_call", fake_call)
    sid = await _sess()
    res = await escalation.phone_specialist(sid, "test failed after the fix")
    assert res["ok"] and placed["to"] == "+15550001111"
    assert f"https://pub.example/twilio/gather/{sid}/{res['nonce']}" in placed["twiml"]
    assert "<Play>https://pub.example/audio/" in placed["twiml"]

    # Twilio posts the key press back, signed with the auth token
    from app.main import app
    url = f"https://pub.example/twilio/gather/{sid}/{res['nonce']}"
    form = {"Digits": "1", "CallSid": "CA1"}
    sig = base64.b64encode(hmac.new(b"tok", (url + "".join(k + form[k] for k in sorted(form))).encode(),
                                    hashlib.sha1).digest()).decode()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        bad = await client.post(f"/twilio/gather/{sid}/{res['nonce']}", data=form, headers={"x-twilio-signature": "forged"})
        assert bad.status_code == 403
        ok = await client.post(f"/twilio/gather/{sid}/{res['nonce']}", data=form, headers={"x-twilio-signature": sig})
        assert ok.status_code == 200 and "<Play>https://pub.example/audio/" in ok.text
        audio_id = ok.text.split("/audio/")[1].split(".mp3")[0]
        assert (await client.get(f"/audio/{audio_id}.mp3")).content.startswith(b"ID3")
    sess = await state.get_session(sid)
    assert "just picked up the phone" in sess["transcript"][-1]["text"]
