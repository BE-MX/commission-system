"""Request-local configuration summaries and the authorization workspace."""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, func, or_, select

from app.invoice import price_service
from app.invoice.models import CustomerPriceRule, StdPrice
from app.portal.errors import reject
from app.portal.models import AuditEvent, CatalogGrant, CatalogItem, CustomerAccess, ProductFamily
from app.portal.product_traits import ColorTypes
from app.trade.service import local_mode


GRADES = ("standard", "super", "ultra")


class StandardPrices:
    """Read the current price matrix once and share the results across customers."""

    def __init__(self, db, colors):
        self.colors = colors
        self.hair = defaultdict(list)
        self.accessories = {}
        self.local_accessories = {}
        self.resolved = {}
        for row in db.scalars(select(StdPrice).order_by(StdPrice.id)):
            if row.product_kind == "hair":
                self.hair[self.key(row.length, row.weight_unit, row.color_type)].append(row)
            elif row.local_sku_id is not None:
                self.local_accessories[str(row.local_sku_id)] = row
            elif row.product_id is not None and row.sku_id is not None:
                self.accessories[str(row.product_id), str(row.sku_id)] = row

    @staticmethod
    def key(length, unit, color_type):
        return (price_service.normalize_length(length).casefold(),
                price_service.normalize_text(unit).casefold(), color_type)

    def price(self, item):
        if item.id not in self.resolved:
            standard = item.standard_json or {}
            if item.product_kind == "accessory":
                row = (self.local_accessories.get(item.sku_id) if local_mode()
                       else self.accessories.get((item.product_id, item.sku_id)))
            elif all(isinstance(standard.get(key), str) and standard[key]
                     for key in ("product_display", "length", "price_unit", "color")):
                key = self.key(standard["length"], standard["price_unit"], self.colors.kind(standard["color"]))
                row = price_service.match_standard_price(self.hair.get(key, ()), standard["product_display"])
            else:
                row = None
            self.resolved[item.id] = row.price if row and row.currency == "USD" and row.price > 0 else None
        return self.resolved[item.id]


