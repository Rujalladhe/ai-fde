"""A workspace's own tools: Jira, Sentry, Grafana and Microsoft Teams, connected on the onboarding's Connect step.

- Checked live before anything is saved: the tool's real API is asked who this is and whether the project exists, and
  a wrong token or project is refused with the tool's own answer. What it answered is shown ("Acme Support (KAN) ·
  as Dana") and kept as the connection's label.
- Tokens are encrypted at rest (Fernet; the key is CONNECTIONS_KEY in .env or the file .connections.key next to it,
  never in the database) and never sent back to the browser.
- Addresses typed by a visitor must be the tool's own cloud (*.atlassian.net, sentry.io, *.grafana.net, Microsoft's
  webhook hosts), over https, and redirects are not followed: the server can't be pointed at an internal address.
- A call uses its workspace's connection (sessions.owner). Without one it uses the server's own (.env), and without
  either the tool answers "not connected" and the call goes on without it, as before.
"""
import json
import logging
import os
import time
from urllib.parse import urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken

from ..config import ROOT, get_settings
from ..db import get_db

log = logging.getLogger("connections")
KEY_FILE = ROOT / ".connections.key"

TOOLS: dict[str, dict] = {
    "jira": {"name": "Jira", "fields": ["base_url", "email", "api_token", "project_key"], "secret": {"api_token"},
             "optional": set()},
    "sentry": {"name": "Sentry", "fields": ["org", "project", "auth_token", "api_url"], "secret": {"auth_token"},
               "optional": {"api_url"}},
    "grafana": {"name": "Grafana", "fields": ["url", "token", "loki_uid", "selector"], "secret": {"token"},
                "optional": {"selector"}},
    "teams": {"name": "Microsoft Teams", "fields": ["webhook_url"], "secret": {"webhook_url"}, "optional": set()},
}
SENTRY_HOSTS = {"sentry.io", "us.sentry.io", "de.sentry.io"}
TEAMS_HOST_ENDS = (".logic.azure.com", ".powerplatform.com", ".webhook.office.com")


class Refused(Exception):
    """The values can't be used: the message says why, in the tool's own terms."""


# ------------------------------------------------------------------ encryption at rest

_fernet_obj: Fernet | None = None


def _fernet() -> Fernet:
    global _fernet_obj
    if _fernet_obj is None:
        key = (get_settings().connections_key or "").strip()
        if not key:
            if not KEY_FILE.exists():
                try:
                    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    os.write(fd, Fernet.generate_key())
                    os.close(fd)
                except FileExistsError:
                    pass
            key = KEY_FILE.read_text().strip()
        _fernet_obj = Fernet(key.encode())
    return _fernet_obj


# ------------------------------------------------------------------ cleaning what was typed

def _origin(url: str, label: str, host_ok) -> tuple[str, str]:
    """'acme.atlassian.net/jira/...' -> ('https://acme.atlassian.net', 'acme.atlassian.net'), if its host is allowed."""
    u = urlparse(url if "://" in url else f"https://{url}")
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or u.username or u.password or not host_ok(host) or u.port not in (None, 443):
        raise Refused(label)
    return f"https://{host}", host


def clean(tool: str, raw: dict) -> dict:
    spec = TOOLS[tool]
    v = {k: str(raw.get(k) or "").strip() for k in spec["fields"]}
    missing = [k for k in spec["fields"] if not v[k] and k not in spec["optional"]]
    if missing:
        raise Refused(f"Fill in {', '.join(k.replace('_', ' ') for k in missing)}.")
    if tool == "jira":
        v["base_url"], _ = _origin(v["base_url"], "Use your Jira Cloud address, like https://your-team.atlassian.net.",
                                   lambda h: h.endswith(".atlassian.net"))
        v["project_key"] = v["project_key"].upper()
    elif tool == "sentry":
        v["api_url"], _ = _origin(v["api_url"] or "https://sentry.io",
                                  "Sentry's address is https://sentry.io (or de.sentry.io for the EU region).",
                                  lambda h: h in SENTRY_HOSTS)
        v["org"], v["project"] = v["org"].lower(), v["project"].lower()
    elif tool == "grafana":
        v["url"], _ = _origin(v["url"], "Use your Grafana Cloud address, like https://your-stack.grafana.net.",
                              lambda h: h.endswith(".grafana.net"))
        if v["selector"] and not (v["selector"].startswith("{") and v["selector"].endswith("}")):
            raise Refused('The log stream is a LogQL selector, like {app="my-app"}.')
    elif tool == "teams":
        _origin(v["webhook_url"], "Paste the URL of a Teams workflow (\"When a Teams webhook request is received\").",
                lambda h: h.endswith(TEAMS_HOST_ENDS))
    return v


