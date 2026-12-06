from datetime import datetime, timedelta, timezone
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, select, text

from app.auth.dependencies import get_current_user
from app.core import time
from app.core.database import get_db
from app.invoice import accessory_price_service as accessories
from app.invoice.models import CustomerPriceRule, StdPrice
from app.portal import admin_router, admin_service as admin, customer_price_service as service, pricing
from app.portal.errors import PortalError
from app.portal.models import AuditEvent, CatalogGrant, CatalogItem, CatalogPriceChange, OrderRequest, Quote
from app.portal.price_percentage import percentage_price
from app.portal.schemas import CustomerPricesInput
from test_catalog import auth_context, catalog, managed, portal_metadata, priced_catalog
from test_orders import submission, submit
from test_quotes import create, quoting


D = Decimal


def customer_prices(ctx):
    return service.get_prices(ctx.db, 1, ctx.access.public_id)


def line(view, item, value, **options):
    row = next(row for row in view["items"] if row["id"] == item.public_id)
    return {"item_id": item.public_id, "unit_price": value, "basis_hash": row["basis_hash"], **options}


def test_open_requests_returns_unique_sorted_item_ids():
    rows = [("REQ-1", "submitted", 8, "b"), ("REQ-1", "submitted", 8, "a"), ("REQ-1", "submitted", 8, "b")]
    db = SimpleNamespace(execute=lambda _query: rows)
    [request] = service.open_requests(db, SimpleNamespace(id=1))
    assert request["item_ids"] == ["a", "b"]


def save(ctx, view, changes, **options):
    return service.update_prices(ctx.db, 1, ctx.access.public_id, view["row_version"],
                                 CustomerPricesInput(items=changes, **options))


@pytest.mark.parametrize(("base", "rate", "amount"), [
    ("35.855", "0", "35.86"), ("9.9995", "0", "10.000"), ("10.005", "0", "10.01"),
    ("1.2665", "0", "1.267"), ("0.001", "-60", None), ("99999999.99", "1", None),
])
def test_percentage_uses_threshold_before_half_up_and_validates_result(base, rate, amount):
    assert percentage_price(D(base), D(rate)) == (D(amount) if amount else None)


@pytest.mark.parametrize("scenario", ["specific", "percent", "fixed", "nonpositive", "unsupported", "missing_standard"])
def test_price_workbench_shares_live_checkout_amount_or_unavailability(priced_catalog, scenario):
    ctx, items, _ = priced_catalog
    first = items[0]
    rule = ctx.db.get(CustomerPriceRule, 1)
    if scenario in {"specific", "unsupported", "missing_standard"}:
        ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == first.id)).unit_price = D("66")
    if scenario in {"fixed", "nonpositive"}:
        rule.adjust_type = "fixed"
        rule.adjust_value = D("-10") if scenario == "fixed" else D("-31")
    elif scenario == "unsupported":
        rule.adjust_type = "unknown"
    elif scenario == "missing_standard":
        ctx.db.delete(ctx.db.get(StdPrice, 1))
    ctx.db.commit()
    view = customer_prices(ctx)
    row = next(row for row in view["items"] if row["id"] == first.public_id)
    if scenario in {"nonpositive", "unsupported", "missing_standard"}:
        with pytest.raises(PortalError, match="price"):
            pricing.resolve(ctx.db, ctx.access, first, "USD")
        assert row["quote_amount"] is None and row["quote_source"] == "unavailable"
    else:
        live = pricing.resolve(ctx.db, ctx.access, first, "USD")
        assert row["quote_amount"] == format(live.amount, ".4f")
        assert row["quote_source"] == ("specific" if scenario == "specific" else "rule")


