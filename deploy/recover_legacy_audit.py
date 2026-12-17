"""Forward-only recovery of the inspected 302 startup interruption. No DDL."""
import hashlib
import json
from pathlib import Path
import shutil

ORIGINAL = 'aaa5fcebb28b8eb3b4476ae46af1707043f9eb91'
PREVIOUS = 'cd95eaaa56482e3f170f31daa0fdcb8fc69e3505'
RELEASE = '95128f8741ee435ebdd0db50366321d5'
SCHEMA = '302_invoice_shipping'
JOURNAL = 'cf4cfbe072b9300ad79bc3848563f5137e9314ec55c9411dd82873fd03566771'
MIGRATION = 'beb873bcd7ca0589ef1463bda3c53aa91fbada4da76d5da7556418d87f19b78c'
BACKUP = 'office-previous-frontend-1797262095384057400'
FIX = 'backend/app/commerce_migration/runtime_service.py'
ALLOWED = {FIX, 'backend/tests/test_commerce_runtime_authority.py', 'deploy/recover_legacy_audit.py',
           'deploy/tests/test_recover_legacy_audit.py', 'deploy/publish.py', 'deploy/remote_backend.py',
           'deploy/README.md'}


def checkpoint(state):
    raw = (state / 'publish-current.json').read_bytes()
    writers = (state / 'schema-writers.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != JOURNAL or hashlib.sha256(writers).hexdigest() != MIGRATION:
        raise ValueError('Inspected release or migration checkpoint changed')
    journal, migration = json.loads(raw), json.loads(writers)
    if (journal['revision'] != ORIGINAL or journal['release_id'] != RELEASE or journal['status'] != 'failed'
            or journal['scope'] != 'office-and-cloud' or journal['include_singapore'] is not False
            or journal['completed'] != [] or journal['pending_sources'] != ['singapore-outbound', 'office']
            or migration['status'] != 'upgraded' or migration['schema'] != SCHEMA
            or migration['pending'] != [SCHEMA] or journal['outbound']['status'] != 'installed_paused'
            or journal['mail_worker']['status'] != 'freeze'):
        raise RuntimeError('Unexpected application recovery phase')
    return journal, migration


def verify_sources(p, live, source, revision):
    from source_release import clean_revision
    if (clean_revision(live) != ORIGINAL or clean_revision(source) != revision
            or clean_revision(p.STATE / 'sources' / ORIGINAL) != ORIGINAL):
        raise RuntimeError('Installed or prepared source drift')
    p.run(['git', 'merge-base', '--is-ancestor', ORIGINAL, revision], cwd=live)
    changes = set(p.run(['git', 'diff', '--no-renames', '--name-only', ORIGINAL, revision], cwd=live,
                        capture=True).splitlines())
    if FIX not in changes or changes - ALLOWED:
        raise RuntimeError('Unreviewed changes in startup recovery')


def outputs_for_recovery(p, live):
    import static_sync
    from static_retention import verify
    outputs = {}
    for name in ('frontend', 'frontend-pm', 'frontend-portal', 'pm-lan'):
        record = p.marker('build-' + name)
        folder = p.STATE / 'builds' / (name + '-' + record['digest'])
        if not record['files'] or static_sync.manifest(folder) != record['files']:
            raise RuntimeError('Cached static build changed')
        outputs[name] = folder
        if name != 'frontend-portal':
            target = 'frontend-pm/dist-lan' if name == 'pm-lan' else name + '/dist'
            verify(live / target, record['files'])
    binding = p.marker('office-stage-frontend')['binding']
    if binding['revision'] != ORIGINAL or binding['files'] != p.marker('build-frontend')['files']:
        raise RuntimeError('Office frontend differs from original build')
    verify(p.STATE / BACKUP, p.marker('office-frontend')['files'])
    outputs['customer-media'] = outputs['frontend'] / 'customer-media'
    return outputs


def execute(revision, prepare_only):
    import publish as p
    import cloud_backend
    import static_sync
    import source_release
    import okki_outbound_release as outbound
    import mail_worker_release as mail
    import colorwork_routing
    from recover_routing_activation import verify_mail_baseline
    from static_prepare import prepare_all
    from release_scope import targets_for_scope
    from office_static_retention import record_backup
    from candidate_retention import record_success

    live, state = p.ROOT, p.STATE
    source = state / 'sources' / revision
    original = state / 'sources' / ORIGINAL
    archive = state / ('startup-recovery-' + RELEASE + '.json')
    with p.deployment_lock(), p.timing_session(state, prepare_only=prepare_only, revision=revision) as timings:
        timings.update(release_id=RELEASE, previous=PREVIOUS)
        journal, migration = checkpoint(state)
        if archive.exists() or archive.is_symlink():
            raise RuntimeError('Recovery already attempted. Inspect its outcome.')
        verify_sources(p, live, source, revision)
        # Installed settings and the original locked environment are unchanged.
        p.ROOT = original
        import schema_release as schema
        import office_release as office
        inventory = json.loads((original / 'deploy/platforms.json').read_text(encoding='utf-8-sig'))
        nssm = shutil.which('nssm') or str(Path.home() / 'AppData/Local/Microsoft/WinGet/Links/nssm.exe')
        get = lambda key: p.run([nssm, 'get', 'CommissionSystem', key], capture=True)
        python, parameters = get('Application'), get('AppParameters')
        if (Path(python).name.lower() != 'python.exe' or Path(get('AppDirectory')).resolve() != live / 'backend'
                or parameters != '-m uvicorn app.main:app --host 0.0.0.0 --port 8001'):
            raise RuntimeError('Unexpected office runtime')
        office_plan = dict(python=python, application=Path(python), parameters=parameters, nssm=nssm, live=live,
                           revision=revision, previous=ORIGINAL, schema=SCHEMA, pending=[SCHEMA], port=8001,
                           schema_changed=True, backend_changed=True, connector_changed=False, static=[])
        if [row['writer'] for row in migration['writers']] != inventory['migration_writers']:
            raise RuntimeError('Writer inventory changed')
        for row in migration['writers']:
            if row['writer']['service'] in ('CommissionSystem', 'WhatsAppConnector', 'ark-backend') and row['before'] != 'running':
                raise RuntimeError('Original application baseline is not running')
            if schema.writer_state(row['writer'], nssm) != 'stopped':
                raise RuntimeError('Writer no longer stopped: ' + row['writer']['service'])
        if schema.schema_check(original, python) != {'schema': SCHEMA, 'database': SCHEMA, 'pending': []}:
            raise RuntimeError('Actual schema differs from upgraded database')
        if cloud_backend.active_source() != PREVIOUS:
            raise RuntimeError('Beijing installation changed')
        outputs = outputs_for_recovery(p, live)
        verify_mail_baseline(p, static_sync.SSH_OPTIONS, journal['mail_worker'])
        old = journal['outbound']
        context = outbound.prepare(original, ORIGINAL, RELEASE)
        outbound.validate_receipt(old, 'install', context['files'], coordinated=True, revision=ORIGINAL,
                                  release_id=RELEASE, database_fingerprint=context['receipt']['database_fingerprint'])
        if any(context['receipt'][k] != old[k] for k in ('digest', 'mode', 'database_fingerprint')):
            raise RuntimeError('Outbound mode or target changed')
        context['_baseline'], context['_mode_floor'] = dict(old['baseline']), old['mode']
        targets = targets_for_scope(inventory['static_targets'], False, '静态站', config=inventory)
        if prepare_only:
            return {'status': 'prepared', 'revision': revision, 'release_id': RELEASE}
        backend = p.step('beijing-prepare', '准备修复版本', cloud_backend.prepare, source, revision,
                         expected_previous=PREVIOUS)
        if backend['schema'] != SCHEMA or backend['previous'] != PREVIOUS or backend['revision'] != revision:
            raise RuntimeError('Unexpected Beijing candidate')
        routes = colorwork_routing.prepare(original / 'deploy', include_singapore=False)
        prepared = prepare_all(targets, outputs, state / 'transfers')
        expected = source_release.target_names(inventory, 'office-and-cloud', False)
        planned = {'office', 'beijing-backend', 'singapore-outbound', 'beijing-mail-worker'}
        planned.update('colorwork-routing:' + route['payload']['region'] for route in routes)
        planned.update(item['target'] + ':' + item['request']['root'] for item in prepared)
        if planned != expected:
            raise RuntimeError('Prepared targets do not match the two-host release')
        checkpoint(state)
        p.atomic_json(archive, dict(original=journal, migration=migration))
        journal.update(revision=revision, status='activating', outbound_artifact_revision=ORIGINAL,
                       recovery={'original': ORIGINAL, 'phase': 'office', 'status': 'running'})
        journal.pop('error_type', None)

        def phase(name):
            journal['recovery']['phase'] = name
            p.atomic_json(state / 'publish-current.json', journal)
            print('Recovery phase ' + name, flush=True)

        def pending(name):
            if name not in journal['pending_sources']:
                journal['pending_sources'].append(name)
            phase(name)
            source_release.record_target(state, name, None)

        def verified(name, sha=ORIGINAL):
            source_release.record_target(state, name, sha)
            journal['source_revisions'][name] = sha
            journal['pending_sources'].remove(name)
            journal['completed'].append(name)
            p.atomic_json(state / 'publish-current.json', journal)

        try:
            pending('office')
            p.step('office-activate', '恢复办公室应用', office.activate, office_plan)
            record_backup(state, state / BACKUP, p.marker('office-frontend')['files'])
            p.atomic_json(state / 'office-frontend.json', {'files': p.marker('build-frontend')['files']})
            verified('office', revision)
            pending('beijing-backend')
            result = p.step('beijing-activate', '恢复北京应用', cloud_backend.invoke,
                            {'action': 'activate-after-302', 'revision': revision})
            if result != {'status': 'updated', 'revision': revision, 'schema': SCHEMA}:
                raise RuntimeError('Beijing activation receipt mismatch')
            verified('beijing-backend', revision)
            for route in routes:
                name = 'colorwork-routing:' + route['payload']['region']
                pending(name)
                if colorwork_routing.activate(route, original / 'deploy')['region'] != route['payload']['region']:
                    raise RuntimeError('Unexpected colorwork route')
                verified(name)
            phase('seed-static')
            with schema.database_lock(original, python):
                schema.schema_check(original, python)
                for script in ('seed_pm.py', 'import_pantone.py'):
                    p.run([python, 'scripts/' + script], cwd=original / 'backend')
            for item in prepared:
                name = item['target'] + ':' + item['request']['root']
                pending(name)
                static_sync.activate(item)
                verified(name)
            pending('singapore-outbound')
            journal['outbound'] = outbound.phase(context, 'activate')
            phase('writers-resume')
            schema.resume_external(migration['stopped'], office_plan, outbound=context, journal=journal)
            journal['outbound'] = outbound.verify_completion(context, journal)
            verified('singapore-outbound')
            pending('beijing-mail-worker')
            verify_mail_baseline(p, static_sync.SSH_OPTIONS, journal['mail_worker'])
            worker = mail.prepare(original, ORIGINAL, RELEASE)
            for action in ('activate', 'verify'):
                journal['mail_worker'] = mail.invoke(worker, action)
                p.atomic_json(state / 'publish-current.json', journal)
            verified('beijing-mail-worker')
            phase('maintenance-resume')
            if journal['pending_sources'] or set(journal['completed']) != expected:
                raise RuntimeError('Missing release targets')
            schema.resume_maintenance(office_plan)
            schema.complete(office_plan)
            summary = {k: journal[k] for k in ('revision', 'release_id', 'scope', 'include_singapore',
                       'source_revisions', 'source_confirmations', 'deferred', 'outbound', 'mail_worker')}
            summary.update(schema=SCHEMA, transfer_bytes=sum(i['bytes'] for i in prepared),
                           unmanaged_services=[dict(name=i['name'], status='not_deployed')
                               for i in inventory['external_services']
                               if i['name'] not in {'ark-okki-outbound-poller', 'ark-mail-outreach'}])
            record_success(state, revision, PREVIOUS)
            p.atomic_json(state / 'maintenance-pending.json', dict(revision=revision, release_id=RELEASE,
                          scope=journal['scope'], status='pending', static_retention={'status': 'deferred'},
                          candidate_retention={'status': 'deferred'}))
            p.atomic_json(state / 'publish-success.json', summary)
            journal['status'] = 'succeeded'
            journal['recovery'].update(status='succeeded', phase='completed')
            p.atomic_json(state / 'publish-current.json', journal)
            return {'status': 'succeeded', 'revision': revision, 'completed': journal['completed']}
        except Exception as error:
            journal['status'] = 'failed'
            journal['recovery'].update(status='failed', error_type=type(error).__name__)
            p.atomic_json(state / 'publish-current.json', journal)
            raise
