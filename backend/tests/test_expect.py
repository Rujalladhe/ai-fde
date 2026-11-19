"""Say it, show it, watch for it (Rujal, 2026-11-19): the AI notices what the customer does and reacts at once, so
they never have to say "done"; every instruction is drawn on their screen; it remembers what they did; it opens
with their ticket; the short things first-time users say are understood without the model."""
import asyncio
import time

import pytest

from app.config import get_settings
from app.llm import brain, tools
from app.session import actions, clips, expect, intents, language, state, talk, ticket, voice
from app.session import routes as routes_mod
from app.ws import hub


@pytest.fixture
def log(monkeypatch):
    """What reaches Agora (speak / interrupt) and the pages + extension (published events), in order."""
    out = []

    async def speak(agent_id, channel, text, interrupt=False):
        out.append(("speak", text, interrupt))

    async def interrupt(agent_id, channel):
        out.append(("interrupt",))

    real_publish = hub.publish

    async def publish(sid, event, data):
        out.append((event, data))
        await real_publish(sid, event, data)
    monkeypatch.setattr(voice.agora, "speak", speak)
    monkeypatch.setattr(voice.agora, "interrupt", interrupt)
    monkeypatch.setattr(hub, "publish", publish)
    return out


async def _call(guide_id=None, pack="agora-console", account="pizzaco", **extra):
    s = await state.create_session(pack, "Priya", guide_id, account)
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, **extra})
    talk.report(sid, "ai", False)
    return sid


def _tabs(sid):
    actions.on_tabs(sid, [
        {"id": 1, "title": "Meet - ImplementAI", "url": "http://localhost:5173/meet/" + sid, "active": False, "windowId": 1, "index": 0},
        {"id": 2, "title": "Agent Analytics | Agora Console", "url": "https://console.agora.io/v2/analytics", "active": True,
         "windowId": 1, "index": 1},
        {"id": 3, "title": "Murf API Dashboard", "url": "https://murf.ai/api/dashboard", "active": False, "windowId": 1, "index": 2},
    ])


def pub(log, name):
    """The data of every published event called `name`, in order."""
    return [x[1] for x in log if len(x) == 2 and x[0] == name]


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0.01)


# ---------------- the bug Rujal hit: "close the tab", closed, and the AI stayed silent ----------------

async def test_closing_the_tab_the_ai_asked_for_gets_an_instant_reaction(log):
    sid = await _call()
    _tabs(sid)
    await expect.from_ai(sid, "tab_closed", "Agent Analytics", say="Close the Agent Analytics tab.",
                         then_say="Now open the Agora Console tab.")
    point_tab = pub(log, "point_tab")
    assert point_tab and point_tab[-1]["action"] == "close" and point_tab[-1]["tab_id"] == 2   # marked red
    ev = await actions.on_tab(sid, {"kind": "removed", "tabId": 2, "windowId": 1})
    assert ev["type"] == "tab_closed" and ev["tab"]["title"].startswith("Agent Analytics")
    assert await expect.on_event(sid, ev) is True
    await _settle()
    spoken = [x for x in log if x[0] == "speak"]
    assert spoken and spoken[-1][2] is True                    # INTERRUPT: a reaction, not a queued remark
    assert "Now open the Agora Console tab." in spoken[-1][1]
    assert spoken[-1][1].startswith("Yes, that's it!")         # no clips (no Murf key): the ack is spoken
    assert any(d["ok"] for d in pub(log, "feedback"))
    assert bool(pub(log, "clear_tab"))
    assert expect.current(sid) is None
    assert "closed the tab 'Agent Analytics | Agora Console'" in actions.timeline(sid)[-1]


async def test_a_different_tab_closing_does_not_count(log):
    sid = await _call()
    _tabs(sid)
    await expect.from_ai(sid, "tab_closed", "Agent Analytics")
    ev = await actions.on_tab(sid, {"kind": "removed", "tabId": 3})
    assert await expect.on_event(sid, ev) is False
    assert expect.current(sid) is not None


