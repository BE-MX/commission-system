"""Measure Ark handlers in process against an operator-supplied loopback MySQL fixture."""

import argparse
from collections import Counter, OrderedDict, defaultdict
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from functools import wraps
import os
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

from fastapi import routing
from fastapi.testclient import TestClient
from sqlalchemy import event
from starlette.responses import JSONResponse

from api import add_case_args, probe, write_run


_request = ContextVar('baseline_request', default=None)
_cache_lookup = ContextVar('baseline_cache_lookup', default=None)


@contextmanager
def request_metrics(engine):
    def before(conn, cursor, statement, parameters, context, executemany):
        metrics = _request.get()
        if metrics is not None:
            metrics['sql_count'] += 1
            metrics['sql_start'][id(context)] = perf_counter()

    def record(context):
        metrics = _request.get()
        if metrics is not None:
            started = metrics['sql_start'].pop(id(context), None)
            if started is not None:
                metrics['db_ms'] += (perf_counter() - started) * 1000

    def after(conn, cursor, statement, parameters, context, executemany):
        record(context)

    def on_error(error):
        record(error.execution_context)

    original_serialize = routing.serialize_response

    @wraps(original_serialize)
    async def serialize(*args, **kwargs):
        started = perf_counter()
        try:
            return await original_serialize(*args, **kwargs)
        finally:
            add_time('serialization_ms', started)

    listens = {'before_cursor_execute': before, 'after_cursor_execute': after, 'handle_error': on_error}
    with ExitStack() as stack:
        for name, listener in listens.items():
            event.listen(engine, name, listener)
            stack.callback(event.remove, engine, name, listener)
        stack.enter_context(patch.object(engine.pool, 'connect', timed(engine.pool.connect, 'checkout_ms')))
        stack.enter_context(patch.object(JSONResponse, 'render', timed(JSONResponse.render, 'serialization_ms')))
        stack.enter_context(patch.object(routing, 'serialize_response', serialize))
        yield


def add_time(metric, started):
    metrics = _request.get()
    if metrics is not None:
        metrics[metric] += (perf_counter() - started) * 1000


def timed(function, metric):
    @wraps(function)
    def wrapped(*args, **kwargs):
        started = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            add_time(metric, started)
    return wrapped


def lookup(function, name, *, requires_lookup=False):
    @wraps(function)
    def wrapped(*args, **kwargs):
        counters = Counter()
        token = _cache_lookup.set(counters)
        outcome = 'unavailable'
        try:
            result = function(*args, **kwargs)
            if requires_lookup and not counters['lookup']:
                outcome = 'bypass'
            else:
                outcome = 'miss' if counters['load'] else 'hit'
            return result
        finally:
            _cache_lookup.reset(token)
            metrics = _request.get()
            if metrics is not None:
                metrics['cache_events'][name].append(outcome)
    return wrapped


def mark_load(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        counters = _cache_lookup.get()
        if counters is not None:
            counters['load'] += 1
        return function(*args, **kwargs)
    return wrapped


class ObservedCache(OrderedDict):
    def get(self, key, default=None):
        counters = _cache_lookup.get()
        if counters is not None:
            counters['lookup'] += 1
        return super().get(key, default)


@contextmanager
def cache_metrics():
    from app.invoice import detail_receipt_snapshot as receipt
    from app.order_intelligence import service as order
    from app.product_sales import radar_service as radar

    with ExitStack() as stack:
        stack.enter_context(patch.object(receipt, 'page_orders', lookup(receipt.page_orders, 'receipt-snapshot')))
        stack.enter_context(patch.object(receipt, '_read', mark_load(receipt._read)))
        stack.enter_context(patch.object(order, '_profile_analysis', lookup(order._profile_analysis, 'order-profile', requires_lookup=True)))
        stack.enter_context(patch.object(order, '_PROFILE_CACHE', ObservedCache(order._PROFILE_CACHE)))
        stack.enter_context(patch.object(order, 'get_filter_options', lookup(order.get_filter_options, 'order-filters', requires_lookup=True)))
        stack.enter_context(patch.object(order, '_FILTER_CACHE', ObservedCache(order._FILTER_CACHE)))
        stack.enter_context(patch.object(order, '_load_orders', mark_load(order._load_orders)))
        stack.enter_context(patch.object(radar, '_span_lines', lookup(radar._span_lines, 'radar-lines')))
        stack.enter_context(patch.object(radar.metrics, 'load_lines', mark_load(radar.metrics.load_lines)))
        yield


def capture(client, case, *, observe_cache=True):
    metrics = {'app_ms': None, 'sql_count': 0, 'sql_start': {}, 'db_ms': 0.0, 'checkout_ms': 0.0,
               'serialization_ms': 0.0, 'cache_events': defaultdict(list)}
    token = _request.set(metrics)
    try:
        sample = probe(client, case, in_process=True)
    finally:
        _request.reset(token)
    if case.cache and observe_cache and not metrics['cache_events'].get(case.cache):
        metrics['cache_events'][case.cache].append('not-invoked')
    del metrics['sql_start']
    return sample | {key: round(value, 3) if isinstance(value, float) else value for key, value in metrics.items()}


def measure_app(app):
    async def wrapped(scope, receive, send):
        started = perf_counter()
        try:
            await app(scope, receive, send)
        finally:
            metrics = _request.get()
            if metrics is not None:
                metrics['app_ms'] = (perf_counter() - started) * 1000
    return wrapped


def read_only_mysql(dbapi_connection, record):
    with dbapi_connection.cursor() as cursor:
        cursor.execute('SET SESSION TRANSACTION READ ONLY')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_case_args(parser)
    parser.add_argument('--fixture-config', type=Path, required=True, help='dedicated isolated MySQL fixture settings')
    args = parser.parse_args()
    token = os.environ.get('ARK_BASELINE_FIXTURE_TOKEN')
    if not token or not args.fixture_config.is_file():
        parser.error('An explicit fixture settings file and ARK_BASELINE_FIXTURE_TOKEN are required')
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
    from app.core import config

    class FixtureSettings(config.Settings):
        @classmethod
        def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
            return init_settings, dotenv_settings

    settings = FixtureSettings(_env_file=args.fixture_config, OKKI_CLIENT_ID='', OKKI_CLIENT_SECRET='')
    if (settings.APP_ENV != 'development' or settings.COMMISSION_DB_HOST != '127.0.0.1'
            or not settings.COMMISSION_DB_NAME.startswith('ark_baseline_')
            or settings.COMMERCE_SHADOW_DATABASE_URL):
        parser.error('Use a development MySQL fixture on 127.0.0.1 with an ark_baseline_* database; no shadow DB')
    with patch.object(config, 'get_settings', lambda: settings):
        from app.core.database import engine

        event.listen(engine, 'connect', read_only_mysql)
        try:
            from app.main import app

            # A TestClient context manager would run the production application lifespan.
            client = TestClient(measure_app(app), raise_server_exceptions=False, follow_redirects=False,
                                headers={'Authorization': f'Bearer {token}'})
            with request_metrics(engine), cache_metrics():
                write_run(args, 'isolated-in-process', lambda case: capture(client, case),
                          authentication='fixture-bearer', transaction_mode=settings.TRANSACTION_MODE,
                          commerce_phase=settings.COMMERCE_PHASE)
            client.close()
        finally:
            engine.dispose()


if __name__ == '__main__':
    main()
