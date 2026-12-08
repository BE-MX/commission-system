"""Durable save-and-synchronize workflow with explicit partial and unknown outcomes."""
import hashlib
import json
import logging
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from app.core.time import beijing_now
from app.invoice import service, linked_outbound_service, okki_client
from app.invoice.models import Invoice, InvoiceLinkedSync, OkkiOutboundTask
from app.receipt import balance, receipt_index, remote
from app.receipt.models import Receipt
from app.invoice.presale_order_revision import business_config

logger = logging.getLogger(__name__)


class LinkedSyncPending(ValueError):
    """A saved workflow owns the document; callers must continue that workflow."""

    def __init__(self, identity):
        self.identity = identity
        super().__init__("修改已保存，订单关联同步尚未结束，请继续原同步任务")


def ensure_idle(invoice, linked_id=None):
    from app.invoice.lifecycle_guard import ensure_active
    ensure_active(invoice)
    if invoice.linked_sync_id and invoice.linked_sync_id != linked_id:
        raise LinkedSyncPending(invoice.linked_sync_id)


def edit_version(invoice, *, include_inspection=True):
    fields = {*service._HEADER_FIELDS, *service._SOURCE_FIELDS, "invoice_no", "sales_user_id", "customer_grade"}
    if include_inspection:
        fields.add("inspection_requirement")
    # Keep the saved version of orders without a PayPal bill number stable.
    if getattr(invoice, "paypal_invoice_no", None) is None:
        fields.discard("paypal_invoice_no")
    values = {k: getattr(invoice, k) for k in sorted(fields)}
    values["items"] = [{c.name: getattr(i, c.name) for c in i.__table__.columns
        if c.name not in {"id", "invoice_id", "group_id", "xiaoman_unique_id", "created_at", "updated_at"}} for i in invoice.items]
    if getattr(invoice,'presale_order_revision',None):values['presale_order_revision']=business_config(invoice)
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def snapshot(invoice):
    from app.invoice.presale_lines import remote_items, remote_quantity, remote_amount
    items = remote_items(invoice) if invoice.order_type == "presale" else invoice.items
    return {**({'presale_order_revision':business_config(invoice)} if getattr(invoice,'presale_order_revision',None) else {}),
            "edit_version": edit_version(invoice), "inspection_requirement": invoice.inspection_requirement,
            "invoice_no": invoice.invoice_no, "customer_id": invoice.customer_id, "currency": invoice.currency,
            "total_amount": str(invoice.total_amount), "surcharge_amount": str(invoice.surcharge_amount or 0),
            "remark": invoice.remark or "", "delivery_address": invoice.delivery_address or "",
            "items": [{"product_id": str(i.product_id), "sku_id": str(i.sku_id), "quantity": remote_quantity(i),
                       "amount": str(remote_amount(i))} for i in items]}


def _matches_saved_snapshot(invoice, saved):
    current = snapshot(invoice)
    if saved is not None and "inspection_requirement" not in saved:
        # Pre-208 durable tasks have the old content hash. Accept only the exact
        # migration default; a later manual photo choice is a real new version.
        migrated = "detail" if invoice.okki_new_deal == 1 else "single"
        if invoice.inspection_requirement != migrated:
            return False
        current.pop("inspection_requirement")
        current["edit_version"] = edit_version(invoice, include_inspection=False)
    return current == saved


def describe(row):
    if row is None:
        return None
    return {"id": row.id, "invoice_id": row.invoice_id, "status": row.status,
            "before": row.before, "after": row.after, "steps": row.steps,
            "created_at": row.created_at, "updated_at": row.updated_at}


def observed_status(row):
    """Display an expired runner as uncertain without mutating its durable task."""
    if row.status == "running" and (not row.lease_until or row.lease_until <= beijing_now()):
        return "uncertain"
    return row.status


def latest(db, invoice_id):
    return db.query(InvoiceLinkedSync).filter_by(invoice_id=invoice_id).order_by(
        InvoiceLinkedSync.created_at.desc(), InvoiceLinkedSync.id.desc()).first()


def current(db, invoice):
    """Observe the active owner before history; never hide a broken pointer."""
    if not invoice.linked_sync_id:
        return latest(db, invoice.id)
    row = db.get(InvoiceLinkedSync, invoice.linked_sync_id)
    if row is None or row.invoice_id != invoice.id:
        raise ValueError("订单关联同步记录异常，请管理员核对原任务")
    return row


