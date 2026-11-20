"""One action at a time, one voice (Rujal, call 8e9b1b94).

"Every step one by one, not together ... only when the person does it, the next prompt"; "it said click the Models tab
when it was already open"; "as soon as I click the wrong thing it should say no, that's wrong"; "another AI voice comes
in"; "if the person is quiet for 7 seconds, are you there?"; "the arrow should show at once".
"""
import asyncio
import time

import pytest

from app.config import get_settings
from app.llm import brain, tools
from app.session import actions, apps, clips, expect, pinpoint, state, talk, voice, walk, watcher
from app.session import routes as routes_mod
from app.ws import hub

GUIDE = "agora-murf-hindi-fix"
LIST = "https://console.agora.io/agents"
BOT = "https://console.agora.io/agents/c0b22e20?sourceTab=my-agents&tab=prompt"
MODELS = "https://console.agora.io/agents/c0b22e20?sourceTab=my-agents&tab=models"


@pytest.fixture
def log(monkeypatch):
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


def spoken(log):
    return [x[1] for x in log if x[0] == "speak"]


def pub(log, name):
    return [x[1] for x in log if len(x) == 2 and x[0] == name]


async def _call(step_index=0, url=LIST):
    s = await state.create_session("agora-console", "Priya", GUIDE, "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "step_index": step_index,
                             "phase": "guide"})
    talk.report(sid, "ai", False)
    await _on(sid, url)
    await state.point_at_step(sid)
    return sid


async def _on(sid, url):
    actions.on_tabs(sid, [
        {"id": 1, "title": "Meet - ImplementAI", "url": f"http://localhost:5173/meet/{sid}", "active": False,
         "windowId": 1, "index": 0},
        {"id": 2, "title": "Agora Console", "url": url, "active": True, "windowId": 1, "index": 1},
        {"id": 3, "title": "Murf API Dashboard", "url": "https://murf.ai/api/dashboard", "active": False,
         "windowId": 1, "index": 2},
    ])
    await apps.on_url(sid, "agora-console", url)


async def click(sid, label, nav=True, role="a"):
    await routes_mod._on_act(sid, {"kind": "click", "label": label, "nav": nav, "role": role})


def _reaction_then(line, rest):
    return any(line == f"{a} {rest}" for a in clips.ACKS["en"]) or line == rest


# ---------------- labels: strict, not "contains" ----------------

def test_a_click_counts_only_for_its_own_button():
    assert walk.same_label("PizzaCo Hindi Bot  Live · 2 days ago", "PizzaCo Hindi Bot")   # the row starts with it
    assert walk.same_label("Open ASR settings", "Open ASR settings|Deepgram - nova-3")
    assert walk.same_label("Models", "Models")
    assert not walk.same_label("Agent Studio", "Agents|My Agents")             # was a match (containment)
    assert not walk.same_label("Settings", "Open ASR settings|Deepgram - nova-3")
    assert not walk.same_label("Model", "Models")
    assert not walk.same_label("Agent", "Re-Publish Agent")
    assert not walk.same_label("Voice", "Voice Library")


# ---------------- what's already done on their page isn't asked again ----------------

async def test_starts_after_what_their_page_already_shows():
    sid = await _call(0, LIST)                     # Agora open, Agents list in front
    e = expect.current(sid)
    assert e.source == "walk" and e.value == "PizzaCo Hindi Bot"
    assert walk.line_for(sid, (await state.get_guide(await state.get_session(sid)))["steps"][0]) == \
        "Click PizzaCo Hindi Bot."
    sid = await _call(0, BOT)                      # the bot's page, Prompt tab
    assert expect.current(sid).value == "Models"
    sid = await _call(1, MODELS)                   # step 2 with the Models tab already open: never "click Models"
    assert expect.current(sid).value == "Open ASR settings|Deepgram - nova-3"


# ---------------- right, ahead, wrong ----------------

async def test_a_right_click_gets_one_line_reaction_and_the_next_action(log):
    sid = await _call(0, LIST)
    log.clear()
    await click(sid, "PizzaCo Hindi Bot  Live · 2 days ago")
    said = spoken(log)
    assert len(said) == 1 and _reaction_then(said[0], "Click the Models tab at the top.")
    assert expect.current(sid).value == "Models"
    assert pub(log, "feedback")[-1]["ok"] is True
    assert not pub(log, "clip")                    # one call voice: nothing played on the page itself


