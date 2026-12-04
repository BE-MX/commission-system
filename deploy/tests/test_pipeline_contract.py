"""Release contracts formerly asserted against BAT text; all effects are local/mocked."""

from contextlib import nullcontext
import base64
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import tarfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import cloud_backend
import colorwork_routing
import office_release
import publish
import schema_release
import source_release
import static_sync
import okki_outbound_release


def test_static_archive_includes_nested_public_artifacts_and_uses_ssh_retries(tmp_path, monkeypatch):
    source = tmp_path / "dist"
    for name in ["index.html", "festival/index.html", "downloads/extension.zip"]:
        file = source / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(name)
    files = static_sync.manifest(source)
    remote = Mock(side_effect=[{"missing": list(files), "initialized": False,
                               "active_artifact": None, "artifact": "a" * 64}, {}])
    monkeypatch.setattr(static_sync, "remote", remote)
    uploaded = []
    def upload(args, **kwargs):
        with tarfile.open(args[-2]) as archive:
            uploaded.extend(archive.getnames())
    command = Mock(side_effect=upload)
    monkeypatch.setattr(static_sync, "run", command)
    static_sync.prepare(source, "example.test", "/registered", tmp_path / "state", "example.test")
    args = command.call_args.args[0]
    assert args[:1] == ["scp"]
    assert ["-o", "ConnectionAttempts=3"] == args[args.index("ConnectionAttempts=3") - 1:args.index("ConnectionAttempts=3") + 1]
    assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
    assert set(uploaded) == set(files)
    assert not Path(args[-2]).exists()
    assert remote.call_args.args[1]["action"] == "stage"


def test_remote_command_is_ascii_and_passes_payload_on_stdin(monkeypatch):
    command = Mock(return_value=subprocess.CompletedProcess([], 0, '{}', ''))
    monkeypatch.setattr(static_sync.subprocess, "run", command)
    payload = {"action": "plan", "host": "测试"}
    static_sync.remote("example.test", payload)
    args = command.call_args.args[0]
    assert args[0] == "ssh" and "ConnectionAttempts=3" in args
    assert args[-1].isascii()
    code, request = command.call_args.kwargs["input"].split("\n", 1)
    source = base64.b64decode(code)
    assert source.endswith((static_sync.HERE / "remote_static.py").read_bytes())
    assert b"sys.modules['static_retention']" in source
    assert base64.b64encode((static_sync.HERE / 'static_retention.py').read_bytes()) in source
    assert json.loads(request) == payload


def test_backend_uses_streamed_script_and_rejects_remote_failure(monkeypatch):
    command = Mock(return_value=subprocess.CompletedProcess([], 0, '{}', ''))
    monkeypatch.setattr(static_sync.subprocess, "run", command)
    request = {"action": "prepare", "revision": "a" * 40}
    assert cloud_backend.invoke(request) == {}
    args = command.call_args.args[0]
    assert args[-1].startswith("python3 -c ") and len(args[-1]) < 200
    code, payload = command.call_args.kwargs["input"].split("\n", 1)
    assert base64.b64decode(code) == (static_sync.HERE / "remote_backend.py").read_bytes()
    assert json.loads(payload) == request
    assert command.call_args.kwargs["timeout"] == 1200
    command.return_value = subprocess.CompletedProcess([], 1, '', 'probe failure')
    with pytest.raises(RuntimeError, match="probe failure"):
        cloud_backend.invoke(request)


def test_retention_allows_large_history_without_extending_publish_timeout(monkeypatch):
    command = Mock(return_value=subprocess.CompletedProcess([], 0, '{}', ''))
    monkeypatch.setattr(static_sync.subprocess, 'run', command)
    static_sync.remote('example.test', {'action': 'retention'})
    assert command.call_args.kwargs['timeout'] == 1800
    static_sync.remote('example.test', {'action': 'plan'})
    assert command.call_args.kwargs['timeout'] == 300


def test_static_failure_reports_remote_cause(monkeypatch):
    monkeypatch.setattr(static_sync, 'remote_python', Mock(return_value=subprocess.CompletedProcess(
        [], 1, '', 'Protected browser asset missing')))
    with pytest.raises(RuntimeError, match='Protected browser asset missing'):
        static_sync.remote('example.test', {'action': 'retention'})


