"""Print and Word use the same verified current pending outbound, with fake OKKI."""
from io import BytesIO
from datetime import timedelta
from zipfile import ZipFile

import pytest
from sqlalchemy import text

from app.core.time import beijing_now
from app.invoice import outbound_followup_service as followup
from app.invoice.models import CustomProduct, InvoiceItem, InvoiceLinkedSync, OrdinaryOrderSyncTask
from app.shipping_inspection import outbound_service
from tests.test_outbound_invoice_sync import (
    BASE, PERMS, _pc_client, _save_commercial_fixture, case, outbound_scope_seed,
    product_display_source, sync_case,
)


def _mirror_line(db, line, product_no):
    db.execute(text('''UPDATE lsordertest.okki_outbound_record_items
        SET product_id=:product_id, sku_id=:sku_id, product_name=:product_name,
            spec=:product_model, unit=:product_unit, quantity=:outbound_count, sale_count=:sold,
            sku=:product_no, order_record_id=:order_record_id, outbound_record_id=:outbound_record_id
        WHERE id='IT001' '''), {**line, 'sold': line['outbound_count'], 'product_no': product_no})


@pytest.fixture
def pending_order(db, sync_case):
    user, invoice, item, fake = sync_case
    for table, column in (
        ('records', 'status INTEGER'), ('records', 'update_time TEXT'),
        ('record_items', 'sku_id INTEGER'), ('record_items', 'order_record_id TEXT'),
        ('record_items', 'sale_count NUMERIC'), ('record_items', 'product_cn_name TEXT'),
    ):
        db.execute(text(f'ALTER TABLE lsordertest.okki_outbound_{table} ADD COLUMN {column}'))
    db.execute(text("DELETE FROM lsordertest.okki_outbound_record_items WHERE id='IT002'"))
    db.execute(text("UPDATE lsordertest.okki_outbound_records SET status=1, update_time=:stamp WHERE id='OB001'"),
               {'stamp': fake['outbound']['update_time']})
    old = fake['outbound']['record_list'][0]
    old.update(product_id=101, sku_id=110, product_name='Tape Hair/20/#1B/2.5g',
               product_model='MODEL-13x4', outbound_count=2, sale_price=120.27)
    _mirror_line(db, old, 'OLD')
    outbound_service._columns_cache.clear()
    invoice.order_type = 'stock'
    item.product_id, item.sku_id, item.product_name = 101, 110, old['product_name']
    item.length, item.color, item.model = '20', '#1B', old['product_model']
    fake['order']['product_list'][0].update(product_id=101, sku_id=110,
        product_name=item.product_name, product_model=item.model)
    fake['outbound']['remark'] = invoice.remark
    db.commit()
    return user, invoice, item, fake


def _assert_print_and_word(client, *, name, spec, qty, item_id=None):
    response = client.get(f'{BASE}/OB001/print-data')
    assert response.status_code == 200, response.text
    item, = response.json()['data']['items']
    assert (item['product_name'], item['spec'], item['qty']) == (name, spec, qty)
    if item_id:
        assert item['item_id'] == item_id
    response = client.get(f'{BASE}/OB001/word')
    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as docx:
        document = docx.read('word/document.xml').decode()
    assert name.split('/', 1)[1] in document
    assert spec in document
    assert f'>{qty}</w:t>' in document
    if '#2B' in name:
        assert '#1B' not in document


def _blocked(client, message):
    for endpoint in ('print-data', 'word', 'inventory'):
        response = client.get(f'{BASE}/OB001/{endpoint}')
        assert response.status_code == 409, (endpoint, response.status_code)
        assert response.headers['Cache-Control'] == 'private, no-store'
        assert message in response.json()['detail']


