"""DHL China DPS export declarations (2026-12-02 kit, C/D v2.5.0 and 9610 v2.3.3)."""
import json
import logging
from pathlib import Path
import re
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import httpx
import pycountry

from app.core.time import beijing_now, to_beijing_time
from app.invoice_shipping.declaration_types import Result

logger = logging.getLogger(__name__)
_TIME = "%Y-%m-%d %H:%M:%S"
_DECLARATION = "/dps-declaration-api/api/declare/"
_PATH = {"C": "submit-standard-declare", "D": "submit-standard-declare", "9610": "submit-cross-border-declare"}
# DHL DPS v2.5.0 common parameter tables. The district dictionary covers five-character export codes.
_CODES = json.loads(Path(__file__).with_name("dhl_dps_codes.json").read_text(encoding="utf-8"))
_OPTIONS = {key: [{"value": code, "label": f"{code} · {name}"} for code, name in values.items()]
            for key, values in _CODES.items()}
_REJECTIONS = {
    101: "报文格式不正确", 102: "数据超出上限", 103: "缺少必要的报文节点",
    104: "缺少必填数据", 105: "字段值不在允许范围内", 106: "未找到对应数据",
    107: "请求参数不能为空", 109: "接口版本不正确", 1001: "请联系管理员核对申报接口权限",
}
_RECONCILE = {108: "数据重复", 110: "运单已进入清关流程", 111: "不能修改原申报类别"}


def _field(key, label, help_text="", default="", *, item=False, required=True, options=()):
    field = dict(key=key, label=label, item=item, required=required, help=help_text, default=default)
    if options is True:
        field["options"] = _OPTIONS[key]
    elif options:
        field["options"] = [{"value": k, "label": v} for k, v in options]
    return field


def fields(kind):
    result = [
        _field("tradeName", "收发货人企业名称", "填写海关登记的中文全称", required=kind != "C"),
        _field("tradeCoScc", "收发货人统一社会信用代码", required=kind != "C"),
        _field("tradeCode", "收发货人海关注册编码", required=kind != "C"),
        _field("ownerName", "生产销售企业名称", "与收发货人相同时，生产销售企业三项均留空", required=False),
        _field("ownerCodeScc", "生产销售企业统一社会信用代码", required=False),
        _field("ownerCode", "生产销售企业海关注册编码", required=False),
    ]
    if kind in ("C", "D"):
        result += [
            _field("tradeMode", "监管方式", "C 类货值须低于人民币 5000 元，外币请先折算核对" if kind == "C" else "",
                   "0110", options=True if kind == "D" else (("0110", "一般贸易"), ("3010", "货样广告品"))),
            _field("transMode", "成交方式", default="3",
                   options=(("1", "CIF"), ("2", "C&F"), ("3", "FOB"), ("4", "C&I"), ("7", "EXW"))),
            _field("cutMode", "征免性质代码", default="101", options=kind == "D"),
            _field("freight", "运费总价", "CIF、C&F 必填，与商品同币种", required=False),
            _field("insuredFee", "保费总价", "CIF、C&I 必填，与商品同币种", required=False),
            _field("goodsBrand", "商品品牌", "无品牌时填无", item=True),
            _field("controlExplainCode", "禁限管制识别码", required=False, item=True),
            _field("declarationCategoryCode", "规范申报类别代码", required=False, item=True),
            _field("decControlModel", "禁限管制申报要素", required=False, item=True),
        ]
        if kind == "D":
            result += [
                _field("tradeAreaCode", "贸易国别", "按实际贸易对方选择，可能与收件国不同。", options=True),
                _field("contrNo", "合同协议号", "一般贸易必填，最多 32 个字符。", required=False),
                _field("districtCode", "境内货源地", item=True, options=True),
                _field("dutyMode", "征免方式", item=True, default="1", options=True),
            ]
    elif kind == "9610":
        result += [
            _field("ebpName", "电商平台名称"),
            _field("ebpUsCode", "平台统一社会信用代码", required=False),
            _field("ebpCode", "平台海关注册编码", "无注册编码时填无"),
            _field("statisticsFlag", "申报业务类型", default="B",
                   options=(("A", "简化申报"), ("B", "汇总申报"))),
            _field("wrapType", "包装种类代码", "纸制或纤维板制盒箱填 22", "22"),
            _field("freight", "运费总价", "须大于零，与商品同币种"),
            _field("insuredFee", "保费总价", "与商品同币种", "0"),
            _field("accountingDate", "到账时间", "CTU 客户填写制单时间，格式为 YYYY-MM-DD HH:mm:ss", required=False),
            _field("itemNo", "企业商品货号", "无货号时填无", "无", item=True),
            _field("barCode", "条形码", "无条形码时填无", "无", item=True),
        ]
    else:
        return []
    return result + [
        _field("gModel", "申报要素" if kind != "9610" else "规格型号",
               "按税则顺序填写，用 | 分隔" if kind != "9610" else "填写商品规格型号", item=True),
        _field("gUnit", "成交单位代码", "007 表示个", "007", item=True),
        _field("firstUnit", "第一法定单位代码", "035 表示千克，按税则核对", "035", item=True),
        _field("firstQty", "第一法定数量", "千克取行净重，同成交单位取成交数量，其他单位请填写",
               item=True, required=False),
        _field("secondUnit", "第二法定单位代码", "仅税则要求时填写", item=True, required=False),
        _field("secondQty", "第二法定数量", item=True, required=False),
    ]


