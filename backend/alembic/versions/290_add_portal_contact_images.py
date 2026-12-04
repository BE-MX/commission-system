"""Add immutable uploads for customer portal contact cards."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "290_add_portal_contact_images"
down_revision = "289_order_sync_queue"
branch_labels = None
depends_on = None


def upgrade():
    portal_id = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    user_id = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
    op.create_table(
        "ark_order_portal_contact_images",
        sa.Column("id", portal_id, primary_key=True, autoincrement=True, comment="数据库主键"),
        sa.Column("public_id", sa.String(36), nullable=False, unique=True, comment="对外稳定 UUID，不承载授权"),
        sa.Column("site_id", portal_id, sa.ForeignKey("ark_order_portal_sites.id", ondelete="RESTRICT"),
                  nullable=False, comment="门户站点 ID"),
        sa.Column("kind", sa.String(16), nullable=False, comment="联系渠道，whatsapp 或 instagram"),
        sa.Column("content", sa.LargeBinary().with_variant(mysql.MEDIUMBLOB(), "mysql"),
                  nullable=False, comment="重编码后的 PNG 字节"),
        sa.Column("sha256", sa.String(64), nullable=False, comment="PNG 字节的 SHA-256"),
        sa.Column("byte_size", sa.Integer(), nullable=False, comment="PNG 字节数"),
        sa.Column("width", sa.Integer(), nullable=False, comment="宽度，像素"),
        sa.Column("height", sa.Integer(), nullable=False, comment="高度，像素"),
        sa.Column("uploaded_by", user_id, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"),
                  nullable=False, comment="上传员工 ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="上传时间，北京时间"),
        sa.CheckConstraint("kind IN ('whatsapp', 'instagram')", name="ck_op_contact_image_kind"),
        sa.Index("ix_op_contact_image_site", "site_id"),
        sa.Index("ix_op_contact_image_uploader", "uploaded_by"),
        comment="客户下单门户业务员名片二维码上传记录",
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )


def downgrade():
    raise RuntimeError("Preserve uploaded portal contact images when rolling back application code")
