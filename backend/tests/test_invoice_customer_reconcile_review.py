"""Review regressions through real preview/confirm and the Node mirror writer."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess

import pytest
from sqlalchemy import event, text

from app.invoice import customer_reconcile_evidence as evidence, customer_reconcile_photos as photos
from app.invoice import customer_reconcile_scope as scope
from app.invoice.models import CustomerProfile, Invoice, InvoiceCommerceEvent
from app.shipping_inspection import outbound_service as mirror
from app.shipping_inspection.models import ShippingInspection, ShippingInspectionPhoto, ShippingOperationEvent
from tests.test_invoice_customer_reconcile import case, preview, confirm, token, withdraw_with_baseline  # noqa: F401


@pytest.mark.parametrize('field,value', [('company_id', '82003'), ('amount', '499'),
    ('collect_status', 0), ('order_id', '91002'), ('payment_type', 'cash'), ('bank_charge', '1')])
def test_receipt_changed_after_first_read_blocks_real_confirmation(case, monkeypatch, field, value):
    saved = token(case)
    def scan(*args):
        case.fake.cash[field] = value  # Deliberately leave both timestamps unchanged.
        return [deepcopy(case.fake.outbound)]
    monkeypatch.setattr(evidence.shipment_outbound_evidence, 'find_related', scan)
    assert confirm(case, saved).status_code == 409
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'
    assert case.db.query(InvoiceCommerceEvent).filter_by(action='customer_reconcile').count() == 0


@pytest.mark.parametrize('kind', ['receipt_added', 'receipt_removed', 'outbound_added', 'outbound_relinked',
    'outbound_warehouse', 'outbound_quantity', 'order_deleted', 'order_changed'])
def test_final_association_and_business_readback_blocks_interleaving(case, monkeypatch, kind):
    saved = token(case)
    original = evidence.okki_client.get_company_info
    calls = 0
    def company(*args):
        nonlocal calls
        calls += 1
        if calls == 1:
            if kind == 'receipt_added': case.fake.extra_receipt = True
            if kind == 'receipt_removed':
                monkeypatch.setattr(evidence.remote, '_window_order_receipts', lambda *args, **kwargs: [])
            if kind == 'outbound_added': case.fake.extra_outbound = True
            if kind == 'outbound_relinked': case.fake.outbound['record_list'][0]['order_id'] = '91002'
            if kind == 'outbound_warehouse': case.fake.outbound['invoice_warehouse_info']['id'] = 6
            if kind == 'outbound_quantity': case.fake.outbound['record_list'][0]['outbound_count'] = 101
            if kind == 'order_deleted': case.fake.active = False
            if kind == 'order_changed': case.fake.order['amount'] = '501'
        return original(*args)
    monkeypatch.setattr(evidence.okki_client, 'get_company_info', company)
    result = confirm(case, saved)
    assert result.status_code == 409, result.text
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'


@pytest.mark.parametrize('source', ['manual', 'okki_screenshot', 'external_api'])
def test_authorized_manual_and_import_sources_can_confirm(case, source):
    case.db.get(Invoice, case.invoice_id).source_type = source
    case.db.commit()
    assert confirm(case, token(case)).status_code == 200


@pytest.mark.parametrize('source', ['portal', 'unknown'])
def test_other_sources_rejected_before_any_remote_read(case, source):
    saved = token(case)
    case.db.execute(text('UPDATE ark_invoices SET source_type=:source WHERE id=:id'),
                    {'source': source, 'id': case.invoice_id})
    case.db.commit()
    case.fake.gets.clear()
    for response in (preview(case), confirm(case, saved)):
        assert response.status_code == 409
        assert '仅支持人工或导入来源' in response.text
    assert case.fake.gets == []


def test_target_grade_is_preserved_and_bound_to_confirmation(case):
    case.db.add(CustomerProfile(customer_id='82002', customer_grade='S', updated_by=7))
    case.db.commit()
    result = preview(case).json()['data']
    assert next(row['after'] for row in result['fields'] if row['field'] == 'customer_grade') == 'S'
    assert confirm(case, result['confirmation']).status_code == 200
    assert case.db.get(Invoice, case.invoice_id).customer_grade == 'S'
    assert case.db.get(CustomerProfile, '82002').customer_grade == 'S'


def test_client_cannot_select_another_target_customer(case):
    response = case.client.post(f'/api/invoice/invoices/{case.invoice_id}/customer-reconcile/confirm',
        json={'confirmation': token(case), 'customer_id': '82003'})
    assert response.status_code == 422
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'


def test_all_remote_reads_release_local_locks(case, monkeypatch):
    locked = False
    lock_reads = 0
    remote_reads = 0
    def statement(conn, clause, multiparams, params, options):
        nonlocal locked, lock_reads
        if getattr(clause, '_for_update_arg', None) is not None:
            locked = True
            lock_reads += 1
    def rollback(conn):
        nonlocal locked
        locked = False
    def guarded(original):
        def call(*args, **kwargs):
            nonlocal remote_reads
            remote_reads += 1
            assert not locked, 'Remote read occurred with local FOR UPDATE locks'
            return original(*args, **kwargs)
        return call
    for module, name in [(evidence.remote, 'read'), (evidence.remote, 'order_active'),
                         (evidence.remote, '_window_order_receipts'),
                         (evidence.shipment_outbound_evidence, 'find_related'),
                         (evidence.okki_client, 'get_company_info')]:
        monkeypatch.setattr(module, name, guarded(getattr(module, name)))
    engine = case.db.get_bind()
    event.listen(engine, 'before_execute', statement)
    event.listen(engine, 'rollback', rollback)
    event.listen(engine, 'commit', rollback)
    try:
        assert confirm(case, token(case)).status_code == 200
        assert lock_reads > 0 and remote_reads >= 12
    finally:
        event.remove(engine, 'before_execute', statement)
        event.remove(engine, 'rollback', rollback)
        event.remove(engine, 'commit', rollback)


@pytest.mark.parametrize('change', ['edit', 'delete', 'insert', 'during_get'])
def test_grade_change_requires_new_preview(case, change):
    if change != 'insert':
        case.db.add(CustomerProfile(customer_id='82002', customer_grade='S', updated_by=7))
        case.db.commit()
    saved = token(case)
    def update():
        row = case.db.get(CustomerProfile, '82002')
        if change == 'delete': case.db.delete(row)
        elif change == 'insert': case.db.add(CustomerProfile(customer_id='82002', customer_grade='S', updated_by=7))
        else: row.customer_grade = 'B'
        case.db.commit()
    if change == 'during_get': case.fake.callback = update
    else: update()
    response = confirm(case, saved)
    assert response.status_code == 409 and '客户等级' in response.text
    assert case.db.get(Invoice, case.invoice_id).customer_grade == 'A'


@pytest.mark.parametrize('field', ['product_model', 'product_cn_name', 'product_unit', 'sku_code'])
@pytest.mark.parametrize('missing', [True, False])
def test_historical_missing_column_differs_from_explicit_null(case, field, missing):
    if missing:
        case.db.execute(text(f'ALTER TABLE lsordertest.okki_outbound_record_items DROP COLUMN {field}'))
    else:
        case.db.execute(text(f'UPDATE lsordertest.okki_outbound_record_items SET {field}=NULL'))
    case.db.commit(); mirror._columns_cache.clear()
    for row in case.fake.outbound['record_list']: row[field] = ''
    result = preview(case)
    assert result.status_code == 200, result.text
    proposal = result.json()['data']
    assert proposal['photos']['mode'] == ('recheck' if missing else 'preserve')
    assert confirm(case, proposal['confirmation']).status_code == 200


def test_old_null_filled_baseline_remains_recheck(case):
    withdraw_with_baseline(case)
    history = case.db.query(ShippingOperationEvent).filter_by(scope='mirror-sync').one()
    payload = deepcopy(history.payload)
    payload['customer_reconcile_baseline']['version'] = 1
    history.payload = payload
    case.db.commit()
    assert preview(case).json()['data']['photos']['mode'] == 'recheck'


def mirror_round_trip(case, *, missing=False, withdrawn=True):
    db = case.db
    inspection = db.get(ShippingInspection, case.inspection_id)
    links = mirror.inspection_item_links(db, 'OB-A')
    if missing:
        for row in links: row.pop('product_model')
    state = db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one()
    invoice = db.get(Invoice, case.invoice_id)
    fixture = {
        'inspection': {key: photos.stamp(getattr(inspection, key)) for key in photos.INSPECTION_FIELDS},
        'event': {'id': state.id, 'action': state.action, 'result': state.result},
        'outbound': case.fake.outbound,
        'photos': [{**scope.row_state(p), 'created_at': photos.stamp(p.created_at)}
                   for p in db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id)],
        'invoice': {'id': case.invoice_id, 'inspection_requirement': invoice.inspection_requirement, 'packaging_quantity': invoice.packaging_quantity, 'remark': 'pack carefully'},
        'previous': {'id': 'OB-A', 'company_id': invoice.customer_id, **scope.header(db, 'OB-A')},
        'existing': [{**row, 'id': row['local_item_id']} for row in links],
    }
    script = """
