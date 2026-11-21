"""A workspace connects its own Jira / Sentry / Grafana / Teams (integrations/connections.py): checked live against
the tool (faked here), token encrypted, used by that workspace's calls; without it, calls go on as before.
All tokens below are made up."""
import json

import httpx
import pytest

from app.db import get_db
from app.integrations import connections, grafana, jira, sentry, teams
from app.session import state

from .test_accounts import PUBLIC, client, sign_in

TOKEN = "ATATT-FAKE-jira-token-1234567890"
_real_client = httpx.AsyncClient


def fake_tools(monkeypatch, handler, seen: list):
    """Every outgoing request goes to `handler` (a fake Jira/Sentry/...); the test's own ASGI client is untouched."""
    def record(request):
        seen.append(request)
        return handler(request)

    def make(*a, **kw):
        kw.setdefault("transport", httpx.MockTransport(record))
        return _real_client(*a, **kw)
    monkeypatch.setattr(httpx, "AsyncClient", make)


def jira_ok(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.url.host != "acme.atlassian.net":
        return httpx.Response(599)
    if path == "/rest/api/3/myself":
        return httpx.Response(200, json={"displayName": "Dana Lee"})
    if path == "/rest/api/3/project/KAN":
        return httpx.Response(200, json={"name": "Acme Support"})
    if path == "/rest/api/3/search/approximate-count":
        return httpx.Response(200, json={"count": 7})
    if path == "/rest/api/3/search/jql":
        return httpx.Response(200, json={"issues": [{"key": "KAN-12", "fields": {"summary": "Invoices not delivered",
                                                                                "status": {"name": "Done"}}}]})
    if path == "/rest/api/3/project/NOPE":
        return httpx.Response(404, json={})
    return httpx.Response(404)


JIRA = {"base_url": "acme.atlassian.net/jira/software/projects/KAN", "email": "dana@acme.com", "api_token": TOKEN,
        "project_key": "kan"}


def test_addresses_must_be_the_tools_own_cloud():
    """A visitor can't point our server at an internal address (SSRF)."""
    for bad in ["http://localhost:8000", "https://169.254.169.254", "https://acme.atlassian.net.evil.com",
                "https://evil.com", "https://user:pw@acme.atlassian.net", "https://acme.atlassian.net:8443"]:
        with pytest.raises(connections.Refused):
            connections.clean("jira", {**JIRA, "base_url": bad})
    v = connections.clean("jira", JIRA)
    assert v["base_url"] == "https://acme.atlassian.net" and v["project_key"] == "KAN"
    assert connections.clean("sentry", {"org": "Acme", "project": "web", "auth_token": "x"})["api_url"] == "https://sentry.io"
    with pytest.raises(connections.Refused):
        connections.clean("sentry", {"org": "a", "project": "b", "auth_token": "x", "api_url": "https://10.0.0.5"})
    with pytest.raises(connections.Refused):
        connections.clean("grafana", {"url": "https://acme.grafana.net", "token": "x", "loki_uid": "u", "selector": "app=x"})
    connections.clean("teams", {"webhook_url": "https://prod-12.westus.logic.azure.com:443/workflows/abc/triggers/manual"})
    with pytest.raises(connections.Refused):
        connections.clean("teams", {"webhook_url": "https://example.com/hook"})
    with pytest.raises(connections.Refused):
        connections.clean("jira", {**JIRA, "api_token": ""})


async def test_jira_connects_after_a_live_check_and_the_token_never_comes_back(monkeypatch):
    seen = []
    fake_tools(monkeypatch, jira_ok, seen)
    async with client() as c:
        h = {**PUBLIC, **await sign_in(c)}
        r = await c.post("/api/onboarding/tools/jira", json={"values": JIRA}, headers=h)
        assert r.status_code == 200, r.text
        tool = r.json()["tools"]["jira"]
        assert tool["connected"] and tool["source"] == "workspace"
        assert tool["label"] == "Acme Support (KAN) · as Dana Lee · 7 open"
        assert TOKEN not in r.text                                            # never sent back to the browser
        again = await c.get("/api/onboarding", headers=h)
        assert TOKEN not in again.text and again.json()["tools"]["jira"]["connected"]
        ws = again.json()["workspace"]
    assert {q.url.path for q in seen} >= {"/rest/api/3/myself", "/rest/api/3/project/KAN"}
    doc = await get_db().connections.find_one({"_id": f"{ws}:jira"})
    assert TOKEN not in json.dumps(doc, default=str)                          # encrypted at rest
    assert (await connections._load(ws, "jira"))["api_token"] == TOKEN


async def test_a_wrong_token_or_project_is_refused_with_the_tools_answer_and_nothing_is_saved(monkeypatch):
    fake_tools(monkeypatch, lambda q: httpx.Response(401) if q.url.path == "/rest/api/3/myself" else jira_ok(q), [])
    async with client() as c:
        h = {**PUBLIC, **await sign_in(c)}
        r = await c.post("/api/onboarding/tools/jira", json={"values": JIRA}, headers=h)
        assert r.status_code == 400 and "didn't accept that email and API token" in r.json()["detail"]
        fake_tools(monkeypatch, jira_ok, [])
        r = await c.post("/api/onboarding/tools/jira", json={"values": {**JIRA, "project_key": "NOPE"}}, headers=h)
        assert r.status_code == 400 and "no project NOPE" in r.json()["detail"]
        st = (await c.get("/api/onboarding", headers=h)).json()
        assert st["tools"]["jira"] == {"connected": False}
        r = await c.post("/api/onboarding/tools/jira", json={"values": {**JIRA, "base_url": "http://127.0.0.1"}}, headers=h)
        assert r.status_code == 400 and "atlassian.net" in r.json()["detail"]


async def test_a_call_uses_its_workspaces_tools_and_a_call_without_them_goes_on_as_before(monkeypatch):
    seen = []

    def handler(q):
        if q.url.host.endswith("logic.azure.com"):
            return httpx.Response(202)
        if q.url.host == "sentry.io":
            if q.url.path.endswith("/issues/"):
                return httpx.Response(200, json=[{"title": "SMTP 550 sender rejected", "count": "4"}])
            return httpx.Response(200, json={"name": "web", "platform": "python"})
        return jira_ok(q)
    fake_tools(monkeypatch, handler, seen)
    ws = "acme"
    await connections.connect(ws, "jira", JIRA, "dana")
    await connections.connect(ws, "sentry", {"org": "acme", "project": "web", "auth_token": "sntrys_FAKE"}, "dana")
    await connections.connect(ws, "teams", {"webhook_url": "https://prod-1.westus.logic.azure.com/workflows/x"}, "dana")
    theirs = await state.create_session("invoiceflow", "Dana", None, "acme")
    await get_db().sessions.update_one({"_id": theirs["_id"]}, {"$set": {"owner": ws}})
    plain = await state.create_session("invoiceflow", "Sam", None, "acme")       # no workspace: the server's (none here)

    seen.clear()
    r = await jira.search_issues("invoices not delivered", sid=theirs["_id"])
    assert r["ok"] and r["issues"][0]["key"] == "KAN-12"
    assert seen[-1].url.host == "acme.atlassian.net" and 'project = "KAN"' in seen[-1].url.params["jql"]
    e = await sentry.account_errors("acme", sid=theirs["_id"])
    assert e["ok"] and e["issues"][0]["title"] == "SMTP 550 sender rejected"
    assert seen[-1].headers["authorization"] == "Bearer sntrys_FAKE"
    assert (await teams.post("Join a call", "Dana needs a person", sid=theirs["_id"]))["ok"]
    assert (await get_db().connections.find_one({"_id": "acme:jira"}))["last_used"]

    seen.clear()
    assert (await jira.search_issues("invoices", sid=plain["_id"]))["not_connected"]
    assert (await sentry.account_errors("acme", sid=plain["_id"]))["not_connected"]
    assert (await grafana.account_logs("acme", sid=plain["_id"]))["not_connected"]
    assert (await teams.post("t", "x", sid=plain["_id"]))["not_connected"]
    assert (await jira.create_issue("s", "d", sid=None))["not_connected"]
    assert seen == []                                                          # nothing sent anywhere

    await connections.remove(ws, "jira")
    assert (await jira.search_issues("invoices", sid=theirs["_id"]))["not_connected"]


async def test_other_workspaces_cant_see_or_use_a_connection(monkeypatch):
    fake_tools(monkeypatch, jira_ok, [])
    await connections.connect("acme", "jira", JIRA, "dana")
    assert (await connections.status("someone-else"))["jira"] == {"connected": False}
    other = await state.create_session("invoiceflow", "Eve", None, "acme")
    await get_db().sessions.update_one({"_id": other["_id"]}, {"$set": {"owner": "someone-else"}})
    assert await connections.config("jira", other["_id"]) is None


async def test_a_redirect_or_a_page_that_isnt_the_api_is_refused_not_a_crash(monkeypatch):
    fake_tools(monkeypatch, lambda q: httpx.Response(302, headers={"location": "https://id.atlassian.com/login"}), [])
    with pytest.raises(connections.Refused, match="answered 302"):
        await connections.connect("acme-2", "jira", JIRA, "dana")
    fake_tools(monkeypatch, lambda q: httpx.Response(200, text="<html>login</html>"), [])
    with pytest.raises(connections.Refused, match="didn't answer like Jira's API"):
        await connections.connect("acme-2", "jira", JIRA, "dana")
    fake_tools(monkeypatch, lambda q: httpx.Response(530), [])
    with pytest.raises(connections.Refused, match="no Grafana stack"):
        await connections.connect("acme-2", "grafana", {"url": "nope.grafana.net", "token": "t", "loki_uid": "u"}, "dana")
    assert await get_db().connections.count_documents({"workspace": "acme-2", "tool": {"$in": ["jira", "grafana"]}}) == 0
