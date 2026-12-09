"""Expired display evidence must stay unknown without repeated full JSON reads."""
from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.invoice import detail_receipt_snapshot as display, list_receipts
from app.invoice.models import Invoice
from app.receipt import receipt_index, scheduler
from app.receipt.models import ReceiptIndexState
from tests.test_invoice_list_projection import invoice, remote_row, snapshot


@pytest.fixture
def clock(monkeypatch):
    now = datetime(2026, 12, 8, 10, 19, 1)
    monkeypatch.setattr(display, "beijing_now", lambda: now)
    monkeypatch.setattr(receipt_index, "beijing_now", lambda: now)
    monkeypatch.setattr("tests.test_invoice_list_projection.beijing_now", lambda: now)
    monkeypatch.setattr(display, "_page_cache", None)
    return now


def test_expired_summary_batches_never_load_full_snapshot(db, clock, monkeypatch):
    for number in range(401):
        invoice(db, f"STALE-{number}", currency="USD", xiaoman_order_id=str(number))
    snapshot(db, [], age=1983)
    load = Mock(wraps=receipt_index._load)
    monkeypatch.setattr(receipt_index, "_load", load)
    assert list_receipts.summarize_usd(db, db.query(Invoice), 401,
                                      {"roles": ["super_admin"]}) == (None, False)
    assert load.call_count == 0


def test_expired_concurrent_readers_do_not_load_or_return_stale_rows(tmp_path, clock, monkeypatch):
    # Independent connections, unlike the common fixture's single SQLite connection.
    bind = create_engine(f"sqlite:///{tmp_path / 'readers.sqlite'}")
    ReceiptIndexState.__table__.create(bind)
    with Session(bind) as writer:
        snapshot(writer, [remote_row("R1", "901", "50", 1)], age=121)
        writer.commit()
    load = Mock(wraps=receipt_index._load)
    monkeypatch.setattr(receipt_index, "_load", load)
    def read(_):
        with Session(bind) as reader, pytest.raises(ValueError, match="超过2分钟"):
            display.page_orders(reader, {"901"})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(read, range(12)))
    bind.dispose()
    assert load.call_count == 0


def test_fresh_cache_expires_and_new_publication_recovers(db, clock, monkeypatch):
    snapshot(db, [remote_row("R1", "901", "50", 1)], age=120)
    assert display.page_orders(db, {"901"})["901"][0]["amount"] == "50"
    monkeypatch.setattr(display, "beijing_now", lambda: clock + timedelta(seconds=1))
    with pytest.raises(ValueError, match="超过2分钟"):
        display.page_orders(db, {"901"})
    with pytest.raises(ValueError, match="超过2分钟"):
        display.load(db)
    snapshot(db, [remote_row("R1", "901", "60", 1)])
    assert display.page_orders(db, {"901"})["901"][0]["amount"] == "60"


@pytest.mark.parametrize("damage", ["checksum", "future", "missing", "malformed"])
def test_metadata_never_authorizes_invalid_snapshot(db, clock, damage):
    snapshot(db, [remote_row("R1", "901", "50", 1)])
    state = db.get(ReceiptIndexState, receipt_index._source())
    envelope = copy.deepcopy(state.snapshot)
    if damage == "checksum":
        envelope["payload"]["rows"][0]["amount"] = "500"
    else:
        envelope["payload"]["watermark"] = {
            "future": "2099-01-01 00:00:00", "missing": None, "malformed": "invalid",
        }[damage]
    state.snapshot = envelope
    db.flush()
    with pytest.raises(ValueError):
        display.page_orders(db, {"901"})


def test_publication_between_metadata_and_payload_uses_validated_version(db, clock, monkeypatch):
    snapshot(db, [remote_row("R1", "901", "50", 1)])
    get = db.get
    replaced = False
    def publish_then_get(model, key, **kwargs):
        nonlocal replaced
        if model is ReceiptIndexState and kwargs.get("populate_existing") and not replaced:
            replaced = True
            snapshot(db, [remote_row("R1", "901", "60", 1)])
        return get(model, key, **kwargs)
    monkeypatch.setattr(db, "get", publish_then_get)
    assert display.page_orders(db, {"901"})["901"][0]["amount"] == "60"
    assert display.page_orders(db, {"901"})["901"][0]["amount"] == "60"
    assert display._page_cache[0][2] == get(ReceiptIndexState, receipt_index._source()).snapshot["sha256"]


@pytest.mark.parametrize("message", ["provider unavailable", "incomplete data", "lease lost"])
def test_refresh_failure_reaches_job_observer_without_provider_details(monkeypatch, message):
    db = Mock()
    context = Mock()
    context.__enter__ = Mock(return_value=db)
    context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(scheduler, "refresh_session", lambda: context)
    monkeypatch.setattr(scheduler, "get_settings", lambda: SimpleNamespace(OKKI_CLIENT_ID="test"))
    monkeypatch.setattr(receipt_index, "refresh_background", Mock(side_effect=ValueError(message)))
    with pytest.raises(RuntimeError, match="Receipt index refresh failed \\(ValueError\\)") as error:
        scheduler.refresh_receipt_index()
    assert message not in str(error.value)
    db.rollback.assert_called_once()
