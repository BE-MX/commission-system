"""公海激活工作台（阶段 2 人工闭环）服务层契约测试。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.auth.models import ArkUser
from app.customer.models import CustomerAccount, PublicPoolBatch
from app.customer.workflow_service import CustomerWorkflowConflict, CustomerWorkflowNotFound
from app.public_reactivation import service
from app.sales_automation import public_pool_service
from app.public_reactivation.models import PublicReactivationAction, PublicReactivationStep


START = date(2026, 12, 1)  # 周二


def _user(db, user_id: int) -> ArkUser:
    if db.get(ArkUser, user_id) is None:
        db.add(ArkUser(
            id=user_id,
            username=f"pr-{user_id}",
            password_hash="test-only",
            real_name=f"Reactivation {user_id}",
            is_active=True,
        ))
        db.flush()
    return db.get(ArkUser, user_id)


def _batch(db, batch_id: int = 1) -> PublicPoolBatch:
    row = PublicPoolBatch(
        id=batch_id,
        batch_date=START,
        policy_version="public_pool_selection_v2",
        status="completed",
        quotas_json={"schema_version": "public_pool_quotas_v1"},
        selection_snapshot={"schema_version": "public_pool_selection_v1"},
        result_counts={"schema_version": "public_pool_counts_v1"},
        idempotency_key=f"pr-test-{batch_id}",
    )
    db.add(row)
    db.flush()
    return row


def _customer(db, code: str) -> CustomerAccount:
    row = CustomerAccount(
        customer_code=code,
        display_name=code,
        canonical_company_name=f"{code} LLC",
        entity_type="registered_company",
        identity_status="verified",
        relationship_stage="discovered",
        relationship_stage_changed_at=datetime(2026, 11, 1, 8, 0),
        relationship_stage_reason="created",
        record_status="active",
        identity_confidence=1,
        profile_completeness=20,
        profile_input_seq=0,
    )
    db.add(row)
    db.flush()
    return row


def _pool_member(db, customer: CustomerAccount, batch_id: int) -> None:
    # 复用客户域的研究任务写入口，保证夹具字段与生产一致。
    _, created = public_pool_service.ensure_research_task(
        db,
        customer_id=customer.id,
        task_type="public_pool",
        source_ref_type="public_pool_batch",
        source_ref_id=str(batch_id),
        research_policy_version="research-v1",
        input_snapshot={"schema_version": "research_input_v1", "customer_id": customer.id},
        selection_reason=[{"reason": "unassigned_public_pool", "tier": "T3"}],
        tier="T3",
        created_by=1,
    )
    assert created
    db.flush()


@pytest.fixture
def seeded(db):
    _user(db, 1)
    _user(db, 2)
    batch = _batch(db, 1)
    member = _customer(db, "CUS-PR-MEMBER")
    outsider = _customer(db, "CUS-PR-OUTSIDER")
    _pool_member(db, member, 1)
    batch.selection_snapshot = {**batch.selection_snapshot, "selected_customer_ids": [member.id]}
    db.flush()
    return {"member": member, "outsider": outsider}


def test_membership_follows_batch_snapshot_not_task_source(db, seeded):
    # 批次 2 复用了客户在批次 1 上的活跃任务，但快照里没有该客户：不得入册。
    _batch(db, 2)
    db.get(PublicPoolBatch, 2).selection_snapshot = {"selected_customer_ids": []}
    db.get(PublicPoolBatch, 2).status = "completed"
    db.flush()
    with pytest.raises(service.ReactivationConflict):
        service.enroll(db, batch_id=2, customer_id=seeded["member"].id, actor_id=1)
    # 批次 1 快照包含该客户：正常入册
    item = service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    assert item.batch_id == 1


def test_http_enroll_and_owner_guard(db, seeded):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database import get_db
    from app.public_reactivation.router import router

    def _client(user_id: int) -> TestClient:
        app = FastAPI()
        app.include_router(router, prefix="/api/public-reactivation")
        app.dependency_overrides[get_db] = lambda: db
        for route in router.routes:
            for dep in route.dependant.dependencies:
                if dep.call is get_db:
                    continue
                app.dependency_overrides[dep.call] = lambda uid=user_id: {"sub": str(uid)}
        return TestClient(app)

    body ={"batch_id": 1, "customer_id": seeded["member"].id}
    created = _client(1).post("/api/public-reactivation/items", json=body)
    assert created.status_code == 200, created.text
    assert created.json()["data"]["owner_user_id"] == 1

    other = _client(2).post("/api/public-reactivation/items", json=body)
    assert other.status_code == 403

    outsider = _client(1).post(
        "/api/public-reactivation/items",
        json={"batch_id": 1, "customer_id": seeded["outsider"].id},
    )
    assert outsider.status_code == 409


def test_http_reads_only_own_items(db, seeded):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.database import get_db
    from app.public_reactivation.router import router

    service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)

    def _client(user_id: int) -> TestClient:
        app = FastAPI()
        app.include_router(router, prefix="/api/public-reactivation")
        app.dependency_overrides[get_db] = lambda: db
        for route in router.routes:
            for dep in route.dependant.dependencies:
                if dep.call is get_db:
                    continue
                app.dependency_overrides[dep.call] = lambda uid=user_id: {"sub": str(uid)}
        return TestClient(app)

    mine =_client(1).get("/api/public-reactivation/items").json()["data"]
    assert mine["total"] == 1
    theirs = _client(2).get("/api/public-reactivation/items").json()["data"]
    assert theirs["total"] == 0


def _enrolled_sequence(db, seeded):
    item = service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    service.start_sequence(db, item_id=item.id, actor_id=1, start_date=START)
    return item


def test_enroll_only_pool_members_and_is_idempotent(db, seeded):
    first = service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    again = service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    assert first.id == again.id
    assert first.status == "待激活"
    with pytest.raises(service.ReactivationConflict):
        service.enroll(db, batch_id=1, customer_id=seeded["outsider"].id, actor_id=1)


def test_start_sequence_creates_seven_workday_spaced_steps(db, seeded):
    item = _enrolled_sequence(db, seeded)
    steps = db.query(PublicReactivationStep).filter_by(item_id=item.id).order_by(PublicReactivationStep.step_no).all()
    assert [s.step_no for s in steps] == list(range(1, 8))
    assert all(s.status == "草稿" for s in steps)
    assert steps[0].planned_date == START
    assert steps[1].planned_date > steps[0].planned_date
    assert all(steps[i].planned_date < steps[i + 1].planned_date for i in range(6))
    assert item.status == "序列中"
    with pytest.raises(service.ReactivationConflict):
        service.start_sequence(db, item_id=item.id, actor_id=1, start_date=START)


def test_only_owner_can_operate(db, seeded):
    item = _enrolled_sequence(db, seeded)
    with pytest.raises(service.ReactivationForbidden):
        service.get_item(db, item_id=item.id, actor_id=2)
    step = db.query(PublicReactivationStep).filter_by(item_id=item.id, step_no=1).one()
    with pytest.raises(service.ReactivationForbidden):
        service.approve_step(db, step_id=step.id, actor_id=2, content="hello")


def test_approve_then_check_in(db, seeded):
    item = _enrolled_sequence(db, seeded)
    step = db.query(PublicReactivationStep).filter_by(item_id=item.id, step_no=1).one()
    with pytest.raises(service.ReactivationConflict):
        service.check_in(db, step_id=step.id, actor_id=1)
    with pytest.raises(service.ReactivationConflict):
        service.approve_step(db, step_id=step.id, actor_id=1, content="   ")
    service.approve_step(db, step_id=step.id, actor_id=1, content="您好，关于交期……")
    assert step.status == "已审批"
    assert step.content_hash and len(step.content_hash) == 64
    service.check_in(db, step_id=step.id, actor_id=1, note="已电话联系")
    assert step.status == "已打卡"
    assert step.checked_in_by == 1
    # 已打卡的轮次不可再审批
    with pytest.raises(service.ReactivationConflict):
        service.approve_step(db, step_id=step.id, actor_id=1, content="改稿")
    actions = [a.action_type for a in db.query(PublicReactivationAction).filter_by(item_id=item.id)]
    assert {"enroll", "start_sequence", "approve", "check_in"} <= set(actions)


def test_start_on_weekend_places_first_step_on_next_workday(db, seeded):
    item = service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    saturday = date(2026, 11, 28)
    service.start_sequence(db, item_id=item.id, actor_id=1, start_date=saturday)
    first = db.query(PublicReactivationStep).filter_by(item_id=item.id, step_no=1).one()
    assert first.planned_date == date(2026, 11, 30)  # 周一


def test_sequence_crossing_uncovered_calendar_year_is_rejected(db, seeded):
    item = service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    # 2026 日历之外的年份未录入：不得静默排出错误日期
    with pytest.raises(service.ReactivationConflict, match="日历"):
        service.start_sequence(db, item_id=item.id, actor_id=1, start_date=date(2026, 12, 15))


def test_check_in_note_is_not_written_to_action_log(db, seeded):
    item = _enrolled_sequence(db, seeded)
    step = db.query(PublicReactivationStep).filter_by(item_id=item.id, step_no=1).one()
    service.approve_step(db, step_id=step.id, actor_id=1, content="草稿")
    service.check_in(db, step_id=step.id, actor_id=1, note="张三 zhang@example.com 13800000000")
    logs = db.query(PublicReactivationAction).filter_by(item_id=item.id, action_type="check_in").all()
    assert logs and all("zhang" not in str(a.payload) and "13800000000" not in str(a.payload) for a in logs)


def test_duplicate_enroll_by_other_owner_is_forbidden(db, seeded):
    service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=1)
    with pytest.raises(service.ReactivationForbidden):
        service.enroll(db, batch_id=1, customer_id=seeded["member"].id, actor_id=2)


def test_upgrade_maps_missing_customer_to_not_found(db, seeded, monkeypatch):
    item = _enrolled_sequence(db, seeded)

    def _missing(*args, **kwargs):
        raise CustomerWorkflowNotFound("customer missing")

    monkeypatch.setattr(service, "claim_public_pool_customer", _missing)
    with pytest.raises(service.ReactivationNotFound):
        service.upgrade(db, item_id=item.id, actor_id=1)


def test_overdue_marks_after_two_workdays_only(db, seeded):
    item = _enrolled_sequence(db, seeded)
    step = db.query(PublicReactivationStep).filter_by(item_id=item.id, step_no=1).one()
    cutoff = service.offset_workdays(START, service.OVERDUE_GRACE_WORKDAYS)
    assert service.mark_overdue(db, today=cutoff) == 0
    assert step.status == "草稿"
    assert service.mark_overdue(db, today=cutoff + timedelta(days=1)) >= 1
    assert step.status == "延误"


def test_overdue_uses_beijing_today_by_default(db, seeded, monkeypatch):
    item = _enrolled_sequence(db, seeded)
    step = db.query(PublicReactivationStep).filter_by(item_id=item.id, step_no=1).one()
    cutoff = service.offset_workdays(START, service.OVERDUE_GRACE_WORKDAYS)
    monkeypatch.setattr(service, "beijing_today", lambda: cutoff)
    assert service.mark_overdue(db) == 0
    monkeypatch.setattr(service, "beijing_today", lambda: cutoff + timedelta(days=1))
    service.mark_overdue(db)
    assert step.status == "延误"


def test_upgrade_maps_claim_conflict_and_keeps_steps(db, seeded, monkeypatch):
    item = _enrolled_sequence(db, seeded)

    def _rejected(*args, **kwargs):
        raise CustomerWorkflowConflict("QUALIFICATION_REQUIRED")

    monkeypatch.setattr(service, "claim_public_pool_customer", _rejected)
    with pytest.raises(service.ReactivationConflict, match="QUALIFICATION_REQUIRED"):
        service.upgrade(db, item_id=item.id, actor_id=1)
    assert item.status == "序列中"


def test_upgrade_cancels_unchecked_steps_and_records_claim(db, seeded, monkeypatch):
    item = _enrolled_sequence(db, seeded)
    steps = db.query(PublicReactivationStep).filter_by(item_id=item.id).order_by(PublicReactivationStep.step_no).all()
    service.approve_step(db, step_id=steps[0].id, actor_id=1, content="第一轮")
    service.check_in(db, step_id=steps[0].id, actor_id=1)
    service.approve_step(db, step_id=steps[1].id, actor_id=1, content="第二轮")

    class _Assignment:
        id = 987

    seen = {}

    def _claim(db_, **kwargs):
        seen.update(kwargs)
        return _Assignment()

    monkeypatch.setattr(service, "claim_public_pool_customer", _claim)
    service.upgrade(db, item_id=item.id, actor_id=1)

    assert seen["allowed_user_ids"] == {1}
    assert seen["scope_type"] == "source"
    assert seen["scope_ref_id"] == "public_pool"
    assert item.status == "已升舱"
    assert item.claim_assignment_id == 987
    assert item.upgraded_at is not None
    statuses = [s.status for s in sorted(steps, key=lambda s: s.step_no)]
    assert statuses[0] == "已打卡"
    assert all(s == "已取消" for s in statuses[1:])
    with pytest.raises(service.ReactivationConflict):
        service.upgrade(db, item_id=item.id, actor_id=1)
