from datetime import datetime, timezone
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, select, text

from app.auth.dependencies import get_current_user
from app.core import time
from app.core.database import get_db
from app.invoice.models import CustomerPriceRule, StdPrice
from app.portal import access_policy, admin_router, admin_service as admin, catalog_access_service as catalog_service
from app.portal import customer_notes_service as notes, customer_settings_service as settings
from app.portal.errors import PortalError
from app.portal.models import CatalogGrant, ProductFamily
from app.portal.schemas import CustomerCatalogUpdate, CustomerNoteInput, CustomerPricesInput
from test_admin_service import managed, portal_metadata
from test_auth_service import auth_context
from test_mapping_service import catalog


def test_customer_notes_migration_adds_tables_and_leaves_old_price_time_unknown():
    path = Path(__file__).resolve().parents[2] / "alembic/versions/291_portal_customer_notes.py"
    spec = spec_from_file_location("portal_notes_migration", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE ark_users (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE ark_order_portal_customer_access (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE ark_order_portal_catalog_grants (id INTEGER PRIMARY KEY, unit_price NUMERIC)"))
        connection.execute(text("INSERT INTO ark_order_portal_catalog_grants VALUES (1, 112.25)"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        schema = inspect(connection)
        assert {"ark_order_portal_customer_notes", "ark_order_portal_customer_note_revisions"} <= set(schema.get_table_names())
        assert connection.execute(text("SELECT unit_price, unit_price_set_at FROM ark_order_portal_catalog_grants")).one() == (112.25, None)
        assert schema.get_unique_constraints("ark_order_portal_customer_note_revisions")[0]["column_names"] == ["note_id", "note_version"]
    engine.dispose()


def grant_for(ctx, item):
    return ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == item.id))


@pytest.fixture
def configured(catalog):
    ctx, items = catalog
    family = ProductFamily(site_id=ctx.site.id, code="invisible", display_name="Invisible Tape Hair",
                           sale_unit="pack", unit_weight_grams=20, min_qty=1, step_qty=1,
                           out_of_stock_below=0, allowed_grades=["standard"], status="disabled")
    ctx.db.add(family)
    ctx.db.flush()
    items[0].family_id, items[0].grade = family.id, "standard"
    for item in items:
        item.standard_json = {**item.standard_json, "product_display": "Standard Straight",
                              "price_unit": "20g", "color": "1B"}
    grant_for(ctx, items[0]).unit_price = Decimal("105")
    matrix = StdPrice(product_kind="hair", price=100, currency="USD", series_grade="Standard Straight",
                      length="20", weight_unit="20g", color_type="solid")
    ctx.db.add(matrix)
    ctx.db.commit()
    return ctx, items, matrix


def test_list_reads_matrix_once_counts_rule_fallback_and_keeps_rates_in_detail(configured):
    ctx, items, matrix = configured
    reads = []
    engine = ctx.db.get_bind()

    def record(_conn, _cursor, statement, *_args):
        if statement.lstrip().startswith("SELECT") and "FROM ark_std_prices" in statement:
            reads.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        row = admin.list_customers(ctx.db, 1)["items"][0]
        assert len(reads) == 1
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert row["catalog_summary"]["visible_count"] == 2
    assert [group["code"] for group in row["catalog_summary"]["families"]] == ["invisible", None]
    assert row["price_summary"]["specific_count"] == 1
    assert row["price_summary"]["missing_specific_count"] == 1
    assert "markup" not in row["price_summary"] and "rule" not in row["price_summary"]
    detail = admin.customer_detail(ctx.db, 1, ctx.access.public_id)
    assert detail["price_summary"]["markup"] == {"typical": 5, "min": 5, "max": 5}
    rule = CustomerPriceRule(customer_id=ctx.access.okki_company_id, adjust_type="fixed", adjust_value=2)
    ctx.db.add(rule)
    matrix.price = 105
    ctx.db.commit()
    detail = admin.customer_detail(ctx.db, 1, ctx.access.public_id)
    assert detail["price_summary"]["markup"]["typical"] == 0
    assert detail["price_summary"]["rule"] == {"type": "fixed", "value": 2}
    assert detail["price_summary"]["missing_specific_count"] == 0
    assert admin.list_customers(ctx.db, 2)["items"] == []


def test_workspace_withdrawn_and_retained_price_follow_existing_write_contract(configured, monkeypatch):
    ctx, items, _ = configured
    access_id = ctx.access.public_id
    old = grant_for(ctx, items[0])
    now = datetime(2026, 12, 4, 0, 0)
    monkeypatch.setattr(settings, "beijing_now", lambda: now)
    settings.update_prices(ctx.db, 1, access_id, ctx.access.row_version, CustomerPricesInput(
        items=[{"item_id": items[0].public_id, "unit_price": "112.0000"}]))
    ctx.db.commit()
    price_date = admin.customer_detail(ctx.db, 1, access_id)["prices_updated_at"]
    items[1].status = "disabled"
    ctx.db.commit()

    def grant_items(values):
        return CustomerCatalogUpdate(catalog_item_ids=[item.public_id for item in values], reason="Review")

    catalog_service.update_catalog(ctx.db, 1, access_id, ctx.access.row_version, grant_items(items[1:]))
    ctx.db.commit()
    read_only = catalog_service.get_workspace(ctx.db, 1, access_id)
    assert read_only["can_manage"] is False and not any(row["has_retained_price"] for row in read_only["items"])
    monkeypatch.setattr(admin, "employee_principal", lambda _db, uid, _perm: {
        "id": uid, "roles": ["sales"], "permissions": {"portal_access:read", "portal_access:admin"}})
    workspace = catalog_service.get_workspace(ctx.db, 1, access_id)
    published = next(row for row in workspace["items"] if row["id"] == items[0].public_id)
    assert published["has_retained_price"] and published["retained_price_markup"] == 12
    assert published["retained_price_set_at"] == now
    assert workspace["families"][0]["status"] == "disabled"
    assert workspace["families"][0]["cells"]["standard"] == {"granted": 0, "total": 1}
    assert any(row["status"] == "disabled" and row["granted"] for row in workspace["items"])
    with pytest.raises(PortalError, match="记录不存在"):
        catalog_service.get_workspace(ctx.db, 2, access_id)
    ctx.db.rollback()
    catalog_service.update_catalog(ctx.db, 1, access_id, ctx.access.row_version, grant_items(items))
    ctx.db.commit()
    assert old.status == "enabled" and old.unit_price == 112 and old.unit_price_set_at == now
    detail = admin.customer_detail(ctx.db, 1, access_id)
    assert detail["prices_updated_at"] == price_date and detail["grants_updated_at"] is not None
    assert detail["catalog_summary"]["retained_count"] == 1


def test_notes_history_scope_version_and_beijing_midnight(managed, monkeypatch):
    ctx = managed
    db, uid, access_id = ctx.db, 1, ctx.access.public_id
    first = notes.create(db, uid, access_id, CustomerNoteInput(content="  原有约定  "))
    newest = notes.create(db, uid, access_id, CustomerNoteInput(content="只发送合并报价"))
    db.commit()
    assert admin.list_customers(db, uid)["items"][0]["note_summary"]["latest"]["id"] == newest["id"]
    result = notes.change(db, uid, access_id, newest["id"], 1, body=CustomerNoteInput(content="周五发送"))
    db.commit()
    assert notes.history(db, uid, access_id, newest["id"])["items"][0]["content"] == "只发送合并报价"
    for wrong_actor, wrong_note, wrong_version, status in (
        (2, newest["id"], 2, 404), (3, newest["id"], 2, 403), (1, uuid4(), 2, 404), (1, newest["id"], 1, 409),
    ):
        with pytest.raises(PortalError) as caught:
            notes.change(db, wrong_actor, access_id, wrong_note, wrong_version)
        assert caught.value.status == status
        db.rollback()
    class UtcHostClock(datetime):
        @classmethod
        def now(cls, tz=None):
            instant = datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(time, "datetime", UtcHostClock)
    notes.change(db, uid, access_id, newest["id"], result["row_version"])
    db.commit()
    assert admin.list_customers(db, uid)["items"][0]["note_summary"]["latest"]["id"] == first["id"]
    withdrawn = admin.customer_detail(db, uid, access_id)["notes"][0]
    assert withdrawn["content"] == "周五发送" and withdrawn["status"] == "revoked"
    assert withdrawn["revoked_at"] == datetime(2026, 12, 5, 0, 0)
    assert withdrawn["updated_at"] != withdrawn["revoked_at"]
    assert notes.history(db, uid, access_id, newest["id"])["items"]


def test_note_http_reloads_read_and_admin_permissions(managed, monkeypatch):
    ctx = managed
    app = FastAPI()
    app.include_router(admin_router.router, prefix="/api/portal/admin/v1")
    app.dependency_overrides[get_db] = lambda: ctx.db

    def current_user(x_test_actor: int = Header(default=1)):
        return {"sub": str(x_test_actor), "roles": ["super_admin"]}

    app.dependency_overrides[get_current_user] = current_user
    grants = {"portal_access:read"}
    monkeypatch.setattr(admin, "employee_principal", access_policy.employee_principal)
    monkeypatch.setattr(access_policy, "get_live_user_authorization", lambda _db, _uid: (["sales"], grants))
    path = f"/api/portal/admin/v1/customers/{ctx.access.public_id}"
    with TestClient(app) as client:
        assert client.get(f"{path}/catalog/workspace").json()["data"]["can_manage"] is False
        assert client.post(f"{path}/notes", json={"content": "交接"}).status_code == 403
        grants.add("portal_access:admin")
        created = client.post(f"{path}/notes", json={"content": "交接"})
        assert created.status_code == 201
        note = f"{path}/notes/{created.json()['data']['id']}"
        assert client.patch(note, json={"content": "无版本"}).status_code == 428
        assert client.patch(note, json={"content": "新约定"}, headers={"If-Match": '"1"'}).status_code == 200
        grants.remove("portal_access:admin")
        history = client.get(f"{note}/history")
        assert history.json()["data"]["items"][0]["content"] == "交接"
        assert history.headers["Cache-Control"] == "private, no-store"
        assert client.post(f"{note}/revoke", json={}, headers={"If-Match": '"2"'}).status_code == 403
        assert client.get(f"{note}/history", headers={"X-Test-Actor": "2"}).status_code == 404
