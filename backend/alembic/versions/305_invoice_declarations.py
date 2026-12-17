"""Order declarations and immutable submission history."""
from alembic import op
from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

revision = "305_invoice_declarations"
down_revision = "304_print_center"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ark_invoice_declarations",
        Column("shipment_id", BigInteger, ForeignKey("ark_invoice_shipments.id", ondelete="RESTRICT"), primary_key=True, comment="建单记录，每票一份申报单"),
        Column("channel", String(20), nullable=False, comment="制单时的物流渠道"),
        Column("version", Integer, nullable=False, comment="操作版本，防止覆盖和重复提交"),
        Column("status", String(16), nullable=False, comment="草稿、提交、待回执、退回、结果不明、放行或人工登记"),
        Column("form_data", JSON, nullable=False, comment="业务员核对的申报数据"),
        Column("receipt", String(160), nullable=False, comment="承运商回执或人工核对凭证号"),
        Column("message", String(500), nullable=False, comment="最近一次结果说明"),
        Column("carrier_context", JSON, nullable=False, comment="承运商查询所需标识，不含凭据"),
        Column("submitted_at", DateTime, comment="最近发起提交时间（北京时间）"),
        Column("next_query_at", DateTime, comment="下次自动查询时间（北京时间）"),
        Column("query_until", DateTime, comment="本票查询占用到期时间（北京时间）"),
        Column("updated_at", DateTime, nullable=False, comment="最近一次状态更新（北京时间）"),
        comment="按已出单运单保存的申报单",
    )
    op.create_index("idx_inv_decl_due", "ark_invoice_declarations", ["next_query_at", "shipment_id"])
    op.create_table(
        "ark_invoice_declaration_events",
        Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True, comment="历史记录编号"),
        Column("shipment_id", BigInteger, ForeignKey("ark_invoice_declarations.shipment_id", ondelete="RESTRICT"), nullable=False, comment="关联申报单"),
        Column("version", Integer, nullable=False, comment="操作版本"),
        Column("status", String(16), nullable=False, comment="操作后状态"),
        Column("message", String(500), nullable=False, comment="本次操作及回执说明"),
        Column("receipt", String(160), nullable=False, comment="本次回执号"),
        Column("actor_id", Integer, comment="操作人，后台查询为空"),
        Column("snapshot", JSON, comment="提交或人工登记时的表单快照"),
        Column("created_at", DateTime, nullable=False, comment="操作时间（北京时间）"),
        UniqueConstraint("shipment_id", "version", name="uq_inv_declaration_version"),
        comment="申报操作及承运商回执历史",
    )


def downgrade():
    op.drop_table("ark_invoice_declaration_events")
    op.drop_table("ark_invoice_declarations")
