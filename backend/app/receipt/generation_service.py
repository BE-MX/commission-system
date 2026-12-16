"""Automatic receipts with separate explicit and scheduler actor policies.

The scheduler pins the original intent registrant across evidence collection.
Explicit callers select the actor and own the final commit.
"""
from dataclasses import dataclass
import hashlib
import json
from fastapi import HTTPException
from sqlalchemy import event, or_, select
from sqlalchemy.exc import SQLAlchemyError
from app.core.storage.cos import StorageError
from app.core.time import beijing_now
from app.invoice import okki_client
from app.invoice.edit_authority import lock_document
from app.invoice.models import InvoiceItem
from app.invoice.settlement_models import BatchAttachment,ReceiptBatch
from app.portal.authority import lock_authority, sync_lock_step
from app.portal.errors import PortalError,TransactionBusy
from app.portal.models import Conversion,OrderRequest
from app.receipt import access,attachments,authority,balance,edit_service,fees,remote,retry_service,service
from app.receipt.models import Receipt,ReceiptAttachment,ReceiptIntent,ReceiptLog
from app.receipt.schemas import ReceiptFields
from app.semifinished.models import InvoiceAllocation


def _keys(invoice_id):
    return f'auto_invoice_{invoice_id}',f'invoice:{invoice_id}:initial'


def _rows(db,model,predicate):
    return db.scalars(select(model).where(predicate).order_by(*model.__table__.primary_key.columns)
        .with_for_update().execution_options(populate_existing=True)).all()


def _authorize(db,invoice_id,actor):
    authority.fresh_boundary(db)
    try:
        with sync_lock_step(db, invoice_id, "receipt_explicit"):
            lock_authority(db,force=True)
        current=authority.current_user(db,{'sub':actor},'receipt:write')
        invoice=lock_document(db,invoice_id,force=True)
        access.ensure_invoice(db,invoice,current)
        intent=db.scalar(select(ReceiptIntent).where(ReceiptIntent.invoice_id==invoice.id)
            .with_for_update().execution_options(populate_existing=True))
        if intent is None:
            raise HTTPException(404,'自动回款意向不存在')
        request_key,auto_key=_keys(invoice.id)
        # Reject foreign key collisions without locking or exposing their objects.
        locators=db.execute(select(Receipt.id,Receipt.invoice_id).where(
            or_(Receipt.request_key==request_key,Receipt.auto_key==auto_key))).all()
        if any(row.invoice_id!=invoice.id for row in locators):
            raise HTTPException(409,'自动回款标识关联异常，请核对原单')
        receipts=_rows(db,Receipt,Receipt.invoice_id==invoice.id)
        existing=[row for row in receipts if row.request_key==request_key or row.auto_key==auto_key]
        if intent.status=='converted':
            row=next((row for row in receipts if row.id==intent.receipt_id),None)
            if (row is None or len(existing)!=1 or existing[0].id!=row.id or row.source!='auto'
                    or row.auto_key!=auto_key or row.request_key!=request_key
                    or row.created_by!=access.user_id(current) or row.request_hash!=request_key
                    or row.currency!=invoice.currency or row.customer_id!=invoice.customer_id
                    or intent.currency!=row.currency or intent.customer_id!=row.customer_id):
                raise HTTPException(409,'自动回款原结果关联异常，请人工核对')
            return invoice,intent,current,row
        if intent.receipt_id is not None or existing:
            raise HTTPException(409,'自动回款意向与原结果不一致，请人工核对')
        return invoice,intent,current,None
    except TransactionBusy:
        raise
    except PortalError as error:
        raise HTTPException(error.status,'自动回款授权暂不可用',
            headers={'Cache-Control':'private, no-store','Pragma':'no-cache'}) from None
    except SQLAlchemyError as error:
        authority.unavailable(error)


