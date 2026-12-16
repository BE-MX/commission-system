"""Office API, standalone relay and real SQL transactions, with no external I/O."""
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from threading import Barrier

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.invoice_shipping import center_pdf, print_center, print_hub, print_queue
from app.invoice_shipping.models import PrintChannel, PrintJob, Shipment
from tests.test_invoice_shipping import device, draft, finish_body, issue, post, shipping  # noqa: F401
from tests.test_invoice_shipping_channels import send
from tests.test_print_center_pdf import _LABEL, _pdf

SERVER = device("SERVER")
QR = dict(device(), role="QR1", version="1.2.0", printer="TSC TDP-245 Plus")
REF = {"reference": "1" * 32}


def create(client, code="QR1"):
    pair = post(client, "channel", dict(SERVER, code=code, name="测试站", create=True, test_source=True))
    assert pair["key"] != pair["submit_key"]
    return pair["key"], pair["submit_key"]


def enable(client):
    printer, source = create(client)
    post(client, "pause", dict(SERVER, carrier="QR1", hold=False))
    send(client, printer, "heartbeat", QR)
    assert send(client, source, "source", {}) == {"channel": "QR1", "paused": False, "ready": True}
    return printer, source


def document():
    return dict(REF, pdf=b64encode(_pdf(_LABEL)).decode())


def test_disjoint_keys_and_legacy_clients(shipping):
    c, sessions, _, _ = shipping
    printer, source = create(c)
    with sessions() as db:
        channel = db.get(PrintChannel, "QR1")
        assert channel.submit_key_hash == sha256(source.encode()).hexdigest()
        assert channel.key_hash == sha256(printer.encode()).hexdigest()
    assert send(c, source, "source", {}) == dict(paused=True, ready=False, channel="QR1")
    assert send(c, printer, "channels", {})["channels"][0]["test_source"]
    for key in (printer, get_settings().PRINT_SERVER_KEY, get_settings().PRINT_DHL_KEY):
        send(c, key, "source", {}, 401)
        send(c, key, "submit", document(), 401)
    for path, body in (("channels", {}), ("claim", QR), ("heartbeat", QR), ("status", SERVER)):
        send(c, source, path, body, 401)
    send(c, printer, "rotate-source", dict(QR, code="QR1"), 403)
    send(c, source, "submit", dict(document(), channel="DHL"), 422)
    send(c, source, "submit", dict(REF, pdf=source), 422)
    send(c, source, "submit", document(), 409)
    post(c, "channel", dict(SERVER, code="DHL", name="rename", test_source=True, create=False), expected=409)
    post(c, "rotate-source", dict(SERVER, code="DHL"), expected=409)
    newer = post(c, "rotate-source", dict(SERVER, code="QR1"))["submit_key"]
    send(c, source, "source", {}, 401)
    send(c, printer, "heartbeat", dict(QR, version="1.1.1"))
    post(c, "pause", dict(SERVER, carrier="QR1", hold=False))
    assert not send(c, newer, "source", {})["ready"]
    send(c, printer, "heartbeat", QR)
    assert send(c, newer, "source", {})["ready"]
    for carrier in ("DHL", "FEDEX"):
        post(c, "route", dict(SERVER, carrier=carrier, channel="QR1"), expected=409)
    post(c, "rotate-source", dict(SERVER, code="QR1"), expected=409)


