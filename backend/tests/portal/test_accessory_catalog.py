"""Customer catalog and image permissions for Thread and Micro Beads."""
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import event, select

from test_family_catalog import (auth_context, catalog, family_catalog, managed, observe,  # noqa: F401
                                 portal_metadata, priced_catalog)
from test_product_images import images  # noqa: F401
from app.core.database import get_db
from app.invoice import accessory_price_service as prices
from app.invoice.models import StdPrice
from app.portal import catalog_service, family_catalog_service as service, family_service
from app.portal import image_service, mapping_service, router
from app.portal.models import CatalogGrant, CatalogItem, ColorSwatch, ProductFamily
from app.portal.schemas import MappingInput


COLORS = (1, 3, 5, 6, 7, 8, 11, 13, 15)
EIGHT = tuple(n for n in COLORS if n != 7)
GROUPS = {
    "thread": {("Nylon",): EIGHT, ("Cotton",): EIGHT},
    "micro_beads": {(pack, size): COLORS if pack == "Bottle" else EIGHT
                    for pack in ("Bottle", "Roll") for size in ("4 mm", "5 mm")},
}
PHOTO = "7:" + "a" * 43


@pytest.fixture
def accessories(family_catalog, monkeypatch):
    ctx, _, principal, *_ = family_catalog
    observe(monkeypatch, {})
    monkeypatch.setattr(prices, "local_mode", lambda: False)
    families, rows = {}, {}
    for spec in family_service.ACCESSORY_FAMILIES:
        family = ProductFamily(site_id=ctx.site.id, status="enabled", **spec)
        ctx.db.add(family)
        ctx.db.flush()
        families[family.code] = family
        # Deliberately reverse both dimensions so ID order cannot produce the default choice.
        for options, numbers in reversed(GROUPS[family.code].items()):
            unit = family.sale_unit or options[0].lower()
            for number in reversed(numbers):
                sku = len(rows) + 1
                color = f"#{number}"
                raw_color = "5mm" if family.code == "micro_beads" else color
                row = CatalogItem(site_id=ctx.site.id, family_id=family.id, option_values_json=list(options),
                    product_kind="accessory", source_namespace="okki:test", product_id="400", sku_id=str(sku),
                    standard_fingerprint=f"{sku:064x}", standard_json={"color": raw_color, "color_key": raw_color,
                        "model_key": "original", "length": "12", "weight": "17g"},
                    display_name=" ".join((family.display_name, *options)), color_name=color,
                    status="published", inventory_unit=unit, sale_unit=unit, conversion_factor=1)
                ctx.db.add(row)
                rows[(*options, number)] = row
    ctx.db.flush()
    ctx.db.add_all(CatalogGrant(access_id=ctx.access.id, catalog_item_id=row.id) for row in rows.values())
    ctx.db.commit()
    return ctx, principal, families, rows


def listings(ctx, principal):
    return {row["code"]: row for row in service.list_families(ctx.db, principal)["items"]}


def swatch(ctx, key, image=PHOTO):
    row = ColorSwatch(site_id=ctx.site.id, color_key=key, color_code="#1", display_name="Swatch label",
                      image_asset_id=image, status="enabled", row_version=1)
    ctx.db.add(row)
    ctx.db.flush()
    return row


def swatch_url(row):
    return f"/api/portal/v1/catalog/swatches/{row.public_id}/image?version=1&size=thumb"


@pytest.mark.parametrize("code,count,units", [("thread", 8, ["piece"]), ("micro_beads", 9, ["bottle", "roll"])])
def test_ordered_groups_preserve_each_color_despite_raw_dimensions(accessories, code, count, units):
    ctx, principal, families, rows = accessories
    entry = listings(ctx, principal)[code]
    detail = service.family_detail(ctx.db, principal, code)
    expected = [(options, f"#{n}") for options, numbers in GROUPS[code].items() for n in numbers]
    assert entry["color_count"] == count and entry["sale_units"] == units
    assert entry["variant_count"] == len(expected) and entry["lengths"] == []
    assert entry["option_axes"] == detail["option_axes"] == families[code].option_axes_json
    assert entry["grades"] == detail["grades"] == [] and detail["grade_labels"] == {}
    assert entry["unit_weight_grams"] is detail["unit_weight_grams"] is None
    assert [(tuple(v["option_values"]), v["color_code"]) for v in detail["variants"]] == expected
    for variant in detail["variants"]:
        assert variant["grade"] is variant["grade_label"] is variant["color_type"] is None
        assert variant["unit_weight_grams"] is None and variant["color_key"] == variant["color_code"][1:]
        assert variant["length"] == variant["length_display"] == variant["weight_display"] == ""
    available = service.family_availability(ctx.db, principal, code)
    assert {v["item_id"] for v in available["items"]} == {
        row.public_id for row in rows.values() if row.family_id == families[code].id}


