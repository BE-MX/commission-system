"""投递台账状态机：pending→sending→sent/failed/uncertain，仿战报海报投递。

- 工作通知优先；未启用或未绑定 dingtalk_id 降级为群 webhook @（channel=webhook_at 即降级标记）。
- failed 由 09:05/09:15 补发 job 重试（attempts<3）；uncertain 绝不自动重发，需人工核对。
- 错误信息不落异常原文（可能含 webhook 凭据），只落确定性中文描述。
"""
import asyncio
import logging
from contextlib import contextmanager
from threading import Lock

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.models import ArkUser
from app.core.config import get_settings
from app.core.time import beijing_now
from app.dingtalk.webhook import DingTalkWebhookError, WebhookSender
from app.dingtalk.work_notify import get_work_notifier, worknotice_configured
from app.perf_goal.models import PerfReport, PerfReportDelivery

logger = logging.getLogger(__name__)
_LOCAL_LOCK = Lock()
MAX_ATTEMPTS = 3


class WorknoticeError(RuntimeError):
    def __init__(self, result: str):
        self.delivery_uncertain = result not in ("rejected", "unconfigured")
        super().__init__("钉钉工作通知未确认")


@contextmanager
def push_lock(db: Session):
    engine = db.get_bind()
    if engine.dialect.name != "mysql":
        acquired = _LOCAL_LOCK.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                _LOCAL_LOCK.release()
        return
    with engine.connect() as connection:
        name = "ark_perf_report_push"
        acquired = connection.execute(text("SELECT GET_LOCK(:name,0)"), {"name": name}).scalar() == 1
        try:
            yield acquired
        finally:
            if acquired:
                connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": name})


def persist(db: Session) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("Perf report delivery ledger commit failed")
        print("Perf report delivery ledger commit failed", flush=True)
        raise RuntimeError("投递记录保存失败，已停止本次发送") from None


def choose_channel(config: dict, recipient: dict, settings=None) -> tuple[str, str, bool]:
    """(channel, destination, degraded)：degraded=True 表示工作通知不可用降级为 webhook @。"""
    settings = settings or get_settings()
    mode = config.get("delivery_channel_mode") or "worknotice_first"
    dingtalk_id = (recipient.get("dingtalk_id") or "").strip()
    if mode == "worknotice_first" and worknotice_configured(settings) and dingtalk_id:
        return "worknotice", dingtalk_id, False
    destination = recipient.get("phone") or recipient.get("name") or str(recipient.get("ark_user_id"))
    return "webhook_at", destination, mode != "webhook_only"


def ensure_delivery(db: Session, report: PerfReport, recipient: dict, config: dict) -> PerfReportDelivery:
    row = (db.query(PerfReportDelivery)
           .filter(PerfReportDelivery.report_id == report.id)
           .order_by(PerfReportDelivery.id).first())
    if row is not None:
        return row
    channel, destination, _degraded = choose_channel(config, recipient)
    row = PerfReportDelivery(report_id=report.id, channel=channel, destination=destination,
                             status="pending", attempts=0)
    db.add(row)
    persist(db)
    db.refresh(row)
    return row


def prepare_manual_resend(db: Session, report: PerfReport) -> dict:
    """Re-select delivery for the original active recipient while holding push_lock.

    Only a definite failure or a never-attempted row is safe to reset. Scheduled
    retries deliberately keep their existing destination and attempt budget.
    """
    from app.perf_goal.config_store import load_config

    if report.status != "generated" or not report.content_md:
        raise ValueError("报告尚未生成成功，本次未发送")
    rows = (db.query(PerfReportDelivery).filter(PerfReportDelivery.report_id == report.id)
            .order_by(PerfReportDelivery.id).all())
    if not rows:
        raise ValueError("该报告没有投递记录，本次未发送")
    if any(row.status == "sent" or row.sent_at is not None for row in rows):
        raise ValueError("该报告已有发送成功记录，本次未重复发送")
    if any(row.status == "sending" for row in rows):
        raise ValueError("该报告正在发送或上次发送尚未结束，请先核对，本次未发送")
    if any(row.status not in ("failed", "pending")
           or (row.status == "pending" and row.attempts != 0) for row in rows):
        raise ValueError("该报告的送达结果不确定，请先人工核对，本次未发送")
    if len(rows) != 1:
        raise ValueError("该报告存在多条投递记录，请先核对，本次未发送")
    user = db.get(ArkUser, report.user_id) if report.user_id else None
    if user is None or not user.is_active or user.deleted_at is not None:
        raise ValueError("原接收人账号不存在或已停用，本次未发送")
    recipient = {"ark_user_id": user.id, "name": user.real_name,
                 "dingtalk_id": (user.dingtalk_id or "").strip(),
                 "phone": (user.phone or "").strip()}
    row = rows[0]
    config = load_config(db)
    channel, destination, _degraded = choose_channel(config, recipient)
    if (row.channel == "worknotice" and channel != "worknotice"
            and config.get("delivery_channel_mode") != "webhook_only"):
        raise ValueError("原工作通知通道当前不可用，请检查接收人钉钉绑定和工作通知配置，本次未发送")
    row.channel, row.destination = channel, destination
    row.status = "pending"
    row.attempts = 0
    row.last_error = None
    return recipient


