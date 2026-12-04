"""Current employee authority at every installed linked workflow phase.

Provider evidence is read after the capture transaction ends. The ordinary
order executor owns durable original POST facts, even after authority is lost.
"""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import logging
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.auth.dependencies import require_any_permission, require_permission
from app.core.time import beijing_now
from app.invoice import legacy_sending, edit_authority, linked_sync_service as linked, order_sync_execution as orders
from app.invoice import linked_outbound_service, service, xiaoman_service
from app.invoice.stock_reservations import InventoryBusy
from app.commerce_transition.models import SendingClaim
from sqlalchemy import select
from app.portal.event_models import AuditEvent
from app.portal.upstream_authority import begin_employee_document_write
from app.receipt import balance, remote

logger=logging.getLogger(__name__)


def entry(db,invoice_id,user,*permissions,any_permission=False,allow_portal_delegate=False):
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        raise HTTPException(409,"关联同步授权必须从新事务开始",headers={'Cache-Control':'private, no-store'})
    db.expire_all()
    try:current=begin_employee_document_write(db,user,*(permissions if not any_permission else ()))
    except SQLAlchemyError:_unavailable()
    installed=current is not user
    if not installed:
        checker=require_any_permission(*permissions) if any_permission else require_permission(permissions[0])
        checker(user)  # Verified exact pre-portal schema retains its original JWT rule.
    elif any_permission and 'super_admin' not in current.get('roles',[]):
        if not set(permissions).intersection(current.get('permissions',[])):
            raise HTTPException(403,"当前账号无权查看关联同步",headers={'Cache-Control':'private, no-store'})
    legacy_sending.authorize(db, invoice_id)
    invoice=edit_authority.lock_document(db,invoice_id,force=installed)
    edit_authority._visible(db,invoice,current,allow_portal_delegate=allow_portal_delegate and installed)
    return invoice,current,installed


def _phase(db,invoice_id,identity,user,token=None,*,active=True):
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        raise HTTPException(409,"关联同步阶段存在未提交事务")
    try:invoice,current=edit_authority.prepare_recovery(db,invoice_id,user,'invoice:sync',allow_portal_delegate=True)
    except SQLAlchemyError:_unavailable()
    legacy_sending.authorize(db, invoice_id)
    row=db.get(linked.InvoiceLinkedSync,identity)
    if row is None or row.invoice_id!=invoice.id:raise HTTPException(404,"关联同步记录不存在")
    invoice,row=linked._lock(db,identity)
    if token is not None:
        if active:linked.ensure_running(db,invoice,identity,token)
        elif row.status not in {'done','manual'} or invoice.linked_sync_id is not None:
            raise HTTPException(409,"关联同步结果已变化，请读取原任务")
        if linked.snapshot(invoice)!=row.after or linked.latest(db,invoice.id).id!=identity:
            raise HTTPException(409,"关联同步对应的订单版本已变化，请核对原任务")
    return invoice,row,current


def _end_reads(db):
    if db.new or db.dirty or db.deleted:raise HTTPException(409,"外部取证产生了未提交业务修改")
    db.rollback();db.expire_all()


def _step(db,invoice_id,identity,user,token,key,result,expected=None):
    invoice,row,current=_phase(db,invoice_id,identity,user,token)
    if expected is not None and orders.capture(db,invoice,xiaoman_service.build_push_payload(db,invoice)[0])!=expected:
        raise HTTPException(409,"外部核对期间关联同步、订单或回款绑定已变化")
    row.steps={**row.steps,key:deepcopy(result)}
    db.commit()


def _capture(db,invoice_id,identity,user,token):
    invoice,row,current=_phase(db,invoice_id,identity,user,token)
    expected=orders.capture(db,invoice,xiaoman_service.build_push_payload(db,invoice)[0])
    frozen=_freeze(invoice)
    db.commit()
    return expected,frozen


def _freeze(invoice):
    frozen=SimpleNamespace(**{column.name:deepcopy(getattr(invoice,column.name)) for column in invoice.__table__.columns})
    frozen.items=[SimpleNamespace(**{column.name:deepcopy(getattr(item,column.name)) for column in item.__table__.columns}) for item in invoice.items]
    return frozen


