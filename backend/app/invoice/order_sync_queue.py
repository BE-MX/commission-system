"""Durable ordinary order synchronization intents; unknown sends are never replayed."""
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_, select

from app.core.time import beijing_now
from app.portal.authority import sync_lock_step
from app.portal.errors import TransactionBusy
from app.invoice import edit_authority, linked_sync_service as linked
from app.invoice.models import OrdinaryOrderSyncTask as Task
from app.invoice.stock_reservations import InventoryBusy


logger = logging.getLogger(__name__)
_pool_lock = Lock()
_pool = None
_inflight = {}
_stopping = False
RECEIPT_REVIEW = '原订单已同步，自动回款记录需核对，请勿重复同步订单'


def newest_order():
    """Shared latest-task order: active owner, microsecond creation, stable identity."""
    return Task.newest_order()


def describe(row):
    if row is None:
        return None
    result = {'id': row.id, 'invoice_id': row.invoice_id, 'status': row.status, 'version': row.version,
            'message': (row.result or {}).get('message', '已排队，系统将自动继续同步'),
            'result': row.result, 'created_at': row.created_at, 'updated_at': row.updated_at}
    if original_order_review(row):
        result['category'] = row.result['category']
    return result


def _describe_for(row, actor_id, *, order_only=False):
    result = describe(row)
    if result and (order_only or row.created_by != int(actor_id)):
        result['result'] = None
        if not original_order_review(row):
            result['message'] = '订单同步任务'
    return result


def original_order_review(row):
    return (row.result or {}).get('category') in linked.ORIGINAL_ORDER_REVIEW


def _active(db, invoice_id):
    return db.scalar(select(Task).where(Task.active_invoice_id == invoice_id)
                     .with_for_update().execution_options(populate_existing=True))


def _binding(db, invoice, completed=None, *, waiting=None, blocked=None):
    from app.invoice.order_sync_versions import bindings
    return bindings(db, [invoice], completed={invoice.id: completed} if completed else None,
                    waiting=waiting, blocked=blocked)[invoice.id]


def validate_execution(db, invoice, identity=None, token=None):
    row = _active(db, invoice.id)
    if identity is None:
        if row:
            raise HTTPException(409, '订单已有同步任务，请读取原任务', headers={'X-Ark-Order-Sync':row.id})
        return
    if (row is None or row.id != identity or row.status != 'running' or row.run_token != token
            or not row.lease_until
            or row.superseded or row.version != linked.edit_version(invoice) or row.command_binding != _binding(db, invoice)):
        raise HTTPException(409, '订单同步任务执行权或业务版本已变化，请读取原任务')
    if row.lease_until <= beijing_now():
        # A historical read may take longer than a lease. The caller holds fresh
        # authority and the invoice/owner locks. A displaced or previously armed
        # worker cannot acquire a new lease here.
        if row.attempt_key or _history(db, invoice.id) != row.send_history:
            raise HTTPException(409, '原同步发送租约已过期，请核对原发送记录')
        row.lease_until = beijing_now() + timedelta(minutes=10)


def bind_attempt(db, invoice, identity, token, attempt_key):
    if identity is None:
        return
    row = _active(db, invoice.id)
    if row is None or row.id != identity or row.status != 'running' or row.run_token != token:
        raise HTTPException(409, '原同步任务执行权已变化')
    if row.attempt_key and row.attempt_key != attempt_key:
        raise HTTPException(409, '原任务已有发送身份，禁止再次发送')
    row.attempt_key = attempt_key


def record_order_result(db, invoice, attempt_key):
    """Capture only an owned, resolved original FINISH in its commit transaction."""
    from app.invoice import order_push_facts as facts
    finished = facts.get(db, invoice.id, attempt_key, facts.FINISH)
    if finished is None or not finished.safe_diff_json.get('resolved'):
        return
    row = db.scalar(select(Task).where(Task.invoice_id == invoice.id, Task.attempt_key == attempt_key).with_for_update())
    if row is not None:
        row.outcome_binding = _binding(db, invoice)


def _original_result(db, row):
    from app.invoice import order_push_facts as facts
    if not row.attempt_key:
        return None
    finished = facts.get(db, row.invoice_id, row.attempt_key, facts.FINISH)
    if (finished and finished.safe_diff_json.get('resolved')
            and finished.safe_diff_json.get('observation_fingerprint') == facts.observation_fingerprint(db, row.invoice_id, row.attempt_key)):
        return finished.safe_diff_json.get('result')
    return None


