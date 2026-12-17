"""Financial regression tests. SQLite only; all OKKI traffic is replaced."""
import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError

from app.core.time import beijing_now
from app.invoice import okki_client
from app.invoice.models import Invoice
from app.receipt import attachments, balance, invoice_link, remote, service, sync_service
from app.receipt.models import Receipt, ReceiptAttachment, ReceiptIntent, ReceiptLog
from app.receipt.schemas import ReceiptCreate, ReceiptDraft, ReceiptFields, Resolution

USER = {"sub": "1", "roles": [], "permissions": ["receipt:read", "receipt:write"]}


@pytest.fixture
def order(db):
    row = Invoice(invoice_no="TEST-RECEIPT", order_type="stock", customer_id="101", customer_name="Test",
                  sales_user_id=1, created_by=1, invoice_date=date(2026, 9, 17), currency="USD",
                  total_amount=Decimal("4860"), xiaoman_order_id="2001", sync_status="synced", status="synced")
    db.add(row); db.commit()
    return row


@pytest.fixture(autouse=True)
def no_real_remote(monkeypatch, tmp_path):
    monkeypatch.setattr(attachments, "STORAGE_ROOT", tmp_path / "proofs")
    monkeypatch.setattr(remote, "receipt_types", lambda db: ["T/T", "PayPal"])
    monkeypatch.setattr(remote, "order_snapshot", lambda db, invoice: {"rows": [], "exchange_rate": 725, "invoice_binding": remote.invoice_binding(invoice)})
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [])
    monkeypatch.setattr(remote, "receipt_info", lambda db, identity: {"cash_collection_id": identity,
        "cash_collection_no": "TEST-HK", "order_id": "2001", "currency": "USD", "amount": "500",
        "collection_date": "2026-09-17", "bank_charge": "0", "real_amount": "500", "collect_status": 0})
    def forbidden(*a, **k):
        raise AssertionError("Unexpected real remote call")
    monkeypatch.setattr(okki_client, "ensure_access_token", forbidden)
    def push(db, row, snapshot, fence):
        fence({"order_id": row.xiaoman_order_id, **remote.amount_fields(row)})
        return {"cash_collection_id": 701, "cash_collection_no": "REMOTE-701"}
    monkeypatch.setattr(remote, "push", push)


def proof(db):
    content = io.BytesIO(); Image.new("RGB", (8, 8), "white").save(content, format="PNG")
    row = attachments.register_upload(db, attachments.store_upload(attachments.prepare_upload(content.getvalue(), "test.png", 1)), 1)
    db.commit()
    return row.id


def fields(db, amount="500"):
    return ReceiptFields(amount=amount, collection_date=date(2026, 9, 17), payment_type="T/T", attachment_ids=[proof(db)])


def register(db, order, amount="500", key="test_request_key_001"):
    data = fields(db, amount).model_dump()
    snapshot = service.order_balance(db, order)
    body = ReceiptCreate(**data, invoice_id=order.id, request_key=key, balance_version=snapshot["version"])
    # The hardened create authorization requires a fresh transaction boundary;
    # the balance snapshot read above must not share it.
    db.rollback()
    row = create_financial(db, body, USER); db.commit()
    return row, body


def reconcile_financial(db, row, actor):
    evidence = remote.receipt_info(db, row.xiaoman_receipt_id) if row.xiaoman_receipt_id else remote.order_receipts(db, row.xiaoman_order_id)
    return sync_service._reconcile(db, row, evidence, actor)


def resolve_financial(db, row, body, actor):
    evidence = remote.receipt_info(db, body.xiaoman_receipt_id) if body.resolution == 'bind_receipt' else remote.order_receipts(db, row.xiaoman_order_id)
    return sync_service._resolve(db, row, body, evidence, actor)


def create_financial(db, body, user):
    from app.receipt import create_service
    return create_service.create(db, body, user)[0]


@pytest.fixture(autouse=True)
def financial_authority_only(db, monkeypatch):
    # SQLite covers the original financial algorithm. Current employee/fence
    # authentication is exercised separately by the actual main/JWT/MySQL suite.
    from app.receipt import access, create_service
    from tests.authority_helpers import seed_authority
    seed_authority(db, 1, 'receipt:read', 'receipt:write')
    def authorized(db, body, user):
        if "super_admin" not in user.get("roles", []) and "receipt:write" not in user.get("permissions", []):
            raise HTTPException(403, "Financial fixture requires receipt write")
        row = db.query(Receipt).filter(Receipt.request_key == body.request_key).populate_existing().first()
        invoice = db.get(Invoice, row.invoice_id if row else body.invoice_id)
        access.ensure_invoice(db, invoice, user)
        if row is not None:create_service._replay(row, invoice, body, access.user_id(user))
        return invoice, user, row
    monkeypatch.setattr(create_service, "_authorize", authorized)

def retry_financial(db, row, actor):
    from app.receipt import fees
    invoice = db.get(Invoice, row.invoice_id)
    evidence = fees.read_evidence(db, tuple(remote.invoice_binding(invoice))) if (
        row.source == "auto" and row.bank_charge == 0 and invoice.surcharge_amount) else None
    return service._retry(db, row, invoice, actor, evidence)


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity", "1.001", "1000000000000"])
def test_invalid_money_rejected(value):
    with pytest.raises(ValidationError):
        ReceiptFields(amount=value, collection_date="2026-09-17", payment_type="T/T", attachment_ids=["x"])


def test_upload_rejects_fake_or_oversize(db):
    with pytest.raises(ValueError): attachments.prepare_upload(b"fake-png", "fake.png", 1)
    with pytest.raises(ValueError): attachments.prepare_upload(b"x" * (attachments.MAX_BYTES + 1), "x.jpg", 1)


