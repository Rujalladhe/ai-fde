"""Teach mode: the apprentice asks until it has no doubts (learn/curious.py). No real tokens, no real voice."""
import asyncio
import time

import httpx

from app.agents import learn, llm
from app.db import get_db
from app.learn import curious, recorder
from app.llm import brain
from app.main import app
from app.packs import docs
from app.session import language, state, talk, voice
from app.vision import ocr

from .helpers import screen


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173")


async def _teach(title="Change the table layout", pack="invoiceflow") -> str:
    async with _client() as c:
        r = await c.post("/api/teach", json={"pack_id": pack, "title": title, "expert_name": "Rujal"})
    assert r.status_code == 200, r.text
    return r.json()["_id"]


def _quiet(sid: str) -> None:
    t = talk.get(sid)
    t.known, t.ai, t.customer = True, False, False
    t.ai_end = t.customer_end = time.time() - 30


async def _set_doubts(sid: str, fn) -> list[dict]:
    sess = await state.get_session(sid)
    ds = sess["teach"]["doubts"]
    fn(ds)
    await state.update(sid, {"teach.doubts": ds})
    return ds


def _said(monkeypatch) -> list[str]:
    out = []

    async def fake_say(sid, text, interrupt=False, still=None):
        out.append(text)
    monkeypatch.setattr(voice, "say", fake_say)
    return out


async def test_seeded_questions_and_greeting_asks_the_first():
    sid = await _teach()
    ds = (await state.get_session(sid))["teach"]["doubts"]
    assert len(ds) == 1 and "Change the table layout for" in ds[0]["q"]     # InvoiceFlow is known: no "what is it"
    text = await language.greeting(await state.get_session(sid))
    assert "Before you share your screen, tell me: what is Change the table layout for" in text
    assert (await state.get_session(sid))["teach"]["doubts"][0]["status"] == "asked"

    await get_db().packs.insert_one({"_id": "newthing", "name": "Newthing"})          # nothing known about it
    sid2 = await _teach("Add a webhook", pack="newthing")
    qs = [d["q"] for d in (await state.get_session(sid2))["teach"]["doubts"]]
    assert qs[0] == "What is Newthing, and who uses it?" and "Add a webhook for" in qs[1]


async def test_a_new_screen_brings_questions_without_repeats(monkeypatch):
    sid = await _teach()
    monkeypatch.setattr(llm, "enabled", lambda: True)
    calls = []

    async def fake_ask(model_cls, system, content, **kw):
        calls.append(content)
        return curious.Doubts(doubts=[
            curious.NewDoubt(q="What is the Compact layout for?", kind="explain"),
            curious.NewDoubt(q="What is the change table layout for?", kind="explain"),    # already open
            curious.NewDoubt(q="Can you open Advanced? I'd like to see what's there.", kind="show"),
            curious.NewDoubt(q="When would a customer pick Comfortable rows?", kind="explain"),
            curious.NewDoubt(q="Why is Auto selected by default?", kind="explain"),        # more than 3
        ])
    monkeypatch.setattr(llm, "ask", fake_ask)
    await ocr.store_frame(sid, screen(["Layout", "Compact   Comfortable   Auto", "Advanced"]))
    after = await ocr.latest_frame(sid)
    added = await curious.on_screen(sid, None, after, {"n": 1, "kind": "click", "label": "Layout"})
    assert [d["q"] for d in added] == ["What is the Compact layout for?",
                                       "Can you open Advanced? I'd like to see what's there."]
    assert added[0]["about_n"] == 1 and added[1]["kind"] == "show"
    assert "Change the table layout" in str(calls[0])                  # it saw its open questions
    assert await curious.on_screen(sid, after, after, {"n": 2}) == []   # same screen again: not looked at twice
    assert len(calls) == 1


