"""Employee approval of versioned video/cover pairs for published hair colors."""
from collections import defaultdict
import logging
import re
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_, select, tuple_
from sqlalchemy.exc import IntegrityError

from app.asset.models import Asset, AssetPermission
from app.core.storage import transfers
from app.core.storage.cos import StorageError, validate_key
from app.core.storage.models import StorageTransfer
from app.portal import admin_service as admin, family_service, image_service
from app.portal.domain import require_version
from app.portal.errors import PortalError, reject
from app.portal.item_attributes import standard_color
from app.portal.models import AuditEvent, CatalogItem, OrderPortalColorVideo, ProductFamily

logger = logging.getLogger("commission")
VIDEO_PREFIX = "portal_video__"
VIDEO_MAX_BYTES = 30 * 1024 * 1024
GRADES = family_service.GRADES
BORROW_FROM = {"standard": "super", "super": "standard"}
SYNC_PENDING = "素材正在同步到云存储，请稍后再绑定"
NO_FAMILY = "未找到启用的头发产品族，配件不能绑定色号视频。"
NO_GRADE = "产品族不允许该档次。"
NO_COLOR = "该档次没有在售商品使用该色号。"


def _begin(db, actor_id):
    actor = admin.begin(db, actor_id, "portal_site:admin")
    admin.employee_principal(db, actor_id, "asset:admin")
    return actor


def _read_site(db, actor_id):
    _begin(db, actor_id)
    db.commit()  # Release the authority barrier before scanning catalogs and media.
    return admin.site_for_admin(db)


def _finish_read(db, actor_id, result):
    db.commit()  # End the read snapshot before checking live permissions again.
    _begin(db, actor_id)
    return result


def _video_eligible():
    return select(Asset).join(AssetPermission, AssetPermission.asset_id == Asset.id).where(
        Asset.status == "latest", Asset.file_type == "video", Asset.file_format == "mp4",
        Asset.file_size > 0, Asset.file_size <= VIDEO_MAX_BYTES,
        AssetPermission.permission_group == "all", AssetPermission.allow_preview == 1,
        AssetPermission.allow_download == 1)


def _cover_eligible():
    return image_service.eligible()


def _storage_error(kind, error):
    if isinstance(error, HTTPException) and error.status_code == 404:
        reject(f"{kind}_UNAVAILABLE", "素材文件不存在或已删除。", 404)
    logger.warning("Portal media storage failed type=%s", type(error).__name__)
    print(f"[portal-video] storage failed type={type(error).__name__}", flush=True)
    reject(f"{kind}_STORAGE_UNAVAILABLE", "素材暂时无法读取，请稍后重试。", 503)


def _unavailable(row, kind):
    video = kind == "video"
    code = "VIDEO" if video else "IMAGE"
    label = "视频" if video else "封面"
    if row is None or row.status != "latest":
        reason = f"{label}已下架或不是最新版本。"
    elif (row.file_type != ("video" if video else "image")
          or row.file_format not in (("mp4",) if video else image_service.FORMATS)):
        reason = f"{label}文件类型或格式不符合要求。"
    elif not 0 < row.file_size <= (VIDEO_MAX_BYTES if video else image_service.MAX_BYTES):
        reason = f"{label}为空或超过大小限制（{'30' if video else '20'} MB）。"
    else:
        reason = f"{label}权限不符合要求，请允许全员预览和下载。"
    return PortalError(f"{code}_UNAVAILABLE", reason, 404)


def _snapshot(db, asset, code):
    try:
        record = transfers.snapshot(db, "asset", asset.storage_path)
    except HTTPException as error:
        if error.status_code == 503:
            reject(f"{code}_UNAVAILABLE", SYNC_PENDING, 409)
        _storage_error(code, error)
    except StorageError as error:
        _storage_error(code, error)
    if (record is None and transfers.managed("asset")) or (record is not None and record["status"] != "ready"):
        reject(f"{code}_UNAVAILABLE", SYNC_PENDING, 409)
    return record


