"""Invoice overview totals across visible orders and a selected order-date range."""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.auth.models import ArkUser
from app.auth.utils import create_access_token
from app.core.database import get_db
from app.invoice.models import Invoice, InvoiceDelegateGrant
from app.invoice.router import router
from tests.authority_helpers import seed_authority


@contextmanager
def _client(db, *, user_id=5, permissions=("invoice:read",)):
    app = FastAPI()
    app.include_router(router, prefix="/api/invoice")
    # The hardened read path requires a fresh transaction boundary; a shared
    # session must roll back the previous request's read transaction first.
    app.dependency_overrides[get_db] = lambda: (db.rollback(), db)[1]
    token = create_access_token({
        "sub": str(user_id), "username": f"user{user_id}", "roles": [],
        "permissions": list(permissions),
    })
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def _invoice(db, number, *, day=date(2026, 9, 15), salesperson=5, creator=5,
             customer="A", amount="100.00", currency="USD", new_deal=0,
             sync_status="synced", status="ready", fee="0.00", order_type="stock", **fields):
    db.add(invoice := Invoice(
        invoice_no=number, order_type=order_type, customer_id=customer,
        customer_name=f"Customer {customer}", invoice_date=day,
        sales_user_id=salesperson, created_by=creator,
        total_amount=Decimal(amount), surcharge_amount=Decimal(fee), currency=currency, okki_new_deal=new_deal,
        sync_status=sync_status, status=status, **fields,
    ))
    return invoice


def test_summary_applies_the_list_filters_to_all_matching_orders(db):
    seed_authority(db, 5, "invoice:read")
    _invoice(db, "MATCH-1", customer="A", order_type="production", status="synced",
             xiaoman_order_id="102", new_deal=1, amount="100", fee="5")
    _invoice(db, "MATCH-2", customer="A", order_type="production", status="synced",
             xiaoman_order_id="103", new_deal=1, amount="50")
    _invoice(db, "MATCH-RETURN", customer="A", order_type="production", status="synced",
             xiaoman_order_id="104", okki_first_return=1, amount="70")
    _invoice(db, "MATCH-WRONG-TYPE", customer="A", status="synced", new_deal=1, amount="500")
    _invoice(db, "MATCH-WRONG-STATUS", customer="A", order_type="production", new_deal=1, amount="600")
    _invoice(db, "UNRELATED", customer="B", order_type="production", status="synced", new_deal=1, amount="700")
    _invoice(db, "MATCH-DRAFT", customer="A", order_type="production", status="draft", sync_status="not_synced")
    db.commit()

    dates = {"date_from": "2026-09-01", "date_to": "2026-09-30"}
    filters = {**dates, "keyword": "Customer A", "status": "synced", "order_type": "production"}
    with _client(db) as client:
        def summary(**params):
            response = client.get("/api/invoice/invoices/summary", params=params)
            assert response.status_code == 200
            return response.json()["data"]

        overview = summary(**filters)
        assert overview["order_count"] == 3
        assert overview["gmv"] == 215
        assert overview["receivable_amount"] == 220
        assert overview["new_sign_count"] == overview["first_return_count"] == 1

        for page in (1, 2):
            listing = client.get("/api/invoice/invoices", params={**filters, "page_size": 1, "page": page}).json()["data"]
            assert listing["total"] == overview["order_count"] and len(listing["items"]) == 1

        new_sign = summary(**filters, overview_metric="new_sign")
        assert new_sign["order_count"] == 2 and new_sign["gmv"] == 145
        assert new_sign["new_sign_count"] == 1 and new_sign["first_return_count"] == 0
        assert summary(**filters, overview_metric="first_return")["gmv"] == 70
        assert summary(**filters, order_id="102")["receivable_amount"] == 100
        assert summary(**filters, order_id="999")["order_count"] == 0
        assert summary(**dates, status="draft")["order_count"] == 0
        for invalid in ({"order_id": "-1"}, {"order_type": "unknown"}, {"overview_metric": "unknown"}):
            params = {**dates, **invalid}
            for endpoint in ("invoices", "invoices/summary"):
                assert client.get(f"/api/invoice/{endpoint}", params=params).status_code == 422


