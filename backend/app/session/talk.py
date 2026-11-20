"""Who is talking right now, from the meeting page (Agora audio levels of the AI's track and the customer's mic).

Used so the AI never talks over anyone (observer remarks wait until both are quiet), and to notice when the
customer talks but speech recognition returns nothing (wrong language, bad mic) -> the AI does something about it.
Without the page's signals (typed chat, tests) we fall back to an estimate of how long the AI's last line takes.
"""
import time
from dataclasses import dataclass, field

AFTER_SPEECH_S = 1.5          # quiet gap after anyone stops talking before the AI volunteers a remark
MIN_UTTERANCE_MS = 700        # shorter sounds (a cough, "hm") don't count as an utterance
PAGE_HANGOVER_S = 0.7         # the page reports "stopped" after 700 ms of quiet (older pages don't send quiet_ms)


@dataclass
class Talk:
    known: bool = False
    ai: bool = False
    customer: bool = False
    ai_end: float = 0.0
    customer_end: float = 0.0
    customer_ms: int = 0          # how long the customer's last sound lasted
    customer_start: float = 0.0   # when the customer's current sound began
    ai_start: float = 0.0
    barge_at: float = 0.0         # the customer started talking over the AI (the page turned the AI down)
    heard_at: float = 0.0         # last time a customer line was recognised
    background_at: float = 0.0    # ...and when such a line came without any voice on the customer's mic (a TV?)
    unheard: list[float] = field(default_factory=list)   # end times of utterances nobody recognised
    cut_at: float = 0.0           # we stopped the AI on purpose (the customer did what it was explaining): don't resume
    clip_until: float = 0.0       # the meeting page is playing one of the AI's prepared lines until then (clips.py)


_t: dict[str, Talk] = {}


def get(sid: str) -> Talk:
    if sid not in _t:
        _t[sid] = Talk()
    return _t[sid]


def report(sid: str, who: str, talking: bool, ms: int = 0, quiet_ms: int | None = None, barge: bool = False) -> None:
    t = get(sid)
    t.known = True
    now = time.time()
    if who == "ai":
        t.ai = talking
        if talking:
            t.ai_start = now
        else:
            t.ai_end = now
            if ms > 0:            # did a noise cut it off mid-sentence? (it carries on if so)
                from . import resume  # local import: avoid cycle
                stopped = now - (quiet_ms / 1000 if quiet_ms is not None else PAGE_HANGOVER_S)
                resume.ai_stopped(sid, stopped - ms / 1000, stopped)
    elif who == "customer":
        if talking and not t.customer:
            t.customer_start = now
        t.customer = talking
        if talking and barge:
            t.barge_at = now
        if not talking:
            t.customer_end = now
            t.customer_ms = ms
            if ms >= MIN_UTTERANCE_MS:
                t.unheard.append(now)


def heard(sid: str) -> None:
    """A customer line was recognised: their speech is getting through."""
    t = get(sid)
    t.unheard.clear()
    t.heard_at = time.time()


def spoke_recently(sid: str, window: float = 8.0, min_ms: int = 300) -> bool:
    """Did the customer's mic show speech lately? A recognised line without it is probably a TV or someone else in the
    room that Agora's speaker lock let through. True when we can't tell (no meeting page: phone, typed chat)."""
    t = get(sid)
    if not t.known or t.customer:
        return True
    return t.customer_end > time.time() - window and t.customer_ms >= min_ms


def estimate_ai_end(transcript: list[dict]) -> float:
    """When the AI's last line probably finishes playing (TTS ~13 characters a second, plus a little)."""
    for line in reversed(transcript or []):
        if line["role"] == "ai":
            return line["ts"] + 0.6 + len(line["text"]) / 13
    return 0.0


def ai_busy(sid: str, transcript: list[dict]) -> bool:
    """Is the AI saying something right now, or about to (a line was just sent and its audio hasn't started yet)?"""
    t = get(sid)
    now = time.time()
    if now < t.clip_until:
        return True
    if not t.known:
        return now < estimate_ai_end(transcript)
    last_ai = next((line["ts"] for line in reversed(transcript or []) if line["role"] == "ai"), 0.0)
    return t.ai or now - last_ai < 1.5


def quiet(sid: str, transcript: list[dict], gap: float = AFTER_SPEECH_S) -> bool:
    """True when nobody is talking and nobody just stopped."""
    now = time.time()
    t = get(sid)
    if t.ai or t.customer or now < t.clip_until + gap:
        return False
    if t.known and now - max(t.ai_end, t.customer_end) < gap:
        return False
    return now >= estimate_ai_end(transcript) + (0 if t.known else gap)


STUCK_S = 30.0               # "talking" non-stop this long is a sound in the room (a fan, a mic level), not a person


def stuck(sid: str) -> bool:
    """The page has said "talking" for STUCK_S without a single pause: not speech (seen live, teach call 8e80fbeb: the
    expert's mic never dropped below the page's threshold, so the AI waited for them to finish, forever)."""
    t = get(sid)
    return t.customer and t.customer_start > 0 and time.time() - t.customer_start > STUCK_S
