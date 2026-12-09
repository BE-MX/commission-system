"""Configure a warehouse's QR pilot under the warehouse row lock."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import ArkUser
from app.inventory.models import Warehouse
from app.inventory.schemas import WarehouseQrSettingsUpdate
from app.qr_inventory.models import StockLabel
from app.qr_inventory.schemas import PlaceCreate
from app.qr_inventory.service import create_place

STAGING_PLACE_NAME = "收货暂存"


class WarehouseNotFoundError(LookupError):
    pass


class InvalidWarehouseStaffError(ValueError):
    pass


def _settings(warehouse: Warehouse) -> dict:
    return {
        "qr_tracked": warehouse.qr_tracked,
        "keeper_user_id": warehouse.keeper_user_id,
        "supervisor_user_id": warehouse.supervisor_user_id,
        "staging_place_id": warehouse.staging_place_id,
        "version": warehouse.version,
    }


def get_settings(db: Session, warehouse_id: int) -> dict | None:
    warehouse = db.get(Warehouse, warehouse_id)
    return _settings(warehouse) if warehouse is not None else None


def _validate_staff(db: Session, body: WarehouseQrSettingsUpdate) -> None:
    staff = ((body.keeper_user_id, "保管员"), (body.supervisor_user_id, "主管"))
    user_ids = {user_id for user_id, _ in staff if user_id is not None}
    if not user_ids:
        return

    active_ids = set(db.scalars(
        select(ArkUser.id)
        .where(ArkUser.id.in_(sorted(user_ids)), ArkUser.is_active.is_(True), ArkUser.deleted_at.is_(None))
        .order_by(ArkUser.id)
        .with_for_update()
    ))
    for user_id, role in staff:
        if user_id is not None and user_id not in active_ids:
            raise InvalidWarehouseStaffError(f"{role}账号不存在或已停用")


def update_settings(
    db: Session, warehouse_id: int, body: WarehouseQrSettingsUpdate, *, actor_id: int,
) -> dict:
    warehouse = db.get(Warehouse, warehouse_id, populate_existing=True, with_for_update=True)
    if warehouse is None:
        raise WarehouseNotFoundError("仓库不存在")
    if not warehouse.active:
        raise ValueError("仓库已停用")
    if warehouse.version != body.expected_version:
        raise ValueError("仓库设置已变化，请刷新")
    _validate_staff(db, body)

    if body.qr_tracked and not warehouse.qr_tracked:
        # The warehouse row lock serializes settings updates, so avoid MySQL gap locks on empty label ranges.
        label_ids = (
            select(StockLabel.id)
            .where(StockLabel.warehouse_id == warehouse_id)
            .order_by(StockLabel.id)
        )
        goods_label = db.scalar(label_ids.where(StockLabel.kind.in_(("unit", "lot"))).limit(1))
        if goods_label is not None:
            raise ValueError("试点仓开启前不能已有货品码；请按上线顺序：冻结仓库 → 开启试点 → 按库位分批盘点建底 → 解冻")
        if warehouse.staging_place_id is None:
            staging_place_id = db.scalar(label_ids.where(
                StockLabel.kind == "place", StockLabel.status == "active", StockLabel.place_name == STAGING_PLACE_NAME,
            ).limit(1))
            if staging_place_id is None:
                place = create_place(db, PlaceCreate(warehouse_id=warehouse_id, name=STAGING_PLACE_NAME), actor_id=actor_id)
                staging_place_id = place["id"]
            warehouse.staging_place_id = staging_place_id

    warehouse.qr_tracked = body.qr_tracked
    warehouse.keeper_user_id = body.keeper_user_id
    warehouse.supervisor_user_id = body.supervisor_user_id
    warehouse.version += 1
    db.flush()
    return _settings(warehouse)
