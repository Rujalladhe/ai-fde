import json
import logging
import re

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, WebSocket
from fastapi.responses import Response
from pydantic import BaseModel

from ..agora import agent as agora
from ..agora.token import AGENT_UID, AVATAR_UID, CUSTOMER_UID, HUMAN_UID, SCREEN_UID, build_token
from ..config import get_settings
from ..db import get_db
from ..llm import brain
from ..vision import dom, latency, ocr
from ..ws import fire, hub
from .. import i18n
from ..learn import recorder
from . import actions, escalation, expect, language, pinpoint, spot, state, ticket, voice, watcher

router = APIRouter(tags=["sessions"])
log = logging.getLogger("sessions")
ROLES = {"customer": CUSTOMER_UID, "screen": SCREEN_UID, "human": HUMAN_UID}


class SessionIn(BaseModel):
    pack_id: str
    customer_name: str = "Customer"
    guide_id: str | None = None
    account_id: str | None = None
    language: str | None = None
    ticket: str | None = None        # what the customer wrote to support (ticket or email): read out in the greeting


class LanguageIn(BaseModel):
    language: str


class SayIn(BaseModel):
    text: str


class ScreenIn(BaseModel):
    shared: bool


class AnswerIn(BaseModel):
    answer: str


class MotionIn(BaseModel):
    score: float = 0


class TalkIn(BaseModel):
    who: str             # "ai" | "customer"
    talking: bool
    ms: int = 0          # how long the utterance lasted (sent when it ends)
    quiet_ms: int | None = None   # how long ago the sound actually stopped (the page waits 700 ms to be sure)
    barge: bool = False  # the customer started talking while the AI was talking
    interrupt: bool = False   # ...and kept talking (a voice, not a noise): stop the AI now


class PointIn(BaseModel):
    target: str = ""
    x: float | None = None    # the specialist tapped their screen: 0..1 across the shared screen...
    y: float | None = None    # ...and 0..1 down (spot.py)
    id: str = ""              # the tap, so its 'drawn' answer finds it


async def _sess(sid: str) -> dict:
    s = await state.get_session(sid)
    if not s:
        raise HTTPException(404, "session not found")
    return s


@router.get("/api/status")
async def status():
    s = get_settings()
    return {"integrations": s.integrations(), "public_base_url": s.public_base_url, "model": s.claude_model}


@router.post("/api/sessions")
async def create(body: SessionIn):
    pack = await get_db().packs.find_one({"_id": body.pack_id})
    if not pack:
        raise HTTPException(404, "pack not found")
    account = body.account_id
    if not account and body.guide_id:
        g = await get_db().guides.find_one({"_id": body.guide_id})
        account = (g or {}).get("account_id")
    guide_id = body.guide_id
    prepared = None
    if (body.ticket or "").strip():
        # Read the ticket now (not during the call): a 2-sentence summary for the greeting, and the guide it needs.
        prepared = await ticket.prepare(pack, body.ticket.strip(), body.customer_name)
        guide_id = guide_id or prepared.get("guide_id")
        if not account and guide_id:
            g = await get_db().guides.find_one({"_id": guide_id})
            account = (g or {}).get("account_id")
    sess = await state.create_session(body.pack_id, body.customer_name, guide_id,
                                      account or pack.get("default_account_id"),
                                      language=i18n.resolve(body.language or "") or None)
    if prepared:
        sess = await state.update(sess["_id"], {"ticket_text": body.ticket.strip()[:4000],
                                                "ticket_summary": prepared["summary"], "phase": "confirm"},
                                  publish=False)
        await state.add_event(sess["_id"], "ticket", f"Ticket read: {prepared['summary']}"
                              + (f" (guide: {guide_id})" if guide_id else " (no guide fits: the AI works out the fix)"))
        if not guide_id and get_settings().auto_plan:
            from ..agents import plan
            fire(plan.make_plan(sess["_id"], body.ticket.strip()))      # think the whole fix through before the call
    await state.add_event(sess["_id"], "session", f"Session created for {sess['customer_name']}")
    return state.public(sess)


@router.get("/api/sessions")
async def list_sessions():
    rows = await get_db().sessions.find({"sample": {"$ne": True}}, {"llm_secret": 0, "transcript": 0, "events": 0}).sort("created_at", -1).to_list(30)
    return rows


