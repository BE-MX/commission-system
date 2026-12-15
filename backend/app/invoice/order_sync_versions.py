"""Bind an employee's queued instruction to its order, payment and material allocation."""
import hashlib
import json
import re
from collections import defaultdict

from sqlalchemy import or_, select

from app.invoice.linked_sync_service import edit_version
from app.commerce_transition.models import ClaimEvidence, SendingClaim
from app.receipt.fees import proportional
from app.receipt.models import Receipt, ReceiptAttachment, ReceiptIntent, ReceiptLog, ReceiptAttempt
from app.semifinished.models import InvoiceAllocation


def _digest(values):
    return hashlib.sha256(json.dumps(values, default=str, sort_keys=True).encode()).hexdigest()


def _same_payload(attempt, claim):
    if not re.fullmatch('[0-9a-f]{64}', claim.payload_hash or ''):
        return False
    refs = claim.responsibilities
    if not isinstance(refs, dict):
        return False
    command = refs.get('command_input') or {}
    if not isinstance(command, dict):
        return False
    original = command.get('original_payload')
    if original is None:
        return claim.payload_hash == attempt.payload_hash
    # Older receipt attempts escaped Unicode. Only the actual captured payload
    # can prove that a different historical digest describes the same request.
    from app.commerce_transition.service import digest
    if not isinstance(original, dict) or digest(original) != claim.payload_hash:
        return False
    legacy = hashlib.sha256(json.dumps(original, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return attempt.payload_hash in (claim.payload_hash, legacy)


def _accepted_attempt(row, attempts, claims, evidence):
    if len(attempts) != 1 or len(claims) not in (1, 2):
        return False
    attempt, success = attempts[0], claims[-1]
    if (attempt.token != row.attempt_token or not attempt.handled_at or not attempt.remote_no
            or attempt.remote_id != row.xiaoman_receipt_id or attempt.remote_no != row.xiaoman_receipt_no
            or success.status != 'succeeded' or success.external_id != attempt.remote_id):
        return False
    for number, claim in enumerate(claims, 1):
        refs = claim.responsibilities or {}
        if (claim.request_key != f'legacy:receipt:{row.id}:{attempt.token}:{number}'
                or claim.route != 'legacy' or not claim.terminal_at or claim.active_invoice_key is not None
                or claim.epoch != success.epoch or claim.payload_hash != success.payload_hash
                or not _same_payload(attempt, claim)
                or refs.get('receipt_id') != row.id or refs.get('attempt_token') != attempt.token
                or refs.get('order_id') != row.xiaoman_order_id or refs.get('amount') != str(row.amount)
                or refs.get('bank_charge') != str(row.bank_charge) or refs.get('currency') != row.currency):
            return False
    accepted = evidence[success.id]
    if (len(accepted) != 1 or accepted[0].outcome != 'succeeded'
            or accepted[0].external_id != attempt.remote_id):
        return False
    fact = accepted[0].evidence
    if (not isinstance(fact, dict) or set(fact) != {'request_key', 'path', 'response_hash'}
            or fact['request_key'] != success.request_key or fact['path'] != '/v1/invoices/receipt/push'
            or not isinstance(fact['response_hash'], str) or not re.fullmatch('[0-9a-f]{64}', fact['response_hash'])):
        return False
    if len(claims) == 2:
        first = claims[0]
        events = evidence[first.id]
        identity = ('actor_id', 'purpose', 'batch_id', 'receivable_id', 'bank_identity_status')
        if (not success.responsibilities.get('actor_id') or success.responsibilities.get('purpose') != row.purpose
                or any(first.responsibilities.get(k) != success.responsibilities.get(k) for k in identity)):
            return False
        if (first.status != 'failed' or first.external_id is not None or len(events) != 1
                or events[0].outcome != 'failed' or events[0].external_id is not None
                or events[0].evidence != {'request_key': first.request_key, 'path': '/v1/invoices/receipt/push',
                                          'auth_rejected': True, 'definitive_original_request_result': True}):
            return False
    return True


def _ready_snapshot(invoice, task, receipts, intents, proofs):
    """Reverse only the proven automatic first payment, never a manual payment or an edit."""
    result = task.result or {}
    if (not task.outcome_binding or task.superseded or not task.attempt_key
            or not result.get('ok') or result.get('receipt_generation_status') != 'ready'
            or invoice.order_type != 'stock' or invoice.sync_status != 'synced'
            or not invoice.xiaoman_order_id or result.get('xiaoman_order_id') != invoice.xiaoman_order_id
            or len(receipts) != 1 or len(intents) != 1):
        return
    row, intent = receipts[0], intents[0]
    key = f'auto_invoice_{invoice.id}'
    if (intent.status != 'converted' or not intent.eligible or intent.receipt_id != row.id
            or row.source != 'auto' or row.auto_key != f'invoice:{invoice.id}:initial'
            or row.request_key != key or row.request_hash != key or row.status != 'active'
            or row.batch_id or row.receivable_id or row.reversed_amount or row.reversed_bank_charge
            or row.xiaoman_order_id != invoice.xiaoman_order_id or row.purpose != 'ordinary'
            or row.currency != invoice.currency or row.customer_id != invoice.customer_id
            or row.remark != (intent.remark or '') or intent.last_error
            or any(getattr(row, name) != getattr(intent, name) for name in
                   ('amount', 'currency', 'customer_id', 'payment_type', 'collection_date', 'attachment_ids', 'created_by'))):
        return
    try:
        if row.bank_charge != proportional(invoice.total_amount, invoice.surcharge_amount or 0, row.amount):
            return
    except ValueError:
        return
    ids = set(intent.attachment_ids or [])
    if ids != {p[0] for p in proofs if p[-1] == row.id}:
        return
    before = [dict(status='ready', receipt_id=None).get(name, getattr(intent, name))
              for name in _columns(ReceiptIntent)]
    return [before], [p[:-1] + [None] if p[0] in ids else p for p in proofs]


def _payment_state(row, intent, events, attempts, claims, evidence):
    if not events or events[0] != ('created', intent.created_by):
        return
    if row.sync_status == 'pending':
        if (row.version != 1 or row.attempts or row.attempt_token or row.send_phase
                or row.last_error or row.xiaoman_receipt_id or len(events) != 1):
            return
    elif row.sync_status == 'syncing':
        if (row.version != 2 or row.attempts != 1 or not row.attempt_token or row.xiaoman_receipt_id or row.last_error
                or row.send_phase not in {'preparing', 'sending'} or len(events) != 1):
            return
    elif row.sync_status == 'synced':
        if (row.attempts != 1 or not row.xiaoman_receipt_id or row.send_phase not in {'accepted', 'verified'}
                or events[1:2] != [('synced', None)] or any(event != ('reconciled', None) for event in events[2:])
                or row.version < len(events) + 1):
            return
        if not _accepted_attempt(row, attempts, claims, evidence):
            return
        if row.send_phase == 'accepted':
            if (len(events) != 2 or row.version != 3 + row.recovery_attempts or row.collect_status is not None
                    or row.recovery_kind != 'verify'):
                return
            return 'waiting'
        if row.collect_status not in (0, 1) or events[-1] != ('reconciled', None):
            return
        if row.last_error or row.recovery_attempts:
            if (row.collect_status == 0 and row.last_error and row.recovery_attempts > 0
                    and row.recovery_kind == 'verify' and row.next_attempt_at
                    and row.version >= len(events) + 1 + row.recovery_attempts):
                return 'waiting'
            return
    else:
        return
    return 'waiting' if row.sync_status == 'syncing' else 'ready'


def _columns(model):
    return [column.name for column in model.__table__.columns if column.name not in {'created_at', 'updated_at'}]


def bindings(db, invoices, *, completed=None, waiting=None, blocked=None):
    # The default (including every pre-send check) always hashes the full current state.
    records = defaultdict(lambda: defaultdict(list))
    dependencies = {invoice.id: [] for invoice in invoices}
    proof_users = defaultdict(set)
    for model in (Receipt, ReceiptIntent, InvoiceAllocation):
        grouped = {identity: [] for identity in dependencies}
        columns = _columns(model)
        for row in db.scalars(select(model).where(model.invoice_id.in_(grouped)).order_by(model.id)):
            if completed and row.invoice_id in completed and model is not InvoiceAllocation:
                records[row.invoice_id][model].append(row)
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
    logs = defaultdict(list)
    auto_ids = [r.id for group in records.values() for r in group[Receipt] if r.source == 'auto']
    if auto_ids:
        for identity, action, actor in db.execute(select(ReceiptLog.receipt_id, ReceiptLog.action, ReceiptLog.created_by)
                                                  .where(ReceiptLog.receipt_id.in_(auto_ids)).order_by(ReceiptLog.id)):
            logs[identity].append((action, actor))
    attempts, claims = defaultdict(list), defaultdict(list)
    sent = {r.id: r.invoice_id for group in records.values() for r in group[Receipt]
            if r.source == 'auto' and r.sync_status == 'synced'}
    evidence = defaultdict(list)
    if sent:
        for attempt in db.scalars(select(ReceiptAttempt).where(ReceiptAttempt.receipt_id.in_(sent))):
            attempts[attempt.receipt_id].append(attempt)
        for claim in db.scalars(select(SendingClaim).where(SendingClaim.invoice_id.in_(set(sent.values())),
                                                           SendingClaim.operation == 'receipt_push').order_by(SendingClaim.id)):
            claims[claim.invoice_id].append(claim)
        claim_ids = [claim.id for group in claims.values() for claim in group]
        if claim_ids:
            for fact in db.scalars(select(ClaimEvidence).where(ClaimEvidence.claim_id.in_(claim_ids))):
                evidence[fact.claim_id].append(fact)
    result = {}
    for invoice in invoices:
        values = [edit_version(invoice), invoice.updated_at, dependencies[invoice.id], proofs[invoice.id]]
        result[invoice.id] = _digest(values)
        task = (completed or {}).get(invoice.id)
        if task and task.outcome_binding and task.outcome_binding != result[invoice.id]:
            rows = records[invoice.id]
            snapshot = _ready_snapshot(invoice, task, rows[Receipt], rows[ReceiptIntent], proofs[invoice.id])
            if snapshot:
                intents, original_proofs = snapshot
                prior = _digest([*values[:2], [[], intents, dependencies[invoice.id][2]], original_proofs])
                if prior == task.outcome_binding:
                    receipt = rows[Receipt][0]
                    state = _payment_state(receipt, rows[ReceiptIntent][0], logs[receipt.id],
                                           attempts[receipt.id], claims[invoice.id], evidence)
                    if state:
                        result[invoice.id] = prior
                        if waiting is not None and state == 'waiting':
                            waiting.add(invoice.id)
                    elif blocked is not None:
                        blocked.add(invoice.id)
    return result
