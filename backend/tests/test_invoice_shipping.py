"""From an invoice without outbound records through private preview and office spooling."""
from base64 import b64decode
from decimal import Decimal
from secrets import token_hex
from io import BytesIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy.orm import sessionmaker

from app.auth.dependencies import get_current_user
from app.auth.models import ArkRole, ArkUser
from app.core.config import get_settings
from app.core.database import get_db
from app.core.time import beijing_today
from app.invoice.models import Invoice, InvoiceItem
from app.invoice_shipping import carriers, print_queue, service
from app.invoice_shipping.models import PrintChannel, PrintJob, Shipment
from app.invoice_shipping.print_hub_router import router as hub_router
from app.invoice_shipping.router import router
from app.tracking.models import ShipmentTracking, Waybill


@pytest.fixture
def shipping(engine, monkeypatch):
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        db.add_all(PrintChannel(carrier=c, is_paused=False) for c in ("DHL", "FEDEX"))
        db.add(ArkUser(id=7, username="sales", real_name="Sales", password_hash="-",
                       roles=[ArkRole(name="super_admin", label="admin")]))
        db.add(Invoice(id=10, invoice_no="TEST-10", customer_id="abc", customer_name="Buyer",
                       contact_name="Receiver", contact_phone="9015550123", contact_email="buyer@example.org",
                       delivery_address="123 Main, Memphis, TN 38116, USA", sales_user_id=7, created_by=7,
                       invoice_date=beijing_today(), order_type="production", status="ready",
                       express_channel="DHL9610", currency="USD",
                       items=[InvoiceItem(product_name="Hair", product_display="Extensions", color="Black",
                                          net_weight_grams="20g", quantity=2, total_price=Decimal("10"))]))
        db.commit()
    config = get_settings()
    for field in ("DHL_API_USERNAME", "DHL_API_PASSWORD",
                  "SHIPPING_FEDEX_CLIENT_ID", "SHIPPING_FEDEX_CLIENT_SECRET", "SHIPPING_FEDEX_ACCOUNT"):
        monkeypatch.setattr(config, field, "fixture")
    monkeypatch.setattr(config, "SHIPPING_DHL_ACCOUNT", "123456789")
    monkeypatch.setattr(config, "SHIPPING_DHL_9610_ACCOUNT", "987654321")
    monkeypatch.setattr(config, "SHIPPING_DHL_9610_ENABLED", True)
    monkeypatch.setattr(config, "SHIPPING_SANDBOX", False)
    for identity in ("DHL", "FEDEX", "SERVER"):
        monkeypatch.setattr(config, f"PRINT_{identity}_KEY", token_hex(32))
    monkeypatch.setattr(config, "SHIPPING_SHIPPER", dict(
        name="Sender", company="Exporter", phone="53255550101", country="CN",
        city="Qingdao", postal_code="266071", address1="88 Test Road"))
    buf = BytesIO()
    writer = Canvas(buf, pagesize=(288, 432))
    for page in range(2):
        writer.drawString(30, 160, f"TEST LABEL {page + 1}")
        writer.showPage()
    writer.save()
    calls, printed = [], []

    def carrier(name, data, settings):
        with sessions() as db:
            assert db.query(Shipment).filter_by(status="creating").count() == 1
        calls.append((name, data))
        return str(9876543200 + len(calls)), buf.getvalue()

    monkeypatch.setattr(carriers, "create_shipment", carrier)
    monkeypatch.setattr(print_queue, "SessionLocal", sessions)

    def provide_db():
        with sessions() as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.include_router(hub_router, prefix="/api/print-assistant")
    app.dependency_overrides[get_db] = provide_db
    app.dependency_overrides[get_current_user] = lambda: {"sub": "7", "roles": ["super_admin"]}
    with TestClient(app, base_url="https://testserver") as client:
        yield client, sessions, calls, printed


def device(role="DHL", **kwargs):
    data = dict(role=role, device_id={"DHL": "a", "FEDEX": "b", "SERVER": "c"}[role] * 32,
                device_name=f"{role}-PC", printer={"DHL": "DHL office", "FEDEX": "FedEx office", "SERVER": ""}[role],
                version="1.0.0", paused=False, error="")
    return {**data, **kwargs}


