"""The AI explains, not just commands: step reasons, test narration, a recap, company while waiting, no repeats."""
from types import SimpleNamespace

from app.invoiceflow import service
from app.llm import brain
from app.session import escalation, observer, state, watcher


async def _sess(step=0):
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    await state.update(s["_id"], {"screen_shared": True, "step_index": step, "transcript": []})
    return s["_id"]


def _said(monkeypatch, *modules):
    said = []

    async def fake_say(sid, text, interrupt=False):
        said.append(text)
    for m in modules:
        monkeypatch.setattr(m.voice, "say", fake_say)
        monkeypatch.setattr(m.voice, "say_fast", lambda sid, text, interrupt=False, **k: fake_say(sid, text, interrupt))
    return said


async def test_next_step_is_short_no_reason(monkeypatch):
    said = _said(monkeypatch, watcher)
    sid = await _sess(step=0)
    guide = await state.get_guide(await state.get_session(sid))
    await watcher._auto_advance(sid, 0, guide)
    assert said[-1] == "Hmm, nice. At the top of the settings page, click the Email tab."   # short: no "why"


async def test_test_is_explained_and_the_end_is_a_recap(monkeypatch):
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())     # no background reflection
    said = _said(monkeypatch, watcher)
    await service.reset()
    await service.update_settings("acme", {"email_sender": "billing@acme-invoices.com"})
    sid = await _sess(step=2)
    guide = await state.get_guide(await state.get_session(sid))
    await watcher._auto_advance(sid, 2, guide)
    assert said[0] == "Hmm, nice. Checking it now."
    assert said[-1].startswith("It works!")
    assert (await state.get_session(sid))["mode"] == "done"


async def test_waiting_for_the_expert_is_not_silent(monkeypatch):
    said = _said(monkeypatch, observer)
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())     # don't start the real 60 s wait
    sid = await _sess()
    await escalation.ask_expert(sid, "Can we use acme.com?", "email delivery")
    await state.update(sid, {"agent_id": "agent-1", "transcript": []})
    qid = (await state.get_session(sid))["expert"]["qid"]
    await escalation._keep_company(sid, qid, "Rujal", 5)
    assert said == []                                       # too early: nothing yet
    await escalation._keep_company(sid, qid, "Rujal", 21)
    assert len(said) == 1 and said[0].startswith("Still waiting on Rujal")
    observer.mem(sid).last_remark = 0
    await escalation._keep_company(sid, qid, "Rujal", 25)
    assert len(said) == 1                                   # each line once
    await escalation._keep_company(sid, qid, "Rujal", 41)
    assert len(said) == 2 and "Thanks for your patience" in said[1]


class _FakeStream:
    def __init__(self, texts, final):
        self.texts, self.final = texts, final

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def __aiter__(self):
        for t in self.texts:
            yield SimpleNamespace(type="text", text=t)

    async def get_final_message(self):
        return self.final


async def test_after_a_tool_the_model_is_told_what_it_already_said(monkeypatch):
    """Spoken before a tool call -> the next round knows it, so it doesn't say it twice."""
    sid = await _sess()
    usage = SimpleNamespace(input_tokens=1, output_tokens=1)
    tool = SimpleNamespace(type="tool_use", name="look_at_screen", input={}, id="t1")
    rounds = [(["I'll highlight Settings for you."], SimpleNamespace(stop_reason="tool_use", content=[tool], usage=usage)),
              (["Click it when you're ready."], SimpleNamespace(stop_reason="end_turn", content=[], usage=usage))]
    sent = []

    def stream(**kw):
        sent.append([dict(m) for m in kw["messages"]])
        return _FakeStream(*rounds[len(sent) - 1])
    monkeypatch.setattr(brain, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    sess = await state.get_session(sid)
    out = "".join([c async for c in brain._claude(sid, sess, [{"role": "user", "content": "where is settings?"}])])
    assert "I'll highlight Settings for you." in out and "Click it when you're ready." in out
    last = sent[1][-1]["content"]
    assert last[0]["type"] == "tool_result"
    assert last[-1]["type"] == "text" and "Already said aloud this turn" in last[-1]["text"]
    assert "I'll highlight Settings for you." in last[-1]["text"]
