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
    assert e.kind == "tab_open" and walk.current(sid)["say"].startswith("Go to the Murf tab: the ")
    assert walk.current(sid)["say"].endswith("tab from the left, at the top of your browser.")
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


# ---------------- call bf5ec77d: the floating call box, short words, pointing after the guide ----------------

async def test_the_floating_call_box_is_not_a_page_they_are_on():
    sid = await _call(0, LIST)
    assert apps.current(sid) == "agora"
    await apps.on_url(sid, "agora-console", "about:blank")          # the box got focus / its snapshot came in
    assert apps.current(sid) == "agora"
    assert await actions.on_tab(sid, {"kind": "activated", "tabId": 9, "url": "about:blank", "title": ""}) is None
    actions.on_tabs(sid, [{"id": 9, "title": "", "url": "about:blank", "active": True, "windowId": 5, "index": 0},
                          {"id": 2, "title": "Agora Console", "url": LIST, "active": True, "windowId": 1, "index": 1}])
    assert actions.active_tab(sid)["url"] == LIST


async def test_screen_words_dont_override_the_tab_address():
    sid = await _call(2, "https://murf.ai/api/dashboard")           # on Murf (tab address)
    assert apps.current(sid) == "murf"
    await apps.on_text(sid, "agora-console", "TTS\nMurf only supports BYOK\nTTS params JSON\nRefine the preview voice")
    await asyncio.sleep(0.8)
    assert apps.current(sid) == "murf"                              # (was: "Agora" from a shared screen's words)


async def test_short_known_words_are_answered_even_without_a_voice_on_the_mic(monkeypatch):
    sid = await _call(0, LIST)
    seen = []

    async def intent_turn(sid_, sess, intent, messages):
        seen.append(intent)
        return "Not yet. Click PizzaCo Hindi Bot.", messages
    monkeypatch.setattr(brain, "_intent_turn", intent_turn)
    monkeypatch.setattr(talk, "spoke_recently", lambda _sid: False)  # the page heard no voice
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "k. Done."}])]
    assert seen == ["done"] and out == ["Not yet. Click PizzaCo Hindi Bot."]


def test_hindi_and_hinglish_ask_to_point():
    from app.session import intents
    assert pinpoint.pinpoint_request("मुझे दिख रहा नहीं, आप पॉइंट कर सकते हो?") == (True, "")
    assert intents.classify("point karo na") == "where"
    assert pinpoint.pinpoint_request("phone number kahan hai") == (True, "phone number")
    assert pinpoint.pinpoint_request("फोन नंबर कहाँ है?") == (True, "फोन नंबर")
    assert intents.classify("कहाँ पे है वो?") == "where"                # (the short form: the intent says it)


async def test_pointing_still_works_after_the_guide_is_done(log, monkeypatch):
    from app.vision import ocr
    from tests.helpers import screen
    sid = await _call(0, LIST)
    await state.update(sid, {"mode": "done", "focus_target": "Phone Numbers", "language": "hi"})
    await ocr.store_frame(sid, screen(["Agents", "Phone Numbers", "Model Credentials"]))
    shown = []

    async def show_after(sid_, label, why="asked"):
        shown.append(label)
    monkeypatch.setattr(pinpoint, "show_after_speaking", show_after)
    monkeypatch.setattr(talk, "spoke_recently", lambda _sid: True)
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "मुझे दिख रहा नहीं, आप पॉइंट कर सकते हो?"}])]
    await asyncio.sleep(0.05)
    assert out and shown == ["Phone Numbers"]


async def test_a_prepared_line_with_its_own_reaction_gets_no_second_one(log):
    sid = await _call(0, LIST)
    e = await expect.from_ai(sid, "text", "Agents", say="Click Present now.", then_say="Great. Click Agents.")
    log.clear()
    await expect.react_done(sid, e)
    assert spoken(log) and spoken(log)[0] == "Great. Click Agents."           # (was "Hmm, nice. Great. Click ...")


async def test_two_signals_for_one_move_say_the_next_action_once(log):
    sid = await _call(0, LIST)
    log.clear()
    assert await walk.resume(sid, "Nice. ")
    assert not await walk.resume(sid)                                   # a moment later: not again
    assert spoken(log) == ["Nice. Click PizzaCo Hindi Bot."]


