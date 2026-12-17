"""Owned MySQL queue deduplication and nonblocking stock contention."""
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy.orm import Session
from app.invoice import order_sync_queue as queue, outbound_mode
from app.invoice.models import OrdinaryOrderSyncTask as Task
from test_mysql_order_push_execution import setup_push
from mysql_current_fixture import current_queue_schema  # noqa: F401


def test_simultaneous_accepts_share_one_task(editor, monkeypatch, tmp_path):
    setup_push(editor, monkeypatch, tmp_path)
    def accept():
        with Session(editor.ctx.engine) as db:
            return queue.accept(db, editor.invoice_id, {'sub': str(editor.ctx.actor)})
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: accept(), range(2)))
    assert results[0]['id'] == results[1]['id']
    with Session(editor.ctx.engine) as db:
        assert db.query(Task).filter_by(invoice_id=editor.invoice_id).count() == 1


def test_concurrent_owner_handoff_after_delegate_create(editor, monkeypatch, tmp_path):
    from app.core.config import get_settings
    from app.invoice import linked_outbound_service, outbound_followup_service
    from app.invoice.models import Invoice, InvoiceDelegateGrant, OkkiOutboundTask
    from test_mysql_invoice_cancellation_refresh import demote_admin

    followup = outbound_followup_service.safely_run
    case = setup_push(editor, monkeypatch, tmp_path)
    monkeypatch.setattr(outbound_followup_service, "safely_run", followup)
    monkeypatch.setattr(get_settings(), "OKKI_OUTBOUND_AUTO_ENABLED", True)
    monkeypatch.setattr(linked_outbound_service, "find_related", lambda *args: [])
    demote_admin(editor, ["invoice:read", "invoice:sync"])
    owner, delegate = editor.ctx.actor, editor.ctx.admin
    with Session(editor.ctx.engine) as db:
        db.add(InvoiceDelegateGrant(delegate_user_id=delegate, sales_user_id=owner, created_by=owner))
        db.commit()
        original = queue.accept(db, editor.invoice_id, {"id": delegate})
        first = queue.execute(db, original["id"], propagate_errors=True)
        assert first["status"] == "done", first
        assert not db.get(Invoice, editor.invoice_id).outbound_auto_requested
        assert not db.query(OkkiOutboundTask).filter_by(invoice_id=editor.invoice_id).count()

    def accept():
        with Session(editor.ctx.engine) as db:
            return queue.accept(db, editor.invoice_id, {"id": owner})["id"]

    with ThreadPoolExecutor(max_workers=2) as workers:
        identities = list(workers.map(lambda _: accept(), range(2)))
    assert identities[0] == identities[1] != original["id"]
    with Session(editor.ctx.engine) as db:
        result = queue.execute(db, identities[0], propagate_errors=True)
        assert result["result"]["outbound_sync"]["status"] == "pending", result
        task = db.query(OkkiOutboundTask).filter_by(invoice_id=editor.invoice_id).one()
        assert task.order_id == case.target and task.status == "pending"
    assert accept() == identities[0]
    assert len(case.posts) == 1


def test_busy_lock_resumes_original_task_and_finishes_once(editor, monkeypatch, tmp_path):
    c = setup_push(editor, monkeypatch, tmp_path)
    from app.receipt.models import ReceiptAttachment, ReceiptIntent
    with Session(editor.ctx.engine) as db:
        for intent in db.query(ReceiptIntent).filter_by(invoice_id=editor.invoice_id):
            for proof_id in intent.attachment_ids:
                db.get(ReceiptAttachment,proof_id).created_by=editor.ctx.actor
        db.commit()
    from app.invoice import order_sync_execution as orders
    errors=[]
    for name in ('prepare','claim'):
        original=getattr(orders,name)
        def traced(*args,_original=original,_name=name,**kwargs):
            try:return _original(*args,**kwargs)
            except Exception as error:
                errors.append((_name,type(error).__name__,str(error)))
                raise
        monkeypatch.setattr(orders,name,traced)
    with Session(editor.ctx.engine) as db:
        task = queue.accept(db, editor.invoice_id, {'sub': str(editor.ctx.actor)})
    with Session(editor.ctx.engine) as other:
        with outbound_mode.executor_fence(other) as acquired:
            assert acquired
            with Session(editor.ctx.engine) as db:
                assert queue.execute(db, task['id'])['status'] == 'pending'
            assert c.posts == []
    with Session(editor.ctx.engine) as db:
        result = queue.execute(db, task['id'])
        assert result['status'] == 'done', (result,errors)
    assert len(c.posts) == 1
    with Session(editor.ctx.engine) as db:
        assert queue.accept(db, editor.invoice_id, {'sub': str(editor.ctx.actor)})['id'] == task['id']
        assert queue.execute(db, task['id']) is None
    assert len(c.posts) == 1

