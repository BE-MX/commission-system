"""Lock and capture every local dependency before/after GET-only reconciliation."""
from copy import deepcopy
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import text

from app.core.time import beijing_now
from app.invoice.screenshot_source import normalize_order_name
from app.invoice import edit_authority, detail_access, order_sync_queue, order_push_facts, outbound_create_facts
from app.invoice import customer_reconcile_photos as photo_policy
from app.invoice.models import Invoice, InvoiceItem, InvoiceLinkedSync, OkkiOutboundTask
from app.invoice.lifecycle_guard import ensure_mutable
from app.commerce_transition.models import SendingClaim
from app.receipt import access, deletion_service
from app.receipt.models import Receipt, ReceiptIntent, ReceiptAttachment, ReceiptAttempt
from app.shipping_inspection import outbound_service as mirror, outbound_sync_state, outbound_facts
from app.shipping_inspection.models import ShippingInspection, ShippingInspectionPhoto, ShippingOperationEvent
from app.shipping_inspection.waybill_scope_service import require_scope
from app.shipping_inspection.outbound_sync_plan import digest, canonical_identity

PERMISSIONS = ('invoice:write', 'receipt:admin', 'shipping_inspection:admin')


def row_state(row):
    return {column.name: deepcopy(getattr(row, column.name)) for column in row.__table__.columns} if row else None


def rows(db, model, **filters):
    return db.query(model).filter_by(**filters).order_by(model.id).populate_existing().with_for_update().all()


def original_order_number(db, invoice):
    if invoice.xiaoman_order_no:
        return invoice.xiaoman_order_no
    # Regular pushes may persist only the remote ID. The mirror can still show
    # the former customer, so use it solely to corroborate the original number.
    identity = canonical_identity(invoice.xiaoman_order_id)
    if not {'order_id', 'order_no', 'name'} <= mirror._table_columns(db, 'okki_orders'):
        raise ValueError('小满订单编号暂未同步，请稍后重新预览')
    table = f"`{mirror._schema()}`.`okki_orders`"
    matches = db.execute(text(f"SELECT order_id, order_no, name FROM {table} WHERE order_id=:id LIMIT 2"),
                         {'id': identity}).mappings().all()
    if len(matches) != 1 or str(matches[0]['order_id']) != identity:
        raise ValueError('未能唯一找到小满原订单，请核对后重新预览')
    number = str(matches[0]['order_no'] or '').strip()
    if not number or normalize_order_name(matches[0]['name']) != normalize_order_name(invoice.invoice_no):
        raise ValueError('小满原订单编号缺失或名称不一致，请核对后重新预览')
    ids = db.execute(text(f"SELECT order_id FROM {table} WHERE order_no=:number LIMIT 2"),
                     {'number': number}).scalars().all()
    if len(ids) != 1 or str(ids[0]) != identity or db.query(Invoice.id).filter(
            Invoice.id != invoice.id, Invoice.xiaoman_order_no == number).first():
        raise ValueError('小满订单编号对应多笔订单，请先核对原单')
    return number


def check_receipt_delivery(db, receipt):
    if receipt.lease_until and receipt.lease_until > beijing_now():
        raise ValueError('原回款仍在处理中，请稍后重新预览')
    if (receipt.send_phase not in (None, 'verified') or receipt.recovery_kind or receipt.next_attempt_at
            or receipt.last_error or (receipt.lease_until and receipt.send_phase != 'verified')):
        raise ValueError('原回款尚未完成核对，请先检查回款状态')
    attempts = db.query(ReceiptAttempt).filter_by(receipt_id=receipt.id).order_by(
        ReceiptAttempt.token).populate_existing().with_for_update().all()
    if any(a.remote_id is not None and (a.remote_id != receipt.xiaoman_receipt_id or not a.handled_at
            or a.remote_no and a.remote_no != receipt.xiaoman_receipt_no) for a in attempts):
        raise ValueError('原回款的发送结果不一致或尚未处理，请先核对回款')
    return [row_state(a) for a in attempts]


def locate(db, invoice):
    link, headers, items = mirror._link(db)
    if link != 'invoice' or 'order_id' not in mirror._table_columns(db, mirror.ITEMS_TABLE):
        raise ValueError('出库镜像缺少原订单关联')
    identities = db.execute(text(f"""SELECT DISTINCT r.`{headers['id']}`
        FROM `{mirror._schema()}`.`{mirror.RECORDS_TABLE}` r
        JOIN `{mirror._schema()}`.`{mirror.ITEMS_TABLE}` i
          ON i.`{items['invoice_id']}` = r.`{headers['invoice_id']}`
        WHERE i.order_id=:order_id AND {mirror.deleted_clause(db, headers)}"""),
        {'order_id': invoice.xiaoman_order_id}).scalars().all()
    if len(identities) != 1:
        raise ValueError('原出库关联不唯一或镜像尚未到达')
    return str(identities[0])


