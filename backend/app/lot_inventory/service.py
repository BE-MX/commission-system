"""Inventory station operations and audit views."""

import re
import unicodedata
from collections import defaultdict
from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, or_, select

from app.catalog.models import CatalogProduct, CatalogSku
from app.core.time import beijing_now
from app.commerce_transition.service import require_phase
from app.inventory.availability import sellable_available
from app.inventory.models import StockBalance, StockDocument, StockReservation
from app.inventory.service import _claim_document, _move, _validate_skus
from app.invoice.models import Invoice, InvoiceItem
from app.invoice.settlement_models import ShipmentOutbound
from app.lot_inventory.codes import make_code
from app.lot_inventory.voice_terms import fits
from app.lot_inventory.models import LotBalance, LotMovement, StockLot
from app.lot_inventory.stock import (
    KEEP_PLACE, checked_place, inbound_place, item_for, lock_stock, lot_balance, lot_for,
    mutate, order_free, print_lot, sku_details, warehouse_for,
)
from app.qr_inventory.idempotency import claim_qr_command
from app.qr_inventory.models import StockLabel
from app.qr_inventory.print_agent_service import job_status_dict

REASONS = {
    "inbound_adjust": "调整入库", "outbound_adjust": "调整出库", "freeze": "冻结库存", "unfreeze": "解冻库存",
    "count": "盘点", "relocate": "整批改仓位", "inbound_arrival": "到货收货",
}


def _free(bucket):
    return bucket.on_hand - bucket.reserved - bucket.frozen_manual if bucket else 0


def describe(db, warehouse_id, sku, product, batch, lot=None, row=None, bucket=None):
    place = db.get(StockLabel, row.place_id) if row and row.place_id else None
    available = row.on_hand - row.frozen - row.picked if row else 0
    return {**sku_details(sku, product), "warehouse_id": warehouse_id, "batch_no": batch,
            "lot_id": lot.id if lot else None, "code": make_code(sku.code, batch),
            "place_id": place.id if place else None, "place_name": place.place_name if place else None,
            "on_hand": row.on_hand if row else 0, "frozen": row.frozen if row else 0,
            "picked": row.picked if row else 0, "version": row.version if row else 0,
            "available": available, "product_free": _free(bucket), "reserved": bucket.reserved if bucket else 0}


def resolve(db, warehouse_id, *, code=None, sku_id=None, batch_no=None):
    warehouse_for(db, warehouse_id, lock=False)
    sku, product, batch = item_for(db, warehouse_id, code=code, sku_id=sku_id, batch_no=batch_no, lock=False)
    lot = lot_for(db, sku, batch)
    row = lot_balance(db, warehouse_id, lot) if lot else None
    stock = db.execute(select(StockBalance, sellable_available()).filter_by(
        warehouse_id=warehouse_id, sku_id=sku.id, quality="sellable")).one_or_none()
    bucket, free = stock if stock else (None, 0)
    result = describe(db, warehouse_id, sku, product, batch, lot, row, bucket)
    result["adjustment_max"] = max(0, min(result["available"], int(free)))
    return result


