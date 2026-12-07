"""Add warehouse QR pilot settings and staff assignments."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "293_warehouse_qr_settings"
down_revision = "292_portal_price_workbench"
branch_labels = None
depends_on = None

WAREHOUSES = "ark_warehouses"
USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
QR_TRACKED = sa.Boolean().with_variant(mysql.TINYINT(display_width=1), "mysql")
FOREIGN_KEYS = (
    ("fk_ark_warehouses_keeper_user", "keeper_user_id", "ark_users"),
    ("fk_ark_warehouses_supervisor_user", "supervisor_user_id", "ark_users"),
    ("fk_ark_warehouses_staging_place", "staging_place_id", "ark_stock_labels"),
)


def upgrade():
    with op.batch_alter_table(WAREHOUSES) as batch:
        batch.add_column(sa.Column(
            "qr_tracked", QR_TRACKED, nullable=False, server_default=sa.text("0"), comment="是否开启二维码试点",
        ))
        batch.add_column(sa.Column("keeper_user_id", USER_ID, nullable=True, comment="仓管用户ID"))
        batch.add_column(sa.Column("supervisor_user_id", USER_ID, nullable=True, comment="主管用户ID"))
        batch.add_column(sa.Column("staging_place_id", sa.BigInteger(), nullable=True, comment="收货暂存库位标签ID"))
        batch.add_column(sa.Column(
            "version", sa.Integer(), nullable=False, server_default=sa.text("1"), comment="仓库设置版本",
        ))
        for constraint, column, parent in FOREIGN_KEYS:
            batch.create_foreign_key(constraint, parent, [column], ["id"], ondelete="RESTRICT")


def downgrade():
    with op.batch_alter_table(WAREHOUSES) as batch:
        for constraint, _, _ in reversed(FOREIGN_KEYS):
            batch.drop_constraint(constraint, type_="foreignkey")
        for column in ("version", "staging_place_id", "supervisor_user_id", "keeper_user_id", "qr_tracked"):
            batch.drop_column(column)
