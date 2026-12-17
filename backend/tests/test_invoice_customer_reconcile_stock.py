"""Bound stock orders with verified original receipts and incomplete local numbers."""
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.time import beijing_now
from app.invoice.models import Invoice, InvoiceCommerceEvent
from app.receipt.models import Receipt, ReceiptAttempt, ReceiptIntent
from app.shipping_inspection.models import ShippingInspection, ShippingInspectionPhoto
from tests.test_invoice_customer_reconcile import case, preview, confirm, token  # noqa: F401


def original_order(case):
    invoice = case.db.get(Invoice, case.invoice_id)
    invoice.xiaoman_order_no = None
    case.fake.order['name'] = invoice.invoice_no
    case.db.execute(text("ALTER TABLE lsordertest.okki_orders ADD COLUMN order_no VARCHAR(64)"))
    case.db.execute(text("ALTER TABLE lsordertest.okki_orders ADD COLUMN name VARCHAR(128)"))
    case.db.execute(text("UPDATE lsordertest.okki_orders SET order_no='ORDER-A', name='PI-SYNTHETIC'"))
    case.db.commit()


def verified_receipt(case):
    receipt = case.db.get(Receipt, case.receipt_id)
    receipt.lease_until = beijing_now() - timedelta(days=3)
    receipt.attempt_token = 'completed'
    case.db.add(ReceiptAttempt(token=receipt.attempt_token, receipt_id=receipt.id,
        remote_id=receipt.xiaoman_receipt_id, remote_no=receipt.xiaoman_receipt_no, handled_at=beijing_now()))
    case.db.commit()
    return receipt


@pytest.mark.parametrize('mirror_customer', ['82001', '82002'])
def test_stock_order_without_local_number_and_expired_verified_receipt(case, mirror_customer):
    original_order(case)
    receipt = verified_receipt(case)
    expiry = receipt.lease_until
    case.fake.cash['type'] = receipt.payment_type
    case.fake.cash.pop('payment_type', None)
    case.db.execute(text('UPDATE lsordertest.okki_orders SET company_id=:customer'), {'customer': mirror_customer})
    inspection = case.db.get(ShippingInspection, case.inspection_id)
    inspection.status = 'draft'
    inspection.edit_version += 1
    case.db.commit()
    before = [(p.id, p.item_id) for p in case.db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id)]
    response = preview(case)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['order_no'] == 'ORDER-A' and data['photos']['mode'] == 'recheck'
    assert receipt.customer_id == '82001'
    result = confirm(case, data['confirmation'])
    assert result.status_code == 200, result.text
    assert confirm(case, data['confirmation']).json()['data']['replayed']
    invoice = case.db.get(Invoice, case.invoice_id)
    assert invoice.xiaoman_order_no is None and invoice.xiaoman_order_id == '91001'
    assert invoice.customer_id == receipt.customer_id == case.db.query(ReceiptIntent).one().customer_id == '82002'
    assert receipt.lease_until == expiry and receipt.amount == 515 and receipt.bank_charge == 15
    assert receipt.attachment_ids == ['proof-a'] and receipt.xiaoman_receipt_id == '92001'
    assert inspection.customer_name == 'New customer' and inspection.status == 'draft'
    assert before == [(p.id, p.item_id) for p in case.db.query(ShippingInspectionPhoto).order_by(ShippingInspectionPhoto.id)]
    audit = case.db.query(InvoiceCommerceEvent).filter_by(action='customer_reconcile').one().payload
    assert audit['order_no'] == 'ORDER-A' and audit['order_no_source'] == 'mirror'


@pytest.mark.parametrize('change', ['missing', 'duplicate_number', 'duplicate_id', 'wrong_name',
                                    'wrong_live_name', 'changed_number', 'empty_number'])
def test_missing_number_requires_unique_consistent_order(case, change):
    original_order(case)
    if change == 'wrong_live_name':
        case.fake.order['name'] = 'Other order'
    elif change == 'changed_number':
        case.fake.order['order_no'] = 'OTHER'
    else:
        sql = {
            'missing': 'DELETE FROM lsordertest.okki_orders',
            'duplicate_number': "INSERT INTO lsordertest.okki_orders (order_id,order_no) VALUES ('91002','ORDER-A')",
            'duplicate_id': "INSERT INTO lsordertest.okki_orders (order_id,order_no) VALUES ('91001','OTHER')",
            'wrong_name': "UPDATE lsordertest.okki_orders SET name='Other order'",
            'empty_number': "UPDATE lsordertest.okki_orders SET order_no=' '",
        }
        case.db.execute(text(sql[change]))
        case.db.commit()
    assert preview(case).status_code == 409
    assert case.db.get(Invoice, case.invoice_id).customer_id == '82001'


def test_mirror_number_change_during_remote_read_invalidates_preview(case):
    original_order(case)
    def renumber():
        case.db.execute(text("UPDATE lsordertest.okki_orders SET order_no='ORDER-B'"))
        case.db.commit()
    case.fake.callback = renumber
    assert preview(case).status_code == 409
    assert not case.db.query(InvoiceCommerceEvent).count()


@pytest.mark.parametrize('change', ['active', 'sending', 'recovering', 'conflicting_attempt', 'unhandled'])
def test_expiry_does_not_release_unfinished_receipt(case, change):
    receipt = verified_receipt(case)
    if change == 'active':
        receipt.lease_until = beijing_now() + timedelta(minutes=5)
    elif change == 'sending':
        receipt.send_phase = 'sending'
    elif change == 'recovering':
        receipt.recovery_kind = 'verify'
    elif change == 'conflicting_attempt':
        case.db.get(ReceiptAttempt, 'completed').remote_id = '92002'
    else:
        case.db.get(ReceiptAttempt, 'completed').handled_at = None
    case.db.commit()
    assert preview(case).status_code == 409
    assert case.fake.gets == []


@pytest.mark.parametrize('value', ['cash', '', None])
def test_live_receipt_type_must_match_even_with_local_alias(case, value):
    case.fake.cash['payment_type'] = 'T/T'
    case.fake.cash['type'] = value
    assert preview(case).status_code == 409


def test_live_type_change_on_confirmation_is_rejected(case):
    case.fake.cash['type'] = 'T/T'
    saved = token(case)
    case.fake.cash['type'] = 'cash'
    assert confirm(case, saved).status_code == 409
    assert case.db.get(Receipt, case.receipt_id).customer_id == '82001'
