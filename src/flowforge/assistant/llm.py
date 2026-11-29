"""Talk to the local model (Ollama). Nothing is sent outside this machine."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from flowforge.core.config import settings


class Unavailable(Exception):
    pass


def enabled() -> bool:
    return settings.assistant.lower() not in ("off", "false", "0", "no")


async def available() -> bool:
    if not enabled():
        return False
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(f"{settings.assistant_url.rstrip('/')}/api/tags")
            names = {m.get("name") for m in r.json().get("models", [])}
            return r.status_code == 200 and settings.assistant_model in names
    except (httpx.HTTPError, ValueError):
        return False


async def stream_chat(messages: list[dict[str, str]]) -> AsyncIterator[str]:
    """Yield the answer as it is written."""
    if not enabled():
        raise Unavailable("Krov AI is switched off on this server.")
    body: dict[str, Any] = {
        "model": settings.assistant_model,
        "messages": messages,
        "stream": True,
        # Short, factual answers; keep the model loaded between questions.
        "options": {"temperature": 0.2, "num_predict": 350, "num_ctx": 4096},
        "keep_alive": "30m",
    }
    timeout = httpx.Timeout(connect=5, read=180, write=30, pool=30)
    try:
        async with (
            httpx.AsyncClient(timeout=timeout) as client,
            client.stream("POST", f"{settings.assistant_url.rstrip('/')}/api/chat", json=body) as r,
        ):
            if r.status_code != 200:
                detail = (await r.aread()).decode(errors="replace")[:200]
                raise Unavailable(f"The AI model answered {r.status_code}: {detail}")
            async for line in r.aiter_lines():
                if not line.strip():
                    continue
                chunk = json.loads(line)
                text = chunk.get("message", {}).get("content", "")
                if text:
                    yield text
                if chunk.get("done"):
                    break
    except httpx.ConnectError as exc:
        raise Unavailable("The AI model on this server isn't running (start Ollama).") from exc
    except httpx.TimeoutException as exc:
        raise Unavailable("The AI model took too long to answer. Please try again.") from exc
