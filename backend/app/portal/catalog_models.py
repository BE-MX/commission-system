"""Standard SKU catalog and immutable customer presentation revisions."""

from sqlalchemy import (BigInteger, CheckConstraint, Column, Index, JSON, Numeric,
                        String, UniqueConstraint, DateTime)

from app.core.database import Base
from app.portal.model_base import ID, PREFIX, Record, Versioned, employee, reference


class ProductFamily(Record, Versioned, Base):
    """Customer-facing product grouping; quantity rules are expressed in sale units."""
    __tablename__ = PREFIX + "product_families"
    site_id = reference("sites")
    cover_image_asset_id = Column(String(64), nullable=True, comment="产品族独立封面的已批准素材版本引用")
    code = Column(String(32), nullable=False, comment='产品族稳定编码')
    display_name = Column(String(128), nullable=False, comment='客户可见产品族名称')
    sale_unit = Column(String(32), nullable=True, comment='销售单位，须与成员商品一致')
    unit_weight_grams = Column(Numeric(14, 6), nullable=True, comment='每销售单位克重，用于总重与运费')
    option_axes_json = Column(JSON(none_as_null=True), comment="配件产品族的规格层级，如包装与大小；空值表示头发产品族")
    min_qty = Column(BigInteger, nullable=False, comment='最小购买数量（销售单位）')
    step_qty = Column(BigInteger, nullable=False, comment='购买步长（销售单位）')
    out_of_stock_below = Column(Numeric(14, 6), nullable=False, comment='低于该可用量显示无货（销售单位）')
    allowed_grades = Column(JSON, nullable=False, comment='向客户展示的工艺档列表')
    sort_order = Column(BigInteger, nullable=False, default=0, comment='目录展示顺序')
    status = Column(String(16), nullable=False, default="disabled", comment='受服务层状态机约束的业务状态')
    __table_args__ = (
        UniqueConstraint("site_id", "code", name="uq_op_family_code"),
        CheckConstraint("status IN ('enabled','disabled')", name="ck_op_family_status"),
        CheckConstraint("unit_weight_grams > 0 AND min_qty > 0 AND step_qty > 0 AND out_of_stock_below >= 0",
                        name="ck_op_family_quantity"),
    )


class ColorSwatch(Record, Versioned, Base):
    """Swatch imagery keyed by normalized color code and reused across families."""
    __tablename__ = PREFIX + "color_swatches"
    site_id = reference("sites")
    color_key = Column(String(64), nullable=False, comment='规范化色号键，与标准SKU颜色匹配')
    color_code = Column(String(64), nullable=False, comment='客户可见标准色号写法')
    display_name = Column(String(128), comment='可选颜色展示名')
    image_asset_id = Column(String(64), comment='受管理图片资产引用')
    status = Column(String(16), nullable=False, default="enabled", comment='受服务层状态机约束的业务状态')
    __table_args__ = (
        UniqueConstraint("site_id", "color_key", name="uq_op_swatch_color"),
        CheckConstraint("status IN ('enabled','disabled')", name="ck_op_swatch_status"),
    )


class CatalogItem(Record, Versioned, Base):
    __tablename__ = PREFIX + "catalog_items"
    site_id = reference("sites")
    family_id = reference("product_families", nullable=True)
    grade = Column(String(16), comment='工艺档 standard/super/ultra')
    option_values_json = Column(JSON(none_as_null=True), comment="配件商品的规格值，顺序对应产品族规格层级；空值表示未按规格归类")
    product_kind = Column(String(16), nullable=False, comment='标准商品类别，发品或配件')
    source_namespace = Column(String(128), nullable=False, comment='标准SKU数据源命名空间')
    product_id = Column(String(64), nullable=False, comment='标准商品ID，按字符串存储')
    sku_id = Column(String(64), nullable=False, comment='标准规格ID，按字符串存储')
    standard_fingerprint = Column(String(64), nullable=False, comment='标准SKU元数据指纹')
    standard_json = Column(JSON, nullable=False, comment='不可被客户别名覆盖的标准属性')
    display_name = Column(String(128), nullable=False, comment='站点默认型号展示名')
    color_name = Column(String(128), nullable=False, comment='站点默认颜色展示名')
    image_asset_id = Column(String(64), comment='受管理图片资产引用')
    status = Column(String(16), nullable=False, default="draft", comment='受服务层状态机约束的业务状态')
    inventory_unit = Column(String(32), nullable=False, comment='库存标准单位')
    sale_unit = Column(String(32), nullable=False, comment='销售标准单位')
    conversion_factor = Column(Numeric(14, 6), nullable=False, comment='每销售单位对应库存单位量')
    min_qty = Column(BigInteger, nullable=False, default=1, comment='最小购买数量')
    step_qty = Column(BigInteger, nullable=False, default=1, comment='购买数量步长')
    safety_buffer = Column(Numeric(14, 6), nullable=False, default=0, comment='库存标准单位下的安全余量')
    __table_args__ = (
        UniqueConstraint("site_id", "source_namespace", "product_id", "sku_id", name="uq_op_catalog_sku"),
        CheckConstraint("product_kind IN ('hair','accessory')", name="ck_op_catalog_kind"),
        CheckConstraint("status IN ('draft','published','disabled')", name="ck_op_catalog_status"),
        CheckConstraint("conversion_factor > 0 AND min_qty > 0 AND step_qty > 0 AND safety_buffer >= 0", name="ck_op_catalog_quantity"),
        # 有族而工艺档为空时，CHECK 的结果为 UNKNOWN，数据库允许配件这样保存。头发必须有工艺档，由服务层检查。
        CheckConstraint("(family_id IS NULL AND grade IS NULL) OR (family_id IS NOT NULL AND grade IN ('standard','super','ultra'))",
                        name="ck_op_catalog_family_grade"),
        Index("ix_op_catalog_site_status", "site_id", "status"),
        Index("ix_op_catalog_family_grade", "family_id", "grade"),
    )


