"""Apple Vision OCR through the long-running Swift helper (backend/bin/macocr, built by scripts/build_macocr.sh).

~140 ms per 1280x800 screen with exact words, versus ~400 ms and glued words for RapidOCR (measured 2026-11-19 on
InvoiceFlow screenshots). macOS only; returns None whenever it can't help, and the caller falls back to RapidOCR.
"""
import asyncio
import json
import logging
import struct
import sys
from pathlib import Path

from ..config import get_settings

log = logging.getLogger("macocr")
BINARY = Path(__file__).resolve().parents[2] / "bin" / "macocr"
TIMEOUT_S = 5


class _Helper:
    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock: asyncio.Lock | None = None
        self.failures = 0

    def usable(self) -> bool:
        engine = get_settings().ocr_engine
        return engine in ("auto", "apple") and sys.platform == "darwin" and BINARY.exists() and self.failures < 5

    async def _ensure(self) -> None:
        loop = asyncio.get_running_loop()
        if self.loop is not loop:                 # a new event loop (tests, reload): the old pipes are unusable
            self.proc, self.loop, self.lock = None, loop, asyncio.Lock()
        if self.proc is None or self.proc.returncode is not None:
            self.proc = await asyncio.create_subprocess_exec(
                str(BINARY), get_settings().ocr_languages, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)

    async def recognize(self, image: bytes) -> list[dict] | None:
        if not self.usable():
            return None
        try:
            await self._ensure()
            async with self.lock:
                self.proc.stdin.write(struct.pack(">I", len(image)) + image)
                await self.proc.stdin.drain()
                line = await asyncio.wait_for(self.proc.stdout.readline(), TIMEOUT_S)
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(data["error"])
            self.failures = 0
            return [{"text": it["text"], "score": round(float(it["score"]), 3), "box": it["box"]}
                    for it in data.get("items", []) if it.get("text", "").strip()]
        except Exception as e:
            self.failures += 1
            log.warning("Apple Vision OCR failed (%s), falling back to RapidOCR", e)
            if self.proc and self.proc.returncode is None:
                self.proc.kill()
            self.proc = None
            return None


helper = _Helper()
