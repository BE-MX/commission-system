"""Exercise document writes through the real routes, including customer scope SQL."""
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.core.database import get_db
from app.customer.access_service import CustomerAccessDenied
from app.invoice.models import Invoice, InvoiceLinkedSync
from app.invoice.router import router
from app.invoice_shipping.models import PrintJob
from tests.authority_helpers import seed_authority
from tests.test_invoice_shipping import shipping, draft, issue, collect


async def denied(request, error):
    # Match the application's ValueError status while exposing the cause in test diagnostics.
    return JSONResponse(status_code=400, content={"error": str(error), "cause": repr(error.__cause__)})


@pytest.mark.parametrize("mode,status", [
    ("owner", 200), ("other", 404), ("revoked", 403), ("disabled", 403), ("admin_only", 400),
])
def test_resolve_live_employee(shipping, mode, status):
    _, sessions, calls, _ = shipping
    with sessions() as db:
        grants = ["invoice:admin", "invoice:read"]
        if mode == "revoked":
            grants.remove("invoice:admin")
        if mode == "admin_only":
            grants.remove("invoice:read")
        seed_authority(db, 8, *grants)
        db.get(ArkUser, 8).is_active = mode != "disabled"
        invoice = db.get(Invoice, 10)
        if mode != "other":
            invoice.sales_user_id = 8
        invoice.linked_sync_id = "review"
        db.add(InvoiceLinkedSync(id="review", invoice_id=10, created_by=7, status="uncertain",
            request_key="review", request_hash="a" * 64, before={}, after={}, steps={"receipt": {"status": "done"}}))
        db.commit()

    def provide_db():
        with sessions() as db:
            yield db

    app = FastAPI(exception_handlers={CustomerAccessDenied: denied})
    app.include_router(router)
    app.dependency_overrides[get_db] = provide_db
    claims = {"sub": "8", "permissions": grants} if mode == "owner" else {"sub": "8", "roles": ["super_admin"]}
    app.dependency_overrides[get_current_user] = lambda: claims
    with TestClient(app) as client:
        response = client.post("/invoices/10/linked-sync/review/resolve",
            json={"confirmed": True, "reason": "Reviewed original documents"})
    assert response.status_code == status, response.text
    with sessions() as db:
        task = db.get(InvoiceLinkedSync, "review")
        if status == 200:
            assert task.status == "manual" and task.steps["resolution"]["operator_id"] == 8
            assert db.get(Invoice, 10).linked_sync_id is None
        else:
            assert task.status == "uncertain" and db.get(Invoice, 10).linked_sync_id == "review"
            if mode == "admin_only":
                assert response.json()["cause"] == "None"
    assert not calls


@pytest.mark.parametrize("action", ["create", "reprint"])
@pytest.mark.parametrize("mode,status", [("owner", 200), ("other", 404), ("revoked", 403)])
def test_shipping_live_employee(shipping, action, mode, status):
    client, sessions, calls, printed = shipping
    with sessions() as db:
        grants = ["invoice:write"]
        if mode != "revoked":
            grants.append("invoice_shipping:write")
        seed_authority(db, 8, *grants)
        if mode != "other":
            db.get(Invoice, 10).sales_user_id = 8
        db.commit()
    body = draft(client)
    if action == "reprint":
        first = issue(client, body)
        collect(client, printed)
    with sessions() as db:
        jobs = db.query(PrintJob).count()
    claims = {"sub": "8", "permissions": grants} if mode == "owner" else {"sub": "8", "roles": ["super_admin"]}
    client.app.dependency_overrides[get_current_user] = lambda: claims
    if action == "create":
        response = client.post("/10", json=body)
    else:
        response = client.post("/10/reprint", params={"shipment_id": first["id"], "print_job_id": first["print_job_id"]})
    assert response.status_code == status, response.text
    assert len(calls) == int(action == "reprint" or status == 200)
    with sessions() as db:
        assert db.query(PrintJob).count() == jobs + int(status == 200)


def test_document_subject_comes_from_live_actor(db):
    from app.portal.upstream_authority import begin_employee_document_write

    seed_authority(db, 8, "invoice:write")
    stale = {"id": 8, "sub": "7", "roles": ["super_admin"], "permissions": ["invoice:read_all"]}
    actor = begin_employee_document_write(db, stale, "invoice:write")
    assert actor["id"] == 8 and actor["sub"] == "8"
    assert "super_admin" not in actor["roles"] and actor["permissions"] == ["invoice:write"]
    assert stale["sub"] == "7"
