import gzip
import unittest
from argparse import Namespace
from collections import Counter
from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from api import Case, distribution, probe, run_cases, summarize
from beijing import allowed_sql, sample_cases
from internal import capture, lookup, mark_load, measure_app, request_metrics


class BaselineTests(unittest.TestCase):
    def test_beijing_sql_guard_allows_reads_and_rejects_locks_and_output(self):
        for statement in ('SELECT 1', 'WITH rows AS (SELECT 1) SELECT * FROM rows', 'SHOW FULL COLUMNS FROM items'):
            self.assertTrue(allowed_sql(statement), statement)
        for statement in ('UPDATE items SET status=1', 'COMMIT', 'SET SESSION TRANSACTION READ WRITE',
                          'SELECT id FROM items FOR UPDATE', 'SELECT id FROM items FOR SHARE',
                          "SELECT 'x' INTO DUMPFILE '/tmp/file'", "SELECT GET_LOCK('name', 1)"):
            self.assertFalse(allowed_sql(statement), statement)

    def test_beijing_cold_warm_pairs_skip_side_effect_cases(self):
        args = Namespace(as_of=date(2026, 12, 8), keyword='hair', samples=10, interval=0, output=None,
                         case=['health', 'workbench-customer-work', 'invoice-stock', 'domestic-order', 'workbench-me'])
        engine = Mock()
        calls = []
        evidence = {'cases': {}}

        def sample(client, case):
            calls.append(case.name)
            return {'status': 200, 'app_ms': 1, 'sql_count': 1}

        with (patch('beijing.request_metrics', return_value=nullcontext()),
              patch('beijing.reset_process_caches', side_effect=lambda: calls.append('reset')),
              patch('beijing.capture', side_effect=sample), patch('beijing.write_json'), patch('beijing.print')):
            sample_cases(args, None, engine, Counter(), evidence)
        self.assertEqual(calls, ['reset', 'workbench-me', 'workbench-me'] * 10)
        self.assertEqual(engine.dispose.call_count, 10)
        self.assertEqual([len(evidence['cases']['workbench-me'][phase]['samples']) for phase in ('cold', 'warm')], [10, 10])

    def test_http_never_invokes_gets_with_possible_side_effects(self):
        args = Namespace(as_of=date(2026, 12, 8), invoice_id=1, order_id=1, keyword='hair',
                         case=['invoice-stock', 'domestic-order', 'workbench-customer-work'], samples=1, interval=0)

        def forbidden(case):
            self.fail(f'HTTP runner attempted {case.name}')

        summary = run_cases(args, forbidden)
        self.assertEqual([value['skipped'] for value in summary.values()],
                         ['may_issue_okki_token', 'may_repair_line_numbers', 'may_reconcile_and_commit'])

    def test_http_counts_encoded_and_decoded_response_without_redirecting(self):
        data = b'{"code":200,"data":"' + b'x' * 150 + b'"}'
        compressed = gzip.compress(data)
        seen = []

        def transport(request):
            seen.append((request.method, request.url.path))
            if request.url.path == '/redirect':
                return httpx.Response(302, headers={'location': 'https://other.invalid/'})
            return httpx.Response(200, headers={'content-encoding': 'gzip'}, stream=httpx.ByteStream(compressed))

        with httpx.Client(base_url='https://fixture.invalid', transport=httpx.MockTransport(transport)) as client:
            sample = probe(client, Case('test', '/test'))
            self.assertEqual(sample['response_bytes'], len(data))
            self.assertEqual(sample['encoded_bytes'], len(compressed))
            self.assertEqual(probe(client, Case('redirect', '/redirect'))['status'], 302)
        self.assertEqual(seen, [('GET', '/test'), ('GET', '/redirect')])

    def test_percentiles_exclude_errors_and_keep_cache_outcomes_separate(self):
        self.assertEqual(distribution(range(1, 101)), {'n': 100, 'p50': 50, 'p95': 95, 'p99': 99})
        results = summarize([
            {'status': 200, 'total_ms': 80, 'cache_events': {'cache': ['miss', 'hit']}},
            {'status': 200, 'total_ms': 12, 'cache_events': {'cache': ['hit', 'unavailable']}},
            {'status': 200, 'total_ms': 10, 'cache_events': {'cache': ['hit']}},
            {'status': 403, 'total_ms': 1, 'cache_events': {'cache': ['miss']}},
        ], 'cache')
        self.assertEqual(results['cache']['hit_rate'], 0.75)
        self.assertEqual(results['groups']['all']['total_ms']['p50'], 12)
        self.assertEqual(results['groups']['hit']['total_ms']['p50'], 10)
        self.assertIsNone(results['groups']['all']['db_ms'])

    def test_in_process_counts_sql_pool_and_serialization_per_request(self):
        app = FastAPI()
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False})
        state = {}

        @mark_load
        def load(conn):
            return conn.execute(text('SELECT 7')).scalar_one()

        def cached(conn):
            if 'value' not in state:
                state['value'] = load(conn)
            return state['value']

        read = lookup(cached, 'fixture-cache')

        @app.get('/test')
        def endpoint():
            with engine.connect() as conn:
                return {'code': 200, 'data': {'cached': read(conn), 'live': conn.execute(text('SELECT 5')).scalar_one()}}

        with TestClient(measure_app(app)) as client, request_metrics(engine):
            case = Case('test', '/test', cache='fixture-cache')
            miss = capture(client, case)
            hit = capture(client, case)
        engine.dispose()
        self.assertEqual((miss['status'], hit['status']), (200, 200))
        self.assertEqual((miss['sql_count'], hit['sql_count']), (2, 1))
        self.assertEqual(miss['cache_events']['fixture-cache'], ['miss'])
        self.assertEqual(hit['cache_events']['fixture-cache'], ['hit'])
        for key in ('app_ms', 'db_ms', 'checkout_ms', 'serialization_ms'):
            self.assertGreater(miss[key], 0)
        self.assertIsNone(miss['headers_ms'])


if __name__ == '__main__':
    unittest.main()
