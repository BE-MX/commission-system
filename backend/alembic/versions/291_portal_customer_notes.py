"""Add portal customer notes and track individually set grant prices."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "291_portal_customer_notes"
down_revision = "290_add_portal_contact_images"
branch_labels = None
depends_on = None

PORTAL_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")


def employee(name, *, nullable=False):
    return sa.Column(name, USER_ID, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"),
                     nullable=nullable, comment="方舟员工 ID")


def upgrade():
    op.create_table(
        "ark_order_portal_customer_notes",
        sa.Column("id", PORTAL_ID, primary_key=True, autoincrement=True, comment="数据库主键"),
        sa.Column("public_id", sa.String(36), nullable=False, unique=True, comment="对外稳定 UUID"),
        sa.Column("access_id", PORTAL_ID, sa.ForeignKey("ark_order_portal_customer_access.id", ondelete="RESTRICT"),
                  nullable=False, comment="门户客户访问记录"),
        sa.Column("row_version", sa.BigInteger(), nullable=False, comment="并发更新版本"),
        sa.Column("content", sa.String(2000), nullable=False, comment="门户客户交接注意事项"),
        employee("created_by"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间，北京时间"),
        employee("updated_by", nullable=True),
        sa.Column("updated_at", sa.DateTime(), comment="最后编辑正文时间，北京时间"),
        employee("revoked_by", nullable=True),
        sa.Column("revoked_at", sa.DateTime(), comment="撤销时间，北京时间"),
        sa.Column("status", sa.String(16), nullable=False, comment="有效或已撤销"),
        sa.CheckConstraint("status IN ('active', 'revoked')", name="ck_op_customer_note_status"),
        sa.Index("ix_op_customer_note_access", "access_id", "status", "id"),
        comment="门户客户共享注意事项", mysql_engine="InnoDB", mysql_charset="utf8mb4",
    )
    op.create_table(
        "ark_order_portal_customer_note_revisions",
        sa.Column("id", PORTAL_ID, primary_key=True, autoincrement=True, comment="数据库主键"),
        sa.Column("note_id", PORTAL_ID, sa.ForeignKey("ark_order_portal_customer_notes.id", ondelete="RESTRICT"),
                  nullable=False, comment="门户客户注意事项"),
        sa.Column("note_version", PORTAL_ID, nullable=False, comment="修改前的注意事项版本"),
        sa.Column("content", sa.String(2000), nullable=False, comment="修改前的注意事项内容"),
        employee("changed_by"),
        sa.Column("changed_at", sa.DateTime(), nullable=False, comment="修改时间，北京时间"),
        sa.UniqueConstraint("note_id", "note_version", name="uq_op_customer_note_revision"),
        comment="门户客户注意事项修改历史", mysql_engine="InnoDB", mysql_charset="utf8mb4",
    )
    op.add_column("ark_order_portal_catalog_grants", sa.Column(
        "unit_price_set_at", sa.DateTime(), comment="当前专属价设置时间，北京时间；历史未记录时为空"))


def downgrade():
    raise RuntimeError("Preserve customer notes and price-setting history when rolling back application code")
