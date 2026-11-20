"""The brain: Claude Haiku (vision) + OCR text + tools, with a scripted fallback when no Claude key is set.

Token budget is deliberately small: low effort, short replies, last 6 messages only, and the screenshot is
sent only when the screen text changed since Claude last saw it (OCR text otherwise).
"""
import asyncio
import base64
import io
import logging
import random
import re
import time
from collections.abc import AsyncIterator

import anthropic
from PIL import Image

from ..config import get_settings
from ..db import get_db
from ..session import intents, pinpoint, state
from ..vision import dom, ocr
from . import prompt, tools
from .. import i18n
from ..session import language

log = logging.getLogger("brain")
MAX_ROUNDS = 4
MAX_TOKENS = 1024          # includes the model's brief thinking: 300 cut replies off mid-sentence. Length is set by the prompt
HISTORY = 6                # messages of conversation sent per turn
IMAGE_MAX_W = 1024         # ~800 image tokens instead of ~1600+
OCR_CHARS = 1500

_client_obj: anthropic.AsyncAnthropic | None = None
_last_image_text: dict[str, str] = {}   # session -> OCR text of the last screenshot Claude saw


def _client() -> anthropic.AsyncAnthropic:
    global _client_obj
    if _client_obj is None:
        _client_obj = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, max_retries=2, timeout=30.0)
    return _client_obj


def _last_user_text(messages: list[dict]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                return " ".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _shrink(jpeg: bytes) -> bytes:
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    if img.width > IMAGE_MAX_W:
        img = img.resize((IMAGE_MAX_W, int(img.height * IMAGE_MAX_W / img.width)))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=70)
    return out.getvalue()


def _history(messages: list[dict]) -> list[dict]:
    """Agora's history -> last few plain-text turns, starting with a user turn."""
    out = []
    for m in messages:
        if m.get("role") not in ("user", "assistant"):
            continue
        c = m.get("content")
        text = c if isinstance(c, str) else _last_user_text([{"role": "user", "content": c}])
        if text and text.strip():
            out.append({"role": m["role"], "content": text.strip()})
    out = out[-HISTORY:]
    while out and out[0]["role"] != "user":
        out.pop(0)
    if not out or out[-1]["role"] != "user":
        out.append({"role": "user", "content": "(customer is silent)"})
    return out


HISTORY_LINES = 8


async def _history_from_transcript(sid: str, messages: list[dict]) -> list[dict]:
    """The conversation from OUR transcript (MongoDB), not Agora's: Agora's history restarts whenever the agent re-joins
    (a language switch), and then the AI forgot what was said. The current turn (with any notes) comes from messages."""
    current = _history(messages)[-1]
    sess = await state.get_session(sid)
    tr = [l for l in (sess.get("transcript") or []) if l["role"] in ("ai", "customer", "expert") and l["text"].strip()]
    if tr and tr[-1]["role"] != "ai" and tr[-1]["text"].strip() in current["content"]:
        tr = tr[:-1]                                   # that's the current turn itself
    out: list[dict] = []
    for l in tr[-HISTORY_LINES:]:
        role = "assistant" if l["role"] == "ai" else "user"
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + l["text"]
        else:
            out.append({"role": role, "content": l["text"]})
    while out and out[0]["role"] != "user":
        out.pop(0)
    if out and out[-1]["role"] == "user":
        out[-1]["content"] += "\n" + current["content"]
    else:
        out.append(current)
    return out


async def _with_screen(sid: str, msgs: list[dict], screen_shared: bool) -> list[dict]:
    """Attach OCR text always; attach the screenshot only when the screen changed since Claude last saw it."""
    frame = await ocr.latest_frame(sid) if screen_shared else None
    last = msgs[-1]
    if not frame:
        return msgs[:-1] + [{"role": "user", "content": f"{last['content']}\n\n[No screen shared]"}]
    if frame.get("ours"):
        # Seen live (82d4f657): the meeting page's own Steps panel read as the product's screen.
        return msgs[:-1] + [{"role": "user", "content": f"{last['content']}\n\n[Their screen shows THIS meeting page "
                             "(you, the steps list, captions), not the product. Nothing on it is the product: tell them "
                             "to go to the product's tab first.]"}]
    exact = frame.get("source") == "page"
    label = "[Screen text, exact from the page]" if exact else "[Screen OCR text]"
    content = [{"type": "text", "text": f"{last['content']}\n\n{label}\n{frame['text'][:OCR_CHARS]}"}]
    if exact:
        # The page's real text and states came from the extension: no screenshot, so nothing to misread (and a
        # smaller, faster request).
        _last_image_text[sid] = frame["text"]
    elif _last_image_text.get(sid) != frame["text"]:
        small = await asyncio.to_thread(_shrink, frame["jpeg"])
        content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                       "data": base64.standard_b64encode(small).decode()}})
        _last_image_text[sid] = frame["text"]
    else:
        content[0]["text"] += "\n(Screen unchanged since the last screenshot you saw.)"
    return msgs[:-1] + [{"role": "user", "content": content}]


BACKGROUND_NOTE = ("[The customer's microphone showed no speech just now, so this line may be a TV or another person in "
                   "the room. If it doesn't fit this conversation, reply only: \"Sorry, was that for me?\" Otherwise "
                   "answer it normally.]")


def _append_note(messages: list[dict], note: str) -> list[dict]:
    msgs = [dict(m) for m in messages]
    for m in reversed(msgs):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):
                m["content"] = c + [{"type": "text", "text": note}]
            else:
                m["content"] = f"{c or ''}\n{note}"
            break
    return msgs


def _said_again(sess: dict, text: str, within: float = 5.0) -> bool:
    """The customer's last line is this same sentence, a moment ago (Agora asked twice for one utterance)."""
    last = next((l for l in reversed(sess.get("transcript") or []) if l["role"] == "customer"), None)
    norm = lambda s: " ".join(s.lower().split()).strip(" .?!")
    return bool(last and time.time() - last["ts"] < within and norm(last["text"]) == norm(text))


async def _expert_still_talking(sid: str) -> bool:
    """Teach calls: Agora ends the turn after 2 s of silence (its maximum); wait the rest of the 3 s (Rujal: "if I'm
    silent for 3 seconds, then it should only ask") and say nothing if the expert has started talking again."""
    from ..session import talk  # local import: avoid cycle
    hold = get_settings().teach_reply_hold_s
    if hold <= 0:
        return False
    t0 = time.time()
    await asyncio.sleep(hold)
    t = talk.get(sid)
    # Only talking that began after this turn counts: Agora has just heard 2 s of silence, so a "talking" that never
    # stopped since before is a sound in the room, not the expert (seen live, 8e80fbeb: the page's mic level never
    # dropped, every reply was held back, and the AI never said a word).
    return t.customer and t.customer_start >= t0 - 0.3


