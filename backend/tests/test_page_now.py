"""The page they're on, at once (Rujal, call 125f6af2).

"I clicked a button, and it sometimes says I can't see you have clicked, then 2-3 seconds later 'yeah, that's it,
you're on the right tab'. It's not instant. When I click Agents it should consider the Agents page only, immediately."

Seen: they clicked Outbound Campaigns (499.0 s), the address changed 0.3 s later, but the shared screen's text only
showed the new page 2.3 s later (the extension's view of the page was ignored until the screen's OCR matched it), so
at 502.7 s the AI said "The page still shows the Agents list, so the click didn't open yet. Click it once more." and at
520.4 s "Great, you're on the Outbound Campaigns page now." Also: a pause check written before a click was said after
it (111 s), the same instruction came twice from two parts of the AI (111 s), "No, that's not it." came 0.07 s after
the step was done on their page (255 s), and with the ASR popup open "where is it?" got "That's not on this page" (135 s).
"""
import asyncio
import time

import pytest

from app.llm import prompt
from app.session import actions, expect, state, talk, voice, walk
from app.vision import dom, ocr
from app.ws import hub

from .helpers import screen

AGENTS = "https://console.agora.io/agents"
CAMPAIGNS = "https://console.agora.io/telephony/campaigns"


@pytest.fixture
def log(monkeypatch):
    out = []

    async def speak(agent_id, channel, text, interrupt=False):
        out.append(("speak", text))

    async def interrupt(agent_id, channel):
        out.append(("interrupt",))

    async def publish(sid, event, data):
        out.append((event, data))
    monkeypatch.setattr(voice.agora, "speak", speak)
    monkeypatch.setattr(voice.agora, "interrupt", interrupt)
    monkeypatch.setattr(hub, "publish", publish)
    return out


def spoken(log):
    return [x[1] for x in log if x[0] == "speak"]


def _front(sid, url, title="Agora Console"):
    actions.on_tabs(sid, [{"id": 1, "title": "Meet - ImplementAI", "url": f"http://localhost:5173/meet/{sid}",
                           "active": False, "windowId": 1, "index": 0},
                          {"id": 2, "title": title, "url": url, "active": True, "windowId": 1, "index": 1}])
    actions.mem(sid).active = 2


def _snap(url, texts, title="Agora Console"):
    return {"url": url, "title": title, "items": [{"t": t, "b": [300, 100 + 40 * k, 200, 20]} for k, t in enumerate(texts)]}


async def _sess():
    s = await state.create_session("agora-console", "Dana", None, "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide"})
    talk.report(sid, "ai", False)
    return sid


# ---------------- the tab in front is what they see, at once ----------------

async def test_the_page_in_front_is_seen_at_once(log):
    sid = await _sess()
    # The shared screen: the whole display (browser bars, bookmarks...), not matched to the page yet.
    await ocr.store_frame(sid, screen(["Chrome File Edit View History", "Agents | Agora Console", "YouTube Pinterest"]))
    _front(sid, CAMPAIGNS, "Campaigns | Agora Console")
    await dom.on_snapshot(sid, _snap(CAMPAIGNS, ["Outbound Campaigns", "Create Outbound Campaign",
                                                 "Manage and monitor your outbound calling campaigns"]))
    f = await ocr.latest_frame(sid)
    assert f["source"] == "page" and "Create Outbound Campaign" in f["text"]    # before: ignored until OCR matched


async def test_a_page_in_another_tab_is_not_taken_for_theirs(log):
    sid = await _sess()
    await ocr.store_frame(sid, screen(["Murf Voice Library", "Streaming Voices"]))
    _front(sid, "https://murf.ai/api/dashboard", "Murf")
    await dom.on_snapshot(sid, _snap(CAMPAIGNS, ["Outbound Campaigns", "Create Outbound Campaign"]))
    f = await ocr.latest_frame(sid)
    assert "Create Outbound Campaign" not in f["text"]                   # not the tab in front


async def test_after_a_click_it_waits_for_the_new_page_not_the_old_one(log):
    sid = await _sess()
    await ocr.store_frame(sid, screen(["Agents", "PizzaCo Hindi Bot"]))
    _front(sid, AGENTS, "Agents | Agora Console")
    await dom.on_snapshot(sid, _snap(AGENTS, ["Agents", "PizzaCo Hindi Bot", "Create Agent"]))
    _front(sid, CAMPAIGNS, "Campaigns | Agora Console")              # the click: the address changes at once

    async def views():
        await asyncio.sleep(0.1)
        # a view of the page they've just left comes first (the snapshot of the tab before it re-rendered)
        dom._snap[sid]["ts"] = time.time()
        old = await ocr.latest_frame(sid)
        ocr.put_latest(sid, {**old, "ts": time.time(), "source": "page", "url": AGENTS})
        await asyncio.sleep(0.3)
        await dom.on_snapshot(sid, _snap(CAMPAIGNS, ["Outbound Campaigns", "Create Outbound Campaign"]))
    asyncio.get_running_loop().create_task(views())
    t0 = time.time()
    await expect._settled(sid)
    assert time.time() - t0 >= 0.35                                   # didn't stop at the old page's view
    assert "Create Outbound Campaign" in (await ocr.latest_frame(sid))["text"]


