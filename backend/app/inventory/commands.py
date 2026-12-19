"""Commit a validated inventory request and roll back its lock scope on failure."""

import logging

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.response import ok

logger = logging.getLogger(__name__)


def commit_result(db: Session, operation):
    try:
        result = operation()
        db.commit()
        return ok(result)
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        logger.warning("Inventory command rejected: %s", exc)
        print(f"Inventory command rejected: {exc}", flush=True)
        raise HTTPException(
            409,
            str(exc) if isinstance(exc, ValueError) else "扫码库存状态冲突，请刷新后重试",
        ) from exc
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Inventory command failed")
        print("Inventory command failed; transaction rolled back", flush=True)
        raise