async def test_a_later_action_skips_ahead(log):
    sid = await _call(1, BOT)                      # step 2, waiting for "Click the Models tab"
    assert expect.current(sid).value == "Models"
    log.clear()
    await click(sid, "Open ASR settings", nav=False, role="button")
    assert len(spoken(log)) == 1 and spoken(log)[0].endswith("Now set Language to Hindi (India).")
    assert expect.current(sid).kind == "typed"


async def test_a_wrong_click_gets_no_and_the_arrow_never_praise(log):
    sid = await _call(0, LIST)
    log.clear()
    await click(sid, "ImplementAI Escalation")
    assert spoken(log) == ["No, that's not it. Click PizzaCo Hindi Bot."]
    assert pub(log, "feedback")[-1]["ok"] is False
    assert pub(log, "point")[-1]["target"] == "PizzaCo Hindi Bot"            # shown where the right one is
    await click(sid, "Agent Analytics")                                     # again within 4 s: not twice
    assert len(spoken(log)) == 1
    assert expect.current(sid).value == "PizzaCo Hindi Bot"                # still waiting for the same action


async def test_clicks_that_are_fine_get_nothing(log):
    sid = await _call(1, MODELS)                   # waiting for the ASR sliders
    log.clear()
    await click(sid, "Models", role="tab")         # an action already behind them
    await click(sid, "Close", nav=False, role="button")      # harmless on this page (ok_clicks)
    await click(sid, "Some text", nav=False, role="div")     # not a button or a link
    assert spoken(log) == []


async def test_no_while_they_are_talking_waits(log):
    sid = await _call(0, LIST)
    talk.report(sid, "customer", True)
    log.clear()
    await click(sid, "ImplementAI Escalation")
    assert spoken(log) == []
    talk.report(sid, "customer", False, ms=900)


async def test_typing_the_value_is_the_action_and_shows_a_copy_card(log):
    sid = await _call(3, MODELS)                   # step 4: voice and locale in Agora
    await click(sid, "Open TTS settings", nav=False, role="button")
    e = expect.current(sid)
    assert e.kind == "typed" and e.value == "Voice=en-IN-samar"            # the page's "Type this" card + Copy
    log.clear()
    await routes_mod._on_act(sid, {"kind": "typed", "field": "Voice", "value": "en-IN-sa"})
    assert spoken(log) == []                       # not all of it yet
    await routes_mod._on_act(sid, {"kind": "typed", "field": "Voice", "value": "en-IN-samar"})
    assert len(spoken(log)) == 1 and spoken(log)[0].endswith("Now in the Locale box, type hi-IN.")
    assert expect.current(sid).value == "Locale=hi-IN"


async def test_the_last_action_lets_the_step_say_whats_next_once(log):
    sid = await _call(0, BOT)                      # waiting for "Click the Models tab"
    log.clear()
    await click(sid, "Models", role="tab")
    assert spoken(log) == []                       # the step's own check says what's next
    await _on(sid, MODELS)                         # the address now has ?tab=models: step 1 done
    for _ in range(60):
        if sid not in watcher._busy and spoken(log):
            break
        await asyncio.sleep(0.05)
    said = spoken(log)
    assert len(said) == 1 and _reaction_then(said[0], "Click the sliders icon on the ASR row, the Deepgram one.")


async def test_the_next_app_is_one_action_then_its_page(log):
    sid = await _call(2, MODELS)                   # step 3 happens in Murf; Agora is in front
    e = expect.current(sid)
    assert e.kind == "tab_open" and walk.current(sid)["say"] == "Go to the Murf tab."
    log.clear()
    actions.on_tabs(sid, [{"id": 3, "title": "Murf", "url": "https://murf.ai/api/dashboard", "active": True,
                           "windowId": 1, "index": 2}])
    await routes_mod._on_tab(sid, await state.get_session(sid),
                             {"kind": "activated", "tabId": 3, "url": "https://murf.ai/api/dashboard", "title": "Murf"})
    said = spoken(log)
    assert len(said) == 1 and _reaction_then(said[0], "Click Voice Library on the left.")


