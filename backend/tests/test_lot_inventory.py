from datetime import date

import pytest
from sqlalchemy import select, text

from app.catalog.models import CatalogProduct, CatalogSku
from app.core.time import beijing_now
from app.factory_inbound.models import Line, Note
from app.inventory.models import StockBalance, Warehouse
from app.inventory.reservation_service import consume_line, reserve_line
from app.inventory.schemas import DocumentCreate
from app.inventory.service import list_balances, post_document
from app.invoice.models import Invoice, InvoiceItem
from app.invoice.settlement_models import ShipmentOutbound, ShipmentSettlement
from app.lot_inventory import arrivals, codes, cutover, picks, service
from app.lot_inventory.models import LotPick, StockLot
from app.lot_inventory.schemas import ConfirmArrival, Cutover, LotOperation, OpeningFreeze, PickInput, Undo
from app.qr_inventory.models import StockLabel, StockLabelPrintJob


def seed(db):
    from app.auth.models import ArkUser
    from app.commerce_transition import service as transition
    from app.commerce_transition.models import PlatformPolicy

    policy = db.get(PlatformPolicy, 1)
    transition.set_writer_receipt(db, "isolated-lot", 1, "compatible", {"enforced": True})
    transition.set_policy(db, phase="local_only", expected_version=policy.version,
                          inventory_evidence={"all_writers": ["isolated-lot"]})
    wh = Warehouse(code="LOTWH", name="批次仓")
    user = ArkUser(username="lot-keeper", real_name="批次仓管", password_hash="test")
    product = CatalogProduct(code="STYLE", name="B3 Weft", display_name="Weft", model="B3 Extended Weft")
    db.add_all([wh, product, user])
    db.flush()
    sku = CatalogSku(product_id=product.id, code="TEST-SKU", color="#1", size="18", unit="piece", weight_grams=20)
    place = StockLabel(code="P-TEST-LOT", warehouse_id=wh.id, kind="place", place_name="A-01", status="active")
    db.add_all([sku, place])
    db.flush()
    return wh, sku, place, user


@pytest.fixture
def lot_env(db):
    return seed(db)


def opening(db, wh, sku, place, user, rows=(("FIRST", 7), ("SECOND", 5))):
    stock = post_document(db, DocumentCreate(kind="opening", reason="原库存", idempotency_key="baseline",
                          lines=[{"warehouse_id": wh.id, "sku_id": sku.id, "quantity": 10}]), actor_id=user.id)
    cutover.freeze_for_count(db, OpeningFreeze(warehouse_id=wh.id, expected_version=wh.version, freeze=True))
    body = Cutover(request_key="cutover", warehouse_id=wh.id, expected_version=wh.version, counted_date="2026-12-10",
                   rows=[{"sku_id": sku.id, "batch_no": batch, "quantity": qty, "place_id": place.id} for batch, qty in rows])
    result = cutover.cutover(db, body, user.id)
    assert result["ok"] and result["document_id"] != stock.id
    assert cutover.cutover(db, body, user.id) == result
    return result


def op(db, warehouse, sku, actor, action, key, quantity=0, **fields):
    body = LotOperation(request_key=key, warehouse_id=warehouse.id, sku_id=sku.id, batch_no=fields.pop("batch_no", "FIRST"),
                        quantity=quantity, action=action, **fields)
    return service.execute(db, body, actor.id)


def balance(db, warehouse, sku):
    return db.scalar(select(StockBalance).filter_by(warehouse_id=warehouse.id, sku_id=sku.id, quality="sellable"))


