import asyncio

from app.session import escalation, state


async def _sess():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    return s["_id"]


async def test_expert_answer_is_spoken_and_mode_returns(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    sid = await _sess()
    r = await escalation.ask_expert(sid, "Can we use acme.com?", "email delivery")
    assert r["delivery"]["not_connected"]          # Slack not configured in tests: honest
    s = await state.get_session(sid)
    assert s["mode"] == "waiting_expert"
    await escalation.answer_question(s["expert"]["qid"], "Only acme-invoices.com is verified.")
    await escalation._wait_for_answer(sid, s["expert"]["qid"])
    s = await state.get_session(sid)
    assert s["mode"] == "guiding" and s["expert"]["status"] == "answered"
    assert "acme-invoices.com" in s["transcript"][-1]["text"]


async def test_expert_timeout_calls_human(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    monkeypatch.setattr(escalation, "EXPERT_WAIT_S", 0.05)
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())   # don't start the 2-min human wait
    sid = await _sess()
    r = await escalation.ask_expert(sid, "Unknown thing?", "email delivery")
    s = await state.get_session(sid)
    await escalation._wait_for_answer(sid, s["expert"]["qid"])
    s = await state.get_session(sid)
    assert s["mode"] == "handoff" and s["ticket"]


async def test_human_wait_timeout_gives_ticket_and_report(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    monkeypatch.setattr(escalation, "HUMAN_WAIT_S", 0.05)
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    sid = await _sess()
    await escalation.call_human(sid, "Customer asked for a person")
    await escalation._wait_for_human(sid)
    s = await state.get_session(sid)
    assert s["mode"] == "done" and s["report"]
    assert "ticket number is LOCAL-" in s["transcript"][-1]["text"]


async def test_human_join_stops_waiting(monkeypatch):
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    sid = await _sess()
    await escalation.call_human(sid, "x")
    await escalation.human_joined(sid)
    s = await state.get_session(sid)
    assert s["human_joined"] and "has just joined" in s["transcript"][-1]["text"]
    assert "Quick summary for you" in s["transcript"][-1]["text"]      # the handover brief


_real_sleep = asyncio.sleep


async def _fast_sleep(_s):
    await _real_sleep(0)
