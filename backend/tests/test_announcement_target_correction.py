"""Wrong target recovery is limited to unsent channel tests; no remote calls."""
from datetime import datetime

import pytest
from sqlalchemy import text

from tests.test_announcement import db, setup, ADMIN, doc_json  # noqa: F401
from app.announcement.models import Delivery, Publication, WeeklyReport
from app.announcement.settings_service import get_config, update_config
from app.announcement import channel_test, service
from app.knowledge import service as knowledge
from app.knowledge.models import KnowledgeAuditLog


def config_input(db, **changes):
    values = {k: v for k, v in get_config(db, ADMIN).items()
              if k not in {'initialized', 'library_id', 'channel_verified'}}
    values.update(changes)
    return values


def task(db, config, *, source='test:wrong-target', status='failed', sequence=1, **values):
    row = Delivery(source_key=source, sequence=sequence, target=config.conversation_id,
                   robot_code=config.robot_code, config_version=config.version,
                   payload={'kind': 'text', 'text': 'channel test'}, status=status,
                   attempts=1, error='invalidConversationId' if status == 'failed' else None, **values)
    db.add(row)
    db.commit()
    return row


def test_wrong_id_with_failed_and_queued_test_parts_can_be_corrected(db):
    config, _ = setup(db)
    config.channel_verified = config.delivery_enabled = False
    db.commit()
    rows = [task(db, config, source=f'test:{status}', status=status, sequence=i)
            for status in ('failed', 'queued') for i in (1, 2)]
    snapshots = [(r.id, r.target, r.robot_code, dict(r.payload), r.attempts, r.error) for r in rows]
    result = update_config(db, ADMIN, config_input(db, conversation_id='correct-group'))
    assert result['conversation_id'] == 'correct-group'
    assert result['channel_verified'] is result['delivery_enabled'] is result['weekly_enabled'] is False
    assert [(r.id, r.target, r.robot_code, r.payload, r.attempts,
             r.error if r.error == 'invalidConversationId' else None) for r in rows] == snapshots
    assert all(r.status == 'cancelled' and r.lease_token is None and r.lease_until is None for r in rows)
    log = db.query(KnowledgeAuditLog).filter_by(action='announcement_config').one()
    assert log.detail['cancelled_test_delivery_ids'] == [r.id for r in rows]
    with pytest.raises(knowledge.ConflictError, match='当前群'):
        channel_test.verify(db, ADMIN, 'test:failed')


def test_target_change_disables_old_verification_and_schedules_even_if_request_keeps_them(db):
    config, _ = setup(db)
    config.weekly_enabled = True
    db.commit()
    task(db, config, status='retry')
    result = update_config(db, ADMIN, config_input(db, robot_code='correct-robot'))
    assert result['robot_code'] == 'correct-robot'
    assert result['channel_verified'] is result['delivery_enabled'] is result['weekly_enabled'] is False


@pytest.mark.parametrize('status', ['preparing', 'sending', 'uncertain', 'unrecognized'])
def test_in_flight_or_ambiguous_channel_tests_still_block_change(db, status):
    config, _ = setup(db)
    safe = task(db, config, source='test:safe')
    busy = task(db, config, source='test:busy', status=status)
    with pytest.raises(knowledge.ConflictError, match='原群'):
        update_config(db, ADMIN, config_input(db, conversation_id='correct-group'))
    db.rollback()
    assert safe.status == 'failed' and busy.status == status
    assert config.conversation_id == 'test-conversation' and config.channel_verified is True


@pytest.mark.parametrize('source', ['publication:123', 'weekly:123:1', 'other'])
def test_failed_business_or_unknown_sources_cannot_be_cancelled_by_config_change(db, source):
    config, _ = setup(db)
    row = task(db, config, source=source)
    with pytest.raises(knowledge.ConflictError, match='原群'):
        update_config(db, ADMIN, config_input(db, conversation_id='correct-group'))
    db.rollback()
    assert row.status == 'failed'


@pytest.mark.parametrize('evidence', [{'receipt': 'accepted'}, {'sent_at': datetime(2026, 10, 13)}])
def test_test_tasks_with_acceptance_evidence_are_not_treated_as_unsent(db, evidence):
    config, _ = setup(db)
    row = task(db, config, **evidence)
    with pytest.raises(knowledge.ConflictError, match='原群'):
        update_config(db, ADMIN, config_input(db, conversation_id='correct-group'))
    db.rollback()
    assert row.status == 'failed'