@pytest.mark.parametrize("kind", ["stock", "production"])
def test_positive_payment_without_proof_generates_and_delivers_once(db, order, kind):
    order.order_type = kind
    invoice_link.save_draft(db, order, ReceiptDraft(amount="500",
        collection_date="2026-09-17", payment_type="T/T"), 1, new=True)
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db); sync_service.generate_ready(db)
    row = db.query(Receipt).one()
    assert row.amount == Decimal("500") and row.attachment_ids == []
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "synced" and row.xiaoman_receipt_id == "701"
    assert db.query(Receipt).count() == 1


def test_manual_payment_without_proof_can_register_and_replay(db, order):
    snapshot = service.order_balance(db, order)
    body = ReceiptCreate(amount="500", collection_date="2026-10-30", payment_type="T/T",
        invoice_id=order.id, request_key="optional_proof_request_001", balance_version=snapshot["version"])
    db.rollback()
    row = create_financial(db, body, USER); db.commit()
    assert row.attachment_ids == [] and row.amount == Decimal("500")
    assert create_financial(db, body, USER).id == row.id
    assert db.query(Receipt).count() == 1


def test_foreign_attachment_cannot_bind(db, order):
    identity = proof(db)
    with pytest.raises(ValueError, match="他人"):
        attachments.bind(db, [identity], 2, order.id)


def test_manual_amount_and_replay_are_exactly_once(db, order):
    row, body = register(db, order)
    assert service.order_balance(db, order)["remaining_amount"] == "4360.00"
    same = create_financial(db, body, USER)
    assert same.id == row.id and db.query(Receipt).count() == 1
    with pytest.raises(HTTPException):
        create_financial(db, body.model_copy(update={"amount": Decimal("501")}), USER)


def test_receipt_order_id_column_and_exact_filter_survive_invoice_rename(db, order):
    row, _ = register(db, order)
    original_number = row.receipt_no
    order.invoice_no = 'RENAMED-INVOICE'
    db.commit()
    matching = service.list_receipts(db, USER, order_id='2001')
    assert matching['total'] == 1
    assert matching['items'][0]['order_id'] == '2001'
    assert matching['items'][0]['invoice_no'] == 'RENAMED-INVOICE'
    assert matching['items'][0]['receipt_no'] == original_number
    assert service.list_receipts(db, USER, order_id='2002')['total'] == 0


def test_stale_balance_rejects_second_registration(db, order):
    version = service.order_balance(db, order)["version"]
    register(db, order, "4000")
    payload = ReceiptCreate(**fields(db, "1000").model_dump(), invoice_id=order.id,
        request_key="test_request_second", balance_version=version)
    with pytest.raises(HTTPException) as exc:
        create_financial(db, payload, USER)
    assert exc.value.status_code == 409
    assert db.query(Receipt).count() == 1


def test_overpayment_rejected_with_fresh_balance(db, order):
    with pytest.raises(ValueError, match="余额"):
        register(db, order, "4860.01")


def test_remote_original_currency_and_id_dedupe(db, order):
    row, _ = register(db, order, "600")
    row.xiaoman_receipt_id = "701"; db.commit()
    snapshot = {"rows": [{"cash_collection_id": "701", "amount": "600", "currency": "USD", "collect_status": 0},
                         {"cash_collection_id": "702", "amount": "1500", "currency": "USD", "collect_status": 1}]}
    result = balance.calculate(db, order, snapshot)
    assert Decimal(result["remaining_amount"]) == Decimal("2760")
    assert Decimal(result["effective_amount"]) == Decimal("1500")
    snapshot["rows"][0]["currency"] = "CNY"
    with pytest.raises(ValueError, match="币种"): balance.calculate(db, order, snapshot)


@pytest.mark.parametrize("effective", [0, 1])
def test_net_remote_receipt_keeps_gross_reservation(db, order, effective):
    order.total_amount = Decimal("367.87"); order.surcharge_amount = Decimal("17.52"); db.commit()
    row, _ = register(db, order, "367.87")
    row.bank_charge = Decimal("17.52"); row.xiaoman_receipt_id = "701"
    row.sync_status = "synced"; db.commit()
    snapshot = {"rows": [dict(cash_collection_id="701", amount="350.35", currency="USD",
                              collect_status=effective)]}
    result = balance.calculate(db, order, snapshot)
    assert Decimal(result["registered_amount"]) == Decimal("367.87")
    assert Decimal(result["remaining_amount"]) == 0
    assert Decimal(result["effective_amount"]) == (Decimal("367.87") if effective else 0)
    with pytest.raises(ValueError, match="余额"):
        balance.ensure_available(result, Decimal("0.01"))
    snapshot["rows"][0]["amount"] = "367.87"
    with pytest.raises(ValueError, match="金额"):
        balance.calculate(db, order, snapshot)


def test_legacy_uncertain_gross_receipt_cannot_be_confirmed_absent(db, order, monkeypatch):
    row, _ = register(db, order)
    row.bank_charge = Decimal("10"); row.sync_status = "uncertain"; db.commit()
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [dict(cash_collection_id="701",
        order_id="2001", amount="500", currency="USD", collection_date="2026-09-17")])
    with pytest.raises(ValueError, match="候选"):
        resolve_financial(db, row, Resolution(resolution="confirm_not_created", reason="人工核验"), 1)
    assert row.sync_status == "uncertain"


