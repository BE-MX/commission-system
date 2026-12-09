"""Private image preparation for one personal performance work notice."""
import asyncio
from dataclasses import dataclass

from app.dingtalk.client import get_dingtalk_client
from app.perf_goal.report_ai import _fmt_metric_value
from app.perf_goal.report_progress import NAMES

# The protected main-site entry, not a public image or bearer-token link.
REPORT_BOARD_ORIGIN = "https://leshine.cloud"


@dataclass(frozen=True)
class ReportNotice:
    media_id: str
    detail_url: str
    summary: str


def detail_url(report_id: int) -> str:
    if not isinstance(report_id, int) or isinstance(report_id, bool) or report_id <= 0:
        raise ValueError("无效报告编号")
    return f"{REPORT_BOARD_ORIGIN}/invoice/perf-goals/reports/{report_id}/board"


def notice_summary(board: dict) -> str:
    root = board.get("root") or {}
    metrics = root.get("metrics") or {}
    if not metrics:
        return board.get("notice") or "历史报告，点击查看原始分析"
    parts = [str(root.get("period_label") or ""), str(root.get("scope_name") or "")]
    for metric in ("new_sign", "gmv"):
        cell = metrics.get(metric)
        if cell:
            value = _fmt_metric_value(metric, cell["achieved"]) if cell.get("achieved") is not None else "—"
            parts.append(f"{NAMES[metric]} {value}")
    alerts = (root.get("progress") or {}).get("alerts") or []
    if alerts:
        parts.append(f"{len(alerts)} 项需关注")
    return " · ".join(p for p in parts if p)


def prepare_notice(db, report) -> ReportNotice:
    from app.perf_goal.report_board import board_for_report
    from app.perf_goal.report_image import render_image

    board = board_for_report(db, report)
    image = render_image(board, report.content_md or "")
    media_id = asyncio.run(get_dingtalk_client().upload_image(image))
    return ReportNotice(media_id, detail_url(report.id), notice_summary(board))