def test_unchanged_static_does_not_upload(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("ready")
    monkeypatch.setattr(static_sync, "remote", Mock(return_value={
        "missing": [], "initialized": True, "active_artifact": "same", "artifact": "same"}))
    command = Mock()
    monkeypatch.setattr(static_sync, "run", command)
    assert static_sync.prepare(tmp_path, "example.test", "/registered", tmp_path / "state", "example.test")["bytes"] == 0
    command.assert_not_called()


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    import static_retention_release
    import candidate_retention
    import devlog_ledger
    monkeypatch.setattr(devlog_ledger, 'record', Mock(return_value={'status': 'recorded'}))
    monkeypatch.setattr(candidate_retention, 'run', Mock(return_value={'status': 'succeeded'}))
    monkeypatch.setattr(candidate_retention, 'record_success', Mock())
    monkeypatch.setattr(static_retention_release, 'run', Mock(return_value={'status': 'succeeded'}))
    monkeypatch.setattr(okki_outbound_release,'pause_registered',Mock())
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy/platforms.json").write_text(json.dumps({
        "static_targets": [{"component": "frontend", "host": "example.test", "root": "/registered", "domain": "example.test"}],
        "pending_targets": [],
        "external_services": [{"name": "ark-okki-outbound-poller", "source": "deploy/okki_outbound_poller.js"}],
    }))
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(publish, "ROOT", tmp_path)
    monkeypatch.setattr(publish, "STATE", state)
    monkeypatch.setattr(schema_release, "STATE", state)
    monkeypatch.setattr(publish, "deployment_lock", nullcontext)
    monkeypatch.setattr(source_release, "prepare", Mock(return_value=(tmp_path, "a" * 40, "old", {}, {})))
    office = {"python": "isolated-python", "pending": []}
    prepare = Mock(return_value=office)
    monkeypatch.setattr(office_release, "prepare", prepare)
    monkeypatch.setattr(office_release, "stage_static", Mock())
    office_activate = Mock(return_value={})
    monkeypatch.setattr(office_release, "activate", office_activate)
    monkeypatch.setattr(schema_release, "preflight", Mock())
    monkeypatch.setattr(schema_release, "migrate", Mock(return_value=[]))
    monkeypatch.setattr(schema_release, "database_lock", lambda *_: nullcontext())
    monkeypatch.setattr(schema_release, "schema_check", Mock())
    monkeypatch.setattr(publish, "build_frontends", Mock(return_value={"frontend": tmp_path / "dist"}))
    monkeypatch.setattr(publish, "build_lan", Mock(return_value=tmp_path / "lan"))
    monkeypatch.setattr(cloud_backend, "prepare", Mock(return_value={"schema": "head"}))
    monkeypatch.setattr(cloud_backend, "activate", Mock(return_value={}))
    monkeypatch.setattr(colorwork_routing, "prepare", Mock(return_value=[{"payload": {"region": "cloud"}}, {"payload": {"region": "office"}}]))
    monkeypatch.setattr(colorwork_routing, "activate", Mock(side_effect=lambda item, source: {"region": item["payload"]["region"]}))
    monkeypatch.setattr(static_sync, "prepare", Mock(return_value={"target": "example.test", "request": {"root": "/registered"}, "bytes": 0}))
    activate = Mock(return_value={})
    monkeypatch.setattr(static_sync, "activate", activate)
    command = Mock()
    monkeypatch.setattr(publish, "run", command)
    outbound_state={}
    digest=hashlib.sha256(b'{}').hexdigest()
    def receipt(action):
        prepared=outbound_state['value']
        status={'prepare':'prepared','freeze':'frozen','install':'installed_paused','activate':'enabled','verify':'verified'}[action]
        return {'status':status,'digest':digest,'mode':'legacy','database_fingerprint':'e'*64,
                'revision':prepared['revision'],'release_id':prepared['release_id'],
                'baseline':{'active':True,'enabled':True},
                'schedule':{'active':action in {'freeze','activate','verify'},'enabled':action in {'freeze','activate','verify'}},
                'target_schedule':{'active':action in {'activate','verify'},'enabled':action in {'activate','verify'}},
                'release_confirmed':action in {'activate','verify'}}
    def outbound_context(source,revision,release_id,**_):
        prepared={'root':source/'deploy','files':{},'revision':revision,'release_id':release_id,
                  '_baseline':{'active':True,'enabled':True}}
        outbound_state['value']=prepared;prepared['receipt']=receipt('prepare');return prepared
    outbound_prepare = Mock(side_effect=outbound_context)
    outbound_phase = Mock(side_effect=lambda _, action: receipt(action))
    monkeypatch.setattr(okki_outbound_release, 'prepare', outbound_prepare)
    monkeypatch.setattr(okki_outbound_release, 'phase', outbound_phase)
    return SimpleNamespace(args=SimpleNamespace(no_pull=True, cloud_only=False, migration_credentials=None, prepare_only=False, revision=None),
                           state=state, prepare=prepare, activate=activate, office_activate=office_activate, command=command,
                           outbound_prepare=outbound_prepare, outbound_phase=outbound_phase, receipt=receipt)


def test_publish_preserves_pantone_seed_and_only_marks_success_after_activation(pipeline):
    source_release.prepare.return_value[3]['singapore:/skipped'] = 'b' * 40
    source_release.prepare.return_value[3]['beijing-backend'] = 'c' * 40
    publish.publish(pipeline.args)
    assert ["isolated-python", "scripts/import_pantone.py"] in [c.args[0] for c in pipeline.command.call_args_list]
    pipeline.activate.assert_called_once()
    summary = json.loads((pipeline.state / 'publish-success.json').read_text())
    assert summary['revision'] == 'a' * 40
    assert summary['source_revisions']['singapore:/skipped'] == 'b' * 40
    assert summary['source_revisions']['beijing-backend'] == 'a' * 40
    assert cloud_backend.prepare.call_args.kwargs['expected_previous'] == 'c' * 40
    ledger = source_release.recorded_revisions(pipeline.state)
    assert ledger['beijing-backend'] == 'a' * 40


