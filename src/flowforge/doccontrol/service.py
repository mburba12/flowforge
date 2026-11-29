"""Document control rules: numbering, the revision lifecycle, review and approval routing,
change orders, read-and-understood training, periodic review and redlines.

Lifecycle of a revision:

    draft -> in_review -> approved -> effective -> superseded
                 |                         \\-> obsolete (document retired)
                 \\-> draft (a reviewer or approver asked for changes, or withdrawn)

Routing: reviewers decide first; approvers are notified once every review is done.
Any rejection sends the revision (or the whole change order) back to draft and closes
the remaining assignments of that round. When the last approval is signed, the revision
is approved; it becomes effective at once, or on its effective date, or when released.
Becoming effective supersedes the previous revision and assigns read-and-understood
training to the people (directly or through a role) the document requires it of.
"""

import difflib
import hashlib
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.platform.models import Notification, Role, User, UserRole
from flowforge.platform.services import record_change

from .models import (
    ChangeOrder,
    ChangeOrderItem,
    ControlledDocument,
    DocumentType,
    ImportBatch,
    Revision,
    Task,
    TrainingRecord,
    TrainingRequirement,
)

DEFAULT_TYPES: tuple[tuple[str, str, str, int, bool], ...] = (
    # code, name, number prefix, review every n months, training on each new revision
    ("SOP", "Standard operating procedure", "SOP", 24, True),
    ("WI", "Work instruction", "WI", 24, True),
    ("POL", "Policy", "POL", 12, True),
    ("FRM", "Form or template", "FRM", 36, False),
    ("SPEC", "Specification", "SPEC", 24, False),
    # Standards, regulations and supplier documents (ISO 13485 4.2.4 f).
    ("EXT", "External document", "EXT", 12, False),
    # Quality records FDA may inspect under the QMSR (21 CFR 820, in force 2 Feb 2026, no
    # longer exempts internal audit, management review and supplier audit reports).
    ("AUD", "Internal audit report", "AUD", 36, False),
    ("MR", "Management review record", "MR", 36, False),
    ("SAR", "Supplier audit report", "SAR", 36, False),
    # Device files for a medical device OEM (e.g. orthopedic surgical instruments).
    ("MDF", "Medical device file", "MDF", 12, False),  # ISO 13485 4.2.3
    ("DDF", "Design and development file", "DDF", 24, False),  # ISO 13485 7.3.10
    ("RMF", "Risk management file", "RMF", 12, False),  # ISO 14971
    ("LBL", "Labeling and instructions for use", "LBL", 24, True),
    ("VAL", "Process validation (cleaning, passivation, sterilization)", "VAL", 24, False),
)
# Obsolete documents are kept at least this long (ISO 13485 4.2.4: no less than the
# lifetime of the device or the regulatory retention period; set per document type).
DEFAULT_RETENTION_YEARS = 15
EXTERNAL_TYPE = "EXT"
OPEN_REVISION = ("draft", "in_review", "approved")


class NotAllowed(Exception):
    """The person may not take this step (reported as 403)."""

    status_code = 403


OPEN_TASK = ("waiting", "pending")


def now() -> datetime:
    return datetime.now(UTC)


def today() -> date:
    return now().date()


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    last = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return date(year, month, min(day.day, last))


def content_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def retain_until(obsolete_at: datetime | None, years: int) -> date | None:
    """The earliest date an obsolete document may be destroyed."""
    if obsolete_at is None:
        return None
    return add_months(obsolete_at.date(), years * 12)


# ------------------------------------------------------------------ setup and numbering
async def ensure_types(db: AsyncSession, tenant_id: UUID, actor: UUID) -> list[DocumentType]:
    """The workspace's document types; the standard set is created on first use."""
    rows = list(
        await db.scalars(
            select(DocumentType)
            .where(DocumentType.tenant_id == tenant_id)
            .order_by(DocumentType.code)
        )
    )
    if rows:
        return rows
    for code, name, prefix, months, training in DEFAULT_TYPES:
        db.add(
            DocumentType(
                tenant_id=tenant_id,
                code=code,
                name=name,
                prefix=prefix,
                review_months=months,
                training_required=training,
                retention_years=DEFAULT_RETENTION_YEARS,
            )
        )
    await db.flush()
    await record_change(db, tenant_id, actor, "set_up", "dc_document_type", "standard")
    return list(
        await db.scalars(
            select(DocumentType)
            .where(DocumentType.tenant_id == tenant_id)
            .order_by(DocumentType.code)
        )
    )


