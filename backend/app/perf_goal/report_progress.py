"""Monthly report context: year-to-date progress, monthly history and red/amber/green alerts.

Pure functions over order facts and a target lookup so the snapshot builder,
the board and the DingTalk thumbnail all read the same frozen numbers.
"""
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Callable

from app.perf_goal import statistics as stats

TRACKED = ("new_sign", "repeat_customers", "gmv")
COUNT_METRICS = {"new_sign", "repeat_customers"}
NAMES = {"new_sign": "新签客户", "repeat_customers": "复购客户", "gmv": "业绩"}
RED_BELOW = 0.8          # 单月完成率低于 80% 强提醒
YEAR_RED_BELOW = 0.8     # 年度累计不足同期计划 80%
YEAR_AMBER_BELOW = 0.95  # 年度累计不足同期计划 95% 视为明显落后
LEVEL_ORDER = {"green": 0, "none": 0, "amber": 1, "red": 2}
ZERO = Decimal(0)

TargetOf = Callable[[str, str, int | None, int | None], Decimal | None]


def _num(metric: str, value: Decimal | int | None):
    if value is None:
        return None
    value = Decimal(str(value))
    if metric in COUNT_METRICS:
        return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _in_window(facts: list[dict], start: date, end: date) -> list[dict]:
    return [fact for fact in facts if start <= fact["day"] <= end]


def _achieved(facts: list[dict], okki_ids: list[str]) -> dict:
    return stats.sum_totals(stats.aggregate(facts), okki_ids)


def month_level(rate: float | None, time_progress: float, complete: bool) -> str:
    """Full months compare with the target; open months with elapsed working time.

    Decimal arithmetic keeps exact thresholds exact (60% done at 75% elapsed is 80%, not red)."""
    if rate is None:
        return "none"
    value = Decimal(str(rate))
    if value >= 1:
        return "green"
    if complete or time_progress >= 1:
        pace = value
    elif time_progress > 0:
        pace = value / Decimal(str(time_progress))
    else:
        return "none"
    if pace < Decimal(str(RED_BELOW)):
        return "red"
    return "amber" if pace < 1 else "green"


def _year_level(achieved: Decimal, planned: Decimal | None) -> str:
    if planned is None or planned <= 0:
        return "none"
    share = achieved / planned
    if share < Decimal(str(YEAR_RED_BELOW)):
        return "red"
    return "amber" if share < Decimal(str(YEAR_AMBER_BELOW)) else "green"


def _fmt(metric: str, value) -> str:
    if metric in COUNT_METRICS:
        return f"{_num(metric, value)} 个"
    amount = Decimal(str(value))
    if abs(amount) >= 10000:
        text = f"{amount / 10000:,.1f}".rstrip("0").rstrip(".")
        return f"{text} 万美元"
    return f"{_num(metric, amount):,.0f} 美元"


def _pct(rate: float) -> str:
    """Round down so a shortfall never reads as the threshold (79.99% -> 79.9%, not 80%)."""
    value = (Decimal(str(rate)) * 100).quantize(Decimal("0.1"), rounding=ROUND_FLOOR)
    text = f"{value:f}".rstrip("0").rstrip(".")
    return f"{text}%"


