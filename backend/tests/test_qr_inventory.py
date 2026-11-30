"""Comprehensive tests for QR-label warehouse inventory: codes, unit/lot flows, invariants, RBAC, Beijing time."""

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.catalog.models import CatalogProduct, CatalogSku
from app.core.database import get_db
from app.inventory.models import StockBalance, Warehouse
from app.qr_inventory import count_service, service
from app.qr_inventory.codes import generate_code, parse_and_validate_code
from app.qr_inventory.models import StockLabel, StockLabelBox, StockLabelCount, StockLabelMovement
from app.qr_inventory.router import router as qr_router
from app.qr_inventory.schemas import (
    CountDecisionRequest,
    CountScanItem,
    CountSubmitRequest,
    InboundConfirmRequest,
    InboundPrintRequest,
    OpeningCommitRequest,
    OpeningLine,
    OutboundCommitRequest,
    OutboundItem,
    PlaceCreate,
    ReprintRequest,
    SkuCardCreate,
    TransferCommitRequest,
    TransferItem,
)


@pytest.fixture
def qr_env(db):
    from app.commerce_transition.models import PlatformPolicy
    from app.commerce_transition import service as transition

    current = db.get(PlatformPolicy, 1)
    if current.phase == "legacy_only":
        transition.set_writer_receipt(db, "isolated-native-fixture", 1, "compatible", {"enforced": True})
        transition.set_policy(
            db,
            phase="local_only",
            expected_version=current.version,
            inventory_evidence={"all_writers": ["isolated-native-fixture"]},
        )

    user = ArkUser(username="qr_worker", password_hash="synthetic", real_name="仓库小王")
    p_weft = CatalogProduct(code="WEFT20", name="Genius Weft 20g", display_name="Genius Weft 20g", kind="hair")
    p_flat = CatalogProduct(code="FLAT1G", name="平型接发 1g", display_name="平型接发 1g", kind="hair")
    wh_main = Warehouse(code="MAIN", name="主仓")
    wh_sub = Warehouse(code="SUB", name="二号仓")
    db.add_all([user, p_weft, p_flat, wh_main, wh_sub])
    db.flush()

    sku_unit = CatalogSku(product_id=p_weft.id, code="WEFT-20-62", color="#62", size="20inch", unit="piece")
    sku_lot = CatalogSku(product_id=p_flat.id, code="FLAT-1G-62", color="#62", size="18inch", unit="gram")
    db.add_all([sku_unit, sku_lot])
    db.flush()

    place_a = service.create_place(db, PlaceCreate(warehouse_id=wh_main.id, name="A-01 货架 1 层", zone="A"), actor_id=user.id)
    place_b = service.create_place(db, PlaceCreate(warehouse_id=wh_main.id, name="B-02 平型区", zone="B"), actor_id=user.id)
    place_sub = service.create_place(db, PlaceCreate(warehouse_id=wh_sub.id, name="S-01 备货区", zone="S"), actor_id=user.id)
    return {
        "user": user,
        "wh_main": wh_main,
        "wh_sub": wh_sub,
        "sku_unit": sku_unit,
        "sku_lot": sku_lot,
        "place_a": place_a,
        "place_b": place_b,
        "place_sub": place_sub,
    }


def _balance(db, wh_id, sku_id):
    bal = db.scalar(
        select(StockBalance).where(
            StockBalance.warehouse_id == wh_id,
            StockBalance.sku_id == sku_id,
            StockBalance.quality == "sellable",
        )
    )
    return bal.on_hand if bal else 0


def test_code_generation_and_check_digit_validation():
    for prefix in ("U", "L", "S", "P", "D"):
        code = generate_code(prefix)
        parsed_prefix, normalized = parse_and_validate_code(code.lower())
        assert parsed_prefix == prefix
        assert normalized == code

        # Corrupt one character -> must fail check digit
        bad = code[:-1] + ("0" if code[-1] != "0" else "1")
        with pytest.raises(ValueError, match="校验"):
            parse_and_validate_code(bad)


