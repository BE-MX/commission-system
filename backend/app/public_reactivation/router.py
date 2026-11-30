"""公海激活工作台接口：统一信封，权限走 public_reactivation:read / write。"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import require_any_permission, require_permission
from app.core.database import get_db
from app.core.response import ok, page_result
from app.public_reactivation import service


router = APIRouter()
READ_PERMISSIONS = ("public_reactivation:read", "public_reactivation:write")
WRITE_PERMISSIONS = ("public_reactivation:write",)


class EnrollIn(BaseModel):
    batch_id: int = Field(..., ge=1)
    customer_id: int = Field(..., ge=1)


class SequenceIn(BaseModel):
    start_date: date


class ApproveIn(BaseModel):
    content: str = Field(..., max_length=service.CONTENT_MAX_CHARS * 2)


class CheckInIn(BaseModel):
    note: str | None = Field(None, max_length=service.NOTE_MAX_CHARS * 2)


def _user_id(payload: dict) -> int:
    try:
        value = int(payload.get("sub"))
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token格式错误") from None
    if value <= 0:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token格式错误")
    return value


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.ReactivationNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except service.ReactivationForbidden as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except service.ReactivationConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


def _iso(value):
    return value.isoformat() if value is not None else None


def _item_out(row) -> dict:
    return {
        "id": row.id,
        "batch_id": row.batch_id,
        "customer_id": row.customer_id,
        "owner_user_id": row.owner_user_id,
        "status": row.status,
        "sequence_started_on": _iso(row.sequence_started_on),
        "claim_assignment_id": row.claim_assignment_id,
        "upgraded_at": _iso(row.upgraded_at),
    }


def _step_out(row) -> dict:
    return {
        "id": row.id,
        "step_no": row.step_no,
        "planned_date": _iso(row.planned_date),
        "status": row.status,
        "content": row.content,
        "approved_at": _iso(row.approved_at),
        "checked_in_at": _iso(row.checked_in_at),
    }


def list_items(
    batch_id: int | None = Query(None, ge=1),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*READ_PERMISSIONS)),
):
    rows, total = _call(
        service.list_items, db, actor_id=_user_id(user), batch_id=batch_id,
        status=status_filter, page=page, page_size=page_size,
    )
    return ok(page_result([_item_out(row) for row in rows], total, page, page_size))


def list_batches(
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*READ_PERMISSIONS)),
):
    return ok({"items": _call(service.list_completed_batches, db)})


def list_batch_members(
    batch_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*READ_PERMISSIONS)),
):
    return ok({"items": _call(service.batch_members, db, batch_id=batch_id, actor_id=_user_id(user))})


def get_overview(
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*READ_PERMISSIONS)),
):
    return ok(_call(service.overview, db, actor_id=_user_id(user)))


def get_item(
    item_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*READ_PERMISSIONS)),
):
    row, steps = _call(service.get_item, db, item_id=item_id, actor_id=_user_id(user))
    return ok({**_item_out(row), "steps": [_step_out(step) for step in steps]})


def enroll_item(
    payload: EnrollIn,
    db: Session = Depends(get_db),
    user=Depends(require_permission(WRITE_PERMISSIONS[0])),
):
    row = _call(service.enroll, db, batch_id=payload.batch_id, customer_id=payload.customer_id, actor_id=_user_id(user))
    db.commit()
    return ok(_item_out(row))


def start_sequence(
    item_id: int,
    payload: SequenceIn,
    db: Session = Depends(get_db),
    user=Depends(require_permission(WRITE_PERMISSIONS[0])),
):
    row = _call(service.start_sequence, db, item_id=item_id, actor_id=_user_id(user), start_date=payload.start_date)
    db.commit()
    return ok(_item_out(row))


def approve_step(
    step_id: int,
    payload: ApproveIn,
    db: Session = Depends(get_db),
    user=Depends(require_permission(WRITE_PERMISSIONS[0])),
):
    row = _call(service.approve_step, db, step_id=step_id, actor_id=_user_id(user), content=payload.content)
    db.commit()
    return ok(_step_out(row))


def check_in_step(
    step_id: int,
    payload: CheckInIn,
    db: Session = Depends(get_db),
    user=Depends(require_permission(WRITE_PERMISSIONS[0])),
):
    row = _call(service.check_in, db, step_id=step_id, actor_id=_user_id(user), note=payload.note)
    db.commit()
    return ok(_step_out(row))


def upgrade_item(
    item_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_permission(WRITE_PERMISSIONS[0])),
):
    row = _call(service.upgrade, db, item_id=item_id, actor_id=_user_id(user))
    db.commit()
    return ok(_item_out(row))


class QualifyIn(BaseModel):
    decision_request_key: str = Field(..., min_length=8, max_length=64)
    reason_text: str | None = Field(None, max_length=service.NOTE_MAX_CHARS * 2)


QUALIFY_PERMISSION = "sales_automation:admin"


def record_qualification(
    item_id: int,
    payload: QualifyIn,
    db: Session = Depends(get_db),
    user=Depends(require_permission(QUALIFY_PERMISSION)),
):
    _call(
        service.record_manual_qualification, db, item_id=item_id, actor_id=_user_id(user),
        decision_request_key=payload.decision_request_key, reason_text=payload.reason_text,
    )
    db.commit()
    # 复核人不一定是条目负责人，因此不返回条目详情，只返回结论。
    return ok({"item_id": item_id, "qualification": "approved"})


router.add_api_route("/overview", get_overview, methods=["GET"])
router.add_api_route("/batches", list_batches, methods=["GET"])
router.add_api_route("/batches/{batch_id}/members", list_batch_members, methods=["GET"])
router.add_api_route("/items", list_items, methods=["GET"])
router.add_api_route("/items/{item_id}/qualify", record_qualification, methods=["POST"])
router.add_api_route("/items/{item_id}", get_item, methods=["GET"])
router.add_api_route("/items", enroll_item, methods=["POST"])
router.add_api_route("/items/{item_id}/sequence", start_sequence, methods=["POST"])
router.add_api_route("/steps/{step_id}/approve", approve_step, methods=["POST"])
router.add_api_route("/steps/{step_id}/check-in", check_in_step, methods=["POST"])
router.add_api_route("/items/{item_id}/upgrade", upgrade_item, methods=["POST"])
