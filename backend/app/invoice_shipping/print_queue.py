"""Transactional office label delivery. Only a new manual job can send a label twice."""
import base64
from datetime import timedelta
from hashlib import sha256
from hmac import compare_digest
from secrets import token_hex

from fastapi import HTTPException
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.time import beijing_now
from app.invoice_shipping import warehouse_queue
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob, Shipment

ONLINE_WINDOW = timedelta(seconds=90)
RECEIPT_WINDOW = timedelta(minutes=10)
UNCONFIRMED = "打印结果未确认，请检查出纸情况后再决定是否补打。"


def ready(device, now):
    return (device is not None and device.last_seen > now - ONLINE_WINDOW and
            not device.is_paused and not device.error and bool(device.printer))


def destination(db, carrier):
    # One hop only. A built-in channel may also be another carrier's destination.
    return db.scalar(select(PrintChannel.route_to).where(PrintChannel.carrier == carrier)) or carrier


def for_channel(code):
    return (PrintJob.channel_code == code) | (PrintJob.channel_code.is_(None) & (Shipment.carrier == code))


def active(db, code):
    return db.scalar(select(PrintJob.id).outerjoin(Shipment).where(
        for_channel(code), PrintJob.status == "printing").limit(1))


def printers(db, codes):
    if not codes:
        return {}
    now = beijing_now()
    query = select(PrintDevice).join(PrintChannel, (PrintChannel.carrier == PrintDevice.role) &
                                     (PrintChannel.device_id == PrintDevice.device_id)).where(
        PrintChannel.carrier.in_(codes), PrintChannel.is_paused.is_(False))
    return {device.role: device.printer for device in db.scalars(query) if ready(device, now)}


def enqueue(db, row, actor, source_version):
    now = beijing_now()
    db.add(PrintJob(shipment_id=row.id, channel_code=destination(db, row.carrier),
                    status="pending", created_at=now, updated_at=now,
                    created_by=actor, source_version=source_version))


def expire(db, carrier=None):
    now = beijing_now()
    query = update(PrintJob).where(
        PrintJob.shipment_id.is_not(None), PrintJob.status == "printing", PrintJob.updated_at <= now - RECEIPT_WINDOW)
    if carrier:
        query = query.where((PrintJob.channel_code == carrier) | (
            PrintJob.channel_code.is_(None) &
            PrintJob.shipment_id.in_(select(Shipment.id).where(Shipment.carrier == carrier))))
    db.execute(query.values(status="failed", error=UNCONFIRMED, updated_at=now, receipt_hash=None)
               .execution_options(synchronize_session=False))


def expire_unconfirmed():
    with SessionLocal.begin() as db:
        warehouse_queue.expire(db)
        if not get_settings().SHIPPING_SANDBOX:
            expire(db)


def lock_channel(db, carrier):
    # SQLite has no SELECT FOR UPDATE. Take the write lock before reading the owner.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(PrintChannel).where(PrintChannel.carrier == carrier)
                   .values(is_paused=PrintChannel.is_paused))
    channel = db.get(PrintChannel, carrier, with_for_update=True)
    if channel is None:
        raise HTTPException(503, "打印渠道尚未初始化，请联系管理员。")
    return channel


def lock_binding(db, body):
    channel = lock_channel(db, body.role)
    # The manager may have revoked a key between authentication and the write lock.
    if channel.key_hash != body._key_hash:
        raise HTTPException(401, "渠道密钥已更换，请重新绑定。")
    return channel


def _next(db, carrier):
    return db.execute(select(PrintJob.id, Shipment.id, Shipment.invoice_id)
                      .join(Shipment, PrintJob.shipment_id == Shipment.id)
                      .where(PrintJob.status == "pending", for_channel(carrier), Shipment.sandbox.is_(False))
                      .order_by(PrintJob.id).limit(1)).first()


def _reserve_shipment(db, body, candidate):
    from app.invoice.linked_sync_service import edit_version
    from app.invoice.service import get_invoice

    # Match manual reprint's lock order. No snapshot reads before the invoice
    # lock: MySQL REPEATABLE READ must see its latest item rows as well.
    job_id, shipment_id, invoice_id = candidate
    invoice = get_invoice(db, invoice_id, for_update=True)
    row = db.get(Shipment, shipment_id, with_for_update=True)
    job = db.get(PrintJob, job_id, with_for_update=True)
    if (not row or row.sandbox or row.invoice_id != invoice_id or
            not job or job.shipment_id != row.id or job.status != "pending" or
            (job.channel_code or row.carrier) != body.role):
        return None
    if active(db, body.role):
        return None

    job.updated_at = beijing_now()
    if (not invoice or invoice.status in {"cancelled", "cancel_pending"} or invoice.linked_sync_id or
            invoice.commerce_status in {"cancelled", "closed"} or invoice.customer_id != row.customer_id or
            edit_version(invoice) != job.source_version):
        job.status, job.error = "failed", "订单已变更、取消或正在同步，请先核对发货信息。"
        return None
    if row.status != "created" or not row.label_pdf:
        job.status, job.error = "failed", "没有可打印的正式面单。"
        return None

    return job, row.label_pdf


