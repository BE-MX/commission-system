"""In-memory screenshots of the same frozen board returned to the protected page."""
import base64
from functools import lru_cache
from html import escape
from decimal import Decimal
from math import cos, isfinite, pi, sin
from pathlib import Path
from threading import BoundedSemaphore

from app.battle_report.poster_renderer import _launch_chromium
from app.core.config import get_settings
from app.perf_goal.report_ai import METRIC_NAMES, _fmt_compact_number, _fmt_pct

_RENDER_SLOTS = BoundedSemaphore(1)
_LOGO_PATH = Path(__file__).resolve().parents[3] / "frontend" / "src" / "assets" / "leshine-logo-gold.png"


@lru_cache(maxsize=1)
def _logo_src() -> str:
    return "data:image/png;base64," + base64.b64encode(_LOGO_PATH.read_bytes()).decode("ascii")


@lru_cache(maxsize=2)
def _font_data(path: str) -> str:
    from app.invoice.pdf_font import load_configured_cjk_font
    load_configured_cjk_font(path, 24)
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def _font_css() -> str:
    path = Path(get_settings().PDF_CJK_FONT_PATH).expanduser()
    return "@font-face{font-family:ReportCJK;src:url(data:font/ttf;base64," + _font_data(str(path)) + ")}"


def _display_value(metric: str, value) -> tuple[str, str]:
    unit = "个" if metric in ("new_sign", "repeat_customers") else "美元"
    if value is None:
        return "—", unit
    number = Decimal(str(value))
    if unit == "美元" and abs(number) >= 10000:
        return f"{number / 10000:,.2f}".rstrip("0").rstrip("."), "万美元"
    return _fmt_compact_number(metric, value), unit


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    number = float(value)
    return number if isfinite(number) else None


def _pace(root: dict) -> float | None:
    """Elapsed working-time share while the period is still open, as on the web board."""
    time = _number(root.get("time_progress"))
    if time is None or time >= 1 or root.get("as_of") == root.get("end"):
        return None
    return time


def _pace_text(rate: float | None, time: float | None) -> str:
    if time is None or rate is None:
        return ""
    if rate >= 1:
        return "已提前达成目标"
    points = abs(rate - time) * 100
    if points < .05:
        return "与时间进度持平"
    return f"比时间进度{'快' if rate > time else '慢'} {points:.1f} 个百分点"


def _ring_html(rate: float | None, pace: float | None, size: int, stroke: int, center: str = "") -> str:
    """Static copy of the web ReportRing: a closed gold ring means the target is met."""
    known = rate is not None
    complete = known and rate >= 1
    half, radius = size / 2, (size - stroke) / 2
    length = 2 * pi * radius
    share = min(1.0, max(0.0, rate)) if known else 0.0
    parts = [f'<circle class="ring-track" cx="{half}" cy="{half}" r="{radius}" stroke-width="{stroke}"/>']
    if share > 0:
        parts.append(f'<circle class="ring-fill" cx="{half}" cy="{half}" r="{radius}" stroke-width="{stroke}" '
                     f'stroke-dasharray="{length:.3f}" stroke-dashoffset="{length * (1 - share):.3f}"/>')
    if pace is not None and known and not complete:
        angle = pace * 2 * pi
        inner, outer = radius - stroke * .9, radius + stroke * .9
        parts.append(f'<line class="ring-pace" x1="{half + inner * cos(angle):.2f}" y1="{half + inner * sin(angle):.2f}" '
                     f'x2="{half + outer * cos(angle):.2f}" y2="{half + outer * sin(angle):.2f}"/>')
    if complete and not center:
        center = (f'<svg class="ring-check" viewBox="0 0 24 24" width="{size * .38:.0f}" height="{size * .38:.0f}">'
                  '<polyline points="5 12.5 10 17.5 19 7"/></svg>')
    state = " done" if complete else "" if known else " unknown"
    return (f'<div class="ring{state}" style="width:{size}px;height:{size}px">'
            f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}">'
            f'<g transform="rotate(-90 {half} {half})">{"".join(parts)}</g></svg>'
            f'<div class="ring-center">{center}</div></div>')


def _attainment_html(summary: dict) -> str:
    total, achieved = summary["total"], summary["achieved"]
    if not total:
        return '<div class="attainment">暂无可统计人员</div>'
    return (f'<div class="attainment"><i style="--attainment-share:{achieved / total:.8%}"></i>'
            f'<span>达标 {achieved} / {total} 人<strong>{summary["percentage"]:.1f}%</strong></span></div>')


def _highlight_html(highlight: dict | None) -> str:
    if not highlight:
        return ""
    metric = highlight["metric"]
    gap, gap_unit = _display_value(metric, highlight["gap"])
    target, target_unit = _display_value(metric, highlight["target"])
    rate = _fmt_pct(highlight["rate"])
    has_gap = highlight["gap"] > 0
    title = METRIC_NAMES[metric] + ("超额达标" if has_gap else "已达标")
    result = f"+{gap}<small>{gap_unit}</small>" if has_gap else rate
    return (f'<section class="highlight"><div><span>本期成果</span><h2>{title}</h2>'
            f'<p>完成率 {rate} · 目标 {target}{target_unit}</p></div>'
            f'<strong>{result}</strong></section>')


