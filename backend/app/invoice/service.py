"""Business logic for order invoices."""

import json
import re
from datetime import date, datetime
from app.core.time import beijing_today, beijing_now
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import HTTPException
from app.core.list_sort import apply_list_sort

from sqlalchemy import and_, case, exists, func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.auth.models import ArkUser, ArkUserExternalBinding
from app.invoice import accessory_price_service, delegation_service, item_group_service, price_service, product_service
from app.invoice.customer_profile_service import get_customer_grade, save_customer_grade
from app.invoice.models import CustomerProfile, Invoice, InvoiceDelegateGrant, InvoiceItem
from app.invoice.schemas import InvoiceCreate, InvoiceUpdate
from app.invoice.shipping_policy import validate_payment_channel, validate_payment_reference, alibaba_order_required
from app.invoice.screenshot_token import verify_preview_token
from app.invoice.screenshot_source import external_source_key, is_external_source_key, matched_order_id
from app.invoice.time_utils import beijing_now, to_beijing_time

_HEADER_FIELDS = (
    "customer_id", "customer_name", "contact_name", "contact_phone", "contact_email",
    "delivery_address", "sales_user_name", "sales_phone", "sales_email",
    "invoice_date", "express_channel", "shipping_fee", "surcharge_name",
    "surcharge_amount", "payment_term", "internal_payment_method", "alibaba_order_no", "paypal_invoice_no", "internal_discount",
    "packaging_quantity", "internal_accessory", "internal_received", "internal_balance",
    "internal_shipping_type", "okki_new_deal", "okki_free_shipping", "okki_first_return",
    "remark",
)

_SOURCE_FIELDS = (
    "source_type", "source_order_id", "source_order_no", "source_order_name",
    "source_image_sha256",
)

OverviewMetric = Literal["new_sign", "first_return"]
_OVERVIEW_METRIC_FLAGS = {"new_sign": Invoice.okki_new_deal, "first_return": Invoice.okki_first_return}


def list_invoices(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
    keyword: str | None = None,
    order_id: str | None = None,
    status: str | None = None,
    order_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    overview_metric: OverviewMetric | None = None,
    created_by: int | None = None,
    viewer_user_id: int | None = None,
    sort_field: str = "",
    sort_order: str = "",
    user=None,
) -> tuple[list[dict], int]:
    query = _filtered_invoice_query(
        db, created_by=created_by, viewer_user_id=viewer_user_id, user=user,
        keyword=keyword, order_id=order_id, status=status, order_type=order_type,
        date_from=date_from, date_to=date_to, overview_metric=overview_metric,
    )
    total = query.count()
    item_count = func.count(InvoiceItem.id)
    total_quantity = func.coalesce(func.sum(InvoiceItem.quantity), 0)
    sort_columns = {**{name: getattr(Invoice, name) for name in ("invoice_no", "customer_name", "order_type", "invoice_date", "total_amount", "status", "sync_status", "created_at")}, "item_count": item_count, "created_by_name": db.query(ArkUser.real_name).filter(ArkUser.id == Invoice.created_by).correlate(Invoice).scalar_subquery()}
    sort_columns["order_amount"] = Invoice.total_amount - Invoice.surcharge_amount
    rows = (
        apply_list_sort(query.outerjoin(InvoiceItem, and_(InvoiceItem.invoice_id == Invoice.id, InvoiceItem.presale_archived == 0))
                        .group_by(Invoice.id).with_entities(Invoice, item_count, total_quantity), sort_field, sort_order, sort_columns, default=(Invoice.created_at.desc(),), tie_breakers=(Invoice.id.asc(),))
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    creator_names = _resolve_user_names(db, {inv.created_by for inv, _, _ in rows if inv.created_by})
    from app.invoice import list_receipts, order_sync_status

    paid = list_receipts.amounts(db, [invoice for invoice, _, _ in rows], user)
    tasks = order_sync_status.for_invoices(db, [invoice for invoice, _, _ in rows], user)
    from app.invoice_shipping.history import latest_carriers
    shipping = latest_carriers(db, [invoice.id for invoice, _, _ in rows], user)
    items = []
    for invoice, count, quantity in rows:
        received, payable = paid.get(invoice.id, (None, None))
        items.append(dict(_invoice_list_row(invoice, count, creator_names.get(invoice.created_by)),
                          **delegate_flags(invoice, viewer_user_id, user),
                          shipping_carrier=shipping.get(invoice.id),
                          sync_task=tasks.get(invoice.id), total_quantity=int(quantity),
                          received_amount=received, receipt_payable_amount=payable))
    return items, total


def delegate_flags(invoice, viewer_user_id, user):
    """Classify an already authorized row without additional per-invoice queries."""
    delegated = viewer_user_id is not None and viewer_user_id not in (invoice.sales_user_id, invoice.created_by)
    followup = delegated and delegation_service.is_portal_followup_invoice(invoice) and bool(
        {"invoice:write", "invoice:sync"}.intersection((user or {}).get("permissions", ()))
    )
    return {"delegate_read_only": delegated and not followup, "delegate_portal_followup": followup}


def _visible_invoice_query(
    db: Session,
    *,
    created_by: int | None = None,
    viewer_user_id: int | None = None,
    user=None,
    include_all_delegated: bool = False,
    read_permissions=("invoice:read", "invoice:write"),
):
    query = db.query(Invoice).filter(Invoice.status != 'deleted')
    if user is not None:
        from app.invoice.native_visibility import local_invoice_scope
        query = query.filter(local_invoice_scope(db, user, read_permissions=read_permissions))
    if viewer_user_id is not None:
        active_grant = exists().where(
            InvoiceDelegateGrant.delegate_user_id == viewer_user_id,
            InvoiceDelegateGrant.sales_user_id == Invoice.sales_user_id,
            ArkUser.id == InvoiceDelegateGrant.sales_user_id,
            ArkUser.deleted_at.is_(None),
            ArkUser.is_active.is_(True),
        )
        if not include_all_delegated:
            active_grant = and_(Invoice.created_by == viewer_user_id, active_grant)
        query = query.filter(or_(Invoice.sales_user_id == viewer_user_id, active_grant))
    elif created_by is not None:
        query = query.filter(Invoice.created_by == created_by)
    return query


def _filtered_invoice_query(
    db: Session,
    *,
    created_by: int | None,
    viewer_user_id: int | None,
    user,
    keyword: str | None,
    order_id: str | None,
    status: str | None,
    order_type: str | None,
    date_from: date | None,
    date_to: date | None,
    overview_metric: OverviewMetric | None,
    overview_only: bool = False,
):
    query = _visible_invoice_query(
        db, created_by=created_by, viewer_user_id=viewer_user_id, user=user, include_all_delegated=True,
    )
    if overview_only or overview_metric:
        query = query.filter(Invoice.sync_status == "synced", Invoice.status.notin_(("cancel_pending", "cancelled")))
    else:
        query = query.filter(Invoice.status != "cancelled")
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(Invoice.invoice_no.like(like), Invoice.customer_name.like(like), Invoice.customer_id.like(like)))
    if order_id:
        query = query.filter(Invoice.xiaoman_order_id == order_id)
    if status:
        query = query.filter(Invoice.status == status)
    if order_type:
        query = query.filter(Invoice.order_type == order_type)
    if date_from:
        query = query.filter(Invoice.invoice_date >= date_from)
    if date_to:
        query = query.filter(Invoice.invoice_date <= date_to)
    if overview_metric:
        query = query.filter(_OVERVIEW_METRIC_FLAGS[overview_metric] == 1)
    return query


def summarize_invoices(
    db: Session,
    *,
    date_from: date,
    date_to: date,
    keyword: str | None = None,
    order_id: str | None = None,
    status: str | None = None,
    order_type: str | None = None,
    overview_metric: OverviewMetric | None = None,
    created_by: int | None = None,
    viewer_user_id: int | None = None,
    user=None,
) -> dict:
    """Aggregate all matching visible orders within the overview's synced scope."""
    query = _filtered_invoice_query(
        db, created_by=created_by, viewer_user_id=viewer_user_id, user=user,
        keyword=keyword, order_id=order_id, status=status, order_type=order_type,
        date_from=date_from, date_to=date_to, overview_metric=overview_metric, overview_only=True,
    )
    is_usd = func.upper(Invoice.currency) == "USD"
    order_count, new_sign_count, first_return_count, unknown_new_sign_count, gmv, receivable_amount, usd_order_count = query.with_entities(
        func.count(Invoice.id),
        func.count(func.distinct(case((_OVERVIEW_METRIC_FLAGS["new_sign"] == 1, Invoice.customer_id)))),
        func.count(func.distinct(case((_OVERVIEW_METRIC_FLAGS["first_return"] == 1, Invoice.customer_id)))),
        func.coalesce(func.sum(case((Invoice.okki_new_deal.is_(None), 1), else_=0)), 0),
        func.coalesce(func.sum(case((is_usd, Invoice.total_amount - Invoice.surcharge_amount), else_=0)), 0),
        func.coalesce(func.sum(case((is_usd, Invoice.total_amount), else_=0)), 0),
        func.coalesce(func.sum(case((is_usd, 1), else_=0)), 0),
    ).one()
    gmv = _money(Decimal(gmv or 0))
    usd_order_count = int(usd_order_count or 0)
    from app.invoice import list_receipts

    received, partial = list_receipts.summarize_usd(db, query.filter(is_usd), usd_order_count, user)
    return {
        "gmv": gmv,
        "receivable_amount": _money(receivable_amount),
        "received_amount": received,
        "received_amount_partial": partial,
        "new_sign_count": int(new_sign_count or 0),
        "first_return_count": int(first_return_count or 0),
        "unknown_new_sign_count": int(unknown_new_sign_count or 0),
        "order_count": int(order_count or 0),
        "average_order_amount": _money(gmv / usd_order_count) if usd_order_count else Decimal("0.00"),
        "non_usd_count": int(order_count or 0) - usd_order_count,
    }