def _search_filters(keyword):
    text = unicodedata.normalize("NFKC", keyword.replace("″", '"')).lower().strip()
    text = text.replace(",", " ").replace("、", " ")
    text = re.sub(r'(?<=\d)\s+(?=(?:g|克|in|inches|inch|英寸|寸|mm)(?:\s|$))', '', text)
    # Split pasted model/size/#color/weight, keeping #30/22 and #1B/#613 intact.
    text = re.sub(r"/(?=\d+(?:\.\d+)?(?:g|克)(?:\s|$))", " ", text)
    terms = re.findall(r'#[^\s]+|[^\s/#]+', text)
    size = func.lower(func.replace(CatalogSku.size, " ", ""))
    color = func.lower(func.trim(CatalogSku.color))
    for term in terms:
        if term.startswith("#"):
            yield color == term
        elif match := re.fullmatch(r"(\d{1,11}(?:\.\d{1,3})?)(?:g|克)", term):
            weight = Decimal(match[1])
            exact = CatalogSku.weight_grams == weight
            if weight == 1:
                exact = or_(exact, (CatalogSku.unit == "gram") & CatalogSku.weight_grams.is_(None))
            yield exact
        elif match := re.fullmatch(r"(\d{1,3}(?:\.\d+)?)(?:[″\"“”]|'{2}|inch(?:es)?|in|英寸|寸)?", term):
            sizes = [match[1] + suffix for suffix in ("", '"', "''", "″", "inch", "inches", "in", "英寸", "寸")]
            exact = size.in_(sizes)
            if term == match[1]:
                # A standalone number can also be a catalog code or a word in a model.
                model = " " + CatalogProduct.model + " "
                exact = or_(exact, CatalogSku.code == term, color == term, model.contains(f" {term} "))
            yield exact
        elif re.fullmatch(r"\d+(?:\.\d+)?mm", term):
            yield size == term
        else:
            yield or_(CatalogSku.code.icontains(term, autoescape=True),
                      CatalogProduct.model.icontains(term, autoescape=True),
                      CatalogProduct.display_name.icontains(term, autoescape=True),
                      CatalogProduct.name.icontains(term, autoescape=True), color == term)


def search(db, warehouse_id, keyword, *, colors=(), models=None, specs=(), batch=None, bounds=()):
    warehouse_for(db, warehouse_id, tracked=False, lock=False)
    filters = list(_search_filters(keyword))
    if colors:
        filters.append(func.lower(func.trim(CatalogSku.color)).in_([c.lower() for c in colors]))
    if models is not None:
        filters.append(func.lower(func.trim(CatalogProduct.model)).in_(models))
    for alternatives in specs:
        filters.append(or_(*[condition for term in alternatives for condition in _search_filters(term)]))
    if batch:
        filters.extend((StockLot.batch_no == batch, LotBalance.id.is_not(None)))
    if not filters and not bounds:
        return []
    rows = db.execute(
        select(CatalogSku, CatalogProduct, StockLot.batch_no, LotBalance.on_hand,
               LotBalance.on_hand - LotBalance.frozen - LotBalance.picked,
               StockBalance.on_hand, sellable_available())
        .join(CatalogProduct, CatalogProduct.id == CatalogSku.product_id)
        .outerjoin(StockBalance, (StockBalance.sku_id == CatalogSku.id)
                   & (StockBalance.warehouse_id == warehouse_id) & (StockBalance.quality == "sellable"))
        .outerjoin(StockLot, StockLot.sku_id == CatalogSku.id)
        .outerjoin(LotBalance, (LotBalance.lot_id == StockLot.id) & (LotBalance.warehouse_id == warehouse_id))
        .where(CatalogSku.active.is_(True), CatalogProduct.active.is_(True), *filters)
        .order_by(CatalogProduct.name, CatalogSku.id, StockLot.batch_no)
    )
    products = {}
    for sku, product, batch_no, on_hand, batch_free, total, free in rows:
        quantity = (on_hand if batch else total) or 0
        available = max(0, int(free or 0))
        if batch:
            available = min(available, max(0, batch_free or 0))
        if not fits(bounds, quantity, available, sku.unit):
            continue
        if sku.id not in products:
            products[sku.id] = {**sku_details(sku, product), "batches": [], "on_hand": quantity,
                                "available": available, "matched_batch": batch}
        if batch_no is not None:
            products[sku.id]["batches"].append({"batch_no": batch_no, "on_hand": on_hand or 0})
    return list(products.values())


def reservation_sources(db, bucket):
    rows = db.execute(select(StockReservation, Invoice).join(InvoiceItem, InvoiceItem.id == StockReservation.invoice_item_id)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id).where(
            StockReservation.warehouse_id == bucket.warehouse_id, StockReservation.sku_id == bucket.sku_id,
            StockReservation.reserved > 0,
        ).with_for_update()).all()
    if not rows:
        return ""
    outbound = defaultdict(list)
    for header in db.scalars(select(ShipmentOutbound).where(
        ShipmentOutbound.invoice_id.in_({invoice.id for _, invoice in rows}),
        ShipmentOutbound.status.in_(("local_ready", "local_pending")),
    )):
        payload = header.payload or {}
        if payload.get("warehouse_id") == bucket.warehouse_id:
            for item in payload.get("items", []):
                outbound[item["invoice_item_id"]].append(header.outbound_no)
    def label(row, invoice):
        code = invoice.xiaoman_order_no or invoice.invoice_no
        references = "、".join(outbound[row.invoice_item_id])
        return f"订单 {code} 占用 {row.reserved}" + (f"（出库单 {references}）" if references else "")
    return "，".join(label(row, invoice) for row, invoice in rows)


