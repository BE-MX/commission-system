"""Strict wire inputs. Browser requests cannot supply authoritative prices or owners."""

import re
import unicodedata
from typing import Annotated, Literal
from urllib.parse import parse_qsl, quote, urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, StrictInt, field_validator, model_validator

from app.portal.inventory import MAX_ORDER_QUANTITY


ShortText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=500)]
Money = Annotated[str, StringConstraints(strict=True, pattern=r"^(0|[1-9][0-9]{0,11})\.[0-9]{2}$")]
Hash = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]
StableId = Annotated[str, StringConstraints(strict=True, pattern=r"^[1-9][0-9]{0,19}$")]
Quantity = Annotated[StrictInt, Field(ge=1, le=MAX_ORDER_QUANTITY)]


class PortalInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CustomerNoteInput(PortalInput):
    content: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=2000)]


class PasswordInput(PortalInput):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=False)
    password: SecretStr = Field(min_length=8, max_length=64, repr=False)

    @field_validator('password')
    @classmethod
    def password_bytes(cls, value):
        if len(value.get_secret_value().encode('utf-8')) > 72:
            raise ValueError('Password must contain at most 72 UTF-8 bytes')
        return value

    @field_validator('email', 'contact_name', 'reason', check_fields=False)
    @classmethod
    def trim_public_fields(cls, value):
        if not value.strip():
            raise ValueError('A non-empty value is required')
        return value.strip()


class PasswordLogin(PasswordInput):
    email: Annotated[str, StringConstraints(strict=True, min_length=3, max_length=254)]


class AccountCreate(PasswordLogin):
    contact_name: ShortText


class AccountPasswordUpdate(PasswordInput):
    reason: Reason


class ChallengeInput(PortalInput):
    email: Annotated[str, Field(min_length=3, max_length=254)]
    purpose: Literal["login", "activate"]
    invitation_token: Annotated[str, Field(min_length=32, max_length=128)] | None = None

    @model_validator(mode="after")
    def activation_requires_invite(self):
        if (self.purpose == "activate") != bool(self.invitation_token):
            raise ValueError("Activation requires an invitation token; login does not accept one")
        return self


class VerifyInput(PortalInput):
    challenge_id: UUID
    code: Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{6}$")]


class ActivatePasswordInput(VerifyInput, PasswordInput):
    pass


class Delivery(PortalInput):
    contact_name: Annotated[str, Field(max_length=100)] = ""
    phone: Annotated[str, StringConstraints(strict=True, pattern=r"^(?:|.{3,40})$")] = ""
    address_line1: Annotated[str, Field(max_length=200)] = ""
    address_line2: Annotated[str, Field(max_length=200)] = ""
    city: Annotated[str, Field(max_length=100)] = ""
    region: Annotated[str, Field(max_length=100)] = ""
    postal_code: Annotated[str, Field(max_length=32)] = ""
    country_code: Annotated[str, StringConstraints(strict=True, pattern=r"^(?:[A-Z]{2})?$")] = ""


class QuoteLine(PortalInput):
    item_id: UUID
    quantity: Quantity


class DeliveryProfileInput(PortalInput):
    delivery: Delivery


class QuoteInput(PortalInput):
    items: Annotated[list[QuoteLine], Field(min_length=1, max_length=100)]
    delivery: Delivery = Field(default_factory=Delivery)
    customer_po: Annotated[str, Field(max_length=80)] = ""
    remark: Annotated[str, Field(max_length=1000)] = ""

    @model_validator(mode="after")
    def unique_items(self):
        if len({item.item_id for item in self.items}) != len(self.items):
            raise ValueError("Each item may occur only once")
        return self


class CustomerQuoteInput(QuoteInput):
    """The customer picks one of the site's payment terms; omitted means the site default."""
    payment_term_code: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,63}$")] | None = None


class SubmitInput(PortalInput):
    quote_id: UUID
    quote_content_hash: Hash
    customer_po: Annotated[str, Field(max_length=80)] = ""
    remark: Annotated[str, Field(max_length=1000)] = ""


class AcceptInput(PortalInput):
    proposal_hash: Hash


class ReasonInput(PortalInput):
    reason: Reason


