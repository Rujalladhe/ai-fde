"""The brain: Claude Haiku (vision) + OCR text + tools, with a scripted fallback when no Claude key is set.

Token budget is deliberately small: low effort, short replies, last 6 messages only, and the screenshot is
sent only when the screen text changed since Claude last saw it (OCR text otherwise).
"""
import asyncio
import base64
import contextvars
import io
import logging
import re
import time
from collections.abc import AsyncIterator

import anthropic
from PIL import Image

from ..config import get_settings
from ..db import get_db
from ..session import intents, pinpoint, state
from ..vision import ocr
from . import prompt, tools
from .. import i18n, trace
from ..session import language

log = logging.getLogger("brain")
_prompt_logged: dict[str, str] = {}

# One answer per moment. Seen live (call 9234775d): Agora sent "...can you repeat" and, 0.5 s later, "...can you repeat
# it?"; both got a full answer and an instruct ("Okay. Click Re-Publish Agent..." + "Sure. Click Re-Publish Agent...").
# Each customer turn gets a number; a newer one makes the older answer stop before it speaks more or runs a tool.
_turns: dict[str, int] = {}                           # sid -> number of the latest customer turn
_TURN: contextvars.ContextVar[int | None] = contextvars.ContextVar("turn", default=None)


def _new_turn(sid: str) -> int:
    _turns[sid] = _turns.get(sid, 0) + 1
    return _turns[sid]


def superseded(sid: str, turn: int | None) -> bool:
    return bool(turn and _turns.get(sid, turn) != turn)


# Never tell them to click something greyed out. Seen live and in the evals (evals/cases.py greyed_out_is_not_clickable,
# 0/3 with only a prompt rule): the step says "Click Re-Publish Agent", the button is disabled, and the model says it
# anyway. A sentence like that is not spoken, an instruct on it is refused, and the model is told why.
_CLICK_WORD = re.compile(r"\b(click|press|tap|hit)\b|क्लिक|दबाइए|दबाएँ", re.I)
_GREY_WORD = re.compile(r"grey|gray|disabled|can'?t|cannot|not clickable|isn'?t clickable|nothing (new|to)|"
                        r"ग्रे|बंद है|नहीं दब", re.I)


def _greyed_now(sid: str) -> list[str]:
    from ..vision import dom  # local import: avoid cycle
    return dom.states(sid).get("disabled") or []


def clicks_greyed(text: str, disabled: list[str]) -> str | None:
    """The greyed-out control this sentence tells them to click (and doesn't say is greyed out), or None."""
    if not disabled or not _CLICK_WORD.search(text or "") or _GREY_WORD.search(text):
        return None
    c = re.sub(r"[^a-z0-9@.]", "", text.lower())
    for d in disabled:
        dc = re.sub(r"[^a-z0-9@.]", "", d.lower())
        if len(dc) >= 4 and dc in c:
            return d
    return None


