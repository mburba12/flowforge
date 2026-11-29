"""A connected order-to-stock-to-purchasing flow, and the Custom plan.

* products.reorder_point / reorder_quantity: when a product's available stock falls to its
  reorder point, it shows on Purchasing's "Low stock: reorder" list (computed live).
* purchase_order_lines.product_id: a purchase order line can be for a stocked product;
  receiving it adds the quantity to that product's stock.
* billing_accounts.custom_users: the number of people a Custom plan is priced for.

Revision ID: ff_reorder_001
Revises: ff_billing_002
"""

from alembic import op

revision = "ff_reorder_001"
down_revision = "ff_billing_002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE products ADD COLUMN reorder_point numeric(20, 4)")
    op.execute("ALTER TABLE products ADD COLUMN reorder_quantity numeric(20, 4)")
    op.execute(
        "ALTER TABLE purchase_order_lines ADD COLUMN product_id uuid REFERENCES products(id)"
    )
    op.execute(
        "CREATE INDEX ix_purchase_order_lines_product ON purchase_order_lines (product_id)"
        " WHERE product_id IS NOT NULL"
    )
    op.execute("ALTER TABLE billing_accounts ADD COLUMN custom_users integer")
    # The new reference must stay inside one company, like every other.
    op.execute("SELECT ff_install_same_tenant_triggers()")


def downgrade() -> None:
    op.execute("ALTER TABLE billing_accounts DROP COLUMN IF EXISTS custom_users")
    op.execute("DROP INDEX IF EXISTS ix_purchase_order_lines_product")
    op.execute("ALTER TABLE purchase_order_lines DROP COLUMN IF EXISTS product_id")
    op.execute("ALTER TABLE products DROP COLUMN IF EXISTS reorder_quantity")
    op.execute("ALTER TABLE products DROP COLUMN IF EXISTS reorder_point")
    op.execute("SELECT ff_install_same_tenant_triggers()")
