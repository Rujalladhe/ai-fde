"""Learn-by-watching, learning from past calls, customer memory, and language switching. No real tokens."""
import asyncio

from app import i18n
from app.agents import learn, llm, reflect
from app.db import get_db
from app.learn import recorder
from app.session import escalation, language, state
from app.vision import ocr

from .helpers import screen


def test_language_names_and_requests():
    assert i18n.resolve("Hindi") == "hi" and i18n.resolve("ar-AE") == "ar" and i18n.resolve("हिन्दी") == "hi"
    assert i18n.resolve("klingon") is None
    assert i18n.requested_language("Can you speak Hindi please?") == "hi"
    assert i18n.requested_language("switch to Arabic") == "ar"
    assert i18n.requested_language("I clicked in Settings") is None
    assert i18n.tts_params("hi") == {"voiceId": "en-IN-samar", "locale": "hi-IN"}
    assert i18n.tts_params("ar")["voiceId"] == i18n.tts_params("hi")["voiceId"]   # same voice keeps the persona


async def _sync_fire(monkeypatch):
    pending = []
    monkeypatch.setattr(recorder, "fire", lambda coro: pending.append(coro))
    monkeypatch.setattr(recorder, "AFTER_DELAY_S", 0)
    return pending


async def _record_demo(monkeypatch) -> str:
    pending = await _sync_fire(monkeypatch)
    s = await state.create_session("invoiceflow", "Rujal", None, None, kind="teach",
                                   teach={"title": "Open email settings", "status": "recording", "run_id": None})
    sid = s["_id"]
    await state.add_transcript(sid, "expert", "First I open Settings at the bottom of the menu")
    await ocr.store_frame(sid, screen(["Dashboard", "Invoices", "Settings"]))
    assert await recorder.on_action(sid, {"kind": "click", "label": "Settings"})
    await ocr.store_frame(sid, screen(["Dashboard", "Workspace settings", "General   Email"]))
    for c in pending:
        await c
    pending.clear()
    assert await recorder.on_action(sid, {"kind": "click", "label": "Settings"}) is None   # duplicate dropped
    return sid


async def test_recording_keeps_before_and_after_screens(monkeypatch):
    sid = await _record_demo(monkeypatch)
    acts = await recorder.list_actions(sid)
    assert len(acts) == 1 and acts[0]["label"] == "Settings" and acts[0]["image"]
    doc = await get_db().teach_actions.find_one({"_id": acts[0]["id"]})
    assert "Workspace" in doc["after"]["text"] and doc["circled"]       # the click target was circled


def test_checker_finds_real_problems():
    actions = {1: {"n": 1, "kind": "click", "label": "Settings",
                   "before_frame": {"items": [{"text": "Settings", "box": [0, 0, 10, 10]}, {"text": "Dashboard", "box": [0, 0, 1, 1]}]},
                   "after_frame": {"items": [{"text": "Workspace settings", "box": [0, 0, 1, 1]}, {"text": "Dashboard", "box": [0, 0, 1, 1]}]}}}
    good = {"steps": [{"source_action": 1, "title": "Open Settings", "instruction": "Click Settings.",
                       "target_text": "Settings", "success_text": "Workspace settings", "mistakes": []}]}
    assert learn.check(good, actions) == ([], [])
    bad = {"steps": [{"source_action": 1, "title": "x", "instruction": "Click it.", "target_text": "Billing",
                      "success_text": "Dashboard", "mistakes": [{"pattern": "(", "say": "oops"}]}]}
    issues, _ = learn.check(bad, actions)
    assert any("not visible" in i for i in issues)
    assert any("already on the screen BEFORE" in i for i in issues)
    assert any("not a valid regex" in i for i in issues)


def _draft(success: str) -> learn.GuideDraft:
    return learn.GuideDraft(title="Open email settings", type="setup", keywords="email settings sender",
                            done_message="All set.", steps=[learn.StepDraft(
                                source_action=1, title="Open Settings", instruction="Click Settings in the left menu.",
                                simpler_hint="It's the last item on the left.", where="bottom left",
                                target_text="Settings", success_text=success, mistakes=[])])


