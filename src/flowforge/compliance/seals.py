"""Sealing and verifying the record history (tamper evidence).

Every history row has a SHA-256 fingerprint of its content (computed by the database,
ff_history_hash). Seals chain the fingerprints of consecutive rows, in id order,
from the previous seal's chain value, and sign the result with an HMAC key derived from
the server's encryption key. Verification recomputes every fingerprint and every seal:
an edited row changes its fingerprint; a deleted or inserted row breaks the chain; a
forged seal fails the HMAC.
"""

import asyncio
import contextlib
import hashlib
import hmac
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.core import crypto
from flowforge.core.config import settings

from .models import HistorySeal, RecordHistory

logger = logging.getLogger("flowforge.compliance")
GENESIS = "0" * 64
BATCH = 20_000
INTERVAL_SECONDS = 5 * 60


def _seal_key(kid_hex: str) -> bytes | None:
    _, keys = crypto._keyring()  # noqa: SLF001 - the same keys that encrypt stored secrets
    key = keys.get(bytes.fromhex(kid_hex)) if len(kid_hex) == 8 else None
    if key is None:
        return None
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=b"krov-audit", info=b"history-seal"
    ).derive(key)


def _signature(
    kid_hex: str, tenant_id: UUID, from_id: int, to_id: int, entries: int, chain: str
) -> str | None:
    key = _seal_key(kid_hex)
    if key is None:
        return None
    message = f"{tenant_id}|{from_id}|{to_id}|{entries}|{chain}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _chain(start: str, row_hashes: list[str]) -> str:
    value = start
    for row_hash in row_hashes:
        value = hashlib.sha256((value + row_hash).encode()).hexdigest()
    return value


async def seal_tenant(db: AsyncSession, tenant_id: UUID) -> int:
    """Seal this workspace's history rows written since the last seal; returns rows sealed."""
    last = await db.scalar(
        select(HistorySeal)
        .where(HistorySeal.tenant_id == tenant_id)
        .order_by(HistorySeal.to_id.desc())
        .limit(1)
    )
    after, start = (last.to_id, last.chain_hash) if last else (0, GENESIS)
    rows = (
        await db.execute(
            select(RecordHistory.id, RecordHistory.row_hash)
            .where(RecordHistory.tenant_id == tenant_id, RecordHistory.id > after)
            .order_by(RecordHistory.id)
            .limit(BATCH)
        )
    ).all()
    if not rows:
        return 0
    kid = crypto.current_key_id().hex()
    chain = _chain(start, [r.row_hash for r in rows])
    signature = _signature(kid, tenant_id, rows[0].id, rows[-1].id, len(rows), chain)
    assert signature is not None
    db.add(
        HistorySeal(
            tenant_id=tenant_id,
            from_id=rows[0].id,
            to_id=rows[-1].id,
            entries=len(rows),
            chain_hash=chain,
            key_id=kid,
            signature=signature,
        )
    )
    await db.commit()
    return len(rows)


async def verify_tenant(db: AsyncSession, tenant_id: UUID) -> dict[str, Any]:
    """Recompute every fingerprint and seal for this workspace."""
    altered = await db.scalar(
        text(
            "SELECT count(*) FROM record_history WHERE tenant_id = :t AND row_hash <> ff_history_hash("
            "tenant_id, table_name, record_id, operation, actor_user_id, occurred_at, old_values,"
            " new_values, reason)"
        ),
        {"t": tenant_id},
    )
    altered_ids = []
    if altered:
        altered_ids = [
            r[0]
            for r in await db.execute(
                text(
                    "SELECT id FROM record_history WHERE tenant_id = :t AND row_hash <> ff_history_hash("
                    "tenant_id, table_name, record_id, operation, actor_user_id, occurred_at,"
                    " old_values, new_values, reason) ORDER BY id LIMIT 20"
                ),
                {"t": tenant_id},
            )
        ]
    seals = (
        await db.scalars(
            select(HistorySeal)
            .where(HistorySeal.tenant_id == tenant_id)
            .order_by(HistorySeal.to_id)
        )
    ).all()
    broken: list[dict[str, Any]] = []
    previous_to, chain = 0, GENESIS
    for seal in seals:
        hashes_ = [
            r[0]
            for r in await db.execute(
                select(RecordHistory.row_hash)
                .where(
                    RecordHistory.tenant_id == tenant_id,
                    RecordHistory.id > previous_to,
                    RecordHistory.id <= seal.to_id,
                )
                .order_by(RecordHistory.id)
            )
        ]
        expected = _chain(chain, hashes_)
        problem = None
        if len(hashes_) != seal.entries:
            problem = f"{seal.entries} entries were sealed, {len(hashes_)} are present"
        elif expected != seal.chain_hash:
            problem = "entries were changed after sealing"
        elif (
            _signature(
                seal.key_id, tenant_id, seal.from_id, seal.to_id, seal.entries, seal.chain_hash
            )
            != seal.signature
        ):
            problem = "the seal's signature does not match (forged seal or missing key)"
        if problem:
            broken.append(
                {"seal": seal.id, "from_id": seal.from_id, "to_id": seal.to_id, "problem": problem}
            )
        previous_to, chain = seal.to_id, seal.chain_hash
    total = await db.scalar(
        select(func.count()).select_from(RecordHistory).where(RecordHistory.tenant_id == tenant_id)
    )
    unsealed = await db.scalar(
        select(func.count())
        .select_from(RecordHistory)
        .where(RecordHistory.tenant_id == tenant_id, RecordHistory.id > previous_to)
    )
    return {
        "intact": not altered and not broken,
        "entries": int(total or 0),
        "sealed_entries": int((total or 0) - (unsealed or 0)),
        "unsealed_entries": int(unsealed or 0),
        "seals": len(seals),
        "altered_entries": int(altered or 0),
        "altered_entry_ids": altered_ids,
        "broken_seals": broken,
        "last_sealed_at": seals[-1].sealed_at.isoformat() if seals else None,
    }


# ------------------------------------------------------------------ background sealing
def sealing_enabled() -> bool:
    choice = settings.audit_sealing.strip().lower()
    if choice in {"on", "true", "1", "yes"}:
        return True
    if choice in {"off", "false", "0", "no"}:
        return False
    return settings.env == "production"


async def seal_all() -> int:
    from flowforge.billing.scheduler import _session, _tenants

    sealed = 0
    for tenant in await _tenants():
        async with _session(tenant.id) as db:
            while True:
                n = await seal_tenant(db, tenant.id)
                sealed += n
                if n < BATCH:
                    break
    return sealed


async def _forever() -> None:
    await asyncio.sleep(20)
    while True:
        try:
            n = await seal_all()
            if n:
                logger.info("Sealed %s record-history entries", n)
        except Exception:  # noqa: BLE001 - keep sealing alive; the next round retries
            logger.exception("Record-history sealing failed")
        await asyncio.sleep(INTERVAL_SECONDS)


@contextlib.asynccontextmanager
async def running() -> AsyncIterator[None]:
    task = asyncio.create_task(_forever()) if sealing_enabled() else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