def _assets(db, video_ids, cover_ids, *, lock=False):
    """Load approved media and transfer rows in sets, keeping per-file errors for preview."""
    results, eligible, transfer_ids, records = {}, {}, {}, {}
    managed = transfers.managed("asset")
    for kind, ids, query in (("video", video_ids, _video_eligible()), ("cover", cover_ids, _cover_eligible())):
        # StableId accepts 20 digits, while numeric database bind parameters are bounded.
        oversized = {identifier for identifier in ids if identifier > 2**63 - 1}
        for identifier in oversized:
            results[kind, identifier] = _unavailable(None, kind)
        ids = ids - oversized
        if not ids:
            continue
        query = query.where(Asset.id.in_(ids)).order_by(Asset.id)
        if lock:
            query = query.with_for_update()
        rows = {a.id: a for a in db.scalars(query.execution_options(populate_existing=True))}
        missing = ids - rows.keys()
        if missing:
            rejected = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_(missing))
                                                     .execution_options(populate_existing=True))}
            for identifier in missing:
                results[kind, identifier] = _unavailable(rejected.get(identifier), kind)
        for identifier, asset in rows.items():
            code = "VIDEO" if kind == "video" else "IMAGE"
            try:
                validate_key(asset.storage_path)
            except ValueError:
                results[kind, identifier] = PortalError(f"{code}_UNAVAILABLE", "素材文件路径无效。", 404)
                continue
            eligible[kind, identifier] = asset, code
            if managed:
                transfer_ids[kind, identifier] = transfers.transfer_id("asset", asset.storage_path)
    if transfer_ids:
        query = select(StorageTransfer).where(StorageTransfer.id.in_(set(transfer_ids.values())))
        if lock:
            query = query.with_for_update()
        # Keep strong references so transfers.snapshot() can use Session.get without another query.
        records = {r.id: r for r in db.scalars(query.execution_options(populate_existing=True))}
    for key, (asset, code) in eligible.items():
        if managed and transfer_ids[key] not in records:
            results[key] = PortalError(f"{code}_UNAVAILABLE", SYNC_PENDING, 409)
            continue
        try:
            results[key] = asset, _snapshot(db, asset, code)
        except PortalError as error:
            results[key] = error
    return results


def _asset(assets, identifier, kind):
    result = assets[kind, identifier]
    if isinstance(result, PortalError):
        raise result
    return result


def _reference(asset, record):
    return image_service.approved_reference(asset, record)


def _family_product_code(code):
    return re.sub(r"_(?:20|50)g$", "", code)


def _published_colors(db, site, levels, *, lock=False):
    query = select(CatalogItem.family_id, CatalogItem.grade, CatalogItem.standard_json).where(
        CatalogItem.site_id == site.id, tuple_(CatalogItem.family_id, CatalogItem.grade).in_(levels),
        CatalogItem.status == "published", CatalogItem.product_kind == "hair",
        CatalogItem.option_values_json.is_(None)).order_by(CatalogItem.id)
    if lock:
        query = query.with_for_update()
    colors = defaultdict(dict)
    for item in db.execute(query):
        code = standard_color(item)
        key = family_service.color_key(code)
        if key and len(key) <= 64 and len(code) <= 64:
            colors[item.family_id, item.grade].setdefault(key, code)
    return colors


def _families(db, site, *, family_code=None, selected=None):
    query = select(ProductFamily).where(ProductFamily.site_id == site.id,
        ProductFamily.status == "enabled", ProductFamily.option_axes_json.is_(None))
    if family_code:
        query = query.where(ProductFamily.code == family_code)
    if selected is not None:
        query = query.where(ProductFamily.public_id.in_(selected)).with_for_update()
    return db.scalars(query.order_by(ProductFamily.id).execution_options(populate_existing=True)).all()


def _bindings(db, site, families, *, targets=None):
    query = select(OrderPortalColorVideo).where(OrderPortalColorVideo.site_id == site.id,
        OrderPortalColorVideo.family_id.in_([family.id for family in families]))
    if targets is not None:
        query = query.where(tuple_(OrderPortalColorVideo.family_id, OrderPortalColorVideo.grade,
                                   OrderPortalColorVideo.color_key).in_(targets)).with_for_update()
    return {(row.family_id, row.grade, row.color_key): row
            for row in db.scalars(query.execution_options(populate_existing=True))}


def _target(family, grade, key, code, row):
    return {"family_public_id": family.public_id, "family_code": family.code,
            "family_name": family.display_name, "grade": grade, "color_key": key, "color_code": code,
            "public_id": row.public_id if row else None, "row_version": row.row_version if row else None}