def blocker(kind, settings):
    if kind not in _PATH:
        return "不支持该 DHL 申报类型。"
    if not isinstance(getattr(settings, "SHIPPING_SANDBOX", None), bool) or any(
        not (getattr(settings, key, "") or "").strip() for key in ("DHL_DPS_CONSUMER_CODE", "DHL_DPS_KEY")
    ):
        return "DHL 在线申报配置不完整，请联系管理员。"
    return ""


def can_query(kind):
    return False  # The DPS kit exposes only a synchronous submission acknowledgement.


def _number(value, label, zero=False):
    if not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,5})?", str(value)):
        raise ValueError(f"{label}请填写数字，最多保留五位小数。")
    number = Decimal(str(value))
    if not zero and not number:
        raise ValueError(f"{label}须大于零。")
    return number


def _extra(kind, source, item=False):
    limits = (dict(tradeName=70, ownerName=70, goodsBrand=255, gModel=255, contrNo=32) if kind in ("C", "D") else
              dict(tradeName=100, ownerName=100, tradeCoScc=20, ownerCodeScc=20, ebpName=100,
                   ebpUsCode=20, itemNo=20, barCode=50, gModel=250))
    values = {}
    for field in fields(kind):
        if field["item"] != item:
            continue
        key = field["key"]
        value = (source.get("extra", {}).get(key, field["default"]) or "").strip()
        if not value:
            if field["required"]:
                raise ValueError(f"请填写{field['label']}。")
            continue
        if "options" in field and value not in {entry["value"] for entry in field["options"]}:
            raise ValueError(f"请核对{field['label']}。")
        if len(value) > limits.get(key, 2666):
            raise ValueError(f"{field['label']}最多填写 {limits[key]} 个字符。")
        values[key] = value
    return values


def _entities(x, kind):
    standard = kind in ("C", "D")
    owner = {"ownerName", "ownerCodeScc", "ownerCode"}
    trade = {"tradeName", "tradeCoScc", "tradeCode"}
    if (trade & x.keys() and not trade <= x.keys()) or (trade.isdisjoint(x) and owner.isdisjoint(x)):
        raise ValueError("请填写完整收发货人信息，C 类也可只填生产销售企业名称及信用代码。")
    if kind == "D" and not trade <= x.keys():
        raise ValueError("D 类须填写完整的收发货人信息。")
    if owner.isdisjoint(x):
        x.update(ownerName=x["tradeName"], ownerCodeScc=x["tradeCoScc"], ownerCode=x["tradeCode"])
    if not x.get("ownerName") or not x.get("ownerCodeScc") or (not standard and not x.get("ownerCode")):
        raise ValueError("请补齐生产销售企业信息，若与收发货人相同请将三项全部留空。")
    for key in ("tradeCode", "ownerCode"):
        if key in x and not re.fullmatch("[A-Za-z0-9]{10}" if standard else "[A-Z0-9]{10}", x[key]):
            raise ValueError("企业海关注册编码应为 10 位数字或字母，9610 请使用大写字母。")
    for key in ("tradeCoScc", "ownerCodeScc"):
        if key not in x or not standard or (key == "ownerCodeScc" and x[key] == "NO"):
            continue
        if not re.fullmatch("[A-Za-z0-9]{18}", x[key]):
            raise ValueError("请核对企业的 18 位统一社会信用代码。")
    if standard:
        return {k: x[k] for k in owner | trade if k in x}
    if not re.fullmatch(r"无|[A-Z0-9]{1,18}", x["ebpCode"]):
        raise ValueError("请核对平台海关注册编码。")
    return dict(ebcName=x["tradeName"], ebcCode=x["tradeCode"], ebcUsCode=x["tradeCoScc"],
                ownerName=x["ownerName"], ownerCode=x["ownerCode"], ownerUsCode=x["ownerCodeScc"],
                **{k: x[k] for k in ("ebpName", "ebpCode", "ebpUsCode") if k in x})


