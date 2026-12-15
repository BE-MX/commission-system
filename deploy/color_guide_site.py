"""Publish the approved standalone color guide through the managed entry point."""
import hashlib
import json
from pathlib import Path

import static_sync
from release_scope import inventory

HERE = Path(__file__).resolve().parent
DOMAIN = 'color-guide.leshine.cloud'
SG_DOMAIN = 'color-guide.leshine.work'


def validate_plan(plan, *, include_singapore=False):
    if set(plan) - {'source', 'files', 'domain', 'archive_sha256'}:
        raise ValueError('Unknown color-guide plan field')
    if plan.get('domain', DOMAIN) != (SG_DOMAIN if include_singapore else DOMAIN):
        raise ValueError('Color-guide domain must match the selected region (--include-singapore for .work)')
    source = Path(plan['source'])
    if not source.is_absolute() or not source.is_dir():
        raise ValueError('Color-guide source must be an absolute existing directory')
    files = static_sync.manifest(source)
    if files != plan.get('files'):
        raise ValueError('Color-guide files differ from the reviewed manifest')
    return source, files


def execute(plan_path, prepare_only=False, *, include_singapore=False):
    import publish
    plan = json.loads(Path(plan_path).read_text(encoding='utf-8-sig'))
    source, files = validate_plan(plan, include_singapore=include_singapore)
    domain = plan.get('domain', DOMAIN)
    target, = (item for item in inventory(HERE)['standalone_static_targets']
               if item['component'] == 'color-guide' and item['domain'] == domain)
    host = target['host']
    if host != (publish.SG if include_singapore else publish.BJ) or target['root'] != '/var/www/ark-static/color-guide':
        raise ValueError('Color-guide host or root does not match the selected site')
    template = (HERE / 'nginx/color-guide.conf.template').read_text(encoding='utf-8')
    template = template.replace(DOMAIN, domain)
    common = {'domain': domain, 'template': template,
              'digest': hashlib.sha256(template.encode()).hexdigest()}
    state = publish.STATE / ('color-guide-singapore' if include_singapore else 'color-guide')
    state.mkdir(parents=True, exist_ok=True)

    def remote(phase, **extra):
        result = static_sync.remote_python(host, HERE / 'color_guide_site_remote.py',
                                          {**common, 'phase': phase, **extra}, sudo=True, timeout=300)
        if result.returncode:
            raise RuntimeError('Color-guide infrastructure failed: ' + result.stderr[-2500:])
        return json.loads(result.stdout.splitlines()[-1])

    preflight = remote('plan')
    prepared = static_sync.prepare(source, host, target['root'], state, domain)
    if prepared['request']['manifest'] != files:
        raise RuntimeError('Color-guide source changed during preparation; activation withheld')
    receipt = {'domain': domain, 'files': files, 'archive_sha256': plan.get('archive_sha256'),
               'infrastructure': preflight, 'prepared': prepared, 'status': 'prepared'}
    publish.atomic_json(state / 'site-current.json', receipt)
    if not prepare_only:
        receipt['infrastructure'] = remote('configure', expected=preflight['config_digest'])
        publish.atomic_json(state / 'site-current.json', receipt)
        receipt['activation'] = static_sync.activate(prepared)
        receipt['verification'] = remote('verify', index_sha256=files['index.html'])
        receipt['status'] = 'succeeded'
        publish.atomic_json(state / 'site-current.json', receipt)
    print(json.dumps({'domain': domain, 'status': receipt['status'],
                      'files': len(files), 'receipt': str(state / 'site-current.json')}), flush=True)
    return receipt
