"""Persist carrier labels before asynchronous office printing."""
from alembic import op
from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, JSON, LargeBinary, String, UniqueConstraint, column, table
from sqlalchemy.dialects.mysql import MEDIUMBLOB

revision = "302_invoice_shipping"
down_revision = "300_dom_fu_scope_source"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ark_invoice_shipments",
        Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True, comment="物流单记录"),
        Column("invoice_id", BigInteger, ForeignKey("ark_invoices.id", ondelete="RESTRICT"), nullable=False, comment="订单发票"),
        Column("customer_id", String(64), nullable=False, comment="建单时的订单客户标识"),
        Column("sandbox", Boolean, nullable=False, comment="测试环境，不参与跟踪及打印"),
        Column("previous_id", BigInteger, nullable=False, comment="用户确认过的上一票，首票为零"),
        Column("carrier", String(8), nullable=False, comment="DHL 或 FEDEX"),
        Column("status", String(16), nullable=False, comment="creating/created/failed/uncertain"),
        Column("source_version", String(64), nullable=False, comment="建单发票快照摘要"),
        Column("reference", String(35), nullable=False, comment="承运商业务参考号"),
        Column("request_data", JSON, nullable=False, comment="确认的寄递数据，不含承运商凭据"),
        Column("tracking_no", String(50), comment="承运商运单号"),
        Column("label_pdf", LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=True, comment="承运商原始面单"),
        Column("page_count", Integer, comment="面单页数"),
        Column("error", String(300), comment="建单结果说明"),
        Column("created_by", Integer, nullable=False, comment="建单人"),
        Column("created_at", DateTime, nullable=False, comment="建单申请时间（北京时间）"),
        Column("updated_at", DateTime, nullable=False, comment="建单状态更新时间（北京时间）"),
        UniqueConstraint("invoice_id", "sandbox", "previous_id", name="uq_inv_ship_predecessor"),
        comment="订单发票承运商建单及面单",
    )
    op.create_index("idx_inv_ship_tracking", "ark_invoice_shipments", ["tracking_no", "sandbox"])
    op.create_table(
        "ark_invoice_shipment_print_jobs",
        Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True, comment="打印任务"),
        Column("shipment_id", BigInteger, ForeignKey("ark_invoice_shipments.id", ondelete="RESTRICT"), nullable=False, comment="关联物流单"),
        Column("status", String(16), nullable=False, comment="pending/printing/sent/failed/cancelled"),
        Column("source_version", String(64), nullable=False, comment="建单或人工补打时确认的发票快照摘要"),
        Column("device_id", String(32), comment="认领打印端或撤销排队的管理端标识"),
        Column("device_name", String(128), comment="认领或撤销时的电脑名称"),
        Column("receipt_hash", String(64), comment="单次投递回执的 SHA-256 摘要"),
        Column("printer", String(255), comment="打印机队列"),
        Column("error", String(300), comment="打印失败说明"),
        Column("created_by", Integer, nullable=False, comment="发起人"),
        Column("created_at", DateTime, nullable=False, comment="提交时间（北京时间）"),
        Column("updated_at", DateTime, nullable=False, comment="打印状态更新时间（北京时间）"),
        comment="订单面单自动打印和补打任务",
    )
    op.create_index("idx_inv_print_shipment", "ark_invoice_shipment_print_jobs", ["shipment_id", "id"])
    op.create_index("idx_inv_print_queue", "ark_invoice_shipment_print_jobs", ["status", "id"])
    op.create_table(
        "ark_invoice_print_channels",
        Column("carrier", String(8), primary_key=True, comment="打印渠道 DHL/FEDEX"),
        Column("is_paused", Boolean, nullable=False, comment="服务器是否暂停发放"),
        Column("device_id", String(32), comment="当前独占渠道的打印端"),
        Column("changed_by_device_id", String(32), comment="最后切换暂停状态的管理端"),
        Column("changed_at", DateTime, comment="暂停或恢复时间（北京时间）"),
        comment="方舟打印助手渠道控制及当前打印端",
    )
    op.create_table(
        "ark_invoice_print_devices",
        Column("role", String(8), primary_key=True, comment="助手身份 SERVER/DHL/FEDEX"),
        Column("device_id", String(32), primary_key=True, comment="助手安装标识"),
        Column("device_name", String(128), nullable=False, comment="电脑名称"),
        Column("printer", String(255), nullable=False, comment="本机打印机队列"),
        Column("error", String(200), nullable=False, comment="打印端自检提示"),
        Column("is_paused", Boolean, nullable=False, comment="是否本机暂停"),
        Column("version", String(32), nullable=False, comment="助手版本号"),
        Column("last_seen", DateTime, nullable=False, comment="最近上报时间（北京时间）"),
        comment="方舟打印助手各角色最近心跳",
    )
    # The fixed rows also serialize new printer selection and pause/claim races.
    op.bulk_insert(table("ark_invoice_print_channels", column("carrier", String(8)), column("is_paused", Boolean())),
                   [{"carrier": role, "is_paused": False} for role in ("DHL", "FEDEX")])


def downgrade():
    op.drop_table("ark_invoice_print_devices")
    op.drop_table("ark_invoice_print_channels")
    op.drop_table("ark_invoice_shipment_print_jobs")
    op.drop_table("ark_invoice_shipments")
