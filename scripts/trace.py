#!/usr/bin/env python3
"""Read the local call logs (backend/logs, written by backend/app/trace.py). Plain Python, no setup.

  python3 scripts/trace.py                 list the calls that have a log, newest first, with an issue count
  python3 scripts/trace.py latest          the newest call as a timeline (what was said, done, seen, decided)
  python3 scripts/trace.py <sid> --check   only the problems the graders find (backend/evals/graders.py)
  python3 scripts/trace.py <sid> --llm     also every Claude round: the live prompt, what it wrote, its tool calls
  python3 scripts/trace.py <sid> --screen  also what the AI could see each time the screen changed
  python3 scripts/trace.py <sid> --json    the raw records

Old calls (before these logs): cd backend && .venv/bin/python -m evals.export_call <sid>  (makes <sid>.db.jsonl)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "backend" / "logs" / "sessions"
sys.path.insert(0, str(ROOT / "backend" / "evals"))
import graders  # noqa: E402

C = {"ai": "\033[36m", "customer": "\033[33m", "bad": "\033[31m", "dim": "\033[2m", "end": "\033[0m", "b": "\033[1m"}
if not sys.stdout.isatty():
    C = {k: "" for k in C}


def files() -> list[Path]:
    return sorted(LOGS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True) if LOGS.exists() else []


def find(sid: str) -> Path:
    fs = files()
    if sid == "latest":
        live = [f for f in fs if not f.name.endswith(".db.jsonl")]
        if not (live or fs):
            sys.exit("No logs yet: make a call (backend/logs/sessions is empty).")
        return (live or fs)[0]
    for name in (f"{sid}.jsonl", f"{sid}.db.jsonl"):
        if (LOGS / name).exists():
            return LOGS / name
    sys.exit(f"No log for {sid}. Old call? cd backend && .venv/bin/python -m evals.export_call {sid}")


def short(v, n=160) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def line(r: dict, t0: float, show_llm: bool, show_screen: bool) -> str | None:
    t = f"{r['ts'] - t0:7.1f}"
    k = r.get("kind")
    if k == "say":
        role = r.get("role")
        col = C["ai"] if role == "ai" else C["customer"]
        return f"{t} {col}{role.upper():<8}{C['end']} {r.get('text', '')}"
    if k == "event":
        d = r.get("data") or {}
        extra = f" {C['dim']}{short(d.get('args'), 140)}{C['end']}" if r.get("event") == "tool" and d.get("args") else ""
        return f"{t} {C['dim']}ev:{r.get('event', ''):<10}{C['end']} {short(r.get('text', ''), 150)}{extra}"
    if k == "act":
        dis = " [GREYED OUT]" if (r.get("data") or {}).get("disabled") else ""
        return f"{t} {C['dim']}act:{r.get('act', ''):<9}{C['end']} {short(r.get('text', ''), 150)}{dis}"
    if k == "decision":
        rest = {x: y for x, y in r.items() if x not in ("ts", "kind", "what")}
        return f"{t} {C['b']}decide:{r.get('what', '')}{C['end']} {short(rest, 170)}"
    if k == "tool":
        res = r.get("error") or r.get("result")
        return f"{t} {C['b']}tool:{r.get('name')}{C['end']} {short(r.get('args'), 120)} -> {short(res, 120)}" \
               f" ({r.get('ms')} ms)"
    if k == "llm" and show_llm:
        if r.get("phase") == "request":
            msgs = r.get("messages") or []
            last = msgs[-1]["content"] if msgs else []
            said = " | ".join(b.get("text", "") for b in last if b.get("type") == "text")
            out = f"{t} {C['b']}LLM ask r{r.get('round')}{C['end']} {short(said, 300)}"
            if r.get("round") == 0:
                out += "\n" + "\n".join("          | " + x for x in (r.get("live_prompt") or "").splitlines()[:60])
            return out
        if r.get("phase") == "response":
            parts = []
            for b in r.get("content") or []:
                if b.get("type") == "text":
                    parts.append(f"text: {b.get('text', '')}")
                elif b.get("type") == "tool_use":
                    parts.append(f"tool_use {b.get('name')}: {short(b.get('input'), 200)}")
            u = r.get("usage") or {}
            return (f"{t} {C['b']}LLM said r{r.get('round')}{C['end']} ({r.get('first_text_ms')}/{r.get('total_ms')} ms, "
                    f"{u.get('input_tokens')}+{u.get('cache_read_input_tokens') or 0}c in, {u.get('output_tokens')} out, "
                    f"{r.get('stop_reason')})\n" + "\n".join("          > " + p for p in parts) +
                    (f"\n          spoken: {r.get('spoken')!r}" if r.get("spoken") else ""))
        return f"{t} {C['bad']}LLM {r.get('phase')}{C['end']} {short({x: y for x, y in r.items() if x not in ('ts', 'kind')})}"
    if k == "llm_side" and show_llm:
        return f"{t} {C['b']}LLM side:{r.get('purpose')}{C['end']} -> {short(r.get('output') or r.get('error'), 220)}"
    if k == "screen" and show_screen:
        head = f"{r.get('title', '')} {r.get('url', '')}".strip()
        body = "\n".join("          : " + x for x in (r.get("text") or "").splitlines()[:40])
        return f"{t} {C['dim']}screen ({r.get('source')}){C['end']} {head}\n{body}"
    if k == "call_start":
        return f"{t} {C['b']}call{C['end']} {r.get('customer')} · {r.get('pack')} · guide {r.get('guide')} · " \
               f"{len(r.get('steps') or [])} steps · {r.get('language') or 'auto'}"
    return None


def show_issues(issues: list[dict]) -> None:
    if not issues:
        print(f"{C['b']}No problems found by the graders.{C['end']}")
        return
    print(f"{C['bad']}{C['b']}{len(issues)} problems:{C['end']} {graders.summary(issues)}")
    for i in issues:
        mark = "!!" if i.get("severity") == "high" else " ?"
        print(f"  {i['t']:7.1f} {mark} {C['bad']}{i['check']:<19}{C['end']} {i['message']}")
    print(f"  {C['dim']}!! = wrong for sure   ? = worth a look (may be fine){C['end']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sid", nargs="?")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--screen", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not a.sid:
        fs = files()
        if not fs:
            print("No logs yet (backend/logs/sessions). They're written during calls.")
        for f in fs[:30]:
            recs = graders.load(f)
            start = next((r for r in recs if r.get("kind") == "call_start"), {})
            turns = sum(1 for r in recs if r.get("kind") == "say")
            n = len(graders.grade(recs))
            when = time.strftime("%m-%d %H:%M", time.localtime(recs[0]["ts"])) if recs else ""
            print(f"{f.name.split('.')[0]:<10} {when}  {start.get('customer', ''):<10} {start.get('pack', ''):<14} "
                  f"{turns:>4} lines  {n:>3} problems  {'(from MongoDB)' if f.name.endswith('.db.jsonl') else ''}")
        return
    path = find(a.sid)
    recs = graders.load(path)
    if a.json:
        for r in recs:
            print(json.dumps(r, ensure_ascii=False))
        return
    print(f"{C['b']}{path.name}{C['end']} ({len(recs)} records)")
    issues = graders.grade(recs)
    if not a.check:
        t0 = next((r["ts"] for r in recs if r.get("kind") == "call_start"), recs[0]["ts"] if recs else 0)
        bad = {}
        for i in issues:
            bad.setdefault(i["t"], []).append(i)
        for r in recs:
            out = line(r, t0, a.llm, a.screen)
            if out:
                print(out)
                for i in bad.pop(round(r["ts"] - t0, 1), []) if r.get("kind") == "say" else []:
                    print(f"        {C['bad']}^ {i['check']}: {i['message']}{C['end']}")
        print()
    show_issues(issues)


if __name__ == "__main__":
    main()