def current(db, invoice_id, user):
    with sync_lock_step(db, invoice_id, "order_current"):
        invoice, actor = edit_authority.prepare_recovery(db, invoice_id, user, 'invoice:sync', allow_portal_delegate=True)
    row = _active(db, invoice.id)
    if row is None:
        row = db.scalar(select(Task).where(Task.invoice_id == invoice.id).order_by(*newest_order()).limit(1))
    blocked = set()
    if row and row.status in {'done','failed'} and (
            row.superseded or row.version != linked.edit_version(invoice)
            or row.command_binding != _binding(db, invoice, row, blocked=blocked) and not blocked):
        row = None
    result = _describe_for(row, actor['id'], order_only=edit_authority.portal_delegate_only(invoice, actor))
    if blocked and result['result']:
        result.update(message=RECEIPT_REVIEW, result=_receipt_review(row.result))
    db.commit()
    return result


def read_task(db, invoice_id, identity, user):
    """Read one original response after I/O, with today's authority and scope."""
    with sync_lock_step(db, invoice_id, "order_read"):
        invoice, actor = edit_authority.prepare_recovery(db, invoice_id, user, 'invoice:sync', allow_portal_delegate=True)
    row = db.scalar(select(Task).where(Task.id == identity, Task.invoice_id == invoice_id))
    result = _describe_for(row, actor['id'], order_only=edit_authority.portal_delegate_only(invoice, actor))
    db.commit()
    return result



def accept(db, invoice_id, user, *, with_created=False):
    from app.invoice import outbound_task_service
    def accepted(task, created=False):
        return (task, created) if with_created else task
    from app.invoice import order_sync_execution as orders
    try:
        with sync_lock_step(db, invoice_id, "order_accept"):
            invoice, actor = edit_authority.prepare_recovery(db, invoice_id, user, 'invoice:sync', allow_portal_delegate=True)
        linked.ensure_idle(invoice)
    except linked.LinkedSyncPending as error:
        db.rollback()
        raise HTTPException(409, str(error), headers={'X-Ark-Linked-Sync':'pending', 'X-Ark-Linked-Sync-Id':error.identity, 'Cache-Control':'private, no-store'}) from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(409, str(error), headers={'Cache-Control':'private, no-store'}) from None
    row = _active(db, invoice_id)
    if row and row.status == 'uncertain':
        # Another authorized employee may already have reconciled this send,
        # even if its original requester has since lost access.
        _reconcile_uncertain(db, row, invoice, allow_followup=int(actor['id']) == row.created_by)
        if row.active_invoice_id is None:
            db.flush()
            row = None
    if row and row.superseded and row.status == 'pending':
        _stop_changed(row)
        db.flush()
        row = None
    if row:
        result = _describe_for(row, actor['id'], order_only=edit_authority.portal_delegate_only(invoice, actor))
        db.commit()
        return accepted(result)
    if invoice.sync_status == 'sync_uncertain' or orders.facts.unresolved(db, invoice):
        raise HTTPException(409, '原发送结果待核对，请恢复原任务，不能重新排队')
    version = linked.edit_version(invoice)
    completed = db.scalar(select(Task).where(Task.invoice_id == invoice_id).order_by(*newest_order()).limit(1))
    command_binding = _binding(db, invoice)
    resume_outbound = False
    blocked = set()
    if (completed and completed.status == 'done' and not completed.superseded and completed.version == version
            and (completed.command_binding == command_binding
                 or completed.outcome_binding == completed.command_binding
                 and completed.command_binding == _binding(db, invoice, completed, blocked=blocked))):
        resume_outbound = (completed.outcome_binding == command_binding and (completed.result or {}).get('ok')
                           and outbound_task_service.needs_delegate_handoff(db, invoice, actor))
        if not resume_outbound:
            result = _describe_for(completed, actor['id'], order_only=edit_authority.portal_delegate_only(invoice, actor))
            db.commit()
            return accepted(result)
    if blocked:
        raise HTTPException(409, RECEIPT_REVIEW)
    row = Task(id=uuid4().hex, invoice_id=invoice_id, active_invoice_id=invoice_id,
               version=version, command_binding=command_binding, created_by=int(actor['id']), status='pending')
    if resume_outbound:
        # Reuse only the verified order outcome. Keep the original requester,
        # send identity and private result on the original task.
        row.outcome_binding = completed.outcome_binding
        row.result = {'ok': True, 'message': '订单已同步，正在核对出库单',
                      'xiaoman_order_id': invoice.xiaoman_order_id, 'issues': []}
    db.add(row)
    db.commit()
    return accepted(describe(row), True)


def _history(db, invoice_id):
    from app.invoice.linked_execution import _send_history
    attempts, claims = _send_history(db, invoice_id)
    return [list(attempts), list(claims)]