def _finish(db,invoice_id,identity,user,token,status=None):
    invoice,row,current=_phase(db,invoice_id,identity,user,token)
    row.status=status or ('manual' if any(step['status']=='manual' for step in row.steps.values()) else 'done')
    row.run_token,row.lease_until=None,None
    if row.status in {'done','manual'}:invoice.linked_sync_id=None
    db.commit()


def _diagnose():
    failures=[]
    try:logger.warning('Linked synchronization evidence unavailable')
    except Exception as error:failures.append(error)
    try:print('[linked-sync] evidence unavailable',flush=True)
    except Exception as error:failures.append(error)
    return failures


def _unavailable():
    failures=_diagnose()
    error=HTTPException(503,'关联同步的当前授权暂不可确认，请稍后读取原任务',headers={'Cache-Control':'private, no-store'})
    if failures:raise error from ExceptionGroup('Linked diagnostics unavailable',failures)
    raise error from None


def _followup(db,invoice_id,identity,user):
    invoice,row,current=_phase(db,invoice_id,identity,user,token='completed',active=False)
    if edit_authority.portal_delegate_only(invoice, current):
        db.commit()
        return
    if row.steps['order']['status']!='done' or row.steps['outbound']['status']=='done':
        db.commit();return
    before=orders.state(row)
    frozen=_freeze(invoice)
    db.commit()
    from app.invoice import outbound_followup_service
    result=outbound_followup_service.safely_run(db,frozen,current,force_authority=True)
    _end_reads(db)
    invoice,row,current=_phase(db,invoice_id,identity,user,token='completed',active=False)
    if orders.state(row)!=before:raise HTTPException(409,"关联同步结果在出库核对期间已变化")
    row.steps={**row.steps,'outbound':result}
    if result.get('category') == 'inventory_busy':
        invoice.linked_sync_id = identity
        row.status, row.run_token, row.lease_until = 'pending', None, None
        db.commit()
        return
    row.status='done' if all(step['status']=='done' for step in row.steps.values()) else 'manual'
    db.commit()


def _defer_inventory(db, invoice_id, identity, user, recheck, *, token=None):
    invoice, row, current = _phase(db, invoice_id, identity, user)
    if recheck and edit_authority.portal_delegate_only(invoice, current):
        raise HTTPException(403, "代办门户订单不能重新处理回款或出库，请由原权限人员核对")
    if ((row.status == 'running' and row.run_token != token) or row.status == 'uncertain'
            or (row.status in {'done', 'manual'} and not recheck)):
        return row, invoice, current
    if row.status in {'done', 'manual'}:
        linked.ensure_idle(invoice)
        if row.steps['order']['status'] != 'done' or linked.snapshot(invoice) != row.after or linked.latest(db, invoice_id).id != identity:
            raise HTTPException(409, '原关联同步版本尚未完整核对，不能沿用任务')
        invoice.linked_sync_id = identity
        row.steps = {**row.steps, 'outbound': {'status': 'pending', 'message': '等待重新核对'},
                     'receipt': {'status': 'pending', 'message': '等待重新核对'}}
    if invoice.linked_sync_id != identity or linked.snapshot(invoice) != row.after:
        raise HTTPException(409, '该修改版本已结束或订单已变化，请核对原任务')
    uncertain = (invoice.sync_status == 'sync_uncertain' or orders.facts.unresolved(db, invoice)
                 or db.scalar(select(SendingClaim.id).where(SendingClaim.active_invoice_key == invoice_id)) is not None)
    key = 'order' if row.steps['order']['status'] != 'done' else 'outbound'
    row.status = 'uncertain' if uncertain else 'pending'
    row.steps = {**row.steps, key: {
        'status': 'uncertain' if uncertain else 'pending',
        'category': 'original_result' if uncertain else 'inventory_busy',
        'message': '原发送结果待核对，不会重复发送' if uncertain else '库存任务处理中，已排队，系统将自动继续同步'}}
    row.run_token, row.lease_until = None, None
    db.commit()
    invoice, row, current = _phase(db, invoice_id, identity, user)
    return row, invoice, current


