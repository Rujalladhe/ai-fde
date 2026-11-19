"""Apple Vision OCR helper (macOS only; skipped elsewhere or when not built)."""
import sys

import pytest

from app.config import get_settings
from app.vision import macocr, ocr

from .helpers import screen

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not macocr.BINARY.exists(),
                                reason="Apple Vision helper not built (scripts/build_macocr.sh)")


async def test_apple_vision_reads_words_exactly(monkeypatch):
    monkeypatch.setattr(get_settings(), "ocr_engine", "apple")
    items, engine = await ocr.recognize(screen(["Workspace settings", "Sender email  billing@acme-invoices.com",
                                                "Save changes"], title=True))
    texts = [i["text"] for i in items]
    assert engine == "apple"
    assert "Workspace settings" in texts and "Save changes" in texts            # spaces kept (RapidOCR glues them)
    assert any("billing@acme-invoices.com" in t for t in texts)
    assert all(len(i["box"]) == 4 for i in items) and ocr.page_title(items) == "Workspace settings"


async def test_falls_back_to_rapidocr(monkeypatch):
    monkeypatch.setattr(get_settings(), "ocr_engine", "rapid")
    items, engine = await ocr.recognize(screen(["Dashboard"]))
    assert engine == "rapid" and items