@pytest.mark.parametrize("kind", ["stock", "production"])
def test_ready_intent_reserves_then_transfers_once(db, order, kind):
    order.order_type = kind
    draft = ReceiptDraft(**fields(db, "600").model_dump(exclude={"bank_charge"}))
    invoice_link.save_draft(db, order, draft, 1, new=True); db.commit()
    token = invoice_link.arm(db, order, 1)
    assert invoice_link.mark_success(db, order, token)["receipt_generation_status"] == "ready"
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    assert Decimal(service.order_balance(db, order)["remaining_amount"]) == Decimal("4260")
    sync_service.generate_ready(db); sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 1
    assert Decimal(service.order_balance(db, order)["remaining_amount"]) == Decimal("4260")
    assert invoice_link.get_intent(db, order.id).status == "converted"
    original = db.query(Receipt).one()
    assert original.amount == Decimal("600") and original.attachment_ids == draft.attachment_ids
    assert original.source == "auto" and original.purpose == "ordinary"
    token = invoice_link.arm(db, order, 1)
    assert invoice_link.mark_success(db, order, token)["receipt_id"] == original.id
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).one().id == original.id


def test_converted_invoice_proofs_can_be_replaced_without_changing_money(db, order):
    original = proof(db)
    draft = ReceiptDraft(amount="600", collection_date="2026-09-17", payment_type="T/T",
                         attachment_ids=[original])
    invoice_link.save_draft(db, order, draft, 1, new=True)
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    row = db.query(Receipt).one()
    row.sync_status = "synced"; row.xiaoman_receipt_id = "701"; db.commit()
    replacement = proof(db)
    before_version = row.version
    with api_client(db, USER) as client:
        response = client.put(f"/api/receipts/{row.id}/attachments", json={
            "version": before_version, "attachment_ids": [replacement]})
    assert response.status_code == 200
    db.refresh(row)
    assert row.attachment_ids == [replacement]
    assert row.version == before_version + 1
    assert row.amount == Decimal("600") and row.xiaoman_receipt_id == "701" and row.sync_status == "synced"
    assert invoice_link.get_intent(db, order.id).attachment_ids == [replacement]
    assert db.get(ReceiptAttachment, original).receipt_id == row.id
    assert db.query(ReceiptLog).filter_by(receipt_id=row.id, action="proofs_updated").count() == 1
    with api_client(db, USER) as client:
        assert client.get(f"/api/receipts/attachments/{original}").status_code == 404
        assert client.get(f"/api/receipts/attachments/{replacement}").status_code == 200
        assert client.put(f"/api/receipts/{row.id}/attachments", json={
            "version": before_version, "attachment_ids": [original]}).status_code == 409
        assert client.put(f"/api/receipts/{row.id}/attachments", json={
            "version": row.version, "attachment_ids": [original]}).status_code == 409
        assert client.put(f"/api/receipts/{row.id}/attachments", json={
            "version": row.version, "attachment_ids": [replacement, replacement]}).status_code == 422
    assert row.attachment_ids == [replacement]
    with api_client(db, USER) as client:
        assert client.put(f"/api/receipts/{row.id}/attachments", json={
            "version": row.version, "attachment_ids": []}).status_code == 200
        assert client.get(f"/api/receipts/attachments/{replacement}").status_code == 404
    db.refresh(row)
    assert row.attachment_ids == [] and invoice_link.get_intent(db, order.id).attachment_ids == []
    assert row.amount == Decimal("600") and row.sync_status == "synced"
    assert db.get(ReceiptAttachment, replacement).receipt_id == row.id


def test_converted_invoice_proof_write_requires_receipt_scope(db, order):
    original = proof(db)
    invoice_link.save_draft(db, order, ReceiptDraft(amount="600", collection_date="2026-09-17",
        payment_type="T/T", attachment_ids=[original]), 1, new=True)
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    row = db.query(Receipt).one()
    replacement = proof(db)
    payload = {"version": row.version, "attachment_ids": [replacement]}
    with api_client(db, {**USER, "permissions": ["invoice:write"]}) as client:
        assert client.put(f"/api/receipts/{row.id}/attachments", json=payload).status_code == 403
    with api_client(db, {**USER, "sub": "2"}) as client:
        assert client.put(f"/api/receipts/{row.id}/attachments", json=payload).status_code == 404
    row.sync_status = "syncing"; db.commit()
    with api_client(db, USER) as client:
        assert client.put(f"/api/receipts/{row.id}/attachments", json=payload).status_code == 409
    db.refresh(row)
    assert row.attachment_ids == [original]


def test_historical_invoice_does_not_backfill(db, order):
    invoice_link.save_draft(db, order, ReceiptDraft(attachment_ids=[proof(db)]), 1)
    db.commit(); invoice_link.preflight(db, order, 1); invoice_link.mark_success(db, order); db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 0


def test_no_generation_before_success_event(db, order):
    invoice_link.save_draft(db, order, ReceiptDraft(**fields(db).model_dump(exclude={"bank_charge"})), 1, new=True)
    db.commit(); invoice_link.arm(db, order, 1); db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 0


def test_timeout_stays_reserved_and_no_retry(db, order, monkeypatch):
    row, _ = register(db, order)
    def timeout(*a): raise okki_client.OkkiOutcomeUncertainError("test timeout")
    monkeypatch.setattr(remote, "push", timeout)
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "uncertain"
    with pytest.raises(ValueError): retry_financial(db, row, 1)
    with pytest.raises(ValueError): service._void(db, row, "test", 1)
    assert Decimal(service.order_balance(db, order)["remaining_amount"]) == Decimal("4360")


