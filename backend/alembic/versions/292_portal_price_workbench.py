"""Store portal price-setting bases and future per-product audit details."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "292_portal_price_workbench"
down_revision = "291_portal_customer_notes"
branch_labels = None
depends_on = None

PORTAL_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
PREFIX = "ark_order_portal_"


def upgrade():
    op.add_column(PREFIX + "catalog_grants", sa.Column(
        "price_percentage_json", sa.JSON(none_as_null=True), comment="百分比调价的比例、基准价及标准价快照"))
    op.create_table(
        PREFIX + "catalog_price_changes",
        sa.Column("id", PORTAL_ID, primary_key=True, autoincrement=True, comment="数据库主键"),
        sa.Column("access_id", PORTAL_ID, sa.ForeignKey(PREFIX + "customer_access.id", ondelete="RESTRICT"),
                  nullable=False, comment="门户客户访问记录"),
        sa.Column("catalog_item_id", PORTAL_ID, sa.ForeignKey(PREFIX + "catalog_items.id", ondelete="RESTRICT"),
                  nullable=False, comment="门户商品"),
        sa.Column("actor_id", USER_ID, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"),
                  nullable=False, comment="操作员工"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="调价时间，北京时间"),
        sa.Column("reason", sa.String(500), nullable=False, comment="调价原因，未填写时为空字符串"),
        sa.Column("old_price", sa.Numeric(12, 4), comment="旧专属价，空值沿用规则"),
        sa.Column("new_price", sa.Numeric(12, 4), comment="新专属价，空值沿用规则"),
        sa.Column("old_quote", sa.Numeric(12, 4), comment="调价前实际报价，空值为无法报价"),
        sa.Column("new_quote", sa.Numeric(12, 4), comment="调价后实际报价，空值为无法报价"),
        sa.Column("standard_price", sa.Numeric(12, 4), comment="调价时有效标准价"),
        sa.Column("old_markup_percent", sa.Numeric(22, 6), comment="调价前实际报价相对标准价的百分比"),
        sa.Column("new_markup_percent", sa.Numeric(22, 6), comment="调价后实际报价相对标准价的百分比"),
        sa.Column("old_percentage_json", sa.JSON(none_as_null=True), comment="修改前的百分比设价依据"),
        sa.Column("new_percentage_json", sa.JSON(none_as_null=True), comment="修改后的百分比设价依据"),
        sa.Index("ix_op_price_change_access_item", "access_id", "catalog_item_id", "created_at"),
        comment="门户客户商品调价明细", mysql_engine="InnoDB", mysql_charset="utf8mb4",
    )


def downgrade():
    raise RuntimeError("Preserve portal price-setting and audit history when rolling back application code")