async def _sequence(db: AsyncSession, tenant_id: UUID, key: str, seed_sql: str, **seed: Any) -> int:
    # Atomic per-workspace counter (document_sequences); the first use continues after
    # the rows that already exist. seed_sql is an internal constant, never user input.
    value = await db.scalar(
        text(
            "INSERT INTO document_sequences (tenant_id, key, value)"
            f" VALUES (:t, :k, ({seed_sql}) + 1)"
            " ON CONFLICT (tenant_id, key)"
            " DO UPDATE SET value = document_sequences.value + 1"
            " RETURNING value"
        ),
        {"t": tenant_id, "k": key, **seed},
    )
    return int(value or 0)


async def next_document_number(db: AsyncSession, tenant_id: UUID, doc_type: DocumentType) -> str:
    # Imported documents keep their own numbers; skip any number already in use.
    for _ in range(10_000):
        value = await _sequence(
            db,
            tenant_id,
            f"dc:{doc_type.prefix}",
            "SELECT count(*) FROM dc_documents WHERE tenant_id = :t AND type_id = :ty",
            ty=doc_type.id,
        )
        number = f"{doc_type.prefix}-{value:04d}"
        if not await number_taken(db, tenant_id, number):
            return number
    raise ValueError("No free document number for this type")


async def number_taken(db: AsyncSession, tenant_id: UUID, number: str) -> bool:
    found = await db.scalar(
        select(func.count())
        .select_from(ControlledDocument)
        .where(
            ControlledDocument.tenant_id == tenant_id,
            func.lower(ControlledDocument.number) == number.lower(),
        )
    )
    return bool(found)


def alpha_label(major: int) -> str:
    """1 -> A, 26 -> Z, 27 -> AA (letter revisions)."""
    letters = ""
    n = major
    while n > 0:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return letters or "A"


def alpha_number(label: str) -> int:
    value = 0
    for ch in label.upper():
        value = value * 26 + (ord(ch) - 64)
    return value


def own_work(author: object, person: object) -> bool:
    """Two-person rule without exceptions: in document control nobody approves or
    certifies their own work, whatever their role (the platform's 'Approve own work'
    exception does not apply to controlled documents)."""
    return author is not None and author == person


async def ensure_not_pending_import(db: AsyncSession, doc: ControlledDocument) -> None:
    """Imported documents are locked until the import is certified."""
    if doc.import_batch_id is None:
        return
    batch = await db.get(ImportBatch, doc.import_batch_id)
    if batch is not None and batch.status == "open":
        raise ValueError(
            "This document was imported and its import is not certified yet; certify the"
            " import (Document types → Imports) before changing it"
        )


async def next_change_order_number(db: AsyncSession, tenant_id: UUID) -> str:
    value = await _sequence(
        db, tenant_id, "dc:DCO", "SELECT count(*) FROM dc_change_orders WHERE tenant_id = :t"
    )
    return f"DCO-{value:04d}"


# ------------------------------------------------------------------ people
async def active_user(db: AsyncSession, tenant_id: UUID, user_id: UUID) -> User:
    user = await db.scalar(
        select(User).where(
            User.id == user_id,
            User.tenant_id == tenant_id,
            User.is_active.is_(True),
            User.is_deleted.is_(False),
        )
    )
    if user is None:
        raise LookupError("That person is not an active user of this workspace")
    return user


async def names(db: AsyncSession, ids: Iterable[UUID | None]) -> dict[UUID, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))
    return {r[0]: r[1] for r in rows}


async def notify(db: AsyncSession, tenant_id: UUID, user_id: UUID, subject: str, body: str) -> None:
    """An in-app reminder for one person."""
    db.add(
        Notification(
            tenant_id=tenant_id,
            user_id=user_id,
            channel="in_app",
            subject=subject[:255],
            body=body,
            status="queued",
        )
    )


# ------------------------------------------------------------------ revisions
async def latest_revision(db: AsyncSession, document_id: UUID) -> Revision | None:
    return await db.scalar(
        select(Revision)
        .where(Revision.document_id == document_id)
        .order_by(Revision.major.desc(), Revision.minor.desc())
        .limit(1)
    )