# ---------------- customer calls: let them finish, like a person ----------------
# Rujal (b1ec54af): "it should speak when the customer is quiet for 3-4 seconds, like a human does". Agora's semantic
# end-of-speech answered half sentences in ~1 s ("Yeah. So", "Okay. I will click the"). In 267 English lines from past
# calls, 223 ended in "." or "?" and almost all of the other 44 were cut-off halves ("Okay. I got", "Am I on the",
# "Like, I want"): the recognizer only closes a sentence it heard finish. So a line that stops mid-sentence waits for
# ~3 s of quiet before the answer (and none if they go on); a finished sentence is still answered at once.
_TRAIL_WORDS = {
    "so", "and", "but", "or", "because", "cause", "the", "a", "an", "to", "of", "for", "with", "from", "by", "into",
    "like", "um", "uh", "umm", "uhh", "er", "erm", "i", "i'm", "my", "your", "is", "are", "was", "were", "will",
    "would", "can", "could", "should", "if", "also", "just", "actually", "basically", "then", "regarding",
    # Hindi / Hinglish ("aur", "toh", "matlab": more is coming)
    "aur", "toh", "ki", "ke", "ka", "matlab", "lekin", "kyunki", "ya", "jo", "phir", "fir",
    "और", "तो", "कि", "के", "का", "की", "मतलब", "लेकिन", "क्योंकि", "या", "जो", "फिर",
}
_SHORT_ANSWER = re.compile(r"^\W*(yes|yeah|yep|no|nope|okay|ok|sure|done|haan|ha|nahi|ji|हाँ|हां|नहीं|जी)\W*$", re.I)


def _trails_off(text: str, language: str | None = None) -> bool:
    """Did they stop mid-sentence? (no full stop at the end, a joining word last, or a trailing comma / dots)"""
    t = (text or "").strip()
    if not t or _SHORT_ANSWER.match(t):
        return False
    if t.endswith(("...", "…", ",", "-", "—")):
        return True
    if t.endswith("?"):
        return False
    words = re.findall(r"[\w'’]+", t.lower())
    if words and words[-1].replace("’", "'") in _TRAIL_WORDS:
        return True
    # No sentence end at all: only in English, whose recognizer reliably closes a finished sentence.
    return i18n.is_english(language) and len(words) >= 2 and not re.search(r"[.!?।]$", t)


async def _goes_on(sid: str) -> bool:
    """They stopped mid-sentence: wait (reply_hold_s, on top of Agora's own end-of-speech wait: ~3 s of quiet in all)
    before answering. True if they start talking again meanwhile: a new sound on their mic after the turn ended. A
    sound that never stopped (a fan, a stuck mic level) doesn't count, so the answer is never held for ever."""
    from ..session import talk  # local import: avoid cycle
    hold = get_settings().reply_hold_s
    t = talk.get(sid)
    if hold <= 0 or not t.known:
        return False                  # no meeting page signals (phone, typed chat): answer as usual
    was = t.customer
    deadline = time.time() + hold
    while time.time() < deadline:
        await asyncio.sleep(0.1)
        if t.customer and not was:
            return True
        was = t.customer
    return False


HELD_WAIT_S = 6.0


async def _answer_held(sid: str, since: float) -> None:
    """A half sentence wasn't answered because they went on talking. Their next words normally come as a new turn and
    get the answer (with the half before it). If none come (a noise, or nothing was recognised), answer what they said,
    so the call never goes quiet."""
    from ..session import talk, voice  # local import: avoid cycle
    try:
        await asyncio.sleep(HELD_WAIT_S)
        for _ in range(16):                         # up to ~8 s more while someone is talking
            sess = await state.get_session(sid)
            if not sess or not sess.get("agent_id") or state.listening(sess):
                return
            tr = sess.get("transcript") or []
            if any(line["ts"] > since for line in tr):
                return                              # they said more (that turn answers it all), or the AI spoke
            if talk.get(sid).customer or talk.ai_busy(sid, tr):
                await asyncio.sleep(0.5)
                continue
            break
        else:
            return
        await state.add_event(sid, "voice", "They stopped mid-sentence and said nothing more: the AI answers it")
        note = ("[Event] They stopped mid-sentence a few seconds ago (their words are above) and haven't said more. "
                "Answer what they said so far, or ask what they meant, in one short sentence.")
        await voice.say_stream(sid, respond(sid, [{"role": "user", "content": note}], event=True), who="held")
    except Exception:
        log.exception("answering a half sentence failed")


def fire_digest(sid: str) -> None:
    from ..learn import curious  # local import: avoid cycle
    from ..ws import fire
    fire(curious.digest(sid))


