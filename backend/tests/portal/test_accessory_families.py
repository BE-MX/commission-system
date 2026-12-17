from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy import select

from test_catalog_families import (auth_context, families, family, imported, managed,  # noqa: F401
                                   portal_metadata, source, update)
from test_mapping_service import catalog  # noqa: F401
from app.auth.dependencies import get_current_user
from app.core.database import get_db
from app.core.time import beijing_now
from app.portal import catalog_admin_service as admin, family_service as service, mapping_service as mapping
from app.portal import catalog_access_service, item_attributes, onboarding_service, product_traits, proposal_preview_service
from app.portal.admin_router import router
from app.portal.errors import PortalError
from app.portal.models import AuditEvent, CatalogItem, Quote
from app.portal.schemas import FamilyAssign, MappingInput, SwatchUpdate


@pytest.fixture
def accessories(families):
    service.seed_defaults(families.db, 1, "add accessories",
                          specs=(*service.DEFAULT_FAMILIES, *service.ACCESSORY_FAMILIES))
    families.db.commit()
    return families


def client(ctx):
    app = FastAPI()
    app.include_router(router, prefix="/api/portal/admin/v1")
    app.dependency_overrides[get_db] = lambda: ctx.db
    app.dependency_overrides[get_current_user] = lambda: {"sub": "1"}
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/portal/admin/v1/")


def item(ctx, name, color="#1", unit="piece", kind="accessory", status="draft"):
    row = CatalogItem(site_id=ctx.site.id, product_kind=kind, source_namespace="okki:test",
        product_id="400", sku_id=uuid4().hex, standard_fingerprint="a" * 64,
        standard_json={"model_key": "original", "color_key": "5mm", "color": "5mm",
                       "length": "12", "weight": "17g"},
        display_name=name, color_name=color, status=status, inventory_unit=unit, sale_unit=unit,
        conversion_factor=1, min_qty=4, step_qty=2, safety_buffer=7)
    ctx.db.add(row)
    ctx.db.commit()
    return row


def assign(ctx, rows, code, options=None, grade=None):
    body = FamilyAssign(item_ids=[row.public_id for row in rows], family_code=code,
                        grade=grade, option_values=options, reason="classify")
    result = service.assign_items(ctx.db, 1, body)
    ctx.db.commit()
    return result


@pytest.mark.asyncio
async def test_http_defaults_extend_seven_and_keep_customized_accessory(families):
    ctx = families
    assert len(service.list_families(ctx.db, 1)["items"]) == 7
    async with client(ctx) as api:
        url = "catalog-families/defaults"
        data = (await api.post(url, json={"reason": "initialize"})).json()["data"]
        assert data["created"] == ["thread", "micro_beads"]
        assert len(data["items"]) == 9
        thread, beads = data["items"][-2:]
        assert (thread["sort_order"], beads["sort_order"]) == (80, 90)
        assert (thread["sale_unit"], beads["sale_unit"]) == ("piece", None)
        assert thread["option_axes"] == [{"label": "Material", "values": ["Nylon", "Cotton"]}]
        assert beads["option_axes"] == [{"label": "Packaging", "values": ["Bottle", "Roll"]},
                                        {"label": "Size", "values": ["4 mm", "5 mm"]}]
        assert all(row["status"] == "enabled" for row in (thread, beads))
        payload = {key: thread[key] for key in service.FAMILY_FIELDS}
        payload.update(display_name="Test Thread", allowed_grades=None, unit_weight_grams=None, reason="rename")
        saved = await api.patch("catalog-families/thread", json=payload, headers={"If-Match": '"1"'})
        assert saved.status_code == 200
        again = (await api.post(url, json={"reason": "again"})).json()["data"]
        assert again["created"] == [] and len(again["items"]) == 9
        assert again["items"][-2]["display_name"] == "Test Thread"
        assert again["items"][-2]["allowed_grades"] == []
        assert again["items"][-2]["unit_weight_grams"] is None


