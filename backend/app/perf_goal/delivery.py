"""投递台账状态机：pending→sending→sent/failed/uncertain，仿战报海报投递。

- 只给报告原接收人当前绑定的钉钉账号发送工作通知；未绑定或配置缺失不外发。
- failed 由 09:05/09:15 补发 job 重试（attempts<3）；uncertain 绝不自动重发，需人工核对。
- 错误信息不落异常原文，只落确定性中文描述。
"""
import asyncio
import logging
from contextlib import contextmanager
from copy import deepcopy
from threading import Lock

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.models import ArkUser
from app.core.config import get_settings
from app.core.time import beijing_now
from app.dingtalk.work_notify import get_work_notifier, worknotice_configured
from app.perf_goal.models import PerfReport, PerfReportDelivery
from app.perf_goal.report_notice import ReportNotice, prepare_notice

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


def current_recipient(db: Session, report: PerfReport) -> dict:
    user = (db.query(ArkUser).filter(ArkUser.id == report.user_id).populate_existing().first()
            if report.user_id else None)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise ValueError("原接收人账号不存在或已停用，本次未发送")
    return {"ark_user_id": user.id, "name": user.real_name,
            "dingtalk_id": (user.dingtalk_id or "").strip()}


def prepare_manual_resend(db: Session, report: PerfReport) -> dict:
    """Re-select delivery for the original active recipient while holding push_lock.

    Only a definite failure or a never-attempted row is safe to reset. Scheduled
    retries keep their existing attempt budget and also use the current binding.
    """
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
    recipient = current_recipient(db, report)
    row = rows[0]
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


def _send(row: PerfReportDelivery, report: PerfReport, title: str, notice: ReportNotice) -> None:
    result, _ = asyncio.run(get_work_notifier().send_image_notice_with_receipt(
        row.destination, title[:128], notice.media_id, notice.detail_url, notice.summary,
    ))
    if result != "accepted":
        raise WorknoticeError(result)


def _report_send_identity(report: PerfReport) -> tuple:
    return (report.user_id, report.scope, report.department_id, report.slot,
            report.snapshot_id, report.content_md, deepcopy(report.content_json))


def _recheck_prepared_notice(db: Session, report_id: int, expected: tuple):
    """Drop the pre-render read snapshot before resolving the final recipient."""
    db.rollback()
    db.expire_all()
    report = db.query(PerfReport).filter(PerfReport.id == report_id).populate_existing().first()
    rows = (db.query(PerfReportDelivery).filter(PerfReportDelivery.report_id == report_id)
            .populate_existing().order_by(PerfReportDelivery.id).all())
    if report is None or not rows:
        return None, rows[0] if rows else None, False
    row = rows[0]
    if any(item.status == "sent" or item.sent_at is not None for item in rows):
        return report, row, False
    if row.status == "sending":
        row.status = "uncertain"
        row.last_error = "上次发送中断，送达结果不确定；请人工核对，系统不会自动重发"
        persist(db)
        return report, row, False
    if (len(rows) != 1 or row.status not in ("pending", "failed")
            or (row.status == "pending" and row.attempts != 0) or row.attempts >= MAX_ATTEMPTS):
        return report, row, False
    try:
        if report.status != "generated" or _report_send_identity(report) != expected:
            raise ValueError("报告内容已变更，本次未发送；请刷新后重新补发")
        recipient = current_recipient(db, report)
        # Do not retain an old binding on a stopped attempt.
        row.destination = recipient["dingtalk_id"]
        if not row.destination:
            raise ValueError("原接收人未绑定钉钉，本次未发送；请先绑定钉钉后重试")
        if not worknotice_configured(get_settings()):
            raise ValueError("钉钉工作通知未配置，本次未发送；请联系管理员完善配置后重试")
    except ValueError as exc:
        row.destination = ""
        row.status = "failed"
        row.last_error = str(exc)
        persist(db)
        return report, row, False
    row.channel = "worknotice"
    return report, row, True


def deliver_report(db: Session, report: PerfReport, scope_name: str) -> PerfReportDelivery | None:
    """Send only to the original recipient's current binding; caller holds push_lock."""
    rows = (db.query(PerfReportDelivery).filter(PerfReportDelivery.report_id == report.id)
            .order_by(PerfReportDelivery.id).all())
    if rows:
        row = rows[0]
    else:
        row = PerfReportDelivery(report_id=report.id, channel="worknotice", destination="",
                                 status="pending", attempts=0)
        db.add(row)
        persist(db)
        rows = [row]
    if any(item.status == "sent" or item.sent_at is not None for item in rows):
        return row
    if row.status == "sending":
        row.status = "uncertain"
        row.last_error = "上次发送中断，送达结果不确定；请人工核对，系统不会自动重发"
        persist(db)
        return row
    if (len(rows) != 1 or row.status not in ("pending", "failed")
            or (row.status == "pending" and row.attempts != 0)
            or row.attempts >= MAX_ATTEMPTS):
        return row
    # Resolve the account afresh rather than trusting caller or historical destination.
    try:
        recipient = current_recipient(db, report)
    except ValueError as exc:
        row.status = "failed"
        row.last_error = str(exc)
        persist(db)
        return row
    row.channel = "worknotice"
    row.destination = recipient["dingtalk_id"]
    if not row.destination or not worknotice_configured(get_settings()):
        row.status = "failed"
        row.last_error = ("原接收人未绑定钉钉，本次未发送；请先绑定钉钉后重试" if not row.destination
                          else "钉钉工作通知未配置，本次未发送；请联系管理员完善配置后重试")
        # No external attempt was made: retain the retry budget for after repair.
        persist(db)
        return row
    title = _title(report, scope_name)
    report_id, expected = report.id, _report_send_identity(report)
    # Manual resend resets the failed ledger before entering here. Persist that
    # authorized reset before dropping the read transaction after rendering.
    persist(db)
    # Rendering and uploading do not send a user message. Keep them outside the
    # sending state, so even a timeout here remains a definite, retryable failure.
    try:
        notice = prepare_notice(db, report)
    except Exception as exc:
        row.status = "failed"
        row.attempts += 1
        row.last_error = "战报图片准备失败，本次未发送；请联系管理员检查后补发"
        logger.warning("Perf report image preparation failed: report=%s type=%s", report.id, type(exc).__name__)
        print(f"Perf report image preparation failed: report={report.id} type={type(exc).__name__}", flush=True)
        persist(db)
        return row
    report, row, ready = _recheck_prepared_notice(db, report_id, expected)
    if not ready:
        return row
    row.status = "sending"
    row.attempts += 1
    row.last_error = None
    persist(db)
    try:
        _send(row, report, title, notice)
    except Exception as exc:
        definite = (isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
                    or (isinstance(exc, WorknoticeError) and not exc.delivery_uncertain))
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
