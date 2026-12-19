"""Location labels and print history shared by the LOT station."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.inventory.models import Warehouse
from app.qr_inventory.codes import generate_code
from app.qr_inventory.models import StockLabel, StockLabelPrintJob
from app.qr_inventory.print_service import create_print_job, plain_label_item, print_job_dict
from app.qr_inventory.schemas import PlaceCreate


def _unique_place_code(db: Session) -> str:
    for _ in range(12):
        code = generate_code("P")
        exists = db.scalar(select(StockLabel.id).where(StockLabel.code == code))
        if exists is None:
            return code
    raise RuntimeError("生成唯一二维码失败，请重试")


def _lock_warehouse(db: Session, warehouse_id: int) -> Warehouse:
    wh = db.scalar(
        select(Warehouse)
        .where(Warehouse.id == warehouse_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if wh is None or not wh.active:
        raise ValueError("仓库不存在或已停用")
    return wh


def list_places(db: Session, warehouse_id: int | None = None) -> list[dict]:
    query = select(StockLabel).where(StockLabel.kind == "place", StockLabel.status == "active")
    if warehouse_id is not None:
        query = query.where(StockLabel.warehouse_id == warehouse_id)
    rows = db.scalars(query.order_by(StockLabel.warehouse_id, StockLabel.place_zone, StockLabel.place_name)).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "warehouse_id": r.warehouse_id,
            "name": r.place_name,
            "zone": r.place_zone,
            "created_at": r.created_at,
        }
        for r in rows
    ]


def create_place(db: Session, body: PlaceCreate, *, actor_id: int | None) -> dict:
    # Lock warehouse row to serialize active place name uniqueness check
    _lock_warehouse(db, body.warehouse_id)
    dup = db.scalar(
        select(StockLabel.id).where(
            StockLabel.kind == "place",
            StockLabel.warehouse_id == body.warehouse_id,
            StockLabel.place_name == body.name,
            StockLabel.status == "active",
        )
    )
    if dup is not None:
        raise ValueError(f"仓库内已存在同名库位：{body.name}")
    code = _unique_place_code(db)
    job = create_print_job(
        db,
        warehouse_id=body.warehouse_id,
        reason="place",
        items=[plain_label_item(code, f"库位 {body.name}", f"区域 {body.zone}" if body.zone else "")],
        printer_name=None,
        protocol="PDF",
        actor_id=actor_id,
        remark=f"创建库位 {body.name}",
    )
    row = StockLabel(
        code=code,
        kind="place",
        warehouse_id=body.warehouse_id,
        place_name=body.name,
        place_zone=body.zone,
        unit_qty=0,
        status="active",
        print_job_id=job.id,
        created_by=actor_id,
    )
    db.add(row)
    db.flush()
    return {
        "id": row.id,
        "code": row.code,
        "warehouse_id": row.warehouse_id,
        "name": row.place_name,
        "zone": row.place_zone,
        "print_job": print_job_dict(job),
    }


def list_print_jobs(db: Session, *, warehouse_id: int | None = None, limit: int = 50) -> list[dict]:
    query = select(StockLabelPrintJob)
    if warehouse_id is not None:
        query = query.where(StockLabelPrintJob.warehouse_id == warehouse_id)
    rows = db.scalars(query.order_by(StockLabelPrintJob.id.desc()).limit(limit)).all()
    return [print_job_dict(j) if j.protocol == "PDF" else
            {**print_job_dict(j), "status": "retired", "retryable": False} for j in rows]


# Retired label-based workflows. All stock operations use app.lot_inventory.
# def _sku_info_map(db: Session, sku_ids: set[int]) -> dict[int, dict]:
#     if not sku_ids:
#         return {}
#     rows = db.execute(
#         select(CatalogSku, CatalogProduct)
#         .join(CatalogProduct, CatalogProduct.id == CatalogSku.product_id)
#         .where(CatalogSku.id.in_(sku_ids))
#     ).all()
#     out: dict[int, dict] = {}
#     for sku, product in rows:
#         spec = " ".join(part for part in (sku.size, sku.color, sku.curl) if part).strip()
#         display = f"{product.display_name or product.name} {spec}".strip()
#         out[sku.id] = {
#             "sku_id": sku.id,
#             "sku_code": sku.code,
#             "product_id": product.id,
#             "product_name": product.display_name or product.name,
#             "model": product.model,
#             "size": sku.size,
#             "color": sku.color,
#             "display_name": display,
#             "unit": sku.unit,
#             "unit_label": "g" if sku.unit == "gram" else "件",
#             "is_lot": sku.unit == "gram",
#             "weight_grams": str(sku.weight_grams) if sku.weight_grams is not None else None,
#             "active": bool(sku.active and product.active),
#         }
#     return out


# def _place_name_map(db: Session, place_ids: set[int]) -> dict[int, dict]:
#     if not place_ids:
#         return {}
#     rows = db.scalars(select(StockLabel).where(StockLabel.id.in_(place_ids))).all()
#     return {r.id: {"id": r.id, "code": r.code, "name": r.place_name or r.code, "zone": r.place_zone} for r in rows}


# def _label_dict(label: StockLabel, sku_map: dict, place_map: dict, replaced_code: str | None = None) -> dict:
#     sku_meta = sku_map.get(label.sku_id) if label.sku_id else None
#     place_meta = place_map.get(label.place_id) if label.place_id else None
#     return {
#         "batch_no": label.batch_no,
#         "id": label.id,
#         "code": label.code,
#         "kind": label.kind,
#         "warehouse_id": label.warehouse_id,
#         "sku_id": label.sku_id,
#         "sku": sku_meta,
#         "place_id": label.place_id,
#         "place_name": label.place_name if label.kind == "place" else (place_meta["name"] if place_meta else None),
#         "place_code": label.code if label.kind == "place" else (place_meta["code"] if place_meta else None),
#         "place_zone": label.place_zone,
#         "unit_qty": label.unit_qty,
#         "status": label.status,
#         "replaced_by_id": label.replaced_by_id,
#         "replaced_by_code": replaced_code,
#         "print_job_id": label.print_job_id,
#         "created_at": label.created_at,
#         "updated_at": label.updated_at,
#     }


# def _require_legacy_labels(db, warehouse_id):
#     lock_policy(db)
#     warehouse = _lock_warehouse(db, warehouse_id)
#     if warehouse.lot_count_frozen:
#         raise ValueError("仓库正在做批次期初盘点，旧标签操作已暂停")
#     if warehouse.lot_activated:
#         raise ValueError("旧标签，请按实物换新标签，并在扫码仓使用批次码")


# def get_qr_status(db: Session) -> dict:
#     policy = db.get(PlatformPolicy, 1)
#     phase = policy.phase if policy else "legacy_only"
#     enabled = phase != "legacy_only"
#     warehouses = db.scalars(select(Warehouse).where(Warehouse.active.is_(True)).order_by(Warehouse.id)).all()
#     return {
#         "enabled": enabled,
#         "commerce_phase": phase,
#         "message": "扫码仓已就绪（方舟本地库存为唯一账）" if enabled else "当前仍处于小满旧路线（legacy_only），切换至方舟本地库存后将解锁过账写入",
#         "warehouses": [{"id": w.id, "code": w.code, "name": w.name, "qr_tracked": w.lot_activated} for w in warehouses],
#     }


# def list_sku_cards(db: Session, warehouse_id: int | None = None) -> list[dict]:
#     query = select(StockLabel).where(StockLabel.kind == "sku", StockLabel.status == "active")
#     if warehouse_id is not None:
#         query = query.where(StockLabel.warehouse_id == warehouse_id)
#     rows = db.scalars(query.order_by(StockLabel.id.desc())).all()
#     sku_map = _sku_info_map(db, {r.sku_id for r in rows if r.sku_id})
#     return [_label_dict(r, sku_map, {}) for r in rows]


# def _label_batch(db: Session, label: StockLabel) -> str:
#     """Batch number a replacement or split label inherits; labels from before batch numbers fall back
#     to their original print batch."""
#     if label.batch_no:
#         return label.batch_no
#     job = db.get(StockLabelPrintJob, label.print_job_id) if label.print_job_id else None
#     return inbound_batch_no(job) if job is not None else ""


