"""Graders: read a call's log (logs/sessions/<sid>.jsonl, see app/trace.py) and flag what went wrong.

Plain Python (no app imports), so the same rules run on a live call's log (`scripts/trace.py --check`), on an old call
exported from MongoDB (`evals/export_call.py`) and on the replies in the model evals (`evals/run.py`). Each rule is
written from something seen in a real call (9234775d, 2026-11-20):

  double_talk         two answers within 2 s with no customer words between ("Okay. Click..." + "Sure. Click...")
  double_instruct     two instruct calls within 2.5 s (two answers to the same moment)
  repeat_praise       "Yes, that's it!" again for the same thing (5 clicks on a greyed-out Re-Publish, 4 praises)
  praise_disabled     praise for a click on something greyed out
  leaked_internal     words from the machinery spoken aloud ("Mark it", "the red CLICK THIS TAB button")
  unsupported_claim   "X is set / selected" when nothing they did or saw shows X ("Pooja is selected" 3 s
                      before they clicked Pooja)
  stale_pointing      asked "where is it?" and the pointer went to something else than what the AI was waiting for
  step_without_value  a step that needs a value chosen ("set Language to Hindi") counted done with no choice made
  greyed_then_click   said X is greyed out, then told them to click X with nothing changed in between
  too_long            more than 2 sentences or 35 words in one line (Rujal: short, one action)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PRAISE = re.compile(r"^\s*(yes,? that'?s it|yes,? that one|correct|that'?s right|perfect|हाँ,? यही|बिल्कुल सही|सही)"
                    r"\b", re.I)
ACK_ONLY = re.compile(r"^\s*(yes|yeah|okay|ok|sure|right|alright|got it|great|good|perfect|of course|hmm+|thanks|"
                      r"thank you|correct|"
                      r"yes,? that'?s it|okay,? pointing at it now|हाँ|हां|जी|ठीक है|अच्छा)\s*[.!।]?\s*$", re.I)
INTERNAL = re.compile(r"(\bmark it\b|\bmark(ed|ing)? (this|the|that) step\b|mark_step_done|\binstruct\b|point_at|"
                      r"\btool\b|\bexpectation\b|click this tab|current step|\bstep \d+\s*[:(]|i'?ll move on|"
                      r"\b(the|this|that) step (is )?(done|complete)\b|\bstep is (done|complete)\b|"
                      r"\bthe guide\b|\bjson\b|\[event\]|open tabs|recent actions|🔴|👉)", re.I)
CLAIM = re.compile(r"(?:^|[.!?]\s+|,\s*|\b(?:good|great|okay|so|now)[,.]?\s+)"
                   r"([A-Z\"'][\w\-\(\)\"' ]{1,40}?)\s+(?:is|are)\s+(?:now\s+|already\s+)?"
                   r"(set|selected|chosen|saved|enabled|picked|done|correct|right)\b", re.M)
WHERE = re.compile(r"\b(where|cannot see|can'?t see|can'?t find|cannot find|don'?t see|kahan|kaha|dikh nahi|"
                   r"nahi dikh|कहाँ|दिख नहीं)\b", re.I)
SET_WORDS = re.compile(r"\b(set|change|select|choose|pick|filter|type|enter)\b", re.I)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9@.]", "", (s or "").lower())


def label_match(got: str, want: str) -> bool:
    g = _norm(got)
    if not g:
        return False
    for alt in (want or "").split("|"):
        a = _norm(alt)
        if a and (g == a or a in g or (g in a and len(g) >= max(3, len(a) // 2))):
            return True
    return False


def load(path: str | Path) -> list[dict]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    out.sort(key=lambda r: r.get("ts", 0))
    return out


def _sentences(text: str) -> int:
    """Sentences that carry content: a leading "Sure." / "Yes, that's it!" / "Good." (our own instant filler or
    praise) doesn't count."""
    parts = [s for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s.strip()]
    while parts and ACK_ONLY.match(parts[0]):
        parts.pop(0)
    return len(parts)


def _issue(check: str, rec: dict, t0: float, msg: str, severity: str = "high") -> dict:
    return {"check": check, "t": round(rec.get("ts", t0) - t0, 1), "severity": severity, "message": msg}


def check_line(text: str) -> list[tuple[str, str]]:
    """Rules for one spoken line on its own (used for the model evals' replies too)."""
    out = []
    m = INTERNAL.search(text)
    if m:
        out.append(("leaked_internal", f"said {m.group(0)!r}: \"{text[:120]}\""))
    words = len(text.split())
    if _sentences(text) > 2 or words > 35:
        out.append(("too_long", f"{_sentences(text)} sentences / {words} words: \"{text[:100]}...\""))
    return out


