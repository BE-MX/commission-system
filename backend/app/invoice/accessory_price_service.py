"""Standard pricing for accessories bound to active OKKI product/SKU rows."""

from decimal import Decimal, ROUND_HALF_UP
import logging

from sqlalchemy import bindparam, func, or_, select, text, tuple_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.invoice import price_service, product_service
from app.invoice.models import StdPrice
from app.trade.service import local_mode


_API_MONEY = Decimal("0.0001")
logger = logging.getLogger(__name__)


class AccessoryCatalogUnavailable(RuntimeError):
    """The synchronized OKKI product catalog cannot safely serve requests."""


_CATALOG_GUIDANCE = "配件目录暂不可用，请检查OKKI产品同步任务/同步表"


def search_candidates(db: Session, keyword: str | None, limit: int = 50) -> list[dict]:
    """Return one active OKKI product/SKU candidate per SKU."""
    if local_mode():
        from app.invoice.accessory_local_service import search_candidates as native_search
        return native_search(db, keyword, limit)
    product_columns, _sku_columns = _catalog_columns(db)
    name_column = _name_column(product_columns)

    params: dict[str, object] = {"limit": min(max(int(limit), 1), 50)}
    keyword_clause = ""
    if keyword and keyword.strip():
        keyword_clause = (
            f"AND (p.`{name_column}` LIKE :keyword "
            "OR p.model LIKE :keyword OR p.color LIKE :keyword)"
        )
        params["keyword"] = f"%{keyword.strip()}%"

    schema = product_service._schema()
    rows = _execute_catalog(db, text(f"""
        SELECT DISTINCT
               p.product_id,
               s.sku_id,
               p.`{name_column}` AS accessory_name,
               p.model AS accessory_model,
               p.color AS accessory_color
        FROM `{schema}`.okki_products p
        JOIN `{schema}`.okki_product_skus s ON s.product_id = p.product_id
        WHERE p.disable_flag = 0
          AND s.disable_flag = 0
          {keyword_clause}
        ORDER BY p.`{name_column}`, p.product_id, s.sku_id
        LIMIT :limit
    """), params, operation="候选产品").mappings().all()
    return [
        {
            "product_id": int(row["product_id"]),
            "sku_id": int(row["sku_id"]),
            "accessory_name": str(row["accessory_name"] or ""),
            "accessory_model": str(row["accessory_model"] or ""),
            "accessory_color": str(product_service.okki_accessory_source_color(
                row["accessory_name"], row["accessory_color"],
            ) or ""),
        }
        for row in rows
    ]


def list_prices(
    db: Session,
    keyword: str | None = None,
    customer_id: str | None = None,
    active_only: bool = False,
    currency: str | None = None,
) -> list[dict]:
    if local_mode():
        from app.invoice.accessory_local_service import list_prices as native_list
        return native_list(db, keyword, customer_id, active_only, currency)
    query = db.query(StdPrice).filter(StdPrice.product_kind == "accessory", StdPrice.local_sku_id.is_(None))
    if currency and currency.strip():
        query = query.filter(func.upper(StdPrice.currency) == currency.strip().upper())
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        query = query.filter(or_(
            StdPrice.accessory_name.like(like),
            StdPrice.accessory_model.like(like),
            StdPrice.accessory_color.like(like),
        ))
    if active_only:
        _catalog_columns(db)
        schema = product_service._schema()
        query = query.filter(text(f"""
            EXISTS (
                SELECT 1
                FROM `{schema}`.okki_products p
                JOIN `{schema}`.okki_product_skus s
                  ON s.product_id = p.product_id
                 AND s.sku_id = ark_std_prices.sku_id
                 AND s.disable_flag = 0
                WHERE p.product_id = ark_std_prices.product_id
                  AND p.disable_flag = 0
            )
        """))
    try:
        rows = query.order_by(StdPrice.accessory_name, StdPrice.accessory_model, StdPrice.id).all()
    except SQLAlchemyError as exc:
        if not active_only:
            raise
        message = f"OKKI配件目录活跃产品查询失败: {exc}"
        logger.warning(message)
        print(f"[invoice] {message}", flush=True)
        raise AccessoryCatalogUnavailable(_CATALOG_GUIDANCE) from exc
    rule = price_service.get_customer_rule_row(db, customer_id) if customer_id else None
    return [_serialize_price(row, rule) for row in rows]