def test_summary_uses_all_visible_synced_invoices_not_current_page(db):
    db.add_all([
        ArkUser(id=5, username="viewer", password_hash="x", real_name="Viewer"),
        ArkUser(id=6, username="owner", password_hash="x", real_name="Owner"),
    ])
    db.flush()
    grant = InvoiceDelegateGrant(delegate_user_id=5, sales_user_id=6, created_by=6)
    db.add(grant)
    _invoice(db, "A-1", day=date(2026, 9, 1), customer="A", amount="100", new_deal=1)
    _invoice(db, "A-2", day=date(2026, 9, 30), customer="A", amount="50", new_deal=1)
    _invoice(db, "B-1", salesperson=6, creator=5, customer="B", amount="200", new_deal=1)
    _invoice(db, "EUR-1", customer="D", amount="99", currency="EUR")
    _invoice(db, "LEGACY-NULL", customer="E", amount="40", new_deal=None)
    _invoice(db, "OTHER", salesperson=6, creator=6, customer="C", amount="1000", new_deal=1)
    _invoice(db, "AUG", day=date(2026, 8, 31), amount="400")
    _invoice(db, "DRAFT", amount="300", sync_status="not_synced")
    _invoice(db, "CANCEL-PENDING", amount="500", status="cancel_pending")
    _invoice(db, "CANCELLED", amount="500", status="cancelled")
    # Live authorization is read from the database: the viewer holds invoice:read,
    # the read-all viewer is a separate account with the data-scope grant.
    seed_authority(db, 5, "invoice:read")
    seed_authority(db, 8, "invoice:read", "invoice:read_all")

    with _client(db) as client:
        result = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-09-01", "date_to": "2026-09-30",
        })
        assert result.status_code == 200
        summary = result.json()["data"]
        assert summary == {
            "gmv": 1390.0, "new_sign_count": 3, "unknown_new_sign_count": 1,
            "order_count": 6, "average_order_amount": 278.0, "non_usd_count": 1,
            "first_return_count": 0, "receivable_amount": 1390.0, "received_amount": None,
            "received_amount_partial": False,
        }
        page = client.get("/api/invoice/invoices", params={"page_size": 1})
        assert page.status_code == 200
        assert len(page.json()["data"]["items"]) == 1

    with _client(db, user_id=8, permissions=("invoice:read", "invoice:read_all")) as client:
        result = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-09-01", "date_to": "2026-09-30",
        })
        assert result.json()["data"]["order_count"] == 6

    db.delete(grant)
    db.commit()
    with _client(db) as client:
        result = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-09-01", "date_to": "2026-09-30",
        })
        assert result.json()["data"]["order_count"] == 4
        assert result.json()["data"]["new_sign_count"] == 1


