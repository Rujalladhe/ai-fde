"""The AI's first words must be heard. Since 2026-11-20 about 1 in 4 new Agora agents came up deaf and mute (Agora's own
turns: the greeting played 0 ms with no TTS audio at all, and the customer's lines got stuck in recognition for ~4 s
with no answer), so the customer heard nothing until they left and joined again. The meeting page now says so after
a few seconds (lib/agora.ts), and the server swaps in a new agent that says the same first words."""
from app.agora import agent as agora
from app.db import get_db
from app.session import language, state, talk

GREETING = "Hi Dana! I'm the Agora Console AI support engineer, here to fix this with you. Is that the problem?"


def _fake_agora(monkeypatch):
    calls = []

    async def fake_start(session_id, channel, secret, greeting, lang="en", kind=""):
        calls.append(("start", greeting))
        return f"agent-{sum(1 for c in calls if c[0] == 'start')}"

    async def fake_stop(agent_id, channel):
        calls.append(("stop", agent_id))
    monkeypatch.setattr(agora, "start_agent", fake_start)
    monkeypatch.setattr(agora, "stop_agent", fake_stop)
    return calls


async def _joined_seconds_ago(sid: str, seconds: float) -> None:
    """Pretend the current agent joined `seconds` ago (the page waits that long before it says the AI is silent)."""
    sess = await state.get_session(sid)
    ids = sess["agent_ids"]
    ids[-1]["ts"] -= seconds
    await get_db().sessions.update_one({"_id": sid}, {"$set": {"agent_ids": ids}})


async def _call(monkeypatch):
    calls = _fake_agora(monkeypatch)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    assert await language.start(s["_id"], GREETING) == "agent-1"
    return s["_id"], calls


async def test_a_silent_agent_is_replaced_and_the_new_one_says_the_same_first_words(monkeypatch):
    sid, calls = await _call(monkeypatch)
    await _joined_seconds_ago(sid, 4.5)
    res = await language.replace_silent(sid)
    assert res == {"agent_id": "agent-2", "replaced": "agent-1"}
    assert calls == [("start", GREETING), ("stop", "agent-1"), ("start", GREETING)]
    sess = await state.get_session(sid)
    assert sess["agent_id"] == "agent-2"
    assert [line["text"] for line in sess["transcript"] if line["role"] == "ai"] == [GREETING]   # said once, not twice
    assert sess["agent_ids"][-1]["replaces"] == "agent-1"
    assert any("No voice from the AI" in e["text"] for e in sess["events"])


async def test_an_agent_the_page_heard_stays(monkeypatch):
    sid, calls = await _call(monkeypatch)
    talk.report(sid, "ai", True)                 # the meeting page heard the AI start talking
    talk.report(sid, "ai", False, 3000)
    await _joined_seconds_ago(sid, 4.5)
    assert (await language.replace_silent(sid))["skipped"] == "heard"
    assert (await state.get_session(sid))["agent_id"] == "agent-1" and len(calls) == 1


async def test_too_early_or_no_ai_or_busy_changes_nothing(monkeypatch):
    sid, calls = await _call(monkeypatch)
    assert (await language.replace_silent(sid))["skipped"] == "too early"     # it joined just now
    await _joined_seconds_ago(sid, 4.5)
    language._switching.add(sid)                                              # a language switch is re-joining it
    try:
        assert (await language.replace_silent(sid))["skipped"] == "busy"
    finally:
        language._switching.discard(sid)
    await state.update(sid, {"agent_id": None})                               # it left (the customer left)
    assert (await language.replace_silent(sid))["skipped"] == "no AI in the call"
    assert len(calls) == 1


async def test_after_two_new_agents_nobody_heard_it_stops_trying(monkeypatch):
    sid, calls = await _call(monkeypatch)
    for n in (2, 3):
        await _joined_seconds_ago(sid, 4.5)
        assert (await language.replace_silent(sid))["agent_id"] == f"agent-{n}"
    await _joined_seconds_ago(sid, 4.5)
    assert (await language.replace_silent(sid))["skipped"] == "gave up"
    sess = await state.get_session(sid)
    assert sess["agent_id"] == "agent-3" and sum(1 for c in calls if c[0] == "start") == 3
    assert any(e["kind"] == "error" and "voice still isn't coming through" in e["text"] for e in sess["events"])


async def test_mid_call_first_words_are_kept_too(monkeypatch):
    """A language switch re-joins with "I'm speaking Hindi now...": a replacement says that, not the greeting."""
    sid, calls = await _call(monkeypatch)
    line = "अब मैं हिंदी में बोल रही हूँ। चलिए जारी रखते हैं।"
    await state.update(sid, {"agent_id": None})
    assert await language.start(sid, line) == "agent-2"
    await _joined_seconds_ago(sid, 4.5)
    assert (await language.replace_silent(sid))["agent_id"] == "agent-3"
    assert calls[-1] == ("start", line)
