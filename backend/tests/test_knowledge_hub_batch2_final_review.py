"""Discriminating review-fix tests for Agent Budget (Option A) and Red-Line Payloads."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from app.agent_runtime import (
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
from app.customer import agent_service as customer_agent_service
from app.customer.evidence_contract import fact_evidence_content_hash
from app.customer.models import (
    CustomerAccount,
    CustomerAction,
    CustomerAgentContext,
    CustomerAssignment,
    CustomerFact,
    CustomerOrder,
    CustomerProfileVersion,
    CustomerSourceRecord,
)
from app.invoice import pdf_font as _pdf_font  # noqa: F401
from app.knowledge import catalog, metadata_service, retrieval, router as _knowledge_router, service as knowledge_service  # noqa: F401
from app.mcp import agent_tools as mcp_agent_tools, knowledge_tools as mcp_knowledge_tools
from app.mcp.server import mcp


@pytest.fixture(autouse=True)
def _reset_knowledge_caches():
    retrieval.reset_snapshot_cache()
    catalog.reset_catalog_cache()
    yield
    retrieval.reset_snapshot_cache()
    catalog.reset_catalog_cache()


def _heading(level: int, text_str: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text_str}]}


def _para(text_str: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text_str}]}


def _create_user(db, username: str, real_name: str) -> ArkUser:
    row = ArkUser(username=username, real_name=real_name, password_hash="x", is_active=True)
    db.add(row)
    db.flush()
    return row


def _grant_role(db, user: ArkUser, role_name: str, codes: tuple[str, ...]) -> None:
    role = ArkRole(name=role_name, label=role_name)
    db.add(role)
    db.flush()
    for code in codes:
        perm = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if perm is None:
            perm = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(perm)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=perm.id))
    db.add(ArkUserRole(user_id=user.id, role_id=role.id))
    db.flush()


def _setup_customer_with_dense_data(db, owner: ArkUser, *, suffix: str = "1") -> dict:
    cust = CustomerAccount(
        customer_code=f"C-FINAL-{suffix}",
        display_name=f"Final Review Salon {suffix}",
        canonical_company_name=f"Final Review Salon {suffix} LLC",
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

    sections_payload = {
        sec_name: {
            "summary": f"{sec_name} 客户画像详情与多轮沟通摘要 " + ("细节补充说明；" * 180),
            "tags": [f"tag-{i}-{sec_name}" for i in range(15)],
        }
        for sec_name in (
            "identity", "business_profile", "ownership", "key_contacts", "current_needs",
            "commercial_summary", "preferences", "behavior_patterns", "open_opportunities",
            "risks", "recommended_actions", "recent_changes", "data_quality", "open_questions",
        )
    }
    cpv = CustomerProfileVersion(
        customer_id=cust.id,
        version_no=1,
        profile_schema_version="customer_profile_v1",
        canonicalization_version="jcs_v1",
        input_seq=1,
        profile_json={"identity": {"display_name": cust.display_name}},
        section_hashes={},
        section_data_as_of={},
        evidence_fact_ids=[],
        change_summary={"changes": []},
        compiler_version="test",
        profile_fingerprint=f"{cust.id:064x}",
        data_as_of=datetime(2026, 8, 1),
        compiled_at=datetime(2026, 8, 1),
    )
    db.add(cpv)
    db.flush()
    cust.current_profile_version_id = cpv.id

    db.add(CustomerAgentContext(
        customer_id=cust.id,
        profile_version_id=cpv.id,
        context_schema_version="customer_context_v1",
        context_json=sections_payload,
        max_data_classification="restricted_internal",
        context_hash=f"{cust.id + 50:064x}",
        data_as_of=datetime(2026, 8, 1),
        built_at=datetime(2026, 8, 2),
    ))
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
        source_system="website",
        source_account_key="global",
        authority_level="official_company",
        source_entity_type="company_page",
        external_record_id=f"src-{suffix}",
        external_record_key_hash=f"{900 + int(suffix):064x}",
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="company_page_v1",
        payload_json={"text": "High repeat salon buyer; " * 800},
        content_hash=f"{910 + int(suffix):064x}",
        captured_at=datetime(2026, 8, 1),
        processing_status="processed",
    )
    db.add(src)
    db.flush()

    facts: list[CustomerFact] = []
    for idx in range(55):
        f = CustomerFact(
            customer_id=cust.id,
            subject_type="customer",
            fact_key=f"business.detail_{idx:02d}",
            value_type="string",
            value_json={"value": f"Hair salon detail #{idx:02d} — " + ("高质量高复购客户特征说明。" * 4)},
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
            fact_fingerprint=f"{1000 + idx:064x}",
            observed_at=datetime(2026, 8, 1),
        )
        db.add(f)
        facts.append(f)

    for idx in range(55):
        db.add(CustomerOrder(
            customer_id=cust.id,
            source_system="okki",
            source_account_key="tenant",
            external_order_id=f"ord-{suffix}-{idx:03d}",
            order_no=f"SO-{suffix}-{idx:03d}",
            order_status="confirmed",
            account_date=date(2026, 8, 1),
            currency="USD",
            amount_original=Decimal("1200.00"),
            amount_usd=Decimal("1200.00"),
            is_valid_business_order=True,
            source_record_id=src.id,
            source_hash=f"{2000 + idx:064x}",
            synced_at=datetime(2026, 8, 1),
        ))
        db.add(CustomerAction(
            customer_id=cust.id,
            owner_user_id=owner.id,
            profile_version_id=cpv.id,
            action_type="email",
            thread_group="reorder",
            channel="email",
            priority="high",
            reason=f"客户复购周期接近第 {idx} 轮补货节点，建议核对库存与交期。",
            next_action=f"第 {idx} 轮联系客户确认发块规格与色号。",
            action_date=date(2026, 8, 1),
            status="pending",
            policy_version="daily-test",
            source_type="manual",
            source_event_ids=[],
            feedback_json={},
            action_fingerprint=f"{3000 + idx:064x}",
            evidence_status="valid",
            evidence_fact_ids=[facts[0].id] if facts else [],
            generated_at=datetime(2026, 8, 1),
        ))
    db.flush()
    return {"customer": cust, "source": src, "facts": facts}


def _setup_knowledge_doc(db, admin: ArkUser, reader: ArkUser) -> dict:
    admin_id = {"sub": str(admin.id), "roles": [], "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"]}
    reader_id = {"sub": str(reader.id), "roles": [], "permissions": ["knowledge:read"]}
    lib = knowledge_service.create_library(db, admin_id, name="Review Fix Company KB", category="company", visibility="all_readers")
    doc = knowledge_service.create_document(
        db,
        admin_id,
        lib.id,
        title="发廊复购售后政策",
        content={"type": "doc", "content": [_heading(1, "售后标准"), _para("标准复购客户享受 7 天质保核验支持。")]},
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        doc.draft_revision_id,
        {"knowledge_type": "product", "authority_level": "policy", "sections": [{"section_index": 0, "audience": "customer_request"}]},
    )
    knowledge_service.submit_document(db, admin_id, doc.id)
    knowledge_service.approve_request(db, admin_id, knowledge_service.list_approvals(db, admin_id)[0]["id"])
    db.commit()
    return {"admin_id": admin_id, "reader_id": reader_id, "doc": doc}


def _runtime_settings(secret_prefix: str = "final-review") -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="development",
        AGENT_RUNTIME_ENABLED=True,
        AGENT_RUNTIME_DSH_ENABLED=True,
        AGENT_RUNTIME_COPILOT_ENABLED=True,
        AGENT_RUNTIME_REPURCHASE_ENABLED=True,
        AGENT_RUNTIME_SALES_SHADOW_ENABLED=True,
        AGENT_RUNTIME_WEB_SEARCH_ENABLED=True,
        AGENT_RUNTIME_MAX_ACTIVE_PER_USER=10,
        AGENT_RUNTIME_MAX_STEPS_PER_RUN=20,
        AGENT_RUNTIME_RUN_TIMEOUT_SECONDS=600,
        AGENT_RUNTIME_WORKER_LEASE_SECONDS=180,
        AGENT_RUNTIME_RUN_TOKEN_SECRET=f"{secret_prefix}-run-secret-at-least-32-chars",
        JWT_SECRET_KEY=f"{secret_prefix}-jwt-secret-at-least-32-chars",
        JWT_ALGORITHM="HS256",
        AGENT_RUNTIME_WORKER_RUNTIMES_JSON='{"dsh-worker-final":["dsh"]}',
    )


def _seed_presets(db) -> AiProvider:
    provider = AiProvider(
        name="final-review-provider",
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


def _realistic_12kb_escaped_tool_output() -> str:
    payload = {
        "ok": True,
        "data": {
            "count": 12,
            "items": [
                {
                    "document_id": 100 + idx,
                    "title": f"外贸发制品\"红线\"与报价规范 #{idx:02d}",
                    "snippet": f"条款 {idx}：严禁未经总监\"书面签批\"口头承诺免运费退货。\n第二行：核对开箱视频与批次。\n",
                    "nested": {"market": "eu_us", "notes": ["line \"A\"\nline \"B\"", "C" * 340]},
                    "evidence_ref": f"knowledge:{100 + idx}:200:0",
                }
                for idx in range(12)
            ],
            "redlines": [
                {
                    "evidence_ref": f"knowledge:{100 + idx}:200:0",
                    "title": f"红线规则 \"{idx}\"",
                    "section_text": f"禁止条款 \"{idx}\"：\n" + ("严禁擅自承诺\"免运费退换货\"或低于底线报价。\n" * 16),
                    "section_text_truncated": False,
                }
                for idx in range(3)
            ],
        },
    }
    raw = json.dumps(payload, ensure_ascii=False)
    # Pad inside nested JSON string with realistic escaped quotes + newlines up to ~11,950 B
    pad_target = 11_950 - len(raw.encode("utf-8"))
    assert pad_target > 0
    unit = '说明"引用"\n'
    unit_b = len(json.dumps(unit, ensure_ascii=False).encode("utf-8")) - 2
    payload["data"]["items"][0]["nested"]["notes"][1] += unit * (pad_target // unit_b)
    raw = json.dumps(payload, ensure_ascii=False)
    assert 11_700 <= len(raw.encode("utf-8")) <= 12_000
    # When embedded inside a JSON tool message, escaping quotes/newlines adds ~8-10%
    escaped_len = len(json.dumps({"role": "tool", "tool_call_id": "call_1", "content": raw}, ensure_ascii=False).encode("utf-8"))
    assert escaped_len > 12_400
    return raw


def test_p1_item1_run_identity_12kb_customer_tool_cap_lookahead_degradation_and_escaped_json_runs(
    db, monkeypatch,
):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(knowledge_service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    settings = _runtime_settings("p1-i1")
    monkeypatch.setattr(runtime_service, "get_settings", lambda: settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    admin = _create_user(db, "p1-i1-admin", "Admin")
    sales = _create_user(db, "p1-i1-sales", "Sales")
    _grant_role(db, sales, "p1_i1_sales_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    kn = _setup_knowledge_doc(db, admin, sales)
    cust_fx = _setup_customer_with_dense_data(db, sales, suffix="1")
    cust = cust_fx["customer"]
    fact = cust_fx["facts"][0]
    src = cust_fx["source"]
    _seed_presets(db)
    db.commit()

    # 1. Non-run caller retains current caps (limit=50, 64 KiB / 32 KiB / 16 KiB)
    non_run_user = {"sub": str(sales.id), "roles": [], "permissions": ["customer:read"]}
    human_facts = customer_agent_service.get_customer_facts(db, user=non_run_user, customer_id=cust.id)
    assert len(human_facts["items"]) == 50
    assert len(customer_agent_service.serialize_envelope(human_facts)) > 12_000
    human_profile = customer_agent_service.get_customer_profile(db, user=non_run_user, customer_id=cust.id)
    assert len(customer_agent_service.serialize_envelope(human_profile)) > 12_000

    # 2. Agent Run caller through MCP customer tools uses default limit=20 and 12,000 B serialized cap
    class _CaptureMcp:
        def __init__(self):
            self.tools = {}

        def tool(self, *, name, **_kwargs):
            def _reg(fn):
                self.tools[name] = fn
                return fn
            return _reg

    cap_mcp = _CaptureMcp()
    mcp_agent_tools.register_agent_tools(cap_mcp)

    @contextmanager
    def _test_session():
        yield db

    monkeypatch.setattr(mcp_agent_tools, "_read_session", _test_session)

    sess_tools = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "P1-Tools", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
    )
    run_tools = runtime_service.create_run(
        db,
        sess_tools.id,
        {
            "idempotency_key": "p1-i1-tools",
            "input": {"customer_id": cust.id, "question": "Check customer"},
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["p1_i1_sales_role"],
    )
    db.commit()
    claim_tools = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run_tools.id,
        worker_id="dsh-worker-final",
        lease_token=claim_tools["lease_token"],
        events=[WorkerEventInput(sequence_no=claim_tools["next_sequence_no"], event_id="p1-tools-start", event_type="run.started", actor_type="runtime", payload={})],
    )
    ctx = SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(
        headers={"authorization": f"Bearer {claim_tools['run_token']}"},
    )))

    raw_facts = asyncio.run(cap_mcp.tools["get_customer_facts"](
        mcp_agent_tools.CustomerFactsInput(customer_id=cust.id), ctx,
    ))
    assert len(raw_facts.encode("utf-8")) <= 12_000
    facts_env = json.loads(raw_facts)
    assert facts_env["ok"] is True
    facts_data = facts_env["data"]
    assert len(facts_data["items"]) <= 20
    assert facts_data["truncated"] is True
    assert facts_data["has_more"] is True
    assert facts_data["cursor"]
    assert facts_data.get("next_page_hint")

    raw_orders = asyncio.run(cap_mcp.tools["get_customer_orders"](
        mcp_agent_tools.CustomerOrdersInput(customer_id=cust.id), ctx,
    ))
    assert len(raw_orders.encode("utf-8")) <= 12_000
    orders_data = json.loads(raw_orders)["data"]
    assert len(orders_data["items"]) <= 20
    assert orders_data["truncated"] is True
    assert orders_data["has_more"] is True

    assert mcp_agent_tools.CustomerActionsInput(customer_id=cust.id).limit == 20

    raw_evidence = asyncio.run(cap_mcp.tools["get_customer_evidence"](
        mcp_agent_tools.CustomerEvidenceInput(
            customer_id=cust.id,
            fact_ids=[f.id for f in cust_fx["facts"][:50]],
        ),
        ctx,
    ))
    assert len(raw_evidence.encode("utf-8")) <= 12_000
    ev_data = json.loads(raw_evidence)["data"]
    assert len(ev_data["items"]) <= 20
    assert ev_data["truncated"] is True
    assert ev_data["has_more"] is True

    raw_profile = asyncio.run(cap_mcp.tools["get_customer_profile"](
        mcp_agent_tools.CustomerProfileInput(customer_id=cust.id), ctx,
    ))
    assert len(raw_profile.encode("utf-8")) <= 12_000
    assert json.loads(raw_profile)["data"]["truncated"] is True

    raw_src = asyncio.run(cap_mcp.tools["get_customer_source_chunks"](
        mcp_agent_tools.CustomerSourceChunksInput(customer_id=cust.id, source_record_id=src.id, max_chars=12_000), ctx,
    ))
    assert len(raw_src.encode("utf-8")) <= 12_000

    # 3. Full multi-step runs with realistic JSON-escaped 12 KB outputs + DSH prompt envelope
    tools_by_name = _real_dsh_tools()
    realistic_kn_output = _realistic_12kb_escaped_tool_output()
    sec_info = knowledge_service.get_document_section(db, kn["reader_id"], kn["doc"].id, 0, exclude_managed=True)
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

    for profile_key, artifact_type, exp_steps, exp_output in (
        ("repurchase_risk_analyst", "repurchase_action_card", 4, 2500),
        ("customer_order_copilot", "copilot_answer", 6, 4000),
    ):
        db.query(AiCallLog).delete()
        db.commit()
        profile = runtime_service.get_active_profile(db, profile_key)
        eff_tools = [tools_by_name[name] for name in (profile.tool_allowlist or [])]
        sess = runtime_service.create_session(
            db,
            {"profile_key": profile_key, "title": f"Escaped-{profile_key}", "context_type": "customer", "context_id": str(cust.id)},
            user_id=sales.id,
            system_initiated=True,
        )
        run = runtime_service.create_run(
            db,
            sess.id,
            {
                "idempotency_key": f"p1-i1-escaped-{profile_key}",
                "input": {"customer_id": cust.id, "question": "结合客户事实与企业知识给出完整分析。"},
                "trigger_type": "schedule" if profile_key == "repurchase_risk_analyst" else "user",
                "business_ref_type": "customer",
                "business_ref_id": str(cust.id),
            },
            user_id=sales.id,
            permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
            roles=["p1_i1_sales_role"],
            system_initiated=profile_key == "repurchase_risk_analyst",
        )
        db.commit()
        claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
        seq = claim["next_sequence_no"]
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-final",
            lease_token=claim["lease_token"],
            events=[
                WorkerEventInput(sequence_no=seq, event_id=f"{profile_key}-start", event_type="run.started", actor_type="runtime", payload={}),
                WorkerEventInput(sequence_no=seq + 1, event_id=f"{profile_key}-f1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
                WorkerEventInput(sequence_no=seq + 2, event_id=f"{profile_key}-f2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact", "output": {"evidence_refs": [fact_ev]}}),
                WorkerEventInput(sequence_no=seq + 3, event_id=f"{profile_key}-k1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"}),
                WorkerEventInput(sequence_no=seq + 4, event_id=f"{profile_key}-k2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}}),
            ],
        )

        step_holder = {"prompt": 0, "comp": 0, "body": None}

        class _StepResp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def raise_for_status(self):
                return None

            def iter_lines(self):
                for chunk in (
                    {"id": "p1-step", "choices": [{"delta": {"content": "{}"}, "finish_reason": "stop"}]},
                    {"id": "p1-step", "choices": [], "usage": {
                        "prompt_tokens": step_holder["prompt"],
                        "completion_tokens": step_holder["comp"],
                        "total_tokens": step_holder["prompt"] + step_holder["comp"],
                    }},
                ):
                    yield f"data: {json.dumps(chunk)}"
                    yield ""
                yield "data: [DONE]"
                yield ""

        class _StepClient:
            def __init__(self, **_kw):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def stream(self, *_a, **kw):
                step_holder["body"] = kw.get("json")
                return _StepResp()

        monkeypatch.setattr(agent_service.httpx, "Client", _StepClient)
        claims = decode_run_token(claim["run_token"])
        dsh_envelope = {
            "task_input": {"customer_id": cust.id, "question": "结合客户事实与企业知识给出完整分析。"},
            "business_ref": {"type": "customer", "id": str(cust.id)},
            "required_output_schema": profile.output_schema,
        }
        messages = [{
            "role": "user",
            "content": "完成下面的方舟业务任务。最终只输出一个符合 required_output_schema 的 JSON 对象。\n"
            + json.dumps(dsh_envelope, ensure_ascii=False, default=str),
        }]

        for step in range(1, exp_steps + 1):
            est_bytes = agent_service._estimate_prompt_bytes(
                [{"role": "system", "content": profile.system_prompt}, *messages],
                eff_tools if step < exp_steps else [],
            )
            step_holder["prompt"] = (est_bytes + 2) // 3
            step_holder["comp"] = 350 if step < exp_steps else exp_output
            stream, _ = agent_service.prepare_agent_chat(
                db, claims=claims, messages=messages, tools=eff_tools, tool_choice="auto",
            )
            b"".join(stream)
            if step < exp_steps:
                assert "tools" in step_holder["body"]
                call_id = f"call_{step}"
                tool_name = "mcp__ark__get_customer_facts" if step == 1 else "mcp__ark__search_knowledge"
                tool_content = raw_facts if step == 1 else realistic_kn_output
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": call_id, "type": "function", "function": {"name": tool_name, "arguments": "{}"}}],
                })
                messages.append({"role": "tool", "tool_call_id": call_id, "content": tool_content})
            else:
                assert "tools" not in step_holder["body"]

        db_run = db.get(runtime_models.AgentRun, run.id)
        content = (
            {
                "action_reason": "发廊复购潜力高",
                "suggested_next_action": "联系客户安排补货",
                "suggested_message": "Hi, checking on your next restock.",
                "evidence": [fact_ev, kn_ev],
            }
            if artifact_type == "repurchase_action_card"
            else {
                "summary": "发廊客户符合政策支持条件",
                "key_findings": [{"text": "客户属于发廊行业", "evidence_call_ids": ["t-fact", "t-kn"]}],
                "risks": [],
                "recommended_actions": [{"text": "按标准政策跟进", "evidence_call_ids": ["t-fact"]}],
                "evidence": [fact_ev, kn_ev],
                "open_questions": [],
            }
        )
        completed, artifacts = runtime_worker.complete_run(
            db,
            run.id,
            worker_id="dsh-worker-final",
            lease_token=claim["lease_token"],
            runtime_run_id=f"final-{profile_key}",
            artifacts=[ArtifactInput(artifact_type=artifact_type, title=profile_key, content=content, evidence=[fact_ev, kn_ev])],
            steps_used=exp_steps,
            prompt_tokens=db_run.prompt_tokens,
            completion_tokens=db_run.completion_tokens,
            cost_usd=Decimal("0"),
        )
        assert completed.status == "completed"
        assert len(artifacts) == 1 and artifacts[0].validation_status == "valid"

    # 4. Lookahead admission, conclusion degradation, and no-evidence early abort
    rep_profile = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    rep_tools = [tools_by_name[name] for name in (rep_profile.tool_allowlist or [])]
    rep_cap = int(rep_profile.limits_json["max_total_tokens"])
    rep_output = int(rep_profile.limits_json["max_output_tokens"])

    def _new_rep_run(key: str, *, with_fact_evidence: bool):
        db.query(AiCallLog).delete()
        db.commit()
        s = runtime_service.create_session(
            db, {"profile_key": "repurchase_risk_analyst", "title": key, "context_type": "customer", "context_id": str(cust.id)},
            user_id=sales.id, system_initiated=True,
        )
        r = runtime_service.create_run(
            db, s.id,
            {"idempotency_key": key, "input": {"customer_id": cust.id}, "trigger_type": "schedule", "business_ref_type": "customer", "business_ref_id": str(cust.id)},
            user_id=sales.id, permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"], roles=["p1_i1_sales_role"], system_initiated=True,
        )
        db.commit()
        cl = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
        ev_list = [WorkerEventInput(sequence_no=cl["next_sequence_no"], event_id=f"{key}-s", event_type="run.started", actor_type="runtime", payload={})]
        if with_fact_evidence:
            ev_list.extend([
                WorkerEventInput(sequence_no=cl["next_sequence_no"] + 1, event_id=f"{key}-f1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
                WorkerEventInput(sequence_no=cl["next_sequence_no"] + 2, event_id=f"{key}-f2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact", "output": {"evidence_refs": [fact_ev]}}),
            ])
        runtime_worker.append_worker_events(db, r.id, worker_id="dsh-worker-final", lease_token=cl["lease_token"], events=ev_list)
        return db.get(runtime_models.AgentRun, r.id), cl

    base_msgs = [
        {"role": "user", "content": "分析客户复购"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t-fact", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t-fact", "content": raw_facts},
    ]
    est_tools_bytes = agent_service._estimate_prompt_bytes([{"role": "system", "content": rep_profile.system_prompt}, *base_msgs], rep_tools)
    est_final_bytes = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": rep_profile.system_prompt}, *base_msgs, {"role": "user", "content": agent_service._FINAL_STEP_INSTRUCTION}], [],
    )

    captured_bodies: list[dict] = []

    class _SimpleResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield f"data: {json.dumps({'id': 'x', 'choices': [{'delta': {'content': '{}'}, 'finish_reason': 'stop'}]})}"
            yield ""
            yield f"data: {json.dumps({'id': 'x', 'choices': [], 'usage': {'prompt_tokens': 100, 'completion_tokens': 50, 'total_tokens': 150}})}"
            yield ""
            yield "data: [DONE]"
            yield ""

    class _SimpleClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            captured_bodies.append(kw.get("json"))
            return _SimpleResp()

    monkeypatch.setattr(agent_service.httpx, "Client", _SimpleClient)

    # 4a. Lookahead admission: enough for current tool step + O, NOT enough for lookahead next conclusion -> switches to conclusion now
    run_la, claim_la = _new_rep_run("p1-lookahead", with_fact_evidence=True)
    run_la.prompt_tokens = rep_cap - (est_tools_bytes + rep_output + 1_000)
    db.commit()
    s_la, _ = agent_service.prepare_agent_chat(db, claims=decode_run_token(claim_la["run_token"]), messages=base_msgs, tools=rep_tools, tool_choice="auto")
    b"".join(s_la)
    assert "tools" not in captured_bodies[-1]
    assert captured_bodies[-1]["max_tokens"] == rep_output

    # 4b. Conclusion degrades down to floor (800 <= available - est_final < 2500 -> max_tokens = 1200)
    run_deg, claim_deg = _new_rep_run("p1-degrade", with_fact_evidence=True)
    run_deg.prompt_tokens = rep_cap - (est_final_bytes + 1_200)
    db.commit()
    s_deg, _ = agent_service.prepare_agent_chat(db, claims=decode_run_token(claim_deg["run_token"]), messages=base_msgs, tools=rep_tools, tool_choice="auto")
    b"".join(s_deg)
    assert "tools" not in captured_bodies[-1]
    assert captured_bodies[-1]["max_tokens"] == 1_200

    # 4c. Below 800-token floor raises ConflictError
    run_floor, claim_floor = _new_rep_run("p1-floor", with_fact_evidence=True)
    run_floor.prompt_tokens = rep_cap - (est_final_bytes + 799)
    db.commit()
    with pytest.raises(ConflictError, match="Token 预算已用尽"):
        agent_service.prepare_agent_chat(db, claims=decode_run_token(claim_floor["run_token"]), messages=base_msgs, tools=rep_tools, tool_choice="auto")

    # 4d. Early abort if budget forces conclusion before any successful evidence-producing tool call
    calls_before = len(captured_bodies)
    run_noev, claim_noev = _new_rep_run("p1-no-ev", with_fact_evidence=False)
    noev_msgs = [{"role": "user", "content": "分析客户复购"}]
    est_noev_final = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": rep_profile.system_prompt}, *noev_msgs, {"role": "user", "content": agent_service._FINAL_STEP_INSTRUCTION}], [],
    )
    run_noev.prompt_tokens = rep_cap - (est_noev_final + rep_output + 500)
    db.commit()
    with pytest.raises(ConflictError, match="Token 预算已用尽"):
        agent_service.prepare_agent_chat(db, claims=decode_run_token(claim_noev["run_token"]), messages=noev_msgs, tools=rep_tools, tool_choice="auto")
    assert len(captured_bodies) == calls_before


def test_p2_item2_shrink_order_drops_tail_regulars_to_3_before_cutting_top3_redlines():
    # Reviewer-reproduced case: 3 red lines * 2,400 B + 8 regular items (30-char titles)
    rl_text = ("严禁未经总监书面签批口头承诺免运费退货或低于底线报价。" * 45).encode("utf-8")[:2400].decode("utf-8", errors="ignore")
    while len(rl_text.encode("utf-8")) < 2380:
        rl_text += "严"
    assert 2380 <= len(rl_text.encode("utf-8")) <= 2400

    redlines = []
    items = []
    evidence_refs = []
    for i in range(3):
        ref = f"knowledge:{10 + i}:{20 + i}:0"
        rl_entry = {
            "library_id": 1,
            "library_name": "外贸业务知识库",
            "library_category": "company",
            "document_id": 10 + i,
            "revision_id": 20 + i,
            "version_no": 1,
            "section_index": 0,
            "chunk_no": 0,
            "content_hash": f"{i:064x}",
            "heading_path": [f"禁止条款 {i}"],
            "title": f"外贸核心红线规范文档第{i}篇标题满三十个汉字说明"[:30],
            "section_title": f"禁止条款 {i}",
            "snippet": rl_text[:200],
            "section_text": rl_text,
            "score": 10.0 - i,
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
            "evidence_ref": ref, "content_hash": rl_entry["content_hash"],
            "evidence_content_hash": rl_entry["content_hash"], "audience": "redline",
            "authority_level": "policy", "freshness": "current",
        })

    reg_title = "常规售后与客户跟进标准作业指导书文档标题三十字示例"[:30]
    reg_snip = "收到客户退货或售后诉求后须核验签收时间、开箱视频与产品批次编码。" * 3
    for j in range(8):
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
            "title": reg_title,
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
            "evidence_ref": ref, "content_hash": f"{100 + j:064x}",
            "evidence_content_hash": f"{100 + j:064x}", "audience": "internal",
            "authority_level": "sop", "freshness": "current",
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
    assert len(kept_regs) == 3
    assert len(data["redlines"]) == 3
    for rl in data["redlines"]:
        assert len(rl["section_text"].encode("utf-8")) >= 2_000


def test_p2_item3_all_redline_hits_emoji_256char_titles_degrade_and_record_omitted_redline_refs(
    db, monkeypatch,
):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(knowledge_service, "beijing_today", lambda: date(2026, 12, 15))

    admin = _create_user(db, "p2-i3-admin", "管理员")
    reader = _create_user(db, "p2-i3-reader", "读者")
    db.commit()
    admin_id = {"sub": str(admin.id), "roles": [], "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"]}
    reader_id = {"sub": str(reader.id), "roles": [], "permissions": ["knowledge:read"]}
    lib = knowledge_service.create_library(db, admin_id, name="P2 Item3 Emoji Redlines", category="company", visibility="all_readers")

    emoji_title_prefix = "🚨🛑⚠️🔥" * 30
    emoji_body = "🚨严禁未经总监签批承诺免运费退货或绕过质检流程！⚠️🔥" * 40
    expected_refs: set[str] = set()
    for idx in range(23):
        title = f"{emoji_title_prefix}红线规范{idx:02d}"[:256]
        doc = knowledge_service.create_document(
            db,
            admin_id,
            lib.id,
            title=title,
            content={
                "type": "doc",
                "content": [_heading(1, f"🚨禁止条款{idx:02d}"), _para(f"P2EmojiHitToken {idx:02d} {emoji_body}")],
            },
        )
        metadata_service.put_revision_meta(
            db,
            admin_id,
            doc.draft_revision_id,
            {"knowledge_type": "sop", "sections": [{"section_index": 0, "audience": "redline"}]},
        )
        knowledge_service.submit_document(db, admin_id, doc.id)
        knowledge_service.approve_request(db, admin_id, knowledge_service.list_approvals(db, admin_id)[0]["id"])
        expected_refs.add(f"knowledge:{doc.id}:{doc.published_revision_id}:0")
    db.commit()

    raw = mcp_knowledge_tools._search(db, reader_id, "P2EmojiHitToken", limit=20)
    assert len(raw.encode("utf-8")) <= 12_000
    data = json.loads(raw)["data"]

    present_refs = [rl["evidence_ref"] for rl in data["redlines"]]
    omitted_refs = data.get("omitted_redline_refs")
    assert isinstance(omitted_refs, list) and len(omitted_refs) > 0
    assert data.get("omitted_redlines") == len(omitted_refs)
    assert set(present_refs).isdisjoint(set(omitted_refs))
    assert set(present_refs) | set(omitted_refs) == expected_refs
    assert len(present_refs) + len(omitted_refs) == 23

    # Top 3 retain section_text; surplus entries degrade to {evidence_ref}-only before omission
    for rl in data["redlines"][:3]:
        assert rl.get("section_text") and len(rl["section_text"].encode("utf-8")) >= 300
    for rl in data["redlines"][3:]:
        assert set(rl.keys()) == {"evidence_ref"} or set(rl.keys()) <= {"evidence_ref", "title", "snippet", "section_text_truncated"}
    assert any(set(rl.keys()) == {"evidence_ref"} for rl in data["redlines"][3:])

    # Medium surplus case: degrading tail redlines to {evidence_ref} avoids omission
    med_rls = [
        {
            "evidence_ref": f"knowledge:{2000 + i}:{3000 + i}:0",
            "title": f"{emoji_title_prefix}中等数量红线{i:02d}"[:256],
            "snippet": f"🚨规则{i:02d} {emoji_body}"[:220],
            "section_text": emoji_body[:500] if i < 3 else "",
            "audience": "redline",
            "is_redline_companion": True,
        }
        for i in range(14)
    ]
    med_items = [
        {
            "document_id": 2000 + i, "revision_id": 3000 + i, "version_no": 1,
            "library_id": 1, "section_index": 0, "audience": "redline",
            "is_redline_companion": True, "evidence_ref": med_rls[i]["evidence_ref"],
        }
        for i in range(14)
    ]
    # Under the corrected shrink order (degrade 4+ before cutting top-3), 14 item stubs + outer JSON take ~3,210 B,
    # so 60% redline budget + non-redline stubs require max_bytes >= 8,000 to keep all 14 without omission (raw ~26.6 KB).
    med_fitted = knowledge_service.fit_agent_knowledge_payload(
        {"count": 14, "items": med_items, "redlines": med_rls, "evidence_refs": []},
        max_bytes=8_000,
    )
    assert len(json.dumps(med_fitted, ensure_ascii=False).encode("utf-8")) <= 8_000
    assert not med_fitted.get("omitted_redlines")
    assert not med_fitted.get("omitted_redline_refs")
    assert len(med_fitted["redlines"]) == 14
    assert any(set(rl.keys()) == {"evidence_ref"} for rl in med_fitted["redlines"][3:])

    # Omitted redline ref remains directly retrievable via get_knowledge_section
    doc_id, rev_id, sec_idx = (int(part) for part in omitted_refs[0].split(":")[1:])
    sec_raw = mcp_knowledge_tools._get_section(db, reader_id, doc_id, sec_idx, revision_id=rev_id)
    assert len(sec_raw.encode("utf-8")) <= 12_000
    sec_data = json.loads(sec_raw)["data"]
    assert sec_data["section"]["evidence_ref"] == omitted_refs[0]
    assert "P2EmojiHitToken" in sec_data["section"]["section_text"]


def test_p3_item4_conclusion_instruction_is_profile_aware(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    settings = _runtime_settings("p3-i4")
    monkeypatch.setattr(runtime_service, "get_settings", lambda: settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    sales = _create_user(db, "p3-i4-sales", "Sales")
    _grant_role(db, sales, "p3_i4_sales_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust_fx = _setup_customer_with_dense_data(db, sales, suffix="4")
    cust = cust_fx["customer"]
    _seed_presets(db)
    db.commit()

    tools_by_name = _real_dsh_tools()
    captured = {"body": None}

    class _CapResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield 'data: {"id":"p3-i4","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"p3-i4","choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}'
            yield "data: [DONE]"

    class _CapClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            captured["body"] = kw.get("json")
            return _CapResp()

    monkeypatch.setattr(agent_service.httpx, "Client", _CapClient)

    # 1. Customer profiles still receive fact:* instruction on final step
    for pkey in ("customer_order_copilot", "repurchase_risk_analyst"):
        prof = runtime_service.get_active_profile(db, pkey)
        eff_tools = [tools_by_name[n] for n in (prof.tool_allowlist or [])]
        sess = runtime_service.create_session(
            db,
            {"profile_key": pkey, "title": f"I4-{pkey}", "context_type": "customer", "context_id": str(cust.id)},
            user_id=sales.id,
            system_initiated=True,
        )
        run = runtime_service.create_run(
            db,
            sess.id,
            {
                "idempotency_key": f"p3-i4-{pkey}",
                "input": {"customer_id": cust.id, "question": "分析客户"},
                "trigger_type": "schedule" if pkey == "repurchase_risk_analyst" else "user",
                "business_ref_type": "customer",
                "business_ref_id": str(cust.id),
            },
            user_id=sales.id,
            permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
            roles=["p3_i4_sales_role"],
            system_initiated=pkey == "repurchase_risk_analyst",
        )
        db.commit()
        claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
        seq = claim["next_sequence_no"]
        max_steps = int(prof.limits_json["max_steps"])
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-final",
            lease_token=claim["lease_token"],
            events=[
                WorkerEventInput(
                    sequence_no=seq,
                    event_id=f"i4-{pkey}-start",
                    event_type="run.started",
                    actor_type="runtime",
                    payload={},
                ),
                *[
                    WorkerEventInput(
                        sequence_no=seq + 1 + i,
                        event_id=f"i4-{pkey}-{i}",
                        event_type="model.requested",
                        actor_type="model",
                        payload={"step": i + 1},
                    )
                    for i in range(max_steps)
                ],
            ],
        )
        stream, _ = agent_service.prepare_agent_chat(
            db,
            claims=decode_run_token(claim["run_token"]),
            messages=[{"role": "user", "content": "分析客户"}],
            tools=eff_tools,
            tool_choice="auto",
        )
        b"".join(stream)
        injected = captured["body"]["messages"][-1]["content"]
        assert "fact:*" in injected
        assert "tools" not in captured["body"]
        runtime_worker.fail_run(db, run.id, worker_id="dsh-worker-final", lease_token=claim["lease_token"], error_code="TEST_DONE", error_message="done", ambiguous=False)
        db.commit()

    # 2. sales_discovery_shadow receives web-evidence instruction WITHOUT fact:* on budget lookahead final step
    shadow_prof = runtime_service.get_active_profile(db, "sales_discovery_shadow")
    shadow_tools = [tools_by_name[n] for n in (shadow_prof.tool_allowlist or [])]
    shadow_sess = runtime_service.create_session(
        db,
        {"profile_key": "sales_discovery_shadow", "title": "I4-shadow", "context_type": "sales_shadow", "context_id": "job-1"},
        user_id=sales.id,
        system_initiated=True,
    )
    shadow_run = runtime_service.create_run(
        db,
        shadow_sess.id,
        {
            "idempotency_key": "p3-i4-shadow",
            "input": {"job_id": 1, "query": "human hair wholesale UK"},
            "trigger_type": "shadow",
            "business_ref_type": "sales_shadow",
            "business_ref_id": "job-1",
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["p3_i4_sales_role"],
        system_initiated=True,
    )
    db.commit()
    shadow_claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        shadow_run.id,
        worker_id="dsh-worker-final",
        lease_token=shadow_claim["lease_token"],
        events=[WorkerEventInput(sequence_no=shadow_claim["next_sequence_no"], event_id="i4-shadow-start", event_type="run.started", actor_type="runtime", payload={})],
    )
    web_msgs = [
        {"role": "user", "content": "搜索潜在客户"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "web_1", "type": "function", "function": {"name": "mcp__ark__fetch_public_page", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "web_1", "content": json.dumps({"ok": True, "data": {"url": "https://example.co.uk", "text": "Wholesale human hair supplier"}})},
    ]
    est_web_final = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": shadow_prof.system_prompt}, *web_msgs, {"role": "user", "content": agent_service._WEB_EVIDENCE_FINAL_STEP_INSTRUCTION}],
        [],
    )
    shadow_run_row = db.get(runtime_models.AgentRun, shadow_run.id)
    shadow_cap = int(shadow_prof.limits_json["max_total_tokens"])
    shadow_out = int(shadow_prof.limits_json["max_output_tokens"])
    shadow_run_row.prompt_tokens = shadow_cap - (est_web_final + shadow_out + 100)
    db.commit()
    stream, _ = agent_service.prepare_agent_chat(
        db,
        claims=decode_run_token(shadow_claim["run_token"]),
        messages=web_msgs,
        tools=shadow_tools,
        tool_choice="auto",
    )
    b"".join(stream)
    shadow_injected = captured["body"]["messages"][-1]["content"]
    assert "fact:" not in shadow_injected
    assert "source_url" in shadow_injected
    assert "required_output_schema" in shadow_injected
    assert "tools" not in captured["body"]
    runtime_worker.fail_run(db, shadow_run.id, worker_id="dsh-worker-final", lease_token=shadow_claim["lease_token"], error_code="TEST_DONE", error_message="done", ambiguous=False)
    db.commit()

    # 3. Per-profile limits_json.final_step_instruction override is honored verbatim
    custom_instruction = "CUSTOM_OVERRIDE: emit only verified supplier URLs matching required_output_schema."
    shadow_prof.status = "inactive"
    custom_prof = runtime_models.AgentProfile(
        profile_key="sales_discovery_shadow",
        version=99,
        name="Custom Final Instruction",
        description="override test",
        runtime="dsh",
        mode="shadow",
        model_preset="agent_runtime_sales_shadow",
        system_prompt="sys",
        prompt_hash="custom-hash",
        skill_manifest=[],
        tool_allowlist=["search_web", "fetch_public_page"],
        limits_json={
            "max_steps": 1,
            "timeout_seconds": 120,
            "max_output_tokens": 1200,
            "max_total_tokens": 30000,
            "final_step_instruction": custom_instruction,
        },
        policy_json={"read_only": True, "shadow_only": True, "evidence_required": True, "artifact_type": "sales_discovery_shadow_result"},
        output_schema=shadow_prof.output_schema,
        status="active",
    )
    db.add(custom_prof)
    db.flush()
    custom_sess = runtime_service.create_session(
        db,
        {"profile_key": "sales_discovery_shadow", "title": "Custom Override", "context_type": "sales_shadow", "context_id": "custom-1"},
        user_id=sales.id,
        system_initiated=True,
    )
    custom_run = runtime_service.create_run(
        db,
        custom_sess.id,
        {
            "idempotency_key": "p3-i4-custom",
            "input": {"query": "override"},
            "trigger_type": "shadow",
            "business_ref_type": "sales_shadow",
            "business_ref_id": "custom-1",
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["p3_i4_sales_role"],
        system_initiated=True,
    )
    db.commit()
    custom_claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        custom_run.id,
        worker_id="dsh-worker-final",
        lease_token=custom_claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=custom_claim["next_sequence_no"], event_id="i4-custom-start", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=custom_claim["next_sequence_no"] + 1, event_id="i4-custom-m1", event_type="model.requested", actor_type="model", payload={"step": 1}),
        ],
    )
    stream, _ = agent_service.prepare_agent_chat(
        db,
        claims=decode_run_token(custom_claim["run_token"]),
        messages=[{"role": "user", "content": "override run"}],
        tools=shadow_tools,
        tool_choice="auto",
    )
    b"".join(stream)
    assert captured["body"]["messages"][-1]["content"] == custom_instruction
    assert "tools" not in captured["body"]


def test_p3_item5_upstream_error_on_last_step_allows_retry_conclusion(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))
    settings = _runtime_settings("p3-i5")
    monkeypatch.setattr(runtime_service, "get_settings", lambda: settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    sales = _create_user(db, "p3-i5-sales", "Sales")
    _grant_role(db, sales, "p3_i5_sales_role", ("agent_runtime:invoke", "customer:read", "knowledge:read"))
    cust_fx = _setup_customer_with_dense_data(db, sales, suffix="5")
    cust = cust_fx["customer"]
    fact = cust_fx["facts"][0]
    _seed_presets(db)
    db.commit()

    rep_prof = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    tools_by_name = _real_dsh_tools()
    rep_tools = [tools_by_name[n] for n in (rep_prof.tool_allowlist or [])]
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-i5",
        "tool_call_id": "t-fact-i5",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }

    sess = runtime_service.create_session(
        db,
        {"profile_key": "repurchase_risk_analyst", "title": "P3 Item5 Retry", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales.id,
        system_initiated=True,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "p3-i5-run",
            "input": {"customer_id": cust.id, "question": "分析客户复购"},
            "trigger_type": "schedule",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["p3_i5_sales_role"],
        system_initiated=True,
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final", runtimes=["dsh"])
    seq = claim["next_sequence_no"]
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final",
        lease_token=claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=seq, event_id="i5-start", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=seq + 1, event_id="i5-t1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact-i5", "tool_name": "get_customer_facts"}),
            WorkerEventInput(sequence_no=seq + 2, event_id="i5-t2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact-i5", "output": {"evidence_refs": [fact_ev]}}),
        ],
    )
    seq += 3

    mode_holder = {"mode": "ok", "body": None}

    class _MockResp:
        def __init__(self, mode: str):
            self.mode = mode

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            if self.mode == "http_429":
                req = agent_service.httpx.Request("POST", "https://models.example/v1/chat/completions")
                resp = agent_service.httpx.Response(429, request=req)
                raise agent_service.httpx.HTTPStatusError("upstream 429", request=req, response=resp)

        def iter_lines(self):
            yield 'data: {"id":"i5","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"i5","choices":[],"usage":{"prompt_tokens":300,"completion_tokens":80,"total_tokens":380}}'
            yield "data: [DONE]"

    class _MockClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            mode_holder["body"] = kw.get("json")
            if mode_holder["mode"] == "connect_err":
                raise agent_service.httpx.ConnectError("connection reset")
            return _MockResp(mode_holder["mode"])

    monkeypatch.setattr(agent_service.httpx, "Client", _MockClient)
    claims = decode_run_token(claim["run_token"])
    msgs = [{"role": "user", "content": "分析客户复购风险"}]

    # Execute steps 1..3 successfully
    for step in range(1, 4):
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-final",
            lease_token=claim["lease_token"],
            events=[WorkerEventInput(sequence_no=seq, event_id=f"i5-m{step}", event_type="model.requested", actor_type="model", payload={"step": step})],
        )
        seq += 1
        stream, _ = agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=rep_tools, tool_choice="auto",
        )
        b"".join(stream)
        assert "tools" in mode_holder["body"]
        msgs.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{step}", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{step}", "content": json.dumps({"ok": True, "data": {"items": [{"fact_id": fact.id}]}})})

    # Step 4 (last step) fails first with HTTP 429, then ConnectError; tokens must be released & steps not inflated
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=seq, event_id="i5-m4", event_type="model.requested", actor_type="model", payload={"step": 4})],
    )
    seq += 1
    db_run = db.get(runtime_models.AgentRun, run.id)
    tokens_after_step3 = (db_run.prompt_tokens, db_run.completion_tokens)

    for fail_mode, expected_code in (("http_429", "UPSTREAM_HTTP_ERROR"), ("connect_err", "UPSTREAM_REQUEST_FAILED")):
        mode_holder["mode"] = fail_mode
        fail_stream, _ = agent_service.prepare_agent_chat(
            db, claims=claims, messages=msgs, tools=rep_tools, tool_choice="auto",
        )
        raw_err = b"".join(fail_stream).decode("utf-8")
        assert expected_code in raw_err
        latest_log = db.query(AiCallLog).order_by(AiCallLog.id.desc()).first()
        assert latest_log.status == "error"
        assert latest_log.error_code == expected_code
        assert latest_log.tokens_used is None
        assert latest_log.usage_detail["accounting_source"] == "upstream_rejected"
        db.refresh(db_run)
        assert (db_run.prompt_tokens, db_run.completion_tokens) == tokens_after_step3

    # Retry on step 4 must succeed as the tool-free conclusion (must NOT raise step-limit ConflictError)
    mode_holder["mode"] = "ok"
    retry_stream, _ = agent_service.prepare_agent_chat(
        db, claims=claims, messages=msgs, tools=rep_tools, tool_choice="auto",
    )
    b"".join(retry_stream)
    assert "tools" not in mode_holder["body"]
    assert "fact:*" in mode_holder["body"]["messages"][-1]["content"]

    db.refresh(db_run)
    completed, artifacts = runtime_worker.complete_run(
        db,
        run.id,
        worker_id="dsh-worker-final",
        lease_token=claim["lease_token"],
        runtime_run_id="dsh-i5-run",
        artifacts=[
            ArtifactInput(
                artifact_type="repurchase_action_card",
                title="repurchase_risk_analyst",
                content={
                    "action_reason": "基于客户事实建议复购跟进",
                    "suggested_next_action": "联系客户确认补货计划",
                    "suggested_message": "您好，本次为您跟进发制品补货档期。",
                    "evidence": [fact_ev],
                },
                evidence=[fact_ev],
            )
        ],
        steps_used=4,
        prompt_tokens=db_run.prompt_tokens,
        completion_tokens=db_run.completion_tokens,
        cost_usd=Decimal("0"),
    )
    assert completed.status == "completed"
    assert len(artifacts) == 1


def test_p3_item6_daily_usage_aggregates_in_sql_with_identical_attribution(db, monkeypatch):
    from datetime import timedelta
    from sqlalchemy import event as sa_event, func
    from sqlalchemy.dialects import mysql

    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    settings = _runtime_settings("p3-i6")
    monkeypatch.setattr(runtime_service, "get_settings", lambda: settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    sales = _create_user(db, "p3-i6-sales", "Sales")
    _grant_role(db, sales, "p3_i6_sales_role", ("agent_runtime:invoke", "customer:read"))
    cust = _setup_customer_with_dense_data(db, sales, suffix="6")["customer"]
    provider = _seed_presets(db)

    rep_prof = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    custom_prof = runtime_models.AgentProfile(
        profile_key="custom_shared_preset_ops",
        version=1,
        name="Custom Shared Preset",
        description="shares agent_runtime_repurchase preset",
        runtime="dsh",
        mode="scheduled",
        model_preset="agent_runtime_repurchase",
        system_prompt="ops",
        prompt_hash="ops-h1",
        skill_manifest=[],
        tool_allowlist=[],
        limits_json={"max_steps": 4, "timeout_seconds": 120, "max_output_tokens": 2000, "max_total_tokens": 60000},
        policy_json={},
        output_schema={},
        status="active",
    )
    db.add(custom_prof)
    db.flush()

    def _make_run(prof, key: str) -> runtime_models.AgentRun:
        s = runtime_models.AgentSession(
            owner_user_id=sales.id, profile_id=prof.id, title=key, context_type="customer", context_id=str(cust.id),
        )
        db.add(s)
        db.flush()
        r = runtime_models.AgentRun(
            session_id=s.id, profile_id=prof.id, owner_user_id=sales.id, idempotency_key=key,
            trigger_type="schedule", source_runtime=prof.runtime, mode=prof.mode, status="running",
            input_json={"customer_id": cust.id}, context_snapshot={}, prompt_tokens=0,
            completion_tokens=0, cost_usd=Decimal("0"), steps_used=0,
        )
        db.add(r)
        db.flush()
        return r

    rep_run = _make_run(rep_prof, "p3-i6-rep")
    cop_run = _make_run(cop_prof, "p3-i6-cop")
    custom_run = _make_run(custom_prof, "p3-i6-custom")

    now = datetime(2026, 12, 15, 10, 0, 0)
    today = datetime(2026, 12, 15, 0, 0, 0)

    def _add_log(*, task_id: str, preset: str, tokens: int | None, usage_detail=None, caller: str = "agent_runtime", created=now):
        db.add(AiCallLog(
            task_id=task_id,
            caller_module=caller,
            caller_user_id=sales.id,
            preset_name=preset,
            provider_id=provider.id,
            provider_type="direct",
            model="deepseek-chat",
            prompt_snapshot="{}",
            status="success" if tokens is not None else "error",
            tokens_used=tokens,
            usage_detail=usage_detail,
            created_at=created,
        ))

    # Attributed to repurchase_risk_analyst:
    _add_log(task_id=f"agent-run-{rep_run.id}-1", preset="agent_runtime_repurchase", tokens=1_000, usage_detail={"run_id": rep_run.id})
    _add_log(task_id=f"agent-run-{rep_run.id}-2", preset="agent_runtime_repurchase", tokens=2_000, usage_detail=None)
    # Malformed usage_detail run_id (bool / negative / string) must fall back to task_id:
    _add_log(task_id=f"agent-run-{rep_run.id}-bool", preset="agent_runtime_repurchase", tokens=300, usage_detail={"run_id": True})
    _add_log(task_id=f"agent-run-{rep_run.id}-str", preset="agent_runtime_repurchase", tokens=400, usage_detail={"run_id": str(custom_run.id)})
    # Orphan run_id with explicit usage_detail.profile_key:
    _add_log(task_id="orphan-task", preset="unknown_preset", tokens=500, usage_detail={"run_id": 999999, "profile_key": "repurchase_risk_analyst"})
    # Expected rep total = 1000 + 2000 + 300 + 400 + 500 = 4,200

    # Attributed to custom_shared_preset_ops (must NOT pollute repurchase share):
    _add_log(task_id=f"agent-run-{custom_run.id}-1", preset="agent_runtime_repurchase", tokens=5_000)
    _add_log(task_id=f"agent-run-{rep_run.id}-override", preset="agent_runtime_repurchase", tokens=600, usage_detail={"run_id": -5})
    # Wait: task_id has rep_run.id and run_id=-5 is invalid -> falls back to rep_run.id!
    # Also test custom_run with run_id=-5:
    _add_log(task_id=f"agent-run-{custom_run.id}-neg", preset="agent_runtime_repurchase", tokens=700, usage_detail={"run_id": -5})

    # Attributed to customer_order_copilot (via run_id + unique preset_name fallback):
    _add_log(task_id=f"agent-run-{cop_run.id}-1", preset="agent_runtime_copilot", tokens=10_000)
    _add_log(task_id="manual-cop-task", preset="agent_runtime_copilot", tokens=800, usage_detail={})

    # Ambiguous preset fallback with no run_id and no profile_key: only global_used, NOT repurchase share
    _add_log(task_id="ambiguous-no-run", preset="agent_runtime_repurchase", tokens=900, usage_detail={})

    # Ignored rows (tokens_used=None, yesterday, non-agent_runtime caller):
    _add_log(task_id=f"agent-run-{rep_run.id}-released", preset="agent_runtime_repurchase", tokens=None)
    _add_log(task_id=f"agent-run-{rep_run.id}-yest", preset="agent_runtime_repurchase", tokens=99_999, created=today - timedelta(seconds=1))
    _add_log(task_id="chat-1", preset="agent_runtime_repurchase", tokens=88_888, caller="ai_chat")
    db.flush()

    expected_rep = 1_000 + 2_000 + 300 + 400 + 500 + 600  # 4,800
    expected_global = expected_rep + 5_000 + 700 + 10_000 + 800 + 900  # 22,200

    # Verify SQL statements use SUM() (and GROUP BY when share is set), plus MySQL compilation
    executed_sql: list[str] = []

    def _capture_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        if "ark_ai_call_logs" in statement:
            executed_sql.append(" ".join(statement.split()))

    bind = db.get_bind()
    sa_event.listen(bind, "before_cursor_execute", _capture_sql)
    try:
        g_none, p_none = agent_service._daily_used_tokens(
            db, current_run=cop_run, current_profile=cop_prof, today=today, share=None,
        )
        assert (g_none, p_none) == (expected_global, 0)
        assert len(executed_sql) == 1
        assert "SUM(" in executed_sql[0].upper()
        assert "GROUP BY" not in executed_sql[0].upper()

        executed_sql.clear()
        g_share, p_share = agent_service._daily_used_tokens(
            db, current_run=rep_run, current_profile=rep_prof, today=today, share=0.5,
        )
        assert (g_share, p_share) == (expected_global, expected_rep)
        assert len(executed_sql) == 1
        assert "SUM(" in executed_sql[0].upper()
        assert "GROUP BY" in executed_sql[0].upper()
    finally:
        sa_event.remove(bind, "before_cursor_execute", _capture_sql)

    mysql_run_expr, mysql_pkey_expr = agent_service._daily_usage_group_expressions("mysql")
    mysql_stmt = (
        db.query(mysql_run_expr, mysql_pkey_expr, AiCallLog.preset_name, func.coalesce(func.sum(AiCallLog.tokens_used), 0))
        .group_by(mysql_run_expr, mysql_pkey_expr, AiCallLog.preset_name)
        .statement
    )
    mysql_sql = str(mysql_stmt.compile(dialect=mysql.dialect())).upper()
    assert "JSON_EXTRACT" in mysql_sql
    assert "JSON_UNQUOTE" in mysql_sql
    assert "GROUP BY" in mysql_sql
