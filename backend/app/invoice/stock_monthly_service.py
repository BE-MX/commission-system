"""库存单月度统计：按业务员、团队汇总当月库存单，并列出和小满对不上的单。

口径（docs/requirements/2026-12-01-stock-monthly-stats/design.md）：
- 下单日期（invoice_date）落在该月、订单类型 stock；
- 已同步小满，或本地交易模式已确认；排除删除、取消中、已取消；
- 头发 = 非配件明细行小计之和，配件 = 配件明细行小计之和，预售归档行不算；
- 运费、手续费直接取订单字段；金额只汇总 USD，非 USD 只计张数。
月报以方舟为准；小满镜像只用于核对清单，读不到时月报照常返回。
"""

import json
import logging
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, bindparam, case, func, or_, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.models import ArkUser, ArkUserExternalBinding
from app.invoice import product_service
from app.invoice.models import Invoice, InvoiceDelegateGrant, InvoiceItem
from app.invoice.settlement_models import Receivable
from app.invoice.service import _money, _visible_invoice_query

logger = logging.getLogger(__name__)

OKKI_FIELD_ORDER_TYPE = "691123983470"  # 小满订单类型：规格品/定制品（同 xiaoman_service.FIELD_ORDER_TYPE）
OKKI_STOCK_TYPE = "规格品"
# 小满有效订单：已结束，或已终止但已结清；个人单不算（同 dingtalk.gmv_daily_service.VALID_ORDER_SQL 的状态部分）
OKKI_STATUS_ENDED = "13972831656"
OKKI_STATUS_TERMINATED = "13972831654"
UNGROUPED_KEY = "none"
_AMOUNT_KEYS = ("hair", "freight", "accessory", "fee")
_ZERO = Decimal("0.00")
_EXCLUDED_REASONS = {"cancelled": "方舟已取消", "cancel_pending": "方舟取消中"}


def month_range(month: str) -> tuple[date, date]:
    """'2026-11' → (2026-11-01, 2026-11-30)；格式不对抛 ValueError。"""
    year_text, _, month_text = month.partition("-")
    if len(year_text) != 4 or len(month_text) != 2:
        raise ValueError("月份格式应为 YYYY-MM")
    year, mon = int(year_text), int(month_text)
    first = date(year, mon, 1)
    nxt = date(year + (mon == 12), mon % 12 + 1, 1)
    return first, date.fromordinal(nxt.toordinal() - 1)


def _included(query, first: date, last: date):
    return query.filter(
        Invoice.order_type == "stock",
        Invoice.invoice_date.between(first, last),
        Invoice.status.notin_(("deleted", "cancel_pending", "cancelled")),
        or_(
            Invoice.sync_status == "synced",
            and_(Invoice.transaction_mode == "local", Invoice.commerce_status.in_(("confirmed", "closed"))),
        ),
    )


def _empty_totals() -> dict:
    return {"order_count": 0, **{key: _ZERO for key in _AMOUNT_KEYS}, "non_usd_count": 0, "screenshot_import_count": 0}


def _add(target: dict, source: dict) -> None:
    for key in ("order_count", "non_usd_count", "screenshot_import_count"):
        target[key] += source.get(key, 0)
    for key in _AMOUNT_KEYS:
        target[key] = _money(target[key] + source.get(key, _ZERO))


