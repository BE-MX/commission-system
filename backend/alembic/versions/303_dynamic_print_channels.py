"""Manage print destinations independently of shipping carriers."""
from alembic import op
import sqlalchemy as sa

revision = "303_dynamic_print_channels"
down_revision = "302_invoice_shipping"
branch_labels = None
depends_on = None

CHANNELS = "ark_invoice_print_channels"
JOBS = "ark_invoice_shipment_print_jobs"


def upgrade():
    op.add_column(CHANNELS, sa.Column("display_name", sa.String(48), comment="打印渠道显示名称"))
    op.add_column(CHANNELS, sa.Column("key_hash", sa.String(64), comment="自定义渠道随机密钥的 SHA-256 摘要"))
    op.add_column(CHANNELS, sa.Column("route_to", sa.String(8), comment="预置承运商新任务的目标渠道，空为本渠道"))
    op.create_index("uq_inv_print_key_hash", CHANNELS, ["key_hash"], unique=True)
    # Older application instances may still enqueue without a destination during rollout.
    op.add_column(JOBS, sa.Column("channel_code", sa.String(8), comment="入队确定的打印渠道，旧任务按原承运商"))
    op.create_index("idx_inv_print_channel", JOBS, ["channel_code", "status", "id"])


def downgrade():
    db = op.get_bind()
    if (db.scalar(sa.text("SELECT 1 FROM ark_invoice_print_channels WHERE key_hash IS NOT NULL "
                          "OR route_to IS NOT NULL OR display_name IS NOT NULL LIMIT 1"))
            or db.scalar(sa.text("SELECT 1 FROM ark_invoice_shipment_print_jobs j JOIN ark_invoice_shipments s "
                                 "ON j.shipment_id = s.id WHERE j.channel_code <> s.carrier LIMIT 1"))):
        raise RuntimeError("已有自定义打印配置或跨渠道任务，不能回退为固定打印渠道。")
    op.drop_index("idx_inv_print_channel", table_name=JOBS)
    op.drop_column(JOBS, "channel_code")
    op.drop_index("uq_inv_print_key_hash", table_name=CHANNELS)
    for field in ("route_to", "key_hash", "display_name"):
        op.drop_column(CHANNELS, field)
