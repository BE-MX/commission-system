"""SQLite-only state-machine regressions; external boundaries are mocked."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
import httpx
import pytest
from app.core.time import beijing_now
from app.invoice import linked_sync_service as linked, linked_outbound_service as outbound, sync_coordinator
from app.invoice import outbound_followup_service as followup
from app.invoice.models import Invoice, InvoiceItem, InvoiceLinkedSync
from app.invoice.router import _linked_result
from app.invoice import router as invoice_router
from app.receipt import remote
from app.receipt.remote import order_snapshot as read_order_snapshot


@pytest.fixture
def order(db):
    row = Invoice(invoice_no="LINKED-TEST", order_type="production", customer_id="101", customer_name="Test",
        sales_user_id=1, invoice_date=date(2026, 9, 18), total_amount=Decimal("100"), currency="USD",
        xiaoman_order_id="123", sync_status="synced")
    db.add(row); db.commit()
    return row


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*a, **kw): raise AssertionError("Unexpected network access")
    monkeypatch.setattr(remote, "read", forbidden)
    monkeypatch.setattr(remote, "order_snapshot", lambda *a: {"rows": []})


@pytest.mark.parametrize(("amount", "category", "message"), [
    ("1116.25", "amount_mismatch", "小满订单金额 1,116.25 与方舟 1,102.50 不一致"),
    (None, "readback_unavailable", "暂时无法读取小满订单或回款资料，请稍后重新核对关联单据"),
    ("receipt_index", "readback_unavailable", "暂时无法读取小满订单或回款资料，请稍后重新核对关联单据"),
    ("receipt_http", "readback_unavailable", "暂时无法读取小满订单或回款资料，请稍后重新核对关联单据"),
    ("wrong_customer", "readback_needs_review", "小满订单客户与方舟不一致，请人工核对小满原单"),
    ("wrong_currency", "readback_needs_review", "小满订单币种与方舟不一致，请人工核对小满原单"),
    ("unexpected", "readback_needs_review", "小满订单或回款资料无法核验，请管理员核对原单"),
])
def test_current_linked_receipt_shows_amount_or_read_failure(db, order, monkeypatch, amount, category, message):
    from app.invoice import linked_execution
    from app.receipt import receipt_index
    from tests.authority_helpers import seed_authority

    order.total_amount = Decimal("1102.50")
    row = operation(db, order)
    row.steps = {**row.steps, "order": {"status": "done"}, "outbound": {"status": "done"}}
    identity, invoice_id = row.id, order.id
    seed_authority(db, 1, "invoice:sync", "invoice:read", "invoice:read_all")
    def read(_db, path, params):
        assert path == "/v1/invoices/order/info" and params == {"order_id": "123"}
        if amount is None:
            raise remote.okki_client.OkkiApiError("synthetic network failure")
        if amount == "unexpected":
            raise RuntimeError("internal parser details")
        return {"order_id": "123", "company_id": "999" if amount == "wrong_customer" else "101",
                "currency": "EUR" if amount == "wrong_currency" else "USD",
                "amount": "1102.50" if amount in {"receipt_index", "receipt_http"} else amount}

    def receipt_rows(*args):
        if amount == "receipt_http":
            raise remote.okki_client.OkkiReadTemporaryError("synthetic 503")
        assert amount == "receipt_index"
        raise receipt_index.IndexNotReady("回款索引实时核验未完成")

    monkeypatch.setattr(remote, "read", read)
    monkeypatch.setattr(receipt_index, "verified_rows", receipt_rows)
    monkeypatch.setattr(remote, "order_snapshot", read_order_snapshot)
    row, invoice, user = linked_execution.run(db, invoice_id, identity, {"sub": "1"})
    step = _linked_result(row, invoice, user)["steps"]["receipt"]
    assert row.status == "manual"
    assert step == {"status": "manual", "category": category, "message": message}


def test_current_linked_receipt_names_balance_issue_only_to_authorized_reader(db, order, monkeypatch):
    from app.invoice import linked_execution
    from tests.authority_helpers import seed_authority

    row = operation(db, order)
    row.steps = {**row.steps, "order": {"status": "done"}, "outbound": {"status": "done"}}
    identity, invoice_id = row.id, order.id
    seed_authority(db, 1, "invoice:sync", "invoice:read", "invoice:read_all", "receipt:read")
    monkeypatch.setattr(remote, "order_snapshot", lambda *a: {"rows": [
        {"cash_collection_id": "999", "currency": "EUR", "amount": 1},
    ]})
    row, invoice, user = linked_execution.run(db, invoice_id, identity, {"sub": "1"})
    receipt = _linked_result(row, invoice, user)["steps"]["receipt"]
    assert receipt == {"status": "manual", "category": "receipt_balance_mismatch",
                       "message": "小满回款编号缺失、重复或币种不符，请核对原回款单"}
    assert "详细原因需回款数据权限" in _linked_result(row, invoice, {"sub": "1"})["steps"]["receipt"]["message"]


@pytest.mark.parametrize("installed", [False, True])
def test_receipt_balance_fallback_keeps_business_conflict_details(db, order, monkeypatch, installed):
    from fastapi import HTTPException
    from app.invoice import linked_execution
    from tests.authority_helpers import seed_authority

    row = operation(db, order)
    row.steps = {**row.steps, "order": {"status": "done"}, "outbound": {"status": "done"}}
    identity, invoice_id = row.id, order.id
    seed_authority(db, 1, "invoice:sync", "invoice:read", "invoice:read_all", "receipt:read")
    message = "订单已变化，请重新核验余额"

    def conflict(*args, **kwargs):
        raise HTTPException(409, message)

    monkeypatch.setattr(linked.balance, "calculate", conflict)
    if installed:
        row, order, user = linked_execution.run(db, invoice_id, identity, {"sub": "1"})
    else:
        row = linked.run(db, identity, 1)
        user = {"sub": "1", "permissions": ["receipt:read"]}
    assert row.status == "manual"
    receipt = _linked_result(row, order, user)["steps"]["receipt"]
    assert receipt == {"status": "manual", "category": "receipt_balance_mismatch", "message": message}
    assert "详细原因需回款数据权限" in _linked_result(row, order, {"sub": "1"})["steps"]["receipt"]["message"]


def test_current_linked_order_readback_failure_stops_at_failed_step(db, order, monkeypatch):
    from app.invoice import linked_execution
    from tests.authority_helpers import seed_authority

    row = operation(db, order)
    identity, invoice_id = row.id, order.id
    seed_authority(db, 1, "invoice:sync", "invoice:read", "invoice:read_all")
    results = [{"ok": False, "okki_accepted": True, "category": "amount_mismatch",
                "message": "小满附加费为 13.75，方舟预期 0.00，请核对小满附加费"}]
    monkeypatch.setattr(linked_execution.orders, "run", lambda *args, **kwargs: results.pop())
    for _ in range(2):
        row, _, _ = linked_execution.run(db, invoice_id, identity, {"sub": "1"})
        assert row.status == "uncertain"
        assert row.steps["order"] == {
            "status": "failed", "category": "amount_mismatch",
            "message": "小满附加费为 13.75，方舟预期 0.00，请核对小满附加费",
        }
        assert row.steps["outbound"]["status"] == row.steps["receipt"]["status"] == "pending"
        db.rollback()
    assert not results


@pytest.mark.parametrize("changed", [False, True])
def test_eur_linked_sync_keeps_rates_and_reports_all_readback_differences(db, order, monkeypatch, changed):
    from app.auth.models import ArkUser, ArkUserExternalBinding
    from app.core.config import get_settings
    from app.invoice import linked_execution, okki_client, service
    from app.invoice.models import XiaomanSettings
    from app.receipt import receipt_index
    from tests.authority_helpers import seed_authority

    order.currency = "EUR"
    order.status, order.sync_status = "ready", "not_synced"
    add_valid_item(db, order, remote_item_id="321")
    service._refresh_invoice_totals(order)
    row = operation(db, order)
    identity, invoice_id = row.id, order.id
    seed_authority(db, 1, "invoice:sync", "invoice:read", "invoice:read_all")
    db.get(ArkUser, 1).okki_department_id = 0
    db.add(ArkUserExternalBinding(ark_user_id=1, provider="okki", external_account_id="456",
                                  binding_status="active", is_primary=True))
    db.add(XiaomanSettings(id=1, default_order_status="1", default_currency="USD"))
    db.commit()
    monkeypatch.setattr(get_settings(), "OKKI_OUTBOUND_AUTO_ENABLED", False)
    monkeypatch.setattr(okki_client, "ensure_access_token", lambda *args, **kwargs: "isolated-token")

    original = {"order_id": "123", "company_id": "101", "currency": "EUR", "create_time": "2026-09-18 10:00:00",
                "amount": "100.00", "addition_cost_amount": 0, "exchange_rate": "788.125", "exchange_rate_usd": "114.375"}
    sent, calls = [], []

    def read_detail(path, token, *, context, params):
        assert not db.in_transaction()
        assert path == "/v1/invoices/order/info" and params == {"order_id": "123"}
        calls.append("GET")
        if not sent:
            return original
        return {**original, "product_list": sent[0]["product_list"],
                **({"amount": "101.00", "exchange_rate": "789.125", "exchange_rate_usd": "115.375"} if changed else {})}

    def post(path, token, payload, *, context):
        assert not db.in_transaction()
        assert path == "/v1/invoices/order/push"
        calls.append("POST")
        sent.append(payload)
        return {"order_id": "123", "product_list": payload["product_list"]}

    def downstream_read(_db, path, params):
        assert not db.in_transaction()
        calls.append(path)
        if path == "/v1/invoices/outbound/list":
            return {"list": [], "count": 0}
        assert path == "/v1/invoices/order/info" and params == {"order_id": "123"}
        return {**original, "product_list": sent[0]["product_list"]}

    monkeypatch.setattr(okki_client, "_get_json", read_detail)
    monkeypatch.setattr(okki_client, "_post_json", post)
    monkeypatch.setattr(remote, "read", downstream_read)
    monkeypatch.setattr(remote, "order_snapshot", read_order_snapshot)
    monkeypatch.setattr(receipt_index, "verified_rows", lambda *_: [
        {"order_id": "123", "cash_collection_id": "456", "currency": "EUR", "collect_status": 1, "amount": "25"},
    ])
    row, invoice, user = linked_execution.run(db, invoice_id, identity, {"sub": "1"})
    assert calls[:3] == ["GET", "POST", "GET"] and len(sent) == 1
    for field in ("order_id", "currency", "exchange_rate", "exchange_rate_usd"):
        assert str(sent[0][field]) == original[field]
    result = _linked_result(row, invoice, user)
    if not changed:
        assert result["steps"]["order"]["status"] == "done"
        assert "/v1/invoices/outbound/list" in calls
        assert result["steps"]["receipt"]["status"] == "done"
        assert row.steps["receipt"]["balance"]["effective_amount"] == "25"
        assert invoice.sync_status == "synced" and invoice.linked_sync_id is None
        return
    step = result["steps"]["order"]
    assert row.status == "uncertain" and step["status"] == "failed" and step["category"] == "amount_mismatch"
    assert "小满订单金额 101.00 与方舟 100.00 不一致" in step["message"]
    assert "兑人民币汇率已变为 7.89125，方舟推送的是 7.88125" in step["message"]
    assert "兑美元汇率已变为 1.15375，方舟推送的是 1.14375" in step["message"]
    assert "再回方舟确认" in step["message"]
    assert calls == ["GET", "POST", "GET"]
    assert result["steps"]["outbound"]["status"] == result["steps"]["receipt"]["status"] == "pending"


@pytest.mark.parametrize(("category", "field"), [
    ("negative_original_addition", "附加费"),
    ("invalid_original_exchange_rate", "汇率"),
])
def test_linked_preflight_block_uses_manual_end_without_resending(db, order, monkeypatch, category, field):
    from app.invoice import linked_execution
    from tests.authority_helpers import seed_authority

    row = operation(db, order)
    identity, invoice_id = row.id, order.id
    seed_authority(db, 1, "invoice:sync", "invoice:read", "invoice:read_all", "invoice:admin")
    message = f"小满原单{field}异常，请人工核对后处理"
    results = [{"ok": False, "category": category, "message": message}]
    monkeypatch.setattr(linked_execution.orders, "run", lambda *args, **kwargs: results.pop())
    for _ in range(2):
        row, invoice, _ = linked_execution.run(db, invoice_id, identity, {"sub": "1"})
        assert row.status == "uncertain" and invoice.sync_status == "synced"
        assert row.steps["order"] == {"status": "manual", "category": category, "message": message}
        assert row.steps["outbound"]["status"] == row.steps["receipt"]["status"] == "pending"
        db.rollback()
    row = linked.resolve_manually(db, identity, 1, f"已在小满核对原单{field}并记录")
    assert row.status == "manual" and not db.get(Invoice, invoice_id).linked_sync_id
    assert not results


def operation(db, order, status="pending"):
    row = InvoiceLinkedSync(id="linked-test", invoice_id=order.id, request_key="request-test", request_hash="a"*64,
        created_by=1, status=status, before=linked.snapshot(order), after=linked.snapshot(order),
        steps={key: {"status": "pending"} for key in ("order", "outbound", "receipt")})
    order.linked_sync_id = row.id
    db.add(row); db.commit()
    return row


def add_valid_item(db, order, *, remote_item_id=None):
    db.add(InvoiceItem(invoice_id=order.id, sort_order=1, product_kind="hair", item_type="stock",
        product_id=1, sku_id=1, product_name="Product", product_display="Product", net_weight_grams="20g",
        color="1", length="20", quantity=1, price_per_piece=Decimal("100"), total_price=Decimal("100"),
        xiaoman_unique_id=remote_item_id))
    db.commit()


def test_active_task_read_follows_document_pointer_instead_of_newer_history(db, order):
    active = operation(db, order)
    newer = InvoiceLinkedSync(id='newer-history', invoice_id=order.id, request_key='newer-request',
        request_hash='b'*64, created_by=1, status='done', before=active.before, after=active.after,
        steps=active.steps, created_at=beijing_now()+timedelta(seconds=1))
    db.add(newer); db.commit()
    assert linked.current(db, order).id == active.id
    order.linked_sync_id = None; db.commit()
    assert linked.current(db, order).id == newer.id


def test_active_task_read_rejects_missing_or_cross_order_pointer(db, order):
    order.linked_sync_id = 'missing'; db.commit()
    with pytest.raises(ValueError, match='关联同步记录'):
        linked.current(db, order)
    row = operation(db, order)
    row.invoice_id = order.id + 1
    db.commit()
    with pytest.raises(ValueError, match='关联同步记录'):
        linked.current(db, order)


def test_ordinary_push_classifies_active_task_before_sending(db, order):
    from app.invoice import order_sync_execution as execution
    from app.invoice import deleted_outbound_recovery
    from unittest.mock import Mock
    from fastapi import HTTPException
    operation(db, order)
    def blocked(*args):
        linked.ensure_idle(order)
    from unittest.mock import patch
    # This unit exercises prepare's exception classification with a mock session;
    # real deletion preflight/authority is covered by test_deleted_outbound_recovery.
    with patch.object(execution, 'prepare', blocked), patch.object(deleted_outbound_recovery, 'before_sync'):
        with pytest.raises(HTTPException) as error:
            execution._run_order(Mock(), order.id, {'id': 1})
    assert error.value.status_code == 409
    assert error.value.headers['X-Ark-Linked-Sync'] == 'pending'
    assert '关联同步' in error.value.detail


def successful_reads(monkeypatch):
    monkeypatch.setattr(remote, "read", lambda *a: {})
    monkeypatch.setattr(outbound, "summarize", lambda *a: {"status": "manual", "message": "Preserved shipped records"})


def test_plain_invoice_sync_returns_outbound_followup_separately(db, order, monkeypatch):
    # The router delegates to the current executor; only its durable steps are
    # stubbed so the test isolates the outbound follow-up merge into the result.
    import json
    from app.invoice import edit_authority, order_sync_execution as execution
    user = {'sub': '1', 'permissions': ['invoice:sync']}
    attempt = SimpleNamespace(payload={'product_list': []}, data={})
    monkeypatch.setattr(execution, 'prepare', lambda *a: (None, attempt.payload))
    monkeypatch.setattr(execution, 'token', lambda *a, **kw: 'synthetic')
    monkeypatch.setattr(execution, 'claim', lambda *a: (attempt, None))
    monkeypatch.setattr(execution, 'send', lambda *a, **kw: ({'result_class': 'accepted', 'provider_reference': '1'}, {}))
    monkeypatch.setattr(execution, 'read_accepted_order', lambda *a, **kw: ({}, None))
    monkeypatch.setattr(execution, 'persist', lambda *a, **kw: {'ok': True, 'message': '已同步到小满'})
    monkeypatch.setattr(execution, 'response', lambda *a: a[-1])
    monkeypatch.setattr(edit_authority, 'prepare_recovery', lambda *a, **kw: (order, user))
    seen = []
    def followup_run(db_, reference, actor, **kw):
        seen.append((reference.id, actor, kw))
        return {'status': 'pending', 'message': '缺货核查已排队'}
    monkeypatch.setattr(followup, 'safely_run', followup_run)
    response = execution.run(db, order.id, user)
    assert response['ok'] is True
    assert response['outbound_sync']['status'] == 'pending'
    assert seen == [(order.id, user, {'force_authority': True})]


def test_linked_invoice_sync_stores_outbound_followup_result(db, order, monkeypatch):
    row = operation(db, order, 'manual')
    order.linked_sync_id = None
    row.steps = {key: {'status': 'done'} for key in ('order', 'receipt')}
    row.steps = {**row.steps, 'outbound': {'status': 'manual', 'message': '旧出库资料'}}
    db.commit()
    # Entry authorization now returns (invoice, live user, installed); this test
    # exercises the followup merge, so the stub keeps the legacy executor path.
    user = {'sub': '1', 'permissions': ['invoice:sync']}
    monkeypatch.setattr(invoice_router, '_linked_scope', lambda *a, **kw: (order, user, False))
    monkeypatch.setattr(linked, 'run', lambda *a, **kw: row)
    monkeypatch.setattr(followup, 'safely_run', lambda *a: {'status': 'done', 'message': '出库已更新'})
    response = invoice_router.run_linked(order.id, row.id, False, db, user)
    assert response['data']['status'] == 'done'
    assert row.steps['outbound']['message'] == '出库已更新'


def test_linked_receipt_read_failure_does_not_hold_outbound_followup(db, order, monkeypatch):
    row = operation(db, order)
    monkeypatch.setattr(sync_coordinator, 'synchronize', lambda *a, **kw: {'ok': True})
    user = {'sub': '1', 'permissions': ['invoice:sync']}
    monkeypatch.setattr(invoice_router, '_linked_scope', lambda *a, **kw: (order, user, False))
    monkeypatch.setattr(linked.balance, 'calculate', lambda *a: (_ for _ in ()).throw(ValueError('回款暂不可用')))
    monkeypatch.setattr(followup, 'safely_run', lambda *a: {'status': 'done', 'message': '出库已更新'})
    result = invoice_router.run_linked(order.id, row.id, False, db, user)
    assert result['data']['steps']['order']['status'] == 'done'
    assert result['data']['steps']['outbound']['status'] == 'done'
    assert result['data']['steps']['receipt']['status'] == 'manual'
    assert order.linked_sync_id is None


def test_retry_reads_never_posts_order_again(db, order, monkeypatch):
    row = operation(db, order)
    calls = []
    monkeypatch.setattr(sync_coordinator, "synchronize", lambda *a, **kw: calls.append(1) or {"ok": True})
    assert linked.run(db, row.id, 1).status == "manual"
    assert row.steps["order"]["status"] == "done"
    successful_reads(monkeypatch)
    assert linked.run(db, row.id, 1, recheck=True).status == "manual"
    assert calls == [1] and order.linked_sync_id is None


def test_before_send_retryable_accepted_failure_frozen(db, order, monkeypatch):
    row = operation(db, order)
    def reject(*a, **kw): raise sync_coordinator.BeforeSendError(409, "库存不足")
    monkeypatch.setattr(sync_coordinator, "synchronize", reject)
    assert linked.run(db, row.id, 1).status == "failed"
    monkeypatch.setattr(sync_coordinator, "synchronize", lambda *a, **kw: {"ok": False, "okki_accepted": True})
    assert linked.run(db, row.id, 1).status == "uncertain"
    monkeypatch.setattr(sync_coordinator, "synchronize", lambda *a, **kw: pytest.fail("Must not replay"))
    assert linked.run(db, row.id, 1).status == "uncertain"
    with pytest.raises(ValueError): linked.close_failed(db, row.id)


def test_expired_lease_rejects_stale_completion(db, order):
    row = operation(db, order, "running")
    row.run_token = "old"; row.lease_until = beijing_now() - timedelta(seconds=1); db.commit()
    assert linked.expire(db, row.id).status == "uncertain"
    with pytest.raises(ValueError): linked._save_step(db, row.id, "old", "order", {"status": "done"})
    assert order.linked_sync_id == row.id


def test_manual_resolution_does_not_claim_success(db, order):
    row = operation(db, order, "uncertain")
    result = linked.resolve_manually(db, row.id, 8, "已人工核对原单，保留现有业务结果")
    assert result.status == "manual" and result.steps["order"]["status"] == "pending"
    assert result.steps["resolution"]["operator_id"] == 8 and order.linked_sync_id is None
    with pytest.raises(ValueError): linked.run(db, row.id, 1, recheck=True)


@pytest.mark.parametrize("effective,overpaid", [("120", "20"), ("80", "0")])
def test_pending_amount_is_not_refund(db, order, monkeypatch, effective, overpaid):
    row = operation(db, order)
    monkeypatch.setattr(sync_coordinator, "synchronize", lambda *a, **kw: {"ok": True})
    successful_reads(monkeypatch)
    monkeypatch.setattr(linked.balance, "calculate", lambda *a: {"effective_amount": effective,
        "registered_amount": "120", "remaining_amount": "-20", "total_amount": "100"})
    result = linked.run(db, row.id, 1)
    assert result.steps["receipt"]["overpaid_amount"] == overpaid
    assert result.steps["receipt"]["status"] == "manual"


def test_financial_result_requires_action_and_data_scope(db, order):
    row = operation(db, order)
    row.steps = {**row.steps, "receipt": {"status": "done", "balance": {"amount": "120"}}}
    for user in [{"sub": "1", "permissions": []}, {"sub": "2", "permissions": ["receipt:read"]},
                 {"sub": "2", "permissions": ["receipt:read_all"]}]:
        assert "balance" not in _linked_result(row, order, user)["steps"]["receipt"]
    assert "balance" in _linked_result(row, order, {"sub": "2", "permissions": ["receipt:read_all", "receipt:read"]})["steps"]["receipt"]


def test_same_second_edit_changes_version(db, order):
    old_time, version = order.updated_at, linked.edit_version(order)
    order.remark = "another editor"; order.updated_at = old_time
    assert linked.edit_version(order) != version
    body = SimpleNamespace(request_key="fresh-key", expected_version=version, invoice=SimpleNamespace(alibaba_order_no=None), model_dump_json=lambda **kwargs: "{}")
    with pytest.raises(ValueError, match="他人修改"): linked.create(db, order, body, 1)


def test_create_idempotency(db, order, monkeypatch):
    add_valid_item(db, order)
    monkeypatch.setattr(linked.service, "update_invoice", lambda *a, **kw: None)
    body = SimpleNamespace(request_key="fresh-key", expected_version=linked.edit_version(order), invoice=SimpleNamespace(alibaba_order_no=None, customer_id=order.customer_id, currency=order.currency, order_type=order.order_type), model_dump_json=lambda **kwargs: "{}")
    first = linked.create(db, order, body, 1); db.commit()
    assert linked.create(db, order, body, 1).id == first.id
    body.model_dump_json = lambda **kwargs: '{"changed":true}'
    with pytest.raises(ValueError): linked.create(db, order, body, 1)
    with pytest.raises(ValueError): linked.ensure_idle(order)


def test_saved_linked_snapshot_matches_reloaded_decimal_values(db, order, monkeypatch):
    add_valid_item(db, order)
    def update(_db, invoice, _body, _actor, **_kwargs):
        invoice.surcharge_amount = Decimal("19.6")
        invoice.total_amount = Decimal("119.6")
        _db.flush()

    monkeypatch.setattr(linked.service, "update_invoice", update)
    body = SimpleNamespace(request_key="decimal-key", expected_version=linked.edit_version(order),
        invoice=SimpleNamespace(customer_id=order.customer_id, currency=order.currency,
                                order_type=order.order_type, alibaba_order_no=None), model_dump_json=lambda **kwargs: "{}")
    task = linked.create(db, order, body, 1)
    db.commit()
    db.expire_all()

    saved = linked.service.get_invoice(db, order.id)
    assert linked.snapshot(saved) == task.after


def test_outbound_incomplete_page_is_not_absence(monkeypatch):
    monkeypatch.setattr(remote, "read", lambda *a: {"list": [], "count": 2})
    with pytest.raises(ValueError): outbound.find_related(None, {"order_id": "123", "create_time": "2026-09-18"})


def test_outbound_scan_does_not_hide_cross_customer_order_link(monkeypatch):
    calls = []
    rows = [
        {"outbound_invoice_id": 1, "company_info": {"id": "99"}},
        {"outbound_invoice_id": 2, "company_info": {"id": "10"}},
        {"outbound_invoice_id": 3},
    ]
    def read(_db, path, params):
        if path.endswith("/list"):
            return {"list": rows, "count": 3}
        identity = str(params["outbound_invoice_id"])
        calls.append(identity)
        return {"outbound_invoice_id": identity, "record_list": [
            {"order_id": "456" if identity == "3" else "123"}]}
    monkeypatch.setattr(remote, "read", read)
    monkeypatch.setattr(outbound, "_read_details", lambda db, identities: [
        read(db, "/v1/invoices/outbound/info", {"outbound_invoice_id": identity})
        for identity in identities])

    found = outbound.find_related(None, {"order_id": "123", "company_id": "10",
                                         "create_time": "2026-09-18 10:00:00"})
    assert [str(row["outbound_invoice_id"]) for row in found] == ["1", "2"]
    assert calls == ["1", "2", "3"]


def test_outbound_parallel_details_read_every_id_and_fail_closed(monkeypatch):
    monkeypatch.setattr(outbound.okki_client, "ensure_access_token", lambda _: "test-token")
    calls = []
    clients = []
    def get(_path, _token, *, context, params, client=None):
        identity = params["outbound_invoice_id"]
        calls.append(identity)
        clients.append(client)
        if identity == "2" and calls.count(identity) == 1:
            raise outbound.okki_client.OkkiApiError("connection closed") from httpx.RemoteProtocolError("connection closed")
        return {"outbound_invoice_id": identity, "record_list": []}
    monkeypatch.setattr(outbound.okki_client, "_get_json", get)
    rows = outbound._read_details(None, ["1", "2", "3"])
    assert [row["outbound_invoice_id"] for row in rows] == ["1", "2", "3"]
    assert sorted(calls) == ["1", "2", "2", "3"]
    assert clients[0] is not None and all(client is clients[0] for client in clients)
    assert clients[0].is_closed

    def disconnected(*_args, client, **_kwargs):
        clients.append(client)
        raise outbound.okki_client.OkkiApiError("connection closed") from httpx.RemoteProtocolError("connection closed")

    clients.clear()
    monkeypatch.setattr(outbound.okki_client, "_get_json", disconnected)
    with pytest.raises(outbound.okki_client.OkkiApiError, match="connection closed"):
        outbound._read_details(None, ["1"])
    assert len(clients) == 2 and clients[0] is clients[1] and clients[0].is_closed

    monkeypatch.setattr(outbound.okki_client, "_get_json", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(remote, "read", lambda *_args: (_ for _ in ()).throw(ValueError("auth failed")))
    with pytest.raises(ValueError, match="auth failed"):
        outbound._read_details(None, ["1"])


def test_shipped_outbound_only_reports_difference(db, order, monkeypatch):
    monkeypatch.setattr(outbound, "find_related", lambda *a: [{"outbound_invoice_id": 9, "status": 2,
        "record_list": [{"order_id": "123", "product_id": 1, "sku_id": 2, "outbound_count": "3"}]}])
    result = outbound.summarize(db, order, {"order_id": "123"})
    assert result["status"] == "manual" and result["differences"][0]["difference"] == "-3"

def test_old_runner_cannot_send_after_manual_resolution(db, order):
    row = operation(db, order, "running")
    row.run_token = "old"; row.lease_until = beijing_now() - timedelta(seconds=1); db.commit()
    linked.expire(db, row.id)
    linked.resolve_manually(db, row.id, 8, "已人工核对各关联单据，结束原任务")
    order.remark = "new version"; db.commit()
    with pytest.raises(linked.LostExecution): linked.ensure_running(db, order, row.id, "old")
    assert order.remark == "new version"


def test_fence_checked_after_auth_refresh(monkeypatch):
    from app.invoice import legacy_sending, okki_client
    calls = []
    session = SimpleNamespace(commit=lambda: None)  # push_order commits only the credential cache.
    monkeypatch.setattr(okki_client, "ensure_access_token", lambda *a, **kw: "token")
    # The durable executor's provider POST: an auth rejection returns None.
    monkeypatch.setattr(legacy_sending, "invoke", lambda *a, **kw: calls.append("post") or None)
    def fence():
        if calls: raise linked.LostExecution("expired")
    with pytest.raises(linked.LostExecution): okki_client.push_order(session, {}, before_send=fence)
    assert calls == ["post"]

def test_migration_preserves_history_on_restart():
    import importlib.util
    from pathlib import Path
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    path = Path(__file__).resolve().parents[1] / "alembic/versions/158_invoice_linked_sync.py"
    spec = importlib.util.spec_from_file_location("linked_migration", path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE ark_invoices (id BIGINT PRIMARY KEY)"))
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()
        conn.execute(sa.text("INSERT INTO ark_invoice_linked_syncs VALUES ('x', 1, 'key', 'hash', 'manual', '{}', '{}', '{}', NULL, NULL, 1, '2026-09-18 00:00:00', '2026-09-18 00:00:00')"))
        module.upgrade()
        assert conn.execute(sa.text("SELECT COUNT(*) FROM ark_invoice_linked_syncs")).scalar() == 1
        assert {c['name'] for c in sa.inspect(conn).get_columns('ark_invoice_linked_syncs')} == set(InvoiceLinkedSync.__table__.columns.keys())
        with pytest.raises(RuntimeError): module.downgrade()
    engine.dispose()


@pytest.mark.parametrize("clock", ["2026-09-17T23:59:59", "2026-09-18T00:00:01"])
def test_lease_uses_beijing_clock_across_midnight(db, order, monkeypatch, clock):
    from datetime import datetime
    now = datetime.fromisoformat(clock)
    monkeypatch.setattr(linked, "beijing_now", lambda: now)
    row = operation(db, order, "running")
    row.run_token = 'current'; row.lease_until = now + timedelta(minutes=30); db.commit()
    linked.ensure_running(db, order, row.id, 'current')
    monkeypatch.setattr(linked, "beijing_now", lambda: now + timedelta(minutes=31))
    with pytest.raises(linked.LostExecution): linked.ensure_running(db, order, row.id, 'current')

def test_fence_preserves_unflushed_success_with_production_autoflush(db, order):
    db.autoflush = False
    order.sync_status = 'synced'; order.synced_at = beijing_now()
    stamp = order.synced_at
    linked.ensure_running(db, order)
    assert order.synced_at == stamp
    db.commit(); db.refresh(order)
    assert order.sync_status == 'synced' and order.synced_at == stamp

def test_coordinator_persists_success_with_autoflush_disabled(db, order, monkeypatch):
    db.autoflush = False
    row = operation(db, order, 'running')
    row.run_token = 'current'; row.lease_until = beijing_now() + timedelta(minutes=30); db.commit()
    def accepted(db, invoice, **kwargs):
        invoice.sync_status = 'synced'; invoice.status = 'synced'; invoice.synced_at = beijing_now()
        return {'ok': True}
    monkeypatch.setattr(sync_coordinator.xiaoman_service, 'sync_invoice', accepted)
    result = sync_coordinator.synchronize(db, order, 1, linked_id=row.id, linked_token='current')
    db.refresh(order)
    assert result['ok'] and order.sync_status == 'synced' and order.synced_at is not None


def test_old_runner_cannot_prepare_inventory_after_arm_commit(db, order, monkeypatch):
    from app.receipt import invoice_link
    row = operation(db, order, 'running')
    row.run_token = 'current'; row.lease_until = beijing_now() + timedelta(minutes=30); db.commit()
    def interrupted_arm(*a):
        row.lease_until = beijing_now() - timedelta(seconds=1); db.commit()
        linked.expire(db, row.id)
        linked.resolve_manually(db, row.id, 8, '管理员核对后结束，防止旧任务继续')
        return 'old-attempt'
    monkeypatch.setattr(invoice_link, 'arm', interrupted_arm)
    monkeypatch.setattr(sync_coordinator.semifinished_invoice_service, 'prepare_invoice_sync', lambda *a: pytest.fail('Old worker must not reserve'))
    with pytest.raises(linked.LostExecution):
        sync_coordinator.synchronize(db, order, 1, linked_id=row.id, linked_token='current')
