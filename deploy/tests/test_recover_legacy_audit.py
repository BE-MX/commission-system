"""Isolated post-DDL recovery simulation. No database or network."""
from contextlib import nullcontext
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

SPEC = importlib.util.spec_from_file_location('legacy_recovery', Path(__file__).parents[1] / 'recover_legacy_audit.py')
r = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(r)
FIXED = '1' * 40


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    state = tmp_path / '.deploy_state'
    deploy = state / 'sources' / r.ORIGINAL / 'deploy'
    deploy.mkdir(parents=True)
    writer = {'service': 'CommissionSystem'}
    (deploy / 'platforms.json').write_text(json.dumps(dict(migration_writers=[writer], static_targets=[], external_services=[])))
    events = []
    outbound = dict(status='installed_paused', digest='same', mode='legacy', database_fingerprint='db',
                    baseline={'enabled': True, 'active': True}, revision=r.ORIGINAL, release_id=r.RELEASE)
    names = ['office', 'beijing-backend', 'colorwork-routing:cloud', 'host:/static',
             'singapore-outbound', 'beijing-mail-worker']
    journal = dict(status='failed', revision=r.ORIGINAL, release_id=r.RELEASE, scope='office-and-cloud',
                   include_singapore=False, completed=[], pending_sources=['singapore-outbound', 'office'],
                   outbound=outbound, mail_worker={'status': 'freeze'}, source_revisions=dict.fromkeys(names, r.PREVIOUS),
                   source_confirmations={}, deferred=[])
    journal['source_revisions']['unrelated-history'] = r.PREVIOUS
    migration = dict(status='upgraded', schema=r.SCHEMA, pending=[r.SCHEMA],
                     writers=[{'writer': writer, 'before': 'running'}], stopped=[writer])
    def save(path, data):
        path.write_text(json.dumps(data))
    for name, key, data in [('publish-current', 'JOURNAL', journal), ('schema-writers', 'MIGRATION', migration)]:
        path = state / (name + '.json')
        save(path, data)
        monkeypatch.setattr(r, key, hashlib.sha256(path.read_bytes()).hexdigest())

    def record(name, result=None):
        def stub(*args, **kwargs):
            events.append(name)
            if name == options['fail']:
                raise RuntimeError('test failure')
            return result
        return stub

    options = {'fail': None}
    settings = {'Application': 'python.exe', 'AppDirectory': str(tmp_path / 'backend'),
                'AppParameters': '-m uvicorn app.main:app --host 0.0.0.0 --port 8001'}
    p = NS(STATE=state, ROOT=tmp_path, deployment_lock=nullcontext, timing_session=lambda *a, **k: nullcontext({}),
           run=lambda args, **kwargs: settings.get(args[-1]), atomic_json=save, marker=lambda name: {'files': {}},
           step=lambda key, label, fn, *a, **kw: fn(*a, **kw))
    def restore(stopped, plan, **kwargs):
        assert stopped == [writer] and plan['schema_changed']
        assert kwargs['outbound']['_baseline'] == outbound['baseline']
        events.append('restore')
    modules = dict(publish=p, source_release=NS(record_target=lambda *a: None, target_names=lambda *a: set(names)),
        schema_release=NS(writer_state=lambda *a: 'stopped', database_lock=lambda *a: nullcontext(),
            schema_check=lambda *a: dict(schema=r.SCHEMA, database=r.SCHEMA, pending=[]),
            resume_external=restore, resume_maintenance=record('maintenance'), complete=record('complete')),
        cloud_backend=NS(active_source=lambda: r.PREVIOUS,
            prepare=record('prepare', dict(schema=r.SCHEMA, previous=r.PREVIOUS, revision=FIXED)),
            invoke=record('beijing', dict(status='updated', revision=FIXED, schema=r.SCHEMA))),
        office_release=NS(activate=record('office')), static_sync=NS(SSH_OPTIONS=[], activate=record('static')),
        okki_outbound_release=NS(prepare=lambda *a: dict(files={}, receipt=outbound), validate_receipt=lambda *a, **k: None,
            phase=record('outbound', {'status': 'enabled'}), verify_completion=record('verified', {'status': 'verified'})),
        mail_worker_release=NS(prepare=lambda *a: {}, invoke=record('mail', {'status': 'verify'})),
        colorwork_routing=NS(prepare=lambda *a, **k: [{'payload': {'region': 'cloud'}}],
                            activate=record('routing', {'region': 'cloud'})),
        static_prepare=NS(prepare_all=lambda *a: [dict(target='host', request={'root': '/static'}, bytes=1)]),
        recover_routing_activation=NS(verify_mail_baseline=lambda *a: None),
        release_scope=NS(targets_for_scope=lambda *a, **k: []), office_static_retention=NS(record_backup=record('backup')),
        candidate_retention=NS(record_success=record('success')))
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(r, 'outputs_for_recovery', lambda *a: {})
    monkeypatch.setattr(r, 'verify_sources', lambda *a: None)
    return state, events, options


@pytest.mark.parametrize('filename', ['publish-current.json', 'schema-writers.json'])
def test_drift_blocks_before_activation(scenario, filename):
    state, events, _ = scenario
    assert r.execute(FIXED, True)['status'] == 'prepared'
    (state / filename).write_text('{}')
    with pytest.raises(ValueError, match='checkpoint'):
        r.execute(FIXED, False)
    assert not events and not list(state.glob('startup-recovery-*'))


@pytest.mark.parametrize('failure', ['office', 'beijing', 'static', 'outbound', 'mail', None])
def test_resume_preserves_original_authority_and_only_completes_after_verification(scenario, failure):
    state, events, options = scenario
    options['fail'] = failure
    if failure:
        with pytest.raises(RuntimeError, match='test failure'):
            r.execute(FIXED, False)
        assert 'complete' not in events and not (state / 'publish-success.json').exists()
    else:
        assert r.execute(FIXED, False)['status'] == 'succeeded'
        assert events.index('static') < events.index('outbound') < events.index('restore')
        assert events.index('verified') < events.index('mail') < events.index('complete')
        summary = json.loads((state / 'publish-success.json').read_text())
        assert summary['source_revisions']['beijing-backend'] == FIXED
        assert summary['source_revisions']['singapore-outbound'] == r.ORIGINAL
        assert summary['source_revisions']['unrelated-history'] == r.PREVIOUS
        assert summary['include_singapore'] is False
    assert json.loads(next(state.glob('startup-recovery-*')).read_text())['original']['revision'] == r.ORIGINAL
    with pytest.raises(ValueError, match='checkpoint'):
        r.execute(FIXED, False)
