"""Live updates to the browser pages (meet, agent) and the pointer extension over WebSocket."""
import asyncio
import json
from collections import defaultdict

from fastapi import WebSocket


class Hub:
    def __init__(self) -> None:
        self._subs: dict[str, dict[WebSocket, str]] = defaultdict(dict)   # session -> {socket: client kind}

    async def connect(self, session_id: str, ws: WebSocket, client: str = "page") -> None:
        await ws.accept()
        self._subs[session_id][ws] = client
        if client == "extension":
            await self.publish(session_id, "pointer", {"connected": True})

    async def disconnect(self, session_id: str, ws: WebSocket) -> None:
        client = self._subs[session_id].pop(ws, None)
        if client == "extension":
            await self.publish(session_id, "pointer", {"connected": self.count(session_id, "extension") > 0})

    def count(self, session_id: str, client: str) -> int:
        return sum(1 for c in self._subs.get(session_id, {}).values() if c == client)

    async def send_to(self, ws: WebSocket, event: str, data: dict) -> None:
        try:
            await ws.send_text(json.dumps({"event": event, "data": data}, default=str))
        except Exception:
            pass

    async def publish(self, session_id: str, event: str, data: dict) -> None:
        msg = json.dumps({"event": event, "data": data}, default=str)
        dead = []
        for ws in list(self._subs.get(session_id, {})):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._subs[session_id].pop(ws, None)


hub = Hub()


def fire(coro) -> None:
    """Schedule a coroutine without awaiting it (background work)."""
    try:
        asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        pass