async def respond(sid: str, messages: list[dict], event: bool = False) -> AsyncIterator[str]:
    """Yield spoken text chunks for one customer turn (or, with event=True, for a UI event like a click)."""
    sess = await state.get_session(sid)
    user_text = _last_user_text(messages)
    if sess.get("kind") == "teach":
        if not event and not user_text.strip():
            return                     # no words recognised: never talk over the expert about nothing
        from ..learn import curious  # local import: avoid cycle
        answering = "" if event else _answering(sess)
        asked = False
        if not event:
            fresh = _fresh_words(sess, user_text)       # Agora sends the unanswered words again: keep only new ones
            if not fresh:
                return
            await state.add_transcript(sid, "expert", fresh)
            messages = _with_last_user(messages, fresh)
            asked = bool(_ASKS_AI.search(fresh))
            if not answering and not asked:
                # They're explaining the demo: listen and learn, say nothing (Rujal, call b41bf5b0: "it interrupts me
                # so much, I'm not able to explain the demo; only when I'm quiet for 5 seconds should it ask"). The
                # questions loop asks after 5 s of quiet (learn/curious.py); a question to the AI is answered at once.
                fire_digest(sid)
                return
        # Write the reply now, while waiting to be sure they've stopped (Rujal: "when the person stops for 2 seconds,
        # then the AI should ask"): Agora ends the turn after 1 s of quiet, the reply is ready at 2 s and said then.
        chunks: asyncio.Queue = asyncio.Queue()

        async def write():
            try:
                async for c in _apprentice(sid, sess, messages, answering):
                    await chunks.put(c)
            finally:
                await chunks.put(None)
        writing = asyncio.create_task(write())
        curious.replying.add(sid)
        try:
            if not event and not asked and await _expert_still_talking(sid):
                writing.cancel()
                fire_digest(sid)
                return                 # they only paused: what they said stays in the transcript for the next reply
            out = []
            while (c := await chunks.get()) is not None:
                out.append(c)
                yield c
            await state.add_transcript(sid, "ai", "".join(out))
        finally:
            curious.replying.discard(sid)
        if not event:
            from ..ws import fire
            fire(curious.digest(sid))         # did that answer one of its questions? anything new it doesn't get?
        return
    if not event and state.listening(sess):
        # A voice sample is playing in the call: stay silent (an empty reply makes Agora say nothing).
        return
    if sess.get("voice_only") and sess.get("human_joined"):
        # A person took the call and brought the AI back only to say what they type (/say): it answers nothing
        # itself (two voices answering the customer); their words still go in the transcript for the specialist.
        if not event and user_text.strip() and not _said_again(sess, user_text):
            await state.add_transcript(sid, "customer", user_text)
        return
    if not event and not user_text.strip():
        return                         # no words recognised: nothing to answer (talk/observer handle "didn't catch that")
    plain_turn = True             # an ordinary question or answer (not a language check, not maybe-the-TV)
    visual_note = ""              # they asked to be shown: what the model is told about the arrows
    if not event:
        from ..session import talk, voice  # local import: avoid cycle
        heard_voice = talk.spoke_recently(sid)
        if not _said_again(sess, user_text):         # Agora re-sends a turn it dropped: one line, not two
            await state.add_transcript(sid, "customer", user_text)
        voice.claim(sid, voice.P_FOLLOW, "answer")    # they spoke: slower remarks from before are out of date
        if sess.get("kind", "help") == "help" and sess["mode"] != "done" and intents.wants_human(user_text):
            # "I want real-person support" / "you're not able to assist me": the specialist is called at once, no
            # model in between (Rujal: "as soon as the person says it, immediately call that person").
            line = await _human_turn(sid, sess, user_text)
            yield line
            await state.add_transcript(sid, "ai", line)
            return
        if not heard_voice:
            last_ai = next((l for l in reversed(sess.get("transcript") or []) if l["role"] == "ai"), None)
            known = intents.classify(user_text) in ("done", "wait", "confused", "where") or \
                pinpoint.pinpoint_request(user_text)[0]
            if len(user_text.split()) <= 3 and not known and not (last_ai and last_ai["text"].rstrip().endswith("?")):
                return            # a few stray words with no voice on their mic: say nothing (not "was that for me?")
            talk.get(sid).background_at = time.time()
            messages = _append_note(messages, BACKGROUND_NOTE)
            plain_turn = False
        elif intents.wants_visual(user_text):
            # "Can you just guide me through the arrows" (b1ec54af 520 s: "Arrows are on the way." and nothing was
            # drawn): the arrow goes on the current instruction now (before any pause for the rest of the sentence),
            # and on every instruction after it.
            from ..session import expect as _expect  # local import: avoid cycle
            shown = await _expect.show_always(sid)
            visual_note = ("[They asked to be SHOWN on their screen. From now on every instruction is drawn there "
                           "automatically (arrow + red circle)" + (", and the current one is drawn right now" if shown
                                                                   else "") +
                           ". Don't promise arrows or say they're coming: give the next action with exactly where it is "
                           "on the screen, and call instruct for it.]")
        if heard_voice and _trails_off(user_text, sess.get("language")):
            held_at = time.time()
            if await _goes_on(sid):
                # They paused mid-sentence and are talking again: nothing now. Their words are in the transcript and
                # the next turn answers all of it (and if no more words come, _answer_held does).
                await state.add_event(sid, "voice", f"✋ They paused mid-sentence (\"{user_text[-40:]}\") and went "
                                                    "on: the AI lets them finish")
                from ..ws import fire
                fire(_answer_held(sid, time.time()))
                return
            if any(l["role"] == "ai" and l["ts"] > held_at
                   for l in (await state.get_session(sid) or {}).get("transcript") or []):
                return      # meanwhile the AI reacted ("Okay, I will click the" + the click: "Nice. Now ..."): one voice
        from ..session import walk as _walk  # local import: avoid cycle
        await _walk.settled(sid)                     # a click still being reacted to: answer about the new page
        before = messages
        messages, asked_lang = await _language_turn(sid, sess, user_text, messages)
        if asked_lang or messages is not before:
            plain_turn = False            # a language question or switch: no filler before it
        if asked_lang and not get_settings().anthropic_api_key:
            yield asked_lang
            await state.add_transcript(sid, "ai", asked_lang)
            return
        if sess.get("phase") == "confirm" and sess["mode"] == "guiding" and not asked_lang:
            # The AI read out their ticket and asked "is that the problem?": a plain yes moves on at once.
            line, messages = await _confirm_turn(sid, sess, user_text, messages)
            if line:
                yield line
                await state.add_transcript(sid, "ai", line)
                return
        if visual_note and not asked_lang:
            messages = _append_note(messages, visual_note)
        # The few short things first-time users say all the time ("ruko", "samajh nahi aaya", "ho gaya"): answered
        # at once, without the model, so the AI stays in charge of the call (also after the fix, when they ask more).
        intent = intents.classify(user_text) if sess["mode"] in ("guiding", "done") and not asked_lang else None
        if intent in ("wait", "confused", "done"):
            line, messages = await _intent_turn(sid, sess, intent, messages)
            if line == HANDLED:
                return
            if line:
                yield line
                await state.add_transcript(sid, "ai", line)
                return
        # "Where is X?" / "can you locate it?": answer at once, no model ("Okay, pointing at it now."), and draw the
        # border right after that line has been said (never before it).
        asked, phrase = pinpoint.pinpoint_request(user_text)
        if not asked and (intent == "where" or (not asked_lang and intents.classify(user_text) == "where")):
            asked, phrase = True, ""                  # "kahan hai?" / "dikh nahi raha": what we were just talking about
        if asked:                                     # also after the guide is done: anything on their screen
            label, on_screen = await pinpoint.resolve_label(sid, phrase)
            from ..session import walk  # local import: avoid cycle
            way = await walk.where_for_question(sid, label) if label else None
            if way:
                # It's on another page (Rujal, 3df285eb: "where is it?" -> "Okay, pointing at it now", with nothing
                # to point at): say where they are and the click back, and point at that.
                line = way["line"] if i18n.is_english(sess.get("language")) else \
                    await i18n.translate(way["line"], sess.get("language"))
                from ..ws import fire
                fire(pinpoint.show_after_speaking(sid, way["label"], "asked"))
                yield line
                await state.add_transcript(sid, "ai", line)
                await state.update(sid, {"focus_target": way["label"]}, publish=False)
                return
            if label and on_screen:
                line = await intents.line("pointing", sess.get("language"))     # a fixed line: no translation call
                from ..ws import fire
                fire(pinpoint.show_after_speaking(sid, label, "asked"))
                yield line
                await state.add_transcript(sid, "ai", line)
                await state.update(sid, {"focus_target": label}, publish=False)
                return
            elif label:
                # Not matched on the screen text as they said it (it may be written in English while they asked in
                # Hindi: "फोन नंबर" for "Phone Numbers"). Claude looks: point if it's there, else say how to get there.
                messages = _append_note(messages, f"[They asked you to show where '{label}' is. Look at the screen "
                                                  "text: if it's there (maybe in other words or another language), "
                                                  "call point_at with its exact visible text and say where it is in a "
                                                  "few words. If it isn't on their screen, tell them how to get to "
                                                  "it.]")
    out = []
    turn_at = time.time()
    if not event and plain_turn and get_settings().anthropic_api_key and intents.words(user_text) >= 4:
        # RAG: the help docs that match what they just said (meaning search, ~20 ms) go with the question, so the
        # answer is grounded without a search_docs round trip (~1 s).
        messages = await _with_docs(sid, sess, user_text, messages)
        if _PAST.search(user_text):                 # "where was it before?" -> what the screen showed back then
            messages = await _with_memory(sid, user_text, messages)
        from ..agents import plan  # local import: avoid cycle
        plan.maybe_start(sid, sess, user_text)      # no guide for this problem yet: think the whole fix through once
    if not event and plain_turn and get_settings().instant_filler and get_settings().anthropic_api_key \
            and intents.words(user_text) > 2:
        # Heard you: a one-word reaction now (Agora speaks it at once), the answer follows from Claude.
        filler = await _filler(sess.get("language"))
        out.append(filler)
        yield filler
        _acked[sid] = time.time()                 # (Claude's own "Yes." / "Okay." right after it is dropped)
        messages = _append_note(messages, f"[You already said \"{filler.strip()}\" aloud: go straight to the answer, "
                                          "no acknowledgement first.]")
    gen = _claude(sid, sess, messages) if get_settings().anthropic_api_key else _scripted(sid, user_text, event)
    async for chunk in gen:
        out.append(chunk)
        yield chunk
    reply = "".join(out)
    from ..session import voice as _voice  # local import: avoid cycle
    if _voice.stream_dropped():
        # Spoken by say_stream and dropped part-way (out of date): only what was actually said is on screen.
        reply = " ".join(_voice.stream_state()["said"])
        if not reply.strip():
            return
    await state.add_transcript(sid, "ai", reply)
    from ..session import expect  # local import: avoid cycle
    cur = expect.current(sid)
    needs = bool(get_settings().anthropic_api_key and _INSTRUCTION.search(reply) and (not cur or cur.set_at < turn_at))
    if needs and cur and cur.source == "step":
        # Still the guide's own step (it names that button): the guide already watches for it.
        needs = not any(expect._norm(a) and expect._norm(a) in expect._norm(reply)
                        for a in expect._alts(cur.target or cur.value))
    if needs:
        # It gave an instruction but didn't say what to watch for: work it out, so the moment they do it counts.
        from ..ws import fire
        fire(expect.plan_next(sid, reply.strip()))
    # Remember what the AI just talked about, so "where is it?" next turn means that.
    frame = await ocr.latest_frame(sid)
    sess = await state.get_session(sid)
    step = state.current_step(sess, await state.get_guide(sess))
    focus = pinpoint.focus_from_reply(reply, frame["items"] if frame and not frame.get("ours") else [],
                                      (step or {}).get("target_text", ""), step)
    if focus:
        await state.update(sid, {"focus_target": focus}, publish=False)