def post(client, path, body, *, identity=None, expected=200):
    key = getattr(get_settings(), "PRINT_" + (identity or body["role"]) + "_KEY")
    response = client.post("/api/print-assistant/" + path, json=body, headers={"Authorization": "Bearer " + key})
    assert response.status_code == expected
    if expected == 200:
        assert "no-store" in response.headers["cache-control"]
        return response.json()["data"]


def finish_body(body, job, **changes):
    return dict(**body, id=job["id"], receipt=job["receipt"], sent=changes.get("sent", True),
                message=changes.get("message", ""))


def collect(client, printed, role="DHL", **changes):
    body = device(role)
    post(client, "heartbeat", body)
    job = post(client, "claim", body)["job"]
    if job:
        printed.append((b64decode(job["pdf"]), body["printer"]))
        post(client, "finish", finish_body(body, job, **changes))


def draft(client):
    response = client.get("/10")
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    return dict(result["draft"], revision=result["revision"], weight_kg=1, length_cm=30, width_cm=20,
                height_cm=10, previous_id=result["shipment"]["id"] if result["shipment"] else None)


def issue(client, body):
    response = client.post("/10", json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]["shipment"]


@pytest.mark.parametrize("channel", ["DHL9610", "FEDEX普货"])
def test_shared_shipper_address_uses_invoice_owner_not_creator(shipping, channel):
    client, sessions, _, _ = shipping
    with sessions() as db:
        db.add(ArkUser(id=8, username="AccountOwner", real_name="业务员", password_hash="-",
                       phone="5325550132", email="owner@example.org"))
        invoice = db.get(Invoice, 10)
        invoice.express_channel = channel
        invoice.sales_user_id = 8
        invoice.sales_user_name = "Previous"
        invoice.sales_phone = "11111111"
        invoice.sales_email = "snapshot@example.org"
        db.commit()
    sender = draft(client)["shipper"]
    assert sender["company"] == "Exporter" and sender["city"] == "Qingdao"
    assert sender["name"] == "AccountOwner" and sender["phone"] == "5325550132"
    assert sender["email"] == "owner@example.org"
    with sessions() as db:
        db.get(ArkUser, 8).email = None
        db.commit()
    assert draft(client)["shipper"]["email"] == "snapshot@example.org"


@pytest.mark.parametrize(("channel", "expected"), [
    ("DHL", "123456789"), ("DHL普货", "123456789"), ("DHL报关", "123456789"),
    ("DHL9610", "987654321"),
])
def test_dhl_account_locked_to_invoice_and_saved_in_private_snapshot(shipping, channel, expected):
    client, sessions, calls, _ = shipping
    with sessions() as db:
        db.get(Invoice, 10).express_channel = channel
        db.commit()
    view = client.get("/10").json()["data"]
    assert view["dhl_account_label"].endswith(expected[-4:]) and expected not in str(view)
    body = draft(client)
    for key in ("dhl_account", "dhl_channel", "dhl_account_label"):
        assert client.post("/10", json={**body, key: "987654321"}).status_code == 422
    assert not calls
    item = issue(client, body)
    assert item["dhl_account_label"] == view["dhl_account_label"]
    assert calls[0][1]["dhl_account"] == expected
    with sessions() as db:
        row = db.get(Shipment, item["id"])
        assert expected not in str(row.request_data)
        assert row.request_data["dhl_account_label"] == item["dhl_account_label"]
        assert len(row.request_data["dhl_account_fingerprint"]) == 64
        assert row.request_data["dhl_channel"] == ("DHL普货" if channel == "DHL" else channel)
        row.request_data = {k: v for k, v in row.request_data.items() if not k.startswith("dhl_")}
        db.commit()
    assert client.get("/10").json()["data"]["shipment"]["dhl_account_label"] == ""


