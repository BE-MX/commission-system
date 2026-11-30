"""Idempotency primitive for QR-label warehouse commands.

Insert-first inside a nested savepoint mirrors inventory/service.py:_claim_document so MySQL
REPEATABLE READ avoids gap-lock deadlocks on concurrent first submissions.
"""

import hashlib
import json
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.qr_inventory.models import StockLabelCommand

logger = logging.getLogger(__name__)


def _payload_hash(action: str, payload: dict) -> str:
    canonical = json.dumps({"action": action, "payload": payload}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def claim_qr_command(
    db: Session,
    *,
    idempotency_key: str,
    action: str,
    payload: dict,
    actor_id: int | None,
) -> tuple[StockLabelCommand, bool]:
    """Claim a command key. Returns (cmd_row, is_fresh). Raises ValueError on mismatched payload."""
    digest = _payload_hash(action, payload)
    cmd = StockLabelCommand(
        idempotency_key=idempotency_key,
        action=action,
        payload_hash=digest,
        response_snapshot=None,
        created_by=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(cmd)
            db.flush()
        return cmd, True
    except IntegrityError:
        logger.warning("QR command idempotency conflict for key=%s; checking existing identity", idempotency_key)
        print(f"QR command idempotency conflict for key={idempotency_key}; checking existing identity", flush=True)
        existing = db.scalar(
            select(StockLabelCommand)
            .where(StockLabelCommand.idempotency_key == idempotency_key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if existing is None:
            raise
        if existing.action != action or existing.payload_hash != digest:
            raise ValueError("幂等键已用于不同的扫码仓操作，请刷新后重试") from None
        return existing, False


def save_qr_command_result(db: Session, cmd: StockLabelCommand, result: dict) -> dict:
    """Persist JSON-serializable response snapshot for safe idempotent replays."""
    snapshot = json.loads(json.dumps(result, default=str, ensure_ascii=False))
    cmd.response_snapshot = snapshot
    db.flush()
    return result
