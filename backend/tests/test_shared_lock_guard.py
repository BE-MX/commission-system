from types import SimpleNamespace

import cv2
import httpx
from PIL import Image
import pytest
from sqlalchemy import select

from app.portal.identity_models import AuthorityBarrier
from app.whatsapp import connector_client, event_sync
from app.whatsapp.models import WhatsAppAccount, WhatsAppMessage
from tests import shared_lock_guard
from tests.shared_lock_guard import MAX_HOLD_MS, SIMULATED_SQL_MS, monitor_shared_locks
from tests.test_whatsapp_baileys_sync import account, msg, page  # noqa: F401


def lock_authority_row(db, *, shared=False):
    return db.scalar(select(AuthorityBarrier).where(AuthorityBarrier.code == "authority")
                     .with_for_update(read=shared))


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_short_transaction_allows_work_before_lock_and_after_release(db, monkeypatch, finish):
    table = AuthorityBarrier.__tablename__
    with monitor_shared_locks(db, monkeypatch, table, sql_latency_ms=SIMULATED_SQL_MS,
                             http_response={"fake": True}) as guard:
        # An open transaction and ordinary reads do not count as holding the lock.
        db.scalar(select(AuthorityBarrier))
        Image.new("RGB", (1, 1))
        assert httpx.get("https://fixture.invalid").json() == {"fake": True}
        assert lock_authority_row(db) is not None
        db.scalar(select(AuthorityBarrier))
        getattr(db, finish)()
        assert SIMULATED_SQL_MS <= guard.completed_ms[table] <= MAX_HOLD_MS
        Image.new("RGB", (1, 1))
        assert httpx.get("https://fixture.invalid").json() == {"fake": True}


@pytest.mark.parametrize(("operation", "message"), [
    (lambda: httpx.get("https://fixture.invalid"), "Remote HTTP request"),
    (lambda: Image.new("RGB", (1, 1)), "Image processing"),
    (lambda: cv2.imread("must-not-read.png"), "Image processing"),
])
def test_guard_blocks_slow_operations_even_when_caught(db, monkeypatch, operation, message):
    with pytest.raises(AssertionError, match=message):
        with monitor_shared_locks(db, monkeypatch):
            assert lock_authority_row(db, shared=True) is not None
            with pytest.raises(AssertionError, match=message):
                operation()
            db.rollback()


def test_savepoint_release_does_not_reset_parent_lock_duration(db, monkeypatch):
    with pytest.raises(AssertionError, match=r"shared lock held .* \(limit"):
        with monitor_shared_locks(db, monkeypatch, AuthorityBarrier.__tablename__, sql_latency_ms=MAX_HOLD_MS):
            assert lock_authority_row(db) is not None
            with db.begin_nested():
                db.scalar(select(AuthorityBarrier))
            db.commit()


def test_guard_counts_elapsed_time_without_another_query(db, monkeypatch):
    ticks = iter((0, 0.6))
    monkeypatch.setattr(shared_lock_guard, "perf_counter", lambda: next(ticks))
    with pytest.raises(AssertionError, match=r"shared lock held 600 ms \(limit"):
        with monitor_shared_locks(db, monkeypatch, AuthorityBarrier.__tablename__):
            assert lock_authority_row(db) is not None
            db.rollback()


def test_whatsapp_history_leaves_authorization_lock_short(db, account, monkeypatch, record_property):
    db.autoflush = False
    payloads = [msg(str(index), jid=f"{index}@s.whatsapp.net") for index in range(12)]
    response = page(account, payloads)
    account_uid = account.account_uid
    monkeypatch.setattr(connector_client, "get_settings", lambda: SimpleNamespace(
        WHATSAPP_CONNECTOR_BASE_URL="https://connector.fixture.invalid",
        WHATSAPP_CONNECTOR_API_KEY="", WHATSAPP_CONNECTOR_TIMEOUT_SECONDS=1,
    ))
    table = WhatsAppAccount.__tablename__
    with monitor_shared_locks(db, monkeypatch, table, sql_latency_ms=SIMULATED_SQL_MS,
                             http_response=response) as guard:
        applied, _ = event_sync.pull_changes(db, account_uid, 100)
        db.commit()
    assert applied == len(payloads) == db.query(WhatsAppMessage).count()
    assert [request.url.path for request in guard.http_requests] == ["/internal/v2/changes"]
    record_property("authorization_lock_ms", round(guard.completed_ms[table], 2))
