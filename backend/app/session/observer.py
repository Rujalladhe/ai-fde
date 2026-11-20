"""The AI's running commentary and proactive eyes, like a human engineer watching your screen.

On every new screen (in order of importance):
  1. errors      - "I can see 'Sender domain not verified' on your screen. Let's fix that first."
  2. values      - the connector compares what's on screen with the real account (a one-letter typo)
  3. page        - narrates page changes, notices the wrong page, a button below the fold (scroll), steps already
                   done (skip ahead), and moves feature tours to the step the customer is looking at
  4. new feature - a "New" badge the customer hasn't toured yet -> offers a 1-minute tour, once
Every few seconds (tick): a customer who seems lost (no progress for 20 s) gets a gentle offer of help; if the
screen looks stuck, Claude looks at it (inspect) to say why ("Save is greyed out because...").

Natural chattiness (Rujal's choice): at most one remark every 6 s, never within 3 s of anyone speaking, never right
after an automatic step change, always APPEND (waits for the AI to finish its sentence; never cuts it off).
"""
import io
import logging
import re
import time

from PIL import Image

from ..db import get_db
from ..vision import ocr
from . import state, voice

log = logging.getLogger("observer")

REMARK_GAP_S = 2
QUIET_AFTER_SPEECH_S = 1.5
LOST_AFTER_S = 12
SETTLE_S = 1.2            # a typed value is judged only after the screen stopped changing this long (done typing)

# Matched on text with spaces removed: OCR often glues words ("Invoicefailed:Senderdomain...isnotverified").
_ERROR = re.compile(r"(fail(?:ed|ure)|error|invalid|expired|notverified|denied|declined|unable|couldn'?t|couldnot|"
                    r"cannot|rejected|missing|notfound|notdelivered)", re.I)
_STRONG = re.compile(r"(fail(?:ed|ure)|error|notverified|expired|declined|denied|rejected|couldnot|notdelivered)", re.I)


class _S:
    """Per-session observer memory (in-process; resets with the server, which is fine for live calls)."""
    def __init__(self) -> None:
        self.last_remark = 0.0
        self.last_title = ""
        self.said: set[str] = set()
        self.last_change = time.time()
        self.motion: list[tuple[float, float]] = []
        self.lost_level: dict[int, int] = {}
        self.scroll_said: set[int] = set()


_mem: dict[str, _S] = {}


def mem(sid: str) -> _S:
    if sid not in _mem:
        _mem[sid] = _S()
    return _mem[sid]


def on_motion(sid: str, score: float) -> None:
    m = mem(sid)
    now = time.time()
    m.motion = [(t, s) for t, s in m.motion if now - t < 30] + [(now, score)]


def _moving(sid: str, window_s: float = 12) -> bool:
    now = time.time()
    return sum(s for t, s in mem(sid).motion if now - t < window_s) > 200


# ---------------- speaking etiquette ----------------

def _quiet_enough(sid: str, sess: dict, gap: float = REMARK_GAP_S) -> bool:
    from . import pinpoint, watcher  # local import: avoid cycle
    now = time.time()
    if state.listening(sess):
        return False                  # the customer's own bot (or a voice sample) is talking: never over it
    if now - mem(sid).last_remark < gap or sid in watcher._busy:
        return False
    if now - pinpoint.last_ack_at.get(sid, 0) < 4:
        return False
    from . import talk  # local import: avoid cycle
    tr = sess.get("transcript") or []
    if tr and tr[-1]["role"] != "ai" and now - tr[-1]["ts"] < QUIET_AFTER_SPEECH_S:
        return False
    return talk.quiet(sid, tr)        # nobody talking (real audio levels), and the AI's last line has finished


async def remark(sid: str, sess: dict, text: str, key: str | None = None, gap: float = REMARK_GAP_S,
                 kind: str = "remark") -> bool:
    m = mem(sid)
    if key and key in m.said:
        return False
    if not _quiet_enough(sid, sess, gap):
        return False
    m.last_remark = time.time()
    if key:
        m.said.add(key)
    await state.add_event(sid, kind, f"AI noticed: {text}")
    await voice.say(sid, text)
    return True


