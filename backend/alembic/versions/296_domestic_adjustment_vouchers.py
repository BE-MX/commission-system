"""Attach private image vouchers to domestic customer adjustments."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "296_domestic_adjustment_vouchers"
down_revision = "295_ship_policy_payment_term"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ark_domestic_customer_requests", sa.Column(
        "adjustment_vouchers", sa.JSON(none_as_null=True), comment="调整凭证图片相对路径和内容指纹",
    ))
    with op.batch_alter_table("ark_domestic_customer_ledger") as batch:
        batch.add_column(sa.Column("adjustment_request_id", sa.BigInteger(), comment="来源调整申请ID"))
        batch.create_index("idx_dom_ledger_adjustment_request", ["adjustment_request_id"])
        batch.create_foreign_key(
            "fk_dom_ledger_adjustment_request", "ark_domestic_customer_requests",
            ["adjustment_request_id"], ["id"], ondelete="RESTRICT",
        )
    op.create_table(
        "ark_domestic_adjustment_vouchers",
        sa.Column("id", sa.String(32), primary_key=True, comment="上传编号"),
        sa.Column("customer_id", sa.Integer(), nullable=False, comment="客户ID"),
        sa.Column("created_by", sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
                  nullable=False, comment="上传人ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="上传时间"),
        sa.Column("file_path", sa.String(255), nullable=False, comment="凭证私有存储相对路径"),
        sa.Column("content_type", sa.String(32), nullable=False, comment="按内容识别的图片类型"),
        sa.Column("sha256", sa.String(64), nullable=False, comment="图片内容指纹"),
        sa.Column("discard_pending", sa.Boolean(), nullable=False, server_default="0", comment="已过期，等待存储清理"),
        sa.Column("bound_request_id", sa.BigInteger(), sa.ForeignKey(
            "ark_domestic_customer_requests.id", name="fk_dom_adjust_voucher_request", ondelete="RESTRICT",
        ), comment="首次绑定的调整申请ID，待绑定时为空"),
        sa.Index("idx_dom_adjust_voucher_cleanup", "bound_request_id", "created_at"),
        comment="内贸调整凭证的预上传与首次绑定记录",
    )


def downgrade():
    evidence_exists = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM ark_domestic_adjustment_vouchers)
            OR EXISTS (
                SELECT 1 FROM ark_domestic_customer_requests WHERE adjustment_vouchers IS NOT NULL
            )
            OR EXISTS (
                SELECT 1 FROM ark_domestic_customer_ledger WHERE adjustment_request_id IS NOT NULL
            )
    """))
    if evidence_exists:
        raise RuntimeError("Adjustment voucher evidence must be preserved")

    op.drop_table("ark_domestic_adjustment_vouchers")
    with op.batch_alter_table("ark_domestic_customer_ledger") as batch:
        batch.drop_constraint("fk_dom_ledger_adjustment_request", type_="foreignkey")
        batch.drop_index("idx_dom_ledger_adjustment_request")
        batch.drop_column("adjustment_request_id")
    op.drop_column("ark_domestic_customer_requests", "adjustment_vouchers")
