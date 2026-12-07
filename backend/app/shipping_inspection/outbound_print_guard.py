"""Keep unverified physical order changes out of warehouse documents and inventory."""
from collections import Counter

from sqlalchemy import select, text

from app.core.time import beijing_now
from app.invoice.models import CustomProduct, Invoice, InvoiceItem, InvoiceLinkedSync, OrdinaryOrderSyncTask
from app.shipping_inspection import outbound_service as records, outbound_sync_plan as plans


class OutboundOrderChanged(ValueError):
    pass


def ensure_current_order_items(db, record, snapshot):
    order_id = record.get('order_id')
    if record.get('transaction_mode') == 'local' or not order_id or not order_id.isascii() or not order_id.isdecimal():
        return
    if 'status' not in records._table_columns(db, records.RECORDS_TABLE):
        return

    document_id = record['outbound_record_id']
    items = snapshot['items'] if snapshot else records.inspection_item_links(db, document_id)
    if not items or any(str(row.get('order_id')) != order_id for row in items):
        return
    physical_items = [row for row in items if plans.physical(row)]
    if any(not row.get('order_record_id') for row in physical_items):
        return  # Historical rows without an order-line link cannot prove a mismatch.

    invoice = db.execute(select(Invoice.id, Invoice.sync_status, Invoice.linked_sync_id).where(
        Invoice.xiaoman_order_id == order_id, Invoice.customer_id == record.get('company_id'),
        Invoice.transaction_mode == 'legacy', Invoice.order_type != 'presale')).one_or_none()
    if invoice is None:
        return
    order_lines = db.execute(select(InvoiceItem.xiaoman_unique_id, InvoiceItem.product_name, InvoiceItem.item_type,
        InvoiceItem.product_id, InvoiceItem.sku_id, InvoiceItem.quantity, CustomProduct.okki_product_id,
        CustomProduct.okki_sku_id).outerjoin(CustomProduct, CustomProduct.id == InvoiceItem.custom_product_id)
        .where(InvoiceItem.invoice_id == invoice.id)).mappings().all()
    wanted = [_order_line(line) for line in order_lines if plans.physical(line)]
    qty_key = 'qty' if snapshot else 'outbound_count'
    actual = [_outbound_line(row, qty_key) for row in physical_items]

    # Compare both sets, including additions without a remote line ID. A partial
    # allocation cannot be established by sale_count, which can reflect a newer order.
    needs_mapping = any(not product or not sku for _, product, sku, _ in wanted)
    if (needs_mapping or Counter(wanted) != Counter(actual)) and _single_pending_document(db, order_id, document_id):
        raise OutboundOrderChanged(_next_step(db, invoice, needs_mapping))


def _key(value):
    return str(value or '')


def _order_line(line):
    product, sku = (line['okki_product_id'], line['okki_sku_id']) if line['item_type'] == 'custom' else (
        line['product_id'], line['sku_id'])
    return _key(line['xiaoman_unique_id']), _key(product), _key(sku), plans.number(line['quantity'])


def _outbound_line(row, quantity_key):
    try:
        quantity = plans.number(row.get(quantity_key))
    except ValueError:
        quantity = None  # Incomplete mirror quantities cannot match an order line.
    return _key(row['order_record_id']), _key(row.get('product_id')), _key(row.get('sku_id')), quantity


def _single_pending_document(db, order_id, document_id):
    columns = records._record_columns(db)
    clauses, params = records.record_list_filters(db, columns, order_id=order_id)
    where = ' AND '.join(clauses)
    rows = db.execute(text(f"SELECT r.`{columns['id']}`, r.status "
        f"FROM `{records._schema()}`.`{records.RECORDS_TABLE}` r WHERE {where} LIMIT 2"), params).all()
    return len(rows) == 1 and str(rows[0][0]) == document_id and rows[0][1] == 1


def _next_step(db, invoice, needs_mapping):
    task = (db.get(InvoiceLinkedSync, invoice.linked_sync_id) if invoice.linked_sync_id else
            db.scalar(select(OrdinaryOrderSyncTask).where(OrdinaryOrderSyncTask.active_invoice_id == invoice.id,
                                                         OrdinaryOrderSyncTask.superseded.is_(False))))
    status = task.status if task and task.invoice_id == invoice.id else None
    if status == 'running' and (not task.lease_until or task.lease_until <= beijing_now()):
        status = 'uncertain'
    if invoice.sync_status == 'sync_uncertain' or status == 'uncertain':
        return '订单同步结果待核对。请有订单同步权限的业务员到订单列表选择“处理待核对”，关联同步请核对原任务。'
    if status in ('pending', 'running'):
        return '系统正在同步订单和原出库单，可能需要几分钟。请 5 分钟后刷新，仍未完成请联系原订单业务员核对任务。'
    if needs_mapping:
        return '订单明细尚未匹配。请业务员先匹配订单产品和 SKU，再由有订单同步权限的人员同步。'
    if invoice.sync_status != 'synced':
        if invoice.linked_sync_id:
            return '订单明细已修改。请有订单同步权限的业务员打开订单发票，继续原关联同步任务。'
        return '订单明细已修改。请有订单同步权限的业务员在订单发票选择“保存并同步”，或在订单列表选择“同步”。'
    return ('待出库明细与订单不一致，当前没有排队或运行中的同步任务。请同时有订单同步和发货检验编辑权限的人员在出库单'
            '“更多 → 同步订单”核对，确认整单后再同步。若看不到该入口，请联系原订单业务员或仓管。')
