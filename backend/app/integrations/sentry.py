"""Sentry: read this account's recent errors (for the investigator), and report errors from the demo product.

Reading uses the REST API with an auth token (scope: project:read / event:read):
  GET {api}/api/0/projects/{org}/{project}/issues/?query=account:<id>&statsPeriod=24h
Reporting uses the DSN and Sentry's envelope endpoint (no SDK needed):
  POST https://<host>/api/<project_id>/envelope/
"""
import json
import time
import uuid
from urllib.parse import urlparse

import httpx

from ..config import get_settings
from . import connections
from .common import not_connected


def connected() -> bool:
    s = get_settings()
    return bool(s.sentry_auth_token and s.sentry_org and s.sentry_project)


async def account_errors(account: str, hours: int = 24, query: str = "", sid: str | None = None) -> dict:
    """Unresolved issues tagged with this account (plus optional free text), newest first.
    sid: the call, so its workspace's own Sentry is used when it connected one (connections.config)."""
    q = " ".join(x for x in (f"account:{account}" if account else "", "is:unresolved", query) if x)
    cfg = await connections.config("sentry", sid)
    if not cfg:
        return not_connected("sentry", {"query": q})
    url = f"{cfg['api_url'].rstrip('/')}/api/0/projects/{cfg['org']}/{cfg['project']}/issues/"
    async with httpx.AsyncClient(timeout=12) as c:
        r = await c.get(url, params={"query": q, "statsPeriod": f"{min(hours, 24 * 14)}h", "limit": 5},
                        headers={"Authorization": f"Bearer {cfg['auth_token']}"})
    if r.status_code >= 400:
        return {"ok": False, "error": f"Sentry {r.status_code}: {r.text[:200]}"}
    issues = [{"title": i.get("title"), "culprit": i.get("culprit"), "count": i.get("count"),
               "first_seen": i.get("firstSeen"), "last_seen": i.get("lastSeen"), "status": i.get("status"),
               "url": i.get("permalink")} for i in r.json()]
    return {"ok": True, "query": q, "issues": issues}


def _dsn_parts(dsn: str) -> tuple[str, str, str] | None:
    u = urlparse(dsn or "")
    if not (u.scheme and u.username and u.hostname and u.path.strip("/")):
        return None
    host = u.hostname + (f":{u.port}" if u.port else "")
    return f"{u.scheme}://{host}", u.username, u.path.strip("/")


async def report_error(message: str, account: str, extra: dict | None = None) -> dict:
    """Send one error event (used by the demo product when an invoice can't be delivered)."""
    s = get_settings()
    parts = _dsn_parts(s.sentry_dsn)
    if not parts:
        return not_connected("sentry", {"message": message})
    base, key, project_id = parts
    event_id = uuid.uuid4().hex
    event = {"event_id": event_id, "timestamp": time.time(), "platform": "python", "level": "error",
             "logger": "invoiceflow", "message": {"formatted": message}, "tags": {"account": account, "app": "invoiceflow"},
             "extra": extra or {}}
    body = "\n".join([json.dumps({"event_id": event_id, "dsn": s.sentry_dsn}), json.dumps({"type": "event"}),
                      json.dumps(event)])
    auth = f"Sentry sentry_version=7, sentry_key={key}, sentry_client=implementai/1.0"
    async with httpx.AsyncClient(timeout=8) as c:
        r = await c.post(f"{base}/api/{project_id}/envelope/", content=body,
                         headers={"X-Sentry-Auth": auth, "Content-Type": "application/x-sentry-envelope"})
    return {"ok": r.status_code < 300, "status": r.status_code}