async def test_learning_team_writes_checks_fixes_and_saves(monkeypatch):
    sid = await _record_demo(monkeypatch)
    calls = []

    async def fake_ask(model_cls, system, content, run=None, **kw):
        calls.append(content)
        # The Writer picks text that was already there before the click; the Fixer corrects it.
        return _draft("Dashboard" if len(calls) == 1 else "Workspace settings")
    monkeypatch.setattr(llm, "ask", fake_ask)

    draft = await learn.run_learning(sid, "Open email settings")
    assert len(calls) == 2                                      # Writer, then one Fixer round
    assert "First I open Settings" in str(calls[0])             # narration reached the Writer
    assert draft["steps"][0]["success_text"] == "Workspace settings"
    run = await get_db().agent_runs.find_one({"session_id": sid, "graph": "learn"})
    assert run["status"] == "done" and run["nodes"]["fixer"]["status"] == "done"
    saved = await get_db().guide_drafts.find_one({"_id": sid})
    assert saved["guide"]["steps"][0]["image"].endswith(".jpg")
    assert (await state.get_session(sid))["teach"]["status"] == "draft"


async def test_learning_team_repairs_when_fixer_cannot(monkeypatch):
    sid = await _record_demo(monkeypatch)

    async def stubborn(model_cls, system, content, run=None, **kw):
        return _draft("Dashboard")
    monkeypatch.setattr(llm, "ask", stubborn)
    draft = await learn.run_learning(sid)
    assert draft["steps"][0]["success_text"] == ""             # unsafe proof removed, human told why
    saved = await get_db().guide_drafts.find_one({"_id": sid})
    assert any("judge from the screenshot" in w for w in saved["warnings"])


async def _finished_help_call(monkeypatch, name="Priya") -> str:
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    s = await state.create_session("invoiceflow", name, "invoiceflow-fix-delivery", "acme-" + name.lower(), language="hi")
    sid = s["_id"]
    await state.bump_try(sid)
    await state.bump_try(sid)
    await state.add_event(sid, "retry", "Retry 2 on step 1: can't find Settings")
    await state.update(sid, {"expert": {"qid": "q", "question": "Can we use acme.com?", "name": "Rujal", "channel": "slack",
                                        "status": "answered", "answer": "No, only acme-invoices.com is verified."}})
    await escalation.finish(sid, "Resolved: test passed")
    return sid


async def test_reflection_learns_and_remembers(monkeypatch):
    sid = await _finished_help_call(monkeypatch)
    monkeypatch.setattr(llm, "enabled", lambda: True)

    async def coach(model_cls, system, content, run=None, **kw):
        if model_cls is reflect.Case:
            return reflect.Case(symptom="invoices not delivered", root_cause="typo in sender domain",
                                fix="corrected the sender email", keywords="sender domain not verified invoices")
        assert "Retry 2 on step 1" in content
        return reflect.Reflection(summary="Customer struggled to find Settings.", customer_note="Prefers Hindi.", lessons=[
            reflect.Lesson(kind="hint", step_index=0, title="Settings is hard to find",
                           proposal="Look at the very bottom of the left menu, under Recurring.", evidence="2 retries"),
            reflect.Lesson(kind="faq", title="Other domains", question="Can we use acme.com?",
                           proposal="No, only acme-invoices.com is verified.", evidence="expert answered"),
            reflect.Lesson(kind="mistake", step_index=0, title="bad", pattern="(", say="x", evidence="-"),
            reflect.Lesson(kind="hint", step_index=9, title="no such step", proposal="something long enough", evidence="-"),
        ])
    monkeypatch.setattr(llm, "ask", coach)
    res = await reflect.run_reflection(sid)
    assert res == {"lessons": 2}                                  # invalid regex + missing step dropped
    db = get_db()
    faq = await db.lessons.find_one({"session_id": sid, "kind": "faq"})
    hint = await db.lessons.find_one({"session_id": sid, "kind": "hint"})
    assert faq["status"] == "applied" and hint["status"] == "pending"
    assert await db.doc_chunks.find_one({"pack_id": "invoiceflow", "text": {"$regex": "only acme-invoices.com"}})

    await reflect.apply_lesson(hint["_id"])
    guide = await db.guides.find_one({"_id": "invoiceflow-fix-delivery"})
    assert guide["steps"][0]["simpler_hint"].startswith("Look at the very bottom")

    again = await state.create_session("invoiceflow", "Priya", None, "acme-priya")
    assert again["returning"]["calls"] == 1 and again["language"] == "hi"
    assert again["returning"]["note"] == "Prefers Hindi."
    assert (await reflect.run_reflection(sid)) == {"already": True}


