"""绩效目标管理 API（/api/perf-goals）。"""
from collections import defaultdict
import logging
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, require_any_permission, require_permission
from app.core.config import get_settings
from app.core.database import get_db
from app.core.response import ok
from app.core.time import BEIJING_TIMEZONE, beijing_now_aware
from app.auth.models import ArkUser
from app.perf_goal import access, config_store, delivery, report_board, targets, teams as teams_service, trend
from app.dingtalk.work_notify import worknotice_configured
from app.perf_goal.models import PerfReport, PerfReportDelivery
from app.perf_goal.schemas import (ConfigUpdate, GoalsUpdate, PeriodInput, SplitInput,
                                   TeamGoalsUpdate)

logger = logging.getLogger(__name__)
router = APIRouter()
_require_read = require_any_permission("perf_goal:read", "perf_goal:admin")
_require_roster = require_any_permission("perf_goal:read", "perf_goal:write", "perf_goal:admin")
_require_write = require_any_permission("perf_goal:write", "perf_goal:admin")
_require_admin = require_permission("perf_goal:admin")

Granularity = Literal["year", "quarter", "month"]
Scope = Literal["company", "team", "person"]
Metric = Literal["gmv", "new_sign", "repeat_customers", "repeat_amount"]
REPORT_CRON = "0 9 1,10,20 * *"


# ── 名单与批次 ──────────────────────────────────────────────
@router.get("/roster")
def get_roster(year: int | None = None, analysis_only: bool = False,
               db: Session = Depends(get_db), user=Depends(_require_roster)):
    period = trend.analysis_period(db, year)
    data = teams_service.roster(db, period.id if period else None)
    if analysis_only:
        selected_year = year or (period.year if period else trend._as_of().year)
        analysis_data = teams_service.analysis_roster(data)
        analysis_data["teams"] = trend.analysis_teams(
            db, data, date(selected_year, 1, 1), min(trend._as_of(), date(selected_year, 12, 31)))
        return ok({**analysis_data,
                   "captain_department_id": access.captain_department(data, access.actor_id(user))})
    return ok(data)


