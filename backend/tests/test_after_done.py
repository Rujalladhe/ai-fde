"""Real time after the fix, quiet customers, half sentences, memory (Rujal, call b1ec54af).

"Why doesn't our bot look at the screen in real time and talk? When the customer is silent for 5-10 seconds it should
get it; it should speak when the customer has been quiet for 3-4 seconds, like a human; and it should know what the
customer did before."

What happened: the guide finished at 288 s ("It works!") and the customer carried on for 6 minutes (is it published,
the test panel, an outbound campaign). From then on nothing watched them: clicks it had asked for got no reaction, "Let
me check what it says." was followed by 48 s of silence, and "Yeah. So" / "Okay. I will click the" got answers before
they had finished. It also carried an earlier call's screen ("already published") and a "Failure message" error that
was only the name of a setting.
"""
import asyncio
import time
from types import SimpleNamespace

import pytest

from app.agora import connector
from app.config import get_settings
from app.llm import brain, prompt
from app.session import actions, expect, observer, state, talk, voice, watcher
from app.vision import ocr
from app.ws import hub

from .helpers import screen


@pytest.fixture
def said(monkeypatch):
    out = []

    async def speak(agent_id, channel, text, interrupt=False):
        out.append(text)

    async def interrupt(agent_id, channel):
        return None

    async def publish(sid, event, data):
        return None
    monkeypatch.setattr(voice.agora, "speak", speak)
    monkeypatch.setattr(voice.agora, "interrupt", interrupt)
    monkeypatch.setattr(hub, "publish", publish)
    return out


async def _done_call(asked_more: bool = True):
    """The fix is done ("It works!"), the AI is still in the call, and (asked_more) the customer asked for more."""
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    sid = s["_id"]
    fin = time.time() - 60
    tr = [{"role": "ai", "text": "It works! Your bot hears and speaks Hindi.", "ts": fin}]
    if asked_more:
        tr.append({"role": "customer", "text": "How do I create an outbound campaign?", "ts": fin + 30})
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide",
                             "mode": "done", "finished_at": fin, "step_index": 6, "transcript": tr})
    talk.report(sid, "ai", False)
    return sid


# ---------------- 1. it keeps watching after "It works!" ----------------

async def test_a_click_it_asked_for_after_the_fix_gets_a_reaction(said):
    sid = await _done_call()
    await expect.from_ai(sid, "click", "Test", say="Click Test.", then_say="Now click Start Call.")
    assert await expect.on_event(sid, {"type": "click", "label": "Test"})
    await asyncio.sleep(0.3)
    assert any("Now click Start Call." in s for s in said)          # before: logged as done, nothing said


async def test_are_you_there_after_the_fix_when_they_go_quiet(said, monkeypatch):
    sid = await _done_call()
    e = await expect.from_ai(sid, "click", "Outbound Campaigns", say="Click Outbound Campaigns.")
    monkeypatch.setattr(actions, "last_action_at", lambda _sid: 0.0)
    t = talk.get(sid)
    e.set_at = t.ai_end = time.time() - 8
    await expect.tick(sid)
    assert said == ["Are you there?"]


async def test_the_watching_loop_goes_on_after_the_fix_until_the_ai_leaves(monkeypatch):
    sid = await _done_call()
    calls = []

    async def tick(s):
        calls.append("tick")

    async def obs_tick(s):
        calls.append("observer")

    async def drive(s):
        calls.append("drive")
        if calls.count("drive") == 3:
            await state.update(sid, {"agent_id": None})          # the call ends

    async def no(*a, **k):
        return False
    real_sleep = asyncio.sleep

    async def fast(_s):
        await real_sleep(0)
    monkeypatch.setattr(watcher.expect, "tick", tick)
    monkeypatch.setattr(watcher.expect, "drive", drive)
    monkeypatch.setattr(watcher.observer, "tick", obs_tick)
    monkeypatch.setattr(watcher.observer, "check_unheard", no)
    monkeypatch.setattr(watcher, "DONE_LEFT_S", 0.0)
    monkeypatch.setattr(watcher.asyncio, "sleep", fast)
    await asyncio.wait_for(watcher._nag_loop(sid), 5)           # (before: it returned at once on "done")
    assert calls.count("tick") == 3 and calls.count("drive") == 3
    assert "observer" not in calls                              # no page remarks after the fix: calm


