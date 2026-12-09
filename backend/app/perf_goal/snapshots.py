"""统计快照：看板日更（年度）与战报推送（月度）的冻结点。"""
from datetime import date

from app.perf_goal.report_board import daily_metric_details

from sqlalchemy.orm import Session

from app.core.time import beijing_now, beijing_today
from app.perf_goal import report_progress, statistics as stats, trend
from app.perf_goal.models import METRICS, PerfGoalPeriod, PerfSnapshot
from app.perf_goal.teams import all_people, analysis_roster, roster


def period_roster(db: Session, period_id: int | None, start: date, end: date) -> dict:
    """Annual participants plus original teams carrying their returns in this period."""
    raw = roster(db, period_id)
    selected = analysis_roster(raw)
    selected["teams"] = trend.analysis_teams(db, raw, start, end)
    return selected


def report_period_for_slot(slot: date) -> dict:
    """战报统计周期：每月 10/20 号统计当月，每月 1 号统计前一个月全月。"""
    if slot.day == 1:
        if slot.month == 1:
            year, month = slot.year - 1, 12
        else:
            year, month = slot.year, slot.month - 1
        is_full_month = True
    else:
        year, month = slot.year, slot.month
        is_full_month = False
    quarter = (month - 1) // 3 + 1
    start, end = stats.period_bounds("month", year, quarter, month)
    as_of = end if is_full_month else min(slot, end)
    return {
        "year": year,
        "quarter": quarter,
        "month": month,
        "start": start,
        "end": end,
        "as_of": as_of,
        "is_full_month": is_full_month,
        "period_label": f"{year}年{month}月",
    }


def resolve_period_for_year(db: Session, period, year: int):
    """按目标年份解析批次；优先使用同年份批次，否则回查该年 active/最新批次。"""
    if period is not None and period.year == year:
        return period
    return (db.query(PerfGoalPeriod)
            .filter(PerfGoalPeriod.year == year)
            .order_by((PerfGoalPeriod.status == "active").desc(),
                      PerfGoalPeriod.id.desc()).first())


def _scope_people(roster_data: dict, scope: str, scope_id: str, listed: set[int]) -> list[dict]:
    people = all_people(roster_data)
    if scope == "company":
        return [p for p in people if p["user_id"] in listed]
    if scope == "team":
        department_id = int(scope_id)
        return [p for p in people if p["department_id"] == department_id]
    user_id = int(scope_id)
    return [p for p in people if p["user_id"] == user_id]


def _scope_name(roster_data: dict, scope: str, scope_id: str) -> str:
    if scope == "company":
        return "公司整体"
    if scope == "team":
        team = next((t for t in roster_data["teams"] if t["department_id"] == int(scope_id)), None)
        return team["name"] if team else scope_id
    person = next((p for p in all_people(roster_data) if p["user_id"] == int(scope_id)), None)
    return person["name"] if person else scope_id


def _person_rows(people: list[dict], totals: dict[str, dict], goals: dict[tuple, object],
                 granularity: str, quarter: int | None, month: int | None,
                 time_progress: float) -> list[dict]:
    rows = []
    for person in people:
        achieved = stats.owner_total(totals, person["okki_user_id"])
        person_metrics = {}
        for metric in METRICS:
            target = (goals.get((person["user_id"], metric, granularity, quarter, month))
                      if person["user_id"] is not None else None)
            person_metrics[metric] = {
                "target": None if target is None else trend._num(metric, target),
                "achieved": trend._num(metric, achieved[metric]),
                "rate": stats.rate_of(achieved[metric], target),
            }
        gmv_rate = person_metrics["gmv"]["rate"]
        delta = stats.delta_pp(gmv_rate, time_progress)
        rows.append({
            "user_id": person["user_id"],
            "name": person["name"],
            "team_name": person["team_name"],
            "is_captain": person["is_captain"],
            "metrics": person_metrics,
            "delta_pp": delta,
            "status": stats.status_for(gmv_rate, delta),
        })
    rows.sort(key=lambda row: (
        row["metrics"]["gmv"]["rate"] is None,
        -(row["metrics"]["gmv"]["rate"] or 0),
        -(row["metrics"]["gmv"]["achieved"] or 0),
    ))
    return rows


