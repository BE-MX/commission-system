"""Pydantic schemas for order invoice management."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Optional

from pydantic import BeforeValidator, BaseModel, Field, field_validator, model_validator

from app.invoice.shipping_policy import normalize_alibaba_order_no, normalize_paypal_invoice_no

PayPalInvoiceNo = Annotated[str | None, BeforeValidator(normalize_paypal_invoice_no)]


class CustomerSearchItem(BaseModel):
    company_id: str
    company_name: str
    country_name: Optional[str] = None


class ProductFilterQuery(BaseModel):
    model: Optional[str] = None
    color: Optional[str] = None
    size: Optional[str] = None
    unit: Optional[str] = None


class ProductFilterOptions(BaseModel):
    models: list[str] = []
    colors: list[str] = []
    sizes: list[str] = []
    units: list[str] = []


class ProductMatchItem(BaseModel):
    product_id: int
    sku_id: Optional[int] = None
    sku_count: int = 0
    product_name: str
    product_display: str
    model: str
    color: str
    size: str
    unit: str
    price_per_piece: Optional[Decimal] = None
    price_source: str = "missing"


class ProductMatchResponse(BaseModel):
    is_unique: bool
    item: Optional[ProductMatchItem] = None
    matches: list[ProductMatchItem] = []


class InvoiceImportRow(BaseModel):
    source_row: int = Field(..., ge=1)
    product: str = Field(..., max_length=256)
    length: str = Field(..., max_length=128)
    color: str = Field(..., max_length=128)
    weight: str = Field(..., max_length=64)
    quantity: int | str
    unit_price: Decimal | str
    product_no: Optional[str] = Field(None, max_length=64)


class InvoiceImportPreviewRequest(BaseModel):
    customer_id: str = Field(..., min_length=1, max_length=64)
    order_type: str = Field(..., pattern="^(stock|production|presale)$")
    currency: str = Field(..., pattern="^[A-Z]{3}$")
    rows: list[InvoiceImportRow] = Field(..., min_length=1, max_length=200)

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value):
        return str(value or "").strip().upper()


class ScreenshotExtractedItem(BaseModel):
    model_config = {"extra": "forbid"}

    source_row: int = Field(..., ge=1, le=200)
    product_no: Optional[str] = Field(None, max_length=64)
    product_name: Optional[str] = Field(None, max_length=512)
    product_display: Optional[str] = Field(None, max_length=256)
    product_model: Optional[str] = Field(None, max_length=128)
    length: Optional[str] = Field(None, max_length=128)
    color: Optional[str] = Field(None, max_length=128)
    weight: Optional[str] = Field(None, max_length=64)
    quantity: Optional[int] = Field(None, gt=0)
    unit_price: Optional[Decimal] = Field(None, ge=0)
    subtotal: Optional[Decimal] = Field(None, ge=0)
    confidence: float = Field(default=0, ge=0, le=1)


class ScreenshotExtraction(BaseModel):
    model_config = {"extra": "forbid"}

    order_name: Optional[str] = Field(None, max_length=256)
    order_status: Optional[str] = Field(None, max_length=64)
    customer_name: Optional[str] = Field(None, max_length=256)
    salesperson_name: Optional[str] = Field(None, max_length=100)
    department_name: Optional[str] = Field(None, max_length=100)
    order_date: Optional[date] = None
    currency: Optional[str] = Field(None, pattern="^[A-Z]{3}$")
    order_amount: Optional[Decimal] = Field(None, ge=0)
    product_amount: Optional[Decimal] = Field(None, ge=0)
    shipping_fee_amount: Optional[Decimal] = Field(
        None, ge=0, max_digits=14, decimal_places=2,
    )
    handling_fee_amount: Optional[Decimal] = Field(
        None, ge=0, max_digits=14, decimal_places=2,
    )
    packaging_fee_amount: Optional[Decimal] = Field(
        None, ge=0, max_digits=14, decimal_places=2,
    )
    additional_fee_amount: Optional[Decimal] = Field(
        None, ge=0, max_digits=14, decimal_places=2,
        description="兼容旧预览；费用解析时忽略该总额",
    )
    items: list[ScreenshotExtractedItem] = Field(default_factory=list, max_length=200)
    confidence: dict[str, float] = Field(default_factory=dict)

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_optional_currency(cls, value):
        normalized = str(value or "").strip().upper()
        return normalized or None

    @field_validator(
        "shipping_fee_amount", "handling_fee_amount",
        "packaging_fee_amount", "additional_fee_amount",
        mode="before",
    )
    @classmethod
    def _normalize_optional_fee(cls, value):
        if value is None or str(value).strip() == "":
            return None
        try:
            amount = Decimal(str(value)).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            return None
        if not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99"):
            return None
        return amount

    @field_validator("confidence")
    @classmethod
    def _validate_confidence(cls, value):
        if any(not 0 <= float(score) <= 1 for score in value.values()):
            raise ValueError("confidence 必须在 0 到 1 之间")
        return value

    @model_validator(mode="after")
    def _unique_source_rows(self):
        rows = [item.source_row for item in self.items]
        if len(rows) != len(set(rows)):
            raise ValueError("产品明细 source_row 不能重复")
        return self


class ScreenshotProductSelection(BaseModel):
    source_row: int = Field(..., ge=1, le=200)
    product_id: int = Field(..., gt=0)
    sku_id: int = Field(..., gt=0)


class ScreenshotResolveRequest(BaseModel):
    extraction: ScreenshotExtraction
    source_image_sha256: str = Field(..., min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")
    order_type: str = Field(default="stock", pattern="^(stock|production|presale)$")
    customer_id: Optional[str] = Field(None, max_length=64)
    sales_user_id: Optional[int] = Field(None, gt=0)
    product_selections: list[ScreenshotProductSelection] = Field(default_factory=list, max_length=200)
    custom_rows: list[int] = Field(default_factory=list, max_length=200)


class InvoiceSemifinishedPlanItem(BaseModel):
    model_config = {"extra": "forbid"}

    material_id: int = Field(..., gt=0)
    quantity_grams: Decimal = Field(..., gt=0, max_digits=14, decimal_places=3)


class InvoiceItemGroupPayload(BaseModel):
    key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(..., min_length=1, max_length=64)
    sort_order: int = Field(default=0, ge=0)


class InvoiceItemGroupAssignment(BaseModel):
    id: int = Field(..., gt=0)
    group_key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")


class InvoiceItemGroupsUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    expected_authority_epoch: int | None = Field(None, ge=1)

    item_groups: list[InvoiceItemGroupPayload] = Field(..., max_length=100)
    items: list[InvoiceItemGroupAssignment] = Field(default_factory=list)
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_groups_version: str = Field(pattern=r"^[a-f0-9]{64}$")


class InvoiceItemPayload(BaseModel):
    # 编辑时回传既有行 id，用于跨保存传承 xiaoman_unique_id（OKKI 编辑推单按行更新）
    id: Optional[int] = None
    local_sku_id: Optional[int] = Field(None, gt=0)
    commercial_kind: str = Field(default="bulk", pattern="^(bulk|sample)$")
    group_key: Optional[str] = Field(None, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    product_kind: str = Field(default="hair", pattern="^(hair|accessory)$")
    item_type: str = Field(default="stock", pattern="^(stock|custom)$")
    product_id: Optional[int] = None
    sku_id: Optional[int] = None
    product_name: str = Field(default="", max_length=512)
    product_display: str = Field(..., max_length=256)
    net_weight_grams: Optional[str] = Field(None, max_length=64)
    curl: Optional[str] = Field(None, max_length=64)
    model: Optional[str] = Field(None, max_length=200)
    color: str = Field(..., max_length=128)
    length: Optional[str] = Field(None, max_length=128)
    quantity: int = Field(..., gt=0)
    price_per_piece: Optional[Decimal] = Field(
        None, ge=0, max_digits=12, decimal_places=4,
    )
    discount_amount: Decimal = Field(default=Decimal("0"), le=0)
    price_source: str = Field(default="manual", max_length=32)
    semifinished_enabled: bool = False
    semifinished_plan: list[InvoiceSemifinishedPlanItem] = Field(default_factory=list, max_length=20)

    @field_validator("discount_amount", mode="before")
    @classmethod
    def _normalize_line_discount(cls, value):
        if value is None or value == "":
            return Decimal("0")
        return -abs(Decimal(str(value)))


class AccessoryPricePayload(BaseModel):
    id: Optional[int] = None
    product_id: int | str
    sku_id: int | str
    accessory_name: str = Field(..., min_length=1, max_length=256)
    accessory_model: str | None = Field(default=None, max_length=200)
    accessory_color: str | None = Field(default=None, max_length=128)
    price: Decimal = Field(..., gt=0, max_digits=12, decimal_places=4)
    currency: str = Field(default="USD", pattern="^[A-Z]{3}$")


from app.receipt.schemas import ReceiptDraft


class _InvoiceHeaderPayload(BaseModel):
    transaction_route: Optional[str] = Field(None, pattern="^(legacy|local)$")
    expected_authority_epoch: Optional[int] = Field(None, ge=1)
    expected_commerce_version: Optional[int] = Field(None, ge=0)
    request_key: Optional[str] = Field(None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9:_./-]+$")
    local_customer_id: Optional[int] = Field(None, gt=0)
    local_deposit_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    local_deposit_charge: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    commercial_source: str = Field(default="unknown", pattern="^(alibaba_inquiry|alibaba_ecosystem|social_owned|social_assigned|referral|website|other|unknown)$")
    is_private_order: bool = False
    receipt_draft: ReceiptDraft | None = None
    # 发票号开放编辑：None/空串 = 新建时按规则生成、编辑时保持原号
    invoice_no: Optional[str] = Field(None, max_length=64)
    sales_user_id: Optional[int] = Field(None, gt=0)
    customer_id: str = Field(..., max_length=64)
    customer_name: str = Field(..., max_length=256)
    customer_grade: Optional[str] = Field(None, pattern="^[SABCDE]$")
    order_type: str = Field(default="stock", pattern="^(stock|production|presale)$")
    contact_name: Optional[str] = Field(None, max_length=256)
    contact_phone: Optional[str] = Field(None, max_length=100)
    contact_email: Optional[str] = Field(None, max_length=256)
    delivery_address: Optional[str] = None
    sales_user_name: Optional[str] = Field(None, max_length=100)
    sales_phone: Optional[str] = Field(None, max_length=100)
    sales_email: Optional[str] = Field(None, max_length=256)
    # 指定跟单员（仅传 ID；姓名快照由服务端按 ark_users 回填，不信客户端文本）
    merchandiser_id: Optional[int] = Field(None, gt=0)
    invoice_date: date
    currency: str = Field(default="USD", pattern="^[A-Z]{3}$")
    express_channel: Optional[str] = Field(None, max_length=64)
    shipping_fee: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=14, decimal_places=2,
    )
    surcharge_name: Optional[str] = Field(None, max_length=128)
    surcharge_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=14, decimal_places=2,
    )
    payment_term: Optional[str] = Field(None, max_length=256)
    internal_payment_method: Optional[str] = Field(None, max_length=64)
    alibaba_order_no: Annotated[str | None, BeforeValidator(normalize_alibaba_order_no)] = None
    paypal_invoice_no: PayPalInvoiceNo = None
    internal_discount: Optional[Decimal] = Field(None, le=0)
    packaging_quantity: int = Field(default=0, ge=0)
    internal_accessory: Optional[Decimal] = Field(
        None, ge=0, max_digits=14, decimal_places=2,
    )
    internal_received: Optional[Decimal] = Field(None, ge=0)
    internal_balance: Optional[Decimal] = Field(None, ge=0)
    internal_shipping_type: Optional[str] = Field(None, max_length=64)
    # OKKI 必填业务标记（1是/0否；None=服务端按兜底规则自动判定）
    okki_new_deal: Optional[int] = Field(None, ge=0, le=1)
    okki_free_shipping: Optional[int] = Field(None, ge=0, le=1)
    okki_first_return: Optional[int] = Field(None, ge=0, le=1)
    inspection_requirement: Optional[str] = Field(None, pattern="^(single|detail)$")

    @field_validator("inspection_requirement", mode="before")
    @classmethod
    def _require_inspection_selection(cls, value):
        if value is None:
            raise ValueError("请选择检验要求")
        return value

    remark: Optional[str] = None
    source_type: str = Field(default="manual", pattern="^(manual|okki_screenshot|external_api|portal)$")
    source_order_id: Optional[str] = Field(None, max_length=64)
    source_order_no: Optional[str] = Field(None, max_length=64)
    source_order_name: Optional[str] = Field(None, max_length=256)
    source_image_sha256: Optional[str] = Field(None, min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")
    source_preview_token: Optional[str] = Field(None, max_length=2048)
    items: list[InvoiceItemPayload] = Field(default_factory=list)
    item_groups: Optional[list[InvoiceItemGroupPayload]] = Field(default=None, max_length=100)
    expected_groups_version: Optional[str] = Field(None, pattern=r"^[a-f0-9]{64}$")

    @field_validator("customer_id", mode="before")
    @classmethod
    def _coerce_customer_id(cls, value):
        return "" if value is None else str(value)

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value):
        return str(value or "").strip().upper()

    @field_validator("internal_discount", mode="before")
    @classmethod
    def _normalize_order_discount(cls, value):
        if value is None or value == "":
            return None
        return -abs(Decimal(str(value)))


class InvoiceCreate(_InvoiceHeaderPayload):
    pass


class InvoiceUpdate(_InvoiceHeaderPayload):
    expected_presale_shipped: dict[int, int] | None = None


class InvoiceItemResponse(InvoiceItemPayload):
    id: int
    total_price: Decimal
    sort_order: int
    created_at: datetime
    standard_price: Optional[Decimal] = None
    customer_price: Optional[Decimal] = None
    custom_product_id: Optional[int] = None

    model_config = {"from_attributes": True}


class InvoiceListItem(BaseModel):
    id: int
    invoice_no: str
    order_type: str
    customer_id: str
    customer_name: str
    invoice_date: date
    currency: str
    status: str
    sync_status: str
    source_type: str = "manual"
    source_order_id: Optional[str] = None
    source_order_no: Optional[str] = None
    total_amount: Decimal
    item_count: int
    created_at: datetime


class InvoiceDetail(InvoiceListItem):
    customer_grade: Optional[str] = None
    paypal_invoice_no: str | None = None
    remark: Optional[str] = None
    xiaoman_order_id: Optional[str] = None
    xiaoman_order_no: Optional[str] = None
    sync_error: Optional[str] = None
    synced_at: Optional[datetime] = None
    updated_at: datetime
    items: list[InvoiceItemResponse]
    item_groups: list[InvoiceItemGroupPayload] = Field(default_factory=list)
    item_groups_version: str


class ValidationIssue(BaseModel):
    field: str
    message: str


class InvoiceValidationResponse(BaseModel):
    ok: bool
    issues: list[ValidationIssue] = []
