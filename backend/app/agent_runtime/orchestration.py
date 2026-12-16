"""Business-event and scheduled entry points for first-party Agent Profiles."""

from __future__ import annotations

from datetime import date
from app.core import time as core_time
from app.core.time import beijing_now, beijing_today
import hashlib
import logging

from sqlalchemy import String, and_, cast, exists, func, or_
from sqlalchemy.orm import Session

from app.agent_runtime import service
from app.agent_runtime.contracts import ACTIVE_RUN_STATUSES, RunStatus
from app.agent_runtime.errors import ConflictError, NotFoundError
from app.agent_runtime.models import AgentArtifact, AgentEvent, AgentProfile, AgentRun, AgentSession
from app.ai.agent_service import remaining_daily_profile_budget
from app.ai.models import AiCallLog
from app.auth.models import ArkUser
from app.auth.service import get_user_permissions, get_user_roles
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.customer.access_service import CustomerAccessDenied, require_customer_access
from app.customer.logical_customer_service import logical_owner_expression
from app.insight.models import CustomerAction
from app.sales_automation.models import SearchJob


logger = logging.getLogger("commission.agent_runtime.orchestration")
_DEFAULT_BEIJING_NOW = beijing_now
_DEFAULT_BEIJING_TODAY = beijing_today


def _beijing_now():
    return beijing_now() if beijing_now is not _DEFAULT_BEIJING_NOW else core_time.beijing_now()


def _beijing_today() -> date:
    return beijing_today() if beijing_today is not _DEFAULT_BEIJING_TODAY else core_time.beijing_today()


def _identity(user: ArkUser) -> tuple[list[str], list[str]]:
    return get_user_permissions(user), get_user_roles(user)


def _has_permissions(permissions: list[str], *required: str) -> bool:
    values = set(permissions)
    return all(item in values for item in required)


def _cleanup_empty_session(db: Session, session: AgentSession | None) -> None:
    if session is not None and db.query(AgentRun).filter(AgentRun.session_id == session.id).count() == 0:
        db.delete(session)
        db.commit()


def is_budget_only_failed_run(db: Session, run: AgentRun) -> bool:
    """Return True iff the Run failed before any upstream model call or tool evidence."""
    if run.status != RunStatus.FAILED.value:
        return False
    snap = run.context_snapshot if isinstance(run.context_snapshot, dict) else {}
    err_code = str(run.error_code or "").upper()
    err_msg = str(run.error_message or "")
    budget_marked = (
        snap.get("last_gateway_rejection") == "TOKEN_BUDGET_EXHAUSTED"
        or "BUDGET" in err_code
        or "预算已用尽" in err_msg
        or "token budget" in err_msg.lower()
    )
    if not budget_marked:
        return False
    if int(run.prompt_tokens or 0) != 0 or int(run.completion_tokens or 0) != 0:
        return False
    has_upstream_call = db.query(AiCallLog.id).filter(
        AiCallLog.caller_module == "agent_runtime",
        AiCallLog.task_id.like(f"agent-run-{run.id}-%"),
    ).first() is not None
    if has_upstream_call:
        return False
    has_tool_evidence = db.query(AgentEvent.id).filter(
        AgentEvent.run_id == run.id,
        AgentEvent.event_type == "tool.succeeded",
    ).first() is not None
    if has_tool_evidence:
        return False
    has_artifact = db.query(AgentArtifact.id).filter(
        AgentArtifact.run_id == run.id,
    ).first() is not None
    return not has_artifact


