import asyncio
import queue
import threading
from types import SimpleNamespace

import cv2
import httpx
import numpy as np
from PIL import Image
from PIL.Image import new as imported_image_new
import pytest
from sqlalchemy import literal, select, text

from app.mini import wx_client
from app.portal.identity_models import AuthorityBarrier
from app.whatsapp import connector_client, event_sync
from app.whatsapp.models import WhatsAppAccount, WhatsAppMessage
from tests import shared_lock_guard
from tests.shared_lock_guard import GENERAL_HOLD_MS, MAX_HOLD_MS, SIMULATED_SQL_MS, monitor_shared_locks, row_locks
from tests.test_whatsapp_baileys_sync import account, msg, page  # noqa: F401


pytestmark = pytest.mark.shared_lock_probe


def test_runtime_debt_rejects_new_sites_and_bounds_known_ones(monkeypatch):
    nodeid = "tests/test_existing.py::test_render"
    key = (object(), "ark_example", "exclusive")
    acquire = [("example", "lock", 2)]
    render = [("example", "render", 3)]
    image = "image|ark_example|exclusive|example:lock+2|example:render+3|PIL.Image.open"
    duration = "duration|ark_example|exclusive|example:lock+2"
    monkeypatch.setattr(shared_lock_guard, "runtime_debt", lambda: {nodeid: {"calls": {
        image: {"hits": 1}, duration: {"hits": 3, "max_ms": 8000},
    }}})
    guard = shared_lock_guard.SharedLockGuard(only_app=True, nodeid=nodeid)
    monkeypatch.setattr(shared_lock_guard, "app_stack", lambda frame=None: acquire)
    guard.start(key)
    monkeypatch.setattr(shared_lock_guard, "app_stack", lambda frame=None: render)
    guard.check_operation("image", "Image processing", boundary="PIL.Image.open")
    for boundary in ("PIL.Image.save", "PIL.Image.open"):
        with pytest.raises(AssertionError, match="Image processing"):
            guard.check_operation("image", "Image processing", boundary=boundary)
    monkeypatch.setattr(shared_lock_guard, "app_stack", lambda frame=None: [("example", "render", 4)])
    with pytest.raises(AssertionError, match="Image processing"):
        guard.check_operation("image", "Image processing", boundary="PIL.Image.open")
    assert guard.allows(duration, 8000)
    assert not guard.allows(duration, 8001)
    assert not guard.allows(duration.replace("+2", "+3"), 7000)
    other = shared_lock_guard.SharedLockGuard(only_app=True, nodeid=nodeid + "_new")
    assert not other.allows(image)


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
        assert 0 <= guard.completed_ms[table] <= MAX_HOLD_MS
        assert guard.completed_simulated_ms[table] == SIMULATED_SQL_MS
        Image.new("RGB", (1, 1))
        assert httpx.get("https://fixture.invalid").json() == {"fake": True}


@pytest.mark.parametrize(("operation", "message"), [
    (lambda: httpx.get("https://fixture.invalid"), "Remote HTTP request"),
    (lambda: httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
     .get("https://fixture.invalid"), "Remote HTTP request"),
    (lambda: imported_image_new("RGB", (1, 1)), "Image processing"),
    (lambda: cv2.GaussianBlur(np.zeros((5, 5)), (3, 3), 0), "Image processing"),
])
def test_guard_blocks_slow_operations_even_when_caught(db, monkeypatch, operation, message):
    with pytest.raises(AssertionError, match=message):
        with monitor_shared_locks(db, monkeypatch):
            assert lock_authority_row(db, shared=True) is not None
            try:
                operation()
            except AssertionError as error:
                assert message in str(error)
            db.rollback()


def test_savepoint_release_does_not_reset_parent_lock_duration(db, monkeypatch):
    with pytest.raises(AssertionError, match=r"shared lock held .* \(limit"):
        with monitor_shared_locks(db, monkeypatch, AuthorityBarrier.__tablename__, sql_latency_ms=MAX_HOLD_MS):
            assert lock_authority_row(db) is not None
            with db.begin_nested():
                db.scalar(select(AuthorityBarrier))
                db.scalar(select(AuthorityBarrier))
            db.commit()


@pytest.mark.parametrize("sql_latency_ms", [0, SIMULATED_SQL_MS])
def test_guard_counts_elapsed_time_without_another_query(db, monkeypatch, sql_latency_ms):
    ticks = iter((0, 0.6))
    monkeypatch.setattr(shared_lock_guard, "perf_counter", lambda: next(ticks))
    with pytest.raises(AssertionError, match=r"shared lock held 600 ms \(limit 500 ms; elapsed time"):
        with monitor_shared_locks(db, monkeypatch, AuthorityBarrier.__tablename__, sql_latency_ms=sql_latency_ms):
            assert lock_authority_row(db) is not None
            db.rollback()


def test_short_elapsed_time_and_simulated_budget_are_not_added(db, monkeypatch):
    ticks = iter((0, 0.3))
    monkeypatch.setattr(shared_lock_guard, "perf_counter", lambda: next(ticks))
    table = AuthorityBarrier.__tablename__
    with monitor_shared_locks(db, monkeypatch, table, sql_latency_ms=300) as guard:
        assert lock_authority_row(db) is not None
        db.scalar(select(literal(1)))
        db.commit()
    assert guard.completed_ms[table] == pytest.approx(300)
    assert guard.completed_simulated_ms[table] == 300


