"""Durable, at-most-one concurrent sender. Unknown outcomes are never retried."""
import logging
import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from app.commerce_transition.service import TransitionError, digest as send_digest
from app.core.time import beijing_now
from app.portal.authority import sync_lock_step
from app.core.queue_scan import take
from app.invoice import okki_client, legacy_sending
from app.invoice.models import Invoice
from app.invoice.settlement_guard import ensure_receipt_sendable
from app.invoice.settlement_models import Receivable
from app.receipt import attachments, balance, fees, generation_service, remote, service, recovery
from app.receipt.models import Receipt, ReceiptIntent, ReceiptAttempt
from app.portal.errors import PortalError

logger = logging.getLogger(__name__)


def release_targets(db):
    """Turn a presale component into a sendable row only after exact target binding."""
    ids = take(db.query(Receipt.id).filter(
        Receipt.status == "active", Receipt.sync_status == "waiting_target",
        Receipt.batch_id.isnot(None)), Receipt.id, "receipt_waiting_target", 20)
    db.commit()
    for identity in ids:
        row = db.get(Receipt, identity)
        if not row:
            continue
        db.query(Invoice.id).filter(Invoice.id == row.invoice_id).with_for_update().one()
        db.refresh(row, with_for_update=True)
        try:
            ensure_receipt_sendable(db, row)
        except ValueError:
            db.rollback()
            continue
        target = db.get(Receivable, row.receivable_id) if row.receivable_id else None
        if (row.sync_status == "waiting_target" and row.status == "active"
                and target and target.invoice_id == row.invoice_id
                and target.remote_status == "bound" and target.remote_order_id):
            row.xiaoman_order_id = target.remote_order_id
            row.sync_status = "pending"
            row.last_error = None
            row.version += 1
            service.log(db, row, "target_bound", "小满应收目标已核验，待发送回款")
        db.commit()


def generate_ready(db):
    ids = take(db.query(ReceiptIntent.invoice_id).filter(ReceiptIntent.status == "ready"),
               ReceiptIntent.invoice_id, "receipt_intent_ready", 20)
    queued = generation_service.queued_intents(db, ids) if ids else {}
    db.rollback()  # Discard the queue scan snapshot before live authorization.
    for invoice_id in ids:
        attempt = generation_service.ScheduledAttempt(queued=queued.get(invoice_id))
        try:
            generation_service.generate_scheduled(db, invoice_id, attempt)
        except Exception as exc:
            db.rollback()
            _generation_failure(invoice_id, attempt.step, exc)
            reason = _failure_reason(exc, attempt)
            try:
                generation_service.record_failure(db, invoice_id, attempt, reason)
            except Exception as conflict:
                db.rollback()
                _generation_failure(invoice_id, "failure", conflict)


# Pin the validator implementations, not replaceable provider call sites.
_BUSINESS_VALIDATORS = (
    balance.ensure_available, fees.calculate, fees.proportional, fees.read_evidence,
    service.ensure_order_ready, attachments._checked_rows, attachments.verify_storage,
    generation_service._convert, remote.money, remote.net_amount,
)


def _failure_reason(error, attempt):
    generic = "自动回款生成暂未完成，请核查凭证与订单状态"
    if attempt.original is None:
        return generic
    if type(error) is ValueError and len(error.args) == 1 and type(error.args[0]) is str:
        # Only literal messages raised directly by local business validators are public.
        # A provider, codec or driver can raise the same type inside a trusted caller.
        trace = error.__traceback__
        while trace and trace.tb_next:
            trace = trace.tb_next
        if trace:
            origin = trace.tb_frame.f_code
            if (any(origin is check.__code__ for check in _BUSINESS_VALIDATORS)
                    and error.args[0] in origin.co_consts):
                return error.args[0]
    return {
        "proofs": "自动回款凭证核验失败，请核查凭证文件",
        "fees": "自动回款手续费核验失败，请核查小满已有回款",
        "convert": "自动回款生成失败，请核查订单余额、手续费和凭证关联",
    }.get(attempt.step, generic)


