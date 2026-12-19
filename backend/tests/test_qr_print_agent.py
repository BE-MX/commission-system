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
from app.qr_inventory.agent_auth import PrintAgentPrincipal
from app.qr_inventory.agent_router import router as agent_router
from app.qr_inventory.models import StockLabelPrintAgent, StockLabelPrintJob
from app.qr_inventory.print_service import create_print_job, print_job_dict
from app.qr_inventory.schemas import PrintAgentClaim, PrintAgentJobHeartbeat, PrintAgentResult, PrintJobRetry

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


def _job(db, warehouse, code="P-TEST0001-1"):
    return create_print_job(
        db,
        warehouse_id=warehouse.id,
        reason="place",
        items=[{"code": code, "title": "Genius Weft 20g", "subtitle": "#62"}],
        printer_name=None,
        protocol="TSPL",
        actor_id=None,
    )


def _me(warehouse, key="WH-DOOR"):
    return PrintAgentPrincipal(key, warehouse.id)


def _claim(db, warehouse, key="WH-DOOR", ready=True, status="Normal"):
    body = PrintAgentClaim(printer_name="Deli DL-888B", printer_ready=ready, printer_status=status, agent_version="1.1.0")
    return agent.claim_next_job(db, _me(warehouse, key), body)["job"]


def _report(db, warehouse, job_id, token, delivery="delivered", key="WH-DOOR", error=None):
    return agent.report_job_result(db, _me(warehouse, key), job_id, PrintAgentResult(claim_token=token, delivery=delivery, error=error))


def _retry(db, job, status, attempt, confirm=False):
    return agent.requeue_job(db, job.id, PrintJobRetry(expected_status=status, expected_attempt=attempt, confirm_duplicate=confirm))


def test_claim_hands_out_oldest_job_once_with_payload(db, warehouse, clock):
    first = _job(db, warehouse, "P-FIRST001-1")
    clock(seconds=5)
    _job(db, warehouse, "P-SECOND01-1")

    got = _claim(db, warehouse)
    assert got["id"] == first.id and len(got["claim_token"]) >= 16
    assert "P-FIRST001-1" in got["payload_text"] and got["payload_text"].endswith("\r\n")
    assert "\r\nCLS\r\n" in got["payload_text"]
    db.refresh(first)
    assert first.status == "printing" and first.claimed_by == "WH-DOOR" and first.attempt_count == 1
    assert print_job_dict(first)["status"] == "printing"

    second = _claim(db, warehouse, key="WH-BACK")
    assert second["id"] != first.id
    assert _claim(db, warehouse) is None


def test_agent_only_sees_its_registered_warehouse(db, warehouse, clock):
    other = Warehouse(code="OTHER", name="另一个仓")
    db.add(other)
    db.flush()
    _job(db, other)
    assert _claim(db, warehouse) is None


def test_printer_not_ready_records_heartbeat_but_prints_nothing(db, warehouse, clock):
    job = _job(db, warehouse)
    assert _claim(db, warehouse, ready=False, status="Offline") is None
    db.refresh(job)
    assert job.status == "generated"
    status = agent.printer_status(db, warehouse.id)
    assert status["state"] == "printer_offline" and status["agents"][0]["printer_status"] == "Offline"

    _claim(db, warehouse, ready=True)
    assert agent.printer_status(db, warehouse.id)["state"] == "ready"
    clock(seconds=agent.ONLINE_SECONDS + 1)
    assert agent.printer_status(db, warehouse.id)["state"] == "agent_offline"


def test_status_without_any_agent_says_not_installed(db, warehouse):
    assert agent.printer_status(db, warehouse.id) == {"state": "not_installed", "ready": False, "agents": []}


def test_heartbeat_does_not_rewrite_row_every_poll(db, warehouse, clock):
    _claim(db, warehouse)
    row = db.query(StockLabelPrintAgent).one()
    first_seen = row.last_seen_at
    clock(seconds=3)
    _claim(db, warehouse)
    assert row.last_seen_at == first_seen
    clock(seconds=agent.HEARTBEAT_WRITE_SECONDS)
    _claim(db, warehouse)
    assert row.last_seen_at > first_seen


