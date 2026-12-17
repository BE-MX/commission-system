"""Editable customs facts. Billing, routing, identities and carrier state are server-owned."""
from decimal import Decimal
import re
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, StringConstraints, field_validator

from app.invoice.shipping_policy import LEGACY_CHANNEL_ALIASES
from app.invoice_shipping import dhl_billing
from app.invoice_shipping.declaration_types import fedex_fingerprint
from app.invoice_shipping.schemas import Form, Goods

Value = Annotated[str, StringConstraints(max_length=512)]
Extra = Annotated[dict[Annotated[str, StringConstraints(max_length=64)], Value], Field(max_length=50)]


class Line(Form):
    description: Value = ""
    name_cn: Value = ""
    hs_code: str = Field(default="", max_length=12)
    origin: str = Field(default="", max_length=2)
    quantity: int | None = Field(default=None, strict=True, ge=0, le=999999)
    unit_price: str = Field(default="", max_length=24)
    weight_kg: str = Field(default="", max_length=16)
    extra: Extra = Field(default_factory=dict)

    @field_validator("quantity", mode="before")
    @classmethod
    def empty_count(cls, value):
        return None if value == "" else value


class DeclarationForm(Form):
    currency: str = Field(max_length=3)
    weight_kg: str = Field(default="", max_length=16)
    order_no: str = Field(default="", max_length=80)
    items: list[Line] = Field(max_length=99)
    extra: Extra = Field(default_factory=dict)


class ShipmentRef(Form):
    shipment_id: int = Field(gt=0)


class Target(ShipmentRef):
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")


class HSQuery(ShipmentRef):
    code: str = Field(default="", pattern=r"^(?:[0-9]{4,10})?$")
    name: str = Field(default="", max_length=100)
    codes: list[Annotated[str, StringConstraints(pattern=r"^[0-9]{10}$")]] = Field(default_factory=list, max_length=20)


class Edit(Target):
    form: DeclarationForm


class Record(Edit):
    receipt: str = Field(min_length=1, max_length=160)
    note: str = Field(default="", max_length=300)
    outcome: Literal["recorded", "rejected"]


def invoice_channel(invoice):
    raw = (invoice.express_channel or "").strip().upper()
    return LEGACY_CHANNEL_ALIASES.get(raw, raw)


def channel_for(shipment):
    data = shipment.request_data
    return data.get("express_channel") or data.get("dhl_channel") or ""


def route(shipment):
    return route_for(channel_for(shipment))


def route_for(channel):
    from app.invoice_shipping import dhl_declaration, fedex_declaration
    return {
        "DHL普货": ("C", dhl_declaration),
        "DHL报关": ("D", dhl_declaration),
        "DHL9610": ("9610", dhl_declaration),
        "FEDEX普货": ("C", fedex_declaration),
        "FEDEX9610": ("9610", None),
    }.get(channel, ("manual", None))


def account(shipment, settings):
    channel = channel_for(shipment)
    data = shipment.request_data
    if shipment.carrier == "DHL":
        billing = dhl_billing.resolve(channel, settings)
        if billing.blocker:
            return "", billing.blocker
        if billing.fingerprint(settings.JWT_SECRET_KEY) == data.get("dhl_account_fingerprint"):
            return billing.number, ""
    elif shipment.carrier == "FEDEX" and fedex_fingerprint(settings) == data.get("fedex_account_fingerprint"):
        return settings.SHIPPING_FEDEX_ACCOUNT.strip(), ""
    return "", "无法核对制单时的月结账号，请联系管理员，勿换号申报。"


def configured(shipment, settings):
    kind, adapter = route(shipment)
    if not adapter:
        return "请在承运商官网完成申报后登记结果。"
    if shipment.sandbox != settings.SHIPPING_SANDBOX:
        return "运单与申报环境不一致。"
    return account(shipment, settings)[1] or activation(channel_for(shipment), settings)


def activation(channel, settings):
    kind, adapter = route_for(channel)
    if not adapter:
        return "请在承运商官网完成申报后登记结果。"
    if channel.startswith("FEDEX"):
        enabled = settings.FEDEX_DECLARATION_ENABLED
    else:
        enabled = {"C": settings.DHL_DPS_C_ENABLED, "D": settings.DHL_DPS_D_ENABLED,
                   "9610": settings.DHL_DPS_9610_ENABLED}[kind]
    if not enabled:
        return "该渠道在线申报尚未启用，可先保存草稿。"
    return adapter.blocker(kind, settings)


def default_form(invoice, shipment, fields):
    source = shipment.request_data

    def defaults(item):
        return {field["key"]: str(field.get("default") or "") for field in fields if bool(field["item"]) == item}

    return {
        "currency": source["currency"], "weight_kg": str(source["weight_kg"]),
        "order_no": (invoice.paypal_invoice_no if invoice.internal_payment_method == "PayPal"
                     else invoice.alibaba_order_no) or "",
        "items": [{**item, "unit_price": str(item["unit_price"]), "weight_kg": str(item["weight_kg"]),
                   "name_cn": "", "extra": defaults(True)} for item in source["items"]],
        "extra": defaults(False),
    }


def validate_form(form, shipment, fields, *, submit=False, manual=False):
    if form["currency"] != shipment.request_data["currency"]:
        raise HTTPException(422, "申报币种须与运单一致。")
    for index, entry in enumerate([form, *form["items"]]):
        specs = {field["key"]: field for field in fields if bool(field["item"]) == bool(index)}
        if entry["extra"].keys() - specs.keys():
            raise HTTPException(422, "包含非本渠道的申报字段，请重新打开。")
        if not submit:
            continue
        for key, spec in specs.items():
            value = entry["extra"].get(key, "")
            options = spec.get("options")
            if (not value and spec["required"]) or (value and options and value not in {o["value"] for o in options}):
                prefix = f"商品第 {index} 行" if index else ""
                raise HTTPException(422, f"请核对{prefix}的{spec['label']}。")
    if (submit or manual) and route(shipment)[0] == "9610" and not form["order_no"]:
        raise HTTPException(422, "9610 申报请填写平台订单号。")
    if not submit:
        return
    if not form["items"] or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,3})?", form["weight_kg"]):
        raise HTTPException(422, "请填写申报商品和包裹毛重。")
    net = Decimal(0)
    for index, line in enumerate(form["items"], 1):
        try:
            goods = Goods.model_validate({k: line[k] for k in Goods.model_fields})
        except ValueError:
            raise HTTPException(422, f"请核对第 {index} 行的英文品名、原产地、商品编码、数量、单价及净重。") from None
        if not line["name_cn"] or not goods.hs_code:
            raise HTTPException(422, f"请填写第 {index} 行的中文品名和商品编码。")
        net += goods.weight_kg
    if not net <= Decimal(form["weight_kg"]) <= 1000:
        raise HTTPException(422, "请核对包裹毛重，商品净重合计不能超过毛重。")
