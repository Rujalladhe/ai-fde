"""Teach mode: the apprentice's doubts. Like a new colleague being onboarded, the AI works out what it doesn't
understand yet (what is this? what's it for? when would a customer pick it? can you show me Settings?), asks in the
expert's pauses, follows up on vague answers, and before writing the guide asks whatever is still open, until it has
no doubts left (Rujal: "it should ask multiple questions till it's doubt-free, not just follow the steps").

A doubt lives in the session at teach.doubts (the Teach page shows them live):
  {id, q, kind: explain|show, about_n, status: open|asked|answered|skipped, asks, asked_ts, answer, follow_of, ts}
Where they come from: seeded when the session starts (what is the product / this feature for?), from each new screen
(Claude looks at it: on_screen), and from what the expert says (digest: answers, follow-ups, new terms).
"""
import asyncio
import logging
import random
import re
import secrets
import time
from typing import Literal

from pydantic import BaseModel, Field

from ..agents import llm
from ..db import get_db
from ..session import state
from ..vision import ocr
from ..ws import fire

log = logging.getLogger("learn.curious")

TICK_S = 0.5
QUIET_S = 5.0               # nobody talking for this long before the AI asks (Rujal, b41bf5b0: "only when I'm quiet
CLICK_QUIET_S = 5.0         # for 5 seconds"), and no click/typing for this long (they paused, not mid-flow)
ANSWER_WAIT_S = 10.0        # a question asked this recently may still be being answered (unresolved())
ROUND_REASK_S = 20.0        # after Finish: an unanswered question waits this long before the next one
GAP_DEMO_S = 20.0           # during the demo at most one question per 20 s: they're explaining (b41bf5b0: six in 2 min)
IGNORED_S = 15.0            # an unanswered question, then they went on clicking: the next one may come after this
GAP_ROUND_S = 4.0           # after Finish: one after the other
MAX_ASKS = 2                # a doubt the expert ignores is asked once more, then left
MAX_FOLLOWUPS = 2           # follow-ups per doubt: never an endless "and what about..."
MAX_SHOW_DEMO = 2           # "can you open X?" requests while they're still doing the task
MAX_NEW_PER_SCREEN = 3
MAX_DOUBTS = 30
EXPLORE_S = 60.0            # clicks this soon after "can you show me X?" may be that, not the task

LEADS = ["Quick question:", "Hmm,", "One thing:", "Oh, and", ""]
_NOT_A_DOUBT = re.compile(r"\b(share|sharing|present)\b.*\bscreen\b|\bscreen\b.*\bshar", re.I)   # call logistics
DONE_LINE = "Thanks, that's everything I needed. I'll write the guide now."
SKIP_LINE = "Okay, I'll write the guide with what I have."

_loops: dict[str, asyncio.Task] = {}
_locks: dict[str, asyncio.Lock] = {}
_digesting: set[str] = set()          # what they just said is being read: it may answer the question
_digest_again: set[str] = set()
_digested: dict[str, float] = {}      # sid -> ts of the last transcript line already digested
_looking: set[str] = set()            # a screen is being looked at
replying: set[str] = set()            # brain.respond is writing / saying a reply to the expert right now
_screens: dict[str, set[str]] = {}    # sid -> page titles already looked at
_last_lead: dict[str, str] = {}


def _lock(sid: str) -> asyncio.Lock:
    return _locks.setdefault(sid, asyncio.Lock())


# ---------------- the list ----------------

def _new(q: str, kind: str = "explain", about_n: int | None = None, follow_of: str | None = None,
         status: str = "open") -> dict:
    return {"id": secrets.token_hex(3), "q": q.strip(), "kind": kind if kind in ("explain", "show") else "explain",
            "about_n": about_n, "status": status, "asks": 0, "asked_ts": 0.0, "answer": "", "follow_of": follow_of,
            "ts": time.time()}


def seed(pack: dict, title: str, new_product: bool) -> list[dict]:
    """What the AI asks before the demo starts: what the product is (when it knows nothing about it), what this is for."""
    out = []
    name = pack.get("name") or "this product"
    if new_product:
        out.append(_new(f"What is {name}, and who uses it?"))
    title = (title or "").strip().rstrip(".?!")
    out.append(_new(f"What is {title} for, and when would a customer need it?" if title
                    else "What are you going to show me, and what is it for?"))
    return out


