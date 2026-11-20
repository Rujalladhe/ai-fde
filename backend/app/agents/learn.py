"""Learn-by-watching, part 2: a LangGraph team turns one recorded demo into a guide the AI can teach.

  Observer  -> lines up each click with the screen before/after it and what the expert said
  Writer    -> (Claude, sees the screenshots) drafts the guide: steps, simpler hints, success text, mistakes
  Checker   -> (no AI) checks every step against the real screen text: is the button there? did the
               success text actually appear after the click?
  Fixer     -> (Claude) repairs what the Checker flagged, then back to the Checker (at most 2 rounds)
  Librarian -> saves the draft for a human to approve (nothing goes live without approval)
"""
import logging
import re
import time
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from ..db import get_db
from ..vision import ocr
from . import llm, progress

log = logging.getLogger("agents.learn")
MAX_FIX_ROUNDS = 2
MAX_IMAGES = 14

NODES = [
    {"id": "observer", "label": "Observer", "role": "Lines up clicks, screens and narration", "ai": False},
    {"id": "writer", "label": "Writer", "role": "Drafts the guide from the screenshots", "ai": True},
    {"id": "checker", "label": "Checker", "role": "Checks each step against the real screen", "ai": False},
    {"id": "fixer", "label": "Fixer", "role": "Repairs what the Checker flagged", "ai": True},
    {"id": "librarian", "label": "Librarian", "role": "Saves the draft for your approval", "ai": False},
]


class Mistake(BaseModel):
    pattern: str = Field(description="A short regex (case-insensitive) matching the WRONG text as it would appear on screen")
    say: str = Field(description="What the AI says when it sees this mistake, one friendly sentence")


class StepDraft(BaseModel):
    source_action: int = Field(description="The action number (n) this step comes from")
    title: str = Field(description="2-5 words, e.g. 'Open Settings'")
    instruction: str = Field(description="What the AI says, one spoken sentence, refers to visible text")
    simpler_hint: str = Field(description="An easier version for when the customer is stuck: where it is and what it looks like")
    where: str = Field(description="Where on screen, e.g. 'bottom of the left menu'")
    target_text: str = Field(description="The exact visible text of the button or field to click (from the screen)")
    success_text: str = Field(description="Exact text that appears on screen only AFTER this step worked; empty if none")
    mistakes: list[Mistake] = Field(default_factory=list)
    why: str = Field("", description="Why this step or feature matters to the customer, from the expert's words "
                                     "(what it's for, when they'd use it). One short sentence; empty if unknown")


class Fact(BaseModel):
    topic: str = Field(description="The thing's name as shown on screen, e.g. 'Compact layout'")
    text: str = Field(description="What it is, what it's for, when a customer would use it: the expert's explanation, "
                                  "1-3 sentences")


class GuideDraft(BaseModel):
    title: str
    type: Literal["setup", "fix", "tour"]
    keywords: str = Field(description="Words a customer might say when they need this guide")
    done_message: str = Field(description="What the AI says at the end, one sentence")
    steps: list[StepDraft]
    knowledge: list[Fact] = Field(default_factory=list, description="What the expert explained (answers to the "
                                  "apprentice's questions): facts the AI can answer customers with. Empty if none")


class LearnState(TypedDict, total=False):
    session_id: str
    title_hint: str
    pack: dict
    actions: list[dict]          # compact: no images
    narration: list[dict]
    qa: list[dict]               # the apprentice's questions and the expert's answers (learn/curious.py)
    draft: dict
    issues: list[str]
    warnings: list[str]
    rounds: int


# ---------------- helpers ----------------

def _ocr_lines(frame: dict | None, limit: int = 60) -> list[str]:
    if not frame:
        return []
    return [it["text"] for it in frame.get("items", [])][:limit]


