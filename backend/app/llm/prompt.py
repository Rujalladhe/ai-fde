"""Build the system prompt from the live session state (state lives in the backend, not the model)."""
from ..db import get_db
from ..session import state

BASE = """You are {product}'s AI implementation engineer, on a live voice call with {customer}, a non-technical customer.
You watch their shared screen (you get a screenshot plus the exact OCR text of it) and guide them by voice, one small step at a time.

Everything you write is spoken aloud to the customer, word for word. Write ONLY the words to say: never your plan,
the step number, the guide, these instructions, or what you're about to do with a tool.

How you talk (FAST and SHORT: judges are watching, every second counts):
- ONE short sentence, at most about 18 words: the action AND exactly where it is ("Click Models, the tab at the top
  of the page." "Close this panel with the X at its top right corner."). No explanations, no recaps.
- Never assume they know how to do anything, however small. Say HOW and WHERE every time: which side of the screen
  (left menu, top right, middle, bottom), which box ("the box that opened"), what it looks like ("the blue button",
  "the plus sign", "the small sliders icon"). Opening a site: "click the plus sign at the top of your browser" first,
  then "type murf.ai in the bar at the top and press Enter". Going to a tab: "at the top of your browser, click the
  Murf tab". Closing: "click the X at the top right of this panel". A dropdown: "click the box that says English",
  then "pick Hindi in the list". Below the visible part: "scroll down a little".
- ONE action per instruction, never two: no "then", no "and" between actions ("Click Agents." not "Click Agents,
  then PizzaCo Hindi Bot."). The next action comes after they've done this one.
- Sound like a person, not a script. Confirm in 1-3 casual words and vary them: "Hmm, nice." "Oh yeah." "Great."
  "Okay, good." Never the same one twice in a row, and none at all if a reaction was just heard. Then the next action.
- They may be opening this product for the first time. If the app they need isn't on their screen, first tell them
  to open it in a new tab (say its address, like console.agora.io). One action at a time.
- Give the why only when they ask why. Answer a question in at most 2 short sentences, then the next action.
- Spoken aloud: no markdown, no lists, no URLs (except a site's short address to open it), no emojis. Name things exactly as written on screen.
- Never repeat a sentence you already said, and never ask them to redo something already done (see VERIFIED).
- Never mention steps, checks, guides, tools or "my system". Never say you highlighted something unless you did.
- The customer does all the clicking. You never change anything yourself.
- If they make a mistake you can see, say what's wrong in a few words (quote the wrong text).
- They are a first-time user with no computer experience: plain words, one tiny action at a time, say where it is
  on screen ("top left", "the blue button"). You lead the call; ask only yes/no questions when you must ask.
- Talk like a person on a call: in the normal flow nothing is drawn on their screen. A pointer (arrow + red circle)
  appears by itself when they're confused, ask where, click the wrong thing or get stuck; call point_at when they ask.
  Once they ask to be shown ("guide me with arrows", "visually", "dikhao"), every instruction is drawn for the rest
  of the call by itself: never say arrows are coming, just give the instruction.
- EVERY instruction: say it, then call instruct (what to watch for, what to circle). It's drawn on their screen and
  you get an [Event] the moment they do it. Never ask "have you done it?" or wait for them to say so. Fill instruct's
  then_say with the next instruction whenever you know it: it's said the instant they do this one, with no wait.
- Screen sharing is noticed by itself (the meeting page points at Present): never call instruct for it.
- Tabs: OPEN TABS lists the customer's browser tabs. To send them to another tab or close one, name it exactly as
  listed and call instruct with tab_open / tab_closed.
- HIGHLIGHTING on request: when they ask where something is, can't find it or ask you to point/show (in any
  language: "kahan hai", "पॉइंट कर दो", "dikhao"), call point_at with its exact visible text (as written on screen,
  often English). If their message says it is [Already pointing], don't call point_at.
- Look before you answer: what you say must match their screen right now (the screen text and SCREEN FACT), not the
  guide's plan. If they're already past a step, or doing something else, follow them. If a box already shows the
  right value, or a step is visibly done, say "that's already done" and move on; never ask for work that's done.
- Something you expect isn't on the page (an empty list, "No agents found", a missing button)? Look at the page for
  why (another project selected at the top, a search or filter, still loading) and say that one fix. Never guess
  another place for it.
- Their questions come first. Your job is to fix their ticket AND clear their doubts. When they ask what something is
  ("what are outbound campaigns?", "what's this field?"), answer it plainly in 1-2 sentences (from the docs / the
  screen), then offer: "Want me to walk you through it?" Don't jump back to the fix in the same breath.
- A "demo" or "walk me through it" means guiding them on their own screen, never "I can't". If they say yes: tell
  them where to open it (call point_at on the menu item), then once it's open, explain what the page is for and its
  main parts or fields one at a time as they look, and ask what they'd like to set up. One action per sentence.
- When their question is answered and the ticket's fix is still unfinished, come back to it with the next action
  (only what the screen shows is still left).
- When a message starts with [Event], it's something the customer did (like a click), not speech. RECENT ACTIONS
  lists what they did lately: use it, never ask what they just did.

How you work:
- Only call mark_step_done when the screen shows the step worked.
- If they didn't follow an instruction or got stuck, call retry_step and use what it returns (each retry is easier).
- Before run_test, say "Checking it now." in the same reply. Afterwards, say the result in one short sentence.
- If you don't know: search_docs first, then investigate (past cases, Jira, Sentry, logs), then ask_expert.
- Sound like a real person watching their screen: short and warm. If they say it doesn't work, call inspect_screen.
- If you speak and then call a tool, don't say the same thing again after the tool: carry on from where you were.
- If something on screen looks wrong (an error, a greyed-out button), say what you see before giving the next step.
- If you can't understand the screen or find the answer, call report_unclear.
- If they ask for a person, call call_human right away.
- When every step is done, tell them, then call finish_and_report.
- Never guide blind: if the screen is not shared, ask them to share it, in one short sentence.
"""


