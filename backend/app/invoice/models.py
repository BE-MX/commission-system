"""SQLAlchemy models for order invoice management."""

from datetime import datetime
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    case,
)
from sqlalchemy.orm import relationship
from sqlalchemy.dialects import mysql

from app.core.database import Base
from app.invoice.time_utils import beijing_now


USER_ID = Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")


class Invoice(Base):
    """Invoice header stored in the Ark database."""

    __tablename__ = "ark_invoices"

    # Monotonic portal publication version; existing edit_version remains a content hash.
    portal_document_version = Column(BigInteger, nullable=False, default=1, server_default="1", comment="门户PI文档版本，不替代既有内容哈希")

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    invoice_no = Column(String(64), nullable=False, unique=True, comment="Invoice number")
    order_type = Column(String(16), nullable=False, default="stock", comment="stock/production")
    transaction_mode = Column(String(16), nullable=False, default="legacy", server_default="legacy", comment="交易事实来源 legacy/local；历史单须核对后承接")
    commerce_status = Column(String(24), nullable=False, default="draft", server_default="draft", comment="本地交易状态 draft/confirmed/cancelled/closed，与远端同步状态分离")
    commerce_version = Column(Integer, nullable=False, default=0, server_default="0", comment="本地订单乐观并发版本")
    local_rate_to_usd = Column(Numeric(18, 8), nullable=True, comment="确认订单时冻结的一单位原币对应USD；不随后续收款汇率漂移")
    local_commercial = Column(JSON, nullable=True, comment="本地商业来源/新签/首返/客户地域快照，与外部字段分离")
    local_deposit_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0", comment="本地预售合同首款总额，确认后冻结")
    local_deposit_charge = Column(Numeric(14, 2), nullable=False, default=0, server_default="0", comment="本地预售首款包含的客户附加费用")
    local_customer_id = Column(BigInteger, ForeignKey("ark_customer_accounts.id", ondelete="RESTRICT"), nullable=True, index=True, comment="本地稳定客户ID；保留历史外部客户编号")
    customer_id = Column(String(64), nullable=False, comment="customer_info.company_id")
    customer_name = Column(String(256), nullable=False, comment="客户名称")
    customer_grade = Column(String(1), nullable=True, comment="客户等级快照 S/A/B/C/D/E")
    contact_name = Column(String(256), nullable=True, comment="联系人姓名快照")
    contact_phone = Column(String(100), nullable=True, comment="联系人电话快照")
    contact_email = Column(String(256), nullable=True, comment="联系人邮箱快照")
    delivery_address = Column(Text, nullable=True, comment="收货地址")
    sales_user_id = Column(Integer, nullable=True, comment="业务员用户ID（ark_users.id）")
    sales_user_name = Column(String(100), nullable=True, comment="业务员姓名快照")
    sales_phone = Column(String(100), nullable=True, comment="业务员电话快照")
    sales_email = Column(String(256), nullable=True, comment="业务员邮箱快照")
    merchandiser_id = Column(Integer, nullable=True, comment="指定跟单员用户ID（ark_users.id）")
    merchandiser_name = Column(String(100), nullable=True, comment="跟单员姓名快照")
    invoice_date = Column(Date, nullable=False, comment="发票日期")
    currency = Column(String(16), nullable=False, default="USD", comment="币种，默认 USD")
    status = Column(String(32), nullable=False, default="draft", comment="draft/ready/synced/sync_failed/sync_uncertain")
    express_channel = Column(String(64), nullable=True, comment="DHL/FedEx...")
    shipping_fee = Column(Numeric(14, 2), nullable=False, default=0, comment="运费（发票币种，计入总额）")
    surcharge_name = Column(String(128), nullable=True, comment="e.g. Paypal Surcharge")
    surcharge_amount = Column(Numeric(14, 2), nullable=False, default=0, comment="附加费金额（发票币种，计入总额）")
    presale_current_accessory = Column(Numeric(14, 2), nullable=True, comment="预售当前明细包装费，历史费用另行累计")
    presale_current_handling = Column(Numeric(14, 2), nullable=True, comment="预售当前明细手续费，历史费用另行累计")
    presale_order_revision = Column(JSON, nullable=True, comment="整单修订的显式历史来源、批准价格抵扣及计算依据；非现金")
    payment_term = Column(String(256), nullable=True, comment="付款条款")
    product_amount = Column(Numeric(14, 2), nullable=False, default=0, comment="sum of item totals after line discounts, before order fees")
    total_amount = Column(Numeric(14, 2), nullable=False, default=0, comment="发票总额=产品净额+包装费+运费+手续费（发票币种）")
    internal_payment_method = Column(String(64), nullable=True, comment="内部结算-付款方式（不出现在发票）")
    alibaba_order_no = Column(String(20), nullable=True, index=True, comment="阿里信保订单号（便捷发货必填）")
    paypal_invoice_no = Column(String(64), nullable=True, comment="PayPal账单号（PayPal DHL9610必填）")
    internal_discount = Column(Numeric(14, 2), nullable=True, comment="明细行折扣合计，只读快照（发票币种）")
    packaging_quantity = Column(Integer, nullable=False, default=0, comment="包装数量，不参与金额乘算")
    internal_accessory = Column(Numeric(14, 2), nullable=True, comment="费用结算-包装费用（发票币种）")
    internal_received = Column(Numeric(14, 2), nullable=True, comment="内部结算-已收金额（发票币种）")
    internal_balance = Column(Numeric(14, 2), nullable=True, comment="内部结算-尾款金额（发票币种）")
    internal_shipping_type = Column(String(64), nullable=True, comment="内部结算-发货方式")
    okki_new_deal = Column(SmallInteger, nullable=True, comment="OKKI必填-是否新成交:1是/0否/NULL推单时按客户有无okki历史订单兜底")
    okki_free_shipping = Column(SmallInteger, nullable=True, comment="OKKI必填-是否包邮:1是/0否/NULL推单时按运费是否为0兜底")
    okki_first_return = Column(SmallInteger, nullable=True, comment="OKKI必填-是否首返:1是/0否/NULL推单时按客户恰好一张历史订单兜底")
    inspection_requirement = Column(String(16), nullable=False, default="single", server_default="single",
                                    comment="检验要求：single单张检验照片/detail明细检验照片")
    remark = Column(Text, nullable=True, comment="备注")
    source_type = Column(String(32), nullable=False, default="manual", server_default="manual", comment="来源：manual/okki_screenshot/external_api")
    source_order_id = Column(String(64), nullable=True, comment="OKKI订单ID、截图幂等键或外部接入请求ID")
    source_order_no = Column(String(64), nullable=True, comment="截图匹配到的既有OKKI订单号")
    source_order_name = Column(String(256), nullable=True, comment="截图识别的OKKI订单名称")
    source_image_sha256 = Column(String(64), nullable=True, comment="来源截图SHA-256；不保存原图")
    xiaoman_order_id = Column(String(64), nullable=True, comment="OKKI 订单ID")
    xiaoman_order_no = Column(String(64), nullable=True, comment="OKKI 订单编号")
    sync_status = Column(String(32), nullable=False, default="not_synced", comment="OKKI 推单状态 not_synced/synced/sync_failed/sync_uncertain")
    xiaoman_removed_lines = Column(Text, nullable=True, comment="已推OKKI后本地删除的明细快照JSON[{unique_id,product_id,sku_id}]，下次推单发remove:1，成功后清空")
    sync_attempt = Column(JSON, nullable=True, comment="普通推送持久发送令牌与租约")
    cancellation = Column(JSON, nullable=True, comment="取消流程持久状态、远端核对结果与审计依据")
    outbound_auto_requested = Column(SmallInteger, nullable=False, default=0, server_default="0", comment="是否已登记自动出库意图；不自动回填历史订单")
    linked_sync_id = Column(String(64), nullable=True, comment="当前关联同步任务ID；非空时冻结其他写入")
    sync_error = Column(Text, nullable=True, comment="最近一次推单失败信息")
    synced_at = Column(DateTime, nullable=True, comment="最近成功推单时间")
    created_by = Column(Integer, nullable=True, comment="创建人 user_id")
    updated_by = Column(Integer, nullable=True, comment="最后修改人 user_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间（北京时间）")

    items = relationship(
        "InvoiceItem",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceItem.sort_order",
    )
    item_groups = relationship(
        "InvoiceItemGroup",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceItemGroup.sort_order, InvoiceItemGroup.id",
        lazy="noload",
    )

    __table_args__ = (
        Index("idx_ark_invoices_customer", "customer_id"),
        Index("idx_ark_invoices_status", "status"),
        Index("idx_ark_invoices_created_at", "created_at"),
        Index("uq_invoice_xiaoman_order_id", "xiaoman_order_id", unique=True),
        Index("uq_invoice_source_order", "source_type", "source_order_id", unique=True),
        Index("uq_invoice_source_image", "source_type", "source_image_sha256", unique=True),
        {"comment": "订单发票主表（库存单/生产单，含 OKKI 推单状态）"},
    )