def test_each_changed_row_is_audited_and_only_it_is_written(priced_catalog, monkeypatch):
    ctx, items, _ = priced_catalog
    # Direct the two application writes through the real Beijing projection.
    clock = iter([datetime(2026, 12, 4, 15, 59, 59, tzinfo=timezone.utc),
                  datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc)])
    monkeypatch.setattr(service, "beijing_now", lambda: time.to_beijing_naive(next(clock).astimezone(timezone(-timedelta(hours=5)))))
    view = customer_prices(ctx)
    first, second = items[:2]
    change = line(view, first, "33.0000", percentage={"mode": "standard", "percent": "10.0000"})
    unchanged = line(view, second, None)
    result = save(ctx, view, [change, unchanged], risk_confirmed=True)
    ctx.db.commit()
    assert result == {"id": ctx.access.public_id, "row_version": view["row_version"] + 1, "changed_count": 1, "expired_quotes": 0}
    audit = ctx.db.scalars(select(CatalogPriceChange)).one()
    assert (audit.actor_id, audit.reason, audit.old_price, audit.new_price) == (1, "", None, D("33.0000"))
    assert (audit.old_quote, audit.new_quote, audit.standard_price) == (D("27"), D("33"), D("30"))
    assert (audit.old_markup_percent, audit.new_markup_percent) == (D("-10"), D("10"))
    assert audit.new_percentage_json == {"mode": "standard", "percent": "10.0000", "basis": "30.0000",
                                        "standard": "30.0000", "applied_standard": "30.0000"}
    assert audit.created_at == datetime(2026, 12, 4, 23, 59, 59)
    grant = ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == second.id))
    assert grant.unit_price is None and grant.unit_price_set_at is None and grant.price_percentage_json is None
    view = customer_prices(ctx)
    save(ctx, view, [line(view, first, "32.0000")], reason="调整协议价")
    ctx.db.commit()
    audits = ctx.db.scalars(select(CatalogPriceChange).order_by(CatalogPriceChange.id)).all()
    assert audits[-1].created_at == datetime(2026, 12, 5)
    assert audits[-1].old_percentage_json == audit.new_percentage_json and audits[-1].new_percentage_json is None
    assert audits[-1].reason == "调整协议价"
    main_event = ctx.db.scalars(select(AuditEvent).where(AuditEvent.action == "customer_prices.updated")
                                .order_by(AuditEvent.id.desc())).first()
    assert main_event.safe_diff_json["changed_count"] == 1
    audits[-1].reason = "Changed afterwards"
    with pytest.raises(ValueError, match="immutable"):
        ctx.db.flush()
    ctx.db.rollback()


def test_recalculate_reuses_original_current_price_basis_without_compounding(priced_catalog):
    ctx, items, _ = priced_catalog
    item = items[0]
    view = customer_prices(ctx)
    save(ctx, view, [line(view, item, "29.7000",
        percentage={"mode": "current", "percent": "10.0000", "basis_price": "27.0000"})], risk_confirmed=True)
    ctx.db.commit()
    lookup = lambda result: next(row for row in result["items"] if row["id"] == item.public_id)
    assert lookup(customer_prices(ctx))["percentage_drift"] is False
    ctx.db.get(StdPrice, 1).price = D("31.00")
    ctx.db.commit()
    view = customer_prices(ctx)
    row = lookup(view)
    assert (row["quote_amount"], row["recalculated_price"], row["percentage_drift"]) == ("29.7000", "30.6900", True)
    bad = line(view, item, "32.0000", recalculate=True)
    with pytest.raises(PortalError, match="单价不一致"):
        save(ctx, view, [bad], risk_confirmed=True)
    ctx.db.rollback()
    save(ctx, view, [line(view, item, row["recalculated_price"], recalculate=True)], risk_confirmed=True)
    ctx.db.commit()
    row = lookup(customer_prices(ctx))
    assert not row["percentage_drift"] and row["quote_amount"] == "30.6900"
    assert row["percentage"]["applied_standard"] == "31.0000" and row["percentage"]["standard"] == "30.0000"
    ctx.db.get(StdPrice, 1).price = D("31.0001")
    ctx.db.commit()
    view = customer_prices(ctx)
    row = lookup(view)
    assert row["percentage_drift"] and row["recalculated_price"] == row["unit_price"]
    date_set = row["unit_price_set_at"]
    result = save(ctx, view, [line(view, item, row["recalculated_price"], recalculate=True)])
    ctx.db.commit()
    assert result["changed_count"] == 1 and result["expired_quotes"] == 0
    row = lookup(customer_prices(ctx))
    assert not row["percentage_drift"] and row["unit_price_set_at"] == date_set


@pytest.mark.parametrize("changed", ["low", "large", "clear_to_low"])
def test_risk_confirmation_required_for_actual_money_changes(priced_catalog, changed):
    ctx, items, _ = priced_catalog
    first = items[0]
    if changed == "clear_to_low":
        ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == first.id)).unit_price = D("31")
        ctx.db.commit()
    view = customer_prices(ctx)
    price = {"low": "29.0000", "large": "38.0000", "clear_to_low": None}[changed]
    change = line(view, first, price)
    with pytest.raises(PortalError) as refusal:
        save(ctx, view, [change])
    assert refusal.value.code == "PRICE_RISK_CONFIRMATION_REQUIRED"
    ctx.db.rollback()
    assert ctx.db.scalars(select(CatalogPriceChange)).all() == []
    assert save(ctx, view, [change], risk_confirmed=True)["changed_count"] == 1


