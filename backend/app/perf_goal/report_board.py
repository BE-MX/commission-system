"""Immutable report data and privacy-safe daily contributions, never live drill-downs."""
from copy import deepcopy
from decimal import Decimal
from math import isfinite
import re

from app.perf_goal.models import METRICS, PerfSnapshot
from app.perf_goal import report_ai
from app.perf_goal.report_progress import NAMES, TRACKED


def daily_metric_details(facts: list[dict]) -> dict:
    """Count each owner's customer once in the period, on its first qualifying day."""
    days, seen = {}, {"new_sign": set(), "repeat_customers": set()}
    for fact in sorted(facts, key=lambda item: item["day"]):
        day = fact["day"].isoformat()
        cells = days.setdefault(day, {metric: Decimal(0) for metric in METRICS})
        cells["gmv"] += fact["amount"]
        if fact["role"] == "repeat":
            cells["repeat_amount"] += fact["amount"]
        if fact.get("source_type") == "sales_return":
            continue
        metric = {"new_sign": "new_sign", "repeat": "repeat_customers"}.get(fact["role"])
        if metric:
            key = (fact["owner"], fact["company_id"])
            if key not in seen[metric]:
                seen[metric].add(key)
                cells[metric] += 1
    return {metric: [{"date": day, "achieved": float(cells[metric])}
                     for day, cells in sorted(days.items())] for metric in METRICS}


def _node(payload: dict) -> dict:
    fields = ("goal_period_id", "period_type", "year", "quarter", "month", "start", "end",
              "as_of", "is_full_month", "period_label", "scope", "scope_id", "scope_name",
              "time_progress", "elapsed_workdays", "remaining_workdays", "metrics", "teams",
              "people", "historical_return_note", "frozen_at", "metric_details", "self_metrics",
              "progress")
    node = {key: deepcopy(payload[key]) for key in fields if key in payload}
    for metric, cell in node.get("metrics", {}).items():
        cell.setdefault("unit", "个" if metric in report_ai.COUNT_METRICS else "USD")
    node.setdefault("metric_details", {})
    node["children"] = []
    return node


def _person_node(parent: dict, person: dict) -> dict:
    node = _node({**parent, "scope": "person", "scope_id": str(person["user_id"]),
                  "scope_name": person["name"], "metrics": person["metrics"],
                  "teams": [], "people": [], "progress": person.get("progress"),
                  "metric_details": parent.get("person_metric_details", {}).get(str(person["user_id"]), {})})
    if node.get("progress") is None:
        node.pop("progress", None)
    node.pop("self_metrics", None)
    return node


def _historical_children(node: dict) -> dict:
    if node.get("scope") == "team":
        node["children"] = [_person_node(node, person) for person in node.get("people", [])]
    elif node.get("scope") == "company":
        # The company snapshot's person totals are company-wide, not department
        # contributions. Keep them at company level to avoid cross-team leakage.
        for team in node.get("teams", []):
            node["children"].append(_node({**node, "scope": "team",
                "scope_id": str(team["department_id"]), "scope_name": team["team_name"],
                "metrics": team["metrics"], "teams": [], "people": [], "metric_details": {}}))
        node["children"] += [_person_node(node, person) for person in node.get("people", [])]
    return node


def freeze_board(db, payload: dict) -> dict:
    """Copy the matching monthly tree while this report's snapshot set is still current."""
    from app.perf_goal.snapshots import get_month_snapshot

    def child(scope, scope_id):
        snap = get_month_snapshot(db, payload["year"], payload["month"], scope, str(scope_id))
        if snap is None:
            return None
        data = snap.payload or {}
        if any(data.get(key) != payload.get(key) for key in ("start", "end", "as_of", "goal_period_id")):
            return None
        return build(data)

    def build(data):
        node = _node(data)
        if data["scope"] == "company":
            node["children"] = [item for team in data.get("teams", [])
                                if (item := child("team", team["department_id"])) is not None]
            # Listed people outside a team still have a personal report node.
            nested = {person["scope_id"] for team in node["children"] for person in team["children"]}
            node["children"] += [item for person in data.get("people", [])
                                 if str(person["user_id"]) not in nested
                                 and (item := child("person", person["user_id"])) is not None]
        elif data["scope"] == "team":
            node["children"] = [_person_node(data, person) for person in data.get("people", [])]
        return node

    return {"schema_version": 1, "root": build(payload)}