def _current_references(db, rows):
    ids = {"video": set(), "cover": set()}
    for row in rows:
        for kind, reference in (("video", row.video_asset_id), ("cover", row.cover_asset_id)):
            identifier = reference.partition(":")[0]
            if identifier.isascii() and identifier.isdecimal() and len(identifier) <= 20:
                ids[kind].add(int(identifier))
    current = set()
    for (kind, _), result in _assets(db, ids["video"], ids["cover"]).items():
        if isinstance(result, PortalError):
            if result.status == 503:
                raise result
            continue
        current.add((kind, _reference(*result)))
    return current


def list_color_videos(db, actor_id, family_code=None, grade=None, missing_only=False):
    site = _read_site(db, actor_id)
    families = _families(db, site, family_code=family_code)
    bindings = _bindings(db, site, families)
    levels = {(f.id, level) for f in families for level in f.allowed_grades if not grade or grade == level}
    colors = _published_colors(db, site, levels)
    current = _current_references(db, (row for row in bindings.values()
        if row.status == "enabled" and (row.family_id, row.grade) in levels))
    items = []
    for family in families:
        for level in family.allowed_grades:
            if grade and level != grade:
                continue
            for key, code in colors[family.id, level].items():
                row = bindings.get((family.id, level, key))
                available = (row is not None and row.status == "enabled"
                             and row.shot_grade in family.allowed_grades
                             and ("video", row.video_asset_id) in current
                             and ("cover", row.cover_asset_id) in current)
                if missing_only and available:
                    continue
                items.append({**_target(family, level, key, code, row), "missing": not available,
                    "status": row.status if row else None, "shot_grade": row.shot_grade if row else None,
                    "borrowed": bool(row and row.shot_grade != level),
                    "video_asset_id": row.video_asset_id.split(":")[0] if available else None,
                    "cover_asset_id": row.cover_asset_id.split(":")[0] if available else None})
    return _finish_read(db, actor_id, {"items": items})


def _files(db, product_code, wanted, conflicts):
    """Index latest originals by logical color; a cover must match the exact video stem."""
    prefix = VIDEO_PREFIX + (product_code + "__" if product_code else "")
    query = select(Asset.id, Asset.file_name, Asset.file_type).where(
        Asset.status == "latest", Asset.file_name.startswith(prefix, autoescape=True)).order_by(Asset.id)
    if wanted is not None:
        products = {p for p, _, _ in wanted}
        query = query.where(or_(*(Asset.file_name.startswith(f"{VIDEO_PREFIX}{p}__", autoescape=True)
                                  for p in products)))
    videos, covers = defaultdict(list), defaultdict(list)
    for identifier, name, kind in db.execute(query):
        if not name.startswith(prefix):
            continue
        stem, _, ext = name.rpartition(".")
        if ext.lower() == "jpg" and kind != "video":
            covers[stem].append(identifier)
            continue
        parts = stem[len(VIDEO_PREFIX):].split("__")
        if (ext.lower() != "mp4" or len(parts) != 3 or not re.fullmatch(r"[a-z0-9_]{1,32}", parts[0])
                or parts[1] not in GRADES or not 1 <= len(key := family_service.color_key(parts[2])) <= 64):
            conflicts.append({"file_name": name, "reason": "文件名不符合产品代码、拍摄档次和色号的命名规则。"})
            continue
        source = (parts[0], parts[1], key)
        if wanted is None or source in wanted:
            videos[source].append((identifier, name, stem))
    pairs = {}
    for source, files in videos.items():
        identifier, name, stem = files[0]
        if len(files) > 1 or len(covers[stem]) > 1:
            conflicts.append({"file_name": name, "reason": "同名或同一档次色号有多条素材，请先消除重复。"})
        elif not covers[stem]:
            conflicts.append({"file_name": name, "reason": "缺少同名的 .jpg 封面。"})
        else:
            pairs[source] = (identifier, covers[stem][0], name)
    return pairs, videos.keys()


