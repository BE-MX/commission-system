"""Customer reads use real portal sessions, grants and approved local media."""
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event, select

from test_color_videos import (CONTENT, auth_context, bind, case, catalog, images, managed,
                               portal_metadata, preview, product)
from app.asset.models import Asset, AssetPermission
from app.core.database import get_db
from app.core.storage import transfers
from app.core.storage.cos import StorageError, file_digest
from app.core.storage.models import StorageTransfer
from app.portal import access_policy, image_service, router
from app.portal.errors import PortalError
from app.portal.models import CatalogGrant, OrderPortalColorVideo

CATALOG = "/api/portal/v1/catalog"
DETAIL = CATALOG + "/families/genius_weft_20g"


@pytest.fixture
def customer(case, images, tmp_path, monkeypatch):
    ctx = case.ctx
    ctx.access.can_view_price = ctx.access.can_order = False
    case.item.standard_json = {"color": "#A/1", "length": "20", "weight": "20",
                               "model_key": "model:101", "color_key": "color:1"}
    path = tmp_path / case.cover.storage_path
    Image.new("RGB", (320, 160), "navy").save(path)
    case.cover.file_size = path.stat().st_size
    case.db.commit()
    saved, = bind(case, preview(case)["items"])["items"]
    base = f"{CATALOG}/videos/{saved['public_id']}"
    case.url, case.poster = base + "?version=1", base + "/poster?version=1"
    ctx.settings.PORTAL_TRUSTED_PROXY_IPS = ["127.0.0.1"]
    monkeypatch.setattr(router, "get_settings", lambda: ctx.settings)
    app = FastAPI()
    app.include_router(router.router, prefix="/api/portal/v1")
    app.dependency_overrides[get_db] = lambda: case.db
    with TestClient(app, base_url=ctx.settings.PORTAL_ORIGIN, client=("127.0.0.1", 1234),
                    headers={"X-Real-IP": "203.0.113.1"}, follow_redirects=False) as client:
        client.cookies.set(router.cookie_name("session"), images[-1])
        yield client


def assert_private(response, case):
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "location" not in response.headers
    raw = response.content + str(response.headers).encode()
    for value in (case.video.storage_path, case.cover.storage_path, "storage_path", "myqcloud.com", "/uploads/assets"):
        assert value.encode() not in raw


def assert_unavailable(response, status=404):
    assert response.status_code == status
    assert response.json()["data"]["error_code"] == (
        "VIDEO_STORAGE_UNAVAILABLE" if status == 503 else "VIDEO_UNAVAILABLE")
    assert response.json()["message"] == "Video is temporarily unavailable."
    assert response.text.isascii()


def test_login_required(customer, case):
    customer.cookies.clear()
    for url in (case.url, case.poster):
        assert customer.get(url).status_code == 401


def test_revoked_session_and_invalid_customer_binding(customer, case, monkeypatch):
    def invalid_binding(*args):
        raise PortalError("ASSIGNMENT_CHANGED", "Assignment changed.")

    with monkeypatch.context() as patch:
        patch.setattr(access_policy, "validate_binding", invalid_binding)
        assert_unavailable(customer.get(case.url))
    case.ctx.access.auth_version += 1
    case.db.commit()
    assert customer.get(case.poster).status_code == 401


def test_empty_local_video_fails_before_streaming(customer, case, tmp_path):
    (tmp_path / case.video.storage_path).write_bytes(b"")
    assert_unavailable(customer.get(case.url), 503)


@pytest.mark.parametrize("header,status", [("invalid", 400), ("bytes=999-", 416)])
def test_rejected_ranges_keep_private_headers(customer, case, header, status):
    response = customer.get(case.url, headers={"Range": header})
    assert response.status_code == status
    assert_private(response, case)


def test_invalid_catalog_does_not_disclose_video_existence(customer, case):
    case.item.standard_json = {"color": "#A/1"}
    case.db.commit()
    for url in (case.url, case.poster):
        assert_unavailable(customer.get(url))


