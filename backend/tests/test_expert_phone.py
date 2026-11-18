"""Ask an expert: just the question on Slack; no reply in a minute -> the Agora agent phones them."""
import asyncio

from app.integrations import slack
from app.session import escalation, state


async def _fast_sleep(_):
    return None


async def _session():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    return s["_id"]


async def test_slack_gets_only_the_question(monkeypatch):
    posted = []

    async def fake_post(text, thread_ts=None):
        posted.append(text)
        return {"ok": True, "ts": "1.0"}
    monkeypatch.setattr(slack, "post", fake_post)
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    sid = await _session()
    await escalation.ask_expert(sid, "Can we use acme.com as the sender?", "email delivery")
    assert posted == ["❓ Can we use acme.com as the sender?"]          # no customer line, no link
    await escalation.call_human(sid, "Customer asked for a person")
    assert "http" not in posted[-1] and "LOCAL-" not in posted[-1] and "Dana needs a person" in posted[-1]


async def test_slack_reply_in_time_means_no_phone_call(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    monkeypatch.setattr(escalation, "_can_phone", lambda pack: True)

    async def no_call(*a, **k):
        raise AssertionError("must not phone when Slack answered")
    monkeypatch.setattr(escalation, "phone_specialist", no_call)

    async def fake_post(text, thread_ts=None):
        return {"ok": True, "ts": "1.0"}

    async def answered(ts):
        return ["u cant use acme.com, use only gmail.com"]
    monkeypatch.setattr(slack, "post", fake_post)
    monkeypatch.setattr(slack, "answers_after", answered)
    sid = await _session()
    await escalation.ask_expert(sid, "Can we use acme.com?", "email delivery")
    q = (await state.get_session(sid))["expert"]
    await escalation._wait_for_answer(sid, q["qid"])
    s = await state.get_session(sid)
    assert s["expert"]["status"] == "answered" and s["mode"] == "guiding"
    assert "just replied" in s["transcript"][-1]["text"] and "gmail.com" in s["transcript"][-1]["text"]


async def test_no_slack_reply_phones_the_expert_who_answers_by_voice(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)
    monkeypatch.setattr(escalation, "EXPERT_WAIT_S", 0.01)
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    monkeypatch.setattr(escalation, "_can_phone", lambda pack: True)
    calls = []

    async def fake_phone(sid, reason, test=False, question="", qid=""):
        calls.append((question, qid))
        await state.update(sid, {"phone_call": {"ok": True, "qid": qid, "question": question}})
        await escalation.phone_answer(sid, "Only acme-invoices.com is verified.")   # the expert says it on the phone
        return {}

    async def silent(ts):
        return []

    async def fake_post(text, thread_ts=None):
        return {"ok": True, "ts": "1.0"}
    monkeypatch.setattr(escalation, "phone_specialist", fake_phone)
    monkeypatch.setattr(slack, "answers_after", silent)
    monkeypatch.setattr(slack, "post", fake_post)
    sid = await _session()
    await escalation.ask_expert(sid, "Can we use acme.com?", "email delivery")
    q = (await state.get_session(sid))["expert"]
    await escalation._wait_for_answer(sid, q["qid"])
    s = await state.get_session(sid)
    assert calls == [("Can we use acme.com?", q["qid"])]
    said = [l["text"] for l in s["transcript"] if l["role"] == "ai"]
    assert any("calling them right now" in t for t in said)
    assert "acme-invoices.com" in said[-1] and s["expert"]["status"] == "answered" and s["mode"] == "guiding"


def test_slack_markup_becomes_plain_text():
    assert slack.plain("ohk u cant use the <http://aceme.com|aceme.com> u can use only <http://gmail.com|gmail.com>") == \
        "ohk u cant use the aceme.com u can use only gmail.com"
    assert slack.plain("<@U0123> use <mailto:a@b.com|a@b.com> &amp; <https://x.io>") == "use a@b.com & x.io"
