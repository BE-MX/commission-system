"""Frozen report periods, object authorization and reconciled daily contributions."""
from copy import deepcopy
from datetime import date
from decimal import Decimal

from app.perf_goal import jobs, report_ai, report_board, snapshots
from app.perf_goal.models import PerfGoal, PerfReport
from tests.perf_goal.conftest import become


def make_report(s, scope="company", uid=None):
    report = PerfReport(slot=date(2026, 1, 20), scope=scope,
                        user_id=uid or s.users[0].id, status="failed")
    s.db.add(report)
    s.db.commit()
    return report


def test_daily_details_dedupe_across_days_and_keep_negative_returns():
    def fact(day, amount, role="repeat", owner="a", source=None):
        return dict(day=date(2026, 1, day), amount=Decimal(amount), role=role,
                    owner=owner, company_id="c", source_type=source)
    rows = report_board.daily_metric_details([
        fact(10, "100"), fact(20, "50"), fact(20, "20", owner="b"),
        fact(21, "-30", source="sales_return"), fact(22, "1", role="new_sign")])
    assert sum(x["achieved"] for x in rows["gmv"]) == 141
    assert sum(x["achieved"] for x in rows["repeat_amount"]) == 140
    assert sum(x["achieved"] for x in rows["repeat_customers"]) == 2
    assert rows["repeat_customers"][1]["achieved"] == 1
    assert sum(x["achieved"] for x in rows["new_sign"]) == 1


def test_attainment_uses_independent_goals_and_each_frozen_scope():
    def metrics(gmv, new_sign):
        return {key: {"achieved": value, "target": target}
                for key, (value, target) in zip(("gmv", "new_sign"), (gmv, new_sign))}

    on_goal = metrics((100, 100), (0, 3))
    short = metrics((0, 100), (5, 3))
    goal_missing = metrics((100, None), (6, 0))
    data_missing = metrics((None, 100), (None, 3))
    personal = {"scope": "person", "metrics": on_goal}
    team = {"scope": "team", "people": [{"metrics": short}], "children": [personal]}
    root = {"scope": "company", "people": [{"metrics": cell} for cell in
                                           (on_goal, short, goal_missing, data_missing)], "children": [team]}
    report_board.add_board_summaries(root)
    half = {"achieved": 1, "total": 2, "percentage": 50.0}
    none = {"achieved": 0, "total": 1, "percentage": 0.0}
    all_met = {"achieved": 1, "total": 1, "percentage": 100.0}
    empty = {"achieved": 0, "total": 0, "percentage": None}
    assert root["attainment"] == {"gmv": half, "new_sign": half}
    assert team["attainment"] == {"gmv": none, "new_sign": all_met}
    assert personal["attainment"] == {"gmv": all_met, "new_sign": none}
    legacy_team = {"scope": "team", "metrics": on_goal}
    report_board.add_board_summaries(legacy_team)
    assert legacy_team["attainment"] == {"gmv": empty, "new_sign": empty}
    rounded = {"scope": "company", "people": [{"metrics": on_goal}] + [{"metrics": short}] * 15}
    report_board.add_board_summaries(rounded)
    assert rounded["attainment"]["gmv"]["percentage"] == 6.3


def test_highlight_requires_a_positive_met_target_and_follows_priority():
    root = {"scope": "company", "metrics": {
        "gmv": {"achieved": 100, "target": 101},
        "new_sign": {"achieved": 0, "target": 0},
        "repeat_amount": {"achieved": 123.31, "target": 120.1},
        "repeat_customers": {"achieved": 15, "target": 12},
    }}
    report_board.add_board_summaries(root)
    # Repeat amount is not one of the board's three metrics, so it never becomes the highlight.
    assert root["highlight"]["metric"] == "repeat_customers"
    assert root["highlight"]["gap"] == 3
    root["metrics"]["gmv"]["target"] = 100
    report_board.add_board_summaries(root)
    assert root["highlight"] == {"metric": "gmv", "achieved": 100, "target": 100, "rate": 1.0, "gap": 0.0}
    root["metrics"] = {"gmv": {"achieved": 0, "target": 1}}
    report_board.add_board_summaries(root)
    assert root["highlight"] is None


def test_generated_board_survives_monthly_snapshot_refresh(perf, monkeypatch):
    s = perf
    s.db.add(PerfGoal(period_id=s.period.id, user_id=s.users[1].id, metric="gmv",
                      granularity="month", quarter=1, month=1, target_value=1000,
                      updated_by=s.users[0].id))
    s.db.commit()
    snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 1, 20))
    snap = snapshots.get_month_snapshot(s.db, 2026, 1, "company", "company")
    report = make_report(s)
    monkeypatch.setattr(report_ai, "generate_content", lambda *args: ("frozen", {"summary": "ok"}))
    jobs._generate(s.db, report, deepcopy(snap.payload), "test")
    first = report_board.board_for_report(s.db, report)
    root = first["root"]
    assert root["as_of"] == "2026-01-20"
    assert root["metrics"]["gmv"]["achieved"] == 1800
    assert root["attainment"]["gmv"] == {"achieved": 1, "total": 1, "percentage": 100.0}
    assert "attainment" not in report.content_json["board"]["root"]
    assert len(root["children"]) == 2
    members = [p for t in root["children"] for p in t["children"]]
    assert {p["scope_id"] for p in members} == {str(u.id) for u in s.users[1:4]}
    for node in [root, *root["children"], *members]:
        for metric, rows in node["metric_details"].items():
            assert sum(r["achieved"] for r in rows) == node["metrics"][metric]["achieved"]
    snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 2, 1))
    jobs._generate(s.db, report, {"different": "payload"}, "test")
    assert report_board.board_for_report(s.db, report) == first
    assert "customer_name" not in str(first) and "order_id" not in str(first)


