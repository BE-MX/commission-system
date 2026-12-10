"""Let a warehouse print agent claim QR label print jobs and report printer status; add label batch numbers."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "300_qr_print_agents"
down_revision = "299_invoice_delegate_receipt"
branch_labels = None
depends_on = None

JOBS = "ark_stock_label_print_jobs"
LABELS = "ark_stock_labels"
AGENTS = "ark_stock_label_print_agents"
READY = sa.Boolean().with_variant(mysql.TINYINT(display_width=1), "mysql")
OLD_STATUS_COMMENT = "状态：generated/dispatched/failed"
NEW_STATUS_COMMENT = (
    "状态：generated 待打印/printing 打印中/printed 已交给打印机/failed 确认未打印/"
    "unconfirmed 可能部分打印/blocked 含已换码标签不可打印；dispatched 为历史值"
)
JOB_COLUMNS = (
    "last_error", "finished_at", "heartbeat_at", "claimed_at", "claim_token", "claimed_by", "attempt_count", "queued_at",
)


def upgrade():
    with op.batch_alter_table(JOBS) as batch:
        batch.add_column(sa.Column("queued_at", sa.DateTime(), nullable=True, comment="最近一次排队时间（北京时间），空值按创建时间"))
        batch.add_column(sa.Column(
            "attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="打印小程序领取次数",
        ))
        batch.add_column(sa.Column("claimed_by", sa.String(64), nullable=True, comment="领取任务的打印小程序编号"))
        batch.add_column(sa.Column("claim_token", sa.String(64), nullable=True, comment="本次领取的随机凭据，回报和心跳须一致"))
        batch.add_column(sa.Column("claimed_at", sa.DateTime(), nullable=True, comment="最近一次领取时间（北京时间）"))
        batch.add_column(sa.Column("heartbeat_at", sa.DateTime(), nullable=True, comment="打印中最近一次心跳时间（北京时间）"))
        batch.add_column(sa.Column("finished_at", sa.DateTime(), nullable=True, comment="最近一次打印结束时间（北京时间）"))
        batch.add_column(sa.Column("last_error", sa.String(500), nullable=True, comment="最近一次打印失败或不确定的原因"))
        batch.alter_column(
            "status", existing_type=sa.String(24), existing_nullable=False,
            existing_server_default="generated", server_default="generated",
            comment=NEW_STATUS_COMMENT, existing_comment=OLD_STATUS_COMMENT,
        )
        batch.create_index("ix_ark_stock_label_print_jobs_wh_status", ["warehouse_id", "status", "id"])

    with op.batch_alter_table(LABELS) as batch:
        batch.add_column(sa.Column(
            "batch_no", sa.String(32), nullable=True, comment="入库批次号（入库日期-打印批次），补打换码与拆批沿用原值",
        ))

    op.create_table(
        AGENTS,
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="打印小程序主键ID"),
        sa.Column("agent_key", sa.String(64), nullable=False, comment="打印小程序编号，来自后端凭证登记"),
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
    bind = op.get_bind()
    statuses = ("printing", "printed", "failed", "unconfirmed", "blocked")
    used = bind.execute(
        sa.text(
            f"SELECT COUNT(*) FROM {JOBS} WHERE status IN :statuses OR attempt_count > 0 OR queued_at IS NOT NULL"
        ).bindparams(sa.bindparam("statuses", expanding=True)),
        {"statuses": list(statuses)},
    ).scalar()
    if used:
        # Old code cannot read these states, and dropping the claim columns would strand active jobs.
        raise RuntimeError(f"{used} 条打印任务已使用打印小程序状态，拒绝降级；请先停用小程序并以前向迁移处理")
    with op.batch_alter_table(LABELS) as batch:
        batch.drop_column("batch_no")
    op.drop_index("ix_ark_stock_label_print_agents_warehouse_id", table_name=AGENTS)
    op.drop_table(AGENTS)
    with op.batch_alter_table(JOBS) as batch:
        batch.drop_index("ix_ark_stock_label_print_jobs_wh_status")
        batch.alter_column(
            "status", existing_type=sa.String(24), existing_nullable=False,
            existing_server_default="generated", server_default="generated",
            comment=OLD_STATUS_COMMENT, existing_comment=NEW_STATUS_COMMENT,
        )
        for column in JOB_COLUMNS:
            batch.drop_column(column)