def test_stale_config_version_does_not_cancel_old_tests(db):
    config, _ = setup(db)
    row = task(db, config)
    values = config_input(db, conversation_id='correct-group', version=config.version-1)
    with pytest.raises(knowledge.ConflictError, match='刷新'):
        update_config(db, ADMIN, values)
    db.rollback()
    assert row.status == 'failed'


def test_invalid_executor_does_not_commit_partial_test_cancellation(db):
    config, _ = setup(db)
    row = task(db, config)
    with pytest.raises(knowledge.KnowledgeError):
        update_config(db, ADMIN, config_input(db, conversation_id='correct-group', executor_id=4))
    db.rollback()
    assert row.status == 'failed' and config.conversation_id == 'test-conversation'


@pytest.mark.parametrize('link', ['publication', 'weekly'])
def test_test_prefix_does_not_override_business_source_links(db, link):
    config, category = setup(db)
    if link == 'publication':
        item = service.save_announcement(db, ADMIN, title='Draft', content=doc_json('draft'), category_id=category.id)
        revision = service.detail(db, ADMIN, item.document_id, edit=True)['revision_id']
        event = Publication(document_id=item.document_id, revision_id=revision, kind='publish', title='Draft', actor_id=1)
        db.add(event); db.commit()
        values = {'publication_id': event.id}
    else:
        report = WeeklyReport(library_id=config.library_id, period_start=datetime(2026, 10, 12),
                              period_end=datetime(2026, 10, 19), config_version=config.version)
        db.add(report); db.commit()
        values = {'weekly_id': report.id}
    row = task(db, config, **values)
    with pytest.raises(knowledge.ConflictError, match='原群'):
        update_config(db, ADMIN, config_input(db, conversation_id='correct-group'))
    db.rollback()
    assert row.status == 'failed'


def test_current_locked_read_replaces_stale_failed_state_before_cancellation(db):
    config, _ = setup(db)
    row = task(db, config)
    assert row.status == 'failed'
    db.execute(text("UPDATE ark_announcement_deliveries SET status='preparing' WHERE id=:id"), {'id': row.id})
    assert row.status == 'failed'  # raw SQL simulates a claim beyond the cached ORM object
    with pytest.raises(knowledge.ConflictError, match='原群'):
        update_config(db, ADMIN, config_input(db, conversation_id='correct-group'))
    assert row.status == 'preparing'
    db.rollback()


def test_saving_other_settings_does_not_cancel_tests_or_disable_verified_channel(db):
    config, _ = setup(db)
    row = task(db, config)
    result = update_config(db, ADMIN, config_input(db, group_name='Renamed group'))
    assert result['group_name'] == 'Renamed group' and result['channel_verified'] is True
    assert result['delivery_enabled'] is True and row.status == 'failed'


def test_returning_to_old_target_cannot_reuse_previous_configuration_test(db):
    config, _ = setup(db)
    for i in (1, 2):
        task(db, config, source='test:previous', status='sent', sequence=i,
             receipt='accepted-test', sent_at=datetime(2026, 10, 13))
    update_config(db, ADMIN, config_input(db, conversation_id='another-group'))
    update_config(db, ADMIN, config_input(db, conversation_id='test-conversation'))
    with pytest.raises(knowledge.ConflictError, match='重新发送'):
        channel_test.verify(db, ADMIN, 'test:previous')
    db.rollback()
    assert config.channel_verified is False


def test_http_config_save_recovers_wrong_id_without_deleting_old_tests(db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.announcement.router import router
    from app.auth.dependencies import get_current_user
    from app.core.database import get_db
    config, _ = setup(db)
    config.delivery_enabled = config.channel_verified = False
    db.commit()
    task(db, config)
    app = FastAPI()
    app.include_router(router, prefix='/api/announcements')
    app.dependency_overrides[get_current_user] = lambda: ADMIN
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        response = client.put('/api/announcements/config', json=config_input(db, conversation_id='correct-group'))
        assert response.status_code == 200
        result = response.json()['data']
        assert result['conversation_id'] == 'correct-group' and result['channel_verified'] is False
        assert client.get('/api/announcements/config').json()['data']['conversation_id'] == 'correct-group'
    assert db.query(Delivery).one().status == 'cancelled'
