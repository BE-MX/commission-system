"""Artifact validation, idempotency and human decisions."""

from datetime import datetime
from app.core.time import beijing_now
import re
from typing import Any

from jsonschema import Draft202012Validator
from sqlalchemy.orm import Session

from app.agent_runtime.errors import ConflictError, NotFoundError
from app.agent_runtime.event_service import append_event, content_hash
from app.agent_runtime.models import AgentArtifact, AgentEvent, AgentProfile, AgentRun
from app.agent_runtime.evidence_validation import validate_ark_claim_evidence
from app.customer.models import CustomerAccount, CustomerAgentRunScope, CustomerProfileVersion


_ARABIC_QUANTITY_RE = re.compile(r"[0-9０-９]|[%％$￥¥€]")
_KNOWLEDGE_TOOLS = frozenset({"list_knowledge_catalog", "search_knowledge", "get_knowledge_section"})


def profile_allows_knowledge_evidence(profile: AgentProfile | None) -> bool:
    if profile is None:
        return False
    return bool(_KNOWLEDGE_TOOLS & set(profile.tool_allowlist or []))


def _raw_tool_name(value: str) -> str:
    if value.startswith("mcp__") and "__" in value[5:]:
        return value.split("__", 2)[-1]
    return value


def successful_tool_evidence(
    db: Session, run_id: int,
) -> tuple[dict[str, str], list[dict]]:
    rows = db.query(AgentEvent).filter(
        AgentEvent.run_id == run_id,
        AgentEvent.event_type.in_(["tool.requested", "tool.succeeded"]),
    ).order_by(AgentEvent.sequence_no).all()
    requested: dict[str, str] = {}
    succeeded: dict[str, dict] = {}
    for row in rows:
        payload = row.payload_json or {}
        call_id = str(payload.get("call_id") or "")
        if not call_id:
            continue
        if row.event_type == "tool.requested":
            requested[call_id] = _raw_tool_name(str(payload.get("tool_name") or ""))
        else:
            succeeded[call_id] = payload
    calls = {call_id: requested[call_id] for call_id in succeeded if call_id in requested}
    evidence: list[dict] = []
    for call_id, tool_name in calls.items():
        output = succeeded[call_id].get("output")
        refs = output.get("evidence_refs") if isinstance(output, dict) else None
        for ref in refs if isinstance(refs, list) else []:
            if isinstance(ref, dict):
                evidence.append({**ref, "tool_call_id": call_id, "source": tool_name})
    return calls, evidence


def delegated_run_identity(db: Session, run: AgentRun) -> dict | None:
    """Intersect live ArkUser privileges with frozen AgentRun snapshot privileges."""
    from app.auth.models import ArkUser
    from app.auth.service import get_user_permissions, get_user_roles

    owner = db.query(ArkUser).filter(
        ArkUser.id == run.owner_user_id,
        ArkUser.is_active.is_(True),
        ArkUser.deleted_at.is_(None),
    ).one_or_none()
    if owner is None:
        return None
    snapshot = run.context_snapshot or {}
    snap_perms = set(snapshot.get("permissions") or [])
    snap_roles = set(snapshot.get("roles") or [])
    return {
        "sub": str(owner.id),
        "username": owner.username,
        "permissions": sorted(set(get_user_permissions(owner)) & snap_perms),
        "roles": sorted(set(get_user_roles(owner)) & snap_roles),
    }


def customer_evidence_scope(
    db: Session, run: AgentRun,
) -> tuple[int | None, int | None]:
    customer_id = db.query(CustomerAgentRunScope.customer_id).filter(
        CustomerAgentRunScope.run_id == run.id,
    ).scalar()
    if customer_id is None:
        return None, None
    profile_id = db.query(CustomerAccount.current_profile_version_id).filter(
        CustomerAccount.id == customer_id,
    ).scalar()
    version = db.query(CustomerProfileVersion.version_no).filter(
        CustomerProfileVersion.id == profile_id,
        CustomerProfileVersion.customer_id == customer_id,
    ).scalar() if profile_id is not None else None
    return int(customer_id), version


