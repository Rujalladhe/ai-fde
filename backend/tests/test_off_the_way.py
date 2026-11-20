"""Off the way: look at the page first, then say where they are and the way back (Rujal, call 3df285eb).

Waiting for the sliders on the Models tab, they clicked "My Agents" and landed on the agents list. The AI said "No,
that's not it. Click the sliders icon on the ASR row" (not on that page) and, to "where is it?", "Okay, pointing at it
now" (nothing to point at). "It should identify the screenshot first, then say: you're on the wrong page, go to this
page, then Models, and point at that first."
"""
import asyncio

from app.agents import llm
from app.llm import brain
from app.session import expect, pinpoint, talk, walk
from app.vision import dom

from .test_one_step import BOT, LIST, MODELS, _call, _on, _reaction_then, log, pub, spoken  # noqa: F401

ACCOUNT = "https://console.agora.io/account/settings"
LIST_ITEMS = [{"t": "My Agents", "b": [300, 80, 200, 30]}, {"t": "PizzaCo Hindi Bot", "b": [300, 200, 300, 24]},
              {"t": "ImplementAI Escalation", "b": [300, 260, 300, 24]}]
BOT_ITEMS = [{"t": "PizzaCo Hindi Bot", "b": [300, 40, 300, 30]}, {"t": "Prompt", "b": [300, 100, 80, 24]},
             {"t": "Models", "b": [400, 100, 80, 24]}]
MODELS_ITEMS = BOT_ITEMS + [{"t": "Deepgram - nova-3", "b": [300, 300, 300, 24]}]


async def _go(sid, url, title, items, page=True):
    """The tab in front shows another page (the extension's tab event and snapshot)."""
    await _on(sid, url)
    await dom.on_snapshot(sid, {"url": url, "title": f"{title} | Agora Console", "items": items})
    if page:
        await walk.on_page(sid, url)


async def _click_then_page(sid, label, url, title, items):
    """A click, and ~0.2 s later the page it led to (as on a real call)."""
    from .test_one_step import click
    task = asyncio.create_task(click(sid, label))
    await asyncio.sleep(0.2)
    await _go(sid, url, title, items)
    await task


async def _until(cond, s=3.0):
    for _ in range(int(s / 0.05)):
        if cond():
            return True
        await asyncio.sleep(0.05)
    return cond()


async def _models_step(log):
    sid = await _call(1, MODELS)                                     # step 2: waiting for the ASR sliders
    await _go(sid, MODELS, "PizzaCo Hindi Bot", MODELS_ITEMS)
    assert expect.current(sid).value == "Open ASR settings|Deepgram - nova-3"
    log.clear()
    return sid


async def test_the_way_to_an_action_includes_earlier_steps():
    from app.db import get_db
    guide = await get_db().guides.find_one({"_id": "agora-murf-hindi-fix"})
    labels = [walk._label(a) for a in walk.route(guide, 1, 2)]
    assert labels == ["Agents|My Agents", "PizzaCo Hindi Bot", "Models", "Open ASR settings|Deepgram - nova-3"]


async def test_3df285eb_my_agents_says_where_they_are_and_points_the_way_back(log):
    sid = await _models_step(log)
    await _click_then_page(sid, "My Agents", LIST, "Agents", LIST_ITEMS)
    assert await _until(lambda: spoken(log))
    assert spoken(log) == ["That took you to the Agents page. Click PizzaCo Hindi Bot."]   # not "Click the sliders"
    assert "PizzaCo Hindi Bot" in [p.get("target") for p in pub(log, "point")]             # the way back is shown
    assert expect.current(sid).value == "PizzaCo Hindi Bot"
    assert walk.current(sid)["say"].startswith("Click the sliders")                       # the action stays the goal