def _generation_failure(invoice_id, step, error):
    if isinstance(error, (HTTPException, PortalError)):
        status = error.status_code if isinstance(error, HTTPException) else error.status
        category = "busy" if status == 503 else "denied" if status in (401, 403) else "conflict"
    elif isinstance(error, OperationalError) and error.orig.args[:1] == (3572,):
        category, status = "busy", 503  # MySQL ER_LOCK_NOWAIT
    elif isinstance(error, TransitionError):
        category, status = "route", 409
    elif isinstance(error, okki_client.OkkiApiError):
        category, status = "provider", 502
    elif isinstance(error, ValueError):
        category, status = "validation", 422
    else:
        category, status = "internal", 500
    message = (f"[receipt] generation failed invoice={int(invoice_id)} step={step} "
               f"category={category} status={int(status)}")
    logger.warning(message)
    print(message, flush=True)


def recover_expired(db):
    recovery.recover_expired(db)


def _current_sender(db, invoice, row):
    """Only a new POST needs the resolved sender's current grants and scope."""
    from app.receipt import sender
    actor_id = sender.current(db, row)
    sender.principal(db, invoice, actor_id, row)
    return actor_id


CLAIM_SUBJECTS = {"order_push": "订单推送", "freight_order_create": "运费订单", "outbound_create": "出库单",
                  "outbound_update": "出库同步", "shipment_outbound_create": "发货出库单",
                  "order_remove": "订单删除", "receipt_remove": "回款删除", "outbound_remove": "出库删除"}
OWN_CLAIM_MESSAGE = ("本回款上次发送小满的结果未知，已转待核对，禁止重新创建；"
                     "请管理员在小满核验后选择「确认未生成」或「绑定原单」")


def _claim_block(db, row):
    """('own'|'other', claim) for the unresolved claim that refuses a new POST."""
    from app.commerce_transition.models import SendingClaim
    claims = db.scalars(select(SendingClaim).where(SendingClaim.invoice_id == row.invoice_id,
        SendingClaim.state.in_(["sending", "unknown"])).order_by(SendingClaim.id)
        .execution_options(populate_existing=True)).all()
    own = [claim for claim in claims if claim.operation == "receipt_push"
           and (claim.responsibilities or {}).get("receipt_id") == row.id]
    if own:
        return "own", own[0]
    return ("other", claims[0]) if claims else (None, None)


def _other_claim_message(db, claim):
    detail = claim.responsibilities or {}
    if claim.operation == "receipt_push" and detail.get("receipt_id"):
        number = db.scalar(select(Receipt.receipt_no).where(Receipt.id == detail["receipt_id"]))
        subject = f"回款 {number or detail['receipt_id']}"
    else:
        subject = CLAIM_SUBJECTS.get(claim.operation, claim.operation)
    return (f"同订单的{subject}发送小满结果未决（{claim.state}），暂不能发送本回款；"
            f"请先核对该{subject.split(' ')[0]}后再重试本回款")[:500]


def _hold_for_claim(db, row, kind, claim):
    """Park a row behind an unresolved claim instead of a misleading plain failure."""
    if kind == "own":
        row.sync_status, row.send_phase, row.recovery_kind = "uncertain", "sending", "unknown"
        row.last_error = OWN_CLAIM_MESSAGE
    else:
        row.sync_status, row.send_phase, row.recovery_kind = "failed", None, "blocked"
        row.last_error = _other_claim_message(db, claim)
    row.next_attempt_at = None
    row.version += 1
    service.log(db, row, row.sync_status, row.last_error)