def _pair(assets, ids):
    video_id, cover_id, name = ids
    video, video_record = _asset(assets, video_id, "video")
    cover, cover_record = _asset(assets, cover_id, "cover")
    if (video.file_name != name or cover.file_name.rpartition(".")[0] != name.rpartition(".")[0]
            or not cover.file_name.lower().endswith(".jpg")):
        reject("VIDEO_CHANGED", "素材文件名已变化，请重新预览。")
    return {"file_name": name, "video_asset_id": str(video.id), "video_reference": _reference(video, video_record),
            "cover_asset_id": str(cover.id), "cover_reference": _reference(cover, cover_record)}


def _source(product, grade, key, sources):
    own = (product, grade, key)
    if own in sources or grade not in BORROW_FROM:
        return own
    return product, BORROW_FROM[grade], key


def _action(row, pair, shot_grade, code):
    if row is None:
        return "create"
    if (row.status == "enabled" and row.video_asset_id == pair["video_reference"]
            and row.cover_asset_id == pair["cover_reference"] and row.shot_grade == shot_grade
            and row.color_code == code):
        return "unchanged"
    return "update"


def batch_preview(db, actor_id, product_code=None):
    site = _read_site(db, actor_id)
    items, conflicts = [], []
    pairs, sources = _files(db, product_code, None, conflicts)
    assets = _assets(db, {v for v, _, _ in pairs.values()}, {c for _, c, _ in pairs.values()})
    products = {product for product, _, _ in pairs}
    families = [f for f in _families(db, site) if _family_product_code(f.code) in products]
    bindings = _bindings(db, site, families)
    colors = _published_colors(db, site, {(f.id, grade) for f in families for grade in f.allowed_grades})
    for source, ids in pairs.items():
        product, shot, key = source
        try:
            pair = _pair(assets, ids)
        except PortalError as error:
            conflicts.append({"file_name": ids[2], "reason": error.message})
            continue
        matching = [f for f in families if _family_product_code(f.code) == product]
        allowed = [f for f in matching if shot in f.allowed_grades]
        start = len(items)
        for family in allowed:
            for grade in family.allowed_grades:
                if _source(product, grade, key, sources) != source:
                    continue
                code = colors[family.id, grade].get(key)
                if code is None:
                    continue
                row = bindings.get((family.id, grade, key))
                items.append({**_target(family, grade, key, code, row), **pair, "shot_grade": shot,
                    "borrowed": shot != grade, "expected_version": row.row_version if row else None,
                    "action": _action(row, pair, shot, code)})
        if len(items) == start:
            reason = NO_FAMILY if not matching else NO_GRADE if not allowed else NO_COLOR
            conflicts.append({"file_name": ids[2], "reason": reason})
    return _finish_read(db, actor_id, {"items": items, "conflicts": conflicts})


def _checked_items(db, site, items):
    selected = {str(item.family_public_id) for item in items}
    families = {f.public_id: f for f in _families(db, site, selected=selected)}
    if families.keys() != selected:
        reject("VIDEO_CONFLICT", NO_FAMILY)
    keys = {(families[str(i.family_public_id)].id, i.grade, i.color_key) for i in items}
    bindings = _bindings(db, site, families.values(), targets=keys)
    colors = _published_colors(db, site, {(fid, grade) for fid, grade, _ in keys}, lock=True)
    targets, wanted = {}, set()
    for item in items:
        family = families[str(item.family_public_id)]
        grade, key = item.grade, item.color_key
        target = (family.id, grade, key)
        if target in targets:
            reject("VIDEO_CONFLICT", "批次中有重复的产品族、档次和色号。")
        if grade not in family.allowed_grades or item.shot_grade not in family.allowed_grades:
            reject("VIDEO_CONFLICT", NO_GRADE)
        code = colors[family.id, grade].get(key)
        if code is None:
            reject("VIDEO_CONFLICT", NO_COLOR)
        row = bindings.get(target)
        if ((row.row_version if row else None) != item.expected_version
                or (row.public_id if row else None) != (str(item.public_id) if item.public_id else None)):
            reject("VERSION_CONFLICT", "绑定已变化，请重新预览。")
        product = _family_product_code(family.code)
        wanted.add((product, grade, key))
        wanted.add((product, item.shot_grade, key))
        targets[target] = item, product, row, code

    assets = _assets(db, {int(i.video_asset_id) for i in items}, {int(i.cover_asset_id) for i in items}, lock=True)
    pairs, sources = _files(db, None, wanted, [])
    checked, approved = [], {}
    for target, (item, product, row, code) in targets.items():
        source = _source(product, item.grade, item.color_key, sources)
        if (source not in pairs or source[1] != item.shot_grade
                or pairs[source][:2] != (int(item.video_asset_id), int(item.cover_asset_id))):
            reject("VIDEO_CONFLICT", "素材重复、缺失或借用条件已变化，请重新预览。")
        if source not in approved:
            try:
                approved[source] = _pair(assets, pairs[source])
            except PortalError as error:
                reject(error.code, error.message, 409)
        pair = approved[source]
        if item.video_reference != pair["video_reference"] or item.cover_reference != pair["cover_reference"]:
            reject("VIDEO_CHANGED", "素材版本已变化，请重新预览并确认。")
        checked.append((target, item, row, code, _action(row, pair, item.shot_grade, code)))
    return checked


