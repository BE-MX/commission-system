"""Receipt scope is the invoice salesperson, unless receipt read-all is granted."""
from fastapi import HTTPException
from sqlalchemy import and_, or_, select

from app.invoice.delegation_service import can_access_invoice, receipt_grant_exists
from app.invoice.models import Invoice
from app.receipt.models import Receipt


def user_id(user):
    return int(user.get("id") or user["sub"])


def all_access(user):
    return "super_admin" in user.get("roles", []) or "receipt:read_all" in user.get("permissions", [])


def in_scope(invoice, user):
    return all_access(user) or invoice.sales_user_id == user_id(user)


def _registration_filter(actor_id):
    return and_(
        Invoice.created_by == actor_id,
        Invoice.sales_user_id != actor_id,
        Invoice.transaction_mode == "legacy",
        Invoice.order_type.in_(("stock", "production")),
        Invoice.status != "deleted",
        receipt_grant_exists(actor_id, Invoice.sales_user_id),
    )


def can_register_as_delegate(db, invoice, user):
    if invoice is None or "receipt:write" not in user.get("permissions", ()):
        return False
    return db.scalar(select(Invoice.id).where(
        Invoice.id == invoice.id, _registration_filter(user_id(user)),
    )) is not None


def ensure_registration(db, invoice, user, *, purpose):
    if invoice is not None and in_scope(invoice, user):
        return
    if purpose == "ordinary" and can_register_as_delegate(db, invoice, user):
        return
    ensure_invoice(db, invoice, user)


def is_single_manual_receipt(receipt):
    return (receipt.source == "manual" and receipt.purpose == "ordinary"
            and receipt.batch_id is None and receipt.receivable_id is None)


def ensure_receipt(db, invoice, receipt, user):
    if is_single_manual_receipt(receipt) and receipt.created_by == user_id(user):
        ensure_registration(db, invoice, user, purpose=receipt.purpose)
        return
    ensure_invoice(db, invoice, user)


def receipt_list_scope(query, user):
    if all_access(user):
        return query
    actor = user_id(user)
    owned = Invoice.sales_user_id == actor
    if "receipt:write" not in user.get("permissions", ()):
        return query.filter(owned)
    return query.filter(or_(owned, and_(
        Receipt.created_by == actor,
        Receipt.source == "manual",
        Receipt.purpose == "ordinary",
        Receipt.batch_id.is_(None),
        Receipt.receivable_id.is_(None),
        _registration_filter(actor),
    )))


def scope(query, db, user):
    if all_access(user):
        return query
    return query.filter(Invoice.sales_user_id == user_id(user))


def ensure_invoice(db, invoice, user, *, invoice_context=False):
    if invoice is None:
        raise HTTPException(404, "订单或回款单不存在")
    if invoice_context:
        # Unsynchronized invoice evidence still follows the invoice editor's
        # delegation policy, never the scope of an already-created receipt.
        allowed = ("super_admin" in user.get("roles", [])
                   or "invoice:read_all" in user.get("permissions", [])
                   or can_access_invoice(db, user_id(user), invoice))
    else:
        allowed = in_scope(invoice, user)
    if not allowed:
        raise HTTPException(404, "订单或回款单不存在")