async def test_asks_only_in_the_experts_pauses(monkeypatch):
    sid = await _teach()
    said = _said(monkeypatch)
    await state.update(sid, {"agent_id": "agent-x"})
    await curious.add(sid, [{"q": "What is the Compact layout for?"}], about_n=3)
    _quiet(sid)
    recorder._last_action[sid] = (time.time(), 3)               # they just clicked: mid-flow
    assert not await curious.tick(sid, await state.get_session(sid))
    recorder._last_action[sid] = (time.time() - 10, 3)
    talk.report(sid, "customer", True)                          # they're talking
    assert not await curious.tick(sid, await state.get_session(sid))
    _quiet(sid)
    voice._claims.pop(sid, None)
    assert await curious.tick(sid, await state.get_session(sid))
    assert said[-1].endswith("What is the Compact layout for?")  # about the screen they're on, first
    ds = (await state.get_session(sid))["teach"]["doubts"]
    assert next(d for d in ds if "Compact" in d["q"])["status"] == "asked"
    voice._claims.pop(sid, None)
    assert not await curious.tick(sid, await state.get_session(sid))   # one question per 12 s during the demo
    await _set_doubts(sid, lambda ds: [d.update(asked_ts=time.time() - 21) for d in ds if d["status"] == "asked"])
    assert await curious.tick(sid, await state.get_session(sid))
    assert "Change the table layout" in said[-1]


async def test_answers_are_kept_and_vague_ones_get_a_follow_up(monkeypatch):
    sid = await _teach()
    monkeypatch.setattr(llm, "enabled", lambda: True)
    root = (await state.get_session(sid))["teach"]["doubts"][0]
    replies = []

    async def fake_ask(model_cls, system, content, **kw):
        assert model_cls is curious.Digest and (replies or root["id"] in content)
        ds = (await state.get_session(sid))["teach"]["doubts"]
        last = ds[-1]
        replies.append(content)
        follow = ["Does Compact shrink the font?", "Is it saved per user?", "Can admins lock it?"][len(replies) - 1]
        return curious.Digest(answered=[curious.Answer(id=last["id"], answer=f"answer {len(replies)}",
                                                       follow_up=follow)])
    monkeypatch.setattr(llm, "ask", fake_ask)
    for i in range(3):
        await state.add_transcript(sid, "expert", f"It's for fitting more rows, part {i}")
        await curious.digest(sid)
    ds = (await state.get_session(sid))["teach"]["doubts"]
    assert ds[0]["status"] == "answered" and ds[0]["answer"] == "answer 1"
    assert [d["follow_of"] for d in ds[1:]] == [ds[0]["id"], ds[1]["id"]]   # two follow-ups, then it stops
    assert all(d["status"] == "answered" for d in ds)
    await curious.digest(sid)                                   # nothing new said: no call
    assert len(replies) == 3


async def test_the_live_reply_knows_what_it_learned_and_waits_for():
    sid = await _teach()
    await _set_doubts(sid, lambda ds: ds[0].update(status="answered", answer="Customers with many invoices use it."))
    await curious.add(sid, [{"q": "What is Auto for?", "status": "asked"}, {"q": "Why Comfortable?"}])
    ctx = brain._apprentice_context(await state.get_session(sid))
    assert "Customers with many invoices use it." in ctx
    assert 'WAITING FOR AN ANSWER TO: "What is Auto for?"' in ctx and "- Why Comfortable?" in ctx


async def _demo_with_agent(monkeypatch) -> str:
    monkeypatch.setattr(recorder, "fire", lambda coro: coro.close())
    sid = await _teach()
    await state.update(sid, {"agent_id": "agent-x"})
    await ocr.store_frame(sid, screen(["Dashboard", "Invoices", "Settings"]))
    assert await recorder.on_action(sid, {"kind": "click", "label": "Settings"})
    return sid


