"""21 CFR Part 11: computer-generated record history, protected audit records, e-signatures.

* Part 11 mode is opt-in per workspace (tenant_compliance.part11_enabled, Settings): only
  those workspaces keep a record history and need e-signatures. Protecting audit_entries
  from edits and deletes applies to everyone.
* record_history: one row per create / change / delete of every tenant record, written by
  the database itself (trigger ff_capture_history on every tenant table): server time,
  the signed-in user, the table and record, old and new values of the changed fields,
  and the reason when one was given. Secret columns are masked. Each row carries a
  SHA-256 fingerprint (ff_history_hash); record_history_seals chain the fingerprints in
  order and sign each chain segment (HMAC, server key), so any edit, deletion or
  insertion is detectable (GET /api/v1/record-history/verify).
* audit_entries, record_history, record_history_seals and e_signatures cannot be
  updated or deleted (trigger ff_protect_audit; the app role has no UPDATE / DELETE).
  Deleting a whole workspace still removes its rows through the tenant cascade.
* e_signatures: printed name, date and time, meaning, and a fingerprint binding the
  signature to the exact version of the signed record.
* tenant_compliance: per workspace, whether Part 11 mode (history and e-signatures) is on.

New tables in later migrations get history with: SELECT ff_install_history_triggers();

Revision ID: ff_part11_001
Revises: ff_security_002
"""

from alembic import op

revision = "ff_part11_001"
down_revision = "ff_security_002"
branch_labels = None
depends_on = None

_PREDICATE = "tenant_id = (NULLIF(current_setting('app.current_tenant_id', true), ''))::uuid"
# Derived or technical tables (no business record of their own).
_EXCLUDED = (
    "record_history",
    "record_history_seals",
    "audit_entries",
    "account_balances",
    "inventory_balances",
    "usage_days",
    "user_preferences",
)


def _grant(table: str, privileges: str) -> str:
    return (
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
        f" GRANT {privileges} ON {table} TO flowforge_app; END IF; END $$"
    )


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_tenant_isolation ON {table}"
        f" FOR ALL USING ({_PREDICATE}) WITH CHECK ({_PREDICATE})"
    )


