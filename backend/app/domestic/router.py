"""内贸订单管理 — API 路由

权限：domestic:read（查看）/ domestic:write（下单、编辑、发货、报工）/
domestic:admin（工艺路线映射、产品改绑、删单、撤销他人报工）。
统一信封 ok()；用户 ID 一律 int(current_user["sub"])（cerebrum 2026-07-13）。
"""

import base64
import io
import logging
from datetime import date, datetime
from decimal import Decimal
from pydantic import ValidationError
from app.core.time import beijing_now
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as ParsedUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException

from app.auth.dependencies import require_any_permission, require_permission
from app.core.database import get_db
from app.core.response import ok, page_result
from app.domestic import constants as C
from app.domestic import (
    adjustment_voucher_service,
    attribute_service,
    balance_service,
    commission_service,
    customer_service,
    export_service,
    order_details_export_service,
    file_service,
    order_service,
    pricing_service,
    product_service,
    progress_service,
    report_service,
    request_service,
    request_notification_service,
    route_rule_service,
    unit_service,
)
from app.domestic.models import (
    DomesticCustomer,
    DomesticCustomerLedger,
    DomesticCustomerRequest,
    DomesticOrder,
    DomesticOrderItem,
)
from app.domestic.schemas import (
    BasePriceUpdate,
    CraftRouteUpsert,
    CustomerAdjust,
    CustomerManagementCreate,
    CustomerInitialize,
    CustomerUpdate,
    DraftSubmitRequest,
    FundRequestResubmit,
    ItemShipRequest,
    ItemTerminateRequest,
    OrderSkipAllRequest,
    OrderCreate,
    OrderItemAppend,
    OrderItemUpdate,
    OrderStatusUpdate,
    OrderUpdate,
    ProductRouteRebind,
    PricingQuoteRequest,
    ManualSkipSubmit,
    ReportRevoke,
    ReportSubmit,
    ReviewDecision,
    ReviewRemark,
    ReviewWithdraw,
    RouteRuleSaveRequest,
    RouteConfigurationSaveRequest,
)
from app.auth.models import ArkUser
from app.production.models import Process, ProcessRoute, ProcessRouteStep, UserProcessBinding

logger = logging.getLogger("commission")

router = APIRouter()

_READ = ("domestic:read", "domestic:write", "domestic:admin")
_CUSTOMER_READ = (*_READ, "domestic:recharge")


def _uid(current_user: dict) -> int:
    return int(current_user["sub"])


def _has_admin(current_user: dict) -> bool:
    if "super_admin" in (current_user.get("roles") or []):
        return True
    return "domestic:admin" in (current_user.get("permissions") or [])


def _can_read_all_orders(current_user: dict) -> bool:
    if "super_admin" in (current_user.get("roles") or []):
        return True
    return "domestic:read_all" in (current_user.get("permissions") or [])


def _can_operate_all_customers(current_user: dict) -> bool:
    return (
        "super_admin" in (current_user.get("roles") or [])
        or "domestic_customer:admin" in (current_user.get("permissions") or [])
    )


def _can_review(current_user: dict) -> bool:
    """充值/调整/优惠价订单的审核权：domestic:review 或 domestic:admin。"""
    if "super_admin" in (current_user.get("roles") or []):
        return True
    permissions = current_user.get("permissions") or []
    return "domestic:review" in permissions or "domestic:admin" in permissions


def _ensure_customer_owner(db: Session, customer_id: int, current_user: dict, *, lock: bool = True) -> None:
    query = db.query(DomesticCustomer).filter(
        DomesticCustomer.id == customer_id,
    ).populate_existing()
    customer = (query.with_for_update() if lock else query).first()
    if customer is None or (
        not _can_operate_all_customers(current_user)
        and customer.owner_user_id != _uid(current_user)
    ):
        raise HTTPException(status_code=404, detail="客户不存在")


def _ensure_order_visible(db: Session, order_id: int, current_user: dict) -> None:
    if _can_read_all_orders(current_user):
        return
    created_by = db.query(DomesticOrder.created_by).filter(
        DomesticOrder.id == order_id,
    ).scalar()
    if created_by != _uid(current_user):
        raise HTTPException(status_code=404, detail="订单不存在")


def _ensure_item_order_visible(db: Session, item_id: int, current_user: dict) -> None:
    order_id = db.query(DomesticOrderItem.order_id).filter(
        DomesticOrderItem.id == item_id,
    ).scalar()
    if order_id is None:
        raise HTTPException(status_code=404, detail="订单明细不存在")
    _ensure_order_visible(db, order_id, current_user)


def _is_mysql_lock_operational_error(db: Session, exc: OperationalError) -> bool:
    dialect_name = db.get_bind().dialect.name
    error_args = getattr(exc.orig, "args", ())
    return (
        dialect_name in {"mysql", "mariadb"}
        and bool(error_args)
        and error_args[0] in {1205, 1213}
    )


def _run_base_price_transaction(db: Session, operation):
    """执行 PUT 原价事务；仅 MySQL/MariaDB 锁超时/死锁完整重试一次。"""

    for attempt in range(2):
        try:
            data = operation()
            db.commit()
            return data
        except OperationalError as exc:
            db.rollback()
            if attempt == 0 and _is_mysql_lock_operational_error(db, exc):
                logger.warning(
                    "domestic base price lock conflict; retry transaction once"
                )
                print(
                    "[domestic] base price lock conflict; retry transaction once",
                    flush=True,
                )
                continue
            raise
        except Exception:
            db.rollback()
            raise
    raise RuntimeError("原价事务重试状态异常")


# ── 下拉值域 ──────────────────────────────────────────