def header(db, record_id):
    required = {'outbound_invoice_id', 'serial_id', 'remark', 'warehouse_id', 'update_time'}
    if not required <= mirror._table_columns(db, mirror.RECORDS_TABLE):
        return {}  # Customer alignment is independent; incomplete photo proof stays recheck.
    row = db.execute(text(f"""SELECT outbound_invoice_id,serial_id,remark,warehouse_id,update_time
        FROM `{mirror._schema()}`.`{mirror.RECORDS_TABLE}` WHERE id=:id"""), {'id': record_id}).mappings().one()
    return {**dict(row), 'outbound_invoice_id': str(row['outbound_invoice_id']),
            'warehouse_id': str(row['warehouse_id']) if row['warehouse_id'] else None,
            'update_time': str(row['update_time']) if row['update_time'] else None}


@dataclass
class Capture:
    invoice: object
    actor: dict
    receipts: list
    intents: list
    record: dict
    header: dict
    links: list
    event: object
    inspection: object
    photos: list
    history: object
    fingerprint: str
    local: dict


def capture(db, identity, user):
    invoice, actor = edit_authority.prepare_recovery(db, identity, user, *PERMISSIONS)
    actor = {**actor, 'sub': str(actor['id'])}
    if invoice.source_type not in {'manual', 'okki_screenshot', 'external_api'}:
        raise ValueError('仅支持人工或导入来源的普通库存单，客户门户订单不支持此操作')
    if invoice.transaction_mode != 'legacy' or invoice.order_type != 'stock' or not invoice.xiaoman_order_id:
        raise ValueError('仅支持已绑定小满的普通库存单')
    if invoice.local_customer_id is not None:
        raise ValueError('本单已有本地客户绑定，请先单独核对')
    ensure_mutable(db, invoice)
    if invoice.status not in {'synced', 'sync_failed', 'ready'} or invoice.sync_status not in {'synced', 'sync_failed'}:
        raise ValueError('订单状态待核对，暂不能校准')
    if invoice.linked_sync_id or invoice.sync_attempt and invoice.sync_attempt.get('status') not in {'done', 'failed'}:
        raise ValueError('订单有活动或待核对任务')
    order_sync_queue.validate_execution(db, invoice)
    if order_push_facts.unresolved(db, invoice) or outbound_create_facts.unresolved(db, invoice.id):
        raise ValueError('原发送事实尚未核对')
    claims = rows(db, SendingClaim, invoice_id=invoice.id)
    if any(row.status in {'sending', 'unknown'} or row.active_invoice_key is not None for row in claims):
        raise ValueError('原发送任务尚未结束')
    tasks = rows(db, OkkiOutboundTask, invoice_id=invoice.id)
    linked = rows(db, InvoiceLinkedSync, invoice_id=invoice.id)
    if any(row.status not in {'done', 'skipped'} or (row.reason or '').startswith('delete_') for row in tasks):
        raise ValueError('原出库任务尚未结束')
    if any(row.status not in {'done', 'closed'} for row in linked):
        raise ValueError('原关联同步任务尚未结束')
    items = rows(db, InvoiceItem, invoice_id=invoice.id)
    access.ensure_invoice(db, invoice, actor)
    receipts = rows(db, Receipt, invoice_id=invoice.id)
    if not receipts:
        raise ValueError('未找到已确认原回款')
    attempts = []
    for row in receipts:
        if (row.status != 'active' or row.sync_status != 'synced' or row.collect_status != 1
                or row.batch_id is not None or row.receivable_id is not None or row.purpose != 'ordinary'
                or row.customer_id != invoice.customer_id or row.currency != invoice.currency
                or row.xiaoman_order_id != invoice.xiaoman_order_id or not row.xiaoman_receipt_id
                or not row.xiaoman_receipt_no or row.reversed_amount or row.reversed_bank_charge
                or deletion_service.pending(db, row)):
            raise ValueError('原回款存在批次、未生效或待核对状态')
        attempts.extend(check_receipt_delivery(db, row))
    intents = rows(db, ReceiptIntent, invoice_id=invoice.id)
    for intent in intents:
        if (intent.status != 'converted' or intent.receipt_id not in {row.id for row in receipts}
                or intent.customer_id != invoice.customer_id or intent.currency != invoice.currency
                or intent.lease_until):
            raise ValueError('原回款意图尚未完整转换')
    attachments = rows(db, ReceiptAttachment, invoice_id=invoice.id)
    known = {row.id: row for row in attachments}
    for row in receipts:
        for attachment in row.attachment_ids or []:
            if attachment not in known or known[attachment].receipt_id != row.id:
                raise ValueError('原回款凭证归属不完整')
    record_id = locate(db, invoice)
    scope = detail_access.outbound_scope(db, actor)
    record = mirror.get_outbound_record(db, record_id, okki_user_id=scope)
    if not record:
        raise HTTPException(404, '原出库单不在当前范围')
    canonical_identity(record.get('outbound_invoice_id'))
    event = db.query(ShippingOperationEvent).filter_by(scope=outbound_sync_state.SCOPE,
        request_id=record_id).populate_existing().with_for_update().one_or_none()
    if event is None or event.action in outbound_sync_state.BLOCKED:
        raise ValueError('出库核对记录缺失或任务尚未结束')
    if outbound_facts.unresolved(db, record_id):
        raise ValueError('原出库发送事实尚未核对')
    deletions = rows(db, ShippingOperationEvent, scope='outbound-delete', outbound_record_id=record_id)
    if any(row.action != 'delete_failed' for row in deletions):
        raise ValueError('原出库删除任务尚未结束')
    inspection = db.query(ShippingInspection).filter_by(outbound_record_id=record_id).populate_existing().with_for_update().one_or_none()
    photos = []
    if inspection:
        if inspection.local_outbound_id:
            raise ValueError('本地出库验货不适用此入口')
        require_scope(db, inspection, actor['id'], actor['roles'], actor['permissions'])
        photos = rows(db, ShippingInspectionPhoto, inspection_id=inspection.id)
    links = mirror.inspection_item_links(db, record_id)
    # The display projection supplies NULL aliases for absent historical columns.
    # Evidence must retain absence instead of treating those aliases as real NULLs.
    columns = mirror._table_columns(db, mirror.ITEMS_TABLE)
    links = [{key: value for key, value in row.items()
              if key not in photo_policy.LINE_FIELDS or key in columns} for row in links]
    raw_header = header(db, record_id)
    history = db.query(ShippingOperationEvent).filter(
        ShippingOperationEvent.outbound_record_id == record_id,
        ShippingOperationEvent.scope != outbound_sync_state.SCOPE,
        ShippingOperationEvent.action != 'scan',  # Viewing an inspection never changes its evidence.
    ).order_by(ShippingOperationEvent.id.desc()).populate_existing().with_for_update().first()
    order_no = original_order_number(db, invoice)
    state = {'order_no': order_no, 'receipt_attempts': attempts,
             'invoice': row_state(invoice), 'items': [row_state(row) for row in items],
             'receipts': [row_state(row) for row in receipts], 'intents': [row_state(row) for row in intents],
             'attachments': [row_state(row) for row in attachments], 'tasks': [row_state(row) for row in tasks],
             'linked': [row_state(row) for row in linked], 'claims': [row_state(row) for row in claims],
             'record': record, 'header': raw_header, 'links': links, 'event': row_state(event),
             'inspection': row_state(inspection), 'photos': [row_state(row) for row in photos], 'history': row_state(history)}
    fields = ('xiaoman_receipt_id', 'xiaoman_receipt_no', 'xiaoman_order_id', 'currency', 'amount', 'bank_charge', 'payment_type')
    local = {'order_id': str(invoice.xiaoman_order_id), 'order_no': order_no,
             'expected_name': None if invoice.xiaoman_order_no else invoice.invoice_no,
             'customer_id': invoice.customer_id, 'currency': invoice.currency,
             'total': str(invoice.total_amount), 'surcharge': str(invoice.surcharge_amount or 0),
             'outbound_id': str(record['outbound_invoice_id']), 'outbound_no': record['outbound_no'],
             'receipts': [{**{field: str(getattr(row, field)) for field in fields},
                           'collection_date': row.collection_date.isoformat()} for row in receipts]}
    return Capture(invoice, actor, receipts, intents, record, raw_header, links, event, inspection, photos,
                   history, digest(state), local)


def photo_plan(state, evidence):
    return photo_policy.plan(state.invoice, state.header, state.links, state.inspection, state.photos,
                             state.event, state.history, evidence['outbound'])
