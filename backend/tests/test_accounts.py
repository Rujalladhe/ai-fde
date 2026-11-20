"""Sign-in and the self-serve onboarding (app/accounts.py): the public link's front door."""
import httpx
import pytest

from app import accounts
from app.db import get_db
from app.main import app

PUBLIC = {"cf-connecting-ip": "203.0.113.9"}      # what Cloudflare adds: the request came through the public tunnel


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173")


async def sign_in(c, user=accounts.TEST_USER[0], pw=accounts.TEST_USER[1]) -> dict:
    r = await c.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-Auth-Token": r.json()["token"]}


async def test_the_test_account_signs_in_and_a_wrong_password_does_not():
    async with client() as c:
        ok = await c.post("/api/auth/login", json={"username": " Demo ", "password": "demo1234"})
        assert ok.status_code == 200 and ok.json()["user"]["test"] is True
        bad = await c.post("/api/auth/login", json={"username": "demo", "password": "nope"})
        assert bad.status_code == 401 and "don't match" in bad.json()["detail"]
        me = await c.get("/api/auth/me", headers={"X-Auth-Token": ok.json()["token"]})
        assert me.json()["username"] == "demo"
        assert (await c.get("/api/auth/me", headers={"X-Auth-Token": ok.json()["token"] + "x"})).status_code == 401


async def test_signup_is_just_a_username_and_a_password():
    async with client() as c:
        assert (await c.post("/api/auth/signup", json={"username": "x", "password": "secret1"})).status_code == 400
        assert (await c.post("/api/auth/signup", json={"username": "priya", "password": "123"})).status_code == 400
        r = await c.post("/api/auth/signup", json={"username": "Priya", "password": "secret1"})
        assert r.status_code == 200 and r.json()["user"] == {"username": "priya", "workspace": "priya", "test": False}
        assert (await c.post("/api/auth/signup", json={"username": "priya", "password": "other12"})).status_code == 409
        again = await c.post("/api/auth/login", json={"username": "priya", "password": "secret1"})
        assert again.status_code == 200
    stored = await get_db().users.find_one({"_id": "priya"})
    assert "secret1" not in stored["password"] and stored["password"].startswith("pbkdf2$")


async def test_two_people_on_the_test_login_never_share_a_ticket():
    async with client() as c:
        a, b = await sign_in(c), await sign_in(c)
        await c.put("/api/onboarding", json={"ticket": "My Hindi bot sounds American", "step": 3}, headers=a)
        sa, sb = (await c.get("/api/onboarding", headers=a)).json(), (await c.get("/api/onboarding", headers=b)).json()
    assert sa["ticket"] == "My Hindi bot sounds American" and sa["step"] == 3
    assert sb["ticket"] == "" and sb["step"] == 0 and sa["workspace"] != sb["workspace"]


async def test_onboarding_starts_on_agora_and_lists_its_demo():
    async with client() as c:
        st = (await c.get("/api/onboarding", headers=await sign_in(c))).json()
    assert st["pack_id"] == "agora-console" and st["name"] == "Demo"
    assert st["products"][0]["_id"] == "agora-console"
    demo = next(g for p in st["products"] for g in p["guides"] if g["_id"] == "agora-demo-outbound-campaigns")
    assert demo["type"] == "demo" and len(demo["steps"]) >= 5
    assert set(st["connections"]) >= {"voice", "ai", "slack", "jira"}


async def test_their_own_product_is_theirs_alone():
    async with client() as c:
        a, b = await sign_in(c), await sign_in(c)
        r = await c.post("/api/onboarding/product", json={"name": "Acme CRM", "url": "acme-crm.io"}, headers=a)
        pid = r.json()["pack_id"]
        pack = await get_db().packs.find_one({"_id": pid})
        assert pack["product_url"] == "https://acme-crm.io" and pack["screen_only"] and pack["owner"] == r.json()["workspace"]
        assert any(p["_id"] == pid and p["mine"] for p in r.json()["products"])
        other = (await c.get("/api/onboarding", headers=b)).json()
        assert all(p["_id"] != pid for p in other["products"])
        assert (await c.put("/api/onboarding", json={"pack_id": pid}, headers=b)).status_code == 404


