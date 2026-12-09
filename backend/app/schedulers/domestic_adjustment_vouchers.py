"""Clean up expired images that were never attached to a customer adjustment."""

from app.core.database import SessionLocal
from app.domestic.adjustment_voucher_service import cleanup_expired


def cleanup_domestic_adjustment_vouchers():
    with SessionLocal() as db:
        return cleanup_expired(db)