def test_original_success_callback_survives_followup_permission_failure(editor, monkeypatch, tmp_path):
    from fastapi import HTTPException
    from app.invoice import outbound_followup_service
    from app.receipt.models import ReceiptAttachment, ReceiptIntent
    c=setup_push(editor,monkeypatch,tmp_path)
    with Session(editor.ctx.engine) as db:
        for intent in db.query(ReceiptIntent).filter_by(invoice_id=editor.invoice_id):
            for proof_id in intent.attachment_ids:db.get(ReceiptAttachment,proof_id).created_by=editor.ctx.actor
        db.commit()
        task=queue.accept(db,editor.invoice_id,{'sub':str(editor.ctx.actor)})
    def revoked(*a,**kw):raise HTTPException(403,'权限已撤销')
    monkeypatch.setattr(outbound_followup_service,'safely_run',revoked)
    with Session(editor.ctx.engine) as db:
        result=queue.execute(db,task['id'])
        assert result['status']=='done'
        row=db.get(Task,task['id'])
        assert row.outcome_binding and row.command_binding==row.outcome_binding
        assert row.active_invoice_id is None
    assert len(c.posts)==1


def test_microsecond_newest_order_is_shared_by_accept_and_current(editor, monkeypatch, tmp_path):
    from datetime import datetime,timedelta
    setup_push(editor,monkeypatch,tmp_path)
    with Session(editor.ctx.engine) as db:
        task=queue.accept(db,editor.invoice_id,{'sub':str(editor.ctx.actor)})
        old=db.get(Task,task['id']);queue._finish(old,'failed',{'ok':False})
        old.created_at=datetime(2026,12,2,12,0,0,100)
        newer=Task(id='00000000000000000000000000000000',invoice_id=old.invoice_id,version=old.version,command_binding=old.command_binding,created_by=old.created_by,status='done',result={'ok':True},created_at=old.created_at+timedelta(microseconds=1))
        newer_id=newer.id
        db.add(newer);db.commit()
        assert queue.current(db,editor.invoice_id,{'sub':str(editor.ctx.actor)})['id']==newer_id
        assert queue.accept(db,editor.invoice_id,{'sub':str(editor.ctx.actor)})['id']==newer_id


def test_explicit_rejection_remains_visible_until_business_edit_or_manual_retry(editor, monkeypatch, tmp_path):
    import asyncio
    import httpx
    from app.invoice import okki_client
    from app.invoice.models import Invoice
    from app.receipt.models import ReceiptAttachment, ReceiptIntent
    c=setup_push(editor,monkeypatch,tmp_path)
    from app.auth.models import ArkRole,ArkPermission,ArkUserRole,ArkRolePermission
    from sqlalchemy import select
    from uuid import uuid4
    with Session(editor.ctx.engine) as db:
        permission=db.scalar(select(ArkPermission).where(ArkPermission.code=='invoice:read'))
        if permission is None:
            permission=ArkPermission(code='invoice:read',module='invoice',action='read',label='Isolated read',kind='action',is_legacy=False,sort=1)
            db.add(permission);db.flush()
        role=ArkRole(name='queue-read-'+uuid4().hex[:12],label='Isolated queue read')
        db.add(role);db.flush()
        db.add_all([ArkRolePermission(role_id=role.id,permission_id=permission.id),ArkUserRole(user_id=editor.ctx.actor,role_id=role.id)])
        db.commit()
    with Session(editor.ctx.engine) as db:
        for intent in db.query(ReceiptIntent).filter_by(invoice_id=editor.invoice_id):
            for proof_id in intent.attachment_ids:db.get(ReceiptAttachment,proof_id).created_by=editor.ctx.actor
        db.commit()
        task=queue.accept(db,editor.invoice_id,{'sub':str(editor.ctx.actor)})
    def rejected(url,**kwargs):
        c.posts.append(kwargs['json'])
        return httpx.Response(422,json={'message':'known supplier rejection'})
    monkeypatch.setattr(okki_client.httpx,'post',rejected)
    with Session(editor.ctx.engine) as db:
        failed=queue.execute(db,task['id'])
        assert failed['status']=='failed'
        row=db.get(Task,task['id'])
        assert row.outcome_binding and row.command_binding==row.outcome_binding
    get_route=f'/api/invoice/invoices/{editor.invoice_id}/sync-task'
    response=asyncio.run(editor.write(get_route,{},'GET'))
    assert response.status_code==200,response.text
    visible=response.json()['data']
    assert visible['status']=='failed' and visible['message']==failed['message']
    listing=asyncio.run(editor.write('/api/invoice/invoices?page_size=100',{},'GET'))
    assert listing.status_code==200,listing.text
    listed=next(row for row in listing.json()['data']['items'] if row['id']==editor.invoice_id)
    assert listed['sync_task']['status']=='failed'
    assert listed['sync_task']['message']==failed['message']
    assert len(c.posts)==1
    # No scheduler or read retried the supplier rejection; only a new explicit request does.
    with Session(editor.ctx.engine) as db:
        retried=queue.accept(db,editor.invoice_id,{'sub':str(editor.ctx.actor)})
        assert retried['id']!=task['id']
        queue._finish(db.get(Task,retried['id']),'failed',{'ok':False,'message':'未发送的手动重试'})
        db.commit()
    with Session(editor.ctx.engine) as db:
        db.get(Invoice,editor.invoice_id).remark='new business content';db.commit()
    response=asyncio.run(editor.write(get_route,{},'GET'))
    assert response.status_code==200 and response.json()['data'] is None
    listing=asyncio.run(editor.write('/api/invoice/invoices?page_size=100',{},'GET'))
    assert listing.status_code==200,listing.text
    listed=next(row for row in listing.json()['data']['items'] if row['id']==editor.invoice_id)
    assert listed.get('sync_task') is None
    assert len(c.posts)==1