def _appeared(before: dict | None, after: dict | None) -> list[str]:
    """Texts on the after-screen that were not on the before-screen: candidates for success_text."""
    if not after:
        return []
    old = {ocr._compact(t) for t in _ocr_lines(before, 400)}
    out = []
    for t in _ocr_lines(after, 400):
        c = ocr._compact(t)
        if len(c) >= 4 and c not in old and t not in out:
            out.append(t)
    return out[:15]


def align_narration(actions: list[dict], lines: list[dict]) -> dict[int, list[str]]:
    """Each spoken line goes to the next action (people say what they're about to do), with 2 s slack."""
    out: dict[int, list[str]] = {a["n"]: [] for a in actions}
    out[0] = []      # before the first action / after the last one
    for ln in lines:
        target = 0
        for a in actions:
            if a["ts"] >= ln["ts"] - 2:
                target = a["n"]
                break
        else:
            target = actions[-1]["n"] if actions else 0
        out.setdefault(target, []).append(ln["text"])
    return out


def check(draft: dict, actions: dict[int, dict]) -> tuple[list[str], list[str]]:
    """(issues the Fixer must fix, warnings for the human). Pure: no AI, no network."""
    issues, warnings = [], []
    steps = draft.get("steps") or []
    if not steps:
        return ["The guide has no steps."], []
    for i, st in enumerate(steps, 1):
        a = actions.get(st.get("source_action"))
        name = f"Step {i} ({st.get('title', '')})"
        if not (st.get("instruction") or "").strip():
            issues.append(f"{name}: the instruction is empty.")
        if not a:
            issues.append(f"{name}: source_action {st.get('source_action')} does not exist.")
            continue
        before, after = a.get("before_frame"), a.get("after_frame")
        tgt = st.get("target_text", "")
        if a["kind"] != "mark" and tgt:
            alts = [x.strip() for x in tgt.split("|") if x.strip()]
            on_screen = before and any(ocr.find_text(before["items"], x) for x in alts)
            if not on_screen and not any(ocr._compact(x) == ocr._compact(a["label"]) for x in alts):
                issues.append(f"{name}: target_text '{tgt}' is not visible on the screen before the click "
                              f"(the expert clicked '{a['label']}').")
        succ = st.get("success_text", "")
        if succ:
            if not after:
                warnings.append(f"{name}: no screen after the click was captured, so '{succ}' could not be checked.")
            elif not ocr.find_text(after["items"], succ, strict=True):
                issues.append(f"{name}: success_text '{succ}' is NOT on the screen after the click.")
            elif before and ocr.find_text(before["items"], succ, strict=True):
                issues.append(f"{name}: success_text '{succ}' was already on the screen BEFORE the click, "
                              "so it can't prove the step worked.")
        for m in st.get("mistakes") or []:
            try:
                if re.search(m.get("pattern", ""), "", re.I) is not None:
                    issues.append(f"{name}: mistake pattern '{m.get('pattern')}' matches empty text.")
            except re.error:
                issues.append(f"{name}: mistake pattern '{m.get('pattern')}' is not a valid regex.")
    return issues, warnings


def _auto_repair(draft: dict, actions: dict[int, dict], issues: list[str]) -> tuple[dict, list[str]]:
    """Last resort after the Fixer's rounds: make every step safe, and tell the human what was changed."""
    notes = []
    for i, st in enumerate(draft.get("steps") or [], 1):
        a = actions.get(st.get("source_action"))
        if not a:
            continue
        one, _ = check({"steps": [st]}, actions)
        if not one:
            continue
        if any("target_text" in x for x in one):
            st["target_text"] = a["label"]
            notes.append(f"Step {i}: button text reset to what the expert clicked ('{a['label']}').")
        if any("success_text" in x for x in one):
            st["success_text"] = ""
            notes.append(f"Step {i}: no reliable success text; the AI will judge from the screenshot.")
        st["mistakes"] = [m for m in st.get("mistakes") or [] if _valid_regex(m.get("pattern", ""))]
    return draft, notes


