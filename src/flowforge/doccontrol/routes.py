"""Document control API (/api/v1/doc-control): controlled documents and their revisions,
review and approval with electronic signatures, change orders, read-and-understood
training, links, periodic review and search.

Accountability: every decision needs the decider's electronic signature (password, and
authenticator code if they use one), in every workspace, Part 11 mode or not: accepting a
review, approving, asking for changes, releasing, retiring a document and confirming
read-and-understood training. Each signature records the printed name, date and time
and meaning, and the decision keeps the fingerprint of the exact content it was about
(21 CFR 11.50, 11.70). Every change is in the protected audit trail.
"""

import json
from datetime import date, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import BaseModel, Field
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.compliance.esign import ESIGN_MARKER, read_token, signing_target
from flowforge.compliance.models import ESignature
from flowforge.connect.files import clean_filename, read_table, store_file
from flowforge.connect.files import public as file_view
from flowforge.connect.models import Attachment
from flowforge.core.config import settings
from flowforge.core.security import Principal, current_principal
from flowforge.db.session import get_tenant_db
from flowforge.platform.models import AuditEntry
from flowforge.platform.services import record_change

from . import importer
from . import service as svc
from .models import (
    ChangeOrder,
    ChangeOrderItem,
    Comment,
    ControlledDocument,
    DocumentType,
    ImportBatch,
    ImportFile,
    Link,
    PeriodicReview,
    Revision,
    Task,
    TrainingRecord,
    TrainingRequirement,
)

router = APIRouter(prefix="/api/v1/doc-control", tags=["document control"])
P = Annotated[Principal, Depends(current_principal)]
D = Annotated[AsyncSession, Depends(get_tenant_db)]

SECTION = "doc-control"
FILE_RECORD = "dc_revision"
APPROVE = "doccontrol.approve"


# ------------------------------------------------------------------ helpers
def _doc_label(d: ControlledDocument) -> str:
    return f"{d.number} {d.title}"


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _like(q: str) -> str:
    escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def _signed(
    request: Request, p: Principal, record_type: str, record_id: str, action: str
) -> UUID:
    """The electronic signature authorising this step; asks for one (428) when missing."""
    from flowforge.platform.authorization import _require_signature

    granted: set[str] = getattr(request.state, "permissions", set())
    target = (record_type, record_id, action)
    if ESIGN_MARKER not in granted or signing_target(request) != target:
        await _require_signature(request, p, target)
    token = request.headers.get("x-signature-token") or ""
    data = read_token(token, p.user_id, p.tenant_id, record_id, action)
    return UUID(str(data["sid"]))


async def _document(db: AsyncSession, p: Principal, document_id: UUID) -> ControlledDocument:
    doc = await db.scalar(
        select(ControlledDocument).where(
            ControlledDocument.id == document_id, ControlledDocument.tenant_id == p.tenant_id
        )
    )
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


async def _revision(db: AsyncSession, p: Principal, revision_id: UUID) -> Revision:
    revision = await db.scalar(
        select(Revision).where(Revision.id == revision_id, Revision.tenant_id == p.tenant_id)
    )
    if revision is None:
        raise HTTPException(404, "Revision not found")
    return revision


async def _order(db: AsyncSession, p: Principal, order_id: UUID) -> ChangeOrder:
    order = await db.scalar(
        select(ChangeOrder).where(ChangeOrder.id == order_id, ChangeOrder.tenant_id == p.tenant_id)
    )
    if order is None:
        raise HTTPException(404, "Change order not found")
    return order


async def _task(db: AsyncSession, p: Principal, task_id: UUID) -> Task:
    task = await db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == p.tenant_id))
    if task is None:
        raise HTTPException(404, "Assignment not found")
    return task


def _type_view(t: DocumentType) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "code": t.code,
        "name": t.name,
        "prefix": t.prefix,
        "review_months": t.review_months,
        "training_required": t.training_required,
        "retention_years": t.retention_years,
        "is_active": t.is_active,
    }


def _revision_view(r: Revision, people: dict[UUID, str]) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "document_id": str(r.document_id),
        "version": r.label,
        "major": r.major,
        "minor": r.minor,
        "status": r.status,
        "title": r.title,
        "change_summary": r.change_summary,
        "change_reason": r.change_reason,
        "change_order_id": str(r.change_order_id) if r.change_order_id else None,
        "created_by": people.get(r.created_by, ""),
        "created_by_id": str(r.created_by),
        "created_at": _iso(r.created_at),
        "submitted_at": _iso(r.submitted_at),
        "approved_at": _iso(r.approved_at),
        "effective_date": _iso(r.effective_date),
        "effective_at": _iso(r.effective_at),
        "superseded_at": _iso(r.superseded_at),
        "content_hash": r.content_hash,
        "imported": r.import_batch_id is not None,
        "import_batch_id": str(r.import_batch_id) if r.import_batch_id else None,
        "legacy_approved_by": r.legacy_approved_by,
        "legacy_approved_on": _iso(r.legacy_approved_on),
        "legacy_reference": r.legacy_reference,
    }


def _doc_view(
    d: ControlledDocument,
    types: dict[UUID, DocumentType],
    people: dict[UUID, str],
    effective: Revision | None = None,
    latest: Revision | None = None,
) -> dict[str, Any]:
    t = types.get(d.type_id)
    return {
        "id": str(d.id),
        "number": d.number,
        "title": d.title,
        "type_id": str(d.type_id),
        "type_code": t.code if t else "",
        "type_name": t.name if t else "",
        "category": d.category,
        "description": d.description,
        "origin": d.origin,
        "external_source": d.external_source,
        "revision_scheme": d.revision_scheme,
        "import_batch_id": str(d.import_batch_id) if d.import_batch_id else None,
        "owner_id": str(d.owner_user_id),
        "owner": people.get(d.owner_user_id, ""),
        "status": d.status,
        "effective_version": effective.label if effective else None,
        "effective_revision_id": str(d.effective_revision_id) if d.effective_revision_id else None,
        "latest_version": latest.label if latest else None,
        "latest_status": latest.status if latest else None,
        "latest_revision_id": str(latest.id) if latest else None,
        "review_months": d.review_months,
        "next_review_date": _iso(d.next_review_date),
        "review_overdue": bool(
            d.status == "effective" and d.next_review_date and d.next_review_date < svc.today()
        ),
        "obsolete_at": _iso(d.obsolete_at),
        "obsolete_reason": d.obsolete_reason,
        "retain_until": _iso(svc.retain_until(d.obsolete_at, t.retention_years if t else 15)),
        "created_at": _iso(d.created_at),
        "updated_at": _iso(d.updated_at),
    }


async def _task_views(db: AsyncSession, tasks: list[Task]) -> list[dict[str, Any]]:
    people = await svc.names(db, {t.assignee_user_id for t in tasks})
    revisions = {
        r.id: r
        for r in await db.scalars(
            select(Revision).where(Revision.id.in_({t.revision_id for t in tasks if t.revision_id}))
        )
    }
    docs = {
        d.id: d
        for d in await db.scalars(
            select(ControlledDocument).where(
                ControlledDocument.id.in_({r.document_id for r in revisions.values()})
            )
        )
    }
    orders = {
        o.id: o
        for o in await db.scalars(
            select(ChangeOrder).where(
                ChangeOrder.id.in_({t.change_order_id for t in tasks if t.change_order_id})
            )
        )
    }
    today = svc.today()
    views = []
    for t in tasks:
        subject = ""
        document_id = None
        if t.revision_id and t.revision_id in revisions:
            r = revisions[t.revision_id]
            d = docs.get(r.document_id)
            subject = f"{d.number if d else ''} v{r.label} {r.title}".strip()
            document_id = str(r.document_id)
        elif t.change_order_id and t.change_order_id in orders:
            o = orders[t.change_order_id]
            subject = f"{o.number} {o.title}"
        views.append(
            {
                "id": str(t.id),
                "kind": t.kind,
                "status": t.status,
                "round": t.round,
                "assignee_id": str(t.assignee_user_id),
                "assignee": people.get(t.assignee_user_id, ""),
                "due_date": _iso(t.due_date),
                "overdue": bool(t.status in svc.OPEN_TASK and t.due_date and t.due_date < today),
                "decided_at": _iso(t.decided_at),
                "comment": t.comment,
                "signature_id": str(t.signature_id) if t.signature_id else None,
                "content_hash": t.content_hash,
                "revision_id": str(t.revision_id) if t.revision_id else None,
                "change_order_id": str(t.change_order_id) if t.change_order_id else None,
                "document_id": document_id,
                "subject": subject,
            }
        )
    return views


async def _comment_views(db: AsyncSession, comments: list[Comment]) -> list[dict[str, Any]]:
    people = await svc.names(db, {c.author_user_id for c in comments})
    return [
        {
            "id": str(c.id),
            "author": people.get(c.author_user_id, ""),
            "body": c.body,
            "resolved": c.resolved,
            "created_at": _iso(c.created_at),
        }
        for c in comments
    ]


async def _files(db: AsyncSession, p: Principal, revision_id: UUID) -> list[Attachment]:
    return list(
        await db.scalars(
            select(Attachment)
            .where(
                Attachment.tenant_id == p.tenant_id,
                Attachment.record_type == FILE_RECORD,
                Attachment.record_id == str(revision_id),
                Attachment.is_deleted.is_(False),
            )
            .order_by(Attachment.created_at)
        )
    )


async def _signatures(db: AsyncSession, ids: set[UUID]) -> list[dict[str, Any]]:
    if not ids:
        return []
    rows = await db.scalars(
        select(ESignature).where(ESignature.id.in_(ids)).order_by(ESignature.signed_at)
    )
    return [
        {
            "id": str(s.id),
            "printed_name": s.printed_name,
            "meaning": s.meaning,
            "signed_at": _iso(s.signed_at),
            "reason": s.reason,
            "signature_hash": s.signature_hash,
        }
        for s in rows
    ]


