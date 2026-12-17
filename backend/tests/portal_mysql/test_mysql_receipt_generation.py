"""Actual ready-intent generation on owned MySQL; no supplier POST or cloud IO."""
from decimal import Decimal
import json
import httpx
from uuid import uuid4
from app.auth.models import ArkUser,ArkUserRole
from app.commerce_transition.models import SendingClaim,ClaimEvidence
from app.invoice.models import InvoiceDelegateGrant
from app.invoice import okki_client
from app.receipt import retry_service
from app.receipt.models import ReceiptAttempt
import pytest
from sqlalchemy import Column, MetaData, Table, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from app.core.time import beijing_today
from app.invoice.models import Invoice
from app.receipt import attachments,remote,sync_service
from app.receipt.models import ReceiptAttachment
from app.receipt.models import Receipt,ReceiptIntent,ReceiptLog
from app.sales_return.models import ReturnEffect, ReturnReceipt
from test_mysql_full_application import assembled,boot  # noqa: F401
from test_mysql_receipt_authority import receipt_app,login,change_user  # noqa: F401
from test_mysql_receipt_reads import read_app,read_snapshot  # noqa: F401


@pytest.fixture
def generation_app(read_app,monkeypatch):
    c=read_app
    with Session(c.ctx.engine) as db:
        actor=db.get(ArkUser,c.ctx.actor)
        active=actor.is_active
        roles=set(db.scalars(select(ArkUserRole.role_id).where(ArkUserRole.user_id==actor.id)))
        assert not db.scalar(select(ReceiptIntent.id).where(ReceiptIntent.status=='ready'))
    # The real balance calculation also reads return credits and cash adjustments.
    metadata = MetaData()
    for model in (ReturnEffect, ReturnReceipt, ReceiptAttempt, SendingClaim, ClaimEvidence):
        Table(model.__tablename__, metadata, *(Column(col.name, col.type, primary_key=col.primary_key)
              for col in model.__table__.columns))
    metadata.create_all(c.ctx.engine)
    with c.ctx.engine.begin() as connection:
        for name,column in [('uq_owned_generation_request','request_key'),('uq_owned_generation_auto','auto_key')]:
            index=connection.execute(text(f"SHOW INDEX FROM ark_receipts WHERE Key_name='{name}'")).mappings().all()
            if index:
                assert [row['Column_name'] for row in index]==[column]
                assert all(row['Non_unique']==0 for row in index)
            else:
                connection.execute(text(f'ALTER TABLE ark_receipts ADD UNIQUE KEY {name}({column})'))
    with Session(c.ctx.engine) as db:
        invoice=db.get(Invoice,c.invoice_id)
        invoice.surcharge_amount=Decimal('8')
        # A presale balance requires each existing payment to belong to this OKKI order.
        for receipt in db.scalars(select(Receipt).where(Receipt.invoice_id == invoice.id)):
            receipt.xiaoman_order_id = invoice.xiaoman_order_id
        intent=db.scalar(select(ReceiptIntent).where(ReceiptIntent.invoice_id==invoice.id))
        intent.status='ready';intent.eligible=1;intent.created_by=c.ctx.actor
        intent.amount=Decimal('32');intent.currency=invoice.currency;intent.customer_id=invoice.customer_id
        intent.collection_date=beijing_today();intent.payment_type='T/T';intent.remark='Ready original intent'
        intent.attempt_token=None;intent.lease_until=None;intent.receipt_id=None;intent.last_error=None
        db.commit()
    def order_receipts(db,identity):c.io.append(('fees',str(identity)));return []
    monkeypatch.setattr(remote,'order_receipts',order_receipts)
    c.intent_invoices={c.invoice_id,c.foreign_invoice_id}
    try:
        yield c
    finally:
        with Session(c.ctx.engine) as db:
            db.query(ReceiptIntent).filter(ReceiptIntent.invoice_id.in_(c.intent_invoices)).delete()
            db.query(InvoiceDelegateGrant).filter_by(delegate_user_id=c.ctx.actor,sales_user_id=c.other_id).delete()
            db.query(ArkUserRole).filter_by(user_id=c.other_id,role_id=c.roles['both']).delete()
            db.get(ArkUser,c.ctx.actor).is_active=active
            current=set(db.scalars(select(ArkUserRole.role_id).where(ArkUserRole.user_id==c.ctx.actor)))
            for role in current-roles:
                db.query(ArkUserRole).filter_by(user_id=c.ctx.actor,role_id=role).delete()
            for role in roles-current:
                db.add(ArkUserRole(user_id=c.ctx.actor,role_id=role))
            db.commit()


