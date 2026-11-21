"""Sign-in and the self-serve onboarding, for people who get the public link.

1. Sign in with a username and password (or make an account: the same two fields). The test account is TEST_USER.
2. Onboarding: the product (one of ours, or their own SaaS), its docs, GitHub, the ticket, then a session:
   a product demo (the Agora walkthrough) or "solve my ticket". The session opens the meeting's "Ready to join?" page.

Progress is kept per workspace: a normal account is its own workspace; every sign-in to the shared test account gets
a fresh one, so two people trying the link with the test login never see each other's ticket.

Tokens are signed (no lookup per request). Through the public tunnel, a signed-in visitor reaches only their own
calls, the onboarding and what the meeting page reads (visitor_allowed); everything else still needs the team key.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time

import httpx
from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel

from .config import get_settings
from .db import get_db
from .integrations import connections
from .packs import docs

router = APIRouter(tags=["accounts"])

TEST_USER = ("demo", "demo1234")       # shown on the sign-in page
TOKEN_DAYS = 14
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
MAX_DOC_BYTES = 10 * 1024 * 1024
DOC_TYPES = (".pdf", ".txt", ".md", ".markdown", ".csv", ".json", ".html", ".htm")
SESSION_PATH = re.compile(r"^/(?:api|ws)/sessions/([0-9a-f]{8})(?:/|$)")

_secret: bytes | None = None
_owned: dict[tuple[str, str], float] = {}      # (workspace, session id) -> when the "yes, theirs" answer expires


# ------------------------------------------------------------------ passwords, tokens

def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return f"pbkdf2${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)).split("$")[2], digest)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def make_token(user: str, workspace: str, days: int = TOKEN_DAYS) -> str:
    if not _secret:
        raise RuntimeError("accounts.ensure() first")
    payload = _b64(json.dumps({"u": user, "w": workspace, "e": int(time.time()) + days * 86400}).encode())
    return f"{payload}.{hmac.new(_secret, payload.encode(), hashlib.sha256).hexdigest()[:40]}"


def read_token(token: str | None) -> dict | None:
    """{"u": username, "w": workspace, "e": expiry} for a good, unexpired token, else None."""
    if not token or not _secret or "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(hmac.new(_secret, payload.encode(), hashlib.sha256).hexdigest()[:40], sig):
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    return claims if claims.get("e", 0) > time.time() else None


async def ensure() -> None:
    """The signing secret (kept in MongoDB, so sign-ins survive restarts) and the test account."""
    global _secret
    db = get_db()
    if not _secret:
        doc = await db.meta.find_one({"_id": "auth_secret"})
        if not doc:
            doc = {"_id": "auth_secret", "value": secrets.token_hex(32)}
            await db.meta.update_one({"_id": "auth_secret"}, {"$setOnInsert": {"value": doc["value"]}}, upsert=True)
            doc = await db.meta.find_one({"_id": "auth_secret"})
        _secret = bytes.fromhex(doc["value"])
    user, pw = TEST_USER
    current = await db.users.find_one({"_id": user}, {"password": 1})
    if not current or not check_password(pw, current["password"]):
        await db.users.update_one({"_id": user}, {"$set": {"password": hash_password(pw), "test": True},
                                                  "$setOnInsert": {"created_at": time.time()}}, upsert=True)


async def _claims(token: str | None) -> dict:
    await ensure()
    claims = read_token(token)
    if not claims:
        raise HTTPException(401, "Please sign in.")
    return claims


# ------------------------------------------------------------------ who may use the public link

async def _owns(workspace: str, sid: str) -> bool:
    key = (workspace, sid)
    if _owned.get(key, 0) > time.time():
        return True
    if await get_db().sessions.find_one({"_id": sid, "owner": workspace}, {"_id": 1}):
        _owned[key] = time.time() + 600
        return True
    return False


async def visitor_allowed(token: str | None, path: str, method: str = "GET") -> bool:
    """A signed-in visitor through the public tunnel: their onboarding, their own calls, and what the meeting page and
    the demo product read. Not the admin, the other customers' calls, demo reset, on-call or teach mode."""
    if path in ("/api/auth/login", "/api/auth/signup"):
        return True                                     # the sign-in page itself
    claims = read_token(token)
    if not claims:
        return False
    if path.startswith(("/api/auth/", "/api/onboarding")) or path.startswith("/invoiceflow/api/"):
        return True
    m = SESSION_PATH.match(path)
    if m:
        return await _owns(claims["w"], m.group(1))
    if path in ("/api/languages", "/api/face", "/health"):
        return True
    return method == "GET" and (path == "/api/packs" or path.startswith("/api/packs/")) and not path.endswith("/search")