async def _types(db: AsyncSession, p: Principal) -> dict[UUID, DocumentType]:
    return {t.id: t for t in await svc.ensure_types(db, p.tenant_id, p.user_id)}


# ------------------------------------------------------------------ overview, people, types
@router.get("/overview")
async def overview(db: D, p: P) -> dict[str, Any]:
    """Counts, my open assignments and training, and documents due for periodic review."""
    if await svc.promote_due(db, p.tenant_id):
        await db.commit()
    today = svc.today()
    counts = dict(
        (
            await db.execute(
                select(ControlledDocument.status, func.count())
                .where(ControlledDocument.tenant_id == p.tenant_id)
                .group_by(ControlledDocument.status)
            )
        ).all()
    )
    due_soon = await db.scalar(
        select(func.count())
        .select_from(ControlledDocument)
        .where(
            ControlledDocument.tenant_id == p.tenant_id,
            ControlledDocument.status == "effective",
            ControlledDocument.next_review_date <= today + timedelta(days=30),
        )
    )
    my_tasks = list(
        await db.scalars(
            select(Task)
            .where(
                Task.tenant_id == p.tenant_id,
                Task.assignee_user_id == p.user_id,
                Task.status == "pending",
            )
            .order_by(Task.due_date.nulls_last(), Task.created_at)
        )
    )
    training_counts = dict(
        (
            await db.execute(
                select(TrainingRecord.status, func.count())
                .where(TrainingRecord.tenant_id == p.tenant_id)
                .group_by(TrainingRecord.status)
            )
        ).all()
    )
    training_overdue = await db.scalar(
        select(func.count())
        .select_from(TrainingRecord)
        .where(
            TrainingRecord.tenant_id == p.tenant_id,
            TrainingRecord.status == "pending",
            TrainingRecord.due_date < today,
        )
    )
    open_orders = await db.scalar(
        select(func.count())
        .select_from(ChangeOrder)
        .where(
            ChangeOrder.tenant_id == p.tenant_id,
            ChangeOrder.status.in_(("draft", "in_review", "approved")),
        )
    )
    return {
        "documents": {
            "draft": counts.get("draft", 0),
            "in_review": counts.get("in_review", 0),
            "effective": counts.get("effective", 0),
            "obsolete": counts.get("obsolete", 0),
        },
        "reviews_due": int(due_soon or 0),
        "open_change_orders": int(open_orders or 0),
        "training": {
            "pending": training_counts.get("pending", 0),
            "acknowledged": training_counts.get("acknowledged", 0),
            "overdue": int(training_overdue or 0),
        },
        "my_tasks": await _task_views(db, my_tasks),
        "my_training": await _training_views(
            db,
            list(
                await db.scalars(
                    select(TrainingRecord)
                    .where(
                        TrainingRecord.tenant_id == p.tenant_id,
                        TrainingRecord.user_id == p.user_id,
                        TrainingRecord.status == "pending",
                    )
                    .order_by(TrainingRecord.due_date)
                )
            ),
        ),
    }


@router.get("/people")
async def people(db: D, p: P) -> dict[str, Any]:
    """People and roles to assign reviews, approvals and training to."""
    from flowforge.platform.models import User

    rows = await db.execute(
        select(User.id, User.display_name, User.email)
        .where(User.tenant_id == p.tenant_id, User.is_active.is_(True), User.is_deleted.is_(False))
        .order_by(User.display_name)
    )
    return {
        "people": [{"id": str(r[0]), "name": r[1], "email": r[2]} for r in rows],
        "roles": await svc.role_names(db, p.tenant_id),
        "me": str(p.user_id),
    }


@router.get("/types")
async def list_types(db: D, p: P) -> list[dict[str, Any]]:
    rows = await svc.ensure_types(db, p.tenant_id, p.user_id)
    await db.commit()
    return [_type_view(t) for t in rows]


class TypeIn(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9-]+$")
    name: str = Field(min_length=1, max_length=120)
    prefix: str = Field(min_length=1, max_length=12, pattern=r"^[A-Za-z0-9]+$")
    review_months: int = Field(default=12, ge=1, le=120)
    training_required: bool = True
    retention_years: int = Field(default=15, ge=1, le=100)


class TypeChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    review_months: int | None = Field(default=None, ge=1, le=120)
    training_required: bool | None = None
    retention_years: int | None = Field(default=None, ge=1, le=100)
    is_active: bool | None = None


@router.post("/types", status_code=201)
async def create_type(body: TypeIn, db: D, p: P) -> dict[str, Any]:
    """Add a document type with its own number prefix."""
    await svc.ensure_types(db, p.tenant_id, p.user_id)
    row = DocumentType(
        tenant_id=p.tenant_id,
        code=body.code.upper(),
        name=body.name.strip(),
        prefix=body.prefix.upper(),
        review_months=body.review_months,
        training_required=body.training_required,
        retention_years=body.retention_years,
    )
    db.add(row)
    await db.flush()
    await record_change(
        db, p.tenant_id, p.user_id, "created", "dc_document_type", str(row.id), {"code": row.code}
    )
    await db.commit()
    return _type_view(row)


@router.put("/types/{type_id}")
async def update_type(type_id: UUID, body: TypeChange, db: D, p: P) -> dict[str, Any]:
    """Change a document type (its number prefix never changes)."""
    row = await db.scalar(
        select(DocumentType).where(
            DocumentType.id == type_id, DocumentType.tenant_id == p.tenant_id
        )
    )
    if row is None:
        raise HTTPException(404, "Document type not found")
    changes = body.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(row, key, value)
    await record_change(
        db, p.tenant_id, p.user_id, "updated", "dc_document_type", str(row.id), changes
    )
    await db.commit()
    return _type_view(row)


# ------------------------------------------------------------------ documents
@router.get("/documents")
async def list_documents(
    db: D,
    p: P,
    q: Annotated[str | None, Query(max_length=200)] = None,
    type_id: UUID | None = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
    owner_id: UUID | None = None,
    category: Annotated[str | None, Query(max_length=120)] = None,
    review_due: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    """Search and filter controlled documents (number, title, description, category or text)."""
    if await svc.promote_due(db, p.tenant_id):
        await db.commit()
    statement = select(ControlledDocument).where(ControlledDocument.tenant_id == p.tenant_id)
    if q and q.strip():
        pattern = _like(q)
        statement = statement.where(
            or_(
                ControlledDocument.number.ilike(pattern),
                ControlledDocument.title.ilike(pattern),
                ControlledDocument.description.ilike(pattern),
                ControlledDocument.category.ilike(pattern),
                exists().where(
                    and_(
                        Revision.document_id == ControlledDocument.id,
                        Revision.status.in_(("draft", "in_review", "approved", "effective")),
                        Revision.content.ilike(pattern),
                    )
                ),
            )
        )
    if type_id:
        statement = statement.where(ControlledDocument.type_id == type_id)
    if status:
        statement = statement.where(ControlledDocument.status == status)
    if owner_id:
        statement = statement.where(ControlledDocument.owner_user_id == owner_id)
    if category:
        statement = statement.where(ControlledDocument.category == category)
    if review_due:
        statement = statement.where(
            ControlledDocument.status == "effective",
            ControlledDocument.next_review_date <= svc.today() + timedelta(days=30),
        )
    total = await db.scalar(select(func.count()).select_from(statement.subquery()))
    docs = list(await db.scalars(statement.order_by(ControlledDocument.number).limit(limit)))
    ids = [d.id for d in docs]
    revisions = list(
        await db.scalars(
            select(Revision)
            .where(Revision.document_id.in_(ids))
            .order_by(Revision.major, Revision.minor)
        )
    )
    latest: dict[UUID, Revision] = {}
    by_id: dict[UUID, Revision] = {}
    for r in revisions:
        latest[r.document_id] = r
        by_id[r.id] = r
    types = await _types(db, p)
    people = await svc.names(db, {d.owner_user_id for d in docs})
    categories = sorted(
        c
        for c in await db.scalars(
            select(ControlledDocument.category)
            .where(
                ControlledDocument.tenant_id == p.tenant_id,
                ControlledDocument.category.is_not(None),
            )
            .distinct()
        )
        if c
    )
    return {
        "total": int(total or 0),
        "items": [
            _doc_view(
                d,
                types,
                people,
                by_id.get(d.effective_revision_id) if d.effective_revision_id else None,
                latest.get(d.id),
            )
            for d in docs
        ],
        "categories": categories,
    }


class DocumentIn(BaseModel):
    type_id: UUID
    title: str = Field(min_length=1, max_length=255)
    category: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    owner_id: UUID | None = None
    origin: Literal["internal", "external"] = "internal"
    external_source: str | None = Field(default=None, max_length=255)
    content: str = Field(default="", max_length=1_000_000)
    review_months: int | None = Field(default=None, ge=1, le=120)


@router.post("/documents", status_code=201)
async def create_document(body: DocumentIn, db: D, p: P) -> dict[str, Any]:
    """Create a controlled document (numbered by its type) with a first draft, version 1.0."""
    types = await _types(db, p)
    doc_type = types.get(body.type_id)
    if doc_type is None or not doc_type.is_active:
        raise HTTPException(422, "Choose an active document type")
    owner = body.owner_id or p.user_id
    await svc.active_user(db, p.tenant_id, owner)
    origin = "external" if doc_type.code == svc.EXTERNAL_TYPE else body.origin
    if origin == "external" and not (body.external_source or "").strip():
        raise HTTPException(
            422, "Say where an external document comes from (publisher, standard or supplier)"
        )
    doc = ControlledDocument(
        tenant_id=p.tenant_id,
        number=await svc.next_document_number(db, p.tenant_id, doc_type),
        title=body.title.strip(),
        type_id=doc_type.id,
        category=(body.category or "").strip() or None,
        description=(body.description or "").strip() or None,
        origin=origin,
        external_source=(body.external_source or "").strip() or None,
        owner_user_id=owner,
        status="draft",
        review_months=body.review_months or doc_type.review_months,
        created_by=p.user_id,
    )
    db.add(doc)
    await db.flush()
    revision = Revision(
        tenant_id=p.tenant_id,
        document_id=doc.id,
        major=1,
        minor=0,
        status="draft",
        title=doc.title,
        content=body.content,
        content_hash=svc.content_hash(body.content),
        change_reason="New document",
        created_by=p.user_id,
    )
    db.add(revision)
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "created",
        "dc_document",
        str(doc.id),
        {"number": doc.number, "title": doc.title, "type": doc_type.code},
    )
    await db.commit()
    people = await svc.names(db, {owner})
    return _doc_view(doc, types, people, None, revision)