def test_all_six_groups_inherit_rules_and_keep_units(accessories):
    ctx = accessories
    groups = [("thread", "piece", ["Nylon"]), ("thread", "piece", ["Cotton"])]
    groups += [("micro_beads", pack.lower(), [pack, size])
               for pack in ("Bottle", "Roll") for size in ("4 mm", "5 mm")]
    for code, unit, options in groups:
        row = item(ctx, " ".join(options), unit=unit, status="published")
        result = assign(ctx, [row], code, options)
        assert result["option_values"] == options and result["grade"] is None
        ctx.db.refresh(row)
        assert row.family_id == family(ctx, code).id and row.grade is None
        assert row.option_values_json == options and row.sale_unit == unit
        assert (row.min_qty, row.step_qty, row.safety_buffer) == (1, 1, 30)
        audit = ctx.db.scalar(select(AuditEvent).where(AuditEvent.object_public_id == row.public_id,
            AuditEvent.action == "catalog_family_assigned"))
        assert audit.safe_diff_json["option_values"] == options
    for code, count in (("thread", 2), ("micro_beads", 4)):
        counts = service.get_family(ctx.db, 1, code)["item_counts"]
        assert counts == {"unclassified": {"total": count, "published": count}}
        listed = admin.list_items(ctx.db, 1, family=code)["items"]
        assert {tuple(row["option_values"]) for row in listed} == {
            tuple(options) for target, _, options in groups if target == code}


@pytest.mark.parametrize("code,options,grade,first_kind,last_kind,last_unit", [
    ("thread", ["Nylon"], None, "accessory", "hair", "piece"),
    ("genius_weft_20g", None, "standard", "hair", "accessory", "piece"),
    ("thread", ["Silk"], None, "accessory", "accessory", "piece"),
    ("micro_beads", ["Roll"], None, "accessory", "accessory", "piece"),
    ("micro_beads", ["5 mm", "Roll"], None, "accessory", "accessory", "piece"),
    ("thread", ["Cotton"], None, "accessory", "accessory", "pack"),
    ("thread", None, "standard", "accessory", "accessory", "piece"),
    ("genius_weft_20g", ["Nylon"], None, "hair", "hair", "piece"),
])
def test_invalid_batch_changes_nothing(accessories, code, options, grade, first_kind, last_kind, last_unit):
    ctx = accessories
    rows = [item(ctx, "First", kind=first_kind), item(ctx, "Last", "#3", last_unit, last_kind)]
    with pytest.raises(PortalError) as error:
        assign(ctx, rows, code, options, grade)
    assert error.value.status == 422
    assert all(row.family_id is None and row.row_version == 1 for row in rows)
    ctx.db.rollback()
    for row in rows:
        assert (row.family_id, row.grade, row.option_values_json, row.safety_buffer) == (None, None, None, 7)


@pytest.mark.parametrize("existing_status", [None, "draft", "disabled"])
def test_same_options_and_normalized_color_conflict(accessories, existing_status):
    ctx = accessories
    first = item(ctx, "Original", status=existing_status or "draft")
    second = item(ctx, "Duplicate", "1")
    rows = [item(ctx, "Valid", "#3"), second]
    if existing_status:
        assign(ctx, [first], "thread", ["Cotton"])
    else:
        rows.append(first)
    with pytest.raises(PortalError) as error:
        assign(ctx, rows, "thread", ["Cotton"])
    assert error.value.status == 422
    assert "Original" in error.value.message and "Duplicate" in error.value.message
    assert all(row.family_id is None for row in rows)
    ctx.db.rollback()
    assert all(row.option_values_json is None and row.row_version == 1 for row in rows)


@pytest.mark.parametrize("code,grade,options", [
    ("thread", "super", ["Cotton"]), (None, None, ["Cotton"]), ("thread", None, []),
    ("thread", None, ["<b>"]), ("thread", None, ["A", "B", "C", "D"]),
])
def test_assignment_shape(code, grade, options):
    with pytest.raises(ValidationError):
        FamilyAssign(item_ids=[uuid4()], family_code=code, grade=grade, option_values=options, reason="test")


