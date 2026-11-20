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


async def _no_wait(sid, max_s=1.2):
    return None


def pub(log, name):
    """The data of every published event called `name`, in order."""
    return [x[1] for x in log if len(x) == 2 and x[0] == name]


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0.01)


# ---------------- the bug Rujal hit: "close the tab", closed, and the AI stayed silent ----------------

async def test_closing_the_tab_the_ai_asked_for_gets_an_instant_reaction(log, monkeypatch):
    monkeypatch.setattr(get_settings(), "pointer_always", True)        # (drawn: to check the red tab too)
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
    assert spoken[-1][1].startswith("Hmm, nice.")         # no clips (no Murf key): the ack is spoken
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
    monkeypatch.setattr(expect, "_settled", _no_wait)
    ev = await actions.on_tab(sid, {"kind": "activated", "tabId": 3, "windowId": 1, "title": "Murf API Dashboard",
                                    "url": "https://murf.ai/api/dashboard"})
    assert await expect.on_event(sid, ev) is True
    await _settle()
    texts = [x[1] for x in log if x[0] == "speak"]
    assert texts[0] == "Hmm, nice." and texts[-1] == "Now click Models at the top."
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


async def test_instruct_tool_sets_the_watch_conversationally(log):
    sid = await _call()
    res = await tools.run_tool(sid, "instruct", {"expect": "click", "value": "Voice Library", "_said": "Open Voice Library."})
    assert res["ok"] and "Voice Library" in res["watching_for"]
    assert not pub(log, "point") and pub(log, "unpoint")               # normal flow: nothing drawn, old pointer gone
    assert await expect.show_now(sid)                                   # they need to see it -> drawn
    point = pub(log, "point")[-1]
    assert point["target"] == "Voice Library" and point["label"] == "Click here"
    assert (await tools.run_tool(sid, "instruct", {"expect": "dance", "value": "x"})).get("error")
    assert "noticed by itself" in (await tools.run_tool(sid, "instruct", {"expect": "click", "value": "Present now"}))["error"]


async def test_guide_steps_are_drawn_with_a_step_counter(log, monkeypatch):
    monkeypatch.setattr(get_settings(), "pointer_always", True)
    from app.session import apps
    sid = await _call()
    _tabs(sid)
    await apps.on_url(sid, "agora-console", "https://console.agora.io/agents")    # on Agora, the Agents list
    actions.mem(sid).tabs[2]["url"] = "https://console.agora.io/agents"
    await tools.run_tool(sid, "select_guide", {"guide_id": "agora-murf-hindi-fix"})
    e = expect.current(sid)
    # One action at a time: Agora is open and Agents too (the address), so the bot is the first thing left to do.
    assert e and e.source == "walk" and e.kind == "click" and e.value == "PizzaCo Hindi Bot"
    point = pub(log, "point")[-1]
    assert point["target"] == "PizzaCo Hindi Bot" and point["step"].startswith("Step 1 of")


async def test_conversational_by_default_guide_steps_not_drawn(log):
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
    t = talk.get(sid)
    e.set_at = t.ai_end = time.time() - 5                               # the AI stopped talking 5 s ago
    await expect.tick(sid)
    assert not pub(log, "nudge") and not pub(log, "point")             # conversational: nothing drawn yet
    await state.update(sid, {"transcript": []})
    e.set_at = t.ai_end = time.time() - 11
    await expect.tick(sid)                                              # 7 s of no talk and no clicks
    assert any(x[0] == "speak" and x[1] == "Are you there?" for x in log)
    assert not pub(log, "point")
    from app.session import observer
    observer.mem(sid).last_remark = 0
    await state.update(sid, {"transcript": []})
    e.set_at = t.ai_end = time.time() - 11
    await expect.tick(sid)                                              # stuck: now it's shown, and said
    assert any(x[0] == "speak" and x[1].startswith("Let me show you on your screen: the red circle. Click Voice")
               for x in log)
    assert pub(log, "point")[-1]["target"] == "Voice Library"
    e.set_at = t.ai_end = time.time() - 21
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
    assert any(x[0] == "speak" and x[1].startswith("Hmm, nice.") for x in log)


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
    clips._ready[sid] = {"ok0": {"url": "/x.wav", "secs": 1.1, "text": "Hmm, nice.", "lang": "en"}}
    monkeypatch.setattr(hub, "count", lambda _sid, kind: 1)
    assert await clips.play(sid, "ok") == 1.1
    assert any(d["url"] == "/x.wav" for d in pub(log, "clip"))
    assert await clips.play(sid, "wrong") == 0.0                 # not made: the caller speaks it instead
    clips.forget(sid)


