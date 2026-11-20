"""What's really in front of the customer (Rujal, call 82d4f657): they shared their screen with the meeting tab in
front; the AI read its own Steps panel ("Find a Hindi voice on Murf FALCON") as proof that step 1 was done and said
"Oh, done already. Click the sliders on the ASR row". It should have said they're not on Agora and to go there.
And "where is it?" / "point to the slider" pointed at 'Models' (the first label of its last sentence): only what was
asked about may be pointed at."""
import pytest

from app.session import actions, apps, expect, pinpoint, state, talk, voice, watcher
from app.session import routes as routes_mod
from app.ws import hub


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


async def _call(step=0, **extra):
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "step_index": step, **extra})
    talk.report(sid, "ai", False)
    return sid


def _tabs(sid, front="meet"):
    actions.on_tabs(sid, [
        {"id": 1, "title": "Meet - ImplementAI", "url": f"http://localhost:5173/meet/{sid}", "active": front == "meet",
         "windowId": 1, "index": 0},
        {"id": 2, "title": "Agent Details | Agora Console", "url": "https://console.agora.io/agents/x?tab=models",
         "active": front == "agora", "windowId": 1, "index": 1},
    ])


def _frame(*lines):
    items = [{"text": t, "box": [0, i * 20, 200, 18]} for i, t in enumerate(lines)]
    return {"items": items, "text": "\n".join(lines), "changed": True, "w": 1000, "h": 800, "ts": 1.0}


MEETING = ("You're presenting to the assistant", "Stop presenting", "Steps", "Open the bot's Models tab",
           "Find a Hindi voice on Murf FALCON", "Put the Hindi voice and locale in Agora")


async def test_our_meeting_page_on_screen_proves_nothing(said):
    sid = await _call()
    _tabs(sid, front="meet")
    frame = _frame(*MEETING)
    await watcher.on_frame(sid, frame)
    assert frame["ours"] is True
    assert (await state.get_session(sid))["step_index"] == 0            # step 1 is NOT done
    assert not said


async def test_meeting_beside_the_product_only_the_products_words_count():
    sid = await _call()
    _tabs(sid, front="agora")                                       # Agora is in front, the meeting is visible too
    frame = _frame(*MEETING, "Murf - FALCON")
    assert not watcher.ours_in_front(sid, frame)
    kept = [it["text"] for it in (await watcher.without_our_lines(sid, frame))["items"]]
    assert "Find a Hindi voice on Murf FALCON" not in kept           # our Steps panel
    assert "Put the Hindi voice and locale in Agora" not in kept
    assert "Murf - FALCON" in kept                                    # the product's own row


async def test_after_sharing_the_meeting_tab_it_says_to_go_to_agora(said):
    sid = await _call()
    _tabs(sid, front="meet")
    await expect.after_share(sid)
    assert said[-1].startswith("I can see your screen, but not Agora Console yet. Go to the Agora Console tab: the ")


async def test_after_share_replaces_a_stale_please_share_line(said):
    sid = await _call()
    _tabs(sid, front="meet")
    await state.add_transcript(sid, "ai", "Please click Present now at the bottom, so I can see your screen.")
    await expect.after_share(sid)
    assert said[-1].startswith("I can see your screen, but not Agora Console yet.")


async def test_a_snapshot_from_a_tab_behind_is_ignored():
    sid = await _call()
    _tabs(sid, front="meet")
    assert not routes_mod._in_front(sid, "https://console.agora.io/agents/x?tab=models")
    _tabs(sid, front="agora")
    assert routes_mod._in_front(sid, "https://console.agora.io/agents/x?tab=models")


async def test_where_is_it_points_only_at_what_the_ai_is_waiting_for():
    sid = await _call(step=1, focus_target="Models")    # its last sentence began with "Good, you're on the Models tab."
    await expect.from_ai(sid, "click", "Deepgram - nova-3",
                         say="Click the sliders icon at the right end of the Deepgram row.")
    label, ok = await pinpoint.resolve_label(sid, "")
    assert ok and label.split("|")[0] == "Open ASR settings" and "Models" not in label


async def test_the_slider_means_the_sliders_icon():
    sid = await _call(step=1)
    label, ok = await pinpoint.resolve_label(sid, "slider")
    assert (label, ok) == ("Open ASR settings", True)


async def test_it_after_a_reply_is_the_thing_in_the_instruction():
    sid = await _call(step=1)
    guide = await state.get_guide(await state.get_session(sid))
    items = [{"text": "Models"}, {"text": "Deepgram - nova-3"}]
    reply = "Okay. Good, you're on the Models tab. Click the sliders icon at the right end of the Deepgram row."
    assert pinpoint.focus_from_reply(reply, items, guide["steps"][1]["target_text"], guide["steps"][1]) \
        == "Open ASR settings"
    assert pinpoint.focus_from_reply("Click the Email tab at the top, then fix the sender.",
                                     [{"text": "Email"}, {"text": "Sender email"}]) == "Email"


async def test_where_is_it_on_the_meeting_page_is_not_pointed_at():
    sid = await _call(step=1)
    await expect.from_ai(sid, "click", "Deepgram - nova-3", say="Click the sliders icon.")
    from app.vision import ocr
    frame = _frame(*MEETING)
    frame["ours"] = True

    async def latest(_sid):
        return frame
    import unittest.mock as m
    with m.patch.object(ocr, "latest_frame", latest):
        label, ok = await pinpoint.resolve_label(sid, "")
    assert label and not ok                                # tell them to go to the product tab instead


def test_go_line():
    pack = {"apps": [{"id": "agora", "name": "Agora Console", "url": "console.agora.io"}]}
    sid = "go-line"
    assert apps.go_line(sid, pack, "agora") == \
        "Go to the Agora Console tab at the top of your browser, or open console.agora.io in a new tab."
    actions.on_tabs(sid, [{"id": 1, "title": "Google", "url": "https://google.com", "active": True, "windowId": 1}])
    assert apps.go_line(sid, pack, "agora") == \
        "Let's open console.agora.io in a new tab: click the plus sign at the top of your browser, right after your last tab."
