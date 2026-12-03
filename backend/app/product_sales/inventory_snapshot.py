"""只读库存快照加载器（供产品风向标 2.0 备货与周转分析，5 分钟内存缓存）。

镜像模式读取小满镜像和备货配置，本地模式复用本地备货读取。
"""

from __future__ import annotations

import logging
import threading
from time import monotonic

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.order_intelligence.filtering import name_color
from app.product_sales import metrics, radar_service

logger = logging.getLogger("product_sales")

_CACHE_TTL_SECONDS = 300
_cache: dict[str, tuple[float, list[dict]]] = {}
_cache_lock = threading.Lock()
_load_lock = threading.Lock()


def load_inventory_snapshot(db: Session) -> list[dict]:
    """加载全部活跃产品的可用库存、实物库存、生产在途与安全库存配置（只读）。"""
    settings = get_settings()
    if settings.TRANSACTION_MODE == "local":
        from app.stock.local_query_service import query

        rows = query(db, all_rows=True)["items"]
        return [
            _snapshot_row({**row, "unit": f"{row['weight_grams']}g", "in_transit_qty": row["production_in_transit"]})
            for row in rows
            if row["enable_count"] > 0 or row["real_count"] > 0 or row["production_in_transit"] > 0 or row["updated_at"]
        ]

    schema = settings.BUSINESS_DB_NAME
    sql = f"""
        SELECT p.product_id,
               COALESCE(NULLIF(p.name, ''), p.cn_name, '') AS product_name,
               p.model, p.color, p.size, p.unit,
               COALESCE(inv.enable_count, 0) AS enable_count,
               COALESCE(inv.real_count, 0) AS real_count,
               COALESCE(ss.safety_stock, 0) AS safety_stock,
               COALESCE(ss.lead_time_days, 30) AS lead_time_days,
               COALESCE(it.in_transit_qty, 0) AS in_transit_qty,
               COALESCE(it.has_urgent, 0) AS has_urgent
        FROM `{schema}`.okki_products p
        LEFT JOIN (
            SELECT product_id,
                   SUM(enable_count) AS enable_count,
                   SUM(real_count) AS real_count
            FROM `{schema}`.okki_inventory
            WHERE disable_flag = 0
            GROUP BY product_id
        ) inv ON inv.product_id = p.product_id
        LEFT JOIN ark_safety_stock ss ON ss.product_id = p.product_id
        LEFT JOIN (
            SELECT i.product_id,
                   SUM(GREATEST(0, i.order_qty - i.received_qty)) AS in_transit_qty,
                   MAX(i.is_urgent) AS has_urgent
            FROM ark_production_order_items i
            JOIN ark_production_orders o ON o.id = i.order_id
            WHERE i.status = 0 AND o.status = 0 AND o.deleted_flag = 0
            GROUP BY i.product_id
        ) it ON it.product_id = p.product_id
        WHERE COALESCE(inv.enable_count, 0) > 0
           OR COALESCE(inv.real_count, 0) > 0
           OR COALESCE(it.in_transit_qty, 0) > 0
           OR ss.product_id IS NOT NULL
    """
    return [_snapshot_row(raw) for raw in db.execute(text(sql)).mappings()]


def _snapshot_row(raw) -> dict:
    name = str(raw["product_name"] or "").strip()
    parts = [part.strip() for part in name.split("/")]
    model = str(raw["model"] or "").strip() or (parts[0] if parts else "")
    grade, spec = radar_service.split_grade(model)
    color = str(raw["color"] or "").strip() or name_color(name) or metrics.UNKNOWN_LABEL
    size = str(raw["size"] or "").strip() or (parts[1] if len(parts) >= 2 else "") or metrics.UNKNOWN_LABEL
    grams = metrics.parse_grams(raw["unit"])
    sku_key = (
        " · ".join((spec, color, size))
        if spec and color != metrics.UNKNOWN_LABEL and size != metrics.UNKNOWN_LABEL
        else ""
    )
    return {
        "product_id": str(raw["product_id"] or "").strip(),
        "product_name": name,
        "model": model,
        "grade": grade,
        "spec": spec,
        "color": color,
        "size": size,
        "sku_key": sku_key,
        "unit_grams": float(grams) if grams is not None else None,
        "enable_count": float(raw["enable_count"] or 0),
        "real_count": float(raw["real_count"] or 0),
        "in_transit_qty": float(raw["in_transit_qty"] or 0),
        "safety_stock": int(raw["safety_stock"] or 0),
        "lead_time_days": max(1, int(raw["lead_time_days"] or 30)),
        "has_urgent": bool(raw["has_urgent"]),
    }


def cached_inventory_snapshot(db: Session) -> list[dict]:
    """5 分钟单飞缓存；库存读取异常时降级为空并打日志，不阻塞销售风向标。"""
    key = get_settings().TRANSACTION_MODE

    def fresh():
        entry = _cache.get(key)
        return entry[1] if entry and monotonic() - entry[0] < _CACHE_TTL_SECONDS else None

    with _cache_lock:
        hit = fresh()
    if hit is not None:
        return hit
    with _load_lock:
        with _cache_lock:
            hit = fresh()
        if hit is not None:
            return hit
        try:
            rows = load_inventory_snapshot(db)
        except Exception as exc:
            logger.warning("product_sales inventory snapshot load failed: %s", exc)
            print(f"[product_sales] inventory snapshot load failed: {exc}", flush=True)
            return []
        with _cache_lock:
            _cache[key] = (monotonic(), rows)
        return rows
