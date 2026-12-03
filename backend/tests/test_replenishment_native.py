"""Replenishment combines native SKU demand, sellable stock and open production."""
from datetime import date
from decimal import Decimal
import pytest
from fastapi import HTTPException
from sqlalchemy import event
from app.catalog.models import CatalogProduct, CatalogSku
from app.core.config import get_settings
from app.inventory.models import StockBalance
from app.inventory.service import post_document
from app.invoice.commerce_service import create_draft, confirm, cancel
from app.production.local_schemas import ProductionCreate, ProductionLine
from app.production.local_service import create
from app.production.local_service import complete, link_supply
from app.production.local_schemas import QuantityCommand, SupplyCreate
from app.product_sales import cockpit_service, inventory_snapshot, radar_service
from app.stock.models import ProductionOrderItem
from app.stock import overview_service, safety_service, sku_query
from app.stock.models import SafetyStock
from app.stock.router import auto_generate, save_safety
from app.stock.schemas import AutoGenerateRequest, SafetyStockSaveRequest
from app.trade.projection_service import project_invoice
from tests.test_inventory_local import stock, command
from tests.test_invoice_commerce import buyer, draft, action


@pytest.mark.asyncio
async def test_native_replenishment_scope_versions_and_pending(db, stock, buyer, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSACTION_MODE", "local")
    monkeypatch.setattr("app.stock.local_query_service.beijing_today", lambda: date(2026, 10, 3))
    sku, (warehouse, other) = stock
    customer, user = buyer
    product = db.get(CatalogProduct, sku.product_id)
    product.model, sku.color, sku.size, sku.weight_grams = "Native", "#1", "18", Decimal("20")
    post_document(db, command("initial", "receipt", warehouse, sku, 10), actor_id=None)
    post_document(db, command("isolated", "receipt", warehouse, sku, 100, quality="quarantine"), actor_id=None)
    post_document(db, command("disabled", "receipt", other, sku, 200), actor_id=None)
    other.active = False
    invoice = create_draft(db, draft(customer, user, sku), user)
    confirm(db, invoice.id, action("confirm", 1, warehouse.id), user)
    def reject_mirror(conn, cursor, statement, parameters, context, executemany):
        assert "lsordertest" not in statement.lower() and "okki_products" not in statement.lower()
    event.listen(db.get_bind(), "before_cursor_execute", reject_mirror)
    try:
        with pytest.raises(HTTPException) as pending:
            overview_service.query_stock_overview(db)
        assert pending.value.status_code == 409
        project_invoice(db, invoice.id)
        identity = f"ark:sku:{sku.id}"
        result = safety_service.save_safety_stock(db, [{"product_id": identity, "safety_stock": 12,
            "expected_version": 0}], "manual", int(user["sub"]))
        assert result["saved"] == [identity]
        stale = safety_service.save_safety_stock(db, [{"product_id": identity, "safety_stock": 100,
            "expected_version": 0}], "manual", int(user["sub"]))
        assert len(stale["failed"]) == 1
        production = create(db, ProductionCreate(request_key="replenish", batch_no="NATIVE",
            items=[ProductionLine(local_sku_id=sku.id, quantity=4)]), user)
        result = overview_service.query_stock_overview(db, color="#1", weight="20g")
        assert result["total"] == 1 and result["summary"]["shortage_count"] == 1
        row = result["items"][0]
        assert row["sales_30d"] == 3 and row["sales_90d"] == 3
        assert row["enable_count"] == 7 and row["real_count"] == 10
        assert row["production_in_transit"] == 4 and row["effective_enable_count"] == 11
        assert row["suggested_qty"] == 13 and row["stock_items"][0]["batch_no"] == "NATIVE"
        assert safety_service.query_safety_stock_list(db, has_in_transit=True)["total"] == 1
        assert overview_service.query_stock_overview(db, page=2, page_size=1)["items"] == []
        assert sku_query.get_sku_sales(db, identity, 30) == 3
        suggestions = await safety_service.batch_generate_suggestions(db, [identity], 30, 1.5, 30)
        assert suggestions["tft_available"] is False and suggestions["items"][0]["source"] == "formula"
        cancel(db, invoice.id, action("cancel", 2), user)
        project_invoice(db, invoice.id)
        assert sku_query.query_all_sku_status(db)[0]["sales_30d"] == 0
        assert db.query(SafetyStock).filter_by(local_sku_id=sku.id).one().safety_stock == 12
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", reject_mirror)


def test_save_threshold_keeps_native_sku_parameters(db, stock, buyer, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSACTION_MODE", "local")
    sku, _ = stock
    _, user = buyer
    identity = f"ark:sku:{sku.id}"

    def write(threshold, version):
        request = SafetyStockSaveRequest.model_validate({
            # Older pages may still send these request fields.
            "lead_time_days": 90,
            "safety_factor": 4,
            "items": [{"product_id": identity, "safety_stock": threshold, "expected_version": version}],
        })
        return save_safety(request, db, user)["data"]

    assert write(12, 0)["saved_count"] == 1
    policy = db.query(SafetyStock).filter_by(local_sku_id=sku.id).one()
    assert (policy.safety_stock, policy.lead_time_days, policy.safety_factor) == (12, 30, Decimal("1.50"))
    policy.lead_time_days, policy.safety_factor = 47, Decimal("2.25")
    db.commit()

    conflict = write(20, 0)
    assert conflict["saved_count"] == 0
    assert "刷新列表后重新填写" in conflict["failed_items"][0]["reason"]
    assert write(24, 1)["saved_count"] == 1
    assert (policy.safety_stock, policy.lead_time_days, policy.safety_factor, policy.version) == (24, 47, Decimal("2.25"), 2)


@pytest.mark.asyncio
async def test_adopted_trial_updates_native_sales_cockpit_after_snapshot_refresh(db, stock, buyer, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSACTION_MODE", "local")
    monkeypatch.setattr(safety_service, "get_sku_sales", lambda db, sku, days: 60)
    monkeypatch.setattr(radar_service, "cached_lines", lambda *args: [])
    monkeypatch.setattr(inventory_snapshot, "_cache", {})
    clock = [1000]
    monkeypatch.setattr(inventory_snapshot, "monotonic", lambda: clock[0])
    sku, (warehouse, _) = stock
    _, user = buyer
    identity = f"ark:sku:{sku.id}"
    db.get(CatalogProduct, sku.product_id).model = "B1天才发帘"
    sku.weight_grams = Decimal("20")
    other = CatalogSku(product_id=sku.product_id, code="S2", color="#2", size="18", unit="piece")
    db.add(other)
    db.flush()
    post_document(db, command("initial", "receipt", warehouse, sku, 15), actor_id=None)
    db.add_all([
        SafetyStock(local_sku_id=sku.id, safety_stock=12, lead_time_days=45, safety_factor=2, updated_by=int(user["sub"])),
        SafetyStock(local_sku_id=other.id, safety_stock=10, lead_time_days=60, safety_factor=3, updated_by=int(user["sub"])),
    ])
    db.commit()

    def cockpit_row():
        detail = cockpit_service.get_stock_cell_detail(db, "CZ", today=date(2026, 11, 30))
        return next(item for item in detail["items"] if item["product_id"] == identity)

    assert cockpit_row()["lead_time_days"] == 45
    generated = await auto_generate(AutoGenerateRequest(product_ids=[identity], lead_time_days=18, safety_factor=2.25), db, user)
    suggestion = generated["data"]["items"][0]
    trial = generated["data"]["trial_parameters"]
    assert trial == {"lead_time_days": 18, "safety_factor": 2.25}
    assert suggestion["suggested_safety_stock"] == 81

    request = SafetyStockSaveRequest.model_validate({"items": [
        {"product_id": identity, "safety_stock": suggestion["suggested_safety_stock"], "expected_version": 1,
         "ai_trial": {**trial, "source": suggestion["source"]}},
        {"product_id": f"ark:sku:{other.id}", "safety_stock": 20, "expected_version": 1},
    ]})
    assert save_safety(request, db, user)["data"]["saved_count"] == 2
    policies = {row.local_sku_id: row for row in db.query(SafetyStock).all()}
    assert (policies[sku.id].safety_stock, policies[sku.id].lead_time_days, policies[sku.id].safety_factor, policies[sku.id].source) == (81, 18, Decimal("2.25"), 1)
    assert (policies[other.id].safety_stock, policies[other.id].lead_time_days, policies[other.id].safety_factor) == (20, 60, Decimal("3"))

    assert cockpit_row()["lead_time_days"] == 45
    clock[0] += 301
    assert cockpit_row()["lead_time_days"] == 18
    assert cockpit_row()["safety_stock"] == 81


def test_finished_goods_waiting_receipt_and_customer_supply_are_distinct(db, stock, buyer, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSACTION_MODE", "local")
    sku, _ = stock
    customer, user = buyer
    invoice = create_draft(db, draft(customer, user, sku, order_type="production", shipping_fee=0), user)
    confirm(db, invoice.id, action("confirm", 1), user)
    project_invoice(db, invoice.id)
    production = create(db, ProductionCreate(request_key="replenishment", batch_no="AWAITING-RECEIPT",
        items=[ProductionLine(local_sku_id=sku.id, quantity=4)]), user)
    item = db.query(ProductionOrderItem).filter_by(order_id=production.id).one()
    complete(db, item.id, QuantityCommand(request_key="finish", expected_version=1, quantity=4, reason="done"), user)
    row = overview_service.query_stock_overview(db)["items"][0]
    assert row["production_in_transit"] == 4 and row["effective_enable_count"] == 4
    link_supply(db, item.id, SupplyCreate(request_key="customer-supply", expected_version=2,
        quantity=3, invoice_item_id=invoice.items[0].id, reason="planned"), user)
    row = overview_service.query_stock_overview(db)["items"][0]
    assert row["production_in_transit"] == 4 and row["available_production_in_transit"] == 1
    assert row["effective_enable_count"] == 1
    item.is_urgent = 1
    db.flush()
    assert safety_service.query_safety_stock_list(db, stock_status="stocking")["total"] == 0
    assert safety_service.query_safety_stock_list(db, stock_status="urgent")["total"] == 1
    assert "piece" in overview_service.get_filter_options(db)["weights"]
    assert overview_service.query_stock_overview(db, weight="piece")["total"] == 1
