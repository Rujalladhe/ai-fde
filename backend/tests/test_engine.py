import json

from app.invoiceflow import service
from app.llm import endpoint, tools
from app.session import state
from app.vision import ocr
from tests.helpers import screen


async def _new(guide="invoiceflow-fix-delivery"):
    await service.reset()
    s = await state.create_session("invoiceflow", "Dana", guide, "acme")
    await state.update(s["_id"], {"screen_shared": True})
    return s["_id"]


async def test_retry_levels_get_easier_then_offer_human():
    sid = await _new()
    await ocr.store_frame(sid, screen(["Dashboard", "Customers", "Invoices", "Settings"]))
    r1 = await tools.run_tool(sid, "retry_step", {"reason": "x"})
    r2 = await tools.run_tool(sid, "retry_step", {"reason": "x"})
    r3 = await tools.run_tool(sid, "retry_step", {"reason": "x"})
    assert r1["level"] == 2 and "Settings" in r1["say_simpler"]
    assert r2["level"] == 3 and r2["circled"]["found"]
    assert r3["level"] == 4
    assert (await state.get_session(sid))["highlight"]["target"] == "Settings"


async def test_mark_done_requires_screen_evidence():
    sid = await _new()
    await ocr.store_frame(sid, screen(["Dashboard", "Invoices"]))
    r = await tools.run_tool(sid, "mark_step_done", {"evidence": "they said so"})
    assert r["done"] is False
    await ocr.store_frame(sid, screen(["Workspace settings", "General   Email"]))
    r = await tools.run_tool(sid, "mark_step_done", {"evidence": "settings page visible"})
    assert r["done"] is True and (await state.get_session(sid))["step_index"] == 1


async def test_failed_test_investigates_then_asks_the_team_then_a_human(monkeypatch):
    from app import ws
    from app.session import escalation
    fired = []
    monkeypatch.setattr(ws, "fire", lambda coro: fired.append(coro))
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())   # don't start the real 60 s Slack wait
    sid = await _new()
    r = await tools.run_tool(sid, "run_test", {"test_id": "send_test_invoice"})
    assert r["passed"] is False and "Investigating" in r["escalated"]
    inv = [c for c in fired if c.__name__ == "investigate_then_escalate"]
    for c in fired:
        if c not in inv:
            c.close()                                      # the demo product's Sentry/Loki report (not connected)
    await inv[0]                                           # the investigation (nothing connected, no past case)
    s = await state.get_session(sid)
    assert s["investigation"]["found"] is False and s["mode"] == "waiting_expert"   # -> the team is asked
    await escalation.call_human(sid, "No answer from the team")                  # (what the Slack timeout does)
    s = await state.get_session(sid)
    assert s["mode"] == "handoff" and s["ticket"]["local_id"].startswith("LOCAL-")   # Jira not connected in tests
    assert "acme-invoces" in s["ticket"]["description"] and "AI investigation: not found" in s["ticket"]["description"]


async def test_screen_only_pack_has_no_tests():
    s = await state.create_session("murf", "Sam", "murf-setup", None)
    r = await tools.run_tool(s["_id"], "run_test", {"test_id": "send_test_invoice"})
    assert "screen-only" in r["error"]


async def test_sse_format_scripted_brain():
    sid = await _new()
    out = [c async for c in endpoint.sse(sid, [{"role": "user", "content": "hello"}], "m")]
    assert out[-1] == "data: [DONE]\n\n"
    first = json.loads(out[0][6:])
    assert first["object"] == "chat.completion.chunk" and first["choices"][0]["delta"]["role"] == "assistant"
    assert json.loads(out[-2][6:])["choices"][0]["finish_reason"] == "stop"
    text = "".join(json.loads(c[6:])["choices"][0]["delta"].get("content", "") for c in out[:-1])
    assert "Settings" in text


async def test_full_fix_story_scripted():
    """Customer fixes the sender; the AI tests it for real and writes the report."""
    from app.llm import brain

    sid = await _new()

    async def turn(text):
        return "".join([c async for c in brain.respond(sid, [{"role": "user", "content": text}])])

    await ocr.store_frame(sid, screen(["Workspace settings", "General   Email"]))
    assert "Email" in await turn("done")
    await ocr.store_frame(sid, screen(["Workspace settings", "Sender email", "billing@acme-invoces.com"]))
    await turn("ok I clicked it")
    await service.update_settings("acme", {"email_sender": service.CORRECT_SENDER})   # customer's own change
    await ocr.store_frame(sid, screen(["Sender email", "billing@acme-invoices.com", "Settings saved"]))
    reply = await turn("saved")
    assert "test" in reply.lower() and "passed" in reply.lower()
    s = await state.get_session(sid)
    assert s["mode"] == "done" and s["report"] and "Passed" in s["report"]
