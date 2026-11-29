"""Demo companies for website visitors.

A few fake companies are kept filled and ready (a year of made-up customers, sales,
payroll and books, see generator.py). A visitor who starts the demo takes one for
themselves; nobody else can see it, and it is deleted after settings.demo_hours. The
pool is topped up in the background.

Only one API process does the work at a time (a database advisory lock).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import random
import secrets
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text

from flowforge.core.config import settings
from flowforge.db.session import SessionLocal, engine, enter_tenant_context

logger = logging.getLogger("flowforge.demo")

_LOCK = 72_011_201  # advisory lock id: one pool manager at a time
_FILL_TIMEOUT = 20 * 60
_STUCK_MINUTES = 45
_SPARE_DAYS = 7  # a ready demo nobody took is refreshed after a week
_wake = asyncio.Event()

_WORDS = "Summit Harbor Pine Cedar Granite Maple River Copper Northern Golden Prairie Lakeside Redwood Silver Coastal Highland Valley Pioneer Beacon Evergreen Horizon Keystone Orchard Sterling Willow".split()
_KINDS = (
    "Supply Logistics Outfitters Hardware Distributors Trading Goods Tools Works Brands".split()
)
_PEOPLE = "Alex Morgan|Jordan Lee|Taylor Brooks|Casey Rivera|Riley Chen|Avery Patel".split("|")


def enabled() -> bool:
    return settings.demo_pool > 0


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass(frozen=True)
class Claimed:
    tenant_id: UUID
    owner_id: UUID
    expires_at: datetime
    resume_key: str = ""


async def is_demo(tenant_id: UUID) -> datetime | None | bool:
    """The demo's expiry (None while unclaimed) if this tenant is a demo company, else False."""
    async with SessionLocal() as db:
        row = (
            await db.execute(
                text("SELECT expires_at FROM demo_workspaces WHERE demo_tenant_id = :t"),
                {"t": tenant_id},
            )
        ).first()
    return False if row is None else row[0]


async def claim() -> Claimed | None:
    """Give the oldest ready demo company to a visitor; None if none is ready."""
    key = secrets.token_urlsafe(32)
    async with SessionLocal() as db:
        row = (
            await db.execute(
                text(
                    "UPDATE demo_workspaces SET claimed_at = now(),"
                    " expires_at = now() + make_interval(hours => :h), resume_hash = :k"
                    " WHERE demo_tenant_id = (SELECT demo_tenant_id FROM demo_workspaces"
                    "  WHERE claimed_at IS NULL AND ready_at IS NOT NULL"
                    "  ORDER BY ready_at LIMIT 1 FOR UPDATE SKIP LOCKED)"
                    " RETURNING demo_tenant_id, owner_id, expires_at"
                ),
                {"h": settings.demo_hours, "k": _hash(key)},
            )
        ).first()
        await db.commit()
    _wake.set()  # top the pool up again
    if row is None:
        return None
    return Claimed(row[0], row[1], row[2], key)


async def resume(key: str) -> Claimed | None:
    """The visitor's own demo company again (same browser), while it lasts."""
    async with SessionLocal() as db:
        row = (
            await db.execute(
                text(
                    "SELECT demo_tenant_id, owner_id, expires_at FROM demo_workspaces"
                    " WHERE resume_hash = :k AND expires_at > now()"
                ),
                {"k": _hash(key)},
            )
        ).first()
    return None if row is None else Claimed(row[0], row[1], row[2])


async def remove_expired() -> int:
    """Delete demo companies whose time is up, that got stuck being filled, or that sat
    unclaimed too long (the whole workspace goes, by cascade from tenants)."""
    async with SessionLocal() as db:
        ids = [
            row[0]
            for row in await db.execute(
                text(
                    "SELECT demo_tenant_id FROM demo_workspaces"
                    " WHERE expires_at < now()"
                    " OR (ready_at IS NULL AND created_at < now() - make_interval(mins => :s))"
                    " OR (claimed_at IS NULL AND ready_at < now() - make_interval(days => :d))"
                ),
                {"s": _STUCK_MINUTES, "d": _SPARE_DAYS},
            )
        ]
    for tenant_id in ids:
        await _delete(tenant_id)
    return len(ids)


async def _delete(tenant_id: UUID) -> None:
    try:
        async with SessionLocal() as db:
            # Only ever a demo company: the join makes this a no-op for anything else.
            await db.execute(
                text(
                    "DELETE FROM tenants t USING demo_workspaces d"
                    " WHERE t.id = d.demo_tenant_id AND t.id = :t"
                ),
                {"t": tenant_id},
            )
            await db.commit()
        logger.info("Demo company %s deleted", tenant_id)
    except Exception:  # noqa: BLE001 - try again next cycle
        logger.exception("Demo company %s could not be deleted", tenant_id)