async def test_without_a_prepared_line_the_ai_is_asked_what_next(log, monkeypatch):
    sid = await _call()
    _tabs(sid)
    notes = []

    async def respond(sid_, messages, event=False):
        notes.append(messages[-1]["content"])
        yield "Now click Models at the top."
    monkeypatch.setattr(brain, "respond", respond)
    await expect.from_ai(sid, "tab_open", "Murf")
    ev = await actions.on_tab(sid, {"kind": "activated", "tabId": 3, "windowId": 1, "title": "Murf API Dashboard",
                                    "url": "https://murf.ai/api/dashboard"})
    assert await expect.on_event(sid, ev) is True
    await _settle()
    texts = [x[1] for x in log if x[0] == "speak"]
    assert texts[0] == "Yes, that's it!" and texts[-1] == "Now click Models at the top."
    assert "[Event]" in notes[0] and "go to the 'Murf' tab" in notes[0]


# ---------------- matching ----------------

def test_matching_rules():
    e = expect.Expect(kind="click", value="PizzaCo Hindi Bot")
    assert expect.matches(e, {"type": "click", "label": "PizzaCo Hindi Bot Live · 2 days ago"})
    assert not expect.matches(e, {"type": "click", "label": "Agent Analytics"})
    e = expect.Expect(kind="url", value="tab=models")
    assert expect.matches(e, {"type": "url", "active": True, "tab": {"url": "https://console.agora.io/x?tab=models"}})
    assert not expect.matches(e, {"type": "url", "active": False, "tab": {"url": "https://console.agora.io/x?tab=models"}})
    e = expect.Expect(kind="typed", value="Sender email=billing@acme-invoices.com")
    assert expect.matches(e, {"type": "typed", "field": "Sender email", "value": "billing@acme-invoices.com"})
    assert not expect.matches(e, {"type": "typed", "field": "Sender email", "value": "billing@acme-invoces.com"})
    e = expect.Expect(kind="text", value="Saved")
    assert expect.matches(e, {"type": "screen", "items": [{"text": "Saved", "box": [0, 0, 10, 10], "score": 1}]})
    assert expect.normalize("close tab") == "tab_closed" and expect.normalize("switch_tab") == "tab_open"


async def test_wrong_navigation_click_says_so_and_points_again(log):
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library", say="Click Voice Library on the left.")
    assert await expect.on_wrong_click(sid, {"type": "click", "label": "Pricing", "nav": True}) is True
    spoken = [x for x in log if x[0] == "speak"]
    assert spoken[-1][1] == "Oops, not that one. Click Voice Library on the left."
    assert any(d["ok"] is False for d in pub(log, "feedback"))
    assert pub(log, "point")[-1]["target"] == "Voice Library"


async def test_instruct_tool_sets_the_watch_and_draws_it(log):
    sid = await _call()
    res = await tools.run_tool(sid, "instruct", {"expect": "click", "value": "Voice Library", "_said": "Open Voice Library."})
    assert res["ok"] and "Voice Library" in res["watching_for"]
    point = pub(log, "point")[-1]
    assert point["target"] == "Voice Library" and point["label"] == "Click here"
    assert (await tools.run_tool(sid, "instruct", {"expect": "dance", "value": "x"})).get("error")


async def test_guide_steps_are_drawn_with_a_step_counter(log):
    sid = await _call()
    await tools.run_tool(sid, "select_guide", {"guide_id": "agora-murf-hindi-fix"})
    e = expect.current(sid)
    assert e and e.source == "step" and e.kind == "url" and e.value == "tab=models"
    point = pub(log, "point")[-1]
    assert point["target"].startswith("Models") and point["step"].startswith("Step 1 of")


async def test_old_rule_border_only_when_asked(log, monkeypatch):
    monkeypatch.setattr(get_settings(), "pointer_always", False)
    sid = await _call()
    await tools.run_tool(sid, "select_guide", {"guide_id": "agora-murf-hindi-fix"})
    assert not pub(log, "point")
    assert expect.current(sid) is not None                     # still watched for, just not drawn


# ---------------- a stuck customer gets more help, step by step ----------------

