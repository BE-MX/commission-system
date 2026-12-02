"""库存单月度统计：口径、数据范围、团队归组、和小满核对、Excel 导出。"""

import json
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from io import BytesIO

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import text

from app.auth.models import ArkUser, ArkUserExternalBinding
from app.auth.utils import create_access_token
from app.core.database import get_db
from app.invoice.models import Invoice, InvoiceDelegateGrant, InvoiceItem
from app.invoice.router import router
from tests.authority_helpers import seed_authority

URL = "/api/invoice/invoices/stock-monthly"


@contextmanager
def _client(db, *, user_id):
    app = FastAPI()
    app.include_router(router, prefix="/api/invoice")
    app.dependency_overrides[get_db] = lambda: (db.rollback(), db)[1]
    token = create_access_token({"sub": str(user_id), "username": f"user{user_id}", "roles": [], "permissions": []})
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def _user(db, user_id, name, *, dept=None, dept_name=None, active=True, okki=None):
    db.add(ArkUser(id=user_id, username=f"u{user_id}", password_hash="x", real_name=name, is_active=active,
                   okki_department_id=dept, okki_department_name=dept_name))
    if okki:
        db.add(ArkUserExternalBinding(ark_user_id=user_id, provider="okki", external_account_id=okki,
                                      binding_status="active", is_primary=True))


def _invoice(db, number, *, sales, day=date(2026, 11, 15), hair=(), accessory=(), freight="0", fee="0",
             order_type="stock", status="synced", sync_status="synced", currency="USD", okki_id=None, **fields):
    lines = [("hair", Decimal(v)) for v in hair] + [("accessory", Decimal(v)) for v in accessory]
    product = sum((amount for _, amount in lines), Decimal("0"))
    invoice = Invoice(
        invoice_no=number, order_type=order_type, customer_id="C1", customer_name="Customer", invoice_date=day,
        sales_user_id=sales, created_by=sales, currency=currency, status=status, sync_status=sync_status,
        shipping_fee=Decimal(freight), surcharge_amount=Decimal(fee), product_amount=product,
        total_amount=product + Decimal(freight) + Decimal(fee), xiaoman_order_id=okki_id, **fields,
    )
    db.add(invoice)
    db.flush()
    for index, (kind, amount) in enumerate(lines):
        db.add(InvoiceItem(invoice_id=invoice.id, sort_order=index, product_kind=kind, item_type="stock",
                           product_name="P", product_display="P", color="1B", quantity=1,
                           price_per_piece=amount, total_price=amount))
    return invoice


def _okki(db, order_id, *, user, amount, day="2026-11-15", order_type="规格品", name=None,
          status="13972831656", status_name="待回款", trail=None):
    db.execute(text(
        "INSERT INTO lsordertest.okki_orders (order_id, order_no, name, amount_usd, user_id, custom_fields, account_date,"
        " status, status_name, trail) VALUES (:id, :id, :name, :amount, :user, :cf, :day, :status, :status_name, :trail)"
    ), {"id": order_id, "name": name or f"OKKI-{order_id}", "amount": amount, "user": user,
        "cf": json.dumps({"691123983470": order_type}, ensure_ascii=False), "day": day,
        "status": status, "status_name": status_name, "trail": trail})


