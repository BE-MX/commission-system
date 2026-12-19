"""The Windows 1.1 contract against the real router and disposable warehouse data."""
from base64 import b64decode
from io import BytesIO

from pypdf import PdfReader
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.inventory.models import Warehouse
from app.invoice_shipping import warehouse_queue
from app.invoice_shipping.models import PrintJob
from app.qr_inventory import print_agent_service, service
from app.qr_inventory.models import StockLabel, StockLabelPrintJob
from app.qr_inventory.schemas import PlaceCreate, PrintJobRetry
from tests.test_invoice_shipping import device, finish_body, post, shipping  # noqa: F401
from tests.test_invoice_shipping_channels import send
from tests.test_lot_inventory import opening, op, seed
from tests.test_qr_print_agent import clock  # noqa: F401

ADMIN = device("SERVER")


def bind(client, warehouse_id, *, paused=False):
    code = f"WH{warehouse_id}"
    key = post(client, "channel", dict(ADMIN, code=code, name="仓库标签", create=True))["key"]
    terminal = dict(device(), role=code, version="1.1.0", printer="Deli DL-888B")
    send(client, key, "heartbeat", terminal)
    if not paused:
        post(client, "pause", dict(ADMIN, carrier=code, hold=False))
    return key, terminal


def queue(sessions, copies):
    with sessions.begin() as db:
        wh, sku, place, actor = seed(db)
        wh.staging_place_id = place.id
        opening(db, wh, sku, place, actor)
        data = op(db, wh, sku, actor, "print", "batch", copies=copies)
        assert op(db, wh, sku, actor, "print", "batch", copies=copies) == data
        return wh.id, data["print_job"]["id"]


def claim(client, key, terminal):
    return send(client, key, "claim", terminal)["job"]


def pages(ticket):
    pdf = PdfReader(BytesIO(b64decode(ticket["pdf"])))
    page = pdf.pages[0]
    assert float(page.mediabox.width) == pytest.approx(50 * 72 / 25.4, abs=0.001)
    assert float(page.mediabox.height) == pytest.approx(30 * 72 / 25.4, abs=0.001)
    return len(pdf.pages)


def retry(db, label_id, confirm=False):
    row = print_agent_service.get_job_status(db, label_id)
    return print_agent_service.requeue_job(db, label_id, PrintJobRetry(
        expected_status=row["status"], expected_attempt=row["attempt_count"], confirm_duplicate=confirm))


def test_external_qr_and_warehouse_labels_do_not_cross_channels(shipping):
    from tests.test_print_center import QR, document, enable

    client, sessions, _, _ = shipping
    wid, _ = queue(sessions, 1)
    external, source = enable(client)
    post(client, "channel", dict(ADMIN, code=f"WH{wid}", name="错误绑定", create=True,
                                 test_source=True), expected=409)
    warehouse, terminal = bind(client, wid)
    assert claim(client, external, QR) is None
    test_job = send(client, source, "submit", document())
    warehouse_ticket = claim(client, warehouse, terminal)
    assert warehouse_ticket["id"] != test_job["id"] and not warehouse_ticket.get("test_source")
    external_ticket = claim(client, external, QR)
    assert external_ticket["id"] == test_job["id"] and external_ticket["test_source"]
    assert [j["id"] for j in send(client, warehouse, "status", terminal)["jobs"]] == [warehouse_ticket["id"]]
    assert [j["id"] for j in send(client, external, "status", QR)["jobs"]] == [test_job["id"]]
    send(client, external, "finish", finish_body(QR, warehouse_ticket), 409)
    send(client, warehouse, "finish", finish_body(terminal, warehouse_ticket))
    send(client, external, "finish", finish_body(QR, external_ticket))


