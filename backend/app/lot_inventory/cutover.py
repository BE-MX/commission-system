"""Atomic initialization and reconciliation of an existing warehouse balance."""

from collections import defaultdict
from datetime import date

from sqlalchemy import func, select

from app.catalog.models import CatalogSku
from app.commerce_transition.service import require_phase
from app.core.time import beijing_now
from app.inventory.models import StockBalance, StockDocument, StockReservation
from app.inventory.service import _bucket, _claim_document, _move, _validate_skus
from app.lot_inventory.codes import normalize_batch
from app.lot_inventory.models import LotBalance, LotMovement, LotPick, StockLot
from app.lot_inventory.stock import checked_place, item_for, lot_for, mutate, warehouse_for
from app.qr_inventory.idempotency import claim_qr_command
from app.qr_inventory.models import StockLabel, StockLabelBox, StockLabelPrintJob
from app.qr_inventory.schemas import PlaceCreate
from app.qr_inventory.service import create_place


def _totals(db, key, columns, conditions):
    aggregates = [func.coalesce(func.sum(column), 0) for column in columns]
    return {row[0]: tuple(row[1:]) for row in db.execute(
        select(key, *aggregates).where(*conditions).group_by(key))}


def reconcile(db, warehouse_id):
    balances = db.execute(select(StockBalance.sku_id, StockBalance.on_hand, StockBalance.frozen_manual,
                                 StockBalance.reserved).where(
        StockBalance.warehouse_id == warehouse_id, StockBalance.quality == "sellable")).all()
    lot_rows = db.execute(select(LotBalance, StockLot.sku_id).join(StockLot, StockLot.id == LotBalance.lot_id)
                          .where(LotBalance.warehouse_id == warehouse_id)).all()
    fact_totals = _totals(db, LotMovement.lot_balance_id,
        (LotMovement.on_hand_delta, LotMovement.frozen_delta, LotMovement.picked_delta),
        (LotMovement.lot_balance_id.in_(select(LotBalance.id).where(LotBalance.warehouse_id == warehouse_id)),))
    pick_totals = _totals(db, LotPick.lot_balance_id, (LotPick.quantity,),
                         (LotPick.warehouse_id == warehouse_id, LotPick.status == "picked"))
    reservations = _totals(db, StockReservation.sku_id, (StockReservation.reserved,),
                          (StockReservation.warehouse_id == warehouse_id,))
    lot_sums = defaultdict(lambda: [0, 0])
    issues = []
    for row, sku_id in lot_rows:
        lot_sums[sku_id][0] += row.on_hand
        lot_sums[sku_id][1] += row.frozen
        actual = (row.on_hand, row.frozen, row.picked)
        expected = fact_totals.get(row.id, (0, 0, 0))
        if actual != expected:
            issues.append({"check": "lot_movements", "lot_balance_id": row.id, "actual": actual, "expected": expected})
        expected_pick = pick_totals.get(row.id, (0,))[0]
        if row.picked != expected_pick:
            issues.append({"check": "lot_picks", "lot_balance_id": row.id, "actual": row.picked, "expected": expected_pick})
    existing = {sku_id: (on_hand, frozen, reserved) for sku_id, on_hand, frozen, reserved in balances}
    for sku_id in sorted(lot_sums.keys() | existing.keys() | reservations.keys()):
        on_hand, frozen, reserved = existing.get(sku_id, (0, 0, 0))
        totals = lot_sums[sku_id]
        for key, actual, expected in (("on_hand", on_hand, totals[0]), ("frozen", frozen, totals[1]),
                                      ("reserved", reserved, reservations.get(sku_id, (0,))[0])):
            if actual != expected:
                issues.append({"check": key, "sku_id": sku_id, "actual": actual, "expected": expected})
    return {"ok": not issues, "warehouse_id": warehouse_id, "issues": issues}


def _local_only(db):
    if require_phase(db, "local").phase != "local_only":
        raise ValueError("小满订单和库存切换到方舟后，才能启用批次仓")


def freeze_for_count(db, body):
    _local_only(db)
    warehouse = warehouse_for(db, body.warehouse_id, tracked=False)
    if warehouse.lot_activated:
        raise ValueError("仓库已启用批次，请使用普通盘点")
    if warehouse.lot_count_frozen == body.freeze:
        return {"warehouse_id": warehouse.id, "frozen": warehouse.lot_count_frozen, "version": warehouse.version}
    if warehouse.version != body.expected_version:
        raise ValueError("仓库设置已变化，请刷新后重试")
    warehouse.lot_count_frozen = body.freeze
    warehouse.version += 1
    db.flush()
    return {"warehouse_id": warehouse.id, "frozen": warehouse.lot_count_frozen, "version": warehouse.version}


