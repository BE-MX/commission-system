from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
import json
from pathlib import Path
from unittest.mock import AsyncMock

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from starlette.requests import Request

from app.auth.dependencies import get_current_user
from app.core import time as business_time
from app.core.database import get_db
from app.domestic import adjustment_voucher_service, file_service, request_notification_service
from app.domestic.models import DomesticAdjustmentVoucher, DomesticCustomer, DomesticCustomerRequest
from app.domestic.router import router
from app.domestic_decision.router import router as decision_router
from tests.test_domestic_request_notifications import role, user


@pytest.fixture
def voucher_case(db, monkeypatch, tmp_path):
    decision = role(db, 'decision', ['domestic_decision:read'])
    finance = role(db, 'decision-finance', ['domestic_decision_finance:read'])
    owner = user(db, 'owner', [decision, finance])
    reviewer = user(db, 'reviewer')
    other = user(db, 'another-owner', [decision, finance])
    customer = DomesticCustomer(shop_name='Voucher customer', created_by=owner.id, owner_user_id=owner.id)
    db.add(customer)
    db.commit()
    identity = {'sub': str(owner.id), 'roles': [], 'permissions': ['domestic:recharge']}

    app = FastAPI()
    app.include_router(router, prefix='/domestic')
    app.include_router(decision_router, prefix='/decision')
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity
    monkeypatch.setattr(file_service, 'storage_root', lambda: tmp_path)
    monkeypatch.setattr(file_service.cloud_files, 'enabled', lambda domain: False)
    monkeypatch.setattr(file_service.cloud_files, 'managed', lambda domain: False)
    monkeypatch.setattr(request_notification_service, 'notify_submitted', AsyncMock())

    def login(actor, *permissions):
        identity.update(sub=str(actor.id), permissions=list(permissions))

    return TestClient(app, raise_server_exceptions=False), customer, owner, reviewer, other, login


def submit(client, customer, key, voucher_ids=(), **updates):
    payload = dict(amount=10, membership_level='silver', remark='核实后调整', request_id=key, voucher_ids=list(voucher_ids))
    payload.update(updates)
    url = f'/domestic/customers/{customer.id}/adjust'
    return client.post(url, json=payload)


def upload_url(customer):
    return f'/domestic/customers/{customer.id}/adjustment-vouchers'


def upload(client, customer, file):
    return client.post(upload_url(customer), files={'file': file})


def upload_id(client, customer, file):
    response = upload(client, customer, file)
    assert response.status_code == 200, response.text
    return response.json()['data']['id']


def png(name, color):
    output = BytesIO()
    Image.new('RGB', (4, 4), color).save(output, format='PNG')
    return name, output.getvalue(), 'image/png'


PNGS = [png('first.png', 'red'), png('second.png', 'blue')]