def test_standby_isolation_paused_channel_and_ordered_chunks(shipping):
    client, sessions, calls, _ = shipping
    wid, label_id = queue(sessions, 25)
    with sessions.begin() as db:
        other = Warehouse(code="OTHER", name="分仓")
        db.add(other)
        db.flush()
        other_id = other.id
        assert warehouse_queue.printer_status(db, wid)["state"] == "not_installed"
    other_key, other_pc = bind(client, other_id)
    key, pc = bind(client, wid, paused=True)
    assert claim(client, key, pc) is None
    post(client, "pause", dict(ADMIN, carrier=pc["role"], hold=False))
    post(client, "route", dict(ADMIN, carrier="DHL", channel=pc["role"]), expected=409)
    assert claim(client, other_key, other_pc) is None
    assert send(client, other_key, "status", other_pc)["jobs"] == []
    assert post(client, "claim", device())["job"] is None
    assert claim(client, key, dict(pc, printer="Other")) is None
    assert claim(client, key, dict(pc, version="1.0.0")) is None
    standby = dict(pc, device_id="e"*32)
    send(client, key, "heartbeat", standby)
    assert claim(client, key, standby) is None
    with sessions() as db:
        assert warehouse_queue.printer_status(db, wid)["ready"]
        assert db.query(PrintJob).filter_by(label_job_id=label_id).count() == 1
    for count in (12, 12, 1):
        job = claim(client, key, pc)
        assert pages(job) == count
        assert claim(client, key, pc) is None
        send(client, other_key, "finish", finish_body(other_pc, job), 409)
        send(client, key, "finish", finish_body(standby, job), 409)
        for _ in range(2):
            send(client, key, "finish", finish_body(pc, job))
    assert claim(client, key, pc) is None and not calls
    with sessions() as db:
        row = db.get(StockLabelPrintJob, label_id)
        assert (row.status, row.delivered_count) == ("printed", 25)
        with pytest.raises(ValueError, match="全部 25 张"):
            retry(db, label_id)
    assert [j["status"] for j in post(client, "status", ADMIN)["jobs"]] == ["sent"] * 3


def test_reversing_receipt_stops_remaining_pages_even_after_late_success(shipping):
    from app.lot_inventory import service as lots
    from app.lot_inventory.schemas import Undo

    client, sessions, _, _ = shipping
    with sessions.begin() as db:
        wh, sku, place, actor = seed(db)
        wh.staging_place_id = place.id
        opening(db, wh, sku, place, actor)
        result = op(db, wh, sku, actor, "inbound_adjust", "undo-pdf", 2, place_id=place.id, copies=15)
        wid, actor_id = wh.id, actor.id
    key, pc = bind(client, wid)
    ticket = claim(client, key, pc)
    assert pages(ticket) == 12
    with sessions.begin() as db:
        lots.undo(db, Undo(warehouse_id=wid, document_id=result["document_id"], request_key="undo-pdf-back"), actor_id)
    send(client, key, "finish", finish_body(pc, ticket))
    assert claim(client, key, pc) is None
    with sessions() as db:
        row = db.get(StockLabelPrintJob, result["print_job"]["id"])
        assert (row.status, row.delivered_count) == ("cancelled", 12)
        assert db.query(PrintJob).filter_by(label_job_id=row.id).count() == 1


def test_timeout_no_replay_and_retry_only_remaining(shipping, clock, monkeypatch):
    client, sessions, _, _ = shipping
    monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", True)
    wid, label_id = queue(sessions, 15)
    key, pc = bind(client, wid)
    first = claim(client, key, pc)
    send(client, key, "finish", finish_body(pc, first))
    missing = claim(client, key, pc)
    assert pages(missing) == 3
    clock(minutes=11)
    send(client, key, "heartbeat", pc)
    assert claim(client, key, pc) is None
    send(client, key, "finish", finish_body(pc, missing), 409)
    with sessions.begin() as db:
        row = print_agent_service.get_job_status(db, label_id)
        assert row["status"] == "uncertain" and row["delivered_count"] == 12
        with pytest.raises(ValueError, match="不确定"):
            retry(db, label_id)
        retry(db, label_id, True)
    next_job = claim(client, key, pc)
    assert next_job["id"] != missing["id"] and pages(next_job) == 3
    send(client, key, "finish", finish_body(pc, next_job, sent=False, message="缺纸"))
    assert claim(client, key, pc) is None
    with sessions.begin() as db:
        assert db.get(StockLabelPrintJob, label_id).status == "unconfirmed"
        retry(db, label_id, True)
    pending = send(client, key, "status", pc)["jobs"][0]
    post(client, "cancel", dict(ADMIN, id=pending["id"]))
    assert claim(client, key, pc) is None
    with sessions() as db:
        assert db.get(StockLabelPrintJob, label_id).status == "failed"


