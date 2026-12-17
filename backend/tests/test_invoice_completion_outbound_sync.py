"""Product-edit follow-up with seven planned rows and two accepted partial sends.

Synthetic identities, in-memory SQLite and the existing fake supplier only.
The incident's original click and the supplier's cause are deliberately not inferred.
"""
from copy import deepcopy
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.invoice import lifecycle_guard
from app.invoice.models import InvoiceItem
from app.shipping_inspection import outbound_facts as facts, outbound_service
from app.shipping_inspection import outbound_sync_service as sync, outbound_sync_state as state
from app.shipping_inspection.models import ShippingOperationEvent
from tests.authority_helpers import seed_authority
from tests.test_outbound_invoice_sync import (
    BASE, PERMS, _pc_client, _preview, _save_commercial_fixture, _synchronize,
    _partial_additions, case, outbound_scope_seed, product_display_source, sync_case,
)


def settled_manual_receipt(db, invoice, monkeypatch):
    from app.core.time import beijing_today
    from app.receipt import remote
    from app.receipt.models import Receipt
    row = Receipt(invoice_id=invoice.id, receipt_no='RC-LATE', source='manual',
        request_key='late-manual', request_hash='b' * 64, amount=Decimal('10'),
        currency=invoice.currency, collection_date=beijing_today(), payment_type='T/T',
        bank_charge=Decimal('1'), customer_id=invoice.customer_id,
        xiaoman_order_id=invoice.xiaoman_order_id, xiaoman_receipt_id='601',
        xiaoman_receipt_no='REMOTE-601', sync_status='synced', collect_status=1,
        send_phase='verified', created_by=1)
    db.add(row); db.commit()
    detail = dict(cash_collection_id='601', order_id=invoice.xiaoman_order_id,
        currency=invoice.currency, amount='9.00', real_amount='9.00', bank_charge='0',
        collection_date=row.collection_date.isoformat(), collect_status=1)
    monkeypatch.setattr(remote, 'receipt_info', lambda session, identity: deepcopy(detail))
    monkeypatch.setattr(remote, 'order_receipts', lambda session, identity: [deepcopy(detail)])
    return row, detail


def test_only_new_settled_manual_receipt_does_not_permanently_freeze_original_outbound(db, sync_case, monkeypatch):
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    row, _ = settled_manual_receipt(db, sync_case[1], monkeypatch)
    receipt_id, version, amount = row.id, row.version, row.amount
    first = _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert first['status'] == 'sync_uncertain' and first['repairable']
    assert _synchronize(db, record, actor, None, repair=True, warehouse=True)['status'] == 'sync_done'
    assert len(fake['posts']) == 3
    db.refresh(row)
    assert (row.id, row.version, row.amount, row.sync_status) == (receipt_id, version, amount, 'synced')
    reviews = db.query(ShippingOperationEvent).filter_by(scope=facts.RECEIPT_REVIEW).all()
    assert len(reviews) == 2 and all(review.result['receipt_ids'] == [receipt_id] for review in reviews)
    with pytest.raises(ValueError, match='immutable'):
        reviews[0].result = {}; db.flush()
    db.rollback()


@pytest.mark.parametrize('change', ['pending', 'accepted_only', 'auto', 'proof', 'quantity', 'remark', 'version1'])
def test_added_receipt_does_not_hide_other_changes_or_unsettled_funds(db, sync_case, monkeypatch, change):
    if change == 'version1':
        from app.shipping_inspection import outbound_binding
        monkeypatch.setattr(outbound_binding, 'CURRENT_VERSION', 1)
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    row, _ = settled_manual_receipt(db, sync_case[1], monkeypatch)
    if change == 'pending': row.sync_status = 'pending'
    elif change == 'accepted_only': row.send_phase = 'accepted'
    elif change == 'auto': row.source = 'auto'
    elif change == 'proof': row.attachment_ids = ['new-proof']
    elif change == 'quantity': sync_case[1].items[0].quantity += 1
    elif change == 'remark': sync_case[1].remark = 'changed commercial terms'
    db.commit()
    with pytest.raises(HTTPException) as stopped:
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert stopped.value.status_code == 409
    assert len(fake['posts']) == 1
    assert db.query(ShippingOperationEvent).filter_by(scope=facts.RECEIPT_REVIEW).count() == 0


@pytest.mark.parametrize('field,value', [('amount', '8.00'), ('real_amount', '8.00'),
    ('bank_charge', '1.00'), ('currency', 'EUR'), ('order_id', '999'),
    ('cash_collection_id', '999'), ('collect_status', 0), ('collection_date', '2020-01-01')])
