"""Electronic signatures (21 CFR 11.50, 11.70, 11.100, 11.200).

When a workspace requires them, every signing action (approve, post, close, release,
reject, reopen, certify, void, reverse, remit) needs a signature made moments before:
the person re-enters their password (and their authenticator code if they use one),
and the signature records their printed name, the date and time, the meaning and a
fingerprint of the exact version of the record (its latest record-history entry).
A short-lived, single-use token proves the signature to the action.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, Request, status
from sqlalchemy import text

from flowforge.core.config import settings

SIGN_ACTIONS = {
    "approve": "Approved",
    "reject": "Rejected",
    "post": "Posted",
    "close": "Closed",
    "reopen": "Reopened",
    "release": "Released",
    "certify": "Certified",
    "void": "Voided",
    "reverse": "Reversed",
    "remit": "Remitted",
}
TOKEN_SECONDS = 120
ESIGN_MARKER = "esign.required"


def signing_target(request: Request) -> tuple[str, str, str] | None:
    """(record type, record id, action) when this request is a signing action."""
    if request.method != "POST":
        return None
    route = request.scope.get("route")
    path = getattr(route, "path", "") or ""
    parts = [p for p in path.split("/") if p]
    if len(parts) < 3 or parts[-1] not in SIGN_ACTIONS:
        return None
    holder = parts[-2]
    if not (holder.startswith("{") and holder.endswith("}")):
        return None
    record_id = str(request.path_params.get(holder[1:-1], ""))
    if not record_id:
        return None
    record_type = parts[-3].replace("-", "_")
    return record_type, record_id, parts[-1]


def issue_token(
    signature_id: UUID, user_id: UUID, tenant_id: UUID, record_id: str, action: str
) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "typ": "esign",
            "sid": str(signature_id),
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "rid": record_id,
            "act": action,
            "jti": uuid4().hex,
            "iat": now,
            "exp": now + timedelta(seconds=TOKEN_SECONDS),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )


def read_token(
    token: str, user_id: UUID, tenant_id: UUID, record_id: str, action: str
) -> dict[str, str]:
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise _required("The signature has expired; please sign again.") from exc
    if (
        data.get("typ") != "esign"
        or data.get("sub") != str(user_id)
        or data.get("tenant_id") != str(tenant_id)
        or data.get("rid") != record_id
        or data.get("act") != action
    ):
        raise _required("The signature does not belong to this action; please sign again.")
    return data


def _required(message: str, target: tuple[str, str, str] | None = None) -> HTTPException:
    detail: dict[str, object] = {"code": "signature_required", "message": message}
    if target:
        detail |= {
            "record_type": target[0],
            "record_id": target[1],
            "action": target[2],
            "meaning": SIGN_ACTIONS[target[2]],
        }
    return HTTPException(status.HTTP_428_PRECONDITION_REQUIRED, detail)


def signature_required(target: tuple[str, str, str]) -> HTTPException:
    return _required("This action needs your electronic signature.", target)


async def record_fingerprint(db: object, tenant_id: UUID, record_id: str) -> str:
    """The latest record-history fingerprint of the record (its exact current version)."""
    value = await db.scalar(  # type: ignore[attr-defined]
        text(
            "SELECT row_hash FROM record_history WHERE tenant_id = :t AND record_id = :r"
            " ORDER BY id DESC LIMIT 1"
        ),
        {"t": tenant_id, "r": record_id},
    )
    return (
        str(value)
        if value
        else hashlib.sha256(f"no-history|{tenant_id}|{record_id}".encode()).hexdigest()
    )


def signature_hash(fields: list[str]) -> str:
    return hashlib.sha256("|".join(fields).encode()).hexdigest()
