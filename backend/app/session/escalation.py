"""Ask an expert, create a Jira ticket, call a human, write the report."""
import asyncio
import logging
import secrets
import time

from ..config import get_settings
from ..db import get_db
from ..integrations import connections, gmail, jira, slack, teams
from ..vision import ocr
from ..ws import fire
from . import state, voice

log = logging.getLogger("escalation")
EXPERT_WAIT_S = 60          # wait for a Slack answer, then phone the expert
PHONE_ANSWER_WAIT_S = 180   # after phoning: keep listening (phone or Slack) this long, then bring a human
# While waiting for the expert, a person wouldn't sit in silence: (seconds into the wait, what the AI says).
WAIT_LINES = [
    (20, "Still waiting on {name}. I've sent them exactly what we're seeing, so they won't need to ask you anything again."),
    (40, "Thanks for your patience. {name} usually answers quickly. If you have any other question meanwhile, just ask."),
]
HUMAN_WAIT_S = 120


async def _pack(sess: dict) -> dict:
    return await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}


def _pick_expert(pack: dict, topic: str) -> dict:
    experts = pack.get("experts") or []
    t = (topic or "").lower()
    for e in experts:
        if any(w in t for w in e["topic"].lower().split() if len(w) > 3):
            return e
    return experts[0] if experts else {"topic": "general", "name": "the team", "channel": "slack", "handle": ""}


async def _send(channel: str, handle: str, title: str, text: str, link: str, sid: str | None = None) -> dict:
    if channel == "gmail":
        return await gmail.send(handle, title, f"{text}\n\nAnswer here: {link}")
    if channel == "teams":
        return await teams.post(title, text, link, sid=sid)
    mention = f"<@{handle}> " if handle else ""
    return await slack.post(f"{mention}❓ {text}")      # Slack: just the question (answer in the thread or channel)


async def ask_expert(sid: str, question: str, topic: str) -> dict:
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    expert = _pick_expert(pack, topic)
    qid = secrets.token_hex(4)
    link = f"{get_settings().frontend_base_url}/expert/{qid}"
    title = f"Quick question from a live {pack.get('name', '')} customer call"
    if expert["channel"] == "slack":
        text = question
    else:
        text = f"Customer: {sess['customer_name']}\nQuestion: {question}"
    sent = await _send(expert["channel"], expert.get("handle", ""), title, text, link, sid=sid)
    doc = {"_id": qid, "session_id": sid, "question": question, "topic": topic, "expert": expert,
           "status": "open", "answer": None, "sent": sent, "slack_ts": sent.get("ts"), "created_at": time.time()}
    await get_db().expert_questions.insert_one(doc)
    await state.update(sid, {"mode": "waiting_expert", "expert": {"qid": qid, "question": question,
                                                                  "name": expert["name"], "channel": expert["channel"],
                                                                  "status": "open", "answer": None}})
    how = "not connected, waiting for an answer on the web link" if sent.get("not_connected") else "sent"
    await state.add_event(sid, "expert", f"Asked {expert['name']} on {expert['channel']} ({how}): {question}",
                          {"qid": qid, "link": link, "sent": sent})
    fire(_wait_for_answer(sid, qid))
    return {"asked": expert["name"], "channel": expert["channel"], "link": link, "delivery": sent}


async def investigate_then_escalate(sid: str, problem: str) -> dict:
    """Look for the answer first (past cases, Jira, Sentry, Grafana). Found -> tell the customer and keep guiding.
    Not found -> ask the expert on Slack (-> phone after a minute -> a human)."""
    from ..agents.investigate import run_investigation  # local import: avoid cycle
    sess = await state.get_session(sid)
    if sess["mode"] in ("investigating", "handoff", "done"):
        return {"already": sess["mode"]}
    await state.update(sid, {"mode": "investigating"})
    await state.add_event(sid, "investigate", f"Investigating: {problem}")
    v = await run_investigation(sid, problem)
    sess = await state.get_session(sid)
    if sess["mode"] != "investigating":          # the customer asked for a person meanwhile
        return v
    if v.get("found") and v.get("confidence") in ("medium", "high"):
        await state.update(sid, {"mode": "guiding"})
        await state.add_event(sid, "investigate", f"Found it in {v.get('source') or 'our records'}: {v.get('cause')}")
        await voice.say(sid, v.get("say") or f"I found it: {v.get('cause')}")
        return v
    await state.update(sid, {"mode": "guiding"})
    await voice.say(sid, "I couldn't find this in our past cases or tickets, so let me check with my team. One moment.")
    q = (v.get("question_for_expert") or problem).strip()
    await ask_expert(sid, q if len(q) <= 220 else q[:217].rsplit(" ", 1)[0] + "…", "")
    return v


