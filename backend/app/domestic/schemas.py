"""内贸订单 — Pydantic schemas"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from app.domestic.constants import ADJUSTMENT_VOUCHER_LIMIT


# ── 客户 ──────────────────────────────────────────────


class CommissionAllocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(..., gt=0)
    rate: Decimal = Field(..., gt=0, le=1, max_digits=5, decimal_places=4)


class CustomerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop_name: str = Field(..., min_length=1, max_length=120, description="客户店名")
    custom_code: str | None = Field(None, max_length=64, description="客户自定义编码")
    province: str | None = Field(None, max_length=64)
    city: str | None = Field(None, max_length=64)
    contact: str | None = Field(None, max_length=60)
    phone: str | None = Field(None, max_length=40)
    address: str | None = Field(None, max_length=255)
    customer_source: str | None = Field(None, max_length=32, description="客户来源（字典 domestic_customer_source）")
    store_type: str | None = Field(None, max_length=32, description="门店类型（字典 domestic_store_type）")
    customer_level: str | None = Field(None, max_length=8, description="客户等级（字典 domestic_customer_level）")
    lifecycle_status: str | None = Field(None, max_length=16, description="客户状态（字典 domestic_customer_lifecycle）")
    owner_user_id: int | None = Field(None, gt=0, description="归属销售（ark_users.id）")
    first_contact_date: date | None = None
    first_order_date: date | None = None
    last_order_date: date | None = None
    total_order_count: int | None = Field(None, ge=0, description="累计订单数（历史档案口径）")
    total_sales_amount: Decimal | None = Field(
        None, ge=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2,
        description="累计销售额（历史档案口径）",
    )
    remark: str | None = Field(None, max_length=500)
    settle_mode: Literal["prepay", "credit"] = Field(
        "prepay", description="prepay=先充值后下单,credit=先下单后付款"
    )

    @field_validator("shop_name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("客户店名不能为空")
        return v

    @field_validator(
        "custom_code", "province", "city", "contact", "phone", "address",
        "customer_source", "store_type", "customer_level", "lifecycle_status", "remark",
    )
    @classmethod
    def _strip_optional(cls, v: str | None) -> str | None:
        value = v.strip() if isinstance(v, str) else v
        return value or None


class CustomerManagementCreate(CustomerCreate):
    """客户管理手工新增需要完整的客户档案；下单就地建档走独立链路。"""

    custom_code: str = Field(..., max_length=64)
    contact: str = Field(..., max_length=60)
    phone: str = Field(..., max_length=40)
    province: str = Field(..., max_length=64)
    city: str = Field(..., max_length=64)
    owner_user_id: int = Field(..., gt=0)
    customer_source: str = Field(..., max_length=32)
    customer_level: str = Field(..., max_length=8)
    lifecycle_status: str = Field(..., max_length=16)
    store_type: str = Field(..., max_length=32)
    first_contact_date: date
    first_order_date: date
    last_order_date: date

    @model_validator(mode="after")
    def _require_profile(self):
        required = {
            "custom_code": "客户编码", "contact": "联系人", "phone": "手机号",
            "province": "省份", "city": "城市", "owner_user_id": "归属销售",
            "customer_source": "客户来源", "customer_level": "客户等级",
            "lifecycle_status": "客户状态", "store_type": "门店类型",
            "first_contact_date": "首次联系", "first_order_date": "首次下单",
            "last_order_date": "最近下单",
        }
        for field, label in required.items():
            if getattr(self, field) is None:
                raise ValueError(f"{label}不能为空")
        return self


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    commission_allocations: list[CommissionAllocation] | None = Field(None, min_length=1, max_length=2)

    shop_name: str | None = Field(None, min_length=1, max_length=120)
    custom_code: str | None = Field(None, max_length=64)
    province: str | None = Field(None, max_length=64)
    city: str | None = Field(None, max_length=64)
    contact: str | None = Field(None, max_length=60)
    phone: str | None = Field(None, max_length=40)
    address: str | None = Field(None, max_length=255)
    customer_source: str | None = Field(None, max_length=32)
    store_type: str | None = Field(None, max_length=32)
    customer_level: str | None = Field(None, max_length=8)
    lifecycle_status: str | None = Field(None, max_length=16)
    owner_user_id: int | None = Field(None, gt=0, description="归属销售；null=暂不归属")
    first_contact_date: date | None = None
    first_order_date: date | None = None
    last_order_date: date | None = None
    total_order_count: int | None = Field(None, ge=0)
    total_sales_amount: Decimal | None = Field(
        None, ge=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2,
    )
    remark: str | None = Field(None, max_length=500)
    status: int | None = Field(None, ge=0, le=1)
    settle_mode: Literal["prepay", "credit"] | None = None

    @field_validator(
        "custom_code", "province", "city", "contact", "phone", "address",
        "customer_source", "store_type", "customer_level", "lifecycle_status", "remark",
    )
    @classmethod
    def _strip_optional(cls, v: str | None) -> str | None:
        value = v.strip() if isinstance(v, str) else v
        return value or None


class CustomerRechargeCreate(BaseModel):
    amount: Decimal = Field(
        ...,
        gt=0,
        le=Decimal("999999999999.99"),
        max_digits=14,
        decimal_places=2,
    )
    remark: str | None = Field(None, max_length=500)
    request_id: str = Field(..., min_length=8, max_length=64, description="客户端幂等键")

    @field_validator("request_id", mode="before")
    @classmethod
    def _strip_request_id(cls, v: str) -> str:
        return v.strip() if isinstance(v, str) else v


def _check_voucher_count(value):
    if isinstance(value, list) and len(value) > ADJUSTMENT_VOUCHER_LIMIT:
        raise ValueError(f"最多上传 {ADJUSTMENT_VOUCHER_LIMIT} 张凭证图片")
    return value


def _check_unique_vouchers(value):
    if len(value) != len(set(value)):
        raise ValueError("凭证图片不能重复")
    return value


VoucherIds = Annotated[list[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]],
                       Field(max_length=ADJUSTMENT_VOUCHER_LIMIT),
                       BeforeValidator(_check_voucher_count), AfterValidator(_check_unique_vouchers)]
VoucherIndexes = Annotated[list[Annotated[int, Field(ge=0, lt=ADJUSTMENT_VOUCHER_LIMIT)]],
                           Field(max_length=ADJUSTMENT_VOUCHER_LIMIT),
                           BeforeValidator(_check_voucher_count), AfterValidator(_check_unique_vouchers)]


class FundRequestResubmit(BaseModel):
    model_config = {"extra": "forbid"}
    amount: Decimal = Field(..., ge=Decimal("-999999999999.99"), le=Decimal("999999999999.99"),
                            max_digits=14, decimal_places=2)
    request_id: str = Field(..., min_length=8, max_length=64, pattern=r"^\S+$")
    remark: str | None = Field(None, max_length=500)
    change_membership: bool = False
    membership_level: Literal["silver", "black", "supreme"] | None = None
    voucher_ids: VoucherIds = Field(default_factory=list)
    keep_voucher_indexes: VoucherIndexes | None = None

    @model_validator(mode="after")
    def validate_membership(self):
        if not self.change_membership and self.membership_level is not None:
            raise ValueError("未选择调整会员等级")
        self.remark = (self.remark or "").strip() or None
        return self

    @field_validator("request_id", mode="before")
    @classmethod
    def _strip_request_id(cls, v: str) -> str:
        return v.strip() if isinstance(v, str) else v


class CustomerInitialize(BaseModel):
    """老客户建档时一次性写入期初余额与会员等级；已有流水后一律走临时调整。"""

    model_config = ConfigDict(extra="forbid")

    balance: Decimal = Field(
        Decimal("0"), ge=0, le=Decimal("999999999999.99"),
        max_digits=14, decimal_places=2,
    )
    membership_level: Literal["silver", "black", "supreme"] | None = None
    remark: str | None = Field(None, max_length=500)

    @field_validator("remark")
    @classmethod
    def _strip_remark(cls, v: str | None) -> str | None:
        value = v.strip() if isinstance(v, str) else v
        return value or None


class CustomerAdjust(BaseModel):
    """临时调整余额（有符号）与/或会员等级。等级是临时覆盖，下次充值仍按金额重新核定。"""

    model_config = ConfigDict(extra="forbid")

    amount: Decimal = Field(
        Decimal("0"), ge=Decimal("-999999999999.99"), le=Decimal("999999999999.99"),
        max_digits=14, decimal_places=2,
        description="余额调整额：正加负减，0 表示不动余额",
    )
    membership_level: Literal["silver", "black", "supreme"] | None = Field(
        None, description="传入才修改；null=取消会员",
    )
    remark: str = Field(..., min_length=2, max_length=500)
    request_id: str = Field(..., min_length=8, max_length=64, description="客户端幂等键")
    voucher_ids: VoucherIds = Field(default_factory=list, description="按显示顺序排列的已上传凭证编号")

    @field_validator("remark", "request_id", mode="before")
    @classmethod
    def _strip_text(cls, v: str) -> str:
        return v.strip() if isinstance(v, str) else v


class ReviewRemark(BaseModel):
    """审核意见（通过可空，驳回必填——服务端按端点再校）。"""

    model_config = ConfigDict(extra="forbid")

    remark: str | None = Field(None, max_length=500)

    @field_validator("remark", mode="before")
    @classmethod
    def _strip_remark(cls, v: str | None) -> str | None:
        value = v.strip() if isinstance(v, str) else v
        return value or None


class ReviewDecision(BaseModel):
    """审核决定：approve=通过 / reject=驳回（驳回必须写原因，服务端再校）。"""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    review_version: int = Field(..., ge=0, description="页面所见价格审核轮次")
    remark: str | None = Field(None, max_length=500, description="审核意见；驳回必填（≥2 字）")

    @field_validator("remark", mode="before")
    @classmethod
    def _strip_remark(cls, v: str | None) -> str | None:
        value = v.strip() if isinstance(v, str) else v
        return value or None


# ── 产品属性 ──────────────────────────────────────────
class ReviewWithdraw(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_version: int = Field(..., ge=0)


class ProductAttrs(BaseModel):
    """产品属性组合 —— 这组值唯一决定一个内贸产品"""

    require_hair_style: ClassVar[bool] = True
    product_type: Literal["cap", "piece"] = Field(..., description="cap=头套,piece=发片")
    craft: str = Field(..., min_length=1, max_length=64, description="头套工艺 / 发片工艺尺寸")
    net_color: str | None = Field(None, max_length=64, description="网底颜色（仅头套）")
    size: str | None = Field(None, max_length=64, description="尺寸（仅头套）")
    length: str = Field(..., min_length=1, max_length=32, description="长度")
    density: str | None = Field(None, max_length=32, description="发量（仅 15 厘米头套）")
    hair_style_series: str | None = Field(None, max_length=64, description="发型系列（仅头套）")

    @field_validator("craft", "net_color", "size", "length", "density", "hair_style_series")
    @classmethod
    def _strip(cls, v):
        value = v.strip() if isinstance(v, str) else v
        return value or None

    @model_validator(mode="after")
    def _normalize_conditional_attrs(self):
        if not self.craft or not self.length:
            raise ValueError("工艺和发长不能为空")
        if self.product_type == "piece":
            # 发片的 craft 已合并工艺/尺寸，其他头套属性不参与产品身份。
            self.net_color = None
            self.size = None
            self.density = None
            self.hair_style_series = None
            return self
        if not self.size:
            raise ValueError("头套尺码不能为空")
        if self.require_hair_style and not self.hair_style_series:
            raise ValueError("头套发型系列不能为空")
        if self.length == "15厘米":
            if not self.density:
                raise ValueError("15厘米头套必须填写发量")
        else:
            self.density = None
        return self


class ProductionProductAttrs(ProductAttrs):
    """毛坯规格不包含发型系列；业务产品仍使用 ProductAttrs 校验。"""

    require_hair_style: ClassVar[bool] = False


class BasePriceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_price: Decimal = Field(
        ...,
        gt=0,
        le=Decimal("999999999999.99"),
        max_digits=14,
        decimal_places=2,
    )


class PricingQuoteItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_key: str = Field(..., min_length=1, max_length=64)
    product_id: int | None = Field(None, gt=0)
    attrs: ProductAttrs | None = None

    @field_validator("client_key", mode="before")
    @classmethod
    def _strip_client_key(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _validate_product_identity(self):
        if (self.product_id is None) == (self.attrs is None):
            raise ValueError("product_id 与 attrs 必须且只能填写一个")
        return self


class PricingQuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: int | None = Field(None, gt=0)
    items: list[PricingQuoteItem] = Field(..., min_length=1, max_length=50)

    @model_validator(mode="after")
    def _validate_unique_client_keys(self):
        client_keys = [item.client_key for item in self.items]
        if len(client_keys) != len(set(client_keys)):
            raise ValueError("client_key 不能重复")
        return self


class CraftRouteUpsert(BaseModel):
    product_type: Literal["cap", "piece"]
    craft: str = Field(..., min_length=1, max_length=64)
    route_id: int = Field(..., gt=0)


class ProductRouteRebind(BaseModel):
    route_id: int | None = Field(None, description="null = 解绑")


class RouteRuleOptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,31}$")
    label: str = Field(..., min_length=1, max_length=64)
    skip_process_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("结果名称不能为空")
        return value


class RouteRuleConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    options: list[RouteRuleOptionInput] = Field(..., min_length=2, max_length=20)


class RouteRuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    process_id: int = Field(..., gt=0)
    rule_type: Literal["decision", "optional"]
    config: RouteRuleConfigInput | None = None

    @model_validator(mode="after")
    def _config_matches_type(self):
        if self.rule_type == "decision" and self.config is None:
            raise ValueError("分流判定必须配置结果选项")
        if self.rule_type == "optional" and self.config is not None:
            raise ValueError("可选工序不能配置结果选项")
        return self


class RouteRuleSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[RouteRuleInput] = Field(default_factory=list, max_length=100)


class RouteConfigurationStepInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    process_id: int = Field(..., gt=0)


class RouteConfigurationSaveRequest(BaseModel):
    """同时保存共享路线步骤与内贸条件规则，避免两个全量接口互相冲掉数据。"""

    model_config = ConfigDict(extra="forbid")

    steps: list[RouteConfigurationStepInput] = Field(default_factory=list, max_length=100)
    rules: list[RouteRuleInput] = Field(default_factory=list, max_length=100)


# ── 订单 ──────────────────────────────────────────────

_IMG_FIELD = Field(default_factory=list, description="图片相对路径列表")


class ExpectedQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original_price: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    base_price_version: int = Field(..., ge=1)
    discount_price: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)
    membership_level: Literal["silver", "black", "supreme"] | None
    pricing_rule: Literal[
        "base_price",
        "member_fixed",
        "member_fixed_capped",
        "member_reduction",
    ]
    pricing_version: str = Field(..., min_length=1, max_length=32)

    @field_validator("pricing_version", mode="before")
    @classmethod
    def _strip_pricing_version(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class ItemExpectedQuote(BaseModel):
    """草稿行报价；兼容迁移回填的 legacy_manual 快照以触发重新报价。"""

    model_config = ConfigDict(extra="forbid")

    client_key: None = None
    item_id: int = Field(..., gt=0)
    original_price: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)
    base_price_version: int = Field(..., ge=0)
    discount_price: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2)
    membership_level: Literal["silver", "black", "supreme"] | None
    pricing_rule: Literal[
        "base_price",
        "member_fixed",
        "member_fixed_capped",
        "member_reduction",
        "manual_override",
        "legacy_manual",
    ]
    pricing_version: str = Field(..., min_length=1, max_length=32)

    @field_validator("pricing_version", mode="before")
    @classmethod
    def _strip_pricing_version(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _validate_legacy_or_current_contract(self):
        if self.pricing_rule == "legacy_manual":
            if (
                self.membership_level is not None
                or self.base_price_version != 0
                or self.pricing_version != "legacy"
                or self.original_price != self.discount_price
            ):
                raise ValueError("legacy_manual 报价快照不一致")
            return self
        if self.original_price <= 0 or self.base_price_version < 1:
            raise ValueError("当前报价必须有正原价和有效原价版本")
        return self


class DraftSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(..., min_length=8, max_length=64)
    expected_quotes: list[ItemExpectedQuote] = Field(
        default_factory=list, max_length=50
    )

    @field_validator("request_id", mode="before")
    @classmethod
    def _strip_request_id(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _unique_item_ids(self):
        item_ids = [quote.item_id for quote in self.expected_quotes]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("expected_quotes 的 item_id 不能重复")
        return self


class OrderItemInput(BaseModel):
    guest_name: str | None = Field(None, max_length=120, description="产品明细顾客（选填）")
    guest_order_date: date | None = Field(None, description="顾客下单日期（选填）")


    @field_validator("guest_name", mode="before")
    @classmethod
    def _strip_guest_name(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value

    model_config = ConfigDict(extra="forbid")

    client_key: str = Field(..., min_length=1, max_length=64)
    attrs: ProductAttrs
    order_qty: int = Field(..., gt=0, le=2000, description="下单数量（逐件码物化，单明细最多2000件）")
    expected_quote: ExpectedQuote | None = Field(
        None, description="报价快照；特单不报价，传 None"
    )
    manual_discount_price: Decimal | None = Field(
        None, ge=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2,
        description="手工改价后的优惠价；样单允许为0，不传按系统报价成交，传入不得高于原价",
    )
    labor_fee: Decimal = Field(
        default=Decimal("0"), ge=0, le=Decimal("999999999999.99"),
        max_digits=14, decimal_places=2,
        description="手工费（仅普单）；成交单价 = 优惠价 + 手工费",
    )
    special_price: Decimal | None = Field(
        None, gt=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2,
        description="特单销售价（不报价直接录入）；仅特单必填",
    )
    hairstyle: str | None = Field(None, max_length=1000)
    hairstyle_images: list[str] = _IMG_FIELD
    color: str | None = Field(None, max_length=1000)
    color_images: list[str] = _IMG_FIELD
    style_requirement: str | None = Field(None, max_length=2000)
    style_images: list[str] = _IMG_FIELD
    remark: str | None = Field(None, max_length=2000)
    remark_images: list[str] = _IMG_FIELD

    @field_validator("client_key", mode="before")
    @classmethod
    def _strip_client_key(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _require_quote_or_special_price(self):
        # 普单必须带 expected_quote 走系统报价；特单不报价，直接给销售价
        if self.expected_quote is None and self.special_price is None:
            raise ValueError("expected_quote 或 special_price 至少填写一个")
        return self


class ProductionOrderItemInput(OrderItemInput):
    attrs: ProductionProductAttrs

    @model_validator(mode="after")
    def _require_quote_or_special_price(self):
        # 大类由订单头决定；service 再按所属订单校验追加操作。
        return self


class OrderItemAppend(ProductionOrderItemInput):
    attrs: ProductAttrs | ProductionProductAttrs
    request_id: str = Field(..., min_length=8, max_length=64, description="客户端追加明细幂等键")

    @field_validator("request_id", mode="before")
    @classmethod
    def _strip_request_id(cls, v: str) -> str:
        return v.strip()


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_commission_allocations: list[CommissionAllocation] | None = Field(None, min_length=1, max_length=2)

    request_id: str = Field(..., min_length=8, max_length=64, description="客户端建单幂等键")
    order_kind: Literal["business", "production"] = "business"
    order_no: str | None = Field("", max_length=64, description="业务单客户订单号（选填）；生产单自动编号")
    order_date: date
    required_ship_date: date | None = None
    customer_id: int | None = Field(None, gt=0, description="已有客户 ID，生产单可选")
    customer_shop_name: str | None = Field(None, max_length=120, description="就地新建客户的店名")
    order_category: Literal["normal", "special"] | None = "normal"
    order_type: str | None = Field(None, min_length=1, max_length=32)
    order_channel: str | None = Field(None, min_length=1, max_length=32)
    is_draft: bool = Field(False, description="true=只存草稿，不扣客户余额")
    remark: str | None = Field(None, max_length=1000)
    items: list[OrderItemInput | ProductionOrderItemInput] = Field(..., min_length=1, max_length=50)

    @field_validator("order_no", mode="before")
    @classmethod
    def _strip_no(cls, v: str) -> str:
        return "" if v is None else v.strip() if isinstance(v, str) else v

    @field_validator("request_id", mode="before")
    @classmethod
    def _strip_request_id(cls, v: str) -> str:
        return v.strip()

    @field_validator("order_type", "order_channel", mode="before")
    @classmethod
    def _strip_order_dimensions(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _need_customer(self):
        if self.order_kind == "production":
            from app.domestic.order_kind_service import normalize_production_input

            self.order_no = None
            self.customer_shop_name = None
            self.order_category = None
            self.order_type = None
            self.order_channel = None
            self.required_ship_date = None
            for item in self.items:
                normalize_production_input(item)
        else:
            if not self.customer_id and not (self.customer_shop_name or "").strip():
                raise ValueError("请选择客户或填写客户店名")
            if not self.order_category:
                raise ValueError("业务订单必须填写订单类别")
            if not self.required_ship_date or not self.order_type or not self.order_channel:
                raise ValueError("业务订单必须填写要求发货日期、订单类型和订单渠道")
            for item in self.items:
                ProductAttrs.model_validate(item.attrs.model_dump())
                OrderItemInput.model_validate(item.model_dump())
        if sum(item.order_qty for item in self.items) > 5000:
            raise ValueError("单张订单合计数量不能超过 5000 件")
        client_keys = [item.client_key for item in self.items]
        if len(client_keys) != len(set(client_keys)):
            raise ValueError("同一订单的 client_key 不能重复")
        return self


class OrderUpdate(BaseModel):
    """订单头编辑。明细的增删改走各自端点，避免整单覆盖冲掉在制进度。"""

    model_config = ConfigDict(extra="forbid")

    order_no: str | None = Field(None, max_length=64)
    order_date: date | None = None
    required_ship_date: date | None = None
    customer_id: int | None = Field(None, gt=0)
    production_customer_id: int | None = Field(None, gt=0, description="生产单客户关联，可清空；不参与销售报价")
    order_category: Literal["normal", "special"] | None = None
    order_type: str | None = Field(None, min_length=1, max_length=32)
    order_channel: str | None = Field(None, min_length=1, max_length=32)
    remark: str | None = Field(None, max_length=1000)
    request_id: str | None = Field(None, min_length=8, max_length=64)
    expected_quotes: list[ItemExpectedQuote] | None = Field(
        None, min_length=1, max_length=50
    )

    @field_validator("order_no", mode="before")
    @classmethod
    def _strip_optional_order_no(cls, value: str | None) -> str:
        return "" if value is None else value.strip() if isinstance(value, str) else value

    @field_validator("order_category", mode="before")
    @classmethod
    def _reject_null_order_category(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("订单类别传入时不能为空")
        return value

    @field_validator("required_ship_date", mode="before")
    @classmethod
    def _reject_null_required_ship_date(cls, value: date | None) -> date:
        if value is None:
            raise ValueError("要求发货日期传入时不能为空")
        return value

    @field_validator("order_type", "order_channel", mode="before")
    @classmethod
    def _strip_order_dimensions(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("订单类型和订单渠道传入时不能为空")
        return value.strip() if isinstance(value, str) else value

    @field_validator("request_id", mode="before")
    @classmethod
    def _strip_request_id(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _require_customer_repricing_contract(self):
        changes_customer = "customer_id" in self.model_fields_set
        has_request = "request_id" in self.model_fields_set
        has_quotes = "expected_quotes" in self.model_fields_set
        if changes_customer:
            if self.customer_id is None:
                raise ValueError("订单必须有客户")
            if self.request_id is None or self.expected_quotes is None:
                raise ValueError("更换客户时 request_id 和 expected_quotes 必填")
            item_ids = [quote.item_id for quote in self.expected_quotes]
            if len(item_ids) != len(set(item_ids)):
                raise ValueError("expected_quotes 的 item_id 不能重复")
        elif has_request or has_quotes:
            raise ValueError("request_id 和 expected_quotes 只有更换客户时才能传")
        return self


class OrderItemUpdate(BaseModel):
    """明细编辑。order_qty 已开始报工后不允许改小到低于已完成数（service 校验）。"""

    guest_name: str | None = Field(None, max_length=120, description="产品明细顾客（选填）")
    guest_order_date: date | None = Field(None, description="顾客下单日期（选填）")


    @field_validator("guest_name", mode="before")
    @classmethod
    def _strip_guest_name(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


    model_config = ConfigDict(extra="forbid")

    order_qty: int | None = Field(None, gt=0, le=2000)
    unit_price: Decimal | None = Field(
        None, ge=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2,
        description="含手工费的成交单价；减去手工费后样单允许为0，其他订单须大于0，且不高于原价快照，改后记为 manual_override",
    )
    attrs: dict | None = Field(
        None,
        description="产品属性组合（工艺/发长/尺码等）；产品类型不可改，改规格不重算成交价",
    )
    hairstyle: str | None = Field(None, max_length=1000)
    hairstyle_images: list[str] | None = None
    color: str | None = Field(None, max_length=1000)
    color_images: list[str] | None = None
    style_requirement: str | None = Field(None, max_length=2000)
    style_images: list[str] | None = None
    remark: str | None = Field(None, max_length=2000)
    remark_images: list[str] | None = None


class ItemShipRequest(BaseModel):
    ship_time: datetime = Field(..., description="发货时间")
    ship_weight: Decimal = Field(..., gt=0, le=100000, description="发货克重 g")


class ItemTerminateRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)
    qty: int | None = Field(None, gt=0, strict=True, description="终止的未发货数量；不传则终止整行")
    request_id: str | None = Field(None, min_length=8, max_length=64)

    @model_validator(mode="after")
    def _require_quantity_request_id(self):
        if self.qty is not None and not self.request_id:
            raise ValueError("按数量终止必须提供请求号")
        return self


class OrderSkipAllRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)
    request_id: str = Field(..., min_length=8, max_length=64)


class OrderStatusUpdate(BaseModel):
    status: Literal[4] = Field(..., description="目前仅支持置为 4=已终止；完工/发货由业务动作驱动")
    reason: str | None = Field(None, max_length=500)


# ── 报工 ──────────────────────────────────────────────


class ReportSubmit(BaseModel):
    item_id: int = Field(..., gt=0)
    progress_id: int = Field(..., gt=0, description="要报的工序进度行，扫码接口回传")
    qty: int = Field(..., gt=0, description="本次报工数量")
    request_id: str | None = Field(None, max_length=64, description="幂等键，重试用同一个值")
    outcomes: dict[str, int] | None = Field(None, description="分流判定结果数量；普通工序不传")
    on_behalf_user_id: int | None = Field(
        None, gt=0, description="代报工：实际做活的工人，件数记他名下（计件口径）",
    )


class ReportRevoke(BaseModel):
    log_id: int = Field(..., gt=0, description="要撤销的报工流水 ID")


class ManualSkipSubmit(BaseModel):
    item_id: int = Field(..., gt=0)
    progress_id: int = Field(..., gt=0, description="要人工跳过的工序进度行")
    qty: int | None = Field(None, gt=0, description="数量模式跳过数量")
    unit_id: int | None = Field(None, gt=0, description="逐件模式单件 ID")
    reason: str = Field(..., min_length=5, max_length=500)
    request_id: str = Field(..., min_length=8, max_length=64, description="稳定幂等键")

    @field_validator("reason", "request_id", mode="before")
    @classmethod
    def _strip_manual_skip_text(cls, value: str) -> str:
        return (value or "").strip()

    @model_validator(mode="after")
    def _validate_skip_mode(self):
        if (self.qty is None) == (self.unit_id is None):
            raise ValueError("qty 与 unit_id 必须且只能填写一个")
        return self
