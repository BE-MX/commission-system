"""Customer-only delivery of approved hair color videos and their posters."""
import hashlib
import logging

from fastapi import HTTPException
from sqlalchemy import select

from app.asset.models import Asset
from app.core.storage import transfers
from app.core.storage.cos import StorageError, validate_key
from app.core.storage.models import StorageTransfer
from app.portal import auth_service, catalog_service, image_service, video_service
from app.portal.errors import PortalError, reject
from app.portal.family_service import color_key
from app.portal.item_attributes import standard_color
from app.portal.models import OrderPortalColorVideo, ProductFamily

logger = logging.getLogger("commission")
UNAVAILABLE = "Video is temporarily unavailable."


def _unavailable():
    reject("VIDEO_UNAVAILABLE", UNAVAILABLE, 404)


def _changed():
    reject("VIDEO_CHANGED", "The video changed. Please refresh.", 409)


def _log_storage_error(error):
    logger.warning("Portal video storage failed type=%s", type(error).__name__)
    print(f"[portal-video] storage failed type={type(error).__name__}", flush=True)


def _storage_failure(error):
    if (isinstance(error, HTTPException) and error.status_code == 404
            or isinstance(error, PortalError) and error.status == 404
            or isinstance(error, FileNotFoundError)):
        _unavailable()
    _log_storage_error(error)
    reject("VIDEO_STORAGE_UNAVAILABLE", UNAVAILABLE, 503)


def _approved_media(db, references, query, *, detail, recheck):
    """Batch eligible assets and transfer rows before verifying each signed-off version."""
    ids = set()
    for reference in references:
        identifier, _, digest = reference.partition(":")
        if (identifier.isascii() and identifier.isdecimal() and len(identifier) <= 20
                and int(identifier) <= 2**63 - 1 and len(digest) == 43):
            ids.add(int(identifier))
    if not ids:
        return {}
    assets = []
    for asset in db.scalars(query.where(Asset.id.in_(ids)).execution_options(populate_existing=True)):
        try:
            key = validate_key(asset.storage_path)
        except ValueError as error:
            _log_storage_error(error)
            continue
        assets.append((key, asset))
    managed = transfers.managed("asset")
    records = None
    if detail and managed:
        # Keep strong references so snapshot's Session.get needs no per-file SELECT.
        transfer_ids = {transfers.transfer_id("asset", key) for key, _ in assets}
        records = {row.id: row for row in db.scalars(select(StorageTransfer).where(
            StorageTransfer.id.in_(transfer_ids)).execution_options(populate_existing=True))}
    approved = {}
    for key, asset in assets:
        if records is not None and transfers.transfer_id("asset", key) not in records:
            continue
        try:
            record = transfers.snapshot(db, "asset", key)
        except (HTTPException, StorageError) as error:
            if detail:
                # A failed optional video must not prevent ordering other variants.
                _log_storage_error(error)
                continue
            _storage_failure(error)
        if (managed and record is None) or (record is not None and record["status"] != "ready"):
            continue
        reference = video_service._reference(asset, record)
        if reference not in references:
            if recheck:
                _changed()
            continue
        approved[reference] = {"key": key, "record": record, "version_id": asset.current_version_id,
                               "reference": reference}
    return approved


def _tickets(db, principal, family, items, rows, *, detail=False, recheck=False):
    """Both callers supply only rows from the authenticated customer's projected_items."""
    if (family.site_id != principal.site.id or family.status != "enabled"
            or family.option_axes_json is not None):
        return {}
    visible = {(item.grade, color_key(standard_color(item))) for item in items
               if item.family_id == family.id and item.product_kind == "hair" and item.option_values_json is None}
    candidates = [row for row in rows if row.site_id == principal.site.id and row.family_id == family.id
                  and row.status == "enabled" and row.grade in family.allowed_grades
                  and row.shot_grade in family.allowed_grades and (row.grade, row.color_key) in visible]
    videos = _approved_media(db, {row.video_asset_id for row in candidates}, video_service._video_eligible(),
                             detail=detail, recheck=recheck)
    covers = _approved_media(db, {row.cover_asset_id for row in candidates}, video_service._cover_eligible(),
                             detail=detail, recheck=recheck)
    return {(row.grade, row.color_key): {"public_id": row.public_id, "version": row.row_version,
            "video": videos[row.video_asset_id], "cover": covers[row.cover_asset_id]}
            for row in candidates if row.video_asset_id in videos and row.cover_asset_id in covers}


def family_urls(db, principal, family, items):
    rows = video_service._bindings(db, principal.site, [family]).values()
    urls = {}
    for key, ticket in _tickets(db, principal, family, items, rows, detail=True).items():
        base = f"/api/portal/v1/catalog/videos/{ticket['public_id']}"
        version = ticket["version"]
        # Borrowed videos share the approved reference, but each URL still checks its own grant.
        identity = f"portal-color-video:{principal.site.id}:{ticket['video']['reference']}"
        video_key = hashlib.sha256(identity.encode()).hexdigest()[:24]
        urls[key] = (f"{base}?version={version}", f"{base}/poster?version={version}", video_key)
    return urls


def customer_ticket(db, token, public_id, version, *, recheck=False):
    try:
        principal, _ = auth_service.authenticate(db, token)
    except PortalError as error:
        if error.status in (403, 409):
            _unavailable()
        raise
    result = db.execute(select(OrderPortalColorVideo, ProductFamily).join(
        ProductFamily, ProductFamily.id == OrderPortalColorVideo.family_id).where(
        OrderPortalColorVideo.site_id == principal.site.id, OrderPortalColorVideo.public_id == str(public_id),
        ProductFamily.site_id == principal.site.id).execution_options(populate_existing=True)).one_or_none()
    if result is None:
        _unavailable()
    row, family = result
    if row.row_version != version and not recheck:
        _unavailable()
    try:
        projected = catalog_service.projected_items(db, principal, keep=lambda item:
            item.family_id == row.family_id and item.grade == row.grade
            and color_key(standard_color(item)) == row.color_key)
    except PortalError:
        # A broken catalog projection must not distinguish a binding from an unknown UUID.
        _unavailable()
    tickets = _tickets(db, principal, family, [item for item, _ in projected], [row], recheck=recheck)
    if not tickets:
        _unavailable()
    return tickets[row.grade, row.color_key]


def customer_video(db, token, public_id, version):
    video = customer_ticket(db, token, public_id, version)["video"]
    db.commit()
    try:
        # response() fetches and verifies the cloud cache eagerly. Check local
        # readability too, before FileResponse starts sending Range headers.
        response = transfers.response("asset", video["key"], video["record"])
        with open(response.path, "rb") as stream:
            if not stream.read(1):
                raise StorageError("Empty video file")
    except (HTTPException, StorageError, OSError, ValueError) as error:
        _storage_failure(error)
    response.media_type = "video/mp4"
    response.headers["Content-Type"] = "video/mp4"
    response.headers["Cache-Control"] = "no-store"
    return response


def customer_poster(db, token, public_id, version, size):
    before = customer_ticket(db, token, public_id, version)
    db.commit()
    try:
        content = image_service.render(before["cover"], size=size)
    except (PortalError, HTTPException, StorageError) as error:
        _storage_failure(error)
    after = customer_ticket(db, token, public_id, version, recheck=True)
    if before != after:
        _changed()
    db.commit()
    return content