def build_report(db: Session, *, month: str, user: dict, viewer_user_id: int | None) -> dict:
    """viewer_user_id 为 None 表示全量范围（invoice:read_all / super_admin）。"""
    first, last = month_range(month)
    scope = _visible_invoice_query(db, viewer_user_id=viewer_user_id, user=user, include_all_delegated=True)
    rows = _included(scope, first, last).with_entities(
        Invoice.id, Invoice.invoice_no, Invoice.invoice_date, Invoice.customer_name, Invoice.sales_user_id,
        Invoice.shipping_fee, Invoice.surcharge_amount, Invoice.total_amount, Invoice.currency,
        Invoice.xiaoman_order_id, Invoice.source_type,
    ).order_by(Invoice.invoice_date, Invoice.id).all()

    usd_rows = [row for row in rows if (row.currency or "").upper() == "USD"]
    line_sums = _line_sums(db, [row.id for row in usd_rows])
    totals_by_user: dict[int | None, dict] = defaultdict(_empty_totals)
    orders_by_user: dict[int | None, list[dict]] = defaultdict(list)
    for row in rows:
        totals = totals_by_user[row.sales_user_id]
        if (row.currency or "").upper() != "USD":
            totals["non_usd_count"] += 1
            continue
        hair, accessory = line_sums.get(row.id, (_ZERO, _ZERO))
        order = {
            "invoice_id": row.id, "invoice_no": row.invoice_no, "invoice_date": row.invoice_date,
            "customer_name": row.customer_name, "hair": hair, "accessory": accessory,
            "freight": _money(Decimal(row.shipping_fee or 0)), "fee": _money(Decimal(row.surcharge_amount or 0)),
        }
        orders_by_user[row.sales_user_id].append(order)
        _add(totals, {"order_count": 1, "screenshot_import_count": int(row.source_type == "okki_screenshot"),
                      **{key: order[key] for key in _AMOUNT_KEYS}})

    order_user_ids = {uid for uid in totals_by_user if uid is not None}
    members = _member_users(db, viewer_user_id, order_user_ids)
    member_ids = {member.id for member in members}
    teams: dict[str, dict] = {}

    def _team(key: str, name: str) -> dict:
        return teams.setdefault(key, {"key": key, "name": name, "members": [], "totals": _empty_totals()})

    def _append(team: dict, user_id, name: str, username: str) -> None:
        totals = totals_by_user.get(user_id) or _empty_totals()
        team["members"].append({"user_id": user_id, "name": name, "username": username,
                                "orders": orders_by_user.get(user_id, []), **totals})
        _add(team["totals"], totals)

    for member in members:
        key = UNGROUPED_KEY if member.okki_department_id is None else str(member.okki_department_id)
        _append(_team(key, member.okki_department_name or ("未分组" if key == UNGROUPED_KEY else key)),
                member.id, member.real_name, member.username)
    # 订单没有业务员，或业务员账号已不存在：归入未分组，不丢数
    for user_id in sorted((uid for uid in totals_by_user if uid not in member_ids), key=lambda v: (v is not None, v or 0)):
        _append(_team(UNGROUPED_KEY, "未分组"), user_id,
                "未指定业务员" if user_id is None else f"账号已不存在（#{user_id}）", "")

    for team in teams.values():
        team["members"].sort(key=lambda m: (-m["hair"], -m["order_count"], m["name"] or ""))
    ordered = sorted(teams.values(), key=lambda t: (t["key"] == UNGROUPED_KEY, -t["totals"]["hair"], t["name"]))
    grand = _empty_totals()
    for team in ordered:
        _add(grand, team["totals"])

    reconcile_ids = member_ids | _own_scope_ids(db, viewer_user_id)
    return {
        "month": month,
        "teams": ordered,
        "totals": grand,
        "non_usd_count": grand["non_usd_count"],
        "screenshot_import_count": grand["screenshot_import_count"],
        "reconciliation": _reconcile(db, first, last, usd_rows, reconcile_ids, full_scope=viewer_user_id is None,
                                     visible_invoices=lambda ids: {
                                         invoice_id for (invoice_id,) in scope.filter(Invoice.id.in_(ids)).with_entities(Invoice.id)}),
    }


def _line_sums(db: Session, invoice_ids: list[int]) -> dict[int, tuple[Decimal, Decimal]]:
    if not invoice_ids:
        return {}
    is_accessory = InvoiceItem.product_kind == "accessory"
    sums: dict[int, tuple[Decimal, Decimal]] = {}
    for start in range(0, len(invoice_ids), 1000):
        chunk = invoice_ids[start:start + 1000]
        for invoice_id, hair, accessory in db.query(
            InvoiceItem.invoice_id,
            func.coalesce(func.sum(case((is_accessory, 0), else_=InvoiceItem.total_price)), 0),
            func.coalesce(func.sum(case((is_accessory, InvoiceItem.total_price), else_=0)), 0),
        ).filter(InvoiceItem.invoice_id.in_(chunk), InvoiceItem.presale_archived == 0).group_by(InvoiceItem.invoice_id):
            sums[invoice_id] = (_money(Decimal(hair)), _money(Decimal(accessory)))
    return sums


def _live_user():
    return and_(ArkUser.is_active.is_(True), ArkUser.deleted_at.is_(None))


def _granted_ids(db: Session, viewer_user_id: int):
    return db.query(InvoiceDelegateGrant.sales_user_id).filter(InvoiceDelegateGrant.delegate_user_id == viewer_user_id)


