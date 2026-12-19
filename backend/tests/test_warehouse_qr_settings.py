"""Warehouse QR pilot settings through the inventory HTTP entry points."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.catalog.models import CatalogProduct, CatalogSku
from app.core.database import get_db
from app.inventory.models import Warehouse
from app.inventory.router import router
from app.qr_inventory.models import StockLabel
from tests.authority_helpers import seed_authority
from tests.test_commerce_transition_authority import install


@pytest.fixture
def qr_settings_api(db):
    actor_id, supervisor_id = 1, 2
    seed_authority(db, actor_id, "inventory:read", "inventory:admin")
    seed_authority(db, supervisor_id, "inventory:read")
    warehouse = Warehouse(code="PILOT", name="试点仓")
    db.add(warehouse)
    db.flush()
    warehouse_id = warehouse.id
    db.commit()

    def request_db():
        db.rollback()
        try:
            yield db
        finally:
            db.rollback()

    app = FastAPI()
    app.include_router(router, prefix="/api/inventory")
    claims = {"sub": str(actor_id), "permissions": ["inventory:read", "inventory:admin"]}
    app.dependency_overrides[get_current_user] = lambda: claims
    app.dependency_overrides[get_db] = request_db
    with TestClient(app) as client:
        yield client, warehouse_id, claims


def _settings_url(warehouse_id):
    return f"/api/inventory/warehouses/{warehouse_id}/qr-settings"


def _command(version, *, enabled=True, keeper=None, supervisor=None):
    return {
        "qr_tracked": enabled,
        "keeper_user_id": keeper,
        "supervisor_user_id": supervisor,
        "expected_version": version,
    }


@pytest.mark.parametrize("pilot,activated", [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize("user_id", ["1", "2"])
def test_pilot_api_retired_without_mutating_warehouse(db, qr_settings_api, pilot, activated, user_id):
    client, warehouse_id, claims = qr_settings_api
    claims["sub"] = user_id
    warehouse = db.get(Warehouse, warehouse_id)
    warehouse.qr_tracked, warehouse.lot_activated = pilot, activated
    warehouse.keeper_user_id, warehouse.supervisor_user_id = 1, 2
    db.commit()
    version = warehouse.version
    url = _settings_url(warehouse_id)
    assert client.get(url).status_code == 404
    for enabled in (False, True):
        assert client.put(url, json=_command(version, enabled=enabled)).status_code == 404
    db.refresh(warehouse)
    assert (warehouse.qr_tracked, warehouse.lot_activated) == (pilot, activated)
    assert not warehouse.lot_count_frozen
    assert (warehouse.version, warehouse.keeper_user_id, warehouse.supervisor_user_id) == (version, 1, 2)
    assert db.scalar(select(StockLabel.id)) is None


def _create_sku(db):
    product = CatalogProduct(code="PRODUCT", name="Hair", display_name="Hair", kind="hair")
    db.add(product)
    db.flush()
    sku = CatalogSku(product_id=product.id, code="SKU", color="black", unit="piece")
    db.add(sku)
    db.flush()
    return sku.id


def test_untracked_warehouse_keeps_ordinary_quantity_receipts(db, qr_settings_api):
    client, warehouse_id, claims = qr_settings_api
    install(db, phase="local_only")
    sku_id = _create_sku(db)
    seed_authority(db, int(claims["sub"]), "inventory:write")
    claims["permissions"].append("inventory:write")

    assert not db.get(Warehouse, warehouse_id).lot_activated
    warehouses = client.get("/api/inventory/warehouses").json()["data"]
    assert warehouses == [{"id": warehouse_id, "code": "PILOT", "name": "试点仓", "active": True}]

    response = client.post("/api/inventory/documents", json={
        "idempotency_key": "ordinary-receipt", "kind": "receipt", "reason": "普通收货",
        "lines": [{"warehouse_id": warehouse_id, "sku_id": sku_id, "quantity": 10}],
    })
    assert response.status_code == 200, response.text
    balances = client.get(f"/api/inventory/balances?warehouse_id={warehouse_id}").json()["data"]
    assert len(balances) == 1 and balances[0]["on_hand"] == balances[0]["available"] == 10
    assert db.scalar(select(StockLabel.id).where(StockLabel.warehouse_id == warehouse_id)) is None