class InvoiceCommerceEvent(Base):
    """Immutable command identity and audit for local order lifecycle."""

    __tablename__ = "ark_invoice_commerce_events"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="本地主键")
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id", ondelete="RESTRICT"), nullable=True, index=True, comment="订单ID；创建事务内认领时暂为空")
    request_key = Column(String(128), nullable=False, unique=True, comment="本地订单命令幂等键")
    request_hash = Column(String(64), nullable=False, comment="请求SHA256")
    action = Column(String(32), nullable=False, comment="本地订单动作")
    payload = Column(JSON, nullable=False, comment="命令快照及变更依据")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="RESTRICT"), nullable=True, comment="操作人ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")


class InvoiceDelegateGrant(Base):
    """一个用户获准替一个业务员创建订单。"""

    __tablename__ = "ark_invoice_delegate_grants"

    id = Column(Integer, primary_key=True, autoincrement=True)
    delegate_user_id = Column(USER_ID, ForeignKey("ark_users.id", ondelete="CASCADE"), nullable=False, index=True, comment="代创建人 ark_users.id")
    sales_user_id = Column(USER_ID, ForeignKey("ark_users.id", ondelete="CASCADE"), nullable=False, index=True, comment="订单归属业务员 ark_users.id")
    can_register_receipts = Column(Boolean, nullable=False, default=False, server_default="0",
                                   comment="允许补登记该业务员名下本人代开的普通订单回款")
    created_by = Column(USER_ID, ForeignKey("ark_users.id", ondelete="SET NULL"), nullable=True, comment="授权操作人 ark_users.id")
    created_at = Column(DateTime, nullable=False, default=beijing_now)

    __table_args__ = (
        UniqueConstraint("delegate_user_id", "sales_user_id", name="uq_invoice_delegate_grant"),
        {"comment": "订单发票代创建授权"},
    )


