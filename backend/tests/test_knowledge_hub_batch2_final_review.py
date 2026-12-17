"""Discriminating review-fix tests for Agent Budget (Option A) and Red-Line Payloads."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from decimal import Decimal
import json

import pytest

from app.agent_runtime import (
    models as runtime_models,
    seed as runtime_seed,
    service as runtime_service,
    token_service,
    worker_service as runtime_worker,
)
from app.agent_runtime.schemas import WorkerEventInput
from app.agent_runtime.token_service import decode_run_token
from app.ai import agent_service
from app.ai.models import AiCallLog, AiPreset, AiProvider
from app.auth.models import ArkPermission, ArkRole, ArkRolePermission, ArkUser, ArkUserRole
from app.core import time as core_time
from app.core.config import Settings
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
from app.mcp import knowledge_tools as mcp_knowledge_tools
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
    provider = _seed_presets(db)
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
        for idx in range(max_steps - 1):
            db.add(AiCallLog(
                task_id=f"agent-run-{run.id}-prior-{idx}",
                caller_module="agent_runtime",
                caller_user_id=sales.id,
                preset_name=prof.model_preset,
                provider_id=provider.id,
                provider_type="direct",
                model="deepseek-chat",
                prompt_snapshot="{}",
                status="success",
                tokens_used=10,
                created_at=core_time.beijing_now(),
            ))
        db.commit()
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
    shadow_seq = shadow_claim["next_sequence_no"]
    runtime_worker.append_worker_events(
        db,
        shadow_run.id,
        worker_id="dsh-worker-final",
        lease_token=shadow_claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=shadow_seq, event_id="i4-shadow-start", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=shadow_seq + 1, event_id="i4-shadow-t1", event_type="tool.requested", actor_type="tool", payload={"call_id": "web_1", "tool_name": "fetch_public_page"}),
            WorkerEventInput(sequence_no=shadow_seq + 2, event_id="i4-shadow-t2", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "web_1", "output": {"evidence_refs": [{"source_url": "https://example.co.uk", "source": "fetch_public_page", "tool_call_id": "web_1"}]}}),
        ],
    )
    web_msgs = [
        {"role": "user", "content": "搜索潜在客户"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "web_1", "type": "function", "function": {"name": "mcp__ark__fetch_public_page", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "web_1", "content": json.dumps({"ok": True, "data": {"url": "https://example.co.uk", "text": "Wholesale human hair supplier"}})},
    ]
    est_web_with_tools = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": shadow_prof.system_prompt}, *web_msgs],
        shadow_tools,
    )
    est_web_final = agent_service._estimate_prompt_bytes(
        [{"role": "system", "content": shadow_prof.system_prompt}, *web_msgs, {"role": "user", "content": agent_service._WEB_EVIDENCE_FINAL_STEP_INSTRUCTION}],
        [],
    )
    assert est_web_final < est_web_with_tools
    shadow_run_row = db.get(runtime_models.AgentRun, shadow_run.id)
    shadow_cap = int(shadow_prof.limits_json["max_total_tokens"])
    shadow_run_row.prompt_tokens = shadow_cap - est_web_with_tools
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

    # 3. Any limits_json/policy_json final_step_instruction override is ignored; profile contract governs
    custom_instruction = "CUSTOM_OVERRIDE: emit only verified supplier URLs matching required_output_schema."
    shadow_prof.status = "inactive"
    custom_prof = runtime_models.AgentProfile(
        profile_key="sales_discovery_shadow",
        version=99,
        name="Custom Final Instruction",
        description="override ignored test",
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
        policy_json={
            "read_only": True,
            "shadow_only": True,
            "evidence_required": True,
            "artifact_type": "sales_discovery_shadow_result",
            "final_step_instruction": custom_instruction,
        },
        output_schema=shadow_prof.output_schema,
        status="active",
    )
    db.add(custom_prof)
    db.flush()
    assert agent_service._final_step_instruction(custom_prof) == agent_service._WEB_EVIDENCE_FINAL_STEP_INSTRUCTION
    custom_sess = runtime_service.create_session(
        db,
        {"profile_key": "sales_discovery_shadow", "title": "Custom Override Ignored", "context_type": "sales_shadow", "context_id": "custom-1"},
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
    assert captured["body"]["messages"][-1]["content"] == agent_service._WEB_EVIDENCE_FINAL_STEP_INSTRUCTION
    assert "tools" not in captured["body"]