async def _human_turn(sid: str, sess: dict, user_text: str) -> str:
    """Call the specialist now (the On-call page rings while the line is being said); already called: say so."""
    if sess["mode"] == "handoff":
        return await intents.line("human_coming", sess.get("language"))
    from ..ws import fire
    fire(tools.run_tool(sid, "call_human", {"reason": f"Customer asked for a person: \"{user_text.strip()[:150]}\""}))
    await state.add_event(sid, "human", f"🙋 They asked for a person (\"{user_text.strip()[:60]}\"): calling at once")
    return await intents.line("human", sess.get("language"))


def _base(code: str | None) -> str:
    return "en" if i18n.is_english(code) else (code or "en")


async def _language_turn(sid: str, sess: dict, user_text: str, messages: list[dict]) -> tuple[list[dict], str]:
    """Languages, the human way:
    - "Can you speak Hindi?" -> switch now.
    - The customer starts speaking another language -> ASK first ("continue in Hindi, or stay in Marathi?").
    - Their answer -> switch, or stay (and don't ask about that language again).
    Returns (messages with a note for the model, the question text when we asked; used without Claude)."""
    current = sess.get("language") or "en"
    cur_name = i18n.lang(current)["name"]
    offer = sess.get("lang_offer")
    want = i18n.requested_language(user_text, current)
    if offer and time.time() - offer.get("ts", 0) < 180 and not want:
        ans = i18n.offer_reply(user_text, offer["code"], current)
        if ans == "switch":
            want = offer["code"]
        elif ans == "stay":
            await state.update(sid, {"lang_offer": None, "lang_declined": list({*(sess.get("lang_declined") or []),
                                                                                  offer["code"]})}, publish=False)
            await state.add_event(sid, "language", f"Customer chose to stay in {cur_name}")
            return _append_note(messages, f"[They want to stay in {cur_name}. Say one short sentence in {cur_name} that "
                                          "you'll continue in it, then carry on helping. Don't call switch_language.]"), ""
    if want and _base(want) != _base(current):
        name = i18n.lang(want)["name"]
        await state.update(sid, {"lang_offer": None}, publish=False)
        await language.switch(sid, want, delay_s=5)
        return _append_note(messages, f"[The language is being switched to {name} right now. Reply with ONE short "
                                      f"sentence in {name} saying you'll continue in {name}. Don't call switch_language.]"), ""
    spoken = i18n.detect_language(user_text)
    if spoken and _base(spoken) != _base(current) and spoken not in (sess.get("lang_declined") or []) \
            and not (offer and offer.get("code") == spoken):
        name = i18n.lang(spoken)["name"]
        await state.update(sid, {"lang_offer": {"code": spoken, "ts": time.time()}}, publish=False)
        await state.add_event(sid, "language", f"Customer is speaking {name}; asked whether to continue in {name}")
        question = (f"I hear you're speaking {name}. Would you like to continue in {name}, or stay in {cur_name}?")
        return _append_note(messages, f"[LANGUAGE CHECK: the customer just spoke {name}, but you're speaking {cur_name}. "
                                       f"Reply ONLY with one short question, first in {name}, then the same question in "
                                       f"{cur_name}: would they like to continue in {name}, or stay in {cur_name}? Don't "
                                       "answer anything else yet, don't call switch_language.]"), question
    return messages, ""


# Sentences that describe the AI's own plan instead of talking to the customer (seen with thinking off: "Hindi-speaking
# guide. Current step 1: open the Models tab."). Never spoken.
_META = re.compile(r"(current step|\bstep \d+\s*[:(]|\bthe customer\b|\bcustomer is\b|speaking guide|\bthe guide\b|"
                   r"\binstruct\b|mark_step_done|select_guide|point_at|\btool\b|\[event\]|waiting for:|open tabs|"
                   r"recent actions|verified on|screen fact|"
                   # narrating its own bookkeeping (seen live: "Marking this step done.")
                   r"\bmarking\b[^.!?।]*\b(done|complete|completed|finished)\b|\bmark(ed)? (this|the|that) step\b|"
                   r"\b(this|that) step (is )?(done|complete)|"
                   r"\bi'?ll (call|mark|use|record)\b|\blet me (mark|call|record)\b)", re.I)


_ACK = re.compile(r"^\s*(yes|yeah|yep|okay|ok|sure|right|alright|got it|great|perfect|of course|hmm+|"
                  r"हाँ|हां|जी|जी हाँ|ठीक है|अच्छा|बिल्कुल)\s*[.!।]?\s*$", re.I)
_acked: dict[str, float] = {}