# def _sku_card_item(code: str, sku_meta: dict) -> dict:
#     """Product card: same first three rows as goods labels, fourth row marks it as a card."""
#     item = product_label_item(code, sku_meta, 1)
#     return plain_label_item(code, item["lines"][0], item["lines"][1], item["lines"][2], f"产品卡 {sku_meta['sku_code']}")


# def create_or_get_sku_card(db: Session, body: SkuCardCreate, *, actor_id: int | None) -> dict:
#     _require_legacy_labels(db, body.warehouse_id)
#     sku_map = _sku_info_map(db, {body.sku_id})
#     sku_meta = sku_map.get(body.sku_id)
#     if not sku_meta or not sku_meta["active"]:
#         raise ValueError("SKU 不存在或已停用")
#     existing = db.scalar(
#         select(StockLabel).where(
#             StockLabel.kind == "sku",
#             StockLabel.warehouse_id == body.warehouse_id,
#             StockLabel.sku_id == body.sku_id,
#             StockLabel.status == "active",
#         )
#     )
#     if existing is not None:
#         # A repeated submission (e.g. the first response was lost) reuses the batch still waiting to print.
#         pending = pending_job_for_code(db, body.warehouse_id, "sku_card", existing.code)
#         if pending is not None:
#             return {**_label_dict(existing, sku_map, {}), "print_job": print_job_dict(pending, include_payload=True)}
#         job = create_print_job(
#             db,
#             warehouse_id=body.warehouse_id,
#             reason="sku_card",
#             items=[_sku_card_item(existing.code, sku_meta)],
#             printer_name=body.printer_name,
#             protocol=body.protocol,
#             actor_id=actor_id,
#             remark="打印产品卡",
#         )
#         return {**_label_dict(existing, sku_map, {}), "print_job": print_job_dict(job, include_payload=True)}

#     code = _unique_code(db, "S")
#     job = create_print_job(
#         db,
#         warehouse_id=body.warehouse_id,
#         reason="sku_card",
#         items=[_sku_card_item(code, sku_meta)],
#         printer_name=body.printer_name,
#         protocol=body.protocol,
#         actor_id=actor_id,
#         remark="新建产品卡",
#     )
#     row = StockLabel(
#         code=code,
#         kind="sku",
#         warehouse_id=body.warehouse_id,
#         sku_id=body.sku_id,
#         unit_qty=0,
#         status="active",
#         print_job_id=job.id,
#         created_by=actor_id,
#     )
#     db.add(row)
#     db.flush()
#     return {**_label_dict(row, sku_map, {}), "print_job": print_job_dict(job, include_payload=True)}


