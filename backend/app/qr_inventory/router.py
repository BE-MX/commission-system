"""QR-label warehouse inventory HTTP endpoints with live DB authority checks."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import require_any_permission, require_permission
from app.core.database import get_db
from app.core.response import ok
from app.invoice.native_authority import require_write
from app.invoice.read_authority import current_user as read_current_user
from app.qr_inventory import count_service, print_agent_service, service
from app.qr_inventory.schemas import (
    CountDecisionRequest,
    CountSubmitRequest,
    GateVerifyRequest,
    InboundConfirmRequest,
    InboundPrintRequest,
    OpeningCommitRequest,
    OutboundCommitRequest,
    PlaceCreate,
    PrintJobRetry,
    ReprintRequest,
    SkuCardCreate,
    TransferCommitRequest,
)

router = APIRouter()
logger = logging.getLogger(__name__)
SCANNER_READ_PERMS = ("inventory:read", "inventory:write", "inventory:admin")


def _write(db: Session, operation):
    try:
        result = operation()
        db.commit()
        return ok(result)
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        logger.warning("QR inventory command rejected: %s", exc)
        print(f"QR inventory command rejected: {exc}", flush=True)
        raise HTTPException(
            409,
            str(exc) if isinstance(exc, ValueError) else "扫码库存状态冲突，请刷新后重试",
        ) from exc
    except Exception:
        db.rollback()
        logger.exception("QR inventory command failed")
        print("QR inventory command failed; transaction rolled back", flush=True)
        raise


@router.get("/status")
def qr_status(
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(service.get_qr_status(db))


@router.get("/resolve")
def resolve_code(
    code: str = Query(..., min_length=1, max_length=64),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    live_user = read_current_user(db, user, *SCANNER_READ_PERMS)
    if code.strip().upper().startswith("O-"):
        roles = live_user.get("roles") or []
        perms = set(live_user.get("permissions") or [])
        if "super_admin" not in roles and not perms.intersection({"invoice:read", "inventory:write", "inventory:admin"}):
            raise HTTPException(403, "当前账号无权载入订单拣货明细")
    try:
        return ok(service.resolve_code(db, code))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/places")
def list_places(
    warehouse_id: int | None = Query(None, gt=0),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(service.list_places(db, warehouse_id=warehouse_id))


@router.post("/places")
def create_place(
    body: PlaceCreate,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:admin")),
):
    user = require_write(db, user, "inventory:admin")
    return _write(db, lambda: service.create_place(db, body, actor_id=int(user["sub"])))


@router.get("/sku-cards")
def list_sku_cards(
    warehouse_id: int | None = Query(None, gt=0),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(service.list_sku_cards(db, warehouse_id=warehouse_id))


@router.post("/sku-cards")
def create_sku_card(
    body: SkuCardCreate,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:print")),
):
    user = require_write(db, user, "inventory:print")
    return _write(db, lambda: service.create_or_get_sku_card(db, body, actor_id=int(user["sub"])))


@router.get("/labels")
def list_labels(
    warehouse_id: int | None = Query(None, gt=0),
    kind: str | None = Query(None),
    status: str | None = Query(None),
    place_id: int | None = Query(None, gt=0),
    sku_id: int | None = Query(None, gt=0),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(
        service.list_labels(
            db,
            warehouse_id=warehouse_id,
            kind=kind,
            status=status,
            place_id=place_id,
            sku_id=sku_id,
            limit=limit,
            offset=offset,
        )
    )


@router.post("/inbound/print")
def inbound_print(
    body: InboundPrintRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:print")),
):
    user = require_write(db, user, "inventory:print")
    return _write(db, lambda: service.inbound_print(db, body, actor_id=int(user["sub"])))


@router.post("/inbound/confirm")
def inbound_confirm(
    body: InboundConfirmRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:write")),
):
    user = require_write(db, user, "inventory:write")
    return _write(db, lambda: service.inbound_confirm(db, body, actor_id=int(user["sub"])))


@router.post("/outbound/commit")
def outbound_commit(
    body: OutboundCommitRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:write")),
):
    user = require_write(db, user, "inventory:write")
    return _write(db, lambda: service.outbound_commit(db, body, actor_id=int(user["sub"])))


@router.post("/transfer/commit")
def transfer_commit(
    body: TransferCommitRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:write")),
):
    user = require_write(db, user, "inventory:write")
    return _write(db, lambda: service.transfer_commit(db, body, actor_id=int(user["sub"])))


@router.post("/reprint")
def reprint_replace(
    body: ReprintRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:print")),
):
    user = require_write(db, user, "inventory:print")
    return _write(db, lambda: service.reprint_replace(db, body, actor_id=int(user["sub"])))


@router.post("/gate/verify")
def gate_verify(
    body: GateVerifyRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:write")),
):
    user = require_write(db, user, "inventory:write")
    return _write(db, lambda: service.gate_verify(db, body.code, actor_id=int(user["sub"])))


@router.get("/counts")
def list_counts(
    warehouse_id: int | None = Query(None, gt=0),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(count_service.list_counts(db, warehouse_id=warehouse_id, status=status, limit=limit))


@router.post("/counts")
def submit_count(
    body: CountSubmitRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:write")),
):
    user = require_write(db, user, "inventory:write")
    return _write(db, lambda: count_service.submit_blind_count(db, body, actor_id=int(user["sub"])))


@router.post("/counts/{count_id}/decision")
def decide_count(
    count_id: int,
    body: CountDecisionRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:admin")),
):
    user = require_write(db, user, "inventory:admin")
    return _write(db, lambda: count_service.decide_blind_count(db, count_id, body, actor_id=int(user["sub"])))


@router.post("/opening")
def opening_commit(
    body: OpeningCommitRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:admin")),
):
    user = require_write(db, user, "inventory:admin")
    return _write(db, lambda: count_service.opening_commit(db, body, actor_id=int(user["sub"])))


@router.get("/print-jobs")
def list_print_jobs(
    warehouse_id: int | None = Query(None, gt=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(service.list_print_jobs(db, warehouse_id=warehouse_id, limit=limit))


@router.get("/print-jobs/{job_id}")
def get_print_job(
    job_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    try:
        return ok(print_agent_service.get_job_status(db, job_id))
    except LookupError as exc:
        logger.warning("Print job %s not found", job_id)
        print(f"Print job {job_id} not found", flush=True)
        raise HTTPException(404, str(exc)) from exc


@router.post("/print-jobs/{job_id}/retry")
def retry_print_job(
    job_id: int,
    body: PrintJobRetry,
    db: Session = Depends(get_db),
    user=Depends(require_permission("inventory:print")),
):
    user = require_write(db, user, "inventory:print")

    def operation():
        try:
            return print_agent_service.requeue_job(db, job_id, body)
        except LookupError as exc:
            raise ValueError(str(exc)) from exc

    return _write(db, operation)


@router.get("/printer-status")
def get_printer_status(
    warehouse_id: int = Query(..., gt=0),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(print_agent_service.printer_status(db, warehouse_id))


@router.get("/invariants")
def check_invariants(
    warehouse_id: int = Query(..., gt=0),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*SCANNER_READ_PERMS)),
):
    read_current_user(db, user, *SCANNER_READ_PERMS)
    return ok(service.check_invariants(db, warehouse_id))