class _Sentences:
    """Streamed text -> whole sentences (Agora speaks per sentence anyway), dropping any that narrate the plan, and
    (after a filler) a bare first "Yes." (seen live: "Sure. Yes. Click the sliders...")."""

    def __init__(self, drop_ack: bool = False) -> None:
        self.buf = ""
        self.drop_ack = drop_ack

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out = []
        while True:
            m = re.search(r"[.!?।](?=\s)", self.buf)
            if not m:
                return out
            sentence, self.buf = self.buf[:m.end()], self.buf[m.end():]
            if _META.search(sentence):
                log.info("not speaking a plan sentence: %s", sentence.strip()[:120])
                continue
            if self.drop_ack:
                self.drop_ack = False
                if _ACK.match(sentence):
                    continue
            out.append(sentence)

    def flush(self) -> str:
        rest, self.buf = self.buf, ""
        if not rest.strip() or _META.search(rest):
            return ""
        return rest


_FILLERS = {"en": ("Okay.", "Sure.", "Right."), "hi": ("जी।", "अच्छा।", "ठीक है।")}
_filler_n: list[int] = [0]


async def _filler(code: str | None) -> str:
    _filler_n[0] += 1
    base = "en" if i18n.is_english(code) else (code or "en").split("-")[0]
    options = _FILLERS.get(base)
    if options:
        return options[_filler_n[0] % len(options)] + " "
    return (await i18n.translate("Okay.", code)) + " "


_PAST = re.compile(r"\b(before|earlier|previous(ly)?|last time|went back|go back|where was|was there|used to|"
                   r"pehle|pehele|pichle|pichhle|wapas|waapas|kahan tha|kaha tha|tha na|abhi tak)\b|पहले|पिछले|वापस|कहाँ था",
                   re.I)


async def _with_memory(sid: str, user_text: str, messages: list[dict]) -> list[dict]:
    """Retrieval over the screen memory (keyframes) for a question about earlier."""
    from ..session import keyframes
    found = await keyframes.search(sid, user_text, k=2)
    if not found:
        return messages
    block = " | ".join(f"{m['ago_s']} s ago ({m['why']}): " + "; ".join(m["lines"][:3]) for m in found)
    await state.add_event(sid, "rag", "🎞 Matched earlier screens: " + ", ".join(f"{m['ago_s']} s ago" for m in found))
    return _append_note(messages, f"[Earlier on their screen (screen memory): {block}]")


async def _with_docs(sid: str, sess: dict, user_text: str, messages: list[dict]) -> list[dict]:
    """Add the best-matching help docs (only clear matches) to the customer's turn."""
    try:
        from ..packs import docs
        hits = await docs.relevant(sess["pack_id"], user_text, k=2)
    except Exception as e:  # retrieval must never break a turn
        log.info("docs retrieval skipped: %s", e)
        return messages
    if not hits:
        return messages
    block = " | ".join(f"{h['title']}: {h['text'][:650]}" for h in hits)
    await state.add_event(sid, "rag", "📚 Matched help docs: " + ", ".join(h["title"] for h in hits))
    return _append_note(messages, f"[Help docs that match what they said (use only if relevant, in your own short "
                                  f"words): {block}]")


# Tools after which the model has nothing more to say this turn (saves a second round: ~1 s and tokens).
FINAL_TOOLS = {"instruct"}
# An instruction to do something on screen (English, Hinglish, Hindi): it needs something to watch for.
_INSTRUCTION = re.compile(
    r"\b(click|press|tap|open|close|go to|switch to|select|choose|pick|type|enter|scroll|turn (?:on|off)|"
    r"kholiye|kholo|band kar|dabaiye|dabao|chuniye|likhiye|jaiye|kijiye|kariye)\b|"
    r"क्लिक|खोलिए|खोलें|बंद कर|दबाइए|चुनिए|लिखिए|जाइए|कीजिए|करिए", re.I)


async def _confirm_turn(sid: str, sess: dict, user_text: str, messages: list[dict]) -> tuple[str, list[dict]]:
    """Their answer to "is this the problem?" (the ticket read out in the greeting). Yes -> start fixing it now (no
    model); anything else -> Claude works out the real problem from what they said."""
    from ..session.watcher import spoken  # local import: avoid cycle
    await state.update(sid, {"phase": "guide"})          # (the meeting page now points at Present, if not sharing)
    yn = intents.yes_no(user_text)
    guide = await state.get_guide(sess)
    if yn == "yes" and intents.words(user_text) <= 6 and guide:
        await state.add_event(sid, "ticket", "The customer confirmed the problem in their ticket")
        step = state.current_step(sess, guide)
        if not sess.get("screen_shared"):
            line = "Great, let's fix it together. First, please share your screen: click Present now, at the bottom."
        elif step:
            if step.get("actions"):
                await state.point_at_step(sid)          # one action at a time: wait for the first one not done yet
            line = f"Great, let's fix it together. {spoken(step, sid)}"
        else:
            line = "Great, let's fix it together."
        return await i18n.translate(line, sess.get("language")), messages
    await state.add_event(sid, "ticket", "The customer explained the problem in their own words")
    note = ("[OPENING: you read out their ticket and asked whether that's the problem; their answer is above. "
            + ("They said it isn't, or not exactly. " if yn == "no" else "") +
            "Work out their real problem from what they said (call select_guide when a guide fits; ask ONE short "
            "question only if it's still unclear), then give the first instruction. If their screen isn't shared "
            "yet, the first instruction is: click Present now, at the bottom.]")
    return "", _append_note(messages, note)


HANDLED = "\x00"     # an intent fully handled elsewhere: say nothing now (the reaction is on its way)


async def _intent_turn(sid: str, sess: dict, intent: str, messages: list[dict]) -> tuple[str, list[dict]]:
    """'wait' / 'confused' / 'done' answered at once. Returns (line to say, '' to let Claude answer, or HANDLED)."""
    from ..session import clips, expect  # local import: avoid cycle
    from ..session.watcher import spoken  # local import: avoid cycle
    lang = sess.get("language")
    e = expect.current(sid)
    step = state.current_step(sess, await state.get_guide(sess))
    if intent == "wait":
        expect.pause(sid, 40)
        await state.add_event(sid, "intent", "Customer asked to wait: the AI gives them time")
        return await intents.line("wait", lang), messages
    if intent == "confused":
        what = (e.say if e and e.source == "walk" else "") or (step or {}).get("simpler_hint") or \
            (e.say if e else "") or (spoken(step, sid) if step else "")
        if not what:
            return "", messages
        if not i18n.is_english(lang) and (step or {}).get("simpler_hint"):
            what = await i18n.translate(what, lang)
        await expect.show_now(sid, more=2)          # they need to SEE it: drawn now, and the next instruction too
        await state.add_event(sid, "intent", "Customer didn't understand: simpler words + shown on their screen")
        return f"{await intents.line('confused', lang)} {what}", messages
    # "done": check it ourselves before believing or doubting it
    seen = await expect.verify_now(sid)
    if seen is True and e:
        await expect.complete(sid, "they said done and the screen agrees")   # reacts like any finished step
        return HANDLED, messages
    if seen is False and e:
        await expect._show(sid, e, None)
        return f"{await intents.line('not_yet', lang)} {e.say or expect.describe(e)}".strip(), messages
    return "", _append_note(messages, "[They say they've done it. Check the screen: if it's done, carry on with the "
                                      "next instruction; if not, say what's still missing in a few words.]")


