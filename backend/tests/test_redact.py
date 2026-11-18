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
