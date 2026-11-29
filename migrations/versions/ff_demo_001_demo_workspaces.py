"""Demo companies: fake workspaces handed to website visitors, one per visitor, for 24 hours.

* demo_workspaces: which tenants are demo companies, whether they are filled and ready,
  when a visitor took one, when it expires, and the hashed key that lets the same
  visitor come back to it. Looked up before anyone is signed in, so not tenant-scoped
  (like tenants itself), so the column is demo_tenant_id rather than tenant_id (which
  marks a company table that must have row-level security). Deleting the tenant
  removes the row.

Revision ID: ff_demo_001
Revises: ff_part11_001
"""

from alembic import op

revision = "ff_demo_001"
down_revision = "ff_part11_001"
branch_labels = None
depends_on = None

_GRANT = (
    "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowforge_app') THEN"
    " GRANT SELECT, INSERT, UPDATE, DELETE ON demo_workspaces TO flowforge_app;"
    " END IF; END $$"
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE demo_workspaces (
            demo_tenant_id uuid PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
            owner_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            ready_at timestamptz,
            claimed_at timestamptz,
            expires_at timestamptz,
            resume_hash char(64) UNIQUE
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_demo_workspaces_ready ON demo_workspaces (ready_at) WHERE claimed_at IS NULL"
    )
    op.execute(_GRANT)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS demo_workspaces")
