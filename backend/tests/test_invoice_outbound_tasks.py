"""发票首推成功后自动生成 OKKI 出库单的任务队列测试。

覆盖：首推入队 / 编辑重推唤醒等待库存 / 部分受理不入队 / 非标合并行落 skipped /
同 order_id 幂等 / 总开关关闭 / 对账补入队窗口口径。okki_client.push_order
一律 monkeypatch，不打真实接口。
"""

from datetime import timedelta
from decimal import Decimal
import json
from types import SimpleNamespace

import httpx
import pytest
from tests.current_order_sync_helpers import install_transport, sync_current, current_order_readback


@pytest.fixture(autouse=True)
def current_order_transport(db, monkeypatch):
    install_transport(db, monkeypatch)

from sqlalchemy import text

from app.auth.models import ArkUser, ArkUserExternalBinding
from app.invoice import okki_client, outbound_followup_service, outbound_task_service, product_service, xiaoman_service
from app.invoice.okki_client import _get_json as provider_get
from app.invoice.models import CustomProduct, Invoice, InvoiceItem, InvoiceSyncLog, OkkiOutboundTask, XiaomanSettings
from app.invoice.time_utils import beijing_now


# ── 数据工厂（口径同 test_invoice_okki_push.py）───────────────


def _seed_settings(db):
    row = XiaomanSettings(
        id=1,
        generic_product_no="GENERIC-PROD",
        generic_product_id=888,
        generic_sku_id=999,
        default_order_status="13972831654",
        default_currency="USD",
    )
    db.add(row)
    db.flush()
    return row


def _seed_binding(db, ark_user_id=1):
    if db.get(ArkUser, ark_user_id) is None:
        db.add(ArkUser(
            id=ark_user_id, username=f"sales{ark_user_id}", password_hash="x", real_name="张三",
            okki_department_id=24925, okki_department_name="多财多亿",
        ))
    db.add(ArkUserExternalBinding(
        ark_user_id=ark_user_id,
        provider="okki",
        external_account_id="777001",
        binding_status="active",
    ))
    db.flush()


def _make_invoice(db, **overrides):
    from datetime import date

    invoice = Invoice(
        invoice_no=overrides.pop("invoice_no", "INV20260916-001"),
        order_type="production",
        customer_id="123456",
        customer_name="Customer A",
        sales_user_id=1,
        sales_user_name="张三",
        invoice_date=date(2026, 9, 16),
        currency="USD",
    )
    for key, value in overrides.items():
        setattr(invoice, key, value)
    db.add(invoice)
    db.flush()
    return invoice


def _stock_item(**overrides):
    item = InvoiceItem(
        sort_order=1,
        item_type="stock",
        product_id=1,
        sku_id=9001,
        product_name="Raw Hair/18/#1/100g",
        product_display="Raw Hair",
        net_weight_grams="100g",
        color="#1",
        length="18",
        quantity=3,
        price_per_piece=Decimal("12.50"),
        total_price=Decimal("37.50"),
    )
    for key, value in overrides.items():
        setattr(item, key, value)
    if "total_price" not in overrides:
        item.total_price = item.price_per_piece * item.quantity
    return item


def _custom_item(custom_product_id, **overrides):
    item = InvoiceItem(
        sort_order=2,
        item_type="custom",
        custom_product_id=custom_product_id,
        product_name="Genius Weft/18/#1/20g",
        product_display="Genius Weft",
        net_weight_grams="20g",
        model="B1",
        color="#1",
        length="18",
        quantity=2,
        price_per_piece=Decimal("8.00"),
        total_price=Decimal("16.00"),
    )
    for key, value in overrides.items():
        setattr(item, key, value)
    return item


def _make_custom_product(db, match_key, **overrides):
    row = CustomProduct(
        match_key=match_key,
        product_display="Genius Weft",
        product_name="Genius Weft/18/#1/20g",
        color="#1",
        size="18",
        unit="20g",
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def no_reconcile(monkeypatch):
    """跳过推单前对账（测试库无 okki_products 投影表）"""
    monkeypatch.setattr(product_service, "reconcile_custom_products", lambda db: {"checked": 0, "linked": 0})


def _tasks(db):
    return db.query(OkkiOutboundTask).order_by(OkkiOutboundTask.id).all()


def _fake_push_stock_only(_db, _payload, *, before_send=None):
    return {
        "order_id": 424242,
        "product_list": [{**_payload["product_list"][0], "unique_id": 111}],
    }


def _fake_push_with_merged(_db, _payload, *, before_send=None):
    return {
        "order_id": 424242,
        "product_list": [
            {**_payload["product_list"][0], "unique_id": 111},
            {**_payload["product_list"][1], "unique_id": 222},
        ],
    }


# ── 同步钩子 ──────────────────────────────────────────────


def test_first_sync_success_enqueues_pending_task(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    db.flush()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)

    result = sync_current(db, invoice, operator_id=7)

    assert result["ok"] is True
    tasks = _tasks(db)
    assert len(tasks) == 1
    assert tasks[0].order_id == "424242"
    assert tasks[0].invoice_id == invoice.id
    assert tasks[0].status == outbound_task_service.STATUS_PENDING
    assert tasks[0].attempts == 0


def test_first_sync_with_unbackfilled_custom_marks_task_skipped(db, monkeypatch, no_reconcile):
    # 未回填非标行合并成通用产品行推送：出库无拣货意义 → skipped，不生成
    _seed_settings(db)
    _seed_binding(db)
    cp = _make_custom_product(db, "key-skip")
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    invoice.items.append(_custom_item(cp.id))
    db.flush()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_with_merged)

    result = sync_current(db, invoice)

    assert result["ok"] is True
    tasks = _tasks(db)
    assert len(tasks) == 1
    assert tasks[0].status == outbound_task_service.STATUS_SKIPPED
    assert "非标" in tasks[0].reason


def test_backfilled_custom_lines_still_enqueue_pending(db, monkeypatch, no_reconcile):
    # 已回填转正的 custom 行按真实 OKKI 产品推送，出库有意义 → pending
    _seed_settings(db)
    _seed_binding(db)
    cp = _make_custom_product(db, "key-promoted", okki_product_id=555, okki_sku_id=556)
    invoice = _make_invoice(db)
    invoice.items.append(_custom_item(cp.id))
    db.flush()

    def fake_push(_db, _payload, *, before_send=None):
        return {
            "order_id": 424242,
            "product_list": [{**_payload["product_list"][0], "unique_id": 111}],
        }

    monkeypatch.setattr(okki_client, "push_order", fake_push)
    result = sync_current(db, invoice)

    assert result["ok"] is True
    assert [t.status for t in _tasks(db)] == [outbound_task_service.STATUS_PENDING]