async def test_smooth_call_skips_the_coach(monkeypatch):
    monkeypatch.setattr(escalation, "fire", lambda coro: coro.close())
    monkeypatch.setattr(llm, "enabled", lambda: True)

    async def only_case(model_cls, *a, **k):
        assert model_cls is reflect.Case, "the Coach should not run for a perfect call"
        return reflect.Case(symptom="needed help sending invoices", root_cause="sender email typo",
                            fix="fixed the sender email in Settings", keywords="invoices delivery sender")
    monkeypatch.setattr(llm, "ask", only_case)
    s = await state.create_session("invoiceflow", "Sam", "invoiceflow-fix-delivery", "acme-sam")
    await escalation.finish(s["_id"], "Resolved: test passed")
    assert await reflect.run_reflection(s["_id"]) == {"lessons": 0}
    run = await get_db().agent_runs.find_one({"session_id": s["_id"], "graph": "reflect"})
    assert run["nodes"]["coach"]["status"] == "skipped" and run["nodes"]["memory"]["status"] == "done"
    assert run["nodes"]["case"]["status"] == "done"                     # a smooth call still teaches a solution
    from app.agents import cases
    found = await cases.search("invoiceflow", "my invoices are not sent, sender problem")
    assert any(c["fix"].startswith("fixed the sender email") for c in found)


async def test_language_switch_rejoins_agent(monkeypatch):
    joined = []

    async def fake_start(session_id, channel, secret, greeting, lang="en", kind=""):
        joined.append((lang, greeting))
        return "agent-2"

    async def fake_stop(agent_id, channel):
        joined.append(("left", agent_id))

    async def no_sleep(_):
        return None
    from app.agora import agent as agora
    monkeypatch.setattr(agora, "start_agent", fake_start)
    monkeypatch.setattr(agora, "stop_agent", fake_stop)
    monkeypatch.setattr(language, "fire", lambda coro: pending.append(coro))
    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    pending = []
    s = await state.create_session("invoiceflow", "Omar", "invoiceflow-fix-delivery", "acme")
    await state.update(s["_id"], {"agent_id": "agent-1"})
    res = await language.switch(s["_id"], "Arabic")
    assert res["language"] == "ar"
    await pending[0]
    after = await state.get_session(s["_id"])
    assert after["language"] == "ar" and after["agent_id"] == "agent-2"
    assert joined[0] == ("left", "agent-1") and joined[1][0] == "ar"
    assert "Click Settings" in joined[1][1]                    # carries on with the current step
    assert (await language.switch(s["_id"], "xx"))["error"]


def test_speak_text_fits_agora_limit_and_noise_settings():
    from app.agora import agent as agora
    hindi = "नमस्ते। " * 80 + "अब Settings पर क्लिक करें।"
    parts = agora.split_for_speak(hindi)
    assert len(parts) > 1 and all(len(p.encode()) <= 512 for p in parts)
    assert "".join(parts).replace(" ", "") == hindi.replace(" ", "")
    assert agora.split_for_speak("Click Settings.") == ["Click Settings."]
    td = agora.turn_detection("en")["config"]
    assert td["start_of_speech"]["vad_config"]["speaking_interrupt_duration_ms"] >= 200   # a click can't stop the AI
    assert agora.speaker_lock() == {}                                    # speaker lock off by default (see config)
    assert agora.turn_detection("hi")["config"]["end_of_speech"]["mode"] == "vad"         # semantic is English/Chinese only