async def open_revision(db: AsyncSession, document_id: UUID) -> Revision | None:
    return await db.scalar(
        select(Revision).where(
            Revision.document_id == document_id, Revision.status.in_(OPEN_REVISION)
        )
    )


async def new_revision(
    db: AsyncSession,
    doc: ControlledDocument,
    actor: UUID,
    *,
    level: str,
    change_reason: str | None,
    change_summary: str | None = None,
) -> Revision:
    if doc.status == "obsolete":
        raise ValueError("This document is obsolete; it cannot be revised")
    await ensure_not_pending_import(db, doc)
    if await open_revision(db, doc.id) is not None:
        raise ValueError(
            "This document already has a revision in progress; finish or withdraw it first"
        )
    base = None
    if doc.effective_revision_id:
        base = await db.get(Revision, doc.effective_revision_id)
    base = base or await latest_revision(db, doc.id)
    alpha = doc.revision_scheme == "alpha"
    if alpha:
        # Letter revisions: every new revision is the next letter (A, B, C ...).
        newest = await latest_revision(db, doc.id)
        major, minor = (newest.major + 1 if newest else 1), 0
    elif base is None:
        major, minor = 1, 0
    elif level == "major":
        major, minor = base.major + 1, 0
    else:
        major, minor = base.major, base.minor + 1
    # A newer version number than any that exists (withdrawn ones included).
    taken = await db.scalar(
        select(func.count())
        .select_from(Revision)
        .where(Revision.document_id == doc.id, Revision.major == major, Revision.minor == minor)
    )
    while taken:
        if alpha:
            major += 1
        else:
            minor += 1
        taken = await db.scalar(
            select(func.count())
            .select_from(Revision)
            .where(Revision.document_id == doc.id, Revision.major == major, Revision.minor == minor)
        )
    body = base.content if base else ""
    revision = Revision(
        tenant_id=doc.tenant_id,
        document_id=doc.id,
        major=major,
        minor=minor,
        version_label=alpha_label(major) if alpha else None,
        status="draft",
        title=base.title if base else doc.title,
        content=body,
        content_hash=content_hash(body),
        change_reason=(change_reason or "").strip()[:1000] or None,
        change_summary=(change_summary or "").strip()[:1000] or None,
        created_by=actor,
    )
    db.add(revision)
    await db.flush()
    if doc.status != "effective":
        doc.status = "draft"
    await record_change(
        db,
        doc.tenant_id,
        actor,
        "revision_started",
        "dc_revision",
        str(revision.id),
        {"document": doc.number, "version": revision.label, "level": level},
    )
    return revision


def require_draft(revision: Revision) -> None:
    if revision.status != "draft":
        raise ValueError(
            f"Version {revision.label} is {revision.status.replace('_', ' ')}; only a draft can"
            " be changed (start a new revision instead)"
        )


async def assign(
    db: AsyncSession,
    tenant_id: UUID,
    actor: UUID,
    *,
    author: UUID,
    reviewers: list[UUID],
    approvers: list[UUID],
    due_date: date | None,
    revision_id: UUID | None = None,
    change_order_id: UUID | None = None,
    subject: str,
) -> list[Task]:
    """Create one round of review and approval assignments."""
    if not approvers:
        raise ValueError("Choose at least one approver")
    if len(set(approvers)) != len(approvers) or len(set(reviewers)) != len(reviewers):
        raise ValueError("A person is listed twice")
    for person in approvers:
        if own_work(author, person):
            raise ValueError("The author cannot approve their own work; choose another approver")
    for person in {*reviewers, *approvers}:
        await active_user(db, tenant_id, person)
    previous = await db.scalar(
        select(func.max(Task.round)).where(
            Task.revision_id == revision_id
            if revision_id
            else Task.change_order_id == change_order_id
        )
    )
    round_no = int(previous or 0) + 1
    tasks: list[Task] = []
    for kind, people in (("review", reviewers), ("approval", approvers)):
        for person in people:
            status = "pending" if kind == "review" or not reviewers else "waiting"
            task = Task(
                tenant_id=tenant_id,
                revision_id=revision_id,
                change_order_id=change_order_id,
                kind=kind,
                assignee_user_id=person,
                due_date=due_date,
                status=status,
                round=round_no,
                assigned_by=actor,
            )
            db.add(task)
            tasks.append(task)
            if status == "pending":
                await notify(
                    db,
                    tenant_id,
                    person,
                    f"Please {kind} {subject}",
                    f"You have been asked to {kind} {subject}"
                    + (f" by {due_date.isoformat()}." if due_date else "."),
                )
    await db.flush()
    return tasks


