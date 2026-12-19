"""Color video DDL and transactions on the opt-in, test-owned MySQL process only."""
from pathlib import Path
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from test_mysql_images import image_schema
from app.asset.models import Asset, AssetPermission
from app.portal import video_service as service
from app.portal.errors import PortalError
from app.portal.models import AuditEvent, CatalogItem, OrderPortalColorVideo, ProductFamily
from app.portal.schemas import ColorVideoBatchBind, ColorVideoBindItem


def _upload_pair(db, actor, code, shot):
    for kind, ext in (("video", "mp4"), ("image", "jpg")):
        asset = Asset(file_name=f"portal_video__{code}__{shot}__1.{ext}", file_type=kind,
            file_format=ext, file_size=16, storage_path=uuid4().hex + "." + ext,
            uploader_id=actor, status="latest")
        db.add(asset)
        db.flush()
        db.add(AssetPermission(asset_id=asset.id, permission_group="all", allow_preview=1, allow_download=1))


@pytest.fixture
def videos(trade, image_schema, monkeypatch):
    monkeypatch.setattr(service.transfers, "managed", lambda domain: False)
    code = "weft_" + uuid4().hex[:10]
    with Session(trade.engine) as db:
        item = db.scalar(select(CatalogItem).where(CatalogItem.public_id == trade.item_id))
        family = ProductFamily(site_id=item.site_id, code=code, display_name="Weft", sale_unit="pack",
            unit_weight_grams=20, min_qty=1, step_qty=1, out_of_stock_below=0,
            allowed_grades=["standard", "super"], status="enabled")
        db.add(family)
        db.flush()
        item.family_id, item.grade, item.standard_json = family.id, "standard", {"color": "1"}
        db.add(CatalogItem(site_id=item.site_id, family_id=family.id, grade="super", product_kind="hair",
            source_namespace=item.source_namespace, product_id=item.product_id, sku_id=uuid4().hex,
            standard_json={"color": "1"}, standard_fingerprint="a" * 64, display_name="Weft",
            color_name="Black", status="published", inventory_unit="g", sale_unit="pack", conversion_factor=20))
        _upload_pair(db, trade.admin, code, "standard")
        family_id = family.id
        db.commit()
        try:
            yield db, trade.admin, code
        finally:
            db.rollback()
            rows = db.scalars(select(OrderPortalColorVideo).where(
                OrderPortalColorVideo.family_id == family_id)).all()
            for row in rows:
                service.unbind(db, trade.admin, row.public_id, row.row_version, "Test cleanup")
            db.commit()


def _preview(db, actor, code):
    result = service.batch_preview(db, actor, code)
    db.commit()
    assert not result["conflicts"]
    assert [row["grade"] for row in result["items"]] == ["standard", "super"]
    return [{field: row[field] for field in ColorVideoBindItem.model_fields} for row in result["items"]]


def _bind(db, actor, items):
    return service.batch_bind(db, actor, ColorVideoBatchBind(items=items, reason="Approve test videos"))


def test_mysql_video_migration_unique_key_and_guarded_downgrade(videos):
    db, actor, code = videos
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    migration = scripts.get_revision("307_portal_color_videos").module
    table = OrderPortalColorVideo.__table__
    assert migration.down_revision == "306_portal_accessory_families"
    assert inspect(db.get_bind()).has_table(table.name)
    first, _ = _preview(db, actor, code)
    saved, = _bind(db, actor, [first])["items"]
    row = db.scalar(select(OrderPortalColorVideo).where(OrderPortalColorVideo.public_id == saved["public_id"]))
    with Operations.context(MigrationContext.configure(db.connection())):
        with pytest.raises(RuntimeError, match="Color video bindings exist"):
            migration.downgrade()
    db.add(OrderPortalColorVideo(**{key: getattr(row, key) for key in (
        "site_id", "family_id", "grade", "color_key", "color_code", "shot_grade", "video_asset_id", "cover_asset_id")}))
    with pytest.raises(IntegrityError) as error:
        db.flush()
    assert error.value.orig.args[0] == 1062 and "uq_op_color_video_key" in str(error.value.orig)
    db.rollback()
    with db.get_bind().begin() as connection, Operations.context(MigrationContext.configure(connection)):
        migration.downgrade()
        assert not inspect(connection).has_table(table.name)
        migration.upgrade()
        assert {c["name"] for c in inspect(connection).get_columns(table.name)} == set(table.columns.keys())
        assert {tuple(c["column_names"]) for c in inspect(connection).get_unique_constraints(table.name)} == {
            ("public_id",), ("site_id", "family_id", "grade", "color_key")}


def test_mysql_video_batch_transaction_and_stale_version(videos):
    db, actor, code = videos
    items = _preview(db, actor, code)
    pending = _bind(db, actor, items)
    ids = [row["public_id"] for row in pending["items"]]
    bindings = select(OrderPortalColorVideo).where(OrderPortalColorVideo.public_id.in_(ids))
    audits = select(AuditEvent).where(AuditEvent.trace_id == pending["trace_id"])
    assert len(db.scalars(bindings).all()) == len(db.scalars(audits).all()) == 2
    with Session(db.get_bind()) as observer:
        assert observer.scalar(bindings) is None and observer.scalar(audits) is None
    db.rollback()
    assert db.scalar(bindings) is None and db.scalar(audits) is None
    db.rollback()

    committed = _bind(db, actor, items)
    db.commit()
    ids = [row["public_id"] for row in committed["items"]]
    video = db.get(Asset, int(items[0]["video_asset_id"]))
    video.current_version_id = 42
    db.commit()
    updates = _preview(db, actor, code)
    with Session(db.get_bind()) as editor:
        changed, = _bind(editor, actor, updates[1:])["items"]
        assert changed["row_version"] == 2
        editor.commit()
    with pytest.raises(PortalError) as error:
        _bind(db, actor, updates)
    assert error.value.status == 409 and error.value.code == "VERSION_CONFLICT"
    db.commit()
    rows = db.scalars(select(OrderPortalColorVideo).where(OrderPortalColorVideo.public_id.in_(ids))).all()
    assert {r.public_id: r.row_version for r in rows} == {ids[0]: 1, ids[1]: 2}
    events = db.scalars(select(AuditEvent).where(AuditEvent.object_public_id.in_(ids))).all()
    assert len(events) == 3
    assert sum(e.trace_id == committed["trace_id"] and e.action == "color_video.bound" for e in events) == 2
    assert [e.object_public_id for e in events if e.action == "color_video.replaced"] == [ids[1]]


@pytest.mark.parametrize("shot", ["standard", "super"])
def test_mysql_video_confirmation_sees_new_upload_after_authorization(videos, monkeypatch, shot):
    db, actor, code = videos
    items = _preview(db, actor, code)
    original = service._files

    def upload_then_scan(*args):
        with Session(db.get_bind()) as uploader:
            _upload_pair(uploader, actor, code, shot)
            uploader.commit()
        return original(*args)

    monkeypatch.setattr(service, "_files", upload_then_scan)
    with pytest.raises(PortalError) as error:
        _bind(db, actor, items)
    assert error.value.status == 409 and error.value.code == "VIDEO_CONFLICT"
    db.commit()
    assert db.scalar(select(OrderPortalColorVideo).join(ProductFamily).where(ProductFamily.code == code)) is None