def test_guard_fails_if_scope_ends_with_an_active_lock(db, monkeypatch):
    try:
        with pytest.raises(AssertionError, match="locks still held.*auth_barriers"):
            with monitor_shared_locks(db, monkeypatch, AuthorityBarrier.__tablename__):
                assert lock_authority_row(db) is not None
    finally:
        db.rollback()


def test_guard_reports_caught_violation_when_business_code_raises(db, monkeypatch):
    with pytest.raises(AssertionError, match="Remote HTTP request"):
        with monitor_shared_locks(db, monkeypatch):
            assert lock_authority_row(db, shared=True) is not None
            try:
                httpx.get("https://fixture.invalid")
            except AssertionError:
                db.rollback()
                raise ValueError("business error after the remote call")


def test_standard_library_lock_is_not_tracked_or_reported(db, monkeypatch):
    configured_factory = threading.Lock
    with monitor_shared_locks(db, monkeypatch, http_response={"ok": True}) as guard:
        work_queue = queue.Queue()
        assert not isinstance(work_queue.mutex, shared_lock_guard.TrackedLock)
        assert threading.Lock is configured_factory
        with work_queue.mutex:
            assert not guard.active
            assert httpx.get("https://fixture.invalid").json() == {"ok": True}


def test_native_write_and_unregistered_thread_lock_block_work(db, monkeypatch):
    thread_lock = wx_client._token_lock
    for acquire in (
        lambda: db.execute(text("UPDATE ark_order_portal_auth_barriers SET version = version + 1")),
        lambda: thread_lock.acquire(),
    ):
        with pytest.raises(AssertionError, match="Image processing"):
            with monitor_shared_locks(db, monkeypatch):
                acquire()
                imported_image_new("RGB", (1, 1))
                if thread_lock.locked():
                    thread_lock.release()
                db.rollback()


def test_named_sql_lock_uses_result_and_survives_rollback(db, monkeypatch):
    with db.get_bind().connect() as connection, monitor_shared_locks(db, monkeypatch, http_response={"ok": True}) as guard:
        native = connection.connection.driver_connection
        native.create_function("GET_LOCK", 2, lambda name, timeout: int(name == "busy"))
        native.create_function("RELEASE_LOCK", 1, lambda name: 1)
        assert connection.scalar(text("SELECT GET_LOCK(:key, 0)"), {"key": "failed"}) == 0
        assert httpx.get("https://fixture.invalid").json() == {"ok": True}
        assert connection.scalar(text("SELECT GET_LOCK(:key, 0)"), {"key": "busy"}) == 1
        connection.rollback()
        assert any(key[1] == "busy" for key in guard.active)
        assert connection.scalar(text("SELECT RELEASE_LOCK(:key)"), {"key": "busy"}) == 1
        assert httpx.get("https://fixture.invalid").json() == {"ok": True}
        connection.rollback()


def test_raw_and_compiled_lock_targets_exclude_subquery():
    assert row_locks(None, "SELECT id FROM item WHERE id IN (SELECT id FROM barrier) FOR SHARE") == [
        ("item", "shared"),
    ]
    assert row_locks(None, "SELECT id FROM item FOR UPDATE") == [("item", "exclusive")]
    assert row_locks(None, "SELECT id FROM item FOR /* inline comment */ SHARE") == [("item", "shared")]
    assert row_locks(None, "SELECT id FROM item LOCK IN SHARE MODE") == [("item", "shared")]
    assert row_locks(None, "/* comment */ DELETE FROM item WHERE id = 1") == [("item", "write")]
    assert row_locks(None, "SELECT id FROM item WHERE id = 1") == []
    other = WhatsAppAccount.__table__
    stmt = select(other).where(other.c.id == select(AuthorityBarrier.version).scalar_subquery()).with_for_update(of=other)
    assert row_locks(stmt, str(stmt)) == [(other.name, "exclusive")]


def test_unregistered_shared_lock_has_general_duration_limit(db, monkeypatch):
    with pytest.raises(AssertionError, match=rf"limit {GENERAL_HOLD_MS} ms"):
        with monitor_shared_locks(db, monkeypatch, sql_latency_ms=GENERAL_HOLD_MS + 1):
            lock_authority_row(db, shared=True)
            db.scalar(select(literal(1)))
            db.rollback()


def test_unlocked_asyncio_loop_and_mock_transport_are_allowed(db, monkeypatch):
    async def pull():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200))) as client:
            return await client.get("https://fixture.invalid")

    with monitor_shared_locks(db, monkeypatch):
        assert asyncio.run(pull()).status_code == 200


def test_separate_async_task_can_do_work_while_another_holds_lock(db, monkeypatch):
    async def pull():
        return httpx.get("https://fixture.invalid").json()

    async def run():
        lock_authority_row(db)
        assert await asyncio.create_task(pull()) == {"ok": True}
        db.rollback()

    with monitor_shared_locks(db, monkeypatch, http_response={"ok": True}):
        asyncio.run(run())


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
    record_property("authorization_simulated_sql_ms", guard.completed_simulated_ms[table])
