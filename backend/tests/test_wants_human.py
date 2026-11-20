"""'I want real-person support' / 'you are not able to assist me': the specialist is called at once (no model)."""
import asyncio

import pytest

from app.config import get_settings
from app.llm import brain, tools
from app.session import escalation, intents, state, talk
from app.ws import hub

from .test_oncall import FakeWS


@pytest.mark.parametrize("text", [
    "I want real-person support",
    "I want real person support.",
    "You are not able to assist me.",
    "you're not able to help me with this",
    "I'm not able to assist you",                     # said the other way round
    "You can't help me, can I talk to a human?",
    "Can I speak to someone from your team?",
    "Please connect me to a specialist",
    "I need a human",
    "Get me a real person",
    "kisi insaan se baat karao",
    "aap madad nahi kar pa rahe",
    "मुझे किसी इंसान से बात करनी है",
])
def test_asks_for_a_person(text):
    assert intents.wants_human(text)


@pytest.mark.parametrize("text", [
    "How do I create an agent?",                      # Agora's AI agents, not a person
    "Click on Agents",
    "Are you a real person?",                         # a question about the AI, not a request
    "I'm not able to find the button",
    "Where is the phone number?",
    "This person in the contact list",
    "Okay, done",
])
def test_ordinary_lines_are_not_a_request(text):
    assert not intents.wants_human(text)


async def _call():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    talk.report(s["_id"], "customer", True)
    talk.report(s["_id"], "customer", False, ms=900)  # their voice was on the mic
    return s["_id"]


async def test_the_phone_rings_at_once_and_the_ai_stays(monkeypatch):
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    monkeypatch.setattr(get_settings(), "escalation_mode", "app")

    async def no_claude(*a, **k):
        raise AssertionError("the model must not be asked")
        yield ""
    monkeypatch.setattr(brain, "_claude", no_claude)
    sid = await _call()
    phone = FakeWS()
    await hub.connect("oncall:invoiceflow", phone, "oncall")
    try:
        out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "I want real-person support"}])])
        assert "calling a specialist" in out and "until they join" in out
        for _ in range(50):                            # the call runs while the line is said
            if any('"incoming"' in m for m in phone.sent):
                break
            await asyncio.sleep(0.02)
        assert any('"incoming"' in m and sid in m for m in phone.sent)
        sess = await state.get_session(sid)
        assert sess["mode"] == "handoff"
        assert sess["transcript"][-1]["text"] == out

        # Asked again while the specialist is coming: no second call, the AI says they're on the way.
        phone.sent.clear()
        out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "You are not able to assist me"}])])
        assert "already on the way" in out
        await asyncio.sleep(0.1)
        assert not any('"incoming"' in m for m in phone.sent)
    finally:
        await hub.disconnect("oncall:invoiceflow", phone)


async def test_an_ordinary_question_still_goes_to_the_model(monkeypatch):
    called = []

    async def run_tool(sid, name, args):
        called.append(name)
        return {}
    monkeypatch.setattr(tools, "run_tool", run_tool)
    sid = await _call()
    [c async for c in brain.respond(sid, [{"role": "user", "content": "How do I create an agent here?"}])]
    assert "call_human" not in called
