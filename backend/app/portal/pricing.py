"""Portal prices use standard metadata and Ark's existing customer rule engine."""
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from app.core.config import get_settings
from app.invoice import accessory_price_service, price_service
from app.portal.domain import content_hash, decimal_value
from app.portal.errors import PortalError, reject
from app.portal.models import CatalogGrant


MAX_PRICE = Decimal("99999999.9999")
UNAVAILABLE = {
    "identity": "Pricing needs to be reviewed.",
    "rule": "The customer price rule needs review.",
    "standard": "The product price is not configured.",
    "accessory": "The product price cannot be confirmed.",
    "amount": "The product price cannot be confirmed.",
}


@dataclass(frozen=True)
class ResolvedPrice:
    amount: Decimal
    currency: str
    fingerprint: str


@dataclass(frozen=True)
class PriceBasis:
    standard: Decimal | None = None
    customer_default: object = None
    color_type: str | None = None
    rule: dict | None = None
    unavailable: str | None = None

    def quote(self, override):
        if self.unavailable:
            return None, "unavailable", self.unavailable
        raw = override if override is not None else self.customer_default
        try:
            amount = decimal_value(raw, places=4, positive=True)
        except PortalError:
            return None, "unavailable", "amount"
        if amount > MAX_PRICE:
            return None, "unavailable", "amount"
        source = "specific" if override is not None else "rule" if self.rule else "standard"
        return amount, source, None


def supports_customer_rule(rule):
    return rule is None or rule.adjust_type in {"fixed", "percent"}


def rule_snapshot(rule):
    return {"id": str(rule.id), "adjust_type": rule.adjust_type,
            "adjust_value": format(rule.adjust_value, "f"),
            "updated_at": rule.updated_at.isoformat() if rule.updated_at else None} if rule is not None else None


def price_basis(db, access, item, currency, *, browse=None, for_workbench=False):
    namespace = get_settings().PORTAL_OKKI_NAMESPACE
    if not namespace or item.source_namespace != namespace or access.okki_namespace != namespace or currency != "USD":
        return PriceBasis(unavailable="identity")
    rule = browse.rule if browse is not None else price_service.get_customer_rule_row(db, access.okki_company_id)
    snapshot = rule_snapshot(rule)
    unsupported = not supports_customer_rule(rule)
    if unsupported and not for_workbench:
        return PriceBasis(rule=snapshot, unavailable="rule")

    result, missing = standard_result(db, access, item, currency, browse)
    unavailable = "rule" if unsupported else missing
    if result is None or result.get("currency") != currency or result.get("standard_price") is None:
        return PriceBasis(rule=snapshot, unavailable=unavailable or "standard")
    try:
        standard = decimal_value(result["standard_price"], places=4, positive=True)
    except PortalError:
        return PriceBasis(rule=snapshot, unavailable=unavailable or "amount")
    return PriceBasis(standard, result.get("customer_price"), result.get("color_type"), snapshot, unavailable)


def standard_result(db, access, item, currency, browse):
    standard = item.standard_json
    if item.product_kind == "hair":
        fields = ("product_display", "length", "price_unit", "color")
        if not isinstance(standard, dict) or any(not isinstance(standard.get(key), str) or not standard[key] for key in fields):
            return None, "standard"
        if browse is not None:
            return browse.resolve(standard), None
        return price_service.resolve_price(db, customer_id=access.okki_company_id,
            product_display=standard["product_display"], length=standard["length"],
            unit=standard["price_unit"], color=standard["color"]), None
    if item.product_kind == "accessory":
        if browse is not None:
            result = browse.accessory(item)
            return result, None if result else "accessory"
        try:
            return accessory_price_service.resolve_configured_price(db,
                customer_id=access.okki_company_id, product_id=int(item.product_id),
                sku_id=int(item.sku_id), currency=currency), None
        except (ValueError, TypeError):
            return None, "accessory"
    return None, "accessory"


def resolve(db, access, item, currency, *, browse=None):
    basis = price_basis(db, access, item, currency, browse=browse)
    if basis.unavailable:
        reject("PRICE_UNAVAILABLE", UNAVAILABLE[basis.unavailable], 503)
    override = browse.overrides.get(item.id) if browse is not None else db.scalar(
        select(CatalogGrant.unit_price).where(CatalogGrant.access_id == access.id,
            CatalogGrant.catalog_item_id == item.id, CatalogGrant.status == "enabled"))
    amount, _, reason = basis.quote(override)
    if reason:
        reject("PRICE_UNAVAILABLE", UNAVAILABLE[reason], 503)
    fingerprint = content_hash({"item_id": item.public_id, "standard_fingerprint": item.standard_fingerprint,
        "product_id": item.product_id, "sku_id": item.sku_id, "standard": item.standard_json,
        "customer_id": access.okki_company_id, "namespace": access.okki_namespace,
        "currency": currency, "standard_price": basis.standard, "customer_price": amount,
        "override": override, "rule": basis.rule, "color_type": basis.color_type})
    return ResolvedPrice(amount, currency, fingerprint)
