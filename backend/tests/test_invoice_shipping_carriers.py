"""Exercise the actual wire format with an in-memory HTTP transport only."""
import base64
import io
import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from pypdf import PdfWriter

from app.invoice_shipping import carriers


@pytest.fixture
def settings():
    return SimpleNamespace(
        SHIPPING_SANDBOX=True,
        SHIPPING_FEDEX_CLIENT_ID="fedex-test",
        SHIPPING_FEDEX_CLIENT_SECRET="dummy",
        SHIPPING_FEDEX_ACCOUNT="test-account",
        DHL_API_USERNAME="dhl-test",
        DHL_API_PASSWORD="dummy",
        SHIPPING_DHL_ACCOUNT="123456789",
        SHIPPING_DHL_9610_ACCOUNT="987654321",
        SHIPPING_DHL_9610_ENABLED=True,
    )


@pytest.fixture
def payload():
    party = {
        "name": "Example Sender", "company": "Example", "phone": "5550000000", "email": "",
        "country": "CN", "state": "", "city": "Qingdao", "postal_code": "266000",
        "address1": "First street", "address2": "",
    }
    return {
        "dhl_channel": "DHL普货", "dhl_account": "123456789",
        "shipper": party,
        "recipient": {**party, "name": "Example Recipient", "company": "", "country": "US",
                      "city": "New York", "state": "NY", "postal_code": "10001",
                      "address2": "Floor 2", "email": "recipient@example.org"},
        "service": "P", "ship_date": "2026-12-18", "reference": "TEST-2026-A",
        "length_cm": 30, "width_cm": 20, "height_cm": 15, "weight_kg": "1.25", "currency": "USD",
        "items": [
            {"description": "Hair extensions", "hs_code": "", "origin": "CN",
             "quantity": 3, "unit_price": "0.10", "weight_kg": "0.60"},
            {"description": "Hair clips", "hs_code": "961519", "origin": "VN",
             "quantity": 2, "unit_price": "11.59", "weight_kg": "0.40"},
        ],
    }


@pytest.fixture
def label():
    pdf = PdfWriter()
    pdf.add_blank_page(width=288, height=432)
    pdf.add_blank_page(width=288, height=432)
    out = io.BytesIO()
    pdf.write(out)
    return out.getvalue()


@pytest.fixture(autouse=True)
def wire(monkeypatch):
    requests = []
    responses = []

    def send(request):
        requests.append(request)
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(send), **kw))
    return requests, responses


@pytest.mark.parametrize("sandbox", [True, False])
def test_fedex_ships_one_parcel_retains_all_label_pages(wire, settings, payload, label, sandbox):
    settings.SHIPPING_SANDBOX = sandbox
    payload["service"] = "INTERNATIONAL_PRIORITY"
    payload["shipper"]["postal_code"] = ""
    requests, responses = wire
    piece = {"trackingNumber": "123456789012", "packageDocuments": [
        {"contentType": "COMMERCIAL_INVOICE", "encodedLabel": "unwanted"},
        {"contentType": "LABEL", "encodedLabel": base64.b64encode(label).decode()},
    ]}
    responses.extend([
        httpx.Response(200, json={"access_token": "fake-token"}),
        httpx.Response(200, json={"output": {"transactionShipments": [{"pieceResponses": [piece]}]}}),
    ])
    assert carriers.create_shipment("FEDEX", payload, settings) == ("123456789012", label)
    token, shipment = requests
    base = "https://apis-sandbox.fedex.com" if sandbox else "https://apis.fedex.com"
    assert str(token.url) == base + "/oauth/token"
    assert parse_qs(token.content.decode()) == {
        "grant_type": ["client_credentials"], "client_id": ["fedex-test"], "client_secret": ["dummy"],
    }
    assert str(shipment.url) == base + "/ship/v1/shipments"
    assert shipment.headers["authorization"] == "Bearer fake-token"
    body = json.loads(shipment.content)
    assert body["accountNumber"]["value"] == "test-account"
    assert body["labelResponseOptions"] == "LABEL"
    data = body["requestedShipment"]
    assert data["labelSpecification"] == {"imageType": "PDF", "labelStockType": "PAPER_4X6"}
    assert data["pickupType"] == "DROPOFF_AT_FEDEX_LOCATION"
    assert data["shippingChargesPayment"]["paymentType"] == "SENDER"
    assert data["serviceType"] == payload["service"]
    assert data["shipDatestamp"] == payload["ship_date"]
    assert data["shipper"]["address"]["streetLines"] == ["First street"]
    assert "postalCode" not in data["shipper"]["address"]
    assert data["recipients"][0]["address"]["streetLines"] == ["First street", "Floor 2"]
    assert data["recipients"][0]["contact"]["emailAddress"] == "recipient@example.org"
    package, = data["requestedPackageLineItems"]
    assert package["weight"] == {"units": "KG", "value": 1.25}
    assert package["dimensions"] == {"units": "CM", "length": 30, "width": 20, "height": 15}
    assert package["customerReferences"][0]["value"] == payload["reference"]
    customs = data["customsClearanceDetail"]
    assert customs["dutiesPayment"]["paymentType"] == "RECIPIENT"
    assert customs["totalCustomsValue"] == {"amount": 23.48, "currency": "USD"}
    first, second = customs["commodities"]
    assert "harmonizedCode" not in first
    assert first["customsValue"]["amount"] == 0.3
    assert first["unitPrice"]["amount"] == 0.1
    assert first["weight"] == {"units": "KG", "value": 0.6}
    assert second["countryOfManufacture"] == "VN"
    assert second["harmonizedCode"] == "961519"