def test_failed_can_retry_without_new_local_receipt(db, order, monkeypatch):
    row, _ = register(db, order)
    def rejected(*a): raise okki_client.OkkiApiError("denied")
    monkeypatch.setattr(remote, "push", rejected)
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "failed"
    retry_financial(db, row, 1); db.commit()
    monkeypatch.setattr(remote, "push", lambda *a: {"cash_collection_id": "99", "cash_collection_no": "HK99"})
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "synced" and row.xiaoman_receipt_id == "99"
    assert db.query(Receipt).count() == 1


def test_expired_sender_never_resends(db, order, monkeypatch):
    row, _ = register(db, order)
    row.sync_status = "syncing"; row.lease_until = beijing_now() - timedelta(minutes=1); db.commit()
    sync_service.recover_expired(db); db.refresh(row)
    assert row.sync_status == "uncertain"
    monkeypatch.setattr(remote, "push", lambda *a: pytest.fail("must not send"))
    sync_service.deliver(db, row.id)


def test_cross_owner_hidden_and_historical_production_not_auto(db, order):
    row, _ = register(db, order)
    with pytest.raises(HTTPException): service.get(db, row.id, {**USER, "sub": "2"})
    assert service.list_receipts(db, {**USER, "sub": "2"})["total"] == 0
    order.order_type = "production"
    order.internal_received = order.total_amount
    invoice_link.preflight(db, order, 1)
    with pytest.raises(ValueError, match="补登记回款"):
        invoice_link.save_draft(db, order, ReceiptDraft(amount="25"), 1)
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).one().id == row.id


def test_void_releases_balance_preserves_evidence(db, order):
    row, _ = register(db, order)
    service._void(db, row, "not sent", 1); db.commit()
    assert Decimal(service.order_balance(db, order)["remaining_amount"]) == Decimal("4860")
    assert row.attachment_ids and db.query(Receipt).count() == 1


def test_same_amount_candidate_is_not_auto_bound(db, order, monkeypatch):
    row, _ = register(db, order); row.sync_status = "uncertain"; db.commit()
    data = {"cash_collection_id": "99", "order_id": "2001", "currency": "USD", "amount": "500",
            "collection_date": "2026-09-17", "cash_collection_no": "manual-other", "collect_status": 1}
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [data])
    assert len(reconcile_financial(db, row, 1)) == 1 and row.xiaoman_receipt_id is None
    with pytest.raises(ValueError):
        resolve_financial(db, row, Resolution(resolution="confirm_not_created", reason="checked"), 1)


def test_order_identity_frozen_after_receipt(db, order):
    register(db, order)
    with pytest.raises(ValueError, match="客户"):
        invoice_link.guard_edit(db, order, SimpleNamespace(customer_id="other", currency="USD", order_type="stock"))


def test_beijing_receipt_number_across_utc_midnight(db, order, monkeypatch):
    # The business clock is injected, not the host timezone/date.
    monkeypatch.setattr(service, "beijing_now", lambda: datetime(2026, 9, 18, 0, 1))
    row, _ = register(db, order)
    assert row.receipt_no.startswith("HK20260918-")


def test_stock_concurrent_claim_and_expired_initial_push_require_review(db, order):
    order.xiaoman_order_id = None; order.sync_status = "not_synced"
    invoice_link.save_draft(db, order, ReceiptDraft(**fields(db).model_dump(exclude={"bank_charge"})), 1, new=True)
    db.commit()
    token = invoice_link.arm(db, order, 1); db.commit()
    with pytest.raises(ValueError, match="重复"):
        invoice_link.arm(db, order, 1)
    intent = invoice_link.get_intent(db, order.id)
    intent.lease_until = beijing_now() - timedelta(seconds=1); db.commit()
    invoice_link.recover_expired(db); db.refresh(order)
    assert order.sync_status == "sync_uncertain" and intent.status == "armed"
    with pytest.raises(ValueError, match="失效"):
        invoice_link.ensure_attempt(db, order, token)


def test_stock_partial_failure_can_repair_lines_but_keeps_amount_floor(db, order):
    invoice_link.save_draft(db, order, ReceiptDraft(**fields(db, "600").model_dump(exclude={"bank_charge"})), 1, new=True)
    db.commit(); token = invoice_link.arm(db, order, 1)
    order.sync_status = "sync_failed"
    invoice_link.finish_attempt(db, order, token); db.commit()
    body = SimpleNamespace(customer_id=order.customer_id, currency=order.currency, order_type="stock")
    assert invoice_link.guard_edit(db, order, body) == Decimal("600")


def test_remote_only_history_freezes_identity_and_amount(db, order, monkeypatch):
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [
        {"cash_collection_id": "900", "amount": "700", "currency": "USD", "collect_status": 1}])
    body = SimpleNamespace(customer_id=order.customer_id, currency=order.currency, order_type="stock")
    assert invoice_link.guard_edit(db, order, body) == Decimal("700")
    body.currency = "EUR"
    with pytest.raises(ValueError, match="币种"):
        invoice_link.guard_edit(db, order, body)


def test_manual_cannot_reuse_automatic_intent_proof(db, order):
    draft = ReceiptDraft(**fields(db).model_dump(exclude={"bank_charge"}))
    invoice_link.save_draft(db, order, draft, 1, new=True); db.commit()
    body = ReceiptCreate(**draft.model_dump(), invoice_id=order.id, request_key="different-payment-key",
                         balance_version=service.order_balance(db, order)["version"])
    with pytest.raises(ValueError, match="自动回款"):
        create_financial(db, body, USER)
    db.rollback()
    assert db.query(Receipt).count() == 0


