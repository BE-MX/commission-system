"""Stock label snapshots for Ark Print and historical thermal formats.

Print jobs are persisted inside the business transaction as `generated` (queued) without any
printer I/O. Ark Print claims PDF tickets through invoice_shipping.warehouse_queue.

Label layout (50 mm x 30 mm, 203 dpi = 400 x 240 dots):
- Left three quarters: four text rows. Product labels: model + unit / size / color / batch number.
- Right quarter: the QR code, always black on white with a white quiet zone so scanners read it.
- Product models containing "B3" (any case) print reversed: the text area is black with white text.
"""

from decimal import Decimal, InvalidOperation
import json
import re
from typing import NamedTuple
import unicodedata

import qrcode
from sqlalchemy.orm import Session

from app.core.time import beijing_now
from app.qr_inventory.models import StockLabelPrintJob
from app.qr_inventory.print_agent_service import display_status, job_status_dict

LABEL_W, LABEL_H = 400, 240          # dots at 203 dpi (8 dots/mm)
TEXT_RIGHT = 296                     # text area 0..296; reversed area ends here (3-module quiet zone)
TEXT_X = 12
TEXT_MAX_W = TEXT_RIGHT - TEXT_X - 8
ROW_TOPS = (8, 64, 120, 176)         # four 56-dot rows
QR_X, QR_Y, QR_CELL = 308, 78, 4     # version 1 QR = 21 modules x 4 dots = 84 dots, vertically centred
QR_MAX_BYTES = 14                    # version 1, error correction M
FONT = "TSS24.BF2"                   # 24-dot GB2312 font; ASCII glyphs are 12 dots wide
INVERSE_MARK = "b3"

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _plain(text) -> str:
    # Control characters (CR, LF, tab...) would break a RAW command line on the printer.
    return _CONTROL.sub(" ", str(text or "")).strip()


def _escape_tspl(text: str) -> str:
    return _plain(text).replace('"', "'")


def _escape_zpl(text: str) -> str:
    return _plain(text).replace("^", " ").replace("~", " ")


def _width_units(text: str) -> int:
    """Width in half-width units for the GB2312 printer font: ASCII = 1; CJK, full-width and
    ambiguous punctuation such as “ ” （ ） = 2."""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F", "A") else 1 for ch in text)


def _cut(text: str, limit: int, prefer_break: bool = True) -> tuple[str, str]:
    """Split text so the head fits `limit` units; prefer breaking at a space or before a bracket."""
    head, used = "", 0
    for index, ch in enumerate(text):
        w = _width_units(ch)
        if used + w > limit and not prefer_break:
            return head, text[index:].strip()
        if used + w > limit:
            # Prefer breaking at a space or before an opening bracket, never mid-number.
            cut = max(head.rfind(" "), head.rfind("（"), head.rfind("("))
            if cut > 0 and _width_units(head[:cut]) >= limit // 2:
                return head[:cut].strip(), (head[cut:] + text[index:]).strip()
            return head, text[index:].strip()
        head, used = head + ch, used + w
    return head, ""


def _fit(text: str, width: int = TEXT_MAX_W) -> tuple[list[str], int]:
    """Lines and font scale for one row. A row is 56 dots tall: one double-size line (48 dots) when it
    fits, else one normal line, else two normal lines (2 x 24 dots), truncated with '..' beyond that."""
    text = _plain(text)
    units = _width_units(text)
    if units * 24 <= width:
        return [text], 2
    limit = width // 12
    if units <= limit:
        return [text], 1
    first, rest = _cut(text, limit)
    if _width_units(rest) > limit:
        # A tidy break would push text off the second line; fill the first line completely instead.
        first, rest = _cut(text, limit, prefer_break=False)
    if _width_units(rest) > limit:
        rest = _cut(rest, limit - 2)[0] + ".."
    return [first, rest], 1


def is_inverse_model(model: str | None) -> bool:
    return INVERSE_MARK in (model or "").lower()


def _grams(value) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ""
    text = format(number.normalize(), "f")
    return f"{text}g" if number > 0 else ""


class _PdfQrLayout(NamedTuple):
    qr: qrcode.QRCode
    cell: int
    x: int
    text_right: int