def _resolve_user_names(db: Session, user_ids: set[int]) -> dict[int, str]:
    if not user_ids:
        return {}
    rows = db.query(ArkUser.id, ArkUser.real_name).filter(ArkUser.id.in_(user_ids)).all()
    return {uid: name for uid, name in rows}


def get_customer_contact_defaults(
    db: Session, customer_id: str, *, exclude_order_id: str | None = None,
) -> dict:
    """客户联系人快照、最新单备注及 OKKI 历史订单标记，录入页自动填充用。

    组织级共享（刻意不受发票数据范围限制）：联系人/地址是客户数据（OKKI CRM
    同源），共享联系字段和复用备注，不额外返回金额字段。
    has_xiaoman_orders 供前端预判「是否新成交」开关默认值，
    first_return_default 供前端预判「是否首返」：客户恰好一张历史订单 → 1。
    exclude_order_id 供截图导入排除本发票对应的 OKKI 订单，避免把本单算作历史单。
    """
    defaults: dict = {
        "customer_grade": get_customer_grade(db, customer_id),
        "has_xiaoman_orders": customer_has_xiaoman_orders(
            db, customer_id, exclude_order_id=exclude_order_id,
        ),
        "first_return_default": customer_first_return_default(
            db, customer_id, exclude_order_id=exclude_order_id,
        ),
        # 首返旁展示「上次订单成交日期」参考（仅展示，不落库不推 OKKI）；
        # 新成交（无历史单）时为 None → 前端留空
        "last_order_date": customer_last_order_date(db, customer_id, exclude_order_id=exclude_order_id),
    }
    # 备注取真正最近一单：不受联系信息是否填写影响，也不跳过空备注。
    # 系统更新老单不能改变排序；同刻创建用 id 保证确定性。
    defaults["remark"] = (
        db.query(Invoice.remark)
        .filter(Invoice.customer_id == customer_id)
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .limit(1)
        .scalar()
    ) or ""
    row = (
        db.query(
            Invoice.contact_name, Invoice.contact_phone,
            Invoice.contact_email, Invoice.delivery_address,
        )
        .filter(
            Invoice.customer_id == customer_id,
            (func.coalesce(Invoice.contact_name, "") != "")
            | (func.coalesce(Invoice.contact_phone, "") != "")
            | (func.coalesce(Invoice.contact_email, "") != "")
            | (func.coalesce(Invoice.delivery_address, "") != ""),
        )
        # created_at 而非 updated_at：推单/校验等状态写入都会 bump updated_at，
        # 会让被系统触碰的老单顶掉真正最新的联系信息
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .first()
    )
    if row is not None:
        defaults.update({
            "contact_name": row.contact_name,
            "contact_phone": row.contact_phone,
            "contact_email": row.contact_email,
            "delivery_address": row.delivery_address,
        })
    profile = db.get(CustomerProfile, customer_id)
    if profile is not None and profile.delivery_json is not None:
        delivery = profile.delivery_json
        defaults.update(contact_name=delivery.get("contact_name", ""), contact_phone=delivery.get("phone", ""),
            delivery_address="\n".join(str(delivery.get(key) or "") for key in
                ("address_line1", "address_line2", "city", "region", "postal_code", "country_code") if delivery.get(key)))
    return defaults


def customer_order_count(
    db: Session,
    customer_id: str,
    *,
    exclude_order_id: str | None = None,
    valid_only: bool = False,
) -> int:
    """该客户在 OKKI 投影的历史订单数（首返判定用）。

    valid_only=False 是「新成交」的存在性口径：只数是否有订单，不筛状态或个人单。
    valid_only=True 是首返口径：只数有效成交单（已结束/已结清，排除个人单），
    作废单、未成交单和「个人」单不计入——否则客户唯一一单是废单时会被判成首返，
    或废单把真正的第一次返单顶成复购。
    exclude_order_id 排除本发票已推出/截图来源的订单，防止自指翻转。
    """
    if not str(customer_id or "").strip():
        return 0
    schema = product_service._schema()
    conditions = ["o.company_id = :cid"]
    params: dict = {"cid": str(customer_id)}
    if valid_only:
        conditions.append(
            "(o.status = '13972831656' OR (o.status = '13972831654' AND o.status_name = '已结清'))"
        )
        conditions.append("(o.trail IS NULL OR CAST(o.trail AS CHAR) NOT LIKE '%个人%')")
    if exclude_order_id:
        conditions.append("o.order_id != :own")
        params["own"] = str(exclude_order_id)
    sql = f"SELECT COUNT(*) FROM `{schema}`.okki_orders o WHERE " + " AND ".join(conditions)
    return int(db.execute(text(sql), params).scalar() or 0)


def customer_has_xiaoman_orders(db: Session, customer_id: str, *, exclude_order_id: str | None = None) -> bool:
    """该客户在 OKKI 是否已有历史订单（「是否新成交」的兜底判据）。

    exclude_order_id：排除本发票已推出的订单——否则首推成功、投影同步回来后
    重推同一单，会被自己的订单判成"老客"翻转新成交。
    """
    return customer_order_count(db, customer_id, exclude_order_id=exclude_order_id) > 0


def customer_first_return_default(db: Session, customer_id: str, *, exclude_order_id: str | None = None) -> int:
    """首返智能默认：客户恰好一张有效历史订单时，本单是其有史以来第一次返单。

    0 张有效单=本单是新成交，1 张=本单首返，≥2 张=复购；作废/未成交/个人单
    不计入（见 customer_order_count 的 valid_only 口径）。
    """
    return 1 if customer_order_count(db, customer_id, exclude_order_id=exclude_order_id, valid_only=True) == 1 else 0


def customer_last_order_date(db: Session, customer_id: str, *, exclude_order_id: str | None = None):
    """该客户在 OKKI 最新一张订单的成交日期（account_date）。

    「首返」旁的参考信息：新成交（无历史单）返回 None。生产库
    `lsordertest.okki_orders.account_date` 是真 DATE 列（app/models/business.py:52），
    SQLAlchemy 返回 datetime.date，由端点 ok() 经 jsonable_encoder 序列化为 ISO 串。
    注意 DATE 列不可能等于空串 —— 只需 IS NOT NULL；写 `!= ''` 会在 MySQL 里把
    '' 转成非法日期 → NULL → 整表被排除（SQLite 存 TEXT 会掩盖此差异）。
    exclude_order_id 由 contact-defaults 在截图导入时传入，排除本发票对应的
    OKKI 订单，避免把本单当作「上次订单」。
    """
    if not str(customer_id or "").strip():
        return None
    schema = product_service._schema()
    sql = (
        f"SELECT account_date FROM `{schema}`.okki_orders "
        "WHERE company_id = :cid AND account_date IS NOT NULL"
    )
    params: dict = {"cid": str(customer_id)}
    if exclude_order_id:
        sql += " AND order_id != :own"
        params["own"] = str(exclude_order_id)
    sql += " ORDER BY account_date DESC LIMIT 1"
    row = db.execute(text(sql), params).first()
    return row[0] if row else None


def _own_okki_order_id(invoice: Invoice) -> str | None:
    """本发票对应的 OKKI 订单号，用作历史计数排除键。

    已推单取 xiaoman_order_id；截图导入的订单在 OKKI 已存在，取来源订单
    source_order_id。截图匹配不到既有订单时该值是外部幂等键而非订单号，
    不能拿来做排除。
    """
    if invoice.xiaoman_order_id:
        return str(invoice.xiaoman_order_id)
    return matched_order_id(invoice.source_type, invoice.source_order_id)


