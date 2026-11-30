"""Public-pool reactivation workbench: items, seven-step sequences, append-only actions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "286_public_reactivation"
down_revision = "285_ai_subscription_billing"
branch_labels = None
depends_on = None

USER = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")


def upgrade():
    op.create_table(
        "ark_public_reactivation_items",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="公海激活条目ID"),
        sa.Column("batch_id", sa.BigInteger(), sa.ForeignKey("ark_sales_public_pool_batches.id"), nullable=False, comment="来源公海批次ID"),
        sa.Column("customer_id", sa.BigInteger(), sa.ForeignKey("ark_customer_accounts.id"), nullable=False, comment="统一客户ID"),
        sa.Column("owner_user_id", USER, sa.ForeignKey("ark_users.id"), nullable=False, comment="激活负责人方舟用户ID"),
        sa.Column("status", sa.String(16), nullable=False, comment="状态：待激活、序列中、已升舱"),
        sa.Column("sequence_started_on", sa.Date(), nullable=True, comment="七轮序列首轮计划日期（北京时间）"),
        sa.Column("claim_assignment_id", sa.BigInteger(), nullable=True, comment="升舱时客户域认领归属记录ID"),
        sa.Column("upgraded_at", sa.DateTime(), nullable=True, comment="升入私海的北京时间"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="条目创建的北京时间"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="条目最后更新的北京时间"),
        sa.UniqueConstraint("batch_id", "customer_id", name="uq_ark_public_reactivation_item_batch_customer"),
        comment="公海激活工作台的池内客户激活状态；客户主数据仍在 ark_customer_accounts，认领结果由客户域归属记录承载。",
    )
    op.create_index("ix_ark_public_reactivation_items_batch_id", "ark_public_reactivation_items", ["batch_id"])
    op.create_index("ix_ark_public_reactivation_items_customer_id", "ark_public_reactivation_items", ["customer_id"])
    op.create_index("ix_ark_public_reactivation_items_owner_user_id", "ark_public_reactivation_items", ["owner_user_id"])
    op.create_index("ix_ark_public_reactivation_items_status", "ark_public_reactivation_items", ["status"])

    op.create_table(
        "ark_public_reactivation_steps",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="序列轮次ID"),
        sa.Column("item_id", sa.BigInteger(), sa.ForeignKey("ark_public_reactivation_items.id"), nullable=False, comment="所属激活条目ID"),
        sa.Column("step_no", sa.SmallInteger(), nullable=False, comment="轮次序号1至7"),
        sa.Column("planned_date", sa.Date(), nullable=False, comment="计划联系日期（北京时间，已按工作日顺延）"),
        sa.Column("status", sa.String(16), nullable=False, comment="状态：草稿、已审批、已打卡、延误、已取消"),
        sa.Column("content", sa.Text(), nullable=True, comment="本轮草稿正文；审批后不可在未重新审批的情况下改动"),
        sa.Column("content_hash", sa.String(64), nullable=True, comment="审批时草稿正文的SHA-256，用于确认审批对应的内容"),
        sa.Column("approved_by", USER, sa.ForeignKey("ark_users.id"), nullable=True, comment="审批人方舟用户ID"),
        sa.Column("approved_at", sa.DateTime(), nullable=True, comment="审批的北京时间"),
        sa.Column("checked_in_by", USER, sa.ForeignKey("ark_users.id"), nullable=True, comment="打卡人方舟用户ID"),
        sa.Column("checked_in_at", sa.DateTime(), nullable=True, comment="打卡的北京时间"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="轮次创建的北京时间"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="轮次最后更新的北京时间"),
        sa.UniqueConstraint("item_id", "step_no", name="uq_ark_public_reactivation_step_no"),
        sa.CheckConstraint("step_no >= 1 AND step_no <= 7", name="ck_ark_public_reactivation_step_range"),
        comment="公海激活七轮序列的每一轮：计划日期、草稿内容、审批与打卡状态；打卡只记录人工已联系，不触发外发。",
    )
    op.create_index("ix_ark_public_reactivation_steps_item_id", "ark_public_reactivation_steps", ["item_id"])
    op.create_index("ix_ark_public_reactivation_steps_due", "ark_public_reactivation_steps", ["status", "planned_date"])

    op.create_table(
        "ark_public_reactivation_actions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="操作日志ID"),
        sa.Column("item_id", sa.BigInteger(), sa.ForeignKey("ark_public_reactivation_items.id"), nullable=False, comment="激活条目ID"),
        sa.Column("step_id", sa.BigInteger(), sa.ForeignKey("ark_public_reactivation_steps.id"), nullable=True, comment="相关轮次ID；条目级动作为空"),
        sa.Column("action_type", sa.String(32), nullable=False, comment="动作：enroll、start_sequence、approve、check_in、overdue、upgrade、cancel_remaining"),
        sa.Column("actor_user_id", USER, sa.ForeignKey("ark_users.id"), nullable=True, comment="执行人方舟用户ID；系统判定为空"),
        sa.Column("payload", sa.JSON(), nullable=True, comment="动作的结构化上下文，不含客户联系方式"),
        sa.Column("occurred_at", sa.DateTime(), nullable=False, comment="动作发生的北京时间"),
        comment="公海激活工作台操作日志，只追加；记录入册、审批、打卡、延误、升舱与取消剩余轮次。",
    )
    op.create_index("ix_ark_public_reactivation_actions_item_id", "ark_public_reactivation_actions", ["item_id"])
    op.create_index("ix_ark_public_reactivation_actions_action_type", "ark_public_reactivation_actions", ["action_type"])


def downgrade():
    op.drop_table("ark_public_reactivation_actions")
    op.drop_table("ark_public_reactivation_steps")
    op.drop_table("ark_public_reactivation_items")
