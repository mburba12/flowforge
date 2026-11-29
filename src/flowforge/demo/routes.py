"""The website's "Try the demo": a visitor gets their own fake company, signed in.

POST /api/v1/demo/start   (public, bot check, a few per address per hour)
POST /api/v1/demo/resume  (public: the same browser back into its own demo company)
GET  /api/v1/demo/status  (signed in: is this a demo company, and until when)
GET  /api/v1/demo/config  (public: is the demo on)
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from flowforge.accounts.service import check_bot
from flowforge.core.config import settings
from flowforge.core.security import Principal, create_access_token, current_principal
from flowforge.platform import ratelimit

from . import pool

router = APIRouter(prefix="/api/v1/demo", tags=["demo"])
P = Annotated[Principal, Depends(current_principal)]

START_LIMIT = (5, 3600)  # new demo companies per address per hour
RESUME_LIMIT = (60, 3600)

DEMO_MARKER = "demo.workspace"


class StartIn(BaseModel):
    turnstile_token: str | None = Field(default=None, max_length=4000)


class ResumeIn(BaseModel):
    resume_key: str = Field(min_length=20, max_length=200)


class DemoSession(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    resume_key: str = ""


def _session(claimed: pool.Claimed) -> DemoSession:
    return DemoSession(
        access_token=create_access_token(str(claimed.owner_id), str(claimed.tenant_id), mfa=True),
        expires_at=claimed.expires_at,
        resume_key=claimed.resume_key,
    )


@router.get("/config")
async def config() -> dict[str, object]:
    return {"enabled": pool.enabled(), "hours": settings.demo_hours}


@router.post("/start", response_model=DemoSession)
async def start(body: StartIn, request: Request) -> DemoSession:
    if not pool.enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The demo is not available on this server.")
    address = ratelimit.client_address(request)
    ratelimit.check(f"demo:{address}", *START_LIMIT)
    await check_bot(body.turnstile_token, address)
    claimed = await pool.claim()
    if claimed is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Every demo company is in use or still being set up. Please try again in a few minutes.",
        )
    return _session(claimed)


@router.post("/resume", response_model=DemoSession)
async def resume(body: ResumeIn, request: Request) -> DemoSession:
    ratelimit.check(f"demo-resume:{ratelimit.client_address(request)}", *RESUME_LIMIT)
    claimed = await pool.resume(body.resume_key)
    if claimed is None:
        raise HTTPException(status.HTTP_410_GONE, "That demo company has expired.")
    return _session(claimed)


@router.get("/status")
async def demo_status(principal: P) -> dict[str, object]:
    expires = await pool.is_demo(principal.tenant_id)
    if expires is False:
        return {"demo": False}
    return {"demo": True, "expires_at": expires}


# What a demo company may not do: anything that reaches real people, real money or
# outside services, and account security (there is no real person behind the owner).
_BLOCKED = [
    re.compile(p)
    for p in (
        r"^/api/v1/me/(mfa|password|email)",
        r"^/api/v1/account-billing/(card|invoices/)",
        r"^/api/v1/users(/|$)",
        r"^/api/v1/roles/",
        r"^/api/v1/(compliance|signatures)$",
        r"^/api/v1/payroll-migration/gusto",
        r"^/api/v1/shipping/accounts",
        r"webhooks?(/|$)",
        r"^/api/v[0-9a-z]+/integrations?(/|$)",
    )
]
_BANK_LINK = re.compile(r"^/api/v1/banking/(link|connections)$")
DEMO_REFUSED = "Not available in the demo company. Sign up for your own account to use this."


async def refused(request: Request) -> bool:
    """True if a demo company may not make this request."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return False
    path = request.url.path
    if any(p.search(path) for p in _BLOCKED):
        return True
    if _BANK_LINK.match(path):
        # Only the built-in demo bank: never a real bank account in a demo company.
        try:
            body = await request.json()
        except ValueError:
            return True
        return not isinstance(body, dict) or body.get("provider") != "demo"
    return False