class CatalogGrant(Record, Base):
    __tablename__ = PREFIX + "catalog_grants"
    unit_price = Column(Numeric(12, 4), nullable=True, comment="USD客户专属商品单价；空值沿用定价规则")
    unit_price_set_at = Column(DateTime, comment="当前专属价设置时间，北京时间；历史未记录时为空")
    price_percentage_json = Column(JSON(none_as_null=True), comment="百分比调价的比例、基准价及标准价快照")
    access_id = reference("customer_access")
    catalog_item_id = reference("catalog_items")
    status = Column(String(16), nullable=False, default="enabled", comment='受服务层状态机约束的业务状态')
    __table_args__ = (
        UniqueConstraint("access_id", "catalog_item_id", name="uq_op_catalog_grant"),
        CheckConstraint("status IN ('enabled','disabled')", name="ck_op_catalog_grant_status"),
    )


class CatalogPriceChange(Base):
    __tablename__ = PREFIX + "catalog_price_changes"
    id = Column(ID, primary_key=True, autoincrement=True, comment="数据库主键")
    access_id = reference("customer_access")
    catalog_item_id = reference("catalog_items")
    actor_id = employee()
    created_at = Column(DateTime, nullable=False, comment="调价时间，北京时间")
    reason = Column(String(500), nullable=False, comment="调价原因，未填写时为空字符串")
    old_price = Column(Numeric(12, 4), comment="旧专属价，空值沿用规则")
    new_price = Column(Numeric(12, 4), comment="新专属价，空值沿用规则")
    old_quote = Column(Numeric(12, 4), comment="调价前实际报价，空值为无法报价")
    new_quote = Column(Numeric(12, 4), comment="调价后实际报价，空值为无法报价")
    standard_price = Column(Numeric(12, 4), comment="调价时有效标准价")
    old_markup_percent = Column(Numeric(22, 6), comment="调价前实际报价相对标准价的百分比")
    new_markup_percent = Column(Numeric(22, 6), comment="调价后实际报价相对标准价的百分比")
    old_percentage_json = Column(JSON(none_as_null=True), comment="修改前的百分比设价依据")
    new_percentage_json = Column(JSON(none_as_null=True), comment="修改后的百分比设价依据")
    __table_args__ = (
        Index("ix_op_price_change_access_item", "access_id", "catalog_item_id", "created_at"),
        {"comment": "门户客户商品调价明细"},
    )


class MappingRevision(Record, Base):
    __tablename__ = PREFIX + "mapping_revisions"
    access_id = reference("customer_access")
    version = Column(BigInteger, nullable=False, comment='授权或配置版本')
    status = Column(String(16), nullable=False, default="draft", comment='受服务层状态机约束的业务状态')
    created_by = employee()
    published_at = Column(DateTime, comment='正式发布的北京时间')
    base_version = Column(BigInteger, nullable=False, comment='编辑开始时的版本')
    snapshot_json = Column(JSON, nullable=False, comment='不可变客户映射快照')
    digest = Column(String(64), nullable=False, comment='映射快照SHA256摘要')
    __table_args__ = (
        UniqueConstraint("access_id", "version", name="uq_op_mapping_revision"),
        CheckConstraint("status IN ('draft','published')", name="ck_op_mapping_status"),
    )
