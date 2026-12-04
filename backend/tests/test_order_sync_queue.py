from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import pytest
from fastapi import HTTPException
from app.core.time import beijing_now
from app.invoice import order_sync_queue as queue, order_sync_execution as orders
from app.invoice.models import Invoice, OrdinaryOrderSyncTask as Task

@pytest.fixture
def order(db, monkeypatch):
    row = Invoice(invoice_no='QUEUE-TEST', order_type='production', customer_id='101', customer_name='Test', sales_user_id=1, invoice_date=date(2026,12,2), total_amount=Decimal('100'), currency='USD', sync_status='not_synced')
    db.add(row); db.commit(); identity=row.id
    monkeypatch.setattr(queue.edit_authority,'prepare_recovery',lambda session, invoice_id, user,*a,**kw:(session.get(Invoice,invoice_id),{'id':int(user.get('id') or user.get('sub'))}))
    monkeypatch.setattr(orders.facts,'unresolved',lambda *a:[])
    monkeypatch.setattr(queue,'_history',lambda *a:[[],[]])
    return identity

def test_duplicate_and_completed_version_are_idempotent(db,order):
    task=queue.accept(db,order,{'id':1})
    assert queue.accept(db,order,{'id':1})['id']==task['id']
    assert queue.current(db,order,{'id':1})['id']==task['id']
    row=db.get(Task,task['id']);queue._finish(row,'done',{'ok':True});db.commit()
    assert queue.accept(db,order,{'id':1})['id']==task['id']
    assert db.query(Task).count()==1

def test_busy_remains_pending(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1})
    def busy(*a,**kw):raise queue.InventoryBusy()
    monkeypatch.setattr(orders,'run',busy)
    assert queue.execute(db,task['id'])['status']=='pending'


@pytest.mark.parametrize(("category", "field"), [
    ("negative_original_addition", "附加费"),
    ("invalid_original_addition", "附加费"),
    ("invalid_original_exchange_rate", "汇率"),
])
def test_preflight_block_waits_for_original_task_admin_review(db, order, monkeypatch, category, field):
    task = queue.accept(db, order, {'id': 1})
    blocked = {'ok': False, 'category': category, 'message': f'小满原单{field}异常，请人工核对'}
    calls = []

    def check(*args, **kwargs):
        calls.append(1)
        return blocked

    monkeypatch.setattr(orders, 'run', check)
    result = queue.execute(db, task['id'])
    assert result['status'] == 'uncertain' and result['message'] == blocked['message']
    assert queue.execute(db, task['id'])['result'] == blocked
    assert queue.accept(db, order, {'id': 1})['id'] == task['id']
    assert queue.current(db, order, {'id': 2})['category'] == category
    assert queue.current(db, order, {'id': 2})['result'] is None
    with pytest.raises(HTTPException, match='没有此待核对任务'):
        queue.resolve_original_order_review(db, order, 'wrong-task', {'id': 2}, f'管理员已逐项核对原单{field}')
    db.rollback()
    with pytest.raises(HTTPException, match='至少填写10字'):
        queue.resolve_original_order_review(db, order, task['id'], {'id': 2}, '太短')
    db.rollback()
    resolved = queue.resolve_original_order_review(db, order, task['id'], {'id': 2}, f'管理员已逐项核对原单{field}')
    assert resolved['status'] == 'failed' and '已人工核对并结束' in resolved['message']
    row = db.get(Task, task['id'])
    assert row.active_invoice_id is None and row.attempt_key is None
    assert row.result['resolution']['operator_id'] == 2
    assert queue.accept(db, order, {'id': 1})['id'] != task['id']
    assert calls == [1] and db.get(Invoice, order).sync_status == 'not_synced'

def test_changed_version_does_not_send(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1});db.get(Invoice,order).remark='changed';db.commit()
    monkeypatch.setattr(orders,'run',lambda *a,**kw:pytest.fail('must not send'))
    assert queue.execute(db,task['id'])['status']=='failed'

def test_crash_before_and_after_send_identity(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);row.status='running';row.send_history=[[],[]];row.lease_until=beijing_now()-timedelta(seconds=1);db.commit()
    assert queue.execute(db,task['id'])['status']=='pending'
    row=db.get(Task,task['id']);row.status='running';row.lease_until=beijing_now()-timedelta(seconds=1);db.commit()
    monkeypatch.setattr(queue,'_history',lambda *a:[[123],[456]])
    assert queue.execute(db,task['id'])['status']=='uncertain'

