"""看板 API：roster、overview 口径与状态、trend 累积、战队榜、排名、明细分页与数据范围。"""
from datetime import date

from app.perf_goal import statistics as stats
from tests.perf_goal.conftest import TODAY, become


def test_roster_shape(perf):
    s = perf
    data = s.client.get(f"{s.url}/roster").json()["data"]
    assert len(data["teams"]) == 2 and len(data["unassigned"]) == 1
    alpha = next(t for t in data["teams"] if t["department_id"] == 101)
    assert alpha["name"] == "阿尔法队" and alpha["captain_user_id"] == s.users[1].id
    assert alpha["captain_name"] == "毕晓珍"
    members = {m["user_id"]: m for m in alpha["members"]}
    assert members[s.users[1].id]["is_captain"] is True and members[s.users[1].id]["listed"] is True
    assert members[s.users[1].id]["okki_user_id"] == "90001"
    beta = next(t for t in data["teams"] if t["department_id"] == 102)
    beta_members = {m["user_id"]: m for m in beta["members"]}
    assert beta_members[s.users[4].id]["listed"] is False
    assert data["unassigned"][0]["user_id"] == s.users[5].id
    assert data["unassigned"][0]["listed"] is False


def test_overview_company_listed_only(perf):
    s = perf
    data = s.client.get(f"{s.url}/overview", params={
        "scope": "company", "period_type": "year", "year": 2026}).json()["data"]
    assert data["as_of"] == TODAY.isoformat() and data["period_label"] == "2026 年度"
    tp = stats.workday_time_progress(date(2026, 1, 1), date(2026, 12, 31), TODAY)
    assert data["time_progress"] == tp
    gmv = data["metrics"]["gmv"]
    # 只汇总 listed（users[1..3]）：4600/9000；users[4] 的 400 不计入
    assert gmv["target"] == 9000.0 and gmv["achieved"] == 4600.0
    assert gmv["rate"] == round(4600 / 9000, 4)
    assert gmv["delta_pp"] == round((gmv["rate"] - tp) * 100, 2)
    assert gmv["prev_rate"] is None and gmv["unit"] == "USD"
    new_sign = data["metrics"]["new_sign"]
    assert new_sign["target"] == 10 and new_sign["achieved"] == 2 and new_sign["rate"] == 0.2
    repeat = data["metrics"]["repeat_customers"]
    assert repeat["target"] is None and repeat["rate"] is None and repeat["achieved"] == 2
    assert data["metrics"]["repeat_amount"]["achieved"] == 2500.0
    warnings = data["warnings"]
    new_sign_warn = next(w for w in warnings if w["user_id"] == s.users[1].id and w["metric"] == "new_sign")
    assert new_sign_warn["projected_rate"] < 0.8
    assert new_sign_warn["achieved"] == 1 and new_sign_warn["target"] == 10 and new_sign_warn["gap"] == 9
    assert "新签客户" in new_sign_warn["summary"] and "目标 10 个" in new_sign_warn["summary"]
    assert "还差 9 个" in new_sign_warn["summary"]
    assert "new_sign" not in new_sign_warn["text"] and "外推" not in new_sign_warn["text"]
    assert "USD" not in new_sign_warn["text"]
    assert not new_sign_warn["summary"].startswith(new_sign_warn["name"])


def test_overview_person_and_team(perf):
    s = perf
    person = s.client.get(f"{s.url}/overview", params={
        "scope": "person", "scope_id": s.users[1].id, "period_type": "year"}).json()["data"]
    gmv = person["metrics"]["gmv"]
    assert gmv["target"] == 3000.0 and gmv["achieved"] == 1500.0 and gmv["rate"] == 0.5
    assert person["metrics"]["new_sign"]["target"] == 10
    team = s.client.get(f"{s.url}/overview", params={
        "scope": "team", "scope_id": 102, "period_type": "year"}).json()["data"]
    team_gmv = team["metrics"]["gmv"]
    # 战队仅统计年度设标成员
    assert team_gmv["target"] == 4000.0 and team_gmv["achieved"] == 2000.0
    # 季度口径：Q1 目标缺省 → rate None，achieved 照算
    quarter = s.client.get(f"{s.url}/overview", params={
        "scope": "person", "scope_id": s.users[1].id, "period_type": "quarter",
        "year": 2026, "quarter": 1}).json()["data"]
    assert quarter["metrics"]["gmv"]["target"] is None
    assert quarter["metrics"]["gmv"]["achieved"] == 1500.0
    assert quarter["period_label"] == "2026 Q1"