def _pre_inspection_request_hash(body, omitted):
    # These fields were added to the invoice and its lines after migration 208.
    # Keep any explicitly supplied values so changed commands cannot match the old hash.
    header_fields = {
        "transaction_route", "expected_authority_epoch", "expected_commerce_version", "request_key",
        "local_customer_id", "local_deposit_amount", "local_deposit_charge", "commercial_source",
        "is_private_order", "item_groups", "expected_groups_version",
    }
    item_fields = {"local_sku_id", "commercial_kind", "group_key"}
    absent = header_fields - body.invoice.model_fields_set
    exclude = {field: True for field in absent | omitted | {"inspection_requirement"}}
    exclude["items"] = {
        index: item_fields - item.model_fields_set for index, item in enumerate(body.invoice.items)
    }
    return hashlib.sha256(body.model_dump_json(exclude={"invoice": exclude}).encode()).hexdigest()


def replay(db, invoice, body, actor):
    """Validate the durable original command before reading new external evidence."""
    # Preserve hashes for commands recorded before these optional fields existed.
    omitted = {field for field in ("alibaba_order_no", "paypal_invoice_no", "expected_presale_shipped")
               if getattr(body.invoice, field, None) is None}
    digest = hashlib.sha256(body.model_dump_json(exclude={"invoice": omitted}).encode()).hexdigest()
    existing = db.query(InvoiceLinkedSync).filter_by(request_key=body.request_key).with_for_update().first()
    if existing:
        same_command = existing.request_hash == digest
        if (not same_command and existing.after is not None
                and "inspection_requirement" not in existing.after
                and "inspection_requirement" not in body.invoice.model_fields_set):
            # A pre-208 command did not serialize the new default-null field.
            old_json = body.model_dump_json(exclude={"invoice": omitted | {"inspection_requirement"}})
            same_command = (
                existing.request_hash == hashlib.sha256(old_json.encode()).hexdigest()
                or existing.request_hash == _pre_inspection_request_hash(body, omitted)
            )
        if existing.invoice_id != invoice.id or existing.created_by != actor or not same_command:
            raise ValueError("该提交标识已用于其他修改，请刷新后重新提交")
    return existing, digest


def create(db, invoice, body, actor, *, receipt_rows=None, order_only_delegate=False):
    existing, digest = replay(db, invoice, body, actor)
    if existing is not None:
        return existing
    ensure_idle(invoice)
    if not invoice.xiaoman_order_id:
        raise ValueError("请先使用普通同步创建小满订单")
    if edit_version(invoice) != body.expected_version:
        raise ValueError("订单已被他人修改，请刷新后重新编辑")
    task = db.query(OkkiOutboundTask).filter_by(invoice_id=invoice.id).with_for_update().first()
    if task and task.status in {"running", "uncertain"}:
        raise ValueError("出库任务正在执行或结果待核对，暂不能修改订单")
    if db.query(Receipt.id).filter(Receipt.invoice_id == invoice.id,
            Receipt.sync_status.in_(["syncing", "uncertain"]), Receipt.status == "active").first():
        raise ValueError("回款正在发送或结果待核对，暂不能修改订单")
    if body.invoice and (body.invoice.customer_id != invoice.customer_id or body.invoice.currency != invoice.currency
                         or body.invoice.order_type != invoice.order_type):
        raise ValueError("关联同步不支持更换客户、币种或订单类型，请单独处理原单")
    before = snapshot(invoice)
    from app.receipt import invoice_link
    before_receipt = invoice_link.describe(db, invoice)
    # Identity and receipt evidence remain frozen; only the amount floor and fee
    # basis restrictions are replaced by a preserved-payment reconciliation.
    service.update_invoice(db, invoice, body.invoice, actor, linked_change=True, receipt_rows=receipt_rows,
                           order_only_delegate=order_only_delegate)
    # MySQL/SQLite Numeric columns can reload with a different Decimal scale
    # (19.6 -> 19.60). Persist the version from the stored representation so a
    # later recheck does not mistake that formatting change for a new edit.
    db.flush()
    db.refresh(invoice)
    db.expire(invoice, ["items"])
    if (getattr(body.invoice, "item_groups", None) is not None
            and edit_version(invoice) == before["edit_version"]
            and invoice_link.describe(db, invoice) == before_receipt):
        raise ValueError("订单业务数据未变化，请使用普通保存，无需关联同步")
    issues = service.validate_invoice(invoice)
    if issues:
        detail = "；".join(f"{issue.get('field', 'items')}：{issue.get('message', '校验失败')}" for issue in issues)
        raise ValueError("发票未通过同步前校验：" + detail)
    row = InvoiceLinkedSync(id=beijing_now().strftime("%Y%m%d%H%M%S%f") + "_" + uuid4().hex, invoice_id=invoice.id, request_key=body.request_key,
        request_hash=digest, created_by=actor, status="pending", before=before, after=snapshot(invoice),
        steps={k: {"status": "pending", "message": "等待处理"} for k in ("order", "outbound", "receipt")})
    db.add(row)
    invoice.linked_sync_id = row.id
    db.flush()
    return row