@pytest.mark.parametrize("sandbox", [True, False])
@pytest.mark.parametrize(("channel", "account"), [
    ("DHL普货", "123456789"), ("DHL报关", "123456789"), ("DHL9610", "987654321"),
])
def test_dhl_label_only_no_pickup(wire, settings, payload, label, sandbox, channel, account):
    payload.update(dhl_channel=channel, dhl_account=account)
    settings.SHIPPING_SANDBOX = sandbox
    payload["shipper"]["postal_code"] = ""
    requests, responses = wire
    responses.append(httpx.Response(201, json={
        "shipmentTrackingNumber": "1234567890", "documents": [
            {"typeCode": "waybillDoc", "content": "unwanted"},
            {"typeCode": "label", "content": base64.b64encode(label).decode()},
        ],
    }))
    assert carriers.create_shipment("DHL", payload, settings) == ("1234567890", label)
    request, = requests
    expected = "/test/shipments" if sandbox else "/shipments"
    assert str(request.url) == "https://express.api.dhl.com/mydhlapi" + expected
    assert request.headers["authorization"].startswith("Basic ")
    body = json.loads(request.content)
    assert body["pickup"] == {"isRequested": False}
    assert body["plannedShippingDateAndTime"] == "2026-12-18T12:00:00 GMT+08:00"
    assert body["accounts"] == [{"typeCode": "shipper", "number": account}]
    assert body["customerDetails"]["receiverDetails"]["postalAddress"]["provinceCode"] == "NY"
    assert "postalCode" not in body["customerDetails"]["shipperDetails"]["postalAddress"]
    assert body["customerReferences"][0]["value"] == payload["reference"]
    assert body["outputImageProperties"]["encodingFormat"] == "pdf"
    assert [opt["typeCode"] for opt in body["outputImageProperties"]["imageOptions"]] == ["label"]
    content = body["content"]
    package, = content["packages"]
    assert package["weight"] == 1.25
    assert package["dimensions"] == {"length": 30, "width": 20, "height": 15}
    assert content["incoterm"] == "DAP"
    assert content["declaredValue"] == 23.48
    assert content["declaredValueCurrency"] == "USD"
    first, second = content["exportDeclaration"]["lineItems"]
    assert "commodityCodes" not in first
    assert first["weight"]["netValue"] == 0.6
    assert first["quantity"] == {"unitOfMeasurement": "PCS", "value": 3}
    assert first["price"] == 0.1
    assert second["commodityCodes"] == [{"typeCode": "outbound", "value": "961519"}]
    assert second["manufacturerCountry"] == "VN"


@pytest.mark.parametrize(("carrier", "field"), [
    ("DHL", "SHIPPING_DHL_ACCOUNT"), ("DHL", "DHL_API_PASSWORD"),
    ("FEDEX", "SHIPPING_FEDEX_CLIENT_SECRET"), ("FEDEX", "SHIPPING_FEDEX_ACCOUNT"),
    ("FEDEX", "SHIPPING_SANDBOX"), ("UNKNOWN", "SHIPPING_SANDBOX"),
])
def test_missing_config_fails_before_http(wire, settings, payload, carrier, field):
    setattr(settings, field, " ")
    with pytest.raises(carriers.CarrierRejected):
        carriers.create_shipment(carrier, payload, settings)
    assert not wire[0]


