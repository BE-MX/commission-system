"""Exercise the warehouse QR contract and shared mobile picking ledger."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.catalog.models import CatalogSku
from app.core.database import get_db
from app.lot_inventory import codes, picks
from app.lot_inventory.router import router
from app.lot_inventory.schemas import PickInput
from app.shipping_inspection.qr_service import generate_qr_data
from tests.authority_helpers import seed_authority
from tests.test_lot_inventory import balance, opening, order, seed
from tests.test_shipping_station import people  # noqa: F401


@pytest.fixture
def station(db):
    wh, sku, place, actor = seed(db)
    opening(db, wh, sku, place, actor)
    line, outbound = order(db, wh, sku, actor, "PAPER-1", 9)
    _, other = order(db, wh, sku, actor, "PAPER-2", 1)
    seed_authority(db, actor.id, "inventory:write")
    seed_authority(db, actor.id + 1, "inventory:read")
    claims = {"sub": str(actor.id), "permissions": ["inventory:write"]}
    scan = {"warehouse_id": wh.id, "qr": generate_qr_data(f"local-{outbound.id}")}
    other_qr = generate_qr_data(f"local-{other.id}")
    pick = {"request_id": "gun", "code": codes.make_code(sku.code, "FIRST"),
            "invoice_item_id": line.id, "quantity": 6}
    db.commit()

    def request_db():
        db.rollback()
        try:
            yield db
        finally:
            db.rollback()

    app = FastAPI()
    app.include_router(router, prefix="/outbound-test")
    app.dependency_overrides[get_current_user] = lambda: claims
    app.dependency_overrides[get_db] = request_db
    with TestClient(app) as client:
        def send(path, **kwargs):
            return client.post(f"/outbound-test/outbound/{path}", json={**scan, **kwargs})
        yield send, claims, pick, other_qr, wh, sku, actor, outbound


def test_station_shares_counts_limits_and_retries_with_phone(db, station):
    send, _, pick, _, wh, sku, actor, outbound = station
    key = str(pick["invoice_item_id"])
    view = send("view").json()["data"]
    assert set(view) == {"outbound_no", "items", "progress", "my_picks"}
    assert view["items"][0]["model"] == "B3 Extended Weft"
    assert view["progress"][key] == {"ordered": 9, "picked": 0}
    assert send("preview", code=pick["code"]).json()["data"]["maximum"] == 7
    assert send("pick", pick={**pick, "quantity": 8}).status_code == 409
    first = send("pick", pick=pick).json()["data"]
    assert first["progress"][key]["picked"] == 6
    assert picks.progress(db, outbound)[key]["picked"] == 6
    second = codes.make_code(sku.code, "SECOND")
    assert send("preview", code=second).json()["data"]["maximum"] == 3
    phone = picks.confirm(db, outbound, PickInput(**{**pick, "code": second, "quantity": 2}), actor.id, "phone")
    db.commit()
    assert send("view").json()["data"]["progress"][key]["picked"] == 8
    assert send("pick", pick=pick).json()["data"]["progress"][key]["picked"] == 8
    assert send("pick", pick={**pick, "request_id": "stale", "code": second, "quantity": 3}).status_code == 409
    assert send("pick", pick={**pick, "request_id": "last", "code": second, "quantity": 1}).status_code == 200
    after_reload = send("view").json()["data"]["my_picks"]
    assert [(row["batch_no"], row["quantity"]) for row in after_reload] == [("SECOND", 1), ("FIRST", 6)]
    assert after_reload[1]["pick_id"] == first["pick_id"]
    assert send("pick", pick={**pick, "quantity": 2}).status_code == 409
    assert send("preview", code=second).status_code == 409
    assert send("undo", pick_id=phone["pick_id"]).status_code == 409
    for _ in range(2):
        assert send("undo", pick_id=first["pick_id"]).json()["data"]["progress"][key]["picked"] == 3
    assert send("pick", pick=pick).status_code == 409
    assert send("view").json()["data"]["my_picks"] == after_reload[:1]
    assert balance(db, wh, sku).on_hand == 12


def test_station_rejects_wrong_qr_warehouse_line_role_and_closed_order(db, station):
    send, claims, pick, other_qr, wh, sku, actor, outbound = station
    for qr in (pick["code"], "ARK-I:local-1:NG", generate_qr_data("okki-12")):
        assert send("view", qr=qr).status_code == 409
    db.add(CatalogSku(product_id=sku.product_id, code="OTHER-SKU", color="#1B", size="18", unit="piece"))
    db.commit()
    wrong = codes.make_code("OTHER-SKU", "FIRST")
    assert "不在本出库单" in send("preview", code=wrong).json()["detail"]
    assert send("pick", pick={**pick, "code": wrong}).status_code == 409
    assert send("preview", warehouse_id=wh.id + 1, code=pick["code"]).status_code == 409
    assert send("pick", warehouse_id=wh.id + 1, pick=pick).status_code == 409
    assert send("pick", qr=other_qr, pick=pick).status_code == 409
    assert send("pick", pick={**pick, "quantity": 0}).status_code == 422
    claims["sub"] = str(actor.id + 1)  # Stale inventory:write claim, read-only in the database.
    assert send("view").status_code == 403
    assert send("pick", pick=pick).status_code == 403
    claims["sub"] = str(actor.id)
    assert not any(item["picked"] for item in picks.progress(db, outbound).values())
    outbound.status = "local_cancelled"
    db.commit()
    assert send("view").status_code == 409
    assert send("pick", pick=pick).status_code == 409


def test_mobile_progress_reads_warehouse_picks_without_extending_session(db, station, people):
    from datetime import timedelta
    from app.core.time import beijing_now
    from app.shipping_inspection.models import ShippingStationSession
    from app.shipping_inspection.station_service import lot_progress, StationError

    send, _, pick, _, _, _, actor, outbound = station
    login, operator, _ = people
    now = beijing_now()
    session = ShippingStationSession(id="phone", login_user_id=login.id, operator_user_id=operator.id,
        operator_name=operator.real_name, outbound_record_id=f"local-{outbound.id}", scan_request_id="phone-1",
        created_at=now, last_active_at=now, expires_at=now + timedelta(hours=1))
    db.add(session)
    db.commit()
    response = send("pick", pick=pick)
    assert response.status_code == 200
    with pytest.raises(ValueError, match="仅可撤销本人"):
        picks.undo_one(db, outbound, actor_id=actor.id, session_id=session.id, pick_id=response.json()["data"]["pick_id"])
    result = lot_progress(db, login.id, session.id)
    assert result["lot_pick_enabled"] is True
    assert result["lot_progress"][str(pick["invoice_item_id"])] == {"ordered": 9, "picked": 6}
    assert session.last_active_at == now
    session.ended_at = now
    db.flush()
    with pytest.raises(StationError):
        lot_progress(db, login.id, session.id)

def test_repeated_sku_can_target_a_specific_line(db, station):
    from app.invoice.models import InvoiceItem

    send, _, pick, _, _, sku, _, outbound = station
    extra = InvoiceItem(invoice_id=outbound.invoice_id, local_sku_id=sku.id, quantity=2,
                        product_name="Weft", product_display="Weft", color="#1", length="18")
    db.add(extra)
    db.flush()
    line_id = extra.id
    outbound.payload = {**outbound.payload, "items": [{**outbound.payload["items"][0], "model": "B10"},
                        {"invoice_item_id": line_id, "local_sku_id": sku.id, "qty": 2, "model": "B3"}]}
    db.commit()
    assert send("view").json()["data"]["items"][0]["invoice_item_id"] == line_id
    assert send("preview", code=pick["code"]).json()["data"]["invoice_item_id"] == line_id
    assert send("preview", code=pick["code"], invoice_item_id=pick["invoice_item_id"]).json()["data"]["maximum"] == 7
    data = send("preview", code=pick["code"], invoice_item_id=line_id).json()["data"]
    assert data["maximum"] == 2 and data["invoice_item_id"] == line_id
    assert send("preview", code=pick["code"], invoice_item_id=9999999).status_code == 409
    progress = send("pick", pick={**pick, "quantity": 2, "invoice_item_id": line_id}).json()["data"]["progress"]
    assert progress[str(line_id)]["picked"] == 2 and progress[str(pick["invoice_item_id"])]["picked"] == 0
