"""Track production batches alongside the existing warehouse ledger."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "309_stock_lot_inventory"
down_revision = "308_qr_print_agents"
branch_labels = None
depends_on = None

USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")


def upgrade_stock_balances():
    op.add_column("ark_warehouses", sa.Column("lot_activated", sa.Boolean(), nullable=False, server_default="0",
                                               comment="批次期初已经核对并启用"))
    op.add_column("ark_warehouses", sa.Column("lot_count_frozen", sa.Boolean(), nullable=False, server_default="0",
                                               comment="批次期初盘点期间暂停可售实物过账"))
    with op.batch_alter_table("ark_stock_balances") as batch:
        batch.add_column(sa.Column("frozen_manual", sa.Integer(), nullable=False, server_default="0", comment="手动冻结数量"))
        batch.drop_constraint("ck_stock_nonnegative", type_="check")
        batch.create_check_constraint("ck_stock_nonnegative", "reserved >= 0 AND frozen_manual >= 0 AND on_hand >= reserved + frozen_manual")



def upgrade():
    upgrade_stock_balances()
    op.create_table(
        "ark_stock_lots",
        sa.Column('id', sa.BigInteger, primary_key=True, autoincrement=True, comment='批次主键'),
        sa.Column('sku_id', sa.BigInteger, sa.ForeignKey('ark_catalog_skus.id', ondelete='RESTRICT'), nullable=False, comment='SKU ID'),
        sa.Column('batch_no', sa.String(24), nullable=False, comment='规范化生产批次号'),
        sa.Column('code', sa.String(102), nullable=False, unique=True, comment='首次生成的签名二维码'),
        sa.Column('created_at', sa.DateTime, nullable=False, comment='创建时间（北京时间）'),
        sa.UniqueConstraint('sku_id', 'batch_no', name='uq_stock_lot_sku_batch'),
        comment='SKU 生产批次主档',
    )

    op.create_table(
        "ark_stock_lot_balances",
        sa.Column('id', sa.BigInteger, primary_key=True, autoincrement=True, comment='批次库存主键'),
        sa.Column('warehouse_id', sa.BigInteger, sa.ForeignKey('ark_warehouses.id', ondelete='RESTRICT'), nullable=False, comment='仓库 ID'),
        sa.Column('lot_id', sa.BigInteger, sa.ForeignKey('ark_stock_lots.id', ondelete='RESTRICT'), nullable=False, comment='批次 ID'),
        sa.Column('place_id', sa.BigInteger, sa.ForeignKey('ark_stock_labels.id', ondelete='RESTRICT'), comment='仓位标签 ID'),
        sa.Column('on_hand', sa.Integer, nullable=False, comment='在库数量'),
        sa.Column('frozen', sa.Integer, nullable=False, comment='手动冻结数量'),
        sa.Column('picked', sa.Integer, nullable=False, comment='已拣待发数量'),
        sa.Column('version', sa.Integer, nullable=False, comment='批次库存版本'),
        sa.Column('updated_at', sa.DateTime, nullable=False, comment='更新时间（北京时间）'),
        sa.UniqueConstraint('warehouse_id', 'lot_id', name='uq_stock_lot_balance'),
        sa.CheckConstraint('on_hand >= frozen + picked AND frozen >= 0 AND picked >= 0', name='ck_stock_lot_balance_qty'),
        comment='各仓库的批次库存、冻结与已拣数量',
    )
    op.create_index('ix_stock_lot_balance_lot', 'ark_stock_lot_balances', ['lot_id'])

    op.create_table(
        "ark_stock_lot_picks",
        sa.Column('id', sa.BigInteger, primary_key=True, autoincrement=True, comment='拣货登记主键'),
        sa.Column('outbound_id', sa.BigInteger, sa.ForeignKey('ark_shipment_outbounds.id', ondelete='RESTRICT'), nullable=False, comment='出库单 ID'),
        sa.Column('invoice_item_id', sa.BigInteger, sa.ForeignKey('ark_invoice_items.id', ondelete='RESTRICT'), nullable=False, comment='订单明细 ID'),
        sa.Column('warehouse_id', sa.BigInteger, sa.ForeignKey('ark_warehouses.id', ondelete='RESTRICT'), nullable=False, comment='仓库 ID'),
        sa.Column('sku_id', sa.BigInteger, sa.ForeignKey('ark_catalog_skus.id', ondelete='RESTRICT'), nullable=False, comment='SKU ID'),
        sa.Column('lot_balance_id', sa.BigInteger, sa.ForeignKey('ark_stock_lot_balances.id', ondelete='RESTRICT'), nullable=False, comment='批次库存 ID'),
        sa.Column('quantity', sa.Integer, nullable=False, comment='拣货数量'),
        sa.Column('status', sa.String(16), nullable=False, comment='拣货状态'),
        sa.Column('request_key', sa.String(128), nullable=False, unique=True, comment='请求幂等键'),
        sa.Column('created_by', USER_ID, sa.ForeignKey('ark_users.id', ondelete='RESTRICT'), comment='操作人 ID'),
        sa.Column('created_at', sa.DateTime, nullable=False, comment='登记时间（北京时间）'),
        sa.CheckConstraint("quantity > 0 AND status IN ('picked', 'shipped', 'cancelled')", name='ck_stock_lot_pick_qty_state'),
        comment='本地订单的批次拣货登记',
    )
    op.create_index('ix_stock_lot_pick_outbound', 'ark_stock_lot_picks', ['outbound_id', 'status'])
    op.create_index('ix_stock_lot_pick_stock', 'ark_stock_lot_picks', ['warehouse_id', 'sku_id', 'status'])

    op.create_table(
        "ark_stock_lot_movements",
        sa.Column('id', sa.BigInteger, primary_key=True, autoincrement=True, comment='批次流水主键'),
        sa.Column('lot_balance_id', sa.BigInteger, sa.ForeignKey('ark_stock_lot_balances.id', ondelete='RESTRICT'), nullable=False, comment='批次库存 ID'),
        sa.Column('document_id', sa.BigInteger, sa.ForeignKey('ark_stock_documents.id', ondelete='RESTRICT'), nullable=False, comment='关联库存单据 ID'),
        sa.Column('kind', sa.String(24), nullable=False, comment='批次动作类型'),
        sa.Column('on_hand_delta', sa.Integer, nullable=False, comment='在库变化量'),
        sa.Column('frozen_delta', sa.Integer, nullable=False, comment='冻结变化量'),
        sa.Column('picked_delta', sa.Integer, nullable=False, comment='已拣变化量'),
        sa.Column('on_hand_after', sa.Integer, nullable=False, comment='变更后在库数量'),
        sa.Column('frozen_after', sa.Integer, nullable=False, comment='变更后冻结数量'),
        sa.Column('picked_after', sa.Integer, nullable=False, comment='变更后已拣数量'),
        sa.Column('place_before_id', sa.BigInteger, comment='变更前仓位 ID'),
        sa.Column('place_after_id', sa.BigInteger, comment='变更后仓位 ID'),
        sa.Column('created_at', sa.DateTime, nullable=False, comment='过账时间（北京时间）'),
        comment='批次库存、手动冻结、拣货与仓位的不可变流水',
    )
    op.create_index('ix_stock_lot_movement_balance', 'ark_stock_lot_movements', ['lot_balance_id', 'id'])
    op.create_index('ix_stock_lot_movement_doc', 'ark_stock_lot_movements', ['document_id'])
    with op.batch_alter_table("ark_stock_label_print_jobs") as batch:
        batch.add_column(sa.Column("lot_id", sa.BigInteger(), nullable=True, comment="批次 ID"))
        batch.add_column(sa.Column("copies", sa.Integer(), nullable=True, comment="同码标签打印张数"))
        batch.add_column(sa.Column("request_key", sa.String(128), nullable=True, comment="打印请求幂等键"))
        batch.create_foreign_key("fk_stock_label_print_job_lot", "ark_stock_lots", ["lot_id"], ["id"], ondelete="RESTRICT")
        batch.create_unique_constraint("uq_stock_label_print_job_request", ["request_key"])

    with op.batch_alter_table("ark_factory_inbound_notes") as batch:
        batch.add_column(sa.Column("local_warehouse_id", sa.BigInteger(), nullable=True, comment="本地收货仓库 ID"))
        batch.create_foreign_key("fk_factory_inbound_note_local_wh", "ark_warehouses", ["local_warehouse_id"], ["id"], ondelete="RESTRICT")
    with op.batch_alter_table("ark_factory_inbound_lines") as batch:
        batch.add_column(sa.Column("local_lot_id", sa.BigInteger(), nullable=True, comment="本地收货批次 ID"))
        batch.add_column(sa.Column("local_expected_qty", sa.Integer(), nullable=True, comment="本地确认应收数量"))
        batch.add_column(sa.Column("local_received_qty", sa.Integer(), nullable=False, server_default="0", comment="本地累计实收数量"))
        batch.create_foreign_key("fk_factory_inbound_line_local_lot", "ark_stock_lots", ["local_lot_id"], ["id"], ondelete="RESTRICT")
        batch.create_index("ix_factory_inbound_line_lot", ["local_lot_id"])


def downgrade():
    raise RuntimeError("批次库存保留业务账与流水，只允许前向迁移")
