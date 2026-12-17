"""Read-only carrier polling. Each claim and result is its own short transaction."""
from datetime import timedelta
import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.time import beijing_now
from app.invoice_shipping import declaration_form as forms, declarations
from app.invoice_shipping.models import Declaration, Shipment

logger = logging.getLogger(__name__)


def poll_receipts():
    settings = get_settings()
    if not settings.FEDEX_DECLARATION_ENABLED:
        return
    with SessionLocal() as db:
        due = list(db.scalars(select(Declaration.shipment_id).join(Shipment).where(
            Declaration.next_query_at <= beijing_now(), Shipment.sandbox == settings.SHIPPING_SANDBOX,
            Shipment.carrier == "FEDEX", Declaration.status.in_(("pending", "uncertain", "submitting")),
        ).order_by(Declaration.next_query_at, Declaration.shipment_id).limit(12)))
    for shipment_id in due:
        with SessionLocal() as db:
            try:
                shipment = db.get(Shipment, shipment_id, with_for_update=True)
                row = db.get(Declaration, shipment_id, with_for_update=True)
                if (not row or not row.next_query_at or row.next_query_at > beijing_now()
                        or declarations._status(row) not in declarations.WAITING):
                    continue
                kind, adapter = forms.route(shipment)
                if (shipment.status != "created" or not adapter or not adapter.can_query(kind)
                        or forms.configured(shipment, settings)):
                    row.next_query_at = beijing_now() + timedelta(minutes=30)
                    db.commit()
                    continue
                declarations.refresh(db, shipment, row, settings)
            except Exception as exc:
                db.rollback()
                logger.warning("Receipt polling failed shipment=%s type=%s", shipment_id, type(exc).__name__)
                print(f"[declaration] polling failed shipment={shipment_id} type={type(exc).__name__}", flush=True)
