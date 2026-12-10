"""内贸订单 service —— 下单、明细维护、发货登记、列表与详情"""

import hashlib
import json
import logging
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from app.core.time import beijing_now, beijing_today

from app.core.list_sort import apply_list_sort

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased, Session
from pydantic import ValidationError

from app.auth.models import ArkUser
from app.domestic import constants as C
from app.domestic import price_review
from app.domestic import commission_service


from app.domestic import (
    attribute_service,
    balance_service,
    shipment_service,
    order_kind_service,
    customer_service,
    pricing_service,
    product_service,
    progress_service,
    routing_service,
    unit_service,
)
from app.domestic.models import (
    DomesticCustomer,
    DomesticItemAppendRequest,
    DomesticItemProgress,
    DomesticItemUnit,
    DomesticOrder,
    DomesticOrderItem,
    DomesticOrderPricingRequest,
    DomesticProduct,
    DomesticReportLog,
    DomesticReportUnit,
    DomesticRouteRule,
    DomesticSkipLog,
    DomesticSkipUnit,
)
from app.domestic.order_query_service import filtered_order_query
from app.domestic.schemas import (
    DraftSubmitRequest,
    ItemShipRequest,
    OrderCreate,
    OrderItemAppend,
    OrderItemInput,
    OrderItemUpdate,
    OrderUpdate,
    ProductAttrs,
    ProductionProductAttrs,
)
from app.system.models import SysDict

logger = logging.getLogger("commission")


class ReviewVersionConflict(ValueError):
    """The page belongs to a previous price-review submission."""

_TEXT_FIELDS = ("guest_name", "hairstyle", "color", "style_requirement", "remark")
_IMAGE_FIELDS = ("hairstyle_images", "color_images", "style_images", "remark_images")
_PUBLIC_PROGRESS_FIELDS = (
    "step_order",
    "process_name",
    "order_qty",
    "completed_qty",
    "skipped_qty",
    "passed_qty",
    "required_qty",
    "reportable_qty",
    "status",
)


def _public_progress_step(step: dict) -> dict:
    """Serialize the public tracking contract without exposing shop-floor metadata."""
    return {field: step[field] for field in _PUBLIC_PROGRESS_FIELDS}


