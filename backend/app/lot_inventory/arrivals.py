"""Confirm reviewed factory delivery lines for local, partial receipt."""

from sqlalchemy import select

from app.commerce_transition.service import require_phase
from app.factory_inbound import service as factory
from app.factory_inbound.models import Line, Note
from app.inventory.service import _validate_skus
from app.lot_inventory.codes import make_code, parse_code
from app.lot_inventory.models import StockLot
from app.lot_inventory.stock import item_for, lot_for, sku_details, warehouse_for
from app.catalog.models import CatalogProduct, CatalogSku
from app.production import local_service as production
from app.production.local_models import ProductionSupply
from app.production.local_schemas import ReceiptAllocation, ReceiptCreate
from app.stock.models import ProductionOrderItem


def confirm(db, note_id, body, user):
    require_phase(db, "local")
    note = factory._note(db, note_id, user, edit=True, version=body.version)
    factory._check_draft_only(db, note)
    if not note.delivery_no or note.duplicate_suspected_note_id or note.recognition_status != "done":
        raise ValueError("请先完成到货单识别、单号和重复核对")
    ids = {line.line_id for line in body.lines}
    if len(ids) != len(body.lines):
        raise ValueError("到货单行不能重复")
    rows = db.scalars(select(Line).where(Line.note_id == note.id, Line.id.in_(ids))
                      .order_by(Line.id).with_for_update()).all()
    if len(rows) != len(ids) or any(row.batch_id or row.local_lot_id for row in rows):
        raise ValueError("请核对到货明细；已经走小满入库的行不能转方舟收货")
    if db.scalar(select(Line.id).where(Line.note_id == note.id, Line.batch_id.is_not(None)).limit(1)):
        raise ValueError("该到货单已有小满入库记录，请使用单独的方舟到货单")
    warehouse = warehouse_for(db, body.warehouse_id)
    bodies = {line.line_id: line for line in body.lines}
    _validate_skus(db, [line.sku_id for line in body.lines])
    for row in rows:
        line = bodies[row.id]
        sku, _, batch = item_for(db, warehouse.id, sku_id=line.sku_id, batch_no=line.batch_no)
        lot = lot_for(db, sku, batch, create=True)
        if line.production_item_id is not None:
            item = db.get(ProductionOrderItem, line.production_item_id)
            if item is None or item.local_sku_id != sku.id:
                raise ValueError("生产明细与收货 SKU 不一致")
        row.local_lot_id, row.local_expected_qty = lot.id, line.quantity
        row.values = dict(row.values, local_production_item_id=line.production_item_id, production_batch=batch)
    note.local_warehouse_id, note.status = warehouse.id, "pending_receipt"
    factory._log(db, note, user, "confirm_local_receipt", after={"warehouse_id": warehouse.id, "line_ids": sorted(ids)})
    db.flush()
    return lookup(db, warehouse.id, note_no=note.inbound_no, pending_only=False)


def lookup(db, warehouse_id, *, note_no=None, code=None, pending_only=True):
    query = (select(Note, Line, StockLot, CatalogSku, CatalogProduct).join(Line, Line.note_id == Note.id)
        .join(StockLot, StockLot.id == Line.local_lot_id).join(CatalogSku, CatalogSku.id == StockLot.sku_id)
        .join(CatalogProduct, CatalogProduct.id == CatalogSku.product_id)
        .where(Note.local_warehouse_id == warehouse_id))
    if note_no:
        query = query.where(Note.inbound_no == note_no.strip().upper())
    if code:
        sku_code, batch = parse_code(code)
        query = query.where(CatalogSku.code == sku_code, StockLot.batch_no == batch)
    if pending_only:
        query = query.where(Note.status == "pending_receipt")
        if code:
            query = query.where(Line.local_received_qty < Line.local_expected_qty)
    return [{"note_id": note.id, "note_no": note.inbound_no, "status": note.status, "line_id": row.id, "line_no": row.line_no,
             **sku_details(sku, product),
             "batch_no": lot.batch_no, "code": make_code(sku.code, lot.batch_no),
             "quantity": row.local_expected_qty, "received": row.local_received_qty}
            for note, row, lot, sku, product in db.execute(query.order_by(Note.id.desc(), Line.line_no).limit(250))]


def _locked(db, line_id, warehouse_id):
    require_phase(db, "local")
    note_id = db.scalar(select(Line.note_id).where(Line.id == line_id))
    note = db.get(Note, note_id, with_for_update=True, populate_existing=True) if note_id else None
    if note is None or note.local_warehouse_id != warehouse_id:
        raise ValueError("找不到本仓库的本地到货单行")
    row = db.get(Line, line_id, with_for_update=True, populate_existing=True)
    lot = db.get(StockLot, row.local_lot_id) if row.local_lot_id else None
    if lot is None or row.batch_id or note.status not in {"pending_receipt", "received"}:
        raise ValueError("该到货单行未确认本地入库")
    return note, row, lot


def lock_receipt(db, body):
    note, row, lot = _locked(db, body.arrival_line_id, body.warehouse_id)
    remaining = row.local_expected_qty - row.local_received_qty
    if body.quantity > remaining:
        raise ValueError(f"多到 {body.quantity - remaining}，请走调整入库并备注到货单号 {note.inbound_no}")
    return note, row, lot


def lock_undo(db, line_id, warehouse_id):
    return _locked(db, line_id, warehouse_id)


def record_receipt(db, arrival, quantity, actor_id):
    note, row, _ = arrival
    row.local_received_qty += quantity
    note.version += 1
    note.updated_by = actor_id
    db.flush()
    incomplete = db.scalar(select(Line.id).where(
        Line.note_id == note.id, Line.local_lot_id.is_not(None), Line.local_received_qty < Line.local_expected_qty,
    ).limit(1).with_for_update())
    note.status = "pending_receipt" if incomplete is not None else "received"


def receive_production(db, arrival, body, user, doc, stock_writer):
    note, line, lot = arrival
    item_id = line.values.get("local_production_item_id")
    item = db.get(ProductionOrderItem, item_id)
    if item is None or item.local_sku_id != lot.sku_id:
        raise ValueError("生产明细与收货批次不一致")
    quantity_left = body.quantity
    allocations = []
    supplies = db.scalars(select(ProductionSupply).where(ProductionSupply.production_item_id == item.id)
        .order_by(ProductionSupply.id)).all()
    for supply in supplies:
        quantity = min(quantity_left, supply.quantity - supply.received_quantity - supply.released_quantity)
        if quantity > 0:
            allocations.append(ReceiptAllocation(supply_id=supply.id, quantity=quantity))
            quantity_left -= quantity
    production.receive(db, item.id, ReceiptCreate(request_key=body.request_key, expected_version=item.local_version,
        quantity=body.quantity, warehouse_id=body.warehouse_id, batch_no=lot.batch_no, place_id=body.place_id,
        reason=f"到货单 {note.inbound_no}", allocations=allocations), user, stock_writer=stock_writer, stock_document=doc)