def test_trend_year_cumulative_and_month_days(perf):
    s = perf
    data = s.client.get(f"{s.url}/trend", params={
        "scope": "person", "scope_id": s.users[1].id, "metric": "gmv",
        "period_type": "year", "year": 2026}).json()["data"]
    assert data["labels"] == [f"2026-{m:02d}" for m in range(1, 13)]
    assert data["cumulative_actual"][:6] == [1000.0, 1500.0, 1500.0, 1500.0, 1500.0, 1500.0]
    assert all(value is None for value in data["cumulative_actual"][6:])
    assert data["period_actual"][:3] == [1000.0, 500.0, 0.0]
    assert data["plan"][:3] == [250.0, 500.0, 750.0]
    assert all(value is None for value in data["plan"][6:])
    assert all(value is None for value in data["time_progress_line"][6:])
    month = s.client.get(f"{s.url}/trend", params={
        "scope": "person", "scope_id": s.users[1].id, "metric": "gmv",
        "period_type": "month", "year": 2026, "month": 1}).json()["data"]
    assert len(month["labels"]) == 31 and month["labels"][0] == "2026-01-01"
    assert month["cumulative_actual"][8] == 0.0 and month["cumulative_actual"][9] == 1000.0
    assert month["period_actual"][9] == 1000.0 and month["period_actual"][10] == 0.0
    new_sign = s.client.get(f"{s.url}/trend", params={
        "scope": "person", "scope_id": s.users[1].id, "metric": "new_sign",
        "period_type": "year", "year": 2026}).json()["data"]
    assert new_sign["cumulative_actual"][0] == 1 and new_sign["cumulative_actual"][5] == 1
    assert new_sign["plan"][6] is None  # 未来点为 null


def test_trend_plan_uses_monthly_split(perf):
    s = perf
    assert s.client.put(f"{s.url}/periods/{s.period.id}/goals", json={"rows": [
        {"user_id": s.users[1].id, "metric": "gmv", "granularity": "month",
         "quarter": 1, "month": m, "target_value": v}
        for m, v in ((1, "100"), (2, "200"), (3, "300"))]}).status_code == 200
    data = s.client.get(f"{s.url}/trend", params={
        "scope": "person", "scope_id": s.users[1].id, "metric": "gmv",
        "period_type": "year", "year": 2026}).json()["data"]
    assert data["plan"][:3] == [100.0, 300.0, 600.0]
    assert data["plan"][5] == 600.0 and data["plan"][6] is None


def test_teams_board_only_includes_annual_participants(perf):
    s = perf
    rows = s.client.get(f"{s.url}/teams", params={"period_type": "year"}).json()["data"]["rows"]
    assert len(rows) == 2
    beta = next(r for r in rows if r["department_id"] == 102)
    assert beta["team_name"] == "贝塔队" and beta["captain_name"] == "尹德魁"
    assert beta["member_count"] == 1
    assert beta["metrics"]["gmv"] == {"target": 4000.0, "achieved": 2000.0, "rate": 0.5}
    assert beta["overall_rate"] == 0.5
    alpha = next(r for r in rows if r["department_id"] == 101)
    members = {m["user_id"]: m for m in beta["members"]}
    assert members[s.users[3].id]["gmv_rate"] == 0.5
    assert s.users[4].id not in members


def test_ranking(perf):
    s = perf
    rows = s.client.get(f"{s.url}/ranking", params={"period_type": "year"}).json()["data"]["rows"]
    assert len(rows) == 3
    by_user = {row["user_id"]: row for row in rows}
    assert by_user[s.users[2].id]["rank"] == 1
    assert by_user[s.users[2].id]["gmv"] == {"target": 2000.0, "achieved": 1100.0, "rate": 0.55}
    assert {by_user[s.users[1].id]["rank"], by_user[s.users[3].id]["rank"]} == {2, 3}
    assert s.users[4].id not in by_user
    tp = stats.workday_time_progress(date(2026, 1, 1), date(2026, 12, 31), TODAY)
    assert by_user[s.users[2].id]["delta_pp"] == round((0.55 - tp) * 100, 2)
    assert by_user[s.users[2].id]["new_sign"]["achieved"] == 1
    asc = s.client.get(f"{s.url}/ranking", params={"sort": "gmv_rate", "order": "asc"}).json()["data"]["rows"]
    assert asc[0]["gmv"]["rate"] == 0.5 and asc[-1]["gmv"]["rate"] == 0.55
    assert s.client.get(f"{s.url}/ranking", params={"sort": "bogus"}).status_code == 422