def delivery_error_text(row: PerfReportDelivery) -> str | None:
    """Keep historical ledger evidence while retiring misleading retry promises."""
    if row.last_error == "发送失败，将在下一补发窗口重试":
        return "发送失败，可在战报推送页手工补发"
    if row.last_error == "上次发送中断；请人工核对后手工补发，系统不会自动重发":
        return "上次发送中断，送达结果不确定；请人工核对，系统不会自动重发"
    return row.last_error


def _title(report: PerfReport, scope_name: str) -> str:
    return f"绩效战报·{scope_name} {report.slot.isoformat()}"


def _send(row: PerfReportDelivery, report: PerfReport, recipient: dict, title: str,
          webhook_sender: WebhookSender | None) -> None:
    if row.channel == "worknotice":
        result, _ = asyncio.run(get_work_notifier().send_with_receipt(
            row.destination, title[:128], report.content_md or "", retry_definite_failures=True,
        ))
        if result != "accepted":
            raise WorknoticeError(result)
        return
    sender = webhook_sender
    if sender is None:
        settings = get_settings()
        sender = WebhookSender(settings.PERF_REPORT_WEBHOOK_URL, settings.PERF_REPORT_WEBHOOK_SECRET)
    at_mobiles = [row.destination] if row.destination.isdigit() and len(row.destination) == 11 else []
    mention = "" if at_mobiles else f"@{recipient.get('name', '')} "
    asyncio.run(sender.send_markdown(title, f"{mention}\n\n{report.content_md or ''}",
                                     at_mobiles=at_mobiles))


def deliver_report(db: Session, report: PerfReport, recipient: dict, scope_name: str,
                   webhook_sender: WebhookSender | None = None) -> PerfReportDelivery | None:
    """Deliver one report's ledger row; never raises on send failure."""
    from app.perf_goal.config_store import load_config
    config = load_config(db)
    row = ensure_delivery(db, report, recipient, config)
    if row.status == "sending":
        row.status = "uncertain"
        row.last_error = "上次发送中断，送达结果不确定；请人工核对，系统不会自动重发"
        persist(db)
        return row
    if row.status in ("sent", "uncertain") or row.attempts >= MAX_ATTEMPTS:
        return row
    title = _title(report, scope_name)
    row.status = "sending"
    row.attempts += 1
    row.last_error = None
    persist(db)
    try:
        _send(row, report, recipient, title, webhook_sender)
    except Exception as exc:
        definite = (isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
                    or (isinstance(exc, (WorknoticeError, DingTalkWebhookError)) and not exc.delivery_uncertain)
                    or isinstance(exc, RuntimeError) and not isinstance(exc, (WorknoticeError, DingTalkWebhookError)))
        row.status = "failed" if definite else "uncertain"
        row.last_error = ("发送失败，可在战报推送页手工补发" if definite
                          else "送达结果不确定，请人工核对；不会自动重发")
        logger.warning("Perf report send %s: report=%s channel=%s type=%s",
                       row.status, report.id, row.channel, type(exc).__name__)
        print(f"Perf report send {row.status}: report={report.id} channel={row.channel} "
              f"type={type(exc).__name__}", flush=True)
        persist(db)
        return row
    row.status = "sent"
    row.sent_at = beijing_now()
    persist(db)
    return row


def slot_counts(db: Session, slots: int = 6) -> list[dict]:
    """最近若干触发日的台账汇总：total/sent/failed/degraded。"""
    rows = (db.query(PerfReport).order_by(PerfReport.slot.desc(), PerfReport.id.desc())
            .limit(slots * 60).all())
    grouped: dict = {}
    for report in rows:
        grouped.setdefault(report.slot, []).append(report)
    result = []
    for slot in sorted(grouped, reverse=True)[:slots]:
        reports = grouped[slot]
        report_ids = [r.id for r in reports]
        deliveries = (db.query(PerfReportDelivery)
                      .filter(PerfReportDelivery.report_id.in_(report_ids or [-1])).all())
        result.append({
            "slot": slot.isoformat(),
            "total": len(reports),
            "sent": sum(1 for d in deliveries if d.status == "sent"),
            "failed": sum(1 for d in deliveries if d.status in ("failed", "uncertain")),
            "degraded": sum(1 for d in deliveries if d.channel == "webhook_at"),
        })
    return result