async def test_after_the_fix_it_takes_the_lead_only_once_they_asked_for_more():
    sess = {"mode": "done", "finished_at": 100.0}
    ai = {"role": "ai", "text": "It works!", "ts": 100.0}
    assert not expect.going_on(sess, [ai])                                          # nothing asked since
    assert expect.going_on(sess, [ai, {"role": "customer", "text": "Is it published?", "ts": 110.0},
                                  {"role": "ai", "text": "Let me check what it says.", "ts": 112.0}])
    assert not expect.going_on(sess, [ai, {"role": "customer", "text": "Okay thanks, bye!", "ts": 110.0}])
    assert expect.going_on(sess, [ai, {"role": "customer", "text": "Okay, thank you. How do I make a campaign?",
                                       "ts": 110.0}])                     # a question after the thanks: going on
    assert not expect.going_on(sess, [ai, {"role": "customer", "text": "What else?", "ts": 110.0},
                                      {"role": "ai", "text": "Nothing else to do. Have a great day!", "ts": 112.0}])
    assert expect.going_on({"mode": "guiding"}, [])


async def test_the_prompt_after_the_fix_keeps_helping_and_believes_the_screen():
    sid = await _done_call()
    _, dynamic = await prompt.build_parts(sid)
    assert "Answer briefly and say goodbye." not in dynamic
    assert "The call goes on" in dynamic and "believe the screen" in dynamic


# ---------------- 2. "Let me check" is followed by what it found ----------------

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


async def test_let_me_check_is_followed_by_what_it_found(monkeypatch):
    """b1ec54af 397 s: two sentences (the cap) ending in "Let me check what it says.", then inspect_screen, then
    nothing: the result was cut by the cap and the call went quiet for 48 s."""
    sid = await _done_call()
    usage = SimpleNamespace(input_tokens=1, output_tokens=1)
    tool = SimpleNamespace(type="tool_use", name="inspect_screen", input={"question": "what does it say?"}, id="t1")
    rounds = [(["Hmm, Re-Publish Agent looks greyed out. ", "Let me check what it says. "],
               SimpleNamespace(stop_reason="tool_use", content=[tool], usage=usage)),
              (["There's no error: it's published. ", "Click Test at the top. "],
               SimpleNamespace(stop_reason="end_turn", content=[], usage=usage))]
    sent = []

    def stream(**kw):
        sent.append([dict(m) for m in kw["messages"]])
        return _FakeStream(*rounds[len(sent) - 1])

    async def run_tool(sid_, name, args):
        return {"seen": "No error on screen. Re-Publish Agent is enabled."}
    monkeypatch.setattr(brain, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    monkeypatch.setattr(brain.tools, "run_tool", run_tool)
    sess = await state.get_session(sid)
    out = "".join([c async for c in brain._claude(sid, sess, [{"role": "user", "content": "I've done that."}])])
    assert "Let me check what it says." in out
    assert "There's no error: it's published." in out and "Click Test at the top." in out
    assert "now say what you found" in sent[1][-1]["content"][-1]["text"]


async def test_without_a_promise_the_cap_still_holds(monkeypatch):
    sid = await _done_call()
    usage = SimpleNamespace(input_tokens=1, output_tokens=1)
    tool = SimpleNamespace(type="tool_use", name="point_at", input={"target_text": "Test"}, id="t1")
    rounds = [(["Okay. ", "It's at the top. "], SimpleNamespace(stop_reason="tool_use", content=[tool], usage=usage)),
              (["Click it now. "], SimpleNamespace(stop_reason="end_turn", content=[], usage=usage))]
    sent = []

    def stream(**kw):
        sent.append(1)
        return _FakeStream(*rounds[len(sent) - 1])

    async def run_tool(sid_, name, args):
        return {"ok": True}
    monkeypatch.setattr(brain, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    monkeypatch.setattr(brain.tools, "run_tool", run_tool)
    sess = await state.get_session(sid)
    out = "".join([c async for c in brain._claude(sid, sess, [{"role": "user", "content": "where is test"}])])
    assert "Click it now." not in out                           # two sentences, as before


# ---------------- 3. half sentences: let them finish, like a person ----------------

def test_what_counts_as_stopping_mid_sentence():
    for half in ("Yeah. So", "Okay. I will click the", "And after that,", "Okay. I got", "Am I on the",
                 "Okay. But can you just guide me through the arrows", "I mean...", "Okay, so."):
        assert brain._trails_off(half, "en"), half
    for whole in ("So is it done already?", "Where it is, I don't know.", "Yes", "Okay", "No.", "k. I've done that.",
                  "I have typed it.", ""):
        assert not brain._trails_off(whole, "en"), whole
    assert brain._trails_off("मुझे वो बटन दिख रहा है और", "hi")
    assert not brain._trails_off("मुझे दिख नहीं रहा", "hi")        # no full stops in Hindi: only joining words count


async def _guiding_call():
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide"})
    t = talk.get(sid)
    talk.report(sid, "ai", False)
    talk.report(sid, "customer", True)
    talk.report(sid, "customer", False, ms=1200)               # they just spoke (their mic showed a voice)
    return sid, t


async def test_they_go_on_after_a_half_sentence_so_the_ai_waits(said, monkeypatch):
    monkeypatch.setattr(get_settings(), "reply_hold_s", 1.0)
    held = []

    async def answer_held(sid_, since):                        # (the fallback itself is tested below)
        held.append(sid_)
    monkeypatch.setattr(brain, "_answer_held", answer_held)
    sid, t = await _guiding_call()

    async def they_go_on():
        await asyncio.sleep(0.3)
        talk.report(sid, "customer", True)                     # a new sound on their mic: still talking
    asyncio.get_running_loop().create_task(they_go_on())
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "Okay. I will click the"}])]
    sess = await state.get_session(sid)
    assert out == []                                           # nothing over them
    assert [l["text"] for l in sess["transcript"]] == ["Okay. I will click the"]   # kept for the next turn
    await asyncio.sleep(0)
    assert held == [sid]                                       # answered later if no more words come
    talk.report(sid, "customer", False, ms=900)


