"""Guide every small thing in detail, arrows on request, never "it's done" (Rujal, 2026-11-20).

"The AI should always guide, even the small things; it expects the person to know. Whatever has to be closed or
opened, go to the left side or the right side: it should say it in detail. The person said 'guide me through the
arrows' and no arrows came: 'can you point me out' works, 'guide me through arrows' and other things should help him
locate it too. The person shouldn't have to say 'it's done': the AI should figure out it has been done and move
forward, immediately, with very little latency."
"""
import asyncio
import time

import pytest

from app.llm import brain, prompt
from app.session import actions, apps, expect, intents, pinpoint, state, talk, voice, walk
from app.session import routes as routes_mod
from app.vision import dom, ocr
from app.ws import hub

from .helpers import screen

GUIDE = "agora-murf-hindi-fix"
LIST = "https://console.agora.io/agents"
MODELS = "https://console.agora.io/agents/c0b22e20?sourceTab=my-agents&tab=models"


@pytest.fixture
def log(monkeypatch):
    out = []

    async def speak(agent_id, channel, text, interrupt=False):
        out.append(("speak", text))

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


def _tabs(sid, url, murf=True):
    tabs = [{"id": 1, "title": "Meet - ImplementAI", "url": f"http://localhost:5173/meet/{sid}", "active": False,
             "windowId": 1, "index": 0},
            {"id": 2, "title": "Agora Console", "url": url, "active": True, "windowId": 1, "index": 1}]
    if murf:
        tabs.append({"id": 3, "title": "Murf API Dashboard", "url": "https://murf.ai/api/dashboard", "active": False,
                     "windowId": 1, "index": 2})
    actions.on_tabs(sid, tabs)


async def _call(step_index=0, url=LIST, murf=True):
    s = await state.create_session("agora-console", "Priya", GUIDE, "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "step_index": step_index,
                             "phase": "guide"})
    talk.report(sid, "ai", False)
    _tabs(sid, url, murf)
    await apps.on_url(sid, "agora-console", url)
    await state.point_at_step(sid)
    return sid


async def _wait_for(cond, n=80):
    for _ in range(n):
        if cond():
            return True
        await asyncio.sleep(0.05)
    return False


# ---------------- 1. "guide me through the arrows" ----------------

def test_asking_to_be_shown_in_any_words():
    for ask in ("Okay. But can you just guide me through the arrows",
                "Visually, you only guide me, like, as you are guiding with arrows.",
                "Can you show me where it is?", "point me to it please", "can you highlight it",
                "dikha ke batao", "thoda dikhao na", "तीर से बताओ", "मुझे दिखाओ"):
        assert intents.wants_visual(ask), ask
    for other in ("What's the point of this?", "I want to create an outbound campaign.", "Yes, please."):
        assert not intents.wants_visual(other), other
    assert pinpoint.pinpoint_request("Where it is, I don't know.")[0]          # (was missed: "where it is")
    assert pinpoint.pinpoint_request("Oh, where it is? Can you please guide me everything?")[0]


async def test_guide_me_through_the_arrows_draws_now_and_every_instruction_after(log, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "reply_hold_s", 0.2)
    sid = await _call(0, LIST)                                     # waiting for "Click PizzaCo Hindi Bot."
    e = expect.current(sid)
    assert e and not e.shown                                       # conversational: nothing drawn yet
    talk.report(sid, "customer", True)
    talk.report(sid, "customer", False, ms=1500)                   # (their mic: it's them talking)
    out = [c async for c in brain.respond(sid, [{"role": "user",
                                                 "content": "Okay. But can you just guide me through the arrows"}])]
    assert out                                                     # (it still answers)
    assert expect.current(sid).shown                               # the arrow is on it now
    nxt = await expect.from_ai(sid, "click", "Models", say="Click Models, the tab at the top.")
    assert nxt.shown                                               # and on every instruction after it
    assert expect.visual(sid) and (await state.get_session(sid)).get("visual")
    _, dynamic = await prompt.build_parts(sid)
    assert "ARROWS ON" in dynamic


async def test_the_arrows_stay_on_after_a_server_reload():
    sid = await _call(0, LIST)
    await state.update(sid, {"visual": True})
    expect._always.discard(sid)
    expect._always_read.discard(sid)                               # (memory gone: the session still knows)
    assert await expect.drawing_all(sid)


