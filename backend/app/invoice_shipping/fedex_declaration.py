"""FedEx China online declaration C API v5.4.1.9. No retry on a write."""
import hashlib
import json
import re
import ssl
import threading
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation

import httpx

from app.core.time import to_beijing_time
from app.invoice_shipping.declaration_types import Result

_CHECK = "checkMawbFedexC"
_SEND = "sendMawbFedex"
_RECEIPT = "selectChmListFedex"
_EDI = "selectDecListFedex"
_CHINESE = r"[\u3400-\u9fff]"
_UNIT_HELP = "海关三位单位代码，例如件 011、个 007、千克 035。"
_MID = {
    "midCode": ("制造商识别码", 20),
    "midName": ("制造商英文名称", 100),
    "midStreetAddress": ("制造商英文地址", 255),
    "midCity": ("制造商城市", 64),
    "midRegion": ("制造商省州", 50),
    "midPostalCode": ("制造商邮编", 32),
    "midCountry": ("制造商国家或地区", 50),
}


def fields(kind):
    if kind != "C":
        return []
    entries = [
        ("model", "规格型号", True, "按海关顺序填写品牌类型|出口享惠情况|其他要素值，保留空项。"),
        ("knockdownUnit", "成交单位", True, _UNIT_HELP),
        ("unitLegalFirst", "第一法定单位", True, _UNIT_HELP),
        ("qtyLegalFirst", "第一法定数量", True, "与成交单位相同时，数量须一致。"),
        ("unitLegalSecond", "第二法定单位", False, _UNIT_HELP),
        ("qtyLegalSecond", "第二法定数量", False, "有第二法定单位时填写。"),
        ("htsCode", "美国进口商品编码", False, "寄往美国必填十位 HTS 编码。"),
        *((key, label, False, "美国部分商品需填写，已备案可仅填制造商识别码。")
          for key, (label, _) in _MID.items()),
    ]
    return [dict(key=k, label=label, item=True, required=req, help=hint)
            for k, label, req, hint in entries]


def declaration_account(settings):
    if settings.SHIPPING_SANDBOX:
        override = getattr(settings, "FEDEX_DECLARATION_SANDBOX_ACCOUNT", "").strip()
        if override:
            return override
    return settings.SHIPPING_FEDEX_ACCOUNT.strip()


def blocker(kind, settings):
    if kind != "C":
        return "FedEx 在线申报仅支持 C 类。"
    if not isinstance(getattr(settings, "SHIPPING_SANDBOX", None), bool) or any(
        not (getattr(settings, "FEDEX_DECLARATION_" + key, "") or "").strip()
        for key in ("APP_ID", "APP_KEY", "APP_SECRET", "SENDER", "SHIPPER_SCC")
    ):
        return "请联系管理员配置 FedEx 在线申报账号和发件单位。"
    sender = settings.FEDEX_DECLARATION_SENDER
    customs = settings.FEDEX_DECLARATION_SHIPPER_CUSTOMS_CODE
    if (not re.search(_CHINESE, sender) or len(sender.encode()) > 100
            or not re.fullmatch("[0-9A-Z]{18}", settings.FEDEX_DECLARATION_SHIPPER_SCC)
            or (customs and len(customs) != 10)
            or not re.fullmatch("[0-9]{9}", settings.SHIPPING_FEDEX_ACCOUNT)
            or not re.fullmatch("[0-9]{9}", declaration_account(settings))):
        return "请联系管理员核对 FedEx 服务账号、中文发件单位、社会信用代码和海关编码。"
    return ""


def can_query(kind):
    return kind == "C"


def _number(value, places=5):
    number = Decimal(str(value))
    if not number.is_finite() or not 0 < number < 10**10 or number != round(number, places):
        raise ValueError
    return number


