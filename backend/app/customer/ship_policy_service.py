"""Read and audit changes to a customer's shipment payment policy."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.time import beijing_now
from app.customer.fact_service import append_customer_event
from app.customer.models import CustomerAccount
from app.customer.schemas import ShipPolicyUpdate
from app.customer.workflow_service import CustomerWorkflowConflict, CustomerWorkflowNotFound


def get_policy(db: Session, account_id: int) -> dict:
    policy = db.execute(
        select(CustomerAccount.ship_policy, CustomerAccount.credit_days, CustomerAccount.version)
        .where(CustomerAccount.id == account_id, CustomerAccount.record_status == "active")
    ).mappings().one_or_none()
    if policy is None:
        raise CustomerWorkflowNotFound("客户不存在")
    return dict(policy)


def update_policy(db: Session, account_id: int, payload: ShipPolicyUpdate, actor_id: int) -> dict:
    before = get_policy(db, account_id)
    if before["version"] != payload.expected_version:
        raise CustomerWorkflowConflict("发货策略已变更，请刷新后重试")

    after = {
        "ship_policy": payload.ship_policy,
        "credit_days": payload.credit_days,
        "version": payload.expected_version + 1,
    }
    now = beijing_now()
    result = db.execute(
        update(CustomerAccount)
        .where(
            CustomerAccount.id == account_id,
            CustomerAccount.record_status == "active",
            CustomerAccount.version == payload.expected_version,
        )
        .values(**after, updated_by=actor_id, updated_at=now)
    )
    if result.rowcount != 1:
        raise CustomerWorkflowConflict("发货策略已变更，请刷新后重试")

    append_customer_event(
        db,
        customer_id=account_id,
        event_type="ship_policy.changed",
        event_source="manual",
        event_title="发货付款策略已修改",
        event_payload={"before": before, "after": after},
        payload_schema_version="customer_event_v1",
        occurred_at=now,
        source_ref_type="customer",
        source_ref_id=str(account_id),
        visibility_scope="management",
        actor_user_id=actor_id,
    )
    db.commit()
    return after