async def test_help_ladder(log, monkeypatch):
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library", say="Click Voice Library on the left.")
    e = expect.current(sid)
    monkeypatch.setattr(actions, "last_action_at", lambda _sid: 0.0)
    e.set_at = time.time() - 9
    await expect.tick(sid)
    assert [d["level"] for d in pub(log, "nudge")] == [1]           # silent: bigger arrow
    talk.get(sid).ai_end = time.time() - 10
    await state.update(sid, {"transcript": []})
    e.set_at = time.time() - 17
    await expect.tick(sid)
    assert any(x[0] == "speak" and "red circle" in x[1] for x in log)
    e.set_at = time.time() - 30
    from app.session import observer
    observer.mem(sid).last_remark = 0
    await state.update(sid, {"transcript": []})                            # (its last line has finished)
    await expect.tick(sid)
    assert any(x[0] == "speak" and x[1].startswith("Let me say it again: Click Voice Library") for x in log)


async def test_wait_pauses_the_ladder():
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library")
    expect.pause(sid, 40)
    assert expect.current(sid).paused_until > time.time() + 30


# ---------------- what the customer did: the AI's memory ----------------

async def test_memory_timeline_and_tabs(monkeypatch):
    sid = await _call()
    _tabs(sid)
    await actions.on_act(sid, {"kind": "click", "label": "Models", "nav": True, "role": "tab"})
    await actions.on_act(sid, {"kind": "typed", "field": "Voice", "value": "en-IN-sa"})
    await actions.on_act(sid, {"kind": "typed", "field": "Voice", "value": "en-IN-samar"})
    await actions.on_act(sid, {"kind": "typed", "field": "API key", "value": "sk-abcdefghijklmnopqrstuvwxyz", "secret": True})
    lines = actions.timeline(sid)
    assert any("clicked tab 'Models'" in l for l in lines)
    assert sum("in 'Voice'" in l for l in lines) == 1 and any("'en-IN-samar'" in l for l in lines)   # typing merged
    assert any("(hidden) in 'API key'" in l for l in lines) and not any("sk-abc" in l for l in lines)
    tl = actions.tabs_line(sid)
    assert "the meeting tab" in tl and "Agent Analytics | Agora Console (in front)" in tl
    from app.llm import prompt
    _, dynamic = await prompt.build_parts(sid)
    assert "OPEN TABS" in dynamic and "RECENT ACTIONS" in dynamic


async def test_websocket_routing_of_extension_events(log, monkeypatch):
    sid = await _call()
    _tabs(sid)
    sess = await state.get_session(sid)
    await expect.from_ai(sid, "tab_closed", "Agent Analytics", then_say="Good.")
    await routes_mod._on_tab(sid, sess, {"kind": "removed", "tabId": 2})
    await _settle()
    assert any(x[0] == "speak" for x in log)
    await expect.from_ai(sid, "click", "Voice Library", then_say="Now pick FALCON.")
    await routes_mod._on_act(sid, {"kind": "click", "pointed": True, "target": "Voice Library", "label": "Voice Library"})
    await _settle()
    assert [x for x in log if x[0] == "speak"][-1][1].endswith("Now pick FALCON.")


# ---------------- the short things first-time users say ----------------

@pytest.mark.parametrize("text,intent", [
    ("ruko ek minute", "wait"), ("रुको", "wait"), ("hold on", "wait"),
    ("samajh nahi aaya", "confused"), ("मुझे समझ नहीं आया", "confused"), ("I don't understand", "confused"),
    ("ho gaya", "done"), ("हो गया", "done"), ("done", "done"),
    ("kahan hai", "where"), ("mujhe dikh nahi raha", "where"), ("कहाँ है?", "where"),
    ("how do I change the voice for the Hindi customers who call us every day", None),
])
def test_intents(text, intent):
    assert intents.classify(text) == intent


@pytest.mark.parametrize("text,yn", [("haan", "yes"), ("haan ji, yahi hai", "yes"), ("yes", "yes"), ("जी हाँ", "yes"),
                                      ("bilkul", "yes"), ("nahi", "no"), ("no, it's different", "no"), ("नहीं", "no"),
                                      ("the bot is slow", None)])
