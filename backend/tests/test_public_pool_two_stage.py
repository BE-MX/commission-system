"""公海两阶段背调：业务类型过滤、初步通过后暂停、用户手动触发、每批次上限（D8、D10）。"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.auth.models import ArkUser
from app.customer.models import CustomerAccount, CustomerResearchTask, PublicPoolBatch
from app.sales_automation import public_pool_service, service


def _user(db, user_id: int = 1) -> None:
    if db.get(ArkUser, user_id) is None:
        db.add(ArkUser(id=user_id, username=f"tp-{user_id}", password_hash="test-only",
                       real_name=f"Two Stage {user_id}", is_active=True))
        db.flush()


def _batch(db, business_types: list[str], batch_id: int = 1) -> PublicPoolBatch:
    row = PublicPoolBatch(
        id=batch_id,
        batch_date=date(2026, 11, 30),
        policy_version="public_pool_selection_v2",
        status="completed",
        quotas_json={"schema_version": "public_pool_quotas_v1"},
        selection_snapshot={"schema_version": "public_pool_selection_v1",
                            "policy": {"business_types": business_types}},
        result_counts={"schema_version": "public_pool_counts_v1"},
        idempotency_key=f"two-stage-{batch_id}",
    )
    db.add(row)
    db.flush()
    return row


def _customer(db, code: str) -> CustomerAccount:
    row = CustomerAccount(
        customer_code=code, display_name=code, canonical_company_name=f"{code} LLC",
        entity_type="registered_company", identity_status="verified",
        relationship_stage="discovered", relationship_stage_changed_at=datetime(2026, 11, 1, 8, 0),
        relationship_stage_reason="created", record_status="active", identity_confidence=1,
        profile_completeness=20, profile_input_seq=0,
    )
    db.add(row)
    db.flush()
    return row


def _task(db, batch: PublicPoolBatch, customer: CustomerAccount) -> CustomerResearchTask:
    task, created = public_pool_service.ensure_research_task(
        db,
        customer_id=customer.id,
        task_type="public_pool",
        source_ref_type="public_pool_batch",
        source_ref_id=str(batch.id),
        research_policy_version="research-v1",
        input_snapshot={"schema_version": "research_input_v1", "customer_id": customer.id},
        selection_reason=[{"reason": "unassigned_public_pool", "tier": "T3"}],
        tier="T3",
        created_by=1,
    )
    assert created
    db.flush()
    return task


@pytest.fixture
def batch_with_types(db):
    _user(db, 1)
    return _batch(db, ["salon"])


def _gate(db, task, token, relevance="core", business_type=None):
    return public_pool_service.submit_industry_gate(
        db, task.id, 1, "research-agent", token, relevance, "gate reason", business_type=business_type,
    )


def test_matching_business_type_passes_and_pauses_for_user(db, batch_with_types):
    task = _task(db, batch_with_types, _customer(db, "CUS-SALON"))
    _, token = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    row = _gate(db, task, token, business_type="salon")
    assert row.gate_status == "passed"
    assert row.task_status == "awaiting_user"
    assert row.claimed_by is None and row.lease_token_hash is None
    assert row.result_json["business_type"] == "salon"


def test_mismatched_business_type_is_stopped(db, batch_with_types):
    task = _task(db, batch_with_types, _customer(db, "CUS-RETAIL"))
    _, token = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    row = _gate(db, task, token, business_type="retailer")
    assert row.gate_status == "stopped"
    assert row.task_status == "skipped"
    assert row.result_json["stop_kind"] == "business_type_mismatch"


def test_unknown_business_type_is_stopped_when_filter_is_set(db, batch_with_types):
    task = _task(db, batch_with_types, _customer(db, "CUS-UNKNOWN"))
    _, token = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    row = _gate(db, task, token, business_type=None)
    assert row.gate_status == "stopped"
    assert row.result_json["stop_kind"] == "business_type_mismatch"


def test_without_type_filter_any_relevant_customer_passes(db):
    _user(db, 1)
    batch = _batch(db, [], batch_id=2)
    task = _task(db, batch, _customer(db, "CUS-ANY"))
    _, token = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    row = _gate(db, task, token, business_type=None)
    assert row.gate_status == "passed"
    assert row.task_status == "awaiting_user"


def test_awaiting_task_is_not_claimable_until_triggered(db, batch_with_types):
    task = _task(db, batch_with_types, _customer(db, "CUS-WAIT"))
    _, token = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    _gate(db, task, token, business_type="salon")
    with pytest.raises(service.ConflictError):
        public_pool_service.claim_task(db, task.id, 1, "research-agent")
    triggered = public_pool_service.trigger_detailed_research(db, task.id, 1)
    assert triggered.task_status == "pending"
    running, _ = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    assert running.task_status == "running"


def test_trigger_rejects_task_not_awaiting_user(db, batch_with_types):
    task = _task(db, batch_with_types, _customer(db, "CUS-NOTREADY"))
    with pytest.raises(service.ConflictError):
        public_pool_service.trigger_detailed_research(db, task.id, 1)


def test_awaiting_tasks_keep_customer_out_of_new_batches(db, batch_with_types):
    task = _task(db, batch_with_types, _customer(db, "CUS-HELD"))
    _, token = public_pool_service.claim_task(db, task.id, 1, "research-agent")
    _gate(db, task, token, business_type="salon")
    assert task.task_status in public_pool_service.ACTIVE_TASK_STATUSES


def test_detailed_trigger_is_capped_per_batch(db):
    _user(db, 1)
    batch = _batch(db, ["salon"], batch_id=3)
    for index in range(public_pool_service.DETAILED_TRIGGER_LIMIT):
        customer = _customer(db, f"CUS-CAP-{index:02d}")
        task = _task(db, batch, customer)
        task.gate_status = "passed"
        task.task_status = "completed"
    extra = _customer(db, "CUS-CAP-EXTRA")
    waiting = _task(db, batch, extra)
    waiting.gate_status = "passed"
    waiting.task_status = "awaiting_user"
    db.flush()
    with pytest.raises(service.ConflictError, match="上限"):
        public_pool_service.trigger_detailed_research(db, waiting.id, 1)
    assert waiting.task_status == "awaiting_user"


def test_preliminary_limit_constant_is_twenty():
    assert public_pool_service.PRELIMINARY_LIMIT == 20
    assert public_pool_service.DETAILED_TRIGGER_LIMIT == 20


def test_rule_schema_accepts_business_types_and_defaults_to_no_filter():
    from app.sales_automation.pool_rule_schema import PoolRules

    assert PoolRules().business_types == []
    rules = PoolRules(business_types=["salon", "salon", "wholesaler"])
    assert rules.business_types == ["salon", "wholesaler"]
    with pytest.raises(ValueError):
        PoolRules(business_types=["unknown_type"])


def test_real_batch_execution_selects_at_most_twenty(db):
    """真实执行批次：即使配额与总量设得更大，初步背调也只选出 20 家（D10）。"""
    _user(db, 1)
    batch = PublicPoolBatch(
        id=10,
        batch_date=date(2026, 11, 30),
        policy_version="public_pool_selection_v2",
        status="pending",
        quotas_json={"schema_version": "public_pool_quotas_v1",
                     "tiers": {"T1": 50, "T2": 50, "T3": 50}, "total_limit": 200},
        selection_snapshot={"schema_version": "public_pool_selection_v1",
                            "input_watermark": 10**9,
                            "policy": {"schema_version": "public_pool_selection_v1",
                                       "identity_statuses": ["verified"],
                                       "record_status": "active", "require_unassigned": True}},
        result_counts={"schema_version": "public_pool_counts_v1"},
        idempotency_key="two-stage-cap-10",
    )
    db.add(batch)
    db.flush()
    for index in range(25):
        _customer(db, f"CUS-LIMIT-{index:02d}")
    batch_id = batch.id  # 提交前取出，避免提交后刷新属性重新开启事务
    db.commit()  # 批次执行要求独立事务，先提交夹具数据
    executed = public_pool_service.execute_batch(db, batch_id)
    assert len(executed.selection_snapshot["selected_customer_ids"]) == public_pool_service.PRELIMINARY_LIMIT
    tasks = db.query(CustomerResearchTask).filter_by(source_ref_type="public_pool_batch", source_ref_id=str(batch_id)).all()
    assert len(tasks) == public_pool_service.PRELIMINARY_LIMIT
