"""Bring an existing quality management system into document control.

The manifest is a spreadsheet (CSV or Excel), one row per revision of each document:
every past revision as well as the current one, so the full history comes across. The
files of each revision (PDF, Word...) are uploaded next, matched by file name.

What is kept exactly as it was: document numbers (e.g. QP-7.5-01), version labels
(3.1, or letters A, B, C), titles, reasons for change, who approved each revision and
when (as imported facts: those approvals were made outside this system, and are shown
that way), effective dates, obsolete reasons. The import itself is recorded in the audit
trail, the manifest is kept, and the imported documents stay locked until a second
person certifies, with an electronic signature, that the imported records are accurate
and complete copies (21 CFR 11.10(b), 11.10(e); ISO 13485 4.2.4, 4.2.5). After that the
documents are revised in this system like any other (letter revisions continue: D, E...).
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.connect.files import ALLOWED, clean_filename, file_extension
from flowforge.platform.models import User
from flowforge.platform.services import record_change

from . import service as svc
from .models import ControlledDocument, ImportBatch, ImportFile, Revision

TEMPLATE_COLUMNS = (
    "number",
    "title",
    "type",
    "version",
    "status",
    "effective_date",
    "approved_by",
    "approved_date",
    "change_reason",
    "change_summary",
    "category",
    "owner_email",
    "files",
    "obsolete_reason",
    "next_review_date",
    "external_source",
    "legacy_id",
    "content",
)
TEMPLATE_EXAMPLE = (
    (
        "SOP-0101",
        "Cleaning of reusable instruments",
        "SOP",
        "A",
        "superseded",
        "2021-03-01",
        "J. Smith (QA Manager)",
        "2021-02-25",
        "Initial release",
        "",
        "Reprocessing",
        "",
        "SOP-0101_A.pdf",
        "",
        "",
        "",
        "DMS-4411",
        "",
    ),
    (
        "SOP-0101",
        "Cleaning of reusable instruments",
        "SOP",
        "B",
        "effective",
        "2023-06-12",
        "J. Smith (QA Manager); R. Lee (Operations)",
        "2023-06-01",
        "Added ultrasonic step",
        "Step 4 added",
        "Reprocessing",
        "",
        "SOP-0101_B.pdf; SOP-0101_B_form.docx",
        "",
        "2025-06-12",
        "",
        "DMS-4411",
        "",
    ),
)

_ALIASES: dict[str, str] = {
    "document_number": "number",
    "doc_number": "number",
    "doc_no": "number",
    "document_no": "number",
    "doc": "number",
    "document": "number",
    "id": "number",
    "name": "title",
    "document_title": "title",
    "doc_type": "type",
    "document_type": "type",
    "kind": "type",
    "rev": "version",
    "revision": "version",
    "version_number": "version",
    "state": "status",
    "revision_status": "status",
    "effective": "effective_date",
    "effective_on": "effective_date",
    "release_date": "effective_date",
    "released": "effective_date",
    "approver": "approved_by",
    "approvers": "approved_by",
    "approved": "approved_date",
    "approval_date": "approved_date",
    "approved_on": "approved_date",
    "reason": "change_reason",
    "reason_for_change": "change_reason",
    "change_description": "change_summary",
    "description_of_change": "change_summary",
    "summary": "change_summary",
    "owner": "owner_email",
    "file": "files",
    "filename": "files",
    "file_name": "files",
    "attachments": "files",
    "next_review": "next_review_date",
    "review_date": "next_review_date",
    "source": "external_source",
    "legacy_reference": "legacy_id",
    "reference": "legacy_id",
    "text": "content",
    "body": "content",
}
_STATUSES: dict[str, str] = {
    "effective": "effective",
    "current": "effective",
    "released": "effective",
    "active": "effective",
    "approved": "effective",
    "superseded": "superseded",
    "previous": "superseded",
    "replaced": "superseded",
    "historical": "superseded",
    "obsolete": "obsolete",
    "retired": "obsolete",
    "withdrawn": "obsolete",
    "cancelled": "obsolete",
    "draft": "draft",
    "in_progress": "draft",
    "in_work": "draft",
    "pending": "draft",
}
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%Y/%m/%d",
)
_NUMERIC = re.compile(r"^(?:v|rev\.?|revision)?\s*(\d{1,4})(?:\.(\d{1,4}))?$", re.I)
_ALPHA = re.compile(r"^(?:rev\.?|revision)?\s*([A-Za-z]{1,3})$", re.I)


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def _key(header: str) -> str:
    key = _norm(header)
    return _ALIASES.get(key, key)


def parse_date(value: str) -> date | None:
    value = value.strip()
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value[:10] if fmt == "%Y-%m-%d" else value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{value}' is not a date (use YYYY-MM-DD)")


def parse_version(value: str) -> tuple[str, int, int, str]:
    """(scheme, major, minor, label as written)."""
    text = value.strip()
    numeric = _NUMERIC.match(text)
    if numeric:
        major, minor = int(numeric.group(1)), int(numeric.group(2) or 0)
        label = f"{major}.{numeric.group(2)}" if numeric.group(2) is not None else str(major)
        return "numeric", major, minor, label
    alpha = _ALPHA.match(text)
    if alpha:
        letters = alpha.group(1).upper()
        return "alpha", svc.alpha_number(letters), 0, letters
    raise ValueError(f"'{value}' is not a version (use 1, 2.1, or letters A, B, AA)")


@dataclass
class RevisionPlan:
    row: int
    major: int
    minor: int
    label: str
    status: str
    title: str
    effective_date: date | None
    approved_by: str | None
    approved_date: date | None
    change_reason: str | None
    change_summary: str | None
    files: list[str]
    obsolete_reason: str | None
    next_review_date: date | None
    legacy_id: str | None
    content: str


@dataclass
class DocumentPlan:
    number: str
    type_code: str
    category: str | None
    owner_email: str | None
    external_source: str | None
    scheme: str
    revisions: list[RevisionPlan] = field(default_factory=list)

    @property
    def status(self) -> str:
        done = [r for r in self.revisions if r.status != "draft"]
        if any(r.status == "effective" for r in done):
            return "effective"
        if done and done[-1].status == "obsolete":
            return "obsolete"
        return "draft"


@dataclass
class Plan:
    documents: list[DocumentPlan]
    errors: list[str]
    rows: int

    def summary(self) -> dict[str, Any]:
        files = [f for d in self.documents for r in d.revisions for f in r.files]
        return {
            "rows": self.rows,
            "documents": len(self.documents),
            "revisions": sum(len(d.revisions) for d in self.documents),
            "files": len(files),
            "by_status": {
                s: sum(1 for d in self.documents if d.status == s)
                for s in ("effective", "obsolete", "draft")
            },
            "errors": self.errors[:500],
            "error_count": len(self.errors),
            "preview": [
                {
                    "number": d.number,
                    "type": d.type_code,
                    "title": d.revisions[-1].title if d.revisions else "",
                    "status": d.status,
                    "versions": [f"{r.label} ({r.status})" for r in d.revisions],
                    "files": sum(len(r.files) for r in d.revisions),
                }
                for d in self.documents[:200]
            ],
        }


async def plan(db: AsyncSession, tenant_id: UUID, actor: UUID, table: list[list[str]]) -> Plan:
    """Read and check the whole manifest; nothing is written."""
    errors: list[str] = []
    if len(table) < 2:
        return Plan([], ["The file has no rows below the column names."], 0)
    headers = [_key(h) for h in table[0]]
    for needed in ("number", "version", "status"):
        if needed not in headers:
            errors.append(f"Column '{needed}' is missing (see the template).")
    if errors:
        return Plan([], errors, len(table) - 1)
    types = {t.code.upper(): t for t in await svc.ensure_types(db, tenant_id, actor)}
    by_name = {t.name.lower(): t for t in types.values()}
    emails = {
        e.lower()
        for e in await db.scalars(
            select(User.email).where(
                User.tenant_id == tenant_id, User.is_active.is_(True), User.is_deleted.is_(False)
            )
        )
    }
    docs: dict[str, DocumentPlan] = {}
    seen_files: dict[str, str] = {}
    for index, cells in enumerate(table[1:], start=2):
        row = {h: (cells[i].strip() if i < len(cells) else "") for i, h in enumerate(headers) if h}
        where = f"Row {index}"
        number = row.get("number", "")
        if not number:
            errors.append(f"{where}: the document number is empty.")
            continue
        if len(number) > 40:
            errors.append(
                f"{where}: document number '{number[:40]}…' is longer than 40 characters."
            )
            continue
        try:
            scheme, major, minor, label = parse_version(row.get("version", ""))
        except ValueError as exc:
            errors.append(f"{where} ({number}): {exc}.")
            continue
        status = _STATUSES.get(_norm(row.get("status", "")))
        if status is None:
            errors.append(
                f"{where} ({number}): status '{row.get('status', '')}' is not one of effective,"
                " superseded, obsolete or draft."
            )
            continue
        dates: dict[str, date | None] = {}
        for name in ("effective_date", "approved_date", "next_review_date"):
            try:
                dates[name] = parse_date(row.get(name, ""))
            except ValueError as exc:
                errors.append(f"{where} ({number}) {name}: {exc}.")
                dates[name] = None
        files = [clean_filename(f) for f in re.split(r"[;\n|]", row.get("files", "")) if f.strip()]
        for f in files:
            if file_extension(f) not in ALLOWED:
                errors.append(f"{where} ({number}): file '{f}' is not an accepted file type.")
            other = seen_files.get(f.lower())
            if other and other != f"{number} {label}":
                errors.append(
                    f"{where} ({number}): file name '{f}' is also listed for {other}; give each"
                    " revision's file its own name."
                )
            seen_files[f.lower()] = f"{number} {label}"
        key = number.lower()
        doc = docs.get(key)
        type_value = row.get("type", "")
        if doc is None:
            doc_type = types.get(type_value.upper()) or by_name.get(type_value.lower())
            if doc_type is None:
                errors.append(
                    f"{where} ({number}): type '{type_value}' is not a document type; use one of"
                    f" {', '.join(sorted(types))} (or add the type first)."
                )
                continue
            owner = row.get("owner_email", "").lower() or None
            if owner and owner not in emails:
                errors.append(
                    f"{where} ({number}): owner '{owner}' is not a user of this workspace"
                    " (leave it empty to make you the owner)."
                )
            doc = DocumentPlan(
                number=number,
                type_code=doc_type.code,
                category=row.get("category") or None,
                owner_email=owner,
                external_source=row.get("external_source") or None,
                scheme=scheme,
            )
            docs[key] = doc
        elif doc.scheme != scheme:
            errors.append(
                f"{where} ({number}): version '{label}' mixes numbers and letters with the"
                " document's other versions."
            )
            continue
        title = row.get("title", "")
        if not title and not doc.revisions:
            errors.append(f"{where} ({number}): the title is empty.")
        if len(title) > 255:
            errors.append(f"{where} ({number}): the title is longer than 255 characters.")
        if doc.external_source is None and row.get("external_source"):
            doc.external_source = row["external_source"]
        doc.revisions.append(
            RevisionPlan(
                row=index,
                major=major,
                minor=minor,
                label=label,
                status=status,
                title=title or (doc.revisions[-1].title if doc.revisions else ""),
                effective_date=dates["effective_date"],
                approved_by=(row.get("approved_by") or None),
                approved_date=dates["approved_date"],
                change_reason=row.get("change_reason") or None,
                change_summary=row.get("change_summary") or None,
                files=files,
                obsolete_reason=row.get("obsolete_reason") or None,
                next_review_date=dates["next_review_date"],
                legacy_id=row.get("legacy_id") or None,
                content=row.get("content", ""),
            )
        )
    for doc in docs.values():
        _check_history(doc, errors)
        if doc.type_code == svc.EXTERNAL_TYPE and not doc.external_source:
            errors.append(f"{doc.number}: an external document needs its source (external_source).")
        if await svc.number_taken(db, tenant_id, doc.number):
            errors.append(f"{doc.number}: this number is already in document control.")
    return Plan(list(docs.values()), errors, len(table) - 1)


def _check_history(doc: DocumentPlan, errors: list[str]) -> None:
    """One coherent history per document: oldest first, at most one effective version
    (the newest released one), superseded ones before it, a draft only at the end."""
    doc.revisions.sort(key=lambda r: (r.major, r.minor))
    labels = [(r.major, r.minor) for r in doc.revisions]
    if len(set(labels)) != len(labels):
        errors.append(f"{doc.number}: a version is listed twice.")
        return
    drafts = [r for r in doc.revisions if r.status == "draft"]
    if len(drafts) > 1 or (drafts and drafts[0] is not doc.revisions[-1]):
        errors.append(f"{doc.number}: only the newest version can be a draft.")
    released = [r for r in doc.revisions if r.status != "draft"]
    effective = [r for r in released if r.status == "effective"]
    if len(effective) > 1:
        errors.append(
            f"{doc.number}: versions {', '.join(r.label for r in effective)} are all effective;"
            " only the newest can be (mark the older ones superseded)."
        )
    elif effective and effective[0] is not released[-1]:
        errors.append(
            f"{doc.number}: version {effective[0].label} is effective but a newer version is"
            " listed; the newest released version must be the effective one."
        )
    for r in released[:-1]:
        if r.status == "obsolete" and effective:
            errors.append(
                f"{doc.number}: version {r.label} is obsolete while the document has an"
                " effective version; mark it superseded."
            )
    if released and released[-1].status == "superseded":
        errors.append(
            f"{doc.number}: the newest released version {released[-1].label} is superseded;"
            " mark it effective, or obsolete if the document is retired."
        )
    for r in effective:
        if r.effective_date is None:
            errors.append(f"{doc.number} version {r.label}: the effective date is missing.")


def _at(day: date | None) -> datetime | None:
    return datetime.combine(day, time(12, 0), tzinfo=UTC) if day else None


async def create(
    db: AsyncSession,
    tenant_id: UUID,
    actor: UUID,
    result: Plan,
    *,
    source_name: str,
    manifest_file_id: UUID | None,
) -> ImportBatch:
    """Write a checked plan: the batch, documents, revisions and the files they need."""
    if result.errors:
        raise ValueError("The manifest has problems; fix them and import again")
    if not result.documents:
        raise ValueError("The manifest has no documents")
    types = {t.code: t for t in await svc.ensure_types(db, tenant_id, actor)}
    users = {
        str(e).lower(): i
        for i, e in (
            await db.execute(
                select(User.id, User.email).where(
                    User.tenant_id == tenant_id, User.is_deleted.is_(False)
                )
            )
        ).all()
    }
    batch = ImportBatch(
        tenant_id=tenant_id,
        source_name=source_name.strip()[:255] or "Previous quality management system",
        status="open",
        created_by=actor,
        manifest_file_id=manifest_file_id,
        documents=len(result.documents),
        revisions=sum(len(d.revisions) for d in result.documents),
    )
    db.add(batch)
    await db.flush()
    for plan_doc in result.documents:
        doc_type = types[plan_doc.type_code]
        newest = plan_doc.revisions[-1]
        doc = ControlledDocument(
            tenant_id=tenant_id,
            number=plan_doc.number,
            title=newest.title,
            type_id=doc_type.id,
            category=plan_doc.category,
            origin="external" if plan_doc.type_code == svc.EXTERNAL_TYPE else "internal",
            external_source=plan_doc.external_source,
            revision_scheme=plan_doc.scheme,
            import_batch_id=batch.id,
            owner_user_id=users.get(plan_doc.owner_email or "", actor),
            status="draft",
            review_months=doc_type.review_months,
            created_by=actor,
        )
        db.add(doc)
        await db.flush()
        created: list[Revision] = []
        released = [r for r in plan_doc.revisions if r.status != "draft"]
        for position, p in enumerate(plan_doc.revisions):
            canonical = f"{p.major}.{p.minor}"
            later = next((r for r in released if (r.major, r.minor) > (p.major, p.minor)), None)
            revision = Revision(
                tenant_id=tenant_id,
                document_id=doc.id,
                major=p.major,
                minor=p.minor,
                version_label=None if p.label == canonical else p.label,
                status=p.status,
                title=p.title,
                content=p.content,
                content_hash=svc.content_hash(p.content),
                change_reason=p.change_reason or ("Initial release" if position == 0 else None),
                change_summary=p.change_summary,
                created_by=actor,
                approved_at=_at(p.approved_date) if p.status != "draft" else None,
                effective_date=p.effective_date if p.status != "draft" else None,
                effective_at=_at(p.effective_date) if p.status != "draft" else None,
                superseded_at=_at(later.effective_date) if later and p.status != "draft" else None,
                import_batch_id=batch.id,
                legacy_approved_by=(p.approved_by or None) and p.approved_by[:500],
                legacy_approved_on=p.approved_date,
                legacy_reference=(p.legacy_id or None) and p.legacy_id[:255],
            )
            db.add(revision)
            await db.flush()
            created.append(revision)
            for filename in p.files:
                db.add(
                    ImportFile(
                        tenant_id=tenant_id,
                        batch_id=batch.id,
                        revision_id=revision.id,
                        filename=filename,
                    )
                )
        effective = next((r for r in created if r.status == "effective"), None)
        if effective is not None:
            plan_eff = next(p for p in plan_doc.revisions if p.status == "effective")
            doc.status = "effective"
            doc.effective_revision_id = effective.id
            doc.title = effective.title
            doc.next_review_date = plan_eff.next_review_date or svc.add_months(
                plan_eff.effective_date or svc.today(), doc.review_months
            )
        elif plan_doc.status == "obsolete":
            last = released[-1]
            doc.status = "obsolete"
            doc.obsolete_at = _at(last.effective_date) or svc.now()
            doc.obsolete_reason = (last.obsolete_reason or "Obsolete in the previous system")[:500]
        await record_change(
            db,
            tenant_id,
            actor,
            "imported",
            "dc_document",
            str(doc.id),
            {
                "number": doc.number,
                "batch_id": str(batch.id),
                "versions": [f"{p.label}:{p.status}" for p in plan_doc.revisions],
                "manifest_rows": [p.row for p in plan_doc.revisions],
            },
        )
    await record_change(
        db,
        tenant_id,
        actor,
        "imported",
        "dc_import_batch",
        str(batch.id),
        {
            "source": batch.source_name,
            "documents": batch.documents,
            "revisions": batch.revisions,
            "manifest_file_id": str(manifest_file_id) if manifest_file_id else None,
        },
    )
    return batch


async def missing_files(db: AsyncSession, batch_id: UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(ImportFile)
            .where(ImportFile.batch_id == batch_id, ImportFile.attachment_id.is_(None))
        )
        or 0
    )


def template_csv() -> str:
    import csv
    import io

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(TEMPLATE_COLUMNS)
    writer.writerows(TEMPLATE_EXAMPLE)
    return buffer.getvalue()
