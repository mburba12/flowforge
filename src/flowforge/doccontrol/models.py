"""Document control tables (migration ff_doccontrol_001)."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from flowforge.db.base import Base


class _Tenant:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportBatch(_Tenant, Base):
    """One import of an existing quality management system."""

    __tablename__ = "dc_import_batches"
    source_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(12), default="open")
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    manifest_file_id: Mapped[UUID | None] = mapped_column(ForeignKey("attachments.id"))
    documents: Mapped[int] = mapped_column(Integer, default=0)
    revisions: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str | None] = mapped_column(String(2000))
    certified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    certified_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    signature_id: Mapped[UUID | None] = mapped_column(ForeignKey("e_signatures.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportFile(_Tenant, Base):
    """A file a revision of an import needs (attached once uploaded)."""

    __tablename__ = "dc_import_files"
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("dc_import_batches.id", ondelete="CASCADE"))
    revision_id: Mapped[UUID] = mapped_column(ForeignKey("dc_revisions.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    attachment_id: Mapped[UUID | None] = mapped_column(ForeignKey("attachments.id"))


class DocumentType(_Tenant, Base):
    __tablename__ = "dc_document_types"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    prefix: Mapped[str] = mapped_column(String(12))
    review_months: Mapped[int] = mapped_column(Integer, default=12)
    training_required: Mapped[bool] = mapped_column(Boolean, default=True)
    retention_years: Mapped[int] = mapped_column(Integer, default=15)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ControlledDocument(_Tenant, Base):
    __tablename__ = "dc_documents"
    number: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(255))
    type_id: Mapped[UUID] = mapped_column(ForeignKey("dc_document_types.id"))
    category: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(10), default="internal")
    external_source: Mapped[str | None] = mapped_column(String(255))
    revision_scheme: Mapped[str] = mapped_column(String(8), default="numeric")
    import_batch_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_import_batches.id", ondelete="SET NULL")
    )
    owner_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    effective_revision_id: Mapped[UUID | None] = mapped_column()
    review_months: Mapped[int] = mapped_column(Integer, default=12)
    next_review_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    obsolete_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    obsolete_reason: Mapped[str | None] = mapped_column(String(500))


class ChangeOrder(_Tenant, Base):
    __tablename__ = "dc_change_orders"
    number: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(Text)
    impact: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    implemented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Revision(_Tenant, Base):
    __tablename__ = "dc_revisions"
    document_id: Mapped[UUID] = mapped_column(ForeignKey("dc_documents.id", ondelete="CASCADE"))
    major: Mapped[int] = mapped_column(Integer)
    minor: Mapped[int] = mapped_column(Integer)
    version_label: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64))
    change_summary: Mapped[str | None] = mapped_column(String(1000))
    change_reason: Mapped[str | None] = mapped_column(String(1000))
    change_order_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_change_orders.id", ondelete="SET NULL")
    )
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_date: Mapped[date | None] = mapped_column(Date)
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    import_batch_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_import_batches.id", ondelete="SET NULL")
    )
    legacy_approved_by: Mapped[str | None] = mapped_column(String(500))
    legacy_approved_on: Mapped[date | None] = mapped_column(Date)
    legacy_reference: Mapped[str | None] = mapped_column(String(255))

    @property
    def label(self) -> str:
        return self.version_label or f"{self.major}.{self.minor}"


class ChangeOrderItem(_Tenant, Base):
    __tablename__ = "dc_change_order_items"
    change_order_id: Mapped[UUID] = mapped_column(
        ForeignKey("dc_change_orders.id", ondelete="CASCADE")
    )
    revision_id: Mapped[UUID] = mapped_column(ForeignKey("dc_revisions.id", ondelete="CASCADE"))


class Task(_Tenant, Base):
    """A review or approval assignment on a revision or a change order."""

    __tablename__ = "dc_tasks"
    revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_revisions.id", ondelete="CASCADE")
    )
    change_order_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_change_orders.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(10))
    assignee_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    round: Mapped[int] = mapped_column(Integer, default=1)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(String(2000))
    signature_id: Mapped[UUID | None] = mapped_column(ForeignKey("e_signatures.id"))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    assigned_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))


class Comment(_Tenant, Base):
    __tablename__ = "dc_comments"
    revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_revisions.id", ondelete="CASCADE")
    )
    change_order_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_change_orders.id", ondelete="CASCADE")
    )
    author_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(String(4000))
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class TrainingRequirement(_Tenant, Base):
    __tablename__ = "dc_training_requirements"
    document_id: Mapped[UUID] = mapped_column(ForeignKey("dc_documents.id", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_id: Mapped[UUID | None] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    due_days: Mapped[int] = mapped_column(Integer, default=14)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))


class TrainingRecord(_Tenant, Base):
    __tablename__ = "dc_training_records"
    document_id: Mapped[UUID] = mapped_column(ForeignKey("dc_documents.id", ondelete="CASCADE"))
    revision_id: Mapped[UUID] = mapped_column(ForeignKey("dc_revisions.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(14), default="pending")
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signature_id: Mapped[UUID | None] = mapped_column(ForeignKey("e_signatures.id"))


class Link(_Tenant, Base):
    __tablename__ = "dc_links"
    document_id: Mapped[UUID] = mapped_column(ForeignKey("dc_documents.id", ondelete="CASCADE"))
    relation: Mapped[str] = mapped_column(String(20), default="references")
    target_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dc_documents.id", ondelete="CASCADE")
    )
    target_type: Mapped[str | None] = mapped_column(String(60))
    target_ref: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))


class PeriodicReview(_Tenant, Base):
    __tablename__ = "dc_periodic_reviews"
    document_id: Mapped[UUID] = mapped_column(ForeignKey("dc_documents.id", ondelete="CASCADE"))
    reviewed_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    outcome: Mapped[str] = mapped_column(String(12))
    note: Mapped[str | None] = mapped_column(String(2000))
    next_review_date: Mapped[date | None] = mapped_column(Date)
