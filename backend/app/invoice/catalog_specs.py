"""Bounded active-catalog specifications; no price, stock or customer lookup."""

import logging
import re
from typing import Any

from sqlalchemy import inspect as sa_inspect, text
from app.core.config import get_settings
from app.invoice import product_service
from app.system.models import SysDict

logger = logging.getLogger("commission.invoice.catalog_specs")

_SPEC_VOCAB_PERMISSIONS = frozenset({
    "invoice:read",
    "invoice:write",
    "invoice_price:read",
})
_FORBIDDEN_SPEC_FIELDS = frozenset({
    "available_stock",
    "stock_warning",
    "price",
    "standard_price",
    "price_per_piece",
    "price_source",
    "cost",
    "customer_id",
    "customer_price",
})


def normalized_length(value):
    return re.sub(r'(?:inches|inch|英寸|寸|["“”″])', '', str(value).casefold()).strip()


def can_read_specs(identity):
    return 'super_admin' in identity.get('roles', []) or bool(set(identity.get('permissions', [])).intersection({'invoice:read', 'invoice:write', 'invoice_price:read'}))


def can_read_spec_vocabulary(identity: dict) -> bool:
    if 'super_admin' in identity.get('roles', []):
        return True
    return bool(set(identity.get('permissions', [])) & _SPEC_VOCAB_PERMISSIONS)


def _strip_sensitive_spec_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in _FORBIDDEN_SPEC_FIELDS}


