from decimal import Decimal

import pytest
from sqlalchemy import select

from test_auto_fees import (auth_context, catalog, fees, managed, portal_metadata,  # noqa: F401
                            priced_catalog, quoting, submit)
from test_quotes import body
from app.core.time import beijing_now
from app.invoice import accessory_price_service
from app.invoice.models import PriceColorType
from app.portal import (customer_config_service, customer_price_service, family_service,
                        pi_pdf, quote_service, reorder_service, sku_source)
from app.portal.errors import PortalError
from app.portal.inventory import InventoryObservation
from app.portal.models import CatalogGrant, CatalogItem, ProductFamily, RequestLine
from app.portal.schemas import ReorderInput


@pytest.fixture
def commerce(fees, monkeypatch):
    ctx = fees
    families = {spec["code"]: ProductFamily(site_id=ctx.site.id, status="enabled", **spec)
                for spec in family_service.ACCESSORY_FAMILIES}
    ctx.db.add_all(families.values())
    ctx.db.flush()
    sources = {}
    for number, code, name, options, unit, granted in (
        (301, "micro_beads", "Micro Beads - 5mm Roll", ["Roll", "5 mm"], "roll", True),
        (302, "micro_beads", "Micro Beads - 4mm Bottle", ["Bottle", "4 mm"], "bottle", False),
        (303, "thread", "Thread - Cotton", ["Cotton"], "piece", True),
    ):
        source = {
            "product_id": str(number), "sku_id": "1", "product_kind": "accessory",
            "source_namespace": "okki:test", "standard_fingerprint": f"{number:064x}",
            "standard_json": {"model_key": "raw", "color_key": "5mm", "color": "5mm",
                              "length": "12", "weight": "17g"},
        }
        sources[str(number)] = source
        item = CatalogItem(site_id=ctx.site.id, family_id=families[code].id, option_values_json=options,
                           display_name=name, color_name="#6", sale_unit=unit, inventory_unit=unit,
                           conversion_factor=Decimal("1"), status="published", **source)
        ctx.db.add(item)
        ctx.db.flush()
        if granted:
            ctx.db.add(CatalogGrant(access_id=ctx.access.id, catalog_item_id=item.id))
        ctx.observations[item.public_id] = InventoryObservation(Decimal("200"), unit, beijing_now(), "test")
        if unit == "roll":
            ctx.roll = item
    ctx.db.commit()

    load = sku_source.load_snapshot

    def snapshot(db, **kwargs):
        if kwargs["product_kind"] == "accessory":
            return sources[kwargs["product_id"]]
        return load(db, **kwargs)

    monkeypatch.setattr(sku_source, "load_snapshot", snapshot)
    price = {"standard_price": Decimal("10"), "customer_price": Decimal("9"), "currency": "USD"}
    monkeypatch.setattr(accessory_price_service, "resolve_configured_price", lambda *a, **kw: price)
    monkeypatch.setattr(accessory_price_service, "load_configured_prices",
                        lambda db, pairs, **kw: {pair: price for pair in pairs})
    return ctx


def quote(ctx, *items):
    request = body(ctx, items=[{"item_id": item.public_id, "quantity": 3} for item in items])
    result = quote_service.create(ctx.db, ctx.session_token, ctx.session_csrf, request)
    ctx.db.commit()
    return result


@pytest.mark.parametrize("mixed,unit", [(False, "roll"), (True, "roll"), (False, "g")])
def test_unknown_weight_requires_manual_shipping(commerce, mixed, unit):
    ctx = commerce
    ctx.roll.inventory_unit = unit
    ctx.db.commit()
    ctx.observations[ctx.roll.public_id] = InventoryObservation(Decimal("200"), unit, beijing_now(), "test")
    result = quote(ctx, ctx.items[0], ctx.roll) if mixed else quote(ctx, ctx.roll)
    weights = {row["item_id"]: row["unit_weight_grams"] for row in result["items"]}
    assert weights[ctx.roll.public_id] is None
    if mixed:
        assert weights[ctx.items[0].public_id] == "20"
    estimate = result["fee_estimate"]
    assert (estimate["status"], estimate["reason"], estimate["weight_grams"]) == ("manual", "unknown_weight", None)
    assert "shipping_amount" not in estimate
    assert result["fees_confirmed_on_submit"] is False


def test_hair_only_quote_keeps_automatic_shipping(commerce):
    result = quote(commerce, *commerce.items)
    estimate = result["fee_estimate"]
    assert (estimate["status"], estimate["weight_grams"], estimate["shipping_amount"]) == ("confirmed", "120", "40.00")
    assert result["fees_confirmed_on_submit"] is True


