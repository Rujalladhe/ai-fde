"""Fixes from Rujal's call 9234775d (2026-11-20 00:57): "it hallucinates, confuses me and calls the wrong tools".
Each test is one moment from that call, and the local logs + graders that now show such moments."""
import json
import time

import pytest

from app import trace
from app.agora import connector
from app.llm import brain
from app.session import actions, expect, pinpoint, state, talk, voice
from app.vision import dom, ocr
from app.ws import hub

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
import graders  # noqa: E402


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


async def _call(step_index=0):
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True, "step_index": step_index,
                             "phase": "guide"})
    talk.report(sid, "ai", False)
    return sid


def _page(sid, items):
    """The extension's page snapshot, as dom.on_snapshot keeps it (and matched to the shared screen)."""
    dom._snap[sid] = {"ts": time.time(), "url": "https://console.agora.io/agents/x?tab=models", "title": "Agent Details",
                      "items": items, "offscreen": []}
    dom._link[sid] = {"until": time.time() + 60, "sx": 1, "sy": 1, "ox": 0, "oy": 0}
    ocr.put_latest(sid, {"jpeg": b"", "items": items, "text": ocr.ocr_text(items), "w": 1280, "h": 720, "ts": time.time(),
                         "changed": True, "source": "page"})


def _item(text, y, **kw):
    return {"text": text, "box": [100, y, 120, 20], "score": 1.0, **kw}


# ---- 311-321 s: Re-Publish Agent was greyed out; 7 clicks, "Yes, that's it!" 4 times ----

async def test_greyed_out_because_already_published_is_said_plainly_and_the_guide_moves_on(log, monkeypatch):
    from app.session import watcher
    sid = await _call(step_index=4)                       # "Publish the fix"; the bot was published in an earlier call
    _page(sid, [_item("Re-Publish Agent", 40, kind="button", disabled=True), _item("Models", 90, kind="button")])
    proven = []
    monkeypatch.setattr(watcher, "step_proven", lambda sid_, idx, guide: proven.append(idx))
    for _ in range(3):
        await pinpoint.on_customer_click(sid, "Re-Publish Agent Concierge", nav=False)
        pinpoint._fb_at.pop(sid, None)
    spoken = [x[1] for x in log if x[0] == "speak"]
    assert spoken == ["It's greyed out because that's already done, so there's nothing to click."]
    assert proven == [4]


async def test_publish_counts_as_done_when_re_publish_is_greyed_out_with_nothing_unpublished():
    connector.begin_call("pizzaco")
    greyed = [_item("PizzaCo Hindi Bot", 10), _item("LIVE", 10), _item("Re-Publish Agent", 10, disabled=True)]
    assert await connector.step_check("published", greyed, "pizzaco") is True
    pending = greyed + [_item("Unpublished changes", 30)]
    assert await connector.step_check("published", pending, "pizzaco") is False
    connector.begin_call("pizzaco")                        # (the "had changes, now none" rule is separate)
    clickable = [_item("PizzaCo Hindi Bot", 10), _item("Re-Publish Agent", 10)]
    assert await connector.step_check("published", clickable, "pizzaco") is False


async def test_a_greyed_out_button_is_never_praised_and_is_explained_once(log, monkeypatch):
    sid = await _call(step_index=4)                       # "Publish the fix", with unpublished changes but greyed out
    _page(sid, [_item("Unpublished changes", 20), _item("Re-Publish Agent", 40, kind="button", disabled=True),
                _item("Models", 90, kind="button")])
    asked = []

    async def respond(sid_, messages, event=False):
        asked.append(messages[-1]["content"])
        yield "It's greyed out because nothing changed since the last publish."
    monkeypatch.setattr(brain, "respond", respond)
    for _ in range(4):
        await pinpoint.on_customer_click(sid, "Re-Publish Agent Concierge", nav=False)
        pinpoint._fb_at.pop(sid, None)
    spoken = [x[1] for x in log if x[0] == "speak"]
    assert not any(s.startswith(("Yes", "Correct", "Great", "Perfect")) for s in spoken)
    assert spoken == ["It's greyed out because nothing changed since the last publish."]      # once, not 4 times
    assert len(asked) == 1 and "greyed out" in asked[0]
    assert all(d["ok"] is False for d in [x[1] for x in log if x[0] == "feedback"])
    sess = await state.get_session(sid)
    assert any("greyed-out" in e["text"] for e in sess["events"])


