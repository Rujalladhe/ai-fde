"""Live updates to the browser pages (meet, agent) over WebSocket."""
import asyncio
import json
from collections import defaultdict

from fastapi import WebSocket


class Hub:
    def __init__(self) -> None:
        self._subs: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._subs[session_id].add(ws)

    def disconnect(self, session_id: str, ws: WebSocket) -> None:
        self._subs[session_id].discard(ws)

    async def publish(self, session_id: str, event: str, data: dict) -> None:
        msg = json.dumps({"event": event, "data": data}, default=str)
        dead = []
        for ws in list(self._subs.get(session_id, ())):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._subs[session_id].discard(ws)


hub = Hub()


def fire(coro) -> None:
    """Schedule a coroutine without awaiting it (background work)."""
    try:
        asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        pass