async def react(sid: str, sess: dict, text: str, key: str | None = None, gap: float = 2) -> bool:
    """The customer just did something that makes what the AI is saying out of date (they skipped ahead, or opened
    the page a tour step is about). Like a person: stop mid-sentence and react. If the AI isn't talking, it's a
    normal remark (which still waits for the customer to finish talking)."""
    m = mem(sid)
    if key and key in m.said:
        return False
    if not await voice.cut_in(sid):
        return await remark(sid, sess, text, key=key, gap=gap)
    m.last_remark = time.time()
    if key:
        m.said.add(key)
    await state.add_event(sid, "remark", f"AI noticed: {text}")
    await voice.say(sid, text, interrupt=True)
    return True


async def settled(sid: str, text: str) -> bool:
    """True if the screen still shows `text` after SETTLE_S seconds: the customer stopped typing. A person doesn't
    point out 'acme-invoices.co' while you're still typing the m."""
    import asyncio
    await asyncio.sleep(SETTLE_S)
    latest = await ocr.latest_frame(sid)
    return bool(latest) and latest["text"] == text


# ---------------- 1. errors ----------------

def _reddish(jpeg: bytes, box: list[int]) -> bool:
    """True if the text's area is drawn in red / on a red banner (sampled, cheap)."""
    try:
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        x, y, w, h = box
        crop = img.crop((max(0, x - 6), max(0, y - 4), min(img.width, x + w + 6), min(img.height, y + h + 4)))
        crop.thumbnail((80, 24))
        px = list(crop.getdata())
        red = sum(1 for r, g, b in px if r > 150 and g < 120 and b < 120 and r - max(g, b) > 50)
        pink = sum(1 for r, g, b in px if r > 230 and 170 < g < 225 and 170 < b < 225)   # light-red banner background
        return (red + pink) / max(1, len(px)) > 0.06
    except Exception:
        return False


_LABEL_NOUN = re.compile(r"\b(errors?|failures?)\b", re.I)
_STATE = re.compile(r"(failed|notverified|expired|declined|denied|rejected|couldnot|couldn'?t|cannot|unable|invalid|"
                    r"missing|notfound|notdelivered)", re.I)


def _label(t: str) -> bool:
    """A field name or heading with an error word in it ("Failure message", "Error rate", "Error logs"), not a
    message: a few words, no sentence, and nothing that failed. Seen live (b1ec54af): Agora's agent page has a
    "Failure message" setting, and the AI kept saying the screen showed a "Failure message" error."""
    return len(t.split()) <= 3 and not re.search(r"[.:!]", t) and bool(_LABEL_NOUN.search(t)) and \
        not _STATE.search(re.sub(r"\s+", "", t))


def find_errors(frame: dict) -> list[str]:
    """Error messages visible on screen: an error word in red, or a strong error word in a sentence."""
    out = []
    for it in frame["items"]:
        t = it["text"].strip()
        glued = re.sub(r"\s+", "", t)
        if len(glued) < 14 or not _ERROR.search(glued):
            continue                      # a lone "Failed" label is not an error message
        if _label(t):
            # "Failure message": a setting's name, not an error (unless it's shown in red)
            ok = it.get("red") or _reddish(frame["jpeg"], it["box"])
        else:
            ok = _STRONG.search(glued) or it.get("red") or _reddish(frame["jpeg"], it["box"])
        if ok and t not in out:
            out.append(t)
    return out[:3]