def test_metric_orders_filters_pagination_summary(perf):
    s = perf
    data = s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "page_size": 2, "page": 1}).json()["data"]
    assert data["total"] == 5 and len(data["items"]) == 2
    assert data["summary"] == {"order_count": 5, "adjustment_count": 0, "amount_usd": 4600.0, "customer_count": 4}
    page3 = s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "page_size": 2, "page": 3}).json()["data"]
    assert page3["total"] == 5 and len(page3["items"]) == 1 and page3["summary"]["order_count"] == 5
    first = data["items"][0]
    assert first["order_id"] == "1004"  # 日期倒序：2026-03-05 最新
    assert first["customer_name"] == "客户三" and first["country"] == "德国"
    assert first["owner_user_id"] == s.users[2].id and first["owner_name"] == "代晴玉"
    assert first["flags"] == []
    new_sign = s.client.get(f"{s.url}/metric-orders", params={"metric": "new_sign"}).json()["data"]
    assert new_sign["total"] == 2 and new_sign["summary"]["customer_count"] == 2
    assert {item["order_id"] for item in new_sign["items"]} == {"1001", "1003"}
    assert "new_sign" in new_sign["items"][0]["flags"]
    repeat = s.client.get(f"{s.url}/metric-orders", params={"metric": "repeat_amount"}).json()["data"]
    assert repeat["total"] == 2 and repeat["summary"]["amount_usd"] == 2500.0
    assert repeat["summary"]["customer_count"] == 2
    ranged = s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "date_from": "2026-02-01"}).json()["data"]
    assert ranged["total"] == 2 and ranged["summary"]["amount_usd"] == 800.0
    assert s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "date_from": "2026-03-01", "date_to": "2026-01-01"}).status_code == 422
    assert s.client.get(f"{s.url}/metric-orders", params={"metric": "bogus"}).status_code == 422


def test_salesperson_scope_restrictions(perf):
    s = perf
    become(s, 2)  # 业务员：仅本人
    assert s.client.get(f"{s.url}/teams").status_code == 403
    assert s.client.get(f"{s.url}/ranking").status_code == 403
    assert s.client.get(f"{s.url}/overview", params={"scope": "company"}).status_code == 403
    assert s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 101}).status_code == 403
    assert s.client.get(f"{s.url}/overview", params={
        "scope": "person", "scope_id": s.users[1].id}).status_code == 403
    mine = s.client.get(f"{s.url}/overview", params={
        "scope": "person", "scope_id": s.users[2].id}).json()["data"]
    assert mine["metrics"]["gmv"]["achieved"] == 1100.0
    orders = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv"}).json()["data"]
    assert orders["total"] == 2 and orders["summary"]["amount_usd"] == 1100.0
    assert s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "user_id": s.users[1].id}).status_code == 403
    assert s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "department_id": 101}).status_code == 403


def test_captain_scope_restrictions(perf):
    s = perf
    become(s, 1)  # 队长：本人 + 本队
    teams = s.client.get(f"{s.url}/teams").json()["data"]["rows"]
    assert len(teams) == 1 and teams[0]["department_id"] == 101
    ranking = s.client.get(f"{s.url}/ranking").json()["data"]["rows"]
    assert {row["user_id"] for row in ranking} == {s.users[1].id, s.users[2].id}
    assert s.client.get(f"{s.url}/overview", params={"scope": "company"}).status_code == 403
    assert s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 102}).status_code == 403
    team = s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 101}).json()["data"]
    assert team["metrics"]["gmv"]["achieved"] == 2600.0
    orders = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv"}).json()["data"]
    assert orders["total"] == 4
    member_orders = s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "user_id": s.users[2].id}).json()["data"]
    assert member_orders["total"] == 2
    assert s.client.get(f"{s.url}/metric-orders", params={
        "metric": "gmv", "user_id": s.users[3].id}).status_code == 403