def _seed(db):
    seed_authority(db, 1, "invoice:read", "invoice:read_all")
    _user(db, 7, "潘康衡", dept=10, dept_name="稻乐偲", okki="557")
    _user(db, 9, "宋化通", dept=10, dept_name="稻乐偲", okki="559")
    _user(db, 20, "田雯", dept=0, dept_name="我的企业", okki="520")
    _user(db, 30, "离职员工", dept=10, dept_name="稻乐偲", active=False)
    db.flush()
    seed_authority(db, 7, "invoice:read")
    seed_authority(db, 8, "invoice:read")
    seed_authority(db, 51, "invoice:write")
    db.add(InvoiceDelegateGrant(delegate_user_id=8, sales_user_id=9))
    # 潘康衡：两张计入，头发/配件分开，含行折扣后的行小计
    _invoice(db, "PAN-1", sales=7, hair=("100.00", "50.50"), accessory=("20.00",), freight="30", fee="5.25", okki_id="1001")
    _invoice(db, "PAN-2", sales=7, day=date(2026, 11, 30), hair=("200.00",), freight="10", okki_id="1002")
    # 不计入：生产单、预售单、取消、删除、未同步、跨月、非 USD
    _invoice(db, "PAN-PROD", sales=7, order_type="production", hair=("999",))
    _invoice(db, "PAN-PRESALE", sales=7, order_type="presale", hair=("999",))
    _invoice(db, "PAN-CANCEL", sales=7, status="cancelled", hair=("999",))
    _invoice(db, "PAN-PENDING", sales=7, status="cancel_pending", hair=("999",))
    _invoice(db, "PAN-DELETED", sales=7, status="deleted", hair=("999",))
    _invoice(db, "PAN-READY", sales=7, status="ready", sync_status="not_synced", hair=("999",), okki_id="3001")
    _invoice(db, "PAN-DEC", sales=7, day=date(2026, 12, 1), hair=("999",))
    _invoice(db, "PAN-OCT", sales=7, day=date(2026, 10, 31), hair=("999",))
    _invoice(db, "PAN-EUR", sales=7, currency="EUR", hair=("999",))
    # 本地交易模式已确认：计入
    _invoice(db, "PAN-LOCAL", sales=7, sync_status="not_applicable", status="ready",
             transaction_mode="local", commerce_status="confirmed", hair=("1.00",))
    # 宋化通：一张，由潘康衡代录也算给业务员
    _invoice(db, "SONG-1", sales=9, hair=("300.00",), freight="20", okki_id="1003")
    db.query(Invoice).filter_by(invoice_no="SONG-1").update({"created_by": 7})
    # 田雯：部门 0 是合法部门
    _invoice(db, "TIAN-1", sales=20, hair=("40.00",))
    # 离职员工当月有单仍列出
    _invoice(db, "GONE-1", sales=30, hair=("5.00",))
    # 业务员账号已不存在：归未分组，不丢数
    _invoice(db, "GHOST-1", sales=999, hair=("7.00",))
    # 计入月报但小满里已终止未结清
    _invoice(db, "PAN-VOID", sales=7, hair=("9.00",), okki_id="1004")
    # 小满镜像
    _okki(db, "1001", user="557", amount="200.50")          # 和方舟一致：商品 170.50 + 运费 30（不含手续费）
    _okki(db, "1002", user="557", amount="260.00")          # 方舟 210，差 50
    _okki(db, "1003", user="559", amount="320.00", order_type="定制品")  # 金额一致、类型不一致
    _okki(db, "2001", user="557", amount="88.00", name="Shirley-KC-1139")  # 只在小满
    _okki(db, "2002", user="559", amount="77.00")                           # 只在小满，宋化通
    _okki(db, "2003", user="557", amount="66.00", order_type="定制品")      # 定制品不进核对
    _okki(db, "2004", user="557", amount="55.00", day="2026-10-31")         # 跨月不进核对
    _okki(db, "2005", user="557", amount="44.00", status="13972831654")     # 已终止未结清：作废，不进核对
    _okki(db, "2006", user="557", amount="33.00", trail="个人")             # 个人单不进核对
    _okki(db, "2007", user="999999", amount="22.00")                        # 小满业务员无绑定无关联：未匹配
    _okki(db, "3001", user="557", amount="999.00")                          # 方舟有单但未推送：月报没算
    _okki(db, "1004", user="557", amount="9.00", status="13972831654")      # 关联单在小满已终止
    db.commit()


def _report(db, user_id, month="2026-11"):
    with _client(db, user_id=user_id) as client:
        response = client.get(URL, params={"month": month})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _member(report, name):
    return next(m for team in report["teams"] for m in team["members"] if m["name"] == name)


def test_metrics_follow_the_confirmed_definition(db):
    _seed(db)
    report = _report(db, 1)
    pan = _member(report, "潘康衡")
    assert pan["order_count"] == 4 and pan["non_usd_count"] == 1
    assert sorted(o["invoice_no"] for o in pan["orders"]) == ["PAN-1", "PAN-2", "PAN-LOCAL", "PAN-VOID"]
    assert pan["hair"] == 360.5 and pan["accessory"] == 20 and pan["freight"] == 40 and pan["fee"] == 5.25
    assert _member(report, "宋化通")["hair"] == 300
    assert report["non_usd_count"] == 1
    assert report["totals"]["order_count"] == 8
    ghost = _member(report, "账号已不存在（#999）")
    assert ghost["hair"] == 7 and next(t for t in report["teams"] if ghost in t["members"])["key"] == "none"


def test_rows_are_grouped_by_department_id_and_keep_departed_salespeople(db):
    _seed(db)
    report = _report(db, 1)
    teams = {team["key"]: team for team in report["teams"]}
    assert set(teams) == {"10", "0", "none"}
    assert teams["0"]["name"] == "我的企业"
    names = [m["name"] for m in teams["10"]["members"]]
    assert names[:2] == ["潘康衡", "宋化通"] and "离职员工" in names
    assert teams["10"]["totals"]["hair"] == 665.5


def test_salesperson_sees_only_self_and_delegate_sees_granted_salesperson(db):
    _seed(db)
    own = _report(db, 7)
    assert [m["name"] for t in own["teams"] for m in t["members"]] == ["潘康衡"]
    recon = own["reconciliation"]
    assert sorted(o["order_name"] for o in recon["missing"]) == ["OKKI-3001", "Shirley-KC-1139"]
    assert [o["invoice_no"] for o in recon["amount_mismatch"]] == ["PAN-2"]
    assert [o["invoice_no"] for o in recon["type_mismatch"]] == ["PAN-VOID"]

    with _client(db, user_id=51) as client:  # 只有录单权限、没有查看权限：与订单列表一致拒绝
        assert client.get(URL, params={"month": "2026-11"}).status_code == 403

    delegate = _report(db, 8)
    assert [m["name"] for t in delegate["teams"] for m in t["members"]] == ["宋化通"]
    assert [o["sales_name"] for o in delegate["reconciliation"]["missing"]] == ["宋化通"]


