"""Lease-protected Agent worker operations."""

from datetime import datetime, timedelta
from app.core.time import beijing_now, utc_now_naive
import hashlib
import logging
import secrets

from sqlalchemy.orm import Session

from app.agent_runtime import artifact_service
from app.agent_runtime.contracts import RunStatus
from app.agent_runtime.errors import ConflictError, LeaseError, NotFoundError
from app.agent_runtime.event_service import append_event, next_sequence
from app.agent_runtime.models import AgentProfile, AgentRun, AgentSession
from app.agent_runtime.schemas import ArtifactInput, WorkerEventInput
from app.agent_runtime.state_machine import require_transition
from app.agent_runtime.token_service import create_run_token
from app.core.config import get_settings
from app.ai.models import AiPreset


logger = logging.getLogger("commission.agent_runtime.worker")

_FIRST_PARTY_ARTIFACT_TYPES = {
    "customer_order_copilot": "copilot_answer",
    "repurchase_risk_analyst": "repurchase_action_card",
    "sales_discovery_shadow": "sales_discovery_shadow_result",
}


def _utc_now() -> datetime:
    return utc_now_naive()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _runtime_limits(profile: AgentProfile) -> tuple[int, int]:
    limits = profile.limits_json or {}
    settings = get_settings()
    max_steps = min(
        int(limits.get("max_steps", settings.AGENT_RUNTIME_MAX_STEPS_PER_RUN)),
        settings.AGENT_RUNTIME_MAX_STEPS_PER_RUN,
    )
    timeout_seconds = min(
        int(limits.get("timeout_seconds", settings.AGENT_RUNTIME_RUN_TIMEOUT_SECONDS)),
        settings.AGENT_RUNTIME_RUN_TIMEOUT_SECONDS,
    )
    return max_steps, timeout_seconds


def _fail_runtime_limit(db: Session, row: AgentRun, message: str) -> None:
    require_transition(row.status, RunStatus.FAILED)
    row.status = RunStatus.FAILED.value
    row.completed_at = beijing_now()
    row.error_code = "RUN_LIMIT_EXCEEDED"
    row.error_message = message
    row.lease_token_hash = None
    row.lease_expires_at = None
    append_event(
        db, row,
        event_id=f"run-{row.id}-limit-{row.attempt_no}",
        event_type="run.failed",
        actor_type="control_plane",
        payload={"error_code": row.error_code, "message": message},
        visibility="admin",
    )
    from app.customer.delegation_guard_service import record_run_stop
    record_run_stop(db, row)
    db.commit()