# ------------------------------------------------------------------ sign in

class Credentials(BaseModel):
    username: str
    password: str


def _user_out(user: str, workspace: str, test: bool) -> dict:
    return {"username": user, "workspace": workspace, "test": test}


@router.post("/api/auth/login")
async def login(body: Credentials):
    await ensure()
    user = body.username.strip().lower()
    doc = await get_db().users.find_one({"_id": user})
    if not doc or not check_password(body.password, doc["password"]):
        raise HTTPException(401, "That username and password don't match. Try again, or use the test account.")
    test = bool(doc.get("test"))
    workspace = f"{user}~{secrets.token_hex(3)}" if test else user     # the shared test login: a fresh start each time
    return {"token": make_token(user, workspace), "user": _user_out(user, workspace, test)}


@router.post("/api/auth/signup")
async def signup(body: Credentials):
    await ensure()
    user = body.username.strip().lower()
    if not USERNAME.match(user):
        raise HTTPException(400, "Pick a username of 3 to 32 letters or numbers (dots, dashes and _ are fine).")
    if not 6 <= len(body.password) <= 128:
        raise HTTPException(400, "Use a password of at least 6 characters.")
    db = get_db()
    if await db.users.find_one({"_id": user}, {"_id": 1}):
        raise HTTPException(409, "That username is taken. Sign in instead, or pick another one.")
    await db.users.insert_one({"_id": user, "password": hash_password(body.password), "created_at": time.time()})
    return {"token": make_token(user, user), "user": _user_out(user, user, False)}


@router.get("/api/auth/me")
async def me(x_auth_token: str | None = Header(None)):
    c = await _claims(x_auth_token)
    return _user_out(c["u"], c["w"], c["w"] != c["u"])


# ------------------------------------------------------------------ onboarding

def _default_pack(packs: list[dict]) -> str:
    ids = [p["_id"] for p in packs]
    return "agora-console" if "agora-console" in ids else (ids[0] if ids else "")


async def _state(claims: dict) -> dict:
    db = get_db()
    st = await db.onboarding.find_one({"_id": claims["w"]})
    if not st:
        packs = await db.packs.find({"$or": [{"owner": {"$exists": False}}, {"owner": claims["w"]}]}, {"_id": 1}).to_list(100)
        st = {"_id": claims["w"], "user": claims["u"], "step": 0, "pack_id": _default_pack(packs),
              "name": claims["u"].split(".")[0].capitalize(), "ticket": "", "language": "", "github": None,
              "docs": [], "sessions": [], "created_at": time.time()}
        await db.onboarding.update_one({"_id": st["_id"]}, {"$setOnInsert": st}, upsert=True)
        st = await db.onboarding.find_one({"_id": claims["w"]})
    return st


async def _out(st: dict) -> dict:
    db = get_db()
    ids = [s["sid"] for s in st.get("sessions", [])]
    rows = {r["_id"]: r for r in await db.sessions.find(
        {"_id": {"$in": ids}}, {"report": 1, "agent_id": 1, "transcript": {"$slice": -1}}).to_list(100)}
    sessions = []
    for s in reversed(st.get("sessions", [])):       # newest first
        r = rows.get(s["sid"], {})
        status = ("done" if r.get("report") else "live" if r.get("agent_id")
                  else "ended" if r.get("transcript") else "ready")     # ended: they talked, then left (no report)
        sessions.append({**s, "status": status})
    s = get_settings().integrations()
    return {**{k: v for k, v in st.items() if k != "_id"}, "workspace": st["_id"], "sessions": sessions,
            "products": await _products(st["_id"]),
            "connections": {"voice": s["agora"] and s["murf"], "ai": s["claude"], "slack": s["slack"],
                            "jira": s["jira"], "email": s["gmail"], "github_app": s["github"]},
            "tools": await connections.status(st["_id"])}       # Jira, Sentry, Grafana, Teams: theirs or the team's


