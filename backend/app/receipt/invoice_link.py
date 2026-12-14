"""Invoice hooks: draft proof, preflight, successful-commit intent and recovery."""
from decimal import Decimal
from datetime import timedelta
from uuid import uuid4

from app.core.time import beijing_now

from app.invoice.models import Invoice
from app.receipt import attachments, balance, remote
from app.receipt.models import Receipt, ReceiptIntent
from app.receipt.schemas import ReceiptFields


ORDINARY_ORDER_TYPES = frozenset({"stock", "production"})
OPENING_RECEIPT_TYPES = ORDINARY_ORDER_TYPES | {"presale"}


class ReceiptSyncBlocked(ValueError):
    """An explicit receipt sync guard whose message is safe for the operator."""


def get_intent(db, invoice_id):
    return db.query(ReceiptIntent).filter(ReceiptIntent.invoice_id == invoice_id).first()


def submitted_record(db, intent):
    """Converted intents retain generation identity; the receipt owns current facts."""
    if intent.status != "converted":
        return intent
    receipt = db.get(Receipt, intent.receipt_id) if intent.receipt_id else None
    if not receipt or receipt.invoice_id != intent.invoice_id or receipt.source != "auto":
        raise ValueError("订单关联回款记录异常，请管理员核对原单")
    return receipt


def save_draft(db, invoice, draft, actor, *, new=False):
    if invoice.order_type not in OPENING_RECEIPT_TYPES:
        return
    row = get_intent(db, invoice.id)
    if draft and draft.amount and (
        (row is None and not new and invoice.order_type == "production")
        or (row is not None and row.status == "draft" and not row.eligible and not row.amount)
    ):
        raise ValueError("本单不再自动生成首次回款，请使用补登记回款登记实际到账")
    # Validate against the freshly calculated order total before binding proofs
    # or changing the intent. An omitted draft retains its saved amount.
    if invoice.order_type in ORDINARY_ORDER_TYPES and (row is None or row.status == "draft"):
        amount = draft.amount if draft is not None else getattr(row, "amount", None)
        if amount is not None and amount > invoice.total_amount:
            raise ValueError(
                f"本次回款金额 {amount:.2f} 不能超过订单总额 {invoice.total_amount:.2f} {invoice.currency}，请核对后保存"
            )
    if row is None:
        # New application-created invoices enter the flow. Historical invoices
        # may attach evidence, but are never automatically backfilled.
        row = ReceiptIntent(invoice_id=invoice.id, eligible=int(new), created_by=actor,
                            attachment_ids=[], status="draft", amount=Decimal("0"),
                            currency=invoice.currency, customer_id=invoice.customer_id)
        db.add(row)
    if draft is None:
        return
    purpose = draft.purpose or row.purpose or ("presale_deposit" if invoice.order_type == "presale" else "ordinary")
    if (invoice.order_type == "presale" and purpose not in {"presale_deposit", "presale_advance"}
            or invoice.order_type != "presale" and purpose != "ordinary"):
        raise ValueError("请选择与订单类型一致的回款用途")
    if row.status != "draft":
        # Generic invoice editor round-trips the frozen draft; disallow changes.
        current = submitted_record(db, row)
        if (draft.amount != current.amount or draft.collection_date != current.collection_date
                or draft.payment_type != current.payment_type or draft.attachment_ids != current.attachment_ids
                or draft.remark != (current.remark or "")
                or draft.purpose is not None and purpose != getattr(current, "purpose", None)
                or draft.bank_charge is not None and draft.bank_charge != getattr(current, "bank_charge", None)):
            raise ValueError("本次回款已提交，不能随订单修改，请在回款单中处理")
        return
    if draft.attachment_ids:
        attachments.bind(db, draft.attachment_ids, actor, invoice.id)
    for key in ("amount", "collection_date", "payment_type", "remark", "attachment_ids"):
        setattr(row, key, getattr(draft, key))
    row.purpose = purpose
    if draft.bank_charge is not None:
        row.bank_charge = draft.bank_charge
    elif new and invoice.order_type == "presale":
        row.bank_charge = Decimal(0)
    row.currency, row.customer_id = invoice.currency, invoice.customer_id


