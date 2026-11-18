"""How long from 'the screen changed' (browser grab time) to 'the AI knows' (OCR + checks done)."""
import statistics
import time
from collections import defaultdict, deque

_lat: dict[str, deque] = defaultdict(lambda: deque(maxlen=200))


def record(sid: str, captured_at_ms: float) -> int | None:
    if not captured_at_ms:
        return None
    ms = int(time.time() * 1000 - captured_at_ms)
    if not 0 <= ms < 60_000:          # clock skew between browser and server: ignore
        return None
    _lat[sid].append(ms)
    return ms


def summary(sid: str) -> dict:
    xs = sorted(_lat.get(sid, []))
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "median_ms": int(statistics.median(xs)), "p90_ms": xs[int(0.9 * (len(xs) - 1))],
            "last_ms": _lat[sid][-1]}