async def _activity(db: AsyncSession, p: Principal, ids: set[str]) -> list[dict[str, Any]]:
    rows = list(
        await db.scalars(
            select(AuditEntry)
            .where(AuditEntry.tenant_id == p.tenant_id, AuditEntry.resource_id.in_(ids))
            .order_by(AuditEntry.occurred_at.desc())
            .limit(200)
        )
    )
    people = await svc.names(db, {r.actor_user_id for r in rows})
    return [
        {
            "at": _iso(r.occurred_at),
            "who": people.get(r.actor_user_id, "system") if r.actor_user_id else "system",
            "action": r.action,
            "record_type": r.resource_type,
            "record_id": r.resource_id,
            "details": r.payload,
        }
        for r in rows
    ]


@router.get("/documents/{document_id}")
async def get_document(document_id: UUID, db: D, p: P) -> dict[str, Any]:
    """A document with every revision, links, training and its activity."""
    if await svc.promote_due(db, p.tenant_id):
        await db.commit()
    doc = await _document(db, p, document_id)
    revisions = list(
        await db.scalars(
            select(Revision)
            .where(Revision.document_id == doc.id)
            .order_by(Revision.major.desc(), Revision.minor.desc())
        )
    )
    links_out = list(await db.scalars(select(Link).where(Link.document_id == doc.id)))
    links_in = list(await db.scalars(select(Link).where(Link.target_document_id == doc.id)))
    related_ids = {lk.target_document_id for lk in links_out if lk.target_document_id} | {
        lk.document_id for lk in links_in
    }
    related = {
        d.id: d
        for d in await db.scalars(
            select(ControlledDocument).where(ControlledDocument.id.in_(related_ids))
        )
    }
    requirements = list(
        await db.scalars(
            select(TrainingRequirement).where(TrainingRequirement.document_id == doc.id)
        )
    )
    roles = {r["id"]: r["name"] for r in await svc.role_names(db, p.tenant_id)}
    training = list(
        await db.scalars(
            select(TrainingRecord)
            .where(TrainingRecord.document_id == doc.id, TrainingRecord.status != "cancelled")
            .order_by(TrainingRecord.created_at.desc())
        )
    )
    reviews = list(
        await db.scalars(
            select(PeriodicReview)
            .where(PeriodicReview.document_id == doc.id)
            .order_by(PeriodicReview.created_at.desc())
        )
    )
    people = await svc.names(
        db,
        {doc.owner_user_id, doc.created_by}
        | {r.created_by for r in revisions}
        | {r.user_id for r in requirements if r.user_id}
        | {r.reviewed_by for r in reviews},
    )
    types = await _types(db, p)
    effective = next((r for r in revisions if r.id == doc.effective_revision_id), None)
    task_ids = {
        str(t)
        for t in await db.scalars(
            select(Task.id).where(Task.revision_id.in_([r.id for r in revisions]))
        )
    }
    return {
        "document": _doc_view(doc, types, people, effective, revisions[0] if revisions else None),
        "revisions": [_revision_view(r, people) for r in revisions],
        "links": [
            {
                "id": str(lk.id),
                "direction": "out",
                "relation": lk.relation,
                "document_id": str(lk.target_document_id) if lk.target_document_id else None,
                "label": (
                    _doc_label(related[lk.target_document_id])
                    if lk.target_document_id in related
                    else f"{lk.target_type}: {lk.target_ref}"
                ),
                "target_type": lk.target_type,
                "target_ref": lk.target_ref,
                "note": lk.note,
            }
            for lk in links_out
        ]
        + [
            {
                "id": str(lk.id),
                "direction": "in",
                "relation": lk.relation,
                "document_id": str(lk.document_id),
                "label": f"{related[lk.document_id].number} {related[lk.document_id].title}"
                if lk.document_id in related
                else "",
                "target_type": None,
                "target_ref": None,
                "note": lk.note,
            }
            for lk in links_in
        ],
        "training_requirements": [
            {
                "id": str(r.id),
                "user_id": str(r.user_id) if r.user_id else None,
                "role_id": str(r.role_id) if r.role_id else None,
                "who": people.get(r.user_id, "") if r.user_id else roles.get(str(r.role_id), ""),
                "kind": "person" if r.user_id else "role",
                "due_days": r.due_days,
            }
            for r in requirements
        ],
        "training": await _training_views(db, training),
        "periodic_reviews": [
            {
                "id": str(r.id),
                "reviewed_by": people.get(r.reviewed_by, ""),
                "outcome": r.outcome,
                "note": r.note,
                "next_review_date": _iso(r.next_review_date),
                "at": _iso(r.created_at),
            }
            for r in reviews
        ],
        "activity": await _activity(
            db, p, {str(doc.id)} | {str(r.id) for r in revisions} | task_ids
        ),
    }


@router.get("/documents/{document_id}/export")
async def export_document(document_id: UUID, db: D, p: P) -> Response:
    """A complete copy of the document record (every revision's text, files, reviews,
    approvals with their electronic signatures, training and activity) as JSON, for
    inspection (21 CFR 11.10(b), ISO 13485 4.2.5)."""
    record = await get_document(document_id, db, p)
    revisions = list(
        await db.scalars(
            select(Revision)
            .where(Revision.document_id == document_id)
            .order_by(Revision.major, Revision.minor)
        )
    )
    full = []
    for r in revisions:
        tasks = list(
            await db.scalars(
                select(Task)
                .where(
                    or_(
                        Task.revision_id == r.id,
                        and_(
                            Task.change_order_id.is_not(None),
                            Task.change_order_id == r.change_order_id,
                        ),
                    )
                )
                .order_by(Task.round, Task.created_at)
            )
        )
        comments = list(
            await db.scalars(
                select(Comment).where(Comment.revision_id == r.id).order_by(Comment.created_at)
            )
        )
        full.append(
            _revision_view(r, await svc.names(db, {r.created_by}))
            | {
                "content": r.content,
                "files": [
                    file_view(a) | {"checksum_sha256": a.checksum}
                    for a in await _files(db, p, r.id)
                ],
                "tasks": await _task_views(db, tasks),
                "signatures": await _signatures(
                    db, {t.signature_id for t in tasks if t.signature_id}
                ),
                "comments": await _comment_views(db, comments),
            }
        )
    record["revisions"] = full
    record["exported_at"] = svc.now().isoformat()
    await record_change(db, p.tenant_id, p.user_id, "exported", "dc_document", str(document_id))
    await db.commit()
    number = record["document"]["number"]
    return Response(
        content=json.dumps(record, indent=2, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{number}-record.json"'},
    )


class DocumentChange(BaseModel):
    category: str | None = Field(default=None, max_length=120)
    external_source: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    owner_id: UUID | None = None
    review_months: int | None = Field(default=None, ge=1, le=120)


@router.put("/documents/{document_id}")
async def update_document(document_id: UUID, body: DocumentChange, db: D, p: P) -> dict[str, Any]:
    """Change a document's category, description, owner or review interval (the title
    changes through a revision)."""
    doc = await _document(db, p, document_id)
    changes: dict[str, Any] = {}
    if body.owner_id is not None and body.owner_id != doc.owner_user_id:
        await svc.active_user(db, p.tenant_id, body.owner_id)
        changes["owner_id"] = [str(doc.owner_user_id), str(body.owner_id)]
        doc.owner_user_id = body.owner_id
    if body.category is not None and (body.category.strip() or None) != doc.category:
        changes["category"] = [doc.category, body.category.strip() or None]
        doc.category = body.category.strip() or None
    if (
        body.external_source is not None
        and (body.external_source.strip() or None) != doc.external_source
    ):
        changes["external_source"] = [doc.external_source, body.external_source.strip() or None]
        doc.external_source = body.external_source.strip() or None
    if body.description is not None and (body.description.strip() or None) != doc.description:
        changes["description"] = "changed"
        doc.description = body.description.strip() or None
    if body.review_months is not None and body.review_months != doc.review_months:
        changes["review_months"] = [doc.review_months, body.review_months]
        doc.review_months = body.review_months
        if doc.status == "effective" and doc.effective_revision_id:
            effective = await db.get(Revision, doc.effective_revision_id)
            start = effective.effective_date if effective and effective.effective_date else None
            doc.next_review_date = svc.add_months(start or svc.today(), body.review_months)
    if changes:
        await record_change(
            db, p.tenant_id, p.user_id, "updated", "dc_document", str(doc.id), changes
        )
    await db.commit()
    return {"id": str(doc.id), "changed": sorted(changes)}


class RevisionStart(BaseModel):
    level: Literal["major", "minor"] = "minor"
    change_reason: str = Field(min_length=1, max_length=1000)
    change_summary: str | None = Field(default=None, max_length=1000)


async def _copy_files(db: AsyncSession, p: Principal, source: UUID, target: UUID) -> None:
    for attachment in await _files(db, p, source):
        data = await db.scalar(select(Attachment.content).where(Attachment.id == attachment.id))
        await store_file(
            db,
            p,
            section=SECTION,
            filename=attachment.filename,
            data=data or b"",
            record_type=FILE_RECORD,
            record_id=str(target),
            note=attachment.note,
        )


@router.post("/documents/{document_id}/revisions", status_code=201)
async def start_revision(document_id: UUID, body: RevisionStart, db: D, p: P) -> dict[str, Any]:
    """Start a new draft revision (major or minor) from the effective one."""
    doc = await _document(db, p, document_id)
    base = doc.effective_revision_id or (
        latest.id if (latest := await svc.latest_revision(db, doc.id)) else None
    )
    revision = await svc.new_revision(
        db,
        doc,
        p.user_id,
        level=body.level,
        change_reason=body.change_reason,
        change_summary=body.change_summary,
    )
    if base:
        await _copy_files(db, p, base, revision.id)
    await db.commit()
    return _revision_view(revision, await svc.names(db, {revision.created_by}))


class ObsoleteIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


@router.post("/documents/{document_id}/obsolete")
async def obsolete_document(
    document_id: UUID, body: ObsoleteIn, request: Request, db: D, p: P
) -> dict[str, Any]:
    """Retire a document (signed): its effective revision becomes obsolete."""
    doc = await _document(db, p, document_id)
    await svc.ensure_not_pending_import(db, doc)
    signature = await _signed(request, p, "documents", str(document_id), "void")
    await svc.obsolete(db, p.tenant_id, p.user_id, doc, body.reason)
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "signed",
        "dc_document",
        str(doc.id),
        {"signature_id": str(signature), "meaning": "Made obsolete"},
    )
    await db.commit()
    return {"id": str(doc.id), "status": doc.status}


