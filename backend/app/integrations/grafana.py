"""Grafana Loki logs: read this account's recent log lines (investigator) and push log lines (demo product).

Reading goes through Grafana's datasource proxy with a service-account token (Viewer):
  GET {GRAFANA_URL}/api/datasources/proxy/uid/{GRAFANA_LOKI_UID}/loki/api/v1/query_range
Pushing goes straight to Loki (Grafana Cloud: the 'Send logs' URL, user id and an access-policy token):
  POST {LOKI_PUSH_URL}   (…/loki/api/v1/push)
"""
import json
import time

import httpx

from ..config import get_settings
from . import connections
from .common import not_connected


def connected() -> bool:
    s = get_settings()
    return bool(s.grafana_url and s.grafana_token and s.grafana_loki_uid)


def logql(account: str, app: str = "invoiceflow", contains: str = "", selector: str = "") -> str:
    """selector: the workspace's own log stream ({app="their-app"}); default: the demo product's."""
    q = selector or f'{{app="{app}"}}'
    for needle in (account, contains):
        if needle:
            q += f' |= "{needle.replace(chr(34), "")}"'
    return q


async def account_logs(account: str, minutes: int = 60, contains: str = "", limit: int = 30,
                       sid: str | None = None) -> dict:
    """sid: the call, so its workspace's own Grafana (and log stream) is used when it connected one."""
    cfg = await connections.config("grafana", sid)
    q = logql(account, contains=contains, selector=(cfg or {}).get("selector") or "")
    if not cfg:
        return not_connected("grafana", {"logql": q})
    end = time.time_ns()
    start = end - minutes * 60 * 1_000_000_000
    url = f"{cfg['url'].rstrip('/')}/api/datasources/proxy/uid/{cfg['loki_uid']}/loki/api/v1/query_range"
    async with httpx.AsyncClient(timeout=12) as c:
        r = await c.get(url, params={"query": q, "start": start, "end": end, "limit": limit, "direction": "backward"},
                        headers={"Authorization": f"Bearer {cfg['token']}"})
    if r.status_code >= 400:
        return {"ok": False, "error": f"Grafana {r.status_code}: {r.text[:200]}"}
    lines = []
    for stream in r.json().get("data", {}).get("result", []):
        for ts, line in stream.get("values", []):
            lines.append({"ts": int(ts) / 1e9, "line": line[:400], "labels": stream.get("stream", {})})
    lines.sort(key=lambda x: -x["ts"])
    return {"ok": True, "logql": q, "lines": lines[:limit]}


async def push_log(line: str, account: str, level: str = "error", app: str = "invoiceflow") -> dict:
    s = get_settings()
    if not (s.loki_push_url and s.loki_user and s.loki_token):
        return not_connected("loki", {"line": line})
    body = {"streams": [{"stream": {"app": app, "account": account, "level": level},
                         "values": [[str(time.time_ns()), line]]}]}
    async with httpx.AsyncClient(timeout=8, auth=(s.loki_user, s.loki_token)) as c:
        r = await c.post(s.loki_push_url, content=json.dumps(body), headers={"Content-Type": "application/json"})
    return {"ok": r.status_code < 300, "status": r.status_code}
