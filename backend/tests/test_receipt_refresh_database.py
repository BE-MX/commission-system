"""Real scheduler + PyMySQL timeouts, without remote credentials or services."""
import asyncio
import importlib.util
import sys
from datetime import datetime, timezone
import time
import traceback
from types import SimpleNamespace
from unittest.mock import Mock

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MAX_INSTANCES
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import pymysql
import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core import database
from app.receipt import receipt_index, refresh_database, scheduler
from app.receipt.models import ReceiptIndexState
from tests.receipt_mysql_stub import MySQLPeer


@pytest.fixture
def refresh_enabled(monkeypatch):
    monkeypatch.setattr(scheduler, "get_settings", lambda: SimpleNamespace(OKKI_CLIENT_ID="synthetic"))


def _pristine_pymysql_connect():
    """Load PyMySQL's original Connection.connect from source, untouched by test guards."""
    spec = importlib.util.spec_from_file_location('pymysql._receipt_test_pristine', pymysql.connections.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Connection.connect


@pytest.fixture
def loopback_pymysql(monkeypatch):
    """Undo the portal suite's process-wide MySQL guard for these loopback-only tests.

    tests/portal/conftest.py replaces pymysql.connect and adds an Engine-wide do_connect
    listener at import time; in a mixed full run that leaks into this file. Every engine
    here targets 127.0.0.1 (port 1 or a local MySQLPeer), so the guard is lifted only for
    the duration of each test and restored afterwards.
    """
    connection = pymysql.connections.Connection
    if pymysql.connect is not connection:
        monkeypatch.setattr(pymysql, 'connect', connection)
        monkeypatch.setattr(connection, 'connect', _pristine_pymysql_connect())
    guards = [
        fn for module in list(sys.modules.values())
        if (fn := getattr(module, '_isolated_connections', None)) is not None
        and getattr(module, '_deny_mysql', None) is not None
        and event.contains(Engine, 'do_connect', fn)
    ]
    for fn in guards:
        event.remove(Engine, 'do_connect', fn)
    try:
        yield
    finally:
        for fn in guards:
            event.listen(Engine, 'do_connect', fn)


def test_lease_probe_never_selects_snapshot(db, monkeypatch):
    db.add(ReceiptIndexState(source=receipt_index._source(), snapshot={'large': 'x' * 100000},
                            lease_token='other', lease_until=datetime(2099, 1, 1)))
    db.commit()
    statements = []
    def capture(conn, cursor, statement, *args):
        statements.append(statement)
    event.listen(db.get_bind(), 'before_cursor_execute', capture)
    try:
        assert receipt_index.refresh_background(db) is False
        assert 'SELECT' in statements[0]
        assert '.source' in statements[0]
        assert all('snapshot' not in statement for statement in statements)
    finally:
        event.remove(db.get_bind(), 'before_cursor_execute', capture)


def test_refresh_engine_is_separate_and_bounds_every_driver_connection(loopback_pymysql):
    engine = refresh_database._create_engine('mysql+pymysql://isolated:synthetic@127.0.0.1:1/isolated')
    captured = {}
    def capture(dialect, record, args, kwargs):
        captured.update(kwargs)
        raise RuntimeError('stop before any network')
    event.listen(engine, 'do_connect', capture)
    try:
        with pytest.raises(RuntimeError, match='stop before any network'):
            engine.connect()
        assert engine is not database.engine
        assert isinstance(engine.pool, NullPool)
        assert captured['connect_timeout'] == 5
        assert captured['read_timeout'] == captured['write_timeout'] == 15
        assert engine.hide_parameters is True
        assert scheduler.SessionLocal is database.SessionLocal
    finally:
        engine.dispose()


@pytest.mark.parametrize('stage', ['create', 'enter', 'rollback', 'close'])
def test_all_session_boundary_failures_are_sanitized(refresh_enabled, monkeypatch, capsys, caplog, stage):
    secret = 'synthetic-sensitive-driver-payload'
    context = Mock()
    context.__enter__ = Mock(return_value=context)
    context.__exit__ = Mock(return_value=False)
    factory = Mock(return_value=context)
    {'create': factory, 'enter': context.__enter__, 'rollback': context.rollback,
     'close': context.__exit__}[stage].side_effect = ValueError(secret)
    monkeypatch.setattr(scheduler, 'refresh_session', factory)
    monkeypatch.setattr(receipt_index, 'refresh_background', Mock(side_effect=RuntimeError(secret)))
    with pytest.raises(RuntimeError) as error:
        scheduler.refresh_receipt_index()
    assert 'ValueError' in str(error.value)
    assert secret not in ''.join(traceback.format_exception(error.value))
    assert secret not in capsys.readouterr().out + caplog.text


@pytest.mark.parametrize('stage', ['handshake', 'row', 'commit', 'rollback', 'close', 'write'])
def test_socket_stall_releases_real_executor_slot_and_next_run_succeeds(refresh_enabled, loopback_pymysql, monkeypatch, stage, caplog):
    # Production values remain 5/15/15; short values make socket faults testable.
    for name in ['CONNECT_TIMEOUT_SECONDS', 'READ_TIMEOUT_SECONDS', 'WRITE_TIMEOUT_SECONDS']:
        monkeypatch.setattr(refresh_database, name, 0.4)
    with MySQLPeer('rollback' if stage == 'close' else stage) as peer:
        engine = refresh_database._create_engine(
            f'mysql+pymysql://isolated:synthetic@127.0.0.1:{peer.address[1]}/isolated')
        connections, attempts = [], []
        event.listen(engine, 'connect', lambda conn, record: connections.append(conn))
        monkeypatch.setattr(scheduler, 'refresh_session', lambda: Session(engine))
        def work(db):
            attempts.append(time.monotonic())
            db.execute(text("SELECT 'receipt-probe'"))
            if len(attempts) == 1:
                if stage == 'write':
                    db.execute(text('SELECT 1 /*' + 'x' * (32 * 1024 * 1024) + '*/'))
                if stage == 'close':
                    return
                if stage == 'rollback':
                    db.rollback()
            db.commit()
        monkeypatch.setattr(receipt_index, 'refresh_background', work)

        async def scenario():
            events = []
            timer = AsyncIOScheduler(event_loop=asyncio.get_running_loop(), timezone=timezone.utc)
            def observe(event):
                events.append(event)
                if event.code in (EVENT_JOB_ERROR, EVENT_JOB_EXECUTED):
                    timer.pause_job('receipt_index_refresh')
            timer.add_listener(observe, EVENT_JOB_ERROR | EVENT_JOB_EXECUTED | EVENT_JOB_MAX_INSTANCES)
            job = timer.add_job(scheduler.refresh_receipt_index, 'interval', seconds=0.08,
                                id='receipt_index_refresh', max_instances=1, coalesce=True,
                                misfire_grace_time=None)
            timer.start()
            executor = timer._executors['default']
            try:
                async with asyncio.timeout(5):
                    while not peer.entered.is_set():
                        await asyncio.sleep(0.002)
                assert executor._instances[job.id] == 1
                async with asyncio.timeout(5):
                    while not any(event.code == EVENT_JOB_ERROR for event in events):
                        await asyncio.sleep(0.002)
                assert any(event.code == EVENT_JOB_MAX_INSTANCES for event in events)
                completed = [event for event in events if event.code != EVENT_JOB_MAX_INSTANCES]
                assert len(completed) == 1 and completed[0].code == EVENT_JOB_ERROR
                assert executor._instances.get(job.id, 0) == 0
                assert 0.3 <= time.monotonic() - attempts[0] < 5
                assert all(conn._sock is None for conn in connections)
                old_count = len(peer.connections)
                timer.resume_job(job.id)
                async with asyncio.timeout(5):
                    while not any(event.code == EVENT_JOB_EXECUTED for event in events):
                        await asyncio.sleep(0.002)
                assert events[-1].code == EVENT_JOB_EXECUTED
                assert len(attempts) == 2
                assert len(peer.connections) > old_count
                assert executor._instances.get(job.id, 0) == 0
                assert all(conn._sock is None for conn in connections)
                print(f'{stage}: timeout, slot released, next run succeeded; '
                      f'connections={len(peer.connections)}')
            finally:
                timer.shutdown(wait=True)
                await asyncio.sleep(0)
        try:
            asyncio.run(scenario())
        finally:
            engine.dispose()
        assert 'synthetic@' not in caplog.text
