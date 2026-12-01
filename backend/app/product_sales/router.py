"""产品风向标、历史品名映射和销量可信度接口。"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import require_any_permission, require_permission
from app.auth.service import get_live_user_authorization
from app.core.database import get_db
from app.core.response import ok
from app.core.time import beijing_today
from app.product_sales import cockpit_service, insight_service, radar_service, service
from app.product_sales.models import MAPPING_STATUSES
from app.product_sales.schemas import InsightRequest, MappingSaveRequest

router = APIRouter()
READ_PERMISSION = "product_sales:read"
TREND_PERMISSION = "product_sales_trend:read"
ADMIN_PERMISSION = "product_sales:admin"
RADAR_PERMISSIONS = (READ_PERMISSION, TREND_PERMISSION)


def _user_id(user: dict) -> int:
    try:
        value = int(user.get("sub"))
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token格式错误") from None
    if value <= 0:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token格式错误")
    return value


@router.get("/mappings")
def list_mappings(
    status_filter: str | None = Query(None, alias="status"),
    keyword: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _user=Depends(require_permission(ADMIN_PERMISSION)),
):
    if status_filter and status_filter not in MAPPING_STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "状态无效")
    return ok(service.list_mappings(db, status_filter, keyword, page, page_size))


@router.post("/mappings/refresh")
def refresh_mappings(
    db: Session = Depends(get_db),
    _user=Depends(require_permission(ADMIN_PERMISSION)),
):
    return ok(service.refresh_mappings(db))


@router.put("/mappings")
def save_mappings(
    payload: MappingSaveRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission(ADMIN_PERMISSION)),
):
    items = [item.model_dump() for item in payload.items]
    return ok(service.save_mappings(db, _user_id(user), items))


@router.get("/models")
def current_models(
    db: Session = Depends(get_db),
    _user=Depends(require_permission(ADMIN_PERMISSION)),
):
    return ok(service.current_models(db))


@router.get("/coverage")
def coverage(
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    _user=Depends(require_permission(ADMIN_PERMISSION)),
):
    end = date_to or beijing_today()
    start = date_from or service.HISTORY_START
    if start > end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "开始日期不能晚于结束日期")
    return ok(service.coverage(db, start, end))


def _share(db: Session, user: dict, user_id: str | None, team: str | None) -> radar_service.ShareScope:
    return radar_service.resolve_share_scope(db, user, user_id, team)


def _current_radar_user(db: Session, user: dict, *required: str) -> dict:
    roles, permissions = get_live_user_authorization(db, _user_id(user))
    if "super_admin" not in roles and not set(required).intersection(permissions):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "当前账号无权查看此产品风向标视图")
    return {**user, "roles": roles, "permissions": permissions}


@router.get("/radar")
def radar(
    grade: str = Query("B1", max_length=8),
    dims: list[str] | None = Query(None),
    window: int = Query(90),
    user_id: str | None = Query(None, max_length=64),
    team: str | None = Query(None, max_length=100),
    db: Session = Depends(get_db),
    user=Depends(require_permission(READ_PERMISSION)),
):
    user = _current_radar_user(db, user, READ_PERMISSION)
    share = _share(db, user, user_id, team)
    data = radar_service.get_radar(db, share, grade, dims, window, service.mapping_version(db))
    data["insight"] = insight_service.latest_grade_insight(
        db, data["grade"], window, data["window"]["current"][1], service.persistent_mapping_version(db),
    )
    return ok(data)


@router.get("/radar/cockpit")
def radar_cockpit(
    grade: str = Query("ALL", max_length=8),
    dim: str = Query("sku", max_length=16),
    window: int = Query(90),
    user_id: str | None = Query(None, max_length=64),
    team: str | None = Query(None, max_length=100),
    only_mine: bool = Query(False),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*RADAR_PERMISSIONS)),
):
    user = _current_radar_user(db, user, *RADAR_PERMISSIONS)
    share = _share(db, user, user_id, team)
    perms = set(user.get("permissions") or [])
    is_super_admin = "super_admin" in user["roles"]
    can_view_selection = is_super_admin or READ_PERMISSION in perms
    can_view_trend = is_super_admin or TREND_PERMISSION in perms
    can_view_stock = can_view_trend and (is_super_admin or "stock:read" in perms)
    data = cockpit_service.get_cockpit(
        db, share, can_view_stock, grade, dim, window, only_mine, service.mapping_version(db),
        can_view_selection=can_view_selection, can_view_trend=can_view_trend,
    )
    if grade != "ALL":
        data["insight"] = insight_service.latest_grade_insight(
            db, data["grade"], window, data["window"]["current"][1], service.persistent_mapping_version(db),
        )
    else:
        data["insight"] = None
    return ok(data)


@router.get("/radar/segment")
def radar_segment(
    segment_type: str = Query(..., max_length=16),
    segment_value: str = Query(..., max_length=100),
    grade: str = Query("ALL", max_length=8),
    dim: str = Query("color", max_length=16),
    window: int = Query(90),
    user_id: str | None = Query(None, max_length=64),
    team: str | None = Query(None, max_length=100),
    only_mine: bool = Query(False),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*RADAR_PERMISSIONS)),
):
    user = _current_radar_user(db, user, *RADAR_PERMISSIONS)
    share = _share(db, user, user_id, team)
    return ok(cockpit_service.get_segment_detail(
        db, share, segment_type, segment_value, grade, dim, window, only_mine, service.mapping_version(db),
    ))


@router.get("/radar/stock-cell")
def radar_stock_cell(
    cell: str = Query(..., max_length=4),
    grade: str = Query("ALL", max_length=8),
    window: int = Query(90),
    db: Session = Depends(get_db),
    user=Depends(require_permission(TREND_PERMISSION)),
    _stock_user=Depends(require_permission("stock:read")),
):
    user = _current_radar_user(db, user, TREND_PERMISSION)
    if "super_admin" not in user["roles"] and "stock:read" not in user["permissions"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "当前账号无权查看备货分层明细")
    return ok(cockpit_service.get_stock_cell_detail(
        db, cell, grade, window, service.mapping_version(db),
    ))


@router.get("/radar/item")
def radar_item(
    grade: str = Query(..., max_length=8),
    spec: str | None = Query(None, max_length=200),
    color: str | None = Query(None, max_length=100),
    size: str | None = Query(None, max_length=50),
    window: int = Query(90),
    user_id: str | None = Query(None, max_length=64),
    team: str | None = Query(None, max_length=100),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*RADAR_PERMISSIONS)),
):
    user = _current_radar_user(db, user, *RADAR_PERMISSIONS)
    share = _share(db, user, user_id, team)
    values = {"spec": spec, "color": color, "size": size}
    return ok(radar_service.get_item_detail(db, share, grade, values, window, service.mapping_version(db)))


@router.get("/radar/scopes")
def radar_scopes(
    window: int = Query(90),
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*RADAR_PERMISSIONS)),
):
    user = _current_radar_user(db, user, *RADAR_PERMISSIONS)
    share = _share(db, user, None, None)
    return ok(radar_service.get_scopes(db, share, window, service.mapping_version(db)))


@router.post("/radar/insight")
def radar_insight(
    payload: InsightRequest,
    db: Session = Depends(get_db),
    user=Depends(require_any_permission(*RADAR_PERMISSIONS)),
):
    user = _current_radar_user(db, user, *RADAR_PERMISSIONS)
    return ok(insight_service.explain_grade(
        db, payload.grade, payload.window, service.mapping_version(db), service.persistent_mapping_version(db),
        _user_id(user), payload.refresh,
    ))