def test_reconciliation_lists_okki_only_and_mismatched_stock_orders(db):
    _seed(db)
    recon = _report(db, 1)["reconciliation"]
    assert recon["available"] is True
    missing = {o["okki_order_id"]: o for o in recon["missing"]}
    assert sorted(missing) == ["2001", "2002", "2007", "3001"]
    assert missing["2001"]["reason"] == "只在小满里" and missing["2002"]["sales_name"] == "宋化通"
    assert missing["2007"]["sales_name"] == "未匹配业务员"
    assert missing["3001"]["reason"] == "方舟改动后未重新推送" and missing["3001"]["invoice_no"] == "PAN-READY"
    mismatch = {o["invoice_no"]: o for o in recon["amount_mismatch"]}
    assert set(mismatch) == {"PAN-2"}
    assert mismatch["PAN-2"]["okki_amount"] == 260 and mismatch["PAN-2"]["ark_amount"] == 210
    assert mismatch["PAN-2"]["difference"] == 50 and recon["amount_gap"] == 50
    reasons = {o["invoice_no"]: o["reason"] for o in recon["type_mismatch"]}
    assert reasons == {"SONG-1": "小满订单类型为定制品", "PAN-VOID": "小满已终止或为个人单"}


def test_month_validation_and_empty_month(db):
    _seed(db)
    with _client(db, user_id=1) as client:
        assert client.get(URL, params={"month": "2026-13"}).status_code == 422
        assert client.get(URL, params={"month": "202611"}).status_code == 422
    empty = _report(db, 1, month="2026-09")
    assert empty["totals"]["order_count"] == 0
    assert all(m["order_count"] == 0 for t in empty["teams"] for m in t["members"])


def test_user_without_invoice_read_is_rejected(db):
    _seed(db)
    seed_authority(db, 50, "stock:read")
    with _client(db, user_id=50) as client:
        assert client.get(URL, params={"month": "2026-11"}).status_code == 403
        assert client.get(f"{URL}/export", params={"month": "2026-11"}).status_code == 403


def test_export_matches_screen_scope(db):
    _seed(db)
    with _client(db, user_id=7) as client:
        response = client.get(f"{URL}/export", params={"month": "2026-11"})
    assert response.status_code == 200
    assert "filename*=UTF-8''" in response.headers["content-disposition"]
    ws = load_workbook(BytesIO(response.content)).active
    values = [[cell for cell in row] for row in ws.iter_rows(values_only=True)]
    flat = [str(v) for row in values for v in row if v is not None]
    assert ws["A1"].value == "202611"
    assert "潘康衡" in flat and "宋化通" not in flat
    pan_row = next(row for row in values if row[0] == "潘康衡")
    # 本地交易模式的单按客户归属控制可见，本人没有该客户归属时看不到（与订单列表一致）
    assert list(pan_row[1:5]) == [359.5, 40, 20, 5.25]
    assert "Shirley-KC-1139" in flat and "PAN-2" in flat


def test_export_single_team(db):
    _seed(db)
    with _client(db, user_id=1) as client:
        response = client.get(f"{URL}/export", params={"month": "2026-11", "team": "0"})
        assert client.get(f"{URL}/export", params={"month": "2026-11", "team": "x"}).status_code == 422
    ws = load_workbook(BytesIO(response.content)).active
    flat = [str(v) for row in ws.iter_rows(values_only=True) for v in row if v is not None]
    assert "田雯" in flat and "潘康衡" not in flat and "全部合计" not in flat
    assert "PAN-2" not in flat


def test_reconciliation_scope_fixes_from_review(db):
    from app.invoice.settlement_models import Receivable
    _seed(db)
    # 方舟有单但没有业务员、关联的小满单属于潘康衡的小满账号：只有全量范围能看到
    orphan = _invoice(db, "NOBODY-1", sales=None, status="cancelled", hair=("1",), okki_id="4001")
    _okki(db, "4001", user="557", amount="11.00")
    # 预售运费单不是商品订单，不进核对
    db.add(Receivable(invoice_id=orphan.id, business_key="freight-1", kind="freight", amount=Decimal("5"),
                      currency="USD", customer_id="C1", remote_order_id="4002"))
    _okki(db, "4002", user="557", amount="5.00")
    # 无绑定的小满账号 777：关联到潘康衡可见的单，但个人视角不推断归属
    _okki(db, "4003", user="777", amount="6.00")
    db.query(Invoice).filter_by(invoice_no="PAN-2").update({"xiaoman_order_id": "4004"})
    _okki(db, "4004", user="777", amount="210.00")
    db.commit()

    admin = {o["okki_order_id"]: o for o in _report(db, 1)["reconciliation"]["missing"]}
    assert admin["4001"]["reason"] == "方舟已取消" and admin["4001"]["sales_name"] == "未匹配业务员"
    assert "4002" not in admin
    assert admin["4003"]["sales_name"] == "潘康衡"  # 全量范围按本月已关联订单推断

    own = {o["okki_order_id"] for o in _report(db, 7)["reconciliation"]["missing"]}
    assert "4001" not in own and "4002" not in own and "4003" not in own
