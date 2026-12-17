"""Exercise both deletion routes with live employee grants and real mirror ownership SQL."""
import pytest
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUserExternalBinding
from app.shipping_inspection import outbound_service
from app.shipping_inspection.models import ShippingOperationEvent
from tests.authority_helpers import seed_authority
from tests.test_invoice_deletion import (
    client, invoice, no_network, provider, receipt, replace_grants, user,
)

DELETE = ("invoice:delete", "receipt:delete", "shipping_inspection:delete")


@pytest.fixture
def scoped(db, invoice, receipt, provider, monkeypatch):
    monkeypatch.setattr(outbound_service, "_columns_cache", {})
    for sql in (
        "ALTER TABLE lsordertest.okki_outbound_records ADD COLUMN outbound_invoice_id TEXT",
        "ALTER TABLE lsordertest.okki_outbound_records ADD COLUMN company_id TEXT",
        "ALTER TABLE lsordertest.okki_outbound_record_items ADD COLUMN outbound_invoice_id TEXT",
        "ALTER TABLE lsordertest.okki_outbound_record_items ADD COLUMN order_id TEXT",
        "INSERT INTO lsordertest.okki_orders(order_id, company_id, user_id) VALUES ('123','101','sales-1')",
        "INSERT INTO lsordertest.okki_outbound_records(id, outbound_invoice_id, company_id, outbound_no) "
        "VALUES ('17','7','101','Rina-KC-1001')",
        "INSERT INTO lsordertest.okki_outbound_record_items(id, outbound_invoice_id, order_id) VALUES ('77','7','123')",
    ):
        db.execute(text(sql))
    db.add(ArkUserExternalBinding(ark_user_id=1, provider="okki", external_account_id="sales-1"))
    db.commit()
    return f"/api/invoice/invoices/{invoice.id}/deletion"


def confirm(client, path, version):
    return client.post(path, json={"expected_version": version, "confirmed": True})


def test_employee_preview(client, scoped, db, provider, user):
    replace_grants(db, 1, *DELETE)
    user["permissions"] = list(DELETE)
    response = client.get(scoped)
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["data"]["outbounds"]] == ["7"]
    assert provider["posts"] == []


def test_employee_confirm(client, scoped, db, provider, user):
    # A real preview before narrowing to self gives POST a valid version independently of GET.
    version = client.get(scoped).json()["data"]["version"]
    replace_grants(db, 1, *DELETE)
    user["permissions"] = list(DELETE)
    result = confirm(client, scoped, version)
    assert result.status_code == 200, result.text
    assert result.json()["data"]["status"] == "remote_deleted"
    assert provider["posts"] == ["outbound", "receipt", "order"]


@pytest.mark.parametrize("change,status", [
    ("invoice:delete", 403), ("shipping_inspection:delete", 403), ("receipt:delete", 403),
    ("other_owner", 404), ("unbound", 422),
])
def test_employee_rechecks_scope(client, scoped, db, provider, user, invoice, receipt, change, status):
    version = client.get(scoped).json()["data"]["version"]
    # Deliberately leave read_all and all actions in the old claims.
    replace_grants(db, 1, *(code for code in DELETE if code != change))
    if change == "other_owner":
        db.execute(text("UPDATE lsordertest.okki_orders SET user_id='sales-2' WHERE order_id='123'"))
    elif change == "unbound":
        db.query(ArkUserExternalBinding).filter_by(ark_user_id=1).update({"binding_status": "inactive"})
    db.commit()
    forged = {"id": 2, "sub": "2", "roles": ["super_admin"], "permissions": ["shipping_inspection:read_all"]}
    for response in (client.get(scoped, params=forged),
                     client.post(scoped, json={**forged, "expected_version": version, "confirmed": True})):
        assert response.status_code == status, response.text
        assert set(response.json()) == {"detail"}
        assert "Rina-KC-1001" not in response.text and "HK-RINA" not in response.text
    db.rollback()
    assert invoice.status == "synced" and not invoice.cancellation
    assert receipt.status == "active" and not db.query(ShippingOperationEvent).count()
    assert provider["posts"] == []


@pytest.mark.parametrize("mode", ["super_admin", "read_all", "no_outbound"])
def test_employee_existing_scopes(client, scoped, db, provider, mode):
    db.query(ArkUserExternalBinding).filter_by(ark_user_id=1).delete()
    db.commit()
    if mode == "super_admin":
        replace_grants(db, 1)
        seed_authority(db, 1, roles=("super_admin",))
    elif mode == "no_outbound":
        provider["outbound"] = None
        replace_grants(db, 1, "invoice:delete", "receipt:delete")
    response = client.get(scoped)
    assert response.status_code == 200, response.text
    result = confirm(client, scoped, response.json()["data"]["version"])
    assert result.status_code == 200, result.text
    assert provider["posts"] == ([] if mode == "no_outbound" else ["outbound"]) + ["receipt", "order"]


