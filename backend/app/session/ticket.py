"""The customer's ticket (or email), read when the meeting is made, so the call can start the way a person would:

  "Hi Priya, I'm Agora Console's AI support engineer. We got your ticket: your Hindi bot doesn't understand Hindi and
   speaks with an American accent. Is that the problem?"

Done once, before the call (a few seconds of Claude while the link is created), so the greeting costs no time in the
call. It also picks the guide for the problem, so the AI knows the fix from its first word. Without Claude: the
ticket's first sentence and a keyword match.
"""
import logging
import re

from ..db import get_db

log = logging.getLogger("ticket")

_GREETING = re.compile(r"^\s*(hi|hello|hey|dear|namaste|team|support)\b[^\n]*\n", re.I)
_SIGNOFF = re.compile(r"\n\s*(thanks|thank you|regards|best|cheers|dhanyavad|shukriya)\b.*$", re.I | re.S)
_SUBJECT = re.compile(r"^\s*subject\s*:\s*", re.I | re.M)


def _plain(text: str) -> str:
    t = _SUBJECT.sub("", text or "")
    t = _SIGNOFF.sub("", t)
    t = _GREETING.sub("", t)
    return re.sub(r"\s+", " ", t).strip()


def _first_sentences(text: str, n: int = 2, limit: int = 220) -> str:
    parts = re.split(r"(?<=[.!?।])\s+", _plain(text))
    out = " ".join(p for p in parts[:n] if p).strip()
    return (out[: limit - 1] + "…") if len(out) > limit else out


def _keyword_guide(guides: list[dict], text: str) -> str | None:
    words = set(re.findall(r"[a-z]{3,}", (text or "").lower()))
    best, score = None, 0
    for g in guides:
        kw = set(re.findall(r"[a-z]{3,}", f"{g.get('keywords', '')} {g.get('title', '')}".lower()))
        n = len(words & kw)
        if n > score:
            best, score = g["_id"], n
    return best if score >= 2 else None


async def prepare(pack: dict, text: str, customer_name: str = "") -> dict:
    """{"summary": two short sentences to the customer, "guide_id": the guide that fixes it or None}."""
    guides = await get_db().guides.find({"pack_id": pack["_id"], "generated": {"$ne": True}}).to_list(80)
    from ..agents.llm import AgentError, ask, enabled
    if enabled():
        from pydantic import BaseModel

        class Read(BaseModel):
            summary: str
            guide_id: str

        listing = "\n".join(f"- {g['_id']}: [{g['type']}] {g['title']} (keywords: {g.get('keywords', '')})"
                            for g in guides)
        system = ("You prepare a support engineer for a live voice call. Read the customer's ticket. summary: ONLY "
                  "their problem, as they described it, in plain spoken words said TO them (\"your invoices aren't "
                  "reaching your customers\"): one sentence, two at most, under 30 words. No greeting, no names, no "
                  "fix, no promise or next step (\"let's fix...\"), no jargon they didn't use. guide_id: the guide "
                  "below that fixes this problem, or \"\" if none fits.")
        try:
            r = await ask(Read, system, f"Product: {pack.get('name', '')}\nGuides:\n{listing}\n\nTicket from "
                                        f"{customer_name or 'the customer'}:\n<ticket>{text[:4000]}</ticket>",
                          effort="low", max_tokens=2000)
            gid = r.guide_id.strip() if r.guide_id.strip() in {g["_id"] for g in guides} else None
            summary = re.sub(r"\s+", " ", r.summary).strip()
            if summary:
                return {"summary": summary[:300], "guide_id": gid}
        except (AgentError, Exception) as e:  # never block making the meeting over this
            log.warning("ticket read by Claude failed: %s", e)
    return {"summary": _first_sentences(text), "guide_id": _keyword_guide(guides, text)}