class ReorderInput(PortalInput):
    line_keys: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None

    @model_validator(mode="after")
    def unique_lines(self):
        if self.line_keys is not None and len(set(self.line_keys)) != len(self.line_keys):
            raise ValueError("Each previous order line may occur only once")
        return self


class Fees(PortalInput):
    shipping_amount: Money
    packaging_amount: Money
    surcharge_amount: Money
    surcharge_name: Annotated[str, Field(max_length=100)] = ""

    @model_validator(mode="after")
    def named_surcharge(self):
        if self.surcharge_amount != "0.00" and not self.surcharge_name:
            raise ValueError("A nonzero surcharge needs a name")
        return self


class ProposalInput(QuoteInput):
    fees: Fees
    payment_terms: Annotated[str, Field(min_length=1, max_length=64)]
    valid_for_hours: Annotated[StrictInt, Field(ge=1, le=168)] = 24
    reason: Reason


class ApproveInput(PortalInput):
    accepted_revision_id: UUID


class PiProposalInput(PortalInput):
    invoice_document_version: Annotated[StrictInt, Field(ge=1)]
    valid_for_hours: Annotated[StrictInt, Field(ge=1, le=168)] = 24
    reason: Reason


class PublishPiInput(ApproveInput):
    invoice_document_version: Annotated[StrictInt, Field(ge=1)]


class VoidPiInput(ReasonInput):
    invoice_document_version: Annotated[StrictInt, Field(ge=1)]


class Capabilities(PortalInput):
    can_view_price: bool
    can_order: bool

    @model_validator(mode="after")
    def order_requires_price(self):
        if self.can_order and not self.can_view_price:
            raise ValueError("Ordering requires price access")
        return self


class CustomerCreate(PortalInput):
    binding_fingerprint: Hash
    canonical_customer_id: StableId
    assignment_id: StableId
    okki_identity_id: StableId
    catalog_item_ids: Annotated[list[UUID], Field(max_length=5000)]
    capabilities: Capabilities


class CustomerUpdate(PortalInput):
    status: Literal["enabled", "suspended"]
    capabilities: Capabilities
    catalog_item_ids: Annotated[list[UUID] | None, Field(max_length=5000)] = None
    reason: Reason


class CustomerCopy(PasswordLogin):
    binding_fingerprint: Hash
    canonical_customer_id: StableId
    assignment_id: StableId
    okki_identity_id: StableId
    source_version: Annotated[StrictInt, Field(ge=1)]
    source_catalog_version: Annotated[StrictInt, Field(ge=1)]


class CustomerCatalogUpdate(PortalInput):
    catalog_item_ids: Annotated[list[UUID], Field(max_length=5000)]
    reason: Reason


class InvitationInput(PortalInput):
    email: Annotated[str, Field(min_length=3, max_length=254)]
    contact_name: ShortText


class AccountUpdate(ReasonInput):
    status: Literal["active", "disabled"]


class TransferInput(ReasonInput):
    review_fingerprint: Hash
    assignment_id: StableId
    pending_request_ids: Annotated[list[UUID], Field(max_length=1000)]
    history_policy: Literal["remove", "explicit_grant"]
    history_days: Annotated[StrictInt, Field(ge=1, le=365)] | None = None


class RebindInput(ReasonInput):
    review_fingerprint: Hash
    identity_id: StableId


class MappingEntry(PortalInput):
    kind: Literal["sku", "model", "color"]
    source_key: Annotated[str, Field(min_length=1, max_length=128)]
    display_value: Annotated[str, Field(min_length=1, max_length=128)]
    item_id: UUID | None = None
    customer_sku: Annotated[str, Field(min_length=1, max_length=64)] | None = None


    @model_validator(mode="after")
    def validate_source_shape(self):
        if self.kind == "sku":
            if self.item_id is None or self.source_key != str(self.item_id):
                raise ValueError("SKU mappings require matching item_id and source_key")
        elif self.item_id is not None or self.customer_sku is not None:
            raise ValueError("Only a SKU mapping may specify item_id or customer_sku")
        return self


class MappingInput(PortalInput):
    base_version: Annotated[StrictInt, Field(ge=0)]
    entries: Annotated[list[MappingEntry], Field(max_length=15000)]


class EmptyInput(PortalInput):
    pass


