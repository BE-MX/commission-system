"""Apply confirmed customs profiles only to newly generated forms and drafts."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import re

import pycountry

from app.invoice_shipping.declaration_form import channel_for, invoice_channel
from app.invoice_shipping.draft import _goods


_HEADER = {
    "tradeName", "tradeCoScc", "tradeCode", "ownerName", "ownerCodeScc", "ownerCode",
    "tradeMode", "transMode", "cutMode", "ebpName", "ebpUsCode", "ebpCode", "statisticsFlag", "wrapType",
}
_PRODUCT = {
    "goodsBrand", "controlExplainCode", "declarationCategoryCode", "decControlModel",
    "districtCode", "dutyMode", "itemNo", "barCode", "gModel", "gUnit", "firstUnit", "secondUnit",
    "model", "knockdownUnit", "unitLegalFirst", "unitLegalSecond", "htsCode", "midCode",
    "midName", "midStreetAddress", "midCity", "midRegion", "midPostalCode", "midCountry",
}


def _unique(rows, predicate):
    if not isinstance(rows, list):
        return None
    matches = [row for row in rows if isinstance(row, dict) and predicate(row)]
    return matches[0] if len(matches) == 1 else None


def _profile(invoice, data, settings):
    channel = invoice_channel(invoice)
    company = data.get("shipper", {}).get("company") or ""
    country = data.get("recipient", {}).get("country")
    payment = invoice.internal_payment_method
    if not company.strip() or not country or channel not in {"DHL普货", "DHL报关", "DHL9610", "FEDEX普货"}:
        return None

    def matches(p):
        return (p.get("channel") == channel and p.get("shipper_company") == company
                and p.get("country") == country
                and (("payment_method" not in p and channel != "DHL9610")
                     or (payment and p.get("payment_method") == payment)))

    return _unique(getattr(settings, "SHIPPING_DECLARATION_PROFILES", []), matches)


def _product(row, profile):
    if row.item_type == "custom":
        if not row.product_name.strip():
            return None
        key = {"product_name": row.product_name}
    elif row.product_id:
        key = {"product_id": row.product_id}
        if row.sku_id:
            key["sku_id"] = row.sku_id
    else:
        return None
    if "sku_id" not in key:
        if not (row.length or "").strip():
            return None
        key.update({k: getattr(row, k) or "" for k in ("length", "color", "curl", "model", "net_weight_grams")})

    def matches(p):
        match = p.get("match")
        return match == key and all(type(match[k]) is type(v) for k, v in key.items())

    return _unique(profile.get("products"), matches)


def _facts(line):
    try:
        price = Decimal(str(line["unit_price"]))
        weight = Decimal(str(line["weight_kg"]))
        if price.is_finite() and weight.is_finite() and price > 0 and weight > 0:
            return line["description"], line["quantity"], price, weight
    except InvalidOperation:
        return None
    return None


def _matched(invoice, data, profile):
    rows = [row for row in invoice.items if not row.presale_archived]
    facts = [_facts(_goods(row)) for row in rows]
    counts = Counter(facts)
    shipment_facts = [_facts(line) for line in data["items"]]
    shipment_counts = Counter(shipment_facts)
    for i, line in enumerate(data["items"]):
        # Carrier rows have no invoice item ID. Never associate by position alone.
        current = shipment_facts[i]
        if (not current or i >= len(rows) or current != facts[i]
                or counts[current] != 1 or shipment_counts[current] != 1
                or current[1] * current[2] != rows[i].total_price):
            yield None
            continue
        product = _product(rows[i], profile)
        hs = product.get("hs_code") if product else None
        if (not isinstance(hs, str) or not re.fullmatch("[0-9]{10}", hs)
                or (line["hs_code"] and line["hs_code"] != hs) or product.get("origin") != line["origin"]):
            yield None
            continue
        yield product, rows[i]


def prefill_hs(invoice, draft, settings):
    profile = _profile(invoice, draft, settings)
    if profile and draft["currency"] == invoice.currency:
        for line, match in zip(draft["items"], _matched(invoice, draft, profile)):
            if match and not line["hs_code"]:
                line["hs_code"] = match[0]["hs_code"]


def _copy_extra(target, source, allowed, length=""):
    values = source.get("extra", {})
    if not isinstance(values, dict):
        return False
    for key in sorted(allowed & target.keys() & values.keys()):
        value = values[key]
        if not isinstance(value, str) or not value.strip():
            return False
        if key in ("model", "gModel") and "{length}" in value:
            if not length.strip() or re.search(r"[|\r\n{}]", length):
                return False
            value = value.replace("{length}", length)
        if len(value) > 512 or "{" in value or "}" in value:
            return False
        target[key] = value.strip()
    return True


def fill(invoice, shipment, form, settings) -> list[dict]:
    data = shipment.request_data
    channel = channel_for(shipment)
    issues = []

    def review(field, message, index=0):
        issues.append({"item": index, "field": field, "msg": message})

    profile = _profile(invoice, data, settings)
    if not profile or channel != invoice_channel(invoice) or data["currency"] != invoice.currency:
        review("items", "请核对订单币种、渠道、发件公司、目的国和付款方式，确认唯一的申报资料。")
        return issues

    if channel.startswith("DHL") and profile.get("confirm_dhl_defaults") is not True:
        review("items", "请核对 DHL 申报默认值，包括贸易方式、包装、成交和法定单位。")
    header = form["extra"]
    if not _copy_extra(header, profile, _HEADER):
        review("items", "请核对企业或平台申报资料。")
    if channel == "DHL报关":
        if profile.get("contract_from_invoice") is True:
            header["contrNo"] = invoice.invoice_no
        if profile.get("trade_country_from_destination") is True:
            country = pycountry.countries.get(alpha_2=data["recipient"]["country"])
            if country:
                header["tradeAreaCode"] = country.alpha_3

    complete = len(data["items"]) == len(invoice.items) and not any(row.presale_archived for row in invoice.items)
    if not complete:
        review("items", "运单未覆盖整张发票或含预售历史，请核对本票商品和费用。")
    for i, (line, match) in enumerate(zip(form["items"], _matched(invoice, data, profile)), 1):
        if not match:
            complete = False
            review("hs_code", "请核对商品、数量、单价、净重、编码和原产国，无法唯一匹配订单与申报资料。", i)
            continue
        product, row = match
        line["hs_code"] = product["hs_code"]
        name = product.get("name_cn")
        if isinstance(name, str) and len(name) <= 512:
            line["name_cn"] = name.strip()
        if not _copy_extra(line["extra"], product, _PRODUCT, row.length or ""):
            review("name_cn", "请核对商品资料和申报要素中的长度。", i)

    if channel == "DHL9610":
        if invoice.internal_payment_method == "PayPal":
            review("order_no", "请人工核对 PayPal 账单号与平台订单号及申报平台。")
        if complete and invoice.shipping_fee and invoice.shipping_fee > 0:
            header["freight"] = format(invoice.shipping_fee, "f")
    return issues
