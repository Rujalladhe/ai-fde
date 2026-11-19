"""Help before the ticket (session/assist.py): the extension saw the customer stuck, they clicked "Yes, help me"."""
import httpx

from app.db import get_db
from app.main import app
from app.session import assist, language, state


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173")


async def _all_packs():
    return await get_db().packs.find({}).to_list(100)


async def test_sites_lists_only_products_with_a_pack():
    async with _client() as c:
        r = await c.get("/api/assist/sites")
    sites = r.json()["sites"]
    assert {"pack_id": "invoiceflow", "name": "InvoiceFlow", "match": "/app", "same_origin": True} in sites
    assert any(s["pack_id"] == "agora-console" and s["match"] == "console.agora.io" for s in sites)


async def test_pack_for_finds_the_product_from_the_address():
    packs = await _all_packs()
    ours = "http://localhost:5173"
    assert assist.pack_for(packs, "http://localhost:5173/app/invoices", ours)["_id"] == "invoiceflow"
    assert assist.pack_for(packs, "https://console.agora.io/v2/agents?tab=models", ours)["_id"] == "agora-console"
    assert assist.pack_for(packs, "https://murf.ai/api/dashboard", ours)["_id"] == "murf"     # its own pack wins
    assert assist.pack_for(packs, "https://mail.google.com/", ours) is None
    assert assist.pack_for(packs, "http://localhost:5173/admin", ours) is None                # our home, not a product
    assert assist.pack_for(packs, "http://localhost:5173/apple", ours) is None                # "/app" prefix only


def test_describe_says_only_what_was_seen():
    assert assist.describe("error", "Create and send", "Invoice failed: Sender domain not verified", 2, [], False) == \
        'I noticed the error "Invoice failed: Sender domain not verified" came up 2 times when you clicked ' \
        '"Create and send"'
    assert assist.describe("dead", "Re-Publish Agent", "", 3, [], True) == \
        'I noticed you clicked "Re-Publish Agent" 3 times, but it\'s greyed out'
    assert assist.describe("dead", "", "", 3, [], False) == "I noticed you clicked the same button 3 times and nothing " \
                                                            "happened"
    assert assist.describe("circles", "", "", 3, ["Models", "Agent Analytics"], False) == \
        "I noticed you going back and forth between Models and Agent Analytics"


async def test_yes_help_me_makes_a_meeting_that_opens_with_what_it_saw():
    params = {"kind": "error", "url": "http://localhost:5173/app/invoices", "title": "Invoices",
              "label": "Create and send", "error": "Invoice failed: Sender domain not verified", "count": "2",
              "clicks": "New invoice|Create and send|New invoice|Create and send", "n": "nonce-1"}
    async with _client() as c:
        r = await c.get("/api/assist/start", params=params)
        assert r.status_code == 303
        sid = r.headers["location"].rsplit("/", 1)[1]
        assert r.headers["location"] == f"/meet/{sid}"
        again = await c.get("/api/assist/start", params=params)          # a second click or a reload: same call
        assert again.headers["location"] == f"/meet/{sid}"

    sess = await state.get_session(sid)
    assert sess["pack_id"] == "invoiceflow"
    assert sess["phase"] == "confirm"
    assert sess["guide_id"] == "invoiceflow-fix-delivery"              # picked from what was seen, before the call
    assert sess["noticed"]["kind"] == "error" and sess["noticed"]["count"] == 2
    assert "not written by the customer" in sess["ticket_text"]
    assert any(e["kind"] == "noticed" for e in sess["events"])
    assert await language.greeting(sess) == (
        'Hi! I\'m the InvoiceFlow AI support engineer. I noticed the error "Invoice failed: Sender domain not '
        'verified" came up 2 times when you clicked "Create and send", so I came to help. Is that the problem?')


async def test_going_in_circles_asks_what_they_are_looking_for():
    async with _client() as c:
        r = await c.get("/api/assist/start", params={
            "kind": "circles", "url": "https://console.agora.io/v2/agents?tab=models", "count": "3",
            "pages": "Models|Agent Analytics", "name": "Priya"})
    sess = await state.get_session(r.headers["location"].rsplit("/", 1)[1])
    assert sess["pack_id"] == "agora-console"
    assert await language.greeting(sess) == (
        "Hi Priya! I'm the Agora Console AI support engineer. I noticed you going back and forth between Models and "
        "Agent Analytics, so I came to help. What are you looking for?")


async def test_unknown_site_or_kind_is_refused():
    async with _client() as c:
        assert (await c.get("/api/assist/start", params={"kind": "error", "url": "https://example.com/"})).status_code \
            == 404
        assert (await c.get("/api/assist/start", params={"kind": "boom", "url": "http://localhost:5173/app"})) \
            .status_code == 400


async def test_long_inputs_are_cut():
    async with _client() as c:
        r = await c.get("/api/assist/start", params={
            "kind": "dead", "url": "http://localhost:5173/app/settings", "label": "x" * 500, "count": "999"})
    sess = await state.get_session(r.headers["location"].rsplit("/", 1)[1])
    assert len(sess["noticed"]["label"]) == 60 and sess["noticed"]["count"] == 20
