"""Join warehouse and waybill branches, sharing the assistant's ticket sequence."""
import re

from alembic import op
import sqlalchemy as sa

revision = "304_ark_label_queue"
down_revision = ("303_dynamic_print_channels", "301_stock_lot_inventory")
branch_labels = None
depends_on = None

QUEUE = "ark_invoice_shipment_print_jobs"
CHANNEL = "ark_invoice_print_channels"
LABEL = "ark_stock_label_print_jobs"


def upgrade():
    if not op.get_context().as_sql:
        existing = op.get_bind().execute(sa.text(f"SELECT carrier FROM {CHANNEL}")).scalars()
        collisions = [value for value in existing if re.fullmatch(r"QR[1-9][0-9]*", value, re.I)]
        if collisions:
            raise RuntimeError("已有同名面单渠道，请先迁移打印绑定并处理冲突：" + "、".join(collisions))
    op.add_column(LABEL, sa.Column("delivered_count", sa.Integer(), nullable=False, server_default="0",
                                   comment="已交给打印机的标签数"))
    with op.batch_alter_table(CHANNEL) as batch:
        batch.add_column(sa.Column("qr_warehouse_id", sa.BigInteger(), comment="专用标签渠道绑定的仓库"))
        batch.create_index("uq_print_channel_warehouse", ["qr_warehouse_id"], unique=True)
        batch.create_foreign_key("fk_print_channel_warehouse", "ark_warehouses", ["qr_warehouse_id"], ["id"])
    with op.batch_alter_table(QUEUE) as batch:
        batch.alter_column("shipment_id", existing_type=sa.BigInteger(), nullable=True, existing_comment="关联物流单")
        batch.add_column(sa.Column("label_job_id", sa.BigInteger(), comment="关联扫码仓标签任务"))
        batch.create_index("idx_print_label_job", ["label_job_id", "id"])
        batch.create_foreign_key("fk_print_label_job", LABEL, ["label_job_id"], ["id"])
        batch.create_check_constraint("ck_print_one_source", "(shipment_id IS NULL) <> (label_job_id IS NULL)")


def downgrade():
    db = op.get_bind()
    if (db.scalar(sa.text(f"SELECT 1 FROM {QUEUE} WHERE label_job_id IS NOT NULL LIMIT 1"))
            or db.scalar(sa.text(f"SELECT 1 FROM {CHANNEL} WHERE qr_warehouse_id IS NOT NULL LIMIT 1"))):
        raise RuntimeError("已有仓库标签渠道或打印记录，不能回退为仅支持面单。")
    with op.batch_alter_table(QUEUE) as batch:
        batch.drop_constraint("ck_print_one_source", type_="check")
        batch.drop_constraint("fk_print_label_job", type_="foreignkey")
        batch.drop_index("idx_print_label_job")
        batch.drop_column("label_job_id")
        batch.alter_column("shipment_id", existing_type=sa.BigInteger(), nullable=False, existing_comment="关联物流单")
    with op.batch_alter_table(CHANNEL) as batch:
        batch.drop_constraint("fk_print_channel_warehouse", type_="foreignkey")
        batch.drop_index("uq_print_channel_warehouse")
        batch.drop_column("qr_warehouse_id")
    op.drop_column(LABEL, "delivered_count")
