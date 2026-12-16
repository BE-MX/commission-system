"""Owned MySQL only. Synthetic mirror, employee and OKKI transport."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event, get_ident
from time import perf_counter, sleep

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Column, MetaData, Table, event, text
from sqlalchemy.orm import Session

from app.auth.models import ArkPermission, ArkRole, ArkRolePermission, ArkUser, ArkUserRole
from app.commerce_transition.models import PlatformPolicy, InvoiceAuthority, AuthorityEvent
from app.core.time import beijing_now, utc_now_naive
from app.invoice import order_sync_execution as execution, product_service, router, okki_client
from app.invoice.models import (Invoice, InvoiceItem, InvoiceItemGroup, InvoiceDelegateGrant,
    OrdinaryOrderSyncTask, CustomProduct, OkkiOutboundTask, XiaomanSettings)
from app.invoice.settlement_models import ReceiptBatch, BatchAttachment
from app.portal.errors import register_portal_error_handler
from app.portal.models import AuthorityBarrier, Conversion, OrderRequest
from app.receipt import receipt_index, sync_service
from app.receipt.models import Receipt, ReceiptLog, ReceiptIntent, ReceiptIndexState, ReceiptAttachment
from app.sales_return.models import ReturnEffect, ReturnReceipt
from app.semifinished.models import InvoiceAllocation
from tests.authority_helpers import seed_authority


@pytest.fixture(scope="module")
def engine(mysql_engine, request):
    # This minimal schema must not share a process with the portal migration suite.
    if any(item.path != request.node.path for item in request.session.items):
        pytest.skip("Run test_mysql_sync_lock.py alone with --portal-mysqld and a fresh workspace")
    metadata = MetaData()
    for model in (ArkPermission, ArkRole, ArkRolePermission, ArkUser, ArkUserRole,
                  PlatformPolicy, InvoiceAuthority, AuthorityEvent, Invoice, InvoiceItem,
                  InvoiceItemGroup, InvoiceDelegateGrant, OrdinaryOrderSyncTask, CustomProduct,
                  OkkiOutboundTask, ReceiptBatch, BatchAttachment, AuthorityBarrier, Conversion,
                  OrderRequest, Receipt, ReceiptLog, ReceiptIntent, ReceiptIndexState,
                  ReceiptAttachment, InvoiceAllocation, ReturnEffect, ReturnReceipt, XiaomanSettings):
        Table(model.__tablename__, metadata, *(Column(c.name, c.type, primary_key=c.primary_key,
              nullable=not c.primary_key and not (model is Receipt and c.name == "created_by"),
              unique=model is Receipt and c.name in {"request_key", "auto_key"}) for c in model.__table__.columns))
    metadata.create_all(mysql_engine)
    with Session(mysql_engine) as db:
        db.execute(text("CREATE TABLE okki_product_skus (product_id BIGINT, sku_id BIGINT, disable_flag INT)"))
        db.execute(text("INSERT INTO okki_product_skus VALUES (:i, :sku, 0)"),
                   [dict(i=i, sku=i+1000) for i in range(1, 241)])
        db.execute(text("CREATE TABLE okki_products (product_id BIGINT PRIMARY KEY, product_name VARCHAR(255), color VARCHAR(32), size VARCHAR(32), unit VARCHAR(32), disable_flag INT)"))
        db.execute(text("INSERT INTO okki_products VALUES (:i, :n, '1B','18','g',0)"),
                   [dict(i=i,n=f'Product{i}/18/1B/g') for i in range(10000)])
        db.add_all(CustomProduct(match_key=str(i), product_display=f'Missing{i}', product_name='missing',
                   color='1B', size='18', unit='g') for i in range(240))
        db.add_all([PlatformPolicy(id=1, phase='legacy_only', version=1), AuthorityBarrier(code='authority')])
        seed_authority(db, 1, 'invoice:sync', 'receipt:write')
        for i in range(1, 4):
            db.add(Invoice(id=i, invoice_no=f'TEST-{i}', order_type='stock', customer_id='101',
                customer_name='Test', sales_user_id=1, created_by=1, invoice_date=beijing_now().date(),
                currency='USD', total_amount=100, surcharge_amount=8, xiaoman_order_id=str(i),
                sync_status='synced', status='synced', transaction_mode='legacy'))
        db.add(OrdinaryOrderSyncTask(id='other', invoice_id=2, active_invoice_id=2, version='v',
            command_binding='test', created_by=1, status='running'))
        source = receipt_index._source()
        payload = dict(version=1, source=source, watermark=beijing_now().strftime('%Y-%m-%d %H:%M:%S'), rows=[])
        db.add(ReceiptIndexState(source=source, snapshot=dict(payload=payload,
            sha256=hashlib.sha256(receipt_index._encoded(payload)).hexdigest())))
        db.commit()
    yield mysql_engine


@pytest.fixture(autouse=True)
def reset(engine):
    def clean():
        with Session(engine) as db:
            for model in (ReceiptLog, Receipt, ReceiptIntent, AuthorityEvent, InvoiceAuthority,
                          InvoiceDelegateGrant, ArkUserRole, ArkRolePermission, ArkRole, ArkPermission,
                          ArkUser, XiaomanSettings):
                db.query(model).delete()
            invoice = db.get(Invoice, 3)
            invoice.sales_user_id = 1
            invoice.surcharge_amount = 8
            invoice.total_amount = 100
            invoice.commerce_version = 1
            db.query(CustomProduct).update({"okki_product_id": None, "okki_sku_id": None})
            for row in db.query(CustomProduct):
                row.product_display = f"Missing{row.match_key}"
            seed_authority(db, 1, "invoice:sync", "receipt:write")
    clean()
    try:
        yield
    finally:
        clean()


def ready(engine):
    with Session(engine) as db:
        db.add(ReceiptIntent(invoice_id=3, eligible=1, status='ready', created_by=1,
            amount=50, payment_type='T/T', collection_date=beijing_now().date(), currency='USD',
            customer_id='101', attachment_ids=[]))
        db.commit()


def progress(engine):
    app = FastAPI()
    app.include_router(router.router, prefix='/api/invoice')
    register_portal_error_handler(app)
    def session():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[router.get_db] = session
    route = next(r for r in router.router.routes if r.endpoint is router.get_order_sync_task)
    app.dependency_overrides[next(d.call for d in route.dependant.dependencies
                                   if d.name == 'current_user')] = lambda: {'id': 1}
    return TestClient(app)


@pytest.mark.parametrize('step', ['products', 'products_hit', 'receipt'])
def test_progress(engine, monkeypatch, step):
    started = Event()
    calls, holds, waits = [], [], []
    if step == 'products_hit':
        with Session(engine) as db:
            for row in db.query(CustomProduct):
                row.product_display = f"Product{int(row.match_key)+1}"
            db.commit()
    if step.startswith('products'):
        monkeypatch.setattr(product_service, '_schema', lambda: engine.url.database)
        original = product_service.load_okki_rows
        def mirror(db):
            started.set()
            rows = original(db)
            assert len(rows) == 10000
            return rows
        monkeypatch.setattr(product_service, 'load_okki_rows', mirror)
        monkeypatch.setattr(execution, 'ensure_mutable', lambda *args: None)
        monkeypatch.setattr(execution.facts, 'unresolved', lambda *args: False)
        monkeypatch.setattr(execution.service, 'validate_invoice', lambda *args: [])
        monkeypatch.setattr(execution.xiaoman_service, 'build_push_payload',
                            lambda *args: ({'product_list': []}, None, []))
    else:
        ready(engine)
        sessions = []
        def credential(db, **kwargs):
            sessions.append(db)
            db.execute(text('SELECT 1'))
            return 'synthetic'
        monkeypatch.setattr(okki_client, 'ensure_access_token', credential)
        def get(*args, **kwargs):
            assert not sessions[-1].in_transaction()
            started.set()
            t = perf_counter()
            sleep(1)
            calls.append(perf_counter()-t)
            return {'list': [], 'totalItem': 0}
        monkeypatch.setattr(okki_client, '_get_json', get)

    def write():
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            clock = []
            writer = get_ident()
            sku_queries = []
            def acquired(conn, cursor, sql, *args):
                if get_ident() != writer:
                    return
                if "auth_barriers" in sql and "FOR UPDATE" in sql and not clock:
                    clock.append(perf_counter())
                if "okki_product_skus" in sql and "MIN(sku_id)" in sql:
                    sku_queries.append(sql)

            def released(session, tx):
                if tx.parent is None and clock:
                    holds.append(perf_counter()-clock.pop())

            event.listen(engine, "after_cursor_execute", acquired)
            event.listen(db, "after_transaction_end", released)
            try:
                t = perf_counter()
                if step.startswith("products"):
                    execution.prepare(db, 1, {"id": 1})
                else:
                    sync_service.generate_ready(db)
                elapsed = perf_counter()-t
                if step == "receipt":
                    assert db.query(Receipt).one().bank_charge == 4
                elif step == "products_hit":
                    assert len(sku_queries) == 1
                    assert {(row.okki_product_id, row.okki_sku_id) for row in db.query(CustomProduct)} == {
                        (i, i+1000) for i in range(1, 241)}
                else:
                    assert not sku_queries and db.query(CustomProduct).filter(
                        CustomProduct.okki_product_id.isnot(None)).count() == 0
                return elapsed
            finally:
                event.remove(engine, "after_cursor_execute", acquired)
                event.remove(db, "after_transaction_end", released)

    with progress(engine) as client, ThreadPoolExecutor(1) as pool:
        future = pool.submit(write)
        if not started.wait(3):
            future.result()
            pytest.fail('writer did not reach target')
        reader = []
        def before(conn, cursor, sql, *args):
            if 'auth_barriers' in sql and 'FOR UPDATE' in sql and not waits:
                reader.append(get_ident())
                waits.append(perf_counter())
        def after(*args):
            if len(waits) == 1 and reader == [get_ident()]:
                waits.append(perf_counter())
        event.listen(engine, 'before_cursor_execute', before)
        event.listen(engine, 'after_cursor_execute', after)
        event.listen(engine, 'handle_error', after)
        try:
            t = perf_counter()
            response = client.get('/api/invoice/invoices/2/sync-task')
            elapsed = perf_counter()-t
        finally:
            event.remove(engine, 'before_cursor_execute', before)
            event.remove(engine, 'after_cursor_execute', after)
            event.remove(engine, 'handle_error', after)
        total = future.result()
        assert len(waits) == 2
        print(step, 'writer', total, 'holds', holds, 'remote', calls,
              'GET', response.status_code, elapsed, 'wait', waits[-1]-waits[0], response.json()['data'])
        assert len(calls) == (6 if step == 'receipt' else 0)
        assert len(holds) == (2 if step == 'receipt' else 1) and max(holds) < 5
        assert response.status_code == 200 and elapsed < 5
        data = response.json()['data']
        assert (data['id'], data['invoice_id'], data['status']) == ('other', 2, 'running')


@pytest.mark.parametrize('change', ['revoke', 'version', 'fee', 'amount', 'registration', 'freeze',
                                    'epoch', 'delegate', 'duplicate', 'read_all', 'attempt',
                                    'completed_on_error', 'changed_on_error', 'balance'])
def test_conversion_race(engine, monkeypatch, change):
    from app.receipt import remote
    from app.portal.authority import lock_authority
    with Session(engine) as db:
        invoice = db.get(Invoice, 3)
        if change == 'read_all':
            seed_authority(db, 1, 'invoice:read_all')
        if change == 'delegate':
            seed_authority(db, 2, 'invoice:read')
            invoice.sales_user_id = 2
            db.add(InvoiceDelegateGrant(delegate_user_id=1, sales_user_id=2))
        db.commit()
    ready(engine)
    captured, resume = Event(), Event()

    def evidence(provider, identity):
        if not captured.is_set():
            captured.set()
            assert resume.wait(10)
            if change.endswith("_on_error"):
                raise ValueError("private customer text")
        return []

    def worker():
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            sync_service.generate_ready(db)

    monkeypatch.setattr(remote, 'order_receipts', evidence)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(worker)
        try:
            assert captured.wait(5)
            if change in ('duplicate', 'completed_on_error'):
                worker()
            else:
                with Session(engine) as other:
                    lock_authority(other, force=True)
                    invoice = other.get(Invoice, 3, with_for_update=True)
                    if change == 'revoke':
                        other.get(ArkUser, 1).is_active = False
                    elif change == 'read_all':
                        invoice.sales_user_id = 3
                    elif change == 'changed_on_error':
                        other.query(ReceiptIntent).one().last_error = "other operation"
                    elif change == 'balance':
                        invoice.total_amount = 40
                    elif change == 'attempt':
                        other.query(ReceiptIntent).one().attempt_token = 'other-attempt'
                    elif change == 'version':
                        invoice.commerce_version += 1
                    elif change == 'fee':
                        invoice.surcharge_amount = 10
                    elif change == 'amount':
                        other.query(ReceiptIntent).one().amount = 40
                    elif change == 'registration':
                        other.query(ReceiptIntent).one().created_by = 2
                    elif change == 'freeze':
                        other.get(InvoiceAuthority, 3).state = 'frozen'
                    elif change == 'epoch':
                        other.get(InvoiceAuthority, 3).epoch += 1
                    elif change == 'delegate':
                        other.query(InvoiceDelegateGrant).delete()
                    other.commit()
        finally:
            resume.set()
        first.result()
    with Session(engine) as db:
        intent = db.query(ReceiptIntent).one()
        if change in ('duplicate', 'delegate', 'revoke', 'completed_on_error'):
            row = db.query(Receipt).one()
            assert intent.last_error is None
            assert row.created_by == intent.created_by == 1
            assert row.id == intent.receipt_id and intent.status == 'converted'
            assert row.bank_charge == 4 and row.sync_status == 'pending'
            assert db.query(ReceiptLog).one().receipt_id == row.id
        else:
            assert intent.status == 'ready' and intent.receipt_id is None
            assert intent.last_error == ('other operation' if change == 'changed_on_error' else None)
            assert db.query(Receipt).count() == db.query(ReceiptLog).count() == 0
    if change == 'fee':
        worker()
        with Session(engine) as db:
            assert db.query(Receipt).one().bank_charge == 5

@pytest.mark.parametrize("case", ["cold", "expiry", "401", "competition", "cold_competition"])
def test_token_and_fee_requests_outside_transactions(engine, monkeypatch, case):
    from app.receipt import remote, fees
    now = utc_now_naive()
    if not case.startswith("cold"):
        with Session(engine) as db:
            db.add(XiaomanSettings(id=1, access_token="initial",
                   token_expires_at=now + timedelta(minutes=30 if case == "401" else 2)))
            db.commit()
    requests, refreshes = [], []
    row = dict(cash_collection_id="77", cash_collection_no="HK77", order_id="3",
               amount="10", currency="USD", collect_status="1", collection_date="2026-01-01",
               update_time=beijing_now().strftime("%Y-%m-%d %H:%M:%S"))

    def refresh():
        assert not provider.in_transaction()
        refreshes.append(True)
        if case.endswith("competition"):
            with Session(engine) as other:
                current = other.get(XiaomanSettings, 1, with_for_update=True)
                if current is None:
                    current = XiaomanSettings(id=1)
                    other.add(current)
                current.access_token = "winner"
                current.token_expires_at = now + timedelta(hours=2)
                other.commit()
        return "fresh", now + timedelta(hours=1)

    def request(path, token, **kwargs):
        assert not provider.in_transaction()
        requests.append(path)
        if case == "401" and len(requests) == 1:
            assert token == "initial"
            return None
        assert token == ("winner" if case.endswith("competition") else "fresh")
        if path.endswith("/info"):
            return dict(row, bank_charge="1", real_amount="9")
        assert path.endswith("/list")
        return {"list": [row], "totalItem": 1}

    monkeypatch.setattr(okki_client, "fetch_token", refresh)
    monkeypatch.setattr(okki_client, "_get_json", request)
    with remote.FeeReadSession(bind=engine) as provider:
        result = fees.read_evidence(provider, ("3", "101", "USD", "100", "8"))
        assert result.rows == (("77", 10, 1),)
        assert not provider.in_transaction()
    assert len(refreshes) == 1 and len(requests) == 7 + (case == "401")
    with Session(engine) as db:
        assert db.get(XiaomanSettings, 1).access_token == ("winner" if case.endswith("competition") else "fresh")


def test_failed_conversion_rolls_back_and_batch_continues(engine, monkeypatch):
    from app.receipt import attachments, remote
    ready(engine)
    with Session(engine) as db:
        db.add(ReceiptIntent(invoice_id=1, eligible=1, status="ready", created_by=1,
            amount=10, payment_type="T/T", collection_date=beijing_now().date(), currency="USD",
            customer_id="101", attachment_ids=[]))
        db.commit()
    monkeypatch.setattr(remote, "order_receipts", lambda *args: [])
    monkeypatch.setattr(sync_service, "take", lambda *args: [1, 3])
    bind = attachments.bind_verified

    def fail_first(db, ids, actor, invoice_id, receipt_id, evidence):
        if invoice_id == 1:
            assert db.get(Receipt, receipt_id) is not None
            raise ValueError("private customer text")
        return bind(db, ids, actor, invoice_id, receipt_id, evidence)

    monkeypatch.setattr(attachments, "bind_verified", fail_first)
    with Session(engine) as db:
        sync_service.generate_ready(db)
        first, second = db.query(ReceiptIntent).order_by(ReceiptIntent.invoice_id).all()
        assert first.status == "ready" and first.receipt_id is None
        assert "凭证关联" in first.last_error and "private" not in first.last_error
        assert second.status == "converted" and db.query(Receipt).one().id == second.receipt_id
        assert db.query(ReceiptLog).one().receipt_id == second.receipt_id


def test_non_provider_session_keeps_callers_changes(engine, monkeypatch):
    from app.receipt import remote
    with Session(engine) as db:
        db.get(Invoice, 3).surcharge_amount = 99
        monkeypatch.setattr(okki_client, "fetch_token", lambda: ("synthetic", utc_now_naive()+timedelta(hours=1)))
        monkeypatch.setattr(okki_client, "_get_json", lambda *a, **k: {"list": []})
        remote.read(db, "/synthetic")
        assert db.in_transaction()
        db.rollback()
    with Session(engine) as db:
        assert db.get(Invoice, 3).surcharge_amount == 8 and db.get(XiaomanSettings, 1) is None
