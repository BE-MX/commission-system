"""Discriminating review-fix and slimming regression tests (Batch 2)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from decimal import Decimal
import json
import hashlib

import pytest

from app.agent_runtime import (
    artifact_service,
    evaluation_service,
    evidence_validation,
    models as runtime_models,
    seed as runtime_seed,
    service as runtime_service,
    token_service,
    worker_service as runtime_worker,
)
from app.agent_runtime.errors import ConflictError
from app.agent_runtime.schemas import ArtifactInput, WorkerEventInput
from app.agent_runtime.token_service import decode_run_token
from app.ai import agent_service
from app.ai.models import AiCallLog, AiPreset, AiProvider
from app.auth.models import ArkPermission, ArkRole, ArkRolePermission, ArkUser, ArkUserRole
from app.core import time as core_time
from app.core.config import Settings
from app.customer.evidence_contract import fact_evidence_content_hash
from app.customer.models import (
    CustomerAccount,
    CustomerAssignment,
    CustomerFact,
    CustomerProfileVersion,
    CustomerSourceRecord,
)
from app.invoice import pdf_font as _pdf_font  # noqa: F401
from app.knowledge import catalog, metadata_service, retrieval, service as knowledge_service
from app.mcp import knowledge_tools as mcp_knowledge_tools
from app.mcp.server import mcp


@pytest.fixture(autouse=True)
def _reset_caches():
    retrieval.reset_snapshot_cache()
    catalog.reset_catalog_cache()
    yield
    retrieval.reset_snapshot_cache()
    catalog.reset_catalog_cache()


def _runtime_settings(secret_prefix: str = "final2", *, daily_budget: int = 2_000_000) -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="development",
        AGENT_RUNTIME_ENABLED=True,
        AGENT_RUNTIME_DSH_ENABLED=True,
        AGENT_RUNTIME_COPILOT_ENABLED=True,
        AGENT_RUNTIME_REPURCHASE_ENABLED=True,
        AGENT_RUNTIME_SALES_SHADOW_ENABLED=True,
        AGENT_RUNTIME_WEB_SEARCH_ENABLED=True,
        AGENT_RUNTIME_REPURCHASE_BATCH_SIZE=20,
        AGENT_RUNTIME_MAX_ACTIVE_PER_USER=20,
        AGENT_RUNTIME_MAX_STEPS_PER_RUN=20,
        AGENT_RUNTIME_RUN_TIMEOUT_SECONDS=600,
        AGENT_RUNTIME_WORKER_LEASE_SECONDS=180,
        AGENT_RUNTIME_DAILY_TOKEN_BUDGET=daily_budget,
        AGENT_RUNTIME_RUN_TOKEN_SECRET=f"{secret_prefix}-run-secret-at-least-32-chars",
        JWT_SECRET_KEY=f"{secret_prefix}-jwt-secret-at-least-32-chars",
        JWT_ALGORITHM="HS256",
        AGENT_RUNTIME_WORKER_RUNTIMES_JSON='{"dsh-worker-final2":["dsh"]}',
    )


def _bind_settings(monkeypatch, settings: Settings) -> None:
    for mod in (runtime_service, runtime_worker, token_service, agent_service):
        monkeypatch.setattr(mod, "get_settings", lambda: settings)


def _create_user(db, username: str, real_name: str = "User") -> ArkUser:
    row = ArkUser(username=username, real_name=real_name, password_hash="x", is_active=True)
    db.add(row)
    db.flush()
    return row


def _grant_role(db, user: ArkUser, role_name: str, codes: tuple[str, ...]) -> None:
    role = db.query(ArkRole).filter(ArkRole.name == role_name).one_or_none()
    if role is None:
        role = ArkRole(name=role_name, label=role_name)
        db.add(role)
        db.flush()
    for code in codes:
        perm = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if perm is None:
            perm = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(perm)
            db.flush()
        exists = db.query(ArkRolePermission).filter(
            ArkRolePermission.role_id == role.id,
            ArkRolePermission.permission_id == perm.id,
        ).one_or_none()
        if exists is None:
            db.add(ArkRolePermission(role_id=role.id, permission_id=perm.id))
    db.add(ArkUserRole(user_id=user.id, role_id=role.id))
    db.flush()


def _seed_presets(db) -> AiProvider:
    provider = AiProvider(
        name="final2-provider",
        provider_type="direct",
        api_base="https://models.example/v1",
        api_type="openai",
        is_enabled=True,
    )
    db.add(provider)
    db.flush()
    for p_name, max_tok in (
        ("agent_runtime_copilot", 4000),
        ("agent_runtime_repurchase", 2500),
        ("agent_runtime_sales_shadow", 6000),
    ):
        if db.query(AiPreset).filter(AiPreset.preset_name == p_name).one_or_none() is None:
            db.add(AiPreset(
                preset_name=p_name,
                provider_id=provider.id,
                model="deepseek-chat",
                system_prompt="",
                parameters={"max_tokens": max_tok},
                is_enabled=True,
            ))
    db.flush()
    return provider


def _setup_customer_with_fact(db, owner: ArkUser, *, suffix: str = "1") -> dict:
    cust = CustomerAccount(
        customer_code=f"C-F2-{suffix}",
        display_name=f"Final2 Salon {suffix}",
        canonical_company_name=f"Final2 Salon {suffix} LLC",
        entity_type="registered_company",
        identity_status="verified",
        relationship_stage="qualified",
        relationship_stage_changed_at=datetime(2026, 8, 1),
        relationship_stage_reason="test",
        record_status="active",
        identity_confidence=1,
        profile_completeness=90,
        profile_input_seq=0,
    )
    db.add(cust)
    db.flush()
    cpv = CustomerProfileVersion(
        customer_id=cust.id,
        version_no=1,
        profile_schema_version="customer_profile_v1",
        canonicalization_version="jcs_v1",
        input_seq=0,
        profile_json={"identity": {"display_name": cust.display_name}},
        section_hashes={},
        section_data_as_of={},
        evidence_fact_ids=[],
        change_summary={"changes": []},
        compiler_version="customer_profile_compiler_v1",
        profile_fingerprint=f"{5000 + int(cust.id):064x}",
        data_as_of=datetime(2026, 8, 1),
        compiled_at=datetime(2026, 8, 1),
    )
    db.add(cpv)
    db.flush()
    cust.current_profile_version_id = cpv.id
    db.add(CustomerAssignment(
        customer_id=cust.id,
        user_id=owner.id,
        assignment_role="primary",
        assignment_status="active",
        assignment_source="manual",
        effective_from=datetime(2026, 8, 1),
        operated_by=owner.id,
    ))
    src = CustomerSourceRecord(
        customer_id=cust.id,
        source_system="okki",
        source_account_key="tenant",
        authority_level="verified_platform",
        source_entity_type="profile",
        external_record_id=f"src-f2-{suffix}",
        external_record_key_hash=f"{6000 + int(cust.id):064x}",
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="okki_v1",
        payload_json={"company": cust.display_name},
        content_hash=f"{7000 + int(cust.id):064x}",
        captured_at=datetime(2026, 8, 1),
        processing_status="processed",
    )
    db.add(src)
    db.flush()
    fact = CustomerFact(
        customer_id=cust.id,
        subject_type="customer",
        fact_key="business.customer_segment",
        value_type="string",
        value_json={"value": "发廊客户"},
        fact_layer="source",
        verification_status="verified",
        confidence=0.95,
        confidence_method_version="test",
        confidence_components_json={},
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        source_record_id=src.id,
        evidence_json={"source_record_ids": [src.id]},
        fact_fingerprint=f"{8000 + int(cust.id):064x}",
        observed_at=datetime(2026, 8, 1),
    )
    db.add(fact)
    db.flush()
    return {"customer": cust, "fact": fact}


def _real_dsh_tools() -> dict[str, dict]:
    return {
        t.name: {
            "type": "function",
            "function": {
                "name": f"mcp__ark__{t.name}",
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in asyncio.run(mcp.list_tools())
    }


@pytest.mark.parametrize("n_redlines", [8, 12])
def test_item4_redline_shrink_degrades_and_omits_surplus_before_cutting_top3_for_8_and_12_redlines(n_redlines: int):
    rl_text = ("严禁未经总监书面签批口头承诺免运费退货或低于底线报价。" * 45).encode("utf-8")[:2450].decode("utf-8", errors="ignore")
    while len(rl_text.encode("utf-8")) < 2430:
        rl_text += "严"
    title_prefix = "外贸核心红线规范文档标题三十个汉字标准长度示例说明"

    redlines = []
    items = []
    evidence_refs = []
    all_redline_refs: set[str] = set()
    for idx in range(n_redlines):
        ref = f"knowledge:{10 + idx}:{20 + idx}:0"
        all_redline_refs.add(ref)
        rl_entry = {
            "library_id": 1,
            "library_name": "外贸业务知识库",
            "library_category": "company",
            "document_id": 10 + idx,
            "revision_id": 20 + idx,
            "version_no": 1,
            "section_index": 0,
            "chunk_no": 0,
            "content_hash": f"{idx:064x}",
            "heading_path": [f"禁止条款 {idx}"],
            "title": f"{title_prefix}#{idx:02d}"[:32],
            "section_title": f"禁止条款 {idx}",
            "snippet": rl_text[:200],
            "section_text": rl_text,
            "score": 10.0 - idx * 0.1,
            "knowledge_type": "sop",
            "unit_kind": "rule",
            "audience": "redline",
            "customer_status": "none",
            "authority_level": "policy",
            "review_due": None,
            "valid_until": None,
            "disputed": False,
            "is_redline_companion": True,
            "evidence_ref": ref,
        }
        items.append({k: rl_entry[k] for k in knowledge_service._REDLINE_ITEM_STUB_KEYS if k in rl_entry})
        redlines.append(rl_entry)
        evidence_refs.append({
            "evidence_ref": ref,
            "content_hash": rl_entry["content_hash"],
            "evidence_content_hash": rl_entry["content_hash"],
            "audience": "redline",
            "authority_level": "policy",
            "freshness": "current",
        })

    reg_snip = "收到客户退货或售后诉求后须核验签收时间、开箱视频与产品批次编码。" * 3
    for j in range(5):
        ref = f"knowledge:{100 + j}:{200 + j}:1"
        items.append({
            "library_id": 1,
            "library_name": "外贸业务知识库",
            "library_category": "company",
            "document_id": 100 + j,
            "revision_id": 200 + j,
            "version_no": 1,
            "section_index": 1,
            "chunk_no": 0,
            "content_hash": f"{100 + j:064x}",
            "heading_path": [f"处理流程 {j}"],
            "title": "常规售后与客户跟进标准作业指导书文档标题三十字示例",
            "section_title": f"处理流程 {j}",
            "snippet": reg_snip,
            "score": 5.0 - j * 0.1,
            "knowledge_type": "sop",
            "unit_kind": "sop",
            "audience": "internal",
            "customer_status": "none",
            "authority_level": "sop",
            "review_due": None,
            "valid_until": None,
            "disputed": False,
            "is_redline_companion": False,
            "evidence_ref": ref,
        })
        evidence_refs.append({
            "evidence_ref": ref,
            "content_hash": f"{100 + j:064x}",
            "evidence_content_hash": f"{100 + j:064x}",
            "audience": "internal",
            "authority_level": "sop",
            "freshness": "current",
        })

    payload = {
        "count": len(items),
        "items": items,
        "redlines": redlines,
        "evidence_refs": evidence_refs,
        "generation": 1,
        "truncated": False,
    }
    raw = mcp_knowledge_tools._fit_ok(payload, max_bytes=12_000)
    assert len(raw.encode("utf-8")) <= 12_000
    data = json.loads(raw)["data"]

    kept_regs = [it for it in data["items"] if not it.get("is_redline_companion") and it.get("audience") != "redline"]
    assert len(kept_regs) >= 3

    present_refs = [rl["evidence_ref"] for rl in data["redlines"]]
    omitted_refs = data.get("omitted_redline_refs") or []
    assert data.get("omitted_redlines", 0) == len(omitted_refs)
    assert set(present_refs).isdisjoint(set(omitted_refs))
    assert set(present_refs) | set(omitted_refs) == all_redline_refs

    # Before this fix, 8 redlines cut top-3 to ~990 B and 12 redlines cut top-3 to the 360 B floor.
    # Now surplus redlines degrade/omit first so top-3 retain substantially more full text (~2,000+ B each).
    for rl in data["redlines"][:3]:
        assert len(rl["section_text"].encode("utf-8")) >= 1_800


# sha256 of json.dumps(seed, ensure_ascii=False, sort_keys=True) for the pre-knowledge-hub
# main seeds (fbf29d4a / 01fc2a65). Repurchase v5 and shadow v1 must stay byte-identical.
_FROZEN_MAIN_SEED_SHA256 = {
    "repurchase_risk_analyst": (5, "2415f943896b21385058f0115817df50a0b6fe708b89e7963d31c085bdf605fc"),
    "sales_discovery_shadow": (1, "eadb7748c4b8738f372c6d090d5ce5128af0622f211f525410382bdea14833cb"),
}


def test_slim_repurchase_v5_and_shadow_v1_seeds_match_main_and_copilot_v6_contract(db):
    cur_seeds = {item["profile_key"]: item for item in runtime_seed.PROFILE_SEEDS}

    runtime_seed.seed_default_profiles(db)

    for key, (version, digest) in _FROZEN_MAIN_SEED_SHA256.items():
        expected = cur_seeds[key]
        assert expected["version"] == version
        assert hashlib.sha256(
            json.dumps(expected, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        ).hexdigest() == digest
        row = runtime_service.get_active_profile(db, key)
        assert row.version == expected["version"]
        assert row.tool_allowlist == expected["tool_allowlist"]
        assert row.limits_json == expected["limits_json"]
        assert row.policy_json == expected["policy_json"]
        assert row.output_schema == expected["output_schema"]
        assert row.system_prompt == expected["system_prompt"]

    rep_row = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    assert rep_row.version == 5
    assert "knowledge:" not in rep_row.system_prompt
    assert not {"list_knowledge_catalog", "search_knowledge", "get_knowledge_section", "get_knowledge_document"}.intersection(
        rep_row.tool_allowlist,
    )
    shadow_row = runtime_service.get_active_profile(db, "sales_discovery_shadow")
    assert shadow_row.version == 1

    cop_row = runtime_service.get_active_profile(db, "customer_order_copilot")
    assert cop_row.version == 6
    assert {"list_knowledge_catalog", "search_knowledge", "get_knowledge_section"} <= set(cop_row.tool_allowlist)
    assert cop_row.limits_json == {
        "max_steps": 6,
        "timeout_seconds": 300,
        "max_output_tokens": 4000,
        "max_total_tokens": 215000,
    }
    assert "min_final_output_tokens" not in cop_row.limits_json
    assert "max_daily_share" not in cop_row.limits_json
    assert len(cop_row.output_schema["properties"]["evidence"]["items"]["oneOf"]) == 2


def test_slim_repurchase_run_rejects_knowledge_evidence_in_all_validators(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(knowledge_service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    settings = _runtime_settings("slim-rep-reject")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    admin = _create_user(db, "slim-rep-admin", "Admin")
    sales = _create_user(db, "slim-rep-sales", "Sales")
    _grant_role(db, sales, "slim_rep_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    admin_id = {"sub": str(admin.id), "roles": [], "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"]}
    reader_id = {"sub": str(sales.id), "roles": [], "permissions": ["knowledge:read"]}
    lib = knowledge_service.create_library(db, admin_id, name="Slim Rep KB", category="company", visibility="all_readers")
    doc = knowledge_service.create_document(
        db, admin_id, lib.id, title="复购口径",
        content={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "政策"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "仅副驾驶可用知识段落。"}]}]},
    )
    metadata_service.put_revision_meta(db, admin_id, doc.draft_revision_id, {"knowledge_type": "sop"})
    knowledge_service.submit_document(db, admin_id, doc.id)
    knowledge_service.approve_request(db, admin_id, knowledge_service.list_approvals(db, admin_id)[0]["id"])
    sec_info = knowledge_service.get_document_section(db, reader_id, doc.id, 0, exclude_managed=True)

    cust_fx = _setup_customer_with_fact(db, sales, suffix="slim-rep")
    cust = cust_fx["customer"]
    fact = cust_fx["fact"]
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-fact",
        "tool_call_id": "t-fact",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }
    disguised_kn_ev = {
        "claim_id": "c-kn",
        "tool_call_id": "t-kn",
        "source": "get_knowledge_section",
        "evidence_ref": sec_info["evidence_ref"],
        "evidence_content_hash": sec_info["content_hash"],
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }

    sess = runtime_service.create_session(
        db,
        {"profile_key": "repurchase_risk_analyst", "title": "Slim Rep Reject", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
        system_initiated=True,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "slim-rep-reject-run",
            "input": {"customer_id": cust.id, "question": "复购分析"},
            "trigger_type": "schedule",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["slim_rep_role"],
        system_initiated=True,
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    seq = claim["next_sequence_no"]
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=seq, event_id="sr-s", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=seq + 1, event_id="sr-f1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
            WorkerEventInput(sequence_no=seq + 2, event_id="sr-f2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact", "output": {"evidence_refs": [fact_ev]}}),
            WorkerEventInput(sequence_no=seq + 3, event_id="sr-k1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"}),
            WorkerEventInput(sequence_no=seq + 4, event_id="sr-k2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}}),
        ],
    )
    rep_prof = runtime_service.get_active_profile(db, "repurchase_risk_analyst")

    mixed_content = {
        "action_reason": "客户为发廊客户",
        "suggested_next_action": "联系客户确认补货",
        "suggested_message": "Hi, checking on your next restock.",
        "evidence": [fact_ev, disguised_kn_ev],
    }

    assert any(
        "knowledge:*" in err
        for err in evaluation_service.validate_claim_evidence(
            [fact_ev, disguised_kn_ev],
            returned_evidence=[fact_ev, {**sec_info["evidence_refs"][0], "tool_call_id": "t-kn"}],
            customer_id=cust.id,
            profile_version=1,
            allow_knowledge=False,
        )
    )
    assert any(
        "unsupported evidence_ref" in err
        for err in evidence_validation.validate_ark_claim_evidence(
            db,
            citations=[fact_ev, disguised_kn_ev],
            customer_id=cust.id,
            profile_version=1,
            max_classification="internal_business",
            max_visibility="customer_team",
            delegated_identity=artifact_service.delegated_run_identity(db, run),
            allow_knowledge=False,
        )
    )
    assert any(
        "knowledge:*" in err
        for err in artifact_service.validate_output(
            mixed_content,
            [fact_ev, disguised_kn_ev],
            rep_prof,
            successful_tool_calls={"t-fact": "get_customer_facts", "t-kn": "get_knowledge_section"},
            returned_evidence=[fact_ev, {**sec_info["evidence_refs"][0], "tool_call_id": "t-kn"}],
            customer_id=cust.id,
            profile_version=1,
        )
    )
    with pytest.raises(ConflictError, match="成果校验失败"):
        runtime_worker.complete_run(
            db,
            run.id,
            worker_id="dsh-worker-final2",
            lease_token=claim["lease_token"],
            runtime_run_id="slim-rep-mixed-reject",
            artifacts=[
                ArtifactInput(
                    artifact_type="repurchase_action_card",
                    title="Forbidden Knowledge Evidence",
                    content=mixed_content,
                    evidence=[fact_ev, disguised_kn_ev],
                )
            ],
            steps_used=2,
            prompt_tokens=100,
            completion_tokens=50,
            cost_usd=Decimal("0"),
        )


def test_slim_copilot_step6_omits_tools_and_appends_conclusion_instruction(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("slim-cop-step6")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    sales = _create_user(db, "slim-step6-sales", "Sales")
    _grant_role(db, sales, "slim_step6_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust = _setup_customer_with_fact(db, sales, suffix="step6")["customer"]
    _seed_presets(db)
    db.commit()

    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    tools_by_name = _real_dsh_tools()
    cop_tools = [tools_by_name[n] for n in (cop_prof.tool_allowlist or [])]

    sess = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "Slim Step 6", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "slim-cop-step6-run",
            "input": {"customer_id": cust.id, "question": "分析客户"},
            "trigger_type": "user",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["slim_step6_role"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id="s6-start", event_type="run.started", actor_type="runtime", payload={})],
    )

    bodies: list[dict] = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield 'data: {"id":"s6","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"s6","choices":[],"usage":{"prompt_tokens":200,"completion_tokens":40,"total_tokens":240}}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            bodies.append(kw.get("json"))
            return _Resp()

    monkeypatch.setattr(agent_service.httpx, "Client", _Client)
    claims = decode_run_token(claim["run_token"])
    msgs = [{"role": "user", "content": "分析客户订单与政策"}]

    seq = claim["next_sequence_no"] + 1
    for step in range(1, 7):
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-final2",
            lease_token=claim["lease_token"],
            events=[WorkerEventInput(sequence_no=seq, event_id=f"s6-m{step}", event_type="model.requested", actor_type="model", payload={"step": step})],
        )
        seq += 1
        stream, _ = agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto", parallel_tool_calls=True,
        )
        b"".join(stream)
        body = bodies[-1]
        if step < 6:
            assert len(body["tools"]) == len(cop_tools)
            assert body["tool_choice"] == "auto"
            assert body["parallel_tool_calls"] is True
        else:
            assert "tools" not in body
            assert "tool_choice" not in body
            assert "parallel_tool_calls" not in body
            assert body["messages"][-1] == {"role": "user", "content": agent_service._final_step_instruction(cop_prof)}

    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="s6-m7", event_type="model.requested", actor_type="model", payload={"step": 7})],
    )
    with pytest.raises(ConflictError, match="步骤数超过 Profile 限制"):
        agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto", parallel_tool_calls=True,
        )


def test_slim_rule_b_three_budget_branches_and_no_lookahead_or_floor(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("slim-rule-b")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    sales = _create_user(db, "slim-ruleb-sales", "Sales")
    _grant_role(db, sales, "slim_ruleb_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust_fx = _setup_customer_with_fact(db, sales, suffix="ruleb")
    cust = cust_fx["customer"]
    fact = cust_fx["fact"]
    _seed_presets(db)
    db.commit()

    tools_by_name = _real_dsh_tools()
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-rb",
        "tool_call_id": "t-fact-rb",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }

    bodies: list[dict] = []

    class _OkResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield 'data: {"id":"rb","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"rb","choices":[],"usage":{"prompt_tokens":100,"completion_tokens":20,"total_tokens":120}}'
            yield "data: [DONE]"

    class _OkClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            bodies.append(kw.get("json"))
            return _OkResp()

    monkeypatch.setattr(agent_service.httpx, "Client", _OkClient)

    def _new_run(pkey: str, suffix: str, *, with_tool_success: bool):
        sess = runtime_service.create_session(
            db,
            {"profile_key": pkey, "title": suffix, "context_type": "customer", "context_id": str(cust.id)},
            user_id=sales.id,
            system_initiated=True,
        )
        r = runtime_service.create_run(
            db,
            sess.id,
            {
                "idempotency_key": f"rb-{pkey}-{suffix}",
                "input": {"customer_id": cust.id, "question": "分析"},
                "trigger_type": "schedule" if pkey == "repurchase_risk_analyst" else "user",
                "business_ref_type": "customer",
                "business_ref_id": str(cust.id),
            },
            user_id=sales.id,
            permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
            roles=["slim_ruleb_role"],
            system_initiated=pkey == "repurchase_risk_analyst",
        )
        db.commit()
        cl = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
        evs = [WorkerEventInput(sequence_no=cl["next_sequence_no"], event_id=f"{suffix}-s", event_type="run.started", actor_type="runtime", payload={})]
        if with_tool_success:
            evs.extend([
                WorkerEventInput(sequence_no=cl["next_sequence_no"] + 1, event_id=f"{suffix}-t1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact-rb", "tool_name": "get_customer_facts"}),
                WorkerEventInput(sequence_no=cl["next_sequence_no"] + 2, event_id=f"{suffix}-t2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact-rb", "output": {"evidence_refs": [fact_ev]}}),
            ])
        runtime_worker.append_worker_events(db, r.id, worker_id="dsh-worker-final2", lease_token=cl["lease_token"], events=evs)
        return db.get(runtime_models.AgentRun, r.id), cl

    # Branch 1 (both copilot v6 and repurchase v5): with-tools allowed_output <= 0, without-tools > 0 (even < 800!), has tool evidence -> concludes without tools
    for pkey in ("customer_order_copilot", "repurchase_risk_analyst"):
        prof = runtime_service.get_active_profile(db, pkey)
        eff_tools = [tools_by_name[n] for n in (prof.tool_allowlist or [])]
        msgs = [
            {"role": "user", "content": "分析客户"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "t-fact-rb", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "t-fact-rb", "content": json.dumps({"ok": True, "data": {"evidence_refs": [fact_ev]}})},
        ]
        est_final = agent_service._estimate_prompt_bytes(
            [{"role": "system", "content": prof.system_prompt}, *msgs, {"role": "user", "content": agent_service._final_step_instruction(prof)}],
            [],
        )
        est_tools = agent_service._estimate_prompt_bytes(
            [{"role": "system", "content": prof.system_prompt}, *msgs],
            eff_tools,
        )
        assert est_final + 300 <= est_tools

        run_ok, cl_ok = _new_run(pkey, f"b1-{pkey}", with_tool_success=True)
        run_ok.prompt_tokens = int(prof.limits_json["max_total_tokens"]) - (est_final + 300)
        db.commit()
        stream_ok, _ = agent_service.prepare_agent_chat(
            db, claims=decode_run_token(cl_ok["run_token"]), messages=msgs, tools=eff_tools, tool_choice="auto", parallel_tool_calls=True,
        )
        b"".join(stream_ok)
        assert "tools" not in bodies[-1]
        assert "tool_choice" not in bodies[-1]
        assert "parallel_tool_calls" not in bodies[-1]
        assert bodies[-1]["max_tokens"] == 300
        assert bodies[-1]["messages"][-1]["content"] == agent_service._final_step_instruction(prof)

    # No-lookahead check: when with-tools allowed_output == 500 (0 < 500 < max_output_tokens), tools STAY attached
    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    cop_tools = [tools_by_name[n] for n in (cop_prof.tool_allowlist or [])]
    cop_msgs = [
        {"role": "user", "content": "分析客户"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t-fact-rb", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t-fact-rb", "content": json.dumps({"ok": True, "data": {"evidence_refs": [fact_ev]}})},
    ]
    est_cop_tools = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": cop_prof.system_prompt}, *cop_msgs],
        cop_tools,
    )
    est_cop_final = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": cop_prof.system_prompt}, *cop_msgs, {"role": "user", "content": agent_service._final_step_instruction(cop_prof)}],
        [],
    )
    run_nola, cl_nola = _new_run("customer_order_copilot", "no-lookahead", with_tool_success=True)
    run_nola.prompt_tokens = int(cop_prof.limits_json["max_total_tokens"]) - (est_cop_tools + 500)
    db.commit()
    stream_nola, _ = agent_service.prepare_agent_chat(
        db, claims=decode_run_token(cl_nola["run_token"]), messages=cop_msgs, tools=cop_tools, tool_choice="auto",
    )
    b"".join(stream_nola)
    assert "tools" in bodies[-1]
    assert bodies[-1]["max_tokens"] == 500

    # Branch 2: Same budget (with-tools <= 0, without-tools > 0), WITHOUT successful tool result -> raises budget exhausted & leaves context_snapshot untouched
    no_ev_msgs = [
        {"role": "user", "content": "分析客户"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t-err", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t-err", "content": json.dumps({"ok": False, "error": "failed"})},
    ]
    est_noev_final = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": cop_prof.system_prompt}, *no_ev_msgs, {"role": "user", "content": agent_service._final_step_instruction(cop_prof)}],
        [],
    )
    run_noev, cl_noev = _new_run("customer_order_copilot", "b2-no-ev", with_tool_success=False)
    run_noev.prompt_tokens = int(cop_prof.limits_json["max_total_tokens"]) - (est_noev_final + 300)
    db.commit()
    calls_before = len(bodies)
    with pytest.raises(ConflictError, match="Agent Run Token 预算已用尽"):
        agent_service.prepare_agent_chat(
            db, claims=decode_run_token(cl_noev["run_token"]), messages=no_ev_msgs, tools=cop_tools, tool_choice="auto",
        )
    assert len(bodies) == calls_before
    db.refresh(run_noev)
    assert "last_gateway_rejection" not in (run_noev.context_snapshot or {})

    # Branch 3: Without-tools allowed_output <= 0 even WITH successful tool result -> raises budget exhausted
    run_zero, cl_zero = _new_run("customer_order_copilot", "b3-zero", with_tool_success=True)
    run_zero.prompt_tokens = int(cop_prof.limits_json["max_total_tokens"]) - est_cop_final
    db.commit()
    with pytest.raises(ConflictError, match="Agent Run Token 预算已用尽"):
        agent_service.prepare_agent_chat(
            db, claims=decode_run_token(cl_zero["run_token"]), messages=cop_msgs, tools=cop_tools, tool_choice="auto",
        )
    assert len(bodies) == calls_before


def test_slim_upstream_failures_do_not_advance_final_step_or_block_final_step_retry(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("slim-p1-retry")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    sales = _create_user(db, "slim-p1-sales", "Sales")
    _grant_role(db, sales, "slim_p1_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust_fx = _setup_customer_with_fact(db, sales, suffix="p1")
    cust = cust_fx["customer"]
    _seed_presets(db)
    db.commit()

    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    tools_by_name = _real_dsh_tools()
    cop_tools = [tools_by_name[n] for n in (cop_prof.tool_allowlist or [])]

    sess = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "P1 Retry", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "slim-p1-retry-run",
            "input": {"customer_id": cust.id, "question": "分析客户"},
            "trigger_type": "user",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["slim_p1_role"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    seq = claim["next_sequence_no"]
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p1-start", event_type="run.started", actor_type="runtime", payload={})],
    )
    seq += 1

    state = {"mode": "ok", "bodies": []}

    class _Resp:
        def __init__(self, mode: str):
            self.mode = mode

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            if self.mode == "http_502":
                req = agent_service.httpx.Request("POST", "https://models.example/v1/chat/completions")
                resp = agent_service.httpx.Response(502, request=req)
                raise agent_service.httpx.HTTPStatusError("upstream 502", request=req, response=resp)

        def iter_lines(self):
            yield 'data: {"id":"p1","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"p1","choices":[],"usage":{"prompt_tokens":100,"completion_tokens":20,"total_tokens":120}}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            state["bodies"].append(kw.get("json"))
            if state["mode"] == "connect_err":
                raise agent_service.httpx.ConnectError("connection reset")
            return _Resp(state["mode"])

    monkeypatch.setattr(agent_service.httpx, "Client", _Client)
    claims = decode_run_token(claim["run_token"])
    msgs = [{"role": "user", "content": "分析客户订单"}]

    # Step 1 encounters upstream 502 before succeeding; must NOT count as a step toward rule (a)
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p1-m1", event_type="model.requested", actor_type="model", payload={"step": 1})],
    )
    seq += 1
    state["mode"] = "http_502"
    err_stream, _ = agent_service.prepare_agent_chat(
        db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto",
    )
    assert "UPSTREAM_HTTP_ERROR" in b"".join(err_stream).decode("utf-8")
    err_log = db.query(AiCallLog).filter(AiCallLog.task_id.like(f"agent-run-{run.id}-%")).order_by(AiCallLog.id.desc()).first()
    assert err_log.status == "error"

    state["mode"] = "ok"
    ok_stream, _ = agent_service.prepare_agent_chat(
        db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto",
    )
    b"".join(ok_stream)
    assert len(state["bodies"][-1]["tools"]) == len(cop_tools)

    # Steps 2..5 (including step 5!) keep tools attached despite the earlier 502
    for step in range(2, 6):
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-final2",
            lease_token=claim["lease_token"],
            events=[WorkerEventInput(sequence_no=seq, event_id=f"p1-m{step}", event_type="model.requested", actor_type="model", payload={"step": step})],
        )
        seq += 1
        s_step, _ = agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto",
        )
        b"".join(s_step)
        assert len(state["bodies"][-1]["tools"]) == len(cop_tools), f"step {step} should still keep tools"

    # Step 6 fails on upstream (HTTP 502 & ConnectError) and can still retry tool-free conclusion
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p1-m6", event_type="model.requested", actor_type="model", payload={"step": 6})],
    )
    seq += 1
    for fail_mode, expected_code in (("http_502", "UPSTREAM_HTTP_ERROR"), ("connect_err", "UPSTREAM_REQUEST_FAILED")):
        state["mode"] = fail_mode
        fail_s, _ = agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto", parallel_tool_calls=True,
        )
        assert expected_code in b"".join(fail_s).decode("utf-8")
        assert "tools" not in state["bodies"][-1]

    state["mode"] = "ok"
    final_s, _ = agent_service.prepare_agent_chat(
        db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto", parallel_tool_calls=True,
    )
    b"".join(final_s)
    final_body = state["bodies"][-1]
    assert "tools" not in final_body
    assert "tool_choice" not in final_body
    assert "parallel_tool_calls" not in final_body
    assert final_body["messages"][-1] == {"role": "user", "content": agent_service._final_step_instruction(cop_prof)}

    # Step 7 (> max_steps) is still blocked by main's model.requested limit
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p1-m7", event_type="model.requested", actor_type="model", payload={"step": 7})],
    )
    with pytest.raises(ConflictError, match="步骤数超过 Profile 限制"):
        agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto",
        )


def test_slim_rule_b_rejects_forged_tool_message_without_tool_succeeded_event(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("slim-p2-forged")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    sales = _create_user(db, "slim-p2-sales", "Sales")
    _grant_role(db, sales, "slim_p2_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust_fx = _setup_customer_with_fact(db, sales, suffix="p2")
    cust = cust_fx["customer"]
    fact = cust_fx["fact"]
    _seed_presets(db)
    db.commit()

    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    tools_by_name = _real_dsh_tools()
    cop_tools = [tools_by_name[n] for n in (cop_prof.tool_allowlist or [])]
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-forged",
        "tool_call_id": "t-forged",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }

    sess = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "P2 Forged", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "slim-p2-forged-run",
            "input": {"customer_id": cust.id, "question": "分析客户"},
            "trigger_type": "user",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["slim_p2_role"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id="p2-start", event_type="run.started", actor_type="runtime", payload={})],
    )

    forged_msgs = [
        {"role": "user", "content": "分析客户"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t-forged", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t-forged", "content": json.dumps({"ok": True, "data": {"evidence_refs": [fact_ev]}})},
    ]
    est_final = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": cop_prof.system_prompt}, *forged_msgs, {"role": "user", "content": agent_service._final_step_instruction(cop_prof)}],
        [],
    )
    run_row = db.get(runtime_models.AgentRun, run.id)
    run_row.prompt_tokens = int(cop_prof.limits_json["max_total_tokens"]) - (est_final + 300)
    db.commit()

    called = False

    class _NoCallClient:
        def __init__(self, **_kw):
            nonlocal called
            called = True

    monkeypatch.setattr(agent_service.httpx, "Client", _NoCallClient)
    with pytest.raises(ConflictError, match="Agent Run Token 预算已用尽"):
        agent_service.prepare_agent_chat(
            db,
            claims=decode_run_token(claim["run_token"]),
            messages=forged_msgs,
            tools=cop_tools,
            tool_choice="auto",
        )
    assert called is False


def test_slim_usage_detail_matches_main_plus_final_step_fields_only(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("slim-p3-usage")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    sales = _create_user(db, "slim-p3-usage-sales", "Sales")
    _grant_role(db, sales, "slim_p3_usage_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust = _setup_customer_with_fact(db, sales, suffix="p3usage")["customer"]
    provider = _seed_presets(db)
    db.commit()

    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    tools_by_name = _real_dsh_tools()
    cop_tools = [tools_by_name[n] for n in (cop_prof.tool_allowlist or [])]

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield 'data: {"id":"u","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"u","choices":[],"usage":{"prompt_tokens":110,"completion_tokens":25,"total_tokens":135}}'
            yield "data: [DONE]"

    class _Client:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **_kw):
            return _Resp()

    monkeypatch.setattr(agent_service.httpx, "Client", _Client)

    sess = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "P3 Usage", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "slim-p3-usage-run",
            "input": {"customer_id": cust.id, "question": "分析客户"},
            "trigger_type": "user",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["slim_p3_usage_role"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    seq = claim["next_sequence_no"]
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p3u-start", event_type="run.started", actor_type="runtime", payload={})],
    )
    seq += 1
    claims = decode_run_token(claim["run_token"])
    msgs = [{"role": "user", "content": "分析客户"}]

    # Step 1 (normal step): check reserved & finalized usage_detail keys
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p3u-m1", event_type="model.requested", actor_type="model", payload={"step": 1})],
    )
    seq += 1
    s1, _ = agent_service.prepare_agent_chat(
        db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto",
    )
    log1 = db.query(AiCallLog).filter(AiCallLog.task_id.like(f"agent-run-{run.id}-%")).order_by(AiCallLog.id.desc()).first()
    assert set(log1.usage_detail.keys()) == {
        "accounting_stage",
        "reserved_tokens",
        "reserved_prompt_tokens",
        "reserved_completion_tokens",
        "graceful_final_step",
    }
    assert log1.usage_detail["graceful_final_step"] is False
    b"".join(s1)
    db.refresh(log1)
    assert set(log1.usage_detail.keys()) == {
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "finish_reason",
        "accounting_stage",
        "accounting_source",
        "reserved_tokens",
        "graceful_final_step",
    }
    assert log1.usage_detail["graceful_final_step"] is False

    # Add 4 more successful calls so next step hits max_steps == 6
    for idx in range(2, 6):
        db.add(AiCallLog(
            task_id=f"agent-run-{run.id}-prior-{idx}",
            caller_module="agent_runtime",
            caller_user_id=sales.id,
            preset_name=cop_prof.model_preset,
            provider_id=provider.id,
            provider_type="direct",
            model="deepseek-chat",
            prompt_snapshot="{}",
            status="success",
            tokens_used=50,
            created_at=core_time.beijing_now(),
        ))
    db.commit()
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="p3u-m6", event_type="model.requested", actor_type="model", payload={"step": 6})],
    )
    s6, _ = agent_service.prepare_agent_chat(
        db, claims=claims, messages=msgs, tools=cop_tools, tool_choice="auto",
    )
    log6 = db.query(AiCallLog).filter(AiCallLog.task_id.like(f"agent-run-{run.id}-%")).order_by(AiCallLog.id.desc()).first()
    assert set(log6.usage_detail.keys()) == {
        "accounting_stage",
        "reserved_tokens",
        "reserved_prompt_tokens",
        "reserved_completion_tokens",
        "graceful_final_step",
        "final_step_reason",
    }
    assert log6.usage_detail["graceful_final_step"] is True
    assert log6.usage_detail["final_step_reason"] == "max_steps"
    b"".join(s6)
    db.refresh(log6)
    assert set(log6.usage_detail.keys()) == {
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "finish_reason",
        "accounting_stage",
        "accounting_source",
        "reserved_tokens",
        "graceful_final_step",
        "final_step_reason",
    }
    assert log6.usage_detail["graceful_final_step"] is True
    assert log6.usage_detail["final_step_reason"] == "max_steps"


def test_slim_allow_knowledge_is_required_and_copilot_eval_passes_true(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(knowledge_service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    with pytest.raises(TypeError):
        evaluation_service.validate_claim_evidence(
            [], returned_evidence=[], customer_id=1, profile_version=1,
        )
    with pytest.raises(TypeError):
        evidence_validation.validate_ark_claim_evidence(
            db, citations=[], customer_id=1, profile_version=1,
            max_classification="internal_business", max_visibility="customer_team",
        )

    settings = _runtime_settings("slim-p3-eval")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    admin = _create_user(db, "slim-p3-eval-admin", "Admin")
    sales = _create_user(db, "slim-p3-eval-sales", "Sales")
    _grant_role(db, sales, "slim_p3_eval_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    admin_id = {"sub": str(admin.id), "roles": [], "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"]}
    reader_id = {"sub": str(sales.id), "roles": [], "permissions": ["knowledge:read"]}
    lib = knowledge_service.create_library(db, admin_id, name="P3 Eval KB", category="company", visibility="all_readers")
    doc = knowledge_service.create_document(
        db, admin_id, lib.id, title="P3 知识口径",
        content={"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "政策"}]}, {"type": "paragraph", "content": [{"type": "text", "text": "发廊客户适用标准样品政策。"}]}]},
    )
    metadata_service.put_revision_meta(db, admin_id, doc.draft_revision_id, {"knowledge_type": "sop"})
    knowledge_service.submit_document(db, admin_id, doc.id)
    knowledge_service.approve_request(db, admin_id, knowledge_service.list_approvals(db, admin_id)[0]["id"])
    sec_info = knowledge_service.get_document_section(db, reader_id, doc.id, 0, exclude_managed=True)

    cust_fx = _setup_customer_with_fact(db, sales, suffix="p3eval")
    cust = cust_fx["customer"]
    fact = cust_fx["fact"]
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-f",
        "tool_call_id": "t-fact",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }
    kn_ev = {
        "claim_id": "c-k",
        "tool_call_id": "t-kn",
        "source": "get_knowledge_section",
        "evidence_ref": sec_info["evidence_ref"],
        "evidence_content_hash": sec_info["content_hash"],
        "audience": "customer_request",
        "authority_level": "policy",
        "freshness": "current",
    }

    sess = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "P3 Eval Copilot", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "slim-p3-eval-run",
            "input": {"customer_id": cust.id, "question": "分析客户"},
            "trigger_type": "user",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["slim_p3_eval_role"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    seq = claim["next_sequence_no"]
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=seq, event_id="p3e-s", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=seq + 1, event_id="p3e-f1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
            WorkerEventInput(sequence_no=seq + 2, event_id="p3e-f2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact", "output": {"evidence_refs": [fact_ev]}}),
            WorkerEventInput(sequence_no=seq + 3, event_id="p3e-k1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"}),
            WorkerEventInput(sequence_no=seq + 4, event_id="p3e-k2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}}),
        ],
    )
    _completed, artifacts = runtime_worker.complete_run(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        runtime_run_id="slim-p3-eval",
        artifacts=[
            ArtifactInput(
                artifact_type="copilot_answer",
                title="P3 Mixed Artifact",
                content={
                    "summary": "客户为发廊客户",
                    "key_findings": [{"text": "适用标准样品政策", "evidence_call_ids": ["t-fact", "t-kn"]}],
                    "risks": [],
                    "recommended_actions": [{"text": "安排寄样", "evidence_call_ids": ["t-fact"]}],
                    "evidence": [fact_ev, kn_ev],
                    "open_questions": [],
                },
                evidence=[fact_ev, kn_ev],
            )
        ],
        steps_used=2,
        prompt_tokens=100,
        completion_tokens=50,
        cost_usd=Decimal("0"),
    )
    assert evaluation_service._copilot_artifact_is_evidence_bound(db, artifacts[0]) is True


def test_slim_visibility_diagnosis_agent_runtime_label_is_copilot_only(db):
    from app.knowledge import visibility_service

    admin = _create_user(db, "slim-p3-vis-admin", "Admin")
    _grant_role(db, admin, "slim_p3_vis_role", ("knowledge:read", "knowledge:admin"))
    db.commit()
    admin_id = {"sub": str(admin.id), "roles": [], "permissions": ["knowledge:read", "knowledge:admin"]}
    report = visibility_service.get_visibility_diagnosis(db, admin_id, target_user_id=admin.id)
    channels = {item["channel"]: item for item in report["channels"]}
    assert channels["agent_runtime"]["label"] == "内置 Agent（订单助手）"
