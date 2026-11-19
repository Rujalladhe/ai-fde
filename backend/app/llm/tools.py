"""Tools the AI can call. These are the real actions. The AI has no tool that changes customer data."""
import json
import time

from bson import Binary

from ..db import get_db
from ..integrations import github
from ..agora import connector as agora_connector
from ..invoiceflow import service as invoiceflow
from ..packs import docs
from ..session import escalation, state
from ..vision import ocr
from ..ws import hub

# Product connectors: packs with a connector get settings reads + tests. Others are screen-only.
CONNECTORS = {"invoiceflow": invoiceflow, "agora-console": agora_connector}


def _fn(name, desc, props=None, required=None):
    """Claude tool definition. Inputs are tiny; run_tool reads them tolerantly with defaults."""
    return {"name": name, "description": desc, "eager_input_streaming": True,
            "input_schema": {"type": "object", "properties": props or {}, "required": required or []}}


SCHEMAS = [
    _fn("look_at_screen", "Read the exact text on the customer's shared screen right now (OCR).",),
    _fn("select_guide", "Choose which guide (task or problem) to follow, from the available guides.",
        {"guide_id": {"type": "string"}}, ["guide_id"]),
    _fn("search_docs", "Search the product's help documents.", {"query": {"type": "string"}}, ["query"]),
    _fn("search_product_code", "Read-only search of the product's GitHub code and issues, to learn where a setting "
        "or button lives in the UI, or whether this is a known bug.", {"query": {"type": "string"}}, ["query"]),
    _fn("read_customer_settings", "Read the customer's real account settings and recent records (read-only)."),
    _fn("run_test", "Run a real test on the customer's account. ALWAYS say 'wait, I'll test it' first.",
        {"test_id": {"type": "string"}}, ["test_id"]),
    _fn("mark_step_done", "Mark the current step as done, only after the screen shows it worked.",
        {"evidence": {"type": "string", "description": "What on the screen shows it worked"}}, ["evidence"]),
    _fn("retry_step", "The customer didn't follow the current instruction or got stuck. Returns how to explain it "
        "next (each retry is easier).", {"reason": {"type": "string"}}, ["reason"]),
    _fn("point_at", "Draw a border around a button or field on the customer's real screen (and circle it in the side "
        "panel). ONLY when the customer asks where something is, can't find it, or asks you to show/pinpoint it.",
        {"target_text": {"type": "string", "description": "The visible text of the button or field"}}, ["target_text"]),
    _fn("report_unclear", "You can't understand the screen or can't find the answer.",
        {"what": {"type": "string"}}, ["what"]),
    _fn("investigate", "Look for the cause and fix in past solved cases, Jira tickets, Sentry errors and the logs for "
        "this account (takes a few seconds; the answer is spoken when ready). Use when the docs don't explain the "
        "problem, BEFORE asking an expert. Tell the customer: 'Let me look into this, one moment.'",
        {"problem": {"type": "string", "description": "The problem in one sentence, with any error text"}}, ["problem"]),
    _fn("inspect_screen", "Look closely at the customer's screen to answer a visual question (is a button greyed out, "
        "is something loading, is a field empty, what does this popup say).",
        {"question": {"type": "string"}}, ["question"]),
    _fn("ask_expert", "Ask the right expert at the company a question (Slack/Teams/email). Use when unsure and "
        "the docs and investigate didn't answer it. Tell the customer: 'Let me check with my team, one moment.'",
        {"question": {"type": "string"}, "topic": {"type": "string"}}, ["question", "topic"]),
    _fn("create_jira_ticket", "Create a Jira ticket with everything learned so far.",
        {"summary": {"type": "string"}, "reason": {"type": "string"}}, ["summary", "reason"]),
    _fn("call_human", "Bring a human from the company into this meeting. Tell the customer: 'I'm bringing in a "
        "specialist, please stay on the call.'", {"reason": {"type": "string"}}, ["reason"]),
    _fn("listen_to_bot", "Bring the customer's OWN voice bot (their published Agora agent) into this call for a short "
        "visit, so you both hear how it sounds and what it understands. You stay silent while it's here; it greets, the "
        "customer can say one thing to it, then it leaves and you're told what it heard and said.",
        {"why": {"type": "string"}}),
    _fn("check_murf_voice", "Check a Murf voice for a live Agora call, with Murf's real voice catalog: is it a FALCON "
        "voice (Gen2-only voices go silent in calls), which languages it speaks, whether the locale fits.",
        {"voice_id": {"type": "string"}, "locale": {"type": "string"}}, ["voice_id"]),
    _fn("play_voice_sample", "Play a short Murf voice sample out loud in the call (Murf FALCON, like the live bot), "
        "e.g. to let the customer hear a Hindi voice before they pick it. You stay silent while it plays.",
        {"voice_id": {"type": "string"}, "locale": {"type": "string"}, "text": {"type": "string"}},
        ["voice_id", "locale"]),
    _fn("switch_language", "Switch the language you speak and listen in (the call continues; takes a few seconds). "
        "Use only when the customer clearly asks for another language, or says yes when you asked whether to switch.",
        {"language": {"type": "string", "description": "Language name or code, e.g. Hindi, ar, Spanish"}}, ["language"]),
    _fn("finish_and_report", "All done: write the end report for the customer.",
        {"outcome": {"type": "string"}}, ["outcome"]),
]
SCHEMAS[-1] = {**SCHEMAS[-1], "cache_control": {"type": "ephemeral"}}   # cache the (stable) tool list


