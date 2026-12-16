from datetime import date

import pytest
from sqlalchemy import text

from app.invoice import order_sync_queue as queue, order_sync_execution as orders, outbound_followup_service
from app.invoice.models import Invoice, InvoiceItem, OrdinaryOrderSyncTask as Task, OkkiOutboundTask
from app.invoice.outbound_task_service import enqueue_outbound_task
from app.receipt import sync_service as receipts
from app.receipt.models import ReceiptIntent, Receipt
from app.shipping_inspection import outbound_queue_service, outbound_sync_state
from tests.test_order_sync_queue import order
from tests.test_shipping_inspection import outbound_scope_seed, _user, _pc_client, product_display_source


@pytest.fixture
def automatic(db, order, monkeypatch, request):
    invoice = db.get(Invoice, order)
    invoice.order_type = 'stock'
    db.add(InvoiceItem(invoice_id=order, product_name='Test item', product_display='Test item',
                       product_id=101, sku_id=321, xiaoman_unique_id='42', quantity=2, color=''))
    intent = ReceiptIntent(invoice_id=order, status='armed', eligible=1, created_by=1, amount=100,
                           currency='USD', customer_id='101', collection_date=date(2026, 12, 15),
                           payment_type='test', attachment_ids=[])
    db.add(intent)
    db.commit()
    monkeypatch.setattr(receipts.legacy_sending, 'authorize', lambda *args: None)
    monkeypatch.setattr(receipts, 'take', lambda *args: [order])
    monkeypatch.setattr(receipts.fees, 'allocate', lambda *args: 0)
    posts = []
    task = queue.accept(db, order, {'id': 1})
    key = task['id']

    def push(*args, **kwargs):
        posts.append(order)
        assert queue.accept(db, order, {'id': 1})['id'] == key
        invoice.status = invoice.sync_status = 'synced'
        invoice.xiaoman_order_id = '1234'
        invoice.outbound_auto_requested = 1
        intent.status = 'ready'
        db.flush()
        enqueue_outbound_task(db, invoice)
        db.refresh(invoice)
        db.refresh(intent)
        row = db.get(Task, key)
        row.attempt_key = 'original'
        row.outcome_binding = queue._binding(db, invoice)
        db.commit()
        return dict(ok=True, xiaoman_order_id='1234', receipt_generation_status='ready',
                    outbound_sync=dict(status='pending', category='inventory_busy'))

    monkeypatch.setattr(orders, 'run', push)
    assert queue.execute(db, key)['status'] == 'pending'
    if getattr(request, 'param', '') == 'ready':
        return invoice, db.get(Task, key), intent, posts
    receipts.generate_ready(db)
    assert intent.status == 'converted'
    return invoice, db.get(Task, key), db.get(Receipt, intent.receipt_id), posts


def test_busy_order_resumes_after_automatic_receipt(db, automatic, monkeypatch, outbound_scope_seed):
    invoice, task, receipt, posts = automatic
    original = task.outcome_binding
    assert original != queue._binding(db, invoice)
    followups = []

    _supplier(monkeypatch, lambda: followups.append(invoice.id))
    assert queue.execute(db, task.id)['status'] == 'done'
    assert followups == [invoice.id]
    assert task.outcome_binding == original
    assert queue.current(db, invoice.id, {'id': 1})['id'] == task.id
    assert queue.accept(db, invoice.id, {'id': 1})['id'] == task.id
    assert posts == [invoice.id] and db.query(Task).count() == 1
    outbound = db.query(OkkiOutboundTask).one()
    outbound.status = 'done'
    db.execute(text("ALTER TABLE lsordertest.okki_outbound_records ADD COLUMN status INTEGER"))
    db.execute(text("ALTER TABLE lsordertest.okki_outbound_records ADD COLUMN outbound_invoice_id TEXT"))
    for column in ('outbound_invoice_id', 'sku_id', 'order_record_id', 'outbound_count'):
        db.execute(text(f"ALTER TABLE lsordertest.okki_outbound_record_items ADD COLUMN {column} TEXT"))
    db.commit()
    rows, _ = outbound_queue_service.list_outbound_records(db, keyword='QUEUE-TEST')
    assert not rows[0]['can_print']
    db.execute(text("""INSERT INTO lsordertest.okki_outbound_records
        (id,outbound_no,company_id,customer_name,outbound_date,status,outbound_invoice_id)
        VALUES ('OB003','QUEUE-TEST','101','Test','2026-12-15',1,'999')"""))
    db.execute(text("""INSERT INTO lsordertest.okki_outbound_record_items
        (id,outbound_invoice_id,product_name,product_id,sku_id,order_id,order_record_id,outbound_count)
        VALUES ('I003','999','Test item','101','321','1234','42','2')"""))
    db.commit()
    rows, total = outbound_queue_service.list_outbound_records(db, keyword='QUEUE-TEST')
    assert total == 1 and rows[0]['can_print']
    assert outbound_sync_state.ensure_printable(db, 'OB003', rows[0]) is None
    from app.invoice import okki_client
    monkeypatch.setattr(okki_client, 'get_outbound_info', lambda *a: {
        'outbound_invoice_id': '999', 'handler_info': [{'nickname': 'Test'}]})
    with _pc_client(db, _user(db), [], roles=['super_admin']) as client:
        path = '/api/shipping-inspection/outbound-records/OB003'
        data = client.get(path + '/print-data')
        assert data.status_code == 200 and data.json()['data']['items'][0]['qty'] == 2
        document = client.get(path + '/word')
        assert document.status_code == 200 and document.content.startswith(b'PK')
        db.execute(text("UPDATE lsordertest.okki_outbound_record_items SET outbound_count='3' WHERE id='I003'"))
        db.commit()
        assert client.get(path + '/word').status_code == 409