def test_failed_generation_retries_original_frozen_data(perf, monkeypatch):
    s = perf
    snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 1, 20))
    payload = snapshots.get_month_snapshot(s.db, 2026, 1, "person", str(s.users[2].id)).payload
    report = make_report(s, "person", s.users[2].id)
    def fail(*args):
        raise ValueError("isolated")
    monkeypatch.setattr(report_ai, "generate_content", fail)
    jobs._generate(s.db, report, payload, "test")
    seen = []
    monkeypatch.setattr(report_ai, "generate_content", lambda db, p, preset: (seen.append(p) or "ok", {}))
    jobs._generate(s.db, report, {**payload, "as_of": "2026-01-31"}, "test")
    assert seen[0]["as_of"] == "2026-01-20"
    assert report.content_json["board"]["root"]["as_of"] == "2026-01-20"


def test_board_owner_without_menu_permission_and_no_other_captain_access(perf):
    s = perf
    report = make_report(s, "leader", s.users[2].id)
    report.department_id = 101
    s.db.commit()
    become(s, 2, permissions=())
    response = s.client.get(f"{s.url}/reports/{report.id}/board")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    become(s, 1)
    assert s.client.get(f"{s.url}/reports/{report.id}/board").status_code == 403
    become(s, 0, roles=("supervisor",))
    assert s.client.get(f"{s.url}/reports/{report.id}/board").status_code == 200
    become(s, 0, permissions=(), roles=("supervisor",))
    assert s.client.get(f"{s.url}/reports/{report.id}/board").status_code == 403


def test_historical_text_uses_original_values_never_current_snapshot(perf):
    s = perf
    snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 1, 20))
    snap = snapshots.get_month_snapshot(s.db, 2026, 1, "company", "company")
    report = make_report(s)
    report.snapshot_id = snap.id
    report.content_md = report_ai.render_report_markdown(snap.payload,
        dict(summary="commentary 99999", highlights=[], risks=[], suggestions=[]))
    s.db.commit()
    assert report_board.board_for_report(s.db, report)["source"] == "matched_snapshot"
    snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 2, 1))
    result = report_board.board_for_report(s.db, report)
    assert result["source"] == "frozen_text"
    assert result["root"]["metrics"]["gmv"]["achieved"] == 1800
    assert result["root"]["metric_details"] == {}
    assert result["root"]["attainment"]["gmv"]["total"] == 0
    report.content_md = "old unknown report without verifiable numbers"
    assert report_board.board_for_report(s.db, report)["source"] == "unavailable"


def test_existing_detail_strips_internal_frozen_generation_fields(perf):
    s = perf
    report = make_report(s, "leader", s.users[2].id)
    report.department_id = 101
    report.content_json = {"summary": "public", "board": {"root": "private"},
                           "generation_payload": {"source": "internal"}}
    s.db.commit()
    become(s, 1)
    response = s.client.get(f"{s.url}/reports/{report.id}")
    assert response.status_code == 200
    assert response.json()["data"]["content_json"] == {"summary": "public"}
    assert s.client.get(f"{s.url}/reports/{report.id}/board").status_code == 403


def test_team_person_node_uses_department_contribution_not_person_snapshot(perf):
    s = perf
    snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 1, 20))
    team = snapshots.get_month_snapshot(s.db, 2026, 1, "team", "101")
    person = snapshots.get_month_snapshot(s.db, 2026, 1, "person", str(s.users[1].id))
    changed = deepcopy(person.payload)
    changed["metrics"]["gmv"]["achieved"] = 99999
    person.payload = changed
    s.db.commit()
    node = report_board.freeze_board(s.db, team.payload)["root"]
    child = next(p for p in node["children"] if p["scope_id"] == str(s.users[1].id))
    assert child["metrics"]["gmv"]["achieved"] == 1000
    assert sum(row["achieved"] for row in child["metric_details"]["gmv"]) == 1000
    annual = snapshots.build_payload(s.db, s.period, "company", "company", date(2026, 1, 20))
    assert "metric_details" not in annual and "person_metric_details" not in annual


def test_image_uses_same_board_and_object_permission(perf, monkeypatch):
    import sys
    from types import ModuleType
    report_image = ModuleType("app.perf_goal.report_image")
    report_image.render_image = None
    monkeypatch.setitem(sys.modules, "app.perf_goal.report_image", report_image)
    s = perf
    report = make_report(s, "person", s.users[2].id)
    seen = []
    monkeypatch.setattr(report_image, "render_image", lambda board, text: (seen.append(board) or b"PNG"))
    become(s, 1)
    assert s.client.get(f"{s.url}/reports/{report.id}/board/image").status_code == 403
    assert seen == []
    become(s, 2, permissions=())
    response = s.client.get(f"{s.url}/reports/{report.id}/board/image")
    assert response.status_code == 200 and response.content == b"PNG"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, no-store"
    assert seen[0] == report_board.board_for_report(s.db, report)
    def fail(*args):
        raise RuntimeError("isolated private error")
    monkeypatch.setattr(report_image, "render_image", fail)
    response = s.client.get(f"{s.url}/reports/{report.id}/board/image")
    assert response.status_code == 503 and "查看战报详情" in response.json()["detail"]
    assert "isolated" not in response.text
