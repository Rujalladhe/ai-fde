"""Like a person watching the screen: the AI stops mid-sentence the moment the customer does what it was explaining,
reacts, and moves on. It doesn't carry on with the old line afterwards, and it waits until they stop typing before
pointing out a typo."""
import asyncio
import time

from app.session import observer, resume, state, talk, voice, watcher
from app.vision import ocr

from .helpers import screen


async def _call(ai_talking=True):
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    sid = s["_id"]
    await state.update(sid, {"agent_id": "agent-1", "channel": "ch", "screen_shared": True,
                             "transcript": [{"ts": time.time() - 4, "role": "ai", "text": "Let me explain how..."}]})
    talk.report(sid, "ai", ai_talking)
    return sid


def _agora(monkeypatch):
    """Record what reaches Agora and the meeting page, in order."""
    log = []

    async def interrupt(agent_id, channel):
        log.append(("interrupt",))

    async def speak(agent_id, channel, text, interrupt=False):
        log.append(("speak", text, interrupt))

    async def publish(sid, event, data):
        if event == "hush":
            log.append(("hush", data["phase"]))
    monkeypatch.setattr(voice.agora, "interrupt", interrupt)
    monkeypatch.setattr(voice.agora, "speak", speak)
    from app.ws import hub
    monkeypatch.setattr(hub, "publish", publish)
    return log


async def test_step_done_while_ai_talks_stops_it_and_reacts(monkeypatch):
    log = _agora(monkeypatch)
    sid = await _call(ai_talking=True)
    guide = await state.get_guide(await state.get_session(sid))
    await watcher._auto_advance(sid, 0, guide)
    assert log[0] == ("hush", "now")                 # the page mutes it first
    assert log[1] == ("interrupt",)                  # then Agora stops the line
    kind, text, interrupt = log[2]
    assert kind == "speak" and interrupt is True
    assert text.split(".")[0] + "." in watcher.CAUGHT[0] + watcher.CAUGHT[1] + watcher.CAUGHT[2]
    assert "Now, at the top of the settings page, click the Email tab." in text
    assert log[3] == ("hush", "stopped")             # the page brings the voice back for the new line
    assert talk.get(sid).cut_at > 0


async def test_step_done_when_ai_is_quiet_is_a_normal_line(monkeypatch):
    log = _agora(monkeypatch)
    sid = await _call(ai_talking=False)
    await state.update(sid, {"transcript": []})
    guide = await state.get_guide(await state.get_session(sid))
    await watcher._auto_advance(sid, 0, guide)
    assert [x[0] for x in log] == ["speak"]
    assert log[0][1].startswith("Nice, that worked. Next:") and log[0][2] is False


def test_now_wording():
    assert watcher._now("Next: Click Settings in the left menu.") == "Now, click Settings in the left menu."
    assert watcher._now("Next: InvoiceFlow sends it.") == "Now, InvoiceFlow sends it."
    assert watcher._now("Wait, I'll test it.") == "Wait, I'll test it."


async def test_ai_busy_uses_the_page_or_the_line_length():
    sid = await _call(ai_talking=True)
    assert talk.ai_busy(sid, [])
    talk.report(sid, "ai", False)
    assert not talk.ai_busy(sid, [])
    assert talk.ai_busy(sid, [{"ts": time.time() - 0.5, "role": "ai", "text": "Just sent, audio not started yet"}])
    other = "no-page-" + sid                          # no meeting page: estimate from the line's length
    assert talk.ai_busy(other, [{"ts": time.time() - 1, "role": "ai", "text": "x" * 200}])
    assert not talk.ai_busy(other, [{"ts": time.time() - 30, "role": "ai", "text": "x" * 200}])


async def test_a_deliberate_stop_is_not_resumed(monkeypatch):
    said = []

    async def fake_say_only(sid, text, interrupt=False, sess=None):
        said.append(text)
    monkeypatch.setattr(resume, "RESUME_AFTER_S", 0.3)
    monkeypatch.setattr(voice, "say_only", fake_say_only)
    sid = await _call(ai_talking=True)
    line = "Let me explain how email delivery works. Every invoice is sent from your sender address. " * 3
    await state.update(sid, {"transcript": [{"ts": time.time() - 7, "role": "ai", "text": line}]})
    talk.get(sid).ai_start = time.time() - 7
    talk.get(sid).cut_at = time.time() - 0.5            # we cut it: the customer already did it
    talk.report(sid, "ai", False, ms=6000, quiet_ms=700)
    await asyncio.sleep(0.6)
    assert said == []                                   # no "Sorry, as I was saying"


async def test_typo_is_pointed_out_only_after_they_stop_typing(monkeypatch):
    said = []

    async def fake_say(sid, text, interrupt=False):
        said.append(text)
    monkeypatch.setattr(watcher.voice, "say", fake_say)
    monkeypatch.setattr(observer, "SETTLE_S", 1.0)   # real: 1.2 s; OCR of a test frame takes ~0.4 s
    fired = []
    monkeypatch.setattr(watcher, "fire", lambda coro: fired.append(asyncio.ensure_future(coro)))
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    sid = s["_id"]
    await state.update(sid, {"screen_shared": True, "step_index": 2})      # step 3: fix the sender email
    page = ["Workspace settings", "General    Email", "Sender email"]
    # mid-typing: "...invoices.co" (the m is coming), then the right address 0.1 s later
    await watcher.on_frame(sid, await ocr.store_frame(sid, screen(page + ["billing@acme-invoices.co"], title=True)))
    await asyncio.sleep(0.1)
    await ocr.store_frame(sid, screen(page + ["billing@acme-invoices.com"], title=True))
    await asyncio.gather(*fired)
    assert said == []
    # a real mistake that stays on screen is pointed out
    fired.clear()
    await watcher.on_frame(sid, await ocr.store_frame(sid, screen(page + ["billing@acme-invoices.co"], title=True)))
    await asyncio.gather(*fired)
    assert said and "dot com" in said[0]