@pytest.mark.parametrize('change', ['amount', 'manual', 'discount', 'invoice', 'conflict', 'uncertain'])
def test_changed_payment_or_invoice_stops_automatic_continuation(db, automatic, monkeypatch, change):
    invoice, task, receipt, posts = automatic
    if change == 'amount':
        receipt.amount -= 1
    elif change == 'manual':
        receipt.source = 'manual'
    elif change == 'discount':
        receipt.bank_charge += 1
    elif change == 'invoice':
        invoice.invoice_no += '-edited'
    elif change == 'conflict':
        receipt.xiaoman_order_id = '9999'
    else:
        receipt.sync_status = 'uncertain'
    db.commit()
    monkeypatch.setattr(outbound_followup_service, 'safely_run', lambda *a, **kw: pytest.fail('unsafe continuation'))
    result = queue.execute(db, task.id)
    if change == 'uncertain':
        assert '需核对' in result['message'] and '请勿重复' in result['message']
    else:
        assert '后续内容已修改' in result['message']
    assert posts == [invoice.id]


@pytest.mark.parametrize('phase', ['authority', 'preparation', 'claim'])
def test_transaction_busy_before_attempt_releases_only_original_task(db, order, monkeypatch, phase):
    from app.invoice import deleted_outbound_recovery
    from app.portal.errors import TransactionBusy

    key = queue.accept(db, order, {'id': 1})['id']
    original = db.get(Invoice, order).invoice_no

    def timeout(*args, **kwargs):
        db.get(Invoice, order).invoice_no = 'uncommitted'
        db.flush()
        raise TransactionBusy()

    with monkeypatch.context() as patch:
        patch.setattr(deleted_outbound_recovery, 'before_sync', lambda *a, **kw: None)
        if phase == 'authority':
            patch.setattr(queue.edit_authority, 'prepare_recovery', timeout)
        elif phase == 'preparation':
            patch.setattr(orders, 'prepare', timeout)
        else:
            patch.setattr(orders, 'prepare', lambda *a: (None, {}))
            patch.setattr(orders, 'token', lambda *a: None)
            patch.setattr(orders, 'check_original_order', lambda *a: (None, None))
            patch.setattr(orders, 'claim', timeout)
        patch.setattr(orders, 'send', lambda *a, **kw: pytest.fail('must not send'))
        assert queue.execute(db, key)['status'] == 'pending'
    assert db.get(Invoice, order).invoice_no == original
    assert queue.accept(db, order, {'id': 1})['id'] == key
    assert db.get(Task, key).attempt_key is None
    calls = []

    def complete(*a, **kw):
        calls.append(order)
        return {'ok': True}

    monkeypatch.setattr(orders, 'run', complete)
    assert queue.execute(db, key)['status'] == 'done'
    assert calls == [order]


