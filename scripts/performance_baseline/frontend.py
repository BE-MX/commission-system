"""Measure static bytes requested by cold Chromium journeys on a production build."""

import argparse
from collections import Counter
import gzip
from hashlib import sha256
import mimetypes
from pathlib import Path
import re
from time import time
from urllib.parse import unquote, urlsplit

import brotli
import httpx
from playwright.sync_api import sync_playwright

from api import origin, write_json


REPLAY = 'http://ark-baseline.invalid'
PAGES = (
    ('login', '/login', 'input[aria-label="用户名"]', False, False),
    ('workbench', '/dashboard', '.dashboard-page', True, False),
    ('shipping-scan', '/shipping/scan', '.shipping-station .scan-button', True, True),
    ('factory-inbound-scan', '/factory-inbound/scan', '.inbound-station .scan-button', True, True),
)
PAGE_DATA = {'items': [], 'total': 0, 'page': 1, 'page_size': 20}
MOCKS = {
    '/api/auth/me': {'id': 1, 'username': 'fixture', 'real_name': '基线账号',
                     'roles': ['super_admin'], 'permissions': []},
    '/api/dashboard/preference': None,
    '/api/dashboard/customer-work-summary': PAGE_DATA,
    '/api/dashboard/greeting': {'text': '基线问候', 'source': 'fallback'},
    '/api/commerce-transition/status': {'phase': 'legacy_only', 'capabilities': {'legacy': True, 'local': False}},
    '/api/system/navigation-config/effective': {},
    '/api/system/navigation-preferences': {'items': []},
    '/api/announcements/inbox/summary': {'unread_count': 0},
    '/api/invoice/document-anomalies': {'domains': {}},
    '/api/domestic/customer-requests/pending-count': {'count': 0},
    '/api/v1/tracking/stats': {'in_transit': 0, 'delivered': 0, 'exception': 0},
    '/api/design/stats': {'summary': {'total': 0, 'completed': 0, 'in_progress': 0, 'scheduled': 0}},
    '/api/shipping-inspection/station/operators': {'operators': []},
    '/api/factory-inbound/settings': {'max_upload_bytes': 1000000},
    '/api/factory-inbound/notes': PAGE_DATA,
    **dict.fromkeys(('/api/v1/customer/snapshot/list', '/api/v1/commission/batch/list',
                     '/api/v1/employee/list', '/api/v1/tracking/shipments', '/api/design/tasks',
                     '/api/design/requests', '/api/v1/payment/synced/list'), PAGE_DATA),
}


def describe(data):
    return {'raw_bytes': len(data), 'gzip_bytes': len(gzip.compress(data, compresslevel=6, mtime=0)),
            'brotli_bytes': len(brotli.compress(data, quality=11)), 'sha256': sha256(data).hexdigest()}


class Build:
    def __init__(self, client, dist):
        self.client = client
        self.dist = dist.resolve() if dist else None
        self.assets = {}

    def read(self, path, document):
        if path not in self.assets:
            if self.dist:
                file = (self.dist / ('index.html' if document else unquote(path).lstrip('/'))).resolve()
                if not file.is_relative_to(self.dist):
                    raise ValueError('Asset escaped the build directory')
                data = file.read_bytes()
                content_type = mimetypes.guess_type(str(file))[0] or 'application/octet-stream'
                if file.suffix == '.js':
                    content_type = 'text/javascript'
            else:
                response = self.client.get(path)
                response.raise_for_status()
                content_type = response.headers.get('content-type', '')
                if ('text/html' in content_type) != document:
                    raise ValueError('Unexpected document/asset content type')
                data = response.content
            self.assets[path] = (data, content_type, describe(data))
        return self.assets[path]