# ---------------- 2. every instruction says where, and how ----------------

def _page(sid, items, url=MODELS, vw=1440, vh=900):
    dom._snap[sid] = {"ts": time.time(), "url": url, "title": "PizzaCo Hindi Bot | Agora Console",
                      "items": [{"text": t, "box": b, "score": 1.0} for t, b in items], "offscreen": [],
                      "vw": vw, "vh": vh}


def test_where_things_are_on_the_page():
    sid = "place-test"
    _page(sid, [("Agents", [20, 300, 80, 20]), ("Re-Publish Agent", [1250, 20, 150, 32]),
                ("PizzaCo Hindi Bot", [600, 400, 200, 24]), ("Start Call", [1150, 450, 120, 32]),
                ("AI agent", [300, 380, 100, 20]), ("Cancel", [650, 850, 80, 30])])
    assert dom.place(sid, "Agents|My Agents") == "in the menu on the left"
    assert dom.place(sid, "Re-Publish Agent") == "at the top right"
    assert dom.place(sid, "PizzaCo Hindi Bot") == "in the middle of the page"
    assert dom.place(sid, "Start Call") == "on the right side"
    assert dom.place(sid, "AI agent") == "on the left side"
    assert dom.place(sid, "Cancel") == "at the bottom"
    assert dom.place(sid, "Nowhere to be seen") == ""
    assert dom.add_place("Click PizzaCo Hindi Bot.", "in the middle of the page") == \
        "Click PizzaCo Hindi Bot, in the middle of the page."
    assert dom.add_place("Click Models, top left.", "at the top") == "Click Models, top left."    # already says
    assert dom.add_place("Click Save.", "") == "Click Save."


async def test_the_guides_lines_say_where_the_button_is():
    sid = await _call(0, LIST)
    _page(sid, [("PizzaCo Hindi Bot", [600, 400, 200, 24]), ("Agents", [20, 300, 80, 20])], url=LIST)
    sess = await state.get_session(sid)
    assert await walk._say_of(sid, sess, {"click": "PizzaCo Hindi Bot", "say": "Click PizzaCo Hindi Bot."}) == \
        "Click PizzaCo Hindi Bot, in the middle of the page."
    assert await walk._say_of(sid, sess, {"click": "Agents|My Agents", "say": "Click Agents in the left menu."}) == \
        "Click Agents in the left menu."                           # the guide already says where


def test_claudes_instructions_say_where_too():
    sid = "placed-test"
    _page(sid, [("AI agent", [300, 380, 100, 20]), ("Re-Publish Agent", [1250, 20, 150, 32])])
    assert brain._placed(sid, 'Click "AI agent".', True) == 'Click "AI agent", on the left side.'
    assert brain._placed(sid, " Now click Re-Publish Agent.", True) == " Now click Re-Publish Agent, at the top right."
    assert brain._placed(sid, 'Click "Test", in the row with Prompt.', True) == 'Click "Test", in the row with Prompt.'
    assert brain._placed(sid, "Click it.", True) == "Click it."
    assert brain._placed(sid, "Great, the campaign page is open.", True) == "Great, the campaign page is open."
    assert brain._placed(sid, '"AI agent" पर क्लिक कीजिए।', False) == '"AI agent" पर क्लिक कीजिए।'


async def test_tabs_say_which_one_and_how_to_open_a_new_one():
    pack = await apps._pack("agora-console")
    sid = await _call(0, LIST)
    assert apps.go_line(sid, pack, "murf") == "Go to the Murf tab: the third tab from the left, at the top of your browser."
    sid2 = await _call(0, LIST, murf=False)
    assert apps.go_line(sid2, pack, "murf") == \
        "Let's open murf.ai in a new tab: click the plus sign at the top of your browser, right after your last tab."
    actions.on_tabs(sid, [{"id": 2, "title": "Agora Console", "url": LIST, "active": True, "windowId": 1, "index": 0},
                          {"id": 3, "title": "Murf", "url": "https://murf.ai/api", "active": False, "windowId": 7,
                           "index": 0}])
    assert apps.go_line(sid, pack, "murf").endswith("at the top of your browser, in your other Chrome window.")