async def test_finish_asks_whats_left_then_writes(monkeypatch):
    sid = await _demo_with_agent(monkeypatch)
    said = _said(monkeypatch)
    monkeypatch.setattr(llm, "enabled", lambda: True)
    wrote = []

    async def fake_learning(s, title=""):
        wrote.append(s)
    monkeypatch.setattr(learn, "run_learning", fake_learning)
    monkeypatch.setattr(curious, "start", lambda s: None)
    monkeypatch.setattr(curious, "fire", lambda coro: wrote.append(coro) or coro.close())
    async with _client() as c:
        r = await c.post(f"/api/teach/{sid}/finish")
        assert r.json() == {"status": "questions", "questions": 1}
        _quiet(sid)
        recorder._last_action[sid] = (time.time(), 1)          # after Finish, clicks don't hold the questions
        voice._claims.pop(sid, None)
        assert await curious.tick(sid, await state.get_session(sid))
        assert said[-1].startswith("Before I write it up, one quick question. What is Change the table layout for")
        # Showing something now is recorded, marked as not (necessarily) part of the task.
        await ocr.store_frame(sid, screen(["Settings", "Layout"]))
        await recorder.on_action(sid, {"kind": "click", "label": "Layout"})
        assert (await recorder.list_actions(sid))[-1]["explore"]
        did = (await state.get_session(sid))["teach"]["doubts"][0]["id"]
        assert (await c.post(f"/api/teach/{sid}/doubts/{did}/skip")).status_code == 200
    voice._claims.pop(sid, None)
    assert await curious.tick(sid, await state.get_session(sid))
    assert said[-1] == curious.DONE_LINE
    assert (await state.get_session(sid))["teach"]["status"] == "drafting" and wrote


async def test_write_the_guide_now_skips_the_questions(monkeypatch):
    sid = await _demo_with_agent(monkeypatch)
    said = _said(monkeypatch)
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(curious, "start", lambda s: None)
    monkeypatch.setattr(curious, "fire", lambda coro: coro.close())
    async with _client() as c:
        assert (await c.post(f"/api/teach/{sid}/finish")).json()["status"] == "questions"
        r = await c.post(f"/api/teach/{sid}/finish", json={"skip_questions": True})
    assert r.json() == {"status": "drafting"} and said[-1] == curious.SKIP_LINE
    ds = (await state.get_session(sid))["teach"]["doubts"]
    assert all(d["status"] == "skipped" for d in ds)


async def test_the_writer_gets_the_answers_and_what_was_only_shown(monkeypatch):
    monkeypatch.setattr(recorder, "fire", lambda coro: coro.close())
    sid = await _teach()
    await _set_doubts(sid, lambda ds: ds[0].update(status="answered", answer="It fits more rows on small screens."))
    await curious.add(sid, [{"q": "Can you open Advanced? I'd like to see it.", "kind": "show", "status": "asked"}])
    await ocr.store_frame(sid, screen(["Layout", "Advanced"]))
    await recorder.on_action(sid, {"kind": "click", "label": "Advanced"})
    await state.add_transcript(sid, "ai", "What does Advanced change?")
    calls = []

    async def fake_ask(model_cls, system, content, run=None, **kw):
        calls.append(content)
        return learn.GuideDraft(title="Change the table layout", type="tour", keywords="layout rows",
                                done_message="Done.", knowledge=[learn.Fact(topic="Compact layout",
                                                                            text="Fits more rows on small screens.")],
                                steps=[learn.StepDraft(source_action=1, title="Open Advanced",
                                                       instruction="Click Advanced.", simpler_hint="", where="",
                                                       target_text="Advanced", success_text="")])
    monkeypatch.setattr(llm, "ask", fake_ask)
    draft = await learn.run_learning(sid, "Change the table layout")
    text = str(calls[0])
    assert "WHAT THE EXPERT EXPLAINED" in text and "It fits more rows on small screens." in text
    assert "probably SHOWN because the apprentice asked" in text
    assert "(Apprentice asked: What does Advanced change?)" in text
    assert draft["knowledge"][0]["topic"] == "Compact layout"


