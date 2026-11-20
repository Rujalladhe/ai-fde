"""Product demos, a category of their own (guide type "demo"). Rujal: "one demo for our AI agent to explain the
onboarding, in particular Outbound Campaigns: the AI guides me through that screen and teaches what this is, with an
example at each step, and also solves my doubts; for a client or a new joiner; fast: what the feature is, how to set it
up step by step, and it answers in between if I ask; make it a separate category for the Agora demo".

The demo walks the real Agora Console (labels read from the live console on 2026-11-20). Each step: its explanation
once (what it is + an example), then one action; the next step comes the moment the screen shows it's done.
"""
import asyncio

import pytest

from app.db import get_db
from app.llm import prompt
from app.session import actions, apps, clips, expect, language, observer, state, talk, voice, walk, watcher
from app.session import routes as routes_mod
from app.ws import hub

GUIDE = "agora-demo-outbound-campaigns"
HOME = "https://console.agora.io/home"
LIST = "https://console.agora.io/telephony/campaigns"
CREATE = "https://console.agora.io/telephony/campaigns/create?returnTo=%257B%2522page%2522%253A1%257D"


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


async def _said(log, n=1, sid=None):
    for _ in range(80):
        if len(spoken(log)) >= n and (sid is None or sid not in watcher._busy):
            break
        await asyncio.sleep(0.05)
    return spoken(log)


async def _on(sid, url):
    actions.on_tabs(sid, [
        {"id": 1, "title": "Meet - ImplementAI", "url": f"http://localhost:5173/meet/{sid}", "active": False,
         "windowId": 1, "index": 0},
        {"id": 2, "title": "Agora Console", "url": url, "active": True, "windowId": 1, "index": 1},
    ])
    await apps.on_url(sid, "agora-console", url)


async def _call(step_index=0, url=HOME):
    s = await state.create_session("agora-console", "Priya", GUIDE, None)
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "step_index": step_index})
    talk.report(sid, "ai", False)
    await _on(sid, url)
    await state.point_at_step(sid)
    await state.update(sid, {"transcript": []})      # (the arrival line above was minutes ago: the AI isn't talking)
    return sid


def _items(*texts, fields=()):
    out = [{"text": t, "box": [100, 100 + 30 * i, 200, 20]} for i, t in enumerate(texts)]
    out += [{"text": v, "box": [400, 100 + 30 * i, 300, 30], "field": f, "has_value": 1 if v else 0}
            for i, (f, v) in enumerate(fields)]
    return out


async def _frame(sid, *texts, source="page"):
    items = _items(*texts)
    await watcher.on_frame(sid, {"items": items, "text": " ".join(texts), "changed": True, "source": source,
                                 "ts": 0, "w": 1600, "h": 900})


def _ack_then(line, rest):
    return line == rest or any(line == f"{a} {rest}" for a in clips.ACKS["en"])


# ---------------- the category ----------------

async def test_the_demo_is_its_own_kind_of_guide_and_every_step_can_be_seen_done():
    g = await get_db().guides.find_one({"_id": GUIDE})
    assert g["type"] == "demo" and g["pack_id"] == "agora-console"
    assert g["intro"] and g["knowledge"] and g["avoid"]
    for st in g["steps"]:
        assert st.get("app") == "agora", st["title"]
        assert st.get("explain"), st["title"]                       # what it is, with an example
        # Something shows it's done: its own action, the address, words that appear, or a placeholder that goes.
        assert st.get("actions") or st.get("success_text") or st.get("done_when_gone"), st["title"]
    # Nothing in the walk saves or launches a campaign on a real account.
    said = " ".join(f"{s.get('short', '')} {a.get('say', '')}" for s in g["steps"] for a in s.get("actions") or [{}])
    assert "Schedule campaign" not in said and "Save as draft" not in said


async def test_startup_adds_new_seed_guides_without_wiping_learned_ones():
    from app.packs.seed import ensure_guides
    db = get_db()
    await db.guides.insert_one({"_id": "learned-xyz", "pack_id": "agora-console", "type": "setup", "title": "Learned",
                                "steps": []})
    await db.guides.delete_one({"_id": GUIDE})
    assert GUIDE in await ensure_guides()
    assert await db.guides.find_one({"_id": GUIDE}) and await db.guides.find_one({"_id": "learned-xyz"})
    await db.guides.delete_one({"_id": "learned-xyz"})


