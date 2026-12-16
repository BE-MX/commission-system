"""Channel management, credential scope and immutable destinations on the real API."""
from datetime import timedelta
from hashlib import sha256

import pytest
from fastapi import HTTPException

from app.invoice_shipping import print_hub, print_queue
from app.invoice_shipping.models import PrintChannel, PrintDevice, PrintJob
from tests.test_invoice_shipping import device, draft, finish_body, issue, post, shipping  # noqa: F401

SERVER = device("SERVER")
CHANNEL = "PACK_2"
TERMINAL = {**device(), "role": CHANNEL, "printer": "Warehouse 2", "version": "1.1.0"}


def send(client, key, path, body, expected=200):
    result = client.post("/api/print-assistant/" + path, json=body, headers={"Authorization": "Bearer " + key})
    assert result.status_code == expected
    assert key not in result.text
    if expected == 200:
        assert "no-store" in result.headers["cache-control"]
        return result.json()["data"]


def create(client):
    return post(client, "channel", dict(SERVER, code=CHANNEL, name="包装二号机", create=True))["key"]


def pause(client, hold):
    post(client, "pause", dict(SERVER, carrier=CHANNEL, hold=hold))


def route(client, code, expected=200):
    post(client, "route", dict(SERVER, carrier="DHL", channel=code), expected=expected)


def test_management_auth_discovery_and_rotation(shipping):
    client, sessions, _, _ = shipping
    assert client.post("/api/print-assistant/channels", json={}).status_code == 401
    for code in ("SERVER", "a", "1BAD", "TOO_LONG_CODE", "BAD/KEY"):
        post(client, "channel", dict(SERVER, code=code, name="x", create=True), expected=422)
    key = create(client)
    for body in (dict(SERVER, code=CHANNEL, name=key, create=True), dict(SERVER, unexpected=key)):
        response = client.post("/api/print-assistant/channel", json=body,
                               headers={"Authorization": "Bearer " + key})
        assert response.status_code == 422 and key not in response.text
        assert "no-store" in response.headers["cache-control"]
    with sessions() as db:
        assert db.get(PrintChannel, CHANNEL).key_hash == sha256(key.encode()).hexdigest()
    for code in ("DHL", "FEDEX", CHANNEL):
        post(client, "channel", dict(SERVER, code=code, name="x", create=True), expected=409)
    assert send(client, key, "channels", {}) == {"channels": [
        {"code": CHANNEL, "name": "包装二号机", "builtin": False, "paused": True}]}
    assert len(post(client, "channels", {}, identity="SERVER")["channels"]) == 3
    for op, values in (("channel", dict(code=CHANNEL, name="x", create=False)), ("rotate", dict(code=CHANNEL)),
                       ("route", dict(carrier="DHL", channel=CHANNEL)), ("pause", dict(carrier=CHANNEL, hold=False))):
        send(client, key, op, {**TERMINAL, **values}, 403)
    send(client, key, "status", device(), 403)
    send(client, key, "heartbeat", dict(TERMINAL, error="diagnostic " + key), 422)
    post(client, "channel", dict(SERVER, code=CHANNEL, name="new\nname", create=False), expected=422)
    assert post(client, "channel", dict(SERVER, code=CHANNEL, name="仓库二号", create=False)) == {}
    assert send(client, key, "channels", {})["channels"][0]["name"] == "仓库二号"
    route(client, CHANNEL, 409)
    post(client, "rotate", dict(SERVER, code="DHL"), expected=409)
    send(client, key, "heartbeat", TERMINAL)
    old = print_hub.Device(**TERMINAL)
    with sessions() as db:
        print_hub.authorize(old, print_hub.authenticate(db, "Bearer " + key))
    replacement = post(client, "rotate", dict(SERVER, code=CHANNEL))["key"]
    assert replacement != key
    send(client, key, "channels", {}, 401)
    send(client, key, "claim", TERMINAL, 401)
    with sessions() as db:
        with pytest.raises(HTTPException) as exc:
            print_hub.heartbeat(db, old)
        assert exc.value.status_code == 401
        assert db.get(PrintDevice, (CHANNEL, old.device_id)) is None
        assert db.get(PrintChannel, CHANNEL).device_id is None
    status = send(client, replacement, "status", TERMINAL)
    assert not status["devices"] and not status["routes"]
    assert replacement not in str(post(client, "status", SERVER))
    pause(client, False)
    post(client, "rotate", dict(SERVER, code=CHANNEL), expected=409)