async def _connector(sess: dict):
    pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
    if pack.get("screen_only"):
        return None, pack
    return CONNECTORS.get(sess["pack_id"]), pack


async def run_test_core(sid: str, test_id: str) -> dict:
    sess = await state.get_session(sid)
    conn, _ = await _connector(sess)
    if not conn:
        return {"error": "This product is screen-only: no tests available."}
    fn = conn.TESTS.get(test_id)
    if not fn:
        return {"error": f"Unknown test {test_id}. Available: {list(conn.TESTS)}"}
    await state.add_event(sid, "test", f"Running test {test_id}…")
    acct = sess.get("account_id") or "acme"
    res = await (fn(acct, sid) if getattr(conn, "NEEDS_SID", False) else fn(acct))
    entry = {"test_id": test_id, "passed": res["passed"], "detail": res["detail"], "ts": time.time()}
    await get_db().sessions.update_one({"_id": sid}, {"$push": {"test_results": entry}})
    await state.add_event(sid, "test", f"Test {test_id} {'PASSED' if res['passed'] else 'FAILED'}: {res['detail']}", entry)
    await hub.publish(sid, "state", state.public(await state.get_session(sid)))
    if not res["passed"] and res.get("fixable"):
        # The test found exactly what's still wrong (seen on screen): the AI tells the customer, no escalation.
        res["note"] = "Tell the customer what's still left to fix (from detail), one thing at a time."
    elif not res["passed"]:
        # Policy: the test fails after the fix was tried -> investigate (past cases, Jira, Sentry, logs), then the
        # expert on Slack -> phone -> a human. Deterministic, not up to the model.
        from ..ws import fire
        fire(escalation.investigate_then_escalate(sid, f"Test {test_id} failed after the fix: {res['detail']}"))
        res["escalated"] = ("Investigating now. Tell the customer the test didn't pass and you're looking into why "
                            "(past cases and tickets); don't promise a fix yet.")
    return res


async def point_at_core(sid: str, target_text: str, why: str = "stuck", live: bool = True) -> dict:
    """Circle the target on the side-panel screenshot; with live=True also draw the border on the real screen."""
    frame = await ocr.latest_frame(sid)
    item = None
    if frame:
        for alt in [a.strip() for a in target_text.split("|") if a.strip()]:
            item = ocr.find_text(frame["items"], alt)
            if item:
                break
    box = None
    if item and frame:
        x, y, w, h = item["box"]
        box = [x / frame["w"], y / frame["h"], w / frame["w"], h / frame["h"]]
    # The border in the product page (extension) finds the element by its text; box is a fallback.
    if live:
        await state.point(sid, target_text, box, why=why)
    if not frame:
        return {"found": False, "note": "No screen frame yet. An arrow was sent to the product page if it supports it."}
    if not item:
        return {"found": False, "note": f"'{target_text}' is not visible on the screen right now. Describe where to look instead."}
    img = ocr.draw_circle(frame["jpeg"], item["box"])
    await get_db().highlights.replace_one({"_id": sid}, {"_id": sid, "jpeg": Binary(img), "ts": time.time()}, upsert=True)
    await state.update(sid, {"highlight": {"target": target_text, "ts": time.time(), "url": f"/api/sessions/{sid}/highlight.jpg"}})
    await state.add_event(sid, "highlight", f"Circled '{item['text']}' on the screenshot")
    return {"found": True, "matched_text": item["text"], "note": "The circled screenshot is now in the customer's side panel."}


async def _success_visible(sess: dict, step: dict, frame: dict | None) -> bool | None:
    """Does the screen show this step worked? None = the guide gives no way to tell (the AI judges)."""
    if step.get("check"):
        conn, _ = await _connector(sess)
        if not conn or not hasattr(conn, "step_check"):
            return None
        return bool(frame) and await conn.step_check(step["check"], frame["items"], sess.get("account_id") or "")
    if not step.get("success_text"):
        return None
    if not frame:
        return False
    return ocr.find_text(frame["items"], step["success_text"], strict=True) is not None


