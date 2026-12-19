"""Exercise the real machine API and queue against isolated SQLite databases."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_hex
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import time as clock
from app.core.config import get_settings
from app.invoice.models import Invoice
from app.invoice_shipping import print_hub, print_queue
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob, Shipment
from tests.test_invoice_shipping import device, draft, finish_body, issue, post, shipping  # noqa: F401


def test_machine_credentials_and_channel_isolation(shipping, monkeypatch):
    client, sessions, _, _ = shipping
    dhl, fedex, server = device(), device("FEDEX"), device("SERVER")
    url = "/api/print-assistant/status"
    assert client.post(url, json=server).status_code == 401
    assert client.post("http://testserver" + url, json=server).status_code == 403
    post(client, "status", server, identity="DHL", expected=403)
    post(client, "claim", dhl, identity="FEDEX", expected=403)
    post(client, "claim", server, expected=403)
    post(client, "pause", dict(dhl, carrier="DHL", hold=True), expected=403)
    post(client, "heartbeat", dict(dhl, carrier="FEDEX"), expected=422)
    post(client, "heartbeat", dict(dhl, error=get_settings().PRINT_DHL_KEY), expected=422)
    assert post(client, "status", server)["devices"] == []

    item = issue(client, draft(client))
    for body in (server, fedex, dhl):
        post(client, "heartbeat", body)
    assert post(client, "claim", fedex)["job"] is None
    restricted = post(client, "status", fedex)
    assert restricted["paused"] == {"FEDEX": False} and not restricted["jobs"]
    assert [x["role"] for x in restricted["devices"]] == ["FEDEX"]
    all_data = post(client, "status", server)
    assert all_data["paused"] == {"DHL": False, "FEDEX": False}
    assert len(all_data["devices"]) == 3 and all(d["online"] for d in all_data["devices"])
    assert all_data["jobs"][0]["tracking_no"] == item["tracking_no"]
    assert set(all_data["jobs"][0]) == {"id", "carrier", "channel", "tracking_no", "printer", "status",
                                       "error", "created_at", "updated_at", "device_name"}
    settings = get_settings()
    assert settings.PRINT_DHL_KEY not in repr(settings)
    for bad_key in ("", token_hex(8), token_hex(129), settings.PRINT_SERVER_KEY):
        monkeypatch.setattr(settings, "PRINT_DHL_KEY", bad_key)
        post(client, "status", server, expected=503)


def test_receipt_is_bound_to_delivery_and_terminal_result_is_immutable(shipping):
    client, sessions, _, _ = shipping
    body = device()
    issue(client, draft(client))
    assert post(client, "claim", body)["job"] is None
    post(client, "heartbeat", body)
    assert post(client, "claim", dict(body, printer="Other"))["job"] is None
    job = post(client, "claim", body)["job"]
    assert set(job) == {"id", "receipt", "pdf"}
    with sessions() as db:
        saved = db.get(PrintJob, job["id"])
        assert saved.receipt_hash == sha256(job["receipt"].encode()).hexdigest()
        assert saved.device_id == body["device_id"] and saved.status == "printing"
    status = post(client, "status", device("SERVER"))
    assert job["receipt"] not in str(status) and job["pdf"] not in str(status)
    assert post(client, "claim", body)["job"] is None
    ack = finish_body(body, job)
    for patch in ({"device_id": "f" * 32}, {"device_name": "Other"}, {"printer": "Other"},
                  {"id": job["id"] + 1}, {"receipt": token_hex(32)}, {"role": "FEDEX"}):
        post(client, "finish", {**ack, **patch}, expected=409)
    assert post(client, "finish", ack) == {}
    assert post(client, "finish", ack) == {}
    post(client, "finish", dict(ack, sent=False), expected=409)
    assert post(client, "status", body)["jobs"][0]["status"] == "sent"


def test_central_and_local_pause_takeover_and_offline_devices(shipping):
    client, sessions, _, _ = shipping
    issue(client, draft(client))
    primary = device()
    spare = device(device_id="e" * 32, device_name="SPARE", printer="Backup")
    pause = dict(device("SERVER"), carrier="DHL", hold=True)
    post(client, "pause", pause)
    for body in (primary, spare):
        post(client, "heartbeat", body)
        assert post(client, "claim", body)["job"] is None
    assert post(client, "status", primary)["paused"] == {"DHL": True}
    post(client, "pause", dict(pause, hold=False))
    assert post(client, "claim", spare)["job"] is None
    post(client, "heartbeat", dict(primary, paused=True))
    assert post(client, "claim", primary)["job"] is None
    post(client, "heartbeat", spare)
    post(client, "heartbeat", primary)
    assert post(client, "claim", primary)["job"] is None
    assert client.get("/10").json()["data"]["printer"] == "Backup"
    with sessions() as db:
        db.get(PrintDevice, ("DHL", spare["device_id"])).last_seen -= timedelta(seconds=91)
        db.commit()
    assert not all(d["online"] for d in post(client, "status", spare)["devices"])
    assert post(client, "claim", spare)["job"] is None
    post(client, "heartbeat", primary)
    first = post(client, "claim", primary)["job"]
    second = issue(client, draft(client))
    post(client, "heartbeat", dict(primary, paused=True))
    post(client, "heartbeat", spare)
    assert post(client, "claim", spare)["job"] is None
    post(client, "finish", finish_body(primary, first))
    assert post(client, "claim", spare)["job"]["id"] == second["print_job_id"]


@pytest.mark.parametrize("cleanup", ["heartbeat", "scheduler", "late_ack"])
def test_lost_response_cannot_redeliver_and_reprint_requires_new_consent(shipping, cleanup):
    client, sessions, calls, _ = shipping
    body = device()
    item = issue(client, draft(client))
    post(client, "heartbeat", body)
    job = post(client, "claim", body)["job"]
    query = dict(print_job_id=job["id"], shipment_id=item["id"])
    assert client.post("/10/reprint", params=query).status_code == 409
    with sessions() as db:
        db.get(PrintJob, job["id"]).updated_at -= timedelta(minutes=10)
        db.commit()
    if cleanup == "heartbeat":
        post(client, "heartbeat", device("SERVER"))
    elif cleanup == "scheduler":
        print_queue.expire_unconfirmed()
    else:
        post(client, "finish", finish_body(body, job), expected=409)
    assert post(client, "claim", body)["job"] is None
    failed = post(client, "status", body)["jobs"][0]
    assert failed["status"] == "failed" and "检查出纸" in failed["error"]
    assert client.post("/10/reprint", params=query).status_code == 200
    replacement = post(client, "claim", body)["job"]
    assert replacement["id"] != job["id"] and replacement["receipt"] != job["receipt"]
    assert replacement["pdf"] == job["pdf"] and len(calls) == 1
    post(client, "finish", finish_body(body, job), expected=409)
    post(client, "finish", finish_body(body, replacement))


def test_only_manager_can_cancel_pending_and_no_shipment_is_cancelled(shipping):
    client, sessions, calls, _ = shipping
    item = issue(client, draft(client))
    body, server = device(), device("SERVER")
    post(client, "heartbeat", body)
    request = dict(server, id=item["print_job_id"])
    post(client, "cancel", dict(body, id=request["id"]), expected=403)
    post(client, "cancel", request)
    post(client, "cancel", request, expected=409)
    assert post(client, "claim", body)["job"] is None
    with sessions() as db:
        job = db.get(PrintJob, request["id"])
        assert job.status == "cancelled" and job.device_id == server["device_id"]
        assert job.device_name == server["device_name"] and job.updated_at >= job.created_at
        assert db.get(Shipment, item["id"]).status == "created"
    query = dict(print_job_id=request["id"], shipment_id=item["id"])
    assert client.post("/10/reprint", params=query).status_code == 200
    replacement = post(client, "claim", body)["job"]
    request["id"] = replacement["id"]
    post(client, "cancel", request, expected=409)
    post(client, "finish", finish_body(body, replacement))
    post(client, "cancel", request, expected=409)
    assert len(calls) == 1


def test_production_job_not_servable_in_sandbox(shipping, monkeypatch):
    client, sessions, _, _ = shipping
    item = issue(client, draft(client))
    body = device()
    monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", True)
    post(client, "heartbeat", body)
    assert post(client, "status", body)["jobs"] == []
    assert post(client, "claim", body)["job"] is None
    post(client, "cancel", dict(device("SERVER"), id=item["print_job_id"]), expected=409)
    with sessions() as db:
        assert db.get(PrintJob, item["print_job_id"]).status == "pending"


def test_recheck_edits_after_manual_reprint_and_cancellation_before_pickup(shipping):
    client, sessions, _, _ = shipping
    item = issue(client, draft(client))
    body = device()
    post(client, "heartbeat", body)
    for field, value in (("contact_phone", "9015550111"), ("delivery_address", "New"), ("status", "cancel_pending")):
        with sessions() as db:
            setattr(db.get(Invoice, 10), field, value)
            db.commit()
        assert post(client, "claim", body)["job"] is None
        latest = client.get("/10").json()["data"]["shipment"]
        assert latest["print_status"] == "failed"
        query = dict(print_job_id=latest["print_job_id"], shipment_id=item["id"])
        assert client.post("/10/reprint", params=query).status_code == (409 if field == "status" else 200)


def test_heartbeat_and_pause_beijing_midnight(shipping, monkeypatch):
    client, sessions, _, _ = shipping
    class UTCServer(datetime):
        instant = datetime(2026, 12, 14, 15, 59, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz or timezone.utc)
    monkeypatch.setattr(clock, "datetime", UTCServer)
    body = device()
    post(client, "heartbeat", body)
    assert post(client, "status", body)["devices"][0]["last_seen"] == "2026-12-14T23:59:00+08:00"
    UTCServer.instant += timedelta(minutes=1)
    post(client, "heartbeat", body)
    post(client, "pause", dict(device("SERVER"), carrier="DHL", hold=True))
    assert post(client, "status", body)["devices"][0]["last_seen"] == "2026-12-15T00:00:00+08:00"
    with sessions() as db:
        assert db.get(PrintChannel, "DHL").changed_at == datetime(2026, 12, 15)


@pytest.mark.parametrize("race", ["claim", "cancel"])
def test_concurrent_claim_or_cancellation_is_exclusive(shipping, engine, tmp_path, monkeypatch, race):
    client, _, _, _ = shipping
    body = device()
    item = issue(client, draft(client))
    post(client, "heartbeat", body)
    # Shared in-memory test fixtures use a single connection. Copy populated
    # tables to a private file so both pollers have independent transactions.
    target = create_engine(f"sqlite:///{tmp_path / 'claim.sqlite'}")
    with engine.connect() as src, target.connect() as dest:
        src.connection.driver_connection.backup(dest.connection.driver_connection)
    gate = Barrier(2, timeout=10)
    original = print_queue._next

    def synchronized(db, carrier):
        candidate = original(db, carrier)
        gate.wait()
        return candidate

    def poll():
        with Session(target) as db:
            return print_queue.claim(db, print_hub.Device(**body))

    def cancel():
        with Session(target) as db:
            request = print_hub.JobRequest(**device("SERVER"), id=item["print_job_id"])
            gate.wait()
            try:
                print_queue.cancel(db, request)
                return "cancelled"
            except HTTPException as exc:
                assert exc.status_code == 409
                return None

    monkeypatch.setattr(print_queue, "_next", synchronized)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(poll), pool.submit(cancel if race == "cancel" else poll)]
            results = [f.result(timeout=15) for f in futures]
        assert sum(result is not None for result in results) == 1
        with Session(target) as db:
            expected = "cancelled" if "cancelled" in results else "printing"
            assert db.query(PrintJob).one().status == expected
    finally:
        target.dispose()