@router.get("/api/sessions/{sid}")
async def get(sid: str):
    return state.public(await _sess(sid))


@router.get("/api/sessions/{sid}/join")
async def join_info(sid: str, role: str = "customer"):
    sess = await _sess(sid)
    if role not in ROLES:
        raise HTTPException(400, "bad role")
    s = get_settings()
    if not s.integrations()["agora"]:
        raise HTTPException(503, "Agora is not configured")
    uid = ROLES[role]
    return {"app_id": s.agora_app_id, "channel": sess["channel"], "uid": uid, "token": build_token(sess["channel"], uid),
            "agent_uid": AGENT_UID, "screen_uid": SCREEN_UID, "customer_uid": CUSTOMER_UID, "human_uid": HUMAN_UID,
            "avatar_uid": AVATAR_UID}


@router.get("/api/face")
async def face_info():
    """The AI's face (Protoface): available? minutes of credits left? (for the lobby's switch)"""
    from ..agora import avatar
    return await avatar.summary()


@router.post("/api/sessions/{sid}/agent/start")
async def agent_start(sid: str, face: bool | None = None):
    sess = await _sess(sid)
    if face is not None and not sess.get("agent_id"):
        await state.update(sid, {"face_off": not face})    # the lobby's "show the AI's face" switch
    s = get_settings()
    if not s.public_base_url:
        raise HTTPException(503, "PUBLIC_BASE_URL is not set (start the tunnel: scripts/tunnel.sh)")
    if sess.get("agent_id"):
        return {"agent_id": sess["agent_id"], "already": True}
    if sess.get("mode") == "done" and sess.get("kind", "help") == "help":
        # The customer is back on a finished call (the same link): help them again. A "done" session keeps the AI
        # from doing anything by itself (no reminders, no reactions to what they do), so it would only ever answer.
        sess = await _reopen(sid, sess)
    if not await _tunnel_ok():
        msg = ("Voice is offline: Agora can't reach this server through PUBLIC_BASE_URL (the public tunnel is down). "
               "Run scripts/tunnel.sh; the backend picks up the new address by itself.")
        await state.add_event(sid, "error", msg)
        raise HTTPException(503, msg)
    try:
        agent_id = await language.start(sid)
    except agora.AgoraError as e:
        await state.add_event(sid, "error", str(e)[:300])
        raise HTTPException(502, str(e)[:500])
    lang = i18n.lang(sess.get("language"))["name"]
    await state.add_event(sid, "agent", f"AI joined the meeting ({lang})")
    if sess.get("kind") != "teach":
        watcher.start(sid)
    else:
        from ..learn import curious  # local import: avoid cycle
        curious.start(sid)          # the apprentice asks its questions in the expert's pauses
    return {"agent_id": agent_id}


async def _reopen(sid: str, sess: dict) -> dict:
    guide = await state.get_guide(sess)
    steps = (guide or {}).get("steps") or []
    fields = {"mode": "guiding", "human_joined": False, "tries": {}, "unclear_count": 0, "share_asks": 0,
              "screen_shared": False, "expert": None, "listening": None}
    if sess.get("step_index", 0) >= len(steps):
        fields["step_index"] = 0                     # everything was done: start the guide again
    if sess.get("ticket_summary"):
        fields["phase"] = "confirm"
    await state.add_event(sid, "session", "The customer is back on a finished call: the AI helps again")
    return await state.update(sid, fields)


async def _tunnel_ok() -> bool:
    """Agora calls our brain at PUBLIC_BASE_URL. A dead tunnel means a deaf AI, so check before joining.
    The Mac's own DNS sometimes can't find a trycloudflare name that Agora (on public DNS) reaches fine: then ask
    Cloudflare's DNS for the address and ping that, instead of calling a working tunnel dead."""
    url = get_settings().public_base_url.rstrip("/") + "/llm/ping"
    ok = await _ping(url)
    if ok is not None:
        return ok
    host = url.split("/")[2]
    ip = await _public_dns(host)
    return bool(ip) and bool(await _ping(url, ip))