def _changes(db, body, bucket, row, warehouse):
    action, quantity = body.action, body.quantity
    hand = frozen = 0
    place = KEEP_PLACE
    if action in {"inbound_adjust", "inbound_arrival"}:
        hand, place = quantity, inbound_place(db, warehouse, row, body.place_id)
    elif action in {"outbound_adjust", "freeze"}:
        batch_free = row.on_hand - row.picked - row.frozen
        allowed = max(0, min(batch_free, order_free(db, bucket)))
        if quantity > allowed:
            raise ValueError(f"这个批次可出 {batch_free}，本产品有 {bucket.reserved} 被订单占用，目前最多可操作 {allowed}")
        if action == "freeze":
            frozen = quantity
        else:
            hand = -quantity
    elif action == "unfreeze":
        if quantity > row.frozen:
            raise ValueError(f"该批次最多可解冻 {row.frozen}")
        frozen = -quantity
    elif action == "count":
        if body.expected_version != row.version:
            raise ValueError(f"刚有人改过这个批次，最新在库 {row.on_hand}，请按最新数量重新核对")
        if quantity < row.frozen + row.picked:
            raise ValueError(f"这个批次有 {row.frozen} 冻结、{row.picked} 已拣待发，实盘不能少于 {row.frozen + row.picked}")
        hand = quantity - row.on_hand
        if hand < 0 and -hand > order_free(db, bucket):
            sources = reservation_sources(db, bucket)
            raise ValueError(f"实盘数低于订单占用或已拣数量{f'：{sources}' if sources else ''}")
        action = "count_gain" if hand >= 0 else "count_loss"
    else:
        place = checked_place(db, warehouse.id, body.place_id).id
    return action, hand, frozen, place


def _post_changes(db, doc, row, bucket, action, hand, frozen, place):
    movement = mutate(db, doc, row, action, hand=hand, frozen=frozen, place=place)
    _move(db, doc, 1, bucket, hand, frozen=frozen, lot_managed=True)
    return movement


def execute(db, body, actor_id, user=None):
    payload = body.model_dump(mode="json")
    with db.begin_nested():
        require_phase(db, "local")
        command, fresh = claim_qr_command(db, idempotency_key=f"lot:{body.request_key}", action=body.action,
                                          payload=payload, actor_id=actor_id)
        if not fresh:
            if command.created_by != actor_id:
                raise ValueError("请求编号已被其他操作人使用")
            return command.response_snapshot
        arrival = None
        if body.action == "inbound_arrival":
            from app.lot_inventory.arrivals import lock_receipt
            arrival = lock_receipt(db, body)
        warehouse = warehouse_for(db, body.warehouse_id)
        if arrival:
            _, _, source_lot = arrival
            sku, product, batch = item_for(db, warehouse.id, sku_id=source_lot.sku_id, batch_no=source_lot.batch_no)
        else:
            sku, product, batch = item_for(db, warehouse.id, code=body.code, sku_id=body.sku_id, batch_no=body.batch_no)
        if body.action == "print":
            _validate_skus(db, [sku.id])
            lot = lot_for(db, sku, batch, create=True)
            job = print_lot(db, warehouse.id, lot, sku, product, body.copies, f"lot:{body.request_key}", actor_id)
            result = {"print_job": job_status_dict(job), "code": make_code(sku.code, batch)}
        else:
            bucket, lot, row = lock_stock(db, warehouse.id, sku, batch, create=body.action.startswith("inbound_"))
            action, hand, frozen, place = _changes(db, body, bucket, row, warehouse)
            doc, _ = _claim_document(db, f"lot:{body.request_key}", payload, kind=action,
                                     reason=body.reason or REASONS[body.action], source_type=f"qr_lot_{'arrival' if arrival else 'station'}",
                                     source_id=str(body.arrival_line_id or row.id), created_by=actor_id)
            def apply_stock(stock_doc, _warehouse=None, production_item=None):
                if production_item is not None and production_item.local_sku_id != sku.id:
                    raise ValueError("生产明细的 SKU 与批次不一致")
                return _post_changes(db, stock_doc, row, bucket, action, hand, frozen, place)

            linked = arrival and arrival[1].values.get("local_production_item_id")
            if linked:
                from app.lot_inventory.arrivals import receive_production
                receive_production(db, arrival, body, user, doc, apply_stock)
                movement = db.scalar(select(LotMovement).filter_by(document_id=doc.id))
            else:
                movement = apply_stock(doc)
            if arrival:
                from app.lot_inventory.arrivals import record_receipt
                record_receipt(db, arrival, body.quantity, actor_id)
            result = {"document_id": doc.id, "reversible": True, "movement_id": movement.id, "lot": describe(db, warehouse.id, sku, product, batch, lot, row, bucket)}
            if body.copies:
                job = print_lot(db, warehouse.id, lot, sku, product, body.copies, f"lot:{body.request_key}", actor_id)
                result["print_job"] = job_status_dict(job)
        result = jsonable_encoder(result)
        command.response_snapshot = result
        db.flush()
        return result