def _company_teams(db: Session, roster_data: dict, team_targets: dict[tuple, object],
                   granularity: str, quarter: int | None, month: int | None,
                   listed: set[int], start: date, capped: date) -> list[dict]:
    rows = []
    for team in roster_data["teams"]:
        department_id = team["department_id"]
        members = trend._historical_people(db, team["members"], roster_data, "team", start, capped, department_id)
        okki_ids = [m["okki_user_id"] for m in members]
        facts, _ = trend._facts(db, members, start, capped, department_id=department_id)
        totals = stats.aggregate(facts)
        metrics = {}
        for metric in METRICS:
            achieved = stats.sum_totals(totals, okki_ids)[metric]
            target = team_targets.get((department_id, metric, granularity, quarter, month))
            metrics[metric] = {
                "target": None if target is None else trend._num(metric, target),
                "achieved": trend._num(metric, achieved),
                "rate": stats.rate_of(achieved, target),
            }
        rows.append({
            "department_id": department_id,
            "team_name": team["name"],
            "captain_user_id": team["captain_user_id"],
            "captain_name": (team["captain_name"] if team["captain_user_id"] in listed else None),
            "member_count": len(team["members"]),
            "historical_return_note": ("含按原部门归属确认的历史退货扣减"
                                       if any(m.get("historical_return_owner") for m in members) else ""),
            "metrics": metrics,
        })
    rows.sort(key=lambda row: (
        row["metrics"]["gmv"]["rate"] is None,
        -(row["metrics"]["gmv"]["rate"] or 0),
        -(row["metrics"]["gmv"]["achieved"] or 0),
    ))
    return rows


def _month_progress(db: Session, period, goals: dict, team_targets: dict, roster_data: dict,
                    scope: str, scope_key: int | None, people: list[dict], listed: set[int],
                    people_rows: list[dict], year: int, month: int, as_of: date,
                    time_progress: float, is_full_month: bool) -> dict:
    """Year-to-date history for the monthly report; attaches each listed member's own context."""
    year_start = date(year, 1, 1)
    department_id = scope_key if scope == "team" else None
    year_people = (trend._historical_people(db, people, roster_data, scope, year_start, as_of, department_id)
                   if scope == "team" else people)
    facts, _ = trend._facts(db, year_people, year_start, as_of, department_id=department_id)
    common = {"year": year, "month": month, "as_of": as_of,
              "time_progress": time_progress, "is_full_month": is_full_month}

    def scope_target(metric, granularity, quarter, slot_month):
        return trend._target_for(db, period, goals, team_targets, scope, scope_key, metric,
                                 granularity, quarter, slot_month, people, listed)

    scope_id = "company" if scope == "company" else str(scope_key)
    progress = report_progress.build_progress(
        facts, [p["okki_user_id"] for p in year_people], scope_target,
        prior_misses=_prior_misses(db, year, scope, scope_id), **common)
    okki_by_user = {p["user_id"]: p["okki_user_id"] for p in people}
    facts_by_owner: dict[str, list[dict]] = {}
    for fact in facts:
        facts_by_owner.setdefault(str(fact["owner"]), []).append(fact)
    for row in people_rows:
        user_id = row.get("user_id")
        if user_id not in listed or user_id not in okki_by_user:
            continue

        def person_target(metric, granularity, quarter, slot_month, uid=user_id):
            return goals.get((uid, metric, granularity, quarter, slot_month))

        okki = okki_by_user[user_id]
        row["progress"] = report_progress.build_progress(
            facts_by_owner.get(str(okki), []), [okki], person_target,
            prior_misses=_prior_misses(db, year, "person", str(user_id)), **common)
    return progress


def _prior_misses(db: Session, year: int, scope: str, scope_id: str) -> dict[str, int]:
    """Consecutive missed months at the end of last year, read from its frozen full-month snapshots."""
    misses = {metric: 0 for metric in report_progress.TRACKED}
    open_metrics = set(misses)
    for month in range(12, 0, -1):
        if not open_metrics:
            break
        snap = get_month_snapshot(db, year - 1, month, scope, scope_id)
        payload = (snap.payload or {}) if snap is not None else {}
        if not payload.get("is_full_month"):
            break
        for metric in list(open_metrics):
            rate = ((payload.get("metrics") or {}).get(metric) or {}).get("rate")
            if rate is None or rate >= 1:
                open_metrics.discard(metric)
            else:
                misses[metric] += 1
    return misses