def test_yes_no(text, yn):
    assert intents.yes_no(text) == yn


async def test_wait_and_confused_are_answered_without_the_model(monkeypatch):
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library", say="Click Voice Library on the left.")
    talk.get(sid).customer_end = time.time()
    talk.get(sid).customer_ms = 900
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "ruko ek minute"}])])
    assert out == "Sure, take your time. I'm right here."
    assert expect.current(sid).paused_until > time.time()
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "samajh nahi aaya"}])])
    assert out == "No problem, let me show you. Click Voice Library on the left."


async def test_done_is_checked_against_the_tabs(log):
    sid = await _call()
    _tabs(sid)
    await expect.from_ai(sid, "tab_closed", "Agent Analytics", say="Close the Agent Analytics tab.")
    talk.get(sid).customer_end = time.time()
    talk.get(sid).customer_ms = 900
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "ho gaya"}])])
    assert out == "Not quite yet. Close the Agent Analytics tab."           # it's still open
    actions.mem(sid).tabs.pop(2)
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "ho gaya"}])])
    assert out == ""                                                         # true now: the reaction comes on its own
    await _settle()
    assert any(x[0] == "speak" and x[1].startswith("Yes, that's it!") for x in log)


# ---------------- opening with their ticket ----------------

SAMPLE = ("Subject: Our Hindi voice bot sounds American\n\nHi team, we built a Hindi pizza-ordering voice bot on Agora with "
          "a Murf voice. Our customers in India say it doesn't understand them when they speak Hindi, and it talks with "
          "an American accent. Please help!\n\nPriya, PizzaCo")


async def test_ticket_is_read_before_the_call():
    from app.db import get_db
    pack = await get_db().packs.find_one({"_id": "agora-console"})
    r = await ticket.prepare(pack, SAMPLE, "Priya")
    assert r["guide_id"] == "agora-murf-hindi-fix"
    assert r["summary"].startswith("Our Hindi voice bot sounds American") and "Priya, PizzaCo" not in r["summary"]


async def test_greeting_reads_the_ticket_and_asks(monkeypatch):
    sid = await _call("agora-murf-hindi-fix", ticket_summary="your Hindi bot doesn't understand Hindi and sounds American",
                      phase="confirm")
    text = await language.greeting(await state.get_session(sid))
    assert text.startswith("Hi Priya! I'm the Agora Console AI support engineer")
    assert "We got your ticket: your Hindi bot doesn't understand Hindi and sounds American." in text
    assert text.endswith("Is that the problem?")


async def test_yes_starts_the_fix_at_once(monkeypatch):
    sid = await _call("agora-murf-hindi-fix", ticket_summary="your bot sounds American", phase="confirm",
                      screen_shared=False)
    talk.get(sid).customer_end = time.time()
    talk.get(sid).customer_ms = 900
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "haan ji"}])])
    assert out.startswith("Great, let's fix it together. First, please share your screen")
    assert (await state.get_session(sid))["phase"] == "guide"


async def test_create_session_with_a_ticket():
    res = await routes_mod.create(routes_mod.SessionIn(pack_id="agora-console", customer_name="Priya", ticket=SAMPLE))
    assert res["guide_id"] == "agora-murf-hindi-fix" and res["phase"] == "confirm" and res["ticket_summary"]


# ---------------- instant clips ----------------

async def test_clips_play_on_the_meeting_page_when_ready(log, monkeypatch):
    sid = await _call()
    clips._ready[sid] = {"ok": {"url": "/x.wav", "secs": 1.1, "text": "Yes, that's it!", "lang": "en"}}
    monkeypatch.setattr(hub, "count", lambda _sid, kind: 1)
    assert await clips.play(sid, "ok") == 1.1
    assert any(d["url"] == "/x.wav" for d in pub(log, "clip"))
    assert await clips.play(sid, "wrong") == 0.0                 # not made: the caller speaks it instead
    clips.forget(sid)


async def test_clips_in_hindi_are_written_in_hindi():
    sid = await _call(language="hi")
    assert await clips.phrase(sid, "ok") == "हाँ, बिल्कुल सही!"
