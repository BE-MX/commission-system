"""Compact ordinary sync status for invoices already visible to the reader."""
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.invoice.models import Invoice, OrdinaryOrderSyncTask as Task
from app.invoice.order_sync_versions import bindings


def invalidate_changed_instruction(db, invoice):
    """Keep a later edit back to the same values from reviving the old instruction."""
    task = db.scalar(select(Task).where(Task.invoice_id == invoice.id)
                     .order_by(*Task.newest_order()).limit(1).with_for_update())
    if task is None or task.superseded:
        return
    # Use persisted precision, as in both queue acceptance and external confirmation.
    db.refresh(invoice)
    expected = task.outcome_binding or task.command_binding
    if (task.status == 'done' and invoice.sync_status != 'synced'
            or bindings(db, [invoice])[invoice.id] != expected):
        task.superseded = True


def for_invoices(db, invoices, user):
    if not user or not invoices or db is None:
        return {}
    admin = 'super_admin' in user.get('roles', ())
    if not admin and 'invoice:sync' not in user.get('permissions', ()):
        return {}
    from app.invoice.service import delegate_flags
    from app.invoice.order_sync_queue import original_order_review, _receipt_review
    actor_id = int(user.get('id') or user.get('sub') or 0)
    scoped = not admin and 'invoice:read_all' not in user.get('permissions', ())
    by_id = {inv.id: inv for inv in invoices if inv.transaction_mode == 'legacy'
             and not (scoped and delegate_flags(inv, actor_id, user)['delegate_read_only'])}
    if not by_id:
        return {}
    ranked = select(Task.id, func.row_number().over(partition_by=Task.invoice_id,
                    order_by=Task.newest_order()).label('position')).where(Task.invoice_id.in_(by_id)).subquery()
    tasks = db.scalars(select(Task).join(ranked, ranked.c.id == Task.id).where(ranked.c.position == 1)).all()
    tasks = [task for task in tasks if task.active_invoice_id is not None or not task.superseded]
    finished_ids = [task.invoice_id for task in tasks if task.active_invoice_id is None]
    versions, blocked = {}, set()
    if finished_ids:
        finished = db.scalars(select(Invoice).options(selectinload(Invoice.items)).where(Invoice.id.in_(finished_ids))).all()
        versions = bindings(db, finished, blocked=blocked, completed={task.invoice_id: task for task in tasks})
    result = {}
    for task in tasks:
        if task.active_invoice_id is None and task.invoice_id not in blocked and versions.get(task.invoice_id) != task.command_binding:
            continue
        result[task.invoice_id] = {
            'id': task.id, 'invoice_id': task.invoice_id, 'status': task.status,
            'version': task.version, 'created_at': task.created_at, 'updated_at': task.updated_at,
        }
        invoice = by_id[task.invoice_id]
        if original_order_review(task):
            result[task.invoice_id].update(category=task.result['category'], message=task.result['message'])
        if task.created_by == actor_id and not (scoped and delegate_flags(invoice, actor_id, user)['delegate_portal_followup']):
            saved = _receipt_review(task.result) if task.invoice_id in blocked else task.result or {}
            outbound = saved.get('outbound_sync') or {}
            result[task.invoice_id].update(message=saved.get('message'), result={
                'ok': saved.get('ok'), 'receipt_generation_status': saved.get('receipt_generation_status'),
                'outbound_sync': {key: outbound[key] for key in ('status', 'message', 'category') if key in outbound},
            })
    return result