def test_place_pdf_retired_place_and_expiry(shipping, clock):
    client, sessions, _, _ = shipping
    with sessions.begin() as db:
        wh, *_ = seed(db)
        wid = wh.id
        rows = [service.create_place(db, PlaceCreate(warehouse_id=wid, name=name), actor_id=7)
                for name in ("B01", "B02", "B03")]
        db.get(StockLabel, rows[1]["id"]).status = "voided"
    key, pc = bind(client, wid)
    ticket = claim(client, key, pc)
    assert pages(ticket) == 1
    send(client, key, "finish", finish_body(pc, ticket))
    assert claim(client, key, pc) is None
    clock(minutes=31)
    send(client, key, "heartbeat", pc)
    assert claim(client, key, pc) is None
    with sessions() as db:
        assert list(db.scalars(select(StockLabelPrintJob.status).order_by(StockLabelPrintJob.id))) == [
            "printed", "blocked", "expired"]


def test_inactive_lot_cannot_print_and_manual_reprint_is_fenced(shipping):
    client, sessions, _, _ = shipping
    wid, label_id = queue(sessions, 1)
    key, pc = bind(client, wid)
    with sessions.begin() as db:
        db.get(Warehouse, wid).lot_activated = False
    assert claim(client, key, pc) is None
    with sessions.begin() as db:
        with pytest.raises(ValueError, match="批次管理"):
            retry(db, label_id)
        db.get(Warehouse, wid).lot_activated = True
        retry(db, label_id)
    job = claim(client, key, pc)
    send(client, key, "finish", finish_body(pc, job))
    with sessions.begin() as db:
        retry(db, label_id, True)
    assert pages(claim(client, key, pc)) == 1


def test_maximum_batch_has_one_pending_ticket_and_42_receipts(shipping):
    client, sessions, _, _ = shipping
    wid, label_id = queue(sessions, 500)
    key, pc = bind(client, wid)
    for part in range(42):
        job = claim(client, key, pc)
        assert pages(job) == (12 if part < 41 else 8)
        send(client, key, "finish", finish_body(pc, job))
    assert claim(client, key, pc) is None
    with sessions() as db:
        assert db.get(StockLabelPrintJob, label_id).delivered_count == 500
        assert db.query(PrintJob).filter_by(label_job_id=label_id, status="sent").count() == 42


def test_pause_after_render_prevents_delivery(shipping, monkeypatch):
    client, sessions, _, _ = shipping
    wid, label_id = queue(sessions, 1)
    key, pc = bind(client, wid)
    from app.qr_inventory import label_pdf
    original = label_pdf.render

    def pause(items):
        pdf = original(items)
        post(client, "pause", dict(ADMIN, carrier=pc["role"], hold=True))
        return pdf

    monkeypatch.setattr(label_pdf, "render", pause)
    assert claim(client, key, pc) is None
    with sessions() as db:
        assert db.get(StockLabelPrintJob, label_id).attempt_count == 0
        assert warehouse_queue.printer_status(db, wid)["state"] == "paused"


def test_two_workers_cannot_receive_the_same_label(shipping, engine, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256
    from threading import Barrier

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.invoice_shipping import print_hub, print_queue

    client, sessions, _, _ = shipping
    wid, label_id = queue(sessions, 2)
    key, pc = bind(client, wid)
    target = create_engine(f"sqlite:///{tmp_path / 'warehouse.sqlite'}")
    with engine.connect() as source, target.connect() as dest:
        source.connection.driver_connection.backup(dest.connection.driver_connection)
    barrier = Barrier(2, timeout=10)
    prepare = warehouse_queue.prepare

    def synchronized(*args):
        result = prepare(*args)
        barrier.wait()
        return result

    def poll():
        body = print_hub.Device(**pc)
        print_hub.authorize(body, (pc["role"], sha256(key.encode()).hexdigest()), manager=False)
        with Session(target) as db:
            return print_queue.claim(db, body)

    monkeypatch.setattr(warehouse_queue, "prepare", synchronized)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(poll) for _ in range(2)]
            results = [f.result(timeout=15) for f in futures]
        assert sum(item is not None for item in results) == 1
        with Session(target) as db:
            assert db.get(StockLabelPrintJob, label_id).attempt_count == 1
    finally:
        target.dispose()


