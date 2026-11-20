"""Conversational, never quiet (Rujal, 2026-11-20): "as soon as I click it should guide me, I shouldn't have to say
'I clicked it'; use 'hmm, nice', 'oh yeah', not 'that's it' every time; it shouldn't stop in between; when the meeting
starts it should say it can't see the Agora Console and ask me to open it, and to open Murf in another tab"."""
import time

import pytest

from app.llm import brain
from app.session import actions, apps, clips, expect, pinpoint, state, talk, voice, watcher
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


async def _call(**extra):
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, **extra})
    talk.report(sid, "ai", False)
    return sid


def _tabs(sid, *more):
    actions.on_tabs(sid, [{"id": 1, "title": "Meet - ImplementAI", "url": "http://localhost:5173/meet/" + sid,
                           "active": True, "windowId": 1, "index": 0}, *more])


async def test_reactions_vary_and_never_repeat_back_to_back():
    sid = "ack-test"
    seen = []
    for _ in range(12):
        seen.append(await clips.phrase(sid, "ok", "en"))
        clips.used_ack(sid)
    assert all(a != b for a, b in zip(seen, seen[1:]))
    assert len(set(seen)) >= 3 and "Yes, that's it!" not in seen
    assert not clips.ack_due(sid)                      # just reacted: the next line goes straight on
    clips._ack_at[sid] = time.time() - clips.ACK_GAP_S - 1
    assert clips.ack_due(sid)
    assert await clips.phrase(sid, "ok", "hi") in clips.ACKS["hi"]


async def test_the_guide_knows_the_line_after_each_click():
    sid = await _call()
    guide = await state.get_guide(await state.get_session(sid))
    first, ears = guide["steps"][0], guide["steps"][1]
    assert pinpoint.next_after(first, "Open Agent Studio") == "Now click Agents on the left."
    assert pinpoint.next_after(first, "Agents") == "Now click PizzaCo Hindi Bot."          # not Agent Studio's line
    assert pinpoint.next_after(first, "PizzaCo Hindi Bot Published") == "Now click the Models tab at the top."
    assert pinpoint.next_after(first, "Billing") == ""
    assert pinpoint.next_after(ears, "Open ASR settings") == "Now set Language to Hindi (India)."


async def test_a_click_on_the_way_is_answered_at_once(said):
    sid = await _call()
    await pinpoint.on_customer_click(sid, "Agents", True)
    assert said[0] in clips.ACKS["en"]                  # a short varied reaction...
    assert said[-1] == "Now click PizzaCo Hindi Bot."    # ...and what's next, without them saying "I clicked it"


async def test_quiet_after_a_reaction_says_the_instruction_nobody_heard(said):
    sid = await _call()
    since = time.time()
    await expect.from_ai(sid, "click", "Models", say="Click the Models tab.")
    await expect.keep_going(sid, since, "They clicked Agents.", wait=0)
    assert said == ["Click the Models tab."]


async def test_no_extra_line_when_something_was_already_said(said):
    sid = await _call()
    since = time.time()
    await expect.from_ai(sid, "click", "Models", say="Click the Models tab.")
    await state.add_transcript(sid, "ai", "Click the Models tab.")
    talk.get(sid).clip_until = 0
    await expect.keep_going(sid, since - 0.01, "They clicked Agents.", wait=0)
    assert said == []


async def test_an_empty_follow_up_never_leaves_the_call_silent(said, monkeypatch):
    """785e13b1, 431 s: "Yes, that's it!", then Claude's follow-up came back empty: 20 s of silence."""
    sid = await _call()

    async def empty(sid, messages, event=False):
        if False:
            yield ""
    monkeypatch.setattr(brain, "respond", empty)

    async def no_wait(sid, max_s=1.2):
        return None
    monkeypatch.setattr(expect, "_settled", no_wait)
    e = await expect.from_ai(sid, "tab_open", "Agent Details")
    await expect.react_done(sid, e)
    import asyncio
    for _ in range(60):
        if len(said) >= 2:
            break
        await asyncio.sleep(0.1)
    # One action at a time (session/walk.py): the reaction and the step's own next action, as one line.
    assert any(said[-1].startswith(a + " ") for a in clips.ACKS["en"])
    assert said[-1].endswith("Now open Agora Console, console.agora.io, in a new tab: the plus sign at the top of your "
                              "browser.")


async def test_opening_asks_to_open_the_app_first(said):
    sid = await _call()
    _tabs(sid)                                          # only the meeting tab: no Agora Console yet
    await expect.after_share(sid)
    assert said[-1] == "I can see your screen, but not Agora Console yet. Let's open console.agora.io in a new tab: click the plus sign at the top of your browser, right after your last tab."


async def test_next_app_not_open_asks_to_open_it_in_another_tab():
    sid = await _call()
    _tabs(sid, {"id": 2, "title": "Agent Details | Agora Console", "url": "https://console.agora.io/agent",
                "active": False, "windowId": 1, "index": 1})
    pack = await apps._pack("agora-console")
    guide = await state.get_guide(await state.get_session(sid))
    apps._last[sid] = {"app": "agora", "ts": time.time(), "said": set()}
    assert await watcher._switch_to(sid, guide["steps"][2]) == ("Now open murf.ai in a new tab: click the plus sign at the top of your browser, right after "
                                                                "your last tab.")
    assert apps.go_line(sid, pack, "agora") == \
        "Go to the Agora Console tab: the second tab from the left, at the top of your browser."
