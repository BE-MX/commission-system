"""Store the PayPal bill number on an invoice."""
from alembic import op
import sqlalchemy as sa

revision = "288_invoice_paypal_bill_no"
down_revision = "287_qr_inventory_labels"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ark_invoices", sa.Column(
        "paypal_invoice_no", sa.String(64), nullable=True, comment="PayPal账单号（PayPal DHL9610必填）"))


def downgrade():
    raise RuntimeError("PayPal bill numbers require an explicit retention decision")