def test_preparing_an_interrupted_candidate_preserves_the_pending_and_completed_sources(pipeline):
    revision = 'a' * 40
    prior = {'revision': revision, 'release_id': 'prior', 'scope': 'office-and-cloud', 'include_singapore': False,
             'status': 'failed', 'activation_started': True, 'pending_sources': ['beijing-backend'], 'completed': ['office']}
    publish.atomic_json(pipeline.state / 'publish-current.json', prior)
    pipeline.args.prepare_only = True
    publish.publish(pipeline.args)
    journal = publish.marker('publish-current')
    assert journal['activation_started'] is True
    assert journal['pending_sources'] == ['beijing-backend'] and journal['completed'] == ['office']
    assert cloud_backend.prepare.call_args.kwargs['resume'] is True


def test_retry_cannot_erase_uncertainty_of_old_outbound_freeze_receipt(pipeline):
    publish.atomic_json(pipeline.state / 'publish-current.json', {
        'revision': 'a' * 40, 'release_id': 'prior', 'scope': 'office-and-cloud', 'include_singapore': False,
        'status': 'failed', 'outbound': {'status': 'frozen'},
    })
    pipeline.args.prepare_only = True
    publish.publish(pipeline.args)
    journal = publish.marker('publish-current')
    assert journal['release_id'] == 'prior'
    assert journal['activation_started'] is True and journal['legacy_sources_unresolved'] is True


def test_prepare_archives_confirmed_source_evidence_with_release_identity(pipeline):
    confirmation = {'reviewed_by': 'Fixture reviewer', 'evidence': 'Matched archived release', 'revision': 'c' * 40,
                    'journal_sha256': None}
    source_release.prepare.return_value[4]['beijing-backend'] = confirmation
    pipeline.args.prepare_only = True
    publish.publish(pipeline.args)
    journal = publish.marker('publish-current')
    archive = pipeline.state / 'source-confirmation-history' / (journal['release_id'] + '.json')
    assert json.loads(archive.read_text()) == {
        'revision': journal['revision'], 'scope': journal['scope'], 'include_singapore': False,
        'targets': {'beijing-backend': confirmation},
    }
    assert journal['source_confirmations']['beijing-backend'] == confirmation


def test_unresolved_production_source_stops_before_any_release_staging(pipeline):
    source_release.prepare.side_effect = source_release.ProductionSourceUnresolved('missing production receipt')
    with pytest.raises(source_release.ProductionSourceUnresolved, match='missing production receipt'):
        publish.publish(pipeline.args)
    pipeline.prepare.assert_not_called()
    pipeline.outbound_prepare.assert_not_called()
    cloud_backend.prepare.assert_not_called()
    assert not (pipeline.state / 'publish-current.json').exists()


@pytest.mark.parametrize('cloud_only', [False, True])
@pytest.mark.parametrize('include_singapore', [False, True])
def test_publisher_respects_singapore_scope_from_pinned_inventory(pipeline, monkeypatch, capsys, cloud_only, include_singapore):
    from pathlib import Path
    from release_scope import inventory
    deploy = Path(publish.__file__).resolve().parent
    root = publish.ROOT / 'deploy'
    config = inventory(deploy)
    # Simulate a pinned older candidate without the controller's scope metadata.
    old_inventory = {**inventory(root), 'static_targets': config['static_targets']}
    (root / 'platforms.json').write_text(json.dumps(old_inventory))
    pipeline.args.cloud_only = cloud_only
    pipeline.args.include_singapore = include_singapore
    paths = {item['component']: pipeline.state / item['component'] for item in old_inventory['static_targets']}
    publish.build_frontends.return_value = paths
    compare = Mock(return_value={'missing': []})
    monkeypatch.setattr(static_sync, 'remote', compare)
    monkeypatch.setattr(static_sync, 'manifest', Mock(return_value={}))
    static_sync.prepare.side_effect = lambda dist, host, root, transfer, domain: {
        'target': host, 'request': {'root': root, 'host': domain}, 'bytes': 0}
    publish.publish(pipeline.args)
    summary = json.loads((pipeline.state / 'publish-success.json').read_text())
    journal = json.loads((pipeline.state / 'publish-current.json').read_text())
    assert summary['include_singapore'] is journal['include_singapore'] is include_singapore
    prepared = {call.args[-1] for call in static_sync.prepare.call_args_list}
    expected = {'leshine.cloud', 'media.leshine.cloud', 'shop.leshine.cloud'}
    if include_singapore:
        expected |= {'leshine.work', 'pm.leshine.work'}
    assert prepared == expected
    assert {call.args[0]['request']['host'] for call in pipeline.activate.call_args_list} == expected
    assert compare.call_count == (2 if cloud_only and include_singapore else 0)
    assert pipeline.office_activate.called is not cloud_only
    assert colorwork_routing.prepare.call_args.kwargs['include_singapore'] is include_singapore
    assert ('已跳过新加坡：静态站 leshine.work、pm.leshine.work' in capsys.readouterr().out) is not include_singapore