@pytest.mark.parametrize('race', ['expired', 'renewed', 'taken', 'armed', 'history'])
def test_expired_owner_timeout_rechecks_current_lease_and_send_facts(db, order, monkeypatch, race):
    from datetime import timedelta
    from app.core.time import beijing_now
    from app.portal.errors import TransactionBusy

    key = queue.accept(db, order, {'id': 1})['id']
    task = db.get(Task, key)
    task.status, task.run_token = 'running', 'old'
    task.lease_until = beijing_now() - timedelta(seconds=1)
    task.send_history = [[], []]
    db.commit()

    def timeout(*args, **kwargs):
        if race == 'renewed':
            task.lease_until = beijing_now() + timedelta(minutes=5)
        elif race == 'taken':
            task.run_token = 'other'
        elif race == 'armed':
            task.attempt_key = 'armed'
            db.get(Invoice, order).sync_status = 'sync_uncertain'
        elif race == 'history':
            monkeypatch.setattr(queue, '_history', lambda *a: [[1], []])
        db.commit()
        raise TransactionBusy()

    with monkeypatch.context() as patch:
        patch.setattr(queue.edit_authority, 'prepare_recovery', timeout)
        if race in {'renewed', 'taken'}:
            with pytest.raises(TransactionBusy):
                queue.execute(db, key)
            db.rollback()
            assert task.status == 'running'
            assert task.run_token == ('other' if race == 'taken' else 'old')
            if race == 'renewed':
                assert task.lease_until > beijing_now()
            return
        result = queue.execute(db, key)
    if race != 'expired':
        assert result['status'] == 'uncertain'
        return
    assert result['status'] == 'pending'
    assert task.run_token is None and task.lease_until is None
    assert queue.accept(db, order, {'id': 1})['id'] == key


def test_transaction_busy_after_attempt_does_not_requeue(db, order, monkeypatch):
    from app.portal.errors import TransactionBusy

    key = queue.accept(db, order, {'id': 1})['id']

    def timeout(*a, **kw):
        db.get(Task, key).attempt_key = 'unknown'
        db.get(Invoice, order).sync_status = 'sync_uncertain'
        db.commit()
        raise TransactionBusy()

    monkeypatch.setattr(orders, 'run', timeout)
    assert queue.execute(db, key)['status'] == 'uncertain'
    assert queue.accept(db, order, {'id': 1})['id'] == key
    assert db.query(Task).count() == 1


def test_automatic_payment_sending_waits_then_verified_reuses_original(db, automatic, monkeypatch):
    from app.invoice.order_sync_status import for_invoices
    invoice, task, receipt, posts = automatic
    receipt.sync_status, receipt.attempts, receipt.version = 'syncing', 1, 2
    receipt.attempt_token, receipt.send_phase = 'test', 'sending'
    db.commit()
    assert queue.execute(db, task.id)['status'] == 'pending'
    assert queue.accept(db, invoice.id, {'id': 1})['id'] == task.id
    _accepted(db, receipt)
    receipt.version, receipt.send_phase, receipt.collect_status = 4, 'verified', 1
    receipts.service.log(db, receipt, 'reconciled', 'verified')
    db.commit()
    monkeypatch.setattr(outbound_followup_service, 'safely_run', lambda *a, **kw: {'status': 'done'})
    assert queue.execute(db, task.id)['result']['outbound_sync']['status'] == 'done'
    user = {'id': 1, 'roles': ['super_admin']}
    assert for_invoices(db, [invoice], user)[invoice.id]['id'] == task.id
    assert queue.accept(db, invoice.id, user)['id'] == task.id
    assert posts == [invoice.id]


def test_real_payment_change_between_accept_and_claim_stops_before_send(db, order, monkeypatch):
    key = queue.accept(db, order, {'id': 1})['id']
    db.add(ReceiptIntent(invoice_id=order, created_by=1, status='draft', amount=1))
    db.commit()
    monkeypatch.setattr(orders, 'run', lambda *a, **kw: pytest.fail('changed payment must not send'))
    assert queue.execute(db, key)['status'] == 'failed'
    assert db.get(Task, key).attempt_key is None


def _supplier(monkeypatch, on_read):
    from app.invoice import xiaoman_service as sales, linked_outbound_service
    line = dict(product_id='101', sku_id='321', unique_id='42', count=2, unit_price=50, cost_amount=100)
    monkeypatch.setattr(sales, 'build_push_payload', lambda *a: ({'product_list': [line]}, None, []))
    monkeypatch.setattr(sales, 'get_settings_row', lambda *a: None)
    monkeypatch.setattr(sales, '_build_product_rows', lambda *a, **kw: ([line], None, [], None))
    monkeypatch.setattr(receipts.remote, 'read', lambda *a: dict(order_id='1234', company_id='101',
                        currency='USD', amount=100, product_list=[line]))
    monkeypatch.setattr(linked_outbound_service, 'find_related', lambda *a: on_read() or [])