def not_on_page(sid: str, value: str) -> bool:
    """True when the page snapshot (visible + scrolled-away parts) has nothing called `value`. Unknown -> False: with
    only OCR (no extension), icons and small labels may be missed, so nothing is refused. Seen in the evals: instruct
    on a 'Close' button or a 'Concierge' link that weren't there."""
    from ..vision import dom  # local import: avoid cycle
    snap = dom._snap.get(sid)
    if not snap or not dom.confirmed(sid):
        return False
    texts = [re.sub(r"[^a-z0-9@.]", "", (i.get("text") or "").lower()) for i in snap["items"] + snap["offscreen"]]
    for alt in (value or "").split("|"):
        a = re.sub(r"[^a-z0-9@.]", "", alt.lower())
        if a and any(t and (t == a or a in t or (t in a and len(t) >= max(3, len(a) // 2))) for t in texts):
            return False
    return True


def _unsaid_instruction(spoken: str, tool_uses: list) -> str:
    """A short line for an instruct call whose instruction the customer didn't hear ('' if it was said)."""
    said = re.sub(r"[^a-z0-9@.]", "", (spoken or "").lower())
    for b in tool_uses:
        if b.name != "instruct" or not isinstance(b.input, dict):
            continue
        kind, value = b.input.get("expect"), str(b.input.get("value") or "").strip()
        alts = [a.strip() for a in value.split("|") if a.strip()]
        if not alts or any(len(c) >= 3 and c in said for c in (re.sub(r"[^a-z0-9@.]", "", a.lower()) for a in alts)):
            continue
        name = alts[0].split(" | ")[0]
        if kind == "tab_open":
            return f"Now go to the {name} tab."
        if kind == "tab_closed":
            return f"Now close the {name} tab."
        if kind == "click":
            return f"Now click {name}."
        if kind == "typed":
            return f"Now type in {name.partition('=')[0].strip()}."
    return ""


def _greyed_note(label: str) -> str:
    return (f"['{label}' is greyed out (disabled) on their screen, so it can't be clicked: that wasn't said to them. "
            "In one short sentence say why it's greyed out (nothing new to save or publish, or what's still missing) "
            "and give a different next action.]")


def _usage(u) -> dict:
    return {k: getattr(u, k, None) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                             "cache_creation_input_tokens")}


def _trace_prompt(sid: str, static: str) -> None:
    """The long fixed part of the prompt, logged once per call (and again only if it changes)."""
    import hashlib
    h = hashlib.md5(static.encode("utf-8", "ignore")).hexdigest()[:12]
    if _prompt_logged.get(sid) != h:
        _prompt_logged[sid] = h
        trace.write(sid, "prompt", hash=h, text=static)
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


async def respond(sid: str, messages: list[dict], event: bool = False) -> AsyncIterator[str]:
    """Yield spoken text chunks for one customer turn (or, with event=True, for a UI event like a click)."""
    sess = await state.get_session(sid)
    user_text = _last_user_text(messages)
    if sess.get("kind") == "teach":
        if not event:
            await state.add_transcript(sid, "expert", user_text)
        out = []
        async for chunk in _apprentice(sid, sess, messages):
            out.append(chunk)
            yield chunk
        await state.add_transcript(sid, "ai", "".join(out))
        return
    if not event and state.listening(sess):
        # A voice sample is playing in the call: stay silent (an empty reply makes Agora say nothing).
        return
    if not event and not user_text.strip():
        return                         # no words recognised: nothing to answer (talk/observer handle "didn't catch that")
    plain_turn = True             # an ordinary question or answer (not a language check, not maybe-the-TV)
    turn = None
    if not event:
        turn = _new_turn(sid)
        _TURN.set(turn)
        from ..session import talk, voice  # local import: avoid cycle
        heard_voice = talk.spoke_recently(sid)
        await state.add_transcript(sid, "customer", user_text)
        voice.claim(sid, voice.P_FOLLOW, "answer")    # they spoke: slower remarks from before are out of date
        if not heard_voice:
            last_ai = next((l for l in reversed(sess.get("transcript") or []) if l["role"] == "ai"), None)
            if len(user_text.split()) <= 3 and not (last_ai and last_ai["text"].rstrip().endswith("?")):
                return            # a few stray words with no voice on their mic: say nothing (not "was that for me?")
            talk.get(sid).background_at = time.time()
            messages = _append_note(messages, BACKGROUND_NOTE)
            plain_turn = False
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
        # The few short things first-time users say all the time ("ruko", "samajh nahi aaya", "ho gaya"): answered
        # at once, without the model, so the AI stays in charge of the call.
        intent = intents.classify(user_text) if sess["mode"] == "guiding" and not asked_lang else None
        if intent:
            trace.write(sid, "decision", what="intent", intent=intent, heard=user_text)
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
        if not asked and intent == "where":
            asked, phrase = True, ""                  # "kahan hai?" / "dikh nahi raha": what we were just talking about
        if asked and sess["mode"] != "done":
            label, on_screen = await pinpoint.resolve_label(sid, phrase)
            trace.write(sid, "decision", what="pinpoint", heard=user_text, phrase=phrase, label=label,
                        on_screen=on_screen)
            if label and on_screen:
                line = await intents.line("pointing", sess.get("language"))     # a fixed line: no translation call
                from ..ws import fire
                fire(pinpoint.show_after_speaking(sid, label, "asked"))
                yield line
                await state.add_transcript(sid, "ai", line)
                await state.update(sid, {"focus_target": label}, publish=False)
                return
            elif label:
                messages = _append_note(messages, f"[They asked where '{label}' is. It is NOT on their current screen: "
                                                  "tell them how to get to it. Call point_at only once it's visible.]")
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
        if superseded(sid, turn):
            trace.write(sid, "decision", what="superseded", heard=user_text, said="".join(out))
            break                         # they said more meanwhile: the newer turn answers instead
        out.append(chunk)
        yield chunk
    reply = "".join(out)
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
    focus = pinpoint.focus_from_reply(reply, frame["items"] if frame else [], (step or {}).get("target_text", ""))
    if focus:
        await state.update(sid, {"focus_target": focus}, publish=False)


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
                   r"\b(this|that|the) step (is )?(done|complete)|\bstep is (done|complete)|"
                   r"\bi'?ll (call|mark|use|record)\b|\blet me (mark|call|record)\b|"
                   # seen live (9234775d): "Mark it, then I'll move on." and "Click the red "CLICK THIS TAB" button"
                   # (the extension's tab-flash title)
                   r"\bmark it\b|\bi'?ll move on\b|click this tab|close this tab|🔴|👉|"
                   # thinking aloud (evals: "Let me check the live state before the...", "Now, I'll look at the bot's
                   # current version"): it isn't an action for them
                   r"\b(let me|i'?ll|i will) (check|look at|confirm|verify)\b)", re.I)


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
    block = " | ".join(f"{h['title']}: {h['text'][:350]}" for h in hits)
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
            line = f"Great, let's fix it together. {spoken(step)}"
        else:
            line = "Great, let's fix it together."
        return await i18n.translate(line, sess.get("language")), messages
    await state.add_event(sid, "ticket", "The customer explained the problem in their own words")
    note = ("[OPENING: you read out their ticket and asked whether that's the problem; their answer is above. "
            + ("They said it isn't, or not exactly. " if yn == "no" else "") +
            "Work out their real problem from what they said ("
            + ("the guide below was already chosen for their ticket: if that's still their problem, just follow it; "
               "call select_guide only for a different problem, with that guide's id; " if guide else
               "call select_guide when a guide fits, with its id; ")
            + "ask ONE short question only if it's still unclear), then give the first instruction. If their screen "
            "isn't shared yet, the first instruction is: click Present now, at the bottom.]")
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
        what = (step or {}).get("simpler_hint") or (e.say if e else "") or (spoken(step) if step else "")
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
    turn = _TURN.get()             # the customer turn this answers (None for events): a newer turn stops it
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
    capped = False
    # No thinking before speaking: first words in ~0.66 s instead of ~2.1 s (measured). Sentences are checked before
    # they're spoken, so a model that narrates its plan ("Current step 1: ...") is never heard.
    think = {} if get_settings().claude_thinking else {"thinking": {"type": "disabled"}}
    drop_ack = time.time() - _acked.pop(sid, 0.0) < 5     # a filler was just said: no second acknowledgement
    _trace_prompt(sid, static)
    logged = 0                 # how much of convo is already in the log (each round logs only what's new)
    disabled = _greyed_now(sid)    # greyed-out buttons on their page right now
    while rounds < MAX_ROUNDS:
        blocked = ""               # this round told them to click a greyed-out button: not spoken
        rejected = False
        sentences = _Sentences(drop_ack=drop_ack and rounds == 0 and not spoken)
        t_req, t_first = time.time(), 0.0
        trace.write(sid, "llm", phase="request", round=rounds, model=get_settings().claude_model,
                    live_prompt=dynamic, messages=trace.messages(convo[logged:]))
        logged = len(convo)
        # The last round must speak: no more tools (evals: three look-at-the-screen tools in a row ran out of rounds
        # and the customer heard "Sorry, give me a second.").
        last = {"tool_choice": {"type": "none"}} if rounds == MAX_ROUNDS - 1 else {}
        try:
            async with client.messages.stream(
                model=get_settings().claude_model, max_tokens=MAX_TOKENS, system=system,
                tools=tools.SCHEMAS, messages=convo, output_config={"effort": "low"}, **think, **last,
            ) as stream:
                async for event in stream:
                    if event.type == "text":
                        t_first = t_first or time.time()
                        if app_at_start is not None and apps.current(sid) != app_at_start:
                            # They switched tabs while this reply was being written: it describes a screen that's
                            # gone (apps.py has already said where they are now). Drop the rest. (From "unknown" to
                            # an app isn't a switch: that's just the first look.)
                            log.info("dropping a stale reply for %s (tab changed mid-reply)", sid)
                            trace.write(sid, "llm", phase="dropped", round=rounds, reason="tab changed mid-reply",
                                        spoken=spoken)
                            return
                        if capped:
                            continue
                        for sentence in sentences.feed(event.text):
                            hit = clicks_greyed(sentence, disabled)
                            if hit:
                                blocked = hit
                                trace.write(sid, "decision", what="not_spoken_greyed", sentence=sentence, label=hit)
                                continue
                            piece, capped = _cap(spoken, sentence, max_sentences)
                            if not piece and capped and _INSTRUCTION.search(sentence) \
                                    and not _INSTRUCTION.search(spoken):
                                piece = sentence    # the action is always said, even as one extra sentence
                                spoken += piece
                                yield piece
                                break
                            if piece:
                                spoken += piece
                                yield piece
                            if capped:
                                break
                final = await stream.get_final_message()
            if not capped:
                rest = sentences.flush()
                hit = clicks_greyed(rest, disabled) if rest else None
                if hit:
                    trace.write(sid, "decision", what="not_spoken_greyed", sentence=rest, label=hit)
                    blocked, rest = hit, ""
                if rest:
                    piece, capped = _cap(spoken, rest, max_sentences)
                    if not piece and capped and _INSTRUCTION.search(rest) and not _INSTRUCTION.search(spoken):
                        piece = rest                # the action is always said, even as one extra sentence
                    if piece:
                        spoken += piece
                        yield piece
        except ValueError as e:
            # Tool input JSON the SDK could not parse: re-issue the turn (bounded).
            trace.write(sid, "llm", phase="error", round=rounds, error=f"bad tool JSON: {e}"[:300])
            json_retries += 1
            if json_retries > 1:
                yield "Sorry, give me a second."
                return
            continue
        except anthropic.APIStatusError as e:
            log.warning("Claude error %s: %s", e.status_code, e.message)
            trace.write(sid, "llm", phase="error", round=rounds, error=f"{e.status_code} {e.message}"[:300])
            await state.add_event(sid, "error", f"Claude error {e.status_code}")
            yield "Sorry, I had a hiccup. Could you say that again?"
            return
        except anthropic.APIConnectionError:
            trace.write(sid, "llm", phase="error", round=rounds, error="connection")
            await state.add_event(sid, "error", "Claude unreachable")
            yield "Sorry, I lost my connection for a moment. Could you say that again?"
            return
        trace.write(sid, "llm", phase="response", round=rounds, stop_reason=final.stop_reason,
                    first_text_ms=round((t_first - t_req) * 1000) if t_first else None,
                    total_ms=round((time.time() - t_req) * 1000), usage=_usage(final.usage),
                    content=trace.blocks(final.content), spoken=spoken, capped=capped)
        rounds += 1
        await state.add_usage(sid, final.usage)

        if final.stop_reason == "refusal":
            yield "I can't help with that one, so let me bring in a person from the team."
            await tools.run_tool(sid, "call_human", {"reason": "AI declined the request"})
            return
        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if not tool_uses:
            if blocked and rounds < MAX_ROUNDS:
                # Its only instruction was to click a greyed-out button: ask again, with the reason.
                convo.append({"role": "assistant", "content": final.content})
                convo.append({"role": "user", "content": _greyed_note(blocked)})
                continue
            return
        if final.stop_reason == "max_tokens":
            return   # a truncated tool input must not run
        if superseded(sid, turn):
            trace.write(sid, "decision", what="superseded_tools", tools=[b.name for b in tool_uses])
            return                        # a newer turn is being answered: its tool calls win, not these
        yield " "
        convo.append({"role": "assistant", "content": final.content})
        results = []
        for b in tool_uses:
            args = b.input if isinstance(b.input, dict) else {}
            await state.add_event(sid, "tool", f"AI used {b.name}", {"args": args})
            if b.name == "instruct":
                args = {**args, "_said": spoken.strip()}
                hit = clicks_greyed(f"click {args.get('value', '')}", disabled) \
                    if args.get("expect") == "click" else None
                if hit:
                    rejected = True
                    trace.write(sid, "tool", name=b.name, args=args, error=f"refused: '{hit}' is greyed out")
                    results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                                    "content": _greyed_note(hit)})
                    continue
                if args.get("expect") == "click" and not_on_page(sid, str(args.get("value", ""))):
                    rejected = True
                    trace.write(sid, "tool", name=b.name, args=args, error="refused: not on their page")
                    results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True, "content":
                                    f"'{args.get('value')}' is not on their screen: nothing on the page is called "
                                    "that. Don't send them looking for it. Use the exact visible text of something on "
                                    "the screen, or say where to go first, and call instruct again."})
                    continue
            t_tool = time.time()
            try:
                result = await tools.run_tool(sid, b.name, args)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": tools.dumps(result)})
                trace.write(sid, "tool", name=b.name, args=args, result=tools.dumps(result)[:1500],
                            ms=round((time.time() - t_tool) * 1000))
            except Exception as e:  # a tool failure must not kill the call
                log.exception("tool %s failed", b.name)
                results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True, "content": str(e)[:300]})
                trace.write(sid, "tool", name=b.name, args=args, error=str(e)[:500],
                            ms=round((time.time() - t_tool) * 1000))
        unsaid = _unsaid_instruction(spoken, tool_uses) \
            if not (blocked or rejected or _INSTRUCTION.search(spoken)) else ""
        if unsaid:
            # The instruction went to instruct but wasn't said: the two allowed sentences were spent confirming
            # (evals: "Yes, those are Hindi voices. Samar is the one we want." + instruct(tab_open Agora), and they
            # never heard where to go). Say it.
            line = await i18n.translate(unsaid, sess.get("language")) if not i18n.is_english(sess.get("language")) \
                else unsaid
            trace.write(sid, "decision", what="said_unsaid_instruction", line=line)
            spoken += " " + line
            yield " " + line
        if spoken.strip() and all(b.name in FINAL_TOOLS for b in tool_uses) and not (blocked or rejected):
            return     # it said the instruction and set what to watch for: nothing more to say, no second round
        if blocked and not rejected:
            results.append({"type": "text", "text": _greyed_note(blocked)})
        if spoken.strip():
            results.append({"type": "text", "text": f"[Already said aloud this turn: \"{spoken.strip()[-400:]}\" "
                                                    "Carry on from there. Don't repeat any of it; if there's nothing "
                                                    "new to say, say nothing.]"})
        convo.append({"role": "user", "content": results})
    yield "Sorry, give me a second."