async def answer_question(qid: str, answer: str, by: str = "web") -> bool:
    res = await get_db().expert_questions.update_one(
        {"_id": qid, "status": {"$in": ["open", "calling"]}},
        {"$set": {"status": "answered", "answer": answer, "answered_by": by}})
    return res.modified_count == 1


async def _poll_answer(qid: str) -> dict:
    """Check Slack once (thread or channel); returns the question doc, answered if anyone replied."""
    db = get_db()
    q = await db.expert_questions.find_one({"_id": qid})
    if q["status"] in ("open", "calling") and q.get("slack_ts"):
        found = await slack.answers_after(q["slack_ts"])
        if found:
            await answer_question(qid, " ".join(found)[:1000], by="slack")
            q = await db.expert_questions.find_one({"_id": qid})
    return q


async def _tell_customer_answer(sid: str, q: dict) -> None:
    sess = await state.get_session(sid)
    exp = dict(sess.get("expert") or {})
    exp.update({"status": "answered", "answer": q["answer"]})
    await state.update(sid, {"mode": "guiding", "expert": exp})
    by = {"slack": "on Slack", "phone": "on the phone"}.get(q.get("answered_by"), "")
    await state.add_event(sid, "expert", f"{q['expert']['name']} answered {by}: {q['answer']}".replace("  ", " "))
    call = sess.get("phone_call") or {}
    if q.get("answered_by") == "slack" and call.get("agent_session_id") and call.get("qid") == q["_id"]:
        fire(_hang_up(sid, call["agent_session_id"]))     # answered on Slack while the phone was ringing
    from ..llm.brain import phrase_expert_answer  # local import: avoid cycle
    await voice.say(sid, await phrase_expert_answer(sid, q["question"], q["answer"]))


async def _hang_up(sid: str, agent_session_id: str) -> None:
    from ..agora import telephony
    try:
        await telephony.stop_session(agent_session_id)
        await state.add_event(sid, "phone", "Answered on Slack: the phone call was stopped")
    except Exception as e:
        log.info("hang up failed (call may have ended): %s", e)


async def _keep_company(sid: str, qid: str, name: str, waited: float) -> None:
    """Say the next waiting line once it's due, only if nobody is talking (observer etiquette, once per question)."""
    from . import observer  # local import: avoid cycle
    sess = await state.get_session(sid)
    if not sess or sess.get("mode") != "waiting_expert" or not sess.get("agent_id"):
        return
    for n, (after_s, line) in enumerate(WAIT_LINES):
        if waited >= after_s and f"wait:{qid}:{n}" not in observer.mem(sid).said:
            await observer.remark(sid, sess, line.format(name=name), key=f"wait:{qid}:{n}", kind="expert")
            return


def _can_phone(pack: dict) -> bool:
    return get_settings().integrations().get("phone", False) and bool(_human_phone(pack))


async def _wait_for_answer(sid: str, qid: str) -> None:
    """1) wait EXPERT_WAIT_S for a Slack answer; 2) no answer: the Agora agent phones the expert and asks the
    question (answer by voice, or on Slack); 3) still nothing: bring a human into the call."""
    db = get_db()
    start = time.time()
    deadline = start + EXPERT_WAIT_S
    while time.time() < deadline:
        await asyncio.sleep(3)
        q = await _poll_answer(qid)
        if q["status"] == "answered":
            return await _tell_customer_answer(sid, q)
        await _keep_company(sid, qid, q["expert"]["name"].split()[0], time.time() - start)
    q = await db.expert_questions.find_one({"_id": qid})
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    if q["status"] == "open" and _can_phone(pack):
        await db.expert_questions.update_one({"_id": qid}, {"$set": {"status": "calling"}})
        name = q["expert"]["name"].split()[0]
        await voice.say(sid, f"{name} hasn't replied yet, so I'm calling them right now. One moment, please.")
        await phone_specialist(sid, q["question"], question=q["question"], qid=qid)
        deadline = time.time() + PHONE_ANSWER_WAIT_S
        while time.time() < deadline:
            await asyncio.sleep(3)
            q = await _poll_answer(qid)
            if q["status"] == "answered":
                return await _tell_customer_answer(sid, q)
            if q["status"] == "no_answer":
                break
    await db.expert_questions.update_one({"_id": qid, "status": {"$in": ["open", "calling"]}}, {"$set": {"status": "timeout"}})
    sess = await state.get_session(sid)
    exp = dict(sess.get("expert") or {})
    exp["status"] = "timeout"
    await state.update(sid, {"mode": "guiding", "expert": exp})
    await voice.say(sid, "I couldn't reach my colleague quickly, so I'm bringing in a specialist. Please stay on the call.")
    await call_human(sid, f"No answer from {q['expert']['name']} to: {q['question']}")