def test_edit_repush_does_not_enqueue(db, monkeypatch, no_reconcile):
    # 编辑重推（action=update）：不为已建单创建新任务
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    db.flush()

    def fake_push(_db, _payload, *, before_send=None):
        return {
            "order_id": 424242,
            "product_list": [{**_payload["product_list"][0], "unique_id": 111}],
        }

    monkeypatch.setattr(okki_client, "push_order", fake_push)
    result = sync_current(db, invoice)

    assert result["ok"] is True
    assert _tasks(db) == []


@pytest.mark.parametrize("original_addition", [
    "-2.25", "0", "13.75", None, "", "invalid", "NaN", "missing_zero", "missing_gap",
    "missing_with_costs", "missing_cost_list",
])
def test_existing_addition_is_checked_before_any_order_write(db, monkeypatch, no_reconcile, original_addition):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242", shipping_fee=Decimal("0"))
    invoice.items.append(_stock_item(quantity=1, price_per_piece=Decimal("10"), xiaoman_unique_id="111"))
    db.flush()
    order_id, company_id = invoice.xiaoman_order_id, invoice.customer_id
    sent = []
    reads = []

    def push(_db, payload, *, before_send=None):
        sent.append(payload)
        return {"order_id": order_id, "product_list": payload["product_list"]}

    def read(path, token, *, context, params):
        assert not db.in_transaction()
        assert path == "/v1/invoices/order/info" and params == {"order_id": order_id}
        reads.append(bool(sent))
        detail = {"order_id": order_id, "company_id": company_id, "currency": "USD",
                  "amount": "10", "product_total_amount": "10", "cost_list": [], "exchange_rate": 710}
        if sent or not str(original_addition).startswith("missing_"):
            detail["addition_cost_amount"] = "0" if sent else original_addition
        elif original_addition == "missing_gap":
            detail["product_total_amount"] = "12.25"
        elif original_addition == "missing_with_costs":
            detail["cost_list"] = [{"cost": "-2.25"}]
        elif original_addition == "missing_cost_list":
            detail.pop("cost_list")
        return detail

    monkeypatch.setattr(okki_client, "push_order", push)
    monkeypatch.setattr(okki_client, "_get_json", read)
    result = sync_current(db, invoice)
    if original_addition not in {"0", "13.75", "missing_zero"}:
        assert result["ok"] is False and not result.get("okki_accepted")
        category = "negative_original_addition" if original_addition == "-2.25" else "invalid_original_addition"
        assert result["category"] == category
        assert "附加费" in result["message"] and "人工核对" in result["message"]
        if category == "negative_original_addition":
            assert "-2.25" in result["message"]
        assert reads == [False] and not sent
        assert not db.query(InvoiceSyncLog).filter_by(invoice_id=invoice.id).count()
        assert invoice.sync_status != "sync_uncertain" and not invoice.sync_attempt
    else:
        assert result["ok"] is True
        assert reads == [False, True] and len(sent) == 1


@pytest.mark.parametrize(("second_detail", "category"), [
    ({"addition_cost_amount": "-2.25"}, "negative_original_addition"),
    ({"exchange_rate": "720"}, "invalid_original_exchange_rate"),
])
def test_auth_rejected_update_rechecks_original_order_before_retry(db, monkeypatch, no_reconcile, second_detail, category):
    from app.invoice import order_sync_queue

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    from app.invoice.service import _refresh_invoice_totals
    from tests.authority_helpers import seed_authority
    _refresh_invoice_totals(invoice)
    invoice_id, company_id = invoice.id, invoice.customer_id
    seed_authority(db, 1, "invoice:read", "invoice:sync", "invoice:read_all")
    task = order_sync_queue.accept(db, invoice_id, {"id": 1})
    calls = []

    def read(*args, **kwargs):
        assert not db.in_transaction()
        calls.append("GET")
        detail = {"order_id": "424242", "company_id": company_id, "currency": "USD",
                  "addition_cost_amount": "0", "exchange_rate": "710", "exchange_rate_usd": 100}
        return {**detail, **second_detail} if "POST" in calls else detail

    def rejected(*args, **kwargs):
        calls.append("POST")
        return None  # Provider explicitly denied authentication.

    monkeypatch.setattr(okki_client, "_get_json", read)
    monkeypatch.setattr(okki_client, "_post_json", rejected)
    result = order_sync_queue.execute(db, task["id"])
    assert result["status"] == "uncertain" and result["category"] == category
    assert ("-2.25" if category == "negative_original_addition" else "首次推送时是 7.1") in result["message"]
    assert calls == ["GET", "POST", "GET"]
    logs = db.query(InvoiceSyncLog).filter_by(invoice_id=invoice_id, action="update").all()
    assert len(logs) == 1 and not logs[0].success
    assert order_sync_queue.execute(db, task["id"])["category"] == category
    assert calls == ["GET", "POST", "GET"]


