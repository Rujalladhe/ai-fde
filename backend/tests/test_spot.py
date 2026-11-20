"""The specialist taps the customer's screen (on their phone) and the pointer goes on that very button.

Rujal (2026-11-20): "if I zoom in on the video on mobile and click some button on that screen, it should pop the red
colour and the arrow should come at once; instead of typing the name".

The screens here are 1280 x 720 pictures of a 640 x 340 page shown at 2x under 40 px of browser bars, like a shared
Chrome window on a Retina Mac. The page's own view (the extension's snapshot) is made from the picture's words.
"""
import io

from PIL import Image, ImageDraw, ImageFont

from app.session import actions, spot, state
from app.vision import dom, ocr
from app.ws import hub

from .helpers import FONT

URL = "http://localhost:5173/app/settings"
S, OY = 2.0, 40                       # page CSS px -> screen pixels: x2, below 40 px of browser bars
PAGE = ["Workspace settings", "Save changes", "Delete workspace"]


def _picture(lines: list[str], bar: str = "", extra: list[str] = ()) -> bytes:
    img = Image.new("RGB", (1280, 720), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 28)
    if bar:
        d.rectangle([0, 0, 1280, OY - 1], fill=(222, 225, 230))
        d.text((60, 5), bar, fill="black", font=ImageFont.truetype(FONT, 22))
    for i, t in enumerate(lines):
        d.text((60, 70 + i * 90), t, fill="black", font=f)
    for i, t in enumerate(extra):                         # words on the screen the page doesn't have
        d.text((900, 70 + i * 70), t, fill="black", font=f)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92)
    return out.getvalue()


def _page_of(frame: dict, words: list[str], buttons=("Save changes",)) -> dict:
    """The extension's view of the page behind the picture: the same words, in page CSS px."""
    canon = {ocr._compact(w): w for w in words}            # (OCR may drop a space: "Deleteworkspace")
    items = []
    for it in frame["items"]:
        word = canon.get(ocr._compact(it["text"]))
        if not word:
            continue
        x, y, w, h = it["box"]
        items.append({"t": word, "b": [round(x / S), round((y - OY) / S), round(w / S), round(h / S)],
                      **({"k": "button"} if word in buttons else {})})
    return {"url": URL, "title": "InvoiceFlow", "vw": 640, "vh": 340, "items": items}


async def _session():
    s = await state.create_session("invoiceflow", "Dana", "invoiceflow-fix-delivery", "acme")
    await state.update(s["_id"], {"screen_shared": True, "transcript": []})
    return s["_id"]


def _capture(monkeypatch) -> list:
    out = []
    real = hub.publish

    async def publish(sid, event, data):
        out.append((event, data))
        await real(sid, event, data)
    monkeypatch.setattr(hub, "publish", publish)
    return out


def _center(frame: dict, text: str) -> tuple[float, float, list[int]]:
    it = ocr.find_text(frame["items"], text)
    x, y, w, h = it["box"]
    return (x + w / 2) / frame["w"], (y + h / 2) / frame["h"], it["box"]


def _near(a, b, tol=0.01) -> bool:
    return all(abs(p - q) <= tol for p, q in zip(a, b))


async def test_a_tap_on_a_button_points_at_that_button_on_their_page(monkeypatch):
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE, bar="Agora Console"))
    await dom.on_snapshot(sid, _page_of(f, PAGE))
    dom.merge(sid, f, None)
    assert dom.confirmed(sid)
    u, v, box = _center(f, "Save changes")
    r = await spot.point_at(sid, u, v, "tap1")
    assert r["ok"] and r["target"] == "Save changes" and r["exact"]
    point = [d for e, d in sent if e == "point"][-1]
    x, y, w, h = box
    # The very spot on their page (0..1 of the window), so the extension draws on whatever is there, icons too.
    assert _near(point["spot"], [(x + w / 2) / S / 640, ((y + h / 2) - OY) / S / 340])
    assert point["url"] == URL and point["by"] == "specialist" and point["id"] == "tap1"
    assert point["target"] == "Save changes" and point["label"] == "Click here" and point["action"] == "click"
    # The specialist's copy of the screen gets the box around it.
    assert _near(r["box"], [x / 1280, y / 720, w / 1280, h / 720])
    ev = (await state.get_session(sid))["events"][-1]
    assert ev["kind"] == "highlight" and "Save changes" in ev["text"]


async def test_the_page_says_what_it_drew_and_the_specialist_sees_it_there(monkeypatch):
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE))
    await dom.on_snapshot(sid, _page_of(f, PAGE))
    dom.merge(sid, f, None)
    u, v, box = _center(f, "Delete workspace")
    await spot.point_at(sid, u, v, "tap2")
    x, y, w, h = box
    page = [x / S, (y - OY) / S, w / S, h / S]
    await spot.on_drawn(sid, {"id": "tap2", "label": "Delete workspace",
                              "rect": [page[0] / 640, page[1] / 340, page[2] / 640, page[3] / 340]})
    shown = [d for e, d in sent if e == "spot"][-1]
    assert shown["id"] == "tap2" and shown["shown"] and shown["label"] == "Delete workspace"
    assert _near(shown["box"], [x / 1280, y / 720, w / 1280, h / 720])
    await spot.on_drawn(sid, {"id": "older", "rect": [0, 0, 0.1, 0.1]})       # a stale answer: ignored
    assert [d for e, d in sent if e == "spot"][-1]["id"] == "tap2"


