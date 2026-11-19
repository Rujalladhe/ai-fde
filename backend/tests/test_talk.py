"""Turn-taking (who's talking, from the meeting page) and speech that recognition missed."""
import time

from app import i18n
from app.agora import agent as agora
from app.session import language, observer, state, talk


def test_listens_for_english_too_in_other_languages():
    assert i18n.asr_language("mr") == "mr-IN,en-IN" and i18n.asr_language("ar") == "ar-AE,en-US"
    assert i18n.asr_language("en") == "en-US"
    assert agora.build_join_body("s", "c", "x", "hi", "mr")["properties"]["asr"]["language"] == "mr-IN,en-IN"
    assert i18n.requested_language("इंग्लिश मध्ये बोला", "mr") == "en"     # "speak in English", in Marathi
    assert i18n.requested_language("मराठी", "mr") is None                   # already Marathi
    assert i18n.requested_language("please switch to Hindi", "en") == "hi"


def test_quiet_waits_for_both_people_and_for_the_ai_line_to_finish():
    sid = "talk-1"
    tr = [{"role": "ai", "ts": time.time(), "text": "x" * 130}]        # ~10 s of speech, just started
    assert not talk.quiet(sid, tr)                                       # estimate: still talking
    talk.report(sid, "ai", True)
    assert not talk.quiet(sid, [])
    talk.report(sid, "ai", False)
    assert not talk.quiet(sid, [])                                       # just stopped: wait 1.5 s
    talk.get(sid).ai_end = time.time() - 3
    assert talk.quiet(sid, [])
    talk.report(sid, "customer", True)
    assert not talk.quiet(sid, [])


async def test_unheard_speech_switches_to_english(monkeypatch):
    spoken, switched = [], []

    async def fake_say_only(sid, text, interrupt=False, sess=None):
        spoken.append(text)

    async def fake_switch(sid, code, delay_s=0):
        switched.append(code)
        return {"language": code}
    monkeypatch.setattr(observer.voice, "say_only", fake_say_only)
    monkeypatch.setattr(language, "switch", fake_switch)
    s = await state.create_session("invoiceflow", "Dana", None, "acme", language="mr")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1"})
    assert not await observer.check_unheard(sid)                         # nothing said yet
    talk.report(sid, "customer", True)
    talk.report(sid, "customer", False, ms=1500)
    talk.report(sid, "customer", True)
    talk.report(sid, "customer", False, ms=1200)
    talk.get(sid).unheard = [time.time() - 3, time.time() - 2]
    assert await observer.check_unheard(sid)
    assert switched == ["en"] and "switch to English" in spoken[0]


async def test_recognised_speech_resets_the_counter():
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    sid = s["_id"]
    talk.report(sid, "customer", False, ms=1500)
    talk.report(sid, "customer", False, ms=200)                          # a cough: not an utterance
    assert len(talk.get(sid).unheard) == 1
    await state.add_transcript(sid, "customer", "my invoices are failing")
    assert talk.get(sid).unheard == []