async def test_the_greeting_says_what_we_will_cover_and_only_the_demo_app():
    s = await state.create_session("agora-console", "Priya", GUIDE, None)
    text = await language.greeting(s)
    assert text.startswith("Hi Priya! I'm your Agora guide for this demo.")
    assert "Outbound Campaign" in text and "Ask me anything" in text
    assert text.endswith("Please share your screen with the Agora Console tab.")
    assert "Murf" not in text


async def test_the_prompt_teaches_answers_questions_and_never_launches():
    sid = await _call(3, CREATE)
    static, dynamic = await prompt.build_parts(sid)
    assert "PRODUCT DEMO" in dynamic and "WHAT YOU KNOW ABOUT THIS FEATURE" in dynamic
    assert "Never ask them to click Schedule campaign or Create Campaign" in dynamic
    assert "Already explained to them when the step began: AI agent is the voice bot" in dynamic
    assert "REPLY NOW: if they asked something, answer it in one or two short sentences with a real example" in dynamic
    assert "WHAT YOU KNOW ABOUT THIS PROBLEM" not in dynamic and "VERIFIED ON THEIR SCREEN" not in dynamic


# ---------------- explain once, then one action ----------------

async def test_a_step_starts_with_its_explanation_once_and_repeats_only_the_action():
    sid = await _call(0, HOME)
    sess = await state.get_session(sid)
    step = (await state.get_guide(sess))["steps"][0]
    first = watcher.opening(step, sid, 0)
    assert first == ("Outbound Campaigns is where your AI agent phones a whole list of people for you, like reminding "
                     "customers about tomorrow's delivery. Click Outbound Campaigns on the left, under Launch.")
    assert watcher.opening(step, sid, 0) == "Click Outbound Campaigns on the left, under Launch."
    assert watcher.spoken(step, sid) == "Click Outbound Campaigns on the left, under Launch."


async def test_arriving_on_agora_explains_the_step_before_its_first_click(log):
    sid = await _call(0, f"http://localhost:5173/meet/x")       # on the meeting tab: first, go to Agora
    assert expect.current(sid).kind == "tab_open"
    log.clear()
    await _on(sid, HOME)
    await walk.on_page(sid, HOME)
    said = await _said(log)
    assert len(said) == 1 and said[0].endswith(
        "Outbound Campaigns is where your AI agent phones a whole list of people for you, like reminding customers "
        "about tomorrow's delivery. Click Outbound Campaigns on the left, under Launch."), said


# ---------------- each step moves on the moment the screen shows it ----------------

async def test_the_campaign_list_opening_moves_on_to_create(log):
    sid = await _call(0, HOME)
    assert expect.current(sid).value == "Outbound Campaigns"
    walk.explain_once(sid, 0, {"explain": "x"})                  # (step 1 was already said)
    log.clear()
    await _on(sid, LIST)
    said = await _said(log, sid=sid)
    assert (await state.get_session(sid))["step_index"] == 1
    assert len(said) == 1 and _ack_then(said[0], (
        "This list shows every campaign: which agent calls, from which number, how far it got, and its status. "
        "Let's make one. Click Create Outbound Campaign, top right.")), said
    assert expect.current(sid).value == "Create Outbound Campaign"


async def test_typing_any_name_is_enough(log):
    sid = await _call(2, CREATE)
    assert expect.current(sid).kind == "typed" and expect.current(sid).value == "Campaign name="
    log.clear()
    await routes_mod._on_act(sid, {"kind": "typed", "field": "Campaign name*", "value": "Diwali reminders"})
    said = await _said(log, sid=sid)
    assert (await state.get_session(sid))["step_index"] == 3
    assert len(said) == 1 and _ack_then(said[0], (
        "AI agent is the voice bot that talks on every call. Only published agents show up here. "
        "Choose one in the AI agent box.")), said