def upsert_price(db: Session, payload, user_id: int | None) -> StdPrice:
    if local_mode():
        from app.invoice.accessory_local_service import upsert_price as native_upsert
        return native_upsert(db, payload, user_id)
    snapshot = _load_active_snapshot(db, int(payload.product_id), int(payload.sku_id))
    price_id = getattr(payload, "id", None)

    row = None
    if price_id is not None:
        row = (
            db.query(StdPrice)
            .filter(StdPrice.id == int(price_id), StdPrice.product_kind == "accessory", StdPrice.local_sku_id.is_(None))
            .first()
        )
        if not row:
            raise ValueError("配件价格记录不存在或不是配件价格，无法编辑")

    duplicate_query = db.query(StdPrice).filter(
        StdPrice.product_kind == "accessory",
        StdPrice.product_id == int(payload.product_id),
        StdPrice.sku_id == int(payload.sku_id),
    )
    if row is not None:
        duplicate_query = duplicate_query.filter(StdPrice.id != row.id)
    if duplicate_query.first():
        raise ValueError("该 OKKI 产品/SKU 已配置配件标准价，请直接编辑现有记录")

    if row is None:
        row = StdPrice(product_kind="accessory")
        db.add(row)

    row.product_id = int(payload.product_id)
    row.sku_id = int(payload.sku_id)
    row.accessory_name = snapshot["accessory_name"]
    row.accessory_model = snapshot["accessory_model"]
    row.accessory_color = snapshot["accessory_color"]
    row.series_grade = None
    row.length = None
    row.weight_unit = None
    row.color_type = None
    row.price = Decimal(payload.price)
    row.currency = str(payload.currency).upper()
    row.updated_by = user_id
    return row


def delete_price(db: Session, id: int) -> bool:
    row = (
        db.query(StdPrice)
        .filter(StdPrice.id == id, StdPrice.product_kind == "accessory",
                StdPrice.local_sku_id.is_not(None) if local_mode() else StdPrice.local_sku_id.is_(None))
        .first()
    )
    if not row:
        return False
    db.delete(row)
    return True


def _name_column(columns: set[str]) -> str | None:
    if "name" in columns:
        return "name"
    if "product_name" in columns:
        return "product_name"
    return None


def _load_active_snapshot(db: Session, product_id: int, sku_id: int) -> dict:
    product_columns, _sku_columns = _catalog_columns(db)
    name_column = _name_column(product_columns)

    schema = product_service._schema()
    product = _execute_catalog(db, text(f"""
        SELECT p.`{name_column}` AS accessory_name,
               p.model AS accessory_model,
               p.color AS accessory_color
        FROM `{schema}`.okki_products p
        WHERE p.product_id = :product_id AND p.disable_flag = 0
        LIMIT 1
    """), {"product_id": product_id}, operation="产品快照").mappings().first()
    if not product:
        raise ValueError("OKKI 产品不存在或已停用，请重新搜索并选择有效产品")

    sku_exists = _execute_catalog(db, text(f"""
        SELECT 1
        FROM `{schema}`.okki_product_skus s
        WHERE s.product_id = :product_id
          AND s.sku_id = :sku_id
          AND s.disable_flag = 0
        LIMIT 1
    """), {"product_id": product_id, "sku_id": sku_id}, operation="SKU快照").first()
    if not sku_exists:
        raise ValueError("OKKI SKU 不存在、已停用或不属于该产品，请重新搜索并选择有效 SKU")

    return _validated_snapshot(product)


def _source_snapshot(product):
    color = product_service.okki_accessory_source_color(product["accessory_name"], product["accessory_color"])
    return {
        "accessory_name": str(product["accessory_name"] or "").strip(),
        "accessory_model": str(product["accessory_model"] or "").strip(),
        "accessory_color": str(color or "").strip(),
    }


def _validated_snapshot(product):
    snapshot = _source_snapshot(product)
    missing = [key.removeprefix("accessory_").title() for key, value in snapshot.items() if not value]
    if missing:
        raise ValueError(f"OKKI 产品缺少 {'/'.join(missing)}，请修正产品资料后重新选择")
    return snapshot


def load_configured_prices(db: Session, identities, *, currency, rule):
    """Batch the legacy OKKI pair lookup used by portal quotes."""
    pairs = sorted(set(identities))
    if not pairs or local_mode():
        # The portal's OKKI namespace passes numeric IDs. Native accessory prices
        # require prefixed local identities and cannot resolve these pairs.
        return {}
    configured = {}
    for offset in range(0, len(pairs), 500):
        query = select(StdPrice.product_id, StdPrice.sku_id, StdPrice.price, StdPrice.currency).where(
            StdPrice.product_kind == "accessory",
            tuple_(StdPrice.product_id, StdPrice.sku_id).in_(pairs[offset:offset + 500]))
        configured.update({(pid, sid): (price, code) for pid, sid, price, code in db.execute(query)
                           if str(code or "").upper() == currency})
    if not configured:
        return {}
    try:
        product_columns, _ = _catalog_columns(db)
        name = _name_column(product_columns)
        schema = product_service._schema()
        statement = text(f"""
            SELECT p.product_id, s.sku_id, p.`{name}` AS accessory_name,
                   p.model AS accessory_model, p.color AS accessory_color
            FROM `{schema}`.okki_products p
            JOIN `{schema}`.okki_product_skus s ON s.product_id = p.product_id
            WHERE p.disable_flag = 0 AND s.disable_flag = 0
                AND (p.product_id, s.sku_id) IN :pairs
        """).bindparams(bindparam("pairs", expanding=True))
        results = {}
        keys = list(configured)
        for offset in range(0, len(keys), 500):
            rows = _execute_catalog(db, statement, {"pairs": keys[offset:offset + 500]},
                                    operation="批量价格快照").mappings()
            for row in rows:
                if not all(_source_snapshot(row).values()):
                    continue
                pair = (int(row["product_id"]), int(row["sku_id"]))
                price, code = configured[pair]
                results[pair] = _configured_amounts(price, code, rule)
        return results
    except AccessoryCatalogUnavailable:
        # The schema/query helper has already logged the unavailable mirror.
        return {}


