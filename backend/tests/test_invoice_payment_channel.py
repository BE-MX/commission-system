"""Payment/channel save contract; all persistence uses isolated SQLite."""
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.invoice import product_service, service
from app.invoice.models import Invoice
from app.invoice.schemas import InvoiceCreate, InvoiceUpdate


def payload(method=None, channel=None):
    return InvoiceCreate(invoice_no="CHANNEL-TEST", order_type="stock", customer_id="101",
        customer_name="Test", invoice_date="2026-11-04", internal_payment_method=method,
        express_channel=channel, alibaba_order_no="00123456789012345", inspection_requirement="single", items=[])


@pytest.mark.parametrize("method,channel,message", [
    ("大莱莎信保（便捷发货）", "DHL普货", "只能选择快递渠道：DHL9610、FEDEX9610、其他快递"),
    ("小莱莎信保（便捷发货）", "FEDEX", "只能选择快递渠道"),
    ("新莱莎信保（便捷发货）", None, "须选择快递渠道"),
    ("新莱莎信保（便捷发货）", "DHL报关", "只能选择快递渠道"),
    ("PayPal", "FEDEX9610", "只能选择快递渠道：DHL普货、FEDEX普货、顺丰、自提、货代/海运、DHL9610、其他快递"),
    ("PayPal", "自定义9610渠道", "只能选择快递渠道"),
    ("TT", "DHL9610", "只能选择快递渠道"),
    ("TT", "DHL报关", "只能选择快递渠道"),
    ("微信", "FEDEX报关", "只能选择快递渠道"),
    ("大莱莎信保（报关）", "FEDEX9610", "只能选择快递渠道：DHL报关、FEDEX报关、其他快递"),
    ("大莱莎信保（报关）", "DHL普货", "只能选择快递渠道"),
    ("对公转账（莱莎）", "顺丰", "只能选择快递渠道"),
    ("对公转账（旭和）", "自提", "只能选择快递渠道"),
    ("小莱莎信保（报关）", "货代/海运", "只能选择快递渠道"),
    (None, "FEDEX9610", "须配合付款方式「信保便捷发货」"),
    (None, "DHL9610", "须配合付款方式「信保便捷发货」或「PayPal」"),
    (None, "DHL报关", "须配合付款方式「信保报关 / 对公转账」"),
    ("自定义方式", "FEDEX报关", "须配合付款方式"),
])
@pytest.mark.parametrize("operation", ["create", "update", "local_create", "local_update"])
def test_mismatch_rejected_before_database_or_route_writes(method, channel, message, operation):
    db = Mock()
    body = payload(method, channel)
    if operation.startswith("local"):
        body.transaction_route = "local"
    with pytest.raises(ValueError, match=message):
        if operation.endswith("create"):
            service.create_invoice(db, body, 1)
        else:
            invoice = Invoice(id=1, transaction_mode="local" if operation.startswith("local") else "legacy")
            service.update_invoice(db, invoice, InvoiceUpdate(**body.model_dump()), 1)
    assert db.mock_calls == []


@pytest.mark.parametrize("method,channel", [
    ("大莱莎信保（便捷发货）", "DHL9610"),
    ("小莱莎信保（便捷发货）", "FEDEX9610"),
    ("新莱莎信保（便捷发货）", "其他快递"),
    ("自定义便捷发货方式", "自定义9610渠道"),
    ("PayPal", "DHL普货"), ("TT", "FEDEX普货"), ("支付宝", "自提"), ("微信", "货代/海运"),
    (None, None), ("现金", "顺丰"), ("PayPal", "其他快递"),
    ("大莱莎信保（报关）", "其他快递"), ("大莱莎信保（报关）", "DHL报关"),
    ("对公转账（莱莎）", "FEDEX报关"), ("对公转账（旭和）", "DHL报关"),
    ("TT", "DHL"), ("PayPal", "FEDEX"),
    (None, "DHL普货"), (None, "Customer courier"), ("自定义方式", "顺丰"),
    (None, "DHL 报关"), ("大莱莎信保（报关）", "DHL 报关"),
])
def test_matching_pair_can_create_and_edit(db, monkeypatch, method, channel):
    monkeypatch.setattr(product_service, "valid_okki_product_skus", lambda db, pairs: pairs)
    body = payload(method, channel)
    invoice = service.create_invoice(db, body, 1)
    db.commit()
    # Exercise update to a different valid pair as well as create.
    update = InvoiceUpdate(**body.model_dump())
    update.internal_payment_method = "小莱莎信保（便捷发货）"
    update.express_channel = "FEDEX9610"
    service.update_invoice(db, invoice, update, 1)
    db.commit()
    db.refresh(invoice)
    assert invoice.express_channel == "FEDEX9610"
    assert "便捷发货" in invoice.internal_payment_method


