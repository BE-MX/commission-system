# Retired. Physical counts and warehouse opening now use LOT balances.
# """Blind count, variance approval, and T0 opening inventory workflows for QR inventory."""

# from collections import defaultdict

# from sqlalchemy import select
# from sqlalchemy.orm import Session

# from app.core.time import beijing_now
# from app.commerce_transition.service import lock_policy
# from app.inventory.schemas import DocumentCreate, MovementLine
# from app.inventory.service import post_document
# from app.qr_inventory.codes import parse_and_validate_code
# from app.qr_inventory.idempotency import claim_qr_command, save_qr_command_result
# from app.qr_inventory.models import StockLabel, StockLabelCount, StockLabelMovement
# from app.qr_inventory.print_service import create_print_job, inbound_batch_no, print_job_dict, product_label_item
# from app.qr_inventory.schemas import CountDecisionRequest, CountSubmitRequest, OpeningCommitRequest
# from app.qr_inventory.service import _require_legacy_labels, _place_name_map, _sku_info_map, _unique_code

# MAX_OPENING_LABELS_PER_REQUEST = 2000


# def submit_blind_count(db: Session, body: CountSubmitRequest, *, actor_id: int | None) -> dict:
#     """Compare scanned labels at a place against expected in_stock labels without revealing book qty beforehand."""
#     _, place_code = parse_and_validate_code(body.place_code)
#     place = db.scalar(
#         select(StockLabel).where(
#             StockLabel.code == place_code,
#             StockLabel.kind == "place",
#             StockLabel.status == "active",
#         )
#     )
#     if place is None:
#         raise ValueError("盘点库位码不存在或已停用")

#     _require_legacy_labels(db, place.warehouse_id)
#     scanned_map: dict[str, int] = {}
#     for item in body.items:
#         _, code = parse_and_validate_code(item.code)
#         if code in scanned_map:
#             raise ValueError(f"盘点清单存在重复标签：{code}")
#         scanned_map[code] = item.quantity

#     expected_labels = db.scalars(
#         select(StockLabel)
#         .where(
#             StockLabel.place_id == place.id,
#             StockLabel.kind.in_(["unit", "lot"]),
#             StockLabel.status == "in_stock",
#         )
#         .order_by(StockLabel.id)
#     ).all()
#     expected_by_code = {lbl.code: lbl for lbl in expected_labels}

#     extra_codes = set(scanned_map.keys()) - set(expected_by_code.keys())
#     extra_labels = (
#         db.scalars(select(StockLabel).where(StockLabel.code.in_(list(extra_codes)))).all()
#         if extra_codes
#         else []
#     )
#     extra_by_code = {lbl.code: lbl for lbl in extra_labels}

#     # Validate extra scanned codes strictly: only unit/lot, never replaced/sku/place, unit qty must be 1
#     for code in sorted(extra_codes):
#         lbl = extra_by_code.get(code)
#         if lbl is None:
#             raise ValueError(f"盘点扫到未登记标签：{code}")
#         if lbl.kind not in {"unit", "lot"}:
#             raise ValueError(f"{code} 不是货品标签（类型：{lbl.kind}），不能计入盘点")
#         if lbl.status == "replaced":
#             raise ValueError(f"{code} 已补打作废，请扫替换后的新标签")
#         if lbl.kind == "unit" and scanned_map[code] != 1:
#             raise ValueError(f"单件码 {code} 实盘数量固定为 1")

#     all_sku_ids = {l.sku_id for l in expected_labels if l.sku_id} | {l.sku_id for l in extra_labels if l.sku_id}
#     sku_map = _sku_info_map(db, all_sku_ids)

