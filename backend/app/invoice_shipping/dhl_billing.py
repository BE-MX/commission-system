"""Resolve the shipper from the saved invoice, never from the shipment form."""
from dataclasses import dataclass, field
import hmac
import re

from app.invoice.shipping_policy import LEGACY_CHANNEL_ALIASES


@dataclass(frozen=True)
class Billing:
    channel: str
    number: str = field(repr=False)
    blocker: str = ""

    def fingerprint(self, secret):
        message = b"invoice-shipping:dhl-account:" + self.number.encode()
        return hmac.new(secret.encode(), message, "sha256").hexdigest()

    @property
    def label(self):
        if not re.fullmatch(r"[0-9]{9}", self.number):
            return ""
        kind = "跨境电商" if self.channel == "DHL9610" else "普货 / 报关"
        return f"{kind} · 尾号 {self.number[-4:]}"


def resolve(channel, settings):
    channel = (channel or "").strip().upper()
    channel = LEGACY_CHANNEL_ALIASES.get(channel, channel)
    standard = settings.SHIPPING_DHL_ACCOUNT.strip()
    ecommerce = settings.SHIPPING_DHL_9610_ACCOUNT.strip()
    if channel == "DHL9610":
        number = ecommerce
        if not settings.SHIPPING_DHL_9610_ENABLED:
            return Billing(channel, number, "DHL 9610 月结账号尚未启用，请联系管理员确认开通情况。")
    elif channel in ("DHL普货", "DHL报关"):
        number = standard
    else:
        return Billing(channel, "", "无法确定 DHL 月结账号，请核对订单的物流渠道。")
    if not re.fullmatch(r"[0-9]{9}", number):
        return Billing(channel, "", f"{channel} 需要配置 9 位月结账号，请联系管理员。")
    if channel == "DHL9610" and standard == ecommerce:
        return Billing(channel, "", "DHL 9610 月结账号不能与普通账号相同，请联系管理员核对配置。")
    return Billing(channel, number)