def deliver(db, receipt_id):
    row = db.get(Receipt, receipt_id)
    if row is None:
        return
    if row.status != 'active' or row.sync_status != 'pending' or row.xiaoman_receipt_id:
        db.rollback()
        return  # Original evidence/recovery remains read-only, without a new human grant.
    invoice_id = row.invoice_id
    db.commit()  # End the lookup snapshot before the invoice locking read.
    # Portal -> platform -> authority -> invoice -> receipt.
    with sync_lock_step(db, invoice_id, "receipt_prepare"):
        ownership = legacy_sending.authorize(db, invoice_id)
    expected_epoch = ownership.epoch
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).with_for_update().one()
    db.refresh(invoice)
    db.refresh(row, with_for_update=True)
    if invoice.status in {"cancel_pending", "cancelled"} or invoice.linked_sync_id:
        db.rollback()
        return
    try:
        settlement = ensure_receipt_sendable(db, row, current=True)
    except ValueError:
        db.rollback()
        return
    kind, claim = _claim_block(db, row)
    if kind:
        # begin_send would refuse; its own unknown POST must reach manual resolve.
        _hold_for_claim(db, row, kind, claim)
        db.commit()
        return
    target = None
    if invoice.order_type == "presale" and row.batch_id:
        target = db.get(Receivable, row.receivable_id) if row.receivable_id else None
        if (target is None or target.invoice_id != invoice.id
                or target.remote_status != "bound" or not target.remote_order_id
                or row.xiaoman_order_id != target.remote_order_id):
            row.sync_status = "waiting_target"
            row.last_error = "小满应收目标尚未核验，回款等待目标绑定"
            db.commit()
            return
    token = uuid4().hex
    count = db.execute(update(Receipt).where(Receipt.id == receipt_id, Receipt.status == "active",
        Receipt.sync_status == "pending", Receipt.xiaoman_receipt_id.is_(None)).values(
        sync_status="syncing", send_phase="preparing", recovery_kind=None, next_attempt_at=None, attempt_token=token,
        lease_until=beijing_now() + timedelta(minutes=30), attempts=Receipt.attempts + 1,
        version=Receipt.version + 1)).rowcount
    if count:
        db.add(ReceiptAttempt(token=token, receipt_id=receipt_id))
    db.commit()
    if not count:
        return
    sent = False
    send_round = 0
    def before_send(payload):
        nonlocal sent, send_round
        # Token refresh and all remote reads may commit/release the initial locks.
        # Recheck the frozen local inputs under the normal invoice -> receipt lock order.
        if db.new or db.dirty or db.deleted:
            raise ValueError('发送前存在未提交业务修改，禁止外发回款')
        db.rollback()
        db.expire_all()  # Discard every provider-preparation RR snapshot before live grants.
        with sync_lock_step(db, invoice_id, "receipt_authorize"):
            legacy_sending.authorize(db, invoice_id, expected_epoch)
        db.query(Invoice).filter(Invoice.id == invoice_id).with_for_update().one()
        db.refresh(invoice)
        db.refresh(row, with_for_update=True)
        if _current_sender(db, invoice, row) != sending_actor:
            raise ValueError('回款发送人在准备期间已变化，停止发送，请重新核验')
        service.ensure_order_ready(db, invoice)
        ensure_receipt_sendable(db, row, current=True)
        if db.query(ReceiptAttempt.token).filter(ReceiptAttempt.receipt_id == receipt_id,
                ReceiptAttempt.remote_id.isnot(None)).with_for_update().first():
            raise ValueError("已有发送任务取得小满 ID，等待恢复原单，禁止再次创建")
        if row.version != prepared_version or remote.invoice_binding(invoice) != prepared_binding:
            raise ValueError("发送前订单或回款已变化，停止发送，请重新核验")
        if target:
            db.refresh(target, with_for_update=True)
            if target.kind == "freight":
                balance.calculate_target(db, target, snapshot, exclude_receipt=row.id)
            elif target.remote_status != "bound" or row.xiaoman_order_id != target.remote_order_id:
                raise ValueError("回款目标已变化，停止发送")
        if invoice.order_type == "presale" and row.purpose != "freight":
            current_summary = balance.calculate(db, invoice, snapshot, exclude_receipt=row.id, current=True)
            if "return_reduction_amount" in current_summary:
                balance.ensure_available(current_summary, row.amount)
        # Both ledgers must identify the same payload even when the note contains Unicode.
        if row.source == 'auto' and row.auto_key == f'invoice:{invoice.id}:initial':
            digest = send_digest(payload)
        else:
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        attempt = db.get(ReceiptAttempt, token)
        if attempt.payload_hash and attempt.payload_hash != digest:
            raise ValueError("发送内容已变化，停止发送")
        count = db.execute(update(Receipt).where(Receipt.id == receipt_id, Receipt.attempt_token == token,
            Receipt.sync_status == "syncing", Receipt.lease_until > beijing_now()).values(
            send_phase="sending", lease_until=beijing_now() + timedelta(minutes=5))).rowcount
        if not count:
            db.rollback()
            raise ValueError("回款同步任务已失效，停止发送并等待核对")
        attempt.payload_hash = digest
        send_round += 1
        from app.commerce_shadow.hooks import capture_legacy_receipt
        ticket = legacy_sending.start(db, invoice, f'legacy:receipt:{receipt_id}:{token}:{send_round}', 'receipt_push', payload,
            {'actor_id': sending_actor, 'receipt_id': receipt_id, 'attempt_token': token, 'batch_id': row.batch_id,
             'receivable_id': row.receivable_id, 'order_id': row.xiaoman_order_id,
             'amount': str(row.amount), 'bank_charge': str(row.bank_charge), 'currency': row.currency,
             'purpose': row.purpose, 'bank_identity_status': 'unmapped_legacy',
             'command_input': capture_legacy_receipt(db, invoice, row, payload)}, expected_epoch)
        db.commit()  # A crash from this point onwards has an unknown POST outcome.
        sent = True
        return ticket
    try:
        db.rollback()
        db.expire_all()
        with sync_lock_step(db, invoice_id, "receipt_send"):
            legacy_sending.authorize(db, invoice_id, expected_epoch)
        invoice = db.query(Invoice).filter_by(id=invoice_id).populate_existing().with_for_update().one()
        row = db.query(Receipt).filter_by(id=receipt_id).populate_existing().with_for_update().one()
        sending_actor = _current_sender(db, invoice, row)
        db.commit()  # Authorization/capture only; release locks before provider preparation.
        row = db.get(Receipt, receipt_id)
        invoice = db.get(Invoice, row.invoice_id)
        service.ensure_order_ready(db, invoice)
        ensure_receipt_sendable(db, row)
        pool = row.purpose in {"presale_deposit", "presale_advance"}
        if row.source == "auto" and not pool and row.bank_charge == 0 and invoice.surcharge_amount:
            if fees.allocate(db, invoice, row.amount, exclude_receipt=row.id) != 0:
                raise ValueError("旧自动回款尚未分摊手续费，请重试原单后同步")
        snapshot = (remote.target_snapshot(db, target) if target and target.kind == "freight"
                    else remote.order_snapshot(db, invoice))
        summary = (balance.calculate_target(db, target, snapshot, exclude_receipt=row.id)
                   if target and target.kind == "freight"
                   else balance.calculate(db, invoice, snapshot, exclude_receipt=row.id))
        settlement = ensure_receipt_sendable(db, row, current=True)
        v2_goods = row.purpose == "presale_goods" and settlement and settlement.quote.get("funding_version") == 2
        if not pool and not v2_goods or invoice.order_type == "presale" and row.purpose != "freight" and "return_reduction_amount" in summary:
            balance.ensure_available(summary, row.amount)
        if row.batch_id:
            from app.receipt.batch_service import validate_bound_proofs
            validate_bound_proofs(db, row)
        else:
            attachments.bind(db, row.attachment_ids, row.created_by, invoice.id, row.id)
        db.commit()
        prepared_version, prepared_binding = row.version, remote.invoice_binding(invoice)
        result = remote.push(db, row, snapshot, before_send)
        # Remote ID is persisted immediately; any DB failure leaves syncing,
        # which expires to uncertain rather than invoking the POST again.
        attempt = db.get(ReceiptAttempt, token)
        attempt.remote_id, attempt.remote_no = str(result["cash_collection_id"]), str(result["cash_collection_no"])
        db.commit()  # Preserve identity evidence even if accepting its unique mapping fails.
        count = db.execute(update(Receipt).where(Receipt.id == receipt_id, Receipt.attempt_token == token,
            Receipt.sync_status == "syncing").values(xiaoman_receipt_id=str(result["cash_collection_id"]),
            xiaoman_receipt_no=str(result["cash_collection_no"]), sync_status="synced", last_error=None,
            send_phase="accepted", recovery_kind="verify", next_attempt_at=beijing_now(), recovery_attempts=0,
            collect_status=None, synced_at=beijing_now(), version=Receipt.version + 1)).rowcount
        if not count:
            service.log(db, row, "late_result", f"旧任务返回小满回款 ID {result['cash_collection_id']}，请核对，未覆盖当前处理结果")
            db.commit()
            return
        attempt.handled_at = beijing_now()
        service.log(db, row, "synced", "小满已返回回款编号；截图仅方舟留存")
        db.commit()
        refresh_accepted(db, receipt_id)
    except Exception as exc:
        db.rollback()
        logger.warning("receipt delivery failed id=%s (%s)", receipt_id, type(exc).__name__)
        print(f"[receipt] delivery failed id={receipt_id} ({type(exc).__name__})", flush=True)
        current = db.get(Receipt, receipt_id)
        sent = sent or current.send_phase == "sending"
        uncertain = isinstance(exc, okki_client.OkkiOutcomeUncertainError) or (sent and not isinstance(exc, okki_client.OkkiApiError))
        state = "uncertain" if uncertain else "failed"
        # API responses may contain customer data; do not persist raw payloads.
        retryable = not sent and recovery.transient_preparation(exc)
        message = ("小满结果待核对，禁止重新创建；请在小满核验" if uncertain else
                   "发送前临时故障，等待自动恢复；尚未发送回款" if retryable else
                   str(exc)[:500] if isinstance(exc, ValueError) and not isinstance(exc, okki_client.OkkiApiError)
                   else "小满拒绝回款请求，请检查应用权限和回款字段后重试")
        values = recovery.retry_values(current.recovery_attempts, "prepare_retry") if retryable else dict(
            recovery_kind="unknown" if uncertain else "blocked", next_attempt_at=None)
        kind = None
        if not sent and isinstance(exc, legacy_sending.ownership.TransitionError):
            kind, claim = _claim_block(db, current)  # A claim that appeared after the pre-check.
        if kind:
            count = db.execute(update(Receipt).where(Receipt.id == receipt_id, Receipt.attempt_token == token,
                Receipt.sync_status == "syncing").values(sync_status="pending")).rowcount
            if count:
                db.refresh(current)
                _hold_for_claim(db, current, kind, claim)
            db.commit()
            return
        count = db.execute(update(Receipt).where(Receipt.id == receipt_id, Receipt.attempt_token == token,
            Receipt.sync_status == "syncing").values(sync_status=state, last_error=message,
            send_phase="sending" if uncertain else "preparing" if not sent else "rejected", **values,
            version=Receipt.version + 1)).rowcount
        if count:
            service.log(db, db.get(Receipt, receipt_id), state, message)
        db.commit()


