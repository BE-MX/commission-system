"""Prove a strict original binding plus newly settled manual receipts, per request."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from app.core.time import to_beijing_naive
from app.invoice import legacy_sending
from app.receipt import balance, deletion_service, remote, service, sync_service
from app.receipt.models import Receipt
from app.shipping_inspection import outbound_binding as bindings, outbound_facts as facts
from app.shipping_inspection import outbound_prepare as prepare, outbound_sync_plan as plans
from app.shipping_inspection import outbound_sync_state as state

_verified = ContextVar('verified_outbound_receipt_additions', default=None)


def matches(attempt, current):
    """A successful check authorizes only this request's exact complete snapshot."""
    return _verified.get() == (attempt.data['binding_fingerprint'], attempt.data['plan_fingerprint'], current)


def _capture(db, record, user, warehouse):
    actor = prepare.current(db, user, warehouse)
    original = prepare.mirror(db, record, actor, warehouse)
    invoice, event, business, _, local = prepare.capture(db, original, actor, executing=True)
    if event is None or event.action != 'sync_uncertain' or (event.payload or {}).get('protocol') != 1:
        return None
    attempt = facts.load(db, event)
    if attempt.data['warehouse'] and not warehouse:
        prepare.reject(409, '原仓库出库任务已变化，请重新读取')
    current = bindings.fingerprint(business, bindings.version(attempt.data['plan']))
    if current == attempt.data['binding_fingerprint'] or bindings.version(attempt.data['plan']) != 2:
        return None
    chain = facts.chain(db, attempt)
    if (original != attempt.data['record'] or not attempt.data.get('authority_epoch')
            or event.operator_user_id != attempt.data['actor_id'] or event.source != attempt.data['source']
            or (event.result or {}).get('started_at') != attempt.data['started_at']
            or any(facts.get(db, facts.FACT, item.nonce) is None
                   or facts.get(db, facts.FACT, item.nonce).result.get('result_class') != 'accepted' for item in chain)):
        return None
    legacy_sending.authorize(db, invoice, attempt.data['authority_epoch'])
    started = to_beijing_naive(datetime.fromisoformat(chain[-1].data['started_at']))
    rows = db.scalars(select(Receipt).where(Receipt.invoice_id == invoice.id,
        Receipt.created_at > started).order_by(Receipt.id).with_for_update()
        .execution_options(populate_existing=True)).all()
    added = [row for row in rows if row.source == 'manual' and row.purpose == 'ordinary'
        and row.status == 'active' and row.sync_status == 'synced' and row.send_phase == 'verified'
        and row.collect_status == 1 and row.xiaoman_receipt_id and not row.attachment_ids
        and row.batch_id is None and row.receivable_id is None
        and not row.reversed_amount and not row.reversed_bank_charge
        and row.customer_id == invoice.customer_id and row.currency == invoice.currency
        and row.xiaoman_order_id == invoice.xiaoman_order_id and not deletion_service.pending(db, row)]
    if not added:
        return None
    ids = {row.id for row in added}
    # Reconstruct the exact old digest, never a new digest that simply ignores funds.
    projected = list(deepcopy(business))
    order = list(projected[3])
    dependencies = list(order[3])
    id_index = [column.name for column in Receipt.__table__.columns
                if column.name not in {'created_at', 'updated_at'}].index('id')
    dependencies[0] = tuple(row for row in dependencies[0] if row[id_index] not in ids)
    order[3] = tuple(dependencies)
    projected[3] = tuple(order)
    if bindings.fingerprint(tuple(projected), 2) != attempt.data['binding_fingerprint']:
        return None
    for row in added:
        service.ensure_result_identity(db, row, row.xiaoman_receipt_id)
    receipts = [SimpleNamespace(**{column.name: deepcopy(getattr(row, column.name))
        for column in Receipt.__table__.columns}) for row in added]
    return dict(actor=actor['id'], attempt=attempt, binding=current, business=business,
        event=prepare.row_state(event), local=local, receipts=receipts,
        original_facts=tuple((item.nonce, facts.fingerprint(db, item, include_reads=False)) for item in chain))