# ---------------- Teach mode: the AI is an apprentice watching an expert ----------------

APPRENTICE = """You are an AI apprentice on a call with {expert}, an expert who is showing you how to do a task in
{product} by sharing their screen and talking you through it. You are LEARNING, not guiding.
Reply in at most 15 spoken words. Mostly a short, natural acknowledgement ("Got it, Settings then Email.").
Be curious like a new colleague: the FIRST time you see a new screen or feature, ask ONE short question about it,
such as what it's for, when a customer would use it, or what mistake people make there. Also ask when a value they
chose isn't explained. Never more than one question per reply, never give instructions, no markdown."""


async def _apprentice(sid: str, sess: dict, messages: list[dict]) -> AsyncIterator[str]:
    if not get_settings().anthropic_api_key:
        yield "Got it."
        return
    pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
    convo = await _with_screen(sid, _history(messages), sess.get("screen_shared"))
    try:
        async with _client().messages.stream(
            model=get_settings().claude_model, max_tokens=300, output_config={"effort": "low"},
            system=APPRENTICE.format(expert=sess["customer_name"], product=pack.get("name", "the product"))
                   + f"\nSpeak {i18n.lang(sess.get('language'))['name']}.",
            messages=convo,
        ) as stream:
            async for text in stream.text_stream:
                yield text
            await state.add_usage(sid, (await stream.get_final_message()).usage)
    except anthropic.APIError:
        yield "Got it."


# ---------------- Scripted fallback (no OpenAI key): deterministic, uses OCR + state only ----------------

DONE_WORDS = re.compile(r"\b(done|did it|next|ok(ay)?|finished|ready|yes|saved|clicked)\b", re.I)
HUMAN_WORDS = re.compile(r"\b(human|person|agent|someone|real people|specialist)\b", re.I)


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
    if HUMAN_WORDS.search(user_text or ""):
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
              "text (value = words that appear on screen), typed (value = the field's label). target = the exact "
              "visible text of what to circle on the page ('' for tabs). expect = none if it isn't an action on the "
              "screen (a question, sharing the screen, waiting, listening).")
    content = (f"Instruction: \"{said[:400]}\"\nOPEN TABS: {actions.tabs_line(sid) or '(unknown)'}\n"
               f"SCREEN TEXT:\n{screen}")
    try:
        plan = await ask(Plan, system, content, effort="low", max_tokens=1500, sid=sid)
    except (AgentError, anthropic.APIError) as e:
        log.info("plan_expect: %s", e)
        return None
    if plan.expect == "none" or not plan.value.strip():
        return None
    return plan.model_dump()
