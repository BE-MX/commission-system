"""Offline contract checks for the FedEx China declaration API."""
from datetime import datetime
import hashlib
import json
import ssl
from types import SimpleNamespace

import httpx
import pytest

from app.invoice_shipping import fedex_declaration as fedex


@pytest.fixture
def config():
    return SimpleNamespace(
        SHIPPING_SANDBOX=True, SHIPPING_FEDEX_ACCOUNT="000000001",
        FEDEX_DECLARATION_SENDER="示例发制品公司", FEDEX_DECLARATION_SHIPPER_SCC="9" * 18,
        FEDEX_DECLARATION_SHIPPER_CUSTOMS_CODE="", FEDEX_DECLARATION_APP_ID="fixture-id",
        FEDEX_DECLARATION_APP_KEY="fixture-key", FEDEX_DECLARATION_APP_SECRET="fixture-secret",
    )


@pytest.fixture
def payload():
    item = dict(
        name_cn="发套", description="wig", origin="CN", hs_code="6704200000",
        quantity=3, unit_price="2.15", weight_kg="0.45",
        extra=dict(model="0|2|人发", knockdownUnit="011", unitLegalFirst="035", qtyLegalFirst="0.45"),
    )
    return dict(kind="C", created_at=datetime(2026, 12, 16), tracking_no="123456789012", shipment={"recipient": {"country": "CA"}},
                form=dict(currency="USD", items=[item]))


@pytest.fixture(autouse=True)
def wire(monkeypatch):
    calls, replies = [], []
    client = httpx.Client

    def handler(request):
        calls.append(request)
        response = replies.pop(0)
        if isinstance(response, Exception):
            raise response
        return httpx.Response(200, json=response)

    def mocked_client(**kwargs):
        assert kwargs["verify"].minimum_version == ssl.TLSVersion.TLSv1_3
        return client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(fedex.httpx, "Client", mocked_client)
    monkeypatch.setattr(fedex, "_last_query", {})
    monkeypatch.setattr(fedex.time, "sleep", lambda _: None)
    return calls, replies


@pytest.mark.parametrize("sandbox,host", [(True, "apideclarationuat"), (False, "apideclaration")])
def test_validate_then_submit(payload, config, wire, sandbox, host, monkeypatch):
    pauses = []
    monkeypatch.setattr(fedex.time, "sleep", lambda delay: pauses.append((len(wire[0]), delay)))
    config.SHIPPING_SANDBOX = sandbox
    calls, replies = wire
    replies.extend([{"success": True, "code": "0"}, {"success": True, "code": 0}])
    assert fedex.submit(payload, config).status == "pending"
    assert pauses == [(1, 11)]
    assert [r.url.path for r in calls] == ["/API/fedex/checkMawbFedexC", "/API/fedex/sendMawbFedex"]
    for request in calls:
        assert request.url.host == host + ".fedex.com.cn"
        assert request.method == "POST"
        headers = request.headers
        stamp = headers["TimeStamp"]
        assert len(stamp) == 13
        assert headers["token"] == hashlib.sha256(
            ("fixture-idfixture-keyfixture-secret" + stamp).encode()
        ).hexdigest()
        assert b"fixture-secret" not in request.content
        assert json.loads(request.content) == {
            "consignmentCode": "123456789012", "consType": "C", "EANNo": "000000001",
            "sender": "示例发制品公司", "shipperSCC": "9" * 18, "shipperCustomsCode": "",
            "consignmentList": [{
                "skuCode": "6704200000", "skuName": "发套", "skuNameEn": "wig",
                "model": "0|2|人发", "knockdownNumber": 3, "knockdownUnit": "011",
                "unitLegalFirst": "035", "qtyLegalFirst": 0.45, "declaredAmount": 6.45,
                "currency": "USD", "declaredWeight": 0.45, "countryOfManufacture": "CN",
            }],
        }


@pytest.mark.parametrize("change", [
    {"qtyLegalFirst": "NaN"}, {"qtyLegalFirst": "0.123456"}, {"unitLegalFirst": "011"},
    {"unitLegalSecond": "007"}, {"model": "3|0|品牌"}, {"model": "0|0|" + "发" * 126},
    {"midName": "Supplier"},
])
def test_local_checks_do_not_call_carrier(payload, config, wire, change):
    payload["form"]["items"][0]["extra"].update(change)
    assert fedex.submit(payload, config).status == "rejected"
    assert wire[0] == []


def test_us_hts_amount_and_limit(payload, config):
    payload["shipment"]["recipient"]["country"] = "US"
    assert "美国" in fedex.validate(payload, config)
    item = payload["form"]["items"][0]
    item["extra"]["htsCode"] = "1234567890"
    assert not fedex.validate(payload, config)
    item["unit_price"] = "2.151"
    assert "金额" in fedex.validate(payload, config)
    item["unit_price"] = "2000"
    payload["form"]["currency"] = "CNY"
    assert "5000" in fedex.validate(payload, config)


def test_carrier_validation_failed(payload, config, wire):
    calls, replies = wire
    replies.append(dict(success=False, code="30003", msg="规格型号错误 fixture-secret"))
    result = fedex.submit(payload, config)
    assert result.status == "rejected" and "规格型号" in result.message
    assert "fixture-secret" not in result.message and len(calls) == 1


