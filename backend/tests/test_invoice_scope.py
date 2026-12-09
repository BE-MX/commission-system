"""发票数据范围权限（invoice:read_all）与 _user_id sub 解析测试。"""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.auth.utils import create_access_token
from app.auth.models import ArkUser
from app.core.database import get_db
from app.invoice import service
from app.invoice.models import Invoice  # noqa: F401 - register metadata
from app.invoice.router import _can_read_all, _ensure_invoice_visible, _user_id
from app.invoice.schemas import InvoiceCreate, InvoiceItemPayload


@pytest.fixture(autouse=True)
def seed_invoice_product_pair(db):
    for user_id in (5, 6, 7):
        if db.get(ArkUser, user_id) is None:
            db.add(ArkUser(
                id=user_id, username=f"user{user_id}", real_name=f"User {user_id}",
                password_hash="x", is_active=True,
            ))
    db.flush()
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS lsordertest.okki_products (
            product_id INTEGER PRIMARY KEY, product_no TEXT, name TEXT, model TEXT,
            color TEXT, size TEXT, unit TEXT, disable_flag INTEGER
        )
    """))
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS lsordertest.okki_product_skus (
            product_id INTEGER, sku_id INTEGER, disable_flag INTEGER
        )
    """))
    db.execute(text("""
        INSERT OR IGNORE INTO lsordertest.okki_products
            (product_id, product_no, name, model, color, size, unit, disable_flag)
        VALUES (1, 'P001', 'Raw Hair/18/#1/100g', '', '#1', '18', '100g', 0)
    """))
    if not db.execute(text("""
        SELECT 1 FROM lsordertest.okki_product_skus WHERE product_id = 1 AND sku_id = 9001
    """)).first():
        db.execute(text("""
            INSERT INTO lsordertest.okki_product_skus (product_id, sku_id, disable_flag)
            VALUES (1, 9001, 0)
        """))


@contextmanager
def _client(db, *, sub: str, permissions: list[str], roles: list[str] | None = None):
    from app.invoice.router import router

    app = FastAPI()
    app.include_router(router, prefix="/api/invoice")

    # The hardened read path requires a fresh transaction boundary; a shared
    # session must roll back the previous request's read transaction first.
    app.dependency_overrides[get_db] = lambda: (db.rollback(), db)[1]
    token = create_access_token({
        "sub": sub,
        "username": f"user{sub}",
        "roles": roles or [],
        "permissions": permissions,
    })
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def _create_payload():
    return InvoiceCreate(
        customer_id="123456",
        customer_name="Customer A",
        invoice_date=date(2026, 7, 13),
        items=[
            InvoiceItemPayload(
                product_id=1, sku_id=9001, product_name="Raw Hair/18/#1/100g",
                product_display="Raw Hair", net_weight_grams="100g",
                color="#1", length="18", quantity=1, price_per_piece=Decimal("10.00"),
            ),
        ],
    )


# ── _user_id：JWT payload 只有 sub（字符串）——历史 bug 是只取 id 永远 None ──


def test_user_id_parses_sub_claim():
    assert _user_id({"sub": "5"}) == 5
    assert _user_id({"id": 3}) == 3
    assert _user_id({"id": None, "sub": "7"}) == 7
    assert _user_id({"sub": "abc"}) is None
    assert _user_id({}) is None


def test_created_by_persisted_from_sub(db):
    invoice = service.create_invoice(db, _create_payload(), user_id=_user_id({"sub": "5"}))
    db.flush()
    assert invoice.created_by == 5
    assert invoice.sales_user_id == 5


# ── 数据范围判定 ─────────────────────────────────────────


def test_delegated_create_and_reopen_allow_order_edit_but_report_receipt_limit(db):
    from app.invoice.models import InvoiceDelegateGrant
    from tests.authority_helpers import seed_authority

    permissions = ["invoice:read", "invoice:write", "receipt:write"]
    db.add(InvoiceDelegateGrant(delegate_user_id=5, sales_user_id=7, created_by=6))
    seed_authority(db, 5, *permissions)
    body = _create_payload().model_dump(mode="json", exclude_none=True)
    body["sales_user_id"] = 7
    with _client(db, sub="5", permissions=permissions) as client:
        created = client.post("/api/invoice/invoices", json=body)
        assert created.status_code == 201, created.text
        order = created.json()["data"]
        assert order["receipt_scope_blocked"] is True

        reopened = client.get(f'/api/invoice/invoices/{order["id"]}')
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["data"]["receipt_scope_blocked"] is True
        assert not reopened.json()["data"].get("delegate_read_only")