# ------------------------------------------------------------------ live checks (the tool's real API)

def _host(url: str) -> str:
    return urlparse(url).hostname or url


def _json(r: httpx.Response, tool: str):
    """The answer's JSON, or Refused (a login page, a redirect, an error page: not the tool's API)."""
    try:
        return r.json()
    except ValueError:
        raise Refused(f"That address didn't answer like {tool}'s API ({r.status_code}). Check it.")


async def _get(c: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    try:
        return await c.get(url, **kw)
    except httpx.HTTPError as e:
        raise Refused(f"Couldn't reach {_host(url)} ({type(e).__name__}). Check the address.")


async def _check_jira(v: dict) -> dict:
    base, key = v["base_url"], v["project_key"]
    async with httpx.AsyncClient(timeout=12, auth=(v["email"], v["api_token"])) as c:
        me = await _get(c, f"{base}/rest/api/3/myself")
        if me.status_code in (401, 403):
            raise Refused("Jira didn't accept that email and API token.")
        if me.status_code != 200:
            raise Refused(f"Jira answered {me.status_code} at {_host(base)}. Check the site address.")
        pr = await _get(c, f"{base}/rest/api/3/project/{key}")
        if pr.status_code == 404:
            raise Refused(f"There's no project {key} on {_host(base)}, or this account can't see it.")
        if pr.status_code != 200:
            raise Refused(f"Jira answered {pr.status_code} for project {key}.")
        open_n = None
        try:
            r = await c.post(f"{base}/rest/api/3/search/approximate-count",
                             json={"jql": f'project = "{key}" AND statusCategory != Done'})
            if r.status_code == 200:
                open_n = r.json().get("count")
        except (httpx.HTTPError, ValueError, AttributeError):
            pass                                        # the count is a nice extra, never a reason to refuse
    name, who = _json(pr, "Jira").get("name") or key, _json(me, "Jira").get("displayName") or v["email"]
    extra = f" · {open_n} open" if isinstance(open_n, int) else ""
    return {"label": f"{name} ({key}) · as {who}{extra}",
            "details": {"site": _host(base), "project": name, "key": key, "user": who, "open_issues": open_n}}


async def _check_sentry(v: dict) -> dict:
    api, org, project = v["api_url"], v["org"], v["project"]
    headers = {"Authorization": f"Bearer {v['auth_token']}"}
    async with httpx.AsyncClient(timeout=12, headers=headers) as c:
        r = await _get(c, f"{api}/api/0/projects/{org}/{project}/")
        if r.status_code == 401:
            raise Refused("Sentry didn't accept that auth token.")
        if r.status_code == 403:
            raise Refused("That token can't read this project: it needs the project:read and event:read scopes.")
        if r.status_code == 404:
            raise Refused(f"Sentry has no project {org}/{project} on {_host(api)}. Check both names (and the region).")
        if r.status_code != 200:
            raise Refused(f"Sentry answered {r.status_code}.")
        p = _json(r, "Sentry")
        n = None
        i = await _get(c, f"{api}/api/0/projects/{org}/{project}/issues/",
                       params={"query": "is:unresolved", "statsPeriod": "14d", "limit": 100})
        issues = _json(i, "Sentry") if i.status_code == 200 else None
        if isinstance(issues, list):
            n = len(issues)
    count = "" if n is None else f" · {'100+' if n >= 100 else n} unresolved in 14 days"
    return {"label": f"{p.get('name') or project} ({org}){count}",
            "details": {"org": org, "project": p.get("name") or project, "platform": p.get("platform"),
                        "unresolved_14d": n}}


async def _check_grafana(v: dict) -> dict:
    url, uid = v["url"], v["loki_uid"]
    async with httpx.AsyncClient(timeout=12, headers={"Authorization": f"Bearer {v['token']}"}) as c:
        r = await _get(c, f"{url}/api/datasources/uid/{uid}")
    if r.status_code in (401, 403):
        raise Refused("Grafana didn't accept that service account token (it needs the Viewer role).")
    if r.status_code == 404:
        raise Refused(f"Grafana at {_host(url)} has no data source with the UID {uid}.")
    if r.status_code in (502, 503, 530):
        raise Refused(f"There's no Grafana stack at {_host(url)}, or it isn't reachable. Check the address.")
    if r.status_code != 200:
        raise Refused(f"Grafana answered {r.status_code}.")
    ds = _json(r, "Grafana")
    if ds.get("type") != "loki":
        raise Refused(f"That data source is {ds.get('type') or 'not Loki'}: pick your Loki (logs) data source.")
    return {"label": f"{ds.get('name') or uid} (Loki logs) on {_host(url)}",
            "details": {"stack": _host(url), "datasource": ds.get("name"), "selector": v.get("selector") or ""}}


async def _check_teams(v: dict) -> dict:
    card = {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive",
        "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                    "version": "1.4", "body": [
                        {"type": "TextBlock", "text": "ImplementAI is connected", "weight": "Bolder", "wrap": True},
                        {"type": "TextBlock", "wrap": True,
                         "text": "Questions and hand-offs from live support calls will be posted in this channel."}]}}]}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(v["webhook_url"], json=card)
    except httpx.HTTPError as e:
        raise Refused(f"Couldn't reach Teams ({type(e).__name__}).")
    if r.status_code >= 400:
        raise Refused(f"Teams refused the webhook ({r.status_code}). Copy the URL again from the workflow.")
    return {"label": "Test message posted to your channel", "details": {"host": _host(v["webhook_url"])}}