#     diffs: list[dict] = []
#     # 1. Book has it at this place
#     for code, lbl in expected_by_code.items():
#         sku_name = sku_map.get(lbl.sku_id, {}).get("display_name", str(lbl.sku_id))
#         if code not in scanned_map:
#             diffs.append({
#                 "type": "missing",
#                 "code": code,
#                 "label_id": lbl.id,
#                 "sku_id": lbl.sku_id,
#                 "sku_name": sku_name,
#                 "kind": lbl.kind,
#                 "expected": lbl.unit_qty,
#                 "actual": 0,
#                 "delta": -lbl.unit_qty,
#             })
#         else:
#             actual = scanned_map[code]
#             if lbl.kind == "unit" and actual != 1:
#                 raise ValueError(f"单件码 {code} 实盘数量固定为 1")
#             if actual != lbl.unit_qty:
#                 diffs.append({
#                     "type": "lot_variance",
#                     "code": code,
#                     "label_id": lbl.id,
#                     "sku_id": lbl.sku_id,
#                     "sku_name": sku_name,
#                     "kind": lbl.kind,
#                     "expected": lbl.unit_qty,
#                     "actual": actual,
#                     "delta": actual - lbl.unit_qty,
#                 })

#     # 2. Physical scanned it, book does not have it in_stock at this place
#     for code in sorted(extra_codes):
#         lbl = extra_by_code[code]
#         sku_name = sku_map.get(lbl.sku_id, {}).get("display_name", str(lbl.sku_id))
#         same_wh_in_stock = lbl.status == "in_stock" and lbl.warehouse_id == place.warehouse_id
#         diffs.append({
#             "type": "unexpected",
#             "code": code,
#             "label_id": lbl.id,
#             "sku_id": lbl.sku_id,
#             "sku_name": sku_name,
#             "kind": lbl.kind,
#             "current_status": lbl.status,
#             "current_warehouse_id": lbl.warehouse_id,
#             "current_place_id": lbl.place_id,
#             "expected": lbl.unit_qty if lbl.status == "in_stock" else 0,
#             "actual": scanned_map[code],
#             "delta": (scanned_map[code] - lbl.unit_qty) if same_wh_in_stock else scanned_map[code],
#         })

#     status = "pending_approval" if diffs else "completed"
#     record = StockLabelCount(
#         warehouse_id=place.warehouse_id,
#         place_id=place.id,
#         status=status,
#         scanned_snapshot=[{"code": c, "quantity": q} for c, q in sorted(scanned_map.items())],
#         diff_summary=diffs,
#         variance_count=len(diffs),
#         remark=body.remark,
#         created_by=actor_id,
#     )
#     db.add(record)
#     db.flush()
#     return count_dict(record, place_name=place.place_name, place_code=place.code)


# def count_dict(record: StockLabelCount, *, place_name: str | None = None, place_code: str | None = None) -> dict:
#     return {
#         "id": record.id,
#         "warehouse_id": record.warehouse_id,
#         "place_id": record.place_id,
#         "place_name": place_name,
#         "place_code": place_code,
#         "status": record.status,
#         "variance_count": record.variance_count,
#         "diffs": record.diff_summary,
#         "document_id": record.document_id,
#         "remark": record.remark,
#         "created_by": record.created_by,
#         "approved_by": record.approved_by,
#         "approved_at": record.approved_at,
#         "created_at": record.created_at,
#     }


# def list_counts(db: Session, *, warehouse_id: int | None = None, status: str | None = None, limit: int = 50) -> list[dict]:
#     query = select(StockLabelCount)
#     if warehouse_id is not None:
#         query = query.where(StockLabelCount.warehouse_id == warehouse_id)
#     if status:
#         query = query.where(StockLabelCount.status == status)
#     rows = db.scalars(query.order_by(StockLabelCount.id.desc()).limit(limit)).all()
#     place_map = _place_name_map(db, {r.place_id for r in rows})
#     return [
#         count_dict(
#             r,
#             place_name=place_map.get(r.place_id, {}).get("name"),
#             place_code=place_map.get(r.place_id, {}).get("code"),
#         )
#         for r in rows
#     ]


# def decide_blind_count(
#     db: Session, count_id: int, body: CountDecisionRequest, *, actor_id: int | None,
# ) -> dict:
#     """Admin idempotently approves or rejects a blind count variance with strict optimistic checks."""
#     lock_policy(db)
#     cmd, fresh = claim_qr_command(
#         db,
#         idempotency_key=body.idempotency_key,
#         action="count_decide",
#         payload={"count_id": count_id, "approve": body.approve},
#         actor_id=actor_id,
#     )
#     if not fresh:
#         return cmd.response_snapshot