def test_inbound_outbound_lot_and_gate_invariants(db, qr_env):
    u = qr_env["user"]
    wh = qr_env["wh_main"]
    sku_unit = qr_env["sku_unit"]
    sku_lot = qr_env["sku_lot"]
    place_a = qr_env["place_a"]
    place_b = qr_env["place_b"]

    # 1. Print 3 unit labels + 1 lot label (320g): stock must stay 0 before confirm!
    printed_unit = service.inbound_print(
        db, InboundPrintRequest(warehouse_id=wh.id, sku_id=sku_unit.id, quantity=3), actor_id=u.id,
    )
    printed_lot = service.inbound_print(
        db, InboundPrintRequest(warehouse_id=wh.id, sku_id=sku_lot.id, quantity=320), actor_id=u.id,
    )
    assert len(printed_unit["labels"]) == 3
    assert len(printed_lot["labels"]) == 1
    assert "QRCODE" in printed_unit["print_job"]["payload_text"]
    assert _balance(db, wh.id, sku_unit.id) == 0
    assert _balance(db, wh.id, sku_lot.id) == 0

    unit_codes = [l["code"] for l in printed_unit["labels"]]
    lot_code = printed_lot["labels"][0]["code"]

    # 2. Confirm inbound onto places -> stock increases & invariants hold
    service.inbound_confirm(
        db,
        InboundConfirmRequest(warehouse_id=wh.id, place_code=place_a["code"], label_codes=unit_codes, idempotency_key="inb-u-1"),
        actor_id=u.id,
    )
    service.inbound_confirm(
        db,
        InboundConfirmRequest(warehouse_id=wh.id, place_code=place_b["code"], label_codes=[lot_code], idempotency_key="inb-l-1"),
        actor_id=u.id,
    )
    assert _balance(db, wh.id, sku_unit.id) == 3
    assert _balance(db, wh.id, sku_lot.id) == 320
    assert service.check_invariants(db, wh.id)["ok"] is True

    # 3. Partial outbound: 2 of 3 units + 40g of 320g lot -> box D- created
    out_res = service.outbound_commit(
        db,
        OutboundCommitRequest(
            warehouse_id=wh.id,
            order_ref="OR-20261130-018",
            items=[
                OutboundItem(code=unit_codes[0], quantity=1),
                OutboundItem(code=unit_codes[1], quantity=1),
                OutboundItem(code=lot_code, quantity=40),
            ],
            idempotency_key="out-1",
        ),
        actor_id=u.id,
    )
    assert _balance(db, wh.id, sku_unit.id) == 1
    assert _balance(db, wh.id, sku_lot.id) == 280
    assert service.check_invariants(db, wh.id)["ok"] is True

    # Duplicate outbound of shipped unit must fail
    with pytest.raises(ValueError, match="已出库"):
        service.outbound_commit(
            db,
            OutboundCommitRequest(
                warehouse_id=wh.id,
                items=[OutboundItem(code=unit_codes[0], quantity=1)],
                idempotency_key="out-dup",
            ),
            actor_id=u.id,
        )

    # Over-limit lot outbound must fail
    with pytest.raises(ValueError, match="不足出库"):
        service.outbound_commit(
            db,
            OutboundCommitRequest(
                warehouse_id=wh.id,
                items=[OutboundItem(code=lot_code, quantity=281)],
                idempotency_key="out-over",
            ),
            actor_id=u.id,
        )

    # 4. Door gate check: D- box passes once, second scan blocked; unshipped & partially-in-stock lot blocked
    box_code = out_res["box"]["code"]
    # Spot check BEFORE box exits -> shipped unit passes, partially-in-stock lot & unshipped unit MUST be blocked!
    spot_shipped = service.gate_verify(db, unit_codes[0], actor_id=u.id)
    assert spot_shipped["passed"] is True
    spot_partial_lot = service.gate_verify(db, lot_code, actor_id=u.id)
    assert spot_partial_lot["passed"] is False
    spot_unshipped = service.gate_verify(db, unit_codes[2], actor_id=u.id)
    assert spot_unshipped["passed"] is False

    pass1 = service.gate_verify(db, box_code, actor_id=u.id)
    assert pass1["passed"] is True
    pass2 = service.gate_verify(db, box_code, actor_id=u.id)
    assert pass2["passed"] is False and "已放行" in pass2["title"]
    # After box has exited, single-label spot check should not keep passing
    spot_after_exit = service.gate_verify(db, unit_codes[0], actor_id=u.id)
    assert spot_after_exit["passed"] is False


