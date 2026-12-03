"""Current presale editor rows and immutable historical shipment projection."""
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace
from sqlalchemy import select

from app.invoice.settlement_models import ShipmentSettlement, SettlementItem


def current_items(invoice):
    return [item for item in invoice.items if not getattr(item, "presale_archived", 0)]


def remote_quantity(item):
    return item.presale_shipped_quantity if getattr(item, "presale_archived", 0) else item.quantity


def remote_amount(item):
    return Decimal(item.presale_shipped_amount or 0) if getattr(item, "presale_archived", 0) else Decimal(item.total_price or 0)


def remote_items(invoice):
    from app.invoice.presale_order_revision import config
    if config(invoice):
        return current_items(invoice)
    return [item for item in invoice.items if remote_quantity(item)]


def shipped_lines(db, invoice, *, current=False):
    from app.invoice.presale_order_revision import history

    facts = history(db, invoice, current=current) if db is not None and invoice.id is not None else {}
    shipped = {}
    for item in invoice.items:
        if item.presale_archived:
            quantity, amount = item.presale_shipped_quantity, Decimal(item.presale_shipped_amount or 0)
        else:
            quantity, amount = facts.get(item.id, (0, Decimal(0)))
        if quantity:
            shipped[item.id] = (quantity, amount)
    return shipped


def remaining_line(item, shipped_quantity, shipped_amount):
    quantity = item.quantity - shipped_quantity
    if quantity < 0:
        raise ValueError("历史出库数量超过原产品数量，请先核对原单")
    amount = Decimal(item.total_price or 0) - shipped_amount
    gross = (Decimal(item.price_per_piece or 0) * quantity).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return {"quantity": quantity, "total_price": amount, "discount_amount": amount - gross}


def pending_payloads(payloads, previous_items, archived_ids, expected_shipped):
    """Use the saved shipment facts to distinguish pending quantities from older echoes."""
    for payload in payloads:
        previous = previous_items.get(payload.id)
        expected = expected_shipped.get(payload.id)
        if expected is not None and (previous is None or payload.id in archived_ids
                                     or expected <= 0 or expected != previous.presale_shipped_quantity):
            raise ValueError("预售已发数量已变化，请刷新订单后保存待发明细")
        if previous is None or not (previous.presale_archived and previous.presale_shipped_quantity):
            yield payload
            continue
        remaining = remaining_line(previous, previous.presale_shipped_quantity,
                                   Decimal(previous.presale_shipped_amount or 0))
        if not remaining["quantity"]:
            continue
        if payload.id in archived_ids:
            raise ValueError("预售明细已拆分，请刷新订单后保存待发明细")
        if expected is not None:
            yield payload
        elif (payload.quantity == previous.quantity and payload.price_per_piece == previous.price_per_piece
              and payload.discount_amount == previous.discount_amount):
            yield payload.model_copy(update={"quantity": remaining["quantity"], "discount_amount": remaining["discount_amount"]})
        else:
            raise ValueError("请刷新订单后修改部分发货的待发明细")


def prepare_replace(db, invoice):
    """Archive referenced rows once. Keep original IDs, prices and quantities.

    A next-batch edit creates fresh current rows for any previously referenced
    row, even when the client echoes its old ID. Cancelled references remain
    locally but contribute no products to the remote order.
    """
    rows = db.execute(select(SettlementItem, ShipmentSettlement.state).join(
        ShipmentSettlement, ShipmentSettlement.id == SettlementItem.settlement_id).where(
        ShipmentSettlement.invoice_id == invoice.id).order_by(SettlementItem.id).with_for_update()).all()
    referenced, shipped = set(), {}
    for line, state in rows:
        referenced.add(line.invoice_item_id)
        if state == "shipped":
            quantity, amount = shipped.get(line.invoice_item_id, (0, Decimal(0)))
            shipped[line.invoice_item_id] = (quantity + line.quantity, amount + line.line_amount)
    carried = {}
    for item in invoice.items:
        if item.presale_archived:
            continue
        if item.id in referenced:
            quantity, amount = shipped.get(item.id, (0, Decimal(0)))
            if quantity > item.quantity:
                raise ValueError("历史出库数量超过原产品数量，请先核对原单")
            item.presale_archived = 1
            item.presale_shipped_quantity, item.presale_shipped_amount = quantity, amount
        else:
            carried[item.id] = item
    return carried


# Identity, history and responsibility counters stay with the persisted line:
# the stock/production counters move only with their own ledgers (228/230),
# and an unflushed replacement still holds None for them.
KEEP_ON_REVISION = frozenset({"id", "invoice_id", "xiaoman_unique_id", "created_at", "updated_at", "presale_archived",
    "presale_shipped_quantity", "presale_shipped_amount",
    "stock_reserved_quantity", "production_pending_quantity", "stock_shipped_quantity"})


def apply_current(original, replacement):
    for column in replacement.__table__.columns:
        if column.name not in KEEP_ON_REVISION:
            setattr(original, column.name, getattr(replacement, column.name))


def set_current_fees(db, invoice, body):
    from app.invoice.presale_order_revision import config
    if config(invoice):
        invoice.presale_current_accessory=invoice.internal_accessory=Decimal(body.internal_accessory or 0)
        invoice.presale_current_handling=invoice.surcharge_amount=Decimal(body.surcharge_amount or 0)
        return
    quotes = db.scalars(select(ShipmentSettlement.quote).where(
        ShipmentSettlement.invoice_id == invoice.id, ShipmentSettlement.state == "shipped")
        .order_by(ShipmentSettlement.id).with_for_update()).all()
    invoice.presale_current_accessory = Decimal(body.internal_accessory or 0)
    invoice.presale_current_handling = Decimal(body.surcharge_amount or 0)
    invoice.internal_accessory = invoice.presale_current_accessory + sum(
        (Decimal(quote["packaging_amount"]) for quote in quotes), Decimal(0))
    invoice.surcharge_amount = invoice.presale_current_handling + sum(
        (Decimal(quote["handling_amount"]) for quote in quotes), Decimal(0))


def editor_amounts(invoice):
    goods = sum((Decimal(item.total_price or 0) for item in current_items(invoice)), Decimal(0))
    packaging = invoice.presale_current_accessory
    handling = invoice.presale_current_handling
    packaging = Decimal(invoice.internal_accessory or 0) if packaging is None else packaging
    handling = Decimal(invoice.surcharge_amount or 0) if handling is None else handling
    return {"ledger_total_amount": invoice.total_amount, "product_amount": goods,
        "internal_accessory": packaging, "surcharge_amount": handling,
        "total_amount": goods + packaging + handling}


def editor_document(invoice):
    """Export the same current batch shown by the editor, without ORM mutation."""
    if invoice.order_type != "presale":
        return invoice
    data = {column.name: getattr(invoice, column.name) for column in invoice.__table__.columns}
    return SimpleNamespace(**{**data, **editor_amounts(invoice), "items": current_items(invoice)})
