"""A noise cut the AI off mid-sentence and nobody spoke: the AI carries on where it was cut off."""
import asyncio
import time

from app.agora import agent as agora
from app.session import resume, state, talk

LINE = ("Let me explain how email delivery works in InvoiceFlow. Every invoice is sent from your sender address. "
        "That address must belong to a domain you have verified in Settings. If the domain is spelled differently, "
        "even by one letter, the email provider rejects the message.")


def test_rest_of_the_line_from_the_cut_sentence():
    tr = [{"role": "ai", "ts": 100.0, "text": LINE}]
    # cut after 6 s (~120 characters): inside "That address must belong..."
    assert resume.unfinished(tr, 100.0, 106.0).startswith("That address must belong to a domain")
    assert resume.unfinished(tr, 100.0, 100.0 + len(LINE) / resume.CHARS_PER_S - 1) is None   # it (nearly) finished
    assert resume.unfinished([], 100.0, 106.0) is None
    assert resume.unfinished([{"role": "customer", "ts": 100.0, "text": LINE}], 100.0, 106.0) is None


def test_speaker_lock_is_off_by_default_and_can_be_turned_on():
    # Off by default: on a real laptop it locked onto another voice and the customer's speech came back empty.
    body = agora.build_join_body("s", "c", "x", "hi", "en")["properties"]
    assert "sal" not in body and "advanced_features" not in body
    assert body["interruption"] == {"enable": False, "disabled_config": {"strategy": "append"}}
    from app.config import get_settings
    s = get_settings()
    s.voice_speaker_lock = True
    try:
        body = agora.build_join_body("s", "c", "x", "hi", "en")["properties"]
        assert body["advanced_features"]["enable_sal"] is True and body["sal"]["sal_mode"] == "locking"
    finally:
        s.voice_speaker_lock = False


async def _cut_off_session(monkeypatch):
    monkeypatch.setattr(resume, "ENABLED", True)     # off by default (lines are one sentence); tested when on
    said = []

    async def fake_say_only(sid, text, interrupt=False, sess=None):
        said.append(text)
    monkeypatch.setattr(resume, "RESUME_AFTER_S", 0.3)
    monkeypatch.setattr(resume, "HEARD_WAIT_S", 0.3)
    from app.session import voice
    monkeypatch.setattr(voice, "say_only", fake_say_only)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch",          # the AI started this line ~7 s ago
                             "transcript": [{"ts": time.time() - 7, "role": "ai", "text": LINE}]})
    talk.report(sid, "ai", True)
    talk.get(sid).ai_start = time.time() - 7
    return sid, said


async def test_noise_cut_off_the_ai_so_it_carries_on(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)          # voice stopped after 6 s of a ~12 s line
    await asyncio.sleep(0.6)
    assert said and said[0].startswith("Sorry, as I was saying: That address must belong")
    sess = await state.get_session(sid)
    assert any(e["kind"] == "voice" for e in sess["events"])


async def test_real_interruption_is_answered_not_talked_over(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)
    await state.add_transcript(sid, "customer", "Wait, where is the settings button?")   # recognised speech
    await asyncio.sleep(0.6)
    assert said == []


async def test_words_nobody_recognised_get_a_sorry_not_more_talking(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    talk.report(sid, "customer", True, barge=True)                # "Wait, stop." over the AI
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)
    await asyncio.sleep(0.6)
    assert said == []                                             # still talking: wait
    talk.report(sid, "customer", False, ms=900)
    await asyncio.sleep(0.9)
    assert said == ["Sorry, I didn't catch that. Could you say it again?"]


async def test_a_cough_is_not_words(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    talk.report(sid, "customer", True, barge=True)
    talk.report(sid, "customer", False, ms=180)                   # a short sound
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)
    await asyncio.sleep(0.6)
    assert said and said[0].startswith("Sorry, as I was saying:")


async def test_finished_line_is_not_repeated(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    talk.report(sid, "ai", False, ms=int(len(LINE) / resume.CHARS_PER_S * 1000), quiet_ms=700)
    await asyncio.sleep(0.6)
    assert said == []


async def test_a_line_without_any_voice_on_the_mic_is_checked_not_answered(monkeypatch):
    """Agora's speaker lock let a TV phrase through ("Was hired today."), but the customer's mic showed no speech."""
    from app.config import get_settings
    from app.llm import brain
    seen = []

    async def fake_claude(sid, sess, messages):
        seen.append(messages[-1]["content"])
        yield "Sorry, was that for me?"
    monkeypatch.setattr(brain, "_claude", fake_claude)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    sid = s["_id"]
    talk.report(sid, "ai", True)                                   # the meeting page is reporting
    talk.report(sid, "ai", False, ms=0)
    # A few stray words with no voice on the mic: no answer at all (not even "was that for me?").
    assert [c async for c in brain.respond(sid, [{"role": "user", "content": "Was hired today."}])] == []
    assert seen == []
    msgs = [{"role": "user", "content": "Was hired today at the big office downtown."}]
    assert [c async for c in brain.respond(sid, msgs)] == ["Sorry, was that for me?"]
    assert "may be a TV or another person" in seen[0]
    talk.report(sid, "customer", True)                             # now the customer really talks
    talk.report(sid, "customer", False, ms=1200)
    _ = [c async for c in brain.respond(sid, [{"role": "user", "content": "What does the Email tab do?"}])]
    assert "may be a TV" not in seen[1]


async def test_after_was_that_for_me_and_silence_the_ai_goes_back_to_its_point(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    monkeypatch.setattr(resume, "AFTER_ASKING_S", 0.3)
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)          # a TV phrase cut the AI off...
    await state.add_transcript(sid, "customer", "It was hard today.")
    talk.get(sid).background_at = time.time()                     # ...with no voice on the customer's mic
    talk.report(sid, "ai", True)                                  # "Sorry, was that for me?"
    talk.report(sid, "ai", False)
    await asyncio.sleep(1.2)                                      # the customer stays quiet
    assert said and said[0].startswith("Anyway, as I was saying: That address must belong")


async def test_after_was_that_for_me_an_answer_is_a_normal_turn(monkeypatch):
    sid, said = await _cut_off_session(monkeypatch)
    monkeypatch.setattr(resume, "AFTER_ASKING_S", 0.5)
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)
    await state.add_transcript(sid, "customer", "It was hard today.")
    talk.get(sid).background_at = time.time()
    talk.report(sid, "ai", True)
    talk.report(sid, "ai", False)
    await asyncio.sleep(0.2)
    await state.add_transcript(sid, "customer", "No, sorry, that was the TV.")
    await asyncio.sleep(1.0)
    assert said == []