def test_management_reads_all(perf):
    s = perf
    become(s, 0, ("perf_goal:read",), roles=("supervisor",))
    assert s.client.get(f"{s.url}/overview", params={"scope": "company"}).status_code == 200
    assert len(s.client.get(f"{s.url}/teams").json()["data"]["rows"]) == 2
    assert len(s.client.get(f"{s.url}/ranking").json()["data"]["rows"]) == 3
    assert s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv"}).json()["data"]["total"] == 5


def test_metric_orders_listed_filter_matches_company_overview_without_widening_access(perf):
    s = perf
    params = {"metric": "gmv", "date_from": "2026-01-01", "date_to": TODAY.isoformat()}
    result = s.client.get(f"{s.url}/metric-orders", params=params).json()["data"]
    overview = s.client.get(f"{s.url}/overview", params={"scope": "company", "period_type": "year", "year": 2026}).json()["data"]
    assert result["summary"]["amount_usd"] == overview["metrics"]["gmv"]["achieved"] == 4600.0
    assert {row["owner_user_id"] for row in result["items"]} == {u.id for u in s.users[1:4]}
    original = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv"}).json()["data"]
    assert original["summary"]["amount_usd"] == 4600.0
    become(s, 4)
    own = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv"}).json()["data"]
    assert own["items"] == []
    denied = s.client.get(f"{s.url}/metric-orders", params={**params, "user_id": s.users[1].id})
    assert denied.status_code == 403


def test_unlisted_people_never_reenter_analysis_but_editor_keeps_them(perf):
    s = perf
    from app.perf_goal.models import PerfGoal
    s.db.query(PerfGoal).filter(PerfGoal.user_id == s.users[3].id).delete()
    s.db.commit()
    original = s.client.get(f"{s.url}/roster").json()["data"]
    filtered = s.client.get(f"{s.url}/roster", params={"analysis_only": True}).json()["data"]
    assert len(original["teams"]) == 2 and len(original["unassigned"]) == 1
    assert [t["department_id"] for t in filtered["teams"]] == [101]
    assert filtered["unassigned"] == []
    assert [t["department_id"] for t in s.client.get(f"{s.url}/teams").json()["data"]["rows"]] == [101]
    for period_type, extra in (("year", {}), ("quarter", {"quarter": 1}), ("month", {"month": 2})):
        params = {"scope": "person", "scope_id": s.users[4].id, "year": 2026,
                  "period_type": period_type, **extra}
        assert s.client.get(f"{s.url}/overview", params=params).status_code == 404
        assert s.client.get(f"{s.url}/trend", params={**params, "metric": "gmv"}).status_code == 404
    become(s, 3)
    analysis = s.client.get(f"{s.url}/roster", params={"analysis_only": True}).json()["data"]
    assert analysis["captain_department_id"] == 102
    assert all(t["department_id"] != 102 for t in analysis["teams"])
    assert s.client.get(f"{s.url}/teams").json()["data"]["rows"] == []
    assert s.client.get(f"{s.url}/ranking").json()["data"]["rows"] == []
    assert s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 102}).status_code == 200
    assert s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 101}).status_code == 403


def test_missing_single_metric_keeps_annual_participant_and_unassigned(perf):
    s = perf
    from app.perf_goal.models import PerfGoal
    s.db.add(PerfGoal(period_id=s.period.id, user_id=s.users[5].id, metric="new_sign",
                      granularity="year", target_value=0, updated_by=s.users[0].id))
    s.db.query(PerfGoal).filter(PerfGoal.user_id == s.users[1].id, PerfGoal.metric == "gmv").delete()
    s.db.commit()
    rows = s.client.get(f"{s.url}/ranking").json()["data"]["rows"]
    assert {row["user_id"] for row in rows} == {u.id for u in s.users[1:4]} | {s.users[5].id}
    person = next(row for row in rows if row["user_id"] == s.users[1].id)
    assert person["gmv"]["target"] is None and person["gmv"]["achieved"] == 1500


