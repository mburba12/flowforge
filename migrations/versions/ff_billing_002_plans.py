"""Monthly plans (Starter, Business, Enterprise) instead of pure usage pricing.

* billing_accounts.plan: the workspace's plan; existing workspaces start on Starter.
* usage_days.ai_questions: Krov AI questions asked per day (each plan includes a number
  per month).

Revision ID: ff_billing_002
Revises: ff_demo_001
"""

from alembic import op

revision = "ff_billing_002"
down_revision = "ff_demo_001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE billing_accounts ADD COLUMN plan varchar(20) NOT NULL DEFAULT 'starter'"
    )
    op.execute("ALTER TABLE usage_days ADD COLUMN ai_questions integer NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE usage_days DROP COLUMN IF EXISTS ai_questions")
    op.execute("ALTER TABLE billing_accounts DROP COLUMN IF EXISTS plan")
