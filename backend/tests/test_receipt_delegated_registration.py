"""Real receipt endpoints under a per-salesperson order delegation."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.core.database import get_db
from app.invoice.delegation_service import replace_grants
from app.invoice.models import Invoice, InvoiceDelegateGrant
from app.receipt import remote, sender, sync_service
from app.receipt.models import Receipt, ReceiptIntent
from app.receipt.router import router
from tests.authority_helpers import seed_authority
from tests.test_commerce_legacy_transition_sending import ready, receipt  # noqa: F401 (fixture)


@pytest.mark.parametrize("order_type", ["stock", "production"])
def test_explicit_delegation_registers_and_reads_only_the_delegates_own_receipt(db, ready, monkeypatch, order_type):
    actor = 2
    permissions = ["receipt:read", "receipt:write", "receipt:delete", "receipt:admin"]
    seed_authority(db, actor, *permissions)
    ready.created_by = actor
    ready.order_type = order_type
    db.commit()
    order_id = ready.id
    existing_id = receipt(db, order_id, "receipt-by-salesperson")
    if order_type == "stock":
        db.get(Receipt, existing_id).source = "auto"
        db.add(ReceiptIntent(invoice_id=order_id, eligible=1, status="converted", amount=10,
                             receipt_id=existing_id, attachment_ids=[], currency="USD", created_by=1))
    other = Invoice(invoice_no="other-creator", order_type="stock", customer_id="101",
                    customer_name="Fixture", sales_user_id=1, created_by=1,
                    invoice_date=ready.invoice_date, currency="USD", total_amount=100,
                    xiaoman_order_id="2002", sync_status="synced", status="synced")
    db.add(other)
    db.commit()
    other_id = other.id
    date = ready.invoice_date.isoformat()
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [])
    monkeypatch.setattr(remote, "receipt_types", lambda *a: ["T/T"])
    monkeypatch.setattr(remote, "order_snapshot", lambda db, target: {
        "rows": [], "exchange_rate": 1, "invoice_binding": remote.invoice_binding(target),
    })

    app = FastAPI()
    app.include_router(router, prefix="/api/receipts")
    app.dependency_overrides[get_db] = lambda: (db.rollback(), db)[1]
    app.dependency_overrides[get_current_user] = lambda: {"sub": str(actor), "permissions": permissions}
    url = "/api/receipts"
    summary = f"{url}/invoice-summary/{order_id}"
    body = {"invoice_id": order_id, "request_key": "delegate-receipt-01", "amount": "20",
            "collection_date": date, "payment_type": "T/T", "balance_version": "0" * 64}

    with TestClient(app) as client:
        if order_type == "stock":
            app.dependency_overrides[get_current_user] = lambda: {"sub": "1", "permissions": permissions}
            assert client.get(summary).json()["data"]["initial_receipt"]["id"] == existing_id
            app.dependency_overrides[get_current_user] = lambda: {"sub": str(actor), "permissions": permissions}
        replace_grants(db, actor, [1], operator_id=1)
        db.commit()
        assert client.get(summary).status_code == 404
        assert client.post(url, json=body).status_code == 404

        replace_grants(db, actor, [1], operator_id=1, receipt_grants=[1])
        db.commit()
        funds = client.get(summary)
        assert funds.status_code == 200, funds.text
        assert funds.json()["data"]["initial_receipt"] is None
        assert client.get(f"{url}/invoice-summary/{other_id}").status_code == 404
        assert client.get(f"{url}/{existing_id}").status_code == 404
        body["balance_version"] = funds.json()["data"]["balance"]["version"]
        assert client.post(url, json={**body, "purpose": "freight"}).status_code == 404
        accepted = client.post(url, json=body)
        assert accepted.status_code == 200, accepted.text
        receipt_id = accepted.json()["data"]["id"]
        assert client.post(url, json=body).json()["data"]["id"] == receipt_id
        detail = client.get(f"{url}/{receipt_id}")
        assert detail.json()["data"]["registration_only"] is True
        assert [r["id"] for r in client.get(url).json()["data"]["items"]] == [receipt_id]
        assert client.post(f"{url}/{receipt_id}/void", json={"reason": "不可代作废"}).status_code == 404

        assert sync_service._current_sender(db, db.get(Invoice, order_id), db.get(Receipt, receipt_id)) == actor
        db.get(Receipt, receipt_id).sync_status = "failed"
        db.commit()
        retried = client.post(f"{url}/{receipt_id}/retry")
        assert retried.status_code == 200, retried.text
        assert retried.json()["data"]["registration_only"] is True

        next_funds = client.get(summary).json()["data"]["balance"]
        next_body = {**body, "request_key": "delegate-receipt-02", "balance_version": next_funds["version"]}

        def revoke_during_evidence(db):
            grant = db.scalar(select(InvoiceDelegateGrant).where(InvoiceDelegateGrant.delegate_user_id == actor))
            grant.can_register_receipts = False
            db.commit()
            return ["T/T"]

        monkeypatch.setattr(remote, "receipt_types", revoke_during_evidence)
        assert client.post(url, json=next_body).status_code == 404
        assert db.query(Receipt).filter_by(created_by=actor).count() == 1
        with pytest.raises(sender.SenderIneligible):
            sync_service._current_sender(db, db.get(Invoice, order_id), db.get(Receipt, receipt_id))
        assert client.get(summary).status_code == 404
        assert client.get(f"{url}/{receipt_id}").status_code == 404
        assert client.post(url, json=body).status_code == 404
        assert client.post(f"{url}/{receipt_id}/retry").status_code == 404
        assert client.get(url).json()["data"]["items"] == []