def _item_error(item, us):
    extra = item["extra"]
    name = item["name_cn"]
    model = extra.get("model", "")
    if not re.fullmatch("[0-9]{10}", item["hs_code"]):
        return "出口商品编号须为十位数字。"
    if not re.search(_CHINESE, name) or "|" in name or len(name) < 2:
        return "请填写含中文且不含竖线的商品名，纯中文至少两个字。"
    if not re.fullmatch(r"[ -~]{1,255}", item["description"]):
        return "请填写英文品名，最多 255 个英文字符。"
    if not re.match(r"^[0124]\|[012](?:\||$)", model):
        return "规格型号须以品牌类型（0、1、2、4）和出口享惠情况（0、1、2）开头，用竖线分隔。"
    try:
        if len(name.encode("gbk")) > 240 or len(name.encode()) > 360:
            return "中文商品名超过 240 个 GBK 字节或 360 个 UTF-8 字节。"
        if len(model.encode("gbk")) > 255 or len(model.encode()) > 380:
            return "规格型号超过 255 个 GBK 字节或 380 个 UTF-8 字节。"
    except UnicodeEncodeError:
        return "品名或规格型号中有海关系统无法识别的字符。"
    unit = extra.get("knockdownUnit", "")
    if not re.fullmatch("[0-9]{3}", unit):
        return "成交单位须为三位数字。"
    for suffix, label in (("First", "第一"), ("Second", "第二")):
        code, qty = extra.get("unitLegal" + suffix), extra.get("qtyLegal" + suffix)
        if suffix == "Second" and not (code or qty):
            continue
        if not re.fullmatch("[0-9]{3}", code or "") or not qty:
            return f"请同时填写{label}法定单位三位代码和数量。"
        try:
            legal = _number(qty)
        except (ValueError, InvalidOperation):
            return f"{label}法定数量须大于零，整数最多十位，小数最多五位。"
        if code == unit and legal != item["quantity"]:
            return f"{label}法定单位与成交单位相同，数量须一致。"
    hts = extra.get("htsCode", "")
    if (us or hts) and not re.fullmatch("[0-9]{10}", hts):
        return "美国进口商品编码须为十位数字。"
    for key, (label, limit) in _MID.items():
        value = extra.get(key, "")
        if value and (not value.isascii() or not value.isprintable() or len(value) > limit):
            return f"{label}限 {limit} 个英文字符。"
        if value and not extra.get("midCode"):
            return "填写制造商资料时请同时填写制造商识别码。"
    try:
        _number(Decimal(item["unit_price"]) * item["quantity"], 2)
    except (ValueError, InvalidOperation):
        return "行金额须大于零，整数最多十位，小数最多两位。"
    return ""


def validate(payload, settings):
    reason = blocker(payload["kind"], settings)
    if reason:
        return reason
    if not re.fullmatch("[0-9]{12}", payload["tracking_no"]):
        return "FedEx 运单号须为十二位数字。"
    form = payload["form"]
    if not 1 <= len(form["items"]) <= 20:
        return "FedEx C 类申报须填写 1 至 20 行商品。"
    total = Decimal(0)
    for i, item in enumerate(form["items"], 1):
        error = _item_error(item, payload["shipment"]["recipient"]["country"] == "US")
        if error:
            return f"第 {i} 行商品，{error}"
        total += Decimal(item["unit_price"]) * item["quantity"]
    source = payload["shipment"].get("items")
    if source:
        original = sum(Decimal(str(i["unit_price"])) * i["quantity"] for i in source)
        if original != total:
            return f"FedEx 制单货值为 {original} {form['currency']}，本次申报为 {total}，请核对数量和单价。"
    if form["currency"] == "CNY" and total > 5000:
        return "单票申报金额超过 5000 元人民币，不能申报 C 类。"
    return ""


def _line(item, currency):
    extra = item["extra"]
    row = {
        "skuCode": item["hs_code"], "skuName": item["name_cn"], "model": extra["model"],
        "knockdownNumber": item["quantity"], "knockdownUnit": extra["knockdownUnit"],
        "qtyLegalFirst": float(extra["qtyLegalFirst"]), "unitLegalFirst": extra["unitLegalFirst"],
        "declaredAmount": float(Decimal(item["unit_price"]) * item["quantity"]),
        "currency": currency, "declaredWeight": float(item["weight_kg"]),
        "skuNameEn": item["description"], "countryOfManufacture": item["origin"],
        **{k: extra[k] for k in (*_MID, "htsCode") if extra.get(k)},
    }
    if extra.get("unitLegalSecond"):
        row.update(unitLegalSecond=extra["unitLegalSecond"], qtyLegalSecond=float(extra["qtyLegalSecond"]))
    return row