async def _error_line(sid: str, ocr_text: str) -> str:
    """Two natural spoken sentences about an error: what it says and what it means (OCR text is often glued, so
    Claude rewrites it)."""
    from ..agents import llm
    from ..config import get_settings
    plain = "I can see an error message on your screen. Let's fix that first."
    if not llm.enabled():
        return plain if max((len(w) for w in ocr_text.split()), default=0) > 18 else \
            f"I can see “{ocr_text}” on your screen. Let's fix that first."
    try:
        msg = await llm.client().messages.create(
            model=get_settings().claude_model, max_tokens=200, output_config={"effort": "low"},
            system="Text read off a customer's screen by OCR (spaces may be missing). Say, as a friendly support engineer "
                   "on a voice call, two short sentences: name the error in plain words, then what it means for them, "
                   "then 'Let's fix that first.' Example: 'I can see an error saying the sender domain acme-invoces.com "
                   "isn't verified. That means your invoices can't be sent from that address. Let's fix that first.'",
            messages=[{"role": "user", "content": ocr_text[:300]}])
        await state.add_usage(sid, msg.usage)
        text = "".join(b.text for b in msg.content if b.type == "text").strip()
        return text if text and msg.stop_reason != "refusal" else plain
    except Exception:
        return plain


# ---------------- 3. pages ----------------

def _same_page(title: str, page_text: str) -> bool:
    a, b = ocr._compact(title), ocr._compact(page_text)
    return bool(a and b) and (a == b or a in b or b in a)


def _visible(items: list[dict], target: str) -> bool:
    return any(ocr.find_text(items, x.strip()) for x in (target or "").split("|") if x.strip())


_CLEAN_TITLE = re.compile(r"[A-Za-z][\w &'’,.:/()+-]{2,59}")


def clean_title(title: str) -> str:
    """A page title worth saying out loud, or "" (OCR can make a heading out of a flag and a dropdown: "5) English _ ~")."""
    t = (title or "").strip()
    return t if _CLEAN_TITLE.fullmatch(t) and sum(c.isalpha() for c in t) >= 0.6 * len(t) else ""


async def _page_logic(sid: str, sess: dict, guide: dict | None, frame: dict, title: str) -> None:
    title = clean_title(title)
    items = frame["items"]
    steps = (guide or {}).get("steps", [])
    i = sess.get("step_index", 0)
    step = steps[i] if 0 <= i < len(steps) else None

    # Feature tours follow the screen: jump to the tour step for the page they're looking at (forward or back).
    if guide and guide.get("type") == "tour" and title:
        for j, st in enumerate(steps):
            if j != i and st.get("page_text") and _same_page(title, st["page_text"]):
                await state.update(sid, {"step_index": j, "highlight": None})
                await state.add_event(sid, "tour", f"Tour follows the screen: step {j + 1} ({st['title']})")
                why = f" {st['why']}" if st.get("why") else ""
                await react(sid, sess, f"Oh, you're on {title} already. {st['instruction']}{why}", gap=3)
                return

    # Skip ahead: a later step's proof is already on screen (and nothing skipped needs a test).
    if step and guide and guide.get("type") not in ("tour", "demo"):   # (a demo explains every step: no skipping)
        for j in range(len(steps) - 1, i, -1):
            st = steps[j]
            if st.get("success_text") and ocr.find_any(items, st["success_text"], strict=True) \
                    and not any(s.get("test_id") for s in steps[i:j + 1]):
                if await _skip_to(sid, i, j + 1):
                    nxt = steps[j + 1]["instruction"] if j + 1 < len(steps) else guide.get("done_message", "")
                    if j + 1 < len(steps) and steps[j + 1].get("actions"):
                        from .watcher import spoken  # local import: avoid cycle
                        await state.point_at_step(sid)      # one action at a time: wait for its first action
                        nxt = spoken(steps[j + 1], sid)
                    await react(sid, sess, f"Oh, you've already done that part, nice. {nxt}", gap=2)
                return

    if step and step.get("target_text"):
        from ..vision import dom  # local import: avoid cycle
        target = step["target_text"].split("|")[0]
        side = dom.where(sid, step["target_text"]) if not _visible(items, step["target_text"]) else None
        if side:
            text = (f"{target} is further down the page. Could you scroll down a little?" if side == "below"
                    else f"{target} is further up the page. Could you scroll up a bit?")
            await remark(sid, sess, text, key=f"scroll:{i}:{side}:{mem(sid).last_title}", gap=3)
            return
        hit = next((it for it in items if it.get("disabled") and _visible([it], step["target_text"])), None)
        if hit:
            empty = dom.states(sid).get("empty_required") or []
            why = f" because {empty[0]} is still empty" if empty else ", so something above it still needs filling in"
            await remark(sid, sess, f"{target} is greyed out right now{why}.", key=f"disabled:{i}:{','.join(empty)}", gap=3)
            return

    if step and step.get("app"):
        return            # steps that say which app (tab) they're in: apps.py says where they are, exactly
    if not title or title == mem(sid).last_title:
        # Same page: the button they need may be below the fold.
        if step and step.get("page_text") and _same_page(title or "", step["page_text"]) \
                and step.get("target_text") and not _visible(items, step["target_text"]) \
                and i not in mem(sid).scroll_said:
            if await remark(sid, sess, f"I can't see {step['target_text'].split('|')[0]} yet. It should be a bit "
                                       "further down. Could you scroll down?", key=f"scroll:{i}:{title}"):
                mem(sid).scroll_said.add(i)
        return

    mem(sid).last_title = title
    await state.update(sid, {"page_title": title}, publish=False)
    if step and step.get("page_text") and not _same_page(title, step["page_text"]) \
            and not _visible(items, step.get("target_text", "")):
        await remark(sid, sess, f"You're on {title} right now. This step is on the {step['page_text']} page.",
                     key=f"wrong:{i}:{title}", gap=4)
        return
    seen = ""
    if step and step.get("target_text") and _visible(items, step["target_text"]):
        target = step["target_text"].split("|")[0]
        seen = "" if ocr._compact(target) == ocr._compact(title) else f" I can see {target} there."
    await remark(sid, sess, f"OK, you're on {title} now.{seen}", key=f"page:{title}:{i}")


