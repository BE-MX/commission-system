"""Sellable quantity left after orders, hand freezes, and unreserved picks."""

from sqlalchemy import case, func, select

from app.inventory.models import StockBalance, StockReservation
from app.lot_inventory.models import LotPick


def sellable_available():
    picked = (select(LotPick.warehouse_id, LotPick.sku_id, LotPick.invoice_item_id,
                     func.sum(LotPick.quantity).label("quantity"))
              .where(LotPick.status == "picked")
              .group_by(LotPick.warehouse_id, LotPick.sku_id, LotPick.invoice_item_id).subquery())
    unreserved = picked.c.quantity - func.coalesce(StockReservation.reserved, 0)
    exposure = (select(func.coalesce(func.sum(case((unreserved > 0, unreserved), else_=0)), 0))
        .select_from(picked).outerjoin(StockReservation, (StockReservation.invoice_item_id == picked.c.invoice_item_id)
                & (StockReservation.warehouse_id == picked.c.warehouse_id))
        .where(picked.c.warehouse_id == StockBalance.warehouse_id, picked.c.sku_id == StockBalance.sku_id)
        .correlate(StockBalance).scalar_subquery())
    return StockBalance.on_hand - StockBalance.reserved - StockBalance.frozen_manual - exposure
