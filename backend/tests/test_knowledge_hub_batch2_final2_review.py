"""Discriminating review-fix tests (Batch 2 Final2: Items 1-5)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from decimal import Decimal
import json
import logging
import os

import pytest

from app.agent_runtime import (
    evidence_validation,
    models as runtime_models,
    orchestration,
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
from app.customer.workflow_service import create_action
from app.invoice import pdf_font as _pdf_font  # noqa: F401
from app.knowledge import catalog, retrieval, service as knowledge_service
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
    for mod in (runtime_service, runtime_worker, token_service, agent_service, orchestration):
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


def _realistic_12kb_web_tool_output() -> str:
    payload = {
        "ok": True,
        "data": {
            "url": "https://uk-salon-hair.example.co.uk/wholesale",
            "content_type": "text/html",
            "truncated": True,
            "text": "",
        },
    }
    unit = 'Wholesale "Remy" Human Hair Extensions & Lace Front Wigs\nMOQ 10 bundles, London UK.\n'
    raw = json.dumps(payload, ensure_ascii=False)
    pad = 11_950 - len(raw.encode("utf-8"))
    unit_b = len(json.dumps(unit, ensure_ascii=False).encode("utf-8")) - 2
    payload["data"]["text"] = unit * (pad // unit_b)
    raw = json.dumps(payload, ensure_ascii=False)
    assert 11_700 <= len(raw.encode("utf-8")) <= 12_000
    return raw


def _realistic_12kb_customer_tool_output() -> str:
    payload = {
        "ok": True,
        "data": {
            "items": [{"document_id": i, "snippet": '条款"红线"\n' + "X" * 500} for i in range(10)],
        },
    }
    raw = json.dumps(payload, ensure_ascii=False)
    pad = 11_950 - len(raw.encode("utf-8"))
    if pad > 0:
        unit = '说明"引用"\n'
        unit_b = len(json.dumps(unit, ensure_ascii=False).encode("utf-8")) - 2
        payload["data"]["items"][0]["snippet"] += unit * (pad // unit_b)
    raw = json.dumps(payload, ensure_ascii=False)
    assert 11_700 <= len(raw.encode("utf-8")) <= 12_000
    return raw


def test_item1_shadow_run_completes_20_steps_with_12kb_json_outputs_and_supersedes_v1(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    assert Settings(_env_file=None).AGENT_RUNTIME_SALES_SHADOW_ENABLED is False

    settings = _runtime_settings("item1-shadow")
    _bind_settings(monkeypatch, settings)

    # Simulate pre-existing deployed v1 row (30,000 cap) before seeding
    v1_base = next(p for p in runtime_seed.PROFILE_SEEDS if p["profile_key"] == "sales_discovery_shadow")
    db.add(runtime_models.AgentProfile(
        **{
            **v1_base,
            "version": 1,
            "skill_manifest": [{"name": "ark-lead-discovery-shadow", "version": "1"}],
            "limits_json": {"max_steps": 20, "timeout_seconds": 600, "max_output_tokens": 6000, "max_total_tokens": 30000},
        },
        prompt_hash="legacy-shadow-v1",
        status="active",
    ))
    db.commit()
    runtime_seed.seed_default_profiles(db)

    shadow_active = runtime_service.get_active_profile(db, "sales_discovery_shadow")

    sales = _create_user(db, "item1-sales", "Sales")
    _grant_role(db, sales, "item1_role", ("agent_runtime:invoke", "sales_automation:read"))
    _seed_presets(db)
    db.commit()

    tools_by_name = _real_dsh_tools()
    eff_tools = [tools_by_name[name] for name in (shadow_active.tool_allowlist or [])]
    sess = runtime_service.create_session(
        db,
        {"profile_key": "sales_discovery_shadow", "title": "Shadow 20-step", "context_type": "search_job", "context_id": "1"},
        user_id=sales.id,
        system_initiated=True,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "item1-shadow-20steps",
            "input": {"search_job_id": 1},
            "trigger_type": "shadow",
            "business_ref_type": "search_job",
            "business_ref_id": "1",
        },
        user_id=sales.id,
        permissions=["agent_runtime:invoke", "sales_automation:read"],
        roles=["item1_role"],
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
            WorkerEventInput(sequence_no=seq, event_id="s1", event_type="run.started", actor_type="runtime", payload={}),
        ],
    )
    seq += 1

    step_holder = {"prompt": 0, "comp": 0, "body": None}

    class _StepResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield f"data: {json.dumps({'id': 'sh', 'choices': [{'delta': {'content': '{}'}, 'finish_reason': 'stop'}]})}"
            yield f"data: {json.dumps({'id': 'sh', 'choices': [], 'usage': {'prompt_tokens': step_holder['prompt'], 'completion_tokens': step_holder['comp'], 'total_tokens': step_holder['prompt'] + step_holder['comp']}})}"
            yield "data: [DONE]"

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
        "task_input": {"search_job_id": 1},
        "business_ref": {"type": "search_job", "id": "1"},
        "required_output_schema": shadow_active.output_schema,
    }
    messages = [{
        "role": "user",
        "content": "完成下面的方舟业务任务。最终只输出一个符合 required_output_schema 的 JSON 对象。\n"
        + json.dumps(dsh_envelope, ensure_ascii=False, default=str),
    }]
    web_12kb = _realistic_12kb_web_tool_output()
    max_steps = int(shadow_active.limits_json["max_steps"])
    max_output = int(shadow_active.limits_json["max_output_tokens"])
    assert max_steps == 20

    for step in range(1, max_steps + 1):
        est_bytes = agent_service._estimate_prompt_bytes(
            [{"role": "system", "content": shadow_active.system_prompt}, *messages],
            eff_tools if step < max_steps else [],
        )
        step_holder["prompt"] = (est_bytes + 2) // 3
        step_holder["comp"] = 350 if step < max_steps else max_output
        stream, _ = agent_service.prepare_agent_chat(
            db, claims=claims, messages=messages, tools=eff_tools, tool_choice="auto",
        )
        b"".join(stream)
        if step == 1:
            assert "tools" in step_holder["body"]
            assert len(step_holder["body"]["tools"]) == 2
            runtime_worker.append_worker_events(
                db,
                run.id,
                worker_id="dsh-worker-final2",
                lease_token=claim["lease_token"],
                events=[
                    WorkerEventInput(sequence_no=seq, event_id="t1", event_type="tool.requested", actor_type="tool", payload={"call_id": "web_1", "tool_name": "fetch_public_page"}),
                    WorkerEventInput(sequence_no=seq + 1, event_id="t2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "web_1", "output": {"url": "https://uk-salon-hair.example.co.uk/wholesale", "evidence_refs": [{"source_url": "https://uk-salon-hair.example.co.uk/wholesale", "source": "fetch_public_page", "tool_call_id": "web_1"}]}}),
                ],
            )
            seq += 2
        if step < max_steps:
            assert "tools" in step_holder["body"]
            cid = f"call_{step}"
            messages.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": cid, "type": "function", "function": {"name": "mcp__ark__fetch_public_page", "arguments": "{}"}}],
            })
            messages.append({"role": "tool", "tool_call_id": cid, "content": web_12kb})
        else:
            assert "tools" not in step_holder["body"]

    completed, artifacts = runtime_worker.complete_run(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        runtime_run_id="shadow-20steps",
        artifacts=[
            ArtifactInput(
                artifact_type="sales_discovery_shadow_result",
                title="shadow",
                content={
                    "candidates": [{
                        "name": "UK Salon Hair Ltd",
                        "website": "https://uk-salon-hair.example.co.uk",
                        "source_url": "https://uk-salon-hair.example.co.uk/wholesale",
                        "captured_at": "2026-12-16T10:00:00Z",
                        "source": "fetch_public_page",
                        "tool_call_id": "web_1",
                    }],
                },
                evidence=[{
                    "source_url": "https://uk-salon-hair.example.co.uk/wholesale",
                    "source": "fetch_public_page",
                    "tool_call_id": "web_1",
                }],
            )
        ],
        steps_used=max_steps,
        prompt_tokens=db.get(runtime_models.AgentRun, run.id).prompt_tokens,
        completion_tokens=db.get(runtime_models.AgentRun, run.id).completion_tokens,
        cost_usd=Decimal("0"),
    )
    assert completed.status == "completed"
    assert len(artifacts) == 1 and artifacts[0].validation_status == "valid"
    assert shadow_active.version >= 2
    assert int(shadow_active.limits_json["max_total_tokens"]) == 1_250_000
    assert db.query(runtime_models.AgentProfile.status).filter_by(
        profile_key="sales_discovery_shadow", version=1,
    ).scalar() == "inactive"


def test_item1_all_seeded_profiles_start_step1_with_tools_and_reach_validated_conclusion(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("item1-all")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    user = _create_user(db, "item1-all-user", "User")
    _grant_role(
        db,
        user,
        "item1_all_role",
        ("agent_runtime:invoke", "customer:read", "knowledge:read", "sales_automation:read"),
    )
    cust_fx = _setup_customer_with_fact(db, user, suffix="all")
    cust = cust_fx["customer"]
    fact = cust_fx["fact"]
    _seed_presets(db)
    db.commit()

    tools_by_name = _real_dsh_tools()
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-all",
        "tool_call_id": "t-fact",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }

    active_profiles = runtime_service.list_profiles(db)
    dsh_profiles = [p for p in active_profiles if p.runtime == "dsh"]
    assert {p.profile_key for p in dsh_profiles} >= {
        "customer_order_copilot", "repurchase_risk_analyst", "sales_discovery_shadow",
    }
    assert all(p.runtime == "openclaw" for p in active_profiles if p.runtime != "dsh")

    for profile in dsh_profiles:
        db.query(AiCallLog).delete()
        db.commit()
        eff_tools = [tools_by_name[name] for name in (profile.tool_allowlist or [])]
        is_customer = profile.profile_key in {"customer_order_copilot", "repurchase_risk_analyst"}
        sess = runtime_service.create_session(
            db,
            {
                "profile_key": profile.profile_key,
                "title": f"All-{profile.profile_key}",
                "context_type": "customer" if is_customer else "search_job",
                "context_id": str(cust.id if is_customer else 1),
            },
            user_id=user.id,
            system_initiated=True,
        )
        run = runtime_service.create_run(
            db,
            sess.id,
            {
                "idempotency_key": f"item1-all-{profile.profile_key}",
                "input": {"customer_id": cust.id, "question": "分析"} if is_customer else {"search_job_id": 1},
                "trigger_type": "schedule" if profile.mode == "scheduled" else ("shadow" if profile.mode == "shadow" else "user"),
                "business_ref_type": "customer" if is_customer else "search_job",
                "business_ref_id": str(cust.id if is_customer else 1),
            },
            user_id=user.id,
            permissions=["agent_runtime:invoke", "customer:read", "knowledge:read", "sales_automation:read"],
            roles=["item1_all_role"],
            system_initiated=profile.mode != "interactive",
        )
        db.commit()
        claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
        seq = claim["next_sequence_no"]
        ev_payload = (
            {"evidence_refs": [fact_ev]}
            if is_customer
            else {"url": "https://uk-salon-hair.example.co.uk/wholesale", "evidence_refs": [{"source_url": "https://uk-salon-hair.example.co.uk/wholesale", "source": "fetch_public_page", "tool_call_id": "t-fact"}]}
        )
        tool_name = "get_customer_facts" if is_customer else "fetch_public_page"
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-final2",
            lease_token=claim["lease_token"],
            events=[
                WorkerEventInput(sequence_no=seq, event_id=f"all-{profile.profile_key}-s", event_type="run.started", actor_type="runtime", payload={}),
            ],
        )
        seq += 1

        step_holder = {"prompt": 0, "comp": 0, "body": None}

        class _StepResp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def raise_for_status(self):
                return None

            def iter_lines(self):
                yield f"data: {json.dumps({'id': 'all', 'choices': [{'delta': {'content': '{}'}, 'finish_reason': 'stop'}]})}"
                yield f"data: {json.dumps({'id': 'all', 'choices': [], 'usage': {'prompt_tokens': step_holder['prompt'], 'completion_tokens': step_holder['comp'], 'total_tokens': step_holder['prompt'] + step_holder['comp']}})}"
                yield "data: [DONE]"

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
        envelope = {
            "task_input": {"customer_id": cust.id, "question": "分析"} if is_customer else {"search_job_id": 1},
            "business_ref": {"type": "customer" if is_customer else "search_job", "id": str(cust.id if is_customer else 1)},
            "required_output_schema": profile.output_schema,
        }
        messages = [{
            "role": "user",
            "content": "完成下面的方舟业务任务。最终只输出一个符合 required_output_schema 的 JSON 对象。\n"
            + json.dumps(envelope, ensure_ascii=False, default=str),
        }]
        tool_out_12kb = _realistic_12kb_customer_tool_output() if is_customer else _realistic_12kb_web_tool_output()
        max_steps = int(profile.limits_json["max_steps"])
        max_output = int(profile.limits_json["max_output_tokens"])
        for step in range(1, max_steps + 1):
            est_bytes = agent_service._estimate_prompt_bytes(
                [{"role": "system", "content": profile.system_prompt}, *messages],
                eff_tools if step < max_steps else [],
            )
            step_holder["prompt"] = (est_bytes + 2) // 3
            step_holder["comp"] = 350 if step < max_steps else max_output
            stream, _ = agent_service.prepare_agent_chat(
                db, claims=claims, messages=messages, tools=eff_tools, tool_choice="auto",
            )
            b"".join(stream)
            if step == 1:
                assert "tools" in step_holder["body"], f"{profile.profile_key} lost tools at step 1"
                assert len(step_holder["body"]["tools"]) == len(eff_tools)
                runtime_worker.append_worker_events(
                    db,
                    run.id,
                    worker_id="dsh-worker-final2",
                    lease_token=claim["lease_token"],
                    events=[
                        WorkerEventInput(sequence_no=seq, event_id=f"all-{profile.profile_key}-t1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": tool_name}),
                        WorkerEventInput(sequence_no=seq + 1, event_id=f"all-{profile.profile_key}-t2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-fact", "output": ev_payload}),
                    ],
                )
                seq += 2
            if step < max_steps:
                assert "tools" in step_holder["body"]
                cid = f"c-{step}"
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": cid, "type": "function", "function": {"name": f"mcp__ark__{tool_name}", "arguments": "{}"}}],
                })
                messages.append({"role": "tool", "tool_call_id": cid, "content": tool_out_12kb})
            else:
                assert "tools" not in step_holder["body"]

        if profile.profile_key == "customer_order_copilot":
            art_type = "copilot_answer"
            content = {
                "summary": "客户属于发廊客户",
                "key_findings": [{"text": "发廊行业", "evidence_call_ids": ["t-fact"]}],
                "risks": [],
                "recommended_actions": [{"text": "跟进补货", "evidence_call_ids": ["t-fact"]}],
                "evidence": [fact_ev],
                "open_questions": [],
            }
            ev_list = [fact_ev]
        elif profile.profile_key == "repurchase_risk_analyst":
            art_type = "repurchase_action_card"
            content = {
                "action_reason": "发廊客户进入补货窗口",
                "suggested_next_action": "联系客户确认规格",
                "suggested_message": "Hi, checking on your next restock.",
                "evidence": [fact_ev],
            }
            ev_list = [fact_ev]
        else:
            art_type = "sales_discovery_shadow_result"
            content = {
                "candidates": [{
                    "name": "UK Salon Hair Ltd",
                    "website": "https://uk-salon-hair.example.co.uk",
                    "source_url": "https://uk-salon-hair.example.co.uk/wholesale",
                    "captured_at": "2026-12-16T10:00:00Z",
                    "source": "fetch_public_page",
                    "tool_call_id": "t-fact",
                }],
            }
            ev_list = [{"source_url": "https://uk-salon-hair.example.co.uk/wholesale", "source": "fetch_public_page", "tool_call_id": "t-fact"}]

        completed, artifacts = runtime_worker.complete_run(
            db,
            run.id,
            worker_id="dsh-worker-final2",
            lease_token=claim["lease_token"],
            runtime_run_id=f"all-{profile.profile_key}",
            artifacts=[ArtifactInput(artifact_type=art_type, title=profile.profile_key, content=content, evidence=ev_list)],
            steps_used=max_steps,
            prompt_tokens=db.get(runtime_models.AgentRun, run.id).prompt_tokens,
            completion_tokens=db.get(runtime_models.AgentRun, run.id).completion_tokens,
            cost_usd=Decimal("0"),
        )
        assert completed.status == "completed"
        assert len(artifacts) == 1 and artifacts[0].validation_status == "valid"


def test_item2_per_profile_min_final_output_tokens_floor_and_lookahead_consistency(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings("item2-floor")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    user = _create_user(db, "item2-user", "User")
    _grant_role(db, user, "item2_role", ("agent_runtime:invoke", "customer:read", "sales_automation:read"))
    cust_fx = _setup_customer_with_fact(db, user, suffix="i2")
    cust = cust_fx["customer"]
    fact = cust_fx["fact"]
    _seed_presets(db)
    db.commit()

    expected_floors = {
        "customer_order_copilot": 2000,
        "repurchase_risk_analyst": 1200,
        "sales_discovery_shadow": 1800,
    }
    tools_by_name = _real_dsh_tools()
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    fact_ev = {
        "claim_id": "c-i2",
        "tool_call_id": "t-fact-i2",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_hash,
        "customer_id": cust.id,
        "profile_version": 1,
        "freshness": "current",
    }

    upstream_bodies: list[dict] = []

    class _OkResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            yield 'data: {"id":"f2","choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}'
            yield 'data: {"id":"f2","choices":[],"usage":{"prompt_tokens":100,"completion_tokens":50,"total_tokens":150}}'
            yield "data: [DONE]"

    class _OkClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **kw):
            upstream_bodies.append(kw.get("json"))
            return _OkResp()

    monkeypatch.setattr(agent_service.httpx, "Client", _OkClient)

    for pkey, expected_floor in expected_floors.items():
        prof = runtime_service.get_active_profile(db, pkey)
        assert int((prof.limits_json or {}).get("min_final_output_tokens") or 0) == expected_floor
        eff_tools = [tools_by_name[n] for n in (prof.tool_allowlist or [])]
        is_customer = pkey in {"customer_order_copilot", "repurchase_risk_analyst"}
        msgs = (
            [
                {"role": "user", "content": "分析客户"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "t-fact-i2", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "t-fact-i2", "content": json.dumps({"ok": True, "data": {"evidence_refs": [fact_ev]}})},
            ]
            if is_customer
            else [
                {"role": "user", "content": "找客户"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "w-i2", "type": "function", "function": {"name": "mcp__ark__fetch_public_page", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "w-i2", "content": json.dumps({"ok": True, "data": {"url": "https://example.co.uk", "text": "hair"}})},
            ]
        )
        final_inst = agent_service._final_step_instruction(prof)
        est_final = agent_service._estimate_prompt_bytes(
            [{"role": "system", "content": prof.system_prompt}, *msgs, {"role": "user", "content": final_inst}],
            [],
        )
        run_cap = int(prof.limits_json["max_total_tokens"])

        def _make_claimed_run(suffix: str):
            s = runtime_service.create_session(
                db,
                {
                    "profile_key": pkey,
                    "title": f"I2-{pkey}-{suffix}",
                    "context_type": "customer" if is_customer else "search_job",
                    "context_id": str(cust.id if is_customer else 1),
                },
                user_id=user.id,
                system_initiated=True,
            )
            r = runtime_service.create_run(
                db,
                s.id,
                {
                    "idempotency_key": f"i2-{pkey}-{suffix}",
                    "input": {"customer_id": cust.id, "question": "q"} if is_customer else {"search_job_id": 1},
                    "trigger_type": "schedule" if prof.mode == "scheduled" else ("shadow" if prof.mode == "shadow" else "user"),
                    "business_ref_type": "customer" if is_customer else "search_job",
                    "business_ref_id": str(cust.id if is_customer else 1),
                },
                user_id=user.id,
                permissions=["agent_runtime:invoke", "customer:read", "sales_automation:read"],
                roles=["item2_role"],
                system_initiated=prof.mode != "interactive",
            )
            db.commit()
            c = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
            runtime_worker.append_worker_events(
                db,
                r.id,
                worker_id="dsh-worker-final2",
                lease_token=c["lease_token"],
                events=[WorkerEventInput(sequence_no=c["next_sequence_no"], event_id=f"i2-{pkey}-{suffix}-s", event_type="run.started", actor_type="runtime", payload={})],
            )
            return db.get(runtime_models.AgentRun, r.id), c

        # Below floor (floor - 1): fails immediately without calling upstream or creating AiCallLog
        run_low, claim_low = _make_claimed_run("below")
        run_low.prompt_tokens = run_cap - (est_final + expected_floor - 1)
        db.commit()
        calls_before = len(upstream_bodies)
        logs_before = db.query(AiCallLog).count()
        with pytest.raises(ConflictError, match="Token 预算已用尽"):
            agent_service.prepare_agent_chat(
                db, claims=decode_run_token(claim_low["run_token"]), messages=msgs, tools=eff_tools, tool_choice="auto",
            )
        assert len(upstream_bodies) == calls_before
        assert db.query(AiCallLog).count() == logs_before
        runtime_worker.fail_run(db, run_low.id, worker_id="dsh-worker-final2", lease_token=claim_low["lease_token"], error_code="ABORTED", error_message="done", ambiguous=False)
        db.commit()

        # Exactly at floor: requests conclusion with max_tokens == floor
        run_at, claim_at = _make_claimed_run("at")
        run_at.prompt_tokens = run_cap - (est_final + expected_floor)
        db.commit()
        stream_at, _ = agent_service.prepare_agent_chat(
            db, claims=decode_run_token(claim_at["run_token"]), messages=msgs, tools=eff_tools, tool_choice="auto",
        )
        b"".join(stream_at)
        assert len(upstream_bodies) == calls_before + 1
        assert "tools" not in upstream_bodies[-1]
        assert upstream_bodies[-1]["max_tokens"] == expected_floor
        runtime_worker.fail_run(db, run_at.id, worker_id="dsh-worker-final2", lease_token=claim_at["lease_token"], error_code="TEST_DONE", error_message="done", ambiguous=False)
        db.commit()

    # Lookahead reserve consistency: if preset max_tokens < min_final_output_tokens, lookahead still reserves >= floor
    cop_preset = db.query(AiPreset).filter(AiPreset.preset_name == "agent_runtime_copilot").one()
    cop_preset.parameters = {"max_tokens": 1000}
    db.commit()
    cop_prof = runtime_service.get_active_profile(db, "customer_order_copilot")
    cop_tools = [tools_by_name[n] for n in (cop_prof.tool_allowlist or [])]
    cop_msgs = [
        {"role": "user", "content": "分析客户"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t-fact-i2", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t-fact-i2", "content": json.dumps({"ok": True, "data": {"evidence_refs": [fact_ev]}})},
    ]
    est_cop_tools = agent_service._estimate_prompt_bytes([{"role": "system", "content": cop_prof.system_prompt}, *cop_msgs], cop_tools)
    s_look = runtime_service.create_session(
        db, {"profile_key": "customer_order_copilot", "title": "LookaheadFloor", "context_type": "customer", "context_id": str(cust.id)},
        user_id=user.id, system_initiated=True,
    )
    r_look = runtime_service.create_run(
        db, s_look.id,
        {"idempotency_key": "i2-look-floor", "input": {"customer_id": cust.id, "question": "q"}, "trigger_type": "user", "business_ref_type": "customer", "business_ref_id": str(cust.id)},
        user_id=user.id, permissions=["agent_runtime:invoke", "customer:read"], roles=["item2_role"], system_initiated=False,
    )
    db.commit()
    c_look = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db, r_look.id, worker_id="dsh-worker-final2", lease_token=c_look["lease_token"],
        events=[WorkerEventInput(sequence_no=c_look["next_sequence_no"], event_id="i2-lf-s", event_type="run.started", actor_type="runtime", payload={})],
    )
    r_look_db = db.get(runtime_models.AgentRun, r_look.id)
    r_look_db.prompt_tokens = int(cop_prof.limits_json["max_total_tokens"]) - (
        2 * est_cop_tools + agent_service._TOOL_ROUND_LOOKAHEAD_BYTES + 1000 + 1999
    )
    db.commit()
    calls_before = len(upstream_bodies)
    with pytest.raises(ConflictError, match="Token 预算已用尽"):
        agent_service.prepare_agent_chat(
            db, claims=decode_run_token(c_look["run_token"]), messages=cop_msgs, tools=cop_tools, tool_choice="auto",
        )
    assert len(upstream_bodies) == calls_before


@pytest.mark.parametrize(
    ("case_key", "expected_error_code", "should_release", "expected_log_token"),
    [
        ("connect_error", "UPSTREAM_REQUEST_FAILED", True, "ConnectError"),
        ("connect_timeout", "UPSTREAM_REQUEST_FAILED", True, "ConnectTimeout"),
        ("pool_timeout", "UPSTREAM_REQUEST_FAILED", True, "PoolTimeout"),
        ("http_400", "UPSTREAM_HTTP_ERROR", True, "400"),
        ("http_429", "UPSTREAM_HTTP_ERROR", True, "429"),
        ("read_timeout", "UPSTREAM_REQUEST_FAILED", False, "ReadTimeout"),
        ("remote_protocol_error", "UPSTREAM_REQUEST_FAILED", False, "RemoteProtocolError"),
        ("http_500", "UPSTREAM_HTTP_ERROR", False, "500"),
        ("http_503", "UPSTREAM_HTTP_ERROR", False, "503"),
    ],
)
def test_item3_reservation_release_matrix_and_dual_logging(
    db, monkeypatch, caplog, capsys,
    case_key: str, expected_error_code: str, should_release: bool, expected_log_token: str,
):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    settings = _runtime_settings(f"item3-{case_key}")
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    user = _create_user(db, f"item3-user-{case_key}", "User")
    _grant_role(db, user, f"item3_role_{case_key}", ("agent_runtime:invoke", "customer:read"))
    cust = _setup_customer_with_fact(db, user, suffix=f"i3-{case_key}")["customer"]
    _seed_presets(db)
    db.commit()

    rep_prof = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    tools_by_name = _real_dsh_tools()
    rep_tools = [tools_by_name[n] for n in (rep_prof.tool_allowlist or [])]

    sess = runtime_service.create_session(
        db,
        {"profile_key": "repurchase_risk_analyst", "title": f"I3-{case_key}", "context_type": "customer", "context_id": str(cust.id)},
        user_id=user.id,
        system_initiated=True,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": f"i3-{case_key}",
            "input": {"customer_id": cust.id, "question": "分析"},
            "trigger_type": "schedule",
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=user.id,
        permissions=["agent_runtime:invoke", "customer:read"],
        roles=[f"item3_role_{case_key}"],
        system_initiated=True,
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-final2",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id=f"i3-{case_key}-s", event_type="run.started", actor_type="runtime", payload={})],
    )

    class _ErrResp:
        def __init__(self, key: str):
            self.key = key

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            req = agent_service.httpx.Request("POST", "https://models.example/v1/chat/completions")
            if self.key == "http_400":
                raise agent_service.httpx.HTTPStatusError("bad req", request=req, response=agent_service.httpx.Response(400, request=req))
            if self.key == "http_429":
                raise agent_service.httpx.HTTPStatusError("rate limit", request=req, response=agent_service.httpx.Response(429, request=req))
            if self.key == "http_500":
                raise agent_service.httpx.HTTPStatusError("internal", request=req, response=agent_service.httpx.Response(500, request=req))
            if self.key == "http_503":
                raise agent_service.httpx.HTTPStatusError("unavailable", request=req, response=agent_service.httpx.Response(503, request=req))
            if self.key == "read_timeout":
                raise agent_service.httpx.ReadTimeout("read timed out", request=req)
            if self.key == "remote_protocol_error":
                raise agent_service.httpx.RemoteProtocolError("peer closed without response", request=req)

        def iter_lines(self):
            return iter(())

    class _ErrClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **_kw):
            req = agent_service.httpx.Request("POST", "https://models.example/v1/chat/completions")
            if case_key == "connect_error":
                raise agent_service.httpx.ConnectError("connect reset", request=req)
            if case_key == "connect_timeout":
                raise agent_service.httpx.ConnectTimeout("connect timed out", request=req)
            if case_key == "pool_timeout":
                raise agent_service.httpx.PoolTimeout("pool exhausted", request=req)
            return _ErrResp(case_key)

    monkeypatch.setattr(agent_service.httpx, "Client", _ErrClient)
    caplog.set_level(logging.WARNING, logger="commission.ai.agent_gateway")
    capsys.readouterr()

    stream, _ = agent_service.prepare_agent_chat(
        db,
        claims=decode_run_token(claim["run_token"]),
        messages=[{"role": "user", "content": "分析客户"}],
        tools=rep_tools,
        tool_choice="auto",
    )
    reserved_log = db.query(AiCallLog).order_by(AiCallLog.id.desc()).first()
    reserved_total = int(reserved_log.tokens_used)
    reserved_prompt = int(reserved_log.usage_detail["reserved_prompt_tokens"])
    reserved_comp = int(reserved_log.usage_detail["reserved_completion_tokens"])

    raw = b"".join(stream).decode("utf-8")
    assert expected_error_code in raw

    log_row = db.get(AiCallLog, reserved_log.id)
    run_row = db.get(runtime_models.AgentRun, run.id)
    db.refresh(log_row)
    db.refresh(run_row)
    assert log_row.status == "error"
    assert log_row.error_code == expected_error_code
    if should_release:
        assert log_row.tokens_used is None
        assert log_row.tokens_prompt is None
        assert log_row.tokens_completion is None
        assert log_row.usage_detail["accounting_source"] == "upstream_rejected"
        assert (run_row.prompt_tokens, run_row.completion_tokens) == (0, 0)
    else:
        assert log_row.tokens_used == reserved_total
        assert log_row.tokens_prompt == reserved_prompt
        assert log_row.tokens_completion == reserved_comp
        assert log_row.usage_detail["accounting_source"] == "reservation"
        assert (run_row.prompt_tokens, run_row.completion_tokens) == (reserved_prompt, reserved_comp)

    expected_disp = "releasing reservation" if should_release else "charging reservation"
    warn_text = "\n".join(rec.getMessage() for rec in caplog.records)
    stdout_text = capsys.readouterr().out
    assert expected_log_token in warn_text and expected_disp in warn_text
    assert expected_log_token in stdout_text and expected_disp in stdout_text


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


def test_item5_repurchase_enqueue_respects_daily_share_and_in_flight_runs(db, monkeypatch):
    today_bj = date(2026, 12, 16)
    now_bj = datetime(2026, 12, 16, 10, 0, 0)
    monkeypatch.setattr(core_time, "beijing_today", lambda: today_bj)
    monkeypatch.setattr(core_time, "beijing_now", lambda: now_bj)
    monkeypatch.setattr(orchestration, "beijing_today", lambda: today_bj)
    monkeypatch.setattr(orchestration, "beijing_now", lambda: now_bj)
    monkeypatch.setattr(agent_service, "beijing_now", lambda: now_bj)

    settings = _runtime_settings("item5-share", daily_budget=2_000_000)
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    user = _create_user(db, "item5-sales", "Sales")
    _grant_role(db, user, "item5_role", ("agent_runtime:invoke", "customer:read"))
    provider = _seed_presets(db)
    rep_prof = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    assert int(rep_prof.limits_json["max_total_tokens"]) == 115_000
    assert rep_prof.limits_json["max_daily_share"] == 0.5

    actions = []
    for idx in range(5):
        cust = _setup_customer_with_fact(db, user, suffix=f"i5s-{idx}")["customer"]
        act = create_action(
            db, customer_id=cust.id, owner_user_id=user.id, profile_version_id=cust.current_profile_version_id,
            action_type="review", thread_group="reorder", priority="high",
            reason=f"复购信号 {idx}", next_action="跟进", suggested_message="Hi",
            policy_version="test-v1", source_type="rule", source_event_ids=(), evidence_fact_ids=(),
            action_date=today_bj,
        )
        actions.append(act)

    # Create a custom profile sharing agent_runtime_repurchase preset; its usage must NOT eat repurchase share
    custom_prof = runtime_models.AgentProfile(
        profile_key="custom_ops_shared_preset", version=1, name="Custom", description="custom",
        runtime="dsh", mode="scheduled", model_preset="agent_runtime_repurchase",
        system_prompt="ops", prompt_hash="h-ops", skill_manifest=[], tool_allowlist=[],
        limits_json={"max_steps": 4, "timeout_seconds": 120, "max_output_tokens": 2000, "max_total_tokens": 50000},
        policy_json={}, output_schema={}, status="active",
    )
    db.add(custom_prof)
    db.flush()
    custom_sess = runtime_models.AgentSession(
        owner_user_id=user.id, profile_id=custom_prof.id, title="ops", context_type="customer", context_id="1",
    )
    db.add(custom_sess)
    db.flush()
    custom_run = runtime_models.AgentRun(
        session_id=custom_sess.id, profile_id=custom_prof.id, owner_user_id=user.id,
        idempotency_key="i5-custom-run", trigger_type="schedule", source_runtime="dsh", mode="scheduled",
        status="completed", input_json={}, context_snapshot={}, prompt_tokens=0, completion_tokens=0,
        cost_usd=Decimal("0"), steps_used=1,
    )
    db.add(custom_run)
    db.flush()
    db.add(AiCallLog(
        task_id=f"agent-run-{custom_run.id}-1", caller_module="agent_runtime", caller_user_id=user.id,
        preset_name="agent_runtime_repurchase", provider_id=provider.id, provider_type="direct",
        model="deepseek-chat", prompt_snapshot="{}", status="success",
        tokens_used=200_000, usage_detail={"run_id": custom_run.id}, created_at=now_bj,
    ))

    # Attribute 750,000 tokens to repurchase_risk_analyst today -> 250,000 remaining -> fits 2 runs (230,000)
    rep_sess = runtime_models.AgentSession(
        owner_user_id=user.id, profile_id=rep_prof.id, title="prior-rep", context_type="customer", context_id="1",
    )
    db.add(rep_sess)
    db.flush()
    prior_rep_run = runtime_models.AgentRun(
        session_id=rep_sess.id, profile_id=rep_prof.id, owner_user_id=user.id,
        idempotency_key="i5-prior-rep", trigger_type="schedule", source_runtime="dsh", mode="scheduled",
        status="completed", input_json={}, context_snapshot={}, prompt_tokens=0, completion_tokens=0,
        cost_usd=Decimal("0"), steps_used=4,
    )
    db.add(prior_rep_run)
    db.flush()
    db.add(AiCallLog(
        task_id=f"agent-run-{prior_rep_run.id}-1", caller_module="agent_runtime", caller_user_id=user.id,
        preset_name="agent_runtime_repurchase", provider_id=provider.id, provider_type="direct",
        model="deepseek-chat", prompt_snapshot="{}", status="success",
        tokens_used=750_000, usage_detail={"run_id": prior_rep_run.id}, created_at=now_bj,
    ))
    db.commit()

    enqueued = orchestration.enqueue_repurchase_runs(db, action_date=today_bj, limit=20)
    assert enqueued == 2
    assert orchestration.enqueue_repurchase_runs(db, action_date=today_bj, limit=20) == 0

    queued_runs = db.query(runtime_models.AgentRun).filter(
        runtime_models.AgentRun.business_ref_type == "customer_action",
    ).all()
    assert len(queued_runs) == 2
    for act in actions:
        db.refresh(act)
        assert act.status == "pending"
        assert act.agent_run_id is None

    # Nearly exhausted share (920,000 used -> 80,000 < 115,000 remaining) -> 0 new runs enqueued
    for r in queued_runs:
        r.status = "completed"
    db.add(AiCallLog(
        task_id=f"agent-run-{prior_rep_run.id}-2", caller_module="agent_runtime", caller_user_id=user.id,
        preset_name="agent_runtime_repurchase", provider_id=provider.id, provider_type="direct",
        model="deepseek-chat", prompt_snapshot="{}", status="success",
        tokens_used=170_000, usage_detail={"run_id": prior_rep_run.id}, created_at=now_bj,
    ))
    db.commit()
    assert orchestration.enqueue_repurchase_runs(db, action_date=today_bj, limit=20) == 0


def test_item5_budget_failed_run_re_eligible_while_upstream_or_evidence_failures_stay_blocked(db, monkeypatch):
    today_bj = date(2026, 12, 16)
    now_bj = datetime(2026, 12, 16, 10, 0, 0)
    monkeypatch.setattr(core_time, "beijing_today", lambda: today_bj)
    monkeypatch.setattr(core_time, "beijing_now", lambda: now_bj)
    monkeypatch.setattr(orchestration, "beijing_today", lambda: today_bj)
    monkeypatch.setattr(orchestration, "beijing_now", lambda: now_bj)
    monkeypatch.setattr(agent_service, "beijing_now", lambda: now_bj)

    settings = _runtime_settings("item5-reeligible", daily_budget=2_000_000)
    _bind_settings(monkeypatch, settings)
    runtime_seed.seed_default_profiles(db)

    user = _create_user(db, "item5-re-user", "Sales")
    _grant_role(db, user, "item5_re_role", ("agent_runtime:invoke", "customer:read"))
    provider = _seed_presets(db)
    rep_prof = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    tools_by_name = _real_dsh_tools()
    rep_tools = [tools_by_name[n] for n in (rep_prof.tool_allowlist or [])]

    acts = []
    for idx in range(4):
        cust = _setup_customer_with_fact(db, user, suffix=f"i5r-{idx}")["customer"]
        acts.append(create_action(
            db, customer_id=cust.id, owner_user_id=user.id, profile_version_id=cust.current_profile_version_id,
            action_type="review", thread_group="reorder", priority="high",
            reason=f"Reeligible {idx}", next_action="follow", suggested_message="Hi",
            policy_version="test-v1", source_type="rule", source_event_ids=(), evidence_fact_ids=(),
            action_date=today_bj,
        ))
    db.commit()
    assert orchestration.enqueue_repurchase_runs(db, action_date=today_bj, limit=20) == 4

    claims_by_action: dict[int, dict] = {}
    for _ in range(4):
        c = runtime_worker.claim_run(db, worker_id="dsh-worker-final2", runtimes=["dsh"])
        assert c is not None
        r = db.get(runtime_models.AgentRun, c["run_id"])
        claims_by_action[int(r.business_ref_id)] = c
        runtime_worker.append_worker_events(
            db, r.id, worker_id="dsh-worker-final2", lease_token=c["lease_token"],
            events=[WorkerEventInput(sequence_no=c["next_sequence_no"], event_id=f"s-{r.id}", event_type="run.started", actor_type="runtime", payload={})],
        )

    # Consume full repurchase share temporarily so Action 0 fails at step 1 via prepare_agent_chat budget exhaustion
    burner_run = db.get(runtime_models.AgentRun, claims_by_action[acts[0].id]["run_id"])
    prior_log = AiCallLog(
        task_id="agent-run-999999-exhaust", caller_module="agent_runtime", caller_user_id=user.id,
        preset_name="agent_runtime_repurchase", provider_id=provider.id, provider_type="direct",
        model="deepseek-chat", prompt_snapshot="{}", status="success",
        tokens_used=1_000_000, usage_detail={"profile_key": "repurchase_risk_analyst"}, created_at=now_bj,
    )
    db.add(prior_log)
    db.commit()
    c0 = claims_by_action[acts[0].id]
    with pytest.raises(ConflictError, match="Token 预算已用尽"):
        agent_service.prepare_agent_chat(
            db, claims=decode_run_token(c0["run_token"]),
            messages=[{"role": "user", "content": "分析复购"}], tools=rep_tools, tool_choice="auto",
        )
    # Simulate stale agent_run_id bound before budget fail + worker failing with generic DSH_EXECUTION_FAILED
    acts[0].agent_run_id = burner_run.id
    db.commit()
    runtime_worker.fail_run(
        db, burner_run.id, worker_id="dsh-worker-final2", lease_token=c0["lease_token"],
        error_code="DSH_EXECUTION_FAILED", error_message="DSH 失败", ambiguous=False,
    )
    db.refresh(acts[0])
    assert acts[0].agent_run_id is None

    # Action 1: failed after an upstream AiCallLog call
    c1 = claims_by_action[acts[1].id]
    r1 = db.get(runtime_models.AgentRun, c1["run_id"])
    db.add(AiCallLog(
        task_id=f"agent-run-{r1.id}-1", caller_module="agent_runtime", caller_user_id=user.id,
        preset_name="agent_runtime_repurchase", provider_id=provider.id, provider_type="direct",
        model="deepseek-chat", prompt_snapshot="{}", status="error",
        tokens_used=1_500, usage_detail={"run_id": r1.id}, created_at=now_bj,
    ))
    r1.prompt_tokens = 1_500
    db.commit()
    runtime_worker.fail_run(
        db, r1.id, worker_id="dsh-worker-final2", lease_token=c1["lease_token"],
        error_code="TOKEN_BUDGET_EXHAUSTED", error_message="Agent Run Token 预算已用尽", ambiguous=False,
    )

    # Action 2: failed after tool.succeeded evidence event
    c2 = claims_by_action[acts[2].id]
    r2 = db.get(runtime_models.AgentRun, c2["run_id"])
    runtime_worker.append_worker_events(
        db, r2.id, worker_id="dsh-worker-final2", lease_token=c2["lease_token"],
        events=[
            WorkerEventInput(sequence_no=c2["next_sequence_no"] + 1, event_id="e2-req", event_type="tool.requested", actor_type="tool", payload={"call_id": "t1", "tool_name": "get_customer_facts"}),
            WorkerEventInput(sequence_no=c2["next_sequence_no"] + 2, event_id="e2-ok", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t1", "output": {"evidence_refs": []}}),
        ],
    )
    runtime_worker.fail_run(
        db, r2.id, worker_id="dsh-worker-final2", lease_token=c2["lease_token"],
        error_code="TOKEN_BUDGET_EXHAUSTED", error_message="Agent Run Token 预算已用尽", ambiguous=False,
    )

    # Action 3: failed with non-budget error
    c3 = claims_by_action[acts[3].id]
    r3 = db.get(runtime_models.AgentRun, c3["run_id"])
    runtime_worker.fail_run(
        db, r3.id, worker_id="dsh-worker-final2", lease_token=c3["lease_token"],
        error_code="MCP_TOOL_ERROR", error_message="tool timeout", ambiguous=False,
    )

    # Restore daily budget -> ONLY Action 0 must be re-enqueued
    db.delete(prior_log)
    db.commit()
    re_enqueued = orchestration.enqueue_repurchase_runs(db, action_date=today_bj, limit=20)
    assert re_enqueued == 1
    runs_a0 = db.query(runtime_models.AgentRun).filter(
        runtime_models.AgentRun.business_ref_type == "customer_action",
        runtime_models.AgentRun.business_ref_id == str(acts[0].id),
    ).order_by(runtime_models.AgentRun.id).all()
    assert len(runs_a0) == 2
    assert runs_a0[0].status == "failed"
    assert runs_a0[1].status == "queued"
    for blocked_act in acts[1:]:
        assert db.query(runtime_models.AgentRun).filter(
            runtime_models.AgentRun.business_ref_type == "customer_action",
            runtime_models.AgentRun.business_ref_id == str(blocked_act.id),
        ).count() == 1


def test_item5_beijing_day_boundary_resets_share_and_picks_up_prior_pending_actions(db, monkeypatch):
    # Simulate non-UTC+8 host timezone (TZ=UTC) across Beijing midnight:
    # 2026-12-15 23:55:00 Beijing == 2026-12-15 15:55:00 UTC
    # 2026-12-16 00:00:05 Beijing == 2026-12-15 16:00:05 UTC (still Dec 15 in UTC!)
    import time as _time

    had_tz = "TZ" in os.environ
    prev_tz = os.environ.get("TZ")
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(_time, "tzset"):
        _time.tzset()

    try:
        current_bj = {"now": datetime(2026, 12, 15, 23, 55, 0)}
        monkeypatch.setattr(core_time, "beijing_now", lambda: current_bj["now"])
        monkeypatch.setattr(core_time, "beijing_today", lambda: current_bj["now"].date())
        monkeypatch.setattr(orchestration, "beijing_today", lambda: current_bj["now"].date())
        monkeypatch.setattr(orchestration, "beijing_now", lambda: current_bj["now"])
        monkeypatch.setattr(agent_service, "beijing_now", lambda: current_bj["now"])

        settings = _runtime_settings("item5-tz", daily_budget=2_000_000)
        _bind_settings(monkeypatch, settings)
        runtime_seed.seed_default_profiles(db)

        user = _create_user(db, "item5-tz-user", "Sales")
        _grant_role(db, user, "item5_tz_role", ("agent_runtime:invoke", "customer:read"))
        provider = _seed_presets(db)
        cust = _setup_customer_with_fact(db, user, suffix="i5tz")["customer"]
        act = create_action(
            db, customer_id=cust.id, owner_user_id=user.id, profile_version_id=cust.current_profile_version_id,
            action_type="review", thread_group="reorder", priority="high",
            reason="跨日测试", next_action="跟进", suggested_message="Hi",
            policy_version="test-v1", source_type="rule", source_event_ids=(), evidence_fact_ids=(),
            action_date=date(2026, 12, 15),
        )
        # 950,000 tokens consumed on 2026-12-15 Beijing -> only 50,000 left (< 115,000)
        db.add(AiCallLog(
            task_id="agent-run-888888-tz", caller_module="agent_runtime", caller_user_id=user.id,
            preset_name="agent_runtime_repurchase", provider_id=provider.id, provider_type="direct",
            model="deepseek-chat", prompt_snapshot="{}", status="success",
            tokens_used=950_000, usage_detail={"profile_key": "repurchase_risk_analyst"},
            created_at=datetime(2026, 12, 15, 14, 0, 0),
        ))
        db.commit()

        assert orchestration.enqueue_repurchase_runs(db) == 0

        # Cross Beijing 00:00 (still 2026-12-15 in UTC!) -> share resets and picks up Dec 15 pending action
        current_bj["now"] = datetime(2026, 12, 16, 0, 0, 5)
        assert orchestration.enqueue_repurchase_runs(db) == 1
        queued = db.query(runtime_models.AgentRun).filter(
            runtime_models.AgentRun.business_ref_type == "customer_action",
            runtime_models.AgentRun.business_ref_id == str(act.id),
        ).one()
        assert queued.status == "queued"
    finally:
        if had_tz and prev_tz is not None:
            os.environ["TZ"] = prev_tz
        else:
            os.environ.pop("TZ", None)
        if hasattr(_time, "tzset"):
            _time.tzset()
