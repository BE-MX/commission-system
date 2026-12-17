"""HTTP boundary tests: no real OKKI credentials or network requests."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from app.core.time import beijing_now
from app.invoice import okki_client
from app.receipt import remote, sync_service
from app.receipt.models import Receipt
from tests.test_commerce_legacy_transition_sending import ready, ticket


@pytest.fixture
def payload_row():
    return SimpleNamespace(xiaoman_order_id="2001", amount=Decimal("123.45"), currency="USD",
        collection_date=date(2026, 9, 17), payment_type="T/T", bank_charge=Decimal("2.34"),
        receipt_no="HK-TEST-ONLY", remark="test")


@pytest.fixture(autouse=True)
def fake_auth(monkeypatch):
    monkeypatch.setattr(okki_client, "ensure_access_token", lambda *a, **k: "test-only-not-a-real-token")
    monkeypatch.setattr(okki_client, "_base_url", lambda: "https://test.invalid")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: pytest.fail("unexpected GET"))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("unexpected POST"))


def prepare(monkeypatch, fields=None):
    def get(url, **kwargs):
        data = ["T/T"] if url.endswith("/types") else (fields or [])
        return httpx.Response(200, json={"code": 200, "data": data})
    monkeypatch.setattr(httpx, "get", get)


@pytest.mark.parametrize("persistent", [False, True])
def test_receipt_get_retries_network_timeout_only_once(monkeypatch, persistent):
    calls = []
    def get(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1 or persistent:
            raise httpx.ReadTimeout("test timeout")
        return httpx.Response(200, json={"code": 200, "data": ["T/T"]})
    monkeypatch.setattr(httpx, "get", get)
    if persistent:
        with pytest.raises(okki_client.OkkiApiError): remote.receipt_types(None)
    else:
        assert remote.receipt_types(None) == ["T/T"]
    assert len(calls) == 2


def test_real_helper_unwraps_types_fields_and_preserves_rate(db, ready, monkeypatch, payload_row):
    prepare(monkeypatch, [{"id": "exchange_rate_usd", "require": 1}])
    calls = []
    def post(url, **kwargs):
        calls.append(kwargs["json"])
        return httpx.Response(200, json={"code": 200, "data": {"cash_collection_id": 700, "cash_collection_no": "HK700"}})
    monkeypatch.setattr(httpx, "post", post)
    fence = []
    def before(payload):
        fence.append(True)
        return ticket(db, ready, 'receipt-helper-rate', payload)
    result = remote.push(db, payload_row, {"exchange_rate": 725}, before)
    assert result["cash_collection_id"] == 700 and fence == [True]
    assert calls[0]["amount"] == calls[0]["real_amount"] == "121.11"
    assert all(calls[0][key] == "0" for key in ("bank_charge", "bank_charge_rmb", "bank_charge_usd"))
    assert calls[0]["exchange_rate"] == "725" and calls[0]["collect_status"] == 1
    assert "file_list" not in calls[0] and "exchange_rate_usd" not in calls[0]


@pytest.mark.parametrize("response", [httpx.Response(500, json={"message": "test"}),
    httpx.Response(200, text="not-json"), httpx.Response(200, json={"code": 200, "data": {}})])
def test_ambiguous_http_result_never_becomes_retryable(db, ready, monkeypatch, payload_row, response):
    prepare(monkeypatch)
    calls = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(1) or response)
    with pytest.raises(okki_client.OkkiOutcomeUncertainError):
        remote.push(db, payload_row, {"exchange_rate": 725}, lambda payload: ticket(db, ready, 'receipt-helper-unknown', payload))
    assert calls == [1]


def test_fence_after_all_read_preparation_prevents_post(db, monkeypatch, payload_row):
    prepare(monkeypatch)
    def lost(payload):
        raise ValueError("lease lost")
    with pytest.raises(ValueError, match="lease lost"):
        remote.push(db, payload_row, {"exchange_rate": 725}, lost)


def test_custom_required_field_blocks_before_post(db, monkeypatch, payload_row):
    prepare(monkeypatch, [{"id": "1234", "name": "收款账号", "require": 1}])
    with pytest.raises(ValueError, match="收款账号"):
        remote.push(db, payload_row, {"exchange_rate": 725}, lambda payload: pytest.fail('must reject missing bank field before claiming'))


@pytest.mark.parametrize('callback', [None, lambda payload: None])
def test_detached_receipt_helper_cannot_post_without_persistent_executor(monkeypatch, payload_row, callback):
    with pytest.raises(ValueError, match='持久办理权'):
        remote.push(None, payload_row, {'exchange_rate':725}, callback)


def test_unassociated_remote_receipt_does_not_block_other_orders(monkeypatch):
    rows = [{"cash_collection_id": "1", "order_id": 0, "update_time": "2026-06-06 00:00:00"},
            {"cash_collection_id": "2", "order_id": 2001, "amount": 500, "update_time": "2026-06-06 00:00:00"}]
    monkeypatch.setattr(remote, "read", window_reader(rows))
    assert remote._window_order_receipts(None, "2001")[0]["cash_collection_id"] == "2"


def window_rows():
    return ([{"cash_collection_id": str(i), "order_id": "2001", "update_time": "2026-06-06 00:00:00"} for i in range(99)]
            + [{"cash_collection_id": "tie" + str(i), "order_id": "2001", "update_time": "2026-06-05 21:42:14"} for i in range(2)]
            + [{"cash_collection_id": "old", "order_id": "other", "update_time": "2026-06-04 00:00:00"}])


def window_reader(rows, mutation=None):
    def read(db, path, params):
        filtered = [r for r in rows if "start_time" not in params or params["start_time"] <= r["update_time"] <= params["end_time"]]
        result = {"list": filtered[:int(params["count"])], "totalItem": len(filtered)}
        return mutation(params, result) if mutation else result
    return read


def test_time_window_recovers_entire_tied_boundary_without_using_bad_pages(monkeypatch):
    rows = window_rows()
    monkeypatch.setattr(remote, "read", window_reader(rows))
    result = remote._window_order_receipts(None, "2001")
    assert {r["cash_collection_id"] for r in result} == {r["cash_collection_id"] for r in rows if r["order_id"] == "2001"}
    assert len(result) == 101


def test_large_window_reuses_client_for_tied_boundary_and_both_delta_reads(monkeypatch):
    monkeypatch.setattr(remote, "beijing_now", lambda: datetime(2026, 6, 7, 10))
    page_size = 2000
    latest, boundary = "2026-06-07 10:00:00", "2026-06-07 09:59:00"
    rows = [{"cash_collection_id": str(i), "order_id": "2001",
             "update_time": latest if i < page_size - 1 else boundary} for i in range(2 * page_size - 1)]
    rows.append({"cash_collection_id": "old", "order_id": "other", "update_time": "2026-06-06 00:00:00"})
    read = window_reader(rows)
    windows = []

    def respond(request):
        params = request.url.params
        assert request.url.path == "/v1/invoices/receipt/list"
        assert (params["count"], params["start_index"], params["removed"]) == (str(page_size), "1", "0")
        windows.append((params.get("start_time"), params.get("end_time")))
        data = read(None, request.url.path, params)
        return httpx.Response(200, json={"code": 200, "data": data})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result = remote._window_order_receipts(None, "2001", page_size=page_size, client=client)
        assert not client.is_closed
    assert {r["cash_collection_id"] for r in result} == {str(i) for i in range(2 * page_size - 1)}
    assert windows.count((boundary, boundary)) == 1
    assert windows.count((boundary, latest)) == 2
    assert windows.count((boundary, "2026-06-07 09:59:30")) == 2
    assert windows.count(("2026-06-07 09:59:31", latest)) == 2
    assert windows[-1] == (None, None)


def test_large_window_rejects_silently_truncated_page(monkeypatch):
    def read(db, path, params):
        assert params["count"] == 500
        return {"list": window_rows()[:100], "totalItem": 102}

    monkeypatch.setattr(remote, "read", read)
    with pytest.raises(ValueError, match="条数不完整"):
        remote._window_order_receipts(None, "2001", page_size=500)


@pytest.mark.parametrize("problem", ["missing_boundary", "duplicate_boundary", "moved_row", "changed_total"])
def test_time_window_rejects_incomplete_or_changed_boundaries(monkeypatch, problem):
    def mutate(params, result):
        if params.get("start_time") == "2026-06-05 21:42:14":
            if problem == "missing_boundary": result["list"] = result["list"][:1]
            if problem == "duplicate_boundary": result["list"] = [result["list"][0]] * 2
            if problem == "moved_row": result["list"] = [{**r, "update_time": "2026-06-06 00:00:00"} for r in result["list"]]
        if problem == "changed_total" and params.get("end_time") == "2026-06-05 21:42:13": result["totalItem"] += 1
        return result
    monkeypatch.setattr(remote, "read", window_reader(window_rows(), mutate))
    with pytest.raises(ValueError): remote._window_order_receipts(None, "2001")


@pytest.mark.parametrize("options, limit", [({}, 100), ({"page_size": 500}, 500)])
def test_time_window_rejects_more_than_one_page_in_one_second(monkeypatch, options, limit):
    rows = [{"cash_collection_id": str(i), "order_id": "2001", "update_time": "2026-06-05 21:42:14"} for i in range(limit + 1)]
    monkeypatch.setattr(remote, "read", window_reader(rows))
    with pytest.raises(ValueError, match="同秒"):
        remote._window_order_receipts(None, "2001", **options)


@pytest.mark.parametrize("root", ["unfiltered", "frozen"])
def test_time_window_rejects_final_root_total_change(monkeypatch, root):
    calls = {}
    def mutate(params, result):
        key = (params.get("start_time"), params.get("end_time"))
        calls[key] = calls.get(key, 0) + 1
        selected = key == (None, None) if root == "unfiltered" else key[0] == "1970-01-01 00:00:00"
        if selected and calls[key] == (1 if root == "unfiltered" else 3):
            result["totalItem"] += 1
        return result
    monkeypatch.setattr(remote, "read", window_reader(window_rows(), mutate))
    with pytest.raises(ValueError, match="变化"):
        remote._window_order_receipts(None, "2001")


def test_worker_does_not_post_after_lease_expires_during_read(db, monkeypatch):
    from app.invoice.models import Invoice
    from app.receipt import attachments
    from tests.authority_helpers import seed_authority
    seed_authority(db, 1, 'receipt:write')
    invoice = Invoice(invoice_no="LEASE-TEST", order_type="production", customer_id="101", customer_name="Test",
        invoice_date=date(2026, 9, 17), currency="USD", total_amount=500, xiaoman_order_id="2001", sync_status="synced",
        sales_user_id=1, created_by=1)
    db.add(invoice); db.flush()
    row = Receipt(receipt_no="HK-LEASE", invoice_id=invoice.id, source="manual", request_key="lease-test-key",
        request_hash="test", amount=100, currency="USD", collection_date=date(2026, 9, 17), payment_type="T/T",
        attachment_ids=["test-proof"], customer_id="101", xiaoman_order_id="2001", created_by=1)
    db.add(row); db.commit()
    def slow_read(db, invoice):
        row.lease_until = beijing_now() - timedelta(seconds=1)
        db.commit()
        sync_service.recover_expired(db)
        return {"rows": [], "exchange_rate": 725}
    monkeypatch.setattr(remote, "order_snapshot", slow_read)
    monkeypatch.setattr(attachments, "bind", lambda *a: [])
    prepare(monkeypatch)
    sync_service.deliver(db, row.id); db.refresh(row)
    assert row.sync_status == "failed" and row.xiaoman_receipt_id is None
    assert row.send_phase == "preparing" and row.recovery_kind == "prepare_retry"


@pytest.mark.parametrize("kind", ["unrelated", "target", "moved"])
def test_window_merges_changes_after_frozen_baseline(monkeypatch, kind):
    from datetime import datetime
    rows = window_rows()
    added = {"cash_collection_id": "new", "order_id": "2001" if kind == "target" else "other",
             "update_time": "2026-06-07 10:00:10", "amount": "5.00"}
    changed = False
    def read(db, path, params):
        nonlocal changed
        result = window_reader(rows)(db, path, params)
        if params.get("end_time") == "2026-06-05 21:42:13" and not changed:
            changed = True
            if kind == "moved":
                rows[0] = {**rows[0], "order_id": "other", "update_time": "2026-06-07 10:00:10"}
            else:
                rows.append(added)
        return result
    clock = iter([datetime(2026, 6, 7, 10), datetime(2026, 6, 7, 10, 1)])
    monkeypatch.setattr(remote, "beijing_now", lambda: next(clock))
    monkeypatch.setattr(remote, "read", read)
    if kind == "moved":
        with pytest.raises(ValueError): remote._window_order_receipts(None, "2001")
    else:
        result = remote._window_order_receipts(None, "2001")
        assert len(result) == (102 if kind == "target" else 101)
        assert any(r["cash_collection_id"] == "new" for r in result) == (kind == "target")


@pytest.mark.parametrize("kind", ["out", "in", "amount"])
def test_window_delta_replaces_existing_id_after_baseline_verified(monkeypatch, kind):
    from datetime import datetime
    rows = window_rows()
    roots = 0
    def read(db, path, params):
        nonlocal roots
        result = window_reader(rows)(db, path, params)
        if params.get("start_time") == "1970-01-01 00:00:00" and params.get("end_time") == "2026-06-07 10:00:00":
            roots += 1
            if roots == 3:
                index = -1 if kind == "in" else 0
                rows[index] = {**rows[index], "order_id": "other" if kind == "out" else "2001",
                               "amount": "9.00", "update_time": "2026-06-07 10:00:10"}
        return result
    clock = iter([datetime(2026,6,7,10), datetime(2026,6,7,10,1)])
    monkeypatch.setattr(remote, "beijing_now", lambda: next(clock))
    monkeypatch.setattr(remote, "read", read)
    result = remote._window_order_receipts(None, "2001")
    assert len(result) == {"out": 100, "in": 102, "amount": 101}[kind]
    if kind == "amount": assert next(r for r in result if r["cash_collection_id"] == "0")["amount"] == "9.00"


@pytest.mark.parametrize("kind", ["duplicate", "missing", "overflow", "changed", "out_of_range"])
def test_window_delta_rejects_unverified_results(monkeypatch, kind):
    from datetime import datetime
    rows = window_rows()
    calls = 0
    def read(db,path,params):
        nonlocal calls
        if params.get("start_time") == "2026-06-07 09:59:00":
            calls += 1
            row = {"cash_collection_id": "new", "order_id": "2001", "update_time": "2026-06-07 10:00:10"}
            if kind == "duplicate":return {"list": [row,row], "totalItem": 2}
            if kind == "missing":return {"list": [], "totalItem": 1}
            if kind == "overflow":return {"list": [dict(row,cash_collection_id=str(i)) for i in range(100)], "totalItem": 101}
            if kind == "changed":return {"list": [dict(row,amount=str(calls))], "totalItem": 1}
            return {"list": [dict(row,update_time="2026-06-07 11:00:00")], "totalItem": 1}
        return window_reader(rows)(db,path,params)
    clock=iter([datetime(2026,6,7,10),datetime(2026,6,7,10,1)])
    monkeypatch.setattr(remote,"beijing_now",lambda:next(clock))
    monkeypatch.setattr(remote,"read",read)
    with pytest.raises(ValueError):remote._window_order_receipts(None,"2001")


@pytest.mark.parametrize("kind", ["increase", "move"])
def test_window_rejects_same_count_update_after_delta_upper(monkeypatch, kind):
    from datetime import datetime
    rows = window_rows()
    def read(db,path,params):
        if "start_time" not in params:
            index = 0 if kind == "increase" else -1
            rows[index] = {**rows[index], "order_id": "2001", "amount": "50.00", "update_time": "2026-06-07 10:01:01"}
            rows.sort(key=lambda r:r["update_time"],reverse=True)
        return window_reader(rows)(db,path,params)
    clock=iter([datetime(2026,6,7,10),datetime(2026,6,7,10,1)])
    monkeypatch.setattr(remote,"beijing_now",lambda:next(clock))
    monkeypatch.setattr(remote,"read",read)
    with pytest.raises(ValueError,match="超出"):
        remote._window_order_receipts(None,"2001")


def test_window_rejects_same_second_order_change_on_final_page(monkeypatch):
    monkeypatch.setattr(remote, "beijing_now", lambda: datetime(2026, 6, 7, 10))
    row = {"cash_collection_id": "1", "order_id": "other", "update_time": "2026-06-07 10:00:00"}

    def move(params, result):
        if "start_time" not in params:
            result["list"] = [dict(row, order_id="2001")]
        return result

    monkeypatch.setattr(remote, "read", window_reader([row], move))
    with pytest.raises(ValueError, match="变化"):
        remote._window_order_receipts(None, "2001", page_size=2000)


def test_full_snapshot_contains_all_orders_and_final_watermark(monkeypatch):
    monkeypatch.setattr(remote,"read",window_reader(window_rows()))
    rows,watermark=remote._window_order_receipts(None,None,include_watermark=True)
    assert len(rows)==102 and {r["order_id"] for r in rows}=={"2001","other"}
    assert len(watermark)==19


def test_order_snapshot_compares_net_order_total(monkeypatch):
    invoice = SimpleNamespace(xiaoman_order_id="2001", customer_id="101", currency="USD",
                              total_amount=Decimal("367.87"), surcharge_amount=Decimal("17.52"))
    data = dict(order_id="2001", company_id="101", currency="USD", amount="350.35", exchange_rate=668.55)
    monkeypatch.setattr(remote, "read", lambda *a: data)
    monkeypatch.setattr(remote, "order_receipts", lambda *a: [])
    assert remote.order_snapshot(None, invoice)["exchange_rate"] == 668.55
    data["amount"] = "350.34"
    with pytest.raises(ValueError, match="不一致"):
        remote.order_snapshot(None, invoice)


@pytest.mark.parametrize("fee,net,expected", [("0", "121.11", True), ("0", "123.45", False),
    ("2.34", "121.10", False), (None, "121.11", False), ("2.34", None, False)])
def test_readback_verifies_fee_and_net(payload_row, fee, net, expected):
    data = dict(order_id="2001", currency="USD", amount="121.11", collection_date="2026-09-17",
                bank_charge=fee, real_amount=net)
    assert sync_service.matches(payload_row, data) is expected


def test_legacy_gross_candidate_blocks_duplicate_but_cannot_bind(payload_row):
    data = dict(order_id="2001", currency="USD", amount="123.45", collection_date="2026-09-17",
                bank_charge="2.34", real_amount="121.11")
    assert sync_service.candidate_matches(payload_row, data)
    assert not sync_service.matches(payload_row, data)


@pytest.mark.parametrize("fee", ["0", "2.34", "123.45"])
def test_net_payload_preserves_exact_cents(payload_row, fee):
    payload_row.bank_charge = Decimal(fee)
    payload = remote.amount_fields(payload_row)
    assert Decimal(payload["amount"]) == Decimal("123.45") - Decimal(fee)
    assert payload["amount"] == payload["real_amount"]


def test_net_payload_rejects_excessive_fee(payload_row):
    payload_row.bank_charge = Decimal("123.46")
    with pytest.raises(ValueError, match="手续费"):
        remote.amount_fields(payload_row)