def test_transfer_partial_lot_split_and_reprint_replace(db, qr_env):
    u = qr_env["user"]
    wh_main = qr_env["wh_main"]
    wh_sub = qr_env["wh_sub"]
    sku_unit = qr_env["sku_unit"]
    sku_lot = qr_env["sku_lot"]
    place_a = qr_env["place_a"]
    place_b = qr_env["place_b"]
    place_sub = qr_env["place_sub"]

    p_u = service.inbound_print(db, InboundPrintRequest(warehouse_id=wh_main.id, sku_id=sku_unit.id, quantity=1), actor_id=u.id)
    p_l = service.inbound_print(db, InboundPrintRequest(warehouse_id=wh_main.id, sku_id=sku_lot.id, quantity=200), actor_id=u.id)
    u_code = p_u["labels"][0]["code"]
    l_code = p_l["labels"][0]["code"]
    service.inbound_confirm(
        db,
        InboundConfirmRequest(warehouse_id=wh_main.id, place_code=place_a["code"], label_codes=[u_code, l_code], idempotency_key="tr-inb"),
        actor_id=u.id,
    )

    # Partial lot transfer (80g) + full unit transfer to another warehouse -> splits new L- code & posts transfer doc!
    tr_res = service.transfer_commit(
        db,
        TransferCommitRequest(
            target_place_code=place_sub["code"],
            items=[TransferItem(code=u_code), TransferItem(code=l_code, quantity=80)],
            idempotency_key="tr-cross-1",
        ),
        actor_id=u.id,
    )
    assert tr_res["document_id"] is not None
    assert len(tr_res["split_codes"]) == 1
    assert _balance(db, wh_main.id, sku_unit.id) == 0
    assert _balance(db, wh_sub.id, sku_unit.id) == 1
    assert _balance(db, wh_main.id, sku_lot.id) == 120
    assert _balance(db, wh_sub.id, sku_lot.id) == 80
    assert service.check_invariants(db, wh_main.id)["ok"] is True
    assert service.check_invariants(db, wh_sub.id)["ok"] is True

    # Reprint replacement: old code becomes replaced, new code works, old code rejected
    rep = service.reprint_replace(db, ReprintRequest(old_code=u_code, reason="破损"), actor_id=u.id)
    new_code = rep["new_label"]["code"]
    assert new_code != u_code

    resolved_old = service.resolve_code(db, u_code)
    assert resolved_old["label"]["status"] == "replaced"
    assert resolved_old["label"]["replaced_by_code"] == new_code

    with pytest.raises(ValueError, match="作废"):
        service.outbound_commit(
            db,
            OutboundCommitRequest(warehouse_id=wh_sub.id, items=[OutboundItem(code=u_code, quantity=1)], idempotency_key="out-old"),
            actor_id=u.id,
        )

    # Same-warehouse transfer of remaining lot from A to B (no StockDocument needed, place updated)
    same_tr = service.transfer_commit(
        db,
        TransferCommitRequest(target_place_code=place_b["code"], items=[TransferItem(code=l_code)], idempotency_key="tr-same"),
        actor_id=u.id,
    )
    assert same_tr["document_id"] is None
    assert service.resolve_code(db, l_code)["label"]["place_code"] == place_b["code"]
    assert service.check_invariants(db, wh_main.id)["ok"] is True
    assert service.check_invariants(db, wh_sub.id)["ok"] is True


