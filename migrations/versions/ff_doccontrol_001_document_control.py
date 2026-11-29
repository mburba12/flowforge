"""Document control: controlled documents, revisions, review and approval, change orders,
read-and-understood training, links and periodic review.

* dc_document_types: kinds of controlled document (SOP, Work instruction, Form, Policy...),
  each with its own number prefix (SOP-0001), review interval, retention period for
  obsolete documents (ISO 13485 4.2.4) and whether a new effective revision needs
  read-and-understood training.
* dc_documents: one controlled document (number, title, type, owner, status, the
  effective revision, next periodic review date; origin internal or external, with the
  external source, ISO 13485 4.2.4 f).
* dc_revisions: every version of a document (major.minor), its text, what changed and
  why, and its lifecycle: draft -> in_review -> approved -> effective -> superseded
  (or obsolete). Files per revision are attachments (record_type 'dc_revision').
* dc_tasks: review and approval assignments (person, due date, decision, comment, the
  electronic signature that decided it and the fingerprint of the exact content it
  approved, 21 CFR 11.70).
* dc_comments: review comments on a revision or change order.
* dc_change_orders / dc_change_order_items: change orders that bundle revisions and
  route them for approval together (DCO-0001).
* dc_training_requirements / dc_training_records: who must read a document (people or
  roles), and their read-and-understood acknowledgement of each effective revision.
* dc_links: references from a document to another document or any other record.
* dc_periodic_reviews: each completed periodic review and its outcome.
* dc_import_batches / dc_import_files: bringing an existing quality management system in,
  every document with its full revision history (version labels such as 3.1 or C kept,
  original approvers and dates kept as imported facts) and the files of each revision.
  An import stays open (its documents locked) until a person certifies, with an
  electronic signature, that the imported records are accurate and complete copies.

Every table: tenant_id with forced row-level security, same-tenant references and (in
Part 11 workspaces) record history.

Also: the application role loses UPDATE and DELETE on e_signatures, record_history and
record_history_seals. ff_part11_001 granted only SELECT / INSERT, but the schema's default
privileges had already given the role every privilege on new tables; the ff_protect
trigger blocked changes regardless, and now the privileges agree (21 CFR 11.10(c), (e)).
Removing a whole workspace still cascades (foreign-key actions run as the table owner).

Revision ID: ff_doccontrol_001
Revises: ff_reorder_001
"""

from alembic import op

revision = "ff_doccontrol_001"
down_revision = "ff_reorder_001"
branch_labels = None
depends_on = None

_PREDICATE = "tenant_id = (NULLIF(current_setting('app.current_tenant_id', true), ''))::uuid"
_BASE = (
    "id uuid PRIMARY KEY DEFAULT gen_random_uuid(),"
    " tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,"
    " created_at timestamptz NOT NULL DEFAULT now(),"
)

