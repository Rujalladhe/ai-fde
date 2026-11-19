"""Help before the ticket: the extension saw the customer stuck on a product page, and they said "Yes, help me".

The extension (extension/assist.js) watches pages of products we have a pack for, only while no call is open. Nothing
leaves the browser until the customer clicks "Yes, help me". It looks for three signs, like a person looking over
their shoulder:
  dead    - the same button clicked again and again, and nothing changes on the page (or it's greyed out)
  error   - an error message appears right after they do something, twice
  circles - they keep coming back to pages they've already seen (looking for something)

"Yes" opens GET /api/assist/start. That makes a meeting the way the home page does, with what was seen as the ticket
(so the guide that fixes it is picked before the call), then redirects to the meeting. The AI opens with what it saw:
  "Hi! I'm the InvoiceFlow AI support engineer. I noticed the error "Invoice failed: Sender domain not verified" came
   up 2 times when you clicked "Create and send", so I came to help. Is that the problem?"
The greeting is built here from facts, with no model, so it never says something the extension didn't see.
"""
import logging
import re
import time
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, RedirectResponse

from ..db import get_db
from . import state

router = APIRouter(tags=["assist"])
log = logging.getLogger("assist")

KINDS = ("dead", "error", "circles")
NONCE_TTL_S = 600
_nonces: dict[str, tuple[float, str]] = {}      # nonce -> (when, sid): a second "Yes" or a reload opens the same call


def _clean(text: str, limit: int) -> str:
    t = re.sub(r"\s+", " ", text or "").strip().strip("\"'“”")
    return (t[: limit - 1] + "…") if len(t) > limit else t


def _host(url: str) -> str:
    return (urlparse(url).netloc or "").lower()


def _matches(pack: dict, frontend_host: str) -> list[dict]:
    """Where this product lives: {"match", "same_origin"}. A relative product_url ("/app") lives on our own origin."""
    out = []
    pu = pack.get("product_url") or ""
    if pu.startswith("/"):
        out.append({"match": pu, "same_origin": True})
    elif _host(pu):
        out.append({"match": _host(pu), "same_origin": False})
    for a in pack.get("apps") or []:
        u = (a.get("url") or "").lower()
        if u and not any(m["match"] == u for m in out):
            out.append({"match": u, "same_origin": False})
    return out


async def _packs() -> list[dict]:
    return await get_db().packs.find({"sample": {"$ne": True}}).to_list(100)


def pack_for(packs: list[dict], url: str, frontend_origin: str) -> dict | None:
    """The pack whose product is at this address. A pack's own product_url wins over a pack that only lists it as one
    of its apps (murf.ai -> the Murf pack, not the Agora + Murf pack)."""
    u = urlparse(url or "")
    host, path = (u.netloc or "").lower(), u.path or "/"
    ours = _host(frontend_origin)
    for own_first in (True, False):
        for p in packs:
            ms = _matches(p, ours)
            for i, m in enumerate(ms):
                if own_first and i > 0:
                    break
                if m["same_origin"]:
                    if host == ours and (path == m["match"] or path.startswith(m["match"].rstrip("/") + "/")):
                        return p
                elif host and (host == m["match"] or host.endswith("." + m["match"]) or m["match"] in host + path):
                    return p
    return None


def describe(kind: str, label: str, error: str, count: int, pages: list[str], disabled: bool) -> str:
    """What the AI noticed, in plain spoken words (English; the greeting is translated with the rest)."""
    n = max(count, 2)
    if kind == "error":
        line = f'I noticed the error "{error}" came up {n} times' if error else f"I noticed an error came up {n} times"
        return line + (f' when you clicked "{label}"' if label else "")
    if kind == "dead":
        what = f'"{label}"' if label else "the same button"
        if disabled:
            return f"I noticed you clicked {what} {n} times, but it's greyed out"
        return f"I noticed you clicked {what} {n} times and nothing happened"
    shown = [p for p in pages if p][:3]
    if len(shown) >= 2:
        return f"I noticed you going back and forth between {', '.join(shown[:-1])} and {shown[-1]}"
    return "I noticed you going back and forth between the same pages"