def validate_output(
    content: dict[str, Any], evidence: list[dict], profile: AgentProfile,
    *, successful_tool_calls: dict[str, str] | None = None,
    returned_evidence: list[dict] | None = None,
    customer_id: int | None = None,
    profile_version: int | None = None,
) -> list[str]:
    errors: list[str] = []
    schema = profile.output_schema or {}
    for error in Draft202012Validator(schema).iter_errors(content):
        path = ".".join(str(item) for item in error.absolute_path) or "成果"
        errors.append(f"{path}: {error.message}")
    policy = profile.policy_json or {}
    if policy.get("evidence_required") and not evidence:
        errors.append("该 Profile 要求至少一条证据")
    embedded = content.get("evidence")
    if not isinstance(embedded, list):
        embedded = content.get("candidates") if isinstance(content.get("candidates"), list) else []
    evidence_sets = [("证据", evidence)]
    if embedded != evidence:
        evidence_sets.append(("成果内证据", embedded))
    allow_knowledge = profile_allows_knowledge_evidence(profile)
    for label, items in evidence_sets:
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"{label}第 {index + 1} 条必须是对象")
                continue
            call_id = str(item.get("tool_call_id") or "")
            if not call_id:
                errors.append(f"{label}第 {index + 1} 条缺少 tool_call_id")
                continue
            if successful_tool_calls is not None and call_id not in successful_tool_calls:
                errors.append(f"{label}第 {index + 1} 条未关联本任务成功的工具调用")
                continue
            source = str(item.get("source") or "")
            expected_source = (successful_tool_calls or {}).get(call_id)
            if source and expected_source and _raw_tool_name(source) != expected_source:
                errors.append(f"{label}第 {index + 1} 条来源与工具调用不匹配")
            if not allow_knowledge and str(item.get("evidence_ref") or "").startswith("knowledge:"):
                errors.append(f"{label}第 {index + 1} 条不支持 knowledge:* 证据")
    if policy.get("claim_evidence_required"):
        if returned_evidence is not None and customer_id is not None:
            from app.agent_runtime.evaluation_service import validate_claim_evidence
            for label, items in evidence_sets:
                errors.extend(
                    f"{label}: {message}" for message in validate_claim_evidence(
                        items, returned_evidence=returned_evidence,
                        customer_id=customer_id, profile_version=profile_version,
                        allow_knowledge=allow_knowledge,
                    )
                )
        evidence_ids = {
            str(item.get("tool_call_id"))
            for item in evidence
            if isinstance(item, dict) and item.get("tool_call_id")
        }
        fact_evidence_ids = {
            str(item.get("tool_call_id"))
            for item in evidence
            if isinstance(item, dict)
            and item.get("tool_call_id")
            and not str(item.get("evidence_ref") or "").startswith("knowledge:")
        }
        if _ARABIC_QUANTITY_RE.search(str(content.get("summary") or "")):
            errors.append("summary 只能做不含数字的定性概括；定量结论必须放入带证据的结构化条目")
        for field in ("key_findings", "risks", "recommended_actions"):
            for index, item in enumerate(content.get(field) or []):
                if not isinstance(item, dict):
                    continue
                call_ids = item.get("evidence_call_ids") or []
                for call_id in call_ids:
                    if call_id not in evidence_ids:
                        errors.append(f"{field}第 {index + 1} 条引用了未列入 evidence 的工具调用")
                    elif successful_tool_calls is not None and call_id not in successful_tool_calls:
                        errors.append(f"{field}第 {index + 1} 条未关联本任务成功的工具调用")
                if call_ids and not any(str(call_id) in fact_evidence_ids for call_id in call_ids):
                    errors.append(f"{field}第 {index + 1} 条至少需要一条客户事实(fact:*)证据，知识证据不能单独支撑客户判断")
    return errors


def create_artifact(
    db: Session,
    run: AgentRun,
    profile: AgentProfile,
    *,
    artifact_type: str,
    schema_version: int,
    title: str | None,
    content: dict,
    evidence: list[dict],
) -> AgentArtifact:
    from app.customer.delegation_guard_service import guard_runtime_run
    delegation = guard_runtime_run(db, run, lock=True)
    if delegation is not None and run.status not in {"running", "waiting_input"}:
        raise ConflictError("委派运行不处于可交付状态")
    successful_calls, returned_evidence = successful_tool_evidence(db, run.id)
    customer_id, profile_version = customer_evidence_scope(db, run)
    errors = validate_output(
        content, evidence, profile,
        successful_tool_calls=successful_calls,
        returned_evidence=returned_evidence,
        customer_id=customer_id,
        profile_version=profile_version,
    )
    if (profile.policy_json or {}).get("claim_evidence_required"):
        policy = profile.policy_json or {}
        if content.get("evidence") != evidence:
            errors.append("content evidence must exactly match artifact evidence")
        allow_knowledge = profile_allows_knowledge_evidence(profile)
        errors.extend(validate_ark_claim_evidence(
            db, citations=evidence, customer_id=customer_id,
            profile_version=profile_version,
            max_classification=policy.get("max_data_classification", "internal_business"),
            max_visibility=policy.get("max_visibility_scope", "customer_team"),
            delegated_identity=delegated_run_identity(db, run) if allow_knowledge else None,
            allow_knowledge=allow_knowledge,
        ))
    if errors:
        raise ConflictError("成果校验失败: " + "; ".join(errors))
    digest = content_hash({"content": content, "evidence": evidence})
    existing = db.query(AgentArtifact).filter(
        AgentArtifact.run_id == run.id,
        AgentArtifact.artifact_type == artifact_type,
        AgentArtifact.content_sha256 == digest,
    ).one_or_none()
    if existing is not None:
        return existing
    artifact = AgentArtifact(
        run_id=run.id,
        artifact_type=artifact_type,
        schema_version=schema_version,
        title=title,
        content_json=content,
        evidence_json=evidence,
        content_sha256=digest,
        validation_status="valid",
        validation_errors=[],
        decision_status="draft",
        business_ref_type=run.business_ref_type,
        business_ref_id=run.business_ref_id,
    )
    db.add(artifact)
    db.flush()
    # Recheck after the persistence statement: SQLite ignores row locks, so a
    # pause can commit after the initial check but before this write begins.
    # The write now serializes other writers; a stale output aborts this whole
    # transaction before it can be adopted or projected.
    guard_runtime_run(db, run, lock=True)
    append_event(
        db, run,
        event_id=f"artifact-{artifact.id}-created",
        event_type="artifact.created",
        actor_type="control_plane",
        payload={"artifact_id": artifact.id, "artifact_type": artifact_type, "content_sha256": digest},
    )
    append_event(
        db, run,
        event_id=f"artifact-{artifact.id}-validated",
        event_type="artifact.validated",
        actor_type="control_plane",
        payload={"artifact_id": artifact.id, "validation_status": "valid"},
    )
    return artifact