def _historical_payload(report, snapshot):
    """An overwritten monthly row cannot prove historical facts, even with the same cutoff."""
    from app.perf_goal.snapshots import report_period_for_slot
    if snapshot is None or not snapshot.created_at or not report.created_at:
        return None
    if snapshot.created_at > report.created_at:
        return None
    data = deepcopy(snapshot.payload or {})
    info = report_period_for_slot(report.slot)
    scope = "team" if report.scope == "leader" else report.scope
    scope_id = "company" if scope == "company" else str(report.department_id if scope == "team" else report.user_id)
    if (snapshot.period_type != "month" or snapshot.year != info["year"]
            or snapshot.month != info["month"] or snapshot.as_of != info["as_of"]
            or snapshot.scope != scope or str(snapshot.scope_id) != scope_id):
        return None
    if data.get("scope") != scope or str(data.get("scope_id")) != scope_id or data.get("period_type") != "month":
        return None
    if any(data.get(key) != info[key].isoformat() for key in ("start", "end", "as_of")):
        return None
    data["report_scope"] = report.scope
    if report.scope == "leader":
        person = next((row for row in data.get("people", []) if row.get("user_id") == report.user_id), None)
        data["team_name"] = data.get("scope_name", "")
        data["self_listed"] = person is not None
        data["self_metrics"] = person["metrics"] if person else {}
        if person:
            data["scope_name"] += "·" + person["name"]
    rendered = report_ai.render_report_markdown(data, {"summary": "", "highlights": [], "risks": [], "suggestions": []})
    # Compare the entire deterministic portion (period, targets, totals, roster), not AI prose.
    prefix = rendered.split("AI 评估与建议")[0].rsplit("####", 1)[0]
    if not (report.content_md or "").startswith(prefix):
        return None
    return _historical_children(_node(data))


def _text_node(report):
    """Only parse the deterministic metric section; never guess numbers from AI commentary."""
    from app.perf_goal.snapshots import report_period_for_slot
    text = report.content_md or ""
    info = report_period_for_slot(report.slot)
    if info["is_full_month"]:
        period_pattern = re.escape(f"> 统计周期：{info['period_label']}（全月汇总）")
    else:
        cutoff = info["as_of"]
        period_pattern = re.escape(f"> 统计周期：{info['period_label']}（截至{cutoff.month}月{cutoff.day}日，时间进度 ") + r"[\d.]+%）"
    if not re.search(r"^" + period_pattern + r"$", text, re.MULTILINE):
        return None
    sections = re.split(r"^#### ", text, flags=re.MULTILINE)
    candidates = [section for section in sections[1:] if "AI 评估" not in section.splitlines()[0]]
    if report.scope == "leader":
        candidates = [section for section in candidates if "整体完成情况" in section.splitlines()[0]]
    elif report.scope == "company":
        candidates = [section for section in candidates if "公司整体" in section.splitlines()[0]]
    else:
        candidates = [section for section in candidates if "目标完成情况" in section.splitlines()[0]]
    if len(candidates) != 1:
        return None
    metrics = {}
    for metric, name in report_ai.METRIC_NAMES.items():
        pattern = rf"^- \*\*{re.escape(name)}\*\*：已完成 \*\*([\d,.-]+)(?:美元|个)\*\*(.*)$"
        match = re.search(pattern, candidates[0], re.MULTILINE)
        if not match:
            return None
        achieved = float(match[1].replace(",", ""))
        target_match = re.search(r"/ 目标 ([\d,.-]+)(?:美元|个)", match[2])
        target = float(target_match[1].replace(",", "")) if target_match else None
        rate_match = re.search(r"完成 \*\*([\d.-]+)%\*\*", match[2])
        metrics[metric] = {"achieved": achieved, "target": target,
                           "rate": float(rate_match[1]) / 100 if rate_match else None,
                           "unit": "个" if metric in report_ai.COUNT_METRICS else "USD"}
    scope = "team" if report.scope == "leader" else report.scope
    return {"scope": scope, "scope_id": str(report.department_id if scope == "team" else report.user_id)
            if scope != "company" else "company", "scope_name": "历史战报",
            "period_label": info["period_label"], "start": info["start"].isoformat(),
            "end": info["end"].isoformat(), "as_of": info["as_of"].isoformat(),
            "metrics": metrics, "children": [], "metric_details": {}, "teams": [], "people": []}