def _finish(row, status, result):
    row.status, row.result = status, result
    row.run_token, row.lease_until = None, None
    if status in {'done', 'failed'}:
        row.active_invoice_id = None


def _receipt_review(result):
    return {**result, 'message': RECEIPT_REVIEW,
            'outbound_sync': {'status': 'manual', 'category': 'receipt_review', 'message': RECEIPT_REVIEW}}


def _stop_changed(row, *, receipt_review=False):
    if (row.result or {}).get('ok'):
        result = (_receipt_review(row.result) if receipt_review else
                  {**row.result, 'message': '原订单已同步，后续内容已修改，请重新同步当前订单'})
        _finish(row, 'done', result)
        row.command_binding = row.outcome_binding or ''
    else:
        _finish(row, 'failed', {'ok':False, 'message':'订单内容或状态已变化，原同步任务已停止，请核对后重新同步'})


def _finish_original(db, row, result, *, allow_followup=True):
    from app.invoice.models import Invoice
    _finish(row, 'uncertain' if result.get('category') in linked.ORIGINAL_ORDER_REVIEW else 'failed', result)
    if row.outcome_binding:
        row.command_binding = row.outcome_binding
    if result.get('ok'):
        row.status = 'done'
        # Only the original FINISH transaction can supply a reusable binding.
        row.command_binding = row.outcome_binding or ''
        invoice = db.get(Invoice, row.invoice_id)
        blocked = set()
        if (allow_followup and not row.superseded and row.outcome_binding
                and row.outcome_binding == _binding(db, invoice, row, blocked=blocked)):
            row.status, row.active_invoice_id = 'pending', row.invoice_id
            row.result = {**result, 'message':'订单已同步，系统将继续核对后续单据', 'outbound_sync':{'status':'pending','category':'inventory_busy'}}
        elif blocked:
            row.result = _receipt_review(result)


def _reconcile_uncertain(db, row, invoice, *, allow_followup):
    from app.commerce_transition.models import SendingClaim
    from app.invoice import order_push_facts as facts
    if original_order_review(row):
        return
    original = _original_result(db, row)
    if original is not None:
        _finish_original(db, row, original, allow_followup=allow_followup)
    elif (invoice.sync_status != 'sync_uncertain' and not facts.unresolved(db, invoice)
          and db.scalar(select(SendingClaim.id).where(SendingClaim.active_invoice_key == invoice.id)) is None):
        _finish(row, 'failed', {'ok': False, 'message': '原发送已完成核对，请核对订单后重新同步'})


def resolve_original_order_review(db, invoice_id, identity, user, reason):
    with sync_lock_step(db, invoice_id, "order_resolve"):
        invoice, actor = edit_authority.prepare_recovery(db, invoice_id, user, 'invoice:admin')
    row = _active(db, invoice.id)
    if row is None or row.id != identity or row.status != 'uncertain' or not original_order_review(row):
        raise HTTPException(409, '该订单没有此待核对任务，请刷新订单')
    if len(reason) < 10:
        raise HTTPException(409, '请至少填写10字人工核对依据')
    resolution = {'message': reason, 'operator_id': int(actor['id']), 'resolved_at': beijing_now().isoformat()}
    _finish(row, 'failed', {**row.result, 'resolution': resolution,
                            'message': '已人工核对并结束，方舟未更新小满原单'})
    db.commit()
    return _describe_for(row, actor['id'])


