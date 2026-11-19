"""Switch the AI's language in the middle of a call.

Agora can't change the speech recognizer or the voice of a running agent (its /update API covers only the LLM
settings), so the agent leaves and re-joins with the new language and Murf voice. The customer stays in the call,
and the session (current step, history) is in MongoDB, so the AI carries on exactly where it was.
"""
import asyncio
import logging
import re

from .. import i18n
from ..agora import agent as agora
from ..db import get_db
from ..ws import fire
from . import state

log = logging.getLogger("language")
_switching: set[str] = set()


async def greeting(sess: dict) -> str:
    pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
    name = sess["customer_name"]
    guide = await get_db().guides.find_one({"_id": sess["guide_id"]}) if sess.get("guide_id") else None
    if sess.get("kind") == "teach":
        text = (f"Hi {name}, I'm ready to learn. Share your screen, then do the task once, step by step, and say "
                "out loud what you're doing and why. I'll watch, and ask if something isn't clear.")
    elif sess.get("noticed") and sess.get("phase") == "confirm":
        # Help before the ticket: the extension saw them stuck and they clicked "Yes, help me" (session/assist.py).
        from .assist import greeting_line
        text = greeting_line(sess, pack)
    elif sess.get("ticket_summary") and sess.get("phase") == "confirm":
        # Ticket first, like a support engineer opening the call: who I am, what you wrote, is that it?
        summary = sess["ticket_summary"].rstrip()
        if summary[-1:] not in ".!?।":
            summary += "."
        said = (f"We got your ticket: {summary[0].lower()}{summary[1:]}" if re.match(r"(?i)your?\b", summary)
                else f"We got your ticket. You wrote: {summary}")
        text = (f"Hi {name}! I'm the {pack.get('name', '')} AI support engineer, here to fix this with you. "
                f"{said} Is that the problem?")
    elif guide and guide.get("intro"):
        # The topic was chosen when the meeting was made: the AI knows the problem and its fix from the first word.
        apps = [a["name"] for a in pack.get("apps") or []]
        where = f" Please share your screen, the window with {' and '.join(apps)}." if apps else \
            " Please share your screen so I can see what you see."
        text = f"Hi {name}! {guide['intro']}{where}"
    elif sess.get("returning"):
        r = sess["returning"]
        text = (f"Welcome back, {name}! Last time we worked on {r.get('last_topic') or 'your account'}. "
                "Please share your screen and tell me what you need today.")
    else:
        text = (f"Hi {name}, I'm the {pack.get('name', '')} assistant. "
                "Please share your screen so I can see what you see, and tell me what you need help with.")
    return await i18n.translate(text, sess.get("language"))


async def _trace_start(sess: dict) -> None:
    """The first line of the call's local log (app/trace.py): who, which product and guide, and the guide's steps (the
    graders judge 'was this step really done' against them)."""
    from .. import trace
    guide = await get_db().guides.find_one({"_id": sess["guide_id"]}) if sess.get("guide_id") else None
    trace.write(sess["_id"], "call_start", pack=sess.get("pack_id"), guide=sess.get("guide_id"),
                customer=sess.get("customer_name"), language=sess.get("language"), account=sess.get("account_id"),
                ticket=sess.get("ticket_summary"), noticed=(sess.get("noticed") or {}).get("line"),
                steps=[{k: s.get(k, "") for k in ("title", "short", "target_text", "check", "app", "success_text")}
                       for s in (guide or {}).get("steps") or []])


async def start(sid: str, text: str | None = None) -> str:
    """Start the AI in the call, in the session's language. Returns the agent id."""
    sess = await state.get_session(sid)
    if not sess.get("agent_ids"):
        # The first time the AI joins this call: what earlier calls saw on this account's screen no longer counts
        # (agora/connector.begin_call). A language switch re-joins with the same memory.
        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(sess.get("pack_id"))
        if conn and hasattr(conn, "begin_call") and sess.get("account_id"):
            conn.begin_call(sess["account_id"])
        await _trace_start(sess)
    text = text or await greeting(sess)
    agent_id = await agora.start_agent(sid, sess["channel"], sess["llm_secret"], text, sess.get("language") or "en")
    await state.update(sid, {"agent_id": agent_id})
    from ..db import get_db  # every agent this call had: Agora's per-turn latency is queried by agent id afterwards
    await get_db().sessions.update_one({"_id": sid}, {"$push": {"agent_ids": {"id": agent_id, "ts": state.now()}}})
    await state.add_transcript(sid, "ai", text)
    from . import clips  # local import: avoid cycle
    if sess.get("kind") != "teach" and clips.enabled():
        fire(clips.prepare(sid))          # "Yes, that's it!" in this voice and language, for instant reactions
    return agent_id


async def switch(sid: str, code: str, delay_s: float = 0) -> dict:
    """Change language now (or after delay_s, so the AI can finish saying 'switching to Hindi')."""
    code = i18n.resolve(code) or ""
    if not code:
        return {"error": "Unknown language", "available": {c: l["name"] for c, l in i18n.LANGS.items()}}
    sess = await state.get_session(sid)
    if (sess.get("language") or "en") == code:
        return {"language": code, "unchanged": True}
    if sid in _switching:
        return {"language": code, "busy": True}
    name = i18n.lang(code)["name"]
    if sess.get("agent_id"):
        fire(_rejoin(sid, code, delay_s))
        return {"language": code, "name": name, "note": f"The AI will continue in {name} in a few seconds."}
    await state.update(sid, {"language": code})
    await state.add_event(sid, "language", f"Language: {name}")
    return {"language": code, "name": name}


async def _rejoin(sid: str, code: str, delay_s: float) -> None:
    _switching.add(sid)
    try:
        if delay_s:
            await asyncio.sleep(delay_s)
        sess = await state.get_session(sid)
        old = sess.get("agent_id")
        name = i18n.lang(code)["name"]
        await state.update(sid, {"language": code})
        await state.add_event(sid, "language", f"Switching to {name}: the AI re-joins with a {name} voice and ears")
        if old:
            try:
                await agora.stop_agent(old, sess["channel"])
            except agora.AgoraError as e:
                log.warning("leave before switch failed: %s", e)
            await state.update(sid, {"agent_id": None})
        sess = await state.get_session(sid)
        step = state.current_step(sess, await state.get_guide(sess))
        line = f"I'm speaking {name} now. " + (f"Let's continue: {step['instruction']}" if step and sess["mode"] == "guiding"
                                               else "How can I help?")
        try:
            await start(sid, await i18n.translate(line, code))
            await state.add_event(sid, "agent", f"AI is back, speaking {name}")
        except agora.AgoraError as e:
            await state.add_event(sid, "error", f"Language switch failed: {str(e)[:200]}")
    finally:
        _switching.discard(sid)
