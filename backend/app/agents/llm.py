"""Claude helpers shared by the background agents (learn-by-watching, reflection, translation)."""
import asyncio
import base64
import io
import logging
from typing import TypeVar

import anthropic
from PIL import Image
from pydantic import BaseModel

from ..config import get_settings
from ..db import get_db

log = logging.getLogger("agents.llm")
T = TypeVar("T", bound=BaseModel)
_client: anthropic.AsyncAnthropic | None = None


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, max_retries=2, timeout=90.0)
    return _client


def enabled() -> bool:
    return bool(get_settings().anthropic_api_key)


def image_block(jpeg: bytes, max_w: int = 1024) -> dict:
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    if img.width > max_w:
        img = img.resize((max_w, int(img.height * max_w / img.width)))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=70)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(out.getvalue()).decode()}}


async def image_block_async(jpeg: bytes) -> dict:
    return await asyncio.to_thread(image_block, jpeg)


class AgentError(RuntimeError):
    pass


async def ask(model_cls: type[T], system: str, content: list | str, run: dict | None = None,
              effort: str = "medium", max_tokens: int = 8000) -> T:
    """One structured call: Claude must return an instance of model_cls (validated by the SDK)."""
    if not enabled():
        raise AgentError("No ANTHROPIC_API_KEY: the agents need Claude.")
    msg = await client().messages.parse(
        model=get_settings().claude_model, max_tokens=max_tokens, system=system,
        messages=[{"role": "user", "content": content}], output_format=model_cls,
        output_config={"effort": effort})
    if run is not None:
        u = msg.usage
        await get_db().agent_runs.update_one({"_id": run["_id"]}, {"$inc": {
            "usage.calls": 1, "usage.input_tokens": u.input_tokens or 0, "usage.output_tokens": u.output_tokens or 0}})
    if msg.stop_reason == "refusal":
        raise AgentError("Claude declined this request.")
    if msg.stop_reason == "max_tokens" or msg.parsed_output is None:
        raise AgentError(f"Claude's answer was incomplete ({msg.stop_reason}).")
    return msg.parsed_output