def _sending(receipt):
    receipt.sync_status, receipt.attempts, receipt.version = 'syncing', 1, 2
    receipt.attempt_token, receipt.send_phase = 'test', 'sending'


@pytest.mark.parametrize('automatic', ['ready'], indirect=True)
@pytest.mark.parametrize('change', ['conversion', 'manual', 'outbound', 'superseded'])
def test_auto_conversion_between_captures(db, automatic, monkeypatch, change):
    invoice, task, intent, posts = automatic
    key = task.id

    def convert():
        receipts.generate_ready(db)
        assert intent.status == 'converted'
        if change == 'manual':
            db.get(Receipt, intent.receipt_id).amount -= 1
        if change == 'outbound':
            db.query(OkkiOutboundTask).one().reason = 'changed'
        if change == 'superseded':
            task.superseded = True
        db.commit()

    _supplier(monkeypatch, convert)
    result = queue.execute(db, key)
    if change != 'conversion':
        assert result['status'] == 'done' and result['result']['outbound_sync']['status'] == 'manual'
        return
    assert result['status'] == 'pending'
    assert result['result']['outbound_sync']['category'] == 'automatic_receipt'
    _supplier(monkeypatch, lambda: None)
    assert queue.execute(db, key)['status'] == 'done'
    assert queue.accept(db, invoice.id, {'id': 1})['id'] == key
    assert posts == [invoice.id] and db.query(OkkiOutboundTask).count() == 1


def test_scheduler_recovers_busy_and_coalesces_concurrent_submissions(db, order, monkeypatch):
    from threading import Event
    from sqlalchemy.orm import sessionmaker
    from app.portal.errors import TransactionBusy

    factory = sessionmaker(bind=db.get_bind())
    original = queue.accept(db, order, {'id': 1})['id']
    entered, release = Event(), Event()
    calls, posts = [], []

    def send(session, invoice_id, user, **kwargs):
        calls.append(invoice_id)
        if len(calls) <= 2:
            raise TransactionBusy()
        entered.set()
        assert release.wait(5)
        posts.append(invoice_id)
        task = session.get(Task, original)
        task.outcome_binding = task.command_binding
        session.commit()
        return {'ok': True}

    monkeypatch.setattr(orders, 'run', send)
    monkeypatch.setattr(queue, '_pool', None)
    monkeypatch.setattr(queue, '_inflight', {})
    monkeypatch.setattr(queue, '_stopping', False)
    try:
        for _ in range(2):
            assert queue.run_once(factory)['submitted'] == 1
            queue._inflight[original].result(timeout=5)
            assert queue.current(db, order, {'id': 1})['status'] == 'pending'
            assert posts == []
        assert queue.run_once(factory)['submitted'] == 1
        assert entered.wait(5)
        with factory() as other:
            assert queue.accept(other, order, {'id': 1})['id'] == original
        assert queue.run_once(factory)['submitted'] == 0
        release.set()
        queue._inflight[original].result(timeout=5)
        assert queue.run_once(factory)['submitted'] == 0
        assert queue.accept(db, order, {'id': 1})['id'] == original
        assert posts == [order] and db.query(Task).count() == 1
    finally:
        release.set()
        queue.shutdown_workers()


@pytest.mark.parametrize('phase', ['before', 'during', 'changed'])
def test_live_followup_rechecks_auto_payment_before_outbound(db, automatic, monkeypatch, phase):
    invoice, task, receipt, posts = automatic
    from app.invoice import outbound_followup_execution as execution
    run = execution.run
    started = []

    def progress():
        if not started:
            started.append(True)
            _sending(receipt)
            if phase == 'changed':
                receipt.amount -= 1
            db.commit()

    if phase == 'before':
        def race(*a, **kw):
            progress()
            return run(*a, **kw)
        monkeypatch.setattr(execution, 'run', race)
    _supplier(monkeypatch, progress)
    result = queue.execute(db, task.id)
    assert started
    if phase == 'changed':
        assert result['status'] == 'done' and result['result']['outbound_sync']['status'] == 'manual'
        return
    assert result['status'] == 'pending'
    _accepted(db, receipt)
    assert queue.execute(db, task.id)['status'] == 'pending'
    receipt.version, receipt.send_phase, receipt.collect_status = 4, 'verified', 1
    receipts.service.log(db, receipt, 'reconciled', 'verified')
    db.commit()
    assert queue.execute(db, task.id)['result']['outbound_sync']['status'] == 'pending'
    assert task.status == 'done' and posts == [invoice.id]