# def list_labels(
#     db: Session,
#     *,
#     warehouse_id: int | None = None,
#     kind: str | None = None,
#     status: str | None = None,
#     place_id: int | None = None,
#     sku_id: int | None = None,
#     limit: int = 100,
#     offset: int = 0,
# ) -> list[dict]:
#     query = select(StockLabel)
#     if warehouse_id is not None:
#         query = query.where(StockLabel.warehouse_id == warehouse_id)
#     if kind:
#         query = query.where(StockLabel.kind == kind)
#     if status:
#         query = query.where(StockLabel.status == status)
#     if place_id is not None:
#         query = query.where(StockLabel.place_id == place_id)
#     if sku_id is not None:
#         query = query.where(StockLabel.sku_id == sku_id)
#     rows = db.scalars(query.order_by(StockLabel.id.desc()).offset(offset).limit(limit)).all()
#     sku_map = _sku_info_map(db, {r.sku_id for r in rows if r.sku_id})
#     place_map = _place_name_map(db, {r.place_id for r in rows if r.place_id})
#     return [_label_dict(r, sku_map, place_map) for r in rows]


# def _resolve_order_code(db: Session, raw_code: str) -> dict:
#     """Resolve confirmed local order picking lines (aggregated by SKU, no draft/cancelled leak)."""
#     order_no = raw_code[2:].strip() if raw_code.upper().startswith("O-") else raw_code.strip()
#     invoice = db.scalar(
#         select(Invoice).where(
#             Invoice.invoice_no == order_no,
#             Invoice.transaction_mode == "local",
#             Invoice.commerce_status.in_(["confirmed", "partially_shipped"]),
#         )
#     )
#     if invoice is None:
#         raise ValueError(f"未找到待发货的本地确认订单 {order_no}")
#     items = db.scalars(
#         select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id).order_by(InvoiceItem.sort_order, InvoiceItem.id)
#     ).all()
#     sku_ids = {item.local_sku_id for item in items if item.local_sku_id}
#     sku_map = _sku_info_map(db, sku_ids)
#     need_by_sku: dict[int, int] = defaultdict(int)
#     for item in items:
#         if not item.local_sku_id or item.local_sku_id not in sku_map:
#             continue
#         need = max(0, int(item.quantity or 0) - int(item.stock_shipped_quantity or 0))
#         if need > 0:
#             need_by_sku[item.local_sku_id] += need

#     lines = [
#         {"sku_id": sku_id, "sku": sku_map[sku_id], "need": need}
#         for sku_id, need in need_by_sku.items()
#     ]
#     return {
#         "kind": "order",
#         "code": raw_code,
#         "order": {
#             "id": invoice.id,
#             "invoice_no": invoice.invoice_no,
#             "commerce_status": invoice.commerce_status,
#             "lines": lines,
#         },
#     }


# def resolve_code(db: Session, raw_code: str) -> dict:
#     """Resolve any QR code (U/L/S/P/D/O) for scanner auto-routing and universal lookup."""
#     text = (raw_code or "").strip().upper()
#     if text.startswith("O-") and len(text) > 2:
#         return _resolve_order_code(db, text)

#     prefix, code = parse_and_validate_code(text)
#     if prefix == "D":
#         box = db.scalar(select(StockLabelBox).where(StockLabelBox.code == code))
#         if box is None:
#             raise ValueError("箱码不存在，请核对出库单")
#         return {
#             "kind": "box",
#             "code": box.code,
#             "box": {
#                 "id": box.id,
#                 "code": box.code,
#                 "warehouse_id": box.warehouse_id,
#                 "document_id": box.document_id,
#                 "order_ref": box.order_ref,
#                 "item_count": box.item_count,
#                 "status": box.status,
#                 "verified_at": box.verified_at,
#                 "created_at": box.created_at,
#             },
#         }

#     label = db.scalar(select(StockLabel).where(StockLabel.code == code))
#     if label is None:
#         raise ValueError("码不存在，请检查是否扫错或联系库管")

#     replaced_code = None
#     if label.replaced_by_id:
#         replaced_code = db.scalar(select(StockLabel.code).where(StockLabel.id == label.replaced_by_id))

#     sku_map = _sku_info_map(db, {label.sku_id} if label.sku_id else set())
#     place_map = _place_name_map(db, {label.place_id} if label.place_id else set())

#     recent = db.scalars(
#         select(StockLabelMovement)
#         .where(StockLabelMovement.label_id == label.id)
#         .order_by(StockLabelMovement.id.desc())
#         .limit(5)
#     ).all()
#     mv_place_ids = {m.place_from_id for m in recent if m.place_from_id} | {m.place_to_id for m in recent if m.place_to_id}
#     mv_places = _place_name_map(db, mv_place_ids)

#     return {
#         "kind": label.kind,
#         "code": label.code,
#         "label": _label_dict(label, sku_map, place_map, replaced_code=replaced_code),
#         "movements": [
#             {
#                 "id": m.id,
#                 "action": m.action,
#                 "delta": m.delta,
#                 "place_from": mv_places[m.place_from_id]["name"] if m.place_from_id in mv_places else None,
#                 "place_to": mv_places[m.place_to_id]["name"] if m.place_to_id in mv_places else None,
#                 "document_id": m.document_id,
#                 "remark": m.remark,
#                 "created_at": m.created_at,
#             }
#             for m in recent
#         ],
#     }


# def inbound_print(db: Session, body: InboundPrintRequest, *, actor_id: int | None) -> dict:
#     """Print labels for inbound goods (status=printed, stock NOT increased until confirm)."""
#     _require_legacy_labels(db, body.warehouse_id)
#     sku_map = _sku_info_map(db, {body.sku_id})
#     sku_meta = sku_map.get(body.sku_id)
#     if not sku_meta or not sku_meta["active"]:
#         raise ValueError("SKU 不存在或已停用")

#     is_lot = sku_meta["is_lot"]
#     if not is_lot and body.quantity > 500:
#         raise ValueError("单次单件打标最多 500 张，请分批打印")

