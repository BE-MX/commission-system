"""Voice is a read-only way to feed the current warehouse product search."""
import asyncio
import gzip
import json
import struct
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth.dependencies import get_current_user
from app.catalog.models import CatalogProduct, CatalogSku
from app.core.database import get_db
from app.invoice_shipping import models as shipping_models  # noqa: F401 - register label queue before DB setup
from app.lot_inventory import voice_agent as agent, voice_stream as stream
from app.lot_inventory.router import router
from tests.authority_helpers import seed_authority
from tests.test_lot_inventory import op, opening, order, reserve_line, seed


@pytest.fixture
def catalog(db):
    wh, sku, place, user = seed(db)
    db.get(CatalogProduct, sku.product_id).model = "Super Genius Weft"
    for i, color in enumerate(("#1B", "#1006", "#5ATP5A/1006", "8", "#8", "Cookies Cream", "#1B/#613")):
        db.add(CatalogSku(product_id=sku.product_id, code=f"MODEL-{i}", size="18", unit="piece",
                          weight_grams=20, color=color))
    db.add(CatalogSku(product_id=sku.product_id, code="SIZE-20", size="20", unit="piece",
                      weight_grams=20, color="#1"))
    db.flush()
    return wh, sku, place, user


@pytest.mark.parametrize("text,expected", [
    ("Genius 十八寸，一号，二十克", "#1"), ("吉尼斯十八寸一 B 号二十克", "#1B"),
    ("Genius 18\" #1B 20g", "#1B"), ("一零零六号", "#1006"),
    ("五 A T P 五 A 斜杠一零零六号", "#5ATP5A/1006"),
    ("Cookies Cream", "Cookies Cream"), ("=8", "8"), ("#8", "#8"), ("#1B/#613", "#1B/#613"),
    ("Genius 18寸 一 B 号 20克 出库两件", "#1B"), ("一B斜杠六一三号", "#1B/#613"),
    ("帮我查一下十八寸的Genius一号二十克", "#1"),
    ("吉尼斯18寸，色号1B，克重20克", "#1B"),
])
def test_exact_fields(db, catalog, text, expected):
    result = agent.query(db, catalog[0].id, text)
    assert not result["pending"]
    assert result["color"] == expected
    assert [s["color"] for s in result["products"]] == [expected]


def test_omitted_internal_hash_is_ambiguous_if_both_exist(db, catalog):
    wh, sku, _, _ = catalog
    db.add(CatalogSku(product_id=sku.product_id, code="OTHER-MIX", size="18", unit="piece", color="#1B/613"))
    db.flush()
    result = agent.query(db, wh.id, "一B斜杠六一三号")
    assert result["color"] is None
    assert set(result["pending"][0]["choices"]) == {"#1B/#613", "#1B/613"}
    assert agent.query(db, wh.id, "#1B/613")["color"] == "#1B/613"


def test_model_separators_and_exact_chinese_names(db, catalog):
    wh, sku, _, _ = catalog
    product = db.get(CatalogProduct, sku.product_id)
    for model in ("Micro Beads / Roll", "纯色色板", "测试发帘 Weft"):
        product.model = model
        db.flush()
        result = agent.query(db, wh.id, model + " 十八寸 一号")
        assert not result["pending"]
        assert [row["sku_id"] for row in result["products"]] == [sku.id]


def test_pending_unknown_and_self_correction(db, catalog):
    def search(text):
        return agent.query(db, catalog[0].id, text)

    assert search("八号")["pending"][0]["choices"] == ["#8", "8"]
    assert search("二十")["pending"][0]["choices"] == ['20"', "20g"]
    assert search("十号")["products"] == []
    assert search("一号 十号")["color"] is None
    assert search("十八寸，不对，二十寸")["terms"] == ['20"']
    assert search("十八寸不对二十寸")["terms"] == ['20"']
    assert search("出库两件")["terms"] == []
    assert search("两点五克")["terms"] == ["2.5g"]
    assert search("四毫米")["terms"] == ["4mm"]
    unknown = search("Genius 一币号")
    assert unknown["pending"][0]["choices"] == ["#1", "#1B"]
    assert unknown["terms"] == ["genius"]
    assert len(unknown["products"]) > 2
    version = unknown["vocabulary_version"]
    catalog[1].active = False
    db.flush()
    after = search("Genius 十八寸 一号 二十克")
    assert not after["products"] and after["vocabulary_version"] != version