TABLES: dict[str, str] = {
    "dc_import_batches": """
        source_name varchar(255) NOT NULL,
        status varchar(12) NOT NULL DEFAULT 'open',
        created_by uuid NOT NULL REFERENCES users(id),
        manifest_file_id uuid REFERENCES attachments(id),
        documents integer NOT NULL DEFAULT 0,
        revisions integer NOT NULL DEFAULT 0,
        note varchar(2000),
        certified_at timestamptz,
        certified_by uuid REFERENCES users(id),
        signature_id uuid REFERENCES e_signatures(id),
        cancelled_at timestamptz,
        CONSTRAINT ck_dc_import_batches_status CHECK (status IN ('open', 'certified', 'cancelled'))
    """,
    "dc_document_types": """
        code varchar(20) NOT NULL,
        name varchar(120) NOT NULL,
        prefix varchar(12) NOT NULL,
        review_months integer NOT NULL DEFAULT 12,
        training_required boolean NOT NULL DEFAULT true,
        retention_years integer NOT NULL DEFAULT 15,
        is_active boolean NOT NULL DEFAULT true,
        CONSTRAINT uq_dc_document_types_code UNIQUE (tenant_id, code),
        CONSTRAINT uq_dc_document_types_prefix UNIQUE (tenant_id, prefix)
    """,
    "dc_documents": """
        number varchar(40) NOT NULL,
        title varchar(255) NOT NULL,
        type_id uuid NOT NULL REFERENCES dc_document_types(id),
        category varchar(120),
        description text,
        origin varchar(10) NOT NULL DEFAULT 'internal',
        external_source varchar(255),
        revision_scheme varchar(8) NOT NULL DEFAULT 'numeric',
        import_batch_id uuid REFERENCES dc_import_batches(id) ON DELETE SET NULL,
        owner_user_id uuid NOT NULL REFERENCES users(id),
        status varchar(20) NOT NULL DEFAULT 'draft',
        effective_revision_id uuid,
        review_months integer NOT NULL DEFAULT 12,
        next_review_date date,
        created_by uuid NOT NULL REFERENCES users(id),
        updated_at timestamptz NOT NULL DEFAULT now(),
        obsolete_at timestamptz,
        obsolete_reason varchar(500),
        CONSTRAINT uq_dc_documents_number UNIQUE (tenant_id, number),
        CONSTRAINT ck_dc_documents_origin CHECK (origin IN ('internal', 'external')),
        CONSTRAINT ck_dc_documents_scheme CHECK (revision_scheme IN ('numeric', 'alpha')),
        CONSTRAINT ck_dc_documents_status CHECK
            (status IN ('draft', 'in_review', 'effective', 'obsolete'))
    """,
    "dc_change_orders": """
        number varchar(40) NOT NULL,
        title varchar(255) NOT NULL,
        reason text NOT NULL,
        impact text,
        priority varchar(10) NOT NULL DEFAULT 'normal',
        status varchar(20) NOT NULL DEFAULT 'draft',
        created_by uuid NOT NULL REFERENCES users(id),
        updated_at timestamptz NOT NULL DEFAULT now(),
        submitted_at timestamptz,
        decided_at timestamptz,
        implemented_at timestamptz,
        CONSTRAINT uq_dc_change_orders_number UNIQUE (tenant_id, number),
        CONSTRAINT ck_dc_change_orders_status CHECK
            (status IN ('draft', 'in_review', 'approved', 'implemented', 'cancelled')),
        CONSTRAINT ck_dc_change_orders_priority CHECK (priority IN ('low', 'normal', 'high'))
    """,
    "dc_revisions": """
        document_id uuid NOT NULL REFERENCES dc_documents(id) ON DELETE CASCADE,
        major integer NOT NULL,
        minor integer NOT NULL,
        version_label varchar(20),
        status varchar(20) NOT NULL DEFAULT 'draft',
        title varchar(255) NOT NULL,
        content text NOT NULL DEFAULT '',
        content_hash char(64) NOT NULL,
        change_summary varchar(1000),
        change_reason varchar(1000),
        change_order_id uuid REFERENCES dc_change_orders(id) ON DELETE SET NULL,
        created_by uuid NOT NULL REFERENCES users(id),
        updated_at timestamptz NOT NULL DEFAULT now(),
        submitted_at timestamptz,
        approved_at timestamptz,
        effective_date date,
        effective_at timestamptz,
        superseded_at timestamptz,
        import_batch_id uuid REFERENCES dc_import_batches(id) ON DELETE SET NULL,
        legacy_approved_by varchar(500),
        legacy_approved_on date,
        legacy_reference varchar(255),
        CONSTRAINT uq_dc_revisions_version UNIQUE (document_id, major, minor),
        CONSTRAINT ck_dc_revisions_status CHECK
            (status IN ('draft', 'in_review', 'approved', 'effective', 'superseded',
                        'obsolete', 'withdrawn'))
    """,
    "dc_change_order_items": """
        change_order_id uuid NOT NULL REFERENCES dc_change_orders(id) ON DELETE CASCADE,
        revision_id uuid NOT NULL REFERENCES dc_revisions(id) ON DELETE CASCADE,
        CONSTRAINT uq_dc_change_order_items_revision UNIQUE (revision_id)
    """,
    "dc_tasks": """
        revision_id uuid REFERENCES dc_revisions(id) ON DELETE CASCADE,
        change_order_id uuid REFERENCES dc_change_orders(id) ON DELETE CASCADE,
        kind varchar(10) NOT NULL,
        assignee_user_id uuid NOT NULL REFERENCES users(id),
        due_date date,
        status varchar(12) NOT NULL DEFAULT 'pending',
        round integer NOT NULL DEFAULT 1,
        decided_at timestamptz,
        comment varchar(2000),
        signature_id uuid REFERENCES e_signatures(id),
        content_hash char(64),
        assigned_by uuid NOT NULL REFERENCES users(id),
        CONSTRAINT ck_dc_tasks_kind CHECK (kind IN ('review', 'approval')),
        CONSTRAINT ck_dc_tasks_status CHECK
            (status IN ('waiting', 'pending', 'approved', 'rejected', 'cancelled')),
        CONSTRAINT ck_dc_tasks_subject CHECK
            ((revision_id IS NULL) <> (change_order_id IS NULL))
    """,
    "dc_comments": """
        revision_id uuid REFERENCES dc_revisions(id) ON DELETE CASCADE,
        change_order_id uuid REFERENCES dc_change_orders(id) ON DELETE CASCADE,
        author_user_id uuid NOT NULL REFERENCES users(id),
        body varchar(4000) NOT NULL,
        resolved boolean NOT NULL DEFAULT false,
        CONSTRAINT ck_dc_comments_subject CHECK
            ((revision_id IS NULL) <> (change_order_id IS NULL))
    """,
    "dc_training_requirements": """
        document_id uuid NOT NULL REFERENCES dc_documents(id) ON DELETE CASCADE,
        user_id uuid REFERENCES users(id) ON DELETE CASCADE,
        role_id uuid REFERENCES roles(id) ON DELETE CASCADE,
        due_days integer NOT NULL DEFAULT 14,
        created_by uuid NOT NULL REFERENCES users(id),
        CONSTRAINT ck_dc_training_requirements_who CHECK
            ((user_id IS NULL) <> (role_id IS NULL))
    """,
    "dc_training_records": """
        document_id uuid NOT NULL REFERENCES dc_documents(id) ON DELETE CASCADE,
        revision_id uuid NOT NULL REFERENCES dc_revisions(id) ON DELETE CASCADE,
        user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        due_date date,
        status varchar(14) NOT NULL DEFAULT 'pending',
        acknowledged_at timestamptz,
        signature_id uuid REFERENCES e_signatures(id),
        CONSTRAINT uq_dc_training_records UNIQUE (revision_id, user_id),
        CONSTRAINT ck_dc_training_records_status CHECK
            (status IN ('pending', 'acknowledged', 'cancelled'))
    """,
    "dc_links": """
        document_id uuid NOT NULL REFERENCES dc_documents(id) ON DELETE CASCADE,
        relation varchar(20) NOT NULL DEFAULT 'references',
        target_document_id uuid REFERENCES dc_documents(id) ON DELETE CASCADE,
        target_type varchar(60),
        target_ref varchar(200),
        note varchar(500),
        created_by uuid NOT NULL REFERENCES users(id),
        CONSTRAINT ck_dc_links_relation CHECK
            (relation IN ('references', 'related', 'implements', 'parent', 'child')),
        CONSTRAINT ck_dc_links_target CHECK
            (target_document_id IS NOT NULL OR (target_type IS NOT NULL AND target_ref IS NOT NULL))
    """,
    "dc_import_files": """
        batch_id uuid NOT NULL REFERENCES dc_import_batches(id) ON DELETE CASCADE,
        revision_id uuid NOT NULL REFERENCES dc_revisions(id) ON DELETE CASCADE,
        filename varchar(255) NOT NULL,
        attachment_id uuid REFERENCES attachments(id),
        CONSTRAINT uq_dc_import_files UNIQUE (revision_id, filename)
    """,
    "dc_periodic_reviews": """
        document_id uuid NOT NULL REFERENCES dc_documents(id) ON DELETE CASCADE,
        reviewed_by uuid NOT NULL REFERENCES users(id),
        outcome varchar(12) NOT NULL,
        note varchar(2000),
        next_review_date date,
        CONSTRAINT ck_dc_periodic_reviews_outcome CHECK
            (outcome IN ('no_change', 'revise', 'obsolete'))
    """,
}