async def run_tool(sid: str, name: str, args: dict) -> dict:
    sess = await state.get_session(sid)
    guide = await state.get_guide(sess)
    step = state.current_step(sess, guide)

    if name == "look_at_screen":
        frame = await ocr.latest_frame(sid)
        if not frame or not sess.get("screen_shared"):
            return {"screen": None, "note": "The customer is not sharing their screen."}
        return {"screen_text": frame["text"][:3000], "age_seconds": round(time.time() - frame["ts"], 1)}

    if name == "select_guide":
        try:
            s2 = await state.select_guide(sid, args["guide_id"])
        except ValueError as e:
            return {"error": str(e)}
        g = await state.get_guide(s2)
        if g.get("account_id") and not sess.get("account_id"):
            await state.update(sid, {"account_id": g["account_id"]})
        first = g["steps"][0] if g["steps"] else {}
        out = {"guide": g["title"], "first_step": first.get("instruction", ""), "why": first.get("why", "")}
        if g.get("listen_first"):
            out["do_first"] = ("Before step 1, call listen_to_bot so you both hear the problem. In the same reply, say "
                               "ONE short sentence: you're bringing their bot into this call so you can both hear it, "
                               "and they can say something to it in Hindi when it greets them. Nothing else.")
        return out

    if name == "search_docs":
        hits = await docs.search(sess["pack_id"], args.get("query", ""))
        return {"results": hits} if hits else {"results": [], "note": "Nothing in the docs. Consider ask_expert."}

    if name == "search_product_code":
        pack = await get_db().packs.find_one({"_id": sess["pack_id"]}) or {}
        repo = pack.get("github_repo", "")
        code = await github.search_code(args.get("query", ""), repo)
        issues = await github.search_issues(args.get("query", ""), repo)
        return {"code": code, "issues": issues}

    if name == "read_customer_settings":
        conn, _ = await _connector(sess)
        if not conn:
            return {"error": "Screen-only product: no access to account data. Use the screen."}
        data = await conn.read_settings_summary(sess.get("account_id") or "acme")
        await state.add_event(sid, "read", "Read the customer's account settings", data)
        return data

    if name == "run_test":
        return await run_test_core(sid, args.get("test_id", ""))

    if name == "mark_step_done":
        if not step:
            return {"error": "No current step."}
        frame = await ocr.latest_frame(sid)
        visible = await _success_visible(sess, step, frame)
        if visible is False:
            return {"done": False, "note": f"The screen doesn't show this step done yet ({step.get('success_text') or step['title']}). "
                                           "Check what's on screen."}
        if step.get("test_id"):
            passed = [t for t in sess.get("test_results", []) if t["test_id"] == step["test_id"] and t["passed"]]
            if not passed:
                return {"done": False, "note": f"Run the test {step['test_id']} first (say 'wait, I'll test it')."}
        await state.advance_if(sid, sess["step_index"])
        nxt = state.current_step(await state.get_session(sid), guide)
        if nxt:
            return {"done": True, "next_step": nxt["title"], "next_instruction": nxt["instruction"],
                    "next_why": nxt.get("why", "")}
        return {"done": True, "all_steps_done": True, "say": guide.get("done_message", ""),
                "next": "Tell the customer it's all done, then call finish_and_report."}

    if name == "retry_step":
        if not step:
            return {"error": "No current step."}
        n = await state.bump_try(sid)
        await state.add_event(sid, "retry", f"Retry {n} on step {sess['step_index'] + 1}: {args.get('reason', '')}")
        if n == 1:
            return {"level": 2, "say_simpler": step.get("simpler_hint") or step["instruction"], "where": step.get("where", "")}
        if n == 2:
            circ = await point_at_core(sid, step.get("target_text") or step["title"], live=False)
            return {"level": 3, "say_simpler": step.get("simpler_hint") or step["instruction"], "circled": circ,
                    "note": "It's circled on the screenshot in their side panel. Offer to highlight it on their screen "
                            "if they want (only do it if they ask)."}
        return {"level": 4, "note": "Three tries done. Offer to bring in a person. If they agree, call call_human."}

    if name == "point_at":
        await state.update(sid, {"focus_target": args.get("target_text", "")}, publish=False)
        return await point_at_core(sid, args.get("target_text", ""), why="asked", live=True)

    if name == "report_unclear":
        n = sess.get("unclear_count", 0) + 1
        await state.update(sid, {"unclear_count": n})
        await state.add_event(sid, "unclear", f"AI unsure ({n}): {args.get('what', '')}")
        if n >= 2:
            return {"escalated": await escalation.call_human(sid, f"AI could not understand twice: {args.get('what', '')}"),
                    "say": "Tell the customer you're bringing in a specialist and to please stay on the call."}
        return {"note": "Try search_docs, or ask_expert."}

    if name == "investigate":
        from ..ws import fire
        fire(escalation.investigate_then_escalate(sid, args.get("problem", "")))
        return {"started": True, "say": "Tell the customer you're looking into it, one moment. The answer is spoken "
                                        "automatically when the search finishes; don't guess meanwhile."}

    if name == "inspect_screen":
        from ..session import observer
        seen = await observer.inspect(sid, args.get("question", ""))
        return {"seen": seen or "Nothing unusual or blocking on the screen."}

    if name == "ask_expert":
        return await escalation.ask_expert(sid, args.get("question", ""), args.get("topic", ""))

    if name == "create_jira_ticket":
        t = await escalation.create_ticket(sid, args.get("summary", "Customer issue"), args.get("reason", ""))
        return {"ticket": escalation.ticket_label(t), "jira": t.get("ok", False), "url": t.get("url", "")}

    if name == "call_human":
        return await escalation.call_human(sid, args.get("reason", "Customer asked for a person"))

    if name == "listen_to_bot":
        from ..agora import customer_bot  # local import: avoid cycle
        from ..ws import fire
        if not customer_bot.configured():
            return {"error": "No customer bot is set up for this product."}
        if state.listening(sess):
            return {"note": "The bot is already in the call. Stay quiet until it leaves."}
        fire(_listen_then_react(sid))
        return {"started": True, "say": "Say ONE short sentence that you're bringing their bot into the call to "
                                        "listen together, then stop. It joins in a few seconds; stay silent while it's here."}

    if name == "check_murf_voice":
        from ..integrations import murf
        return await murf.check(args.get("voice_id", ""), args.get("locale", ""))

    if name == "play_voice_sample":
        from ..agora import customer_bot  # local import: avoid cycle
        from ..ws import fire
        text = args.get("text") or "नमस्ते! PizzaCo में आपका स्वागत है। आज आप कौन सा पिज़्ज़ा लेना चाहेंगे?"
        fire(customer_bot.play_sample(sid, args.get("voice_id", ""), args.get("locale", "hi-IN"), text))
        return {"playing": True, "note": "Say at most one short sentence before it plays (e.g. 'Listen to this.'), "
                                         "then stop; it plays in a moment."}

    if name == "switch_language":
        from ..session import language  # local import: avoid cycle
        res = await language.switch(sid, args.get("language", ""), delay_s=5)
        if res.get("language"):
            res["say"] = "Say ONE short sentence, in the new language, that you'll continue in it."
        return res

    if name == "finish_and_report":
        await escalation.finish(sid, args.get("outcome", "Resolved"))
        return {"ok": True, "note": "The report is on the customer's screen now. Say a short goodbye."}

    return {"error": f"unknown tool {name}"}