def _reserve(db, body, candidate, warehouse_id):
    channel = lock_binding(db, body)
    if channel.is_paused or channel.device_id != body.device_id:
        return None
    device = db.get(PrintDevice, (body.role, body.device_id), with_for_update=True)
    if (not ready(device, beijing_now()) or device.printer != body.printer
            or device.device_name != body.device_name):
        return None

    if channel.qr_warehouse_id != warehouse_id:
        return None
    if warehouse_id is not None:
        if not warehouse_queue.compatible(device.version) or active(db, body.role):
            return None
        result = warehouse_queue.reserve(db, body, channel, candidate)
    else:
        result = _reserve_shipment(db, body, candidate)
    if result is None:
        return None
    job, pdf = result
    receipt = token_hex(32)
    job.printer, job.device_id, job.device_name = device.printer, device.device_id, device.device_name
    job.status, job.receipt_hash = "printing", sha256(receipt.encode()).hexdigest()
    return job.id, pdf, receipt


def claim(db, body):
    if body.paused or body.error or not body.printer:
        return None
    with db.begin():
        channel = db.get(PrintChannel, body.role)
        warehouse_id = channel.qr_warehouse_id if channel else None
        if warehouse_id is None:
            if get_settings().SHIPPING_SANDBOX:
                return None
            candidate = _next(db, body.role)
        elif (not warehouse_queue.compatible(body.version) or channel.is_paused
              or channel.device_id != body.device_id or active(db, body.role)):
            return None
    if warehouse_id is not None:
        candidate = warehouse_queue.prepare(db, body, warehouse_id)
    if candidate is None:
        return None
    with db.begin():
        result = _reserve(db, body, candidate, warehouse_id)
    if result is None:
        return None
    # Once committed, even a lost HTTP response cannot trigger a second delivery.
    job_id, pdf, receipt = result
    return {"id": job_id, "pdf": base64.b64encode(pdf).decode("ascii"), "receipt": receipt}


def _lock_job(db, job_id):
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(PrintJob).where(PrintJob.id == job_id).values(status=PrintJob.status))
    return db.get(PrintJob, job_id, with_for_update=True)


def cancel(db, body):
    with db.begin():
        job = _lock_job(db, body.id)
        if job and job.label_job_id is not None and job.status == "pending":
            warehouse_queue.cancel(db, job, beijing_now())
            job.device_id, job.device_name = body.device_id, body.device_name
            return
        if get_settings().SHIPPING_SANDBOX:
            raise HTTPException(409, "测试环境不能撤销正式打印任务。")
        if not job or job.status != "pending" or db.get(Shipment, job.shipment_id).sandbox:
            raise HTTPException(409, "只能撤销等待打印的任务，请刷新后核对出纸情况。")
        job.status, job.error, job.updated_at = "cancelled", "已撤销打印排队，物流单仍有效。", beijing_now()
        job.device_id, job.device_name = body.device_id, body.device_name


def finish(db, body):
    with db.begin():
        job = _lock_job(db, body.id)
        if (not job or job.device_id != body.device_id or job.device_name != body.device_name or
                job.printer != body.printer or not job.receipt_hash or
                not compare_digest(job.receipt_hash, sha256(body.receipt.encode()).hexdigest()) or
                (job.channel_code or db.get(Shipment, job.shipment_id).carrier) != body.role):
            raise HTTPException(409, "回执无效或已超时，请核对打印结果。")
        status = "sent" if body.sent else "failed"
        if job.status == status:
            return
        if job.status != "printing":
            raise HTTPException(409, "已有不同的打印结果，请核对出纸情况。")
        now = beijing_now()
        if job.updated_at > now - RECEIPT_WINDOW:
            job.status, job.updated_at = status, now
            job.error = None if body.sent else (body.message or UNCONFIRMED)
            if job.label_job_id is not None:
                warehouse_queue.finish(db, job, now, body.sent)
            return
        job.status, job.error, job.updated_at, job.receipt_hash = "failed", UNCONFIRMED, now, None
        if job.label_job_id is not None:
            warehouse_queue.finish(db, job, now, False)
    raise HTTPException(409, "回执已超时，请核对打印结果。")