def test_delegate_cannot_list_other_salespersons_receipts(db, order):
    from app.auth.models import ArkUser
    from app.invoice.models import InvoiceDelegateGrant
    register(db, order)
    order.created_by = 2
    if not db.get(ArkUser, 1):
        db.add(ArkUser(id=1, username="receipt-owner", real_name="Test owner", password_hash="x", is_active=True))
    db.add(InvoiceDelegateGrant(sales_user_id=1, delegate_user_id=2, created_by=1)); db.commit()
    assert service.list_receipts(db, {**USER, "sub": "2"})["total"] == 0
    db.get(ArkUser, 1).is_active = False; db.commit()
    assert service.list_receipts(db, {**USER, "sub": "2"})["total"] == 0


def test_old_success_cannot_overwrite_new_attempt(db, order, monkeypatch):
    row, _ = register(db, order)
    def old_sender(db, row, snapshot, fence):
        fence({"order_id": row.xiaoman_order_id, **remote.amount_fields(row)})
        row.sync_status, row.attempt_token = "uncertain", "replaced-token"
        db.commit()
        return {"cash_collection_id": "99", "cash_collection_no": "HK99"}
    monkeypatch.setattr(remote, "push", old_sender)
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "uncertain" and row.xiaoman_receipt_id is None


def api_client(db, user):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.auth.dependencies import get_current_user
    from app.core.database import get_db
    from app.receipt.router import router
    from app.invoice.router import router as invoice_router
    app = FastAPI()
    app.include_router(router, prefix="/api/receipts")
    app.include_router(invoice_router, prefix="/api/invoice")
    # These remain scoped subapplication tests with a stubbed token identity.
    # Current DB action/scope checks need real roles; each request owns a fresh
    # Session just as get_db does, never the caller's already-read fixture Session.
    from sqlalchemy import delete, select
    from sqlalchemy.orm import Session
    from app.auth.models import ArkUser, ArkRole, ArkPermission, ArkUserRole, ArkRolePermission
    assert not db.new and not db.dirty and not db.deleted
    db.rollback()
    from app.portal.models import AuthorityBarrier
    AuthorityBarrier.__table__.create(db.get_bind(), checkfirst=True)
    if db.get(AuthorityBarrier, "authority") is None:
        db.add(AuthorityBarrier(code="authority", version=1))
    actor = int(user["sub"])
    account = db.get(ArkUser, actor)
    if account is None:
        account = ArkUser(id=actor, username="receipt-api-" + str(actor), real_name="Owned fixture",
            password_hash="test-only-no-password-login", is_active=True)
        db.add(account)
    role = ArkRole(name="receipt-api-" + uuid4().hex, label="Owned test authorization")
    db.add(role); db.flush()
    db.execute(delete(ArkUserRole).where(ArkUserRole.user_id == actor))
    db.add(ArkUserRole(user_id=actor, role_id=role.id))
    for code in user.get("permissions", []):
        permission = db.scalar(select(ArkPermission).where(ArkPermission.code == code))
        if permission is None:
            module, action = code.split(":")
            permission = ArkPermission(code=code, module=module, action=action, label=code,
                kind="data" if action.endswith("_all") else "action", is_legacy=False, sort=1)
            db.add(permission); db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=permission.id))
    db.commit()
    engine = db.get_bind()
    def request_db():
        with Session(engine) as request_session:
            yield request_session
    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_routes_scope_permissions_private_image_and_creation(db, order):
    screenshot = proof(db)
    data = ReceiptCreate(amount="500", collection_date="2026-09-17", payment_type="T/T", attachment_ids=[screenshot],
        invoice_id=order.id, request_key="api-receipt-create-test", balance_version=service.order_balance(db, order)["version"])
    with api_client(db, USER) as client:
        result = client.post("/api/receipts", json=data.model_dump(mode="json"))
        assert result.status_code == 200, result.text
        identity = result.json()["data"]["id"]
        assert client.post("/api/receipts", json=data.model_dump(mode="json")).json()["data"]["id"] == identity
        image = client.get(f"/api/receipts/attachments/{screenshot}")
        assert image.status_code == 200 and image.headers["cache-control"] == "private, no-store"
    with api_client(db, {**USER, "sub": "2"}) as client:
        assert client.get(f"/api/receipts/{identity}").status_code == 404
        assert client.get(f"/api/receipts/attachments/{screenshot}").status_code == 404
        assert client.get("/api/receipts").json()["data"]["total"] == 0
    with api_client(db, {**USER, "permissions": ["receipt:read_all"]}) as client:
        assert client.get("/api/receipts").status_code == 403
    with api_client(db, {**USER, "permissions": ["receipt:read"]}) as client:
        assert client.post("/api/receipts", json=data.model_dump(mode="json")).status_code == 403


@pytest.mark.parametrize("kind", ["stock", "production"])
def test_router_gates_incomplete_payment_before_inventory_or_remote_side_effect(db, order, monkeypatch, kind):
    order.order_type = kind
    invoice_link.save_draft(db, order, ReceiptDraft(amount="1"), 1, new=True)
    db.commit()
    from app.invoice import router
    monkeypatch.setattr(router.semifinished_invoice_service, "prepare_invoice_sync", lambda *a: pytest.fail("inventory touched"))
    monkeypatch.setattr(router.xiaoman_service, "sync_invoice", lambda *a, **k: pytest.fail("remote touched"))
    from app.invoice import order_sync_execution
    def current(db, identity, user, *, queue_id, queue_token, follow_outbound):
        assert queue_id and queue_token
        try:invoice_link.preflight(db, db.get(Invoice, identity), int(user.get('id') or user['sub']))
        except ValueError as error:raise HTTPException(409,str(error)) from error
        pytest.fail('Incomplete receipt passed the current command boundary')
    monkeypatch.setattr(order_sync_execution,'run',current)
    with api_client(db, {**USER, "permissions": ["invoice:sync"]}) as client:
        response = client.post(f"/api/invoice/invoices/{order.id}/sync")
        assert response.status_code == 409 and "回款日期" in response.json()["detail"]


