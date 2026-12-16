"""Reference client. Pass a trusted SHA-256 from the handoff, never from the file."""
import re
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from . import rules as r

RESPONSES = {
    None: ("OK", "ANSWER"),
    "MULTIPLE_MATCHES": ("AMBIGUOUS", "ASK_CLARIFY"),
    "NOT_IN_PUBLIC_CATALOG": ("NOT_FOUND", "ASK_CLARIFY"),
    "UNSUPPORTED_INCOTERM": ("OUT_OF_RANGE", "HANDOFF"),
    "EXPIRED": ("STALE", "HANDOFF"),
    **{reason: ("UNKNOWN", "HANDOFF") for reason in (
        "LINK_NOT_AVAILABLE", "NOT_MAINTAINED", "CATALOG_INVALID", "CLOCK_INVALID", "CATALOG_WITHDRAWN")},
}
SUMMARY = ("sku", "name_en", "category")
DETAILS = ("length_inch", "color_code", "weight_g")
UNIT = re.compile(r'(?<![\w#.])(\d+(?:\.\d+)?)\s*(inches\b|inch\b|in\b|"|grams\b|gram\b|g\b)')


def response(version, reason, source=None, data=None):
    status, action = RESPONSES[reason]
    return dict(status=status, reason_code=reason, data=data, next_action=action,
                catalog_version=version, source_updated_at=source and source.get("verified_at", source.get("source_updated_at")),
                valid_until=source and source["valid_until"], request_id=str(uuid4()))


def normalize(text):
    return text.lower().replace("-", " ").replace("_", " ")


def matches(item, text):
    a = item["public_attributes"]
    color = a["color_code"].lower().removeprefix("#")
    words = normalize(item["name_en"] + " " + item["category"]).split()
    text = normalize(text)
    # Match composite colors before unit and word parsing splits them apart.
    parts = normalize(color).split()
    if len(parts) > 1:
        pattern = r"(?<!\S)#?" + r"\s+".join(map(re.escape, parts)) + r"(?!\S)"
        text, count = re.subn(pattern, " ", text)
        if count and not text.strip():
            return True
    for number, unit in UNIT.findall(text):
        key = "weight_g" if unit.startswith("g") else "length_inch"
        if Decimal(number) != Decimal(str(a[key])):
            return False
    for word in UNIT.sub(" ", text).split():
        if word.startswith("#"):
            if word[1:] != color:
                return False
        elif word.isdecimal():
            if word != color and Decimal(word) != a["length_inch"]:
                return False
        elif word != color and word not in words:
            return False
    return bool(text.strip())


def search_args(keyword, category=None, limit=3):
    if (not isinstance(keyword, str) or not 2 <= len(keyword.strip()) <= 80 or len(keyword) > 80
            or any(c in keyword for c in "*?%") or type(limit) is not int or not 1 <= limit <= 5
            or category is not None and category not in r.CATEGORIES.values()):
        raise ValueError("搜索参数错误")
    return keyword.strip(), category, limit


def lookup(path, sha256, operation, *, at=None, **params):
    if operation not in ("search", "link", "price"):
        raise ValueError("未知查询操作")
    if operation == "search":
        try:
            keyword, category, limit = search_args(**params)
        except TypeError as exc:
            raise ValueError("搜索参数错误") from exc
    elif set(params) != {"sku"} or not isinstance(params["sku"], str):
        raise ValueError("需要 SKU")
    try:
        raw = Path(path).read_bytes()
        if r.digest(raw) != sha256:
            raise ValueError
        doc = r.decode(raw)
        r.validate(doc)
    except (OSError, ValueError, OverflowError, RecursionError):
        return response(None, "CATALOG_INVALID")
    version = doc["catalog_version"]
    now = at or r.clock()
    if now < r.parse(doc["generated_at"]):
        return response(version, "CLOCK_INVALID")
    if doc["catalog_status"] == "WITHDRAWN":
        return response(version, "CATALOG_WITHDRAWN")
    if now >= r.parse(doc["valid_until"]):
        return response(version, "EXPIRED", doc)
    items = doc["items"]
    if operation != "search":
        item = next((i for i in items if i["sku"] == params["sku"]), None)
        if not item:
            return response(version, "NOT_IN_PUBLIC_CATALOG", doc)
        if operation != "link":
            return response(version, "NOT_MAINTAINED")
        card = item["alibaba_card"]
        if not card:
            return response(version, "LINK_NOT_AVAILABLE")
        if now >= r.parse(card["valid_until"]):
            return response(version, "EXPIRED", card)
        return response(version, None, card, {k: v for k, v in card.items() if k != "valid_until"})

    pool = [i for i in items if category is None or i["category"] == category]
    exact = [i for i in pool if i["sku"].lower() == keyword.lower()]
    hits = exact or [i for i in pool if matches(i, keyword)]
    if not hits:
        return response(version, "NOT_IN_PUBLIC_CATALOG", doc)
    if len(hits) > 1:
        candidates = [{**{k: i[k] for k in SUMMARY}, **{k: i["public_attributes"][k] for k in DETAILS}}
                      for i in hits[:limit]]
        return response(version, "MULTIPLE_MATCHES", doc, {"candidates": candidates})
    item = hits[0]
    public = {k: v for k, v in item.items() if k not in ("alibaba_card", "source_updated_at", "valid_until")}
    public["match_type"] = "EXACT" if exact else "FUZZY"
    return response(version, None, item, {"items": [public]})
