"""Bind an employee's queued instruction to its order, payment and material allocation."""
import hashlib
import json
from collections import defaultdict

from sqlalchemy import or_, select

from app.invoice.linked_sync_service import edit_version
from app.receipt.models import Receipt, ReceiptAttachment, ReceiptIntent
from app.semifinished.models import InvoiceAllocation


def bindings(db, invoices):
    dependencies = {invoice.id: [] for invoice in invoices}
    proof_users = defaultdict(set)
    for model in (Receipt, ReceiptIntent, InvoiceAllocation):
        grouped = {identity: [] for identity in dependencies}
        columns = [column.name for column in model.__table__.columns if column.name not in {'created_at', 'updated_at'}]
        for row in db.scalars(select(model).where(model.invoice_id.in_(grouped)).order_by(model.id)):
            grouped[row.invoice_id].append([getattr(row, column) for column in columns])
            if model is ReceiptIntent:
                for proof_id in row.attachment_ids or ():
                    proof_users[proof_id].add(row.invoice_id)
        for identity, items in grouped.items():
            dependencies[identity].append(items)
    proofs = defaultdict(list)
    query = select(ReceiptAttachment).where(or_(ReceiptAttachment.invoice_id.in_(dependencies),
        ReceiptAttachment.id.in_(proof_users))).order_by(ReceiptAttachment.id)
    for proof in db.scalars(query):
        order_ids = set(proof_users[proof.id])
        if proof.invoice_id in dependencies:
            order_ids.add(proof.invoice_id)
        for identity in order_ids:
            proofs[identity].append([proof.id, proof.sha256, proof.storage_key, proof.size,
                                     proof.content_type, proof.created_by, proof.invoice_id, proof.receipt_id])
    result = {}
    for invoice in invoices:
        values = [edit_version(invoice), invoice.updated_at, dependencies[invoice.id], proofs[invoice.id]]
        result[invoice.id] = hashlib.sha256(json.dumps(values, default=str, sort_keys=True).encode()).hexdigest()
    return result
