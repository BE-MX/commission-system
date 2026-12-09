"""Stage individual adjustment images before the financial transaction binds them."""

from datetime import timedelta
import logging
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.storage.cos import StorageError
from app.core.time import beijing_now
from app.domestic import file_service
from app.domestic.models import DomesticAdjustmentVoucher

_UPLOAD_LIFETIME = timedelta(hours=24)
logger = logging.getLogger("commission")


def upload(db: Session, customer_id: int, user_id: int, content: bytes) -> str:
    image = file_service.prepare_adjustment_voucher(content)
    path = file_service.store_adjustment_voucher(image, content)
    upload_id = uuid4().hex
    try:
        db.add(DomesticAdjustmentVoucher(
            id=upload_id, customer_id=customer_id, created_by=user_id, file_path=path,
            content_type=image.content_type, sha256=image.sha256,
        ))
        db.flush()
    except Exception:
        db.rollback()
        _delete_file(path)
        raise
    try:
        db.commit()
    except Exception:
        # A failed commit response can still mean the upload row is durable.
        db.rollback()
        raise
    return upload_id


def lock_uploads(db: Session, customer_id: int, user_id: int, ids: list[str]) -> list[DomesticAdjustmentVoucher]:
    if not ids:
        return []
    rows = {}
    expiry = beijing_now() - _UPLOAD_LIFETIME
    uploads = db.query(DomesticAdjustmentVoucher).filter(
        DomesticAdjustmentVoucher.id.in_(ids),
    ).order_by(DomesticAdjustmentVoucher.id).populate_existing().with_for_update().all()
    if len(uploads) != len(ids):
        raise ValueError("凭证图片不存在、已使用或已失效，请重新上传")
    for row in uploads:
        if (row.customer_id != customer_id or row.created_by != user_id
                or row.bound_request_id is not None or row.discard_pending or row.created_at <= expiry):
            raise ValueError("凭证图片不存在、已使用或已失效，请重新上传")
        rows[row.id] = row
    return [rows[upload_id] for upload_id in ids]


def snapshots(rows: list[DomesticAdjustmentVoucher]) -> list[dict[str, str]]:
    return [{"id": row.id, "path": row.file_path, "sha256": row.sha256, "content_type": row.content_type}
            for row in rows]


def identities(vouchers: list[dict[str, str]] | None) -> tuple[str, ...]:
    return tuple(voucher.get("id") or voucher["path"] for voucher in vouchers or [])


def _delete_file(path: str) -> bool:
    try:
        file_service.delete_adjustment_voucher(path)
    except (OSError, StorageError):
        logger.warning("Failed to delete an unbound adjustment voucher", exc_info=True)
        print("[domestic] Failed to delete an unbound adjustment voucher", flush=True)
        return False
    return True


def cleanup_expired(db: Session) -> int:
    expiry = beijing_now() - _UPLOAD_LIFETIME
    rows = db.query(DomesticAdjustmentVoucher).filter(
        DomesticAdjustmentVoucher.bound_request_id.is_(None), DomesticAdjustmentVoucher.created_at <= expiry,
    ).order_by(DomesticAdjustmentVoucher.created_at).limit(100).populate_existing().with_for_update(skip_locked=True).all()
    for row in rows:
        row.discard_pending = True
    pending = [(row.id, row.file_path) for row in rows]
    # Freeze binding eligibility before releasing locks for object storage I/O.
    db.commit()
    deleted = [upload_id for upload_id, path in pending if _delete_file(path)]
    if deleted:
        db.query(DomesticAdjustmentVoucher).filter(DomesticAdjustmentVoucher.id.in_(deleted)).delete()
        db.commit()
    return len(deleted)