def test_adjustment_vouchers_follow_application_and_both_ledger_rows(voucher_case, db, tmp_path):
    client, customer, owner, reviewer, other, login = voucher_case
    refs = [upload_id(client, customer, file) for file in PNGS]
    response = submit(client, customer, 'voucher-request', refs)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['adjustment_voucher_count'] == 2 and data['status'] == 'pending'
    assert 'adjustment_vouchers' not in data
    assert db.get(DomesticCustomer, customer.id).balance == 0
    request_id = data['id']
    first = f'/domestic/customer-requests/{request_id}'
    request_image = f'{first}/adjustment-vouchers/1'
    assert client.get(request_image).content == PNGS[1][1]
    assert client.get(f'{first}/adjustment-vouchers/-1').status_code == 404

    replay = submit(client, customer, 'voucher-request', refs).json()['data']
    assert replay['replayed'] and replay['id'] == request_id
    assert submit(client, customer, 'voucher-request', refs[::-1]).status_code == 400
    assert submit(client, customer, 'reused-upload', refs).status_code == 400
    assert len(list(tmp_path.rglob('*.png'))) == 2

    decision_request = f'/decision/evidence/requests/{request_id}'
    assert client.get(decision_request).json()['data']['adjustment_voucher_count'] == 2
    assert client.get(f'{decision_request}/adjustment-vouchers/1').content == PNGS[1][1]

    login(other, 'domestic:recharge')
    assert client.get(request_image).status_code == 404
    assert client.get(f'{decision_request}/adjustment-vouchers/1').status_code == 404
    login(other, 'domestic:read')
    private_path = db.get(DomesticCustomerRequest, request_id).adjustment_vouchers[0]['path']
    assert client.get(f'/domestic/images/{private_path}').status_code == 400
    login(reviewer, 'domestic:review')
    assert client.get(request_image).headers['cache-control'] == 'private, no-store'
    assert client.get(f'{decision_request}/adjustment-vouchers/1').status_code == 403
    listed = client.get('/domestic/customer-requests?request_type=adjust').json()['data']['items']
    assert listed[0]['adjustment_voucher_count'] == 2
    assert client.post(f'{first}/approve', json={}).status_code == 200

    login(owner, 'domestic:recharge')
    ledger_url = f'/domestic/customers/{customer.id}/balance-ledger'
    ledger = client.get(ledger_url).json()['data']['items']
    assert {row['transaction_type'] for row in ledger} == {'adjust', 'level_adjust'}
    for row in ledger:
        assert row['adjustment_voucher_count'] == 2
        assert client.get(f"{ledger_url}/{row['id']}/adjustment-vouchers/0").content == PNGS[0][1]
        decision_ledger = f"/decision/evidence/ledger/{row['id']}"
        assert client.get(decision_ledger).json()['data']['adjustment_voucher_count'] == 2
        assert client.get(f'{decision_ledger}/adjustment-vouchers/0').content == PNGS[0][1]

    customer.owner_user_id = other.id
    db.commit()
    assert client.get(f"{ledger_url}/{ledger[0]['id']}/adjustment-vouchers/0").status_code == 404
    login(other, 'domestic:recharge')
    assert client.get(f"{ledger_url}/{ledger[0]['id']}/adjustment-vouchers/0").content == PNGS[0][1]
    assert client.get(request_image).status_code == 404


def test_adjustment_without_vouchers_and_withdrawn_resubmission(voucher_case):
    client, customer, *_ = voucher_case
    assert submit(client, customer, 'no-vouchers').json()['data']['adjustment_voucher_count'] == 0
    with_vouchers = submit(client, customer, 'with-vouchers', [upload_id(client, customer, file) for file in PNGS]).json()['data']['id']
    original = f'/domestic/customer-requests/{with_vouchers}'
    assert client.post(f'{original}/withdraw').status_code == 200
    green = png('replacement.png', 'green')
    payload = {
        'amount': 5, 'remark': '修正金额', 'request_id': 'resubmitted-vouchers',
        'keep_voucher_indexes': [1], 'voucher_ids': [upload_id(client, customer, green)],
    }
    response = client.post(f'{original}/resubmit', data={'data': json.dumps(payload)})
    assert response.status_code == 200, response.text
    replacement = response.json()['data']
    assert replacement['id'] != with_vouchers and replacement['adjustment_voucher_count'] == 2
    new = f"/domestic/customer-requests/{replacement['id']}"
    assert client.get(f'{original}/adjustment-vouchers/0').content == PNGS[0][1]
    assert client.get(f'{original}/adjustment-vouchers/1').content == PNGS[1][1]
    assert client.get(f'{new}/adjustment-vouchers/0').content == PNGS[1][1]
    assert client.get(f'{new}/adjustment-vouchers/1').content == green[1]
    assert client.post(f'{original}/resubmit', data={'data': json.dumps(payload)}).json()['data']['replayed']
    assert client.post(f'{original}/resubmit', data={'data': json.dumps(dict(payload, keep_voucher_indexes=[0]))}).status_code == 400


@pytest.mark.parametrize('file', [('fake.png', b'<html>not an image</html>', 'image/png'),
                                  ('broken.png', PNGS[0][1][:41], 'image/png'), ('empty.png', b'', 'image/png')])
def test_invalid_vouchers_write_neither_files_nor_application(voucher_case, db, tmp_path, file):
    client, customer, *_ = voucher_case
    assert upload(client, customer, file).status_code == 400
    assert db.query(DomesticCustomerRequest).count() == 0
    assert db.query(DomesticAdjustmentVoucher).count() == 0
    assert not list(tmp_path.iterdir())


