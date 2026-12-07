"""Observe transaction locks on a fixture engine, including SQLite's omitted FOR UPDATE."""

from contextlib import contextmanager
from functools import wraps
import re
import socket
from time import perf_counter

import cv2
import httpx
from PIL import Image, ImageFile, ImageOps
from sqlalchemy import event


MAX_HOLD_MS = 500
SIMULATED_SQL_MS = 10


class SharedLockGuard:
    def __init__(self, budgeted_tables, sql_latency_ms):
        self.budgeted_tables = set(budgeted_tables)
        self.sql_latency_ms = sql_latency_ms
        self.sql_ms = 0
        self.active = {}
        self.exclusive = {}
        self.completed_ms = {}
        self.violations = set()
        self.http_requests = []
        self.image_operations = 0

    def before_sql(self, conn, cursor, sql, params, context, many):
        self.sql_ms += self.sql_latency_ms

    def after_sql(self, conn, cursor, sql, params, context, many):
        statement = getattr(context.compiled, "statement", None)
        # SQLite drops the clause from rendered SQL, but the compiled statement retains it.
        lock = getattr(statement, "_for_update_arg", None)
        if lock is not None:
            label = "shared" if lock.read else "exclusive"
            self.active.setdefault(conn, set()).add(f"{label} row lock")
            if not lock.read:
                for table in self.budgeted_tables:
                    if re.search(rf"\b{re.escape(table)}\b", sql, re.IGNORECASE):
                        self.start(conn, table)
        elif context.isupdate or context.isdelete:
            # A write can upgrade a previously shared lock (WhatsApp history sync).
            table = getattr(getattr(statement, "table", None), "name", None)
            if table in self.budgeted_tables:
                self.start(conn, table)

    def start(self, conn, table):
        self.active.setdefault(conn, set()).add(table)
        self.exclusive.setdefault(conn, {}).setdefault(table, (self.sql_ms, perf_counter()))

    def end(self, conn):
        self.active.pop(conn, None)
        for table, (sql_start, started) in self.exclusive.pop(conn, {}).items():
            elapsed = self.sql_ms - sql_start + (perf_counter() - started) * 1000
            self.completed_ms[table] = max(elapsed, self.completed_ms.get(table, 0))
            if elapsed > MAX_HOLD_MS:
                self.violations.add(
                    f"{table}: shared lock held {elapsed:.0f} ms (limit {MAX_HOLD_MS} ms). "
                    "Batch database work or move it before taking the lock, then recheck current state."
                )

    def check_operation(self, operation):
        locks = sorted({name for names in self.active.values() for name in names})
        if locks:
            message = (f"{operation} while holding {', '.join(locks)}. "
                       "Release the transaction lock before this work, then reacquire and recheck before writing.")
            self.violations.add(message)
            raise AssertionError(message)

    def deny_network(self, *args, **kwargs):
        self.check_operation("Remote connection")
        raise AssertionError("Shared-lock tests require a fake remote response.")

    def watch_image(self, original):
        @wraps(original)
        def checked(*args, **kwargs):
            self.image_operations += 1
            self.check_operation("Image processing")
            return original(*args, **kwargs)
        return checked

    def assert_clean(self):
        assert not self.violations, "\n".join(sorted(self.violations))


@contextmanager
def monitor_shared_locks(db, monkeypatch, *budgeted_tables, sql_latency_ms=0, http_response=None):
    guard = SharedLockGuard(budgeted_tables, sql_latency_ms)
    engine = db.get_bind()

    def remote_request(transport, request):
        guard.check_operation("Remote HTTP request")
        guard.http_requests.append(request)
        assert http_response is not None, "Shared-lock tests require a fake HTTP response."
        return httpx.Response(200, json=http_response, request=request)

    async def remote_async_request(transport, request):
        return remote_request(transport, request)

    listeners = (
        ("before_cursor_execute", guard.before_sql),
        ("after_cursor_execute", guard.after_sql),
        ("commit", guard.end), ("rollback", guard.end),
    )
    with monkeypatch.context() as patches:
        patches.setattr(httpx.HTTPTransport, "handle_request", remote_request)
        patches.setattr(httpx.AsyncHTTPTransport, "handle_async_request", remote_async_request)
        for name in ("connect", "connect_ex", "sendto"):
            patches.setattr(socket.socket, name, guard.deny_network)
        patches.setattr(socket, "getaddrinfo", guard.deny_network)
        for owner, names in (
            (Image, ("open", "new", "fromarray", "frombytes", "frombuffer")),
            (ImageOps, ("exif_transpose",)),
            (Image.Image, ("convert", "crop", "filter", "load", "resize", "rotate", "save", "thumbnail", "transform")),
            (ImageFile.ImageFile, ("load",)),
            (cv2, ("imread", "imdecode", "imwrite", "imencode", "resize", "cvtColor")),
        ):
            for name in names:
                patches.setattr(owner, name, guard.watch_image(getattr(owner, name)))
        for name, listener in listeners:
            event.listen(engine, name, listener)
        try:
            yield guard
        finally:
            for name, listener in listeners:
                event.remove(engine, name, listener)
            # Keep failures visible even if application code caught an operation error.
            guard.assert_clean()
            assert not guard.active, "Finish the outer transaction before leaving the shared-lock check."