async def test_it_looks_at_the_screen_before_saying_an_action():
    from app.vision import ocr
    from tests.helpers import screen
    s = await state.create_session("agora-console", "Priya", GUIDE, "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide"})
    await _on(sid, "https://console.agora.io/")                       # Agora home: the address proves nothing
    await ocr.store_frame(sid, screen(["PizzaCo Hindi Bot", "ImplementAI Escalation", "Agent ID"]))
    await state.point_at_step(sid)
    assert expect.current(sid).value == "PizzaCo Hindi Bot"            # the list is on screen: past "click Agents"


# ---------------- call 8cdfcfff: see the page first (fields), never "No" in a form, survive a reload ----------------

def _snap(url, items):
    return {"url": url, "title": "PizzaCo Hindi Bot | Agora Console", "items": items}


TTS_PANEL = [{"t": "TTS", "b": [1300, 20, 40, 20]},
             {"t": "Refine the preview voice, pacing, and sample delivery.", "b": [1300, 50, 400, 16]},
             {"t": "Murf only supports BYOK", "b": [1300, 90, 200, 16]},
             {"t": "en-IN-samar", "b": [1300, 300, 400, 30], "f": "Voice", "v": 1, "k": "input"},
             {"t": "hi-IN", "b": [1300, 400, 400, 30], "f": "Locale", "v": 1, "k": "input"}]


async def test_boxes_already_filled_mean_the_step_is_done(log, monkeypatch):
    from app.integrations import murf
    from app.vision import dom

    async def catalog(voice, locale):              # Murf's catalog (no key in tests): this voice speaks Hindi
        return {"voice": voice, "locale": locale, "ok": voice == "en-IN-samar" and locale == "hi-IN"}
    monkeypatch.setattr(murf, "check", catalog)
    sid = await _call(3, MODELS)                   # step 4: voice and locale in Agora, waiting for the sliders
    assert expect.current(sid).value == "Open TTS settings|Murf - FALCON"
    log.clear()

    async def panel_opens():                       # the extension's view of the page, ~0.3 s after the click
        await asyncio.sleep(0.3)
        await dom.on_snapshot(sid, _snap(MODELS, TTS_PANEL))           # both boxes are already right
    asyncio.get_running_loop().create_task(panel_opens())
    await click(sid, "Open TTS settings", nav=False, role="button")
    for _ in range(80):
        if spoken(log) and sid not in watcher._busy:
            break
        await asyncio.sleep(0.05)
    said = spoken(log)
    assert said == ["The voice is already Hindi. Close this panel with the X at the top right."], said
    assert (await state.get_session(sid))["step_index"] == 4


async def test_clicking_into_a_box_is_never_no(log):
    from app.vision import dom
    sid = await _call(3, MODELS)
    await dom.on_snapshot(sid, _snap(MODELS, TTS_PANEL[:3] + [
        {"t": "", "b": [1300, 300, 400, 30], "f": "Voice", "v": 0, "k": "input"}]))
    walk._set(sid, {"step": 3, "i": 3, "say": "In the Voice box, type en-IN-samar.",
                    "title": "Put the Hindi voice and locale in Agora"})
    log.clear()
    await click(sid, "en-IN-samar", nav=False, role="div")
    await click(sid, "Credential", nav=False, role="button")
    assert not [t for t in spoken(log) if t.startswith("No,")]


async def test_where_we_are_survives_a_server_reload():
    sid = await _call(0, BOT)                      # waiting for the Models tab (action 4 of step 1)
    await asyncio.sleep(0.05)                      # (saved in the session in the background)
    assert walk.current(sid)["i"] == 3
    walk._cur.pop(sid)                             # the server reloaded: memory gone
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    await _on(sid, LIST)                           # (and the address no longer proves it)
    await walk.begin(sid, sess, guide, guide["steps"][0], 0)
    assert walk.current(sid)["i"] == 3             # never back to "Click Agents"