def _audit(db, actor, row, action, reason, trace_id, before, previous):
    db.add(AuditEvent(actor_type="employee", actor_id=actor["id"], object_type="color_video",
        object_public_id=row.public_id, action=f"color_video.{action}", reason=reason, trace_id=trace_id,
        before_version=before, after_version=None if action == "unbound" else row.row_version,
        safe_diff_json={"grade": row.grade, "color_key": row.color_key, "shot_grade": row.shot_grade,
            "borrowed": row.grade != row.shot_grade, "video_reference": row.video_asset_id,
            "cover_reference": row.cover_asset_id, **previous}))


def batch_bind(db, actor_id, body):
    # Uploads do not take the portal barrier. The final filename scan must see
    # commits since authorization, without locking the whole unindexed name range.
    if db.get_bind().dialect.name == "mysql":
        if db.in_transaction():
            raise RuntimeError("Color video confirmation requires a fresh transaction")
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})
    actor = _begin(db, actor_id)
    site = admin.site_for_admin(db)
    checked = _checked_items(db, site, body.items)
    trace_id, results = str(uuid4()), []
    for (family_id, grade, key), item, row, code, action in checked:
        previous = {}
        if action == "create":
            row = OrderPortalColorVideo(public_id=str(uuid4()), site_id=site.id, family_id=family_id,
                                        grade=grade, color_key=key, row_version=1)
            db.add(row)
        elif action == "update":
            previous = {"previous_video_reference": row.video_asset_id, "previous_cover_reference": row.cover_asset_id}
            row.row_version += 1
        if action != "unchanged":
            row.color_code, row.status, row.shot_grade = code, "enabled", item.shot_grade
            row.video_asset_id, row.cover_asset_id = item.video_reference, item.cover_reference
            _audit(db, actor, row, "bound" if action == "create" else "replaced", body.reason,
                   trace_id, item.expected_version, previous)
        results.append({"public_id": row.public_id, "row_version": row.row_version, "action": action})
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        if "uq_op_color_video_key" in str(error.orig) or "UNIQUE constraint failed: ark_order_portal_color_videos.site_id" in str(error.orig):
            reject("VIDEO_CONFLICT", "色号已被绑定，请重新预览。")
        raise
    return {"items": results, "trace_id": trace_id}


def unbind(db, actor_id, public_id, expected, reason):
    actor = _begin(db, actor_id)
    site = admin.site_for_admin(db)
    row = db.scalar(select(OrderPortalColorVideo).where(OrderPortalColorVideo.site_id == site.id,
        OrderPortalColorVideo.public_id == str(public_id)).with_for_update().execution_options(populate_existing=True))
    if row is None:
        reject("RESOURCE_NOT_FOUND", "色号视频绑定不存在或不属于当前站点。", 404)
    require_version(row.row_version, expected)
    trace_id = str(uuid4())
    _audit(db, actor, row, "unbound", reason, trace_id, expected, {})
    db.delete(row)
    db.flush()
    return {"public_id": str(public_id), "trace_id": trace_id}


def admin_video_preview(db, actor_id, asset_id):
    _begin(db, actor_id)
    assets = _assets(db, {int(asset_id)}, set(), lock=True)
    asset, record = _asset(assets, int(asset_id), "video")
    key = asset.storage_path
    db.commit()
    try:
        response = transfers.response("asset", key, record)
    except (HTTPException, StorageError) as error:
        _storage_error("VIDEO", error)
    response.media_type = "video/mp4"
    response.headers["Content-Type"] = "video/mp4"
    return response
