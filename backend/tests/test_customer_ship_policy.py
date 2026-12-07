"""Customer shipment policy API and historical settlement backfill contracts."""

from datetime import date, datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import sqlalchemy as sa

from app.auth.dependencies import get_current_user
from app.auth.models import ArkPermission, ArkRole, ArkUser
from app.core.database import get_db
from app.core.time import beijing_now, to_beijing_time
from app.customer.fact_service import append_customer_event
from app.customer.identity_service import CustomerDomainError
from app.customer.models import CustomerAccount, CustomerAssignment, CustomerEvent
from app.customer.router import router
from app.invoice import shipment_delivery, shipment_payment_policy
from app.invoice.settlement_models import Receivable, _payment_term_from_quote
from app.invoice.settlement_schemas import ShipmentCreate, ShipmentQuote
from tests.test_finance_local import finance
from tests.test_inventory_local import balance, stock
from tests.test_invoice_commerce import buyer
from tests.test_local_fulfillment import act, allocate, create_batch, inspect, setup_order
from tests.test_presale_settlement import USER, financial_create, financial_quote, presale


POLICY_UPDATE = {"ship_policy": "ship_first", "credit_days": 45, "expected_version": 1}
DEFAULT_POLICY = {"ship_policy": "pay_first", "credit_days": 30, "version": 1}


def _customer(code):
    return CustomerAccount(
        customer_code=code, display_name="Shipment Policy Co", entity_type="registered_company",
        identity_status="verified", relationship_stage="qualified", relationship_stage_changed_at=beijing_now(),
        relationship_stage_reason="test", record_status="active", identity_confidence=1,
        profile_completeness=80, profile_input_seq=0,
    )


@pytest.fixture
def policy_api(db):
    permission = ArkPermission(code="shipment:admin", module="shipment", action="admin", label="发货管理")
    role = ArkRole(name="ship-policy-finance", label="财务", permissions=[permission])
    user = ArkUser(
        username="shipment-policy-test", password_hash="test", real_name="财务", is_active=True, roles=[role],
    )
    customer = _customer("C-SHIP-POLICY")
    db.add_all([user, customer])
    db.flush()
    db.add(CustomerAssignment(
        customer_id=customer.id, user_id=user.id, assignment_role="primary", assignment_status="active",
        assignment_source="manual", effective_from=beijing_now(),
    ))
    db.commit()

    identity = {"sub": str(user.id), "roles": [], "permissions": ["customer:read"]}
    app = FastAPI()
    app.include_router(router, prefix="/api/customer-hub")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity
    with TestClient(app) as client:
        yield client, f"/api/customer-hub/accounts/{customer.id}/ship-policy", identity


def test_ship_policy_permissions_version_and_audit(db, policy_api):
    client, url, identity = policy_api
    assert client.put(url, json=POLICY_UPDATE).status_code == 403
    assert db.query(CustomerEvent).count() == 0

    identity["permissions"] = []
    assert client.get(url).status_code == 403

    identity["permissions"] = ["shipment:admin"]
    after = {"ship_policy": "ship_first", "credit_days": 45, "version": 2}
    assert client.put(url, json=POLICY_UPDATE).json() == {"code": 200, "message": "ok", "data": after}
    assert client.put(url, json={**POLICY_UPDATE, "credit_days": 90}).status_code == 409

    identity["permissions"] = ["customer:read"]
    assert client.get(url).json()["data"] == after
    event = db.query(CustomerEvent).one()
    assert event.event_type == "ship_policy.changed"
    assert event.actor_user_id == int(identity["sub"])
    assert event.event_payload == {"before": DEFAULT_POLICY, "after": after}


def test_ship_policy_audit_requires_human_actor(db, policy_api):
    account = db.query(CustomerAccount).one()
    with pytest.raises(CustomerDomainError) as exc_info:
        append_customer_event(
            db,
            customer_id=account.id,
            event_type="ship_policy.changed",
            event_source="manual",
            event_title="发货付款策略已修改",
            event_payload={"before": DEFAULT_POLICY, "after": {"ship_policy": "ship_first"}},
            payload_schema_version="customer_event_v1",
            occurred_at=beijing_now(),
            source_ref_type="customer",
            source_ref_id=str(account.id),
        )
    assert exc_info.value.error_code == "EVENT_ACTOR_REQUIRED"
    assert db.query(CustomerEvent).count() == 0


@pytest.mark.parametrize("permission, unassigned_status", [
    ("customer:read", 404),
    ("customer:read_all", 200),
    ("shipment:admin", 200),
])
def test_ship_policy_read_scope(db, policy_api, permission, unassigned_status):
    client, url, identity = policy_api
    identity["permissions"] = [permission]
    assert client.get(url).json() == {"code": 200, "message": "ok", "data": DEFAULT_POLICY}

    db.delete(db.query(CustomerAssignment).one())
    db.commit()
    response = client.get(url)
    assert response.status_code == unassigned_status
    if unassigned_status == 200:
        assert response.json()["data"] == DEFAULT_POLICY


