"""Public entry points for the production-batch scanner station."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_any_permission, require_permission
from app.commerce_transition.models import PlatformPolicy
from app.core.database import get_db
from app.core.response import ok
from app.inventory.models import Warehouse
from app.invoice.native_authority import require_write
from app.invoice.read_authority import current_user
from app.lot_inventory import arrivals, cutover, outbound, service, voice_agent, voice_stream
from app.lot_inventory.schemas import (Cutover, LotOperation, OpeningFreeze, OutboundPick, OutboundPreview,
                                       OutboundScan, OutboundUndo, Undo)
from app.inventory.commands import commit_result
from app.qr_inventory.service import list_places

router = APIRouter()
Database = Annotated[Session, Depends(get_db)]
READ = ("inventory:read", "inventory:write", "inventory:admin", "inventory:print")
PICK = ("inventory:write", "inventory:admin")


def _read(db, user, callback, permissions=READ):
    current_user(db, user, *permissions)
    try:
        return ok(callback())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


def _station(db):
    policy = db.get(PlatformPolicy, 1)
    warehouses = db.scalars(select(Warehouse).where(Warehouse.active.is_(True)).order_by(Warehouse.name))
    return {"voice_enabled": voice_stream.enabled(), "phase": policy.phase if policy else "legacy_only",
            "warehouses": [{"id": row.id, "name": row.name, "version": row.version, "tracked": row.lot_activated,
                            "count_frozen": row.lot_count_frozen}
                           for row in warehouses]}


@router.get("/station")
def station(db: Database, user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: _station(db))


@router.get("/places")
def places(warehouse_id: int, db: Database, user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: list_places(db, warehouse_id))


@router.get("/search")
def search(warehouse_id: int, db: Database, q: str = Query("", max_length=100), user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: service.search(db, warehouse_id, q.strip()))


class VoiceSearch(BaseModel, extra="forbid"):
    warehouse_id: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=200)
    typed: bool = False


@router.post("/voice/search")
def search_voice(body: VoiceSearch, db: Database, user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: voice_agent.query(db, body.warehouse_id, body.text, typed=body.typed))


@router.websocket("/voice/stream")
async def voice_socket(websocket: WebSocket, db: Database):
    await voice_stream.stream(websocket, db, READ)


@router.get("/resolve")
def resolve(warehouse_id: int, db: Database, code: str | None = Query(None, max_length=102),
            sku_id: int | None = Query(None, gt=0), batch_no: str | None = Query(None, max_length=24),
            user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: service.resolve(db, warehouse_id, code=code, sku_id=sku_id, batch_no=batch_no))


@router.get("/arrivals")
def arrival_lines(warehouse_id: int, db: Database, note_no: str | None = Query(None, max_length=32),
                  code: str | None = Query(None, max_length=102), user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: arrivals.lookup(db, warehouse_id, note_no=note_no, code=code, pending_only=not note_no or bool(code)))


@router.get("/history")
def records(warehouse_id: int, db: Database, kind: str | None = Query(None, max_length=24), lot_id: int | None = None,
            today: bool = False, before: int | None = None, limit: int = Query(50, gt=0, le=200),
            user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: service.history(db, warehouse_id, kind=kind, lot_id=lot_id, today=today, before=before, limit=limit))


@router.post("/operations")
def operation(body: LotOperation, db: Database, user=Depends(require_any_permission("inventory:write", "inventory:print", "inventory:admin"))):
    if body.action == "print":
        user = require_write(db, user, "inventory:print", "inventory:admin", any_permission=True)
    else:
        user = require_write(db, user, "inventory:write", "inventory:admin", any_permission=True)
        if body.copies and "super_admin" not in user["roles"] and not set(user["permissions"]) & {"inventory:print", "inventory:admin"}:
            raise HTTPException(403, "当前账号无权打印标签")
    return commit_result(db, lambda: service.execute(db, body, int(user["sub"]), user))


@router.post("/undo")
def undo(body: Undo, db: Database, user=Depends(require_any_permission("inventory:write", "inventory:admin"))):
    user = require_write(db, user, "inventory:write", "inventory:admin", any_permission=True)
    return commit_result(db, lambda: service.undo(db, body, int(user["sub"]), user))


@router.post("/cutover")
def initialize(body: Cutover, db: Database, user=Depends(require_permission("inventory:admin"))):
    user = require_write(db, user, "inventory:admin")
    return commit_result(db, lambda: cutover.cutover(db, body, int(user["sub"])))


@router.get("/reconcile")
def reconcile(warehouse_id: int, db: Database, user=Depends(require_permission("inventory:admin"))):
    current_user(db, user, "inventory:admin")
    return ok(cutover.reconcile(db, warehouse_id))


@router.get("/balances")
def balances(warehouse_id: int, db: Database, before: int | None = Query(None, gt=0),
             limit: int = Query(50, gt=0, le=200), user=Depends(require_any_permission(*READ))):
    return _read(db, user, lambda: service.balances(db, warehouse_id, before=before, limit=limit))


@router.post("/cutover/freeze")
def pause_for_opening(body: OpeningFreeze, db: Database, user=Depends(require_permission("inventory:admin"))):
    require_write(db, user, "inventory:admin")
    return commit_result(db, lambda: cutover.freeze_for_count(db, body))


@router.post("/outbound/view")
def outbound_view(body: OutboundScan, db: Database, user=Depends(require_any_permission(*PICK))):
    return _read(db, user, lambda: outbound.view(db, body, int(user["sub"])), PICK)


@router.post("/outbound/preview")
def outbound_preview(body: OutboundPreview, db: Database, user=Depends(require_any_permission(*PICK))):
    return _read(db, user, lambda: outbound.preview(db, body), PICK)


@router.post("/outbound/pick")
def outbound_pick(body: OutboundPick, db: Database, user=Depends(require_any_permission(*PICK))):
    actor = require_write(db, user, *PICK, any_permission=True)
    return commit_result(db, lambda: outbound.confirm(db, body, int(actor["sub"])))


@router.post("/outbound/undo")
def outbound_undo(body: OutboundUndo, db: Database, user=Depends(require_any_permission(*PICK))):
    actor = require_write(db, user, *PICK, any_permission=True)
    return commit_result(db, lambda: outbound.undo(db, body, int(actor["sub"])))
