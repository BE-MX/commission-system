from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.auth.models import ArkUser
from app.whatsapp import access, event_sync, identity, lifecycle, service
from app.whatsapp.models import WhatsAppAccount, WhatsAppMessage, WhatsAppMessageSource, WhatsAppPullCursor, WhatsAppBodyGrant, WhatsAppBindSession
from tests.test_customer_workflow import _user, _grant_permission
from sqlalchemy import event


@pytest.fixture
def account(db):
    owner = _user(db, 9601)
    _grant_permission(db, owner.id, 'whatsapp:read')
    _grant_permission(db, owner.id, 'whatsapp:write')
    row = WhatsAppAccount(account_uid='wa_test', ark_user_id=owner.id, provider='baileys', status='active',
        consent_state='active', consent_version=3, session_generation=2, crm_shared=False)
    db.add(row); db.commit()
    return row


def msg(key='a', *, participant=None, from_me=False, jid='test@s.whatsapp.net', revision=1, deleted=False):
    return {'account_uid': 'wa_test', 'source_key': {'remoteJid': jid, 'id': key, 'fromMe': from_me, 'participant': participant},
        'source_revision': revision, 'direction': 'outbound' if from_me else 'inbound',
        'content_type': 'text', 'content_text': 'synthetic test content', 'sent_at': '2026-10-12T16:00:00Z',
        'deleted_at': '2026-10-12T16:00:05Z' if deleted else None, 'attachments': []}


def page(account, payloads):
    return {'items': [{'sequence': n + 1, 'kind': 'message', 'payload': payload} for n, payload in enumerate(payloads)],
        'next_cursor': 'event_cursor_2', 'has_more': False, 'account': {'account_uid': account.account_uid,
        'ark_user_id': account.ark_user_id, 'session_generation': account.session_generation,
        'consent_version': str(account.consent_version), 'status': 'active', 'connection_state': 'online'}}


def stub(monkeypatch, data):
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: SimpleNamespace(pull_changes=lambda *args: deepcopy(data)))


def test_overlap_same_second_late_arrival_and_replay(db, account, monkeypatch):
    items = [msg('a'), msg('b'), msg('a')]
    items[1]['sent_at'] = '2026-10-11T16:00:00Z'  # late arrival has older event time
    stub(monkeypatch, page(account, items))
    event_sync.pull_changes(db, account.account_uid, 100); db.commit()
    event_sync.pull_changes(db, account.account_uid, 100); db.commit()
    assert db.query(WhatsAppMessage).count() == 2
    assert db.query(WhatsAppMessageSource).count() == 2
    assert db.query(WhatsAppPullCursor).one().cursor_value == 'event_cursor_2'
    assert db.query(WhatsAppMessage).filter_by(external_message_id='bai_' + db.query(WhatsAppMessageSource).first().source_digest).first().sent_at == datetime(2026, 10, 13, 0, 0)


def test_transaction_failure_does_not_advance_cursor(db, account, monkeypatch):
    stub(monkeypatch, page(account, [msg()]))
    monkeypatch.setattr(service, '_upsert_message', lambda *args: (_ for _ in ()).throw(RuntimeError('injected storage failure')))
    with pytest.raises(RuntimeError):
        event_sync.pull_changes(db, account.account_uid, 100)
    db.rollback()
    assert db.query(WhatsAppMessage).count() == 0
    assert db.query(WhatsAppPullCursor).count() == 0


def test_tombstone_before_history_never_revives(db, account, monkeypatch):
    stub(monkeypatch, page(account, [msg(revision=2, deleted=True), msg(revision=1)]))
    event_sync.pull_changes(db, account.account_uid, 100); db.commit()
    row = db.query(WhatsAppMessage).one()
    assert row.deleted_at and row.content_text is None and row.content_preview is None
    assert row.source_revision == 2
    assert row.raw_payload['content_text'] is None


def test_edited_content_resists_old_append(db, account, monkeypatch):
    latest = msg(revision=4); latest['content_text'] = 'edited synthetic text'
    stub(monkeypatch, page(account, [latest, msg(revision=3)]))
    event_sync.pull_changes(db, account.account_uid, 100)
    assert db.query(WhatsAppMessage).one().content_text == 'edited synthetic text'


def test_complete_source_key_separates_group_participants_and_directions(db, account):
    for payload in [msg(jid='group@g.us', participant='one@s.whatsapp.net'), msg(jid='group@g.us', participant='two@s.whatsapp.net'), msg(from_me=True)]:
        service._upsert_message(db, account.account_uid, identity.resolve_message(db, account.account_uid, payload))
        db.flush()
    assert db.query(WhatsAppMessage).count() == 3


