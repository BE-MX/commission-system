"""Actual payment generation, transport adapters, durable sends and automatic read-back."""
import hashlib
import json
from datetime import timedelta

import httpx
import pytest

from app.commerce_transition.models import SendingClaim, ClaimEvidence
from app.core.config import get_settings
from app.core.time import beijing_now
from app.invoice import okki_client, order_sync_queue as queue
from app.invoice.models import OrdinaryOrderSyncTask as Task
from app.receipt import receipt_index, sync_service, recovery
from app.receipt.models import Receipt, ReceiptIntent, ReceiptAttempt
from tests.test_commerce_legacy_transition_sending import ready


def _legacy_hash(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _deliver(db, ready, monkeypatch, *, chinese=False, retry=False, collected=1, shadow=False):
    monkeypatch.setattr(get_settings(), 'COMMERCE_SHADOW_ENABLED', shadow)
    ready.order_type = 'stock'
    kind = '银行转账' if chinese else 'T/T'
    intent = ReceiptIntent(invoice_id=ready.id, created_by=1, eligible=1, status='ready', amount=100,
                           collection_date=ready.invoice_date, payment_type=kind, currency='USD',
                           customer_id='101', attachment_ids=[], remark='首款' if chinese else '')
    db.add(intent)
    db.commit()
    identity, day = ready.id, ready.invoice_date.isoformat()
    db.rollback()
    key = queue.accept(db, identity, {'id': 1})['id']
    task = db.get(Task, key)
    task.attempt_key = 'finished-order'
    task.outcome_binding = task.command_binding
    task.result = dict(ok=True, receipt_generation_status='ready', xiaoman_order_id='2001',
                       outbound_sync={'status': 'pending', 'category': 'inventory_busy'})
    db.commit()
    state = dict(posts=[], collected=collected, timeout=False)

    def get(path, token, **kwargs):
        if path.endswith('/order/info'):
            return dict(order_id='2001', currency='USD', company_id='101', amount=100, exchange_rate='7.123')
        if path.endswith('/receipt/list'):
            return dict(list=[], totalItem=0)
        if path.endswith('/receipt/types'):
            return [kind]
        if path.endswith('/receipt/fields'):
            return []
        assert path.endswith('/receipt/info')
        if state['timeout']:
            raise TimeoutError()
        return dict(order_id='2001', cash_collection_id='701', cash_collection_no='R701', currency='USD',
                    amount=100, bank_charge=0, real_amount=100, collection_date=day, collect_status=state['collected'])

    def post(url, **kwargs):
        assert not db.in_transaction()
        assert url.endswith('/receipt/push')
        state['posts'].append(kwargs['json'])
        if retry and len(state['posts']) == 1:
            return httpx.Response(401, json={'error': 'access_denied'})
        return httpx.Response(200, json={'code': 200, 'data': {'cash_collection_id': 701, 'cash_collection_no': 'R701'}})

    monkeypatch.setattr(okki_client, '_get_json', get)
    monkeypatch.setattr(httpx, 'post', post)
    assert receipt_index.refresh_background(db)
    sync_service.generate_ready(db)
    assert intent.status == 'converted'
    row = db.get(Receipt, intent.receipt_id)
    sync_service.deliver(db, row.id)
    db.refresh(row)
    assert len(state['posts']) == 1 + int(retry)
    assert row.sync_status == 'synced' and row.send_phase == 'verified'
    return task, row, state


@pytest.mark.parametrize('case', ['unicode', 'auth', 'readback', 'unicode_auth'])
def test_automatic_receipt_real_protocol(db, ready, monkeypatch, case):
    task, row, state = _deliver(db, ready, monkeypatch, chinese='unicode' in case, retry='auth' in case,
                                collected=0 if case == 'readback' else 1)
    claims = db.query(SendingClaim).order_by(SendingClaim.id).all()
    assert all(not (claim.responsibilities.get('command_input') or {}).get('original_payload') for claim in claims)
    if 'unicode' in case:
        assert _legacy_hash(state['posts'][0]) != claims[0].payload_hash
    if 'auth' in case:
        assert [claim.status for claim in claims] == ['failed', 'succeeded']
        assert state['posts'][0] == state['posts'][1]
    if case == 'readback':
        state['timeout'] = True
        row.next_attempt_at = beijing_now() - timedelta(seconds=1)
        db.commit()
        recovery.verify_due(db)
        assert row.send_phase == 'verified' and row.recovery_attempts == 1
        assert queue.execute(db, task.id)['status'] == 'pending'
        state.update(timeout=False, collected=1)
        row.next_attempt_at = beijing_now() - timedelta(seconds=1)
        db.commit()
        recovery.verify_due(db)
        assert row.collect_status == 1
    assert queue._binding(db, ready, task) == task.outcome_binding

    assert len(state['posts']) == 1 + int('auth' in case)
    assert all('receipt_attempt_hash' not in claim.responsibilities
               and claim.payload_hash == db.query(ReceiptAttempt).one().payload_hash
               for claim in claims)


@pytest.mark.parametrize('conflict', [
    'single_payload', 'retry_success_payload', 'old_unicode', 'missing_attempt', 'attempt_hash', 'alternate_key', 'unrelated_order',
    'wrong_amount', 'non_auth_rejection', 'unknown', 'extra_evidence', 'retry_payload',
    'wrong_success', 'failed_verify', 'cross_invoice', 'single_unknown', 'missing_success', 'retry_actor', 'retry_unknown_success',
])
def test_unproven_payment_cannot_authorize_repeat_order(db, ready, monkeypatch, conflict):
    from fastapi import HTTPException
    task, row, state = _deliver(db, ready, monkeypatch, chinese=True,
                                retry=conflict in {'non_auth_rejection', 'unknown', 'extra_evidence',
                                                   'retry_payload', 'retry_success_payload', 'retry_actor', 'retry_unknown_success'})
    claims = db.query(SendingClaim).order_by(SendingClaim.id).all()
    first, success = claims[0], claims[-1]
    refs = dict(success.responsibilities)
    if conflict in {'single_payload', 'retry_success_payload'}:
        assert not (refs.get('command_input') or {}).get('original_payload')
        assert queue._binding(db, ready, task) == task.outcome_binding
        success.payload_hash = 'b' * 64
    elif conflict == 'old_unicode':
        db.query(ReceiptAttempt).one().payload_hash = _legacy_hash(state['posts'][0])
    elif conflict == 'missing_attempt':
        db.delete(db.query(ReceiptAttempt).one())
    elif conflict == 'attempt_hash':
        db.query(ReceiptAttempt).one().payload_hash = 'b' * 64
    elif conflict == 'alternate_key':
        success.request_key += '0'
    elif conflict == 'unrelated_order':
        refs['order_id'] = 'wrong'
    elif conflict == 'wrong_amount':
        refs['amount'] = '101.00'
    elif conflict == 'non_auth_rejection':
        event = db.query(ClaimEvidence).filter_by(claim_id=first.id).one()
        event.evidence = {**event.evidence, 'auth_rejected': False, 'provider_rejected': True}
    elif conflict == 'unknown':
        first.status = 'unknown'
    elif conflict == 'extra_evidence':
        db.add(ClaimEvidence(claim_id=first.id, outcome='unknown', evidence={'transport_outcome': 'unknown'}))
    elif conflict == 'retry_payload':
        first.payload_hash = 'b' * 64
    elif conflict == 'retry_actor':
        first.responsibilities = {**first.responsibilities, 'actor_id': 2}
    elif conflict == 'missing_success':
        db.delete(db.query(ClaimEvidence).one())
    elif conflict in {'retry_unknown_success', 'single_unknown'}:
        db.add(ClaimEvidence(claim_id=success.id, outcome='unknown', evidence={'transport_outcome': 'unknown'}))
    elif conflict == 'wrong_success':
        success.external_id = '702'
    elif conflict == 'failed_verify':
        row.recovery_kind = 'blocked'
        row.sync_status = 'uncertain'
    elif conflict == 'cross_invoice':
        success.invoice_id += 1
    success.responsibilities = refs
    db.commit()
    assert queue._binding(db, ready, task) != task.outcome_binding
    invoice_id, key = ready.id, task.id
    result = queue.execute(db, key)
    assert result['status'] == 'done'
    assert '已同步' in result['message'] and '需核对' in result['message'] and '请勿重复' in result['message']
    assert '请重新同步' not in result['message']
    assert result['result']['outbound_sync']['status'] == 'manual'
    db.rollback()
    assert queue.current(db, invoice_id, {'id': 1})['message'] == result['message']
    with pytest.raises(HTTPException) as stopped:
        queue.accept(db, invoice_id, {'id': 1})
    assert stopped.value.status_code == 409
    assert stopped.value.detail == result['message']
    assert db.query(Task).count() == 1
    assert len(state['posts']) == len(claims)


@pytest.mark.parametrize('case', ['ascii', 'captured', 'changed'])
def test_legacy_proof_and_real_edit(db, ready, monkeypatch, case):
    task, row, state = _deliver(db, ready, monkeypatch, chinese=case != 'ascii', shadow=case == 'captured')
    claim = db.query(SendingClaim).one()
    refs = claim.responsibilities
    db.query(ReceiptAttempt).one().payload_hash = _legacy_hash(state['posts'][0])
    if case == 'captured':
        assert refs['command_input']['original_payload'] == state['posts'][0]
    if case == 'changed':
        ready.invoice_no += '-edited'
    db.commit()
    invoice_id, key = ready.id, task.id
    if case == 'changed':
        assert queue._binding(db, ready, task) != task.outcome_binding
        result = queue.execute(db, key)
        assert result['status'] == 'done' and '后续内容已修改' in result['message']
        db.rollback()
        assert queue.accept(db, invoice_id, {'id': 1})['id'] != key
    else:
        assert queue._binding(db, ready, task) == task.outcome_binding

@pytest.mark.parametrize('restore', [False, True])
def test_missing_proof_visible_only_to_owner_without_rewriting_history(db, ready, monkeypatch, restore):
    from app.invoice.order_sync_status import for_invoices
    task, row, state = _deliver(db, ready, monkeypatch, chinese=True)
    db.query(ReceiptAttempt).one().payload_hash = _legacy_hash(state['posts'][0])
    original = dict(task.result)
    if restore:
        queue._finish_original(db, task, original)
        assert task.result['message'] == queue.RECEIPT_REVIEW
    else:
        task.status, task.active_invoice_id = 'done', None
        task.result = {**original, 'message': '原订单已同步，后续内容已修改，请重新同步当前订单'}
    db.commit()
    saved = dict(task.result)
    owner = {'id': 1, 'permissions': ['invoice:sync', 'invoice:read_all']}
    view = for_invoices(db, [ready], owner)[ready.id]
    assert view['message'] == queue.RECEIPT_REVIEW
    assert view['result']['outbound_sync']['message'] == queue.RECEIPT_REVIEW
    shared = for_invoices(db, [ready], {**owner, 'id': 2})[ready.id]
    assert 'result' not in shared and 'message' not in shared
    db.refresh(task)
    assert task.result == saved and len(state['posts']) == 1


@pytest.mark.parametrize('race', ['unchanged', 'proof', 'taken', 'renewed', 'expired', 'superseded',
                                  'during_proof', 'during_taken', 'during_superseded', 'during_expired',
                                  'during_renewed', 'different_actor', 'during_revoked'])
def test_continuation_rechecks_current_worker_and_payment(db, ready, monkeypatch, race):
    from decimal import Decimal
    from app.invoice import outbound_followup_service as follow, xiaoman_service
    from app.invoice.models import OkkiOutboundTask
    from app.receipt.models import ReceiptAttachment
    from tests.test_invoice_outbound_tasks import _seed_settings, _seed_binding, _stock_item

    _seed_settings(db)
    _seed_binding(db)
    from app.auth.models import ArkUser
    db.get(ArkUser, 1).okki_department_id = 24925
    ready.order_type = 'stock'
    ready.items.append(_stock_item(quantity=2, price_per_piece=Decimal('50'), xiaoman_unique_id='42'))
    db.flush()
    outbound = OkkiOutboundTask(invoice_id=ready.id, order_id='2001', status='waiting_stock')
    db.add(outbound)
    db.commit()
    invoice_id = ready.id
    lines, _, issues, _ = xiaoman_service._build_product_rows(db, ready, xiaoman_service.get_settings_row(db), editing=True)
    assert not issues
    db.rollback()
    key = queue.accept(db, invoice_id, {'id': 1})['id']
    owner = db.get(Task, key)
    owner.run_token, owner.status, owner.attempt_key = 'worker', 'running', 'original'
    owner.lease_until = beijing_now() + timedelta(minutes=10)
    owner.outcome_binding = owner.command_binding
    owner.result = {'ok': True, 'xiaoman_order_id': '2001'}
    db.commit()
    def change(kind):
        if kind == 'proof':
            db.add(ReceiptAttachment(id='new', invoice_id=invoice_id, filename='proof', size=1,
                                     storage_key='key', content_type='image/png', sha256='a'*64, created_by=1))
        if kind == 'taken':
            owner.run_token = 'other'
        if kind == 'renewed':
            owner.lease_until = beijing_now() + timedelta(minutes=15)
        if kind == 'expired':
            owner.lease_until = beijing_now() - timedelta(seconds=1)
        if kind == 'superseded':
            owner.superseded = True
        if kind == 'different_actor':
            owner.created_by = 2
        if kind == 'revoked':
            db.get(ArkUser, 1).is_active = False
        db.commit()

    reads = []
    def get(path, token, **kwargs):
        if path.endswith('/order/info'):
            if not reads and race.startswith('during_'):
                change(race[7:])
            reads.append(path)
            return dict(order_id='2001', currency='USD', company_id='101', amount=100,
                        create_time='2026-12-15', product_list=lines)
        if path.endswith('/outbound/list'):
            return dict(count=0, list=[])
        assert path.endswith('/inventory-list')
        return dict(count=1, list=[dict(sku_id=9001, warehouse_id=follow.DESTINATION_WAREHOUSE_ID,
                                        enable_count=20, disable_flag=0)])
    monkeypatch.setattr(okki_client, '_get_json', get)
    monkeypatch.setattr(okki_client, 'fetch_token', lambda **kw: ('isolated', None))
    change(race)
    from types import SimpleNamespace
    if race == 'during_revoked':
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as denied:
            follow.safely_run(db, SimpleNamespace(id=invoice_id), {'id': 1},
                              force_authority=True, continuation=(key, 'worker'))
        assert denied.value.status_code == 403
        assert outbound.status == 'waiting_stock' and reads
        return
    result = follow.safely_run(db, SimpleNamespace(id=invoice_id), {'id': 1},
                               force_authority=True, continuation=(key, 'worker'))
    if race in {'unchanged', 'renewed', 'during_renewed'}:
        assert outbound.status == 'pending', result
    else:
        assert outbound.status == 'waiting_stock', result
        assert result['status'] == 'manual'
        assert bool(reads) == race.startswith('during_')
