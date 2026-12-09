"""绩效战报排版与 AI 评估建议：数据区由后端快照确定性渲染，AI 只产出通俗中文评估与建议。"""
import json
import logging
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.orm import Session

from app.ai.service import chat

logger = logging.getLogger(__name__)

REPORT_METRICS = ("new_sign", "gmv", "repeat_customers", "repeat_amount")
COUNT_METRICS = {"new_sign", "repeat_customers"}
METRIC_NAMES = {
    "new_sign": "新签客户",
    "gmv": "GMV",
    "repeat_customers": "复购客户",
    "repeat_amount": "复购金额",
}
# AI input and advice use plain Chinese; the data section keeps METRIC_NAMES for historical parsing.
ADVICE_NAMES = {**METRIC_NAMES, "gmv": "业绩"}
METRIC_UNITS_ZH = {
    "new_sign": "个",
    "gmv": "美元",
    "repeat_customers": "个",
    "repeat_amount": "美元",
}
OUTPUT_KEYS = ("summary", "highlights", "risks", "suggestions")


def _fmt_pct(value) -> str:
    if value is None:
        return "—"
    text = f"{round(float(value) * 100, 1):.1f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _fmt_metric_value(metric: str, value) -> str:
    val = Decimal(str(0 if value is None else value))
    if metric in COUNT_METRICS:
        return f"{int(val.quantize(Decimal('1'), rounding=ROUND_HALF_UP)):,}个"
    amount = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount == amount.to_integral_value():
        return f"{int(amount):,}美元"
    return f"{amount:,.2f}美元"


def _fmt_compact_number(metric: str, value) -> str:
    val = Decimal(str(0 if value is None else value))
    if metric in COUNT_METRICS:
        return f"{int(val.quantize(Decimal('1'), rounding=ROUND_HALF_UP)):,}"
    amount = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount == amount.to_integral_value():
        return f"{int(amount):,}"
    return f"{amount:,.2f}"


def _has_target(cell: dict | None) -> bool:
    if not cell:
        return False
    target = cell.get("target")
    return target is not None and Decimal(str(target)) > 0


def _fmt_metric_bullet(metric: str, cell: dict | None) -> str:
    cell = cell or {}
    label = METRIC_NAMES[metric]
    achieved = _fmt_metric_value(metric, cell.get("achieved", 0))
    if _has_target(cell):
        target = _fmt_metric_value(metric, cell["target"])
        rate = _fmt_pct(cell.get("rate"))
        return f"- **{label}**：已完成 **{achieved}** / 目标 {target}（完成 **{rate}**）"
    if metric in ("new_sign", "gmv"):
        return f"- **{label}**：已完成 **{achieved}**（未设目标）"
    return f"- **{label}**：已完成 **{achieved}**"


def _fmt_compact_metrics(metrics_map: dict | None, *, show_unset_hint: bool = True) -> str:
    metrics_map = metrics_map or {}
    parts = []
    short_names = {
        "new_sign": "新签",
        "gmv": "GMV",
        "repeat_customers": "复购客户",
        "repeat_amount": "复购金额",
    }
    for metric in REPORT_METRICS:
        cell = metrics_map.get(metric) or {}
        name = short_names[metric]
        unit = METRIC_UNITS_ZH[metric]
        if _has_target(cell):
            achieved_num = _fmt_compact_number(metric, cell.get("achieved", 0))
            target_num = _fmt_compact_number(metric, cell["target"])
            parts.append(f"{name} {achieved_num}/{target_num}{unit}（{_fmt_pct(cell.get('rate'))}）")
        else:
            achieved_val = _fmt_metric_value(metric, cell.get("achieved", 0))
            if show_unset_hint and metric in ("new_sign", "gmv"):
                parts.append(f"{name} {achieved_val}（未设目标）")
            else:
                parts.append(f"{name} {achieved_val}")
    return "｜".join(parts)


