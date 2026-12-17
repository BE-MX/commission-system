"""Exercise the combined booking and declaration path through the actual HTTP routes."""
from decimal import Decimal

import pytest

from app.auth.models import ArkPermission, ArkRole, ArkUser
from app.core.config import get_settings
from app.finance.models import Currency
from app.invoice.models import Invoice
from app.invoice_shipping import carriers, declarations, dhl_declaration, fedex_declaration, fedex_hs
from app.invoice_shipping.declaration_types import Result
from app.invoice_shipping.models import Declaration, PrintJob, Shipment
from tests.test_invoice_declarations import post, read
from tests.test_invoice_shipping import draft, shipping  # noqa: F401


def setup_order(shipping, monkeypatch, channel="DHL普货"):
    client, sessions, *_ = shipping
    payment = "大莱莎信保（便捷发货）"
    with sessions() as db:
        invoice = db.get(Invoice, 10)
        invoice.express_channel = channel
        invoice.alibaba_order_no = "TEST-12345678"
        invoice.shipping_fee = Decimal("16")
        invoice.internal_payment_method = payment
        item = invoice.items[0]
        item.product_id, item.sku_id, item.length = 123, 456, "16"
        db.add(Currency(code="USD", name="USD", rate_to_cny=Decimal("7")))
        db.commit()
    extra = dict(gModel="0|0|人发|{length}", goodsBrand="无品牌", districtCode="37169",
                 model="0|2|人发", knockdownUnit="007", htsCode="6704200000")
    profile = dict(channel=channel, shipper_company="Exporter", country="US", payment_method=payment,
                   contract_from_invoice=True, trade_country_from_destination=True, confirm_dhl_defaults=True,
                   extra=dict(tradeName="样品公司", tradeCode="1234567890", tradeCoScc="1"*18,
                              ebpName="测试平台", ebpCode="无"),
                   products=[dict(match=dict(product_id=123, sku_id=456), origin="CN", name_cn="假发",
                                  hs_code="6704200000", extra=extra)])
    settings = get_settings()
    for key, value in dict(
        SHIPPING_FEDEX_ACCOUNT="000000001", DHL_DPS_CONSUMER_CODE="fixture", DHL_DPS_KEY="fixture",
        FEDEX_DECLARATION_APP_ID="fixture", FEDEX_DECLARATION_APP_SECRET="fixture",
        FEDEX_DECLARATION_APP_KEY="fixture", FEDEX_DECLARATION_SENDER="样品公司",
        FEDEX_DECLARATION_SHIPPER_SCC="9" * 18, DHL_DPS_C_ENABLED=True, DHL_DPS_D_ENABLED=True,
        DHL_DPS_9610_ENABLED=True, FEDEX_DECLARATION_ENABLED=True, SHIPPING_DECLARATION_PROFILES=[profile],
    ).items():
        monkeypatch.setattr(settings, key, value)
    submitted = []

    def submit(payload, settings):
        submitted.append(payload)
        with sessions() as db:
            assert db.query(Declaration).filter_by(status="submitting").count() == 1
            assert db.query(PrintJob).count() == 1
        return Result("pending", "已受理")

    def rules(settings, codes):
        assert codes == ["6704200000"]
        return {codes[0]: dict(
            hs_code=codes[0], name_cn="假发", restricted=False, unit1="035", unit1_name="千克",
            unit2="007", unit2_name="个", elements=[
                dict(label=label, required=True, options=[])
                for label in ("品牌类型", "出口享惠情况", "制作材料")])}

    original = carriers.create_shipment

    def create(name, data, settings):
        tracking, pdf = original(name, data, settings)
        return ("99" + tracking if name == "FEDEX" else tracking), pdf

    monkeypatch.setattr(carriers, "create_shipment", create)
    monkeypatch.setattr(dhl_declaration, "submit", submit)
    monkeypatch.setattr(fedex_declaration, "submit", submit)
    monkeypatch.setattr(fedex_hs, "lookup_many", rules)
    return client, submitted, profile


def book(client, body=None):
    response = client.post("/10", json=body or dict(draft(client), auto_declare=True))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["shipment"]["status"] == "created"
    return data["auto_declaration"]