def test_summary_includes_fees_in_receivable_and_excludes_them_from_gmv(db):
    seed_authority(db, 5, "invoice:read")
    _invoice(db, "FEE", amount="130.35", fee="20.25")
    _invoice(db, "NO-FEE", amount="120.20")
    _invoice(db, "EUR-FEE", amount="500", fee="50", currency="EUR")
    _invoice(db, "CANCELLED-FEE", amount="1000", fee="10", status="cancelled")
    _invoice(db, "UNSYNCED-FEE", amount="1000", fee="10", sync_status="not_synced")
    db.commit()
    with _client(db) as client:
        summary = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-09-01", "date_to": "2026-09-30",
        }).json()["data"]
        assert summary["gmv"] == 230.30
        assert summary["receivable_amount"] == 250.55
        assert summary["average_order_amount"] == 115.15
        assert summary["order_count"] == 3
        assert summary["non_usd_count"] == 1
        params = {"sort_field": "order_amount", "sort_order": "asc", "page_size": 1}
        first = client.get("/api/invoice/invoices", params=params).json()["data"]
        assert first["total"] == 4
        row = first["items"][0]
        assert row["invoice_no"] == "FEE"
        assert row["order_amount"] == 110.10
        assert row["total_amount"] == 130.35
        second = client.get("/api/invoice/invoices", params={**params, "page": 2}).json()["data"]
        assert second["items"][0]["invoice_no"] == "NO-FEE"
        assert second["items"][0]["order_amount"] == 120.20
        eur = client.get("/api/invoice/invoices", params={"keyword": "EUR-FEE"}).json()["data"]["items"][0]
        assert eur["order_amount"] == 450
        assert eur["currency"] == "EUR"
        descending = client.get("/api/invoice/invoices", params={**params, "sort_order": "desc"}).json()["data"]
        assert descending["items"][0]["invoice_no"] == "UNSYNCED-FEE"
        assert descending["items"][0]["order_amount"] == 990


def test_summary_rejects_invalid_range_and_requires_read_permission(db):
    # The reader holds a live invoice:read grant; the second account has none.
    seed_authority(db, 5, "invoice:read")
    seed_authority(db, 7)
    with _client(db) as client:
        empty = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-10-01", "date_to": "2026-10-31",
        })
        assert empty.json()["data"]["gmv"] == 0.0
        assert empty.json()["data"]["receivable_amount"] == 0.0
        assert empty.json()["data"]["average_order_amount"] == 0.0
        result = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-10-01", "date_to": "2026-09-30",
        })
        assert result.status_code == 422

    with _client(db, user_id=7, permissions=()) as client:
        result = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-09-01", "date_to": "2026-09-30",
        })
        assert result.status_code == 403


def test_list_date_range_filters_before_count_and_pagination_without_changing_scope(db):
    seed_authority(db, 5, "invoice:read")
    seed_authority(db, 6, "invoice:read")
    seed_authority(db, 8, "invoice:read", "invoice:read_all")
    _invoice(db, "BEFORE", day=date(2026, 8, 31))
    _invoice(db, "START", day=date(2026, 9, 1))
    _invoice(db, "END", day=date(2026, 9, 30), sync_status="not_synced", status="draft")
    _invoice(db, "AFTER", day=date(2026, 10, 1))
    _invoice(db, "OTHER", salesperson=6, creator=6)
    db.commit()
    params = {"date_from": "2026-09-01", "date_to": "2026-09-30", "sort_field": "invoice_date", "sort_order": "asc"}
    with _client(db) as client:
        first = client.get("/api/invoice/invoices", params={**params, "page_size": 1}).json()["data"]
        second = client.get("/api/invoice/invoices", params={**params, "page_size": 1, "page": 2}).json()["data"]
        assert first["total"] == second["total"] == 2
        assert first["items"][0]["invoice_no"] == "START"
        assert second["items"][0]["invoice_no"] == "END"
        filtered = client.get("/api/invoice/invoices", params={**params, "keyword": "END", "status": "draft", "order_type": "stock"}).json()["data"]
        assert filtered["total"] == 1
        assert filtered["items"][0]["invoice_no"] == "END"
        assert client.get("/api/invoice/invoices").json()["data"]["total"] == 4
        assert client.get("/api/invoice/invoices", params={"date_from": "2026-09-30"}).json()["data"]["total"] == 2
        assert client.get("/api/invoice/invoices", params={"date_to": "2026-09-01"}).json()["data"]["total"] == 2
        assert client.get("/api/invoice/invoices", params={"date_from": "2026-10-01", "date_to": "2026-09-30"}).status_code == 422
        assert client.get("/api/invoice/invoices", params={"date_from": "invalid"}).status_code == 422
    with _client(db, user_id=8, permissions=("invoice:read", "invoice:read_all")) as client:
        assert client.get("/api/invoice/invoices", params=params).json()["data"]["total"] == 3