@pytest.mark.parametrize(("enabled", "number"), [
    (False, "987654321"), (False, "123456789"), (True, ""), (True, "123456789"), (True, "0987ab123"), (True, "１２３４５６７８９"),
])
def test_invalid_or_unopened_9610_cannot_bill_standard(shipping, monkeypatch, enabled, number):
    client, sessions, calls, _ = shipping
    monkeypatch.setattr(get_settings(), "SHIPPING_DHL_9610_ENABLED", enabled)
    monkeypatch.setattr(get_settings(), "SHIPPING_DHL_9610_ACCOUNT", number)
    view = client.get("/10").json()["data"]
    assert "月结账号" in view["blocking_reason"]
    assert client.post("/10", json=draft(client)).status_code == 409
    with sessions() as db:
        assert not calls and not db.query(Shipment).count() and not db.query(PrintJob).count()
        db.get(Invoice, 10).express_channel = "DHL报关"
        db.commit()
    assert issue(client, draft(client))["dhl_account_label"].endswith("6789")


def test_dhl_disabled_account_preserves_history_and_reprint(shipping, monkeypatch):
    client, sessions, calls, printed = shipping
    item = issue(client, draft(client))
    collect(client, printed)
    monkeypatch.setattr(get_settings(), "SHIPPING_DHL_9610_ENABLED", False)
    view = client.get("/10").json()["data"]
    assert "尚未启用" in view["blocking_reason"]
    assert view["shipment"]["dhl_account_label"] == item["dhl_account_label"]
    assert client.post("/10", json=draft(client)).status_code == 409
    params = dict(shipment_id=item["id"], print_job_id=item["print_job_id"])
    assert client.post("/10/reprint", params=params).status_code == 200
    collect(client, printed)
    assert len(printed) == 2 and len(calls) == 1


def test_dhl_account_fingerprint_is_keyed_and_distinguishes_same_suffix():
    from app.invoice_shipping.dhl_billing import Billing
    account = Billing("DHL9610", "987654321")
    other = Billing("DHL9610", "555554321")
    assert account.label == other.label
    key = token_hex(32)
    assert account.fingerprint(key) != other.fingerprint(key)
    assert account.fingerprint(key) != account.fingerprint(token_hex(32))
    assert account.number not in repr(account)


def test_dhl_revision_and_history_survive_account_changes(shipping, monkeypatch):
    client, sessions, calls, _ = shipping
    first = issue(client, draft(client))
    body = draft(client)
    monkeypatch.setattr(get_settings(), "SHIPPING_DHL_9610_ACCOUNT", "555554321")
    assert client.post("/10", json=body).status_code == 409
    fresh = draft(client)
    assert fresh["revision"] != body["revision"]  # changed number, same visible suffix
    with sessions() as db:
        db.get(Invoice, 10).express_channel = "DHL普货"
        db.commit()
    assert client.post("/10", json=fresh).status_code == 409 and len(calls) == 1
    view = client.get("/10").json()["data"]
    assert view["dhl_account_label"].endswith("6789")
    assert view["shipment"]["dhl_account_label"] == first["dhl_account_label"]
    assert view["shipment"]["dhl_account_label"].endswith("4321")
    assert "987654321" not in str(view)


def test_dhl_prefill_register_print_and_reprint(shipping):
    client, sessions, calls, printed = shipping
    body = draft(client)
    assert body["recipient"]["postal_code"] == "38116" and body["recipient"]["name"] == "Receiver"
    assert body["service"] == "P" and body["shipper"]["city"] == "Qingdao"
    assert body["items"][0]["weight_kg"] == 0.04 and body["items"][0]["unit_price"] == 5
    first = issue(client, body)
    assert first["status"] == "created" and first["print_status"] == "pending"
    assert client.post("/10", json=body).status_code == 409
    assert len(calls) == 1 and calls[0][0] == "DHL"
    with sessions() as db:
        assert db.query(Waybill).one().waybill_no == first["tracking_no"]
        assert db.query(ShipmentTracking).one().dingtalk_user_name == "sales"
    query = dict(shipment_id=first["id"])
    pdf = client.get("/10/label", params=query)
    assert pdf.content.startswith(b"%PDF-") and "no-store" in pdf.headers["cache-control"]
    assert client.get("/10/preview/2", params=query).content.startswith(b"\x89PNG")
    assert client.get("/10/preview/3", params=query).status_code == 404
    assert client.get("/11/label", params=query).status_code == 404
    query["print_job_id"] = first["print_job_id"]
    assert client.post("/10/reprint", params=query).status_code == 409
    collect(client, printed)
    assert len(printed) == 1 and printed[0][:2] == (pdf.content, "DHL office")
    assert client.post("/10/reprint", params=query).status_code == 200
    collect(client, printed)
    assert client.post("/10/reprint", params=query).status_code == 409
    assert len(printed) == 2 and len(calls) == 1
    second = issue(client, draft(client))
    assert second["id"] != first["id"] and len(calls) == 2


