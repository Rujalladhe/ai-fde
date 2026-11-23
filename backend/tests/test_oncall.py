from app.config import get_settings
from app.publicaccess import allowed
from app.session import escalation, state
from app.ws import hub


class FakeWS:
    def __init__(self):
        self.sent = []

    async def accept(self):
        pass

    async def send_text(self, msg):
        self.sent.append(msg)


def test_public_access_rules(monkeypatch):
    monkeypatch.setattr(get_settings(), "team_key", "k123")
    local = {"host": "localhost:8000"}
    via_cf = {"host": "localhost:8000", "cf-connecting-ip": "1.2.3.4"}       # phone -> Cloudflare -> Vite proxy -> us
    assert allowed(local, "/api/packs", None)                                  # local: open
    assert allowed(via_cf, "/llm/x/chat/completions", None)                    # Agora: /llm only
    assert not allowed(via_cf, "/api/packs", None)                             # public without key: no
    assert not allowed({**via_cf, "x-team-key": "wrong"}, "/api/packs", None)
    assert allowed({**via_cf, "x-team-key": "k123"}, "/api/packs", None)       # phone with team key: yes
    assert allowed(via_cf, "/ws/oncall/invoiceflow", "k123")
    assert not allowed(via_cf, "/ws/oncall/agora-console", "…")               # link copied shortened: refused, not a 500
    assert not allowed({"host": "abc.trycloudflare.com"}, "/api/packs", None)


async def test_escalation_rings_oncall_and_accept_tells_customer(monkeypatch):
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    monkeypatch.setattr(get_settings(), "escalation_mode", "app")
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    sid = s["_id"]
    phone = FakeWS()
    await hub.connect("oncall:invoiceflow", phone, "oncall")
    try:
        await escalation.call_human(sid, "Test failed after the fix")
        assert any('"incoming"' in m and sid in m for m in phone.sent)            # the page rings
        sess = await state.get_session(sid)
        assert any("Ringing" in e["text"] for e in sess["events"])
        await escalation.oncall_accepted(sid)
        assert any('"cancel"' in m for m in phone.sent)                           # stops ringing elsewhere
        sess = await state.get_session(sid)
        assert "just accepted and is joining" in sess["transcript"][-1]["text"]
    finally:
        await hub.disconnect("oncall:invoiceflow", phone)
