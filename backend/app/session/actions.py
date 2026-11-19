"""What the customer did in this call: the AI's short-term memory of their actions.

The extension reports everything a person watching over their shoulder would notice: a tab opened, closed or switched
to, a page address changing, a click (on what), typing into a field (once they pause), a dropdown or switch changed,
a popup opening, the mouse resting on the button we pointed at. This module keeps those as a short timeline:
- for the prompt ("12 s ago: closed the tab 'Agent Analytics'"), so Claude knows what happened without asking,
- for the open-tabs list (like Claude in Chrome's tab context), so it can name the tab to go to,
- and as normalized events for the matcher (session/expect.py), which reacts the moment an instruction is done.

Kept in memory (fast) and in MongoDB `actions` with a one-day expiry (temporary, for the specialist and reports).
Typed values are masked like screen text (vision/redact.py) before they are kept or shown.
"""
import logging
import re
import time
from collections import deque
from urllib.parse import urlparse

from ..db import get_db
from ..vision import redact
from ..ws import fire, hub

log = logging.getLogger("actions")
KEEP = 60                   # events per session in memory
TTL_S = 24 * 3600           # MongoDB copy expires after a day
DEDUPE_S = 0.3
TYPING_MERGE_S = 20         # typing in the same field again within this time replaces the earlier entry

_OURS = re.compile(r"/(meet|agent|expert|teach|oncall)/")


class _Mem:
    def __init__(self) -> None:
        self.events: deque[dict] = deque(maxlen=KEEP)
        self.tabs: dict[int, dict] = {}       # tab id -> {id, title, url, active, window, index}
        self.closed: dict[int, dict] = {}     # recently closed tabs (their last title/url)
        self.active: int | None = None
        self.last_at = 0.0                    # last real action (not a page load)
        self.busy_since = 0.0                 # their hand is on the mouse / keyboard since (0 = not now)
        self.idle_at = 0.0                    # when it last left


_mem: dict[str, _Mem] = {}


def mem(sid: str) -> _Mem:
    if sid not in _mem:
        _mem[sid] = _Mem()
    return _mem[sid]


def forget(sid: str) -> None:
    _mem.pop(sid, None)


def last_action_at(sid: str) -> float:
    return mem(sid).last_at


def busy(sid: str) -> bool:
    """Is their hand on the mouse or keyboard right now? (the extension says when it starts and when it stops)"""
    m = mem(sid)
    return m.busy_since > m.idle_at and time.time() - m.busy_since < 60


REAL = ("click", "typed", "choose", "toggle", "tab", "dialog")


def since(sid: str, t: float) -> list[str]:
    """What they did after time t (clicks, typing, choices, tabs, popups), oldest first."""
    return [e["text"] for e in mem(sid).events if e["ts"] > t and e["kind"] in REAL]


def _clean(s, n: int = 80) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


# The extension flashes a tab's title ("🔴 👉 CLICK THIS TAB") to show which tab to go to. That's our own marker, not
# the tab's name: seen live, it reached the AI's tab list and it said 'Click the red "CLICK THIS TAB" button'.
_FLASH = re.compile(r"^\s*(?:🔴|👉|✕|❌)|CLICK THIS TAB|CLOSE THIS TAB", re.I)


def _title(m, tid, raw) -> str:
    """The tab's real title: the flash marker is replaced by the last real title we knew (or '' for 'unknown')."""
    t = _clean(raw, 120)
    if not _FLASH.search(t):
        return t
    old = ((m.tabs.get(tid) or m.closed.get(tid) or {}) if isinstance(tid, int) else {}).get("title", "")
    return old if old and not _FLASH.search(old) else ""


def short_url(url: str) -> str:
    """'https://console.agora.io/v2/agents/123?tab=models' -> 'console.agora.io/v2/agents/123'."""
    try:
        u = urlparse(url or "")
    except ValueError:
        return _clean(url, 60)
    host = (u.netloc or "").removeprefix("www.")
    path = u.path.rstrip("/")
    return _clean(host + (path if len(path) < 40 else path[:40] + "…"), 70)


def tab_name(tab: dict | None) -> str:
    if not tab:
        return "a tab"
    if _OURS.search(tab.get("url") or ""):
        return "the meeting tab"
    return _clean(tab.get("title"), 50) or short_url(tab.get("url", "")) or "a tab"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9@.]", "", (s or "").lower())


def tab_matches(tab: dict | None, match: str) -> bool:
    """Does this tab fit a description ('Murf', 'murf.ai', 'Agent Analytics', 'agora console|console.agora.io')?"""
    if not tab or not match:
        return False
    hay = _norm((tab.get("title") or "") + " " + (tab.get("url") or ""))
    return any(_norm(alt) and _norm(alt) in hay for alt in match.split("|"))