def _lock(db, identity):
    candidate = db.get(InvoiceLinkedSync, identity)
    if candidate is None:
        raise ValueError("关联同步记录不存在")
    invoice = service.get_invoice(db, candidate.invoice_id, for_update=True)
    row = db.query(InvoiceLinkedSync).filter_by(id=identity).with_for_update().one()
    db.refresh(row)
    return invoice, row


def _save_step(db, identity, token, key, result):
    invoice, row = _lock(db, identity)
    if (row.run_token != token or row.status != "running" or invoice.linked_sync_id != identity
            or not row.lease_until or row.lease_until <= beijing_now()):
        raise ValueError("关联同步执行权已失效，请核对原任务")
    row.steps = {**row.steps, key: result}
    db.commit()


class LostExecution(ValueError):
    pass


def ensure_running(db, invoice, identity=None, token=None):
    # Lock survives the following HTTP request. A recovered old runner must
    # fail even when an administrator has already cleared the invoice pointer.
    with db.no_autoflush:
        current = db.query(Invoice.linked_sync_id, Invoice.status).filter(Invoice.id == invoice.id).with_for_update().one()
        pointer = current[0]
        if current[1] in {"cancel_pending", "cancelled"}:
            raise LostExecution("订单已进入取消流程，停止发送")
        if identity is None:
            if pointer:
                raise LostExecution("订单关联同步尚未结束")
            return
        state = db.query(InvoiceLinkedSync.run_token, InvoiceLinkedSync.status, InvoiceLinkedSync.lease_until).filter_by(
            id=identity).with_for_update().one_or_none()
    if (pointer != identity or not state or state.run_token != token or state.status != "running"
            or not state.lease_until or state.lease_until <= beijing_now()):
        raise LostExecution("关联同步执行权已失效，停止发送并核对原任务")


NEGATIVE_ORIGINAL_ADDITION = "negative_original_addition"
INVALID_ORIGINAL_ADDITION = "invalid_original_addition"
INVALID_ORIGINAL_EXCHANGE_RATE = "invalid_original_exchange_rate"
ORIGINAL_ORDER_REVIEW = (NEGATIVE_ORIGINAL_ADDITION, INVALID_ORIGINAL_ADDITION, INVALID_ORIGINAL_EXCHANGE_RATE)
ORDER_READBACK_FAILURES = {"amount_mismatch", "readback_unavailable", "readback_needs_review"}


def receipt_read_failure(error):
    if isinstance(error, remote.OrderReadbackMismatch):
        return {"status": "manual", "category": error.category, "message": str(error)}
    if isinstance(error, (okki_client.OkkiApiError, receipt_index.IndexNotReady)):
        return {"status": "manual", "category": "readback_unavailable",
                "message": "暂时无法读取小满订单或回款资料，请稍后重新核对关联单据"}
    return {"status": "manual", "category": "readback_needs_review",
            "message": "小满订单或回款资料无法核验，请管理员核对原单"}


def receipt_balance_failure(error):
    message = None
    if isinstance(error, HTTPException) and error.detail:
        message = str(error.detail)
    elif isinstance(error, ValueError):
        message = str(error)
    return {"status": "manual", "category": "receipt_balance_mismatch",
            "message": (message or "实际回款余额待核验，请人工核对原单")[:500]}


def order_failure_step(result, status):
    if result.get("category") in ORIGINAL_ORDER_REVIEW:
        return {"status": "manual", "category": result["category"], "message": result["message"]}
    if result.get("category") in ORDER_READBACK_FAILURES:
        return {"status": "failed", "category": result["category"], "message": result["message"]}
    return {"status": status, "message": result.get("message") or "原订单同步未完成，请核对原任务"}