def test_employee_invalid_token_still_unauthorized(client, scoped, provider):
    del client.app.dependency_overrides[get_current_user]
    client.headers["Authorization"] = "Bearer invalid-test-token"
    for response in (client.get(scoped), confirm(client, scoped, "0" * 64)):
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert provider["posts"] == []


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("change,status", [("owner", 404), ("read_all", 404), ("invoice_owner", 404), ("disabled", 403)])
def test_employee_scope_changes_during_evidence(client, scoped, db, provider, user, invoice, monkeypatch, method, change, status):
    from app.auth.models import ArkUser
    from app.invoice import lifecycle_remote

    if change == "read_all":
        db.execute(text("UPDATE lsordertest.okki_orders SET user_id='sales-2' WHERE order_id='123'"))
        db.commit()
    elif change == "invoice_owner":
        db.execute(text("UPDATE ark_invoices SET sales_user_id=2 WHERE xiaoman_order_id='123'"))
        replace_grants(db, 1, *DELETE, "receipt:read_all", "invoice:read_all")
    else:
        replace_grants(db, 1, *DELETE)
    version = client.get(scoped).json()["data"]["version"]
    original = lifecycle_remote.read

    def read(session, kind, identity):
        if kind == "receipt":
            assert not session.in_transaction()
            if change == "owner":
                session.execute(text("UPDATE lsordertest.okki_orders SET user_id='sales-2' WHERE order_id='123'"))
            elif change == "invoice_owner":
                replace_grants(session, 1, *DELETE, "receipt:read_all")
            elif change == "disabled":
                session.get(ArkUser, 1).is_active = False
            else:
                replace_grants(session, 1, *DELETE)
            session.commit()
        return original(session, kind, identity)

    monkeypatch.setattr(lifecycle_remote, "read", read)
    response = client.get(scoped) if method == "GET" else confirm(client, scoped, version)
    db.rollback()
    assert (response.status_code, invoice.status, provider["posts"]) == (status, "synced", []), response.text
    assert not invoice.cancellation and "Rina-KC-1001" not in response.text
    assert not db.query(ShippingOperationEvent).count()


@pytest.mark.parametrize("change,status", [("invoice:delete", 403), ("shipping_inspection:delete", 403), ("owner", 404), ("invoice_scope", 404)])
def test_employee_rechecked_after_outbound_read(client, scoped, db, provider, invoice, monkeypatch, change, status):
    from app.shipping_inspection import outbound_delete_client

    if change == "invoice_scope":
        db.execute(text("UPDATE ark_invoices SET sales_user_id=2 WHERE xiaoman_order_id='123'"))
        replace_grants(db, 1, *DELETE, "receipt:read_all", "invoice:read_all")
    version = client.get(scoped).json()["data"]["version"]
    original = outbound_delete_client.read

    def read(*args):
        if not provider["posts"]:
            if change == "owner":
                db.execute(text("UPDATE lsordertest.okki_orders SET user_id='sales-2' WHERE order_id='123'"))
                replace_grants(db, 1, *DELETE)
            elif change == "invoice_scope":
                replace_grants(db, 1, *DELETE, "receipt:read_all")
            else:
                replace_grants(db, 1, *(code for code in (*DELETE, "shipping_inspection:read_all") if code != change))
        return original(*args)

    monkeypatch.setattr(outbound_delete_client, "read", read)
    response = confirm(client, scoped, version)
    db.rollback()
    assert (response.status_code, provider["posts"]) == (status, [])
    assert "Rina-KC-1001" not in response.text
    assert not db.query(ShippingOperationEvent).count()


def test_employee_history_does_not_expose_another_operators_outbound(client, scoped, db, provider, user):
    version = client.get(scoped).json()["data"]["version"]
    assert confirm(client, scoped, version).status_code == 200
    seed_authority(db, 2, *DELETE, "invoice:read_all", "receipt:read_all")
    db.add(ArkUserExternalBinding(ark_user_id=2, provider="okki", external_account_id="sales-2"))
    db.commit()
    user.update(sub="2", roles=["super_admin"])
    for response in (client.get(scoped), confirm(client, scoped, version)):
        assert response.status_code == 404, response.text
        assert "outbound:7" not in response.text
    assert provider["posts"] == ["outbound", "receipt", "order"]