async def _ping(url: str, ip: str | None = None) -> bool | None:
    """200 from the URL (through `ip` when given); None when it couldn't connect at all."""
    import httpx
    host = url.split("/")[2]
    try:
        async with httpx.AsyncClient(timeout=6) as c:
            if ip:
                r = await c.get(url.replace(host, ip, 1), headers={"Host": host}, extensions={"sni_hostname": host})
            else:
                r = await c.get(url)
        return r.status_code == 200
    except httpx.ConnectError:
        return None
    except httpx.HTTPError:
        return False


async def _public_dns(host: str) -> str | None:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get("https://cloudflare-dns.com/dns-query", params={"name": host, "type": "A"},
                            headers={"accept": "application/dns-json"})
        return next((a["data"] for a in r.json().get("Answer") or [] if a.get("type") == 1), None)
    except (httpx.HTTPError, ValueError, KeyError):
        return None


@router.get("/api/languages")
async def languages():
    return [{"code": c, "name": l["name"], "native": l["native"]} for c, l in i18n.LANGS.items()]


@router.post("/api/sessions/{sid}/language")
async def set_language(sid: str, body: LanguageIn):
    """Switch the AI's language now, even in the middle of the call."""
    await _sess(sid)
    res = await language.switch(sid, body.language)
    if res.get("error"):
        raise HTTPException(400, res["error"])
    return res


@router.post("/api/sessions/{sid}/face/ended")
async def face_ended(sid: str):
    """The AI's face (Protoface) left the call while the AI was still in it: carry on voice-only."""
    await _sess(sid)
    from ..agora import avatar
    return await avatar.face_ended(sid)


@router.post("/api/sessions/{sid}/agent/stop")
async def agent_stop(sid: str):
    sess = await _sess(sid)
    if sess.get("agent_id"):
        try:
            await agora.stop_agent(sess["agent_id"], sess["channel"])
        except agora.AgoraError as e:
            log.warning("stop failed: %s", e)
        await state.update(sid, {"agent_id": None})
        await state.add_event(sid, "agent", "AI left the meeting")
    return {"ok": True}


@router.post("/api/sessions/{sid}/agent/silent")
async def agent_silent(sid: str):
    """The meeting page: the AI joined the call but no sound came from it (frontend lib/agora.ts). A new agent takes
    its place and says the same first words, like the customer leaving and joining again (language.replace_silent)."""
    await _sess(sid)
    return await language.replace_silent(sid)


@router.post("/api/sessions/{sid}/agent/resume")
async def agent_resume(sid: str):
    """Human hands the customer back to the AI."""
    await _sess(sid)
    await state.update(sid, {"mode": "guiding", "human_joined": False, "voice_only": False})
    return await agent_start(sid)


@router.post("/api/sessions/{sid}/screen")
async def screen(sid: str, body: ScreenIn):
    await _sess(sid)
    was = (await state.get_session(sid) or {}).get("screen_shared")
    await state.update(sid, {"screen_shared": body.shared})
    await state.add_event(sid, "screen", "Screen sharing started" if body.shared else "Screen sharing stopped")
    if body.shared and not was:
        e = expect.current(sid)
        if e and re.search(r"share|present|screen|स्क्रीन|शेयर", f"{e.value} {e.target}", re.I):
            await expect.clear(sid)           # "click Share screen" is done; after_share says what's next
        fire(expect.after_share(sid))         # "Thanks, I can see your screen." + the first step, drawn on the page
    return {"ok": True}