def app_for(db, catalog):
    wh, _, _, user = catalog
    opening(db, *catalog)
    seed_authority(db, user.id, "inventory:read")
    claims = {"sub": str(user.id), "permissions": ["inventory:read"]}
    wh_id = wh.id
    db.commit()

    def session():
        db.rollback()
        try:
            yield db
        finally:
            db.rollback()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: claims
    return app, wh_id, claims


def test_read_only_http(db, catalog):
    app, wh, claims = app_for(db, catalog)
    body = {"warehouse_id": wh, "text": "帮我出库两件 Genius 十八寸 一号 二十克"}
    with TestClient(app) as client:
        resp = client.post("/voice/search", json=body)
        assert resp.status_code == 200
        assert [b["on_hand"] for b in resp.json()["data"]["products"][0]["batches"]] == [7, 5]
        assert client.post("/voice/search", json={**body, "quantity": 1}).status_code == 422
        claims["sub"] = "777777"
        assert client.post("/voice/search", json=body).status_code == 403


def transcript(text, final=False):
    data = gzip.compress(json.dumps({"result": {"text": text}}).encode())
    return bytes((0x11, 0x93 if final else 0x91, 0x11, 0)) + struct.pack(">iI", -1 if final else 1, len(data)) + data


def test_stream_permissions_pcm_and_transcript(db, catalog, monkeypatch):
    app, wh, claims = app_for(db, catalog)
    frames = []
    config = SimpleNamespace(LOT_VOICE_ENABLED=False, LOT_VOICE_API_KEY="fixture", LOT_VOICE_RESOURCE="fixture")
    monkeypatch.setattr(stream, "get_settings", lambda: config)
    monkeypatch.setattr(stream, "get_current_user", lambda credentials: claims)

    class Provider:
        async def __aenter__(self):
            self.complete = asyncio.Event()
            return self

        async def __aexit__(self, *args):
            return False

        async def send(self, frame):
            frames.append(frame)
            if frame[1] == 0x22:
                self.complete.set()

        async def __aiter__(self):
            yield transcript("一")
            await self.complete.wait()
            yield transcript("一号", True)

    def provider(*args, **kwargs):
        from uuid import UUID
        assert UUID(kwargs["additional_headers"]["X-Api-Request-Id"]).version == 4
        return Provider()

    monkeypatch.setattr(stream, "connect", provider)
    with TestClient(app) as client:
        def pipe(origin="https://testserver"):
            return client.websocket_connect("wss://testserver/voice/stream", headers={"origin": origin})

        with pytest.raises(WebSocketDisconnect), pipe():
            pytest.fail("disabled stream accepted")
        config.LOT_VOICE_ENABLED = True
        with pytest.raises(WebSocketDisconnect), pipe("https://other"):
            pytest.fail("cross-site stream accepted")
        assert not frames
        with pipe() as ws:
            ws.send_json({"token": "fixture", "warehouse_id": wh})
            ws.send_bytes(bytes(3200))
            ws.send_text("end")
            assert ws.receive_json() == {"text": "一", "final": False}
            assert ws.receive_json() == {"text": "一号", "final": True}
        assert [f[1] for f in frames] == [0x10, 0x20, 0x22]
        body = json.loads(gzip.decompress(frames[0][8:]))
        assert body["audio"]["rate"] == 16000
        assert "genius" in body["request"]["corpus"]["context"]
        assert gzip.decompress(frames[1][8:]) == bytes(3200)
        assert gzip.decompress(frames[2][8:]) == b""
        claims["sub"] = "777777"
        with pipe() as ws:
            ws.send_json({"token": "fixture", "warehouse_id": wh})
            assert ws.receive()["type"] == "websocket.close"
        assert len(frames) == 3
        assert not stream._active


def test_invalid_pcm_and_missing_final():
    for packet in [b"bad", transcript("one")[:-2]]:
        with pytest.raises(ValueError):
            stream._decode(packet)

    async def receive():
        return {"type": "websocket.receive", "bytes": b"x"}

    with pytest.raises(ValueError):
        asyncio.run(stream._send_audio(SimpleNamespace(receive=receive), None))


