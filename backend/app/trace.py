"""Local logs: everything that happens in a call, one JSON line per thing, so a bad call can be read back exactly.

  backend/logs/sessions/<sid>.jsonl   one file per call:
      say     a line said in the call (role ai/customer/expert) - from the transcript
      event   everything the specialist view shows (tool used, step done, waiting for, pointed at, errors ...)
      act     what the customer did (extension: clicks, typing (secrets masked), tabs, popups, pauses)
      screen  what the AI could see, each time it changed (the page's exact text from the extension, or OCR)
      llm     each Claude round: the live part of the prompt, the conversation it saw (images left out), what it
              wrote, its tool calls with their inputs, what was actually spoken, stop reason, tokens, timings
      tool    each tool call's input and result (or error)
  backend/logs/llm_aux.jsonl          structured side calls (ticket reading, plans, checks) with no session
  backend/logs/app.log                the server's own log lines (rotated)

Read them with `python3 scripts/trace.py` (list), `python3 scripts/trace.py latest` (timeline) or `--check` (the
same graders the evals use). The logs stay on this machine (backend/logs is git-ignored); screen text is the redacted
text the AI saw. Never raises: logging must not break a call. Off in tests unless trace.DIR is pointed somewhere.
"""
import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / "logs"
_lock = threading.Lock()
_screen_seen: dict[str, str] = {}
_active: dict[str, float] = {}       # sid -> last time something happened in the call itself (speech, events, Claude)
QUIET_S = 600                        # after this long with nothing in the call, pages and clicks aren't logged
log = logging.getLogger("trace")


def enabled() -> bool:
    if os.environ.get("TRACE", "").lower() in ("0", "false", "off", "no"):
        return False
    return "PYTEST_CURRENT_TEST" not in os.environ or os.environ.get("TRACE_IN_TESTS") == "1"


def _write(path: Path, rec: dict) -> None:
    line = json.dumps(rec, ensure_ascii=False, default=str)
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def write(sid: str | None, kind: str, **data) -> None:
    """Append one record to the call's log (or the side-call log when there's no session)."""
    if not enabled():
        return
    now = time.time()
    if sid and kind in ("act", "screen"):
        # The extension stays paired with the last meeting: after a call ends, what the customer browses must not
        # keep landing in that call's log (seen: 77 records of later browsing in 9234775d's log).
        if now - _active.get(sid, 0) > QUIET_S:
            return
    elif sid:
        _active[sid] = now
    try:
        rec = {"ts": round(now, 3), "kind": kind, **data}
        path = DIR / "sessions" / f"{sid}.jsonl" if sid else DIR / "llm_aux.jsonl"
        _write(path, rec if sid else {"sid": None, **rec})
    except Exception as e:  # never break a call over a log line
        log.warning("trace write failed: %s", e)


def screen(sid: str, source: str, text: str, title: str = "", url: str = "", extra: dict | None = None) -> None:
    """What the AI sees, logged only when it changed."""
    if not enabled() or not sid:
        return
    h = hashlib.md5(f"{title}|{url}|{text}".encode("utf-8", "ignore")).hexdigest()
    if _screen_seen.get(sid) == h:
        return
    _screen_seen[sid] = h
    write(sid, "screen", source=source, title=title[:200], url=url[:300], text=(text or "")[:4000], **(extra or {}))


def items_text(items: list[dict], limit: int = 4000) -> str:
    """A page snapshot as one line per item, with its state: 'Re-Publish Agent [button, disabled]'."""
    out = []
    for it in items or []:
        flags = [str(it[k]) for k in ("kind",) if it.get(k)]
        flags += [k for k in ("disabled", "checked", "heading", "required") if it.get(k)]
        if it.get("field"):
            flags.append(f"field={it['field']}")
        if it.get("has_value"):
            flags.append("filled")
        out.append(it.get("text", "") + (f" [{', '.join(flags)}]" if flags else ""))
    return "\n".join(out)[:limit]


def blocks(content) -> list:
    """Message content for the log: text kept, images replaced by a note, tool calls/results kept."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for b in content or []:
        if not isinstance(b, dict):
            b = b.model_dump() if hasattr(b, "model_dump") else {"type": "?", "repr": str(b)[:300]}
        t = b.get("type")
        if t == "image":
            out.append({"type": "image", "note": "(screenshot sent)"})
        elif t == "tool_result":
            c = b.get("content")
            out.append({"type": "tool_result", "tool_use_id": b.get("tool_use_id"), "is_error": b.get("is_error", False),
                        "content": c if isinstance(c, str) else blocks(c)})
        else:
            out.append({k: v for k, v in b.items() if k not in ("cache_control", "citations")})
    return out


def messages(convo: list[dict]) -> list[dict]:
    return [{"role": m.get("role"), "content": blocks(m.get("content"))} for m in convo]


def setup_file_logging() -> None:
    """The server's own log lines also go to backend/logs/app.log (5 x 5 MB)."""
    if not enabled():
        return
    from logging.handlers import RotatingFileHandler
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(DIR / "app.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(h)
    except OSError as e:
        log.warning("no file log: %s", e)