@pytest.mark.parametrize(("currency", "original_rates", "readback_rates", "error_field"), [
    ("USD", {"exchange_rate": "708.125", "exchange_rate_usd": 100},
     {"exchange_rate": 708.125, "exchange_rate_usd": "100.0"}, None),
    ("EUR", {"exchange_rate": 788.125, "exchange_rate_usd": "114.375"},
     {"exchange_rate": "788.125", "exchange_rate_usd": 114.375}, None),
    ("USD", {"exchange_rate": 725}, {"exchange_rate": 725}, None),
    ("USD", {"exchange_rate": 710}, {"exchange_rate": "711"}, "exchange_rate"),
    ("EUR", {"exchange_rate": 780, "exchange_rate_usd": "112.5"},
     {"exchange_rate": 780, "exchange_rate_usd": "112.6"}, "exchange_rate_usd"),
    ("USD", {"exchange_rate_usd": 100}, None, "exchange_rate"),
    ("EUR", {"exchange_rate": 780}, None, "exchange_rate_usd"),
    ("USD", {"exchange_rate": 710, "exchange_rate_usd": None},
     {"exchange_rate": 710, "exchange_rate_usd": None}, None),
    ("EUR", {"exchange_rate": 780, "exchange_rate_usd": None}, None, "exchange_rate_usd"),
    ("EUR", {"exchange_rate": 780, "exchange_rate_usd": 112.5}, {"exchange_rate": 780}, "exchange_rate_usd"),
    ("EUR", {"exchange_rate": 780, "exchange_rate_usd": 112.5},
     {"exchange_rate": 780, "exchange_rate_usd": None}, "exchange_rate_usd"),
    ("USD", {"exchange_rate": None}, None, "exchange_rate"),
    ("USD", {"exchange_rate": "NaN"}, None, "exchange_rate"),
    ("USD", {"exchange_rate": 0}, None, "exchange_rate"),
    ("USD", {"exchange_rate": -710}, None, "exchange_rate"),
    ("USD", {"exchange_rate": True}, None, "exchange_rate"),
    ("USD", {"exchange_rate": 710}, {}, "exchange_rate"),
])
def test_update_preserves_original_order_exchange_rates(db, monkeypatch, no_reconcile, currency,
                                                        original_rates, readback_rates, error_field):
    from app.invoice import order_push_facts as facts

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242", currency=currency)
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    detail = {"order_id": "424242", "company_id": invoice.customer_id, "currency": currency,
              "addition_cost_amount": 0, "amount": "37.50"}
    calls, sent = [], []

    def read(path, token, *, context, params):
        assert not db.in_transaction()
        assert path == "/v1/invoices/order/info" and params == {"order_id": detail["order_id"]}
        calls.append("GET")
        return {**detail, **(readback_rates if sent else original_rates)}

    def push(_db, payload, *, before_send=None):
        calls.append("POST")
        sent.append(payload)
        return {"order_id": detail["order_id"], "product_list": payload["product_list"]}

    monkeypatch.setattr(okki_client, "_get_json", read)
    monkeypatch.setattr(okki_client, "push_order", push)
    result = sync_current(db, invoice)
    assert result["ok"] is (error_field is None), result
    if readback_rates is None:
        assert calls == ["GET"] and not result.get("okki_accepted") and not invoice.sync_attempt
        assert result["category"] == "invalid_original_exchange_rate"
    else:
        assert calls == ["GET", "POST", "GET"]
        assert sent[0]["exchange_rate"] == original_rates["exchange_rate"]
        expected_usd = original_rates.get("exchange_rate_usd")
        assert sent[0]["exchange_rate_usd"] == (100 if expected_usd is None else expected_usd)
        if error_field:
            assert result["okki_accepted"] is True and result["category"] == "readback_needs_review"
            assert invoice.sync_status == "sync_uncertain" and facts.unresolved(db, invoice)
    if error_field:
        label = "兑人民币汇率" if error_field == "exchange_rate" else "兑美元汇率"
        assert label in result["message"]
        assert "人工核对" in result["message"] or "再回方舟确认" in result["message"]


def test_manual_confirmation_uses_frozen_exchange_rates(db, monkeypatch, no_reconcile):
    from fastapi import HTTPException
    from app.invoice import sync_recovery

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    invoice_id = invoice.id
    evidence = {"order_id": "424242", "company_id": invoice.customer_id, "currency": "USD",
                "exchange_rate": "710.3", "exchange_rate_usd": 100,
                "addition_cost_amount": 0, "amount": "37.50"}

    def push(_db, payload, *, before_send=None):
        evidence.update(exchange_rate="711.3", product_list=payload["product_list"])
        return {"order_id": evidence["order_id"], "product_list": payload["product_list"]}

    monkeypatch.setattr(okki_client, "_get_json", lambda *a, **kw: dict(evidence))
    monkeypatch.setattr(okki_client, "push_order", push)
    assert sync_current(db, invoice)["category"] == "readback_needs_review"
    invoice.sync_attempt = {**invoice.sync_attempt, "lease_until": (beijing_now() - timedelta(seconds=1)).isoformat()}
    db.commit()
    monkeypatch.setattr(sync_recovery.lifecycle_remote, "read", lambda *args: dict(evidence))
    resolution = {"resolution": "confirm_existing", "reason": "已独立核对小满原单两种汇率及金额"}
    with pytest.raises(HTTPException, match=r"兑人民币汇率已变为 7\.113.*改回 7\.103 后，再回方舟确认"):
        sync_recovery.resolve(db, invoice_id, {"id": 1}, **resolution)
    assert db.get(Invoice, invoice_id).sync_status == "sync_uncertain"
    db.rollback()
    evidence["exchange_rate"] = "710.30"
    sync_recovery.resolve(db, invoice_id, {"id": 1}, **resolution)
    assert db.get(Invoice, invoice_id).sync_status == "not_synced"


def test_preflight_refreshes_once_and_backs_off_without_sending_first(db, monkeypatch, no_reconcile):
    from app.invoice import order_sync_execution

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    ids = {"order_id": "424242", "company_id": invoice.customer_id, "currency": invoice.currency}
    calls, delays, refreshes, sent = [], [], [], []

    def token(_db, *, force=False):
        refreshes.append(force)
        return "refreshed" if force else "original"

    def get(url, *, headers, params, timeout):
        assert not db.in_transaction()
        assert url.endswith("/v1/invoices/order/info") and params == {"order_id": ids["order_id"]}
        calls.append((bool(sent), headers["Authorization"]))
        if len(calls) == 1:
            return httpx.Response(429, text="rate limited")
        if len(calls) == 2:
            return httpx.Response(401)
        return httpx.Response(200, json={"code": 200, "data": {
            **ids, "addition_cost_amount": 0, "amount": "37.50", "exchange_rate": 710}})

    def push(_db, payload, *, before_send=None):
        sent.append(payload)
        return {"order_id": ids["order_id"], "product_list": payload["product_list"]}

    monkeypatch.setattr(okki_client, "ensure_access_token", token)
    monkeypatch.setattr(okki_client, "_get_json", provider_get)
    monkeypatch.setattr(okki_client.httpx, "get", get)
    monkeypatch.setattr(okki_client, "push_order", push)
    monkeypatch.setattr(order_sync_execution, "sleep", delays.append)
    result = sync_current(db, invoice)
    assert result["ok"], result
    assert delays == [0.25] and refreshes == [False, True] and len(sent) == 1
    assert calls == [(False, "Bearer original"), (False, "Bearer original"),
                     (False, "Bearer refreshed"), (True, "Bearer refreshed")]


