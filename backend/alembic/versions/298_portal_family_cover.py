"""Add an independent approved cover reference to product families."""
from alembic import op
import sqlalchemy as sa

revision = "298_portal_family_cover"
down_revision = "296_domestic_adjustment_vouchers"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ark_order_portal_product_families", sa.Column(
        "cover_image_asset_id", sa.String(64), nullable=True, comment="产品族独立封面的已批准素材版本引用"))


def downgrade():
    op.drop_column("ark_order_portal_product_families", "cover_image_asset_id")