def order(db, wh, sku, user, name, quantity):
    head = Invoice(invoice_no=name, transaction_mode="local", commerce_status="confirmed", order_type="spot",
                   customer_id="FIXTURE", customer_name="Test", invoice_date=date(2026, 12, 10))
    db.add(head)
    db.flush()
    line = InvoiceItem(invoice_id=head.id, local_sku_id=sku.id, quantity=quantity, product_name="Weft",
                       product_display="Weft", color="#1", length="18")
    settlement = ShipmentSettlement(invoice_id=head.id, sequence=1, settlement_no=name, state="ready", is_final=1, quote={},
                                    quote_hash="q", request_key=name, request_hash=name, created_by=user.id)
    db.add_all([line, settlement])
    db.flush()
    shipment = ShipmentOutbound(settlement_id=settlement.id, invoice_id=head.id, outbound_no=name, status="local_ready",
        payload={"transaction_mode": "local", "warehouse_id": wh.id,
                 "items": [{"invoice_item_id": line.id, "local_sku_id": sku.id, "qty": quantity}]}, payload_hash=name)
    db.add(shipment)
    db.flush()
    return line, shipment


def test_station_search_exact_color_and_all_results(db, lot_env):
    wh, sku, *_ = lot_env
    opening(db, *lot_env)
    product = CatalogProduct(code="SERIES", model="Genius Weft", name="Genius Weft/18/#1/20g",
                             display_name="Genius Weft / 20g")
    db.add(product)
    db.flush()
    for i in range(32):
        db.add(CatalogSku(product_id=product.id, code=f"GW-{i}", size="18", color="#1", weight_grams=20))
    for i, color in enumerate(("#1B", "#10", "#1006", "#1/2", "#30/22", "#1006&#9ATP9A/613", "#1B/#613")):
        db.add(CatalogSku(product_id=product.id, code=f"OTHER-{i}", size="18", color=color, weight_grams=20))
    db.add(CatalogSku(product_id=product.id, code="INACTIVE", size="18", color="#1", active=False))
    db.flush()
    rows = service.search(db, wh.id, "#1")
    assert [row["sku_code"] for row in rows] == [sku.code, *(f"GW-{i}" for i in range(32))]
    assert rows[0]["batches"] == [{"batch_no": "FIRST", "on_hand": 7}, {"batch_no": "SECOND", "on_hand": 5}]
    assert rows[-1]["batches"] == []
    for term, code in [("#1b", "OTHER-0"), ("#10", "OTHER-1"), ("#30/22", "OTHER-4"),
                       ("#1006&#9ATP9A/613", "OTHER-5"), ("test-sku", sku.code),
                       ("Genius/18/#1B/#613/20g", "OTHER-6")]:
        assert [r["sku_code"] for r in service.search(db, wh.id, term)] == [code]
    assert not service.search(db, wh.id, "#30")
    for empty in ("%", "", "  ", "，、", "///", "#"):
        assert not service.search(db, wh.id, empty)
    other = Warehouse(code="OTHER", name="其他仓库")
    db.add(other)
    db.flush()
    assert service.search(db, other.id, sku.code)[0]["batches"] == [
        {"batch_no": "FIRST", "on_hand": 0}, {"batch_no": "SECOND", "on_hand": 0}]


def test_station_search_numeric_model_and_size_units(db, lot_env):
    wh, sku, *_ = lot_env
    product = db.get(CatalogProduct, sku.product_id)
    product.model = "Genius 360"
    sku.size = "18 inch"
    db.add(CatalogSku(product_id=product.id, code="613", size="4 mm", color="#1"))
    db.flush()
    for term, code in [("Genius 360 18 in #1", sku.code), ("#1 18", sku.code),
                       ("4 mm #1", "613"), ("613 #1", "613")]:
        assert [r["sku_code"] for r in service.search(db, wh.id, term)] == [code]
    assert not service.search(db, wh.id, "36 #1")


def test_station_search_combines_model_size_color_weight(db, lot_env):
    wh, sku, *_ = lot_env
    for code, size, weight in [("LONG", "118", 20), ("HEAVY", "18", 120), ("LIGHT", "18", 2.5),
                               ("FINE", "18", 0.8), ("BEAD", "4mm", None)]:
        db.add(CatalogSku(product_id=sku.product_id, code=code, size=size, color="#1", weight_grams=weight))
    db.flush()
    for term, code in [("B3 Weft 18 #1 20g", sku.code), ("＃１，20 克 18寸 extended", sku.code),
                       ('18" #1 20.0G', sku.code), ("Weft/18/#1/20g", sku.code),
                       ("#1 18 2.5g", "LIGHT"), ("0.8g", "FINE"), ("4mm #1", "BEAD")]:
        assert [r["sku_code"] for r in service.search(db, wh.id, term)] == [code]
    assert not service.search(db, wh.id, "Another 18 #1 20g")
    assert not service.search(db, wh.id, "#1 18 2g")