def replay(browser, build, name, path, selector, signed_in, mobile):
    viewport = {'width': 390, 'height': 844} if mobile else {'width': 1440, 'height': 900}
    context = browser.new_context(service_workers='block', viewport=viewport, is_mobile=mobile, has_touch=mobile)
    if signed_in:
        context.add_init_script("localStorage.setItem('ark_access_token', 'baseline-fixture')")
    static = Counter()
    mocked = Counter()
    unmapped_api = Counter()
    external = Counter()
    websockets = Counter()
    failures = []
    errors = []

    def handle(route):
        request = route.request
        parsed = urlsplit(request.url)
        if f'{parsed.scheme}://{parsed.netloc}' != REPLAY:
            external[f'{parsed.scheme}://{parsed.netloc}'] += 1
            route.abort()
            return
        resource = parsed.path
        method_path = f'{request.method} {resource}'
        if resource.startswith('/api/'):
            mocked[method_path] += 1
            if method_path == 'POST /api/auth/refresh':
                route.fulfill(status=401, json={'detail': 'No fixture session'})
            elif method_path == 'POST /api/dashboard/greeting' or (request.method == 'GET' and resource in MOCKS):
                data = MOCKS[resource]
                envelope = data if resource == '/api/auth/me' else {'code': 200, 'message': 'ok', 'data': data}
                route.fulfill(json=envelope)
            else:
                unmapped_api[method_path] += 1
                route.fulfill(status=501, json={'detail': 'No fixture for this request'})
            return
        document = request.is_navigation_request() and resource == path
        decoded = unquote(resource)
        static_asset = (decoded.startswith(('/assets/', '/vendor/', '/shipping-app/'))
                        and re.fullmatch(r'/[\w./@-]+\.[a-zA-Z0-9]+', decoded) and '..' not in decoded)
        if request.method != 'GET' or not (document or static_asset or resource in ('/standalone-apps.js', '/logo.webp')):
            failures.append({'path': resource, 'error': 'outside-static-scope'})
            route.abort()
            return
        try:
            data, content_type, _ = build.read(resource, document)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            failures.append({'path': resource, 'error': type(exc).__name__})
            route.abort()
            return
        static[resource] += 1
        route.fulfill(body=data, content_type=content_type)

    def block_websocket(route):
        parsed = urlsplit(route.url)
        websockets[f'{parsed.scheme}://{parsed.netloc}'] += 1
        route.close()

    context.route('**/*', handle)
    context.route_web_socket('**/*', block_websocket)
    page = context.new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    try:
        page.goto(REPLAY + path, wait_until='domcontentloaded', timeout=90000)
        page.locator(selector).first.wait_for(state='visible', timeout=20000)
        page.wait_for_load_state('networkidle', timeout=20000)
        if urlsplit(page.url).path != path:
            raise ValueError('Unexpected route after first render')
    finally:
        context.close()

    assets = {resource: {'requests': count, **build.assets[resource][2]} for resource, count in sorted(static.items())}
    totals = {metric: sum(asset[metric] * asset['requests'] for asset in assets.values())
              for metric in ('raw_bytes', 'gzip_bytes', 'brotli_bytes')}
    document = build.assets[path][0].decode('utf-8')
    entry_modules = re.findall(r'<script\b[^>]*\btype="module"[^>]*\bsrc="([^"]+)"', document)
    if not entry_modules:
        raise ValueError('No production entry module found')
    return {'name': name, 'path': path, 'viewport': viewport, 'static_requests': sum(static.values()),
            'mock_api_requests': sum(mocked.values()), 'external_attempts': dict(external),
            'blocked_websockets': dict(websockets), **totals,
            'main_modules': entry_modules, 'static_assets': assets, 'mock_api': dict(mocked),
            'unmapped_api': dict(unmapped_api), 'static_failures': failures, 'page_errors': errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--dist', type=Path)
    source.add_argument('--origin', type=origin)
    parser.add_argument('--channel', default='msedge', help='Chromium browser channel, e.g. msedge or chrome')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    started = time()
    with httpx.Client(base_url=args.origin or REPLAY, timeout=30, trust_env=False, follow_redirects=False,
                      headers={'Accept-Encoding': 'gzip'}) as client, sync_playwright() as playwright:
        build = Build(client, args.dist)
        browser = playwright.chromium.launch(channel=args.channel)
        results = [replay(browser, build, *page) for page in PAGES]
        version = browser.version
        browser.close()
    write_json(args.output, {'source': args.origin or str(args.dist), 'browser_channel': args.channel,
                             'browser_version': version, 'started_epoch_s': started, 'finished_epoch_s': time(),
                             'pages': results})
    modules = {tuple(result['main_modules']) for result in results}
    if len(modules) != 1 or any(result['static_failures'] or result['page_errors'] or result['unmapped_api'] for result in results):
        raise SystemExit('Incomplete or mixed build capture; inspect the emitted JSON')


if __name__ == '__main__':
    main()
