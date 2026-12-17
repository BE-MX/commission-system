"""Shipment and print state for the current carrier environment."""
from datetime import timedelta
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.time import beijing_now, to_beijing_time
from app.invoice_shipping.models import PrintJob, Shipment


def latest_carriers(db, invoice_ids, user):
    if not invoice_ids or not user or (
        "super_admin" not in user.get("roles", ()) and not {"invoice_shipping:write", "invoice_declaration:write"}.intersection(user.get("permissions", ()))
    ):
        return {}
    ids = select(func.max(Shipment.id)).where(
        Shipment.invoice_id.in_(invoice_ids), Shipment.sandbox == get_settings().SHIPPING_SANDBOX
    ).group_by(Shipment.invoice_id)
    return dict(db.execute(select(Shipment.invoice_id, Shipment.carrier).where(Shipment.id.in_(ids))).all())


def shipments(db, invoice_id, sandbox, *, lock=False):
    query = select(Shipment).where(Shipment.invoice_id == invoice_id,
                                   Shipment.sandbox == sandbox).order_by(Shipment.id.desc())
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return list(db.scalars(query))


def last_jobs(db, ids):
    if not ids:
        return {}
    last = select(func.max(PrintJob.id)).where(PrintJob.shipment_id.in_(ids)).group_by(PrintJob.shipment_id)
    return {job.shipment_id: job for job in db.scalars(select(PrintJob).where(PrintJob.id.in_(last)))}


def describe(row, job):
    status, error = row.status, row.error
    if status == "creating" and row.created_at < beijing_now() - timedelta(minutes=5):
        status, error = "uncertain", "未收到完整建单结果，请联系管理员按参考号核实，勿重复建单。"
    return {
        "dhl_account_label": row.request_data.get("dhl_account_label", "") if row.carrier == "DHL" else "",
        "id": row.id, "carrier": row.carrier, "status": status, "error": error or "",
        "tracking_no": row.tracking_no or "", "page_count": row.page_count or 0,
        "reference": row.reference, "created_at": to_beijing_time(row.created_at),
        "print_job_id": job.id if job else None,
        "print_channel": (job.channel_code or row.carrier) if job else "",
        "printer": job.printer or "" if job else "",
        "print_status": job.status if job else ("sandbox" if row.sandbox and status == "created" else None),
        "print_error": job.error or "" if job else "",
    }