async def test_clips_in_hindi_are_written_in_hindi():
    sid = await _call(language="hi")
    assert await clips.phrase(sid, "ok") == "हम्म, बढ़िया।"


# ---------------- under a second: prepared lines, taking the lead, no thinking aloud ----------------

async def test_prepared_line_is_played_by_the_meeting_page(log, monkeypatch):
    sid = await _call()
    monkeypatch.setattr(hub, "count", lambda _sid, kind: 1)
    clips._lines[sid] = {"Correct! Click Models.": {"url": "/line.wav", "secs": 1.5, "lang": "en"}}
    await voice.say_fast(sid, "Correct! Click Models.")
    assert pub(log, "clip")[-1]["url"] == "/line.wav"
    assert not [x for x in log if x[0] == "speak"]                     # not through Agora
    assert talk.get(sid).clip_until > time.time() + 1                   # the AI counts as talking meanwhile
    talk.get(sid).clip_until = 0
    await voice.say_fast(sid, "Something new.")                         # not prepared: Agora says it
    assert [x for x in log if x[0] == "speak"][-1][1] == "Something new."
    clips.forget(sid)


async def test_prepared_then_say_is_heard_at_once(log, monkeypatch):
    sid = await _call()
    _tabs(sid)
    monkeypatch.setattr(hub, "count", lambda _sid, kind: 1)
    await expect.from_ai(sid, "tab_closed", "Agent Analytics", then_say="Now open the Agents tab.")
    clips._lines[sid] = {"Hmm, nice. Now open the Agents tab.": {"url": "/then.wav", "secs": 2.0, "lang": "en"}}
    ev = await actions.on_tab(sid, {"kind": "removed", "tabId": 2})
    assert await expect.on_event(sid, ev)
    await _settle()
    assert pub(log, "clip")[-1]["url"] == "/then.wav" and not [x for x in log if x[0] == "speak"]
    clips.forget(sid)


async def test_warm_next_prepares_the_likely_lines(monkeypatch):
    sid = await _call("agora-murf-hindi-fix")
    made = []

    async def warm(sid_, text):
        made.append(text)
    monkeypatch.setattr(clips, "warm", warm)
    monkeypatch.setattr(clips, "enabled", lambda: True)
    from app.session import apps
    apps.forget(sid)
    await expect.warm_next(sid)
    assert "Hmm, nice. Click the sliders on the ASR row, set Language to Hindi." in made        # the next step
    assert "Open PizzaCo Hindi Bot, then the Models tab." in made                              # after "not that one"
    assert any(t.startswith("That's Murf. Go to the Agora Console tab.") for t in made)       # wrong tab


async def test_quiet_customer_the_ai_takes_the_lead(log, monkeypatch):
    sid = await _call("agora-murf-hindi-fix")
    await expect.clear(sid)
    monkeypatch.setattr(actions, "last_action_at", lambda _sid: 0.0)
    await state.update(sid, {"transcript": [{"ts": time.time() - 8, "role": "ai", "text": "Hi Priya!"}]})
    talk.get(sid).ai_end = time.time() - 6
    talk.get(sid).customer_end = 0
    await expect.drive(sid)
    spoken = [x[1] for x in log if x[0] == "speak"]
    # One action at a time: the first one not done yet (no tabs known: open Agora Console), not the whole step.
    assert spoken and spoken[-1] == ("Let's continue. Now open Agora Console, console.agora.io, in a new tab: the plus "
                                     "sign at the top of your browser.")
    assert expect.current(sid) is not None                             # and it's drawn + watched for
    await expect.drive(sid)                                            # not again after its own line right away
    assert len([x for x in log if x[0] == "speak"]) == 1


