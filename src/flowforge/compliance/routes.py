"""Part 11 endpoints: sign, list signatures, the per-workspace switch, record history
(view, export, verify)."""

import csv
import io
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.accounts.routes import _mfa_row, _use_code
from flowforge.core.security import Principal, current_principal, verify_password_async
from flowforge.db.session import get_tenant_db
from flowforge.platform import ratelimit
from flowforge.platform.models import User
from flowforge.platform.services import record_change

from . import esign, seals
from .models import ESignature, RecordHistory, TenantCompliance

router = APIRouter(prefix="/api/v1", tags=["part 11"])
P = Annotated[Principal, Depends(current_principal)]
D = Annotated[AsyncSession, Depends(get_tenant_db)]


# ------------------------------------------------------------------ signing
class SignRequest(BaseModel):
    record_type: str = Field(min_length=1, max_length=80)
    record_id: str = Field(min_length=1, max_length=100)
    action: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=20)
    reason: str | None = Field(default=None, max_length=500)


def _signature_view(s: ESignature) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "signed_at": s.signed_at.isoformat(),
        "printed_name": s.printed_name,
        "email": s.email,
        "meaning": s.meaning,
        "action": s.action,
        "record_type": s.record_type,
        "record_id": s.record_id,
        "reason": s.reason,
        "record_hash": s.record_hash,
        "signature_hash": s.signature_hash,
    }


@router.post("/signatures", status_code=201)
async def sign(body: SignRequest, request: Request, db: D, p: P) -> dict[str, Any]:
    """Electronic signature: re-enter password (and code), choose nothing else: the meaning
    follows from the action being signed."""
    if body.action not in esign.SIGN_ACTIONS:
        raise HTTPException(422, "This action cannot be signed.")
    ratelimit.check(f"esign:{p.user_id}", 10, 300)
    user = await db.get(User, p.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Your account is not active.")
    if not await verify_password_async(body.password, user.password_hash):
        await record_change(
            db, p.tenant_id, p.user_id, "signature_failed", body.record_type, body.record_id
        )
        await db.commit()
        raise HTTPException(400, "The password is not right; nothing was signed.")
    mfa = await _mfa_row(db, p.tenant_id, p.user_id)
    if mfa is not None and mfa.enabled_at is not None:
        if not body.code or not _use_code(mfa, body.code):
            await record_change(
                db, p.tenant_id, p.user_id, "signature_failed", body.record_type, body.record_id
            )
            await db.commit()
            raise HTTPException(
                400, "The code from your authenticator app is not right; nothing was signed."
            )
    signed_at = datetime.now(UTC)
    meaning = esign.SIGN_ACTIONS[body.action]
    record_hash = await esign.record_fingerprint(db, p.tenant_id, body.record_id)
    signature = ESignature(
        tenant_id=p.tenant_id,
        signed_at=signed_at,
        user_id=user.id,
        printed_name=user.display_name,
        email=user.email,
        meaning=meaning,
        action=body.action,
        record_type=body.record_type,
        record_id=body.record_id,
        record_hash=record_hash,
        reason=(body.reason or "").strip() or None,
        signature_hash=esign.signature_hash(
            [
                str(p.tenant_id),
                str(user.id),
                user.display_name,
                user.email,
                meaning,
                body.action,
                body.record_type,
                body.record_id,
                record_hash,
                signed_at.isoformat(),
                body.reason or "",
            ]
        ),
    )
    db.add(signature)
    await db.commit()
    return {
        "token": esign.issue_token(signature.id, user.id, p.tenant_id, body.record_id, body.action),
        "signature": _signature_view(signature),
    }


@router.get("/signatures")
async def list_signatures(
    db: D, p: P, record_id: Annotated[str | None, Query(max_length=100)] = None, limit: int = 200
) -> list[dict[str, Any]]:
    statement = select(ESignature).where(ESignature.tenant_id == p.tenant_id)
    if record_id:
        statement = statement.where(ESignature.record_id == record_id)
    rows = (
        await db.scalars(statement.order_by(ESignature.signed_at.desc()).limit(min(limit, 1000)))
    ).all()
    return [_signature_view(s) for s in rows]


# ------------------------------------------------------------------ the switch
@router.get("/compliance")
async def compliance_status(db: D, p: P) -> dict[str, Any]:
    row = await db.scalar(select(TenantCompliance).where(TenantCompliance.tenant_id == p.tenant_id))
    return {
        "part11_enabled": bool(row and row.part11_enabled),
        "esign_required": bool(row and row.esign_required),
        "changed_at": row.changed_at.isoformat() if row and row.changed_at else None,
        "sealing": seals.sealing_enabled(),
    }


class ComplianceChange(BaseModel):
    # 21 CFR Part 11 mode: record history with old and new values, tamper seals, and an
    # electronic signature on every approve / post / close. Off unless a workspace turns it on.
    part11_enabled: bool
    password: str = Field(min_length=1, max_length=200)


@router.put("/compliance")
async def change_compliance(body: ComplianceChange, db: D, p: P) -> dict[str, Any]:
    user = await db.get(User, p.user_id)
    if user is None or not await verify_password_async(body.password, user.password_hash):
        raise HTTPException(400, "The password is not right; nothing was changed.")
    row = await db.scalar(select(TenantCompliance).where(TenantCompliance.tenant_id == p.tenant_id))
    if row is None:
        row = TenantCompliance(tenant_id=p.tenant_id)
        db.add(row)
    row.part11_enabled = body.part11_enabled
    row.esign_required = body.part11_enabled
    row.changed_at = datetime.now(UTC)
    row.changed_by = p.user_id
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "part11_mode_on" if body.part11_enabled else "part11_mode_off",
        "tenant_compliance",
        str(p.tenant_id),
    )
    await db.commit()
    return {"part11_enabled": row.part11_enabled, "esign_required": row.esign_required}