def test_configuring_receipt_delegation_is_explicit_and_scoped_to_selected_salespeople(db):
    from tests.authority_helpers import seed_authority

    permissions = ["user:read", "user:write"]
    seed_authority(db, 6, *permissions)
    url = "/api/invoice/delegations/users/5"
    with _client(db, sub="6", permissions=permissions) as client:
        def save(body):
            return client.put(url, json=body)

        assert save({"sales_user_ids": [6, 7]}).status_code == 200
        assert client.get(url).json()["data"]["receipt_sales_user_ids"] == []
        assert save({"sales_user_ids": [7], "receipt_sales_user_ids": [6]}).status_code == 400
        assert save({"sales_user_ids": [6, 7], "receipt_sales_user_ids": [7]}).status_code == 200
        assert client.get(url).json()["data"]["receipt_sales_user_ids"] == [7]
        # An older client can save its order delegation without revoking finance permission.
        assert save({"sales_user_ids": [7]}).status_code == 200
        assert client.get(url).json()["data"]["receipt_sales_user_ids"] == [7]
        assert save({"sales_user_ids": [7], "receipt_sales_user_ids": []}).status_code == 200
        assert client.get(url).json()["data"]["receipt_sales_user_ids"] == []


def test_can_read_all_by_permission_or_super_admin():
    assert _can_read_all({"permissions": ["invoice:read_all"], "roles": []}) is True
    assert _can_read_all({"permissions": [], "roles": ["super_admin"]}) is True
    assert _can_read_all({"permissions": ["invoice:read"], "roles": ["salesperson"]}) is False


def test_ensure_invoice_visible_scope(db):
    mine = service.create_invoice(db, _create_payload(), user_id=5)
    db.flush()

    owner = {"sub": "5", "permissions": ["invoice:read"], "roles": []}
    stranger = {"sub": "6", "permissions": ["invoice:read"], "roles": []}
    reader_all = {"sub": "6", "permissions": ["invoice:read", "invoice:read_all"], "roles": []}

    _ensure_invoice_visible(db, mine, owner)       # 自己创建 → 可见
    _ensure_invoice_visible(db, mine, reader_all)  # read_all → 可见
    with pytest.raises(HTTPException) as exc:  # 他人 → 按不存在处理
        _ensure_invoice_visible(db, mine, stranger)
    assert exc.value.status_code == 404

    # created_by 为 NULL 的历史发票：归属业务员仍可见，其他人不可见
    mine.created_by = None
    db.flush()
    _ensure_invoice_visible(db, mine, reader_all)
    _ensure_invoice_visible(db, mine, owner)
    with pytest.raises(HTTPException):
        _ensure_invoice_visible(db, mine, stranger)


# ── 列表口径 ─────────────────────────────────────────────


def test_list_invoices_created_by_filter(db):
    service.create_invoice(db, _create_payload(), user_id=5)
    service.create_invoice(db, _create_payload(), user_id=6)
    legacy = Invoice(
        invoice_no="LEGACY-NULL", customer_id="legacy", customer_name="Legacy",
        sales_user_id=None, created_by=None, invoice_date=date(2026, 7, 13), currency="USD",
    )
    db.add(legacy)  # 模拟历史 NULL 票；新请求已不允许匿名创建
    db.flush()
    assert legacy.created_by is None

    mine, mine_total = service.list_invoices(db, created_by=5)
    assert mine_total == 1 and len(mine) == 1

    everything, all_total = service.list_invoices(db, created_by=None)
    assert all_total == 3

    other, other_total = service.list_invoices(db, created_by=7)
    assert other_total == 0 and other == []

    legacy.xiaoman_order_id = '12345'
    db.commit()
    matched, count = service.list_invoices(db, order_id='12345')
    assert count == 1 and matched[0]['xiaoman_order_id'] == '12345'
    assert service.list_invoices(db, order_id='12346')[1] == 0


# ── 端点级集成：守卫接线不许回归 ─────────────────────────


