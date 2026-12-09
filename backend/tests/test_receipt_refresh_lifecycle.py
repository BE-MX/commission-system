"""Synthetic stalls explain why an empty DB lease is not executor completion."""
import asyncio
import copy
from datetime import datetime, timezone
import logging
from threading import Event, RLock
from types import SimpleNamespace

import pytest
from apscheduler.events import EVENT_JOB_ERROR
from apscheduler.executors.asyncio import AsyncIOExecutor
from apscheduler.executors.base import MaxInstancesReachedError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.receipt import receipt_index, scheduler
from app.receipt.models import ReceiptIndexState
from tests.test_invoice_list_projection import remote_row, snapshot


@pytest.mark.parametrize("stage", ["before_lease", "release_commit", "session_close", "executor_log"])
def test_empty_lease_does_not_allow_reentry_until_execution_finishes(tmp_path, monkeypatch, stage):
    engine = create_engine(f"sqlite:///{tmp_path / 'lifecycle.sqlite'}")
    ReceiptIndexState.__table__.create(engine)
    with Session(engine) as seed:
        snapshot(seed, [remote_row("1", "a", "50", 1)], age=180)
        old = copy.deepcopy(seed.get(ReceiptIndexState, receipt_index._source()).snapshot)
        seed.commit()

    entered, release = Event(), Event()
    waits, work = [], []
    def stall(at):
        if stage == at and not waits:
            waits.append(at)
            entered.set()
            assert release.wait(10), "Synthetic stall must be released by the test"

    class SessionBoundary:
        def __init__(self):
            self.db = Session(engine)
            self.commits = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            stall("session_close")
            self.db.close()

        def __getattr__(self, name):
            return getattr(self.db, name)

        def scalar(self, *args, **kwargs):
            stall("before_lease")
            return self.db.scalar(*args, **kwargs)

        def commit(self):
            self.db.commit()
            self.commits += 1
            # First commit acquires the lease. On failure the second releases
            # it: model a server-applied COMMIT whose caller has not returned.
            if self.commits == 2:
                stall("release_commit")

    def fail_refresh(*args, **kwargs):
        work.append("attempted")
        raise RuntimeError("synthetic provider failure")

    monkeypatch.setattr(scheduler, "refresh_session", SessionBoundary)
    monkeypatch.setattr(scheduler, "get_settings", lambda: SimpleNamespace(OKKI_CLIENT_ID="synthetic"))
    monkeypatch.setattr(receipt_index, "_refresh", fail_refresh)

    class CompletionLog(logging.Handler):
        def emit(self, record):
            if record.msg == 'Job "%s" raised an exception':
                stall("executor_log")

    handler = CompletionLog()
    log = logging.getLogger("apscheduler.executors.default")
    log.addHandler(handler)

    async def scenario():
        events = []
        owner = SimpleNamespace(_eventloop=asyncio.get_running_loop(), _create_lock=RLock,
                                _dispatch_event=events.append)
        executor = AsyncIOExecutor()
        executor.start(owner, "default")
        job = SimpleNamespace(id="receipt_index_refresh", max_instances=1,
                              func=scheduler.refresh_receipt_index, args=(), kwargs={},
                              misfire_grace_time=None, _jobstore_alias="default")
        planned = datetime(2026, 12, 8, 1, 46, 15, tzinfo=timezone.utc)
        try:
            executor.submit_job(job, [planned])
            async with asyncio.timeout(5):
                while not entered.is_set():
                    await asyncio.sleep(0.005)
            with Session(engine) as observer:
                row = observer.get(ReceiptIndexState, receipt_index._source())
                assert row.lease_token is None and row.lease_until is None
                assert row.snapshot == old
            assert executor._instances[job.id] == 1
            assert events == []
            with pytest.raises(MaxInstancesReachedError):
                executor.submit_job(job, [planned])
            assert len(work) == (0 if stage == "before_lease" else 1)
        finally:
            release.set()
            # Do not cancel a future and mistake cancellation for thread exit.
            async with asyncio.timeout(5):
                while executor._pending_futures:
                    await asyncio.sleep(0.005)
        assert executor._instances.get(job.id, 0) == 0
        assert len(events) == 1 and events[0].code == EVENT_JOB_ERROR
        # Only a genuinely finished old call permits a new attempt.
        executor.submit_job(job, [planned])
        async with asyncio.timeout(5):
            while executor._pending_futures:
                await asyncio.sleep(0.005)
        assert len(events) == 2 and len(work) == 2
        assert all(event.code == EVENT_JOB_ERROR for event in events)
        executor.shutdown()

    try:
        asyncio.run(scenario())
    finally:
        release.set()
        log.removeHandler(handler)
        engine.dispose()
