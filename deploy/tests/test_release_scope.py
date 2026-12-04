"""Exercise prepare and activate with recorded destinations and no network."""

from contextlib import nullcontext
import json
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))
import colorwork_routing
import publish
import source_release
import static_retention_release
import storage_routing
import voucher_routing
from release_scope import inventory


@pytest.mark.parametrize('include_singapore', [False, True])
@pytest.mark.parametrize('prepare_only', [False, True])
@pytest.mark.parametrize('module,regions,extra', [
    (colorwork_routing, ['cloud'], ['office']),
    (storage_routing, ['cloud', 'cloud-ip'], ['office', 'hair', 'video']),
    (voucher_routing, ['cloud'], ['office']),
])
def test_route_scope_in_prepare_and_activate(module, regions, extra, include_singapore, prepare_only,
                                               tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(publish, 'STATE', tmp_path)
    monkeypatch.setattr(publish, 'deployment_lock', nullcontext)
    remote = Mock(side_effect=lambda host, request, *args: {'region': request['region']})
    monkeypatch.setattr(module, 'remote', remote)
    args = [prepare_only]
    if module is colorwork_routing:
        monkeypatch.setattr(source_release, 'clean_revision', Mock(return_value='a' * 40))
    if module is storage_routing:
        probes = tmp_path / 'probes.json'
        probes.write_text('["/uploads/example.png"]')
        args.append(probes)
    module.execute(*args, include_singapore=include_singapore)
    expected = regions + (extra if include_singapore else [])
    if module is voucher_routing and include_singapore:
        expected = extra + regions
    actions = ['prepare'] if prepare_only else ['prepare', 'activate']
    assert [(call.args[1]['action'], call.args[1]['region']) for call in remote.call_args_list] == [
        (action, region) for action in actions for region in expected]
    config = inventory(DEPLOY)
    assert all((call.args[0] in config['opt_in_hosts']['singapore']) == (call.args[1]['region'] in extra)
               for call in remote.call_args_list)
    if not prepare_only and module is storage_routing:
        assert all(call.args[1]['probes'] == ['/uploads/example.png']
                   for call in remote.call_args_list if call.args[1]['action'] == 'activate')
    output = capsys.readouterr().out
    assert ('已跳过新加坡：' in output) is not include_singapore
    assert ('（加 --include-singapore 才更新）' in output) is not include_singapore
    if not include_singapore:
        assert 'leshine.work' in output
        if module is storage_routing:
            assert 'hair.leshine.work、video.leshine.work' in output


@pytest.mark.parametrize('include_singapore', [False, True])
def test_retention_selects_main_frontend_in_scope(include_singapore, tmp_path, monkeypatch, capsys):
    state = tmp_path / '.deploy_state'
    state.mkdir()
    (state / 'publish-current.json').write_text(json.dumps({'status': 'succeeded'}))
    remote = Mock(return_value={})
    monkeypatch.setattr(static_retention_release.static_sync, 'remote', remote)
    static_retention_release.run(tmp_path, DEPLOY.parent, include_office=False, include_singapore=include_singapore)
    expected = ['leshine.work', 'leshine.cloud'] if include_singapore else ['leshine.cloud']
    assert [(call.args[1]['prepare_only'], call.args[1]['host']) for call in remote.call_args_list] == [
        (phase, domain) for phase in (True, False) for domain in expected]
    assert ('已跳过新加坡：旧静态资源清理 leshine.work' in capsys.readouterr().out) is not include_singapore


@pytest.mark.parametrize('entry', ['--recover-colorwork-start-order', '--recover-routing-activation',
                                  '--recover-office-activation', '--finalize-release', '--storage-maintenance'])
def test_legacy_multi_site_entry_requires_opt_in_without_rewriting_checkpoint(entry, tmp_path):
    deploy = tmp_path / 'deploy'
    deploy.mkdir()
    for name in ('publish.py', 'runtime_root.py', 'release_scope.py', 'cloud_backend.py',
                 'static_sync.py', 'desktop_events.py', 'static_retention.py'):
        shutil.copyfile(DEPLOY / name, deploy / name)
    state = tmp_path / '.deploy_state'
    state.mkdir()
    journal = state / 'publish-current.json'
    original = b'{"status":"failed","release_id":"original"}\n'
    journal.write_bytes(original)
    result = subprocess.run([sys.executable, '-X', 'utf8', str(deploy / 'publish.py'), entry, 'unread-plan.json'],
                            cwd=tmp_path, capture_output=True, encoding='utf-8', timeout=10)
    assert result.returncode == 1
    assert '已跳过新加坡：' in result.stderr and '（加 --include-singapore 才更新）' in result.stderr
    assert journal.read_bytes() == original