def test_request_confirmation_uses_live_active_revision_and_terminal_states(submission, monkeypatch):
    ctx, nonce, body = submission
    principal = admin.employee_principal
    def manager(db, actor, permission):
        result = principal(db, actor, permission)
        return {**result, "permissions": result["permissions"] | {"portal_access:admin"}}
    monkeypatch.setattr(admin, "employee_principal", manager)
    old_view = customer_prices(ctx)
    assert old_view["open_requests"] == []
    submit(ctx, nonce, body)
    create(ctx)
    with pytest.raises(PortalError) as refusal:
        save(ctx, old_view, [line(old_view, ctx.items[0], "31.0000")], risk_confirmed=True)
    assert refusal.value.code == "PRICE_RISK_CHANGED"
    ctx.db.rollback()
    view = customer_prices(ctx)
    request = view["open_requests"][0]
    assert request["status"] == "submitted" and request["item_ids"] == [ctx.items[0].public_id]
    change = line(view, ctx.items[0], "31.0000")
    with pytest.raises(PortalError) as refusal:
        save(ctx, view, [change], confirmed_requests=[request["confirmation"]])
    assert refusal.value.code == "PRICE_RISK_CONFIRMATION_REQUIRED"
    ctx.db.rollback()
    result = save(ctx, view, [change], risk_confirmed=True, confirmed_requests=[request["confirmation"]])
    ctx.db.commit()
    assert result["expired_quotes"] == 1
    assert set(ctx.db.scalars(select(Quote.status))) == {"expired", "consumed"}
    order = ctx.db.scalars(select(OrderRequest)).one()
    for status in ["awaiting_customer", "ready_for_review", "rejected", "cancelled", "invoice_created"]:
        order.status = status
        ctx.db.commit()
        view = customer_prices(ctx)
        assert [entry["status"] for entry in view["open_requests"]] == ([status] if status in service.OPEN_STATUSES else [])
    order.status, order.active_revision_id = "submitted", None
    ctx.db.commit()
    assert customer_prices(ctx)["open_requests"] == []


def test_basis_recheck_is_scoped_to_saved_rows_and_detects_rule_changes(priced_catalog):
    ctx, items, _ = priced_catalog
    first, second = items[:2]
    second.standard_json = {**second.standard_json, "length": "24"}
    ctx.db.add(StdPrice(id=2, product_kind="hair", series_grade="Standard Straight", length="24",
                        weight_unit="20g", color_type="solid", price=D("30"), currency="USD"))
    ctx.db.commit()
    view = customer_prices(ctx)
    ctx.db.get(StdPrice, 2).price = D("42")
    ctx.db.commit()
    save(ctx, view, [line(view, first, "31.0000")])
    ctx.db.commit()
    view = customer_prices(ctx)
    ctx.db.get(CustomerPriceRule, 1).adjust_value = D("-5")
    ctx.db.commit()
    with pytest.raises(PortalError) as refusal:
        save(ctx, view, [line(view, first, "32.0000")])
    assert refusal.value.code == "PRICE_BASIS_CHANGED"


def test_read_only_http_is_scoped_and_cannot_write(priced_catalog, monkeypatch):
    ctx, items, _ = priced_catalog
    view = customer_prices(ctx)
    def principal(_db, actor_id, permission):
        if permission != "portal_access:read":
            raise PortalError("ACTION_FORBIDDEN", "Read-only", 403)
        return {"id": actor_id, "roles": ["sales"], "permissions": {"portal_access:read"}}
    monkeypatch.setattr(admin, "employee_principal", principal)
    app = FastAPI()
    app.include_router(admin_router.router)
    app.dependency_overrides[get_db] = lambda: ctx.db
    identity = {"sub": "1"}
    app.dependency_overrides[get_current_user] = lambda: identity
    client = TestClient(app)
    url = f"/customers/{ctx.access.public_id}/prices"
    result = client.get(url)
    assert result.status_code == 200
    assert result.json()["data"]["can_manage"] is False and result.json()["data"]["items"][0]["quote_amount"] == "27.0000"
    result = client.put(url, json={"items": [line(view, items[0], "31.0000")]},
                        headers={"If-Match": f'"{view["row_version"]}"'})
    assert result.status_code == 403
    identity["sub"] = "2"
    assert client.get(url).status_code == 404