def _member_users(db: Session, viewer_user_id: int | None, order_user_ids: set[int]) -> list:
    """月报要列的人：有单的业务员一律列；无单的只列在职、未删除、做过订单的业务员（全量）或本人与授权人。"""
    if viewer_user_id is None:
        has_orders = db.query(Invoice.sales_user_id).filter(
            Invoice.sales_user_id.isnot(None), Invoice.status != "deleted").distinct()
        idle = and_(_live_user(), ArkUser.okki_department_id.isnot(None), ArkUser.id.in_(has_orders))
    else:
        own = and_(ArkUser.id == viewer_user_id, ArkUser.okki_department_id.isnot(None))
        idle = and_(_live_user(), or_(own, ArkUser.id.in_(_granted_ids(db, viewer_user_id))))
    condition = or_(idle, ArkUser.id.in_(order_user_ids)) if order_user_ids else idle
    return db.query(ArkUser).filter(condition).order_by(ArkUser.id).all()


def _own_scope_ids(db: Session, viewer_user_id: int | None) -> set[int]:
    """核对清单的可见业务员：本人（不论有无部门）与有效授权人。全量范围不需要。"""
    if viewer_user_id is None:
        return set()
    granted = {uid for (uid,) in db.query(ArkUser.id).filter(_live_user(), ArkUser.id.in_(_granted_ids(db, viewer_user_id)))}
    return granted | {viewer_user_id}


def _okki_rows(db: Session, sql: str, params: dict, expanding: str | None = None) -> list:
    statement = text(sql)
    if expanding:
        statement = statement.bindparams(bindparam(expanding, expanding=True))
    return db.execute(statement, params).all()


def _order_type(raw) -> str | None:
    if not raw:
        return None
    try:
        fields = raw if isinstance(raw, dict) else json.loads(raw)
    except (TypeError, ValueError):
        return None
    value = fields.get(OKKI_FIELD_ORDER_TYPE) if isinstance(fields, dict) else None
    return (str(value).strip() or None) if value is not None else None


def _okki_valid(row) -> bool:
    status = str(row.status or "").strip()
    settled_terminated = status == OKKI_STATUS_TERMINATED and (row.status_name or "") == "已结清"
    personal = "个人" in str(row.trail or "")
    return (status == OKKI_STATUS_ENDED or settled_terminated) and not personal


def _excluded_reason(invoice, first: date, last: date) -> str:
    if invoice.status in _EXCLUDED_REASONS:
        return _EXCLUDED_REASONS[invoice.status]
    if invoice.order_type != "stock":
        return "方舟不是库存单"
    if not (first <= invoice.invoice_date <= last):
        return f"方舟下单日期 {invoice.invoice_date}"
    if (invoice.currency or "").upper() != "USD":
        return "方舟为非 USD 订单"
    if invoice.sync_status != "synced":
        return {"sync_failed": "方舟推送失败", "sync_uncertain": "方舟推送结果待确认"}.get(invoice.sync_status, "方舟改动后未重新推送")
    return "不在当前查看范围"