def resolve_okki_flags(db: Session, invoice: Invoice) -> dict:
    """三个 OKKI 必填业务标记；空值兜底：新成交=客户在 OKKI 无历史订单，
    包邮=运费为 0，首返=客户恰好一张历史订单（本单是第一次返单）。

    两个历史口径兜底都排除本发票自己的订单（已推单或截图来源单），
    否则同一张单会被算成自己的历史，翻转新成交/首返。
    """
    own_order_id = _own_okki_order_id(invoice)
    new_deal = invoice.okki_new_deal
    if new_deal is None:
        has_history = customer_has_xiaoman_orders(
            db, invoice.customer_id, exclude_order_id=own_order_id,
        )
        new_deal = 0 if has_history else 1
    free_shipping = invoice.okki_free_shipping
    if free_shipping is None:
        free_shipping = 1 if Decimal(invoice.shipping_fee or 0) == 0 else 0
    first_return = invoice.okki_first_return
    if first_return is None:
        # 与「新成交」共用同一份历史订单口径：排除本单防自指
        first_return = customer_first_return_default(
            db, invoice.customer_id, exclude_order_id=own_order_id,
        )
    return {
        "okki_new_deal": int(new_deal),
        "okki_free_shipping": int(free_shipping),
        "okki_first_return": int(first_return),
    }


def delete_invoice(db: Session, invoice: Invoice, *, actor_id=None) -> None:
    """Judge by xiaoman_order_id, not sync_status: editing flips a synced invoice
    back to not_synced while the real OKKI order still exists, and deleting would
    orphan it AND cascade-drop its push audit logs."""
    if invoice.source_type == "portal":
        raise ValueError("门户发票必须保留订单关联，不允许删除；请使用作废流程")
    if invoice.transaction_mode != 'legacy':
        raise ValueError('本地订单请使用独立订单取消流程，保留原合同与办理权记录')
    from app.invoice.transition_gate import require_invoice
    authority = require_invoice(db, invoice, 'legacy')
    from app.invoice.lifecycle_guard import ensure_mutable
    ensure_mutable(db, invoice)
    from app.receipt.invoice_link import guard_delete
    guard_delete(db, invoice)
    if invoice.xiaoman_order_id or invoice.sync_status in {"synced", "sync_uncertain"}:
        raise ValueError("该发票已同步或同步结果待核对，不允许删除，请先在小满侧确认")
    from app.invoice_shipping.models import Shipment
    if db.scalar(select(Shipment.id).where(Shipment.invoice_id == invoice.id,
                 Shipment.sandbox.is_(False), Shipment.status != "failed").limit(1).with_for_update()):
        raise ValueError("该发票已申请正式运单，不能删除，请先核实发货情况")
    # Zero allocation audit rows remain with the archived contract. Pending or
    # nonzero responsibility must first be reversed, never silently discarded.
    from app.semifinished.models import InvoiceAllocation

    allocations = db.query(InvoiceAllocation).filter(InvoiceAllocation.invoice_id == invoice.id).all()
    if any(
        row.status == "pending"
        or Decimal(row.allocated_qty_grams or 0) != 0
        or Decimal(row.pending_delta_grams or 0) != 0
        for row in allocations
    ):
        raise ValueError("该发票存在半成品库存记录，请先完成库存恢复后再删除")
    # Every saved draft now has an immutable authority identity. Archive it
    # instead of deleting its audit, ingest idempotency or zero-allocation facts.
    from app.commerce_transition import service as ownership
    if authority.confirmed_at is None:
        try:
            ownership._no_draft_facts(db, invoice)
        except ownership.TransitionError:
            pass  # Existing history remains subject to explicit closure review.
        else:
            authority.settled_evidence = {'basis': 'unconfirmed_draft_archive',
                'actor_id': actor_id, 'no_economic_facts_checked_at': beijing_now().isoformat()}
    invoice.status = 'deleted'
    authority.state = 'frozen'
    audit = {'actor_id': actor_id, 'invoice_no': invoice.invoice_no, **_release_draft_identity(db, invoice)}
    from app.commerce_transition.service import _event
    _event(db, authority, 'draft_deleted', audit)


DELETED_NO_MARK = "~DEL~"


def _release_draft_identity(db: Session, invoice: Invoice) -> dict:
    """Free the unique number and screenshot keys of an archived draft.

    The archived row keeps its audit/authority, but must not hold the
    salesperson's number or the screenshot idempotency key. The original
    values are returned for the immutable deletion event.
    """
    width = Invoice.__table__.c.invoice_no.type.length
    tag = f"{DELETED_NO_MARK}{invoice.id}"
    released = {'released_invoice_no': f"{invoice.invoice_no[:width - len(tag)]}{tag}"}
    invoice.invoice_no = released['released_invoice_no']
    if invoice.source_type == "okki_screenshot":
        released['source_order_id'] = invoice.source_order_id
        released['source_image_sha256'] = invoice.source_image_sha256
        invoice.source_order_id = invoice.source_image_sha256 = None
    elif invoice.source_type == "external_api":
        # The archived draft keeps its own request identity (source_order_id), but
        # the external order's ingest slot is released so the site can submit it
        # again with a new request, as the pre-archive delete allowed.
        from app.integration.models import InvoiceIngestRequest
        rows = db.query(InvoiceIngestRequest).filter(
            InvoiceIngestRequest.invoice_id == invoice.id).with_for_update().all()
        released['ingest_requests'] = [{'request_id': row.public_id, 'external_order_id': row.external_order_id}
                                       for row in rows]
        for row in rows:
            db.delete(row)
    return released


def get_invoice(db: Session, invoice_id: int, *, for_update: bool = False) -> Invoice | None:
    """for_update: 推单端点用行锁串行化——两个会话同时首推同一发票会各建一张真实
    OKKI 订单（无沙箱）；持锁期间并发编辑的 header UPDATE 也会阻塞到推单落库。"""
    query = (
        db.query(Invoice)
        .options(
            selectinload(Invoice.items).selectinload(InvoiceItem.group),
            selectinload(Invoice.item_groups),
        )
        .filter(Invoice.id == invoice_id, Invoice.status != 'deleted')
        .populate_existing()
    )
    if for_update:
        query = query.with_for_update()
    return query.first()


def _apply_merchandiser(db: Session, invoice: Invoice, merchandiser_id: int | None) -> None:
    """跟单员快照：姓名以 ark_users 实时值为准；None/空 = 清空。"""
    if not merchandiser_id:
        invoice.merchandiser_id = None
        invoice.merchandiser_name = None
        return
    user = delegation_service.get_active_user(db, merchandiser_id)
    if user is None:
        raise ValueError("指定跟单员不存在或已停用")
    invoice.merchandiser_id = user.id
    invoice.merchandiser_name = user.real_name or user.username