@pytest.mark.asyncio
async def test_http_conflict_names_both_items_and_keeps_existing_assignment(accessories):
    ctx = accessories
    first, second = item(ctx, "First"), item(ctx, "Second", "1")
    payload = {"family_code": "thread", "grade": None, "option_values": ["Cotton"], "reason": "classify"}
    async with client(ctx) as api:
        url = "catalog-families/assign"
        response = await api.post(url, json={**payload, "item_ids": [first.public_id]})
        assert response.status_code == 200
        response = await api.post(url, json={**payload, "item_ids": [second.public_id]})
        assert response.status_code == 422
        message = response.json()["message"]
        assert "First" in message and "Second" in message
    ctx.db.rollback()
    assert first.option_values_json == ["Cotton"] and second.family_id is None


def test_unassign_restores_original_dimensions_and_sql_null(accessories):
    ctx = accessories
    row = item(ctx, "Thread")
    assign(ctx, [row], "thread", ["Nylon"])
    assert not product_traits.matches(row, {}, length="12")
    assert not product_traits.matches(row, {}, weight="17")
    assert product_traits.traits(row, SimpleNamespace(label=str))["color_type"] == "#1"
    assign(ctx, [row], None)
    assert ctx.db.scalar(select(CatalogItem.id).where(CatalogItem.id == row.id,
        CatalogItem.option_values_json.is_(None), CatalogItem.grade.is_(None), CatalogItem.family_id.is_(None))) == row.id
    assert item_attributes.spec_fields(row) == {"length": "12", "weight": "17g"}
    assert product_traits.matches(row, {}, length="12", weight="17")
    assert product_traits.traits(row, SimpleNamespace(label=str))["color_type"] == "5mm"


@pytest.mark.asyncio
@pytest.mark.parametrize("code,weight,grades", [
    ("k_tip", None, ["super"]), ("k_tip", "1", None), ("k_tip", None, None),
    ("thread", "1", None), ("thread", None, ["super"]), ("thread", "1", ["super"]),
])
async def test_wrong_family_fields_rejected_without_write(accessories, code, weight, grades):
    ctx = accessories
    before = service.get_family(ctx.db, 1, code)
    payload = {key: before[key] for key in service.FAMILY_FIELDS}
    payload.update(unit_weight_grams=weight, allowed_grades=grades, display_name="Changed", reason="edit")
    async with client(ctx) as api:
        response = await api.patch(f"catalog-families/{code}", json=payload, headers={"If-Match": '"1"'})
        assert response.status_code == 422
    ctx.db.expire_all()
    assert service.get_family(ctx.db, 1, code) == before


def test_edit_rechecks_color_and_only_enforces_fixed_unit(accessories):
    ctx = accessories
    first, second = item(ctx, "First"), item(ctx, "Second", "#3")
    assign(ctx, [first, second], "thread", ["Nylon"])
    for color, unit in (("1", "piece"), ("#3", "roll")):
        with pytest.raises(PortalError) as error:
            admin.update_item(ctx.db, 1, second.public_id, second.row_version,
                              update("draft", display_name="Second", color_name=color, sale_unit=unit))
        assert error.value.status == 422
        if color == "1":
            assert "First" in error.value.message and "Second" in error.value.message
        ctx.db.rollback()
        assert (second.color_name, second.sale_unit) == ("#3", "piece")
    assign(ctx, [second], "micro_beads", ["Roll", "4 mm"])
    edited = admin.update_item(ctx.db, 1, second.public_id, second.row_version,
                               update("draft", color_name="#1", sale_unit="roll"))
    ctx.db.commit()
    assert edited["sale_unit"] == "roll" and edited["color_name"] == "#1"
    assert "option_values" not in edited


@pytest.fixture
def rolls(catalog, accessories):
    ctx, rows = catalog
    for row, shade in zip(rows, ("#1", "#3")):
        row.product_kind = "accessory"
        row.display_name = "Roll  5 mm"
        row.color_name = shade
        row.sale_unit = "roll"
        row.standard_json = {"model_key": "old", "color": "5mm", "color_key": "5mm",
                             "length": "12", "weight": "17g"}
    ctx.db.commit()
    return ctx, rows