class InvoiceItemGroup(Base):
    """Display-only product grouping; never a shipment or settlement batch."""

    __tablename__ = "ark_invoice_item_groups"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id", ondelete="CASCADE"), nullable=False)
    key = Column(String(64), nullable=False, comment="编辑器稳定分组键")
    name = Column(String(64), nullable=False, comment="用户可自定义分组名")
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, nullable=False, default=beijing_now)
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now)

    invoice = relationship("Invoice", back_populates="item_groups", lazy="noload")
    items = relationship("InvoiceItem", back_populates="group", lazy="noload")

    __table_args__ = (
        UniqueConstraint("invoice_id", "key", name="uq_invoice_item_group_key"),
        UniqueConstraint("invoice_id", "name", name="uq_invoice_item_group_name"),
        Index("idx_invoice_item_groups_invoice", "invoice_id"),
        {"comment": "订单产品明细展示分组，不参与业务计算与外部同步"},
    )


class InvoiceItem(Base):
    """Invoice product line."""

    __tablename__ = "ark_invoice_items"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id", ondelete="CASCADE"), nullable=False, comment="关联发票ID（ark_invoices.id）")
    group_id = Column(BigInteger, ForeignKey("ark_invoice_item_groups.id", ondelete="SET NULL"), nullable=True, comment="产品明细展示分组ID，仅用于编辑器筛选")
    sort_order = Column(Integer, nullable=False, default=0, comment="明细行排序号")
    product_kind = Column(String(16), nullable=False, default="hair", server_default="hair", comment="hair/accessory")
    item_type = Column(String(16), nullable=False, default="stock", comment="stock/custom")
    local_sku_id = Column(BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=True, index=True, comment="本地SKU ID；与旧外部SKU编号分离")
    commercial_kind = Column(String(16), nullable=True, comment="本地商业明细 sample/bulk；旧单不猜测回填")
    stock_reserved_quantity = Column(Integer, nullable=False, default=0, server_default="0", comment="跨仓当前预占件数；与库存流水同事务更新")
    production_pending_quantity = Column(Integer, nullable=False, default=0, server_default="0", comment="已关联生产但尚未验收入库的供货件数")
    stock_shipped_quantity = Column(Integer, nullable=False, default=0, server_default="0", comment="跨仓累计正式出库件数；退货不自动恢复需求")
    product_id = Column(BigInteger, nullable=True, comment="okki_products.product_id; NULL for custom lines")
    sku_id = Column(BigInteger, nullable=True, comment="okki_product_skus.sku_id")
    custom_product_id = Column(BigInteger, nullable=True, comment="ark_custom_products.id, no FK by design")
    product_name = Column(String(512), nullable=False, comment="产品全名（display/size/color/unit 组合）")
    product_display = Column(String(256), nullable=False, comment="发票 Product 列展示名（series+grade）")
    net_weight_grams = Column(String(64), nullable=True, comment="Mapped from okki_products.unit")
    curl = Column(String(64), nullable=True, comment="卷度")
    model = Column(String(200), nullable=True, comment="production model; optional for custom lines")
    color = Column(String(128), nullable=False, comment="颜色/色号")
    length = Column(String(128), nullable=True, comment="Mapped from okki_products.size")
    quantity = Column(Integer, nullable=False, comment="数量（件）")
    standard_price = Column(Numeric(12, 4), nullable=True, comment="matrix std price snapshot")
    customer_price = Column(Numeric(12, 4), nullable=True, comment="rule-adjusted price snapshot")
    price_per_piece = Column(Numeric(12, 4), nullable=True, comment="成交单价/件（发票币种，最终计价口径）")
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0, comment="行级折扣，恒为负数或0（发票币种）")
    total_price = Column(Numeric(14, 2), nullable=False, default=0, comment="行小计=成交单价×数量+行级折扣（发票币种）")
    price_source = Column(String(32), nullable=False, default="manual", comment="customer_rule/manual/missing_std")
    xiaoman_unique_id = Column(String(64), nullable=True, comment="OKKI 明细行唯一ID")
    presale_archived = Column(Integer, nullable=False, default=0, server_default="0", comment="预售历史明细，不进入当前编辑及出库选择")
    presale_shipped_quantity = Column(Integer, nullable=False, default=0, server_default="0", comment="归档时冻结的实际已出库数量")
    presale_shipped_amount = Column(Numeric(14, 2), nullable=False, default=0, server_default="0", comment="归档时冻结的实际已出库商品金额")
    semifinished_enabled = Column(SmallInteger, nullable=False, default=0, server_default="0", comment="是否自动使用半成品")
    semifinished_plan = Column(JSON, nullable=True, comment="半成品计划快照[{material_id,quantity_grams}]")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间（北京时间）")

    invoice = relationship("Invoice", back_populates="items")
    group = relationship("InvoiceItemGroup", back_populates="items", lazy="noload")

    __table_args__ = (
        Index("idx_ark_invoice_items_invoice", "invoice_id"),
        CheckConstraint("stock_reserved_quantity >= 0 AND stock_shipped_quantity >= 0", name="ck_invoice_stock_quantities"),
        Index("idx_ark_invoice_items_group", "group_id"),
        Index("idx_ark_invoice_items_product", "product_id"),
        Index("idx_ark_invoice_items_custom", "custom_product_id"),
        {"comment": "发票产品明细行（标准价/客户价双价快照）"},
    )


