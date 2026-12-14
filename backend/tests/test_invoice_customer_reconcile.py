"""Shared API/permissions fixture; synthetic SQLite/MySQL schema and provider GETs."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
import json
from pathlib import Path
import subprocess

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import event, text

from app.auth.dependencies import get_current_user
from app.auth.models import ArkPermission, ArkRolePermission
from app.core.database import get_db
from app.invoice import customer_reconcile_service as service, customer_reconcile_scope as scope
from app.invoice import customer_reconcile_evidence as evidence, customer_reconcile_photos as photos
from app.invoice.models import Invoice, InvoiceItem, InvoiceCommerceEvent, InvoiceSyncLog
from app.invoice.customer_reconcile_router import router
from app.receipt.models import Receipt, ReceiptIntent, ReceiptAttachment, ReceiptLog
from app.shipping_inspection import outbound_service as mirror
from app.shipping_inspection.models import ShippingInspection, ShippingInspectionPhoto, ShippingOperationEvent
from tests.authority_helpers import seed_authority

GRANTS = (*scope.PERMISSIONS, 'invoice:read_all', 'receipt:read_all',
          'shipping_inspection:read_all', 'shipping_inspection:inspection_read_all')
NOW = datetime(2026, 12, 8, 10, 30)


@pytest.fixture
def case(db, monkeypatch):
    mysql = db.get_bind().dialect.name == 'mysql'
    record_id = '42' if mysql else 'OB-A'
    item_ids = [str(100+i) if mysql else f'LOCAL-{i}' for i in range(4)]
    def mirror_ddl(sql):
        if mysql:
            sql = sql.replace('id TEXT PRIMARY KEY', 'id BIGINT PRIMARY KEY AUTO_INCREMENT').replace(' TEXT', ' VARCHAR(255)')
        return text(sql)
    seed_authority(db, 7, *GRANTS)
    db.execute(text('DROP TABLE lsordertest.okki_outbound_record_items'))
    db.execute(text('DROP TABLE lsordertest.okki_outbound_records'))
    db.execute(mirror_ddl('''CREATE TABLE lsordertest.okki_outbound_records (
        id TEXT PRIMARY KEY, outbound_invoice_id TEXT, serial_id TEXT, warehouse_invoice_time TEXT,
        company_id TEXT, company_name TEXT, create_user_name TEXT, remark TEXT, update_time TEXT, warehouse_id TEXT)'''))
    db.execute(mirror_ddl('''CREATE TABLE lsordertest.okki_outbound_record_items (
        id TEXT PRIMARY KEY, outbound_invoice_id TEXT, outbound_record_id TEXT, order_id TEXT, order_record_id TEXT,
        product_id TEXT, sku_id TEXT, product_name TEXT, product_cn_name TEXT, product_model TEXT,
        product_unit TEXT, sku_code TEXT, outbound_count NUMERIC)'''))
    db.execute(text('DROP TABLE lsordertest.okki_orders'))
    db.execute(mirror_ddl('''CREATE TABLE lsordertest.okki_orders (order_id TEXT, company_id TEXT, user_id TEXT)'''))
    db.execute(text("INSERT INTO lsordertest.okki_orders VALUES ('91001','82001','7001')"))
    db.execute(text("""INSERT INTO lsordertest.okki_outbound_records VALUES
        (:record_id,'93001','OUT-A','2026-12-07','82001','Old customer','Owner','pack carefully',
         '2026-12-07 09:00:00','5')"""), {'record_id': record_id})
    invoice = Invoice(invoice_no='PI-SYNTHETIC', order_type='stock', transaction_mode='legacy',
        customer_id='82001', customer_name='Old customer', customer_grade='A',
        contact_name='Old contact', contact_phone='old-phone', contact_email='old@example.test',
        delivery_address='Old delivery', sales_user_id=7, sales_user_name='Original salesperson',
        invoice_date=date(2026, 12, 7), currency='USD', status='synced', sync_status='synced',
        xiaoman_order_id='91001', xiaoman_order_no='ORDER-A', total_amount=Decimal('515'),
        product_amount=500, surcharge_amount=15, internal_received=515, internal_balance=0,
        inspection_requirement='detail', packaging_quantity=5, remark='pack carefully', created_by=7)
    db.add(invoice); db.flush()
    lines = []
    for i, qty in enumerate((100, 200, 100, 100)):
        line = dict(outbound_record_id=str(95001+i), order_id='91001', order_record_id=str(96001+i),
            product_id=str(97001+i), sku_id=str(98001+i), sku_code=f'SKU-{i}', product_name=f'Hair-{i}',
            product_model=f'Spec-{i}', product_cn_name='', product_unit='Piece', outbound_count=qty)
        lines.append(line)
        db.execute(text('''INSERT INTO lsordertest.okki_outbound_record_items
            (id,outbound_invoice_id,outbound_record_id,order_id,order_record_id,product_id,sku_id,product_name,
             product_cn_name,product_model,product_unit,sku_code,outbound_count)
             VALUES (:id,'93001',:outbound_record_id,:order_id,:order_record_id,:product_id,:sku_id,:product_name,
                     :product_cn_name,:product_model,:product_unit,:sku_code,:outbound_count)'''), {**line, 'id': item_ids[i]})
        db.add(InvoiceItem(invoice_id=invoice.id, sort_order=i, product_id=int(line['product_id']), sku_id=int(line['sku_id']),
            product_name=line['product_name'], product_display='Hair', length='20', color='Black', quantity=qty,
            price_per_piece=1, total_price=qty, xiaoman_unique_id=line['order_record_id']))
    receipt = Receipt(invoice_id=invoice.id, receipt_no='RECEIPT-A', purpose='ordinary', source='auto', request_key='synthetic',
        request_hash='test', amount=515, bank_charge=15, currency='USD', collection_date=date(2026, 12, 7),
        payment_type='T/T', customer_id='82001', xiaoman_order_id='91001', xiaoman_receipt_id='92001',
        xiaoman_receipt_no='CASH-A', collect_status=1, status='active', sync_status='synced', created_by=7,
        attachment_ids=['proof-a'], send_phase='verified')
    db.add(receipt); db.flush()
    db.add(ReceiptAttachment(id='proof-a', filename='proof.png', storage_key='synthetic-proof.png', content_type='image/png',
        size=128, sha256='a'*64, created_by=7, invoice_id=invoice.id, receipt_id=receipt.id))
    db.add(ReceiptIntent(invoice_id=invoice.id, eligible=1, status='converted', amount=515, bank_charge=15,
        currency='USD', customer_id='82001', receipt_id=receipt.id, attachment_ids=['proof-a'], created_by=7))
    inspection = ShippingInspection(outbound_record_id=record_id, outbound_no='OUT-A', customer_name='Old customer',
        status='submitted', edit_version=2, submitted_by=7, submitted_at=NOW-timedelta(days=1), photo_count=5,
        remark='checked', created_by=7, updated_by=7)
    db.add(inspection); db.flush()
    for i, item_id in enumerate((None, *item_ids)):
        db.add(ShippingInspectionPhoto(inspection_id=inspection.id, item_id=item_id,
            file_path=f'shipping-inspection/synthetic-{i}.png', media_type='image', sort=i, created_by=7))
    state = ShippingOperationEvent(scope='outbound-invoice-sync', request_id=record_id, source='pc', action='sync_idle',
        login_user_id=7, operator_user_id=7, operator_name='Operator', login_name='Operator', outbound_record_id=record_id, payload={}, result={})
    db.add(state); db.commit(); mirror._columns_cache.clear()
    order = dict(order_id='91001', order_no='ORDER-A', company_id='82002', customer_id='84002', status=2,
        currency='USD', amount='500.00', create_time='2026-12-07 08:00:00', update_time='2026-12-08 09:00:00',
        product_list=[dict(unique_id=row['order_record_id'], product_id=row['product_id'], sku_id=row['sku_id'],
                           count=row['outbound_count'], unit_price=1, product_name=row['product_name']) for row in lines])
    outbound = dict(outbound_invoice_id='93001', serial_id='OUT-A', status=1, company_info={'id':'82002'},
        currency='USD', invoice_warehouse_info={'id':5}, remark='pack carefully', product_total_count=500,
        update_time='2026-12-08 09:00:00', record_list=[{**row, 'outbound_record_id':str(99001+i),
                                                     'product_unit':'', 'moment_enable_count':99, 'cost_unit_price_rmb':8}
                                                     for i, row in enumerate(lines)])
    cash = dict(cash_collection_id='92001', cash_collection_no='CASH-A', company_id='82002', order_id='91001',
        currency='USD', amount='500', real_amount='500', bank_charge='0', bank_charge_rmb='0', bank_charge_usd='0',
        collect_status=1, type='T/T', collection_date='2026-12-07', update_time='2026-12-08 09:00:00')
    company = dict(company_id='82002', name='New customer', customers=[dict(customer_id='84002', company_id='82002',
        name='New contact', email='new@example.test', tel_list=[])])
    fake = SimpleNamespace(order=order, outbound=outbound, cash=cash, company=company,
        active=True, extra_receipt=False, extra_outbound=False, gets=[], callback=None)
    def read(session, path, params=None, **kwargs):
        fake.gets.append(path)
        if fake.callback:
            callback, fake.callback = fake.callback, None
            callback()
        if path.endswith('/order/info'): return deepcopy(fake.order)
        if path.endswith('/receipt/info'): return deepcopy(fake.cash)
        raise AssertionError(f'Unexpected GET {path}')
    def forbidden(*args, **kwargs):
        raise AssertionError('No supplier writes or cached receipt index allowed')
    monkeypatch.setattr(evidence, 'httpx', SimpleNamespace(
        Client=lambda: httpx.Client(transport=httpx.MockTransport(forbidden))))
    monkeypatch.setattr(evidence.remote, 'read', read)
    monkeypatch.setattr(evidence.remote, 'order_active', lambda *args: fake.active)
    monkeypatch.setattr(evidence.remote, '_window_order_receipts', lambda *args, **kwargs: [deepcopy(fake.cash)] * (2 if fake.extra_receipt else 1))
    monkeypatch.setattr(evidence.remote, 'order_receipts', forbidden)
    monkeypatch.setattr(evidence.okki_client, 'get_company_info', lambda *args: deepcopy(fake.company))
    monkeypatch.setattr(evidence.okki_client, '_post_json', forbidden)
    monkeypatch.setattr(evidence.okki_client, 'push_order', forbidden)
    monkeypatch.setattr(evidence.okki_client, 'push_outbound', forbidden)
    monkeypatch.setattr(evidence.shipment_outbound_evidence, 'find_related', lambda *args: [deepcopy(fake.outbound)] * (2 if fake.extra_outbound else 1))
    monkeypatch.setattr(service, 'beijing_now', lambda: NOW)
    app = FastAPI(); app.include_router(router)
    user = {'id':7, 'sub':'7', 'roles':[], 'permissions':list(GRANTS)}
    app.dependency_overrides[get_current_user] = lambda: user
    def request_db():
        db.rollback()
        try: yield db
        finally: db.rollback()
    app.dependency_overrides[get_db] = request_db
    with TestClient(app) as client:
        yield SimpleNamespace(db=db, client=client, fake=fake, invoice_id=invoice.id,
                              inspection_id=inspection.id, receipt_id=receipt.id, user=user)
    mirror._columns_cache.clear()


def preview(case):
    return case.client.post(f'/api/invoice/invoices/{case.invoice_id}/customer-reconcile/preview')


def confirm(case, token):
    return case.client.post(f'/api/invoice/invoices/{case.invoice_id}/customer-reconcile/confirm', json={'confirmation':token})


def token(case):
    response = preview(case)
    assert response.status_code == 200, response.text
    return response.json()['data']['confirmation']


def test_three_documents_customer_update_preserves_financial_facts_and_photos(case):
    db = case.db
    inv = db.get(Invoice, case.invoice_id); receipt = db.get(Receipt, case.receipt_id)
    before_invoice, before_receipt = scope.row_state(inv), scope.row_state(receipt)
    original_photos = [scope.row_state(p) for p in db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id)]
    before_inspection = scope.row_state(db.get(ShippingInspection, case.inspection_id))
    writes = []
    def track(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split()[0].upper() in {'UPDATE','INSERT','DELETE'}:
            writes.append(statement)
            assert 'lsordertest' not in statement.lower()
    event.listen(db.get_bind(), 'before_cursor_execute', track)
    try:
        response = preview(case)
        assert response.status_code == 200, response.text
        proposal = response.json()['data']
        assert proposal['photos']['mode'] == 'preserve'
        assert {row['field'] for row in proposal['fields'] if row['cleared']} == {'customer_grade','contact_phone','delivery_address'}
        result = confirm(case, proposal['confirmation'])
        assert result.status_code == 200, result.text
        again = confirm(case, proposal['confirmation'])
        assert again.status_code == 200, again.text
        assert again.json()['data']['replayed']
    finally:
        event.remove(db.get_bind(), 'before_cursor_execute', track)
    db.expire_all()
    inv = db.get(Invoice, case.invoice_id); receipt = db.get(Receipt, case.receipt_id)
    assert inv.customer_id == receipt.customer_id == '82002'
    assert inv.customer_name == 'New customer' and inv.contact_name == 'New contact'
    assert inv.contact_phone is None and inv.delivery_address is None
    for field, value in before_invoice.items():
        if field not in {*service.LABELS, 'updated_by','updated_at','portal_document_version'}:
            assert getattr(inv, field) == value, field
    for field, value in before_receipt.items():
        if field not in {'customer_id','version','updated_at'}:
            assert getattr(receipt, field) == value, field
    assert receipt.amount == 515 and receipt.bank_charge == 15
    assert db.query(ReceiptIntent).one().customer_id == '82002'
    inspection = db.get(ShippingInspection, case.inspection_id)
    assert inspection.status == 'submitted' and inspection.customer_name == 'New customer'
    assert inspection.submitted_at == before_inspection['submitted_at'] and inspection.submitted_by == before_inspection['submitted_by']
    for old, current in zip(original_photos, db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id)):
        assert all(getattr(current, key) == value for key, value in old.items() if key != 'item_id')
    assert [p.item_id for p in db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id)] == [None, 'okki:99001','okki:99002','okki:99003','okki:99004']
    assert db.query(InvoiceCommerceEvent).filter_by(action=service.APPLY).count() == 1
    assert db.query(ReceiptLog).filter_by(action=service.APPLY).count() == 1
    audit = db.query(InvoiceSyncLog).filter_by(action='customer_align').one().request_digest
    assert 'old@example.test' not in audit and 'new@example.test' not in audit and 'old-phone' not in audit
    assert writes and case.fake.gets.count('/v1/invoices/order/info') == 4


@pytest.mark.parametrize('field,value', [('company_id','82003'),('order_id','999'),('currency','EUR'),
    ('amount','515'),('real_amount','499'),('bank_charge','15'),('collect_status',0),('cash_collection_no','REPLACED')])
def test_receipt_mismatch_rejected(case, field, value):
    case.fake.cash[field] = value
    response = preview(case)
    assert response.status_code == 409, response.text
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'


@pytest.mark.parametrize('field', ['extra_receipt','extra_outbound'])
def test_duplicate_or_ambiguous_evidence_rejected(case, field):
    setattr(case.fake, field, True)
    assert preview(case).status_code == 409


def test_source_outbound_customer_mismatch(case):
    case.fake.outbound['company_info']['id'] = '82003'
    assert preview(case).status_code == 409


def test_deleted_order_rejected(case):
    case.fake.active = False
    assert preview(case).status_code == 409


@pytest.mark.parametrize('grant', GRANTS)
def test_direct_api_rechecks_live_permissions_and_independent_scopes(case, grant):
    saved = token(case)
    permission = case.db.query(ArkPermission).filter_by(code=grant).one()
    case.db.query(ArkRolePermission).filter_by(permission_id=permission.id).delete()
    if grant == 'invoice:read_all':
        inv = case.db.get(Invoice, case.invoice_id); inv.sales_user_id = 8; inv.created_by = 8
    elif grant == 'receipt:read_all':
        case.db.get(Invoice, case.invoice_id).sales_user_id = 8
    case.db.commit()
    # JWT still carries every grant. The real DB authorization must win.
    result = confirm(case, saved)
    assert result.status_code in {403,404,409,422}, result.text
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'


def test_expired_confirmation(case, monkeypatch):
    saved = token(case)
    monkeypatch.setattr(service, 'beijing_now', lambda: NOW+timedelta(minutes=6))
    result = confirm(case, saved)
    assert result.status_code == 409 and '过期' in result.text


def test_changed_local_version_rejected(case):
    saved = token(case)
    case.db.get(Invoice, case.invoice_id).remark = 'new packing'
    case.db.commit()
    assert confirm(case, saved).status_code == 409


def test_upstream_change_between_preview_and_confirm_rejected(case):
    saved = token(case)
    case.fake.company['name'] = 'Another name'
    assert confirm(case, saved).status_code == 409


def test_concurrent_local_edit_during_get_is_rejected(case):
    saved = token(case)
    def change():
        case.db.get(Invoice, case.invoice_id).internal_balance = 1
        case.db.commit()
    case.fake.callback = change
    assert confirm(case, saved).status_code == 409
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'


def test_wrong_actor_and_random_confirmation_rejected(case):
    saved = token(case)
    seed_authority(case.db, 8, *GRANTS)
    case.user.update(id=8, sub='8')
    assert confirm(case, saved).status_code == 409
    assert confirm(case, 'a'*32).status_code == 409


@pytest.mark.parametrize('kind', ['quantity','warehouse','missing_baseline','new_photo','manual_recall'])
def test_photo_risk_keeps_recheck_but_customer_alignment_succeeds(case, kind):
    db = case.db
    if kind == 'quantity':
        case.fake.outbound['record_list'][0]['outbound_count'] = 101
        case.fake.outbound['product_total_count'] = 501
        case.fake.order['product_list'][0]['count'] = 101
    elif kind == 'warehouse':
        case.fake.outbound['invoice_warehouse_info']['id'] = 6
    else:
        inspection = db.get(ShippingInspection, case.inspection_id)
        inspection.status='draft'; inspection.edit_version+=1; inspection.recalled_by=0; inspection.updated_by=0
        if kind == 'manual_recall': inspection.recalled_by=7
        if kind == 'new_photo':
            db.add(ShippingInspectionPhoto(inspection_id=inspection.id, file_path='shipping-inspection/new.png', created_by=7))
        db.commit()
    proposal = preview(case)
    assert proposal.status_code == 200, proposal.text
    data = proposal.json()['data']
    assert data['photos']['mode'] == 'recheck'
    assert confirm(case, data['confirmation']).status_code == 200
    assert db.get(ShippingInspection, case.inspection_id).status == 'draft'
    assert db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one().result['required_recheck_ids']
    assert db.get(Invoice, case.invoice_id).customer_id == '82002'


def apply_mirror_ids(case):
    case.db.execute(text("UPDATE lsordertest.okki_outbound_records SET company_id='82002', update_time=:version"),
                    {'version': case.fake.outbound['update_time']})
    for row in case.fake.outbound['record_list']:
        case.db.execute(text("""UPDATE lsordertest.okki_outbound_record_items SET outbound_record_id=:outbound_record_id
                             WHERE order_record_id=:order_record_id"""), row)


def withdraw_with_baseline(case):
    db = case.db
    inspection = db.get(ShippingInspection, case.inspection_id)
    state = db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one()
    media = db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id).all()
    proof = photos.baseline(db.get(Invoice, case.invoice_id), scope.header(db, 'OB-A'),
                            mirror.inspection_item_links(db, 'OB-A'), inspection, media, state)
    apply_mirror_ids(case)
    state.result = {'stale_media_ids':[p.id for p in media], 'required_recheck_ids':['__whole__']}
    state.action='sync_done'
    inspection.status='draft'; inspection.edit_version+=1; inspection.recalled_by=0; inspection.updated_by=0
    inspection.recalled_at=NOW
    db.add(ShippingOperationEvent(scope='mirror-sync', source='mirror_sync', action='mirror_recheck',
        login_user_id=0,operator_user_id=0,operator_name='Mirror',login_name='Mirror',outbound_record_id='OB-A',
        inspection_id=inspection.id,edit_version=inspection.edit_version,
        payload={'customer_reconcile_baseline': proof, 'previous_company_id': '82001', 'company_id': '82002',
                 'outbound_invoice_id': '93001', 'update_time': case.fake.outbound['update_time'],
                 'material_changed': True, 'whole_changed': False}, result=deepcopy(state.result)))
    db.commit()
    return proof


def test_complete_withdrawal_baseline_restores_original_submission(case):
    proof = withdraw_with_baseline(case)
    response = preview(case)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['photos']['mode'] == 'restore'
    assert confirm(case, data['confirmation']).status_code == 200
    inspection = case.db.get(ShippingInspection, case.inspection_id)
    assert inspection.status == 'submitted'
    assert photos.stamp(inspection.submitted_at) == proof['inspection']['submitted_at']
    assert inspection.submitted_by == proof['inspection']['submitted_by']
    assert inspection.recalled_by == 0 and inspection.recalled_at == NOW
    assert case.db.query(ShippingInspectionPhoto).count() == 5


@pytest.mark.parametrize('kind', ['prior_recheck','new_upload','manual_operation','packing','missing_line','duplicate_line'])
def test_restore_never_bypasses_old_recheck_or_new_operations(case, kind):
    withdraw_with_baseline(case)
    db = case.db
    history = db.query(ShippingOperationEvent).filter_by(scope='mirror-sync').one()
    payload = deepcopy(history.payload)
    if kind == 'prior_recheck': payload['customer_reconcile_baseline']['previous_result']['required_recheck_ids']=['__whole__']
    if kind == 'missing_line': payload['customer_reconcile_baseline']['record_list'].pop()
    if kind == 'duplicate_line': payload['customer_reconcile_baseline']['record_list'].append(deepcopy(payload['customer_reconcile_baseline']['record_list'][0]))
    history.payload=payload
    if kind == 'packing': db.get(Invoice, case.invoice_id).packaging_quantity=6
    if kind == 'new_upload': db.add(ShippingInspectionPhoto(inspection_id=case.inspection_id, file_path='shipping-inspection/new.png',created_by=7))
    if kind == 'manual_operation':
        db.add(ShippingOperationEvent(scope='pc:7',source='pc',action='recall',login_user_id=7,operator_user_id=7,
            operator_name='Operator',login_name='Operator',outbound_record_id='OB-A'))
    db.commit()
    response = preview(case)
    assert response.status_code == 200, response.text
    assert response.json()['data']['photos']['mode'] == 'recheck'


def test_transaction_failure_rolls_back_customer_receipts_and_photo_movement(case, monkeypatch):
    saved = token(case)
    original = service._commit
    from sqlalchemy.exc import OperationalError
    def fail(session):
        session.flush()
        session.rollback()
        raise OperationalError('injected', {}, Exception('failure'))
    monkeypatch.setattr(service, '_commit', fail)
    response = confirm(case, saved)
    assert response.status_code == 503, response.text
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'
    assert case.db.get(Receipt, case.receipt_id).customer_id == '82001'
    assert case.db.query(ShippingInspectionPhoto).filter_by(item_id='LOCAL-0').count() == 1
    assert case.db.query(InvoiceCommerceEvent).filter_by(action=service.APPLY).count() == 0
    monkeypatch.setattr(service, '_commit', original)
    assert confirm(case, saved).status_code == 200


@pytest.mark.parametrize('kind', ['order', 'receipt'])
def test_existing_unique_constraints_reject_duplicate_local_binding(case, kind):
    from sqlalchemy.exc import IntegrityError
    db = case.db
    model, identity = (Invoice, case.invoice_id) if kind == 'order' else (Receipt, case.receipt_id)
    data = scope.row_state(db.get(model, identity))
    data.pop('id')
    if kind == 'order':
        data['invoice_no'] = 'PI-SECOND'
    else:
        data.update(receipt_no='RECEIPT-SECOND', request_key='second')
    db.add(model(**data))
    with pytest.raises(IntegrityError, match='UNIQUE constraint failed'):
        db.commit()
    db.rollback()
    assert db.query(model).count() == 1


def test_supplier_failure_is_sanitized_and_not_cached(case, monkeypatch):
    def fail(*args):
        raise evidence.okki_client.OkkiApiError('upstream-sensitive-detail')
    monkeypatch.setattr(evidence.okki_client, 'get_company_info', fail)
    response = preview(case)
    assert response.status_code == 503
    assert 'upstream-sensitive-detail' not in response.text
    assert response.headers['cache-control'] == 'private, no-store'


def test_node_mirror_baseline_is_consumable_by_python_restoration(case):
    db = case.db
    inspection = db.get(ShippingInspection, case.inspection_id)
    original = {key: photos.stamp(getattr(inspection, key)) for key in photos.INSPECTION_FIELDS}
    links = mirror.inspection_item_links(db, 'OB-A')
    media = db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id).all()
    fixture = {
        'inspection': original, 'outbound': case.fake.outbound,
        'photos': [{**scope.row_state(p), 'created_at': photos.stamp(p.created_at)} for p in media],
        'invoice': {'id': case.invoice_id, 'inspection_requirement': 'detail', 'packaging_quantity': 5, 'remark': 'pack carefully'},
        'previous': {**scope.header(db, 'OB-A'), 'company_id': '82001'},
        'existing': [{**row, 'id': row['local_item_id']} for row in links],
    }
    script = '''
import { invalidateInspection } from './services/okki-sync/inspection-contract.mjs';
import { readFileSync } from 'node:fs';
const f = JSON.parse(readFileSync(0, 'utf8'));
let audit;
const conn = { query: async (sql, args) => {
  if (sql.startsWith('SELECT') && sql.includes('ark_shipping_inspection_photos')) return [f.photos];
  if (sql.startsWith('SELECT') && sql.includes('ark_invoices')) return [[f.invoice]];
  if (sql.startsWith('INSERT') && sql.includes('ark_shipping_operation_events')) {
    audit = { payload: JSON.parse(args[3]), result: JSON.parse(args[4]) };
  }
  return [[]];
}};
await invalidateInspection(conn, {schema:'synthetic', recordId:'OB-A', event:{id:1},
  inspection:f.inspection, result:{}}, f.outbound, f.outbound.record_list, true, false, new Map(), {
    changedRemoteIds:new Set(f.outbound.record_list.map(r => r.outbound_record_id)),
    invalidItemIds:new Set(f.existing.map(r => String(r.id))),
    removedItemIds:new Set(f.existing.map(r => String(r.id))), previous:f.previous, existing:f.existing,
  });
process.stdout.write(JSON.stringify(audit));
'''
    run = subprocess.run(['node', '--input-type=module', '-e', script],
        cwd=Path(__file__).resolve().parents[2], input=json.dumps(fixture, default=str),
        text=True, encoding='utf-8', capture_output=True, check=True)
    audit = json.loads(run.stdout)
    assert audit['payload']['customer_reconcile_baseline']['media'] == photos.media_snapshot(media)
    apply_mirror_ids(case)
    inspection.status = 'draft'; inspection.edit_version += 1
    inspection.recalled_by = 0; inspection.updated_by = 0
    state = db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one()
    state.action = 'sync_done'; state.result = audit['result']
    db.add(ShippingOperationEvent(scope='mirror-sync', source='mirror_sync', action='mirror_recheck',
        login_user_id=0, operator_user_id=0, operator_name='Mirror', login_name='Mirror',
        outbound_record_id='OB-A', inspection_id=inspection.id, edit_version=inspection.edit_version,
        payload=audit['payload'], result=audit['result']))
    db.commit()
    response = preview(case)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['photos']['mode'] == 'restore'
    assert confirm(case, data['confirmation']).status_code == 200
    assert db.get(ShippingInspection, case.inspection_id).status == 'submitted'