def _fields(db,invoice,intent):
    if intent.status!='ready' or not intent.eligible:
        return None
    if invoice.status in {'cancel_pending','cancelled'} or invoice.linked_sync_id:
        return None
    service.ensure_order_ready(db,invoice,current=True)
    if (intent.attempt_token or intent.lease_until or intent.currency!=invoice.currency
            or intent.customer_id!=invoice.customer_id):
        raise HTTPException(409,'自动回款意向身份或执行状态异常，请核对原单')
    return ReceiptFields(amount=intent.amount,collection_date=intent.collection_date,
        payment_type=intent.payment_type,attachment_ids=intent.attachment_ids,remark=intent.remark or '',
        bank_charge=intent.bank_charge or 0,
        purpose=intent.purpose or ('presale_deposit' if invoice.order_type=='presale' else 'ordinary'))


def _capture(db,invoice,intent,fields,actor):
    receipts=_rows(db,Receipt,Receipt.invoice_id==invoice.id)
    allocations=_rows(db,InvoiceAllocation,InvoiceAllocation.invoice_id==invoice.id)
    items=_rows(db,InvoiceItem,InvoiceItem.invoice_id==invoice.id)
    conversions=_rows(db,Conversion,Conversion.invoice_id==invoice.id)
    requests=_rows(db,OrderRequest,OrderRequest.id.in_({row.request_id for row in conversions}))
    logs=_rows(db,ReceiptLog,ReceiptLog.receipt_id.in_({row.id for row in receipts}))
    batches=_rows(db,ReceiptBatch,ReceiptBatch.id.in_({row.batch_id for row in receipts if row.batch_id}))
    batch_proofs=_rows(db,BatchAttachment,BatchAttachment.batch_id.in_({row.id for row in batches}))
    proof_rows=_rows(db,ReceiptAttachment,or_(ReceiptAttachment.receipt_id.in_({row.id for row in receipts}),
        ReceiptAttachment.id.in_(fields.attachment_ids)))
    files=attachments.capture_binding(db,fields.attachment_ids,actor,invoice.id,None)
    participants=((invoice.__class__,[invoice]),(ReceiptIntent,[intent]),(InvoiceItem,items),
        (Receipt,receipts),(InvoiceAllocation,allocations),(Conversion,conversions),(OrderRequest,requests),
        (ReceiptLog,logs),(ReceiptBatch,batches),(BatchAttachment,batch_proofs),(ReceiptAttachment,proof_rows))
    values=[[model.__tablename__,[[getattr(row,column.name) for column in model.__table__.columns]
        for row in rows]] for model,rows in participants]
    binding=hashlib.sha256(json.dumps(values,sort_keys=True,default=str).encode()).hexdigest()
    target=edit_service.OrderTarget(invoice.id,invoice.xiaoman_order_id,invoice.customer_id,invoice.currency,
        invoice.total_amount,invoice.surcharge_amount)
    return binding,target,files


def _consistent(order,fee):
    if order.binding!=fee.binding or {identity:remote.money(amount)
            for identity,_,amount,_ in order.rows}!={identity:value for identity,value,_ in fee.rows}:
        raise ValueError('余额与手续费证据已变化，请重新核验')


def generate(db,invoice_id,actor):
    """Use a caller-selected explicit identity; never infer permission from created_by."""
    invoice,intent,current,existing=_authorize(db,invoice_id,actor)
    if existing is not None:
        return existing
    fields=_fields(db,invoice,intent)
    if fields is None:
        return None
    original_actor=access.user_id(current)
    expected,target,files=_capture(db,invoice,intent,fields,original_actor)
    db.commit()  # Read-only capture: end every authority/lineage/financial/file lock.
    try:
        order=edit_service._evidence(db,target)
        fee=fees.read_evidence(db,order.binding)
        _consistent(order,fee)
        proofs=attachments.verify_storage(files)
        db.commit()  # Provider token/cache work only; no commercial mutation.
    except (ValueError,okki_client.OkkiApiError,SQLAlchemyError,OSError,StorageError,HTTPException) as error:
        retry_service._unavailable(error,message='自动回款证据暂不可用，请核对原意向')
    finally:
        transaction=db.get_transaction()
        if transaction is not None and not transaction.is_active:
            db.close()
        else:
            db.rollback()
        db.expire_all()
    invoice,intent,current,existing=_authorize(db,invoice_id,original_actor)
    if existing is not None:
        return existing  # A correctly associated concurrent conversion wins; never create twice.
    fields=_fields(db,invoice,intent)
    if fields is None:
        raise HTTPException(409,'自动回款意向在核验期间已变化，请重新读取')
    actual,_,final_files=_capture(db,invoice,intent,fields,original_actor)
    if actual!=expected or final_files!=proofs.bindings:
        raise HTTPException(409,'自动回款关联在核验期间已变化，请重新读取')
    if fields.payment_type not in order.payment_types:
        raise ValueError('请选择有效的小满回款方式')
    summary=balance.calculate(db,invoice,order.snapshot(),exclude_intent=True,current=True)
    if invoice.order_type!='presale':
        balance.ensure_available(summary,fields.amount)
    return _convert(db,invoice,intent,fields,original_actor,fee,proofs)