async def test_the_step_button_is_praised_once_not_on_every_click(log, monkeypatch):
    sid = await _call(step_index=4)
    _page(sid, [_item("Re-Publish Agent", 40, kind="button")])
    for _ in range(3):
        await pinpoint.on_customer_click(sid, "Re-Publish Agent", nav=False)
        pinpoint._fb_at.pop(sid, None)                     # (more than 2 s apart)
    acks = [x for x in log if x[0] == "speak"]
    assert len(acks) == 1


# ---- 99 s: "Where is it? I cannot see it." -> pointed at Models, while waiting for 'Deepgram - nova-3' ----

async def test_where_is_it_points_at_what_the_ai_is_waiting_for(log):
    sid = await _call(step_index=1)
    _page(sid, [_item("Models", 40), _item("ASR", 90), _item("Deepgram - nova-3", 130), _item("Open ASR settings", 170)])
    await state.update(sid, {"focus_target": "Models"}, publish=False)     # what the AI's last sentence started with
    await expect.from_ai(sid, "click", "Deepgram - nova-3", say="Click the sliders icon on the Deepgram row.")
    label, on_screen = await pinpoint.resolve_label(sid, "")
    assert on_screen and "Deepgram - nova-3" in label.split("|") and "Models" not in label


async def test_where_is_it_falls_back_to_the_last_topic_without_a_wait():
    sid = await _call(step_index=1)
    _page(sid, [_item("Models", 40), _item("Open ASR settings", 170)])
    expect.forget(sid)
    await state.update(sid, {"focus_target": "Models"}, publish=False)
    assert await pinpoint.resolve_label(sid, "") == ("Models", True)


# ---- 112.8 s: step 2 "set Language to Hindi" counted done when the panel opened ("Hindi (India) is set") ----

def _asr_panel(value):
    return [_item("ASR", 10, heading=True), _item("Language", 40), _item(value, 60, field="Language", kind="select"),
            _item("English (US)", 90), _item("Hindi (India)", 110), _item("Arabic (Egypt)", 130)]   # the open list


async def test_the_open_language_list_does_not_count_as_hindi_chosen():
    connector.begin_call("pizzaco")
    assert await connector.step_check("asr_hindi", _asr_panel("English (US)"), "pizzaco") is False
    assert await connector.step_check("asr_hindi", _asr_panel("Hindi (India)"), "pizzaco") is True


async def test_an_earlier_call_does_not_make_this_call_done():
    connector.remember("pizzaco", '"language": "hi"')               # a rehearsal earlier tonight set Hindi
    assert connector.seen("pizzaco").get("asr_language") == "hi"
    connector.begin_call("pizzaco")                                 # a new call starts
    assert await connector.step_check("asr_hindi", [_item("Configure your ASR, LLM and TTS models", 10)], "pizzaco") \
        is False
    assert await connector.remembered("asr_hindi", "pizzaco") is False


async def test_first_agent_start_forgets_earlier_calls(monkeypatch):
    async def start_agent(*a, **k):
        return "agent-x"
    monkeypatch.setattr("app.session.language.agora.start_agent", start_agent)
    from app.session import language
    s = await state.create_session("agora-console", "Dana", "agora-murf-hindi-fix", "pizzaco")
    connector.remember("pizzaco", '"language": "hi"')
    await language.start(s["_id"], "Hi Dana!")
    assert connector.seen("pizzaco") == {}