def refresh_accepted(db, receipt_id):
    # Once an ID is committed, a failed read must never requeue the POST.
    from app.receipt.deletion_service import pending
    identity, version = None, None
    try:
        row = db.get(Receipt, receipt_id)
        if not row or row.status != "active" or not row.xiaoman_receipt_id or pending(db, row):
            db.rollback()
            return
        identity, version = row.xiaoman_receipt_id, row.version
        data = remote.receipt_info(db, identity)
        # A verified bind may close the original claim: portal -> policy -> authority -> invoice.
        from app.portal.authority import lock_authority
        with sync_lock_step(db, row.invoice_id, "receipt_readback"):
            lock_authority(db, force=True)
        legacy_sending.ownership.lock_recovery_scope(db, [row.invoice_id])
        db.query(Invoice).filter(Invoice.id == row.invoice_id).with_for_update().one()
        db.refresh(row, with_for_update=True)
        if row.status != "active" or row.xiaoman_receipt_id != identity or row.version != version or pending(db, row):
            db.rollback()
            return
        if not matches(row, data):
            row.sync_status = "uncertain"
            row.recovery_kind, row.next_attempt_at = "blocked", None
            row.version += 1
            row.last_error = "小满已创建回款，但金额、手续费、实到账金额、币种或关联订单不匹配，请核对远端原单"
            service.log(db, row, "uncertain", row.last_error)
        else:
            bind_remote(db, row, data, None)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("receipt read-back failed id=%s (%s)", receipt_id, type(exc).__name__)
        print(f"[receipt] read-back failed id={receipt_id} ({type(exc).__name__})", flush=True)
        if identity is None:
            return
        current = db.get(Receipt, receipt_id)
        if current is None or pending(db, current):
            db.rollback()
            return
        conflict = isinstance(exc, service.ReturnedIdentityConflict)
        values = dict(sync_status="uncertain", recovery_kind="blocked", next_attempt_at=None) if conflict else recovery.retry_values(
            current.recovery_attempts, "verify")
        count = db.execute(update(Receipt).where(Receipt.id == receipt_id, Receipt.xiaoman_receipt_id == identity,
            Receipt.version == version, Receipt.status == "active").values(**values,
            last_error=str(exc) if conflict else "小满已返回单号，详情核验暂未完成；仅回读核验，不重新创建", version=Receipt.version + 1)).rowcount
        if count and conflict:
            service.log(db, current, "identity_conflict", str(exc))
        db.commit()


