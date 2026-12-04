"""Fail-closed inventory observation validation; quantities never imply reservation."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_FLOOR

from app.portal.errors import PortalError, reject


MAX_ORDER_QUANTITY = 10_000
STOCK_BAND = 100


def public_stock_limit(limit: int | None) -> int | str | None:
    return f"{STOCK_BAND}+" if limit is not None and limit >= STOCK_BAND else limit


@dataclass(frozen=True)
class InventoryObservation:
    quantity: Decimal
    unit: str
    observed_at: datetime
    source: str


def validate_observation(observation: InventoryObservation | None, *, now: datetime,
                         max_age_seconds: int, quantity: int, inventory_unit: str,
                         conversion_factor: Decimal, safety_buffer: Decimal,
                         minimum: int = 1, step: int = 1, stock_threshold: Decimal = Decimal("0"),
                         item_id: str | None = None):
    if observation is None or not observation.observed_at or not observation.source:
        reject("INVENTORY_UNAVAILABLE", "Inventory cannot be confirmed right now.", 503)
    if type(quantity) is not int or not minimum <= quantity <= MAX_ORDER_QUANTITY or step <= 0 or quantity % step:
        reject("INVALID_INPUT", "Quantity does not meet the minimum or increment.", 422)
    if not isinstance(observation.quantity, Decimal) or not observation.quantity.is_finite() or observation.quantity < 0:
        reject("INVENTORY_UNAVAILABLE", "Inventory quantity is not reliable.", 503)
    if not conversion_factor.is_finite() or conversion_factor <= 0 or not safety_buffer.is_finite() or safety_buffer < 0:
        reject("INVENTORY_UNAVAILABLE", "The inventory unit is not configured.", 503)
    if observation.unit != inventory_unit or not inventory_unit:
        reject("INVENTORY_UNAVAILABLE", "The inventory unit cannot be verified.", 503)
    age = (now - observation.observed_at).total_seconds()
    if age < 0 or age > max_age_seconds or max_age_seconds <= 0:
        reject("INVENTORY_UNAVAILABLE", "Inventory information needs to be refreshed.", 503)
    if not stock_threshold.is_finite() or stock_threshold < 0:
        reject("INVENTORY_UNAVAILABLE", "The inventory threshold is not configured.", 503)
    units = sellable_units(observation, conversion_factor, safety_buffer)
    limit = min(units, MAX_ORDER_QUANTITY) // step * step
    if observation.quantity < stock_threshold or limit < minimum:
        limit = 0
    if quantity > limit:
        issues = [] if item_id is None else [{"item_id": item_id, "code": "STOCK_CHANGED", "max_order_qty": public_stock_limit(limit)}]
        if limit >= STOCK_BAND:
            message = "Insufficient stock. Reduce the quantity and try again."
        elif limit:
            message = f"Available inventory allows a maximum of {limit} for this product. Adjust the quantity and try again."
        else:
            message = "Available inventory does not meet the ordering requirements for this product. Remove it to continue."
        raise PortalError("STOCK_CHANGED", message, issues=issues)
    return limit


def sellable_units(observation, conversion_factor, safety_buffer):
    available = max(Decimal("0"), observation.quantity - safety_buffer)
    return int((available / conversion_factor).to_integral_value(rounding=ROUND_FLOOR))


def item_safety_buffer(item):
    # Family safety_buffer stores the sellout threshold, never a deduction.
    return Decimal("0") if item.family_id is not None else item.safety_buffer


def validate_item_quantity(item, observation, *, now, max_age_seconds, quantity):
    return validate_observation(observation, now=now, max_age_seconds=max_age_seconds,
        quantity=quantity, inventory_unit=item.inventory_unit,
        conversion_factor=item.conversion_factor, safety_buffer=item_safety_buffer(item),
        stock_threshold=item_stock_threshold(item), minimum=item.min_qty, step=item.step_qty,
        item_id=item.public_id)


def item_stock_threshold(item):
    """Family thresholds are in inventory units; ungrouped defaults use sale units."""
    if item.family_id is not None:
        return item.safety_buffer
    name = " ".join(str((item.standard_json or {}).get("product_display") or "").lower().replace("_", " ").replace("-", " ").split())
    units = 5 if "butterfly" in name else 200 if any(value in name for value in ("tape hair", "k tape", "nano tape", "i tape")) else 30
    return Decimal(units) * item.conversion_factor