def _goods(kind, line, i, currency):
    x = _extra(kind, line, item=True)
    qty = line["quantity"]
    weight = _number(line["weight_kg"], "商品净重")
    price = _number(line["unit_price"], "商品单价")
    total = price * qty
    if not re.fullmatch("[0-9]{10}", line["hs_code"]) or not re.search("[一-鿿]", line["name_cn"]):
        raise ValueError("请填写十位商品编码和中文品名。")
    if not re.fullmatch("[0-9]{3}", x["gUnit"]):
        raise ValueError("成交单位应填写三位代码。")
    second = {}
    for prefix in ("first", "second"):
        unit = x.get(prefix + "Unit")
        number = x.get(prefix + "Qty")
        if not unit and not number:
            continue
        if not re.fullmatch("[0-9]{3}", unit or ""):
            raise ValueError("法定单位应填写三位代码。")
        expected = weight if unit == "035" else qty if unit == x["gUnit"] else None
        amount = _number(number, "法定数量") if number else expected
        if amount is None or (expected is not None and amount != expected) or (unit == x["gUnit"] and amount != qty):
            raise ValueError("请核对法定数量，千克须与净重一致，同成交单位时须与成交数量一致。")
        if prefix == "first":
            first = float(amount)
        elif kind in ("C", "D"):
            second = dict(secondUnit=unit, secondQty=float(amount))
        else:
            second = dict(unit2=unit, qty2=float(amount))
    if kind == "9610":
        if len(line["name_cn"]) > 250:
            raise ValueError("9610 中文品名最多填写 250 个字符。")
        return dict(gnum=i, itemNo=x["itemNo"], gname=line["name_cn"], gcode=line["hs_code"],
                    gmodel=x["gModel"], barCode=x["barCode"], qty1=first, unit1=x["firstUnit"],
                    qty=qty, unit=x["gUnit"], price=float(price), totalPrice=float(total), currency=currency, **second)
    if len(line["name_cn"]) > 255 or len(line["description"]) > 100:
        raise ValueError("C 类中文品名最多 255 个字符，英文品名最多 100 个字符。")
    country = pycountry.countries.get(alpha_2=line["origin"])
    if not country:
        raise ValueError("请核对商品原产地。")
    control = {k: x[k] for k in ("controlExplainCode", "declarationCategoryCode", "decControlModel") if k in x}
    if control and len(control) != 3:
        raise ValueError("请补齐禁限管制识别码、规范申报类别代码和禁限管制申报要素。")
    if control and (len(x["controlExplainCode"]) != 4 or len(x["declarationCategoryCode"]) != 4):
        raise ValueError("禁限管制识别码和规范申报类别代码均须填写四位。")
    if kind == "D":
        control["districtCode"] = x["districtCode"]
    return dict(gNo=i, declGoodsEname=line["description"], gName=line["name_cn"], codeTs=line["hs_code"],
                gModel=x["gModel"], gQty=qty, gUnit=x["gUnit"], declPrice=float(price), declTotal=float(total),
                tradeCurr=currency, firstQty=first, firstUnit=x["firstUnit"], goodsBrand=x["goodsBrand"],
                dutyMode=x.get("dutyMode", "1"), originCountry=country.alpha_3, **second, **control)


