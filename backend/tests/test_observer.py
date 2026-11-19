"""The observer: errors, wrong page, scroll, skip-ahead, narration etiquette, new-feature tours, lost customer."""
import time

from app.session import observer, state
from app.vision import ocr

from .helpers import screen


async def _sess(guide="invoiceflow-fix-delivery"):
    s = await state.create_session("invoiceflow", "Dana", guide, "acme")
    await state.update(s["_id"], {"screen_shared": True, "transcript": []})
    return s["_id"]


def _said(monkeypatch):
    said = []

    async def fake_say(sid, text, interrupt=False):
        said.append(text)
    monkeypatch.setattr(observer.voice, "say", fake_say)
    return said


def _quiet(sid):
    """Pretend the AI hasn't remarked for a while."""
    observer.mem(sid).last_remark = 0


async def _frame(sid, lines):
    return await ocr.store_frame(sid, screen(lines, title=True))


def test_page_title_is_the_big_text_near_the_top():
    items = [{"text": "Dashboard", "box": [10, 100, 90, 18]}, {"text": "Workspace settings", "box": [300, 40, 300, 40]},
             {"text": "Sender email", "box": [300, 200, 120, 18]}, {"text": "Save changes", "box": [300, 600, 120, 18]}]
    assert ocr.page_title(items) == "Workspace settings"


async def test_error_on_screen_is_spoken_once(monkeypatch):
    said = _said(monkeypatch)
    sid = await _sess()
    f = await _frame(sid, ["Invoices", "Invoice failed: Sender domain acme-invoces.com is not verified"])
    _quiet(sid)
    await observer.on_frame(sid, f)
    assert said and "error" in said[0] and "fix that first" in said[0]
    _quiet(sid)
    await observer.on_frame(sid, f)
    assert len(said) == 1                     # same error: not repeated


async def test_wrong_page_then_narration(monkeypatch):
    said = _said(monkeypatch)
    sid = await _sess()
    await state.update(sid, {"step_index": 1})       # step 2: open the Email tab (on Workspace settings)
    _quiet(sid)
    await observer.on_frame(sid, await _frame(sid, ["Invoices", "INV-1001  Globex", "INV-1002  Initech"]))
    assert "This step is on the Workspace settings page" in said[-1]
    _quiet(sid)
    await observer.on_frame(sid, await _frame(sid, ["Workspace settings", "General    Email"]))
    assert said[-1].startswith("OK, you're on Workspace settings now") and "Email" in said[-1]


async def test_scroll_hint_when_button_is_below_the_fold(monkeypatch):
    said = _said(monkeypatch)
    sid = await _sess()
    await state.update(sid, {"step_index": 2})       # step 3 needs "Sender email", not on screen
    observer.mem(sid).last_title = "Workspace settings"
    _quiet(sid)
    await observer.on_frame(sid, await _frame(sid, ["Workspace settings", "Company name  Acme", "Currency  USD"]))
    assert "scroll down" in said[-1]


async def test_skip_ahead_when_later_step_is_already_done(monkeypatch):
    said = _said(monkeypatch)
    sid = await _sess("invoiceflow-setup")
    _quiet(sid)
    await observer.on_frame(sid, await _frame(sid, ["Customers", "Customer saved", "Globex Ltd"]))
    s = await state.get_session(sid)
    assert s["step_index"] == 2 and "already done" in said[-1]          # steps 1-2 were done before the call


async def test_quiet_while_someone_just_spoke(monkeypatch):
    said = _said(monkeypatch)
    sid = await _sess()
    await state.add_transcript(sid, "customer", "hang on")
    _quiet(sid)
    await observer.on_frame(sid, await _frame(sid, ["Workspace settings", "General    Email"]))
    assert said == []


async def test_new_feature_badge_offers_a_tour_once(monkeypatch):
    said = _said(monkeypatch)
    s = await state.create_session("invoiceflow", "Tara", None, "acme-tara")
    sid = s["_id"]
    await state.update(sid, {"screen_shared": True, "transcript": []})
    _quiet(sid)
    await observer.on_frame(sid, await _frame(sid, ["Dashboard", "Recurring  New", "Settings"]))
    assert any("Recurring is new for you" in t for t in said)
    assert (await state.get_session(sid))["offered_tour"]["guide_id"] == "invoiceflow-tour-recurring"
    assert observer.new_badges([{"text": "RecurringNew", "box": [0, 0, 1, 1]}]) == ["Recurring"]


async def test_lost_customer_gets_a_gentle_nudge(monkeypatch):
    said = _said(monkeypatch)
    sid = await _sess()
    await state.update(sid, {"created_at": time.time() - 60})
    observer.mem(sid).last_change = time.time() - 30
    observer.on_motion(sid, 900)
    _quiet(sid)
    await observer.tick(sid)
    assert said[-1] == "Let me point at it."         # then the border, right after the words
