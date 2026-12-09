"""In-memory screenshots of the same frozen board returned to the protected page."""
import base64
from functools import lru_cache
from html import escape
from decimal import Decimal
from math import isfinite
from pathlib import Path
from threading import BoundedSemaphore

from app.battle_report.poster_renderer import _launch_chromium
from app.core.config import get_settings
from app.perf_goal.report_progress import COUNT_METRICS, NAMES, TRACKED, month_level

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


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    number = float(value)
    return number if isfinite(number) else None


def _short_value(metric: str, value) -> tuple[str, str]:
    """Numbers sized for a 110px column: whole counts, sales in 万美元 with at most one decimal."""
    number = _number(value)
    if number is None:
        return "—", ""
    if metric in COUNT_METRICS:
        return f"{round(number):,}", "个"
    if abs(number) >= 10000:
        wan = number / 10000
        text = f"{wan:,.0f}" if abs(wan) >= 1000 else f"{wan:,.1f}".rstrip("0").rstrip(".")
        return text, "万美元"
    return f"{number:,.0f}", "美元"


def _level(root: dict, metric: str, rate: float | None) -> str:
    months = (root.get("progress") or {}).get("months") or []
    if months:
        return ((months[-1].get("metrics") or {}).get(metric) or {}).get("level") or "none"
    time = _number(root.get("time_progress"))
    complete = time is None or time >= 1 or root.get("as_of") == root.get("end")
    return month_level(rate, 1.0 if complete else time, complete)


def _headline(root: dict, levels: list[str]) -> tuple[str, str]:
    alerts = (root.get("progress") or {}).get("alerts") or []
    if alerts:
        more = f"，另有 {len(alerts) - 1} 项提醒" if len(alerts) > 1 else ""
        return alerts[0]["level"], alerts[0]["text"] + more
    if "red" in levels:
        return "red", "有指标完成不到 80%，请抓紧"
    if "amber" in levels:
        return "amber", "有指标还没完成，继续加油"
    if levels and all(level == "green" for level in levels):
        closed = root.get("as_of") is not None and root.get("as_of") == root.get("end")
        return "green", "本月三项目标全部完成" if closed else "三项目标进度正常"
    return "none", "部分指标未设目标"


STATE_WORDS = {"red": "需关注", "amber": "待提速", "green": "正常", "none": "未设目标"}


def render_html(board: dict, historical_markdown: str = "") -> str:
    # Deliberately local and escaped: neither names nor historical prose may run
    # script, load resources, or navigate a browser with business data.
    root = board.get("root") or {}
    metrics = root.get("metrics") or {}
    cards, levels = [], []
    for metric in TRACKED:
        if not metrics:
            break
        cell = metrics.get(metric) or {}
        value, unit = _short_value(metric, cell.get("achieved"))
        target = cell.get("target")
        comparable = _number(target) is not None and target > 0 and _number(cell.get("achieved")) is not None
        rate = _number(cell.get("rate")) if comparable else None
        level = _level(root, metric, rate) if comparable else "none"
        levels.append(level)
        target_value, target_unit = _short_value(metric, target)
        detail = f"目标 {target_value}{target_unit}" if _number(target) is not None else "未设目标"
        rate_text = f"{rate * 100:.0f}%" if rate is not None else "—"
        bar = min(1.0, max(0.0, rate)) if rate is not None else 0
        size = " long" if len(value) > 5 else ""
        cards.append(f'<section class="metric {level}" data-metric="{metric}"><h2>{NAMES[metric]}</h2>'
                     f'<div class="amount{size}">{escape(value)}<small>{unit}</small></div>'
                     f'<p>{escape(detail)}</p>'
                     f'<div class="rate"><i style="--share:{bar:.4f}"></i><b>{escape(rate_text)}</b></div></section>')
    if cards:
        state, text = _headline(root, levels)
        content = (f'<div class="headline {state}"><span></span>{escape(text)}</div>'
                   '<div class="metrics">' + "".join(cards) + '</div>')
    else:
        excerpt = historical_markdown[:60].strip()
        state = "none"
        content = '<section class="historical"><h2>原战报摘要</h2><p>' + escape(excerpt or "该报告没有可显示的正文。") + '</p></section>'
    css = (Path(__file__).parent / "report_image.css").read_text(encoding="utf-8")
    scope_name = escape(str(root.get("scope_name") or "历史战报"))
    month = root.get("month")
    period = f"{month}月" if month else str(root.get("period_label") or "")
    title = escape(period) + "业绩战报" if period else "绩效战报"
    as_of = str(root.get("as_of") or board.get("slot") or "")
    cutoff = "全月" if root.get("as_of") and root.get("as_of") == root.get("end") else (
        f"截至 {int(as_of[5:7])}月{int(as_of[8:10])}日" if len(as_of) == 10 else "")
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>{_font_css()}{css}</style>'
            f'<body><main><header><span class="logo"><img src="{_logo_src()}" alt="LeShine"></span>'
            f'<div class="heading"><h1>{title}</h1><div class="scope">{scope_name} · {escape(cutoff)}</div></div>'
            f'<span class="state {state}">{STATE_WORDS[state]}</span></header>'
            f'{content}'
            '<footer>点开查看全年进度、明细与建议</footer></main></body></html>')


def render_image(board: dict, historical_markdown: str = "") -> bytes:
    """PNG bytes; no files, public endpoints, auth tokens or remote page requests."""
    from playwright.sync_api import sync_playwright
    if not _RENDER_SLOTS.acquire(timeout=30):
        raise RuntimeError("战报图片生成繁忙，请稍后重试")
    try:
        with sync_playwright() as playwright:
            browser = _launch_chromium(playwright)
            try:
                page = browser.new_page(viewport={"width": 360, "height": 180}, device_scale_factor=3)
                page.set_default_timeout(30000)
                page.route("**/*", lambda route: route.abort())
                page.set_content(render_html(board, historical_markdown), wait_until="load")
                page.evaluate("async () => { await document.fonts.ready; if (!(await document.fonts.load(\"20px ReportCJK\")).length) throw new Error(\"Report font unavailable\"); await document.querySelector(\"img\").decode(); }")
                return page.locator("main").screenshot(type="png", timeout=60000)
            finally:
                browser.close()
    finally:
        _RENDER_SLOTS.release()