@pytest.mark.parametrize('field', ['color', 'length', 'model', 'weight', 'quantity'])
@pytest.mark.parametrize('saved_sync_status', ['not_synced', 'synced'])
def test_pending_print_and_download_wait_for_original_outbound_update(db, pending_order, field, saved_sync_status):
    user, invoice, item, fake = pending_order
    old_name, old_spec = item.product_name, item.model
    if field == 'quantity':
        item.quantity = 3
    else:
        item.product_id, item.sku_id = 102, 120
        if field == 'color':
            item.color, item.product_name = '#2B', 'Tape Hair/20/#2B/2.5g'
        elif field == 'length':
            item.length, item.product_name = '22', 'Tape Hair/22/#1B/2.5g'
        elif field == 'model':
            item.model = 'MODEL-14x5'
        else:
            item.net_weight_grams, item.product_name = '3g', 'Tape Hair/20/#1B/3g'
    item.total_price = item.quantity * item.price_per_piece
    invoice.sync_status = saved_sync_status
    name, spec, qty = item.product_name, item.model, item.quantity
    updated_order_line = dict(product_id=item.product_id, sku_id=item.sku_id, count=qty,
        product_name=name, product_model=spec, cost_amount=float(item.total_price))
    if saved_sync_status == 'synced':
        fake['order']['product_list'][0].update(updated_order_line)
    _save_commercial_fixture(db, invoice, fake)

    with _pc_client(db, user, PERMS) as client:
        _blocked(client, '更多 → 同步订单' if saved_sync_status == 'synced' else '请有订单同步权限的业务员')
        assert not fake['posts']

        invoice.sync_status = 'synced'
        fake['order']['product_list'][0].update(updated_order_line)
        _save_commercial_fixture(db, invoice, fake)
        actor = {'sub': str(user.id), 'permissions': PERMS, 'roles': []}
        assert followup.run(db, invoice, actor)['status'] == 'done'
        assert len(fake['posts']) == 1
        assert fake['posts'][0]['outbound_invoice_id'] == 77
        assert fake['posts'][0]['record_list'][0]['outbound_record_id'] == 701
        _assert_print_and_word(client, name=name, spec=spec, qty=qty, item_id='okki:701')
        inventory = client.get(f'{BASE}/OB001/inventory')
        assert inventory.status_code == 200, inventory.text
        assert inventory.json()['data']['items'][0]['product_name'] == name

        db.execute(text("UPDATE lsordertest.okki_outbound_records SET update_time=:stamp, remark=:remark WHERE id='OB001'"),
                   {'stamp': fake['outbound']['update_time'], 'remark': fake['outbound']['remark']})
        _mirror_line(db, fake['outbound']['record_list'][0], str(item.product_id))
        db.commit()
        _assert_print_and_word(client, name=name, spec=spec, qty=qty, item_id='IT001')
    assert (old_name, old_spec, 2) != (name, spec, qty)


@pytest.mark.parametrize('boundary', ['shipped', 'presale', 'split', 'multiple_orders', 'price_only', 'fee_only'])
def test_print_preserves_independent_outbound_facts(db, pending_order, boundary):
    user, invoice, item, fake = pending_order
    if boundary == 'shipped':
        db.execute(text("UPDATE lsordertest.okki_outbound_records SET status=2 WHERE id='OB001'"))
    elif boundary == 'presale':
        invoice.order_type = 'presale'
    elif boundary == 'split':
        db.execute(text("UPDATE lsordertest.okki_outbound_records SET outbound_invoice_id='78' WHERE id='OB002'"))
        db.execute(text("UPDATE lsordertest.okki_outbound_record_items SET outbound_invoice_id='78', order_id='123' WHERE id='IT003'"))
    elif boundary == 'multiple_orders':
        db.execute(text("UPDATE lsordertest.okki_outbound_record_items SET outbound_invoice_id='77', order_id='456' WHERE id='IT003'"))
    if boundary == 'price_only':
        item.price_per_piece += 1
    elif boundary == 'fee_only':
        db.add(InvoiceItem(invoice_id=invoice.id, product_name='Other Items', product_display='Other Items',
                           product_kind='accessory', color='', quantity=1, total_price=1))
    else:
        item.product_id, item.sku_id, item.color = 102, 120, '#2B'
    invoice.sync_status = 'not_synced'
    db.commit()
    with _pc_client(db, user, PERMS) as client:
        if boundary == 'multiple_orders':
            assert client.get(f'{BASE}/OB001/print-data').status_code == 200
            assert client.get(f'{BASE}/OB001/word').status_code == 200
        else:
            _assert_print_and_word(client, name='Tape Hair/20/#1B/2.5g', spec='MODEL-13x4', qty=2)
    assert not fake['posts']


@pytest.mark.parametrize('change', ['replace', 'add', 'remove', 'unmapped', 'custom_mapped', 'custom_unmapped'])
@pytest.mark.parametrize('sync_status', ['not_synced', 'synced'])
def test_pending_document_checks_every_physical_order_line(db, pending_order, change, sync_status):
    user, invoice, item, fake = pending_order
    invoice.sync_status = sync_status
    if change in ('replace', 'remove'):
        db.delete(item)
    if change in ('replace', 'add'):
        db.add(InvoiceItem(invoice_id=invoice.id, product_id=102, sku_id=120,
            product_name='Tape Hair/20/#2B/2.5g', product_display='Tape Hair', color='#2B',
            quantity=2, price_per_piece=100, total_price=200,
            xiaoman_unique_id='101' if sync_status == 'synced' else None))
    if change in ('unmapped', 'custom_mapped', 'custom_unmapped'):
        item.product_id, item.sku_id, item.color = None, None, '#2B'
    if change.startswith('custom_'):
        item.item_type = 'custom'
        invoice.order_type = 'production'
    if change == 'custom_mapped':
        custom = CustomProduct(match_key='tape hair|20|#2b|2.5g', product_name='Tape Hair/20/#2B/2.5g',
                               product_display='Tape Hair', size='20', color='#2B', unit='2.5g',
                               okki_product_id=102, okki_sku_id=120)
        db.add(custom)
        db.flush()
        item.custom_product_id = custom.id
    db.commit()
    with _pc_client(db, user, PERMS) as client:
        if change in ('unmapped', 'custom_unmapped'):
            message = '先匹配订单产品和 SKU'
        elif sync_status == 'not_synced':
            message = '请有订单同步权限的业务员'
        else:
            message = '更多 → 同步订单'
        _blocked(client, message)
    assert not fake['posts']