def test_route_changes_preserve_pending_and_inflight_jobs_and_scope_reprints(shipping):
    client, sessions, calls, _ = shipping
    key = create(client)
    pause(client, False)
    legacy = issue(client, draft(client))
    with sessions.begin() as db:
        db.get(PrintJob, legacy["print_job_id"]).channel_code = None
    original = issue(client, draft(client))
    post(client, "heartbeat", device())
    send(client, key, "heartbeat", TERMINAL)
    route(client, CHANNEL)
    assert client.get("/10").json()["data"]["printer"] == TERMINAL["printer"]
    current = issue(client, draft(client))
    post(client, "pause", dict(SERVER, carrier="DHL", hold=True))
    detail = client.get("/10").json()["data"]
    assert detail["printer"] == TERMINAL["printer"]
    assert [(row["print_channel"], row["printer"]) for row in detail["shipments"]] == [
        (CHANNEL, TERMINAL["printer"]), ("DHL", ""), ("DHL", "")]
    post(client, "pause", dict(SERVER, carrier="DHL", hold=False))
    data = send(client, key, "status", TERMINAL)
    assert data["routes"] == {"DHL": CHANNEL} and data["paused"] == {CHANNEL: False}
    assert [d["role"] for d in data["devices"]] == [CHANNEL]
    assert [(j["id"], j["channel"], j["carrier"]) for j in data["jobs"]] == [
        (current["print_job_id"], CHANNEL, "DHL")]
    assert [j["id"] for j in post(client, "status", device())["jobs"]] == [
        legacy["print_job_id"], original["print_job_id"]]
    first = post(client, "claim", device())["job"]
    assert first["id"] == legacy["print_job_id"]
    job = send(client, key, "claim", TERMINAL)["job"]
    assert job["id"] == current["print_job_id"]
    route(client, "DHL")
    pause(client, True)
    post(client, "rotate", dict(SERVER, code=CHANNEL), expected=409)
    post(client, "finish", finish_body({**TERMINAL, "role": "DHL"}, job), expected=409)
    send(client, key, "finish", finish_body(TERMINAL, job))
    post(client, "finish", finish_body(device(), first))
    second = post(client, "claim", device())["job"]
    assert second["id"] == original["print_job_id"]
    post(client, "finish", finish_body(device(), second))
    query = dict(print_job_id=job["id"], shipment_id=current["id"])
    assert client.post("/10/reprint", params=query).status_code == 200
    assert post(client, "claim", device())["job"]["pdf"] == job["pdf"] and len(calls) == 3
    assert post(client, "status", SERVER)["routes"] == {"DHL": "DHL", "FEDEX": "FEDEX"}


def test_expiry_and_standby_follow_the_destination(shipping):
    client, sessions, _, _ = shipping
    key = create(client)
    pause(client, False)
    route(client, CHANNEL)
    issue(client, draft(client))
    next_job = issue(client, draft(client))
    standby = dict(TERMINAL, device_id="d" * 32, printer="Spare")
    for terminal in (TERMINAL, standby):
        send(client, key, "heartbeat", terminal)
    assert send(client, key, "claim", standby)["job"] is None
    job = send(client, key, "claim", TERMINAL)["job"]
    send(client, key, "heartbeat", dict(TERMINAL, paused=True))
    send(client, key, "heartbeat", standby)
    assert send(client, key, "claim", standby)["job"] is None
    with sessions.begin() as db:
        db.get(PrintJob, job["id"]).updated_at -= timedelta(minutes=11)
    post(client, "heartbeat", device())
    assert send(client, key, "status", standby)["jobs"][0]["status"] == "printing"
    send(client, key, "heartbeat", standby)
    assert send(client, key, "claim", standby)["job"]["id"] == next_job["print_job_id"]
    assert send(client, key, "status", standby)["jobs"][-1]["error"] == print_queue.UNCONFIRMED
