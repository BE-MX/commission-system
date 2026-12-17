"""Live delegated portal follow-up regressions; SQLite only."""
import pytest
from fastapi import HTTPException
from app.auth.models import ArkUser, ArkUserRole
from app.invoice import service, order_sync_execution as execution, xiaoman_service
from app.invoice.models import Invoice, InvoiceDelegateGrant
from app.invoice.schemas import InvoiceCreate
from tests.authority_helpers import seed_authority
from tests.test_invoice_scope import _client, _create_payload, seed_invoice_product_pair

def _body():
    return _create_payload().model_dump(mode="json", exclude={"receipt_draft", "internal_received", "internal_balance", "local_deposit_amount", "local_deposit_charge"}) | {"inspection_requirement": "single", "source_type": "portal", "sales_user_id": 7, "source_order_id": "12345678-1234-4234-8234-123456789012", "source_order_name": "Portal test"}

@pytest.fixture
def delegated(db):
    row = service.create_invoice(db, InvoiceCreate(**_body()), user_id=7, allow_portal_source=True)
    grant = InvoiceDelegateGrant(delegate_user_id=5, sales_user_id=7, created_by=6)
    db.add(grant)
    seed_authority(db, 5, "invoice:read", "invoice:write", "invoice:sync", "invoice:delete")
    return row.id, grant.id