class PaymentTerm(PortalInput):
    code: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    display_text: Annotated[str, Field(min_length=1, max_length=256)]
    deposit_percent: Annotated[str, StringConstraints(strict=True, pattern=r"^(0|[1-9][0-9]?|100)\.[0-9]{2}$")]
    # Customer-facing payment method name and its surcharge on (products + shipping).
    method_label: Annotated[str, Field(max_length=40)] = ""
    surcharge_percent: Annotated[str, StringConstraints(strict=True, pattern=r"^(0|[1-9][0-9]?)\.[0-9]{2}$")] = "0.00"

    @model_validator(mode="after")
    def validate_term(self):
        from decimal import Decimal
        import unicodedata
        if Decimal(self.deposit_percent) > 100:
            raise ValueError("Deposit percentage cannot exceed 100")
        for text in (self.display_text, self.method_label):
            if any(unicodedata.category(c).startswith("C") for c in text) or "<" in text or ">" in text:
                raise ValueError("Payment terms must be plain text")
        return self


_WHATSAPP_HOSTS = {"wa.me", "www.wa.me", "api.whatsapp.com"}
_INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com", "instagr.am", "www.instagr.am"}
_INSTAGRAM_RESERVED = set(
    "p reel reels stories explore accounts share direct tv channel about legal privacy terms directory nametag _n".split()
)


def _has_control(text):
    return any(unicodedata.category(char) in {"Cc", "Cf"} for char in text)


def _social_url(raw, hosts):
    if "\\" in raw or _has_control(raw):
        raise ValueError("Contact links cannot contain backslashes or control characters")
    value = raw.strip()
    url = urlsplit(value if re.match(r"^[a-z][a-z0-9+.-]*:", value, re.I) else "https://" + value)
    # Compare the full authority so even empty or default ports and userinfo are rejected.
    if url.scheme not in {"http", "https"} or url.netloc.lower() not in hosts:
        raise ValueError("Use an official WhatsApp or Instagram address")
    return url


def _whatsapp_number(raw):
    if not re.fullmatch(r"\+?[1-9][0-9]{6,14}", raw):
        raise ValueError("Use an international WhatsApp number")
    return "+" + raw.lstrip("+")


def normalize_whatsapp(number: str | None, link: str | None) -> tuple[str | None, str | None]:
    if number is not None and _has_control(number):
        raise ValueError("WhatsApp numbers cannot contain control characters")
    number = (number or "").strip() or None
    if number and not re.fullmatch(r"\+[1-9][0-9]{6,14}", number):
        raise ValueError("Use an international WhatsApp number starting with +")
    if not link or (not link.strip() and not _has_control(link)):
        return number, None
    url = _social_url(link, _WHATSAPP_HOSTS)
    path = url.path.removesuffix("/")
    query = parse_qsl(url.query, keep_blank_values=True)

    def parameter(name):
        return next((value for key, value in query if key == name), "")

    if url.hostname == "api.whatsapp.com":
        if path.lower() != "/send":
            raise ValueError("Use the official WhatsApp send address")
        linked_number = _whatsapp_number(parameter("phone").strip())
    else:
        short = re.fullmatch(r"/(message|qr)/([A-Za-z0-9]{6,32})", path, re.I | re.ASCII)
        if short:
            return number, f"https://wa.me/{short[1].lower()}/{short[2]}"
        linked_number = _whatsapp_number(path.removeprefix("/"))
    if number and number != linked_number:
        raise ValueError("The WhatsApp number and link must match")
    text = parameter("text")
    if _has_control(text) or len(text.strip()) > 100:
        raise ValueError("WhatsApp message must be at most 100 characters with no control characters")
    text = text.strip()
    if not text:
        return linked_number, None
    encoded = quote(text, safe="-_.!~*'()")
    normalized = f"https://wa.me/{linked_number[1:]}?text={encoded}"
    if len(normalized) > 300:
        raise ValueError("WhatsApp link must be at most 300 characters")
    return linked_number, normalized