async def test_quiet_after_is_that_the_problem_asks_again(log, monkeypatch):
    sid = await _call("agora-murf-hindi-fix", phase="confirm", ticket_summary="your bot sounds American")
    monkeypatch.setattr(actions, "last_action_at", lambda _sid: 0.0)
    await state.update(sid, {"transcript": [{"ts": time.time() - 9, "role": "ai", "text": "... Is that the problem?"}]})
    talk.get(sid).ai_end = time.time() - 6
    await expect.drive(sid)
    assert [x[1] for x in log if x[0] == "speak"][-1] == "Is that the problem? Just say yes or no."


async def test_rejoining_a_finished_call_helps_again(monkeypatch):
    sid = await _call("agora-murf-hindi-fix")
    await state.update(sid, {"mode": "done", "agent_id": None, "step_index": 9})
    sess = await routes_mod._reopen(sid, await state.get_session(sid))
    assert sess["mode"] == "guiding" and sess["step_index"] == 0


def test_plan_sentences_are_never_spoken():
    s = brain._Sentences()
    out = s.feed("Hindi-speaking guide. Current step 1: open the Models tab. ")
    out += s.feed("पहले Models टैब खोलिए। ")
    assert [x.strip() for x in out] == ["पहले Models टैब खोलिए।"]      # the plan sentences are dropped
    assert s.feed("Click Models") == [] and s.flush().strip() == "Click Models"


async def test_instant_filler_before_claude(monkeypatch):
    sid = await _call("agora-murf-hindi-fix")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    notes = []

    async def fake_claude(sid_, sess, messages):
        notes.append(str(messages[-1]["content"]))
        yield "The Models tab is at the top."
    monkeypatch.setattr(brain, "_claude", fake_claude)
    talk.get(sid).customer_end = time.time()
    talk.get(sid).customer_ms = 1200
    chunks = [c async for c in brain.respond(sid, [{"role": "user", "content": "can you explain the models tab please"}])]
    assert chunks[0].strip() in ("Okay.", "Sure.", "Right.") and chunks[1] == "The Models tab is at the top."
    assert "go straight to the answer" in notes[0]


# ---------------- one voice at a time ----------------

def test_one_voice_per_moment():
    from app.session import voice as v
    sid = "claims-test"
    v._claims.pop(sid, None)
    assert v.claim(sid, v.P_REACT, "done")
    assert v.claim(sid, v.P_REACT, "done")                     # its own follow-up: same moment
    assert not v.claim(sid, v.P_REACT, "tab")                  # another reaction to the same moment
    assert not v.claim(sid, v.P_FOLLOW, "ladder")              # a lower priority waits
    assert v.claim(sid, v.P_STEP, "step")                      # the guide moving on always speaks
    assert not v.claim(sid, v.P_REACT, "click")
    t0 = time.time() - 10
    assert v.spoken_since(sid, t0, "pause-check") and not v.spoken_since(sid, time.time(), "x")


async def test_a_slow_follow_up_is_dropped_if_something_else_spoke(log):
    from app.session import voice as v
    sid = await _call()
    started = time.time()

    async def slow():
        v.claim(sid, v.P_STEP, "step")                         # the guide moved on while Claude was writing
        yield "Now click Models. "
    said = await v.say_stream(sid, slow(), who="click", priority=v.P_REACT, started=started)
    assert said == "" and not [x for x in log if x[0] == "speak"]


# ---------------- their hand left the mouse: check ----------------

async def test_pause_after_doing_something_checks_and_guides(log, monkeypatch):
    sid = await _call()
    _tabs(sid)
    await expect.from_ai(sid, "click", "Voice Library", say="Click Voice Library on the left.")
    notes = []

    async def respond(sid_, messages, event=False):
        notes.append(messages[-1]["content"])
        yield "Not yet: the Voice Library button is in the left menu. "
    monkeypatch.setattr(brain, "respond", respond)
    await actions.on_act(sid, {"kind": "click", "label": "Pricing", "nav": False})
    await expect.on_pause(sid, 2400)
    await _settle()
    checks = [n for n in notes if "just stopped" in n]          # (other tests' background reactions may land here)
    assert len(checks) == 1 and "clicked 'Pricing'" in checks[0] and "Click Voice Library" in checks[0]
    assert [x for x in log if x[0] == "speak"][-1][1].startswith("Not yet")
    await expect.on_pause(sid, 2400)                            # not again right away
    assert len([n for n in notes if "just stopped" in n]) == 1


