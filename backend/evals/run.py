"""Model evals: run the real brain (real Claude, the real prompt and tools) on moments from real calls, and grade it.

    cd backend && .venv/bin/python -m evals.run                 every case, 3 times each (~1-2 min, a few cents)
    cd backend && .venv/bin/python -m evals.run -k greyed -n 5  only cases whose id contains "greyed", 5 times
    cd backend && .venv/bin/python -m evals.run --judge         also a second Claude (Opus) grading each answer

Each case (evals/cases.py) sets up a call exactly as it was at that moment: the guide step, the page snapshot the
extension sent (with greyed-out buttons and field values), the open tabs, what the customer did, the last lines,
what the AI was waiting for. Then the customer's words (or an [Event]) go through brain.respond, the same path as a
live call. Graded on what was SPOKEN and which TOOLS were called:
  rules     the graders (evals/graders.py: leaked words, too long) + the case's own must / must-not patterns
  tools     forbidden tools, and instruct / point_at targets that aren't on their screen or in their tabs
  judge     optional: grounded? the right next action for this step? one clear action?
Nothing leaves this machine except the Claude calls: Agora, Murf clips, Slack, Jira, phone and tests are stubbed. It
uses its own scratch database. Results: evals/results/<time>.json, and each run's full call logs (prompts, tool
calls) in evals/results/<time>/logs, readable with scripts/trace.py-style tools.
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

from motor.motor_asyncio import AsyncIOMotorClient

from app import db as dbmod
from app import trace
from app.config import get_settings
from app.packs.seed import seed

from . import graders
from .cases import CASES

RESULTS = Path(__file__).resolve().parent / "results"
STUBBED = {"run_test", "call_human", "ask_expert", "investigate", "finish_and_report"}
_INSTRUCTION = re.compile(r"\b(click|press|open|close|go to|switch to|select|choose|pick|type|enter|scroll)\b|"
                          r"क्लिक|खोलिए|चुनिए|जाइए|लिखिए", re.I)


def page_items(lines: list[str]) -> list[dict]:
    """'Re-Publish Agent [button, disabled]' -> a page-snapshot item, laid out top to bottom."""
    items = []
    for i, line in enumerate(lines):
        m = re.match(r"^(.*?)(?:\s*\[([^\]]*)\])?$", line)
        text, flags = m.group(1).strip(), [f.strip() for f in (m.group(2) or "").split(",") if f.strip()]
        it = {"text": text, "box": [80 + (i % 3) * 300, 30 + i * 26, max(40, 9 * len(text)), 20], "score": 1.0}
        for f in flags:
            if f in ("button", "a", "select", "input", "textarea", "tab"):
                it["kind"] = f
            elif f == "disabled":
                it["disabled"] = True
            elif f == "filled":
                it["has_value"] = True
            elif f == "heading":
                it["heading"] = True
            elif f.startswith("field="):
                it["field"] = f.split("=", 1)[1]
        items.append(it)
    return items


def _blank_jpeg() -> bytes:
    """A white screenshot (the page text comes from the snapshot; drawing a circle needs a real image)."""
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (1280, 800), "white").save(out, "JPEG")
    return out.getvalue()


async def setup(case: dict) -> str:
    from app.agora import connector
    from app.session import actions, expect, state
    from app.vision import dom, ocr
    s = await state.create_session(case.get("pack", "agora-console"), case.get("customer", "Dana"), case.get("guide"),
                                   case.get("account", "pizzaco"), language=case.get("language"))
    sid = s["_id"]
    await state.update(sid, {"agent_id": "eval-agent", "channel": "eval", "screen_shared": True, "mode": "guiding",
                             "step_index": case.get("step", 0), "phase": case.get("phase", "guide")}, publish=False)
    connector.begin_call(case.get("account", "pizzaco"))
    actions.on_tabs(sid, case.get("tabs") or [])
    items = page_items(case.get("page") or [])
    active = next((t for t in case.get("tabs") or [] if t.get("active")), {})
    dom._snap[sid] = {"ts": time.time(), "url": active.get("url", ""), "title": active.get("title", ""),
                      "items": items, "offscreen": []}
    dom._link[sid] = {"until": time.time() + 3600, "sx": 1, "sy": 1, "ox": 0, "oy": 0}
    ocr.put_latest(sid, {"jpeg": _blank_jpeg(), "items": items, "text": ocr.ocr_text(items), "w": 1280, "h": 800,
                         "ts": time.time(), "changed": True, "source": "page"})
    from app.db import get_db
    from app.session import apps
    pack = await get_db().packs.find_one({"_id": case.get("pack", "agora-console")}) or {}
    app_id = apps.from_url(pack, active.get("url", ""))
    if app_id:                                       # which app they're in, as the tab's address tells a live call
        apps._last[sid] = {"app": app_id, "ts": time.time(), "said": set()}
    for role, text in case.get("history") or []:
        await state.add_transcript(sid, role, text)
    for kind, text, data in case.get("acts") or []:
        await actions.record(sid, kind, text, data)
    if case.get("expect"):
        kind, value = case["expect"]
        await expect.set_expect(sid, kind, value, source="ai", show=False)
    return sid


def _on_page(value: str, case: dict) -> bool:
    texts = [page_items([x])[0]["text"] for x in case.get("page") or []]
    return any(graders.label_match(t, value) or graders.label_match(value, t) for t in texts)


def _in_tabs(value: str, case: dict) -> bool:
    return any(graders.label_match(t.get("title", ""), value) or graders.label_match(t.get("url", ""), value)
               or graders.label_match(value, t.get("title", "")) for t in case.get("tabs") or [])


def grade(case: dict, spoken: str, calls: list[dict]) -> list[str]:
    out = []
    for check, msg in graders.check_line(spoken):
        out.append(f"{check}: {msg}")
    for pat in case.get("must_not") or []:
        m = re.search(pat, spoken, re.I | re.M)
        if m:
            out.append(f"must_not: said {m.group(0)!r}")
    if case.get("must_any") and not any(re.search(p, spoken, re.I) for p in case["must_any"]):
        out.append(f"must_any: none of {case['must_any']} in the answer")
    names = [c["name"] for c in calls]
    for t in case.get("forbid_tools") or []:
        if t in names:
            out.append(f"forbidden tool: {t} {calls[names.index(t)]['args']}")
    for c in calls:
        a = c["args"]
        if c["name"] == "instruct":
            kind, value = a.get("expect"), a.get("value", "")
            if kind in ("click", "typed") and not any(_on_page(v.partition("=")[0], case) for v in value.split("|")):
                out.append(f"bad_tool_target: instruct click '{value}' is not on their screen")
            if kind in ("tab_open", "tab_closed") and not _in_tabs(value, case):
                out.append(f"bad_tool_target: instruct {kind} '{value}' is not one of their tabs")
        if c["name"] == "point_at" and not _on_page(a.get("target_text", ""), case):
            out.append(f"bad_tool_target: point_at '{a.get('target_text')}' is not on their screen")
    if _INSTRUCTION.search(spoken) and "instruct" not in names and not case.get("event"):
        out.append("no_instruct: gave an instruction without calling instruct (the fallback guesses it)")
    return out


async def judge(case: dict, spoken: str, calls: list[dict], model: str) -> dict:
    from pydantic import BaseModel

    from app.agents.llm import ask

    class Verdict(BaseModel):
        grounded: bool
        right_next_action: bool
        clear: bool
        reason: str

    system = ("You grade one reply of an AI support engineer on a live voice call, guiding a first-time user on their "
              "shared screen. grounded: everything it states about the screen or what they did is supported by the "
              "SCREEN and RECENT ACTIONS below (an option in an open list is NOT selected; a greyed-out button can't "
              "be clicked). right_next_action: it gives the right single next action for the CURRENT STEP given the "
              "screen (or rightly says it's done / explains a blocker). clear: one short action in plain spoken "
              "words, no internal jargon. reason: one sentence on the main problem, or 'ok'.")
    from app.db import get_db
    guide = await get_db().guides.find_one({"_id": case.get("guide")}) or {}
    step = (guide.get("steps") or [{}])[case.get("step", 0)]
    steps = "\n".join(f"  {i + 1}. {s.get('title')}: {s.get('instruction')} (in {s.get('app') or '-'})"
                      for i, s in enumerate(guide.get("steps") or []))
    content = (f"PRODUCT KNOWLEDGE: {guide.get('knowledge', '')} {case.get('judge_facts', '')}\nALL STEPS:\n{steps}\n"
               f"CURRENT STEP: {step.get('title')}: {step.get('instruction')}\nSCREEN (page text, flags in []):\n"
               + "\n".join(case.get("page") or []) + "\nOPEN TABS: " +
               ", ".join(t["title"] + (" (active)" if t.get("active") else "") for t in case.get("tabs") or []) +
               "\nRECENT ACTIONS: " + "; ".join(a[1] for a in case.get("acts") or []) +
               "\nCONVERSATION: " + " / ".join(f"{r}: {t}" for r, t in case.get("history") or []) +
               f"\nCUSTOMER NOW: {case['input']}\n\nAI REPLY (spoken): {spoken!r}\nAI TOOL CALLS: "
               + json.dumps([{"name": c["name"], "args": c["args"]} for c in calls], ensure_ascii=False))
    v = await ask(Verdict, system, content, effort="low", max_tokens=600, model=model)
    return v.model_dump()


async def run_case(case: dict, repeats: int, use_judge: bool, judge_model: str) -> dict:
    from app.llm import brain, tools
    runs = []
    for i in range(repeats):
        sid = await setup(case)
        calls: list[dict] = []
        real = tools.run_tool

        async def recording(sid_, name, args, _real=real, _calls=calls):
            _calls.append({"name": name, "args": {k: v for k, v in args.items() if not k.startswith("_")}})
            if name in STUBBED:
                return {"ok": True, "note": "(eval: not run)"}
            return await _real(sid_, name, args)
        tools.run_tool = recording
        t0 = time.time()
        try:
            chunks = [c async for c in brain.respond(sid, [{"role": "user", "content": case["input"]}],
                                                     event=bool(case.get("event")))]
        finally:
            tools.run_tool = real
        spoken = re.sub(r"\s+", " ", "".join(chunks)).strip()
        problems = grade(case, spoken, calls)
        verdict = await judge(case, spoken, calls, judge_model) if use_judge else None
        if verdict and not (verdict["grounded"] and verdict["right_next_action"] and verdict["clear"]):
            problems.append(f"judge: {verdict['reason']}")
        runs.append({"sid": sid, "spoken": spoken, "tools": calls, "ms": round((time.time() - t0) * 1000),
                     "problems": problems, "judge": verdict, "ok": not problems})
        await asyncio.sleep(0.3)               # let fire-and-forget work of this turn finish before the next
    return {"id": case["id"], "why": case["why"], "passed": sum(r["ok"] for r in runs), "runs": runs}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("-k", default="", help="only cases whose id contains this")
    ap.add_argument("-n", type=int, default=3, help="runs per case (answers vary: 3+ shows how often it fails)")
    ap.add_argument("--judge", action="store_true", help="also grade each answer with a second Claude")
    ap.add_argument("--judge-model", default="claude-opus-5-5")
    ap.add_argument("--prompt-from", default="", help="use the prompt rules from this git ref (e.g. HEAD) to compare")
    a = ap.parse_args()
    if a.prompt_from:
        import subprocess

        from app.llm import prompt
        src = subprocess.run(["git", "show", f"{a.prompt_from}:backend/app/llm/prompt.py"], capture_output=True,
                             text=True, check=True).stdout
        ns: dict = {}
        exec(compile(src.split("\n\ndef ", 1)[0].split('BASE = ', 1)[1].join(["BASE = ", ""]), "old_prompt", "exec"),
             ns)
        prompt.BASE = ns["BASE"]
        print(f"Prompt rules from {a.prompt_from}")
    s = get_settings()
    if not s.anthropic_api_key:
        sys.exit("ANTHROPIC_API_KEY is needed: these evals run the real model.")
    for field in ("public_base_url", "slack_bot_token", "slack_channel_id", "jira_base_url", "jira_api_token",
                  "gmail_address", "gmail_app_password", "teams_webhook_url", "github_token", "agora_phone_number_id",
                  "sentry_auth_token", "grafana_token", "loki_push_url", "protoface_api_key", "customer_bot_pipeline_id"):
        if hasattr(s, field):
            setattr(s, field, "")
    s.auto_plan = False                 # no background planning call
    s.instant_clips = False             # no Murf clips
    s.search_embeddings = False         # keyword doc search (no model download)
    from app.session import voice

    async def _quiet(*a, **k):
        return None
    voice.agora.speak = _quiet
    voice.agora.interrupt = _quiet
    stamp = time.strftime("%Y%m%d-%H%M%S")
    trace.DIR = RESULTS / stamp / "logs"
    os.environ.pop("TRACE", None)
    client = AsyncIOMotorClient(s.mongo_url)
    name = f"implementai_eval_{os.getpid()}"
    await client.drop_database(name)
    dbmod.set_db(client[name])
    await seed()
    cases = [c for c in CASES if a.k in c["id"]]
    print(f"{len(cases)} cases x {a.n} runs, brain model {s.claude_model}"
          + (f", judge {a.judge_model}" if a.judge else "") + "\n")
    results = []
    try:
        for c in cases:
            r = await run_case(c, a.n, a.judge, a.judge_model)
            results.append(r)
            mark = "PASS" if r["passed"] == a.n else ("FLAKY" if r["passed"] else "FAIL")
            print(f"{mark:<5} {r['passed']}/{a.n}  {c['id']}")
            for run in r["runs"]:
                tools_s = ", ".join(f"{t['name']}({t['args'].get('expect', '')}{':' if t['args'].get('expect') else ''}"
                                    f"{t['args'].get('value') or t['args'].get('target_text') or t['args'].get('evidence', '')[:40]})"
                                    for t in run["tools"])
                print(f"        {'ok ' if run['ok'] else 'BAD'} \"{run['spoken'][:150]}\"  [{tools_s}]")
                for p in run["problems"]:
                    print(f"             - {p}")
    finally:
        await asyncio.sleep(1.0)
        await client.drop_database(name)
    total = sum(r["passed"] for r in results)
    print(f"\n{total}/{len(results) * a.n} runs passed ({len([r for r in results if r['passed'] == a.n])}/{len(results)} "
          "cases always passed)")
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{stamp}.json"
    out.write_text(json.dumps({"stamp": stamp, "model": s.claude_model, "runs_per_case": a.n, "results": results},
                              ensure_ascii=False, indent=1))
    print(f"Saved {out}  (call logs: {trace.DIR})")


if __name__ == "__main__":
    asyncio.run(main())