def test_cutover_counts_difference_idempotency_and_retired_writers(db, lot_env):
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    assert balance(db, wh, sku).on_hand == 12
    assert wh.lot_activated and not wh.qr_tracked
    with pytest.raises(ValueError, match="扫码仓"):
        post_document(db, DocumentCreate(kind="receipt", reason="旧入口", idempotency_key="legacy-receipt",
            lines=[{"warehouse_id": wh.id, "sku_id": sku.id, "quantity": 2}]), actor_id=actor.id)
    assert cutover.reconcile(db, wh.id)["ok"]
    result = op(db, wh, sku, actor, "inbound_adjust", "in-plus", 3, place_id=place.id, copies=2)
    assert result == op(db, wh, sku, actor, "inbound_adjust", "in-plus", 3, place_id=place.id, copies=2)
    assert balance(db, wh, sku).on_hand == 15
    job = db.get(StockLabelPrintJob, result["print_job"]["id"])
    assert job.copies == 2 and job.payload_text.count(result["lot"]["code"]) == 2
    assert job.payload_text.count("FIRST") >= 4
    import json
    assert job.protocol == "PDF" and all(item["inverse"] for item in json.loads(job.payload_text))
    service.undo(db, Undo(warehouse_id=wh.id, document_id=result["document_id"], request_key="undo"), actor.id)
    assert job.status == "cancelled"
    assert balance(db, wh, sku).on_hand == 12
    assert cutover.reconcile(db, wh.id)["ok"]


def test_stale_count_and_frozen_stock(db, lot_env):
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    original = service.resolve(db, wh.id, sku_id=sku.id, batch_no="FIRST")
    op(db, wh, sku, actor, "freeze", "freeze", 3, reason="待检")
    assert balance(db, wh, sku).frozen_manual == 3
    with pytest.raises(ValueError, match="刚有人"):
        op(db, wh, sku, actor, "count", "stale", 6, reason="复盘", expected_version=original["version"])
    with pytest.raises(ValueError, match="最多可操作"):
        op(db, wh, sku, actor, "outbound_adjust", "take", 5, reason="调出")
    assert cutover.reconcile(db, wh.id)["ok"]
    op(db, wh, sku, actor, "unfreeze", "thaw", 3, reason="合格")
    assert balance(db, wh, sku).frozen_manual == 0


def test_pick_exposure_and_formal_shipment_are_transactional(db, lot_env):
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    line, shipment = order(db, wh, sku, actor, "SHIP", 8)
    reserve_line(db, line.id, wh.id, 8, "reserve", actor.id)
    code = codes.make_code(sku.code, "FIRST")
    b = PickInput(request_id="pick1", code=code, invoice_item_id=line.id, quantity=7)
    result = picks.confirm(db, shipment, b, actor.id, "station")
    assert picks.confirm(db, shipment, b, actor.id, "station") == result
    assert balance(db, wh, sku).on_hand == 12
    assert balance(db, wh, sku).reserved == 8
    assert service.resolve(db, wh.id, code=code)["available"] == 0
    with pytest.raises(ValueError, match="还未拣齐"):
        consume_line(db, line.id, wh.id, 8, "ship", "shipment", actor.id, lot_outbound_id=shipment.id)
    picks.confirm(db, shipment, PickInput(request_id="pick2", code=codes.make_code(sku.code, "SECOND"),
                                          invoice_item_id=line.id, quantity=1), actor.id, "station")
    picks.require_complete(db, shipment)
    consume_line(db, line.id, wh.id, 8, "ship", "shipment", actor.id, lot_outbound_id=shipment.id)
    assert (balance(db, wh, sku).on_hand, balance(db, wh, sku).reserved) == (4, 0)
    assert all(row.status == "shipped" for row in db.scalars(select(LotPick)))
    assert cutover.reconcile(db, wh.id)["ok"]