async def close_open_tasks(
    db: AsyncSession, *, revision_id: UUID | None = None, change_order_id: UUID | None = None
) -> None:
    rows = await db.scalars(
        select(Task).where(
            Task.revision_id == revision_id
            if revision_id
            else Task.change_order_id == change_order_id,
            Task.status.in_(OPEN_TASK),
        )
    )
    for task in rows:
        task.status = "cancelled"
        task.decided_at = now()


async def subject_tasks(db: AsyncSession, task: Task) -> list[Task]:
    return list(
        await db.scalars(
            select(Task).where(
                Task.revision_id == task.revision_id
                if task.revision_id
                else Task.change_order_id == task.change_order_id,
                Task.round == task.round,
            )
        )
    )


async def revisions_of(db: AsyncSession, change_order_id: UUID) -> list[Revision]:
    return list(
        await db.scalars(
            select(Revision)
            .join(ChangeOrderItem, ChangeOrderItem.revision_id == Revision.id)
            .where(ChangeOrderItem.change_order_id == change_order_id)
        )
    )


async def decide(
    db: AsyncSession,
    tenant_id: UUID,
    actor: UUID,
    task: Task,
    *,
    approve: bool,
    comment: str | None,
    signature_id: UUID | None,
) -> dict[str, Any]:
    """Record a reviewer's or approver's decision and move the subject on."""
    if task.status != "pending":
        raise ValueError(
            "This assignment is waiting for the reviews to finish"
            if task.status == "waiting"
            else f"This assignment is already {task.status}"
        )
    if task.assignee_user_id != actor:
        raise NotAllowed("Only the person it is assigned to can decide it")
    revision = await db.get(Revision, task.revision_id) if task.revision_id else None
    order = await db.get(ChangeOrder, task.change_order_id) if task.change_order_id else None
    author = revision.created_by if revision else order.created_by if order else None
    if task.kind == "approval" and own_work(author, actor):
        raise NotAllowed("The author cannot approve their own work")
    if not approve and not (comment or "").strip():
        raise ValueError("Say what needs to change")
    task.status = "approved" if approve else "rejected"
    task.decided_at = now()
    task.comment = (comment or "").strip()[:2000] or None
    task.signature_id = signature_id
    # The exact content decided on (21 CFR 11.70: the signature is bound to this version).
    if revision is not None:
        task.content_hash = revision.content_hash
    elif order is not None:
        task.content_hash = content_hash(
            "|".join(sorted(f"{r.id}:{r.content_hash}" for r in await revisions_of(db, order.id)))
        )
    outcome = "pending"
    if not approve:
        await close_open_tasks(
            db, revision_id=task.revision_id, change_order_id=task.change_order_id
        )
        if revision is not None:
            revision.status = "draft"
            revision.submitted_at = None
            await _document_back_to_draft(db, revision.document_id)
        if order is not None:
            order.status = "draft"
            order.decided_at = now()
            for item in await revisions_of(db, order.id):
                item.status = "draft"
                item.submitted_at = None
                await _document_back_to_draft(db, item.document_id)
        if author:
            await notify(
                db, tenant_id, author, "Changes requested", task.comment or "Changes requested"
            )
        outcome = "returned"
    else:
        round_tasks = await subject_tasks(db, task)
        reviews_done = all(t.status == "approved" for t in round_tasks if t.kind == "review")
        if reviews_done:
            for waiting in [t for t in round_tasks if t.status == "waiting"]:
                waiting.status = "pending"
                await notify(
                    db,
                    tenant_id,
                    waiting.assignee_user_id,
                    "Approval needed",
                    "Reviews are complete; your approval and signature are needed.",
                )
        if all(t.status == "approved" for t in round_tasks):
            outcome = "approved"
            if revision is not None:
                await approve_revision(db, tenant_id, actor, revision)
            if order is not None:
                order.status = "approved"
                order.decided_at = now()
                for item in await revisions_of(db, order.id):
                    await approve_revision(db, tenant_id, actor, item)
                await _maybe_implemented(db, tenant_id, actor, order)
    await record_change(
        db,
        tenant_id,
        actor,
        f"{task.kind}_{task.status}",
        "dc_task",
        str(task.id),
        {
            "revision_id": str(task.revision_id) if task.revision_id else None,
            "change_order_id": str(task.change_order_id) if task.change_order_id else None,
            "comment": task.comment,
            "signature_id": str(signature_id) if signature_id else None,
            "content_hash": task.content_hash,
            "outcome": outcome,
        },
    )
    return {"task_status": task.status, "outcome": outcome}