def _finite_number(value) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _highlight(metrics: dict) -> dict | None:
    for metric in ("gmv", "new_sign", "repeat_customers"):  # repeat amount is no longer on the board
        cell = metrics.get(metric) or {}
        achieved, target = cell.get("achieved"), cell.get("target")
        if not (_finite_number(achieved) and _finite_number(target) and achieved >= target > 0):
            continue
        return {"metric": metric, "achieved": achieved, "target": target,
                "rate": achieved / target, "gap": float(Decimal(str(achieved)) - Decimal(str(target)))}
    return None


def _streaks(progress: dict | None) -> list[dict]:
    metrics = (progress or {}).get("metrics") or {}
    return [{"metric": metric, "streak": metrics[metric]["miss_streak"],
             "text": f"{NAMES[metric]}连续 {metrics[metric]['miss_streak']} 个月没完成目标"}
            for metric in TRACKED if (metrics.get(metric) or {}).get("miss_streak", 0) >= 2]


def _follow_ups(node: dict) -> list[dict]:
    """Teams and people in this report's own scope that have missed a target two months running."""
    rows = []
    if node.get("scope") == "company":
        for child in node.get("children") or []:
            if child.get("scope") == "team" and (items := _streaks(child.get("progress"))):
                rows.append({"kind": "team", "name": child.get("scope_name"), "team": "", "items": items})
    for person in node.get("people") or []:
        if items := _streaks(person.get("progress")):
            rows.append({"kind": "person", "name": person.get("name"),
                         "team": person.get("team_name") or "", "items": items})
    rows.sort(key=lambda row: (row["kind"] != "team", -max(item["streak"] for item in row["items"])))
    return rows


def add_board_summaries(node: dict) -> None:
    """Summarize only the people and metric values from the report's own scope."""
    people = [node] if node.get("scope") == "person" else node.get("people") or []
    attainment = {}
    for metric in ("gmv", "new_sign"):
        total = achieved = 0
        for person in people:
            cell = (person.get("metrics") or {}).get(metric) or {}
            value, target = cell.get("achieved"), cell.get("target")
            if not (_finite_number(value) and _finite_number(target)):
                continue
            if target > 0:
                total += 1
                achieved += value >= target
        # Round half up to one decimal place for the label in both output formats.
        percentage = (achieved * 2000 + total) // (2 * total) / 10 if total else None
        attainment[metric] = {"achieved": achieved, "total": total, "percentage": percentage}
    node["attainment"] = attainment
    node["highlight"] = _highlight(node.get("metrics") or {})
    if node.get("scope") in ("team", "company"):
        node["follow_ups"] = _follow_ups(node)
    for child in node.get("children") or []:
        add_board_summaries(child)


def board_for_report(db, report) -> dict:
    """Caller must authorize this report; delivery uses the same frozen representation."""
    frozen = (report.content_json or {}).get("board") or {}
    root = deepcopy(frozen.get("root")) if frozen.get("schema_version") == 1 else None
    source, notice = "frozen_report", ""
    if root is None:
        snapshot = db.get(PerfSnapshot, report.snapshot_id) if report.snapshot_id else None
        root = _historical_payload(report, snapshot)
        source = "matched_snapshot"
        notice = "历史快照已与原战报核对；未保存的下钻明细不补取当前数据。"
    if root is None:
        root = _text_node(report)
        source = "frozen_text" if root is not None else "unavailable"
        notice = "数据取自原战报正文，缺少人员明细时仅显示汇总。" if root else "该历史战报未保存可核对的明细，请查看原战报正文。"
    if root is not None:
        add_board_summaries(root)
    content = report.content_json or {}
    advice = {key: content[key] for key in ("summary", "risks", "suggestions")
              if isinstance(content.get(key), (str, list)) and content[key]}
    return {"report_id": report.id, "slot": report.slot.isoformat(), "source": source,
            "notice": notice, "root": root, "advice": advice, "schema_version": 1}
