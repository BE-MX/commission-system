"""Test-only observers for SQL, process locks and slow operations."""
import asyncio
from collections import Counter, deque
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache, wraps
import gc
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
from time import perf_counter, thread_time_ns
from types import BuiltinFunctionType

import cv2
import httpx
import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.engine.cursor import BufferedRowCursorFetchStrategy

MAX_HOLD_MS = 500
GENERAL_HOLD_MS = 5000
PROBE_WALL_LIMIT_MS = 10_000
GENERAL_WALL_LIMIT_MS = 45_000
SIMULATED_SQL_MS = 10
DEBT_PATH = Path(__file__).with_name("shared_lock_debt.json")
RUNTIME_DEBT_PATH = DEBT_PATH.with_name("shared_lock_runtime_debt.json")
SQL_WORDS = re.compile(r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:[^"]|"")*"|\x60[^\x60]*\x60|\w+|[^\s]""", re.S)
ROW_LOCK_WORD = re.compile(r"\b(?:UPDATE|DELETE|SHARE|LOCK)\b", re.I)
LOCK_CLAUSES = (("FOR", "UPDATE"), ("FOR", "SHARE"), ("LOCK", "IN", "SHARE", "MODE"))
SCOPES = threading.local()
GC_CPU = threading.local()
PROCESS_LOCK_NAMES = ("Lock", "RLock", "Semaphore", "BoundedSemaphore")
CURRENT_GUARD = None
CV2_FUNCTIONS = {id(value) for value in vars(cv2).values() if isinstance(value, BuiltinFunctionType)}


def sql_words(sql):
    return [word for word in SQL_WORDS.findall(sql) if not word.startswith(("--", "/*"))]


def row_locks(statement, sql):
    """Return real targets where SQL makes them explicit, plus their lock mode."""
    lock = getattr(statement, "_for_update_arg", None)
    if lock is not None:
        sources = lock.of or statement.get_final_froms()
        # Explicit OF refers to columns or tables. Join leaves are top-level FROMs.
        while any(hasattr(source, "left") and hasattr(source, "right") for source in sources):
            sources = [part for source in sources for part in (
                (source.left, source.right) if hasattr(source, "left") and hasattr(source, "right") else (source,)
            )]
        tables = {getattr(getattr(source, "table", source), "name", None) for source in sources}
        return [(name, "shared" if lock.read else "exclusive") for name in (tables - {None} or {"SQL row"})]
    table = getattr(getattr(statement, "table", None), "name", None)
    if table and (getattr(statement, "is_update", False) or getattr(statement, "is_delete", False)):
        return [(table, "write")]
    # Every raw lock clause contains one of these words. Skip tokenizing the
    # ordinary reads, fixture inserts and schema statements without them.
    if not ROW_LOCK_WORD.search(sql):
        return []
    words = sql_words(sql)
    upper = [word.upper() for word in words]
    if upper[:1] == ["UPDATE"]:
        return [(words[min(1 + (upper[1:2] == ["LOW_PRIORITY"]), len(words) - 1)].strip('`"'), "write")]
    if upper[:2] == ["DELETE", "FROM"] and len(words) > 2:
        return [(words[2].strip('`"'), "write")]
    depth = 0
    targets = []
    for pos, word in enumerate(upper):
        if word == "(":
            depth += 1
        elif word == ")":
            depth -= 1
        elif depth == 0 and word == "FROM" and pos + 1 < len(words):
            targets.append(words[pos + 1].strip('`"'))
        elif depth == 0:
            for clause in LOCK_CLAUSES:
                if tuple(upper[pos:pos + len(clause)]) == clause:
                    rest = words[pos + len(clause):]
                    if rest[:1] and rest[0].upper() == "OF":
                        targets = [name.strip('`"') for name in rest[1:] if name.upper() not in {",", "NOWAIT", "SKIP", "LOCKED"}]
                    mode = "exclusive" if clause == ("FOR", "UPDATE") else "shared"
                    return [(name, mode) for name in targets or ["SQL row"]]
    return []


def named_lock(sql, parameters):
    match = re.match(r"\s*SELECT\s+(GET_LOCK|RELEASE_LOCK)\s*\(\s*('[^']*'|%\(\w+\)s|%s|\?|:\w+)", sql, re.I)
    if not match:
        return None
    action, arg = match.groups()
    if arg.startswith("'"):
        name = arg[1:-1]
    elif isinstance(parameters, dict):
        key = arg[2:-2] if arg.startswith("%(") else arg[1:]
        name = parameters.get(key)
    else:
        name = parameters[0] if parameters else None
    return action.upper(), str(name)


def app_stack(frame=None):
    frame = frame or sys._getframe(1)
    while frame:
        module = frame.f_globals.get("__name__", "")
        if module.startswith("app."):
            yield module.removeprefix("app."), frame.f_code.co_name, frame.f_lineno - frame.f_code.co_firstlineno
        frame = frame.f_back


def lock_site(frame):
    module, function, offset = frame
    return f"{module}:{function}+{offset}"


@cache
def runtime_debt():
    return json.loads(RUNTIME_DEBT_PATH.read_text(encoding="utf-8"))


def execution_owner():
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    return threading.get_ident(), task


def track_gc_cpu(phase, info):
    if phase == "start":
        GC_CPU.started = thread_time_ns()
    elif (started := getattr(GC_CPU, "started", None)) is not None:
        GC_CPU.excluded = getattr(GC_CPU, "excluded", 0) + thread_time_ns() - started
        GC_CPU.started = None


def active_cpu_ns():
    started = getattr(GC_CPU, "started", None)
    now = thread_time_ns() if started is None else started
    return now - getattr(GC_CPU, "excluded", 0)


@contextmanager
def exclude_gc_cpu():
    if track_gc_cpu in gc.callbacks:
        yield
        return
    gc.callbacks.append(track_gc_cpu)
    try:
        yield
    finally:
        gc.callbacks.remove(track_gc_cpu)


@dataclass(slots=True)
class Acquisition:
    wall_start: float
    cpu_start: int | None
    sql_start: int
    site: tuple
    owner: tuple
    depth: int = 1


class SharedLockGuard:
    def __init__(self, budgeted_tables=(), sql_latency_ms=0, *, only_app=False, nodeid=None):
        self.budgeted_tables = set(budgeted_tables)
        self.sql_latency_ms = sql_latency_ms
        self.only_app = only_app
        self.connections = {}
        self.active = {}
        self.completed_ms = {}
        self.completed_cpu_ms = {}
        self.completed_simulated_ms = {}
        self.violations = set()
        self.http_requests = []
        self.image_operations = 0
        self.debt = json.loads(DEBT_PATH.read_text(encoding="utf-8")) if only_app else {}
        self.nodeid = nodeid
        self.known = runtime_debt().get(nodeid, {}).get("calls", {}) if nodeid else {}
        self.hits = Counter()
        self.hits_lock = threading.Lock()

    def allows(self, signature):
        limit = self.known.get(signature)
        if limit is None:
            return False
        with self.hits_lock:
            self.hits[signature] += 1
            return self.hits[signature] <= limit["hits"]

    def before_sql(self, conn, cursor, sql, params, context, many):
        if self.sql_latency_ms and not sql.lstrip().upper().startswith(("SAVEPOINT ", "RELEASE SAVEPOINT ", "ROLLBACK TO ")):
            self.connections[conn] = self.connections.get(conn, 0) + self.sql_latency_ms

    def after_sql(self, conn, cursor, sql, params, context, many):
        command = named_lock(sql, params)
        if command:
            # Observe the real acquisition result without taking a row away from the caller.
            row = cursor.fetchone()
            context.cursor_fetch_strategy = BufferedRowCursorFetchStrategy(
                cursor, context.execution_options, initial_buffer=deque([row] if row is not None else ()),
            )
            if row and row[0] == 1:
                action, name = command
                key = (conn, name, "named")
                if action == "GET_LOCK":
                    self.start(key)
                else:
                    self.finish(key)
            return

        statement = getattr(context.compiled, "statement", None)
        for name, mode in row_locks(statement, sql):
            self.start((conn, name, mode), reentrant=False)

    def start(self, key, *, reentrant=True):
        if key in self.active:
            if reentrant:
                self.active[key].depth += 1
            return
        scope, _, mode = key
        wall_start = perf_counter()
        owner = execution_owner()
        # The default checks judge row locks by operation. A transaction can
        # stay open while its thread prepares an unrelated fixture or database.
        # Explicit probes and synchronous, scoped process locks can use CPU time.
        scoped = not self.only_app or mode in {"process", "file", "named"}
        # An event loop may run other tasks on this thread during an await.
        cpu_start = active_cpu_ns() if scoped and owner[1] is None else None
        self.active[key] = Acquisition(wall_start, cpu_start, self.connections.get(scope, 0),
                                       tuple(app_stack()), owner)

    def finish(self, key):
        state = self.active.get(key)
        if state is None:
            return
        state.depth -= 1
        if state.depth:
            return
        self.active.pop(key)
        scope, name, mode = key
        elapsed_ms = (perf_counter() - state.wall_start) * 1000
        cpu_ms = None
        if state.cpu_start is not None and state.owner == execution_owner():
            cpu_ms = (active_cpu_ns() - state.cpu_start) / 1_000_000
        sql_budget = self.connections.get(scope, 0) - state.sql_start
        strict = name in self.budgeted_tables and mode != "shared"
        cap = MAX_HOLD_MS if strict else GENERAL_HOLD_MS
        if strict or name not in self.budgeted_tables:
            self.completed_ms[name] = max(elapsed_ms, self.completed_ms.get(name, 0))
            if cpu_ms is not None:
                self.completed_cpu_ms[name] = max(cpu_ms, self.completed_cpu_ms.get(name, 0))
            if self.sql_latency_ms:
                self.completed_simulated_ms[name] = max(sql_budget, self.completed_simulated_ms.get(name, 0))
        if not self.only_app or state.site:
            wall_cap = PROBE_WALL_LIMIT_MS if strict else GENERAL_WALL_LIMIT_MS
            # Slow operations are also checked at their call sites. Wall time
            # catches extreme stalls where the owner has little attributable CPU.
            for measured, limit, metric in (
                (cpu_ms, cap, "active thread CPU"),
                (sql_budget, cap, "simulated SQL round trips"),
                (elapsed_ms, wall_cap, "wall-clock backstop"),
            ):
                if measured is not None and measured > limit:
                    self.record("duration", f"{name}: shared lock held {measured:.0f} ms (limit {limit} ms; {metric}).",
                                state.site)

    def end(self, conn):
        for key in list(self.active):
            if key[0] is conn and key[2] != "named":
                self.finish(key)
        if not any(key[0] is conn for key in self.active):
            self.connections.pop(conn, None)

    def check_operation(self, kind, label, frame=None, *, boundary=None):
        if not self.active:
            return
        stack = tuple(app_stack(frame))
        if self.only_app and not stack:
            return
        owner = execution_owner()
        violation = None
        for key, state in tuple(self.active.items()):
            site, holder = state.site, state.owner
            if owner[0] != holder[0] or (owner[1] is not None and holder[1] is not None and owner[1] is not holder[1]):
                continue
            if key[2] == "file":
                fd, device, inode = key[0]
                try:
                    stat = os.fstat(fd)
                except OSError:
                    self.active.pop(key, None)
                    continue
                if (device, inode) != (stat.st_dev, stat.st_ino):
                    self.active.pop(key, None)
                    continue
            if not self.only_app or site:
                detail = f"{label} while holding {key[1]} ({key[2]})."
                if self.nodeid and kind == "image" and site and boundary:
                    signature = f"image|{key[1]}|{key[2]}|{lock_site(site[0])}|{lock_site(stack[0])}|{boundary}"
                    if self.allows(signature):
                        continue
                if self.record(kind, detail, stack, site):
                    violation = detail
        if violation:
            raise AssertionError(violation)

    def record(self, kind, detail, stack, acquisition=()):
        if self.debt and kind != "duration":
            scopes = {f"{module}:{function}" for module, function, _ in (*stack, *acquisition)}
            if any(kind in entry["kinds"] and not scopes.isdisjoint(entry["runtime"]) for entry in self.debt.values()):
                return False
        location = f" [{stack[0][0]}:{stack[0][1]}]" if stack else ""
        self.violations.add(f"{detail}{location} Move this work outside the lock, then recheck current state.")
        return True

    def assert_clean(self):
        assert not self.violations, "\n".join(sorted(self.violations))


class TrackedLock:
    def __init__(self, lock, name):
        self.lock = lock
        self.name = name
        self.key = (self, name, "process")

    def acquire(self, *args, **kwargs):
        acquired = self.lock.acquire(*args, **kwargs)
        guard = getattr(SCOPES, "guard", CURRENT_GUARD)
        if acquired and guard is not None:
            guard.start(self.key)
        return acquired

    def release(self, *args, **kwargs):
        self.lock.release(*args, **kwargs)
        guard = getattr(SCOPES, "guard", CURRENT_GUARD)
        if guard is not None:
            guard.finish(self.key)

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()

    def __getattr__(self, name):
        return getattr(self.lock, name)


def process_factory(original, name):
    if getattr(original, "_ark_tracked_factory", False):
        return original

    @wraps(original)
    def factory(*args, **kwargs):
        module = sys._getframe(1).f_globals.get("__name__", "")
        lock = original(*args, **kwargs)
        if module.startswith("app."):
            return TrackedLock(lock, name)
        return lock
    factory._ark_tracked_factory = True
    return factory


def loopback(host):
    if host in ("localhost", None):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except (TypeError, ValueError):
        return False


@contextmanager
def instrument(guard, monkeypatch, engine=Engine, http_response=None):
    global CURRENT_GUARD
    previous = getattr(SCOPES, "guard", None)
    previous_current = CURRENT_GUARD
    if guard.only_app:
        CURRENT_GUARD = guard
    SCOPES.guard = guard

    def inspect_http(request):
        # ASGI in-process test clients exercise the app without doing network I/O.
        if request.url.scheme in ("http", "https"):
            guard.check_operation("remote", "Remote HTTP request")
            guard.http_requests.append(request)

    def sync_send(original):
        @wraps(original)
        def send(client, request, *args, **kwargs):
            if type(client).__module__ != "starlette.testclient":
                inspect_http(request)
                if http_response is not None and request.url.host.endswith(".invalid"):
                    return httpx.Response(200, json=http_response, request=request)
            return original(client, request, *args, **kwargs)
        return send

    def async_send(original):
        @wraps(original)
        async def send(client, request, *args, **kwargs):
            if not isinstance(client._transport, httpx.ASGITransport):
                inspect_http(request)
            return await original(client, request, *args, **kwargs)
        return send

    def socket_boundary(original, *, dns=False):
        @wraps(original)
        def checked(first, *args, **kwargs):
            address = first if dns else args[-1]
            host = address[0] if isinstance(address, tuple) else address
            if not loopback(host) and (dns or first.family in (socket.AF_INET, socket.AF_INET6)):
                guard.check_operation("remote", "Remote socket operation")
                if http_response is not None or os.environ.get("ARK_LOCK_TEST_OFFLINE") == "1":
                    raise AssertionError("Use a fake remote response in this isolated regression.")
            return original(first, *args, **kwargs)
        return checked

    def process_boundary(original):
        @wraps(original)
        def checked(*args, **kwargs):
            guard.check_operation("process", "Subprocess launch")
            return original(*args, **kwargs)
        return checked

    def file_boundary(original, unlock_flag, is_unlock):
        @wraps(original)
        def checked(fd, mode, *args):
            value = original(fd, mode, *args)
            stat = os.fstat(fd)
            key = ((fd, stat.st_dev, stat.st_ino), f"file descriptor {fd}", "file")
            if is_unlock(mode, unlock_flag):
                guard.finish(key)
            else:
                guard.start(key)
            return value
        return checked

    # Profiling sees Python and OpenCV functions even if imported under an alias.
    # The callbacks run before the image operation, but defer failure to teardown
    # because raising from a profiler disables it for the rest of the thread.
    previous_profile = sys.getprofile()
    previous_thread_profile = threading.getprofile()

    def image_frame(frame):
        module = frame.f_globals.get("__name__", "")
        name = frame.f_code.co_name
        return (module.startswith(("PIL.Image", "pypdfium2")) or
                module == "qrcode.main" and name == "make_image" or
                module.startswith("playwright.") and name in {"screenshot", "pdf"}) and not (
            name.startswith("_") or name in {"close", "getbands", "isImageType", "getbbox", "getpixel"})

    def profile(frame, action, target):
        if previous_profile is not None:
            previous_profile(frame, action, target)
        if guard.only_app and not guard.active:
            return
        if action == "call":
            module = frame.f_globals.get("__name__", "")
            if not module.startswith(("PIL.Image", "pypdfium2", "qrcode.", "playwright.")) or not image_frame(frame):
                return
            # Count the image operation at the application boundary. Pillow may
            # load plugins or call different internal helpers on a cold worker.
            ancestor = frame.f_back
            while ancestor and not ancestor.f_globals.get("__name__", "").startswith("app."):
                if image_frame(ancestor):
                    return
                ancestor = ancestor.f_back
            boundary = module + "." + frame.f_code.co_name
        elif action == "c_call" and id(target) in CV2_FUNCTIONS:
            boundary = f"{target.__module__}.{target.__name__}"
        else:
            return
        guard.image_operations += 1
        try:
            guard.check_operation("image", "Image processing", frame, boundary=boundary)
        except AssertionError:
            # The scope always fails on recorded violations even if a caller catches errors.
            return

    listeners = (
        ("after_cursor_execute", guard.after_sql), ("commit", guard.end), ("rollback", guard.end),
    )
    if guard.sql_latency_ms:
        listeners += (("before_cursor_execute", guard.before_sql),)
    with exclude_gc_cpu(), monkeypatch.context() as patches:
        patches.setattr(httpx.Client, "send", sync_send(httpx.Client.send))
        patches.setattr(httpx.AsyncClient, "send", async_send(httpx.AsyncClient.send))
        for name in ("connect", "connect_ex", "sendto"):
            patches.setattr(socket.socket, name, socket_boundary(getattr(socket.socket, name)))
        patches.setattr(socket, "getaddrinfo", socket_boundary(socket.getaddrinfo, dns=True))
        patches.setattr(subprocess.Popen, "__init__", process_boundary(subprocess.Popen.__init__))
        if os.name == "nt":
            import msvcrt
            patches.setattr(msvcrt, "locking", file_boundary(msvcrt.locking, msvcrt.LK_UNLCK, lambda mode, flag: mode == flag))
        else:
            import fcntl
            patches.setattr(fcntl, "flock", file_boundary(fcntl.flock, fcntl.LOCK_UN, lambda mode, flag: mode & flag))
        for name in PROCESS_LOCK_NAMES:
            patches.setattr(threading, name, process_factory(getattr(threading, name), name))
        for name, listener in listeners:
            event.listen(engine, name, listener)
        sys.setprofile(profile)
        threading.setprofile(profile)
        try:
            yield guard
        finally:
            sys.setprofile(previous_profile)
            threading.setprofile(previous_thread_profile)
            for name, listener in listeners:
                event.remove(engine, name, listener)
            if previous is None:
                del SCOPES.guard
            else:
                SCOPES.guard = previous
            CURRENT_GUARD = previous_current


@contextmanager
def monitor_shared_locks(db, monkeypatch, *budgeted_tables, sql_latency_ms=0, http_response=None):
    guard = SharedLockGuard(budgeted_tables, sql_latency_ms)
    with instrument(guard, monkeypatch, db.get_bind(), http_response):
        try:
            yield guard
        finally:
            guard.assert_clean()
            if guard.active:
                active = ", ".join(sorted({f"{name} ({mode})" for _, name, mode in guard.active}))
                raise AssertionError(f"Detected locks still held when leaving the shared-lock probe: {active}. "
                                     "End the transaction or release the lock inside the probe.")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    if item.get_closest_marker("shared_lock_probe"):
        yield
        return
    # Enable before fixtures, keep active through teardown, and report through pytest.
    with pytest.MonkeyPatch.context() as patches:
        guard = SharedLockGuard(only_app=True, nodeid=item.nodeid)
        item.stash[GUARD_KEY] = guard
        with instrument(guard, patches):
            yield


GUARD_KEY = pytest.StashKey()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    guard = item.stash.get(GUARD_KEY, None)
    if report.when == "teardown" and guard is not None and guard.violations:
        report.outcome = "failed"
        report.longrepr = "\n".join(sorted(guard.violations))


def pytest_configure(config):
    # Wrap factories before app modules at collection time allocate global locks.
    patches = pytest.MonkeyPatch()
    for name in PROCESS_LOCK_NAMES:
        patches.setattr(threading, name, process_factory(getattr(threading, name), name))
    config.add_cleanup(patches.undo)