async def _document_back_to_draft(db: AsyncSession, document_id: UUID) -> None:
    doc = await db.get(ControlledDocument, document_id)
    if doc is not None and doc.status == "in_review":
        doc.status = "draft"


async def approve_revision(
    db: AsyncSession, tenant_id: UUID, actor: UUID, revision: Revision
) -> None:
    revision.status = "approved"
    revision.approved_at = now()
    await record_change(
        db,
        tenant_id,
        actor,
        "approved",
        "dc_revision",
        str(revision.id),
        {"version": revision.label},
    )
    if revision.effective_date is None or revision.effective_date <= today():
        await make_effective(db, tenant_id, actor, revision)


async def _maybe_implemented(
    db: AsyncSession, tenant_id: UUID, actor: UUID, order: ChangeOrder
) -> None:
    items = await revisions_of(db, order.id)
    if order.status == "approved" and items and all(r.status == "effective" for r in items):
        order.status = "implemented"
        order.implemented_at = now()
        await record_change(db, tenant_id, actor, "implemented", "dc_change_order", str(order.id))


async def make_effective(
    db: AsyncSession, tenant_id: UUID, actor: UUID | None, revision: Revision
) -> int:
    """Make an approved revision the effective one; returns training assignments made."""
    if revision.status != "approved":
        raise ValueError(f"Version {revision.label} is not approved")
    doc = await db.get(ControlledDocument, revision.document_id)
    if doc is None:
        raise LookupError("Document not found")
    moment = now()
    previous = await db.scalars(
        select(Revision).where(
            Revision.document_id == doc.id,
            Revision.status == "effective",
            Revision.id != revision.id,
        )
    )
    for old in previous:
        old.status = "superseded"
        old.superseded_at = moment
    # Training on earlier versions that nobody acknowledged is replaced by this one.
    stale = await db.scalars(
        select(TrainingRecord).where(
            TrainingRecord.document_id == doc.id,
            TrainingRecord.revision_id != revision.id,
            TrainingRecord.status == "pending",
        )
    )
    for record in stale:
        record.status = "cancelled"
    revision.status = "effective"
    revision.effective_at = moment
    revision.effective_date = revision.effective_date or moment.date()
    doc.status = "effective"
    doc.effective_revision_id = revision.id
    doc.title = revision.title
    doc.next_review_date = add_months(moment.date(), doc.review_months)
    doc.obsolete_at = None
    assigned = 0
    doc_type = await db.get(DocumentType, doc.type_id)
    if doc_type is None or doc_type.training_required:
        assigned = await assign_training(db, tenant_id, doc, revision)
    await record_change(
        db,
        tenant_id,
        actor,
        "made_effective",
        "dc_revision",
        str(revision.id),
        {"document": doc.number, "version": revision.label, "training_assigned": assigned},
    )
    return assigned


async def required_people(db: AsyncSession, tenant_id: UUID, document_id: UUID) -> dict[UUID, int]:
    """People who must read a document -> days they have (the shortest requirement)."""
    people: dict[UUID, int] = {}
    requirements = await db.scalars(
        select(TrainingRequirement).where(TrainingRequirement.document_id == document_id)
    )
    for req in requirements:
        if req.user_id:
            members = [req.user_id]
        else:
            members = list(
                await db.scalars(
                    select(UserRole.user_id)
                    .join(User, User.id == UserRole.user_id)
                    .where(
                        UserRole.role_id == req.role_id,
                        UserRole.tenant_id == tenant_id,
                        User.is_active.is_(True),
                        User.is_deleted.is_(False),
                    )
                )
            )
        for member in members:
            people[member] = min(people.get(member, req.due_days), req.due_days)
    return people