def run(db, invoice_id, identity, user, *, recheck=False):
    try:
        return _run(db, invoice_id, identity, user, recheck=recheck)
    finally:
        db.rollback(); db.expire_all()


def _send_history(db, invoice_id):
    attempts = tuple(db.scalars(select(AuditEvent.id).where(AuditEvent.action == orders.facts.START,
        AuditEvent.safe_diff_json['invoice_id'].as_integer() == invoice_id).order_by(AuditEvent.id)).all())
    claims = tuple(db.scalars(select(SendingClaim.id).where(SendingClaim.invoice_id == invoice_id)
                             .order_by(SendingClaim.id)).all())
    return attempts, claims


def _finish_unsent_failure(db, invoice_id, identity, user, token, history):
    """Only the exact still-owned run with NO new durable attempt can fail safely."""
    if token is None or history is None:
        return
    try:
        invoice, row, _ = _phase(db, invoice_id, identity, user, token)
        safe = (invoice.sync_status == 'not_synced' and not invoice.sync_attempt
                and row.steps['order']['status'] == 'sending'
                and _send_history(db, invoice_id) == history
                and not orders.facts.unresolved(db, invoice)
                and db.scalar(select(SendingClaim.id).where(SendingClaim.active_invoice_key == invoice_id)) is None)
        if safe:
            row.steps = {**row.steps, 'order': {'status': 'failed', 'category': 'unsent_preparation',
                'message': '同步准备未完成，本次未发送；可重试当前任务'}}
            row.status, row.run_token, row.lease_until = 'failed', None, None
            db.commit()
        elif row.steps['order']['status'] == 'sending':
            # A committed START/claim survives the failed caller. Preserve its
            # responsibility and expose uncertainty instead of an abandoned lease.
            row.steps = {**row.steps, 'order': {'status': 'uncertain', 'category': 'original_result',
                'message': '原发送结果待核对，不会重复发送；请核对原任务'}}
            row.status, row.run_token, row.lease_until = 'uncertain', None, None
            db.commit()
        else:
            db.rollback()
    except Exception as error:
        db.rollback()
        logger.warning('Linked unsent failure cannot be finalized invoice=%s kind=%s', invoice_id, type(error).__name__)
        print(f'[linked-sync] original responsibility retained invoice={invoice_id}', flush=True)