def cutover(db, body, actor_id):
    counted = date.fromisoformat(body.counted_date)
    payload = body.model_dump(mode="json")
    with db.begin_nested():
        command, fresh = claim_qr_command(db, idempotency_key=f"lot:{body.request_key}", action="lot_cutover",
                                          payload=payload, actor_id=actor_id)
        if not fresh:
            if command.created_by != actor_id:
                raise ValueError("请求编号已被其他操作人使用")
            return command.response_snapshot
        _local_only(db)
        warehouse = warehouse_for(db, body.warehouse_id, tracked=False)
        if warehouse.version != body.expected_version:
            raise ValueError("仓库设置已变化，请刷新后重试")
        if not warehouse.lot_count_frozen:
            raise ValueError("请先暂停此仓出入库，再确认实盘并启用")
        previously_opened = db.scalar(select(StockDocument.id).where(
            StockDocument.source_type == "qr_lot_opening", StockDocument.source_id == str(warehouse.id),
        ).limit(1).with_for_update())
        if warehouse.lot_activated or previously_opened is not None or db.scalar(select(LotBalance.id).where(
            LotBalance.warehouse_id == warehouse.id).limit(1).with_for_update()):
            raise ValueError("此仓库已有批次库存，不能重复建立期初")
        old_jobs = db.scalars(select(StockLabelPrintJob).where(
            StockLabelPrintJob.warehouse_id == warehouse.id, StockLabelPrintJob.lot_id.is_(None),
            StockLabelPrintJob.status.in_(("generated", "printing")), StockLabelPrintJob.reason != "place",
        ).order_by(StockLabelPrintJob.id).with_for_update()).all()
        if any(job.status == "printing" for job in old_jobs):
            raise ValueError("旧标签正在打印，请等打印结果返回后再启用批次仓")
        if old_jobs and not body.void_queued_legacy_jobs:
            raise ValueError("请先处理旧货品标签，或勾选作废尚未开始的旧打印任务")
        for job in old_jobs:
            job.status = "cancelled"
            job.finished_at = beijing_now()
            job.last_error = "启用生产批次仓，旧货品标签任务已作废"
        if db.scalar(select(StockLabelBox.id).where(
            StockLabelBox.warehouse_id == warehouse.id, StockLabelBox.status == "pending_exit",
        ).limit(1).with_for_update()):
            raise ValueError("请先处理旧流程的待放行箱码")
        seen = set()
        rows = []
        for line in body.rows:
            batch = normalize_batch(line.batch_no or counted.strftime("OPEN-%y%m%d"))
            key = line.sku_id, batch
            if key in seen:
                raise ValueError("同一个产品批次只允许录入一行和一个仓位")
            seen.add(key)
            rows.append((line, batch))
        stock = dict(db.execute(select(StockBalance.sku_id, StockBalance.on_hand).where(
            StockBalance.warehouse_id == warehouse.id, StockBalance.quality == "sellable").with_for_update()).all())
        stock_ids = stock.keys()
        entered_ids = {line.sku_id for line, _ in rows}
        omitted = {sku_id for sku_id, amount in stock.items() if amount and sku_id not in entered_ids}
        if omitted:
            raise ValueError(f"还有 {len(omitted)} 个有库存的 SKU 未录入；盘点为零也请录入")
        _validate_skus(db, entered_ids)
        doc, _ = _claim_document(db, f"lot:{body.request_key}", payload, kind="opening", reason="仓库盘点建立批次期初",
                                 source_type="qr_lot_opening", source_id=str(warehouse.id), created_by=actor_id)
        counted_sums = defaultdict(int)
        for line, _ in rows:
            counted_sums[line.sku_id] += line.quantity
        buckets = {sku_id: _bucket(db, warehouse.id, sku_id, "sellable") for sku_id in sorted(stock_ids | entered_ids)}
        for sku_id, bucket in buckets.items():
            target = counted_sums[sku_id]
            if target < bucket.reserved + bucket.frozen_manual:
                code = db.get(CatalogSku, sku_id).code
                raise ValueError(f"SKU {code} 实盘 {target}，少于订单占用 {bucket.reserved} 和已冻结 {bucket.frozen_manual} 的合计")
        for line, batch in sorted(rows, key=lambda entry: entry[0].sku_id):
            sku, _, _ = item_for(db, warehouse.id, sku_id=line.sku_id, batch_no=batch)
            lot = lot_for(db, sku, batch, create=True)
            place = checked_place(db, warehouse.id, line.place_id)
            row = LotBalance(lot_id=lot.id, warehouse_id=warehouse.id, on_hand=0, frozen=0, picked=0, version=0)
            db.add(row)
            db.flush()
            mutate(db, doc, row, "opening", hand=line.quantity, place=place.id)
        for index, (sku_id, bucket) in enumerate(buckets.items(), 1):
            delta = counted_sums[sku_id] - bucket.on_hand
            if delta:
                _move(db, doc, index, bucket, delta, lot_managed=True)
        result = reconcile(db, warehouse.id)
        if not result["ok"]:
            raise ValueError("仓库批次、库存和订单占用对账不一致，期初未生效")
        if warehouse.staging_place_id is None:
            name = "收货暂存"
            warehouse.staging_place_id = db.scalar(select(StockLabel.id).where(
                StockLabel.warehouse_id == warehouse.id, StockLabel.kind == "place",
                StockLabel.status == "active", StockLabel.place_name == name).limit(1).with_for_update())
            if warehouse.staging_place_id is None:
                warehouse.staging_place_id = create_place(db, PlaceCreate(warehouse_id=warehouse.id, name=name),
                                                          actor_id=actor_id)["id"]
        # warehouse.qr_tracked = True  # Retired pilot flag is historical only.
        warehouse.lot_activated = True
        warehouse.lot_count_frozen = False
        warehouse.version += 1
        result["document_id"] = doc.id
        result["version"] = warehouse.version
        command.response_snapshot = result
        db.flush()
        return result
