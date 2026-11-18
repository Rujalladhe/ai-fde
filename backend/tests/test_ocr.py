from app.vision import ocr
from tests.helpers import screen


async def test_ocr_reads_planted_typo_exactly():
    items = ocr.ocr_sync(screen(["Workspace settings", "Sender email", "billing@acme-invoces.com", "Save changes"]))
    text = ocr.ocr_text(items)
    assert "billing@acme-invoces.com" in text.replace(" ", "")
    assert ocr.find_text(items, "Save changes") is not None
    box = ocr.find_text(items, "Sender email")["box"]
    assert box[2] > 0 and box[3] > 0


def test_strict_match_does_not_confuse_menu_with_heading():
    items = [{"text": "Settings", "box": [0, 0, 10, 10]}, {"text": "Dashboard", "box": [0, 20, 10, 10]}]
    assert ocr.find_text(items, "Workspace settings", strict=True) is None
    items.append({"text": "Workspacesettings", "box": [0, 40, 10, 10]})
    assert ocr.find_text(items, "Workspace settings", strict=True)["text"] == "Workspacesettings"
    assert ocr.find_text(items, "Settings")["text"] == "Settings"
