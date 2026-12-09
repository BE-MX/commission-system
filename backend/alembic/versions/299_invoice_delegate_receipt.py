"""Allow explicitly opted-in order delegates to register ordinary receipts."""
from alembic import op
import sqlalchemy as sa


revision = "299_invoice_delegate_receipt"
down_revision = "298_portal_family_cover"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ark_invoice_delegate_grants", sa.Column(
        "can_register_receipts", sa.Boolean(), nullable=False, server_default=sa.false(),
        comment="允许补登记该业务员名下本人代开的普通订单回款"))


def downgrade():
    op.drop_column("ark_invoice_delegate_grants", "can_register_receipts")
