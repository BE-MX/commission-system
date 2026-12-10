"""Sequential, allowlisted Ark API measurements. No login, refresh or retries."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
import json
from math import ceil, isfinite
import os
from pathlib import Path
from time import perf_counter, sleep, time
from urllib.parse import urlsplit

import httpx


@dataclass(frozen=True)
class Case:
    name: str
    path: str
    params: dict = field(default_factory=dict)
    cache: str | None = None
    http_skip: str | None = None


def cases(as_of, invoice_id, order_id, keyword):
    start = as_of - timedelta(days=89)
    date_range = {'date_from': str(start), 'date_to': str(as_of)}
    payment = {'date_start': str(as_of - timedelta(days=30)), 'date_end': str(as_of), 'page': 1}
    month_end = (as_of.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    month = {'start_date': str(as_of.replace(day=1)), 'end_date': str(month_end)}
    page = {'page': 1, 'page_size': 20}
    return [
        Case('health', '/health'),
        Case('order-filters', '/api/order-intelligence/filters', date_range, 'order-filters'),
        Case('order-overview', '/api/order-intelligence/overview', date_range, 'order-profile'),
        Case('order-countries', '/api/order-intelligence/countries', date_range),
        Case('order-people', '/api/order-intelligence/people', date_range),
        Case('order-customer-profiles', '/api/order-intelligence/customer-profiles', date_range, 'order-profile'),
        Case('radar-scopes', '/api/product-sales/radar/scopes', cache='radar-lines'),
        Case('radar', '/api/product-sales/radar', {'grade': 'B1', 'window': 90}, 'radar-lines'),
        Case('radar-cockpit', '/api/product-sales/radar/cockpit', {'grade': 'ALL', 'dim': 'sku', 'window': 90}, 'radar-lines'),
        Case('invoice-list', '/api/invoice/invoices', page | date_range, 'receipt-snapshot'),
        Case('invoice-summary', '/api/invoice/invoices/summary', date_range, 'receipt-snapshot'),
        Case('invoice-stock', f'/api/invoice/invoices/{invoice_id}/editor-inventory' if invoice_id else '',
             http_skip='may_issue_okki_token'),
        Case('invoice-customer-options', '/api/invoice/customers/options', {'keyword': keyword, 'private_only': 'false', 'limit': 20}),
        Case('invoice-customer-search', '/api/invoice/customers/search', {'keyword': keyword, 'limit': 20}),
        Case('stock-overview', '/api/stock/overview', page),
        Case('followup-list', '/api/domestic-followup/followups', page),
        Case('followup-customers', '/api/domestic-followup/customer-overview', page),
        Case('domestic-orders', '/api/domestic/orders', page),
        Case('domestic-order', f'/api/domestic/orders/{order_id}' if order_id else '',
             http_skip='may_repair_line_numbers'),
        Case('shipping-board', '/api/shipping-inspection/board'),
        Case('commission-batches', '/api/v1/commission/batch/list', page),
        Case('workbench-me', '/api/auth/me'),
        Case('workbench-preference', '/api/dashboard/preference'),
        Case('workbench-commerce-status', '/api/commerce-transition/status'),
        Case('workbench-customer-work', '/api/dashboard/customer-work-summary',
             http_skip='may_reconcile_and_commit'),
        Case('workbench-incomplete-customers', '/api/v1/customer/snapshot/list', {'is_complete': 'false', 'page_size': 1}),
        Case('workbench-commission-count', '/api/v1/commission/batch/list', {'page': 1, 'page_size': 1}),
        Case('workbench-commission-recent', '/api/v1/commission/batch/list', {'page': 1, 'page_size': 5}),
        Case('workbench-employees', '/api/v1/employee/list', {'page': 1, 'page_size': 1}),
        Case('workbench-tracking-count', '/api/v1/tracking/shipments', {'page': 1, 'page_size': 1}),
        Case('workbench-tracking-stats', '/api/v1/tracking/stats'),
        Case('workbench-tracking-recent', '/api/v1/tracking/shipments', {'page': 1, 'page_size': 5}),
        Case('workbench-active-shipments', '/api/v1/tracking/shipments', {'is_active': '1', 'page': 1, 'page_size': 5, 'sort_field': 'updated_at', 'sort_order': 'desc'}),
        Case('workbench-design-tasks', '/api/design/tasks', {'page': 1, 'page_size': 1}),
        Case('workbench-design-pending', '/api/design/requests', {'status': 'pending_audit', 'page': 1, 'page_size': 1}),
        Case('workbench-design-stats', '/api/design/stats', month),
        Case('workbench-design-recent', '/api/design/requests', {'page': 1, 'page_size': 5}),
        Case('workbench-payment-latest', '/api/v1/payment/synced/list', payment | {'page_size': 1}),
        Case('workbench-payment-recent', '/api/v1/payment/synced/list', payment | {'page_size': 5}),
        Case('global-announcements', '/api/announcements/inbox/summary'),
        Case('global-domestic-review', '/api/domestic/customer-requests/pending-count'),
        Case('global-document-anomalies', '/api/invoice/document-anomalies'),
        Case('global-navigation-config', '/api/system/navigation-config/effective'),
        Case('global-navigation-preferences', '/api/system/navigation-preferences'),
    ]


def origin(value):
    parts = urlsplit(value)
    if (parts.username or parts.password or not parts.hostname or parts.query or parts.fragment
            or parts.path not in ('', '/') or (parts.scheme != 'https' and not (
                parts.scheme == 'http' and parts.hostname in ('127.0.0.1', '::1', 'localhost')))):
        raise argparse.ArgumentTypeError('Expected an HTTPS origin or loopback HTTP origin')
    return value.rstrip('/')


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('Expected a positive integer')
    return number


def probe(client, case, *, in_process=False):
    start = perf_counter()
    try:
        with client.stream('GET', case.path, params=case.params) as response:
            headers_ms = (perf_counter() - start) * 1000
            body = response.read()
            total_ms = (perf_counter() - start) * 1000
            status = response.status_code
            encoded_bytes = None if in_process else response.num_bytes_downloaded
            if status == 200:
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError):
                    payload = None
                if not isinstance(payload, dict):
                    status = 'invalid-json'
                elif 'code' in payload and payload['code'] not in (0, 200):
                    status = 'business-error'
                elif case.name == 'health' and (payload.get('status'), payload.get('database')) != ('ok', 'connected'):
                    status = 'unhealthy'
            return {'status': status, 'http_status': response.status_code, 'total_ms': round(total_ms, 3),
                    'headers_ms': None if in_process else round(headers_ms, 3), 'response_bytes': len(body),
                    'encoded_bytes': encoded_bytes, 'encoding': response.headers.get('content-encoding', 'identity'),
                    'server_timing_exposed': 'server-timing' in response.headers}
    except httpx.HTTPError as exc:
        return {'status': type(exc).__name__}


def distribution(values):
    ordered = sorted(value for value in values if value is not None)
    if not ordered:
        return None
    return {'n': len(ordered), **{f'p{p}': ordered[ceil(len(ordered) * p / 100) - 1] for p in (50, 95, 99)}}


def summarize(samples, cache):
    metrics = ('total_ms', 'app_ms', 'headers_ms', 'sql_count', 'db_ms', 'checkout_ms', 'serialization_ms',
               'response_bytes', 'encoded_bytes')
    statuses = Counter(str(sample['status']) for sample in samples)
    groups = defaultdict(list)
    outcomes = Counter()
    for sample in samples:
        if sample['status'] != 200:
            continue
        groups['all'].append(sample)
        if cache:
            events = (sample.get('cache_events') or {}).get(cache, [])
            outcomes.update(events)
            distinct = set(events)
            group = next(iter(distinct)) if len(distinct) == 1 else ('mixed' if distinct else 'unknown')
            groups[group].append(sample)
    rate_denominator = outcomes['hit'] + outcomes['miss']
    return {'statuses': dict(statuses),
            'groups': {group: {metric: distribution(sample.get(metric) for sample in values)
                               for metric in metrics} for group, values in groups.items()},
            'cache': {'name': cache, 'events': dict(outcomes),
                      'hit_rate': outcomes['hit'] / rate_denominator if rate_denominator else None} if cache else None}


def run_cases(args, sample, *, isolated=False):
    results = {}
    stop = None
    for case in cases(args.as_of, args.invoice_id, args.order_id, args.keyword):
        if args.case and case.name not in args.case:
            continue
        runs = []
        skipped = (case.http_skip if not isolated else None) or ('missing_fixed_id' if not case.path else stop)
        if not skipped:
            for _ in range(args.samples):
                if results or runs:
                    sleep(args.interval)
                runs.append(sample(case))
                status = runs[-1]['status']
                if status in (429, 503, 504, 'ConnectTimeout', 'ConnectError'):
                    stop = f'stopped_after_{status}'
                    break
                if status != 200:
                    break
        displayed_path = case.path
        if case.name in ('invoice-stock', 'domestic-order') and displayed_path:
            identity = args.invoice_id if case.name == 'invoice-stock' else args.order_id
            displayed_path = displayed_path.replace(f'/{identity}', '/{fixed-id}', 1)
        results[case.name] = {'path': displayed_path or None, 'params': case.params,
                              'skipped': skipped,
                              'samples': runs, 'summary': summarize(runs, case.cache)}
    return results


def add_case_args(parser):
    parser.add_argument('--as-of', required=True, type=date.fromisoformat)
    parser.add_argument('--invoice-id', type=positive_int)
    parser.add_argument('--order-id', type=positive_int)
    parser.add_argument('--keyword', default='hair', choices=('hair', 'beauty', 'salon'))
    parser.add_argument('--case', action='append', choices=[item.name for item in cases(date(2026, 1, 1), None, None, 'hair')])
    parser.add_argument('--samples', type=positive_int, default=12)
    parser.add_argument('--interval', type=float, default=0.5, help='seconds between sequential requests')
    parser.add_argument('--scope', required=True, help='stable role/data-scope label, without a person or account name')
    parser.add_argument('--output', type=Path, required=True)


def write_run(args, boundary, sample, **metadata):
    started = time()
    if not isfinite(args.interval) or args.interval < 0.25:
        raise SystemExit('Use an interval of at least 0.25 seconds')
    selected = run_cases(args, sample, isolated=boundary == 'isolated-in-process')
    write_json(args.output, {'boundary': boundary, 'started_epoch_s': started, 'finished_epoch_s': time(),
                             'as_of': str(args.as_of), 'scope': args.scope, 'interval_s': args.interval,
                             'target_samples': args.samples, **metadata, 'cases': selected})


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_case_args(parser)
    parser.add_argument('--origin', type=origin, required=True)
    parser.add_argument('--boundary', choices=('beijing-public', 'loopback-http'), required=True)
    parser.add_argument('--anonymous', action='store_true', help='explicit anonymous reachability check')
    args = parser.parse_args()
    token = None if args.anonymous else os.environ.get('ARK_BASELINE_ACCESS_TOKEN')
    if not token and not args.anonymous:
        parser.error('Supply an existing read-authorized access token or explicitly use --anonymous')
    if args.boundary == 'loopback-http' and urlsplit(args.origin).hostname not in ('127.0.0.1', '::1', 'localhost'):
        parser.error('loopback-http requires a loopback host')
    if args.boundary == 'beijing-public' and args.origin != 'https://leshine.cloud':
        parser.error('beijing-public targets https://leshine.cloud')
    headers = {'Accept': 'application/json', 'Accept-Encoding': 'gzip'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    with httpx.Client(base_url=args.origin, headers=headers, timeout=60, follow_redirects=False,
                      trust_env=False) as client:
        write_run(args, args.boundary, lambda case: probe(client, case), origin=args.origin,
                  authentication='anonymous' if args.anonymous else 'existing-bearer', transport='HTTP/1.1')


if __name__ == '__main__':
    main()