def create_invoice(
    db: Session,
    body: InvoiceCreate,
    user_id: int | None = None,
    *,
    allow_screenshot_source: bool = False,
    allow_external_source: bool = False,
    allow_portal_source: bool = False,
) -> Invoice:
    validate_payment_channel(body.internal_payment_method, body.express_channel)
    validate_payment_reference(body.internal_payment_method, body.express_channel, body.alibaba_order_no, body.paypal_invoice_no)
    if allow_portal_source and (allow_external_source or allow_screenshot_source):
        raise ValueError("发票创建入口来源授权冲突")
    if (body.source_type == "portal") != allow_portal_source:
        raise ValueError("门户来源发票只能通过客户订单审核入口创建")

    if body.transaction_route == 'local':
        from app.invoice import transition_editor
        return transition_editor.create(db, body, user_id)

    from app.commerce_transition import service as commerce_authority
    commerce_authority.require_phase(db, 'legacy')
    from app.trade.service import local_mode
    if local_mode():
        raise ValueError("交易已切换到方舟，请使用本地订单入口并选择本地客户与SKU")
    if body.order_type == "presale":
        from app.invoice.settlement_policy import require_enabled
        require_enabled()
        if body.shipping_fee:
            raise ValueError("预售主单不含运费，请在发货结算时填写")
        if len(body.invoice_no or "") > 56:
            raise ValueError("预售发票号最多56字符，需预留分批出库编号")
    if allow_screenshot_source and allow_external_source:
        raise ValueError("发票创建入口来源授权冲突")
    if body.source_type == "okki_screenshot" and not allow_screenshot_source:
        raise ValueError("截图来源发票必须通过截图预览入口创建")
    if allow_screenshot_source and body.source_type != "okki_screenshot":
        raise ValueError("截图创建入口只接受已确认的 OKKI 截图发票")
    if body.source_type == "external_api" and not allow_external_source:
        raise ValueError("外部 API 来源发票只能通过站点接入接口创建")
    if allow_external_source and body.source_type != "external_api":
        raise ValueError("站点接入入口只接受 external_api 来源发票")
    if body.source_type == "manual" and body.source_preview_token:
        raise ValueError("手工发票不能携带截图预览凭证")
    sales_user_id = body.sales_user_id or user_id
    # HTTP 新流程显式提交 sales_user_id，必须校验本人/代办授权。未显式提交仅保留给
    # 既有内部调用与测试；路由仍由登录依赖保证真实请求存在 user_id。
    sales_user = None
    if body.sales_user_id is not None:
        if user_id is None:
            raise HTTPException(403, "无法确认用户身份，禁止创建发票")
        sales_user = delegation_service.ensure_can_delegate(db, user_id, body.sales_user_id)
    elif user_id is not None:
        sales_user = db.get(ArkUser, user_id)
    invoice_no = (body.invoice_no or "").strip()
    if invoice_no:
        if invoice_no_exists(db, invoice_no):
            raise ValueError(f"发票号 {invoice_no} 已存在，请更换")
    else:
        invoice_no = suggest_invoice_no(db, user_id, body.order_type)
    if body.source_type == "okki_screenshot" and body.source_order_id:
        with db.no_autoflush:
            duplicate_source = db.query(Invoice.id).filter(
                Invoice.source_type == "okki_screenshot",
                Invoice.source_order_id == str(body.source_order_id),
            ).first()
        if duplicate_source:
            raise ValueError("同一 OKKI 截图订单已经创建过发票，请勿重复导入")
    invoice = Invoice(
        transaction_mode="legacy",
        invoice_no=invoice_no,
        order_type=body.order_type,
        currency=body.currency or "USD",
        sales_user_id=sales_user_id,
        created_by=user_id,
        updated_by=user_id,
    )
    for field in _HEADER_FIELDS:
        setattr(invoice, field, getattr(body, field))
    for field in _SOURCE_FIELDS:
        setattr(invoice, field, getattr(body, field))
    # 业务归属只认 sales_user_id；请求中的文本快照不可改变真实归属。
    if sales_user is not None:
        invoice.sales_user_name = sales_user.username
        invoice.sales_phone = sales_user.phone
        invoice.sales_email = sales_user.email
    _apply_merchandiser(db, invoice, body.merchandiser_id)
    # OKKI 业务标记空值兜底（null=自动判定）
    for field, value in resolve_okki_flags(db, invoice).items():
        setattr(invoice, field, value)
    invoice.inspection_requirement = body.inspection_requirement or (
        "detail" if invoice.okki_new_deal == 1 else "single")
    invoice.customer_grade = (body.customer_grade if "customer_grade" in body.model_fields_set
                              else get_customer_grade(db, body.customer_id))
    db.add(invoice)
    _replace_items(db, invoice, body, user_id=user_id)
    _refresh_invoice_totals(invoice)
    _validate_internal_settlement(invoice)
    _validate_screenshot_source(
        db,
        invoice,
        preview_token=body.source_preview_token,
        actor_user_id=user_id,
        require_preview_token=allow_screenshot_source,
        request_payload=body,
    )
    db.flush()
    commerce_authority.ensure_authority(db, invoice, route='legacy', confirmed=False,
        source_evidence={'explicit_transaction_mode': 'legacy', 'source_type': invoice.source_type,
                         'created_by': user_id})
    # Portal-sourced PIs skip the creation-time receipt intent draft; their
    # collection is handled later through the existing Ark receipt entries
    # (manual receipt or invoice edit), same as historical invoices.
    if body.source_type != "portal":
        from app.receipt.invoice_link import save_draft
        save_draft(db, invoice, body.receipt_draft, user_id, new=True)
    if "customer_grade" in body.model_fields_set:
        save_customer_grade(db, invoice.customer_id, invoice.customer_grade, user_id)
    db.flush()
    return invoice


def update_invoice(db: Session, invoice: Invoice, body: InvoiceUpdate, user_id: int | None = None, *, linked_change=False, receipt_rows=None, order_only_delegate=False) -> Invoice:
    if order_only_delegate:
        protected = {"receipt_draft", "internal_received", "internal_balance", "local_deposit_amount", "local_deposit_charge"}
        if protected.intersection(body.model_fields_set):
            raise HTTPException(403, "代办门户订单不能修改回款或资金字段")
        if invoice.order_type == "presale" and (invoice.internal_received is not None or invoice.internal_balance is not None):
            raise ValueError("预售订单存在历史预付款数据，请由原权限人员核对后编辑")
    validate_payment_channel(body.internal_payment_method, body.express_channel)
    validate_payment_reference(body.internal_payment_method, body.express_channel, body.alibaba_order_no, body.paypal_invoice_no)
    if invoice.transaction_mode == 'local':
        if body.transaction_route == 'legacy':
            raise ValueError('本地订单不能通过旧路线编辑入口保存，请保持原办理路线')
        from app.invoice import transition_editor
        return transition_editor.update(db, invoice, body, user_id)
    if body.transaction_route == 'local':
        raise ValueError("旧路线订单不能通过普通保存切换，请先核验并办理责任承接")
    from app.receipt import invoice_link
    from app.invoice.linked_sync_service import ensure_idle
    ensure_idle(invoice)
    if getattr(body, "expected_groups_version", None) is not None and getattr(body, "item_groups", None) is not None:
        item_group_service.load_groups(db, invoice)
        if item_group_service.version(invoice) != body.expected_groups_version:
            raise ValueError("明细分组已被他人修改，请刷新后再编辑")
    from app.invoice.lifecycle_guard import ensure_mutable
    ensure_mutable(db, invoice)
    from app.invoice.stock_reservations import remember
    remember(db, invoice)
    if body.order_type == "presale":
        from app.invoice.settlement_policy import require_enabled
        require_enabled()
        if body.shipping_fee:
            raise ValueError("预售主单不含运费")
        if len(body.invoice_no or "") > 56:
            raise ValueError("预售发票号最多56字符，需预留分批出库编号")
    if body.order_type != invoice.order_type and "presale" in {body.order_type, invoice.order_type}:
        raise ValueError("预售单与普通订单不能互相转换，请新建正确类型的订单")
    receipt_floor = invoice_link.guard_edit(db, invoice, body, receipt_rows=receipt_rows)
    receipt_fee_basis = (invoice.total_amount, invoice.surcharge_amount)
    from app.semifinished.models import InvoiceAllocation

    pending = db.query(InvoiceAllocation.id).filter(
        InvoiceAllocation.invoice_id == invoice.id,
        InvoiceAllocation.status == "pending",
    ).first()
    if pending:
        raise ValueError("该发票正在同步或等待半成品库存恢复，暂不能编辑")
    if body.sales_user_id is not None and body.sales_user_id != invoice.sales_user_id:
        raise ValueError("订单归属业务员不可修改，请重新创建订单")
    for field in _SOURCE_FIELDS:
        if getattr(body, field) != getattr(invoice, field):
            raise ValueError("订单来源信息不可修改，请重新创建订单")
    # 发票号开放编辑：空值=不改；改动需全库唯一（排除自身）
    new_no = (body.invoice_no or "").strip()
    if new_no and new_no != invoice.invoice_no:
        if invoice_no_exists(db, new_no, exclude_id=invoice.id):
            raise ValueError(f"发票号 {new_no} 已存在，请更换")
        invoice.invoice_no = new_no
    grade_changed = "customer_grade" in body.model_fields_set and (
        body.customer_grade != invoice.customer_grade or body.customer_id != invoice.customer_id
    )
    if "customer_grade" in body.model_fields_set:
        invoice.customer_grade = body.customer_grade
    elif body.customer_id != invoice.customer_id:
        invoice.customer_grade = get_customer_grade(db, body.customer_id)
    for field in _HEADER_FIELDS:
        if order_only_delegate and field in {"internal_received", "internal_balance"}:
            continue
        setattr(invoice, field, getattr(body, field))
    if "merchandiser_id" in body.model_fields_set:
        _apply_merchandiser(db, invoice, body.merchandiser_id)
    if "inspection_requirement" in body.model_fields_set:
        invoice.inspection_requirement = body.inspection_requirement
    sales_user = db.get(ArkUser, invoice.sales_user_id) if invoice.sales_user_id else None
    if sales_user:
        invoice.sales_user_name = sales_user.username
        invoice.sales_phone = sales_user.phone
        invoice.sales_email = sales_user.email
    invoice.currency = body.currency or "USD"
    invoice.updated_by = user_id
    if invoice.sync_status == "synced":
        # 保留 xiaoman_order_id/order_no：下次推单带 order_id 走 OKKI 编辑语义，
        # 清掉会导致重推产生重复订单（幂等编辑，07-07 设计文档 3.3）
        invoice.sync_status = "not_synced"
        invoice.status = "draft"
        invoice.synced_at = None
    # OKKI 业务标记空值兜底（null=自动判定）
    for field, value in resolve_okki_flags(db, invoice).items():
        setattr(invoice, field, value)
    _replace_items(db, invoice, body, user_id=user_id)
    _refresh_invoice_totals(invoice)
    _validate_internal_settlement(invoice)
    _validate_screenshot_source(db, invoice)
    if not linked_change:
        invoice_link.guard_fee_basis(db, invoice, receipt_fee_basis)
    if not linked_change and invoice.order_type != "presale" and invoice.total_amount < receipt_floor:
        raise ValueError("订单金额不能低于已登记回款及待处理金额")
    if order_only_delegate:
        intent = invoice_link.get_intent(db, invoice.id)
        if (invoice.order_type in invoice_link.ORDINARY_ORDER_TYPES and intent is not None and intent.status == "draft"
                and intent.amount is not None and intent.amount > invoice.total_amount):
            raise ValueError("订单总额不能低于已有回款草稿，请由原权限人员核对后编辑")
    else:
        invoice_link.save_draft(db, invoice, body.receipt_draft, user_id)
    if grade_changed:
        save_customer_grade(db, invoice.customer_id, invoice.customer_grade, user_id)
    db.flush()
    from app.invoice.order_sync_status import invalidate_changed_instruction
    invalidate_changed_instruction(db, invoice)
    return invoice


