"""Print agent workflow: a warehouse PC claims queued label jobs, prints them RAW, and reports back.

Rules that protect the warehouse from duplicate or surprise labels:
- The agent's identity and warehouse come from its registered token, never from the request body.
- A job waits at most QUEUE_EXPIRE_MINUTES. Older jobs are never printed automatically, so a printer
  that comes back online does not suddenly print a stale batch. Expiry is re-checked inside the claim.
- Each claim gets a random claim_token; heartbeats and the result report must carry it, so a stale
  agent or an earlier attempt cannot overwrite a newer one.
- While printing, the agent sends a heartbeat every few seconds. Only a claim that has gone silent
  for LEASE_SECONDS is shown as "uncertain", and it is never re-claimed automatically.
- The agent reports what Windows can prove: delivered / not_delivered / unknown (maybe partly printed).
- Reprint re-checks, under the row lock, that the job is still in the state the person saw; reprinting
  a delivered or uncertain location job needs an explicit duplicate confirmation, and a batch holding a code
  that was since replaced or voided is never replayed (that code must not reappear).
"""

from datetime import datetime, timedelta
import secrets

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import beijing_now
from app.inventory.models import Warehouse
from app.qr_inventory.models import StockLabel, StockLabelPrintAgent, StockLabelPrintJob

PDF_PAGES = 12  # Windows Ark Print 1.1 validates the entire PDF before spooling.
LEASE_SECONDS = 60
QUEUE_EXPIRE_MINUTES = 30
ONLINE_SECONDS = 30
HEARTBEAT_WRITE_SECONDS = 10
RETRYABLE = {"printed", "failed", "expired", "uncertain"}
STATUS_TEXT = {
    "queued": "排队中", "printing": "打印中", "printed": "已交给打印机", "failed": "打印失败",
    "expired": "排队已过期", "uncertain": "结果未知",
}
DELIVERY_STATUS = {"delivered": "printed", "not_delivered": "failed", "unknown": "unconfirmed"}


def _queued_at(job: StockLabelPrintJob) -> datetime:
    return job.queued_at or job.created_at


def display_status(job: StockLabelPrintJob, now: datetime | None = None) -> str:
    """Status a person can act on: queued/printing/printed/failed/expired/uncertain."""
    now = now or beijing_now()
    if job.status == "generated":
        if not _supported_job(job):
            return "retired"
        if _queued_at(job) < now - timedelta(minutes=QUEUE_EXPIRE_MINUTES):
            return "expired"
        return "queued"
    if job.status == "printing":
        last_sign = job.heartbeat_at or job.claimed_at
        timeout = timedelta(minutes=10) if job.protocol == "PDF" else timedelta(seconds=LEASE_SECONDS)
        if last_sign is None or last_sign <= now - timeout:
            return "uncertain"
        return "printing"
    if job.status == "unconfirmed":
        return "uncertain"
    if job.status == "blocked":
        return "failed"
    if job.status == "dispatched":
        return "printed"
    return job.status


def _supported_job(job: StockLabelPrintJob) -> bool:
    return ((job.reason == "place" and job.lot_id is None)
            or (job.reason == "lot_label" and job.lot_id is not None))


def job_status_dict(job: StockLabelPrintJob, now: datetime | None = None) -> dict:
    status = display_status(job, now)
    return {
        "id": job.id,
        "warehouse_id": job.warehouse_id,
        "reason": job.reason,
        "label_count": job.label_count,
        "delivered_count": job.delivered_count or 0,
        "status": status,
        "retryable": _supported_job(job) and status in RETRYABLE and job.status != "blocked",
        "attempt_count": job.attempt_count or 0,
        "claimed_by": job.claimed_by,
        "last_error": job.last_error,
        "created_at": job.created_at,
        "queued_at": _queued_at(job),
        "finished_at": job.finished_at,
    }


def _active_warehouse(db: Session, warehouse_id: int) -> Warehouse:
    warehouse = db.get(Warehouse, warehouse_id)
    if warehouse is None or not warehouse.active:
        raise ValueError("凭证登记的仓库不存在或已停用，请联系方舟管理员")
    return warehouse


def agent_profile(db: Session, principal) -> dict:
    """Used by the installer: shows which agent and warehouse this token belongs to."""
    warehouse = _active_warehouse(db, principal.warehouse_id)
    return {"agent_key": principal.agent_key, "warehouse": {"id": warehouse.id, "code": warehouse.code, "name": warehouse.name}}


def _touch_agent(db: Session, principal, now: datetime, status=None) -> None:
    """Record the agent heartbeat; skips the write when nothing changed in the last few seconds."""
    agent = db.scalar(select(StockLabelPrintAgent).where(StockLabelPrintAgent.agent_key == principal.agent_key))
    if agent is None:
        agent = StockLabelPrintAgent(
            agent_key=principal.agent_key, warehouse_id=principal.warehouse_id, created_at=now, last_seen_at=now,
            printer_ready=False,
        )
        db.add(agent)
    fields = {"warehouse_id": principal.warehouse_id}
    if status is not None:
        fields.update({
            "printer_ready": status.printer_ready,
            "printer_status": (status.printer_status or "").strip()[:64] or None,
            "printer_name": (status.printer_name or "").strip()[:128] or None,
            "agent_version": (status.agent_version or "").strip()[:32] or None,
        })
    changed = agent.id is None or any(getattr(agent, key) != value for key, value in fields.items())
    stale = agent.last_seen_at is None or agent.last_seen_at < now - timedelta(seconds=HEARTBEAT_WRITE_SECONDS)
    if changed or stale:
        for key, value in fields.items():
            setattr(agent, key, value)
        agent.last_seen_at = now
        db.flush()