def test_every_range_uses_live_grants_and_releases_locks(customer, case, monkeypatch):
    original = transfers.response
    reads = []

    def check(*args):
        assert not case.db.in_transaction()
        reads.append(args[0])
        return original(*args)

    monkeypatch.setattr(transfers, "response", check)
    response = customer.get(case.url)
    assert response.status_code == 200 and response.content == CONTENT
    assert response.headers["content-type"] == "video/mp4"
    assert_private(response, case)
    part = customer.get(case.url, headers={"Range": "bytes=2-5"})
    assert part.status_code == 206 and part.content == CONTENT[2:6]
    assert part.headers["content-range"] == "bytes 2-5/16"
    assert_private(part, case)
    case.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == case.item.id)).status = "disabled"
    case.db.commit()
    assert_unavailable(customer.get(case.url, headers={"Range": "bytes=6-9"}))
    assert reads == ["asset", "asset"]


@pytest.mark.parametrize("change", ["family", "disabled", "grade", "color", "unpublished", "version",
                                    "allowed_grades", "video", "cover", "private_video", "private_cover", "offline"])
def test_invalid_pair_or_scope_hides_both_resources(customer, case, change):
    if change == "family":
        case.small.status = "disabled"
    elif change == "disabled":
        case.db.scalar(select(OrderPortalColorVideo)).status = "disabled"
    elif change == "grade":
        case.item.grade = "super"
    elif change == "color":
        case.item.standard_json = {**case.item.standard_json, "color": "Other"}
    elif change == "unpublished":
        case.item.status = "draft"
    elif change == "version":
        case.db.scalar(select(OrderPortalColorVideo)).row_version += 1
    elif change == "allowed_grades":
        case.small.allowed_grades = ["super"]
    elif change in ("video", "cover"):
        getattr(case, change).current_version_id = 123
    elif change == "offline":
        case.video.status = "offline"
    else:
        asset = case.video if change == "private_video" else case.cover
        case.db.scalar(select(AssetPermission).where(AssetPermission.asset_id == asset.id)).allow_download = 0
    case.db.commit()
    for url in (case.url, case.poster):
        assert_unavailable(customer.get(url))
    if change in ("disabled", "grade", "color", "video", "cover", "private_video", "private_cover", "offline"):
        variant, = customer.get(DETAIL).json()["data"]["variants"]
        assert variant["video_url"] is variant["video_poster_url"] is None


@pytest.mark.parametrize("operation", ["snapshot", "response", "materialize"])
@pytest.mark.parametrize("failure,status", [(HTTPException(404, "文件已删除"), 404),
                                            (HTTPException(503, "云端文件暂时无法读取"), 503),
                                            (StorageError("private.myqcloud.com/路径"), 503)])
def test_storage_failures_are_safe(customer, case, monkeypatch, operation, failure, status):
    def fail(*args):
        raise failure

    monkeypatch.setattr(transfers, operation, fail)
    response = customer.get(case.poster if operation == "materialize" else case.url)
    assert_unavailable(response, status)
    assert_private(response, case)


def test_managed_storage_checks_pair_before_reading_cache(customer, case, monkeypatch, tmp_path):
    db = case.db
    StorageTransfer.__table__.create(db.get_bind())
    monkeypatch.setattr(transfers, "managed", lambda domain: True)
    monkeypatch.setattr(transfers, "get_settings", lambda: SimpleNamespace(
        COS_INSTANCE_ID="reader", COS_LOCAL_OWNER="owner"))
    calls = []

    def cached(domain, key):
        assert not db.in_transaction()
        calls.append(key)
        return tmp_path / key

    monkeypatch.setattr(transfers, "cached_path", cached)
    for asset in (case.video, case.cover):
        key = asset.storage_path
        size, digest = file_digest(tmp_path / key)
        db.add(StorageTransfer(id=transfers.transfer_id("asset", key), domain="asset", object_key=key,
            source_instance="owner", file_size=size, sha256=digest, status="ready",
            content_type="video/mp4" if asset is case.video else "image/jpeg"))
    db.commit()
    bind(case, preview(case)["items"])
    variant, = customer.get(DETAIL).json()["data"]["variants"]
    assert not calls
    url = variant["video_url"]
    response = customer.get(url, headers={"Range": "bytes=0-3"})
    assert response.status_code == 206 and response.content == CONTENT[:4]
    assert_private(response, case)
    cover = db.get(StorageTransfer, transfers.transfer_id("asset", case.cover.storage_path))
    cover.sha256 = "0" * 64
    db.commit()
    assert_unavailable(customer.get(url))
    db.delete(cover)
    db.commit()
    assert_unavailable(customer.get(url), 503)
    variant, = customer.get(DETAIL).json()["data"]["variants"]
    assert variant["video_url"] is variant["video_poster_url"] is None
    assert calls == [case.video.storage_path]