def _convert(db,invoice,intent,fields,original_actor,fee,proofs):
    charge=(intent.bank_charge if invoice.order_type=='presale' and intent.bank_charge is not None
        else fees.calculate(db,invoice,fields.amount,fee,current=True))
    fields=fields.model_copy(update={'bank_charge':charge})
    if invoice.order_type=='presale':
        net=fields.amount-charge
        if net<=0:
            raise ValueError('预售收款扣除银行手续费后的净额必须大于零')
    request_key,_=_keys(invoice.id)
    row=service._make_row(db,invoice,fields,original_actor,request_key,request_key,source='auto')
    attachments.bind_verified(db,row.attachment_ids,original_actor,invoice.id,row.id,proofs)
    service.log(db,row,'created','订单完整同步后自动创建',original_actor)
    intent.status,intent.receipt_id='converted',row.id
    intent.last_error=None
    db.flush()  # Caller commit includes the receipt, intent, proof links and exactly one log.
    return row


@dataclass
class ScheduledAttempt:
    queued: tuple | None = None
    epoch: int | None = None
    original: str | None = None
    binding: str | None = None
    step: str = "capture"


def _identity(*rows):
    values = [[getattr(row, column.name) for column in row.__table__.columns]
              for row in rows]
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def queued_intents(db, ids):
    """Pin the exact ready rows seen by the queue before any authority lock can fail."""
    rows = db.scalars(select(ReceiptIntent).where(
        ReceiptIntent.invoice_id.in_(ids), ReceiptIntent.status == "ready"
    ).execution_options(populate_existing=True))
    return {row.invoice_id: (row.id, _identity(row)) for row in rows}


def _lock_scheduled(db, invoice_id, attempt):
    from app.invoice import legacy_sending

    authority.fresh_boundary(db)
    with sync_lock_step(db, invoice_id, "receipt_" + attempt.step):
        if attempt.step == "failure":
            # The platform gate starts with UPDATE, so reserve its row without waiting first.
            from app.commerce_transition.models import PlatformPolicy
            lock_authority(db, force=True)
            db.scalar(select(PlatformPolicy.id).where(PlatformPolicy.id == 1).with_for_update(nowait=True))
        route = legacy_sending.authorize(db, invoice_id, attempt.epoch)
    invoice = lock_document(db, invoice_id, force=True)
    intent = db.scalar(select(ReceiptIntent).where(ReceiptIntent.invoice_id == invoice_id)
                       .with_for_update().execution_options(populate_existing=True))
    if not invoice or not intent or intent.status != "ready" or not intent.eligible:
        return None
    if invoice.status in {"cancel_pending", "cancelled"} or invoice.linked_sync_id:
        return None
    if attempt.original is None:
        attempt.epoch = route.epoch
        attempt.original = _identity(invoice, intent)
    elif attempt.original != _identity(invoice, intent):
        raise HTTPException(409, "自动回款关联在核验期间已变化，请重新读取")
    return invoice, intent


def _nowait_failure_reads(state):
    # Apply NOWAIT to the existing locked reads in the route and binding checks only.
    if state.is_select and getattr(state.statement, "_for_update_arg", None) is not None:
        state.statement = state.statement.with_for_update(nowait=True)


