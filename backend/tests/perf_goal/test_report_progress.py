"""Year progress, monthly history and alert levels for monthly reports."""
from datetime import date
from decimal import Decimal

from app.perf_goal import report_board, report_progress


def fact(month, day, role="new_sign", amount="100", company="c", owner="a", source=None):
    return {"day": date(2026, month, day), "amount": Decimal(amount), "role": role,
            "owner": owner, "company_id": company, "source_type": source}


def targets(month_new=10, year_new=120, month_gmv=1000, year_gmv=12000, month_repeat=2, year_repeat=24):
    table = {("new_sign", "month"): month_new, ("new_sign", "year"): year_new,
             ("gmv", "month"): month_gmv, ("gmv", "year"): year_gmv,
             ("repeat_customers", "month"): month_repeat, ("repeat_customers", "year"): year_repeat}

    def target_of(metric, granularity, quarter, month):
        value = table.get((metric, granularity))
        return None if value is None else Decimal(value)
    return target_of


def new_signs(month, count, owner="a"):
    return [fact(month, 5, company=f"m{month}-{i}", owner=owner) for i in range(count)]


def test_full_month_levels_streak_and_year_gap():
    facts = new_signs(1, 10) + new_signs(2, 7) + new_signs(3, 9)
    result = report_progress.build_progress(facts, ["a"], targets(), year=2026, month=3,
                                            as_of=date(2026, 3, 31), time_progress=1.0, is_full_month=True)
    cell = result["metrics"]["new_sign"]
    assert [row["metrics"]["new_sign"]["level"] for row in result["months"]] == ["green", "red", "amber"]
    assert cell["miss_streak"] == 2
    assert cell["achieved"] == 26 and cell["planned"] == 30 and cell["behind"] == 4
    assert cell["remaining"] == 94 and cell["monthly_need"] == 11 and result["months_left"] == 9  # 10.4 rounds up
    assert cell["year_level"] == "amber"
    texts = [row["text"] for row in result["alerts"]]
    assert "新签客户已连续 2 个月没完成目标" in texts
    assert "新签客户全年进度比计划少 4 个" in texts
    assert result["level"] == "red"
    assert all("%" not in text or "本月" in text for text in texts)


def test_open_month_compares_with_elapsed_time_and_ignores_it_for_streaks():
    facts = new_signs(1, 5) + new_signs(2, 4)
    result = report_progress.build_progress(facts, ["a"], targets(), year=2026, month=2,
                                            as_of=date(2026, 2, 14), time_progress=0.5, is_full_month=False)
    current = result["months"][-1]
    assert current["complete"] is False
    assert current["metrics"]["new_sign"]["level"] == "amber"  # 40% done at 50% of the month
    assert result["metrics"]["new_sign"]["miss_streak"] == 1   # only January counts as finished
    assert result["metrics"]["new_sign"]["planned"] == 15
    assert result["months_left"] == 11
    slow = report_progress.build_progress(new_signs(2, 1), ["a"], targets(), year=2026, month=2,
                                          as_of=date(2026, 2, 14), time_progress=0.5, is_full_month=False)
    assert slow["months"][-1]["metrics"]["new_sign"]["level"] == "red"
    assert "新签客户本月完成 10%，进度明显偏慢" in [row["text"] for row in slow["alerts"]]


def test_year_count_dedupes_customers_and_missing_targets_stay_unknown():
    facts = [fact(1, 3, role="repeat", company="x"), fact(2, 3, role="repeat", company="x"),
             fact(2, 9, role="repeat", company="x", owner="b")]
    result = report_progress.build_progress(facts, ["a"], lambda *args: None, year=2026, month=2,
                                            as_of=date(2026, 2, 28), time_progress=1.0, is_full_month=True)
    cell = result["metrics"]["repeat_customers"]
    assert [row["metrics"]["repeat_customers"]["achieved"] for row in result["months"]] == [1, 1]
    assert cell["achieved"] == 1
    assert cell["year_target"] is None and cell["remaining"] is None and cell["miss_streak"] == 0
    assert result["alerts"] == [] and result["level"] == "none"


def test_follow_ups_list_teams_and_people_missing_two_months():
    streak = {"metrics": {"new_sign": {"miss_streak": 2}, "gmv": {"miss_streak": 3},
                          "repeat_customers": {"miss_streak": 1}}}
    team = {"scope": "team", "scope_name": "三队", "progress": streak,
            "people": [{"name": "张三", "team_name": "三队", "progress": streak},
                       {"name": "李四", "team_name": "三队", "progress": None}], "children": []}
    root = {"scope": "company", "children": [team], "people": team["people"]}
    report_board.add_board_summaries(root)
    assert [row["name"] for row in root["follow_ups"]] == ["三队", "张三"]
    assert [item["text"] for item in root["follow_ups"][0]["items"]] == [
        "新签客户连续 2 个月没完成目标", "业绩连续 3 个月没完成目标"]
    assert [row["name"] for row in team["follow_ups"]] == ["张三"]