def _reconcile(db: Session, first: date, last: date, usd_rows: list, visible_ids: set[int], *, full_scope: bool,
               visible_invoices) -> dict:
    schema = product_service._schema()
    columns = "order_id, order_no, name, company_id, account_date, user_id, amount_usd, custom_fields, status, status_name, trail"
    try:
        month_rows = _okki_rows(
            db, f"SELECT {columns} FROM `{schema}`.okki_orders WHERE account_date BETWEEN :first AND :last",
            {"first": first.isoformat(), "last": last.isoformat()},
        )
        linked_ids = [str(row.xiaoman_order_id) for row in usd_rows if row.xiaoman_order_id]
        linked_rows = []
        for start in range(0, len(linked_ids), 1000):
            linked_rows += _okki_rows(
                db, f"SELECT {columns} FROM `{schema}`.okki_orders WHERE order_id IN :ids",
                {"ids": linked_ids[start:start + 1000]}, expanding="ids",
            )
    except SQLAlchemyError as exc:
        logger.warning("Stock monthly reconciliation unavailable: %s", exc)
        print(f"[invoice] stock monthly reconciliation unavailable: {exc}", flush=True)
        db.rollback()
        return {"available": False, "missing": [], "amount_mismatch": [], "type_mismatch": [], "amount_gap": _ZERO}

    names = dict(db.query(ArkUser.id, ArkUser.real_name).all())
    okki_by_id = {str(row.order_id): row for row in linked_rows}
    included_by_okki = {str(row.xiaoman_order_id): row for row in usd_rows if row.xiaoman_order_id}
    # 小满业务员 → 方舟用户：先看有效绑定，绑定缺失时用本月已关联订单推断
    okki_to_ark = {
        str(external).strip(): ark_id
        for ark_id, external in db.query(ArkUserExternalBinding.ark_user_id, ArkUserExternalBinding.external_account_id)
        .filter(ArkUserExternalBinding.provider == "okki", ArkUserExternalBinding.binding_status == "active",
                ArkUserExternalBinding.deleted_at.is_(None))
    }
    if full_scope:  # 只在全量范围推断，避免按某个人可见的单把别人的小满单归到他名下
        inferred: dict[str, Counter] = defaultdict(Counter)
        for okki_id, invoice in included_by_okki.items():
            okki = okki_by_id.get(okki_id)
            if okki is not None and invoice.sales_user_id:
                inferred[str(okki.user_id or "").strip()][invoice.sales_user_id] += 1
        for okki_user, counts in inferred.items():
            okki_to_ark.setdefault(okki_user, counts.most_common(1)[0][0])

    # 预售运费单单独计费，不是商品订单（同 order_role.goods_order_sql）
    freight_ids, freight_names = set(), set()
    for remote_id, remote_name, customer_id in db.query(
            Receivable.remote_order_id, Receivable.remote_order_name, Receivable.customer_id).filter(Receivable.kind == "freight"):
        if remote_id:
            freight_ids.add(str(remote_id))
        if remote_name:
            freight_names.add((remote_name, str(customer_id or "")))
    stock_month = [row for row in month_rows
                   if _order_type(row.custom_fields) == OKKI_STOCK_TYPE and _okki_valid(row)
                   and str(row.order_id) not in included_by_okki and str(row.order_id) not in freight_ids
                   and (row.name, str(getattr(row, "company_id", "") or "")) not in freight_names]
    other_invoices = {}
    candidate_ids = [str(row.order_id) for row in stock_month]
    for start in range(0, len(candidate_ids), 1000):
        for invoice in db.query(Invoice).filter(Invoice.xiaoman_order_id.in_(candidate_ids[start:start + 1000]),
                                                Invoice.status != "deleted"):
            other_invoices[str(invoice.xiaoman_order_id)] = invoice
    seen_invoices = set() if full_scope else visible_invoices([i.id for i in other_invoices.values()] or [0])
    missing = []
    for row in stock_month:
        invoice = other_invoices.get(str(row.order_id))
        # 方舟有单时只按方舟业务员归属；非全量范围下看不到的方舟单整条不报
        ark_user = invoice.sales_user_id if invoice is not None else okki_to_ark.get(str(row.user_id or "").strip())
        if not full_scope and (ark_user not in visible_ids or (invoice is not None and invoice.id not in seen_invoices)):
            continue
        missing.append({
            "okki_order_id": str(row.order_id), "order_no": row.order_no, "order_name": row.name,
            "order_date": row.account_date, "sales_user_id": ark_user,
            "sales_name": names.get(ark_user) or "未匹配业务员", "okki_amount": _money(Decimal(row.amount_usd or 0)),
            "invoice_id": invoice.id if invoice is not None else None,
            "invoice_no": invoice.invoice_no if invoice is not None else None,
            "reason": _excluded_reason(invoice, first, last) if invoice is not None else "只在小满里",
        })

    amount_mismatch, type_mismatch = [], []
    for row in usd_rows:
        okki = okki_by_id.get(str(row.xiaoman_order_id)) if row.xiaoman_order_id else None
        if okki is None:
            continue
        base = {"invoice_id": row.id, "invoice_no": row.invoice_no, "sales_user_id": row.sales_user_id,
                "sales_name": names.get(row.sales_user_id) or "未指定业务员"}
        okki_type = _order_type(okki.custom_fields)
        if not _okki_valid(okki):
            type_mismatch.append({**base, "okki_type": okki_type, "reason": "小满已终止或为个人单"})
            continue
        ark_amount = _money(Decimal(row.total_amount or 0) - Decimal(row.surcharge_amount or 0))
        okki_amount = _money(Decimal(okki.amount_usd or 0))
        if abs(okki_amount - ark_amount) > Decimal("0.01"):
            amount_mismatch.append({**base, "okki_amount": okki_amount, "ark_amount": ark_amount,
                                    "difference": _money(okki_amount - ark_amount)})
        if okki_type and okki_type != OKKI_STOCK_TYPE:
            type_mismatch.append({**base, "okki_type": okki_type, "reason": f"小满订单类型为{okki_type}"})
    amount_mismatch.sort(key=lambda item: -abs(item["difference"]))
    return {
        "available": True, "missing": missing, "amount_mismatch": amount_mismatch, "type_mismatch": type_mismatch,
        "amount_gap": _money(sum((item["difference"] for item in amount_mismatch), _ZERO)),
    }
