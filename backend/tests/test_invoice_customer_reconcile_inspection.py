"""Customer-only changes before and after the OKKI mirror catches up."""
from copy import deepcopy

import pytest
from sqlalchemy import text

from app.invoice import customer_reconcile_scope as scope
from app.invoice.models import Invoice
from app.shipping_inspection import outbound_service as mirror, outbound_sync_service
from app.shipping_inspection.models import ShippingInspection, ShippingInspectionPhoto, ShippingOperationEvent
from tests.test_invoice_customer_reconcile import case, preview, confirm  # noqa: F401
from tests.test_invoice_customer_reconcile_review import mirror_round_trip


@pytest.fixture(autouse=True)
def numeric_mirror_keys(case):
    # MySQL mirror identities are positive integers, including the old photo bindings.
    for i in range(4):
        ids = {'old': f'LOCAL-{i}', 'new': str(100+i)}
        case.db.execute(text('UPDATE lsordertest.okki_outbound_record_items SET id=:new WHERE id=:old'), ids)
        case.db.query(ShippingInspectionPhoto).filter_by(item_id=ids['old']).update({'item_id': ids['new']})
    case.db.commit()


def verified_submission(case):
    db = case.db
    state = db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one()
    header = scope.header(db, 'OB-A')
    lines = mirror.inspection_item_links(db, 'OB-A')
    source = [{'unique_id': row['order_record_id'], 'model': row['product_model'],
               'size': '20', 'color': 'Black'} for row in lines]
    verified = outbound_sync_service._snapshot({'source_items': source}, {
        **header, 'invoice_warehouse_info': {'id': header['warehouse_id']}, 'record_list': lines})
    state.action = 'sync_done'
    state.result = {'verified': verified, 'stale_media_ids': [], 'required_recheck_ids': []}
    db.commit()
    return state


@pytest.mark.parametrize('arrival', ['before_mirror', 'recreated', 'same_ids', 'same_ids_no_overlay'])
def test_customer_only_change_preserves_submitted_photos(case, arrival):
    db = case.db
    invoice = db.get(Invoice, case.invoice_id)
    invoice.inspection_requirement = 'single'
    invoice.packaging_quantity = 0
    db.commit()
    if arrival != 'same_ids_no_overlay':
        verified_submission(case)
    inspection = db.get(ShippingInspection, case.inspection_id)
    original = (inspection.submitted_at, inspection.submitted_by)
    files = {p.id: (p.file_path, p.item_id) for p in db.query(ShippingInspectionPhoto)}
    lines = case.fake.outbound['record_list']
    if arrival.startswith('same_ids'):
        for i, line in enumerate(lines):
            line.update(outbound_record_id=str(95001+i), product_unit='Piece')
    lines.reverse()
    if arrival != 'before_mirror':
        mirror_round_trip(case, withdrawn=arrival == 'recreated')
    proposal = preview(case).json()['data']
    mode = 'restore' if arrival == 'recreated' else 'preserve'
    assert proposal['photos']['mode'] == mode
    assert '无需补验' in proposal['photos']['message']
    assert inspection.status == ('draft' if mode == 'restore' else 'submitted')
    response = confirm(case, proposal['confirmation'])
    assert response.status_code == 200, response.text
    assert inspection.status == 'submitted'
    assert (inspection.submitted_at, inspection.submitted_by) == original
    state = db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one()
    assert not state.result['required_recheck_ids'] and not state.result['stale_media_ids']
    assert state.result['message'] == proposal['photos']['message']
    if arrival != 'same_ids_no_overlay':
        assert all(row['size'] == '20' and row['color'] == 'Black' for row in state.result['verified']['items'])
    assert db.get(Invoice, case.invoice_id).customer_id == '82002'
    assert db.query(ShippingOperationEvent).filter_by(action='customer_reconcile').one().result['mode'] == mode
    local = {str(row['order_record_id']): str(row['local_item_id'])
             for row in mirror.inspection_item_links(db, 'OB-A')}
    assert db.query(ShippingInspectionPhoto).count() == len(files)
    for photo in db.query(ShippingInspectionPhoto):
        path, old = files[photo.id]
        assert photo.file_path == path
        if old is None:
            assert photo.item_id is None
        else:
            i = int(old) - 100
            assert photo.item_id == (f'okki:{99001+i}' if arrival == 'before_mirror' else local[str(96001+i)])


@pytest.mark.parametrize('change', ['product', 'sku', 'spec', 'qty', 'warehouse', 'remark',
                                    'pending', 'stale', 'missing', 'swapped', 'version'])
def test_verified_snapshot_cannot_hide_another_change(case, change):
    state = verified_submission(case)
    result = deepcopy(state.result)
    verified = result['verified']
    item = verified['items'][0]
    if change == 'pending':
        result['required_recheck_ids'] = ['__whole__']
    elif change == 'stale':
        result['stale_media_ids'] = [case.db.query(ShippingInspectionPhoto).first().id]
    elif change == 'missing':
        del item['product_cn_name']
    elif change == 'swapped':
        other = verified['items'][1]
        item['item_id'], other['item_id'] = other['item_id'], item['item_id']
    elif change == 'version':
        verified['update_time'] = '2026-12-07 09:01:00'
    elif change == 'warehouse':
        verified['warehouse_id'] = '6'
    elif change == 'remark':
        verified['remark'] = 'changed'
    elif change == 'product':
        item['product_id'] = '1234'
    elif change == 'qty':
        item['qty'] += 1
    else:
        item[change] = 'changed'
    state.result = result
    case.db.commit()
    assert preview(case).json()['data']['photos']['mode'] == 'recheck'