def upgrade() -> None:
    # ---------------------------------------------------------------- record history
    op.execute(
        """
        CREATE TABLE record_history (
            id bigserial PRIMARY KEY,
            tenant_id uuid NOT NULL,
            occurred_at timestamptz NOT NULL,
            table_name varchar(80) NOT NULL,
            record_id varchar(100),
            operation varchar(6) NOT NULL,
            actor_user_id uuid,
            old_values jsonb,
            new_values jsonb,
            reason varchar(500),
            row_hash char(64) NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_record_history_record ON record_history (tenant_id, table_name, record_id, id)"
    )
    op.execute("CREATE INDEX ix_record_history_tenant_id ON record_history (tenant_id, id)")
    op.execute("CREATE INDEX ix_record_history_time ON record_history (tenant_id, occurred_at)")
    _rls("record_history")
    op.execute(_grant("record_history", "SELECT"))
    op.execute(_grant("record_history_id_seq", "USAGE"))

    op.execute(
        """
        CREATE TABLE record_history_seals (
            id bigserial PRIMARY KEY,
            tenant_id uuid NOT NULL,
            sealed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            from_id bigint NOT NULL,
            to_id bigint NOT NULL,
            entries integer NOT NULL,
            chain_hash char(64) NOT NULL,
            key_id varchar(16) NOT NULL,
            signature char(64) NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_record_history_seals ON record_history_seals (tenant_id, to_id)")
    _rls("record_history_seals")
    op.execute(_grant("record_history_seals", "SELECT, INSERT"))
    op.execute(_grant("record_history_seals_id_seq", "USAGE"))

    # One definition of the fingerprint, used when writing and when verifying.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION ff_history_hash(
            p_tenant uuid, p_table text, p_record text, p_operation text, p_actor uuid,
            p_at timestamptz, p_old jsonb, p_new jsonb, p_reason text)
        RETURNS char(64) LANGUAGE sql IMMUTABLE AS $$
            SELECT encode(sha256(convert_to(concat_ws('|',
                p_tenant::text, p_table, coalesce(p_record, ''), p_operation,
                coalesce(p_actor::text, ''),
                to_char(p_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'),
                coalesce(p_old::text, ''), coalesce(p_new::text, ''), coalesce(p_reason, '')),
                'UTF8')), 'hex')
        $$
        """
    )
    op.execute(
        r"""
        CREATE OR REPLACE FUNCTION ff_history_mask(p jsonb) RETURNS jsonb
        LANGUAGE sql IMMUTABLE AS $$
            SELECT CASE WHEN p IS NULL THEN NULL ELSE coalesce((
                SELECT jsonb_object_agg(key,
                    CASE
                        WHEN key ~* '(password|secret|token|encrypted|credential)' AND value <> 'null'::jsonb
                            THEN to_jsonb('[protected]'::text)
                        WHEN jsonb_typeof(value) = 'string' AND length(value #>> '{}') > 2000
                            THEN to_jsonb('sha256:' || encode(sha256(convert_to(value #>> '{}', 'UTF8')), 'hex'))
                        ELSE value
                    END)
                FROM jsonb_each(p)), '{}'::jsonb) END
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION ff_capture_history() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE
            o jsonb; n jsonb; old_changed jsonb; new_changed jsonb;
            t uuid; rid text; actor uuid; why text; at timestamptz := clock_timestamp();
        BEGIN
            IF TG_OP = 'INSERT' THEN
                n := to_jsonb(NEW);
            ELSIF TG_OP = 'DELETE' THEN
                o := to_jsonb(OLD);
            ELSE
                o := to_jsonb(OLD); n := to_jsonb(NEW);
                SELECT jsonb_object_agg(key, value) INTO new_changed
                  FROM jsonb_each(n) WHERE o -> key IS DISTINCT FROM value;
                IF new_changed IS NULL THEN RETURN NULL; END IF;
                SELECT jsonb_object_agg(key, o -> key) INTO old_changed
                  FROM jsonb_each(new_changed);
                o := old_changed; n := new_changed;
            END IF;
            t := coalesce(to_jsonb(coalesce(NEW, OLD)) ->> 'tenant_id', '')::uuid;
            -- Only workspaces that turned on Part 11 mode keep a record history (switching
            -- the mode itself is always recorded, on and off).
            IF TG_TABLE_NAME <> 'tenant_compliance' AND NOT EXISTS (
                SELECT 1 FROM tenant_compliance c WHERE c.tenant_id = t AND c.part11_enabled
            ) THEN
                RETURN NULL;
            END IF;
            rid := to_jsonb(coalesce(NEW, OLD)) ->> 'id';
            actor := nullif(nullif(current_setting('app.current_user_id', true), ''),
                            '00000000-0000-0000-0000-000000000000')::uuid;
            why := nullif(current_setting('app.change_reason', true), '');
            o := ff_history_mask(o); n := ff_history_mask(n);
            INSERT INTO record_history (tenant_id, occurred_at, table_name, record_id, operation,
                                        actor_user_id, old_values, new_values, reason, row_hash)
            VALUES (t, at, TG_TABLE_NAME, rid, TG_OP, actor, o, n, why,
                    ff_history_hash(t, TG_TABLE_NAME, rid, TG_OP, actor, at, o, n, why));
            RETURN NULL;
        END
        $$
        """
    )
    excluded = ", ".join(f"'{t}'" for t in _EXCLUDED)
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION ff_install_history_triggers() RETURNS integer
        LANGUAGE plpgsql AS $$
        DECLARE r record; installed integer := 0;
        BEGIN
            FOR r IN
                SELECT c.relname FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped
                WHERE n.nspname = 'public' AND c.relkind = 'r'
                  AND c.relname NOT IN ({excluded})
                  AND NOT EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid = c.oid AND g.tgname = 'ff_history')
            LOOP
                EXECUTE format('CREATE TRIGGER ff_history AFTER INSERT OR UPDATE OR DELETE ON public.%I'
                               ' FOR EACH ROW EXECUTE FUNCTION ff_capture_history()', r.relname);
                installed := installed + 1;
            END LOOP;
            RETURN installed;
        END
        $$
        """
    )

    # ---------------------------------------------------------------- e-signatures
    op.execute(
        """
        CREATE TABLE e_signatures (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            signed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            user_id uuid NOT NULL REFERENCES users(id),
            printed_name varchar(200) NOT NULL,
            email varchar(320) NOT NULL,
            meaning varchar(60) NOT NULL,
            action varchar(40) NOT NULL,
            record_type varchar(80) NOT NULL,
            record_id varchar(100) NOT NULL,
            record_hash char(64) NOT NULL,
            reason varchar(500),
            signature_hash char(64) NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_e_signatures_record ON e_signatures (tenant_id, record_id)")
    _rls("e_signatures")
    op.execute(_grant("e_signatures", "SELECT, INSERT"))

    op.execute(
        """
        CREATE TABLE tenant_compliance (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            part11_enabled boolean NOT NULL DEFAULT false,
            esign_required boolean NOT NULL DEFAULT false,
            changed_at timestamptz,
            changed_by uuid REFERENCES users(id),
            CONSTRAINT uq_tenant_compliance UNIQUE (tenant_id)
        )
        """
    )
    op.execute("CREATE INDEX ix_tenant_compliance_tenant_id ON tenant_compliance (tenant_id)")
    _rls("tenant_compliance")
    op.execute(_grant("tenant_compliance", "SELECT, INSERT, UPDATE"))
    op.execute("SELECT ff_install_same_tenant_triggers()")

    # ---------------------------------------------------------------- protect audit records
    op.execute(
        """
        CREATE OR REPLACE FUNCTION ff_protect_audit() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            -- Removing a whole workspace cascades from tenants (nested trigger); allowed.
            IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'Audit records cannot be changed or deleted (%)', TG_TABLE_NAME
                USING ERRCODE = 'insufficient_privilege';
        END
        $$
        """
    )
    for table in ("audit_entries", "record_history", "record_history_seals", "e_signatures"):
        op.execute(
            f"CREATE TRIGGER ff_protect BEFORE UPDATE OR DELETE ON {table}"
            " FOR EACH ROW EXECUTE FUNCTION ff_protect_audit()"
        )
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
        " REVOKE UPDATE, DELETE ON audit_entries FROM flowforge_app; END IF; END $$"
    )

    # History on every tenant table (including the new e_signatures and tenant_compliance).
    op.execute("SELECT ff_install_history_triggers()")


def downgrade() -> None:
    op.execute(
        "DO $$ DECLARE r record; BEGIN FOR r IN SELECT c.relname FROM pg_trigger g"
        " JOIN pg_class c ON c.oid = g.tgrelid WHERE g.tgname = 'ff_history' LOOP"
        " EXECUTE format('DROP TRIGGER ff_history ON public.%I', r.relname); END LOOP; END $$"
    )
    for table in ("audit_entries", "record_history", "record_history_seals", "e_signatures"):
        op.execute(f"DROP TRIGGER IF EXISTS ff_protect ON {table}")
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
        " GRANT UPDATE, DELETE ON audit_entries TO flowforge_app; END IF; END $$"
    )
    op.execute("DROP TABLE IF EXISTS tenant_compliance")
    op.execute("DROP TABLE IF EXISTS e_signatures")
    op.execute("DROP TABLE IF EXISTS record_history_seals")
    op.execute("DROP TABLE IF EXISTS record_history")
    for fn in (
        "ff_install_history_triggers()",
        "ff_capture_history()",
        "ff_history_mask(jsonb)",
        "ff_history_hash(uuid, text, text, text, uuid, timestamptz, jsonb, jsonb, text)",
        "ff_protect_audit()",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