def _ticket_text(sess: dict, pack: dict, guide: dict | None, reason: str) -> str:
    lines = [f"Customer: {sess['customer_name']}", f"Product: {pack.get('name', sess['pack_id'])}",
             f"Account: {sess.get('account_id') or '-'}", f"Reason for escalation: {reason}"]
    if guide:
        lines.append(f"Guide: {guide['title']} ({guide['type']})")
        for i, st in enumerate(guide["steps"]):
            mark = "done" if i < sess["step_index"] else ("CURRENT" if i == sess["step_index"] else "not reached")
            lines.append(f"  Step {i + 1} [{mark}] {st['title']} - tries: {sess.get('tries', {}).get(str(i), 0)}")
    for t in sess.get("test_results", []):
        lines.append(f"Test {t['test_id']}: {'PASSED' if t['passed'] else 'FAILED'} - {t['detail']}")
    if sess.get("expert"):
        e = sess["expert"]
        lines.append(f"Asked {e['name']}: {e['question']} -> {e.get('answer') or e.get('status')}")
    if sess.get("investigation"):
        v = sess["investigation"]
        ev = v.get("evidence") or {}
        lines.append(f"AI investigation: {'found' if v.get('found') else 'not found'} "
                     f"({v.get('confidence')}): {v.get('cause') or '-'}. Checked {ev.get('cases', 0)} past cases, "
                     f"Jira {ev.get('jira') or '-'}, {ev.get('sentry', 0)} Sentry issues, {ev.get('logs', 0)} log lines.")
    lines.append("Last conversation:")
    from ..vision.redact import mask_text  # secrets said or typed never reach Jira
    for line in sess.get("transcript", [])[-10:]:
        lines.append(f"  {line['role']}: {mask_text(line['text'])[0]}")
    lines.append(f"Agent view: {get_settings().frontend_base_url}/agent/{sess['_id']}")
    return "\n".join(lines)


async def create_ticket(sid: str, summary: str, reason: str) -> dict:
    sess = await state.get_session(sid)
    if sess.get("ticket") and sess["ticket"].get("ok"):
        return sess["ticket"]
    pack = await _pack(sess)
    guide = await state.get_guide(sess)
    frame = await ocr.latest_frame(sid)
    desc = _ticket_text(sess, pack, guide, reason)
    res = await jira.create_issue(f"[{pack.get('name', '')}] {summary}", desc, pack.get("jira_assignee_email", ""),
                                  frame["jpeg"] if frame else None, sid=sid)
    ticket = {**res, "summary": summary, "local_id": f"LOCAL-{sid.upper()}", "created_at": time.time()}
    if not res.get("ok"):
        ticket["description"] = desc
    await get_db().tickets.insert_one({"session_id": sid, **ticket})
    await state.update(sid, {"ticket": ticket})
    label = res.get("key") or ("Jira not connected; saved locally as " + ticket["local_id"])
    await state.add_event(sid, "ticket", f"Ticket: {label}", ticket)
    return ticket


def ticket_label(ticket: dict | None) -> str:
    if not ticket:
        return ""
    return ticket.get("key") or ticket.get("local_id", "")


async def call_human(sid: str, reason: str) -> dict:
    sess = await state.get_session(sid)
    if sess["mode"] in ("handoff", "done"):
        return {"already": sess["mode"]}
    ticket = await create_ticket(sid, reason[:120], reason)
    pack = await _pack(sess)
    human = pack.get("human") or {}
    link = f"{get_settings().frontend_base_url}/agent/{sid}"
    title = f"Join a live customer call now ({pack.get('name', '')})"
    text = f"Customer {sess['customer_name']} needs a person. Reason: {reason}. Ticket: {ticket_label(ticket)}"
    short = reason if len(reason) <= 160 else reason[:157] + "..."
    who = f"<@{human['slack_id']}> " if human.get("slack_id") else ""
    results = {"slack": await slack.post(f"{who}🙋 {sess['customer_name']} needs a person on a live {pack.get('name', '')} call: {short}")}
    if await connections.config("teams", sid):
        results["teams"] = await teams.post(title, text, link, sid=sid)
    if human.get("email") and get_settings().integrations()["gmail"]:
        results["gmail"] = await gmail.send(human["email"], title, f"{text}\nJoin: {link}")
    await state.update(sid, {"mode": "handoff", "handoff_started": time.time()})
    await state.add_event(sid, "human", f"Calling {human.get('name') or 'a human'} into the meeting", {"link": link, "results": results})
    mode = get_settings().escalation_mode
    if mode in ("app", "both"):
        await ring_oncall(sid, reason, ticket_label(ticket), human.get("name") or "")
    if mode in ("phone", "both"):
        fire(phone_specialist(sid, reason))
    fire(_wait_for_human(sid))
    return {"ticket": ticket_label(ticket), "notified": results, "join_link": link}