def _request(payload, request_id):
    kind = payload["kind"]
    form = payload["form"]
    tracking = payload["tracking_no"]
    if not re.fullmatch("[0-9]{10}", tracking):
        raise ValueError("请核对 DHL 十位运单号。")
    now = beijing_now().strftime(_TIME)
    x = _extra(kind, form)
    entities = _entities(x, kind)
    if kind in ("C", "D") and not 1 <= len(form["items"]) <= 50:
        raise ValueError("DHL C/D 类申报须填写 1 至 50 行商品。")
    currency = form["currency"]
    goods = [_goods(kind, item, i, currency) for i, item in enumerate(form["items"], 1)]
    if kind == "9610":
        if not form["order_no"] or len(form["order_no"]) > 60:
            raise ValueError("请填写不超过 60 个字符的电商订单编号。")
        if len(x["wrapType"]) != 2:
            raise ValueError("请填写两位包装种类代码。")
        gross = _number(form["weight_kg"], "毛重")
        net = sum(Decimal(str(item["weight_kg"])) for item in form["items"])
        if gross < net:
            raise ValueError("商品净重合计不能超过包裹毛重。")
        info = dict(orderNo=form["order_no"], statisticsFlag=x["statisticsFlag"], tradeMode="9610",
                    grossWeight=float(gross), wrapType=x["wrapType"], netWeight=float(net),
                    freight=float(_number(x["freight"], "运费")), fcurrency=currency,
                    insuredFee=float(_number(x["insuredFee"], "保费", zero=True)), icurrency=currency)
        if x.get("accountingDate"):
            try:
                info["accountingDate"] = datetime.strptime(x["accountingDate"], _TIME).strftime(_TIME)
            except ValueError:
                raise ValueError("请用 YYYY-MM-DD HH:mm:ss 格式填写到账时间。") from None
        return dict(baseInfo=dict(ieFlag="E", logisticsNo=tracking, requestTime=now, **entities),
                    declareInfo=info, goodsInfoList=goods)
    if len(x["cutMode"]) != 3:
        raise ValueError("请填写三位征免性质代码。")
    head = dict(iEFlag="E", tradeMode=x["tradeMode"], transMode=x["transMode"],
                cutMode=x["cutMode"], declareType=kind, **entities)
    if kind == "D":
        if x["tradeMode"] == "0110" and not x.get("contrNo"):
            raise ValueError("D 类一般贸易须填写合同协议号。")
        gross = _number(form["weight_kg"], "毛重")
        net = sum(Decimal(str(item["weight_kg"])) for item in form["items"])
        if net > gross:
            raise ValueError("商品净重合计不能超过包裹毛重。")
        head.update(grossWet=float(gross), netWt=float(net), tradeAreaCode=x["tradeAreaCode"])
        if x.get("contrNo"):
            head["contrNo"] = x["contrNo"]
    total = sum(Decimal(str(item["unit_price"])) * item["quantity"] for item in form["items"])
    if kind == "C" and currency == "CNY" and total >= 5000:
        raise ValueError("DHL C 类货值须低于人民币 5000 元。")
    charges = Decimal(0)
    for key, label, modes, prefix in (("freight", "运费", "12", "fee"), ("insuredFee", "保费", "14", "insur")):
        if x["transMode"] in modes:
            amount = _number(x.get(key), label)
            charges += amount
            head.update({prefix + "Mark": "3", prefix + "Rate": float(amount), prefix + "Curr": currency})
        elif key in x:
            raise ValueError(f"当前成交方式无需{label}，请核对后清空该项。")
    if charges >= total:
        raise ValueError("申报货值合计须大于所含运保费。")
    message = dict(msgId=request_id, msgGenDtm=now, awbGenDtm=to_beijing_time(payload["created_at"]).strftime(_TIME),
                   action="A", awbNo=tracking, declareType=kind)
    return dict(decMessage=dict(decHead=head, decLists=dict(decList=goods), msgHead=message))


def validate(payload, settings):
    if payload["kind"] not in _PATH:
        return "不支持该 DHL 申报类型。"
    try:
        _request(payload, str(uuid4()))
    except ValueError as exc:
        return str(exc)
    return ""


def _response(response):
    if not response.is_success:
        return {}
    data = response.json()
    return data if isinstance(data, dict) and type(data.get("status")) is int else {}


def _acknowledgement(data, request_id):
    status = data.get("status")
    context = {"request_id": request_id}
    if status == 0 and data.get("result") == "OK":
        return Result("pending", f"DHL 已受理，请核对官网最终结果。请求号 {request_id}", context=context)
    if status in _REJECTIONS:
        return Result("rejected", f"DHL 未受理（{status}），{_REJECTIONS[status]}。", context=context)
    reason = _RECONCILE.get(status, "未收到明确的申报结果")
    return Result("uncertain", f"DHL {reason}，请凭运单号联系 DHL 核实，勿重复提交。", context=context)


def submit(payload, settings):
    error = blocker(payload["kind"], settings)
    if error:
        return Result("rejected", error)
    request_id = str(uuid4())
    try:
        body = _request(payload, request_id)
    except ValueError as exc:
        return Result("rejected", str(exc))
    host = "https://webhub.cndhl.com/dps" if settings.SHIPPING_SANDBOX else "https://dps-api.cndhl.com"
    sent = False
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            auth = _response(client.post(
                host + "/dps-auth-server/api/gateway-token/generate",
                headers={"x-request-id": str(uuid4())},
                json={"consumerCode": settings.DHL_DPS_CONSUMER_CODE, "key": settings.DHL_DPS_KEY},
            ))
            result = auth.get("result")
            token = result.get("token") if isinstance(result, dict) else None
            if auth.get("status") != 0 or not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
                return Result("rejected", "DHL 身份验证失败，申报未发送，请联系管理员。")
            sent = True
            response = client.post(host + _DECLARATION + _PATH[payload["kind"]], json=body,
                                   headers={"Authorization": token, "x-request-id": request_id})
            return _acknowledgement(_response(response), request_id)
    except (httpx.HTTPError, ValueError):
        notice = "DHL 申报未获得有效回执。" if sent else "DHL 身份验证未完成，申报未发送。"
        logger.warning(notice)
        print(notice, flush=True)
        return _acknowledgement({}, request_id) if sent else Result("rejected", notice)