def test_repeat_turn_supersedes_waiting_session(monkeypatch):
    class Socket:
        headers = {"origin": "https://test", "host": "test"}
        url = SimpleNamespace(scheme="wss")
        code = None

        async def accept(self):
            pass

        async def receive_text(self):
            return '{"token":"fixture","warehouse_id":1}'

        async def close(self, code=1000):
            self.code = code

    async def run():
        first, second = Socket(), Socket()
        ready = asyncio.Event()

        async def relay(ws, words):
            if ws is first:
                ready.set()
                await asyncio.Event().wait()

        monkeypatch.setattr(stream, "enabled", lambda: True)
        monkeypatch.setattr(stream, "_authorize", lambda *args: (42, []))
        monkeypatch.setattr(stream, "_relay", relay)
        old = asyncio.create_task(stream.stream(first, None, ()))
        await ready.wait()
        await stream.stream(second, None, ())
        await old
        assert first.code == 4001 and second.code == 1000
        assert not stream._active

    asyncio.run(asyncio.wait_for(run(), 2))


@pytest.mark.parametrize("spoken, model", [
    ("B1天才", "Super Double Drawn Genius Weft"),
    ("高级双层天才", "Super Double Drawn Double Genius Weft"),
    ("B 三单线加纱天才", "Standard Double Drawn Silk Genius Weft"),
    ("B3DEEP天才发帘", "Standard Double Drawn Deep Wave Genius Weft"),
    ("B1PU扣子发", "Super Double Drawn Invisible Clip In Hair"),
    ("标准DEEP天才发帘", "Standard Double Drawn Deep Wave Genius Weft"),
    ("好幅度平行", "Ultra Double Drawn Keratin Tip Hair"),
    ("50%幅度棒棒", "Ultra Double Drawn I Tip Hair"),
    ("五十幅度铁丝", "Ultra Double Drawn Nano Tip Hair"),
    ("极致贴发", "Ultra Double Drawn Tape Hair"),
    ("标准打孔", "Standard Double Drawn Double Genius Holes Weft"),
    ("标准迷你平型", "Standard Double Drawn Mini Keratin Tip Hair"),
    ("B3哑光棒棒", "Standard Double Drawn Mini I Tip Hair"),
    ("高级机织贴发", "Super Double Drawn Invisible Tape Weft"),
    ("B1无缝扣子发", "Super Double Drawn Invisible Clip In Hair"),
    ("标准三合片发帘", "Standard Double Drawn Volume Weft"),
    ("Thick Genius Weft 60g", "Super Double Drawn Genius Weft"),
])
def test_local_aliases_are_catalog_families(db, catalog, spoken, model):
    wh, sku, *_ = catalog
    db.get(CatalogProduct, sku.product_id).model = model
    db.flush()
    result = agent.query(db, wh.id, spoken + " 十八寸 一号")
    assert not result["pending"]
    assert [r["sku_id"] for r in result["products"]] == [sku.id]
    assert agent.query(db, wh.id, " ".join(result["replay_terms"]))["products"] == result["products"]
    assert not agent.query(db, wh.id, "补发片 一号")["products"]


def test_family_boundaries_and_ambiguous_names(db, catalog):
    wh, sku, *_ = catalog
    db.get(CatalogProduct, sku.product_id).model = "Standard Double Drawn Mini I Tip Hair"
    db.flush()
    assert not agent.query(db, wh.id, "棒棒")["products"]
    assert not agent.query(db, wh.id, "铁丝")["products"]
    assert agent.query(db, wh.id, "机织发帘")["pending"][0]["choices"] == ["Machine Weft", "Volume Weft"]
    assert agent.query(db, wh.id, "#一B 一克")["terms"] == ["#1B", "1g"]


@pytest.mark.parametrize("text", ["一号和一B号", "色号1或者色号1B", "#1 或 #1B", "一号色、一B色", "一和一B号"])
def test_color_union_with_exact_intersection(db, catalog, text):
    result = agent.query(db, catalog[0].id, text + "的十八寸二十克")
    assert not result["pending"]
    assert result["colors"] == ["#1", "#1B"]
    assert sorted(row["color"] for row in result["products"]) == ["#1", "#1B"]
    assert agent.query(db, catalog[0].id, " ".join(result["replay_terms"]))["products"] == result["products"]