class CustomProduct(Base):
    """Non-standard product sunk from production-order entry.

    Lives in the Ark DB on purpose: okki_products is a read-only projection
    maintained by the OKKI sync job, and product_id is cloud-assigned.
    """

    __tablename__ = "ark_custom_products"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    match_key = Column(String(512), nullable=False, unique=True, comment="normalize(display|model|color|size|unit)")
    product_display = Column(String(256), nullable=False, comment="series+grade, invoice Product column")
    product_name = Column(String(512), nullable=False, comment="display/size/color/unit, mirrors okki naming")
    model = Column(String(200), nullable=True, comment="型号")
    color = Column(String(128), nullable=False, comment="颜色/色号")
    size = Column(String(128), nullable=False, comment="尺寸/长度")
    unit = Column(String(64), nullable=False, comment="单位（克重，如 20g）")
    okki_product_id = Column(BigInteger, nullable=True, comment="OKKI 建品后回填的真实产品ID")
    okki_sku_id = Column(BigInteger, nullable=True, comment="OKKI SKU ID（对账回填）")
    use_count = Column(Integer, nullable=False, default=1, comment="被引用次数")
    created_by = Column(Integer, nullable=True, comment="创建人 user_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间")

    __table_args__ = ({"comment": "非标产品沉淀表（生产单录入沉淀，OKKI 建品后回填 ID）"},)