def _order_request_hash(payload: OrderCreate) -> str:
    """Canonical fingerprint used to reject accidental request-id reuse."""
    data = payload.model_dump(mode="json", exclude={"request_id"})
    if data.get("expected_commission_allocations") is None:
        data.pop("expected_commission_allocations", None)
    # Preserve persisted fingerprints for requests created before the optional field existed.
    for item in data["items"]:
        for field in ("guest_name", "guest_order_date"):
            if item.get(field) is None:
                item.pop(field, None)
    encoded = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _item_append_request_hash(payload: OrderItemAppend) -> str:
    data = payload.model_dump(mode="json", exclude={"request_id"})
    for field in ("guest_name", "guest_order_date"):
        if data.get(field) is None:
            data.pop(field, None)
    encoded = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _pricing_request_hash(
    *,
    operation: str,
    target_customer_id: int,
    expected_quotes: list,
    update_fields: dict | None = None,
) -> str:
    canonical_quotes = sorted(
        (quote.model_dump(mode="json") for quote in expected_quotes),
        key=lambda quote: quote["item_id"],
    )
    encoded = json.dumps(
        {
            "operation": operation,
            "target_customer_id": target_customer_id,
            "expected_quotes": canonical_quotes,
            "update_fields": update_fields or {},
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _pricing_replay_or_none(
    db: Session,
    *,
    order_id: int,
    request_id: str,
    request_hash: str,
) -> dict | None:
    existing = db.query(DomesticOrderPricingRequest).filter(
        DomesticOrderPricingRequest.order_id == order_id,
        DomesticOrderPricingRequest.request_id == request_id,
    ).first()
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise ValueError("该定价请求号已用于不同内容，请使用新的请求号后重试")
    result = dict(existing.result_json)
    result["replayed"] = True
    return result


def _store_pricing_result(
    db: Session,
    *,
    order_id: int,
    request_id: str,
    operation: str,
    request_hash: str,
    result: dict,
) -> None:
    db.add(DomesticOrderPricingRequest(
        order_id=order_id,
        request_id=request_id,
        operation=operation,
        request_hash=request_hash,
        result_json=result,
    ))
    db.flush()


def _lock_draft_items(db: Session, order_id: int) -> list[DomesticOrderItem]:
    return (
        db.query(DomesticOrderItem)
        .filter(DomesticOrderItem.order_id == order_id)
        .order_by(DomesticOrderItem.id.asc())
        .populate_existing()
        .with_for_update()
        .all()
    )


def _validate_expected_item_set(
    items: list[DomesticOrderItem], expected_quotes: list
) -> None:
    current_ids = {item.id for item in items}
    expected_ids = {quote.item_id for quote in expected_quotes}
    if current_ids != expected_ids:
        raise ValueError("草稿明细已变化，请刷新订单后重新确认价格")


def _lock_and_validate_saved_item_quotes(
    db: Session,
    *,
    customer: DomesticCustomer,
    items: list[DomesticOrderItem],
    expected_quotes: list,
    allow_zero_manual: bool = False,
) -> list[pricing_service.LockedOrderQuote]:
    expected_by_id = {quote.item_id: quote for quote in expected_quotes}
    product_ids = {item.product_id for item in items}
    products = {
        product.id: product
        for product in db.query(DomesticProduct).filter(
            DomesticProduct.id.in_(product_ids or {0})
        ).all()
    }
    item_products = []
    for item in items:
        product = products.get(item.product_id)
        if product is None:
            raise ValueError(f"订单明细 {item.id} 的产品不存在")
        item_products.append((
            SimpleNamespace(
                item_id=item.id,
                client_key=None,
                expected_quote=expected_by_id[item.id],
                default_discount_price=item.default_discount_price,
            ),
            product,
        ))
    _customer, quotes = pricing_service.lock_and_validate_order_quotes(
        db,
        customer_id=customer.id,
        item_products=item_products,
        locked_customer=customer,
        allow_zero_manual=allow_zero_manual,
    )
    return quotes


def _apply_saved_item_quotes(
    items: list[DomesticOrderItem],
    quotes: list[pricing_service.LockedOrderQuote],
) -> None:
    for item, quote in zip(items, quotes):
        item.original_price = quote.discount.original_price
        item.unit_price = quote.discount.final_price + balance_service.money(item.labor_fee)
        item.default_discount_price = quote.default_price
        item.discount_amount = quote.discount.discount_amount
        item.membership_level_snapshot = quote.membership_level
        item.pricing_rule = quote.discount.pricing_rule
        item.pricing_version = pricing_service.PRICING_VERSION
        item.base_price_version_snapshot = quote.base_row.version


def _order_create_result(
    db: Session,
    order: DomesticOrder,
    *,
    warnings: list[str] | None = None,
    replayed: bool = False,
) -> dict:
    customer_name = db.query(DomesticCustomer.shop_name).filter(
        DomesticCustomer.id == order.customer_id
    ).scalar()
    item_count = db.query(func.count(DomesticOrderItem.id)).filter(
        DomesticOrderItem.order_id == order.id
    ).scalar() or 0
    return {
        "id": order.id,
        "order_kind": order.order_kind,
        "domestic_no": order.domestic_no,
        "order_no": order.order_no,
        "customer_name": customer_name,
        "item_count": item_count,
        "total_amount": float(order.total_amount or 0),
        "status": order.status,
        "review_version": order.review_version,
        "is_draft": order.status == C.ORDER_DRAFT,
        "warnings": warnings or [],
        "replayed": replayed,
    }


def _validate_order_replay(order: DomesticOrder, request_hash: str) -> None:
    if order.request_hash != request_hash:
        raise ValueError("该建单请求号已用于不同订单内容，请刷新页面后重新提交")


def _generate_domestic_no(db: Session, order_kind: str = "business") -> str:
    """系统单号 DO{YYYYMMDD}-{NNN}，按天自增。撞号由调用方 savepoint 重试。"""
    prefix = f"{'DP' if order_kind == 'production' else 'DO'}{beijing_today().strftime('%Y%m%d')}-"
    # 锁定读是必须的：MySQL 默认 RR 下普通读走事务开头的快照，撞号后重试
    # 会一直读到同一个旧最大值，5 次全撞同一个号永远不收敛。
    # 走 ORM 而不是裸 SQL —— with_for_update 会按方言决定是否发 FOR UPDATE，
    # 裸 SQL 写死会让 SQLite（测试库）直接语法错误。
    row = (
        db.query(DomesticOrder.domestic_no)
        .filter(DomesticOrder.domestic_no.like(f"{prefix}%"))
        .order_by(func.length(DomesticOrder.domestic_no).desc(), DomesticOrder.domestic_no.desc())
        .limit(1)
        .with_for_update()
        .first()
    )
    seq = 1
    if row:
        try:
            seq = int(row[0].split("-")[-1]) + 1
        except (ValueError, IndexError):
            seq = 1
    return f"{prefix}{seq:03d}"


def _ensure_sqlite_outer_transaction(db: Session) -> None:
    """Start a real SQLite writer transaction before read-then-create workflows."""
    if db.get_bind().dialect.name != "sqlite":
        return
    connection = db.connection()
    driver_connection = connection.connection.driver_connection
    if not driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def _build_item(
    db: Session,
    order_id: int,
    line_no: int,
    payload: OrderItemInput,
    product: DomesticProduct,
    quote: pricing_service.LockedOrderQuote | None,
) -> tuple[DomesticOrderItem, str | None]:
    """Persist one item from a server-validated, locked quote.

    普单成交单价 = 优惠价 + 手工费；特单直接以销售价为成交价（quote 为手工构造）。
    """
    product.use_count = (product.use_count or 0) + 1

    order = db.query(DomesticOrder).filter(DomesticOrder.id == order_id).one()
    production = order_kind_service.is_production(order)
    labor_fee = balance_service.money(0 if production else payload.labor_fee)
    unit_price = 0 if production else balance_service.money(quote.discount.final_price) + labor_fee
    route_id = order_kind_service.resolve_order_route(
        db, order_kind=order.order_kind, order_category=order.order_category,
        product_type=product.product_type,
    )
    item = DomesticOrderItem(
        order_id=order_id,
        line_no=line_no,
        product_id=product.id,
        product_name=product.name,
        attrs_snapshot=payload.attrs.model_dump(),
        guest_order_date=payload.guest_order_date,
        route_id=route_id,
        order_qty=payload.order_qty,
        original_price=0 if production else quote.discount.original_price,
        unit_price=unit_price,
        default_discount_price=0 if production else quote.default_price,
        discount_amount=0 if production else quote.discount.discount_amount,
        labor_fee=labor_fee,
        membership_level_snapshot=None if production else quote.membership_level,
        pricing_rule="production" if production else quote.discount.pricing_rule,
        pricing_version="production-v1" if production else pricing_service.PRICING_VERSION,
        base_price_version_snapshot=0 if production else quote.base_row.version,
        status=C.ITEM_PRODUCING,
    )
    for field in _TEXT_FIELDS:
        setattr(item, field, getattr(payload, field, None))
    for field in _IMAGE_FIELDS:
        setattr(item, field, getattr(payload, field, None) or [])
    db.add(item)
    db.flush()
    unit_service.sync_item_units(db, item, item.order_qty)

    warning = None
    if route_id:
        steps = progress_service.init_item_progress(db, item)
        if not steps:
            warning = f"「{product.name}」绑定的工艺路线还没配工序，暂时不能开工"
    else:
        name = order_kind_service.route_name(order.order_kind, order.order_category, product.product_type)
        warning = f"「{product.name}」所需路线「{name}」尚未配置或已停用，暂时不能开工"
    return item, warning


def _prepare_order_products(
    db: Session,
    payloads: list[OrderItemInput],
    *,
    order_category: str,
    user_id: int,
    order_kind: str = "business",
) -> list[tuple[OrderItemInput, DomesticProduct]]:
    db.info["domestic_actor_id"] = user_id
    prepared = []
    for line_no, payload in enumerate(payloads, start=1):
        if order_kind == "production":
            order_kind_service.normalize_production_input(payload)
        else:
            ProductAttrs.model_validate(payload.attrs.model_dump())
            if payload.expected_quote is None and payload.special_price is None:
                raise ValueError("业务订单明细必须填写报价或销售价")
        attribute_service.prepare_item_attrs(
            db,
            order_category="normal" if order_kind == "production" else order_category,
            attrs=payload.attrs,
            user_id=user_id,
            line_no=line_no,
        )
        prepared.append(
            (payload, product_service.find_or_create_product(db, payload.attrs))
        )
    return prepared


def _lock_customer(db: Session, customer_id: int) -> DomesticCustomer:
    customer = (
        db.query(DomesticCustomer)
        .filter(DomesticCustomer.id == customer_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if customer is None:
        raise ValueError("客户不存在")
    return customer


def _lock_production_customer(db: Session, customer_id: int | None) -> DomesticCustomer | None:
    if customer_id is None:
        return None
    customer = _lock_customer(db, customer_id)
    if customer.status != 1:
        raise ValueError("客户已停用，请选择启用中的客户")
    return customer


def _build_special_order_quotes(
    items: list[OrderItemInput],
    products: list[DomesticProduct],
) -> list[pricing_service.LockedOrderQuote]:
    """特单不调用原始价格，直接以录入的销售价为成交价；原价快照等于销售价。"""
    quotes = []
    for payload, product in zip(items, products):
        price = balance_service.money(payload.special_price)
        quotes.append(pricing_service.LockedOrderQuote(
            product=product,
            base_row=SimpleNamespace(version=0),
            discount=pricing_service.DiscountResult(
                original_price=price,
                final_price=price,
                discount_amount=balance_service.money(0),
                pricing_rule="manual_override",
            ),
            membership_level=None,
        ))
    return quotes

def _ensure_order_creator(order: DomesticOrder, user_id: int | None) -> None:
    if user_id is not None and order.created_by != user_id:
        raise ValueError("只有订单创建人可以执行该操作")



def create_order(db: Session, payload: OrderCreate, user_id: int) -> dict:
    """保存草稿或正式下单；正式单与余额扣款在同一事务完成。"""
    db.info["domestic_actor_id"] = user_id
    try:
        request_hash = _order_request_hash(payload) if payload.request_id else None
        if payload.request_id:
            existing = db.query(DomesticOrder).filter(
                DomesticOrder.request_id == payload.request_id
            ).first()
            if existing:
                if existing.created_by != user_id:
                    raise ValueError("只有订单创建人可以重放该下单请求")
                _validate_order_replay(existing, request_hash)
                return _order_create_result(db, existing, replayed=True)

        # 后续客户、单号、特单字典与产品都会使用 savepoint；先建立真实外层事务，
        # 避免 SQLite legacy transaction mode 把第一个 RELEASE 当成提交。
        _ensure_sqlite_outer_transaction(db)
        production = payload.order_kind == "production"
        if not production:
            attribute_service.validate_order_dimensions(db, payload.order_type, payload.order_channel)
        if production:
            customer = _lock_production_customer(db, payload.customer_id)
        elif payload.customer_id:
            customer = _lock_customer(db, payload.customer_id)
        else:
            customer = customer_service.find_or_create_by_shop_name(
                db, payload.customer_shop_name, user_id
            )
            customer = _lock_customer(db, customer.id)
        if not production and customer.owner_user_id != user_id:
            raise ValueError("只有客户归属销售可以对该客户下单")

        allocations = [] if production else commission_service.locked_allocations(
            db, customer.id, payload.expected_commission_allocations,
        )

        prepared = _prepare_order_products(
            db,
            payload.items,
            order_category=payload.order_category,
            user_id=user_id,
            order_kind=payload.order_kind,
        )
        # 特单：明细带销售价时直接按销售价成交，跳过报价与 409 变动确认；
        # 未带销售价的特单（存量/草稿回填）仍走报价路径兼容旧数据。
        use_special_price = (
            payload.order_category == "special"
            and all(item.special_price is not None for item in payload.items)
        )
        if production:
            quotes = [None] * len(prepared)
        elif use_special_price:
            quotes = _build_special_order_quotes(
                payload.items, [product for _item, product in prepared]
            )
        else:
            customer, quotes = pricing_service.lock_and_validate_order_quotes(
                db,
                customer_id=customer.id,
                item_products=prepared,
                allow_zero_manual=payload.order_type == "sample",
            )

        # Check the discounted total before the order-number savepoint. The definitive
        # finance sync still runs after items are built; this early check also keeps
        # SQLite from retaining a released savepoint after insufficiency.
        estimated_total = balance_service.money(0 if production else sum(
            (balance_service.money(quote.discount.final_price) + balance_service.money(item.labor_fee))
            * item.order_qty
            for (item, _product), quote in zip(prepared, quotes)
        ))
        available = balance_service.money(customer.balance) if customer else 0
        if (
            not production and not payload.is_draft
            and customer.settle_mode != "credit"
            and available < estimated_total
        ):
            raise ValueError(
                f"客户「{customer.shop_name}」余额不足：当前 ¥{available:.2f}，"
                f"本次需扣 ¥{estimated_total:.2f}"
            )

        # 实际优惠价偏离系统默认会员价的业务正式单先落待审核：
        # 不扣款、不能报工、不能改明细，审核通过才转生产中并结算。
        # 带销售价的特单直录（discount 恒 0）不触发；存量回填特单走报价路径时仍按优惠判定。
        requires_review = (
            not production
            and not payload.is_draft
            and any(
                quote is not None
                and quote.discount.final_price != quote.default_price
                for quote in quotes
            )
        )

        order = None
        for _ in range(5):
            savepoint = db.begin_nested()
            domestic_no = _generate_domestic_no(db, payload.order_kind)
            candidate = DomesticOrder(
                domestic_no=domestic_no,
                order_kind=payload.order_kind,
                order_no=domestic_no if production else (payload.order_no or ""),
                order_date=payload.order_date,
                required_ship_date=payload.required_ship_date,
                customer_id=customer.id if customer else None,
                order_category=payload.order_category,
                order_type=payload.order_type,
                order_channel=payload.order_channel,
                status=(
                    C.ORDER_DRAFT if payload.is_draft
                    else C.ORDER_PENDING_REVIEW if requires_review
                    else C.ORDER_PRODUCING
                ),
                total_amount=0,
                review_version=1 if requires_review else 0,
                charged_amount=0,
                next_line_no=1,
                item_count=0,
                total_unit_qty=0,
                request_id=payload.request_id,
                request_hash=request_hash,
                remark=payload.remark,
                created_by=user_id,
                deleted_flag=0,
            )
            db.add(candidate)
            try:
                db.flush()
                savepoint.commit()
                order = candidate
                break
            except IntegrityError:
                savepoint.rollback()
                # A concurrent replay may have committed the same request_id while this
                # request was building its graph. Roll back any locally-created customer,
                # then return the first order instead of charging twice.
                if payload.request_id:
                    duplicate = db.query(DomesticOrder).filter(
                        DomesticOrder.request_id == payload.request_id
                    ).with_for_update().first()
                    if duplicate:
                        _validate_order_replay(duplicate, request_hash)
                        duplicate_id = duplicate.id
                        db.rollback()
                        duplicate = db.query(DomesticOrder).filter(
                            DomesticOrder.id == duplicate_id
                        ).one()
                        return _order_create_result(db, duplicate, replayed=True)
                logger.warning("domestic order no collision, retry")
                print("[domestic] 单号撞号，换序号重试", flush=True)
        if order is None:
            raise ValueError("订单号生成冲突，请重试")

        if not production:
            commission_service.save_order_snapshot(db, order.id, allocations)

        warnings = []
        for line_no, ((item_payload, product), quote) in enumerate(
            zip(prepared, quotes), start=1
        ):
            _, warning = _build_item(
                db,
                order.id,
                line_no,
                item_payload,
                product,
                quote,
            )
            if warning:
                warnings.append(warning)
        order.next_line_no = len(payload.items) + 1
        order.item_count = len(payload.items)
        order.total_unit_qty = sum(item.order_qty for item in payload.items)

        total = balance_service.sync_order_finance(
            db, order, user_id=user_id,
            reason=f"订单 {order.domestic_no} 下单扣款",
        )
        db.commit()
        result = _order_create_result(db, order, warnings=warnings)
        result["total_amount"] = float(total)
        return result
    except Exception:
        db.rollback()
        raise


# ── 列表与详情 ────────────────────────────────────────


def dimension_label_maps(
    db: Session,
    orders: list[DomesticOrder],
) -> tuple[dict[str, str], dict[str, str]]:
    """一次解析一批订单的动态类型/渠道标签，历史停用项仍保留原标签。"""
    type_codes = {order.order_type for order in orders if order.order_type}
    channel_codes = {order.order_channel for order in orders if order.order_channel}
    codes = type_codes | channel_codes
    if not codes:
        return {}, {}
    rows = db.query(SysDict.type, SysDict.code, SysDict.label).filter(
        SysDict.type.in_((C.ORDER_TYPE_DICT, C.ORDER_CHANNEL_DICT)),
        SysDict.code.in_(codes),
    ).all()
    type_labels = {
        code: label for dict_type, code, label in rows if dict_type == C.ORDER_TYPE_DICT
    }
    channel_labels = {
        code: label for dict_type, code, label in rows if dict_type == C.ORDER_CHANNEL_DICT
    }
    return type_labels, channel_labels


def order_dimension_view(
    db: Session,
    order: DomesticOrder,
    label_maps: tuple[dict[str, str], dict[str, str]] | None = None,
) -> dict:
    """统一输出订单类别、类型、渠道；NULL 历史值不猜测。"""
    type_labels, channel_labels = label_maps or dimension_label_maps(db, [order])
    empty_label = "—" if order_kind_service.is_production(order) else "未填写"
    return {
        "order_kind": order.order_kind,
        "order_kind_label": "生产订单" if order_kind_service.is_production(order) else "业务订单",
        "order_category": order.order_category,
        "order_category_label": C.ORDER_CATEGORIES.get(
            order.order_category, order.order_category or empty_label
        ),
        "order_type": order.order_type,
        "order_type_label": (
            type_labels.get(order.order_type, order.order_type)
            if order.order_type else empty_label
        ),
        "order_channel": order.order_channel,
        "order_channel_label": (
            channel_labels.get(order.order_channel, order.order_channel)
            if order.order_channel else empty_label
        ),
    }


def _passage_progress_aggregates(db: Session, item_rows: list) -> dict[int, dict[str, int]]:
    """批量计算列表页每条明细的通行进度，避免逐明细构建完整工序视图。"""
    item_ids = [row.id for row in item_rows]
    if not item_ids:
        return {}

    progress_rows = (
        db.query(DomesticItemProgress)
        .filter(DomesticItemProgress.item_id.in_(item_ids))
        .order_by(
            DomesticItemProgress.item_id.asc(),
            DomesticItemProgress.step_order.asc(),
        )
        .all()
    )
    active_unit_rows = db.query(
        DomesticItemUnit.item_id,
        DomesticItemUnit.id,
    ).filter(
        DomesticItemUnit.item_id.in_(item_ids),
        DomesticItemUnit.status == 1,
    ).all()
    reported_rows = (
        db.query(
            DomesticReportLog.item_id,
            DomesticReportUnit.progress_id,
            DomesticReportUnit.unit_id,
        )
        .join(DomesticReportUnit, DomesticReportUnit.log_id == DomesticReportLog.id)
        .filter(
            DomesticReportLog.item_id.in_(item_ids),
            DomesticReportLog.revoked == 0,
        )
        .all()
    )
    skipped_rows = (
        db.query(
            DomesticSkipLog.item_id,
            DomesticSkipUnit.progress_id,
            DomesticSkipUnit.unit_id,
        )
        .join(DomesticSkipUnit, DomesticSkipUnit.skip_log_id == DomesticSkipLog.id)
        .filter(
            DomesticSkipLog.item_id.in_(item_ids),
            DomesticSkipLog.revoked == 0,
        )
        .all()
    )

    route_ids = {row.route_id for row in item_rows if row.route_id}
    rule_rows = db.query(DomesticRouteRule).filter(
        DomesticRouteRule.route_id.in_(route_ids or {0}),
    ).all()

    progress_by_item: dict[int, list[DomesticItemProgress]] = {}
    active_by_item: dict[int, set[int]] = {}
    reported_by_item: dict[int, dict[int, set[int]]] = {}
    skipped_by_item: dict[int, dict[int, set[int]]] = {}
    rules_by_route: dict[int, dict[int, dict]] = {}
    for progress in progress_rows:
        progress_by_item.setdefault(progress.item_id, []).append(progress)
    for item_id, unit_id in active_unit_rows:
        active_by_item.setdefault(item_id, set()).add(unit_id)
    for item_id, progress_id, unit_id in reported_rows:
        reported_by_item.setdefault(item_id, {}).setdefault(progress_id, set()).add(unit_id)
    for item_id, progress_id, unit_id in skipped_rows:
        skipped_by_item.setdefault(item_id, {}).setdefault(progress_id, set()).add(unit_id)
    for rule in rule_rows:
        rules_by_route.setdefault(rule.route_id, {})[rule.process_id] = {
            "process_id": rule.process_id,
            "rule_type": rule.rule_type,
            "config": rule.config_json,
        }

    aggregates: dict[int, dict[str, int]] = {}
    for item in item_rows:
        rows = progress_by_item.get(item.id, [])
        active_unit_ids = active_by_item.get(item.id, set())
        if not active_unit_ids:
            aggregates[item.id] = {
                "done": sum(row.completed_qty for row in rows),
                "capacity": item.order_qty * len(rows),
            }
            continue
        state = routing_service.PassageState(
            reported_by_progress=reported_by_item.get(item.id, {}),
            skipped_by_progress=skipped_by_item.get(item.id, {}),
        )
        _upstream, _skipped, passed = routing_service.effective_passage_maps(
            rows,
            state,
            active_unit_ids,
            rules_by_route.get(item.route_id, {}),
        )
        aggregates[item.id] = {
            "done": sum(len(passed.get(row.id, set())) for row in rows),
            "capacity": item.order_qty * len(rows),
        }
    return aggregates


def list_orders(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
    keyword: str = "",
    status: int | None = None,
    customer_id: int | None = None,
    customer_name: str = "",
    order_kind: str = "",
    order_category: str = "",
    order_type: str = "",
    order_channel: str = "",
    customer_source: str = "",
    owner_user_id: int | None = None,
    date_start: date | None = None,
    date_end: date | None = None,
    sort_field: str = "",
    sort_order: str = "",
    creator_id: int | None = None,
    include_all: bool = True,
    include_finance: bool = True,
) -> tuple[list[dict], int]:
    q = filtered_order_query(
        db, keyword=keyword, status=status, customer_id=customer_id,
        customer_name=customer_name, order_kind=order_kind, order_category=order_category,
        order_type=order_type, order_channel=order_channel, customer_source=customer_source,
        owner_user_id=owner_user_id, date_start=date_start, date_end=date_end,
        creator_id=creator_id, include_all=include_all,
    )

    total = q.count()

    previous = aliased(DomesticOrder)
    previous_date = db.query(previous.order_date).filter(
        previous.customer_id == DomesticOrder.customer_id, previous.deleted_flag == 0,
        previous.status.notin_(C.ORDER_INACTIVE_STATUSES), previous.order_kind == "business",
        (previous.order_date < DomesticOrder.order_date) | ((previous.order_date == DomesticOrder.order_date) & (previous.id < DomesticOrder.id)),
        DomesticOrder.status.notin_(C.ORDER_INACTIVE_STATUSES), DomesticOrder.order_kind == "business",
    ).order_by(previous.order_date.desc(), previous.id.desc()).limit(1).correlate(DomesticOrder).scalar_subquery()
    customer_name = db.query(DomesticCustomer.shop_name).filter(DomesticCustomer.id == DomesticOrder.customer_id).correlate(DomesticOrder).scalar_subquery()
    source = db.query(DomesticCustomer.customer_source).filter(DomesticCustomer.id == DomesticOrder.customer_id).correlate(DomesticOrder).scalar_subquery()
    owner = db.query(ArkUser.real_name).join(DomesticCustomer, DomesticCustomer.owner_user_id == ArkUser.id).filter(DomesticCustomer.id == DomesticOrder.customer_id).correlate(DomesticOrder).scalar_subquery()
    sortable = {**{name: getattr(DomesticOrder, name) for name in ("order_date", "required_ship_date", "domestic_no", "status", "created_at", "order_kind", "order_type", "order_channel", "remark")},
        "customer_name": customer_name, "customer_source_label": source, "owner_name": owner,
        "order_kind_label": DomesticOrder.order_kind, "order_type_label": DomesticOrder.order_type, "order_channel_label": DomesticOrder.order_channel,
        "total_qty": db.query(func.coalesce(func.sum(DomesticOrderItem.order_qty), 0)).filter(DomesticOrderItem.order_id == DomesticOrder.id).correlate(DomesticOrder).scalar_subquery(),
        "actual_ship_date": db.query(func.max(DomesticOrderItem.ship_time)).filter(DomesticOrderItem.order_id == DomesticOrder.id).correlate(DomesticOrder).scalar_subquery(),
        "last_order_date": previous_date, "repurchase_cycle": func.datediff(DomesticOrder.order_date, previous_date),
    }
    q = apply_list_sort(q, sort_field, sort_order, sortable, default=(DomesticOrder.created_at.desc(),), tie_breakers=(DomesticOrder.id.asc(),))
    orders = q.offset((page - 1) * page_size).limit(page_size).all()
    if not orders:
        return [], total

    order_ids = [o.id for o in orders]
    customer_ids = {o.customer_id for o in orders}
    customer_rows = {
        row.id: row
        for row in db.query(DomesticCustomer.id, DomesticCustomer.shop_name, DomesticCustomer.owner_user_id, DomesticCustomer.customer_source)
        .filter(DomesticCustomer.id.in_(customer_ids))
        .all()
    }
    customer_names = {cid: row.shop_name for cid, row in customer_rows.items()}
    source_labels = dict(db.query(SysDict.code, SysDict.label).filter(SysDict.type == C.CUSTOMER_SOURCE_DICT).all())
    owner_ids = {row.owner_user_id for row in customer_rows.values() if row.owner_user_id}
    owner_names = dict(
        db.query(ArkUser.id, ArkUser.real_name)
        .filter(ArkUser.id.in_(owner_ids or {0}))
        .all()
    )

    # 上次下单日期 / 复购周期：同一客户上一张正式单的下单日期，以及两次下单的间隔天数。
    # 草稿/待审核/已驳回不算一次「下单」——还没生效的占位单不该出现在客户的下单节奏里。
    prev_rows = (
        db.query(DomesticOrder.customer_id, DomesticOrder.id, DomesticOrder.order_date)
        .filter(
            DomesticOrder.customer_id.in_(customer_ids),
            DomesticOrder.deleted_flag == 0,
            DomesticOrder.status.notin_(C.ORDER_INACTIVE_STATUSES),
            DomesticOrder.order_kind == "business",
        )
        .order_by(DomesticOrder.customer_id, DomesticOrder.order_date, DomesticOrder.id)
        .all()
    )
    orders_by_customer: dict[int, list] = {}
    for row in prev_rows:
        orders_by_customer.setdefault(row.customer_id, []).append(row)
    prev_order_date: dict[int, date] = {}
    for rows in orders_by_customer.values():
        for i in range(1, len(rows)):
            prev_order_date[rows[i].id] = rows[i - 1].order_date

    # 实际交付日期：订单全部明细发货后的最后一次发货日期（已发货订单取 max ship_time）
    shipped_dates = dict(
        db.query(DomesticOrderItem.order_id, func.max(DomesticOrderItem.ship_time))
        .filter(DomesticOrderItem.order_id.in_(order_ids))
        .group_by(DomesticOrderItem.order_id)
        .all()
    )
    resolved_dimension_labels = dimension_label_maps(db, orders)

    # 明细聚合与进度聚合各一条批量 SQL，避免逐单查询
    item_rows = (
        db.query(
            DomesticOrderItem.id,
            DomesticOrderItem.order_id,
            DomesticOrderItem.order_qty,
            DomesticOrderItem.unit_price,
            DomesticOrderItem.route_id,
            DomesticOrderItem.status,
        )
        .filter(DomesticOrderItem.order_id.in_(order_ids))
        .all()
    )
    passage_aggregates = _passage_progress_aggregates(
        db, [row for row in item_rows if row.status != C.ITEM_TERMINATED],
    )

    agg: dict[int, dict] = {
        oid: {"item_count": 0, "total_qty": 0, "done": 0, "capacity": 0}
        for oid in order_ids
    }
    for row in item_rows:
        bucket = agg[row.order_id]
        bucket["item_count"] += 1
        bucket["total_qty"] += row.order_qty
        bucket["done"] += passage_aggregates.get(row.id, {}).get("done", 0)
        bucket["capacity"] += passage_aggregates.get(row.id, {}).get("capacity", 0)

    items = []
    for o in orders:
        bucket = agg[o.id]
        capacity = bucket["capacity"]
        row = {
            "id": o.id,
            "domestic_no": o.domestic_no,
            "order_no": o.order_no,
            "order_date": o.order_date,
            "required_ship_date": o.required_ship_date,
            "customer_id": o.customer_id,
            "customer_name": customer_names.get(o.customer_id),
            "customer_source": customer_rows[o.customer_id].customer_source if o.customer_id in customer_rows else None,
            "customer_source_label": (
                source_labels.get(customer_rows[o.customer_id].customer_source, customer_rows[o.customer_id].customer_source) or "未填写"
                if o.customer_id in customer_rows else "—"
            ),
            "owner_name": (
                owner_names.get(customer_rows[o.customer_id].owner_user_id)
                if o.customer_id in customer_rows else None
            ),
            **order_dimension_view(db, o, resolved_dimension_labels),
            "status": o.status,
            "status_label": C.ORDER_STATUS_LABELS.get(o.status, str(o.status)),
            "item_count": bucket["item_count"],
            "total_qty": bucket["total_qty"],
            "total_amount": float(o.total_amount or 0),
            # 进度 = 已完成工序数量 / (数量 × 工序数)，未展开工序的明细计 0
            "progress_pct": round(bucket["done"] / capacity * 100, 1) if capacity else 0.0,
            "actual_ship_date": (
                shipped_dates[o.id].date().isoformat() if shipped_dates.get(o.id) else None
            ),
            "last_order_date": (
                prev_order_date[o.id].isoformat() if prev_order_date.get(o.id) else None
            ),
            "repurchase_cycle_days": (
                (o.order_date - prev_order_date[o.id]).days
                if prev_order_date.get(o.id) and o.order_date else None
            ),
            "remark": o.remark,
            "created_by": o.created_by,
            "review_version": o.review_version,
            "created_at": o.created_at,
        }
        if include_finance:
            row["charged_amount"] = float(o.charged_amount or 0)
        items.append(row)
    return items, total


def lookup_order(db: Session, code: str, *, include_finance: bool = True) -> dict:
    """订单速查：一个输入框吃三种东西 —— 扫来的二维码、系统单号、客户订单号。

    让系统去认，而不是让车间先选"我要按哪个查"。同一个客户订单号可能对应多张单
    （客户自己的编号不保证唯一），这时返回最近的一张。
    """
    from app.domestic import report_service   # 延迟导入避免与 report_service 循环

    code = (code or "").strip()
    if not code:
        raise ValueError("请输入订单号或扫描流转卡")

    # 1) 扫来的逐件码：验签后经单件定位到订单
    if code.upper().startswith(C.UNIT_QR_PREFIX):
        valid, unit_id = report_service.verify_unit_qr_data(code)
        if not valid:
            raise ValueError("二维码无效，请扫内贸单件标签")
        from app.domestic.models import DomesticItemUnit

        unit = db.query(DomesticItemUnit).get(unit_id)
        item = db.query(DomesticOrderItem).get(unit.item_id) if unit and unit.status == 1 else None
        if not item:
            raise ValueError("找不到这张单件标签对应的订单明细")
        return get_order_detail(db, item.order_id, include_finance=include_finance)

    # 2) 扫来的内贸流转卡：验签后直接定位到它所属的订单
    if code.upper().startswith(C.QR_PREFIX):
        valid, item_id = report_service.verify_qr_data(code)
        if not valid:
            raise ValueError("二维码无效，请扫内贸流转卡")
        item = db.query(DomesticOrderItem).get(item_id)
        if not item:
            raise ValueError("找不到这张卡对应的订单明细")
        return get_order_detail(db, item.order_id, include_finance=include_finance)

    # 3) 系统单号或客户订单号（都按精确匹配，模糊搜索走列表页）
    order = (
        db.query(DomesticOrder)
        .filter(
            DomesticOrder.deleted_flag == 0,
            (DomesticOrder.domestic_no == code) | (DomesticOrder.order_no == code),
        )
        .order_by(DomesticOrder.id.desc())
        .first()
    )
    if not order:
        raise ValueError(f"没找到订单「{code}」，请核对单号")
    return get_order_detail(db, order.id, include_finance=include_finance)


def get_order_detail(
    db: Session,
    order_id: int,
    *,
    public_progress_only: bool = False,
    include_finance: bool = True,
    item_id: int | None = None,
) -> dict:
    order = db.query(DomesticOrder).filter(
        DomesticOrder.id == order_id, DomesticOrder.deleted_flag == 0
    ).first()
    if not order:
        raise ValueError("订单不存在")

    customer = db.get(DomesticCustomer, order.customer_id) if order.customer_id else None
    items = (
        db.query(DomesticOrderItem)
        .filter(DomesticOrderItem.order_id == order_id)
        .filter(DomesticOrderItem.id == item_id if item_id is not None else True)
        .order_by(DomesticOrderItem.id.asc())
        .all()
    )

    for item in items:
        unit_service.ensure_item_line_no(db, item)
    item_ids = [item.id for item in items]
    units_by_item = routing_service.active_units_by_item(db, item_ids)
    progress_by_item = progress_service.progress_rows_by_item(db, item_ids)
    steps_by_item = progress_service.build_progress_views(db, items, progress_by_item, units_by_item)
    readiness = shipment_service.ready_units_by_item(db, items, progress_by_item, units_by_item)

    item_views = []
    for item in items:
        full_steps = steps_by_item.get(item.id, [])
        visible_steps = [step for step in full_steps if step["show_in_domestic_track"]]
        progress_steps = visible_steps if public_progress_only else full_steps
        done = sum(step["passed_qty"] for step in progress_steps)
        steps = (
            [_public_progress_step(step) for step in visible_steps]
            if public_progress_only else full_steps
        )
        capacity = item.order_qty * len(steps)
        current = next((
            step["process_name"]
            for step in steps
            if step["passed_qty"] < item.order_qty
        ), "完成")
        progress_hidden = public_progress_only and bool(full_steps) and not steps
        if item.pricing_rule in {
            "base_price",
            "member_fixed",
            "member_fixed_capped",
            "member_reduction",
            "manual_override",
        }:
            pricing_label = pricing_service.pricing_rule_label(
                pricing_service.DiscountResult(
                    original_price=balance_service.money(item.original_price),
                    final_price=balance_service.money(item.unit_price),
                    discount_amount=balance_service.money(item.discount_amount),
                    pricing_rule=item.pricing_rule,
                ),
                item.membership_level_snapshot,
            )
        else:
            pricing_label = "历史手工价"
        ready_to_ship, _completed_qty, shipped_qty = readiness[item.id]
        units = units_by_item.get(item.id, [])
        item_views.append({
            "id": item.id,
            "line_no": item.line_no,
            "line_code": f"A{item.line_no or 1}",
            "product_id": item.product_id,
            "product_name": item.product_name,
            "guest_name": item.guest_name,
            "guest_order_date": item.guest_order_date.isoformat() if item.guest_order_date else None,
            "attrs": item.attrs_snapshot or {},
            "route_id": item.route_id,
            "order_qty": item.order_qty,
            "max_unit_no": (units[-1].unit_no if units else None) or item.order_qty,
            "termination_records": (item.termination_records or []) if include_finance else [],
            "unit_price": float(item.unit_price or 0),
            "original_price": (
                float(item.original_price) if item.original_price is not None else None
            ),
            "discount_amount": (
                float(item.discount_amount) if item.discount_amount is not None else None
            ),
            "labor_fee": float(item.labor_fee or 0),
            "membership_level_snapshot": item.membership_level_snapshot,
            "pricing_rule": item.pricing_rule,
            "pricing_rule_label": pricing_label,
            "pricing_version": item.pricing_version,
            "base_price_version": item.base_price_version_snapshot,
            "line_amount": float(balance_service.money(item.unit_price) * item.order_qty),
            **price_review.item_price_view(item),
            "status": item.status,
            "status_label": C.ITEM_STATUS_LABELS.get(item.status, str(item.status)),
            "current_process": (
                current if steps else ("工序进度暂不展示" if progress_hidden else "未配工艺路线")
            ),
            "progress_hidden": progress_hidden,
            "progress_pct": round(done / capacity * 100, 1) if capacity else 0.0,
            "steps": steps,
            "hairstyle": item.hairstyle,
            "hairstyle_images": item.hairstyle_images or [],
            "color": item.color,
            "color_images": item.color_images or [],
            "style_requirement": item.style_requirement,
            "style_images": item.style_images or [],
            "remark": item.remark,
            "remark_images": item.remark_images or [],
            "shipped_qty": shipped_qty,
            "ready_to_ship_qty": len(ready_to_ship),
            "ship_time": item.ship_time,
            "ship_weight": float(item.ship_weight) if item.ship_weight is not None else None,
        })

    detail = {
        "id": order.id,
        "domestic_no": order.domestic_no,
        "order_no": order.order_no,
        "order_date": order.order_date,
        "required_ship_date": order.required_ship_date,
        "customer_id": order.customer_id,
        "customer_name": customer.shop_name if customer else None,
        "customer_custom_code": customer.custom_code if customer else None,
        "customer_membership_level": customer.membership_level if customer else None,
        "customer_settle_mode": customer.settle_mode if customer else None,
        "customer_settle_mode_label": (
            C.SETTLE_MODES.get(customer.settle_mode, customer.settle_mode)
            if customer else None
        ),
        "customer_province": customer.province if customer else None,
        "customer_city": customer.city if customer else None,
        "customer_contact": customer.contact if customer else None,
        "customer_phone": customer.phone if customer else None,
        "customer_address": customer.address if customer else None,
        **order_dimension_view(db, order),
        "status": order.status,
        "status_label": C.ORDER_STATUS_LABELS.get(order.status, str(order.status)),
        "total_amount": float(order.total_amount or 0),
        "remark": order.remark,
        "created_at": order.created_at,
        "items": item_views,
    }
    # 实际扣款和客户余额属于内部财务数据；免登录进度页、普通绑定小程序
    # 都不返回。主站 RBAC 详情才包含这两个字段。
    if include_finance:
        detail["commission_allocations"] = commission_service.order_snapshot(db, order.id)
        detail["created_by"] = order.created_by
        detail["review_version"] = order.review_version
        detail["created_by_name"] = db.query(ArkUser.real_name).filter(
            ArkUser.id == order.created_by
        ).scalar()
        detail["charged_amount"] = float(order.charged_amount or 0)
        detail["customer_balance"] = float(customer.balance or 0) if customer else None
        detail["balance_snapshot"] = balance_service.order_balance_snapshot(db, order, customer)
        detail["current_expected_quotes"] = [{
            "client_key": None,
            "item_id": item.id,
            "original_price": float(item.original_price),
            "base_price_version": item.base_price_version_snapshot,
            "discount_price": float(balance_service.money(item.unit_price) - balance_service.money(item.labor_fee)),
            "membership_level": item.membership_level_snapshot,
            "pricing_rule": item.pricing_rule,
            "pricing_version": item.pricing_version,
        } for item in items if not order_kind_service.is_production(order)]
    return detail


# 进度码只公开签名对应明细；金额、数量和内部路线元数据不下发。
_TRACK_ORDER_FIELDS = ("order_kind", "order_no", "customer_name")
_TRACK_ITEM_FIELDS = (
    "id", "line_code", "product_name", "guest_name", "guest_order_date", "attrs",
    "hairstyle", "color", "style_requirement", "remark",
    "hairstyle_images", "color_images", "style_images", "remark_images",
)


def track_public_view(detail: dict) -> dict:
    """Serialize customer-facing details and configured public process progress."""
    return {
        **{field: detail.get(field) for field in _TRACK_ORDER_FIELDS},
        "items": [
            {
                **{field: item.get(field) for field in _TRACK_ITEM_FIELDS},
                "steps": [
                    {"process_name": step["process_name"],
                     "completed": step["passed_qty"] >= item["order_qty"]}
                    for step in item.get("steps", [])
                ],
            }
            for item in detail["items"]
        ],
    }


# ── 编辑 ──────────────────────────────────────────────


def _get_order_or_raise(db: Session, order_id: int, lock: bool = False) -> DomesticOrder:
    q = db.query(DomesticOrder).filter(
        DomesticOrder.id == order_id, DomesticOrder.deleted_flag == 0
    )
    if lock:
        q = q.populate_existing().with_for_update()
    order = q.first()
    if not order:
        raise ValueError("订单不存在")
    return order


def _get_item_or_raise(db: Session, item_id: int, lock: bool = False) -> DomesticOrderItem:
    """lock=True 与报工走同一把明细行锁，防止改量/发货与报工并发时读到旧数量。"""
    q = db.query(DomesticOrderItem).filter(DomesticOrderItem.id == item_id)
    if lock:
        q = q.populate_existing().with_for_update()
    item = q.first()
    if not item:
        raise ValueError("订单明细不存在")
    return item


def _lock_order_then_item(
    db: Session, item_id: int
) -> tuple[DomesticOrder, DomesticOrderItem]:
    """Resolve the parent without a lock, then acquire every mutation lock order-first."""
    _ensure_sqlite_outer_transaction(db)
    order_id = db.query(DomesticOrderItem.order_id).filter(
        DomesticOrderItem.id == item_id
    ).scalar()
    if order_id is None:
        raise ValueError("订单明细不存在")
    order = _get_order_or_raise(db, order_id, lock=True)
    item = _get_item_or_raise(db, item_id, lock=True)
    if item.order_id != order.id:
        raise ValueError("订单明细所属订单已变化，请刷新后重试")
    return order, item


def update_order(
    db: Session,
    order_id: int,
    payload: OrderUpdate,
    user_id: int | None = None,
) -> DomesticOrder | dict:
    db.info["domestic_actor_id"] = user_id
    try:
        if "customer_id" in payload.model_fields_set:
            _ensure_sqlite_outer_transaction(db)
        order = _get_order_or_raise(db, order_id, lock=True)
        _ensure_order_creator(order, user_id)
        data = payload.model_dump(exclude_unset=True)
        if order_kind_service.is_production(order):
            if set(data) & (order_kind_service.PRODUCTION_HEADER_EXCLUDED | {"order_no", "guest_name"}):
                raise ValueError("生产订单不能填写销售字段或修改系统编号")
            if order.status == C.ORDER_TERMINATED:
                raise ValueError("已终止的订单不能编辑")
            if "production_customer_id" in data:
                customer = _lock_production_customer(db, data.pop("production_customer_id"))
                order.customer_id = customer.id if customer else None
            for field, value in data.items():
                setattr(order, field, value)
            db.commit()
            return order
        if "production_customer_id" in data:
            raise ValueError("只有生产订单可以设置生产关联客户")
        if "order_category" in data and data["order_category"] != order.order_category:
            raise ValueError("订单类别决定工艺路线，创建后不能切换；请重新下单")
        changes_customer = "customer_id" in data
        actual_customer_change = changes_customer and payload.customer_id != order.customer_id

        if changes_customer:
            update_fields = payload.model_dump(
                mode="json",
                exclude_unset=True,
                exclude={"request_id", "expected_quotes"},
            )
            request_hash = _pricing_request_hash(
                operation="reprice_customer",
                target_customer_id=payload.customer_id,
                expected_quotes=payload.expected_quotes,
                update_fields=update_fields,
            )
            replay = _pricing_replay_or_none(
                db,
                order_id=order.id,
                request_id=payload.request_id,
                request_hash=request_hash,
            )
            if replay is not None:
                db.commit()
                return replay
            if order.status != C.ORDER_DRAFT:
                raise ValueError("只有草稿订单可以更换客户并重新报价")

            customer = _lock_customer(db, payload.customer_id)
            if actual_customer_change:
                allocations = commission_service.locked_allocations(db, customer.id)
            items = _lock_draft_items(db, order.id)
            _validate_expected_item_set(items, payload.expected_quotes)
            quotes = _lock_and_validate_saved_item_quotes(
                db,
                customer=customer,
                items=items,
                expected_quotes=payload.expected_quotes,
                allow_zero_manual=data.get("order_type", order.order_type) == "sample",
            )
        else:
            if order.status == C.ORDER_TERMINATED:
                raise ValueError("已终止的订单不能编辑")
            if order.status in (C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED):
                raise ValueError("订单待审核/已驳回，审核通过前不能编辑")
            items = None
            quotes = None

        if order.order_type == "sample" and data.get("order_type", "sample") != "sample":
            free_item = db.query(DomesticOrderItem.id).filter(
                DomesticOrderItem.order_id == order.id,
                DomesticOrderItem.unit_price <= DomesticOrderItem.labor_fee,
            ).first()
            if free_item:
                raise ValueError("请先将零价样单明细调整为正价，再修改订单类型")

        attribute_service.validate_order_dimensions(
            db,
            data.get("order_type", order.order_type),
            data.get("order_channel", order.order_channel),
        )
        if data.get("order_category") == "normal" and order.order_category != "normal":
            item_rows = (
                [(item.line_no, item.attrs_snapshot) for item in items]
                if items is not None
                else db.query(
                    DomesticOrderItem.line_no,
                    DomesticOrderItem.attrs_snapshot,
                ).filter(DomesticOrderItem.order_id == order.id).all()
            )
            for line_no, snapshot in item_rows:
                if not snapshot:
                    raise ValueError(
                        f"第 {line_no} 行缺少属性快照，不能切换为普货；请终止后重新下单"
                    )
                attribute_service.prepare_item_attrs(
                    db,
                    order_category="normal",
                    attrs=ProductAttrs.model_validate(snapshot),
                    user_id=order.created_by,
                    line_no=line_no,
                )

        persisted_data = {
            key: value
            for key, value in data.items()
            if key not in {"request_id", "expected_quotes"}
        }
        if changes_customer:
            _apply_saved_item_quotes(items, quotes)
        for field, value in persisted_data.items():
            setattr(order, field, value)
        if actual_customer_change:
            # Audit hooks must observe the new customer's identity for the new snapshot.
            db.flush()
            commission_service.save_order_snapshot(db, order.id, allocations, replace=True)

        if changes_customer:
            db.flush()
            balance_service.sync_order_finance(
                db,
                order,
                user_id=order.created_by,
                reason=f"草稿订单 {order.domestic_no} 更换客户重报价",
            )
            result = {
                "id": order.id,
                "customer_id": order.customer_id,
                "status": order.status,
                "total_amount": float(order.total_amount or 0),
                "charged_amount": float(order.charged_amount or 0),
                "replayed": False,
            }
            _store_pricing_result(
                db,
                order_id=order.id,
                request_id=payload.request_id,
                operation="reprice_customer",
                request_hash=request_hash,
                result=result,
            )
            db.commit()
            return result

        db.commit()
        return order
    except Exception:
        db.rollback()
        raise


def add_item(
    db: Session,
    order_id: int,
    payload: OrderItemAppend,
    user_id: int | None = None,
    *, draft_only: bool = False,
) -> dict:
    db.info["domestic_actor_id"] = user_id
    try:
        # SQLite must reserve the writer slot before reading next_line_no or
        # checking read-then-create attribute rows; otherwise two connections
        # can both act on the same stale state.
        _ensure_sqlite_outer_transaction(db)
        order = _get_order_or_raise(db, order_id, lock=True)
        _ensure_order_creator(order, user_id)
        if order.status in (C.ORDER_TERMINATED, C.ORDER_SHIPPED):
            raise ValueError("已终止/已发货的订单不能加明细")
        if order.status in (C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED):
            raise ValueError("订单待审核/已驳回，审核通过前不能加明细")
        payload = payload.model_copy(deep=True)
        if order_kind_service.is_production(order):
            order_kind_service.normalize_production_input(payload)
        request_hash = _item_append_request_hash(payload)
        existing = db.query(DomesticItemAppendRequest).filter(
            DomesticItemAppendRequest.order_id == order.id,
            DomesticItemAppendRequest.request_id == payload.request_id,
        ).populate_existing().with_for_update().first()
        if existing:
            if existing.request_hash != request_hash:
                raise ValueError("该追加请求号已用于不同明细内容，请刷新后重新操作")
            if existing.item_id is None:
                raise ValueError("该请求创建的明细已删除，不能用原请求号再次追加")
            return {"id": existing.item_id, "warning": None, "replayed": True}

        if draft_only and order.status != C.ORDER_DRAFT:
            raise ValueError("订单已不再是草稿，请刷新后查看最新订单")

        if int(order.item_count or 0) >= C.MAX_ORDER_ITEMS:
            raise ValueError(f"单张订单最多允许 {C.MAX_ORDER_ITEMS} 行明细")
        new_total_qty = int(order.total_unit_qty or 0) + payload.order_qty
        if new_total_qty > C.MAX_ORDER_UNITS:
            raise ValueError(f"单张订单合计数量不能超过 {C.MAX_ORDER_UNITS} 件")

        production = order_kind_service.is_production(order)
        customer = None if production else _lock_customer(db, order.customer_id)
        prepared = _prepare_order_products(
            db,
            [payload],
            order_category=order.order_category,
            user_id=user_id or order.created_by,
            order_kind=order.order_kind,
        )
        # 特单追加明细：带销售价则直录，否则回退报价兼容旧数据
        if production:
            quotes = [None]
        elif order.order_category == "special" and payload.special_price is not None:
            quotes = _build_special_order_quotes([payload], [prepared[0][1]])
        else:
            _customer, quotes = pricing_service.lock_and_validate_order_quotes(
                db,
                customer_id=customer.id,
                item_products=prepared,
                allow_zero_manual=order.order_type == "sample",
            )
        if not production and order.status != C.ORDER_DRAFT and quotes[0].discount.final_price == 0:
            raise ValueError("零价样单明细必须在草稿中添加并提交审核")
        product = prepared[0][1]

        line_no = order.next_line_no or 1
        item, warning = _build_item(
            db,
            order.id,
            line_no,
            payload,
            product,
            quotes[0],
        )
        order.next_line_no = line_no + 1
        order.item_count = int(order.item_count or 0) + 1
        order.total_unit_qty = new_total_qty
        db.add(DomesticItemAppendRequest(
            order_id=order.id,
            item_id=item.id,
            request_id=payload.request_id,
            request_hash=request_hash,
        ))
        progress_service.sync_order_status(db, order.id)
        balance_service.sync_order_finance(
            db, order, user_id=user_id or order.created_by,
            reason=f"订单 {order.domestic_no} 新增明细差额",
        )
        db.commit()
        return {"id": item.id, "warning": warning, "replayed": False}
    except Exception:
        db.rollback()
        raise


def _apply_item_attrs(
    db: Session,
    order: DomesticOrder,
    item: DomesticOrderItem,
    raw_attrs: dict,
    *,
    user_id: int | None,
    unit_price: Decimal | None = None,
) -> None:
    """改明细规格，并在定价维度变化时刷新默认价格快照。

    工艺路线只随产品类型走，而产品类型不允许在这里改（改了会让在制工序失真）；
    成交价保持下单口径；同次显式改价按新规格的原价上限校验。
    """
    db.info["domestic_actor_id"] = user_id
    production = order_kind_service.is_production(order)
    attrs_model = ProductionProductAttrs if production else ProductAttrs
    try:
        attrs = attrs_model.model_validate(raw_attrs)
    except ValidationError as exc:
        errors = exc.errors()
        message = errors[0].get("msg", "产品属性不合法") if errors else "产品属性不合法"
        raise ValueError(message.replace("Value error, ", "")) from exc
    old_type = (item.attrs_snapshot or {}).get("product_type")
    if old_type and attrs.product_type != old_type:
        raise ValueError("产品类型不可修改，如需变更请新增明细")
    attrs = attribute_service.prepare_item_attrs(
        db,
        order_category="normal" if production else order.order_category,
        attrs=attrs,
        user_id=user_id or order.created_by,
    )
    snapshot = attrs.model_dump()
    if snapshot == (item.attrs_snapshot or {}):
        return
    # Match create/append lock order: customer, product identity, then base price.
    normal = not production and order.order_category == "normal"
    customer = _lock_customer(db, order.customer_id) if normal else None
    product = product_service.find_or_create_product(db, attrs)
    discount = None
    if normal:
        old_attrs = item.attrs_snapshot or {}
        old_key = pricing_service.price_key_for_attrs(
            product_type=old_attrs.get("product_type"), craft=old_attrs.get("craft"),
            length=old_attrs.get("length"), size=old_attrs.get("size"),
        )
        new_key = pricing_service.price_key_for_attrs(
            product_type=attrs.product_type, craft=attrs.craft,
            length=attrs.length, size=attrs.size,
        )
        if old_key != new_key:
            base = pricing_service.get_base_price_row(db, new_key, for_update=True)
            if base is None:
                raise ValueError("新规格尚未配置原始价格，请先维护价格后再保存")
            discount = pricing_service.resolve_discount(
                product_type=attrs.product_type, craft=attrs.craft,
                length=attrs.length, size=attrs.size,
                original_price=base.original_price, membership_level=customer.membership_level,
            )
            price = balance_service.money(item.unit_price if unit_price is None else unit_price)
            labor_fee = balance_service.money(item.labor_fee)
            if price < labor_fee or (price == labor_fee and order.order_type != "sample"):
                raise ValueError("成交单价必须高于手工费，优惠后商品单价必须大于 0")
            if price > discount.original_price + labor_fee:
                raise ValueError(f"优惠价不能高于新规格原价 ¥{discount.original_price:.2f}")
    if product.id != item.product_id:
        old_product = db.get(DomesticProduct, item.product_id)
        if old_product is not None:
            old_product.use_count = max(0, (old_product.use_count or 0) - 1)
        product.use_count = (product.use_count or 0) + 1
        item.product_id = product.id
        item.product_name = product.name
    item.attrs_snapshot = snapshot
    if discount is not None:
        item.original_price = discount.original_price
        item.default_discount_price = discount.final_price
        item.discount_amount = balance_service.money(discount.original_price - (price - labor_fee))
        item.membership_level_snapshot = customer.membership_level
        item.base_price_version_snapshot = base.version
        item.pricing_version = pricing_service.PRICING_VERSION
        item.pricing_rule = discount.pricing_rule if price - labor_fee == discount.final_price else "manual_override"


def update_item(
    db: Session,
    item_id: int,
    payload: OrderItemUpdate,
    user_id: int | None = None,
) -> DomesticOrderItem:
    """Keep specification, price, quantity and balance changes in one transaction."""
    try:
        return _update_item(db, item_id, payload, user_id)
    except Exception:
        db.rollback()
        raise


def _update_item(
    db: Session,
    item_id: int,
    payload: OrderItemUpdate,
    user_id: int | None,
) -> DomesticOrderItem:
    """改明细。数量不能改到低于任一工序已完成的数量 —— 那会让守恒关系失真。"""
    db.info["domestic_actor_id"] = user_id
    order, item = _lock_order_then_item(db, item_id)
    if item.status == C.ITEM_TERMINATED:
        raise ValueError("该明细已终止，不能修改")
    _ensure_order_creator(order, user_id)
    if order.status in (C.ORDER_TERMINATED, C.ORDER_SHIPPED):
        raise ValueError("已终止/已发货的订单不能修改明细")
    if order.status in (C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED):
        raise ValueError("订单待审核/已驳回，审核通过前不能修改明细")
    from app.domestic.shipment_service import assert_item_unshipped
    assert_item_unshipped(db, item)

    data = payload.model_dump(exclude_unset=True)
    if order_kind_service.is_production(order):
        if "unit_price" in data:
            raise ValueError("生产订单不设置价格")
        if set(data) & set(order_kind_service.PRODUCTION_FIELDS):
            raise ValueError("生产订单不填写发型要求")
    new_qty = data.get("order_qty")
    if new_qty is not None and new_qty != item.order_qty:
        new_total_qty = int(order.total_unit_qty or 0) - item.order_qty + new_qty
        if new_total_qty > C.MAX_ORDER_UNITS:
            raise ValueError(f"单张订单合计数量不能超过 {C.MAX_ORDER_UNITS} 件")
        # 锁定读整组进度行再取最大值：聚合函数配 FOR UPDATE 各库行为不一，
        # 拿到行本身再在内存里比更稳，也顺带锁住了并发报工
        rows = (
            db.query(DomesticItemProgress)
            .filter(DomesticItemProgress.item_id == item.id)
            .with_for_update()
            .all()
        )
        max_done = max((r.completed_qty for r in rows), default=0)
        if new_qty < max_done:
            raise ValueError(f"已有工序完成 {max_done} 件，数量不能改到小于它")
        unit_service.sync_item_units(db, item, new_qty)
        item.order_qty = new_qty
        order.total_unit_qty = new_total_qty
        for row in rows:
            progress_service.sync_progress_row_status(row, new_qty)

    if data.get("attrs") is not None:
        _apply_item_attrs(
            db, order, item, data["attrs"], user_id=user_id, unit_price=data.get("unit_price"),
        )
    new_price = data.get("unit_price")
    if new_price is not None:
        # unit_price 为含手工费的成交单价。优惠金额只比较商品原价与
        # 扣除手工费后的价格；差额由下方余额结算多退少补。
        price = balance_service.money(new_price)
        original = balance_service.money(item.original_price)
        labor_fee = balance_service.money(item.labor_fee)
        if price < labor_fee or (price == labor_fee and order.order_type != "sample"):
            raise ValueError("成交单价必须高于手工费，优惠后商品单价必须大于 0")
        if price > original + labor_fee:
            raise ValueError(f"优惠价不能高于原价 ¥{original:.2f}（成交单价上限含手工费 ¥{original + labor_fee:.2f}）")
        if price == labor_fee and price != balance_service.money(item.unit_price) and order.status != C.ORDER_DRAFT:
            raise ValueError("零价样单明细必须在草稿中设置并提交审核")
        if price != balance_service.money(item.unit_price):
            item.default_discount_price = price_review.default_price(item)
            item.unit_price = price
            item.discount_amount = balance_service.money(original - (price - labor_fee))
            if price - labor_fee != price_review.default_price(item):
                item.pricing_rule = "manual_override"

    if "guest_order_date" in data:
        item.guest_order_date = data["guest_order_date"]
    for field in _TEXT_FIELDS:
        if field in data:
            setattr(item, field, data[field])
    for field in _IMAGE_FIELDS:
        if field in data and data[field] is not None:
            setattr(item, field, data[field])

    progress_service.recalc_item_status(db, item)
    progress_service.sync_order_status(db, item.order_id)
    try:
        balance_service.sync_order_finance(
            db, order, user_id=user_id or order.created_by,
            reason=f"订单 {order.domestic_no} 修改明细差额",
        )
        db.commit()
        return item
    except Exception:
        db.rollback()
        raise


def delete_item(db: Session, item_id: int, user_id: int | None = None) -> None:
    """有报工记录的明细不能删 —— 删了车间的工时就凭空消失了。"""
    db.info["domestic_actor_id"] = user_id
    order, item = _lock_order_then_item(db, item_id)
    if item.status == C.ITEM_TERMINATED:
        raise ValueError("该明细已终止，不能修改")
    if item.termination_records:
        raise ValueError("该明细已有终止记录，不能删除；请保留数量与退款审计")
    from app.domestic.shipment_service import assert_item_unshipped
    assert_item_unshipped(db, item)
    _ensure_order_creator(order, user_id)
    reported = db.query(func.count(DomesticReportLog.id)).filter(
        DomesticReportLog.item_id == item_id
    ).scalar()
    if reported:
        raise ValueError(f"该明细已有 {reported} 条报工记录，不能删除；如需作废请终止该明细")
    skipped = db.query(func.count(DomesticSkipLog.id)).filter(
        DomesticSkipLog.item_id == item_id
    ).scalar()
    if skipped:
        raise ValueError(f"该明细已有 {skipped} 条跳过记录，不能删除；如需作废请终止该明细")
    order_id = order.id
    if order.status in (C.ORDER_TERMINATED, C.ORDER_SHIPPED):
        raise ValueError("已终止/已发货的订单不能删除明细")
    if order.status in (C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED):
        raise ValueError("订单待审核/已驳回，审核通过前不能删除明细")
    # Current read: a sibling may have been terminated while waiting for the order lock.
    remaining = len(db.query(DomesticOrderItem.id).filter(
        DomesticOrderItem.order_id == order_id,
        DomesticOrderItem.status != C.ITEM_TERMINATED,
    ).with_for_update().all())
    if remaining <= 1:
        raise ValueError("订单至少保留一行明细；如需作废请终止该明细")
    order.item_count = max(0, int(order.item_count or 0) - 1)
    order.total_unit_qty = max(0, int(order.total_unit_qty or 0) - item.order_qty)
    # 主动清空幂等记录的 item_id，既不依赖测试库是否启用 FK pragma，也让
    # 重放在锁订单后只读幂等行，不再为“确认明细是否存在”反向锁回明细行。
    db.query(DomesticItemAppendRequest).filter(
        DomesticItemAppendRequest.item_id == item.id
    ).update({DomesticItemAppendRequest.item_id: None}, synchronize_session=False)
    db.delete(item)
    db.flush()
    progress_service.sync_order_status(db, order_id)
    try:
        balance_service.sync_order_finance(
            db, order, user_id=user_id or order.created_by,
            reason=f"订单 {order.domestic_no} 删除明细退款",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def attach_route(
    db: Session,
    item_id: int,
    route_id: int | None = None,
    user_id: int | None = None,
) -> dict:
    """给缺路线的在制明细补配工艺路线（漏配映射后的补救路径）。"""
    db.info["domestic_actor_id"] = user_id
    order, item = _lock_order_then_item(db, item_id)
    if item.status == C.ITEM_TERMINATED:
        raise ValueError("该明细已终止，不能修改")
    _ensure_order_creator(order, user_id)
    if order.status in (C.ORDER_TERMINATED, C.ORDER_SHIPPED):
        raise ValueError("已终止/已发货的订单不能重配工艺路线")
    if order.status in (C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED):
        raise ValueError("订单待审核/已驳回，审核通过前不能重配工艺路线")
    if item.route_id is not None:
        reported = db.query(func.count(DomesticReportLog.id)).filter(
            DomesticReportLog.item_id == item.id
        ).scalar()
        if reported:
            raise ValueError(f"该明细已有 {reported} 条报工记录，不能重建工序进度")
        skipped = db.query(func.count(DomesticSkipLog.id)).filter(
            DomesticSkipLog.item_id == item.id
        ).scalar()
        if skipped:
            raise ValueError(f"该明细已有 {skipped} 条跳过记录，不能重建工序进度")
        raise ValueError("该明细已配置工艺路线，不能重复补配")
    rid = route_id
    expected_route = order_kind_service.resolve_order_route(
        db, order_kind=order.order_kind, order_category=order.order_category,
        product_type=(item.attrs_snapshot or {}).get("product_type"),
    )
    if rid is not None and rid != expected_route:
        raise ValueError("工艺路线必须与订单大类、订单类别和产品类型一致")
    if rid is None:
        rid = expected_route
    if rid is None:
        raise ValueError("没有可用的工艺路线，请先在「工艺路线映射」里配好这个工艺")

    steps = progress_service.init_item_progress(db, item, route_id=rid)
    if not steps:
        raise ValueError("该工艺路线还没有配工序")
    progress_service.recalc_item_status(db, item)
    progress_service.sync_order_status(db, item.order_id)
    db.commit()
    return {"item_id": item.id, "route_id": rid, "step_count": steps}


# ── 发货与终止 ────────────────────────────────────────


def submit_draft(
    db: Session,
    order_id: int,
    payload: DraftSubmitRequest,
    user_id: int,
) -> dict:
    """Reprice a saved draft and deduct the confirmed amount exactly once."""
    db.info["domestic_actor_id"] = user_id
    try:
        _ensure_sqlite_outer_transaction(db)
        order = _get_order_or_raise(db, order_id, lock=True)
        _ensure_order_creator(order, user_id)
        request_hash = _pricing_request_hash(
            operation="submit",
            target_customer_id=order.customer_id,
            expected_quotes=payload.expected_quotes,
        )
        replay = _pricing_replay_or_none(
            db,
            order_id=order.id,
            request_id=payload.request_id,
            request_hash=request_hash,
        )
        if replay is not None:
            if replay.get("review_version", 0) != order.review_version or order.status == C.ORDER_DRAFT:
                raise ReviewVersionConflict("该提交已撤回或审核轮次已变化，请刷新并重新提交")
            db.commit()
            return replay
        if order.status != C.ORDER_DRAFT:
            raise ValueError("只有草稿订单可以提交")

        production = order_kind_service.is_production(order)
        customer = None if production else _lock_customer(db, order.customer_id)
        items = _lock_draft_items(db, order.id)
        # 特单没有原始价格，草稿提交时不重新报价，直接按录入的销售价结算
        if production:
            total = balance_service.money(0)
        elif order.order_category == "special":
            total = balance_service.money(sum(
                balance_service.money(item.unit_price) * item.order_qty for item in items
            ))
            available = balance_service.money(customer.balance)
            if customer.settle_mode != "credit" and available < total:
                raise ValueError(
                    f"客户「{customer.shop_name}」余额不足：当前 ¥{available:.2f}，"
                    f"本次需扣 ¥{total:.2f}"
                )
        else:
            _validate_expected_item_set(items, payload.expected_quotes)
            quotes = _lock_and_validate_saved_item_quotes(
                db,
                customer=customer,
                items=items,
                expected_quotes=payload.expected_quotes,
                allow_zero_manual=order.order_type == "sample",
            )
            total = balance_service.money(sum(
                (balance_service.money(quote.discount.final_price) + balance_service.money(item.labor_fee))
                * item.order_qty
                for item, quote in zip(items, quotes)
            ))
            available = balance_service.money(customer.balance)
            if customer.settle_mode != "credit" and available < total:
                raise ValueError(
                    f"客户「{customer.shop_name}」余额不足：当前 ¥{available:.2f}，"
                    f"本次需扣 ¥{total:.2f}"
                )
            _apply_saved_item_quotes(items, quotes)
        # 偏离系统默认价的提交先落待审核（不扣款），审核通过才转生产中
        requires_review = (
            not production
            and any(
                price_review.item_price_changed(item)
                for item in items
            )
        )
        order.status = C.ORDER_PENDING_REVIEW if requires_review else C.ORDER_PRODUCING
        if requires_review:
            order.review_version += 1
        if customer and not requires_review:
            # 待审核单不推进下单节奏：审核通过时才记 last_order_date（与统计口径一致）
            customer.last_order_date = max(
                value for value in (customer.last_order_date, order.order_date)
                if value is not None
            )
        db.flush()
        balance_service.sync_order_finance(
            db, order, user_id=user_id,
            reason=f"草稿订单 {order.domestic_no} 提交扣款",
        )
        result = {
            "id": order.id,
            "customer_id": order.customer_id,
            "status": order.status,
            "review_version": order.review_version,
            "total_amount": float(order.total_amount or 0),
            "charged_amount": float(order.charged_amount or 0),
            "replayed": False,
        }
        _store_pricing_result(
            db,
            order_id=order.id,
            request_id=payload.request_id,
            operation="submit",
            request_hash=request_hash,
            result=result,
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def withdraw_review(db: Session, order_id: int, user_id: int, *, review_version: int) -> dict:
    """Return a pending price review to an editable draft under the approval lock."""
    db.info["domestic_actor_id"] = user_id
    try:
        order = _get_order_or_raise(db, order_id, lock=True)
        _ensure_order_creator(order, user_id)
        if order.review_version != review_version:
            raise ReviewVersionConflict("审核轮次已变化，请刷新订单后重试")
        if order.status != C.ORDER_PENDING_REVIEW:
            raise ValueError("只有待审核订单可以撤回")
        if balance_service.money(order.charged_amount or 0) != 0:
            raise ValueError("订单已有扣款，不能撤回审核")
        order.status = C.ORDER_DRAFT
        order.reviewed_by = None
        order.reviewed_at = None
        order.review_remark = None
        db.commit()
        return {"id": order.id, "status": order.status}
    except Exception:
        db.rollback()
        raise


def review_order(
    db: Session,
    order_id: int,
    *,
    decision: str,
    remark: str | None,
    reviewer_id: int,
    can_admin: bool,
    review_version: int,
) -> dict:
    """审核优惠价订单：通过=转生产中并按报价快照扣款；驳回=落已驳回。

    待审核单从未扣款，驳回不需要退款；报价以提交时快照为准，审核不重算。
    """
    db.info["domestic_actor_id"] = reviewer_id
    try:
        order = _get_order_or_raise(db, order_id, lock=True)
        if order.review_version != review_version:
            raise ReviewVersionConflict("审核轮次已变化，请刷新订单并核对新报价")
        if order.status != C.ORDER_PENDING_REVIEW:
            raise ValueError("该订单不在待审核状态，请刷新查看最新状态")
        # 审自己不成立；domestic:admin / super_admin 兜底（如只有一人在岗）
        if order.created_by == reviewer_id and not can_admin:
            raise ValueError("不能审核自己提交的订单")
        remark = (remark or "").strip()
        if decision == "reject":
            if len(remark) < 2:
                raise ValueError("驳回必须填写原因（至少 2 个字）")
            order.status = C.ORDER_REJECTED
            order.reviewed_by = reviewer_id
            order.reviewed_at = beijing_now()
            order.review_remark = remark
            order.remark = f"{order.remark or ''}\n[审核驳回] {remark}".strip()[:1000]
            db.commit()
            return {"id": order.id, "status": order.status}
        production = order_kind_service.is_production(order)
        customer = None if production else _lock_customer(db, order.customer_id)
        order.status = C.ORDER_PRODUCING
        order.reviewed_by = reviewer_id
        order.reviewed_at = beijing_now()
        order.review_remark = remark or None
        if customer:
            customer.last_order_date = max(
                value for value in (customer.last_order_date, order.order_date)
                if value is not None
            )
        db.flush()
        # 通过即正式下单：余额校验与扣款发生在这一刻；余额不足则整单回滚保持待审核
        balance_service.sync_order_finance(
            db, order, user_id=reviewer_id,
            reason=f"订单 {order.domestic_no} 审核通过扣款",
        )
        db.commit()
        return {
            "id": order.id,
            "status": order.status,
            "total_amount": float(order.total_amount or 0),
            "charged_amount": float(order.charged_amount or 0),
        }
    except Exception:
        db.rollback()
        raise


def ship_item(db: Session, item_id: int, payload: ItemShipRequest, user_id: int | None = None) -> DomesticOrderItem:
    """Existing whole-line action creates a delivery batch through the same unit guards."""
    from app.domestic.shipment_service import create_shipment
    from app.domestic.shipment_schemas import ShipmentCreate, ShipmentItemInput
    order, item = _lock_order_then_item(db, item_id)
    if item.status == C.ITEM_TERMINATED:
        raise ValueError("该明细已终止，不能修改")
    _ensure_order_creator(order, user_id)
    if order.status == C.ORDER_TERMINATED:
        raise ValueError("订单已终止，不能登记发货")
    if order_kind_service.is_production(order):
        raise ValueError("生产订单无需登记发货")
    if item.status == C.ITEM_SHIPPED:
        raise ValueError("该明细已发货")
    progress_service.recalc_item_status(db, item)
    if item.status != C.ITEM_DONE:
        raise ValueError("该明细还没做完，不能登记发货")
    from app.domestic.shipment_service import shipped_unit_ids
    remaining = item.order_qty - len(shipped_unit_ids(db, item.id, lock=True))
    from app.domestic.shipment_models import DomesticShipment, DomesticShipmentLine
    db.query(DomesticCustomer).filter_by(id=order.customer_id).populate_existing().with_for_update().one()
    # A cancelled delivery starts a new cycle; retries within that cycle keep one key.
    # Count cancellations: cancelling an older batch must also advance the cycle.
    cancelled = db.query(DomesticShipment.id).join(DomesticShipmentLine).filter(
        DomesticShipmentLine.item_id == item.id, DomesticShipment.cancelled_at.isnot(None),
    ).order_by(DomesticShipment.id).with_for_update().all()
    request_id = f"legacy-ship:{item.id}" + (f":cycle:{len(cancelled)}" if cancelled else "")
    create_shipment(db, ShipmentCreate(
        customer_id=order.customer_id, ship_time=payload.ship_time,
        request_id=request_id, items=[ShipmentItemInput(
            item_id=item.id, quantity=remaining, ship_weight=payload.ship_weight,
        )],
    ), user_id or order.created_by)
    return item


def terminate_item(db: Session, item_id: int, reason: str, user_id: int,
                   *, qty: int | None = None, request_id: str | None = None) -> DomesticOrderItem:
    from app.domestic.termination_service import terminate_item as cancel
    return cancel(db, item_id, reason, user_id, qty=qty, request_id=request_id)


def terminate_order(
    db: Session,
    order_id: int,
    reason: str | None,
    user_id: int | None = None,
) -> DomesticOrder:
    db.info["domestic_actor_id"] = user_id
    try:
        order = _get_order_or_raise(db, order_id, lock=True)
        _ensure_order_creator(order, user_id)
        if order.status == C.ORDER_TERMINATED:
            raise ValueError("订单已终止")
        if order.status == C.ORDER_SHIPPED:
            raise ValueError("已发货的订单不能终止")
        order.status = C.ORDER_TERMINATED
        if reason:
            # remark 列宽 1000，拼接后截断——超长该是提示不是 500
            order.remark = f"{order.remark or ''}\n[终止] {reason}".strip()[:1000]
        balance_service.refund_order_charge(
            db, order, user_id=user_id or order.created_by,
            reason=f"订单 {order.domestic_no} 终止退款：{reason or '未填写原因'}",
        )
        db.commit()
        return order
    except Exception:
        db.rollback()
        raise


def delete_order(
    db: Session, order_id: int, user_id: int | None = None, *, allow_non_draft: bool = True,
) -> None:
    """软删。已有报工记录的订单只能终止，不能删。"""
    db.info["domestic_actor_id"] = user_id
    order = _get_order_or_raise(db, order_id, lock=True)
    _ensure_order_creator(order, user_id)
    from app.domestic.shipment_service import assert_item_unshipped
    for item in db.query(DomesticOrderItem).filter_by(order_id=order.id).all():
        assert_item_unshipped(db, item)
    if not allow_non_draft and order.status != C.ORDER_DRAFT:
        raise ValueError("只能删除自己的草稿订单；非草稿订单需要内贸管理权限")
    reported = (
        db.query(func.count(DomesticReportLog.id))
        .join(DomesticOrderItem, DomesticOrderItem.id == DomesticReportLog.item_id)
        .filter(DomesticOrderItem.order_id == order_id, DomesticReportLog.revoked == 0)
        .scalar()
    )
    if reported:
        raise ValueError(f"该订单已有 {reported} 条报工记录，不能删除；请改用「终止订单」")
    try:
        balance_service.refund_order_charge(
            db, order, user_id=user_id or order.created_by,
            reason=f"订单 {order.domestic_no} 删除退款",
        )
        order.deleted_flag = 1
        db.commit()
    except Exception:
        db.rollback()
        raise