async def test_a_new_tab_is_followed_by_what_to_type_there(log):
    sid = await _call(2, MODELS, murf=False)                       # step 3 happens in Murf, which isn't open
    e = expect.current(sid)
    assert e.kind == "tab_open" and "murf.ai" in e.value
    log.clear()
    voice._claims.pop(sid, None)                                   # (a few seconds later in a real call)
    await routes_mod._on_tab(sid, await state.get_session(sid),
                             {"kind": "created", "tabId": 9, "windowId": 1, "index": 3, "url": "", "title": ""})
    await routes_mod._on_tab(sid, await state.get_session(sid),
                             {"kind": "activated", "tabId": 9, "windowId": 1, "url": "chrome://newtab/",
                              "title": "New Tab"})
    assert await _wait_for(lambda: spoken(log))
    assert spoken(log) == ["Good. Now type murf.ai in the bar at the top of the new tab, and press Enter."]
    await expect.new_tab(sid, {"url": "chrome://newtab/"})
    assert len(spoken(log)) == 1                                   # once


async def test_a_new_tab_opened_at_once_still_gets_what_to_type(log, monkeypatch):
    monkeypatch.setattr(voice, "CLAIM_S", 0.3)
    sid = await _call(2, MODELS, murf=False)
    voice.claim(sid, voice.P_STEP, "step")                        # the instruction was just said
    log.clear()
    await routes_mod._on_tab(sid, await state.get_session(sid),
                             {"kind": "activated", "tabId": 9, "windowId": 1, "url": "chrome://newtab/",
                              "title": "New Tab"})
    assert await _wait_for(lambda: spoken(log))                    # said once that moment has passed
    assert spoken(log) == ["Good. Now type murf.ai in the bar at the top of the new tab, and press Enter."]


# ---------------- 3. done without saying "done": the page shows it ----------------

PANEL = [{"t": "TTS", "b": [1300, 20, 40, 20]},
         {"t": "Refine the preview voice, pacing, and sample delivery.", "b": [1300, 50, 400, 16]},
         {"t": "Murf only supports BYOK", "b": [1300, 90, 200, 16]}]
MODELS_PAGE = [{"t": "Models", "b": [500, 120, 60, 20]}, {"t": "Re-Publish Agent", "b": [1250, 20, 150, 32]},
               {"t": "Murf - FALCON", "b": [600, 500, 140, 20]}]


def _snap(items, url=MODELS):
    return {"url": url, "title": "PizzaCo Hindi Bot | Agora Console", "items": items}


@pytest.fixture
def hindi_voice_ok(monkeypatch):
    from app.integrations import murf

    async def catalog(voice, locale):
        return {"voice": voice, "locale": locale, "ok": voice == "en-IN-samar" and locale == "hi-IN"}
    monkeypatch.setattr(murf, "check", catalog)


async def test_a_panel_closed_with_its_x_icon_moves_on_with_no_click_reported(log):
    sid = await _call(4, MODELS)                                   # step 5: publish
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE + PANEL))    # the TTS panel is open
    walk._cur.pop(sid)
    await state.update(sid, {"walk": None})
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    await walk.begin(sid, sess, guide, guide["steps"][4], 4)
    assert walk.current(sid)["say"] == "Close this panel with the X at the top right."
    log.clear()
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE))            # the X (an icon, no text: no click reported)
    assert await _wait_for(lambda: spoken(log))
    assert spoken(log)[-1].endswith("Click Re-Publish Agent at the top right.")
    assert walk.current(sid)["i"] == 1


async def test_a_box_that_already_says_it_moves_on(log, hindi_voice_ok):
    sid = await _call(3, MODELS)                                   # step 4: voice and locale
    await dom.on_snapshot(sid, _snap(MODELS_PAGE + PANEL + [
        {"t": "", "b": [1300, 300, 400, 30], "f": "Voice", "v": 0, "k": "input"},
        {"t": "", "b": [1300, 400, 400, 30], "f": "Locale", "v": 0, "k": "input"}]))
    walk._set(sid, {"step": 3, "i": 3, "say": "In the Voice box, type en-IN-samar.",
                    "title": "Put the Hindi voice and locale in Agora"})
    log.clear()
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE + PANEL + [   # chosen from a list: no typing reported
        {"t": "en-IN-samar", "b": [1300, 300, 400, 30], "f": "Voice", "v": 1, "k": "input"},
        {"t": "", "b": [1300, 400, 400, 30], "f": "Locale", "v": 0, "k": "input"}]))
    assert await _wait_for(lambda: spoken(log))
    assert spoken(log)[-1].endswith("Now in the Locale box, type hi-IN.")


