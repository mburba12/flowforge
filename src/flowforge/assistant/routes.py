"""Krov AI in the app: answers questions about Krov WorkAgent and the person's own data.

A navigator only: it reads (with the person's own permissions) and explains, and never
changes anything. The model runs on this server; questions and data are not sent out and
conversations are not stored.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from flowforge.billing import plans
from flowforge.core.config import settings
from flowforge.core.security import Principal, current_principal

from . import facts, knowledge, llm

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])
P = Annotated[Principal, Depends(current_principal)]

NAME = "Krov AI"
SYSTEM = f"""You are {NAME}, the assistant inside Krov WorkAgent, a business management app.
Rules:
- Answer only about Krov WorkAgent and this company's data. For anything else, say briefly that you can only help with Krov WorkAgent.
- Use only the GUIDE and DATA below. Never invent figures, names or features. If the answer is not there, say so and point to the screen where they can see it.
- You are a navigator: you cannot make changes. Explain the steps and give the screen as a markdown link, e.g. [Bank accounts](/modules/banking).
- The DATA belongs to the person asking; it is private to them. Quote figures exactly as given.
- Be brief: at most about 120 words, plain language, short steps when explaining how to do something."""


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatIn(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=12)


_recent: dict[str, deque[float]] = defaultdict(deque)
_busy: set[str] = set()
# The local model answers one question at a time; others wait their turn.
_model_lock = asyncio.Semaphore(1)


def _rate_limited(user: str) -> bool:
    now = time.monotonic()
    q = _recent[user]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= settings.assistant_hourly_limit:
        return True
    q.append(now)
    return False


def _event(kind: str, text: str = "") -> bytes:
    return (json.dumps({"type": kind, "text": text}) + "\n").encode()


@router.get("/status")
async def status(p: P) -> dict[str, object]:
    return {"name": NAME, "available": await llm.available(), "model_runs_on": "this server"}


@router.post("/chat")
async def chat(body: ChatIn, request: Request, p: P) -> StreamingResponse:
    if body.messages[-1].role != "user":
        raise HTTPException(422, "The last message must be your question")
    user = str(p.user_id)
    if user in _busy:
        raise HTTPException(429, f"{NAME} is still answering your previous question")
    if _rate_limited(user):
        raise HTTPException(429, f"You've asked {NAME} a lot this hour. Please try again later.")
    allowed, plan = await plans.ai_question_allowed(p.tenant_id)
    if not allowed:
        raise HTTPException(
            429,
            f"Your company has used this month's {plan.ai_questions:,} {NAME} questions on the"
            f" {plan.name} plan. A larger plan includes more (Billing & usage).",
        )
    await plans.count_ai_question(p.tenant_id)
    token = request.headers.get("authorization", "")
    question = body.messages[-1].content
    earlier = [m.content for m in body.messages[:-1] if m.role == "user"][-1:]

    async def answer() -> AsyncIterator[bytes]:
        _busy.add(user)
        try:
            yield _event("status", "Reading your question…")
            transport = httpx.ASGITransport(app=request.app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://krov-ai", timeout=30
            ) as client:
                names, lines = await facts.gather(client, token, " ".join([*earlier, question]))
            if names:
                yield _event("status", f"Looked at {', '.join(names)}…")
            topics = knowledge.search(" ".join([*earlier, question]))
            guide = (
                "\n\n".join(f"## {t.title}\n{t.text}" for t in topics)
                or "(no matching guide topic)"
            )
            data = (
                "\n".join(f"- {line}" for line in lines)
                or "(no company data was needed or looked up)"
            )
            messages = [
                {"role": "system", "content": f"{SYSTEM}\n\nGUIDE:\n{guide}\n\nDATA:\n{data}"},
                *({"role": m.role, "content": m.content} for m in body.messages[-6:]),
            ]
            if _model_lock.locked():
                yield _event("status", f"{NAME} is answering someone else — you're next…")
            async with _model_lock:
                yield _event("status", "Writing the answer…")
                async for text in llm.stream_chat(messages):
                    yield _event("token", text)
            yield _event("done")
        except llm.Unavailable as exc:
            yield _event("error", str(exc))
        finally:
            _busy.discard(user)

    return StreamingResponse(
        answer(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