@pytest.mark.parametrize("prepare_only", [True, False])
def test_desktop_protocol_matches_actual_scope_and_terminal_state(pipeline, monkeypatch, capsys, prepare_only):
    monkeypatch.setenv("ARK_DESKTOP_RUN_ID", "a" * 32)
    pipeline.args.prepare_only = prepare_only
    pipeline.command.side_effect = lambda command, **_: "M\tfrontend/src/App.vue" if command[:2] == ["git", "diff"] else ""
    publish.publish(pipeline.args)
    events = [json.loads(line.removeprefix("ARK_DEPLOY_EVENT ")) for line in capsys.readouterr().out.splitlines() if line.startswith("ARK_DEPLOY_EVENT ")]
    assert all(event["run_id"] == "a" * 32 for event in events)
    assert next(event for event in events if event["kind"] == "plan")["files"] == ["M\tfrontend/src/App.vue"]
    terminal = next(event for event in events if event["kind"] == "result")
    assert terminal["status"] == ("prepared" if prepare_only else "succeeded")
    if prepare_only:
        assert not any(event.get("key") == "migration" for event in events)
        pipeline.office_activate.assert_not_called()
    else:
        assert "office" in terminal["completed"] and "singapore-outbound" in terminal["completed"]


def test_desktop_partial_failure_keeps_completed_steps_without_success(pipeline, monkeypatch, capsys):
    monkeypatch.setenv("ARK_DESKTOP_RUN_ID", "a" * 32)
    pipeline.command.side_effect = lambda *_, **__: ""
    pipeline.activate.side_effect = RuntimeError("activation failed")
    with pytest.raises(RuntimeError):
        publish.publish(pipeline.args)
    events = [json.loads(line.removeprefix("ARK_DEPLOY_EVENT ")) for line in capsys.readouterr().out.splitlines() if line.startswith("ARK_DEPLOY_EVENT ")]
    assert any(event.get("key") == "office-activate" and event["status"] == "succeeded" for event in events)
    assert any(event.get("key", "").startswith("static-activate:") and event["status"] == "failed" for event in events)
    assert not any(event["kind"] == "result" for event in events)


def test_failed_static_activation_never_advances_success_marker(pipeline):
    pipeline.activate.side_effect = RuntimeError("activation failed")
    with pytest.raises(RuntimeError, match="activation failed"):
        publish.publish(pipeline.args)
    assert not (pipeline.state / "publish-success.json").exists()


def test_office_preflight_failure_prevents_all_activation(pipeline):
    pipeline.prepare.side_effect = RuntimeError("preflight failed")
    with pytest.raises(RuntimeError, match="preflight failed"):
        publish.publish(pipeline.args)
    pipeline.activate.assert_not_called()
    pipeline.office_activate.assert_not_called()
    pipeline.command.assert_not_called()
    schema_release.migrate.assert_not_called()


def test_prepare_only_never_stops_or_activates_writers(pipeline):
    pipeline.args.prepare_only = True
    publish.publish(pipeline.args)
    pipeline.activate.assert_not_called()
    pipeline.office_activate.assert_not_called()
    schema_release.migrate.assert_not_called()
    colorwork_routing.activate.assert_not_called()
    assert not (pipeline.state / "publish-success.json").exists()
    assert json.loads((pipeline.state / "publish-current.json").read_text())["status"] == "prepared"


def test_colorwork_routes_activate_after_beijing_and_before_static(pipeline, monkeypatch):
    events = []
    monkeypatch.setattr(cloud_backend, "activate", lambda _: events.append("beijing"))
    def route(item, source):
        region = item["payload"]["region"]
        events.append(region)
        return {"region": region}
    monkeypatch.setattr(colorwork_routing, "activate", route)
    pipeline.activate.side_effect = lambda _: events.append("static")
    publish.publish(pipeline.args)
    assert events == ["beijing", "cloud", "office", "static"]


def test_colorwork_failure_never_marks_publish_success(pipeline):
    colorwork_routing.activate.side_effect = RuntimeError("module unavailable")
    with pytest.raises(RuntimeError, match="module unavailable"):
        publish.publish(pipeline.args)
    pipeline.activate.assert_not_called()
    assert not (pipeline.state / "publish-success.json").exists()


@pytest.mark.parametrize('cloud_only', [False, True])
def test_outbound_is_part_of_full_and_cloud_release(pipeline, monkeypatch, cloud_only):
    pipeline.args.cloud_only = cloud_only
    events = []
    def phase(_, action):
        events.append(action)
        return pipeline.receipt(action)
    pipeline.outbound_phase.side_effect = phase
    monkeypatch.setattr(schema_release, 'migrate', lambda *_: events.append('migrate') or [])
    monkeypatch.setattr(cloud_backend, 'activate', lambda _: events.append('backend'))
    pipeline.activate.side_effect = lambda _: events.append('static')
    publish.publish(pipeline.args)
    assert events == ['freeze', *([] if cloud_only else ['migrate']), 'install', 'backend', 'static', 'activate', 'verify']
    summary = json.loads((pipeline.state / 'publish-success.json').read_text())
    assert summary['outbound']['digest'] == hashlib.sha256(b'{}').hexdigest()
    assert 'singapore-outbound' in json.loads((pipeline.state / 'publish-current.json').read_text())['completed']
    pipeline.outbound_prepare.assert_called_once()


@pytest.mark.parametrize('failure', ['freeze', 'install', 'activate', 'verify'])
def test_outbound_failure_blocks_overall_success(pipeline, failure):
    def phase(_, action):
        if action == failure:
            raise RuntimeError('outbound failed')
        return pipeline.receipt(action)
    pipeline.outbound_phase.side_effect = phase
    with pytest.raises(RuntimeError, match='outbound failed'):
        publish.publish(pipeline.args)
    assert not (pipeline.state / 'publish-success.json').exists()
    if failure == 'freeze':
        pipeline.office_activate.assert_not_called()
        schema_release.migrate.assert_not_called()