@pytest.mark.parametrize(("addition", "amount", "reason"), [
    ("0", "1102.50", None),
    ("omitted", "1102.50", None),
    ("13.75", "1116.25", "amount_mismatch"),
    ("13.75", "1102.50", "amount_mismatch"),
    ("-2.25", "1102.50", "amount_mismatch"),
    ("1.005", "1102.50", "amount_mismatch"),
    ("0", "1116.25", "amount_mismatch"),
    (None, "1102.50", "amount_mismatch"),
])
def test_clear_shipping_verifies_accepted_update(db, monkeypatch, no_reconcile, addition, amount, reason):
    from app.invoice import order_push_facts as facts

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242", shipping_fee=Decimal("0"))
    invoice.items.append(_stock_item(quantity=1, price_per_piece=Decimal("1102.50"), xiaoman_unique_id="111"))
    db.flush()
    sent = []
    initial_detail = {"order_id": "424242", "company_id": invoice.customer_id, "currency": "USD",
                      "addition_cost_amount": "13.75", "exchange_rate": 710}

    def fake_push(_db, payload, *, before_send=None):
        sent.append(payload)
        return {"order_id": 424242, "product_list": payload["product_list"]}

    def read(path, token, *, context, params):
        assert path == "/v1/invoices/order/info" and params == {"order_id": "424242"}
        assert not db.in_transaction()
        if context == "更新前原单核对":
            return initial_detail
        assert any(row.safe_diff_json["result_class"] == "accepted"
                   for row in facts.observations(db, invoice.id, invoice.sync_attempt["attempt_key"]))
        db.rollback()
        detail = {**sent[0], "addition_cost_amount": addition, "amount": amount,
                  "product_total_amount": "1102.50"}
        if addition == "omitted":
            detail.pop("addition_cost_amount")
        return detail

    monkeypatch.setattr(okki_client, "push_order", fake_push)
    monkeypatch.setattr(okki_client, "_get_json", read)
    result = sync_current(db, invoice)

    assert result["ok"] is (reason is None)
    assert sent[0]["cost_list"] == [] and sent[0]["addition_cost_amount"] == 0
    if reason is not None:
        assert result["category"] == reason and result["okki_accepted"] is True
        if addition == "13.75":
            assert "小满附加费为 13.75，方舟预期 0.00" in result["message"]
        if amount == "1116.25":
            assert "小满订单金额 1,116.25 与方舟 1,102.50 不一致" in result["message"]
            assert ("请核对小满附加费" in result["message"]) is (addition == "13.75")
        if addition == "-2.25":
            assert "小满附加费为 -2.25" in result["message"]
        if addition == "1.005":
            assert "附加费精度异常" in result["message"]
        assert invoice.sync_status == "sync_uncertain" and facts.unresolved(db, invoice)
        assert invoice.sync_error == result["message"]
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as retry:
            sync_current(db, invoice)
        assert retry.value.status_code == 409
    assert len(sent) == 1 and _tasks(db) == []


@pytest.mark.parametrize(("readbacks", "category"), [
    (("timeout", "server", "matching"), None),
    (("rate_limit", "server", "matching"), None),
    (("auth", "matching"), None),
    (("auth", "auth"), "readback_unavailable"),
    (("server", "server", "server"), "readback_unavailable"),
    (("forbidden",), "readback_unavailable"),
    (("wrong_customer",), "readback_needs_review"),
    (("wrong_currency",), "readback_needs_review"),
    (("wrong_addition",), "amount_mismatch"),
])
def test_accepted_create_reads_amounts_and_retries_only_temporary_get(db, monkeypatch, no_reconcile, readbacks, category):
    from app.invoice import order_sync_execution

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, shipping_fee=Decimal("2.25"))
    invoice.items.append(_stock_item())
    db.flush()
    sent, reads, delays, auth, refreshes = [], [], [], [], []

    def token(_db, *, force=False):
        refreshes.append(force)
        return "refreshed" if force else "original"

    def post(_db, payload, *, before_send=None):
        assert "order_id" not in payload and payload["addition_cost_amount"] == 2.25
        sent.append(payload)
        return _fake_push_stock_only(_db, payload, before_send=before_send)

    def get(url, *, headers, params, timeout):
        assert url.endswith("/v1/invoices/order/info")
        assert not db.in_transaction()
        fault = readbacks[len(reads)]
        reads.append(str(params["order_id"]))
        auth.append(headers["Authorization"])
        if fault == "auth":
            return httpx.Response(401)
        if fault == "rate_limit":
            return httpx.Response(429, text="rate limited")
        if fault == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        if fault == "server":
            return httpx.Response(502, text="gateway error")
        if fault == "forbidden":
            return httpx.Response(403, json={"message": "synthetic rejection"})
        return httpx.Response(200, json={"code": 200, "data": {
            **sent[0], "order_id": reads[-1],
            "company_id": 777 if fault == "wrong_customer" else sent[0]["company_id"],
            "currency": "EUR" if fault == "wrong_currency" else "USD",
            "addition_cost_amount": 0 if fault == "wrong_addition" else 2.25,
            "amount": 39.75,
        }})

    monkeypatch.setattr(okki_client, "push_order", post)
    monkeypatch.setattr(okki_client, "ensure_access_token", token)
    monkeypatch.setattr(okki_client, "_get_json", provider_get)
    monkeypatch.setattr(okki_client.httpx, "get", get)
    monkeypatch.setattr(order_sync_execution, "sleep", delays.append)
    result = sync_current(db, invoice)
    assert len(sent) == 1 and len(reads) == len(readbacks) and len(set(reads)) == 1
    assert "exchange_rate" not in sent[0] and "exchange_rate_usd" not in sent[0]
    assert delays == ([0.25, 0.5] if len(readbacks) == 3 else [])
    assert refreshes == ([False, True] if readbacks[0] == "auth" else [False])
    assert auth == (["Bearer original", "Bearer refreshed"] if readbacks[0] == "auth"
                    else ["Bearer original"] * len(readbacks))
    assert result["ok"] is (category is None)
    assert result.get("category") == category
    if category:
        assert invoice.sync_status == "sync_uncertain" and result["okki_accepted"]
    if readbacks[0] == "wrong_customer":
        assert "客户" in result["message"] and "稍后" not in result["message"]
    if readbacks[0] == "wrong_currency":
        assert "币种" in result["message"] and "稍后" not in result["message"]