def validate_invoice(invoice: Invoice) -> list[dict]:
    issues: list[dict] = []
    if not invoice.customer_id:
        issues.append({"field": "customer_id", "message": "请选择客户"})
    if not invoice.items and invoice.order_type != "presale":
        issues.append({"field": "items", "message": "至少需要一条产品明细"})
    for idx, item in enumerate(invoice.items, start=1):
        prefix = f"items[{idx}]"
        if item.product_kind == "accessory":
            if item.item_type != "stock":
                issues.append({"field": f"{prefix}.item_type", "message": "配件只能选择 OKKI 库存产品"})
            if not item.product_id:
                issues.append({"field": f"{prefix}.product_id", "message": "配件缺少 OKKI product_id"})
            if not item.sku_id:
                issues.append({"field": f"{prefix}.sku_id", "message": "配件缺少 OKKI sku_id"})
            if not str(item.product_name or "").strip():
                issues.append({"field": f"{prefix}.product_name", "message": "配件 Name 必填"})
            if not str(item.product_display or "").strip():
                issues.append({"field": f"{prefix}.product_display", "message": "配件显示名称必填"})
            if not str(item.model or "").strip():
                issues.append({"field": f"{prefix}.model", "message": "配件 Model 必填"})
            if not str(item.color or "").strip():
                issues.append({"field": f"{prefix}.color", "message": "配件 Color 必填"})
        else:
            if item.item_type == "custom":
                if not item.product_display:
                    issues.append({"field": prefix, "message": "生产单产品需填写 Product 描述"})
            else:
                if not item.product_id or not item.product_name:
                    issues.append({"field": prefix, "message": "产品未匹配到唯一产品"})
                if not item.sku_id:
                    issues.append({"field": f"{prefix}.sku_id", "message": "缺少 sku_id，无法同步小满订单"})
            if not item.net_weight_grams:
                issues.append({"field": f"{prefix}.net_weight_grams", "message": "Net Weight Grams 必填"})
            if not item.color:
                issues.append({"field": f"{prefix}.color", "message": "Color 必填"})
            if not item.length:
                issues.append({"field": f"{prefix}.length", "message": "Length 必填"})
        if not item.quantity or item.quantity <= 0:
            issues.append({"field": f"{prefix}.quantity", "message": "Quantity 必须大于 0"})
        if item.price_per_piece is None or item.price_per_piece < 0:
            issues.append({"field": f"{prefix}.price_per_piece", "message": "Price/Piece 必填且不能小于 0"})
        gross = Decimal(item.price_per_piece or 0) * Decimal(item.quantity or 0)
        if gross + Decimal(item.discount_amount or 0) < 0:
            issues.append({"field": f"{prefix}.discount_amount", "message": "产品行折扣不能超过该行金额"})
    return issues


def mark_ready_if_valid(invoice: Invoice) -> list[dict]:
    if invoice.status in {"cancel_pending", "cancelled"}:
        raise ValueError("订单正在取消或已取消，不能重新同步")
    issues = validate_invoice(invoice)
    if not issues and invoice.sync_status not in {"synced", "sync_uncertain"}:
        invoice.status = "ready"
    return issues


def serialize_detail(invoice: Invoice, db: Session | None = None, user=None, *, include_receipt=True) -> dict:
    from app.invoice.linked_sync_service import edit_version
    if db is not None:
        item_group_service.load_groups(db, invoice)
    summary = summarize_items(invoice)
    material_state: dict[int, dict] = {}
    if db is not None:
        from app.semifinished.models import InventoryBalance, SemifinishedMaterial

        material_ids = {
            int(plan["material_id"])
            for item in invoice.items
            for plan in (item.semifinished_plan or [])
            if plan.get("material_id")
        }
        if material_ids:
            rows = (
                db.query(SemifinishedMaterial, InventoryBalance)
                .join(InventoryBalance, InventoryBalance.material_id == SemifinishedMaterial.id)
                .filter(SemifinishedMaterial.id.in_(material_ids))
                .all()
            )
            material_state = {
                material.id: {
                    "material_code": material.material_code,
                    "size": material.size,
                    "color_code": material.color_code,
                    "available_grams": Decimal(balance.on_hand_grams or 0) - Decimal(balance.reserved_grams or 0),
                }
                for material, balance in rows
            }
    from app.receipt.invoice_link import describe as describe_receipt
    from app.invoice.lifecycle_guard import presale_edit_blocked_reason
    from app.invoice.transition_editor import describe as describe_transition
    from app.invoice import order_sync_status
    return {
        **_invoice_list_row(invoice, len(invoice.items)),
        "sync_task": order_sync_status.for_invoices(db, [invoice], user).get(invoice.id),
        **describe_transition(db, invoice, user),
        "receipt_draft": describe_receipt(db, invoice) if include_receipt and db is not None and invoice.transaction_mode != 'local' else None,
        "presale_edit_blocked_reason": presale_edit_blocked_reason(db, invoice) if db is not None and invoice.transaction_mode != 'local' else None,
        "customer_grade": invoice.customer_grade,
        "contact_name": invoice.contact_name,
        "contact_phone": invoice.contact_phone,
        "contact_email": invoice.contact_email,
        "sales_user_id": invoice.sales_user_id,
        "merchandiser_id": invoice.merchandiser_id,
        "merchandiser_name": invoice.merchandiser_name,
        "delivery_address": invoice.delivery_address,
        "sales_user_name": invoice.sales_user_name,
        "sales_phone": invoice.sales_phone,
        "sales_email": invoice.sales_email,
        "shipping_fee": invoice.shipping_fee,
        "surcharge_name": invoice.surcharge_name,
        "surcharge_amount": invoice.surcharge_amount,
        "payment_term": invoice.payment_term,
        "product_amount": invoice.product_amount,
        **summary,
        "internal_payment_method": invoice.internal_payment_method,
        "alibaba_order_no": invoice.alibaba_order_no,
        "paypal_invoice_no": invoice.paypal_invoice_no,
        "alibaba_order_required": alibaba_order_required(invoice.internal_payment_method),
        "internal_discount": invoice.internal_discount,
        "packaging_quantity": invoice.packaging_quantity,
        "internal_accessory": invoice.internal_accessory,
        "internal_received": invoice.internal_received,
        "internal_balance": invoice.internal_balance,
        "internal_shipping_type": invoice.internal_shipping_type,
        "okki_new_deal": invoice.okki_new_deal,
        "okki_free_shipping": invoice.okki_free_shipping,
        "okki_first_return": invoice.okki_first_return,
        "inspection_requirement": invoice.inspection_requirement,
        "remark": invoice.remark,
        "source_type": invoice.source_type,
        "source_order_id": invoice.source_order_id,
        "source_order_no": invoice.source_order_no,
        "source_order_name": invoice.source_order_name,
        "source_image_sha256": invoice.source_image_sha256,
        "xiaoman_order_id": invoice.xiaoman_order_id,
        "xiaoman_order_no": invoice.xiaoman_order_no,
        "sync_error": invoice.sync_error,
        "synced_at": to_beijing_time(invoice.synced_at),
        "updated_at": to_beijing_time(invoice.updated_at),
        "edit_version": edit_version(invoice),
        "item_groups": item_group_service.serialize(invoice),
        "item_groups_version": item_group_service.version(invoice),
        "items": [_serialize_item(item, material_state) for item in invoice.items if not item.presale_archived],
        **(_presale_editor_fields(invoice, db, material_state)
           if invoice.order_type == "presale" and invoice.transaction_mode != "local" else {}),
    }


def serialize_order_detail(invoice, flags, db=None, user=None):
    data = serialize_detail(invoice, db, user, include_receipt=False)
    for key in ("receipt_draft", "internal_received", "internal_balance"):
        data.pop(key, None)
    return {**data, **flags}


