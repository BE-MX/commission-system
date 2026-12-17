"""System conversion does not confer the right to send a receipt."""
import json
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.auth.models import ArkUser, ArkUserRole
from app.commerce_transition.models import SendingClaim
from app.core.time import beijing_today
from app.invoice.models import InvoiceDelegateGrant
from app.receipt import balance, generation_service, remote, sync_service
from app.receipt.models import Receipt, ReceiptIntent
from tests.authority_helpers import seed_authority
from tests.test_receipt_sender_takeover import (OWNER, deliver, pushable, ready, receipts,  # noqa: F401
                                                 retry, takeovers)


def reserve(db, invoice, monkeypatch):
    seed_authority(db, 6, "receipt:write", "invoice:write")
    invoice.created_by = 6
    db.add(InvoiceDelegateGrant(delegate_user_id=6, sales_user_id=1))
    db.add(ReceiptIntent(invoice_id=invoice.id, eligible=1, status="ready", created_by=6,
           amount=10, currency=invoice.currency, customer_id=invoice.customer_id,
           payment_type="T/T", attachment_ids=[], collection_date=beijing_today()))
    db.commit()
    monkeypatch.setattr(remote, "order_receipts", lambda *args: [])


@pytest.mark.parametrize("change", ["disabled", "revoked", "scope"])
def test_scheduled_takeover(db, receipts, monkeypatch, change):
    reserve(db, receipts, monkeypatch)
    if change == "disabled":
        db.get(ArkUser, 6).is_active = False
    elif change == "revoked":
        db.query(ArkUserRole).filter_by(user_id=6).delete()
    else:
        db.query(InvoiceDelegateGrant).filter_by(delegate_user_id=6).delete()
    db.commit()

    def reserved(rows=()):
        summary = balance.calculate(db, receipts, {"rows": list(rows)})
        assert Decimal(summary["registered_amount"]) == 10
        assert Decimal(summary["remaining_amount"]) == 90

    reserved()
    sync_service.generate_ready(db)
    sync_service.generate_ready(db)
    row = db.query(Receipt).one()
    identity = row.id
    intent = db.query(ReceiptIntent).one()
    assert intent.status == "converted" and intent.receipt_id == identity
    assert row.created_by == intent.created_by == 6 and row.sync_status == "pending"
    reserved()
    assert deliver(db, monkeypatch, identity, "804") == []
    assert row.sync_status == "failed" and row.recovery_kind == "blocked"
    assert "订单负责人点重试接手" in row.last_error
    assert db.query(SendingClaim).count() == 0 and not takeovers(db, identity)
    reserved()
    retry(db, identity, OWNER)
    [audit] = takeovers(db, identity)
    detail = json.loads(audit.message)
    assert audit.created_by == 1 and detail["from_actor"] == 6 and detail["to_actor"] == 1
    assert detail["reason"] and detail["at"]
    assert len(deliver(db, monkeypatch, identity, "804")) == 1
    assert deliver(db, monkeypatch, identity, "805") == []
    assert row.created_by == intent.created_by == 6 and row.sync_status == "synced"
    assert row.xiaoman_receipt_id == "804" and len(takeovers(db, identity)) == 1
    assert db.query(SendingClaim).one().responsibilities["actor_id"] == 1
    reserved([{"cash_collection_id": "804", "currency": "USD", "amount": "10"}])


def test_explicit_invoice_read_all_cannot_generate(db, receipts, monkeypatch):
    reserve(db, receipts, monkeypatch)
    seed_authority(db, 7, "invoice:read_all")
    identity = receipts.id
    db.rollback()
    monkeypatch.setattr(generation_service.edit_service, "_evidence", lambda *a: pytest.fail("read"))
    monkeypatch.setattr(remote, "order_receipts", lambda *a: pytest.fail("fees"))
    with pytest.raises(HTTPException) as error:
        generation_service.generate(db, identity, 7)
    assert error.value.status_code == 403
    assert not db.query(Receipt).count()


@pytest.mark.parametrize("status,category", [(409, "conflict"), (503, "busy"), (403, "denied")])
def test_generation_failure_is_safe(db, receipts, monkeypatch, capsys, caplog, status, category):
    reserve(db, receipts, monkeypatch)

    def fail(*args):
        raise HTTPException(status, "private customer text")

    monkeypatch.setattr(remote, "order_receipts", fail)
    sync_service.generate_ready(db)
    intent = db.query(ReceiptIntent).one()
    assert intent.status == "ready" and intent.receipt_id is None and not db.query(Receipt).count()
    assert "手续费核验失败" in intent.last_error
    output = capsys.readouterr().out
    assert f"invoice={receipts.id} step=fees category={category} status={status}" in output
    assert "private customer text" not in output + caplog.text + intent.last_error