def test_historical_returns_require_listed_owner_and_keep_original_team(perf):
    s = perf
    from app.sales_return.models import ReturnEffect
    for rid, owner, amount in ((9101, "90004", -50), (9102, "unknown", -70), (9103, "90002", -200)):
        s.db.add(ReturnEffect(return_id=rid, effect_kind="activate", order_id=str(rid),
            owner_okki_user_id=owner, customer_id="old", currency="USD", amount=amount,
            amount_usd=amount, effective_date=date(2026, 2, 1), gmv_eligible=1,
            order_role="repeat", departments=([{"department_id": 102, "rate": 100}] if owner == "90002" else []),
            snapshot={"order_no": str(rid), "customer_name": "Historical"}))
    s.db.commit()
    company = s.client.get(f"{s.url}/overview", params={"scope": "company"}).json()["data"]
    assert company["metrics"]["gmv"]["achieved"] == 4400
    for dept, expected in ((101, 2600), (102, 1800)):
        params = {"scope": "team", "scope_id": dept}
        result = s.client.get(f"{s.url}/overview", params=params).json()["data"]
        assert result["metrics"]["gmv"]["achieved"] == expected
        assert not any("9101" in issue or "9102" in issue for issue in result["data_issues"])
        detail = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv", "department_id": dept}).json()["data"]
        assert detail["summary"]["amount_usd"] == expected
        assert not any(item["owner_user_id"] in (None, s.users[4].id) for item in detail["items"])
    company_detail = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv"}).json()["data"]
    assert company_detail["summary"]["amount_usd"] == 4400
    assert company_detail["summary"]["adjustment_count"] == 1


def test_year_selection_and_cross_year_details_use_each_year_participants(perf):
    s = perf
    from app.perf_goal.models import PerfGoal, PerfGoalPeriod
    from sqlalchemy import text
    old = PerfGoalPeriod(year=2025, name="2025", status="draft", created_by=s.users[0].id)
    s.db.add(old)
    s.db.flush()
    s.db.add(PerfGoal(period_id=old.id, user_id=s.users[4].id, metric="gmv",
                      granularity="year", target_value=100, updated_by=s.users[0].id))
    s.db.execute(text("UPDATE lsordertest.okki_orders SET account_date='2025-02-10' WHERE order_id='1006'"))
    s.db.execute(text("UPDATE lsordertest.okki_orders SET account_date='2025-01-10' WHERE order_id='1001'"))
    s.db.commit()
    prior = s.client.get(f"{s.url}/overview", params={"scope": "company", "year": 2025}).json()["data"]
    assert prior["metrics"]["gmv"]["target"] == 100
    assert prior["metrics"]["gmv"]["achieved"] == 400
    current = s.client.get(f"{s.url}/overview", params={"scope": "company", "year": 2026}).json()["data"]
    assert current["metrics"]["gmv"]["achieved"] == 3600
    assert current["metrics"]["gmv"]["prev_rate"] == 4
    rows = s.client.get(f"{s.url}/ranking", params={"year": 2025}).json()["data"]["rows"]
    assert [row["user_id"] for row in rows] == [s.users[4].id]
    detail = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv", "date_from": "2025-01-01",
                           "date_to": "2026-06-30"}).json()["data"]
    assert detail["summary"]["amount_usd"] == 4000
    assert {row["order_id"] for row in detail["items"]} == {"1002", "1003", "1004", "1005", "1006"}
    missing = s.client.get(f"{s.url}/overview", params={"scope": "company", "year": 2024}).json()["data"]
    assert missing["metrics"]["gmv"]["achieved"] == 0 and missing["metrics"]["gmv"]["target"] is None


def test_unlisted_captain_remains_authorized_without_name_or_personal_metrics(perf):
    s = perf
    from app.perf_goal.models import PerfGoal
    s.db.query(PerfGoal).filter(PerfGoal.user_id == s.users[1].id).delete()
    s.db.commit()
    become(s, 1)
    data = s.client.get(f"{s.url}/roster", params={"analysis_only": True}).json()["data"]
    assert data["captain_department_id"] == 101
    alpha = next(team for team in data["teams"] if team["department_id"] == 101)
    assert alpha["captain_user_id"] == s.users[1].id and alpha["captain_name"] == ""
    assert [m["user_id"] for m in alpha["members"]] == [s.users[2].id]
    rows = s.client.get(f"{s.url}/teams").json()["data"]["rows"]
    assert len(rows) == 1 and rows[0]["captain_name"] == ""
    assert rows[0]["metrics"]["gmv"]["achieved"] == 1100
    assert "included_unlisted" not in rows[0]
    raw = s.client.get(f"{s.url}/roster").json()["data"]
    assert raw["teams"][0]["captain_name"] == "毕晓珍"