def test_outbound_prepare_only_never_freezes(pipeline):
    pipeline.args.prepare_only = True
    publish.publish(pipeline.args)
    pipeline.outbound_prepare.assert_called_once()
    pipeline.outbound_phase.assert_not_called()


def test_static_failure_keeps_outbound_paused(pipeline):
    pipeline.activate.side_effect = RuntimeError('static failed')
    with pytest.raises(RuntimeError, match='static failed'):
        publish.publish(pipeline.args)
    assert [call.args[1] for call in pipeline.outbound_phase.call_args_list] == ['freeze', 'install']


def test_required_outbound_cannot_silently_disappear_from_inventory(pipeline):
    inventory = publish.ROOT / 'deploy/platforms.json'
    data = json.loads(inventory.read_text()); data['external_services'] = []
    inventory.write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match='missing from release inventory'):
        publish.publish(pipeline.args)
    assert not (pipeline.state / 'publish-success.json').exists()


def test_failed_release_retains_identity_only_for_same_scope_and_revision(pipeline):
    pipeline.activate.side_effect = RuntimeError('static failed')
    with pytest.raises(RuntimeError):
        publish.publish(pipeline.args)
    first = json.loads((pipeline.state / 'publish-current.json').read_text())['release_id']
    with pytest.raises(RuntimeError):
        publish.publish(pipeline.args)
    assert pipeline.outbound_prepare.call_args.args[2] == first
    pipeline.args.cloud_only = True
    pipeline.outbound_prepare.side_effect = RuntimeError('other release owner')
    with pytest.raises(RuntimeError):
        publish.publish(pipeline.args)
    assert pipeline.outbound_prepare.call_args.args[2] != first
    assert json.loads((pipeline.state / 'publish-current.json').read_text())['release_id'] == first


def test_render_preflight_runs_as_module_before_connector_or_activation():
    # This invocation contract complements the executable failure boundary above.
    import inspect
    source = inspect.getsource(office_release.prepare)
    assert '[python, "-m", "scripts.check_design_image_document_render"]' in source
    assert source.index('schema_check(') < source.index('scripts.check_design_image_document_render') < source.index('connector_changed =')


@pytest.mark.parametrize("failure", ["chain", "stop", "partial-stop", "stop-not-verified", "ddl", "verification"])
def test_migration_failure_preserves_writer_boundary(failure, monkeypatch, tmp_path):
    import migration_runner
    from alembic import command
    from alembic.script import ScriptDirectory
    import app.core.config as config
    import dotenv
    import sqlalchemy

    runtime = config.get_settings()
    monkeypatch.setattr(dotenv, "dotenv_values", lambda _: {"COMMISSION_DB_USER": "isolated-dba", "COMMISSION_DB_PASSWORD": "test-only"})
    connection = Mock()
    def execute(sql):
        value = str(sql)
        result = Mock()
        if value == "SHOW GRANTS":
            result.scalars.return_value = ["GRANT ALL PRIVILEGES ON *.* TO isolated"]
        elif "GET_LOCK" in value:
            result.scalar.return_value = 1
        elif "version_num" in value:
            result.scalars.return_value = ["wrong"]
        return result
    connection.execute.side_effect = execute
    engine = Mock()
    engine.connect.return_value = nullcontext(connection)
    monkeypatch.setattr(sqlalchemy, "create_engine", Mock(return_value=engine))
    monkeypatch.setattr(config, "get_settings", lambda: runtime)
    states = {"first": "running", "second": "running", "inactive": "stopped"}
    journal = tmp_path / "schema-writers.json"
    def control_writer(writer, operation, _nssm):
        # The baseline must survive even a stop command with an uncertain outcome.
        assert json.loads(journal.read_text())["writers"][0]["before"] == "running"
        previous = states[writer["id"]]
        if not (failure == "stop-not-verified" and operation == "stop" and writer["id"] == "first"):
            states[writer["id"]] = "stopped" if operation == "stop" else "running"
        if operation == "stop" and (failure == "stop" or (failure == "partial-stop" and writer["id"] == "second")):
            raise RuntimeError("stop")
        return states[writer["id"]] != previous
    control = Mock(side_effect=control_writer)
    monkeypatch.setattr(schema_release, "control", control)
    monkeypatch.setattr(schema_release, "writer_state", lambda w, _: states[w["id"]])
    upgrade = Mock(side_effect=RuntimeError("ddl") if failure == "ddl" else None)
    monkeypatch.setattr(command, "upgrade", upgrade)
    monkeypatch.setattr(ScriptDirectory, "from_config", Mock(return_value=SimpleNamespace(
        get_heads=lambda: ["head"], iterate_revisions=lambda *_, implicit_base: [] if failure == "chain" else [SimpleNamespace(revision="head")])))
    with pytest.raises(RuntimeError):
        migration_runner.execute({"credential_file": "unused", "action": "apply",
                                  "journal_path": str(journal),
                                  "schema": "head", "pending": ["head"],
                                  "writers": [{"id": "first"}, {"id": "second"}, {"id": "inactive"}], "nssm": "mock"})
    restarted = [call.args[0]["id"] for call in control.call_args_list if call.args[1] == "start"]
    assert "inactive" not in restarted
    before_ddl = failure in ("chain", "stop", "partial-stop", "stop-not-verified")
    assert states == {"first": "running" if before_ddl else "stopped",
                      "second": "running" if before_ddl else "stopped", "inactive": "stopped"}
    assert json.loads(journal.read_text())["status"] == ("restored-before-ddl" if before_ddl else "failed-after-ddl")
    if not before_ddl:
        assert restarted == []
    assert upgrade.call_count == (0 if before_ddl else 1)
    if failure == "chain":
        control.assert_not_called()
    assert any("RELEASE_LOCK" in str(call.args[0]) for call in connection.execute.call_args_list)