def assert_conversion_delta(before,after,c,identity):
    # All columns of the explicitly finite 15-model graph; not the entire database.
    models=(Receipt,ReceiptLog,ReceiptAttachment,ReceiptIntent)
    old_receipts={row[0]:row for row in before[0]}
    new_receipts={row[0]:row for row in after[0]}
    assert set(new_receipts)==set(old_receipts)|{identity}
    assert all(new_receipts[key]==row for key,row in old_receipts.items())
    old_logs={row[0]:row for row in before[1]};new_logs={row[0]:row for row in after[1]}
    assert len(new_logs)==len(old_logs)+1
    assert all(new_logs[key]==row for key,row in old_logs.items())
    for index,allowed in [(2,{'receipt_id'}),(3,{'status','receipt_id','last_error','updated_at'})]:
        names=list(models[index].__table__.columns.keys())
        previous={row[0]:row for row in before[index]};current={row[0]:row for row in after[index]}
        assert set(previous)==set(current)
        for key,values in previous.items():
            selected=key==c.proofs['intent'] if index==2 else values[names.index('invoice_id')]==c.invoice_id
            for name,old,new in zip(names,values,current[key]):
                if not selected or name not in allowed:assert old==new,(index,key,name,old,new)
    assert before[4:]==after[4:]


def run_worker(c):
    # Exercise the unfiltered queue. Never move a reservation belonging to another test.
    with Session(c.ctx.engine) as db:
        ready=set(db.scalars(select(ReceiptIntent.invoice_id).where(ReceiptIntent.status=='ready')))
        assert ready <= {c.invoice_id},ready
    with Session(c.ctx.engine,autoflush=False,expire_on_commit=False) as db:
        sync_service.generate_ready(db)


def assert_converted(c,amount='32',charge='2'):
    with Session(c.ctx.engine) as db:
        intent=db.scalar(select(ReceiptIntent).where(ReceiptIntent.invoice_id==c.invoice_id))
        rows=db.scalars(select(Receipt).where(Receipt.source=='auto',Receipt.invoice_id==c.invoice_id)).all()
        assert len(rows)==1
        row=rows[0]
        assert intent.status=='converted' and intent.receipt_id==row.id
        assert row.amount==Decimal(amount) and row.bank_charge==Decimal(charge)
        assert row.created_by==c.ctx.actor and row.auto_key==f'invoice:{c.invoice_id}:initial'
        assert row.request_key==f'auto_invoice_{c.invoice_id}'
        assert row.status=='active' and row.sync_status=='pending' and row.source=='auto'
        assert row.attachment_ids==intent.attachment_ids==[c.proofs['intent']]
        logs=db.scalars(select(ReceiptLog).where(ReceiptLog.receipt_id==row.id)).all()
        assert len(logs)==1 and logs[0].action=='created' and logs[0].created_by==c.ctx.actor
        assert db.get(ReceiptAttachment,c.proofs['intent']).receipt_id==row.id
        assert intent.last_error is None and intent.created_by==row.created_by
        return row.id


