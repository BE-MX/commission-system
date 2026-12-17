"""FedEx iClear HS rules. Only exact matches may authorize a C declaration."""
import re
from decimal import Decimal, InvalidOperation

from app.invoice_shipping import fedex_declaration

# The C declaration dictionary disables OEM (3) and excludes benefit code 3,
# even when HS search lists them. Search may return numeric or textual options.
_C_OPTIONS = {
    "品牌类型": {"0": "无品牌", "1": "境内自主品牌", "2": "境内收购品牌", "4": "境外品牌（其他）"},
    "出口享惠情况": {"0": "不享受优惠关税", "1": "享受优惠关税", "2": "不能确定是否享受优惠"},
}


class LookupFailure(Exception):
    """Safe to show to the operator."""


def _text(value):
    return "" if value is None else str(value).strip()


def _options(row, index, label):
    if label in _C_OPTIONS:
        return [dict(value=k, label=v) for k, v in _C_OPTIONS[label].items()]
    if _text(row.get(f"selectFlag{index}")) != "1":
        return []
    raw = _text(row.get(f"select{index}"))
    if raw.startswith(("(", "（")) and raw.endswith((")", "）")):
        raw = raw[1:-1]
    options = [s.strip() for s in raw.split("、") if s.strip()]
    if not options:
        raise LookupFailure("FedEx 未返回有效的申报要素选项，请重新查询。")
    return [dict(value=s, label=s) for s in options]


def _rule(row, exact):
    code = _text(row.get("skuCode"))
    name = _text(row.get("skuName"))
    first = _text(row.get("unitLegalFirstCode"))
    second = _text(row.get("unitLegalSecondCode"))
    restricted = _text(row.get("restrictedC"))
    if not name or not re.fullmatch("[0-9]{10}", code):
        raise LookupFailure("FedEx 返回的商品编号或名称有误，请重新查询。")
    elements = []
    if exact and restricted != "1":
        if restricted not in {"0", "1"} or not re.fullmatch("[0-9]{3}", first) or (
            (second or row.get("unitLegalSecond")) and not re.fullmatch("[0-9]{3}", second)
        ):
            raise LookupFailure("FedEx 未返回完整的申报限制或法定单位，请重新查询。")
        for i in range(1, 21):
            key = f"element{i}"
            label = _text(row.get(key))
            if not label or label == "品名":
                continue
            required = _text(row.get(f"flag{i}"))
            if required not in {"0", "1"}:
                raise LookupFailure("FedEx 未返回完整的申报要素要求，请重新查询。")
            elements.append(dict(key=key, label=label, required=required == "1" or label in _C_OPTIONS,
                                 options=_options(row, i, label)))
        if [e["label"] for e in elements[:2]] != list(_C_OPTIONS):
            raise LookupFailure("FedEx 未返回品牌类型和出口享惠情况，请重新查询。")
    return dict(hs_code=code, name_cn=name, restricted=restricted == "1", elements=elements,
                unit1=first, unit1_name=_text(row.get("unitLegalFirst")),
                unit2=second, unit2_name=_text(row.get("unitLegalSecond")))


def _rows(settings, path, body):
    try:
        data = fedex_declaration._post(settings, path, body)
    except Exception:
        # Transport errors can contain request headers. Never surface their text.
        raise LookupFailure("暂时无法查询 FedEx 商品编号，请稍后重试。") from None
    if not isinstance(data, dict) or data.get("success") is not True or str(data.get("code")) != "0":
        raise LookupFailure("FedEx 商品编号查询失败，请核对申报配置和查询条件。")
    rows = data.get("hsCodeResultList")
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise LookupFailure("FedEx 返回的商品信息有误，请重新查询。")
    return [row for row in rows if row.get("validate") is not False]


def lookup_many(settings, codes: list[str]) -> dict[str, dict]:
    unique = list(dict.fromkeys(_text(code) for code in codes))
    if any(not re.fullmatch("[0-9]{10}", code) for code in unique):
        raise LookupFailure("出口商品编号须为十位数字。")
    rules = {}
    for start in range(0, len(unique), 100):
        batch = unique[start:start + 100]
        for row in _rows(settings, "hscodeRequest", {"hscode": ",".join(batch)}):
            code = _text(row.get("skuCode"))
            if code in batch:
                rule = _rule(row, exact=True)
                if code in rules and rules[code] != rule:
                    raise LookupFailure("FedEx 返回的同一商品编码规则不一致，请核实后再申报。")
                rules[code] = rule
    return rules


def lookup(settings, *, code="", name="") -> list[dict]:
    code, name = _text(code), _text(name)
    if not (code or name) or (code and not re.fullmatch("[0-9]{4,10}", code)):
        raise LookupFailure("请输入 4 至 10 位商品编号或至少两个字的品名。")
    if name and not 2 <= len(name) <= 1000:
        raise LookupFailure("品名须为 2 至 1000 个字符。")
    if len(code) == 10 and not name:
        return list(lookup_many(settings, [code]).values())
    rows = _rows(settings, "fuzzyQuery", {"skuCode": code, "skuName": name})
    # Eight-digit tariff headings cannot be selected for this C declaration.
    return [_rule(row, exact=False) for row in rows
            if re.fullmatch("[0-9]{10}", _text(row.get("skuCode")))]


def validate_line(line: dict, rule: dict) -> str:
    if not rule or line.get("hs_code") != rule.get("hs_code"):
        return "未查到对应的 FedEx 商品编号，请重新选择。"
    if rule["restricted"]:
        return "此商品编号限制出口 C 类申报，请核对商品编号和申报类别。"
    extra = line.get("extra") or {}
    values = _text(extra.get("model")).split("|")
    elements = rule["elements"]
    if not elements or len(values) != len(elements):
        return "申报要素数量与商品编号不符，请按顺序填写并保留空项。"
    for value, element in zip(values, elements):
        label = element["label"]
        if element["required"] and not value.strip():
            return f"请填写申报要素「{label}」。"
        if value and element["options"] and value not in {o["value"] for o in element["options"]}:
            return f"请选择有效的申报要素「{label}」。"
    for i, suffix, label in ((1, "First", "第一"), (2, "Second", "第二")):
        unit = rule[f"unit{i}"]
        code = _text(extra.get("unitLegal" + suffix))
        qty = _text(extra.get("qtyLegal" + suffix))
        if not unit:
            if code or qty:
                return f"此商品编号无需填写{label}法定单位和数量。"
            continue
        if code != unit:
            return f"{label}法定单位应为{rule[f'unit{i}_name']}（{unit}）。"
        try:
            amount = fedex_declaration._number(qty)
            if unit == "035" and amount != Decimal(str(line.get("weight_kg"))):
                return f"{label}法定数量按千克申报，须与该行净重一致。"
            if unit == extra.get("knockdownUnit") and amount != Decimal(str(line.get("quantity"))):
                return f"{label}法定单位与成交单位相同，数量须一致。"
        except (InvalidOperation, ValueError):
            return f"{label}法定数量须大于零，整数最多十位，小数最多五位。"
    return ""