def test_overview_metrics_drill_into_the_same_visible_synced_date_scope(db):
    seed_authority(db, 5, "invoice:read")
    seed_authority(db, 6, "invoice:read")
    _invoice(db, "NEW-1", new_deal=1, okki_first_return=0)
    _invoice(db, "NEW-2", new_deal=1, okki_first_return=None)
    _invoice(db, "RETURN-1", customer="B", okki_first_return=1)
    _invoice(db, "RETURN-2", customer="B", okki_first_return=1, currency="EUR")
    _invoice(db, "CANCEL-PENDING", customer="C", new_deal=1, okki_first_return=1, status="cancel_pending")
    _invoice(db, "CANCELLED", customer="D", new_deal=1, okki_first_return=1, status="cancelled")
    _invoice(db, "DRAFT", customer="E", new_deal=1, okki_first_return=1, sync_status="not_synced")
    _invoice(db, "OUT-OF-RANGE", customer="F", new_deal=1, okki_first_return=1, day=date(2026, 8, 31))
    _invoice(db, "OTHER-OWNER", customer="G", new_deal=1, okki_first_return=1, salesperson=6, creator=6)
    db.commit()

    params = {"date_from": "2026-09-01", "date_to": "2026-09-30"}
    with _client(db) as client:
        summary = client.get("/api/invoice/invoices/summary", params=params).json()["data"]
        assert summary["new_sign_count"] == summary["first_return_count"] == 1
        for metric, prefix in (("new_sign", "NEW"), ("first_return", "RETURN")):
            filters = {**params, "overview_metric": metric, "page_size": 1, "sort_field": "invoice_no", "sort_order": "asc"}
            first = client.get("/api/invoice/invoices", params=filters).json()["data"]
            second = client.get("/api/invoice/invoices", params={**filters, "page": 2}).json()["data"]
            assert first["total"] == second["total"] == 2
            assert [result["items"][0]["invoice_no"] for result in (first, second)] == [f"{prefix}-1", f"{prefix}-2"]
            searched = client.get("/api/invoice/invoices", params={**filters, "keyword": "-2"}).json()["data"]
            assert searched["total"] == 1 and searched["items"][0]["invoice_no"] == f"{prefix}-2"
        assert client.get("/api/invoice/invoices", params={**params, "overview_metric": "unknown"}).status_code == 422


def test_summary_receipts_follow_list_amounts_and_receipt_authorization(db):
    from tests.test_invoice_list_projection import receipt, remote_row, snapshot

    seed_authority(db, 5, "invoice:read", "invoice:read_all", "receipt:read")
    seed_authority(db, 7, "invoice:read", "invoice:read_all", "receipt:read", "receipt:read_all")
    seed_authority(db, 8, "invoice:read", "invoice:read_all")
    own = _invoice(db, "CONFIRMED", xiaoman_order_id="901")
    other = _invoice(db, "OTHER", xiaoman_order_id="902", salesperson=6, creator=6)
    _invoice(db, "USD-ZERO", xiaoman_order_id="903")
    eur = _invoice(db, "EUR", xiaoman_order_id="904", currency="EUR")
    cancelled = _invoice(db, "CANCEL-PENDING", xiaoman_order_id="905", status="cancel_pending")
    db.flush()
    for invoice in (own, other, eur, cancelled):
        receipt(db, invoice, xiaoman_receipt_id=f"R{invoice.xiaoman_order_id}", sync_status="synced")
    rows = [remote_row(f"R{invoice.xiaoman_order_id}", invoice.xiaoman_order_id, "48", 1, currency=invoice.currency)
            for invoice in (own, other, eur, cancelled)]
    snapshot(db, rows)
    db.commit()

    def totals(user_id, **filters):
        with _client(db, user_id=user_id) as client:
            summary = client.get("/api/invoice/invoices/summary", params={
                "date_from": "2026-09-01", "date_to": "2026-09-30", **filters,
            }).json()["data"]
            return summary["received_amount"], summary["received_amount_partial"]

    assert totals(5) == (50.0, True)
    assert totals(7) == (100.0, False)
    assert totals(8) == (None, False)
    assert totals(7, order_id="901") == (50.0, False)
    assert totals(5, order_id="902") == (None, False)
    assert totals(8, order_id="901") == (None, False)
    snapshot(db, rows, age=121)
    db.commit()
    assert totals(7) == (None, False)