def test_roll_sources_and_all_aliases_publish_without_changing_originals(rolls):
    ctx, rows = rolls
    originals = [(dict(row.standard_json), row.standard_fingerprint) for row in rows]
    assign(ctx, rows, "micro_beads", ["Roll", "5 mm"])
    sources = mapping.catalog_sources(ctx.db, ctx.access)
    assert [(source["model_key"], source["color_key"], source["length"], source["weight"])
            for source in sources] == [("Roll 5 mm", "#1", "", ""), ("Roll 5 mm", "#3", "", "")]
    assert len(mapping.current_projection(ctx.db, ctx.access)) == 2
    sku = rows[1].public_id
    body = MappingInput(base_version=0, entries=[
        {"kind": "model", "source_key": "Roll 5 mm", "display_value": "Test Model"},
        {"kind": "color", "source_key": "#1", "display_value": "Night"},
        {"kind": "sku", "source_key": sku, "item_id": sku, "display_value": "Special", "customer_sku": "R-03"},
    ])
    mapping.publish(ctx.db, 1, ctx.access.public_id, ctx.access.row_version, body)
    ctx.db.commit()
    first, second = mapping.current_projection(ctx.db, ctx.access)
    assert (first["model_name"], first["color_name"]) == ("Test Model", "Night")
    assert (second["model_name"], second["customer_sku"]) == ("Special", "R-03")
    assert [(row.standard_json, row.standard_fingerprint) for row in rows] == originals


def test_employee_catalogs_use_assigned_colors_and_dimensions(rolls, monkeypatch):
    ctx, rows = rolls
    assign(ctx, rows, "micro_beads", ["Roll", "5 mm"])
    for result in (onboarding_service.catalog_options(ctx.db, 1), catalog_access_service.view(ctx.db, ctx.access)):
        assert {(row["color_name"], row["length"], row["weight"]) for row in result["items"]} == {
            ("#1", "", ""), ("#3", "", "")}
    assert onboarding_service.catalog_options(ctx.db, 1, filters={"length": "12"})["total"] == 0

    order = SimpleNamespace(public_id=str(uuid4()), row_version=1)
    monkeypatch.setattr(proposal_preview_service, "managed", lambda *args: (ctx.site, ctx.access, order))
    monkeypatch.setattr(proposal_preview_service.proposal_service, "require_proposable", lambda *args: None)
    result = proposal_preview_service.catalog(ctx.db, 1, order.public_id, keyword="#3")
    match, = result["items"]
    assert match["standard"] == {"color": "#3", "length": "", "weight": "", "model": None, "product_display": None}
    assert proposal_preview_service.catalog(ctx.db, 1, order.public_id, keyword="5mm")["total"] == 0


@pytest.mark.parametrize("standard", [
    {"model_key": "old", "color_key": "", "color": "", "length": "", "weight": ""}, {},
])
def test_incomplete_standard_only_allowed_after_assignment(rolls, standard):
    ctx, rows = rolls
    rows[0].standard_json = standard
    ctx.db.commit()
    with pytest.raises(PortalError) as error:
        mapping.catalog_sources(ctx.db, ctx.access)
    assert error.value.status == 503 and error.value.code == "STANDARD_DATA_UNAVAILABLE"
    assign(ctx, rows, "micro_beads", ["Roll", "5 mm"])
    assert mapping.catalog_sources(ctx.db, ctx.access)[0]["color_key"] == "#1"


def test_classified_item_still_requires_a_standard_object(rolls):
    ctx, rows = rolls
    rows[0].standard_json = []
    ctx.db.commit()
    assign(ctx, rows, "micro_beads", ["Roll", "5 mm"])
    with pytest.raises(PortalError) as error:
        mapping.catalog_sources(ctx.db, ctx.access)
    assert error.value.status == 503


def test_unassigned_accessories_keep_all_source_fields_and_distinct_lengths(rolls):
    ctx, rows = rolls
    rows[1].color_name = "#1"
    rows[1].standard_json = {**rows[1].standard_json, "length": "13"}
    ctx.db.commit()
    assert mapping.catalog_sources(ctx.db, ctx.access) == [
        {"item_id": row.public_id, "model_key": "old", "color_key": "5mm", "model_name": "Roll  5 mm",
         "color_name": "#1", "length": length, "weight": "17g", "unit": "roll", "product_kind": "accessory"}
        for row, length in zip(rows, ("12", "13"))]
    assert len(mapping.current_projection(ctx.db, ctx.access)) == 2