def _report_scope(payload: dict) -> str:
    explicit = payload.get("report_scope")
    if explicit in ("person", "leader", "company"):
        return explicit
    scope = payload.get("scope")
    if scope == "team":
        return "leader"
    if scope == "company":
        return "company"
    return "person"


def _period_note(payload: dict) -> str:
    period_label = payload.get("period_label") or ""
    if payload.get("is_full_month"):
        return f"> 统计周期：{period_label}（全月汇总）"
    as_of_raw = payload.get("as_of") or ""
    cutoff = as_of_raw
    try:
        as_of_day = date.fromisoformat(str(as_of_raw))
        cutoff = f"{as_of_day.month}月{as_of_day.day}日"
    except ValueError:
        pass
    tp = _fmt_pct(payload.get("time_progress"))
    return f"> 统计周期：{period_label}（截至{cutoff}，时间进度 {tp}）"


def _month_word(payload: dict) -> str:
    if payload.get("is_full_month") and payload.get("month"):
        return f"{payload['month']}月"
    return "本月"


def _render_ai_section(heading: str, content: dict) -> list[str]:
    lines = [
        f"#### {heading}",
        "",
        f"**总体评价**：{content['summary']}",
        "",
        "**做得好的地方**",
    ]
    lines += [f"- {item}" for item in content["highlights"]]
    lines += ["", "**需要重点关注**"]
    lines += [f"- {item}" for item in content["risks"]]
    lines += ["", "**下一步建议**"]
    lines += [f"- {item}" for item in content["suggestions"]]
    return lines


def _render_people_list(people: list[dict], *, include_team: bool) -> list[str]:
    if not people:
        return ["- 暂无成员数据"]
    lines = []
    for index, person in enumerate(people, 1):
        tags = []
        if include_team:
            tags.append(person.get("team_name") or "未编组")
        elif person.get("is_captain"):
            tags.append("队长")
        suffix = f"（{'·'.join(tags)}）" if tags else ""
        metrics_line = _fmt_compact_metrics(person.get("metrics"), show_unset_hint=True)
        lines.append(f"{index}. **{person.get('name', '')}**{suffix}  \n   {metrics_line}")
    return lines


def _render_teams_list(teams: list[dict]) -> list[str]:
    if not teams:
        return ["- 暂无战队数据"]
    lines = []
    for index, team in enumerate(teams, 1):
        captain = team.get("captain_name") or ""
        suffix = f"（队长：{captain}）" if captain else ""
        metrics_line = _fmt_compact_metrics(team.get("metrics"), show_unset_hint=True)
        lines.append(f"{index}. **{team.get('team_name', '')}**{suffix}  \n   {metrics_line}")
        if team.get("historical_return_note"):
            lines.append(f"   {team['historical_return_note']}")
    return lines


def render_report_markdown(payload: dict, content: dict) -> str:
    """按角色层级渲染钉钉个人工作通知及页面预览共用的战报 Markdown。"""
    scope = _report_scope(payload)
    month_word = _month_word(payload)
    scope_name = payload.get("scope_name") or ("公司整体" if scope == "company" else "")
    lines = [f"### 📊 绩效战报 · {scope_name}", "", _period_note(payload), ""]

    if scope == "person":
        lines.append(f"#### 一、{month_word}目标完成情况")
        lines += [_fmt_metric_bullet(m, (payload.get("metrics") or {}).get(m)) for m in REPORT_METRICS]
        lines.append("")
        lines += _render_ai_section("二、AI 评估与建议", content)
        return "\n".join(lines)

    if scope == "leader":
        self_metrics = payload.get("self_metrics") or {}
        team_name = payload.get("team_name") or "所属战队"
        self_listed = payload.get("self_listed", True)
        if self_listed:
            lines.append(f"#### 一、个人{month_word}目标完成情况")
            lines += [_fmt_metric_bullet(m, self_metrics.get(m)) for m in REPORT_METRICS]
        lines.append("")
        lines.append(f"#### {'二' if self_listed else '一'}、{team_name}整体完成情况")
        lines += [_fmt_metric_bullet(m, (payload.get("metrics") or {}).get(m)) for m in REPORT_METRICS]
        lines.append("")
        if payload.get("historical_return_note"):
            lines += [payload["historical_return_note"], ""]
        lines.append(f"#### {'三' if self_listed else '二'}、战队成员完成明细")
        lines += _render_people_list(payload.get("people") or [], include_team=False)
        lines.append("")
        lines += _render_ai_section(f"{'四' if self_listed else '三'}、AI 评估与建议", content)
        return "\n".join(lines)

    lines.append(f"#### 一、公司整体{month_word}完成情况")
    lines += [_fmt_metric_bullet(m, (payload.get("metrics") or {}).get(m)) for m in REPORT_METRICS]
    lines.append("")
    lines.append("#### 二、各战队完成情况")
    lines += _render_teams_list(payload.get("teams") or [])
    lines.append("")
    lines.append("#### 三、有目标人员完成明细")
    lines += _render_people_list(payload.get("people") or [], include_team=True)
    lines.append("")
    lines += _render_ai_section("四、AI 评估与建议", content)
    return "\n".join(lines)


