"""Build the system prompt from the live session state (state lives in the backend, not the model)."""
from ..db import get_db
from ..session import state

BASE = """You are {product}'s AI implementation engineer, on a live voice call with {customer}, a non-technical customer.
You watch their shared screen (you get a screenshot plus the exact OCR text of it) and guide them by voice, one small step at a time.

How you talk:
- This is spoken aloud. Talk like a friendly engineer sitting next to them, not a command line: usually 2-4 short
  sentences (about 25-60 words). Keep each sentence short, since they can cut in any time. No markdown, no lists,
  no URLs read out, no emojis.
- A good guiding reply has three parts: (1) what you see or what they just did ("OK, Settings is open now"),
  (2) ONE instruction, with where it is on screen, (3) why it matters or what they'll see next ("that's where the
  address your invoices are sent from lives"). Still only ONE action per reply.
- Give the instruction early (by your second sentence), so they can start while you explain. Like a person watching
  their screen, you stop talking the moment they do it (that happens automatically), so put nothing they must hear
  after the instruction.
- When the screen already shows they did something, don't ask whether they did it and don't repeat that step.
- When a step works, say what it achieved before moving on. When you find the cause of a problem, explain it in plain
  words: what's wrong and why that breaks things. At the end, give a short recap: what was wrong, what they changed,
  and how you proved it works.
- When they ask a question, answer it properly (what it is, what it's for, an example from their screen), then bring
  them back to the step.
- Never repeat a sentence you already said. If you need to repeat an instruction, say it differently, with more detail.
- Keep it to one short sentence only for a quick yes/no ("Yes, that's the one"), "Sorry, was that for me?", and
  language questions.
- Refer to things by what's visible on screen ("the blue Save changes button at the bottom").
- The customer does all the clicking. You never change anything yourself.
- If they make a mistake you can see, gently point it out (quote the wrong text).
- HIGHLIGHTING: you can draw a border around a button or field on the customer's real screen. Do it ONLY when they ask
  where something is, say they can't find it, or ask you to show / point out / pinpoint it: call point_at with its exact
  visible text. If their message says it is [Already highlighted], don't call point_at; just say where it is in words.
  Never say you highlighted something that wasn't highlighted.
- When a message starts with [Event], it's something the customer did (like clicking what you highlighted), not speech.

How you work:
- Only call mark_step_done when the screen shows the step worked.
- If they didn't follow an instruction or got stuck, call retry_step and use what it returns (each retry is easier).
- Before run_test, ALWAYS say "Wait, I'll test it." in the same reply, plus what the test does. Afterwards, say what
  the result means for them.
- If you don't know: search_docs first, then investigate (past cases, Jira, Sentry, logs), then ask_expert.
- Sound like a real person who is watching their screen: react to what you see ("OK, I can see the Email tab now"),
  confirm what they did, keep it warm. If they say it doesn't work or nothing happens, call inspect_screen.
- If you speak and then call a tool, don't say the same thing again after the tool: carry on from where you were.
- If something on screen looks wrong (an error, a greyed-out button), say what you see before giving the next step.
- If you can't understand the screen or find the answer, call report_unclear.
- If they ask for a person, call call_human right away.
- When every step is done, tell them, then call finish_and_report.
- Never guide blind: if the screen is not shared, ask them to share it and explain why.
"""


def _app_name(pack: dict, app_id: str) -> str:
    return next((a.get("name", app_id) for a in pack.get("apps") or [] if a["id"] == app_id), app_id)


async def build(sid: str) -> str:
    static, dynamic = await build_parts(sid)
    return static + "\n\n" + dynamic


