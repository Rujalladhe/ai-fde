"""The AI says its whole line (call 295c52ef: the text showed but the voice was cut at 0-3 s by room noise).

Agora no longer stops the AI on any sound; the meeting page stops it when the customer really talks over it. And the
text on screen is only what is said: an answer Agora dropped for a newer turn isn't recorded, nor a sentence twice.
"""
import time

from app.agora import agent as agora
from app.config import get_settings
from app.llm import brain, endpoint
from app.session import state, talk, voice


def test_agora_never_cuts_the_ai_on_a_sound_unless_asked():
    body = agora.build_join_body("s", "c", "x", "hi", "en")["properties"]
    assert body["interruption"] == {"enable": False, "disabled_config": {"strategy": "append"}}
    s = get_settings()
    s.agora_cuts_on_sound = True
    try:
        assert agora.build_join_body("s", "c", "x", "hi", "en")["properties"]["interruption"] == \
            {"enable": True, "mode": "start_of_speech"}
    finally:
        s.agora_cuts_on_sound = False


async def _call(monkeypatch):
    stops = []

    async def fake_interrupt(agent_id, channel):
        stops.append(agent_id)
    monkeypatch.setattr(agora, "interrupt", fake_interrupt)
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    await state.update(s["_id"], {"agent_id": "agent-1", "channel": "ch"})
    return s["_id"], stops


async def test_talking_over_the_ai_stops_it(monkeypatch):
    sid, stops = await _call(monkeypatch)
    talk.report(sid, "ai", True)                                  # the AI is mid-line
    assert await voice.barge_in(sid, 520) is True
    assert stops == ["agent-1"]
    sess = await state.get_session(sid)
    assert any("talked over the AI" in e["text"] for e in sess["events"])


async def test_nothing_to_stop_when_the_ai_is_quiet(monkeypatch):
    sid, stops = await _call(monkeypatch)
    talk.report(sid, "ai", False, ms=0)
    talk.get(sid).ai_end = time.time() - 5
    assert await voice.barge_in(sid, 600) is False
    assert stops == []


async def test_the_page_can_ask_to_stop_the_ai(monkeypatch):
    import asyncio
    import httpx
    from app.main import app
    called = []

    async def fake_barge(sid, ms=0):
        called.append((sid, ms))
    monkeypatch.setattr(voice, "barge_in", fake_barge)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173") as c:
        await c.post("/api/sessions/s1/talk", json={"who": "customer", "talking": True, "ms": 540, "barge": True,
                                                    "interrupt": True})
        await c.post("/api/sessions/s1/talk", json={"who": "customer", "talking": True, "barge": True})   # not yet
    await asyncio.sleep(0.05)
    assert called == [("s1", 540)]


async def test_a_dropped_answer_stops_and_is_not_recorded(monkeypatch):
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    sid = s["_id"]
    gate = {"newer": False}

    async def fake_respond(sid_, messages, event=False):
        for word in ["Sure. ", "Open ", "the ", "console."]:
            yield word
            if word == "Open ":
                gate["newer"] = True
                endpoint._turn[sid_] += 1                         # Agora asked again meanwhile
        await state.add_transcript(sid_, "ai", "Sure. Open the console.")
    monkeypatch.setattr(brain, "respond", fake_respond)
    out = [c async for c in endpoint.sse(sid, [{"role": "user", "content": "What now"}], "m")]
    text = "".join(out)
    assert "Open" in text and "console" not in text               # stopped at the newer turn
    assert text.rstrip().endswith("data: [DONE]")
    sess = await state.get_session(sid)
    assert not [l for l in sess["transcript"] if l["role"] == "ai"]   # never said, so not on screen


async def test_one_sentence_asked_twice_is_one_line():
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    await state.add_transcript(s["_id"], "customer", "What should I do now")
    sess = await state.get_session(s["_id"])
    assert brain._said_again(sess, "What should I do now?")
    assert not brain._said_again(sess, "Where is the Models tab")
    sess["transcript"][-1]["ts"] -= 30
    assert not brain._said_again(sess, "What should I do now")    # said again later: a real second question
