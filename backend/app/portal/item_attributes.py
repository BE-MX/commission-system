"""Read catalog attributes without changing the source SKU snapshot."""
from app.portal.domain import normalize_text


def is_option_item(item) -> bool:
    return getattr(item, "option_values_json", None) is not None


def standard_color(item) -> str | None:
    if is_option_item(item):
        return item.color_name
    return (item.standard_json or {}).get("color")


def spec_fields(item) -> dict:
    if is_option_item(item):
        return {"length": "", "weight": ""}
    standard = item.standard_json or {}
    return {"length": standard.get("length"), "weight": standard.get("weight")}


def mapping_keys(item) -> dict:
    if is_option_item(item):
        return {"model_key": normalize_text(item.display_name), "color_key": normalize_text(item.color_name)}
    standard = item.standard_json or {}
    return {"model_key": standard.get("model_key"), "color_key": standard.get("color_key")}