async def test_docs_go_into_the_product_and_only_the_uploader_removes_them():
    async with client() as c:
        a, b = await sign_in(c), await sign_in(c)
        pid = (await c.post("/api/onboarding/product", json={"name": "Docs Co"}, headers=a)).json()["pack_id"]
        r = await c.post("/api/onboarding/docs", headers=a,
                         files={"file": ("Webhooks guide.md", b"# Webhooks\n\nRetries happen three times with backoff.", "text/markdown")})
        assert r.status_code == 200, r.text
        doc = r.json()["docs"][0]
        assert doc["title"] == "Webhooks guide" and doc["chunks"] == 1
        pasted = await c.post("/api/onboarding/docs/text", data={"title": "FAQ", "text": "Refunds take 5 days."}, headers=a)
        assert len(pasted.json()["docs"]) == 2
        assert (await c.post("/api/onboarding/docs", headers=a, files={"file": ("x.exe", b"MZ", "application/octet-stream")})).status_code == 400
        assert (await c.post("/api/onboarding/docs", headers=a, files={"file": ("empty.txt", b"   ", "text/plain")})).status_code == 400
        assert await get_db().doc_chunks.count_documents({"pack_id": pid, "doc_id": doc["id"]}) == 1
        assert (await c.delete(f"/api/onboarding/docs/{doc['id']}", headers=b)).status_code == 404
        gone = await c.delete(f"/api/onboarding/docs/{doc['id']}", headers=a)
        assert [d["title"] for d in gone.json()["docs"]] == ["FAQ"]
    assert await get_db().doc_chunks.count_documents({"pack_id": pid, "doc_id": doc["id"]}) == 0
    assert [d["title"] for d in (await get_db().packs.find_one({"_id": pid}))["docs"]] == ["FAQ"]


@pytest.mark.parametrize("text,repo", [
    ("Rujalladhe/implementai", "Rujalladhe/implementai"),
    ("https://github.com/AgoraIO/Agent-Samples", "AgoraIO/Agent-Samples"),
    ("https://github.com/acme/web.app.git", "acme/web.app"),
    ("git@github.com:acme/api.git", "acme/api"),
    ("github.com/acme/api/", "acme/api"),
    ("not a repo", None),
])
def test_parse_repo(text, repo):
    assert accounts.parse_repo(text) == repo


async def test_github_connects_a_repo_github_can_see(monkeypatch):
    async def info(repo):
        return None if repo == "acme/missing" else {"repo": repo, "url": f"https://github.com/{repo}", "description": "",
                                                     "private": False, "default_branch": "main", "language": "Python",
                                                     "stars": 3, "open_issues": 1}
    monkeypatch.setattr(accounts, "repo_info", info)
    async with client() as c:
        a = await sign_in(c)
        pid = (await c.post("/api/onboarding/product", json={"name": "Git Co"}, headers=a)).json()["pack_id"]
        assert (await c.post("/api/onboarding/github", json={"repo": "acme/missing"}, headers=a)).status_code == 404
        assert (await c.post("/api/onboarding/github", json={"repo": "??"}, headers=a)).status_code == 400
        r = await c.post("/api/onboarding/github", json={"repo": "https://github.com/acme/web"}, headers=a)
        assert r.json()["github"]["repo"] == "acme/web"
        assert (await get_db().packs.find_one({"_id": pid}))["github_repo"] == "acme/web"
        off = await c.delete("/api/onboarding/github", headers=a)
        assert off.json()["github"] is None and (await get_db().packs.find_one({"_id": pid}))["github_repo"] == ""


async def test_github_on_a_shared_product_stays_on_their_calls_only(monkeypatch):
    async def info(repo):
        return {"repo": repo, "url": "", "description": "", "private": False, "default_branch": "main",
                "language": "", "stars": 0, "open_issues": 0}
    monkeypatch.setattr(accounts, "repo_info", info)
    async with client() as c:
        a = await sign_in(c)
        await c.post("/api/onboarding/github", json={"repo": "acme/bot"}, headers=a)
        assert (await get_db().packs.find_one({"_id": "agora-console"})).get("github_repo", "") == ""
        r = await c.post("/api/onboarding/sessions", json={"kind": "ticket"}, headers=a)
    sess = await get_db().sessions.find_one({"_id": r.json()["session"]["sid"]})
    assert sess["github_repo"] == "acme/bot"

    from app.integrations import github
    from app.llm import tools
    seen = []

    async def search(q, repo=""):
        seen.append(repo)
        return {"ok": True, "results": []}
    monkeypatch.setattr(github, "search_code", search)
    monkeypatch.setattr(github, "search_issues", search)
    await tools.run_tool(sess["_id"], "search_product_code", {"query": "voice"})
    assert seen == ["acme/bot", "acme/bot"]


