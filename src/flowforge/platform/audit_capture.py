"""Every change is in the audit trail.

Many operations write their own, detailed audit entry (record_change). For every other
successful change made through the API (create, update, delete or an action such as
approve, post or ship), this middleware writes one after the response: who, when, what
kind of record, which record, what was done and how it was asked for. So the audit trail
covers every module, including ones added later, without each having to remember.

Pure ASGI (not BaseHTTPMiddleware) so the request's state, where the signed-in person and
the "already recorded" marker live, is the same object the route saw.
"""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from typing import Any
from uuid import UUID

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("flowforge.audit")

# Set per request by `enforce`; record_change appends to it, so this knows whether the
# operation already wrote its own entry.
audit_marks: ContextVar[list[str] | None] = ContextVar("ff_audit_marks", default=None)

_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
# Not business changes (or recorded by their own module): signing in and out, Krov AI
# questions, demo hand-out, the audit export itself, screen preferences.
_SKIP = re.compile(
    r"^/api/v1/(auth|assistant|demo|me/preferences|account-billing/preferences)(/|$)"
    r"|^/api/v1/audit(/|$)"
)
_PARAM = re.compile(r"^\{.+\}$")
_MAX_BODY = 256 * 1024
_ID_KEYS = ("id", "record_id", "invoice_id", "order_id", "journal_id", "run_id", "product_id")
_LABEL_KEYS = (
    "number",
    "po_number",
    "order_number",
    "invoice_number",
    "journal_number",
    "receipt_number",
    "sku",
    "code",
    "name",
    "email",
    "status",
)


def mark(action: str) -> None:
    marks = audit_marks.get()
    if marks is not None:
        marks.append(action)


def _singular(word: str) -> str:
    word = word.replace("-", "_")
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def describe(method: str, template: str) -> tuple[str, str]:
    """(action, record type) from the route, e.g. POST /orders/{id}/reserve ->
    ("reserve", "order"); POST /customers -> ("created", "customer")."""
    parts = [p for p in template.split("/") if p and p != "api" and not re.fullmatch(r"v\d+\w*", p)]
    if not parts:
        return method.lower(), "record"
    last = parts[-1]
    statics = [p for p in parts if not _PARAM.match(p)]
    by_method = {"POST": "created", "PUT": "updated", "PATCH": "updated", "DELETE": "deleted"}
    if _PARAM.match(last):
        resource = statics[-1] if statics else "record"
        return ("changed" if method == "POST" else by_method[method]), _singular(resource)
    has_param = any(_PARAM.match(p) for p in parts[:-1])
    if method == "POST" and has_param:
        before = [p for p in parts[:-1] if not _PARAM.match(p)]
        return last.replace("-", "_"), _singular(before[-1] if before else last)
    return by_method[method], _singular(last)


def _pick(body: Any, keys: tuple[str, ...]) -> str:
    if isinstance(body, dict):
        for key in keys:
            value = body.get(key)
            if isinstance(value, (str, int)) and str(value):
                return str(value)[:100]
    return ""


class AuditCaptureMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("method") not in _MUTATING
            or not scope.get("path", "").startswith("/api/")
            or _SKIP.match(scope.get("path", ""))
        ):
            await self.app(scope, receive, send)
            return
        status = 0
        chunks: list[bytes] = []
        size = 0

        async def capture(message: Message) -> None:
            nonlocal status, size
            if message["type"] == "http.response.start":
                status = int(message["status"])
            elif message["type"] == "http.response.body" and size <= _MAX_BODY:
                chunk = message.get("body", b"")
                size += len(chunk)
                chunks.append(chunk)
            await send(message)

        await self.app(scope, receive, capture)
        if not 200 <= status < 300:
            return
        state = scope.get("state") or {}
        principal = state.get("audit_principal")
        marks = state.get("audit_marks")
        if principal is None or marks is None or marks:
            return  # not signed in, or the operation wrote its own entry
        try:
            await self._record(scope, principal, b"".join(chunks) if size <= _MAX_BODY else b"")
        except Exception:  # noqa: BLE001 - the change itself already succeeded
            logger.exception("Could not write the audit entry for %s", scope.get("path"))

    async def _record(self, scope: Scope, principal: Any, raw: bytes) -> None:
        from flowforge.db.session import SessionLocal, enter_tenant_context
        from flowforge.platform.services import record_change

        route = scope.get("route")
        template = getattr(route, "path", None) or scope.get("path", "")
        method = scope["method"]
        action, resource = describe(method, template)
        body: Any = None
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                body = None
        path_params = {k: str(v) for k, v in (scope.get("path_params") or {}).items()}
        record_id = next(iter(path_params.values()), "") or _pick(body, _ID_KEYS)
        endpoint = getattr(route, "endpoint", None)
        doc = (getattr(endpoint, "__doc__", None) or "").strip().split("\n")[0][:200]
        details: dict[str, object] = {"request": f"{method} {template}"}
        if doc:
            details["operation"] = doc
        label = _pick(body, _LABEL_KEYS)
        if label:
            details["label"] = label
        if path_params:
            details["ids"] = path_params
        tenant_id = UUID(str(principal.tenant_id))
        user_id = UUID(str(principal.user_id))
        async with SessionLocal() as db:
            await enter_tenant_context(db, tenant_id, user_id)
            await record_change(db, tenant_id, user_id, action, resource, record_id, details)
            await db.commit()