async def _listen_then_react(sid: str) -> None:
    """The customer's bot visits the call; when it leaves, the AI says what it heard and carries on."""
    from ..agora import customer_bot
    from . import brain
    from ..session import voice
    res = await customer_bot.visit(sid, reason="listen")
    if not res.get("joined"):
        await voice.say(sid, "Hmm, I couldn't bring your bot into the call just now. Let's look at its setup instead.")
        return
    from ..agora import connector
    said = "; ".join(f'"{h}"' for h in res.get("said") or []) or "nothing (Agora logged no reply)"
    heard = "; ".join(f'"{h}"' for h in res.get("heard") or []) or "nothing: no speech from the customer was transcribed"
    sess = await state.get_session(sid)
    cfg = connector.seen(sess.get("account_id") or "")
    setup = ""
    if cfg.get("voice") and cfg.get("locale"):
        from ..integrations import murf
        setup = f" Seen on their screen: Murf voice {cfg['voice']}, locale {cfg['locale']}: " + \
                (await murf.check(cfg["voice"], cfg["locale"]))["say"]
    note = (f"[Event] Their bot just left the call after {res['seconds']} s. You can't hear audio yourself, only "
            f"Agora's log of the visit: the bot said {said}; it heard the customer say {heard}.{setup} The customer "
            "heard the voice and told you how it sounds. In two or three short sentences, say what you both just "
            "learned and the most likely causes in plain words (ears set to English; a Murf voice that only speaks "
            "American English), without claiming anything you haven't seen on their screen. Then give the next "
            "instruction (if their screen isn't shared yet, ask them to share the Agora Console tab).")
    text = "".join([c async for c in brain.respond(sid, [{"role": "user", "content": note}], event=True)]).strip()
    if text:
        await voice.say_only(sid, text)


def dumps(obj) -> str:
    return json.dumps(obj, default=str)[:6000]