@pytest.mark.parametrize("finalize_failure", [False, True])
@pytest.mark.parametrize("kind", ["stock", "production"])
def test_router_only_complete_success_marks_ready(db, order, monkeypatch, finalize_failure, kind):
    order.order_type = kind
    from app.invoice import router
    order.xiaoman_order_id = None; order.sync_status = "not_synced"
    invoice_link.save_draft(db, order, ReceiptDraft(**fields(db).model_dump(exclude={"bank_charge"})), 1, new=True)
    db.commit()
    from app.invoice import order_sync_execution
    def push(db, identity, user, *, queue_id, queue_token, follow_outbound):
        assert queue_id and queue_token
        invoice=db.get(Invoice,identity)
        token=invoice_link.arm(db,invoice,int(user.get('id') or user['sub']))
        db.commit()
        invoice_link.ensure_attempt(db, invoice, token)
        invoice.xiaoman_order_id, invoice.sync_status = "2001", "synced"
        db.commit()
        if not finalize_failure:invoice_link.mark_success(db,invoice,token)
        invoice_link.finish_attempt(db,invoice,token)
        db.commit()
        return {"ok": not finalize_failure}
    monkeypatch.setattr(order_sync_execution, "run", push)
    if finalize_failure:
        def fail(*args): raise RuntimeError("test finalize failed")
        monkeypatch.setattr(router.semifinished_invoice_service, "finalize_invoice_sync", fail)
    with api_client(db, {**USER, "permissions": ["invoice:sync"]}) as client:
        response = client.post(f"/api/invoice/invoices/{order.id}/sync")
    assert response.status_code == 200, response.text
    # The HTTP request committed in its own Session. The following worker must
    # start a new read snapshot instead of using the fixture's old invoice.
    db.rollback(); db.expire_all()
    intent = invoice_link.get_intent(db, order.id)
    assert intent.status == ("armed" if finalize_failure else "ready")
    assert intent.attempt_token is None
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == (0 if finalize_failure else 1)


def test_readback_unknown_and_mismatch_never_resend_or_release(db, order, monkeypatch):
    row, _ = register(db, order)
    def unavailable(*a): raise okki_client.OkkiApiError("read unavailable")
    monkeypatch.setattr(remote, "receipt_info", unavailable)
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "synced" and row.xiaoman_receipt_id == "701" and row.collect_status is None
    assert "核验" in row.last_error
    with pytest.raises(ValueError): retry_financial(db, row, 1)
    data = {"cash_collection_id": "701", "cash_collection_no": "TEST-HK", "order_id": "2001",
            "currency": "USD", "amount": "500", "collection_date": "2026-09-16", "collect_status": 0}
    monkeypatch.setattr(remote, "receipt_info", lambda *a: data)
    sync_service.refresh_accepted(db, row.id); db.refresh(row)
    assert row.sync_status == "uncertain" and row.xiaoman_receipt_id == "701"
    with pytest.raises(ValueError, match="冻结"):
        balance.calculate(db, order, {"rows": [data]})
    with pytest.raises(ValueError, match="已取得"):
        resolve_financial(db, row, Resolution(resolution="confirm_not_created", reason="test"), 1)


def test_invoice_only_reader_cannot_fetch_manual_receipt_proof(db, order):
    row, _ = register(db, order)
    with api_client(db, {**USER, "permissions": ["invoice:read", "invoice:read_all"]}) as client:
        assert client.get(f"/api/receipts/attachments/{row.attachment_ids[0]}").status_code == 404


def test_identical_concurrent_request_replays_after_write_lock(db, order, monkeypatch):
    body = ReceiptCreate(**fields(db).model_dump(), invoice_id=order.id, request_key="concurrent-replay-test",
        balance_version=service.order_balance(db, order)["version"])
    def another_request_commits(db, invoice):
        import hashlib
        fingerprint = hashlib.sha256(body.model_dump_json(exclude={"balance_version"}).encode()).hexdigest()
        service.new_row(db, invoice, body, 1, body.request_key, fingerprint)
        db.commit()
        return {"rows": [], "exchange_rate": 725, "invoice_binding": remote.invoice_binding(invoice)}
    monkeypatch.setattr(remote, "order_snapshot", another_request_commits)
    row = create_financial(db, body, USER); db.commit()
    assert row.request_key == body.request_key and db.query(Receipt).count() == 1


def test_old_invoice_attempt_cannot_finish_or_release_new_claim(db, order):
    invoice_link.save_draft(db, order, ReceiptDraft(**fields(db).model_dump()), 1, new=True)
    token = invoice_link.arm(db, order, 1)
    intent = invoice_link.get_intent(db, order.id)
    assert intent.status == "armed"
    result = invoice_link.mark_success(db, order, "old-attempt")
    assert result["receipt_generation_status"] == "waiting_recovery" and intent.status == "armed"
    order.xiaoman_order_id = None
    invoice_link.release_rejected(db, order, "old-attempt")
    assert intent.status == "armed" and intent.attempt_token == token