@pytest.mark.parametrize("channel,kind", [
    ("DHL普货", "C"), ("DHL报关", "D"), ("DHL9610", "9610"), ("FEDEX普货", "C"),
])
def test_auto_submits_only_once_from_confirmed_booking(shipping, monkeypatch, channel, kind):
    client, submitted, _ = setup_order(shipping, monkeypatch, channel)
    assert client.get("/10").json()["data"]["auto_declare"]
    body = dict(draft(client), auto_declare=True)
    outcome = book(client, body)
    assert outcome["status"] == "pending", outcome
    view = read(client)
    assert outcome["shipment_id"] == view["shipment_id"]
    assert "自动提交" in view["events"][1]["message"]
    assert submitted[0]["kind"] == kind
    form = submitted[0]["form"]
    line = form["items"][0]
    assert line["hs_code"] == "6704200000" and line["quantity"] == 2
    assert form == view["form"]
    if channel == "FEDEX普货":
        assert line["extra"]["qtyLegalFirst"] == "0.04" and line["extra"]["qtyLegalSecond"] == "2"
    elif kind == "9610":
        assert form["order_no"] == "TEST-12345678" and Decimal(form["extra"]["freight"]) == 16
    elif kind == "D":
        assert form["extra"]["contrNo"] == "TEST-10" and form["extra"]["tradeAreaCode"] == "USA"
    assert client.post("/10", json=body).status_code == 409
    assert client.get("/10").json()["data"]["auto_declaration"] is None
    post(client, "submit", view, 409)
    assert len(submitted) == len(shipping[2]) == 1
    assert "auto_declare" not in shipping[2][0][1]


def test_missing_field_and_manual_continuation(shipping, monkeypatch):
    client, submitted, profile = setup_order(shipping, monkeypatch, "DHL报关")
    profile.pop("contract_from_invoice")
    outcome = book(client)
    view = read(client)
    assert not submitted and outcome["status"] == "needs_input"
    assert view["status"] == "draft" and view["issues"] == outcome["issues"]
    assert [issue["field"] for issue in view["issues"]] == ["contrNo"]
    view["form"]["extra"]["contrNo"] = "CONTRACT-10"
    saved = post(client, "save", view)
    assert saved["issues"] == []
    assert post(client, "submit", saved)["status"] == "pending"
    assert len(submitted) == 1


@pytest.mark.parametrize("problem", ["profile", "disabled", "rate", "price", "country", "invalid", "other"])
def test_incomplete_or_unsafe_stays_draft(shipping, monkeypatch, problem):
    client, submitted, profile = setup_order(shipping, monkeypatch)
    cfg = get_settings()
    if problem == "profile":
        cfg.SHIPPING_DECLARATION_PROFILES.clear()
    elif problem == "disabled":
        monkeypatch.setattr(cfg, "DHL_DPS_C_ENABLED", False)
    elif problem == "rate":
        with shipping[1]() as db:
            db.get(Currency, "USD").active = 0
            db.commit()
    elif problem == "invalid":
        profile["extra"]["tradeCode"] = "wrong"
    elif problem == "other":
        assert book(client, draft(client)) is None
    body = dict(draft(client), auto_declare=True)
    if problem == "price":
        body["items"][0]["unit_price"] = 7
    elif problem == "country":
        body["recipient"]["country"] = "GB"
    outcome = book(client, body)
    assert outcome["status"] == ("blocked" if problem == "disabled" else "needs_input"), outcome
    assert not submitted and read(client)["status"] == "draft"
    if problem in ("price", "country", "profile"):
        assert not shipping[2][0][1]["items"][0]["hs_code"]
    if problem == "other":
        assert any("分票" in item["msg"] for item in outcome["issues"])


def test_legacy_request_does_not_trigger_declaration(shipping, monkeypatch):
    client, submitted, _ = setup_order(shipping, monkeypatch)
    assert book(client, draft(client)) is None
    assert not submitted and read(client)["status"] == "new"


def test_manual_channel_cannot_force_submission(shipping, monkeypatch):
    client, submitted, _ = setup_order(shipping, monkeypatch, "FEDEX9610")
    assert not client.get("/10").json()["data"]["auto_declare"]
    assert client.post("/10", json=dict(draft(client), auto_declare=True)).status_code == 403
    assert not submitted and not shipping[2]