#     label_specs: list[tuple[str, int]] = []
#     if is_lot:
#         label_specs.append((_unique_code(db, "L"), body.quantity))
#     else:
#         for _ in range(body.quantity):
#             label_specs.append((_unique_code(db, "U"), 1))

#     print_items = [product_label_item(code, sku_meta, qty) for code, qty in label_specs]
#     job = create_print_job(
#         db,
#         warehouse_id=body.warehouse_id,
#         reason="inbound",
#         items=print_items,
#         printer_name=body.printer_name,
#         protocol=body.protocol,
#         actor_id=actor_id,
#         remark=body.remark or f"入库打标 {sku_meta['sku_code']}",
#     )

#     created_labels: list[StockLabel] = []
#     for code, qty in label_specs:
#         lbl = StockLabel(
#             code=code,
#             kind="lot" if is_lot else "unit",
#             warehouse_id=body.warehouse_id,
#             sku_id=body.sku_id,
#             unit_qty=qty,
#             status="printed",
#             print_job_id=job.id,
#             batch_no=inbound_batch_no(job),
#             created_by=actor_id,
#         )
#         db.add(lbl)
#         created_labels.append(lbl)
#     db.flush()

#     for lbl in created_labels:
#         db.add(
#             StockLabelMovement(
#                 label_id=lbl.id,
#                 action="print",
#                 delta=0,
#                 remark=f"入库打标（待上架，{lbl.unit_qty}{sku_meta['unit_label']}）",
#                 created_by=actor_id,
#             )
#         )
#     db.flush()

#     return {
#         "print_job": print_job_dict(job, include_payload=True),
#         "labels": [_label_dict(lbl, sku_map, {}) for lbl in created_labels],
#     }


# def inbound_confirm(db: Session, body: InboundConfirmRequest, *, actor_id: int | None) -> dict:
#     """Confirm labeled inbound items onto a shelf place and post receipt atomically & idempotently."""
#     _require_legacy_labels(db, body.warehouse_id)
#     _, place_code = parse_and_validate_code(body.place_code)
#     normalized_codes = sorted(parse_and_validate_code(c)[1] for c in body.label_codes)
#     if len(set(normalized_codes)) != len(normalized_codes):
#         raise ValueError("待上架列表包含重复标签")

#     cmd, fresh = claim_qr_command(
#         db,
#         idempotency_key=body.idempotency_key,
#         action="inbound_confirm",
#         payload={"warehouse_id": body.warehouse_id, "place_code": place_code, "label_codes": normalized_codes},
#         actor_id=actor_id,
#     )
#     if not fresh:
#         return cmd.response_snapshot

#     place = db.scalar(
#         select(StockLabel).where(
#             StockLabel.code == place_code,
#             StockLabel.kind == "place",
#             StockLabel.status == "active",
#         )
#     )
#     if place is None:
#         raise ValueError("库位码不存在或已停用")
#     if place.warehouse_id != body.warehouse_id:
#         raise ValueError("库位与所选仓库不匹配")

#     ids = db.scalars(select(StockLabel.id).where(StockLabel.code.in_(normalized_codes))).all()
#     if len(ids) != len(normalized_codes):
#         raise ValueError("部分待上架标签不存在，请刷新后重试")

#     labels = db.scalars(
#         select(StockLabel)
#         .where(StockLabel.id.in_(sorted(ids)))
#         .order_by(StockLabel.id)
#         .with_for_update()
#         .execution_options(populate_existing=True)
#     ).all()

#     by_sku: dict[int, int] = defaultdict(int)
#     for lbl in labels:
#         if lbl.kind not in {"unit", "lot"}:
#             raise ValueError(f"{lbl.code} 不是货品标签")
#         if lbl.warehouse_id != body.warehouse_id:
#             raise ValueError(f"{lbl.code} 不属于当前仓库")
#         if lbl.status != "printed":
#             raise ValueError(f"{lbl.code} 当前状态为 {lbl.status}，不能重复上架")
#         by_sku[lbl.sku_id] += lbl.unit_qty

#     doc = post_document(
#         db,
#         DocumentCreate(
#             idempotency_key=f"qrdoc:{body.idempotency_key}",
#             kind="receipt",
#             reason=body.remark or f"扫码入库上架至 {place.place_name}",
#             source_type="qr_inbound",
#             source_id=place.code,
#             lines=[
#                 MovementLine(warehouse_id=body.warehouse_id, sku_id=sku_id, quantity=qty)
#                 for sku_id, qty in sorted(by_sku.items())
#             ],
#         ),
#         actor_id=actor_id,
#     )

#     now = beijing_now()
#     for lbl in labels:
#         lbl.status = "in_stock"
#         lbl.place_id = place.id
#         lbl.updated_at = now
#         db.add(
#             StockLabelMovement(
#                 label_id=lbl.id,
#                 document_id=doc.id,
#                 action="inbound",
#                 delta=lbl.unit_qty,
#                 place_to_id=place.id,
#                 remark=f"上架至 {place.place_name}",
#                 created_by=actor_id,
#             )
#         )
#     db.flush()

#     result = {
#         "document_id": doc.id,
#         "place": {"id": place.id, "code": place.code, "name": place.place_name},
#         "confirmed_count": len(labels),
#         "totals_by_sku": {str(k): v for k, v in sorted(by_sku.items())},
#     }
#     return save_qr_command_result(db, cmd, result)


# def _post_outbound_with_optional_order(
#     db: Session,
#     *,
#     warehouse_id: int,
#     by_sku: dict[int, int],
#     order_ref: str | None,
#     idempotency_key: str,
#     reason: str,
#     actor_id: int | None,
# ) -> StockDocument:
#     """Post outbound deduction and reconcile local InvoiceItem reservations/shipped_qty if order_ref matches."""
#     from app.commerce_transition.service import require_phase, require_resource_scope

