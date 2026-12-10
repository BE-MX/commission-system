"""Thermal label (TSPL/ZPL) payload generation and audited print job recording.

Print jobs are persisted inside the business transaction as `generated` (queued) without any
printer I/O. The warehouse print agent claims and prints them; see print_agent_service.
"""

import re

from sqlalchemy.orm import Session

from app.qr_inventory.models import StockLabelPrintJob
from app.qr_inventory.print_agent_service import display_status, job_status_dict


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _plain(text: str) -> str:
    # Control characters (CR, LF, tab...) would break a RAW command line on the printer.
    return _CONTROL.sub(" ", text or "")


def _escape_tspl(text: str) -> str:
    return _plain(text).replace('"', "'").strip()


def _escape_zpl(text: str) -> str:
    return _plain(text).replace("^", " ").replace("~", " ").strip()


def build_label_payload(items: list[dict], protocol: str = "TSPL") -> str:
    """Build thermal-transfer TSPL or ZPL print stream for 50mm x 30mm ribbon labels."""
    proto = (protocol or "TSPL").upper()
    chunks: list[str] = []
    for item in items:
        code = item["code"]
        title = item.get("title", "")[:32]
        subtitle = item.get("subtitle", "")[:36]
        if proto == "ZPL":
            chunks.append(
                "\r\n".join([
                    "^XA",
                    "^PW400",
                    "^LL240",
                    f"^FO20,24^BQN,2,5^FDLA,{_escape_zpl(code)}^FS",
                    f"^FO155,34^A0N,26,26^FD{_escape_zpl(title)}^FS",
                    f"^FO155,74^A0N,20,20^FD{_escape_zpl(subtitle)}^FS",
                    f"^FO155,112^A0N,18,18^FD{_escape_zpl(code)}^FS",
                    "^XZ",
                ])
            )
        else:
            chunks.append(
                "\r\n".join([
                    "SIZE 50 mm, 30 mm",
                    "GAP 2 mm, 0 mm",
                    "DIRECTION 1",
                    "CLS",
                    f'QRCODE 20,24,M,4,A,0,"{_escape_tspl(code)}"',
                    f'TEXT 155,28,"TSS24.BF2",0,1,1,"{_escape_tspl(title)}"',
                    f'TEXT 155,68,"TSS24.BF2",0,1,1,"{_escape_tspl(subtitle)}"',
                    f'TEXT 155,112,"2",0,1,1,"{_escape_tspl(code)}"',
                    "PRINT 1,1",
                ])
            )
    return "\r\n".join(chunks) + "\r\n"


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
    payload = build_label_payload(items, protocol=protocol)
    job = StockLabelPrintJob(
        warehouse_id=warehouse_id,
        reason=reason,
        label_count=len(items),
        printer_name=(printer_name or "").strip() or None,
        protocol=(protocol or "TSPL").upper(),
        payload_text=payload,
        status="generated",
        remark=remark,
        created_by=actor_id,
    )
    db.add(job)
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