def markup(price, standard):
    if standard is None:
        return None
    return (100 * (price / standard - 1)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def pricing_rules(db, accesses):
    return {rule.customer_id: rule for rule in db.scalars(select(CustomerPriceRule).where(
        CustomerPriceRule.customer_id.in_({access.okki_company_id for access in accesses})))}


def rule_data(rule):
    if rule and rule.enabled and rule.adjust_type in {"fixed", "percent"}:
        return {"type": rule.adjust_type, "value": float(rule.adjust_value)}
    return None


def classified(item, family):
    return family is not None and item.product_kind == "hair" and item.grade in GRADES


def distribution(rows):
    """Group published rows only. Retained withdrawn grants are counted separately."""
    groups = {}
    for item, family, grant in rows:
        if item.status != "published":
            continue
        grouped = classified(item, family)
        code = family.code if grouped else None
        if code not in groups:
            groups[code] = {
                "code": code, "name": family.display_name if grouped else "未归类 / 配件",
                "status": family.status if grouped else None, "cells": {},
            }
        grade = item.grade if grouped else "unclassified"
        cell = groups[code]["cells"].setdefault(grade, {"granted": 0, "total": 0})
        cell["total"] += 1
        cell["granted"] += int(grant is not None and grant.status == "enabled")
    return [group for code, group in groups.items() if code is not None] + (
        [groups[None]] if None in groups else [])


def summarize(db, accesses, *, detail=False):
    if not accesses:
        return {}
    rows = defaultdict(list)
    family_join = and_(ProductFamily.id == CatalogItem.family_id, ProductFamily.site_id == CatalogItem.site_id)
    query = (select(CatalogItem, ProductFamily, CatalogGrant)
             .join(CatalogGrant, CatalogGrant.catalog_item_id == CatalogItem.id)
             .join(CustomerAccess, and_(CustomerAccess.id == CatalogGrant.access_id,
                                        CustomerAccess.site_id == CatalogItem.site_id))
             .outerjoin(ProductFamily, family_join)
             .where(CatalogGrant.access_id.in_([access.id for access in accesses]), CatalogGrant.status == "enabled")
             .order_by(ProductFamily.sort_order, ProductFamily.code, CatalogItem.id))
    for item, family, grant in db.execute(query):
        rows[grant.access_id].append((item, family, grant))
    totals = dict(db.execute(select(CatalogItem.site_id, func.count()).where(
        CatalogItem.site_id.in_({access.site_id for access in accesses}), CatalogItem.status == "published")
        .group_by(CatalogItem.site_id)).all())
    rules = pricing_rules(db, accesses)
    standards = StandardPrices(db, ColorTypes(db))
    return {access.id: _summary(access, rows[access.id], totals.get(access.site_id, 0),
                                rules.get(access.okki_company_id), standards, detail=detail)
            for access in accesses}


def _summary(access, rows, published_total, rule, standards, *, detail):
    visible = [(item, grant) for item, _, grant in rows if item.status == "published"]
    adjusted = rule_data(rule)
    custom_count = sum(grant.unit_price is not None for _, grant in visible)
    missing = len(visible) - custom_count
    price = {
        "method": ("hidden" if not access.can_view_price else "specific" if custom_count else
                   "rule" if adjusted else "standard"),
        "specific_count": custom_count,
        "without_specific_count": missing,
        "missing_specific_count": missing if access.can_view_price and custom_count and not adjusted else 0,
        "has_customer_rule": adjusted is not None,
        "without_standard_count": sum(standards.price(item) is None for item, _ in visible),
    }
    if detail:
        rates = [rate for item, grant in visible if grant.unit_price is not None
                 if (rate := markup(grant.unit_price, standards.price(item))) is not None]
        # Group cents-level rounding noise under the nearest whole percentage point.
        buckets = Counter(rate.quantize(Decimal("1"), rounding=ROUND_HALF_UP) for rate in rates)
        common = buckets.most_common(1)
        price.update(rule=adjusted,
                     markup={"typical": float(common[0][0]) if common[0][1] * 2 > len(rates) else None,
                             "min": float(min(rates)), "max": float(max(rates))} if rates else None)
    return {
        "catalog_summary": {"granted_count": len(rows), "visible_count": len(visible),
                            "retained_count": len(rows) - len(visible), "published_total": published_total,
                            "families": distribution(rows)},
        "price_summary": price,
    }


def last_changes(db, access):
    times = dict(db.execute(select(AuditEvent.action, func.max(AuditEvent.created_at)).where(
        AuditEvent.object_type == "customer_access", AuditEvent.object_public_id == access.public_id,
        AuditEvent.action.in_(["catalog_access_updated", "access_created", "customer_prices.updated", "catalog_setup_updated"])
    ).group_by(AuditEvent.action)).all())
    last_grant = max(filter(None, (times.get("catalog_access_updated"), times.get("access_created"),
                                  times.get("catalog_setup_updated"))), default=None)
    rule = pricing_rules(db, [access]).get(access.okki_company_id)
    last_price = max(filter(None, (times.get("customer_prices.updated"), rule.updated_at if rule else None,
        db.scalar(select(func.max(CatalogGrant.unit_price_set_at)).where(CatalogGrant.access_id == access.id)))),
        default=None)
    return {"grants_updated_at": last_grant, "prices_updated_at": last_price}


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
    standards = StandardPrices(db, colors) if show_prices else None
    items = []
    for item, family, grant in rows:
        standard = item.standard_json or {}
        grouped = classified(item, family)
        granted = grant is not None and grant.status == "enabled"
        retained = bool(show_prices and grant and not granted and grant.unit_price is not None)
        baseline = standards.price(item) if show_prices and item.status == "published" else None
        rate = markup(grant.unit_price, baseline) if retained else None
        items.append({
            "id": item.public_id, "model_name": item.display_name, "color_name": item.color_name,
            "length": standard.get("length"), "weight": standard.get("weight"), "sale_unit": item.sale_unit,
            "family_code": family.code if grouped else None, "family_name": family.display_name if grouped else None,
            "family_status": family.status if grouped else None, "grade": item.grade if grouped else None,
            "color_type": colors.label(standard.get("color") or item.color_name),
            "status": item.status, "granted": granted,
            "has_retained_price": retained, "retained_price_markup": float(rate) if rate is not None else None,
            "retained_price_set_at": grant.unit_price_set_at if retained else None,
            "has_standard_price": baseline is not None,
        })
    return {"id": access.public_id, "row_version": access.row_version, "status": access.status,
            "can_manage": can_manage and access.status != "review_required",
            "can_view_price": access.can_view_price, "items": items, "families": distribution(rows),
            "price_rule": rule_data(pricing_rules(db, [access]).get(access.okki_company_id)) if show_prices else None,
            "uses_specific_prices": show_prices and any(
                grant and grant.status == "enabled" and grant.unit_price is not None for _, _, grant in rows)}
