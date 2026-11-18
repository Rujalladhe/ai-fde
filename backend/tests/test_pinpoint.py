from app.session.pinpoint import focus_from_reply, pinpoint_request


def test_detects_requests_and_extracts_the_thing():
    assert pinpoint_request("Can you pinpoint where is it?") == (True, "")
    assert pinpoint_request("where is the Manage credentials button") == (True, "Manage credentials")
    assert pinpoint_request("I can't find settings") == (True, "settings")
    assert pinpoint_request("where do I put my email?") == (True, "email")
    assert pinpoint_request("show me the App ID please") == (True, "App ID")
    assert pinpoint_request("ok I clicked save")[0] is False
    assert pinpoint_request("my invoices are not being delivered")[0] is False


def test_focus_is_first_label_mentioned():
    items = [{"text": t} for t in ["Workspace settings", "General", "Email", "Sender email", "Savechanges", "Settings"]]
    assert focus_from_reply("Click the Email tab at the top, then fix the sender.", items) == "Email"
    assert focus_from_reply("Change the sender email and press Save changes.", items) == "Sender email"
    assert focus_from_reply("Hello there!", items) is None