def test_fedex_account_change_requires_new_confirmation(shipping, monkeypatch):
    client, sessions, calls, _ = shipping
    with sessions() as db:
        db.get(Invoice, 10).express_channel = "FedEx普货"
        db.commit()
    monkeypatch.setattr(get_settings(), "SHIPPING_FEDEX_ACCOUNT", "123456789")
    body = draft(client)
    monkeypatch.setattr(get_settings(), "SHIPPING_FEDEX_ACCOUNT", "987656789")
    assert client.post("/10", json=body).status_code == 409
    assert not calls
    fresh = draft(client)
    assert fresh["revision"] != body["revision"]
    issue(client, fresh)
    assert len(calls) == 1


def test_fedex_sandbox_isolation(shipping, monkeypatch):
    client, sessions, calls, printed = shipping
    with sessions() as db:
        db.get(Invoice, 10).express_channel = "FedEx普货"
        db.commit()
    monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", True)
    body = draft(client)
    assert body["service"] == "INTERNATIONAL_PRIORITY"
    item = issue(client, body)
    assert calls[0][0] == "FEDEX" and item["print_status"] == "sandbox"
    collect(client, printed, "FEDEX")
    with sessions() as db:
        assert not db.query(PrintJob).count() and not db.query(Waybill).count()
        assert not db.query(ShipmentTracking).count()
    assert not printed
    monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", False)
    assert client.post("/10", json=body).status_code == 409
    assert client.get("/10/label", params=dict(shipment_id=item["id"])).status_code == 404
    issue(client, draft(client))
    collect(client, printed, "FEDEX")
    assert printed[0][1] == "FedEx office"


def test_reject_vs_uncertain(shipping, monkeypatch):
    client, sessions, calls, printed = shipping
    def reject(*args):
        raise carriers.CarrierRejected("declined")

    def timeout(*args):
        raise carriers.CarrierUncertain("unknown")

    monkeypatch.setattr(carriers, "create_shipment", reject)
    assert issue(client, draft(client))["status"] == "failed"
    view = client.get("/10").json()["data"]
    assert "987654321" not in str(view) and not any(k.startswith("dhl_") for k in view["draft"])
    assert "dhl_account_fingerprint" not in str(view)
    monkeypatch.setattr(carriers, "create_shipment", timeout)
    assert issue(client, draft(client))["status"] == "uncertain"
    assert client.post("/10", json=draft(client)).status_code == 409
    with sessions() as db:
        assert db.query(Shipment).count() == 2 and not db.query(PrintJob).count()


def test_tracking_failure_does_not_lose_label(shipping, monkeypatch):
    client, sessions, calls, printed = shipping
    def unavailable(*args):
        raise RuntimeError("not available")
    monkeypatch.setattr(service, "_track", unavailable)
    item = issue(client, draft(client))
    assert item["error"] and item["status"] == "created"
    collect(client, printed)
    assert len(printed) == 1