def serialize_editor_detail(invoice, db, user):
    from app.invoice.detail_access import viewer_id
    from app.receipt.access import can_register_as_delegate, in_scope

    flags = delegate_flags(invoice, viewer_id(user), user)
    if flags["delegate_read_only"]:
        return serialize_order_detail(invoice, flags)
    if flags["delegate_portal_followup"]:
        return serialize_order_detail(invoice, flags, db, user)
    full_receipt_scope = in_scope(invoice, user)
    registration_only = not full_receipt_scope and can_register_as_delegate(db, invoice, user)
    return {**serialize_detail(invoice, db, user),
            "receipt_scope_blocked": not (full_receipt_scope or registration_only),
            "receipt_registration_only": registration_only}


def _presale_editor_fields(invoice, db, material_state):
    from app.invoice.presale_lines import current_items, editor_amounts, remaining_line, shipped_lines
    from app.invoice.presale_order_revision import config, sources

    revision = config(invoice)
    shipped = shipped_lines(db, invoice)
    group_keys = {group.id: group.key for group in invoice.item_groups}
    detail = {**editor_amounts(invoice), "presale_history": [
        {"id": item.id, "group_key": group_keys.get(item.group_id), "product_name": item.product_name,
         "product_display": item.product_display, "model": item.model, "color": item.color, "length": item.length,
         "net_weight_grams": item.net_weight_grams, "curl": item.curl, "price_per_piece": item.price_per_piece,
         "standard_price": item.standard_price,
         "quantity": shipped[item.id][0], "amount": shipped[item.id][1], "archived": bool(item.presale_archived)}
        for item in invoice.items if item.id in shipped
    ]}
    if revision:
        return {**detail, "presale_edit_mode": "whole_order", "presale_price_credit": revision["approved_credit"],
                "items": [{**_serialize_item(item, material_state),
                           "presale_source_item_ids": sources(invoice, item.id)} for item in current_items(invoice)]}

    pending = []
    for item in current_items(invoice):
        row = _serialize_item(item, material_state)
        if item.id in shipped:
            row.update(remaining_line(item, *shipped[item.id]))
        if row["quantity"]:
            pending.append(row)
    return {**detail, "presale_pending_items": pending}


def _custom_line_complete(payload) -> bool:
    return all(str(v or "").strip() for v in (
        payload.product_display, payload.color, payload.length, payload.net_weight_grams,
    ))


def invoice_no_exists(db: Session, invoice_no: str, exclude_id: int | None = None) -> bool:
    query = db.query(Invoice.id).filter(Invoice.invoice_no == invoice_no)
    if exclude_id is not None:
        query = query.filter(Invoice.id != exclude_id)
    return query.first() is not None


def suggest_invoice_no(db: Session, user_id: int | None, order_type: str) -> str:
    """默认发票号（2026-07-14 亮哥定版）：
    库存单 `{用户名}-KC-{MM}{NN}`，NN=该用户本月第几张库存单；
    生产单 `SC-{MM}{NN}`，NN=全公司本月第几张生产单（号不含用户名，全局计数）。

    序号按「当月同前缀号面最大序号 +1」推算，不按 order_type 行数计数——
    旧 INV 格式存量单不进新序列，号面与序号永远自洽。号内无年份，跨年同月
    同序会撞全库唯一约束——默认号只是建议值，生成后逐一顺延到不冲突为止。
    NN 用两位零填充，超 99 自然进三位。
    """
    now = beijing_now()
    month = f"{now.month:02d}"
    if order_type == "production":
        prefix = f"SC-{month}"
    else:
        user = db.get(ArkUser, user_id) if user_id else None
        username = (user.username or "").strip() if user else ""
        if not username:
            return _next_invoice_no(db)  # 定位不到用户名（理论不可达）退回旧 INV 规则
        prefix = f"{username}-KC-{month}"
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    # created_at 自 108 起直接存北京时间，本月边界按北京时间自然月比较。
    month_start = datetime(now.year, now.month, 1)
    existing = db.execute(
        select(Invoice.invoice_no)
        .where(Invoice.invoice_no.like(f"{escaped}%", escape="\\"))
        .where(Invoice.created_at >= month_start)
        .where(Invoice.status != "deleted")
    ).scalars().all()
    seq = 0
    for no in existing:
        suffix = str(no)[len(prefix):]
        if suffix.isdigit():
            seq = max(seq, int(suffix))
    seq += 1
    while invoice_no_exists(db, f"{prefix}{seq:02d}"):
        seq += 1
    return f"{prefix}{seq:02d}"


def previous_invoice_no(db: Session, sales_user_id: int | None, order_type: str, exclude_id: int | None = None) -> str | None:
    """下单页红色提醒：同业务员、同类型的上一张订单号（按 id 倒序）。"""
    if not sales_user_id:
        return None
    query = db.query(Invoice.invoice_no).filter(
        Invoice.sales_user_id == sales_user_id,
        Invoice.order_type == order_type,
        Invoice.status != "deleted",
    )
    if exclude_id is not None:
        query = query.filter(Invoice.id != exclude_id)
    row = query.order_by(Invoice.id.desc()).first()
    return row[0] if row else None


def _next_invoice_no(db: Session) -> str:
    today = beijing_today().strftime("%Y%m%d")
    prefix = f"INV{today}"
    latest = db.execute(
        select(Invoice.invoice_no)
        .where(Invoice.invoice_no.like(f"{prefix}-%"))
        .where(Invoice.status != "deleted")  # Released ~DEL~ numbers never parse as a sequence.
        # length first so INV...-1000 sorts after INV...-999
        .order_by(func.length(Invoice.invoice_no).desc(), Invoice.invoice_no.desc())
        .limit(1)
    ).scalar()
    next_seq = 1
    if latest:
        try:
            next_seq = int(str(latest).rsplit("-", 1)[-1]) + 1
        except ValueError:
            next_seq = 1
    return f"{prefix}-{next_seq:03d}"


