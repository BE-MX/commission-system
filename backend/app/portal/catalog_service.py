"""Customer-scoped catalog projection; raw source IDs and quantities never escape."""
from sqlalchemy import select

from app.core.config import get_settings
from app.core.time import beijing_now
from app.portal import mapping_service, pricing
from app.portal.domain import normalize_text
from app.portal.errors import PortalError, reject
from app.portal.inventory import item_safety_buffer, public_stock_limit, sellable_units, validate_item_quantity
from app.portal.item_attributes import is_option_item
from app.portal.models import CatalogGrant, CatalogItem, ProductFamily


def load_observations(db, items):
    from app.portal.inventory_source import load
    return load(db, items)


def authorized_items(db, principal, *, public_id=None):
    query = select(CatalogItem).join(CatalogGrant,
        CatalogGrant.catalog_item_id == CatalogItem.id).where(
        CatalogGrant.access_id == principal.access.id, CatalogGrant.status == "enabled",
        CatalogItem.site_id == principal.site.id, CatalogItem.status == "published")
    if public_id is not None:
        query = query.where(CatalogItem.public_id == public_id)
    return db.scalars(query.order_by(CatalogItem.id).limit(5001)).all()


def enabled_families(db, principal):
    return {row.id: row for row in db.scalars(select(ProductFamily).where(
        ProductFamily.site_id == principal.site.id, ProductFamily.status == "enabled"))}


def visible_in_family(row, families):
    family = families.get(row.family_id)
    if family is None:
        return False
    if family.option_axes_json is not None:
        return is_option_item(row)
    return row.grade in family.allowed_grades


def item_image_url(row):
    if row.image_asset_id:
        return f"/api/portal/v1/catalog/{row.public_id}/image?version={row.row_version}"
    return None


def availability(item, observation):
    if observation is None:
        return "unknown", None, None
    if item.step_qty <= 0:
        return "unknown", None, None
    quantity = ((item.min_qty + item.step_qty - 1) // item.step_qty) * item.step_qty
    try:
        limit = validate_item_quantity(item, observation, now=beijing_now(),
            max_age_seconds=get_settings().PORTAL_INVENTORY_MAX_AGE_SECONDS,
            quantity=quantity)
    except PortalError as error:
        if error.code == "STOCK_CHANGED":
            return "unavailable", observation.observed_at.isoformat(), 0
        if error.code in {"INVENTORY_UNAVAILABLE", "INVALID_INPUT"}:
            return "unknown", None, None
        raise
    return "available", observation.observed_at.isoformat(), limit


def stock_display(item, observation, state):
    """Banded sellable quantity in sale units: exact below 100, otherwise "100+".

    Only computed for an already validated "available" observation. Family low-stock
    thresholds gate display without reserving units; separate SKU safety margins remain excluded.
    """
    if state != "available":
        return None
    units = sellable_units(observation, item.conversion_factor, item_safety_buffer(item))
    return str(public_stock_limit(units))


def projected_items(db, principal, *, keep=None):
    """keep(row) narrows rows before inventory/price work; mapping still sees the full scope."""
    principal.require("catalog")
    rows = authorized_items(db, principal)
    try:
        projection = mapping_service.current_projection(db, principal.access)
    except PortalError as error:
        reject(error.code, "The catalog configuration needs review. Please contact your representative.", error.status)
    if keep is not None:
        rows = [row for row in rows if keep(row)]
    by_id = {entry["item_id"]: entry for entry in projection}
    observations = load_observations(db, rows)
    result = []
    for row in rows:
        alias = by_id[row.public_id]
        observation = observations.get(row.public_id)
        state, observed_at, limit = availability(row, observation)
        item = {"item_id": row.public_id, "category": row.product_kind,
            "model_name": alias["model_name"], "color_name": alias["color_name"],
            "customer_sku": alias["customer_sku"], "length_display": str(alias["length"]),
            "weight_display": str(alias["weight"]), "sale_unit": row.sale_unit,
            "image_url": item_image_url(row), "availability": state, "inventory_observed_at": observed_at,
            "stock_display": stock_display(row, observation, state),
            "min_order_qty": row.min_qty, "step_qty": row.step_qty, "currency": principal.site.currency}
        if principal.access.can_order and principal.access.can_view_price:
            item["max_order_qty"] = public_stock_limit(limit)
        result.append((row, item))
    return result


def with_price(db, principal, row, item, *, browse=None):
    if principal.access.can_view_price:
        try:
            price = pricing.resolve(db, principal.access, row, principal.site.currency, **({"browse": browse} if browse is not None else {}))
            item.update(unit_price=format(price.amount, ".4f"), price_status="available")
        except PortalError as error:
            if error.code != "PRICE_UNAVAILABLE":
                raise
            item.update(unit_price=None, price_status="unavailable")
    return item


def list_catalog(db, principal, *, keyword="", category=None, in_stock_only=False,
                 page=1, page_size=24, sort="curated", ungrouped_only=False):
    matches = []
    needle = normalize_text(keyword).casefold()
    keep = None
    if ungrouped_only:
        principal.require("catalog")
        families = enabled_families(db, principal)
        keep = lambda row: not visible_in_family(row, families)
    for row, item in projected_items(db, principal, keep=keep):
        haystack = " ".join(str(item[key] or "") for key in ("model_name", "color_name", "customer_sku"))
        if needle and needle not in normalize_text(haystack).casefold():
            continue
        if category and item["category"] != category or in_stock_only and item["availability"] != "available":
            continue
        matches.append((row, item))
    if sort == "name":
        matches.sort(key=lambda pair: (normalize_text(pair[1]["model_name"]).casefold(),
            normalize_text(pair[1]["color_name"]).casefold(), pair[1]["item_id"]))
    facets = {"categories": sorted({item["category"] for _, item in matches}),
              "colors": sorted({item["color_name"] for _, item in matches})}
    selected = matches[(page - 1) * page_size:page * page_size]
    return {"items": [with_price(db, principal, row, item) for row, item in selected],
        "total": len(matches), "page": page, "page_size": page_size, "facets": facets,
        "catalog_version": principal.access.catalog_version, "mapping_version": principal.access.mapping_version}


def detail(db, principal, public_id):
    # Exact scope is checked before reading price/stock or validating unrelated mappings.
    if not any(row.public_id == str(public_id) for row in authorized_items(db, principal)):
        reject("RESOURCE_NOT_FOUND", "This item is not available.", 404)
    for row, item in projected_items(db, principal):
        if row.public_id == str(public_id):
            return with_price(db, principal, row, item)
    reject("RESOURCE_NOT_FOUND", "This item is not available.", 404)