_SENT_END = re.compile(r"[.!?।](?=\s|$)")
_SENT_SPLIT = re.compile(r"(?<=[.!?।])\s+")
# "Let me check what it says." / "One moment." / "Main dekhta hoon.": a promise that more is coming this turn.
_PROMISE = re.compile(r"\b(let me (check|look|see|find|verify|test|read)|one (moment|sec(ond)?)|give me a "
                      r"(moment|sec(ond)?)|i'?ll (check|look)|checking)\b|"
                      r"\b(dekh|check kar)(ta|ti) (hoon|hun|hu)\b|देखता|देखती|चेक कर", re.I)

# One action per instruction (Rujal, 8e9b1b94: "Now open the Models tab, then the sliders icon on the Murf row."):
# a sentence that joins two actions says only the first; the next comes once they've done it.
_VERBS = r"(?:click|tap|press|open|close|select|choose|pick|go|switch|type|enter|set|change|copy|paste|scroll|find|turn)"
# ", then ..." / "and then ..." always start a second action; a bare "then" / "and" only before an action word.
_JOIN = re.compile(r"(?:\s*[,;]\s*(?:and\s+)?then|\s+and\s+then)\s+|(?:\s+then|\s*,?\s+and)\s+(?=" + _VERBS +
                   r"\b)", re.I)
_HAS_VERB = re.compile(r"\b" + _VERBS + r"\b", re.I)


def _one_action(sentence: str) -> str:
    """'Open PizzaCo Hindi Bot, then click Models.' -> 'Open PizzaCo Hindi Bot.' (only when both halves are actions:
    'Okay, click Models.' and 'Voice and Locale' stay as they are)."""
    m = _JOIN.search(sentence)
    if not m:
        return sentence
    head = sentence[:m.start()].rstrip(" ,;")
    if not head or not _HAS_VERB.search(head):
        return sentence
    tail = sentence[len(sentence.rstrip()):] or " "
    return head + "." + tail


# Where on their page, added to an instruction that doesn't say (Rujal: "it expects the person to know; open, close,
# left side, right side: the AI should say it in detail"): 'Click "AI agent".' -> 'Click "AI agent", on the left side.'
_VERB_FIRST = re.compile(r"^\s*(?:(?:okay|ok|great|good|nice|now|next|then|so|alright|right|sure|perfect|hmm+|oh yeah)"
                         r"[,.!]?\s+)*(?:click|tap|press|select|choose|pick|open)\s+(?:on\s+)?(?P<rest>.+?)\s*[.!]?\s*$",
                         re.I)
_QUOTED = re.compile(r"[\"“‘]([^\"”’]{2,60})[\"”’]")
_VAGUE_TARGET = {"it", "that", "this", "there", "here", "them", "one", "both", "the button", "that button", "this one"}


def _placed(sid: str, sentence: str, english: bool) -> str:
    if not english or dom.PLACE_WORDS.search(sentence):
        return sentence
    m = _VERB_FIRST.match(sentence)
    if not m:
        return sentence
    q = _QUOTED.search(sentence)
    target = q.group(1).strip() if q else re.sub(r"^(the|a|an)\s+|\s+(button|tab|link|option|field|box|icon|menu)$",
                                                 "", m.group("rest").strip(), flags=re.I)
    if len(target) < 3 or target.lower() in _VAGUE_TARGET:
        return sentence
    where = dom.place(sid, target)
    if not where:
        return sentence
    tail = sentence[len(sentence.rstrip()):]
    return dom.add_place(sentence.rstrip(), where) + tail


def _cap(spoken: str, text: str, max_sentences: int) -> tuple[str, bool]:
    """The part of `text` that still fits within max_sentences (counting what was already spoken). A sentence ends at
    . ! ? or । followed by a space (or the end of the piece), so "2.1" and "en-IN" are safe. Returns (text to speak,
    cap reached)."""
    done = len(_SENT_END.findall(spoken))
    if done >= max_sentences:
        return "", True
    out = []
    for i, ch in enumerate(text):
        out.append(ch)
        if ch in ".!?।" and (i + 1 == len(text) or text[i + 1].isspace()):
            done += 1
            if done >= max_sentences:
                return "".join(out) + " ", True
    return "".join(out), False


async def _claude(sid: str, sess: dict, messages: list[dict]) -> AsyncIterator[str]:
    client = _client()
    from ..session import apps  # local import: avoid cycle
    app_at_start = apps.current(sid)
    static, dynamic = await prompt.build_parts(sid)
    # Stable instructions first (cached), live state after. Kept fixed for the whole turn.
    system = [{"type": "text", "text": static, "cache_control": {"type": "ephemeral"}},
              {"type": "text", "text": dynamic}]
    convo = await _with_screen(sid, await _history_from_transcript(sid, messages), sess.get("screen_shared"))
    json_retries = 0
    rounds = 0
    spoken = ""                # what the customer has already heard this turn (so a tool round doesn't repeat it)
    # Hard cap on length (Rujal: judges get bored). The prompt asks for one sentence; the model often confirms first
    # ("Ears are Hindi.") and gives the action second, so two short sentences may be spoken (three if they asked
    # why/how/what). The rest of the model's text is not spoken; its tool calls still run.
    asked = _last_user_text(messages).lower()
    max_sentences = 3 if re.search(r"\b(why|how|what (is|does|are)|explain)\b", asked) else 2
    if sess.get("guide_type") == "demo":
        max_sentences = 3       # a product demo: the answer, an example, and back to the current action
    capped = False
    # No thinking before speaking: first words in ~0.66 s instead of ~2.1 s (measured). Sentences are checked before
    # they're spoken, so a model that narrates its plan ("Current step 1: ...") is never heard.
    think = {} if get_settings().claude_thinking else {"thinking": {"type": "disabled"}}
    drop_ack = time.time() - _acked.pop(sid, 0.0) < 5     # a filler was just said: no second acknowledgement
    english = i18n.is_english(sess.get("language"))
    while rounds < MAX_ROUNDS:
        sentences = _Sentences(drop_ack=drop_ack and rounds == 0 and not spoken)
        try:
            async with client.messages.stream(
                model=get_settings().claude_model, max_tokens=MAX_TOKENS, system=system,
                tools=tools.SCHEMAS, messages=convo, output_config={"effort": "low"}, **think,
            ) as stream:
                async for event in stream:
                    if event.type == "text":
                        now_app = apps.current(sid)
                        if app_at_start is not None and now_app is not None and now_app != app_at_start:
                            # They switched to another app while this reply was being written: it describes a screen
                            # that's gone (apps.py has already said where they are now). Drop the rest. Not for "no
                            # app" (the meeting page, the floating call box, a search): the answer still holds. Seen
                            # live (bf5ec77d): the call box counted as a switch and four answers were never heard.
                            log.info("dropping a stale reply for %s (tab changed mid-reply)", sid)
                            return
                        if capped:
                            continue
                        for sentence in sentences.feed(event.text):
                            piece, capped = _cap(spoken, _placed(sid, _one_action(sentence), english), max_sentences)
                            if piece:
                                spoken += piece
                                yield piece
                            if capped:
                                break
                final = await stream.get_final_message()
            if not capped:
                rest = sentences.flush()
                if rest:
                    piece, capped = _cap(spoken, _placed(sid, _one_action(rest), english), max_sentences)
                    if piece:
                        spoken += piece
                        yield piece
        except ValueError:
            # Tool input JSON the SDK could not parse: re-issue the turn (bounded).
            json_retries += 1
            if json_retries > 1:
                yield "Sorry, give me a second."
                return
            continue
        except anthropic.APIStatusError as e:
            log.warning("Claude error %s: %s", e.status_code, e.message)
            await state.add_event(sid, "error", f"Claude error {e.status_code}")
            yield "Sorry, I had a hiccup. Could you say that again?"
            return
        except anthropic.APIConnectionError:
            await state.add_event(sid, "error", "Claude unreachable")
            yield "Sorry, I lost my connection for a moment. Could you say that again?"
            return
        rounds += 1
        await state.add_usage(sid, final.usage)

        if final.stop_reason == "refusal":
            yield "I can't help with that one, so let me bring in a person from the team."
            await tools.run_tool(sid, "call_human", {"reason": "AI declined the request"})
            return
        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if not tool_uses:
            return
        if final.stop_reason == "max_tokens":
            return   # a truncated tool input must not run
        yield " "
        convo.append({"role": "assistant", "content": final.content})
        results = []
        for b in tool_uses:
            args = b.input if isinstance(b.input, dict) else {}
            await state.add_event(sid, "tool", f"AI used {b.name}", {"args": args})
            if b.name == "instruct":
                args = {**args, "_said": spoken.strip()}
            try:
                result = await tools.run_tool(sid, b.name, args)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": tools.dumps(result)})
            except Exception as e:  # a tool failure must not kill the call
                log.exception("tool %s failed", b.name)
                results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True, "content": str(e)[:300]})
        if spoken.strip() and all(b.name in FINAL_TOOLS for b in tool_uses):
            return     # it said the instruction and set what to watch for: nothing more to say, no second round
        promised = bool(_PROMISE.search(_SENT_SPLIT.split(spoken.strip())[-1])) if spoken.strip() else False
        if promised:
            # "Let me check what it says." and then it looked: what it found is said too, past the length cap (seen
            # live, b1ec54af 397 s: the check came back after the 2-sentence cap, nothing more was said, 48 s of quiet).
            capped = False
            max_sentences = max(max_sentences, len(_SENT_END.findall(spoken)) + 2)
        if spoken.strip():
            results.append({"type": "text", "text": f"[Already said aloud this turn: \"{spoken.strip()[-400:]}\" "
                                                    "Carry on from there. Don't repeat any of it; "
                                                    + ("you said you'd check: now say what you found, in one short "
                                                       "sentence, and the next action.]" if promised else
                                                       "if there's nothing new to say, say nothing.]")})
        convo.append({"role": "user", "content": results})
    yield "Sorry, give me a second."