def reconcile_expired_runs(db: Session, *, limit: int = 100) -> int:
    now = _utc_now()
    candidates = db.query(AgentRun).filter(
        AgentRun.status.in_([RunStatus.LEASED.value, RunStatus.RUNNING.value, RunStatus.WAITING_INPUT.value]),
        AgentRun.lease_expires_at.isnot(None),
        AgentRun.lease_expires_at <= now,
    ).order_by(AgentRun.lease_expires_at).limit(limit).all()
    count = 0
    from app.customer.delegation_guard_service import lock_delegation_for_stop, record_run_stop
    for candidate in candidates:
        lock_delegation_for_stop(db, candidate)
        row = db.query(AgentRun).filter(AgentRun.id == candidate.id,
            AgentRun.status.in_([RunStatus.LEASED.value, RunStatus.RUNNING.value, RunStatus.WAITING_INPUT.value]),
            AgentRun.lease_expires_at <= now).populate_existing().with_for_update(skip_locked=True).one_or_none()
        if row is None:
            continue
        count += 1
        previous_worker = row.claimed_by
        if row.status == RunStatus.LEASED.value:
            if row.cancel_requested:
                require_transition(row.status, RunStatus.CANCELLED)
                row.status = RunStatus.CANCELLED.value
                row.completed_at = beijing_now()
                row.lease_token_hash = None
                row.lease_expires_at = None
                append_event(db, row, event_id=f"run-{row.id}-cancelled-expired-{row.attempt_no}",
                    event_type="run.cancelled", actor_type="control_plane", payload={"reason": "cancelled_before_start"})
            elif row.attempt_no < row.max_attempts:
                require_transition(row.status, RunStatus.QUEUED)
                row.status = RunStatus.QUEUED.value
                row.claimed_by = None
                row.lease_token_hash = None
                row.lease_expires_at = None
                append_event(
                    db, row,
                    event_id=f"run-{row.id}-requeued-{row.attempt_no}",
                    event_type="run.requeued",
                    actor_type="control_plane",
                    payload={"expired_worker": previous_worker, "attempt_no": row.attempt_no},
                    visibility="admin",
                )
            else:
                require_transition(row.status, RunStatus.FAILED)
                row.status = RunStatus.FAILED.value
                row.completed_at = beijing_now()
                row.error_code = "WORKER_LEASE_EXHAUSTED"
                row.error_message = "Worker 多次领取后均未开始执行"
                row.lease_token_hash = None
                row.lease_expires_at = None
                append_event(
                    db, row,
                    event_id=f"run-{row.id}-lease-exhausted-{row.attempt_no}",
                    event_type="run.failed",
                    actor_type="control_plane",
                    payload={"expired_worker": previous_worker, "attempt_no": row.attempt_no,
                             "error_code": row.error_code},
                    visibility="admin",
                )
        else:
            require_transition(row.status, RunStatus.AMBIGUOUS)
            row.status = RunStatus.AMBIGUOUS.value
            row.completed_at = beijing_now()
            row.error_code = "WORKER_LEASE_EXPIRED"
            row.error_message = "Worker 在执行期间失联，任务结果不确定，禁止自动重试"
            row.lease_token_hash = None
            row.lease_expires_at = None
            append_event(
                db, row,
                event_id=f"run-{row.id}-ambiguous-lease-{row.attempt_no}",
                event_type="run.ambiguous",
                actor_type="control_plane",
                payload={"expired_worker": previous_worker, "attempt_no": row.attempt_no},
                visibility="admin",
            )
        if row.status in {"failed", "cancelled", "ambiguous"}:
            record_run_stop(db, row)
    if count:
        db.flush()
    return count


def reconcile_expired_runs_job() -> int:
    """Scheduler entry point so stale leases clear even with no live Worker."""
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        count = reconcile_expired_runs(db)
        db.commit()
        return count