_APPEND_ONLY = ("e_signatures", "record_history", "record_history_seals")

INDEXES = (
    "CREATE INDEX ix_dc_documents_status ON dc_documents (tenant_id, status)",
    "CREATE INDEX ix_dc_documents_review ON dc_documents (tenant_id, next_review_date)"
    " WHERE status = 'effective'",
    "CREATE INDEX ix_dc_revisions_document ON dc_revisions (document_id, major, minor)",
    "CREATE INDEX ix_dc_tasks_assignee ON dc_tasks (tenant_id, assignee_user_id, status)",
    "CREATE INDEX ix_dc_tasks_revision ON dc_tasks (revision_id)",
    "CREATE INDEX ix_dc_tasks_change_order ON dc_tasks (change_order_id)",
    "CREATE INDEX ix_dc_comments_revision ON dc_comments (revision_id)",
    "CREATE INDEX ix_dc_training_records_user ON dc_training_records (tenant_id, user_id, status)",
    "CREATE INDEX ix_dc_training_records_document ON dc_training_records (document_id)",
    "CREATE INDEX ix_dc_links_document ON dc_links (document_id)",
    "CREATE INDEX ix_dc_links_target ON dc_links (target_document_id)",
    "CREATE INDEX ix_dc_import_files_batch ON dc_import_files (batch_id)",
    "CREATE INDEX ix_dc_change_order_items_co ON dc_change_order_items (change_order_id)",
)