# ---- 287-289 s: "...can you repeat" then "...can you repeat it?" -> two answers, two instructs ----

def test_a_newer_turn_stops_the_older_answer():
    sid = "turns-1"
    first = brain._new_turn(sid)
    assert brain.superseded(sid, first) is False
    second = brain._new_turn(sid)
    assert brain.superseded(sid, first) is True and brain.superseded(sid, second) is False
    assert brain.superseded(sid, None) is False                      # events are never superseded


# ---- 354 s: "Mark it, then I'll move on." / 186 s: 'Click the red "CLICK THIS TAB" button' ----

def test_bookkeeping_words_are_not_spoken():
    s = brain._Sentences()
    out = s.feed("Locale is already hi-IN, so that's done. Mark it, then I'll move on. ") + [s.flush()]
    assert [x.strip() for x in out if x.strip()] == ["Locale is already hi-IN, so that's done."]


def test_the_tab_flash_title_never_becomes_the_tab_name():
    sid = "tabs-flash"
    tab = {"id": 7, "url": "https://murf.ai/api/dashboard", "active": False, "windowId": 1, "index": 3}
    actions.on_tabs(sid, [{**tab, "title": "Murf API"}])
    actions.on_tabs(sid, [{**tab, "title": "🔴 👉 CLICK THIS TAB"}])
    assert "CLICK THIS TAB" not in actions.tabs_line(sid) and "Murf API" in actions.tabs_line(sid)


async def test_switching_to_a_flashing_tab_is_named_by_its_real_title():
    sid = "tabs-flash-2"
    actions.on_tabs(sid, [{"id": 8, "title": "Murf API", "url": "https://murf.ai/api", "active": False, "windowId": 1}])
    ev = await actions.on_tab(sid, {"kind": "activated", "tabId": 8, "title": "🔴 👉 CLICK THIS TAB",
                                    "url": "https://murf.ai/api"})
    assert ev["tab"]["title"] == "Murf API"


# ---- local logs ----