@pytest.mark.parametrize("code,allowed,axes,count,unit,forbidden", [
    ("micro_beads", ("Bottle",), [["Bottle"], ["4 mm", "5 mm"]], 18, "bottle", ["roll"]),
    ("micro_beads", ("Roll", "5 mm"), [["Roll"], ["5 mm"]], 8, "roll", ["bottle", "4 mm"]),
    ("thread", ("Cotton",), [["Cotton"]], 8, "piece", ["nylon"]),
])
def test_only_granted_options_appear_anywhere(accessories, code, allowed, axes, count, unit, forbidden):
    ctx, principal, families, rows = accessories
    keep = {row.id for key, row in rows.items() if key[:len(allowed)] == allowed}
    for grant in ctx.db.scalars(select(CatalogGrant)):
        if grant.catalog_item_id not in keep:
            grant.status = "disabled"
    ctx.db.commit()
    listing = service.list_families(ctx.db, principal)
    [entry] = listing["items"]
    detail = service.family_detail(ctx.db, principal, code)
    payload = json.dumps([listing, detail]).casefold()
    assert all(word not in payload for word in forbidden)
    assert listing["ungrouped_count"] == 0 and entry["sale_units"] == [unit]
    assert entry["variant_count"] == len(detail["variants"]) == count
    assert entry["color_count"] == (9 if unit == "bottle" else 8)
    assert entry["option_axes"] == detail["option_axes"] == [
        {"label": axis["label"], "values": values}
        for axis, values in zip(families[code].option_axes_json, axes)]


def test_scoped_swatches_aliases_and_hair_contract(accessories, family_catalog):
    ctx, principal, _, rows = accessories
    _, _, _, hair, rose = family_catalog
    hair_one = swatch(ctx, "1")
    thread_one = swatch(ctx, "thread:1")
    nylon, cotton = rows["Nylon", 1], rows["Cotton", 1]
    nylon.image_asset_id = rows["Bottle", "4 mm", 1].image_asset_id = PHOTO
    ctx.db.commit()
    mapping_service.publish(ctx.db, 1, ctx.access.public_id, ctx.access.row_version, MappingInput(
        base_version=0, entries=[{"kind": "color", "source_key": "#1", "display_value": "Midnight"}]))
    ctx.db.commit()
    thread = service.family_detail(ctx.db, principal, "thread")["variants"]
    assert len(thread) == 16
    assert [(v["color_code"], v["color_label"]) for v in thread[:2]] == [("#1", "Midnight"), ("#3", "#3")]
    assert thread[0]["swatch_url"] == swatch_url(thread_one) and thread[8]["swatch_url"] is None
    cotton.image_asset_id = PHOTO
    ctx.db.commit()
    thread = service.family_detail(ctx.db, principal, "thread")["variants"]
    assert thread[0]["swatch_url"] == thread[8]["swatch_url"] == swatch_url(thread_one)
    assert service.family_detail(ctx.db, principal, "micro_beads")["variants"][0]["swatch_url"] is None

    entry = listings(ctx, principal)[hair.code]
    assert entry["option_axes"] is None and entry["lengths"] == ["18", "20"]
    assert entry["variant_count"] == 2 and entry["image_url"] == swatch_url(hair_one)
    detail = service.family_detail(ctx.db, principal, hair.code)
    assert detail["option_axes"] is None and detail["unit_weight_grams"] == "20"
    assert detail["grades"] == entry["grades"] == ["standard", "super"]
    standard, superior = detail["variants"]
    assert (standard["length"], standard["color_label"], standard["color_type"]) == ("18", "Rose Golden", "balayage")
    assert standard["swatch_url"] == swatch_url(rose) and superior["swatch_url"] == swatch_url(hair_one)
    assert superior["grade_label"] == "Super Double Drawn" and superior["unit_price"] == "27.0000"


def test_hair_color_cannot_expose_an_accessory_swatch_prefix(accessories, family_catalog):
    ctx, principal, families, _ = accessories
    _, hair_items, _, hair, rose = family_catalog
    families["thread"].status = "disabled"
    hair_items[0].standard_json = {**hair_items[0].standard_json, "color": "thread:1"}
    swatch(ctx, "thread:1")
    ctx.db.commit()
    assert listings(ctx, principal)[hair.code]["image_url"] == swatch_url(rose)
    variant = service.family_detail(ctx.db, principal, hair.code)["variants"][1]
    assert variant["swatch_url"] is None
    assert variant["color_label"] == hair_items[0].color_name


def test_cover_uses_first_visible_photo_and_never_a_swatch(accessories):
    ctx, principal, families, rows = accessories
    swatch(ctx, "1")
    swatch(ctx, "thread:1")
    ctx.db.commit()
    assert listings(ctx, principal)["thread"]["image_url"] is None
    for key in [("Cotton", 1), ("Nylon", 11), ("Nylon", 8)]:
        rows[key].image_asset_id = PHOTO
    ctx.db.commit()
    assert listings(ctx, principal)["thread"]["image_url"] == catalog_service.item_image_url(rows["Nylon", 8])
    families["thread"].status = "disabled"
    ctx.db.commit()
    assert "thread" not in listings(ctx, principal)
    assert service.list_families(ctx.db, principal)["ungrouped_count"] == 16
    other = catalog_service.list_catalog(ctx.db, principal, ungrouped_only=True)
    assert {v["item_id"] for v in other["items"]} == {
        row.public_id for row in rows.values() if row.family_id == families["thread"].id}


