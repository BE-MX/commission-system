"""Invoice-level labels are independent of outbound and inspection records."""
from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, LargeBinary, String, UniqueConstraint
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import deferred

from app.core.database import Base


class Shipment(Base):
    __tablename__ = "ark_invoice_shipments"
    __table_args__ = (
        UniqueConstraint("invoice_id", "sandbox", "previous_id", name="uq_inv_ship_predecessor"),
        Index("idx_inv_ship_tracking", "tracking_no", "sandbox"),
        {"comment": "订单发票承运商建单及面单"},
    )

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True, comment="物流单记录")
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id", ondelete="RESTRICT"), nullable=False, comment="订单发票")
    customer_id = Column(String(64), nullable=False, comment="建单时的订单客户标识")
    sandbox = Column(Boolean, nullable=False, comment="测试环境，不参与跟踪及打印")
    previous_id = Column(BigInteger, nullable=False, comment="用户确认过的上一票，首票为零")
    carrier = Column(String(8), nullable=False, comment="DHL 或 FEDEX")
    status = Column(String(16), nullable=False, comment="creating/created/failed/uncertain")
    source_version = Column(String(64), nullable=False, comment="建单发票快照摘要")
    reference = Column(String(35), nullable=False, comment="承运商业务参考号")
    request_data = Column(JSON, nullable=False, comment="确认的寄递数据，不含承运商凭据")
    tracking_no = Column(String(50), comment="承运商运单号")
    label_pdf = deferred(Column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=True, comment="承运商原始面单"))
    page_count = Column(Integer, comment="面单页数")
    error = Column(String(300), comment="建单结果说明")
    created_by = Column(Integer, nullable=False, comment="建单人")
    created_at = Column(DateTime, nullable=False, comment="建单申请时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, comment="建单状态更新时间（北京时间）")


class PrintJob(Base):
    __tablename__ = "ark_invoice_shipment_print_jobs"
    __table_args__ = (
        Index("idx_inv_print_shipment", "shipment_id", "id"),
        Index("idx_inv_print_queue", "status", "id"),
        Index("idx_inv_print_channel", "channel_code", "status", "id"),
        Index("uq_inv_print_external", "channel_code", "external_ref", unique=True),
        {"comment": "订单面单自动打印和补打任务"},
    )

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True, comment="打印任务")
    shipment_id = Column(BigInteger, ForeignKey("ark_invoice_shipments.id", ondelete="RESTRICT"), nullable=True, comment="关联物流单")
    external_ref = Column(String(32), comment="测试站任务幂等号")
    test_pdf = deferred(Column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), comment="仅排队期间保存的测试标签"))
    channel_code = Column(String(8), comment="入队确定的打印渠道，旧任务按原承运商")
    status = Column(String(16), nullable=False, comment="pending/printing/sent/failed/cancelled")
    source_version = Column(String(64), nullable=False, comment="建单或人工补打时确认的发票快照摘要")
    device_id = Column(String(32), comment="认领打印端或撤销排队的管理端标识")
    device_name = Column(String(128), comment="认领或撤销时的电脑名称")
    receipt_hash = Column(String(64), comment="单次投递回执的 SHA-256 摘要")
    printer = Column(String(255), comment="打印机队列")
    error = Column(String(300), comment="打印失败说明")
    created_by = Column(Integer, nullable=True, comment="发起人")
    created_at = Column(DateTime, nullable=False, comment="提交时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, comment="打印状态更新时间（北京时间）")


class PrintChannel(Base):
    __tablename__ = "ark_invoice_print_channels"
    __table_args__ = (
        Index("uq_inv_print_key_hash", "key_hash", unique=True),
        Index("uq_inv_print_submit", "submit_key_hash", unique=True),
        {"comment": "方舟打印助手渠道控制及当前打印端"},
    )

    carrier = Column(String(8), primary_key=True, comment="打印渠道代码")
    display_name = Column(String(48), comment="打印渠道显示名称")
    key_hash = Column(String(64), comment="自定义渠道随机密钥的 SHA-256 摘要")
    submit_key_hash = Column(String(64), comment="测试专用渠道提交密钥摘要")
    route_to = Column(String(8), comment="预置承运商新任务的目标渠道，空为本渠道")
    is_paused = Column(Boolean, nullable=False, comment="服务器是否暂停发放")
    device_id = Column(String(32), comment="当前独占渠道的打印端")
    changed_by_device_id = Column(String(32), comment="最后修改渠道的管理端")
    changed_at = Column(DateTime, comment="渠道管理时间（北京时间）")


class PrintDevice(Base):
    __tablename__ = "ark_invoice_print_devices"
    __table_args__ = {"comment": "方舟打印助手各角色最近心跳"}

    role = Column(String(8), primary_key=True, comment="助手身份 SERVER 或打印渠道代码")
    device_id = Column(String(32), primary_key=True, comment="助手安装标识")
    device_name = Column(String(128), nullable=False, comment="电脑名称")
    printer = Column(String(255), nullable=False, comment="本机打印机队列")
    error = Column(String(200), nullable=False, comment="打印端自检提示")
    is_paused = Column(Boolean, nullable=False, comment="是否本机暂停")
    version = Column(String(32), nullable=False, comment="助手版本号")
    last_seen = Column(DateTime, nullable=False, comment="最近上报时间（北京时间）")