def grade(recs: list[dict]) -> list[dict]:
    """All issues in one call's log, in time order."""
    if not recs:
        return []
    t0 = next((r["ts"] for r in recs if r.get("kind") == "call_start"), recs[0]["ts"])
    steps = next((r.get("steps") for r in recs if r.get("kind") == "call_start"), None) or []
    issues: list[dict] = []
    last_ai: dict | None = None
    last_customer_ts = 0.0
    last_instruct_ts = -99.0
    praise: list[tuple[float, str]] = []          # (ts, what it was for)
    expect_value = ""                             # what the AI is waiting for (latest)
    expect_set_ts = 0.0
    last_clicked = ""
    last_click_disabled = False
    greyed: dict[str, float] = {}                 # label -> when the AI said it's greyed out
    evidence: list[tuple[float, str]] = []        # things they did or that showed up, to back a claim
    screen_text = ""
    step_start_ts = t0
    chosen_since_step = False
    asked_where_ts = 0.0
    first_ai = True

    for r in recs:
        k, ts = r.get("kind"), r.get("ts", 0)
        if k == "screen":
            screen_text = r.get("text", "")
        elif k == "act":
            text = r.get("text", "")
            d = r.get("data") or {}
            evidence.append((ts, text))
            if r.get("act") in ("choose", "typed", "toggle"):
                chosen_since_step = True
            if r.get("act") == "click":
                last_clicked = d.get("label") or text
                last_click_disabled = bool(d.get("disabled"))
                if d.get("nav") is False and d.get("role") in ("a", "li", "option", "p", "span", "div") \
                        and not re.search(r"expand|dropdown|close|open", last_clicked, re.I):
                    chosen_since_step = True          # a choice in a custom list ('Hindi - India', 'Pooja')
        elif k == "event":
            ev, text, d = r.get("event"), r.get("text", ""), r.get("data") or {}
            if ev == "expect":
                expect_value, expect_set_ts = d.get("value", ""), ts
            elif ev == "tool" and text.endswith("instruct"):
                if ts - last_instruct_ts < 2.5:
                    issues.append(_issue("double_instruct", r, t0, "two instruct calls within "
                                         f"{ts - last_instruct_ts:.1f} s"))
                last_instruct_ts = ts
            elif ev == "click":
                m = re.search(r"'(.+)'", text)
                if m:
                    evidence.append((ts, m.group(1)))
            elif ev == "step_done":
                m = re.match(r"Step (\d+) done", text)
                n = int(m.group(1)) if m else 0
                step = steps[n - 1] if 0 < n <= len(steps) else {}
                wants_value = bool(step.get("check")) and SET_WORDS.search(step.get("short", ""))
                if wants_value and not chosen_since_step:
                    issues.append(_issue("step_without_value", r, t0, f"{text}: the step needs a value chosen "
                                         f"(\"{step.get('short', '')}\") and none was chosen in this call: was it "
                                         "already set, or did an open list fool the check?", "medium"))
                step_start_ts, chosen_since_step = ts, False
            elif ev == "highlight" and text.startswith("Pointed at") and ts - asked_where_ts < 8:
                m = re.search(r"'(.+?)'", text)
                pointed = m.group(1) if m else ""
                if expect_value and pointed and not label_match(pointed, expect_value) \
                        and not label_match(expect_value, pointed):
                    issues.append(_issue("stale_pointing", r, t0, f"asked where; pointed at '{pointed}' while "
                                         f"waiting for '{expect_value}'"))
        elif k == "tool" and r.get("name") == "instruct":
            pass                                      # counted from the event (both logs have it)
        elif k == "say":
            role, text = r.get("role"), r.get("text", "")
            if role == "customer":
                last_customer_ts = ts
                if WHERE.search(text):
                    asked_where_ts = ts
                continue
            if role != "ai":
                continue
            if PRAISE.match(text):
                for_what = last_clicked or expect_value
                recent = [p for p in praise if ts - p[0] < 20 and p[1] and label_match(p[1], for_what)
                          and p[0] > expect_set_ts]
                if recent:
                    issues.append(_issue("repeat_praise", r, t0, f"praised again for '{for_what}' "
                                         f"({len(recent) + 1}x in {ts - recent[0][0]:.0f} s)"))
                if last_click_disabled:
                    issues.append(_issue("praise_disabled", r, t0, f"praised a click on greyed-out '{for_what}'"))
                praise.append((ts, for_what))
            if not ACK_ONLY.match(text) and last_ai and not ACK_ONLY.match(last_ai["text"]) \
                    and ts - last_ai["ts"] < 2.0 and last_customer_ts < last_ai["ts"]:
                issues.append(_issue("double_talk", r, t0, f"two answers {ts - last_ai['ts']:.1f} s apart: "
                                     f"\"{last_ai['text'][:60]}\" / \"{text[:60]}\""))
            for check, msg in check_line(text):
                if check == "too_long" and first_ai:
                    continue                          # the greeting reads the ticket out: allowed to be longer
                issues.append(_issue(check, r, t0, msg, "medium" if check == "too_long" else "high"))
            for m in CLAIM.finditer(text):
                what = re.sub(r"^(i see|i can see|you see|now|and|but)\s+", "", m.group(1).strip(" \"'"), flags=re.I)
                if len(what) < 3 or what.lower() in ("that", "this", "it", "everything", "all", "you", "which"):
                    continue
                if any(label_match(e, what) for t, e in evidence if ts - t < 120):
                    continue                          # they chose it: fine
                if label_match(screen_text, what):
                    # On screen, but that may be an option in a list, not the field's value (seen live: "Pooja is
                    # selected" with Pooja only listed). Worth a look, not proof.
                    issues.append(_issue("unsupported_claim", r, t0, f"said \"{m.group(0).strip()}\": '{what}' is on "
                                         "screen but they never chose it in this call (already set, or just listed?)",
                                         "medium"))
                else:
                    issues.append(_issue("unsupported_claim", r, t0, f"said \"{m.group(0).strip()}\" but nothing "
                                         f"they did or saw shows '{what}'", "high"))
            for m in re.finditer(r"([A-Z][\w\- ]{2,40}?) is greyed out", text):
                greyed[_norm(m.group(1))] = ts
            for lab, gts in list(greyed.items()):
                if ts - gts < 30 and re.search(r"\bclick\b", text, re.I) and lab and lab in _norm(text) \
                        and "greyed" not in text.lower():
                    issues.append(_issue("greyed_then_click", r, t0, f"said '{lab}' is greyed out "
                                         f"{ts - gts:.0f} s ago, now tells them to click it"))
                    greyed.pop(lab, None)
            last_ai = {"ts": ts, "text": text}
            first_ai = False
    return issues


def summary(issues: list[dict]) -> dict:
    out: dict[str, int] = {}
    for i in issues:
        out[i["check"]] = out.get(i["check"], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