async def test_a_half_sentence_and_then_quiet_is_answered_after_the_pause(said, monkeypatch):
    monkeypatch.setattr(get_settings(), "reply_hold_s", 0.4)
    sid, t = await _guiding_call()
    t0 = time.time()
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "Yeah. So"}])])
    assert out.strip() and time.time() - t0 >= 0.4             # answered, after the pause


async def test_a_finished_sentence_is_answered_at_once(said, monkeypatch):
    monkeypatch.setattr(get_settings(), "reply_hold_s", 2.5)
    sid, t = await _guiding_call()
    t0 = time.time()
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "What should I click now?"}])])
    assert out.strip() and time.time() - t0 < 1.0


async def test_a_half_sentence_then_the_click_gets_one_line_not_two(said, monkeypatch):
    """'Okay. I will click the' and they click: the click's reaction is the answer; no second line after the pause."""
    monkeypatch.setattr(get_settings(), "reply_hold_s", 0.5)
    sid, t = await _guiding_call()

    async def reaction():
        await asyncio.sleep(0.2)
        await state.add_transcript(sid, "ai", "Hmm, nice. Click the Models tab at the top.")
    asyncio.get_running_loop().create_task(reaction())
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "Okay. I will click the"}])]
    assert out == []


async def test_a_noise_that_never_stops_does_not_hold_the_answer_for_ever(said, monkeypatch):
    monkeypatch.setattr(get_settings(), "reply_hold_s", 0.4)
    sid, t = await _guiding_call()
    talk.report(sid, "customer", True)                         # "talking" all along (a fan): no new sound
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "Yeah. So"}])])
    assert out.strip()
    talk.report(sid, "customer", False, ms=900)