# ------------------------------------------------------------------ record history
async def _people(db: AsyncSession, ids: set[UUID]) -> dict[UUID, tuple[str, str]]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.display_name, User.email).where(User.id.in_(ids)))
    return {r[0]: (r[1], r[2]) for r in rows}


def _history_view(h: RecordHistory, people: dict[UUID, tuple[str, str]]) -> dict[str, Any]:
    who = people.get(h.actor_user_id) if h.actor_user_id else None
    return {
        "id": h.id,
        "occurred_at": h.occurred_at.isoformat(),
        "table": h.table_name,
        "record_id": h.record_id,
        "operation": h.operation,
        "user": who[0] if who else ("system" if h.actor_user_id is None else str(h.actor_user_id)),
        "user_email": who[1] if who else None,
        "old_values": h.old_values,
        "new_values": h.new_values,
        "reason": h.reason,
        "row_hash": h.row_hash,
    }


def _filtered(
    p: Principal,
    table: str | None,
    record_id: str | None,
    since: datetime | None,
    until: datetime | None,
) -> Any:
    statement = select(RecordHistory).where(RecordHistory.tenant_id == p.tenant_id)
    if table:
        statement = statement.where(RecordHistory.table_name == table)
    if record_id:
        statement = statement.where(RecordHistory.record_id == record_id)
    if since:
        statement = statement.where(RecordHistory.occurred_at >= since)
    if until:
        statement = statement.where(RecordHistory.occurred_at <= until)
    return statement


@router.get("/record-history")
async def record_history(
    db: D,
    p: P,
    table: Annotated[str | None, Query(max_length=80)] = None,
    record_id: Annotated[str | None, Query(max_length=100)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    statement = _filtered(p, table, record_id, since, until)
    if before_id:
        statement = statement.where(RecordHistory.id < before_id)
    rows = (await db.scalars(statement.order_by(RecordHistory.id.desc()).limit(limit))).all()
    people = await _people(db, {r.actor_user_id for r in rows if r.actor_user_id})
    return {
        "items": [_history_view(r, people) for r in rows],
        "next_before_id": rows[-1].id if len(rows) == limit else None,
    }


@router.get("/record-history/tables")
async def record_history_tables(db: D, p: P) -> list[str]:
    rows = await db.scalars(
        select(RecordHistory.table_name)
        .where(RecordHistory.tenant_id == p.tenant_id)
        .distinct()
        .order_by(RecordHistory.table_name)
    )
    return list(rows)


@router.get("/record-history/export")
async def export_record_history(
    db: D,
    p: P,
    table: Annotated[str | None, Query(max_length=80)] = None,
    record_id: Annotated[str | None, Query(max_length=100)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> StreamingResponse:
    """Every matching history entry as CSV (complete copy for inspection, 11.10(b))."""
    statement = _filtered(p, table, record_id, since, until).order_by(RecordHistory.id)
    await record_change(db, p.tenant_id, p.user_id, "exported", "record_history", "all")
    await db.commit()

    async def rows() -> AsyncIterator[str]:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "entry",
                "occurred_at_utc",
                "user",
                "user_email",
                "operation",
                "record_type",
                "record_id",
                "old_values",
                "new_values",
                "reason",
                "fingerprint",
            ]
        )
        yield "﻿" + buffer.getvalue()
        result = await db.stream(statement.execution_options(yield_per=2000))
        batch: list[RecordHistory] = []
        async for item in result:
            batch.append(item[0])
            if len(batch) >= 2000:
                yield await _csv(db, batch)
                batch = []
        if batch:
            yield await _csv(db, batch)

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        rows(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="krov-workagent-record-history-{stamp}.csv"'
        },
    )


async def _csv(db: AsyncSession, batch: list[RecordHistory]) -> str:
    people = await _people(db, {r.actor_user_id for r in batch if r.actor_user_id})
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for r in batch:
        v = _history_view(r, people)
        writer.writerow(
            [
                v["id"],
                v["occurred_at"],
                v["user"],
                v["user_email"] or "",
                v["operation"],
                v["table"],
                v["record_id"] or "",
                json.dumps(v["old_values"], sort_keys=True) if v["old_values"] is not None else "",
                json.dumps(v["new_values"], sort_keys=True) if v["new_values"] is not None else "",
                v["reason"] or "",
                v["row_hash"],
            ]
        )
    return buffer.getvalue()


@router.get("/record-history/verify")
async def verify_record_history(db: D, p: P) -> dict[str, Any]:
    """Recompute every fingerprint and seal (tamper check)."""
    result = await seals.verify_tenant(db, p.tenant_id)
    result["checked_at"] = datetime.now(UTC).isoformat()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "verified" if result["intact"] else "verify_failed",
        "record_history",
        "all",
    )
    await db.commit()
    return result