def test_year_end_gap_plan_fill_threshold_and_cross_year_streak():
    # December closed with a gap: nothing left to spread, but the gap is still reported.
    december = report_progress.build_progress(new_signs(12, 1), ["a"], targets(), year=2026, month=12,
                                              as_of=date(2026, 12, 31), time_progress=1.0, is_full_month=True)
    assert december["months_left"] == 0 and december["metrics"]["new_sign"]["remaining"] == 119
    assert december["metrics"]["new_sign"]["monthly_need"] is None

    # January set explicitly, February unset: February counts as a twelfth of the year, never lowers the plan.
    def partial(metric, granularity, quarter, month):
        if granularity == "year":
            return Decimal(1200)
        return Decimal(600) if month == 1 else None
    plan = report_progress.build_progress([], ["a"], partial, year=2026, month=2,
                                          as_of=date(2026, 2, 28), time_progress=1.0, is_full_month=True)
    assert plan["metrics"]["gmv"]["planned"] == 700

    # 60% done at 75% elapsed is exactly 80% of the pace: amber, not red.
    assert report_progress.month_level(0.6, 0.75, False) == "amber"
    assert report_progress.month_level(0.7999, 1.0, True) == "red"
    low = report_progress.build_progress(new_signs(3, 7), ["a"],
                                         targets(month_new=8.75), year=2026, month=3,
                                         as_of=date(2026, 3, 31), time_progress=1.0, is_full_month=True)
    texts = [row["text"] for row in low["alerts"]]
    assert low["months"][-1]["metrics"]["new_sign"]["level"] == "amber"  # 7 / 8.75 is exactly 80%
    assert not any(text.startswith("新签客户本月只完成") for text in texts)

    # One customer left over six months still needs one, never "0 per month".
    need = report_progress.build_progress(new_signs(6, 119 - 0), ["a"], targets(), year=2026, month=6,
                                          as_of=date(2026, 6, 30), time_progress=1.0, is_full_month=True)
    assert need["metrics"]["new_sign"]["remaining"] == 1 and need["metrics"]["new_sign"]["monthly_need"] == 1

    # November and December missed last year; January also missed -> three months running.
    jan = report_progress.build_progress(new_signs(1, 5), ["a"], targets(), year=2026, month=1,
                                         as_of=date(2026, 1, 31), time_progress=1.0, is_full_month=True,
                                         prior_misses={"new_sign": 2})
    assert jan["metrics"]["new_sign"]["miss_streak"] == 3
    # Mid-January: the open month is not finished, so last year's streak carries over unchanged.
    mid = report_progress.build_progress(new_signs(1, 1), ["a"], targets(), year=2026, month=1,
                                         as_of=date(2026, 1, 10), time_progress=0.3, is_full_month=False,
                                         prior_misses={"new_sign": 2})
    assert mid["metrics"]["new_sign"]["miss_streak"] == 2
    assert "新签客户已连续 2 个月没完成目标" in [row["text"] for row in mid["alerts"]]
    # A met month this year breaks the carry-over.
    met = report_progress.build_progress(new_signs(1, 10) + new_signs(2, 1), ["a"], targets(), year=2026, month=2,
                                         as_of=date(2026, 2, 28), time_progress=1.0, is_full_month=True,
                                         prior_misses={"new_sign": 5})
    assert met["metrics"]["new_sign"]["miss_streak"] == 1


def test_alert_percent_rounds_down_below_threshold():
    assert report_progress._pct(0.7999) == "79.9%"
    assert report_progress._pct(0.75) == "75%"


def test_prior_misses_read_last_years_full_month_snapshots(perf):
    from app.core.time import beijing_now
    from app.perf_goal import snapshots
    from app.perf_goal.models import PerfSnapshot

    def snap(month, new_rate, gmv_rate, full=True):
        perf.db.add(PerfSnapshot(period_type="month", year=2025, quarter=(month - 1) // 3 + 1, month=month,
                                 scope="team", scope_id="7", as_of=date(2025, month, 28), created_at=beijing_now(),
                                 payload={"is_full_month": full, "metrics": {
                                     "new_sign": {"rate": new_rate}, "gmv": {"rate": gmv_rate},
                                     "repeat_customers": {"rate": None}}}))
    snap(12, 0.5, 1.2)
    snap(11, 0.9, 0.7)
    snap(10, 1.0, 0.5)
    perf.db.commit()
    assert snapshots._prior_misses(perf.db, 2026, "team", "7") == {"new_sign": 2, "gmv": 0, "repeat_customers": 0}
    assert snapshots._prior_misses(perf.db, 2026, "team", "8") == {"new_sign": 0, "gmv": 0, "repeat_customers": 0}
