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


async def sse(sid: str, messages: list[dict], model: str, phone: bool = False):
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    yield _chunk(cid, model, {"role": "assistant", "content": ""})
    try:
        async for text in (phone_brain.respond(sid, messages) if phone else brain.respond(sid, messages)):
            yield _chunk(cid, model, {"content": text})
    except Exception as e:
        log.exception("brain failed")
        await state.add_event(sid, "error", f"Brain error: {str(e)[:200]}")
        yield _chunk(cid, model, {"content": "Sorry, I had a hiccup. Could you say that again?"})
    yield _chunk(cid, model, {}, "stop")
    yield "data: [DONE]\n\n"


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