def decide_artifact(
    db: Session,
    artifact_id: int,
    *,
    user_id: int,
    decision: str,
    note: str | None,
    can_read_all: bool,
) -> AgentArtifact:
    artifact_ref = db.query(AgentArtifact).filter(AgentArtifact.id == artifact_id).one_or_none()
    if artifact_ref is None:
        raise NotFoundError("Agent 成果不存在")
    candidate_run = db.get(AgentRun, artifact_ref.run_id)
    if candidate_run.owner_user_id != user_id and not can_read_all:
        raise NotFoundError("Agent 成果不存在")
    if (candidate_run.input_json or {}).get("delegation_id") is not None:
        from app.customer.delegation_guard_service import live_delegation_user
        from app.customer.work_item_service import item_access
        from app.customer import pcw_errors
        try:
            item_access(db, live_delegation_user(db, user_id),
                int(candidate_run.input_json.get("work_item_id") or 0), write=True, lock=True)
        except pcw_errors.PcwError as exc:
            raise NotFoundError("Agent 成果不存在") from exc
    # Customer/item/delegation locks precede the Run lock, matching lifecycle
    # transitions and Worker completion. A finished Run is eligible for human
    # adoption only while its delegation still awaits that exact generation.
    if decision == "accepted":
        from app.customer.delegation_guard_service import guard_runtime_run
        guard_runtime_run(db, candidate_run, lock=True, adoption=True, actor_user_id=user_id)
    # Serialize every decision/event append for the Run before locking the
    # individual Artifact. Multiple artifacts can otherwise allocate the same
    # next event sequence concurrently.
    run = db.query(AgentRun).filter(AgentRun.id == artifact_ref.run_id).populate_existing().with_for_update().one()
    artifact = db.query(AgentArtifact).filter(AgentArtifact.id == artifact_id).populate_existing().with_for_update().one()
    if run.owner_user_id != user_id and not can_read_all:
        raise NotFoundError("Agent 成果不存在")
    if artifact.validation_status != "valid":
        raise ConflictError("只有校验通过的成果才能接受或拒绝")
    if artifact.decision_status != "draft" and artifact.decision_status != decision:
        raise ConflictError("Agent 成果已经做出不同决策")
    if decision == "accepted":
        profile = db.get(AgentProfile, run.profile_id)
        if (profile.policy_json or {}).get("claim_evidence_required"):
            customer_id, profile_version = customer_evidence_scope(db, run)
            policy = profile.policy_json or {}
            allow_knowledge = profile_allows_knowledge_evidence(profile)
            errors = validate_ark_claim_evidence(db, citations=artifact.evidence_json or [],
                customer_id=customer_id, profile_version=profile_version,
                max_classification=policy.get("max_data_classification", "internal_business"),
                max_visibility=policy.get("max_visibility_scope", "customer_team"),
                delegated_identity=delegated_run_identity(db, run) if allow_knowledge else None,
                allow_knowledge=allow_knowledge)
            if errors:
                raise ConflictError("成果证据已变化: " + "; ".join(errors))
    artifact.decision_status = decision
    artifact.decided_by = user_id
    artifact.decided_at = beijing_now()
    artifact.feedback_note = note
    db.flush()
    if decision == "accepted":
        guard_runtime_run(db, run, lock=True, adoption=True, actor_user_id=user_id)
        from app.agent_runtime.projection_service import project_accepted_artifact
        project_accepted_artifact(
            db,
            artifact,
            run,
            actor_user_id=user_id,
        )
    append_event(
        db, run,
        event_id=f"artifact-{artifact.id}-{decision}",
        event_type="user.feedback",
        actor_type="user",
        payload={"artifact_id": artifact.id, "decision": decision, "note": note},
    )
    db.commit()
    db.refresh(artifact)
    return artifact