# ---------------- recording ----------------

async def record(sid: str, kind: str, text: str, data: dict | None = None, real: bool = True) -> dict | None:
    """Add one entry to the timeline. real=False for things that aren't the customer's own doing (page loads)."""
    m = mem(sid)
    now = time.time()
    ev = {"ts": now, "kind": kind, "text": text, "data": data or {}}
    if m.events:
        last = m.events[-1]
        if last["kind"] == kind and last["text"] == text and now - last["ts"] < DEDUPE_S:
            return None
        if kind == "typed" and last["kind"] == "typed" and now - last["ts"] < TYPING_MERGE_S and \
                last["data"].get("field") == ev["data"].get("field"):
            m.events.pop()                    # still the same field: keep only what they ended up with
    m.events.append(ev)
    from .. import trace  # local import: keeps this module light
    trace.write(sid, "act", act=kind, text=text, data=data or {}, real=real)
    if real:
        m.last_at = now
    fire(_persist(sid, ev))
    await hub.publish(sid, "action", ev)
    return ev


async def _persist(sid: str, ev: dict) -> None:
    try:
        await get_db().actions.insert_one({"session_id": sid, **ev, "expire_at": _expire()})
    except Exception as e:  # memory is a nice-to-have; never break the call over it
        log.warning("could not store action: %s", e)


def _expire():
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone.utc) + timedelta(seconds=TTL_S)


# ---------------- tabs (from the extension's background worker) ----------------

def on_tabs(sid: str, tabs: list) -> None:
    """The full list of open tabs (sent after every change). Kept as the 'open tabs' fact for the AI."""
    m = mem(sid)
    fresh: dict[int, dict] = {}
    for t in tabs[:60]:
        if not isinstance(t, dict) or not isinstance(t.get("id"), int):
            continue
        fresh[t["id"]] = {"id": t["id"], "title": _title(m, t["id"], t.get("title")), "url": str(t.get("url") or "")[:400],
                          "active": bool(t.get("active")), "window": t.get("windowId"), "index": t.get("index", 0)}
        if t.get("active") and t.get("focused", True):
            m.active = t["id"]
    for tid, old in m.tabs.items():
        if tid not in fresh:
            m.closed[tid] = old
    m.tabs = fresh


async def on_tab(sid: str, msg: dict) -> dict | None:
    """One tab event. Returns the normalized event for the matcher (or None)."""
    m = mem(sid)
    kind = msg.get("kind")
    tid = msg.get("tabId")
    info = {"id": tid, "title": _title(m, tid, msg.get("title")), "url": str(msg.get("url") or "")[:400]}
    known = m.tabs.get(tid) if isinstance(tid, int) else None
    if kind == "removed":
        tab = known or m.closed.get(tid) or info
        if isinstance(tid, int):
            m.closed[tid] = tab
            m.tabs.pop(tid, None)
        if msg.get("isWindowClosing"):
            await record(sid, "tab", f"closed a whole window (with {tab_name(tab)})", {"tab": tab})
        else:
            await record(sid, "tab", f"closed the tab '{tab_name(tab)}'", {"tab": tab})
        return {"type": "tab_closed", "tab": tab}
    if kind == "created":
        if isinstance(tid, int):
            m.tabs[tid] = {**info, "active": False, "window": msg.get("windowId"), "index": msg.get("index", 0)}
        await record(sid, "tab", "opened a new tab", {"tab": info})
        return {"type": "tab_created", "tab": info}
    if kind == "activated":
        tab = {**(known or {}), **{k: v for k, v in info.items() if v}}
        if isinstance(tid, int):
            for t in m.tabs.values():
                if t.get("window") == tab.get("window"):
                    t["active"] = False
            m.tabs[tid] = {**tab, "active": True}
            m.active = tid
        await record(sid, "tab", f"switched to the tab '{tab_name(tab)}'", {"tab": tab})
        return {"type": "tab_active", "tab": tab}
    if kind == "url":
        old = (known or {}).get("url", "")
        tab = {**(known or {}), **{k: v for k, v in info.items() if v}}
        if isinstance(tid, int):
            m.tabs[tid] = {**(known or {}), **tab}
        if short_url(old) != short_url(tab.get("url", "")):
            # A page change in a tab: the customer's click usually caused it, but the load itself isn't an action.
            await record(sid, "page", f"{tab_name(tab)} opened {short_url(tab.get('url', ''))}", {"tab": tab}, real=False)
        return {"type": "url", "tab": tab, "active": tid == m.active}
    if kind == "focus":
        if msg.get("windowId", -1) == -1:
            await record(sid, "focus", "left the browser (another app is in front)", real=False)
            return {"type": "blur"}
        return None
    return None


