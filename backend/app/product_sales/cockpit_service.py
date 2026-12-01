"""产品风向标 2.0：多维挖掘与结论驾驶舱服务。

复杂留给系统，输出带色标与行动建议的总结结论：
- 选品风向（BCG 四象限：主力热销 / 爆发新星 / 我的机会款 / 降温提醒 + 轻量现货灯）
- 国家与大区趋势（地域偏好指数 Regional Lift + 个人对照）
- 渠道风向（阿里/TM vs 自主开发 vs 其他渠道 + 亲和度差异）
- 宏观结构与库存备货决策（ABC-XYZ 矩阵、可售天数 DOS、估算周转率、急备/高周转/滞销三类行动清单）
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date
from decimal import Decimal
from statistics import mean, pstdev

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.product_sales import inventory_snapshot, metrics, radar_service
from app.product_sales.radar_service import (
    DIMENSIONS,
    DIMENSION_ORDER,
    GRADE_LABELS,
    GRADES,
    MIN_COUNTRY_CUSTOMERS,
    ShareScope,
    TREND_MONTHS,
)

COCKPIT_DIM_PRESETS = {
    "sku": DIMENSION_ORDER,
    "color": ("color",),
    "size": ("size",),
    "spec": ("spec",),
}
PRIMARY_REGIONS = ("北美洲", "欧洲", "大洋洲", "亚洲", "非洲", "南美洲")
_MAX_QUADRANT_ITEMS = 8
_MAX_STOCK_ITEMS = 12


def _validate_cockpit_grade(grade: str) -> str:
    if grade == "ALL":
        return "ALL"
    return radar_service.validate_grade(grade)


def _validate_dim_preset(dim: str) -> tuple[str, tuple[str, ...]]:
    if dim not in COCKPIT_DIM_PRESETS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "视角只支持 sku / color / size / spec")
    return dim, COCKPIT_DIM_PRESETS[dim]


def _in(line: dict, window: tuple[date, date]) -> bool:
    return window[0] <= line["account_date"] <= window[1]


def _growth(cur: float, prev: float) -> float | None:
    if prev <= 0:
        return None
    return round((cur - prev) / prev, 4)


def _grade_match(line: dict, grade: str) -> bool:
    if grade == "ALL":
        return bool(line.get("grade"))
    return line.get("grade") == grade


def _inv_index_for_dims(inv_rows: list[dict], grade: str, dims: tuple[str, ...]) -> dict[str, dict]:
    """按当前维度键聚合库存，供选品卡片挂轻量现货状态灯（不泄露具体件数给无库存权限用户）。"""
    buckets: dict[str, dict] = defaultdict(lambda: {
        "enable_count": 0.0, "in_transit_qty": 0.0, "lead_time_days": 30, "safety_stock": 0, "matched": False,
    })
    for row in inv_rows:
        if grade == "ALL":
            if not row.get("grade"):
                continue
        elif row.get("grade") != grade:
            continue
        vals = [row.get(dim) or "" for dim in dims]
        if not all(vals) or any(v == metrics.UNKNOWN_LABEL for v in vals):
            continue
        key = " · ".join(vals)
        b = buckets[key]
        b["enable_count"] += row["enable_count"]
        b["in_transit_qty"] += row["in_transit_qty"]
        b["safety_stock"] += row["safety_stock"]
        b["lead_time_days"] = max(b["lead_time_days"], row["lead_time_days"])
        b["matched"] = True
    return buckets


def _stock_light(inv: dict | None, sales_qty: float, window_days: int) -> str:
    if not inv or not inv.get("matched"):
        return "unknown"
    enable = inv["enable_count"]
    effective = enable + inv["in_transit_qty"]
    daily = sales_qty / max(1, window_days)
    lead = max(1, inv.get("lead_time_days", 30))
    if enable <= 0:
        return "shortage"
    if daily > 0:
        dos = effective / daily
        if dos < lead * 0.7:
            return "shortage"
        if dos < lead * 1.25:
            return "tight"
    elif inv["safety_stock"] > 0 and enable < inv["safety_stock"]:
        return "tight"
    return "ok"


def _build_selection_quadrants(
    rows: list[dict], inv_by_key: dict[str, dict], window_days: int,
    has_share: bool, only_mine: bool, comparable: bool,
) -> dict:
    """BCG 动销四象限：主力热销 / 爆发新星 / 我的机会款 / 降温提醒。"""
    enriched = []
    for row in rows:
        light = _stock_light(inv_by_key.get(row["key"]), row["quantity"], window_days)
        enriched.append({**row, "stock_light": light})

    stars = [r for r in enriched if r["kg"] > 0][:_MAX_QUADRANT_ITEMS]

    rising = sorted(
        (
            r for r in enriched
            if r["kg"] >= 0.5 and (
                (r["prev_kg"] <= 0)
                or (r["growth"] is not None and r["growth"] >= 0.35 and r["delta_kg"] > 0)
            )
        ),
        key=lambda r: (-r["delta_kg"], -r["kg"], r["key"]),
    )[:_MAX_QUADRANT_ITEMS]

    cooling = sorted(
        (
            r for r in enriched
            if r["prev_kg"] >= 1.0 and r["delta_kg"] < 0 and (
                r["kg"] == 0 or (r["growth"] is not None and r["growth"] <= -0.2)
            )
        ),
        key=lambda r: (r["delta_kg"], -r["prev_kg"], r["key"]),
    )[:_MAX_QUADRANT_ITEMS]

    opportunities = []
    if has_share and not only_mine:
        opportunities = sorted(
            (r for r in enriched if r["kg"] >= 0.5 and (r["my_kg"] == 0 or (r["my_share"] is not None and r["my_share"] < 0.03))),
            key=lambda r: (-r["kg"], -r["delta_kg"], r["key"]),
        )[:_MAX_QUADRANT_ITEMS]

    return {
        "comparable": comparable,
        "stars": stars,
        "rising": rising,
        "opportunities": opportunities,
        "cooling": cooling,
        "rows": enriched,
    }


def _build_macro(lines: list[dict], end: date, current: tuple, previous: tuple, grade: str) -> dict:
    """大盘结构迁移（B1 / B3 / 50%幅度 占比与近 12 个月堆叠走势）+ 头部集中度（Top-3）。"""
    grade_lines = [line for line in lines if line.get("grade")]
    cur_total = sum((float(l["kg"]) for l in grade_lines if l["kg"] is not None and _in(l, current)), 0.0)
    prev_total = sum((float(l["kg"]) for l in grade_lines if l["kg"] is not None and _in(l, previous)), 0.0)

    grade_mix = []
    for code, label, _prefix in GRADES:
        cur_kg = sum((float(l["kg"]) for l in grade_lines if l["grade"] == code and l["kg"] is not None and _in(l, current)), 0.0)
        prev_kg = sum((float(l["kg"]) for l in grade_lines if l["grade"] == code and l["kg"] is not None and _in(l, previous)), 0.0)
        cur_share = round(cur_kg / cur_total, 4) if cur_total > 0 else 0.0
        prev_share = round(prev_kg / prev_total, 4) if prev_total > 0 else 0.0
        grade_mix.append({
            "grade": code,
            "label": label,
            "kg": round(cur_kg, 1),
            "prev_kg": round(prev_kg, 1),
            "share": cur_share,
            "prev_share": prev_share,
            "share_change_pp": round((cur_share - prev_share) * 100, 1),
            "growth": _growth(cur_kg, prev_kg),
        })

    # 近 12 个月按大类堆叠走势
    starts = radar_service._month_starts(end, TREND_MONTHS)
    month_keys = [s.strftime("%Y-%m") for s in starts]
    month_set = set(month_keys)
    stacked = {m: {"B1": 0.0, "B3": 0.0, "50": 0.0} for m in month_keys}
    month_lines = [l for l in lines if l["account_date"].strftime("%Y-%m") in month_set]
    for line in month_lines:
        g = line.get("grade")
        if g in ("B1", "B3", "50") and line["kg"] is not None:
            stacked[line["account_date"].strftime("%Y-%m")][g] += float(line["kg"])
    coverage = {
        row["month"]: row
        for row in metrics.monthly_coverage([l for l in month_lines if radar_service._credibility_population(l)])
    }
    current_month = end.strftime("%Y-%m")
    monthly_stacked = []
    for m in month_keys:
        vals = stacked[m]
        total = vals["B1"] + vals["B3"] + vals["50"]
        monthly_stacked.append({
            "month": m,
            "total_kg": round(total, 1),
            "B1": round(vals["B1"], 1),
            "B3": round(vals["B3"], 1),
            "50": round(vals["50"], 1),
            "credible": bool(coverage.get(m, {}).get("credible")),
            "partial": m == current_month,
            "days_covered": end.day if m == current_month else None,
        })

    # 当前选中大类（或全盘）的头部集中度（帕累托 Top 3）
    scoped_cur = [l for l in lines if _grade_match(l, grade) and _in(l, current)]
    concentration = []
    for dim in ("color", "size", "spec"):
        buckets: dict[str, float] = defaultdict(float)
        for l in scoped_cur:
            vals = radar_service.group_values(l, (dim,))
            if vals is not None:
                buckets[vals[0]] += float(l["kg"])
        total = sum(buckets.values())
        ranked = sorted(buckets.items(), key=lambda x: (-x[1], x[0]))
        top3 = ranked[:3]
        top3_kg = sum(v for _, v in top3)
        concentration.append({
            "dim": dim,
            "label": DIMENSIONS[dim],
            "total_groups": len(buckets),
            "top3_share": round(top3_kg / total, 4) if total > 0 else 0.0,
            "top3": [{"name": k, "kg": round(v, 1), "share": round(v / total, 4) if total > 0 else 0.0} for k, v in top3],
        })

    return {
        "grade_mix": grade_mix,
        "monthly_stacked": monthly_stacked,
        "concentration": concentration,
    }


def _compute_lifts(
    segment_lines: list[dict], global_shares: dict[str, dict[str, float]],
    min_kg: float = 0.8, min_lift: float = 1.2, limit: int = 3,
) -> list[dict]:
    """计算某细分市场（大区/国家/渠道）相对全公司均值的偏好倍数（Lift）。"""
    candidates = []
    for dim in ("color", "spec", "size"):
        counts: dict[str, float] = defaultdict(float)
        for line in segment_lines:
            vals = radar_service.group_values(line, (dim,))
            if vals is not None:
                counts[vals[0]] += float(line["kg"])
        seg_total = sum(counts.values())
        if seg_total <= 0:
            continue
        g_map = global_shares.get(dim, {})
        for name, seg_kg in counts.items():
            seg_share = seg_kg / seg_total
            g_share = g_map.get(name, 0.0)
            if seg_kg < min_kg or seg_share < 0.04 or g_share < 0.01:
                continue
            lift = seg_share / g_share
            if lift >= min_lift:
                candidates.append({
                    "dim": dim,
                    "dim_label": DIMENSIONS[dim],
                    "name": name,
                    "kg": round(seg_kg, 1),
                    "share": round(seg_share, 4),
                    "lift": round(lift, 2),
                })
    candidates.sort(key=lambda x: (-x["lift"], -x["kg"], x["name"]))
    return candidates[:limit]


def _global_attr_shares(lines: list[dict]) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for dim in ("color", "spec", "size"):
        counts: dict[str, float] = defaultdict(float)
        for line in lines:
            vals = radar_service.group_values(line, (dim,))
            if vals is not None:
                counts[vals[0]] += float(line["kg"])
        total = sum(counts.values())
        result[dim] = {k: v / total for k, v in counts.items()} if total > 0 else {}
    return result


def _top_attr(lines: list[dict], dim: str, limit: int = 3) -> list[dict]:
    counts: dict[str, float] = defaultdict(float)
    for line in lines:
        vals = radar_service.group_values(line, (dim,))
        if vals is not None:
            counts[vals[0]] += float(line["kg"])
    total = sum(counts.values())
    ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:limit]
    return [{"name": k, "kg": round(v, 1), "share": round(v / total, 4) if total > 0 else 0.0} for k, v in ranked]


def _build_regional(
    scoped_lines: list[dict], current: tuple, previous: tuple,
    share: ShareScope, only_mine: bool,
) -> dict:
    """大区与核心国家趋势 + 偏好指数 Lift + 个人对照（保留 ≥3 家客户隐私脱敏）。"""
    cur_lines = [l for l in scoped_lines if _in(l, current) and l["kg"] is not None]
    prev_lines = [l for l in scoped_lines if _in(l, previous) and l["kg"] is not None]
    total_cur_kg = sum(float(l["kg"]) for l in cur_lines)
    total_my_kg = sum(float(l["kg"]) for l in cur_lines if share.matches(l)) if share.mode != "none" else 0.0
    global_shares = _global_attr_shares(cur_lines)

    # 大区聚合
    reg_cur: dict[str, list[dict]] = defaultdict(list)
    reg_prev_kg: dict[str, float] = defaultdict(float)
    for l in cur_lines:
        reg_cur[l.get("region") or "其他"].append(l)
    for l in prev_lines:
        reg_prev_kg[l.get("region") or "其他"] += float(l["kg"])

    regions = []
    for reg, rlines in reg_cur.items():
        kg = sum(float(l["kg"]) for l in rlines)
        if kg <= 0:
            continue
        prev_kg = reg_prev_kg.get(reg, 0.0)
        my_kg = sum(float(l["kg"]) for l in rlines if share.matches(l)) if share.mode != "none" else None
        regions.append({
            "region": reg,
            "kg": round(kg, 1),
            "prev_kg": round(prev_kg, 1),
            "share": round(kg / total_cur_kg, 4) if total_cur_kg > 0 else 0.0,
            "growth": _growth(kg, prev_kg),
            "my_kg": round(my_kg, 1) if my_kg is not None else None,
            "my_share_of_mine": round(my_kg / total_my_kg, 4) if (my_kg is not None and total_my_kg > 0) else None,
            "my_share_of_region": round(my_kg / kg, 4) if (my_kg is not None and kg > 0) else None,
            "top_colors": _top_attr(rlines, "color", 3),
            "top_specs": _top_attr(rlines, "spec", 2),
            "lifts": _compute_lifts(rlines, global_shares, min_kg=max(0.8, kg * 0.03), min_lift=1.2, limit=3),
        })
    regions.sort(key=lambda r: (-r["kg"], r["region"]))

    # 国家明细（公司口径保留 ≥3 家客户防反推规则；纯看自己时为本人客户无需脱敏）
    c_cur: dict[str, list[dict]] = defaultdict(list)
    c_prev_kg: dict[str, float] = defaultdict(float)
    c_customers: dict[str, set[str]] = defaultdict(set)
    for l in cur_lines:
        c = l.get("country") or metrics.UNKNOWN_LABEL
        c_cur[c].append(l)
        if l.get("company_id"):
            c_customers[c].add(l["company_id"])
    for l in prev_lines:
        c_prev_kg[l.get("country") or metrics.UNKNOWN_LABEL] += float(l["kg"])

    countries = []
    for country, clines in c_cur.items():
        if country == metrics.UNKNOWN_LABEL:
            continue
        if not only_mine and len(c_customers[country]) < MIN_COUNTRY_CUSTOMERS:
            continue
        kg = sum(float(l["kg"]) for l in clines)
        prev_kg = c_prev_kg.get(country, 0.0)
        my_kg = sum(float(l["kg"]) for l in clines if share.matches(l)) if share.mode != "none" else None
        lifts = _compute_lifts(clines, global_shares, min_kg=max(0.5, kg * 0.04), min_lift=1.25, limit=2)
        top_colors = _top_attr(clines, "color", 2)
        top_specs = _top_attr(clines, "spec", 2)
        countries.append({
            "country": country,
            "region": metrics.country_region(country),
            "kg": round(kg, 1),
            "prev_kg": round(prev_kg, 1),
            "share": round(kg / total_cur_kg, 4) if total_cur_kg > 0 else 0.0,
            "growth": _growth(kg, prev_kg),
            "my_kg": round(my_kg, 1) if my_kg is not None else None,
            "my_share_of_mine": round(my_kg / total_my_kg, 4) if (my_kg is not None and total_my_kg > 0) else None,
            "top_color": top_colors[0]["name"] if top_colors else None,
            "top_spec": top_specs[0]["name"] if top_specs else None,
            "lift": lifts[0] if lifts else None,
        })
    countries.sort(key=lambda c: (-c["kg"], c["country"]))
    return {"regions": regions, "countries": countries[:10]}


def _build_channels(scoped_lines: list[dict], current: tuple, previous: tuple, share: ShareScope) -> dict:
    """渠道风向：阿里/TM vs 自主开发 vs 其他渠道（含增长对比、大类偏好与特色色号/规格）。"""
    cur_lines = [l for l in scoped_lines if _in(l, current) and l["kg"] is not None]
    prev_lines = [l for l in scoped_lines if _in(l, previous) and l["kg"] is not None]
    total_cur_kg = sum(float(l["kg"]) for l in cur_lines)
    total_my_kg = sum(float(l["kg"]) for l in cur_lines if share.matches(l)) if share.mode != "none" else 0.0
    global_shares = _global_attr_shares(cur_lines)

    ch_cur: dict[str, list[dict]] = defaultdict(list)
    ch_prev_kg: dict[str, float] = defaultdict(float)
    for l in cur_lines:
        ch_cur[l.get("channel") or "other"].append(l)
    for l in prev_lines:
        ch_prev_kg[l.get("channel") or "other"] += float(l["kg"])

    groups = []
    for code, label in metrics.CHANNEL_GROUPS:
        clines = ch_cur.get(code, [])
        kg = sum(float(l["kg"]) for l in clines)
        prev_kg = ch_prev_kg.get(code, 0.0)
        my_kg = sum(float(l["kg"]) for l in clines if share.matches(l)) if share.mode != "none" else None
        order_cnt = len({l["order_id"] for l in clines if l.get("order_id")})
        grade_dist = []
        for gcode, glabel, _ in GRADES:
            gkg = sum(float(l["kg"]) for l in clines if l.get("grade") == gcode)
            grade_dist.append({"grade": gcode, "label": glabel, "share": round(gkg / kg, 4) if kg > 0 else 0.0})
        groups.append({
            "code": code,
            "label": label,
            "kg": round(kg, 1),
            "prev_kg": round(prev_kg, 1),
            "share": round(kg / total_cur_kg, 4) if total_cur_kg > 0 else 0.0,
            "growth": _growth(kg, prev_kg),
            "orders": order_cnt,
            "my_kg": round(my_kg, 1) if my_kg is not None else None,
            "my_share_of_mine": round(my_kg / total_my_kg, 4) if (my_kg is not None and total_my_kg > 0) else None,
            "grade_mix": grade_dist,
            "top_colors": _top_attr(clines, "color", 4),
            "top_specs": _top_attr(clines, "spec", 3),
            "lifts": _compute_lifts(clines, global_shares, min_kg=max(0.8, kg * 0.03), min_lift=1.18, limit=3),
        })

    tm = next((g for g in groups if g["code"] == "alibaba_tm"), None)
    sd = next((g for g in groups if g["code"] == "self_dev"), None)
    summary = ""
    if tm and sd and (tm["kg"] > 0 or sd["kg"] > 0):
        tm_s, sd_s = round(tm["share"] * 100), round(sd["share"] * 100)
        if sd["growth"] is not None and tm["growth"] is not None:
            leader = "自主开发" if sd["growth"] > tm["growth"] else "阿里 / TM"
            summary = (
                f"阿里/TM 占 {tm_s}%（{tm['growth']*100:+.0f}%），"
                f"自主开发占 {sd_s}%（{sd['growth']*100:+.0f}%），{leader}增长更快"
            )
        else:
            summary = f"阿里/TM 占 {tm_s}%（{tm['kg']} kg），自主开发占 {sd_s}%（{sd['kg']} kg）"
    return {"groups": groups, "summary": summary}


VALID_ABC_XYZ_CELLS = frozenset(f"{a}{x}" for a in "ABC" for x in "XYZ")
SEGMENT_TYPES = frozenset({"region", "country", "channel"})


def _compute_inventory_records(
    all_lines: list[dict], inv_rows: list[dict], grade: str,
    current: tuple, previous: tuple, end: date, window_days: int,
) -> list[dict]:
    """按 SKU 合并销量与库存快照，统一计算 ABC / XYZ / DOS / 年化周转率。"""
    starts = radar_service._month_starts(end, 7)
    full_months = [s.strftime("%Y-%m") for s in starts[:-1]]  # 去掉当月（partial）
    full_month_set = set(full_months)

    sku_sales: dict[tuple[str, str, str, str], dict] = defaultdict(lambda: {
        "cur_qty": 0.0, "cur_kg": 0.0, "prev_qty": 0.0, "prev_kg": 0.0,
        "monthly": defaultdict(float), "product_ids": set(),
    })
    for l in all_lines:
        if not _grade_match(l, grade):
            continue
        vals = radar_service.group_values(l, DIMENSION_ORDER)
        if vals is None:
            continue
        sku_id = (l["grade"], vals[0], vals[1], vals[2])
        bucket = sku_sales[sku_id]
        if l.get("product_id"):
            bucket["product_ids"].add(l["product_id"])
        if _in(l, current):
            bucket["cur_qty"] += float(l["quantity"])
            bucket["cur_kg"] += float(l["kg"])
        elif _in(l, previous):
            bucket["prev_qty"] += float(l["quantity"])
            bucket["prev_kg"] += float(l["kg"])
        m = l["account_date"].strftime("%Y-%m")
        if m in full_month_set:
            bucket["monthly"][m] += float(l["kg"])

    sku_inv: dict[tuple[str, str, str, str], dict] = defaultdict(lambda: {
        "enable_count": 0.0, "real_count": 0.0, "in_transit_qty": 0.0,
        "safety_stock": 0, "lead_time_days": 30, "has_urgent": False, "product_id": "",
    })
    for row in inv_rows:
        g = row.get("grade")
        if grade == "ALL":
            if not g:
                continue
        elif g != grade:
            continue
        if not row["spec"] or row["color"] == metrics.UNKNOWN_LABEL or row["size"] == metrics.UNKNOWN_LABEL:
            continue
        sku_id = (g, row["spec"], row["color"], row["size"])
        b = sku_inv[sku_id]
        b["enable_count"] += row["enable_count"]
        b["real_count"] += row["real_count"]
        b["in_transit_qty"] += row["in_transit_qty"]
        b["safety_stock"] += row["safety_stock"]
        b["lead_time_days"] = max(b["lead_time_days"], row["lead_time_days"])
        b["has_urgent"] = b["has_urgent"] or row["has_urgent"]
        if not b["product_id"]:
            b["product_id"] = row["product_id"]

    all_keys = set(sku_sales.keys()) | set(sku_inv.keys())
    records = []
    for sku_id in all_keys:
        g, spec, color, size = sku_id
        s = sku_sales.get(sku_id)
        inv = sku_inv.get(sku_id)
        cur_qty = s["cur_qty"] if s else 0.0
        cur_kg = s["cur_kg"] if s else 0.0
        prev_qty = s["prev_qty"] if s else 0.0
        enable = inv["enable_count"] if inv else 0.0
        in_transit = inv["in_transit_qty"] if inv else 0.0
        lead = inv["lead_time_days"] if inv else 30
        safety = inv["safety_stock"] if inv else 0
        if cur_qty <= 0 and enable <= 0 and in_transit <= 0:
            continue

        series = [s["monthly"].get(m, 0.0) for m in full_months] if s else [0.0] * len(full_months)
        avg_m = mean(series) if series else 0.0
        if avg_m <= 0:
            xyz = "Z"
        else:
            cv = pstdev(series) / avg_m
            xyz = "X" if cv < 0.5 else ("Y" if cv <= 1.0 else "Z")

        daily_qty = cur_qty / max(1, window_days)
        effective_stock = enable + in_transit
        dos = round(effective_stock / daily_qty, 1) if daily_qty > 0 else None
        sold_out = cur_qty > 0 and enable <= 0
        period_turnover = round(cur_qty / enable, 2) if (enable > 0 and cur_qty > 0) else None
        annualized_turnover = round(period_turnover * (365.0 / max(1, window_days)), 1) if period_turnover is not None else None
        suggested_qty = max(0, math.ceil(daily_qty * lead * 1.5 - effective_stock)) if daily_qty > 0 else 0

        records.append({
            "grade": g,
            "grade_label": GRADE_LABELS.get(g, g),
            "spec": spec,
            "color": color,
            "size": size,
            "key": f"{spec} · {color} · {size}",
            "values": {"spec": spec, "color": color, "size": size},
            "product_id": (inv["product_id"] if inv and inv["product_id"] else next(iter(s["product_ids"]), "") if s else ""),
            "sales_qty": round(cur_qty, 1),
            "sales_kg": round(cur_kg, 2),
            "prev_sales_qty": round(prev_qty, 1),
            "daily_qty": round(daily_qty, 2),
            "enable_count": round(enable, 1),
            "in_transit_qty": round(in_transit, 1),
            "safety_stock": safety,
            "lead_time_days": lead,
            "has_urgent": bool(inv and inv["has_urgent"]),
            "dos": dos,
            "sold_out": sold_out,
            "annualized_turnover": annualized_turnover,
            "suggested_qty": suggested_qty,
            "xyz": xyz,
            "abc": "C",
        })

    records.sort(key=lambda r: (-r["sales_kg"], -r["sales_qty"], r["key"]))
    total_kg = sum(r["sales_kg"] for r in records)
    cum = 0.0
    for r in records:
        if r["sales_kg"] <= 0 or total_kg <= 0:
            r["abc"] = "C"
            continue
        prev_ratio = cum / total_kg
        cum += r["sales_kg"]
        r["abc"] = "A" if prev_ratio < 0.75 else ("B" if prev_ratio < 0.95 else "C")
    return records


def _build_inventory_analysis(
    all_lines: list[dict], inv_rows: list[dict], grade: str,
    current: tuple, previous: tuple, end: date, window_days: int,
) -> dict:
    """ABC-XYZ 稳定性矩阵 + 可售天数 DOS + 估算周转率 + 三类备货行动清单（仅 stock:read 可见）。"""
    records = _compute_inventory_records(all_lines, inv_rows, grade, current, previous, end, window_days)

    # 3×3 ABC-XYZ 矩阵
    matrix = {f"{a}{x}": {"code": f"{a}{x}", "count": 0, "sales_kg": 0.0, "enable_qty": 0.0} for a in "ABC" for x in "XYZ"}
    for r in records:
        cell = matrix[f"{r['abc']}{r['xyz']}"]
        cell["count"] += 1
        cell["sales_kg"] = round(cell["sales_kg"] + r["sales_kg"], 1)
        cell["enable_qty"] = round(cell["enable_qty"] + r["enable_count"], 1)

    # 三类行动清单
    urgent_restock = sorted(
        (
            r for r in records
            if r["abc"] in ("A", "B") and r["daily_qty"] > 0 and r["dos"] is not None and r["dos"] < r["lead_time_days"]
        ),
        key=lambda r: (0 if r["abc"] == "A" else 1, r["dos"], -r["sales_kg"]),
    )
    high_turnover = sorted(
        (
            r for r in records
            if r["sales_qty"] >= 5 and (
                r["sold_out"] or (r["annualized_turnover"] is not None and r["annualized_turnover"] >= 6.0)
            ) and (r["xyz"] in ("X", "Y") or r["abc"] == "A")
        ),
        key=lambda r: (0 if r["sold_out"] else 1, -(r["annualized_turnover"] or 9999.0), -r["sales_kg"]),
    )
    slow_stop = []
    for r in records:
        if r["enable_count"] < 5:
            continue
        if r["sales_qty"] == 0:
            slow_stop.append({**r, "reason": f"近 {window_days} 天零动销"})
        elif r["dos"] is not None and r["dos"] > 180 and r["sales_qty"] <= r["prev_sales_qty"]:
            slow_stop.append({**r, "reason": f"可售 {int(r['dos'])} 天且销量走弱"})
    slow_stop.sort(key=lambda r: (0 if r["sales_qty"] == 0 else 1, -r["enable_count"], r["key"]))

    dos_samples = [r["dos"] for r in records if r["dos"] is not None and r["sales_qty"] >= 3 and r["dos"] < 999]
    return {
        "authorized": True,
        "kpis": {
            "urgent_count": len(urgent_restock),
            "high_turnover_count": len(high_turnover),
            "slow_count": len(slow_stop),
            "total_enable_qty": round(sum(r["enable_count"] for r in records), 0),
            "total_in_transit_qty": round(sum(r["in_transit_qty"] for r in records), 0),
            "median_dos": round(sorted(dos_samples)[len(dos_samples) // 2], 1) if dos_samples else None,
        },
        "abc_xyz": list(matrix.values()),
        "urgent_restock": urgent_restock[:_MAX_STOCK_ITEMS],
        "high_turnover": high_turnover[:_MAX_STOCK_ITEMS],
        "slow_stop": slow_stop[:_MAX_STOCK_ITEMS],
    }


def _synthesize_headlines(
    grade: str, window_days: int, summary: dict, comparable: bool,
    macro: dict, selection: dict, regional: dict, channels: dict, inventory: dict,
) -> list[dict]:
    """用规则引擎合成 3~4 条首屏红绿灯总结，3 秒看清重点。"""
    items = []
    # 1. 大盘或选中大类增速与结构
    if grade == "ALL" and macro.get("grade_mix"):
        top_g = max(macro["grade_mix"], key=lambda x: x["kg"])
        pp = top_g["share_change_pp"]
        pp_txt = f"（{pp:+.1f}pp）" if comparable else ""
        items.append({
            "tone": "gold",
            "label": "结构风向",
            "text": f"{top_g['label']} 占比 {round(top_g['share']*100)}%{pp_txt}居首，全盘近 {window_days} 天共 {summary['kg']:,.1f} kg",
        })
    elif summary["kg"] > 0:
        g_txt = (
            f"较上期 {summary['growth']*100:+.0f}%"
            if (comparable and summary["growth"] is not None)
            else "上期含估算，仅供参考"
        )
        items.append({
            "tone": "success" if (comparable and (summary["growth"] or 0) > 0) else "gold",
            "label": f"{GRADE_LABELS.get(grade, grade)} 走势",
            "text": f"近 {window_days} 天 {summary['kg']:,.1f} kg（{int(summary['quantity']):,} 件），{g_txt}",
        })

    # 2. 爆发新星或主力爆款
    if selection.get("rising"):
        r0 = selection["rising"][0]
        g_part = "新上榜" if r0["growth"] is None else f"+{round(r0['growth']*100)}%"
        items.append({
            "tone": "success",
            "label": "起势最快",
            "text": f"「{r0['key']}」本期 {r0['kg']} kg（{g_part}，+{r0['delta_kg']} kg）",
        })

    # 3. 地域偏好或渠道趋势
    top_lift = None
    for reg in regional["regions"]:
        if reg["lifts"]:
            top_lift = (reg["region"], reg["lifts"][0])
            break
    if top_lift:
        rname, lf = top_lift
        items.append({
            "tone": "info",
            "label": "地域偏好",
            "text": f"{rname}明显偏爱「{lf['name']}」（占比 {round(lf['share']*100)}%，为全盘 {lf['lift']}×）",
        })
    elif channels["summary"]:
        items.append({"tone": "info", "label": "渠道走势", "text": channels["summary"]})

    # 4. 库存备货信号（有 stock:read）或渠道信号（业务员）
    if inventory.get("authorized"):
        kpis = inventory["kpis"]
        if kpis["urgent_count"] > 0:
            items.append({
                "tone": "danger",
                "label": "备货预警",
                "text": f"{kpis['urgent_count']} 款畅销 SKU 可售低于备货周期，{kpis['slow_count']} 款滞销建议停备",
            })
        elif kpis["high_turnover_count"] > 0:
            items.append({
                "tone": "warning",
                "label": "周转优先",
                "text": f"{kpis['high_turnover_count']} 款高周转稳单 SKU 建议优先排产，{kpis['slow_count']} 款滞销关注",
            })
    elif channels["summary"] and len(items) < 4:
        items.append({"tone": "info", "label": "渠道走势", "text": channels["summary"]})

    return items[:4]


def get_cockpit(
    db: Session,
    share: ShareScope,
    can_view_stock: bool,
    grade: str = "ALL",
    dim: str = "sku",
    window_days: int = 90,
    only_mine: bool = False,
    version: tuple = (0, 0, None),
    today: date | None = None,
    *,
    can_view_selection: bool,
    can_view_trend: bool,
) -> dict:
    """产品风向标 2.0 驾驶舱聚合接口。"""
    grade = _validate_cockpit_grade(grade)
    dim_key, dims = _validate_dim_preset(dim)
    current, previous = radar_service.windows(window_days, today)
    end = current[1]
    starts = radar_service._month_starts(end, TREND_MONTHS)
    all_lines = radar_service.cached_lines(db, min(starts[0], previous[0]), end, version)

    # 顶部「仅看我的」开关：仅当有效份额口径存在时过滤，避免把未绑定账号过滤成全空
    effective_only_mine = bool(only_mine and share.mode != "none")
    working_lines = [l for l in all_lines if share.matches(l)] if effective_only_mine else all_lines
    window_lines = [l for l in working_lines if _in(l, current) or _in(l, previous)]
    scoped = [l for l in window_lines if _grade_match(l, grade)]

    rows, excluded = radar_service.aggregate(scoped, dims, current, previous, share)
    total_kg = float(radar_service._sum(scoped, current))
    prev_kg = float(radar_service._sum(scoped, previous))
    total_qty = float(radar_service._sum(scoped, current, "quantity"))
    my_kg = float(radar_service._sum(scoped, current, predicate=share.matches)) if share.mode != "none" else None

    cred_cur = radar_service.window_credibility(all_lines, current)
    cred_prev = radar_service.window_credibility(all_lines, previous)
    comparable = bool(cred_cur["credible"] and cred_prev["credible"])

    inv_rows = inventory_snapshot.cached_inventory_snapshot(db) if can_view_selection or can_view_stock else []
    selection = {}
    if can_view_selection:
        inv_by_key = _inv_index_for_dims(inv_rows, grade, dims)
        selection = _build_selection_quadrants(
            rows, inv_by_key, window_days,
            has_share=share.mode != "none", only_mine=effective_only_mine, comparable=comparable,
        )
    macro = _build_macro(working_lines, end, current, previous, grade) if can_view_trend else {}
    regional = _build_regional(scoped, current, previous, share, effective_only_mine)
    channels = _build_channels(scoped, current, previous, share)
    inventory = (
        _build_inventory_analysis(all_lines, inv_rows, grade, current, previous, end, window_days)
        if can_view_stock
        else {"authorized": False}
    )

    summary = {
        "kg": round(total_kg, 1),
        "prev_kg": round(prev_kg, 1),
        "delta_kg": round(total_kg - prev_kg, 1),
        "growth": _growth(total_kg, prev_kg),
        "quantity": total_qty,
        "my_kg": round(my_kg, 1) if my_kg is not None else None,
        "my_share": round(my_kg / total_kg, 4) if (my_kg is not None and total_kg > 0) else None,
        "excluded_quantity": float(excluded),
        "group_count": sum(1 for r in rows if r["kg"] > 0),
    }
    headlines = _synthesize_headlines(
        grade, window_days, summary, comparable, macro, selection, regional, channels, inventory,
    )
    tabs_payload = radar_service.grade_tabs(window_lines, current, previous)

    payload = {
        "grade": grade,
        "grade_label": "全部三大类" if grade == "ALL" else GRADE_LABELS[grade],
        "dim": dim_key,
        "dims": list(dims),
        "dim_labels": {d: DIMENSIONS[d] for d in dims},
        "only_mine": effective_only_mine,
        "window": radar_service._window_payload(window_days, current, previous),
        "credibility": {
            "current": cred_cur,
            "previous": cred_prev,
            "comparable": comparable,
            "threshold": float(metrics.CREDIBLE_MONTH_SHARE),
        },
        "share_scope": {
            "mode": share.mode,
            "label": share.label,
            "can_read_all": share.can_read_all,
            "can_view_stock": can_view_stock,
        },
        "summary": summary,
        "headlines": headlines,
        **tabs_payload,
        "regional": regional,
        "channels": channels,
    }
    if can_view_selection:
        payload["selection"] = selection
    if can_view_trend:
        payload.update(macro=macro, inventory=inventory)
    return payload


def get_segment_detail(
    db: Session,
    share: ShareScope,
    segment_type: str,
    segment_value: str,
    grade: str = "ALL",
    dim: str = "color",
    window_days: int = 90,
    only_mine: bool = False,
    version: tuple = (0, 0, None),
    today: date | None = None,
) -> dict:
    """按大区 / 国家 / 渠道下钻查看该细分市场的偏好排行明细（含偏好倍数 Lift 与现货灯）。"""
    if segment_type not in SEGMENT_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "细分类型只支持 region / country / channel")
    value = str(segment_value or "").strip()
    if not value:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "请指定要下钻的大区、国家或渠道")
    if segment_type == "channel" and value not in metrics.CHANNEL_LABELS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "渠道参数无效")

    grade = _validate_cockpit_grade(grade)
    dim_key, dims = _validate_dim_preset(dim)
    current, previous = radar_service.windows(window_days, today)
    end = current[1]
    all_lines = radar_service.cached_lines(db, previous[0], end, version)

    effective_only_mine = bool(only_mine and share.mode != "none")
    working_lines = [l for l in all_lines if share.matches(l)] if effective_only_mine else all_lines
    scoped = [l for l in working_lines if _grade_match(l, grade)]

    def seg_match(line: dict) -> bool:
        if segment_type == "region":
            return (line.get("region") or "其他") == value
        if segment_type == "country":
            return (line.get("country") or metrics.UNKNOWN_LABEL) == value
        return (line.get("channel") or "other") == value

    seg_lines = [l for l in scoped if seg_match(l)]
    if segment_type == "country" and not effective_only_mine:
        customers = {l["company_id"] for l in seg_lines if _in(l, current) and l.get("company_id")}
        if len(customers) < MIN_COUNTRY_CUSTOMERS:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "该国家客户数不足 3 家，按脱敏规则暂不单独下钻")

    rows, excluded = radar_service.aggregate(seg_lines, dims, current, previous, share)
    # 计算同口径下全盘各组合占比，用于算每行的偏好倍数 Lift
    global_rows, _ = radar_service.aggregate(scoped, dims, current, previous, share)
    global_dim_kg = sum(r["kg"] for r in global_rows)
    global_share_map = {r["key"]: (r["kg"] / global_dim_kg) for r in global_rows} if global_dim_kg > 0 else {}
    seg_dim_kg = sum(r["kg"] for r in rows)

    inv_rows = inventory_snapshot.cached_inventory_snapshot(db)
    inv_by_key = _inv_index_for_dims(inv_rows, grade, dims)

    enriched_rows = []
    for row in rows:
        seg_share = round(row["kg"] / seg_dim_kg, 4) if (seg_dim_kg > 0 and row["kg"] > 0) else 0.0
        g_share = global_share_map.get(row["key"], 0.0)
        lift = round(seg_share / g_share, 2) if (seg_share > 0 and g_share >= 0.005) else None
        enriched_rows.append({
            **row,
            "segment_share": seg_share,
            "lift": lift,
            "stock_light": _stock_light(inv_by_key.get(row["key"]), row["quantity"], window_days),
        })

    seg_kg = float(radar_service._sum(seg_lines, current))
    seg_prev_kg = float(radar_service._sum(seg_lines, previous))
    total_scoped_kg = float(radar_service._sum(scoped, current))
    seg_qty = float(radar_service._sum(seg_lines, current, "quantity"))
    my_kg = float(radar_service._sum(seg_lines, current, predicate=share.matches)) if share.mode != "none" else None

    cred_cur = radar_service.window_credibility(all_lines, current)
    cred_prev = radar_service.window_credibility(all_lines, previous)
    comparable = bool(cred_cur["credible"] and cred_prev["credible"])
    label = metrics.CHANNEL_LABELS[value] if segment_type == "channel" else value

    return {
        "segment_type": segment_type,
        "segment_value": value,
        "segment_label": label,
        "grade": grade,
        "grade_label": "全部三大类" if grade == "ALL" else GRADE_LABELS[grade],
        "dim": dim_key,
        "dims": list(dims),
        "dim_labels": {d: DIMENSIONS[d] for d in dims},
        "only_mine": effective_only_mine,
        "window": radar_service._window_payload(window_days, current, previous),
        "comparable": comparable,
        "share_scope": {"mode": share.mode, "label": share.label},
        "summary": {
            "kg": round(seg_kg, 1),
            "prev_kg": round(seg_prev_kg, 1),
            "delta_kg": round(seg_kg - seg_prev_kg, 1),
            "growth": _growth(seg_kg, seg_prev_kg),
            "share_of_total": round(seg_kg / total_scoped_kg, 4) if total_scoped_kg > 0 else 0.0,
            "quantity": seg_qty,
            "my_kg": round(my_kg, 1) if my_kg is not None else None,
            "my_share": round(my_kg / seg_kg, 4) if (my_kg is not None and seg_kg > 0) else None,
            "excluded_quantity": float(excluded),
            "group_count": sum(1 for r in enriched_rows if r["kg"] > 0),
        },
        "rows": enriched_rows,
    }


def get_stock_cell_detail(
    db: Session,
    cell: str,
    grade: str = "ALL",
    window_days: int = 90,
    version: tuple = (0, 0, None),
    today: date | None = None,
) -> dict:
    """备货分层矩阵（ABC × XYZ）单格下钻明细（仅 stock:read 可调用）。"""
    code = str(cell or "").strip().upper()
    if code not in VALID_ABC_XYZ_CELLS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "分层代号无效（应为 AX~CZ）")
    grade = _validate_cockpit_grade(grade)
    current, previous = radar_service.windows(window_days, today)
    end = current[1]
    starts = radar_service._month_starts(end, TREND_MONTHS)
    all_lines = radar_service.cached_lines(db, min(starts[0], previous[0]), end, version)
    inv_rows = inventory_snapshot.cached_inventory_snapshot(db)
    records = _compute_inventory_records(all_lines, inv_rows, grade, current, previous, end, window_days)
    matched = [r for r in records if f"{r['abc']}{r['xyz']}" == code]
    matched.sort(key=lambda r: (-r["sales_kg"], -r["enable_count"], r["key"]))
    return {
        "cell": code,
        "grade": grade,
        "grade_label": "全部三大类" if grade == "ALL" else GRADE_LABELS[grade],
        "window": radar_service._window_payload(window_days, current, previous),
        "total": len(matched),
        "total_sales_kg": round(sum(r["sales_kg"] for r in matched), 1),
        "total_enable_qty": round(sum(r["enable_count"] for r in matched), 0),
        "total_in_transit_qty": round(sum(r["in_transit_qty"] for r in matched), 0),
        "items": matched,
    }
