"""In-memory screenshots of the same frozen board returned to the protected page."""
import base64
from functools import lru_cache
from html import escape
from decimal import Decimal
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
    for metric in ("gmv", "new_sign", "repeat_customers", "repeat_amount"):
        if not metrics:
            break
        cell = metrics.get(metric) or {}
        value, unit = _display_value(metric, cell.get("achieved"))
        target, achieved = cell.get("target"), cell.get("achieved")
        has_target = target is not None
        comparable = has_target and float(target) > 0 and achieved is not None
        rate = cell.get("rate") if comparable else None
        target_value, target_unit = _display_value(metric, target)
        detail = f"目标 {target_value}{target_unit}" if has_target else "未设目标"
        fill = min(100, max(0, float(rate or 0) * 100)) if comparable else 0
        progress = f'<div class="track"><i style="width:{fill}%"></i></div>' if comparable else ""
        badge = f'<b class="rate">{escape(_fmt_pct(rate))}</b>'
        state = "achieved" if comparable and float(achieved) >= float(target) else "pending"
        gap = ""
        if comparable:
            gap_value, gap_unit = _display_value(metric, Decimal(str(target)) - Decimal(str(achieved)))
            gap = "已达标" if state == "achieved" else f"还差 {gap_value}{gap_unit}"
        summary = (root.get("attainment") or {}).get(metric)
        attainment = _attainment_html(summary) if summary else ""
        cards.append(f'<section class="metric {state}"><h2>{METRIC_NAMES[metric]}</h2>'
                     f'<div class="amount">{escape(value)}<small>{unit}</small></div>'
                     f'<div class="completion">完成率{badge}</div>{progress}<p>{escape(detail)}</p>'
                     f'<div class="gap">{escape(gap)}</div>{attainment}</section>')
    if cards:
        content = '<div class="metrics">' + "".join(cards) + '</div>'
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