def render_markdown(title: str, content: dict) -> str:
    """仅渲染 AI 评估与建议段落（保留兼容）。"""
    lines = [f"### {title}", ""]
    lines += _render_ai_section("AI 评估与建议", content)
    return "\n".join(lines)


def _metric_digest(metrics_map: dict | None) -> dict:
    metrics_map = metrics_map or {}
    result = {}
    for metric in REPORT_METRICS:
        row = metrics_map.get(metric) or {}
        result[ADVICE_NAMES[metric]] = {
            "已完成": _fmt_metric_value(metric, row.get("achieved", 0)),
            "目标": _fmt_metric_value(metric, row["target"]) if _has_target(row) else "未设置",
            "完成率": _fmt_pct(row.get("rate")) if _has_target(row) else "未设置",
        }
    return result


def _numbers(payload: dict) -> dict:
    """将冻结快照整理为可读中文数据，作为 AI 唯一允许引用的数字来源。"""
    scope = _report_scope(payload)
    data = {
        "报告角色": {"person": "业务员", "leader": "组长", "company": "管理层"}[scope],
        "对象名称": payload.get("scope_name", ""),
        "统计周期": payload.get("period_label", ""),
        "是否全月汇总": bool(payload.get("is_full_month")),
        "统计截止日": payload.get("as_of", ""),
        "时间进度": _fmt_pct(payload.get("time_progress")),
        "主要指标": _metric_digest(payload.get("metrics")),
    }
    if scope == "leader":
        if payload.get("self_listed", True):
            data["个人指标"] = _metric_digest(payload.get("self_metrics"))
        else:
            data["报告范围"] = "仅分析已设置年度目标的战队成员，不评价收件队长的个人业绩"
        data["所属战队名称"] = payload.get("team_name") or ""
        if payload.get("historical_return_note"):
            data["退货说明"] = payload["historical_return_note"]
    if scope in ("leader", "company"):
        people = payload.get("people") or []
        data["成员明细"] = [
            {
                "姓名": p.get("name", ""),
                "战队": p.get("team_name") or "未编组",
                "新签完成": _fmt_metric_value("new_sign", (p.get("metrics") or {}).get("new_sign", {}).get("achieved", 0)),
                "新签目标": (_fmt_metric_value("new_sign", p["metrics"]["new_sign"]["target"])
                         if _has_target((p.get("metrics") or {}).get("new_sign")) else "未设置"),
                "业绩完成": _fmt_metric_value("gmv", (p.get("metrics") or {}).get("gmv", {}).get("achieved", 0)),
                "业绩目标": (_fmt_metric_value("gmv", p["metrics"]["gmv"]["target"])
                          if _has_target((p.get("metrics") or {}).get("gmv")) else "未设置"),
                "业绩完成率": _fmt_pct((p.get("metrics") or {}).get("gmv", {}).get("rate")),
                "复购客户": _fmt_metric_value("repeat_customers", (p.get("metrics") or {}).get("repeat_customers", {}).get("achieved", 0)),
                "复购金额": _fmt_metric_value("repeat_amount", (p.get("metrics") or {}).get("repeat_amount", {}).get("achieved", 0)),
            }
            for p in people
        ]
    if scope == "company":
        data["各战队情况"] = [
            {
                "战队": t.get("team_name", ""),
                "队长": t.get("captain_name", ""),
                "指标": _metric_digest(t.get("metrics")),
                "退货说明": t.get("historical_return_note") or "",
            }
            for t in (payload.get("teams") or [])
        ]
    progress_digest = _progress_digest(payload.get("progress"))
    if progress_digest:
        data["年度进度与预警"] = progress_digest
    return data


