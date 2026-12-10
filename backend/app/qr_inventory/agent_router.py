"""Endpoints called by the warehouse print agent (machine-to-machine, token auth, no user)."""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.response import ok
from app.qr_inventory import print_agent_service
from app.qr_inventory.agent_auth import _require_print_agent
from app.qr_inventory.schemas import PrintAgentClaim, PrintAgentResult

router = APIRouter()
logger = logging.getLogger(__name__)


def _commit(db: Session, operation):
    try:
        result = operation()
        db.commit()
        return ok(result)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        logger.warning("Print agent request rejected: %s", exc)
        print(f"Print agent request rejected: {exc}", flush=True)
        raise HTTPException(409, str(exc)) from exc
    except Exception:
        db.rollback()
        logger.exception("Print agent request failed")
        print("Print agent request failed; transaction rolled back", flush=True)
        raise


@router.get("/warehouses", dependencies=[Depends(_require_print_agent)])
def warehouses(db: Session = Depends(get_db)):
    """Used by the installer so the person picks a warehouse by name instead of typing an ID."""
    return ok(print_agent_service.list_warehouses(db))


@router.post("/claim", dependencies=[Depends(_require_print_agent)])
def claim(body: PrintAgentClaim, db: Session = Depends(get_db)):
    return _commit(db, lambda: print_agent_service.claim_next_job(db, body))


@router.post("/jobs/{job_id}/result", dependencies=[Depends(_require_print_agent)])
def report_result(job_id: int, body: PrintAgentResult, db: Session = Depends(get_db)):
    return _commit(db, lambda: print_agent_service.report_job_result(db, job_id, body))