@pytest.mark.parametrize("phase", ["stopping", "running-ddl", "failed-after-ddl", "recovery-required", "upgraded"])
def test_incomplete_migration_blocks_retry_before_credentials_or_writer_changes(phase, tmp_path, monkeypatch):
    import dotenv
    import migration_runner
    journal = tmp_path / "schema-writers.json"
    journal.write_text(json.dumps({"status": phase}))
    credentials = Mock()
    monkeypatch.setattr(dotenv, "dotenv_values", credentials)
    control = Mock()
    monkeypatch.setattr(schema_release, "control", control)
    with pytest.raises(RuntimeError, match="requires inspection"):
        migration_runner.execute({"action": "check", "journal_path": str(journal)})
    credentials.assert_not_called()
    control.assert_not_called()


@pytest.mark.parametrize("scope", ["office", "cloud-only"])
def test_database_at_head_does_not_bypass_an_unfinished_release(pipeline, scope):
    pipeline.args.cloud_only = scope == "cloud-only"
    (pipeline.state / "schema-writers.json").write_text(json.dumps({"status": "upgraded", "schema": "head"}))
    with pytest.raises(RuntimeError, match="requires inspection"):
        publish.publish(pipeline.args)
    pipeline.prepare.assert_not_called()
    pipeline.activate.assert_not_called()
    pipeline.office_activate.assert_not_called()


def test_verified_release_closes_migration_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(schema_release, "STATE", tmp_path)
    journal = tmp_path / "schema-writers.json"
    journal.write_text(json.dumps({"status": "upgraded", "schema": "head", "writers": []}))
    schema_release.complete({"schema_changed": True, "schema": "head"})
    schema_release.check_recovery()
    assert json.loads(journal.read_text())["status"] == "completed"


def test_recovery149_rejects_unpinned_or_cloud_only_before_source_preparation(pipeline):
    pipeline.args.recover_migration_149 = True
    pipeline.args.revision = None
    with pytest.raises(RuntimeError, match="pinned"):
        publish.publish(pipeline.args)
    pipeline.args.revision = "a" * 40
    pipeline.args.cloud_only = True
    with pytest.raises(RuntimeError, match="full office/cloud"):
        publish.publish(pipeline.args)
    pipeline.prepare.assert_not_called()


def test_recovery149_prepare_only_propagates_flag_without_migration_or_activation(pipeline, monkeypatch):
    pipeline.args.recover_migration_149 = True
    pipeline.args.revision = "a" * 40
    pipeline.args.prepare_only = True
    monkeypatch.setattr(schema_release, "check_recovery", Mock())
    migrate = Mock()
    monkeypatch.setattr(schema_release, "migrate", migrate)
    publish.publish(pipeline.args)
    assert pipeline.prepare.call_args.kwargs["recover_149"] is True
    assert schema_release.preflight.call_args.args[0]["recover_149"] is True
    migrate.assert_not_called()
    pipeline.activate.assert_not_called()
    pipeline.office_activate.assert_not_called()


def test_extension_changes_rebuild_frontend_and_corrupt_cache_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "ROOT", tmp_path)
    monkeypatch.setattr(publish, "STATE", tmp_path / "state")
    (tmp_path / "state").mkdir()
    extension = tmp_path / "extensions/whatsapp-translation"
    extension.mkdir(parents=True)
    source = extension / "source.js"
    source.write_text("v1")
    (tmp_path / "frontend-pm").mkdir()
    monkeypatch.setattr(publish, "npm_install", Mock())
    monkeypatch.setattr(publish, "npm_command", lambda: "mock-npm")
    def run(args, **kwargs):
        if args[0] == "node":
            return "test-node"
        output = Path(args[-1])
        output.mkdir(parents=True, exist_ok=True)
        (output / ("latest.json" if "package" in args else "index.html")).write_text(source.read_text())
        return ""
    command = Mock(side_effect=run)
    monkeypatch.setattr(publish, "run", command)
    first = publish.build_frontends()
    command.reset_mock()
    assert publish.build_frontends() == first
    assert not any("build" in c.args[0] for c in command.call_args_list)
    source.write_text("v2")
    second = publish.build_frontends()
    assert first["frontend"] != second["frontend"]
    package = next((tmp_path / "state/builds").glob("extension-" + publish.marker("extension")["digest"]))
    (package / "latest.json").write_text("corrupt")
    with pytest.raises(RuntimeError, match="corrupt"):
        publish.build_frontends()