def test_adjustment_rejects_oversized_image(voucher_case, db, tmp_path):
    client, customer, *_ = voucher_case
    oversized = ('large.png', bytes(20 * 1024 * 1024 + 1), 'image/png')
    response = upload(client, customer, oversized)
    assert response.status_code == 400 and '20MB' in response.json()['detail']
    assert db.query(DomesticCustomerRequest).count() == 0
    assert not list(tmp_path.iterdir())


def test_adjustment_rejects_oversized_dimensions(voucher_case):
    client, customer, *_ = voucher_case
    image = BytesIO()
    Image.new('1', (8000, 5001)).save(image, format='PNG')
    response = upload(client, customer, ('large-dimensions.png', image.getvalue(), 'image/png'))
    assert response.status_code == 400 and '4000 万像素' in response.json()['detail']


def test_upload_uses_content_type_and_submit_only_binds_rows(voucher_case, db, monkeypatch):
    client, customer, *_ = voucher_case
    output = BytesIO()
    Image.new('RGB', (4, 8), 'purple').save(output, format='WEBP')
    content = output.getvalue()
    stores = []

    def store(domain, key, payload, content_type):
        assert not db.in_transaction()
        stores.append((domain, key, payload, content_type))
        return False

    monkeypatch.setattr(file_service.cloud_files, 'put_bytes', store)
    ref = upload_id(client, customer, ('clipboard', content, 'application/octet-stream'))
    assert db.get(DomesticAdjustmentVoucher, ref).bound_request_id is None
    assert len(stores) == 1
    domain, key, payload, content_type = stores[0]
    assert domain == 'domestic' and key.endswith('.webp') and payload == content and content_type == 'image/webp'
    request_id = submit(client, customer, 'webp-request', [ref]).json()['data']['id']
    assert len(stores) == 1 and db.get(DomesticAdjustmentVoucher, ref).bound_request_id == request_id
    preview = client.get(f'/domestic/customer-requests/{request_id}/adjustment-vouchers/0')
    assert preview.content == content and preview.headers['content-type'] == 'image/webp'
    assert preview.headers['x-content-type-options'] == 'nosniff'


@pytest.mark.parametrize(('minute', 'expected'), [(59, datetime(2026, 12, 7, 23, 59)), (0, datetime(2026, 12, 8))])
def test_new_upload_timestamp_follows_beijing_midnight(voucher_case, db, monkeypatch, minute, expected):
    client, customer, *_ = voucher_case
    instant = datetime(2026, 12, 7, 15 if minute else 16, minute, tzinfo=timezone.utc)

    class UtcHostClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(business_time, 'datetime', UtcHostClock)
    ref = upload_id(client, customer, PNGS[0])
    assert db.get(DomesticAdjustmentVoucher, ref).created_at == expected


def test_upload_checks_customer_before_parsing(voucher_case, monkeypatch):
    client, customer, _, _, other, login = voucher_case
    login(other, 'domestic:recharge')

    def must_not_parse(*args, **kwargs):
        raise AssertionError('unauthorized upload body was parsed')

    monkeypatch.setattr(Request, 'form', must_not_parse)
    assert upload(client, customer, PNGS[0]).status_code == 404


def test_excess_images_and_fields_return_clear_client_errors(voucher_case):
    client, customer, *_ = voucher_case
    for response in (
        client.post(upload_url(customer), files=[('file', PNGS[0])] * 11),
        client.post(upload_url(customer), data={'unexpected': 'x'}, files={'file': PNGS[0]}),
    ):
        assert response.status_code == 400 and '每次只能上传 1 张' in response.json()['detail']
    response = submit(client, customer, 'too-many-vouchers', ['a' * 32] * 11)
    assert response.status_code == 422 and '最多上传 9 张' in response.json()['detail']
    adjust_url = f'/domestic/customers/{customer.id}/adjust'
    old_upload = client.post(adjust_url, files=[('files', PNGS[0])] * 11)
    assert old_upload.status_code == 415 and '逐张预上传' in old_upload.json()['detail']
    too_large = client.post(adjust_url, json={'remark': 'x' * 20_000})
    assert too_large.status_code == 413 and '申请内容过大' in too_large.json()['detail']