def claim_run(db: Session, *, worker_id: str, runtimes: list[str]) -> dict | None:
    if not get_settings().AGENT_RUNTIME_ENABLED:
        return None
    reconcile_expired_runs(db)
    row = db.query(AgentRun).filter(
        AgentRun.status == RunStatus.QUEUED.value,
        AgentRun.source_runtime.in_(runtimes),
        AgentRun.attempt_no < AgentRun.max_attempts,
    ).order_by(AgentRun.created_at, AgentRun.id).first()
    if row is None:
        db.commit()
        return None
    from app.customer.delegation_guard_service import guard_runtime_run
    guard_error = None
    try:
        guard_runtime_run(db, row, lock=True)
    except ConflictError as exc:
        guard_error = str(exc)
        from app.customer.delegation_guard_service import lock_delegation_for_stop
        lock_delegation_for_stop(db, row)
    row = db.query(AgentRun).filter(AgentRun.id == row.id, AgentRun.status == RunStatus.QUEUED.value).populate_existing().with_for_update(skip_locked=True).one_or_none()
    if row is None:
        db.commit()
        return None
    if guard_error:
        row.cancel_requested = True
        row.error_code = guard_error
    if row.cancel_requested:
        require_transition(row.status, RunStatus.CANCELLED)
        row.status = RunStatus.CANCELLED.value
        row.completed_at = beijing_now()
        append_event(
            db, row,
            event_id=f"run-{row.id}-cancelled-on-claim",
            event_type="run.cancelled",
            actor_type="control_plane",
            payload={"reason": "cancel_requested"},
        )
        from app.customer.delegation_guard_service import record_run_stop
        record_run_stop(db, row)
        db.commit()
        return None

    profile = db.query(AgentProfile).filter(AgentProfile.id == row.profile_id).one()
    if profile.status != "active":
        require_transition(row.status, RunStatus.FAILED)
        row.status = RunStatus.FAILED.value
        row.completed_at = beijing_now()
        row.error_code = "PROFILE_DISABLED"
        row.error_message = "Agent Profile 已停用"
        append_event(
            db, row,
            event_id=f"run-{row.id}-profile-disabled",
            event_type="run.failed",
            actor_type="control_plane",
            payload={"error_code": row.error_code},
        )
        db.commit()
        return None

    settings = get_settings()
    if row.source_runtime == "dsh" and not settings.AGENT_RUNTIME_DSH_ENABLED:
        db.commit()
        return None
    lease_token = secrets.token_urlsafe(32)
    require_transition(row.status, RunStatus.LEASED)
    # Row locks serialize MySQL claimers; the conditional update also closes
    # the race on SQLite and any dialect that ignores FOR UPDATE.
    claimed = db.query(AgentRun).filter(AgentRun.id == row.id,
        AgentRun.status == RunStatus.QUEUED.value, AgentRun.attempt_no == row.attempt_no,
        AgentRun.cancel_requested.is_(False)).update({
            AgentRun.status: RunStatus.LEASED.value, AgentRun.claimed_by: worker_id,
            AgentRun.lease_token_hash: _hash_token(lease_token),
            AgentRun.lease_expires_at: _utc_now() + timedelta(seconds=settings.AGENT_RUNTIME_WORKER_LEASE_SECONDS),
            AgentRun.attempt_no: row.attempt_no + 1,
        }, synchronize_session=False)
    if not claimed:
        db.commit()
        return None
    db.refresh(row)
    append_event(
        db, row,
        event_id=f"run-{row.id}-claimed-{row.attempt_no}",
        event_type="run.claimed",
        actor_type="control_plane",
        payload={"worker_id": worker_id, "attempt_no": row.attempt_no},
        visibility="admin",
    )
    run_token_ttl = max(
        settings.AGENT_RUNTIME_RUN_TIMEOUT_SECONDS,
        int((profile.limits_json or {}).get("timeout_seconds", 0)),
    ) + settings.AGENT_RUNTIME_WORKER_LEASE_SECONDS
    delegated_token = create_run_token(row, profile, ttl_seconds=run_token_ttl)
    db.commit()
    return {
        "run_id": row.id,
        "session_id": row.session_id,
        "profile_key": profile.profile_key,
        "profile_version": profile.version,
        "runtime": row.source_runtime,
        "mode": row.mode,
        "lease_token": lease_token,
        "lease_expires_at": row.lease_expires_at.isoformat(),
        "run_token": delegated_token,
        "next_sequence_no": next_sequence(db, row.id),
    }


def _leased_run(db: Session, run_id: int, *, worker_id: str, lease_token: str, stopping=False) -> AgentRun:
    from app.customer.delegation_guard_service import guard_runtime_run
    candidate = db.get(AgentRun, run_id)
    if candidate is not None and (stopping or candidate.cancel_requested):
        from app.customer.delegation_guard_service import lock_delegation_for_stop
        lock_delegation_for_stop(db, candidate)
    guard_error = None
    if candidate is not None and not candidate.cancel_requested:
        try:
            guard_runtime_run(db, candidate, lock=True)
        except ConflictError as exc:
            if not stopping:
                raise
            guard_error = str(exc)
    row = db.query(AgentRun).filter(AgentRun.id == run_id).populate_existing().with_for_update().one_or_none()
    if row is None:
        raise NotFoundError("Agent 任务不存在")
    if row.status not in {RunStatus.LEASED.value, RunStatus.RUNNING.value, RunStatus.WAITING_INPUT.value}:
        raise LeaseError("Agent 任务不处于可提交状态")
    if row.claimed_by != worker_id:
        raise LeaseError("Agent Worker 与租约不匹配")
    if not lease_token or not secrets.compare_digest(row.lease_token_hash or "", _hash_token(lease_token)):
        raise LeaseError("Agent 租约令牌无效")
    if row.lease_expires_at is None or row.lease_expires_at <= _utc_now():
        raise LeaseError("Agent 租约已经过期")
    if guard_error:
        row.cancel_requested = True
        row.error_code = guard_error
    return row