async def test_clicking_the_way_back_says_each_next_click_then_the_action(log):
    sid = await _models_step(log)
    await _click_then_page(sid, "My Agents", LIST, "Agents", LIST_ITEMS)
    await _until(lambda: spoken(log))
    log.clear()
    await _click_then_page(sid, "PizzaCo Hindi Bot  Live · 2 days ago", BOT, "PizzaCo Hindi Bot", BOT_ITEMS)
    assert await _until(lambda: spoken(log))
    assert len(spoken(log)) == 1 and _reaction_then(spoken(log)[0], "Click the Models tab at the top.")
    assert pub(log, "feedback") and all(f["ok"] for f in pub(log, "feedback"))   # a tick, never a cross
    log.clear()
    await _click_then_page(sid, "Models", MODELS, "PizzaCo Hindi Bot", MODELS_ITEMS)
    assert await _until(lambda: spoken(log))
    await asyncio.sleep(0.3)
    assert len(spoken(log)) == 1
    assert _reaction_then(spoken(log)[0], "Click the sliders icon on the ASR row, the Deepgram one.")
    assert expect.current(sid).value == "Open ASR settings|Deepgram - nova-3"
    assert not walk.current(sid).get("back")


async def test_where_is_it_on_another_page_names_the_page_and_the_way_back(log, monkeypatch):
    sid = await _models_step(log)
    await _go(sid, LIST, "Agents", LIST_ITEMS, page=False)          # left without a click we saw
    shown = []

    async def show_after(sid_, label, why="asked"):
        shown.append(label)
    monkeypatch.setattr(pinpoint, "show_after_speaking", show_after)
    monkeypatch.setattr(talk, "spoke_recently", lambda _sid: True)
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "Where is it?"}])])
    await asyncio.sleep(0.05)
    assert out == "That's not on this page. You're on the Agents page. Click PizzaCo Hindi Bot first."
    assert shown == ["PizzaCo Hindi Bot"]                           # never "Okay, pointing at it now" at nothing
    assert expect.current(sid).value == "PizzaCo Hindi Bot"


async def test_where_is_it_on_its_own_page_still_points(log, monkeypatch):
    sid = await _models_step(log)
    shown = []

    async def show_after(sid_, label, why="asked"):
        shown.append(label)
    monkeypatch.setattr(pinpoint, "show_after_speaking", show_after)
    monkeypatch.setattr(talk, "spoke_recently", lambda _sid: True)
    out = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": "Where is it?"}])])
    await asyncio.sleep(0.05)
    assert out == "Okay, pointing at it now." and shown and "Open ASR settings" in shown[0]


async def test_a_wrong_button_on_the_same_page_is_still_just_no(log):
    sid = await _models_step(log)
    from .test_one_step import click
    task = asyncio.create_task(click(sid, "Agent Analytics", nav=False, role="button"))
    await asyncio.sleep(0.1)
    await dom.on_snapshot(sid, {"url": MODELS, "title": "PizzaCo Hindi Bot | Agora Console", "items": MODELS_ITEMS})
    await task
    assert spoken(log) == ["No, that's not it. Click the sliders icon on the ASR row, the Deepgram one."]


async def test_a_page_off_the_way_gets_claude_to_look(log, monkeypatch):
    sid = await _models_step(log)
    monkeypatch.setattr(llm, "enabled", lambda: True)
    asked = []

    async def fake_ask(model_cls, system, content, **kw):
        asked.append(str(content))
        return walk.WayBack(page="Account", on_the_way=False, target="Agent Studio",
                            say="Click Agent Studio in the top menu.")
    monkeypatch.setattr(llm, "ask", fake_ask)
    await _click_then_page(sid, "Account", ACCOUNT, "Account",
                           [{"t": "Account settings", "b": [300, 40, 300, 30]}, {"t": "Profile", "b": [300, 100, 80, 24]}])
    assert await _until(lambda: spoken(log))
    assert spoken(log) == ["That took you to the Account page. Click Agent Studio in the top menu."]
    assert "Agents -> PizzaCo Hindi Bot -> Models -> Open ASR settings" in asked[0]
    assert "They clicked 'Account' by mistake" in asked[0] and "Account settings" in asked[0]
    assert expect.current(sid).value == "Agent Studio"


async def test_leaving_without_a_click_is_noticed(log, monkeypatch):
    monkeypatch.setattr(walk, "OFF_ROUTE_WAIT_S", 0.1)
    sid = await _models_step(log)
    await _go(sid, LIST, "Agents", LIST_ITEMS)                      # the Back button: the address changed, no click
    assert await _until(lambda: spoken(log))
    assert spoken(log) == ["That took you to the Agents page. Click PizzaCo Hindi Bot."]