def test_crash_after_success_finishes_original(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);row.status='running';row.outcome_binding=row.command_binding;row.lease_until=beijing_now()-timedelta(seconds=1);db.commit()
    monkeypatch.setattr(queue,'_original_result',lambda *a:{'ok':True,'message':'已同步'})
    monkeypatch.setattr(orders,'run',lambda *a,**kw:pytest.fail('must not resend'))
    assert queue.execute(db,task['id'])['status']=='pending'

def test_revoked_permission_stops_queue(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1})
    def revoked(*a,**kw):raise HTTPException(403,'无权同步')
    monkeypatch.setattr(queue.edit_authority,'prepare_recovery',revoked)
    assert queue.execute(db,task['id'])['status']=='failed'

def test_attempt_bound_once_and_token_required(db,order):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);row.status='running';row.run_token='owner';row.lease_until=beijing_now()+timedelta(minutes=5);db.commit();invoice=db.get(Invoice,order)
    with pytest.raises(HTTPException):queue.validate_execution(db,invoice)
    with pytest.raises(HTTPException):queue.bind_attempt(db,invoice,row.id,'other','first')
    queue.bind_attempt(db,invoice,row.id,'owner','first');assert row.attempt_key=='first'
    with pytest.raises(HTTPException):queue.bind_attempt(db,invoice,row.id,'owner','second')

def test_revoked_uncertain_requester_does_not_block_authorized_recovery(db, order, monkeypatch):
    task = queue.accept(db, order, {'id': 1})
    row = db.get(Task, task['id'])
    row.status = 'uncertain'
    row.updated_at = beijing_now() - timedelta(days=1)
    prior = row.updated_at
    db.get(Invoice, order).sync_status = 'sync_uncertain'
    db.commit()
    def authorized(session, invoice_id, user, *args, **kwargs):
        if int(user.get('sub') or user.get('id')) == 1:
            raise HTTPException(403, '原申请人已停用')
        return session.get(Invoice, invoice_id), {'id': 2, 'roles': ['super_admin']}
    monkeypatch.setattr(queue.edit_authority, 'prepare_recovery', authorized)
    assert queue.execute(db, task['id']) is None
    assert row.status == 'uncertain' and row.updated_at > prior
    assert queue.accept(db, order, {'id': 2})['id'] == task['id']
    db.get(Invoice, order).sync_status = 'not_synced'
    db.commit()
    assert queue.accept(db, order, {'id': 2})['id'] != task['id']
    assert row.active_invoice_id is None


def test_same_edit_version_with_new_receipt_material_is_new_intent(db,order):
    from app.receipt.models import ReceiptIntent
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);queue._finish(row,'done',{'ok':True});db.commit()
    db.add(ReceiptIntent(invoice_id=order,created_by=1,eligible=1,status='draft',attachment_ids=[]));db.commit()
    assert queue.accept(db,order,{'id':1})['id'] != task['id']


def test_other_actor_only_receives_task_status(db,order):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);row.result={'message':'private receipt information','receipt':{'amount':'100'}};db.commit()
    result=queue.current(db,order,{'id':2})
    assert result['result'] is None and result['message']=='订单同步任务'

def test_legacy_and_async_route_negotiation(monkeypatch):
    import json
    from unittest.mock import Mock
    from app.invoice.router import sync_invoice
    task={'id':'original','status':'pending','message':'已排队'}
    monkeypatch.setattr(queue,'accept',lambda *a,**kw:(task,True))
    calls=[]
    monkeypatch.setattr(queue,'execute',lambda *a,**kw:calls.append(a[1]))
    monkeypatch.setattr(queue,'read_task',lambda *a:{**task,'status':'done','result':{'ok':True,'message':'已同步'}})
    asynchronous=sync_invoice(1,prefer='respond-async',db=Mock(),current_user={'sub':'1'})
    assert json.loads(asynchronous.body)['data']['task']['id']=='original' and calls==[]
    legacy=sync_invoice(1,prefer=None,db=Mock(),current_user={'sub':'1'})
    assert json.loads(legacy.body)['data']['ok'] is True and calls==['original']
    monkeypatch.setattr(queue,'accept',lambda *a,**kw:(task,False))
    reused=sync_invoice(1,prefer=None,db=Mock(),current_user={'sub':'1'})
    assert json.loads(reused.body)['data']['task']['id']=='original' and calls==['original']