def test_recovery168_prepare_only_keeps_outbound_identity_and_never_activates(pipeline, monkeypatch):
    import migration_recovery168 as recovery
    pipeline.args.recover_migration_168 = True
    pipeline.args.recover_migration_149 = False
    pipeline.args.recover_migration_151 = False
    pipeline.args.revision = "a" * 40
    pipeline.args.prepare_only = True
    monkeypatch.setattr(schema_release, "check_recovery", Mock())
    original = {"revision": recovery.FAILED_REVISION, "release_id": recovery.RELEASE_ID}
    monkeypatch.setattr(recovery, "prepare_release", Mock(return_value=original))
    publish.publish(pipeline.args)
    assert pipeline.outbound_prepare.call_args.args[1:3] == (recovery.FAILED_REVISION, recovery.RELEASE_ID)
    assert pipeline.prepare.call_args.kwargs == {"recover_168": True}
    pipeline.outbound_phase.assert_not_called()
    schema_release.migrate.assert_not_called()
    pipeline.office_activate.assert_not_called()
    cloud_backend.activate.assert_not_called()
    pipeline.activate.assert_not_called()
    journal = json.loads((pipeline.state / "publish-current.json").read_text())
    assert journal["status"] == "prepared"
    assert journal["recovery_original"] == original


def test_registered_portal_is_cloud_only_static_even_on_first_office_release(pipeline, monkeypatch):
    inventory_file = publish.ROOT / 'deploy/platforms.json'
    inventory = json.loads(inventory_file.read_text())
    inventory['static_targets'].append({'component':'frontend-portal', 'host':'portal.test',
        'root':'/var/www/ark-static/customer-orders', 'domain':'orders.example.test', 'backend_owner':'beijing'})
    inventory_file.write_text(json.dumps(inventory))
    assert not (publish.ROOT / 'frontend-portal').exists()
    outputs = {name: publish.ROOT / ('built-' + name) for name in ('frontend', 'frontend-pm', 'frontend-portal')}
    build = Mock(return_value=outputs)
    monkeypatch.setattr(publish, 'build_frontends', build)
    publish.publish(pipeline.args)
    assert build.call_args.kwargs['include_portal'] is True
    assert set(office_release.stage_static.call_args.args[0]) == {'frontend', 'frontend-pm', 'pm-lan'}
    portal = [call for call in static_sync.prepare.call_args_list if call.args[1] == 'portal.test']
    assert len(portal) == 1 and portal[0].args[0] == outputs['frontend-portal']

def test_guard_installation_finishes_before_either_backend_start(pipeline, monkeypatch):
    events = []
    pipeline.outbound_phase.side_effect = lambda _, action: events.append(action) or pipeline.receipt(action)
    schema_release.migrate.side_effect = lambda *_: events.append('migration') or []
    pipeline.office_activate.side_effect = lambda _: events.append('office') or {}
    cloud_backend.activate.side_effect = lambda _: events.append('beijing') or {}
    publish.publish(pipeline.args)
    assert events.index('freeze') < events.index('migration') < events.index('install')
    assert events.index('install') < events.index('office') < events.index('beijing') < events.index('activate') < events.index('verify')


def test_guard_install_failure_never_starts_backend_or_marks_success(pipeline):
    def phase(_, action):
        if action == 'install':
            raise RuntimeError('Guard installation failed')
        return pipeline.receipt(action)
    pipeline.outbound_phase.side_effect = phase
    with pytest.raises(RuntimeError, match='Guard installation failed'):
        publish.publish(pipeline.args)
    pipeline.office_activate.assert_not_called()
    cloud_backend.activate.assert_not_called()
    assert not (pipeline.state / 'publish-success.json').exists()
    assert json.loads((pipeline.state / 'publish-current.json').read_text())['status'] != 'succeeded'


def test_static_prepare_failure_prevents_freeze_and_activation(pipeline, monkeypatch):
    monkeypatch.setattr(static_sync, 'prepare', Mock(side_effect=RuntimeError('staging failed')))
    with pytest.raises(RuntimeError, match='staging failed'):
        publish.publish(pipeline.args)
    pipeline.outbound_phase.assert_not_called()
    pipeline.office_activate.assert_not_called()
    cloud_backend.activate.assert_not_called()
    assert not (pipeline.state / 'publish-success.json').exists()


def test_retention_failure_preserves_verified_application_success(pipeline, monkeypatch):
    pipeline.args.inline_maintenance = True
    import static_retention_release
    import candidate_retention
    def fail(*args, **kwargs):
        candidate_retention.record_success.assert_called_once_with(pipeline.state, 'a' * 40, 'old')
        assert json.loads((pipeline.state / 'publish-current.json').read_text())['status'] == 'succeeded'
        raise RuntimeError('Retention failed')
    monkeypatch.setattr(static_retention_release, 'run', fail)
    with pytest.raises(RuntimeError, match='Retention failed'):
        publish.publish(pipeline.args)
    journal = json.loads((pipeline.state / 'publish-current.json').read_text())
    assert journal['status'] == 'succeeded'
    assert 'Retention failed' in journal['static_retention_error']
    assert json.loads((pipeline.state / 'publish-success.json').read_text())['devlog_ledger']['status'] == 'recorded'


def test_prepare_only_never_runs_retention(pipeline, monkeypatch):
    import static_retention_release
    import candidate_retention
    retention = Mock()
    monkeypatch.setattr(static_retention_release, 'run', retention)
    pipeline.args.prepare_only = True
    publish.publish(pipeline.args)
    retention.assert_not_called()
    candidate_retention.run.assert_not_called()


