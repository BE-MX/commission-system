"""Dedicated preview/confirm entry; ordinary save/sync guards are unchanged."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.core.database import get_db
from app.core.response import ok
from app.invoice import customer_reconcile_service as service
from app.invoice.okki_client import OkkiApiError
from app.invoice.customer_reconcile_scope import PERMISSIONS

router = APIRouter(prefix='/api/invoice/invoices', tags=['订单发票'])
logger = logging.getLogger(__name__)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirmation: str = Field(pattern=r'^[0-9a-f]{32}$')


def _run(db, response, operation):
    response.headers['Cache-Control'] = 'private, no-store'
    try:
        return ok(operation())
    except HTTPException as error:
        db.rollback()
        error.headers = {**(error.headers or {}), 'Cache-Control': 'private, no-store'}
        raise
    except OkkiApiError:
        db.rollback()
        logger.warning('Customer reconciliation supplier evidence unavailable')
        print('[customer-reconcile] supplier evidence unavailable', flush=True)
        raise HTTPException(503, '小满资料暂不可用，请稍后重新预览', headers={'Cache-Control': 'private, no-store'}) from None
    except ValueError as error:
        db.rollback()
        logger.warning('Customer reconciliation rejected (%s)', type(error).__name__)
        print('[customer-reconcile] validation rejected', flush=True)
        raise HTTPException(409, str(error), headers={'Cache-Control': 'private, no-store'}) from None
    except SQLAlchemyError:
        db.rollback()
        logger.warning('Customer reconciliation database unavailable')
        print('[customer-reconcile] database unavailable', flush=True)
        raise HTTPException(503, '校准暂未完成，请重新预览', headers={'Cache-Control': 'private, no-store'}) from None


@router.post('/{invoice_id}/customer-reconcile/preview')
def preview(invoice_id: int, response: Response, db: Session = Depends(get_db),
            user=Depends(require_permission(*PERMISSIONS))):
    return _run(db, response, lambda: service.preview(db, invoice_id, user))


@router.post('/{invoice_id}/customer-reconcile/confirm')
def confirm(invoice_id: int, body: Confirmation, response: Response, db: Session = Depends(get_db),
            user=Depends(require_permission(*PERMISSIONS))):
    return _run(db, response, lambda: service.confirm(db, invoice_id, user, body.confirmation))