async def _wait_for_human(sid: str) -> None:
    deadline = time.time() + HUMAN_WAIT_S
    while time.time() < deadline:
        await asyncio.sleep(3)
        sess = await state.get_session(sid)
        if sess.get("human_joined") or sess["mode"] != "handoff":
            return
    sess = await state.get_session(sid)
    t = ticket_label(sess.get("ticket"))
    await voice.say(sid, f"No one is free right this minute. Your ticket number is {t}. "
                         "Someone from the team will contact you soon. Thank you for your patience.")
    await finish(sid, "Waiting for a human timed out; ticket handed to the customer.")


async def human_joined(sid: str) -> None:
    sess = await state.get_session(sid)
    if sess.get("human_joined"):
        return
    await state.update(sid, {"human_joined": True})
    await state.add_event(sid, "human", "A human joined the meeting")
    pack = await _pack(sess)
    name = ((pack.get("human") or {}).get("name") or "my colleague").split()[0]
    await voice.say(sid, f"{name} has just joined. {await _handover_summary(sid, name)} "
                         "I'll hand you over now. Thanks for your patience!")
    sess = await state.get_session(sid)
    if sess.get("agent_id"):
        async def _leave():
            await asyncio.sleep(7)
            from ..agora import agent as agora
            try:
                await agora.stop_agent(sess["agent_id"], sess["channel"])
            except Exception as e:
                log.warning("leave failed: %s", e)
            await state.update(sid, {"agent_id": None})
        fire(_leave())


def build_report(sess: dict, pack: dict, guide: dict | None, outcome: str) -> str:
    dur = int(time.time() - sess["created_at"])
    out = [f"# Session report: {pack.get('name', '')}", "",
           f"- **Customer:** {sess['customer_name']}",
           f"- **Topic:** {guide['title'] if guide else 'General help'}",
           f"- **Duration:** {dur // 60} min {dur % 60} s",
           f"- **Outcome:** {outcome}", ""]
    if guide:
        out.append("## Steps")
        for i, st in enumerate(guide["steps"]):
            done = i < sess["step_index"]
            out.append(f"- {'✅' if done else '⬜'} {st['title']}")
        out.append("")
    if sess.get("test_results"):
        out.append("## Tests run")
        for t in sess["test_results"]:
            out.append(f"- {'✅ Passed' if t['passed'] else '❌ Failed'}: {t['detail']}")
        out.append("")
    if sess.get("expert"):
        e = sess["expert"]
        out += ["## Expert consulted", f"- {e['name']} ({e['channel']}): {e['question']}",
                f"- Answer: {e.get('answer') or e.get('status')}", ""]
    if sess.get("investigation"):
        v = sess["investigation"]
        out += ["## What the AI investigated", f"- Problem: {v.get('problem')}",
                f"- Result: {'found in ' + (v.get('source') or 'our records') if v.get('found') else 'no known fix'}",
                *( [f"- Cause: {v['cause']}"] if v.get("cause") else []), ""]
    if sess.get("ticket"):
        out += ["## Ticket", f"- {ticket_label(sess['ticket'])} {sess['ticket'].get('url', '')}", ""]
    if guide and guide.get("done_message") and outcome.lower().startswith("resolved"):
        out += ["## What's next", guide["done_message"], ""]
    return "\n".join(out)