@pytest.mark.asyncio
async def test_image_routes_recheck_scope_and_cover_membership(accessories, images, family_catalog, monkeypatch):
    ctx, principal, families, rows = accessories
    _, _, asset, _, token = images
    reference = image_service.approved_reference(asset, None)
    thread = families["thread"]
    thread.cover_image_asset_id = reference
    thread_one, hair_one = swatch(ctx, "thread:1", reference), swatch(ctx, "1", reference)
    nylon = rows["Nylon", 1]
    nylon.image_asset_id = rows["Bottle", "4 mm", 1].image_asset_id = reference
    ctx.db.commit()
    cover = listings(ctx, principal)["thread"]["image_url"]
    assert cover == f"/api/portal/v1/catalog/families/thread/image?version={thread.row_version}"
    path = swatch_url(thread_one)
    ctx.settings.PORTAL_TRUSTED_PROXY_IPS = ["127.0.0.1"]
    monkeypatch.setattr(router, "get_settings", lambda: ctx.settings)
    app = FastAPI()
    app.include_router(router.router, prefix="/api/portal/v1")
    app.dependency_overrides[get_db] = lambda: ctx.db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ctx.settings.PORTAL_ORIGIN,
            headers={"X-Real-IP": "203.0.113.1"}, cookies={"__Host-portal_session": token}) as client:
        assert (await client.get(cover)).status_code == 200
        assert (await client.get(path)).status_code == 200
        assert (await client.get(swatch_url(hair_one))).status_code == 200
        hair = family_catalog[1][0]
        hair.status = "draft"
        ctx.db.commit()
        assert (await client.get(swatch_url(hair_one))).status_code == 404
        nylon.image_asset_id = None
        ctx.db.commit()
        assert (await client.get(path)).status_code == 404
        nylon.image_asset_id = reference
        nylon.status = "draft"
        ctx.db.commit()
        assert (await client.get(path)).status_code == 404
        nylon.status = "published"
        thread.status = "disabled"
        ctx.db.commit()
        assert (await client.get(path)).status_code == 404
        thread.status = "enabled"
        ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == nylon.id)).status = "disabled"
        ctx.db.commit()
        assert (await client.get(path)).status_code == 404
        assert (await client.get(cover)).status_code == 200
        thread_ids = {row.id for row in rows.values() if row.family_id == thread.id}
        for grant in ctx.db.scalars(select(CatalogGrant).where(CatalogGrant.catalog_item_id.in_(thread_ids))):
            grant.status = "disabled"
        ctx.db.commit()
        # A granted bead with the same shade and a photo cannot authorize Thread.
        assert (await client.get(path)).status_code == 404
        assert (await client.get(cover)).status_code == 404
        # A family ID alone is insufficient while the item's options are SQL NULL.
        nylon.option_values_json = None
        ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == nylon.id)).status = "enabled"
        ctx.db.commit()
        assert "thread" not in listings(ctx, principal)
        assert (await client.get(path)).status_code == 404
        assert (await client.get(cover)).status_code == 404


def test_batched_prices_missing_price_unknown_inventory_and_browse_only(accessories, monkeypatch):
    ctx, principal, _, rows = accessories
    priced = rows["Bottle", "4 mm", 1]
    ctx.db.add(StdPrice(id=2, product_kind="accessory", product_id=400, sku_id=int(priced.sku_id),
                        price=Decimal("10"), currency="USD"))
    ctx.db.commit()
    monkeypatch.setattr(prices, "_catalog_columns", lambda db: ({"product_name"}, set()))
    monkeypatch.setattr(prices.product_service, "_schema", lambda: "main")

    def source(db, statement, params, *, operation):
        assert params["pairs"] == [(400, int(priced.sku_id))]
        return SimpleNamespace(mappings=lambda: [{"product_id": 400, "sku_id": int(priced.sku_id),
            "accessory_name": "Test Beads", "accessory_model": "Test Model", "accessory_color": "#1"}])

    monkeypatch.setattr(prices, "_execute_catalog", source)
    queries = []

    def record(conn, cursor, statement, *args):
        if any(name in statement for name in ("ark_std_prices", "ark_price_color_types", "ark_customer_price_rules")):
            queries.append(statement)

    engine = ctx.db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        variants = service.family_detail(ctx.db, principal, "micro_beads")["variants"]
        assert len(variants) == 34 and len(queries) <= 3
        assert variants[0]["unit_price"] == "9.0000" and variants[0]["price_status"] == "available"
        assert all(v["price_status"] == "unavailable" and v["unit_price"] is None for v in variants[1:])
        assert all(v["availability"] == "unknown" and v["max_order_qty"] is None for v in variants)
        ctx.access.can_order = ctx.access.can_view_price = False
        queries.clear()
        variants = service.family_detail(ctx.db, principal, "micro_beads")["variants"]
        assert len(variants) == 34 and not queries
        assert all(not {"unit_price", "price_status", "max_order_qty"} & v.keys() for v in variants)
    finally:
        event.remove(engine, "before_cursor_execute", record)