def test_accessory_batch_matches_single_resolution_with_constant_sql(priced_catalog, monkeypatch):
    ctx, items, _ = priced_catalog
    monkeypatch.setattr(accessories, "local_mode", lambda: False)
    monkeypatch.setattr(accessories.product_service, "_schema", lambda: "main")
    monkeypatch.setattr(accessories, "_catalog_columns", lambda _db: ({"product_name"}, set()))
    ctx.db.execute(text("CREATE TABLE okki_products (product_id INTEGER, product_name TEXT, model TEXT, color TEXT, disable_flag INTEGER)"))
    ctx.db.execute(text("CREATE TABLE okki_product_skus (product_id INTEGER, sku_id INTEGER, disable_flag INTEGER)"))
    # Two in the same product, one disabled and one valid; retain hair rows as controls.
    for index, item in enumerate(items[:2], 1):
        item.product_kind = "accessory"
        item.product_id, item.sku_id = "500", str(index)
        ctx.db.add(StdPrice(id=index + 10, product_kind="accessory", product_id=500, sku_id=index, price=D("15"), currency="USD"))
        ctx.db.execute(text("INSERT INTO okki_product_skus VALUES (500, :sku, :off)"), {"sku": index, "off": index - 1})
    ctx.db.execute(text("INSERT INTO okki_products VALUES (500, 'Glue', 'GLU', 'Clear', 0)"))
    ctx.db.commit()
    reads = []
    def track(_conn, _cursor, statement, *_args):
        if "okki_product" in statement.lower() or "ark_std_prices.product_kind" in statement.lower():
            reads.append(statement)
    engine = ctx.db.get_bind()
    event.listen(engine, "before_cursor_execute", track)
    try:
        view = customer_prices(ctx)
        assert len(reads) == 2
        result = {row["id"]: row for row in view["items"]}
        assert result[items[0].public_id]["quote_amount"] == "13.5000"
        assert result[items[1].public_id]["quote_amount"] is None
        reads.clear()
        receipt = save(ctx, view, [line(view, item, "16.0000") for item in items[:2]])
        assert receipt["changed_count"] == 2 and len(reads) == 2
    finally:
        event.remove(engine, "before_cursor_execute", track)
    assert pricing.resolve(ctx.db, ctx.access, items[0], "USD").amount == D("16")
    with pytest.raises(PortalError):
        pricing.resolve(ctx.db, ctx.access, items[1], "USD")


def test_additive_migration_leaves_existing_grants_verbatim():
    file = Path(__file__).resolve().parents[2] / "alembic/versions/292_portal_price_workbench.py"
    spec = spec_from_file_location("price_workbench_migration", file)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        for table in ("ark_users", "ark_order_portal_customer_access", "ark_order_portal_catalog_items"):
            connection.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE ark_order_portal_catalog_grants (id INTEGER PRIMARY KEY, unit_price NUMERIC, unit_price_set_at TEXT)"))
        connection.execute(text("INSERT INTO ark_order_portal_catalog_grants VALUES (1, 1.267, NULL), (2, 35.57, '2026-12-01'), (3, NULL, NULL)"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert connection.execute(text("SELECT * FROM ark_order_portal_catalog_grants ORDER BY id")).all() == [
            (1, 1.267, None, None), (2, 35.57, "2026-12-01", None), (3, None, None, None)]
        assert connection.execute(text("SELECT count(*) FROM ark_order_portal_catalog_price_changes")).scalar_one() == 0
        assert {key["referred_table"] for key in inspect(connection).get_foreign_keys("ark_order_portal_catalog_price_changes")} == {
            "ark_users", "ark_order_portal_customer_access", "ark_order_portal_catalog_items"}
    engine.dispose()


def test_550_grants_bulk_save_has_bounded_reads(priced_catalog, record_property):
    ctx, items, _ = priced_catalog
    seed = items[0]
    attrs = {column.name: getattr(seed, column.name) for column in CatalogItem.__table__.columns
             if column.name not in {"id", "public_id", "sku_id", "created_at", "updated_at", "row_version"}}
    additions = [CatalogItem(**attrs, sku_id=str(1000 + index)) for index in range(550 - len(items))]
    ctx.db.add_all(additions)
    ctx.db.flush()
    ctx.db.add_all(CatalogGrant(access_id=ctx.access.id, catalog_item_id=item.id) for item in additions)
    ctx.db.commit()
    view = customer_prices(ctx)
    assert len(view["items"]) == 550
    changes = [{"item_id": row["id"], "unit_price": "31.0000", "basis_hash": row["basis_hash"]}
               for row in view["items"]]
    selects = []
    def track(_conn, _cursor, statement, *_args):
        if statement.lstrip().startswith("SELECT"):
            selects.append(statement)
    engine = ctx.db.get_bind()
    event.listen(engine, "before_cursor_execute", track)
    started = perf_counter()
    try:
        receipt = save(ctx, view, changes)
        ctx.db.commit()
    finally:
        event.remove(engine, "before_cursor_execute", track)
    record_property("price_workbench_550_sqlite_ms", round((perf_counter() - started) * 1000))
    record_property("price_workbench_550_selects", len(selects))
    assert receipt["changed_count"] == 550 and len(selects) <= 12