def _replace_items(db: Session, invoice: Invoice, body, user_id: int | None = None) -> None:
    from app.invoice import item_group_service, presale_lines
    from app.invoice import presale_order_revision as revisions

    previous_items = {item.id: item for item in invoice.items if item.id}
    rolling = body.order_type == "presale"
    if not rolling:
        for index, payload in enumerate(body.items, start=1):
            if payload.id is not None and payload.id not in previous_items:
                raise ValueError(f"第 {index} 行明细已变化或不存在，请刷新订单后重新编辑；本次未保存")
    revision_context = revisions.edit_context(db, invoice, body) if rolling else None
    archived_ids = {item.id for item in invoice.items if item.presale_archived}
    presale_carried = presale_lines.prepare_replace(db, invoice) if rolling else {}
    payloads = (list(presale_lines.pending_payloads(
        body.items, previous_items, archived_ids, getattr(body, "expected_presale_shipped", None) or {},
    )) if rolling and revision_context is None else body.items)
    if body.order_type != "production" and any(item.item_type == "custom" for item in payloads):
        raise ValueError("库存单不能包含定制产品，请改为生产单或选择已有产品")
    group_for = item_group_service.prepare_replace(db, invoice, body)
    stock_pairs = {
        (int(item.product_id), int(item.sku_id))
        for item in payloads
        if (
            item.product_kind == "hair"
            and item.item_type == "stock"
            and item.product_id is not None
            and item.sku_id is not None
        )
    }
    invalid_pairs = stock_pairs - product_service.valid_okki_product_skus(db, stock_pairs)
    if invalid_pairs:
        raise ValueError("产品与 SKU 不匹配或已停用，请重新选择产品")

    # re-saving an invoice must not inflate use_count of already-referenced products
    prior_custom_ids = {item.custom_product_id for item in invoice.items if item.custom_product_id}
    has_custom = any(
        p.item_type == "custom" and _custom_line_complete(p) for p in payloads
    )
    okki_rows = product_service.load_okki_rows(db, limit=None) if has_custom else None
    # 已推 OKKI 的行（有 unique_id）：回传 id 的行传承 unique_id（编辑语义按行更新）；
    # 未回传的即被删除，进待删快照，下次推单发 remove:1（否则 OKKI 侧留幽灵明细）
    revision_pairs=[]
    if rolling:
        presale_lines.set_current_fees(db, invoice, body)
    prior_synced = {item.id: item for item in invoice.items if item.xiaoman_unique_id
        and not (rolling and item.presale_archived and item.presale_shipped_quantity)}
    echoed_ids = {p.id for p in payloads if p.id}
    _append_removed_lines(invoice, [
        {
            "unique_id": item.xiaoman_unique_id,
            "product_kind": item.product_kind,
            "item_type": item.item_type,
            "product_id": item.product_id,
            "sku_id": item.sku_id,
            "custom_product_id": item.custom_product_id,
        }
        for item_id, item in prior_synced.items() if item_id not in echoed_ids or (rolling and item.presale_archived)
    ])
    if rolling:
        for item in list(invoice.items):
            if not item.presale_archived and item.id not in echoed_ids:
                invoice.items.remove(item)
    else:
        # Retain saved row identity: old editors must never turn an update into
        # a delete/add pair and silently lose the remote unique_id.
        for item in list(invoice.items):
            if item.id not in echoed_ids:
                invoice.items.remove(item)
    carried_ids: set[int] = set()
    seen_payload_ids: set[int] = set()
    for idx, payload in enumerate(payloads, start=1):
        # 同一 id 只允许第一行传承——复制行带旧 id 时若两行共享 unique_id，
        # OKKI 编辑推单会把两行更新到同一条明细上（金额错且无声）
        carried = (presale_carried if rolling else prior_synced).get(payload.id) if payload.id and payload.id not in carried_ids else None
        if carried:
            carried_ids.add(payload.id)
        first_echo = bool(payload.id and payload.id not in seen_payload_ids)
        if first_echo:
            seen_payload_ids.add(payload.id)
        previous = previous_items.get(payload.id) if first_echo else None
        group = group_for(payload)
        values = dict(
            xiaoman_unique_id=carried.xiaoman_unique_id if carried else None,
            custom_product_id=None,
            group_id=group.id if group else None,
            sort_order=idx,
            product_kind=payload.product_kind,
            item_type=payload.item_type,
            product_id=payload.product_id,
            sku_id=payload.sku_id,
            product_name=payload.product_name,
            product_display=payload.product_display,
            net_weight_grams=payload.net_weight_grams,
            curl=payload.curl,
            model=payload.model,
            color=payload.color,
            length=payload.length,
            quantity=payload.quantity,
            price_per_piece=payload.price_per_piece,
            discount_amount=payload.discount_amount,
            semifinished_enabled=1 if payload.semifinished_enabled else 0,
            semifinished_plan=(
                [row.model_dump(mode="json") for row in payload.semifinished_plan]
                if payload.semifinished_enabled else None
            ),
        )
        item = previous if previous is not None and not rolling else InvoiceItem()
        for field, value in values.items():
            setattr(item, field, value)
        if previous is not None:
            item.created_at = previous.created_at
        if payload.item_type == "custom" and _custom_line_complete(payload):
            resolved = product_service.ensure_custom_product(
                db,
                product_display=payload.product_display,
                model=payload.model,
                color=payload.color,
                size=payload.length,
                unit=payload.net_weight_grams,
                user_id=user_id,
                okki_rows=okki_rows,
                skip_bump_ids=prior_custom_ids,
            )
            item.custom_product_id = resolved["custom_product_id"]
            item.product_id = resolved["product_id"]
            item.sku_id = resolved["sku_id"]
            item.product_name = resolved["product_name"] or item.product_name
            # Only flip to a stock line when the OKKI product also has a sku:
            # a stock line without sku_id fails sync validation forever, while
            # a custom line falls back to the generic product at push time.
            if resolved["source"] == "okki" and resolved["sku_id"]:
                item.item_type = "stock"

        # Pricing snapshot is authoritative on the server: the client shows the
        # same numbers, but totals must not trust client-side arithmetic.
        if item.product_kind == "accessory" and item.product_id and item.sku_id:
            pricing = accessory_price_service.resolve_configured_price(
                db,
                customer_id=body.customer_id,
                product_id=int(item.product_id),
                sku_id=int(item.sku_id),
                currency=body.currency or "USD",
            )
        elif item.product_kind == "accessory":
            pricing = {
                "standard_price": None,
                "customer_price": None,
                "currency": body.currency or "USD",
            }
        else:
            pricing = price_service.resolve_price(
                db,
                customer_id=body.customer_id,
                product_display=item.product_display,
                length=item.length,
                unit=item.net_weight_grams,
                color=item.color,
            )
        same_currency = (
            pricing["standard_price"] is None
            or str(pricing["currency"] or "").upper() == str(body.currency or "USD").upper()
        )
        item.standard_price = pricing["standard_price"] if same_currency else None
        item.customer_price = pricing["customer_price"] if same_currency else None
        if item.product_kind == "accessory" and item.standard_price is not None:
            item.product_name = pricing["accessory_name"]
            item.product_display = pricing["accessory_name"]
            item.model = pricing["accessory_model"]
            item.color = pricing["accessory_color"]
        if item.product_kind == "hair" and item.price_per_piece is None:
            item.price_per_piece = item.customer_price
        if item.customer_price is None:
            item.price_source = "missing_std"
        elif item.price_per_piece == item.customer_price:
            item.price_source = "customer_rule"
        else:
            item.price_source = "manual"
        gross_amount = _money((item.price_per_piece or Decimal("0")) * Decimal(item.quantity))
        item.discount_amount = _money(Decimal(item.discount_amount or 0))
        if gross_amount + item.discount_amount < 0:
            raise ValueError(f"items[{idx}].discount_amount: 产品行折扣不能超过该行金额")
        item.total_price = _money(gross_amount + item.discount_amount)
        if rolling and carried:
            presale_lines.apply_current(carried, item)
            revision_pairs.append((carried,payload.id))
        else:
            if rolling or previous is None:
                invoice.items.append(item)
            revision_pairs.append((item,payload.id))
    if rolling:
        revisions.finish_edit(db,invoice,revision_context,revision_pairs,user_id)
    else:
        invoice.items.sort(key=lambda item: item.sort_order)


def _append_removed_lines(invoice: Invoice, removed: list[dict]) -> None:
    """Accumulate pushed-then-deleted line snapshots; dedup by unique_id.

    Cleared by xiaoman_service on a successful push. Kept raw (no generic-product
    resolution) — push time owns OKKI identity semantics.
    """
    if not removed:
        return
    try:
        existing = json.loads(invoice.xiaoman_removed_lines or "[]")
    except ValueError:
        existing = []
    seen = {entry.get("unique_id") for entry in existing}
    existing.extend(entry for entry in removed if entry.get("unique_id") not in seen)
    invoice.xiaoman_removed_lines = json.dumps(existing, ensure_ascii=False) if existing else None


def summarize_items(invoice: Invoice) -> dict[str, Decimal]:
    summary = {
        "hair_amount": Decimal("0"),
        "hair_discount": Decimal("0"),
        "accessory_amount": Decimal("0"),
        "accessory_discount": Decimal("0"),
    }
    for item in invoice.items:
        if getattr(item, "presale_archived", 0):
            continue
        prefix = "accessory" if item.product_kind == "accessory" else "hair"
        gross = _money(Decimal(item.price_per_piece or 0) * Decimal(item.quantity or 0))
        discount = _money(Decimal(item.discount_amount or 0))
        summary[f"{prefix}_amount"] += gross
        summary[f"{prefix}_discount"] += discount
    return {key: _money(value) for key, value in summary.items()}


def _refresh_invoice_totals(invoice: Invoice) -> None:
    summary = summarize_items(invoice)
    invoice.internal_discount = summary["hair_discount"]
    invoice.product_amount = _money(sum(summary.values(), Decimal("0")))
    if invoice.order_type == "presale":
        from app.invoice.presale_lines import remote_amount, remote_items
        invoice.product_amount = _money(sum((remote_amount(item) for item in remote_items(invoice)), Decimal(0)))
        invoice.internal_received = invoice.internal_balance = None
    invoice.total_amount = _money(
        invoice.product_amount
        + Decimal(invoice.internal_accessory or 0)
        + Decimal(invoice.shipping_fee or 0)
        + Decimal(invoice.surcharge_amount or 0)
    )
    if invoice.total_amount < 0:
        raise ValueError("折扣金额不能超过订单中可抵扣的金额")
    if invoice.internal_received is None:
        invoice.internal_balance = None
    else:
        balance = _money(invoice.total_amount - Decimal(invoice.internal_received))
        if balance < 0:
            raise ValueError("预付款不能超过发票总金额")
        invoice.internal_balance = balance
    if invoice.sync_status != "synced":
        invoice.status = "ready" if invoice.items and not validate_invoice(invoice) else "draft"