#     record = db.scalar(
#         select(StockLabelCount)
#         .where(StockLabelCount.id == count_id)
#         .with_for_update()
#         .execution_options(populate_existing=True)
#     )
#     if record is None:
#         raise ValueError("盘点单不存在")
#     _require_legacy_labels(db, record.warehouse_id)
#     if record.status != "pending_approval":
#         raise ValueError(f"当前盘点单状态为 {record.status}，无需重复审批")

#     place = db.get(StockLabel, record.place_id)
#     now = beijing_now()
#     if not body.approve:
#         record.status = "rejected"
#         record.approved_by = actor_id
#         record.approved_at = now
#         if body.remark:
#             record.remark = body.remark
#         db.flush()
#         result = count_dict(record, place_name=place.place_name if place else None, place_code=place.code if place else None)
#         return save_qr_command_result(db, cmd, result)

#     diffs = list(record.diff_summary or [])
#     label_ids = sorted({int(d["label_id"]) for d in diffs})
#     labels = db.scalars(
#         select(StockLabel)
#         .where(StockLabel.id.in_(label_ids))
#         .order_by(StockLabel.id)
#         .with_for_update()
#         .execution_options(populate_existing=True)
#     ).all() if label_ids else []
#     lbl_by_id = {l.id: l for l in labels}

#     # Accumulate adjustments keyed by (warehouse_id, sku_id) to preserve BOTH warehouses' invariants!
#     wh_sku_deltas: dict[tuple[int, int], int] = defaultdict(int)
#     applied_movements: list[tuple[int, int, int | None, int | None, str]] = []

#     for d in diffs:
#         lbl = lbl_by_id.get(int(d["label_id"]))
#         if lbl is None or lbl.kind not in {"unit", "lot"}:
#             raise ValueError(f"差异标签 {d.get('code')} 已失效，请驳回后重新盘点")
#         dtype = d["type"]

#         if dtype == "missing":
#             if lbl.status != "in_stock" or lbl.warehouse_id != record.warehouse_id or lbl.place_id != record.place_id or lbl.unit_qty != int(d["expected"]):
#                 raise ValueError(f"标签 {lbl.code} 在盘点提交后已发生移动或出库，请驳回后重新盘点")
#             prev_place = lbl.place_id
#             delta = -lbl.unit_qty
#             wh_sku_deltas[(record.warehouse_id, lbl.sku_id)] += delta
#             lbl.status = "voided"
#             lbl.unit_qty = 0
#             lbl.place_id = None
#             lbl.updated_at = now
#             applied_movements.append((lbl.id, delta, prev_place, None, f"盲盘 #{record.id} 盘亏核销"))

#         elif dtype == "lot_variance":
#             if lbl.status != "in_stock" or lbl.warehouse_id != record.warehouse_id or lbl.place_id != record.place_id or lbl.unit_qty != int(d["expected"]):
#                 raise ValueError(f"批次码 {lbl.code} 数量或库位自盘点后已变化，请驳回后重新盘点")
#             actual = int(d["actual"])
#             delta = actual - lbl.unit_qty
#             wh_sku_deltas[(record.warehouse_id, lbl.sku_id)] += delta
#             prev_place = lbl.place_id
#             lbl.unit_qty = actual
#             if actual == 0:
#                 lbl.status = "consumed"
#                 lbl.place_id = None
#             lbl.updated_at = now
#             applied_movements.append((lbl.id, delta, prev_place, lbl.place_id, f"盲盘 #{record.id} 批次克差调整"))

