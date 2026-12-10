"""Let a warehouse print agent claim QR label print jobs and report printer status."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "300_qr_print_agents"
down_revision = "299_invoice_delegate_receipt"
branch_labels = None
depends_on = None

JOBS = "ark_stock_label_print_jobs"
AGENTS = "ark_stock_label_print_agents"
READY = sa.Boolean().with_variant(mysql.TINYINT(display_width=1), "mysql")
JOB_COLUMNS = ("last_error", "finished_at", "claimed_at", "claimed_by", "attempt_count", "queued_at")


def upgrade():
    with op.batch_alter_table(JOBS) as batch:
        batch.add_column(sa.Column("queued_at", sa.DateTime(), nullable=True, comment="最近一次排队时间（北京时间），空值按创建时间"))
        batch.add_column(sa.Column(
            "attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="打印小程序领取次数",
        ))
        batch.add_column(sa.Column("claimed_by", sa.String(64), nullable=True, comment="领取任务的打印小程序编号"))
        batch.add_column(sa.Column("claimed_at", sa.DateTime(), nullable=True, comment="最近一次领取时间（北京时间）"))
        batch.add_column(sa.Column("finished_at", sa.DateTime(), nullable=True, comment="最近一次打印结束时间（北京时间）"))
        batch.add_column(sa.Column("last_error", sa.String(500), nullable=True, comment="最近一次打印失败原因"))
        batch.alter_column(
            "status", existing_type=sa.String(24), existing_nullable=False,
            comment="状态：generated 待打印/printing 打印中/printed 已出纸/failed 失败；dispatched 为历史值",
            existing_comment="状态：generated/dispatched/failed",
        )
        batch.create_index("ix_ark_stock_label_print_jobs_wh_status", ["warehouse_id", "status", "id"])

    op.create_table(
        AGENTS,
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="打印小程序主键ID"),
        sa.Column("agent_key", sa.String(64), nullable=False, comment="打印小程序编号，由仓库电脑配置"),
        sa.Column("warehouse_id", sa.BigInteger(), nullable=False, comment="服务的仓库ID"),
        sa.Column("printer_name", sa.String(128), nullable=True, comment="Windows 打印机名称"),
        sa.Column("printer_ready", READY, nullable=False, server_default=sa.text("0"), comment="打印机是否可打印"),
        sa.Column("printer_status", sa.String(64), nullable=True, comment="打印机状态描述"),
        sa.Column("agent_version", sa.String(32), nullable=True, comment="打印小程序版本"),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False, comment="最近心跳时间（北京时间）"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="首次登记时间（北京时间）"),
        sa.ForeignKeyConstraint(
            ["warehouse_id"], ["ark_warehouses.id"], name="fk_ark_stock_label_print_agents_wh", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("agent_key", name="uq_ark_stock_label_print_agents_key"),
        comment="二维码标签打印小程序登记表，记录所服务仓库、打印机状态与最近心跳",
    )
    op.create_index("ix_ark_stock_label_print_agents_warehouse_id", AGENTS, ["warehouse_id"])


def downgrade():
    op.drop_index("ix_ark_stock_label_print_agents_warehouse_id", table_name=AGENTS)
    op.drop_table(AGENTS)
    with op.batch_alter_table(JOBS) as batch:
        batch.drop_index("ix_ark_stock_label_print_jobs_wh_status")
        batch.alter_column(
            "status", existing_type=sa.String(24), existing_nullable=False,
            comment="状态：generated/dispatched/failed",
        )
        for column in JOB_COLUMNS:
            batch.drop_column(column)