def candidate_matches(row, data):
    return (str(data.get("order_id")) == row.xiaoman_order_id
            and data.get("currency") == row.currency
            # Include old gross-amount candidates: an uncertain legacy POST
            # must never be mistaken for absence and sent a second time.
            and remote.money(data.get("amount")) in {row.amount, remote.net_amount(row)}
            and str(data.get("collection_date"))[:10] == row.collection_date.isoformat())


def matches(row, data):
    try:
        if not candidate_matches(row, data) or data.get("bank_charge") is None or data.get("real_amount") is None:
            return False
        return (remote.money(data["amount"]) == remote.net_amount(row)
                and remote.money(data["bank_charge"]) == 0
                and remote.money(data["real_amount"]) == remote.net_amount(row)
                and all(remote.money(data[key]) == 0 for key in
                        ("bank_charge_rmb", "bank_charge_usd") if key in data))
    except ValueError:
        logger.warning("receipt read-back contains invalid money")
        print("[receipt] read-back contains invalid money", flush=True)
        return False


def bind_remote(db, row, data, actor):
    from app.receipt.deletion_service import pending
    if pending(db, row):
        raise ValueError("原回款删除正在核验，不能恢复绑定或改写原删除状态")
    if not matches(row, data):
        raise ValueError("小满回款的订单、金额、手续费、实到账金额、币种或日期不匹配，禁止绑定")
    identity = str(data["cash_collection_id"])
    service.ensure_result_identity(db, row, identity)
    if row.xiaoman_receipt_id and row.xiaoman_receipt_id != identity:
        raise ValueError("已取得小满回款 ID，不能改绑其他回款，请核对远端原单")
    other = db.query(Receipt.id).filter(Receipt.xiaoman_receipt_id == identity, Receipt.id != row.id).with_for_update().first()
    if other:
        raise ValueError("该小满回款已经绑定其他方舟单据")
    row.xiaoman_receipt_id, row.xiaoman_receipt_no = identity, str(data.get("cash_collection_no") or "")
    if str(data.get("collect_status")) not in {"0", "1"}:
        raise ValueError("小满财务状态缺失或异常，请稍后核对")
    row.collect_status = int(data["collect_status"])
    row.sync_status, row.last_error, row.synced_at = "synced", None, beijing_now()
    row.send_phase, row.recovery_attempts = "verified", 0
    row.recovery_kind = "verify" if row.collect_status == 0 else None
    row.next_attempt_at = beijing_now() + timedelta(minutes=30) if row.collect_status == 0 else None
    row.version += 1
    service.log(db, row, "reconciled", "已核对并绑定小满回款", actor)
    from app.invoice.shipment_payment_policy import record_effective
    record_effective(db, row, actor)
    _settle_bound_claims(db, row, identity, data)
    if row.collect_status == 1 and row.attempt_token:
        from app.commerce_transition.models import SendingClaim
        claim = db.scalar(select(SendingClaim).where(
            SendingClaim.invoice_id == row.invoice_id, SendingClaim.operation == 'receipt_push',
            SendingClaim.external_id == identity).order_by(SendingClaim.id.desc()))
        if claim is not None:
            legacy_sending.observe_formal(db, claim.request_key, 'legacy.receipt.remote', 'accepted',
                result_row=row, actor_id=(claim.responsibilities or {}).get('actor_id'),
                evidence_ref={'receipt_id': row.id, 'remote_id': identity, 'version': row.version})