async def finish(sid: str, outcome: str) -> str:
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    guide = await state.get_guide(sess)
    report = build_report(sess, pack, guide, outcome)
    await get_db().reports.replace_one({"_id": sid}, {"_id": sid, "markdown": report, "created_at": time.time()}, upsert=True)
    await state.update(sid, {"mode": "done", "report": report, "outcome": outcome, "finished_at": time.time()})
    from . import expect  # local import: avoid cycle
    await expect.clear(sid)                 # nothing left to wait for; the red tab mark (if any) goes
    await state.add_event(sid, "report", "Report ready")
    if sess.get("kind", "help") == "help":
        from ..agents.reflect import run_reflection  # local import: avoid cycle
        fire(run_reflection(sid))      # learn from this call (in the background)
    return report


# ---------------- Phone escalation: the AGORA agent phones the specialist (Murf voice) ----------------

def _human_phone(pack: dict) -> str:
    return ((pack.get("human") or {}).get("phone") or get_settings().escalation_phone or "").strip()


async def phone_specialist(sid: str, reason: str, test: bool = False, question: str = "", qid: str = "") -> dict:
    """Agora's agent calls the specialist. Two kinds of call:
    - question (from ask_expert, after a minute of Slack silence): reads the question; the answer said on the phone
      reaches the customer through the 'answer' tool;
    - join (from call_human): 'I've sent you the details, please join within 5 minutes.'"""
    from ..agora import telephony  # local import: keeps tests light
    sess = await state.get_session(sid)
    prev = sess.get("phone_call") or {}
    if not test and prev.get("ok") and (not question or prev.get("qid") == qid):
        return sess["phone_call"]                       # one call per session (per question) is enough
    pack = await _pack(sess)
    to = _human_phone(pack)
    name = ((pack.get("human") or {}).get("name") or "there").split()[0]
    channels = [c for c, on in (("email", get_settings().integrations()["gmail"]),
                                ("Slack", get_settings().integrations()["slack"])) if on]
    where = f"on {' and '.join(channels)}" if channels else "in the ticket"
    short = reason if len(reason) <= 140 else reason[:137] + "..."
    greeting = (f"Hi {name}, this is the {pack.get('name', '')} AI assistant. I'm on a live call with "
                f"{sess['customer_name']}, and I couldn't solve their issue: {short}. I've sent you the details "
                f"{where}. Could you please join the call within 5 minutes? It would really help.")
    if question:
        greeting = (f"Hi {name}, this is the {pack.get('name', '')} AI assistant. I'm on a live call with "
                    f"{sess['customer_name']}, and they asked: {question}. I posted it on Slack a minute ago. "
                    "Do you know the answer?")
    call = {"reason": short, "where": where, "to": to, "at": time.time(), "secret": secrets.token_urlsafe(24),
            "greeting": greeting, "question": question, "qid": qid}
    await state.update(sid, {"phone_call": call}, publish=False)   # the phone LLM endpoint checks this secret
    if not to:
        res = {"ok": False, "error": "No phone number for the specialist (Admin > People, or ESCALATION_PHONE)."}
    elif not get_settings().integrations()["phone"]:
        res = {"ok": False, "not_connected": True, "would_call": to}
    else:
        base = get_settings().public_base_url.rstrip("/")
        t = ticket_label(sess.get("ticket"))
        instructions = (
            f"You are {pack.get('name', '')}'s AI assistant, speaking on a PHONE call with {name}, a specialist on the team. "
            f"You are on a live support call with the customer {sess['customer_name']} and couldn't solve their issue: {short}. "
            f"Details were sent {where}{f', ticket {t}' if t else ''}. Your goal: get {name} to join the live call within 5 minutes. "
            "Speak like a polite colleague: one or two short sentences, no lists. If they agree to join, call the confirmjoining "
            "tool (with the minutes they said), then thank them and say goodbye. If they can't, call the cannotjoin tool with what "
            "they said, then thank them and say goodbye. If they ask what the problem is, explain it briefly.")
        if question:
            instructions = (
                f"You are {pack.get('name', '')}'s AI assistant, speaking on a PHONE call with {name}, an expert on the team. "
                f"You are on a live support call with the customer {sess['customer_name']}, who asked: \"{question}\". "
                f"You already asked {name} on Slack but got no reply. Your goal: get the answer. "
                "Speak like a polite colleague: one or two short sentences, no lists. As soon as they give the answer, "
                "call the answer tool with their answer in plain words, then thank them and say goodbye. If they don't "
                "know or can't help now, call the noanswer tool with what they said, then thank them and say goodbye. "
                "If they'd rather join the customer call themselves, call confirmjoining.")
        try:
            r = await telephony.start_call(
                idem=f"{sid}-{int(call['at'])}", to=to, greeting=greeting, instructions=instructions,
                tool_base=f"{base}/llm/{sid}/phone/tool", tool_secret=call["secret"], **({"ask_mode": True} if question else {}))
            res = {"ok": True, "agent_session_id": r.get("agent_session_id"), "status": r.get("status")}
        except telephony.TelephonyError as e:
            res = {"ok": False, "error": str(e)[:400]}
    call.update(res)
    await state.update(sid, {"phone_call": call})
    if res.get("ok"):
        text = f"Agora agent is calling {name} at {to}" + (" to ask the question" if question else "")
    elif res.get("not_connected"):
        text = f"Phone call not connected (would call {to})"
    else:
        text = f"Phone call failed: {res.get('error', '')}"
    await state.add_event(sid, "phone", text, {k: v for k, v in res.items() if k != "secret"})
    return {k: v for k, v in call.items() if k != "secret"}