class PriceColorType(Base):
    """Color code -> pricing color type (solid/piano/ombre/balayage)."""

    __tablename__ = "ark_price_color_types"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    color_code = Column(String(64), nullable=False, unique=True, comment="色号，唯一")
    color_type = Column(String(16), nullable=False, comment="solid/piano/ombre/balayage")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间")

    __table_args__ = ({"comment": "色号→计价颜色类型映射表"},)


class StdPrice(Base):
    """Standard reference price matrix (series+grade x length x weight x color type)."""

    __tablename__ = "ark_std_prices"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    product_kind = Column(String(16), nullable=False, default="hair", server_default="hair", comment="hair/accessory")
    accessory_name = Column(String(256), nullable=True, comment="Accessory display name")
    accessory_model = Column(String(200), nullable=True, comment="Accessory model")
    accessory_color = Column(String(128), nullable=True, comment="Accessory color")
    product_id = Column(BigInteger, nullable=True, comment="OKKI product ID")
    sku_id = Column(BigInteger, nullable=True, comment="OKKI SKU ID")
    local_sku_id = Column(BigInteger, ForeignKey("ark_catalog_skus.id", ondelete="RESTRICT"), nullable=True,
                          comment="本地配件SKU，禁止与OKKI数字ID混用")
    series_grade = Column(String(128), nullable=True, comment="e.g. Super Double Drawn Genius")
    length = Column(String(32), nullable=True, comment="normalized, inch mark stripped")
    weight_unit = Column(String(32), nullable=True, comment="e.g. 20g")
    color_type = Column(String(16), nullable=True, comment="计价颜色类型 solid/piano/ombre/balayage")
    price = Column(Numeric(12, 4), nullable=False, comment="标准参考单价/件（currency 币种，客户价调整前基准）")
    currency = Column(String(8), nullable=False, default="USD", comment="币种，默认 USD")
    updated_by = Column(Integer, nullable=True, comment="最后修改人 user_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间")

    __table_args__ = (
        UniqueConstraint(
            "product_kind", "series_grade", "length", "weight_unit", "color_type",
            name="uq_ark_std_prices_key",
        ),
        UniqueConstraint("product_kind", "product_id", "sku_id", name="uq_ark_std_accessory_sku"),
        UniqueConstraint("local_sku_id", name="uq_std_price_local_sku"),
        {"comment": "标准价格矩阵（系列档次×长度×克重×颜色类型）"},
    )