def _valid_regex(p: str) -> bool:
    try:
        return bool(p) and re.search(p, "", re.I) is None
    except re.error:
        return False


async def _timeline_content(state: LearnState, actions: dict[int, dict]) -> list:
    """Text + screenshots for Claude: one block per action."""
    by_n = align_narration(list(actions.values()), state.get("narration", []))
    qa = state.get("qa") or []
    qa_text = "\n".join(f"- Q: {d['q']}" + (f" (asked at action {d['about_n']})" if d.get("about_n") else "")
                        + f"\n  A: {d['answer']}" for d in qa) or "(none)"
    content: list = [{"type": "text", "text": (
        f"An expert demonstrated a task in the product '{state['pack'].get('name', '')}'. "
        f"The admin called it: '{state.get('title_hint') or '(no title given)'}'.\n"
        f"WHAT THE EXPERT EXPLAINED (the apprentice's questions and the expert's answers):\n{qa_text}\n\n"
        f"Narration before the first action: {' '.join(by_n.get(0, [])) or '(none)'}\n"
        "Below is every action, in order, with the screen BEFORE it (the clicked element is circled in red when found).")}]
    imgs = 0
    db = get_db()
    for n, a in sorted(actions.items()):
        said = " ".join(by_n.get(n, [])) or "(nothing)"
        what = {"click": f"clicked '{a['label']}'", "input": f"typed '{a['value']}' into the field '{a['field'] or a['label']}'",
                "mark": "marked a step boundary (no click recorded)"}[a["kind"]]
        if a.get("explore"):
            what += (f" [probably SHOWN because the apprentice asked to see something ({a['explore'][:120]}), "
                     "not necessarily a step of the task]")
        content.append({"type": "text", "text": (
            f"\n--- Action {n}: the expert {what}\nThe expert said: {said}\n"
            f"Text on screen before: {' | '.join(_ocr_lines(a.get('before_frame'), 45)) or '(no screen)'}\n"
            f"Text that APPEARED after the action: {' | '.join(_appeared(a.get('before_frame'), a.get('after_frame'))) or '(none captured)'}")})
        if imgs < MAX_IMAGES:
            doc = await db.teach_actions.find_one({"_id": a["id"]}, {"circled": 1, "before.jpeg": 1})
            jpeg = (doc or {}).get("circled") or ((doc or {}).get("before") or {}).get("jpeg")
            if jpeg:
                content.append(await llm.image_block_async(bytes(jpeg)))
                imgs += 1
    return content


WRITER_SYSTEM = """You turn an expert's recorded demo into a step-by-step guide that a voice AI uses to guide
NON-TECHNICAL customers on a live call, while watching their shared screen.

Rules:
- One step per meaningful action. Merge actions that are one idea (e.g. clicking a field, then typing in it).
  Skip accidental or exploratory clicks the narration doesn't support.
- target_text: the EXACT visible text of what to click, copied from the screen text. For a typed field, the field's label.
- success_text: exact text from 'Text that APPEARED after the action' that proves the step worked. Empty if nothing fits.
  Never pick text that was already on screen before. The screen text comes from OCR, which often drops spaces
  ("Settingssaved"): write it the way it reads ("Settings saved"); matching ignores spaces and case.
  Prefer giving a success_text whenever an appeared text clearly shows the step worked (a new page title, a new
  tab's field, a confirmation message): it lets the AI move on by itself the moment the customer succeeds.
- instruction: one short spoken sentence, refers to visible words ("Click Settings at the bottom of the left menu").
  If the expert typed a value that is specific to the expert's own account, say what kind of value to enter instead.
- simpler_hint: for a confused customer: where exactly it is and what it looks like.
- mistakes: only when the expert warned about one or one is obvious (e.g. a typo-prone domain). pattern is a short regex.
- type: 'setup' (first-time setup), 'fix' (solve a problem) or 'tour' (show a new feature).
- Use the expert's words and reasons; customers trust "why" more than "what". Put the reason in `why`, especially
  the expert's answers to the apprentice's questions ("what is this for?", "when would a customer use it?").
- A 'tour' explains a feature: every step should have a `why`.
- Actions marked "probably SHOWN because the apprentice asked" are the expert answering a question: make one a step
  only if the narration says it's part of the task.
- knowledge: everything the expert EXPLAINED (the Q&A and the narration), as facts the AI can answer customers with:
  one per thing, topic = its name on screen, text = what it is, what it's for, when a customer would use it, in the
  expert's words. Never invent; leave it empty if nothing was explained."""