def test_revoked_permission_before_booking(shipping, monkeypatch):
    client, submitted, _ = setup_order(shipping, monkeypatch)
    body = dict(draft(client), auto_declare=True)
    with shipping[1]() as db:
        actor = db.get(ArkUser, 7)
        actor.roles = [ArkRole(name="shipping", label="Shipping", permissions=[
            ArkPermission(code=k, module=k.split(":")[0], action="write", label=k)
            for k in ("invoice:write", "invoice_shipping:write")])]
        db.commit()
    assert client.post("/10", json=body).status_code == 403
    assert not client.get("/10").json()["data"]["auto_declare"]
    assert not submitted and not shipping[2]
    assert book(client, draft(client)) is None
    assert len(shipping[2]) == 1


@pytest.mark.parametrize("failure", ["restricted", "missing", "unavailable", "race", "order_changed"])
def test_fedex_rules_and_revision_recheck(shipping, monkeypatch, failure):
    client, submitted, _ = setup_order(shipping, monkeypatch, "FEDEX普货")
    original = fedex_hs.lookup_many

    def lookup(settings, codes):
        rules = original(settings, codes)
        if failure == "restricted":
            rules[codes[0]]["restricted"] = True
        elif failure == "missing":
            return {}
        elif failure == "unavailable":
            raise fedex_hs.LookupFailure
        elif failure == "race":
            view = read(client)
            view["form"]["items"][0]["name_cn"] = "人工编辑"
            post(client, "save", view)
        elif failure == "order_changed":
            with shipping[1]() as db:
                db.get(Invoice, 10).invoice_no = "CHANGED"
                db.commit()
        return rules

    monkeypatch.setattr(fedex_hs, "lookup_many", lookup)
    outcome = book(client)
    assert not submitted
    if failure in ("race", "order_changed"):
        assert outcome["status"] == "unavailable"
        if failure == "race":
            assert read(client)["form"]["items"][0]["name_cn"] == "人工编辑"
    else:
        assert outcome["status"] == "needs_input" and read(client)["issues"]


@pytest.mark.parametrize("failure", ["rejected", "uncertain", "crash"])
def test_declaration_failure_preserves_label_and_print(shipping, monkeypatch, failure):
    client, submitted, _ = setup_order(shipping, monkeypatch)

    def fail(*args, **kwargs):
        if failure == "rejected":
            return Result("rejected", "请核对品名。")
        raise TimeoutError("private")

    if failure == "crash":
        monkeypatch.setattr(declarations, "act", fail)
    else:
        monkeypatch.setattr(dhl_declaration, "submit", fail)
    outcome = book(client)
    assert outcome["status"] == ("unavailable" if failure == "crash" else failure)
    assert "private" not in outcome["message"]
    sid = outcome["shipment_id"]
    assert client.get(f"/10/label?shipment_id={sid}").content.startswith(b"%PDF-")
    with shipping[1]() as db:
        assert db.query(PrintJob).count() == 1 and db.get(Shipment, sid).status == "created"
    if failure == "uncertain":
        post(client, "submit", read(client), 409)


def test_configuration_change_requires_new_confirmation(shipping, monkeypatch):
    client, submitted, profile = setup_order(shipping, monkeypatch)
    body = dict(draft(client), auto_declare=True)
    profile["extra"]["tradeName"] = "已变更"
    assert client.post("/10", json=body).status_code == 409
    assert not shipping[2] and not submitted


def test_non_admin_with_live_permissions_can_book_and_declare(shipping, monkeypatch):
    client, submitted, _ = setup_order(shipping, monkeypatch)
    with shipping[1]() as db:
        actor = db.get(ArkUser, 7)
        actor.roles = [ArkRole(name="operator", label="Operator", permissions=[
            ArkPermission(code=k, module=k.split(":")[0], action="write", label=k)
            for k in ("invoice:write", "invoice_shipping:write", "invoice_declaration:write")])]
        db.commit()
    assert book(client)["status"] == "pending"
    assert len(submitted) == 1
