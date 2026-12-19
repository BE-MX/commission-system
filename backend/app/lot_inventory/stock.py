"""Shared LOT transaction primitives. The caller owns commit."""

from collections import defaultdict

from sqlalchemy import literal, select

from app.catalog.models import CatalogProduct, CatalogSku
from app.commerce_transition.service import require_phase, require_resource_scope
from app.inventory.models import StockReservation, Warehouse
from app.inventory.service import _bucket, _lock_warehouses, _move, _validate_skus
from app.lot_inventory.codes import make_code, normalize_batch, parse_code
from app.lot_inventory.models import LotBalance, LotMovement, LotPick, StockLot
from app.qr_inventory.models import StockLabel
from app.qr_inventory.print_service import create_print_job, product_label_item

MAX_QUANTITY = 2147483647
KEEP_PLACE = object()


def warehouse_for(db, warehouse_id, *, tracked=True, lock=True):
    if lock:
        require_phase(db, "local")
        _lock_warehouses(db, [warehouse_id])
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None or not warehouse.active:
        raise ValueError("仓库不存在或已停用")
    if tracked and not warehouse.lot_activated:
        raise ValueError("此仓库还未启用批次管理，请先完成期初盘点")
    return warehouse


def item_for(db, warehouse_id, *, code=None, sku_id=None, batch_no=None, lock=True):
    if code:
        sku_code, batch_no = parse_code(code)
        sku_id = db.scalar(select(CatalogSku.id).where(CatalogSku.code == sku_code))
    else:
        batch_no = normalize_batch(batch_no)
    sku = db.get(CatalogSku, sku_id) if sku_id else None
    product = db.get(CatalogProduct, sku.product_id) if sku else None
    if not sku or not product or not sku.active or not product.active:
        raise ValueError("找不到有效的商品批次，请核对 SKU")
    if lock:
        require_resource_scope(db, "local", "sku", str(sku.id), str(warehouse_id))
    else:
        from app.stock.local_query_service import local_resource_predicate
        allowed = db.scalar(select(local_resource_predicate(db, literal(sku.id), literal(warehouse_id))))
        if not allowed:
            raise ValueError("该产品库存尚未切入方舟，或已冻结办理")
    return sku, product, batch_no


def lot_for(db, sku, batch, *, create=False):
    query = select(StockLot).where(StockLot.sku_id == sku.id, StockLot.batch_no == batch)
    if create:
        # All LOT writers lock the catalog SKU before an exact current read. A
        # SKU can have stock in two warehouses, so their warehouse locks alone
        # cannot serialize creation of the shared batch identity.
        lot = db.scalar(query.with_for_update().execution_options(populate_existing=True))
        if lot is None:
            lot = StockLot(sku_id=sku.id, batch_no=batch, code=make_code(sku.code, batch))
            db.add(lot)
            db.flush()
        return lot
    return db.scalar(query)


def lock_stock(db, warehouse_id, sku, batch, *, create=False):
    _validate_skus(db, [sku.id])
    bucket = _bucket(db, warehouse_id, sku.id, "sellable", create=create)
    lot = lot_for(db, sku, batch, create=create)
    if lot is None:
        raise ValueError("这个批次还未建档")
    row = lot_balance(db, warehouse_id, lot, lock=True)
    if row is None:
        if not create:
            raise ValueError("这个批次在本仓没有库存")
        row = LotBalance(lot_id=lot.id, warehouse_id=warehouse_id, on_hand=0, frozen=0, picked=0, version=0)
        db.add(row)
        db.flush()
    return bucket, lot, row


def lot_balance(db, warehouse_id, lot, *, lock=False):
    query = select(LotBalance).where(LotBalance.warehouse_id == warehouse_id, LotBalance.lot_id == lot.id)
    return db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)