async def test_pause_with_only_mouse_movement_means_they_are_looking_for_it(log):
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library", say="Click Voice Library on the left.")
    await expect.on_pause(sid, 800)                             # a short move: nothing
    assert not pub(log, "point")
    await expect.on_pause(sid, 3200)                            # moving around for 3 s, nothing clicked
    assert pub(log, "point")[-1]["target"] == "Voice Library"
    assert [x for x in log if x[0] == "speak"][-1][1] == "Looking for it? Click Voice Library on the left."


async def test_pause_when_it_is_visibly_done_completes_it(log):
    sid = await _call()
    _tabs(sid)
    await expect.from_ai(sid, "tab_closed", "Agent Analytics", then_say="Now open the Agents tab.")
    await actions.on_act(sid, {"kind": "click", "label": "x", "nav": False})
    actions.mem(sid).tabs.pop(2)                                # closed, but the close event never came
    await expect.on_pause(sid, 1500)
    await _settle()
    assert [x for x in log if x[0] == "speak"][-1][1] == "Hmm, nice. Now open the Agents tab."


async def test_hand_on_the_mouse_keeps_the_ai_quiet(log):
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library", say="Click Voice Library on the left.")
    e = expect.current(sid)
    await actions.on_act(sid, {"kind": "busy"})
    assert actions.busy(sid)
    e.set_at = talk.get(sid).ai_end = time.time() - 30
    e.level = 1
    await expect.tick(sid)
    # Rujal (8e9b1b94): no talk and no clicks for 7 s -> "Are you there?", even with the mouse moving. The help ladder
    # itself stays quiet while their hand is busy.
    assert [x[1] for x in log if x[0] == "speak"] == ["Are you there?"]
    from app.session import observer
    observer.mem(sid).last_remark = 0
    await state.update(sid, {"transcript": []})
    e.set_at = talk.get(sid).ai_end = time.time() - 30
    await expect.tick(sid)
    assert [x[1] for x in log if x[0] == "speak"] == ["Are you there?"]     # asked once; nothing more while busy
    await actions.on_act(sid, {"kind": "idle", "busy_ms": 500})
    assert not actions.busy(sid)


# ---------------- popups ----------------

async def test_popup_with_the_awaited_button_says_click_it_there(log):
    sid = await _call("agora-murf-hindi-fix")
    await expect.set_expect(sid, "click", "Re-Publish Agent", target="Re-Publish Agent", say="Click Re-Publish Agent.",
                            source="step", step_index=0)
    assert await expect.on_event(sid, {"type": "click", "label": "Re-Publish Agent"}) is False
    assert expect.current(sid) is not None                     # a guide step's click keeps waiting for the step
    await expect.on_dialog(sid, "Re-Publish Agent?", ["Cancel", "Re-Publish Agent"])
    assert [x for x in log if x[0] == "speak"][-1][1] == 'In the box that opened, click "Re-Publish Agent".'


async def test_popup_without_it_says_nothing(log):
    sid = await _call()
    await expect.from_ai(sid, "click", "Voice Library")
    await expect.on_dialog(sid, "Cookies", ["Accept all", "Reject"])
    assert not [x for x in log if x[0] == "speak"]


# ---------------- smaller fixes seen in the live call ----------------

async def test_text_already_on_screen_proves_nothing(log):
    sid = await _call()
    from app.vision import ocr
    ocr.put_latest(sid, {"ts": time.time(), "text": "Hindi", "items": [{"text": "Hindi", "box": [0, 0, 10, 10],
                                                                       "score": 1}], "jpeg": b"", "w": 100, "h": 100})
    await expect.from_ai(sid, "text", "Hindi")
    e = expect.current(sid)
    assert e.present_at_set and not expect.matches(e, {"type": "screen", "items": [{"text": "Hindi", "box": [0, 0, 1, 1]}]})


async def test_a_click_on_the_guides_way_is_not_wrong(log):
    sid = await _call("agora-murf-hindi-fix", step_index=2)    # step 3: Murf voice library (ok: Streaming Voices)
    await expect.from_ai(sid, "click", "FALCON 2", say="Pick the FALCON tab.")
    assert await expect.on_wrong_click(sid, {"type": "click", "label": "Streaming Voices", "nav": True}) is False


