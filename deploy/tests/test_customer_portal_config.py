"""Protected overlay and exact migration gate; no remote processes or database."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from customer_portal_backup import BASE, TARGET, RESTORE_CLIENT_SHA256, option, validate_proof, backup_privileges
from customer_portal_config_remote import merge_text, portal_values, service_environment, apply_failure, check_order_readiness, PHASES

REVISION = 'a' * 40
READY = {'enabled': True, 'auth_secret_present': True, 'origin': 'https://shop.leshine.cloud',
    'site_enabled': True, 'pdf_ready': True}


def test_order_readiness_passes_only_for_complete_access():
    check_order_readiness(REVISION, REVISION, READY)


@pytest.mark.parametrize('changes,message', [({'enabled': False}, 'access'), ({'auth_secret_present': False}, 'access'),
    ({'origin': 'https://shop.leshinehair.cloud'}, 'origin'), ({'site_enabled': False}, 'site'),
    ({'pdf_ready': False}, 'PDF')])
def test_order_readiness_rejects_incomplete_runtime(changes, message):
    with pytest.raises(RuntimeError, match=message):
        check_order_readiness(REVISION, REVISION, {**READY, **changes})


def test_order_readiness_rejects_unpinned_release():
    with pytest.raises(RuntimeError, match='pinned'):
        check_order_readiness('b' * 40, REVISION, READY)


def test_enable_orders_is_a_registered_phase_and_cli_choice():
    assert 'enable-orders' in PHASES
    source = (Path(__file__).resolve().parents[1] / 'publish.py').read_text(encoding='utf-8')
    assert "'enable-orders'" in source


def test_enable_orders_overlay_changes_only_order_gates():
    before = 'PORTAL_ENABLED=true\nPORTAL_WRITES_ENABLED=false\nPORTAL_INVOICE_ENABLED=false\nPORTAL_MAIL_ENABLED=false\nPORTAL_AUTH_SECRET=kept\n'
    result = merge_text(before, {'PORTAL_WRITES_ENABLED': 'true', 'PORTAL_INVOICE_ENABLED': 'true', 'PORTAL_ENABLED': 'true'})
    assert 'PORTAL_WRITES_ENABLED=true\n' in result and 'PORTAL_INVOICE_ENABLED=true\n' in result
    assert 'PORTAL_MAIL_ENABLED=false\n' in result and 'PORTAL_AUTH_SECRET=kept\n' in result


def test_overlay_retains_other_settings_and_secret_without_duplicate_key():
    before = '# original\nJWT_SECRET="kept exactly"\nPORTAL_ENABLED=false\nOTHER=x\n'
    result = merge_text(before, {'PORTAL_ENABLED':'true', 'PORTAL_AUTH_SECRET':'generated-server-side'})
    assert '# original\nJWT_SECRET="kept exactly"\n' in result and 'OTHER=x\n' in result
    assert result.count('PORTAL_ENABLED=') == 1 and 'PORTAL_ENABLED=true\n' in result
    assert merge_text(result, {'PORTAL_ENABLED':'true', 'PORTAL_AUTH_SECRET':'generated-server-side'}) == result


def test_backup_option_file_escapes_quote_slash_and_newline():
    assert option('a"b\\c\nd') == '"a\\"b\\\\c\\nd"'


class Result:
    def __init__(self, value): self.value = value
    def scalars(self): return self
    def all(self): return self.value


class Connection:
    def execute(self, query): return Result([BASE])
    def scalar(self, query): return 'owned-uuid'


def proof_file(path, **changes):
    migration = Path(__file__).resolve().parents[2] / 'backend/alembic/versions/183_portal_password_login.py'
    proof = {'database_uuid':'owned-uuid','base':BASE,'target':TARGET,
        'business_rows_and_constraints_unchanged':True,'restore_after_ddl_verified':True,
        'stored_definitions_unchanged':True,'source_stored_definitions_verified':True,
        'source_schema_verified':True,'event_scheduler_remained_off':True,
        'restore_transport':'linux_mysql_ssh_owned_loopback','restore_client_sha256':RESTORE_CLIENT_SHA256,
        'migration_sha256':hashlib.sha256(migration.read_bytes().replace(b'\r\n', b'\n')).hexdigest()}
    proof.update(changes)
    (path / 'customer-portal-upgrade-proof.json').write_text(json.dumps(proof))


def test_exact_actual_upgrade_proof_passes(tmp_path):
    proof_file(tmp_path)
    validate_proof(tmp_path, Connection(), [TARGET], TARGET)


def test_old_production_path_proof_cannot_authorize_current_release(tmp_path):
    proof_file(tmp_path, base='180_settlement_funding_amendment', target='181_portal_password_login')
    with pytest.raises(RuntimeError, match='does not match'):
        validate_proof(tmp_path, Connection(), [TARGET], TARGET)


@pytest.mark.parametrize('pending', [[BASE,TARGET], [TARGET,'182_new'], ['unknown',TARGET]])
def test_longer_chain_cannot_bypass_portal_gate(tmp_path, pending):
    proof_file(tmp_path)
    with pytest.raises(RuntimeError, match='unique'):
        validate_proof(tmp_path, Connection(), pending, TARGET)


@pytest.mark.parametrize('changes', [{'database_uuid':'other'}, {'restore_after_ddl_verified':'false'},
    {'migration_sha256':'0'*64}, {'business_rows_and_constraints_unchanged':False},
    {'stored_definitions_unchanged':False}, {'source_stored_definitions_verified':'true'},
    {'source_schema_verified':None}, {'event_scheduler_remained_off':'true'},
    {'restore_transport':'windows_mysql'}, {'restore_client_sha256':'0'*64}])
def test_unmatched_or_unverified_recovery_proof_rejects(tmp_path, changes):
    proof_file(tmp_path, **changes)
    with pytest.raises(RuntimeError, match='does not match'):
        validate_proof(tmp_path, Connection(), [TARGET], TARGET)


@pytest.mark.parametrize('content', ['export PORTAL_AUTH_SECRET=retained', 'export\tPORTAL_AUTH_SECRET=retained', 'portal_auth_secret=retained',
    'PORTAL_AUTH_SECRET=one\nportal_auth_secret=two', 'PORTAL_AUTH_SECRET=one\nPORTAL_AUTH_SECRET=two'])
def test_noncanonical_durable_key_rejected_before_generation(content):
    with pytest.raises(RuntimeError, match='Noncanonical'):
        portal_values(content)


def test_quoted_canonical_durable_key_is_retained():
    assert portal_values('PORTAL_AUTH_SECRET="kept"\nPORTAL_CSRF_KEYS=\'{"v1":"kept"}\'')['PORTAL_AUTH_SECRET'] == 'kept'


@pytest.mark.parametrize('phase', ['stop-orders', 'close'])
def test_stop_failure_keeps_closed_configuration_and_pauses_service(phase):
    called = []
    assert apply_failure(phase, lambda: called.append('reopen'), lambda: called.append('stop')) == 'failed_paused'
    assert called == ['stop']


@pytest.mark.parametrize('key', [b'portal_writes_enabled', b'PoRtAl_EnAbLeD'])
def test_case_insensitive_service_override_rejected(monkeypatch, key):
    import customer_portal_config_remote as remote
    monkeypatch.setattr(remote.subprocess, 'check_output', lambda *a, **k: '42')
    monkeypatch.setattr(Path, 'read_bytes', lambda self: key + b'=true\0')
    with pytest.raises(RuntimeError, match='overrides'):
        service_environment()


def test_closing_already_paused_backend_does_not_require_or_start_process(monkeypatch):
    import customer_portal_config_remote as remote
    monkeypatch.setattr(remote.subprocess, 'check_output', lambda *a, **k: '0')
    assert service_environment(allow_stopped=True) is None


def test_configuration_probe_uses_the_service_identity(monkeypatch):
    import customer_portal_config_remote as remote
    from types import SimpleNamespace
    captured = []
    monkeypatch.setattr(remote.subprocess, 'run', lambda *a, **kw: captured.append(kw) or SimpleNamespace(returncode=0, stdout='{}'))
    remote.runtime_probe({'SAFE_TEST':'value'}, (1000,1000))
    assert captured[0]['user'] == 1000 and captured[0]['group'] == 1000 and captured[0]['extra_groups'] == []


def test_private_temporary_is_unique_and_never_overwrites_existing_file(tmp_path, monkeypatch):
    import customer_portal_config_remote as remote
    monkeypatch.setattr(remote, 'ENV', tmp_path / '.env')
    monkeypatch.setattr(remote.os, 'chown', lambda *args: None, raising=False)
    existing = tmp_path / '.env.portal-next'; existing.write_text('unrelated')
    first = remote.private_next(b'isolated-test-content', (1,1))
    second = remote.private_next(b'other', (1,1))
    assert first != second and first.name.startswith('.env.portal-')
    assert first.read_bytes() == b'isolated-test-content' and existing.read_text() == 'unrelated'


@pytest.mark.parametrize('grants', [
    ['GRANT SELECT, EVENT, TRIGGER, SHOW VIEW ON `different_db`.* TO hidden'],
    ['GRANT SELECT ON `commission_db`.* TO hidden'],
    ['GRANT ALL PRIVILEGES ON `commission_db`.* TO hidden']])
def test_backup_rejects_missing_object_visibility_before_dump(grants):
    with pytest.raises(RuntimeError, match='backup privileges'):
        backup_privileges(grants, 'commission_db')


def test_backup_definition_privileges_are_not_mistaken_for_migration_only_privileges():
    backup_privileges(['GRANT SELECT, SHOW VIEW, EVENT, TRIGGER ON `commission_db`.* TO hidden',
        'GRANT SHOW_ROUTINE ON *.* TO hidden'], 'commission_db')


def test_backup_partial_revoke_cannot_be_hidden_by_global_grant():
    with pytest.raises(RuntimeError, match='partial revokes'):
        backup_privileges(['GRANT ALL PRIVILEGES ON *.* TO hidden',
            'REVOKE SELECT ON `commission_db`.* FROM hidden'], 'commission_db')


def test_runtime_probe_embedded_script_compiles(monkeypatch):
    import customer_portal_config_remote as remote
    from types import SimpleNamespace
    def run(command, **kwargs):
        compile(command[2], '<portal-runtime-probe>', 'exec')
        return SimpleNamespace(returncode=0, stdout='{}')
    monkeypatch.setattr(remote.subprocess, 'run', run)
    remote.runtime_probe({'SAFE_TEST': 'value'})


@pytest.mark.parametrize('live', [None, 'b' * 40])
def test_config_controller_and_live_application_are_pinned_separately(tmp_path, monkeypatch, live):
    import customer_portal_site as controller
    import contextlib
    from types import SimpleNamespace
    here = tmp_path / 'deploy'; (here / 'nginx').mkdir(parents=True)
    (here / 'nginx/customer-orders.conf.template').write_text('__PORTAL_DOMAIN__')
    (here / 'customer_portal_site_remote.py').write_text('safe')
    (here / 'customer_portal_config_remote.py').write_text('safe')
    monkeypatch.setattr(controller, 'HERE', here)
    monkeypatch.setattr(controller.subprocess, 'check_output', lambda args, **kw: '' if args[1] == 'status' else REVISION)
    writes, requests = [], []
    monkeypatch.setitem(sys.modules, 'publish', SimpleNamespace(deployment_lock=contextlib.nullcontext,
        STATE=tmp_path, atomic_json=lambda path, value: writes.append(value)))
    def remote(host, script, request, **kwargs):
        requests.append(request)
        return SimpleNamespace(returncode=0, stdout=json.dumps({'application_revision': live or REVISION, 'status': 'validated'}))
    monkeypatch.setattr(controller, 'remote_python', remote)
    controller.execute('enable-orders', REVISION, config=True, application_revision=live)
    assert requests == [{'phase': 'enable-orders', 'revision': live or REVISION}]
    assert writes[0]['revision'] == REVISION
    assert writes[0]['application_revision'] == (live or REVISION)


@pytest.mark.parametrize('config,live', [(True, 'short'), (False, 'b' * 40)])
def test_config_invalid_live_pin_rejected_before_remote(monkeypatch, config, live):
    import customer_portal_site as controller
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, 'publish', SimpleNamespace())
    monkeypatch.setattr(controller.subprocess, 'check_output', lambda args, **kw: '' if args[1] == 'status' else REVISION)
    monkeypatch.setattr(controller, 'remote_python', lambda *a, **kw: pytest.fail('must not call remote'))
    with pytest.raises(RuntimeError, match='Application revision'):
        controller.execute('enable-orders', REVISION, config=config, application_revision=live)