def test_detail_shares_lengths_and_keeps_borrowed_media_private(customer, case):
    for grade, length, color in (("standard", "22", "A-1"), ("super", "24", "#A/1"), ("ultra", "26", "#A/1")):
        item = product(case.ctx, case.small, grade, color)
        item.standard_json = {**case.item.standard_json, "length": length, "color": color}
        case.db.add(CatalogGrant(access_id=case.ctx.access.id, catalog_item_id=item.id))
    case.db.commit()
    bind(case, preview(case)["items"])
    reads = []

    def track(state):
        if state.is_select and state.bind_mapper and state.bind_mapper.class_ in (OrderPortalColorVideo, Asset):
            reads.append(state.bind_mapper.class_)

    event.listen(case.db, "do_orm_execute", track)
    try:
        response = customer.get(DETAIL)
    finally:
        event.remove(case.db, "do_orm_execute", track)
    assert response.status_code == 200
    assert reads.count(OrderPortalColorVideo) == 1 and reads.count(Asset) <= 2
    assert_private(response, case)
    assert not any(key in response.text for key in ("shot_grade", "borrowed", "asset_id", "reference"))
    first, longer, borrowed, missing = response.json()["data"]["variants"]
    assert first["length"] != longer["length"]
    assert first["video_url"] == longer["video_url"] == case.url
    assert first["video_poster_url"] == longer["video_poster_url"] == case.poster
    assert borrowed["grade"] == "super" and borrowed.keys() == first.keys()
    assert borrowed["video_url"] != case.url
    assert customer.get(borrowed["video_url"]).content == CONTENT
    assert customer.get(borrowed["video_poster_url"]).status_code == 200
    assert missing["video_url"] is missing["video_poster_url"] is None
    case.small.allowed_grades = ["super"]
    case.db.commit()
    assert_unavailable(customer.get(borrowed["video_url"]))


def test_accessory_detail_omits_video_fields(customer, case):
    case.small.option_axes_json = [{"label": "Material", "values": ["Nylon"]}]
    case.small.allowed_grades = []
    case.item.grade, case.item.product_kind, case.item.option_values_json = None, "accessory", ["Nylon"]
    case.db.commit()
    variant, = customer.get(DETAIL).json()["data"]["variants"]
    assert "video_url" not in variant and "video_poster_url" not in variant
    assert_unavailable(customer.get(case.url))


@pytest.mark.parametrize("size,width", [("thumb", 96), ("full", 320)])
def test_poster_jpeg(customer, case, size, width):
    response = customer.get(case.poster + "&size=" + size)
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    assert response.headers["content-security-policy"] == "default-src 'none'"
    assert_private(response, case)
    with Image.open(BytesIO(response.content)) as decoded:
        assert decoded.format == "JPEG" and decoded.width == width


@pytest.mark.parametrize("change", ["binding", "asset", "revoke"])
def test_poster_rechecks_after_render(customer, case, monkeypatch, change):
    original = image_service.render

    def render(*args, **kwargs):
        assert not case.db.in_transaction()
        content = original(*args, **kwargs)
        if change == "binding":
            case.db.scalar(select(OrderPortalColorVideo)).row_version += 1
        elif change == "asset":
            case.cover.current_version_id = 42
        else:
            case.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == case.item.id)).status = "disabled"
        case.db.commit()
        return content

    monkeypatch.setattr(image_service, "render", render)
    response = customer.get(case.poster)
    if change == "revoke":
        assert_unavailable(response)
    else:
        assert response.status_code == 409 and response.json()["data"]["error_code"] == "VIDEO_CHANGED"