def upgrade() -> None:
    for table, columns in TABLES.items():
        op.execute(f"CREATE TABLE {table} ({_BASE}{columns})")
        op.execute(f"CREATE INDEX ix_{table}_tenant_id ON {table} (tenant_id)")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table}"
            f" FOR ALL USING ({_PREDICATE}) WITH CHECK ({_PREDICATE})"
        )
        op.execute(
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
            f" GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO flowforge_app;"
            " END IF; END $$"
        )
    op.execute(
        "ALTER TABLE dc_documents ADD CONSTRAINT fk_dc_documents_effective_revision"
        " FOREIGN KEY (effective_revision_id) REFERENCES dc_revisions(id) ON DELETE SET NULL"
    )
    for statement in INDEXES:
        op.execute(statement)
    # Signatures, record history and the audit trail: insert and read only, for the
    # application role. audit_entries was already revoked by ff_part11_001, but a database
    # restored from a pg_dump backup gets the default privileges back; revoke it again.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
        f" REVOKE UPDATE, DELETE, TRUNCATE ON {', '.join((*_APPEND_ONLY, 'audit_entries'))}"
        " FROM flowforge_app; END IF; END $$"
    )
    # References stay inside one company; Part 11 workspaces keep the record history.
    op.execute("SELECT ff_install_same_tenant_triggers()")
    op.execute("SELECT ff_install_history_triggers()")


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
        f" GRANT UPDATE, DELETE ON {', '.join(_APPEND_ONLY)} TO flowforge_app;"
        " END IF; END $$"
    )
    op.execute(
        "ALTER TABLE dc_documents DROP CONSTRAINT IF EXISTS fk_dc_documents_effective_revision"
    )
    for table in reversed(list(TABLES)):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("SELECT ff_install_same_tenant_triggers()")
