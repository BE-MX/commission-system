"""Extend QR labels and boxes and add allocation and issue tables."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "294_qr_label_allocations_issues"
down_revision = "293_warehouse_qr_settings"
branch_labels = None
depends_on = None

USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
ONE_OUTBOUND_SOURCE = "(outbound_id IS NULL) <> (document_id IS NULL)"
OLD_LABEL_STATUS_COMMENT = "标签状态：printed/in_stock/shipped/consumed/replaced/voided/active"
LABEL_STATUS_COMMENT = "标签状态：printed/in_stock/outbound_pending（仅单件码）/shipped/consumed/replaced/voided/active"
BOX_DOCUMENT_COMMENT = "关联库存出库单ID"

BACKFILL_LABELS_SQL = """
    UPDATE ark_stock_labels
    SET tag_status = CASE status
            WHEN 'printed' THEN 'pending_stick'
            WHEN 'voided' THEN 'void'
            ELSE 'stuck'
        END,
        inbound_at = COALESCE((
            SELECT movement.created_at
            FROM ark_stock_label_movements AS movement
            WHERE movement.label_id = ark_stock_labels.id AND movement.action IN ('inbound', 'opening')
            ORDER BY movement.id
            LIMIT 1
        ), ark_stock_labels.created_at),
        inbound_seq = COALESCE((
            SELECT movement.id
            FROM ark_stock_label_movements AS movement
            WHERE movement.label_id = ark_stock_labels.id AND movement.action IN ('inbound', 'opening')
            ORDER BY movement.id
            LIMIT 1
        ), ark_stock_labels.id)