#     require_phase(db, "local")
#     for sku_id in sorted(by_sku.keys()):
#         require_resource_scope(db, "local", "sku", str(sku_id), str(warehouse_id))

#     # Lock matching local order & items FIRST (consistent lock order: invoice -> command -> warehouse -> catalog -> balance)
#     invoice = None
#     inv_items: list[InvoiceItem] = []
#     if order_ref:
#         invoice = db.scalar(
#             select(Invoice)
#             .where(
#                 Invoice.invoice_no == order_ref.strip(),
#                 Invoice.transaction_mode == "local",
#                 Invoice.commerce_status.in_(["confirmed", "partially_shipped"]),
#             )
#             .with_for_update()
#             .execution_options(populate_existing=True)
#         )
#         if invoice is not None:
#             inv_items = list(
#                 db.scalars(
#                     select(InvoiceItem)
#                     .where(InvoiceItem.invoice_id == invoice.id)
#                     .order_by(InvoiceItem.id)
#                     .with_for_update()
#                     .execution_options(populate_existing=True)
#                 ).all()
#             )

#     doc_payload = {
#         "warehouse_id": warehouse_id,
#         "order_ref": order_ref,
#         "totals": {str(k): v for k, v in sorted(by_sku.items())},
#     }
#     doc, fresh = _claim_document(
#         db,
#         f"qrdoc:{idempotency_key}",
#         doc_payload,
#         kind="outbound",
#         reason=reason,
#         source_type="qr_outbound",
#         source_id=order_ref,
#         created_by=actor_id,
#     )
#     if not fresh:
#         return doc

#     _lock_warehouses(db, [warehouse_id])
#     _validate_skus(db, list(by_sku.keys()))

#     line_no = 0
#     for sku_id, qty in sorted(by_sku.items()):
#         bucket = _bucket(db, warehouse_id, sku_id, "sellable", create=False)
#         reserved_release = 0
#         remaining_for_order = qty

#         # Consume order-level reservations and increment stock_shipped_quantity on matching invoice items
#         if invoice is not None:
#             matching_items = [it for it in inv_items if it.local_sku_id == sku_id]
#             for it in matching_items:
#                 if remaining_for_order <= 0:
#                     break
#                 res_row = db.scalar(
#                     select(StockReservation)
#                     .where(
#                         StockReservation.invoice_item_id == it.id,
#                         StockReservation.warehouse_id == warehouse_id,
#                     )
#                     .with_for_update()
#                     .execution_options(populate_existing=True)
#                 )
#                 unshipped_cap = max(0, int(it.quantity or 0) - int(it.stock_shipped_quantity or 0))
#                 take = min(remaining_for_order, unshipped_cap)
#                 if take <= 0:
#                     continue
#                 if res_row is not None and res_row.reserved > 0:
#                     rel = min(take, res_row.reserved)
#                     res_row.reserved -= rel
#                     res_row.shipped += rel
#                     it.stock_reserved_quantity = max(0, int(it.stock_reserved_quantity or 0) - rel)
#                     reserved_release += rel
#                 it.stock_shipped_quantity = int(it.stock_shipped_quantity or 0) + take
#                 remaining_for_order -= take

#         line_no += 1
#         _move(db, doc, line_no, bucket, -qty, -reserved_release)

#     db.flush()
#     return doc


# def outbound_commit(db: Session, body: OutboundCommitRequest, *, actor_id: int | None) -> dict:
#     """Commit scanned outbound items with full idempotency, row locks, order sync, and D- box code."""
#     _require_legacy_labels(db, body.warehouse_id)
#     qty_by_code: dict[str, int] = {}
#     for item in body.items:
#         _, code = parse_and_validate_code(item.code)
#         qty_by_code[code] = item.quantity

#     cmd, fresh = claim_qr_command(
#         db,
#         idempotency_key=body.idempotency_key,
#         action="outbound",
#         payload={
#             "warehouse_id": body.warehouse_id,
#             "order_ref": body.order_ref,
#             "items": sorted([c, q] for c, q in qty_by_code.items()),
#         },
#         actor_id=actor_id,
#     )
#     if not fresh:
#         return cmd.response_snapshot

#     id_rows = db.execute(
#         select(StockLabel.id, StockLabel.code).where(StockLabel.code.in_(list(qty_by_code.keys())))
#     ).all()
#     if len(id_rows) != len(qty_by_code):
#         found = {c for _, c in id_rows}
#         missing = sorted(set(qty_by_code.keys()) - found)
#         raise ValueError(f"标签不存在：{', '.join(missing[:3])}")

#     labels = db.scalars(
#         select(StockLabel)
#         .where(StockLabel.id.in_(sorted(i for i, _ in id_rows)))
#         .order_by(StockLabel.id)
#         .with_for_update()
#         .execution_options(populate_existing=True)
#     ).all()

#     by_sku: dict[int, int] = defaultdict(int)
#     for lbl in labels:
#         req_qty = qty_by_code[lbl.code]
#         if lbl.kind not in {"unit", "lot"}:
#             raise ValueError(f"{lbl.code} 不是可出库货品标签")
#         if lbl.warehouse_id != body.warehouse_id:
#             raise ValueError(f"{lbl.code} 不属于当前出库仓库")
#         if lbl.status == "replaced":
#             raise ValueError(f"{lbl.code} 已补打换码作废，请扫新标签")
#         if lbl.status == "shipped":
#             raise ValueError(f"{lbl.code} 已出库，不可重复出库")
#         if lbl.status != "in_stock":
#             raise ValueError(f"{lbl.code} 当前状态为 {lbl.status}，不可出库")
#         if lbl.kind == "unit":
#             if req_qty != 1:
#                 raise ValueError(f"单件码 {lbl.code} 出库数量固定为 1 件")
#         else:
#             if req_qty > lbl.unit_qty:
#                 raise ValueError(f"批次码 {lbl.code} 剩余 {lbl.unit_qty}g，不足出库 {req_qty}g")
#         by_sku[lbl.sku_id] += req_qty