def test_stale_queue_is_never_auto_printed_across_beijing_midnight(db, warehouse, clock):
    job = _job(db, warehouse)  # queued 23:50 Beijing
    clock(minutes=20)  # 00:10 next Beijing day, still fresh
    assert agent.get_job_status(db, job.id)["status"] == "queued"
    clock(minutes=agent.QUEUE_EXPIRE_MINUTES - 19)  # 00:21, 31 minutes old
    assert agent.get_job_status(db, job.id)["status"] == "expired"
    assert _claim(db, warehouse) is None

    requeued = _retry(db, job, "expired", 0)
    assert requeued["status"] == "queued"
    assert requeued["queued_at"] == datetime(2026, 12, 11, 0, 21)
    assert _claim(db, warehouse)["id"] == job.id


def test_claim_rechecks_expiry_on_the_locked_row(db, warehouse, clock, monkeypatch):
    job = _job(db, warehouse)
    clock(minutes=agent.QUEUE_EXPIRE_MINUTES - 1)
    real_now = agent.beijing_now
    calls = {"n": 0}

    def late_clock():
        calls["n"] += 1
        # First call builds the candidate list; the claim itself happens 2 minutes later.
        return real_now() + (timedelta(minutes=2) if calls["n"] > 1 else timedelta())

    monkeypatch.setattr(agent, "beijing_now", late_clock)
    assert _claim(db, warehouse) is None
    db.refresh(job)
    assert job.status == "generated"


def test_report_needs_the_claim_token_of_this_attempt(db, warehouse, clock):
    job = _job(db, warehouse)
    got = _claim(db, warehouse)

    with pytest.raises(ValueError):
        _report(db, warehouse, job.id, got["claim_token"], key="OTHER")
    with pytest.raises(ValueError):
        _report(db, warehouse, job.id, "x" * 32)

    done = _report(db, warehouse, job.id, got["claim_token"], delivery="not_delivered", error="打印机缺纸")
    assert done["status"] == "failed" and done["last_error"] == "打印机缺纸" and done["retryable"]
    with pytest.raises(ValueError):
        _report(db, warehouse, job.id, got["claim_token"])
    with pytest.raises(LookupError):
        _report(db, warehouse, 999999, got["claim_token"])


def test_unknown_delivery_reads_as_uncertain_with_reason(db, warehouse, clock):
    job = _job(db, warehouse)
    got = _claim(db, warehouse)
    res = _report(db, warehouse, job.id, got["claim_token"], delivery="unknown")
    assert res["status"] == "uncertain" and "一部分" in res["last_error"]


def test_heartbeats_keep_a_long_batch_from_turning_uncertain(db, warehouse, clock):
    job = _job(db, warehouse)
    got = _claim(db, warehouse)
    for _ in range(4):
        clock(seconds=agent.LEASE_SECONDS - 10)
        agent.heartbeat_job(db, _me(warehouse), job.id, PrintAgentJobHeartbeat(claim_token=got["claim_token"]))
        assert agent.get_job_status(db, job.id)["status"] == "printing"
    assert agent.printer_status(db, warehouse.id)["state"] == "ready"
    with pytest.raises(ValueError):
        _retry(db, job, "uncertain", 1)
    with pytest.raises(ValueError):
        agent.heartbeat_job(db, _me(warehouse), job.id, PrintAgentJobHeartbeat(claim_token="y" * 32))


def test_silent_claim_turns_uncertain_and_late_report_still_lands(db, warehouse, clock):
    job = _job(db, warehouse)
    got = _claim(db, warehouse)
    clock(seconds=agent.LEASE_SECONDS + 1)
    assert agent.get_job_status(db, job.id)["status"] == "uncertain"
    assert _claim(db, warehouse) is None
    late = _report(db, warehouse, job.id, got["claim_token"])
    assert late["status"] == "printed"


def test_reprint_rejected_when_job_moved_on_since_the_person_looked(db, warehouse, clock):
    job = _job(db, warehouse)
    got = _claim(db, warehouse)
    clock(seconds=agent.LEASE_SECONDS + 1)  # person sees "uncertain"
    _report(db, warehouse, job.id, got["claim_token"])  # ...then the agent reports success
    with pytest.raises(ValueError, match="已交给打印机"):
        _retry(db, job, "uncertain", 1)
    with pytest.raises(ValueError, match="重复标签"):
        _retry(db, job, "printed", 1)
    with pytest.raises(ValueError):
        _retry(db, job, "printed", 0, confirm=True)  # stale attempt
    again = _retry(db, job, "printed", 1, confirm=True)
    assert again["status"] == "queued"
    second = _claim(db, warehouse)
    assert second["claim_token"] != got["claim_token"]
    with pytest.raises(ValueError):
        _report(db, warehouse, job.id, got["claim_token"])  # attempt 1 cannot finish attempt 2
    ok = _report(db, warehouse, job.id, second["claim_token"])
    assert ok["status"] == "printed" and ok["attempt_count"] == 2


