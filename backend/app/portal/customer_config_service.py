"""Request-local configuration summaries and the authorization workspace."""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Bundle

from app.invoice import accessory_price_service
from app.invoice.models import CustomerPriceRule
from app.portal.browse_pricing import StandardHairPrices
from app.portal.errors import reject
from app.portal.item_attributes import is_option_item, spec_fields, standard_color
from app.portal.models import AuditEvent, CatalogGrant, CatalogItem, CustomerAccess, ProductFamily
from app.portal.pricing import supports_customer_rule
from app.portal.product_traits import ColorTypes


GRADES = ("standard", "super", "ultra")


class StandardPrices:
    """Share the quote service's standard-price lookups across the page."""

    def __init__(self, db, items):
        self.db = db
        self.hair = StandardHairPrices(db, [item for item in items if item.product_kind == "hair"])
        self.resolved = {}

    def price(self, item):
        if item.id not in self.resolved:
            self.resolved[item.id] = self._lookup(item)
        return self.resolved[item.id]

    def _lookup(self, item):
        if item.product_kind == "accessory":
            try:
                result = accessory_price_service.resolve_configured_price(
                    self.db, customer_id=None, product_id=int(item.product_id), sku_id=int(item.sku_id), currency="USD")
            except (ValueError, TypeError):
                return None
            amount, currency = result["standard_price"], result["currency"]
        else:
            standard = item.standard_json
            fields = ("product_display", "length", "price_unit", "color")
            if not isinstance(standard, dict) or any(
                not isinstance(standard.get(key), str) or not standard[key] for key in fields
            ):
                return None
            row = self.hair.standard_row(standard)
            if row is None:
                return None
            amount, currency = row.price, row.currency
        return amount if currency == "USD" and amount > 0 else None