def test_missing_option_attribute_and_empty_list_have_distinct_meanings():
    row = SimpleNamespace(standard_json={"color": "old"}, color_name="#3")
    assert not item_attributes.is_option_item(row)
    assert item_attributes.spec_fields(row) == {"length": None, "weight": None}
    row.option_values_json = []
    assert item_attributes.is_option_item(row)
    assert item_attributes.standard_color(row) == "#3"
    assert item_attributes.spec_fields(row) == {"length": "", "weight": ""}


@pytest.mark.asyncio
async def test_scoped_swatches_sync_filter_and_edit_independently(accessories):
    ctx = accessories
    imported(ctx)
    assign(ctx, [item(ctx, "Thread")], "thread", ["Nylon"])
    assign(ctx, [item(ctx, "Beads", unit="roll")], "micro_beads", ["Roll", "5 mm"])
    scopes = {"hair": "1", "thread": "thread:1", "micro_beads": "micro_beads:1"}
    assert service.list_swatches(ctx.db, 1, family="thread")["unregistered_colors"] == ["thread:1"]
    assert set(service.sync_swatches(ctx.db, 1, "register")["created"]) == set(scopes.values())
    ctx.db.commit()
    swatches = {}
    async with client(ctx) as api:
        for scope, key in scopes.items():
            result = (await api.get("color-swatches", params={"family": scope})).json()["data"]
            assert {row["code"]: row["display_name"] for row in result["families"]} == {
                "thread": "Thread", "micro_beads": "Micro Beads"}
            swatch, = result["items"]
            swatches[scope] = swatch
            assert (swatch["color_key"], swatch["color_code"], swatch["item_count"]) == (key, "#1", 1)
            assert swatch["family_code"] == (None if scope == "hair" else scope)
        assert (await api.get("color-swatches", params={"family": "Bad-Code"})).status_code == 422
    body = SwatchUpdate(asset_id=None, keep_image=True, color_code="#1", display_name="Bead Shade",
                        status="enabled", reason="label")
    beads = swatches["micro_beads"]
    saved = service.update_swatch(ctx.db, 1, beads["id"], beads["row_version"], body)
    ctx.db.commit()
    assert saved["family_code"] == "micro_beads"
    with pytest.raises(PortalError) as error:
        service.update_swatch(ctx.db, 1, saved["id"], saved["row_version"], body.model_copy(update={"color_code": "#3"}))
    assert error.value.status == 422
    ctx.db.rollback()
    labels = {row["color_key"]: row["display_name"] for row in service.list_swatches(ctx.db, 1)["items"]}
    assert labels == {"1": None, "thread:1": None, "micro_beads:1": "Bead Shade"}
    assert service.split_color_key("other:1", {"thread", "micro_beads"}) == (None, "other:1")


def test_swatch_length_limit_includes_prefix(accessories):
    ctx = accessories
    fitting = "1" * (64 - len("thread:"))
    rows = [item(ctx, "Fits", "#" + fitting), item(ctx, "Too long", "#" + fitting + "2")]
    assign(ctx, rows, "thread", ["Cotton"])
    assert service.sync_swatches(ctx.db, 1, "register")["created"] == ["thread:" + fitting]


def test_assignment_expires_granted_quote_once_per_customer(rolls):
    ctx, rows = rolls
    quote = Quote(access_id=ctx.access.id, account_id=ctx.account.id, membership_id=ctx.member.id,
        status="valid", expires_at=beijing_now() + timedelta(minutes=15), authority_versions_json={},
        input_hash="a" * 64, result_hash="b" * 64, currency="USD", product_amount="11",
        lines_json=[{"kept": True}], delivery_json={}, payment_terms_snapshot={})
    ctx.db.add(quote)
    ctx.db.commit()
    previous = ctx.access.catalog_version
    impact = assign(ctx, rows, "micro_beads", ["Roll", "5 mm"])
    assert impact["affected_customers"] == impact["expired_quotes"] == 1
    assert quote.status == "expired" and ctx.access.catalog_version == previous + 1