def _open_claims(db, row):
    """Unresolved original POST claims of this receipt, located without external_id."""
    from app.commerce_transition.models import SendingClaim
    claims = db.scalars(select(SendingClaim).where(
        SendingClaim.invoice_id == row.invoice_id, SendingClaim.operation == 'receipt_push',
        SendingClaim.state.in_(['sending', 'unknown'])).order_by(SendingClaim.id)
        .with_for_update().execution_options(populate_existing=True)).all()
    return [claim for claim in claims if (claim.responsibilities or {}).get('receipt_id') == row.id]


def _settle_bound_claims(db, row, identity, data):
    """The verified original receipt closes every unfinished POST of this receipt.

    Not filtered by attempt token: lease recovery clears the row's token and a
    claim refusal can leave a newer token, while the matched remote receipt is
    already verified against this receipt. Leaving any open claim would block
    the whole order indefinitely.
    """
    for claim in _open_claims(db, row):
        legacy_sending.finish(db, claim.request_key, 'succeeded', {
            'original_request_readback': True, 'receipt_id': row.id,
            'claim_attempt_token': (claim.responsibilities or {}).get('attempt_token'),
            'readback_sha256': legacy_sending.ownership.digest(data)}, identity)


def _release_unsent_claims(db, row, actor, reason, evidence):
    """Administrator confirmed no remote receipt: release this receipt's unknown POSTs."""
    for claim in _open_claims(db, row):
        legacy_sending.ownership.confirm_not_sent(db, claim.id, operator_id=int(actor), reason=reason,
            source='receipt.resolve', remote_evidence={
                'remote_readback': 'order_receipts', 'order_id': row.xiaoman_order_id,
                'candidate_count': len(evidence), 'readback_sha256': legacy_sending.ownership.digest(evidence)})


