"""Warehouse picking uses the signed paper order without opening a QC session."""

from sqlalchemy import select

from app.catalog.models import CatalogProduct, CatalogSku
from app.lot_inventory import picks
from app.lot_inventory.models import LotBalance, LotPick, StockLot
from app.lot_inventory.stock import sku_details, warehouse_for
from app.shipping_inspection import local_outbound_service, qr_service


def resolve(db, body, *, write=False):
    if not body.qr[-8:].isascii():
        raise ValueError("出库单二维码无效，请重新扫码")
    valid, identity = qr_service.verify_qr_data(body.qr)
    if not valid:
        raise ValueError("请扫描出库单右上角的有效二维码")
    lookup = local_outbound_service.lock_for_edit if write else local_outbound_service.get
    outbound = lookup(db, identity)
    if outbound is None:
        raise ValueError("只支持方舟本地出库单，请核对单据来源")
    if outbound.payload.get("warehouse_id") != body.warehouse_id:
        raise ValueError("这张出库单不属于当前仓库，请核对仓库后重新扫码")
    if outbound.status not in picks.PICKABLE:
        raise ValueError("出库单已发货或取消，不能继续拣货")
    warehouse_for(db, body.warehouse_id, lock=write)
    return outbound


def _registrations(db, outbound, actor_id):
    statement = (select(LotPick.id.label("pick_id"), LotPick.invoice_item_id, LotPick.quantity, StockLot.batch_no)
                 .join(LotBalance, LotBalance.id == LotPick.lot_balance_id)
                 .join(StockLot, StockLot.id == LotBalance.lot_id)
                 .where(LotPick.outbound_id == outbound.id, LotPick.status == "picked",
                        LotPick.created_by == actor_id, LotPick.warehouse_id == outbound.payload["warehouse_id"],
                        LotPick.request_key.startswith(f"lot-pick:wh-{actor_id}:"))
                 .order_by(LotPick.id.desc()))
    return [dict(row) for row in db.execute(statement).mappings()]


def view(db, body, actor_id):
    outbound = resolve(db, body)
    lines = picks.lines(outbound)
    ids = {item.get("local_sku_id") for item in lines.values()}
    catalog = {sku.id: sku_details(sku, product) for sku, product in db.execute(
        select(CatalogSku, CatalogProduct).join(CatalogProduct, CatalogProduct.id == CatalogSku.product_id)
        .where(CatalogSku.id.in_(ids)))}
    if not lines or ids - catalog.keys():
        raise ValueError("出库单缺少产品规格关联，请核对订单明细")
    return {"outbound_no": outbound.outbound_no, "progress": picks.progress(db, outbound),
            "my_picks": _registrations(db, outbound, actor_id),
            "items": [{"invoice_item_id": key, **catalog[item["local_sku_id"]]} for key, item in lines.items()]}


def preview(db, body):
    return picks.preview(db, resolve(db, body), body.code, body.invoice_item_id)


def confirm(db, body, actor_id):
    outbound = resolve(db, body, write=True)
    return picks.confirm(db, outbound, body.pick, actor_id, f"wh-{actor_id}")


def undo(db, body, actor_id):
    outbound = resolve(db, body, write=True)
    return picks.undo_one(db, outbound, actor_id, f"wh-{actor_id}", body.pick_id)