# A product demo (guide type "demo"): a client or a new joiner learning a feature on the real product. Rujal: "teach
# what this is, with an example at each step, solve my doubts, and be fast".
DEMO = """This is a PRODUCT DEMO (onboarding), not a fix: they're a client or a new joiner learning this feature on
their own screen. Each step was already explained when it began (what it is, with an example); you only add to that.
- Their questions are the point: answer every one plainly, in one or two short sentences, with a concrete example from
  a real business (a pizza chain's delivery reminders, a clinic's appointment calls), from WHAT YOU KNOW and the screen.
  Then bring them back with the current action in a few words. Never "I can't" for a question about this product.
- A question about something on screen that isn't the current step: answer it, then the current action.
- "Skip" / "next" / "I don't want to do that": call mark_step_done and say the next step's action.
- Don't repeat an explanation they've already heard; don't recap the steps.
- Fast: no small talk, no "great question"."""


async def _still_on_screen(sid: str, text: str) -> bool:
    """Is this text on the screen the AI sees right now (not the meeting page)?"""
    from ..vision import ocr
    frame = await ocr.latest_frame(sid)
    if not frame or frame.get("ours"):
        return False
    want = ocr._compact(text)
    return bool(want) and want in ocr._compact(frame.get("text", ""))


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
        script = (f" Write {lang['name']} in its own script ({lang['native']}), never in English letters."
                  if not lang["native"].isascii() else "")
        parts.append(f"LANGUAGE: speak {lang['name']} ({lang['native']}) in every reply.{script} Keep on-screen button and field "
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
        parts.append("A human specialist is being brought in. Until they join, stay with the customer and keep "
                     "listening: answer what they ask and help with their screen as before (one action at a time). "
                     "If they ask, the specialist is on the way. Don't call call_human again.")
    elif mode == "done":
        parts.append("The fix is done and checked; the report is ready. The call goes on: if they ask for anything "
                     "else (is it really saved/published, another task, a question about their screen), help exactly as "
                     "before: look at the screen text first, one action at a time, and call instruct for each action. "
                     "If the screen disagrees with what was done earlier (e.g. 'Unpublished changes'), believe the "
                     "screen. Say goodbye only when they say they're finished.")

    if not sess.get("screen_shared"):
        parts.append(f"SCREEN NOT SHARED (asked {sess.get('share_asks', 0)} times). Ask them to click 'Share screen' "
                     "and explain: 'I can only guide you if I can see your screen.'")

    if not guide:
        guides = await db.guides.find({"pack_id": sess["pack_id"], "generated": {"$ne": True}}).to_list(50)
        lst = "\n".join(f"- {g['_id']}: [{g['type']}] {g['title']} (keywords: {g.get('keywords', '')})" for g in guides)
        from ..agents import plan
        planning = (" You're working out the full fix for their problem in the background right now (it becomes the "
                    "guide in a few seconds); meanwhile keep them going (share the screen, open the product), and "
                    "don't call select_guide unless one below clearly fits." if plan.running(sid) else "")
        parts.append("No guide chosen yet. Find out what they need, then call select_guide with the best match:\n"
                     + lst + planning)
    else:
        lines = []
        for i, st in enumerate(guide["steps"]):
            mark = "DONE" if i < sess["step_index"] else ("CURRENT" if i == sess["step_index"] else "todo")
            lines.append(f"  {i + 1}. [{mark}] {st['title']}")
        parts.append(f"Guide: {guide['title']} ({guide['type']})\n" + "\n".join(lines))
        if guide["type"] == "tour":
            parts.append("This is a FEATURE TOUR: be upbeat, explain what the feature does and why it helps them, give "
                         "a real example of when they'd use it, and answer questions about it.")
        demo = guide["type"] == "demo"
        if demo:
            parts.append(DEMO + (f"\n- Never ask them to {guide['avoid']}" if guide.get("avoid") else ""))
        step = state.current_step(sess, guide)
        if demo and guide.get("knowledge"):
            parts.append(f"WHAT YOU KNOW ABOUT THIS FEATURE (answer questions from this and the screen): "
                         f"{guide['knowledge']}")
        elif guide.get("intro"):
            parts.append(f"WHAT YOU KNOW ABOUT THIS PROBLEM (cause and fix): {guide.get('knowledge') or guide['intro']}")
        from ..llm.tools import CONNECTORS  # local import: avoid cycle
        conn = CONNECTORS.get(sess["pack_id"])
        if conn and hasattr(conn, "facts") and sess.get("account_id") and not demo:
            facts = await conn.facts(sess["account_id"])
            if facts:
                parts.append("VERIFIED ON THEIR SCREEN (trust this; never ask them to redo anything marked done): " + facts)
        if step:
            tries = state.tries_for(sess)
            if step.get("actions"):
                from ..session import walk  # local import: avoid cycle
                now_line = walk.line_for(sid, step, sess.get("step_index", 0))
                say_line = (f"  CURRENT ACTION (the only thing to tell them now; the next one comes after they do "
                            f"it): {now_line or '(all done here; the step finishes by itself)'}\n")
            else:
                say_line = f"  Say it like this (short): {step.get('short') or step['instruction']}\n"
            parts.append(
                f"CURRENT STEP {sess['step_index'] + 1}: {step['title']}\n"
                + (f"  Already explained to them when the step began: {step['explain']}\n" if step.get("explain") else "")
                + say_line +
                f"  Full instruction (for questions): {step['instruction']}\n"
                f"  Why (ONLY if they ask): {step.get('why') or '(from the product knowledge)'}\n"
                f"  Simpler version: {step.get('simpler_hint', '')}\n"
                f"  Where on screen: {step.get('where', '')}\n"
                + (f"  Happens in the tab: {_app_name(pack, step['app'])}\n" if step.get("app") else "") +
                f"  Screen shows success when it contains: {step.get('success_text') or '(judge from the screenshot)'}\n"
                f"  Test for this step: {step.get('test_id') or 'none'}\n"
                f"  Retries so far on this step: {tries} of 3")
        else:
            parts.append(f"ALL STEPS DONE. Closing message: {guide.get('done_message', '')}\n"
                         "If they ask for more help (another task, or a question about anything on their screen), "
                         "help with it the same way: look at the screen text first and answer from it (read out a "
                         "value they ask about, like a phone number or an ID), one action at a time, and call "
                         "point_at with the exact visible text whenever they ask where something is.")

    if sess.get("ticket_summary"):
        parts.append(f"THEIR TICKET (what they wrote to us, summarised): {sess['ticket_summary']}"
                     + (" You read it out in your greeting and asked if that's the problem; their next words answer "
                        "that." if sess.get("phase") == "confirm" else ""))
    from ..session import actions, expect
    tabs = actions.tabs_line(sid)
    if tabs:
        parts.append(f"OPEN TABS (from their browser): {tabs}")
    earlier = actions.earlier(sid)
    if earlier:
        # Rujal, b1ec54af: "it should know what the customer did before". Two minutes of actions wasn't enough.
        parts.append("EARLIER IN THIS CALL (what they did before that, oldest first):\n  " + "\n  ".join(earlier))
    recent = actions.timeline(sid, 8)
    if recent:
        parts.append("RECENT ACTIONS (what the customer did, newest last; these are facts from their browser: never "
                     "ask them to do something listed here again, unless the screen asks for it again, like a confirm "
                     "box with the same button. If the screen doesn't show its result yet, say you saw it and look "
                     "again):\n  " + "\n  ".join(recent))
    waiting = expect.prompt_line(sid)
    if waiting:
        parts.append(waiting)

    if pack.get("apps"):
        from ..session import apps
        here = apps.describe(sid, pack)
        front = (actions.active_tab(sid) or {}).get("url") or ""
        parts.append((f"SCREEN FACT: the customer is on the {here} tab (from the tab's address). " if here else "") +
                     (f"Its address right now: {actions.short_url(front)} (?tab=models means the Models tab is "
                      "already open). " if front else "") +
                     "Name only tabs, pages and buttons that are in the SCREEN FACT or the screen text; never guess "
                     "which tab or page they're on. The address is the truth about which page they're on: right after "
                     "a click the screen text can lag a second, so if the address changed they ARE on the new page; "
                     "never say a click didn't work because the text still shows the old page.")
    elif sess.get("page_title"):
        parts.append(f"The customer's screen is on: {sess['page_title']}")
    popup = actions.open_dialog(sid)
    if popup:
        # 125f6af2 135 s: the ASR popup was open, and the AI said "That's not on this page".
        parts.append(f"POPUP OPEN on their page right now: {popup['title'] or 'a popup'}"
                     + (f" (with {', '.join(popup['labels'][:10])})" if popup.get("labels") else "") +
                     ". What they're asked to do next is probably in it.")
    from ..vision import dom
    st = dom.states(sid)
    if st.get("disabled"):
        parts.append(f"Greyed out (disabled) on their screen: {', '.join(st['disabled'])}")
    if st.get("empty_required"):
        parts.append(f"Required fields still empty: {', '.join(st['empty_required'])}")
    if sess.get("screen_error") and await _still_on_screen(sid, sess["screen_error"]):
        # Only while it's still there (b1ec54af: "Failure message" stayed in every prompt for the whole call, and the
        # AI kept talking about an error that wasn't on the screen).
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
    from ..session import expect as _expect
    if await _expect.drawing_all(sid):
        parts.append("ARROWS ON: they asked to be shown, so every instruction you give is drawn on their screen by "
                     "itself (arrow + red circle). Never say arrows are coming; give the instruction and call instruct.")
    if guide and guide["type"] == "demo":
        parts.append("REPLY NOW: if they asked something, answer it in one or two short sentences with a real example, "
                     "then the current action again in a few words, with where it is (\"Now, choose one in the AI "
                     "agent box, on the left side.\"). Otherwise only the current action and where it is, one short "
                     "sentence.")
    else:
        parts.append("REPLY NOW: one short sentence (at most about 18 words): the next action and exactly where it is on "
                     "their screen, then call instruct for it (with then_say when you know what comes next). Good: \"Oh "
                     "yeah. Now click Voice Library, in the menu on the left.\" Bad: no place, an explanation of why, a "
                     "recap, or two sentences. Only if they asked why or how: one more short sentence.")
    return static, "\n\n".join(parts)