async def assign_training(
    db: AsyncSession, tenant_id: UUID, doc: ControlledDocument, revision: Revision
) -> int:
    people = await required_people(db, tenant_id, doc.id)
    if not people:
        return 0
    existing = set(
        await db.scalars(
            select(TrainingRecord.user_id).where(TrainingRecord.revision_id == revision.id)
        )
    )
    made = 0
    for person, days in people.items():
        if person in existing:
            continue
        due = today() + timedelta(days=days)
        db.add(
            TrainingRecord(
                tenant_id=tenant_id,
                document_id=doc.id,
                revision_id=revision.id,
                user_id=person,
                due_date=due,
                status="pending",
            )
        )
        await notify(
            db,
            tenant_id,
            person,
            f"Read {doc.number} version {revision.label}",
            f"{doc.number} {revision.title} version {revision.label} is now effective. Read it"
            f" and confirm you understood it by {due.isoformat()}.",
        )
        made += 1
    await db.flush()
    return made


async def promote_due(db: AsyncSession, tenant_id: UUID) -> int:
    """Approved revisions whose effective date has come become effective."""
    due = list(
        await db.scalars(
            select(Revision).where(
                Revision.tenant_id == tenant_id,
                Revision.status == "approved",
                or_(Revision.effective_date.is_(None), Revision.effective_date <= today()),
            )
        )
    )
    for revision in due:
        await make_effective(db, tenant_id, None, revision)
        if revision.change_order_id:
            order = await db.get(ChangeOrder, revision.change_order_id)
            if order is not None:
                await _maybe_implemented(db, tenant_id, revision.created_by, order)
    return len(due)


async def obsolete(
    db: AsyncSession, tenant_id: UUID, actor: UUID, doc: ControlledDocument, reason: str
) -> None:
    if doc.status == "obsolete":
        raise ValueError("This document is already obsolete")
    if await db.scalar(
        select(func.count())
        .select_from(Revision)
        .where(Revision.document_id == doc.id, Revision.status.in_(("in_review", "approved")))
    ):
        raise ValueError("A revision of this document is in review or approved; finish it first")
    moment = now()
    revisions = await db.scalars(
        select(Revision).where(
            Revision.document_id == doc.id, Revision.status.in_(("effective", "draft"))
        )
    )
    for revision in revisions:
        if revision.status == "effective":
            revision.status = "obsolete"
            revision.superseded_at = moment
        else:
            revision.status = "withdrawn"
    pending = await db.scalars(
        select(TrainingRecord).where(
            TrainingRecord.document_id == doc.id, TrainingRecord.status == "pending"
        )
    )
    for record in pending:
        record.status = "cancelled"
    doc.status = "obsolete"
    doc.obsolete_at = moment
    doc.obsolete_reason = reason.strip()[:500]
    doc.next_review_date = None
    await record_change(
        db, tenant_id, actor, "made_obsolete", "dc_document", str(doc.id), {"reason": reason}
    )


# ------------------------------------------------------------------ redlines
def redline(before: str, after: str) -> dict[str, Any]:
    """Line-by-line comparison: what was added, removed and kept."""
    old = before.splitlines()
    new = after.splitlines()
    lines: list[dict[str, str]] = []
    added = removed = 0
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op == "equal":
            lines.extend({"op": "equal", "text": line} for line in old[a1:a2])
            continue
        if op in ("replace", "delete"):
            lines.extend({"op": "delete", "text": line} for line in old[a1:a2])
            removed += a2 - a1
        if op in ("replace", "insert"):
            lines.extend({"op": "insert", "text": line} for line in new[b1:b2])
            added += b2 - b1
    return {"lines": lines, "added": added, "removed": removed, "changed": bool(added or removed)}


async def role_names(db: AsyncSession, tenant_id: UUID) -> list[dict[str, str]]:
    rows = await db.execute(
        select(Role.id, Role.name)
        .where(Role.tenant_id == tenant_id, Role.is_deleted.is_(False))
        .order_by(Role.name)
    )
    return [{"id": str(r[0]), "name": r[1]} for r in rows]