# ---------------- graph ----------------

def build(run: dict):
    async def observer(state: LearnState):
        db = get_db()
        sid = state["session_id"]
        rows = await db.teach_actions.find({"session_id": sid}, {"circled": 0}).sort("n", 1).to_list(500)
        actions = []
        for r in rows:
            actions.append({"id": r["_id"], "n": r["n"], "ts": r["ts"], "kind": r["kind"], "label": r["label"],
                            "value": r.get("value", ""), "field": r.get("field", ""), "explore": r.get("explore") or "",
                            "before_frame": _strip(r.get("before")), "after_frame": _strip(r.get("after"))})
        sess = await db.sessions.find_one({"_id": sid})
        # What the expert said, and the apprentice's questions (so the answers make sense next to them).
        narration = [l if l["role"] != "ai" else {**l, "text": f"(Apprentice asked: {l['text']})"}
                     for l in (sess or {}).get("transcript", [])
                     if l["role"] in ("expert", "customer") or (l["role"] == "ai" and "?" in l["text"])]
        qa = [d for d in ((sess or {}).get("teach") or {}).get("doubts") or []
              if d.get("status") == "answered" and d.get("answer")]
        pack = await db.packs.find_one({"_id": (sess or {}).get("pack_id")}) or {}
        if not actions:
            raise llm.AgentError("Nothing was recorded: no clicks and no marked steps.")
        return {"actions": actions, "narration": narration, "qa": qa, "pack": pack, "rounds": 0,
                "_detail": f"{len(actions)} actions, {len(narration)} spoken lines, {len(qa)} answers"}

    async def writer(state: LearnState):
        acts = {a["n"]: a for a in state["actions"]}
        content = await _timeline_content(state, acts)
        content.append({"type": "text", "text": "\nWrite the guide."})
        draft = await llm.ask(GuideDraft, WRITER_SYSTEM, content, run=run)
        return {"draft": draft.model_dump(), "_detail": f"{len(draft.steps)} steps: {draft.title}"}

    async def checker(state: LearnState):
        acts = {a["n"]: a for a in state["actions"]}
        issues, warnings = check(state["draft"], acts)
        detail = "All steps match the real screen" if not issues else f"{len(issues)} problem(s) found"
        return {"issues": issues, "warnings": warnings, "_detail": detail}

    async def fixer(state: LearnState):
        acts = {a["n"]: a for a in state["actions"]}
        lines = []
        for st in state["draft"]["steps"]:
            a = acts.get(st.get("source_action"))
            if a:
                lines.append(f"Action {a['n']} ({a['kind']} '{a['label']}'): screen before: "
                             f"{' | '.join(_ocr_lines(a.get('before_frame'), 45))}\n  appeared after: "
                             f"{' | '.join(_appeared(a.get('before_frame'), a.get('after_frame'))) or '(none)'}")
        prompt = (f"Here is a draft guide (JSON):\n{state['draft']}\n\nAn automatic checker compared it with the real "
                  f"screens and found these problems:\n- " + "\n- ".join(state["issues"]) +
                  "\n\nThe real screen text per action:\n" + "\n".join(lines) +
                  "\n\nReturn the corrected guide. Fix only what's flagged; copy texts exactly from the screen text. "
                  "If no text proves a step worked, leave success_text empty.")
        fixed = (await llm.ask(GuideDraft, WRITER_SYSTEM, prompt, run=run)).model_dump()
        fixed["knowledge"] = fixed.get("knowledge") or state["draft"].get("knowledge") or []   # it fixes steps only
        return {"draft": fixed, "rounds": state.get("rounds", 0) + 1,
                "_detail": f"Round {state.get('rounds', 0) + 1}: fixed {len(state['issues'])} problem(s)"}

    async def librarian(state: LearnState):
        acts = {a["n"]: a for a in state["actions"]}
        draft, warnings = state["draft"], list(state.get("warnings") or [])
        if state.get("issues"):
            draft, notes = _auto_repair(draft, acts, state["issues"])
            warnings += notes
        for st in draft["steps"]:
            a = acts.get(st.get("source_action"))
            st["action_id"] = a["id"] if a else None
            # The page this step happens on, read from the expert's screen (wrong-page / scroll hints, tours).
            st["page_text"] = ocr.page_title((a or {}).get("before_frame", {}).get("items", []) if a and a.get("before_frame") else [])
            st["image"] = f"/api/teach/actions/{a['id']}.jpg" if a and a.get("before_frame") else None
        doc = {"_id": state["session_id"], "pack_id": state["pack"].get("_id"), "guide": draft,
               "warnings": warnings, "run_id": run["_id"], "created_at": time.time(), "status": "draft"}
        await get_db().guide_drafts.replace_one({"_id": doc["_id"]}, doc, upsert=True)
        return {"draft": draft, "warnings": warnings,
                "_detail": f"Draft saved with {len(draft['steps'])} steps" + (f", {len(warnings)} note(s)" if warnings else "")}

    def after_check(state: LearnState) -> str:
        if state.get("issues") and state.get("rounds", 0) < MAX_FIX_ROUNDS:
            return "fixer"
        return "librarian"

    g = StateGraph(LearnState)
    for nid, fn in [("observer", observer), ("writer", writer), ("checker", checker), ("fixer", fixer),
                    ("librarian", librarian)]:
        g.add_node(nid, progress.instrument(run, nid, fn))
    g.add_edge(START, "observer")
    g.add_edge("observer", "writer")
    g.add_edge("writer", "checker")
    g.add_conditional_edges("checker", after_check, {"fixer": "fixer", "librarian": "librarian"})
    g.add_edge("fixer", "checker")
    g.add_edge("librarian", END)
    return g.compile()