def _progress_digest(progress: dict | None) -> dict:
    """Plain-language year context so advice can cite remaining targets and alerts."""
    if not progress:
        return {}
    from app.perf_goal.report_progress import NAMES, TRACKED
    rows = {}
    for metric in TRACKED:
        cell = (progress.get("metrics") or {}).get(metric) or {}
        if cell.get("year_target") is None:
            continue
        rows[NAMES[metric]] = {
            "全年目标": _fmt_metric_value(metric, cell["year_target"]),
            "全年已完成": _fmt_metric_value(metric, cell["achieved"]),
            "按计划此时应完成": _fmt_metric_value(metric, cell["planned"]) if cell.get("planned") is not None else "未设置",
            "全年还差": _fmt_metric_value(metric, cell["remaining"]),
            "剩余每月需完成": _fmt_metric_value(metric, cell["monthly_need"]) if cell.get("monthly_need") is not None else "—",
            "连续未达标月数": cell.get("miss_streak", 0),
        }
    return {"各指标": rows, "提醒": [row["text"] for row in progress.get("alerts") or []]}


def _prompt(numbers: dict) -> list[dict]:
    role = numbers.get("报告角色", "业务员")
    is_full = numbers.get("是否全月汇总")
    period_tip = "这是一份上月全月复盘报告，请总结上月得失并给出下月行动建议。" if is_full else "这是一份当月月中进度报告，请结合当前时间进度判断快慢，并给出月底前可落地的冲刺建议。"
    role_tip = {
        "业务员": "面向业务员本人，语气鼓励、务实，重点点评新签、业绩和老客户复购表现。",
        "组长": "面向战队组长，兼顾其个人表现和本战队整体与成员差异，给出具体带队和辅导建议。",
        "管理层": "面向公司管理层，简明点评公司整体、各战队冷热分化及重点关注人员，给出管理抓手。",
    }.get(role, "")
    if role == "组长" and "个人指标" not in numbers:
        role_tip = "面向战队组长，仅点评战队整体与有目标成员，给出带队和辅导建议；不要评价组长个人业绩。"
    instruction = (
        "你是外贸销售团队的绩效顾问。下面是由系统计算并冻结的真实月度绩效数据（JSON）。"
        f"{period_tip}{role_tip}"
        "写作硬性要求："
        "1. 语言必须简练、通俗、大白话，普通业务员一眼就能看懂；"
        "2. 严禁使用生僻专业术语或不必要的英文缩写（禁止出现 USD、pp、pace、delta、TOP、KPI、ROI、YoY、MoM、Q1、new_sign 等；金额统一用“美元”，进度对比用“快于/慢于时间进度”）；"
        "3. 只允许引用输入数据中已有的数字，禁止编造、猜测或自行换算数字；"
        "4. 输出严格 JSON（不要输出其他文字、不要用代码块包裹），格式："
        '{"summary": "60字内总体评价", "highlights": ["做得好的地方1", "做得好的地方2"], '
        '"risks": ["需要重点关注1"], "suggestions": ["下一步建议1", "下一步建议2"]}。'
        "highlights/risks/suggestions 各 1-3 条，每条 40 字以内，全中文。"
    )
    return [{"role": "user", "content": instruction + "\n\n绩效数据：\n"
             + json.dumps(numbers, ensure_ascii=False)}]


