"""Endpoints called by the warehouse print agent (machine-to-machine, token auth, no user)."""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.response import ok
from app.qr_inventory import print_agent_service
from app.qr_inventory.agent_auth import PrintAgentPrincipal, _require_print_agent
from app.qr_inventory.schemas import PrintAgentClaim, PrintAgentJobHeartbeat, PrintAgentResult

router = APIRouter()
logger = logging.getLogger(__name__)


def _commit(db: Session, operation):
    try:
        result = operation()
        db.commit()
        return ok(result)
    except LookupError as exc:
        db.rollback()
        logger.warning("Print agent request for missing job: %s", exc)
        print(f"Print agent request for missing job: {exc}", flush=True)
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


@router.get("/me")
def me(principal: PrintAgentPrincipal = Depends(_require_print_agent), db: Session = Depends(get_db)):
    """Used by the installer to show which agent and warehouse this token is registered for."""
    try:
        return ok(print_agent_service.agent_profile(db, principal))
    except ValueError as exc:
        logger.warning("Print agent %s profile rejected: %s", principal.agent_key, exc)
        print(f"Print agent {principal.agent_key} profile rejected: {exc}", flush=True)
        raise HTTPException(409, str(exc)) from exc


@router.post("/claim")
def claim(body: PrintAgentClaim, principal: PrintAgentPrincipal = Depends(_require_print_agent), db: Session = Depends(get_db)):
    return _commit(db, lambda: print_agent_service.claim_next_job(db, principal, body))


@router.post("/jobs/{job_id}/heartbeat")
def job_heartbeat(
    job_id: int, body: PrintAgentJobHeartbeat,
    principal: PrintAgentPrincipal = Depends(_require_print_agent), db: Session = Depends(get_db),
):
    return _commit(db, lambda: print_agent_service.heartbeat_job(db, principal, job_id, body))


@router.post("/jobs/{job_id}/result")
def report_result(
    job_id: int, body: PrintAgentResult,
    principal: PrintAgentPrincipal = Depends(_require_print_agent), db: Session = Depends(get_db),
):
    return _commit(db, lambda: print_agent_service.report_job_result(db, principal, job_id, body))
