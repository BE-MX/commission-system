"""Portal video approval using the isolated SQLite catalog and local asset store."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from test_product_images import images, catalog, managed, auth_context, portal_metadata
from app.asset.models import Asset, AssetPermission
from app.auth.dependencies import get_current_user
from app.core.database import get_db
from app.core.storage.cos import StorageError
from app.core.storage.models import StorageTransfer
from app.portal import video_service as service
from app.portal.admin_router import router
from app.portal.errors import PortalError
from app.portal.models import AuditEvent, CatalogItem, OrderPortalColorVideo, ProductFamily
from app.portal.schemas import ColorVideoBatchBind, ColorVideoBindItem

ADMIN = "/api/portal/admin/v1"
CONTENT = b"0123456789abcdef"


def family(db, site_id, code, **options):
    row = ProductFamily(site_id=site_id, code=code, display_name=code, sale_unit="pack",
        unit_weight_grams=20, min_qty=1, step_qty=1, out_of_stock_below=0,
        allowed_grades=list(service.GRADES), status="enabled", **options)
    db.add(row)
    db.flush()
    return row


def product(ctx, group, grade, color="#A/1"):
    row = CatalogItem(site_id=ctx.site.id, family_id=group.id, grade=grade, product_kind="hair",
        source_namespace="okki:test", product_id="101", sku_id=uuid4().hex, standard_fingerprint="a"*64,
        standard_json={"color": color}, color_name="Alias", display_name="Hair", status="published",
        inventory_unit="g", sale_unit="pack", conversion_factor=20)
    ctx.db.add(row)
    ctx.db.flush()
    return row


def asset(db, name):
    ext = name.rsplit(".", 1)[1]
    row = Asset(file_name=name, file_type="video" if ext == "mp4" else "image", file_format=ext,
        storage_path=uuid4().hex + "." + ext, file_size=len(CONTENT), uploader_id=1, status="latest")
    db.add(row)
    db.flush()
    db.add(AssetPermission(asset_id=row.id, permission_group="all", allow_preview=1, allow_download=1))
    db.flush()
    return row


def pair(db, grade="standard", color="a-1", code="genius_weft"):
    stem = f"portal_video__{code}__{grade}__{color}"
    return asset(db, stem + ".mp4"), asset(db, stem + ".jpg")


@pytest.fixture
def case(images, tmp_path):
    ctx, item, *_ = images
    db = ctx.db
    small = family(db, ctx.site.id, "genius_weft_20g")
    large = family(db, ctx.site.id, "genius_weft_50g")
    large.unit_weight_grams = 50
    item.family_id, item.grade, item.standard_json = small.id, "standard", {"color": "#A/1"}
    video, cover = pair(db)
    (tmp_path / video.storage_path).write_bytes(CONTENT)
    db.commit()
    return SimpleNamespace(ctx=ctx, db=db, small=small, large=large, item=item, video=video, cover=cover)


def preview(case):
    data = service.batch_preview(case.db, 1)
    case.db.commit()
    return data


def selection(items):
    return [{field: item[field] for field in ColorVideoBindItem.model_fields} for item in items]


def bind(case, items):
    result = service.batch_bind(case.db, 1, ColorVideoBatchBind(items=selection(items), reason="Approved"))
    case.db.commit()
    return result


def events(db):
    return db.scalars(select(AuditEvent).where(AuditEvent.object_type == "color_video")
                      .order_by(AuditEvent.id)).all()


def test_expansion_read_only_approval_and_replacement(case):
    db = case.db
    first, = preview(case)["items"]
    assert first["family_code"] == "genius_weft_20g" and first["color_code"] == "#A/1"
    assert first["color_key"] == "a-1" and first["action"] == "create"
    product(case.ctx, case.large, "standard")
    product(case.ctx, case.small, "standard", "A-1")
    db.commit()
    rows = preview(case)["items"]
    assert [row["family_code"] for row in rows] == ["genius_weft_20g", "genius_weft_50g"]
    assert not events(db) and db.scalar(select(OrderPortalColorVideo)) is None
    created = bind(case, rows)
    assert {event.trace_id for event in events(db)} == {created["trace_id"]}
    assert [event.action for event in events(db)] == ["color_video.bound"] * 2
    same = preview(case)["items"]
    assert all(row["action"] == "unchanged" and row["row_version"] == 1 for row in same)
    bind(case, same)
    assert len(events(db)) == 2
    assert not service.list_color_videos(db, 1, missing_only=True)["items"]
    case.video.current_version_id = 123
    db.commit()
    assert len(service.list_color_videos(db, 1, missing_only=True)["items"]) == 2
    changed = preview(case)["items"]
    assert all(row["action"] == "update" for row in changed)
    updated, = bind(case, changed[:1])["items"]
    assert updated == {"action": "update", "public_id": same[0]["public_id"], "row_version": 2}
    assert events(db)[-1].action == "color_video.replaced"
    assert events(db)[-1].safe_diff_json["previous_video_reference"] == first["video_reference"]
    assert [row["family_code"] for row in service.list_color_videos(db, 1, missing_only=True)["items"]] == [
        "genius_weft_50g"]
    with pytest.raises(PortalError) as error:
        bind(case, changed[::-1])
    assert error.value.status == 409
    assert [row.row_version for row in db.scalars(select(OrderPortalColorVideo).order_by(OrderPortalColorVideo.id))] == [2, 1]
    assert len(events(db)) == 3


def test_database_unique_target(case):
    bind(case, preview(case)["items"])
    db = case.db
    row = db.scalar(select(OrderPortalColorVideo))
    db.add(OrderPortalColorVideo(**{key: getattr(row, key) for key in (
        "site_id", "family_id", "grade", "color_key", "color_code", "shot_grade", "video_asset_id", "cover_asset_id")}))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_old_preview_cannot_replace_recreated_binding(case):
    original, = bind(case, preview(case)["items"])["items"]
    case.video.current_version_id = 2
    case.db.commit()
    old, = preview(case)["items"]
    assert old["action"] == "update"
    service.unbind(case.db, 1, original["public_id"], 1, "Remove")
    case.video.current_version_id = 3
    case.db.commit()
    replacement, = bind(case, preview(case)["items"])["items"]
    assert replacement["public_id"] != old["public_id"]
    assert replacement["row_version"] == old["expected_version"] == 1
    case.video.current_version_id = 2
    case.db.commit()
    with pytest.raises(PortalError) as error:
        bind(case, [old])
    assert error.value.status == 409 and error.value.code == "VERSION_CONFLICT"
    assert case.db.scalar(select(OrderPortalColorVideo.video_asset_id)) != old["video_reference"]
    assert len(events(case.db)) == 3


@pytest.mark.parametrize("missing", ["video", "cover"])
def test_managed_pair_requires_both_transfer_records(case, client, monkeypatch, missing):
    db = case.db
    StorageTransfer.__table__.create(db.get_bind())
    monkeypatch.setattr(service.transfers, "managed", lambda domain: True)
    monkeypatch.setattr(service.transfers, "get_settings", lambda: SimpleNamespace(
        COS_INSTANCE_ID="owner", COS_LOCAL_OWNER="owner"))
    for asset_row in (case.video, case.cover):
        key = asset_row.storage_path
        db.add(StorageTransfer(id=service.transfers.transfer_id("asset", key), domain="asset",
            object_key=key, source_instance="owner", file_size=len(CONTENT), sha256="a" * 64,
            content_type="video/mp4" if asset_row is case.video else "image/jpeg", status="ready"))
    db.commit()
    bind(case, preview(case)["items"])
    before = preview(case)["items"]
    key = getattr(case, missing).storage_path
    db.delete(db.get(StorageTransfer, service.transfers.transfer_id("asset", key)))
    db.commit()
    result = preview(case)
    assert not result["items"] and result["conflicts"][0]["reason"] == service.SYNC_PENDING
    row, = service.list_color_videos(db, 1, missing_only=True)["items"]
    assert row["missing"] and row["video_asset_id"] is None and row["cover_asset_id"] is None
    with pytest.raises(PortalError) as error:
        bind(case, before)
    assert error.value.status == 409 and error.value.message == service.SYNC_PENDING
    assert len(events(db)) == 1
    if missing == "video":
        response = client.get(f"{ADMIN}/video-assets/{case.video.id}/preview")
        assert response.status_code == 409 and response.json()["message"] == service.SYNC_PENDING


def test_removed_shot_grade_makes_borrowed_video_missing(case):
    case.item.grade = "super"
    case.db.commit()
    saved, = bind(case, preview(case)["items"])["items"]
    assert not service.list_color_videos(case.db, 1, missing_only=True)["items"]
    case.small.allowed_grades = ["super"]
    case.db.commit()
    row, = service.list_color_videos(case.db, 1, missing_only=True)["items"]
    assert row["public_id"] == saved["public_id"] and row["grade"] == "super"
    assert row["missing"] and row["video_asset_id"] is None and row["cover_asset_id"] is None


def test_bulk_reads_release_authority_and_do_not_lock_media(case):
    db = case.db
    for number in range(2, 12):
        product(case.ctx, case.small, "standard", str(number))
        pair(db, color=str(number))
    db.commit()
    observed = []

    def track(state):
        if not state.is_select or state.bind_mapper is None:
            return
        if state.bind_mapper.class_ not in (Asset, CatalogItem, OrderPortalColorVideo, ProductFamily):
            return
        scope = db.info.get("portal_authority_scope")
        observed.append((scope is not None and scope[0] is db.get_transaction(),
                         state.statement._for_update_arg is not None))

    event.listen(db, "do_orm_execute", track)
    try:
        rows = preview(case)["items"]
        assert len(rows) == 11 and 0 < len(observed) < 11
        assert set(observed) == {(False, False)}
        observed.clear()
        bind(case, rows)
        assert 0 < len(observed) < 11 and any(held and locked for held, locked in observed)
        observed.clear()
        listed = service.list_color_videos(db, 1)["items"]
        assert len(listed) == 11 and 0 < len(observed) < 11
        assert set(observed) == {(False, False)}
    finally:
        event.remove(db, "do_orm_execute", track)


@pytest.mark.parametrize("read", [service.batch_preview, service.list_color_videos])
def test_read_rechecks_permission_after_unlocked_scan(case, monkeypatch, read):
    original = service.admin.employee_principal
    checked = False

    def revoke(db, actor, permission):
        nonlocal checked
        if permission == "asset:admin":
            if checked:
                raise PortalError("ACTION_FORBIDDEN", "Revoked", 403)
            checked = True
        return original(db, actor, permission)

    monkeypatch.setattr(service.admin, "employee_principal", revoke)
    with pytest.raises(PortalError) as error:
        read(case.db, 1)
    assert error.value.status == 403


@pytest.mark.parametrize("shot,other", [("standard", "super"), ("super", "standard")])
def test_own_grade_wins_and_ultra_never_borrows(case, shot, other):
    db = case.db
    if shot == "super":
        for row in (case.video, case.cover):
            row.file_name = row.file_name.replace("standard", "super")
    product(case.ctx, case.small, "super")
    product(case.ctx, case.small, "ultra")
    db.commit()
    rows = {row["grade"]: row for row in preview(case)["items"]}
    assert set(rows) == {shot, other}
    assert rows[other]["borrowed"] and not rows[shot]["borrowed"]
    assert rows[other]["shot_grade"] == shot
    with pytest.raises(PortalError):
        bind(case, [{**rows[other], "grade": "ultra"}])
    bind(case, [rows[other]])
    assert events(db)[0].safe_diff_json["borrowed"] is True
    borrowed = next(row for row in preview(case)["items"] if row["grade"] == other)
    pair(db, other)
    pair(db, "ultra")
    db.commit()
    with pytest.raises(PortalError) as error:
        bind(case, [borrowed])
    assert error.value.status == 409
    rows = preview(case)["items"]
    assert len(rows) == 3 and all(row["grade"] == row["shot_grade"] and not row["borrowed"] for row in rows)
    assert next(row for row in rows if row["grade"] == other)["action"] == "update"


@pytest.mark.parametrize("change,reason", [
    ("duplicate", "同名"), ("duplicate_cover", "同名"), ("no_cover", "缺少"), ("size", "30 MB"),
    ("cover_size", "20 MB"), ("permission", "权限"), ("pending", "正在同步"), ("cover_pending", "正在同步"),
    ("accessory", "头发产品族"), ("grade", "档次"), ("unpublished", "没有在售商品"),
    ("color", "没有在售商品"), ("bad_name", "文件名"), ("key", "路径"), ("format", "格式"),
])
def test_preview_conflicts_and_confirmation_recheck(case, monkeypatch, change, reason):
    db = case.db
    before = preview(case)["items"]
    if change == "duplicate":
        asset(db, case.video.file_name)
    elif change == "duplicate_cover":
        asset(db, case.cover.file_name)
    elif change == "no_cover":
        case.cover.status = "offline"
    elif change == "size":
        case.video.file_size = service.VIDEO_MAX_BYTES + 1
    elif change == "cover_size":
        case.cover.file_size = service.image_service.MAX_BYTES + 1
    elif change == "permission":
        db.get(AssetPermission, case.cover.id).allow_download = 0
    elif change in {"pending", "cover_pending"}:
        pending = (case.video if change == "pending" else case.cover).storage_path
        monkeypatch.setattr(service.transfers, "snapshot",
            lambda db, domain, key: {"status": "pending"} if key == pending else None)
    elif change == "accessory":
        case.small.option_axes_json = [{"label": "Size"}]
        case.large.status = "disabled"
    elif change == "grade":
        case.small.allowed_grades = case.large.allowed_grades = ["ultra"]
    elif change == "unpublished":
        case.item.status = "draft"
    elif change == "color":
        case.item.standard_json = {"color": "2"}
    elif change == "bad_name":
        case.video.file_name = "portal_video__bad.mp4"
    elif change == "key":
        case.cover.storage_path = "../bad.jpg"
    elif change == "format":
        case.video.file_format = "avi"
    db.commit()
    result = preview(case)
    assert result["items"] == [] and reason in result["conflicts"][0]["reason"]
    with pytest.raises(PortalError) as error:
        bind(case, before)
    assert error.value.status == 409
    assert not events(db) and db.scalar(select(OrderPortalColorVideo)) is None


@pytest.mark.parametrize("change", ["video", "cover", "offline", "permission", "private", "duplicate", "created",
                                    "wrong_pair", "wrong_grade", "wrong_family"])
def test_second_conflict_leaves_first_unbound(case, change):
    db = case.db
    product(case.ctx, case.small, "standard", "2")
    video, cover = pair(db, color="2")
    db.commit()
    rows = preview(case)["items"]
    assert len(rows) == 2
    if change in {"video", "cover"}:
        (video if change == "video" else cover).current_version_id = 42
    elif change == "offline":
        video.status = "offline"
    elif change == "permission":
        db.get(AssetPermission, video.id).allow_preview = 0
    elif change == "private":
        db.get(AssetPermission, cover.id).permission_group = "specific"
    elif change == "duplicate":
        rows[1] = rows[0]
    elif change == "created":
        bind(case, rows[1:])
    elif change == "wrong_pair":
        for key in ("cover_reference", "cover_asset_id"):
            rows[1][key] = rows[0][key]
    elif change == "wrong_grade":
        rows[1]["shot_grade"] = "ultra"
    elif change == "wrong_family":
        rows[1]["family_public_id"] = str(uuid4())
    db.commit()
    with pytest.raises(PortalError) as error:
        bind(case, rows)
    assert error.value.status == 409
    db.commit()
    assert list(db.scalars(select(OrderPortalColorVideo.color_key))) == (["2"] if change == "created" else [])
    assert len(events(db)) == int(change == "created")


@pytest.fixture
def client(case):
    app = FastAPI()
    app.include_router(router, prefix=ADMIN)
    app.dependency_overrides[get_current_user] = lambda: {"sub": "1", "roles": ["super_admin"]}
    app.dependency_overrides[get_db] = lambda: case.db
    with TestClient(app) as http:
        yield http


def test_admin_http_binding_filters_and_unbind(case, client):
    path = ADMIN + "/color-videos"
    assert client.post(path + "/batch-preview", json={"product_code": "other"}).json()["data"]["items"] == []
    response = client.post(path + "/batch-preview", json={})
    assert response.headers["cache-control"] == "private, no-store"
    body = {"items": selection(response.json()["data"]["items"])}
    assert client.post(path + "/batch-bind", json=body).status_code == 422
    body["reason"] = "Approve"
    saved, = client.post(path + "/batch-bind", json=body).json()["data"]["items"]
    assert client.post(path + "/batch-bind", json=body).status_code == 409
    row, = client.get(path + "?family_code=genius_weft_20g&grade=standard").json()["data"]["items"]
    assert not row["missing"] and row["public_id"] == saved["public_id"]
    for query in ("missing_only=true", "family_code=genius_weft_50g", "grade=ultra"):
        assert not client.get(path + "?" + query).json()["data"]["items"]
    url = path + "/" + row["public_id"]
    def remove(version, reason="Remove"):
        return client.request("DELETE", url, json={"reason": reason}, headers={"If-Match": f'"{version}"'})
    assert remove(1, "  ").status_code == 422
    assert remove(2).status_code == 409
    assert case.db.scalar(select(OrderPortalColorVideo)) is not None
    assert remove(1).status_code == 200
    assert case.db.scalar(select(OrderPortalColorVideo)) is None
    assert [event.action for event in events(case.db)] == ["color_video.bound", "color_video.unbound"]
    assert events(case.db)[-1].reason == "Remove"


def test_out_of_range_asset_id_is_unavailable(case, client):
    oversized = "9" * 20
    assert client.get(f"{ADMIN}/video-assets/{oversized}/preview").status_code == 404
    row, = preview(case)["items"]
    with pytest.raises(PortalError) as error:
        bind(case, [{**row, "video_asset_id": oversized}])
    assert error.value.status == 409 and not events(case.db)


@pytest.mark.parametrize("denied", ["portal_site:admin", "asset:admin"])
def test_preview_requires_both_live_permissions(case, client, monkeypatch, denied):
    original = service.admin.employee_principal
    def check(db, actor, permission):
        if permission == denied:
            raise PortalError("ACTION_FORBIDDEN", "Denied", 403)
        return original(db, actor, permission)
    monkeypatch.setattr(service.admin, "employee_principal", check)
    response = client.get(f"{ADMIN}/video-assets/{case.video.id}/preview")
    assert response.status_code == 403 and response.headers["cache-control"] == "private, no-store"
    assert client.post(ADMIN + "/color-videos/batch-preview", json={}).status_code == 403


def test_http_range_releases_locks_before_io(case, client, monkeypatch):
    original = service.transfers.response
    def check(*args):
        assert not case.db.in_transaction()
        return original(*args)
    monkeypatch.setattr(service.transfers, "response", check)
    url = f"{ADMIN}/video-assets/{case.video.id}/preview"
    response = client.get(url, headers={"Range": "bytes=2-5"})
    assert response.status_code == 206 and response.content == CONTENT[2:6]
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-range"] == "bytes 2-5/16"
    monkeypatch.setattr(service.transfers, "snapshot", lambda *args: {"status": "running"})
    response = client.get(url)
    assert response.status_code == 409 and service.SYNC_PENDING in response.json()["message"]


@pytest.mark.parametrize("failure,status", [(HTTPException(404), 404), (HTTPException(502), 503),
                                             (StorageError("private detail"), 503)])
def test_preview_storage_errors_are_safe(case, client, monkeypatch, failure, status):
    def fail(*args):
        raise failure
    monkeypatch.setattr(service.transfers, "response", fail)
    response = client.get(f"{ADMIN}/video-assets/{case.video.id}/preview")
    assert response.status_code == status and "private detail" not in response.text
    assert response.json()["data"]["error_code"] == ("VIDEO_UNAVAILABLE" if status == 404 else "VIDEO_STORAGE_UNAVAILABLE")