def test_queued_job_cannot_be_requeued(db, warehouse, clock):
    job = _job(db, warehouse)
    with pytest.raises(ValueError):
        _retry(db, job, "failed", 0)


def test_inactive_warehouse_is_rejected(db, warehouse, clock):
    warehouse.active = False
    db.flush()
    with pytest.raises(ValueError):
        _claim(db, warehouse)


def test_legacy_dispatched_status_reads_as_printed(db, warehouse, clock):
    job = _job(db, warehouse)
    job.status = "dispatched"
    assert agent.display_status(job) == "printed"


@pytest.fixture
def agent_client(db, warehouse, monkeypatch):
    token = "warehouse-door-token-0123456789"
    digest = hashlib.sha256(token.encode()).hexdigest()
    registered = f"broken-entry,WH-DOOR={warehouse.id}:{digest}"
    monkeypatch.setattr(agent_auth, "get_settings", lambda: SimpleNamespace(QR_PRINT_AGENT_TOKENS=registered))
    app = FastAPI()
    app.include_router(agent_router, prefix="/api/qr-inventory/print-agent")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app), token


def test_agent_endpoints_use_identity_from_token(db, warehouse, agent_client, clock):
    client, token = agent_client
    base = "/api/qr-inventory/print-agent"
    body = {"printer_ready": True, "printer_name": "Deli DL-888B"}
    assert client.post(f"{base}/claim", json=body).status_code == 401
    assert client.post(f"{base}/claim", json=body, headers={"X-Print-Agent-Token": "x" * 30}).status_code == 401
    headers = {"X-Print-Agent-Token": token}
    # Identity cannot be supplied by the body.
    spoof = {**body, "agent_key": "OTHER", "warehouse_id": 999}
    assert client.post(f"{base}/claim", json=spoof, headers=headers).status_code == 422

    me = client.get(f"{base}/me", headers=headers).json()["data"]
    assert me == {"agent_key": "WH-DOOR", "warehouse": {"id": warehouse.id, "code": "PRINT", "name": "打印测试仓"}}

    job = _job(db, warehouse)
    claimed = client.post(f"{base}/claim", json=body, headers=headers).json()["data"]["job"]
    assert claimed["id"] == job.id
    beat = client.post(f"{base}/jobs/{job.id}/heartbeat", json={"claim_token": claimed["claim_token"]}, headers=headers)
    assert beat.status_code == 200
    result = {"claim_token": claimed["claim_token"], "delivery": "delivered"}
    res = client.post(f"{base}/jobs/{job.id}/result", json=result, headers=headers)
    assert res.status_code == 200 and res.json()["data"]["status"] == "printed"
    assert client.post(f"{base}/jobs/{job.id}/result", json=result, headers=headers).status_code == 409


def test_registry_parsing_ignores_malformed_entries():
    digest = "a" * 64
    assert agent_auth.registered_agents(f" ,bad,WH-1=3:{digest.upper()},=1:{digest}") == [("WH-1", 3, digest)]


def test_agent_auth_rejects_when_nothing_registered(monkeypatch):
    monkeypatch.setattr(agent_auth, "get_settings", lambda: SimpleNamespace(QR_PRINT_AGENT_TOKENS=""))
    with pytest.raises(Exception) as exc:
        agent_auth._require_print_agent("x" * 40)
    assert getattr(exc.value, "status_code", None) == 401


def test_migration_keeps_status_default_and_blocks_unsafe_downgrade():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "alembic/versions/300_qr_print_agents.py").read_text(encoding="utf-8")
    assert source.count('existing_server_default="generated", server_default="generated"') == 2
    assert "拒绝降级" in source


def test_print_job_model_has_claim_index():
    names = {index.name for index in StockLabelPrintJob.__table__.indexes}
    assert "ix_ark_stock_label_print_jobs_wh_status" in names