def test_default_release_defers_maintenance_but_records_rollback_history(pipeline):
    import static_retention_release
    import candidate_retention
    publish.publish(pipeline.args)
    static_retention_release.run.assert_not_called()
    candidate_retention.run.assert_not_called()
    candidate_retention.record_success.assert_called_once()
    receipt = json.loads((pipeline.state / 'publish-success.json').read_text())
    assert receipt['static_retention']['status'] == 'deferred'
    assert receipt['candidate_retention']['status'] == 'deferred'


def test_inline_maintenance_closes_current_release_pending_receipt(pipeline):
    import static_retention_release
    import candidate_retention
    pipeline.args.inline_maintenance = True
    static_retention_release.run.return_value = {'status': 'succeeded'}
    candidate_retention.run.return_value = {'status': 'succeeded'}
    publish.publish(pipeline.args)
    pending = json.loads((pipeline.state / 'maintenance-pending.json').read_text())
    current = json.loads((pipeline.state / 'publish-current.json').read_text())
    assert pending['status'] == 'succeeded'
    assert pending['release_id'] == current['release_id']
    assert pending['revision'] == current['revision']


def test_candidate_cleanup_runs_after_static_retention_and_preserves_app_success_on_failure(pipeline, monkeypatch):
    pipeline.args.inline_maintenance = True
    import candidate_retention
    import static_retention_release
    def fail(*args, **kwargs):
        static_retention_release.run.assert_called_once()
        assert json.loads((pipeline.state / 'publish-current.json').read_text())['status'] == 'succeeded'
        raise RuntimeError('Candidate cleanup blocked')
    monkeypatch.setattr(candidate_retention, 'run', fail)
    with pytest.raises(RuntimeError, match='Candidate cleanup blocked'):
        publish.publish(pipeline.args)
    journal = json.loads((pipeline.state / 'publish-current.json').read_text())
    assert journal['status'] == 'succeeded' and journal['candidate_retention_error'] == 'RuntimeError'


def test_cloud_only_does_not_clean_office_candidates(pipeline):
    import candidate_retention
    pipeline.args.cloud_only = True
    publish.publish(pipeline.args)
    candidate_retention.run.assert_not_called()


def test_cli_timing_binds_resolved_revision_when_no_revision_argument(pipeline):
    publish.publish(pipeline.args)
    record = json.loads(next((pipeline.state / 'timings').glob('*.json')).read_text())
    assert record['revision'] == 'a' * 40 and record['previous'] == 'old'
    assert record['release_id'] == json.loads((pipeline.state / 'publish-current.json').read_text())['release_id']


def test_history_write_failure_is_post_release_maintenance_error(pipeline):
    import candidate_retention
    candidate_retention.record_success.side_effect = OSError('disk full')
    with pytest.raises(OSError):
        publish.publish(pipeline.args)
    journal = json.loads((pipeline.state / 'publish-current.json').read_text())
    assert journal['status'] == 'succeeded' and journal['candidate_retention_error'] == 'OSError'
    candidate_retention.run.assert_not_called()


@pytest.mark.parametrize('field,value',[('release_confirmed',False),('database_fingerprint','f'*64),
                                      ('target_schedule',{'active':1,'enabled':1})])
def test_publish_rejects_forged_verify_before_success_marker(pipeline,monkeypatch,field,value):
    def phase(_,action):
        receipt=pipeline.receipt(action)
        if action=='verify':receipt[field]=value
        return receipt
    pipeline.outbound_phase.side_effect=phase
    complete=Mock();monkeypatch.setattr(schema_release,'complete',complete)
    with pytest.raises(RuntimeError,match='receipt'):
        publish.publish(pipeline.args)
    complete.assert_not_called()
    assert not (pipeline.state/'publish-success.json').exists()


def test_global_release_records_ledger_after_rollback_history(pipeline, monkeypatch):
    import candidate_retention
    import devlog_ledger

    ledger = Mock(side_effect=lambda *args: {"status": "recorded"})
    monkeypatch.setattr(devlog_ledger, "record", ledger)
    def check_order(*args):
        ledger.assert_not_called()
    monkeypatch.setattr(candidate_retention, "record_success", check_order)
    publish.publish(pipeline.args)
    journal = json.loads((pipeline.state / "publish-current.json").read_text())
    assert journal["status"] == "succeeded"
    ledger.assert_called_once_with(pipeline.prepare.return_value, publish.ROOT, journal["revision"],
                                   journal["release_id"], "office-and-cloud")
    assert json.loads((pipeline.state / "publish-success.json").read_text())["devlog_ledger"]["status"] == "recorded"


def test_devlog_failure_keeps_verified_release_successful(pipeline, monkeypatch):
    import devlog_ledger

    monkeypatch.setattr(devlog_ledger, "record", Mock(side_effect=RuntimeError("ledger down")))
    publish.publish(pipeline.args)
    success = json.loads((pipeline.state / "publish-success.json").read_text())
    assert success["devlog_ledger"] == {"status": "failed", "error": "RuntimeError"}
    assert json.loads((pipeline.state / "publish-current.json").read_text())["status"] == "succeeded"