def test_keyframe_diff():
    from app.session import keyframes
    d = keyframes.diff("Models\nLanguage: English (US)\nSave", "Models\nLanguage: Hindi (India)\nSave")
    assert d == {"added": ["Language: Hindi (India)"], "removed": ["Language: English (US)"]}
    assert "now shows" in keyframes.describe_change({"text": "Agents\nModels"}, "Agents\nVoice Library")


async def test_screen_memory_keeps_moments(log):
    sid = await _call()
    from app.session import keyframes
    from app.vision import ocr
    ocr.put_latest(sid, {"ts": time.time(), "text": "Agents\nPizzaCo Hindi Bot", "items": [], "jpeg": b"x", "w": 1, "h": 1})
    a = await keyframes.capture(sid, "instruction")
    assert await keyframes.capture(sid, "instruction") is a     # same screen, same reason: kept once
    ocr.put_latest(sid, {"ts": time.time(), "text": "Models\nASR", "items": [], "jpeg": b"y", "w": 1, "h": 1})
    b = await keyframes.capture(sid, "pause")
    assert b is not a and [k["why"] for k in keyframes.listing(sid)][-2:] == ["instruction", "pause"]


async def test_filler_then_no_second_yes():
    s = brain._Sentences(drop_ack=True)
    assert [x.strip() for x in s.feed("Yes. Click the sliders icon. ")] == ["Click the sliders icon."]


async def test_show_me_phrases_count_as_confused():
    for t in ("dikha ke kar", "show me", "mujhe properly samjha", "guide kar na", "दिखाओ"):
        assert intents.classify(t) == "confused", t


# ---------------- think first: a plan when there's no guide ----------------

async def test_no_guide_the_ai_plans_the_fix_and_follows_it(monkeypatch):
    sid = await _call(None, pack="invoiceflow", account="acme")
    from app.agents import plan as planner
    from app.agents import llm as agents_llm

    async def fake_ask(model_cls, system, content, **kw):
        assert "WHAT THE CUSTOMER SAID" in content
        return planner.Plan(title="Turn on automatic reminders", cause="Reminders are off in Settings.", steps=[
            planner.PlanStep(title="Open Settings", instruction="Click Settings in the left menu.", target_text="Settings"),
            planner.PlanStep(title="Turn on reminders", instruction="Switch on Automatic reminders.",
                             target_text="Automatic reminders", success_text="Reminders on")])
    monkeypatch.setattr(agents_llm, "ask", fake_ask)
    monkeypatch.setattr(agents_llm, "enabled", lambda: True)
    gid = await planner.make_plan(sid, "my customers never get payment reminders, how do I send them")
    sess = await state.get_session(sid)
    assert gid == f"plan-{sid}" and sess["guide_id"] == gid
    e = expect.current(sid)
    assert e and e.source == "step" and e.value == "Settings"
    res = await routes_mod.session_guide(sid)
    assert res["generated"] and len(res["steps"]) == 2
    from app.packs import routes as pack_routes
    listed = await pack_routes.get_pack("invoiceflow")
    assert gid not in [g["_id"] for g in listed["guides"]]      # a per-call plan isn't offered to others


async def test_rag_finds_clear_matches_only():
    from app.packs import docs
    hits = await docs.relevant("invoiceflow", "invoices are not being delivered to customers email sender domain")
    assert hits and all("score" in h for h in hits)
    assert await docs.relevant("invoiceflow", "what is the weather like on mars today") == []


async def test_looking_back_finds_the_earlier_screen(log):
    sid = await _call()
    from app.session import keyframes
    from app.vision import ocr
    ocr.put_latest(sid, {"ts": time.time(), "text": "Models\nASR\nLanguage: English (US)", "items": [], "jpeg": b"x",
                         "w": 1, "h": 1})
    await keyframes.capture(sid, "instruction", "click 'Open ASR settings'")
    ocr.put_latest(sid, {"ts": time.time(), "text": "Voice Library\nFALCON\nHindi", "items": [], "jpeg": b"y", "w": 1, "h": 1})
    await keyframes.capture(sid, "page")
    found = await keyframes.search(sid, "what language was it set to before")
    assert found and any("Language: English (US)" in x for x in found[0]["lines"])
    res = await tools.run_tool(sid, "recall_screen", {"query": "FALCON"})
    assert res["moments"][0]["why"] == "page"