def _validate_internal_settlement(invoice: Invoice) -> None:
    prepayment = invoice.internal_received
    balance = invoice.internal_balance
    if prepayment is None and balance is None:
        return
    if prepayment is None or balance is None:
        raise ValueError("尾款必须由预付款和发票总金额自动计算")
    if _money(Decimal(prepayment) + Decimal(balance)) != _money(Decimal(invoice.total_amount or 0)):
        raise ValueError("预付款与尾款之和必须等于总金额")


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _invoice_list_row(invoice: Invoice, item_count: int, creator_name: str | None = None) -> dict:
    return {
        "id": invoice.id,
        "invoice_no": invoice.invoice_no,
        "order_type": invoice.order_type,
        "express_channel": invoice.express_channel,
        "transaction_mode": invoice.transaction_mode,
        "commerce_status": invoice.commerce_status,
        "local_deposit_amount": float(invoice.local_deposit_amount or 0),
        "local_deposit_charge": float(invoice.local_deposit_charge or 0),
        "commerce_version": invoice.commerce_version,
        "local_customer_id": invoice.local_customer_id,
        "local_rate_to_usd": str(invoice.local_rate_to_usd) if invoice.local_rate_to_usd is not None else None,
        "local_commercial": invoice.local_commercial,
        "created_by_name": creator_name,
        "customer_id": invoice.customer_id,
        "customer_name": invoice.customer_name,
        "invoice_date": invoice.invoice_date,
        "currency": invoice.currency,
        "status": invoice.status,
        "sync_status": invoice.sync_status,
        "xiaoman_order_id": invoice.xiaoman_order_id,
        "source_type": invoice.source_type,
        "source_order_id": invoice.source_order_id,
        "source_order_no": invoice.source_order_no,
        "total_amount": invoice.total_amount,
        "order_amount": _money(Decimal(invoice.total_amount or 0) - Decimal(invoice.surcharge_amount or 0)),
        "item_count": int(item_count or 0),
        "created_at": to_beijing_time(invoice.created_at),
    }


def _validate_screenshot_source(
    db: Session,
    invoice: Invoice,
    *,
    preview_token: str | None = None,
    actor_user_id: int | None = None,
    require_preview_token: bool = False,
    request_payload=None,
) -> None:
    source_type = str(invoice.source_type or "manual").strip()
    source_values = (
        invoice.source_order_id, invoice.source_order_no,
        invoice.source_order_name, invoice.source_image_sha256,
    )
    if source_type == "portal":
        from uuid import UUID
        try:
            if str(UUID(invoice.source_order_id)) != invoice.source_order_id:
                raise ValueError("noncanonical")
        except (ValueError, TypeError, AttributeError):
            raise ValueError("门户来源发票缺少有效订单请求标识") from None
        if not invoice.source_order_name or invoice.source_order_no or invoice.source_image_sha256 or preview_token:
            raise ValueError("门户来源字段无效或混入其他入口凭证")
        return
    if source_type == "external_api":
        if not invoice.source_order_id:
            raise ValueError("外部 API 来源发票缺少接入请求 ID")
        if invoice.source_order_no or invoice.source_image_sha256 or preview_token:
            raise ValueError("外部 API 来源发票不能携带 OKKI 截图来源字段")
        return
    if source_type == "manual":
        if any(value for value in source_values):
            raise ValueError("手工发票不能携带 OKKI 截图来源信息")
        return
    if source_type != "okki_screenshot":
        raise ValueError("不支持的发票来源")
    preview_claims = None
    if require_preview_token:
        if not preview_token or actor_user_id is None:
            raise ValueError("截图预览凭证缺失，请重新识别")
        preview_claims = verify_preview_token(
            preview_token,
            actor_user_id=actor_user_id,
            invoice=invoice,
            request_payload=request_payload,
        )
    image_hash = str(invoice.source_image_sha256 or "")
    if re.fullmatch(r"[0-9a-f]{64}", image_hash) is None:
        raise ValueError("OKKI 截图来源缺少有效的图片指纹")

    duplicate_hash_query = db.query(Invoice.id).filter(
        Invoice.source_type == "okki_screenshot",
        Invoice.source_image_sha256 == image_hash,
    )
    if invoice.id is not None:
        duplicate_hash_query = duplicate_hash_query.filter(Invoice.id != invoice.id)
    with db.no_autoflush:
        duplicate_hash = duplicate_hash_query.first()
    if duplicate_hash:
        raise ValueError("这张 OKKI 截图已经创建过发票，请勿重复导入")

    if not invoice.source_order_id:
        return
    duplicate_order_query = db.query(Invoice.id).filter(
        Invoice.source_type == "okki_screenshot",
        Invoice.source_order_id == str(invoice.source_order_id),
    )
    if invoice.id is not None:
        duplicate_order_query = duplicate_order_query.filter(Invoice.id != invoice.id)
    with db.no_autoflush:
        duplicate_order = duplicate_order_query.first()
    if duplicate_order:
        raise ValueError(f"OKKI 订单 {invoice.source_order_no or invoice.source_order_id} 已导入，请勿重复创建")

    if is_external_source_key(invoice.source_order_id):
        expected_key = external_source_key(invoice.customer_id, invoice.source_order_name)
        if not expected_key or invoice.source_order_id != expected_key:
            raise ValueError("外部 OKKI 截图订单幂等标识无效，请重新识别截图")
        return

    schema = product_service._schema()
    order_columns = product_service._table_columns(db, "okki_orders")
    name_expr = "name" if "name" in order_columns else "NULL"
    row = db.execute(text(f"""
        SELECT order_id, order_no, {name_expr} AS name,
               company_id, amount_usd, account_date, user_id
        FROM `{schema}`.okki_orders
        WHERE order_id = :order_id
        LIMIT 1
    """), {"order_id": str(invoice.source_order_id)}).mappings().first()
    if row is None:
        raise ValueError("匹配到的 OKKI 来源订单已不存在，请重新识别截图")
    if str(row["company_id"] or "") != str(invoice.customer_id or ""):
        raise ValueError("OKKI 来源订单与所选客户不一致")
    if str(row["account_date"] or "") != invoice.invoice_date.isoformat():
        raise ValueError("OKKI 来源订单日期与发票日期不一致")
    # 截图中附加费汇总不可信，单项费用可能不全或归属不清。
    # 来源订单已按截图订单总额匹配；创建时仍校验客户、日期和业务员，
    # 但不因本地费用预填与 amount_usd 的差异阻断创建。
    if (
        preview_claims is not None
        and str(invoice.currency or "").upper() == "USD"
        and row["amount_usd"] is not None
        and _money(Decimal(row["amount_usd"]))
        != _money(preview_claims["recognized_order_amount"])
    ):
        raise ValueError("OKKI 来源订单金额已与截图识别结果不一致，请重新识别")

    binding = db.query(ArkUserExternalBinding.external_account_id).filter(
        ArkUserExternalBinding.ark_user_id == invoice.sales_user_id,
        ArkUserExternalBinding.provider == "okki",
        ArkUserExternalBinding.binding_status == "active",
        ArkUserExternalBinding.deleted_at.is_(None),
    ).order_by(
        ArkUserExternalBinding.is_primary.desc(), ArkUserExternalBinding.id,
    ).first() if invoice.sales_user_id else None
    bound_okki_user = binding[0] if binding else None
    if row["user_id"]:
        if bound_okki_user is None:
            raise ValueError("订单归属业务员未绑定 OKKI 账号，无法核对来源订单")
        if str(row["user_id"]) != str(bound_okki_user):
            raise ValueError("OKKI 来源订单的业务员与订单归属业务员不一致")
    invoice.source_order_no = str(row["order_no"] or "") or None
    invoice.source_order_name = str(row["name"] or invoice.source_order_name or "") or None


def _serialize_item(item: InvoiceItem, material_state: dict[int, dict] | None = None) -> dict:
    plans = []
    for plan in item.semifinished_plan or []:
        material_id = int(plan["material_id"])
        plans.append({**plan, **((material_state or {}).get(material_id) or {})})
    group = getattr(item, "group", None)
    invoice = getattr(item, "invoice", None)
    group_key = group.key if group else next(
        (row.key for row in invoice.item_groups if row.id == item.group_id), None,
    ) if invoice else None
    return {
        "id": item.id,
        "sort_order": item.sort_order,
        "group_key": group_key,
        "created_at": to_beijing_time(item.created_at),
        "product_kind": item.product_kind,
        "item_type": item.item_type,
        "product_id": item.product_id,
        "sku_id": item.sku_id,
        "custom_product_id": item.custom_product_id,
        "local_sku_id": item.local_sku_id,
        "commercial_kind": item.commercial_kind,
        "stock_reserved_quantity": item.stock_reserved_quantity,
        "stock_shipped_quantity": item.stock_shipped_quantity,
        "product_name": item.product_name,
        "product_display": item.product_display,
        "net_weight_grams": item.net_weight_grams,
        "curl": item.curl,
        "model": item.model,
        "color": item.color,
        "length": item.length,
        "quantity": item.quantity,
        "standard_price": item.standard_price,
        "customer_price": item.customer_price,
        "price_per_piece": item.price_per_piece,
        "discount_amount": item.discount_amount,
        "price_source": item.price_source,
        "total_price": item.total_price,
        "semifinished_enabled": bool(item.semifinished_enabled),
        "semifinished_plan": plans,
    }
