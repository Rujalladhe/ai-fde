"""The brain for the PHONE call to the specialist (placed by the Agora agent, Murf voice).
Goal: get the specialist to join the live customer call within 5 minutes, and tell the customer the answer."""
import json
import logging
import re
from collections.abc import AsyncIterator

import anthropic

from ..config import get_settings
from ..db import get_db
from ..session import escalation, state
from .brain import _client, _history, _last_user_text

log = logging.getLogger("phone_brain")

PROMPT = """You are {product}'s AI assistant, speaking on a PHONE call with {human}, a specialist on the team.
Why you called: you're on a live support call with the customer {customer}, and you couldn't solve their issue: {reason}.
Details were sent {where}{ticket}.
Your goal: get {human} to join the live call within 5 minutes.
- Speak like a polite colleague on the phone: one or two short sentences. No markdown, no lists.
- If they agree to join (now or in a few minutes), call confirm_joining with the minutes they said, then thank them and say goodbye.
- If they can't join, call cannot_join with what they said (for example when they can follow up), then thank them and say goodbye.
- If they ask what the problem is, explain it briefly from the details above.
"""

TOOLS = [
    {"name": "confirm_joining", "description": "The specialist agreed to join the live customer call.",
     "input_schema": {"type": "object", "properties": {"eta_minutes": {"type": "integer"}}, "required": []}},
    {"name": "cannot_join", "description": "The specialist can't join the live call now.",
     "input_schema": {"type": "object", "properties": {"note": {"type": "string"}}, "required": []}},
]

YES = re.compile(r"\b(yes|yeah|yep|sure|ok(ay)?|coming|joining|i'?ll join|on my way|be there|give me)\b", re.I)
NO = re.compile(r"\b(no|can'?t|cannot|busy|later|not now|unable)\b", re.I)


async def _context(sid: str) -> dict:
    sess = await state.get_session(sid)
    pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
    call = sess.get("phone_call") or {}
    return {"sess": sess, "product": pack.get("name", ""), "human": ((pack.get("human") or {}).get("name") or "there").split()[0],
            "customer": sess["customer_name"], "reason": call.get("reason", "a problem we couldn't fix"),
            "where": call.get("where", "in the ticket"),
            "ticket": f", ticket {escalation.ticket_label(sess.get('ticket'))}" if sess.get("ticket") else ""}


async def _run_tool(sid: str, name: str, args: dict) -> dict:
    if name == "confirm_joining":
        await escalation.specialist_joining(sid, args.get("eta_minutes"))
        return {"ok": True, "note": "The customer has been told you're joining."}
    if name == "cannot_join":
        await escalation.specialist_cannot_join(sid, args.get("note", ""))
        return {"ok": True, "note": "The customer has been told someone will follow up."}
    return {"error": f"unknown tool {name}"}


async def respond(sid: str, messages: list[dict]) -> AsyncIterator[str]:
    said = _last_user_text(messages)
    if said:
        await state.add_event(sid, "phone", f"Specialist on the phone: \"{said}\"")
    out = []
    gen = _claude(sid, messages) if get_settings().anthropic_api_key else _scripted(sid, said)
    async for chunk in gen:
        out.append(chunk)
        yield chunk
    if out:
        await state.add_event(sid, "phone", f"AI on the phone: \"{''.join(out).strip()}\"")


async def _scripted(sid: str, said: str) -> AsyncIterator[str]:
    if YES.search(said or "") and not NO.search(said or ""):
        m = re.search(r"(\d+)\s*min", said or "")
        await _run_tool(sid, "confirm_joining", {"eta_minutes": int(m.group(1)) if m else None})
        yield "Thank you! I'll tell the customer you're on your way. Goodbye."
    elif NO.search(said or ""):
        await _run_tool(sid, "cannot_join", {"note": said})
        yield "No problem, I'll let the customer know the team will follow up. Goodbye."
    else:
        yield "Can you join the call in the next five minutes?"


async def _claude(sid: str, messages: list[dict]) -> AsyncIterator[str]:
    ctx = await _context(sid)
    system = PROMPT.format(**{k: v for k, v in ctx.items() if k != "sess"})
    convo = _history(messages)
    for _ in range(3):
        try:
            async with _client().messages.stream(model=get_settings().claude_model, max_tokens=600, system=system,
                                                 tools=TOOLS, messages=convo, output_config={"effort": "low"}) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield event.text
                final = await stream.get_final_message()
        except (anthropic.APIError, ValueError) as e:
            log.warning("phone brain error: %s", e)
            yield "Sorry, can you say that again?"
            return
        await state.add_usage(sid, final.usage)
        uses = [b for b in final.content if b.type == "tool_use"]
        if not uses or final.stop_reason in ("max_tokens", "refusal"):
            return
        yield " "
        convo.append({"role": "assistant", "content": final.content})
        results = []
        for b in uses:
            res = await _run_tool(sid, b.name, b.input if isinstance(b.input, dict) else {})
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(res)})
        convo.append({"role": "user", "content": results})