def _reconcile(db, row, evidence, actor):
    if row.status != "active" or row.sync_status not in {"synced", "uncertain"}:
        raise ValueError("当前状态无需核对")
    if row.xiaoman_receipt_id:
        bind_remote(db, row, evidence, actor)
        return []
    candidates = [r for r in evidence if candidate_matches(row, r)]
    # Conservative: no automatic bind until OKKI's custom-number preservation
    # has been verified for this tenant; even one same-day amount is ambiguous.
    return [{"xiaoman_receipt_id": str(r["cash_collection_id"]),
             "xiaoman_receipt_no": r.get("cash_collection_no"), "amount": str(r["amount"])} for r in candidates]


def _resolve(db, row, body, evidence, actor):
    if row.status != "active" or row.sync_status != "uncertain":
        raise ValueError("只有待核对回款可以人工处理")
    if body.resolution == "bind_receipt":
        if not body.xiaoman_receipt_id:
            raise ValueError("请填写小满回款 ID")
        bind_remote(db, row, evidence, actor)
    else:
        if row.xiaoman_receipt_id:
            raise ValueError("已取得小满回款 ID，不能确认未创建，请核对远端原单")
        service.ensure_no_returned_result(db, row)
        candidates = [r for r in evidence if candidate_matches(row, r)]
        if candidates:
            raise ValueError("小满存在同订单同额回款候选，不能确认未创建，请核对后绑定")
        _release_unsent_claims(db, row, actor, body.reason, evidence)
        row.sync_status, row.last_error = "pending", None
        row.send_phase, row.recovery_kind, row.next_attempt_at, row.recovery_attempts = None, None, None, 0
        row.version += 1
    service.log(db, row, body.resolution, body.reason, actor)