"""


def upgrade():
    with op.batch_alter_table("ark_stock_labels") as batch:
        batch.add_column(sa.Column(
            "tag_status", sa.String(16), nullable=False, server_default="stuck",
            comment="贴码状态：pending_print/pending_stick/stuck/void",
        ))
        batch.add_column(sa.Column("inbound_at", sa.DateTime(), nullable=True, comment="正式入库时间（北京时间）"))
        batch.add_column(sa.Column("inbound_seq", sa.BigInteger(), nullable=True, comment="入库流水序号"))
        batch.add_column(sa.Column("source_document_id", sa.BigInteger(), nullable=True, comment="生成标签的库存单据ID"))
        batch.add_column(sa.Column("print_fail_count", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="打印失败次数"))
        batch.create_foreign_key(
            "fk_stock_labels_source_document", "ark_stock_documents", ["source_document_id"], ["id"], ondelete="RESTRICT",
        )
        batch.alter_column(
            "status", existing_type=sa.String(24), existing_nullable=False,
            existing_comment=OLD_LABEL_STATUS_COMMENT, comment=LABEL_STATUS_COMMENT,
        )
    op.execute(sa.text(BACKFILL_LABELS_SQL))

    with op.batch_alter_table("ark_stock_label_boxes") as batch:
        batch.add_column(sa.Column("outbound_id", sa.BigInteger(), nullable=True, comment="关联订单出库单ID"))
        batch.create_foreign_key("fk_stock_label_boxes_outbound", "ark_shipment_outbounds", ["outbound_id"], ["id"])
        batch.alter_column("document_id", existing_type=sa.BigInteger(), existing_comment=BOX_DOCUMENT_COMMENT, nullable=True)
        batch.create_check_constraint("ck_stock_label_boxes_source", ONE_OUTBOUND_SOURCE)

    op.create_table(
        "ark_stock_label_allocations",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="配码记录ID"),
        sa.Column("warehouse_id", sa.BigInteger(), sa.ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="出库仓库ID"),
        sa.Column("outbound_id", sa.BigInteger(), sa.ForeignKey("ark_shipment_outbounds.id"), nullable=True, comment="订单出库单ID"),
        sa.Column("document_id", sa.BigInteger(), sa.ForeignKey("ark_stock_documents.id"), nullable=True, comment="其他库存出库单据ID"),
        sa.Column("sku_id", sa.BigInteger(), sa.ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=False, comment="库存规格ID"),
        sa.Column("suggested_label_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=False, comment="系统建议标签ID"),
        sa.Column("actual_label_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True, comment="实际出库标签ID"),
        sa.Column(
            "hold_label_id", sa.BigInteger(), sa.ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), nullable=True,
            comment="当前占用的标签ID，核验、释放或核销后置空",
        ),
        sa.Column("quantity", sa.Integer(), nullable=False, comment="分配数量（件或克）"),
        sa.Column("consumed_quantity", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="正式发货已核销的数量（件或克）"),
        sa.Column(
            "status", sa.String(16), nullable=False,
            comment="配码状态：suggested/confirmed/swapped/unreadable/pending_verify/verified/released/consumed",
        ),
        sa.Column("unreadable_reason", sa.String(8), nullable=True, comment="不可读原因：印糊/破损/丢失"),
        sa.Column("hold_expires_at", sa.DateTime(), nullable=True, comment="建议占用到期时间（北京时间），仅 suggested 状态使用"),
        sa.Column("actor_id", USER_ID, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人方舟用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间（北京时间）"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="更新时间（北京时间）"),
        sa.Column("version", sa.Integer(), nullable=False, default=1, server_default="1", comment="配码记录版本"),
        sa.CheckConstraint(ONE_OUTBOUND_SOURCE, name="ck_stock_label_allocations_source"),
        sa.UniqueConstraint("hold_label_id", name="uq_stock_label_allocations_hold_label"),
        comment="出库配码记录表，保存建议码、实际出库码和占用信息",
    )
    op.create_index(
        "idx_stock_label_allocations_outbound_sku_status", "ark_stock_label_allocations", ["outbound_id", "sku_id", "status"],
    )
    op.create_index(
        "idx_stock_label_allocations_status_hold_expires", "ark_stock_label_allocations", ["status", "hold_expires_at"],
    )
    op.create_table(
        "ark_stock_label_issues",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, comment="待处理事项ID"),
        sa.Column("warehouse_id", sa.BigInteger(), sa.ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="所属仓库ID"),
        sa.Column("sku_id", sa.BigInteger(), sa.ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=False, comment="库存规格ID"),
        sa.Column("type", sa.String(24), nullable=False, comment="事项类型：pending_print/pending_stick/outbound_verify/mismatch/reprint/unsynced"),
        sa.Column("signed_delta", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="有符号数量差异（件或克）"),
        sa.Column("label_ids", sa.JSON(), nullable=False, comment="关联标签ID列表"),
        sa.Column("quantities", sa.JSON(), nullable=False, comment="按标签记录的数量（件或克）"),
        sa.Column("source_type", sa.String(32), nullable=False, comment="来源业务类型"),
        sa.Column("source_id", sa.String(64), nullable=False, comment="来源业务记录ID"),
        sa.Column("owner_user_id", USER_ID, sa.ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="负责人方舟用户ID"),
        sa.Column("due_at", sa.DateTime(), nullable=False, comment="处理截止时间（北京时间）"),
        sa.Column("status", sa.String(16), nullable=False, comment="处理状态：open/closed/escalated"),
        sa.Column("resolution", sa.JSON(), nullable=True, comment="处理结果"),
        sa.Column("unique_key", sa.String(160), nullable=False, comment="事项去重键，格式为 type:source_type:source_id:sku_id"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间（北京时间）"),
        sa.Column("closed_at", sa.DateTime(), nullable=True, comment="关闭时间（北京时间）"),
        sa.UniqueConstraint("unique_key", name="uq_stock_label_issues_unique_key"),
        comment="二维码库存待处理事项表，记录标签异常、数量差异及处理结果",
    )
    op.create_index("idx_stock_label_issues_warehouse_status", "ark_stock_label_issues", ["warehouse_id", "status"])
    op.create_index("idx_stock_label_issues_status_due", "ark_stock_label_issues", ["status", "due_at"])


def downgrade():
    order_box_id = op.get_bind().execute(sa.text(
        "SELECT id FROM ark_stock_label_boxes WHERE outbound_id IS NOT NULL LIMIT 1"
    )).scalar()
    if order_box_id is not None:
        raise RuntimeError("存在关联订单出库单的箱码，请先保留并处理这些箱码，再回退迁移。")

    op.drop_table("ark_stock_label_issues")
    op.drop_table("ark_stock_label_allocations")

    with op.batch_alter_table("ark_stock_label_boxes") as batch:
        batch.drop_constraint("ck_stock_label_boxes_source", type_="check")
        batch.drop_constraint("fk_stock_label_boxes_outbound", type_="foreignkey")
        batch.drop_column("outbound_id")
        batch.alter_column("document_id", existing_type=sa.BigInteger(), existing_comment=BOX_DOCUMENT_COMMENT, nullable=False)

    with op.batch_alter_table("ark_stock_labels") as batch:
        batch.alter_column(
            "status", existing_type=sa.String(24), existing_nullable=False,
            existing_comment=LABEL_STATUS_COMMENT, comment=OLD_LABEL_STATUS_COMMENT,
        )
        batch.drop_constraint("fk_stock_labels_source_document", type_="foreignkey")
        batch.drop_column("print_fail_count")
        batch.drop_column("source_document_id")
        batch.drop_column("inbound_seq")
        batch.drop_column("inbound_at")
        batch.drop_column("tag_status")