async def test_if_no_more_words_come_the_half_sentence_is_answered_anyway(said, monkeypatch):
    monkeypatch.setattr(get_settings(), "reply_hold_s", 0.6)
    monkeypatch.setattr(brain, "HELD_WAIT_S", voice.SAME_S)    # (6 s in a call; past the moment their turn claimed)
    sid, t = await _guiding_call()

    async def blip():
        await asyncio.sleep(0.2)
        talk.report(sid, "customer", True)                     # a sound, but no words ever come of it
        await asyncio.sleep(0.2)
        talk.report(sid, "customer", False, ms=200)
    asyncio.get_running_loop().create_task(blip())
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "Can you tell"}])]
    assert out == []
    for _ in range(60):
        if said:
            break
        await asyncio.sleep(0.1)
    assert said                                                # the call never goes quiet
    sess = await state.get_session(sid)
    assert [l["role"] for l in sess["transcript"]] == ["customer", "ai"]


# ---------------- 4. it reads THIS call's screen, and knows what they did ----------------

async def test_a_new_call_forgets_what_an_earlier_call_saw():
    connector._seen["pizzaco"] = {"voice": "hi-IN-namrita", "locale": "hi-IN", "unpublished": False}
    await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    assert connector.seen("pizzaco") == {}


def _frame(lines):
    items = [{"text": t, "box": [60, 60 + i * 70, 400, 32]} for i, t in enumerate(lines)]
    return {"jpeg": screen(lines), "items": items, "text": "\n".join(lines), "w": 1280, "h": 720, "ts": time.time()}


def test_a_setting_called_failure_message_is_not_an_error():
    assert observer.find_errors(_frame(["Failure message", "Lowest latency", "Error rate"])) == []
    real = "Invoice failed: Sender domain acme-invoces.com is not verified"
    assert observer.find_errors(_frame([real])) == [real]
    assert observer.find_errors(_frame(["Connection failed to the server"])) == ["Connection failed to the server"]


async def test_the_prompt_mentions_an_error_only_while_it_is_on_screen():
    sid = await _done_call()
    err = "Invoice failed: Sender domain acme-invoces.com is not verified"
    await state.update(sid, {"screen_error": err})
    ocr.put_latest(sid, {**_frame(["Invoices", err]), "source": "screen"})
    assert f"Error seen on their screen: {err}" in (await prompt.build_parts(sid))[1]
    ocr.put_latest(sid, {**_frame(["Invoices", "Invoice sent"]), "source": "screen"})
    assert "Error seen on their screen" not in (await prompt.build_parts(sid))[1]


async def test_it_remembers_what_they_did_earlier_in_the_call():
    sid = await _done_call()
    await actions.record(sid, "click", "clicked 'Re-Publish Agent' (Agent Details | Agora Console)")
    await actions.page_said(sid, [{"text": "Re-Publish Agent"},
                                  {"text": "Agent published successfully! Version: v1.0.5"}])
    await actions.page_said(sid, [{"text": "Re-Publish Agent"},
                                  {"text": "Agent published successfully! Version: v1.0.5"}])   # once
    for e in actions.mem(sid).events:
        e["ts"] -= 300                                          # 5 minutes ago: out of the recent timeline
    await actions.record(sid, "click", "clicked tab 'Test' (Agent Details | Agora Console)")
    earlier = actions.earlier(sid)
    assert earlier == ["5 min ago: clicked 'Re-Publish Agent' (Agent Details | Agora Console)",
                       "5 min ago: the page said 'Agent published successfully! Version: v1.0.5'"]
    _, dynamic = await prompt.build_parts(sid)
    assert "EARLIER IN THIS CALL" in dynamic and "Agent published successfully!" in dynamic
    assert "never ask them to do something listed here again" in dynamic


async def test_text_that_was_already_on_the_page_is_not_a_message():
    sid = await _done_call()
    await actions.page_said(sid, [{"text": "Your invoice was sent successfully to Acme"}])   # before any action
    await actions.record(sid, "click", "clicked 'Campaigns'")
    await actions.page_said(sid, [{"text": "Your invoice was sent successfully to Acme"}])   # still there: old news
    assert not [e for e in actions.mem(sid).events if e["kind"] == "said"]
