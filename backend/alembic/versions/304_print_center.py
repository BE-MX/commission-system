"""Share job IDs and receipts while isolating external test labels from shipments."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMBLOB

revision = "304_print_center"
down_revision = "303_dynamic_print_channels"
branch_labels = None
depends_on = None

CHANNELS = "ark_invoice_print_channels"
JOBS = "ark_invoice_shipment_print_jobs"


def _nullable(batch, value):
    batch.alter_column("shipment_id", existing_type=sa.BigInteger(), nullable=value, existing_comment="关联物流单")
    batch.alter_column("created_by", existing_type=sa.Integer(), nullable=value, existing_comment="发起人")


def upgrade():
    op.add_column(CHANNELS, sa.Column("submit_key_hash", sa.String(64), comment="测试专用渠道提交密钥摘要"))
    op.create_index("uq_inv_print_submit", CHANNELS, ["submit_key_hash"], unique=True)
    with op.batch_alter_table(JOBS) as batch:
        _nullable(batch, True)
        batch.add_column(sa.Column("external_ref", sa.String(32), comment="测试站任务幂等号"))
        batch.add_column(sa.Column("test_pdf", sa.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"),
                                   comment="仅排队期间保存的测试标签"))
        batch.create_index("uq_inv_print_external", ["channel_code", "external_ref"], unique=True)


def downgrade():
    db = op.get_bind()
    if (db.scalar(sa.text(f"SELECT 1 FROM {CHANNELS} WHERE submit_key_hash IS NOT NULL LIMIT 1")) or
            db.scalar(sa.text(f"SELECT 1 FROM {JOBS} WHERE external_ref IS NOT NULL OR shipment_id IS NULL "
                              "OR created_by IS NULL OR test_pdf IS NOT NULL LIMIT 1"))):
        raise RuntimeError("已有测试渠道或任务，不能回退统一打印中心。")
    with op.batch_alter_table(JOBS) as batch:
        batch.drop_index("uq_inv_print_external")
        batch.drop_column("test_pdf")
        batch.drop_column("external_ref")
        _nullable(batch, False)
    op.drop_index("uq_inv_print_submit", table_name=CHANNELS)
    op.drop_column(CHANNELS, "submit_key_hash")