def markup(price, standard):
    if standard is None:
        return None
    return (100 * (price / standard - 1)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def pricing_rules(db, accesses):
    return {rule.customer_id: rule for rule in db.scalars(select(CustomerPriceRule).where(
        CustomerPriceRule.customer_id.in_({access.okki_company_id for access in accesses}),
        CustomerPriceRule.enabled == 1))}


def rule_data(rule):
    if rule is not None and supports_customer_rule(rule):
        return {"type": rule.adjust_type, "value": float(rule.adjust_value)}
    return None


def classified(item, family):
    if family is None:
        return False
    if family.option_axes_json is not None:
        return is_option_item(item)
    return item.product_kind == "hair" and item.grade in GRADES


def workspace_fields(item, family, colors):
    grouped = classified(item, family)
    # Keep malformed source records visible for price review without inventing dimensions.
    if is_option_item(item) or isinstance(item.standard_json, dict):
        specs, color = spec_fields(item), standard_color(item)
    else:
        specs, color = {"length": None, "weight": None}, None
    return {
        "id": item.public_id, "model_name": item.display_name, "color_name": item.color_name,
        **specs, "option_values": item.option_values_json, "sale_unit": item.sale_unit,
        "color_type": colors.label(color or item.color_name),
        "family_code": family.code if grouped else None, "family_name": family.display_name if grouped else None,
        "family_status": family.status if grouped else None,
        "grade": item.grade if grouped and family.option_axes_json is None else None,
        "status": item.status,
    }


def distribution(rows):
    """Group published rows only. Retained withdrawn grants are counted separately."""
    groups = {}
    for item, family, granted in rows:
        if item.status != "published":
            continue
        grouped = classified(item, family)
        code = family.code if grouped else None
        if code not in groups:
            groups[code] = {
                "code": code, "name": family.display_name if grouped else "未归类 / 配件",
                "status": family.status if grouped else None, "cells": {},
            }
        grade = item.grade if grouped and family.option_axes_json is None else "unclassified"
        cell = groups[code]["cells"].setdefault(grade, {"granted": 0, "total": 0})
        cell["total"] += 1
        cell["granted"] += int(granted)
    return [group for code, group in groups.items() if code is not None] + (
        [groups[None]] if None in groups else [])


def summarize(db, accesses, *, detail=False):
    if not accesses:
        return {}
    grants = (select(CatalogGrant.access_id, CatalogGrant.catalog_item_id, CatalogGrant.unit_price)
             .select_from(CatalogItem)
             .join(CatalogGrant, CatalogGrant.catalog_item_id == CatalogItem.id)
             .join(CustomerAccess, and_(CustomerAccess.id == CatalogGrant.access_id,
                                        CustomerAccess.site_id == CatalogItem.site_id))
             .where(CatalogGrant.access_id.in_([access.id for access in accesses]), CatalogGrant.status == "enabled"))
    # Load grant links separately so the same product metadata is sent only once per page.
    family_join = and_(ProductFamily.id == CatalogItem.family_id, ProductFamily.site_id == CatalogItem.site_id)
    items = Bundle("item", CatalogItem.id, CatalogItem.status, CatalogItem.product_kind, CatalogItem.grade,
                   CatalogItem.product_id, CatalogItem.sku_id, CatalogItem.standard_json,
                   CatalogItem.option_values_json, CatalogItem.color_name)
    families = Bundle("family", ProductFamily.id, ProductFamily.code, ProductFamily.display_name,
                      ProductFamily.status, ProductFamily.sort_order, ProductFamily.option_axes_json)
    products = {item.id: (item, family if family.id is not None else None) for item, family in db.execute(
        select(items, families).outerjoin(ProductFamily, family_join)
        .where(CatalogItem.id.in_(grants.with_only_columns(CatalogGrant.catalog_item_id))))}
    rows = defaultdict(list)
    for access_id, item_id, unit_price in db.execute(grants):
        item, family = products[item_id]
        rows[access_id].append((item, family, unit_price))
    totals = dict(db.execute(select(CatalogItem.site_id, func.count()).where(
        CatalogItem.site_id.in_({access.site_id for access in accesses}), CatalogItem.status == "published")
        .group_by(CatalogItem.site_id)).all())
    rules = pricing_rules(db, accesses)
    standards = StandardPrices(db, [item for item, _ in products.values() if item.status == "published"])
    return {access.id: _summary(access, rows[access.id], totals.get(access.site_id, 0),
                                rules.get(access.okki_company_id), standards, detail=detail)
            for access in accesses}


def _summary(access, rows, published_total, rule, standards, *, detail):
    visible = [(item, price) for item, _, price in rows if item.status == "published"]
    show_price = access.can_view_price
    unavailable = not supports_customer_rule(rule)
    adjusted = rule_data(rule)
    custom_count = sum(price is not None for _, price in visible) if show_price else 0
    missing = len(visible) - custom_count if show_price else 0
    missing_specific = sum(price is None and standards.price(item) is not None
                           for item, price in visible) if show_price and not unavailable and custom_count and not adjusted else 0
    price = {
        "method": ("hidden" if not show_price else "unavailable" if unavailable else "specific" if custom_count else
                   "rule" if adjusted else "standard"),
        "specific_count": custom_count,
        "without_specific_count": missing,
        "missing_specific_count": missing_specific,
        "has_customer_rule": show_price and adjusted is not None,
        "without_standard_count": sum(standards.price(item) is None for item, _ in visible) if show_price else 0,
    }
    if detail:
        rates = [rate for item, unit_price in visible if show_price and not unavailable and unit_price is not None
                 if (rate := markup(unit_price, standards.price(item))) is not None]
        # Group cents-level rounding noise under the nearest whole percentage point.
        buckets = Counter(rate.quantize(Decimal("1"), rounding=ROUND_HALF_UP) for rate in rates)
        common = buckets.most_common(1)
        price.update(rule=adjusted if show_price else None,
                     markup={"typical": float(common[0][0]) if common[0][1] * 2 > len(rates) else None,
                             "min": float(min(rates)), "max": float(max(rates))} if rates else None)
    ordered = sorted(rows, key=lambda row: (row[1].sort_order, row[1].code) if row[1] else (0, ""))
    return {
        "catalog_summary": {"granted_count": len(rows), "visible_count": len(visible),
                            "retained_count": len(rows) - len(visible), "published_total": published_total,
                            "families": distribution((item, family, True) for item, family, _ in ordered)},
        "price_summary": price,
    }


def last_changes(db, access):
    times = dict(db.execute(select(AuditEvent.action, func.max(AuditEvent.created_at)).where(
        AuditEvent.object_type == "customer_access", AuditEvent.object_public_id == access.public_id,
        AuditEvent.action.in_(["catalog_access_updated", "access_created", "access_copied",
                               "customer_prices.updated", "catalog_setup_updated"])
    ).group_by(AuditEvent.action)).all())
    last_grant = max(filter(None, (times.get("catalog_access_updated"), times.get("access_created"),
                                  times.get("access_copied"), times.get("catalog_setup_updated"))), default=None)
    rule = pricing_rules(db, [access]).get(access.okki_company_id)
    last_price = max(filter(None, (times.get("customer_prices.updated"), rule.updated_at if rule else None,
        db.scalar(select(func.max(CatalogGrant.unit_price_set_at)).where(CatalogGrant.access_id == access.id)))),
        default=None)
    return {"grants_updated_at": last_grant, "prices_updated_at": last_price if access.can_view_price else None}


def workspace(db, access, *, can_manage):
    join_grant = and_(CatalogGrant.catalog_item_id == CatalogItem.id, CatalogGrant.access_id == access.id)
    rows = db.execute(select(CatalogItem, ProductFamily, CatalogGrant)
        .outerjoin(ProductFamily, and_(ProductFamily.id == CatalogItem.family_id,
                                      ProductFamily.site_id == CatalogItem.site_id))
        .outerjoin(CatalogGrant, join_grant)
        .where(CatalogItem.site_id == access.site_id,
               or_(CatalogItem.status == "published", CatalogGrant.status == "enabled"))
        .order_by(ProductFamily.sort_order, ProductFamily.code, CatalogItem.id).limit(5001)).all()
    if len(rows) > 5000:
        reject("CATALOG_TOO_LARGE", "目录超过5000个规格，请由管理员处理。", 422)
    colors = ColorTypes(db)
    show_prices = can_manage and access.can_view_price
    standards = StandardPrices(db, [item for item, _, _ in rows if item.status == "published"]) if show_prices else None
    rule = pricing_rules(db, [access]).get(access.okki_company_id) if show_prices else None
    items = []
    for item, family, grant in rows:
        granted = grant is not None and grant.status == "enabled"
        retained = bool(show_prices and grant and not granted and grant.unit_price is not None)
        baseline = standards.price(item) if show_prices and item.status == "published" else None
        rate = markup(grant.unit_price, baseline) if retained else None
        items.append({
            **workspace_fields(item, family, colors), "granted": granted,
            "has_retained_price": retained, "retained_price_markup": float(rate) if rate is not None else None,
            "retained_price_set_at": grant.unit_price_set_at if retained else None,
            "has_standard_price": baseline is not None,
        })
    return {"id": access.public_id, "row_version": access.row_version, "status": access.status,
            "can_manage": can_manage and access.status != "review_required",
            "can_view_price": access.can_view_price, "items": items,
            "families": distribution((item, family, grant is not None and grant.status == "enabled")
                                     for item, family, grant in rows),
            "price_rule": rule_data(rule), "price_rule_unavailable": not supports_customer_rule(rule),
            "uses_specific_prices": show_prices and any(
                grant and grant.status == "enabled" and grant.unit_price is not None for _, _, grant in rows)}
