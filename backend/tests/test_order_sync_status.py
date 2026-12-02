from datetime import timedelta

import pytest
from fastapi import HTTPException

from app.core.time import beijing_now
from app.invoice import order_sync_queue, order_sync_status as status, service
from app.invoice.linked_sync_service import edit_version
from app.invoice.models import OrdinaryOrderSyncTask as Task
from app.invoice.order_sync_versions import bindings
from app.invoice.schemas import InvoiceCreate, InvoiceUpdate
from tests.test_invoice_item_groups import hair, payload, product_boundaries


def make_order_and_task(db):
    invoice = service.create_invoice(db, InvoiceCreate(**payload(None, [hair()])), user_id=1)
    db.commit()
    task = Task(id='original', invoice_id=invoice.id, active_invoice_id=invoice.id, created_by=1,
                status='pending', version=edit_version(invoice), command_binding=bindings(db, [invoice])[invoice.id])
    db.add(task)
    db.commit()
    return invoice, task


def test_edit_back_to_same_data_cannot_restore_old_instruction(db, product_boundaries):
    invoice, task = make_order_and_task(db)
    original_remark = invoice.remark
    for remark in ('Changed after submission', original_remark):
        update = InvoiceUpdate(**payload(None, [hair(identity=invoice.items[0].id)]), remark=remark)
        service.update_invoice(db, invoice, update, user_id=1)
        db.commit()
    assert task.superseded is True


def test_visible_task_preserves_actionable_reason_only_for_original_operator(db, product_boundaries):
    invoice, task = make_order_and_task(db)
    task.status = 'failed'
    task.active_invoice_id = None
    task.result = {'ok': False, 'message': '当前库存不足', 'receipt': {'attachment_ids': ['private-proof']}}
    db.commit()
    owner = {'id': 1, 'permissions': ['invoice:sync']}
    other = {'id': 2, 'permissions': ['invoice:sync', 'invoice:read_all']}
    original = status.for_invoices(db, [invoice], owner)[invoice.id]
    assert original['message'] == '当前库存不足' and 'receipt' not in original['result']
    shared = status.for_invoices(db, [invoice], other)[invoice.id]
    assert shared['status'] == 'failed' and 'result' not in shared and 'message' not in shared
    assert status.for_invoices(db, [invoice], {'id': 1, 'permissions': ['invoice:read']}) == {}


def test_slow_unsent_preparation_can_continue_only_for_unchanged_original_owner(db, product_boundaries, monkeypatch):
    invoice, task = make_order_and_task(db)
    past = beijing_now() - timedelta(minutes=1)
    task.status, task.run_token, task.lease_until = 'running', 'original-worker', past
    task.send_history = [[], []]
    db.commit()
    monkeypatch.setattr(order_sync_queue, '_history', lambda *args: [[], []])
    with pytest.raises(HTTPException):
        order_sync_queue.validate_execution(db, invoice, task.id, 'old-worker')
    order_sync_queue.validate_execution(db, invoice, task.id, 'original-worker')
    assert task.lease_until > beijing_now()
    task.lease_until, task.attempt_key = past, 'immutable-send'
    db.flush()
    with pytest.raises(HTTPException):
        order_sync_queue.validate_execution(db, invoice, task.id, 'original-worker')


def test_changed_payment_proof_blocks_original_queued_instruction(db, product_boundaries):
    from app.receipt.models import ReceiptAttachment
    invoice, task = make_order_and_task(db)
    proof = ReceiptAttachment(id='proof', invoice_id=invoice.id, created_by=1, filename='proof.png',
                              content_type='image/png', storage_key='fixture', size=32, sha256='a' * 64)
    db.add(proof)
    db.commit()
    task.command_binding = bindings(db, [invoice])[invoice.id]
    db.commit()
    proof.sha256 = 'b' * 64
    db.commit()
    assert bindings(db, [invoice])[invoice.id] != task.command_binding