def heartbeat(
    db: Session,
    run_id: int,
    *,
    worker_id: str,
    lease_token: str,
    runtime_run_id: str | None,
    steps_used: int | None,
) -> AgentRun:
    row = _leased_run(db, run_id, worker_id=worker_id, lease_token=lease_token)
    if row.cancel_requested:
        # Return the stop request without renewing a lease indefinitely.
        db.commit()
        db.refresh(row)
        return row
    profile = db.query(AgentProfile).filter(AgentProfile.id == row.profile_id).one()
    max_steps, timeout_seconds = _runtime_limits(profile)
    effective_steps = steps_used if steps_used is not None else row.steps_used
    if effective_steps > max_steps:
        _fail_runtime_limit(db, row, "Agent 步骤数超过 Profile 限制")
        raise ConflictError("Agent 步骤数超过 Profile 限制")
    if row.started_at and (beijing_now() - row.started_at).total_seconds() > timeout_seconds:
        _fail_runtime_limit(db, row, "Agent 执行时间超过 Profile 限制")
        raise ConflictError("Agent 执行时间超过 Profile 限制")
    if runtime_run_id:
        if row.runtime_run_id and row.runtime_run_id != runtime_run_id:
            raise ConflictError("Runtime Run ID 不能变更")
        row.runtime_run_id = runtime_run_id
    if steps_used is not None:
        if steps_used < row.steps_used:
            raise ConflictError("steps_used 不能回退")
        row.steps_used = steps_used
    row.lease_expires_at = _utc_now() + timedelta(seconds=get_settings().AGENT_RUNTIME_WORKER_LEASE_SECONDS)
    db.commit()
    db.refresh(row)
    return row


def get_context(db: Session, run_id: int, *, worker_id: str, lease_token: str) -> dict:
    row = _leased_run(db, run_id, worker_id=worker_id, lease_token=lease_token)
    if row.cancel_requested:
        raise ConflictError("任务已请求取消，禁止继续读取运行上下文")
    profile = db.query(AgentProfile).filter(AgentProfile.id == row.profile_id).one()
    session = db.query(AgentSession).filter(AgentSession.id == row.session_id).one()
    preset = db.query(AiPreset).filter(
        AiPreset.preset_name == profile.model_preset,
        AiPreset.deleted_at.is_(None),
        AiPreset.is_enabled.is_(True),
    ).one_or_none()
    if preset is None:
        raise ConflictError(f"Agent 模型预设 {profile.model_preset} 不存在或未启用")
    return {
        "run": {
            "id": row.id,
            "input": row.input_json or {},
            "business_ref_type": row.business_ref_type,
            "business_ref_id": row.business_ref_id,
            "context_snapshot": row.context_snapshot or {},
            "cancel_requested": bool(row.cancel_requested),
        },
        "session": {
            "id": session.id,
            "title": session.title,
            "context_type": session.context_type,
            "context_id": session.context_id,
            "runtime_session_id": session.runtime_session_id,
        },
        "profile": {
            "id": profile.id,
            "profile_key": profile.profile_key,
            "name": profile.name,
            "version": profile.version,
            "model_preset": profile.model_preset,
            "model": preset.model,
            "system_prompt": profile.system_prompt,
            "prompt_hash": profile.prompt_hash,
            "skill_manifest": profile.skill_manifest or [],
            "tool_allowlist": profile.tool_allowlist or [],
            "limits": profile.limits_json or {},
            "policy": profile.policy_json or {},
            "output_schema": profile.output_schema or {},
        },
        "next_sequence_no": next_sequence(db, row.id),
    }


