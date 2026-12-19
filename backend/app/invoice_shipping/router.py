"""Private invoice shipment endpoints."""
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.core.database import get_db
from app.core.response import ok
from app.invoice.read_authority import PRIVATE_HEADERS
from app.invoice_shipping import service
from app.invoice_shipping.schemas import ShipmentRequest

router = APIRouter()


@router.get("/{invoice_id}")
def shipment_details(invoice_id: int, response: Response, db: Session = Depends(get_db), user=Depends(require_permission("invoice:write", "invoice_shipping:write"))):
    response.headers.update(PRIVATE_HEADERS)
    return ok(service.detail(db, invoice_id, user))


@router.post("/{invoice_id}")
def create_shipment(invoice_id: int, body: ShipmentRequest, response: Response,
                    db: Session = Depends(get_db), user=Depends(require_permission("invoice:write", "invoice_shipping:write"))):
    response.headers.update(PRIVATE_HEADERS)
    return ok(service.create(db, invoice_id, user, body))


@router.get("/{invoice_id}/label")
def download(invoice_id: int, shipment_id: int, db: Session = Depends(get_db), user=Depends(require_permission("invoice:write", "invoice_shipping:write"))):
    return Response(service.label(db, invoice_id, shipment_id, user), media_type="application/pdf",
                    headers={**PRIVATE_HEADERS, "Content-Disposition": f'attachment; filename="label-{shipment_id}.pdf"'})


@router.get("/{invoice_id}/preview/{page}")
def preview(invoice_id: int, shipment_id: int, page: int, db: Session = Depends(get_db), user=Depends(require_permission("invoice:write", "invoice_shipping:write"))):
    return Response(service.label(db, invoice_id, shipment_id, user, page),
                    media_type="image/png", headers=PRIVATE_HEADERS)


@router.post("/{invoice_id}/reprint")
def reprint(invoice_id: int, shipment_id: int, print_job_id: int, response: Response,
            db: Session = Depends(get_db), user=Depends(require_permission("invoice:write", "invoice_shipping:write"))):
    response.headers.update(PRIVATE_HEADERS)
    return ok(service.reprint(db, invoice_id, shipment_id, print_job_id, user))
