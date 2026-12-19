"""Retired label operations must stay unreachable, including for old pilot warehouses."""

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.commerce_transition.models import PlatformPolicy
from app.core.database import get_db
from app.inventory.models import StockBalance, StockDocument, StockLedger, Warehouse
from app.lot_inventory.models import LotBalance, LotMovement, LotPick, StockLot
from app.lot_inventory.router import router as lot_router
from app.qr_inventory import count_service, service
from app.qr_inventory.codes import generate_code, parse_and_validate_code
from app.qr_inventory.models import StockLabel, StockLabelCommand, StockLabelPrintJob
from app.qr_inventory.router import router as qr_router
from app.qr_inventory.schemas import PlaceCreate
from tests.authority_helpers import seed_authority
from tests.test_commerce_transition_authority import install


@pytest.fixture
def station(db):
    seed_authority(db, 1, "inventory:read", "inventory:write", "inventory:admin", "inventory:print")
    wh = Warehouse(code="PILOT", name="旧试点仓", qr_tracked=True)
    db.add(wh)
    db.flush()
    wh_id = wh.id
    db.commit()

    def session():
        db.rollback()
        try:
            yield db
        finally:
            db.rollback()

    app = FastAPI()
    app.include_router(qr_router, prefix="/api/qr-inventory")
    app.include_router(lot_router, prefix="/api/lot-inventory")
    claims = {"sub": "1", "roles": [], "permissions": [
        "inventory:read", "inventory:write", "inventory:admin", "inventory:print"]}
    app.dependency_overrides[get_current_user] = lambda: claims
    app.dependency_overrides[get_db] = session
    with TestClient(app) as client:
        yield client, wh_id, claims


@pytest.mark.parametrize("method,endpoint", [
    ("GET", "status"), ("GET", "resolve"), ("GET", "sku-cards"), ("POST", "sku-cards"),
    ("GET", "labels"), ("POST", "inbound/print"), ("POST", "inbound/confirm"),
    ("POST", "outbound/commit"), ("POST", "transfer/commit"), ("POST", "reprint"),
    ("POST", "gate/verify"), ("GET", "counts"), ("POST", "counts"),
    ("POST", "counts/1/decision"), ("POST", "opening"), ("GET", "invariants"),
])
def test_old_bookmarks_and_cached_clients_cannot_operate(db, station, method, endpoint):
    client, wh_id, _ = station
    response = client.request(method, "/api/qr-inventory/" + endpoint, json={"warehouse_id": wh_id})
    assert response.status_code == 404
    assert db.scalar(select(StockDocument.id)) is None
    assert db.scalar(select(StockLabelPrintJob.id)) is None


def test_legacy_service_functions_are_not_callable():
    for name in ("resolve_code", "inbound_print", "inbound_confirm", "outbound_commit",
                 "transfer_commit", "gate_verify", "reprint_replace", "create_or_get_sku_card"):
        assert not hasattr(service, name)
    for name in ("submit_blind_count", "decide_blind_count", "opening_commit"):
        assert not hasattr(count_service, name)


@pytest.mark.parametrize("prefix", ["U", "L", "S", "D", "O"])
def test_only_location_codes_remain_in_the_original_namespace(prefix):
    with pytest.raises(ValueError):
        generate_code(prefix)
    with pytest.raises(ValueError):
        parse_and_validate_code(f"{prefix}-TEST0001-X")
    code = generate_code("P")
    assert parse_and_validate_code(code.lower()) == ("P", code)
    bad = code[:-1] + ("0" if code[-1] != "0" else "1")
    with pytest.raises(ValueError, match="校验"):
        parse_and_validate_code(bad)


@pytest.mark.parametrize("phase", ["legacy_only", "transition"])
def test_okki_phase_cannot_activate_a_pilot_or_post_test_stock(db, station, phase):
    client, wh_id, _ = station
    install(db, phase=phase)
    db.commit()
    data = client.get("/api/lot-inventory/station").json()["data"]
    assert data["phase"] == phase
    wh = next(row for row in data["warehouses"] if row["id"] == wh_id)
    assert not wh["tracked"] and "legacy_tracked" not in wh
    base = {"warehouse_id": wh_id, "expected_version": wh["version"]}
    commands = [
        ("cutover/freeze", {**base, "freeze": True}),
        ("cutover", {**base, "request_key": "try-opening", "counted_date": "2026-12-14", "rows": []}),
        ("operations", {"warehouse_id": wh_id, "request_key": "try-receipt", "action": "inbound_adjust",
                        "sku_id": 1, "batch_no": "TEST", "quantity": 2}),
        ("operations", {"warehouse_id": wh_id, "request_key": "try-print", "action": "print",
                        "sku_id": 1, "batch_no": "TEST", "copies": 1}),
    ]
    for endpoint, body in commands:
        response = client.post("/api/lot-inventory/" + endpoint, json=body)
        assert response.status_code == 409, response.text
        assert any(message in response.json()["detail"] for message in ("平台阶段", "小满", "未启用批次管理"))
    warehouse = db.get(Warehouse, wh_id)
    assert warehouse.qr_tracked and not warehouse.lot_activated and not warehouse.lot_count_frozen
    assert warehouse.version == wh["version"]
    assert db.get(PlatformPolicy, 1).phase == phase
    for model in (StockBalance, StockDocument, StockLedger, StockLot, LotBalance, LotMovement, LotPick,
                  StockLabelCommand, StockLabelPrintJob):
        assert db.scalar(select(model.id)) is None, model


def test_place_management_queues_only_a_location_and_does_not_change_stock(db, station):
    client, wh_id, claims = station
    url = "/api/qr-inventory/places"
    place = {"warehouse_id": wh_id, "name": "A-01"}
    response = client.post(url, json=place)
    assert response.status_code == 200, response.text
    created = response.json()["data"]
    assert parse_and_validate_code(created["code"])[0] == "P"
    assert created["print_job"]["reason"] == "place"
    assert client.post(url, json=place).status_code == 409
    assert client.get(url, params={"warehouse_id": wh_id}).json()["data"][0]["code"] == created["code"]
    assert db.query(StockLabelPrintJob).count() == 1
    assert db.scalar(select(StockDocument.id)) is None
    assert db.scalar(select(StockBalance.id)) is None
    seed_authority(db, 2, "inventory:read")
    db.commit()
    claims["sub"] = "2"
    assert client.post(url, json={**place, "name": "A-02"}).status_code == 403
    assert client.get(url).status_code == 200
    assert db.query(StockLabel).count() == 1


@pytest.mark.parametrize(
    "instant,expected",
    [
        ("2026-10-02T15:59:59+00:00", "2026-10-02T23:59:59"),
        ("2026-10-02T16:00:00+00:00", "2026-10-03T00:00:00"),
    ],
)
def test_qr_timestamps_use_beijing_on_non_beijing_server(db, station, monkeypatch, instant, expected):
    from app.core import time as business_time

    fixed = datetime.fromisoformat(instant)

    class ServerDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz or ZoneInfo("America/New_York"))

    monkeypatch.setattr(business_time, "datetime", ServerDateTime)
    _, wh_id, _ = station
    res = service.create_place(db, PlaceCreate(warehouse_id=wh_id, name="A-01"), actor_id=1)
    label = db.get(StockLabel, res["id"])
    job = db.get(StockLabelPrintJob, label.print_job_id)
    assert label.created_at.isoformat() == expected
    assert job.created_at.isoformat() == expected
