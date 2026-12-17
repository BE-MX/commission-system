"""Private carrier boundary. Only business receipts may be persisted."""
from dataclasses import dataclass, field
import hmac


@dataclass(frozen=True)
class Result:
    status: str
    message: str = ""
    receipt: str = ""
    context: dict = field(default_factory=dict, repr=False)


def fedex_fingerprint(settings):
    message = "invoice-shipping:fedex-account:" + settings.SHIPPING_FEDEX_ACCOUNT.strip()
    return hmac.new(settings.JWT_SECRET_KEY.encode(), message.encode(), "sha256").hexdigest()