@pytest.mark.parametrize('sale_count', [None, 3])
def test_missing_or_new_sale_count_cannot_hide_quantity_change(db, pending_order, sale_count):
    user, invoice, item, fake = pending_order
    db.execute(text("UPDATE lsordertest.okki_outbound_record_items SET sale_count=:count WHERE id='IT001'"),
               {'count': sale_count})
    item.quantity = 3
    db.commit()
    with _pc_client(db, user, PERMS) as client:
        _blocked(client, '更多 → 同步订单')


def test_backfilled_custom_line_matching_pending_outbound_remains_printable(db, pending_order):
    user, invoice, item, fake = pending_order
    custom = CustomProduct(match_key='matched-custom', product_name=item.product_name, product_display='Tape Hair',
                           size='20', color='#1B', unit='2.5g', okki_product_id=101, okki_sku_id=110)
    db.add(custom)
    db.flush()
    invoice.order_type = 'production'
    item.item_type, item.custom_product_id = 'custom', custom.id
    item.product_id = item.sku_id = None
    db.commit()
    with _pc_client(db, user, PERMS) as client:
        _assert_print_and_word(client, name=item.product_name, spec=item.model, qty=2)
        assert client.get(f'{BASE}/OB001/inventory').status_code == 200


def test_second_order_edit_invalidates_verified_outbound_before_mirror_catches_up(db, pending_order):
    user, invoice, item, fake = pending_order
    actor = {'sub': str(user.id), 'permissions': PERMS, 'roles': []}
    item.product_id, item.sku_id, item.color, item.product_name = 102, 120, '#2B', 'Tape Hair/20/#2B/2.5g'
    fake['order']['product_list'][0].update(product_id=102, sku_id=120, product_name=item.product_name)
    _save_commercial_fixture(db, invoice, fake)
    assert followup.run(db, invoice, actor)['status'] == 'done'
    with _pc_client(db, user, PERMS) as client:
        _assert_print_and_word(client, name=item.product_name, spec=item.model, qty=2, item_id='okki:701')
        item.xiaoman_unique_id = None
        invoice.sync_status = 'not_synced'
        db.commit()
        _blocked(client, '请有订单同步权限的业务员')
    assert len(fake['posts']) == 1


@pytest.mark.parametrize(('task_state', 'message'), [
    ('ordinary_pending', '5 分钟后刷新'), ('ordinary_running', '5 分钟后刷新'),
    ('linked_pending', '5 分钟后刷新'), ('linked_running', '5 分钟后刷新'),
    ('ordinary_terminal', '更多 → 同步订单'), ('linked_terminal', '更多 → 同步订单'),
    ('ordinary_uncertain', '处理待核对'), ('linked_expired', '处理待核对'),
    ('ordinary_superseded', '更多 → 同步订单'),
])
def test_block_message_uses_current_task_state(db, pending_order, task_state, message):
    user, invoice, item, fake = pending_order
    item.quantity = 3
    mode, state = task_state.split('_')
    status = {'terminal': 'done' if mode == 'ordinary' else 'manual',
              'expired': 'running', 'superseded': 'running'}.get(state, state)
    lease = beijing_now() + timedelta(minutes=-1 if state == 'expired' else 10)
    if mode == 'ordinary':
        db.add(OrdinaryOrderSyncTask(id='order-sync', invoice_id=invoice.id, version='fake-version',
            command_binding='fake-binding', created_by=user.id, status=status, lease_until=lease,
            active_invoice_id=None if state == 'terminal' else invoice.id, superseded=state == 'superseded',
            result={'outbound_sync': {'status': 'manual'}} if state == 'terminal' else None))
    else:
        db.add(InvoiceLinkedSync(id='linked-sync', invoice_id=invoice.id, request_key='linked-sync',
            request_hash='fake-hash', created_by=user.id, before={}, after={}, steps={}, status=status, lease_until=lease))
        if state != 'terminal':
            invoice.linked_sync_id = 'linked-sync'
    db.commit()
    with _pc_client(db, user, PERMS) as client:
        _blocked(client, message)