def test_verified_legacy_direct_key_keeps_message_uid(db, account):
    old = WhatsAppMessage(message_uid='preserved-old-uid', account_uid=account.account_uid,
        external_message_id='false_test@c.us_a', direction='inbound', content_text='old')
    db.add(old); db.flush()
    resolved = identity.resolve_message(db, account.account_uid, msg())
    assert resolved['message_uid'] == old.message_uid
    assert resolved['external_message_id'] == old.external_message_id
    assert resolved['identity_state'] == 'exact'


def test_lid_alias_is_not_phone_or_guess_match(db, account):
    payload = msg(jid='unknown@lid')
    result = identity.resolve_message(db, account.account_uid, payload)
    assert result['identity_state'] == 'unverified'
    assert result['source_key']['remoteJid'] == 'unknown@lid'


@pytest.mark.parametrize('field,value', [('consent_version', 1), ('session_generation', 1), ('ark_user_id', 99)])
def test_stale_or_wrong_account_feed_denied(db, account, monkeypatch, field, value):
    data = page(account, [msg()]); data['account'][field] = value
    stub(monkeypatch, data)
    with pytest.raises((PermissionError, ValueError)):
        event_sync.pull_changes(db, account.account_uid, 100)
    assert db.query(WhatsAppMessage).count() == 0


def test_owner_disabled_during_fetch_denies_commit(db, account, monkeypatch):
    data = page(account, [msg()])
    def fetch(*args):
        db.get(ArkUser, account.ark_user_id).is_active = False
        db.flush()
        return data
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: SimpleNamespace(pull_changes=fetch))
    with pytest.raises(PermissionError):
        event_sync.pull_changes(db, account.account_uid, 100)
    db.rollback()
    assert db.query(WhatsAppMessage).count() == 0


def test_disabled_callback_is_sticky_after_employee_reactivation(db, account):
    owner = db.get(ArkUser, account.ark_user_id); owner.is_active = False; db.commit()
    assert access.authorization_snapshot(db, account.account_uid)['allowed'] is False
    owner.is_active = True; db.commit()
    assert access.authorization_snapshot(db, account.account_uid)['allowed'] is False
    assert account.consent_state == 'paused'


def test_explicit_reader_grant_expires_with_version(db, account):
    reader = _user(db, 9602); _grant_permission(db, reader.id, 'whatsapp:read')
    db.add(WhatsAppBodyGrant(account_uid=account.account_uid, user_id=reader.id, consent_version=account.consent_version)); db.flush()
    access.require_body(db, account, reader.id)
    account.consent_version += 1; db.flush()
    with pytest.raises(PermissionError):
        access.require_body(db, account, reader.id)


def test_qr_never_persisted(db, account):
    session = service._upsert_bind_session(db, {'bind_session_uid': 'bind_test', 'account_uid': account.account_uid,
        'ark_user_id': account.ark_user_id, 'status': 'pending', 'qr_code_url': 'synthetic-qr', 'expires_at': '2026-10-13T00:01:00+08:00'}, account.ark_user_id)
    db.commit()
    assert session.qr_code_url is None
    assert 'qr_code_url' not in session.last_payload
    assert getattr(session, '_transient_qr') == 'synthetic-qr'


def test_stale_bind_status_cannot_replace_owner_phone_confirmation(db, account):
    stale = {'account_uid': account.account_uid, 'ark_user_id': account.ark_user_id, 'status': 'active',
        'session_generation': account.session_generation, 'consent_version': account.consent_version}
    account.status = 'revoked'; account.consent_state = 'revoked'; account.consent_version += 1
    account.raw_payload = {'revoke_state': 'owner_confirmed'}; db.commit()
    service._upsert_account(db, stale, account.ark_user_id)
    assert account.status == 'revoked' and account.raw_payload['revoke_state'] == 'owner_confirmed'


def test_stale_cached_account_is_refreshed_before_status_readback(db, account):
    from sqlalchemy.orm import Session
    account.status = 'binding'; db.commit()
    stale = {'account_uid': account.account_uid, 'ark_user_id': account.ark_user_id, 'status': 'active',
        'session_generation': account.session_generation, 'consent_version': account.consent_version}
    assert account.status == 'binding'
    with Session(bind=db.get_bind()) as second:
        current = second.query(WhatsAppAccount).filter_by(account_uid=account.account_uid).one()
        current.status = 'revoke_pending'; current.consent_state = 'revoked'; current.consent_version += 1
        second.commit()
    assert account.status == 'binding'  # ORM cache contains a stale object.
    service._upsert_account(db, stale, account.ark_user_id)
    db.commit()
    assert account.status == 'revoke_pending' and account.consent_state == 'revoked'