async def test_publishing_puts_what_was_explained_in_the_help_docs():
    sid = await _teach()
    fact = {"topic": "Compact layout", "text": "Fits more invoice rows on small laptop screens."}
    guide = {"title": "Change the table layout", "type": "tour", "keywords": "layout",
             "steps": [{"title": "Open Layout", "instruction": "Click Layout."}], "knowledge": [fact]}
    async with _client() as c:
        r = await c.post(f"/api/teach/{sid}/publish", json={"guide": guide})
        assert r.status_code == 200, r.text
        hits = await docs.search("invoiceflow", "what is the compact layout")
        assert any("small laptop screens" in h["text"] for h in hits)
        g = await get_db().guides.find_one({"_id": r.json()["guide_id"]})
        assert g["knowledge"] == [fact]
        guide["knowledge"] = [{"topic": "Compact layout", "text": "Shows 40 rows per page."}]
        await c.post(f"/api/teach/{sid}/publish", json={"guide": guide})       # re-publish replaces it
    rows = await get_db().doc_chunks.find({"doc_id": f"teach-{sid}"}).to_list(10)
    assert len(rows) == 1 and "40 rows" in rows[0]["text"]
    pack = await get_db().packs.find_one({"_id": "invoiceflow"})
    assert sum(1 for d in pack["docs"] if d["id"] == f"teach-{sid}") == 1


async def test_the_apprentice_asks_one_question_at_a_time(monkeypatch):
    """Seen live: "Okay, reminders to whom, though? Does it also add the late fee itself?" -> only the first."""
    from types import SimpleNamespace
    from app.config import get_settings
    sid = await _teach()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    monkeypatch.setattr(curious, "digest", lambda s: _noop())

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        @property
        async def text_stream(self):
            for t in ["Okay, reminders ", "to whom, though? Does it", " also add the late fee itself?"]:
                yield t

        async def get_final_message(self):
            return SimpleNamespace(usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    monkeypatch.setattr(brain, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream())))
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "Any questions about the reminders?"}])]
    assert "".join(out) == "Okay, reminders to whom, though?"
    tr = (await state.get_session(sid))["transcript"]
    assert tr[-1] == {**tr[-1], "role": "ai", "text": "Okay, reminders to whom, though?"}


async def _noop():
    return None


async def test_a_sound_that_never_stops_is_not_the_expert(monkeypatch):
    """Call 8e80fbeb: 'talking' non-stop from the page (room noise above a fixed threshold): the greeting was stopped
    0.5 s in by a 'voice' that had begun before it, and the AI never asked anything."""
    said = _said(monkeypatch)
    sid = await _teach()
    await state.update(sid, {"agent_id": "agent-x", "channel": "ch"})
    await _set_doubts(sid, lambda ds: ds[0].update(status="open"))
    _quiet(sid)
    talk.report(sid, "customer", True)
    talk.get(sid).customer_start = time.time() - 40               # never paused in 40 s
    recorder._last_action[sid] = (time.time() - 30, 1)
    voice._claims.pop(sid, None)
    assert await curious.tick(sid, await state.get_session(sid))  # asks anyway
    assert said and "Change the table layout" in said[-1]

    interrupted = []

    async def fake_interrupt(agent_id, channel):
        interrupted.append(1)
    monkeypatch.setattr(voice.agora, "interrupt", fake_interrupt)
    talk.report(sid, "ai", True)                                  # the AI starts speaking over that old sound
    await state.add_transcript(sid, "ai", "Hi Rujal, I'm ready to learn. Before you share your screen, tell me...")
    assert not await voice.barge_in(sid, 2300) and not interrupted
    talk.report(sid, "customer", False, ms=900)
    talk.report(sid, "customer", True)                            # now they really start talking over it
    assert await voice.barge_in(sid, 500) and interrupted


def _stream_client(text, started=None):
    """A fake Claude streaming `text` (chunks of a few words); records when it was asked."""
    from types import SimpleNamespace

    class Stream:
        async def __aenter__(self):
            if started is not None:
                started.append(time.time())
            return self

        async def __aexit__(self, *a):
            return False

        @property
        async def text_stream(self):
            words = text.split(" ")
            for i in range(0, len(words), 3):
                yield " ".join(words[i:i + 3]) + (" " if i + 3 < len(words) else "")

        async def get_final_message(self):
            return SimpleNamespace(usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    return lambda: SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream()))