def test_invoice_list_hides_deleted_and_cancelled_before_pagination(db):
    from tests.authority_helpers import seed_authority

    records = [
        Invoice(invoice_no=number, status=status, xiaoman_order_id=order_id,
                customer_id="123456", customer_name="Customer A", sales_user_id=5,
                created_by=5, invoice_date=date(2026, 7, 13), currency="USD")
        for number, status, order_id in [
            ("SC-01", "cancelled", "12345"),
            ("SC-02~DEL~2", "deleted", None),
            ("SC-03", "cancel_pending", "12346"),
            ("SC-04", "synced", "12347"),
        ]
    ]
    db.add_all(records)
    db.commit()
    cancelled_id = records[0].id
    seed_authority(db, 5, "invoice:read")

    path = "/api/invoice/invoices"
    with _client(db, sub="5", permissions=["invoice:read"]) as client:
        for page, expected in [(1, "SC-03"), (2, "SC-04")]:
            data = client.get(path, params={"page": page, "page_size": 1,
                                           "sort_field": "invoice_no", "sort_order": "asc"}).json()["data"]
            assert data["total"] == 2
            assert [row["invoice_no"] for row in data["items"]] == [expected]

        for params in [{"keyword": "SC-01"}, {"order_id": "12345"}, {"status": "cancelled"},
                       {"keyword": "SC-02"}, {"status": "deleted"}]:
            data = client.get(path, params=params).json()["data"]
            assert data["total"] == 0 and data["items"] == []

        detail = client.get(f"{path}/{cancelled_id}")
        assert detail.status_code == 200
        assert detail.json()["data"]["status"] == "cancelled"


def test_endpoint_scope_wiring(db):
    mine = service.create_invoice(db, _create_payload(), user_id=5)
    db.commit()

    # Live authorization comes from the database: 5/6 are plain readers, 8 holds
    # the read_all data scope, 7 carries the super_admin role.
    from tests.authority_helpers import seed_authority
    seed_authority(db, 5, "invoice:read")
    seed_authority(db, 6, "invoice:read")
    seed_authority(db, 8, "invoice:read", "invoice:read_all")
    seed_authority(db, 7, roles=("super_admin",))

    # 创建者：列表见自己的，详情可达
    with _client(db, sub="5", permissions=["invoice:read"]) as client:
        data = client.get("/api/invoice/invoices").json()["data"]
        assert data["total"] == 1
        assert client.get(f"/api/invoice/invoices/{mine.id}").status_code == 200

    # 他人（无 read_all）：列表为空，详情/导出按不存在处理
    with _client(db, sub="6", permissions=["invoice:read"]) as client:
        data = client.get("/api/invoice/invoices").json()["data"]
        assert data["total"] == 0
        assert client.get(f"/api/invoice/invoices/{mine.id}").status_code == 404
        assert client.get(f"/api/invoice/invoices/{mine.id}/export/excel").status_code == 404

    # 他人（有 read_all）：全部可见
    with _client(db, sub="8", permissions=["invoice:read", "invoice:read_all"]) as client:
        data = client.get("/api/invoice/invoices").json()["data"]
        assert data["total"] == 1
        assert client.get(f"/api/invoice/invoices/{mine.id}").status_code == 200

    # super_admin：绕过数据范围
    with _client(db, sub="7", permissions=[], roles=["super_admin"]) as client:
        assert client.get(f"/api/invoice/invoices/{mine.id}").status_code == 200


@pytest.mark.parametrize("format", ["excel", "pdf"])
def test_pi_template_download_keeps_live_authority_and_scope(db, monkeypatch, format):
    from io import BytesIO
    from openpyxl import load_workbook
    from pypdf import PdfReader
    from app.invoice import pi_template
    from tests.authority_helpers import seed_authority

    mine = service.create_invoice(db, _create_payload(), user_id=5)
    db.commit()
    seed_authority(db, 5, "invoice:read")
    seed_authority(db, 6, "invoice:read")
    seed_authority(db, 7, "invoice:write")
    invoice_id, invoice_no, total = mine.id, mine.invoice_no, mine.total_amount
    calls = []
    original = pi_template.document

    def observe(invoice):
        calls.append(invoice.id)
        return original(invoice)

    monkeypatch.setattr(pi_template, "document", observe)
    path = f"/api/invoice/invoices/{invoice_id}/export/{format}?template=leshine_pi"
    with _client(db, sub="6", permissions=["invoice:read"]) as client:
        assert client.get(path).status_code == 404
    with _client(db, sub="7", permissions=["invoice:read"]) as client:
        assert client.get(path).status_code == 403  # Stale JWT cannot restore read.
    assert calls == []
    with _client(db, sub="5", permissions=["invoice:read"]) as client:
        response = client.get(path)
        assert response.status_code == 200
        assert "attachment;" in response.headers["content-disposition"]
        if format == "excel":
            assert load_workbook(BytesIO(response.content)).active["G10"].value == invoice_no
        else:
            assert invoice_no in "\n".join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages)
        assert client.get(path.replace("leshine_pi", "unrecognized_template")).status_code == 422
    assert calls == [invoice_id]
    db.expire_all()
    assert db.get(Invoice, invoice_id).total_amount == total