async def test_each_section_makes_its_own_meeting():
    async with client() as c:
        a = await sign_in(c)
        await c.put("/api/onboarding", json={"name": "Priya", "ticket": "Our Hindi voice bot sounds American and "
                                             "doesn't understand Hindi."}, headers=a)
        demo = await c.post("/api/onboarding/sessions", json={"kind": "demo", "guide_id": "agora-demo-outbound-campaigns"}, headers=a)
        assert demo.status_code == 200, demo.text
        fix = await c.post("/api/onboarding/sessions", json={"kind": "ticket"}, headers=a)
        assert fix.status_code == 200, fix.text
        assert (await c.post("/api/onboarding/sessions", json={"kind": "demo", "guide_id": "invoiceflow-setup"}, headers=a)).status_code == 404
        st = (await c.get("/api/onboarding", headers=a)).json()
    d, f = demo.json()["session"], fix.json()["session"]
    assert d["title"] == "Agora Outbound Campaigns" or "Outbound" in d["title"]
    assert d["pack_id"] == "agora-console" and f["pack_id"] == "agora-console" and f["title"]
    assert [s["sid"] for s in st["sessions"]] == [f["sid"], d["sid"]] and {s["status"] for s in st["sessions"]} == {"ready"}
    sd = await get_db().sessions.find_one({"_id": d["sid"]})
    sf = await get_db().sessions.find_one({"_id": f["sid"]})
    assert sd["guide_id"] == "agora-demo-outbound-campaigns" and sd["customer_name"] == "Priya"
    assert sf["ticket_text"].startswith("Our Hindi voice bot") and sf["owner"] == st["workspace"]
    await get_db().sessions.update_one({"_id": d["sid"]}, {"$set": {"report": "# Done"}})
    async with client() as c:
        st = (await c.get("/api/onboarding", headers=a)).json()
    assert next(s for s in st["sessions"] if s["sid"] == d["sid"])["status"] == "done"


async def test_the_public_link_opens_only_their_own_things():
    async with client() as c:
        # No sign-in: only the sign-in itself.
        assert (await c.get("/api/onboarding", headers=PUBLIC)).status_code == 404
        r = await c.post("/api/auth/login", json={"username": "demo", "password": "demo1234"}, headers=PUBLIC)
        assert r.status_code == 200
        me = {**PUBLIC, "X-Auth-Token": r.json()["token"]}
        other = {**PUBLIC, **(await sign_in(c))}
        sid = (await c.post("/api/onboarding/sessions", json={"kind": "demo", "guide_id": "agora-demo-outbound-campaigns"},
                            headers=me)).json()["session"]["sid"]
        assert (await c.get(f"/api/sessions/{sid}", headers=me)).status_code == 200
        assert (await c.get(f"/api/sessions/{sid}?auth={r.json()['token']}", headers=PUBLIC)).status_code == 200
        assert (await c.get(f"/api/sessions/{sid}", headers=other)).status_code == 404       # someone else's call
        assert (await c.get("/api/sessions", headers=me)).status_code == 404                 # everyone's calls
        assert (await c.post("/api/demo/reset", headers=me)).status_code == 404
        assert (await c.get("/api/oncall/link", headers=me)).status_code == 404
        assert (await c.get("/api/packs", headers=me)).status_code == 200
        assert (await c.put("/api/packs/agora-console", json={"name": "x"}, headers=me)).status_code == 404
        assert (await c.get("/api/languages", headers=me)).status_code == 200
        # Local (the team's own machine) is open as before.
        assert (await c.get("/api/sessions")).status_code == 200