def test_revoke_unknown_remote_stays_pending_and_no_second_post(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    calls = []
    class Client:
        def revoke_account(self, uid):
            calls.append(uid)
            assert db.get(WhatsAppAccount, account.id).consent_state == 'revoked'
            raise ConnectorError('uncertain')
        def get_account(self, uid):
            return {'status': 'revoked'}  # status alone is not proof of remote logout
    monkeypatch.setattr(lifecycle, 'WhatsAppConnectorClient', Client)
    result = lifecycle.revoke(db, account.account_uid, {'sub': str(account.ark_user_id)})
    assert result.status == 'revoke_pending'
    assert calls == [account.account_uid]


def test_bind_timeout_reads_exact_reserved_operation_once(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    calls = []
    class Client:
        def create_bind_session(self, user_id, **operation):
            calls.append(('post', operation))
            assert db.query(WhatsAppBindSession).filter_by(bind_session_uid=operation['bind_session_uid']).one()
            raise ConnectorError('timeout')
        def get_bind_session(self, uid):
            calls.append(('get', uid))
            return {'bind_session_uid': uid, 'account_uid': account.account_uid, 'ark_user_id': account.ark_user_id, 'status': 'pending'}
    monkeypatch.setattr(lifecycle, 'WhatsAppConnectorClient', Client)
    result = lifecycle.bind(db, {'sub': str(account.ark_user_id)}, account_uid=account.account_uid, company_account=True, crm_shared=False)
    assert result.account_uid == account.account_uid
    assert [call[0] for call in calls] == ['post', 'get']
    assert calls[0][1]['bind_session_uid'] == calls[1][1]


def test_automatic_sync_reads_protected_pause_metadata_after_feed_rejection(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    class Client:
        def pull_changes(self, *args):
            raise ConnectorError('account_paused', status_code=403)
        def get_account(self, uid):
            return {'account_uid': uid, 'ark_user_id': account.ark_user_id,
                'session_generation': account.session_generation, 'consent_version': account.consent_version,
                'status': 'paused', 'connector_status': 'protected_pause', 'last_error_code': 'disk_capacity',
                'needs_user_action': True, 'coverage': {'gap_reason': 'disk_capacity'}}
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', Client)
    monkeypatch.setattr(service, 'WhatsAppConnectorClient', Client)
    stats = service.auto_sync_accounts(db, provider='baileys')
    assert stats['error'] == 1
    # A connector safety stop is not a consent decision: Ark keeps consent active.
    assert account.status == 'protected' and account.connector_status == 'protected_pause'
    assert account.consent_state == 'active'
    assert account.raw_payload['gap_reason'] == 'disk_capacity' and account.raw_payload['needs_user_action']
    snapshot = access.authorization_snapshot(db, account.account_uid)
    assert snapshot['allowed'] is True and account.consent_version == 3


def test_automatic_sync_keeps_tracking_pending_405_and_pulls_messages_after_recovery(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError

    account.status = 'protected'
    account.last_error = 'connection_405_retry_pending'
    db.commit()
    recovered = page(account, [msg()])
    metadata = {**recovered['account'], 'status': 'paused', 'connector_status': 'protected_pause',
                'last_error_code': 'connection_405_retry_pending'}
    reads = []

    def get_account(uid):
        reads.append(uid)
        if len(reads) == 1:
            raise ConnectorError('status temporarily unavailable', status_code=503)
        return metadata

    monkeypatch.setattr(service, 'WhatsAppConnectorClient', lambda: SimpleNamespace(get_account=get_account))
    stub(monkeypatch, recovered)
    unavailable = service.auto_sync_accounts(db, provider='baileys')
    assert unavailable['error'] == 1
    assert account.last_error == 'connection_405_retry_pending'

    waiting = service.auto_sync_accounts(db, provider='baileys')
    assert waiting['error'] == 0 and waiting['messages'] == 0
    assert account.status == 'protected'
    assert db.query(WhatsAppMessage).count() == 0

    metadata = {**recovered['account'], 'connector_status': 'connected'}
    synced = service.auto_sync_accounts(db, provider='baileys')
    assert synced['error'] == 0 and synced['messages'] == 1
    assert reads == [account.account_uid] * 3
    assert account.status == 'active' and account.consent_state == 'active'
    assert db.query(WhatsAppMessage).count() == 1


def test_automatic_sync_stops_polling_after_a_405_retry_fails(db, account, monkeypatch):
    account.status = 'protected'
    account.last_error = 'connection_405_retry_pending'
    db.commit()
    metadata = {**page(account, [])['account'], 'status': 'paused', 'connector_status': 'protected_pause',
                'last_error_code': 'protected_pause'}
    monkeypatch.setattr(service, 'WhatsAppConnectorClient', lambda: SimpleNamespace(get_account=lambda uid: metadata))
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: pytest.fail('Unexpected feed request'))
    assert service.auto_sync_accounts(db, provider='baileys')['accounts'] == 1
    assert account.status == 'protected' and account.last_error == 'protected_pause'
    assert service.auto_sync_accounts(db, provider='baileys')['accounts'] == 0


def test_stale_405_status_does_not_reverse_a_manual_recovery(db, account, monkeypatch):
    account.status = 'protected'
    account.last_error = 'connection_405_retry_pending'
    db.commit()
    stale = {**page(account, [])['account'], 'status': 'paused', 'connector_status': 'protected_pause',
             'last_error_code': 'protected_pause'}

    def get_account(uid):
        account.status = 'active'
        account.connector_status = 'connected'
        account.last_error = None
        db.commit()
        return stale

    monkeypatch.setattr(service, 'WhatsAppConnectorClient', lambda: SimpleNamespace(get_account=get_account))
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: pytest.fail('Unexpected feed request'))
    service.auto_sync_accounts(db, provider='baileys')
    assert account.status == 'active' and account.connector_status == 'connected'


@pytest.mark.parametrize('cause', ['disk_capacity', 'protected_pause'])
def test_automatic_sync_does_not_poll_pauses_without_an_automatic_retry(db, account, monkeypatch, cause):
    account.status = 'protected'
    account.last_error = cause
    db.commit()
    monkeypatch.setattr(service, 'WhatsAppConnectorClient', lambda: pytest.fail('Unexpected connector request'))
    assert service.auto_sync_accounts(db, provider='baileys')['accounts'] == 0


def test_owner_resumes_protected_collection_without_changing_consent(db, account, monkeypatch):
    account.status = 'protected'
    db.commit()
    calls = []
    class Client:
        def reauthorize_account(self, uid):
            calls.append(uid)
            return {'account_uid': uid, 'ark_user_id': account.ark_user_id,
                'session_generation': account.session_generation, 'consent_version': str(account.consent_version),
                'status': 'active', 'connector_status': 'reconnecting', 'coverage': {'gap_reason': 'disk_capacity'}}
    monkeypatch.setattr(lifecycle, 'WhatsAppConnectorClient', Client)
    result = lifecycle.resume_collection(db, account.account_uid, {'sub': str(account.ark_user_id)})
    db.commit()
    assert calls == [account.account_uid]
    assert result.status == 'active' and result.consent_state == 'active' and result.consent_version == 3
    account.status = 'active'
    db.commit()
    with pytest.raises(ValueError):
        lifecycle.resume_collection(db, account.account_uid, {'sub': str(account.ark_user_id)})


def test_callback_and_feed_apply_use_shared_locks_on_shared_rows(db, account, monkeypatch):
    modes = []
    def record(execution):
        arg = getattr(execution.statement, '_for_update_arg', None)
        if arg is not None:
            tables = {getattr(col, 'name', '') for col in execution.statement.get_final_froms()}
            modes.append((tuple(sorted(tables)), bool(arg.read)))
    event.listen(db, 'do_orm_execute', record)
    try:
        access.authorization_snapshot(db, account.account_uid)
        stub(monkeypatch, page(account, [msg()]))
        event_sync.pull_changes(db, account.account_uid, 100)
    finally:
        event.remove(db, 'do_orm_execute', record)
    exclusive = {tables for tables, read in modes if not read}
    for shared in ('ark_users', 'ark_user_roles', 'ark_role_permissions', 'ark_whatsapp_accounts'):
        assert not any(shared in tables for tables in exclusive), (shared, modes)


@pytest.mark.parametrize('status,detail', [(404, 'wrong_service'), (503, 'authorization_unavailable')])
def test_bind_missing_operation_preserves_original_connector_failure(db, account, monkeypatch, status, detail):
    from app.whatsapp.connector_client import ConnectorError
    calls = []
    failure = ConnectorError(f'Connector 返回错误: HTTP {status} - {detail}', status_code=status)
    class Client:
        def create_bind_session(self, user_id, **operation):
            calls.append(('post', operation['bind_session_uid']))
            raise failure
        def get_bind_session(self, uid):
            calls.append(('get', uid))
            raise ConnectorError('bind_session_not_found', status_code=404)
    monkeypatch.setattr(lifecycle, 'WhatsAppConnectorClient', Client)
    with pytest.raises(ConnectorError) as caught:
        lifecycle.bind(db, {'sub': str(account.ark_user_id)}, account_uid=account.account_uid,
                       company_account=True, crm_shared=False)
    assert caught.value is failure
    assert calls == [('post', calls[0][1]), ('get', calls[0][1])]
    assert db.query(WhatsAppBindSession).one().status == 'error'


def test_bind_unavailable_readback_retains_reservation_without_reposting(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    calls = []
    class Client:
        def create_bind_session(self, user_id, **operation):
            calls.append(('post', operation['bind_session_uid']))
            raise ConnectorError('timeout')
        def get_bind_session(self, uid):
            calls.append(('get', uid))
            raise ConnectorError('unavailable', status_code=503)
    monkeypatch.setattr(lifecycle, 'WhatsAppConnectorClient', Client)
    for _ in range(2):
        with pytest.raises(ConnectorError, match='unavailable'):
            lifecycle.bind(db, {'sub': str(account.ark_user_id)}, account_uid=account.account_uid,
                           company_account=True, crm_shared=False)
    assert calls == [('post', calls[0][1]), ('get', calls[0][1]), ('get', calls[0][1])]
    assert db.query(WhatsAppBindSession).one().status == 'pending'


def test_crm_projection_failure_keeps_message_and_is_counted(db, account, monkeypatch):
    from app.whatsapp import crm_sync
    monkeypatch.setattr(crm_sync, 'project_changed_message',
                        lambda *args: (_ for _ in ()).throw(RuntimeError('injected crm failure')))
    stub(monkeypatch, page(account, [msg('a'), msg('b')]))
    event_sync.pull_changes(db, account.account_uid, 100); db.commit()
    assert db.query(WhatsAppMessage).count() == 2
    assert db.query(WhatsAppPullCursor).one().cursor_value == 'event_cursor_2'
    assert account.raw_payload['crm_projection_failed'] == 2


def test_storage_error_quarantines_one_event_and_replay_rewinds_cursor(db, account, monkeypatch):
    from sqlalchemy.exc import IntegrityError
    original = service._upsert_message
    def flaky(db_, uid, payload):
        if payload['source_key']['id'] == 'bad':
            raise IntegrityError('insert', {}, Exception('synthetic constraint'))
        return original(db_, uid, payload)
    monkeypatch.setattr(service, '_upsert_message', flaky)
    stub(monkeypatch, page(account, [msg('a'), msg('bad'), msg('c')]))
    event_sync.pull_changes(db, account.account_uid, 100); db.commit()
    assert db.query(WhatsAppMessage).count() == 2
    assert account.raw_payload['quarantine_from_sequence'] == 2
    assert account.raw_payload['gap_reason'] == 'invalid_payload'
    assert event_sync.replay_quarantined(db, account.account_uid, account.ark_user_id) == 2
    db.commit()
    assert db.query(WhatsAppPullCursor).one().cursor_value == '1'
    monkeypatch.setattr(service, '_upsert_message', original)
    event_sync.pull_changes(db, account.account_uid, 100); db.commit()
    assert db.query(WhatsAppMessage).count() == 3
    assert account.raw_payload['quarantine_from_sequence'] is None
    assert account.raw_payload['gap_reason'] is None
    with pytest.raises(ValueError):
        event_sync.replay_quarantined(db, account.account_uid, account.ark_user_id)


def test_database_outage_is_not_quarantined(db, account, monkeypatch):
    from sqlalchemy.exc import OperationalError
    monkeypatch.setattr(service, '_upsert_message',
                        lambda *args: (_ for _ in ()).throw(OperationalError('insert', {}, Exception('gone away'))))
    stub(monkeypatch, page(account, [msg()]))
    with pytest.raises(OperationalError):
        event_sync.pull_changes(db, account.account_uid, 100)
    db.rollback()
    assert db.query(WhatsAppPullCursor).count() == 0


def test_feed_fetch_does_not_hold_row_locks_needed_by_connector_callback(db, account, monkeypatch):
    locking_reads = []
    def record(execution):
        if getattr(execution.statement, '_for_update_arg', None) is not None:
            locking_reads.append(execution.statement)
    event.listen(db, 'do_orm_execute', record)
    def fetch(*args):
        assert locking_reads == [], 'connector callback would wait on the caller row lock'
        return page(account, [msg()])
    try:
        monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: SimpleNamespace(pull_changes=fetch))
        event_sync.pull_changes(db, account.account_uid, 100)
        assert locking_reads, 'apply must still serialize writes and recheck live authorization'
    finally:
        event.remove(db, 'do_orm_execute', record)


def test_feed_changed_consent_during_fetch_cannot_apply(db, account, monkeypatch):
    original = page(account, [msg()])
    def fetch(*args):
        account.consent_version += 1
        db.flush()
        return original
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: SimpleNamespace(pull_changes=fetch))
    with pytest.raises(PermissionError):
        event_sync.pull_changes(db, account.account_uid, 100)
    assert db.query(WhatsAppMessage).count() == 0


def test_concurrent_feed_cursor_advance_cannot_be_rewound(db, account, monkeypatch):
    def fetch(*args):
        cursor = service._get_cursor(db, account.account_uid, 'events', 'global')
        cursor.cursor_value = 'newer_cursor'
        db.flush()
        return page(account, [msg()])
    monkeypatch.setattr(event_sync, 'WhatsAppConnectorClient', lambda: SimpleNamespace(pull_changes=fetch))
    with pytest.raises(ValueError, match='游标'):
        event_sync.pull_changes(db, account.account_uid, 100)
    assert db.query(WhatsAppMessage).count() == 0
    assert db.query(WhatsAppPullCursor).one().cursor_value == 'newer_cursor'


def test_paused_binding_returns_terminal_status_instead_of_repeated_query_error(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    session = WhatsAppBindSession(bind_session_uid='bind_paused', account_uid=account.account_uid,
                                 ark_user_id=account.ark_user_id, status='pending')
    db.add(session); db.commit()
    metadata = page(account, [])['account']
    metadata.update(status='paused', connector_status='protected_pause', last_error_code='authorization_unavailable')
    class Client:
        def get_bind_session(self, uid):
            raise ConnectorError('account_paused', status_code=403)
        def get_account(self, uid):
            return metadata
    monkeypatch.setattr(service, 'WhatsAppConnectorClient', Client)
    result = service.refresh_bind_session(db, session.bind_session_uid)
    assert result.status == 'protected'
    assert result.qr_code_url is None
    assert account.last_error == 'authorization_unavailable'


def test_pending_rebind_readback_releases_owner_lock_before_callback(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    pending = WhatsAppBindSession(bind_session_uid='bind_pending', account_uid=account.account_uid,
                                 ark_user_id=account.ark_user_id, status='pending')
    db.add(pending); db.commit()
    held = []
    def record(execution):
        if getattr(execution.statement, '_for_update_arg', None) is not None:
            held.append(execution.statement)
    def release(*args):
        held.clear()
    class Client:
        def get_bind_session(self, uid):
            assert not held, 'authorization callback needs the account lock held by owned_account'
            raise ConnectorError('temporary_unavailable', status_code=503)
    event.listen(db, 'do_orm_execute', record)
    event.listen(db, 'after_commit', release)
    try:
        monkeypatch.setattr(lifecycle, 'WhatsAppConnectorClient', Client)
        with pytest.raises(ConnectorError):
            lifecycle.bind(db, {'sub': str(account.ark_user_id)}, account_uid=account.account_uid,
                           company_account=True, crm_shared=False)
    finally:
        event.remove(db, 'do_orm_execute', record)
        event.remove(db, 'after_commit', release)


def test_stale_pause_metadata_cannot_stop_current_binding(db, account, monkeypatch):
    from app.whatsapp.connector_client import ConnectorError
    session = WhatsAppBindSession(bind_session_uid='bind_current', account_uid=account.account_uid,
                                 ark_user_id=account.ark_user_id, status='pending')
    db.add(session); db.commit()
    metadata = page(account, [])['account']
    metadata.update(status='paused', session_generation=account.session_generation - 1)
    class Client:
        def get_bind_session(self, uid):
            raise ConnectorError('account_paused', status_code=403)
        def get_account(self, uid):
            return metadata
    monkeypatch.setattr(service, 'WhatsAppConnectorClient', Client)
    with pytest.raises(ConnectorError):
        service.refresh_bind_session(db, session.bind_session_uid)
    assert session.status == 'pending'
    assert account.status == 'active'