async def _skip_to(sid: str, frm: int, to: int) -> bool:
    res = await get_db().sessions.update_one({"_id": sid, "step_index": frm},
                                             {"$set": {"step_index": to, "highlight": None}})
    if res.modified_count != 1:
        return False
    await state.add_event(sid, "step_done", f"Skipped to step {to + 1}: earlier steps were already done on screen")
    from ..ws import hub
    await hub.publish(sid, "state", state.public(await state.get_session(sid)))
    return True


# ---------------- 4. new features ----------------

def new_badges(items: list[dict]) -> list[str]:
    """Labels marked 'New' on screen ('Recurring  New', or 'RecurringNew' when OCR glues them)."""
    out = []
    for k, it in enumerate(items):
        t = it["text"].strip()
        m = re.match(r"^(.{3,40}?)\s*(?:New|NEW)$", t)
        if m and m.group(1).strip().lower() not in ("", "create", "add"):
            out.append(m.group(1).strip())
        elif t.lower() == "new":
            x, y, w, h = it["box"]
            left = [o for o in items if o is not it and abs(o["box"][1] - y) < h and 0 < x - (o["box"][0] + o["box"][2]) < 60]
            if left:
                out.append(left[-1]["text"].strip())
    return [o for o in dict.fromkeys(out) if not o.lower().startswith(("new", "create"))]


async def _offer_tour(sid: str, sess: dict, guide: dict | None, items: list[dict]) -> None:
    calm = guide is None or sess.get("step_index", 0) >= len(guide.get("steps", []))
    if not calm or sess.get("mode") != "guiding":
        return
    db = get_db()
    tours = await db.guides.find({"pack_id": sess["pack_id"], "type": "tour"}).to_list(50)
    from ..agents.reflect import customer_key  # local import: avoid cycle
    cust = await db.customers.find_one({"_id": customer_key(sess)}) or {}
    for label in new_badges(items):
        if label in (cust.get("seen_features") or []):
            continue
        tour = next((t for t in tours if ocr._compact(label) in ocr._compact(t["title"] + " " + t.get("keywords", ""))), None)
        if not tour:
            continue
        if await remark(sid, sess, f"By the way, I see {label} is new for you. Want a quick one-minute tour?",
                        key=f"tour:{label}"):
            await db.customers.update_one({"_id": customer_key(sess)}, {"$addToSet": {"seen_features": label},
                                                                        "$set": {"pack_id": sess["pack_id"]}}, upsert=True)
            await state.update(sid, {"offered_tour": {"guide_id": tour["_id"], "label": label}}, publish=False)
        return