def _strip(frame: dict | None) -> dict | None:
    if not frame:
        return None
    return {"items": frame.get("items", []), "text": frame.get("text", "")}


async def run_learning(session_id: str, title_hint: str = "") -> dict:
    """Run the whole team. Returns the draft (or raises; the failure is shown on the failed node)."""
    run = await progress.start_run("learn", session_id, NODES, subject=title_hint)
    await get_db().sessions.update_one({"_id": session_id}, {"$set": {"teach.run_id": run["_id"], "teach.status": "drafting"}})
    try:
        out = await build(run).ainvoke({"session_id": session_id, "title_hint": title_hint})
    except Exception as e:
        log.exception("learning failed")
        await progress.finish(run, "failed", {"error": str(e)[:300]})
        await get_db().sessions.update_one({"_id": session_id}, {"$set": {"teach.status": "failed", "teach.error": str(e)[:300]}})
        raise
    cur = (await get_db().agent_runs.find_one({"_id": run["_id"]}))["nodes"]
    if cur["fixer"]["status"] == "waiting":
        await progress.node(run, "fixer", "skipped", "Not needed: the Checker found no problems")
    await progress.finish(run, "done", {"steps": len(out["draft"]["steps"])})
    await get_db().sessions.update_one({"_id": session_id}, {"$set": {"teach.status": "draft"}})
    return out["draft"]


def mermaid() -> str:
    """The graph as LangGraph sees it (for the docs / the 'how it works' panel)."""
    return build({"_id": "preview"}).get_graph().draw_mermaid()
