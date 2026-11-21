"""Reading the product page directly (extension snapshots), verified against the shared screen."""
import asyncio

from app.session import observer, state
from app.vision import dom, ocr

from .helpers import screen


def _snap(items, url="http://localhost:5173/app/settings"):
    return {"url": url, "title": "InvoiceFlow", "vw": 640, "vh": 360, "items": items}


SETTINGS_PAGE = [
    {"t": "Workspace settings", "b": [30, 30, 220, 26], "h": 1},
    {"t": "General", "b": [30, 80, 70, 14], "k": "button"},
    {"t": "Email", "b": [110, 80, 50, 14], "k": "button"},
    {"t": "billing@acme-invoices.com", "b": [30, 120, 200, 14], "k": "input", "f": "Sender email", "v": 1},
    {"t": "Save changes", "b": [30, 160, 100, 14], "k": "button", "d": 1},
    {"t": "sk-test-FAKEFAKEFAKEFAKE1234", "b": [30, 200, 200, 14], "k": "input", "f": "API key", "v": 1},
    {"t": "Delete workspace", "b": [30, 900, 120, 14], "k": "button", "o": "below"},
]


async def _session():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    await state.update(s["_id"], {"screen_shared": True, "transcript": []})
    return s["_id"]


async def test_snapshot_needs_the_screen_to_confirm_it():
    sid = await _session()
    await dom.on_snapshot(sid, _snap(SETTINGS_PAGE))
    assert not dom.confirmed(sid)                                      # never trusted on its own
    f = await ocr.store_frame(sid, screen(["Workspace settings", "General    Email",
                                           "billing@acme-invoices.com", "Save changes"]))
    merged = dom.merge(sid, f, None)
    assert dom.confirmed(sid) and merged["engine"] == "page"
    texts = [i["text"] for i in merged["items"]]
    assert "Workspace settings" in texts and "Save changes" in texts   # exact words with spaces
    assert not any("sk-test" in t for t in texts)                      # page secrets masked too
    save = next(i for i in merged["items"] if i["text"] == "Save changes")
    assert save.get("disabled") == 1
    ocr_save = ocr.find_text(f["items"], "Save changes")                # mapped onto the screen image
    assert abs(save["box"][0] - ocr_save["box"][0]) < 40 and abs(save["box"][1] - ocr_save["box"][1]) < 40
    assert dom.where(sid, "Delete workspace") == "below"
    assert dom.states(sid)["disabled"] == ["Save changes"]


async def test_snapshot_from_another_tab_is_ignored():
    sid = await _session()
    await dom.on_snapshot(sid, _snap([{"t": "Inbox (3)", "b": [10, 10, 80, 14]}, {"t": "Compose email", "b": [10, 40, 120, 14]},
                                      {"t": "Starred messages", "b": [10, 70, 120, 14]}], url="https://mail.example.com"))
    f = await ocr.store_frame(sid, screen(["Workspace settings", "General    Email", "Save changes"]))
    merged = dom.merge(sid, f, None)
    assert merged is f and not dom.confirmed(sid) and merged["engine"] in ("rapid", "apple")


async def test_observer_uses_exact_scroll_and_greyed_out(monkeypatch):
    said = []

    async def fake_say(sid, text, interrupt=False):
        said.append(text)
    monkeypatch.setattr(observer.voice, "say", fake_say)
    sid = await _session()
    page = [dict(i) for i in SETTINGS_PAGE]
    await dom.on_snapshot(sid, _snap(page))
    f = dom.merge(sid, await ocr.store_frame(sid, screen(["Workspace settings", "General    Email",
                                                            "billing@acme-invoices.com", "Save changes"])), None)
    await state.update(sid, {"step_index": 2})          # step 3: fix the sender email ("Sender email" field)
    observer.mem(sid).last_remark = 0
    # the step's target ("Sender email") is only below the fold on this page version
    page2 = [i for i in page if i["t"] != "billing@acme-invoices.com"] + \
            [{"t": "Sender email", "b": [30, 700, 120, 14], "o": "below"}]
    await dom.on_snapshot(sid, _snap(page2))
    frame = await ocr.latest_frame(sid)
    observer.mem(sid).last_remark = 0
    await observer.on_frame(sid, frame)
    # The snapshot above already ran the observer in the background (dom.on_snapshot -> watcher.on_frame): whichever
    # call gets there first makes the remark, and the other skips it. Wait for it instead of racing it.
    for _ in range(40):
        if any("further down the page" in t for t in said):
            break
        await asyncio.sleep(0.025)
    assert any("further down the page" in t for t in said)


async def test_page_secret_the_ocr_missed_is_blurred_on_the_image():
    """The page's API key field is hidden in the page text; the screen image gets that spot blurred too (before, only
    what the OCR itself found was blurred)."""
    sid = await _session()
    page = SETTINGS_PAGE[:5] + [{"t": "sk-test-FAKEFAKEFAKEFAKE1234", "b": [30, 200, 200, 14], "k": "input",
                                 "f": "API key", "v": 1}]
    await dom.on_snapshot(sid, _snap(page))
    f = await ocr.store_frame(sid, screen(["Workspace settings", "General    Email", "billing@acme-invoices.com",
                                           "Save changes"]))
    before = f["jpeg"]
    merged = dom.merge(sid, f, None)
    assert merged.get("blur") and merged["hidden"] >= 1
    merged = await ocr.blur_more(sid, merged)
    assert "blur" not in merged and merged["jpeg"] != before