@router.get("/api/sessions/{sid}/turns")
async def session_turns(sid: str):
    """Where each spoken turn's time went, from Agora's own metrics (works after the call; kept 7 days), plus a quick
    check of the public tunnel Agora uses to reach our brain."""
    import statistics
    import time as _t
    sess = await _sess(sid)
    ids = [a["id"] for a in sess.get("agent_ids") or []]
    if not ids:
        try:                                         # calls before agent ids were saved: ask Agora for the channel's
            ids = list(reversed(await agora.agents_in(sess["channel"], int(sess["created_at"]) - 60)))
        except agora.AgoraError as e:
            raise HTTPException(502, str(e)[:300])
    rows = []
    for aid in ids:
        try:
            for t in await agora.turns(aid, sess["channel"]):
                m = t.get("metrics") or {}
                seg = {x.get("name"): x.get("latency") for x in m.get("segmented_latency_ms") or []}
                rows.append({"at": (t.get("start") or {}).get("start_at", 0) / 1000, "type": (t.get("start") or {}).get("type"),
                             "end": (t.get("end") or {}).get("type"), "e2e": m.get("e2e_latency_ms"), **seg})
        except agora.AgoraError as e:
            log.info("turns for %s: %s", aid, e)
    rows.sort(key=lambda r: r["at"])
    keys = ("e2e", "algorithm_processing", "asr_ttlw", "llm_ttft", "llm_ftfs", "tts_ttfb", "transport")
    answered = [r for r in rows if r.get("llm_ttft") is not None]
    medians = {k: round(statistics.median([r[k] for r in answered if r.get(k) is not None]))
               for k in keys if any(r.get(k) is not None for r in answered)}
    tunnel = None
    s = get_settings()
    if s.public_base_url:
        import httpx
        times = []
        async with httpx.AsyncClient(timeout=5) as c:
            for _ in range(5):
                t0 = _t.time()
                try:
                    await c.get(s.public_base_url.rstrip("/") + "/llm/ping")
                    times.append(round((_t.time() - t0) * 1000))
                except httpx.HTTPError:
                    pass
        tunnel = {"ms": times, "median": statistics.median(times) if times else None}
    return {"turns": rows, "answered_medians": medians, "agents": len(ids), "tunnel": tunnel}


@router.get("/api/sessions/{sid}/keyframes")
async def session_keyframes(sid: str):
    """The screen memory: what the screen looked like at the moments that mattered (newest last)."""
    await _sess(sid)
    from . import keyframes
    return keyframes.listing(sid)


@router.get("/api/sessions/{sid}/keyframes/{kf_id}.jpg")
async def session_keyframe_jpg(sid: str, kf_id: str):
    await _sess(sid)
    if not kf_id.startswith(sid + "-"):
        raise HTTPException(404)
    from . import keyframes
    data = await keyframes.jpeg(kf_id)
    if not data:
        raise HTTPException(404)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/api/sessions/{sid}/guide")
async def session_guide(sid: str):
    """The guide this call follows (also one the AI worked out itself for this call)."""
    sess = await _sess(sid)
    g = await state.get_guide(sess)
    if not g:
        raise HTTPException(404)
    return g


@router.get("/api/sessions/{sid}/actions")
async def session_actions(sid: str):
    """What the customer did in this call (the AI's short-term memory) and what it's waiting for now."""
    await _sess(sid)
    e = expect.current(sid)
    return {"actions": actions.recent(sid, 40), "tabs": actions.tabs_line(sid),
            "expect": {"kind": e.kind, "value": e.value, "text": expect.describe(e), "source": e.source,
                       "ts": e.set_at} if e else None}


_hidden_said: dict[str, int] = {}


@router.post("/api/sessions/{sid}/frame")
async def frame(sid: str, file: UploadFile = File(...), captured_at: float = Form(0)):
    """captured_at: browser time (ms) when the frame was grabbed, to measure screen change -> AI knows."""
    await _sess(sid)
    data = await file.read()
    if len(data) > 6 * 1024 * 1024:
        raise HTTPException(413, "frame too large")
    prev = ocr._latest.get(sid)
    f = await ocr.store_frame(sid, data)
    f = dom.merge(sid, f, prev)              # the shared screen shows the extension's page: use its exact text
    f = await ocr.blur_more(sid, f)          # ...and blur the page's secrets the OCR missed, before anyone uses it
    ocr.put_latest(sid, f)
    ocr.keep_masked(sid, f)
    if f["changed"]:
        if f["hidden"] and f["hidden"] != _hidden_said.get(sid):
            where = f" ({f['keys_page']})" if f.get("keys_page") else ""
            await state.add_event(sid, "privacy",
                                  f"🔒 Hid {f['hidden']} secret(s) on screen{where} (blurred before anyone sees it)")
        _hidden_said[sid] = f["hidden"]
        await watcher.on_frame(sid, f)
    lat = latency.record(sid, captured_at)
    if f["changed"]:
        # hidden / keys_page: the meeting page shows the blurred frame small while it has secrets (masked.jpg)
        await hub.publish(sid, "frame", {"ts": f["ts"], "words": len(f["items"]), "latency_ms": lat,
                                         "hidden": f["hidden"], "keys_page": f.get("keys_page") or "",
                                         "latency": {**latency.summary(sid), "engine": f.get("engine")}})
    return {"changed": f["changed"], "words": len(f["items"]), "latency_ms": lat, "hidden": f["hidden"]}