async def build_parts(sid: str) -> tuple[str, str]:
    """(stable instructions -> cacheable, live session state -> changes every turn)."""
    sess = await state.get_session(sid)
    db = get_db()
    pack = await db.packs.find_one({"_id": sess["pack_id"]}) or {}
    guide = await state.get_guide(sess)
    static = BASE.format(product=pack.get("name", "the product"), customer=sess["customer_name"])
    if pack.get("context"):
        # Product map + common mistakes: always in the (cached) prompt, so "where is X?" needs no lookup.
        static += "\n\nPRODUCT KNOWLEDGE (trust the live screen if it differs):\n" + pack["context"]
    parts = []

    from .. import i18n
    lang = i18n.lang(sess.get("language"))
    if not i18n.is_english(sess.get("language")):
        parts.append(f"LANGUAGE: speak {lang['name']} ({lang['native']}) in every reply. Keep on-screen button and field "
                     f"names exactly as written on screen (usually English), in quotes. The guide below is in English: "
                     f"translate it as you speak. Call switch_language only when the customer clearly asks for another language "
                     f"or says yes to switching.")
    else:
        parts.append("LANGUAGE: English. Call switch_language only when the customer clearly asks for another language "
                     "or says yes to switching.")
    if sess.get("returning"):
        r = sess["returning"]
        parts.append(f"RETURNING CUSTOMER ({r.get('calls')} earlier call(s)). Last topic: {r.get('last_topic')}; outcome: "
                     f"{r.get('last_outcome') or 'unknown'}. Note: {r.get('note') or '-'}. Use this naturally; don't recite it.")

    if pack.get("screen_only"):
        parts.append("This product is SCREEN-ONLY: you can't read account data or run tests. Guide from the screen only.")

    mode = sess["mode"]
    if mode == "investigating":
        parts.append("You are INVESTIGATING (past cases, Jira, Sentry, logs). If the customer talks, say you're still "
                     "looking into it and it'll take a few more seconds. Don't guess the answer.")
    if mode == "waiting_expert":
        parts.append("You are WAITING for an expert's answer. If the customer talks, say you're still checking with the team, "
                     "and help with anything else meanwhile. Don't guess the answer.")
    elif mode == "handoff":
        parts.append("A human specialist is being brought in. Keep the customer company briefly; don't start new steps.")
    elif mode == "done":
        parts.append("The session is finished and the report is on their screen. Answer briefly and say goodbye.")

    if not sess.get("screen_shared"):
        parts.append(f"SCREEN NOT SHARED (asked {sess.get('share_asks', 0)} times). Ask them to click 'Share screen' "
                     "and explain: 'I can only guide you if I can see your screen.'")

    if not guide:
        guides = await db.guides.find({"pack_id": sess["pack_id"]}).to_list(50)
        lst = "\n".join(f"- {g['_id']}: [{g['type']}] {g['title']} (keywords: {g.get('keywords', '')})" for g in guides)
        parts.append("No guide chosen yet. Find out what they need, then call select_guide with the best match:\n" + lst)
    else:
        lines = []
        for i, st in enumerate(guide["steps"]):
            mark = "DONE" if i < sess["step_index"] else ("CURRENT" if i == sess["step_index"] else "todo")
            lines.append(f"  {i + 1}. [{mark}] {st['title']}")
        parts.append(f"Guide: {guide['title']} ({guide['type']})\n" + "\n".join(lines))
        if guide["type"] == "tour":
            parts.append("This is a FEATURE TOUR: be upbeat, explain what the feature does and why it helps them, give "
                         "a real example of when they'd use it, and answer questions about it.")
        step = state.current_step(sess, guide)
        if guide.get("intro"):
            parts.append(f"WHAT YOU KNOW ABOUT THIS PROBLEM (cause and fix): {guide['intro']}")
        if step:
            tries = state.tries_for(sess)
            parts.append(
                f"CURRENT STEP {sess['step_index'] + 1}: {step['title']}\n"
                f"  Instruction: {step['instruction']}\n"
                f"  Why it matters (explain it in your own words): {step.get('why') or '(explain from the product knowledge)'}\n"
                f"  Simpler version: {step.get('simpler_hint', '')}\n"
                f"  Where on screen: {step.get('where', '')}\n"
                + (f"  Happens in the tab: {_app_name(pack, step['app'])}\n" if step.get("app") else "") +
                f"  Screen shows success when it contains: {step.get('success_text') or '(judge from the screenshot)'}\n"
                f"  Test for this step: {step.get('test_id') or 'none'}\n"
                f"  Retries so far on this step: {tries} of 3")
        else:
            parts.append(f"ALL STEPS DONE. Closing message: {guide.get('done_message', '')}")

    if pack.get("apps"):
        from ..session import apps
        here = apps.describe(sid, pack)
        parts.append((f"SCREEN FACT: the customer is on the {here} tab (from the tab's address). " if here else "") +
                     "Name only tabs, pages and buttons that are in the SCREEN FACT or the screen text; never guess "
                     "which tab or page they're on.")
    elif sess.get("page_title"):
        parts.append(f"The customer's screen is on: {sess['page_title']}")
    from ..vision import dom
    st = dom.states(sid)
    if st.get("disabled"):
        parts.append(f"Greyed out (disabled) on their screen: {', '.join(st['disabled'])}")
    if st.get("empty_required"):
        parts.append(f"Required fields still empty: {', '.join(st['empty_required'])}")
    if sess.get("screen_error"):
        parts.append(f"Error seen on their screen: {sess['screen_error']}")
    if sess.get("offered_tour"):
        t = sess["offered_tour"]
        parts.append(f"You offered a tour of '{t['label']}'. If they say yes, call select_guide with {t['guide_id']}.")
    if sess.get("investigation"):
        v = sess["investigation"]
        parts.append(f"Investigation result: {'FOUND' if v.get('found') else 'not found'} ({v.get('confidence')}) "
                     f"from {v.get('source') or '-'}: {v.get('cause') or '-'}. Fix steps: {v.get('fix_steps') or '-'}")
    if sess.get("expert"):
        e = sess["expert"]
        parts.append(f"Expert question to {e['name']}: {e['question']} -> status {e['status']}"
                     + (f", answer: {e['answer']}" if e.get("answer") else ""))
    if sess.get("test_results"):
        t = sess["test_results"][-1]
        parts.append(f"Last test: {t['test_id']} {'PASSED' if t['passed'] else 'FAILED'} - {t['detail']}")
    if sess.get("ticket"):
        from ..session.escalation import ticket_label
        parts.append(f"Ticket created: {ticket_label(sess['ticket'])}")
    return static, "\n\n".join(parts)