@pytest.mark.parametrize("amount,charge", [("367.87", "17.52"), ("100.00", "4.76")])
def test_automatic_receipt_allocates_fee_proportionally(db, order, amount, charge):
    order.total_amount = Decimal("367.87")
    order.surcharge_amount = Decimal("17.52")
    draft = ReceiptDraft(**fields(db, amount).model_dump(exclude={"bank_charge"}))
    invoice_link.save_draft(db, order, draft, 1, new=True)
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    row = db.query(Receipt).one()
    assert row.amount == Decimal(amount)
    assert row.bank_charge == Decimal(charge)


def test_proportional_allocation_final_rounding():
    from app.receipt.fees import proportional
    total, fee = Decimal("3.00"), Decimal("0.01")
    registered, charged, charges = Decimal("0"), Decimal("0"), []
    for _ in range(3):
        charge = proportional(total, fee, Decimal("1"), registered, charged)
        charges.append(charge); registered += Decimal("1"); charged += charge
    assert charges == [Decimal("0"), Decimal("0"), Decimal("0.01")]
    assert charged == fee


def test_fee_allocation_deduplicates_remote_and_local(db, order, monkeypatch):
    from app.receipt import fees
    order.total_amount = Decimal("367.87"); order.surcharge_amount = Decimal("17.52"); db.commit()
    first, _ = register(db, order, "100")
    first.bank_charge = Decimal("4.76")
    first.xiaoman_receipt_id = "701"; first.sync_status = "synced"; db.commit()
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [dict(cash_collection_id="701", amount="95.24")])
    monkeypatch.setattr(remote, "receipt_info", lambda *a: dict(order_id="2001", currency="USD", amount="95.24",
                                                              bank_charge="0", real_amount="95.24"))
    assert fees.allocate(db, order, Decimal("267.87")) == Decimal("12.76")
    first.sync_status = "uncertain"; db.commit()
    with pytest.raises(ValueError, match="待核对"):
        fees.allocate(db, order, Decimal("267.87"))


def test_explicit_manual_fee_is_preserved(db, order):
    order.surcharge_amount = Decimal("17.52"); db.commit()
    data = ReceiptCreate(**fields(db, "100").model_copy(update={"bank_charge": Decimal("1.23")}).model_dump(),
        invoice_id=order.id, request_key="explicit_fee_request_001", balance_version=service.order_balance(db, order)["version"])
    row = create_financial(db, data, USER)
    assert row.bank_charge == Decimal("1.23")


def test_fee_allocation_rejects_inconsistent_net(db, order, monkeypatch):
    from app.receipt import fees
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [dict(cash_collection_id="701", amount="500")])
    monkeypatch.setattr(remote, "receipt_info", lambda *a: dict(order_id="2001", currency="USD", amount="500",
                                                              bank_charge="2", real_amount="500"))
    with pytest.raises(ValueError, match="实到账"):
        fees.allocate(db, order, Decimal("100"))


def test_old_failed_auto_retry_allocates_without_duplicate(db, order):
    order.total_amount = Decimal("367.87"); order.surcharge_amount = Decimal("17.52"); db.commit()
    row, _ = register(db, order, "367.87")
    row.source = "auto"; row.bank_charge = Decimal("0"); row.sync_status = "failed"; db.commit()
    retry_financial(db, row, 1); db.commit()
    assert row.bank_charge == Decimal("17.52") and row.sync_status == "pending"
    assert db.query(Receipt).count() == 1


def test_old_pending_auto_never_sends_zero_fee(db, order, monkeypatch):
    order.surcharge_amount = Decimal("17.52"); db.commit()
    row, _ = register(db, order)
    row.source = "auto"; row.bank_charge = Decimal("0"); db.commit()
    monkeypatch.setattr(remote, "push", lambda *a: pytest.fail("must not POST old zero fee"))
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "failed" and row.xiaoman_receipt_id is None


@pytest.mark.parametrize("fee", ["NaN", "-1", "bad"])
def test_invalid_remote_fee_freezes_accepted_receipt(db, order, monkeypatch, fee):
    row, _ = register(db, order)
    monkeypatch.setattr(remote, "receipt_info", lambda *a: dict(order_id="2001", currency="USD", amount="500",
        collection_date="2026-09-17", cash_collection_id="701", bank_charge=fee, real_amount="500", collect_status=1))
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "uncertain" and row.xiaoman_receipt_id == "701"
    with pytest.raises(ValueError): retry_financial(db, row, 1)


@pytest.mark.parametrize("status", ["pending", "failed", "syncing", "uncertain"])
def test_pending_receipt_freezes_fee_basis(db, order, status):
    row, _ = register(db, order)
    row.sync_status = status; db.commit()
    previous = (order.total_amount, order.surcharge_amount)
    invoice_link.guard_fee_basis(db, order, previous)
    order.total_amount += Decimal("10"); order.surcharge_amount += Decimal("10")
    with pytest.raises(ValueError, match="总额或手续费"):
        invoice_link.guard_fee_basis(db, order, previous)


@pytest.mark.parametrize("value", [None, "", 0, "0.00"])
def test_empty_manual_fee_is_zero(db, order, value):
    order.surcharge_amount = Decimal("17.52"); db.commit()
    data = fields(db, "100").model_dump(); data["bank_charge"] = value
    body = ReceiptCreate(**data, invoice_id=order.id, request_key="empty_fee_request_001",
                         balance_version=service.order_balance(db, order)["version"])
    row = create_financial(db, body, USER)
    assert row.bank_charge == Decimal("0")


@pytest.mark.parametrize("permissions,expected", [(["receipt:read"], 0),
    (["receipt:read", "invoice:read_all"], 0), (["receipt:admin"], 0),
    (["receipt:read", "receipt:read_all"], 1)])
