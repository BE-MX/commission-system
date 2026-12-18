"""Customer view of granted SKUs grouped by hair grades or accessory options.

Built entirely on catalog_service.projected_items, so authorization, customer
aliases, pricing and fail-closed inventory are identical to the flat catalog.
"""
import re

from sqlalchemy import select

from app.portal.browse_pricing import BrowsePrices
from app.portal import catalog_service, video_delivery
from app.portal.errors import reject
from app.portal.family_service import color_key, scoped_color_key, split_color_key
from app.portal.item_attributes import spec_fields, standard_color
from app.portal.models import ColorSwatch, ProductFamily

GRADE_ORDER = {"standard": 0, "super": 1, "ultra": 2}
GRADE_LABELS = {"standard": "Standard Double Drawn", "super": "Super Double Drawn", "ultra": "Ultra Double Drawn"}
COLOR_TYPES = ("solid", "piano", "ombre", "balayage")


def _swatches(db, principal, family_code=None):
    query = select(ColorSwatch).where(ColorSwatch.site_id == principal.site.id, ColorSwatch.status == "enabled")
    if family_code is not None:
        query = query.where(ColorSwatch.color_key.startswith(f"{family_code}:", autoescape=True))
        return {row.color_key: row for row in db.scalars(query)}
    # Raw hair codes can contain colons. Exclude only registered accessory prefixes, even when disabled.
    codes = set(db.scalars(select(ProductFamily.code).where(
        ProductFamily.site_id == principal.site.id, ProductFamily.option_axes_json.is_not(None))))
    return {row.color_key: row for row in db.scalars(query) if split_color_key(row.color_key, codes)[0] is None}


def _swatch_url(swatch):
    if swatch is None or not swatch.image_asset_id:
        return None
    return f"/api/portal/v1/catalog/swatches/{swatch.public_id}/image?version={swatch.row_version}&size=thumb"


def _length_key(value):
    match = re.match(r"\s*(\d+(?:\.\d+)?)", str(value or ""))
    return (0, float(match.group(1)), "") if match else (1, 0.0, str(value or ""))


def _visible_axes(axes, items):
    if axes is None:
        return None
    result = []
    for index, axis in enumerate(axes):
        used = {row.option_values_json[index] for row in items}
        result.append({"label": axis["label"], "values": [value for value in axis["values"] if value in used]})
    return result


def _option_key(family, row):
    positions = tuple(axis["values"].index(value)
                      for axis, value in zip(family.option_axes_json, row.option_values_json, strict=True))
    return positions, _length_key(color_key(standard_color(row))), row.public_id


def _family_head(family, items):
    weight = family.unit_weight_grams
    return {"code": family.code, "display_name": family.display_name, "sale_unit": family.sale_unit,
            "unit_weight_grams": format(weight.normalize(), "f") if weight is not None else None,
            "option_axes": _visible_axes(family.option_axes_json, items),
            "min_order_qty": family.min_qty, "step_qty": family.step_qty}


def list_families(db, principal):
    principal.require("catalog")
    families = catalog_service.enabled_families(db, principal)
    rows = catalog_service.authorized_items(db, principal)
    members, ungrouped = {}, []
    for row in rows:
        if catalog_service.visible_in_family(row, families):
            members.setdefault(row.family_id, []).append(row)
        else:
            ungrouped.append(row)
    swatches = None
    result = []
    for family in sorted(families.values(), key=lambda value: (value.sort_order, value.id)):
        items = members.get(family.id)
        if not items:
            continue
        if family.option_axes_json is not None:
            items.sort(key=lambda row: _option_key(family, row))
            attributes = {"grades": [], "lengths": [],
                          "sale_units": list(dict.fromkeys(row.sale_unit for row in items)),
                          "color_count": len({color_key(standard_color(row)) for row in items})}
        else:
            attributes = {
                "grades": [grade for grade in sorted(family.allowed_grades, key=GRADE_ORDER.get)
                           if any(row.grade == grade for row in items)],
                "lengths": sorted({str(spec_fields(row)["length"] or "") for row in items} - {""}, key=_length_key)}
        cover = next(filter(None, (catalog_service.item_image_url(row) for row in items)), None)
        if cover is None and family.option_axes_json is None:
            if swatches is None:
                swatches = _swatches(db, principal)
            cover = next(filter(None, (_swatch_url(swatches.get(color_key(standard_color(row))))
                                       for row in items)), None)
        imagery = {"image_url": cover}
        if family.cover_image_asset_id:
            imagery = {"image_url": f"/api/portal/v1/catalog/families/{family.code}/image?version={family.row_version}",
                       "fallback_image_url": cover}
        result.append({**_family_head(family, items), **imagery, **attributes, "variant_count": len(items)})
    ungrouped_cover = next(filter(None, (catalog_service.item_image_url(row) for row in ungrouped)), None)
    return {"items": result, "ungrouped_count": len(ungrouped), "ungrouped_image_url": ungrouped_cover,
            "catalog_version": principal.access.catalog_version}