def _repurchase_budget_run_slots(db: Session, profile: AgentProfile) -> int | None:
    """Compute how many full repurchase runs fit in remaining Beijing-day profile budget."""
    run_cap = int((profile.limits_json or {}).get("max_total_tokens") or 0)
    if run_cap <= 0:
        return None
    now = _beijing_now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    daily_remaining = remaining_daily_profile_budget(db, profile, now=now)
    active_statuses = tuple(item.value for item in ACTIVE_RUN_STATUSES)
    active_runs = (
        db.query(AgentRun)
        .join(AgentProfile, AgentProfile.id == AgentRun.profile_id)
        .filter(
            AgentProfile.profile_key == profile.profile_key,
            AgentRun.status.in_(active_statuses),
        )
        .all()
    )
    in_flight_unlogged = 0
    for active_run in active_runs:
        logged_today = int(
            db.query(func.coalesce(func.sum(AiCallLog.tokens_used), 0))
            .filter(
                AiCallLog.caller_module == "agent_runtime",
                AiCallLog.created_at >= today,
                AiCallLog.tokens_used.isnot(None),
                AiCallLog.task_id.like(f"agent-run-{active_run.id}-%"),
            )
            .scalar()
            or 0
        )
        already_accounted = max(
            int(active_run.prompt_tokens or 0) + int(active_run.completion_tokens or 0),
            logged_today,
        )
        in_flight_unlogged += max(0, run_cap - already_accounted)
    effective_remaining = daily_remaining - in_flight_unlogged
    return max(0, effective_remaining // run_cap)


def enqueue_repurchase_runs(db: Session, *, action_date: date | None = None, limit: int | None = None) -> int:
    settings = get_settings()
    if not settings.AGENT_RUNTIME_REPURCHASE_ENABLED or not settings.AGENT_RUNTIME_DSH_ENABLED:
        return 0
    try:
        profile = service.get_active_profile(db, "repurchase_risk_analyst")
    except (ConflictError, NotFoundError) as exc:
        logger.warning("Skipping repurchase enqueue: active profile unavailable (%s)", type(exc).__name__)
        print(f"[agent_runtime.orchestration] profile unavailable: {type(exc).__name__}", flush=True)
        return 0
    budget_slots = _repurchase_budget_run_slots(db, profile)
    if budget_slots is not None and budget_slots <= 0:
        return 0
    batch_size = min(limit or settings.AGENT_RUNTIME_REPURCHASE_BATCH_SIZE, 100)
    target_runs = batch_size if budget_slots is None else min(batch_size, budget_slots)
    if target_runs <= 0:
        return 0

    date_filter = (
        CustomerAction.action_date == action_date
        if action_date is not None
        else CustomerAction.action_date <= _beijing_today()
    )
    failed_action_runs = db.query(AgentRun.id).filter(
        AgentRun.business_ref_type == "customer_action",
        AgentRun.status == RunStatus.FAILED.value,
    )
    non_failed_run_exists = exists().where(
        and_(
            AgentRun.business_ref_type == "customer_action",
            AgentRun.business_ref_id == cast(CustomerAction.id, String),
            AgentRun.status != RunStatus.FAILED.value,
        )
    )
    owner_id = logical_owner_expression(CustomerAction, "action")
    actions = db.query(
        CustomerAction, owner_id.label("logical_customer_id"),
    ).filter(
        date_filter,
        CustomerAction.thread_group == "reorder",
        CustomerAction.status == "pending",
        or_(
            CustomerAction.agent_run_id.is_(None),
            CustomerAction.agent_run_id.in_(failed_action_runs),
        ),
        ~non_failed_run_exists,
    ).order_by(
        CustomerAction.action_date.desc(),
        CustomerAction.due_at.is_(None).asc(),
        CustomerAction.due_at.asc(),
        CustomerAction.id.asc(),
    ).limit(max(target_runs * 5, 100)).all()

    created = 0
    for action, logical_customer_id in actions:
        if created >= target_runs:
            break
        logical_customer_id = int(logical_customer_id)
        prior_runs = db.query(AgentRun).filter(
            AgentRun.business_ref_type == "customer_action",
            AgentRun.business_ref_id == str(action.id),
        ).order_by(AgentRun.id.asc()).all()
        if any(r.status != RunStatus.FAILED.value for r in prior_runs):
            continue
        if prior_runs and not all(is_budget_only_failed_run(db, r) for r in prior_runs):
            continue
        if action.agent_run_id is not None:
            action.agent_run_id = None
            db.flush()
        user = db.query(ArkUser).filter(
            ArkUser.id == action.owner_user_id,
            ArkUser.is_active.is_(True),
            ArkUser.deleted_at.is_(None),
        ).one_or_none()
        if user is None:
            continue
        permissions, roles = _identity(user)
        if "super_admin" not in roles and not _has_permissions(
            permissions, "agent_runtime:invoke", "customer:read",
        ):
            continue
        try:
            require_customer_access(
                db,
                customer_id=logical_customer_id,
                user={
                    "sub": str(user.id),
                    "permissions": permissions,
                    "roles": roles,
                },
                action_permissions={"customer:read", "customer:admin", "customer:read_all"},
                manage_permissions={"customer:admin", "customer:read_all"},
            )
        except CustomerAccessDenied:
            continue
        idem_base = f"repurchase-action-{action.id}-{action.action_fingerprint[:32]}"
        idempotency_key = idem_base if not prior_runs else f"{idem_base}-r{len(prior_runs)}"
        session = None
        try:
            session = service.create_session(db, {
                "profile_key": "repurchase_risk_analyst",
                "title": f"复购行动分析 #{action.id}",
                "context_type": "customer",
                "context_id": str(logical_customer_id),
            }, user_id=action.owner_user_id, system_initiated=True)
            service.create_run(db, session.id, {
                "idempotency_key": idempotency_key,
                "input": {
                    "customer_id": logical_customer_id,
                    "action_id": action.id,
                    "rule_reason": action.reason,
                },
                "trigger_type": "schedule",
                "business_ref_type": "customer_action",
                "business_ref_id": str(action.id),
            }, user_id=action.owner_user_id, permissions=permissions, roles=roles,
                system_initiated=True)
            created += 1
        except ConflictError:
            db.rollback()
            _cleanup_empty_session(db, session)
    return created


def enqueue_repurchase_job() -> int:
    with SessionLocal() as db:
        return enqueue_repurchase_runs(db)


def maybe_enqueue_sales_shadow(db: Session, job: SearchJob, current_user: dict) -> AgentRun | None:
    settings = get_settings()
    if not (
        settings.AGENT_RUNTIME_SALES_SHADOW_ENABLED
        and settings.AGENT_RUNTIME_WEB_SEARCH_ENABLED
        and settings.AGENT_RUNTIME_DSH_ENABLED
        and settings.AGENT_RUNTIME_SHADOW_SAMPLE_RATE > 0
    ):
        return None
    threshold = int(hashlib.sha256(f"search-job:{job.id}".encode()).hexdigest()[:8], 16) / (2 ** 32)
    if threshold >= settings.AGENT_RUNTIME_SHADOW_SAMPLE_RATE:
        return None
    permissions = list(current_user.get("permissions") or [])
    roles = list(current_user.get("roles") or [])
    if "super_admin" not in roles and not _has_permissions(
        permissions, "agent_runtime:invoke", "sales_automation:read",
    ):
        return None
    user_id = int(current_user["sub"])
    session = None
    try:
        session = service.create_session(db, {
            "profile_key": "sales_discovery_shadow",
            "title": f"DSH 影子评测：{job.name}",
            "context_type": "search_job",
            "context_id": str(job.id),
        }, user_id=user_id, system_initiated=True)
        return service.create_run(db, session.id, {
            "idempotency_key": f"sales-shadow-search-job-{job.id}",
            "input": {"search_job_id": job.id},
            "trigger_type": "shadow",
            "business_ref_type": "search_job",
            "business_ref_id": str(job.id),
        }, user_id=user_id, permissions=permissions, roles=roles, system_initiated=True)
    except ConflictError:
        db.rollback()
        _cleanup_empty_session(db, session)
        return None
    except Exception as exc:  # noqa: BLE001
        # Shadow evaluation is optional and must never change the success
        # semantics of the already-committed core SearchJob operation.
        db.rollback()
        try:
            _cleanup_empty_session(db, session)
        except Exception:  # noqa: BLE001
            db.rollback()
        logger.warning("DSH sales shadow enqueue skipped: %s", type(exc).__name__)
        return None