def append_worker_events(
    db: Session,
    run_id: int,
    *,
    worker_id: str,
    lease_token: str,
    events: list[WorkerEventInput],
) -> tuple[AgentRun, int]:
    row = _leased_run(db, run_id, worker_id=worker_id, lease_token=lease_token)
    if row.cancel_requested:
        raise ConflictError("任务已请求取消，Worker 应停止执行并提交失败/取消")
    first_new = next((item for item in events if item.sequence_no >= next_sequence(db, row.id)), None)
    if row.status == RunStatus.LEASED.value:
        if first_new is None or first_new.event_type != "run.started":
            raise ConflictError("租约任务的第一个新事件必须是 run.started")
        require_transition(row.status, RunStatus.RUNNING)
        row.status = RunStatus.RUNNING.value
        row.started_at = row.started_at or beijing_now()
    forbidden = {"run.created", "run.claimed", "run.requeued", "run.completed", "run.failed", "run.cancelled", "run.ambiguous"}
    waiting = None
    for index, item in enumerate(events):
        if item.event_type in forbidden:
            raise ConflictError(f"{item.event_type} 只能由方舟控制面写入")
        append_event(
            db, row,
            event_id=item.event_id,
            event_type=item.event_type,
            actor_type=item.actor_type,
            payload=item.payload,
            visibility=item.visibility,
            sequence_no=item.sequence_no,
            schema_version=item.schema_version,
            raw_payload_cipher=item.raw_payload_cipher,
            source_event_ids=item.source_event_ids,
            created_at=item.created_at,
        )
        if item.event_type == "run.waiting_input" and (row.input_json or {}).get("delegation_id") is not None:
            if index != len(events) - 1:
                raise ConflictError("等待输入必须是本批最后一个事件")
            if not item.payload.get("review_at") or not str(item.payload.get("resume_condition") or "").strip():
                raise ConflictError("委派等待需要继续条件和未来复核时间")
            waiting = item.payload
        elif item.event_type == "run.waiting_input":
            require_transition(row.status, RunStatus.WAITING_INPUT)
            row.status = RunStatus.WAITING_INPUT.value
    if waiting is not None:
        from app.customer.delegation_guard_service import finish_delegation
        finish_delegation(db, row, [], waiting_payload=waiting)
        require_transition(row.status, RunStatus.COMPLETED)
        row.status = RunStatus.COMPLETED.value
        row.completed_at = beijing_now()
        row.lease_token_hash = None
        row.lease_expires_at = None
        append_event(db, row, event_id=f"run-{row.id}-completed", event_type="run.completed",
            actor_type="control_plane", payload={"reason": "waiting_for_new_input", "review_at": waiting["review_at"]})
    db.commit()
    db.refresh(row)
    return row, next_sequence(db, row.id)


def complete_run(
    db: Session,
    run_id: int,
    *,
    worker_id: str,
    lease_token: str,
    runtime_run_id: str | None,
    artifacts: list[ArtifactInput],
    steps_used: int,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd,
) -> tuple[AgentRun, list]:
    row = _leased_run(db, run_id, worker_id=worker_id, lease_token=lease_token)
    if row.cancel_requested:
        require_transition(row.status, RunStatus.CANCELLED)
        row.status = RunStatus.CANCELLED.value
        row.completed_at = beijing_now()
        append_event(
            db, row,
            event_id=f"run-{row.id}-cancelled-by-worker",
            event_type="run.cancelled",
            actor_type="control_plane",
            payload={"worker_id": worker_id, "reason": "cancel_requested"},
        )
        from app.customer.delegation_guard_service import record_run_stop
        record_run_stop(db, row)
        db.commit()
        return row, []
    if row.status not in {RunStatus.RUNNING.value, RunStatus.WAITING_INPUT.value}:
        raise ConflictError("Worker 必须先提交 run.started 才能完成任务")
    profile = db.query(AgentProfile).filter(AgentProfile.id == row.profile_id).one()
    if profile.output_schema and not artifacts:
        raise ConflictError("该 Agent Profile 必须提交至少一个成果")
    policy = profile.policy_json or {}
    max_artifacts = int(policy.get("max_artifacts") or 1)
    if len(artifacts) > max_artifacts:
        raise ConflictError(f"该 Agent Profile 最多提交 {max_artifacts} 个成果")
    expected_artifact_type = str(
        policy.get("artifact_type") or _FIRST_PARTY_ARTIFACT_TYPES.get(profile.profile_key) or ""
    )
    if expected_artifact_type and any(item.artifact_type != expected_artifact_type for item in artifacts):
        raise ConflictError(f"该 Agent Profile 只接受 {expected_artifact_type} 成果")
    created = [
        artifact_service.create_artifact(
            db, row, profile,
            artifact_type=item.artifact_type,
            schema_version=item.schema_version,
            title=item.title,
            content=item.content,
            evidence=item.evidence,
        )
        for item in artifacts
    ]
    if runtime_run_id:
        if row.runtime_run_id and row.runtime_run_id != runtime_run_id:
            raise ConflictError("Runtime Run ID 不能变更")
        row.runtime_run_id = runtime_run_id
    limits = profile.limits_json or {}
    max_steps, timeout_seconds = _runtime_limits(profile)
    if steps_used > max_steps:
        raise ConflictError("Agent 步骤数超过 Profile 限制")
    if row.started_at and (beijing_now() - row.started_at).total_seconds() > timeout_seconds:
        raise ConflictError("Agent 执行时间超过 Profile 限制")
    max_total_tokens = int(limits.get("max_total_tokens") or 0)
    if max_total_tokens and max(row.prompt_tokens + row.completion_tokens, prompt_tokens + completion_tokens) > max_total_tokens:
        raise ConflictError("Agent Run Token 预算已用尽")
    require_transition(row.status, RunStatus.COMPLETED)
    row.status = RunStatus.COMPLETED.value
    row.steps_used = steps_used
    # DSH uses Ark's model gateway, whose counters are authoritative.  max()
    # also keeps native/OpenClaw workers compatible when they report usage at
    # completion without going through that gateway.
    row.prompt_tokens = max(row.prompt_tokens, prompt_tokens)
    row.completion_tokens = max(row.completion_tokens, completion_tokens)
    row.cost_usd = cost_usd
    row.completed_at = beijing_now()
    row.lease_token_hash = None
    row.lease_expires_at = None
    append_event(
        db, row,
        event_id=f"run-{row.id}-completed",
        event_type="run.completed",
        actor_type="control_plane",
        payload={
            "artifact_ids": [item.id for item in created],
            "steps_used": steps_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_usd": str(cost_usd),
        },
    )
    from app.customer.delegation_guard_service import finish_delegation
    finish_delegation(db, row, created)
    db.commit()
    for item in created:
        db.refresh(item)
    db.refresh(row)
    return row, created


