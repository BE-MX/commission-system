"""QR schema constraints, historical backfill, and ordinary inventory regression."""

from datetime import datetime
from pathlib import Path
from runpy import run_path
from unittest.mock import Mock, call
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError

from app.catalog.models import CatalogProduct, CatalogSku
from app.commerce_transition import service as transition
from app.commerce_transition.models import PlatformPolicy
from app.core import time as business_time
from app.inventory import service as inventory
from app.inventory.models import StockBalance, StockLedger, Warehouse
from app.inventory.schemas import DocumentCreate, MovementLine
from app.qr_inventory.models import (
    StockLabel,
    StockLabelAllocation,
    StockLabelBox,
    StockLabelIssue,
    StockLabelMovement,
)


@pytest.fixture
def label_revision():
    revision_path = Path(__file__).resolve().parents[1] / "alembic/versions/294_qr_label_allocations_issues.py"
    return run_path(str(revision_path))


@pytest.fixture
def warehouse_sku(db):
    warehouse = Warehouse(code="SCHEMA", name="二维码结构测试仓")
    product = CatalogProduct(code="SCHEMA-P", name="测试产品", display_name="测试产品", kind="hair")
    db.add_all([warehouse, product])
    db.flush()
    sku = CatalogSku(product_id=product.id, code="SCHEMA-S", unit="piece")
    db.add(sku)
    db.flush()
    return warehouse, sku


@pytest.mark.parametrize("model,constraint", [
    (StockLabelAllocation, "ck_stock_label_allocations_source"),
    (StockLabelBox, "ck_stock_label_boxes_source"),
])
@pytest.mark.parametrize("outbound_id,document_id", [(None, None), (5, None), (None, 7), (5, 7)])
def test_exactly_one_outbound_source(db, model, constraint, outbound_id, document_id):
    # The shared SQLite fixture omits FK enforcement. These IDs isolate the CHECK under test.
    values = {"warehouse_id": 1, "outbound_id": outbound_id, "document_id": document_id}
    if model is StockLabelAllocation:
        values.update(sku_id=2, suggested_label_id=3, quantity=1, status="suggested")
    else:
        values.update(code="D-TEST-SOURCE")
    row = model(**values)

    if (outbound_id is None) == (document_id is None):
        with pytest.raises(IntegrityError, match=constraint), db.begin_nested():
            db.add(row)
            db.flush()
    else:
        db.add(row)
        db.flush()
        assert row.id is not None


def test_allocation_can_hold_label_again_after_release(db):
    values = dict(warehouse_id=1, document_id=2, sku_id=3, suggested_label_id=4, quantity=1)
    first = StockLabelAllocation(hold_label_id=4, status="suggested", **values)
    db.add(first)
    db.flush()
    assert first.consumed_quantity == 0
    assert first.version == 1

    with pytest.raises(IntegrityError, match="ark_stock_label_allocations.hold_label_id"), db.begin_nested():
        db.add(StockLabelAllocation(hold_label_id=4, status="suggested", **values))
        db.flush()

    first.status = "released"
    first.hold_label_id = None
    db.flush()
    db.add_all([
        StockLabelAllocation(hold_label_id=4, status="suggested", **values),
        StockLabelAllocation(status="released", **values),
    ])
    db.flush()


@pytest.mark.parametrize("model,targets", [
    (StockLabel, {"source_document_id": "ark_stock_documents.id"}),
    (StockLabelBox, {"document_id": "ark_stock_documents.id", "outbound_id": "ark_shipment_outbounds.id"}),
    (StockLabelAllocation, {
        "warehouse_id": "ark_warehouses.id",
        "outbound_id": "ark_shipment_outbounds.id",
        "document_id": "ark_stock_documents.id",
        "sku_id": "ark_catalog_skus.id",
        "suggested_label_id": "ark_stock_labels.id",
        "actual_label_id": "ark_stock_labels.id",
        "hold_label_id": "ark_stock_labels.id",
        "actor_id": "ark_users.id",
    }),
    (StockLabelIssue, {
        "warehouse_id": "ark_warehouses.id",
        "sku_id": "ark_catalog_skus.id",
        "owner_user_id": "ark_users.id",
    }),
])
def test_foreign_keys_match_mysql_target_types(model, targets):
    dialect = mysql.dialect()
    for name, target in targets.items():
        column = model.__table__.c[name]
        fk, = column.foreign_keys
        assert fk.target_fullname == target
        # Migration 287 also uses INT UNSIGNED for ark_users.id references.
        target_type = "INTEGER UNSIGNED" if target == "ark_users.id" else fk.column.type.compile(dialect=dialect)
        assert column.type.compile(dialect=dialect) == target_type