def test_unreserved_pick_cannot_be_taken_from_another_batch(db, lot_env):
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    line, shipment = order(db, wh, sku, actor, "UNRESERVED", 7)
    other, _ = order(db, wh, sku, actor, "OTHER", 7)
    reserve_line(db, other.id, wh.id, 7, "other-reserve", actor.id)
    code = codes.make_code(sku.code, "FIRST")
    assert picks.preview(db, shipment, code)["maximum"] == 5
    picks.confirm(db, shipment, PickInput(request_id="pick", code=code, invoice_item_id=line.id, quantity=5), actor.id, "station")
    assert list_balances(db, warehouse_id=wh.id)[0]["available"] == 0
    with pytest.raises(ValueError, match="最多可操作 0"):
        op(db, wh, sku, actor, "outbound_adjust", "wrong", 1, batch_no="SECOND", reason="出库")
    picks.release(db, shipment, actor.id)
    op(db, wh, sku, actor, "outbound_adjust", "take", 1, batch_no="SECOND", reason="出库")
    assert cutover.reconcile(db, wh.id)["ok"]


def test_factory_arrival_partial_receipt_limit_and_reversal(db, lot_env):
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    user = {"sub": str(actor.id), "roles": ["super_admin"], "permissions": []}
    note = Note(inbound_no="FI20261210-001", factory_code="test", delivery_no="123",
                scan_path="fixture", recognition_status="done", recognition_attempt_id="fixture",
                recognition_queued_at=beijing_now(), created_by=actor.id)
    db.add(note)
    db.flush()
    line = Line(note_id=note.id, line_no=1, raw={}, values={}, match_status="matched", match_data={},
                selected=True, created_by=actor.id)
    db.add(line)
    db.flush()
    arrivals.confirm(db, note.id, ConfirmArrival(warehouse_id=wh.id, version=note.version,
        lines=[{"line_id": line.id, "sku_id": sku.id, "batch_no": "ARR-01", "quantity": 4}]), user)
    def receipt(key, quantity):
        return service.execute(db, LotOperation(action="inbound_arrival", request_key=key, warehouse_id=wh.id,
            arrival_line_id=line.id, quantity=quantity, place_id=place.id), actor.id)
    receipt("first", 2)
    with pytest.raises(ValueError, match="多到 1"):
        receipt("over", 3)
    result = receipt("finish", 2)
    assert note.status == "received" and line.local_received_qty == 4
    service.undo(db, Undo(warehouse_id=wh.id, document_id=result["document_id"], request_key="undo-arr"), actor.id)
    assert note.status == "pending_receipt" and line.local_received_qty == 2
    assert cutover.reconcile(db, wh.id)["ok"]
    assert db.scalar(select(StockLot.id).filter_by(batch_no="ARR-01")) is not None


@pytest.mark.parametrize(("instant", "expected_day"), [("2026-12-09T15:59:59+00:00", 9), ("2026-12-09T16:00:00+00:00", 10)])
def test_label_normalization_legacy_and_beijing_timestamp(db, lot_env, monkeypatch, instant, expected_day):
    from datetime import datetime
    from app.core import time
    from app.lot_inventory.models import LotMovement
    from zoneinfo import ZoneInfo

    class ServerClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(instant).astimezone(tz or ZoneInfo("America/New_York"))

    monkeypatch.setattr(time, "datetime", ServerClock)
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    code = codes.make_code(sku.code, " abc-23 ")
    assert codes.parse_code(code) == (sku.code, "ABC-23")
    with pytest.raises(ValueError, match="旧标签"):
        codes.parse_code("L-TEST-TEST")
    result = op(db, wh, sku, actor, "inbound_adjust", "time-test", 1, batch_no="ABC-23", place_id=place.id, copies=1)
    assert db.get(LotMovement, result["movement_id"]).created_at.day == expected_day
    assert db.get(StockLabelPrintJob, result["print_job"]["id"]).created_at.day == expected_day
    assert service.history(db, wh.id, today=True)[0]["created_at"].startswith(f"2026-12-{expected_day:02}")


