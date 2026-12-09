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
    assert cell["remaining"] == 94 and cell["monthly_need"] == 10 and result["months_left"] == 9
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