def test_accepted_rename_with_amount_mismatch_keeps_latest_outbound_generation(db, monkeypatch, no_reconcile):
    from app.invoice import outbound_number, stock_reservations
    from app.shipping_inspection.models import ShippingOperationEvent

    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, invoice_no="Renamed order", xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    db.flush()
    prior = InvoiceSyncLog(invoice_id=invoice.id, action="create", success=1,
        request_digest=json.dumps({"name": "Original order"}), response_body='{"order_id":"424242"}',
        created_at=beijing_now() - timedelta(days=1))
    db.add(prior)
    db.commit()
    company_id = invoice.customer_id

    def post(_db, payload, *, before_send=None):
        return {"order_id": 424242, "product_list": payload["product_list"]}

    def get(*args, **kwargs):
        if kwargs["context"] == "更新前原单核对":
            return {"order_id": "424242", "company_id": company_id, "currency": "USD",
                    "addition_cost_amount": "0", "exchange_rate": 710}
        return {**current_order_readback(db, invoice), "amount": "999.99"}

    monkeypatch.setattr(okki_client, "push_order", post)
    monkeypatch.setattr(okki_client, "_get_json", get)
    result = sync_current(db, invoice)
    assert not result["ok"] and result["okki_accepted"]
    assert outbound_number.desired_serial(db, invoice, "Original order") == "Renamed order"

    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status="done",
        processed_at=beijing_now() - timedelta(hours=1))
    db.add(task)
    db.flush()
    db.add(ShippingOperationEvent(scope=stock_reservations.SCOPE, request_id=f"{task.id}:{prior.id}",
        action="stock_reserved", outbound_record_id=f"create:{invoice.id}", source="invoice",
        operator_user_id=0, login_user_id=0, operator_name="Fixture", login_name="Fixture",
        payload={"order_id": "424242", "warehouse_id": stock_reservations.WAREHOUSE_ID,
                 "product_list": [{"product_id": 1, "sku_id": 9001, "count": 3}]}, result={}))
    db.flush()
    assert stock_reservations.claims(db)[0].status == "native_unknown"


@pytest.mark.parametrize("regeneration", [False, True])
def test_successful_edit_requeues_waiting_stock_for_current_order(db, monkeypatch, no_reconcile, regeneration):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111", quantity=2))
    db.flush()
    old_log = InvoiceSyncLog(invoice_id=invoice.id, action="update", success=1)
    db.add(old_log)
    db.flush()
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status="waiting_stock",
                            reason=(f"regenerate:{old_log.id} " if regeneration else "") + "Insufficient warehouse stock",
                            attempts=5, last_error='{"shortages":[{"sku_id":"old-sku"}]}')
    db.add(task)
    db.commit()

    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    result = sync_current(db, invoice)
    assert result["ok"] is True
    db.commit()
    db.refresh(task)
    newest = db.query(InvoiceSyncLog).filter_by(invoice_id=invoice.id, action="update", success=1).order_by(InvoiceSyncLog.id.desc()).first()
    assert task.status == "pending"
    assert task.attempts == 0
    assert task.last_error is None
    assert task.reason == (f"regenerate:{newest.id}" if regeneration else None)
    monkeypatch.setattr(outbound_followup_service.remote, "read", lambda *_args: current_order_readback(db, invoice))
    monkeypatch.setattr(outbound_followup_service.linked_outbound_service, "find_related", lambda *_args: [])
    monkeypatch.setattr(outbound_followup_service, "_stock_shortages",
                        lambda *_args: pytest.fail("backend stock API must not block the queued task"))
    reference = SimpleNamespace(id=invoice.id)
    db.rollback()
    assert outbound_followup_service.run(db, reference, {"sub": "1", "permissions": [], "roles": []})["status"] == "pending"


@pytest.mark.parametrize("status", ["running", "uncertain", "done", "skipped"])
def test_successful_edit_does_not_requeue_other_outbound_states(db, monkeypatch, no_reconcile, status):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242", outbound_auto_requested=1)
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status=status,
                            reason="preserve", attempts=3, last_error="preserve")
    db.add(task)
    db.commit()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)

    if status in {'running', 'uncertain'}:
        from fastapi import HTTPException
        monkeypatch.setattr(okki_client, 'push_order', lambda *args, **kwargs: pytest.fail('In-flight task forbids another POST'))
        with pytest.raises(HTTPException) as blocked:
            sync_current(db, invoice)
        assert blocked.value.status_code == 409
        db.rollback()
    else:
        assert sync_current(db, invoice)["ok"] is True
    db.commit()
    db.refresh(task)
    assert (task.status, task.reason, task.attempts, task.last_error) == (
        status, "preserve", 3, "preserve")


def test_incomplete_edit_does_not_requeue_waiting_stock(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item())
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status="waiting_stock",
                            reason="Insufficient warehouse stock", attempts=4, last_error="old shortage")
    db.add(task)
    db.commit()
    monkeypatch.setattr(okki_client, "push_order", lambda *args, **kwargs: {"order_id": 424242, "product_list": []})

    result = sync_current(db, invoice)
    assert result["ok"] is False and result["okki_accepted"] is True
    db.refresh(task)
    assert (task.status, task.attempts, task.last_error) == ("waiting_stock", 4, "old shortage")


def test_waiting_stock_requeue_rolls_back_with_incomplete_invoice_finalize(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status="waiting_stock",
                            reason="Insufficient warehouse stock", attempts=4, last_error="old shortage")
    db.add(task)
    db.commit()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    from app.invoice import order_sync_execution
    def incomplete(*args, **kwargs):
        raise RuntimeError('Injected actual finalization failure before the economic commit')
    monkeypatch.setattr(order_sync_execution.inventory, 'finalize_invoice_sync', incomplete)
    result = sync_current(db, invoice)
    assert result['ok'] is False and result['okki_accepted'] is True
    db.rollback()
    db.refresh(task)
    assert (task.status, task.attempts, task.last_error) == ("waiting_stock", 4, "old shortage")


