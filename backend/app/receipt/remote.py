"""OKKI receipt protocol, read-back and complete pagination. No mirror writes."""
from decimal import Decimal, InvalidOperation
import json
from datetime import datetime, timedelta
import httpx
from app.invoice.okki_client import FeeReadSession

from app.invoice import okki_client
from app.core.time import beijing_now


def read(db, path, params=None, **transport):
    for force in (False, True):
        token = okki_client.ensure_access_token(db, force=force)
        if isinstance(db, FeeReadSession) and db.in_transaction():
            db.commit()  # Release the index snapshot and token cache before every GET.
        for attempt in range(2):
            try:
                data = okki_client._get_json(path, token, context="回款查询", params=params, **transport)
                break
            except okki_client.OkkiApiError as exc:
                if attempt or not isinstance(exc.__cause__, (httpx.TimeoutException, httpx.NetworkError)):
                    raise
        if data is not None:
            return data
    raise okki_client.OkkiApiError("回款接口鉴权失败，请检查小满应用权限")


def receipt_types(db):
    data = read(db, "/v1/invoices/receipt/types")
    values = data.get("data") if isinstance(data, dict) else data
    if not isinstance(values, list) or not values or any(not isinstance(x, str) for x in values):
        raise ValueError("小满回款方式不可用，暂不能同步")
    return values


def receipt_info(db, receipt_id):
    data = read(db, "/v1/invoices/receipt/info", {"cash_collection_id": str(receipt_id)})
    if not isinstance(data, dict):
        raise ValueError("小满回款详情格式不完整，需人工核对")
    if str(data.get("cash_collection_id")) != str(receipt_id):
        raise ValueError("小满回款详情缺少匹配 ID，需人工核对")
    return data


def order_receipts(db, order_id):
    from app.receipt.receipt_index import verified_rows
    return [row for row in verified_rows(db) if str(row["order_id"]) == str(order_id)]


