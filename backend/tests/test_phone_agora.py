import json

import httpx

from app.agora import telephony
from app.config import get_settings
from app.session import escalation, state


async def _sess():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    return s["_id"]


def test_call_body_is_an_agora_telephony_session(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "agora_phone_number_id", "3f6c2a9e-8d1b-4e7a-9c55-0b2f7d1e4a10")
    monkeypatch.setattr(s, "anthropic_api_key", "ak")
    body = telephony.call_body("+919812345678", "Hi Rujal", "be brief", "https://pub.example/llm/x/phone/tool", "k")
    assert body["transport"]["type"] == "telephony" and body["transport"]["to"] == "+919812345678"
    assert body["transport"]["from"] == "3f6c2a9e-8d1b-4e7a-9c55-0b2f7d1e4a10"
    assert body["agent"]["pipeline"]["tts"]["vendor"] == "murf"
    assert body["agent"]["pipeline"]["tts"]["params"]["model"] == "FALCON"
    llm = body["agent"]["pipeline"]["llm"]
    assert llm["style"] == "anthropic" and llm["vendor"] == "anthropic" and llm["model"] == s.claude_model
    assert llm["credential"] == {"mode": "byok", "fields": {"api_key": "ak"}}
    assert [t["server"]["url"] for t in llm["tools"]] == ["https://pub.example/llm/x/phone/tool/confirmjoining",
                                                          "https://pub.example/llm/x/phone/tool/cannotjoin"]
    assert all(t["server"]["body"] == {"secret": "k"} for t in llm["tools"])
    assert body["agent"]["greeting"]["text"] == "Hi Rujal"


async def test_not_connected_is_honest(monkeypatch):
    monkeypatch.setattr(get_settings(), "escalation_phone", "+919812345678")
    sid = await _sess()
    res = await escalation.phone_specialist(sid, "invoices still failing after the fix")
    assert res["not_connected"] and res["would_call"] == "+919812345678"
    assert "within 5 minutes" in res["greeting"] and "secret" not in res


async def test_agora_places_the_call_and_specialist_answers(monkeypatch):
    s = get_settings()
    for k, v in {"agora_customer_id": "cid", "agora_customer_secret": "csec", "public_base_url": "https://pub.example",
                 "agora_phone_number_id": "3f6c2a9e-8d1b-4e7a-9c55-0b2f7d1e4a10", "murf_api_key": "m",
                 "escalation_phone": "+919812345678"}.items():
        monkeypatch.setattr(s, k, v)
    sent = {}

    async def fake_start_call(idem, to, greeting, instructions, tool_base, tool_secret):
        sent.update(to=to, tool_base=tool_base, secret=tool_secret, greeting=greeting)
        return {"agent_session_id": "a" * 32, "status": "RUNNING"}

    monkeypatch.setattr(telephony, "start_call", fake_start_call)
    sid = await _sess()
    res = await escalation.phone_specialist(sid, "test failed after the fix")
    assert res["ok"] and res["agent_session_id"] == "a" * 32 and sent["to"] == "+919812345678"
    assert sent["tool_base"] == f"https://pub.example/llm/{sid}/phone/tool"

    # The specialist says yes: Claude (run by Agora) calls our confirmjoining tool
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        bad = await client.post(f"/llm/{sid}/phone/tool/confirmjoining", json={"secret": "nope", "eta_minutes": 2})
        assert bad.status_code == 401
        ok = await client.post(f"/llm/{sid}/phone/tool/confirmjoining", json={"secret": sent["secret"], "eta_minutes": 2})
        assert ok.status_code == 200 and "joining" in ok.json()["result"]
    sess = await state.get_session(sid)
    assert "joining in about 2 minutes" in sess["transcript"][-1]["text"]   # the customer was told