async def test_the_call_log_records_what_was_said_done_and_seen(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_IN_TESTS", "1")
    monkeypatch.setattr(trace, "DIR", tmp_path)
    sid = await _call()
    await state.add_transcript(sid, "customer", "Where is it?")
    await state.add_event(sid, "tool", "AI used instruct", {"args": {"expect": "click", "value": "Models"}})
    await actions.record(sid, "click", "clicked 'Models'", {"label": "Models"})
    trace.screen(sid, "page", "Models\nASR", "Agent Details")
    trace.screen(sid, "page", "Models\nASR", "Agent Details")                    # unchanged: not logged twice
    recs = [json.loads(x) for x in (tmp_path / "sessions" / f"{sid}.jsonl").read_text().splitlines()]
    assert [r["kind"] for r in recs] == ["say", "event", "act", "screen"]
    assert recs[1]["data"]["args"]["value"] == "Models"


# ---- the graders, on the moments above ----

def _rec(t, kind, **kw):
    return {"ts": 1000 + t, "kind": kind, **kw}


def test_graders_flag_each_problem_seen_in_the_call():
    steps = [{"title": "Open the bot's Models tab", "short": "Open the Models tab."},
             {"title": "Fix the ears", "short": "Click the sliders on the ASR row, set Language to Hindi.",
              "check": "asr_hindi"}]
    recs = [
        _rec(0, "call_start", steps=steps),
        _rec(1, "say", role="ai", text="Hi Dana! We got your ticket. Is that the problem?"),
        _rec(10, "event", event="expect", text="Waiting", data={"value": "Deepgram - nova-3"}),
        _rec(11, "say", role="customer", text="Where is it? I cannot see it."),
        _rec(12, "event", event="highlight", text="Pointed at 'Models' 3.2 s after saying so"),
        _rec(20, "act", act="click", text="clicked 'Open ASR settings'", data={"label": "Open ASR settings", "nav": True}),
        _rec(21, "event", event="step_done", text="Step 2 done: Fix the ears"),
        _rec(24, "say", role="ai", text="Right. Good, Hindi (India) is set. Now open Voice Library in Murf."),
        _rec(30, "say", role="ai", text="Re-Publish Agent is greyed out right now, so something above it needs filling."),
        _rec(40, "event", event="tool", text="AI used instruct"),
        _rec(40.1, "say", role="ai", text="Okay. Click Re-Publish Agent, top right, then confirm."),
        _rec(40.4, "event", event="tool", text="AI used instruct"),
        _rec(40.5, "say", role="ai", text="Sure. Click Re-Publish Agent, top right, then confirm."),
        _rec(50, "act", act="click", text="clicked 'Re-Publish Agent'", data={"label": "Re-Publish Agent", "disabled": True}),
        _rec(50.4, "say", role="ai", text="Yes, that's it!"),
        _rec(52, "act", act="click", text="clicked 'Re-Publish Agent'", data={"label": "Re-Publish Agent", "disabled": True}),
        _rec(52.4, "say", role="ai", text="Yes, that's it!"),
        _rec(60, "say", role="ai", text="Locale is already hi-IN, so that's done. Mark it, then I'll move on."),
    ]
    found = graders.summary(graders.grade(recs))
    for check in ("stale_pointing", "step_without_value", "unsupported_claim", "greyed_then_click", "double_instruct",
                  "double_talk", "repeat_praise", "praise_disabled", "leaked_internal"):
        assert check in found, check


def test_graders_pass_a_clean_call():
    recs = [
        _rec(0, "call_start", steps=[]),
        _rec(1, "say", role="ai", text="Hi Dana! I'm the Agora Console AI support engineer. Is that the problem?"),
        _rec(5, "say", role="customer", text="Haan."),
        _rec(6, "say", role="ai", text="Great, let's fix it. Click Models, top left."),
        _rec(6.1, "event", event="tool", text="AI used instruct"),
        _rec(9, "act", act="click", text="clicked 'Models'", data={"label": "Models"}),
        _rec(9.3, "say", role="ai", text="Yes, that's it!"),
        _rec(11, "act", act="choose", text="chose 'Hindi (India)' in Language", data={"label": "Hindi (India)"}),
        _rec(12, "say", role="ai", text="Hindi (India) is set. Now click Save."),
    ]
    assert graders.grade(recs) == []


# ---- seen in the first live log (2026-11-20 01:49): select_guide with the guide's title -> "unknown guide" ----

async def test_select_guide_takes_the_title_and_never_restarts_the_guide_in_use():
    from app.llm import tools
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    await state.update(s["_id"], {"step_index": 2}, publish=False)
    out = await tools.run_tool(s["_id"], "select_guide", {"guide_id": "Invoices are not being delivered (fix)"})
    assert out.get("ok") and "already" in out["note"]
    assert (await state.get_session(s["_id"]))["step_index"] == 2                  # not restarted
    out = await tools.run_tool(s["_id"], "select_guide", {"guide_id": "no such guide"})
    assert "error" in out


async def test_browsing_after_the_call_is_not_logged(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_IN_TESTS", "1")
    monkeypatch.setattr(trace, "DIR", tmp_path)
    sid = "quiet-call"
    trace.write(sid, "act", act="click", text="clicked 'Inbox'")              # nothing in the call yet: skipped
    trace.write(sid, "say", role="ai", text="Click Models.")
    trace.write(sid, "act", act="click", text="clicked 'Models'")             # during the call: kept
    monkeypatch.setitem(trace._active, sid, time.time() - trace.QUIET_S - 1)
    trace.screen(sid, "page", "Inbox (3)", "Gmail")                              # 10 min after: skipped
    recs = [json.loads(x) for x in (tmp_path / "sessions" / f"{sid}.jsonl").read_text().splitlines()]
    assert [(r["kind"], r.get("text")) for r in recs] == [("say", "Click Models."), ("act", "clicked 'Models'")]