def build_progress(facts: list[dict], okki_ids: list[str], target_of: TargetOf, *,
                   year: int, month: int, as_of: date, time_progress: float,
                   is_full_month: bool, prior_misses: dict[str, int] | None = None) -> dict:
    """Year context for one scope; facts must cover 1 Jan through as_of of the report year.

    prior_misses: consecutive missed full months right before 1 Jan (from last year's frozen
    monthly results), continued only when every finished month this year also missed."""
    months = []
    for m in range(1, month + 1):
        quarter = (m - 1) // 3 + 1
        start, end = stats.period_bounds("month", year, quarter, m)
        complete = m < month or is_full_month
        window = _achieved(_in_window(facts, start, min(end, as_of)), okki_ids)
        cells = {}
        for metric in TRACKED:
            target = target_of(metric, "month", quarter, m)
            rate = stats.rate_of(window[metric], target)
            cells[metric] = {"target": _num(metric, target), "achieved": _num(metric, window[metric]),
                             "rate": rate, "level": month_level(rate, 1.0 if complete else time_progress, complete)}
        months.append({"month": m, "complete": complete, "metrics": cells})

    ytd = _achieved(_in_window(facts, date(year, 1, 1), as_of), okki_ids)
    months_left = 12 - month + (0 if is_full_month else 1)
    metrics, alerts = {}, []
    for metric in TRACKED:
        year_target = target_of(metric, "year", None, None)
        month_targets = [target_of(metric, "month", (m - 1) // 3 + 1, m) for m in range(1, month + 1)]
        if all(t is None for t in month_targets) and year_target is not None:
            planned = year_target * Decimal(str(stats.workday_time_progress(date(year, 1, 1), date(year, 12, 31), as_of)))
        elif all(t is not None for t in month_targets) or year_target is not None:
            # Keep every month target that was set; an unset month counts as a twelfth of the year.
            filled = [t if t is not None else year_target / 12 for t in month_targets]
            share = Decimal(str(1.0 if is_full_month else time_progress))
            planned = sum(filled[:-1], ZERO) + filled[-1] * share
        else:
            planned = None
        achieved = Decimal(str(ytd[metric]))
        remaining = max(year_target - achieved, ZERO) if year_target is not None else None
        need = remaining / months_left if remaining is not None and months_left > 0 else None
        if need is not None and metric in COUNT_METRICS:
            need = need.quantize(Decimal("1"), rounding=ROUND_CEILING)  # at least one customer while any remain
        finished = [row for row in months if row["complete"]]
        streak = 0
        for row in reversed(finished):
            cell = row["metrics"][metric]
            if cell["rate"] is None or cell["rate"] >= 1:
                break
            streak += 1
        if streak == len(finished):
            streak += (prior_misses or {}).get(metric, 0)
        current = months[-1]["metrics"][metric]
        metrics[metric] = {
            "year_target": _num(metric, year_target),
            "achieved": _num(metric, achieved),
            "rate": stats.rate_of(achieved, year_target),
            "planned": _num(metric, planned),
            "plan_rate": stats.rate_of(planned, year_target) if planned is not None else None,
            "behind": _num(metric, planned - achieved) if planned is not None else None,
            "remaining": _num(metric, remaining),
            "monthly_need": _num(metric, need),
            "miss_streak": streak,
            "month_level": current["level"],
            "year_level": _year_level(achieved, planned),
        }
        alerts.extend(_metric_alerts(metric, current, metrics[metric], is_full_month))
    alerts.sort(key=lambda row: -LEVEL_ORDER[row["level"]])
    level = max((row["level"] for row in alerts), key=LEVEL_ORDER.get, default="green")
    if all(metrics[m]["month_level"] == "none" for m in TRACKED) and not alerts:
        level = "none"
    return {"metrics": metrics, "months": months, "months_left": months_left,
            "alerts": alerts, "level": level}


def _metric_alerts(metric: str, current: dict, year: dict, is_full_month: bool) -> list[dict]:
    name, rows = NAMES[metric], []
    rate = current["rate"]
    if current["level"] == "red":
        if is_full_month:
            text = f"{name}本月只完成 {_pct(rate)}，低于 80%"
        else:
            text = f"{name}本月完成 {_pct(rate)}，进度明显偏慢"
        rows.append({"metric": metric, "kind": "month", "level": "red", "text": text})
    if year["miss_streak"] >= 2:
        rows.append({"metric": metric, "kind": "streak", "level": "red",
                     "text": f"{name}已连续 {year['miss_streak']} 个月没完成目标"})
    if year["year_level"] in ("red", "amber") and year["behind"] is not None and year["behind"] > 0:
        rows.append({"metric": metric, "kind": "year", "level": year["year_level"],
                     "text": f"{name}全年进度比计划少 {_fmt(metric, year['behind'])}"})
    return rows