def test_stock_batch_and_reservations(db, catalog):
    from app.inventory.models import Warehouse
    wh, sku, _, actor = catalog
    db.get(CatalogProduct, sku.product_id).model = "Standard Double Drawn Genius Weft"
    opening(db, *catalog, rows=(("FIRST", 7), ("A-01", 5)))
    op(db, wh, sku, actor, "freeze", "freeze", 7, reason="待检")
    line, _ = order(db, wh, sku, actor, "VOICE", 4)
    reserve_line(db, line.id, wh.id, 4, "reserve", actor.id)
    other = Warehouse(code="OTHER", name="其他仓")
    db.add(other)
    db.flush()

    def rows(phrase):
        result = agent.query(db, wh.id, phrase)
        assert not result["pending"]
        return result["products"]

    product, = rows("B3等级天才一号和一B号有库存的")
    assert (product["sku_id"], product["on_hand"], product["available"]) == (sku.id, 12, 1)
    assert rows("一号可用库存至少两件") == []
    assert rows("一号可用库存至少一克") == []
    assert rows("一号可用库存至少一件") == [product]
    assert rows("B3 天才 #1 有库存 20g") == [product]
    empty, = rows("一号有库存不对没库存")
    assert empty["sku_code"] == "SIZE-20" and empty["on_hand"] == 0
    assert rows("一号有可用库存") == [product]
    assert rows("一号库存大于十件可用库存等于一件") == [product]
    assert not rows("一号批次号是FIRST的有可用库存")
    frozen, = rows("一号批次号是FIRST的有库存的")
    assert frozen["on_hand"] == 7 and frozen["available"] == 0
    batch, = rows("一号批次号是A杠零一可用库存大于零")
    assert batch["matched_batch"] == "A-01"
    assert batch["on_hand"] == 5 and batch["available"] == 1
    assert batch["batches"] == [{"batch_no": "A-01", "on_hand": 5}]
    assert rows("批次号 A-01 库存>5") == []
    assert rows("批次号 A-0") == []
    assert not agent.query(db, other.id, "批次号 A-01 没有库存")["products"]
    zero, = rows("一B号没库存")
    assert zero["color"] == "#1B" and zero["on_hand"] == zero["available"] == 0
    for bad in ("批次号", "批次号是A-01_2", "批次号A-"):
        with pytest.raises(ValueError):
            rows(bad)


def test_stock_quantity_grammar_and_typed_keywords(db, catalog):
    wh, sku, *_ = catalog
    product = db.get(CatalogProduct, sku.product_id)
    product.model = "Standard Double Drawn Genius Weft"
    product.display_name = "浓密发帘"
    db.flush()
    opening(db, *catalog)
    def query(text):
        return agent.query(db, wh.id, text, typed=True)
    result = query("B3 天才 有库存 18 #1")
    assert result["terms"] == ["Standard Double Drawn", "Genius Weft", '18"', "#1", "库存>0"]
    assert [p["sku_id"] for p in result["products"]] == [sku.id]
    assert query("天才 加厚")["products"] == []
    assert query("天才 浓密")["products"]
    assert query("一号库存有十件以上")["products"] == result["products"]
    assert query("一号库存还有5件以上")["products"] == result["products"]
    assert query("可用库存是5件以下")["terms"] == ["可用库存<=5件"]
    assert len(query("一号有多少库存")["products"]) == 2
    assert query("批次号A01一号")["terms"] == ["#1", "批次号 A01"]
    conflict = query("批次号 FIRST 批次号 SECOND")
    assert conflict["pending"][0]["choices"] == ["批次号 FIRST", "批次号 SECOND"]
    assert query(conflict["pending"][0]["choices"][1])["products"][0]["matched_batch"] == "SECOND"
    ambiguous = query("一号和一币号有库存")
    assert ambiguous["pending"][0]["union_term"] == 0
    assert query("颜色为一号和一B号")["colors"] == ["#1", "#1B"]


def test_search_accounts_for_picks_without_double_counting_reservations(db, catalog):
    from app.lot_inventory import codes, picks
    from app.lot_inventory.schemas import PickInput
    wh, sku, _, actor = catalog
    opening(db, *catalog)
    line, shipment = order(db, wh, sku, actor, "SEARCH-PICK", 7)
    reserve_line(db, line.id, wh.id, 2, "partial", actor.id)
    picks.confirm(db, shipment, PickInput(request_id="pick", code=codes.make_code(sku.code, "FIRST"),
                                        invoice_item_id=line.id, quantity=5), actor.id, "station")
    product, = agent.query(db, wh.id, "一号有可用库存")["products"]
    assert product["available"] == 7
    assert not agent.query(db, wh.id, "一号可用库存大于七件")["products"]
    first, = agent.query(db, wh.id, "一号批次号FIRST有可用库存")["products"]
    assert first["available"] == 2