def test_portal_delegate_editor_and_validate(db, delegated):
    identity, _ = delegated
    with _client(db, sub="5", permissions=["invoice:read", "invoice:write", "invoice:sync"]) as client:
        row = client.get(f"/api/invoice/invoices/{identity}").json()["data"]
        assert row["delegate_portal_followup"] is True
        assert row["delegate_read_only"] is False
        body = _body()
        body["remark"] = "Delegated revision"
        response = client.put(f"/api/invoice/invoices/{identity}", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["remark"] == body["remark"]
        response = client.post(f"/api/invoice/invoices/{identity}/validate")
        assert response.status_code == 200, response.text
    db.expire_all()
    row = db.get(Invoice, identity)
    assert (row.created_by, row.sales_user_id, row.source_type) == (7, 7, "portal")


@pytest.mark.parametrize("withdrawal", ["revoke", "owner_disabled", "actor_disabled", "permission"])
def test_portal_followup_rechecks_live_authority(db, delegated, withdrawal):
    identity, grant_id = delegated
    with _client(db, sub="5", permissions=["invoice:read", "invoice:write", "invoice:sync"]) as client:
        assert client.get(f"/api/invoice/invoices/{identity}").status_code == 200
        if withdrawal == "revoke":
            db.delete(db.get(InvoiceDelegateGrant, grant_id))
        elif withdrawal.endswith("disabled"):
            db.get(ArkUser, 7 if withdrawal == "owner_disabled" else 5).is_active = False
        else:
            db.query(ArkUserRole).filter_by(user_id=5).delete(synchronize_session=False)
        db.commit()
        for method, suffix in [("put", ""), ("post", "/validate"), ("post", "/sync")]:
            response = getattr(client, method)(f"/api/invoice/invoices/{identity}{suffix}",
                **({"json": _body()} if method == "put" else {}))
            assert response.status_code in {403, 404}, response.text


@pytest.mark.parametrize("source,mode", [("manual", "legacy"), ("okki_screenshot", "legacy")])
def test_other_source_delegate_stays_read_only(db, delegated, source, mode):
    portal = db.get(Invoice, delegated[0])
    row = Invoice(invoice_no=f"OTHER-{source}", source_type=source, transaction_mode=mode,
                  customer_id=portal.customer_id, customer_name=portal.customer_name,
                  invoice_date=portal.invoice_date, created_by=7, sales_user_id=7)
    db.add(row)
    db.flush()
    identity = row.id
    db.commit()
    with _client(db, sub="5", permissions=["invoice:read", "invoice:write", "invoice:sync"]) as client:
        row = client.get(f"/api/invoice/invoices/{identity}").json()["data"]
        assert row["delegate_read_only"] is True
        assert row["delegate_portal_followup"] is False
        for method, suffix in [("put", ""), ("post", "/validate"), ("post", "/sync")]:
            response = getattr(client, method)(f"/api/invoice/invoices/{identity}{suffix}",
                **({"json": _body()} if method == "put" else {}))
            assert response.status_code == 404, response.text


def test_portal_delegate_does_not_gain_delete(db, delegated):
    identity, _ = delegated
    with _client(db, sub="5", permissions=["invoice:delete"]) as client:
        response = client.delete(f"/api/invoice/invoices/{identity}")
        assert response.status_code == 404, response.text
    db.expire_all()
    assert db.get(Invoice, identity).status != "deleted"


def test_sync_reaches_provider_boundary_with_real_authority(db, delegated, monkeypatch):
    identity, _ = delegated
    calls = []
    def provider_payload(db_, row):
        calls.append(row.id)
        raise HTTPException(503, "Isolated provider boundary")
    monkeypatch.setattr(xiaoman_service, "build_push_payload", provider_payload)
    monkeypatch.setattr(execution.product_service, "reconcile_custom_products", lambda db_: None)
    monkeypatch.setattr(service, "validate_invoice", lambda row: [])
    with _client(db, sub="5", permissions=["invoice:sync"]) as client:
        response = client.post(f"/api/invoice/invoices/{identity}/sync")
        assert response.status_code == 503, response.text
    assert calls == [identity]






def test_synced_portal_linked_edit_runs_order_without_financial_or_outbound_write(db, delegated, monkeypatch):
    from app.invoice import linked_sync_service as linked, linked_execution, outbound_followup_service
    from app.receipt import remote
    identity, _ = delegated
    row = db.get(Invoice, identity)
    row.xiaoman_order_id, row.sync_status = "12345", "synced"
    db.commit()
    expected = linked.edit_version(service.get_invoice(db, identity))
    db.rollback()
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [])
    monkeypatch.setattr(remote, "read", lambda *a, **kw: {})
    monkeypatch.setattr(remote, "order_snapshot", lambda *a: {"rows": []})
    monkeypatch.setattr(xiaoman_service, "build_push_payload", lambda *a: ({"product_list": []}, {}, []))
    monkeypatch.setattr(service, "validate_invoice", lambda row: [])
    monkeypatch.setattr(linked_execution.linked_outbound_service, "summarize", lambda *a: {"status": "manual", "message": "Read only summary", "documents": [{"id": "secret"}], "differences": {"amount": 99}})
    calls = []
    def order_push(db_, invoice_id, user, **kwargs):
        invoice, actor = execution.edit_authority.prepare_recovery(db_, invoice_id, user, "invoice:sync", allow_portal_delegate=True)
        calls.append((invoice.xiaoman_order_id, invoice.items[0].quantity, kwargs["follow_outbound"]))
        invoice.sync_status = "synced"
        db_.commit()
        return {"ok": True}
    monkeypatch.setattr(execution, "run", order_push)
    def forbidden(*a, **kw):
        raise AssertionError("Delegation must not write outbound or receipt")
    monkeypatch.setattr(outbound_followup_service, "safely_run", forbidden)
    monkeypatch.setattr(linked_execution.balance, "calculate", lambda *a, **kw: {
        "effective_amount": "0", "total_amount": "20", "remaining_amount": "20"})
    body = _body()
    body["items"][0]["quantity"] = 2
    with _client(db, sub="5", permissions=["invoice:read", "invoice:write", "invoice:sync"]) as client:
        response = client.post(f"/api/invoice/invoices/{identity}/linked-sync", json={
            "invoice": body, "request_key": "delegate-linked-request-01", "expected_version": expected})
        assert response.status_code == 200, response.text
        operation = response.json()["data"]["operation"]["id"]
        response = client.post(f"/api/invoice/invoices/{identity}/linked-sync/{operation}/run")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["steps"]["order"]["status"] == "done"
        for result in (response.json()["data"], client.get(f"/api/invoice/invoices/{identity}/linked-sync").json()["data"]):
            assert set(result["steps"]["outbound"]) == {"status", "message"}
            assert set(result["steps"]["receipt"]) == {"status", "message"}
        assert client.post(f"/api/invoice/invoices/{identity}/linked-sync/{operation}/run?recheck=true").status_code == 403
        assert client.post(f"/api/invoice/invoices/{identity}/linked-sync/{operation}/close").status_code == 404
    assert calls == [("12345", 2, False)]

