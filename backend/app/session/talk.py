"""Who is talking right now, from the meeting page (Agora audio levels of the AI's track and the customer's mic).

Used so the AI never talks over anyone (observer remarks wait until both are quiet), and to notice when the
customer talks but speech recognition returns nothing (wrong language, bad mic) -> the AI does something about it.
Without the page's signals (typed chat, tests) we fall back to an estimate of how long the AI's last line takes.
"""
import time
from dataclasses import dataclass, field

AFTER_SPEECH_S = 1.5          # quiet gap after anyone stops talking before the AI volunteers a remark
MIN_UTTERANCE_MS = 700        # shorter sounds (a cough, "hm") don't count as an utterance


@dataclass
class Talk:
    known: bool = False
    ai: bool = False
    customer: bool = False
    ai_end: float = 0.0
    customer_end: float = 0.0
    unheard: list[float] = field(default_factory=list)   # end times of utterances nobody recognised


_t: dict[str, Talk] = {}


def get(sid: str) -> Talk:
    if sid not in _t:
        _t[sid] = Talk()
    return _t[sid]


def report(sid: str, who: str, talking: bool, ms: int = 0) -> None:
    t = get(sid)
    t.known = True
    now = time.time()
    if who == "ai":
        t.ai = talking
        if not talking:
            t.ai_end = now
    elif who == "customer":
        t.customer = talking
        if not talking:
            t.customer_end = now
            if ms >= MIN_UTTERANCE_MS:
                t.unheard.append(now)


def heard(sid: str) -> None:
    """A customer line was recognised: their speech is getting through."""
    get(sid).unheard.clear()


def estimate_ai_end(transcript: list[dict]) -> float:
    """When the AI's last line probably finishes playing (TTS ~13 characters a second, plus a little)."""
    for line in reversed(transcript or []):
        if line["role"] == "ai":
            return line["ts"] + 0.6 + len(line["text"]) / 13
    return 0.0


def quiet(sid: str, transcript: list[dict], gap: float = AFTER_SPEECH_S) -> bool:
    """True when nobody is talking and nobody just stopped."""
    now = time.time()
    t = get(sid)
    if t.ai or t.customer:
        return False
    if t.known and now - max(t.ai_end, t.customer_end) < gap:
        return False
    return now >= estimate_ai_end(transcript) + (0 if t.known else gap)