def test_edited_order_with_unbackfilled_custom_line_skips_old_stock_task(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    custom = _make_custom_product(db, "new-custom-after-stock-wait")
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    invoice.items.append(_custom_item(custom.id))
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status="waiting_stock",
                            reason="Insufficient warehouse stock", attempts=4, last_error="old shortage")
    db.add(task)
    db.commit()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_with_merged)

    assert sync_current(db, invoice)["ok"] is True
    db.commit()
    db.refresh(task)
    assert task.status == "skipped"
    assert task.reason == outbound_task_service.SKIP_REASON_GENERIC_MERGE
    assert task.last_error is None


def test_partial_accept_does_not_enqueue(db, monkeypatch, no_reconcile):
    # OKKI 静默丢行（okki_accepted）：明细不完整，绝不能按残缺订单建出库
    _seed_settings(db)
    _seed_binding(db)
    cp = _make_custom_product(db, "key-partial")
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    invoice.items.append(_custom_item(cp.id))
    db.flush()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)

    result = sync_current(db, invoice)

    assert result["ok"] is False and result["okki_accepted"] is True
    assert _tasks(db) == []


def test_failed_sync_does_not_enqueue(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    db.flush()

    def fake_push(_db, _payload, *, before_send=None):
        raise okki_client.OkkiApiError("OKKI 订单推送失败：boom")

    monkeypatch.setattr(okki_client, "push_order", fake_push)
    result = sync_current(db, invoice)

    assert result["ok"] is False
    assert _tasks(db) == []


def test_auto_trigger_disabled_by_flag(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    db.flush()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    monkeypatch.setattr(
        xiaoman_service, "get_settings",
        lambda: SimpleNamespace(OKKI_OUTBOUND_AUTO_ENABLED=False),
    )

    result = sync_current(db, invoice)

    assert result["ok"] is True
    assert _tasks(db) == []


def test_enqueue_failure_never_breaks_sync(db, monkeypatch, no_reconcile):
    # 出库入队是尽力而为：异常只记日志，同步结果与落库不受影响，对账 job 兜底
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    db.flush()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)

    def boom(_db, _invoice):
        raise RuntimeError("task table unavailable")

    monkeypatch.setattr(outbound_task_service, "enqueue_outbound_task", boom)
    result = sync_current(db, invoice)

    assert result["ok"] is True
    assert invoice.sync_status == "synced"
    assert invoice.xiaoman_order_id == "424242"
    assert _tasks(db) == []
    # 会话未被毒化：异常后仍可正常提交后续写入
    db.commit()


def test_enqueue_idempotent_per_order_id(db):
    invoice = _make_invoice(db, xiaoman_order_id="424242")
    invoice.items.append(_stock_item())
    db.flush()

    first = outbound_task_service.enqueue_outbound_task(db, invoice)
    second = outbound_task_service.enqueue_outbound_task(db, invoice)

    assert first is not None and second is not None
    assert first.id == second.id
    assert len(_tasks(db)) == 1


def test_enqueue_returns_none_without_order_id(db):
    invoice = _make_invoice(db)
    assert outbound_task_service.enqueue_outbound_task(db, invoice) is None
    assert _tasks(db) == []


# ── 对账补入队 ──────────────────────────────────────────────


def _seed_create_log(db, invoice, *, hours_ago=1, success=1):
    db.add(InvoiceSyncLog(
        invoice_id=invoice.id,
        action="create",
        success=success,
        created_at=beijing_now() - timedelta(hours=hours_ago),
    ))
    db.flush()


def test_reconcile_backfills_task_for_recent_first_push(db):
    invoice = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced")
    invoice.items.append(_stock_item())
    invoice.outbound_auto_requested = 1
    _seed_create_log(db, invoice, hours_ago=2)

    stats = outbound_task_service._reconcile_missing_outbound_tasks(db)

    assert stats == {"scanned": 1, "enqueued": 1, "skipped": 0}
    assert [t.order_id for t in _tasks(db)] == ["424242"]


def test_reconcile_ignores_first_push_outside_window(db):
    # 功能上线前的历史订单（首推日志在窗口外）不补，避免回头建出库单
    invoice = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced")
    invoice.items.append(_stock_item())
    _seed_create_log(db, invoice, hours_ago=72)

    stats = outbound_task_service._reconcile_missing_outbound_tasks(db)

    assert stats == {"scanned": 0, "enqueued": 0, "skipped": 0}
    assert _tasks(db) == []


def test_reconcile_ignores_non_synced_and_failed_logs(db):
    # 首推部分受理/失败的发票保持人工核对，不自动补
    failed = _make_invoice(db, invoice_no="INV20260916-002", xiaoman_order_id="111111", sync_status="sync_failed")
    failed.outbound_auto_requested = 1
    failed.items.append(_stock_item())
    _seed_create_log(db, failed, hours_ago=2, success=1)
    no_success_log = _make_invoice(db, invoice_no="INV20260916-003", xiaoman_order_id="222222", sync_status="synced")
    no_success_log.outbound_auto_requested = 1
    no_success_log.items.append(_stock_item(sort_order=1))
    _seed_create_log(db, no_success_log, hours_ago=2, success=0)

    stats = outbound_task_service._reconcile_missing_outbound_tasks(db)

    assert stats == {"scanned": 0, "enqueued": 0, "skipped": 0}
    assert _tasks(db) == []


def test_reconcile_keeps_existing_task_and_marks_generic_merge_skipped(db):
    # 已有任务行的不重复补；含未建品非标行的补入队时落 skipped
    cp = _make_custom_product(db, "key-recon-skip")
    with_custom = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced")
    with_custom.items.append(_stock_item())
    with_custom.items.append(_custom_item(cp.id))
    with_custom.outbound_auto_requested = 1
    _seed_create_log(db, with_custom, hours_ago=2)
    existing = _make_invoice(db, invoice_no="INV20260916-004", xiaoman_order_id="333333", sync_status="synced")
    existing.items.append(_stock_item())
    _seed_create_log(db, existing, hours_ago=2)
    outbound_task_service.enqueue_outbound_task(db, existing)
    db.flush()

    stats = outbound_task_service._reconcile_missing_outbound_tasks(db)

    assert stats == {"scanned": 1, "enqueued": 0, "skipped": 1}
    tasks = _tasks(db)
    assert len(tasks) == 2
    by_order = {t.order_id: t for t in tasks}
    assert by_order["424242"].status == outbound_task_service.STATUS_SKIPPED
    assert by_order["333333"].status == outbound_task_service.STATUS_PENDING


def test_explicit_enrollment_survives_long_outage(db):
    invoice = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced", outbound_auto_requested=1)
    invoice.items.append(_stock_item())
    _seed_create_log(db, invoice, hours_ago=240)
    assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 1


def test_cancellation_never_backfills_even_enrolled(db):
    invoice = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced", status="cancelled", outbound_auto_requested=1)
    _seed_create_log(db, invoice)
    assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 0


@pytest.mark.parametrize("interrupted", [False, True])
def test_first_create_persists_outbound_intent_before_timeout_or_process_exit(db, monkeypatch, no_reconcile, interrupted):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db)
    invoice.items.append(_stock_item())
    db.commit()
    def failed_push(*args, **kwargs):
        if interrupted:
            raise SystemExit("process interrupted during POST")
        raise okki_client.OkkiOutcomeUncertainError("order POST timed out")
    monkeypatch.setattr(okki_client, "push_order", failed_push)
    if interrupted:
        with pytest.raises(SystemExit):
            sync_current(db, invoice)
    else:
        assert sync_current(db, invoice)["ok"] is False
    db.rollback()
    db.refresh(invoice)
    assert invoice.sync_status == "sync_uncertain"
    assert invoice.outbound_auto_requested == 1
    assert _tasks(db) == []