#     doc = _post_outbound_with_optional_order(
#         db,
#         warehouse_id=body.warehouse_id,
#         by_sku=by_sku,
#         order_ref=body.order_ref,
#         idempotency_key=body.idempotency_key,
#         reason=body.remark or (f"扫码出库（订单 {body.order_ref}）" if body.order_ref else "扫码出库"),
#         actor_id=actor_id,
#     )

#     box_code = _unique_code(db, "D", box=True)
#     box = StockLabelBox(
#         code=box_code,
#         warehouse_id=body.warehouse_id,
#         document_id=doc.id,
#         order_ref=body.order_ref,
#         item_count=len(labels),
#         status="pending_exit",
#         created_by=actor_id,
#     )
#     db.add(box)
#     db.flush()

#     now = beijing_now()
#     for lbl in labels:
#         req_qty = qty_by_code[lbl.code]
#         prev_place = lbl.place_id
#         if lbl.kind == "unit":
#             lbl.status = "shipped"
#             lbl.unit_qty = 0
#             lbl.place_id = None
#         else:
#             lbl.unit_qty -= req_qty
#             if lbl.unit_qty == 0:
#                 lbl.status = "consumed"
#                 lbl.place_id = None
#         lbl.updated_at = now
#         db.add(
#             StockLabelMovement(
#                 label_id=lbl.id,
#                 document_id=doc.id,
#                 box_id=box.id,
#                 action="outbound",
#                 delta=-req_qty,
#                 place_from_id=prev_place,
#                 remark=f"出库箱码 {box_code}" + (f" · {body.order_ref}" if body.order_ref else ""),
#                 created_by=actor_id,
#             )
#         )
#     db.flush()

#     result = {
#         "document_id": doc.id,
#         "box": {
#             "id": box.id,
#             "code": box.code,
#             "status": box.status,
#             "order_ref": box.order_ref,
#             "item_count": box.item_count,
#         },
#         "totals_by_sku": {str(k): v for k, v in sorted(by_sku.items())},
#     }
#     return save_qr_command_result(db, cmd, result)


# def transfer_commit(db: Session, body: TransferCommitRequest, *, actor_id: int | None) -> dict:
#     """Idempotently transfer labels to target place; auto-detects source place; splits partial lots."""
#     lock_policy(db)
#     _, target_code = parse_and_validate_code(body.target_place_code)
#     req_map: dict[str, int | None] = {}
#     for item in body.items:
#         _, code = parse_and_validate_code(item.code)
#         if code in req_map:
#             raise ValueError(f"调库清单包含重复标签：{code}")
#         req_map[code] = item.quantity

#     cmd, fresh = claim_qr_command(
#         db,
#         idempotency_key=body.idempotency_key,
#         action="transfer",
#         payload={
#             "target_place_code": target_code,
#             "items": sorted([c, q] for c, q in req_map.items()),
#         },
#         actor_id=actor_id,
#     )
#     if not fresh:
#         return cmd.response_snapshot

#     target = db.scalar(
#         select(StockLabel).where(
#             StockLabel.code == target_code,
#             StockLabel.kind == "place",
#             StockLabel.status == "active",
#         )
#     )
#     if target is None:
#         raise ValueError("目标库位码不存在或已停用")

#     id_rows = db.execute(select(StockLabel.id, StockLabel.code).where(StockLabel.code.in_(list(req_map.keys())))).all()
#     if len(id_rows) != len(req_map):
#         raise ValueError("部分调库标签不存在")

#     labels = db.scalars(
#         select(StockLabel)
#         .where(StockLabel.id.in_(sorted(i for i, _ in id_rows)))
#         .order_by(StockLabel.id)
#         .with_for_update()
#         .execution_options(populate_existing=True)
#     ).all()

#     for warehouse_id in sorted({target.warehouse_id, *(row.warehouse_id for row in labels)}):
#         _require_legacy_labels(db, warehouse_id)
#     sku_map = _sku_info_map(db, {lbl.sku_id for lbl in labels if lbl.sku_id})
#     inter_wh_lines: dict[tuple[int, int], int] = defaultdict(int)
#     for lbl in labels:
#         if lbl.kind not in {"unit", "lot"} or lbl.status != "in_stock":
#             raise ValueError(f"{lbl.code} 当前不可调库（状态：{lbl.status}）")
#         if lbl.place_id == target.id:
#             raise ValueError(f"{lbl.code} 已在目标库位 {target.place_name}")
#         move_qty = req_map[lbl.code] or lbl.unit_qty
#         if lbl.kind == "unit" and move_qty != 1:
#             raise ValueError(f"单件码 {lbl.code} 只能整件调库")
#         if lbl.kind == "lot" and move_qty > lbl.unit_qty:
#             raise ValueError(f"批次码 {lbl.code} 仅剩 {lbl.unit_qty}g，不能移出 {move_qty}g")
#         if lbl.warehouse_id != target.warehouse_id:
#             inter_wh_lines[(lbl.warehouse_id, lbl.sku_id)] += move_qty