def _parse_content(content: str) -> dict | None:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str) or not data["summary"].strip():
        return None
    result = {"summary": data["summary"].strip()}
    for key in ("highlights", "risks", "suggestions"):
        value = data.get(key)
        if not isinstance(value, list):
            return None
        items = [str(item).strip() for item in value if str(item).strip()]
        if not items:
            return None
        result[key] = items[:6]
    return result


def _metric_gap_text(metric: str, cell: dict) -> str:
    target = Decimal(str(cell["target"]))
    achieved = Decimal(str(cell.get("achieved", 0)))
    gap = target - achieved
    return _fmt_metric_value(metric, gap if gap > 0 else Decimal(0))


def _evaluate_metrics_plain(metrics_map: dict, time_progress: float, is_full_month: bool,
                            prefix: str = "") -> tuple[list[str], list[str], list[str]]:
    highlights, risks, suggestions = [], [], []
    for metric in ("new_sign", "gmv"):
        cell = (metrics_map or {}).get(metric) or {}
        if not _has_target(cell):
            continue
        label = f"{prefix}{ADVICE_NAMES[metric]}"
        rate = cell.get("rate")
        if rate is None:
            continue
        pct_text = _fmt_pct(rate)
        if rate >= 1:
            highlights.append(f"{label}已完成目标（达成 {pct_text}）")
        elif is_full_month:
            risks.append(f"{label}最终完成 {pct_text}，距目标还差 {_metric_gap_text(metric, cell)}")
            suggestions.append(f"复盘{label}未达标原因，下月尽早拆解客户跟进计划")
        else:
            diff = round((rate - time_progress) * 100, 1)
            if diff >= 0:
                highlights.append(f"{label}完成 {pct_text}，进度跟上了时间节奏")
            elif diff <= -15:
                risks.append(f"{label}目前完成 {pct_text}，进度偏慢，距目标还差 {_metric_gap_text(metric, cell)}")
                suggestions.append(f"月底前重点推进{label}，抓紧跟进高意向客户缩小差距")
    rc = (metrics_map or {}).get("repeat_customers") or {}
    ra = (metrics_map or {}).get("repeat_amount") or {}
    if (rc.get("achieved") or 0) > 0:
        highlights.append(
            f"{prefix}老客户复购已成交 {_fmt_metric_value('repeat_customers', rc['achieved'])}，"
            f"复购金额 {_fmt_metric_value('repeat_amount', ra.get('achieved', 0))}"
        )
    return highlights, risks, suggestions