def test_label_queue_migration_preserves_existing_waybill_and_restricts_sources():
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine
    from sqlalchemy.exc import IntegrityError

    versions = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    # New domains can append migrations; the print/LOT chain must stay on the single head's history.
    assert len(versions.get_heads()) == 1
    history = {rev.revision for rev in versions.walk_revisions("304_print_center", "head")}
    assert {"304_print_center", "308_qr_print_agents", "309_stock_lot_inventory", "310_ark_label_queue"} <= history
    engine = create_engine("sqlite://")
    with engine.begin() as db, Operations.context(MigrationContext.configure(db)):
        db.exec_driver_sql("CREATE TABLE ark_invoices(id INTEGER PRIMARY KEY)")
        db.exec_driver_sql("CREATE TABLE ark_warehouses(id INTEGER PRIMARY KEY)")
        db.exec_driver_sql("CREATE TABLE ark_stock_label_print_jobs(id INTEGER PRIMARY KEY)")
        versions.get_revision("302_invoice_shipping").module.upgrade()
        versions.get_revision("303_dynamic_print_channels").module.upgrade()
        versions.get_revision("304_print_center").module.upgrade()
        db.exec_driver_sql("INSERT INTO ark_invoice_shipment_print_jobs "
                           "(shipment_id,status,source_version,created_by,created_at,updated_at) "
                           "VALUES (5,'pending','fixture',1,'2026-12-15','2026-12-15')")
        db.exec_driver_sql("INSERT INTO ark_invoice_shipment_print_jobs "
                           "(channel_code,external_ref,status,source_version,created_at,updated_at) "
                           "VALUES ('QR1','existing','pending','fixture','2026-12-15','2026-12-15')")
        migration = versions.get_revision("310_ark_label_queue").module
        db.exec_driver_sql("UPDATE ark_invoice_shipment_print_jobs SET external_ref=NULL WHERE channel_code='QR1'")
        with pytest.raises(RuntimeError, match="来源不唯一"):
            migration.upgrade()
        db.exec_driver_sql("UPDATE ark_invoice_shipment_print_jobs SET external_ref='existing' WHERE channel_code='QR1'")
        db.exec_driver_sql("INSERT INTO ark_invoice_print_channels (carrier,is_paused) VALUES ('WH1',1)")
        with pytest.raises(RuntimeError, match="同名"):
            migration.upgrade()
        db.exec_driver_sql("UPDATE ark_invoice_print_channels SET carrier='PACK1' WHERE carrier='WH1'")
        migration.upgrade()
        assert db.exec_driver_sql("SELECT shipment_id,label_job_id,status FROM ark_invoice_shipment_print_jobs WHERE shipment_id=5").one() == (
            5, None, "pending")
        with pytest.raises(IntegrityError):
            db.exec_driver_sql("UPDATE ark_invoice_shipment_print_jobs SET label_job_id=7")
        migration.downgrade()
        migration.upgrade()
        assert db.exec_driver_sql("SELECT external_ref FROM ark_invoice_shipment_print_jobs WHERE channel_code='QR1'").scalar() == "existing"
        with pytest.raises(IntegrityError):
            db.exec_driver_sql("UPDATE ark_invoice_shipment_print_jobs SET label_job_id=7 WHERE channel_code='QR1'")
        db.exec_driver_sql("UPDATE ark_invoice_shipment_print_jobs SET label_job_id=7, shipment_id=NULL WHERE shipment_id=5")
        with pytest.raises(RuntimeError, match="不能回退"):
            migration.downgrade()
    engine.dispose()
