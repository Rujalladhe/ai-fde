"""The AI's face (Protoface realtime avatar via Agora's generic avatar): on only with a key and credits, never breaks a call."""
from app.agora import agent as agora
from app.agora import avatar
from app.agora.token import AGENT_UID, AVATAR_UID
from app.config import get_settings
from app.db import get_db
from app.session import state


async def _events(sid):
    return [e["text"] for e in (await get_db().sessions.find_one({"_id": sid})).get("events", [])]


async def test_no_key_means_voice_only(monkeypatch):
    monkeypatch.setattr(get_settings(), "protoface_api_key", "")
    called = []
    monkeypatch.setattr(avatar, "quota", lambda: called.append(1))
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    assert await avatar.join_config(s["_id"], "ch1") == {}
    assert not called                                   # Protoface isn't even asked


async def test_face_joins_as_its_own_user_in_our_channel(monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "protoface_api_key", "sk_test_x")
    monkeypatch.setattr(st, "agora_app_id", "a" * 32)          # the token builder wants a real-looking id
    monkeypatch.setattr(st, "agora_app_certificate", "0" * 32)

    async def ok():
        return {"can_start_session": True, "balance_credits": 44, "plan_key": "free"}
    monkeypatch.setattr(avatar, "quota", ok)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    cfg = (await avatar.join_config(s["_id"], "room-7"))["avatar"]
    p = cfg["params"]
    assert cfg["enable"] is True and cfg["vendor"] == "generic"
    assert p["api_base_url"] == "https://api.protoface.com/v1/agora" and p["avatar_id"] == "av_stock_001"
    assert p["agora_uid"] == str(AVATAR_UID) != str(AGENT_UID)
    assert p["agora_channel"] == "room-7" and p["agora_appid"] == "a" * 32 and p["agora_token"]
    ev = await _events(s["_id"])
    assert any("Face on" in e and "44 credits" in e and "2 minutes" in e for e in ev)


async def test_no_credits_or_protoface_down_means_voice_only(monkeypatch):
    monkeypatch.setattr(get_settings(), "protoface_api_key", "sk_test_x")
    s = await state.create_session("invoiceflow", "Dana", None, "acme")

    async def broke():
        return {"can_start_session": False, "balance_credits": 2, "plan_key": "free"}
    monkeypatch.setattr(avatar, "quota", broke)
    assert await avatar.join_config(s["_id"], "c") == {}

    async def down():
        return None
    monkeypatch.setattr(avatar, "quota", down)
    assert await avatar.join_config(s["_id"], "c") == {}
    ev = await _events(s["_id"])
    assert any("no credits left" in e for e in ev) and any("didn't answer" in e for e in ev)


async def test_avatar_switch_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "protoface_api_key", "sk_test_x")
    monkeypatch.setattr(get_settings(), "avatar_enabled", False)
    assert not avatar.enabled()
    assert get_settings().integrations()["protoface"] is False


async def test_join_request_carries_the_face(monkeypatch):
    monkeypatch.setattr(get_settings(), "protoface_api_key", "sk_test_x")

    async def ok():
        return {"can_start_session": True, "balance_credits": 500, "plan_key": "starter"}
    monkeypatch.setattr(avatar, "quota", ok)
    sent = {}

    async def fake_post(path, channel, body=None):
        sent.update(body)
        return {"agent_id": "a1"}
    monkeypatch.setattr(agora, "_post", fake_post)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    assert await agora.start_agent(s["_id"], "c9", "secret", "Hi", "en") == "a1"
    props = sent["properties"]
    assert props["avatar"]["params"]["agora_channel"] == "c9"
    assert props["tts"]["vendor"] == "murf" and props["agent_rtc_uid"] == str(AGENT_UID)   # the voice is unchanged
    assert not any("2 minutes" in e for e in await _events(s["_id"]))                        # paid plan: no limit note