class CustomerPriceRule(Base):
    """Per-customer price adjustment: fixed delta or percent, exactly one mode."""

    __tablename__ = "ark_customer_price_rules"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    customer_id = Column(String(64), nullable=False, unique=True, comment="customer_info.company_id")
    customer_name = Column(String(256), nullable=True, comment="客户名称快照")
    adjust_type = Column(String(16), nullable=False, comment="fixed/percent")
    adjust_value = Column(Numeric(12, 4), nullable=False, comment="有符号调价值：fixed=差价金额(发票币种,+2=加2/-3=减3)；percent=百分数(5=+5%)——与提成 0.02=2% 的小数口径不同")
    enabled = Column(SmallInteger, nullable=False, default=1, comment="1=启用,0=禁用")
    preferred_template = Column(String(8), nullable=True, comment="invoice export template A/B")
    remark = Column(String(512), nullable=True, comment="备注")
    updated_by = Column(Integer, nullable=True, comment="最后修改人 user_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间")

    __table_args__ = ({"comment": "客户价格调整规则（固定差价/百分比二选一，作用于标准价）"},)


class InvoiceSyncLog(Base):
    """Audit log for OKKI order push attempts."""

    __tablename__ = "ark_invoice_sync_logs"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id", ondelete="CASCADE"), nullable=False, comment="关联发票ID（ark_invoices.id）")
    action = Column(String(16), nullable=False, comment="create/update/retry")
    success = Column(SmallInteger, nullable=False, default=0, comment="1=成功,0=失败")
    request_digest = Column(Text, nullable=True, comment="sanitized request summary")
    response_body = Column(Text, nullable=True, comment="OKKI 响应原文")
    error_message = Column(Text, nullable=True, comment="失败错误信息")
    operator_id = Column(Integer, nullable=True, comment="操作人 user_id")
    inventory_operation_key = Column(String(64), nullable=True, comment="本次半成品库存预占批次键")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")

    __table_args__ = (
        Index("idx_ark_invoice_sync_logs_inv", "invoice_id"),
        {"comment": "OKKI 推单审计日志"},
    )


class OkkiOutboundTask(Base):
    """OKKI 销售出库单生成任务：发票首推小满成功后落行，singapore okki-sync 轮询消费。

    状态机：pending/waiting_stock → running → done/skipped/waiting_stock/failed/uncertain；
    waiting_stock 每15分钟按目标仓库可用库存复查，不限次数；明确库存拒绝才允许进入。
    failed 且 attempts 未超限由轮询器按
    退避间隔重试。skipped = 含未建品非标合并行的发票（通用产品出库无拣货意义），
    不自动生成，人工在 OKKI 处理。执行端发现已有出库单也会 skipped；uncertain
    表示提交结果待核对，禁止自动重发。实时关联查询、提交意图与台账防重。
    """

    __tablename__ = "ark_okki_outbound_tasks"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id", ondelete="CASCADE"), nullable=False, comment="关联发票ID（ark_invoices.id）")
    order_id = Column(String(64), nullable=False, comment="OKKI 订单 ID（数字字符串，口径同 ark_invoices.xiaoman_order_id）")
    status = Column(String(16), nullable=False, default="pending", comment="pending/running/done/failed/skipped")
    reason = Column(String(255), nullable=True, comment="跳过原因或失败摘要")
    attempts = Column(Integer, nullable=False, default=0, comment="已认领次数（认领即 +1，含执行中与失败）")
    last_error = Column(Text, nullable=True, comment="最近一次执行错误（截断留存）")
    processed_at = Column(DateTime, nullable=True, comment="最近一次执行时间（北京时间）")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间（北京时间）")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间（北京时间）")

    __table_args__ = (
        UniqueConstraint("order_id", name="uq_okki_outbound_task_order"),
        Index("idx_okki_outbound_task_status", "status", "id"),
        {"comment": "OKKI 销售出库单自动生成任务队列（singapore okki-sync 轮询消费）"},
    )