def ticket_text(pack: dict, kind: str, line: str, title: str, url: str, clicks: list[str]) -> str:
    """The 'ticket' the ticket reader gets: what was seen, so it picks the guide that fixes it before the call."""
    path = urlparse(url).path or "/"
    seen = re.sub(r"^I noticed ", "", line)
    parts = [f"(Seen by the ImplementAI browser extension, not written by the customer.) On the {pack.get('name', '')} "
             f"page \"{title or path}\" ({path}): {seen}."]
    if kind == "circles":
        parts.append("They seem to be looking for something and didn't find it.")
    if clicks:
        parts.append("Their last clicks: " + ", ".join(f'"{c}"' for c in clicks) + ".")
    return " ".join(parts)


def greeting_line(sess: dict, pack: dict) -> str:
    """The AI's first words on a call it was invited to by the customer clicking "Yes, help me"."""
    n = sess.get("noticed") or {}
    name = sess.get("customer_name") or ""
    hi = "Hi!" if name in ("", "Customer") else f"Hi {name}!"
    ask = "What are you looking for?" if n.get("kind") == "circles" else "Is that the problem?"
    return f"{hi} I'm the {pack.get('name', '')} AI support engineer. {n.get('line', 'I noticed you were stuck')}, " \
           f"so I came to help. {ask}"


@router.get("/api/assist/sites")
async def sites():
    """Where the extension may offer help: only products we have a pack for (it caches this on our own pages)."""
    from ..config import get_settings
    ours = _host(get_settings().frontend_base_url)
    out = [{"pack_id": p["_id"], "name": p.get("name", ""), **m} for p in await _packs() for m in _matches(p, ours)]
    return JSONResponse({"sites": out}, headers={"Cache-Control": "no-store"})


@router.get("/api/assist/start")
async def start(kind: str = Query(...), url: str = Query(...), title: str = "", label: str = "", error: str = "",
                count: int = 2, pages: str = "", clicks: str = "", disabled: bool = False, lang: str = "",
                name: str = "", n: str = ""):
    """The customer clicked "Yes, help me": make the meeting (it knows what was seen) and go there."""
    if kind not in KINDS:
        raise HTTPException(400, "unknown kind")
    now = time.time()
    for k, (ts, _) in list(_nonces.items()):
        if now - ts > NONCE_TTL_S:
            _nonces.pop(k, None)
    nonce = _clean(n, 40)
    if nonce and nonce in _nonces and await state.get_session(_nonces[nonce][1]):
        return RedirectResponse(f"/meet/{_nonces[nonce][1]}", status_code=303)

    from ..config import get_settings
    pack = pack_for(await _packs(), url, get_settings().frontend_base_url)
    if not pack:
        raise HTTPException(404, "no product pack for this page")
    label, error, title = _clean(label, 60), _clean(error, 160), _clean(title, 80)
    page_list = [_clean(p, 40) for p in pages.split("|") if p.strip()][:4]
    click_list = [_clean(c, 40) for c in clicks.split("|") if c.strip()][-6:]
    count = max(2, min(int(count or 2), 20))
    line = describe(kind, label, error, count, page_list, disabled)
    text = ticket_text(pack, kind, line, title, url, click_list)

    from .routes import SessionIn, create            # the same path as "Create meeting link" on the home page
    made = await create(SessionIn(pack_id=pack["_id"], customer_name=_clean(name, 40) or "Customer",
                                  language=_clean(lang, 12) or None, ticket=text))
    sid = made["_id"]
    noticed = {"kind": kind, "line": line, "label": label, "error": error, "count": count, "pages": page_list,
               "url": _clean(url, 300), "title": title, "disabled": disabled, "ts": now}
    await state.update(sid, {"noticed": noticed}, publish=False)
    await state.add_event(sid, "noticed", f"👀 The extension saw the customer stuck before any ticket: {line}. "
                                          "They clicked \"Yes, help me\".", noticed)
    if nonce:
        _nonces[nonce] = (now, sid)
    log.info("assist %s: %s on %s (%s)", sid, kind, pack["_id"], line)
    return RedirectResponse(f"/meet/{sid}", status_code=303)