@pytest.mark.parametrize("order_type,enabled,wanted", [("stock", True, 1), ("production", True, 1),
    ("presale", True, 0), ("stock", False, 0)])
def test_bound_uncertain_first_order_enrolls_only_after_full_sync(db, monkeypatch, no_reconcile, order_type, enabled, wanted):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, order_type=order_type, sync_status="sync_uncertain", status="sync_uncertain")
    invoice.items.append(_stock_item())
    db.execute(text("INSERT INTO lsordertest.okki_orders (order_id,order_no,name,company_id) VALUES (:id,:no,:name,:customer)"),
        {"id": "424242", "no": "SO-261008-001", "name": invoice.invoice_no, "customer": invoice.customer_id})
    db.commit()
    monkeypatch.setattr(xiaoman_service, "get_settings", lambda: SimpleNamespace(OKKI_OUTBOUND_AUTO_ENABLED=enabled))
    xiaoman_service.resolve_sync_uncertain(db, invoice, resolution="bind_order", reason="已核对小满原单号",
        operator_id=1, xiaoman_order_no=" SO-261008-001 ")
    db.commit()
    assert invoice.xiaoman_order_id == "424242" and invoice.xiaoman_order_no == "SO-261008-001"
    assert invoice.outbound_auto_requested == wanted
    assert invoice.sync_status == "not_synced" and _tasks(db) == []
    if order_type == "presale":
        assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 0
        return  # Presale has its own settlement and receipt preflight.
    # Receipt evidence has separate integration coverage; isolate outbound enrollment.
    from app.receipt import invoice_link
    monkeypatch.setattr(invoice_link, "preflight", lambda *args: None)
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    assert sync_current(db, invoice)["ok"] is True
    db.commit()
    assert len(_tasks(db)) == wanted
    assert sync_current(db, invoice)["ok"] is True
    db.commit()
    assert len(_tasks(db)) == wanted


def test_partial_first_acceptance_enqueues_after_lines_are_restored(db, monkeypatch, no_reconcile):
    from app.invoice import uncertain_recovery
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, total_amount=Decimal('37.50'), product_amount=Decimal('37.50'))
    invoice.items.append(_stock_item())
    db.commit()
    monkeypatch.setattr(okki_client, "push_order", lambda *a, **kw: {"order_id": 424242, "product_list": []})
    assert sync_current(db, invoice)["okki_accepted"] is True
    db.commit()
    assert invoice.outbound_auto_requested == 1 and _tasks(db) == []
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as blocked:
        sync_current(db, invoice)
    assert blocked.value.status_code == 409
    db.rollback()
    assert _tasks(db) == []
    rows, _, _, _ = xiaoman_service._build_product_rows(db, invoice, None, editing=True, reconciling=True)
    evidence = {
        'order_id':'424242', 'company_id':invoice.customer_id, 'currency':'USD',
        'amount': invoice.total_amount - invoice.surcharge_amount,
        'addition_cost_amount': '13.75',
        'product_list':[{**rows[0], 'unique_id':111}],
    }
    from app.invoice import sync_recovery
    identity = invoice.id
    # The original request remains protected until its lease has elapsed, even
    # though this test already has the provider's complete, same-order proof.
    invoice.sync_attempt = {**invoice.sync_attempt,
        'lease_until': (beijing_now() - timedelta(seconds=1)).isoformat()}
    db.commit()
    monkeypatch.setattr(sync_recovery.lifecycle_remote, 'read', lambda *args: evidence)
    with pytest.raises(HTTPException, match="小满附加费") as mismatch:
        sync_recovery.resolve(db, identity, {'id': 1}, resolution='confirm_existing', reason='已独立核对原单明细与金额一致')
    assert mismatch.value.status_code == 409
    evidence['addition_cost_amount'] = 0
    sync_recovery.resolve(db, identity, {'id': 1}, resolution='confirm_existing', reason='已独立核对原单明细与金额一致')
    assert sync_current(db, invoice)["ok"] is True
    db.commit()
    assert len(_tasks(db)) == 1 and _tasks(db)[0].status == "pending"


def test_current_executor_success_survives_later_caller_rollback(db, monkeypatch, no_reconcile):
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, xiaoman_order_id="424242", outbound_auto_requested=1)
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    db.commit()
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    assert sync_current(db, invoice)["ok"] is True
    assert len(_tasks(db)) == 1
    db.rollback()
    db.refresh(invoice)
    assert invoice.sync_status == "synced" and len(_tasks(db)) == 1
    assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 0


def test_reconcile_restores_recovered_order_without_successful_create_log(db):
    invoice = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced", outbound_auto_requested=1)
    invoice.items.append(_stock_item())
    db.add_all([InvoiceSyncLog(invoice_id=invoice.id, action="create", success=0),
        InvoiceSyncLog(invoice_id=invoice.id, action="uncertain_bind", success=1),
        InvoiceSyncLog(invoice_id=invoice.id, action="update", success=1)])
    db.flush()
    assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 1
    assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 0
    assert len(_tasks(db)) == 1