def _read(db, captured):
    from app.invoice.outbound_followup_execution import read_order
    from app.shipping_inspection import outbound_sync_service as sync
    attempt, local = captured['attempt'], captured['local']
    plan = attempt.data['plan']
    order = read_order(db, local['dto'], local['products'])
    if not plans.orders_match(order, plan['order']):
        prepare.reject(409, '原订单商业资料已变化，不能继续原出库任务')
    related = sync.linked_outbound_service.find_related(db, order)
    identity = str(attempt.data['record']['outbound_invoice_id'])
    if (not isinstance(related, list) or len(related) != 1 or not isinstance(related[0], dict)
            or str(related[0].get('outbound_invoice_id')) != identity):
        prepare.reject(409, '原出库关联已变化，不能继续原任务')
    outbound = prepare.read_outbound(db, identity)
    try:
        plans.verify(plan['before'], outbound, plan)
    except ValueError:
        missing = plans.missing_only(plan['before'], outbound, plan)
        prior = attempt.data['repair_step']
        if prior and (prior['order_record_id'] in missing or len(missing) >= prior['missing_before']):
            prepare.reject(409, '原补齐明细仍未出现，禁止重复推送')
    snapshot = remote.order_snapshot(db, local['dto'], detail=order)
    details = []
    for row in captured['receipts']:
        listed = [item for item in snapshot['rows']
                  if str(item.get('cash_collection_id')) == row.xiaoman_receipt_id]
        if (len(listed) != 1 or listed[0].get('currency') != row.currency
                or remote.money(listed[0].get('amount')) != remote.net_amount(row)
                or str(listed[0].get('collect_status')) != '1'):
            prepare.reject(409, '新增回款的完整索引尚未核验，不能继续原出库任务')
        data = remote.receipt_info(db, row.xiaoman_receipt_id)
        if (not sync_service.matches(row, data) or str(data.get('collect_status')) != '1'
                or str(data.get('cash_collection_id')) != row.xiaoman_receipt_id):
            prepare.reject(409, '新增回款尚未完整核验，不能继续原出库任务')
        details.append(plans.digest(data))
    if (prepare.read_outbound(db, identity) != outbound
            or not plans.orders_match(read_order(db, local['dto'], local['products']), order)):
        prepare.reject(409, '核对期间原订单或出库已变化，请重新读取')
    return snapshot, plans.digest([order, outbound, details, snapshot])


@contextmanager
def verified_additions(db, record, user, warehouse):
    token = _verified.set(None)
    try:
        if db.in_transaction() or db.new or db.dirty or db.deleted:
            prepare.reject(409, '出库授权必须从新事务开始，请重新读取')
        record_id = record['outbound_record_id'] if isinstance(record, dict) else record
        prior = facts.get(db, state.SCOPE, str(record_id))
        eligible = prior is not None and prior.action == 'sync_uncertain' and (prior.payload or {}).get('protocol') == 1
        if eligible and not warehouse:
            # The unlocked hint may only strengthen access. Both locked captures verify the actual attempt.
            nonce = prior.payload.get('send_nonce')
            start = facts.get(db, facts.START, nonce) if isinstance(nonce, str) else None
            warehouse = bool(start and (start.payload or {}).get('warehouse'))
        db.rollback(); db.expire_all()
        if not eligible:
            yield
            return
        captured = _capture(db, record, user, warehouse)
        db.rollback(); db.expire_all()
        if captured is not None:
            snapshot, evidence = _read(db, captured)  # No authority/document locks across provider GETs.
            db.rollback(); db.expire_all()
            current = _capture(db, record, user, warehouse)
            if current != captured:
                prepare.reject(409, '核对期间订单、回款或原出库任务已变化，请重新读取')
            # capture owns the current invoice and receipt locks; calculate only from the fresh read evidence.
            from app.invoice.models import Invoice
            invoice = db.get(Invoice, current['attempt'].data['invoice_id'])
            balance.calculate(db, invoice, snapshot, current=True)
            attempt = current['attempt']
            facts.append(db, facts.RECEIPT_REVIEW, str(uuid4()), attempt, facts.identity(attempt),
                {'original_binding': attempt.data['binding_fingerprint'], 'current_binding': current['binding'],
                 'receipt_ids': [row.id for row in current['receipts']], 'evidence_fingerprint': evidence,
                 'verified_by': current['actor']})
            db.commit(); db.expire_all()
            _verified.set((attempt.data['binding_fingerprint'], attempt.data['plan_fingerprint'], current['binding']))
        yield
    finally:
        _verified.reset(token)
