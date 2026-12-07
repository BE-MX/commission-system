"""Keep changed order lines out of warehouse printouts until the original outbound is verified."""
from sqlalchemy import select, text

from app.invoice.models import Invoice, InvoiceItem
from app.shipping_inspection import outbound_service as records


def ensure_current_order_items(db, record, snapshot):
    order_id = record.get('order_id')
    if record.get('transaction_mode') == 'local' or not order_id or not order_id.isascii() or not order_id.isdecimal():
        return

    if 'status' not in records._table_columns(db, records.RECORDS_TABLE):
        return

    document_id = record['outbound_record_id']
    if snapshot:
        items = snapshot['items']
        quantity_key = 'qty'
    else:
        items = records.inspection_item_links(db, document_id)
        quantity_key = 'outbound_count'
        # A sale line can be split across batches. Do not compare a partial
        # allocation with the order's full quantity, even before a second sheet exists.
        if any(row.get('sale_count') != row[quantity_key] for row in items):
            return
    if not items or any(str(row.get('order_id')) != order_id or not row.get('order_record_id') for row in items):
        return

    outbound = {str(row['order_record_id']): row for row in items}
    if len(outbound) != len(items):
        return
    order_lines = db.execute(select(InvoiceItem.xiaoman_unique_id, InvoiceItem.product_id, InvoiceItem.sku_id,
        InvoiceItem.quantity, Invoice.sync_status).join(Invoice).where(Invoice.xiaoman_order_id == order_id,
        Invoice.customer_id == record.get('company_id'), Invoice.transaction_mode == 'legacy',
        Invoice.order_type != 'presale', InvoiceItem.item_type == 'stock')).all()

    # Product/SKU is the stock identity for color, length, weight and model.
    # Only compare rows with the same order-line identity and both sides mapped.
    for line in order_lines:
        current = outbound.get(line.xiaoman_unique_id)
        if not current or not line.product_id or not line.sku_id or not current.get('product_id') or not current.get('sku_id'):
            continue
        ordered = (str(line.product_id), str(line.sku_id), line.quantity)
        fulfilled = (str(current['product_id']), str(current['sku_id']), current[quantity_key])
        if ordered == fulfilled:
            continue
        if not _single_pending_document(db, order_id, document_id):
            return
        if line.sync_status == 'synced':
            raise ValueError('订单明细已更新，出库单尚未同步。请等待同步完成，或在出库单选择“同步订单”核对')
        raise ValueError('订单明细已修改。请先在订单发票同步最新订单，并等出库单更新后再打印或下载')


def _single_pending_document(db, order_id, document_id):
    columns = records._record_columns(db)
    clauses, params = records.record_list_filters(db, columns, order_id=order_id)
    where = ' AND '.join(clauses)
    rows = db.execute(text(f"SELECT r.`{columns['id']}`, r.status "
        f"FROM `{records._schema()}`.`{records.RECORDS_TABLE}` r WHERE {where} LIMIT 2"), params).all()
    return len(rows) == 1 and str(rows[0][0]) == document_id and rows[0][1] == 1
