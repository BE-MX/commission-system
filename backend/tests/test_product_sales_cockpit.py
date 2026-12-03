from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.auth.dependencies import get_current_user
from app.core.database import get_db
from app.core.config import get_settings
from app.product_sales import cockpit_service, inventory_snapshot, metrics, radar_service
from app.product_sales import router as radar_router
from app.product_sales.radar_service import ShareScope
from app.stock.models import SafetyStock

TODAY = date(2026, 11, 18)
ME = ShareScope("self", "u1", None, False, "我")
VERSION = (0, 0, None)


def make_line(
    day, kg, qty=10, model="B1天才发帘", color="#1B", size="18",
    user="u1", team="A", country="美国", channel="alibaba_tm", product_id="p1", company="c1",
):
    return {
        "order_id": f"o-{day}-{color}-{company}",
        "company_id": company,
        "product_id": product_id,
        "account_date": day,
        "kg": Decimal(str(kg)),
        "quantity": Decimal(str(qty)),
        "color": color,
        "size": size,
        "model": model,
        "user_id": user,
        "user_name": user,
        "team": team,
        "confidence": "exact",
        "country": country,
        "region": metrics.country_region(country),
        "channel": channel,
        "source_category": "alibaba_inquiry" if channel == "alibaba_tm" else "social_owned",
        "unit_grams": Decimal(20),
        "product_name": f"{model}/{size}/{color}/20g",
    }


def make_inv(
    product_id, model="B1天才发帘", color="#1B", size="18",
    enable=20, in_transit=0, safety=10, lead=30,
):
    grade, spec = radar_service.split_grade(model)
    return {
        "product_id": product_id,
        "product_name": f"{model}/{size}/{color}/20g",
        "model": model,
        "grade": grade,
        "spec": spec,
        "color": color,
        "size": size,
        "sku_key": f"{spec} · {color} · {size}",
        "unit_grams": 20.0,
        "enable_count": float(enable),
        "real_count": float(enable),
        "in_transit_qty": float(in_transit),
        "safety_stock": safety,
        "lead_time_days": lead,
        "has_urgent": False,
    }


@pytest.fixture()
def env(monkeypatch):
    lines = []
    inv = []
    radar_service._lines_cache.clear()
    monkeypatch.setattr(metrics, "load_lines", lambda *_: [dict(r) for r in lines])
    monkeypatch.setattr(inventory_snapshot, "cached_inventory_snapshot", lambda *_: [dict(r) for r in inv])
    return lines, inv


def test_cockpit_bcg_regional_lift_channel_and_stock_permission(env):
    lines, inv = env
    # 美国偏爱 #1B，欧洲偏爱 #613；自主开发走 #613，阿里/TM 走 #1B；#613 本人没卖过 → 机会款
    for idx in range(3):
        lines.append(make_line(date(2026, 10, 5), 10, qty=50, color="#1B", country="美国", channel="alibaba_tm", user="u1", company=f"us{idx}", product_id="p1"))
        lines.append(make_line(date(2026, 10, 6), 8, qty=40, color="#613", country="英国", channel="self_dev", user="u2", company=f"uk{idx}", product_id="p2"))
        lines.append(make_line(date(2026, 7, 5), 10, qty=50, color="#1B", country="美国", channel="alibaba_tm", user="u1", company=f"us{idx}", product_id="p1"))
    # 降温款：上期大卖，本期暴跌
    lines.append(make_line(date(2026, 7, 10), 12, qty=60, color="#4", country="美国", channel="alibaba_tm", user="u1", company="us0", product_id="p3"))
    lines.append(make_line(date(2026, 10, 10), 2, qty=10, color="#4", country="美国", channel="alibaba_tm", user="u1", company="us0", product_id="p3"))

    inv.extend([
        make_inv("p1", color="#1B", enable=20, in_transit=0, lead=30),   # 90天卖150件 → 日均1.67件 → DOS=12天 < 30 → 急备
        make_inv("p2", color="#613", enable=0, in_transit=0, lead=30),   # 售罄高周转
        make_inv("p4", color="#99", enable=80, in_transit=0, lead=30),   # 近90天零动销 → 滞销停备
    ])

    # 业务员（无 stock:read）：不暴露库存详情，但选品有轻量 stock_light
    sales_view = cockpit_service.get_cockpit(
        None, ME, False, "ALL", "sku", 90, False, VERSION, TODAY,
        can_view_selection=True, can_view_trend=False,
    )
    assert {"macro", "inventory"}.isdisjoint(sales_view)
    assert {"结构风向", "备货预警", "周转优先"}.isdisjoint(item["label"] for item in sales_view["headlines"])
    assert sales_view["selection"]["stars"][0]["stock_light"] == "shortage"
    assert any(r["values"]["color"] == "#613" for r in sales_view["selection"]["opportunities"])
    assert any(r["values"]["color"] == "#4" for r in sales_view["selection"]["cooling"])
    assert any(r["region"] == "欧洲" and any(l["name"] == "#613" for l in r["lifts"]) for r in sales_view["regional"]["regions"])
    ch_map = {g["code"]: g for g in sales_view["channels"]["groups"]}
    assert ch_map["alibaba_tm"]["kg"] > 0 and ch_map["self_dev"]["kg"] > 0

    # 仅看我的开关：过滤掉 u2 的 #613
    mine_view = cockpit_service.get_cockpit(
        None, ME, False, "ALL", "sku", 90, True, VERSION, TODAY,
        can_view_selection=True, can_view_trend=False,
    )
    assert mine_view["only_mine"] is True
    assert not any(r["values"]["color"] == "#613" for r in mine_view["selection"]["rows"])
    assert mine_view["selection"]["opportunities"] == []

    # 主管（有 stock:read）：完整 ABC-XYZ + 急备 / 高周转 / 滞销
    sup_view = cockpit_service.get_cockpit(
        None, ME, True, "ALL", "sku", 90, False, VERSION, TODAY,
        can_view_selection=False, can_view_trend=True,
    )
    assert "selection" not in sup_view and sup_view["macro"]["grade_mix"]
    assert "起势最快" not in {item["label"] for item in sup_view["headlines"]}
    inv_data = sup_view["inventory"]
    assert inv_data["authorized"] is True
    assert any(r["color"] == "#1B" for r in inv_data["urgent_restock"])
    assert any(r["color"] == "#613" and r["sold_out"] for r in inv_data["high_turnover"])
    assert any(r["color"] == "#99" and "零动销" in r["reason"] for r in inv_data["slow_stop"])
    assert len(inv_data["abc_xyz"]) == 9