async def specialist_joining(sid: str, eta_minutes=None) -> None:
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    name = ((pack.get("human") or {}).get("name") or "My colleague").split()[0]
    when = f"in about {eta_minutes} minutes" if eta_minutes else "in a moment"
    await state.add_event(sid, "phone", f"{name} answered and is joining {when}")
    await voice.say(sid, f"Good news: {name} just answered my call and is joining {when}. Please stay with me.")


async def phone_answer(sid: str, answer: str) -> bool:
    """The expert answered the question on the phone."""
    qid = ((await state.get_session(sid)).get("phone_call") or {}).get("qid")
    if not qid or not answer.strip():
        return False
    await state.add_event(sid, "phone", f"Answer on the phone: {answer}")
    return await answer_question(qid, answer.strip()[:1000], by="phone")


async def phone_no_answer(sid: str, note: str = "") -> None:
    qid = ((await state.get_session(sid)).get("phone_call") or {}).get("qid")
    await state.add_event(sid, "phone", f"No answer on the phone: {note}")
    if qid:
        await get_db().expert_questions.update_one({"_id": qid, "status": "calling"}, {"$set": {"status": "no_answer"}})


async def specialist_cannot_join(sid: str, note: str = "") -> None:
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    name = ((pack.get("human") or {}).get("name") or "My colleague").split()[0]
    t = ticket_label(sess.get("ticket"))
    await state.add_event(sid, "phone", f"{name} can't join right now: {note}")
    await voice.say(sid, f"{name} can't join right this minute, but they have all the details"
                         f"{f' in ticket {t}' if t else ''}, and they'll follow up with you soon.")


# ---------------- Free "app call": ring the specialist's On-call page (Agora voice once they accept) ----------------

async def ring_oncall(sid: str, reason: str, ticket: str, human_name: str) -> int:
    from ..ws import hub
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    channel = f"oncall:{sess['pack_id']}"
    devices = hub.count(channel, "oncall")
    await hub.publish(channel, "incoming", {
        "sid": sid, "customer": sess["customer_name"], "product": pack.get("name", ""), "reason": reason[:200],
        "ticket": ticket, "at": time.time()})
    who = (human_name or "the specialist").split()[0]
    await state.add_event(sid, "phone", f"Ringing {who}'s On-call page ({devices} device{'s' if devices != 1 else ''} online)"
                          if devices else f"No On-call device online for {who} (link: Admin or /api/oncall/link)")
    return devices


async def oncall_accepted(sid: str) -> None:
    from ..ws import hub
    sess = await state.get_session(sid)
    pack = await _pack(sess)
    name = ((pack.get("human") or {}).get("name") or "My colleague").split()[0]
    await hub.publish(f"oncall:{sess['pack_id']}", "cancel", {"sid": sid})   # stop ringing on other devices
    await state.add_event(sid, "phone", f"{name} accepted the call on the On-call page")
    await voice.say(sid, f"Good news: {name} just accepted and is joining the call now. Please stay with me.")


async def _handover_summary(sid: str, name: str) -> str:
    """One or two sentences so the specialist knows the situation without asking the customer again."""
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    parts = [f"Quick summary for you, {name}:"]
    if guide:
        done = sess.get("step_index", 0)
        parts.append(f"{sess['customer_name']}'s issue: {guide['title'][0].lower() + guide['title'][1:]}. "
                     f"We finished {done} of {len(guide['steps'])} steps.")
    if sess.get("test_results"):
        t = sess["test_results"][-1]
        parts.append(f"The last test {'passed' if t['passed'] else 'failed'}: {t['detail']}")
    elif sess.get("ticket"):
        parts.append(f"The details are in ticket {ticket_label(sess['ticket'])}.")
    return " ".join(parts)