import { mirrorRoundTrip } from './services/okki-sync/test-support/customer-reconcile.mjs';
import { readFileSync } from 'node:fs';
process.stdout.write(JSON.stringify(await mirrorRoundTrip(JSON.parse(readFileSync(0, 'utf8')))));
"""
    run = subprocess.run(['node', '--input-type=module', '-e', script],
        cwd=Path(__file__).resolve().parents[2], input=json.dumps(fixture, default=str),
        text=True, encoding='utf-8', capture_output=True, check=True)
    result = json.loads(run.stdout)
    assert result['inspection']['status'] == ('draft' if withdrawn else 'submitted')
    audit = result['audits'][-1]
    assert audit['action'] == ('mirror_recheck' if withdrawn else 'mirror_link')
    proof = audit['payload']['customer_reconcile_baseline']
    assert proof['header']['warehouse_id'] == '5'
    assert ('product_model' in proof['record_list'][0]) is not missing
    # Carry the actual Node transaction output into the isolated API database.
    if withdrawn:
        inspection.status = 'draft'; inspection.edit_version += 1
        inspection.recalled_by = 0; inspection.updated_by = 0
    for photo in result['photos']:
        db.get(ShippingInspectionPhoto, photo['id']).item_id = photo['item_id']
    state.result = result['event']['result']; state.action = result['event']['action']
    db.add(ShippingOperationEvent(scope='mirror-sync', source='mirror_sync', action=audit['action'],
        login_user_id=0, operator_user_id=0, operator_name='Mirror', login_name='Mirror',
        outbound_record_id='OB-A', inspection_id=inspection.id, edit_version=inspection.edit_version,
        payload=audit['payload'], result=audit['result']))
    db.execute(text('UPDATE lsordertest.okki_outbound_records SET company_id=:company,warehouse_id=:warehouse,update_time=:updated WHERE id=\'OB-A\''),
        {'company': result['previous']['company_id'], 'warehouse': result['previous']['warehouse_id'], 'updated': result['previous']['update_time']})
    db.execute(text('DELETE FROM lsordertest.okki_outbound_record_items'))
    columns = mirror._table_columns(db, mirror.ITEMS_TABLE)
    for row in result['existing']:
        row = {key: value for key, value in row.items() if key in columns}
        db.execute(text(f"INSERT INTO lsordertest.okki_outbound_record_items ({','.join(row)}) VALUES ({','.join(':'+key for key in row)})"), row)
    db.commit()


@pytest.mark.parametrize('changed_ids', [True, False])
@pytest.mark.parametrize('warehouse_changed', [True, False])
def test_actual_mirror_before_customer_confirmation(case, changed_ids, warehouse_changed):
    if not changed_ids:
        for row in case.fake.outbound['record_list']:
            row['outbound_record_id'] = str(int(row['outbound_record_id']) - 4000)
    if warehouse_changed: case.fake.outbound['invoice_warehouse_info']['id'] = 6
    if not warehouse_changed and not changed_ids:
        # No physical change, hence no withdrawal: emulate only mirror arrival.
        case.db.execute(text("UPDATE lsordertest.okki_outbound_records SET update_time='2026-12-08 09:00:00' WHERE id='OB-A'"))
        case.db.commit()
        expected = 'recheck'  # New mirror without a saved old baseline cannot prove history.
    else:
        mirror_round_trip(case)
        expected = 'recheck' if warehouse_changed else 'restore'
    proposal = preview(case).json()['data']
    assert proposal['photos']['mode'] == expected
    assert confirm(case, proposal['confirmation']).status_code == 200
    assert case.db.get(ShippingInspection, case.inspection_id).status == ('draft' if expected == 'recheck' else 'submitted')
    assert case.db.query(ShippingInspectionPhoto).count() == 5


@pytest.mark.parametrize('missing', [True, False])
def test_node_missing_key_differs_from_null_through_python_api(case, missing):
    if not missing:
        case.db.execute(text('UPDATE lsordertest.okki_outbound_record_items SET product_model=NULL'))
        case.db.commit()
    for row in case.fake.outbound['record_list']: row['product_model'] = ''
    mirror_round_trip(case, missing=missing)
    proposal = preview(case).json()['data']
    assert proposal['photos']['mode'] == ('recheck' if missing else 'restore')
    assert confirm(case, proposal['confirmation']).status_code == 200