def test_backfill_preserves_stock_invariants_and_uses_first_inbound_or_opening(db, warehouse_sku, label_revision):
    warehouse, sku = warehouse_sku
    created = datetime(2026, 12, 6, 23, 59, 58)
    first_inbound = datetime(2026, 12, 7, 0, 0)
    common = dict(warehouse_id=warehouse.id, sku_id=sku.id, kind="unit", created_at=created)
    stocked = StockLabel(code="U-FIRST", status="in_stock", **common)
    opening = StockLabel(code="U-OPENING", status="in_stock", **common)
    printed = StockLabel(code="U-PRINTED", status="printed", **common)
    voided = StockLabel(code="U-VOIDED", status="voided", **common)
    db.add_all([stocked, opening, printed, voided, StockBalance(warehouse_id=warehouse.id, sku_id=sku.id, on_hand=2)])
    db.flush()
    db.add_all([
        StockLabelMovement(id=70, label_id=stocked.id, action="print", created_at=created),
        StockLabelMovement(id=71, label_id=stocked.id, action="inbound", created_at=first_inbound),
        StockLabelMovement(id=72, label_id=stocked.id, action="inbound", created_at=datetime(2026, 12, 7, 1)),
        StockLabelMovement(id=73, label_id=opening.id, action="opening", created_at=first_inbound),
        StockLabelMovement(id=74, label_id=opening.id, action="inbound", created_at=datetime(2026, 12, 7, 1)),
    ])
    db.flush()
    def historical_totals():
        labels = db.execute(select(StockLabel.sku_id, func.sum(StockLabel.unit_qty)).where(
            StockLabel.warehouse_id == warehouse.id, StockLabel.status == "in_stock",
            StockLabel.kind.in_(("unit", "lot"))).group_by(StockLabel.sku_id)).all()
        balances = db.execute(select(StockBalance.sku_id, StockBalance.on_hand).where(
            StockBalance.warehouse_id == warehouse.id, StockBalance.quality == "sellable")).all()
        return dict(labels), dict(balances)

    before = historical_totals()
    assert before == ({sku.id: 2}, {sku.id: 2})

    db.execute(text(label_revision["BACKFILL_LABELS_SQL"]))
    db.expire_all()

    assert (stocked.tag_status, stocked.inbound_at, stocked.inbound_seq) == ("stuck", first_inbound, 71)
    assert (opening.tag_status, opening.inbound_at, opening.inbound_seq) == ("stuck", first_inbound, 73)
    assert (printed.tag_status, printed.inbound_at, printed.inbound_seq) == ("pending_stick", created, printed.id)
    assert (voided.tag_status, voided.inbound_at, voided.inbound_seq) == ("void", created, voided.id)
    assert stocked.print_fail_count == printed.print_fail_count == 0
    assert historical_totals() == before


def test_downgrade_refuses_order_box_before_schema_changes(db, label_revision, monkeypatch):
    box = StockLabelBox(code="D-ORDER", warehouse_id=1, outbound_id=2)
    db.add(box)
    db.flush()

    # Use the real guard query against SQLite and stub all Alembic schema operations.
    operations = Mock()
    operations.get_bind.return_value = db.connection()
    downgrade = label_revision["downgrade"]
    monkeypatch.setitem(downgrade.__globals__, "op", operations)

    with pytest.raises(RuntimeError, match="存在关联订单出库单的箱码"):
        downgrade()

    assert operations.mock_calls == [call.get_bind()]


@pytest.mark.parametrize("instant, expected", [
    ("2026-12-06T15:59:59+00:00", "2026-12-06T23:59:59"),
    ("2026-12-06T16:00:00+00:00", "2026-12-07T00:00:00"),
])
def test_new_timestamp_defaults_use_beijing_time(db, monkeypatch, instant, expected):
    fixed = datetime.fromisoformat(instant)

    class ServerDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz or ZoneInfo("America/New_York"))

    monkeypatch.setattr(business_time, "datetime", ServerDateTime)
    allocation = StockLabelAllocation(
        warehouse_id=1, document_id=2, sku_id=3, suggested_label_id=4, quantity=1, status="confirmed",
    )
    issue = StockLabelIssue(
        warehouse_id=1, sku_id=3, type="mismatch", label_ids=[4], quantities={"4": 1},
        source_type="document", source_id="2", due_at=datetime(2026, 12, 7, 8),
        status="open", unique_key="mismatch:document:2:3",
    )
    db.add_all([allocation, issue])
    db.flush()

    assert allocation.created_at.isoformat() == expected
    assert allocation.updated_at.isoformat() == expected
    assert issue.created_at.isoformat() == expected


def test_ordinary_warehouse_receipt_and_outbound_need_no_qr_records(db, warehouse_sku):
    warehouse, sku = warehouse_sku
    policy = db.get(PlatformPolicy, 1)
    transition.set_writer_receipt(db, "isolated-native-fixture", 1, "compatible", {"enforced": True})
    transition.set_policy(
        db, phase="local_only", expected_version=policy.version,
        inventory_evidence={"all_writers": ["isolated-native-fixture"]},
    )
    for kind, quantity in [("receipt", 5), ("outbound", 2)]:
        inventory.post_document(db, DocumentCreate(
            idempotency_key=f"ordinary-{kind}", kind=kind, reason="普通仓库存变动",
            lines=[MovementLine(warehouse_id=warehouse.id, sku_id=sku.id, quantity=quantity)],
        ), actor_id=None)

    ledger = db.scalars(select(StockLedger).order_by(StockLedger.id)).all()
    assert [(entry.on_hand_delta, entry.on_hand_after) for entry in ledger] == [(5, 5), (-2, 3)]
    assert db.scalar(select(StockBalance.on_hand)) == 3
    for model in (StockLabel, StockLabelBox, StockLabelAllocation, StockLabelIssue):
        assert db.scalar(select(func.count()).select_from(model)) == 0