def assert_scheduled_conversion(c,denied):
    from fastapi import HTTPException
    from app.receipt import balance,generation_service

    def totals():
        with Session(c.ctx.engine) as db:
            summary=balance.calculate(db,db.get(Invoice,c.invoice_id),{'rows':[]})
            return tuple(Decimal(summary[k]) for k in ('registered_amount','remaining_amount'))

    before=read_snapshot(c)
    c.io.clear()
    with Session(c.ctx.engine,autoflush=False) as db:
        with pytest.raises(HTTPException) as error:
            generation_service.generate(db,c.invoice_id,c.ctx.actor)
        assert error.value.status_code==denied
    assert read_snapshot(c)==before and c.io==[] and c.calls==[]
    assert totals()==(52,76)
    run_worker(c)
    identity=assert_converted(c)
    after=read_snapshot(c)
    assert_conversion_delta(before,after,c,identity)
    assert totals()==(52,76)
    run_worker(c)
    assert read_snapshot(c)==after and c.calls==[]
    return identity


def current_sender(c,identity):
    with Session(c.ctx.engine) as db:
        row=db.get(Receipt,identity)
        invoice=db.get(Invoice,c.invoice_id)
        assert row.xiaoman_order_id==invoice.xiaoman_order_id
        return sync_service._current_sender(db,invoice,row)


def assert_blocked_then_takeover(c,identity,monkeypatch):
    from app.receipt import sender
    posts=[]
    remote_id=str(8000000+identity)
    def post(url,**kwargs):
        assert url.endswith('/v1/invoices/receipt/push')
        posts.append(kwargs['json'])
        return httpx.Response(200,json={'code':200,'data':{'cash_collection_id':remote_id,
                                                            'cash_collection_no':'HK'+remote_id}})
    monkeypatch.setattr(httpx,'post',post)
    monkeypatch.setattr(okki_client,'ensure_access_token',lambda *a,**kw:'synthetic')
    monkeypatch.setattr(okki_client,'_base_url',lambda:'https://supplier.invalid')
    monkeypatch.setattr(remote,'read',lambda *a,**kw:[])
    monkeypatch.setattr(sync_service,'refresh_accepted',lambda *a:None)
    with pytest.raises(sender.SenderIneligible,match=sender.BLOCKED_MESSAGE):
        current_sender(c,identity)
    with Session(c.ctx.engine) as db:
        sync_service.deliver(db,identity)
        db.expire_all()
        row=db.get(Receipt,identity)
        assert row.sync_status=='failed' and row.recovery_kind=='blocked' and row.last_error==sender.BLOCKED_MESSAGE
        claims=db.query(SendingClaim).filter_by(invoice_id=c.invoice_id)
        audits=db.query(ReceiptLog).filter_by(receipt_id=identity,action='sender_takeover')
        assert claims.count()==audits.count()==len(posts)==0
        assert row.created_by==c.ctx.actor
        # Transfer the invoice to a currently authorized owner after the failed send.
        db.get(Invoice,c.invoice_id).sales_user_id=c.other_id
        db.add(ArkUserRole(user_id=c.other_id,role_id=c.roles['both']))
        db.commit()
        retry_service.retry(db,identity,{'id':c.other_id,'sub':str(c.other_id)})
        db.commit()
        audit=audits.one()
        detail=json.loads(audit.message)
        assert audit.created_by==detail['to_actor']==c.other_id and detail['from_actor']==c.ctx.actor
        assert detail['reason'] and detail['at'] and row.created_by==c.ctx.actor
        db.rollback()
        sync_service.deliver(db,identity)
        db.rollback()
        assert row.sync_status=='synced',row.last_error
        assert row.xiaoman_receipt_id==remote_id and len(posts)==1
        assert Decimal(posts[0]['amount'])==30 and Decimal(posts[0]['bank_charge'])==0
        db.rollback()
        sync_service.deliver(db,identity)
        db.rollback()
        assert len(posts)==audits.count()==1 and claims.one().responsibilities['actor_id']==c.other_id
        assert row.created_by==db.query(ReceiptIntent).filter_by(invoice_id=c.invoice_id).one().created_by==c.ctx.actor
        assert row.amount==32 and row.bank_charge==2 and c.calls==[]