_STOP = set("what the and for this that does you can how when would customer customers need use used uses with "
            "about like see there open show into are was why which where who".split())


def _words(q: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", q.lower()) if len(w) > 2} - _STOP


def _dup(q: str, doubts: list[dict]) -> bool:
    """The same question in other words ("What is the change table layout for?" ~ "What is Change the table layout
    for, and when would a customer need it?")."""
    w = _words(q)
    if not w:
        return True
    for d in doubts:
        o = _words(d["q"])
        if not o:
            continue
        both = len(w & o)
        if both / len(w | o) >= 0.6 or (min(len(w), len(o)) >= 2 and both / min(len(w), len(o)) >= 0.75):
            return True
    return False


def pending(d: dict) -> bool:
    """Still to be asked (or asked once and ignored)."""
    return d["status"] == "open" or (d["status"] == "asked" and d.get("asks", 0) < MAX_ASKS)


def unresolved(doubts: list[dict], now: float | None = None) -> list[dict]:
    """Doubts not settled yet: pending, or asked a moment ago and maybe being answered."""
    now = now or time.time()
    return [d for d in doubts if pending(d) or (d["status"] == "asked" and now - d.get("asked_ts", 0) < ANSWER_WAIT_S)]


def _doubts(sess: dict | None) -> list[dict]:
    return list(((sess or {}).get("teach") or {}).get("doubts") or [])


async def _save(sid: str, doubts: list[dict]) -> None:
    await state.update(sid, {"teach.doubts": doubts[-MAX_DOUBTS:]})


async def add(sid: str, items: list[dict], about_n: int | None = None) -> list[dict]:
    """items: [{q, kind?, status?, answer?, follow_of?}] -> the ones actually added (duplicates dropped)."""
    added = []
    async with _lock(sid):
        doubts = _doubts(await state.get_session(sid))
        for it in items:
            q = (it.get("q") or "").strip()
            if not q or _dup(q, doubts):
                continue
            d = _new(q, it.get("kind", "explain"), it.get("about_n", about_n), it.get("follow_of"))
            if it.get("answer"):
                d.update(status="answered", answer=it["answer"].strip(), asks=1, asked_ts=time.time())
            elif it.get("status") == "asked":           # the apprentice already asked it in a reply
                d.update(status="asked", asks=1, asked_ts=time.time())
            doubts.append(d)
            added.append(d)
        if added:
            await _save(sid, doubts)
    return added


async def _change(sid: str, fn) -> list[dict]:
    """Apply fn(doubts) under the lock and save. fn edits the dicts in place."""
    async with _lock(sid):
        doubts = _doubts(await state.get_session(sid))
        fn(doubts)
        await _save(sid, doubts)
        return doubts


async def skip(sid: str, did: str | None = None) -> list[dict]:
    """The expert pressed Skip on one question (or 'write the guide now': all of them)."""
    def go(doubts):
        for d in doubts:
            if (did is None or d["id"] == did) and d["status"] in ("open", "asked"):
                d["status"] = "skipped"
    return await _change(sid, go)


def greeting_question(sess: dict) -> dict | None:
    """The first seeded doubt: the greeting asks it ("Before you start: what is X for?")."""
    return next((d for d in _doubts(sess) if d["status"] == "open"), None)


async def mark_asked(sid: str, did: str) -> None:
    def go(doubts):
        for d in doubts:
            if d["id"] == did:
                d.update(status="asked", asks=d.get("asks", 0) + 1, asked_ts=time.time())
    await _change(sid, go)


def explore_note(sess: dict) -> str:
    """Is a click right now probably the expert SHOWING something the AI asked to see (not a step of the task)?
    Returns the request, or ''."""
    teach = sess.get("teach") or {}
    now = time.time()
    shows = [d for d in _doubts(sess) if d["kind"] == "show" and d["status"] in ("asked", "answered")
             and now - d.get("asked_ts", 0) < EXPLORE_S]
    if shows:
        return shows[-1]["q"]
    if teach.get("status") == "questions":
        return "(after the demo, while answering the apprentice's questions)"
    return ""


# ---------------- asking, like a person: in their pauses, one thing at a time ----------------

def start(sid: str) -> None:
    if sid not in _loops or _loops[sid].done():
        _loops[sid] = asyncio.get_running_loop().create_task(_loop(sid))


async def _loop(sid: str) -> None:
    await asyncio.sleep(3)          # the greeting
    while True:
        sess = await state.get_session(sid)
        if not sess or sess.get("kind") != "teach" or (sess.get("teach") or {}).get("status") not in ("recording", "questions"):
            return
        try:
            await tick(sid, sess)
        except Exception:
            log.exception("teach questions tick failed")
        await asyncio.sleep(TICK_S)


def _waiting_on_ai_question(tr: list[dict], now: float, in_round: bool = False, acted_at: float = 0.0) -> bool:
    """The AI's last line was a question and the expert hasn't said anything since. During the demo it waits for them
    to answer (call 81181927: with a 10 s limit it asked 24 questions in a row, one every 12 s, while the expert was
    busy and then gone), unless they went on with the task since (clicked after it) and IGNORED_S has passed: then
    they're there, and at their next pause the next question may come. After Finish: ROUND_REASK_S."""
    last = next((l for l in reversed(tr) if l["role"] in ("ai", "expert", "customer")), None)
    if not (last and last["role"] == "ai" and "?" in last["text"]):
        return False
    if in_round:
        return now - last["ts"] < ROUND_REASK_S
    return not (acted_at > last["ts"] and now - last["ts"] >= IGNORED_S)


def pick(doubts: list[dict], in_round: bool, about_n: int | None) -> dict | None:
    """What to ask next: about the screen they're on first, then 'show me' (a few, during the demo), then the rest."""
    cands = [d for d in doubts if pending(d)]
    if not in_round:
        cands = [d for d in cands if not d.get("follow_of")]   # follow-ups wait for the end: let them explain
        shown = sum(1 for d in doubts if d["kind"] == "show" and d.get("asks", 0) > 0)
        if shown >= MAX_SHOW_DEMO:
            cands = [d for d in cands if d["kind"] != "show"]
    if not cands:
        return None

    def rank(d):
        return (d.get("asks", 0),                                  # never asked before re-asking
                0 if about_n and d.get("about_n") == about_n else 1,  # this screen
                0 if d.get("follow_of") else 1,                    # a follow-up while it's fresh
                -d["ts"] if not in_round else d["ts"])             # demo: newest; the final round: in order
    return sorted(cands, key=rank)[0]


def _lead(sid: str) -> str:
    choices = [x for x in LEADS if x != _last_lead.get(sid)]
    x = random.choice(choices)
    _last_lead[sid] = x
    return x


async def tick(sid: str, sess: dict) -> bool:
    """Ask the next question if it's a good moment. Returns True if the AI said something."""
    from ..session import talk, voice  # local import: avoid cycle
    from . import recorder
    teach = sess.get("teach") or {}
    in_round = teach.get("status") == "questions"
    if not sess.get("agent_id") or state.listening(sess) or sid in _digesting or sid in replying:
        return False                        # (a reply to what they just said is on its way: that's the moment's line)
    tr = sess.get("transcript") or []
    now = time.time()
    if (not talk.quiet(sid, tr, gap=QUIET_S) and not talk.stuck(sid)) or talk.ai_busy(sid, tr):
        return False                        # (a "talking" that never pauses is a sound in the room, not the expert)
    if tr and now - tr[-1]["ts"] < QUIET_S:
        return False                        # someone just said something (also when the page doesn't report talking)
    if not in_round and now - recorder.last_action_at(sid) < CLICK_QUIET_S:
        return False                        # they're mid-flow: don't break it
    if _waiting_on_ai_question(tr, now, in_round, recorder.last_action_at(sid)):
        return False
    doubts = _doubts(sess)
    d = pick(doubts, in_round, recorder.last_action_n(sid))
    if not d:
        if in_round and not unresolved(doubts, now):
            await wrap_up(sid, DONE_LINE)          # no doubts left: say so and write
            return True
        return False
    last_asked = max([x.get("asked_ts", 0) for x in doubts] + [0])
    if now - last_asked < (GAP_ROUND_S if in_round else GAP_DEMO_S):
        return False
    if not voice.claim(sid, voice.P_FOLLOW, "curious"):
        return False
    lead = "Earlier I asked," if d.get("asks", 0) else ("" if d["kind"] == "show" else _lead(sid))
    text = f"{lead} {d['q']}".strip()
    if in_round and not teach.get("round_intro"):
        n = len([x for x in doubts if pending(x)])
        intro = ("Before I write it up, one quick question." if n == 1
                 else f"Before I write it up, I have {n} quick questions.")
        text = f"{intro} {d['q']}"
        await state.update(sid, {"teach.round_intro": True}, publish=False)
    await mark_asked(sid, d["id"])
    await state.add_event(sid, "curious", f"AI asked: {d['q']}", {"id": d["id"]})
    # Out of date if the expert started talking while it was being translated: they'll be answered first.
    await voice.say(sid, text, still=lambda: not talk.get(sid).customer)
    return True


# ---------------- finishing: ask what's left, then write ----------------

async def begin_round(sid: str) -> int:
    """Finish was pressed with questions still open: ask them before writing. Returns how many."""
    sess = await state.get_session(sid)
    n = len([d for d in _doubts(sess) if pending(d)])
    await state.update(sid, {"teach.status": "questions", "teach.round_intro": False})
    await state.add_event(sid, "curious", f"Demo finished: the AI asks its {n} open question(s) before writing")
    start(sid)
    return n


async def wrap_up(sid: str, line: str | None = None) -> None:
    """No doubts left (or the expert skipped them): say so, then the learning team writes the guide."""
    from ..session import voice  # local import: avoid cycle
    sess = await state.get_session(sid)
    if not sess or (sess.get("teach") or {}).get("status") not in ("recording", "questions"):
        return
    if line and sess.get("agent_id"):
        await voice.say(sid, line)
    await write_guide(sid)


async def write_guide(sid: str) -> None:
    """Stop recording and start the learning team (in the background; progress arrives over the WebSocket)."""
    from ..agents import learn  # local import: avoid cycle
    from ..ws import hub
    sess = await state.get_session(sid)
    await state.update(sid, {"teach.status": "drafting"})

    async def go():
        try:
            await learn.run_learning(sid, (sess.get("teach") or {}).get("title", ""))
        except Exception:
            pass   # shown on the failed node and in teach.status
        await hub.publish(sid, "state", state.public(await state.get_session(sid)))
    fire(go())


# ---------------- looking at a new screen: what don't I understand here? ----------------

class NewDoubt(BaseModel):
    q: str = Field(description="The question as you'd say it aloud, in English, at most 12 words, ONE question, "
                               "self-contained: name the thing by its visible label (it may be asked minutes later)")
    kind: Literal["explain", "show"] = Field(description="explain: what something is / what it's for / when to use "
                                                        "it / why. show: ask them to open something so you can see it")


class Doubts(BaseModel):
    doubts: list[NewDoubt] = Field(default_factory=list, description="0-3, most important first; empty if all clear")


SCREEN_SYSTEM = """You are an AI apprentice being onboarded on {product} by {expert}, an expert who is showing you
"{title}" on a shared screen. Afterwards you will guide non-technical customers through it ALONE and answer their
questions, so you must understand what you see: what each option, field or term on this screen is, what it's for,
when a customer would choose it, why the expert picked a value, what goes wrong if it's wrong.

You just saw a new screen. List what you still DON'T understand here and need to (0-3 questions, most important
first). Skip anything already answered (WHAT YOU'VE LEARNED), already in your open questions, obvious from the screen,
or in the product knowledge. Use kind "show" only when a button or menu on this screen clearly leads to options that
matter for this task and you haven't seen them ("Can you open Advanced settings? I'd like to see what's there.").
At most 12 words each, spoken, plain words, one question each, name the thing by its visible label. No questions is a good answer
when everything is clear."""


def _qa(doubts: list[dict]) -> str:
    rows = [f"- Q: {d['q']}\n  A: {d['answer']}" for d in doubts if d["status"] == "answered" and d.get("answer")]
    return "\n".join(rows[-15:]) or "(nothing yet)"


def _open(doubts: list[dict]) -> str:
    return "\n".join(f"- [{d['id']}] {d['q']}" + (" (asked, no answer yet)" if d["status"] == "asked" else "")
                     for d in doubts if d["status"] in ("open", "asked")) or "(none)"


def _said_lately(tr: list[dict], n: int = 8) -> str:
    rows = [f"{'Expert' if l['role'] in ('expert', 'customer') else 'You'}: {l['text']}"
            for l in tr if l["role"] in ("expert", "customer", "ai")]
    return "\n".join(rows[-n:]) or "(nothing yet)"


async def on_screen(sid: str, before: dict | None, after: dict | None, action: dict) -> list[dict]:
    """After a click, once the next screen is in: if it's a screen the AI hasn't looked at, Claude lists what it
    doesn't understand there. Returns the doubts added."""
    if not llm.enabled() or not after or after.get("ours") or sid in _looking:
        return []
    sess = await state.get_session(sid)
    if not sess or (sess.get("teach") or {}).get("status") not in ("recording", "questions"):
        return []
    from ..agents.learn import _appeared  # local import: avoid cycle
    title = ocr._compact(ocr.page_title(after.get("items") or []))
    seen = _screens.setdefault(sid, set())
    if title in seen and len(_appeared(before, after)) < 6:
        return []                            # same page, nothing much new on it
    seen.add(title)
    _looking.add(sid)
    try:
        pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
        doubts = _doubts(sess)
        did = {"click": f"clicked '{action.get('label')}'", "input": f"typed in '{action.get('field') or action.get('label')}'",
               "mark": "marked a step"}.get(action.get("kind"), "did something")
        content = [await llm.image_block_async(after["jpeg"]),
                   {"type": "text", "text": (
                       f"PRODUCT KNOWLEDGE:\n{(pack.get('context') or '(none yet)')[:3000]}\n\n"
                       f"WHAT YOU'VE LEARNED SO FAR:\n{_qa(doubts)}\n\n"
                       f"YOUR OPEN QUESTIONS (don't repeat these):\n{_open(doubts)}\n\n"
                       f"WHAT WAS SAID LATELY:\n{_said_lately(sess.get('transcript') or [])}\n\n"
                       f"The expert just {did}. The screen above is what it showed. Its text:\n"
                       f"{(after.get('text') or '')[:1500]}")}]
        system = SCREEN_SYSTEM.format(product=pack.get("name", "the product"), expert=sess["customer_name"],
                                      title=(sess.get("teach") or {}).get("title") or "a task")
        res = await llm.ask(Doubts, system, content, effort="low", max_tokens=1000)
    except Exception as e:      # never break recording over a question
        log.warning("looking at the new screen failed: %s", e)
        return []
    finally:
        _looking.discard(sid)
    return await add(sid, [d.model_dump() for d in res.doubts[:MAX_NEW_PER_SCREEN]], about_n=action.get("n"))


# ---------------- reading what the expert said: answered? vague? new doubts? ----------------

class Answer(BaseModel):
    id: str = Field(description="The id of the open question this settles, e.g. 'a1b2c3'")
    answer: str = Field(description="The answer in the expert's words, one sentence, in English")
    follow_up: str = Field("", description="ONE short follow-up question (at most 12 words) if the answer was vague or partial; else "
                                           "empty. Self-contained: name the thing ('Which layout, Compact or "
                                           "Comfortable, suits long invoices?'), since it may be asked later")


class AskedNew(BaseModel):
    q: str = Field(description="A question YOU (the apprentice) asked that is not in the list")
    answer: str = Field("", description="The expert's answer to it, if they gave one, in English; else empty")


class Digest(BaseModel):
    answered: list[Answer] = Field(default_factory=list)
    declined: list[str] = Field(default_factory=list, description="ids the expert said don't matter / won't answer")
    asked: list[str] = Field(default_factory=list, description="ids of listed questions YOU asked in the new lines")
    asked_new: list[AskedNew] = Field(default_factory=list)
    new: list[NewDoubt] = Field(default_factory=list, description="0-2 new doubts raised by what the expert said "
                                                                  "(a term or option they mentioned but didn't explain)")


DIGEST_SYSTEM = """You are an AI apprentice being onboarded on {product}. You keep a list of open questions about what
the expert is showing you. Read the NEW lines of the conversation and update the list:
- answered: each open question the expert's words settle (even if you didn't ask it yet), with the answer in their
  words. If the answer was vague, partial or raised a doubt about the same thing, add ONE short follow_up question.
- declined: questions the expert said don't matter, they don't know, or to skip.
- asked: ids of listed questions you yourself asked in the new lines.
- asked_new: questions ABOUT THE PRODUCT you asked in the new lines that aren't in the list (with the answer if
  given). Not requests like "can you share your screen?".
- new: at most 2 new doubts raised by what the expert said: something they mentioned but didn't really explain
  ("late fee reminders, that's just for reminders" -> "When do late fee reminders go out, and can they be changed?"),
  only things a customer would ask about.
Return empty lists when nothing applies."""


async def digest(sid: str) -> None:
    """After the expert spoke (and the apprentice replied): update the doubts from what was said."""
    if not llm.enabled():
        return
    if sid in _digesting:
        _digest_again.add(sid)
        return
    _digesting.add(sid)
    try:
        while True:
            _digest_again.discard(sid)
            await _digest_once(sid)
            if sid not in _digest_again:
                break
    except Exception as e:
        log.warning("reading the expert's answer failed: %s", e)
    finally:
        _digesting.discard(sid)


async def _digest_once(sid: str) -> None:
    sess = await state.get_session(sid)
    if not sess or (sess.get("teach") or {}).get("status") not in ("recording", "questions"):
        return
    tr = [l for l in sess.get("transcript") or [] if l["role"] in ("expert", "customer", "ai")]
    since = _digested.get(sid, 0.0)
    new = [l for l in tr if l["ts"] > since]
    if not any(l["role"] in ("expert", "customer") for l in new):
        return
    _digested[sid] = tr[-1]["ts"]
    doubts = _doubts(sess)
    earlier = [l for l in tr if l["ts"] <= since][-4:]
    fmt = lambda ls: "\n".join(f"{'Expert' if l['role'] != 'ai' else 'You'}: {l['text']}" for l in ls) or "(none)"
    pack = await get_db().packs.find_one({"_id": sess["pack_id"]}, {"name": 1}) or {}
    text = (f"OPEN QUESTIONS:\n{_open(doubts)}\n\nEARLIER:\n{fmt(earlier)}\n\nNEW LINES:\n{fmt(new)}")
    res = await llm.ask(Digest, DIGEST_SYSTEM.format(product=pack.get("name", "the product")), text,
                        effort="low", max_tokens=1500)
    follow: list[dict] = []
    now = time.time()

    def go(ds: list[dict]):
        by_id = {d["id"]: d for d in ds}
        for a in res.answered:
            d = by_id.get(a.id)
            if not d or d["status"] in ("answered", "skipped") or not a.answer.strip():
                continue
            d.update(status="answered", answer=a.answer.strip())
            depth, root = 0, d
            while root.get("follow_of") and root["follow_of"] in by_id and depth < 5:
                root, depth = by_id[root["follow_of"]], depth + 1
            if a.follow_up.strip() and depth < MAX_FOLLOWUPS:
                follow.append({"q": a.follow_up, "follow_of": d["id"], "about_n": d.get("about_n")})
        for i in res.declined:
            if i in by_id and by_id[i]["status"] in ("open", "asked"):
                by_id[i]["status"] = "skipped"
        for i in res.asked:
            d = by_id.get(i)
            if d and d["status"] == "open":
                d.update(status="asked", asks=1, asked_ts=now)
    await _change(sid, go)
    items = follow + [{"q": a.q, "answer": a.answer, "status": "asked"} for a in res.asked_new
                      if not _NOT_A_DOUBT.search(a.q)]
    items += [d.model_dump() for d in res.new[:2]]
    await add(sid, items)
    for a in res.answered:
        await state.add_event(sid, "curious", f"Learned: {a.answer[:120]}", {"id": a.id})