def _pdf_qr_layout(code: str) -> _PdfQrLayout:
    # Use the encoder's actual segmentation without rasterizing during job creation.
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
    qr.add_data(code)
    modules = 17 + 4 * qr.best_fit()
    # Preserve the old size budget (including two four-module margins) for location labels.
    cell = min(3 if code.startswith("ARK-LOT:") else 4, 150 // (modules + 8))
    if cell < 3:
        raise ValueError("二维码过长，请核对批次码")
    x = LABEL_W - 8 - modules * cell
    return _PdfQrLayout(qr, cell, x, x - 4 * cell)


def product_label_item(code: str, sku_meta: dict, *, batch_no: str) -> dict:
    """Four rows for a production LOT label."""
    model = sku_meta.get("model") or sku_meta.get("product_name") or ""
    # Retired: f"{quantity}g" if sku_meta.get("is_lot") else ""
    # A reusable LOT label always shows the SKU selling unit, never a stock quantity.
    unit = _grams(sku_meta.get("weight_grams")) or sku_meta.get("unit_label") or ""
    # Row one wraps to two lines at most; an over-long model is shortened so the unit always shows.
    # LOT labels are PDF-only (lot_inventory.stock.print_lot); size truncation to the PDF text area.
    text_width = _pdf_qr_layout(code).text_right - TEXT_X - 8
    room = 2 * (text_width // 12) - 6 - (_width_units(unit) + 1 if unit else 0)
    inverse = is_inverse_model(model)
    model = _plain(model)
    if _width_units(model) > room:
        model = _cut(model, room - 2)[0] + ".."
    return {
        "code": code,
        "lines": [" ".join(part for part in (model, unit) if part), sku_meta.get("size") or "",
                  sku_meta.get("color") or "", batch_no],
        "inverse": inverse,
    }


def plain_label_item(code: str, *lines: str) -> dict:
    """Location labels: up to four free rows, never reversed."""
    rows = [*lines, "", "", "", ""][:4]
    return {"code": code, "lines": rows, "inverse": False}


# def inbound_batch_no(job: StockLabelPrintJob) -> str:
#     """Batch number shown on labels: Beijing inbound date + print batch id, e.g. 261210-41."""
#     created = job.created_at or beijing_now()
#     return f"{created:%y%m%d}-{job.id}"


def _rows(item: dict, text_right: int = TEXT_RIGHT) -> list[tuple[int, int, str]]:
    lines = (list(item.get("lines") or []) + ["", "", "", ""])[:4]
    # Retired: the old fourth line contained a print-job number.
    # if lines[3] is None:
    #     lines[3] = f"批次 {batch_no}"
    rows = []
    for top, line in zip(ROW_TOPS, lines):
        texts, scale = _fit(line or "", text_right - TEXT_X - 8)
        if scale == 2:
            rows.append((top + 4, 2, texts[0]))
        elif len(texts) == 1:
            rows.append((top + 16, 1, texts[0]))
        else:
            rows.extend([(top + 4, 1, texts[0]), (top + 28, 1, texts[1])])
    return [row for row in rows if row[2]]


def _qr_layout(code: str) -> tuple[int, int, int, int]:
    if not code.startswith("ARK-LOT:"):
        return QR_X, QR_Y, QR_CELL if len(code.encode()) <= QR_MAX_BYTES else 3, TEXT_RIGHT
    # Worst-case QR byte capacity at M, independent of the printer's auto segmenter.
    capacity = (14, 26, 42, 62, 84, 106)
    version = next(i for i, maximum in enumerate(capacity, 1) if len(code.encode()) <= maximum)
    cell = 3
    extent = (17 + 4 * version) * cell
    right_quiet = 4 * cell
    x = LABEL_W - extent - right_quiet
    return x, (LABEL_H - extent) // 2, cell, x - right_quiet


def _tspl_label(item: dict) -> list[str]:
    code = _escape_tspl(item["code"])
    x, y_qr, cell, text_right = _qr_layout(code)
    out = ["SIZE 50 mm, 30 mm", "GAP 2 mm, 0 mm", "DIRECTION 1", "REFERENCE 0,0", "CLS"]
    for y, scale, text in _rows(item, text_right):
        out.append(f'TEXT {TEXT_X},{y},"{FONT}",0,{scale},{scale},"{_escape_tspl(text)}"')
    if item.get("inverse"):
        # REVERSE flips what is already drawn in the area: white background + black text becomes the opposite.
        out.append(f"REVERSE 0,0,{text_right},{LABEL_H}")
    out.append(f'QRCODE {x},{y_qr},M,{cell},A,0,"{code}"')
    out.append("PRINT 1,1")
    return out


def _zpl_label(item: dict) -> list[str]:
    code = _escape_zpl(item["code"])
    x, y_qr, cell, text_right = _qr_layout(code)
    out = ["^XA", "^CI28", f"^PW{LABEL_W}", f"^LL{LABEL_H}", "^LH0,0"]
    reverse = ""
    if item.get("inverse"):
        out.append(f"^FO0,0^GB{text_right},{LABEL_H},{LABEL_H}^FS")
        reverse = "^FR"
    for y, scale, text in _rows(item, text_right):
        out.append(f"^FO{TEXT_X},{y}{reverse}^A0N,{24 * scale},{12 * scale}^FD{_escape_zpl(text)}^FS")
    out.append(f"^FO{x},{y_qr - 10}^BQN,2,{cell}^FDMA,{code}^FS")
    out.append("^XZ")
    return out


def build_label_payload(items: list[dict], protocol: str = "TSPL") -> str:
    """Build the TSPL or ZPL stream for 50 mm x 30 mm labels. Lines are joined with CRLF."""
    render = _zpl_label if (protocol or "TSPL").upper() == "ZPL" else _tspl_label
    lines: list[str] = []
    for item in items:
        lines.extend(render(item))
    return "\r\n".join(lines) + "\r\n"


def create_print_job(
    db: Session,
    *,
    warehouse_id: int,
    reason: str,
    items: list[dict],
    printer_name: str | None,
    protocol: str,
    actor_id: int | None,
    remark: str | None = None,
    lot_id: int | None = None,
    request_key: str | None = None,
) -> StockLabelPrintJob:
    """Queue only shelf codes or signed production-batch labels."""
    if reason == "place" and lot_id is None:
        prefix = "P-"
    elif reason == "lot_label" and lot_id is not None:
        prefix = "ARK-LOT:"
    else:
        raise ValueError("仅支持仓位码和生产批次标签")
    if not items or any(not item["code"].startswith(prefix) for item in items):
        raise ValueError("标签内容与打印用途不一致")
    if protocol == "PDF" and (len(items) > 500 or any(len(item["code"].encode()) > 102 for item in items)):
        raise ValueError("请核对标签码和打印张数")
    job = StockLabelPrintJob(
        warehouse_id=warehouse_id,
        reason=reason,
        label_count=len(items),
        lot_id=lot_id,
        copies=len(items) if lot_id is not None else None,
        request_key=request_key,
        printer_name=(printer_name or "").strip() or None,
        protocol=(protocol or "TSPL").upper(),
        payload_text=(json.dumps(items, ensure_ascii=False, separators=(",", ":"))
                      if protocol == "PDF" else build_label_payload(items, protocol=protocol)),
        status="generated",
        remark=remark,
        created_by=actor_id,
        created_at=beijing_now(),
    )
    db.add(job)
    db.flush()
    if job.protocol == "PDF":
        from app.invoice_shipping.warehouse_queue import enqueue
        enqueue(db, job)
    return job


def print_job_dict(job: StockLabelPrintJob, *, include_payload: bool = False) -> dict:
    data = {
        "id": job.id,
        "warehouse_id": job.warehouse_id,
        "reason": job.reason,
        "label_count": job.label_count,
        "delivered_count": job.delivered_count or 0,
        "printer_name": job.printer_name,
        "protocol": job.protocol,
        "status": display_status(job),
        "attempt_count": job.attempt_count or 0,
        "retryable": job_status_dict(job)["retryable"],
        "last_error": job.last_error,
        "remark": job.remark,
        "created_by": job.created_by,
        "created_at": job.created_at,
    }
    if include_payload:
        data["payload_text"] = job.payload_text
    return data