def normalize_instagram(raw: str | None) -> str | None:
    if not raw:
        return None
    if _has_control(raw):
        raise ValueError("Instagram accounts cannot contain control characters")
    value = raw.strip()
    if not value:
        return None
    if value.lower() in _INSTAGRAM_HOSTS or any(char in value for char in "/:\\"):
        path = _social_url(value, _INSTAGRAM_HOSTS).path
        match = re.fullmatch(r"/(?:_u/)?([^/]+)/?", path, re.I | re.ASCII)
        if not match:
            raise ValueError("Use an Instagram profile address")
        value = match[1]
    else:
        value = value.removeprefix("@")
    if not re.fullmatch(r"[a-zA-Z0-9._]{1,30}", value):
        raise ValueError("Use an Instagram handle of at most 30 letters, digits, dots or underscores")
    value = value.lower()
    if value in _INSTAGRAM_RESERVED or value.startswith(".") or value.endswith(".") or ".." in value:
        raise ValueError("Use a personal Instagram profile handle")
    return value


_ContactText = Annotated[str, StringConstraints(strict=True)]
_ContactImageId = Annotated[str, StringConstraints(strict=True,
    pattern=r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")]


class SalesContact(PortalInput):
    user_id: StableId
    display_name: ShortText
    approved: bool = False
    email: Annotated[str, StringConstraints(strict=True, max_length=254,
        pattern=r"^[A-Za-z0-9.!#$%&'*+/=^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$")] | None = None
    whatsapp: Annotated[str, StringConstraints(strict=True, pattern=r"^\+[1-9][0-9]{6,14}$")] | None = None
    whatsapp_link: _ContactText | None = None
    instagram: _ContactText | None = None
    whatsapp_qr: _ContactImageId | None = None
    instagram_qr: _ContactImageId | None = None

    @field_validator("email", "whatsapp", "whatsapp_link", "instagram", "whatsapp_qr", "instagram_qr", mode="before")
    @classmethod
    def normalize_optional(cls, value):
        if not isinstance(value, str):
            return value
        if _has_control(value):
            raise ValueError("Contact details cannot contain control characters")
        return value.strip() or None

    @model_validator(mode="after")
    def validate_contact(self):
        if any(unicodedata.category(c).startswith("C") for c in self.display_name) or any(c in self.display_name for c in "<>"):
            raise ValueError("Contact display name must be plain text")
        self.whatsapp, self.whatsapp_link = normalize_whatsapp(self.whatsapp, self.whatsapp_link)
        self.instagram = normalize_instagram(self.instagram)
        if self.whatsapp_qr:
            self.whatsapp_qr = self.whatsapp_qr.lower()
        if self.instagram_qr:
            self.instagram_qr = self.instagram_qr.lower()
        if self.approved and not (self.email or self.whatsapp or self.whatsapp_link or self.instagram):
            raise ValueError("Approve at least one outward contact channel")
        if (self.whatsapp_qr and not (self.whatsapp or self.whatsapp_link)) or (self.instagram_qr and not self.instagram):
            raise ValueError("An uploaded QR image requires a matching contact channel")
        return self


class ShippingTier(PortalInput):
    max_grams: Annotated[StrictInt, Field(ge=1, le=1000000)]
    fee: Money


def _default_tiers():
    return [ShippingTier(max_grams=grams, fee=fee) for grams, fee in (
        (300, "40.00"), (600, "48.00"), (800, "56.00"), (1000, "64.00"),
        (1300, "72.00"), (1600, "80.00"), (1800, "88.00"), (2000, "96.00"))]


class AutoFees(PortalInput):
    """Weight-tiered shipping; orders above the last tier need a manual quote."""
    enabled: bool = False
    shipping_tiers: Annotated[list[ShippingTier], Field(min_length=1, max_length=20)] = Field(default_factory=_default_tiers)

    @model_validator(mode="after")
    def ascending_tiers(self):
        limits = [tier.max_grams for tier in self.shipping_tiers]
        if limits != sorted(set(limits)):
            raise ValueError("Shipping tiers must have strictly increasing weight limits")
        return self


class SitePolicy(PortalInput):
    sales_contacts: Annotated[list[SalesContact], Field(max_length=200)] = Field(default_factory=list)
    quote_valid_minutes: Annotated[StrictInt, Field(ge=1, le=30)] = 15
    proposal_valid_hours: Annotated[list[Annotated[StrictInt, Field(ge=1, le=168)]], Field(min_length=1, max_length=8)] = Field(default_factory=lambda: [24, 48])
    payment_terms: Annotated[list[PaymentTerm], Field(max_length=20)] = Field(default_factory=list)
    default_payment_term_code: str | None = None
    auto_fees: AutoFees = Field(default_factory=AutoFees)

    @model_validator(mode="after")
    def unique_and_default(self):
        if len({contact.user_id for contact in self.sales_contacts}) != len(self.sales_contacts):
            raise ValueError("An employee may have only one approved contact profile")
        codes = [term.code for term in self.payment_terms]
        if len(set(codes)) != len(codes) or len(set(self.proposal_valid_hours)) != len(self.proposal_valid_hours):
            raise ValueError("Policy choices must be unique")
        if self.default_payment_term_code is not None and self.default_payment_term_code not in codes:
            raise ValueError("Default payment term must be one of the configured choices")
        if codes and self.default_payment_term_code is None:
            raise ValueError("Choose a default payment term")
        return self


class AccessRequestInput(PortalInput):
    full_name: ShortText
    phone: Annotated[str, Field(min_length=3, max_length=40)]
    email: Annotated[str, StringConstraints(strict=True, min_length=3, max_length=254)]


class AccessRequestReview(ReasonInput):
    decision: Literal["approve", "reject"]
    access_id: UUID | None = None


class SiteUpdate(ReasonInput):
    name: ShortText
    status: Literal["enabled", "disabled"]
    policy: SitePolicy

    @model_validator(mode="after")
    def enabled_requires_terms(self):
        if self.status == "enabled" and not self.policy.payment_terms:
            raise ValueError("Configure approved payment terms before enabling the site")
        return self


StockDecimal = Annotated[str, StringConstraints(strict=True, pattern=r"^(0|[1-9][0-9]{0,7})(\.[0-9]{1,6})?$")]


class CatalogConfiguration(ReasonInput):
    display_name: Annotated[str, Field(min_length=1, max_length=128)]
    color_name: Annotated[str, Field(min_length=1, max_length=128)]
    inventory_unit: Annotated[str, Field(min_length=1, max_length=32)]
    sale_unit: Annotated[str, Field(min_length=1, max_length=32)]
    conversion_factor: StockDecimal
    safety_buffer: StockDecimal
    min_qty: Quantity
    step_qty: Quantity

    @model_validator(mode="after")
    def validate_catalog_configuration(self):
        from decimal import Decimal
        import unicodedata
        if Decimal(self.conversion_factor) <= 0 or self.min_qty % self.step_qty:
            raise ValueError("Conversion must be positive and minimum a multiple of step")
        for value in (self.display_name, self.color_name, self.inventory_unit, self.sale_unit):
            if any(unicodedata.category(c).startswith("C") or c in "<>" for c in value):
                raise ValueError("Catalog labels must be plain text")
        return self


class CatalogImport(CatalogConfiguration):
    standard_fingerprint: Hash
    product_id: StableId
    sku_id: StableId
    product_kind: Literal["hair", "accessory"]


class CatalogUpdate(CatalogConfiguration):
    status: Literal["draft", "published", "disabled"]


class NotificationRetryInput(ReasonInput):
    fingerprint: Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]


class CatalogImageInput(ReasonInput):
    asset_id: StableId | None
    asset_reference: Annotated[str, StringConstraints(strict=True, max_length=64,
        pattern=r"^[1-9][0-9]{0,19}:[A-Za-z0-9_-]{43}$")] | None = None

    @model_validator(mode="after")
    def require_preview_reference(self):
        if self.asset_id is not None and (self.asset_reference is None or self.asset_reference.split(':')[0] != self.asset_id):
            raise ValueError("Choose and preview the exact asset version before binding")
        if self.asset_id is None and self.asset_reference is not None:
            raise ValueError("Removing an image must not specify an asset version")
        return self


Grade = Literal["standard", "super", "ultra"]
PlainLabel = Annotated[str, Field(min_length=1, max_length=128)]


def _plain(*values):
    import unicodedata
    for value in values:
        if value is not None and any(unicodedata.category(c).startswith("C") or c in "<>" for c in value):
            raise ValueError("Labels must be plain text")


class FamilyUpdate(ReasonInput):
    display_name: PlainLabel
    unit_weight_grams: StockDecimal | None
    min_qty: Quantity
    step_qty: Quantity
    out_of_stock_below: StockDecimal
    allowed_grades: Annotated[list[Grade], Field(min_length=1, max_length=3)] | None
    sort_order: Annotated[StrictInt, Field(ge=0, le=9999)]
    status: Literal["enabled", "disabled"]

    @model_validator(mode="after")
    def validate_family(self):
        from decimal import Decimal
        _plain(self.display_name)
        if (self.unit_weight_grams is None) != (self.allowed_grades is None):
            raise ValueError("单位克重和工艺档位须同时填写或同时留空。")
        if (self.unit_weight_grams is not None and Decimal(self.unit_weight_grams) <= 0) or self.min_qty % self.step_qty:
            raise ValueError("Unit weight must be positive and minimum a multiple of step")
        if self.allowed_grades is not None and len(set(self.allowed_grades)) != len(self.allowed_grades):
            raise ValueError("Grades must not repeat")
        return self


class FamilyAssign(ReasonInput):
    item_ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]
    family_code: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z0-9_]{1,32}$")] | None
    grade: Grade | None
    option_values: Annotated[list[PlainLabel], Field(min_length=1, max_length=3)] | None = None

    @model_validator(mode="after")
    def validate_assignment(self):
        if self.option_values is not None:
            _plain(*self.option_values)
            if self.family_code is None or self.grade is not None:
                raise ValueError("Option values require a family and cannot be combined with a grade")
        elif (self.family_code is None) != (self.grade is None):
            raise ValueError("Assign family and grade together, or clear both")
        if len(set(self.item_ids)) != len(self.item_ids):
            raise ValueError("Items must not repeat")
        return self


