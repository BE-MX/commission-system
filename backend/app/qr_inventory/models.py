"""QR inventory ORM models. Shares ark_stock_* ledger as the single inventory truth."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects import mysql

from app.core.database import Base
from app.core.time import beijing_now

USER_ID = Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
ONE_OUTBOUND_SOURCE = "(outbound_id IS NULL) <> (document_id IS NULL)"


class StockLabelPrintJob(Base):
    __tablename__ = "ark_stock_label_print_jobs"
    __table_args__ = (
        UniqueConstraint("request_key", name="uq_stock_label_print_job_request"),
        Index("ix_ark_stock_label_print_jobs_wh_status", "warehouse_id", "status", "id"),
        {"comment": "二维码标签打印批次表，记录入库打标、补打换码、期初与库位打印审计及 TSPL/ZPL 负载"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="打印批次ID")
    warehouse_id = Column(
        BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, index=True, comment="所属仓库ID",
    )
    reason = Column(String(32), nullable=False, comment="打印原因：inbound/reprint/opening/place/sku_card")
    lot_id = Column(BigInteger, ForeignKey("ark_stock_lots.id", name="fk_stock_label_print_job_lot", ondelete="RESTRICT"), comment="批次 ID")
    delivered_count = Column(Integer, nullable=False, server_default="0", comment="已交给打印机的标签数")
    copies = Column(Integer, comment="同码标签打印张数")
    request_key = Column(String(128), comment="打印请求幂等键")
    label_count = Column(Integer, nullable=False, comment="本批次打印标签张数")
    printer_name = Column(String(128), nullable=True, comment="目标热转印打印机名称或IP")
    protocol = Column(String(16), nullable=False, default="TSPL", comment="打印指令协议 TSPL/ZPL")
    payload_text = Column(
        Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=True, comment="生成的热转印打印指令文本",
    )
    status = Column(
        String(24), nullable=False, default="generated", server_default="generated",
        comment=(
            "状态：generated 待打印/printing 打印中/printed 已交给打印机/failed 确认未打印/"
            "unconfirmed 可能部分打印/blocked 含已换码标签不可打印；dispatched 为历史值"
        ),
    )
    remark = Column(String(500), nullable=True, comment="备注或补打原因说明")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    queued_at = Column(DateTime, nullable=True, comment="最近一次排队时间（北京时间），空值按创建时间")
    attempt_count = Column(Integer, nullable=False, default=0, server_default=text("0"), comment="打印小程序领取次数")
    claimed_by = Column(String(64), nullable=True, comment="领取任务的打印小程序编号")
    claim_token = Column(String(64), nullable=True, comment="本次领取的随机凭据，回报和心跳须一致")
    claimed_at = Column(DateTime, nullable=True, comment="最近一次领取时间（北京时间）")
    heartbeat_at = Column(DateTime, nullable=True, comment="打印中最近一次心跳时间（北京时间）")
    finished_at = Column(DateTime, nullable=True, comment="最近一次打印结束时间（北京时间）")
    last_error = Column(String(500), nullable=True, comment="最近一次打印失败或不确定的原因")


class StockLabelPrintAgent(Base):
    __tablename__ = "ark_stock_label_print_agents"
    __table_args__ = {"comment": "二维码标签打印小程序登记表，记录所服务仓库、打印机状态与最近心跳"}

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="打印小程序主键ID")
    agent_key = Column(String(64), nullable=False, unique=True, comment="打印小程序编号，来自后端凭证登记")
    warehouse_id = Column(
        BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, index=True, comment="服务的仓库ID",
    )
    printer_name = Column(String(128), nullable=True, comment="Windows 打印机名称")
    printer_ready = Column(Boolean, nullable=False, default=False, server_default=text("0"), comment="打印机是否可打印")
    printer_status = Column(String(64), nullable=True, comment="打印机状态描述")
    agent_version = Column(String(32), nullable=True, comment="打印小程序版本")
    last_seen_at = Column(DateTime, nullable=False, default=beijing_now, comment="最近心跳时间（北京时间）")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="首次登记时间（北京时间）")


class StockLabel(Base):
    __tablename__ = "ark_stock_labels"
    __table_args__ = (
        CheckConstraint("unit_qty >= 0", name="ck_ark_stock_label_qty_nonneg"),
        {"comment": "二维码库存标签主表：单件码(unit)、批次码(lot)、产品卡(sku)、库位码(place)，永久不复用"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="标签主键ID")
    code = Column(String(32), nullable=False, unique=True, comment="不透明校验二维码全文，唯一不可复用")
    kind = Column(String(16), nullable=False, index=True, comment="标签类型：unit/lot/sku/place")
    warehouse_id = Column(
        BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, index=True, comment="所属仓库ID",
    )
    sku_id = Column(
        BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=True, index=True, comment="本地SKU ID，库位码为空",
    )
    place_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, index=True, comment="当前所在库位标签ID",
    )
    place_name = Column(String(128), nullable=True, comment="库位名称（仅 place 类型使用）")
    place_zone = Column(String(64), nullable=True, comment="库位区域/货架编码（仅 place 类型使用）")
    unit_qty = Column(Integer, nullable=False, default=1, comment="当前有效数量：单件码固定1，批次码为剩余克数")
    status = Column(
        String(24), nullable=False, index=True,
        comment="标签状态：printed/in_stock/outbound_pending（仅单件码）/shipped/consumed/replaced/voided/active",
    )
    tag_status = Column(String(16), nullable=False, server_default="stuck", comment="贴码状态：pending_print/pending_stick/stuck/void")
    inbound_at = Column(DateTime, nullable=True, comment="正式入库时间（北京时间）")
    inbound_seq = Column(BigInteger, nullable=True, comment="入库流水序号")
    source_document_id = Column(
        BigInteger, ForeignKey("ark_stock_documents.id", name="fk_stock_labels_source_document", ondelete="RESTRICT"),
        nullable=True, comment="生成标签的库存单据ID",
    )
    print_fail_count = Column(Integer, nullable=False, server_default=text("0"), comment="打印失败次数")
    batch_no = Column(String(32), nullable=True, comment="入库批次号（入库日期-打印批次），补打换码与拆批沿用原值")
    replaced_by_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="补打换码指向的新标签ID",
    )
    print_job_id = Column(
        BigInteger, ForeignKey("ark_stock_label_print_jobs.id", ondelete="RESTRICT"), nullable=True, index=True, comment="关联打印批次ID",
    )
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="创建人方舟用户ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="更新时间（北京时间）")


class StockLabelBox(Base):
    __tablename__ = "ark_stock_label_boxes"
    __table_args__ = (
        CheckConstraint(ONE_OUTBOUND_SOURCE, name="ck_stock_label_boxes_source"),
        {"comment": "出库单箱码表：每次扫码出库生成唯一箱码(D-)，门口核验放行时校验并留痕"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="箱码主键ID")
    code = Column(String(32), nullable=False, unique=True, comment="箱码全文(D-开头)，唯一")
    warehouse_id = Column(
        BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, index=True, comment="出库仓库ID",
    )
    document_id = Column(
        BigInteger, ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=True, index=True, comment="关联库存出库单ID",
    )
    outbound_id = Column(
        BigInteger, ForeignKey("ark_shipment_outbounds.id", name="fk_stock_label_boxes_outbound"),
        nullable=True, comment="关联订单出库单ID",
    )
    order_ref = Column(String(64), nullable=True, index=True, comment="关联订单号或拣货单号")
    item_count = Column(Integer, nullable=False, default=0, comment="箱内包含扫码条数")
    status = Column(String(24), nullable=False, default="pending_exit", index=True, comment="门禁状态：pending_exit/exited/cancelled")
    verified_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="门口核验放行人ID")
    verified_at = Column(DateTime, nullable=True, comment="门口放行时间（北京时间）")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="出库操作人ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")


class StockLabelAllocation(Base):
    __tablename__ = "ark_stock_label_allocations"
    __table_args__ = (
        CheckConstraint(ONE_OUTBOUND_SOURCE, name="ck_stock_label_allocations_source"),
        UniqueConstraint("hold_label_id", name="uq_stock_label_allocations_hold_label"),
        Index("idx_stock_label_allocations_outbound_sku_status", "outbound_id", "sku_id", "status"),
        Index("idx_stock_label_allocations_status_hold_expires", "status", "hold_expires_at"),
        {"comment": "出库配码记录表，保存建议码、实际出库码和占用信息"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="配码记录ID")
    warehouse_id = Column(BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="出库仓库ID")
    outbound_id = Column(BigInteger, ForeignKey("ark_shipment_outbounds.id"), nullable=True, comment="订单出库单ID")
    document_id = Column(BigInteger, ForeignKey("ark_stock_documents.id"), nullable=True, comment="其他库存出库单据ID")
    sku_id = Column(BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=False, comment="库存规格ID")
    suggested_label_id = Column(BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=False, comment="系统建议标签ID")
    actual_label_id = Column(BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="实际出库标签ID")
    hold_label_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True,
        comment="当前占用的标签ID，核验、释放或核销后置空",
    )
    quantity = Column(Integer, nullable=False, comment="分配数量（件或克）")
    consumed_quantity = Column(Integer, nullable=False, server_default=text("0"), comment="正式发货已核销的数量（件或克）")
    status = Column(
        String(16), nullable=False,
        comment="配码状态：suggested/confirmed/swapped/unreadable/pending_verify/verified/released/consumed",
    )
    unreadable_reason = Column(String(8), nullable=True, comment="不可读原因：印糊/破损/丢失")
    hold_expires_at = Column(DateTime, nullable=True, comment="建议占用到期时间（北京时间），仅 suggested 状态使用")
    actor_id = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="更新时间（北京时间）")
    version = Column(Integer, nullable=False, default=1, server_default="1", comment="配码记录版本")


class StockLabelIssue(Base):
    __tablename__ = "ark_stock_label_issues"
    __table_args__ = (
        UniqueConstraint("unique_key", name="uq_stock_label_issues_unique_key"),
        Index("idx_stock_label_issues_warehouse_status", "warehouse_id", "status"),
        Index("idx_stock_label_issues_status_due", "status", "due_at"),
        {"comment": "二维码库存待处理事项表，记录标签异常、数量差异及处理结果"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="待处理事项ID")
    warehouse_id = Column(BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="所属仓库ID")
    sku_id = Column(BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=False, comment="库存规格ID")
    type = Column(String(24), nullable=False, comment="事项类型：pending_print/pending_stick/outbound_verify/mismatch/reprint/unsynced")
    signed_delta = Column(Integer, nullable=False, server_default=text("0"), comment="有符号数量差异（件或克）")
    label_ids = Column(JSON, nullable=False, comment="关联标签ID列表")
    quantities = Column(JSON, nullable=False, comment="按标签记录的数量（件或克）")
    source_type = Column(String(32), nullable=False, comment="来源业务类型")
    source_id = Column(String(64), nullable=False, comment="来源业务记录ID")
    owner_user_id = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="负责人方舟用户ID")
    due_at = Column(DateTime, nullable=False, comment="处理截止时间（北京时间）")
    status = Column(String(16), nullable=False, comment="处理状态：open/closed/escalated")
    resolution = Column(JSON(none_as_null=True), nullable=True, comment="处理结果")
    unique_key = Column(String(160), nullable=False, comment="事项去重键，格式为 type:source_type:source_id:sku_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    closed_at = Column(DateTime, nullable=True, comment="关闭时间（北京时间）")


class StockLabelMovement(Base):
    __tablename__ = "ark_stock_label_movements"
    __table_args__ = {
        "comment": "二维码标签只追加流水表，记录每次上架、出库、调库、盘点、换码与门禁轨迹",
    }

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="流水主键ID")
    label_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=False, index=True, comment="标签ID",
    )
    document_id = Column(
        BigInteger, ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=True, index=True, comment="关联库存单据ID",
    )
    box_id = Column(
        BigInteger, ForeignKey("ark_stock_label_boxes.id", ondelete="RESTRICT"), nullable=True, index=True, comment="关联出库箱码ID",
    )
    action = Column(String(32), nullable=False, index=True, comment="动作类型：print/inbound/outbound/transfer/count_adjust/reprint/opening/void")
    delta = Column(Integer, nullable=False, default=0, comment="数量增减：单件±1，批次为克数增减")
    place_from_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="变动前库位标签ID",
    )
    place_to_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="变动后库位标签ID",
    )
    remark = Column(String(500), nullable=True, comment="动作说明")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="发生时间（北京时间）")


class StockLabelCount(Base):
    __tablename__ = "ark_stock_label_counts"
    __table_args__ = {
        "comment": "二维码盲盘记录表：保存库位实盘快照、账实差异及主管审批过账结果",
    }

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="盘点单主键ID")
    warehouse_id = Column(
        BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, index=True, comment="仓库ID",
    )
    place_id = Column(
        BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=False, index=True, comment="盘点库位标签ID",
    )
    status = Column(
        String(24), nullable=False, default="completed", index=True,
        comment="盘点状态：completed(无差异归档)/pending_approval(待主管审批)/approved(已审批过账)/rejected",
    )
    scanned_snapshot = Column(JSON, nullable=False, comment="盲盘提交的实扫标签与数量快照")
    diff_summary = Column(JSON, nullable=False, comment="账实差异明细（盘亏/盘盈/批次克差）")
    variance_count = Column(Integer, nullable=False, default=0, comment="差异条目总数")
    document_id = Column(
        BigInteger, ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=True, comment="审批过账后生成的库存调整单ID",
    )
    remark = Column(String(500), nullable=True, comment="盘点或审批备注")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="盘点人方舟用户ID")
    approved_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="审批人方舟用户ID")
    approved_at = Column(DateTime, nullable=True, comment="审批时间（北京时间）")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="盘点提交时间（北京时间）")


class StockLabelCommand(Base):
    __tablename__ = "ark_stock_label_commands"
    __table_args__ = {
        "comment": "二维码扫码仓命令幂等表：保存每个写入命令的规范化摘要与响应快照，防止重试导致标签与库存账分叉",
    }

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="命令记录ID")
    idempotency_key = Column(String(128), nullable=False, unique=True, comment="客户端命令幂等键，全局唯一")
    action = Column(String(32), nullable=False, index=True, comment="命令类型：inbound_confirm/outbound/transfer/opening/count_decide")
    payload_hash = Column(String(64), nullable=False, comment="规范化命令体SHA256摘要")
    response_snapshot = Column(JSON, nullable=True, comment="首次成功执行后的响应快照，供幂等重放直接返回")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="命令创建时间（北京时间）")
