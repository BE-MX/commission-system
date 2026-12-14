"""Preview-bound local customer correction. No OKKI mutation or queue creation."""
from datetime import timedelta
import json
import logging
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import event

from app.core.time import beijing_now
from app.invoice import customer_reconcile_scope as scope, customer_reconcile_evidence as evidence
from app.invoice import customer_reconcile_photos as photos
from app.invoice.models import CustomerProfile, InvoiceCommerceEvent, InvoiceSyncLog
from app.receipt.models import ReceiptLog
from app.shipping_inspection.outbound_sync_plan import digest

logger = logging.getLogger(__name__)
LABELS = {'customer_id': '客户编号', 'customer_name': '客户名称', 'customer_grade': '客户等级',
          'contact_name': '联系人', 'contact_phone': '电话', 'contact_email': '邮箱', 'delivery_address': '收货地址'}
PREVIEW = 'customer_preview'
APPLY = 'customer_reconcile'
LIFETIME = timedelta(minutes=5)


def _commit(db):
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.warning('Customer reconciliation commit failed')
        print('[customer-reconcile] commit failed', flush=True)
        raise


def _event(db, key):
    return db.query(InvoiceCommerceEvent).filter_by(request_key=key).populate_existing().with_for_update().one_or_none()


def _check_preview(row, identity, actor):
    if row is None or row.action != PREVIEW or row.invoice_id != identity or row.created_by != actor:
        raise HTTPException(409, '确认已失效，请重新预览')
    age = beijing_now() - row.created_at
    if age < timedelta(0) or age > LIFETIME:
        raise HTTPException(409, '预览已过期，请重新预览')


def _final_transaction(db, transaction, connection):
    # Set only the transaction about to start, before authority/table reads.
    # START consumes the one-shot policy even if authorization then rejects.
    # COMMIT/ROLLBACK restores RC/RR without changing SESSION or pool policy.
    if connection.dialect.name == 'mysql':
        connection.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        connection.exec_driver_sql('START TRANSACTION')


def _read(db, identity, user, *, token=None):
    state = scope.capture(db, identity, user)
    if token:
        preview = _event(db, 'customer-preview:' + token)
        applied = _event(db, 'customer-apply:' + token)
        if applied:
            if (preview is None or preview.created_by != state.actor['id'] or preview.invoice_id != identity
                    or applied.invoice_id != identity or applied.created_by != state.actor['id'] or applied.action != APPLY):
                raise HTTPException(409, '确认不属于当前订单或操作人')
            result = {**applied.payload['result'], 'replayed': True}
            db.rollback()
            return None, None, None, result
        _check_preview(preview, identity, state.actor['id'])
        if preview.payload['local_hash'] != state.fingerprint:
            raise HTTPException(409, '本单资料已变化，请重新预览')
    expected, target = state.fingerprint, state.local
    db.rollback()  # Release authority and all document locks before provider I/O.
    try:
        live = evidence.read(db, target)
    finally:
        db.rollback()
        db.expire_all()
    # RC cannot lock a missing customer primary key. Install a session-local
    # begin listener so the fresh-transaction authorization guard still runs
    # before opening this final local RR transaction; never across GETs.
    event.listen(db, 'after_begin', _final_transaction)
    try:
        current = scope.capture(db, identity, user)
    finally:
        event.remove(db, 'after_begin', _final_transaction)
    if current.fingerprint != expected:
        raise HTTPException(409, '核对期间资料已变化，请重新预览')
    # Target identity comes only from the authorized original OKKI documents.
    # Lock its trusted grade in the final local transaction, never across GETs.
    profile = db.query(CustomerProfile).filter_by(customer_id=live['fields']['customer_id']).populate_existing().with_for_update().one_or_none()
    live['fields']['customer_grade'] = profile.customer_grade if profile else None
    live['grade_snapshot'] = {'exists': profile is not None, 'grade': live['fields']['customer_grade']}
    photo_result = scope.photo_plan(current, live)
    return current, live, photo_result, None