@pytest.mark.parametrize("channel", ["DHL9610", "DHL未知", None])
def test_dhl_rejects_mismatched_or_unknown_billing_before_http(wire, settings, payload, channel):
    payload["dhl_channel"] = channel
    with pytest.raises(carriers.CarrierRejected):
        carriers.create_shipment("DHL", payload, settings)
    assert not wire[0]


@pytest.mark.parametrize("failure", [
    httpx.ReadTimeout("private detail"), httpx.Response(401), httpx.Response(200, json={}),
])
def test_oauth_failure_never_posts_a_shipment(wire, settings, payload, failure):
    requests, responses = wire
    responses.append(failure)
    with pytest.raises(carriers.CarrierRejected, match="尚未提交"):
        carriers.create_shipment("FEDEX", payload, settings)
    assert [r.url.path for r in requests] == ["/oauth/token"]


@pytest.mark.parametrize("status", [400, 401, 403, 422])
def test_rejection_does_not_leak_response(wire, settings, payload, status):
    wire[1].append(httpx.Response(status, text="private detail"))
    with pytest.raises(carriers.CarrierRejected, match=str(status)) as error:
        carriers.create_shipment("DHL", payload, settings)
    assert "private detail" not in str(error.value)
    assert len(wire[0]) == 1


@pytest.mark.parametrize("failure", [
    httpx.ReadTimeout("private detail"), httpx.RemoteProtocolError("private detail"),
    httpx.Response(408), httpx.Response(409), httpx.Response(502, text="private detail"),
    httpx.Response(200, text="private detail"), httpx.Response(202, json={"jobId": "123"}),
    httpx.Response(201, json={"shipmentTrackingNumber": "1234567890", "documents": [
        {"typeCode": "label", "content": base64.b64encode(b"%PDF-invalid").decode()},
    ]}),
])
def test_ambiguous_response_is_not_retried(wire, settings, payload, failure):
    wire[1].append(failure)
    with pytest.raises(carriers.CarrierUncertain, match="勿重复建单") as error:
        carriers.create_shipment("DHL", payload, settings)
    assert "private detail" not in str(error.value)
    assert len(wire[0]) == 1


@pytest.mark.parametrize("carrier", ["DHL", "FEDEX"])
def test_carrier_credentials_are_not_exposed(wire, settings, payload, capsys, caplog, carrier):
    secrets = ["private-id", "private-secret", "private-token", "123456789"]
    settings.DHL_API_USERNAME = settings.SHIPPING_FEDEX_CLIENT_ID = secrets[0]
    settings.DHL_API_PASSWORD = settings.SHIPPING_FEDEX_CLIENT_SECRET = secrets[1]
    settings.SHIPPING_FEDEX_ACCOUNT = settings.SHIPPING_DHL_ACCOUNT = secrets[3]
    if carrier == "FEDEX":
        wire[1].append(httpx.Response(200, json={"access_token": secrets[2]}))
    wire[1].append(httpx.Response(403, json={"detail": " ".join(secrets)}))
    with pytest.raises(carriers.CarrierRejected) as exc:
        carriers.create_shipment(carrier, payload, settings)
    assert wire[0][-1].url.path.endswith("/shipments")
    out, err = capsys.readouterr()
    for value in secrets:
        assert value not in (str(exc.value) + out + err + caplog.text)


@pytest.mark.parametrize("tracking", [None, " ", "5" * 51])
def test_fedex_invalid_tracking_number_is_uncertain(wire, settings, payload, label, tracking):
    piece = {"trackingNumber": tracking,
             "packageDocuments": [{"contentType": "LABEL", "encodedLabel": base64.b64encode(label).decode()}]}
    wire[1].extend([
        httpx.Response(200, json={"access_token": "fake-token"}),
        httpx.Response(200, json={"output": {"transactionShipments": [{"pieceResponses": [piece]}]}}),
    ])
    with pytest.raises(carriers.CarrierUncertain):
        carriers.create_shipment("FEDEX", payload, settings)
    assert [r.url.path for r in wire[0]] == ["/oauth/token", "/ship/v1/shipments"]