def test_numeric_receipt_mirror_ids_restore_list_and_summary_without_relaxing_checks(db):
    from tests.test_invoice_list_projection import receipt, remote_row, snapshot

    seed_authority(db, 5, "invoice:read", "receipt:read")
    # The production mirror returns integers for all three IDs, even though
    # the invoice and the ORM's mirror declaration use string identities.
    db.execute(text("DROP TABLE lsordertest.okki_receipts"))
    db.execute(text("""CREATE TABLE lsordertest.okki_receipts (
        cash_collection_id INTEGER PRIMARY KEY, order_id INTEGER, company_id INTEGER
    )"""))

    cases = [
        ("USD-VERIFIED", 901, 901, 100, "USD", "USD", "42.15", 1, 42.15),
        ("USD-PENDING", 902, 902, 100, "USD", "USD", "9.95", 0, 0),
        ("WRONG-CUSTOMER", 903, 903, 200, "USD", "USD", "20.00", 1, None),
        ("WRONG-ORDER", 904, 999, 100, "USD", "USD", "30.00", 1, None),
        ("MISSING-CUSTOMER", 905, 905, None, "USD", "USD", "40.00", 1, None),
        ("WRONG-CURRENCY", 906, 906, 100, "USD", "EUR", "50.00", 1, None),
        ("NEGATIVE", 907, 907, 100, "USD", "USD", "-6.80", 1, None),
        ("EUR-VERIFIED", 908, 908, 100, "EUR", "EUR", "59.30", 1, 59.30),
        ("MISSING-ORDER", 909, None, 100, "USD", "USD", "10.00", 1, None),
        ("COMPETING-BINDING", 910, 910, 100, "USD", "USD", "60.00", 1, None),
    ]
    remote_rows = []
    for name, order_id, mirror_order, mirror_customer, currency, receipt_currency, amount, effective, _ in cases:
        _invoice(db, name, customer="100", xiaoman_order_id=str(order_id), currency=currency)
        receipt_id = 9007199254740000 + order_id
        db.execute(text("""INSERT INTO lsordertest.okki_receipts (cash_collection_id, order_id, company_id)
            VALUES (:receipt, :order, :customer)"""),
            {"receipt": receipt_id, "order": mirror_order, "customer": mirror_customer})
        remote_rows.append(remote_row(str(receipt_id), str(order_id), amount, effective, currency=receipt_currency))
    other = _invoice(db, "OTHER-ORDER", day=date(2026, 8, 31), xiaoman_order_id="899", salesperson=6)
    db.flush()
    receipt(db, other, xiaoman_receipt_id=remote_rows[-1]["cash_collection_id"], sync_status="synced")
    snapshot(db, remote_rows)
    db.commit()

    dates = {"date_from": "2026-09-01", "date_to": "2026-09-30"}
    with _client(db) as client:
        listing = client.get("/api/invoice/invoices", params=dates)
        assert listing.status_code == 200
        assert {row["invoice_no"]: row["received_amount"] for row in listing.json()["data"]["items"]} == {
            case[0]: case[-1] for case in cases
        }
        overview = client.get("/api/invoice/invoices/summary", params=dates)
        assert overview.status_code == 200
        summary = overview.json()["data"]
        assert summary["received_amount"] == 42.15
        assert summary["received_amount_partial"] is True
        assert summary["order_count"] == len(cases)
        assert summary["non_usd_count"] == 1