class PeriodicReviewIn(BaseModel):
    outcome: Literal["no_change", "revise"]
    note: str | None = Field(default=None, max_length=2000)
    change_reason: str | None = Field(default=None, max_length=1000)


@router.post("/documents/{document_id}/periodic-review", status_code=201)
async def periodic_review(document_id: UUID, body: PeriodicReviewIn, db: D, p: P) -> dict[str, Any]:
    """Record a periodic review: still correct (next review scheduled), or needs revising
    (a new draft revision is started)."""
    doc = await _document(db, p, document_id)
    await svc.ensure_not_pending_import(db, doc)
    if doc.status != "effective":
        raise HTTPException(409, "Only an effective document has periodic reviews")
    next_date = svc.add_months(svc.today(), doc.review_months)
    review = PeriodicReview(
        tenant_id=p.tenant_id,
        document_id=doc.id,
        reviewed_by=p.user_id,
        outcome=body.outcome,
        note=(body.note or "").strip() or None,
        next_review_date=next_date,
    )
    db.add(review)
    doc.next_review_date = next_date
    revision_id = None
    if body.outcome == "revise":
        base = doc.effective_revision_id
        revision = await svc.new_revision(
            db,
            doc,
            p.user_id,
            level="minor",
            change_reason=body.change_reason or f"Periodic review: {body.note or 'revise'}",
        )
        if base:
            await _copy_files(db, p, base, revision.id)
        revision_id = str(revision.id)
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "periodic_review",
        "dc_document",
        str(doc.id),
        {"outcome": body.outcome, "note": review.note, "next_review_date": next_date.isoformat()},
    )
    await db.commit()
    return {
        "id": str(review.id),
        "next_review_date": next_date.isoformat(),
        "revision_id": revision_id,
    }


@router.get("/reviews-due")
async def reviews_due(
    db: D, p: P, days: Annotated[int, Query(ge=0, le=365)] = 30
) -> list[dict[str, Any]]:
    """Effective documents whose periodic review is due within `days` (or overdue)."""
    docs = list(
        await db.scalars(
            select(ControlledDocument)
            .where(
                ControlledDocument.tenant_id == p.tenant_id,
                ControlledDocument.status == "effective",
                ControlledDocument.next_review_date <= svc.today() + timedelta(days=days),
            )
            .order_by(ControlledDocument.next_review_date)
        )
    )
    types = await _types(db, p)
    people = await svc.names(db, {d.owner_user_id for d in docs})
    return [_doc_view(d, types, people) for d in docs]


# ------------------------------------------------------------------ links
class LinkIn(BaseModel):
    relation: Literal["references", "related", "implements", "parent", "child"] = "references"
    target_document_id: UUID | None = None
    target_type: str | None = Field(default=None, max_length=60)
    target_ref: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=500)


@router.post("/documents/{document_id}/links", status_code=201)
async def add_link(document_id: UUID, body: LinkIn, db: D, p: P) -> dict[str, Any]:
    """Link a document to another document or to any other record (a product, a CAPA...)."""
    doc = await _document(db, p, document_id)
    if body.target_document_id:
        if body.target_document_id == doc.id:
            raise HTTPException(422, "A document cannot link to itself")
        await _document(db, p, body.target_document_id)
    elif not ((body.target_type or "").strip() and (body.target_ref or "").strip()):
        raise HTTPException(422, "Choose a document, or give the record type and reference")
    link = Link(
        tenant_id=p.tenant_id,
        document_id=doc.id,
        relation=body.relation,
        target_document_id=body.target_document_id,
        target_type=None if body.target_document_id else (body.target_type or "").strip(),
        target_ref=None if body.target_document_id else (body.target_ref or "").strip(),
        note=(body.note or "").strip() or None,
        created_by=p.user_id,
    )
    db.add(link)
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "linked",
        "dc_document",
        str(doc.id),
        {
            "link_id": str(link.id),
            "relation": link.relation,
            "target": str(link.target_document_id or f"{link.target_type}:{link.target_ref}"),
        },
    )
    await db.commit()
    return {"id": str(link.id)}


@router.delete("/links/{link_id}", status_code=204)
async def remove_link(link_id: UUID, db: D, p: P) -> None:
    """Remove a link between a document and another record."""
    link = await db.scalar(select(Link).where(Link.id == link_id, Link.tenant_id == p.tenant_id))
    if link is None:
        raise HTTPException(404, "Link not found")
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "unlinked",
        "dc_document",
        str(link.document_id),
        {
            "link_id": str(link.id),
            "relation": link.relation,
            "target": str(link.target_document_id or f"{link.target_type}:{link.target_ref}"),
            "note": link.note,
        },
    )
    await db.delete(link)
    await db.commit()


# ------------------------------------------------------------------ revisions
@router.get("/revisions/{revision_id}")
async def get_revision(revision_id: UUID, db: D, p: P) -> dict[str, Any]:
    """A revision: its text, files, review and approval assignments, comments, signatures
    and what changed since the effective (or previous) version."""
    revision = await _revision(db, p, revision_id)
    doc = await _document(db, p, revision.document_id)
    tasks = list(
        await db.scalars(
            select(Task)
            .where(Task.revision_id == revision.id)
            .order_by(Task.round.desc(), Task.kind.desc(), Task.created_at)
        )
    )
    if revision.change_order_id:
        tasks += list(
            await db.scalars(
                select(Task)
                .where(Task.change_order_id == revision.change_order_id)
                .order_by(Task.round.desc(), Task.kind.desc(), Task.created_at)
            )
        )
    comments = list(
        await db.scalars(
            select(Comment).where(Comment.revision_id == revision.id).order_by(Comment.created_at)
        )
    )
    people = await svc.names(db, {revision.created_by})
    compare = await _compare_base(db, revision)
    order = (
        await db.get(ChangeOrder, revision.change_order_id) if revision.change_order_id else None
    )
    return {
        "revision": _revision_view(revision, people) | {"content": revision.content},
        "document": {"id": str(doc.id), "number": doc.number, "status": doc.status},
        "change_order": {"id": str(order.id), "number": order.number, "status": order.status}
        if order
        else None,
        "files": [file_view(a) for a in await _files(db, p, revision.id)],
        "tasks": await _task_views(db, tasks),
        "comments": await _comment_views(db, comments),
        "signatures": await _signatures(db, {t.signature_id for t in tasks if t.signature_id}),
        "redline": _redline_view(revision, compare),
    }


async def _compare_base(db: AsyncSession, revision: Revision) -> Revision | None:
    """What a revision is compared with: the version before it."""
    return await db.scalar(
        select(Revision)
        .where(
            Revision.document_id == revision.document_id,
            Revision.id != revision.id,
            Revision.status.in_(("effective", "superseded", "obsolete")),
            or_(
                Revision.major < revision.major,
                and_(Revision.major == revision.major, Revision.minor < revision.minor),
            ),
        )
        .order_by(Revision.major.desc(), Revision.minor.desc())
        .limit(1)
    )


def _redline_view(revision: Revision, base: Revision | None) -> dict[str, Any]:
    diff = svc.redline(base.content if base else "", revision.content)
    fields = []
    if base and base.title != revision.title:
        fields.append({"field": "title", "before": base.title, "after": revision.title})
    return {
        "against": base.label if base else None,
        "against_id": str(base.id) if base else None,
        "fields": fields,
        **diff,
    }


@router.get("/revisions/{revision_id}/redline")
async def revision_redline(
    revision_id: UUID, db: D, p: P, against: UUID | None = None
) -> dict[str, Any]:
    """What changed between this revision and another one (default: the version before)."""
    revision = await _revision(db, p, revision_id)
    base = await _revision(db, p, against) if against else await _compare_base(db, revision)
    if base is not None and base.document_id != revision.document_id:
        raise HTTPException(422, "Compare versions of the same document")
    return _redline_view(revision, base)