def execute(db, identity, *, propagate_errors=False):
    from app.invoice import order_sync_execution as orders
    from app.invoice.models import Invoice
    db.rollback(); db.expire_all()
    hint = db.get(Task, identity)
    if hint is None:
        return None
    invoice_id, actor_id = hint.invoice_id, hint.created_by
    token = None
    expired_token = hint.run_token if hint.status == 'running' and (not hint.lease_until or hint.lease_until <= beijing_now()) else None
    db.rollback(); db.expire_all()
    try:
        with sync_lock_step(db, invoice_id, "order_execute"):
            invoice, actor = edit_authority.prepare_recovery(db, invoice_id, {'sub': str(actor_id)}, 'invoice:sync', allow_portal_delegate=True)
        row = _active(db, invoice_id)
        if row is None or row.id != identity:
            db.rollback()
            return None
        if row.status == 'uncertain':
            _reconcile_uncertain(db, row, invoice, allow_followup=True)
            row.updated_at = beijing_now()
            db.commit(); return describe(row)
        if row.status == 'running':
            if row.lease_until and row.lease_until > beijing_now():
                result = describe(row); db.commit(); return result
            original = _original_result(db, row)
            if original is not None:
                _finish_original(db, row, original)
                db.commit(); return describe(row)
            # A crashed executor may have committed POST identity or original facts.
            if _history(db, invoice_id) != row.send_history or invoice.sync_status == 'sync_uncertain' or orders.facts.unresolved(db, invoice):
                _finish(row, 'uncertain', {'ok': False, 'message': '原发送结果待核对，不会自动重复发送，请恢复原任务'})
            else:
                row.status, row.run_token, row.lease_until = 'pending', None, None
            db.commit()
            return describe(row)
        if row.status != 'pending':
            result = describe(row); db.commit(); return result
        waiting, blocked = set(), set()
        completed = row if (row.result or {}).get('ok') else None
        if (row.superseded or linked.edit_version(invoice) != row.version
                or _binding(db, invoice, completed, waiting=waiting, blocked=blocked) != row.command_binding
                or invoice.status in {'cancel_pending', 'cancelled', 'deleted'} or invoice.linked_sync_id):
            _stop_changed(row, receipt_review=bool(blocked))
            db.commit(); return describe(row)
        if waiting:
            row.updated_at = beijing_now()
            result = describe(row)
            db.commit()
            return result
        # Claim under the same invoice and task locks as the version check.
        row.status, row.run_token = 'running', uuid4().hex
        row.lease_until = beijing_now() + timedelta(minutes=10)
        row.send_history = _history(db, invoice_id)
        token = row.run_token
        previous = dict(row.result or {})
        handoff = (identity, token) if previous.get('ok') and not row.attempt_key else None
        db.commit()
        try:
            if previous.get('ok'):
                from app.invoice import outbound_followup_service
                from types import SimpleNamespace
                db.rollback(); db.expire_all()
                with sync_lock_step(db, invoice_id, "order_finish"):
                    invoice, actor = edit_authority.prepare_recovery(db, invoice_id, {'sub':str(actor_id)}, 'invoice:sync', allow_portal_delegate=True)
                delegate = edit_authority.portal_delegate_only(invoice, actor)
                db.commit()
                if delegate:
                    followup = {'status':'manual','message':'代办订单由原权限人员核对后续单据'}
                else:
                    followup = outbound_followup_service.safely_run(
                        db, SimpleNamespace(id=invoice_id), actor, force_authority=True,
                        handoff=handoff, continuation=(identity, token) if not handoff else None)
                result = {**previous, 'message': '已同步到小满', 'outbound_sync':followup}
            else:
                result = orders.run(db, invoice_id, {'sub': str(actor_id)}, queue_id=identity, queue_token=token, follow_outbound=True)
            db.rollback(); db.expire_all()
            row = db.scalar(select(Task).where(Task.id == identity).with_for_update())
            if row.status == 'running' and row.run_token == token:
                invoice = db.get(Invoice, invoice_id)
                uncertain = (result.get('category') in linked.ORIGINAL_ORDER_REVIEW
                             or invoice.sync_status == 'sync_uncertain' or orders.facts.unresolved(db, invoice))
                _finish(row, 'done' if result.get('ok') else 'uncertain' if uncertain else 'failed', result)
                if row.status == 'failed' and row.outcome_binding:
                    row.command_binding = row.outcome_binding
                if result.get('ok'):
                    row.command_binding = row.outcome_binding or ''
                    blocked = set()
                    if (result.get('outbound_sync', {}).get('category') in {'inventory_busy', 'automatic_receipt'}
                            and not row.superseded and row.outcome_binding and row.outcome_binding == _binding(db, invoice, row, blocked=blocked)):
                        row.status, row.active_invoice_id = 'pending', invoice_id
                        row.result = {**result, 'message':'订单已同步，出库正在处理中，系统将自动继续核对'}
                    elif blocked:
                        row.result = _receipt_review(result)
                db.commit()
            return describe(row)
        finally:
            db.rollback(); db.expire_all()
    except Exception as error:
        db.rollback(); db.expire_all()
        row = db.scalar(select(Task).where(Task.id == identity).with_for_update())
        if row and row.status == 'uncertain' and isinstance(error, HTTPException) and error.status_code in {401, 403, 404}:
            # Keep the original send blocked, while allowing newer work to take a slot.
            row.updated_at = beijing_now()
            db.commit()
            if propagate_errors:
                raise
            return None
        owns_expired = (row and row.status == 'running' and expired_token is not None
                        and row.run_token == expired_token and (not row.lease_until or row.lease_until <= beijing_now()))
        if row and (row.status == 'running' and token is not None and row.run_token == token
                    or owns_expired or row.status == 'pending' and token is None):
            original = _original_result(db, row)
            if original is not None:
                _finish_original(db, row, original, allow_followup=not isinstance(error, HTTPException) or error.status_code not in {401,403,404})
                db.commit()
                if propagate_errors and isinstance(error, HTTPException):
                    raise
                return describe(row)
            if isinstance(error, InventoryBusy) and row.status == 'running' and _history(db, invoice_id) == row.send_history and not row.attempt_key:
                row.status, row.run_token, row.lease_until = 'pending', None, None
                db.commit(); return describe(row)
            if not row.attempt_key and row.outcome_binding and (row.result or {}).get('ok'):
                # Losing follow-up authority cannot turn a completed order into
                # a failed send or authorize a new order POST on the next click.
                _finish(row, 'done', {**row.result, 'message': '已同步到小满', 'outbound_sync': {
                    'status': 'manual', 'message': '出库核对未完成，请由有权限的人员重新同步'}})
                db.commit()
                if propagate_errors and isinstance(error, HTTPException):
                    raise
                return describe(row)
            invoice = db.get(Invoice, invoice_id)
            uncertain = (bool(row.attempt_key) or row.status == 'running' and _history(db, invoice_id) != row.send_history
                         or invoice is not None and (invoice.sync_status == 'sync_uncertain' or orders.facts.unresolved(db, invoice)))
            # claim() commits the attempt, owner and send history before any POST.
            # Only a rolled-back lock timeout with no such evidence can wait again.
            if (isinstance(error, TransactionBusy) and not uncertain and invoice is not None
                    and not row.attempt_key and not row.outcome_binding and not row.superseded
                    and row.active_invoice_id == invoice_id and not invoice.sync_attempt
                    and not row.result and (row.status == 'pending' or owns_expired
                                            or token is not None and row.run_token == token)):
                row.status, row.run_token, row.lease_until = 'pending', None, None
                row.updated_at = beijing_now()
                db.commit()
                return describe(row)
            if not uncertain and not isinstance(error, HTTPException):
                logger.warning('Order sync preparation failed invoice=%s task=%s kind=%s', invoice_id, identity, type(error).__name__)
                print(f'[invoice-push] preparation failed invoice={invoice_id} task={identity} kind={type(error).__name__}', flush=True)
            _finish(row, 'uncertain' if uncertain else 'failed', {'ok': False, 'message':
                    '原发送结果待核对，不会自动重复发送，请恢复原任务' if uncertain else
                    str(error.detail)[:500] if isinstance(error, HTTPException) else '同步准备未完成，请核对后重试'})
            db.commit()
            if propagate_errors and isinstance(error, HTTPException):
                raise
            return describe(row)
        raise