def test_uploads_are_scoped_to_their_customer_and_uploader(voucher_case, db):
    client, customer, owner, _, other, login = voucher_case
    different = DomesticCustomer(shop_name='Another customer', created_by=owner.id, owner_user_id=owner.id)
    db.add(different)
    db.commit()
    ref = upload_id(client, customer, PNGS[0])
    assert submit(client, different, 'other-customer', [ref]).status_code == 400
    customer.owner_user_id = other.id
    db.commit()
    login(other, 'domestic:recharge')
    assert submit(client, customer, 'other-operator', [ref]).status_code == 400
    assert db.get(DomesticAdjustmentVoucher, ref).bound_request_id is None


def test_adjustment_with_invalid_reference_leaves_valid_upload_unbound(voucher_case, db):
    client, customer, *_ = voucher_case
    ref = upload_id(client, customer, PNGS[0])
    response = submit(client, customer, 'invalid-reference', [ref, '0' * 32])
    assert response.status_code == 400 and '凭证图片不存在' in response.json()['detail']
    assert db.query(DomesticCustomerRequest).count() == 0
    assert db.get(DomesticAdjustmentVoucher, ref).bound_request_id is None
    assert submit(client, customer, 'same-valid-upload', [ref]).status_code == 200


def test_expired_cleanup_preserves_bound_and_recent_uploads(voucher_case, db, monkeypatch, tmp_path):
    client, customer, *_ = voucher_case
    bound, expired, recent = [upload_id(client, customer, PNGS[0]) for _ in range(3)]
    assert submit(client, customer, 'bound-request', [bound]).status_code == 200
    midnight = datetime(2026, 12, 8)
    cutoff = midnight - timedelta(hours=24)
    monkeypatch.setattr(adjustment_voucher_service, 'beijing_now', lambda: midnight)
    db.get(DomesticAdjustmentVoucher, bound).created_at = cutoff - timedelta(seconds=1)
    db.get(DomesticAdjustmentVoucher, expired).created_at = cutoff
    db.get(DomesticAdjustmentVoucher, recent).created_at = cutoff + timedelta(seconds=1)
    db.commit()
    assert submit(client, customer, 'expired-upload', [expired]).status_code == 400
    delete = file_service.delete_adjustment_voucher

    def temporarily_unavailable(path):
        raise OSError('test storage unavailable')

    monkeypatch.setattr(file_service, 'delete_adjustment_voucher', temporarily_unavailable)
    assert adjustment_voucher_service.cleanup_expired(db) == 0
    assert db.get(DomesticAdjustmentVoucher, expired).discard_pending
    # The cleanup claim excludes a late binder even if its host clock is behind.
    monkeypatch.setattr(adjustment_voucher_service, 'beijing_now', lambda: midnight - timedelta(seconds=1))
    assert submit(client, customer, 'discard-pending-upload', [expired]).status_code == 400
    monkeypatch.setattr(adjustment_voucher_service, 'beijing_now', lambda: midnight)
    monkeypatch.setattr(file_service, 'delete_adjustment_voucher', delete)
    assert adjustment_voucher_service.cleanup_expired(db) == 1
    assert {row.id for row in db.query(DomesticAdjustmentVoucher)} == {bound, recent}
    assert len(list(tmp_path.rglob('*.png'))) == 2

def test_adjustment_voucher_migration_emits_mysql_ddl(monkeypatch):
    config = Config()
    config.set_main_option('script_location', str(Path(__file__).resolve().parents[1] / 'alembic'))
    scripts = ScriptDirectory.from_config(config)
    head = scripts.get_current_head()
    revision = '296_domestic_adjustment_vouchers'
    migration = scripts.get_revision(revision).module
    assert revision in {item.revision for item in scripts.iterate_revisions(head, 'base')}
    output = StringIO()
    context = MigrationContext.configure(dialect_name='mysql', opts={'as_sql': True, 'output_buffer': output})
    monkeypatch.setattr(migration, 'op', Operations(context))
    migration.upgrade()
    sql = output.getvalue()
    assert 'ADD COLUMN adjustment_vouchers JSON' in sql
    assert 'ADD COLUMN adjustment_request_id BIGINT' in sql
    assert 'FOREIGN KEY(adjustment_request_id) REFERENCES ark_domestic_customer_requests (id) ON DELETE RESTRICT' in sql
    assert 'CREATE TABLE ark_domestic_adjustment_vouchers' in sql
    assert 'FOREIGN KEY(bound_request_id) REFERENCES ark_domestic_customer_requests (id) ON DELETE RESTRICT' in sql
