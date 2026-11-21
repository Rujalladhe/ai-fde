"""Privacy masking: secrets are hidden in OCR text AND blurred in the image before anyone sees the frame.
All 'secrets' below are made-up example values."""
from app.session import state
from app.vision import ocr, redact

from .helpers import screen

FAKE_SECRETS = ["sk-test-FAKEFAKEFAKEFAKE1234", "xoxb-0000000000-1111111111-FAKEFAKEFAKE", "AKIAFAKEFAKEFAKE1234",
                "ghp_FAKEFAKEFAKEFAKEFAKEFAKE1234", "4111 1111 1111 1111", "ABCDE1234F"]


def test_mask_text_finds_secrets_but_not_normal_text():
    for secret in FAKE_SECRETS:
        masked, n = redact.mask_text(f"key {secret} here")
        assert n == 1 and secret not in masked, secret
    for normal in ["billing@acme-invoices.com", "Workspace settings", "INV-1003-TEST", "Save changes", "1200.00 USD",
                   "4111 1111 1111 1112"]:      # last one fails the Luhn check: not a card
        assert redact.mask_text(normal) == (normal, 0), normal


def test_password_field_value_is_hidden():
    items = [{"text": "Password", "box": [60, 60, 120, 30], "score": 1},
             {"text": "example-pass-99", "box": [300, 62, 200, 30], "score": 1},
             {"text": "Save changes", "box": [60, 200, 160, 30], "score": 1}]
    out, boxes = redact.redact(items)
    assert out[1]["text"] == redact.HIDDEN and out[2]["text"] == "Save changes" and boxes == [[300, 62, 200, 30]]


async def test_stored_frame_is_redacted_and_blurred():
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    f = await ocr.store_frame(s["_id"], screen(["API key  sk-test-FAKEFAKEFAKEFAKE1234",
                                                "Sender email  billing@acme-invoices.com"]))
    assert f["hidden"] >= 1
    assert "sk-test" not in f["text"] and "acme-invoices.com" in f["text"]
    reread = " ".join(i["text"] for i in ocr.ocr_sync(f["jpeg"]))      # the stored image itself is blurred
    assert "FAKEFAKE" not in reread and "acme-invoices" in reread.replace(" ", "")


# ---- Keys pages: Agora's App ID / Certificate, its RESTful API keys, Murf's (or anyone's) API keys page ----
# All keys below are made up, in the real formats (32 hex characters for Agora).

def test_split_app_certificate_is_hidden():
    """OCR read a 32-character App Certificate in two 16-character pieces: too short for the long-token rule. The
    label 'App Certificate' now hides what is next to it (like 'Customer Secret' did)."""
    items = [{"text": "App Certificate", "box": [10, 10, 140, 20]},
             {"text": "7c1e9a0b3f5d4e2a", "box": [170, 10, 150, 20]},
             {"text": "8b6c0d1e2f3a4b5c", "box": [325, 10, 150, 20]}]
    out, boxes = redact.redact(items)
    assert [i["text"] for i in out] == ["App Certificate", redact.HIDDEN, redact.HIDDEN] and len(boxes) == 2


def test_keys_page_is_known_by_address_or_by_what_it_shows():
    assert redact.keys_page("https://murf.ai/api/dashboard/api-keys") == "Murf API keys"
    assert redact.keys_page("https://console.agora.io/v2/credentials") == "Agora credentials"
    assert redact.keys_page("", "console.anthropic.com/settings/keys\nAPI keys") == "Keys page (console.anthropic.com)"
    assert redact.keys_page("", "Project details  Fields  .env\nApp ID  [hidden]\nCertificate  Reveal") == \
        "Agora project keys"
    assert redact.keys_page("", "RESTful API Keys\nCustomer ID  Customer Secret") == "Agora RESTful API keys"
    # The pages of the demo are not keys pages: nothing more than usual is hidden there.
    assert redact.keys_page("https://console.agora.io/v2/agents/079ba6ac?tab=models",
                            "ASR  Language Hindi (India)\nTTS  Voice en-IN-samar  Locale hi-IN\nLLM gpt-4o-mini") == ""
    assert redact.keys_page("https://murf.ai/api/dashboard", "Voice Library  FALCON  Hindi - India  Generate API Key") == ""


def test_strict_mode_hides_key_pieces_only_on_a_keys_page():
    piece = "3f1c9e2a7b4d4e8f"                        # half a key: the normal rules let it through
    model = "claude-3-5-sonnet-20241022"              # a model name on the agent editor must stay readable
    assert redact.mask_text(piece) == (piece, 0) and redact.mask_text(model) == (model, 0)
    assert redact.mask_text(piece, strict=True)[1] == 1
    items = [{"text": "App ID", "box": [10, 10, 60, 20]}, {"text": "a3f9c2e1", "box": [90, 10, 80, 20]},
             {"text": "Default Project", "box": [10, 120, 140, 20]}]
    out, _ = redact.redact(items, strict=True)
    assert [i["text"] for i in out] == ["App ID", redact.HIDDEN, "Default Project"]


async def test_keys_page_frame_is_masked_before_use_and_served_as_masked_jpg(monkeypatch):
    import httpx

    from app.main import app
    from app.session import actions
    s = await state.create_session("invoiceflow", "Dana", None, "acme")
    sid = s["_id"]
    monkeypatch.setattr(actions, "active_tab", lambda _sid: {"url": "https://murf.ai/api/dashboard/api-keys"})
    shot = screen(["API Keys", "Default Key   3f1c9e2a7b4d4e8f", "Created 21 Nov 2026"])
    f = await ocr.store_frame(sid, shot)            # (not through POST /frame: the AI would react to the new page)
    assert f["hidden"] >= 1 and f["keys_page"] == "Murf API keys" and "3f1c9e2a" not in f["text"]
    reread = " ".join(i["text"] for i in ocr.ocr_sync(f["jpeg"]))
    assert "3f1c9e2a" not in reread and "API Keys" in reread           # blurred in the image the AI gets
    ocr.keep_masked(sid, f)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173") as c:
        m = await c.get(f"/api/sessions/{sid}/masked.jpg")
        assert m.status_code == 200 and m.content == f["jpeg"]
        assert (await c.get("/api/sessions/nobody/masked.jpg")).status_code == 404
