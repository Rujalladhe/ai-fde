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
        # Like a new colleague: first what it is and what it's for, then the demo (learn/curious.py asks the rest).
        from ..learn import curious  # local import: avoid cycle
        first = curious.greeting_question(sess)
        if first:
            await curious.mark_asked(sess["_id"], first["id"])
            q = first["q"][0].lower() + first["q"][1:]
            text = f"Hi {name}, I'm ready to learn. Before you share your screen, tell me: {q}"
        else:
            text = (f"Hi {name}, I'm ready to learn. Share your screen, then do the task once, step by step, and "
                    "say out loud what you're doing and why. I'll watch, and ask if something isn't clear.")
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
    elif guide and guide.get("type") == "demo":
        # A product demo (a client or a new joiner): who I am, what we'll cover and how long, questions welcome, and
        # only the app the demo happens in (not every app of the pack).
        app_id = next((s.get("app") for s in guide.get("steps") or [] if s.get("app")), None)
        app = next((a["name"] for a in pack.get("apps") or [] if a["id"] == app_id), "")
        intro = guide.get("intro") or f"I'll show you {guide['title'].removeprefix('Demo: ')} step by step."
        text = f"Hi {name}! {intro} " + (f"Please share your screen with the {app} tab." if app else
                                          "Please share your screen so I can see what you see.")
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


async def start(sid: str, text: str | None = None, replaces: str | None = None) -> str:
    """Start the AI in the call, in the session's language. Returns the agent id.
    replaces: the agent nobody heard (replace_silent): the new one says the same words, which are already in the
    transcript."""
    sess = await state.get_session(sid)
    text = text or await greeting(sess)
    agent_id = await agora.start_agent(sid, sess["channel"], sess["llm_secret"], text, sess.get("language") or "en",
                                       sess.get("kind") or "")
    await state.update(sid, {"agent_id": agent_id})
    from ..db import get_db  # every agent this call had: Agora's per-turn latency is queried by agent id afterwards
    entry = {"id": agent_id, "ts": state.now(), "first": text, **({"replaces": replaces} if replaces else {})}
    await get_db().sessions.update_one({"_id": sid}, {"$push": {"agent_ids": entry}})
    if not replaces:
        await state.add_transcript(sid, "ai", text)
    from . import clips  # local import: avoid cycle
    if sess.get("kind") != "teach" and clips.enabled():
        fire(clips.prepare(sid))          # "Yes, that's it!" in this voice and language, for instant reactions
    return agent_id


SILENT_S = 4.0       # the meeting page waits this long for the AI's first sound (frontend lib/agora.ts AI_SILENT_MS)
MAX_SWAPS = 2        # new agents in 2 minutes that nobody heard either: then it isn't a stuck agent, stop trying


async def replace_silent(sid: str) -> dict:
    """The meeting page says the AI joined the call but no sound came from it. Since 2026-11-20 about 1 in 4 new Agora
    agents came up deaf and mute: Agora's own turns show the greeting with no audio at all (0 ms played, no TTS first
    byte) and the customer's lines stuck in recognition for ~4 s with no answer, for as long as the customer waited
    (2.6-21 s, 11 calls; nothing on our side touched the agent meanwhile). Murf answered at once when asked directly
    (HTTP and WebSocket, 84-315 ms), and the next agent, when the customer left and joined again, spoke at once
    (7 of 7). So we do that for them: the silent agent leaves and a new one says the same first words."""
    sess = await state.get_session(sid)
    old = (sess or {}).get("agent_id")
    if not old:
        return {"skipped": "no AI in the call"}
    if sid in _switching:
        return {"skipped": "busy"}
    joined = next((a for a in reversed(sess.get("agent_ids") or []) if a.get("id") == old), None)
    if not joined:
        return {"skipped": "unknown agent"}
    from . import talk  # local import: avoid cycle
    if talk.get(sid).ai or talk.get(sid).ai_start >= joined["ts"] - 0.5:
        return {"skipped": "heard"}                  # the page's own voice meter reported the AI talking
    if state.now() - joined["ts"] < SILENT_S - 1:
        return {"skipped": "too early"}
    swaps = [a for a in sess.get("agent_ids") or [] if a.get("replaces") and state.now() - a["ts"] < 120]
    if len(swaps) >= MAX_SWAPS:
        await state.add_event(sid, "error", f"The AI's voice still isn't coming through after {len(swaps)} new agents "
                                            "(check the Murf key and credits, and Agora's status). Leave and join again.")
        return {"skipped": "gave up"}
    text = joined.get("first") or next((line["text"] for line in reversed(sess.get("transcript") or [])
                                        if line["role"] == "ai"), "") or None
    _switching.add(sid)
    try:
        await state.add_event(sid, "agent", f"No voice from the AI {SILENT_S:.0f} s after it joined (Agora's agent came "
                                            "up silent): a new one takes its place and says the same first words")
        try:
            await agora.stop_agent(old, sess["channel"])
        except agora.AgoraError as e:
            log.warning("leave of the silent agent failed: %s", e)
        await state.update(sid, {"agent_id": None})
        new = await start(sid, text, replaces=old)
        return {"agent_id": new, "replaced": old}
    except agora.AgoraError as e:
        await state.add_event(sid, "error", f"Replacing the silent AI failed: {str(e)[:200]}")
        return {"skipped": "error", "error": str(e)[:200]}
    finally:
        _switching.discard(sid)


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