def test_uncertain_reprint_needs_the_person_to_confirm(db, warehouse, clock):
    job = _job(db, warehouse)
    _claim(db, warehouse)
    clock(seconds=agent.LEASE_SECONDS + 1)
    with pytest.raises(ValueError, match="确认一张都没出"):
        _retry(db, job, "uncertain", 1)
    assert _retry(db, job, "uncertain", 1, confirm=True)["status"] == "queued"


def _label(db, warehouse, job, code, status):
    from app.qr_inventory.models import StockLabel
    row = StockLabel(code=code, kind="place", warehouse_id=warehouse.id, unit_qty=0, status=status,
                     place_name=code, print_job_id=job.id)
    db.add(row)
    db.flush()
    return row


def test_batch_with_replaced_code_is_never_replayed(db, warehouse, clock):
    job = _job(db, warehouse, "P-REPLACE1-1")
    got = _claim(db, warehouse)
    _report(db, warehouse, job.id, got["claim_token"], delivery="not_delivered", error="缺纸")
    _label(db, warehouse, job, "P-REPLACE1-1", "replaced")
    with pytest.raises(ValueError, match="换码或作废"):
        _retry(db, job, "failed", 1)


def test_queued_batch_whose_code_was_voided_fails_instead_of_printing(db, warehouse, clock):
    job = _job(db, warehouse, "P-VOIDED01-1")
    _label(db, warehouse, job, "P-VOIDED01-1", "voided")
    assert _claim(db, warehouse) is None
    status = agent.get_job_status(db, job.id)
    assert status["status"] == "failed" and "换码或作废" in status["last_error"]
    assert status["retryable"] is False


@pytest.mark.parametrize("active", [False, True])
@pytest.mark.parametrize("reason", ["inbound", "sku_card", "reprint", "opening", "transfer", "lot_label"])
def test_retired_goods_cannot_be_claimed_or_requeued_even_before_cutover(db, warehouse, clock, active, reason):
    warehouse.lot_activated = active
    retired = StockLabelPrintJob(warehouse_id=warehouse.id, reason=reason, label_count=1,
                                 status="generated", payload_text="historical goods")
    db.add(retired)
    db.flush()
    place = _job(db, warehouse)
    assert _claim(db, warehouse)["id"] == place.id
    assert _claim(db, warehouse) is None
    assert retired.status == "generated"
    assert agent.get_job_status(db, retired.id)["status"] == "retired"
    retired.status = "failed"
    db.flush()
    assert not agent.get_job_status(db, retired.id)["retryable"]
    with pytest.raises(ValueError, match="旧货品标签已停用"):
        _retry(db, retired, "failed", 0)
    assert retired.status == "failed"


def test_new_lot_label_cannot_be_claimed_by_old_agent(db, warehouse, clock):
    from app.catalog.models import CatalogProduct, CatalogSku
    from app.lot_inventory.codes import make_code
    from app.lot_inventory.models import StockLot
    from app.lot_inventory.stock import print_lot

    product = CatalogProduct(code="HAIR", name="Hair", display_name="Hair", kind="hair")
    db.add(product)
    db.flush()
    sku = CatalogSku(code="HAIR20", product_id=product.id, unit="piece")
    db.add(sku)
    db.flush()
    lot = StockLot(sku_id=sku.id, batch_no="PROD-01", code=make_code(sku.code, "PROD-01"))
    db.add(lot)
    db.flush()
    job = print_lot(db, warehouse.id, lot, sku, product, 2, "lot-print", None)
    assert _claim(db, warehouse) is None
    warehouse.lot_activated = True
    db.flush()
    assert _claim(db, warehouse) is None
    assert job.protocol == "PDF" and job.status == "generated"
    assert job.payload_text.count(lot.code) == 2


@pytest.mark.parametrize("reason,code", [("sku_card", "S-OLD"), ("place", "U-OLD"), ("lot_label", "L-OLD")])
def test_cannot_create_retired_label_jobs(db, warehouse, reason, code):
    with pytest.raises(ValueError):
        create_print_job(db, warehouse_id=warehouse.id, reason=reason, items=[{"code": code}],
                         printer_name=None, protocol="TSPL", actor_id=None)
    assert db.query(StockLabelPrintJob).count() == 0


