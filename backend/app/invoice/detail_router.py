"""Read-only invoice panels and whole-scope navigation alerts."""
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session
from app.auth.dependencies import get_current_user, require_any_permission
from app.core.database import get_db
from app.core.response import ok
from app.core.time import beijing_now
from app.invoice import detail_access, detail_receipts, detail_outbounds, document_anomalies, read_authority, service

router = APIRouter()
logger = logging.getLogger(__name__)


def current_order_reader(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return read_authority.current_user(db, user, *detail_access.PERMISSIONS["order"])


@router.get("/invoices/{invoice_id}/editor-inventory", summary="Advisory stock and verified shipped quantities for invoice editing")
def editor_inventory(invoice_id: int, response: Response, db: Session = Depends(get_db),
                     user=Depends(current_order_reader)):
    from app.invoice import editor_inventory as inventory
    invoice = detail_access.get_order(db, invoice_id, user)
    if service.delegate_flags(invoice, detail_access.viewer_id(user), user)["delegate_read_only"]:
        raise HTTPException(404, "发票不存在")
    response.headers["Cache-Control"] = "private, no-store"
    return ok(inventory.read(db, invoice, user))


@router.get("/document-anomalies", summary="Scoped whole-domain document anomaly overview")
def anomalies(db: Session = Depends(get_db), user=Depends(get_current_user)):
    user = read_authority.current_user(db, user, *detail_access.PERMISSIONS["order"],
        *detail_access.PERMISSIONS["receipt"], *detail_access.PERMISSIONS["outbound"])
    return ok(document_anomalies.summary(db, user))


@router.get("/document-anomalies/outbound", summary="Scoped outbound problems behind the navigation warning")
def outbound_problems(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                      db: Session = Depends(get_db),
                      user=Depends(require_any_permission(*detail_access.PERMISSIONS["outbound"]))):
    try:
        return ok(document_anomalies.outbound_problems(db, user, page=page, page_size=page_size))
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("outbound problem list unavailable: %s", type(exc).__name__)
        print(f"[invoice_detail] outbound problem list unavailable: {type(exc).__name__}", flush=True)
        raise HTTPException(503, "出库问题暂时无法核验，请稍后重试；不能据此判断问题已解决") from exc


@router.get("/invoices/{invoice_id}/related-detail", summary="Saved invoice snapshot for the read-only viewer")
def header(invoice_id: int, db: Session = Depends(get_db), user=Depends(current_order_reader)):
    invoice = detail_access.get_order(db, invoice_id, user)
    # Do not include the converted receipt draft or editor-only fund snapshots.
    flags = service.delegate_flags(invoice, detail_access.viewer_id(user), user)
    data = service.serialize_order_detail(invoice, flags)
    document_anomalies.annotate(db, user, [data])
    return ok({"order": data, "checked_at": beijing_now()})


def panel(db, user, identity, reader):
    invoice = detail_access.get_order(db, identity, user)
    try:
        data = reader(db, invoice, user)
        db.commit()  # Persist only existing OAuth/index read-cache housekeeping.
    except HTTPException as exc:
        db.rollback()
        if exc.status_code not in (403, 404, 422):
            raise
        data = {"state": "restricted", "message": "相关单据不在当前查看权限或归属范围内", "items": [], "summary": None, "checked_at": None}
    except Exception as exc:
        db.rollback()
        logger.warning("invoice related panel failed invoice=%s: %s", identity, type(exc).__name__)
        print(f"[invoice_detail] related panel failed invoice={identity}: {type(exc).__name__}", flush=True)
        data = {"state": "unverified", "message": "关联单据核验失败，请重试", "items": [], "summary": None, "checked_at": None}
    return ok(data)


@router.get("/invoices/{invoice_id}/related-detail/receipts", summary="Scoped verified invoice funds and receipt documents")
def receipts(invoice_id: int, refresh: bool = False, db: Session = Depends(get_db), user=Depends(current_order_reader)):
    return panel(db, user, invoice_id, lambda db, invoice, user: detail_receipts.read(db, invoice, user, refresh=refresh))


@router.get("/invoices/{invoice_id}/related-detail/outbounds", summary="Scoped verified actual outbound quantities and related documents")
def outbounds(invoice_id: int, db: Session = Depends(get_db), user=Depends(current_order_reader)):
    return panel(db, user, invoice_id, detail_outbounds.read)