@pytest.mark.parametrize("action", ["cart", "quote"])
@pytest.mark.parametrize("catalog_unit", ["roll", ""])
def test_missing_inventory_unit_blocks_purchase(commerce, action, catalog_unit):
    ctx = commerce
    ctx.roll.inventory_unit = catalog_unit
    ctx.db.commit()
    ctx.observations[ctx.roll.public_id] = InventoryObservation(Decimal("200"), "", beijing_now(), "test")
    request = body(ctx, items=[{"item_id": ctx.roll.public_id, "quantity": 3}])
    with pytest.raises(PortalError) as caught:
        if action == "cart":
            quote_service.validate_cart_quantity(ctx.db, ctx.session_token, ctx.session_csrf, request.items[0])
        else:
            quote_service.create(ctx.db, ctx.session_token, ctx.session_csrf, request)
    assert (caught.value.status, caught.value.code) == (503, "INVENTORY_UNAVAILABLE")


def test_grants_and_price_workbench_separate_accessory_families(commerce):
    ctx = commerce
    ctx.db.add(PriceColorType(color_code="6", color_type="piano"))
    ctx.db.commit()
    grants = customer_config_service.workspace(ctx.db, ctx.access, can_manage=True)
    prices = customer_price_service.price_view(ctx.db, ctx.access, can_manage=True)
    summary = customer_config_service.summarize(ctx.db, [ctx.access])[ctx.access.id]["catalog_summary"]
    assert (summary["granted_count"], summary["visible_count"], summary["published_total"]) == (4, 4, 5)
    for view in (grants, prices, summary):
        groups = {group["code"]: group for group in view["families"]}
        assert set(groups) == {"thread", "micro_beads", None}
        assert groups["thread"]["cells"] == {"unclassified": {"total": 1, "granted": 1}}
        assert groups["micro_beads"]["cells"] == {
            "unclassified": {"total": 2 if view is grants else 1, "granted": 1}}
        assert groups[None]["cells"] == {"unclassified": {"total": 2, "granted": 2}}
    expected = {
        "Thread - Cotton": ("thread", "Thread", ["Cotton"]),
        "Micro Beads - 5mm Roll": ("micro_beads", "Micro Beads", ["Roll", "5 mm"]),
    }
    all_items = {**expected, "Micro Beads - 4mm Bottle": ("micro_beads", "Micro Beads", ["Bottle", "4 mm"])}
    for view, visible in ((prices, expected), (grants, all_items)):
        rows = {row["model_name"]: row for row in view["items"] if row["family_code"] is not None}
        assert rows.keys() == visible.keys()
        for name, row in rows.items():
            assert (row["family_code"], row["family_name"], row["option_values"]) == visible[name]
            assert (row["grade"], row["length"], row["weight"]) == (None, "", "")
            assert row["color_type"] == "P色"


def test_price_review_keeps_hair_with_invalid_source_metadata(priced_catalog):
    ctx, items, _ = priced_catalog
    items[0].standard_json = ["legacy"]
    ctx.db.commit()
    view = customer_price_service.price_view(ctx.db, ctx.access, can_manage=True)
    row = next(row for row in view["items"] if row["id"] == items[0].public_id)
    assert (row["quote_source"], row["quote_reason"]) == ("unavailable", "standard")
    assert row["length"] is row["weight"] is None
    assert row["color_name"] == items[0].color_name


@pytest.mark.parametrize("items,product_label,weight_label,grams", [
    ([{"unit_weight_grams": "20", "quantity": 3}, {"unit_weight_grams": "2.5", "quantity": 10}],
     "Hair cost", "Total weight", Decimal("85")),
    ([{"unit_weight_grams": None, "quantity": 4}, {"unit_weight_grams": "20", "quantity": 3}],
     "Products", "Total weight (weighed items only)", Decimal("60")),
    ([{"unit_weight_grams": None, "quantity": 4}], "Products", None, None),
    ([{"quantity": 3}], "Products", None, None),
])
def test_pi_weight_summary(items, product_label, weight_label, grams):
    assert pi_pdf._weight_summary(items) == (product_label, weight_label, grams)


def test_submitted_beads_snapshot_and_reorder(commerce):
    ctx = commerce
    receipt = submit(ctx, quote(ctx, ctx.roll))
    assert receipt["status"] == "submitted"
    line = ctx.db.scalars(select(RequestLine)).one()
    display = line.customer_display_json
    assert (display["model_name"], display["color_name"], display["length"], display["weight"]) == (
        "Micro Beads - 5mm Roll", "#6", "", "")
    assert line.unit_weight_grams is None
    fresh = reorder_service.create_quote(ctx.db, ctx.session_token, ctx.session_csrf,
                                         receipt["request_id"], ReorderInput())
    assert fresh["reorder"]["changes"] == []
    assert fresh["items"][0]["display_snapshot"] == display
    assert fresh["fee_estimate"]["reason"] == "unknown_weight"