def test_new_manual_receipt_must_match_fresh_supplier_detail_before_any_outbound_send(db, sync_case, monkeypatch, field, value):
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    _, detail = settled_manual_receipt(db, sync_case[1], monkeypatch)
    detail[field] = value
    with pytest.raises(HTTPException) as stopped:
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert stopped.value.status_code == 409 and len(fake['posts']) == 1
    assert db.query(ShippingOperationEvent).filter_by(scope=facts.RECEIPT_REVIEW).count() == 0


def test_financial_change_during_unlocked_read_cannot_publish_an_approval_or_send(db, sync_case, monkeypatch):
    from app.receipt import remote
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    row, detail = settled_manual_receipt(db, sync_case[1], monkeypatch)
    def concurrent_read(session, identity):
        assert not session.in_transaction(), 'Provider GET must not hold authority or receipt locks'
        row.amount += Decimal('1'); session.commit()
        return deepcopy(detail)
    monkeypatch.setattr(remote, 'receipt_info', concurrent_read)
    with pytest.raises(HTTPException) as stopped:
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert stopped.value.status_code == 409 and len(fake['posts']) == 1
    assert db.query(ShippingOperationEvent).filter_by(scope=facts.RECEIPT_REVIEW).count() == 0


def test_verified_addition_is_not_a_reusable_approval_when_supplier_changes_on_next_request(db, sync_case, monkeypatch):
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    _, detail = settled_manual_receipt(db, sync_case[1], monkeypatch)
    assert _synchronize(db, record, actor, None, check_only=True, warehouse=True)['status'] == 'sync_uncertain'
    detail['amount'] = '8.00'
    with pytest.raises(HTTPException):
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert len(fake['posts']) == 1


def test_new_receipt_changes_after_verification_but_before_send_still_blocks(db, sync_case, monkeypatch):
    from app.shipping_inspection import outbound_execution
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    row, _ = settled_manual_receipt(db, sync_case[1], monkeypatch)
    receipt_id = row.id
    original_token = outbound_execution.token
    def changed_after_token(session):
        value = original_token(session)
        from app.receipt.models import Receipt
        current = session.get(Receipt, receipt_id)
        current.amount += Decimal('1'); session.commit(); session.rollback()
        return value
    monkeypatch.setattr(outbound_execution, 'token', changed_after_token)
    with pytest.raises(HTTPException) as stopped:
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert stopped.value.status_code == 409 and len(fake['posts']) == 1


def test_existing_receipt_change_never_uses_the_new_manual_receipt_exception(db, sync_case, monkeypatch):
    row, _ = settled_manual_receipt(db, sync_case[1], monkeypatch)
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    row.amount += Decimal('1'); db.commit()
    with pytest.raises(HTTPException):
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert len(fake['posts']) == 1


def test_scoped_verification_does_not_authorize_a_later_direct_worker(db, sync_case, monkeypatch):
    from app.shipping_inspection import outbound_execution
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    settled_manual_receipt(db, sync_case[1], monkeypatch)
    assert _synchronize(db, record, actor, None, check_only=True, warehouse=True)['status'] == 'sync_uncertain'
    event = db.query(ShippingOperationEvent).filter_by(scope=state.SCOPE, request_id='OB001').one()
    attempt = facts.load(db, event)
    db.rollback()
    with pytest.raises(HTTPException):
        outbound_execution.local(db, record, actor, True, attempt=attempt)
    assert len(fake['posts']) == 1


def test_incomplete_supplier_relation_cannot_approve_new_receipt_recovery(db, sync_case, monkeypatch):
    _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    settled_manual_receipt(db, sync_case[1], monkeypatch)
    monkeypatch.setattr(sync.linked_outbound_service, 'find_related', lambda *args: [None])
    with pytest.raises(HTTPException) as stopped:
        _synchronize(db, record, actor, None, repair=True, warehouse=True)
    assert stopped.value.status_code == 409 and len(fake['posts']) == 1