async def spares() -> int:
    async with SessionLocal() as db:
        return int(
            await db.scalar(text("SELECT count(*) FROM demo_workspaces WHERE claimed_at IS NULL"))
            or 0
        )


async def ready_count() -> int:
    async with SessionLocal() as db:
        return int(
            await db.scalar(
                text(
                    "SELECT count(*) FROM demo_workspaces"
                    " WHERE claimed_at IS NULL AND ready_at IS NOT NULL"
                )
            )
            or 0
        )


async def create_empty() -> tuple[UUID, UUID]:
    """A new, empty demo workspace with an owner nobody can sign in as with a password."""
    from flowforge.api.routes.auth import _create_workspace
    from flowforge.platform.schemas import BootstrapRequest, TenantCreate

    tag = secrets.token_hex(5)
    name = f"{random.choice(_WORDS)} {random.choice(_KINDS)} Co"
    async with SessionLocal() as db:
        tenant, owner = await _create_workspace(
            db,
            BootstrapRequest(
                tenant=TenantCreate(name=name, slug=f"demo-{tag}"),
                email=f"demo-{tag}@example.com",
                password=secrets.token_urlsafe(32),  # never shown: visitors get a sign-in token
                display_name=random.choice(_PEOPLE),
            ),
        )
        tenant_id, owner_id = tenant.id, owner.id
    async with SessionLocal() as db:
        await db.execute(
            text("INSERT INTO demo_workspaces (demo_tenant_id, owner_id) VALUES (:t, :o)"),
            {"t": tenant_id, "o": owner_id},
        )
        await enter_tenant_context(db, tenant_id, owner_id)
        await db.execute(
            text("UPDATE users SET email_verified_at = now() WHERE id = :o"), {"o": owner_id}
        )
        await db.commit()
    return tenant_id, owner_id


async def fill(tenant_id: UUID, owner_id: UUID) -> bool:
    """Fill a demo workspace with a year of made-up activity (generator.py, its own process)."""
    today = datetime.now(UTC).date()
    env = {
        **os.environ,
        "DEMO_API": settings.demo_api_url,
        "DEMO_TENANT": str(tenant_id),
        "DEMO_USER": str(owner_id),
        "DEMO_SCALE": "1",
        "DEMO_YEAR": str(today.year),
        "DEMO_LAST_MONTH": str(today.month),
        "DEMO_SEED": str(secrets.randbelow(10**9)),
        "DEMO_CONCURRENCY": "3",
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "flowforge.demo.generator",
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), _FILL_TIMEOUT)
    except TimeoutError:
        process.kill()
        logger.error("Demo company %s took too long to fill", tenant_id)
        return False
    tail = output.decode(errors="replace").strip().splitlines()[-3:]
    if process.returncode != 0:
        logger.error("Demo company %s fill failed: %s", tenant_id, " | ".join(tail))
        return False
    logger.info("Demo company %s filled: %s", tenant_id, " | ".join(tail))
    return True


async def prepare_one() -> UUID | None:
    tenant_id, owner_id = await create_empty()
    if not await fill(tenant_id, owner_id):
        await _delete(tenant_id)
        return None
    async with SessionLocal() as db:
        await db.execute(
            text("UPDATE demo_workspaces SET ready_at = now() WHERE demo_tenant_id = :t"),
            {"t": tenant_id},
        )
        await db.commit()
    return tenant_id


async def run_cycle() -> dict[str, int]:
    """Clean up, then fill one more demo company if the pool is short."""
    async with engine.connect() as raw:
        lock = await raw.execution_options(isolation_level="AUTOCOMMIT")
        if not await lock.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": _LOCK}):
            return {"skipped": 1}
        try:
            removed = await remove_expired()
            made = 0
            if await spares() < settings.demo_pool and await prepare_one():
                made = 1
            return {"removed": removed, "made": made}
        finally:
            await lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK})


async def run_forever() -> None:
    await asyncio.sleep(20)  # let the API finish starting: the filler calls it
    while True:
        try:
            result = await run_cycle()
            busy = result.get("made", 0) > 0
        except Exception:  # noqa: BLE001 - keep the pool manager alive
            logger.exception("Demo pool cycle failed")
            busy = False
        _wake.clear()
        if not busy:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(_wake.wait(), 300)


@contextlib.asynccontextmanager
async def running() -> AsyncIterator[None]:
    task = asyncio.create_task(run_forever()) if enabled() else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