@router.get("/periods")
def list_periods(db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(targets.list_periods(db))


@router.post("/periods")
def create_period(payload: PeriodInput, db: Session = Depends(get_db), user=Depends(_require_write)):
    return ok(targets.create_period(db, user, payload))


@router.post("/periods/{period_id}/activate")
def activate_period(period_id: int, db: Session = Depends(get_db), user=Depends(_require_write)):
    return ok(targets.activate_period(db, user, period_id))


@router.get("/periods/active")
def active_period(db: Session = Depends(get_db), user=Depends(_require_read)):
    period = targets.get_active_period(db)
    return ok(targets._period_json(period) if period else None)


@router.get("/periods/{period_id}/goals")
def list_goals(period_id: int, granularity: Granularity | None = None,
               db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(targets.list_goals(db, period_id, granularity))


@router.put("/periods/{period_id}/goals")
def save_goals(period_id: int, payload: GoalsUpdate, db: Session = Depends(get_db),
               user=Depends(_require_write)):
    return ok(targets.save_goals(db, period_id, user, payload))


@router.post("/periods/{period_id}/split")
def split_goals(period_id: int, payload: SplitInput, db: Session = Depends(get_db),
                user=Depends(_require_write)):
    return ok(targets.split_goals(db, period_id, user, payload))


@router.get("/periods/{period_id}/team-goals")
def list_team_goals(period_id: int, granularity: Granularity | None = None,
                    db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(targets.list_team_goals(db, period_id, granularity))


@router.put("/periods/{period_id}/team-goals")
def save_team_goals(period_id: int, payload: TeamGoalsUpdate, db: Session = Depends(get_db),
                    user=Depends(_require_write)):
    return ok(targets.save_team_goals(db, period_id, user, payload))


@router.post("/periods/{period_id}/team-goals/recalc")
def recalc_team_goals(period_id: int, db: Session = Depends(get_db), user=Depends(_require_write)):
    return ok(targets.recalc_team_goals(db, period_id, user))


@router.get("/periods/{period_id}/audits")
def list_audits(period_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(targets.list_audits(db, period_id))


# ── 看板 ──────────────────────────────────────────────────
@router.get("/overview")
def overview(scope: Scope, scope_id: int | None = None, period_type: Granularity = "year",
             year: int | None = None, quarter: int | None = None, month: int | None = None,
             db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(trend.overview(db, user, scope, scope_id, period_type, year, quarter, month))


@router.get("/trend")
def cumulative_trend(scope: Scope, scope_id: int | None = None, metric: Metric = "gmv",
                     period_type: Granularity = "year", year: int | None = None,
                     quarter: int | None = None, month: int | None = None,
                     db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(trend.trend(db, user, scope, scope_id, metric, period_type, year, quarter, month))


@router.get("/teams")
def teams_board(period_type: Granularity = "year", year: int | None = None,
                quarter: int | None = None, month: int | None = None,
                db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(trend.teams_board(db, user, period_type, year, quarter, month))


@router.get("/ranking")
def ranking(period_type: Granularity = "year", year: int | None = None,
            quarter: int | None = None, month: int | None = None,
            sort: str = "gmv_rate", order: Literal["asc", "desc"] = "desc",
            db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(trend.ranking(db, user, period_type, year, quarter, month, sort, order))


@router.get("/metric-orders")
def metric_orders(metric: Metric, user_id: int | None = None, department_id: int | None = None,
                  date_from: date | None = None, date_to: date | None = None,
                  page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  db: Session = Depends(get_db), user=Depends(_require_read)):
    return ok(trend.metric_orders(db, user, metric, user_id, department_id,
                                  date_from, date_to, page, page_size))


# ── 报告与推送 ─────────────────────────────────────────────
def _report_names(db: Session, reports: list[PerfReport]) -> tuple[dict, dict]:
    user_names = {row.id: row.real_name for row in db.query(ArkUser.id, ArkUser.real_name)
                  .filter(ArkUser.id.in_([r.user_id for r in reports if r.user_id] or [-1])).all()}
    try:
        roster_data = teams_service.roster(db, None)
        team_names = {team["department_id"]: team["name"] for team in roster_data["teams"]}
    except ValueError:
        team_names = {}
    return user_names, team_names


def _delivery_summary(row: PerfReportDelivery) -> dict:
    return {"channel": row.channel, "status": row.status, "last_error": delivery.delivery_error_text(row)}


def _report_row(report: PerfReport, user_names: dict, team_names: dict, deliveries: list) -> dict:
    return {"id": report.id, "slot": report.slot.isoformat(), "scope": report.scope,
            "user_id": report.user_id, "user_name": user_names.get(report.user_id),
            "department_id": report.department_id,
            "team_name": team_names.get(report.department_id),
            "status": report.status, "deliveries": deliveries,
            "created_at": report.created_at.isoformat() if report.created_at else None}


@router.get("/reports")
def list_reports(slot: date | None = None, scope: Literal["person", "leader", "company"] | None = None,
                 page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                 db: Session = Depends(get_db), user=Depends(_require_read)):
    query = db.query(PerfReport)
    if slot is not None:
        query = query.filter(PerfReport.slot == slot)
    if scope is not None:
        query = query.filter(PerfReport.scope == scope)
    if not access.can_read_all(user):
        query = query.filter(PerfReport.user_id == access.actor_id(user))
    total = query.count()
    rows = (query.order_by(PerfReport.slot.desc(), PerfReport.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    user_names, team_names = _report_names(db, rows)
    by_report = defaultdict(list)
    if rows:
        page_deliveries = (db.query(PerfReportDelivery)
                           .filter(PerfReportDelivery.report_id.in_([report.id for report in rows]))
                           .order_by(PerfReportDelivery.report_id, PerfReportDelivery.id).all())
        for item in page_deliveries:
            by_report[item.report_id].append(_delivery_summary(item))
    return ok({"rows": [_report_row(row, user_names, team_names, by_report[row.id]) for row in rows],
               "total": total})


def _load_report_visible(db: Session, report_id: int, user: dict) -> PerfReport:
    report = db.get(PerfReport, report_id)
    if report is None:
        raise HTTPException(404, "报告不存在")
    if access.can_read_all(user):
        return report
    if report.user_id == access.actor_id(user):
        return report
    roster_data = teams_service.roster(db, None)
    if (report.scope == "leader" and report.department_id is not None
            and access.captain_department(roster_data, access.actor_id(user)) == report.department_id):
        return report
    raise HTTPException(403, "无权查看该报告")


@router.get("/reports-schedule")
def reports_schedule(db: Session = Depends(get_db), user=Depends(_require_read)):
    now = beijing_now_aware()
    candidates = []
    for year, month in ((now.year, now.month),
                        (now.year + (1 if now.month == 12 else 0), 1 if now.month == 12 else now.month + 1)):
        for day in (1, 10, 20):
            candidates.append(datetime(year, month, day, 9, 0, tzinfo=BEIJING_TIMEZONE))
    next_run = next((slot for slot in candidates if slot > now), None)
    return ok({"cron": REPORT_CRON,
               "next_run_at": next_run.isoformat() if next_run else None,
               "recent_slots": delivery.slot_counts(db)})


def _load_board_visible(report_id: int, db: Session = Depends(get_db),
                        user=Depends(get_current_user)) -> PerfReport:
    # Object permission: original recipients need no menu grant; all others need
    # the existing module permission AND management data scope.
    report = db.get(PerfReport, report_id)
    if report is None:
        raise HTTPException(404, "报告不存在")
    if report.user_id == access.actor_id(user):
        return report
    _require_read(user)
    if not access.can_read_all(user):
        raise HTTPException(403, "无权查看该报告")
    return report


@router.get("/reports/{report_id}/board")
def report_board_detail(response: Response, report=Depends(_load_board_visible),
                        db: Session = Depends(get_db)):
    # Permission is enforced by _load_board_visible, including per-report recipients.
    response.headers["Cache-Control"] = "private, no-store"
    return ok({**report_board.board_for_report(db, report), "content_md": report.content_md})


@router.get("/reports/{report_id}/board/image")
def report_board_image(report=Depends(_load_board_visible), db: Session = Depends(get_db)):
    # Same object permission and renderer as the private work notification.
    try:
        from app.perf_goal.report_image import render_image
        image = render_image(report_board.board_for_report(db, report), report.content_md or "")
    except Exception as exc:
        logger.warning("Report board image failed: report=%s type=%s", report.id, type(exc).__name__)
        print(f"[PERF-REPORT] board image failed: report={report.id} type={type(exc).__name__}", flush=True)
        raise HTTPException(503, "战报图片暂时无法生成，请查看战报详情",
                            headers={"Cache-Control": "private, no-store"}) from None
    return Response(image, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.get("/reports/{report_id}")
def report_detail(report_id: int, db: Session = Depends(get_db), user=Depends(_require_read)):
    report = _load_report_visible(db, report_id, user)
    user_names, team_names = _report_names(db, [report])
    deliveries = (db.query(PerfReportDelivery).filter(PerfReportDelivery.report_id == report.id)
                  .order_by(PerfReportDelivery.id).all())
    return ok({"id": report.id, "slot": report.slot.isoformat(), "scope": report.scope,
               "user_id": report.user_id, "user_name": user_names.get(report.user_id),
               "department_id": report.department_id, "team_name": team_names.get(report.department_id),
               "content_md": report.content_md, "content_json": {
                   key: value for key, value in (report.content_json or {}).items()
                   if key not in {"board", "generation_payload"}},
               "status": report.status, "error": report.error,
               "deliveries": [{**_delivery_summary(row), "destination": row.destination, "attempts": row.attempts,
                               "sent_at": row.sent_at.isoformat() if row.sent_at else None}
                              for row in deliveries]})


@router.post("/reports/{report_id}/resend")
def resend_report(report_id: int, db: Session = Depends(get_db), user=Depends(_require_admin)):
    with delivery.push_lock(db) as acquired:
        if not acquired:
            raise HTTPException(409, "战报正在发送，请稍后刷新查看，本次未发送")
        # End any authentication read snapshot before checking the locked ledger.
        db.rollback()
        db.expire_all()
        report = db.get(PerfReport, report_id)
        if report is None:
            raise HTTPException(404, "报告不存在")
        try:
            recipient = delivery.prepare_manual_resend(db, report)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        if report.scope == "person":
            scope_name = recipient["name"]
        elif report.scope == "leader":
            _user_names, team_names = _report_names(db, [report])
            team_name = team_names.get(report.department_id) or "战队"
            scope_name = f"{team_name}·{recipient['name']}"
        else:
            scope_name = "公司整体"
        delivery.deliver_report(db, report, scope_name)
        return report_detail(report_id, db, user)


# ── 配置 ──────────────────────────────────────────────────
@router.get("/config")
def get_config(db: Session = Depends(get_db), user=Depends(_require_admin)):
    settings = get_settings()
    config = config_store.load_config(db)
    config["worknotice_enabled"] = worknotice_configured(settings)
    return ok(config)


@router.put("/config")
def save_config(payload: ConfigUpdate, db: Session = Depends(get_db), user=Depends(_require_admin)):
    config = config_store.save_config(db, payload, access.actor_id(user))
    settings = get_settings()
    config["worknotice_enabled"] = worknotice_configured(settings)
    return ok(config)