class RevisionChange(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    content: str | None = Field(default=None, max_length=1_000_000)
    change_summary: str | None = Field(default=None, max_length=1000)
    change_reason: str | None = Field(default=None, max_length=1000)
    effective_date: date | None = None
    clear_effective_date: bool = False


@router.put("/revisions/{revision_id}")
async def update_revision(revision_id: UUID, body: RevisionChange, db: D, p: P) -> dict[str, Any]:
    """Edit a draft revision's title, text, change summary, reason or effective date."""
    revision = await _revision(db, p, revision_id)
    svc.require_draft(revision)
    changed: list[str] = []
    if body.title is not None and body.title.strip() != revision.title:
        revision.title = body.title.strip()
        changed.append("title")
    if body.content is not None and body.content != revision.content:
        revision.content = body.content
        revision.content_hash = svc.content_hash(body.content)
        changed.append("content")
    for name in ("change_summary", "change_reason"):
        value = getattr(body, name)
        if value is not None and (value.strip() or None) != getattr(revision, name):
            setattr(revision, name, value.strip() or None)
            changed.append(name)
    if body.clear_effective_date and revision.effective_date is not None:
        revision.effective_date = None
        changed.append("effective_date")
    elif body.effective_date is not None and body.effective_date != revision.effective_date:
        if body.effective_date < svc.today():
            raise HTTPException(422, "The effective date cannot be in the past")
        revision.effective_date = body.effective_date
        changed.append("effective_date")
    if changed:
        await record_change(
            db,
            p.tenant_id,
            p.user_id,
            "edited",
            "dc_revision",
            str(revision.id),
            {"fields": changed, "version": revision.label, "content_hash": revision.content_hash},
        )
    await db.commit()
    return {"id": str(revision.id), "changed": changed}


@router.post("/revisions/{revision_id}/files", status_code=201)
async def upload_revision_file(
    revision_id: UUID,
    db: D,
    p: P,
    file: Annotated[UploadFile, File(description="The file to attach to this draft")],
    note: Annotated[str | None, Form(max_length=500)] = None,
) -> dict[str, Any]:
    """Attach a file (the controlled source, a PDF rendition, a form...) to a draft."""
    revision = await _revision(db, p, revision_id)
    svc.require_draft(revision)
    data = await file.read(settings.upload_max_bytes + 1)
    attachment = await store_file(
        db,
        p,
        section=SECTION,
        filename=file.filename or "upload",
        data=data,
        record_type=FILE_RECORD,
        record_id=str(revision.id),
        note=note,
    )
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "file_attached",
        "dc_revision",
        str(revision.id),
        {"file_id": str(attachment.id), "filename": attachment.filename},
    )
    await db.commit()
    return file_view(attachment)


@router.delete("/revisions/{revision_id}/files/{file_id}", status_code=204)
async def remove_revision_file(revision_id: UUID, file_id: UUID, db: D, p: P) -> None:
    """Remove a file from a draft revision."""
    revision = await _revision(db, p, revision_id)
    svc.require_draft(revision)
    attachment = next((a for a in await _files(db, p, revision.id) if a.id == file_id), None)
    if attachment is None:
        raise HTTPException(404, "File not found on this revision")
    attachment.is_deleted = True
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "file_removed",
        "dc_revision",
        str(revision.id),
        {"file_id": str(attachment.id), "filename": attachment.filename},
    )
    await db.commit()


class RouteIn(BaseModel):
    reviewers: list[UUID] = Field(default_factory=list, max_length=20)
    approvers: list[UUID] = Field(min_length=1, max_length=20)
    due_date: date | None = None


@router.post("/revisions/{revision_id}/submit")
async def submit_revision(revision_id: UUID, body: RouteIn, db: D, p: P) -> dict[str, Any]:
    """Send a draft for review and approval."""
    revision = await _revision(db, p, revision_id)
    svc.require_draft(revision)
    if revision.change_order_id:
        raise HTTPException(409, "This revision is part of a change order; submit the change order")
    if not (revision.change_reason or "").strip():
        raise HTTPException(422, "Say why the document is changing before submitting")
    doc = await _document(db, p, revision.document_id)
    await svc.ensure_not_pending_import(db, doc)
    tasks = await svc.assign(
        db,
        p.tenant_id,
        p.user_id,
        author=revision.created_by,
        reviewers=body.reviewers,
        approvers=body.approvers,
        due_date=body.due_date,
        revision_id=revision.id,
        subject=f"{doc.number} v{revision.label} {revision.title}",
    )
    revision.status = "in_review"
    revision.submitted_at = svc.now()
    if doc.status == "draft":
        doc.status = "in_review"
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "submitted",
        "dc_revision",
        str(revision.id),
        {
            "version": revision.label,
            "reviewers": [str(r) for r in body.reviewers],
            "approvers": [str(a) for a in body.approvers],
            "due_date": _iso(body.due_date),
        },
    )
    await db.commit()
    return {"id": str(revision.id), "status": revision.status, "tasks": len(tasks)}


@router.post("/revisions/{revision_id}/withdraw")
async def withdraw_revision(revision_id: UUID, db: D, p: P) -> dict[str, Any]:
    """Take a revision back out of review (to draft), or discard a draft (withdrawn)."""
    revision = await _revision(db, p, revision_id)
    if revision.change_order_id and revision.status == "in_review":
        raise HTTPException(
            409, "This revision is part of a change order; withdraw the change order"
        )
    if revision.status == "in_review":
        await svc.close_open_tasks(db, revision_id=revision.id)
        revision.status = "draft"
        revision.submitted_at = None
        action = "withdrawn_from_review"
    elif revision.status == "draft":
        if revision.change_order_id:
            raise HTTPException(409, "Remove this revision from its change order first")
        revision.status = "withdrawn"
        action = "discarded"
    else:
        raise HTTPException(409, f"Version {revision.label} is {revision.status}")
    doc = await _document(db, p, revision.document_id)
    if doc.status == "in_review" or (doc.status == "draft" and revision.status == "withdrawn"):
        doc.status = "effective" if doc.effective_revision_id else "draft"
    await record_change(db, p.tenant_id, p.user_id, action, "dc_revision", str(revision.id))
    await db.commit()
    return {"id": str(revision.id), "status": revision.status}


@router.post("/revisions/{revision_id}/release")
async def release_revision(revision_id: UUID, request: Request, db: D, p: P) -> dict[str, Any]:
    """Make an approved revision effective now, before its planned effective date (signed)."""
    revision = await _revision(db, p, revision_id)
    if revision.status != "approved":
        raise HTTPException(409, f"Version {revision.label} is {revision.status}, not approved")
    signature = await _signed(request, p, "revisions", str(revision.id), "release")
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "signed",
        "dc_revision",
        str(revision.id),
        {
            "signature_id": str(signature),
            "meaning": "Released",
            "content_hash": revision.content_hash,
        },
    )
    revision.effective_date = svc.today()
    assigned = await svc.make_effective(db, p.tenant_id, p.user_id, revision)
    if revision.change_order_id:
        order = await db.get(ChangeOrder, revision.change_order_id)
        if order is not None:
            await svc._maybe_implemented(db, p.tenant_id, p.user_id, order)
    await db.commit()
    return {"id": str(revision.id), "status": revision.status, "training_assigned": assigned}


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


@router.post("/revisions/{revision_id}/comments", status_code=201)
async def comment_revision(revision_id: UUID, body: CommentIn, db: D, p: P) -> dict[str, Any]:
    """Comment on a revision (review discussion)."""
    revision = await _revision(db, p, revision_id)
    comment = Comment(
        tenant_id=p.tenant_id,
        revision_id=revision.id,
        author_user_id=p.user_id,
        body=body.body.strip(),
    )
    db.add(comment)
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "commented",
        "dc_revision",
        str(revision.id),
        {"comment_id": str(comment.id)},
    )
    await db.commit()
    return {"id": str(comment.id)}


@router.post("/comments/{comment_id}/resolve")
async def resolve_comment(comment_id: UUID, db: D, p: P) -> dict[str, Any]:
    """Mark a review comment as resolved."""
    comment = await db.scalar(
        select(Comment).where(Comment.id == comment_id, Comment.tenant_id == p.tenant_id)
    )
    if comment is None:
        raise HTTPException(404, "Comment not found")
    comment.resolved = True
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "comment_resolved",
        "dc_revision" if comment.revision_id else "dc_change_order",
        str(comment.revision_id or comment.change_order_id),
        {"comment_id": str(comment.id)},
    )
    await db.commit()
    return {"id": str(comment.id), "resolved": True}


# ------------------------------------------------------------------ assignments
@router.get("/tasks")
async def list_tasks(
    db: D,
    p: P,
    mine: bool = True,
    status: Annotated[str | None, Query(max_length=12)] = "pending",
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[dict[str, Any]]:
    """Review and approval assignments (mine by default, open ones by default)."""
    statement = select(Task).where(Task.tenant_id == p.tenant_id)
    if mine:
        statement = statement.where(Task.assignee_user_id == p.user_id)
    if status == "open":
        statement = statement.where(Task.status.in_(svc.OPEN_TASK))
    elif status:
        statement = statement.where(Task.status == status)
    rows = list(
        await db.scalars(
            statement.order_by(Task.due_date.nulls_last(), Task.created_at.desc()).limit(limit)
        )
    )
    return await _task_views(db, rows)


async def _decision_signature(request: Request, p: Principal, task: Task, action: str) -> UUID:
    """Check who may decide, then demand the decider's electronic signature."""
    if task.kind == "approval" and APPROVE not in getattr(request.state, "permissions", set()):
        raise HTTPException(403, f"Missing permission: {APPROVE}")
    if task.assignee_user_id != p.user_id:
        raise HTTPException(403, "Only the person it is assigned to can decide it")
    if task.status != "pending":
        raise HTTPException(
            409,
            "This assignment is waiting for the reviews to finish"
            if task.status == "waiting"
            else f"This assignment is already {task.status}",
        )
    return await _signed(request, p, "tasks", str(task.id), action)


class DecisionIn(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)


@router.post("/tasks/{task_id}/approve")
async def approve_task(
    task_id: UUID, body: DecisionIn, request: Request, db: D, p: P
) -> dict[str, Any]:
    """Approve (approvers) or accept (reviewers); every decision is electronically signed."""
    task = await _task(db, p, task_id)
    signature = await _decision_signature(request, p, task, "approve")
    result = await svc.decide(
        db, p.tenant_id, p.user_id, task, approve=True, comment=body.comment, signature_id=signature
    )
    await db.commit()
    return result


@router.post("/tasks/{task_id}/reject")
async def reject_task(
    task_id: UUID, body: DecisionIn, request: Request, db: D, p: P
) -> dict[str, Any]:
    """Ask for changes (signed): the revision (or change order) goes back to draft."""
    task = await _task(db, p, task_id)
    if not (body.comment or "").strip():
        raise HTTPException(422, "Say what needs to change")
    signature = await _decision_signature(request, p, task, "reject")
    result = await svc.decide(
        db,
        p.tenant_id,
        p.user_id,
        task,
        approve=False,
        comment=body.comment,
        signature_id=signature,
    )
    await db.commit()
    return result


class ReassignIn(BaseModel):
    assignee_id: UUID
    due_date: date | None = None


@router.post("/tasks/{task_id}/reassign")
async def reassign_task(task_id: UUID, body: ReassignIn, db: D, p: P) -> dict[str, Any]:
    """Give an open review or approval to someone else (for example when someone is away)."""
    task = await _task(db, p, task_id)
    if task.status not in svc.OPEN_TASK:
        raise HTTPException(409, f"This assignment is already {task.status}")
    await svc.active_user(db, p.tenant_id, body.assignee_id)
    if task.kind == "approval":
        revision = await db.get(Revision, task.revision_id) if task.revision_id else None
        order = await db.get(ChangeOrder, task.change_order_id) if task.change_order_id else None
        author = revision.created_by if revision else order.created_by if order else None
        if body.assignee_id == author:
            if svc.own_work(author, body.assignee_id):
                raise HTTPException(409, "The author cannot approve their own work")
    before = task.assignee_user_id
    task.assignee_user_id = body.assignee_id
    if body.due_date:
        task.due_date = body.due_date
    if task.status == "pending":
        await svc.notify(
            db,
            p.tenant_id,
            body.assignee_id,
            f"Please {task.kind} a controlled document",
            "A review or approval was passed on to you.",
        )
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "reassigned",
        "dc_task",
        str(task.id),
        {"from": str(before), "to": str(body.assignee_id)},
    )
    await db.commit()
    return {"id": str(task.id), "assignee_id": str(task.assignee_user_id)}