def test_blind_count_variance_approval_and_opening_inventory(db, qr_env):
    u = qr_env["user"]
    wh = qr_env["wh_main"]
    sku_unit = qr_env["sku_unit"]
    sku_lot = qr_env["sku_lot"]
    place_a = qr_env["place_a"]

    # T0 opening inventory: 2 units + 150g lot at place_a
    op = count_service.opening_commit(
        db,
        OpeningCommitRequest(
            warehouse_id=wh.id,
            lines=[
                OpeningLine(place_code=place_a["code"], sku_id=sku_unit.id, quantity=2),
                OpeningLine(place_code=place_a["code"], sku_id=sku_lot.id, quantity=150),
            ],
            idempotency_key="open-t0-1",
        ),
        actor_id=u.id,
    )
    assert op["label_count"] == 3
    assert _balance(db, wh.id, sku_unit.id) == 2
    assert _balance(db, wh.id, sku_lot.id) == 150
    assert service.check_invariants(db, wh.id)["ok"] is True

    labels = db.scalars(select(StockLabel).where(StockLabel.place_id == place_a["id"], StockLabel.status == "in_stock")).all()
    units = [l for l in labels if l.kind == "unit"]
    lot = [l for l in labels if l.kind == "lot"][0]

    # Exact blind count -> completed immediately
    exact = count_service.submit_blind_count(
        db,
        CountSubmitRequest(
            place_code=place_a["code"],
            items=[
                CountScanItem(code=units[0].code, quantity=1),
                CountScanItem(code=units[1].code, quantity=1),
                CountScanItem(code=lot.code, quantity=150),
            ],
        ),
        actor_id=u.id,
    )
    assert exact["status"] == "completed" and exact["variance_count"] == 0

    # Variance blind count: 1 unit missing, lot actually 130g (-20g) -> pending_approval
    var_cnt = count_service.submit_blind_count(
        db,
        CountSubmitRequest(
            place_code=place_a["code"],
            items=[
                CountScanItem(code=units[0].code, quantity=1),
                CountScanItem(code=lot.code, quantity=130),
            ],
        ),
        actor_id=u.id,
    )
    assert var_cnt["status"] == "pending_approval" and var_cnt["variance_count"] == 2
    # Before approval, stock is untouched!
    assert _balance(db, wh.id, sku_unit.id) == 2
    assert _balance(db, wh.id, sku_lot.id) == 150

    # Admin approves -> adjusts stock and labels atomically; invariants still hold!
    approved = count_service.decide_blind_count(
        db,
        var_cnt["id"],
        CountDecisionRequest(approve=True, idempotency_key="cnt-approve-1", remark="复核确认"),
        actor_id=u.id,
    )
    assert approved["status"] == "approved" and approved["document_id"] is not None
    assert _balance(db, wh.id, sku_unit.id) == 1
    assert _balance(db, wh.id, sku_lot.id) == 130
    assert service.check_invariants(db, wh.id)["ok"] is True


def test_http_rbac_and_sku_card_flow(db, qr_env):
    from tests.authority_helpers import seed_authority
    from app.auth.models import ArkRolePermission, ArkUserRole

    user = qr_env["user"]
    wh = qr_env["wh_main"]
    sku_unit = qr_env["sku_unit"]
    user_id, wh_id, sku_id = user.id, wh.id, sku_unit.id
    current = {"sub": str(user_id), "roles": [], "permissions": ["inventory:read", "inventory:print", "inventory:write"]}

    def grant(*perms):
        role_ids = [r.role_id for r in db.query(ArkUserRole).filter_by(user_id=user_id)]
        if role_ids:
            db.query(ArkRolePermission).filter(ArkRolePermission.role_id.in_(role_ids)).delete(synchronize_session=False)
        db.commit()
        seed_authority(db, user_id, *perms)

    grant("inventory:read")
    app = FastAPI()
    app.include_router(qr_router, prefix="/api/qr-inventory")
    app.dependency_overrides[get_current_user] = lambda: current

    def fresh_db():
        db.rollback()
        try:
            yield db
        finally:
            db.rollback()

    app.dependency_overrides[get_db] = fresh_db

    client = TestClient(app)
    assert client.get("/api/qr-inventory/status").status_code == 200
    # Stale JWT claims inventory:print, but live DB only has inventory:read -> 403!
    assert client.post("/api/qr-inventory/sku-cards", json={"warehouse_id": wh_id, "sku_id": sku_id}).status_code == 403

    # Grant live inventory:print + inventory:write (without inventory:read -> scanner read still allowed!)
    grant("inventory:print", "inventory:write")
    current["permissions"] = ["inventory:print", "inventory:write"]
    assert client.get("/api/qr-inventory/status").status_code == 200
    card_res = client.post("/api/qr-inventory/sku-cards", json={"warehouse_id": wh_id, "sku_id": sku_id})
    assert card_res.status_code == 200
    card_code = card_res.json()["data"]["code"]
    resolved = client.get(f"/api/qr-inventory/resolve?code={card_code}")
    assert resolved.status_code == 200 and resolved.json()["data"]["kind"] == "sku"

    # Missing live inventory:admin -> creating place forbidden
    assert client.post("/api/qr-inventory/places", json={"warehouse_id": wh_id, "name": "Z-99"}).status_code == 403