@router.post("/api/sessions/{sid}/motion")
async def motion(sid: str, body: MotionIn):
    """Tiny 'the mouse moved / nothing changed' signal from the browser (no image)."""
    from . import observer
    observer.on_motion(sid, body.score)
    return {"ok": True}


@router.post("/api/sessions/{sid}/talk")
async def talking(sid: str, body: TalkIn):
    """Who is talking (Agora audio levels on the meeting page). The AI waits for quiet before volunteering a remark."""
    from . import talk
    talk.report(sid, body.who, body.talking, body.ms, body.quiet_ms, body.barge)
    if body.interrupt and body.who == "customer":
        from . import voice
        from ..ws import fire
        fire(voice.barge_in(sid, body.ms))
    return {"ok": True}


@router.get("/api/sessions/{sid}/talk")
async def talking_state(sid: str):
    from . import talk
    t = talk.get(sid)
    return {"known": t.known, "ai": t.ai, "customer": t.customer, "unheard": len(t.unheard)}


@router.get("/api/sessions/{sid}/latency")
async def frame_latency(sid: str):
    f = ocr._latest.get(sid) or {}
    return {**latency.summary(sid), "engine": f.get("engine")}


@router.get("/api/sessions/{sid}/frame.jpg")
async def frame_jpg(sid: str):
    f = await ocr.latest_frame(sid)
    if not f:
        raise HTTPException(404)
    return Response(f["jpeg"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/sessions/{sid}/masked.jpg")
async def masked_jpg(sid: str):
    """The latest frame that had secrets on it, as the AI got it (blurred). In memory only."""
    m = ocr.masked_frame(sid)
    if not m:
        raise HTTPException(404)
    return Response(m["jpeg"], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/sessions/{sid}/ocr")
async def frame_ocr(sid: str):
    f = await ocr.latest_frame(sid)
    return {"text": f["text"] if f else "", "items": f["items"] if f else []}


@router.get("/api/sessions/{sid}/highlight.jpg")
async def highlight_jpg(sid: str):
    doc = await get_db().highlights.find_one({"_id": sid})
    if not doc:
        raise HTTPException(404)
    return Response(bytes(doc["jpeg"]), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/sessions/{sid}/voice-sample/{key}")
async def voice_sample(sid: str, key: str):
    """A Murf voice sample the AI played in this call (WAV, kept in memory)."""
    from ..integrations import murf
    await _sess(sid)
    wav = murf.get_sample(key)
    if not wav:
        raise HTTPException(404)
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/api/sessions/{sid}/chat")
async def chat(sid: str, body: SayIn):
    """Typed chat with the same brain (dev testing + fallback if voice fails)."""
    await _sess(sid)
    watcher_started = False
    sess = await state.get_session(sid)
    if sess.get("kind") != "teach":
        try:
            watcher.start(sid)
            watcher_started = True
        except RuntimeError:
            pass
    out = []
    async for t in brain.respond(sid, [{"role": "user", "content": body.text}]):
        out.append(t)
    return {"reply": "".join(out), "watcher": watcher_started}


@router.post("/api/sessions/{sid}/say")
async def say(sid: str, body: SayIn):
    """The specialist types a line (the Chat box on their phone) and the AI says it in the call, in the customer's
    language. The AI leaves the call 7 s after a person joins, so then it comes back to say it (Rujal: "when I prompt
    for the AI to speak, it is not speaking"), and stays as the specialist's voice: it says what they type and
    answers nothing by itself (brain.respond) until they hand the call back."""
    sess = await _sess(sid)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Nothing to say")
    if sess.get("agent_id"):
        await state.add_event(sid, "human", f"The specialist made the AI say: {text[:120]}")
        await voice.say(sid, text, interrupt=True)
        return {"ok": True, "spoken": True}
    if not get_settings().public_base_url or not await _tunnel_ok():
        msg = "Voice is offline: Agora can't reach this server (the public tunnel is down), so the AI can't speak."
        await state.add_event(sid, "error", msg)
        raise HTTPException(503, msg)
    if sess.get("human_joined"):
        await state.update(sid, {"voice_only": True})
    line = await i18n.translate(text, sess.get("language"))
    await state.add_event(sid, "human", f"The specialist made the AI say: {text[:120]} (the AI re-joins the call to say it)")
    try:
        await language.start(sid, line)               # its first words in the call are the typed line
    except agora.AgoraError as e:
        await state.add_event(sid, "error", str(e)[:300])
        raise HTTPException(502, str(e)[:500])
    return {"ok": True, "spoken": True, "rejoined": True}


@router.post("/api/sessions/{sid}/point")
async def point(sid: str, body: PointIn):
    """Show the arrow: where the specialist tapped their screen (x, y), on the given text, or on the current step's
    button. Used by 'Test arrow' and the specialist."""
    sess = await _sess(sid)
    if body.x is not None and body.y is not None:
        return await spot.point_at(sid, body.x, body.y, body.id)
    target = body.target.strip()
    if not target:
        step = state.current_step(sess, await state.get_guide(sess))
        target = (step or {}).get("target_text") or "Settings"
    from ..llm.tools import point_at_core
    res = await point_at_core(sid, target, why="manual")
    return {"target": target, "circled": res.get("found", False),
            "pointer_connected": hub.count(sid, "extension") > 0}


@router.post("/api/sessions/{sid}/unpoint")
async def unpoint(sid: str):
    """The specialist takes the pointer off the customer's screen."""
    await _sess(sid)
    await spot.clear(sid)
    return {"ok": True}


@router.post("/api/sessions/{sid}/test-call")
async def test_call(sid: str):
    """Ring the specialist now (to check the phone setup) without changing the session."""
    await _sess(sid)
    return await escalation.phone_specialist(sid, "this is a test of the escalation phone call", test=True)


@router.post("/api/sessions/{sid}/human-joined")
async def human_joined(sid: str):
    await _sess(sid)
    await escalation.human_joined(sid)
    return {"ok": True}


@router.post("/api/sessions/{sid}/call-human")
async def call_human(sid: str):
    await _sess(sid)
    return await escalation.call_human(sid, "Customer pressed 'Talk to a person'")


@router.post("/api/sessions/{sid}/finish")
async def finish(sid: str):
    await _sess(sid)
    return {"report": await escalation.finish(sid, "Ended by the customer")}


@router.get("/api/sessions/{sid}/report")
async def report(sid: str):
    doc = await get_db().reports.find_one({"_id": sid})
    if not doc:
        raise HTTPException(404, "no report yet")
    return {"markdown": doc["markdown"]}


@router.get("/api/expert/{qid}")
async def expert_q(qid: str):
    q = await get_db().expert_questions.find_one({"_id": qid})
    if not q:
        raise HTTPException(404)
    sess = await state.get_session(q["session_id"])
    return {"question": q["question"], "topic": q["topic"], "status": q["status"], "answer": q.get("answer"),
            "customer": sess["customer_name"] if sess else "", "transcript": (sess or {}).get("transcript", [])[-8:]}


@router.post("/api/expert/{qid}/answer")
async def expert_answer(qid: str, body: AnswerIn):
    ok = await escalation.answer_question(qid, body.answer.strip(), by="web")
    if not ok:
        raise HTTPException(409, "question already answered or timed out")
    return {"ok": True}


@router.websocket("/ws/sessions/{sid}")
async def ws(sid: str, websocket: WebSocket, client: str = "page", key: str = ""):
    """client=page (meet/agent pages) or client=extension (the pointer extension)."""
    from ..publicaccess import allowed_async
    if not await allowed_async(websocket.headers, websocket.url.path, key, websocket.query_params.get("auth")):
        await websocket.close(code=4403)
        return
    kind = "extension" if client == "extension" else "page"
    await hub.connect(sid, websocket, kind)
    sess = await state.get_session(sid)
    if sess:
        await hub.send_to(websocket, "state", state.public(sess))
    await hub.send_to(websocket, "pointer", {"connected": hub.count(sid, "extension") > 0})
    try:
        while True:
            raw = await websocket.receive_text()   # pages: keep-alive pings; extension: pings + click events
            if kind == "extension" and raw.startswith("{"):
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                t = msg.get("type")
                if t == "act" and isinstance(msg.get("kind"), str):
                    fire(_on_act(sid, msg))                     # extension 0.8: every click, typing, choice, popup
                elif t == "tab" and isinstance(msg.get("kind"), str):
                    fire(_on_tab(sid, sess, msg))               # tab opened / closed / switched / new address
                elif t == "tabs" and isinstance(msg.get("tabs"), list):
                    actions.on_tabs(sid, msg["tabs"])           # the open tabs, after every change
                elif t == "spot_drawn":
                    fire(spot.on_drawn(sid, msg))               # the specialist's tap is on their screen now
                elif t == "clicked" and isinstance(msg.get("target"), str):
                    fire(_on_pointed_click(sid, msg["target"][:200]))
                elif t == "customer_click" and isinstance(msg.get("label"), str):     # extension 0.7.x
                    fire(pinpoint.on_customer_click(sid, msg["label"][:200], bool(msg.get("nav"))))
                elif t == "dom" and isinstance(msg.get("snap"), dict):
                    if str(msg["snap"].get("url") or "").startswith("about:"):
                        continue                                # the floating call box: never "their screen"
                    fire(_snapshot(sid, msg["snap"]))
                    if sess and isinstance(msg["snap"].get("url"), str) and _in_front(sid, msg["snap"]["url"]):
                        from . import apps   # which app's tab just came to the front: ~0.2 s after the switch
                        fire(apps.on_url(sid, sess["pack_id"], msg["snap"]["url"]))
                        from . import walk
                        fire(walk.on_page(sid, msg["snap"]["url"]))
                        fire(expect.on_event(sid, {"type": "url", "active": True,
                                                   "tab": {"url": msg["snap"]["url"], "title": msg["snap"].get("title", "")}}))
                elif msg.get("type") == "recorded" and isinstance(msg.get("action"), dict):
                    fire(recorder.on_action(sid, msg["action"]))
    except Exception:  # disconnect (any flavour)
        pass
    finally:
        await hub.disconnect(sid, websocket)


async def _snapshot(sid: str, snap: dict) -> None:
    await dom.on_snapshot(sid, snap)
    from . import walk
    await walk.on_snapshot(sid)                 # a step waiting on something the page itself has to show


def _in_front(sid: str, url: str) -> bool:
    """Is this page snapshot from the tab they're looking at? Every window's active tab can send one (a second Chrome
    window with Agora open behind the meeting): only the focused window's tab counts. (Tab events cover a race.)"""
    tab = actions.active_tab(sid)
    if not actions.tabs_known(sid) or not tab:
        return True
    return (tab.get("url") or "").split("#")[0] == url.split("#")[0]


async def _on_pointed_click(sid: str, target: str) -> None:
    """They clicked the very thing we drew the pointer on."""
    await actions.record(sid, "click", f"clicked '{target}' (the button we pointed at)", {"label": target})
    from . import walk
    if await walk.on_click(sid, target, True, pointed=True):
        return                                   # a step's single actions: right, ahead or wrong, said at once
    if await expect.on_event(sid, {"type": "click", "label": target, "nav": True}):
        return                                   # the AI's own instruction: expect.py reacts
    await pinpoint.on_click(sid, target)


async def _on_act(sid: str, msg: dict) -> None:
    ev = await actions.on_act(sid, msg)
    if not ev:
        return
    if ev["type"] == "click" and msg.get("by") == "specialist":
        return          # what the specialist circled: in the timeline, but theirs to judge (never the AI's "No, not that")
    from . import walk
    if ev["type"] == "click":
        if await walk.on_click(sid, ev["label"], ev["nav"], ev.get("role", ""), pointed=bool(msg.get("pointed"))):
            return                               # a step's single actions: right, ahead or wrong, said at once
        if msg.get("pointed") and isinstance(msg.get("target"), str):
            if await expect.on_event(sid, {"type": "click", "label": msg["target"][:200], "nav": True}):
                return
            await pinpoint.on_click(sid, msg["target"][:200])
            return
        if await expect.on_event(sid, ev):
            return
        if await expect.on_wrong_click(sid, ev):
            return
        await pinpoint.on_customer_click(sid, ev["label"], ev["nav"])
        return
    if ev["type"] == "hover_target":
        await pinpoint.on_hover(sid, ev["label"])
        return
    if ev["type"] == "busy":
        return                                       # hand on the mouse: the AI watches quietly
    if ev["type"] == "idle":
        await expect.on_pause(sid, ev.get("busy_ms", 0))   # hand off: check whether it's done, say what's next
        return
    if ev["type"] == "dialog_open":
        await expect.on_dialog(sid, ev.get("title", ""), ev.get("labels") or [])
        return
    if ev["type"] == "dialog_closed":
        from . import keyframes
        await keyframes.capture(sid, "popup closed")
    if ev["type"] == "typed" and await walk.on_typed(sid, ev.get("field", ""), ev.get("value", "")):
        return
    await expect.on_event(sid, ev)


async def _on_tab(sid: str, sess: dict | None, msg: dict) -> None:
    ev = await actions.on_tab(sid, msg)
    if not ev:
        return
    await expect.on_event(sid, ev)
    tab = ev.get("tab") or {}
    if ev["type"] in ("tab_active", "url") and ev.get("active", True):
        fire(expect.new_tab(sid, tab))          # a blank new tab while a site is awaited: "Now type murf.ai ..."
    if sess and ev["type"] in ("tab_active", "url") and ev.get("active", True) and tab.get("url"):
        from . import walk   # the tab or page a step's action asked for: react and say the next one
        await walk.on_page(sid, tab["url"])
        from . import apps   # tab events carry the address at once: the fastest "you're on Murf" there is
        await apps.on_url(sid, sess["pack_id"], tab["url"])


# ---------------- On-call: the free "app call" to the specialist (rings their On-call page) ----------------

@router.websocket("/ws/oncall/{pack_id}")
async def oncall_ws(pack_id: str, websocket: WebSocket, key: str = "", name: str = ""):
    from ..publicaccess import allowed
    if not allowed(websocket.headers, websocket.url.path, key):
        await websocket.close(code=4403)
        return
    channel = f"oncall:{pack_id}"
    await hub.connect(channel, websocket, "oncall")
    pack = await get_db().packs.find_one({"_id": pack_id}) or {}
    await hub.send_to(websocket, "hello", {"product": pack.get("name", pack_id), "devices": hub.count(channel, "oncall")})
    try:
        while True:
            await websocket.receive_text()   # keep-alive pings
    except Exception:
        pass
    finally:
        await hub.disconnect(channel, websocket)


@router.post("/api/oncall/{sid}/accept")
async def oncall_accept(sid: str):
    await _sess(sid)
    await escalation.oncall_accepted(sid)
    return {"ok": True, "agent_url": f"/agent/{sid}?autojoin=1"}


@router.post("/api/oncall/{sid}/decline")
async def oncall_decline(sid: str):
    await _sess(sid)
    await escalation.specialist_cannot_join(sid, "declined on the On-call page")
    await hub.publish(f"oncall:{(await state.get_session(sid))['pack_id']}", "cancel", {"sid": sid})
    return {"ok": True}


@router.get("/api/oncall/qr.png")
async def oncall_qr(pack_id: str = "invoiceflow"):
    """The On-call link as a QR code: the specialist scans it with their phone to take calls over."""
    import io
    import qrcode
    from fastapi.responses import Response
    img = qrcode.make((await oncall_link(pack_id))["url"], box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/oncall/link")
async def oncall_link(pack_id: str = "invoiceflow"):
    """The link to open on the specialist's phone (local only: it contains the team key)."""
    s = get_settings()
    base = s.frontend_public_url or s.frontend_base_url
    return {"url": f"{base.rstrip('/')}/oncall?pack={pack_id}&key={s.team_key}", "public": bool(s.frontend_public_url),
            "devices": hub.count(f"oncall:{pack_id}", "oncall")}
