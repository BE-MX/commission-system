"""Share picks between warehouse and QC. Deduct once on formal shipment."""

from collections import defaultdict

from sqlalchemy import select

from app.inventory.models import StockBalance, StockReservation, Warehouse
from app.inventory.service import _bucket, _claim_document, _lock_warehouses
from app.invoice.settlement_models import ShipmentOutbound
from app.lot_inventory.models import LotBalance, LotPick
from app.lot_inventory.stock import item_for, lock_stock, lot_balance, lot_for, mutate, pick_exposure, warehouse_for
from app.qr_inventory.idempotency import claim_qr_command
from app.shipping_inspection.print_service import sort_outbound_print_items

PICKABLE = {"local_pending", "local_ready"}


def enabled(db, outbound):
    if outbound is None or (outbound.payload or {}).get("transaction_mode") != "local":
        return False
    warehouse = db.get(Warehouse, outbound.payload.get("warehouse_id"))
    return bool(warehouse and warehouse.lot_activated)


def lines(outbound):
    # Match the printed sheet and the QC station, including duplicate SKU rows.
    items = [{**item, "spec": item.get("model")} for item in outbound.payload["items"]]
    return {int(item["invoice_item_id"]): item for item in sort_outbound_print_items(items)}


def progress(db, outbound, *, current=False):
    totals = defaultdict(int)
    statement = select(LotPick.invoice_item_id, LotPick.quantity).where(
        LotPick.outbound_id == outbound.id, LotPick.status.in_(("picked", "shipped")))
    for item_id, quantity in db.execute(statement.with_for_update() if current else statement):
        totals[item_id] += quantity
    return {str(key): {"ordered": item["qty"], "picked": totals[key]} for key, item in lines(outbound).items()}


def _live_picks(db, outbound_id, item_id=None, *, lock=True):
    query = select(LotPick).where(LotPick.outbound_id == outbound_id, LotPick.status == "picked")
    if item_id is not None:
        query = query.where(LotPick.invoice_item_id == item_id)
    query = query.order_by(LotPick.lot_balance_id, LotPick.id)
    return db.scalars(query.with_for_update().execution_options(populate_existing=True) if lock else query).all()


def _target(db, outbound, code, item_id, *, lock=True):
    if outbound is None or outbound.status not in PICKABLE or not enabled(db, outbound):
        raise ValueError("此出库单当前无法扫码出库")
    warehouse = warehouse_for(db, outbound.payload["warehouse_id"], lock=lock)
    sku, product, batch = item_for(db, warehouse.id, code=code, lock=lock)
    matching = [(key, item) for key, item in lines(outbound).items() if item.get("local_sku_id") == sku.id]
    if item_id is not None:
        matching = [(key, item) for key, item in matching if key == item_id]
    if not matching:
        raise ValueError("这个批次的产品不在本出库单的对应明细")
    by_line = defaultdict(int)
    for pick in _live_picks(db, outbound.id, lock=lock):
        by_line[pick.invoice_item_id] += pick.quantity
    first = next(((key, item["qty"] - by_line[key]) for key, item in matching if item["qty"] > by_line[key]), None)
    if first is None:
        raise ValueError("这一项已经出够了")
    key, remaining = first
    if lock:
        bucket, lot, row = lock_stock(db, warehouse.id, sku, batch)
    else:
        lot = lot_for(db, sku, batch)
        row = lot_balance(db, warehouse.id, lot) if lot else None
        bucket = db.scalar(select(StockBalance).filter_by(warehouse_id=warehouse.id, sku_id=sku.id, quality="sellable"))
        if row is None or bucket is None:
            raise ValueError("这个批次在本仓没有库存")
    picked, reservations = pick_exposure(db, bucket, lock=lock)
    claimable = max(0, reservations.get(key, 0) - picked.get(key, 0))
    if key not in reservations:
        query = select(StockReservation).filter_by(invoice_item_id=key, warehouse_id=warehouse.id)
        reservation = db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)
        claimable = reservation.reserved if reservation else 0
    others = sum(max(0, quantity - reservations.get(invoice_item_id, 0))
                 for invoice_item_id, quantity in picked.items())
    free = max(0, bucket.on_hand - bucket.reserved - bucket.frozen_manual - others)
    batch_free = row.on_hand - row.frozen - row.picked
    maximum = min(remaining, batch_free, claimable + free)
    if maximum <= 0:
        raise ValueError("这个批次没有可拣货数量，请核对库存及订单占用")
    return warehouse, sku, product, lot, row, key, remaining, maximum


def preview(db, outbound, code, item_id=None):
    _, sku, product, lot, row, key, remaining, maximum = _target(db, outbound, code, item_id, lock=False)
    return {"invoice_item_id": key, "remaining": remaining, "maximum": maximum, "batch_no": lot.batch_no,
            "product_name": product.display_name or product.name, "sku_code": sku.code, "unit": sku.unit,
            "available": row.on_hand - row.frozen - row.picked}


