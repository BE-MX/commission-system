"""FastAPI router for order invoice management."""

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app.portal.upstream_authority import begin_employee_authority_write, begin_employee_document_write
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, require_any_permission, require_permission
from app.auth.models import ArkUser
from app.invoice.models import Invoice
from app.core.database import get_db
from app.core.response import ok
from app.invoice import (
    accessory_price_service,
    customer_sync_service,
    customer_picker_service,
    delegation_service,
    export_service,
    import_service,
    okki_client,
    price_service,
    price_authority,
    product_service,
    read_authority,
    receipt_repair_service,
    screenshot_import_service,
    service,
    stock_monthly_export,
    stock_monthly_service,
    xiaoman_service,
)
from app.invoice.schemas import (
    AccessoryPricePayload,
    InvoiceCreate,
    InvoiceImportPreviewRequest,
    InvoiceUpdate,
    ScreenshotResolveRequest,
)
from app.semifinished import invoice_service as semifinished_invoice_service

logger = logging.getLogger(__name__)
_MAX_SCREENSHOT_BYTES = 10 * 1024 * 1024
_UPLOAD_CHUNK_BYTES = 1024 * 1024

router = APIRouter()
from app.invoice.detail_router import router as detail_router
router.include_router(detail_router)
from app.invoice.remark_router import router as remark_router
router.include_router(remark_router)
from app.invoice.item_group_router import router as item_group_router
router.include_router(item_group_router)

_READ_OR_WRITE = require_any_permission("invoice:read", "invoice:write")
# 价格与产品配置页读端点（063 拆分）：页面码 + 旧读写码兼容（发票编辑器也调这批端点）
_PRICE_PAGE_READ = require_any_permission("invoice_price:read", "invoice:read", "invoice:write")


def _user_id(current_user) -> int | None:
    # JWT payload 的用户 ID 在 "sub"（字符串）——原先只取 "id" 导致
    # created_by/operator_id 长期写 NULL（2026-07-13 修复）
    if isinstance(current_user, dict):
        raw = current_user.get("id") or current_user.get("sub")
    else:
        raw = getattr(current_user, "id", None)
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _can_read_all(current_user) -> bool:
    """invoice:read_all / super_admin → 全量数据范围，其余按业务归属和代办授权过滤"""
    if not isinstance(current_user, dict):
        return False
    return (
        "invoice:read_all" in current_user.get("permissions", [])
        or "super_admin" in current_user.get("roles", [])
    )


def _ensure_invoice_visible(db: Session, invoice, current_user, *, include_all_delegated=True,
                            read_permissions=("invoice:read", "invoice:write")) -> None:
    if _can_read_all(current_user):
        return
    viewer = _user_id(current_user)
    if viewer is None:
        raise HTTPException(404, "发票不存在")
    query = service._visible_invoice_query(
        db, viewer_user_id=viewer, user=current_user, include_all_delegated=include_all_delegated,
        read_permissions=read_permissions,
    )
    if not query.filter(Invoice.id == invoice.id).with_entities(Invoice.id).first():
        raise HTTPException(404, "发票不存在")


# ── customers / products ─────────────────────────────────────

class DelegateGrantPayload(BaseModel):
    sales_user_ids: list[int] = Field(default_factory=list, max_length=200)
    receipt_sales_user_ids: list[int] | None = Field(default=None, max_length=200)