# ---------------- entry points ----------------

async def on_frame(sid: str, frame: dict) -> None:
    """Called for every changed frame while guiding (from watcher.on_frame)."""
    try:
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") != "guiding" or sess.get("kind") == "teach":
            return
        m = mem(sid)
        m.last_change = time.time()
        guide = await state.get_guide(sess)
        items = frame["items"]

        errors = find_errors(frame)
        if errors:
            key = f"err:{ocr._compact(errors[0])}"
            await state.update(sid, {"screen_error": errors[0]}, publish=False)
            if key not in m.said and _quiet_enough(sid, sess, 2):
                if await remark(sid, sess, await _error_line(sid, errors[0]), key=key, gap=2, kind="mistake"):
                    m.last_title = ocr.page_title(items) or m.last_title   # the error was this page's news
                    return

        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(sess["pack_id"])
        from . import watcher  # local import: avoid cycle
        typo_just_said = any(s_ == sid and time.time() - t < 30 for (s_, _), t in watcher._said.items())
        if conn and hasattr(conn, "screen_checks") and sess.get("account_id") and not typo_just_said:
            fresh = [c for c in await conn.screen_checks(sess["account_id"], items) if c["key"] not in m.said]
            if fresh:
                if not await settled(sid, frame["text"]):
                    return                    # still typing: the next frame checks again
                for chk in fresh:
                    if await remark(sid, await state.get_session(sid), chk["say"], key=chk["key"], gap=2, kind="mistake"):
                        return

        await _page_logic(sid, sess, guide, frame, ocr.page_title(items))
        await _offer_tour(sid, sess, guide, items)
    except Exception:
        log.exception("observer failed")       # the observer must never break the call


async def tick(sid: str) -> None:
    """Every few seconds while guiding: is the customer lost?"""
    try:
        from . import expect  # local import: avoid cycle
        if expect.current(sid):
            return                       # the instruction being waited for has its own help ladder (expect.tick)
        sess = await state.get_session(sid)
        if not sess or sess.get("mode") != "guiding" or not sess.get("screen_shared"):
            return
        m = mem(sid)
        now = time.time()
        tr = sess.get("transcript") or []
        last_talk = tr[-1]["ts"] if tr else sess["created_at"]
        if now - max(m.last_change, last_talk) < LOST_AFTER_S:
            return
        guide = await state.get_guide(sess)
        step = state.current_step(sess, guide)
        if not step:
            return
        i = sess.get("step_index", 0)
        level = m.lost_level.get(i, 0)
        if level >= 2:
            return
        target = (step.get("target_text") or step["title"]).split("|")[0]
        if level == 0 and step.get("target_text"):
            # Stuck: say so, THEN point (the border comes right after the words; the extension finds it on the page,
            # even an icon-only button, and waits for it if the page is still loading).
            if await remark(sid, sess, "Let me point at it.", gap=REMARK_GAP_S):
                from . import pinpoint  # local import: avoid cycle
                from ..ws import fire
                fire(pinpoint.show_after_speaking(sid, step["target_text"], "stuck"))
                m.lost_level[i] = level + 1
                m.last_change = now
            return
        if level == 0:
            from .watcher import spoken  # local import: avoid cycle
            text = spoken(step, sid)
        else:
            text = await inspect(sid, f"The customer has been stuck for a while on this step: {step['instruction']} "
                                      "Is something on screen blocking them (a greyed-out or disabled button, an empty "
                                      "required field, a loading spinner, a popup)?") \
                   or f"Still with me? I can highlight {target} on your screen if that helps."
        if await remark(sid, sess, text, gap=REMARK_GAP_S):
            m.lost_level[i] = level + 1
            m.last_change = now          # wait another 20 s before the next nudge
    except Exception:
        log.exception("observer tick failed")