def claim_next_job(db: Session, principal, body) -> dict:
    """Record the agent heartbeat; hand out the oldest fresh queued job when the printer is ready."""
    warehouse = _active_warehouse(db, principal.warehouse_id)
    now = beijing_now()
    _touch_agent(db, principal, now, body)
    if not body.printer_ready:
        return {"job": None}

    queued = func.coalesce(StockLabelPrintJob.queued_at, StockLabelPrintJob.created_at)
    candidates = db.scalars(
        select(StockLabelPrintJob.id)
        .where(
            StockLabelPrintJob.warehouse_id == principal.warehouse_id,
            StockLabelPrintJob.status == "generated",
            StockLabelPrintJob.protocol != "PDF",
            queued >= now - timedelta(minutes=QUEUE_EXPIRE_MINUTES),
            ((StockLabelPrintJob.reason == "place") & StockLabelPrintJob.lot_id.is_(None))
            | ((StockLabelPrintJob.reason == "lot_label") & StockLabelPrintJob.lot_id.is_not(None)
               & warehouse.lot_activated),
        )
        .order_by(queued, StockLabelPrintJob.id)
        .limit(3)
    ).all()
    for job_id in candidates:
        # Lock the row first, then judge status and expiry with a clock read after the lock is held,
        # so waiting on a lock can never carry a job past its 30-minute window.
        job = db.execute(
            select(StockLabelPrintJob).where(StockLabelPrintJob.id == job_id).with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        claimed_at = beijing_now()
        if job is None or job.status != "generated" or not _supported_job(job):
            continue
        if _queued_at(job) < claimed_at - timedelta(minutes=QUEUE_EXPIRE_MINUTES):
            continue
        if job.lot_id is None and _has_retired_codes(db, job.id):
            job.status = "blocked"
            job.finished_at = claimed_at
            job.last_error = "这批里有标签已经换码或作废，不能原样打印；请核对仓位码"
            db.flush()
            continue
        token = secrets.token_urlsafe(24)
        job.status = "printing"
        job.claimed_by = principal.agent_key
        job.claim_token = token
        job.claimed_at = claimed_at
        job.heartbeat_at = claimed_at
        job.attempt_count = (job.attempt_count or 0) + 1
        job.last_error = None
        db.flush()
        return {
            "job": {
                "id": job.id,
                "claim_token": token,
                "protocol": job.protocol,
                "label_count": job.label_count,
                "payload_text": job.payload_text or "",
            }
        }
    return {"job": None}


def _has_retired_codes(db: Session, job_id: int) -> bool:
    """Locking read: sees replacements committed after this transaction's snapshot (MySQL RR)
    and blocks a concurrent replace of these labels until the claim or requeue commits."""
    rows = db.execute(
        select(StockLabel.status).where(StockLabel.print_job_id == job_id).with_for_update(read=True)
    ).scalars().all()
    return any(status in ("replaced", "voided") for status in rows)


def _owned_printing_job(db: Session, principal, job_id: int, claim_token: str) -> StockLabelPrintJob:
    job = db.get(StockLabelPrintJob, job_id, with_for_update=True)
    if job is None:
        raise LookupError("打印任务不存在")
    if job.status != "printing" or job.claimed_by != principal.agent_key or job.claim_token != claim_token:
        raise ValueError("任务已重新排队或已有结果，本次回报不再生效")
    return job


def heartbeat_job(db: Session, principal, job_id: int, body) -> dict:
    now = beijing_now()
    job = _owned_printing_job(db, principal, job_id, body.claim_token)
    job.heartbeat_at = now
    _touch_agent(db, principal, now)
    db.flush()
    return {"ok": True}


def report_job_result(db: Session, principal, job_id: int, body) -> dict:
    now = beijing_now()
    job = _owned_printing_job(db, principal, job_id, body.claim_token)
    job.status = DELIVERY_STATUS[body.delivery]
    job.finished_at = now
    job.claim_token = None
    error = (body.error or "").strip()[:500]
    if body.delivery == "delivered":
        job.last_error = None
    elif body.delivery == "unknown":
        job.last_error = error or "打印中途出错，可能只打出一部分"
    else:
        job.last_error = error or "打印失败，原因未知"
    _touch_agent(db, principal, now)
    db.flush()
    return job_status_dict(job)


def get_job_status(db: Session, job_id: int, *, assistant_only=False) -> dict:
    job = db.get(StockLabelPrintJob, job_id)
    if job is None:
        raise LookupError("打印任务不存在")
    if assistant_only and job.protocol != "PDF":
        return {**job_status_dict(job), "status": "retired", "retryable": False}
    return job_status_dict(job)


def requeue_job(db: Session, job_id: int, body, *, assistant_only=False) -> dict:
    from app.invoice_shipping import warehouse_queue
    from app.invoice_shipping.models import PrintJob

    # Lock the ticket before its label, just like finish/cancel. Fence expired
    # attempts even when the polling workstation is still offline.
    ticket = db.scalar(select(PrintJob).where(PrintJob.label_job_id == job_id)
                       .order_by(PrintJob.id.desc()).limit(1).with_for_update())
    job = db.get(StockLabelPrintJob, job_id, with_for_update=True, populate_existing=True)
    if job is None:
        raise LookupError("打印任务不存在")
    if assistant_only and job.protocol != "PDF":
        raise ValueError("旧打印任务已停用，请在扫码仓重新发起打印")
    if not _supported_job(job):
        raise ValueError("旧货品标签已停用，请在扫码仓打印生产批次标签")
    if job.lot_id is not None and not _active_warehouse(db, job.warehouse_id).lot_activated:
        raise ValueError("此仓库尚未启用批次管理")
    status = display_status(job)
    if status != body.expected_status or (job.attempt_count or 0) != body.expected_attempt:
        raise ValueError(f"这批标签的状态刚刚变了（现在：{STATUS_TEXT.get(status, status)}），请按最新结果处理")
    if status not in RETRYABLE:
        raise ValueError("这批标签正在打印或排队，不用重复操作")
    if job.protocol == "PDF" and job.label_count > PDF_PAGES and status == "printed" and not body.confirm_duplicate:
        raise ValueError(f"将重新打印全部 {job.label_count} 张标签，请先确认张数")
    if job.lot_id is None and status == "printed" and not body.confirm_duplicate:
        raise ValueError("这批标签已经交给打印机，重打会出现重复标签；确认没拿到后再重打")
    if (job.protocol == "PDF" or job.lot_id is None) and status == "uncertain" and not body.confirm_duplicate:
        raise ValueError("这批标签不确定打出了没有；先看一眼打印机，确认一张都没出再重打")
    if job.lot_id is None and _has_retired_codes(db, job.id):
        raise ValueError("这批里有标签已经换码或作废，不能原样重打；请核对仓位码")
    if not job.payload_text:
        raise ValueError("这批标签没有打印内容，无法重打")
    if job.status == "blocked":
        raise ValueError("这批标签已失效")
    if job.protocol == "PDF":
        if ticket and ticket.status in ("pending", "printing"):
            ticket.status, ticket.updated_at, ticket.receipt_hash = "failed", beijing_now(), None
            ticket.error = "已超时，操作人已重新排队。"
        if status == "printed":
            job.delivered_count = 0
    job.status = "generated"
    job.queued_at = beijing_now()
    job.claimed_by = None
    job.claim_token = None
    job.claimed_at = None
    job.heartbeat_at = None
    job.finished_at = None
    job.last_error = None
    if job.protocol == "PDF":
        warehouse_queue.enqueue(db, job)
    db.flush()
    return job_status_dict(job)


def printer_status(db: Session, warehouse_id: int) -> dict:
    """Whether this warehouse has a printer that can print right now, plus each agent's state."""
    now = beijing_now()
    rows = db.scalars(
        select(StockLabelPrintAgent)
        .where(StockLabelPrintAgent.warehouse_id == warehouse_id)
        .order_by(StockLabelPrintAgent.last_seen_at.desc())
    ).all()
    agents = []
    for row in rows:
        online = row.last_seen_at >= now - timedelta(seconds=ONLINE_SECONDS)
        agents.append({
            "agent_key": row.agent_key,
            "printer_name": row.printer_name,
            "printer_ready": bool(row.printer_ready),
            "printer_status": row.printer_status,
            "online": online,
            "last_seen_at": row.last_seen_at,
        })
    ready = any(a["online"] and a["printer_ready"] for a in agents)
    if ready:
        state = "ready"
    elif any(a["online"] for a in agents):
        state = "printer_offline"
    elif agents:
        state = "agent_offline"
    else:
        state = "not_installed"
    return {"state": state, "ready": ready, "agents": agents}


# def pending_job_for_code(db: Session, warehouse_id: int, reason: str, code: str) -> StockLabelPrintJob | None:
#     """A queued or printing job of this reason that already carries this code (repeat submission guard).
#     Codes are opaque and unique, so a substring match works for TSPL and ZPL payloads alike."""
#     rows = db.scalars(
#         select(StockLabelPrintJob).where(
#             StockLabelPrintJob.warehouse_id == warehouse_id,
#             StockLabelPrintJob.reason == reason,
#             StockLabelPrintJob.status.in_(("generated", "printing")),
#             StockLabelPrintJob.payload_text.contains(code),
#         ).order_by(StockLabelPrintJob.id.desc())
#     ).all()
#     for job in rows:
#         if display_status(job) in ("queued", "printing"):
#             return job
#     return None