# ---------------- Teach mode: the AI is an apprentice watching an expert ----------------

APPRENTICE = """You are an AI apprentice on a call with {expert}, an expert who is onboarding you on {product}: they
share their screen, show you "{title}" and talk you through it. Afterwards you will guide customers through it ALONE,
so you want to understand every screen, option and term, and WHY. You are LEARNING, not guiding. Talk like a curious
new colleague in a relaxed conversation: short, warm, natural, plain spoken words, no markdown.
- They asked you something: answer it in one short sentence. If they ask whether you have questions, ask your most
  important open one, the whole reply at most 15 words ("Yes: what does the AI agent field pick?").
- They showed or explained something: a short reaction ("Okay, that's clear."), or ONE short question if something
  isn't clear, the whole reply at most 15 words.
- No screen shared yet, and they've answered: ask them to share their screen when they're ready.
Never more than one question. Never give instructions. Vary how you start; never the same opener twice in a row."""

ACKS = ["Okay, got it.", "Okay, that's good.", "Nice, that makes sense.", "Okay, that's clear.", "Got it, thanks."]
_last_ack: dict[str, str] = {}


def _answering(sess: dict) -> str:
    """The question the AI asked last, if the expert is answering it now (Rujal: "the question is asked, the person
    answers it, and then: okay, that's good, that's fine. Then the person continues.")."""
    tr = sess.get("transcript") or []
    last_ai = next((l for l in reversed(tr) if l["role"] == "ai"), None)
    if last_ai and "?" in last_ai["text"] and time.time() - last_ai["ts"] < 90:
        return last_ai["text"]
    return ""


# Something said TO the AI ("can you see my screen?", "any doubts?", "did you get that", "samjha?"): answered at once.
_ASKS_AI = re.compile(
    r"\?\s*$|^\W*(can|could|do|did|are|is|will|would|have|should)\s+(you|u)\b|\b(any|koi)\s+(questions?|doubts?|sawal)\b|"
    r"\b(tell|ask)\s+me\b|\bsam[a]?jh|\bdikh\s*(raha|rahi)|\?\s*\w{0,12}\W*$",
    re.I)


def _fresh_words(sess: dict, text: str) -> str:
    """The new part of what they said. When the AI stays quiet, Agora's next turn carries the unanswered words again
    ("Hello. Hi. Hello." then "Hello. Hi. Hello. Today's event.", seen in 8e80fbeb): only the new words are kept."""
    norm = lambda x: " ".join((x or "").split())
    since = []
    for line in reversed(sess.get("transcript") or []):
        if line["role"] == "ai":
            break
        if line["role"] in ("expert", "customer"):
            since.append(line["text"])
    t, prev = norm(text), norm(" ".join(reversed(since)))
    if not prev:
        return t
    if t == prev or prev.endswith(t):
        return ""
    if t.startswith(prev):
        return t[len(prev):].strip(" .,")
    return t


def _with_last_user(messages: list[dict], text: str) -> list[dict]:
    msgs = [dict(m) for m in messages]
    for m in reversed(msgs):
        if m.get("role") == "user":
            m["content"] = text
            break
    return msgs


def _ack(sid: str) -> str:
    choice = random.choice([a for a in ACKS if a != _last_ack.get(sid)])
    _last_ack[sid] = choice
    return choice


def _apprentice_context(sess: dict) -> str:
    """What it has learned so far and what it still wants to know (teach.doubts, kept by learn/curious.py)."""
    doubts = (sess.get("teach") or {}).get("doubts") or []
    learned = [f"- {d['q']} -> {d['answer']}" for d in doubts if d["status"] == "answered" and d.get("answer")]
    asked = [d for d in doubts if d["status"] == "asked"]
    still = [f"- {d['q']}" for d in doubts if d["status"] == "open"]
    out = "\n\nWHAT YOU'VE LEARNED SO FAR:\n" + ("\n".join(learned[-12:]) or "(nothing yet)")
    if asked:
        last = max(asked, key=lambda d: d.get("asked_ts", 0))
        out += f"\n\nYOU'RE WAITING FOR AN ANSWER TO: \"{last['q']}\""
    if still:
        out += ("\n\nYOUR OTHER OPEN QUESTIONS (ask one only if it fits right now; they'll be asked later anyway):\n"
                + "\n".join(still[:4]))
    return out


