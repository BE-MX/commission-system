"""公海激活工作台的激活状态、七轮序列与操作日志。客户主数据仍归 customer 域所有。"""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)

from app.core.database import Base
from app.core.time import beijing_now
from app.customer.models import USER_ID


ITEM_STATUSES = ("待激活", "序列中", "已升舱")
STEP_STATUSES = ("草稿", "已审批", "已打卡", "延误", "已取消")


class PublicReactivationItem(Base):
    __tablename__ = "ark_public_reactivation_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "customer_id", name="uq_ark_public_reactivation_item_batch_customer"),
        {"comment": "公海激活工作台的池内客户激活状态；客户主数据仍在 ark_customer_accounts，认领结果由客户域归属记录承载。"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="公海激活条目ID")
    batch_id = Column(BigInteger, ForeignKey("ark_sales_public_pool_batches.id"), nullable=False, index=True, comment="来源公海批次ID")
    customer_id = Column(BigInteger, ForeignKey("ark_customer_accounts.id"), nullable=False, index=True, comment="统一客户ID")
    owner_user_id = Column(USER_ID, ForeignKey("ark_users.id"), nullable=False, index=True, comment="激活负责人方舟用户ID")
    status = Column(String(16), nullable=False, index=True, comment="状态：待激活、序列中、已升舱")
    sequence_started_on = Column(Date, nullable=True, comment="七轮序列首轮计划日期（北京时间）")
    claim_assignment_id = Column(BigInteger, nullable=True, comment="升舱时客户域认领归属记录ID")
    upgraded_at = Column(DateTime, nullable=True, comment="升入私海的北京时间")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="条目创建的北京时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="条目最后更新的北京时间")


class PublicReactivationStep(Base):
    __tablename__ = "ark_public_reactivation_steps"
    __table_args__ = (
        UniqueConstraint("item_id", "step_no", name="uq_ark_public_reactivation_step_no"),
        CheckConstraint("step_no >= 1 AND step_no <= 7", name="ck_ark_public_reactivation_step_range"),
        Index("ix_ark_public_reactivation_steps_due", "status", "planned_date"),
        {"comment": "公海激活七轮序列的每一轮：计划日期、草稿内容、审批与打卡状态；打卡只记录人工已联系，不触发外发。"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="序列轮次ID")
    item_id = Column(BigInteger, ForeignKey("ark_public_reactivation_items.id"), nullable=False, index=True, comment="所属激活条目ID")
    step_no = Column(SmallInteger, nullable=False, comment="轮次序号1至7")
    planned_date = Column(Date, nullable=False, comment="计划联系日期（北京时间，已按工作日顺延）")
    status = Column(String(16), nullable=False, comment="状态：草稿、已审批、已打卡、延误、已取消")
    content = Column(Text, nullable=True, comment="本轮草稿正文；审批后不可在未重新审批的情况下改动")
    content_hash = Column(String(64), nullable=True, comment="审批时草稿正文的SHA-256，用于确认审批对应的内容")
    approved_by = Column(USER_ID, ForeignKey("ark_users.id"), nullable=True, comment="审批人方舟用户ID")
    approved_at = Column(DateTime, nullable=True, comment="审批的北京时间")
    checked_in_by = Column(USER_ID, ForeignKey("ark_users.id"), nullable=True, comment="打卡人方舟用户ID")
    checked_in_at = Column(DateTime, nullable=True, comment="打卡的北京时间")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="轮次创建的北京时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="轮次最后更新的北京时间")


class PublicReactivationAction(Base):
    __tablename__ = "ark_public_reactivation_actions"
    __table_args__ = (
        {"comment": "公海激活工作台操作日志，只追加；记录入册、审批、打卡、延误、升舱与取消剩余轮次。"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="操作日志ID")
    item_id = Column(BigInteger, ForeignKey("ark_public_reactivation_items.id"), nullable=False, index=True, comment="激活条目ID")
    step_id = Column(BigInteger, ForeignKey("ark_public_reactivation_steps.id"), nullable=True, comment="相关轮次ID；条目级动作为空")
    action_type = Column(String(32), nullable=False, index=True, comment="动作：enroll、start_sequence、approve、check_in、overdue、upgrade、cancel_remaining")
    actor_user_id = Column(USER_ID, ForeignKey("ark_users.id"), nullable=True, comment="执行人方舟用户ID；系统判定为空")
    payload = Column(JSON, nullable=True, comment="动作的结构化上下文，不含客户联系方式")
    occurred_at = Column(DateTime, nullable=False, default=beijing_now, comment="动作发生的北京时间")