def test_the_voice_comes_from_the_box_not_the_page_text():
    from app.agora import connector
    items = [{"text": "Voice", "box": [0, 0, 1, 1]}, {"text": "Custom", "box": [0, 0, 1, 1]},
             {"text": "Base URL", "box": [0, 0, 1, 1]},
             {"text": "en-IN-samar", "box": [0, 0, 1, 1], "field": "Voice", "has_value": 1},
             {"text": "hi-IN", "box": [0, 0, 1, 1], "field": "Locale", "has_value": 1},
             {"text": "Hindi (India)", "box": [0, 0, 1, 1], "field": "Language", "has_value": 1}]
    assert connector.from_fields(items) == {"voice": "en-IN-samar", "locale": "hi-IN", "asr_language": "hi"}
    assert connector.parse("Voice Custom Base URL").get("voice") is None          # (was "Custom")


async def test_close_the_panel_only_when_one_is_open():
    from app.vision import dom
    sid = await _call(4, MODELS)                   # step 5: publish
    assert expect.current(sid).value == "Re-Publish Agent|Publish Agent"          # no panel: straight to publish
    await dom.on_snapshot(sid, _snap(MODELS, TTS_PANEL))
    await asyncio.sleep(0.05)
    walk._cur.pop(sid)
    await state.update(sid, {"walk": None})
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    await walk.begin(sid, sess, guide, guide["steps"][4], 4)
    assert walk.current(sid)["say"] == "Close this panel with the X at the top right."


# ---------------- call 3f247acc: another project was selected, so the bot wasn't in the Agents list ----------------

def _page(items):
    return {"url": LIST, "title": "Agents | Agora Console", "items": items}


HEADER = [{"t": "Project", "b": [350, 30, 60, 20]}]


async def test_another_project_selected_is_said_and_fixed_step_by_step(log):
    from app.vision import dom
    sid = await _call(0, "https://console.agora.io/")
    await dom.on_snapshot(sid, {"url": "https://console.agora.io/", "title": "Home | Agora Console",
                                "items": HEADER + [{"t": "Agents", "b": [50, 390, 80, 20]}]})
    assert expect.current(sid).value == "Agents|My Agents"
    log.clear()

    async def list_opens():                        # the Agents list of the other project: empty
        await asyncio.sleep(0.2)
        await _on(sid, LIST)
        await dom.on_snapshot(sid, _page(HEADER + [{"t": "Agora Demo Project", "b": [430, 30, 160, 20]},
                                                   {"t": "No agents found", "b": [800, 700, 200, 20]}]))
    asyncio.get_running_loop().create_task(list_opens())
    await click(sid, "Agents")
    for _ in range(40):
        if spoken(log):
            break
        await asyncio.sleep(0.05)
    assert spoken(log) == ["I don't see PizzaCo Hindi Bot here, so you're probably in another project. Click the "
                           "project name at the top, next to Project."]
    # The project list opens (a dropdown: not reported as a click): the page shows Default Project as a choice.
    await routes_mod._snapshot(sid, _page(HEADER + [{"t": "Agora Demo Project", "b": [430, 30, 160, 20]},
                                                     {"t": "Default Project", "b": [430, 120, 160, 20]}]))
    assert spoken(log)[-1] == "Choose Default Project."
    # They chose it: the list now has the bot.
    await routes_mod._snapshot(sid, _page(HEADER + [{"t": "Default Project", "b": [430, 30, 160, 20]},
                                                     {"t": "PizzaCo Hindi Bot", "b": [380, 700, 200, 20]}]))
    assert spoken(log)[-1].endswith("Click PizzaCo Hindi Bot.") and len(spoken(log)) == 3
    assert expect.current(sid).value == "PizzaCo Hindi Bot"


async def test_in_the_right_project_it_never_blames_the_project():
    from app.vision import dom
    sid = await _call(0, LIST)
    await dom.on_snapshot(sid, _page(HEADER + [{"t": "Default Project", "b": [430, 30, 160, 20]},
                                               {"t": "No agents found", "b": [800, 700, 200, 20]}]))
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    assert walk.missing_line(sid, guide["steps"][0]["actions"][2]) is None
