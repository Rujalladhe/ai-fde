"""Think the whole fix through first, when there's no guide for the problem.

A support engineer who hears the problem works out the fix in their head first, then guides step by step, and isn't
thrown when something goes wrong halfway. When the customer describes a problem the product pack has no guide for,
Claude thinks it through once (thinking on, off the conversation's critical path: the call carries on meanwhile), with
the help docs that match it (RAG, meaning search) and the product knowledge, and writes it as a guide for this call:
each step with what to click and how to tell it worked. Then the whole engine follows it like any guide: the steps
panel, waiting for each step, pause checks, prepared lines, and the step list in every prompt, so the AI always knows
what comes next and why.
"""
import logging
import time

from pydantic import BaseModel

from ..db import get_db
from ..session import state
from ..ws import fire

log = logging.getLogger("plan")

_running: set[str] = set()
_tried: set[str] = set()


class PlanStep(BaseModel):
    title: str
    instruction: str          # one short spoken sentence: what to do, and where
    where: str = ""
    target_text: str = ""     # exact visible text of what to click ("" if none)
    success_text: str = ""    # words on screen once it worked ("" if not known)
    why: str = ""


class Plan(BaseModel):
    title: str
    cause: str                # the likely cause, in one plain sentence
    steps: list[PlanStep]


SYSTEM = ("You are a senior support engineer for {product}. A customer on a live voice call described a problem. Think "
          "it through, then write the fix as a short guide they'll follow on their own screen while you guide them by "
          "voice: 2 to 7 steps, each ONE small action. instruction: one short sentence a first-time computer user can "
          "follow (where it is + what to do). target_text: the exact visible text of the button, tab or field to "
          "click, as the product shows it (\"\" if the step has none). success_text: words that will be on screen "
          "once that step worked, if you know them (\"\" otherwise). Use only screens and labels that the product "
          "knowledge or the help docs mention; when unsure of a label, describe where to look instead of inventing "
          "one. cause: the most likely cause, in plain words.")


def running(sid: str) -> bool:
    return sid in _running


def maybe_start(sid: str, sess: dict, text: str) -> None:
    """The customer described something and there's no guide yet: work out the fix in the background (once)."""
    from ..config import get_settings
    if not get_settings().auto_plan or sess.get("guide_id") or sid in _running or sid in _tried \
            or sess.get("kind") == "teach" or sess.get("mode") != "guiding" or len((text or "").split()) < 5:
        return
    fire(make_plan(sid, text))


async def make_plan(sid: str, problem: str) -> str | None:
    """Plan the fix, save it as this call's guide and follow it. Returns the guide id (None if not planned)."""
    from ..agents.llm import AgentError, ask, enabled
    if not enabled() or sid in _running:
        return None
    _running.add(sid)
    _tried.add(sid)
    t0 = time.time()
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("guide_id"):
            return None
        db = get_db()
        pack = await db.packs.find_one({"_id": sess["pack_id"]}) or {}
        from ..packs import docs
        hits = await docs.search(sess["pack_id"], problem, k=4)
        said = [l["text"] for l in (sess.get("transcript") or []) if l["role"] == "customer"][-6:]
        await state.add_event(sid, "plan", "🧠 Thinking the whole fix through (no guide for this problem yet)…")
        content = (f"PRODUCT KNOWLEDGE:\n{(pack.get('context') or '')[:5000]}\n\n"
                   "HELP DOCS THAT MATCH THE PROBLEM:\n" + "\n".join(f"- {h['title']}: {h['text'][:900]}" for h in hits) +
                   (f"\n\nTHEIR TICKET: {sess['ticket_text'][:1500]}" if sess.get("ticket_text") else "") +
                   "\n\nWHAT THE CUSTOMER SAID ON THE CALL:\n" + "\n".join(f"- {x}" for x in said[-6:] or [problem]))
        plan = await ask(Plan, SYSTEM.format(product=pack.get("name", "the product")), content,
                         effort="medium", max_tokens=8000)
        steps = []
        for st in plan.steps[:8]:
            if not st.instruction.strip():
                continue
            steps.append({"title": st.title[:80] or st.instruction[:60], "instruction": st.instruction[:300],
                          "short": st.instruction[:200], "where": st.where[:200], "simpler_hint": st.where[:200],
                          "target_text": st.target_text[:120], "success_text": st.success_text[:200],
                          "why": st.why[:300], "mistakes": []})
        if not steps:
            return None
        sess = await state.get_session(sid)
        if not sess or sess.get("guide_id"):
            return None                              # a guide was chosen meanwhile: that one wins
        gid = f"plan-{sid}"
        await db.guides.replace_one({"_id": gid}, {
            "_id": gid, "pack_id": sess["pack_id"], "type": "fix", "title": plan.title[:120] or "The fix",
            "intro": plan.cause[:300], "knowledge": plan.cause[:600], "keywords": "", "steps": steps,
            "generated": True, "session_id": sid, "created_at": time.time()}, upsert=True)
        await state.select_guide(sid, gid)
        await state.add_event(sid, "plan", f"🧠 Worked out the fix in {time.time() - t0:.1f} s: {len(steps)} steps "
                                           f"({plan.title}). Cause: {plan.cause}")
        await _announce(sid, steps[0])
        return gid
    except (AgentError, Exception) as e:  # the call goes on without a plan (Claude still guides turn by turn)
        log.warning("planning failed for %s: %s", sid, e)
        return None
    finally:
        _running.discard(sid)


async def _announce(sid: str, first: dict) -> None:
    """Say the first step, if the moment is free (nobody talking, screen shared, not mid-question)."""
    from ..session import talk, voice
    sess = await state.get_session(sid)
    if not sess or not sess.get("agent_id") or not sess.get("screen_shared") or sess.get("phase") == "confirm":
        return
    if not talk.quiet(sid, sess.get("transcript") or [], gap=1.0) or not voice.claim(sid, voice.P_REACT, "plan"):
        return
    await voice.say(sid, f"Got it, I know how to fix this. First: {first['short']}")