@pytest.mark.parametrize("field,value", [("internal_received", "1"), ("internal_balance", "1"),
                                        ("receipt_draft", None), ("local_deposit_amount", "1")])
def test_portal_delegate_rejects_financial_field_injection(db, delegated, field, value):
    identity, _ = delegated
    body = _body() | {field: value}
    with _client(db, sub="5", permissions=["invoice:write"]) as client:
        response = client.put(f"/api/invoice/invoices/{identity}", json=body)
        assert response.status_code == 403, response.text


def test_real_current_sync_edits_original_order_as_delegate_without_financial_writes(db, delegated, monkeypatch):
    from tests.current_order_sync_helpers import install_transport
    from tests.test_invoice_okki_push import _seed_settings, _seed_binding
    from app.invoice import okki_client, outbound_task_service, outbound_followup_service
    from app.invoice.models import InvoiceSyncLog, OkkiOutboundTask
    from app.receipt import invoice_link
    identity, _ = delegated
    install_transport(db, monkeypatch)
    _seed_settings(db)
    _seed_binding(db, ark_user_id=7, external_account_id="777007")
    db.get(ArkUser, 7).okki_department_id = 24925
    row = service.get_invoice(db, identity)
    row.xiaoman_order_id, row.sync_status = "12345", "not_synced"
    row.items[0].xiaoman_unique_id = "501"
    row.items[0].quantity = 2
    row.items[0].total_price = row.items[0].price_per_piece * row.items[0].quantity
    row.outbound_auto_requested = 1
    service._refresh_invoice_totals(row)
    db.commit()
    sent = []
    def provider(db_, payload, **kwargs):
        sent.append(payload)
        return {"order_id": "12345", "order_no": "Original-order", "product_list": payload["product_list"]}
    monkeypatch.setattr(okki_client, "push_order", provider)
    def forbidden(*a, **kw):
        raise AssertionError("Order delegate must not mutate receipts or outbound")
    for name in ("arm", "mark_success"):
        monkeypatch.setattr(invoice_link, name, forbidden)
    for name in ("enqueue_outbound_task", "requeue_waiting_stock_after_invoice_sync"):
        monkeypatch.setattr(outbound_task_service, name, forbidden)
    monkeypatch.setattr(outbound_followup_service, "safely_run", forbidden)
    with _client(db, sub="5", permissions=["invoice:sync"]) as client:
        response = client.post(f"/api/invoice/invoices/{identity}/sync")
        assert response.status_code == 200, response.text
        assert response.json()["data"]["ok"] is True, response.text
    assert len(sent) == 1
    assert str(sent[0]["order_id"]) == "12345"
    assert str(sent[0]["create_user"]) == "777007"
    assert sent[0]["product_list"][0]["count"] == 2
    db.expire_all()
    log = db.query(InvoiceSyncLog).filter_by(invoice_id=identity, action="update", success=1).one()
    assert log.operator_id == 5 and log.action == "update"
    assert db.get(Invoice, identity).sales_user_id == 7
    assert db.query(OkkiOutboundTask).filter_by(invoice_id=identity).count() == 0