@pytest.mark.parametrize('revoke',['disabled','roles','write'])
def test_generation_revocation_denies_explicit_and_blocks_delivery(generation_app,monkeypatch,revoke):
    c=generation_app
    with c.app.client() as client:
        root=login(client,c,c.root_name)
        change_user(client,c,root,{'is_active':False} if revoke=='disabled' else
                    {'role_ids':[]} if revoke=='roles' else {'role_ids':[c.roles['read']]})
    identity=assert_scheduled_conversion(c,403)
    assert_blocked_then_takeover(c,identity,monkeypatch)


def test_generation_actual_invoice_scope_not_portal_owner(generation_app,monkeypatch):
    c=generation_app
    with c.app.client() as client:
        root=login(client,c,c.root_name)
        change_user(client,c,root,{'role_ids':[c.roles['both'],c.roles['invoice:read_all']]})
        with Session(c.ctx.engine) as db:
            db.get(Invoice,c.invoice_id).sales_user_id=c.other_id;db.commit()
        # Invoice editor access can authorize the automatic sender, not explicit generation.
        identity=assert_scheduled_conversion(c,404)
        assert current_sender(c,identity)==c.ctx.actor
        change_user(client,c,root,{'role_ids':[c.roles['both']]})
    with Session(c.ctx.engine) as db:
        db.add(InvoiceDelegateGrant(delegate_user_id=c.ctx.actor,sales_user_id=c.other_id))
        db.commit()
    assert current_sender(c,identity)==c.ctx.actor
    with Session(c.ctx.engine) as db:
        db.query(InvoiceDelegateGrant).filter_by(delegate_user_id=c.ctx.actor,sales_user_id=c.other_id).delete()
        db.commit()
    assert_blocked_then_takeover(c,identity,monkeypatch)


def test_generation_missing_original_actor_is_not_implicit_system(generation_app):
    c=generation_app
    with c.ctx.engine.connect() as conn:
        assert conn.execute(text("SHOW COLUMNS FROM ark_receipts LIKE 'created_by'")).mappings().one()['Null']=='NO'
    with Session(c.ctx.engine) as db:
        intent=db.scalar(select(ReceiptIntent).where(ReceiptIntent.invoice_id==c.invoice_id))
        intent.created_by=None
        identity=intent.id
        db.commit()
    before=read_snapshot(c)
    c.io.clear()
    run_worker(c)
    after=read_snapshot(c)
    assert before[:3]==after[:3] and before[4:]==after[4:] and c.calls==[]
    names=list(ReceiptIntent.__table__.columns.keys())
    assert len(before[3])==len(after[3])
    for old,new in zip(before[3],after[3]):
        for name,left,right in zip(names,old,new):
            if old[0]!=identity or name not in {'last_error','updated_at'}:
                assert left==right,name
    with Session(c.ctx.engine) as db:
        intent=db.get(ReceiptIntent,identity)
        assert intent.status=='ready' and intent.created_by is None and intent.receipt_id is None
        assert intent.last_error=='自动回款生成暂未完成，请核查凭证与订单状态'
    assert c.io==[] and c.calls==[]


def test_generation_file_evidence_releases_invoice_lock(generation_app,monkeypatch):
    c=generation_app;observed=[];original=attachments.verify_storage
    def unlocked(bindings):
        with Session(c.ctx.engine) as other:
            try:
                invoice=other.scalar(select(Invoice).where(Invoice.id==c.invoice_id).with_for_update(nowait=True))
                assert invoice is not None
                observed.append('unlocked')
            except OperationalError:
                observed.append('locked')
        return original(bindings)
    monkeypatch.setattr(attachments,'verify_storage',unlocked)
    run_worker(c)
    assert observed==['unlocked']
    assert_converted(c)
    assert c.calls==[]