@pytest.mark.parametrize("access_change", ["disabled", "revoked"])
def test_ship_policy_write_checks_live_authorization(db, policy_api, access_change):
    client, url, identity = policy_api
    identity["permissions"] = ["shipment:admin"]
    if access_change == "disabled":
        db.get(ArkUser, int(identity["sub"])).is_active = False
    else:
        db.query(ArkRole).filter_by(name="ship-policy-finance").one().permissions.clear()
    db.commit()

    assert client.put(url, json=POLICY_UPDATE).status_code == 403
    account = db.query(CustomerAccount).one()
    assert (account.ship_policy, account.credit_days, account.version) == ("pay_first", 30, 1)
    assert db.query(CustomerEvent).count() == 0


@pytest.mark.parametrize("customer_status", ["missing", "merged"])
def test_ship_policy_returns_404_for_missing_or_merged_account(db, policy_api, customer_status):
    client, url, identity = policy_api
    identity["permissions"] = ["shipment:admin"]
    account = db.query(CustomerAccount).one()
    if customer_status == "missing":
        url = f"/api/customer-hub/accounts/{account.id + 1}/ship-policy"
    else:
        target = _customer("C-SHIP-POLICY-TARGET")
        db.add(target)
        db.flush()
        account.record_status = "merged"
        account.merged_into_customer_id = target.id
        db.commit()

    assert client.get(url).status_code == 404
    assert client.put(url, json=POLICY_UPDATE).status_code == 404
    assert db.query(CustomerEvent).count() == 0


@pytest.mark.parametrize("changes", [
    {"credit_days": 0}, {"credit_days": 366}, {"ship_policy": "other"}, {"expected_version": 0},
])
def test_ship_policy_rejects_invalid_values(db, policy_api, changes):
    client, url, identity = policy_api
    identity["permissions"] = ["shipment:admin"]
    assert client.put(url, json={**POLICY_UPDATE, **changes}).status_code == 422
    assert db.query(CustomerEvent).count() == 0


