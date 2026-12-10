"""Warehouse print agent: claim, report, expiry, uncertain lease, requeue, printer status, machine auth."""

from datetime import datetime, timedelta
import hashlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.core import time as business_time
from app.core.database import get_db
from app.inventory.models import Warehouse
from app.qr_inventory import agent_auth, print_agent_service as agent
from app.qr_inventory.agent_router import router as agent_router
from app.qr_inventory.models import StockLabelPrintAgent, StockLabelPrintJob
from app.qr_inventory.print_service import create_print_job, print_job_dict
from app.qr_inventory.schemas import PrintAgentClaim, PrintAgentResult

BEIJING = ZoneInfo("Asia/Shanghai")


@pytest.fixture
def clock(monkeypatch):
    """Server runs in New York; business time must still follow Beijing."""
    state = {"now": datetime(2026, 12, 10, 23, 50, tzinfo=BEIJING)}

    class ServerDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return state["now"].astimezone(tz or ZoneInfo("America/New_York"))

    monkeypatch.setattr(business_time, "datetime", ServerDateTime)

    def advance(**delta):
        state["now"] = state["now"] + timedelta(**delta)

    return advance


@pytest.fixture
def warehouse(db):
    row = Warehouse(code="PRINT", name="打印测试仓")
    db.add(row)
    db.flush()
    return row


def _job(db, warehouse, code="U-TEST0001-1"):
    return create_print_job(
        db,
        warehouse_id=warehouse.id,
        reason="inbound",
        items=[{"code": code, "title": "Genius Weft 20g", "subtitle": "#62"}],
        printer_name=None,
        protocol="TSPL",
        actor_id=None,
    )


def _claim(warehouse, key="WH-DOOR", ready=True, status="Normal"):
    return PrintAgentClaim(
        agent_key=key, warehouse_id=warehouse.id, printer_name="Deli DL-888B",
        printer_ready=ready, printer_status=status, agent_version="1.0.0",
    )


def test_claim_hands_out_oldest_job_once_with_payload(db, warehouse, clock):
    first = _job(db, warehouse, "U-FIRST001-1")
    clock(seconds=5)
    _job(db, warehouse, "U-SECOND01-1")

    got = agent.claim_next_job(db, _claim(warehouse))["job"]
    assert got["id"] == first.id and got["attempt"] == 1
    assert "U-FIRST001-1" in got["payload_text"] and got["protocol"] == "TSPL"
    db.refresh(first)
    assert first.status == "printing" and first.claimed_by == "WH-DOOR"
    assert print_job_dict(first)["status"] == "printing"

    second = agent.claim_next_job(db, _claim(warehouse, key="WH-BACK"))["job"]
    assert second["id"] != first.id
    assert agent.claim_next_job(db, _claim(warehouse))["job"] is None


def test_printer_not_ready_records_heartbeat_but_prints_nothing(db, warehouse, clock):
    job = _job(db, warehouse)
    assert agent.claim_next_job(db, _claim(warehouse, ready=False, status="Offline"))["job"] is None
    db.refresh(job)
    assert job.status == "generated"
    status = agent.printer_status(db, warehouse.id)
    assert status["state"] == "printer_offline" and status["ready"] is False
    assert status["agents"][0]["printer_status"] == "Offline"

    agent.claim_next_job(db, _claim(warehouse, ready=True))
    assert agent.printer_status(db, warehouse.id)["state"] == "ready"
    clock(seconds=agent.ONLINE_SECONDS + 1)
    assert agent.printer_status(db, warehouse.id)["state"] == "agent_offline"


def test_status_without_any_agent_says_not_installed(db, warehouse):
    assert agent.printer_status(db, warehouse.id) == {"state": "not_installed", "ready": False, "agents": []}


def test_heartbeat_does_not_rewrite_row_every_poll(db, warehouse, clock):
    agent.claim_next_job(db, _claim(warehouse))
    row = db.query(StockLabelPrintAgent).one()
    first_seen = row.last_seen_at
    clock(seconds=3)
    agent.claim_next_job(db, _claim(warehouse))
    assert row.last_seen_at == first_seen
    clock(seconds=agent.HEARTBEAT_WRITE_SECONDS)
    agent.claim_next_job(db, _claim(warehouse))
    assert row.last_seen_at > first_seen


def test_stale_queue_is_never_auto_printed_across_beijing_midnight(db, warehouse, clock):
    job = _job(db, warehouse)  # queued 23:50 Beijing
    clock(minutes=20)  # 00:10 next Beijing day, still fresh
    assert agent.get_job_status(db, job.id)["status"] == "queued"
    clock(minutes=agent.QUEUE_EXPIRE_MINUTES - 19)  # 00:21, 31 minutes old
    assert agent.get_job_status(db, job.id)["status"] == "expired"
    assert agent.claim_next_job(db, _claim(warehouse))["job"] is None

    requeued = agent.requeue_job(db, job.id)
    assert requeued["status"] == "queued"
    assert requeued["queued_at"] == datetime(2026, 12, 11, 0, 21)
    assert agent.claim_next_job(db, _claim(warehouse))["job"]["id"] == job.id