def test_team_month_targets_exclude_month_only_people_even_with_stored_auto_value(perf):
    s = perf
    from app.perf_goal.models import PerfGoal, PerfGoalTeamOverride
    for index, amount in ((3, 100), (4, 900)):
        s.db.add(PerfGoal(period_id=s.period.id, user_id=s.users[index].id, metric="gmv",
                          granularity="month", quarter=1, month=2, target_value=amount,
                          updated_by=s.users[0].id))
    s.db.add(PerfGoalTeamOverride(period_id=s.period.id, department_id=102, metric="gmv",
             granularity="month", quarter=1, month=2, auto_value=1000, factor=2))
    s.db.commit()
    data = s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 102,
            "period_type": "month", "year": 2026, "month": 2}).json()["data"]
    assert data["metrics"]["gmv"]["target"] == 200
    assert data["metrics"]["gmv"]["achieved"] == 0
    for endpoint in ("overview", "trend"):
        response = s.client.get(f"{s.url}/{endpoint}", params={"scope": "person", "scope_id": s.users[4].id,
                    "period_type": "month", "year": 2026, "month": 2, "metric": "gmv"})
        assert response.status_code == 404


def test_empty_original_team_keeps_listed_transferred_owner_refund(perf):
    s = perf
    import json
    from app.system.models import SysDict
    from app.sales_return.models import ReturnEffect
    # The listed member moved to Beta; Alpha retains only its unlisted captain.
    from app.perf_goal.models import PerfGoal
    s.db.query(PerfGoal).filter(PerfGoal.user_id == s.users[1].id).delete()
    for member in s.db.query(SysDict).filter(SysDict.type == "dingtalk_gmv_member",
                                             SysDict.code.in_(["90002"])).all():
        member.remark = json.dumps({"department_id": 102})
    s.db.add(ReturnEffect(return_id=9201, effect_kind="activate", order_id="old-9201",
        owner_okki_user_id="90002", customer_id="old", currency="USD", amount=-200,
        amount_usd=-200, effective_date=date(2026, 2, 1), gmv_eligible=1, order_role="repeat",
        departments=[{"department_id": 101, "rate": 100}], snapshot={"order_no": "OLD-9201"}))
    s.db.commit()
    rows = s.client.get(f"{s.url}/teams").json()["data"]["rows"]
    alpha = next(row for row in rows if row["department_id"] == 101)
    assert alpha["member_count"] == 0 and alpha["metrics"]["gmv"]["achieved"] == -200
    assert alpha["members"] == []
    analysis = s.client.get(f"{s.url}/roster", params={"analysis_only": True}).json()["data"]
    assert next(team for team in analysis["teams"] if team["department_id"] == 101)["members"] == []
    become(s, 1)  # Alpha captain retains original-team refund visibility only.
    assert s.client.get(f"{s.url}/overview", params={"scope": "person", "scope_id": s.users[2].id}).status_code == 403
    alpha_overview = s.client.get(f"{s.url}/overview", params={"scope": "team", "scope_id": 101}).json()["data"]
    assert alpha_overview["warnings"] == []
    for endpoint in ("overview", "trend"):
        result = s.client.get(f"{s.url}/{endpoint}", params={"scope": "team", "scope_id": 101,
                             "metric": "gmv"}).json()["data"]
        assert (result["metrics"]["gmv"]["achieved"] if endpoint == "overview"
                else result["cumulative_actual"][5]) == -200
    detail = s.client.get(f"{s.url}/metric-orders", params={"metric": "gmv", "department_id": 101}).json()["data"]
    assert detail["summary"]["amount_usd"] == -200
    assert s.client.get(f"{s.url}/teams", params={"period_type": "month", "month": 3}).json()["data"]["rows"] == []