def undo(db, body, actor_id, user=None):
    with db.begin_nested():
        require_phase(db, "local")
        original = db.get(StockDocument, body.document_id, with_for_update=True, populate_existing=True)
        if original is None or original.source_type not in {"qr_lot_station", "qr_lot_arrival"} or original.created_by != actor_id:
            raise ValueError("找不到当前操作人可撤销的单据")
        payload = body.model_dump(mode="json")
        doc, fresh = _claim_document(db, f"lot:{body.request_key}", payload, kind="reversal", reason="扫码仓撤销",
                                     source_type="qr_lot_reversal", created_by=actor_id)
        if not fresh:
            return {"document_id": doc.id}
        if original.reversed_by_id is not None:
            raise ValueError("此单据已撤销")
        if original.payload.get("copies"):
            from app.invoice_shipping.warehouse_queue import cancel_inbound
            cancel_inbound(db, original.idempotency_key)
        if original.source_type == "qr_lot_arrival":
            from app.lot_inventory.arrivals import lock_undo
            arrival = lock_undo(db, int(original.source_id), body.warehouse_id)
            if arrival[1].values.get("local_production_item_id"):
                from app.production.local_models import ProductionEvent
                from app.production.local_receipt_service import reverse_receipt
                from app.production.local_schemas import Action
                from app.stock.models import ProductionOrderItem
                event = db.scalar(select(ProductionEvent).where(
                    ProductionEvent.stock_document_id == original.id, ProductionEvent.action == "receive"))
                stock_item = db.get(ProductionOrderItem, event.item_id) if event else None
                if stock_item is None:
                    raise ValueError("找不到这笔到货对应的生产收货记录")
                reverse_receipt(db, event.id, Action(request_key=body.request_key,
                    expected_version=stock_item.local_version, reason="扫码仓撤销收货"), user, reversal_doc=doc)
                return {"document_id": doc.id}
        else:
            arrival = None
        warehouse_for(db, body.warehouse_id)
        fact = db.scalar(select(LotMovement).where(LotMovement.document_id == original.id))
        if fact is None:
            raise ValueError("找不到可撤销的批次流水")
        row = db.get(LotBalance, fact.lot_balance_id)
        if row.warehouse_id != body.warehouse_id:
            raise ValueError("此单据不属于当前仓库")
        lot = db.get(StockLot, row.lot_id)
        sku, _, _ = item_for(db, row.warehouse_id, sku_id=lot.sku_id, batch_no=lot.batch_no)
        bucket, _, row = lock_stock(db, row.warehouse_id, sku, lot.batch_no)
        latest = db.scalar(select(LotMovement.id).where(LotMovement.lot_balance_id == row.id)
                           .order_by(LotMovement.id.desc()).limit(1).with_for_update())
        if latest != fact.id:
            raise ValueError("该批次已发生后续操作，请核对后使用调整")
        if fact.place_before_id is not None:
            checked_place(db, row.warehouse_id, fact.place_before_id)
        mutate(db, doc, row, "reversal", hand=-fact.on_hand_delta, frozen=-fact.frozen_delta, place=fact.place_before_id)
        _move(db, doc, 1, bucket, -fact.on_hand_delta, frozen=-fact.frozen_delta, lot_managed=True)
        if arrival:
            from app.lot_inventory.arrivals import record_receipt
            record_receipt(db, arrival, -fact.on_hand_delta, actor_id)
        doc.reversal_of_id, original.reversed_by_id = original.id, doc.id
        db.flush()
        return {"document_id": doc.id}