@pytest.mark.parametrize('route',['worker','manual','batch'])
def test_presale_real_registration_above_order_total(generation_app,route,monkeypatch):
    from copy import deepcopy
    from app.receipt import invoice_link
    from app.receipt.schemas import ReceiptDraft
    from app.invoice.settlement_service import goods_balance
    from test_mysql_receipt_batch_create import financial_snapshot
    from mysql_generation_presale import create_presale

    c=generation_app
    create_presale(c,monkeypatch,gross='108' if route=='worker' else None,purpose='presale_advance')

    def summary():
        with Session(c.ctx.engine) as db:
            invoice=db.get(Invoice,c.invoice_id)
            result=goods_balance(db,invoice,{'rows':[]})
            assert Decimal(result['pool_available_amount'])==Decimal(result['effective_amount'])==0
            return tuple(Decimal(result[k]) for k in ('registered_amount','remaining_amount'))

    if route=='worker':
        assert summary()==(108,-27)
        run_worker(c)
        assert_converted(c,'108','8')
        original=financial_snapshot(c)
        run_worker(c)
        with Session(c.ctx.engine) as db:
            invoice=db.get(Invoice,c.invoice_id)
            with pytest.raises(ValueError,match='本次回款已提交'):
                invoice_link.save_draft(db,invoice,ReceiptDraft(amount='109',bank_charge='8',
                    purpose='presale_advance',payment_type='T/T',collection_date=beijing_today(),
                    attachment_ids=[c.proofs['intent']]),c.ctx.actor)
        assert financial_snapshot(c)==original
    else:
        assert summary()==(0,81)
        with c.app.client() as client:
            headers=login(client,c,c.owner_name)
            response=client.get('/api/receipts/order-balance/'+str(c.invoice_id),headers=headers)
            assert response.status_code==200,response.text
            version=response.json()['data']['version']
            allocation=dict(invoice_id=c.invoice_id,amount='108',bank_charge='8',
                            purpose='presale_advance',balance_version=version)
            payload=dict(request_key=uuid4().hex,collection_date=str(beijing_today()),
                         payment_type='T/T',attachment_ids=[c.proofs['unbound']])
            path='/api/receipts'
            if route=='batch':
                path+='/batches'
                payload.update(amount='108',allocations=[allocation])
            else:
                payload.update(allocation)
            def submit(amount,charge):
                data=deepcopy(payload)
                data['amount']=amount
                target=data['allocations'][0] if route=='batch' else data
                target.update(amount=amount,bank_charge=charge)
                return client.post(path,headers=headers,json=data)
            before=financial_snapshot(c)
            denied=submit('108','108')
            assert denied.status_code==(422 if route=='batch' else 409),denied.text
            assert financial_snapshot(c)==before
            result=submit('108','8')
            assert result.status_code==200,result.text
            original=financial_snapshot(c)
            replay=submit('108','8')
            assert replay.status_code==200 and replay.json()['data']['id']==result.json()['data']['id']
            assert financial_snapshot(c)==original
            conflict=submit('109','8')
            assert conflict.status_code==409 and '提交标识' in conflict.text,conflict.text
            assert financial_snapshot(c)==original
    assert summary()==(108,-27) and c.calls==[]
    with Session(c.ctx.engine) as db:
        row=db.query(Receipt).filter_by(invoice_id=c.invoice_id).one()
        assert row.amount==108 and row.bank_charge==8 and row.amount-row.bank_charge==100
        assert row.purpose=='presale_advance' and row.created_by==c.ctx.actor
        assert row.xiaoman_order_id==db.get(Invoice,c.invoice_id).xiaoman_order_id
        assert row.status=='active' and row.sync_status=='pending'
        assert db.query(ReceiptLog).filter_by(receipt_id=row.id,action='created').one().created_by==c.ctx.actor
        assert bool(row.batch_id)==(route=='batch')