def test_frozen_customer_and_version(shipping):
    client, sessions, calls, printed = shipping
    body = draft(client)
    with sessions() as db:
        db.get(Invoice, 10).contact_name = "Changed"
        db.commit()
    assert client.post("/10", json=body).status_code == 409 and not calls
    item = issue(client, draft(client))
    with sessions() as db:
        db.get(Invoice, 10).customer_id = "new"
        db.commit()
    collect(client, printed)
    assert not printed and client.get("/10").status_code == 409
    assert client.get("/10/label", params=dict(shipment_id=item["id"])).status_code == 404


def test_current_permissions_and_cancel(shipping):
    client, sessions, calls, printed = shipping
    body = draft(client)
    with sessions() as db:
        db.get(Invoice, 10).status = "cancelled"
        db.commit()
    assert client.post("/10", json=draft(client)).status_code == 409
    with sessions() as db:
        actor = db.get(ArkUser, 7)
        actor.roles.clear()
        db.commit()
    assert client.get("/10").status_code == 403
    assert client.post("/10", json=body).status_code == 403 and not calls


def test_stale_print_and_manual_recovery(shipping, monkeypatch):
    client, sessions, calls, printed = shipping
    item = issue(client, draft(client))
    with sessions() as db:
        db.get(Invoice, 10).contact_phone = "9015552000"
        db.commit()
    collect(client, printed)
    assert not printed
    item = client.get("/10").json()["data"]["shipment"]
    assert item["print_status"] == "failed"
    query = dict(shipment_id=item["id"], print_job_id=item["print_job_id"])
    assert client.post("/10/reprint", params=query).status_code == 200
    collect(client, printed)
    assert len(printed) == len(calls) == 1
    with sessions() as db:
        db.get(Invoice, 10).status = "cancelled"
        db.commit()
    query["print_job_id"] = client.get("/10").json()["data"]["shipment"]["print_job_id"]
    assert client.post("/10/reprint", params=query).status_code == 409


def test_unconfigured_printer_and_ambiguous_spool_failure(shipping):
    client, sessions, calls, printed = shipping
    item = issue(client, draft(client))
    offline = device(printer="", error="未配置打印机")
    post(client, "heartbeat", offline)
    assert post(client, "claim", offline)["job"] is None
    assert client.get("/10").json()["data"]["shipment"]["print_status"] == "pending"
    collect(client, printed, sent=False, message="提交打印时中断，请核对出纸。")
    collect(client, printed)
    assert len(printed) == len(calls) == 1
    failed = client.get("/10").json()["data"]["shipment"]
    assert failed["print_status"] == "failed" and "请核对出纸" in failed["print_error"]
    query = dict(shipment_id=item["id"], print_job_id=item["print_job_id"])
    assert client.post("/10/reprint", params=query).status_code == 200
    collect(client, printed)
    assert len(printed) == 2 and len(calls) == 1


def test_business_date_rollover(shipping, monkeypatch):
    from datetime import datetime, timezone
    from app.core import time as clock
    client, sessions, calls, printed = shipping
    class FixedClock(datetime):
        instant = datetime(2026, 12, 14, 15, 59, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)
    monkeypatch.setattr(clock, "datetime", FixedClock)
    before = draft(client)
    assert before["ship_date"] == "2026-12-14"
    FixedClock.instant = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)
    assert client.post("/10", json=before).status_code == 422
    body = draft(client)
    assert body["ship_date"] == "2026-12-15"
    assert issue(client, body)["created_at"] == "2026-12-15T00:00:00+08:00"


def test_unrelated_invoice_not_visible_even_with_both_actions(shipping):
    from app.auth.models import ArkPermission
    client, sessions, calls, printed = shipping
    body = draft(client)
    with sessions() as db:
        actor = db.get(ArkUser, 7)
        actor.roles = [ArkRole(name="shipping", label="Ship", permissions=[
            ArkPermission(code=code, module=code.split(":")[0], action="write", label=code)
            for code in service.PERMISSIONS])]
        db.commit()
    assert client.get("/10").status_code == 200
    with sessions() as db:
        invoice = db.get(Invoice, 10)
        invoice.sales_user_id = invoice.created_by = 9
        db.commit()
    assert client.get("/10").status_code == 404
    assert client.post("/10", json=body).status_code == 404 and not calls
