"""Versioned, scoped pricing workspace and transactional batch updates."""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import and_, insert, select, update

from app.core.time import beijing_now
from app.portal import admin_service as admin, pricing
from app.portal.browse_pricing import BrowsePrices
from app.portal.customer_config_service import classified, distribution, rule_data
from app.portal.domain import content_hash, require_version
from app.portal.errors import reject
from app.portal.models import (CatalogGrant, CatalogItem, CatalogPriceChange, OrderRequest,
                               ProductFamily, Quote, RequestLine)
from app.portal.price_percentage import amount_text, markup_percent, percentage_price, recalculate_percentage
from app.portal.product_traits import ColorTypes, facets


OPEN_STATUSES = ("submitted", "awaiting_customer", "ready_for_review")


def granted_rows(db, access, identifiers=None):
    query = (select(CatalogItem, CatalogGrant, ProductFamily)
        .join(CatalogGrant, CatalogGrant.catalog_item_id == CatalogItem.id)
        .outerjoin(ProductFamily, and_(ProductFamily.id == CatalogItem.family_id,
                                      ProductFamily.site_id == CatalogItem.site_id))
        .where(CatalogGrant.access_id == access.id, CatalogGrant.status == "enabled",
               CatalogItem.site_id == access.site_id))
    if identifiers is not None:
        query = query.where(CatalogItem.public_id.in_(identifiers))
    return db.execute(query.order_by(ProductFamily.sort_order, ProductFamily.code, CatalogItem.id)
                      .limit(5001).execution_options(populate_existing=True)).all()


def open_requests(db, access, changed_ids=None):
    query = (select(OrderRequest.public_no, OrderRequest.status, OrderRequest.active_revision_id,
                    CatalogItem.public_id)
        .select_from(OrderRequest)
        .join(RequestLine, RequestLine.revision_id == OrderRequest.active_revision_id)
        .join(CatalogItem, CatalogItem.id == RequestLine.catalog_item_id)
        .where(OrderRequest.access_id == access.id, OrderRequest.invoice_id.is_(None),
               OrderRequest.status.in_(OPEN_STATUSES)))
    if changed_ids is not None:
        if not changed_ids:
            return []
        query = query.where(CatalogItem.public_id.in_(changed_ids))
    grouped = defaultdict(set)
    for request_no, status, revision_id, identifier in db.execute(query):
        grouped[request_no, status, revision_id].add(identifier)
    return [{"number": number, "status": status, "item_ids": sorted(items),
             "confirmation": content_hash({"number": number, "status": status, "revision": revision})}
            for (number, status, revision), items in sorted(grouped.items())]


def basis_hash(item, basis):
    return content_hash({"item": item.public_id, "status": item.status, "metadata": item.standard_fingerprint,
        "standard": basis.standard, "rule": basis.rule, "default": basis.quote(None)[0],
        "unavailable": basis.unavailable})


def price_view(db, access, *, can_manage):
    rows = granted_rows(db, access)
    if len(rows) > 5000:
        reject("CATALOG_TOO_LARGE", "客户目录超过5000个规格，请由管理员处理。", 422)
    browse = BrowsePrices(db, access, [item for item, _, _ in rows])
    colors = ColorTypes(db)
    items = []
    for item, grant, family in rows:
        basis = pricing.price_basis(db, access, item, "USD", browse=browse, for_workbench=True)
        quote, source, unavailable = basis.quote(grant.unit_price)
        default, default_source, _ = basis.quote(None)
        standard = item.standard_json if isinstance(item.standard_json, dict) else {}
        group = classified(item, family)
        snapshot = grant.price_percentage_json
        drift = bool(snapshot and basis.standard is not None
                     and snapshot["applied_standard"] != amount_text(basis.standard))
        recalculated = recalculate_percentage(snapshot, basis.standard) if drift else None
        items.append({
            "id": item.public_id, "model_name": item.display_name, "color_name": item.color_name,
            "length": standard.get("length"), "weight": standard.get("weight"), "sale_unit": item.sale_unit,
            "color_type": colors.label(standard.get("color") or item.color_name),
            "family_code": family.code if group else None, "family_name": family.display_name if group else None,
            "family_status": family.status if group else None, "grade": item.grade if group else None,
            "status": item.status, "standard_price": amount_text(basis.standard),
            "unit_price": amount_text(grant.unit_price), "unit_price_set_at": grant.unit_price_set_at,
            "quote_amount": amount_text(quote), "quote_source": source, "quote_reason": unavailable,
            "default_amount": amount_text(default), "default_source": default_source,
            "override_unavailable": basis.unavailable,
            "basis_hash": basis_hash(item, basis),
            "percentage": snapshot,
            "recalculated_price": amount_text(recalculated),
            "percentage_drift": drift,
        })
    return {"id": access.public_id, "row_version": access.row_version, "status": access.status,
            "can_manage": can_manage, "can_view_price": access.can_view_price, "currency": "USD",
            "rule": rule_data(browse.rule), "rule_unavailable": not pricing.supports_customer_rule(browse.rule),
            "items": items, "facets": facets(items),
            "families": distribution((item, family, True) for item, _, family in rows),
            "family_count": len(db.scalars(select(ProductFamily.id).where(ProductFamily.site_id == access.site_id)).all()),
            "open_requests": open_requests(db, access) if can_manage else []}