async def test_the_panel_an_icon_opens_moves_on_with_no_click_reported(log, hindi_voice_ok):
    sid = await _call(3, MODELS)
    await dom.on_snapshot(sid, _snap(MODELS_PAGE))
    walk._set(sid, {"step": 3, "i": 2, "say": "Click the sliders icon on the Murf row.",
                    "title": "Put the Hindi voice and locale in Agora"})
    log.clear()
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE + PANEL + [  # the panel opened: its boxes are there now
        {"t": "", "b": [1300, 300, 400, 30], "f": "Voice", "v": 0, "k": "input"},
        {"t": "", "b": [1300, 400, 400, 30], "f": "Locale", "v": 0, "k": "input"}]))
    assert await _wait_for(lambda: spoken(log))
    assert spoken(log)[-1].endswith("In the Voice box, type en-IN-samar.")


async def test_scrolled_down_inside_the_panel_is_not_closing_it(log):
    sid = await _call(4, MODELS)
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE + PANEL))
    walk._cur.pop(sid)
    await state.update(sid, {"walk": None})
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    await walk.begin(sid, sess, guide, guide["steps"][4], 4)
    log.clear()
    scrolled = [{**it, "o": "above"} for it in PANEL] + [         # its title scrolled out of view: still open
        {"t": "en-IN-samar", "b": [1300, 300, 400, 30], "f": "Voice", "v": 1, "k": "input"}]
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE + scrolled))
    await asyncio.sleep(0.2)
    assert walk.current(sid)["i"] == 0 and not spoken(log)


async def test_another_page_is_not_taken_for_the_panel_closing(log):
    sid = await _call(4, MODELS)
    await routes_mod._snapshot(sid, _snap(MODELS_PAGE + PANEL))
    walk._cur.pop(sid)
    await state.update(sid, {"walk": None})
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    await walk.begin(sid, sess, guide, guide["steps"][4], 4)
    log.clear()
    _tabs(sid, LIST)                                               # they went to the agents list instead
    await walk.seen_on_page(sid)
    assert walk.current(sid)["i"] == 0 and not spoken(log)


async def test_no_click_reported_but_the_screen_changed_is_checked(log):
    s = await state.create_session("agora-console", "Priya", None, "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide"})
    talk.report(sid, "ai", False)
    talk.get(sid).ai_end = time.time() - 5
    await ocr.store_frame(sid, screen(["Campaigns", "Create Outbound Campaign", "Search by Agent name"]))
    await expect.from_ai(sid, "click", "Create Outbound Campaign", say="Click Create Outbound Campaign.")
    await ocr.store_frame(sid, screen(["Create Campaign", "Campaign name", "AI agent", "Select deployed agent"]))
    await expect.on_pause(sid, 1500)                               # hand off the mouse; no click was reported
    sess = await state.get_session(sid)
    assert any(ev["kind"] == "pause" and "screen changed" in ev["text"] for ev in sess["events"])


async def test_the_clock_alone_is_not_a_change():
    s = await state.create_session("agora-console", "Priya", None, "pizzaco")
    sid = s["_id"]
    await ocr.store_frame(sid, screen(["Fri 20 Nov 5:29 PM", "Campaigns", "Create Outbound Campaign"]))
    e = await expect.from_ai(sid, "click", "Create Outbound Campaign", say="Click Create Outbound Campaign.")
    await ocr.store_frame(sid, screen(["Fri 20 Nov 5:30 PM", "Campaigns", "Create Outbound Campaign"]))
    assert not await expect._screen_changed(sid, e)


async def test_the_next_line_is_said_the_instant_they_do_it(log):
    """Claude's instruct with then_say: the reaction and the next instruction at once, no model on the way."""
    s = await state.create_session("agora-console", "Priya", None, "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide"})
    await expect.from_ai(sid, "click", "Outbound Campaigns", say="Click Outbound Campaigns, in the menu on the left.",
                         then_say="Now click Create Outbound Campaign, at the top right.")
    log.clear()
    t0 = time.time()
    assert await expect.on_event(sid, {"type": "click", "label": "Outbound Campaigns"})
    assert await _wait_for(lambda: spoken(log), n=40)
    assert time.time() - t0 < 0.5
    assert spoken(log)[-1].endswith("Now click Create Outbound Campaign, at the top right.")