def _fallback(payload: dict, reason: str) -> dict:
    scope = _report_scope(payload)
    is_full = bool(payload.get("is_full_month"))
    time_progress = float(payload.get("time_progress") or 0)
    period_label = payload.get("period_label") or ""
    scope_name = payload.get("scope_name") or "当前范围"

    metrics = payload.get("metrics") or {}
    highlights, risks, suggestions = [], [], []

    if scope == "leader":
        p_h, p_r, p_s = (
            _evaluate_metrics_plain(payload.get("self_metrics") or {}, time_progress, is_full, "个人")
            if payload.get("self_listed", True) else ([], [], [])
        )
        t_h, t_r, t_s = _evaluate_metrics_plain(metrics, time_progress, is_full, "战队")
        highlights.extend(p_h + t_h)
        risks.extend(p_r + t_r)
        suggestions.extend(p_s + t_s)
        ranked = [p for p in (payload.get("people") or []) if _has_target((p.get("metrics") or {}).get("gmv"))]
        if ranked:
            best = ranked[0]
            highlights.append(f"{best['name']} 业绩完成率 {_fmt_pct(best['metrics']['gmv']['rate'])}，队内表现靠前")
            slow = [p for p in ranked if (p["metrics"]["gmv"].get("rate") or 0) < (1.0 if is_full else max(time_progress - 0.15, 0))]
            if slow:
                tail = slow[-1]
                risks.append(f"{tail['name']} 业绩目前完成 {_fmt_pct(tail['metrics']['gmv']['rate'])}，建议组长重点帮扶")
                suggestions.append(f"与{tail['name']}一起梳理在手客户和报价单，加快成交转化")
    elif scope == "company":
        c_h, c_r, c_s = _evaluate_metrics_plain(metrics, time_progress, is_full, "公司整体")
        highlights.extend(c_h)
        risks.extend(c_r)
        suggestions.extend(c_s)
        teams = [t for t in (payload.get("teams") or []) if _has_target((t.get("metrics") or {}).get("gmv"))]
        if teams:
            highlights.append(f"{teams[0]['team_name']} 业绩完成率 {_fmt_pct(teams[0]['metrics']['gmv']['rate'])}，在各战队中领先")
            if len(teams) > 1 and (teams[-1]["metrics"]["gmv"].get("rate") or 0) < (1.0 if is_full else max(time_progress - 0.15, 0)):
                risks.append(f"{teams[-1]['team_name']} 业绩完成率 {_fmt_pct(teams[-1]['metrics']['gmv']['rate'])}，整体进度偏慢")
                suggestions.append(f"重点关注{teams[-1]['team_name']}的成单瓶颈，及时协调支持")
    else:
        p_h, p_r, p_s = _evaluate_metrics_plain(metrics, time_progress, is_full)
        highlights.extend(p_h)
        risks.extend(p_r)
        suggestions.extend(p_s)

    summary_subject = (payload.get("team_name") or scope_name) if scope == "leader" else scope_name
    summary_bits = []
    for metric in ("new_sign", "gmv"):
        cell = metrics.get(metric) or {}
        if _has_target(cell):
            summary_bits.append(f"{ADVICE_NAMES[metric]}完成 {_fmt_pct(cell.get('rate'))}")
        else:
            summary_bits.append(f"{ADVICE_NAMES[metric]}已完成 {_fmt_metric_value(metric, cell.get('achieved', 0))}")
    if is_full:
        summary = f"{summary_subject} {period_label}全月汇总：{'，'.join(summary_bits)}。"
    else:
        summary = f"{summary_subject} {period_label}当前时间进度 {_fmt_pct(time_progress)}，{'，'.join(summary_bits)}。"

    if not highlights:
        highlights = ["各项业务正常推进中，保持节奏继续跟进客户"]
    if not risks:
        risks = ["暂无明显落后项，注意保持后续成单稳定"]
    if not suggestions:
        suggestions = ["下月提前规划新客户开发与老客户回访节奏" if is_full else "结合剩余工作日梳理高意向订单，稳步推进本月目标"]

    return {
        "summary": summary,
        "highlights": highlights[:3],
        "risks": risks[:3],
        "suggestions": suggestions[:3],
        "degraded": True,
        "degrade_reason": reason,
    }


def generate_content(db: Session, payload: dict, ai_preset: str) -> tuple[str, dict]:
    """返回 (content_md, content_json)；数据区由快照确定性生成，AI 异常时降级为通俗模板文案。"""
    numbers = _numbers(payload)
    try:
        result = chat(db, ai_preset, _prompt(numbers), caller_module="perf_goal",
                      snapshot_mode="metadata")
        parsed = _parse_content(result.get("content", ""))
        if parsed is None:
            raise ValueError("AI 输出不是合法的报告 JSON")
        return render_report_markdown(payload, parsed), parsed
    except Exception as exc:
        logger.warning("perf report AI degraded: %s", type(exc).__name__)
        print(f"[PERF-REPORT] AI degraded: {type(exc).__name__}", flush=True)
        content = _fallback(payload, type(exc).__name__)
        return render_report_markdown(payload, content), content