def test_outbound_busy_resumes_followup_without_reposting_order(db,order,monkeypatch):
    from app.invoice import outbound_followup_service
    task=queue.accept(db,order,{'id':1});posts=[]
    def pushed(*a,**kw):
        row=db.get(Task,task['id']);row.outcome_binding=queue._binding(db,db.get(Invoice,order));db.commit()
        posts.append(True)
        return {'ok':True,'outbound_sync':{'status':'pending','category':'inventory_busy'}}
    monkeypatch.setattr(orders,'run',pushed)
    assert queue.execute(db,task['id'])['status']=='pending'
    monkeypatch.setattr(outbound_followup_service,'safely_run',lambda *a,**kw:{'status':'done'})
    assert queue.execute(db,task['id'])['status']=='done'
    assert len(posts)==1


def test_original_outcome_binding_is_not_replaced_after_later_edit(db,order):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id'])
    row.outcome_binding=row.command_binding
    original=row.outcome_binding
    invoice=db.get(Invoice,order);invoice.remark='new unsent content';db.commit()
    queue._finish_original(db,row,{'ok':True})
    db.commit()
    assert row.status=='done' and row.command_binding==original
    assert queue.current(db,order,{'id':1}) is None
    assert queue.accept(db,order,{'id':1})['id']!=row.id


