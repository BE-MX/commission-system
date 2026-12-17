"""Let product families describe accessories (non-color option levels, no grade or gram weight).

Additive and nullable only: existing hair families keep option_axes_json NULL and behave as before.
"""
from alembic import op
import sqlalchemy as sa

revision = "306_portal_accessory_families"
down_revision = "305_invoice_declarations"
branch_labels = None
depends_on = None

FAMILIES = "ark_order_portal_product_families"
ITEMS = "ark_order_portal_catalog_items"
NULLABLE_COLUMNS = (
    ("sale_unit", sa.String(32), "销售单位，须与成员商品一致"),
    ("unit_weight_grams", sa.Numeric(14, 6), "每销售单位克重，用于总重与运费"),
)


def _nullability(nullable):
    with op.batch_alter_table(FAMILIES) as batch:
        for name, kind, comment in NULLABLE_COLUMNS:
            batch.alter_column(name, existing_type=kind, existing_comment=comment,
                               existing_nullable=not nullable, nullable=nullable)


def upgrade():
    op.add_column(FAMILIES, sa.Column("option_axes_json", sa.JSON(), nullable=True,
        comment="配件产品族的规格层级，如包装与大小；空值表示头发产品族"))
    op.add_column(ITEMS, sa.Column("option_values_json", sa.JSON(), nullable=True,
        comment="配件商品的规格值，顺序对应产品族规格层级；空值表示未按规格归类"))
    _nullability(True)


def downgrade():
    bind = op.get_bind()
    used = bind.execute(sa.text(f"SELECT (SELECT COUNT(*) FROM {FAMILIES} WHERE option_axes_json IS NOT NULL "
        f"OR sale_unit IS NULL OR unit_weight_grams IS NULL) + "
        f"(SELECT COUNT(*) FROM {ITEMS} WHERE option_values_json IS NOT NULL)")).scalar_one()
    if used:
        raise RuntimeError("Accessory families exist; move their items out and remove the families before downgrade.")
    _nullability(False)
    op.drop_column(ITEMS, "option_values_json")
    op.drop_column(FAMILIES, "option_axes_json")