# ------------------------------------------------------------------ change orders
def _order_view(o: ChangeOrder, people: dict[UUID, str], items: int = 0) -> dict[str, Any]:
    return {
        "id": str(o.id),
        "number": o.number,
        "title": o.title,
        "reason": o.reason,
        "impact": o.impact,
        "priority": o.priority,
        "status": o.status,
        "created_by": people.get(o.created_by, ""),
        "created_at": _iso(o.created_at),
        "submitted_at": _iso(o.submitted_at),
        "decided_at": _iso(o.decided_at),
        "implemented_at": _iso(o.implemented_at),
        "items": items,
    }


@router.get("/change-orders")
async def list_change_orders(
    db: D,
    p: P,
    status: Annotated[str | None, Query(max_length=20)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> list[dict[str, Any]]:
    """Change orders, newest first."""
    if await svc.promote_due(db, p.tenant_id):
        await db.commit()
    statement = select(ChangeOrder).where(ChangeOrder.tenant_id == p.tenant_id)
    if status:
        statement = statement.where(ChangeOrder.status == status)
    if q and q.strip():
        pattern = _like(q)
        statement = statement.where(
            or_(ChangeOrder.number.ilike(pattern), ChangeOrder.title.ilike(pattern))
        )
    orders = list(await db.scalars(statement.order_by(ChangeOrder.created_at.desc()).limit(500)))
    counts = dict(
        (
            await db.execute(
                select(ChangeOrderItem.change_order_id, func.count())
                .where(ChangeOrderItem.change_order_id.in_([o.id for o in orders]))
                .group_by(ChangeOrderItem.change_order_id)
            )
        ).all()
    )
    people = await svc.names(db, {o.created_by for o in orders})
    return [_order_view(o, people, counts.get(o.id, 0)) for o in orders]


class ChangeOrderIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    reason: str = Field(min_length=1, max_length=4000)
    impact: str | None = Field(default=None, max_length=4000)
    priority: Literal["low", "normal", "high"] = "normal"
    revision_ids: list[UUID] = Field(default_factory=list, max_length=100)


@router.post("/change-orders", status_code=201)
async def create_change_order(body: ChangeOrderIn, db: D, p: P) -> dict[str, Any]:
    """Open a change order (optionally with the draft revisions it covers)."""
    order = ChangeOrder(
        tenant_id=p.tenant_id,
        number=await svc.next_change_order_number(db, p.tenant_id),
        title=body.title.strip(),
        reason=body.reason.strip(),
        impact=(body.impact or "").strip() or None,
        priority=body.priority,
        status="draft",
        created_by=p.user_id,
    )
    db.add(order)
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "created",
        "dc_change_order",
        str(order.id),
        {"number": order.number, "title": order.title},
    )
    for revision_id in body.revision_ids:
        await _add_item(db, p, order, revision_id)
    await db.commit()
    return _order_view(order, await svc.names(db, {order.created_by}), len(body.revision_ids))


async def _add_item(db: AsyncSession, p: Principal, order: ChangeOrder, revision_id: UUID) -> None:
    if order.status != "draft":
        raise HTTPException(409, "Revisions can only be added while the change order is a draft")
    revision = await _revision(db, p, revision_id)
    svc.require_draft(revision)
    await svc.ensure_not_pending_import(db, await _document(db, p, revision.document_id))
    if revision.change_order_id and revision.change_order_id != order.id:
        raise HTTPException(
            409, f"Version {revision.label} already belongs to another change order"
        )
    if revision.change_order_id == order.id:
        return
    revision.change_order_id = order.id
    db.add(
        ChangeOrderItem(tenant_id=p.tenant_id, change_order_id=order.id, revision_id=revision.id)
    )
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "revision_added",
        "dc_change_order",
        str(order.id),
        {"revision_id": str(revision.id), "version": revision.label},
    )


@router.get("/change-orders/{order_id}")
async def get_change_order(order_id: UUID, db: D, p: P) -> dict[str, Any]:
    """A change order with its revisions (and what changed in each), assignments and comments."""
    order = await _order(db, p, order_id)
    revisions = await svc.revisions_of(db, order.id)
    docs = {
        d.id: d
        for d in await db.scalars(
            select(ControlledDocument).where(
                ControlledDocument.id.in_({r.document_id for r in revisions})
            )
        )
    }
    tasks = list(
        await db.scalars(
            select(Task)
            .where(Task.change_order_id == order.id)
            .order_by(Task.round.desc(), Task.kind.desc(), Task.created_at)
        )
    )
    comments = list(
        await db.scalars(
            select(Comment).where(Comment.change_order_id == order.id).order_by(Comment.created_at)
        )
    )
    people = await svc.names(db, {order.created_by} | {r.created_by for r in revisions})
    items = []
    for r in revisions:
        diff = svc.redline((b.content if (b := await _compare_base(db, r)) else ""), r.content)
        d = docs.get(r.document_id)
        items.append(
            _revision_view(r, people)
            | {
                "document_number": d.number if d else "",
                "added": diff["added"],
                "removed": diff["removed"],
            }
        )
    return {
        "change_order": _order_view(order, people, len(revisions)),
        "revisions": items,
        "tasks": await _task_views(db, tasks),
        "comments": await _comment_views(db, comments),
        "signatures": await _signatures(db, {t.signature_id for t in tasks if t.signature_id}),
        "activity": await _activity(db, p, {str(order.id)} | {str(t.id) for t in tasks}),
    }


class ChangeOrderChange(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    reason: str | None = Field(default=None, min_length=1, max_length=4000)
    impact: str | None = Field(default=None, max_length=4000)
    priority: Literal["low", "normal", "high"] | None = None


@router.put("/change-orders/{order_id}")
async def update_change_order(
    order_id: UUID, body: ChangeOrderChange, db: D, p: P
) -> dict[str, Any]:
    """Edit a draft change order."""
    order = await _order(db, p, order_id)
    if order.status != "draft":
        raise HTTPException(409, f"{order.number} is {order.status.replace('_', ' ')}")
    changes = body.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(order, key, value.strip() if isinstance(value, str) else value)
    if changes:
        await record_change(
            db,
            p.tenant_id,
            p.user_id,
            "updated",
            "dc_change_order",
            str(order.id),
            {"fields": sorted(changes)},
        )
    await db.commit()
    return {"id": str(order.id), "changed": sorted(changes)}


class ItemIn(BaseModel):
    revision_id: UUID


@router.post("/change-orders/{order_id}/items", status_code=201)
async def add_change_order_item(order_id: UUID, body: ItemIn, db: D, p: P) -> dict[str, Any]:
    """Add a draft revision to a change order."""
    order = await _order(db, p, order_id)
    await _add_item(db, p, order, body.revision_id)
    await db.commit()
    return {"id": str(order.id), "revision_id": str(body.revision_id)}


@router.delete("/change-orders/{order_id}/items/{revision_id}", status_code=204)
async def remove_change_order_item(order_id: UUID, revision_id: UUID, db: D, p: P) -> None:
    """Take a revision out of a draft change order."""
    order = await _order(db, p, order_id)
    if order.status != "draft":
        raise HTTPException(409, "Revisions can only be removed while the change order is a draft")
    item = await db.scalar(
        select(ChangeOrderItem).where(
            ChangeOrderItem.change_order_id == order.id,
            ChangeOrderItem.revision_id == revision_id,
        )
    )
    if item is None:
        raise HTTPException(404, "That revision is not in this change order")
    revision = await _revision(db, p, revision_id)
    revision.change_order_id = None
    await db.delete(item)
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "revision_removed",
        "dc_change_order",
        str(order.id),
        {"revision_id": str(revision_id)},
    )
    await db.commit()


