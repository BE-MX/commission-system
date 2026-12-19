"""Production batches and their warehouse stock projections."""

from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint

from app.core.database import Base
from app.core.time import beijing_now
from app.inventory.models import USER_ID


class StockLot(Base):
    __tablename__ = "ark_stock_lots"
    __table_args__ = (
        UniqueConstraint("sku_id", "batch_no", name="uq_stock_lot_sku_batch"),
        {"comment": "SKU 生产批次主档"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="批次主键")
    sku_id = Column(BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=False, comment="SKU ID")
    batch_no = Column(String(24), nullable=False, comment="规范化生产批次号")
    code = Column(String(102), nullable=False, unique=True, comment="首次生成的签名二维码")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")


class LotBalance(Base):
    __tablename__ = "ark_stock_lot_balances"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "lot_id", name="uq_stock_lot_balance"),
        CheckConstraint("on_hand >= frozen + picked AND frozen >= 0 AND picked >= 0", name="ck_stock_lot_balance_qty"),
        Index("ix_stock_lot_balance_lot", "lot_id"),
        {"comment": "各仓库的批次库存、冻结与已拣数量"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="批次库存主键")
    warehouse_id = Column(BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="仓库 ID")
    lot_id = Column(BigInteger, ForeignKey("ark_stock_lots.id", ondelete="RESTRICT"), nullable=False, comment="批次 ID")
    place_id = Column(BigInteger, ForeignKey("ark_stock_labels.id", ondelete="RESTRICT"), comment="仓位标签 ID")
    on_hand = Column(Integer, nullable=False, default=0, comment="在库数量")
    frozen = Column(Integer, nullable=False, default=0, comment="手动冻结数量")
    picked = Column(Integer, nullable=False, default=0, comment="已拣待发数量")
    version = Column(Integer, nullable=False, default=0, comment="批次库存版本")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="更新时间（北京时间）")


class LotPick(Base):
    __tablename__ = "ark_stock_lot_picks"
    __table_args__ = (
        Index("ix_stock_lot_pick_outbound", "outbound_id", "status"),
        Index("ix_stock_lot_pick_stock", "warehouse_id", "sku_id", "status"),
        CheckConstraint("quantity > 0 AND status IN ('picked', 'shipped', 'cancelled')", name="ck_stock_lot_pick_qty_state"),
        {"comment": "本地订单的批次拣货登记"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="拣货登记主键")
    outbound_id = Column(BigInteger, ForeignKey("ark_shipment_outbounds.id", ondelete="RESTRICT"), nullable=False, comment="出库单 ID")
    invoice_item_id = Column(BigInteger, ForeignKey("ark_invoice_items.id", ondelete="RESTRICT"), nullable=False, comment="订单明细 ID")
    warehouse_id = Column(BigInteger, ForeignKey("ark_warehouses.id", ondelete="RESTRICT"), nullable=False, comment="仓库 ID")
    sku_id = Column(BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=False, comment="SKU ID")
    lot_balance_id = Column(BigInteger, ForeignKey("ark_stock_lot_balances.id", ondelete="RESTRICT"), nullable=False, comment="批次库存 ID")
    quantity = Column(Integer, nullable=False, comment="拣货数量")
    status = Column(String(16), nullable=False, default="picked", comment="拣货状态")
    request_key = Column(String(128), nullable=False, unique=True, comment="请求幂等键")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), comment="操作人 ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="登记时间（北京时间）")


class LotMovement(Base):
    __tablename__ = "ark_stock_lot_movements"
    __table_args__ = (
        Index("ix_stock_lot_movement_balance", "lot_balance_id", "id"),
        Index("ix_stock_lot_movement_doc", "document_id"),
        {"comment": "批次库存、手动冻结、拣货与仓位的不可变流水"},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="批次流水主键")
    lot_balance_id = Column(BigInteger, ForeignKey("ark_stock_lot_balances.id", ondelete="RESTRICT"), nullable=False, comment="批次库存 ID")
    document_id = Column(BigInteger, ForeignKey("ark_stock_documents.id", ondelete="RESTRICT"), nullable=False, comment="关联库存单据 ID")
    kind = Column(String(24), nullable=False, comment="批次动作类型")
    on_hand_delta = Column(Integer, nullable=False, comment="在库变化量")
    frozen_delta = Column(Integer, nullable=False, comment="冻结变化量")
    picked_delta = Column(Integer, nullable=False, comment="已拣变化量")
    on_hand_after = Column(Integer, nullable=False, comment="变更后在库数量")
    frozen_after = Column(Integer, nullable=False, comment="变更后冻结数量")
    picked_after = Column(Integer, nullable=False, comment="变更后已拣数量")
    place_before_id = Column(BigInteger, comment="变更前仓位 ID")
    place_after_id = Column(BigInteger, comment="变更后仓位 ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="过账时间（北京时间）")
