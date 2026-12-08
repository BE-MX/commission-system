"""Sample deployed Ark handlers from a temporary, read-only Beijing process."""

import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from time import sleep, time

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from api import add_case_args, cases, summarize, write_json
from internal import cache_metrics, capture, measure_app, read_only_mysql, request_metrics


BACKEND = Path('/home/ubuntu/commission-system/backend')
UNSAFE_SELECT = re.compile(r'\b(FOR\s+(UPDATE|SHARE)|LOCK\s+IN\s+SHARE\s+MODE|INTO\s+(OUTFILE|DUMPFILE)|GET_LOCK\s*\()', re.I)


def command(*args):
    return subprocess.check_output(args, cwd=BACKEND, text=True, timeout=10).strip()


def runtime():
    properties = dict(line.split('=', 1) for line in command(
        'systemctl', 'show', 'ark-backend', '-p', 'MainPID', '-p', 'User', '-p', 'WorkingDirectory', '-p', 'ActiveState'
    ).splitlines())
    if (properties['ActiveState'], properties['User'], properties['WorkingDirectory']) != ('active', 'ubuntu', str(BACKEND)):
        raise RuntimeError('unexpected Beijing runtime')
    proc = Path('/proc') / properties['MainPID']
    ticks = int((proc / 'stat').read_text().rsplit(')', 1)[1].split()[19])
    started = int(re.search(r'(?m)^btime (\d+)$', Path('/proc/stat').read_text())[1]) + ticks / os.sysconf('SC_CLK_TCK')
    if any((BACKEND / name).stat().st_mtime > started for name in ('.env', 'app/core/config.py')):
        raise RuntimeError('configuration changed after service startup')
    return proc, command('git', 'rev-parse', 'HEAD')


def allowed_sql(statement):
    return bool(re.match(r'^\s*(SELECT|WITH|SHOW)\b', statement, re.I) and not UNSAFE_SELECT.search(statement))


def protect_database(engine):
    allowed = Counter()

    @event.listens_for(engine, 'do_connect')
    def connect(dialect, record, args, kwargs):
        options = dict(kwargs, connect_timeout=5, read_timeout=45, write_timeout=5)
        connection = dialect.connect(*args, **options)
        try:
            read_only_mysql(connection, record)
            with connection.cursor() as cursor:
                cursor.execute('SELECT @@SESSION.transaction_read_only')
                if cursor.fetchone() != (1,):
                    raise RuntimeError('read-only MySQL session not verified')
            allowed['verified_connections'] += 1
            return connection
        except Exception:
            connection.close()
            raise

    @event.listens_for(engine, 'before_cursor_execute')
    def check_sql(conn, cursor, statement, params, context, executemany):
        if not allowed_sql(statement):
            reject()

    @event.listens_for(engine, 'commit')
    def check_commit(conn):
        reject()

    @event.listens_for(Session, 'before_flush')
    def check_flush(session, context, instances):
        reject()

    def reject():
        allowed['blocked_writes_or_locks'] += 1
        raise RuntimeError('write or locking read blocked')

    return allowed


def restrict_connections(url, guard):
    addresses = {(info[4][0], info[4][1]) for info in socket.getaddrinfo(url.host, url.port, type=socket.SOCK_STREAM)}

    def audit(operation, args):
        if operation == 'socket.connect':
            address = args[1]
            if not isinstance(address, tuple) or tuple(address[:2]) not in addresses:
                guard['blocked_network'] += 1
                raise RuntimeError('outbound connection blocked')

    sys.addaudithook(audit)


def existing_identity(engine):
    from app.auth.models import ArkRole, ArkUser, ArkUserRole
    from app.auth.service import get_live_user_authorization

    with Session(engine, autoflush=False) as db:
        identity = db.scalar(select(ArkUser.id).join(ArkUserRole, ArkUserRole.user_id == ArkUser.id)
                             .join(ArkRole, ArkRole.id == ArkUserRole.role_id)
                             .where(ArkUser.is_active.is_(True), ArkUser.deleted_at.is_(None), ArkRole.name == 'super_admin')
                             .order_by(ArkUser.id).limit(1))
        if identity is None:
            raise RuntimeError('existing full-read user unavailable')
        roles, permissions = get_live_user_authorization(db, identity)
        if 'super_admin' not in roles:
            raise RuntimeError('existing full-read role changed')
        return {'sub': str(identity), 'roles': roles, 'permissions': permissions}


def reset_process_caches():
    from app.invoice import detail_receipt_snapshot as receipt
    from app.order_intelligence import service as order
    from app.product_sales import radar_service as radar

    receipt._page_cache = None
    order._clear_profile_cache()
    order._clear_filter_cache()
    radar._lines_cache.clear()