#         elif dtype == "unexpected":
#             if lbl.status == "replaced":
#                 raise ValueError(f"标签 {lbl.code} 已补打作废，不能审批入库")
#             actual = int(d["actual"])
#             if lbl.kind == "unit" and actual != 1:
#                 raise ValueError(f"单件码 {lbl.code} 数量必须为 1")
#             prev_place = lbl.place_id
#             if lbl.status == "in_stock":
#                 if lbl.warehouse_id == record.warehouse_id:
#                     # Relocate inside same warehouse; also reconcile lot qty if changed
#                     delta = actual - lbl.unit_qty
#                     if delta != 0:
#                         wh_sku_deltas[(record.warehouse_id, lbl.sku_id)] += delta
#                     lbl.place_id = record.place_id
#                     lbl.unit_qty = actual
#                     lbl.updated_at = now
#                     applied_movements.append((lbl.id, delta, prev_place, record.place_id, f"盲盘 #{record.id} 同仓串位归位"))
#                 else:
#                     # Cross-warehouse unexpected: deduct old warehouse AND add to counted warehouse!
#                     wh_sku_deltas[(lbl.warehouse_id, lbl.sku_id)] -= lbl.unit_qty
#                     wh_sku_deltas[(record.warehouse_id, lbl.sku_id)] += actual
#                     lbl.warehouse_id = record.warehouse_id
#                     lbl.place_id = record.place_id
#                     lbl.unit_qty = actual
#                     lbl.updated_at = now
#                     applied_movements.append((lbl.id, actual, prev_place, record.place_id, f"盲盘 #{record.id} 跨仓归位调整"))
#             else:
#                 wh_sku_deltas[(record.warehouse_id, lbl.sku_id)] += actual
#                 lbl.warehouse_id = record.warehouse_id
#                 lbl.place_id = record.place_id
#                 lbl.status = "in_stock"
#                 lbl.unit_qty = actual
#                 lbl.updated_at = now
#                 applied_movements.append((lbl.id, actual, prev_place, record.place_id, f"盲盘 #{record.id} 盘盈恢复在库"))

#     nonzero_lines = [
#         MovementLine(warehouse_id=wh_id, sku_id=sku_id, quantity=delta)
#         for (wh_id, sku_id), delta in sorted(wh_sku_deltas.items())
#         if delta != 0
#     ]
#     doc_id = None
#     if nonzero_lines:
#         doc = post_document(
#             db,
#             DocumentCreate(
#                 idempotency_key=f"qrdoc:{body.idempotency_key}",
#                 kind="adjustment",
#                 reason=body.remark or f"盲盘差异审批过账（盘点单 #{record.id}）",
#                 source_type="qr_count",
#                 source_id=str(record.id),
#                 lines=nonzero_lines,
#             ),
#             actor_id=actor_id,
#         )
#         doc_id = doc.id

#     for label_id, delta, p_from, p_to, remark in applied_movements:
#         db.add(
#             StockLabelMovement(
#                 label_id=label_id,
#                 document_id=doc_id,
#                 action="count_adjust",
#                 delta=delta,
#                 place_from_id=p_from,
#                 place_to_id=p_to,
#                 remark=remark,
#                 created_by=actor_id,
#             )
#         )

#     record.status = "approved"
#     record.document_id = doc_id
#     record.approved_by = actor_id
#     record.approved_at = now
#     if body.remark:
#         record.remark = body.remark
#     db.flush()
#     result = count_dict(record, place_name=place.place_name if place else None, place_code=place.code if place else None)
#     return save_qr_command_result(db, cmd, result)


# def opening_commit(db: Session, body: OpeningCommitRequest, *, actor_id: int | None) -> dict:
#     """T0 cutover opening balance: idempotently validates all lines, posts opening StockDocument, prints labels."""
#     normalized_lines = [
#         {"place_code": parse_and_validate_code(line.place_code)[1], "sku_id": line.sku_id, "quantity": line.quantity}
#         for line in body.lines
#     ]
#     cmd, fresh = claim_qr_command(
#         db,
#         idempotency_key=body.idempotency_key,
#         action="opening",
#         payload={"warehouse_id": body.warehouse_id, "lines": normalized_lines},
#         actor_id=actor_id,
#     )
#     if not fresh:
#         return cmd.response_snapshot