def run(db, identity, actor, *, recheck=False):
    from app.invoice.sync_coordinator import synchronize
    invoice, row = _lock(db, identity)
    if row.status in {"done", "manual"} and recheck:
        ensure_idle(invoice)
        if row.steps["order"]["status"] != "done":
            raise ValueError("订单未确认同步成功，请重新编辑并发起新版本，不能沿用旧任务")
        if not _matches_saved_snapshot(invoice, row.after) or latest(db, invoice.id).id != identity:
            raise ValueError("订单已有新修改，请查看最新同步任务")
        row.status = "pending"
        row.steps = {**row.steps, "outbound": {"status": "pending", "message": "等待重新核对"},
                     "receipt": {"status": "pending", "message": "等待重新核对"}}
        invoice.linked_sync_id = identity
    elif row.status in {"done", "manual", "uncertain"}:
        return row
    if row.status == "running":
        if row.lease_until and row.lease_until <= beijing_now():
            row.status = "uncertain"
            db.commit()
        return row
    if invoice.linked_sync_id != row.id:
        raise ValueError("该修改版本已结束，请查看最新任务")
    token = uuid4().hex
    row.status, row.run_token, row.lease_until = "running", token, beijing_now() + timedelta(minutes=30)
    db.commit()
    key = "order"
    try:
        if row.steps[key]["status"] != "done":
            _save_step(db, identity, token, key, {"status": "sending", "message": "正在更新原小满订单"})
            invoice = service.get_invoice(db, row.invoice_id, for_update=True)
            result = synchronize(db, invoice, actor, linked_id=identity, linked_token=token)
            if not result.get("ok"):
                status = "uncertain" if (result.get("category") in ORIGINAL_ORDER_REVIEW
                    or result.get("okki_accepted") or result.get("inventory_pending") or invoice.sync_status == "sync_uncertain") else "failed"
                _save_step(db, identity, token, key, order_failure_step(result, status))
                return _finish(db, identity, token, status)
            _save_step(db, identity, token, key, {"status": "done", "message": "原小满订单已更新，库存收尾完成"})
        invoice = service.get_invoice(db, row.invoice_id)
        # A successful step is never POSTed again, but the live binding is checked
        # before continuing after a partial failure.
        key = "outbound"
        db.refresh(row)
        if row.steps[key]["status"] not in {"done", "manual"}:
            try:
                order = remote.read(db, "/v1/invoices/order/info", {"order_id": invoice.xiaoman_order_id})
                outbound_result = linked_outbound_service.summarize(db, invoice, order)
            except Exception as exc:  # noqa: BLE001 - read-only summary must not strand a pushed order
                logger.warning("linked outbound summary failed invoice=%s: %s", invoice.id, exc)
                print(f"[linked-sync] outbound summary failed invoice={invoice.id}: {type(exc).__name__}", flush=True)
                db.rollback()
                outbound_result = {"status": "manual", "message": "订单已同步，出库摘要暂不可用；将继续核对实际出库单"}
            _save_step(db, identity, token, key, outbound_result)
        key = "receipt"
        try:
            live = remote.order_snapshot(db, invoice)
        except Exception as error:
            db.rollback()
            logger.warning("Linked receipt readback failed (%s)", type(error).__name__)
            print(f"[linked-sync] receipt readback failed ({type(error).__name__})", flush=True)
            _save_step(db, identity, token, key, receipt_read_failure(error))
            return _finish(db, identity, token)
        summary = balance.calculate(db, invoice, live)
        effective, total = remote.money(summary["effective_amount"]), remote.money(summary["total_amount"])
        message = "已有方舟及小满回款金额、手续费保持不变；新增收款或退款需另行登记"
        receipt_result = {"status": "done", "message": message, "balance": summary,
                          "unpaid_amount": str(max(total - effective, 0)),
                          "overpaid_amount": str(max(effective - total, 0))}
        if invoice.order_type != "presale" and Decimal(summary["remaining_amount"]) < 0:
            receipt_result["status"] = "manual"
            receipt_result["message"] = "已登记或待发送金额超过新订单金额，请核对原回款；未修改实际收款"
        if invoice.order_type != "presale" and effective > total:
            receipt_result["status"] = "manual"
            receipt_result["message"] = "已生效回款超过新订单金额，请核实退款；原回款未修改"
        _save_step(db, identity, token, key, receipt_result)
        return _finish(db, identity, token)
    except Exception as exc:
        db.rollback()
        logger.warning("linked sync failed step=%s (%s)", key, type(exc).__name__)
        print(f"[linked-sync] failed step={key} ({type(exc).__name__})", flush=True)
        # Exceptions while the order service is running can follow a successful
        # remote commit. Never classify those as blindly retryable.
        status = "uncertain" if key == "order" and not getattr(exc, "before_send", False) else "failed"
        message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc) if isinstance(exc, ValueError) else "处理未完成，请核对当前步骤后重试"
        current = expire(db, identity)
        if current.status != "running" or current.run_token != token:
            return current
        if key == "receipt" and current.steps["order"]["status"] == "done":
            # Receipt reconciliation here is read-only. Preserve its failure as
            # a manual step and release the linked pointer so the already-pushed
            # order can continue through the separately fenced outbound sync.
            _save_step(db, identity, token, key, receipt_balance_failure(exc))
            return _finish(db, identity, token)
        _save_step(db, identity, token, key, {"status": status, "message": message[:500]})
        return _finish(db, identity, token, status)