# ---------------- one voice ----------------

async def test_a_line_that_is_out_of_date_is_not_said(log):
    sid = await _call(0, LIST)
    log.clear()
    await voice.say(sid, "Click PizzaCo Hindi Bot.", still=lambda: False)
    assert spoken(log) == []
    sess = await state.get_session(sid)
    assert not any(line["text"] == "Click PizzaCo Hindi Bot." for line in sess["transcript"])


async def test_a_dropped_reply_is_not_on_screen_and_sets_nothing(log, monkeypatch):
    sid = await _call(0, LIST)

    async def reply(sid_, user_text, event):
        yield "Click the Models tab. "
        yield "Then wait."
    monkeypatch.setattr(brain, "_scripted", reply)
    started = time.time() - 1
    voice.claim(sid, voice.P_STEP, "step")             # something else spoke after this reply started
    said = await voice.say_stream(sid, brain.respond(sid, [{"role": "user", "content": "[Event] x"}], event=True),
                                  who="keep", started=started)
    assert said == ""
    sess = await state.get_session(sid)
    assert not any("Models tab" in line["text"] for line in sess["transcript"] if line["role"] == "ai")
    token = voice._stream.set({"said": [], "dropped": True})
    try:
        res = await tools.run_tool(sid, "instruct", {"expect": "click", "value": "Models"})
    finally:
        voice._stream.reset(token)
    assert res["ok"] is False and expect.current(sid).value == "PizzaCo Hindi Bot"


def test_two_actions_in_one_sentence_say_only_the_first():
    one = brain._one_action
    assert one("Now open the Models tab, then the sliders icon on the Murf row.") == "Now open the Models tab. "
    assert one("Click the sliders on the ASR row and set Language to Hindi.") == "Click the sliders on the ASR row. "
    assert one("Okay, click Models.") == "Okay, click Models."
    assert one("Set Voice and Locale.") == "Set Voice and Locale."


def test_one_call_voice_by_default():
    assert get_settings().instant_clips is False and not clips.enabled()


# ---------------- quiet, arrow ----------------

async def test_are_you_there_once_after_7_s_of_no_talk_and_no_clicks(log, monkeypatch):
    sid = await _call(0, LIST)
    e = expect.current(sid)
    monkeypatch.setattr(actions, "last_action_at", lambda _sid: 0.0)
    await state.update(sid, {"transcript": []})
    t = talk.get(sid)
    e.set_at = t.ai_end = time.time() - 5
    log.clear()
    await expect.tick(sid)
    assert spoken(log) == []                       # 5 s: not yet
    e.set_at = t.ai_end = time.time() - 8
    await expect.tick(sid)
    assert spoken(log) == ["Are you there?"]
    from app.session import observer
    observer.mem(sid).last_remark = 0
    await state.update(sid, {"transcript": []})
    e.set_at = t.ai_end = time.time() - 8
    await expect.tick(sid)
    assert spoken(log).count("Are you there?") == 1                         # once per instruction


async def test_a_click_a_moment_ago_means_they_are_there(log):
    sid = await _call(0, LIST)
    e = expect.current(sid)
    await state.update(sid, {"transcript": []})
    e.set_at = talk.get(sid).ai_end = time.time() - 9
    await actions.on_act(sid, {"kind": "click", "label": "Search", "nav": False, "role": "div"})
    log.clear()
    await expect.tick(sid)
    assert "Are you there?" not in spoken(log)


async def test_the_arrow_appears_as_the_line_starts(log):
    sid = await _call(0, LIST)
    log.clear()

    async def line_starts():
        await asyncio.sleep(0.15)
        talk.report(sid, "ai", True)               # the meeting page hears the AI start
    asyncio.get_running_loop().create_task(line_starts())
    t0 = time.time()
    await pinpoint.show_after_speaking(sid, "PizzaCo Hindi Bot")
    took = time.time() - t0
    assert pub(log, "point") and took < 0.5        # not after the line ends (+0.7 s)
    talk.report(sid, "ai", False, ms=0)