def _family_or_404(db, principal, code):
    family = db.scalar(select(ProductFamily).where(ProductFamily.site_id == principal.site.id,
        ProductFamily.code == code, ProductFamily.status == "enabled"))
    if family is None:
        reject("RESOURCE_NOT_FOUND", "This product is not available.", 404)
    return family


def family_detail(db, principal, code):
    family = _family_or_404(db, principal, code)
    families = {family.id: family}
    projected = catalog_service.projected_items(db, principal,
        keep=lambda row: catalog_service.visible_in_family(row, families))
    if not projected:
        reject("RESOURCE_NOT_FOUND", "This product is not available.", 404)
    accessory = family.option_axes_json is not None
    swatches = _swatches(db, principal, family.code if accessory else None)
    color_types, variants = {}, []
    items = [row for row, _ in projected]
    videos = {} if accessory else video_delivery.family_urls(db, principal, family, items)
    head = _family_head(family, items)
    browse = BrowsePrices(db, principal.access, items)
    if accessory:
        projected.sort(key=lambda pair: _option_key(family, pair[0]))
    for row, item in projected:
        color = standard_color(row)
        key = color_key(color)
        catalog_service.with_price(db, principal, row, item, browse=browse)
        if accessory:
            swatch = swatches.get(scoped_color_key(family.code, color)) if row.image_asset_id else None
            variants.append({**item, "option_values": row.option_values_json, "grade": None, "grade_label": None,
                "length": "", "color_key": key, "color_code": color, "color_label": item["color_name"],
                "color_type": None, "swatch_url": _swatch_url(swatch), "unit_weight_grams": None})
            continue
        swatch = swatches.get(key)
        video_url, video_poster_url, video_key = videos.get((row.grade, key), (None, None, None))
        if key not in color_types:
            resolved = browse.color_type(color or "")
            color_types[key] = resolved if resolved in COLOR_TYPES else None
        variants.append({**item, "grade": row.grade, "grade_label": GRADE_LABELS[row.grade],
            "length": str(spec_fields(row)["length"] or item["length_display"]), "color_key": key,
            "color_code": swatch.color_code if swatch else item["color_name"],
            "color_label": (swatch.display_name if swatch and swatch.display_name else item["color_name"]),
            "color_type": color_types[key], "swatch_url": _swatch_url(swatch),
            "video_url": video_url, "video_poster_url": video_poster_url, "video_key": video_key,
            "unit_weight_grams": head["unit_weight_grams"]})
    if not accessory:
        variants.sort(key=lambda value: (GRADE_ORDER[value["grade"]], _length_key(value["length"]),
                                         COLOR_TYPES.index(value["color_type"]) if value["color_type"] else 9,
                                         value["color_code"], value["item_id"]))
    return {**head, "grades": [grade for grade in GRADE_ORDER if any(v["grade"] == grade for v in variants)],
            "grade_labels": {} if accessory else GRADE_LABELS, "variants": variants,
            "catalog_version": principal.access.catalog_version, "mapping_version": principal.access.mapping_version}


def family_availability(db, principal, code):
    """Stock-only refresh for polling: no price resolution, same validation path."""
    family = _family_or_404(db, principal, code)
    families = {family.id: family}
    projected = catalog_service.projected_items(db, principal,
        keep=lambda row: catalog_service.visible_in_family(row, families))
    fields = ("item_id", "availability", "stock_display", "inventory_observed_at", "max_order_qty")
    return {"items": [{field: item[field] for field in fields if field in item}
                      for _, item in projected],
            "catalog_version": principal.access.catalog_version}
