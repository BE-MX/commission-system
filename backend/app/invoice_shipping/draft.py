"""Derive editable defaults without inventing shipping or inspection facts."""
from decimal import Decimal
import re

from app.auth.models import ArkUser
from app.core.time import beijing_today
from app.invoice.models import CustomerProfile
from app.invoice.shipping_policy import LEGACY_CHANNEL_ALIASES, PAYMENT_CHANNEL_GROUPS
from app.shipping_inspection.waybill_country_service import country_code

SERVICES = {"DHL": ("P", "Y"), "FEDEX": ("INTERNATIONAL_PRIORITY", "INTERNATIONAL_ECONOMY")}
CHANNELS = {channel: name for group in PAYMENT_CHANNEL_GROUPS
            for channel in group["channels"] for name in SERVICES if channel.startswith(name)}


def carrier_for(invoice):
    channel = (invoice.express_channel or "").strip().upper()
    return CHANNELS.get(LEGACY_CHANNEL_ALIASES.get(channel, channel))


def _party(data):
    return {k: str(data.get(k) or "").strip() for k in (
        "name", "company", "phone", "email", "country", "state", "city", "postal_code", "address1", "address2")}


def _shipper(db, invoice, settings):
    # The invoice owner is the contact even when a warehouse operator prints the label.
    owner = db.get(ArkUser, invoice.sales_user_id) if invoice.sales_user_id else None
    address = _party({"country": "CN", **settings.SHIPPING_SHIPPER})
    for key, attr, snapshot in (("name", "username", invoice.sales_user_name),
                                ("phone", "phone", invoice.sales_phone),
                                ("email", "email", invoice.sales_email)):
        current = (getattr(owner, attr, None) or "").strip() if owner and owner.is_active and not owner.deleted_at else ""
        address[key] = current or (snapshot or "").strip() or address[key]
    return address


def _recipient(db, invoice):
    raw = (invoice.delivery_address or "").strip()
    profile = db.get(CustomerProfile, invoice.customer_id)
    saved = (profile.delivery_json or {}) if profile else {}
    keys = ("address_line1", "address_line2", "city", "region", "postal_code", "country_code")
    parts = [str(saved[k]).strip() for k in keys if saved.get(k)]
    values = {"name": invoice.contact_name or invoice.customer_name, "company": invoice.customer_name,
              "phone": invoice.contact_phone, "email": invoice.contact_email}
    if raw and raw in ("\n".join(parts), ", ".join(parts), saved.get("formatted_address")) and saved.get("address_line1"):
        values.update(zip(("address1", "address2", "city", "state", "postal_code", "country"),
                          (saved.get(k) for k in keys)))
    else:
        lines = [p.strip() for p in re.split(r"[\r\n,，]+", raw) if p.strip()]
        if len(lines) > 1 and country_code(lines[-1]):
            values["country"] = country_code(lines.pop())
        if len(lines) >= 3 and values.get("country") in {"US", "CA"}:
            match = re.fullmatch(r"([A-Za-z]{2})\s+(\d{5}(?:-\d{4})?|[A-Za-z]\d[A-Za-z] ?\d[A-Za-z]\d)", lines[-1])
            if match:
                values.update(state=match[1].upper(), postal_code=match[2], city=lines[-2])
                lines = lines[:-2]
        if invoice.source_type == "portal" and len(lines) in (4, 5) and values.get("country"):
            values.update(postal_code=lines.pop(), state=lines.pop(), city=lines.pop())
        values.update(address1=lines[0] if lines else "", address2=", ".join(lines[1:]))
    values["country"] = country_code(values.get("country")) or ""
    return _party(values)


def _goods(line):
    count = line.quantity
    price = (line.total_price / Decimal(count)).quantize(Decimal("0.0001")) if count and line.total_price else None
    grams = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:g|克)?", (line.net_weight_grams or "").strip(), re.I)
    net = Decimal(grams[1]) * count / 1000 if grams and count else None
    return {"description": line.product_display or line.product_name, "origin": "CN", "hs_code": "",
            "quantity": count, "unit_price": float(price) if price else None, "weight_kg": float(net) if net else None}


def build_draft(db, invoice, carrier, settings):
    return {"shipper": _shipper(db, invoice, settings),
            "recipient": _recipient(db, invoice), "service": SERVICES[carrier][0] if carrier else "",
            "ship_date": beijing_today().isoformat(), "currency": invoice.currency,
            "weight_kg": None, "length_cm": None, "width_cm": None, "height_cm": None,
            "items": [_goods(row) for row in invoice.items if not row.presale_archived]}