def _configured_amounts(price, currency, rule):
    standard = Decimal(price).quantize(_API_MONEY, rounding=ROUND_HALF_UP)
    return {"standard_price": standard, "customer_price": price_service.apply_rule(standard, rule),
            "currency": currency}


def _catalog_columns(db: Session) -> tuple[set[str], set[str]]:
    try:
        product_columns = product_service._table_columns(db, "okki_products")
        sku_columns = product_service._table_columns(db, "okki_product_skus")
    except SQLAlchemyError as exc:
        message = f"OKKI配件目录同步表探测失败: {exc}"
        logger.warning(message)
        print(f"[invoice] {message}", flush=True)
        raise AccessoryCatalogUnavailable(_CATALOG_GUIDANCE) from exc

    required_product = {"product_id", "model", "color", "disable_flag"}
    required_sku = {"product_id", "sku_id", "disable_flag"}
    product_missing = required_product - product_columns
    sku_missing = required_sku - sku_columns
    if not _name_column(product_columns):
        product_missing.add("name/product_name")
    if product_missing or sku_missing:
        message = (
            "OKKI配件目录同步表缺少必要列: "
            f"okki_products={sorted(product_missing)}, "
            f"okki_product_skus={sorted(sku_missing)}"
        )
        logger.warning(message)
        print(f"[invoice] {message}", flush=True)
        raise AccessoryCatalogUnavailable(_CATALOG_GUIDANCE)
    return product_columns, sku_columns


def _execute_catalog(db: Session, statement, params: dict, *, operation: str):
    try:
        return db.execute(statement, params)
    except SQLAlchemyError as exc:
        message = f"OKKI配件目录{operation}查询失败: {exc}"
        logger.warning(message)
        print(f"[invoice] {message}", flush=True)
        raise AccessoryCatalogUnavailable(_CATALOG_GUIDANCE) from exc


def resolve_configured_price(
    db: Session,
    *,
    customer_id: str | None,
    product_id: int,
    sku_id: int,
    currency: str,
) -> dict:
    """Resolve one accessory price by its exact OKKI identity.

    Invoice saving must never use catalog keyword candidates: one wrong match
    changes a financial snapshot. The configured product/SKU pair and currency
    therefore have to match exactly and still be active in the OKKI catalog.
    """
    if local_mode():
        from app.invoice.accessory_local_service import resolve_configured_price as native_resolve
        return native_resolve(db, customer_id=customer_id, product_id=product_id, sku_id=sku_id, currency=currency)
    row = (
        db.query(StdPrice)
        .filter(
            StdPrice.product_kind == "accessory",
            StdPrice.product_id == int(product_id),
            StdPrice.sku_id == int(sku_id),
        )
        .first()
    )
    invoice_currency = str(currency or "USD").upper()
    if row is None or str(row.currency or "").upper() != invoice_currency:
        raise ValueError(
            f"配件 product_id={product_id}, sku_id={sku_id} 未配置 {invoice_currency} 标准价格；"
            "请先到发票标准价格表配置后再保存"
        )
    try:
        snapshot = _load_active_snapshot(db, int(product_id), int(sku_id))
    except AccessoryCatalogUnavailable as exc:
        raise ValueError(
            "配件目录暂不可用；请检查 OKKI 产品同步任务/同步表后重试"
        ) from exc
    except ValueError as exc:
        raise ValueError(
            f"配件 product_id={product_id}, sku_id={sku_id} 的标准价格配置已失效；"
            "请到发票标准价格表重新选择有效的 OKKI 产品/SKU"
        ) from exc

    rule = price_service.get_customer_rule_row(db, customer_id)
    return {**_configured_amounts(row.price, row.currency, rule), **snapshot}


def validate_active_identity(db: Session, *, product_id: int, sku_id: int) -> dict:
    """Re-check an accessory against the live OKKI catalog before pushing."""
    if local_mode():
        from app.invoice.accessory_local_service import identity, snapshot
        return snapshot(*identity(db, product_id, sku_id))
    return _load_active_snapshot(db, int(product_id), int(sku_id))


def _serialize_price(row: StdPrice, rule) -> dict:
    standard_price = Decimal(row.price)
    customer_price = price_service.apply_rule(standard_price, rule)
    return {
        "id": row.id,
        "product_kind": row.product_kind,
        "product_id": row.product_id,
        "sku_id": row.sku_id,
        "accessory_name": row.accessory_name,
        "accessory_model": row.accessory_model,
        "accessory_color": row.accessory_color,
        "standard_price": standard_price.quantize(_API_MONEY, rounding=ROUND_HALF_UP),
        "customer_price": customer_price.quantize(_API_MONEY, rounding=ROUND_HALF_UP),
        "currency": row.currency,
        "updated_at": row.updated_at,
    }