def get_prices(db, actor_id, public_id):
    actor = admin.begin(db, actor_id, "portal_access:read")
    access = admin.scoped_access(db, public_id, actor)
    can_manage = "super_admin" in actor["roles"] or "portal_access:admin" in actor["permissions"]
    return price_view(db, access, can_manage=can_manage and access.status != "review_required")


def percentage_metadata(line, grant, basis, price):
    if line.percentage is None and not line.recalculate:
        return grant.price_percentage_json if price == grant.unit_price else None
    if not basis.standard or price is None or (line.recalculate and line.percentage):
        reject("INVALID_INPUT", "请核对百分比与计算依据。", 422)
    if line.recalculate:
        snapshot = grant.price_percentage_json
        expected = recalculate_percentage(snapshot, basis.standard)
    else:
        entry = line.percentage
        current = entry.basis_price if entry.mode == "current" else amount_text(basis.standard)
        if current is None or Decimal(current) <= 0 or (entry.mode == "standard" and entry.basis_price is not None):
            reject("INVALID_INPUT", "请核对百分比与计算依据。", 422)
        expected = percentage_price(Decimal(current), Decimal(entry.percent))
        snapshot = {"mode": entry.mode, "percent": entry.percent, "basis": current,
                    "standard": amount_text(basis.standard)}
    if expected != price:
        reject("INVALID_INPUT", "百分比与提交的单价不一致，请重新计算。", 422)
    return {**snapshot, "applied_standard": amount_text(basis.standard)}


def update_prices(db, actor_id, public_id, expected, body):
    actor = admin.begin(db, actor_id)
    access = admin.scoped_access(db, public_id, actor)
    require_version(access.row_version, expected)
    if access.status == "review_required":
        reject("IDENTITY_REVIEW_REQUIRED", "请先复核客户身份与归属。")
    lines = {str(line.item_id): line for line in body.items}
    rows = granted_rows(db, access, list(lines))
    if len(lines) != len(body.items) or len(rows) != len(lines):
        reject("INVALID_INPUT", "只可维护当前客户已授权商品且不能重复。", 422)
    browse = BrowsePrices(db, access, [item for item, _, _ in rows])
    changes = []
    priced_ids = []
    risky = False
    for item, grant, _ in rows:
        line = lines[item.public_id]
        basis = pricing.price_basis(db, access, item, "USD", browse=browse, for_workbench=True)
        if basis_hash(item, basis) != line.basis_hash:
            reject("PRICE_BASIS_CHANGED", "标准价、客户规则或商品刚更新，请重新读取。")
        price = Decimal(line.unit_price) if line.unit_price is not None else None
        meta = percentage_metadata(line, grant, basis, price)
        if price == grant.unit_price and meta == grant.price_percentage_json:
            continue
        old_quote, _, _ = basis.quote(grant.unit_price)
        new_quote, _, _ = basis.quote(price)
        if price != grant.unit_price:
            priced_ids.append(item.public_id)
            compared_price = price if price is not None else new_quote
            risky |= bool(basis.standard is not None and compared_price is not None
                          and compared_price < basis.standard)
            risky |= bool(old_quote is not None and new_quote is not None
                          and abs(new_quote - old_quote) * 5 > old_quote)
        changes.append((item, grant, basis, price, meta, old_quote, new_quote))
    if not changes:
        reject("NO_PRICE_CHANGES", "本次没有需要保存的价格改动。", 422)

    request_tokens = {request["confirmation"] for request in open_requests(db, access, priced_ids)}
    if not request_tokens.issubset(body.confirmed_requests):
        reject("PRICE_RISK_CHANGED", "进行中的下单请求已变化，请重新读取后核对。")
    if (risky or request_tokens) and not body.risk_confirmed:
        reject("PRICE_RISK_CONFIRMATION_REQUIRED", "请核对调价风险并勾选确认。", 422)

    before = access.row_version
    changed_at = beijing_now()
    audit_rows = [dict(access_id=access.id, catalog_item_id=item.id, actor_id=actor_id,
        created_at=changed_at, reason=body.reason, old_price=grant.unit_price, new_price=price,
        old_quote=old_quote, new_quote=new_quote, standard_price=basis.standard,
        old_markup_percent=markup_percent(old_quote, basis.standard),
        new_markup_percent=markup_percent(new_quote, basis.standard),
        old_percentage_json=grant.price_percentage_json, new_percentage_json=meta)
        for item, grant, basis, price, meta, old_quote, new_quote in changes]
    db.execute(insert(CatalogPriceChange).execution_options(render_nulls=True), audit_rows)
    for _, grant, _, price, meta, _, _ in changes:
        if price != grant.unit_price:
            grant.unit_price_set_at = changed_at if price is not None else None
        grant.unit_price = price
        grant.price_percentage_json = meta
    access.row_version += 1
    expired = db.execute(update(Quote).where(Quote.access_id == access.id, Quote.status == "valid")
        .values(status="expired").execution_options(synchronize_session="evaluate")).rowcount if priced_ids else 0
    admin.audit(db, actor, access, access, "customer_prices.updated", before=before, reason=body.reason,
        changes={"changed_count": len(changes), "expired_quotes": expired,
                 "rule": pricing.rule_snapshot(browse.rule)})
    db.flush()
    return {"id": access.public_id, "row_version": access.row_version,
            "changed_count": len(changes), "expired_quotes": expired}