def accepted_partial_twice(db, sync_case, monkeypatch, *, initial_addition=True):
    user, invoice, _, fake = sync_case
    for uid in range(101, 107):
        item = InvoiceItem(invoice_id=invoice.id, sort_order=uid, product_id=uid,
            sku_id=uid * 10, product_name=f'Weft/{uid}', product_display='Weft',
            length='22', color='#1006', quantity=2, price_per_piece=Decimal('120.27'),
            total_price=Decimal('240.54'), xiaoman_unique_id=str(uid))
        db.add(item)
        fake['order']['product_list'].append(dict(unique_id=uid, product_id=uid,
            sku_id=uid * 10, count=2, unit_price=120.27, product_name=item.product_name,
            unit='Piece', product_model='Weft'))
    _save_commercial_fixture(db, invoice, fake)
    original_post = sync.okki_client._post_json

    def accepted_partial(path, token, payload, **kwargs):
        if not fake['posts']:
            additions = [row for row in payload['record_list'] if not row.get('outbound_record_id')]
            partial = {**payload, 'record_list': [row for row in payload['record_list']
                if row.get('outbound_record_id')] + (additions[-1:] if initial_addition else [])}
            return original_post(path, token, partial, **kwargs)
        assert path == '/v1/invoices/outbound/push'
        fake['posts'].append(deepcopy(payload))
        # Explicit acceptance, but the requested new row remains absent on GET.
        return {'outbound_invoice_id': 77}

    monkeypatch.setattr(sync.okki_client, '_post_json', accepted_partial)
    record = outbound_service.get_outbound_record(db, 'OB001')
    actor = {'sub': str(user.id), 'permissions': PERMS}
    version = _preview(db, record, actor)['version']
    first = _synchronize(db, record, actor, version)
    assert first['status'] == 'sync_uncertain' and first['repairable']
    second = _synchronize(db, record, actor, None, repair=True)
    assert second['status'] == 'sync_uncertain' and second['repairable']
    assert len(fake['posts']) == 2
    assert len(fake['outbound']['record_list']) == (2 if initial_addition else 1)
    event = db.query(ShippingOperationEvent).filter_by(scope=state.SCOPE, request_id='OB001').one()
    attempt = facts.load(db, event)
    chain = facts.chain(db, attempt)
    assert len(attempt.data['plan']['expected']) == 7 and len(chain) == 2
    assert all(facts.get(db, facts.FACT, item.nonce).result['result_class'] == 'accepted' for item in chain)
    assert attempt.data['repair_step']['order_record_id'] not in {
        str(row['order_record_id']) for row in fake['outbound']['record_list']}
    db.rollback()
    return user, invoice, fake, record, actor, attempt


def test_late_previous_repair_with_new_manual_receipt_completes_remaining_five_rows(db, sync_case, monkeypatch):
    _, _, fake, record, actor, previous = accepted_partial_twice(
        db, sync_case, monkeypatch, initial_addition=False)
    assert previous.data['repair_step']['missing_before'] == 6
    landed = deepcopy(next(row for row in fake['posts'][-1]['record_list']
        if not row.get('outbound_record_id')))
    landed.update(outbound_record_id=850, cost_unit_price_rmb='0', sku_code=str(landed['product_id']))
    fake['outbound']['record_list'].append(landed)
    fake['outbound']['update_time'] = '2026-09-23 10:01:00'
    assert len(fake['outbound']['record_list']) == 2
    settled_manual_receipt(db, sync_case[1], monkeypatch)

    def complete_one(path, token, payload, **kwargs):
        assert path == '/v1/invoices/outbound/push'
        additions = [row for row in payload['record_list'] if not row.get('outbound_record_id')]
        assert len(additions) == 1
        assert str(additions[0]['order_record_id']) != str(landed['order_record_id'])
        current = {str(row['order_record_id']): row for row in fake['outbound']['record_list']}
        assert str(additions[0]['order_record_id']) not in current
        fake['posts'].append(deepcopy(payload))
        for row in payload['record_list']:
            uid = str(row['order_record_id'])
            current[uid] = {**row, 'outbound_record_id': row.get('outbound_record_id', 900 + len(current)),
                'cost_unit_price_rmb': '0', 'sku_code': str(row['product_id'])}
        fake['outbound']['record_list'] = list(current.values())
        return {'outbound_invoice_id': 77}

    monkeypatch.setattr(sync.okki_client, '_post_json', complete_one)
    assert _preview(db, record, actor)['recover'] is True
    for step in range(5):
        result = _synchronize(db, record, actor, None, repair=True, warehouse=True)
        assert len(fake['posts']) == 3 + step
        assert len(fake['outbound']['record_list']) == 3 + step
        assert result['status'] == ('sync_done' if step == 4 else 'sync_uncertain')
    assert fake['outbound']['status'] == 1
    assert len({str(row['order_record_id']) for row in fake['outbound']['record_list']}) == 7
    assert _synchronize(db, record, actor, None, repair=True, warehouse=True)['status'] == 'sync_done'
    assert len(fake['posts']) == 7


def test_second_accepted_partial_send_stops_repeated_completion_and_preserves_guard(db, sync_case, monkeypatch):
    user, invoice, fake, record, actor, _ = accepted_partial_twice(db, sync_case, monkeypatch)
    for _ in range(2):
        assert _preview(db, record, actor)['recover'] is True
        with pytest.raises(HTTPException) as stopped:
            _synchronize(db, record, actor, None, repair=True, warehouse=True)
        assert stopped.value.status_code == 409
        assert '原补齐明细仍未出现' in stopped.value.detail
        assert len(fake['posts']) == 2 and len(fake['outbound']['record_list']) == 2
    checked = _synchronize(db, record, actor, None, check_only=True, repair=True, warehouse=True)
    assert checked['status'] == 'sync_uncertain' and checked['repairable']
    assert len(fake['posts']) == 2
    with pytest.raises(ValueError, match='出库单'):
        lifecycle_guard.ensure_mutable(db, invoice)
    with _pc_client(db, user, PERMS) as client:
        assert client.get(f'{BASE}/OB001/print-data').status_code == 409