@router.get("/delegations/assignees", summary="Salespeople available for invoice creation")
def list_delegate_assignees(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    user_id = _user_id(current_user)
    if user_id is None:
        raise HTTPException(403, "无法确认用户身份")
    return ok({"items": delegation_service.list_assignees(db, user_id)})


@router.get("/delegations/users/{delegate_user_id}", summary="Get invoice delegation grants")
def get_delegate_grants(
    delegate_user_id: int,
    db: Session = Depends(get_db),
    _current_user=Depends(require_permission("user:read")),
):
    return ok({
        "sales_user_ids": sorted(delegation_service.granted_sales_user_ids(db, delegate_user_id)),
        "receipt_sales_user_ids": sorted(delegation_service.receipt_sales_user_ids(db, delegate_user_id)),
        "candidates": delegation_service.list_grant_candidates(db, delegate_user_id),
    })


@router.put("/delegations/users/{delegate_user_id}", summary="Replace invoice delegation grants")
def put_delegate_grants(
    delegate_user_id: int,
    body: DelegateGrantPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("user:write")),
):
    begin_employee_authority_write(db, current_user, "user:write")
    if db.get(ArkUser, delegate_user_id) is None:
        raise HTTPException(404, "代创建用户不存在")
    try:
        delegation_service.replace_grants(
            db, delegate_user_id, body.sales_user_ids, operator_id=_user_id(current_user),
            receipt_grants=body.receipt_sales_user_ids,
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    return ok(message="代创建授权已保存")

def _resolve_private_owner(
    db: Session, current_user, sales_user_id: int | None = None,
) -> tuple[int | None, bool]:
    """私海筛选的 owner：当前登录用户绑定的 OKKI 账号。

    返回 (okki_user_id, okki_bound)：未绑定时无从判定私海，调用方返回空列表 +
    okki_bound=False，前端据此提示去「系统管理 → 外部账号绑定」。
    """
    actor_id = _user_id(current_user)
    owner_user_id = sales_user_id or actor_id
    if actor_id is None or owner_user_id is None:
        raise HTTPException(403, "无法确认用户身份")
    try:
        delegation_service.ensure_can_delegate(db, actor_id, owner_user_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    okki_user_id = xiaoman_service.resolve_okki_user_id(db, owner_user_id)
    return okki_user_id, okki_user_id is not None


@router.get("/customers/search", summary="Search invoice customers")
def search_customers(
    keyword: str | None = Query(None),
    private_only: bool = Query(False, description="仅显示私海客户（owner 含当前用户绑定的 OKKI 账号）"),
    sales_user_id: int | None = Query(None, gt=0),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user=Depends(_PRICE_PAGE_READ),
):
    owner_okki_id = None
    payload: dict = {}
    if private_only:
        owner_okki_id, bound = _resolve_private_owner(db, current_user, sales_user_id)
        if not bound:
            return ok({"items": [], "okki_bound": False})
        # okki_bound 只随私海请求返回：非私海请求不知道绑定状态，回 True 会把
        # 前端「未绑定」提示错误冲掉（对抗性审查 2026-07-14）
        payload["okki_bound"] = True
    payload["items"] = product_service.search_customers(
        db, keyword=keyword, limit=limit, owner_okki_id=owner_okki_id,
    )
    return ok(payload)


@router.get("/customers/options", summary="Search invoice customers and contacts together")
def search_customer_options(
    keyword: str | None = Query(None, max_length=200),
    private_only: bool = Query(True),
    sales_user_id: int | None = Query(None, gt=0),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    owner_okki_id = None
    payload: dict = {}
    if private_only:
        owner_okki_id, bound = _resolve_private_owner(db, current_user, sales_user_id)
        payload["okki_bound"] = bound
        if not bound:
            return ok({**payload, "items": [], "total": 0, "has_more": False})
    return ok({**payload, **customer_picker_service.search_options(
        db, keyword=keyword, owner_okki_id=owner_okki_id, offset=offset, limit=limit,
    )})


@router.get("/customers/availability", summary="Verify a selected customer against live OKKI")
def get_customer_availability(
    customer_id: str = Query(..., pattern=r"^[1-9][0-9]{0,19}$"),
    private_only: bool = Query(True),
    sales_user_id: int | None = Query(None, gt=0),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    owner_okki_id = None
    if private_only:
        owner_okki_id, bound = _resolve_private_owner(db, current_user, sales_user_id)
        if not bound:
            raise HTTPException(409, "未绑定 OKKI，暂无法核对私海客户")
    try:
        result = customer_picker_service.check_availability(db, customer_id=customer_id, owner_okki_id=owner_okki_id)
        db.commit()  # Persist a refreshed provider token only; no invoice/overlay writes.
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from exc
    except okki_client.OkkiApiError as exc:
        db.rollback()
        raise HTTPException(502, "暂时无法核对小满客户，请稍后重试") from exc
    return ok(result)


@router.get("/customers/contacts", summary="Search customers by contact name")
def search_customer_contacts(
    keyword: str | None = Query(None),
    company_id: str | None = Query(None, max_length=64),
    private_only: bool = Query(False),
    sales_user_id: int | None = Query(None, gt=0),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    # 联系人含邮箱/电话 PII，口径对齐 contact-defaults：录入场景专用
    current_user=Depends(require_permission("invoice:write")),
):
    owner_okki_id = None
    payload: dict = {}
    if private_only:
        owner_okki_id, bound = _resolve_private_owner(db, current_user, sales_user_id)
        if not bound:
            return ok({"items": [], "okki_bound": False})
        payload["okki_bound"] = True  # 同 search：非私海请求不返回该字段
    payload["items"] = product_service.search_customer_contacts(
        db, keyword=keyword, company_id=company_id,
        owner_okki_id=owner_okki_id, limit=limit,
    )
    return ok(payload)


@router.get("/customers/contact-defaults", summary="Latest contact snapshot for a customer")
def get_customer_contact_defaults(
    customer_id: str = Query(..., min_length=1, max_length=64),
    exclude_order_id: str | None = Query(
        None, max_length=64,
        description="排除本发票已对应的 OKKI 订单，截图导入时避免把自己算作历史单",
    ),
    db: Session = Depends(get_db),
    # 录入页复用客户联系快照和历史备注；沿用组织级共享，不做发票数据范围过滤
    _user=Depends(require_permission("invoice:write")),
):
    return ok(service.get_customer_contact_defaults(db, customer_id, exclude_order_id=exclude_order_id))


class CustomerSyncPayload(BaseModel):
    company_name: str = Field(min_length=1, max_length=256)


@router.post("/customers/sync-from-okki", summary="按公司名从 OKKI 同步单个客户最新资料")
def sync_customer_from_okki(
    body: CustomerSyncPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    """OKKI 只读拉取，事务内更新镜像负责人、overlay 与审计。"""
    try:
        result = customer_sync_service.sync_customer_from_okki(
            db, company_name=body.company_name, operator_id=_user_id(current_user),
        )
        db.commit()  # Mirror, overlay, audit and possible token refresh commit together.
    except customer_sync_service.CustomerSyncError as exc:
        db.rollback()
        logger.warning("Customer sync rejected operator=%s", _user_id(current_user))
        print(f"[customer-sync] rejected operator={_user_id(current_user)}", flush=True)
        raise HTTPException(400, str(exc)) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Customer sync persistence failed: %s", type(exc).__name__)
        print(f"[customer-sync] persistence failed: {type(exc).__name__}", flush=True)
        raise HTTPException(503, "客户同步保存失败，请刷新核对后重试；持续失败请联系管理员检查客户同步写入权限") from None
    return ok(result)


@router.get("/products/filter-options", summary="Cascading product filter options")
def get_product_filter_options(
    model: str | None = Query(None),
    color: str | None = Query(None),
    size: str | None = Query(None),
    unit: str | None = Query(None),
    db: Session = Depends(get_db),
    _user=Depends(_READ_OR_WRITE),
):
    return ok(product_service.get_filter_options(db, model=model, color=color, size=size, unit=unit))


@router.get("/products/match", summary="Match one product by model/color/size/unit")
def match_product(
    model: str = Query(...),
    color: str = Query(...),
    size: str = Query(...),
    unit: str = Query(...),
    db: Session = Depends(get_db),
    _user=Depends(_READ_OR_WRITE),
):
    return ok(product_service.match_product(db, model=model, color=color, size=size, unit=unit))


@router.get("/products/entry-options", summary="Candidates for free-form production entry")
def get_entry_options(
    db: Session = Depends(get_db),
    _user=Depends(_READ_OR_WRITE),
):
    return ok(product_service.get_entry_options(db))


@router.post("/import/preview", summary="Preview pasted invoice lines")
def preview_invoice_import(
    body: InvoiceImportPreviewRequest,
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:write")),
):
    try:
        result = import_service.preview_import(
            db,
            customer_id=body.customer_id,
            order_type=body.order_type,
            currency=body.currency,
            raw_rows=[row.model_dump() for row in body.rows],
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return ok(result)


@router.post("/import/screenshot/preview", summary="Recognize and preview one OKKI order screenshot")
async def preview_invoice_screenshot(
    image: UploadFile = File(...),
    order_type: str = Query("stock", pattern="^(stock|production|presale)$"),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    user_id = _user_id(current_user)
    if user_id is None:
        raise HTTPException(403, "无法确认用户身份")
    try:
        image_bytes = await _read_screenshot_upload(image)
        result = screenshot_import_service.recognize_preview(
            db,
            image_bytes=image_bytes,
            content_type=image.content_type or "application/octet-stream",
            order_type=order_type,
            actor_user_id=user_id,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - AI/provider failures are reported and surfaced safely
        logger.warning("OKKI screenshot recognition failed: %s", type(exc).__name__)
        print(f"[invoice_screenshot] recognition failed: {type(exc).__name__}", flush=True)
        raise HTTPException(502, "AI 识别服务暂不可用，请稍后重试") from exc
    return ok(result)


async def _read_screenshot_upload(image: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while chunk := await image.read(_UPLOAD_CHUNK_BYTES):
        total += len(chunk)
        if total > _MAX_SCREENSHOT_BYTES:
            raise ValueError("截图不能超过 10MB")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/import/screenshot/resolve", summary="Re-resolve an OKKI screenshot preview")
def resolve_invoice_screenshot(
    body: ScreenshotResolveRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    user_id = _user_id(current_user)
    if user_id is None:
        raise HTTPException(403, "无法确认用户身份")
    try:
        result = screenshot_import_service.resolve_preview(
            db, request=body, actor_user_id=user_id,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return ok(result)


@router.get("/custom-products", summary="List sunk custom products")
def list_custom_products(
    keyword: str | None = Query(None),
    db: Session = Depends(get_db),
    _user=Depends(_PRICE_PAGE_READ),
):
    return ok({"items": product_service.list_custom_products(db, keyword=keyword)})


@router.post("/custom-products/reconcile", summary="Backfill okki IDs for custom products")
def reconcile_custom_products(
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:admin")),
):
    result = product_service.reconcile_custom_products(db)
    db.commit()
    return ok(result)


# ── pricing ──────────────────────────────────────────────────

@router.get("/price/accessory-candidates", summary="Search active OKKI accessory candidates")
def search_accessory_candidates(
    keyword: str | None = Query(None),
    db: Session = Depends(get_db),
    # Shared price-page read guard: require_any_permission is defined in _PRICE_PAGE_READ.
    _user=Depends(_PRICE_PAGE_READ),
):
    try:
        items = accessory_price_service.search_candidates(db, keyword=keyword)
    except accessory_price_service.AccessoryCatalogUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return ok({"items": items})


@router.get("/price/accessories", summary="List accessory standard prices")
def list_accessory_prices(
    keyword: str | None = Query(None),
    customer_id: str | None = Query(None, max_length=64),
    active_only: bool = Query(False),
    currency: str | None = Query(None, max_length=8),
    db: Session = Depends(get_db),
    _user=Depends(_PRICE_PAGE_READ),
):
    try:
        items = accessory_price_service.list_prices(
            db,
            keyword=keyword,
            customer_id=customer_id,
            active_only=active_only,
            currency=currency,
        )
    except accessory_price_service.AccessoryCatalogUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return ok({"items": items})


@router.post("/price/accessories", summary="Create/update an accessory standard price")
def upsert_accessory_price(
    body: AccessoryPricePayload,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = price_authority.begin_write(db, current_user, "invoice_price:write")
    try:
        row = accessory_price_service.upsert_price(db, body, _user_id(current_user))
        db.commit()
    except accessory_price_service.AccessoryCatalogUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        if _is_accessory_price_duplicate(exc):
            logger.warning("配件标准价产品/SKU 唯一约束冲突: %s", exc)
            print(f"[invoice] accessory price duplicate: {exc}", flush=True)
            raise HTTPException(
                400,
                "该 OKKI 产品/SKU 已配置配件标准价，请刷新列表后编辑现有记录",
            ) from exc
        logger.warning("配件标准价写入完整性错误: %s", exc)
        print(f"[invoice] accessory price integrity error: {exc}", flush=True)
        raise
    return ok({"id": row.id}, message="已保存")


def _is_accessory_price_duplicate(exc: IntegrityError) -> bool:
    original = exc.orig
    args = getattr(original, "args", ())
    message = " ".join(str(part) for part in args) or str(original)
    if args and args[0] == 1062:
        return "uq_ark_std_accessory_sku" in message or "uq_std_price_local_sku" in message
    sqlite_message = str(original).lower()
    if "unique constraint failed: ark_std_prices.local_sku_id" in sqlite_message:
        return True
    return "unique constraint failed" in sqlite_message and all(
        column in sqlite_message
        for column in (
            "ark_std_prices.product_kind",
            "ark_std_prices.product_id",
            "ark_std_prices.sku_id",
        )
    )


@router.delete("/price/accessories/{price_id}", summary="Delete an accessory standard price")
def delete_accessory_price(
    price_id: int,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    _user = price_authority.begin_write(db, _user, "invoice_price:write")
    if not accessory_price_service.delete_price(db, price_id):
        raise HTTPException(404, "配件价格记录不存在")
    db.commit()
    return ok(message="已删除")

@router.get("/price/resolve", summary="Resolve standard + customer price for a line")
def resolve_price(
    customer_id: str | None = Query(None),
    product_display: str = Query(...),
    length: str = Query(...),
    unit: str = Query(...),
    color: str = Query(...),
    db: Session = Depends(get_db),
    _user=Depends(_READ_OR_WRITE),
):
    return ok(price_service.resolve_price(
        db,
        customer_id=customer_id,
        product_display=product_display,
        length=length,
        unit=unit,
        color=color,
    ))


@router.get("/price/std", summary="List standard price matrix")
def list_std_prices(
    series_grade: str | None = Query(None),
    db: Session = Depends(get_db),
    _user=Depends(_PRICE_PAGE_READ),
):
    return ok({"items": price_service.list_std_prices(db, series_grade=series_grade)})


class StdPricePayload(BaseModel):
    id: int | None = None
    series_grade: str = Field(..., max_length=128)
    length: str = Field(..., max_length=32)
    weight_unit: str = Field(..., max_length=32)
    color_type: str = Field(..., pattern="^(solid|piano|ombre|balayage)$")
    price: Decimal = Field(..., ge=0)
    currency: str = Field(default="USD", max_length=8)


@router.post("/price/std", summary="Create/update one standard price cell")
def upsert_std_price(
    body: StdPricePayload,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = price_authority.begin_write(db, current_user, "invoice:admin")
    try:
        price_service.upsert_std_price(
            db,
            series_grade=body.series_grade,
            length=body.length,
            weight_unit=body.weight_unit,
            color_type=body.color_type,
            price=body.price,
            currency=body.currency,
            user_id=_user_id(current_user),
            price_id=body.id,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(message="已保存")


@router.delete("/price/std/{price_id}", summary="Delete one standard price cell")
def delete_std_price(
    price_id: int,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    _user = price_authority.begin_write(db, _user, "invoice:admin")
    if not price_service.delete_std_price(db, price_id):
        raise HTTPException(404, "价格记录不存在")
    db.commit()
    return ok(message="已删除")


@router.post("/price/import", summary="Import the business price workbook (价格表+颜色对照表)")
def import_price_workbook(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    content = file.file.read()
    current_user = price_authority.begin_write(db, current_user, "invoice:admin")
    result = price_service.import_price_workbook(db, content, user_id=_user_id(current_user))
    db.commit()
    return ok(result)


@router.get("/price/color-types", summary="List color type mapping")
def list_color_types(
    db: Session = Depends(get_db),
    _user=Depends(_PRICE_PAGE_READ),
):
    return ok({"items": price_service.list_color_types(db)})


class ColorTypePayload(BaseModel):
    color_code: str = Field(..., max_length=64)
    color_type: str = Field(..., pattern="^(solid|piano|ombre|balayage)$")


@router.post("/price/color-types", summary="Create/update a color type mapping")
def upsert_color_type(
    body: ColorTypePayload,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    _user = price_authority.begin_write(db, _user, "invoice:admin")
    price_service.upsert_color_type(db, color_code=body.color_code, color_type=body.color_type)
    db.commit()
    return ok(message="已保存")


@router.delete("/price/color-types/{entry_id}", summary="Delete a color type mapping")
def delete_color_type(
    entry_id: int,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    _user = price_authority.begin_write(db, _user, "invoice:admin")
    if not price_service.delete_color_type(db, entry_id):
        raise HTTPException(404, "映射不存在")
    db.commit()
    return ok(message="已删除")


@router.get("/price/customer-rules", summary="List customer price rules")
def list_customer_rules(
    keyword: str | None = Query(None),
    db: Session = Depends(get_db),
    _user=Depends(_PRICE_PAGE_READ),
):
    return ok({"items": price_service.list_customer_rules(db, keyword=keyword)})


@router.get("/price/customer-rules/by-customer/{customer_id}", summary="Rule for one customer")
def get_customer_rule(
    customer_id: str,
    db: Session = Depends(get_db),
    _user=Depends(_READ_OR_WRITE),
):
    return ok(price_service.get_customer_rule(db, customer_id))


class CustomerRulePayload(BaseModel):
    customer_id: str = Field(..., max_length=64)
    customer_name: str | None = Field(None, max_length=256)
    adjust_type: str = Field(..., pattern="^(fixed|percent)$")
    adjust_value: Decimal
    enabled: bool = True
    preferred_template: str | None = Field(None, max_length=8)
    remark: str | None = Field(None, max_length=512)


@router.post("/price/customer-rules", summary="Create/update a customer price rule")
def upsert_customer_rule(
    body: CustomerRulePayload,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = price_authority.begin_write(db, current_user, "invoice:admin")
    price_service.upsert_customer_rule(
        db,
        customer_id=body.customer_id,
        customer_name=body.customer_name,
        adjust_type=body.adjust_type,
        adjust_value=body.adjust_value,
        enabled=body.enabled,
        preferred_template=body.preferred_template,
        remark=body.remark,
        user_id=_user_id(current_user),
    )
    db.commit()
    return ok(message="已保存")


@router.delete("/price/customer-rules/{rule_id}", summary="Delete a customer price rule")
def delete_customer_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
):
    _user = price_authority.begin_write(db, _user, "invoice:admin")
    if not price_service.delete_customer_rule(db, rule_id):
        raise HTTPException(404, "规则不存在")
    db.commit()
    return ok(message="已删除")


# ── OKKI push settings ───────────────────────────────────────

class XiaomanSettingsPayload(BaseModel):
    generic_product_no: str | None = Field(None, max_length=64)
    generic_sku_id: int | None = None
    default_order_status: str | None = Field(None, max_length=64)
    default_currency: str = Field("USD", max_length=8)
    # None = 保持现有 token 不变；空字符串 = 清除；其他 = 覆盖
    access_token: str | None = None
    token_expires_at: datetime | None = None


@router.get("/xiaoman/settings", summary="Get OKKI push settings")
def get_xiaoman_settings(
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:admin")),
):
    return ok(xiaoman_service.serialize_settings(xiaoman_service.get_settings_row(db)))


@router.put("/xiaoman/settings", summary="Update OKKI push settings")
def update_xiaoman_settings(
    body: XiaomanSettingsPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:admin")),
):
    try:
        row = xiaoman_service.update_settings(
            db,
            generic_product_no=body.generic_product_no,
            generic_sku_id=body.generic_sku_id,
            default_order_status=body.default_order_status,
            default_currency=body.default_currency,
            access_token=body.access_token,
            token_expires_at=body.token_expires_at,
            user_id=_user_id(current_user),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(xiaoman_service.serialize_settings(row), message="已保存")


@router.get("/xiaoman/settings/resolve-product", summary="Resolve generic product by product_no")
def resolve_xiaoman_product(
    product_no: str = Query(..., min_length=1, max_length=64),
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:admin")),
):
    resolved = xiaoman_service.resolve_generic_product(db, product_no.strip())
    return ok({"found": resolved is not None, "product": resolved})


@router.post("/xiaoman/settings/fetch-token", summary="Fetch OKKI access token via client_credentials")
def fetch_xiaoman_token(
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:admin")),
):
    try:
        okki_client.ensure_access_token(db, force=True)
    except okki_client.OkkiApiError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    row = xiaoman_service.get_settings_row(db)
    return ok(xiaoman_service.serialize_settings(row), message="Token 已获取")


@router.get("/xiaoman/enums", summary="OKKI order enums (status/currency/price contract)")
def get_xiaoman_enums(
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:admin")),
):
    try:
        enums = okki_client.get_order_enums(db)
    except okki_client.OkkiApiError as exc:
        raise HTTPException(400, str(exc))
    db.commit()  # 惰性 token 获取可能更新了 settings 行
    return ok(enums)


# ── invoices ─────────────────────────────────────────────────

InvoiceOrderIdFilter = Annotated[str | None, Query(pattern=r"^[1-9][0-9]*$", max_length=64)]
InvoiceOrderTypeFilter = Annotated[str | None, Query(pattern="^(stock|production|presale)$")]


@router.get("/invoices", summary="Invoice list")
def list_invoices(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = Query(None),
    order_id: InvoiceOrderIdFilter = None,
    status: str | None = Query(None),
    order_type: InvoiceOrderTypeFilter = None,
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    overview_metric: service.OverviewMetric | None = Query(None),
    sort_field: str = "",
    sort_order: str = "",
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    if _can_read_all(current_user):
        created_by = None  # 全量范围，不过滤
        viewer_user_id = None
    else:
        viewer_user_id = _user_id(current_user)
        if viewer_user_id is None:
            # fail-closed：身份解析不出时宁可拒绝，不能落到"不过滤=全量"
            raise HTTPException(403, "无法确认用户身份，禁止访问发票列表")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    items, total = service.list_invoices(
        db, sort_field=sort_field, sort_order=sort_order, page=page, page_size=page_size, keyword=keyword, order_id=order_id, status=status, order_type=order_type,
        created_by=created_by if _can_read_all(current_user) else None,
        viewer_user_id=None if _can_read_all(current_user) else viewer_user_id,
        user=current_user, date_from=date_from, date_to=date_to, overview_metric=overview_metric,
    )
    from app.invoice.document_anomalies import annotate
    annotate(db, current_user, items)
    return ok({"total": total, "page": page, "page_size": page_size, "items": items})


# 固定路径必须注册在 /invoices/{invoice_id} 之前（cerebrum 2026-05-20：路径参数吞噬）

@router.get("/invoices/summary", summary="Invoice order metrics for the visible date range")
def invoice_summary(
    date_from: date = Query(...),
    date_to: date = Query(...),
    keyword: str | None = Query(None),
    order_id: InvoiceOrderIdFilter = None,
    status: str | None = Query(None),
    order_type: InvoiceOrderTypeFilter = None,
    overview_metric: service.OverviewMetric | None = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    if date_from > date_to:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    can_read_all = _can_read_all(current_user)
    viewer_user_id = None if can_read_all else _user_id(current_user)
    if not can_read_all and viewer_user_id is None:
        raise HTTPException(403, "无法确认用户身份，禁止访问发票统计")
    return ok(service.summarize_invoices(
        db, date_from=date_from, date_to=date_to, viewer_user_id=viewer_user_id, user=current_user,
        keyword=keyword, order_id=order_id, status=status, order_type=order_type, overview_metric=overview_metric,
    ))


StockMonth = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


def _stock_monthly_report(db: Session, current_user, month: str) -> dict:
    current_user = read_authority.current_user(db, current_user)  # 与订单列表、概览同一读取权限
    viewer_user_id = None if _can_read_all(current_user) else _user_id(current_user)
    if viewer_user_id is None and not _can_read_all(current_user):
        raise HTTPException(403, "无法确认用户身份，禁止访问库存月报")
    return stock_monthly_service.build_report(db, month=month, user=current_user, viewer_user_id=viewer_user_id)


@router.get("/invoices/stock-monthly", summary="Monthly stock-order statistics by salesperson and team")
def get_stock_monthly(
    month: StockMonth,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return ok(_stock_monthly_report(db, current_user, month))


@router.get("/invoices/stock-monthly/export", summary="Export monthly stock-order statistics as Excel")
def export_stock_monthly(
    month: StockMonth,
    team: Annotated[str | None, Query(max_length=32, pattern=r"^(none|\d+)$")] = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    report = _stock_monthly_report(db, current_user, month)
    stream = stock_monthly_export.build_workbook(report, team_key=team)
    filename = quote(f"库存单月度统计_{month}.xlsx")
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}", **read_authority.PRIVATE_HEADERS},
    )


@router.get("/invoices/suggest-no", summary="Suggested invoice number for a new invoice")
def suggest_invoice_no(
    order_type: str = Query("stock", pattern="^(stock|production|presale)$"),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    return ok({"invoice_no": service.suggest_invoice_no(db, _user_id(current_user), order_type)})


@router.get("/invoices/check-no", summary="Check invoice number availability")
def check_invoice_no(
    invoice_no: str = Query(..., min_length=1, max_length=64),
    exclude_id: int | None = Query(None, description="编辑既有发票时排除自身"),
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:write")),
):
    return ok({"available": not service.invoice_no_exists(db, invoice_no.strip(), exclude_id=exclude_id)})


@router.get("/invoices/previous-no", summary="Previous invoice number of the same salesperson and order type")
def previous_invoice_no(
    sales_user_id: int = Query(..., gt=0),
    order_type: str = Query(..., pattern="^(stock|production|presale)$"),
    exclude_id: int | None = Query(None, description="编辑既有发票时排除自身"),
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:write")),
):
    return ok({"previous_invoice_no": service.previous_invoice_no(db, sales_user_id, order_type, exclude_id=exclude_id)})


@router.get("/invoices/merchandiser-options", summary="Active users with the 跟单员 role")
def merchandiser_options(
    db: Session = Depends(get_db),
    _user=Depends(require_permission("invoice:write")),
):
    return ok({"items": delegation_service.list_merchandisers(db)})


def _write_invoice_or_400(db: Session, write):
    """执行发票写入（service 调用 + commit），业务校验失败与唯一约束竞态统一转 400。

    IntegrityError 必须覆盖整个写入：service 末尾的 flush 就会把 INSERT/UPDATE
    发往 DB，竞态冲突（预查通过后另一会话先落库）在 flush 处就抛，只包 commit 接不住。
    """
    try:
        result = write()
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    except IntegrityError as exc:
        db.rollback()  # flush/commit 失败必须 rollback，否则 session 污染（cerebrum 2026-05-26）
        logger.warning("invoice 写入唯一约束冲突: %s", exc)
        print(f"[invoice] integrity error on write: {exc}", flush=True)
        constraint = str(getattr(exc, "orig", exc))
        if "item_group" in constraint:
            raise HTTPException(400, "分组键或名称已被占用，请修改后重试")
        if "uq_invoice_source_order" in constraint or "source_order_id" in constraint:
            raise HTTPException(400, "该 OKKI 订单已导入，请勿重复创建")
        if "uq_invoice_source_image" in constraint or "source_image_sha256" in constraint:
            raise HTTPException(400, "这张 OKKI 截图已创建过发票，请勿重复导入")
        raise HTTPException(400, "发票号已被占用（并发冲突），请修改后重试")


@router.post("/invoices", summary="Create invoice", status_code=201)
def create_invoice(
    body: InvoiceCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    invoice = _write_invoice_or_400(
        db, lambda: service.create_invoice(db, body, user_id=_user_id(current_user)),
    )
    db.refresh(invoice)
    invoice = service.get_invoice(db, invoice.id)
    return ok(service.serialize_editor_detail(invoice, db, current_user))


@router.post("/import/screenshot/create", summary="Create invoice from a signed screenshot preview", status_code=201)
def create_invoice_from_screenshot(
    body: InvoiceCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    user_id = _user_id(current_user)
    if user_id is None:
        raise HTTPException(403, "无法确认用户身份")
    invoice = _write_invoice_or_400(
        db,
        lambda: service.create_invoice(
            db,
            body,
            user_id=user_id,
            allow_screenshot_source=True,
        ),
    )
    db.refresh(invoice)
    invoice = service.get_invoice(db, invoice.id)
    return ok(service.serialize_editor_detail(invoice, db, current_user))


@router.get("/invoices/{invoice_id}", summary="Invoice detail")
def get_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    invoice = service.get_invoice(db, invoice_id)
    if not invoice:
        raise HTTPException(404, "发票不存在")
    _ensure_invoice_visible(db, invoice, current_user)
    return ok(service.serialize_editor_detail(invoice, db, current_user))


@router.put("/invoices/{invoice_id}", summary="Update invoice")
def update_invoice(
    invoice_id: int,
    body: InvoiceUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:write")),
):
    from app.invoice import edit_authority
    invoice, current_user, receipt_rows = edit_authority.prepare(db, invoice_id, current_user, "invoice:write", allow_portal_delegate=True)
    invoice = _write_invoice_or_400(
        db, lambda: service.update_invoice(db, invoice, body, user_id=_user_id(current_user), receipt_rows=receipt_rows,
            order_only_delegate=edit_authority.portal_delegate_only(invoice, current_user)),
    )
    invoice = service.get_invoice(db, invoice.id)
    return ok(service.serialize_editor_detail(invoice, db, current_user))


@router.delete("/invoices/{invoice_id}", summary="Delete invoice")
def delete_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:delete")),
):
    from app.invoice import edit_authority
    invoice, current_user = edit_authority.prepare_local(db, invoice_id, current_user, "invoice:delete")
    try:
        service.delete_invoice(db, invoice, actor_id=_user_id(current_user))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    db.commit()
    return ok(message="已删除")


@router.post("/invoices/{invoice_id}/validate", summary="Validate invoice before sync")
def validate_invoice(
    invoice_id: int,
    db: Session = Depends(get_db),
    # mutates invoice.status -> read-only users must not reach it
    current_user=Depends(require_any_permission("invoice:write", "invoice:sync")),
):
    from app.invoice import edit_authority
    invoice, current_user = edit_authority.prepare_local(db, invoice_id, current_user, "invoice:write", "invoice:sync", any_permission=True, allow_portal_delegate=True)
    try:
        issues = service.mark_ready_if_valid(invoice)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return ok({"ok": not issues, "issues": issues})


@router.post("/invoices/{invoice_id}/sync", summary="Sync invoice to Xiaoman")
def sync_invoice(
    invoice_id: int,
    prefer: str | None = Header(None),
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:sync")),
):
    from app.invoice import order_sync_queue
    from fastapi.responses import JSONResponse
    from fastapi.encoders import jsonable_encoder
    asynchronous = 'respond-async' in [part.strip().lower() for part in (prefer or '').split(',')]
    task, created = order_sync_queue.accept(db, invoice_id, current_user, with_created=True)
    if not asynchronous and created:
        # Both HTTP modes own the same durable instruction before token or POST work.
        db.rollback(); db.expire_all()
        order_sync_queue.execute(db, task['id'], propagate_errors=True)
        db.rollback(); db.expire_all()
        # Authority may have changed during provider I/O. Never return the worker's
        # unfiltered result or inherit its original employee's former scope.
        task = order_sync_queue.read_task(db, invoice_id, task['id'], current_user)
    if not asynchronous and task and not created and task['status'] == 'uncertain':
        raise HTTPException(409, task['message'], headers={'Cache-Control':'private, no-store', 'X-Ark-Order-Sync':task['id']})
    if not asynchronous and task and created and task.get('result') is not None:
        result = task['result']
    elif not asynchronous and task and task['status'] in {'done', 'failed'}:
        result = task.get('result') or {'ok':task['status']=='done', 'message':task['message']}
    else:
        result = {'accepted':True, 'task':task, 'message':task['message'] if task else '原同步任务已变化，请刷新订单核对', 'ok':False}
    return JSONResponse(jsonable_encoder(ok(result)), headers={"Cache-Control":"private, no-store"})


@router.get('/invoices/{invoice_id}/sync-task', summary='Read current ordinary order sync task')
def get_order_sync_task(invoice_id: int, db: Session = Depends(get_db),
                        current_user=Depends(require_permission('invoice:sync'))):
    from app.invoice import order_sync_queue
    from fastapi.responses import JSONResponse
    from fastapi.encoders import jsonable_encoder
    return JSONResponse(jsonable_encoder(ok(order_sync_queue.current(db, invoice_id, current_user))),
                        headers={'Cache-Control': 'private, no-store'})


class ResolveSyncUncertainPayload(BaseModel):
    resolution: str = Field(..., pattern="^(bind_order|confirm_not_created|confirm_existing|close_before_send)$")
    reason: str = Field(..., min_length=2, max_length=500)
    sync_task_id: str | None = Field(None, max_length=64)
    xiaoman_order_no: str | None = Field(None, max_length=64)
    # Recovery accepts explicitly typed order IDs and order numbers; neither is guessed.
    xiaoman_order_id: str | None = Field(None, max_length=64)


@router.post(
    "/invoices/{invoice_id}/sync-uncertain/resolve",
    summary="Resolve an uncertain first OKKI push",
)
def resolve_sync_uncertain(
    invoice_id: int,
    body: ResolveSyncUncertainPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:admin")),
):
    if body.resolution == 'close_before_send':
        from app.invoice import order_sync_queue
        result = order_sync_queue.resolve_original_order_review(db, invoice_id, body.sync_task_id,
                                                           current_user, body.reason.strip())
    else:
        from app.invoice import sync_recovery
        result = sync_recovery.resolve(db, invoice_id, current_user, resolution=body.resolution,
            reason=body.reason.strip(), xiaoman_order_id=body.xiaoman_order_id,
            xiaoman_order_no=body.xiaoman_order_no)
    from fastapi.responses import JSONResponse
    from fastapi.encoders import jsonable_encoder
    return JSONResponse(jsonable_encoder(ok(result)), headers={"Cache-Control":"private, no-store"})


@router.get("/invoices/{invoice_id}/sync-logs", summary="OKKI push audit logs")
def get_sync_logs(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    invoice = service.get_invoice(db, invoice_id)
    if not invoice:
        raise HTTPException(404, "发票不存在")
    _ensure_invoice_visible(db, invoice, current_user)
    return ok({"items": xiaoman_service.list_sync_logs(db, invoice_id)})


@router.get("/invoices/{invoice_id}/export/excel", summary="Export invoice Excel")
def export_excel(
    invoice_id: int,
    template: Literal["leshine_pi"] | None = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    invoice = service.get_invoice(db, invoice_id)
    if not invoice:
        raise HTTPException(404, "发票不存在")
    _ensure_invoice_visible(db, invoice, current_user)
    if template == "leshine_pi":
        from app.invoice.pi_template import build_workbook
        stream = build_workbook(invoice)
    else:
        stream = export_service.build_invoice_workbook(invoice)
    filename = quote(f"{invoice.invoice_no}.xlsx")
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.get("/invoices/{invoice_id}/export/print", summary="Printable invoice HTML")
def export_print_html(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    invoice = service.get_invoice(db, invoice_id)
    if not invoice:
        raise HTTPException(404, "发票不存在")
    _ensure_invoice_visible(db, invoice, current_user)
    return HTMLResponse(export_service.build_print_html(invoice))


@router.get("/invoices/{invoice_id}/export/pdf", summary="Export invoice PDF")
def export_pdf(
    invoice_id: int,
    template: Literal["leshine_pi"] | None = Query(None),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    current_user = read_authority.current_user(db, current_user)
    invoice = service.get_invoice(db, invoice_id)
    if not invoice:
        raise HTTPException(404, "发票不存在")
    _ensure_invoice_visible(db, invoice, current_user)
    if template == "leshine_pi":
        from app.invoice.pi_template import build_pdf
        stream = build_pdf(invoice)
    else:
        stream = export_service.build_invoice_pdf(invoice)
    filename = quote(f"{invoice.invoice_no}.pdf")
    return StreamingResponse(
        stream,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


# ── receipt collection_date repair ───────────────────────────

class RepairChangeItem(BaseModel):
    cash_collection_id: str = Field(..., max_length=64)
    new_date: str = Field(..., description="YYYY-MM-DD")


class RepairApplyPayload(BaseModel):
    source_file: str | None = Field(None, max_length=256)
    items: list[RepairChangeItem]


class RepairUnmatchedPayload(BaseModel):
    unmatched: list[dict]


@router.post("/receipt-repair/preview", summary="Dry-run match uploaded workbook to okki_receipts")
def receipt_repair_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    # invoice_repair:read=回款日期修复页面码（063 拆分）；预览是只读试算，apply 仍锁 invoice:admin
    _user=Depends(require_any_permission("invoice_repair:read", "invoice:admin")),
):
    content = file.file.read()
    try:
        rows = receipt_repair_service.parse_workbook(content)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"工作表解析失败: {exc}")
    if not rows:
        raise HTTPException(400, "未从工作表读到有效数据行")
    plan = receipt_repair_service.build_plan(db, rows, source_file=file.filename or "")
    return ok(plan)


@router.post("/receipt-repair/apply", summary="Apply confirmed collection_date fixes")
def receipt_repair_apply(
    body: RepairApplyPayload,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("invoice:admin")),
):
    if not body.items:
        raise HTTPException(400, "没有需要修复的记录")
    result = receipt_repair_service.apply_changes(
        db,
        [it.model_dump() for it in body.items],
        operator_id=_user_id(current_user),
        source_file=body.source_file or "",
    )
    return ok(result, message=f"已修复 {result['applied']} 条")


@router.post("/receipt-repair/export-unmatched", summary="Export unmatched rows as a workbook")
def receipt_repair_export_unmatched(
    body: RepairUnmatchedPayload,
    # 只读导出（axios blob 带 JWT），与 preview 同档；apply 仍锁 invoice:admin
    _user=Depends(require_any_permission("invoice_repair:read", "invoice:admin")),
):
    stream = receipt_repair_service.build_unmatched_workbook(body.unmatched)
    filename = quote("回款日期修复-无法匹配.xlsx")
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


class LinkedSavePayload(BaseModel):
    invoice: InvoiceUpdate
    request_key: str = Field(min_length=16, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    expected_version: str = Field(min_length=64, max_length=64)


def _linked_scope(db, invoice_id, user, *permissions, any_permission=False, allow_portal_delegate=False):
    from app.invoice import linked_execution
    return linked_execution.entry(db, invoice_id, user, *permissions, any_permission=any_permission,
                                  allow_portal_delegate=allow_portal_delegate)


def _linked_result(row, invoice, user):
    from app.invoice import linked_sync_service as linked
    from app.receipt import access
    result = linked.describe(row)
    if result:
        result["active"] = invoice.linked_sync_id == row.id
    action = "super_admin" in user.get("roles", []) or bool(
        {"receipt:read", "receipt:write", "receipt:sync", "receipt:admin"} & set(user.get("permissions", [])))
    if result and not (action and (access.all_access(user) or invoice.sales_user_id == access.user_id(user))):
        receipt = result["steps"]["receipt"]
        visible_receipt = {"status": receipt["status"], "message": "回款已按实际记录核对，详细金额需回款数据权限"}
        if receipt.get("category") in linked.ORDER_READBACK_FAILURES:
            # These messages only describe the visible order and read status.
            visible_receipt.update(category=receipt["category"], message=receipt["message"])
        elif receipt.get("category") == "receipt_balance_mismatch":
            visible_receipt["message"] = "回款余额需人工核对，详细原因需回款数据权限"
        result["steps"] = {**result["steps"], "receipt": visible_receipt}
    if result and service.delegate_flags(invoice, None if _can_read_all(user) else _user_id(user), user)["delegate_portal_followup"]:
        # The order editor may report progress; outbound document details retain their own scope.
        outbound = result["steps"]["outbound"]
        result["steps"] = {**result["steps"], "outbound": {"status": outbound["status"],
            "message": "出库详情请在出库单中按权限查看"}}
    return result


@router.post("/invoices/{invoice_id}/linked-sync", summary="Save invoice and register linked synchronization")
def save_linked(invoice_id: int, body: LinkedSavePayload, db: Session = Depends(get_db),
                user=Depends(require_permission("invoice:write")),
                sync_user=Depends(require_permission("invoice:sync"))):
    from app.invoice import linked_sync_service as linked
    from app.invoice import edit_authority, deleted_outbound_recovery
    deleted_outbound_recovery.before_sync(db, invoice_id, user, body=body)
    invoice, user, receipt_rows = edit_authority.prepare(db, invoice_id, user, "invoice:write", "invoice:sync", linked_body=body, allow_portal_delegate=True)
    try:
        row = linked.create(db, invoice, body, _user_id(user), receipt_rows=receipt_rows,
                            order_only_delegate=edit_authority.portal_delegate_only(invoice, user))
        db.commit()
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(409, str(exc) if isinstance(exc, ValueError) else "提交标识已被使用，请刷新") from exc
    return ok({"operation": _linked_result(row, invoice, user), "invoice": service.serialize_editor_detail(invoice, db, user)})


@router.get("/invoices/{invoice_id}/linked-sync", summary="Read latest linked synchronization result")
def get_linked(invoice_id: int, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    from app.invoice import linked_sync_service as linked
    user = read_authority.current_user(db, user, "invoice:read", "invoice:write", "invoice:sync")
    invoice = service.get_invoice(db, invoice_id)
    if invoice is None:
        raise HTTPException(404, "发票不存在")
    from app.invoice.detail_access import viewer_id
    followup = service.delegate_flags(invoice, viewer_id(user), user)["delegate_portal_followup"]
    _ensure_invoice_visible(db, invoice, user, include_all_delegated=followup,
                            read_permissions=("invoice:read", "invoice:write", "invoice:sync"))
    try:
        row = linked.current(db, invoice)
    except ValueError as error:
        raise HTTPException(409, str(error), headers=read_authority.PRIVATE_HEADERS) from None
    result = _linked_result(row, invoice, user)
    if result:
        result["status"] = linked.observed_status(row)
    # Opening the editor only observes state; all transitions retain write authority.
    return JSONResponse(content=jsonable_encoder(ok(result)), headers=read_authority.PRIVATE_HEADERS)


@router.post("/invoices/{invoice_id}/linked-sync/{identity}/run", summary="Continue only unfinished synchronization steps")
def run_linked(invoice_id: int, identity: str, recheck: bool = False, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    from app.invoice import linked_sync_service as linked
    invoice, user, installed = _linked_scope(db, invoice_id, user, "invoice:sync", allow_portal_delegate=True)
    row = db.get(linked.InvoiceLinkedSync, identity)
    if row is None or row.invoice_id != invoice.id:
        raise HTTPException(404, "关联同步记录不存在")
    try:
        if installed:
            db.commit()  # End current entry authorization before the executor's first phase.
            from app.invoice import linked_execution
            row, invoice, user = linked_execution.run(db, invoice_id, identity, user, recheck=recheck)
        else:
            row = linked.run(db, identity, _user_id(user), recheck=recheck)
        if (not installed and row.status in {'done', 'manual'} and row.steps['order']['status'] == 'done'
                and row.steps['outbound']['status'] != 'done' and invoice.linked_sync_id is None):
            from app.invoice import outbound_followup_service
            outbound = outbound_followup_service.safely_run(db, invoice, user)
            row.steps = {**row.steps, 'outbound': outbound}
            row.status = ('done' if all(step['status'] == 'done' for step in row.steps.values())
                          else 'manual')
            db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    result = _linked_result(row, invoice, user)
    db.commit()
    return ok(result)


@router.post("/invoices/{invoice_id}/linked-sync/{identity}/close", summary="Keep completed results and end a failed workflow")
def close_linked(invoice_id: int, identity: str, db: Session = Depends(get_db),
                 user=Depends(require_permission("invoice:sync"))):
    from app.invoice import linked_sync_service as linked
    user = begin_employee_document_write(db, user, "invoice:sync")
    from app.invoice import edit_authority
    invoice = edit_authority.lock_document(db, invoice_id)
    if invoice is None:
        raise HTTPException(404, "发票不存在")
    # Installed authority returns the current employee id, while customer
    # visibility consumes a JWT-shaped subject. Keep the current scope check.
    scope_user = {**user, 'sub': str(user.get('id') or user.get('sub'))}
    _ensure_invoice_visible(db, invoice, scope_user, include_all_delegated=False)
    row = db.get(linked.InvoiceLinkedSync, identity)
    if row is None or row.invoice_id != invoice.id:
        raise HTTPException(404, "关联同步记录不存在")
    try:
        row = linked.close_failed(db, identity)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return ok(_linked_result(row, invoice, user))


class LinkedResolutionPayload(BaseModel):
    reason: str = Field(min_length=10, max_length=500)
    confirmed: bool


@router.post("/invoices/{invoice_id}/linked-sync/{identity}/resolve", summary="Record administrator manual reconciliation")
def resolve_linked(invoice_id: int, identity: str, body: LinkedResolutionPayload, db: Session = Depends(get_db),
                   user=Depends(require_permission("invoice:admin"))):
    from app.invoice import linked_sync_service as linked
    user = begin_employee_document_write(db, user, "invoice:admin")
    from app.invoice import edit_authority
    invoice = edit_authority.lock_document(db, invoice_id)
    if invoice is None:
        raise HTTPException(404, "发票不存在")
    _ensure_invoice_visible(db, invoice, user, include_all_delegated=False)
    row = db.get(linked.InvoiceLinkedSync, identity)
    if row is None or row.invoice_id != invoice.id:
        raise HTTPException(404, "关联同步记录不存在")
    if not body.confirmed:
        raise HTTPException(400, "请先人工核对小满订单、出库及回款原单")
    try:
        row = linked.resolve_manually(db, identity, _user_id(user), body.reason.strip())
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return ok(_linked_result(row, invoice, user))


from app.invoice.lifecycle_router import router as lifecycle_router
router.include_router(lifecycle_router)

from app.invoice.deletion_router import router as deletion_router
router.include_router(deletion_router)
