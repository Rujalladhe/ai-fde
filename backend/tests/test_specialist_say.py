"""The specialist types a line on their phone and the AI says it in the call (also after it left on takeover)."""
from app.llm import brain
from app.session import language, routes, state, voice


async def _sess(**fields):
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    if fields:
        await state.update(s["_id"], fields)
    return s["_id"]


async def test_ai_in_the_call_says_it(monkeypatch):
    said = []

    async def fake_say(sid, text, interrupt=False, still=None):
        said.append((text, interrupt))
    monkeypatch.setattr(voice, "say", fake_say)
    sid = await _sess(agent_id="a1")
    r = await routes.say(sid, routes.SayIn(text="  Click Models at the top  "))
    assert r["spoken"] and said == [("Click Models at the top", True)]


async def test_ai_gone_after_takeover_comes_back_to_say_it_then_stays_quiet(monkeypatch):
    started = []

    async def fake_start(sid, text=None):
        started.append(text)
        await state.update(sid, {"agent_id": "a2"})
        return "a2"

    async def ok():
        return True
    monkeypatch.setattr(language, "start", fake_start)
    monkeypatch.setattr(routes, "_tunnel_ok", ok)
    monkeypatch.setattr(routes.get_settings(), "public_base_url", "https://x.example")
    sid = await _sess(agent_id=None, human_joined=True, mode="handoff")
    r = await routes.say(sid, routes.SayIn(text="Click Models at the top"))
    assert r["rejoined"] and started == ["Click Models at the top"]     # its first words are the typed line
    s = await state.get_session(sid)
    assert s["voice_only"]
    # The customer talks: the AI says nothing itself (the specialist is in charge), but their words are recorded.
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "where is it?"}])]
    assert out == []
    s = await state.get_session(sid)
    assert s["transcript"][-1] == {**s["transcript"][-1], "role": "customer", "text": "where is it?"}


async def test_empty_line_is_refused():
    sid = await _sess(agent_id="a1")
    try:
        await routes.say(sid, routes.SayIn(text="   "))
        assert False, "should refuse"
    except routes.HTTPException as e:
        assert e.status_code == 400