@router.post("/change-orders/{order_id}/submit")
async def submit_change_order(order_id: UUID, body: RouteIn, db: D, p: P) -> dict[str, Any]:
    """Route a change order, with all its revisions, for review and approval."""
    order = await _order(db, p, order_id)
    if order.status != "draft":
        raise HTTPException(409, f"{order.number} is {order.status.replace('_', ' ')}")
    revisions = await svc.revisions_of(db, order.id)
    if not revisions:
        raise HTTPException(422, "Add at least one revision to the change order")
    for r in revisions:
        svc.require_draft(r)
    tasks = await svc.assign(
        db,
        p.tenant_id,
        p.user_id,
        author=order.created_by,
        reviewers=body.reviewers,
        approvers=body.approvers,
        due_date=body.due_date,
        change_order_id=order.id,
        subject=f"{order.number} {order.title}",
    )
    # Approving the change order approves the revisions it covers, so each revision's
    # author may not approve it either.
    for r in revisions:
        for approver in body.approvers:
            if svc.own_work(r.created_by, approver):
                raise HTTPException(
                    409, f"The author of version {r.label} cannot approve this change order"
                )
    moment = svc.now()
    for r in revisions:
        r.status = "in_review"
        r.submitted_at = moment
        doc = await db.get(ControlledDocument, r.document_id)
        if doc is not None and doc.status == "draft":
            doc.status = "in_review"
    order.status = "in_review"
    order.submitted_at = moment
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "submitted",
        "dc_change_order",
        str(order.id),
        {
            "revisions": [str(r.id) for r in revisions],
            "reviewers": [str(x) for x in body.reviewers],
            "approvers": [str(x) for x in body.approvers],
        },
    )
    await db.commit()
    return {"id": str(order.id), "status": order.status, "tasks": len(tasks)}


@router.post("/change-orders/{order_id}/withdraw")
async def withdraw_change_order(order_id: UUID, db: D, p: P) -> dict[str, Any]:
    """Take a change order back out of review (to draft)."""
    order = await _order(db, p, order_id)
    if order.status != "in_review":
        raise HTTPException(409, f"{order.number} is {order.status.replace('_', ' ')}")
    await svc.close_open_tasks(db, change_order_id=order.id)
    for r in await svc.revisions_of(db, order.id):
        r.status = "draft"
        r.submitted_at = None
        doc = await db.get(ControlledDocument, r.document_id)
        if doc is not None and doc.status == "in_review":
            doc.status = "draft"
    order.status = "draft"
    order.submitted_at = None
    await record_change(
        db, p.tenant_id, p.user_id, "withdrawn_from_review", "dc_change_order", str(order.id)
    )
    await db.commit()
    return {"id": str(order.id), "status": order.status}


@router.post("/change-orders/{order_id}/cancel")
async def cancel_change_order(order_id: UUID, db: D, p: P) -> dict[str, Any]:
    """Cancel a draft change order; its revisions stay as drafts on their documents."""
    order = await _order(db, p, order_id)
    if order.status != "draft":
        raise HTTPException(409, "Only a draft change order can be cancelled (withdraw it first)")
    for r in await svc.revisions_of(db, order.id):
        r.change_order_id = None
    items = await db.scalars(
        select(ChangeOrderItem).where(ChangeOrderItem.change_order_id == order.id)
    )
    for item in items:
        await db.delete(item)
    order.status = "cancelled"
    order.decided_at = svc.now()
    await record_change(db, p.tenant_id, p.user_id, "cancelled", "dc_change_order", str(order.id))
    await db.commit()
    return {"id": str(order.id), "status": order.status}


@router.post("/change-orders/{order_id}/comments", status_code=201)
async def comment_change_order(order_id: UUID, body: CommentIn, db: D, p: P) -> dict[str, Any]:
    """Comment on a change order."""
    order = await _order(db, p, order_id)
    comment = Comment(
        tenant_id=p.tenant_id,
        change_order_id=order.id,
        author_user_id=p.user_id,
        body=body.body.strip(),
    )
    db.add(comment)
    await db.flush()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "commented",
        "dc_change_order",
        str(order.id),
        {"comment_id": str(comment.id)},
    )
    await db.commit()
    return {"id": str(comment.id)}


# ------------------------------------------------------------------ training
async def _training_views(db: AsyncSession, rows: list[TrainingRecord]) -> list[dict[str, Any]]:
    people = await svc.names(db, {r.user_id for r in rows})
    docs = {
        d.id: d
        for d in await db.scalars(
            select(ControlledDocument).where(
                ControlledDocument.id.in_({r.document_id for r in rows})
            )
        )
    }
    revisions = {
        r.id: r
        for r in await db.scalars(
            select(Revision).where(Revision.id.in_({r.revision_id for r in rows}))
        )
    }
    today = svc.today()
    views = []
    for r in rows:
        d = docs.get(r.document_id)
        rev = revisions.get(r.revision_id)
        views.append(
            {
                "id": str(r.id),
                "document_id": str(r.document_id),
                "revision_id": str(r.revision_id),
                "number": d.number if d else "",
                "title": rev.title if rev else (d.title if d else ""),
                "version": rev.label if rev else "",
                "user_id": str(r.user_id),
                "person": people.get(r.user_id, ""),
                "status": r.status,
                "due_date": _iso(r.due_date),
                "overdue": bool(r.status == "pending" and r.due_date and r.due_date < today),
                "acknowledged_at": _iso(r.acknowledged_at),
                "signature_id": str(r.signature_id) if r.signature_id else None,
            }
        )
    return views


@router.get("/training")
async def list_training(
    db: D,
    p: P,
    mine: bool = False,
    status: Annotated[str | None, Query(max_length=14)] = None,
    document_id: UUID | None = None,
    user_id: UUID | None = None,
    overdue: bool = False,
) -> list[dict[str, Any]]:
    """Read-and-understood training records (filter by person, document, status, overdue)."""
    statement = select(TrainingRecord).where(TrainingRecord.tenant_id == p.tenant_id)
    if mine:
        statement = statement.where(TrainingRecord.user_id == p.user_id)
    elif user_id:
        statement = statement.where(TrainingRecord.user_id == user_id)
    if document_id:
        statement = statement.where(TrainingRecord.document_id == document_id)
    if status:
        statement = statement.where(TrainingRecord.status == status)
    else:
        statement = statement.where(TrainingRecord.status != "cancelled")
    if overdue:
        statement = statement.where(
            TrainingRecord.status == "pending", TrainingRecord.due_date < svc.today()
        )
    rows = list(
        await db.scalars(
            statement.order_by(TrainingRecord.status.desc(), TrainingRecord.due_date).limit(1000)
        )
    )
    return await _training_views(db, rows)


@router.post("/training/{record_id}/acknowledge")
async def acknowledge_training(record_id: UUID, request: Request, db: D, p: P) -> dict[str, Any]:
    """Confirm you have read and understood the effective revision (your own training)."""
    record = await db.scalar(
        select(TrainingRecord).where(
            TrainingRecord.id == record_id, TrainingRecord.tenant_id == p.tenant_id
        )
    )
    if record is None:
        raise HTTPException(404, "Training record not found")
    if record.user_id != p.user_id:
        raise HTTPException(403, "Only the person being trained can confirm their own training")
    if record.status != "pending":
        raise HTTPException(409, f"This training is already {record.status}")
    # Read and understood, signed (ISO 13485 6.2 training record; 21 CFR 11.50).
    signature = await _signed(request, p, "training", str(record.id), "certify")
    record.status = "acknowledged"
    record.acknowledged_at = svc.now()
    record.signature_id = signature
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "read_and_understood",
        "dc_training_record",
        str(record.id),
        {
            "document_id": str(record.document_id),
            "revision_id": str(record.revision_id),
            "signature_id": str(signature) if signature else None,
        },
    )
    await db.commit()
    return {"id": str(record.id), "status": record.status}


class RequirementIn(BaseModel):
    user_id: UUID | None = None
    role_id: UUID | None = None
    due_days: int = Field(default=14, ge=1, le=365)


@router.post("/documents/{document_id}/training", status_code=201)
async def add_training_requirement(
    document_id: UUID, body: RequirementIn, db: D, p: P
) -> dict[str, Any]:
    """Require a person, or everyone in a role, to read this document (each new effective
    revision); assigned at once for the current effective revision."""
    doc = await _document(db, p, document_id)
    if (body.user_id is None) == (body.role_id is None):
        raise HTTPException(422, "Choose either a person or a role")
    if body.user_id:
        await svc.active_user(db, p.tenant_id, body.user_id)
    else:
        roles = {r["id"] for r in await svc.role_names(db, p.tenant_id)}
        if str(body.role_id) not in roles:
            raise HTTPException(404, "Role not found")
    duplicate = await db.scalar(
        select(TrainingRequirement).where(
            TrainingRequirement.document_id == doc.id,
            TrainingRequirement.user_id == body.user_id
            if body.user_id
            else TrainingRequirement.role_id == body.role_id,
        )
    )
    if duplicate is not None:
        raise HTTPException(409, "This training is already required")
    requirement = TrainingRequirement(
        tenant_id=p.tenant_id,
        document_id=doc.id,
        user_id=body.user_id,
        role_id=body.role_id,
        due_days=body.due_days,
        created_by=p.user_id,
    )
    db.add(requirement)
    await db.flush()
    assigned = 0
    if doc.status == "effective" and doc.effective_revision_id:
        effective = await db.get(Revision, doc.effective_revision_id)
        if effective is not None:
            assigned = await svc.assign_training(db, p.tenant_id, doc, effective)
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "training_required",
        "dc_document",
        str(doc.id),
        {
            "requirement_id": str(requirement.id),
            "user_id": str(body.user_id) if body.user_id else None,
            "role_id": str(body.role_id) if body.role_id else None,
            "assigned": assigned,
        },
    )
    await db.commit()
    return {"id": str(requirement.id), "assigned": assigned}


@router.delete("/training-requirements/{requirement_id}", status_code=204)
async def remove_training_requirement(requirement_id: UUID, db: D, p: P) -> None:
    """Stop requiring training on a document for a person or role (records are kept)."""
    requirement = await db.scalar(
        select(TrainingRequirement).where(
            TrainingRequirement.id == requirement_id,
            TrainingRequirement.tenant_id == p.tenant_id,
        )
    )
    if requirement is None:
        raise HTTPException(404, "Training requirement not found")
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "training_no_longer_required",
        "dc_document",
        str(requirement.document_id),
        {
            "requirement_id": str(requirement.id),
            "user_id": str(requirement.user_id) if requirement.user_id else None,
            "role_id": str(requirement.role_id) if requirement.role_id else None,
            "due_days": requirement.due_days,
        },
    )
    await db.delete(requirement)
    await db.commit()