def _finish(db, identity, token, status=None):
    invoice, row = _lock(db, identity)
    if row.run_token != token or row.status != "running":
        return row
    row.status = status or ("manual" if any(s["status"] == "manual" for s in row.steps.values()) else "done")
    row.run_token, row.lease_until = None, None
    if row.status in {"done", "manual"}:
        invoice.linked_sync_id = None
    db.commit()
    return row


def close_failed(db, identity):
    invoice, row = _lock(db, identity)
    if row.status != "failed" or invoice.linked_sync_id != identity:
        raise ValueError("只有明确失败的任务可以结束；待核对任务禁止解除锁定")
    row.status = "manual"
    invoice.linked_sync_id = None
    db.commit()
    return row


def expire(db, identity):
    _, row = _lock(db, identity)
    if row.status == "running" and (not row.lease_until or row.lease_until <= beijing_now()):
        row.status = "uncertain"
        db.commit()
    return row


def resolve_manually(db, identity, actor, reason):
    """Explicit admin attestation, not an inferred success or automatic replay."""
    from app.semifinished.models import InvoiceAllocation
    reason = reason.strip()
    if len(reason) < 10:
        raise ValueError("请至少填写10字人工核对依据")
    invoice, row = _lock(db, identity)
    if observed_status(row) != "uncertain" or invoice.linked_sync_id != identity:
        raise ValueError("仅可处理本订单当前待核对任务")
    # A lease remains on interrupted runners. Never unlock while they can send.
    if row.lease_until and row.lease_until > beijing_now():
        raise ValueError("原执行租约尚未结束，请等待后再人工核对")
    if db.query(InvoiceAllocation.id).filter_by(invoice_id=invoice.id, status="pending").first():
        raise ValueError("请先完成半成品库存恢复")
    row.steps = {**row.steps, "resolution": {"status": "manual", "message": reason,
        "operator_id": actor, "resolved_at": beijing_now().isoformat()}}
    row.status, row.run_token, row.lease_until = "manual", None, None
    invoice.linked_sync_id = None
    # Keep invoice sync status and all remote IDs unchanged. The administrator
    # must use existing order recovery if its status is still uncertain.
    db.commit()
    return row


def acknowledge_outbound(db, invoice, actor, reason, expected_version):
    ensure_idle(invoice)
    if edit_version(invoice) != expected_version:
        raise ValueError("订单已变化，请重新核对")
    row = latest(db, invoice.id)
    if not row or row.status != "manual" or row.steps["order"]["status"] != "done" or not _matches_saved_snapshot(invoice, row.after):
        raise ValueError("请先执行本版本关联同步")
    order = remote.read(db, "/v1/invoices/order/info", {"order_id": invoice.xiaoman_order_id})
    result = linked_outbound_service.summarize(db, invoice, order)
    if result["differences"] or not result["documents"]:
        raise ValueError("出库数量、明细关联仍有差异或尚无出库单，不能标记完成")
    if any(str(d["status"]) not in {"1", "2"} for d in result["documents"]):
        raise ValueError("出库单状态异常，请核对")
    invoice = service.get_invoice(db, invoice.id, for_update=True)
    if edit_version(invoice) != expected_version or invoice.linked_sync_id or latest(db, invoice.id).id != row.id:
        raise ValueError("核对期间订单已变化，请刷新")
    result.update(status="done", category="manually_verified", message="已人工核对价格、地址、备注：" + reason,
                  operator_id=actor, confirmed_at=beijing_now().isoformat())
    row.steps = {**row.steps, "outbound": result}
    row.status = "done" if all(s["status"] == "done" for s in row.steps.values()) else "manual"
    db.commit()
    return {"status": row.status, "outbound": result}