def active_tab(sid: str) -> dict | None:
    m = mem(sid)
    return m.tabs.get(m.active) if m.active is not None else None


def find_tab(sid: str, match: str) -> dict | None:
    for t in mem(sid).tabs.values():
        if tab_matches(t, match) and not _OURS.search(t.get("url") or ""):
            return t
    return None


def tabs_known(sid: str) -> bool:
    return bool(mem(sid).tabs)


# ---------------- page actions (from the content script) ----------------

def _masked(value: str) -> str:
    text, _ = redact.mask_text(_clean(value, 80))
    return text


async def on_act(sid: str, msg: dict) -> dict | None:
    """A click, typing, a choice... Returns the normalized event for the matcher."""
    kind = msg.get("kind")
    label = _clean(msg.get("label"), 80)
    where = tab_name(active_tab(sid)) if active_tab(sid) else ""
    on = f" ({where})" if where and where != "a tab" else ""
    if kind == "click":
        role = _clean(msg.get("role"), 20)
        what = f"{role} " if role and role not in ("div", "span") else ""
        await record(sid, "click", f"clicked {what}'{label}'{on}", {"label": label, "nav": bool(msg.get("nav")), "role": role})
        return {"type": "click", "label": label, "nav": bool(msg.get("nav"))}
    if kind == "typed":
        field = _clean(msg.get("field"), 60) or "a field"
        secret = bool(msg.get("secret"))
        value = "" if secret else _masked(msg.get("value", ""))
        shown = "(hidden)" if secret else (f"'{value}'" if value else "nothing (cleared it)")
        await record(sid, "typed", f"typed {shown} in '{field}'{on}", {"field": field, "value": value, "secret": secret})
        return {"type": "typed", "field": field, "value": value}
    if kind == "choose":
        field = _clean(msg.get("field"), 60) or "a dropdown"
        value = _masked(msg.get("value", ""))
        await record(sid, "choose", f"chose '{value}' in '{field}'{on}", {"field": field, "value": value})
        return {"type": "typed", "field": field, "value": value}
    if kind == "toggle":
        field = _clean(msg.get("field"), 60) or label or "a switch"
        state_ = "on" if msg.get("on") else "off"
        await record(sid, "toggle", f"turned '{field}' {state_}{on}", {"field": field, "on": bool(msg.get("on"))})
        return {"type": "click", "label": field, "nav": False}
    if kind == "busy":
        m = mem(sid)
        m.busy_since = time.time()
        return {"type": "busy"}
    if kind == "idle":
        mem(sid).idle_at = time.time()
        try:
            ms = int(msg.get("busy_ms") or 0)
        except (TypeError, ValueError):
            ms = 0
        return {"type": "idle", "busy_ms": max(0, min(ms, 600000))}
    if kind == "dialog":
        title = _clean(msg.get("title"), 60)
        if msg.get("open"):
            labels = [_clean(x, 60) for x in (msg.get("labels") or [])[:20] if isinstance(x, str) and x.strip()]
            await record(sid, "dialog", f"a popup opened{f': {title}' if title else ''}"
                                        + (f" (with {', '.join(repr(x) for x in labels[:6])})" if labels else ""),
                         {"title": title, "labels": labels}, real=False)
            return {"type": "dialog_open", "title": title, "labels": labels}
        await record(sid, "dialog", f"the popup closed{f' ({title})' if title else ''}", {"title": title})
        return {"type": "dialog_closed", "title": title}
    if kind == "hover_target":
        await record(sid, "hover", f"has the mouse on '{label}' (the button we pointed at) but hasn't clicked", {"label": label})
        return {"type": "hover_target", "label": label}
    return None


# ---------------- for the prompt and the specialist view ----------------

def _ago(s: float) -> str:
    s = max(0, int(s))
    return f"{s} s ago" if s < 90 else f"{s // 60} min ago"


def timeline(sid: str, n: int = 14, window_s: float = 120) -> list[str]:
    """The last couple of minutes of what they did (at most n entries), oldest first."""
    now = time.time()
    recent = [e for e in mem(sid).events if now - e["ts"] <= window_s][-n:]
    return [f"{_ago(now - e['ts'])}: {e['text']}" for e in recent]


def tabs_line(sid: str) -> str:
    m = mem(sid)
    if not m.tabs:
        return ""
    tabs = sorted(m.tabs.values(), key=lambda t: (str(t.get("window")), t.get("index", 0)))
    parts = []
    for i, t in enumerate(tabs[:12], 1):
        here = " (in front)" if t["id"] == m.active else ""
        parts.append(f"[{i}] {tab_name(t)}{here}")
    return " · ".join(parts)


def recent(sid: str, n: int = 30) -> list[dict]:
    return list(mem(sid).events)[-n:]