# ------------------------------------------------------------------ importing an existing QMS
MANIFEST_RECORD = "dc_import_batch"


async def _manifest_table(manifest: UploadFile) -> tuple[str, bytes, list[list[str]]]:
    data = await manifest.read(settings.upload_max_bytes + 1)
    if len(data) > settings.upload_max_bytes:
        raise HTTPException(413, "The manifest is too large")
    name = manifest.filename or "manifest.csv"
    try:
        table = read_table(name, data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return name, data, table


@router.get("/imports/template")
async def import_template(p: P) -> Response:
    """The manifest template: one row per revision of each document (CSV)."""
    return Response(
        content="\ufeff" + importer.template_csv(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="qms-import-template.csv"'},
    )


@router.post("/imports/preview")
async def preview_import(
    db: D,
    p: P,
    manifest: Annotated[UploadFile, File(description="CSV or Excel manifest")],
) -> dict[str, Any]:
    """Check a manifest without importing anything: counts, history per document, problems."""
    _, _, table = await _manifest_table(manifest)
    result = await importer.plan(db, p.tenant_id, p.user_id, table)
    summary = result.summary()
    await db.commit()
    return summary


@router.post("/imports", status_code=201)
async def create_import(
    db: D,
    p: P,
    manifest: Annotated[UploadFile, File(description="CSV or Excel manifest")],
    source_name: Annotated[str, Form(max_length=255)] = "",
) -> dict[str, Any]:
    """Import documents with their whole revision history; the manifest is kept with the
    import. The documents stay locked until a second person certifies the import."""
    name, data, table = await _manifest_table(manifest)
    result = await importer.plan(db, p.tenant_id, p.user_id, table)
    if result.errors:
        raise HTTPException(422, {"message": "The manifest has problems", **result.summary()})
    batch = await importer.create(
        db, p.tenant_id, p.user_id, result, source_name=source_name, manifest_file_id=None
    )
    stored = await store_file(
        db,
        p,
        section=SECTION,
        filename=name,
        data=data,
        record_type=MANIFEST_RECORD,
        record_id=str(batch.id),
        note="QMS import manifest",
    )
    batch.manifest_file_id = stored.id
    await db.commit()
    return await _batch_view(db, batch)


async def _batch(db: AsyncSession, p: Principal, batch_id: UUID) -> ImportBatch:
    batch = await db.scalar(
        select(ImportBatch).where(ImportBatch.id == batch_id, ImportBatch.tenant_id == p.tenant_id)
    )
    if batch is None:
        raise HTTPException(404, "Import not found")
    return batch


async def _batch_view(db: AsyncSession, batch: ImportBatch, full: bool = False) -> dict[str, Any]:
    people = await svc.names(db, [batch.created_by, batch.certified_by])
    view: dict[str, Any] = {
        "id": str(batch.id),
        "source_name": batch.source_name,
        "status": batch.status,
        "documents": batch.documents,
        "revisions": batch.revisions,
        "created_by": people.get(batch.created_by, ""),
        "created_at": _iso(batch.created_at),
        "certified_by": people.get(batch.certified_by, "") if batch.certified_by else None,
        "certified_at": _iso(batch.certified_at),
        "signature_id": str(batch.signature_id) if batch.signature_id else None,
        "note": batch.note,
        "manifest_file_id": str(batch.manifest_file_id) if batch.manifest_file_id else None,
        "files_missing": await importer.missing_files(db, batch.id),
    }
    if full:
        rows = (
            await db.execute(
                select(ImportFile, Revision, ControlledDocument)
                .join(Revision, Revision.id == ImportFile.revision_id)
                .join(ControlledDocument, ControlledDocument.id == Revision.document_id)
                .where(ImportFile.batch_id == batch.id)
                .order_by(ControlledDocument.number, Revision.major, Revision.minor)
            )
        ).all()
        view["files"] = [
            {
                "id": str(f.id),
                "filename": f.filename,
                "number": d.number,
                "version": r.label,
                "revision_id": str(r.id),
                "attached": f.attachment_id is not None,
            }
            for f, r, d in rows
        ]
        docs = list(
            await db.scalars(
                select(ControlledDocument)
                .where(ControlledDocument.import_batch_id == batch.id)
                .order_by(ControlledDocument.number)
            )
        )
        view["document_list"] = [
            {"id": str(d.id), "number": d.number, "title": d.title, "status": d.status}
            for d in docs
        ]
        view["signatures"] = await _signatures(
            db, {batch.signature_id} if batch.signature_id else set()
        )
    return view


@router.get("/imports")
async def list_imports(db: D, p: P) -> list[dict[str, Any]]:
    """Imports of an existing quality management system, newest first."""
    batches = list(
        await db.scalars(
            select(ImportBatch)
            .where(ImportBatch.tenant_id == p.tenant_id)
            .order_by(ImportBatch.created_at.desc())
        )
    )
    return [await _batch_view(db, b) for b in batches]


@router.get("/imports/{batch_id}")
async def get_import(batch_id: UUID, db: D, p: P) -> dict[str, Any]:
    """An import: its documents, the files each revision needs and whether they arrived."""
    return await _batch_view(db, await _batch(db, p, batch_id), full=True)


@router.post("/imports/{batch_id}/files")
async def upload_import_files(
    batch_id: UUID,
    db: D,
    p: P,
    files: Annotated[list[UploadFile], File(description="Files named as in the manifest")],
) -> dict[str, Any]:
    """Attach the files of imported revisions, matched by file name (while the import is open)."""
    batch = await _batch(db, p, batch_id)
    if batch.status != "open":
        raise HTTPException(409, f"This import is {batch.status}; its files cannot change")
    attached: list[str] = []
    unknown: list[str] = []
    for upload in files:
        name = clean_filename(upload.filename or "")
        wanted = await db.scalar(
            select(ImportFile).where(
                ImportFile.batch_id == batch.id,
                func.lower(ImportFile.filename) == name.lower(),
            )
        )
        if wanted is None:
            unknown.append(name)
            continue
        data = await upload.read(settings.upload_max_bytes + 1)
        if wanted.attachment_id is not None:
            old = await db.get(Attachment, wanted.attachment_id)
            if old is not None:
                old.is_deleted = True
        stored = await store_file(
            db,
            p,
            section=SECTION,
            filename=wanted.filename,
            data=data,
            record_type=FILE_RECORD,
            record_id=str(wanted.revision_id),
            note=f"Imported from {batch.source_name}",
        )
        wanted.attachment_id = stored.id
        attached.append(wanted.filename)
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "files_imported",
        "dc_import_batch",
        str(batch.id),
        {"attached": attached, "not_in_manifest": unknown},
    )
    await db.commit()
    return {
        "attached": attached,
        "not_in_manifest": unknown,
        "files_missing": await importer.missing_files(db, batch.id),
    }


class CertifyIn(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


@router.post("/imports/{batch_id}/certify")
async def certify_import(
    batch_id: UUID, body: CertifyIn, request: Request, db: D, p: P
) -> dict[str, Any]:
    """Certify (signed) that the imported records are accurate and complete copies of the
    previous system; the documents are then controlled here like any other."""
    batch = await _batch(db, p, batch_id)
    if batch.status != "open":
        raise HTTPException(409, f"This import is already {batch.status}")
    missing = await importer.missing_files(db, batch.id)
    if missing:
        raise HTTPException(409, f"{missing} file(s) listed in the manifest are not uploaded yet")
    if svc.own_work(batch.created_by, p.user_id):
        raise HTTPException(
            409, "A second person must certify the import (not the person who imported it)"
        )
    signature = await _signed(request, p, "imports", str(batch.id), "certify")
    batch.status = "certified"
    batch.certified_at = svc.now()
    batch.certified_by = p.user_id
    batch.signature_id = signature
    batch.note = (body.note or "").strip() or None
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "certified",
        "dc_import_batch",
        str(batch.id),
        {"signature_id": str(signature), "note": batch.note, "documents": batch.documents},
    )
    await db.commit()
    return await _batch_view(db, batch)


@router.post("/imports/{batch_id}/cancel")
async def cancel_import(batch_id: UUID, db: D, p: P) -> dict[str, Any]:
    """Undo an import that is not certified: its documents are removed (they were never
    controlled here); the manifest and the audit trail of the import are kept."""
    batch = await _batch(db, p, batch_id)
    if batch.status != "open":
        raise HTTPException(409, f"This import is {batch.status}; it cannot be cancelled")
    docs = list(
        await db.scalars(
            select(ControlledDocument).where(ControlledDocument.import_batch_id == batch.id)
        )
    )
    doc_ids = [d.id for d in docs]
    touched = await db.scalar(
        select(func.count())
        .select_from(Revision)
        .where(Revision.document_id.in_(doc_ids), Revision.import_batch_id.is_(None))
    )
    if touched:
        raise HTTPException(409, "Documents of this import were already revised")
    revision_ids = [
        str(r)
        for r in await db.scalars(select(Revision.id).where(Revision.document_id.in_(doc_ids)))
    ]
    stale = await db.scalars(
        select(Attachment).where(
            Attachment.tenant_id == p.tenant_id,
            Attachment.record_type == FILE_RECORD,
            Attachment.record_id.in_(revision_ids),
        )
    )
    for f in stale:
        f.is_deleted = True
    numbers = [d.number for d in docs]
    for d in docs:
        await db.delete(d)
    batch.status = "cancelled"
    batch.cancelled_at = svc.now()
    await record_change(
        db,
        p.tenant_id,
        p.user_id,
        "cancelled",
        "dc_import_batch",
        str(batch.id),
        {"removed_documents": numbers},
    )
    await db.commit()
    return {"id": str(batch.id), "status": batch.status, "removed": len(numbers)}