def preflight(db, invoice, actor):
    if invoice.order_type not in OPENING_RECEIPT_TYPES:
        return
    row = get_intent(db, invoice.id)
    # No actual payment: keep the draft editable and do not enroll a receipt.
    if not row or (row.status == "draft" and not row.amount):
        return
    attachments.bind(db, row.attachment_ids, actor, invoice.id, row.receipt_id)
    if row.status == "converted" or not row.eligible:
        return
    if row.currency != invoice.currency or row.customer_id != invoice.customer_id:
        raise ReceiptSyncBlocked("回款资料与订单客户或币种不一致，请重新核对")
    missing = []
    if row.amount is None:
        missing.append("回款金额")
    if row.collection_date is None:
        missing.append("回款日期")
    if not row.payment_type or not row.payment_type.strip():
        missing.append("回款方式（付款方式）")
    if missing:
        raise ReceiptSyncBlocked(f"请编辑订单，补填{'、'.join(missing)}，保存后重新同步小满")
    ReceiptFields(amount=row.amount, collection_date=row.collection_date, payment_type=row.payment_type,
                  attachment_ids=row.attachment_ids, remark=row.remark or "")
    if invoice.order_type == "presale":
        from app.receipt.fees import proportional
        charge = getattr(row, "bank_charge", None)
        if charge is None:
            charge = proportional(invoice.total_amount, invoice.surcharge_amount or 0, row.amount)
        if row.amount - charge <= 0:
            raise ReceiptSyncBlocked("预售收款扣除银行手续费后的净额必须大于零")
        row.bank_charge = charge
        row.purpose = getattr(row, "purpose", None) or "presale_deposit"
    if invoice.order_type != "presale" and row.amount > invoice.total_amount:
        raise ReceiptSyncBlocked("本次回款不能超过订单金额")


def arm(db, invoice, actor):
    if invoice.order_type not in OPENING_RECEIPT_TYPES:
        return None
    preflight(db, invoice, actor)
    row = get_intent(db, invoice.id)
    if row is None:
        save_draft(db, invoice, None, actor)
        db.flush()
        row = get_intent(db, invoice.id)
    if row.attempt_token:
        raise ReceiptSyncBlocked("订单正在同步或上次任务待恢复，请勿重复提交")
    if invoice.sync_status == "sync_uncertain":
        raise ReceiptSyncBlocked("上次小满建单结果待核对，请管理员先处理")
    if row and row.eligible and row.status == "draft" and row.amount and row.amount > 0:
        row.status = "armed"
    row.attempt_token, row.lease_until = uuid4().hex, beijing_now() + timedelta(minutes=30)
    row.created_by = row.created_by or actor
    row.last_error = None
    db.flush()
    return row.attempt_token


def finish_attempt(db, invoice, token):
    row = get_intent(db, invoice.id)
    if row and token and row.attempt_token == token:
        row.attempt_token, row.lease_until = None, None


def ensure_attempt(db, invoice, token):
    if token:
        row = get_intent(db, invoice.id)
        db.refresh(row)
        if row.attempt_token != token or not row.lease_until or row.lease_until <= beijing_now():
            raise ValueError("订单同步任务已失效，请核对后重新操作")


def recover_expired(db):
    ids = [i for (i,) in db.query(ReceiptIntent.invoice_id).filter(
        ReceiptIntent.attempt_token.isnot(None), ReceiptIntent.lease_until < beijing_now())]
    for invoice_id in ids:
        invoice = db.query(Invoice).filter(Invoice.id == invoice_id).with_for_update().one()
        row = get_intent(db, invoice_id)
        db.refresh(row, with_for_update=True)
        if row.attempt_token and row.lease_until < beijing_now():
            row.attempt_token, row.lease_until = None, None
            row.last_error = "订单同步中断，请核对小满订单后重新同步"
            if not invoice.xiaoman_order_id:
                invoice.sync_status = "sync_uncertain"
                invoice.status = "sync_uncertain"
    db.commit()


