"""Thermal label (TSPL/ZPL) payload generation and audited print job recording.

Print jobs are persisted inside the business transaction as `generated` (queued) without any
printer I/O. The warehouse print agent claims and prints them; see print_agent_service.

Label layout (50 mm x 30 mm, 203 dpi = 400 x 240 dots):
- Left three quarters: four text rows. Product labels: model + unit / size / color / batch number.
- Right quarter: the QR code, always black on white with a white quiet zone so scanners read it.
- Product models containing "B3" (any case) print reversed: the text area is black with white text.
"""

from decimal import Decimal, InvalidOperation
import re
import unicodedata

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


def _fit(text: str) -> tuple[list[str], int]:
    """Lines and font scale for one row. A row is 56 dots tall: one double-size line (48 dots) when it
    fits, else one normal line, else two normal lines (2 x 24 dots), truncated with '..' beyond that."""
    text = _plain(text)
    units = _width_units(text)
    if units * 24 <= TEXT_MAX_W:
        return [text], 2
    limit = TEXT_MAX_W // 12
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


def product_label_item(code: str, sku_meta: dict, quantity: int, batch_no: str | None = None) -> dict:
    """Four rows for a goods label. batch_no None = this print job's own inbound batch."""
    model = sku_meta.get("model") or sku_meta.get("product_name") or ""
    # The product's selling unit (e.g. 20g, 1g); a lot without a unit weight falls back to its grams.
    unit = _grams(sku_meta.get("weight_grams")) or (f"{quantity}g" if sku_meta.get("is_lot") else "")
    # Row one wraps to two lines at most; an over-long model is shortened so the unit always shows.
    room = 2 * (TEXT_MAX_W // 12) - 6 - (_width_units(unit) + 1 if unit else 0)
    model = _plain(model)
    if _width_units(model) > room:
        model = _cut(model, room - 2)[0] + ".."
    return {
        "code": code,
        "lines": [" ".join(part for part in (model, unit) if part), sku_meta.get("size") or "",
                  sku_meta.get("color") or "", batch_no],
        "inverse": is_inverse_model(model),
    }


def plain_label_item(code: str, *lines: str) -> dict:
    """Place codes and product cards: up to four free rows, never reversed."""
    rows = [*lines, "", "", "", ""][:4]
    return {"code": code, "lines": rows, "inverse": False}


def inbound_batch_no(job: StockLabelPrintJob) -> str:
    """Batch number shown on labels: Beijing inbound date + print batch id, e.g. 261210-41."""
    created = job.created_at or beijing_now()
    return f"{created:%y%m%d}-{job.id}"


def _rows(item: dict, batch_no: str) -> list[tuple[int, int, str]]:
    lines = (list(item.get("lines") or []) + ["", "", "", ""])[:4]
    if lines[3] is None:
        lines[3] = f"批次 {batch_no}"
    rows = []
    for top, line in zip(ROW_TOPS, lines):
        texts, scale = _fit(line or "")
        if scale == 2:
            rows.append((top + 4, 2, texts[0]))
        elif len(texts) == 1:
            rows.append((top + 16, 1, texts[0]))
        else:
            rows.extend([(top + 4, 1, texts[0]), (top + 28, 1, texts[1])])
    return [row for row in rows if row[2]]


def _tspl_label(item: dict, batch_no: str) -> list[str]:
    code = _escape_tspl(item["code"])
    cell = QR_CELL if len(code.encode()) <= QR_MAX_BYTES else 3
    out = ["SIZE 50 mm, 30 mm", "GAP 2 mm, 0 mm", "DIRECTION 1", "REFERENCE 0,0", "CLS"]
    for y, scale, text in _rows(item, batch_no):
        out.append(f'TEXT {TEXT_X},{y},"{FONT}",0,{scale},{scale},"{_escape_tspl(text)}"')
    if item.get("inverse"):
        # REVERSE flips what is already drawn in the area: white background + black text becomes the opposite.
        out.append(f"REVERSE 0,0,{TEXT_RIGHT},{LABEL_H}")
    out.append(f'QRCODE {QR_X},{QR_Y},M,{cell},A,0,"{code}"')
    out.append("PRINT 1,1")
    return out


def _zpl_label(item: dict, batch_no: str) -> list[str]:
    code = _escape_zpl(item["code"])
    cell = QR_CELL if len(code.encode()) <= QR_MAX_BYTES else 3
    out = ["^XA", "^CI28", f"^PW{LABEL_W}", f"^LL{LABEL_H}", "^LH0,0"]
    reverse = ""
    if item.get("inverse"):
        out.append(f"^FO0,0^GB{TEXT_RIGHT},{LABEL_H},{LABEL_H}^FS")
        reverse = "^FR"
    for y, scale, text in _rows(item, batch_no):
        out.append(f"^FO{TEXT_X},{y}{reverse}^A0N,{24 * scale},{12 * scale}^FD{_escape_zpl(text)}^FS")
    out.append(f"^FO{QR_X},{QR_Y - 10}^BQN,2,{cell}^FDMA,{code}^FS")
    out.append("^XZ")
    return out


def build_label_payload(items: list[dict], protocol: str = "TSPL", batch_no: str = "") -> str:
    """Build the TSPL or ZPL stream for 50 mm x 30 mm labels. Lines are joined with CRLF."""
    render = _zpl_label if (protocol or "TSPL").upper() == "ZPL" else _tspl_label
    lines: list[str] = []
    for item in items:
        lines.extend(render(item, batch_no))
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
) -> StockLabelPrintJob:
    """Persist the job first so its id can form the batch number printed on new goods labels."""
    job = StockLabelPrintJob(
        warehouse_id=warehouse_id,
        reason=reason,
        label_count=len(items),
        printer_name=(printer_name or "").strip() or None,
        protocol=(protocol or "TSPL").upper(),
        payload_text=None,
        status="generated",
        remark=remark,
        created_by=actor_id,
        created_at=beijing_now(),
    )
    db.add(job)
    db.flush()
    job.payload_text = build_label_payload(items, protocol=job.protocol, batch_no=inbound_batch_no(job))
    db.flush()
    return job


def print_job_dict(job: StockLabelPrintJob, *, include_payload: bool = False) -> dict:
    data = {
        "id": job.id,
        "warehouse_id": job.warehouse_id,
        "reason": job.reason,
        "label_count": job.label_count,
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
