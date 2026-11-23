"""Who may reach the backend through a public tunnel.

- Agora's cloud: /llm/* (meeting agent + phone agent), each protected by its own per-session secret.
- Team members' phones (the On-call page): everything else, but only with the team key
  (header X-Team-Key, or ?key= for websockets and images). Local requests need nothing.
- People who signed in on the public link (accounts.py, header X-Auth-Token or ?auth=): the onboarding, their own
  calls, and what the meeting page reads.

A request is "public" if it came through Cloudflare (it carries cf-connecting-ip, which Cloudflare always sets
and remote clients can't remove) or names a public host. The frontend dev server proxies phone requests to us
with Host=localhost, so the Cloudflare header is the reliable signal.
"""
import hmac

from .config import get_settings


def is_public(headers) -> bool:
    if headers.get("cf-connecting-ip") or headers.get("cf-ray"):
        return True
    s = get_settings()
    host = (headers.get("host") or "").split(":")[0].lower()
    if host.endswith(".trycloudflare.com"):
        return True
    return any(url and host and host in url.lower() for url in (s.public_base_url, s.frontend_public_url))


def team_key_ok(supplied: str | None) -> bool:
    key = get_settings().team_key
    # Bytes, not str: compare_digest raises on non-ASCII text, and a link copied with "…" in it made every
    # On-call socket a 500 instead of a refusal.
    return bool(key) and bool(supplied) and hmac.compare_digest(key.encode(), supplied.encode())


def allowed(headers, path: str, query_key: str | None) -> bool:
    if not is_public(headers):
        return True
    if path.startswith("/llm/"):
        return True
    return team_key_ok(headers.get("x-team-key")) or team_key_ok(query_key)


async def allowed_async(headers, path: str, query_key: str | None, query_auth: str | None = None, method: str = "GET") -> bool:
    """allowed(), plus people who signed in on the public link (accounts.visitor_allowed: their own calls only)."""
    if allowed(headers, path, query_key):
        return True
    from .accounts import visitor_allowed
    return await visitor_allowed(headers.get("x-auth-token") or query_auth, path, method)