def test_revoked_after_original_success_never_requeues_followup(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id'])
    row.outcome_binding=row.command_binding;row.status='running';row.run_token='crashed';row.lease_until=beijing_now()-timedelta(seconds=1);db.commit()
    monkeypatch.setattr(queue,'_original_result',lambda *a:{'ok':True})
    def revoked(*a,**kw):raise HTTPException(403,'权限已撤销')
    monkeypatch.setattr(queue.edit_authority,'prepare_recovery',revoked)
    assert queue.execute(db,task['id'])['status']=='done'
    assert db.get(Task,task['id']).active_invoice_id is None


def test_slots_accept_new_arrivals_while_old_task_runs(db,order,monkeypatch):
    from threading import Event
    from contextlib import contextmanager
    started,release,new_started=Event(),Event(),Event()
    old=queue.accept(db,order,{'id':1})
    @contextmanager
    def factory():yield db
    def execute(session,identity):
        if identity==old['id']:
            started.set();assert release.wait(10)
        else:new_started.set()
    monkeypatch.setattr(queue,'execute',execute)
    queue.start_workers()
    try:
        first=queue.run_once(factory);assert first['submitted']==1 and started.wait(2)
        row=db.get(Task,old['id'])
        newer=Task(id='new-arrival',invoice_id=order+1,active_invoice_id=order+1,version=row.version,command_binding=row.command_binding,created_by=1,status='pending')
        db.add(newer);db.commit()
        second=queue.run_once(factory)
        assert second['submitted']==1 and new_started.wait(2)
        assert not release.is_set()
        assert queue.run_once(factory)['submitted']<=1
    finally:
        release.set();queue.shutdown_workers();queue.start_workers()


def test_superseded_pending_and_done_cannot_be_reused(db,order):
    first=queue.accept(db,order,{'id':1});row=db.get(Task,first['id']);row.superseded=True;db.commit()
    second=queue.accept(db,order,{'id':1});assert second['id']!=first['id']
    row=db.get(Task,second['id']);queue._finish(row,'done',{'ok':True});row.superseded=True;db.commit()
    assert queue.current(db,order,{'id':1}) is None


def test_same_actor_with_reduced_order_only_scope_cannot_read_old_payment_result(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);row.result={'message':'payment details','receipt':{'amount':'100'}};db.commit()
    monkeypatch.setattr(queue.edit_authority,'portal_delegate_only',lambda *a:True)
    result=queue.current(db,order,{'id':1})
    assert result['result'] is None and result['message']=='订单同步任务'
    assert queue.accept(db,order,{'id':1})['result'] is None


def test_continuous_new_pending_does_not_starve_original_recovery(db,order,monkeypatch):
    from threading import Event
    from contextlib import contextmanager
    task=queue.accept(db,order,{'id':1});old=db.get(Task,task['id'])
    old.status='uncertain';old.updated_at=beijing_now()-timedelta(hours=1)
    for number in range(5):
        db.add(Task(id='pending-'+str(number),invoice_id=order+1+number,active_invoice_id=order+1+number,version=old.version,command_binding=old.command_binding,created_by=1,status='pending'))
    db.commit()
    restored,release=Event(),Event()
    @contextmanager
    def factory():yield db
    def execute(session,identity):
        if identity==task['id']:restored.set()
        assert release.wait(10)
    monkeypatch.setattr(queue,'execute',execute)
    queue.start_workers()
    try:
        assert queue.run_once(factory)['submitted']==4
        assert restored.wait(2)
    finally:
        release.set();queue.shutdown_workers();queue.start_workers()


def test_changed_followup_keeps_original_success_message(db,order):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id'])
    row.result={'ok':True,'message':'已同步'};row.outcome_binding=row.command_binding;row.superseded=True;db.commit()
    result=queue.execute(db,task['id'])
    assert result['status']=='done' and result['result']['ok']
    assert '原订单已同步' in result['message']


def test_inline_legacy_preserves_explicit_http_error(monkeypatch):
    from unittest.mock import Mock
    from app.invoice.router import sync_invoice
    monkeypatch.setattr(queue,'accept',lambda *a,**kw:({'id':'original'},True))
    def rejected(*a,**kw):raise HTTPException(409,'同步资料校验失败')
    monkeypatch.setattr(queue,'execute',rejected)
    with pytest.raises(HTTPException) as error:
        sync_invoice(1,prefer=None,db=Mock(),current_user={'sub':'1'})
    assert error.value.status_code==409


def test_inline_legacy_rechecks_authority_before_returning_result(monkeypatch):
    from unittest.mock import Mock
    from app.invoice.router import sync_invoice
    monkeypatch.setattr(queue,'accept',lambda *a,**kw:({'id':'original'},True))
    monkeypatch.setattr(queue,'execute',lambda *a,**kw:{'result':{'receipt':'private'}})
    def revoked(*a,**kw):raise HTTPException(403,'当前权限已变化')
    monkeypatch.setattr(queue,'read_task',revoked)
    with pytest.raises(HTTPException) as error:
        sync_invoice(1,prefer=None,db=Mock(),current_user={'sub':'1'})
    assert error.value.status_code==403


def test_legacy_first_uncertain_keeps_original_result_but_repeated_post_is_409(monkeypatch):
    import json
    from unittest.mock import Mock
    from app.invoice.router import sync_invoice
    task={'id':'original','status':'uncertain','message':'原结果待核对','result':{'ok':False,'okki_accepted':True,'inventory_pending':True}}
    monkeypatch.setattr(queue,'accept',lambda *a,**kw:(task,True))
    monkeypatch.setattr(queue,'execute',lambda *a,**kw:task)
    monkeypatch.setattr(queue,'read_task',lambda *a:task)
    first=sync_invoice(1,prefer=None,db=Mock(),current_user={'sub':'1'})
    assert json.loads(first.body)['data']==task['result']
    monkeypatch.setattr(queue,'accept',lambda *a,**kw:(task,False))
    with pytest.raises(HTTPException) as error:
        sync_invoice(1,prefer=None,db=Mock(),current_user={'sub':'1'})
    assert error.value.status_code==409


def test_rejected_original_recovery_uses_only_committed_outcome_binding(db,order,monkeypatch):
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id'])
    invoice=db.get(Invoice,order);invoice.sync_status='sync_failed';db.commit()
    row.outcome_binding=queue._binding(db,invoice)
    row.status='running';row.run_token='crashed';row.lease_until=beijing_now()-timedelta(seconds=1);db.commit()
    monkeypatch.setattr(queue,'_original_result',lambda *a:{'ok':False,'message':'小满明确拒绝原推单，请核对后重试'})
    restored=queue.execute(db,task['id'])
    assert restored['status']=='failed'
    assert queue.current(db,order,{'id':1})['id']==task['id']


def test_outcome_binding_requires_owned_resolved_original_finish(db,order,monkeypatch):
    from types import SimpleNamespace
    task=queue.accept(db,order,{'id':1});row=db.get(Task,task['id']);row.attempt_key='original';db.commit()
    invoice=db.get(Invoice,order)
    monkeypatch.setattr(orders.facts,'get',lambda *a:SimpleNamespace(safe_diff_json={'resolved':False}))
    queue.record_order_result(db,invoice,'original')
    assert row.outcome_binding is None
    monkeypatch.setattr(orders.facts,'get',lambda *a:SimpleNamespace(safe_diff_json={'resolved':True}))
    queue.record_order_result(db,invoice,'original')
    assert row.outcome_binding==queue._binding(db,invoice)