@pytest.mark.parametrize('change', ['product_id', 'sku_id', 'product_model', 'outbound_count', 'file', 'packing'])
def test_recreated_lines_must_still_match_submission(case, change):
    verified_submission(case)
    line = case.fake.outbound['record_list'][0]
    if change in ('product_id', 'sku_id'):
        line[change] = case.fake.order['product_list'][0][change] = '11111'
    elif change == 'product_model':
        line[change] = 'another length'
    elif change == 'outbound_count':
        line[change] = case.fake.order['product_list'][0]['count'] = 101
        case.fake.outbound['product_total_count'] = 501
    mirror_round_trip(case)
    if change == 'file':
        case.db.query(ShippingInspectionPhoto).first().file_path = 'shipping-inspection/replaced.png'
    if change == 'packing':
        case.db.get(Invoice, case.invoice_id).packaging_quantity += 1
    case.db.commit()
    proposal = preview(case).json()['data']
    assert proposal['photos']['mode'] == 'recheck'
    assert confirm(case, proposal['confirmation']).status_code == 200
    assert case.db.get(ShippingInspection, case.inspection_id).status == 'draft'
    assert case.db.query(ShippingOperationEvent).filter_by(scope='outbound-invoice-sync').one().result['required_recheck_ids']


@pytest.mark.parametrize('withdrawn', [True, False])
def test_read_only_scan_after_mirror_does_not_invalidate_evidence(case, withdrawn):
    from app.shipping_inspection import audit_service
    verified_submission(case)
    if not withdrawn:
        for i, row in enumerate(case.fake.outbound['record_list']):
            row.update(outbound_record_id=str(95001+i), product_unit='Piece')
        case.db.query(ShippingInspectionPhoto).filter_by(item_id='100').one().item_id = 'okki:95001'
        case.db.commit()
    mirror_round_trip(case, withdrawn=withdrawn)
    audit_service.record(case.db, 'scan', 7, 'OB-A')
    case.db.commit()
    data = preview(case).json()['data']
    assert data['photos']['mode'] == ('restore' if withdrawn else 'preserve')
    assert confirm(case, data['confirmation']).status_code == 200
    assert case.db.get(ShippingInspection, case.inspection_id).status == 'submitted'


@pytest.mark.parametrize('change', ['warehouse', 'quantity', 'other_customer', 'missing_company', 'other_version'])
def test_recall_for_another_change_is_never_cleared(case, change):
    verified_submission(case)
    original = deepcopy(case.fake.outbound)
    if change == 'warehouse':
        case.fake.outbound['invoice_warehouse_info']['id'] = 6
    if change == 'quantity':
        case.fake.outbound['record_list'][0]['outbound_count'] += 1
    if change == 'other_customer':
        case.fake.outbound['company_info']['id'] = '82003'
    if change == 'missing_company':
        case.fake.outbound['company_info']['id'] = '82001'
    if change == 'other_version':
        case.fake.outbound['update_time'] = '2026-12-08 08:59:59'
    mirror_round_trip(case)
    case.fake.outbound = original
    data = preview(case).json()['data']
    assert data['photos']['mode'] == 'recheck'
    assert confirm(case, data['confirmation']).status_code == 200
    assert case.db.get(ShippingInspection, case.inspection_id).status == 'draft'


@pytest.mark.parametrize('arrival', ['before_mirror', 'after_mirror', 'changed_photo', 'changed_requirement'])
def test_consecutive_customer_corrections_require_intact_evidence(case, arrival):
    verified_submission(case)
    mirror_round_trip(case)
    data = preview(case).json()['data']
    assert data['photos']['mode'] == 'restore'
    assert confirm(case, data['confirmation']).status_code == 200
    f = case.fake
    f.order['company_id'] = f.cash['company_id'] = f.outbound['company_info']['id'] = '82003'
    f.company['company_id'] = f.company['customers'][0]['company_id'] = '82003'
    f.company['name'] = 'Third customer'
    f.outbound['update_time'] = '2026-12-08 09:30:00'
    for i, row in enumerate(f.outbound['record_list']):
        row['outbound_record_id'] = str(99501+i)
    if arrival == 'changed_photo':
        case.db.query(ShippingInspectionPhoto).first().file_path = 'shipping-inspection/replaced.png'
    if arrival == 'changed_requirement':
        case.db.get(Invoice, case.invoice_id).inspection_requirement = 'single'
    case.db.commit()
    if arrival != 'before_mirror':
        mirror_round_trip(case)
    response = preview(case)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    expected = {'before_mirror': 'preserve', 'after_mirror': 'restore'}.get(arrival, 'recheck')
    assert data['photos']['mode'] == expected
    assert confirm(case, data['confirmation']).status_code == 200
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82003'
    assert case.db.get(ShippingInspection, case.inspection_id).status == ('draft' if expected == 'recheck' else 'submitted')