@router.get("/options", summary="下单表单的全部下拉值域")
def get_options(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    """一次给全：产品类型、订单类型 + 各属性字典。前端按 product_type 条件渲染。"""
    return ok(attribute_service.get_order_options(db))


@router.get("/process-routes", summary="可选工艺路线（配映射/改绑用）")
def list_process_routes(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    routes = db.query(ProcessRoute).filter(ProcessRoute.status == 1).order_by(ProcessRoute.id.asc()).all()
    steps = db.query(ProcessRouteStep.route_id, ProcessRouteStep.process_id, ProcessRouteStep.step_order).all()
    names = dict(db.query(Process.id, Process.name).all())
    by_route: dict[int, list] = {}
    for route_id, process_id, step_order in steps:
        by_route.setdefault(route_id, []).append((step_order, names.get(process_id, "")))
    return ok([{
        "id": r.id,
        "name": r.name,
        "description": r.description,
        "step_count": len(by_route.get(r.id, [])),
        "steps": [n for _, n in sorted(by_route.get(r.id, []))],
    } for r in routes])


@router.get("/process-routes/{route_id}/rules", summary="查询内贸条件路线规则")
def get_process_route_rules(
    route_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    try:
        return ok(route_rule_service.list_rules(db, route_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/process-routes/{route_id}/rules", summary="全量保存内贸条件路线规则")
def put_process_route_rules(
    route_id: int,
    payload: RouteRuleSaveRequest,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        data = route_rule_service.save_rules(
            db,
            route_id,
            [rule.model_dump() for rule in payload.rules],
        )
        db.commit()
        return ok(data)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise


@router.put(
    "/process-routes/{route_id}/configuration",
    summary="原子保存路线步骤与内贸条件规则",
)
def put_process_route_configuration(
    route_id: int,
    payload: RouteConfigurationSaveRequest,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("production:admin", "domestic:admin")),
):
    try:
        data = route_rule_service.save_route_configuration(
            db,
            route_id,
            [step.model_dump() for step in payload.steps],
            [rule.model_dump() for rule in payload.rules],
        )
        db.commit()
        return ok(data)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise


# ── 客户 ──────────────────────────────────────────────


@router.get("/customers/options", summary="客户表单下拉值域（字典 + 归属销售用户）")
def get_customer_options(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_CUSTOMER_READ)),
):
    return ok(customer_service.get_customer_options(db))


@router.get("/customers", summary="内贸客户列表")
def list_customers(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str = Query(""),
    status: int | None = Query(None),
    owner_scope: str = Query("", pattern="^(private|public)?$"),
    province: str = Query(""),
    city: str = Query(""),
    customer_level: str = Query("", max_length=8),
    owner_user_id: int | None = Query(None, gt=0),
    sort_field: str = "",
    sort_order: str = "",
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_CUSTOMER_READ)),
):
    items, total = customer_service.list_customers(
        db, sort_field=sort_field, sort_order=sort_order, page=page, page_size=page_size, keyword=keyword, status=status,
        owner_scope=owner_scope, province=province, city=city,
        customer_level=customer_level, owner_user_id=owner_user_id,
    )
    return ok(page_result(items, total, page, page_size))


@router.post("/customers", summary="新建客户")
def create_customer(
    payload: CustomerManagementCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:write")),
):
    try:
        customer = customer_service.create_customer(db, payload, _uid(current_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok({"id": customer.id}, message="客户已创建")


@router.post("/customers/{customer_id}/claim", summary="从公海认领客户")
def claim_customer(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:write")),
):
    try:
        result = customer_service.claim_customer(db, customer_id, _uid(current_user))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if result["balance_protected"]:
        message = "已认领。客户可用余额大于零，暂不会因未下单或未跟进回到公海"
    elif result["order_expired"]:
        message = "已认领。客户已满三个月未下单。下次公海回收是北京时间 00:10，在此之前有新的已生效正式订单或可用余额大于零，即可保留归属。"
    elif result["order_due"]:
        message = f"已认领，跟进倒计时重新开始；3 个月未下单的倒计时不变（{result['order_due']} 到期），每天北京时间 00:10 检查"
    else:
        message = "已认领，跟进倒计时重新开始；每天北京时间 00:10 检查是否到期"
    return ok(result, message=message)


@router.put("/customers/{customer_id}", summary="编辑客户")
def update_customer(
    customer_id: int,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    _ensure_customer_owner(db, customer_id, _user)
    try:
        customer_service.update_customer(
            db, customer_id, payload, operator_id=_uid(_user),
            can_operate_all=_can_operate_all_customers(_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已保存")


@router.post("/customers/import", summary="导入《莱莎客户信息录入表》Excel")
def import_customers(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:admin")),
):
    from app.domestic import customer_import_service

    file_bytes = file.file.read()
    if len(file_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件不能超过 10MB")
    try:
        rows, skipped, warnings = customer_import_service.parse_workbook(file_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Excel 解析失败：{exc}") from exc
    if not rows:
        return ok({"created": 0, "updated": 0, "merged": 0, "skipped": skipped,
                   "warnings": warnings, "errors": [], "collisions": []},
                  message="没有可导入的有效行")
    result = customer_import_service.import_customers(db, rows, _uid(current_user))
    result["skipped"] = skipped
    result["warnings"] = warnings
    return ok(result, message=(
        f"导入完成：新建 {result['created']}，更新 {result['updated']}，"
        f"合并同名 {result['merged']}，失败 {len(result['errors'])}，跳过 {len(skipped)}"
    ))


@router.delete("/customers/{customer_id}", summary="删除客户")
def delete_customer(
    customer_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:admin")),
):
    _ensure_customer_owner(db, customer_id, _user)
    try:
        customer_service.delete_customer(
            db, customer_id, operator_id=_uid(_user),
            can_operate_all=_can_operate_all_customers(_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已删除")


@router.post("/customers/{customer_id}/recharges", summary="客户充值申请（附凭证，审核通过后生效）")
async def recharge_customer(
    customer_id: int,
    amount: Decimal = Form(..., le=Decimal("999999999999.99")),
    request_id: str = Form(...),
    remark: str | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:recharge", "domestic:admin")),
):
    _ensure_customer_owner(db, customer_id, current_user)
    content = await file.read()
    try:
        file_service.validate_voucher_upload(file.filename, file.content_type or "", len(content))
        voucher_path = file_service.store_bytes(file.filename, content)
        data = request_service.create_recharge_request(
            db,
            customer_id=customer_id,
            amount=amount,
            voucher_path=voucher_path,
            user_id=_uid(current_user),
            remark=remark,
            request_id=request_id,
            can_operate_all=_can_operate_all_customers(current_user),
        )
    except file_service.FileValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise
    await request_notification_service.notify_submitted(db, data)
    return ok(
        data,
        message=(
            "该笔充值申请已提交过，当前状态以返回结果为准"
            if data["replayed"]
            else "充值申请已提交，审核通过后生效"
        ),
    )


@router.get("/customer-requests/pending-count", summary="当前用户可见的待审核充值/调整申请数量")
def customer_request_pending_count(
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:review", "domestic:admin", "domestic:recharge")),
):
    return ok({"count": request_service.pending_request_count(
        db, viewer_user_id=_uid(current_user), can_review_all=_can_review(current_user),
    )})


@router.get("/customer-requests", summary="充值/调整申请列表（审核员看全部，申请人看自己）")
def list_customer_requests(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str = Query("", pattern="^(pending|approved|rejected|withdrawn)?$"),
    request_type: str = Query("", pattern="^(recharge|adjust|receipt)?$"),
    keyword: str = Query("", max_length=120),
    sort_field: str = "",
    sort_order: str = "",
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_any_permission("domestic:review", "domestic:admin", "domestic:recharge")
    ),
):
    items, total = request_service.list_requests(
        db, sort_field=sort_field, sort_order=sort_order, status=status, request_type=request_type, keyword=keyword,
        page=page, page_size=page_size,
        viewer_user_id=_uid(current_user), can_review_all=_can_review(current_user),
    )
    return ok(page_result(items, total, page, page_size))


@router.post("/customer-requests/{request_id}/withdraw", summary="本人撤回待审核充值/调整申请")
def withdraw_customer_request(
    request_id: int, db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:recharge", "domestic:admin")),
):
    try:
        return ok(request_service.withdraw_request(db, request_id, _uid(current_user)), message="申请已撤回，可修改后重新提交")
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    except Exception:
        db.rollback()
        raise


@router.post("/customer-requests/{request_id}/resubmit", summary="修改已撤回申请并重新提交（保留原申请）")
async def resubmit_customer_request(
    request_id: int, data: str = Form(..., max_length=4000), file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:recharge", "domestic:admin")),
):
    try:
        payload = FundRequestResubmit.model_validate_json(data)
        req = request_service._lock_owned_request(db, request_id, _uid(current_user))
        if req.status != C.REQUEST_STATUS_WITHDRAWN:
            raise ValueError("只有已撤回的申请可以重新提交")
        if file and req.request_type != C.REQUEST_TYPE_RECHARGE:
            raise ValueError("调整申请不接受充值凭证")
        voucher_path = None
        if file and not req.resubmitted_request_id:
            content = await file.read()
            file_service.validate_voucher_upload(file.filename, file.content_type or "", len(content))
            voucher_path = file_service.store_bytes(file.filename, content)
        result = request_service.resubmit_request(
            db, request_id, payload, _uid(current_user), voucher_path=voucher_path,
            can_operate_all=_can_operate_all_customers(current_user),
        )
    except ValidationError as exc:
        db.rollback()
        raise _adjustment_validation_error(exc) from exc
    except (ValueError, file_service.FileValidationError) as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    except Exception:
        db.rollback()
        raise
    await request_notification_service.notify_submitted(db, result)
    return ok(result, message="申请已重新提交，审核通过后生效")


@router.post("/customer-requests/{request_id}/approve", summary="审核通过充值/调整申请（立即入账）")
def approve_customer_request(
    request_id: int,
    payload: ReviewRemark | None = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:review", "domestic:admin")),
):
    try:
        data = request_service.approve_request(
            db, request_id,
            reviewer_id=_uid(current_user), can_admin=_has_admin(current_user),
            remark=payload.remark if payload else None,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise
    return ok(data, message="审核通过，已入账")


@router.post("/customer-requests/{request_id}/reject", summary="驳回充值/调整申请")
def reject_customer_request(
    request_id: int,
    payload: ReviewRemark | None = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:review", "domestic:admin")),
):
    try:
        data = request_service.reject_request(
            db, request_id,
            reviewer_id=_uid(current_user), can_admin=_has_admin(current_user),
            remark=payload.remark if payload else None,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise
    return ok(data, message="已驳回")


@router.get("/customer-requests/{request_id}/voucher", summary="查看充值/调整申请凭证")
def get_customer_request_voucher(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(
        require_any_permission("domestic:review", "domestic:admin", "domestic:recharge")
    ),
):
    voucher_path = db.query(DomesticCustomerRequest.voucher_path, DomesticCustomerRequest.created_by).filter(
        DomesticCustomerRequest.id == request_id
    ).first()
    if voucher_path is None or not voucher_path[0]:
        raise HTTPException(status_code=404, detail="凭证不存在")
    if not _can_review(current_user) and voucher_path[1] != _uid(current_user):
        raise HTTPException(status_code=404, detail="凭证不存在")
    try:
        abs_path = file_service.resolve_path(voucher_path[0])
    except file_service.FileValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not abs_path.is_file():
        raise HTTPException(status_code=404, detail="凭证文件不存在")
    return FileResponse(abs_path)


@router.get("/customer-requests/{request_id}/adjustment-vouchers/{index}", summary="查看调整申请的凭证图片")
def get_customer_request_adjustment_voucher(
    request_id: int, index: int, db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:review", "domestic:admin", "domestic:recharge")),
):
    request = db.query(DomesticCustomerRequest).filter_by(id=request_id, request_type=C.REQUEST_TYPE_ADJUST).first()
    if request is None or (not _can_review(current_user) and request.created_by != _uid(current_user)):
        raise HTTPException(404, "凭证图片不存在")
    return file_service.adjustment_voucher_response(request.adjustment_vouchers, index)


@router.post("/customers/{customer_id}/initialize", summary="期初初始化客户余额与会员等级")
def initialize_customer(
    customer_id: int,
    payload: CustomerInitialize,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:recharge", "domestic:admin")),
):
    _ensure_customer_owner(db, customer_id, current_user)
    try:
        data = customer_service.initialize_customer(
            db, customer_id, payload, _uid(current_user),
            can_operate_all=_can_operate_all_customers(current_user),
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise
    return ok(
        data,
        message="该客户已初始化过，当前状态以返回结果为准" if data["replayed"] else "初始化完成",
    )


_SINGLE_ADJUSTMENT_VOUCHER_BODY = {"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {"type": "object", "required": ["file"], "properties": {
        "file": {"type": "string", "format": "binary"},
    }}},
}}}

_ADJUSTMENT_JSON_BODY = {"requestBody": {"required": True, "content": {
    "application/json": {"schema": CustomerAdjust.model_json_schema()},
}}}
_ADJUSTMENT_JSON_MAX_BYTES = 16 * 1024
_require_adjustment_operator = require_any_permission("domestic:recharge", "domestic:admin")


def _adjustment_validation_error(exc: ValidationError) -> HTTPException:
    detail = next((error["msg"].removeprefix("Value error, ") for error in exc.errors()
                   if error["loc"] and error["loc"][0] in {"voucher_ids", "keep_voucher_indexes"}),
                  "申请内容格式不正确")
    return HTTPException(422, detail)


@router.post("/customers/{customer_id}/adjustment-vouchers", summary="预上传一张调整凭证图片",
             openapi_extra=_SINGLE_ADJUSTMENT_VOUCHER_BODY)
async def upload_customer_adjustment_voucher(
    customer_id: int, request: Request, db: Session = Depends(get_db),
    current_user: dict = Depends(_require_adjustment_operator),
):
    await run_in_threadpool(_ensure_customer_owner, db, customer_id, current_user, lock=False)
    await run_in_threadpool(db.rollback)
    form_error = "每次只能上传 1 张凭证图片，请使用 file 字段"
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if not isinstance(file, ParsedUploadFile) or len(form.multi_items()) != 1:
                raise HTTPException(400, form_error)
            content = await file.read(file_service.ADJUSTMENT_VOUCHER_MAX_BYTES + 1)
    except (MultiPartException, StarletteHTTPException) as exc:
        if isinstance(exc, StarletteHTTPException) and exc.status_code != 400:
            raise
        raise HTTPException(400, form_error) from exc
    try:
        voucher_id = await run_in_threadpool(adjustment_voucher_service.upload, db, customer_id, _uid(current_user), content)
    except file_service.FileValidationError as exc:
        raise HTTPException(400, str(exc)) from exc
    return ok({"id": voucher_id})


@router.post("/customers/{customer_id}/adjust", summary="调整申请（审核通过后生效）", openapi_extra=_ADJUSTMENT_JSON_BODY)
async def adjust_customer(
    customer_id: int, request: Request, db: Session = Depends(get_db),
    current_user: dict = Depends(_require_adjustment_operator),
):
    await run_in_threadpool(_ensure_customer_owner, db, customer_id, current_user, lock=False)
    await run_in_threadpool(db.rollback)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type and content_type != "application/json":
        raise HTTPException(415, "请逐张预上传凭证图片，提交调整时只传申请内容和上传编号")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _ADJUSTMENT_JSON_MAX_BYTES:
            raise HTTPException(413, "调整申请内容过大，请逐张预上传凭证图片")
        body.extend(chunk)
    try:
        payload = CustomerAdjust.model_validate_json(body)
    except ValidationError as exc:
        raise _adjustment_validation_error(exc) from exc
    try:
        data = await run_in_threadpool(
            request_service.create_adjust_request, db, customer_id, payload, _uid(current_user),
            can_operate_all=_can_operate_all_customers(current_user),
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        db.rollback()
        raise
    await request_notification_service.notify_submitted(db, data)
    return ok(
        data,
        message=(
            "该调整申请已提交过，当前状态以返回结果为准"
            if data["replayed"]
            else "调整申请已提交，审核通过后生效"
        ),
    )


@router.get("/customers/{customer_id}/balance-ledger", summary="客户余额流水")
def list_customer_balance_ledger(
    customer_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    sort_field: str = "",
    sort_order: str = "",
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission("domestic:recharge", "domestic:admin")),
):
    _ensure_customer_owner(db, customer_id, _user)
    try:
        items, total = balance_service.list_customer_ledger(
            db, customer_id=customer_id, page=page, page_size=page_size, sort_field=sort_field, sort_order=sort_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(page_result(items, total, page, page_size))


@router.get("/customers/{customer_id}/balance-ledger/{ledger_id}/adjustment-vouchers/{index}", summary="查看资金流水的调整凭证图片")
def get_balance_ledger_adjustment_voucher(
    customer_id: int, ledger_id: int, index: int, db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:recharge", "domestic:admin")),
):
    _ensure_customer_owner(db, customer_id, current_user, lock=False)
    ledger = db.query(DomesticCustomerLedger).filter_by(id=ledger_id, customer_id=customer_id).first()
    if ledger is None:
        raise HTTPException(404, "凭证图片不存在")
    return file_service.adjustment_voucher_response(request_service.ledger_adjustment_vouchers(db, ledger), index)


# ── 产品与工艺路线映射 ────────────────────────────────


@router.get("/products", summary="内贸产品列表（下单自动沉淀）")
def list_products(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str = Query(""),
    product_type: str = Query(""),
    route_bound: str = Query("", pattern="^(bound|unbound)?$"),
    price_status: str = Query("", pattern="^(configured|missing)?$"),
    sort_field: str = Query(""),
    sort_order: str = Query(""),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    items, total = product_service.list_products(
        db, page=page, page_size=page_size, keyword=keyword,
        product_type=product_type, route_bound=route_bound,
        price_status=price_status,
        sort_field=sort_field, sort_order=sort_order,
    )
    return ok(page_result(items, total, page, page_size))


@router.put("/products/{product_id}/base-price", summary="维护产品共享原始价格")
def put_product_base_price(
    product_id: int,
    payload: BasePriceUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        data = _run_base_price_transaction(
            db,
            lambda: pricing_service.upsert_base_price(
                db,
                product_id=product_id,
                original_price=payload.original_price,
                user_id=_uid(current_user),
            ),
        )
        return ok(data, message="原始价格已保存")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/products/{product_id}/base-price-impact",
    summary="预览产品共享原始价格影响范围",
)
def get_product_base_price_impact(
    product_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        return ok(pricing_service.base_price_impact(db, product_id=product_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/products/{product_id}/base-price", summary="删除产品共享原始价格")
def delete_product_base_price(
    product_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        data = pricing_service.delete_base_price(db, product_id=product_id)
        db.commit()
        return ok(data, message="原始价格已删除")
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise


@router.post("/pricing/quote", summary="批量预览内贸会员报价")
def quote_product_prices(
    payload: PricingQuoteRequest,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        data = pricing_service.quote_prices(db, payload)
        # attrs 报价会沉淀产品；即使缺价也必须让产品进入产品清单。
        db.commit()
        return ok(data)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise


@router.put("/products/{product_id}/route", summary="人工改绑产品工艺路线")
def rebind_product_route(
    product_id: int,
    payload: ProductRouteRebind,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        product_service.rebind_product_route(db, product_id, payload.route_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已保存；仅对之后的新明细生效，在制明细保持下单时的路线")


@router.get("/craft-routes", summary="工艺→工艺路线映射列表")
def list_craft_routes(
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    return ok(product_service.list_craft_routes(db))


@router.post("/craft-routes", summary="配置工艺→路线映射")
def upsert_craft_route(
    payload: CraftRouteUpsert,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        product_service.upsert_craft_route(
            db, product_type=payload.product_type, craft=payload.craft,
            route_id=payload.route_id, user_id=_uid(current_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="映射已保存，同工艺下未配路线的产品已自动补齐")


@router.delete("/craft-routes/{mapping_id}", summary="删除工艺映射")
def delete_craft_route(
    mapping_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:admin")),
):
    try:
        product_service.delete_craft_route(db, mapping_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已删除")


# ── 订单 ──────────────────────────────────────────────


@router.post("/orders", summary="内贸下单")
def create_order(
    payload: OrderCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:write")),
):
    try:
        data = order_service.create_order(db, payload, _uid(current_user))
    except commission_service.CommissionAllocationChanged as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except pricing_service.DomesticQuoteChangedError as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    request_notification_service.notify_order_submitted_sync(db, data)
    if data["status"] == C.ORDER_PENDING_REVIEW:
        message = "订单已提交：优惠价低于原始价，审核通过后正式生效"
    else:
        message = "草稿已保存" if data["is_draft"] else "下单成功"
    if data["warnings"]:
        message += "，但有明细暂时不能开工，见提示"
    return ok(data, message=message)


@router.get("/orders", summary="内贸订单列表")
def list_orders(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str = Query(""),
    status: int | None = Query(None),
    customer_id: int | None = Query(None),
    customer_name: str = Query("", max_length=200),
    order_category: str = Query("", pattern="^(normal|special)?$"),
    order_kind: str = Query("", pattern="^(business|production)?$"),
    order_type: str = Query(""),
    order_channel: str = Query(""),
    customer_source: str = Query("", max_length=32),
    owner_user_id: int | None = Query(None, gt=0),
    date_start: date | None = Query(None),
    date_end: date | None = Query(None),
    sort_field: str = Query(""),
    sort_order: str = Query(""),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission(*_READ)),
):
    can_read_all = _can_read_all_orders(current_user)
    items, total = order_service.list_orders(
        db, page=page, page_size=page_size, keyword=keyword, status=status,
        customer_id=customer_id, customer_name=customer_name,
        order_category=order_category, order_kind=order_kind,
        order_type=order_type, order_channel=order_channel, customer_source=customer_source,
        owner_user_id=owner_user_id,
        date_start=date_start, date_end=date_end,
        sort_field=sort_field, sort_order=sort_order,
        creator_id=None if can_read_all else _uid(current_user),
        include_all=can_read_all,
    )
    return ok(page_result(items, total, page, page_size))


@router.get("/orders/export-details", summary="按筛选导出内贸订单明细 Excel")
def export_order_details(
    keyword: str = Query(""),
    status: int | None = Query(None),
    customer_id: int | None = Query(None),
    customer_name: str = Query("", max_length=200),
    order_category: str = Query("", pattern="^(normal|special)?$"),
    order_kind: str = Query("", pattern="^(business|production)?$"),
    order_type: str = Query(""),
    order_channel: str = Query(""),
    customer_source: str = Query("", max_length=32),
    owner_user_id: int | None = Query(None, gt=0),
    date_start: date | None = Query(None),
    date_end: date | None = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission(*_READ)),
):
    can_read_all = _can_read_all_orders(current_user)
    stream = order_details_export_service.export_order_details(
        db, keyword=keyword, status=status, customer_id=customer_id, customer_name=customer_name,
        order_category=order_category, order_kind=order_kind, order_type=order_type,
        order_channel=order_channel, customer_source=customer_source, owner_user_id=owner_user_id,
        date_start=date_start, date_end=date_end,
        creator_id=None if can_read_all else _uid(current_user), include_all=can_read_all,
    )
    filename = quote(f"内贸订单明细-{beijing_now():%Y%m%d-%H%M%S}.xlsx")
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.get("/orders/{order_id}/export", summary="导出内贸订单领货单 Excel")
def export_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission(*_READ)),
):
    _ensure_order_visible(db, order_id, current_user)
    try:
        data = order_service.get_order_detail(db, order_id)
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    stream = export_service.build_order_workbook(data, data.get("created_by_name") or "")
    filename = quote(f"内贸订单-{data['domestic_no']}.xlsx")
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.get("/orders/{order_id}", summary="订单详情（含逐明细工序进度）")
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission(*_READ)),
):
    _ensure_order_visible(db, order_id, current_user)
    try:
        data = order_service.get_order_detail(db, order_id)
        # 滚动发布期间旧实例可能写入 line_no=NULL；详情读取会在订单锁内补号，
        # 这里提交修复，避免每次请求都回滚后再次得到重复的 A1 标签。
        db.commit()
        return ok(data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.put("/orders/{order_id}", summary="编辑订单头")
def update_order(
    order_id: int,
    payload: OrderUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        result = order_service.update_order(
            db, order_id, payload, user_id=_uid(_user),
        )
    except pricing_service.DomesticQuoteChangedError as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(result if isinstance(result, dict) else None, message="已保存")


@router.post("/orders/{order_id}/submit", summary="提交草稿并从客户余额扣款")
def submit_draft_order(
    order_id: int,
    payload: DraftSubmitRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:write")),
):
    try:
        result = order_service.submit_draft(
            db, order_id, payload, _uid(current_user)
        )
    except order_service.ReviewVersionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except pricing_service.DomesticQuoteChangedError as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    request_notification_service.notify_order_submitted_sync(db, result)
    if result["status"] == C.ORDER_PENDING_REVIEW:
        return ok(result, message="订单已提交：优惠价低于原始价，审核通过后正式生效")
    return ok(result, message="订单已提交，余额扣款成功")


@router.post("/orders/{order_id}/withdraw-review", summary="本人撤回待审核价格订单并退回草稿")
def withdraw_order_review(
    order_id: int, payload: ReviewWithdraw, db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:write")),
):
    try:
        return ok(order_service.withdraw_review(db, order_id, _uid(current_user), review_version=payload.review_version),
                  message="审核已撤回，订单已退回草稿")
    except order_service.ReviewVersionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/orders/{order_id}/review", summary="审核优惠价订单（通过即扣款生效）")
def review_order(
    order_id: int,
    payload: ReviewDecision,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_any_permission("domestic:review", "domestic:admin")),
):
    try:
        data = order_service.review_order(
            db, order_id,
            decision=payload.decision, remark=payload.remark,
            reviewer_id=_uid(current_user), can_admin=_has_admin(current_user),
            review_version=payload.review_version,
        )
    except order_service.ReviewVersionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(
        data,
        message="审核通过，订单已生效并扣款" if payload.decision == "approve" else "订单已驳回",
    )


@router.post("/items/{item_id}/terminate", summary="终止单项产品明细")
def terminate_item(
    item_id: int,
    payload: ItemTerminateRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic:write")),
):
    try:
        order_service.terminate_item(db, item_id, payload.reason, _uid(current_user),
                                     qty=payload.qty, request_id=payload.request_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="明细已终止")


@router.post("/orders/{order_id}/skip-all", summary="一键跳过订单全部剩余工序")
def skip_all_order_processes(
    order_id: int,
    payload: OrderSkipAllRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic_skip:write")),
):
    from app.domestic.order_skip_service import skip_all
    try:
        data = skip_all(db, order_id, payload.reason, payload.request_id, _uid(current_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message="剩余工序已全部跳过")


@router.post("/orders/{order_id}/status", summary="终止订单")
def update_order_status(
    order_id: int,
    payload: OrderStatusUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        order_service.terminate_order(db, order_id, payload.reason, _uid(_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="订单已终止")


@router.delete("/orders/{order_id}", summary="删除订单（软删）")
def delete_order(
    order_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission("domestic:write", "domestic:admin")),
):
    try:
        order_service.delete_order(db, order_id, _uid(_user), allow_non_draft=_has_admin(_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已删除")


# ── 明细 ──────────────────────────────────────────────


@router.post("/orders/{order_id}/items", summary="追加明细")
def add_item(
    order_id: int,
    payload: OrderItemAppend,
    draft_only: bool = Query(False, description="仅允许向仍为草稿的订单追加"),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        data = order_service.add_item(db, order_id, payload, _uid(_user), draft_only=draft_only)
    except pricing_service.DomesticQuoteChangedError as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message=data.get("warning") or "明细已添加")


@router.put("/items/{item_id}", summary="编辑明细")
def update_item(
    item_id: int,
    payload: OrderItemUpdate,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        order_service.update_item(db, item_id, payload, _uid(_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已保存")


@router.delete("/items/{item_id}", summary="删除明细")
def delete_item(
    item_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        order_service.delete_item(db, item_id, _uid(_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="已删除")


@router.post("/items/{item_id}/attach-route", summary="给缺路线的明细补配工艺路线")
def attach_route(
    item_id: int,
    payload: ProductRouteRebind,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        data = order_service.attach_route(
            db, item_id, payload.route_id, user_id=_uid(_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message=f"已展开 {data['step_count']} 道工序，可以开工了")


@router.post("/items/{item_id}/ship", summary="登记发货（时间 + 克重）")
def ship_item(
    item_id: int,
    payload: ItemShipRequest,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic:write")),
):
    try:
        order_service.ship_item(db, item_id, payload, user_id=_uid(_user))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(message="发货已登记")


@router.get("/items/{item_id}/progress", summary="明细工序进度（含每道可报数量）")
def get_item_progress(
    item_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    _ensure_item_order_visible(db, item_id, _user)
    item = db.query(DomesticOrderItem).get(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="订单明细不存在")
    return ok({
        "item_id": item.id,
        "product_name": item.product_name,
        "order_qty": item.order_qty,
        "status": item.status,
        "steps": progress_service.build_progress_view(db, item),
    })


@router.get("/items/{item_id}/print-card", summary="流转卡打印数据（含二维码）")
def get_print_card(
    item_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    _ensure_item_order_visible(db, item_id, _user)
    item = db.query(DomesticOrderItem).get(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="订单明细不存在")
    order = db.query(DomesticOrder).get(item.order_id)
    try:
        detail = order_service.get_order_detail(db, item.order_id)
    except ValueError as exc:  # 订单已软删
        raise HTTPException(status_code=404, detail=str(exc))
    item_view = next((i for i in detail["items"] if i["id"] == item_id), None)
    db.commit()

    qr_data = report_service.generate_qr_data(item_id)
    return ok({
        "item": item_view,
        "domestic_no": order.domestic_no,
        "order_no": order.order_no,
        "order_date": order.order_date,
        "customer_name": detail["customer_name"],
        "order_kind": detail["order_kind"],
        "order_kind_label": detail["order_kind_label"],
        "order_category": detail["order_category"],
        "order_category_label": detail["order_category_label"],
        "order_type": detail["order_type"],
        "order_type_label": detail["order_type_label"],
        "order_channel": detail["order_channel"],
        "order_channel_label": detail["order_channel_label"],
        "qr_data": qr_data,
        "qr_code_base64": _qr_png_base64(qr_data),
        "printed_at": beijing_now(),
    })


@router.get("/items/{item_id}/unit-qrcodes", summary="逐件二维码标签数据")
def get_item_unit_qrcodes(
    item_id: int,
    start_no: int = Query(1, ge=1),
    end_no: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    _ensure_item_order_visible(db, item_id, _user)
    item = db.query(DomesticOrderItem).get(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="订单明细不存在")
    try:
        detail = order_service.get_order_detail(db, item.order_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    active_units = unit_service.ensure_item_units(db, item)
    maximum = max((unit.unit_no for unit in active_units), default=item.order_qty)
    last = min(end_no or min(maximum, start_no + 199), maximum)
    if last < start_no:
        raise HTTPException(status_code=400, detail="结束序号不能小于开始序号")
    if last - start_no + 1 > 200:
        raise HTTPException(status_code=400, detail="单次最多生成 200 个逐件标签，请分段打印")
    units = unit_service.list_item_units(
        db, item=item, start_no=start_no, end_no=last,
    )
    # 正常情况迁移/下单时已建齐；这里的 commit 只是让滚动发布期间
    # 旧服务新建的明细在首次打标签时持久化补齐的单件行。
    db.commit()
    for unit in units:
        unit["qr_data"] = report_service.generate_unit_qr_data(unit["id"])
    item_view = next((row for row in detail["items"] if row["id"] == item.id), None)
    return ok({
        "item_id": item.id,
        "line_code": f"A{item.line_no or 1}",
        "product_name": item.product_name,
        "domestic_no": detail["domestic_no"],
        "order_date": detail["order_date"],
        "customer_name": detail["customer_name"],
        "order_kind": detail["order_kind"],
        "order_qty": item.order_qty,
        "max_unit_no": maximum,
        "start_no": start_no,
        "end_no": last,
        "item": item_view,
        "units": units,
    })


@router.get("/items/{item_id}/wxacode", summary="订单进度小程序码（微信扫码免登录看对应明细）")
# 鉴权仍由函数参数 Depends(require_any_permission(*_READ)) 执行；这里只更新了端点摘要。
def get_item_wxacode(
    item_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    """生成指向小程序免登录进度页的小程序码（明细级，与流转卡同粒度），
    永久有效，可发客户/贴单据。

    生成失败（正式版未发布 / IP 白名单未配）时返回 502 并透传微信侧原因，
    不发出一张扫开是白屏的坏码。
    """
    from app.core.config import get_settings
    from app.mini import wx_client

    # 免登录端点的授权全押在这个签名密钥上，默认值 = 谁都能伪造，拒绝出码
    if report_service.qr_secret_is_default():
        raise HTTPException(
            status_code=503,
            detail="QR_SIGN_SECRET 还是仓库默认值，进度码已锁定——在 .env 配置随机密钥后重启",
        )

    item = db.query(DomesticOrderItem).get(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="订单明细不存在")
    _ensure_item_order_visible(db, item_id, _user)
    order = db.query(DomesticOrder).filter(
        DomesticOrder.id == item.order_id, DomesticOrder.deleted_flag == 0
    ).first()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.status == C.ORDER_DRAFT:
        raise HTTPException(status_code=400, detail="草稿订单提交后才能生成客户进度码")
    if order.status in (C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED):
        raise HTTPException(status_code=400, detail="订单审核通过后才能生成客户进度码")

    scene = report_service.generate_track_scene(item_id)
    try:
        image = wx_client.get_wxacode_base64(scene, page=C.TRACK_PAGE)
    except wx_client.WxApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return ok({
        "domestic_no": order.domestic_no,
        "order_no": order.order_no,
        "product_name": item.product_name,
        "order_qty": item.order_qty,
        "scene": scene,
        "image_base64": image,
        # trial 码只有体验成员能扫开，前端据此提醒「勿发客户」
        "env_version": get_settings().WX_MINI_ENV_VERSION or "release",
    })


def _qr_png_base64(qr_data: str) -> str | None:
    """二维码 PNG。qrcode 库缺失不该让整张卡打不出来，降级为只给文本。"""
    try:
        import qrcode

        img = qrcode.make(qr_data)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception as exc:  # noqa: BLE001
        logger.warning("domestic qrcode render failed: %s", exc)
        print(f"[domestic] 二维码渲染失败，降级为纯文本: {exc}", flush=True)
        return None


# ── 报工（主站侧：查询 + 代报 + 撤销）──────────────────


@router.get("/reports", summary="报工流水查询")
def list_reports(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    user_id: int | None = Query(None),
    item_id: int | None = Query(None),
    date_start: datetime | None = Query(None),
    date_end: datetime | None = Query(None),
    include_revoked: bool = Query(True),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    items, total = report_service.list_reports(
        db, page=page, page_size=page_size, user_id=user_id, item_id=item_id,
        date_start=date_start, date_end=date_end, include_revoked=include_revoked,
    )
    return ok(page_result(items, total, page, page_size))


@router.get("/reports/skips", summary="人工跳过审计查询")
def list_manual_skip_audits(
    item_id: int = Query(..., gt=0),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic_skip:write")),
):
    try:
        data = report_service.list_manual_skip_audits(db, item_id=item_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(data)


@router.post("/reports", summary="主站代报工")
def submit_report(
    payload: ReportSubmit,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic_report:write")),
):
    """跟单替车间录入。必须指明实际做活的工人 —— 件数记错人就等于工资算错人。"""
    try:
        data = report_service.submit_report(
            db, item_id=payload.item_id, progress_id=payload.progress_id,
            qty=payload.qty, user_id=_uid(current_user), source="web",
            request_id=payload.request_id,
            on_behalf_user_id=payload.on_behalf_user_id,
            outcomes=payload.outcomes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message=f"已报 {payload.qty} 件")


@router.get("/process-workers", summary="某道工序有哪些工人（代报工选人用）")
def list_process_workers(
    process_id: int = Query(..., gt=0),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_permission("domestic_report:write")),
):
    rows = (
        db.query(ArkUser.id, ArkUser.real_name)
        .join(UserProcessBinding, UserProcessBinding.user_id == ArkUser.id)
        .filter(UserProcessBinding.process_id == process_id, ArkUser.is_active.is_(True))
        .order_by(ArkUser.real_name.asc())
        .all()
    )
    return ok([{"id": uid, "name": name} for uid, name in rows])


@router.post("/reports/revoke", summary="撤销报工")
def revoke_report(
    payload: ReportRevoke,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic_report:write")),
):
    try:
        data = report_service.revoke_report(
            db, payload.log_id, _uid(current_user), is_admin=_has_admin(current_user)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message="已撤销")


@router.post("/reports/skip", summary="主管人工跳过工序")
def submit_manual_skip(
    payload: ManualSkipSubmit,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic_skip:write")),
):
    try:
        data = report_service.submit_manual_skip(
            db,
            item_id=payload.item_id,
            progress_id=payload.progress_id,
            qty=payload.qty,
            unit_id=payload.unit_id,
            reason=payload.reason,
            request_id=payload.request_id,
            user_id=_uid(current_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message=f"已跳过 {data['skipped_qty']} 件")


@router.post("/reports/skip/{skip_log_id}/revoke", summary="撤销人工工序跳过")
def revoke_manual_skip(
    skip_log_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("domestic_skip:write")),
):
    try:
        data = report_service.revoke_manual_skip(
            db, skip_log_id, _uid(current_user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok(data, message="已撤销跳过")


@router.get("/reports/workload", summary="按人×工序的报工量汇总")
def workload_summary(
    date_start: datetime = Query(...),
    date_end: datetime = Query(...),
    db: Session = Depends(get_db),
    _user: dict = Depends(require_any_permission(*_READ)),
):
    return ok(report_service.get_workload_summary(db, date_start=date_start, date_end=date_end))


# ── 参考图 ────────────────────────────────────────────


@router.post("/images", summary="上传参考图")
async def upload_image(
    file: UploadFile = File(...),
    _user: dict = Depends(require_permission("domestic:write")),
):
    content = await file.read()
    try:
        file_service.validate_upload(file.filename, file.content_type or "", len(content))
        rel_path = file_service.store_bytes(file.filename, content)
    except file_service.FileValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return ok({"path": rel_path, "name": file.filename})


@router.get("/images/{rel_path:path}", summary="读取参考图")
def get_image(
    rel_path: str,
    _user: dict = Depends(require_any_permission(*_READ)),
):
    try:
        abs_path = file_service.resolve_path(rel_path)
    except file_service.FileValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not abs_path.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(abs_path)