def build_payload(db: Session, period, scope: str, scope_id: str, as_of: date,
                  period_type: str = "year", year: int | None = None,
                  quarter: int | None = None, month: int | None = None,
                  is_full_month: bool = False) -> dict:
    """Frozen facts for one scope (year or month); every number the report/AI quotes lives here."""
    target_year = year or (period.year if period is not None else as_of.year)
    effective_period = period if (period is not None and period.year == target_year) else None
    period_id = effective_period.id if effective_period is not None else None

    if period_type == "month":
        target_month = month or as_of.month
        target_quarter = quarter or ((target_month - 1) // 3 + 1)
        start, end = stats.period_bounds("month", target_year, target_quarter, target_month)
        granularity, slot_quarter, slot_month = "month", target_quarter, target_month
        label = f"{target_year}年{target_month}月"
    else:
        period_type = "year"
        target_quarter, target_month = None, None
        start, end = date(target_year, 1, 1), date(target_year, 12, 31)
        granularity, slot_quarter, slot_month = "year", None, None
        label = stats.period_label("year", target_year, None, None)

    capped = end if is_full_month else min(as_of, end)
    roster_data = period_roster(db, period_id, start, capped)
    listed = trend._listed_user_ids(db, period_id) if period_id is not None else set()
    goals = trend._goals_index(db, period_id) if period_id is not None else {}
    team_targets = (trend._team_target_index(db, period_id, roster_data)
                    if period_id is not None and scope in ("team", "company") else {})
    time_progress = 1.0 if is_full_month else stats.workday_time_progress(start, end, as_of)
    scope_key: int | None = None if scope == "company" else int(scope_id)

    people = _scope_people(roster_data, scope, scope_id, listed)
    dept_for_facts = int(scope_id) if scope == "team" else None
    facts_people = (trend._historical_people(db, people, roster_data, scope, start, capped, dept_for_facts)
                    if scope in ("company", "team") else people)
    facts, issues = trend._facts(db, facts_people, start, capped, department_id=dept_for_facts)
    totals = stats.aggregate(facts)

    metrics = {}
    metric_okki_ids = [p["okki_user_id"] for p in facts_people]
    for metric in METRICS:
        achieved = stats.sum_totals(totals, metric_okki_ids)[metric]
        target = trend._target_for(db, effective_period, goals, team_targets, scope, scope_key, metric,
                                   granularity, slot_quarter, slot_month, people, listed)
        rate = stats.rate_of(achieved, target)
        metrics[metric] = {
            "target": None if target is None else trend._num(metric, target),
            "achieved": trend._num(metric, achieved),
            "rate": rate,
            "delta_pp": stats.delta_pp(rate, time_progress),
            "unit": stats.METRIC_UNITS[metric],
        }

    if scope == "company":
        roster_all = all_people(roster_data)
        all_facts, _ = trend._facts(db, roster_all, start, capped)
        all_totals = stats.aggregate(all_facts)
        people_rows = _person_rows(roster_all, all_totals, goals, granularity,
                                   slot_quarter, slot_month, time_progress)
        teams_rows = _company_teams(db, roster_data, team_targets, granularity,
                                    slot_quarter, slot_month, listed, start, capped)
        warnings = trend._warnings(people, goals, granularity, slot_quarter, slot_month,
                                   totals, start, end, capped)
    else:
        people_rows = _person_rows(people, totals, goals, granularity,
                                   slot_quarter, slot_month, time_progress)
        teams_rows = []
        warnings = trend._warnings(people, goals, granularity, slot_quarter, slot_month,
                                   totals, start, end, capped)

    progress = (_month_progress(db, effective_period, goals, team_targets, roster_data, scope, scope_key,
                                people, listed, people_rows, target_year, target_month, capped,
                                time_progress, is_full_month)
                if period_type == "month" else None)
    elapsed = stats.workdays_between(start, capped)
    remaining = stats.workdays_between(start, end) - elapsed
    return {
        **({"progress": progress} if progress is not None else {}),
        **({"goal_period_id": period_id, "metric_details": daily_metric_details(facts),
            "person_metric_details": {str(person["user_id"]): daily_metric_details(
                [fact for fact in facts if fact["owner"] == str(person["okki_user_id"])])
                for person in people} if scope == "team" else {}} if period_type == "month" else {}),
        "period_type": period_type,
        "year": target_year,
        "quarter": target_quarter,
        "month": target_month,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "as_of": capped.isoformat(),
        "is_full_month": is_full_month,
        "period_label": label,
        "scope": scope,
        "scope_id": str(scope_id),
        "scope_name": _scope_name(roster_data, scope, scope_id),
        "time_progress": time_progress,
        "elapsed_workdays": elapsed,
        "remaining_workdays": remaining,
        "metrics": metrics,
        "teams": teams_rows,
        "people": people_rows,
        "historical_return_note": ("含按原部门归属确认的历史退货扣减；成员明细仅列当前有目标成员。"
                                   if scope == "team" and any(p.get("historical_return_owner") for p in facts_people) else ""),
        "warnings": warnings,
        "issue_count": len(issues),
        "frozen_at": beijing_now().isoformat(),
    }


def upsert_snapshot(db: Session, period, scope: str, scope_id: str, as_of: date,
                    period_type: str = "year", year: int | None = None,
                    quarter: int | None = None, month: int | None = None,
                    is_full_month: bool = False) -> PerfSnapshot:
    payload = build_payload(db, period, scope, scope_id, as_of,
                            period_type=period_type, year=year,
                            quarter=quarter, month=month, is_full_month=is_full_month)
    target_year = payload["year"]
    target_quarter = payload["quarter"]
    target_month = payload["month"]
    query = db.query(PerfSnapshot).filter(
        PerfSnapshot.period_type == payload["period_type"],
        PerfSnapshot.year == target_year,
        PerfSnapshot.quarter.is_(None) if target_quarter is None else PerfSnapshot.quarter == target_quarter,
        PerfSnapshot.month.is_(None) if target_month is None else PerfSnapshot.month == target_month,
        PerfSnapshot.scope == scope,
        PerfSnapshot.scope_id == str(scope_id),
    )
    row = query.first()
    if row is None:
        row = PerfSnapshot(period_type=payload["period_type"], year=target_year,
                           quarter=target_quarter, month=target_month,
                           scope=scope, scope_id=str(scope_id))
        db.add(row)
    row.as_of = date.fromisoformat(payload["as_of"])
    row.payload = payload
    row.created_at = beijing_now()
    db.flush()
    return row


def refresh_year_snapshots(db: Session, period, as_of: date | None = None) -> dict[str, int]:
    """刷新 company/team/person 三级 year 口径快照；返回各级数量。"""
    as_of = as_of or beijing_today()
    roster_data = period_roster(db, period.id, date(period.year, 1, 1),
                                min(as_of, date(period.year, 12, 31)))
    listed = trend._listed_user_ids(db, period.id)
    counts = {"company": 0, "team": 0, "person": 0}
    upsert_snapshot(db, period, "company", "company", as_of)
    counts["company"] = 1
    for team in roster_data["teams"]:
        upsert_snapshot(db, period, "team", str(team["department_id"]), as_of)
        counts["team"] += 1
    for person in all_people(roster_data):
        if person["user_id"] in listed:
            upsert_snapshot(db, period, "person", str(person["user_id"]), as_of)
            counts["person"] += 1
    db.commit()
    return counts


def refresh_month_snapshots(db: Session, period, slot: date) -> dict[str, int]:
    """按触发日刷新月度快照（10/20 号为当月，1 号为上月全月）。"""
    info = report_period_for_slot(slot)
    effective_period = resolve_period_for_year(db, period, info["year"])
    period_id = effective_period.id if effective_period is not None else None
    roster_data = period_roster(db, period_id, info["start"], info["as_of"])
    listed = trend._listed_user_ids(db, period_id) if period_id is not None else set()

    counts = {"company": 0, "team": 0, "person": 0}
    kwargs = {
        "period_type": "month",
        "year": info["year"],
        "quarter": info["quarter"],
        "month": info["month"],
        "is_full_month": info["is_full_month"],
    }
    upsert_snapshot(db, effective_period, "company", "company", info["as_of"], **kwargs)
    counts["company"] = 1
    for team in roster_data["teams"]:
        upsert_snapshot(db, effective_period, "team", str(team["department_id"]), info["as_of"], **kwargs)
        counts["team"] += 1
    for person in all_people(roster_data):
        if person["user_id"] in listed:
            upsert_snapshot(db, effective_period, "person", str(person["user_id"]), info["as_of"], **kwargs)
            counts["person"] += 1
    db.commit()
    return counts


def get_year_snapshot(db: Session, year: int, scope: str, scope_id: str) -> PerfSnapshot | None:
    return (db.query(PerfSnapshot)
            .filter_by(period_type="year", year=year, quarter=None, month=None,
                       scope=scope, scope_id=str(scope_id)).first())


def get_month_snapshot(db: Session, year: int, month: int, scope: str, scope_id: str) -> PerfSnapshot | None:
    quarter = (month - 1) // 3 + 1
    return (db.query(PerfSnapshot)
            .filter_by(period_type="month", year=year, quarter=quarter, month=month,
                       scope=scope, scope_id=str(scope_id)).first())