def test_item_detail_supports_all_grades(env):
    lines, _ = env
    lines.append(make_line(date(2026, 10, 5), 5, model="B1天才发帘", color="#1B"))
    lines.append(make_line(date(2026, 10, 6), 4, model="B3平型接发", color="#1B"))
    detail = radar_service.get_item_detail(None, ME, "ALL", {"color": "#1B"}, 90, VERSION, TODAY)
    assert detail["grade"] == "ALL" and detail["grade_label"] == "全部三大类"
    assert detail["summary"]["kg"] == 9.0


def test_legacy_cockpit_snapshot_reads_shorter_saved_lead_time(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSACTION_MODE", "legacy")
    monkeypatch.setattr(inventory_snapshot, "_cache", {})
    monkeypatch.setattr(radar_service, "cached_lines", lambda *args: [])
    db.connection().connection.driver_connection.create_function("GREATEST", 2, max)
    db.execute(text("""CREATE TABLE lsordertest.okki_products (
        product_id INTEGER, name TEXT, cn_name TEXT, model TEXT, color TEXT, size TEXT, unit TEXT
    )"""))
    db.execute(text("""CREATE TABLE lsordertest.okki_inventory (
        product_id INTEGER, enable_count INTEGER, real_count INTEGER, disable_flag INTEGER
    )"""))
    db.execute(text("""INSERT INTO lsordertest.okki_products
        VALUES (101, '天才发帘', '', 'B1天才发帘', '#1B', '18', '20g')"""))
    db.execute(text("INSERT INTO lsordertest.okki_inventory VALUES (101, 15, 15, 0)"))
    db.add(SafetyStock(product_id=101, safety_stock=20, lead_time_days=17, safety_factor=2, updated_by=1))
    db.commit()

    detail = cockpit_service.get_stock_cell_detail(db, "CZ", today=TODAY)
    assert [(row["product_id"], row["lead_time_days"]) for row in detail["items"]] == [("101", 17)]


@pytest.mark.parametrize(
    ("permissions", "roles", "expected", "inventory_allowed"),
    [
        (["product_sales:read", "stock:read", "product_sales:read_all"], ["staff"], {"selection"}, False),
        (["product_sales_trend:read"], ["staff"], {"macro", "inventory"}, False),
        (["product_sales_trend:read", "stock:read"], ["staff"], {"macro", "inventory"}, True),
        (["product_sales:read", "product_sales_trend:read"], ["staff"], {"selection", "macro", "inventory"}, False),
        ([], ["super_admin"], {"selection", "macro", "inventory"}, True),
        (["stock:read", "product_sales:read_all"], ["staff"], None, False),
    ],
)
@pytest.mark.parametrize("stale_token", [False, True])
def test_radar_endpoints_enforce_independent_live_permissions(
    monkeypatch, env, db, permissions, roles, expected, inventory_allowed, stale_token,
):
    app = FastAPI()
    app.include_router(radar_router.router, prefix="/api/product-sales")
    # Use a token minted before both page grants and the supervisor role could have been revoked.
    app.dependency_overrides[get_current_user] = lambda: {
        "sub": "1", "roles": ["super_admin"] if stale_token else roles,
        "permissions": ["product_sales:read", "product_sales_trend:read", "stock:read"] if stale_token else permissions,
    }
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(radar_router, "get_live_user_authorization", lambda *_: (roles, permissions))
    monkeypatch.setattr(radar_router.service, "mapping_version", lambda *_: VERSION)
    monkeypatch.setattr(radar_router.service, "persistent_mapping_version", lambda *_: "1")
    monkeypatch.setattr(radar_router.insight_service, "latest_grade_insight", lambda *_: None)
    monkeypatch.setattr(radar_router.insight_service, "explain_grade", lambda *_: {"content": "summary"})
    monkeypatch.setattr(radar_service, "get_item_detail", lambda *_: {"grade": "B1"})

    with TestClient(app) as client:
        url = "/api/product-sales/radar"
        response = client.get(f"{url}/cockpit", params={"mode": "supervisor"})
        if expected is None:
            assert response.status_code == 403
        else:
            assert response.status_code == 200
            data = response.json()["data"]
            assert {"selection", "macro", "inventory"}.intersection(data) == expected
            assert data.get("inventory", {}).get("authorized", False) is inventory_allowed
            assert {"regional", "channels", "summary"}.issubset(data)
        assert client.get(url).status_code == (200 if expected and "selection" in expected else 403)
        shared_status = 200 if expected else 403
        assert client.get(f"{url}/item", params={"grade": "B1", "color": "#1B"}).status_code == shared_status
        assert client.get(f"{url}/segment", params={"segment_type": "region", "segment_value": "欧洲"}).status_code == shared_status
        assert client.get(f"{url}/stock-cell", params={"cell": "AX"}).status_code == (200 if inventory_allowed else 403)
        can_read_all = "product_sales:read_all" in permissions or "super_admin" in roles
        assert client.get(f"{url}/scopes").status_code == (200 if expected and can_read_all else 403)
        assert client.post(f"{url}/insight", json={"grade": "B1", "window": 90}).status_code == shared_status


def test_segment_detail_for_region_country_channel_and_privacy(env):
    lines, inv = env
    for idx in range(3):
        lines.append(make_line(date(2026, 10, 5), 10, qty=50, color="#1B", country="美国", channel="alibaba_tm", user="u1", company=f"us{idx}", product_id="p1"))
        lines.append(make_line(date(2026, 10, 6), 8, qty=40, color="#613", country="英国", channel="self_dev", user="u2", company=f"uk{idx}", product_id="p2"))
    lines.append(make_line(date(2026, 10, 7), 4, qty=20, color="#4", country="新西兰", channel="self_dev", user="u2", company="nz_solo", product_id="p3"))
    inv.append(make_inv("p1", color="#1B", enable=500, lead=30))

    reg = cockpit_service.get_segment_detail(None, ME, "region", "欧洲", "ALL", "color", 90, False, VERSION, TODAY)
    assert reg["segment_label"] == "欧洲" and reg["rows"][0]["key"] == "#613" and reg["rows"][0]["lift"] > 1.5

    ch = cockpit_service.get_segment_detail(None, ME, "channel", "alibaba_tm", "ALL", "color", 90, False, VERSION, TODAY)
    assert ch["segment_label"] == "阿里 / TM" and ch["rows"][0]["key"] == "#1B" and ch["rows"][0]["stock_light"] == "ok"

    # 单客户国家在全公司口径下拒绝下钻，防止反推单客采购量
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as err:
        cockpit_service.get_segment_detail(None, ME, "country", "新西兰", "ALL", "color", 90, False, VERSION, TODAY)
    assert err.value.status_code == 404


def test_stock_cell_detail_matches_abc_xyz_matrix(env):
    lines, inv = env
    for month in range(5, 11):
        lines.append(make_line(date(2026, month, 10), 10, qty=50, color="#1B", product_id="p1"))
    inv.extend([
        make_inv("p1", color="#1B", enable=30, in_transit=10, lead=30),
        make_inv("p2", color="#99", enable=60, in_transit=0, lead=30),
    ])
    ax = cockpit_service.get_stock_cell_detail(None, "AX", "ALL", 90, VERSION, TODAY)
    assert ax["cell"] == "AX" and ax["total"] == 1 and ax["items"][0]["color"] == "#1B"
    cz = cockpit_service.get_stock_cell_detail(None, "CZ", "ALL", 90, VERSION, TODAY)
    assert cz["cell"] == "CZ" and cz["total"] == 1 and cz["items"][0]["color"] == "#99"
