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
    # Chromium may reject a valid Pillow TTC; try only the installed CJK face after decode failure.
    return "@font-face{font-family:ReportCJK;src:url(data:font/ttf;base64," + _font_data(str(path)) + "),local('Noto Sans CJK SC')}"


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
        lead_class = " lead" if index == 0 else ""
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
        ring = _ring_html(rate, pace, 64, 6, f'<b>{rate_text}</b>')
        gap_html = f' · <b>{escape(gap)}</b>' if gap else ""
        cards.append(f'<section class="metric{lead_class} {state}" data-metric="{metric}">'
                     f'{ring}<div class="body"><h2>{METRIC_NAMES[metric]}</h2>'
                     f'<div class="amount">{escape(value)}<small>{unit}</small></div>'
                     f'<p>{escape(detail)}{gap_html}</p>{attainment}</div></section>')
    if cards:
        content = '<div class="metrics">' + "".join(cards) + '</div>'
    else:
        excerpt = historical_markdown[:100].strip()
        content = '<section class="historical"><h2>原战报摘要</h2><p>' + escape(excerpt or "该报告没有可显示的正文。") + '</p></section>'
    css = (Path(__file__).parent / "report_image.css").read_text(encoding="utf-8")
    scope_name = escape(str(root.get("scope_name") or "历史战报"))
    title = escape(str(root["period_label"])) + "业绩战报" if root.get("period_label") else "绩效战报"
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>{_font_css()}{css}</style>'
            f'<body><main><header><span class="logo"><img src="{_logo_src()}" alt="LeShine"></span>'
            f'<div class="heading"><h1>{title}</h1><div class="scope">{scope_name}</div></div>'
            f'<div class="period">截至 {escape(str(root.get("as_of") or board.get("slot") or ""))}</div></header>'
            f'{content}'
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
                page = browser.new_page(viewport={"width": 720, "height": 360}, device_scale_factor=1.5)
                page.set_default_timeout(30000)
                page.route("**/*", lambda route: route.abort())
                page.set_content(render_html(board, historical_markdown), wait_until="load")
                page.evaluate("async () => { await document.fonts.ready; if (!(await document.fonts.load(\"20px ReportCJK\")).length) throw new Error(\"Report font unavailable\"); await document.querySelector(\"img\").decode(); }")
                return page.locator("main").screenshot(type="png", timeout=60000)
            finally:
                browser.close()
    finally:
        _RENDER_SLOTS.release()
