"""内贸订单大类：毛坯备货无价格，路线在订单明细上按用途锁定。"""

from decimal import Decimal

from sqlalchemy import case, func

from app.domestic import constants as C
from app.production.models import ProcessRoute, ProcessRouteStep


PRODUCTION_FIELDS = ("guest_name", "guest_order_date", "hairstyle", "hairstyle_images", "style_requirement", "style_images")
PRODUCTION_HEADER_EXCLUDED = {
    "customer_id", "order_category", "order_type", "order_channel", "required_ship_date",
}


def is_production(order) -> bool:
    return getattr(order, "order_kind", None) == "production"


def normalize_production_input(item) -> None:
    item.attrs.hair_style_series = None
    item.expected_quote = None
    item.manual_discount_price = None
    item.special_price = None
    item.labor_fee = Decimal("0")
    for field in PRODUCTION_FIELDS:
        setattr(item, field, [] if field.endswith("images") else None)


def route_name(order_kind: str, order_category: str | None, product_type: str) -> str:
    source = C.DEFAULT_ROUTE_NAMES[product_type]
    if order_kind == "production":
        return f"生产订单 · {source}"
    if order_category == "normal":
        return f"业务普单 · {source}"
    return source


def resolve_order_route(db, *, order_kind, order_category, product_type) -> int | None:
    name = route_name(order_kind, order_category, product_type)
    route = db.query(ProcessRoute).filter(
        ProcessRoute.name == name, ProcessRoute.status == 1,
    ).first()
    if route is None:
        return None
    if not db.query(ProcessRouteStep.id).filter(ProcessRouteStep.route_id == route.id).first():
        return None
    return route.id


def order_route_options(db) -> tuple[dict, dict]:
    """一次读取三种订单路线及原有默认路线的工序数。"""
    names_by_group = {
        group: {product: route_name(kind, category, product) for product in C.PRODUCT_TYPES}
        for group, kind, category in (
            ("production", "production", None),
            ("normal", "business", "normal"),
            ("special", "business", "special"),
        )
    }
    names = [name for group in names_by_group.values() for name in group.values()]
    # Match configured names with the same database collation as single-route resolution.
    matched_name = case(*[(ProcessRoute.name == name, name) for name in names])
    rows = db.query(
        matched_name, ProcessRoute.id, ProcessRoute.name, func.count(ProcessRouteStep.id),
    ).join(ProcessRouteStep, ProcessRouteStep.route_id == ProcessRoute.id).filter(
        ProcessRoute.name.in_(names), ProcessRoute.status == 1,
    ).group_by(ProcessRoute.id, ProcessRoute.name).all()
    route_ids = {key: route_id for key, route_id, _name, _count in rows}
    order_routes = {
        group: {
            product: {"route_id": route_ids[name], "route_name": name}
            for product, name in products.items() if name in route_ids
        }
        for group, products in names_by_group.items()
    }
    by_name = {name: {"id": route_id, "name": name, "step_count": count} for _key, route_id, name, count in rows}
    default_routes = {product: by_name[name] for product, name in C.DEFAULT_ROUTE_NAMES.items() if name in by_name}
    return order_routes, default_routes