@pytest.mark.parametrize("operation", ["create", "update"])
def test_paypal_dhl9610_persists_bill_number_without_alibaba_order(db, monkeypatch, operation):
    monkeypatch.setattr(product_service, "valid_okki_product_skus", lambda db, pairs: pairs)
    body = InvoiceCreate(**{**payload("PayPal", "DHL9610").model_dump(),
                            "alibaba_order_no": None, "paypal_invoice_no": " INV2-0007-ABCD "})
    if operation == "create":
        invoice = service.create_invoice(db, body, 1)
    else:
        invoice = service.create_invoice(db, payload("TT", "DHL普货"), 1)
        db.commit()
        service.update_invoice(db, invoice, InvoiceUpdate(**body.model_dump()), 1)
    db.commit()
    db.refresh(invoice)
    assert (invoice.internal_payment_method, invoice.express_channel, invoice.alibaba_order_no) == ("PayPal", "DHL9610", None)
    assert service.serialize_detail(invoice)["paypal_invoice_no"] == "INV2-0007-ABCD"


@pytest.mark.parametrize("operation", ["create", "update", "local"])
def test_paypal_dhl9610_requires_its_own_bill_number(operation):
    from app.invoice import commerce_service

    db = Mock()
    body = payload("PayPal", "DHL9610")
    with pytest.raises(ValueError, match="请填写PayPal账单号"):
        if operation == "create":
            service.create_invoice(db, body, 1)
        elif operation == "update":
            service.update_invoice(db, Invoice(id=1), InvoiceUpdate(**body.model_dump()), 1)
        else:
            commerce_service._apply_draft(db, Invoice(), body, {"sub": "1"})
    assert db.mock_calls == []


def test_paypal_bill_number_validation_preserves_text():
    fields = payload("PayPal", "DHL9610").model_dump()
    for invalid in [12345, "a" * 65]:
        with pytest.raises(ValidationError, match="PayPal账单号"):
            InvoiceCreate(**{**fields, "paypal_invoice_no": invalid})
    assert InvoiceCreate(**{**fields, "paypal_invoice_no": " 0007 "}).paypal_invoice_no == "0007"


def test_paypal_bill_number_participates_in_version_only_when_recorded(monkeypatch):
    from app.invoice import linked_sync_service

    invoice = Invoice(internal_payment_method="PayPal", express_channel="DHL9610")
    with monkeypatch.context() as previous:
        previous.setattr(service, "_HEADER_FIELDS", tuple(
            field for field in service._HEADER_FIELDS if field != "paypal_invoice_no"))
        historical_version = linked_sync_service.edit_version(invoice)
    assert linked_sync_service.edit_version(invoice) == historical_version
    invoice.paypal_invoice_no = "INV2-0007-ABCD"
    assert linked_sync_service.edit_version(invoice) != historical_version


def test_invalid_edit_preserves_saved_order(db, monkeypatch):
    monkeypatch.setattr(product_service, "valid_okki_product_skus", lambda db, pairs: pairs)
    body = payload("TT", "DHL普货")
    invoice = service.create_invoice(db, body, 1)
    db.commit()
    update = InvoiceUpdate(**body.model_dump())
    update.express_channel = "DHL9610"
    with pytest.raises(ValueError, match="只能选择快递渠道"):
        service.update_invoice(db, invoice, update, 1)
    db.rollback()
    db.refresh(invoice)
    assert (invoice.internal_payment_method, invoice.express_channel) == ("TT", "DHL普货")


@pytest.mark.parametrize("method,channel", [("TT", "DHL9610"), ("便捷发货", "FEDEX普货")])
def test_save_api_returns_actionable_400_without_creating_order(db, method, channel):
    from fastapi import HTTPException
    from app.invoice.router import _write_invoice_or_400
    with pytest.raises(HTTPException) as error:
        _write_invoice_or_400(db, lambda: service.create_invoice(db, payload(method, channel), 1))
    assert error.value.status_code == 400
    assert "只能选择快递渠道" in error.value.detail
    assert db.query(Invoice).count() == 0