def test_reconcile_never_treats_binding_as_complete_sync(db):
    invoice = _make_invoice(db, xiaoman_order_id="424242", sync_status="synced", outbound_auto_requested=1)
    invoice.items.append(_stock_item())
    db.add_all([InvoiceSyncLog(invoice_id=invoice.id, action="create", success=0),
        InvoiceSyncLog(invoice_id=invoice.id, action="uncertain_bind", success=1)])
    db.flush()
    assert outbound_task_service._reconcile_missing_outbound_tasks(db)["enqueued"] == 0
    assert _tasks(db) == []


def _accepted_current_update(db, monkeypatch, *, enrolled=1, enabled=True, order_type="stock"):
    from app.invoice import order_sync_execution as execution
    invoice = _make_invoice(db, order_type=order_type, xiaoman_order_id="424242",
                            outbound_auto_requested=enrolled, status="sync_uncertain",
                            sync_status="sync_uncertain")
    invoice.items.append(_stock_item(xiaoman_unique_id="111"))
    db.commit()
    rows, _, issues, _ = xiaoman_service._build_product_rows(db, invoice, None, editing=True)
    assert not issues
    attempt = SimpleNamespace(data={"action":"update"}, payload={"product_list":rows},
        key="recovered-update", actor_id=1, inventory_key=None, receipt_token=None)
    observation = {"result_class":"accepted", "provider_reference":"424242"}
    response = {"product_list":rows}
    monkeypatch.setattr(xiaoman_service, "get_settings", lambda: SimpleNamespace(OKKI_OUTBOUND_AUTO_ENABLED=enabled))
    monkeypatch.setattr(execution.inventory, "finalize_invoice_sync", lambda *args: None)
    monkeypatch.setattr(execution.invoice_link, "mark_success", lambda *args: {})
    monkeypatch.setattr(execution.invoice_link, "finish_attempt", lambda *args: None)
    return execution, invoice, attempt, observation, response


@pytest.mark.parametrize("enrolled,enabled,order_type,wanted", [
    (1, True, "stock", 1), (1, True, "production", 1),
    (0, True, "stock", 0), (1, False, "stock", 0), (1, True, "presale", 0),
])
def test_current_update_completes_original_outbound_enrollment(db, monkeypatch, enrolled, enabled, order_type, wanted):
    execution, invoice, attempt, observation, response = _accepted_current_update(
        db, monkeypatch, enrolled=enrolled, enabled=enabled, order_type=order_type)
    assert execution.apply(db, invoice, attempt, observation, response)["ok"] is True
    db.flush()
    assert len(_tasks(db)) == wanted
    assert execution.apply(db, invoice, attempt, observation, response)["ok"] is True
    db.flush()
    assert len(_tasks(db)) == wanted
    if wanted:
        assert _tasks(db)[0].order_id == "424242" and _tasks(db)[0].status == "pending"


@pytest.mark.parametrize("status", ["pending", "done", "uncertain", "running", "skipped"])
def test_current_update_preserves_existing_outbound_task(db, monkeypatch, status):
    execution, invoice, attempt, observation, response = _accepted_current_update(db, monkeypatch)
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status=status,
                            attempts=3, reason="Original task", last_error="Original evidence")
    db.add(task); db.commit()
    assert execution.apply(db, invoice, attempt, observation, response)["ok"] is True
    db.flush()
    assert len(_tasks(db)) == 1
    assert (task.status, task.attempts, task.reason, task.last_error) == (status, 3, "Original task", "Original evidence")


def test_current_update_wakes_original_stock_wait_without_new_task(db, monkeypatch):
    execution, invoice, attempt, observation, response = _accepted_current_update(db, monkeypatch)
    task = OkkiOutboundTask(invoice_id=invoice.id, order_id="424242", status="waiting_stock",
                            attempts=3, reason="Insufficient stock", last_error="Old shortage")
    db.add(task); db.commit()
    assert execution.apply(db, invoice, attempt, observation, response)["ok"] is True
    db.flush()
    assert len(_tasks(db)) == 1
    assert (task.status, task.attempts, task.reason, task.last_error) == ("pending", 0, None, None)


@pytest.mark.parametrize("failure", ["missing_rows", "inventory_finalize"])
def test_current_update_never_queues_incomplete_acceptance(db, monkeypatch, failure):
    execution, invoice, attempt, observation, response = _accepted_current_update(db, monkeypatch)
    if failure == "missing_rows":
        response = {"product_list":[]}
    else:
        def fail(*args):
            raise RuntimeError("Inventory finalization failed")
        monkeypatch.setattr(execution.inventory, "finalize_invoice_sync", fail)
    assert execution.apply(db, invoice, attempt, observation, response)["ok"] is False
    assert invoice.sync_status == "sync_uncertain" and _tasks(db) == []


def test_current_update_queue_rolls_back_with_order_finalization(db, monkeypatch):
    execution, invoice, attempt, observation, response = _accepted_current_update(db, monkeypatch)
    assert execution.apply(db, invoice, attempt, observation, response)["ok"] is True
    db.flush()
    assert len(_tasks(db)) == 1
    db.rollback(); db.refresh(invoice)
    assert invoice.sync_status == "sync_uncertain" and _tasks(db) == []



@pytest.mark.parametrize("amount", [None, "0", "0.00"])
def test_stock_zero_receipt_sync_enqueues_outbound_without_receipt(db, monkeypatch, no_reconcile, amount):
    from app.receipt import invoice_link, sync_service
    from app.receipt.models import Receipt
    from app.receipt.schemas import ReceiptDraft
    _seed_settings(db)
    _seed_binding(db)
    invoice = _make_invoice(db, order_type="stock")
    invoice.items.append(_stock_item())
    invoice_link.save_draft(db, invoice, ReceiptDraft(amount=amount), 1, new=True)
    db.commit()
    # The current executor owns arming and finishing the intent in its durable
    # attempt; callers no longer pass an independently armed legacy token.
    monkeypatch.setattr(okki_client, "push_order", _fake_push_stock_only)
    result = sync_current(db, invoice, operator_id=1)
    assert result["ok"] is True
    db.commit()
    sync_service.generate_ready(db)
    assert db.query(Receipt).count() == 0
    tasks = _tasks(db)
    assert len(tasks) == 1
    assert tasks[0].order_id == invoice.xiaoman_order_id == "424242"
    assert tasks[0].status == outbound_task_service.STATUS_PENDING