def test_delegate_order_amount_change_recalculates_derived_balance(db, delegated):
    from decimal import Decimal
    identity, _ = delegated
    row = db.get(Invoice, identity)
    row.internal_received, row.internal_balance = Decimal("3"), Decimal("7")
    db.commit()
    body = _body()
    body["items"][0]["quantity"] = 2
    with _client(db, sub="5", permissions=["invoice:write"]) as client:
        response = client.put(f"/api/invoice/invoices/{identity}", json=body)
        assert response.status_code == 200, response.text
        assert "internal_balance" not in response.json()["data"]
    db.expire_all()
    row = db.get(Invoice, identity)
    assert row.internal_received == Decimal("3")
    assert row.total_amount == Decimal("20")
    assert row.internal_balance == Decimal("17")


@pytest.fixture
def delegate_created_order(db, delegated, monkeypatch):
    from app.invoice import okki_client, linked_outbound_service, order_sync_queue as queue
    from app.invoice.models import OkkiOutboundTask
    from tests.current_order_sync_helpers import install_transport
    from tests.test_invoice_okki_push import _seed_binding, _seed_settings

    identity, _ = delegated
    install_transport(db, monkeypatch)
    _seed_settings(db)
    _seed_binding(db, ark_user_id=7, external_account_id="777007")
    db.get(ArkUser, 7).okki_department_id = 24925
    seed_authority(db, 7, "invoice:read", "invoice:write", "invoice:sync")
    sent = []

    def provider(session, payload, **kwargs):
        sent.append(payload.get("order_id"))
        return {"order_id": "12345", "product_list": [
            {**item, "unique_id": "501"} for item in payload["product_list"]]}

    monkeypatch.setattr(okki_client, "push_order", provider)
    monkeypatch.setattr(linked_outbound_service, "find_related", lambda *args: [])
    task = queue.accept(db, identity, {"id": 5})
    result = queue.execute(db, task["id"], propagate_errors=True)
    assert result["status"] == "done", result
    assert not db.get(Invoice, identity).outbound_auto_requested
    assert db.query(OkkiOutboundTask).count() == 0
    db.rollback()
    return identity, sent, task["id"]


def test_owner_resumes_delegate_order_without_reposting(db, delegate_created_order):
    from app.invoice import order_sync_queue as queue
    from app.invoice.models import OkkiOutboundTask, InvoiceSyncLog

    identity, sent, original = delegate_created_order
    assert queue.accept(db, identity, {"id": 5})["id"] == original
    task = queue.accept(db, identity, {"id": 7})
    assert task["id"] != original
    db.rollback()
    assert queue.accept(db, identity, {"id": 7})["id"] == task["id"]
    result = queue.execute(db, task["id"], propagate_errors=True)
    assert result["result"]["outbound_sync"]["status"] == "pending", result
    db.rollback()
    assert queue.accept(db, identity, {"id": 7})["id"] == task["id"]
    assert len(sent) == 1
    assert db.get(Invoice, identity).outbound_auto_requested == 1
    outbound = db.query(OkkiOutboundTask).one()
    assert (outbound.invoice_id, outbound.order_id, outbound.status) == (identity, "12345", "pending")
    assert db.query(InvoiceSyncLog).filter_by(action="outbound_queue").one().operator_id == 7


def test_revoked_handoff_keeps_order_success_for_next_operator(db, delegate_created_order):
    from app.invoice import order_sync_queue as queue
    from app.invoice.models import OkkiOutboundTask

    identity, sent, _ = delegate_created_order
    seed_authority(db, 8, "invoice:sync", "invoice:read_all")
    task = queue.accept(db, identity, {"id": 8})
    db.get(ArkUser, 8).is_active = False
    db.commit()
    with pytest.raises(HTTPException) as revoked:
        queue.execute(db, task["id"], propagate_errors=True)
    assert revoked.value.status_code == 403
    assert db.query(OkkiOutboundTask).count() == 0
    db.rollback()
    retry = queue.accept(db, identity, {"id": 7})
    result = queue.execute(db, retry["id"], propagate_errors=True)
    assert result["result"]["outbound_sync"]["status"] == "pending"
    assert db.query(OkkiOutboundTask).count() == 1
    assert len(sent) == 1