#     doc_id = None
#     if inter_wh_lines:
#         doc = post_document(
#             db,
#             DocumentCreate(
#                 idempotency_key=f"qrdoc:{body.idempotency_key}",
#                 kind="transfer",
#                 reason=body.remark or f"扫码跨仓调库至 {target.place_name}",
#                 source_type="qr_transfer",
#                 source_id=target.code,
#                 lines=[
#                     MovementLine(
#                         warehouse_id=src_wh,
#                         destination_warehouse_id=target.warehouse_id,
#                         sku_id=sku_id,
#                         quantity=qty,
#                     )
#                     for (src_wh, sku_id), qty in sorted(inter_wh_lines.items())
#                 ],
#             ),
#             actor_id=actor_id,
#         )
#         doc_id = doc.id

#     now = beijing_now()
#     split_labels: list[StockLabel] = []
#     split_print_items: list[dict] = []
#     for lbl in labels:
#         prev_place = lbl.place_id
#         move_qty = req_map[lbl.code] or lbl.unit_qty
#         if lbl.kind == "lot" and move_qty < lbl.unit_qty:
#             lbl.unit_qty -= move_qty
#             lbl.updated_at = now
#             new_code = _unique_code(db, "L")
#             new_lbl = StockLabel(
#                 code=new_code,
#                 kind="lot",
#                 warehouse_id=target.warehouse_id,
#                 sku_id=lbl.sku_id,
#                 place_id=target.id,
#                 unit_qty=move_qty,
#                 status="in_stock",
#                 batch_no=_label_batch(db, lbl),
#                 created_by=actor_id,
#             )
#             db.add(new_lbl)
#             db.flush()
#             split_labels.append(new_lbl)
#             sku_meta = sku_map.get(lbl.sku_id, {})
#             split_print_items.append(product_label_item(new_code, sku_meta, move_qty, new_lbl.batch_no))
#             db.add(
#                 StockLabelMovement(
#                     label_id=lbl.id,
#                     document_id=doc_id,
#                     action="transfer",
#                     delta=-move_qty,
#                     place_from_id=prev_place,
#                     place_to_id=target.id,
#                     remark=f"部分调出 {move_qty}g，拆出新批次码 {new_code}",
#                     created_by=actor_id,
#                 )
#             )
#             db.add(
#                 StockLabelMovement(
#                     label_id=new_lbl.id,
#                     document_id=doc_id,
#                     action="transfer",
#                     delta=move_qty,
#                     place_from_id=prev_place,
#                     place_to_id=target.id,
#                     remark=f"由 {lbl.code} 拆批调入 {target.place_name}",
#                     created_by=actor_id,
#                 )
#             )
#         else:
#             lbl.place_id = target.id
#             lbl.warehouse_id = target.warehouse_id
#             lbl.updated_at = now
#             db.add(
#                 StockLabelMovement(
#                     label_id=lbl.id,
#                     document_id=doc_id,
#                     action="transfer",
#                     delta=0,
#                     place_from_id=prev_place,
#                     place_to_id=target.id,
#                     remark=f"调库至 {target.place_name}",
#                     created_by=actor_id,
#                 )
#             )

#     split_job = None
#     if split_print_items:
#         split_job = create_print_job(
#             db,
#             warehouse_id=target.warehouse_id,
#             reason="inbound",
#             items=split_print_items,
#             printer_name=body.printer_name,
#             protocol=body.protocol,
#             actor_id=actor_id,
#             remark="调库拆批新批次标签",
#         )
#         for nl in split_labels:
#             nl.print_job_id = split_job.id
#     db.flush()

#     result = {
#         "document_id": doc_id,
#         "target_place": {"id": target.id, "code": target.code, "name": target.place_name},
#         "moved_count": len(labels),
#         "split_codes": [x.code for x in split_labels],
#         "print_job": print_job_dict(split_job, include_payload=True) if split_job else None,
#     }
#     return save_qr_command_result(db, cmd, result)


# def reprint_replace(db: Session, body: ReprintRequest, *, actor_id: int | None) -> dict:
#     """Reprint = replace code. Old label becomes replaced; new code inherits identity and prints."""
#     lock_policy(db)
#     _, old_code = parse_and_validate_code(body.old_code)
#     old = db.scalar(
#         select(StockLabel)
#         .where(StockLabel.code == old_code)
#         .with_for_update()
#         .execution_options(populate_existing=True)
#     )
#     if old is None:
#         raise ValueError("旧标签不存在")
#     _require_legacy_labels(db, old.warehouse_id)
#     if old.kind not in {"unit", "lot"}:
#         raise ValueError("仅货品单件码或批次码支持补打换码")
#     if old.status not in {"in_stock", "printed"}:
#         raise ValueError(f"该标签状态为 {old.status}，不允许补打换码")

#     prefix = "L" if old.kind == "lot" else "U"
#     new_code = _unique_code(db, prefix)
#     sku_map = _sku_info_map(db, {old.sku_id} if old.sku_id else set())
#     sku_meta = sku_map.get(old.sku_id, {})

#     job = create_print_job(
#         db,
#         warehouse_id=old.warehouse_id,
#         reason="reprint",
#         items=[product_label_item(new_code, sku_meta, old.unit_qty, _label_batch(db, old))],
#         printer_name=body.printer_name,
#         protocol=body.protocol,
#         actor_id=actor_id,
#         remark=f"补打换码：{old.code} → {new_code}（{body.reason}）",
#     )

#     new_lbl = StockLabel(
#         code=new_code,
#         kind=old.kind,
#         warehouse_id=old.warehouse_id,
#         sku_id=old.sku_id,
#         place_id=old.place_id,
#         unit_qty=old.unit_qty,
#         status=old.status,
#         print_job_id=job.id,
#         batch_no=_label_batch(db, old),
#         created_by=actor_id,
#     )
#     db.add(new_lbl)
#     db.flush()