def run_once(factory, limit=10):
    """A short scheduler tick; active tasks keep their four slots across ticks."""
    global _pool
    with _pool_lock:
        for identity, future in tuple(_inflight.items()):
            if future.done():
                # Retrieve failures so the slot cannot leak after an exception.
                try:
                    future.result()
                except Exception as error:
                    logger.warning('Order sync worker stopped task=%s kind=%s; durable facts retained', identity, type(error).__name__)
                del _inflight[identity]
        if _stopping:
            return {'submitted': 0, 'running': len(_inflight)}
        capacity = 4 - len(_inflight)
        if capacity <= 0:
            return {'submitted': 0, 'running': len(_inflight)}
        with factory() as db:
            candidates = []
            category = Task.result['category'].as_string()
            reconcilable = (Task.status == 'uncertain') & or_(category.is_(None), category.not_in(linked.ORIGINAL_ORDER_REVIEW))
            for condition in (Task.status == 'pending', (Task.status == 'running') & (Task.lease_until <= beijing_now()), reconcilable):
                query = select(Task.id, Task.updated_at, Task.created_at).where(condition)
                if _inflight:
                    query = query.where(Task.id.not_in(tuple(_inflight)))
                candidates.extend(db.execute(query.order_by(Task.updated_at, Task.created_at, Task.id).limit(limit)).all())
            identities = [row.id for row in sorted(candidates, key=lambda row:(row.updated_at, row.created_at, row.id))]
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='order-sync')
        def process(identity):
            with factory() as db:
                execute(db, identity)
        selected = identities[:capacity]
        for identity in selected:
            _inflight[identity] = _pool.submit(process, identity)
        return {'submitted': len(selected), 'running': len(_inflight)}


def shutdown_workers():
    global _pool, _stopping
    with _pool_lock:
        _stopping = True
        pool, _pool = _pool, None
    if pool is not None:
        pool.shutdown(wait=True, cancel_futures=True)
    with _pool_lock:
        _inflight.clear()


def start_workers():
    global _stopping
    with _pool_lock:
        _stopping = False