@pytest.mark.parametrize("sandbox", [True, False])
def test_center_round_trip_and_isolation(shipping, monkeypatch, sandbox):
    c, sessions, calls, _ = shipping
    formal = issue(c, draft(c))
    post(c, "heartbeat", device())
    monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", sandbox)
    printer, source = enable(c)
    _, other = create(c, "QR2")
    data = document()
    pending = send(c, source, "submit", data)
    assert pending["id"] != formal["print_job_id"] and pending["status"] == "pending"
    assert send(c, source, "submit", data) == pending
    assert not send(c, source, "source", {})["ready"]
    send(c, source, "submit", dict(data, reference="2" * 32), 409)
    send(c, source, "submit", dict(REF, pdf=b64encode(b"%PDF-altered").decode()), 409)
    send(c, other, "result", REF, 404)
    send(c, source, "result", dict(REF, sha256="0"*64), 409)
    assert send(c, source, "result", dict(REF, sha256=sha256(b64decode(data["pdf"])).hexdigest())) == pending
    jobs = post(c, "status", SERVER)["jobs"]
    assert len(jobs) == (1 if sandbox else 2)
    assert [j["carrier"] for j in send(c, printer, "status", QR)["jobs"]] == ["TEST"]
    assert not any(j["id"] == pending["id"] for j in post(c, "status", device())["jobs"])
    assert send(c, printer, "claim", dict(QR, version="1.1.1"))["job"] is None
    assert send(c, printer, "claim", dict(QR, printer="Another"))["job"] is None
    job = send(c, printer, "claim", QR)["job"]
    assert job["id"] == pending["id"] and job["test_source"]
    assert b64decode(job["pdf"]).startswith(b"%PDF-") and job["pdf"] != data["pdf"]
    assert send(c, printer, "claim", QR)["job"] is None
    post(c, "cancel", dict(SERVER, id=job["id"]), expected=409)
    send(c, printer, "finish", finish_body(dict(QR, device_id="f"*32), job), 409)
    send(c, printer, "finish", finish_body(QR, job))
    send(c, printer, "finish", finish_body(QR, job))
    send(c, printer, "finish", finish_body(QR, job, sent=False), 409)
    assert send(c, source, "submit", data) == dict(pending, status="sent")
    assert send(c, source, "result", REF) == dict(pending, status="sent")
    with sessions() as db:
        row = db.get(PrintJob, pending["id"])
        assert row.shipment_id is None and row.test_pdf is None and row.created_by is None
        assert db.get(PrintJob, formal["print_job_id"]).status == "pending"
        assert db.query(Shipment).count() == len(calls) == 1


@pytest.mark.parametrize("mode", ["queued", "printing", "cancelled"])
def test_test_job_expiry_and_cancel_in_sandbox(shipping, monkeypatch, mode):
    c, sessions, _, _ = shipping
    monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", True)
    printer, source = enable(c)
    job = send(c, source, "submit", document())
    if mode == "printing":
        ticket = send(c, printer, "claim", QR)["job"]
    post(c, "pause", dict(SERVER, carrier="QR1", hold=True))
    post(c, "rotate-source", dict(SERVER, code="QR1"), expected=409)
    if mode == "cancelled":
        post(c, "cancel", dict(SERVER, id=job["id"]))
    else:
        with sessions.begin() as db:
            db.get(PrintJob, job["id"]).updated_at -= timedelta(minutes=7 if mode == "printing" else 2)
        print_queue.expire_center_labels()
    if mode == "printing":
        send(c, printer, "finish", finish_body(QR, ticket), 409)
    with sessions() as db:
        row = db.get(PrintJob, job["id"])
        assert row.test_pdf is None and row.receipt_hash is None
        assert row.status == ("cancelled" if mode == "cancelled" else "failed")
    assert send(c, printer, "claim", QR)["job"] is None
    post(c, "rotate-source", dict(SERVER, code="QR1"))


def test_busy_renderer_rejects_without_creating_a_job(shipping, monkeypatch):
    c, sessions, _, _ = shipping
    _, source = enable(c)
    monkeypatch.setattr(print_center, "_render_count", 2)
    send(c, source, "submit", document(), 429)
    assert send(c, source, "source", {})["ready"]
    with sessions() as db:
        assert db.query(PrintJob).count() == 0


def test_revoke_while_rendering_and_no_open_transaction(shipping, monkeypatch):
    c, sessions, _, _ = shipping
    _, source = enable(c)
    with sessions() as session:
        identity = print_center.authenticate(session, "Bearer " + source)

        def rotate(pdf):
            assert not session.in_transaction()
            post(c, "pause", dict(SERVER, carrier="QR1", hold=True))
            post(c, "rotate-source", dict(SERVER, code="QR1"))
            return pdf

        monkeypatch.setattr(center_pdf, "prepare", rotate)
        with pytest.raises(HTTPException) as exc:
            print_center.submit(session, identity, print_center.Submission(**document()))
        assert exc.value.status_code == 401 and not session.scalar(select(PrintJob.id))