def test_receipt_scope_covers_all_read_endpoints(db, order, permissions, expected):
    from app.auth.models import ArkUser
    from app.invoice.models import InvoiceDelegateGrant
    row, _ = register(db, order)
    order.created_by = 2
    if not db.get(ArkUser, 1):
        db.add(ArkUser(id=1, username="scope-owner", real_name="Owner", password_hash="x", is_active=True))
    db.add(InvoiceDelegateGrant(sales_user_id=1, delegate_user_id=2, created_by=1))
    # A converted automatic intent must not grant invoice-scope access to receipt proof.
    db.add(ReceiptIntent(invoice_id=order.id, status="converted", eligible=1, created_by=2,
                         receipt_id=row.id, attachment_ids=row.attachment_ids))
    db.commit()
    user = {"sub": "2", "roles": [], "permissions": permissions + ["invoice:read"]}
    with api_client(db, user) as client:
        assert client.get("/api/receipts").json()["data"]["total"] == expected
        assert client.get("/api/receipts/order-options").json()["data"]["total"] == expected
        code = 200 if expected else 404
        assert client.get(f"/api/receipts/{row.id}").status_code == code
        assert client.get(f"/api/receipts/order-balance/{order.id}").status_code == code
        assert client.get(f"/api/receipts/attachments/{row.attachment_ids[0]}").status_code == code


def test_order_owner_sees_receipt_created_by_someone_else(db, order):
    row, _ = register(db, order)
    order.created_by = 2; row.created_by = 2; db.commit()
    assert service.list_receipts(db, USER)["total"] == 1
    assert service.get(db, row.id, USER)[0].id == row.id


@pytest.mark.parametrize("permissions", [["invoice:read"], ["invoice:read", "receipt:read_all"]])
def test_bound_receipt_proof_requires_receipt_action_permission(db, order, permissions):
    row, _ = register(db, order)
    db.add(ReceiptIntent(invoice_id=order.id, status="converted", eligible=1, created_by=1,
                         receipt_id=row.id, attachment_ids=row.attachment_ids)); db.commit()
    with api_client(db, {**USER, "permissions": permissions}) as client:
        assert client.get(f"/api/receipts/attachments/{row.attachment_ids[0]}").status_code == 404


def test_all_receipts_permission_does_not_grant_write(db, order):
    row, _ = register(db, order)
    user = {"sub": "2", "roles": [], "permissions": ["receipt:read", "receipt:read_all"]}
    with api_client(db, user) as client:
        assert client.get(f"/api/receipts/{row.id}").status_code == 200
        assert client.post(f"/api/receipts/{row.id}/retry").status_code == 403
        assert client.post(f"/api/receipts/{row.id}/void", json={"reason": "test"}).status_code == 403


@pytest.mark.parametrize("kind", ["stock", "production", "presale"])
@pytest.mark.parametrize("amount", [None, "0", "0.00"])
def test_zero_payment_sync_skips_generation_but_keeps_attempt_fence(db, order, kind, amount):
    order.order_type = kind
    invoice_link.save_draft(db, order, ReceiptDraft(amount=amount), 1, new=True)
    db.commit()
    token = invoice_link.arm(db, order, 1)
    db.commit()
    intent = invoice_link.get_intent(db, order.id)
    assert token and intent.status == "draft"
    with pytest.raises(ValueError, match="重复提交"):
        invoice_link.arm(db, order, 1)
    invoice_link.ensure_attempt(db, order, token)
    assert invoice_link.mark_success(db, order, token)["receipt_generation_status"] == "draft"
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 0
    assert intent.attempt_token is None
    assert not intent.eligible
    with pytest.raises(ValueError, match="补登记回款"):
        invoice_link.save_draft(db, order, ReceiptDraft(amount="100"), 1)


@pytest.mark.parametrize("new_invoice", [False, True])
def test_no_receipt_draft_can_sync_and_register_payment_later_once(db, order, new_invoice):
    if new_invoice:
        invoice_link.save_draft(db, order, ReceiptDraft(amount="0"), 1, new=True)
        db.commit()
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 0
    row, body = register(db, order)
    assert row.amount == Decimal("500") and row.source == "manual"
    assert create_financial(db, body, USER).id == row.id
    token = invoice_link.arm(db, order, 1)
    invoice_link.mark_success(db, order, token)
    invoice_link.finish_attempt(db, order, token)
    db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 1


@pytest.mark.parametrize("amount", ["-1", "NaN", "Infinity", "0.001"])
def test_optional_draft_still_rejects_invalid_amount(amount):
    with pytest.raises(ValidationError):
        ReceiptDraft(amount=amount)


def test_receipt_draft_defaults_to_zero():
    assert ReceiptDraft().amount == Decimal("0")


@pytest.mark.parametrize("outcome", ["rejected", "uncertain", "expired", "stale"])
def test_zero_payment_only_complete_current_success_closes_enrollment(db, order, outcome):
    invoice_link.save_draft(db, order, ReceiptDraft(amount="0"), 1, new=True)
    db.commit()
    token = invoice_link.arm(db, order, 1)
    intent = invoice_link.get_intent(db, order.id)
    if outcome == "expired":
        intent.lease_until = beijing_now() - timedelta(seconds=1)
        assert invoice_link.mark_success(db, order, token)["receipt_generation_status"] == "waiting_recovery"
    elif outcome == "stale":
        assert invoice_link.mark_success(db, order, "other-token")["receipt_generation_status"] == "waiting_recovery"
    else:
        order.sync_status = "sync_uncertain" if outcome == "uncertain" else "sync_failed"
        invoice_link.release_rejected(db, order, token)
    assert intent.eligible
    assert intent.status == "draft"
    assert db.query(Receipt).count() == 0
