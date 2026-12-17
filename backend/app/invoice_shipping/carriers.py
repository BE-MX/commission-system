"""Synchronous single-parcel shipping. Never retry a shipment POST."""
import base64
import io
from decimal import Decimal

import httpx
from pypdf import PdfReader

from app.core.time import beijing_today
from app.invoice_shipping import dhl_billing


class CarrierRejected(Exception):
    """No shipment submitted, or carrier explicitly declined it."""


class CarrierUncertain(Exception):
    """A shipment may exist. Reconcile with the carrier before resubmitting."""


def ensure_configured(carrier: str, settings) -> None:
    if carrier == "FEDEX":
        fields = ("SHIPPING_FEDEX_CLIENT_ID", "SHIPPING_FEDEX_CLIENT_SECRET", "SHIPPING_FEDEX_ACCOUNT")
    elif carrier == "DHL":
        fields = ("DHL_API_USERNAME", "DHL_API_PASSWORD")
    else:
        raise CarrierRejected("请选择 FedEx 或 DHL 建单。")
    if not isinstance(getattr(settings, "SHIPPING_SANDBOX", None), bool) or any(
        not (getattr(settings, key, None) or "").strip() for key in fields
    ):
        raise CarrierRejected(f"{carrier} 建单配置不完整，请联系管理员。")


def _line_amount(item: dict) -> Decimal:
    return Decimal(str(item["unit_price"])) * item["quantity"]


def _dimensions(payload: dict) -> dict:
    return {key: payload[f"{key}_cm"] for key in ("length", "width", "height")}


def _fedex_party(party: dict) -> dict:
    address = {
        "streetLines": [line for line in (party["address1"], party["address2"]) if line],
        "city": party["city"],
        "countryCode": party["country"],
    }
    if party["state"]:
        address["stateOrProvinceCode"] = party["state"]
    if party["postal_code"]:
        address["postalCode"] = party["postal_code"]
    contact = {"personName": party["name"], "phoneNumber": party["phone"]}
    if party["company"]:
        contact["companyName"] = party["company"]
    if party["email"]:
        contact["emailAddress"] = party["email"]
    return {"contact": contact, "address": address}


def _fedex_request(payload: dict, account: str) -> dict:
    currency = payload["currency"]
    commodities = [
        {
            "description": item["description"],
            **({"harmonizedCode": item["hs_code"]} if item["hs_code"] else {}),
            "countryOfManufacture": item["origin"],
            "quantity": item["quantity"],
            "quantityUnits": "PCS",
            "unitPrice": {"amount": float(item["unit_price"]), "currency": currency},
            "customsValue": {"amount": float(_line_amount(item)), "currency": currency},
            "weight": {"units": "KG", "value": float(item["weight_kg"])},
        }
        for item in payload["items"]
    ]
    return {
        "labelResponseOptions": "LABEL",
        "accountNumber": {"value": account},
        "requestedShipment": {
            "shipper": _fedex_party(payload["shipper"]),
            "recipients": [_fedex_party(payload["recipient"])],
            "shipDatestamp": payload["ship_date"],
            "serviceType": payload["service"],
            "packagingType": "YOUR_PACKAGING",
            "pickupType": "DROPOFF_AT_FEDEX_LOCATION",
            "shippingChargesPayment": {"paymentType": "SENDER"},
            "customsClearanceDetail": {
                "dutiesPayment": {"paymentType": "RECIPIENT"},
                "commodities": commodities,
                "totalCustomsValue": {
                    "amount": float(sum(_line_amount(item) for item in payload["items"])),
                    "currency": currency,
                },
            },
            "labelSpecification": {"imageType": "PDF", "labelStockType": "PAPER_4X6"},
            "requestedPackageLineItems": [{
                "weight": {"units": "KG", "value": float(payload["weight_kg"])},
                "dimensions": {**_dimensions(payload), "units": "CM"},
                "customerReferences": [{
                    "customerReferenceType": "CUSTOMER_REFERENCE", "value": payload["reference"],
                }],
            }],
        },
    }


def _dhl_party(party: dict) -> dict:
    address = {
        "addressLine1": party["address1"],
        "cityName": party["city"],
        "countryCode": party["country"],
    }
    if party["address2"]:
        address["addressLine2"] = party["address2"]
    if party["state"]:
        address["provinceCode"] = party["state"]
    if party["postal_code"]:
        address["postalCode"] = party["postal_code"]
    contact = {
        "fullName": party["name"],
        "companyName": party["company"] or party["name"],
        "phone": party["phone"],
    }
    if party["email"]:
        contact["email"] = party["email"]
    return {"postalAddress": address, "contactInformation": contact}