def test_stale_route_does_not_lose_accepted_shipment_or_expose_it_to_test_channel(shipping):
    c, sessions, _, _ = shipping
    printer, _ = enable(c)
    with sessions.begin() as db:
        db.get(PrintChannel, "DHL").route_to = "QR1"
    accepted = issue(c, draft(c))
    with sessions() as db:
        job = db.get(PrintJob, accepted["print_job_id"])
        assert job.status == "failed" and "测试渠道" in job.error and job.channel_code == "DHL"
        assert db.get(Shipment, job.shipment_id).status == "created"
    assert send(c, printer, "status", QR)["jobs"] == []
    assert send(c, printer, "claim", QR)["job"] is None


def test_concurrent_source_and_device_requests(shipping, engine, monkeypatch, tmp_path):
    c, _, _, _ = shipping
    printer, source = enable(c)
    target = create_engine(f"sqlite:///{tmp_path / 'office.sqlite'}")
    with engine.connect() as src, target.connect() as dest:
        src.connection.driver_connection.backup(dest.connection.driver_connection)
    gate = Barrier(2, timeout=10)

    def render(pdf):
        gate.wait()
        return pdf

    monkeypatch.setattr(center_pdf, "prepare", render)
    payload = print_center.Submission(**document())

    def submit(_):
        with Session(target) as db:
            identity = print_center.authenticate(db, "Bearer " + source)
            return print_center.submit(db, identity, payload)

    def claim(_):
        with Session(target) as db:
            body = print_hub.Device(**QR)
            print_hub.authorize(body, print_hub.authenticate(db, "Bearer " + printer))
            gate.wait()
            return print_queue.claim(db, body)

    try:
        with ThreadPoolExecutor(2) as pool:
            left, right = pool.map(submit, range(2))
            assert left == right
            assert sum(bool(t) for t in pool.map(claim, range(2))) == 1
        with Session(target) as db:
            assert db.query(PrintJob).count() == 1
    finally:
        target.dispose()


def test_mac_relay_lost_response_queries_instead_of_resubmitting(shipping, tmp_path):
    spec = spec_from_file_location("mac_relay", Path(__file__).parents[2] / "services/ark-print-relay/relay.py")
    relay = module_from_spec(spec)
    spec.loader.exec_module(relay)
    c, _, _, _ = shipping
    printer, source = enable(c)
    calls, finishes = [], []

    class Target:
        origin = "https://office.invalid"

        def post(self, action, args):
            calls.append(action)
            result = send(c, source, action, args)
            if action == "submit":
                raise relay.Problem("Simulated response loss")
            return result

    class Mac:
        origin = "https://mac.invalid"

        def verify_station(self):
            return None

        def post(self, action, args):
            if action == "channels":
                return {"channels": [{"code": "QR1", "paused": False, "builtin": False}]}
            if action == "claim":
                return {"job": {"id": 13, "receipt": "a" * 64, "pdf": document()["pdf"]}}
            if action == "finish":
                finishes.append(args)
            return {}

    def restart():
        return relay.Relay(Mac(), Target(), tmp_path / "pending.json", "mac-test", "QR1", "QR1")

    with pytest.raises(relay.Problem, match="response loss"):
        restart().tick()
    assert restart().tick() == "pending"
    ticket = send(c, printer, "claim", QR)["job"]
    assert restart().tick() == "printing" and not finishes
    send(c, printer, "finish", finish_body(QR, ticket))
    assert restart().tick() == "sent" and calls.count("submit") == 1
    assert len(finishes) == 1 and finishes[0]["sent"] and finishes[0]["id"] == 13
    assert not (tmp_path / "pending.json").exists()