def _body(payload, settings):
    form = payload["form"]
    return {
        "consignmentCode": payload["tracking_no"], "consType": "C",
        "sender": settings.FEDEX_DECLARATION_SENDER,
        "shipperSCC": settings.FEDEX_DECLARATION_SHIPPER_SCC,
        "shipperCustomsCode": settings.FEDEX_DECLARATION_SHIPPER_CUSTOMS_CODE,
        "EANNo": declaration_account(settings),
        "consignmentList": [_line(item, form["currency"]) for item in form["items"]],
    }


_query_lock = threading.Lock()
_last_query = {}


def _pace_query(app_id, path):
    # UAT returns 10122 when a fuzzy search is immediately followed by an exact lookup.
    # Reserve one slot per application across both HS operations, separate from receipt queries.
    with _query_lock:
        key = app_id, path
        now = time.monotonic()
        interval = 2.5 if path == "hscode" else 2.1
        delay = max(0, interval - (now - _last_query[key])) if key in _last_query else 0
        _last_query[key] = now + delay
    if delay:
        time.sleep(delay)


def _post(settings, path, body):
    if path in {"hscodeRequest", "fuzzyQuery"}:
        host = "declarationuat" if settings.SHIPPING_SANDBOX else "declaration"
        group = "hscode"
    elif path in {_CHECK, _SEND, _RECEIPT, _EDI}:
        host = "apideclarationuat" if settings.SHIPPING_SANDBOX else "apideclaration"
        group = "fedex"
    else:
        raise ValueError("无效的 FedEx 接口")
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    app_id, key = settings.FEDEX_DECLARATION_APP_ID, settings.FEDEX_DECLARATION_APP_KEY
    with httpx.Client(verify=ctx, timeout=15, trust_env=False) as client:
        if group == "hscode":
            _pace_query(app_id, group)
        elif path in {_RECEIPT, _EDI}:
            _pace_query(app_id, path)
        stamp = str(time.time_ns() // 1_000_000)
        token = hashlib.sha256(
            (app_id + key + settings.FEDEX_DECLARATION_APP_SECRET + stamp).encode()
        ).hexdigest()
        response = client.post(
            f"https://{host}.fedex.com.cn/API/{group}/{path}", json=body,
            headers={"AppId": app_id, "AppKey": key, "TimeStamp": stamp, "token": token,
                     "returnMessageLanguage": "1", "Accept": "application/json"},
        )
        response.raise_for_status()
        data = response.json()
    if not isinstance(data, dict):
        raise ValueError
    # The API examples use both integer and string codes.
    if data.get("success") is True and str(data.get("code")) == "0":
        return data
    code = str(data.get("code"))
    if data.get("success") is not False or not re.fullmatch(r"[13]\d{4}", code):
        raise ValueError
    msg = data.get("msg")
    # iClear C v5.4.1.9: 30001 also covers duplicates, pickup and internal
    # failures. Only header errors and sender/item validation prove rejection.
    rejected = code in {
        "10001", "10002", "10011", "10013", "10014", "10016", "10017", "10018",
        "30002", "30003",
    }
    ambiguous = any(
        re.search(r"已.*提交|已.*申报|已.*取件|重复|内部.*异常|更新失败|新建失败|"
                  r"already|duplicate|picked up|internal|exception|timed? out", text, re.I)
        for text in (msg, data.get("msgEn")) if isinstance(text, str)
    )
    if not isinstance(msg, str) or code.startswith("1"):
        msg = "请核对申报配置和请求间隔。"
    credentials = (app_id, key, settings.FEDEX_DECLARATION_APP_SECRET, token,
                   settings.SHIPPING_FEDEX_ACCOUNT, declaration_account(settings))
    for credential in sorted(credentials, key=len, reverse=True):
        msg = msg.replace(credential, "***")
    if re.search("token|AppId|AppKey|secret", msg, re.I):
        msg = "请核对申报配置。"
    return {"success": False, "msg": f"FedEx 提示（{code}）{msg[:300]}",
            "ambiguous": ambiguous, "rejected": rejected}


def submit(payload, settings):
    error = validate(payload, settings)
    if error:
        return Result("rejected", error)
    body = _body(payload, settings)
    notice = ""
    for path in (_CHECK, _SEND):
        if path == _SEND:
            # UAT 10011: validation and submission share the same waybill cooldown.
            # The claim is committed and no invoice or declaration lock is held here.
            time.sleep(11)
        try:
            data = _post(settings, path, body)
        except (ValueError, httpx.HTTPError, OSError):
            if path == _CHECK:
                return Result("rejected", "FedEx 校验服务未正常响应，尚未发送申报。")
            return Result("uncertain", "未能确认 FedEx 是否已受理，请查询回执，勿重复申报。")
        if not data["success"]:
            message = data["msg"]
            if data["ambiguous"] or (path == _SEND and not data["rejected"]):
                return Result("uncertain", message)
            return Result("rejected", message)
        if re.search("MID|制造商", str(data.get("msg", "")), re.I):
            notice = "FedEx 返回制造商资料提示，请核对实际采用的备案信息。"
    return Result("pending", "FedEx 已受理，等待海关回执。" + notice)


_RELEASED = {
    "11", "12", "13", "14", "15", "16", "17", "18", "30", "31", "42", "P", "K", "W", "I", "X",
    "REL", "IREL", "Released", "放行", "海关放行", "海关查验后放行", "放行回执", "查验后补税放行",
    "查验后补证放行", "查验后补税补证放行", "查验后处罚后放行", "查验后改单放行", "查验后担保放行",
    "查验后正常货物放行", "整改合格放行", "检疫处理合格放行", "处罚后检疫处理合格放行",
}
_INSPECTION = {"05", "C", "INS", "查验", "海关查验", "查验通知回执"}
_PAPER = {"04", "PPWK", "请提交纸面单据"}


def _record(settings, path, tracking, since=None):
    data = _post(settings, path, {"consignmentCode": tracking})
    if not data["success"]:
        raise ValueError
    rows = data.get("consignmentList")
    if isinstance(rows, str) and rows:
        rows = json.loads(rows)
    if rows is None or rows == "" or rows == []:
        return None
    if not isinstance(rows, list):
        raise ValueError
    field = "consignmentType" if path == _RECEIPT else "consType"
    for row in rows:
        if not isinstance(row, dict) or row.get("consignmentCode") != tracking or row.get(field) != "C":
            raise ValueError
    if path == _EDI:
        if len(rows) != 1:
            raise ValueError
        return rows[0]
    # The official example contains multiple events for one number, with two timestamp formats.
    dated = []
    for row in rows:
        raw = row.get("customsReceiptTime")
        if not isinstance(raw, str) or not re.match(r"^\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d", raw):
            raise ValueError
        at = to_beijing_time(datetime.fromisoformat(raw))
        if at >= to_beijing_time(since).replace(microsecond=0):
            dated.append((at, row))
    if not dated:
        raise ValueError
    latest = max(at for at, _ in dated)
    current = [row for at, row in dated if at == latest]
    if len({str(row.get("customsReceiptStatus")) for row in current}) != 1:
        raise ValueError
    return current[0]


def query(payload, settings):
    error = blocker(payload["kind"], settings)
    tracking = payload["tracking_no"]
    if error or not re.fullmatch("[0-9]{12}", tracking):
        return Result("uncertain", error or "FedEx 运单号须为十二位数字。")
    try:
        record = _record(settings, _RECEIPT, tracking, payload.get("submitted_at") or payload["created_at"])
        status = str((record or {}).get("customsReceiptStatus") or "").strip()
        if not status:
            edi = _record(settings, _EDI, tracking)
            if edi and edi.get("consignmentList"):
                return Result("pending", "FedEx 已发送申报数据，等待海关回执。")
            return Result("pending", "暂未查到申报数据和回执，请稍后查询，勿重复申报。")
    except (ValueError, httpx.HTTPError, OSError):
        return Result("uncertain", "FedEx 回执查询未成功，请稍后查询，勿重复申报。")
    if status in _RELEASED:
        return Result("completed", "海关已放行。", status)
    if status in _PAPER:
        return Result("pending", "海关要求提交纸面单据，请联系 FedEx。", status)
    if status in _INSPECTION:
        return Result("pending", "海关查验中。", status)
    if status in {"转普货报关", "海关要求正式申报"}:
        return Result("uncertain", "请联系 FedEx 办理正式报关。", status)
    return Result("uncertain", "海关回执状态未识别，请联系 FedEx 核实。")