async def test_a_tap_on_an_empty_spot_or_an_icon_still_points_there(monkeypatch):
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE))
    await dom.on_snapshot(sid, _page_of(f, PAGE))
    dom.merge(sid, f, None)
    r = await spot.point_at(sid, 0.6, 0.5, "tap3")          # no words there (an icon has none either)
    assert r["ok"] and r["exact"] and r["target"] == "" and r["box"] is None
    point = [d for e, d in sent if e == "point"][-1]
    assert point["target"] == "" and _near(point["spot"], [0.6 * 1280 / S / 640, (0.5 * 720 - OY) / S / 340])


async def test_the_browser_bar_is_not_the_page_but_a_tab_title_marks_that_tab(monkeypatch):
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE, bar="Murf AI"))
    await dom.on_snapshot(sid, _page_of(f, PAGE))
    dom.merge(sid, f, None)
    r = await spot.point_at(sid, 0.5, 0.02)                  # the bar, no words there
    assert not r["ok"] and r["why"] == "outside"
    assert not [d for e, d in sent if e in ("point", "point_tab")]
    actions.on_tabs(sid, [{"id": 7, "title": "Murf AI: text to speech", "url": "https://murf.ai/studio", "active": False},
                          {"id": 8, "title": "InvoiceFlow", "url": URL, "active": True}])
    u, v, _ = _center(f, "Murf AI")
    r = await spot.point_at(sid, u, v)
    assert r["ok"] and r["tab"]
    tab = [d for e, d in sent if e == "point_tab"][-1]
    assert tab["tab_id"] == 7 and tab["action"] == "open"


async def test_a_short_page_under_lots_of_other_words_still_maps(monkeypatch):
    """The whole-screen check wants a third of the screen's words on the page; a short page in a busy window
    (bookmarks, another app's words) fails it. The page is the tab in front, so its words alone place the tap."""
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE, extra=["Bookmarks", "Downloads", "Calendar", "Messages", "Settings",
                                                         "Contacts", "Reminders"]))
    snap = _page_of(f, PAGE)
    await dom.on_snapshot(sid, snap)
    dom.merge(sid, f, None)
    assert not dom.confirmed(sid)                            # 3 of 10 words: not "the screen shows this page"
    actions.on_tabs(sid, [{"id": 8, "title": "InvoiceFlow", "url": URL, "active": True}])
    assert dom.in_front(sid)
    u, v, box = _center(f, "Save changes")
    r = await spot.point_at(sid, u, v, "tap5")
    assert r["ok"] and r["exact"] and r["target"] == "Save changes"
    x, y, w, h = box
    assert _near([d for e, d in sent if e == "point"][-1]["spot"], [(x + w / 2) / S / 640, ((y + h / 2) - OY) / S / 340])


async def test_without_their_page_the_words_under_the_finger_are_pointed_at(monkeypatch):
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE))
    u, v, box = _center(f, "Save changes")
    r = await spot.point_at(sid, u, v)
    assert r["ok"] and not r["exact"] and r["target"] == "Save changes"
    point = [d for e, d in sent if e == "point"][-1]
    assert point["target"] == "Save changes" and "spot" not in point
    r = await spot.point_at(sid, 0.6, 0.95)                  # nothing there
    assert not r["ok"] and r["why"] == "nothing_here"


async def test_the_route_takes_a_tap_and_still_takes_text(monkeypatch):
    from app.session import routes
    sid = await _session()
    sent = _capture(monkeypatch)
    f = await ocr.store_frame(sid, _picture(PAGE))
    await dom.on_snapshot(sid, _page_of(f, PAGE))
    dom.merge(sid, f, None)
    u, v, _ = _center(f, "Save changes")
    r = await routes.point(sid, routes.PointIn(x=u, y=v, id="t"))
    assert r["ok"] and r["target"] == "Save changes"
    r = await routes.point(sid, routes.PointIn(target="Delete workspace"))     # typing a name still works
    assert r["target"] == "Delete workspace"
    assert [d for e, d in sent if e == "point"][-1]["target"] == "Delete workspace"
    await routes.unpoint(sid)
    assert [e for e, _ in sent][-2:] == ["unpoint", "clear_tab"]


async def test_a_click_on_the_circled_thing_says_so(monkeypatch):
    """The specialist's view marks the tap done when they click what was circled; an icon has no words to compare,
    so the extension's own 'that was the pointed thing' is kept with the click."""
    sid = await _session()
    sent = _capture(monkeypatch)
    await actions.on_act(sid, {"kind": "click", "label": "", "pointed": True, "target": "", "nav": True})
    await actions.on_act(sid, {"kind": "click", "label": "Save changes", "nav": False, "role": "button"})
    clicks = [d for e, d in sent if e == "action" and d["kind"] == "click"]
    assert clicks[0]["data"].get("pointed") is True and "pointed" not in clicks[1]["data"]


async def test_the_ai_never_judges_a_click_on_what_the_specialist_circled(monkeypatch):
    from app.session import routes, walk
    sid = await _session()
    judged = []

    async def on_click(*a, **k):
        judged.append(a)
        return True
    monkeypatch.setattr(walk, "on_click", on_click)
    await routes._on_act(sid, {"type": "act", "kind": "click", "label": "", "pointed": True, "by": "specialist", "nav": True})
    assert judged == []                                       # in the timeline, not "No, that's not it"
    await routes._on_act(sid, {"type": "act", "kind": "click", "label": "Invoices", "nav": True})
    assert len(judged) == 1                                   # their own clicks: the AI still reacts