async def check_unheard(sid: str) -> bool:
    """The customer talked (their mic level says so) at least twice, but speech recognition returned nothing:
    probably the wrong language or a bad mic. In another language -> switch to English; in English -> ask again."""
    from . import language, talk  # local import: avoid cycle
    from .. import i18n
    sess = await state.get_session(sid)
    if not sess or not sess.get("agent_id") or sess.get("mode") not in ("guiding", "waiting_expert", "investigating"):
        return False
    t = talk.get(sid)
    now = time.time()
    t.unheard = [x for x in t.unheard if now - x < 20]
    if len(t.unheard) < 3 or t.customer or t.ai or now - t.unheard[-1] < 1.2:
        return False
    t.unheard.clear()
    if not i18n.is_english(sess.get("language")):
        name = i18n.lang(sess.get("language"))["name"]
        text = (f"Sorry, I'm having trouble understanding you in {name}, so I'll switch to English. "
                "You can pick another language at the top of the page any time.")
        await state.add_transcript(sid, "ai", text)
        await voice.say_only(sid, text)
        await state.add_event(sid, "language", f"Customer spoke but nothing was recognised in {name}: switching to English")
        await language.switch(sid, "en", delay_s=7)
    else:
        await state.add_event(sid, "unclear", "Customer spoke but nothing was recognised")
        await voice.say(sid, "Sorry, I couldn't catch that. Could you say it again, a bit closer to the mic? "
                             "You can also type in the box below.")
    mem(sid).last_remark = now
    return True


async def inspect(sid: str, question: str) -> str:
    """Claude looks at the screen (cropped around the current step's button when visible) and answers in one or two
    spoken sentences, or '' if nothing is wrong. Used by the lost-customer nudge and the brain's inspect_screen."""
    from ..agents import llm
    from ..config import get_settings
    if not llm.enabled():
        return ""
    frame = await ocr.latest_frame(sid)
    if not frame:
        return ""
    sess = await state.get_session(sid)
    step = state.current_step(sess, await state.get_guide(sess))
    jpeg = frame["jpeg"]
    item = None
    for alt in ((step or {}).get("target_text") or "").split("|"):
        item = ocr.find_text(frame["items"], alt.strip()) if alt.strip() else None
        if item:
            break
    if item:
        img = Image.open(io.BytesIO(jpeg)).convert("RGB")
        x, y, w, h = item["box"]
        pad_x, pad_y = max(320, w * 3), max(220, h * 6)
        img = img.crop((max(0, x - pad_x), max(0, y - pad_y), min(img.width, x + w + pad_x), min(img.height, y + h + pad_y)))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=80)
        jpeg = out.getvalue()
    try:
        msg = await llm.client().messages.create(
            model=get_settings().claude_model, max_tokens=250, output_config={"effort": "low"},
            system="You look at a customer's screen during a voice support call. Answer in one or two short, friendly "
                   "spoken sentences: what you see, why it's in their way, and what to do (e.g. 'The Save button is "
                   "greyed out because the email field is still empty. Fill that in first and Save will light up.'). "
                   "If nothing is blocking them, reply with exactly NOTHING.",
            messages=[{"role": "user", "content": [await llm.image_block_async(jpeg),
                                                   {"type": "text", "text": question}]}])
        await state.add_usage(sid, msg.usage)
        text = "".join(b.text for b in msg.content if b.type == "text").strip()
        if not text or text.upper().startswith("NOTHING") or msg.stop_reason == "refusal":
            return ""
        await state.add_event(sid, "inspect", f"Looked closely at the screen: {text}")
        return text
    except Exception as e:
        log.warning("inspect failed: %s", e)
        return ""