class ReceiptRepairLog(Base):
    """Audit trail for collection_date fixes written into the read-only business
    mirror (lsordertest.okki_receipts).

    Business rule: okki_receipts is externally synced and treated read-only; this
    tool is the only writer of collection_date. We record old_date → new_date per
    receipt so every write is reversible. A batch_id groups one apply run.
    """

    __tablename__ = "ark_receipt_repair_log"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    batch_id = Column(String(40), nullable=False, comment="uuid per apply run")
    cash_collection_id = Column(String(64), nullable=False, comment="okki_receipts PK")
    order_no = Column(String(64), nullable=True, comment="订单编号（辅助核对）")
    company_name = Column(String(256), nullable=True, comment="客户公司名称（辅助核对）")
    old_date = Column(Date, nullable=True, comment="collection_date before fix")
    new_date = Column(Date, nullable=False, comment="collection_date after fix")
    source_file = Column(String(256), nullable=True, comment="uploaded workbook name")
    operator_id = Column(Integer, nullable=True, comment="操作人 user_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间")

    __table_args__ = (
        Index("idx_ark_receipt_repair_batch", "batch_id"),
        Index("idx_ark_receipt_repair_ccid", "cash_collection_id"),
        {"comment": "回款日期修复审计日志（okki_receipts.collection_date 每次改写可回溯）"},
    )


class XiaomanSettings(Base):
    """Single-row OKKI push settings, managed on the admin page."""

    __tablename__ = "ark_xiaoman_settings"

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键")
    generic_product_no = Column(String(64), nullable=True, comment="OKKI product_no of the generic product")
    generic_product_id = Column(BigInteger, nullable=True, comment="resolved from okki_products")
    generic_sku_id = Column(BigInteger, nullable=True, comment="通用产品 SKU ID（OKKI）")
    default_order_status = Column(String(64), nullable=True, comment="from orderEnums")
    default_currency = Column(String(8), nullable=False, default="USD", comment="推单默认币种，默认 USD")
    access_token = Column(Text, nullable=True, comment="OKKI API access token")
    token_expires_at = Column(DateTime, nullable=True, comment="access_token 过期时间")
    updated_by = Column(Integer, nullable=True, comment="最后修改人 user_id")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最后修改时间")

    __table_args__ = ({"comment": "OKKI 推单设置（单行表，后台管理页维护）"},)


class InvoiceCustomerOverlay(Base):
    """手动从 OKKI 同步的客户资料 overlay：补 lsordertest.customer_info 的同步延迟。

    手动同步同事务修复业务镜像负责人并留审计，其他资料保留在方舟自有表；
    product_service.search_customers 合并两源——镜像 update_time
    不新于 overlay 的 source_update_time 时以 overlay 为准（手动同步即最新），
    镜像追上后自动让位。
    """

    __tablename__ = "ark_invoice_customer_overlays"

    company_id = Column(String(64), primary_key=True, comment="OKKI company_id")
    company_name = Column(String(256), nullable=False, comment="公司名称")
    country_name = Column(String(128), nullable=True, comment="国家/地区")
    origin_name = Column(String(128), nullable=True, comment="客户来源")
    archive_type = Column(String(64), nullable=True, comment="建档类型")
    trail_status_name = Column(String(64), nullable=True, comment="客户阶段名称")
    owner_user_ids = Column(JSON, nullable=True, comment="归属 OKKI 用户 ID 数组（空=公海）")
    source_update_time = Column(String(32), nullable=True, comment="OKKI 侧 update_time（与镜像比新旧用）")
    synced_by = Column(Integer, nullable=True, comment="最近一次手动同步操作人 user_id")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="首次同步时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="最近同步时间")

    __table_args__ = ({"comment": "发票客户手动同步 overlay（补只读镜像延迟，镜像追上后自动让位）"},)


