"""A real-looking face for the AI: a Protoface realtime avatar joins the Agora call and speaks the AI's words, lip-synced.

How: Agora's own avatar support. The join request carries `avatar: {vendor: "generic", params: {...}}`, the same thing
Agora's agents SDK sends for Protoface (protoface-quickstart-agora, checked 2026-11-19). Agora sends the AI's speech
(Murf) to Protoface, and Protoface publishes the face (video) and voice in our channel as its own user, AVATAR_UID.
No LiveKit; the meeting page only has to show that video.

Credits: 6 a minute ($0.06). Free plan: one session at a time, at most 2 minutes each (docs.protoface.com/reference/
quotas). Before each join we ask Protoface whether a session can start. If not (no credits, one already running,
Protoface unreachable), the AI joins voice-only, so the call never breaks because of the face.
"""
import logging

import httpx

from ..config import get_settings
from .token import AVATAR_UID, build_token

log = logging.getLogger("avatar")
CREDITS_PER_MINUTE = 6


def enabled() -> bool:
    s = get_settings()
    return bool(s.protoface_api_key and s.avatar_enabled)


async def quota() -> dict | None:
    """Protoface GET /v1/billing/quota: balance_credits, can_start_session, plan_key... None if it can't be reached."""
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=4) as c:
            r = await c.get(f"{s.protoface_api_url.rstrip('/')}/v1/billing/quota",
                            headers={"Authorization": f"Bearer {s.protoface_api_key}"})
        if r.status_code != 200:
            log.warning("protoface quota %s: %s", r.status_code, r.text[:200])
            return None
        return r.json()
    except httpx.HTTPError as e:
        log.warning("protoface quota failed: %s", e)
        return None


def params(channel: str) -> dict:
    s = get_settings()
    return {
        "enable": True,
        "vendor": "generic",
        "params": {
            "api_key": s.protoface_api_key,
            "api_base_url": f"{s.protoface_api_url.rstrip('/')}/v1/agora",
            "avatar_id": s.protoface_avatar_id,
            "agora_uid": str(AVATAR_UID),
            "agora_appid": s.agora_app_id,
            "agora_channel": channel,
            "agora_token": build_token(channel, AVATAR_UID),
        },
    }


async def join_config(session_id: str, channel: str) -> dict:
    """{"avatar": ...} to add to the join request's properties, or {} for a voice-only AI (and a note in the session)."""
    if not enabled():
        return {}
    from ..session import state  # local import: session imports agora
    sess = (await state.get_session(session_id)) or {}
    if sess.get("face_off") or sess.get("kind") == "teach":
        return {}         # switched off in the lobby, its session ended in this call, or an expert recording a demo
    q = await quota()
    if q is None:
        await state.add_event(session_id, "agent", "Face off this time: Protoface didn't answer, the AI joins voice-only")
        return {}
    left = q.get("balance_credits")
    if not q.get("can_start_session"):
        why = "no credits left" if left is not None and left < CREDITS_PER_MINUTE else "another face session is running"
        await state.add_event(session_id, "agent", f"Face off this time ({why}, {left} credits): the AI joins voice-only")
        return {}
    plan = q.get("plan_key") or ""
    limit = " (Free plan: 2 minutes, then voice-only)" if plan.lower().startswith("free") else ""
    await state.add_event(session_id, "agent",
                          f"Face on: {get_settings().protoface_avatar_id} joins the call ({left} credits, "
                          f"{CREDITS_PER_MINUTE}/min){limit}")
    return {"avatar": params(channel)}


async def summary() -> dict:
    """For the meeting lobby's face switch: is a face available, and how many minutes of credits are left."""
    if not enabled():
        return {"available": False}
    q = await quota()
    if q is None:
        return {"available": True, "reachable": False, "can_start": False}
    left = int(q.get("balance_credits") or 0)
    return {"available": True, "reachable": True, "can_start": bool(q.get("can_start_session")), "credits": left,
            "minutes": left // CREDITS_PER_MINUTE, "plan": q.get("plan_key") or "",
            "avatar_id": get_settings().protoface_avatar_id}


async def note(session_id: str, text: str) -> None:
    from ..session import state
    await state.add_event(session_id, "agent", text)


_rejoining: set[str] = set()


async def face_ended(session_id: str) -> dict:
    """The meeting page saw the face leave while the AI was still in the call and no plain voice came through
    (Protoface ended its session: the Free plan's 2 minutes, or credits ran out). The AI re-joins voice-only and
    carries on from the same step, so the customer is never left with silence."""
    from ..session import language, state
    from . import agent as agora
    sess = await state.get_session(session_id)
    if session_id in _rejoining:
        return {"ok": True, "skipped": True}
    _rejoining.add(session_id)       # before any await: the face leaving sends several notices at once (seen live: 4)
    try:
        if (not sess or not sess.get("agent_id") or sess.get("face_off") or sess.get("mode") in ("handoff", "done")):
            return {"ok": True, "skipped": True}         # the call ended or a human took over: the face left with the AI
        try:
            status = (await agora.query(sess["agent_id"], sess["channel"])).get("status", "")
        except agora.AgoraError:
            status = ""
        if status and status not in ("RUNNING", "STARTING", "IDLE", "RECOVERING"):
            return {"ok": True, "skipped": True, "agent": status}
        await state.update(session_id, {"face_off": True})
        await state.add_event(session_id, "agent", "The face's session ended: the AI carries on voice-only")
        try:
            await agora.stop_agent(sess["agent_id"], sess["channel"])
        except agora.AgoraError as e:
            log.warning("leave after the face ended failed: %s", e)
        await state.update(session_id, {"agent_id": None})
        sess = await state.get_session(session_id)
        step = state.current_step(sess, await state.get_guide(sess))
        line = "Sorry, my video dropped, but I'm still here. " + (
            f"Let's continue: {step['instruction']}" if step and sess.get("mode") == "guiding" else "Where were we?")
        from .. import i18n
        await language.start(session_id, await i18n.translate(line, sess.get("language")))
        return {"ok": True}
    except agora.AgoraError as e:
        await state.add_event(session_id, "error", f"Re-joining without the face failed: {str(e)[:200]}")
        return {"ok": False, "error": str(e)[:200]}
    finally:
        _rejoining.discard(session_id)