def test_existing_remote_outbound_is_not_recreated_on_later_click(db, delegate_created_order, monkeypatch):
    from app.invoice import order_sync_queue as queue, linked_outbound_service
    from app.invoice.models import OkkiOutboundTask

    identity, sent, _ = delegate_created_order
    related = [{"outbound_invoice_id": "112233"}]
    monkeypatch.setattr(linked_outbound_service, "find_related", lambda *args: related)
    task = queue.accept(db, identity, {"id": 7})
    result = queue.execute(db, task["id"], propagate_errors=True)
    assert "已有出库单" in result["result"]["outbound_sync"]["message"]
    db.rollback()
    related.clear()
    assert queue.accept(db, identity, {"id": 7})["id"] == task["id"]
    assert db.query(OkkiOutboundTask).count() == 0
    assert not db.get(Invoice, identity).outbound_auto_requested
    assert len(sent) == 1


@pytest.mark.parametrize("condition", ["disabled", "presale", "missing_fact", "different_order", "uncertain"])
def test_handoff_requires_trusted_create_and_eligible_order(db, delegate_created_order, monkeypatch, condition):
    from app.core.config import get_settings
    from app.invoice import outbound_task_service
    from app.invoice.models import InvoiceSyncLog, OkkiOutboundTask

    identity, _, _ = delegate_created_order
    invoice = db.get(Invoice, identity)
    if condition == "disabled":
        monkeypatch.setattr(get_settings(), "OKKI_OUTBOUND_AUTO_ENABLED", False)
    elif condition == "presale":
        invoice.order_type = "presale"
    elif condition == "missing_fact":
        db.query(InvoiceSyncLog).filter_by(action="create").one().response_body = '{"order_id":"12345"}'
    elif condition == "different_order":
        invoice.xiaoman_order_id = "99999"
    else:
        db.add(OkkiOutboundTask(invoice_id=identity, order_id="12345", status="uncertain"))
    db.flush()
    assert not outbound_task_service.needs_delegate_handoff(db, invoice, {"id": 7})


def test_owner_linked_update_after_delegate_create_enqueues_once(db, delegate_created_order, monkeypatch):
    from app.invoice import linked_sync_service as linked, linked_execution
    from app.invoice.models import OkkiOutboundTask
    from app.receipt import remote

    identity, sent, _ = delegate_created_order
    invoice = service.get_invoice(db, identity)
    expected = linked.edit_version(invoice)
    item_id = invoice.items[0].id
    db.rollback()
    monkeypatch.setattr(remote, "order_receipts", lambda *args: [])
    monkeypatch.setattr(remote, "order_snapshot", lambda *args: {"rows": []})
    monkeypatch.setattr(linked_execution.balance, "calculate", lambda *args, **kw: {
        "effective_amount": "0", "total_amount": "20", "remaining_amount": "20"})
    body = _body()
    body["items"][0].update(id=item_id, quantity=2)
    with _client(db, sub="7", permissions=["invoice:read", "invoice:write", "invoice:sync"]) as client:
        path = f"/api/invoice/invoices/{identity}/linked-sync"
        response = client.post(path, json={"invoice": body, "request_key": "owner-after-delegate-01",
                                           "expected_version": expected})
        assert response.status_code == 200, response.text
        operation = response.json()["data"]["operation"]["id"]
        response = client.post(f"{path}/{operation}/run")
        assert response.status_code == 200, response.text
        steps = response.json()["data"]["steps"]
        assert steps["order"]["status"] == "done", steps
        assert steps["outbound"]["status"] == "pending", steps
    assert len(sent) == 2 and str(sent[-1]) == "12345"
    assert db.get(Invoice, identity).outbound_auto_requested == 1
    assert db.query(OkkiOutboundTask).one().status == "pending"
