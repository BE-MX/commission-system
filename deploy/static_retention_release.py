"""Maintenance through deploy.bat, under the same lock as application publication."""

import json
from pathlib import Path

import office_static_retention
import static_sync
from static_retention import atomic_json
from desktop_events import step
from release_scope import targets_for_scope


def run(live, source, prepare_only=False, include_office=True, *, include_singapore=False):
    live, source = Path(live), Path(source)
    state = live / '.deploy_state'
    journal = json.loads((state / 'publish-current.json').read_text(encoding='utf-8'))
    if journal.get('status') != 'succeeded':
        raise RuntimeError('Static retention refuses an unfinished application release')
    inventory = json.loads((source / 'deploy/platforms.json').read_text(encoding='utf-8-sig'))
    targets = targets_for_scope((target for target in inventory['static_targets'] if target['component'] == 'frontend'),
                                include_singapore, '旧静态资源清理', config=inventory)
    results = {'status': 'prepared', 'include_singapore': include_singapore, 'completed': [], 'targets': {}}
    if include_office:
        print('RETENTION PREVIEW office: validating manifests and deletion trees', flush=True)
        from office_release import health
        health(8001)
        results['targets']['office'] = step('retention-preview:office', '预检办公室资源保留',
                                            office_static_retention.cleanup, live, True)
    rollback_hints = results['targets'].get('office', {}).get('rollback_artifacts', [])
    for target in targets:
        print('RETENTION PREVIEW ' + target['domain'], flush=True)
        results['targets'][target['domain']] = step('retention-preview:' + target['domain'],
            '预检资源保留 ' + target['domain'], static_sync.remote, target['host'], {
            'action': 'retention', 'root': target['root'], 'host': target['domain'],
            'prepare_only': True, 'rollback_hints': rollback_hints})
    receipt = state / 'static-retention-current.json'
    atomic_json(receipt, results)
    print(json.dumps(results), flush=True)
    if prepare_only:
        return results
    try:
        results['status'] = 'cleaning'
        atomic_json(receipt, results)
        if include_office:
            print('RETENTION APPLY office', flush=True)
            from office_release import health
            health(8001)
            results['targets']['office'] = step('retention-apply:office', '执行办公室资源保留',
                                                office_static_retention.cleanup, live)
            results['completed'].append('office')
            atomic_json(receipt, results)
        for target in targets:
            print('RETENTION APPLY ' + target['domain'], flush=True)
            results['targets'][target['domain']] = step('retention-apply:' + target['domain'],
                '执行资源保留 ' + target['domain'], static_sync.remote, target['host'], {
                'action': 'retention', 'root': target['root'], 'host': target['domain'],
                'prepare_only': False, 'rollback_hints': rollback_hints})
            results['completed'].append(target['domain'])
            atomic_json(receipt, results)
        if include_office:
            health(8001)
        results['status'] = 'succeeded'
        atomic_json(receipt, results)
    except Exception as error:
        results.update(status='failed', error=type(error).__name__ + ': ' + str(error))
        atomic_json(receipt, results)
        raise
    return results


def execute(args, live, source, deployment_lock):
    allowed = {'static_retention_only', 'prepare_only', 'revision', 'live_root', 'no_pull', 'include_singapore'}
    if any(value for key, value in vars(args).items() if key not in allowed):
        raise RuntimeError('Static retention only accepts a pinned candidate and --prepare-only')
    import subprocess
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
    dirty = subprocess.check_output(['git', 'status', '--porcelain'], cwd=source, text=True).strip()
    if args.revision != actual or dirty:
        raise RuntimeError('Static retention requires the clean pinned candidate')
    with deployment_lock():
        from schema_release import check_recovery
        check_recovery()
        current = json.loads((Path(live) / '.deploy_state/publish-current.json').read_text(encoding='utf-8'))
        result = run(live, source, args.prepare_only, include_office=current.get('scope') != 'cloud-only',
                     include_singapore=args.include_singapore)
        if not args.prepare_only:
            from maintenance_status import complete
            complete(Path(live) / '.deploy_state', 'static_retention', result)
        return result