def _dhl_request(payload: dict, account: str) -> dict:
    items = payload["items"]
    lines = [
        {
            "number": index,
            "description": item["description"],
            "price": float(item["unit_price"]),
            "quantity": {"value": item["quantity"], "unitOfMeasurement": "PCS"},
            **({"commodityCodes": [{"typeCode": "outbound", "value": item["hs_code"]}]}
               if item["hs_code"] else {}),
            "manufacturerCountry": item["origin"],
            "weight": {"netValue": float(item["weight_kg"]), "grossValue": float(item["weight_kg"])},
            "exportReasonType": "permanent",
        }
        for index, item in enumerate(items, start=1)
    ]
    return {
        "plannedShippingDateAndTime": f"{payload['ship_date']}T12:00:00 GMT+08:00",
        "pickup": {"isRequested": False},
        "productCode": payload["service"],
        "accounts": [{"typeCode": "shipper", "number": account}],
        "customerReferences": [{"typeCode": "CU", "value": payload["reference"]}],
        "outputImageProperties": {
            "printerDPI": 300,
            "encodingFormat": "pdf",
            "imageOptions": [{"typeCode": "label", "templateName": "ECOM26_84_001"}],
        },
        "customerDetails": {
            "shipperDetails": _dhl_party(payload["shipper"]),
            "receiverDetails": _dhl_party(payload["recipient"]),
        },
        "content": {
            "packages": [{"weight": float(payload["weight_kg"]), "dimensions": _dimensions(payload)}],
            "isCustomsDeclarable": True,
            "declaredValue": float(sum(_line_amount(item) for item in items)),
            "declaredValueCurrency": payload["currency"],
            "exportDeclaration": {
                "lineItems": lines,
                "invoice": {"number": payload["reference"], "date": beijing_today().isoformat()},
                "exportReason": "Sale",
            },
            "description": ", ".join(dict.fromkeys(item["description"] for item in items))[:70],
            "incoterm": "DAP",
            "unitOfMeasurement": "metric",
        },
    }


def _fedex_token(client: httpx.Client, base: str, settings) -> str:
    try:
        response = client.post(
            f"{base}/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": settings.SHIPPING_FEDEX_CLIENT_ID,
                "client_secret": settings.SHIPPING_FEDEX_CLIENT_SECRET,
            },
        )
        response.raise_for_status()
        token = response.json()["access_token"]
        if not isinstance(token, str) or not token.strip():
            raise ValueError("Missing token")
        return token
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        # Authentication precedes creation: even a timeout here cannot create a shipment.
        raise CarrierRejected("FedEx 认证失败，尚未提交运单，请联系管理员核对账号或网络。") from None


def _parse_label(carrier: str, response: httpx.Response) -> tuple[str, bytes]:
    try:
        body = response.json()
        if carrier == "FEDEX":
            shipment, = body["output"]["transactionShipments"]
            piece, = shipment["pieceResponses"]
            tracking = piece.get("trackingNumber") or shipment.get("masterTrackingNumber")
            encoded, = (
                doc["encodedLabel"] for doc in piece["packageDocuments"]
                if doc.get("contentType") == "LABEL"
            )
        else:
            tracking = body["shipmentTrackingNumber"]
            encoded, = (doc["content"] for doc in body["documents"] if doc.get("typeCode") == "label")
        # Reject values that cannot be saved in tracking_no / MEDIUMBLOB before the DB write.
        if not isinstance(tracking, str) or not 1 <= len(tracking.strip()) <= 50:
            raise ValueError("Invalid tracking number")
        pdf = base64.b64decode(encoded, validate=True)
        if len(pdf) >= 2**24 or not pdf.startswith(b"%PDF-") or not len(PdfReader(io.BytesIO(pdf)).pages):
            raise ValueError("Invalid shipping label")
        return tracking.strip(), pdf
    except Exception:
        # A 2xx shipment may exist even if the PDF parser fails on a malformed document.
        raise CarrierUncertain(f"{carrier} 已响应，但运单号或面单异常，请先向承运商核实，勿重复建单。") from None


def create_shipment(carrier: str, payload: dict, settings) -> tuple[str, bytes]:
    """Return the tracking number and complete label PDF for a validated payload."""
    ensure_configured(carrier, settings)
    sandbox = settings.SHIPPING_SANDBOX
    with httpx.Client(timeout=30.0) as client:
        if carrier == "FEDEX":
            base = "https://apis-sandbox.fedex.com" if sandbox else "https://apis.fedex.com"
            url = f"{base}/ship/v1/shipments"
            body = _fedex_request(payload, settings.SHIPPING_FEDEX_ACCOUNT)
            auth = {"headers": {"Authorization": f"Bearer {_fedex_token(client, base, settings)}"}}
        else:
            base = "https://express.api.dhl.com/mydhlapi"
            url = f"{base}/test/shipments" if sandbox else f"{base}/shipments"
            billing = dhl_billing.resolve(payload.get("dhl_channel"), settings)
            if billing.blocker or billing.number != payload.get("dhl_account"):
                raise CarrierRejected(billing.blocker or "DHL 月结账号已变化，请重新核对后建单。")
            body = _dhl_request(payload, billing.number)
            auth = {"auth": (settings.DHL_API_USERNAME, settings.DHL_API_PASSWORD)}
        try:
            response = client.post(url, json=body, **auth)
        except httpx.RequestError:
            raise CarrierUncertain(f"{carrier} 建单连接异常，请先向承运商核实，勿重复建单。") from None

    status = response.status_code
    if status in (401, 403):
        raise CarrierRejected(f"{carrier} 拒绝建单，请联系管理员核对账号和权限（{status}）。")
    if status in (400, 422):
        raise CarrierRejected(f"{carrier} 拒绝建单，请核对地址、服务和商品信息（{status}）。")
    if not response.is_success:
        raise CarrierUncertain(f"{carrier} 建单结果不明（{status}），请先向承运商核实，勿重复建单。")
    return _parse_label(carrier, response)