async def _products(workspace: str) -> list[dict]:
    """Our products plus the ones this workspace added, with their demos and topics."""
    db = get_db()
    packs = await db.packs.find({"$or": [{"owner": {"$exists": False}}, {"owner": workspace}]},
                                {"name": 1, "description": 1, "product_url": 1, "logo_url": 1, "screen_only": 1,
                                 "docs": 1, "owner": 1, "github_repo": 1}).to_list(100)
    guides = await db.guides.find({"pack_id": {"$in": [p["_id"] for p in packs]}, "generated": {"$ne": True}},
                                  {"title": 1, "type": 1, "minutes": 1, "pack_id": 1, "steps.title": 1}).to_list(500)
    for p in packs:
        p["mine"] = p.pop("owner", None) == workspace
        p["guides"] = [{"_id": g["_id"], "title": g["title"], "type": g["type"], "minutes": g.get("minutes"),
                        "steps": [st.get("title", "") for st in g.get("steps", [])] if g["type"] in ("demo", "tour") else []}
                       for g in guides if g["pack_id"] == p["_id"]]
    packs.sort(key=lambda p: (not p["mine"], p["_id"] != "agora-console", p["name"]))
    return packs


async def _save(claims: dict, fields: dict) -> dict:
    await _state(claims)                       # made on first use
    await get_db().onboarding.update_one({"_id": claims["w"]}, {"$set": {**fields, "updated_at": time.time()}})
    return await _out(await _state(claims))


@router.get("/api/onboarding")
async def get_onboarding(x_auth_token: str | None = Header(None)):
    return await _out(await _state(await _claims(x_auth_token)))


class OnboardingIn(BaseModel):
    step: int | None = None
    pack_id: str | None = None
    name: str | None = None
    ticket: str | None = None
    language: str | None = None