#     _require_legacy_labels(db, body.warehouse_id)
#     sku_ids = {line["sku_id"] for line in normalized_lines}
#     sku_map = _sku_info_map(db, sku_ids)
#     for sid in sku_ids:
#         meta = sku_map.get(sid)
#         if not meta or not meta["active"]:
#             raise ValueError(f"SKU #{sid} 不存在或已停用")

#     place_by_code: dict[str, StockLabel] = {}
#     total_label_count = 0
#     totals_by_sku: dict[int, int] = defaultdict(int)
#     # Validate all lines and aggregate cap BEFORE posting any StockDocument!
#     for line in normalized_lines:
#         pcode = line["place_code"]
#         if pcode not in place_by_code:
#             place = db.scalar(
#                 select(StockLabel).where(
#                     StockLabel.code == pcode,
#                     StockLabel.kind == "place",
#                     StockLabel.warehouse_id == body.warehouse_id,
#                     StockLabel.status == "active",
#                 )
#             )
#             if place is None:
#                 raise ValueError(f"期初库位不存在或不属于当前仓库：{pcode}")
#             place_by_code[pcode] = place

#         meta = sku_map[line["sku_id"]]
#         if meta["is_lot"]:
#             total_label_count += 1
#         else:
#             if line["quantity"] > 500:
#                 raise ValueError("期初单行单件标签最多 500 张，请分批录入")
#             total_label_count += line["quantity"]
#         if total_label_count > MAX_OPENING_LABELS_PER_REQUEST:
#             raise ValueError(f"单次期初打标上限 {MAX_OPENING_LABELS_PER_REQUEST} 张，请按库位分批提交")
#         totals_by_sku[line["sku_id"]] += line["quantity"]

#     doc = post_document(
#         db,
#         DocumentCreate(
#             idempotency_key=f"qrdoc:{body.idempotency_key}",
#             kind="opening",
#             reason=body.remark or "扫码仓期初盘点建账",
#             source_type="qr_opening",
#             source_id=str(body.warehouse_id),
#             lines=[
#                 MovementLine(warehouse_id=body.warehouse_id, sku_id=sku_id, quantity=qty)
#                 for sku_id, qty in sorted(totals_by_sku.items())
#             ],
#         ),
#         actor_id=actor_id,
#     )

#     label_specs: list[tuple[str, str, int, int, StockLabel]] = []
#     print_items: list[dict] = []
#     for line in normalized_lines:
#         place = place_by_code[line["place_code"]]
#         meta = sku_map[line["sku_id"]]
#         if meta["is_lot"]:
#             code = _unique_code(db, "L")
#             label_specs.append((code, "lot", line["sku_id"], line["quantity"], place))
#             print_items.append(product_label_item(code, meta, line["quantity"]))
#         else:
#             for _ in range(line["quantity"]):
#                 code = _unique_code(db, "U")
#                 label_specs.append((code, "unit", line["sku_id"], 1, place))
#                 print_items.append(product_label_item(code, meta, 1))

#     job = create_print_job(
#         db,
#         warehouse_id=body.warehouse_id,
#         reason="opening",
#         items=print_items,
#         printer_name=body.printer_name,
#         protocol=body.protocol,
#         actor_id=actor_id,
#         remark=body.remark or "期初盘点建账批量打标",
#     )

#     created_labels: list[StockLabel] = []
#     for code, kind, sku_id, qty, place in label_specs:
#         lbl = StockLabel(
#             code=code,
#             kind=kind,
#             warehouse_id=body.warehouse_id,
#             sku_id=sku_id,
#             place_id=place.id,
#             unit_qty=qty,
#             status="in_stock",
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
#                 document_id=doc.id,
#                 action="opening",
#                 delta=lbl.unit_qty,
#                 place_to_id=lbl.place_id,
#                 remark="期初建账入库",
#                 created_by=actor_id,
#             )
#         )
#     db.flush()

#     result = {
#         "document_id": doc.id,
#         "label_count": len(created_labels),
#         "totals_by_sku": {str(k): v for k, v in sorted(totals_by_sku.items())},
#         "print_job": print_job_dict(job, include_payload=True),
#     }
#     return save_qr_command_result(db, cmd, result)
