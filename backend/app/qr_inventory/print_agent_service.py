"""Print agent workflow: a warehouse PC claims queued label jobs, prints them RAW, and reports back.

Rules that protect the warehouse from duplicate or surprise labels:
- A job waits at most QUEUE_EXPIRE_MINUTES. Older jobs are never printed automatically; a person
  re-queues them, so a printer that comes back online does not suddenly print a stale batch.
- A claimed job without a report after LEASE_SECONDS is shown as "uncertain" and is never
  re-claimed automatically: the same code printed twice would put two identical labels in stock.
- A report is accepted only from the agent and attempt that claimed the job.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.time import beijing_now
from app.inventory.models import Warehouse
from app.qr_inventory.models import StockLabelPrintAgent, StockLabelPrintJob

LEASE_SECONDS = 90
QUEUE_EXPIRE_MINUTES = 30
ONLINE_SECONDS = 20
HEARTBEAT_WRITE_SECONDS = 10
RETRYABLE = {"printed", "failed", "expired", "uncertain"}


def _queued_at(job: StockLabelPrintJob) -> datetime:
    return job.queued_at or job.created_at


def display_status(job: StockLabelPrintJob, now: datetime | None = None) -> str:
    """Status a person can act on: queued/printing/printed/failed/expired/uncertain."""
    now = now or beijing_now()
    if job.status == "generated":
        if _queued_at(job) < now - timedelta(minutes=QUEUE_EXPIRE_MINUTES):
            return "expired"
        return "queued"
    if job.status == "printing":
        if job.claimed_at and job.claimed_at < now - timedelta(seconds=LEASE_SECONDS):
            return "uncertain"
        return "printing"
    if job.status == "dispatched":
        return "printed"
    return job.status


def job_status_dict(job: StockLabelPrintJob, now: datetime | None = None) -> dict:
    status = display_status(job, now)
    return {
        "id": job.id,
        "warehouse_id": job.warehouse_id,
        "reason": job.reason,
        "label_count": job.label_count,
        "status": status,
        "retryable": status in RETRYABLE,
        "attempt_count": job.attempt_count or 0,
        "claimed_by": job.claimed_by,
        "last_error": job.last_error,
        "created_at": job.created_at,
        "queued_at": _queued_at(job),
        "finished_at": job.finished_at,
    }


def list_warehouses(db: Session) -> list[dict]:
    """Active warehouses an agent can be set up for; QR-tracked ones first."""
    rows = db.scalars(
        select(Warehouse).where(Warehouse.active.is_(True)).order_by(Warehouse.qr_tracked.desc(), Warehouse.id)
    ).all()
    return [{"id": r.id, "code": r.code, "name": r.name, "qr_tracked": bool(r.qr_tracked)} for r in rows]


def _record_heartbeat(db: Session, body, now: datetime) -> StockLabelPrintAgent:
    agent = db.scalar(select(StockLabelPrintAgent).where(StockLabelPrintAgent.agent_key == body.agent_key))
    printer_status = (body.printer_status or "").strip()[:64] or None
    printer_name = (body.printer_name or "").strip()[:128] or None
    version = (body.agent_version or "").strip()[:32] or None
    if agent is None:
        agent = StockLabelPrintAgent(agent_key=body.agent_key, created_at=now, last_seen_at=now)
        db.add(agent)
    changed = (
        agent.id is None
        or agent.warehouse_id != body.warehouse_id
        or bool(agent.printer_ready) != body.printer_ready
        or agent.printer_status != printer_status
        or agent.printer_name != printer_name
        or agent.agent_version != version
        or agent.last_seen_at < now - timedelta(seconds=HEARTBEAT_WRITE_SECONDS)
    )
    if changed:
        agent.warehouse_id = body.warehouse_id
        agent.printer_ready = body.printer_ready
        agent.printer_status = printer_status
        agent.printer_name = printer_name
        agent.agent_version = version
        agent.last_seen_at = now
        db.flush()
    return agent


def claim_next_job(db: Session, body) -> dict:
    """Record the agent heartbeat; hand out the oldest fresh queued job when the printer is ready."""
    warehouse = db.get(Warehouse, body.warehouse_id)
    if warehouse is None or not warehouse.active:
        raise ValueError("仓库不存在或已停用，请检查打印小程序配置的仓库编号")
    now = beijing_now()
    _record_heartbeat(db, body, now)
    if not body.printer_ready:
        return {"job": None}

    cutoff = now - timedelta(minutes=QUEUE_EXPIRE_MINUTES)
    queued = func.coalesce(StockLabelPrintJob.queued_at, StockLabelPrintJob.created_at)
    candidates = db.scalars(
        select(StockLabelPrintJob.id)
        .where(
            StockLabelPrintJob.warehouse_id == body.warehouse_id,
            StockLabelPrintJob.status == "generated",
            queued >= cutoff,
        )
        .order_by(queued, StockLabelPrintJob.id)
        .limit(3)
    ).all()
    for job_id in candidates:
        # Conditional update is the claim: only one agent can move a job out of `generated`.
        result = db.execute(
            update(StockLabelPrintJob)
            .where(StockLabelPrintJob.id == job_id, StockLabelPrintJob.status == "generated")
            .values(
                status="printing",
                claimed_by=body.agent_key,
                claimed_at=now,
                attempt_count=StockLabelPrintJob.attempt_count + 1,
                last_error=None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            continue
        job = db.get(StockLabelPrintJob, job_id)
        db.refresh(job)
        return {
            "job": {
                "id": job.id,
                "attempt": job.attempt_count,
                "protocol": job.protocol,
                "label_count": job.label_count,
                "payload_text": job.payload_text or "",
            }
        }
    return {"job": None}


def report_job_result(db: Session, job_id: int, body) -> dict:
    job = db.get(StockLabelPrintJob, job_id, with_for_update=True)
    if job is None:
        raise LookupError("打印任务不存在")
    if job.status != "printing" or job.claimed_by != body.agent_key or (job.attempt_count or 0) != body.attempt:
        raise ValueError("任务已重新排队或已有结果，本次回报不再生效")
    job.status = "printed" if body.ok else "failed"
    job.finished_at = beijing_now()
    job.last_error = None if body.ok else ((body.error or "").strip()[:500] or "打印失败，原因未知")
    db.flush()
    return job_status_dict(job)


def get_job_status(db: Session, job_id: int) -> dict:
    job = db.get(StockLabelPrintJob, job_id)
    if job is None:
        raise LookupError("打印任务不存在")
    return job_status_dict(job)


def requeue_job(db: Session, job_id: int) -> dict:
    job = db.get(StockLabelPrintJob, job_id, with_for_update=True)
    if job is None:
        raise LookupError("打印任务不存在")
    status = display_status(job)
    if status not in RETRYABLE:
        raise ValueError("这批标签正在打印或排队，不用重复操作")
    if not job.payload_text:
        raise ValueError("这批标签没有打印内容，无法重打")
    job.status = "generated"
    job.queued_at = beijing_now()
    job.claimed_by = None
    job.claimed_at = None
    job.finished_at = None
    job.last_error = None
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