def receipt_snapshot_metadata(engine):
    from app.core.time import beijing_now
    from app.receipt.models import ReceiptIndexState
    from app.receipt.receipt_index import _source

    snapshot = ReceiptIndexState.snapshot
    with Session(engine, autoflush=False) as db:
        row = db.execute(select(snapshot['sha256'].as_string(), snapshot['payload']['watermark'].as_string())
                         .where(ReceiptIndexState.source == _source())).one_or_none()
    metadata = {'checked_epoch_s': time(), 'row_present': row is not None,
                'checksum_present': bool(row and row[0]), 'watermark_age_s': None}
    if row and row[1]:
        try:
            mark = datetime.strptime(row[1], '%Y-%m-%d %H:%M:%S')
        except ValueError:
            return metadata | {'watermark_invalid': True}
        metadata['watermark_age_s'] = round((beijing_now() - mark).total_seconds())
    return metadata


def sample_cases(args, client, engine, guard, evidence):
    stop = False
    for case in cases(args.as_of, None, None, args.keyword):
        if case.name == 'health' or case.http_skip or (args.case and case.name not in args.case):
            continue
        print(f'{case.name}: sampling {args.samples} pairs', file=sys.__stderr__, flush=True)
        groups = {'cold': [], 'warm': []}
        for _ in range(args.samples):
            engine.dispose()
            reset_process_caches()
            with request_metrics(engine):
                for phase in groups:
                    if stop:
                        break
                    sleep(args.interval)
                    blocked_before = guard['blocked_writes_or_locks'] + guard['blocked_network']
                    sample = capture(client, case)
                    if guard['blocked_writes_or_locks'] + guard['blocked_network'] > blocked_before:
                        sample['status'] = 'guard-blocked'
                    groups[phase].append(sample)
                    if (sample['status'] == 'guard-blocked' or sample.get('http_status') in (429, 503, 504)):
                        stop = True
            if stop or any(group and group[-1]['status'] != 200 for group in groups.values()):
                break
        evidence['cases'][case.name] = {'path': case.path, 'params': case.params,
                                        **{phase: {'samples': samples, 'summary': summarize(samples, case.cache)}
                                           for phase, samples in groups.items()}}
        evidence['guard_counters'] = dict(guard)
        evidence['updated_epoch_s'] = time()
        write_json(args.output, evidence)
        print(f"{case.name}: " + ' / '.join(str(dict(Counter(sample['status'] for sample in group))) for group in groups.values()),
              file=sys.__stderr__, flush=True)
        if stop:
            evidence['halted_after'] = case.name
            return


def run(args):
    proc, revision = runtime()
    sys.path.insert(0, str(BACKEND))
    from app.core.config import Settings, get_settings

    settings_keys = {name.upper() for name in Settings.model_fields}
    for entry in (proc / 'environ').read_bytes().decode().split('\0'):
        key, separator, value = entry.partition('=')
        if separator and key.upper() in settings_keys:
            os.environ[key] = value
    settings = get_settings()
    if settings.COMMERCE_SHADOW_DATABASE_URL:
        raise RuntimeError('secondary DB not permitted in measurement process')

    from app.core.database import engine

    guard = protect_database(engine)
    restrict_connections(make_url(settings.commission_db_url), guard)
    identity = existing_identity(engine)
    evidence = {'boundary': 'beijing-production-in-process', 'revision': revision,
                'as_of': str(args.as_of), 'scope': args.scope, 'transaction_mode': settings.TRANSACTION_MODE,
                'commerce_phase': settings.COMMERCE_PHASE, 'started_epoch_s': time(),
                'samples_per_phase': args.samples, 'interval_s': args.interval, 'cases': {}}
    try:
        from app.auth.dependencies import get_current_user
        from app.main import app

        app.dependency_overrides[get_current_user] = lambda: identity
        # Omitting the TestClient context manager keeps application lifespan disabled.
        client = TestClient(measure_app(app), raise_server_exceptions=False, follow_redirects=False)
        with cache_metrics():
            sample_cases(args, client, engine, guard, evidence)
        client.close()
        if args.receipt_snapshot_metadata and 'halted_after' not in evidence:
            evidence['receipt_snapshot_metadata'] = receipt_snapshot_metadata(engine)
            evidence['guard_counters'] = dict(guard)
        evidence['completed_epoch_s'] = time()
        evidence['same_backend_pid_and_revision'] = runtime() == (proc, revision)
        write_json(args.output, evidence)
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_case_args(parser)
    parser.add_argument('--receipt-snapshot-metadata', action='store_true',
                        help='read just the current receipt snapshot presence and watermark age after sampling')
    args = parser.parse_args()
    scratch = Path(__file__).resolve().parent
    if (not scratch.is_relative_to('/tmp') or not args.output.resolve().is_relative_to(scratch)
            or args.samples < 10 or not 0.25 <= args.interval <= 60):
        parser.error('Run from /tmp with output in the same directory and at least ten samples per phase')
    logging.disable(logging.CRITICAL)
    try:
        with open(os.devnull, 'w') as sink, redirect_stdout(sink), redirect_stderr(sink):
            run(args)
    except Exception as exc:
        print(json.dumps({'error_type': type(exc).__name__}), file=sys.__stderr__, flush=True)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