CHECKS = {"jira": _check_jira, "sentry": _check_sentry, "grafana": _check_grafana, "teams": _check_teams}


# ------------------------------------------------------------------ storage

def _id(workspace: str, tool: str) -> str:
    return f"{workspace}:{tool}"


async def connect(workspace: str, tool: str, raw: dict, user: str) -> dict:
    """Clean, check live, then save. Raises Refused (nothing saved) when the tool says no."""
    if tool not in TOOLS:
        raise Refused("Unknown tool.")
    v = clean(tool, raw)
    res = await CHECKS[tool](v)
    spec = TOOLS[tool]
    public = {k: v[k] for k in spec["fields"] if k not in spec["secret"] and v.get(k)}
    secret = _fernet().encrypt(json.dumps({k: v[k] for k in spec["secret"]}).encode()).decode()
    await get_db().connections.update_one({"_id": _id(workspace, tool)}, {"$set": {
        "workspace": workspace, "tool": tool, "public": public, "secret": secret, "label": res["label"],
        "details": res["details"], "checked_at": time.time(), "by": user}}, upsert=True)
    log.info("%s connected %s: %s", workspace, tool, res["label"])
    return res


async def remove(workspace: str, tool: str) -> None:
    await get_db().connections.delete_one({"_id": _id(workspace, tool)})


async def _load(workspace: str, tool: str) -> dict | None:
    doc = await get_db().connections.find_one({"_id": _id(workspace, tool)})
    if not doc:
        return None
    try:
        secret = json.loads(_fernet().decrypt(doc["secret"].encode()))
    except (InvalidToken, ValueError, KeyError):
        log.warning("%s's %s connection can't be decrypted (key changed?): ignored", workspace, tool)
        return None
    return {**doc.get("public", {}), **secret, "source": "workspace", "label": doc.get("label", "")}


def server(tool: str) -> dict | None:
    """The server's own connection from .env (set by the team), or None."""
    s = get_settings()
    on = s.integrations()
    if tool == "jira" and on["jira"]:
        return {"base_url": s.jira_base_url.rstrip("/"), "email": s.jira_email, "api_token": s.jira_api_token,
                "project_key": s.jira_project_key, "source": "server"}
    if tool == "sentry" and on["sentry"]:
        return {"org": s.sentry_org, "project": s.sentry_project, "auth_token": s.sentry_auth_token,
                "api_url": s.sentry_api_url.rstrip("/"), "source": "server"}
    if tool == "grafana" and on["grafana"]:
        return {"url": s.grafana_url.rstrip("/"), "token": s.grafana_token, "loki_uid": s.grafana_loki_uid,
                "source": "server"}
    if tool == "teams" and on["teams"]:
        return {"webhook_url": s.teams_webhook_url, "source": "server"}
    return None


async def config(tool: str, sid: str | None = None) -> dict | None:
    """What a call uses for this tool: its workspace's connection, else the server's, else None (not connected)."""
    if sid:
        sess = await get_db().sessions.find_one({"_id": sid}, {"owner": 1})
        ws = (sess or {}).get("owner")
        if ws:
            c = await _load(ws, tool)
            if c:
                await get_db().connections.update_one({"_id": _id(ws, tool)}, {"$set": {"last_used": time.time()}})
                return c
    return server(tool)


async def status(workspace: str) -> dict:
    """Per tool, for the Connect step: connected or not, by whom, what the check said. No secrets."""
    docs = {d["tool"]: d async for d in get_db().connections.find({"workspace": workspace})}
    out = {}
    for tool in TOOLS:
        d = docs.get(tool)
        if d:
            out[tool] = {"connected": True, "source": "workspace", "label": d.get("label", ""),
                         "details": d.get("details", {}), "checked_at": d.get("checked_at"),
                         "last_used": d.get("last_used"), "fields": d.get("public", {})}
        elif server(tool):
            out[tool] = {"connected": True, "source": "server", "label": "Set up by your team on the server"}
        else:
            out[tool] = {"connected": False}
    return out