async def test_a_name_already_typed_counts_as_done():
    from app.vision import dom
    sid = await _call(2, CREATE)
    await dom.on_snapshot(sid, {"url": CREATE, "title": "Create Campaign | Agora Console", "items": [
        {"t": "Campaign Details", "b": [200, 160, 200, 20]},
        {"t": "PizzaCo reminders", "b": [200, 230, 600, 30], "f": "Campaign name*", "v": 1, "k": "input"}]})
    sess = await state.get_session(sid)
    assert await walk.step_done_now(sid, sess, (await state.get_guide(sess))["steps"][2])


async def test_choosing_in_a_dropdown_is_seen_when_its_placeholder_goes(log):
    sid = await _call(3, CREATE)
    log.clear()
    await _frame(sid, "Campaign Details", "Campaign name", "AI agent", "Select deployed agent", "Phone number",
                 "Select phone number")
    await asyncio.sleep(0.1)
    assert (await state.get_session(sid))["step_index"] == 3 and not spoken(log)     # still to choose
    await _frame(sid, "Campaign Details", "Campaign name", "AI agent", "PizzaCo Hindi Bot agtid-****a68f",
                 "Phone number", "Select phone number")
    said = await _said(log, sid=sid)
    assert (await state.get_session(sid))["step_index"] == 4
    assert len(said) == 1 and _ack_then(said[0], (
        "Phone number is the caller ID people see. It comes from Phone Numbers, through your SIP trunk. "
        "Choose one in the Phone number box.")), said


async def test_a_dropdown_off_screen_is_not_taken_for_a_choice(log):
    sid = await _call(3, CREATE)
    await _frame(sid, "Call Settings", "Max call seconds", "Transfer to Human")        # scrolled down: no form top
    await asyncio.sleep(0.1)
    assert (await state.get_session(sid))["step_index"] == 3
    await _frame(sid, "Campaign Details", "AI agent", "PizzaCo Hindi Bot", source="screen")   # OCR: once isn't enough
    await asyncio.sleep(0.1)
    assert (await state.get_session(sid))["step_index"] == 3
    await _frame(sid, "Campaign Details", "AI agent", "PizzaCo Hindi Bot ", source="screen")
    await _said(log, sid=sid)
    assert (await state.get_session(sid))["step_index"] == 4


async def test_launch_immediately_is_seen_by_the_button_it_changes(log):
    sid = await _call(5, CREATE)
    log.clear()
    await _frame(sid, "Create New Campaign", "Save as draft", "Create Campaign", "Launch Timing", "Launch immediately")
    said = await _said(log, sid=sid)
    assert (await state.get_session(sid))["step_index"] == 6
    assert len(said) == 1 and said[0].endswith("Turn on Transfer to human.") and \
        "See, the schedule is gone, and the top button says Create Campaign now." in said[0], said


async def test_a_click_with_nothing_else_to_show_it_moves_on(log):
    sid = await _call(7, CREATE)                                # "Click Show Example"
    assert expect.current(sid).value == "Show Example"
    log.clear()
    await routes_mod._on_act(sid, {"kind": "click", "label": "Show Example", "nav": False, "role": "button"})
    said = await _said(log, sid=sid)
    assert (await state.get_session(sid))["step_index"] == 8
    assert said and said[-1].endswith("Turn on Post Call Data Extraction."), said


async def test_the_last_click_ends_the_demo_and_it_keeps_answering(log):
    sid = await _call(9, CREATE)                                # "Click Download template"
    log.clear()
    await routes_mod._on_act(sid, {"kind": "click", "label": "Download template", "nav": False, "role": "button"})
    said = await _said(log, sid=sid)
    sess = await state.get_session(sid)
    assert sess["mode"] == "done"
    assert said and said[-1].startswith("All done! That's the whole setup!"), said
    assert "Any questions?" in said[-1]


async def test_a_later_part_done_early_doesnt_skip_the_explanations():
    sid = await _call(3, CREATE)
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    items = _items("Campaign Details", "AI agent", "Select deployed agent", "Transfer destination", "Data points")
    await observer._page_logic(sid, sess, guide, {"items": items, "text": ""}, "Create New Campaign")
    assert (await state.get_session(sid))["step_index"] == 3

