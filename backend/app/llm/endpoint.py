"""OpenAI-compatible streaming endpoint that Agora Conversational AI calls (one URL per session)."""
import json
import logging
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..session import state
from . import brain, phone_brain

router = APIRouter(tags=["llm"])
log = logging.getLogger("llm")


def _chunk(cid: str, model: str, delta: dict, finish: str | None = None) -> str:
    body = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(body)}\n\n"


# The newest customer turn per call. Agora asks again when it drops a turn (call 295c52ef: "What should I do now" came
# twice 0.5 s apart, both were answered and recorded, one was heard). A newer turn means the older answer won't be
# played: it stops, and isn't recorded, so the text on screen is only what's said.
_turn: dict[str, int] = {}


async def sse(sid: str, messages: list[dict], model: str, phone: bool = False):
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    t0, first = time.time(), True
    my = _turn[sid] = _turn.get(sid, 0) + 1
    yield _chunk(cid, model, {"role": "assistant", "content": ""})
    gen = phone_brain.respond(sid, messages) if phone else brain.respond(sid, messages)
    try:
        async for text in gen:
            if _turn.get(sid) != my:
                log.info("newer turn for %s: the older answer stops here (not recorded)", sid)
                break
            if first and text.strip():
                first = False      # speed check: from Agora's turn to our first words (Agora + Murf then speak them)
                log.info("first words for %s in %d ms: %s", sid, round((time.time() - t0) * 1000), text[:60])
            yield _chunk(cid, model, {"content": text})
    except Exception as e:
        log.exception("brain failed")
        await state.add_event(sid, "error", f"Brain error: {str(e)[:200]}")
        yield _chunk(cid, model, {"content": "Sorry, I had a hiccup. Could you say that again?"})
    finally:
        await gen.aclose()          # a stopped answer ends here: what's after its last word (recording it) never runs
    yield _chunk(cid, model, {}, "stop")
    yield "data: [DONE]\n\n"


@router.get("/llm/ping")
async def ping():
    """Reachable through the public tunnel: used to check Agora can reach us before the AI joins a call."""
    return {"ok": True}


@router.post("/llm/{sid}/chat/completions")
async def chat_completions(sid: str, request: Request):
    sess = await state.get_session(sid)
    if not sess:
        raise HTTPException(404, "unknown session")
    auth = request.headers.get("authorization", "")
    if auth != f"Bearer {sess['llm_secret']}":
        log.warning("LLM auth mismatch for %s (header present: %s)", sid, bool(auth))
        raise HTTPException(401, "bad api key")
    body = await request.json()
    msgs = body.get("messages", [])
    log.info("agora turn %s: %d messages, last: %s", sid, len(msgs),
             json.dumps(msgs[-1] if msgs else None, ensure_ascii=False)[:400])
    if body.get("stream") is False:
        raise HTTPException(400, "chat completions require streaming")
    return StreamingResponse(sse(sid, body.get("messages", []), body.get("model", "implementai")),
                             media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.post("/llm/{sid}/phone/chat/completions")
async def phone_chat_completions(sid: str, request: Request):
    """Called by the AGORA agent that is on the phone with the specialist."""
    sess = await state.get_session(sid)
    secret = ((sess or {}).get("phone_call") or {}).get("secret")
    if not sess or not secret:
        raise HTTPException(404, "unknown phone call")
    if request.headers.get("authorization", "") != f"Bearer {secret}":
        log.warning("phone LLM auth mismatch for %s", sid)
        raise HTTPException(401, "bad api key")
    body = await request.json()
    return StreamingResponse(sse(sid, body.get("messages", []), body.get("model", "implementai"), phone=True),
                             media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.post("/llm/{sid}/phone/tool/{name}")
async def phone_tool(sid: str, name: str, request: Request):
    """Tools of the Agora phone agent (Agora calls these while Claude talks to the specialist)."""
    from ..session import escalation
    sess = await state.get_session(sid)
    secret = ((sess or {}).get("phone_call") or {}).get("secret")
    try:
        body = await request.json()
    except ValueError:
        body = {}
    if not sess or not secret or not isinstance(body, dict) or body.get("secret") != secret:
        log.warning("phone tool auth failed for %s", sid)
        raise HTTPException(401, "unauthorized")
    args = body.get("arguments") or body.get("args") or body.get("parameters") or body
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    log.info("phone tool %s for %s: %s", name, sid, {k: v for k, v in body.items() if k != "secret"})
    if name == "confirmjoining":
        eta = args.get("eta_minutes") if isinstance(args, dict) else None
        await escalation.specialist_joining(sid, eta if isinstance(eta, int) else None)
        return {"result": "Done: the customer has been told you're joining. Thank them and say goodbye."}
    if name == "answer":
        ans = str((args or {}).get("answer", "")) if isinstance(args, dict) else ""
        ok = await escalation.phone_answer(sid, ans)
        return {"result": "Done: the customer will hear your answer now. Thank them and say goodbye." if ok
                else "There was no open question (maybe it was already answered on Slack). Thank them and say goodbye."}
    if name == "noanswer":
        await escalation.phone_no_answer(sid, str((args or {}).get("note", ""))[:300] if isinstance(args, dict) else "")
        return {"result": "Done. Thank them and say goodbye."}
    if name == "cannotjoin":
        await escalation.specialist_cannot_join(sid, str((args or {}).get("note", ""))[:300] if isinstance(args, dict) else "")
        return {"result": "Done: the customer has been told the team will follow up. Thank them and say goodbye."}
    raise HTTPException(404, "unknown tool")
