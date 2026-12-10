"""Warehouse QR pilot settings through the inventory HTTP entry points."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.catalog.models import CatalogProduct, CatalogSku
from app.core.database import get_db
from app.core.time import beijing_now
from app.inventory.models import Warehouse
from app.inventory.router import router
from app.qr_inventory.codes import generate_code
from app.qr_inventory.models import StockLabel, StockLabelPrintJob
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


def test_qr_settings_returns_404_for_missing_warehouse(qr_settings_api):
    client, warehouse_id, _ = qr_settings_api
    url = _settings_url(warehouse_id + 1)
    for response in (client.get(url), client.put(url, json=_command(1))):
        assert response.status_code == 404
        assert response.json()["detail"] == "仓库不存在"


@pytest.mark.parametrize("enable", [False, True])
def test_inactive_warehouse_rejects_settings_changes(db, qr_settings_api, enable):
    client, warehouse_id, _ = qr_settings_api
    db.get(Warehouse, warehouse_id).active = False
    db.commit()

    url = _settings_url(warehouse_id)
    before = client.get(url)
    assert before.status_code == 200
    response = client.put(url, json=_command(1, enabled=enable, keeper=1))
    assert response.status_code == 409
    assert response.json()["detail"] == "仓库已停用"
    assert client.get(url).json()["data"] == before.json()["data"]
    assert db.scalar(select(StockLabel.id).where(StockLabel.warehouse_id == warehouse_id)) is None


@pytest.mark.parametrize("field,message", [
    ("keeper_user_id", "保管员账号不存在或已停用"),
    ("supervisor_user_id", "主管账号不存在或已停用"),
])
@pytest.mark.parametrize("account_state", ["missing", "inactive", "deleted"])
def test_qr_settings_rejects_unavailable_staff(db, qr_settings_api, field, message, account_state):
    client, warehouse_id, _ = qr_settings_api
    user_id = 3
    if account_state != "missing":
        db.add(ArkUser(
            id=user_id, username="warehouse-staff", password_hash="x", real_name="仓库人员",
            is_active=account_state != "inactive", deleted_at=beijing_now() if account_state == "deleted" else None,
        ))
        db.commit()

    url = _settings_url(warehouse_id)
    before = client.get(url).json()["data"]
    command = _command(1, keeper=2, supervisor=1)
    command[field] = user_id
    response = client.put(url, json=command)
    assert response.status_code == 422
    assert response.json()["detail"] == message
    assert client.get(url).json()["data"] == before
    assert db.scalar(select(StockLabel.id).where(StockLabel.warehouse_id == warehouse_id)) is None


@pytest.mark.parametrize("field,error_type", [("staging_place_id", "extra_forbidden"), ("expected_version", "missing")])
def test_qr_settings_rejects_an_invalid_request_body(qr_settings_api, field, error_type):
    client, warehouse_id, _ = qr_settings_api
    url = _settings_url(warehouse_id)
    before = client.get(url).json()["data"]
    command = _command(1)
    if field in command:
        del command[field]
    else:
        command[field] = 1

    response = client.put(url, json=command)
    assert response.status_code == 422
    assert [(error["loc"], error["type"]) for error in response.json()["detail"]] == [(["body", field], error_type)]
    assert client.get(url).json()["data"] == before


def test_qr_settings_rejects_a_stale_version_without_creating_a_place(db, qr_settings_api):
    client, warehouse_id, _ = qr_settings_api
    url = _settings_url(warehouse_id)
    saved = client.put(url, json=_command(1, enabled=False, keeper=1, supervisor=2))
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"] == {
        "qr_tracked": False, "keeper_user_id": 1, "supervisor_user_id": 2, "staging_place_id": None, "version": 2,
    }

    rejected = client.put(url, json=_command(1))
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "仓库设置已变化，请刷新"
    assert client.get(url).json()["data"] == saved.json()["data"]
    assert db.scalar(select(StockLabel.id).where(StockLabel.warehouse_id == warehouse_id)) is None


def test_repeated_enable_and_reenable_keep_one_staging_place(db, qr_settings_api):
    client, warehouse_id, _ = qr_settings_api
    url = _settings_url(warehouse_id)
    first = client.put(url, json=_command(1, keeper=1, supervisor=2))
    assert first.status_code == 200, first.text
    settings = first.json()["data"]
    assert settings["qr_tracked"] is True
    assert settings["version"] == 2
    place_id = settings["staging_place_id"]
    assert place_id is not None

    for version, enabled in ((2, True), (3, False), (4, True)):
        response = client.put(url, json=_command(version, enabled=enabled))
        assert response.status_code == 200, response.text
        assert response.json()["data"] == {
            "qr_tracked": enabled, "keeper_user_id": None, "supervisor_user_id": None,
            "staging_place_id": place_id, "version": version + 1,
        }
    places = db.scalars(select(StockLabel).where(StockLabel.warehouse_id == warehouse_id)).all()
    assert [(p.id, p.kind, p.place_name, p.status, p.unit_qty, p.created_by) for p in places] == [
        (place_id, "place", "收货暂存", "active", 0, 1),
    ]


def test_enable_uses_an_existing_active_staging_place(db, qr_settings_api):
    client, warehouse_id, _ = qr_settings_api
    existing = StockLabel(code=generate_code("P"), kind="place", warehouse_id=warehouse_id,
                          place_name="收货暂存", status="active", unit_qty=0)
    db.add(existing)
    db.flush()
    place_id = existing.id
    db.commit()

    response = client.put(_settings_url(warehouse_id), json=_command(1))
    assert response.status_code == 200, response.text
    assert response.json()["data"]["staging_place_id"] == place_id
    assert db.scalars(select(StockLabel.id).where(StockLabel.warehouse_id == warehouse_id)).all() == [place_id]


def test_failed_settings_write_rolls_back_the_staging_place(db, qr_settings_api):
    client, warehouse_id, _ = qr_settings_api
    db.execute(text("""
        CREATE TRIGGER reject_qr_enable BEFORE UPDATE OF qr_tracked ON ark_warehouses
        WHEN NEW.qr_tracked = 1
        BEGIN SELECT RAISE(ABORT, 'test failed warehouse update'); END
    """))
    db.commit()

    url = _settings_url(warehouse_id)
    response = client.put(url, json=_command(1))
    assert response.status_code == 409
    settings = client.get(url).json()["data"]
    assert settings["qr_tracked"] is False and settings["staging_place_id"] is None and settings["version"] == 1
    assert db.scalar(select(StockLabel.id)) is None
    assert db.scalar(select(StockLabelPrintJob.id)) is None


def _create_sku(db, *, unit="piece"):
    product = CatalogProduct(code="PRODUCT", name="Hair", display_name="Hair", kind="hair")
    db.add(product)
    db.flush()
    sku = CatalogSku(product_id=product.id, code="SKU", color="black", unit=unit)
    db.add(sku)
    db.flush()
    return sku.id


@pytest.mark.parametrize("kind,prefix,status,unit", [("unit", "U", "printed", "piece"), ("lot", "L", "voided", "gram")])
def test_existing_goods_code_of_any_status_blocks_enabling(db, qr_settings_api, kind, prefix, status, unit):
    client, warehouse_id, _ = qr_settings_api
    sku_id = _create_sku(db, unit=unit)
    label = StockLabel(code=generate_code(prefix), kind=kind, warehouse_id=warehouse_id, sku_id=sku_id, status=status)
    db.add(label)
    db.flush()
    label_id = label.id
    db.commit()

    url = _settings_url(warehouse_id)
    response = client.put(url, json=_command(1))
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "试点仓开启前不能已有货品码；请按上线顺序：冻结仓库 → 开启试点 → 按库位分批盘点建底 → 解冻"
    )
    assert client.get(url).json()["data"] == {
        "qr_tracked": False, "keeper_user_id": None, "supervisor_user_id": None, "staging_place_id": None, "version": 1,
    }
    assert db.scalars(select(StockLabel.id).where(StockLabel.warehouse_id == warehouse_id)).all() == [label_id]


def test_goods_code_in_another_warehouse_does_not_block_enabling(db, qr_settings_api):
    client, warehouse_id, _ = qr_settings_api
    other_warehouse = Warehouse(code="OTHER", name="其他仓")
    db.add(other_warehouse)
    db.flush()
    db.add(StockLabel(
        code=generate_code("U"), kind="unit", warehouse_id=other_warehouse.id, sku_id=_create_sku(db), status="printed",
    ))
    db.commit()

    response = client.put(_settings_url(warehouse_id), json=_command(1))
    assert response.status_code == 200, response.text
    assert response.json()["data"]["qr_tracked"] is True


def test_qr_settings_uses_current_inventory_permissions(qr_settings_api):
    client, warehouse_id, claims = qr_settings_api
    claims["sub"] = "2"
    url = _settings_url(warehouse_id)
    assert client.get(url).status_code == 200
    assert client.put(url, json=_command(1)).status_code == 403
    claims["permissions"] = []
    assert client.get(url).status_code == 403


def test_untracked_warehouse_keeps_ordinary_quantity_receipts(db, qr_settings_api):
    client, warehouse_id, claims = qr_settings_api
    install(db, phase="local_only")
    sku_id = _create_sku(db)
    seed_authority(db, int(claims["sub"]), "inventory:write")
    claims["permissions"].append("inventory:write")

    url = _settings_url(warehouse_id)
    assert client.get(url).json()["data"]["qr_tracked"] is False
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