def prior_outbound(db, invoice, provider, operator, status="done"):
    from app.shipping_inspection import audit_service, outbound_delete_service as deletion

    if operator is not None:
        if operator == 2:
            seed_authority(db, 2, roles=("super_admin",))
        audit_service.record(db, deletion.DELETED, operator, "17",
            context={"scope": deletion.SCOPE, "source": "scheduler" if operator == 0 else "pc"}, request_id="7")
    step = {"status": status, "number": "HISTORY-PRIVATE"}
    if status != "done":
        step.update(before=provider["outbound"], record={"outbound_invoice_id": "7", "outbound_record_id": "17",
            "company_id": "101", "outbound_no": "HISTORY-PRIVATE"})
    invoice.status = "cancel_pending"
    invoice.cancellation = {"status": "cascade_uncertain", "previous_status": "synced",
        "deletion": {"steps": {"outbound:7": step}}}
    provider["outbound"] = None
    db.commit()


@pytest.mark.parametrize("operator,status", [(2, "done"), (0, "done"), (None, "done"), (2, "sending"), (None, "uncertain")])
def test_history_current_owner_can_complete(client, scoped, db, invoice, receipt, provider, operator, status):
    prior_outbound(db, invoice, provider, operator, status)
    version = client.get(scoped).json()["data"]["version"]
    replace_grants(db, 1, *DELETE)
    preview = client.get(scoped)
    result = confirm(client, scoped, version)
    assert (preview.status_code, result.status_code) == (200, 200), (preview.text, result.text)
    assert preview.json()["data"]["version"] == version
    assert result.json()["data"]["status"] == "remote_deleted"
    assert provider["posts"] == ["receipt", "order"]
    assert receipt.status == "remote_deleted"
    assert confirm(client, scoped, version).status_code == 200
    assert provider["posts"] == ["receipt", "order"]


def change_link(db, change):
    if change == "transfer":
        db.execute(text("UPDATE lsordertest.okki_orders SET user_id='sales-2' WHERE order_id='123'"))
    elif change == "no_header":
        db.execute(text("DELETE FROM lsordertest.okki_outbound_records WHERE id='17'"))
    elif change == "no_order":
        db.execute(text("DELETE FROM lsordertest.okki_orders WHERE order_id='123'"))
    elif change == "no_detail":
        db.execute(text("DELETE FROM lsordertest.okki_outbound_record_items WHERE id='77'"))
    elif change == "company":
        db.execute(text("UPDATE lsordertest.okki_outbound_records SET company_id='102' WHERE id='17'"))
    else:
        # A different order for the same salesperson and customer still passes owner scope.
        db.execute(text("INSERT INTO lsordertest.okki_orders(order_id,company_id,user_id) VALUES ('456','101','sales-1')"))
        if change == "other_order":
            db.execute(text("UPDATE lsordertest.okki_outbound_record_items SET order_id='456' WHERE id='77'"))
        elif change == "shared":
            db.execute(text("INSERT INTO lsordertest.okki_outbound_record_items(id,outbound_invoice_id,order_id) VALUES ('78','7','456')"))
        else:
            raise AssertionError(change)
    db.commit()


@pytest.mark.parametrize("history,change,full", [
    (True, "transfer", False), (True, "no_header", False), (True, "no_order", False),
    (True, "no_detail", False), (True, "other_order", False), (True, "shared", False),
    (True, "company", True), (True, "other_order", True), (True, "no_header", True),
    (False, "other_order", False), (False, "shared", False), (False, "other_order", True),
])
def test_current_link_required_before_receipts(client, scoped, db, invoice, receipt, provider, history, change, full):
    if history:
        prior_outbound(db, invoice, provider, 1)
    version = client.get(scoped).json()["data"]["version"]
    if not full:
        replace_grants(db, 1, *DELETE)
    change_link(db, change)
    before = invoice.cancellation
    preview = client.get(scoped)
    result = confirm(client, scoped, version)
    db.rollback()
    assert (preview.status_code, result.status_code, provider["posts"]) == (404, 404, [])
    assert invoice.cancellation == before and receipt.status == "active"
    for response in (preview, result):
        assert set(response.json()) == {"detail"}
        assert "HISTORY-PRIVATE" not in response.text and "Rina-KC-1001" not in response.text