def pick_exposure(db, bucket, *, lock=True):
    """Read post-lock quantities. Unreserved picked stock cannot be promised to another order."""
    statement = select(LotPick.invoice_item_id, LotPick.quantity).where(
        LotPick.warehouse_id == bucket.warehouse_id, LotPick.sku_id == bucket.sku_id, LotPick.status == "picked")
    picks = db.execute(statement.with_for_update() if lock else statement).all()
    if not picks:
        return {}, {}
    statement = select(StockReservation.invoice_item_id, StockReservation.reserved).where(
        StockReservation.warehouse_id == bucket.warehouse_id, StockReservation.sku_id == bucket.sku_id,
        StockReservation.invoice_item_id.in_({item_id for item_id, _ in picks}))
    reservations = dict(db.execute(statement.with_for_update() if lock else statement).all())
    totals = defaultdict(int)
    for item_id, quantity in picks:
        totals[item_id] += quantity
    return totals, reservations


def order_free(db, bucket):
    picked, reserved = pick_exposure(db, bucket)
    unreserved = sum(max(0, quantity - reserved.get(item_id, 0)) for item_id, quantity in picked.items())
    return bucket.on_hand - bucket.reserved - bucket.frozen_manual - unreserved


def checked_place(db, warehouse_id, place_id):
    place = db.get(StockLabel, place_id) if place_id is not None else None
    if place is None or place.warehouse_id != warehouse_id or place.kind != "place" or place.status != "active":
        raise ValueError("请选择本仓库的有效仓位")
    return place


def inbound_place(db, warehouse, row, place_id):
    if row.on_hand and row.place_id and place_id not in (None, row.place_id):
        raise ValueError("该批次已有仓位，整批搬位请用「改仓位」")
    return checked_place(db, warehouse.id, place_id or row.place_id or warehouse.staging_place_id).id


def mutate(db, doc, row, kind, *, hand=0, frozen=0, picked=0, place=KEEP_PLACE):
    next_hand, next_frozen, next_picked = row.on_hand + hand, row.frozen + frozen, row.picked + picked
    if not (0 <= next_frozen and 0 <= next_picked and next_frozen + next_picked <= next_hand <= MAX_QUANTITY):
        raise ValueError(f"库存变动后不能少于冻结 {row.frozen} 和已拣待发 {row.picked} 的合计")
    prior_place = row.place_id
    if place is not KEEP_PLACE:
        row.place_id = place
    row.on_hand, row.frozen, row.picked = next_hand, next_frozen, next_picked
    row.version += 1
    movement = LotMovement(document_id=doc.id, lot_balance_id=row.id, kind=kind, on_hand_delta=hand,
                           frozen_delta=frozen, picked_delta=picked, on_hand_after=next_hand,
                           frozen_after=next_frozen, picked_after=next_picked,
                           place_before_id=prior_place, place_after_id=row.place_id)
    db.add(movement)
    db.flush()
    return movement


def receive_stock(db, doc, warehouse, sku_id, batch, quantity, place_id, kind):
    sku, _, batch = item_for(db, warehouse.id, sku_id=sku_id, batch_no=batch)
    bucket, lot, row = lock_stock(db, warehouse.id, sku, batch, create=True)
    place = inbound_place(db, warehouse, row, place_id)
    mutate(db, doc, row, kind, hand=quantity, place=place)
    _move(db, doc, 1, bucket, quantity, lot_managed=True)
    return lot, row


def sku_details(sku, product):
    return {"sku_id": sku.id, "sku_code": sku.code, "product_name": product.display_name or product.name,
            "model": product.model, "size": sku.size, "color": sku.color, "unit": sku.unit,
            "weight_grams": str(sku.weight_grams) if sku.weight_grams is not None else None}


def print_lot(db, warehouse_id, lot, sku, product, copies, key, actor_id):
    code = make_code(sku.code, lot.batch_no)
    details = sku_details(sku, product)
    details["unit_label"] = "1g" if sku.unit == "gram" else "件"
    label = product_label_item(code, details, batch_no=lot.batch_no)
    return create_print_job(db, warehouse_id=warehouse_id, reason="lot_label", items=[label] * copies,
                            printer_name=None, protocol="PDF", actor_id=actor_id,
                            lot_id=lot.id, request_key=key)