def history(db, warehouse_id, *, kind=None, lot_id=None, today=False, limit=50, before=None):
    select_rows = (select(LotMovement, StockLot, StockDocument, CatalogSku, CatalogProduct)
        .join(LotBalance, LotBalance.id == LotMovement.lot_balance_id).join(StockLot, StockLot.id == LotBalance.lot_id)
        .join(StockDocument, StockDocument.id == LotMovement.document_id).join(CatalogSku, CatalogSku.id == StockLot.sku_id)
        .join(CatalogProduct, CatalogProduct.id == CatalogSku.product_id).where(LotBalance.warehouse_id == warehouse_id))
    if kind:
        select_rows = select_rows.where(LotMovement.kind == kind)
    if lot_id:
        select_rows = select_rows.where(StockLot.id == lot_id)
    if today:
        select_rows = select_rows.where(LotMovement.created_at >= beijing_now().replace(hour=0, minute=0, second=0, microsecond=0))
    if before:
        select_rows = select_rows.where(LotMovement.id < before)
    records = db.execute(select_rows.order_by(LotMovement.id.desc()).limit(limit)).all()
    def shipment_id(doc):
        if doc.source_type in {"qr_lot_pick", "qr_lot_unpick"}:
            return int(doc.source_id)
        identity = doc.payload.get("shipment_id")
        if isinstance(identity, str) and identity.startswith("local-") and identity[6:].isdigit():
            return int(identity[6:])
        return None
    identities = {shipment_id(doc) for _, _, doc, _, _ in records} - {None}
    outbounds = dict(db.execute(select(ShipmentOutbound.id, ShipmentOutbound.outbound_no)
                                .where(ShipmentOutbound.id.in_(identities))).all()) if identities else {}
    return [{**sku_details(sku, product), "id": fact.id, "lot_id": lot.id, "batch_no": lot.batch_no, "kind": fact.kind,
             "quantity": fact.on_hand_delta, "frozen_delta": fact.frozen_delta, "picked_delta": fact.picked_delta,
             "on_hand": fact.on_hand_after, "document_id": doc.id, "source_type": doc.source_type, "source_id": doc.source_id,
             "outbound_no": outbounds.get(shipment_id(doc)), "reason": doc.reason,
             "created_by": doc.created_by, "created_at": fact.created_at.isoformat()}
            for fact, lot, doc, sku, product in records]


def balances(db, warehouse_id, *, before=None, limit=50):
    statement = (select(LotBalance, StockLot, CatalogSku, CatalogProduct, StockLabel)
        .join(StockLot, StockLot.id == LotBalance.lot_id).join(CatalogSku, CatalogSku.id == StockLot.sku_id)
        .join(CatalogProduct, CatalogProduct.id == CatalogSku.product_id)
        .outerjoin(StockLabel, StockLabel.id == LotBalance.place_id)
        .where(LotBalance.warehouse_id == warehouse_id))
    if before:
        statement = statement.where(LotBalance.id < before)
    return [{**sku_details(sku, product), "id": row.id, "lot_id": lot.id, "batch_no": lot.batch_no,
             "place_name": place.place_name if place else None, "on_hand": row.on_hand, "frozen": row.frozen,
             "picked": row.picked, "available": row.on_hand - row.frozen - row.picked}
            for row, lot, sku, product, place in db.execute(statement.order_by(LotBalance.id.desc()).limit(limit))]