@pytest.mark.parametrize("response", [
    httpx.ReadTimeout("untrusted"), {}, dict(success=True, code="500"),
    dict(success=False, code="30001", msg="运单已被其他用户提交"),
    dict(success=False, code=30001, msg="Already submitted fixture-secret"),
    dict(success=False, code=30001, msg="已完成取件"),
    dict(success=False, code=30001, msg=""),
    dict(success=False, code=39999, msg="Unknown fixture-secret"),
    dict(success=False, code=19999),
    dict(success=False, code=30003, msgEn="Duplicate submission"),
    dict(success=False, code=10011, msg="已重复申报"),
])
def test_no_retry_after_send(payload, config, wire, response):
    calls, replies = wire
    replies.extend([dict(success=True, code=0), response])
    result = fedex.submit(payload, config)
    assert result.status == "uncertain"
    assert "fixture-secret" not in result.message
    assert len(calls) == 2


@pytest.mark.parametrize("code", [10001, 10011, 30002, 30003])
def test_explicit_send_rejection(payload, config, wire, code):
    wire[1].extend([dict(success=True, code=0), dict(success=False, code=code, msg="校验错误 fixture-secret")])
    result = fedex.submit(payload, config)
    assert result.status == "rejected"
    assert "fixture-secret" not in result.message


@pytest.mark.parametrize("value,expected", [
    ("11", "completed"), ("海关放行", "completed"), ("不予放行", "uncertain"),
    ("PPWK", "pending"), ("INS", "pending"), ("转普货报关", "uncertain"),
])
def test_receipt(payload, config, wire, value, expected):
    calls, replies = wire
    replies.append(dict(success=True, code="0", consignmentList=[
        dict(consignmentCode=payload["tracking_no"], consignmentType="C", customsReceiptStatus=value,
             customsReceiptTime="2026-12-16 10:00:00")
    ]))
    assert fedex.query(payload, config).status == expected
    assert json.loads(calls[0].content) == {"consignmentCode": payload["tracking_no"]}
    assert calls[0].url.path.endswith("selectChmListFedex")


@pytest.mark.parametrize("tracking,kind", [("000000000000", "C"), ("123456789012", "D")])
def test_receipt_must_match(payload, config, wire, tracking, kind):
    wire[1].append(dict(success=True, code=0, consignmentList=[
        dict(consignmentCode=tracking, consignmentType=kind, customsReceiptStatus="11")
    ]))
    assert fedex.query(payload, config).status == "uncertain"


@pytest.mark.parametrize("edi", [[], [dict(consignmentCode="123456789012", consType="C", consignmentList=[{}])]])
def test_edi_cannot_confirm_release(payload, config, wire, edi):
    calls, replies = wire
    replies.extend([dict(success=True, code="0"), dict(success=True, code="0", consignmentList=edi)])
    result = fedex.query(payload, config)
    assert result.status == "pending"
    assert ("已发送" in result.message) == bool(edi)
    assert calls[1].url.path.endswith("selectDecListFedex")


def test_query_rate_per_app_and_endpoint(monkeypatch, wire):
    delays = []
    monkeypatch.setattr(fedex.time, "sleep", delays.append)
    monkeypatch.setattr(fedex.time, "monotonic", lambda: 3)
    for app, path in [("a", "receipt"), ("a", "edi"), ("b", "receipt"), ("a", "receipt")]:
        fedex._pace_query(app, path)
    assert delays == [2.1]


@pytest.mark.parametrize("stamp", ["2026-12-15T15:59:59.000+0000", "2026-12-15 23:59:59", "", None])
def test_old_or_unverifiable_receipt_not_released(payload, config, wire, stamp):
    wire[1].append(dict(success=True, code=0, consignmentList=[
        dict(consignmentCode=payload["tracking_no"], consignmentType="C", customsReceiptStatus="11",
             customsReceiptTime=stamp)]))
    assert fedex.query(payload, config).status == "uncertain"


def test_latest_verified_receipt_wins(payload, config, wire):
    wire[1].append(dict(success=True, code=0, consignmentList=[
        dict(consignmentCode=payload["tracking_no"], consignmentType="C", customsReceiptStatus=status,
             customsReceiptTime=at) for status, at in [
            ("INS", "2026-12-16T01:00:00.000+0000"), ("11", "2026-12-16 08:00:00")]]))
    assert fedex.query(payload, config).status == "pending"


def test_mid_notice_has_no_raw_vendor_data(payload, config, wire):
    wire[1].extend([dict(success=True, code=0), dict(success=True, code=0, msg="已替换 MID fixture-secret")])
    result = fedex.submit(payload, config)
    assert "备案信息" in result.message and "fixture-secret" not in result.message


@pytest.mark.parametrize("sandbox,host", [(True, "declarationuat"), (False, "declaration")])
def test_hs_shared_pacing_and_sandbox_registration(monkeypatch, config, wire, payload, sandbox, host):
    config.SHIPPING_SANDBOX = sandbox
    config.FEDEX_DECLARATION_SANDBOX_ACCOUNT = "000000002"
    assert fedex._body(payload, config)["EANNo"] == ("000000002" if sandbox else "000000001")
    calls, replies = wire
    delays = []
    monkeypatch.setattr(fedex.time, "monotonic", lambda: 10)
    monkeypatch.setattr(fedex.time, "sleep", delays.append)
    for path in ("fuzzyQuery", "hscodeRequest"):
        replies.append({"code": "0", "success": True})
        fedex._post(config, path, {})
        assert str(calls[-1].url) == f"https://{host}.fedex.com.cn/API/hscode/{path}"
    assert delays == [2.5]
    with pytest.raises(ValueError):
        fedex._post(config, "unknown", {})
