"""Continue a single confirmed booking after its label has been committed."""
import re

from fastapi import HTTPException

from app.core.config import get_settings
from app.invoice.linked_sync_service import edit_version
from app.invoice_shipping import declaration_defaults, declaration_form as forms, declarations, fedex_hs


def _issue(field, msg, item=0):
    return {"item": item, "field": field, "msg": msg}


def _fedex(form, settings, issues):
    lines = form["items"]
    if len(lines) > 20:
        issues.append(_issue("items", "FedEx C 类每票最多申报 20 行商品。"))
        return {}
    codes = list(dict.fromkeys(line["hs_code"] for line in lines if re.fullmatch("[0-9]{10}", line["hs_code"])))
    if not codes:
        return {}
    try:
        rules = fedex_hs.lookup_many(settings, codes)
    except fedex_hs.LookupFailure:
        issues.append(_issue("items", "FedEx 商品编码查询暂不可用，请重新查询后核对申报要素。"))
        return {}
    for i, line in enumerate(lines, 1):
        rule = rules.get(line["hs_code"])
        if not rule or rule["restricted"]:
            if line["hs_code"] in codes:
                issues.append(_issue("hs_code", "未查到对应编码或该编码限制 C 类出口，请核对。", i))
            continue
        if not line["name_cn"] and len(rule["name_cn"]) <= 512:
            line["name_cn"] = rule["name_cn"]
        values = line["extra"]
        for n, suffix in enumerate(("First", "Second"), 1):
            unit = rule[f"unit{n}"]
            if not unit:
                continue
            unit_key = "unitLegal" + suffix
            if values.get(unit_key) and values[unit_key] != unit:
                issues.append(_issue(unit_key, "法定单位与 FedEx 返回的单位不一致，请核对。", i))
                continue
            values[unit_key] = unit
            if unit == "035":
                values["qtyLegal" + suffix] = line["weight_kg"]
            elif unit == values.get("knockdownUnit"):
                values["qtyLegal" + suffix] = str(line["quantity"])
        reason = fedex_hs.validate_line(line, rule)
        if reason:
            issues.append(_issue("model", reason, i))
    return rules


def _missing(view, form):
    header = form["extra"]
    if view["kind"] == "9610" and not form["order_no"].strip():
        yield _issue("order_no", "请填写平台订单号。")
    required = set()
    if view["kind"] == "D" and header["tradeMode"] == "0110":
        required.add("contrNo")
    if view["carrier"] == "DHL" and view["kind"] == "C" and not header["ownerName"]:
        required.update(("tradeName", "tradeCoScc", "tradeCode"))
    for i, entry in enumerate([form, *form["items"]]):
        if i:
            if not entry["name_cn"].strip():
                yield _issue("name_cn", "请填写中文品名。", i)
            if not re.fullmatch("[0-9]{10}", entry["hs_code"]):
                yield _issue("hs_code", "请填写十位商品编码。", i)
        for field in view["fields"]:
            key = field["key"]
            if (bool(i) == field["item"] and (field["required"] or key in required)
                    and not entry["extra"].get(key, "").strip()):
                yield _issue(key, f"请填写{field['label']}。", i)


def run(db, invoice_id, shipment_id, claims):
    settings = get_settings()
    invoice, _, shipment, row, view = declarations._target(
        db, invoice_id, claims, forms.ShipmentRef(shipment_id=shipment_id), settings, write=False, automatic=True,
    )

    def result(status, message, issues=None):
        return dict(shipment_id=shipment_id, status=status, message=message, issues=issues or [])

    if row or view["manual"] or view["blocking_reason"]:
        return result("blocked", view["blocking_reason"] or "请核对本票现有申报记录。")
    form = view["form"]
    issues = []
    if shipment.source_version != edit_version(invoice):
        form["order_no"] = ""
        issues.append(_issue("items", "建单期间订单已变更，请对照运单核对本票申报资料。"))
    else:
        issues.extend(declaration_defaults.fill(invoice, shipment, form, settings))
    if declarations.other_waybill(db, shipment):
        if "freight" in form["extra"]:
            form["extra"]["freight"] = ""
        issues.append(_issue("items", "订单另有运单，请核对分票商品及运费，避免重复申报。"))
    db.rollback()
    rules = None
    if view["hs_lookup"]:
        rules = _fedex(form, settings, issues)
    issues.extend(_missing(view, form))
    request = forms.Edit(shipment_id=shipment_id, revision=view["revision"], form=form)
    blocker = view["submit_blocker"]
    if not issues and not blocker:
        try:
            selected = declarations.act(db, invoice_id, claims, request, "submit", auto_issues=[],
                                        hs_rules=rules)["selected"]
            return result(selected["status"], selected["message"])
        except HTTPException as exc:
            if exc.status_code != 422:
                raise
            # Validation failed before dispatch. Persist only against the same untouched revision.
            db.rollback()
            issues.append(_issue("items", exc.detail))
    declarations.act(db, invoice_id, claims, request, "save", auto_issues=issues)
    return result("blocked" if blocker else "needs_input", blocker or "申报资料待核对，请补充后提交。", issues)