def test_idempotency_replays_raw_reversal_block_and_cross_wh_count(db, qr_env):
    from app.inventory.service import reverse_document
    from app.catalog.schemas import SkuCreate
    from app.catalog.service import update_sku

    u = qr_env["user"]
    wh_main = qr_env["wh_main"]
    wh_sub = qr_env["wh_sub"]
    sku_unit = qr_env["sku_unit"]
    sku_lot = qr_env["sku_lot"]
    place_a = qr_env["place_a"]
    place_b = qr_env["place_b"]
    place_sub = qr_env["place_sub"]

    # 1. Opening replay with same idempotency_key must NOT duplicate labels!
    op_req = OpeningCommitRequest(
        warehouse_id=wh_main.id,
        lines=[
            OpeningLine(place_code=place_a["code"], sku_id=sku_unit.id, quantity=2),
            OpeningLine(place_code=place_a["code"], sku_id=sku_lot.id, quantity=100),
        ],
        idempotency_key="idem-open-1",
    )
    op1 = count_service.opening_commit(db, op_req, actor_id=u.id)
    op2 = count_service.opening_commit(db, op_req, actor_id=u.id)
    assert op1["document_id"] == op2["document_id"]
    assert service.check_invariants(db, wh_main.id)["ok"] is True

    # SKU unit cannot be mutated once StockLabel references it!
    with pytest.raises(ValueError, match="已被业务引用"):
        update_sku(db, sku_unit.id, SkuCreate(code=sku_unit.code, color="#62", size="20inch", unit="gram"))

    # Raw reverse_document on qr_* StockDocument must be rejected!
    with pytest.raises(ValueError, match="二维码扫码单据"):
        reverse_document(db, op1["document_id"], "rev-qr-1", "test block", u.id)

    lot = db.scalar(select(StockLabel).where(StockLabel.sku_id == sku_lot.id, StockLabel.status == "in_stock"))
    unit = db.scalar(select(StockLabel).where(StockLabel.sku_id == sku_unit.id, StockLabel.status == "in_stock"))

    # 2. Partial lot outbound replay must NOT deduct twice or mint a second box!
    out_req = OutboundCommitRequest(
        warehouse_id=wh_main.id,
        items=[OutboundItem(code=lot.code, quantity=40)],
        idempotency_key="idem-out-lot",
    )
    r1 = service.outbound_commit(db, out_req, actor_id=u.id)
    r2 = service.outbound_commit(db, out_req, actor_id=u.id)
    assert r1["box"]["code"] == r2["box"]["code"]
    assert _balance(db, wh_main.id, sku_lot.id) == 60
    assert service.check_invariants(db, wh_main.id)["ok"] is True

    # Reusing same idempotency_key with different qty must fail!
    with pytest.raises(ValueError, match="幂等键"):
        service.outbound_commit(
            db,
            OutboundCommitRequest(
                warehouse_id=wh_main.id,
                items=[OutboundItem(code=lot.code, quantity=20)],
                idempotency_key="idem-out-lot",
            ),
            actor_id=u.id,
        )

    # 3. Same-warehouse partial lot transfer replay must NOT split twice!
    tr_req = TransferCommitRequest(
        target_place_code=place_b["code"],
        items=[TransferItem(code=lot.code, quantity=20)],
        idempotency_key="idem-tr-same",
    )
    t1 = service.transfer_commit(db, tr_req, actor_id=u.id)
    t2 = service.transfer_commit(db, tr_req, actor_id=u.id)
    assert t1["split_codes"] == t2["split_codes"]
    assert service.check_invariants(db, wh_main.id)["ok"] is True

    # 4. Cross-warehouse unexpected label in blind count adjusts BOTH warehouses cleanly!
    cross_cnt = count_service.submit_blind_count(
        db,
        CountSubmitRequest(place_code=place_sub["code"], items=[CountScanItem(code=unit.code, quantity=1)]),
        actor_id=u.id,
    )
    assert cross_cnt["status"] == "pending_approval"
    dec1 = count_service.decide_blind_count(
        db, cross_cnt["id"], CountDecisionRequest(approve=True, idempotency_key="idem-cnt-cross"), actor_id=u.id,
    )
    dec2 = count_service.decide_blind_count(
        db, cross_cnt["id"], CountDecisionRequest(approve=True, idempotency_key="idem-cnt-cross"), actor_id=u.id,
    )
    assert dec1["document_id"] == dec2["document_id"]
    assert _balance(db, wh_main.id, sku_unit.id) == 1
    assert _balance(db, wh_sub.id, sku_unit.id) == 1
    assert service.check_invariants(db, wh_main.id)["ok"] is True
    assert service.check_invariants(db, wh_sub.id)["ok"] is True