def test_label_text_cannot_break_command_lines():
    from app.qr_inventory.print_service import build_label_payload
    for proto in ("TSPL", "ZPL"):
        payload = build_label_payload([{"code": "P-SAFE0001-1", "lines": ["A\rPRINT 9,9\nB", "x\ty"]}], protocol=proto)
        lines = payload.split("\r\n")
        assert all("\r" not in line and "\n" not in line for line in lines)
        assert not any(line.startswith("PRINT 9") for line in lines)


def _meta(model, **kw):
    return {"model": model, "product_name": "P", "size": "22inch", "color": "#62",
            "weight_grams": "20.000", "sku_code": "SKU-1", **kw}


def test_label_layout_has_four_rows_and_qr_on_the_right():
    from app.qr_inventory.print_service import build_label_payload, product_label_item
    payload = build_label_payload([product_label_item("ARK-LOT:S:TEST:ABCD", _meta("SDD"), batch_no="TEST")])
    lines = payload.split("\r\n")
    texts = [l for l in lines if l.startswith("TEXT ")]
    assert [t.rsplit(",", 1)[1] for t in texts] == ['"SDD 20g"', '"22inch"', '"#62"', '"TEST"']
    assert any(l.startswith('QRCODE 313,') for l in lines)
    assert not any(l.startswith("REVERSE") for l in lines)


def test_b3_models_print_reversed_in_both_protocols():
    from app.qr_inventory.print_service import build_label_payload, is_inverse_model, product_label_item
    assert is_inverse_model("Genius-B3") and is_inverse_model("b3 weft") and not is_inverse_model("SDD") and not is_inverse_model(None)
    item = product_label_item("ARK-LOT:S:TEST:ABCD", _meta("SDD B3"), batch_no="TEST")
    tspl = build_label_payload([item]).split("\r\n")
    rev = tspl.index("REVERSE 0,0,301,240")
    assert all(i < rev for i, l in enumerate(tspl) if l.startswith("TEXT "))  # reverse after text
    assert rev < next(i for i, l in enumerate(tspl) if l.startswith("QRCODE"))  # QR stays black on white
    zpl = build_label_payload([item], protocol="ZPL")
    assert "^GB301,240,240^FS" in zpl and "^FR^A0N" in zpl


def test_long_real_model_wraps_inside_its_row_and_keeps_the_unit():
    from app.qr_inventory.print_service import build_label_payload, product_label_item
    meta = _meta("B3天才发帘（帘宽12“）", weight_grams="20", size="22", color="#18BTP18B/1006")
    texts = [l for l in build_label_payload([product_label_item("ARK-LOT:S:TEST:ABCD", meta, batch_no="TEST")]).split("\r\n") if l.startswith("TEXT ")]
    first_row = [t for t in texts if int(t.split(",")[1]) < 64]
    assert len(first_row) == 2 and all(",1,1," in t for t in first_row)
    assert "".join(t.rsplit(",", 1)[1].strip('"') for t in first_row).replace(" ", "") == "B3天才发帘（帘宽12“）20g"


def test_lot_label_prints_selling_unit_and_absurd_text_is_truncated():
    from app.qr_inventory.print_service import build_label_payload, product_label_item
    item = product_label_item("ARK-LOT:S:TEST:ABCD", _meta("B3平型接发", weight_grams="1"), batch_no="TEST")
    assert item["lines"][0] == "B3平型接发 1g" and item["inverse"]
    long = product_label_item("ARK-LOT:S:TEST:ABCD", _meta("X" * 80, weight_grams=None, unit_label="1g"), batch_no="TEST")
    texts = [l for l in build_label_payload([long]).split("\r\n") if l.startswith("TEXT ")]
    assert texts[1].endswith('.. 1g"')


def test_over_long_model_is_shortened_but_unit_stays():
    from app.qr_inventory.print_service import build_label_payload, product_label_item
    item = product_label_item("ARK-LOT:S:TEST:ABCD", _meta("B3三合片发帘（先花纹后齐边，帘宽90cm）加长加长", weight_grams="150"), batch_no="TEST")
    assert item["lines"][0].endswith(".. 150g") and item["inverse"]
    texts = [l for l in build_label_payload([item]).split("\r\n") if l.startswith("TEXT ")]
    assert texts[1].endswith('150g"')