def test_report_only_accepted_from_claiming_agent_and_attempt(db, warehouse, clock):
    job = _job(db, warehouse)
    got = agent.claim_next_job(db, _claim(warehouse))["job"]

    with pytest.raises(ValueError):
        agent.report_job_result(db, job.id, PrintAgentResult(agent_key="OTHER", attempt=1, ok=True))
    with pytest.raises(ValueError):
        agent.report_job_result(db, job.id, PrintAgentResult(agent_key="WH-DOOR", attempt=2, ok=True))

    done = agent.report_job_result(db, job.id, PrintAgentResult(agent_key="WH-DOOR", attempt=got["attempt"], ok=False, error="缺纸"))
    assert done["status"] == "failed" and done["last_error"] == "缺纸" and done["retryable"]
    with pytest.raises(ValueError):
        agent.report_job_result(db, job.id, PrintAgentResult(agent_key="WH-DOOR", attempt=1, ok=True))
    with pytest.raises(LookupError):
        agent.report_job_result(db, 999999, PrintAgentResult(agent_key="WH-DOOR", attempt=1, ok=True))


def test_silent_claim_becomes_uncertain_and_is_not_reclaimed(db, warehouse, clock):
    job = _job(db, warehouse)
    agent.claim_next_job(db, _claim(warehouse))
    with pytest.raises(ValueError):
        agent.requeue_job(db, job.id)  # still within lease: nothing to retry

    clock(seconds=agent.LEASE_SECONDS + 1)
    assert agent.get_job_status(db, job.id)["status"] == "uncertain"
    assert agent.claim_next_job(db, _claim(warehouse))["job"] is None

    agent.requeue_job(db, job.id)
    again = agent.claim_next_job(db, _claim(warehouse))["job"]
    assert again["id"] == job.id and again["attempt"] == 2
    # The late report from attempt 1 must not overwrite attempt 2.
    with pytest.raises(ValueError):
        agent.report_job_result(db, job.id, PrintAgentResult(agent_key="WH-DOOR", attempt=1, ok=True))
    ok = agent.report_job_result(db, job.id, PrintAgentResult(agent_key="WH-DOOR", attempt=2, ok=True))
    assert ok["status"] == "printed" and ok["finished_at"] == datetime(2026, 12, 10, 23, 51, 31)


def test_queued_job_cannot_be_requeued(db, warehouse, clock):
    job = _job(db, warehouse)
    with pytest.raises(ValueError):
        agent.requeue_job(db, job.id)


def test_inactive_warehouse_is_rejected(db, warehouse, clock):
    warehouse.active = False
    db.flush()
    with pytest.raises(ValueError):
        agent.claim_next_job(db, _claim(warehouse))


def test_legacy_dispatched_status_reads_as_printed(db, warehouse, clock):
    job = _job(db, warehouse)
    job.status = "dispatched"
    assert agent.display_status(job) == "printed"


@pytest.fixture
def agent_client(db, monkeypatch):
    token = "warehouse-door-token-0123456789"
    digest = hashlib.sha256(token.encode()).hexdigest()
    monkeypatch.setattr(agent_auth, "get_settings", lambda: SimpleNamespace(QR_PRINT_AGENT_TOKEN_HASHES=f"bad,{digest}"))
    app = FastAPI()
    app.include_router(agent_router, prefix="/api/qr-inventory/print-agent")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app), token


def test_agent_endpoints_require_registered_token(db, warehouse, agent_client, clock):
    client, token = agent_client
    body = {"agent_key": "WH-DOOR", "warehouse_id": warehouse.id, "printer_ready": True}
    assert client.post("/api/qr-inventory/print-agent/claim", json=body).status_code == 401
    wrong = {"X-Print-Agent-Token": "x" * 30}
    assert client.post("/api/qr-inventory/print-agent/claim", json=body, headers=wrong).status_code == 401

    job = _job(db, warehouse)
    headers = {"X-Print-Agent-Token": token}
    res = client.post("/api/qr-inventory/print-agent/claim", json=body, headers=headers)
    assert res.status_code == 200
    claimed = res.json()["data"]["job"]
    assert claimed["id"] == job.id

    listed = client.get("/api/qr-inventory/print-agent/warehouses", headers=headers).json()["data"]
    assert {"id": warehouse.id, "code": "PRINT", "name": "打印测试仓", "qr_tracked": False} in listed
    assert client.get("/api/qr-inventory/print-agent/warehouses").status_code == 401

    result = {"agent_key": "WH-DOOR", "attempt": claimed["attempt"], "ok": True}
    res = client.post(f"/api/qr-inventory/print-agent/jobs/{job.id}/result", json=result, headers=headers)
    assert res.status_code == 200 and res.json()["data"]["status"] == "printed"
    res = client.post(f"/api/qr-inventory/print-agent/jobs/{job.id}/result", json=result, headers=headers)
    assert res.status_code == 409


def test_agent_auth_rejects_when_no_hash_configured(monkeypatch):
    monkeypatch.setattr(agent_auth, "get_settings", lambda: SimpleNamespace(QR_PRINT_AGENT_TOKEN_HASHES=""))
    with pytest.raises(Exception) as exc:
        agent_auth._require_print_agent("x" * 40)
    assert getattr(exc.value, "status_code", None) == 401


def test_print_job_model_has_claim_index():
    names = {index.name for index in StockLabelPrintJob.__table__.indexes}
    assert "ix_ark_stock_label_print_jobs_wh_status" in names