def _window_order_receipts(
    db, order_id, *, include_watermark=False, heartbeat=None,
    page_size: int = 100, client: httpx.Client | None = None,
):
    """Walk descending update-time windows, replacing each tied boundary in full."""
    transport = {"client": client} if client is not None else {}
    upper = beijing_now().replace(microsecond=0)
    lower = "1970-01-01 00:00:00"
    def fetch(start=None, end=None):
        if heartbeat:
            heartbeat()
        params = {"start_index": 1, "count": page_size, "removed": "0"}
        if start is not None:
            params.update(start_time=start, end_time=end)
        data = read(db, "/v1/invoices/receipt/list", params, **transport)
        rows, total = data.get("list"), data.get("totalItem")
        if not isinstance(rows, list) or not str(total).isdigit():
            raise ValueError("回款时间窗口不完整")
        if len(rows) != min(page_size, int(total)):
            raise ValueError("回款时间窗口条数不完整")
        return rows, int(total)
    end = upper.strftime("%Y-%m-%d %H:%M:%S")
    _, expected = fetch(lower, end)
    remaining, seen, found = expected, set(), []
    def validate(rows, start, finish):
        for row in rows:
            if not isinstance(row, dict) or "order_id" not in row or not row.get("cash_collection_id"):
                raise ValueError("回款时间窗口缺少ID或订单")
            stamp = row.get("update_time")
            if not isinstance(stamp, str) or len(stamp) != 19:
                raise ValueError("回款更新时间无效")
            datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
            if not start <= stamp <= finish:
                raise ValueError("回款超出查询时间窗口")
    for _ in range(500):
        rows, total = fetch(lower, end)
        if total != remaining:
            raise ValueError("回款时间窗口数量发生变化")
        validate(rows, lower, end)
        if total > page_size:
            stamps = [row["update_time"] for row in rows]
            if stamps != sorted(stamps, reverse=True):
                raise ValueError("回款时间排序不稳定")
            boundary = min(stamps)
            tied, tied_total = fetch(boundary, boundary)
            validate(tied, boundary, boundary)
            if tied_total > page_size or not tied_total:
                raise ValueError("同秒回款过多，无法完整核验")
            rows = [row for row in rows if row["update_time"] > boundary] + tied
            end = (datetime.strptime(boundary, "%Y-%m-%d %H:%M:%S") - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
        for row in rows:
            identity = str(row["cash_collection_id"])
            if identity in seen:
                raise ValueError("回款时间窗口ID重复")
            seen.add(identity)
            if order_id is None or str(row["order_id"]) == str(order_id):
                found.append(row)
        remaining -= len(rows)
        if remaining == 0:
            # New receipts outside the frozen baseline are expected during a long scan.
            # A shrinking/changing historical window is still an incomplete baseline.
            if len(seen) != expected or fetch(lower, upper.strftime("%Y-%m-%d %H:%M:%S"))[1] != expected:
                raise ValueError("回款历史窗口发生变化，请刷新后重试")
            delta_start = (upper - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
            delta_end = beijing_now().replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
            if delta_end < upper.strftime("%Y-%m-%d %H:%M:%S"):
                raise ValueError("回款核验时钟异常")
            def delta():
                pending, changes, calls = [(delta_start, delta_end)], [], 0
                while pending:
                    if calls >= 128:
                        raise ValueError("回款增量窗口过多，请稍后重试")
                    start, finish = pending.pop()
                    rows, total = fetch(start, finish)
                    calls += 1
                    validate(rows, start, finish)
                    if total > page_size:
                        if start == finish:
                            raise ValueError("同秒回款过多，无法完整核验")
                        a, b = (datetime.strptime(s, "%Y-%m-%d %H:%M:%S") for s in (start, finish))
                        middle = a + timedelta(seconds=int((b - a).total_seconds()) // 2)
                        pending.extend([(start, middle.strftime("%Y-%m-%d %H:%M:%S")),
                            ((middle + timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S"), finish)])
                    else:
                        if len({str(row["cash_collection_id"]) for row in rows}) != total:
                            raise ValueError("回款增量窗口ID重复")
                        changes.extend(rows)
                if len({str(row["cash_collection_id"]) for row in changes}) != len(changes):
                    raise ValueError("回款增量跨窗重复，请刷新后重试")
                return changes
            changes, confirmed = delta(), delta()
            canonical = lambda rows: json.dumps(sorted(rows, key=lambda r: str(r["cash_collection_id"])), sort_keys=True)
            if canonical(changes) != canonical(confirmed):
                raise ValueError("回款增量发生变化，请刷新后重试")
            # Replace by ID, including receipts moved out of/into this order.
            matching = {str(row["cash_collection_id"]): row for row in found}
            for row in confirmed:
                identity = str(row["cash_collection_id"])
                seen.add(identity)
                matching.pop(identity, None)
                if order_id is None or str(row["order_id"]) == str(order_id):
                    matching[identity] = row
            latest, current_total = fetch()
            # A same-count edit after delta_end is not covered by either delta read.
            # The latest page must still be inside the verified watermark.
            validate(latest, lower, delta_end)
            # An edit in the watermark second can keep both the timestamp and count.
            recent = {str(row["cash_collection_id"]): row for row in confirmed}
            if current_total != len(seen) or any(
                recent.get(str(row["cash_collection_id"])) != row
                for row in latest if row["update_time"] >= delta_start
            ):
                raise ValueError("回款扫描期间发生变化，请刷新后重试")
            result = list(matching.values())
            return (result, delta_end) if include_watermark else result
        if remaining < 0 or not rows:
            break
    raise ValueError("回款时间窗口未完整读取")


def money(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal(".01")):
            raise ValueError("小满原币金额或精度异常，余额待核验")
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("小满原币金额无效，余额待核验") from exc
    return amount


class OrderReadbackMismatch(ValueError):
    """Received order evidence needs review before continuing."""

    category = "readback_needs_review"


class OrderAmountMismatch(OrderReadbackMismatch):
    category = "amount_mismatch"


class OrderExchangeRateMismatch(OrderReadbackMismatch):
    """The original or returned rates cannot be verified."""


ORDER_EXCHANGE_RATE_LABELS = {
    "exchange_rate": "兑人民币汇率",
    "exchange_rate_usd": "兑美元汇率",
}


def order_exchange_rates(detail, *, stage):
    rates = {}
    for field, label in ORDER_EXCHANGE_RATE_LABELS.items():
        value = detail.get(field)
        if value is None:
            # The order edit API (api-3478252) defines the USD-to-USD rate
            # as 100 in OKKI's scaled units.
            if field == "exchange_rate_usd" and detail.get("currency") == "USD":
                rates[field] = 100
                continue
            raise OrderExchangeRateMismatch(f"小满{stage}缺少{label}，请人工核对原单")
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as error:
            raise OrderExchangeRateMismatch(f"小满{stage}{label}格式异常，请人工核对原单") from error
        if not number.is_finite() or number <= 0:
            raise OrderExchangeRateMismatch(f"小满{stage}{label}必须为有效正数，请人工核对原单")
        rates[field] = str(number) if isinstance(value, str) else value
    return rates


def verify_order_exchange_rates(detail, sent_payload, *, stage="回读"):
    # Creates and historical attempts did not send rates and have no baseline.
    if not any(field in sent_payload for field in ORDER_EXCHANGE_RATE_LABELS):
        return
    expected = order_exchange_rates(sent_payload, stage="原发送记录")
    actual = order_exchange_rates(detail, stage=stage)
    differences = []
    corrections = []
    for field, label in ORDER_EXCHANGE_RATE_LABELS.items():
        current_rate = Decimal(str(actual[field]))
        sent_rate = Decimal(str(expected[field]))
        if current_rate == sent_rate:
            continue
        # The API multiplies rates by 100. Show the values users work with.
        current_display, sent_display = f"{current_rate / 100:f}", f"{sent_rate / 100:f}"
        if stage == "回读":
            differences.append(f"小满原单{label}已变为 {current_display}，方舟推送的是 {sent_display}")
            corrections.append(f"将{label}改回 {sent_display}")
        else:
            differences.append(f"小满{stage}{label}为 {current_display}，首次推送时是 {sent_display}")
    if differences:
        action = (f"请在小满{'、'.join(corrections)} 后，再回方舟确认（核实原订单更新结果）"
                  if corrections else "请人工核对小满原单")
        raise OrderExchangeRateMismatch("。".join([*differences, action]))


def verify_order_reference(detail, order_id):
    if not isinstance(detail, dict) or str(detail.get("order_id")) != str(order_id):
        raise OrderReadbackMismatch("小满订单详情缺失或单号不一致，请人工核对小满原单")


def verify_order_identity(detail, order_id, company_id, currency):
    verify_order_reference(detail, order_id)
    if str(detail.get("company_id")) != str(company_id):
        raise OrderReadbackMismatch("小满订单客户与方舟不一致，请人工核对小满原单")
    if detail.get("currency") != currency:
        raise OrderReadbackMismatch("小满订单币种与方舟不一致，请人工核对小满原单")


def _order_decimal(value, label):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite():
            raise ValueError
    except (InvalidOperation, ValueError, TypeError) as error:
        raise OrderAmountMismatch(f"小满{label}缺失或金额格式异常，请人工核对原单") from error
    return amount


def original_addition(detail):
    if "addition_cost_amount" in detail:
        return _order_decimal(detail["addition_cost_amount"], "附加费")
    # A missing total proves zero only when the rest of the detail confirms it.
    if detail.get("cost_list") == [] and (
        _order_amount(detail.get("amount"), "订单金额")
        == _order_amount(detail.get("product_total_amount"), "商品小计")
    ):
        return Decimal(0)
    raise OrderAmountMismatch("小满原单未返回附加费，费用明细或订单金额无法确认，请人工核对原单")


def _order_amount(value, label, *, signed=False):
    amount = _order_decimal(value, label)
    if not signed and amount < 0:
        raise OrderAmountMismatch(f"小满{label}缺失或金额格式异常，请人工核对原单")
    try:
        exact = amount == amount.quantize(Decimal(".01"))
    except InvalidOperation:
        exact = False
    if not exact:
        raise OrderAmountMismatch(f"小满{label}精度异常，请人工核对原单")
    return amount


def verify_order_amounts(detail, total, *, addition=None):
    actual_total = _order_amount(detail.get("amount"), "订单金额")
    differences = []
    if actual_total != total:
        differences.append(f"小满订单金额 {actual_total:,.2f} 与方舟 {total:,.2f} 不一致")
    if addition is not None:
        actual_addition = _order_amount(original_addition(detail), "附加费", signed=True)
        if actual_addition != addition:
            differences.append(f"小满附加费为 {actual_addition:,.2f}，方舟预期 {addition:,.2f}，请核对小满附加费")
    if differences:
        raise OrderAmountMismatch("。".join(differences))


def invoice_binding(invoice):
    return [invoice.xiaoman_order_id, invoice.customer_id, invoice.currency,
            str(invoice.total_amount), str(invoice.surcharge_amount or 0)]


def order_snapshot(db, invoice, *, detail=None, receipt_rows=None):
    if not invoice.xiaoman_order_id:
        return {"rows": [], "exchange_rate": None}
    data = detail if detail is not None else read(db, "/v1/invoices/order/info", {"order_id": invoice.xiaoman_order_id})
    verify_order_identity(data, invoice.xiaoman_order_id, invoice.customer_id, invoice.currency)
    verify_order_amounts(data, invoice.total_amount - money(invoice.surcharge_amount or 0))
    rows = order_receipts(db, invoice.xiaoman_order_id) if receipt_rows is None else [
        row for row in receipt_rows if str(row['order_id']) == str(invoice.xiaoman_order_id)]
    return {"rows": rows, "exchange_rate": data.get("exchange_rate"),
            "invoice_binding": invoice_binding(invoice)}


def target_snapshot(db, target, *, receipt_rows=None):
    """Verify a separately billed freight order before sending its receipt."""
    if target.kind != "freight" or target.remote_status != "bound" or not target.remote_order_id:
        raise ValueError("运费目标小满订单尚未核验")
    data = read(db, "/v1/invoices/order/info", {"order_id": target.remote_order_id})
    if not isinstance(data, dict):
        raise ValueError("小满运费订单详情格式不完整")
    if (not order_active(db, data)
            or str(data.get("order_id")) != str(target.remote_order_id)
            or data.get("name") != target.remote_order_name
            or str(data.get("company_id")) != str(target.customer_id)
            or data.get("currency") != target.currency
            or money(data.get("amount")) != target.amount
            or money(data.get("product_total_amount")) != 0
            or data.get("product_list") != []):
        raise ValueError("小满运费订单身份或金额已变化，回款暂停发送")
    rows = order_receipts(db, target.remote_order_id) if receipt_rows is None else [
        row for row in receipt_rows if str(row['order_id']) == str(target.remote_order_id)]
    return {"rows": rows,
            "exchange_rate": data.get("exchange_rate"),
            "target_binding": [target.id, target.remote_order_id, str(target.amount),
                               target.currency, target.customer_id, target.version]}


def order_active(db, detail):
    """A deleted OKKI order detail may remain readable; require active-list membership."""
    try:
        day = datetime.strptime(str(detail.get("create_time")), "%Y-%m-%d %H:%M:%S").date().isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError("小满订单缺少创建时间，无法核验有效状态") from exc
    expected_id = str(detail.get("order_id") or "")
    if not expected_id.isdigit():
        raise ValueError("小满订单 ID 无效")
    params = {"start_time": day, "end_time": day, "time_type": 2,
              "removed": 0, "count": 100}
    def scan():
        seen, total = set(), None
        for page in range(1, 501):
            data = read(db, "/v1/invoices/order/list", {**params, "start_index": page})
            rows, count = data.get("list"), data.get("count")
            if not isinstance(rows, list) or not str(count).isdigit():
                raise ValueError("小满有效订单列表不完整")
            if total is not None and int(count) != total:
                raise ValueError("小满有效订单列表查询期间变化")
            total = int(count)
            for row in rows:
                identity = str(row.get("order_id") or "") if isinstance(row, dict) else ""
                if not identity.isdigit() or identity in seen:
                    raise ValueError("小满有效订单列表 ID 重复或缺失")
                seen.add(identity)
            if len(seen) == total:
                return seen
            if not rows or len(seen) > total:
                break
        raise ValueError("小满有效订单列表未完整读取")
    first = scan()
    second = scan()
    if first != second:
        raise ValueError("小满有效订单列表发生变化，请稍后核对")
    return expected_id in second


def net_amount(receipt):
    """Local ledger retains gross and fee; OKKI receives only the net amount."""
    amount, charge = money(receipt.amount), money(receipt.bank_charge)
    if charge > amount:
        raise ValueError("手续费超过回款金额，不能同步小满")
    return amount - charge


def amount_fields(receipt):
    net = str(net_amount(receipt))
    return {"amount": net, "real_amount": net, "bank_charge": "0",
            "bank_charge_rmb": "0", "bank_charge_usd": "0"}


def push(db, receipt, snapshot, before_send=None):
    from app.invoice import legacy_sending
    if db is None or before_send is None:
        raise ValueError("回款POST缺少持久办理权发送执行器")
    if receipt.payment_type not in receipt_types(db):
        raise ValueError("回款方式已失效，请修改后重试")
    fields = read(db, "/v1/invoices/receipt/fields")
    fields = fields.get("data") if isinstance(fields, dict) and "data" in fields else fields
    if not isinstance(fields, list):
        raise ValueError("小满回款字段不可用，暂不能同步")
    payload = {
        "order_id": int(receipt.xiaoman_order_id), **amount_fields(receipt),
        "currency": receipt.currency, "collection_date": receipt.collection_date.isoformat(),
        "type": receipt.payment_type,
        "cash_collection_no": receipt.receipt_no, "comment": receipt.remark or "",
        "collect_status": 1,
    }
    rate = Decimal(str(snapshot.get("exchange_rate") or "0"))
    if not rate.is_finite() or rate <= 0:
        raise ValueError("小满订单缺少有效汇率，请先完善订单")
    payload["exchange_rate"] = str(rate)
    missing = [str(f.get("name") or f.get("id")) for f in fields
               if str(f.get("require")) == "1" and str(f.get("disable_flag", 0)) not in {"1", "True", "true"}
               and str(f.get("id")) not in payload and str(f.get("id")) != "exchange_rate_usd" and f.get("default") in (None, "", [])]
    if missing:
        raise ValueError("小满回款存在尚未配置的必填字段：" + "、".join(missing))
    # file_list intentionally omitted until a supported private file-transfer contract exists.
    for force in (False, True):
        token = okki_client.ensure_access_token(db, force=force)
        db.commit()  # End credential/read snapshots before the short sending claim.
        ticket = before_send(payload)
        result = legacy_sending.invoke(db, ticket, "/v1/invoices/receipt/push", token, payload, context="回款推送")
        if result is not None:
            if not isinstance(result, dict) or not str(result.get("cash_collection_id") or "").isdigit() or not result.get("cash_collection_no"):
                raise okki_client.OkkiOutcomeUncertainError("回款响应缺少 ID 或编号，请核对小满，禁止重复创建")
            return result
    raise okki_client.OkkiApiError("小满回款鉴权被拒绝")