@router.put("/api/onboarding")
async def put_onboarding(body: OnboardingIn, x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    await _state(claims)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if "pack_id" in fields:
        pack = await get_db().packs.find_one({"_id": fields["pack_id"]}, {"owner": 1})
        if not pack or pack.get("owner", claims["w"]) != claims["w"]:
            raise HTTPException(404, "That product isn't available.")
    if "step" in fields:
        fields["step"] = max(0, min(4, fields["step"]))
    for k, n in (("name", 60), ("ticket", 4000), ("language", 12)):
        if k in fields:
            fields[k] = fields[k].strip()[:n]
    return await _save(claims, fields)


class ProductIn(BaseModel):
    name: str
    url: str = ""
    description: str = ""


@router.post("/api/onboarding/product")
async def add_product(body: ProductIn, x_auth_token: str | None = Header(None)):
    """Their own SaaS: a screen-only product of their own (the AI guides from what it sees, their docs and GitHub)."""
    claims = await _claims(x_auth_token)
    name = body.name.strip()[:60]
    if len(name) < 2:
        raise HTTPException(400, "What's your product called?")
    url = body.url.strip()[:300]
    if url and not re.match(r"^https?://", url):
        url = f"https://{url}"
    from .packs.routes import _slug
    db = get_db()
    pid = _slug(name)
    if await db.packs.find_one({"_id": pid}, {"_id": 1}):
        pid = f"{pid}-{secrets.token_hex(2)}"
    await db.packs.insert_one({"_id": pid, "name": name, "description": body.description.strip()[:300], "logo_url": "",
                               "product_url": url, "screen_only": True, "experts": [], "human": {},
                               "jira_assignee_email": "", "github_repo": "", "tests": [], "docs": [],
                               "owner": claims["w"], "created_at": time.time()})
    return await _save(claims, {"pack_id": pid})


async def _add_doc(claims: dict, title: str, text: str) -> dict:
    st = await _state(claims)
    if not text.strip():
        raise HTTPException(400, "There's no text in that file we can read.")
    doc_id = secrets.token_hex(4)
    chunks = await docs.add_document(st["pack_id"], title, text.strip(), doc_id)
    await get_db().onboarding.update_one({"_id": claims["w"]}, {"$push": {"docs": {
        "id": doc_id, "title": title, "chunks": chunks, "pack_id": st["pack_id"], "ts": time.time()}}})
    return await _out(await _state(claims))


@router.post("/api/onboarding/docs")
async def upload_doc(file: UploadFile = File(...), x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    name = file.filename or "document"
    if not name.lower().endswith(DOC_TYPES):
        raise HTTPException(400, "Upload a PDF, Markdown or text file.")
    data = await file.read(MAX_DOC_BYTES + 1)
    if len(data) > MAX_DOC_BYTES:
        raise HTTPException(413, "That file is over 10 MB.")
    try:
        text = docs.extract_text(name, data)
    except Exception:
        raise HTTPException(400, "We couldn't read that file. Is it a real PDF?")
    return await _add_doc(claims, re.sub(r"\.[a-z]+$", "", name, flags=re.I)[:120] or name, text)


@router.post("/api/onboarding/docs/text")
async def paste_doc(title: str = Form(""), text: str = Form(...), x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    return await _add_doc(claims, (title.strip() or "Notes")[:120], text[:200_000])


@router.delete("/api/onboarding/docs/{doc_id}")
async def delete_doc(doc_id: str, x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    st = await _state(claims)
    mine = next((d for d in st.get("docs", []) if d["id"] == doc_id), None)
    if not mine:
        raise HTTPException(404, "You can only remove documents you added.")
    db = get_db()
    await db.doc_chunks.delete_many({"pack_id": mine["pack_id"], "doc_id": doc_id})
    docs.forget(mine["pack_id"])
    await db.packs.update_one({"_id": mine["pack_id"]}, {"$pull": {"docs": {"id": doc_id}}})
    await db.onboarding.update_one({"_id": claims["w"]}, {"$pull": {"docs": {"id": doc_id}}})
    return await _out(await _state(claims))


def parse_repo(text: str) -> str | None:
    """'owner/name', a github.com link, or a clone URL -> 'owner/name'."""
    m = re.search(r"(?:github\.com[/:])?([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$",
                  text.strip().split("?")[0].split("#")[0])
    return f"{m.group(1)}/{m.group(2)}" if m else None


async def repo_info(repo: str) -> dict | None:
    """The repo as GitHub shows it (public repos; private ones only with the server's GITHUB_TOKEN). None: not found."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "implementai"}
    if get_settings().github_token:
        headers["Authorization"] = f"Bearer {get_settings().github_token}"
    async with httpx.AsyncClient(timeout=10, follow_redirects=True) as c:     # moved or renamed repos redirect
        r = await c.get(f"https://api.github.com/repos/{repo}", headers=headers)
    if r.status_code in (404, 451):
        return None
    if r.status_code >= 400:
        raise HTTPException(502, f"GitHub didn't answer ({r.status_code}). Try again in a minute.")
    j = r.json()
    if not isinstance(j, dict) or "full_name" not in j:
        return None
    return {"repo": j["full_name"], "url": j["html_url"], "description": (j.get("description") or "")[:200],
            "private": j.get("private", False), "default_branch": j.get("default_branch", "main"),
            "language": j.get("language") or "", "stars": j.get("stargazers_count", 0),
            "open_issues": j.get("open_issues_count", 0)}


class RepoIn(BaseModel):
    repo: str


@router.post("/api/onboarding/github")
async def connect_github(body: RepoIn, x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    st = await _state(claims)
    repo = parse_repo(body.repo)
    if not repo:
        raise HTTPException(400, "Paste the repo as owner/name, or its github.com link.")
    info = await repo_info(repo)
    if not info:
        raise HTTPException(404, f"GitHub can't find {repo}. Check the name; a private repo needs your admin's GitHub token.")
    info["connected_at"] = time.time()
    db = get_db()
    pack = await db.packs.find_one({"_id": st["pack_id"]}, {"owner": 1})
    if pack and pack.get("owner") == claims["w"]:
        await db.packs.update_one({"_id": st["pack_id"]}, {"$set": {"github_repo": info["repo"]}})
    return await _save(claims, {"github": info})


class ToolIn(BaseModel):
    values: dict[str, str]


@router.post("/api/onboarding/tools/{tool}")
async def connect_tool(tool: str, body: ToolIn, x_auth_token: str | None = Header(None)):
    """Connect this workspace's own Jira / Sentry / Grafana / Teams: checked live against the tool, then saved
    (token encrypted). The tool's own refusal comes back as a 400 and nothing is saved."""
    claims = await _claims(x_auth_token)
    await _state(claims)
    if tool not in connections.TOOLS:
        raise HTTPException(404, "Unknown tool")
    try:
        await connections.connect(claims["w"], tool, body.values, claims["u"])
    except connections.Refused as e:
        raise HTTPException(400, str(e))
    return await _out(await _state(claims))


@router.delete("/api/onboarding/tools/{tool}")
async def disconnect_tool(tool: str, x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    if tool not in connections.TOOLS:
        raise HTTPException(404, "Unknown tool")
    await connections.remove(claims["w"], tool)
    return await _out(await _state(claims))


@router.delete("/api/onboarding/github")
async def disconnect_github(x_auth_token: str | None = Header(None)):
    claims = await _claims(x_auth_token)
    st = await _state(claims)
    await get_db().packs.update_one({"_id": st["pack_id"], "owner": claims["w"]}, {"$set": {"github_repo": ""}})
    return await _save(claims, {"github": None})


class StartIn(BaseModel):
    kind: str                   # "demo": a product demo or tour | "ticket": solve their ticket
    guide_id: str | None = None


@router.post("/api/onboarding/sessions")
async def start_session(body: StartIn, x_auth_token: str | None = Header(None)):
    """Make the meeting for one section of the onboarding; the page then opens its "Ready to join?" screen."""
    from .session import state
    from .session.routes import SessionIn, create
    claims = await _claims(x_auth_token)
    st = await _state(claims)
    db = get_db()
    if body.kind == "demo":
        g = await db.guides.find_one({"_id": body.guide_id or "", "type": {"$in": ["demo", "tour"]}})
        if not g:
            raise HTTPException(404, "That demo isn't available.")
        pack_id, guide_id, ticket, title = g["pack_id"], g["_id"], None, g["title"].replace("Demo: ", "")
    elif body.kind == "ticket":
        pack_id, guide_id, ticket = st["pack_id"], body.guide_id or None, (st.get("ticket") or "").strip() or None
        if guide_id and not await db.guides.find_one({"_id": guide_id, "pack_id": pack_id}, {"_id": 1}):
            raise HTTPException(404, "That topic isn't available.")
        title = ""
    else:
        raise HTTPException(400, "kind is demo or ticket")
    pack = await db.packs.find_one({"_id": pack_id}, {"owner": 1, "name": 1, "product_url": 1})
    if not pack or pack.get("owner", claims["w"]) != claims["w"]:
        raise HTTPException(404, "That product isn't available.")
    sess = await create(SessionIn(pack_id=pack_id, customer_name=st.get("name") or "there", guide_id=guide_id,
                                  language=st.get("language") or None, ticket=ticket))
    repo = (st.get("github") or {}).get("repo", "")
    await state.update(sess["_id"], {"owner": claims["w"], "github_repo": repo}, publish=False)
    if body.kind == "ticket":
        full = await state.get_session(sess["_id"])
        title = full.get("ticket_summary") or (f"Help with {pack['name']}")
    product_url = pack.get("product_url") or ""
    if product_url.startswith("/") and sess.get("account_id"):
        product_url = f"{product_url}?acct={sess['account_id']}"
    row = {"sid": sess["_id"], "kind": body.kind, "guide_id": guide_id, "pack_id": pack_id, "title": title[:200],
           "product": pack["name"], "product_url": product_url, "created_at": time.time()}
    await db.onboarding.update_one({"_id": claims["w"]}, {"$push": {"sessions": row}})
    _owned[(claims["w"], sess["_id"])] = time.time() + 600
    return {"session": {**row, "status": "ready"}, "onboarding": await _out(await _state(claims))}