@pytest.fixture
def migration():
    migration_path = Path(__file__).parents[1] / "alembic/versions/295_ship_policy_payment_term.py"
    spec = spec_from_file_location("ship_policy_migration", migration_path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_backfill_terms_match_every_historical_snapshot_and_keep_beijing_ship_dates(monkeypatch, migration):
    metadata = sa.MetaData()
    settlements = sa.Table("ark_shipment_settlements", metadata,
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("invoice_id", sa.Integer()),
        sa.Column("state", sa.String()), sa.Column("quote", sa.JSON()),
        sa.Column("payment_term", sa.String(16), nullable=False, server_default="pay_first"),
        sa.Column("shipped_date", sa.Date()),
    )
    events = sa.Table("ark_settlement_events", metadata,
        sa.Column("settlement_id", sa.Integer()), sa.Column("action", sa.String()),
    )
    commerce = sa.Table("ark_invoice_commerce_events", metadata,
        sa.Column("invoice_id", sa.Integer()), sa.Column("action", sa.String()), sa.Column("payload", sa.JSON()),
    )

    legacy_quote = {"legacy": True}
    prepaid_quote = {"payment_term": "pay_first", "funding_version": 2}
    credit_quote = {"payment_term": "ship_first", "funding_version": 2}
    history = [
        (1, "shipped", legacy_quote),
        (2, "shipped", prepaid_quote),
        (3, "shipped", credit_quote),
        (4, "awaiting_payment", credit_quote),
        (5, "shipped", legacy_quote),
        (6, "shipped", prepaid_quote),
        (7, "shipped", prepaid_quote),
    ]
    before_midnight_utc = datetime(2026, 12, 6, 15, 59, tzinfo=timezone.utc)
    midnight_utc = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
    before_day = to_beijing_time(before_midnight_utc).date()
    midnight_day = to_beijing_time(midnight_utc).date()
    assert before_day == date(2026, 12, 6)
    assert midnight_day == date(2026, 12, 7)

    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        metadata.create_all(connection)
        connection.execute(settlements.insert(), [
            {"id": row_id, "invoice_id": 10, "state": state, "quote": quote}
            for row_id, state, quote in history
        ])
        connection.execute(events.insert(), [
            {"settlement_id": row_id, "action": "ship"} for row_id in (1, 2, 3, 4, 5, 7)
        ])
        connection.execute(commerce.insert(), [
            {"invoice_id": invoice_id, "action": action, "payload": {
                "settlement_id": row_id, "body": {"business_date": day.isoformat()},
            }}
            for invoice_id, action, row_id, day in (
                (10, "shipment_ship", 1, before_day),
                (10, "shipment_ship", 2, midnight_day),
                (11, "shipment_ship", 3, midnight_day),
                (10, "shipment_ship", 4, midnight_day),
                (10, "shipment_ready", 5, midnight_day),
                (10, "shipment_ship", 6, midnight_day),
                (10, "shipment_ship", 7, before_day),
                (10, "shipment_ship", 7, midnight_day),
            )
        ])
        monkeypatch.setattr(migration, "op", SimpleNamespace(execute=connection.execute))
        migration._backfill_settlements()
        rows = connection.execute(sa.select(settlements).order_by(settlements.c.id)).mappings().all()

    assert len(rows) == len(history)
    for row, (_, _, original_quote) in zip(rows, history):
        assert row["quote"] == original_quote
        assert row["payment_term"] == shipment_payment_policy.term(SimpleNamespace(quote=original_quote))
    assert [row["shipped_date"] for row in rows] == [before_day, midnight_day, None, None, None, None, None]


@pytest.mark.parametrize("account_values, settlement_values", [
    ({"ship_policy": "ship_first"}, {}),
    ({"credit_days": 45}, {}),
    ({}, {"aftersales_reduction": 10}),
    ({}, {"due_date": date(2026, 12, 7)}),
    ({}, {}),
])
def test_downgrade_checks_data_before_dropping_columns(monkeypatch, migration, account_values, settlement_values):
    metadata = sa.MetaData()
    accounts = sa.Table(migration.ACCOUNTS, metadata,
        sa.Column("ship_policy", sa.String(16), nullable=False),
        sa.Column("credit_days", sa.Integer(), nullable=False),
    )
    settlements = sa.Table(migration.SETTLEMENTS, metadata,
        sa.Column("aftersales_reduction", sa.Numeric(14, 2), nullable=False),
        sa.Column("due_date", sa.Date()),
    )
    dropped = []
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        metadata.create_all(connection)
        account_row = {"ship_policy": "pay_first", "credit_days": 30, **account_values}
        settlement_row = {"aftersales_reduction": 0, "due_date": None, **settlement_values}
        connection.execute(accounts.insert(), account_row)
        connection.execute(settlements.insert(), settlement_row)
        monkeypatch.setattr(migration, "op", SimpleNamespace(
            get_bind=lambda: connection, drop_column=lambda table, column: dropped.append((table, column)),
        ))
        if account_values or settlement_values:
            with pytest.raises(RuntimeError, match="无法降级 295"):
                migration.downgrade()
            assert dropped == []
        else:
            migration.downgrade()
            assert len(dropped) == 7


@pytest.mark.parametrize("parameters", [{}, {"quote": None}, {"quote": {}}, {"quote": {"payment_term": None}}])
def test_settlement_payment_term_defaults_to_pay_first_for_incomplete_quote(parameters):
    context = SimpleNamespace(get_current_parameters=lambda: parameters)
    assert _payment_term_from_quote(context) == "pay_first"


def test_local_fulfillment_pay_first_still_requires_payment_before_dispatch(db, stock, finance):
    invoice, payment, user, warehouse = setup_order(db, stock, finance)
    settlement = create_batch(db, invoice, user, warehouse, 1, "pay-first")
    db.refresh(settlement)
    assert settlement.payment_term == "pay_first"
    with pytest.raises(ValueError, match="不足"):
        act(db, settlement, user, "unpaid", "ready")
    assert settlement.state == "awaiting_payment"
    assert balance(db, warehouse, stock[0]).on_hand == 10

    targets = {target.kind: target for target in db.scalars(sa.select(Receivable))}
    allocate(db, invoice, payment, user, targets["goods"], 31, "goods", settlement=settlement)
    allocate(db, invoice, payment, user, targets["freight"], "0.33", "freight", settlement=settlement)
    act(db, settlement, user, "ready", "ready")
    inspection = inspect(db, settlement, user)
    act(db, settlement, user, "ship", "ship", inspection_version=inspection.edit_version)
    assert settlement.state == "shipped"
    assert invoice.items[0].stock_shipped_quantity == 1
    assert balance(db, warehouse, stock[0]).on_hand == 9


@pytest.mark.parametrize("payment_options, expected", [({}, "pay_first"), ({"payment_term": "ship_first"}, "ship_first")])
def test_presale_creation_keeps_snapshot_policy_and_dispatch_rules(db, presale, payment_options, expected):
    draft = ShipmentQuote(items=[{"invoice_item_id": presale.items[0].id, "quantity": 4}], **payment_options)
    quote = financial_quote(db, presale.id, draft, USER)
    body = ShipmentCreate(**draft.model_dump(), quote_hash=quote["quote_hash"], request_key="shipment_policy_test")
    settlement = financial_create(db, presale.id, body, USER)
    db.refresh(settlement)

    assert settlement.payment_term == shipment_payment_policy.term(settlement) == expected
    assert settlement.shipped_date is None
    assert settlement.due_date is None
    assert settlement.aftersales_reduction == 0
    assert not shipment_delivery._funded(db, settlement)
    assert shipment_delivery._dispatchable(db, settlement) == (expected == "ship_first")
