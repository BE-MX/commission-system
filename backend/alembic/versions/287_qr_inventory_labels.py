"""QR label inventory tables: print jobs, labels, boxes, movements, and blind counts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "287_qr_inventory_labels"
down_revision = "286_public_reactivation"
branch_labels = None
depends_on = None

USER = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")


def upgrade():
    op.create_table(
        "ark_stock_label_print_jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="打印批次ID"),
        sa.Column("warehouse_id", sa.BigInteger(), sa.ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="所属仓库ID"),
        sa.Column("reason", sa.String(32), nullable=False, comment="打印原因：inbound/reprint/opening/place/sku_card"),
        sa.Column("label_count", sa.Integer(), nullable=False, comment="本批次打印标签张数"),
        sa.Column("printer_name", sa.String(128), nullable=True, comment="目标热转印打印机名称或IP"),
        sa.Column("protocol", sa.String(16), nullable=False, server_default="TSPL", comment="打印指令协议 TSPL/ZPL"),
        sa.Column("payload_text", sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=True, comment="生成的热转印打印指令文本"),
        sa.Column("status", sa.String(24), nullable=False, server_default="generated", comment="状态：generated/dispatched/failed"),
        sa.Column("remark", sa.String(500), nullable=True, comment="备注或补打原因说明"),
        sa.Column("created_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间（北京时间）"),
        comment="二维码标签打印批次表，记录入库打标、补打换码、期初与库位打印审计及 TSPL/ZPL 负载",
    )
    op.create_index("ix_ark_stock_label_print_jobs_wh", "ark_stock_label_print_jobs", ["warehouse_id"])

    op.create_table(
        "ark_stock_labels",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="标签主键ID"),
        sa.Column("code", sa.String(32), nullable=False, unique=True, comment="不透明校验二维码全文，唯一不可复用"),
        sa.Column("kind", sa.String(16), nullable=False, comment="标签类型：unit/lot/sku/place"),
        sa.Column("warehouse_id", sa.BigInteger(), sa.ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="所属仓库ID"),
        sa.Column("sku_id", sa.BigInteger(), sa.ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=True, comment="本地SKU ID，库位码为空"),
        sa.Column("place_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="当前所在库位标签ID"),
        sa.Column("place_name", sa.String(128), nullable=True, comment="库位名称（仅 place 类型使用）"),
        sa.Column("place_zone", sa.String(64), nullable=True, comment="库位区域/货架编码（仅 place 类型使用）"),
        sa.Column("unit_qty", sa.Integer(), nullable=False, server_default="1", comment="当前有效数量：单件码固定1，批次码为剩余克数"),
        sa.Column("status", sa.String(24), nullable=False, comment="标签状态：printed/in_stock/shipped/consumed/replaced/voided/active"),
        sa.Column("replaced_by_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="补打换码指向的新标签ID"),
        sa.Column("print_job_id", sa.BigInteger(), sa.ForeignKey("ark_stock_label_print_jobs.id", ondelete="RESTRICT"), nullable=True, comment="关联打印批次ID"),
        sa.Column("created_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="创建人方舟用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间（北京时间）"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="更新时间（北京时间）"),
        sa.CheckConstraint("unit_qty >= 0", name="ck_ark_stock_label_qty_nonneg"),
        comment="二维码库存标签主表：单件码(unit)、批次码(lot)、产品卡(sku)、库位码(place)，永久不复用",
    )
    op.create_index("ix_ark_stock_labels_kind", "ark_stock_labels", ["kind"])
    op.create_index("ix_ark_stock_labels_wh_status", "ark_stock_labels", ["warehouse_id", "status"])
    op.create_index("ix_ark_stock_labels_sku_id", "ark_stock_labels", ["sku_id"])
    op.create_index("ix_ark_stock_labels_place_id", "ark_stock_labels", ["place_id"])
    op.create_index("ix_ark_stock_labels_print_job_id", "ark_stock_labels", ["print_job_id"])

    op.create_table(
        "ark_stock_label_boxes",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="箱码主键ID"),
        sa.Column("code", sa.String(32), nullable=False, unique=True, comment="箱码全文(D-开头)，唯一"),
        sa.Column("warehouse_id", sa.BigInteger(), sa.ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="出库仓库ID"),
        sa.Column("document_id", sa.BigInteger(), sa.ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=False, comment="关联库存出库单ID"),
        sa.Column("order_ref", sa.String(64), nullable=True, comment="关联订单号或拣货单号"),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="0", comment="箱内包含扫码条数"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending_exit", comment="门禁状态：pending_exit/exited/cancelled"),
        sa.Column("verified_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="门口核验放行人ID"),
        sa.Column("verified_at", sa.DateTime(), nullable=True, comment="门口放行时间（北京时间）"),
        sa.Column("created_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="出库操作人ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间（北京时间）"),
        comment="出库单箱码表：每次扫码出库生成唯一箱码(D-)，门口核验放行时校验并留痕",
    )
    op.create_index("ix_ark_stock_label_boxes_wh_status", "ark_stock_label_boxes", ["warehouse_id", "status"])
    op.create_index("ix_ark_stock_label_boxes_doc", "ark_stock_label_boxes", ["document_id"])
    op.create_index("ix_ark_stock_label_boxes_order_ref", "ark_stock_label_boxes", ["order_ref"])

    op.create_table(
        "ark_stock_label_movements",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="流水主键ID"),
        sa.Column("label_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=False, comment="标签ID"),
        sa.Column("document_id", sa.BigInteger(), sa.ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=True, comment="关联库存单据ID"),
        sa.Column("box_id", sa.BigInteger(), sa.ForeignKey("ark_stock_label_boxes.id", ondelete="RESTRICT"), nullable=True, comment="关联出库箱码ID"),
        sa.Column("action", sa.String(32), nullable=False, comment="动作类型：print/inbound/outbound/transfer/count_adjust/reprint/opening/void"),
        sa.Column("delta", sa.Integer(), nullable=False, server_default="0", comment="数量增减：单件±1，批次为克数增减"),
        sa.Column("place_from_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="变动前库位标签ID"),
        sa.Column("place_to_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="变动后库位标签ID"),
        sa.Column("remark", sa.String(500), nullable=True, comment="动作说明"),
        sa.Column("created_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="发生时间（北京时间）"),
        comment="二维码标签只追加流水表，记录每次上架、出库、调库、盘点、换码与门禁轨迹",
    )
    op.create_index("ix_ark_stock_label_movements_label", "ark_stock_label_movements", ["label_id"])
    op.create_index("ix_ark_stock_label_movements_doc", "ark_stock_label_movements", ["document_id"])
    op.create_index("ix_ark_stock_label_movements_box", "ark_stock_label_movements", ["box_id"])
    op.create_index("ix_ark_stock_label_movements_action", "ark_stock_label_movements", ["action"])

    op.create_table(
        "ark_stock_label_counts",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="盘点单主键ID"),
        sa.Column("warehouse_id", sa.BigInteger(), sa.ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="仓库ID"),
        sa.Column("place_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=False, comment="盘点库位标签ID"),
        sa.Column("status", sa.String(24), nullable=False, server_default="completed", comment="盘点状态：completed/pending_approval/approved/rejected"),
        sa.Column("scanned_snapshot", sa.JSON(), nullable=False, comment="盲盘提交的实扫标签与数量快照"),
        sa.Column("diff_summary", sa.JSON(), nullable=False, comment="账实差异明细（盘亏/盘盈/批次克差）"),
        sa.Column("variance_count", sa.Integer(), nullable=False, server_default="0", comment="差异条目总数"),
        sa.Column("document_id", sa.BigInteger(), sa.ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=True, comment="审批过账后生成的库存调整单ID"),
        sa.Column("remark", sa.String(500), nullable=True, comment="盘点或审批备注"),
        sa.Column("created_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="盘点人方舟用户ID"),
        sa.Column("approved_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="审批人方舟用户ID"),
        sa.Column("approved_at", sa.DateTime(), nullable=True, comment="审批时间（北京时间）"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="盘点提交时间（北京时间）"),
        comment="二维码盲盘记录表：保存库位实盘快照、账实差异及主管审批过账结果",
    )
    op.create_index("ix_ark_stock_label_counts_wh_status", "ark_stock_label_counts", ["warehouse_id", "status"])
    op.create_index("ix_ark_stock_label_counts_place", "ark_stock_label_counts", ["place_id"])

    op.create_table(
        "ark_stock_label_commands",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="命令记录ID"),
        sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True, comment="客户端命令幂等键，全局唯一"),
        sa.Column("action", sa.String(32), nullable=False, comment="命令类型：inbound_confirm/outbound/transfer/opening/count_decide"),
        sa.Column("payload_hash", sa.String(64), nullable=False, comment="规范化命令体SHA256摘要"),
        sa.Column("response_snapshot", sa.JSON(), nullable=True, comment="首次成功执行后的响应快照，供幂等重放直接返回"),
        sa.Column("created_by", USER, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="命令创建时间（北京时间）"),
        comment="二维码扫码仓命令幂等表：保存每个写入命令的规范化摘要与响应快照，防止重试导致标签与库存账分叉",
    )
    op.create_index("ix_ark_stock_label_commands_action", "ark_stock_label_commands", ["action"])


def downgrade():
    op.drop_table("ark_stock_label_commands")
    op.drop_table("ark_stock_label_counts")
    op.drop_table("ark_stock_label_movements")
    op.drop_table("ark_stock_label_boxes")
    op.drop_table("ark_stock_labels")
    op.drop_table("ark_stock_label_print_jobs")