def test_cutover_rolls_back_lots_staging_and_activation_together(db, lot_env):
    from sqlalchemy.exc import IntegrityError
    from app.lot_inventory.models import LotBalance, LotMovement

    wh, sku, place, user = lot_env
    db.execute(text("""
        CREATE TRIGGER block_lot_switch BEFORE UPDATE OF lot_activated ON ark_warehouses
        WHEN NEW.lot_activated = 1
        BEGIN SELECT RAISE(ABORT, 'test failed activation'); END
    """))
    cutover.freeze_for_count(db, OpeningFreeze(warehouse_id=wh.id, expected_version=wh.version, freeze=True))
    body = Cutover(request_key="cutover", warehouse_id=wh.id, expected_version=wh.version, counted_date="2026-12-10",
        rows=[{"sku_id": sku.id, "quantity": 5, "place_id": place.id}])
    with pytest.raises(IntegrityError, match="failed activation"):
        cutover.cutover(db, body, user.id)
    assert not wh.lot_activated and wh.lot_count_frozen and not wh.qr_tracked
    assert db.scalar(select(LotBalance.id)) is None
    assert db.scalar(select(LotMovement.id)) is None
    assert db.scalar(select(StockLabelPrintJob.id)) is None
    assert balance(db, wh, sku) is None


def test_print_qr_geometry_keeps_four_module_quiet_zone():
    from app.qr_inventory.print_service import LABEL_W, _qr_layout

    long_code = codes.make_code("S" * 64, "N" * 24)
    assert len(long_code.encode()) == 102
    x, y, cell, text_end = _qr_layout(long_code)
    assert (x - text_end, LABEL_W - (x + cell * 41)) == (4 * cell, 4 * cell)
    assert y > 0


def test_old_pilot_flag_never_activates_lots_without_full_cutover(db, lot_env):
    wh, sku, place, actor = lot_env
    wh.qr_tracked = True
    db.flush()
    post_document(db, DocumentCreate(kind="receipt", idempotency_key="old", reason="旧试点过账",
        lines=[{"warehouse_id": wh.id, "sku_id": sku.id, "quantity": 10}]), actor_id=actor.id)
    with pytest.raises(ValueError, match="未启用批次管理"):
        service.resolve(db, wh.id, sku_id=sku.id, batch_no="FIRST")
    cutover.freeze_for_count(db, OpeningFreeze(warehouse_id=wh.id, expected_version=wh.version, freeze=True))
    with pytest.raises(ValueError, match="出入库已暂停"):
        post_document(db, DocumentCreate(kind="receipt", idempotency_key="during", reason="暂停期间",
            lines=[{"warehouse_id": wh.id, "sku_id": sku.id, "quantity": 1}]), actor_id=actor.id)
    body = Cutover(request_key="convert-old", warehouse_id=wh.id, expected_version=wh.version, counted_date="2026-12-10",
        rows=[{"sku_id": sku.id, "place_id": place.id, "batch_no": "FIRST", "quantity": 10}])
    assert cutover.cutover(db, body, actor.id)["ok"]
    assert wh.qr_tracked and wh.lot_activated and not wh.lot_count_frozen
    assert balance(db, wh, sku).on_hand == 10


def test_lot_http_copies_require_print_permission_and_print_role_cannot_receive(db, lot_env):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.auth.dependencies import get_current_user
    from app.core.database import get_db
    from app.lot_inventory.router import router
    from tests.authority_helpers import seed_authority

    wh, sku, place, writer = lot_env
    opening(db, *lot_env)
    printer_id = writer.id + 1
    seed_authority(db, writer.id, "inventory:write")
    seed_authority(db, printer_id, "inventory:print")
    claims = {"sub": str(writer.id), "permissions": ["inventory:write"]}
    ids = wh.id, sku.id, place.id
    db.commit()

    def request_db():
        db.rollback()
        try:
            yield db
        finally:
            db.rollback()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: claims
    app.dependency_overrides[get_db] = request_db
    body = {"warehouse_id": ids[0], "sku_id": ids[1], "place_id": ids[2], "batch_no": "FIRST",
            "action": "inbound_adjust", "request_key": "rbac", "quantity": 1, "copies": 1}
    with TestClient(app) as client:
        assert client.post("/operations", json=body).status_code == 403
        claims.update(sub=str(printer_id), permissions=["inventory:print"])
        assert client.post("/operations", json={**body, "copies": None}).status_code == 403
        assert client.post("/operations", json={**body, "action": "print"}).status_code == 200


