"""Live GET-only proof for changing the customer of an already bound stock order."""
from copy import deepcopy
from types import SimpleNamespace

import httpx

from app.invoice.screenshot_source import normalize_order_name
from app.invoice import okki_client, shipment_outbound_evidence
from app.receipt import remote, sync_service
from app.shipping_inspection.outbound_sync_plan import canonical_identity, index, number


def text(value, label, maximum=256):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f'{label}不完整，请先在小满核对')
    return value.strip()


def optional_text(value, maximum):
    if value in (None, ''):
        return None
    return text(value, '联系人资料', maximum)


def customer_fields(order, company):
    """Only the contact explicitly bound to this order can supply contact details.

    The company address is not a shipping address. No previous invoice lookup is
    allowed here; an unproven address/phone is explicitly cleared in the preview.
    """
    company_id = canonical_identity(order.get('company_id'))
    if not isinstance(company, dict) or canonical_identity(company.get('company_id')) != company_id:
        raise ValueError('目标客户身份不一致')
    values = dict(customer_id=company_id, customer_name=text(company.get('name'), '客户名称'),
                  customer_grade=None, contact_name=None, contact_phone=None,
                  contact_email=None, delivery_address=None)
    contact_id = order.get('customer_id')
    if contact_id in (None, '', 0, '0'):
        return values
    contact_id = canonical_identity(contact_id)
    contacts = company.get('customers')
    if not isinstance(contacts, list) or any(not isinstance(row, dict) for row in contacts):
        raise ValueError('本单联系人资料不完整')
    matches = [row for row in contacts if str(row.get('customer_id')) == contact_id]
    if len(matches) != 1 or str(matches[0].get('company_id')) != company_id:
        raise ValueError('本单联系人不属于目标客户或存在重复')
    contact = matches[0]
    values['contact_name'] = text(contact.get('name'), '本单联系人')
    values['contact_email'] = optional_text(contact.get('email'), 256)
    phones = contact.get('tel_list')
    if phones is not None:
        if not isinstance(phones, list) or any(not isinstance(row, list) or len(row) != 2
                or any(not isinstance(part, str) for part in row) for row in phones):
            raise ValueError('本单联系人电话格式不完整')
        numbers = {''.join(part.strip() for part in row) for row in phones if row[1].strip()}
        if len(numbers) == 1:
            values['contact_phone'] = optional_text(next(iter(numbers)), 100)
    return values


def verify_documents(local, order, receipts, outbound, company):
    """No local mutation: preserve gross/net, source numbers and identities."""
    if not isinstance(order, dict):
        raise ValueError('小满订单详情不完整')
    remote.verify_order_reference(order, local['order_id'])
    if str(order.get('order_no')) != local['order_no']:
        raise ValueError('小满原订单编号不一致')
    if local.get('expected_name') and normalize_order_name(order.get('name')) != normalize_order_name(local['expected_name']):
        raise ValueError('小满原订单名称与方舟不一致，请先核对原单')
    canonical_identity(order.get('status'))
    text(order.get('update_time'), '订单版本', 32)
    if order.get('currency') != local['currency']:
        raise ValueError('小满订单币种不一致')
    remote.verify_order_amounts(order, remote.money(local['total']) - remote.money(local['surcharge']))
    company_id = canonical_identity(order.get('company_id'))
    values = customer_fields(order, company)
    if company_id == local['customer_id']:
        raise ValueError('本单客户已一致，无需校准')
    expected = index(local['receipts'], 'xiaoman_receipt_id')
    actual = index(receipts, 'cash_collection_id')
    if not expected or set(expected) != set(actual):
        raise ValueError('原回款缺失、增加或重复，请先核对')
    for identity, row in expected.items():
        detail = actual[identity]
        if str(detail.get('company_id')) != company_id:
            raise ValueError('订单与回款客户不一致')
        if str(detail.get('cash_collection_no')) != row['xiaoman_receipt_no']:
            raise ValueError('原回款编号不一致')
        text(detail.get('update_time'), '回款版本', 32)
        if str(detail.get('collect_status')) != '1':
            raise ValueError('原回款尚未生效')
        dto = SimpleNamespace(**row)
        from datetime import date
        dto.collection_date = date.fromisoformat(row['collection_date'])
        dto.amount, dto.bank_charge = remote.money(row['amount']), remote.money(row['bank_charge'])
        if (not detail.get('type') or detail['type'] != row['payment_type']
                or detail.get('payment_type', detail['type']) != detail['type']):
            raise ValueError('小满原回款方式与方舟不一致，请先核对回款')
        if not sync_service.matches(dto, detail):
            raise ValueError('原回款订单、金额、币种或资金口径不一致')
    if not isinstance(outbound, dict) or str(outbound.get('outbound_invoice_id')) != local['outbound_id']:
        raise ValueError('原出库单身份不一致')
    if str(outbound.get('serial_id')) != local['outbound_no']:
        raise ValueError('原出库单编号不一致')
    if str(outbound.get('status')) not in {'1', '2'}:
        raise ValueError('原出库单状态不可确认')
    if str((outbound.get('company_info') or {}).get('id')) != company_id:
        raise ValueError('订单与出库单客户不一致')
    if outbound.get('currency') != local['currency']:
        raise ValueError('原出库单币种不一致')
    canonical_identity((outbound.get('invoice_warehouse_info') or {}).get('id'))
    text(outbound.get('update_time'), '出库版本', 32)
    lines = index(outbound.get('record_list'), 'order_record_id')
    index(outbound.get('record_list'), 'outbound_record_id')
    products = index(order.get('product_list'), 'unique_id')
    if not lines or set(lines) != set(products):
        raise ValueError('出库明细与原订单不完整对应')
    total = 0
    for identity, line in lines.items():
        if str(line.get('order_id')) != local['order_id']:
            raise ValueError('出库单关联其他订单，不能校准')
        product = products[identity]
        for field in ('product_id', 'sku_id'):
            if canonical_identity(line.get(field)) != canonical_identity(product.get(field)):
                raise ValueError('出库商品与原订单不一致')
        count = number(line.get('outbound_count'))
        if count <= 0 or count != number(product.get('count')):
            raise ValueError('出库数量与原订单不一致')
        total += count
    if total != number(outbound.get('product_total_count')):
        raise ValueError('出库总数量不完整')
    return values