def _accepted(db, row):
    from app.receipt.models import ReceiptAttempt
    from app.commerce_transition.models import SendingClaim
    from app.core.time import beijing_now
    _sending(row)
    row.sync_status, row.version, row.send_phase = 'synced', 3, 'accepted'
    row.xiaoman_receipt_id, row.xiaoman_receipt_no = '456', 'R456'
    row.recovery_kind = 'verify'
    db.add(ReceiptAttempt(receipt_id=row.id, token='test', payload_hash='a'*64, remote_id='456',
                          remote_no='R456', handled_at=beijing_now()))
    from app.commerce_transition.models import ClaimEvidence
    claim = SendingClaim(invoice_id=row.invoice_id, request_key=f'legacy:receipt:{row.id}:test:1',
                        route='legacy', operation='receipt_push', epoch=1, status='succeeded',
                        external_id='456', payload_hash='a'*64, terminal_at=beijing_now(),
                        responsibilities={'receipt_id': row.id, 'attempt_token': 'test', 'order_id': '1234',
                                          'amount': '100.00', 'bank_charge': '0.00', 'currency': 'USD'})
    db.add(claim)
    db.flush()
    db.add(ClaimEvidence(claim_id=claim.id, outcome='succeeded', external_id='456',
                         evidence={'request_key': claim.request_key, 'path': '/v1/invoices/receipt/push',
                                   'response_hash': 'c'*64}))
    receipts.service.log(db, row, 'synced', 'automatic')
    db.commit()


@pytest.mark.parametrize('conflict', [None, 'missing', 'digest', 'other', 'manual', 'unknown'])
def test_recovered_readback_requires_matching_automatic_send(db, automatic, monkeypatch, conflict):
    from app.receipt import recovery
    from app.receipt.models import ReceiptAttempt
    from app.commerce_transition.models import SendingClaim
    from app.core.time import beijing_now
    from app.portal import authority
    invoice, task, receipt, posts = automatic
    _accepted(db, receipt)
    monkeypatch.setattr(authority, 'lock_authority', lambda *a, **kw: None)
    monkeypatch.setattr(receipts.legacy_sending.ownership, 'lock_recovery_scope', lambda *a: None)
    monkeypatch.setattr(receipts.legacy_sending, 'observe_formal', lambda *a, **kw: None)
    def timeout(*a):
        raise TimeoutError()
    monkeypatch.setattr(receipts.remote, 'receipt_info', timeout)
    receipts.refresh_accepted(db, receipt.id)
    assert receipt.version == 4 and receipt.recovery_attempts == 1
    assert queue.execute(db, task.id)['status'] == 'pending'
    receipt.next_attempt_at = beijing_now()
    db.commit()
    monkeypatch.setattr(receipts.remote, 'receipt_info', lambda *a: dict(cash_collection_id='456',
        cash_collection_no='R456', order_id='1234', currency='USD', amount=100, bank_charge=0,
        real_amount=100, collection_date='2026-12-15', collect_status=1))
    recovery.verify_due(db)
    assert receipt.version == 5 and receipt.send_phase == 'verified'
    claim = db.query(SendingClaim).one()
    if conflict == 'missing':
        db.delete(db.get(ReceiptAttempt, 'test'))
    if conflict == 'digest':
        claim.payload_hash = 'b'*64
    if conflict == 'other':
        claim.invoice_id += 1
    if conflict == 'manual':
        receipts.service.log(db, receipt, 'remark', 'changed', 1)
    if conflict == 'unknown':
        claim.status = 'unknown'
    db.commit()
    _supplier(monkeypatch, lambda: None)
    result = queue.execute(db, task.id)
    if conflict:
        assert '需核对' in result['message'] and '请勿重复' in result['message']
    else:
        assert result['result']['outbound_sync']['status'] == 'pending'
        assert result['result']['outbound_sync'].get('category') != 'inventory_busy'
        assert queue.accept(db, invoice.id, {'id': 1})['id'] == task.id
    assert posts == [invoice.id]