async def test_face_ended_ai_carries_on_voice_only(monkeypatch):
    monkeypatch.setattr(get_settings(), "protoface_api_key", "sk_test_x")
    calls = []

    async def fake_query(agent_id, channel):
        return {"status": "RUNNING"}

    async def fake_stop(agent_id, channel):
        calls.append(("stop", agent_id))

    async def fake_post(path, channel, body=None):
        calls.append(("join", "avatar" in body["properties"]))
        return {"agent_id": "a2"}

    async def ok():
        return {"can_start_session": True, "balance_credits": 30, "plan_key": "free"}
    monkeypatch.setattr(agora, "query", fake_query)
    monkeypatch.setattr(agora, "stop_agent", fake_stop)
    monkeypatch.setattr(agora, "_post", fake_post)
    monkeypatch.setattr(avatar, "quota", ok)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    await state.update(s["_id"], {"agent_id": "a1"})
    assert (await avatar.face_ended(s["_id"]))["ok"]
    assert calls == [("stop", "a1"), ("join", False)]            # re-joined WITHOUT the face (credits left or not)
    sess = await state.get_session(s["_id"])
    assert sess["agent_id"] == "a2" and sess["face_off"]
    assert "video dropped" in sess["transcript"][-1]["text"]
    assert (await avatar.face_ended(s["_id"]))["skipped"]        # only once per call


async def test_face_leaving_with_the_ai_does_not_bring_it_back(monkeypatch):
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    await state.update(s["_id"], {"agent_id": "a1", "mode": "done"})
    assert (await avatar.face_ended(s["_id"]))["skipped"]

    async def stopped(agent_id, channel):
        return {"status": "STOPPED"}
    monkeypatch.setattr(agora, "query", stopped)
    await state.update(s["_id"], {"mode": "guiding"})
    assert (await avatar.face_ended(s["_id"]))["skipped"]


async def test_a_refused_face_never_keeps_the_ai_out(monkeypatch):
    monkeypatch.setattr(get_settings(), "protoface_api_key", "sk_test_x")

    async def ok():
        return {"can_start_session": True, "balance_credits": 30, "plan_key": "free"}
    tries = []

    async def picky_post(path, channel, body=None):
        tries.append("avatar" in body["properties"])
        if "avatar" in body["properties"]:
            raise agora.AgoraError("Agora /join failed 400: invalid avatar params")
        return {"agent_id": "voice-only"}
    monkeypatch.setattr(avatar, "quota", ok)
    monkeypatch.setattr(agora, "_post", picky_post)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    assert await agora.start_agent(s["_id"], "c", "x", "Hi", "en") == "voice-only"
    assert tries == [True, False]
    assert any("Agora refused it" in e for e in await _events(s["_id"]))


async def test_lobby_switch_and_teach_mode_skip_the_face(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    monkeypatch.setattr(get_settings(), "protoface_api_key", "sk_test_x")

    async def ok():
        return {"can_start_session": True, "balance_credits": 44, "plan_key": "free"}
    monkeypatch.setattr(avatar, "quota", ok)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        info = (await c.get("/api/face")).json()
    assert info["available"] and info["minutes"] == 7 and info["can_start"]
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    await state.update(s["_id"], {"face_off": True})                      # what agent/start?face=0 stores
    assert await avatar.join_config(s["_id"], "c") == {}
    t = await state.create_session("invoiceflow", "Expert", None, "acme")
    await state.update(t["_id"], {"kind": "teach"})
    assert await avatar.join_config(t["_id"], "c") == {}


async def test_face_leaving_notices_at_once_rejoin_only_once(monkeypatch):
    import asyncio
    joins = []

    async def fake_query(agent_id, channel):
        return {"status": "RUNNING"}

    async def fake_stop(agent_id, channel):
        await asyncio.sleep(0.05)

    async def fake_post(path, channel, body=None):
        joins.append(1)
        return {"agent_id": "a2"}
    monkeypatch.setattr(agora, "query", fake_query)
    monkeypatch.setattr(agora, "stop_agent", fake_stop)
    monkeypatch.setattr(agora, "_post", fake_post)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    await state.update(s["_id"], {"agent_id": "a1"})
    await asyncio.gather(*[avatar.face_ended(s["_id"]) for _ in range(4)])   # audio, video, left, left (seen live)
    assert joins == [1]