def _failure_target(db, invoice_id, attempt):
    if attempt.original is None:
        # A failed initial gate grants no business authority. Lock only the original
        # intent for a diagnostic, never re-enter generation or change a reservation.
        if not attempt.queued:
            return None
        identity, expected = attempt.queued
        intent = db.scalar(select(ReceiptIntent).where(
            ReceiptIntent.id == identity, ReceiptIntent.invoice_id == invoice_id,
            ReceiptIntent.status == "ready").with_for_update(nowait=True)
            .execution_options(populate_existing=True))
        if intent and intent.eligible and _identity(intent) == expected:
            return intent
        return None

    event.listen(db, "do_orm_execute", _nowait_failure_reads)
    try:
        locked = _lock_scheduled(db, invoice_id, attempt)
        if not locked:
            return None
        invoice, intent = locked
        if attempt.binding is not None:
            fields = _fields(db, invoice, intent)
            actual, _, _ = _capture(db, invoice, intent, fields, intent.created_by)
            if actual != attempt.binding:
                return None
        return intent
    finally:
        event.remove(db, "do_orm_execute", _nowait_failure_reads)


def record_failure(db, invoice_id, attempt, reason):
    """After rollback, only the unchanged ready reservation may receive an error."""
    attempt.step = "failure"
    intent = _failure_target(db, invoice_id, attempt)
    if (intent is None or intent.receipt_id is not None
            or intent.attempt_token is not None or intent.lease_until is not None):
        db.rollback()
        return
    intent.last_error = reason[:500]
    intent.updated_at = beijing_now()
    db.commit()


def _scheduled_snapshot(db, invoice_id, attempt):
    locked = _lock_scheduled(db, invoice_id, attempt)
    if not locked:
        return None
    invoice, intent = locked
    # The scheduler transfers the reservation. Only the actual sender needs live grants.
    actor = intent.created_by
    if actor is None:
        raise HTTPException(409, "自动回款缺少原登记人")
    fields = _fields(db, invoice, intent)
    if fields is None:
        return None
    request_key, auto_key = _keys(invoice_id)
    collision = db.scalar(select(Receipt.id).where(or_(
        Receipt.request_key == request_key, Receipt.auto_key == auto_key,
        (Receipt.invoice_id == invoice_id) & (Receipt.source == "auto"))).limit(1))
    if intent.receipt_id is not None or collision is not None:
        raise HTTPException(409, "自动回款意向与原结果不一致，请人工核对")
    binding, _, files = _capture(db, invoice, intent, fields, actor)
    return invoice, intent, fields, actor, binding, files


def generate_scheduled(db, invoice_id, attempt):
    initial = _scheduled_snapshot(db, invoice_id, attempt)
    if not initial:
        db.rollback()
        return
    invoice, intent, _, actor, attempt.binding, files = initial
    needs_fee = invoice.order_type != "presale" or intent.bank_charge is None
    target = tuple(remote.invoice_binding(invoice))
    db.commit()
    attempt.step = "proofs"
    proofs = attachments.verify_storage(files)
    fee = None
    if needs_fee:
        attempt.step = "fees"
        with remote.FeeReadSession(bind=db.get_bind()) as provider:
            fee = fees.read_evidence(provider, target)
    attempt.step = "convert"
    final = _scheduled_snapshot(db, invoice_id, attempt)
    if not final:
        db.rollback()
        return
    invoice, intent, fields, _, actual, current_files = final
    if actual != attempt.binding or current_files != proofs.bindings:
        raise HTTPException(409, "自动回款关联在核验期间已变化，请重新读取")
    if invoice.order_type != "presale":
        rows = [{"cash_collection_id": identity, "currency": invoice.currency, "amount": value}
                for identity, value, _ in fee.rows]
        summary = balance.calculate(db, invoice, {"rows": rows}, exclude_intent=True, current=True)
        balance.ensure_available(summary, fields.amount)
    _convert(db, invoice, intent, fields, actor, fee, proofs)
    db.commit()