def test_outbound_reconciles_local_invoice_reservation_and_shipped_qty(db, qr_env):
    from datetime import date
    from app.invoice.models import Invoice, InvoiceItem
    from app.inventory.reservation_service import reserve_line

    u = qr_env["user"]
    wh = qr_env["wh_main"]
    sku_unit = qr_env["sku_unit"]
    place_a = qr_env["place_a"]

    count_service.opening_commit(
        db,
        OpeningCommitRequest(
            warehouse_id=wh.id,
            lines=[OpeningLine(place_code=place_a["code"], sku_id=sku_unit.id, quantity=3)],
            idempotency_key="open-res-1",
        ),
        actor_id=u.id,
    )
    inv = Invoice(
        invoice_no="OR-LOCAL-9001",
        transaction_mode="local",
        commerce_status="confirmed",
        customer_id="C1",
        customer_name="Test Buyer",
        invoice_date=date(2026, 11, 30),
    )
    db.add(inv)
    db.flush()
    item = InvoiceItem(
        invoice_id=inv.id,
        product_name="Genius Weft",
        product_display="Genius Weft 20g #62",
        color="#62",
        length="20inch",
        local_sku_id=sku_unit.id,
        quantity=3,
    )
    db.add(item)
    db.flush()
    reserve_line(db, item.id, wh.id, 3, "res-9001", u.id)

    # Order code resolves exact remaining need
    resolved = service.resolve_code(db, "O-OR-LOCAL-9001")
    assert resolved["kind"] == "order"
    assert resolved["order"]["lines"][0]["need"] == 3

    # Pick 2 of 3 units against the reserved order -> succeeds without "已被订单预占" error!
    units = db.scalars(select(StockLabel).where(StockLabel.sku_id == sku_unit.id, StockLabel.status == "in_stock")).all()
    service.outbound_commit(
        db,
        OutboundCommitRequest(
            warehouse_id=wh.id,
            order_ref="OR-LOCAL-9001",
            items=[OutboundItem(code=units[0].code, quantity=1), OutboundItem(code=units[1].code, quantity=1)],
            idempotency_key="out-res-9001",
        ),
        actor_id=u.id,
    )
    db.refresh(item)
    assert item.stock_shipped_quantity == 2
    assert item.stock_reserved_quantity == 1
    assert _balance(db, wh.id, sku_unit.id) == 1
    assert service.check_invariants(db, wh.id)["ok"] is True

    # Re-resolving order now shows remaining 1 piece!
    resolved2 = service.resolve_code(db, "O-OR-LOCAL-9001")
    assert resolved2["order"]["lines"][0]["need"] == 1


@pytest.mark.parametrize(
    "instant,expected",
    [
        ("2026-10-02T15:59:59+00:00", "2026-10-02T23:59:59"),
        ("2026-10-02T16:00:00+00:00", "2026-10-03T00:00:00"),
    ],
)
def test_qr_timestamps_use_beijing_on_non_beijing_server(db, qr_env, monkeypatch, instant, expected):
    from app.core import time as business_time

    fixed = datetime.fromisoformat(instant)

    class ServerDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz or ZoneInfo("America/New_York"))

    monkeypatch.setattr(business_time, "datetime", ServerDateTime)
    res = service.inbound_print(
        db,
        InboundPrintRequest(warehouse_id=qr_env["wh_main"].id, sku_id=qr_env["sku_unit"].id, quantity=1),
        actor_id=qr_env["user"].id,
    )
    lbl = db.scalar(select(StockLabel).where(StockLabel.code == res["labels"][0]["code"]))
    mv = db.scalar(select(StockLabelMovement).where(StockLabelMovement.label_id == lbl.id))
    assert lbl.created_at.isoformat() == expected
    assert mv.created_at.isoformat() == expected