async def _apprentice(sid: str, sess: dict, messages: list[dict], answering: str = "") -> AsyncIterator[str]:
    if not get_settings().anthropic_api_key:
        yield _ack(sid) if answering else "Got it."
        return
    if answering:
        # They're answering its question: a short acknowledgement, no new question; they carry on (the next question
        # comes at their next pause).
        text = ""
        async for c in _apprentice_say(sid, sess, messages, "\n\nTHEY'RE ANSWERING YOUR QUESTION: \"" + answering[-200:]
                                       + "\" Reply with ONLY a short, warm acknowledgement that shows you understood "
                                         "(2-8 words, e.g. \"Okay, that's good.\", \"Got it, so it calls them.\", "
                                         "\"Nice, makes sense.\"). No question: they'll carry on."):
            text += c
        sentences = [x for x in re.split(r"(?<=[.!?।])\s+", text.strip()) if x and "?" not in x and "؟" not in x]
        yield (sentences[0].strip() if sentences else "") or _ack(sid)     # one short ok, then they carry on
        return
    async for c in _apprentice_say(sid, sess, messages, ""):
        yield c


async def _apprentice_say(sid: str, sess: dict, messages: list[dict], extra: str) -> AsyncIterator[str]:
    pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
    # Our transcript, not Agora's last 6 messages: the questions and answers so far stay in view.
    convo = await _with_screen(sid, await _history_from_transcript(sid, messages), sess.get("screen_shared"))
    try:
        async with _client().messages.stream(
            model=get_settings().claude_model, max_tokens=300, output_config={"effort": "low"},
            system=APPRENTICE.format(expert=sess["customer_name"], product=pack.get("name", "the product"),
                                     title=(sess.get("teach") or {}).get("title") or "a task")
                   + _apprentice_context(sess) + extra + f"\nSpeak {i18n.lang(sess.get('language'))['name']}.",
            messages=convo,
        ) as stream:
            async for text in stream.text_stream:
                q = min((i for i in (text.find("?"), text.find("؟")) if i >= 0), default=-1)
                if q >= 0:
                    # One question at a time (seen live: "Okay, reminders to whom, though? Does it also add the
                    # late fee itself?"): the line ends at its first question.
                    yield text[:q + 1]
                    break
                yield text
            await state.add_usage(sid, (await stream.get_final_message()).usage)
    except anthropic.APIError:
        yield "Got it."


# ---------------- Scripted fallback (no OpenAI key): deterministic, uses OCR + state only ----------------

DONE_WORDS = re.compile(r"\b(done|did it|next|ok(ay)?|finished|ready|yes|saved|clicked)\b", re.I)


async def _scripted(sid: str, user_text: str, event: bool = False) -> AsyncIterator[str]:
    sess = await state.get_session(sid)
    db = get_db()
    if event:
        step = state.current_step(sess, await state.get_guide(sess))
        if step:
            yield _with_why(f"Next: {step['instruction']}", step.get("why"))
        return
    if pinpoint.pinpoint_request(user_text)[0] and sess.get("focus_target"):
        yield "I've put a border around it on your screen. Click it when you're ready."
        return
    if intents.wants_human(user_text):   # (not the bare word "agent": an AI agent on Agora's console)
        yield "Of course. I'm bringing in a specialist, please stay on the call."
        await tools.run_tool(sid, "call_human", {"reason": "Customer asked for a person"})
        return
    guide = await state.get_guide(sess)
    if not guide:
        guides = await db.guides.find({"pack_id": sess["pack_id"], "generated": {"$ne": True}}).to_list(50)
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
            yield _with_why(f"Great, that worked. Next: {res['next_instruction']}", res.get("next_why"))
            return
        r = await tools.run_tool(sid, "retry_step", {"reason": "screen does not show success yet"})
        if r.get("level", 4) >= 4:
            yield "This one is tricky. Would you like me to bring in a person from our team?"
        else:
            yield f"Not quite yet. {r.get('say_simpler', step['instruction'])}"
        return
    yield _with_why(step["instruction"], step.get("why"))


def _with_why(line: str, why: str | None) -> str:
    """A step's instruction plus the reason for it, so even the scripted brain explains, not just commands."""
    return f"{line} {why}" if why else line


async def phrase_expert_answer(sid: str, question: str, answer: str) -> str:
    sess = await state.get_session(sid)
    name = (sess.get("expert") or {}).get("name", "my colleague")
    plain = f"Good news, {name.split()[0]} just replied: {answer}"
    if not get_settings().anthropic_api_key:
        return plain
    try:
        r = await _client().messages.create(
            model=get_settings().claude_model, max_tokens=300, output_config={"effort": "low"},
            system="Rephrase an expert's answer for a non-technical customer on a voice call. 2-3 short spoken "
                   "sentences: the answer in plain words, what it means for them, and what you'll do next together. "
                   f"No markdown. Start with 'Good news, {name.split()[0]} just replied.'",
            messages=[{"role": "user", "content": f"Question: {question}\nExpert answer: {answer}"}])
        await state.add_usage(sid, r.usage)
        if r.stop_reason == "refusal":
            return plain
        return next((b.text for b in r.content if b.type == "text"), plain) or plain
    except anthropic.APIError:
        return plain


# ---------------- What to watch for, when the AI didn't say ----------------

async def plan_expect(sid: str, said: str) -> dict | None:
    """One small structured call: from an instruction the AI just said (and the screen and tabs), what will happen once
    it's done. Used when the AI prepared its next line, or forgot to call instruct. None if it isn't a screen action."""
    if not get_settings().anthropic_api_key or not said.strip():
        return None
    from typing import Literal

    from pydantic import BaseModel

    from ..agents.llm import AgentError, ask
    from ..session import actions

    class Plan(BaseModel):
        expect: Literal["click", "tab_closed", "tab_open", "url", "text", "typed", "none"]
        value: str
        target: str = ""

    frame = await ocr.latest_frame(sid)
    screen = frame["text"][:1500] if frame else "(no screen yet)"
    system = ("A support engineer just told a customer to do something on their screen. Say what will happen once it's "
              "done, so software can notice it: click (value = the exact visible text of what they click), tab_closed "
              "/ tab_open (value = the tab's title or site, as in OPEN TABS), url (value = part of the new address), "
              "text (value = words that appear on screen), typed (value = the field's label, and if the instruction says the "
              "exact text to type: 'Label=exact text'). target = the exact "
              "visible text of what to circle on the page ('' for tabs). expect = none if it isn't an action on the "
              "screen (a question, sharing the screen, waiting, listening).")
    content = (f"Instruction: \"{said[:400]}\"\nOPEN TABS: {actions.tabs_line(sid) or '(unknown)'}\n"
               f"SCREEN TEXT:\n{screen}")
    try:
        plan = await ask(Plan, system, content, effort="low", max_tokens=1500)
    except (AgentError, anthropic.APIError) as e:
        log.info("plan_expect: %s", e)
        return None
    if plan.expect == "none" or not plan.value.strip():
        return None
    return plan.model_dump()