def _lookup_specs_unlocked(db, terms, length=None):
    if not terms or len(terms) > 6 or any(not isinstance(term, str) or not 2 <= len(term) <= 80 for term in terms):
        raise ValueError('invalid product scope')
    from app.trade.service import local_mode
    if local_mode():
        from app.catalog.query_service import lookup_specs as native_specs
        return native_specs(db, terms, length)
    columns = product_service._table_columns(db, 'okki_products')
    if not {'model', 'size', 'unit'}.issubset(columns):
        return {'status': 'unavailable', 'matches': [], 'available_lengths': []}
    schema = product_service._schema()
    params = {f'term{i}': '%' + term.casefold().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%' for i, term in enumerate(terms)}
    match = ' OR '.join(f"LOWER(p.model) LIKE :term{i} ESCAPE '!'" for i in range(len(terms)))
    scope = product_service._disable_filter('okki_products', columns, alias='p') + f' AND ({match})'
    sizes = db.execute(text(f'SELECT DISTINCT p.size FROM `{schema}`.okki_products p WHERE {scope} ORDER BY p.size LIMIT 31'), params).scalars().all()
    bounded_sizes = [str(size) for size in sizes[:30] if size]
    requested = normalized_length(length) if length else None
    length_filter = ''
    if requested:
        normalized = 'LOWER(p.size)'
        for marker in ['inches', 'inch', '英寸', '寸', '"', '“', '”', '″']:
            normalized = f"REPLACE({normalized}, '{marker}', '')"
        length_filter = f' AND TRIM({normalized}) = :length'
        params['length'] = requested
    statement = text(f'SELECT DISTINCT p.model, p.size, p.unit FROM `{schema}`.okki_products p WHERE {scope}{length_filter} ORDER BY p.model, p.size, p.unit LIMIT 21')
    rows = db.execute(statement, params).mappings().all()
    return {'status': 'matched' if rows else 'not_found', 'matched_by': 'family',
            'requested_length': requested, 'available_lengths': sorted(set(normalized_length(s) for s in bounded_sizes)),
            'matches': [dict(row) for row in rows[:20]], 'truncated': len(rows) > 20 or len(sizes) > 30,
            'scope': 'active_catalog_specifications_only',
            'limitations': 'Catalog entries are not stock availability or a sales commitment. Family matches are not one unique model. No match does not mean the product is unavailable for sale.'}


def lookup_specs(db, identity, terms, length=None):
    if not can_read_specs(identity):
        return {'status': 'permission_denied', 'matches': [], 'available_lengths': []}
    return _lookup_specs_unlocked(db, terms, length)


def list_catalog_spec_vocabulary(
    db,
    identity: dict,
    *,
    terms: list[str] | None = None,
    length: str | None = None,
) -> dict[str, Any]:
    """Return read-only product specification vocabulary and catalog series/sizes without price or stock."""
    if not can_read_spec_vocabulary(identity):
        return {"status": "permission_denied", "product_lines": [], "series_rules": [], "matches": [], "available_lengths": []}

    from app.whatsapp_translation.reply_catalog import catalog_rules

    try:
        rules = catalog_rules(get_settings())
        series_rules = [{"terms": list(rule.terms), "trigger": rule.trigger} for rule in rules]
    except Exception as exc:
        logger.warning("list_catalog_spec_vocabulary catalog_rules failed: %s", exc)
        print(f"[catalog_specs] catalog_rules failed: {exc}", flush=True)
        series_rules = []

    product_lines: list[dict[str, str]] = []
    bind = db.get_bind() if hasattr(db, "get_bind") else None
    if bind is not None and sa_inspect(bind).has_table(SysDict.__tablename__):
        rows = (
            db.query(SysDict.code, SysDict.label)
            .filter(SysDict.type == "knowledge_product_line", SysDict.is_active.is_(True))
            .order_by(SysDict.sort.asc(), SysDict.id.asc())
            .all()
        )
        product_lines = [{"code": r.code, "label": r.label} for r in rows]

    clean_terms = [str(t).strip() for t in (terms or []) if 2 <= len(str(t).strip()) <= 80][:6]
    spec_result: dict[str, Any] = {
        "status": "vocabulary_only",
        "matches": [],
        "available_lengths": [],
        "truncated": False,
    }
    if clean_terms:
        try:
            raw_spec = _lookup_specs_unlocked(db, clean_terms, length)
            spec_result = {
                "status": raw_spec.get("status", "not_found"),
                "requested_length": raw_spec.get("requested_length"),
                "available_lengths": list(raw_spec.get("available_lengths") or []),
                "matches": [_strip_sensitive_spec_fields(m) for m in (raw_spec.get("matches") or [])],
                "truncated": bool(raw_spec.get("truncated")),
            }
        except Exception as exc:
            logger.warning("list_catalog_spec_vocabulary _lookup_specs_unlocked failed: %s", exc)
            print(f"[catalog_specs] okki_products spec lookup failed: {exc}", flush=True)
            spec_result["status"] = "unavailable"
    elif bind is not None:
        try:
            from app.catalog.models import CatalogProduct, CatalogSku

            if sa_inspect(bind).has_table(CatalogProduct.__tablename__) and sa_inspect(bind).has_table(CatalogSku.__tablename__):
                rows = (
                    db.query(CatalogProduct.model, CatalogProduct.display_name, CatalogProduct.kind, CatalogSku.size, CatalogSku.unit)
                    .join(CatalogSku, CatalogSku.product_id == CatalogProduct.id)
                    .filter(CatalogProduct.active.is_(True), CatalogSku.active.is_(True))
                    .distinct()
                    .order_by(CatalogProduct.model.asc(), CatalogSku.size.asc(), CatalogSku.unit.asc())
                    .limit(51)
                    .all()
                )
                spec_result = {
                    "status": "matched" if rows else "not_found",
                    "matches": [
                        {
                            "model": r.model or "",
                            "product_display": r.display_name or "",
                            "product_kind": r.kind or "",
                            "size": r.size or "",
                            "unit": r.unit or "",
                        }
                        for r in rows[:50]
                    ],
                    "available_lengths": sorted({normalized_length(r.size) for r in rows[:50] if r.size}),
                    "truncated": len(rows) > 50,
                }
        except Exception as exc:
            logger.warning("list_catalog_spec_vocabulary catalog_products lookup failed: %s", exc)
            print(f"[catalog_specs] catalog_products spec lookup failed: {exc}", flush=True)
            spec_result["status"] = "vocabulary_only"

    return {
        "status": spec_result["status"],
        "product_lines": product_lines,
        "series_rules": series_rules,
        "available_lengths": spec_result.get("available_lengths", []),
        "matches": spec_result.get("matches", []),
        "truncated": bool(spec_result.get("truncated")),
        "scope": "read_only_catalog_specifications_no_price_no_stock_no_customer",
    }