def _run(db,invoice_id,identity,user,*,recheck=False):
    token = None
    before_send_history = None
    try:
        invoice,row,current=_phase(db,invoice_id,identity,user)
        if edit_authority.portal_delegate_only(invoice, current) and recheck:
            raise HTTPException(403, "代办门户订单不能重新处理回款或出库，请由原权限人员核对")
        if row.status in {'done','manual'} and recheck:
            linked.ensure_idle(invoice)
            if row.steps['order']['status']!='done' or linked.snapshot(invoice)!=row.after or linked.latest(db,invoice.id).id!=identity:
                raise HTTPException(409,"原关联同步版本尚未完整核对，不能沿用任务")
            row.status='pending';invoice.linked_sync_id=identity
            row.steps={**row.steps,'outbound':{'status':'pending','message':'等待重新核对'},
                       'receipt':{'status':'pending','message':'等待重新核对'}}
        elif row.status in {'done','manual','uncertain'}:
            return row,invoice,current
        if row.status=='running':
            if not row.lease_until or row.lease_until<=beijing_now():row.status='uncertain'
            db.commit()
            invoice,row,current=_phase(db,invoice_id,identity,user)
            return row,invoice,current
        if invoice.linked_sync_id!=identity or linked.snapshot(invoice)!=row.after:
            raise HTTPException(409,"该修改版本已结束或订单已变化，请核对原任务")
        token=uuid4().hex
        before_send_history = _send_history(db, invoice_id)
        row.status,row.run_token,row.lease_until='running',token,beijing_now()+timedelta(minutes=30)
        order_done=row.steps['order']['status']=='done'
        db.commit()
        if not order_done:
            _step(db,invoice_id,identity,user,token,'order',{'status':'sending','message':'正在更新原小满订单'})
            try:
                result=orders.run(db,invoice_id,user,linked_id=identity,linked_token=token,follow_outbound=False)
            except InventoryBusy:
                db.rollback(); db.expire_all()
                return _defer_inventory(db, invoice_id, identity, user, False, token=token)
            except HTTPException as error:
                if error.status_code!=409:raise
                db.rollback();db.expire_all()
                invoice,row,current=_phase(db,invoice_id,identity,user,token)
                status='uncertain' if invoice.sync_status=='sync_uncertain' or orders.facts.unresolved(db,invoice) else 'failed'
                db.commit()
                _step(db,invoice_id,identity,user,token,'order',{'status':status,'message':str(error.detail)[:500]})
                _finish(db,invoice_id,identity,user,token,status)
                invoice,row,current=_phase(db,invoice_id,identity,user);return row,invoice,current
            _end_reads(db)
            if not result.get('ok'):
                invoice,row,current=_phase(db,invoice_id,identity,user,token)
                status='uncertain' if (result.get('category') in linked.ORIGINAL_ADDITION_REVIEW
                    or result.get('okki_accepted') or result.get('inventory_pending')
                    or result.get('execution_changed') or invoice.sync_status=='sync_uncertain' or orders.facts.unresolved(db,invoice)) else 'failed'
                db.commit()
                _step(db,invoice_id,identity,user,token,'order',linked.order_failure_step(result,status))
                _finish(db,invoice_id,identity,user,token,status)
                invoice,row,current=_phase(db,invoice_id,identity,user);return row,invoice,current
            _step(db,invoice_id,identity,user,token,'order',{'status':'done','message':'原小满订单已更新，库存收尾完成'})
        invoice,row,current=_phase(db,invoice_id,identity,user,token)
        outbound_done=row.steps['outbound']['status'] in {'done','manual'}
        db.commit()
        if not outbound_done:
            expected,frozen=_capture(db,invoice_id,identity,user,token)
            try:
                order=remote.read(db,'/v1/invoices/order/info',{'order_id':frozen.xiaoman_order_id})
                result=linked_outbound_service.summarize(db,frozen,order)
            except Exception:
                _diagnose();result={'status':'manual','message':'订单已同步，出库摘要暂不可用，请核对原单'}
            finally:_end_reads(db)
            _step(db,invoice_id,identity,user,token,'outbound',result,expected)
        expected,frozen=_capture(db,invoice_id,identity,user,token)
        receipt = None
        try:live=remote.order_snapshot(db,frozen)
        except Exception as error:
            _diagnose()
            receipt = linked.receipt_read_failure(error)
        finally:_end_reads(db)
        invoice,row,current=_phase(db,invoice_id,identity,user,token)
        if orders.capture(db,invoice,xiaoman_service.build_push_payload(db,invoice)[0])!=expected:
            raise HTTPException(409,"回款核对期间关联同步、订单或回款绑定已变化")
        if receipt is None:
            try:
                summary=balance.calculate(db,invoice,live,current=True)
                effective,total=remote.money(summary['effective_amount']),remote.money(summary['total_amount'])
                receipt={'status':'done','message':'原回款金额与手续费保持不变；新增收款或退款须另行登记',
                    'balance':summary,'unpaid_amount':str(max(total-effective,0)),'overpaid_amount':str(max(effective-total,0))}
                if invoice.order_type!='presale' and (Decimal(summary['remaining_amount'])<0 or effective>total):
                    receipt.update(status='manual',message='已登记或生效金额超过新订单金额，请核对原回款；未修改实际收款')
            except (ValueError, HTTPException) as error:
                if isinstance(error, HTTPException) and error.status_code != 409:
                    raise
                _diagnose()
                db.rollback();db.expire_all()
                receipt=linked.receipt_balance_failure(error)
                _step(db,invoice_id,identity,user,token,'receipt',receipt,expected)
                invoice,row,current=_phase(db,invoice_id,identity,user,token)
        row.steps={**row.steps,'receipt':receipt};db.commit()
        _finish(db,invoice_id,identity,user,token)
        _followup(db,invoice_id,identity,user)
        invoice,row,current=_phase(db,invoice_id,identity,user);return row,invoice,current
    except Exception:
        db.rollback()
        _finish_unsent_failure(db, invoice_id, identity, user, token, before_send_history)
        raise
