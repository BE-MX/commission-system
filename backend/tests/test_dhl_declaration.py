"""Offline DPS contract tests. No carrier, database or credential access."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from httpx import Client

from app.invoice_shipping import dhl_declaration as dps


@pytest.fixture
def config():
    return SimpleNamespace(SHIPPING_SANDBOX=True, DHL_DPS_CONSUMER_CODE="offline", DHL_DPS_KEY="dummy")


def payload(kind="C"):
    form = dict(currency="USD", weight_kg="0.5", order_no="ORDER-1",
                extra=dict(tradeName="样品公司", tradeCode="1234567890", tradeCoScc="1" * 18),
                items=[dict(name_cn="人发制假发", hs_code="6704200000", description="Human hair wig", origin="CN",
                            quantity=2, weight_kg="0.2", unit_price="60.10", extra=dict(gModel="0|0|人发|16"))])
    if kind == "9610":
        form["extra"].update(ebpName="测试平台", ebpCode="无", freight="16")
    else:
        form["items"][0]["extra"]["goodsBrand"] = "无品牌"
    if kind == "D":
        form["extra"].update(contrNo="D-001", tradeAreaCode="USA")
        form["items"][0]["extra"].update(districtCode="37169")
    return dict(kind=kind, form=form, tracking_no="1234567890", created_at=datetime(2026, 12, 14, 16, tzinfo=timezone.utc))


def intercept(monkeypatch, ack, auth=None):
    requests = []

    def handle(request):
        assert request.method == 'POST'
        requests.append((str(request.url), request.headers, json.loads(request.content)))
        if len(requests) == 1:
            value = auth if auth is not None else dict(status=0, result=dict(token="offline-token"))
        else:
            value = ack
        if isinstance(value, Exception):
            raise value
        return httpx.Response(200, json=value)

    monkeypatch.setattr(httpx, "Client", lambda **kw: Client(transport=httpx.MockTransport(handle), **kw))
    return requests


def test_standard_submission(monkeypatch, config):
    calls = intercept(monkeypatch, {"status": 0, "result": "OK"})
    result = dps.submit(payload(), config)
    assert result.status == "pending" and not result.receipt
    assert not dps.can_query("C") and not dps.can_query("9610")
    auth, submission = calls
    assert auth[0] == "https://webhub.cndhl.com/dps/dps-auth-server/api/gateway-token/generate"
    assert auth[2] == {"consumerCode": "offline", "key": "dummy"}
    url, headers, body = submission
    assert url == "https://webhub.cndhl.com/dps/dps-declaration-api/api/declare/submit-standard-declare"
    assert headers["Authorization"] == "offline-token"
    assert UUID(headers["x-request-id"]) != UUID(auth[1]["x-request-id"])
    dec = body["decMessage"]
    assert dec["msgHead"]["msgId"] == headers["x-request-id"] == result.context["request_id"]
    assert dec["msgHead"]["awbGenDtm"] == "2026-12-15 00:00:00"
    assert dec["msgHead"]["awbNo"] == "1234567890"
    assert dec["decHead"]["ownerName"] == "样品公司"
    assert dec["decLists"]["decList"] == [dict(
        gNo=1, declGoodsEname="Human hair wig", gName="人发制假发", codeTs="6704200000",
        gModel="0|0|人发|16", gQty=2, gUnit="007", declPrice=60.1, declTotal=120.2,
        tradeCurr="USD", firstQty=0.2, firstUnit="035", goodsBrand="无品牌", dutyMode="1", originCountry="CHN",
    )]


def test_cross_border_submission(monkeypatch, config):
    calls = intercept(monkeypatch, {"status": 0, "result": "OK"})
    config.SHIPPING_SANDBOX = False
    data = payload("9610")
    data["form"]["items"][0]["extra"].update(secondUnit="007", secondQty="2")
    result = dps.submit(data, config)
    assert result.status == "pending"
    auth, (url, _, body) = calls
    assert auth[0].startswith("https://dps-api.cndhl.com/dps-auth-server/")
    assert url == "https://dps-api.cndhl.com/dps-declaration-api/api/declare/submit-cross-border-declare"
    assert body["baseInfo"]["logisticsNo"] == data["tracking_no"]
    assert body["baseInfo"]["ebcUsCode"] == "1" * 18
    assert body["declareInfo"] == dict(orderNo="ORDER-1", statisticsFlag="B", tradeMode="9610",
                                       grossWeight=0.5, wrapType="22", netWeight=0.2, freight=16,
                                       fcurrency="USD", insuredFee=0, icurrency="USD")
    assert body["goodsInfoList"] == [dict(
        gnum=1, gname="人发制假发", gcode="6704200000", gmodel="0|0|人发|16", itemNo="无", barCode="无",
        qty1=0.2, unit1="035", qty2=2, unit2="007", qty=2, unit="007", price=60.1, totalPrice=120.2, currency="USD",
    )]


@pytest.mark.parametrize("status,expected", [(1001, "rejected"), (104, "rejected"), (108, "uncertain"),
                                              (110, "uncertain"), (111, "uncertain"), (-1, "uncertain"),
                                              (0, "uncertain"), (False, "uncertain"), (9999, "uncertain")])
def test_no_secret_echo_or_retry(monkeypatch, config, status, expected):
    calls = intercept(monkeypatch, dict(status=status, message="Consumer: offline-token", result=None))
    result = dps.submit(payload("9610"), config)
    assert result.status == expected and len(calls) == 2
    assert "offline" not in json.dumps(vars(result))


@pytest.mark.parametrize("error", [httpx.ReadTimeout("offline-token"), ValueError("offline-token")])
def test_failure_before_and_after_submit(monkeypatch, config, error, caplog, capsys):
    calls = intercept(monkeypatch, {}, auth=error)
    assert dps.submit(payload(), config).status == "rejected" and len(calls) == 1
    calls = intercept(monkeypatch, error)
    assert dps.submit(payload(), config).status == "uncertain" and len(calls) == 2
    assert "offline-token" not in caplog.text + capsys.readouterr().out


def test_block_before_http(monkeypatch, config):
    calls = intercept(monkeypatch, {})
    data = payload("9610")
    data["form"]["extra"]["freight"] = "0"
    assert "运费" in dps.validate(data, config)
    assert dps.submit(data, config).status == "rejected"
    config.DHL_DPS_KEY = ""
    assert dps.submit(payload(), config).status == "rejected"
    assert not calls


def test_standard_conditional_fields(config):
    data = payload()
    form = data["form"]
    form["extra"] = dict(ownerName="生产企业", ownerCodeScc="2" * 18, transMode="1")
    assert "运费" in dps.validate(data, config)
    form["extra"].update(freight="16", insuredFee="2")
    assert not dps.validate(data, config)
    head = dps._request(data, "test")["decMessage"]["decHead"]
    assert head["feeRate"] == 16 and head["insurCurr"] == "USD" and "tradeCode" not in head
    form["currency"] = "CNY"
    form["items"][0]["unit_price"] = "2500"
    assert "5000" in dps.validate(data, config)
    form["items"][0]["extra"]["controlExplainCode"] = "1234"
    assert "禁限" in dps.validate(data, config)


def test_standard_d_submission(monkeypatch, config):
    calls = intercept(monkeypatch, {"status": 0, "result": "OK"})
    data = payload("D")
    form = data["form"]
    form["currency"] = "CNY"
    form["items"][0]["unit_price"] = "4000"
    form["items"].append(dict(form["items"][0], weight_kg="0.25",
                              extra=dict(form["items"][0]["extra"], dutyMode="3", districtCode="11019",
                                         secondUnit="007", secondQty="2")))
    result = dps.submit(data, config)
    assert result.status == "pending" and not dps.can_query("D")
    assert len(calls) == 2
    url, headers, body = calls[1]
    assert url.endswith("/submit-standard-declare")
    dec = body["decMessage"]
    head = dec["decHead"]
    assert dec["msgHead"]["declareType"] == head["declareType"] == "D"
    assert dec["msgHead"]["msgId"] == headers["x-request-id"]
    assert (head["grossWet"], head["netWt"]) == (0.5, 0.45)
    assert head["tradeAreaCode"] == "USA" and head["contrNo"] == "D-001"
    assert head["ownerCodeScc"] == head["tradeCoScc"]
    first, second = dec["decLists"]["decList"]
    assert (first["districtCode"], first["dutyMode"]) == ("37169", "1")
    assert (second["districtCode"], second["dutyMode"]) == ("11019", "3")
    assert second["secondQty"] == 2 and "qty2" not in second


@pytest.mark.parametrize("key,value", [
    ("contrNo", ""), ("contrNo", "x" * 33), ("tradeAreaCode", "XXX"),
    ("tradeCode", ""), ("districtCode", "1234"), ("dutyMode", "X"),
    ("cutMode", "000"), ("tradeMode", "0000"), ("weight_kg", "0.1"),
])
def test_d_rejects_invalid_before_auth(monkeypatch, config, key, value):
    calls = intercept(monkeypatch, {})
    data = payload("D")
    form = data["form"]
    if key == "weight_kg":
        form[key] = value
    elif key in ("districtCode", "dutyMode"):
        form["items"][0]["extra"][key] = value
    else:
        form["extra"][key] = value
    assert dps.validate(data, config)
    assert dps.submit(data, config).status == "rejected" and not calls


def test_d_other_mode_and_standard_limit(config):
    data = payload("D")
    form = data["form"]
    form["extra"].update(tradeMode="0130", contrNo="")
    assert "contrNo" not in dps._request(data, "test")["decMessage"]["decHead"]
    form["items"] *= 51
    assert "50" in dps.validate(data, config)