class SwatchUpdate(CatalogImageInput):
    """asset_id=None with keep_image=True edits labels only; keep_image=False removes the image."""
    color_code: Annotated[str, Field(min_length=1, max_length=64)]
    display_name: Annotated[str, Field(max_length=128)] | None = None
    status: Literal["enabled", "disabled"]
    keep_image: bool = False

    @model_validator(mode="after")
    def validate_swatch(self):
        _plain(self.color_code, self.display_name)
        if self.keep_image and self.asset_id is not None:
            raise ValueError("Choose either a new image or keep the current one")
        return self


PriceAmountText = Annotated[str, StringConstraints(strict=True, pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{4}$")]
PriceBasisHash = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{64}$")]


class CustomerPricePercentage(PortalInput):
    mode: Literal["standard", "current"]
    percent: Annotated[str, StringConstraints(strict=True, pattern=r"^-?(?:0|[1-9][0-9]{0,7})\.[0-9]{4}$")]
    basis_price: PriceAmountText | None = None


class CustomerItemPrice(PortalInput):
    item_id: UUID
    unit_price: PriceAmountText | None
    basis_hash: PriceBasisHash
    percentage: CustomerPricePercentage | None = None
    recalculate: bool = False

    @field_validator("unit_price")
    @classmethod
    def positive_price(cls, value):
        from decimal import Decimal
        if value is not None and Decimal(value) <= 0:
            raise ValueError("Price must be positive")
        return value


class CustomerPricesInput(PortalInput):
    items: Annotated[list[CustomerItemPrice], Field(min_length=1, max_length=5000)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    risk_confirmed: Annotated[bool, Field(strict=True)] = False
    confirmed_requests: Annotated[list[PriceBasisHash], Field(max_length=5000)] = Field(default_factory=list)


AssetReference = Annotated[str, StringConstraints(strict=True, max_length=64,
    pattern=r"^[1-9][0-9]{0,19}:[A-Za-z0-9_-]{43}$")]


class ColorVideoBindItem(PortalInput):
    public_id: UUID | None = None
    family_public_id: UUID
    grade: Grade
    color_key: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64)]
    video_asset_id: StableId
    video_reference: AssetReference
    cover_asset_id: StableId
    cover_reference: AssetReference
    shot_grade: Grade
    expected_version: Annotated[StrictInt, Field(ge=1)] | None


class ColorVideoBatchBind(ReasonInput):
    items: Annotated[list[ColorVideoBindItem], Field(min_length=1, max_length=500)]


class ColorVideoBatchPreview(ReasonInput):
    product_code: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z0-9_]{1,32}$")] | None = None
    reason: Annotated[str, StringConstraints(strict=True, max_length=500)] = ""
