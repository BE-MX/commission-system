"""Warehouse work on Ark Print. Each PDF is an independently receipted ticket."""
import json
import logging
import re
from datetime import timedelta
from hashlib import sha256

from sqlalchemy import select

from app.core.time import beijing_now, to_beijing_time
from app.inventory.models import Warehouse
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob
from app.qr_inventory.models import StockLabel, StockLabelPrintJob as Label
from app.qr_inventory.print_agent_service import PDF_PAGES, QUEUE_EXPIRE_MINUTES, display_status

logger = logging.getLogger(__name__)
WAIT = timedelta(minutes=QUEUE_EXPIRE_MINUTES)
RECEIPT = timedelta(minutes=10)


def compatible(version):
    if not version or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        return False
    return tuple(map(int, version.split("."))) >= (1, 1, 0)


def code(warehouse_id):
    return f"WH{warehouse_id}"


def _version(label):
    state = [label.id, label.warehouse_id, label.delivered_count, label.label_count, label.payload_text]
    return sha256(json.dumps(state).encode()).hexdigest()


def enqueue(db, label):
    channel = code(label.warehouse_id)
    if len(channel) > 8:
        raise ValueError("仓库编号超出打印助手渠道长度，请联系管理员")
    now = beijing_now()
    db.add(PrintJob(label_job_id=label.id, channel_code=channel, status="pending",
                    created_at=now, updated_at=now, created_by=label.created_by or 0,
                    source_version=_version(label)))
    db.flush()


def printer_status(db, warehouse_id):
    from app.invoice_shipping.print_queue import ONLINE_WINDOW, ready

    channel = db.scalar(select(PrintChannel).where(PrintChannel.qr_warehouse_id == warehouse_id))
    device = db.get(PrintDevice, (channel.carrier, channel.device_id)) if channel and channel.device_id else None
    now = beijing_now()
    if not channel:
        state = "not_installed"
    elif channel.is_paused:
        state = "paused"
    elif not device or device.last_seen <= now - ONLINE_WINDOW:
        state = "agent_offline"
    else:
        state = "ready" if ready(device, now) else "printer_offline"
    return {"state": state, "ready": state == "ready", "channel": code(warehouse_id),
            "printer_name": device.printer if device else "", "agents": []}


def _stop(job, label, now, message, *, cancelled=False, uncertain=False):
    job.status = "cancelled" if cancelled else "failed"
    job.updated_at, job.error = now, message
    if label.status == "cancelled":
        return
    label.status = "unconfirmed" if uncertain else "failed"
    label.finished_at, label.last_error = now, message


def _label(db, job):
    return db.get(Label, job.label_job_id, with_for_update=True, populate_existing=True)


def expire(db, channel=None):
    now = beijing_now()
    query = select(PrintJob).where(PrintJob.label_job_id.is_not(None),
        ((PrintJob.status == "pending") & (PrintJob.created_at < now - WAIT)) |
        ((PrintJob.status == "printing") & (PrintJob.updated_at <= now - RECEIPT)))
    if channel:
        query = query.where(PrintJob.channel_code == channel)
    for job in db.scalars(query.order_by(PrintJob.id).with_for_update()):
        label = _label(db, job)
        if job.status == "printing":
            job.receipt_hash = None
            _stop(job, label, now, "打印回执超时，请核对出纸。", uncertain=True)
        else:
            _stop(job, label, now, "排队已过期，请核对后重新打印。")
            if label.status != "cancelled":
                label.status = "expired"


def prepare(db, body, warehouse_id):
    """Release the read transaction before rendering. Recheck the snapshot under lock."""
    with db.begin():
        row = db.execute(select(PrintJob.id, Label.payload_text, Label.delivered_count)
                         .join(Label, Label.id == PrintJob.label_job_id)
                         .where(PrintJob.channel_code == body.role, PrintJob.status == "pending",
                                Label.warehouse_id == warehouse_id)
                         .order_by(PrintJob.id).limit(1)).first()
    if row is None:
        return None
    try:
        from app.qr_inventory.label_pdf import render
        items = json.loads(row.payload_text)
        pdf = render(items[row.delivered_count:row.delivered_count + PDF_PAGES])
    except Exception:
        logger.exception("Could not render warehouse ticket %d", row.id)
        pdf = None
    return row.id, pdf