@pytest.mark.parametrize("creator", [5, 6, None, "portal"])
@pytest.mark.parametrize("withdrawal", ["revoke", "disable"])
def test_delegate_reads_all_owner_sources_but_does_not_gain_write_scope(db, creator, withdrawal):
    from app.invoice.models import InvoiceDelegateGrant
    from app.invoice import edit_authority
    from tests.authority_helpers import seed_authority

    grant = InvoiceDelegateGrant(delegate_user_id=5, sales_user_id=7, created_by=6)
    delegated = Invoice(invoice_no="SHIRLEY-SOURCE", customer_id="delegated", customer_name="Delegated",
        sales_user_id=7, created_by=7 if creator == "portal" else creator,
        source_type="portal" if creator == "portal" else "manual", invoice_date=date(2026, 7, 13), currency="USD",
        total_amount=Decimal("75"), status="ready", sync_status="synced")
    unrelated = Invoice(invoice_no="UNRELATED-SOURCE", customer_id="other", customer_name="Other",
        sales_user_id=6, created_by=5, invoice_date=date(2026, 7, 13), currency="USD",
        total_amount=Decimal("900"), status="ready", sync_status="synced")
    db.add_all([grant, delegated, unrelated])
    seed_authority(db, 5, "invoice:read", "invoice:write")
    identity, hidden_id, grant_id = delegated.id, unrelated.id, grant.id
    with _client(db, sub="5", permissions=["invoice:read", "invoice:write"]) as client:
        listing = client.get("/api/invoice/invoices").json()["data"]
        assert listing["total"] == 1 and listing["items"][0]["id"] == identity
        assert listing["items"][0]["delegate_read_only"] is (creator not in (5, "portal"))
        for suffix in ("", "/related-detail"):
            response = client.get(f"/api/invoice/invoices/{identity}{suffix}")
            assert response.status_code == 200
            data = response.json()["data"]
            assert (data["order"] if suffix else data)["id"] == identity
            if not suffix and creator not in (5, "portal"):
                assert data["delegate_read_only"] is True
            assert client.get(f"/api/invoice/invoices/{hidden_id}{suffix}").status_code == 404
        summary = client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-07-01", "date_to": "2026-07-31"}).json()["data"]
        assert summary["order_count"] == 1 and summary["gmv"] == 75
        user = {"sub": "5", "permissions": ["invoice:read", "invoice:write"], "roles": []}
        if creator == 5:
            edit_authority._visible(db, db.get(Invoice, identity), user)
        else:
            with pytest.raises(HTTPException) as exc:
                edit_authority._visible(db, db.get(Invoice, identity), user)
            assert exc.value.status_code == 404
        if withdrawal == "revoke":
            db.delete(db.get(InvoiceDelegateGrant, grant_id))
        else:
            db.get(ArkUser, 7).is_active = False
        db.commit()
        assert client.get("/api/invoice/invoices").json()["data"]["total"] == 0
        assert client.get("/api/invoice/invoices/summary", params={
            "date_from": "2026-07-01", "date_to": "2026-07-31"}).json()["data"]["order_count"] == 0
        for suffix in ("", "/related-detail"):
            assert client.get(f"/api/invoice/invoices/{identity}{suffix}").status_code == 404


@pytest.mark.parametrize("withdrawal", ["disabled", "permissions"])
def test_related_detail_rejects_stale_token_after_reader_authority_withdrawal(db, withdrawal):
    from app.auth.models import ArkUserRole
    from tests.authority_helpers import seed_authority

    invoice = service.create_invoice(db, _create_payload(), user_id=5)
    seed_authority(db, 5, "invoice:read")
    identity = invoice.id
    with _client(db, sub="5", permissions=["invoice:read"]) as client:
        assert client.get(f"/api/invoice/invoices/{identity}/related-detail").status_code == 200
        if withdrawal == "disabled":
            db.get(ArkUser, 5).is_active = False
        else:
            db.query(ArkUserRole).filter_by(user_id=5).delete(synchronize_session=False)
        db.commit()
        for suffix in ("", "/receipts", "/outbounds"):
            response = client.get(f"/api/invoice/invoices/{identity}/related-detail{suffix}")
            assert response.status_code == 403
