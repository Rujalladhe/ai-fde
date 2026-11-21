"""Root-cause investigation: past cases, Jira, Sentry, Grafana -> fix, or escalate. No real services."""
from app.agents import cases, investigate, llm
from app.integrations import grafana, jira, sentry
from app.session import escalation, state


def test_query_builders():
    q = jira.jql_for('Invoices "failed": sender domain acme-invoces.com!', "KAN")
    assert q.startswith('project = "KAN" AND text ~ "') and '"failed"' not in q and "acme-invoces.com" in q
    assert grafana.logql("acme", contains="failed") == '{app="invoiceflow"} |= "acme" |= "failed"'
    assert sentry._dsn_parts("https://abc123@o42.ingest.sentry.io/777") == ("https://o42.ingest.sentry.io", "abc123", "777")
    assert sentry._dsn_parts("") is None
    adf = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Fixed the"},
                                                                         {"type": "text", "text": "sender typo"}]}]}
    assert jira.adf_text(adf) == "Fixed the sender typo"


async def test_not_connected_integrations_say_so():
    assert (await jira.search_issues("x"))["not_connected"]
    assert (await sentry.account_errors("acme"))["not_connected"]
    assert (await grafana.account_logs("acme"))["not_connected"]


async def test_past_case_answers_without_escalating(monkeypatch):
    said = []

    async def fake_say(sid, text, interrupt=False):
        said.append(text)
    monkeypatch.setattr(escalation.voice, "say", fake_say)

    async def no_expert(*a, **k):
        raise AssertionError("a known case must not escalate")
    monkeypatch.setattr(escalation, "ask_expert", no_expert)
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    await cases.add("invoiceflow", {"symptom": "invoices not delivered, status failed",
                                    "root_cause": "typo in the sender domain acme-invoces.com",
                                    "fix": "Correct the sender email in Settings, Email tab, then save.",
                                    "steps": ["Open Settings", "Email tab", "Fix sender", "Save"],
                                    "keywords": "sender domain not verified invoices failed delivery"}, "old-call")
    v = await escalation.investigate_then_escalate(s["_id"], "Invoices failed: sender domain not verified")
    assert v["found"] and v["source"] == "a past case"
    assert said and said[-1].startswith("We've seen this before") and "sender domain" in said[-1]
    after = await state.get_session(s["_id"])
    assert after["mode"] == "guiding" and after["investigation"]["evidence"]["cases"] >= 1


async def test_analyst_uses_claude_when_available(monkeypatch):
    monkeypatch.setattr(llm, "enabled", lambda: True)
    seen = {}

    async def fake_ask(model_cls, system, content, run=None, **kw):
        seen["content"] = content
        return investigate.Verdict(found=True, source="Jira ticket KAN-7", cause="sender typo", confidence="high",
                                   say="We fixed this before in KAN-7: the sender domain has a typo.")

    async def fake_jira(text, limit=5, sid=None):
        return {"ok": True, "issues": [{"key": "KAN-7", "summary": "Invoices failing", "status": "Done",
                                        "resolution": "Fixed", "last_comments": [{"by": "Rujal", "text": "Sender typo"}]}]}
    monkeypatch.setattr(llm, "ask", fake_ask)
    monkeypatch.setattr(investigate.jira, "search_issues", fake_jira)
    s = await state.create_session("invoiceflow", "Omar", "invoiceflow-fix-delivery", "acme")
    v = await investigate.run_investigation(s["_id"], "invoices are not delivered")
    assert v["found"] and v["evidence"]["jira"] == ["KAN-7"] and "KAN-7" in seen["content"]