@pytest.mark.parametrize('resolution', ['confirm_not_created', 'bind_existing'])
def test_admin_cannot_release_accepted_partial_as_unsent_or_force_bind(db, sync_case, monkeypatch, resolution):
    user, _, fake, record, actor, _ = accepted_partial_twice(db, sync_case, monkeypatch)
    seed_authority(db, user.id, *PERMS, 'shipping_inspection:admin')
    db.rollback()
    # Move the immutable attempt clock beyond its lease without changing business data.
    from datetime import timedelta
    moment = facts.beijing_now() + timedelta(minutes=10)
    monkeypatch.setattr(facts, 'beijing_now', lambda: moment)
    with pytest.raises(HTTPException) as stopped:
        _synchronize(db, record, actor, None, warehouse=True, resolution=resolution,
            reason='原出库仅有两行且仍缺五行，本次验证不得强制放行')
    assert stopped.value.status_code == 409
    assert ('接受回执' if resolution == 'confirm_not_created' else '完整原发送记录') in stopped.value.detail
    db.rollback()
    event = db.query(ShippingOperationEvent).filter_by(scope=state.SCOPE, request_id='OB001').one()
    assert event.action == 'sync_uncertain'
    assert len(fake['posts']) == 2


def test_only_full_seven_row_readback_finishes_original_chain_without_another_post(db, sync_case, monkeypatch):
    _, _, fake, record, actor, attempt = accepted_partial_twice(db, sync_case, monkeypatch)
    before = {str(row['order_record_id']): row for row in fake['outbound']['record_list']}
    complete = []
    for index, expected in enumerate(attempt.data['plan']['expected']):
        old = before.get(str(expected['order_record_id']))
        complete.append({**expected, 'outbound_record_id': old['outbound_record_id'] if old else 900 + index,
            'cost_unit_price_rmb': '0', 'sku_code': str(expected['product_id'])})
    fake['outbound'].update(record_list=complete, update_time='2026-09-23 10:01:00')
    result = _synchronize(db, record, actor, None, check_only=True, warehouse=True)
    assert result['status'] == 'sync_done' and len(fake['posts']) == 2
    event = db.query(ShippingOperationEvent).filter_by(scope=state.SCOPE, request_id='OB001').one()
    assert len(event.result['verified']['items']) == 7
    assert all(facts.get(db, facts.FINISH, item.nonce) is not None for item in facts.chain(db, attempt))


def test_existing_outbound_inventory_busy_keeps_automatic_followup_pending(db, sync_case, monkeypatch):
    from contextlib import nullcontext
    from app.invoice import outbound_followup_service, stock_reservations

    user, invoice, _, fake = sync_case
    monkeypatch.setattr(stock_reservations, 'inventory_fence', lambda session: nullcontext(False))
    result = outbound_followup_service.safely_run(
        db, invoice, {'sub': str(user.id), 'permissions': PERMS, 'roles': []})

    assert result['status'] == 'pending' and result['category'] == 'inventory_busy'
    assert fake['posts'] == []


def test_invoice_recovery_inherits_warehouse_permission_before_receipt_reads_or_audit(db, sync_case, monkeypatch):
    from functools import partial
    from app.auth.models import ArkPermission, ArkRolePermission
    from app.receipt import remote

    with monkeypatch.context() as origin:
        origin.setattr(sync, 'synchronize', partial(sync.synchronize, warehouse=True))
        _, fake, record, actor = _partial_additions(db, sync_case, monkeypatch)
    settled_manual_receipt(db, sync_case[1], monkeypatch)
    permission = db.query(ArkPermission).filter_by(code='shipping_inspection:write').one()
    assert db.query(ArkRolePermission).filter_by(permission_id=permission.id).delete() > 0
    db.commit()

    def unexpected_read(*args, **kwargs):
        pytest.fail('Warehouse authority must be checked before reading receipt evidence')

    monkeypatch.setattr(remote, 'order_receipts', unexpected_read)
    monkeypatch.setattr(remote, 'receipt_info', unexpected_read)
    with pytest.raises(HTTPException) as denied:
        _synchronize(db, record, actor, None, repair=True, warehouse=False)
    assert denied.value.status_code == 403
    assert db.query(ShippingOperationEvent).filter_by(scope='outbound-sync-receipt-review').count() == 0
    assert len(fake['posts']) == 1
