from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from app.invoice_shipping import declaration_form
from app.invoice_shipping.declaration_defaults import fill, prefill_hs
from app.invoice_shipping.draft import _goods


def case(channel="DHL9610"):
    row = NS(product_id=123, sku_id=456, item_type="stock", product_name="Hair 18",
             product_display="Hair", quantity=2, total_price=Decimal("26.50"), length="18",
             net_weight_grams="100g", color="1B", curl=None, model=None, presale_archived=False)
    payment = "大莱莎信保（便捷发货）" if channel == "DHL9610" else "TT"
    invoice = NS(items=[row], currency="USD", express_channel=channel, internal_payment_method=payment,
                 invoice_no="INV-9", shipping_fee=Decimal("15.50"), paypal_invoice_no="PP", alibaba_order_no="A")
    data = dict(shipper={"company": "Example Ltd"}, recipient={"country": "US"}, express_channel=channel,
                currency="USD", weight_kg="1", items=[_goods(row)])
    product = dict(match=dict(product_id=123, sku_id=456), origin="CN", name_cn="示例",
                   hs_code="1234567890", extra=dict(gModel="示例|{length}", firstQty="99", model="确认|{length}",
                                                    qtyLegalFirst="99", goodsBrand="已确认"))
    profile = dict(channel=channel, confirm_dhl_defaults=True, shipper_company="Example Ltd", country="US", payment_method=payment,
                   extra=dict(tradeName="示例", ebpCode="无", freight="500", contrNo="old", tradeAreaCode="CAN"),
                   products=[product])
    return invoice, NS(request_data=data), NS(SHIPPING_DECLARATION_PROFILES=[profile]), profile, product


def run(invoice, shipment, settings):
    kind, adapter = declaration_form.route(shipment)
    form = declaration_form.default_form(invoice, shipment, adapter.fields(kind))
    issues = fill(invoice, shipment, form, settings)
    declaration_form.DeclarationForm.model_validate(form)
    return form, issues


def test_profile_fills_only_confirmed_values():
    invoice, shipment, settings, _, _ = case()
    draft = shipment.request_data
    prefill_hs(invoice, draft, settings)
    assert draft["items"][0]["hs_code"] == "1234567890"
    before = deepcopy(draft)
    form, issues = run(invoice, shipment, settings)
    assert not issues and draft == before
    assert form["order_no"] == "A"
    assert form["extra"]["freight"] == "15.50"
    assert form["extra"]["tradeName"] == "示例"
    assert form["items"][0]["extra"]["gModel"] == "示例|18"
    assert form["items"][0]["extra"]["firstQty"] == ""


@pytest.mark.parametrize("field", ["country", "shipper_company", "channel", "payment_method", "duplicate"])
def test_profile_scope(field):
    invoice, shipment, settings, profile, _ = case()
    if field == "duplicate":
        settings.SHIPPING_DECLARATION_PROFILES.append(profile)
    else:
        profile.pop(field)
    prefill_hs(invoice, shipment.request_data, settings)
    form, issues = run(invoice, shipment, settings)
    assert issues and not form["extra"]["tradeName"] and not form["items"][0]["hs_code"]


@pytest.mark.parametrize("field,value", [("quantity", 1), ("description", "Hair 2"), ("unit_price", "1"),
                                          ("weight_kg", "0.1"), ("origin", "DE"), ("hs_code", "1234567891")])
def test_conflicts_preserve_shipment(field, value):
    invoice, shipment, settings, _, _ = case()
    shipment.request_data["items"][0][field] = value
    prefill_hs(invoice, shipment.request_data, settings)
    form, issues = run(invoice, shipment, settings)
    assert issues[0]["item"] == 1 and not form["items"][0]["name_cn"]
    assert form["items"][0][field] == value and not form["extra"]["freight"]


@pytest.mark.parametrize("mode", ["duplicate", "reordered", "split", "archived"])
def test_incomplete_or_ambiguous_order(mode):
    invoice, shipment, settings, _, _ = case()
    row = deepcopy(invoice.items[0])
    row.sku_id = 789
    if mode != "duplicate":
        row.product_display = "Other"
    row.presale_archived = mode == "archived"
    invoice.items.append(row)
    if mode in ("duplicate", "reordered"):
        shipment.request_data["items"].insert(0, _goods(row))
    form, issues = run(invoice, shipment, settings)
    assert issues and not form["extra"]["freight"]
    if mode in ("duplicate", "reordered"):
        assert all(not line["name_cn"] for line in form["items"])


@pytest.mark.parametrize("custom", [False, True])
def test_full_spec_required(custom):
    invoice, shipment, settings, _, product = case()
    row = invoice.items[0]
    row.sku_id = None
    if custom:
        row.item_type = "custom"
    match = dict(product_name=row.product_name) if custom else dict(product_id=123)
    product["match"] = dict(match, length="18", color="1B", curl="", model="", net_weight_grams="100g")
    assert not run(invoice, shipment, settings)[1]
    row.length = "20"
    assert run(invoice, shipment, settings)[1]


def test_contract_and_country_opt_in_only():
    invoice, shipment, settings, profile, _ = case("DHL报关")
    extra = run(invoice, shipment, settings)[0]["extra"]
    assert not extra["contrNo"] and not extra["tradeAreaCode"]
    profile.update(contract_from_invoice=True, trade_country_from_destination=True)
    extra = run(invoice, shipment, settings)[0]["extra"]
    assert extra["contrNo"] == "INV-9" and extra["tradeAreaCode"] == "USA"


def test_paypal_and_zero_freight():
    invoice, shipment, settings, profile, _ = case()
    profile["payment_method"] = invoice.internal_payment_method = "PayPal"
    invoice.shipping_fee = Decimal("0")
    form, issues = run(invoice, shipment, settings)
    assert issues[0]["field"] == "order_no" and not form["extra"]["freight"]


def test_fedex_model_no_static_quantity_or_length_injection():
    invoice, shipment, settings, _, _ = case("FEDEX普货")
    form, issues = run(invoice, shipment, settings)
    extra = form["items"][0]["extra"]
    assert not issues and extra["model"] == "确认|18" and not extra["qtyLegalFirst"]
    invoice.items[0].length = "18|extra"
    form, issues = run(invoice, shipment, settings)
    assert issues and not form["items"][0]["extra"]["model"]


def test_duplicate_shipment_lines_cannot_reuse_one_invoice_item():
    invoice, shipment, settings, _, _ = case()
    lines = shipment.request_data["items"]
    lines.append(deepcopy(lines[0]))
    form, issues = run(invoice, shipment, settings)
    assert issues and all(not line["hs_code"] for line in form["items"])


def test_duplicate_product_profile_and_mismatched_sku():
    invoice, shipment, settings, profile, product = case()
    profile["products"].append(deepcopy(product))
    assert run(invoice, shipment, settings)[1]
    profile["products"].pop()
    invoice.items[0].sku_id += 1
    assert run(invoice, shipment, settings)[1]


def test_dhl_defaults_require_confirmation():
    invoice, shipment, settings, profile, _ = case()
    profile.pop("confirm_dhl_defaults")
    assert any("默认值" in issue["msg"] for issue in run(invoice, shipment, settings)[1])


def test_rounded_unit_price_cannot_change_declared_amount():
    invoice, shipment, settings, _, _ = case()
    row = invoice.items[0]
    row.quantity, row.total_price = 300, Decimal("100")
    shipment.request_data["items"] = [_goods(row)]
    form, issues = run(invoice, shipment, settings)
    assert issues and not form["items"][0]["hs_code"]