def fail_run(
    db: Session,
    run_id: int,
    *,
    worker_id: str,
    lease_token: str,
    error_code: str,
    error_message: str,
    ambiguous: bool,
) -> AgentRun:
    row = _leased_run(db, run_id, worker_id=worker_id, lease_token=lease_token, stopping=True)
    if ambiguous:
        target = RunStatus.AMBIGUOUS
        event_type = "run.ambiguous"
    elif row.cancel_requested:
        target = RunStatus.CANCELLED
        event_type = "run.cancelled"
    else:
        target = RunStatus.FAILED
        event_type = "run.failed"
    require_transition(row.status, target)
    effective_error_code = error_code
    if (
        target == RunStatus.FAILED
        and isinstance(row.context_snapshot, dict)
        and row.context_snapshot.get("last_gateway_rejection") == "TOKEN_BUDGET_EXHAUSTED"
        and error_code == "DSH_EXECUTION_FAILED"
    ):
        effective_error_code = "TOKEN_BUDGET_EXHAUSTED"
    row.status = target.value
    row.error_code = effective_error_code
    row.error_message = error_message
    row.completed_at = beijing_now()
    row.lease_token_hash = None
    row.lease_expires_at = None
    if target == RunStatus.FAILED and row.business_ref_type == "customer_action" and row.business_ref_id:
        from app.agent_runtime.orchestration import is_budget_only_failed_run
        from app.customer.models import CustomerAction

        if is_budget_only_failed_run(db, row):
            try:
                action_id = int(row.business_ref_id)
            except (TypeError, ValueError) as exc:
                logger.warning("Ignoring non-integer customer_action ref on fail_run: %s", type(exc).__name__)
                print(f"[agent_runtime.worker] non-integer action ref: {type(exc).__name__}", flush=True)
                action_id = None
            if action_id is not None:
                action = db.get(CustomerAction, action_id)
                if action is not None and action.status == "pending" and action.agent_run_id == row.id:
                    action.agent_run_id = None
    append_event(
        db, row,
        event_id=f"run-{row.id}-{target.value}-{row.attempt_no}",
        event_type=event_type,
        actor_type="control_plane",
        payload={"error_code": effective_error_code, "error_message": error_message, "worker_id": worker_id},
        visibility="admin",
    )
    from app.customer.delegation_guard_service import record_run_stop
    record_run_stop(db, row)
    db.commit()
    db.refresh(row)
    return row
