"""The brain: GPT (vision) + OCR text + tools, with a scripted fallback when no OpenAI key is set."""
import base64
import json
import logging
import re
from collections.abc import AsyncIterator

from ..config import get_settings
from ..db import get_db
from ..session import state
from ..vision import ocr
from . import prompt, tools

log = logging.getLogger("brain")
MAX_ROUNDS = 5


def _client():
    from openai import AsyncOpenAI

    return AsyncOpenAI(api_key=get_settings().openai_api_key)


def _last_user_text(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                return " ".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    return ""


async def _with_screen(sid: str, messages: list[dict], screen_shared: bool) -> list[dict]:
    """Attach the latest screen frame + OCR text to the last user message."""
    msgs = [m for m in messages if m.get("role") in ("user", "assistant")][-16:]
    frame = await ocr.latest_frame(sid) if screen_shared else None
    if not msgs or msgs[-1].get("role") != "user":
        msgs.append({"role": "user", "content": "(customer is silent)"})
    last = msgs[-1]
    text = last["content"] if isinstance(last["content"], str) else _last_user_text([last])
    if frame:
        b64 = base64.b64encode(frame["jpeg"]).decode()
        last = {"role": "user", "content": [
            {"type": "text", "text": f"{text}\n\n[Screen OCR text]\n{frame['text'][:2500]}"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "auto"}},
        ]}
    else:
        last = {"role": "user", "content": f"{text}\n\n[No screen shared]"}
    return msgs[:-1] + [last]


async def respond(sid: str, messages: list[dict]) -> AsyncIterator[str]:
    """Yield spoken text chunks for one customer turn."""
    sess = await state.get_session(sid)
    user_text = _last_user_text(messages)
    await state.add_transcript(sid, "customer", user_text)
    out = []
    gen = _gpt(sid, sess, messages) if get_settings().openai_api_key else _scripted(sid, user_text)
    async for chunk in gen:
        out.append(chunk)
        yield chunk
    await state.add_transcript(sid, "ai", "".join(out))


async def _gpt(sid: str, sess: dict, messages: list[dict]) -> AsyncIterator[str]:
    client = _client()
    system = await prompt.build(sid)
    convo = [{"role": "system", "content": system}] + await _with_screen(sid, messages, sess.get("screen_shared"))
    for _ in range(MAX_ROUNDS):
        stream = await client.chat.completions.create(
            model=get_settings().openai_model, messages=convo, tools=tools.SCHEMAS, stream=True, temperature=0.3)
        text, calls = "", {}
        async for chunk in stream:
            if not chunk.choices:
                continue
            d = chunk.choices[0].delta
            if d.content:
                text += d.content
                yield d.content
            for tc in d.tool_calls or []:
                c = calls.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                c["id"] = tc.id or c["id"]
                if tc.function:
                    c["name"] += tc.function.name or ""
                    c["args"] += tc.function.arguments or ""
        if not calls:
            return
        if text and not text.endswith((" ", ".", "!", "?")):
            yield " "
        convo.append({"role": "assistant", "content": text or None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
            for c in calls.values()]})
        for c in calls.values():
            try:
                args = json.loads(c["args"] or "{}")
            except json.JSONDecodeError:
                args = {}
            await state.add_event(sid, "tool", f"AI used {c['name']}", {"args": args})
            try:
                result = await tools.run_tool(sid, c["name"], args)
            except Exception as e:  # tool failure must not kill the call
                log.exception("tool %s failed", c["name"])
                result = {"error": str(e)[:300]}
            convo.append({"role": "tool", "tool_call_id": c["id"], "content": tools.dumps(result)})
        # refresh the system prompt so the next round sees the new state
        convo[0] = {"role": "system", "content": await prompt.build(sid)}
    yield "Sorry, give me a second."


# ---------------- Scripted fallback (no OpenAI key): deterministic, uses OCR + state only ----------------

DONE_WORDS = re.compile(r"\b(done|did it|next|ok(ay)?|finished|ready|yes|saved|clicked)\b", re.I)
HUMAN_WORDS = re.compile(r"\b(human|person|agent|someone|real people|specialist)\b", re.I)


async def _scripted(sid: str, user_text: str) -> AsyncIterator[str]:
    sess = await state.get_session(sid)
    db = get_db()
    if HUMAN_WORDS.search(user_text or ""):
        yield "Of course. I'm bringing in a specialist, please stay on the call."
        await tools.run_tool(sid, "call_human", {"reason": "Customer asked for a person"})
        return
    guide = await state.get_guide(sess)
    if not guide:
        guides = await db.guides.find({"pack_id": sess["pack_id"]}).to_list(50)
        words = set(re.findall(r"[a-z]+", (user_text or "").lower()))
        best = max(guides, key=lambda g: len(words & set(g.get("keywords", "").split())), default=None)
        if best and words & set(best.get("keywords", "").split()):
            await tools.run_tool(sid, "select_guide", {"guide_id": best["_id"]})
            sess = await state.get_session(sid)
            guide = best
        else:
            titles = "; or ".join(g["title"] for g in guides[:3])
            yield f"Hi {sess['customer_name']}! What can I help you with today? For example: {titles}."
            return
    if not sess.get("screen_shared"):
        yield "I can only guide you if I can see your screen. Please click the Share screen button."
        return
    step = state.current_step(sess, guide)
    if not step:
        yield guide.get("done_message") or "We're all done."
        return
    if DONE_WORDS.search(user_text or ""):
        res = await tools.run_tool(sid, "mark_step_done", {"evidence": user_text})
        if res.get("done"):
            if res.get("all_steps_done"):
                yield f"Great. {guide.get('done_message', '')}"
                await tools.run_tool(sid, "finish_and_report", {"outcome": "Resolved"})
                return
            nxt = state.current_step(await state.get_session(sid), guide)
            if nxt and nxt.get("test_id") and not nxt.get("success_text"):
                yield "Great. Wait, I'll test it. "
                t = await tools.run_test_core(sid, nxt["test_id"])
                if t.get("passed"):
                    await state.advance_if(sid, sess["step_index"] + 1)
                    yield f"The test passed: {t['detail']} {guide.get('done_message', '')}"
                    await tools.run_tool(sid, "finish_and_report", {"outcome": "Resolved"})
                else:
                    yield "The test didn't pass. I'm bringing in a specialist, please stay on the call."
                return
            yield f"Great. Next: {res['next_instruction']}"
            return
        r = await tools.run_tool(sid, "retry_step", {"reason": "screen does not show success yet"})
        if r.get("level", 4) >= 4:
            yield "This one is tricky. Would you like me to bring in a person from our team?"
        else:
            yield f"Not quite yet. {r.get('say_simpler', step['instruction'])}"
        return
    yield step["instruction"]


async def phrase_expert_answer(sid: str, question: str, answer: str) -> str:
    sess = await state.get_session(sid)
    name = (sess.get("expert") or {}).get("name", "my colleague")
    if not get_settings().openai_api_key:
        return f"Good news, I heard back from {name}. They say: {answer}"
    try:
        r = await _client().chat.completions.create(model=get_settings().openai_model, temperature=0.3, messages=[
            {"role": "system", "content": "Rephrase an expert's answer for a non-technical customer on a voice call. "
                                          "1-2 short spoken sentences. Start with 'Good news, I heard back from my team.'"},
            {"role": "user", "content": f"Question: {question}\nExpert answer: {answer}"}])
        return r.choices[0].message.content or answer
    except Exception:
        return f"Good news, I heard back from {name}. They say: {answer}"