def _receipts(db, local):
    # The normal receipt index is cached. This operation deliberately scans live.
    with httpx.Client() as client:
        listed = remote._window_order_receipts(db, local['order_id'], page_size=2000, client=client)
    ids = index(listed, 'cash_collection_id')
    if set(ids) != {row['xiaoman_receipt_id'] for row in local['receipts']}:
        raise ValueError('原回款缺失、增加或重复，请先核对')
    receipts = [remote.receipt_info(db, identity) for identity in sorted(ids)]
    for detail in receipts:
        listed_row = ids[str(detail['cash_collection_id'])]
        for field in ('order_id', 'currency', 'collect_status', 'update_time'):
            if str(listed_row.get(field)) != str(detail.get(field)):
                raise ValueError('回款在核对期间变化，请重新预览')
        if remote.money(listed_row.get('amount')) != remote.money(detail.get('amount')):
            raise ValueError('回款在核对期间变化，请重新预览')
    return receipts


def read(db, local):
    """Two complete reads detect intervening edits, not an atomic remote snapshot.

    A source can still change after its last GET or before the local commit.
    No local document lock is held here and no supplier write is performed.
    """
    order = remote.read(db, '/v1/invoices/order/info', {'order_id': local['order_id']})
    remote.verify_order_reference(order, local['order_id'])
    if not remote.order_active(db, order):
        raise ValueError('原订单已删除或不在有效列表')
    receipts = _receipts(db, local)
    related = shipment_outbound_evidence.find_related(db, order)
    if len(related) != 1:
        raise ValueError('出库关联不唯一，不能校准')
    company = okki_client.get_company_info(db, int(canonical_identity(order.get('company_id'))))
    fields = verify_documents(local, order, receipts, related[0], company)
    # Repeat association discovery as well as details: a new/deleted/relinked
    # receipt or outbound need not update the original order's timestamp.
    latest_related = shipment_outbound_evidence.find_related(db, order)
    latest_receipts = _receipts(db, local)
    latest_company = okki_client.get_company_info(db, int(canonical_identity(order.get('company_id'))))
    latest = remote.read(db, '/v1/invoices/order/info', {'order_id': local['order_id']})
    if (latest != order or latest_receipts != receipts or latest_related != related
            or latest_company != company or not remote.order_active(db, latest)):
        raise ValueError('订单、回款、出库或客户资料在核对期间变化，请重新预览')
    verify_documents(local, latest, latest_receipts, latest_related[0], latest_company)
    return {'fields': fields, 'order': deepcopy(order), 'receipts': receipts, 'outbound': related[0]}