def render_html(board: dict, historical_markdown: str = "") -> str:
    # Deliberately local and escaped: neither names nor historical prose may run
    # script, load resources, or navigate a browser with business data.
    root = board.get("root") or {}
    metrics = root.get("metrics") or {}
    cards = []
    pace = _pace(root)
    for index, metric in enumerate(("gmv", "new_sign", "repeat_customers", "repeat_amount")):
        if not metrics:
            break
        lead = index == 0
        cell = metrics.get(metric) or {}
        value, unit = _display_value(metric, cell.get("achieved"))
        target, achieved = cell.get("target"), cell.get("achieved")
        has_target = target is not None
        comparable = has_target and float(target) > 0 and achieved is not None
        rate = _number(cell.get("rate")) if comparable else None
        target_value, target_unit = _display_value(metric, target)
        detail = f"目标 {target_value}{target_unit}" if has_target else "未设目标"
        state = "achieved" if rate is not None and rate >= 1 else "pending"
        gap = ""
        if comparable:
            difference = Decimal(str(target)) - Decimal(str(achieved))
            gap_value, gap_unit = _display_value(metric, abs(difference))
            gap = "刚好达标" if difference == 0 else f"{'还差' if difference > 0 else '超出'} {gap_value}{gap_unit}"
        summary = (root.get("attainment") or {}).get(metric)
        attainment = _attainment_html(summary) if summary else ""
        rate_text = escape(_fmt_pct(rate))
        if lead:
            ring = _ring_html(rate, pace, 176, 16, f'<b>{rate_text}</b><small>完成率</small>')
            pace_text = _pace_text(rate, pace)
            behind = " behind" if rate is not None and rate < 1 and pace is not None and (pace - rate) * 100 >= .05 else ""
            pace_html = f'<div class="pace{behind}">{escape(pace_text)}</div>' if pace_text else ""
            gap_html = f'<div class="gap">{escape(gap)}</div>' if gap else ""
            cards.append(f'<section class="metric lead {state}">{ring}<div class="body"><h2>{METRIC_NAMES[metric]}</h2>'
                         f'<div class="amount">{escape(value)}<small>{unit}</small></div>'
                         f'<p>{escape(detail)}</p>{gap_html}{pace_html}{attainment}</div></section>')
        else:
            gap_html = f' · <b>{escape(gap)}</b>' if gap else ""
            cards.append(f'<section class="metric {state}">{_ring_html(rate, pace, 66, 7)}<div class="body">'
                         f'<h2>{METRIC_NAMES[metric]}</h2><div class="amount">{escape(value)}<small>{unit}</small></div>'
                         f'<p>{escape(detail)}{gap_html}</p>{attainment}</div><b class="rate">{rate_text}</b></section>')
    note = ""
    if pace is not None and cards:
        left = _number(root.get("remaining_workdays"))
        remaining = f"；还剩 {int(left)} 个工作日" if left is not None else ""
        note = (f'<p class="time-note"><i></i>环上刻度是时间进度 {escape(_fmt_pct(pace))}，越过刻度即跑赢进度{remaining}</p>')
    if cards:
        content = '<div class="metrics">' + "".join(cards) + '</div>' + note
    else:
        excerpt = historical_markdown[:900].strip()
        content = '<section class="historical"><h2>原战报摘要</h2><p>' + escape(excerpt or "该报告没有可显示的正文。") + '</p></section>'
    notice = board.get("notice") or ""
    css = (Path(__file__).parent / "report_image.css").read_text(encoding="utf-8")
    scope_name = escape(str(root.get("scope_name") or "历史战报"))
    title = escape(str(root["period_label"])) + "业绩战报" if root.get("period_label") else "绩效战报"
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>{_font_css()}{css}</style>'
            f'<body><main><header><span class="logo"><img src="{_logo_src()}" alt="LeShine"></span>'
            f'<span>{escape(str(board.get("slot") or ""))}</span></header>'
            f'<div class="scope">{scope_name}</div><h1>{title}</h1>'
            f'<div class="period">统计截至 {escape(str(root.get("as_of") or board.get("slot") or ""))}</div>'
            f'{content}{_highlight_html(root.get("highlight"))}<p class="notice">{escape(str(notice))}</p>'
            '<footer>点按通知查看业务员明细</footer></main></body></html>')


def render_image(board: dict, historical_markdown: str = "") -> bytes:
    """PNG bytes; no files, public endpoints, auth tokens or remote page requests."""
    from playwright.sync_api import sync_playwright
    if not _RENDER_SLOTS.acquire(timeout=30):
        raise RuntimeError("战报图片生成繁忙，请稍后重试")
    try:
        with sync_playwright() as playwright:
            browser = _launch_chromium(playwright)
            try:
                page = browser.new_page(viewport={"width": 720, "height": 700}, device_scale_factor=1.5)
                page.set_default_timeout(30000)
                page.route("**/*", lambda route: route.abort())
                page.set_content(render_html(board, historical_markdown), wait_until="load")
                page.evaluate("async () => { await document.fonts.ready; if (!(await document.fonts.load(\"20px ReportCJK\")).length) throw new Error(\"Report font unavailable\"); await document.querySelector(\"img\").decode(); }")
                return page.locator("main").screenshot(type="png", timeout=60000)
            finally:
                browser.close()
    finally:
        _RENDER_SLOTS.release()