def test_lot_identity_is_shared_across_warehouses_and_places_stay_locked(db, lot_env):
    wh, sku, place, actor = lot_env
    opening(db, *lot_env)
    second = Warehouse(code="LOT-OTHER", name="第二仓")
    db.add(second)
    db.flush()
    other_place = StockLabel(code="P-OTHER-LOT", warehouse_id=second.id, kind="place", place_name="B-01", status="active")
    new_place = StockLabel(code="P-NEW-LOT", warehouse_id=wh.id, kind="place", place_name="A-02", status="active")
    db.add_all([other_place, new_place])
    db.flush()
    cutover.freeze_for_count(db, OpeningFreeze(warehouse_id=second.id, expected_version=second.version, freeze=True))
    cutover.cutover(db, Cutover(request_key="open-second-warehouse", warehouse_id=second.id, expected_version=second.version,
        counted_date="2026-12-10", rows=[]), actor.id)
    source = service.resolve(db, wh.id, sku_id=sku.id, batch_no="FIRST")
    second_result = op(db, second, sku, actor, "inbound_adjust", "receipt-other", 2, place_id=other_place.id)
    assert second_result["lot"]["code"] == source["code"]
    assert second_result["lot"]["lot_id"] == source["lot_id"]
    assert second_result["lot"]["place_id"] != source["place_id"]
    with pytest.raises(ValueError, match="已有仓位"):
        op(db, wh, sku, actor, "inbound_adjust", "wrong-place", 1, place_id=new_place.id)
    op(db, wh, sku, actor, "relocate", "move-batch", place_id=new_place.id)
    assert service.resolve(db, wh.id, code=source["code"])["place_id"] == new_place.id
    assert service.resolve(db, second.id, code=source["code"])["place_id"] == other_place.id
    assert cutover.reconcile(db, wh.id)["ok"]
    assert cutover.reconcile(db, second.id)["ok"]


def test_old_print_and_box_state_gate_cutover_without_losing_a_job(db, lot_env):
    from app.qr_inventory.models import StockLabelBox

    wh, sku, place, actor = lot_env
    doc = post_document(db, DocumentCreate(kind="receipt", idempotency_key="old-receipt", reason="旧货品",
        lines=[{"warehouse_id": wh.id, "sku_id": sku.id, "quantity": 3}]), actor_id=actor.id)
    job = StockLabelPrintJob(warehouse_id=wh.id, reason="inbound", label_count=2, status="printing")
    box = StockLabelBox(code="D-TEST-PENDING", warehouse_id=wh.id, document_id=doc.id, status="pending_exit")
    db.add_all([job, box])
    db.flush()
    cutover.freeze_for_count(db, OpeningFreeze(warehouse_id=wh.id, expected_version=wh.version, freeze=True))
    body = Cutover(request_key="opening", warehouse_id=wh.id, expected_version=wh.version, counted_date="2026-12-10",
        rows=[{"sku_id": sku.id, "quantity": 3, "place_id": place.id}])
    with pytest.raises(ValueError, match="正在打印"):
        cutover.cutover(db, body, actor.id)
    job.status = "generated"
    with pytest.raises(ValueError, match="尚未开始"):
        cutover.cutover(db, body, actor.id)
    cancel_jobs = body.model_copy(update={"void_queued_legacy_jobs": True})
    with pytest.raises(ValueError, match="待放行箱码"):
        cutover.cutover(db, cancel_jobs, actor.id)
    assert job.status == "generated" and not wh.lot_activated
    box.status = "exited"
    assert cutover.cutover(db, cancel_jobs, actor.id)["ok"]
    assert job.status == "cancelled" and job.finished_at is not None