class CustomerProfile(Base):
    """Ark-owned customer attributes; the OKKI customer mirror remains read-only."""

    __tablename__ = "ark_invoice_customer_profiles"

    customer_id = Column(String(64), primary_key=True, comment="customer_info.company_id")
    customer_grade = Column(String(1), nullable=True, comment="客户等级 S/A/B/C/D/E")
    delivery_json = Column(JSON, nullable=True, comment="客户共享收货地址；订单保持独立快照")
    delivery_version = Column(Integer, nullable=False, default=1, server_default="1", comment="客户地址并发版本")
    updated_by = Column(Integer, nullable=True, comment="最后修改人 user_id")


class InvoiceLinkedSync(Base):
    """Durable change snapshot and step results, never a financial transaction rewrite."""
    __tablename__ = "ark_invoice_linked_syncs"
    id = Column(String(64), primary_key=True, comment="关联同步任务ID")
    invoice_id = Column(BigInteger, ForeignKey("ark_invoices.id"), nullable=False, index=True, comment="关联发票ID")
    request_key = Column(String(64), nullable=False, unique=True, comment="保存请求幂等键")
    request_hash = Column(String(64), nullable=False, comment="请求内容摘要")
    status = Column(String(24), nullable=False, default="pending", comment="pending/running/failed/uncertain/manual/done")
    before = Column(JSON, nullable=False, comment="修改前业务快照")
    after = Column(JSON, nullable=False, comment="修改后业务快照")
    steps = Column(JSON, nullable=False, comment="订单、出库、回款分步状态与说明")
    run_token = Column(String(64), nullable=True, comment="执行租约令牌")
    lease_until = Column(DateTime, nullable=True, comment="执行租约截止时间，北京时间")
    created_by = Column(Integer, nullable=False, comment="操作人ID")
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="创建时间，北京时间")
    updated_at = Column(DateTime, nullable=False, default=beijing_now, onupdate=beijing_now, comment="更新时间，北京时间")


class OrdinaryOrderSyncTask(Base):
    """One durable employee intent per invoice while waiting or unresolved."""
    __tablename__ = "ark_invoice_order_sync_tasks"
    __table_args__ = {'comment': '普通订单同步持久任务'}
    id = Column(String(64), primary_key=True, comment="同步任务ID")
    invoice_id = Column(BigInteger, ForeignKey('ark_invoices.id'), nullable=False, index=True, comment="订单ID")
    active_invoice_id = Column(BigInteger, nullable=True, unique=True, comment="活动任务订单ID；结束后清空")
    version = Column(String(64), nullable=False, comment="受理订单业务版本")
    created_by = Column(Integer, nullable=False, comment="原申请人ID")
    status = Column(String(24), nullable=False, default='pending', index=True, comment="pending/running/done/failed/uncertain")
    run_token = Column(String(64), nullable=True, comment="执行令牌")
    lease_until = Column(DateTime, nullable=True, comment="执行租约截止北京时间")
    superseded = Column(Boolean, nullable=False, default=False, server_default="0", comment="受理后订单已保存新修改")
    outcome_binding = Column(String(64), nullable=True, comment="原明确结果事实同事务保存的办理资料摘要")
    command_binding = Column(String(64), nullable=False, comment="订单及回款办理资料摘要")
    attempt_key = Column(String(64), nullable=True, comment="同事务绑定的原发送尝试身份")
    send_history = Column(JSON, nullable=True, comment="执行开始前发送记录身份")
    result = Column(JSON, nullable=True, comment="同步结果与用户提示")
    created_at = Column(DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"), nullable=False, default=beijing_now, comment="受理时间北京时间")
    updated_at = Column(DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"), nullable=False, default=beijing_now, onupdate=beijing_now, comment="更新时间北京时间")

    @classmethod
    def newest_order(cls):
        return (case((cls.active_invoice_id.is_not(None), 1), else_=0).desc(), cls.created_at.desc(), cls.id.desc())