async def test_an_answer_gets_a_short_ok_not_another_question(monkeypatch):
    """Rujal: 'the question is asked, the person answers it, and then: okay, that's good, that's fine. Then the
    person continues.' (call 21ed3827: every reply asked another long question)."""
    from app.config import get_settings
    sid = await _teach()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    monkeypatch.setattr(get_settings(), "teach_reply_hold_s", 0.0)
    monkeypatch.setattr(curious, "digest", lambda s: _noop())
    await state.add_transcript(sid, "ai", "What's Launch immediately for?")
    monkeypatch.setattr(brain, "_client", _stream_client("Okay, so it starts calling right away. And what about the schedule?"))
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "It starts calling right away."}])])
    assert out == "Okay, so it starts calling right away."                   # the question is dropped
    await state.add_transcript(sid, "ai", "Which field is the phone number?")
    monkeypatch.setattr(brain, "_client", _stream_client("Is it the Recipients CSV?"))
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "The CSV has the numbers."}])])
    assert out in brain.ACKS                                                  # only a question came back: a plain ok


async def test_the_reply_is_written_while_waiting_for_2s_of_quiet(monkeypatch):
    """Agora ends the turn after 1 s of quiet; the reply is written during the 1 s hold and said at 2 s, not after."""
    from app.config import get_settings
    sid = await _teach()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    monkeypatch.setattr(get_settings(), "teach_reply_hold_s", 0.6)
    monkeypatch.setattr(curious, "digest", lambda s: _noop())
    started = []
    monkeypatch.setattr(brain, "_client", _stream_client("Okay, that's clear.", started))
    t0 = time.time()
    replying_seen = []

    async def watch():
        await asyncio.sleep(0.2)
        replying_seen.append(sid in curious.replying)
    w = asyncio.create_task(watch())
    await state.add_transcript(sid, "ai", "What's this page for?")
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "It's where you make a campaign."}])])
    await w
    assert out == "Okay, that's clear."
    assert started and started[0] - t0 < 0.2                                 # Claude was asked at once, not after the hold
    assert 0.55 < time.time() - t0 < 1.2                                      # said when the hold ended
    assert replying_seen == [True] and sid not in curious.replying           # the questions loop stays quiet meanwhile


async def test_while_they_explain_the_ai_listens_and_says_nothing(monkeypatch):
    """Call b41bf5b0: 'it interrupts me so much, I'm not able to explain the demo' (half sentences got replies:
    'So, in a campaign, you can just' -> 'Okay, so the phone number comes from the Phone Numbers list.')."""
    from app.config import get_settings
    sid = await _teach()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    digests = []
    monkeypatch.setattr(curious, "digest", lambda s: digests.append(s) or _noop())
    asked = []
    monkeypatch.setattr(brain, "_client", lambda: asked.append(1))
    await state.add_transcript(sid, "ai", "Okay, follow-ups make sense.")
    for text in ["So, in a campaign, you can just", "So, in a campaign, you can just pick the agent."]:
        out = [c async for c in brain.respond(sid, [{"role": "user", "content": text}])]
        assert out == []
    lines = [l["text"] for l in (await state.get_session(sid))["transcript"] if l["role"] == "expert"]
    assert lines == ["So, in a campaign, you can just", "pick the agent"]        # Agora's re-sent words kept once
    assert not asked and len(digests) == 2                                        # no Claude reply; still learning


async def test_a_question_to_the_ai_is_answered_at_once(monkeypatch):
    from app.config import get_settings
    sid = await _teach()
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    monkeypatch.setattr(get_settings(), "teach_reply_hold_s", 1.0)
    monkeypatch.setattr(curious, "digest", lambda s: _noop())
    monkeypatch.setattr(brain, "_client", _stream_client("Yes, I can see the campaign list."))
    t0 = time.time()
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "Can you see my screen now?"}])])
    assert out == "Yes, I can see the campaign list." and time.time() - t0 < 0.5      # no 1 s hold for a question


def test_follow_ups_wait_for_the_end_of_the_demo():
    root = curious._new("What is Compact for?")
    follow = curious._new("Does Compact change the font size?", follow_of=root["id"])
    root["status"] = "answered"
    assert curious.pick([root, follow], in_round=False, about_n=None) is None
    assert curious.pick([root, follow], in_round=True, about_n=None)["id"] == follow["id"]