def _fingerprint(state, live, photo_result):
    return digest({'local': state.fingerprint, 'live': live, 'photos': photo_result})


def preview(db, identity, user):
    state, live, photo_result, _ = _read(db, identity, user)
    token = uuid4().hex
    now = beijing_now()
    fields = [{'field': key, 'label': LABELS[key], 'before': getattr(state.invoice, key), 'after': value,
               'cleared': value is None and bool(getattr(state.invoice, key))}
              for key, value in live['fields'].items() if getattr(state.invoice, key) != value]
    result = {'confirmation': token, 'expires_at': str(now + LIFETIME), 'invoice_id': identity,
              'invoice_no': state.invoice.invoice_no, 'order_no': state.local['order_no'],
              'outbound_no': state.local['outbound_no'],
              'receipt_nos': [row.receipt_no for row in state.receipts], 'fields': fields,
              'photos': {key: photo_result[key] for key in ('mode', 'message')},
              'message': '仅更新方舟客户资料；原编号、金额、凭证和业务员保留'}
    # Only digests and object IDs are persisted. Contact values never enter audit.
    db.add(InvoiceCommerceEvent(invoice_id=identity, request_key='customer-preview:' + token,
        request_hash=_fingerprint(state, live, photo_result), action=PREVIEW,
        payload={'local_hash': state.fingerprint, 'source': 'okki_live_get'}, created_by=state.actor['id'], created_at=now))
    _commit(db)
    return result


def confirm(db, identity, user, token):
    state, live, photo_result, replay = _read(db, identity, user, token=token)
    if replay is not None:
        return replay
    preview_row = _event(db, 'customer-preview:' + token)
    _check_preview(preview_row, identity, state.actor['id'])
    # A second confirmer may have completed while this request was doing GETs.
    applied = _event(db, 'customer-apply:' + token)
    if applied:
        result = {**applied.payload['result'], 'replayed': True}
        db.rollback()
        return result
    if preview_row.request_hash != _fingerprint(state, live, photo_result):
        raise HTTPException(409, '小满、客户等级或照片资料已变化，请重新预览')
    invoice, actor = state.invoice, state.actor['id']
    before = {'id': invoice.customer_id, 'name': invoice.customer_name}
    for key, value in live['fields'].items():
        setattr(invoice, key, value)
    invoice.updated_by = actor
    invoice.portal_document_version += 1
    for row in state.receipts:
        row.customer_id = invoice.customer_id
        row.version += 1
        db.add(ReceiptLog(receipt_id=row.id, action=APPLY, created_by=actor,
            message=json.dumps({'source': 'okki_live_get', 'old_customer_id': before['id'],
                                'new_customer_id': invoice.customer_id, 'confirmation': token})))
    for intent in state.intents:
        intent.customer_id = invoice.customer_id
    photos.apply(db, invoice, state.inspection, state.photos, state.event, photo_result, live['outbound'], actor)
    result = {'invoice_id': identity, 'message': '客户资料已校准', 'photos': photo_result['message'], 'replayed': False}
    audit = {'source': 'okki_live_get', 'old_customer': before,
             'new_customer': {'id': invoice.customer_id, 'name': invoice.customer_name},
             'order_id': state.local['order_id'], 'order_no': state.local['order_no'],
             'order_no_source': 'invoice' if invoice.xiaoman_order_no else 'mirror',
             'receipt_ids': [row.id for row in state.receipts],
             'outbound_id': state.local['outbound_id'], 'inspection_id': state.inspection.id if state.inspection else None,
             'changed_fields': list(live['fields']), 'photo_mode': photo_result['mode'], 'result': result}
    db.add(InvoiceCommerceEvent(invoice_id=identity, request_key='customer-apply:' + token,
        request_hash=preview_row.request_hash, action=APPLY, payload=audit, created_by=actor))
    db.add(InvoiceSyncLog(invoice_id=identity, action='customer_align', success=1,
                          request_digest=json.dumps(audit, ensure_ascii=False), operator_id=actor))
    _commit(db)
    return result