def mark_success(db, invoice, token=None):
    row = get_intent(db, invoice.id)
    if token and (not row or row.attempt_token != token or not row.lease_until or row.lease_until <= beijing_now()):
        return {"receipt_generation_status": "waiting_recovery", "receipt_id": row.receipt_id if row else None}
    if row and row.eligible and row.status == "armed":
        row.status = "ready"
    elif row and row.status == "draft" and not row.amount:
        # A successful no-payment submission ends first-payment enrollment.
        # Future funds use manual registration, never a second automatic intent.
        row.eligible = 0
    return {"receipt_generation_status": row.status if row else "not_applicable",
            "receipt_id": row.receipt_id if row else None}


def release_rejected(db, invoice, token=None):
    row = get_intent(db, invoice.id)
    if token and (not row or row.attempt_token != token):
        return
    if row and row.status == "armed" and not invoice.xiaoman_order_id and invoice.sync_status != "sync_uncertain":
        row.status = "draft"


def guard_edit(db, invoice, body, *, receipt_rows=None):
    row = get_intent(db, invoice.id)
    if row and (row.attempt_token or row.status == "ready" or invoice.sync_status == "sync_uncertain"):
        raise ValueError("订单回款正在处理或等待恢复，暂不能编辑")
    local = db.query(Receipt).filter(Receipt.invoice_id == invoice.id, Receipt.status == "active").count()
    # A local editor can supply freshly verified rows bound to the rechecked PI.
    # Local receipts and intent are still read inside this final transaction.
    rows = receipt_rows if receipt_rows is not None else (remote.order_receipts(db, invoice.xiaoman_order_id) if invoice.xiaoman_order_id else [])
    snapshot = {"rows": rows}
    if local or snapshot["rows"] or (row and row.status in {"armed", "converted"}):
        if body.customer_id != invoice.customer_id or body.currency != invoice.currency or body.order_type != invoice.order_type:
            raise ValueError("已有回款的订单不能更换客户、币种或类型")
    if local or snapshot["rows"] or (row and row.status == "armed"):
        registered = Decimal(balance.calculate(db, invoice, snapshot)["registered_amount"])
        return Decimal(0) if invoice.order_type == "presale" else registered
    return Decimal("0")



def guard_fee_basis(db, invoice, previous):
    if previous == (invoice.total_amount, invoice.surcharge_amount):
        return
    pending = db.query(Receipt.id).filter(Receipt.invoice_id == invoice.id,
        Receipt.status == "active", Receipt.sync_status != "synced").first()
    if pending:
        raise ValueError("存在待处理回款，不能更改订单总额或手续费，请先处理或作废原回款")


def guard_delete(db, invoice):
    if db.query(Receipt.id).filter(Receipt.invoice_id == invoice.id).first():
        raise ValueError("存在回款记录的订单不允许删除")
    row = get_intent(db, invoice.id)
    if row and row.status != "draft":
        raise ValueError("订单回款意图等待恢复，不允许删除")
    from app.receipt.models import ReceiptAttachment
    db.query(ReceiptAttachment).filter(ReceiptAttachment.invoice_id == invoice.id).update({"invoice_id": None})
    if row:
        db.delete(row)


def describe(db, invoice):
    row = get_intent(db, invoice.id)
    if not row:
        return None
    current = submitted_record(db, row)
    return {"amount": str(current.amount) if current.amount is not None else None,
            "purpose": getattr(current, "purpose", None) or ("presale_deposit" if invoice.order_type == "presale" else "ordinary"),
            "bank_charge": str(current.bank_charge) if getattr(current, "bank_charge", None) is not None else None,
            "collection_date": current.collection_date, "payment_type": current.payment_type,
            "remark": current.remark or "", "attachment_ids": current.attachment_ids,
            "status": row.status, "eligible": bool(row.eligible), "receipt_id": row.receipt_id,
            "last_error": current.last_error,
            "receipt_status": current.status if row.status == "converted" else None,
            "receipt_sync_status": current.sync_status if row.status == "converted" else None,
            "receipt_version": current.version if row.status == "converted" else None}