@pytest.mark.parametrize("full", [True, False])
def test_changed_link_during_outbound_capture(client, scoped, db, provider, monkeypatch, full):
    from app.shipping_inspection import outbound_delete_client

    if not full:
        replace_grants(db, 1, *DELETE)
    version = client.get(scoped).json()["data"]["version"]
    original = outbound_delete_client.read

    def read(*args):
        if not provider["posts"]:
            change_link(db, "other_order")
        return original(*args)

    monkeypatch.setattr(outbound_delete_client, "read", read)
    response = confirm(client, scoped, version)
    assert (response.status_code, provider["posts"]) == (404, [])
    assert "Rina-KC-1001" not in response.text


@pytest.mark.parametrize("change", ["done_active", "foreign_before", "foreign_record"])
def test_history_conflict_blocks_before_receipts(client, scoped, db, invoice, provider, receipt, change):
    from copy import deepcopy

    active = provider["outbound"]
    prior_outbound(db, invoice, provider, None, "done" if change == "done_active" else "sending")
    if change == "done_active":
        provider["outbound"] = active
    else:
        state = deepcopy(invoice.cancellation)
        step = state["deletion"]["steps"]["outbound:7"]
        if change == "foreign_before":
            step["before"]["record_list"][0]["order_id"] = "456"
        else:
            step["record"]["outbound_invoice_id"] = "99"
        invoice.cancellation = state
        db.commit()
    preview = client.get(scoped)
    version = preview.json().get("data", {}).get("version", "0" * 64)
    result = confirm(client, scoped, version)
    assert (preview.status_code, result.status_code, provider["posts"]) == (404, 404, [])
    assert receipt.status == "active"
    for response in (preview, result):
        assert "HISTORY-PRIVATE" not in response.text and "Rina-KC-1001" not in response.text


def test_owner_lost_after_outbound_stops_before_receipt(client, scoped, db, provider, invoice, receipt, monkeypatch):
    from datetime import datetime, timedelta
    from app.invoice import deletion_service
    from app.shipping_inspection import outbound_delete_client

    replace_grants(db, 1, *DELETE)
    version = client.get(scoped).json()["data"]["version"]
    original = outbound_delete_client._request

    def remove(*args, **kwargs):
        result = original(*args, **kwargs)
        change_link(db, "transfer")
        return result

    monkeypatch.setattr(outbound_delete_client, "_request", remove)
    response = confirm(client, scoped, version)
    db.rollback()
    assert (response.status_code, provider["posts"], receipt.status) == (404, ["outbound"], "active")
    assert "Rina-KC-1001" not in response.text
    assert client.get(scoped).status_code == 404
    assert invoice.status == "cancel_pending"
    flow = invoice.cancellation["deletion"]
    assert flow["steps"]["outbound:7"]["status"] == "done"
    deadline = datetime.fromisoformat(flow["lease_until"])
    assert timedelta(minutes=4) < deadline - deletion_service.beijing_now() <= timedelta(minutes=5)
    db.execute(text("UPDATE lsordertest.okki_orders SET user_id='sales-1' WHERE order_id='123'"))
    db.commit()
    refreshed = client.get(scoped).json()["data"]["version"]
    assert confirm(client, scoped, refreshed).json()["data"]["status"] == "running"
    assert provider["posts"] == ["outbound"]
    monkeypatch.setattr(deletion_service, "beijing_now", lambda: deadline + timedelta(seconds=1))
    refreshed = client.get(scoped).json()["data"]["version"]
    assert confirm(client, scoped, refreshed).json()["data"]["status"] == "remote_deleted"
    assert provider["posts"] == ["outbound", "receipt", "order"]


def test_incomplete_mirror_line_blocks_authorization(client, scoped, db, provider):
    replace_grants(db, 1, *DELETE)
    version = client.get(scoped).json()["data"]["version"]
    db.execute(text("INSERT INTO lsordertest.okki_outbound_record_items(id,outbound_invoice_id,order_id) VALUES ('78','7',NULL)"))
    db.commit()
    preview = client.get(scoped)
    result = confirm(client, scoped, version)
    assert (preview.status_code, result.status_code, provider["posts"]) == (404, 404, [])


@pytest.mark.parametrize("historical", [False, True])
def test_cross_customer_evidence_is_not_returned(client, scoped, db, invoice, provider, receipt, historical):
    replace_grants(db, 1, *DELETE)
    provider["outbound"]["company_info"]["id"] = "999"
    if historical:
        prior_outbound(db, invoice, provider, None, "sending")
    preview = client.get(scoped)
    version = preview.json().get("data", {}).get("version", "0" * 64)
    result = confirm(client, scoped, version)
    assert (preview.status_code, result.status_code, provider["posts"]) == (404, 404, [])
    assert receipt.status == "active"
    for response in (preview, result):
        assert "HISTORY-PRIVATE" not in response.text and "Rina-KC-1001" not in response.text