def confirm(db, outbound, body, actor_id, session_id):
    key = f"lot-pick:{session_id}:{body.request_id}"
    if len(key) > 128:
        raise ValueError("请求编号过长")
    with db.begin_nested():
        payload = body.model_dump(mode="json") | {"outbound_id": outbound.id}
        command, fresh = claim_qr_command(db, idempotency_key=key, action="lot_pick", payload=payload, actor_id=actor_id)
        if not fresh:
            prior = db.get(LotPick, command.response_snapshot["pick_id"], with_for_update=True, populate_existing=True)
            if not prior or prior.status != "picked":
                raise ValueError("原拣货登记已撤销或已发货，请刷新核对")
            return {"pick_id": prior.id, "progress": progress(db, outbound, current=True)}
        warehouse, sku, _, _, row, item_id, _, maximum = _target(db, outbound, body.code, body.invoice_item_id)
        if body.quantity > maximum:
            raise ValueError(f"数量已变化，当前最多可出 {maximum}")
        doc, _ = _claim_document(db, key, payload, kind="pick", reason="发货质检扫码拣货",
                                 source_type="qr_lot_pick", source_id=str(outbound.id), created_by=actor_id)
        pick = LotPick(outbound_id=outbound.id, invoice_item_id=item_id, warehouse_id=warehouse.id, sku_id=sku.id,
                       lot_balance_id=row.id, quantity=body.quantity, request_key=key, created_by=actor_id)
        db.add(pick)
        mutate(db, doc, row, "pick", picked=body.quantity)
        result = {"pick_id": pick.id, "progress": progress(db, outbound, current=True)}
        command.response_snapshot = result
        db.flush()
        return result


def require_complete(db, outbound):
    if not enabled(db, outbound):
        return
    actual = defaultdict(int)
    for pick in _live_picks(db, outbound.id):
        actual[pick.invoice_item_id] += pick.quantity
    missing = sum(item["qty"] != actual[key] for key, item in lines(outbound).items())
    if missing:
        raise ValueError(f"还有 {missing} 项没扫码出库")


def _lock_balance(db, identity):
    return db.get(LotBalance, identity, with_for_update=True, populate_existing=True)


def ship_line(db, doc, bucket, outbound_id, item_id, quantity):
    if not outbound_id:
        raise ValueError("批次库存只能在本地出库单扫齐后正式发货")
    active = _live_picks(db, outbound_id, item_id)
    if sum(pick.quantity for pick in active) != quantity:
        raise ValueError("出库明细还未拣齐，请在扫码仓或手机发货质检页扫码")
    for pick in active:
        if (pick.warehouse_id, pick.sku_id) != (bucket.warehouse_id, bucket.sku_id):
            raise ValueError("拣货的仓库或产品与当前出库明细不符")
        row = _lock_balance(db, pick.lot_balance_id)
        pick.status = "shipped"
        mutate(db, doc, row, "outbound_order", hand=-pick.quantity, picked=-pick.quantity)


def undo_one(db, outbound, actor_id, session_id, pick_id):
    """An operator may only undo their own registration from this station."""
    if not enabled(db, outbound):
        raise ValueError("此单未启用批次拣货")
    _lock_warehouses(db, [outbound.payload["warehouse_id"]])
    pick = db.scalar(select(LotPick).filter_by(id=pick_id, outbound_id=outbound.id, created_by=actor_id,
        warehouse_id=outbound.payload["warehouse_id"]).with_for_update().execution_options(populate_existing=True))
    if not pick or not pick.request_key.startswith(f"lot-pick:{session_id}:"):
        raise ValueError("仅可撤销本人在扫码仓或本次质检中对应的拣货记录")
    release(db, outbound, actor_id, pick_id=pick.id)
    return {"progress": progress(db, outbound, current=True)}


def release(db, outbound, actor_id, *, pick_id=None):
    if not enabled(db, outbound):
        return
    if outbound.status not in PICKABLE:
        raise ValueError("本单已正式发货或取消，不能撤销拣货")
    warehouse_id = outbound.payload["warehouse_id"]
    _lock_warehouses(db, [warehouse_id])
    active = [pick for pick in _live_picks(db, outbound.id) if pick_id is None or pick.id == pick_id]
    for sku_id in sorted({pick.sku_id for pick in active}):
        _bucket(db, warehouse_id, sku_id, "sellable", create=False)
    for pick in active:
        key = f"lot-unpick:{pick.id}"
        doc, fresh = _claim_document(db, key, {"pick_id": pick.id}, kind="unpick", reason="撤销订单拣货",
                                     source_type="qr_lot_unpick", source_id=str(outbound.id), created_by=actor_id)
        if fresh:
            pick.status = "cancelled"
            mutate(db, doc, _lock_balance(db, pick.lot_balance_id), "unpick", picked=-pick.quantity)