def test_teach_call_answers_after_2s_of_silence():
    """Call 81181927: semantic end-of-speech (320 ms) answered every half-sentence of the expert. Call 21ed3827: 3 s
    (Agora 2 s + a 1 s hold, then the reply was written) made the AI speak 4-5 s after them. Rujal: 2 s."""
    from app.agora import agent as agora
    for lang in ("en", "hi"):
        eos = agora.turn_detection(lang, "teach")["config"]["end_of_speech"]
        assert eos == {"mode": "vad", "vad_config": {"silence_duration_ms": 1000}}
        body = agora.build_join_body("s", "c", "x", "hi", lang, "teach")["properties"]
        assert body["turn_detection"]["config"]["end_of_speech"]["vad_config"]["silence_duration_ms"] == 1000
    assert agora.turn_detection("en", "help")["config"]["end_of_speech"]["mode"] == "semantic"   # customer calls unchanged


def test_apprentice_never_chains_unanswered_questions():
    """Call 81181927: the AI asked 24 questions, one every 12 s, while nobody answered."""
    from app.learn import curious
    now = 1000.0
    asked = [{"role": "expert", "text": "Okay.", "ts": 900.0}, {"role": "ai", "text": "What is UDP here?", "ts": 910.0}]
    assert curious._waiting_on_ai_question(asked, now)                       # demo: waits for them, however long
    assert not curious._waiting_on_ai_question(asked, now, in_round=True)    # after Finish: next one after 20 s
    assert curious._waiting_on_ai_question(asked, 920.0, in_round=True)
    answered = asked + [{"role": "expert", "text": "It's the protocol.", "ts": 950.0}]
    assert not curious._waiting_on_ai_question(answered, now)
    assert curious._waiting_on_ai_question(asked, 920.0, acted_at=915.0)       # went on clicking, but only 10 s ago
    assert not curious._waiting_on_ai_question(asked, 930.0, acted_at=915.0)  # 20 s and they're busy: next pause
    assert curious.QUIET_S == 5.0 and curious.CLICK_QUIET_S == 5.0       # b41bf5b0: "only when I'm quiet for 5 s"
    from app.config import get_settings
    assert get_settings().teach_end_of_speech_ms + get_settings().teach_reply_hold_s * 1000 == 2000   # 2 s of quiet


async def test_apprentice_stays_quiet_when_the_expert_only_paused():
    """Agora ends the turn after 2 s; if the expert is talking again 1 s later, the AI says nothing."""
    from app.llm import brain
    from app.session import talk
    sid = (await state.create_session("invoiceflow", "Rujal", None, None, kind="teach",
                                      teach={"status": "recording", "title": "x", "doubts": []}))["_id"]


    async def again():
        await asyncio.sleep(0.2)
        talk.report(sid, "customer", True)          # talking again during the hold
    t = asyncio.create_task(again())
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "So the phone numbers that we'll have"}])]
    await t
    sess = await state.get_session(sid)
    assert out == [] and [l["role"] for l in sess["transcript"]] == ["expert"]   # kept for the next reply


async def test_apprentice_answers_when_talking_never_stopped():
    """Call 8e80fbeb: the page's mic level never dropped below its threshold, so the expert was 'talking' non-stop and
    every reply was held back: the AI never said a word. A 'talking' that began before the turn ended isn't them."""
    import time as _time
    from app.llm import brain
    from app.session import talk
    sid = (await state.create_session("invoiceflow", "Rujal", None, None, kind="teach",
                                      teach={"status": "recording", "title": "x", "doubts": []}))["_id"]
    talk.report(sid, "customer", True)
    talk.get(sid).customer_start = _time.time() - 40           # since long before Agora heard 2 s of silence
    out = [c async for c in brain.respond(sid, [{"role": "user", "content": "Hello, can you hear me?"}])]
    assert "".join(out).strip()                                  # it answers (no API key in tests: "Got it.")
    assert talk.stuck(sid)