async def test_the_prompt_says_the_address_is_the_truth_and_names_the_open_popup(log):
    sid = await _sess()
    await ocr.store_frame(sid, screen(["Models", "ASR", "Deepgram - nova-3"]))
    _front(sid, "https://console.agora.io/agents/c0b22e20?tab=models")
    await actions.on_act(sid, {"kind": "dialog", "open": True, "title": "ASR",
                               "labels": ["Vendor *", "Credential *", "Language", "Model"]})
    _, dynamic = await prompt.build_parts(sid)
    assert "The address is the truth about which page they're on" in dynamic
    assert "POPUP OPEN on their page right now: ASR (with Vendor *, Credential *, Language, Model)" in dynamic
    await actions.on_act(sid, {"kind": "dialog", "open": False, "title": "ASR"})
    assert "POPUP OPEN" not in (await prompt.build_parts(sid))[1]
    await actions.on_act(sid, {"kind": "dialog", "open": True, "title": "TTS", "labels": ["Voice"]})
    await actions.on_tab(sid, {"kind": "url", "tabId": 2, "url": AGENTS, "title": "Agents | Agora Console"})
    assert actions.open_dialog(sid) is None                          # another page: the popup is gone


# ---------------- nothing said from before the click ----------------

async def test_a_check_written_before_a_click_is_not_said_after_it():
    sid = await _sess()
    _front(sid, AGENTS)
    still = expect._same_page_since(sid)
    assert await still()
    await asyncio.sleep(0.01)
    await actions.on_act(sid, {"kind": "click", "label": "PizzaCo Hindi Bot", "nav": True, "role": "a"})
    assert not await still()                                         # they clicked meanwhile: out of date
    still = expect._same_page_since(sid)
    _front(sid, CAMPAIGNS)
    assert not await still()                                         # another page meanwhile: out of date


# ---------------- one instruction, once ----------------

def test_the_instruction_itself_without_reaction_or_where():
    assert walk._core("Hmm, nice. Click the Models tab at the top.") == "click the models tab"
    assert walk._core("Good. Click the Models tab at the top of the editor.") == "click the models tab"
    assert walk._core("Oh yeah. Click PizzaCo Hindi Bot, in the middle of the page.") == "click pizzaco hindi bot"
    assert walk._core("Click the sliders icon on the ASR row, the Deepgram one.") != \
        walk._core("Click the sliders icon on the Murf row.")
    assert walk._core("Hmm, nice.") == ""


async def test_the_same_instruction_from_two_parts_of_the_ai_is_said_once(log):
    sid = await _sess()
    await state.add_transcript(sid, "ai", "Good. Click the Models tab at the top of the editor.")
    walk._set(sid, {"step": 0, "i": 3, "say": "Click the Models tab at the top.", "title": "Open the bot's Models tab"})
    assert not await walk._speak(sid, "Hmm, nice. Click the Models tab at the top.", 0, 3)
    assert spoken(log) == []
    walk._set(sid, {"step": 1, "i": 2, "say": "Click the sliders icon on the ASR row, the Deepgram one.",
                    "title": "Fix the ears: speech recognition in Hindi"})
    assert await walk._speak(sid, "Click the sliders icon on the ASR row, the Deepgram one.", 1, 2)
    assert spoken(log) == ["Click the sliders icon on the ASR row, the Deepgram one."]


# ---------------- a popup that's open counts as the page ----------------

def test_a_box_in_the_open_popup_counts_as_on_the_page():
    items = [{"text": "Models", "box": [0, 0, 1, 1]}, {"text": "Deepgram - nova-3", "box": [0, 0, 1, 1]}]
    popup = {"title": "ASR", "labels": ["Vendor *", "Credential *", "Language", "Model"], "ts": time.time()}
    lang = {"type": "Language=Hindi", "say": "Now set Language to Hindi (India)."}
    assert walk._here(items, lang) is False                          # a dropdown, not a form box: unseen before
    assert walk._here(items, lang, popup) is True
    assert walk._here(items, {"click": "Close", "say": "Close it."}, popup) is False


async def test_no_no_when_the_step_is_already_done_on_their_page(log, monkeypatch):
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "phase": "guide",
                             "step_index": 2})
    walk._set(sid, {"step": 2, "i": 3, "say": "Click the language dropdown, the one that says English.",
                    "title": "Find a Hindi voice on Murf FALCON"})

    async def done(sid_, sess, step):
        return True                                                  # e.g. 'Hindi - India' is chosen on the page

    async def no_wait(*a, **k):
        return None

    async def here(*a, **k):
        return {"kind": "ok"}
    monkeypatch.setattr(walk, "step_done_now", done)
    monkeypatch.setattr(walk, "after_click", no_wait)
    monkeypatch.setattr(walk, "where_now", here)
    await walk._wrong_click(sid, "Select language: English - India", 2, 3)
    assert not [t for t in spoken(log) if t.startswith("No,")]


# ---------------- an answer waits for the click being reacted to ----------------

async def test_an_answer_right_after_a_click_waits_for_the_guide_to_see_the_new_page():
    sid = await _sess()
    lock = walk._lock(sid)
    await lock.acquire()                                             # the guide is reacting to a click

    async def done_soon():
        await asyncio.sleep(0.3)
        lock.release()
    asyncio.get_running_loop().create_task(done_soon())
    t0 = time.time()
    await walk.settled(sid)
    assert 0.25 <= time.time() - t0 < 1.0                            # waited for it, not longer
    t0 = time.time()
    await walk.settled(sid)
    assert time.time() - t0 < 0.05                                   # nothing in progress: no wait at all


async def test_murfs_voice_list_is_fetched_when_the_call_is_made(monkeypatch):
    from app.integrations import murf
    asked = []

    async def voices(model="FALCON"):
        asked.append(model)
        return {}
    monkeypatch.setattr(murf, "voices", voices)
    await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    await asyncio.sleep(0.05)
    assert sorted(asked) == ["FALCON", "GEN2"]