def reserve(db, body, channel, candidate):
    job_id, pdf = candidate
    job = db.get(PrintJob, job_id, with_for_update=True)
    if not job or job.status != "pending" or not job.label_job_id or job.channel_code != body.role:
        return None
    label = _label(db, job)
    warehouse = db.get(Warehouse, label.warehouse_id, with_for_update=True)
    now = beijing_now()
    if (channel.qr_warehouse_id != label.warehouse_id or not warehouse or not warehouse.active
            or label.protocol != "PDF" or label.status != "generated" or _version(label) != job.source_version):
        _stop(job, label, now, "仓库或标签内容已变更，请重新核对。")
        return None
    if display_status(label, now) == "expired":
        _stop(job, label, now, "标签排队已过期。")
        label.status = "expired"
        return None
    if label.reason == "place":
        place = db.scalar(select(StockLabel).where(StockLabel.print_job_id == label.id,
                          StockLabel.warehouse_id == warehouse.id, StockLabel.kind == "place",
                          StockLabel.status == "active").with_for_update())
        if not place or place.code != json.loads(label.payload_text)[0]["code"]:
            _stop(job, label, now, "仓位码已失效，禁止打印。")
            label.status = "blocked"
            return None
    elif label.reason != "lot_label" or not label.lot_id or not warehouse.lot_activated:
        _stop(job, label, now, "此仓库尚未启用批次管理。")
        return None
    if not pdf:
        _stop(job, label, now, "标签文件生成失败，请联系管理员。")
        return None
    label.status, label.claimed_at, label.heartbeat_at = "printing", now, now
    label.claimed_by, label.printer_name = body.device_id, body.printer[:128]
    label.attempt_count += 1
    job.updated_at = now
    return job, pdf


def finish(db, job, now, sent):
    label = _label(db, job)
    if not sent:
        _stop(job, label, now, job.error or "请核对出纸。", uncertain=True)
        return
    label.delivered_count = min(label.label_count, label.delivered_count + PDF_PAGES)
    if label.status == "cancelled":
        return
    if label.delivered_count == label.label_count:
        label.status, label.finished_at = "printed", now
    else:
        label.status, label.queued_at = "generated", now
        enqueue(db, label)


def cancel(db, job, now):
    _stop(job, _label(db, job), now, "管理端已取消剩余标签。", cancelled=True)


def cancel_inbound(db, request_key):
    # Take the same ticket -> label -> warehouse lock order as claim. Never
    # recall paper already spooled, but don't enqueue more after a reversal.
    label_id = db.scalar(select(Label.id).where(Label.request_key == request_key, Label.protocol == "PDF"))
    if label_id is None:
        return
    ticket = db.scalar(select(PrintJob).where(PrintJob.label_job_id == label_id)
                       .order_by(PrintJob.id.desc()).limit(1).with_for_update().execution_options(populate_existing=True))
    if ticket is None:
        return
    label = _label(db, ticket)
    now = beijing_now()
    if ticket.status == "pending":
        _stop(ticket, label, now, "入库已撤销，停止打印。", cancelled=True)
    label.status, label.finished_at = "cancelled", now
    label.last_error = "入库已撤销，未发送部分已取消。请核对并移除已出纸的标签。"


def history(db, visible):
    codes = [name for name, channel in visible.items() if channel.qr_warehouse_id is not None]
    if not codes:
        return []
    query = select(PrintJob, Label.reason, Label.label_count).join(Label, PrintJob.label_job_id == Label.id).where(
        PrintJob.channel_code.in_(codes))
    pending = query.where(PrintJob.status.in_(("pending", "printing"))).order_by(PrintJob.id)
    recent = query.where(PrintJob.status.in_(("sent", "failed", "cancelled"))).order_by(PrintJob.id.desc()).limit(50)
    return [{"id": job.id, "carrier": job.channel_code, "channel": job.channel_code,
             "tracking_no": f"{'仓位' if reason == 'place' else '批次'} #{job.label_job_id} · 共{count}张",
             "printer": job.printer or "", "status": job.status, "error": job.error or "",
             "device_name": job.device_name or "", "created_at": to_beijing_time(job.created_at),
             "updated_at": to_beijing_time(job.updated_at)}
            for batch in (pending, recent) for job, reason, count in db.execute(batch)]