#     now = beijing_now()
#     old.status = "replaced"
#     old.replaced_by_id = new_lbl.id
#     old.updated_at = now

#     db.add(
#         StockLabelMovement(
#             label_id=old.id,
#             action="reprint",
#             delta=0,
#             place_from_id=old.place_id,
#             remark=f"已作废，由新码 {new_code} 替换（原因：{body.reason}）",
#             created_by=actor_id,
#         )
#     )
#     db.add(
#         StockLabelMovement(
#             label_id=new_lbl.id,
#             action="reprint",
#             delta=0,
#             place_to_id=new_lbl.place_id,
#             remark=f"替换旧码 {old.code}（原因：{body.reason}）",
#             created_by=actor_id,
#         )
#     )
#     db.flush()

#     place_map = _place_name_map(db, {new_lbl.place_id} if new_lbl.place_id else set())
#     return {
#         "old_code": old.code,
#         "new_label": _label_dict(new_lbl, sku_map, place_map),
#         "print_job": print_job_dict(job, include_payload=True),
#     }


# def gate_verify(db: Session, raw_code: str, *, actor_id: int | None) -> dict:
#     """Verify outbound box code (D-) or spot-check a single shipped label belonging to a pending_exit box."""
#     prefix, code = parse_and_validate_code(raw_code)
#     if prefix == "D":
#         box = db.scalar(
#             select(StockLabelBox)
#             .where(StockLabelBox.code == code)
#             .with_for_update()
#             .execution_options(populate_existing=True)
#         )
#         if box is None:
#             return {"passed": False, "code": code, "title": "拦截 · 箱码不存在", "detail": "未找到对应出库单，请联系拣货员"}
#         if box.status == "exited":
#             return {"passed": False, "code": code, "title": "拦截 · 箱码已放行过", "detail": f"该箱已于 {box.verified_at} 放行，防止重复出门"}
#         if box.status != "pending_exit":
#             return {"passed": False, "code": code, "title": "拦截 · 出库单状态异常", "detail": f"当前状态：{box.status}，请联系拣货员"}

#         box.status = "exited"
#         box.verified_by = actor_id
#         box.verified_at = beijing_now()
#         db.flush()
#         return {
#             "passed": True,
#             "code": box.code,
#             "title": f"放行 · 出库单 #{box.document_id}",
#             "detail": f"共 {box.item_count} 项已核验放行" + (f" · 订单 {box.order_ref}" if box.order_ref else ""),
#             "box": {
#                 "id": box.id,
#                 "code": box.code,
#                 "document_id": box.document_id,
#                 "order_ref": box.order_ref,
#                 "status": box.status,
#                 "verified_at": box.verified_at,
#             },
#         }

#     # Spot check a single label at the door: MUST be shipped/consumed and tied to a pending_exit box
#     label = db.scalar(select(StockLabel).where(StockLabel.code == code))
#     if label is None:
#         return {"passed": False, "code": code, "title": "拦截 · 标签不存在", "detail": "系统无此标签记录，禁止出门"}
#     if label.status not in {"shipped", "consumed"}:
#         return {"passed": False, "code": code, "title": "拦截 · 货品仍在库或状态异常", "detail": f"当前状态「{label.status}」（余量 {label.unit_qty}），禁止直接带出"}
#     mv = db.scalar(
#         select(StockLabelMovement)
#         .where(StockLabelMovement.label_id == label.id, StockLabelMovement.action == "outbound", StockLabelMovement.box_id.isnot(None))
#         .order_by(StockLabelMovement.id.desc())
#     )
#     if mv is None:
#         return {"passed": False, "code": code, "title": "拦截 · 无出库箱码记录", "detail": "请联系拣货员核对"}
#     box = db.get(StockLabelBox, mv.box_id)
#     if box and box.status == "pending_exit":
#         return {
#             "passed": True,
#             "code": code,
#             "title": f"抽检通过 · 属于待出门箱码 {box.code}",
#             "detail": f"出库单 #{box.document_id}（待出门，放行请扫箱码 {box.code}）",
#         }
#     return {"passed": False, "code": code, "title": "拦截 · 所属箱码非待出门状态", "detail": f"箱码状态：{box.status if box else '未知'}，请联系拣货员核对"}


# def check_invariants(db: Session, warehouse_id: int) -> dict:
#     """Verify Section 4.5 invariants: in-stock label sums equal ark_stock_balances.on_hand."""
#     label_rows = db.execute(
#         select(StockLabel.sku_id, func.sum(StockLabel.unit_qty))
#         .where(
#             StockLabel.warehouse_id == warehouse_id,
#             StockLabel.kind.in_(["unit", "lot"]),
#             StockLabel.status == "in_stock",
#         )
#         .group_by(StockLabel.sku_id)
#     ).all()
#     label_totals = {sku_id: int(total or 0) for sku_id, total in label_rows}

#     bal_rows = db.execute(
#         select(StockBalance.sku_id, StockBalance.on_hand).where(
#             StockBalance.warehouse_id == warehouse_id,
#             StockBalance.quality == "sellable",
#         )
#     ).all()
#     balance_totals = {sku_id: int(on_hand or 0) for sku_id, on_hand in bal_rows}

#     all_skus = sorted(set(label_totals.keys()) | set(balance_totals.keys()))
#     mismatches = []
#     for sku_id in all_skus:
#         l_qty = label_totals.get(sku_id, 0)
#         b_qty = balance_totals.get(sku_id, 0)
#         if l_qty != b_qty:
#             mismatches.append({"sku_id": sku_id, "label_on_hand": l_qty, "ledger_on_hand": b_qty})
#     return {"ok": len(mismatches) == 0, "warehouse_id": warehouse_id, "mismatches": mismatches}
