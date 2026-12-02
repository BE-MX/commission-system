"""库存单月度统计 Excel：一张表，团队一块一块往下排，版式照业务部手工表。"""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.invoice.export_service import _excel_text

HEADERS = ("业务员", "库存销售总额（纯头发）", "运费总额", "配件总额", "手续费总额")
AMOUNT_KEYS = ("hair", "freight", "accessory", "fee")
NOTE = "口径：按下单日期统计库存单；只算已同步到小满（或本地已确认）且未取消的订单；金额为 USD；" \
       "头发、配件按明细行小计汇总，包装费不计入配件；运费、手续费取订单上的金额。"
MONEY = "#,##0.00"
_THIN = Side(style="thin", color="BFBFBF")
_BOX = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEAD_FILL = PatternFill("solid", fgColor="F2F2F2")
_TOTAL_FILL = PatternFill("solid", fgColor="FAFAFA")


def _row(ws, row: int, values, *, bold=False, fill=None, money_from: int | None = None) -> None:
    for col, value in enumerate(values, start=1):
        cell = ws.cell(row=row, column=col, value=_excel_text(value) if isinstance(value, str) else value)
        cell.border = _BOX
        cell.alignment = Alignment(horizontal="left" if col == 1 else "right", vertical="center", wrap_text=True)
        if bold:
            cell.font = Font(bold=True)
        if fill:
            cell.fill = fill
        if money_from and col >= money_from and not isinstance(value, str):
            cell.number_format = MONEY


def _amounts(source: dict, *, blank_when_empty=False) -> list:
    if blank_when_empty and not source.get("order_count"):
        return ["—"] * len(AMOUNT_KEYS)
    return [source[key] for key in AMOUNT_KEYS]


def build_workbook(report: dict, *, team_key: str | None = None) -> BytesIO:
    teams = [team for team in report["teams"] if not team_key or team["key"] == team_key]
    wb = Workbook()
    ws = wb.active
    ws.title = "库存单月度统计"
    month_label = report["month"].replace("-", "")
    widths = (16, 24, 16, 16, 16)
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))
    ws.cell(row=1, column=1, value=month_label).font = Font(size=14, bold=True)
    ws.cell(row=1, column=1).alignment = Alignment(horizontal="center")
    row = 3
    for team in teams:
        ws.cell(row=row, column=1, value=_excel_text(team["name"])).font = Font(bold=True, size=12)
        row += 1
        _row(ws, row, HEADERS, bold=True, fill=_HEAD_FILL)
        row += 1
        for member in team["members"]:
            _row(ws, row, [member["name"], *_amounts(member, blank_when_empty=True)], money_from=2)
            row += 1
        _row(ws, row, ["汇总", *_amounts(team["totals"])], bold=True, fill=_TOTAL_FILL, money_from=2)
        row += 2
    if not team_key and len(teams) > 1:
        _row(ws, row, ["全部合计", *_amounts(report["totals"])], bold=True, fill=_HEAD_FILL, money_from=2)
        row += 2

    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(HEADERS))
    note = ws.cell(row=row, column=1, value=NOTE)
    note.alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[row].height = 36
    row += 1
    shown = {"non_usd_count": 0, "screenshot_import_count": 0}
    for team in teams:
        for key in shown:
            shown[key] += team["totals"].get(key, 0)
    if shown["non_usd_count"]:
        ws.cell(row=row, column=1, value=f"另有 {shown['non_usd_count']} 张非 USD 库存单未计入金额。")
        row += 1
    if shown["screenshot_import_count"]:
        ws.cell(row=row, column=1,
                value=f"{shown['screenshot_import_count']} 张小满截图导入的订单会把配件记成头发，配件金额可能偏低。")
        row += 1

    recon = report.get("reconciliation") or {}
    team_users = {member["user_id"] for team in teams for member in team["members"]}

    def _in_team(items):
        return [item for item in items if not team_key or item["sales_user_id"] in team_users]

    missing = _in_team(recon.get("missing", []))
    mismatch = _in_team(recon.get("amount_mismatch", []))
    types = _in_team(recon.get("type_mismatch", []))
    if not recon.get("available", True):
        row += 1
        ws.cell(row=row, column=1, value="和小满的核对暂时读不到数据，本表未附核对清单。")
    elif missing or mismatch or types:
        row += 1
        ws.cell(row=row, column=1, value="和小满对不上的库存单（月报按方舟数据计算）").font = Font(bold=True, size=12)
        row += 1
        if missing:
            ws.cell(row=row, column=1, value="小满里有、本表没算的库存单：").font = Font(bold=True)
            row += 1
            _row(ws, row, ("小满订单", "下单日期", "业务员", "小满金额", "说明"), bold=True, fill=_HEAD_FILL)
            row += 1
            for order in missing:
                reason = order["reason"] + (f"（{order['invoice_no']}）" if order.get("invoice_no") else "")
                _row(ws, row, [order["order_name"] or order["order_no"] or "", str(order["order_date"] or ""),
                               order["sales_name"], order["okki_amount"], reason], money_from=4)
                row += 1
            row += 1
        if mismatch:
            ws.cell(row=row, column=1, value="金额和小满不一致（差额 = 小满 − 方舟，不含手续费）：").font = Font(bold=True)
            row += 1
            _row(ws, row, ("发票号", "业务员", "小满金额", "方舟金额", "差额"), bold=True, fill=_HEAD_FILL)
            row += 1
            for order in mismatch:
                _row(ws, row, [order["invoice_no"], order["sales_name"], order["okki_amount"],
                               order["ark_amount"], order["difference"]], money_from=3)
                row += 1
            row += 1
        if types:
            ws.cell(row=row, column=1, value="计入本表、但小满里类型或状态不符：").font = Font(bold=True)
            row += 1
            _row(ws, row, ("发票号", "业务员", "小满情况"), bold=True, fill=_HEAD_FILL)
            row += 1
            for order in types:
                _row(ws, row, [order["invoice_no"], order["sales_name"], order["reason"]])
                row += 1

    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream
