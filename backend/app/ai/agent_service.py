"""OpenAI-compatible streaming gateway for governed Agent runs.

The runtime owns orchestration. Ark still owns model selection, credentials,
budgets and audit metadata.  Business modules import this through
``app.ai.service`` so model access keeps a single governed facade.
"""

from __future__ import annotations

from app.ai.http_client import apply_token_parameter, transport_http_timeout

from datetime import datetime, timedelta
from app.core.time import beijing_now, utc_now_naive
import hashlib
import json
import logging
import math
import time
from typing import Iterator

from app.ai.provider_config import request_timeout, transport_options

import httpx
from sqlalchemy import String, and_, case, func
from sqlalchemy.orm import Session

from app.agent_runtime.contracts import RunStatus
from app.agent_runtime.errors import ConflictError, ForbiddenError
from app.agent_runtime.models import AgentProfile, AgentRun
from app.agent_runtime.models import AgentEvent
from app.ai.http_client import build_chat_url, build_headers
from app.ai.keyring import decrypt_key
from app.ai.preset_config import text_request_parameters
from app.ai.models import AiCallLog, AiPreset
from app.ai.provider_service import get_provider
from app.ai.billing_service import settle_call_log_cost
from app.auth.models import ArkUser
from app.auth.service import get_user_permissions, get_user_roles
from app.core.config import get_settings


logger = logging.getLogger("commission.ai.agent_gateway")

_SERVER_PARAMETER_KEYS = {
    "temperature",
    "top_p",
    "max_tokens",
    "max_completion_tokens",
    "frequency_penalty",
    "presence_penalty",
    "seed",
    "stop",
    "reasoning_effort",
}
_RUNNABLE_STATUSES = {RunStatus.RUNNING.value, RunStatus.WAITING_INPUT.value}
_FINAL_STEP_INSTRUCTION = (
    "已达本次运行的预算或步数收尾边界，本轮不再提供工具调用。"
    "请仅依据目前已获取的工具证据直接收敛并输出符合 required_output_schema 的最终 JSON 对象；"
    "每条客户判断与建议必须至少包含一条已获取的 fact:* 客户事实证据，不得编造未获取的信息。"
)
_WEB_EVIDENCE_FINAL_STEP_INSTRUCTION = (
    "已达本次运行的预算或步数收尾边界，本轮不再提供工具调用。"
    "请仅依据目前已获取的公开网页工具结果直接收敛并输出符合 required_output_schema 的最终 JSON 对象；"
    "每条候选信息必须附带已获取的 source_url、captured_at、source 与 tool_call_id 证据，不得编造未访问的页面或事实。"
)
_GENERIC_EVIDENCE_FINAL_STEP_INSTRUCTION = (
    "已达本次运行的预算或步数收尾边界，本轮不再提供工具调用。"
    "请仅依据目前已获取的工具证据直接收敛并输出符合 required_output_schema 的最终 JSON 对象；"
    "不得编造未获取的信息。"
)
_SCHEMA_ONLY_FINAL_STEP_INSTRUCTION = (
    "已达本次运行的预算或步数收尾边界，本轮不再提供工具调用。"
    "请直接收敛并输出符合 required_output_schema 的最终 JSON 对象；不得编造未确认的信息。"
)
_AGENT_RUN_TOOL_OUTPUT_CAP_BYTES = 12_000
_TOOL_OUTPUT_ESCAPE_FACTOR = 1.1
_TOOL_ROUND_FRAMING_BYTES = 400
_TOOL_ROUND_LOOKAHEAD_BYTES = int(_AGENT_RUN_TOOL_OUTPUT_CAP_BYTES * _TOOL_OUTPUT_ESCAPE_FACTOR) + _TOOL_ROUND_FRAMING_BYTES
_MIN_FINAL_OUTPUT_TOKENS = 800
_CUSTOMER_FACT_TOOLS = {"get_customer_facts", "get_customer_evidence"}
_RELEASEABLE_TRANSPORT_ERRORS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _message_snapshot(messages: list[dict], tools: list[dict]) -> str:
    rows = []
    for message in messages:
        content = message.get("content")
        serialized = json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)
        rows.append({
            "role": str(message.get("role") or "unknown")[:32],
            "content_length": len(serialized),
            "content_sha256": _sha(serialized),
            "has_tool_calls": bool(message.get("tool_calls")),
        })
    return json.dumps({
        "message_count": len(rows),
        "messages": rows,
        "tools": sorted(_tool_name(item) for item in tools),
    }, ensure_ascii=False, sort_keys=True)


def _tool_name(tool: dict) -> str:
    function = tool.get("function") if isinstance(tool, dict) else None
    return str((function or {}).get("name") or "")


def _raw_tool_name(name: str) -> str:
    # DSH MCP client exposes mcp__<server>__<raw-name>.  Ark currently uses the
    # stable server name "ark" but accepts any server prefix and scopes the raw
    # tool name, avoiding accidental coupling to a runtime display name.
    if name.startswith("mcp__") and "__" in name[5:]:
        return name.split("__", 2)[-1]
    return name


def _load_run_and_profile(db: Session, claims: dict) -> tuple[AgentRun, AgentProfile]:
    try:
        run_id = int(claims["run_id"])
        profile_id = int(claims["profile_id"])
        owner_id = int(claims["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ForbiddenError("Agent Run 委托令牌缺少必要范围") from exc

    from app.customer.delegation_guard_service import guard_runtime_run
    candidate = db.get(AgentRun, run_id)
    if candidate is not None:
        guard_runtime_run(db, candidate, lock=True)
    run = db.query(AgentRun).filter(AgentRun.id == run_id).with_for_update().one_or_none()
    profile = db.query(AgentProfile).filter(AgentProfile.id == profile_id).one_or_none()
    user = db.query(ArkUser).filter(ArkUser.id == owner_id).one_or_none()
    if run is None or profile is None or user is None or not user.is_active or user.deleted_at is not None:
        raise ForbiddenError("Agent Run 委托范围不存在")
    if run.profile_id != profile.id or run.owner_user_id != owner_id:
        raise ForbiddenError("Agent Run 委托范围与任务不匹配")
    if claims.get("session_id") != run.session_id or claims.get("profile_key") != profile.profile_key:
        raise ForbiddenError("Agent Run 委托范围已经失效")
    if claims.get("runtime") != run.source_runtime:
        raise ForbiddenError("Agent Runtime 与委托范围不匹配")
    if claims.get("attempt_no") != run.attempt_no or claims.get("lease_nonce") != run.lease_token_hash:
        raise ForbiddenError("Agent Run 委托令牌不属于当前租约")
    if profile.status != "active":
        raise ForbiddenError("Agent Profile 已停用")
    delegated_permissions = set(claims.get("permissions") or [])
    delegated_roles = set(claims.get("roles") or [])
    frozen_permissions = set((run.context_snapshot or {}).get("permissions") or [])
    frozen_roles = set((run.context_snapshot or {}).get("roles") or [])
    current_permissions = set(get_user_permissions(user))
    current_roles = set(get_user_roles(user))
    if (
        "agent_runtime:invoke" not in delegated_permissions
        or delegated_permissions != frozen_permissions
        or delegated_roles != frozen_roles
    ):
        raise ForbiddenError("Agent Run 委托权限与任务快照不匹配")
    if "super_admin" not in current_roles and "agent_runtime:invoke" not in current_permissions:
        raise ForbiddenError("当前账号的 Agent 调用权限已被撤销")
    if run.status not in _RUNNABLE_STATUSES:
        raise ConflictError("Agent Run 尚未开始或已经结束")
    if run.cancel_requested:
        raise ConflictError("Agent Run 已请求取消")
    if run.lease_expires_at is None or run.lease_expires_at <= utc_now_naive():
        raise ConflictError("Agent Run 租约已过期")
    return run, profile


def _filter_tools(profile: AgentProfile, claims: dict, tools: list[dict], tool_choice) -> list[dict]:
    allowed = set(profile.tool_allowlist or [])
    token_allowed = set(claims.get("tools") or [])
    if token_allowed != allowed:
        raise ForbiddenError("Agent Run 工具范围与 Profile 版本不匹配")
    requested = [_raw_tool_name(_tool_name(item)) for item in tools]
    if any(not name for name in requested):
        raise ValueError("tools 中存在缺少 function.name 的定义")
    # Ark MCP serves personal-token and multiple Profile tools on one endpoint.
    # DSH discovers the superset; the model gateway projects only this Run's
    # immutable allowlist before any definition reaches the provider.
    effective = [item for item, raw_name in zip(tools, requested) if raw_name in allowed]
    if isinstance(tool_choice, dict):
        chosen = _raw_tool_name(str(((tool_choice.get("function") or {}).get("name")) or ""))
        if chosen not in allowed:
            raise ForbiddenError(f"Agent Run 无权强制调用工具: {chosen or 'unknown'}")
    return effective


def _load_openai_preset(db: Session, profile: AgentProfile):
    preset = db.query(AiPreset).filter(
        AiPreset.preset_name == profile.model_preset,
        AiPreset.deleted_at.is_(None),
        AiPreset.is_enabled.is_(True),
    ).one_or_none()
    if preset is None:
        raise ConflictError(f"Agent 模型预设 {profile.model_preset} 不存在或未启用")
    provider = get_provider(db, preset.provider_id)
    if provider.provider_type != "direct" or provider.api_type != "openai":
        raise ConflictError("DSH 当前只支持方舟 direct/openai 模型预设")
    if not provider.is_enabled or provider.deleted_at is not None:
        raise ConflictError("Agent 模型提供商当前不可用")
    return preset, provider


def _verify_evaluation_contract(db: Session, run: AgentRun) -> None:
    expected = str((run.input_json or {}).get("evaluation_contract_hash") or "")
    if not expected:
        return
    # Imported lazily to keep the generic model gateway independent for all
    # ordinary Runs while making formal evaluation cohorts fail closed.
    from app.agent_runtime.evaluation_contract import copilot_contract

    current = copilot_contract(db)
    if not current["ready"] or current["hash"] != expected:
        raise ConflictError("标准评测契约已变更，该 Run 不得继续执行或混入当前 cohort")


def _estimate_prompt_bytes(messages: list[dict], tools: list[dict]) -> int:
    estimate_payload = json.dumps(
        {"messages": messages, "tools": tools}, ensure_ascii=False, sort_keys=True, default=str,
    ).encode("utf-8")
    # UTF-8 bytes are a conservative tokenizer-independent upper bound for
    # prompt tokens. Reserve before the request so concurrent calls cannot overshoot.
    return max(1, len(estimate_payload))


def _parse_max_daily_share(profile: AgentProfile) -> float | None:
    limits = profile.limits_json or {}
    raw = limits.get("max_daily_share")
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ConflictError("Agent Profile max_daily_share 必须在 (0, 1] 范围内")
    try:
        share = float(raw)
    except (TypeError, ValueError) as exc:
        raise ConflictError("Agent Profile max_daily_share 必须在 (0, 1] 范围内") from exc
    if not math.isfinite(share) or share <= 0 or share > 1:
        raise ConflictError("Agent Profile max_daily_share 必须在 (0, 1] 范围内")
    return share


def _daily_usage_group_expressions(dialect_name: str):
    tail = func.substr(AiCallLog.task_id, 11)
    dash_pos = func.instr(tail, "-")
    token = case((dash_pos > 0, func.substr(tail, 1, dash_pos - 1)), else_=tail)
    json_run_raw = func.json_extract(AiCallLog.usage_detail, "$.run_id")
    json_pkey_raw = func.json_extract(AiCallLog.usage_detail, "$.profile_key")

    if dialect_name == "mysql":
        json_run_id_expr = case(
            (
                and_(func.json_type(json_run_raw) == "INTEGER", json_run_raw > 0),
                func.json_unquote(json_run_raw),
            ),
            else_=None,
        )
        task_run_id_expr = case(
            (
                and_(
                    AiCallLog.task_id.like("agent-run-%"),
                    token != "",
                    token.op("REGEXP")("^[0-9]+$"),
                ),
                token,
            ),
            else_=None,
        )
        detail_profile_key_expr = case(
            (
                and_(
                    func.json_type(json_pkey_raw) == "STRING",
                    func.json_unquote(json_pkey_raw) != "",
                ),
                func.json_unquote(json_pkey_raw),
            ),
            else_=None,
        )
    else:
        json_run_id_expr = case(
            (
                and_(
                    func.json_type(AiCallLog.usage_detail, "$.run_id") == "integer",
                    json_run_raw > 0,
                ),
                func.cast(json_run_raw, String),
            ),
            else_=None,
        )
        task_run_id_expr = case(
            (
                and_(
                    AiCallLog.task_id.like("agent-run-%"),
                    func.substr(AiCallLog.task_id, 1, 10) == "agent-run-",
                    token != "",
                    ~token.op("GLOB")("*[^0-9]*"),
                ),
                token,
            ),
            else_=None,
        )
        detail_profile_key_expr = case(
            (
                and_(
                    func.json_type(AiCallLog.usage_detail, "$.profile_key") == "text",
                    json_pkey_raw != "",
                ),
                func.cast(json_pkey_raw, String),
            ),
            else_=None,
        )
    return func.coalesce(json_run_id_expr, task_run_id_expr), detail_profile_key_expr


def _daily_used_tokens(
    db: Session,
    *,
    current_run: AgentRun | None,
    current_profile: AgentProfile,
    today: datetime,
    share: float | None,
) -> tuple[int, int]:
    base_filter = (
        AiCallLog.caller_module == "agent_runtime",
        AiCallLog.created_at >= today,
        # Error/timeout requests may still have reached the provider. Their
        # conservative reservation remains a charge unless the stale-pending
        # cleanup above can prove that no final accounting was recorded.
        AiCallLog.tokens_used.isnot(None),
    )
    if share is None:
        total = db.query(func.coalesce(func.sum(AiCallLog.tokens_used), 0)).filter(*base_filter).scalar()
        return int(total or 0), 0

    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"
    run_id_key_expr, detail_profile_key_expr = _daily_usage_group_expressions(dialect_name)
    grouped = (
        db.query(
            run_id_key_expr,
            detail_profile_key_expr,
            AiCallLog.preset_name,
            func.coalesce(func.sum(AiCallLog.tokens_used), 0),
        )
        .filter(*base_filter)
        .group_by(run_id_key_expr, detail_profile_key_expr, AiCallLog.preset_name)
        .all()
    )
    if not grouped:
        return 0, 0

    global_used = 0
    buckets: list[tuple[int | None, str | None, str | None, int]] = []
    for raw_run_id, detail_pkey, preset_name, total_tokens in grouped:
        tokens = int(total_tokens or 0)
        global_used += tokens
        run_id: int | None = None
        if raw_run_id is not None:
            try:
                run_id = int(raw_run_id)
            except (TypeError, ValueError) as exc:
                logger.warning("Ignoring non-integer grouped run_id: %s", type(exc).__name__)
                print(f"[agent_gateway] non-integer grouped run_id: {type(exc).__name__}", flush=True)
                run_id = None
        pkey = detail_pkey if isinstance(detail_pkey, str) and detail_pkey else None
        buckets.append((run_id, pkey, preset_name, tokens))

    run_profile_map: dict[int, str] = {}
    if current_run is not None and current_run.id is not None:
        run_profile_map[int(current_run.id)] = current_profile.profile_key
    lookup_run_ids = {
        run_id for run_id, _, _, _ in buckets if run_id is not None and run_id not in run_profile_map
    }
    if lookup_run_ids:
        for rid, pkey in (
            db.query(AgentRun.id, AgentProfile.profile_key)
            .join(AgentProfile, AgentProfile.id == AgentRun.profile_id)
            .filter(AgentRun.id.in_(lookup_run_ids))
            .all()
        ):
            run_profile_map[int(rid)] = pkey

    unresolved_presets = {
        preset_name
        for run_id, detail_pkey, preset_name, _ in buckets
        if (run_id is None or run_id not in run_profile_map) and not detail_pkey and preset_name
    }
    unique_preset_map: dict[str, str] = {}
    if unresolved_presets:
        by_preset: dict[str, set[str]] = {}
        for m_preset, pkey in (
            db.query(AgentProfile.model_preset, AgentProfile.profile_key)
            .filter(AgentProfile.model_preset.in_(unresolved_presets))
            .distinct()
            .all()
        ):
            by_preset.setdefault(m_preset, set()).add(pkey)
        for m_preset, pkeys in by_preset.items():
            if len(pkeys) == 1:
                unique_preset_map[m_preset] = next(iter(pkeys))

    profile_used = 0
    for run_id, detail_pkey, preset_name, tokens in buckets:
        if run_id is not None and run_id in run_profile_map:
            row_profile_key = run_profile_map[run_id]
        elif detail_pkey:
            row_profile_key = detail_pkey
        else:
            row_profile_key = unique_preset_map.get(preset_name or "")
        if row_profile_key == current_profile.profile_key:
            profile_used += tokens
    return global_used, profile_used


def _cleanup_stale_reservations(db: Session, now: datetime) -> None:
    """Finalize timed-out pending gateway reservations conservatively."""
    settings = get_settings()
    stale_before = now - timedelta(seconds=settings.AGENT_RUNTIME_RUN_TIMEOUT_SECONDS * 2)
    stale = db.query(AiCallLog).filter(
        AiCallLog.caller_module == "agent_runtime",
        AiCallLog.status == "pending",
        AiCallLog.created_at < stale_before,
    ).all()
    for item in stale:
        accounting_stage = (item.usage_detail or {}).get("accounting_stage")
        item.status = "timeout"
        item.finished_at = now
        item.cost_status = "failed"
        item.error_code = "STALE_RESERVATION_RELEASED"
        if accounting_stage == "reserved":
            # The lazy stream was never advanced, so the provider request was
            # never dispatched and this reservation can be released safely.
            item.tokens_used = None
        else:
            # Unknown/legacy or dispatched reservations remain charged: after
            # a process crash we cannot prove the provider did not bill them.
            item.error_code = "STALE_DISPATCH_CHARGED"
    if stale:
        db.flush()


def _remaining_daily_profile_budget(
    db: Session,
    profile: AgentProfile,
    *,
    current_run: AgentRun | None,
    now: datetime,
) -> int:
    settings = get_settings()
    share = _parse_max_daily_share(profile)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    global_used, profile_used = _daily_used_tokens(
        db, current_run=current_run, current_profile=profile, today=today, share=share,
    )
    global_budget = int(settings.AGENT_RUNTIME_DAILY_TOKEN_BUDGET)
    daily_available = global_budget - global_used
    if share is not None:
        profile_cap = math.floor(global_budget * share)
        daily_available = min(daily_available, profile_cap - profile_used)
    return daily_available


def remaining_daily_profile_budget(
    db: Session,
    profile: AgentProfile,
    *,
    now: datetime | None = None,
) -> int:
    """Return remaining daily tokens for a profile on the current Beijing day."""
    current_now = now or beijing_now()
    _cleanup_stale_reservations(db, current_now)
    return _remaining_daily_profile_budget(
        db, profile, current_run=None, now=current_now,
    )


def _available_token_budget(db: Session, run: AgentRun, profile: AgentProfile) -> int:
    now = beijing_now()
    _cleanup_stale_reservations(db, now)
    if db.query(AiCallLog).filter(
        AiCallLog.caller_module == "agent_runtime",
        AiCallLog.status == "pending",
        AiCallLog.task_id.like(f"agent-run-{run.id}-%"),
    ).count():
        raise ConflictError("Agent Run 已有进行中的模型请求")

    daily_available = _remaining_daily_profile_budget(
        db, profile, current_run=run, now=now,
    )
    run_limit = int((profile.limits_json or {}).get("max_total_tokens") or 0)
    run_available = (
        run_limit - int(run.prompt_tokens or 0) - int(run.completion_tokens or 0)
        if run_limit else daily_available
    )
    return min(daily_available, run_available)


def _raise_budget_exhausted(db: Session, run: AgentRun, *, has_evidence: bool) -> None:
    """Persist a step-1 budget-only rejection marker on Run before raising."""
    if (
        not has_evidence
        and int(run.prompt_tokens or 0) == 0
        and int(run.completion_tokens or 0) == 0
    ):
        run.context_snapshot = {
            **(run.context_snapshot or {}),
            "last_gateway_rejection": "TOKEN_BUDGET_EXHAUSTED",
        }
        db.commit()
    raise ConflictError("Agent Run Token 预算已用尽")


def _has_successful_evidence_tool_call(
    db: Session,
    run: AgentRun,
    profile: AgentProfile,
    messages: list[dict],
) -> bool:
    policy = profile.policy_json or {}
    require_claim_fact = bool(policy.get("claim_evidence_required"))
    require_evidence = require_claim_fact or bool(policy.get("evidence_required"))
    if not require_evidence:
        return True

    from app.agent_runtime import artifact_service

    successful_calls, returned_evidence = artifact_service.successful_tool_evidence(db, run.id)
    if require_claim_fact and any(
        isinstance(ref, dict) and str(ref.get("evidence_ref") or "").startswith("fact:")
        for ref in returned_evidence
    ):
        return True
    if not require_claim_fact and successful_calls:
        return True

    call_id_to_tool: dict[str, str] = {}
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for tc in msg.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            call_id = str(tc.get("id") or "")
            tool_name = _raw_tool_name(str(((tc.get("function") or {}).get("name")) or ""))
            if call_id and tool_name:
                call_id_to_tool[call_id] = tool_name

    for msg in messages:
        if msg.get("role") != "tool":
            continue
        raw_content = msg.get("content")
        parsed = raw_content
        if isinstance(raw_content, str):
            try:
                parsed = json.loads(raw_content)
            except (TypeError, ValueError) as exc:
                logger.warning("Ignoring non-JSON tool message during evidence check: %s", type(exc).__name__)
                print(f"[agent_gateway] non-json tool message during evidence check: {type(exc).__name__}", flush=True)
                continue
        if isinstance(parsed, dict) and parsed.get("ok") is False:
            continue
        data = parsed.get("data") if isinstance(parsed, dict) and "ok" in parsed else parsed
        if require_claim_fact:
            if isinstance(data, dict) and "evidence_refs" in data:
                if any(
                    isinstance(ref, dict) and str(ref.get("evidence_ref") or "").startswith("fact:")
                    for ref in (data.get("evidence_refs") or [])
                ):
                    return True
            elif isinstance(data, dict):
                call_id = str(msg.get("tool_call_id") or "")
                tool_name = call_id_to_tool.get(call_id) or successful_calls.get(call_id) or ""
                if call_id in successful_calls and tool_name in _CUSTOMER_FACT_TOOLS:
                    return True
        else:
            if isinstance(data, list) and data:
                return True
            if isinstance(data, dict) and any(data.get(k) for k in ("text", "items", "evidence_refs")):
                return True
    return False


def _min_final_output_tokens(profile: AgentProfile, max_output: int) -> int:
    """Resolve the minimum output token floor needed for a valid final JSON conclusion."""
    limits = profile.limits_json if isinstance(profile.limits_json, dict) else {}
    configured_floor = limits.get("min_final_output_tokens")
    if configured_floor is not None:
        try:
            floor_val = int(configured_floor)
        except (TypeError, ValueError) as exc:
            logger.warning("Ignoring invalid min_final_output_tokens=%r: %s", configured_floor, type(exc).__name__)
            print(f"[agent_gateway] invalid min_final_output_tokens: {type(exc).__name__}", flush=True)
            floor_val = 0
        if floor_val > 0:
            return floor_val
    schema = profile.output_schema if isinstance(profile.output_schema, dict) else {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    if "key_findings" in props:
        derived = 2000
    elif "candidates" in props:
        derived = 1800
    elif "evidence" in props:
        derived = 1200
    else:
        derived = _MIN_FINAL_OUTPUT_TOKENS
    return min(max_output, derived)


def _final_step_instruction(profile: AgentProfile) -> str:
    limits = profile.limits_json if isinstance(profile.limits_json, dict) else {}
    policy = profile.policy_json if isinstance(profile.policy_json, dict) else {}
    for source in (limits, policy):
        override = source.get("final_step_instruction")
        if isinstance(override, str) and override.strip():
            return override
    schema = profile.output_schema if isinstance(profile.output_schema, dict) else {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    ev_prop = props.get("evidence") if isinstance(props.get("evidence"), dict) else {}
    ev_items = ev_prop.get("items") if isinstance(ev_prop.get("items"), dict) else {}
    ev_item_props = ev_items.get("properties") if isinstance(ev_items.get("properties"), dict) else {}
    if policy.get("claim_evidence_required") or "customer_id" in ev_item_props:
        return _FINAL_STEP_INSTRUCTION
    if "candidates" in props or policy.get("shadow_only"):
        return _WEB_EVIDENCE_FINAL_STEP_INSTRUCTION
    if policy.get("evidence_required"):
        return _GENERIC_EVIDENCE_FINAL_STEP_INSTRUCTION
    return _SCHEMA_ONLY_FINAL_STEP_INSTRUCTION


def _reserve_budget(
    db: Session, run: AgentRun, profile: AgentProfile,
    *, messages: list[dict], tools: list[dict], desired_output_tokens: int,
) -> tuple[int, int, int]:
    available = _available_token_budget(db, run, profile)
    estimated_prompt = _estimate_prompt_bytes(messages, tools)
    allowed_output = min(desired_output_tokens, available - estimated_prompt)
    if allowed_output <= 0:
        has_evidence = _has_successful_evidence_tool_call(db, run, profile, messages)
        _raise_budget_exhausted(db, run, has_evidence=has_evidence)
    return allowed_output, estimated_prompt + allowed_output, estimated_prompt


def _step_and_runtime_limits(db: Session, run: AgentRun, profile: AgentProfile) -> tuple[int, int, int]:
    settings = get_settings()
    limits = profile.limits_json or {}
    max_steps = min(
        int(limits.get("max_steps", settings.AGENT_RUNTIME_MAX_STEPS_PER_RUN)),
        settings.AGENT_RUNTIME_MAX_STEPS_PER_RUN,
    )
    requested_steps = db.query(func.count(AgentEvent.id)).filter(
        AgentEvent.run_id == run.id,
        AgentEvent.event_type == "model.requested",
    ).scalar() or 0
    prior_calls = db.query(func.count(AiCallLog.id)).filter(
        AiCallLog.caller_module == "agent_runtime",
        AiCallLog.task_id.like(f"agent-run-{run.id}-%"),
        AiCallLog.status == "success",
        AiCallLog.tokens_used.isnot(None),
    ).scalar() or 0
    current_step = max(int(requested_steps), int(run.steps_used or 0), int(prior_calls) + 1)
    if current_step > max_steps:
        raise ConflictError("Agent 步骤数超过 Profile 限制")
    timeout_seconds = min(
        int(limits.get("timeout_seconds", settings.AGENT_RUNTIME_RUN_TIMEOUT_SECONDS)),
        settings.AGENT_RUNTIME_RUN_TIMEOUT_SECONDS,
    )
    if run.started_at is None:
        return timeout_seconds, current_step, max_steps
    remaining = timeout_seconds - int((beijing_now() - run.started_at).total_seconds())
    if remaining <= 0:
        raise ConflictError("Agent 执行时间超过 Profile 限制")
    return remaining, current_step, max_steps


def _remaining_runtime_seconds(db: Session, run: AgentRun, profile: AgentProfile) -> int:
    return _step_and_runtime_limits(db, run, profile)[0]


def prepare_agent_chat(
    db: Session,
    *,
    claims: dict,
    messages: list[dict],
    tools: list[dict],
    tool_choice=None,
    parallel_tool_calls: bool | None = None,
) -> tuple[Iterator[bytes], str]:
    """Validate a delegated call and return a raw OpenAI SSE iterator + model."""
    settings = get_settings()
    if not settings.AGENT_RUNTIME_ENABLED:
        raise ConflictError("Agent Runtime 当前未启用")
    if not messages or len(messages) > 500:
        raise ValueError("messages 数量必须在 1 到 500 之间")
    if len(tools) > 100:
        raise ValueError("tools 数量不能超过 100")

    # A stable first Profile row is the daily-budget reservation mutex. The
    # Run row is locked by _load_run_and_profile for per-Run serialization.
    db.query(AgentProfile).order_by(AgentProfile.id).with_for_update().first()
    run, profile = _load_run_and_profile(db, claims)
    remaining_runtime, current_step, max_steps = _step_and_runtime_limits(db, run, profile)
    effective_tools = _filter_tools(profile, claims, tools, tool_choice)
    preset, provider = _load_openai_preset(db, profile)
    _verify_evaluation_contract(db, run)
    governed_messages = [
        {"role": "system", "content": profile.system_prompt},
        *(item for item in messages if item.get("role") != "system"),
    ]

    body = {"model": preset.model, "messages": governed_messages, "stream": True}
    for key, value in text_request_parameters(preset.parameters).items():
        if key in _SERVER_PARAMETER_KEYS:
            body[key] = value
    max_output = int((profile.limits_json or {}).get("max_output_tokens") or 0)
    if not max_output:
        raise ConflictError("Agent Profile 必须配置 max_output_tokens")
    configured = body.get("max_completion_tokens", body.get("max_tokens", max_output))
    desired_output = min(int(configured), max_output)
    min_final_output = _min_final_output_tokens(profile, max_output)
    final_step_reason: str | None = None
    if effective_tools:
        available = _available_token_budget(db, run, profile)
        estimated_with_tools = _estimate_prompt_bytes(governed_messages, effective_tools)
        final_instruction = _final_step_instruction(profile)
        estimated_final_base = _estimate_prompt_bytes(
            [*governed_messages, {"role": "user", "content": final_instruction}],
            [],
        )
        conclusion_output_reserve = max(desired_output, min_final_output)
        next_conclusion_estimate = (
            max(estimated_with_tools, estimated_final_base)
            + _TOOL_ROUND_LOOKAHEAD_BYTES
            + conclusion_output_reserve
        )
        if current_step >= max_steps:
            final_step_reason = "max_steps"
        elif available < estimated_with_tools + desired_output + next_conclusion_estimate:
            final_step_reason = "budget"
        if final_step_reason is not None:
            has_evidence = _has_successful_evidence_tool_call(
                db, run, profile, governed_messages,
            )
            if final_step_reason == "budget" and not has_evidence:
                _raise_budget_exhausted(db, run, has_evidence=False)
            # Omit tools/tool_choice/parallel_tool_calls so OpenAI/DeepSeek APIs
            # do not reject tool_choice without tools while freeing tool bytes.
            governed_messages = [
                *governed_messages,
                {"role": "user", "content": final_instruction},
            ]
            body["messages"] = governed_messages
            effective_tools = []
            estimated_final = _estimate_prompt_bytes(governed_messages, [])
            allowed_output = min(desired_output, available - estimated_final)
            if allowed_output < min_final_output or allowed_output <= 0:
                _raise_budget_exhausted(db, run, has_evidence=has_evidence)
            reserved_prompt_tokens = estimated_final
            reserved_tokens = estimated_final + allowed_output
        else:
            allowed_output = desired_output
            reserved_prompt_tokens = estimated_with_tools
            reserved_tokens = estimated_with_tools + allowed_output
    else:
        allowed_output, reserved_tokens, reserved_prompt_tokens = _reserve_budget(
            db, run, profile, messages=governed_messages, tools=[],
            desired_output_tokens=desired_output,
        )
    body["max_tokens"] = allowed_output
    body.pop("max_completion_tokens", None)
    if effective_tools:
        body["tools"] = effective_tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
        if parallel_tool_calls is not None:
            body["parallel_tool_calls"] = parallel_tool_calls
    body["stream_options"] = {"include_usage": True}

    log = AiCallLog(
        task_id=f"agent-run-{run.id}-{int(time.time() * 1000)}",
        caller_module="agent_runtime",
        caller_user_id=run.owner_user_id,
        preset_id=preset.id,
        preset_name=preset.preset_name,
        provider_id=provider.id,
        provider_type=provider.provider_type,
        model=preset.model,
        prompt_snapshot=_message_snapshot(governed_messages, effective_tools),
        status="pending",
        tokens_used=reserved_tokens,
        usage_detail={
            "accounting_stage": "reserved",
            "run_id": run.id,
            "profile_key": profile.profile_key,
            "graceful_final_step": final_step_reason is not None,
            **({"final_step_reason": final_step_reason} if final_step_reason is not None else {}),
            "reserved_tokens": reserved_tokens,
            "reserved_prompt_tokens": reserved_prompt_tokens,
            "reserved_completion_tokens": allowed_output,
        },
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    api_key = decrypt_key(provider.api_key) if provider.api_key else None
    headers = build_headers(provider, api_key)
    apply_token_parameter(body, provider)
    url = build_chat_url(provider.api_base, "openai", provider=provider)
    provider_timeout = request_timeout(provider, "text", preset)
    timeout = max(1, min(provider_timeout, remaining_runtime))

    def generate() -> Iterator[bytes]:
        started = time.time()
        absolute_deadline = time.monotonic() + remaining_runtime
        next_scope_check = time.monotonic()
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        response_hash = hashlib.sha256()
        response_chars = 0
        response_tools: set[str] = set()
        finish_reason = None
        status = "error"
        error_code = None
        error_message = None
        saw_done = False
        stream_opened = False
        release_reservation = False
        try:
            # prepare_agent_chat returns a lazy iterator. Mark the reservation
            # dispatched only when that iterator is actually advanced, before
            # opening the upstream request.
            db.rollback()
            dispatched_log = db.query(AiCallLog).filter(AiCallLog.id == log.id).one_or_none()
            if dispatched_log is not None and dispatched_log.status == "pending":
                dispatched_log.usage_detail = {
                    **(dispatched_log.usage_detail or {}),
                    "accounting_stage": "dispatched",
                }
                db.commit()
            with httpx.Client(timeout=transport_http_timeout(timeout, transport_options(provider, preset)), verify=True, follow_redirects=False) as client:
                with client.stream("POST", url, headers=headers, json=body) as response:
                    response.raise_for_status()
                    stream_opened = True
                    for line in response.iter_lines():
                        now_monotonic = time.monotonic()
                        if now_monotonic >= absolute_deadline:
                            raise RuntimeError("Agent model stream exceeded Run deadline")
                        if now_monotonic >= next_scope_check:
                            db.rollback()
                            current_scope = db.query(AgentRun).populate_existing().filter(
                                AgentRun.id == run.id,
                            ).one_or_none()
                            if (
                                current_scope is None
                                or current_scope.status not in _RUNNABLE_STATUSES
                                or current_scope.cancel_requested
                                or current_scope.lease_token_hash != claims.get("lease_nonce")
                            ):
                                raise RuntimeError("Agent Run scope was revoked during model stream")
                            db.rollback()
                            next_scope_check = now_monotonic + 2
                        encoded = (line + "\n").encode("utf-8")
                        yield encoded
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if not raw:
                            continue
                        if raw == "[DONE]":
                            saw_done = True
                            continue
                        try:
                            chunk = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        chunk_usage = chunk.get("usage") or {}
                        for key in usage:
                            if chunk_usage.get(key) is not None:
                                usage[key] = int(chunk_usage[key])
                        for choice in chunk.get("choices") or []:
                            finish_reason = choice.get("finish_reason") or finish_reason
                            delta = choice.get("delta") or {}
                            content = delta.get("content") or delta.get("reasoning_content") or ""
                            if isinstance(content, str):
                                response_hash.update(content.encode("utf-8"))
                                response_chars += len(content)
                            for tool_call in delta.get("tool_calls") or []:
                                name = ((tool_call.get("function") or {}).get("name"))
                                if name:
                                    response_tools.add(name)
                    if not saw_done:
                        raise RuntimeError("OpenAI stream ended before [DONE]")
                    status = "success"
        except GeneratorExit:
            error_code = "CONSUMER_STOPPED"
            error_message = "Agent Runtime 已停止接收模型流"
            raise
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            release_reservation = (not stream_opened) and (400 <= status_code < 500)
            disposition = "releasing reservation" if release_reservation else "charging reservation"
            error_code = "UPSTREAM_HTTP_ERROR"
            error_message = f"上游模型请求失败 (HTTP {status_code})"
            logger.warning("Agent model upstream HTTP error: %s (%s)", status_code, disposition)
            print(f"[agent_gateway] upstream HTTP error: {status_code} ({disposition})", flush=True)
            payload = {"error": {"message": error_message, "type": "upstream_error", "code": error_code}}
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode("utf-8")
        except Exception as exc:  # noqa: BLE001
            release_reservation = (not stream_opened) and isinstance(exc, _RELEASEABLE_TRANSPORT_ERRORS)
            disposition = "releasing reservation" if release_reservation else "charging reservation"
            error_code = "UPSTREAM_REQUEST_FAILED"
            error_message = "上游模型连接失败"
            logger.warning("Agent model stream failed: %s (%s)", type(exc).__name__, disposition)
            print(f"[agent_gateway] model stream failed: {type(exc).__name__} ({disposition})", flush=True)
            payload = {"error": {"message": error_message, "type": "upstream_error", "code": error_code}}
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode("utf-8")
        finally:
            db.rollback()
            current_log = db.query(AiCallLog).filter(AiCallLog.id == log.id).one_or_none()
            current_run = db.query(AgentRun).filter(AgentRun.id == run.id).with_for_update().one_or_none()
            if current_log is not None:
                actual_total = usage["total_tokens"] or usage["prompt_tokens"] + usage["completion_tokens"]
                has_authoritative_usage = status == "success" and actual_total > 0
                if has_authoritative_usage:
                    charged_total = actual_total
                    charged_prompt = usage["prompt_tokens"]
                    charged_completion = usage["completion_tokens"]
                    # Some OpenAI-compatible providers send only total_tokens.
                    # Preserve the full charge even when the split is absent.
                    charged_completion += max(0, charged_total - charged_prompt - charged_completion)
                    accounting_source = "provider_usage"
                elif status != "success" and release_reservation and not stream_opened:
                    # Only release when the request could not reach or was
                    # explicitly refused by the provider (connect/pool timeout
                    # or HTTP 4xx); read timeouts, protocol errors and 5xx stay charged.
                    charged_total = None
                    charged_prompt = 0
                    charged_completion = 0
                    accounting_source = "upstream_rejected"
                else:
                    # Missing usage, a partial stream, or consumer disconnect
                    # must not release the reservation and make hard budgets
                    # fail open.
                    charged_total = reserved_tokens
                    charged_prompt = reserved_prompt_tokens
                    charged_completion = allowed_output
                    accounting_source = "reservation"
                finished_at = beijing_now()
            snap_usage_detail = None
            snap_log_id = None
            snap_provider_id = getattr(provider, "id", None)
            snap_provider_type = getattr(provider, "provider_type", None)
            snap_model = getattr(preset, "model", None)
            snap_preset_name = getattr(preset, "preset_name", None)
            snap_preset_params = dict(preset.parameters) if isinstance(getattr(preset, "parameters", None), dict) else None
            if current_log is not None:
                snap_log_id = current_log.id
                snap_usage_detail = {
                    **(current_log.usage_detail or {}),
                    **usage,
                    "finish_reason": finish_reason,
                    "accounting_stage": "finalized",
                    "accounting_source": accounting_source,
                    "reserved_tokens": reserved_tokens,
                }
                current_log.status = status
                current_log.finished_at = finished_at
                current_log.tokens_prompt = None if accounting_source == "upstream_rejected" else charged_prompt
                current_log.tokens_completion = None if accounting_source == "upstream_rejected" else charged_completion
                current_log.tokens_used = charged_total
                current_log.duration_ms = int((time.time() - started) * 1000)
                current_log.error_code = error_code
                current_log.error_message = error_message
                current_log.usage_detail = snap_usage_detail
                current_log.response_snapshot = json.dumps({
                    "content_length": response_chars,
                    "content_sha256": response_hash.hexdigest(),
                    "tool_names": sorted(response_tools),
                    "finish_reason": finish_reason,
                }, ensure_ascii=False, sort_keys=True)
            if current_run is not None and current_log is not None:
                current_run.prompt_tokens += charged_prompt
                current_run.completion_tokens += charged_completion
            db.commit()
            if snap_log_id is not None:
                settle_call_log_cost(
                    db,
                    snap_log_id,
                    provider_id=snap_provider_id,
                    provider_type=snap_provider_type,
                    model=snap_model,
                    preset_name=snap_preset_name,
                    caller_module="agent_runtime",
                    status=status,
                    tokens_prompt=charged_prompt if accounting_source == "provider_usage" else None,
                    tokens_completion=charged_completion if accounting_source == "provider_usage" else None,
                    usage_detail=snap_usage_detail,
                    preset_parameters=snap_preset_params,
                    accounting_source=accounting_source,
                    finished_at=finished_at,
                )

    return generate(), preset.model
