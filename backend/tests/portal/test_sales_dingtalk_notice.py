"""Personal order notices: isolated business submission, authority and delivery boundaries."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from test_orders import submission, quoting, priced_catalog, catalog, managed, portal_metadata, auth_context, submit
from app.auth.models import ArkUser
from app.customer.models import CustomerAssignment, CustomerExternalIdentity
from app.core.time import beijing_now
from app.portal import admin_service, dingtalk_notice as notice
from app.portal.errors import PortalError
from app.portal.models import OrderRequest, OutboxEvent


@pytest.fixture
def personal(submission, monkeypatch):
    ctx, key, body = submission
    from sqlalchemy import Column, MetaData, Table
    from app.core.database import Base

    metadata = MetaData()
    for name in ('ark_user_roles', 'ark_roles', 'ark_role_permissions', 'ark_permissions'):
        Table(
            name,
            metadata,
            *(
                Column(c.name, c.type, primary_key=c.primary_key, nullable=c.nullable)
                for c in Base.metadata.tables[name].columns
            )
        )
    metadata.create_all(ctx.db.get_bind())
    ctx.settings.PORTAL_MAIL_ENABLED = ctx.settings.PORTAL_NOTIFICATION_ENABLED = False
    ctx.settings.PORTAL_DINGTALK_WEBHOOK_URL = ''
    ctx.settings.DINGTALK_APP_KEY = 'isolated-key'
    ctx.settings.DINGTALK_APP_SECRET = 'isolated-secret'
    ctx.settings.DINGTALK_AGENT_ID = '123'
    ctx.settings.PORTAL_EMPLOYEE_ORIGIN = 'https://ark.example.com'
    monkeypatch.setattr(notice, 'get_settings', lambda: ctx.settings)
    monkeypatch.setattr(notice, 'send', lambda *a, **kw: pytest.fail('Personal notice used group webhook'))
    ctx.db.get(ArkUser, 1).dingtalk_id = 'current-sales'
    ctx.db.commit()
    ctx.result = submit(ctx, key, body)
    ctx.key, ctx.body = key, body
    factory = sessionmaker(bind=ctx.db.get_bind())
    ctx.sessions = []

    def tracked():
        db = factory()
        ctx.sessions.append(db)
        return db

    ctx.factory = tracked
    return ctx


def events(ctx):
    ctx.db.expire_all()
    return ctx.db.scalars(
        select(OutboxEvent).where(OutboxEvent.event_type == notice.SALES_EVENT).order_by(OutboxEvent.id)
    ).all()


class Sender:
    def __init__(self, ctx, outcome='accepted'):
        self.ctx, self.outcome, self.messages = ctx, outcome, []

    async def send_with_receipt(self, user_id, title, text):
        assert all(not db.in_transaction() for db in self.ctx.sessions)
        self.messages.append((user_id, title, text))
        return self.outcome, 'test-task' if self.outcome == 'accepted' else None


def test_submission_personal_notice_survives_disabled_mail_and_group_and_replay(personal):
    ctx = personal
    row = events(ctx)[0]
    assert row.payload_json == {'request_id': ctx.result['request_id'], 'source': 'order_submitted', 'channel': 'sales'}
    assert submit(ctx, ctx.key, ctx.body)['replayed']
    assert len(events(ctx)) == 1
    ctx.db.commit()
    sender = Sender(ctx)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'sent'
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'idle'
    assert len(sender.messages) == 1 and sender.messages[0][0] == 'current-sales'
    assert '/portal/orders?request=' + ctx.result['request_id'] in sender.messages[0][2]
    assert 'Example Street' not in sender.messages[0][2]
    assert events(ctx)[0].status == 'sent'


def test_delivery_resolves_current_owner_not_enqueue_snapshot(personal):
    ctx = personal
    ctx.db.add(ArkUser(id=2, username='new-owner', is_active=True, dingtalk_id='new-sales'))
    assignment = ctx.db.get(CustomerAssignment, ctx.access.assignment_id)
    assignment.user_id = ctx.access.sales_user_id = 2
    ctx.access.binding_fingerprint = admin_service.binding_fingerprint(
        ctx.access.customer_id, ctx.db.get(CustomerExternalIdentity, ctx.access.external_identity_id), assignment
    )
    ctx.db.scalar(select(OrderRequest)).servicing_user_id = 2
    ctx.db.commit()
    sender = Sender(ctx)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'sent'
    assert [message[0] for message in sender.messages] == ['new-sales']


@pytest.mark.parametrize(
    'change', ['inactive', 'unbound', 'multiple_ids', 'permission', 'ownership', 'scope', 'access']
)
def test_current_authority_or_missing_binding_cancels_without_fallback(personal, monkeypatch, change):
    ctx = personal
    if change == 'inactive':
        ctx.db.get(ArkUser, 1).is_active = False
    elif change == 'unbound':
        ctx.db.get(ArkUser, 1).dingtalk_id = None
    elif change == 'multiple_ids':
        ctx.db.get(ArkUser, 1).dingtalk_id = 'current-sales,other-sales'
    elif change == 'permission':

        def denied(*a):
            raise PortalError('ACTION_FORBIDDEN', 'Denied', 403)

        monkeypatch.setattr(admin_service, 'employee_principal', denied)
    elif change == 'ownership':
        ctx.db.get(CustomerAssignment, ctx.access.assignment_id).assignment_status = 'inactive'
    elif change == 'scope':
        ctx.db.add(ArkUser(id=99, username='other-owner', is_active=True))
        ctx.db.flush()
        ctx.db.scalar(select(OrderRequest)).servicing_user_id = 99
    else:
        ctx.access.status = 'suspended'
    ctx.db.commit()
    sender = Sender(ctx)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'cancelled'
    assert sender.messages == []
    assert ctx.db.scalar(select(OrderRequest)).status == 'submitted'


def test_unknown_receipt_and_expired_inflight_never_resend(personal):
    ctx = personal
    sender = Sender(ctx, 'unknown')
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'uncertain'
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'idle'
    row = events(ctx)[0]
    row.status, row.lease_until = 'sending', beijing_now() - timedelta(seconds=1)
    row.lease_token = 'old-worker'
    ctx.db.commit()
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'idle'
    assert events(ctx)[0].status == 'uncertain'
    assert len(sender.messages) == 1


def test_personal_only_worker_does_not_claim_historical_group_or_business_events(personal):
    ctx = personal
    old = OutboxEvent(
        event_key='old-group',
        event_type=notice.EVENT,
        aggregate_public_id=ctx.result['request_id'],
        payload_json={'request_id': ctx.result['request_id'], 'source': 'order_submitted'},
        next_attempt_at=beijing_now() - timedelta(days=5),
    )
    ctx.db.add(old)
    ctx.db.commit()
    sender = Sender(ctx)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'sent'
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'idle'
    ctx.db.expire_all()
    assert ctx.db.get(OutboxEvent, old.id).status == 'pending'
    assert ctx.db.scalar(select(OutboxEvent).where(OutboxEvent.event_type == 'order_submitted')).status == 'pending'
    assert len(sender.messages) == 1 and len(events(ctx)) == 1


def test_definite_rejection_retries_only_to_attempt_limit(personal):
    ctx = personal
    sender = Sender(ctx, 'rejected')
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'pending'
    row = events(ctx)[0]
    assert row.next_attempt_at > beijing_now()
    row.attempt_count = notice.MAX_ATTEMPTS - 1
    row.next_attempt_at = beijing_now() - timedelta(seconds=1)
    ctx.db.commit()
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'dead'
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'idle'
    assert len(sender.messages) == 2


def test_enabling_personal_delivery_does_not_backfill_existing_orders(personal):
    ctx = personal
    for row in events(ctx):
        ctx.db.delete(row)
    ctx.db.commit()
    sender = Sender(ctx)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'idle'
    assert ctx.db.scalar(select(OrderRequest)) is not None
    assert sender.messages == [] and events(ctx) == []


@pytest.mark.asyncio
async def test_disabled_global_scheduler_starts_only_personal_job(personal, monkeypatch):
    from app.schedulers import registry, portal_notifications

    ctx = personal
    ctx.settings.SCHEDULER_ENABLED = False
    ctx.settings.SCHEDULER_TIMEZONE = 'Asia/Shanghai'
    ctx.settings.PORTAL_OUTBOUND_WORKER_ENABLED = False
    monkeypatch.setattr(registry, 'get_settings', lambda: ctx.settings)

    def forbidden(*a, **kw):
        pytest.fail('Portal-only startup accessed global scheduler tasks or policies')

    monkeypatch.setattr(registry, '_register_jobs', forbidden)
    monkeypatch.setattr(registry, '_apply_persisted_job_policies', forbidden)
    monkeypatch.setattr(registry, '_make_job_event_listener', forbidden)
    monkeypatch.setattr(registry.AsyncIOScheduler, 'add_listener', forbidden)
    previous_active = registry._active_scheduler
    from app.operations import observability

    monkeypatch.setattr(observability, 'recover_stale_job_runs', forbidden)
    scheduler = registry.start_scheduler(outbound_mode='legacy')
    try:
        jobs = scheduler.get_jobs()
        assert [job.id for job in jobs] == [registry.JOB_PORTAL_SALES_NOTICES]
        assert jobs[0].func is portal_notifications.deliver_portal_sales_notices
        assert jobs[0].max_instances == 1
        assert registry._active_scheduler is previous_active
    finally:
        registry.shutdown_scheduler(scheduler)


def test_scheduler_delivery_explicitly_selects_personal_channel(personal, monkeypatch):
    from app.core import config
    from app.schedulers import portal_notifications

    ctx = personal
    calls = []
    monkeypatch.setattr(config, 'get_settings', lambda: ctx.settings)
    monkeypatch.setattr(notice, 'run_once', lambda factory, **kw: calls.append(kw) or 'sent')
    assert portal_notifications.deliver_portal_sales_notices() == 'sent'
    assert calls == [{'channel': 'sales'}]


def test_idle_personal_worker_does_not_take_global_authority_lock(personal, monkeypatch):
    ctx = personal
    for row in events(ctx):
        ctx.db.delete(row)
    ctx.db.commit()
    monkeypatch.setattr(notice, 'lock_authority', lambda *a, **kw: pytest.fail('Empty queue locked global authority'))
    assert notice.run_once(ctx.factory, Sender(ctx), channel='sales') == 'idle'


def test_personal_message_does_not_render_business_details(personal, monkeypatch):
    ctx = personal
    monkeypatch.setattr(notice, 'render', lambda *a: pytest.fail('Personal delivery rendered private business details'))
    sender = Sender(ctx)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'sent'
    text = sender.messages[0][2]
    assert all(
        value not in text for value in ['81.00', '27.00', 'Example Street', 'buyer@example.com', 'Buyer Company']
    )


def test_temporary_authority_failure_retries_before_any_delivery(personal, monkeypatch):
    ctx = personal
    sender = Sender(ctx)
    original = notice.prepare_sales

    def unavailable(*a):
        raise PortalError('AUTHORITY_UNAVAILABLE', 'Temporary', 503)

    monkeypatch.setattr(notice, 'prepare_sales', unavailable)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'pending'
    assert sender.messages == []
    row = events(ctx)[0]
    assert row.lease_token is None
    row.next_attempt_at = beijing_now() - timedelta(seconds=1)
    ctx.db.commit()
    monkeypatch.setattr(notice, 'prepare_sales', original)
    assert notice.run_once(ctx.factory, sender, channel='sales') == 'sent'
    assert len(sender.messages) == 1


@pytest.mark.parametrize('origin', ['', 'http://ark.example.com', 'https://ark.example.com/path'])
def test_invalid_employee_origin_disables_personal_delivery_and_registration(personal, origin):
    from app.schedulers import registry

    ctx = personal
    ctx.settings.PORTAL_EMPLOYEE_ORIGIN = origin
    assert notice.sales_enabled(ctx.settings) is False
    assert registry._portal_sales_notices_enabled(ctx.settings) is False

    def forbidden():
        pytest.fail('Invalid origin opened database')

    assert notice.run_once(forbidden, channel='sales') == 'disabled'


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'stage,error,retry,expected',
    [
        ('token', 'read', True, 'rejected'),
        ('post', 'connect', True, 'rejected'),
        ('post', 'read', True, 'unknown'),
        ('post', 'connect', False, 'unknown'),
        ('post', 'read', False, 'unknown'),
    ],
)
async def test_transport_receipts_distinguish_safe_retry_from_unknown(monkeypatch, stage, error, retry, expected):
    from types import SimpleNamespace
    import httpx
    from app.dingtalk import work_notify, config

    calls = []
    failure = httpx.ConnectTimeout('isolated') if error == 'connect' else httpx.ReadTimeout('isolated')

    class Client:
        async def get_access_token(self):
            calls.append('token')
            if stage == 'token':
                raise failure
            return 'isolated-token'

        async def post(self, *a, **kw):
            calls.append('post')
            raise failure

    monkeypatch.setattr(config, 'get_dingtalk_settings', lambda: SimpleNamespace(DINGTALK_AGENT_ID='123'))
    monkeypatch.setattr(work_notify, 'get_dingtalk_client', Client)
    result = await work_notify.WorkNotifier().send_with_receipt('sales', 'title', 'text', retry_definite_failures=retry)
    assert result == (expected, None)
    assert calls == (['token'] if stage == 'token' else ['token', 'post'] if retry else ['post'])
