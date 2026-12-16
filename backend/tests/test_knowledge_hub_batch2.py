"""Discriminating tests for Enterprise Knowledge Hub Batch 2 (KH-7, KH-3, KH-4)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import os
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.agent_runtime import (
    artifact_service,
    evaluation_service,
    evidence_validation,
    models as runtime_models,
    seed as runtime_seed,
    service as runtime_service,
    worker_service as runtime_worker,
)
from app.agent_runtime.errors import ConflictError
from app.agent_runtime.schemas import ArtifactInput, WorkerEventInput
from app.auth.dependencies import get_current_user
from app.auth.models import ArkPermission, ArkRole, ArkRolePermission, ArkUser, ArkUserRole
from app.bootstrap.seed_knowledge_hub import seed_knowledge_hub_dicts_in_db
from app.core import time as core_time
from app.core.database import get_db
from app.customer.evidence_contract import fact_evidence_content_hash
from app.customer.models import (
    CustomerAccount,
    CustomerAssignment,
    CustomerFact,
    CustomerProfileVersion,
    CustomerSourceRecord,
)
from app.knowledge import (
    ai_prompt_service,
    catalog,
    lifecycle_service,
    metadata_service,
    retrieval,
    router,
    sections,
    service,
)
from app.knowledge.models import (
    KnowledgeAiJob,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
)
from app.knowledge.reply_sources import content_hash
from app.mcp import knowledge_tools as mcp_knowledge_tools
from app.sales_automation import agent_router as sales_agent_router
from app.sales_automation.dependencies import require_sales_agent
from app.system.models import SysDict


@pytest.fixture(autouse=True)
def _reset_caches():
    retrieval.reset_snapshot_cache()
    catalog.reset_catalog_cache()
    yield
    retrieval.reset_snapshot_cache()
    catalog.reset_catalog_cache()


def _heading(level: int, text_str: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text_str}]}


def _para(text_str: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text_str}]}


def _knowledge_client(db, identity: dict) -> TestClient:
    app = FastAPI()
    app.include_router(router.router, prefix="/api/knowledge")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity
    return TestClient(app)


def _actor(user_id: int, *perms: str, roles: list[str] | None = None) -> dict:
    return {
        "sub": str(user_id),
        "roles": roles or [],
        "permissions": list(perms),
    }


def _create_user(db, username: str, real_name: str, *, is_active: bool = True) -> ArkUser:
    row = ArkUser(
        username=username,
        real_name=real_name,
        password_hash="x",
        is_active=is_active,
    )
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------------------
# KH-7: sys_dict seeds, runtime enum injection, metadata freeze & enrichment
# ---------------------------------------------------------------------------


def test_kh7_seed_dicts_idempotent_preserves_admin_edits_and_runtime_options(db):
    admin = _create_user(db, "kh7-admin", "管理员")
    reader = _create_user(db, "kh7-reader", "普通销售")
    db.commit()

    added_first = seed_knowledge_hub_dicts_in_db(db)
    db.commit()
    assert added_first > 0

    ktypes = db.query(SysDict).filter(SysDict.type == "knowledge_type").all()
    assert {row.code for row in ktypes} == {
        "market", "product", "craft", "segment", "persona", "proof",
        "sop", "tier", "asset", "faq", "terms", "redline",
    }
    assert db.query(SysDict).filter(SysDict.type == "knowledge_stopword").count() >= 8

    # Simulate admin renaming one item and deactivating another; re-running seed must preserve both
    market_row = db.query(SysDict).filter(
        SysDict.type == "knowledge_type", SysDict.code == "market",
    ).one()
    market_row.label = "海外市场调研（管理员修订）"
    latam_row = db.query(SysDict).filter(
        SysDict.type == "knowledge_market", SysDict.code == "latam",
    ).one()
    latam_row.is_active = False
    db.commit()

    added_second = seed_knowledge_hub_dicts_in_db(db)
    db.commit()
    assert added_second == 0
    db.refresh(market_row)
    db.refresh(latam_row)
    assert market_row.label == "海外市场调研（管理员修订）"
    assert latam_row.is_active is False

    # Writer sees live DB sys_dict labels (excluding inactive items) + active owner candidates
    client_writer = _knowledge_client(db, _actor(admin.id, "knowledge:read", "knowledge:write"))
    resp_w = client_writer.get("/api/knowledge/meta-options")
    assert resp_w.status_code == 200, resp_w.text
    opts_w = resp_w.json()["data"]
    assert any(
        item["code"] == "market" and item["label"] == "海外市场调研（管理员修订）"
        for item in opts_w["knowledge_type"]
    )
    assert all(item["code"] != "latam" for item in opts_w["knowledge_market"])
    assert any(item["id"] == reader.id for item in opts_w["owners"])

    # Reader without write/admin still reads options for filters, without owner directory
    client_reader = _knowledge_client(db, _actor(reader.id, "knowledge:read"))
    resp_r = client_reader.get("/api/knowledge/meta-options")
    assert resp_r.status_code == 200
    assert resp_r.json()["data"]["owners"] == []

    # AI prompt injects runtime DB enum domains instead of hardcoded strings
    lib = service.create_library(
        db,
        _actor(admin.id, "knowledge:admin"),
        name="产品知识库",
        category="company",
        visibility="all_readers",
    )
    doc = service.create_document(
        db,
        _actor(admin.id, "knowledge:write", "knowledge:admin"),
        lib.id,
        title="色号标准",
        content={"type": "doc", "content": [_para("测试正文")]},
    )
    rev = db.get(KnowledgeRevision, doc.draft_revision_id)
    fake_job = KnowledgeAiJob(
        document_id=doc.id,
        base_revision_id=rev.id,
        profile_id=1,
        owner_user_id=admin.id,
        mode="format",
        config_snapshot={"format_prompt": "保持原文"},
    )
    messages = ai_prompt_service.build_messages(
        fake_job,
        rev,
        [],
        enum_domains=metadata_service.load_prompt_enum_domains(db),
    )
    payload = json.loads(messages[0]["content"].split("\n", 1)[1])
    assert any(
        item["label"] == "海外市场调研（管理员修订）"
        for item in payload["knowledge_taxonomy_domains"]["knowledge_type"]
    )


def test_kh7_meta_validation_disclosure_enrichment_and_pending_fork_flags(db):
    admin = _create_user(db, "kh7-meta-admin", "元数据管理员")
    inactive = _create_user(db, "kh7-inactive", "离职人员", is_active=False)
    db.commit()
    admin_id = _actor(
        admin.id,
        "knowledge:read",
        "knowledge:write",
        "knowledge:review",
        "knowledge:admin",
        "knowledge_disclosure:review",
    )
    lib = service.create_library(db, admin_id, name="元数据测试库", category="company")
    doc = service.create_document(
        db,
        admin_id,
        lib.id,
        title="发帘保养",
        content={"type": "doc", "content": [_heading(2, "洗护口径"), _para("温水轻柔手洗。")]},
    )
    rev1_id = doc.draft_revision_id
    client = _knowledge_client(db, admin_id)

    # 1. Invalid date ordering & inactive owner are rejected cleanly (422)
    bad_dates = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={"valid_from": "2027-05-01", "valid_until": "2027-04-01"},
    )
    assert bad_dates.status_code == 422

    bad_owner = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={"owner_user_id": inactive.id},
    )
    assert bad_owner.status_code == 422

    # 2. Valid update normalizes applicability & aliases and accepts YYYY-MM-DD for review_due_at
    ok_resp = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={
            "knowledge_type": "craft",
            "unit_kind": "rule",
            "authority_level": "policy",
            "applicability": {"markets": [" eu_us ", "eu_us", ""], "customer_types": ["salon"]},
            "review_due_at": "2027-06-30",
            "valid_from": "2026-01-01",
            "valid_until": "2028-12-31",
            "owner_user_id": admin.id,
            "sections": [
                {
                    "section_index": 0,
                    "audience": "customer_request",
                    "aliases": [" wash ", "洗护", "wash"],
                    "en_text": "Wash gently in warm water.",
                    "is_en_verified": True,
                }
            ],
        },
    )
    assert ok_resp.status_code == 200, ok_resp.text
    meta = ok_resp.json()["data"]
    assert meta["applicability"] == {"markets": ["eu_us"], "customer_types": ["salon"]}
    assert meta["sections"][0]["aliases"] == ["wash", "洗护"]
    assert meta["is_pending_revision"] is False

    # 3. Pending revision reports is_pending_revision=True and blocks edits (409)
    app1 = service.submit_document(db, admin_id, doc.id)
    pending_meta = client.get(f"/api/knowledge/revisions/{rev1_id}/meta").json()["data"]
    assert pending_meta["is_pending_revision"] is True
    assert client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={"knowledge_type": "faq"},
    ).status_code == 409

    # 4. Publish creates needs_review disclosure (dual approve only promotes unchanged inherited rows),
    # then explicit approve_disclosure turns disclosure_status into active in GET /meta
    service.approve_request(db, admin_id, app1.id, approve_disclosures=False)
    published_meta = client.get(f"/api/knowledge/revisions/{rev1_id}/meta").json()["data"]
    assert published_meta["is_published"] is True
    assert published_meta["sections"][0]["disclosure_status"] == "needs_review"

    disc = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == doc.id,
        KnowledgeDisclosure.revision_id == rev1_id,
    ).one()
    from app.knowledge import disclosure_service
    disclosure_service.approve_disclosure(db, admin_id, disc.id, is_shareable=True, has_price_authority=False)
    approved_meta = client.get(f"/api/knowledge/revisions/{rev1_id}/meta").json()["data"]
    assert approved_meta["sections"][0]["disclosure_status"] == "active"
    assert approved_meta["sections"][0]["disclosure_is_shareable"] is True

    # 5. Editing published meta auto-forks new draft while keeping published meta active until new draft is approved
    fork_resp = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={"knowledge_type": "faq"},
    )
    assert fork_resp.status_code == 200
    fork_data = fork_resp.json()["data"]
    assert fork_data["forked"] is True
    assert fork_data["revision_id"] != rev1_id
    assert fork_data["is_active"] is False

    pub_row_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == rev1_id,
    ).one()
    assert pub_row_meta.is_active is True
    assert pub_row_meta.knowledge_type == "craft"

    # Submit forked metadata-only revision for approval and approve -> new revision meta becomes active
    app2 = service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, app2.id)
    db.refresh(pub_row_meta)
    assert pub_row_meta.is_active is False
    new_row_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == fork_data["revision_id"],
    ).one()
    assert new_row_meta.is_active is True
    assert new_row_meta.knowledge_type == "faq"
    client.close()


# ---------------------------------------------------------------------------
# KH-3: catalog.list, MCP tools, OpenClaw REST, Agent Runtime v6 & Beijing 00:00
# ---------------------------------------------------------------------------


def _setup_kh3_knowledge_corpus(db):
    admin = _create_user(db, "kh3-admin", "知识管理员")
    reader = _create_user(db, "kh3-reader", "外贸业务员")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    reader_id = _actor(reader.id, "knowledge:read")

    pub_lib = service.create_library(
        db, admin_id, name="公司开放知识库", category="company", visibility="all_readers",
    )
    priv_lib = service.create_library(
        db, admin_id, name="管理层机密库", category="company", visibility="members",
    )
    managed_lib = KnowledgeLibrary(
        name="公告同步库",
        category="company",
        visibility="all_readers",
        managed_by="announcement",
        status="active",
        created_by=admin.id,
    )
    db.add(managed_lib)
    db.flush()

    empty_folder = service.create_folder(db, admin_id, pub_lib.id, title="空目录")
    live_folder = service.create_folder(db, admin_id, pub_lib.id, title="产品工艺目录")
    draft_only_folder = service.create_folder(db, admin_id, pub_lib.id, title="仅草稿目录")

    doc1 = service.create_document(
        db,
        admin_id,
        pub_lib.id,
        parent_id=live_folder.id,
        title="Genius Weft 发质说明",
        content={
            "type": "doc",
            "content": [
                _heading(2, "核心卖点"),
                _para("Super Double Drawn Genius Weft 采用顺发工艺，可冷烫造型。"),
                _heading(2, "禁区红线"),
                _para("禁止向客户承诺 48 小时必定发货。"),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        doc1.draft_revision_id,
        {
            "knowledge_type": "product",
            "authority_level": "policy",
            "applicability": {"markets": ["eu_us"]},
            "sections": [
                {"section_index": 0, "audience": "customer_request", "valid_until": "2026-12-15"},
                {"section_index": 1, "audience": "redline"},
            ],
        },
    )
    app1 = service.submit_document(db, admin_id, doc1.id)
    service.approve_request(db, admin_id, app1.id)
    # Create an unapproved draft with a DIFFERENT title: catalog must NEVER leak draft title
    service.save_document(
        db,
        admin_id,
        doc1.id,
        title="机密未审批草稿标题-切勿泄露",
        content={"type": "doc", "content": [_heading(2, "草稿"), _para("草稿内容")]},
    )

    # Doc in another market + different type for pagination & market filtering
    doc2 = service.create_document(
        db,
        admin_id,
        pub_lib.id,
        parent_id=live_folder.id,
        title="非洲线接发 SOP",
        content={"type": "doc", "content": [_heading(2, "报价流程"), _para("非洲线优先确认 MOQ 50 条。")]},
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        doc2.draft_revision_id,
        {"knowledge_type": "sop", "applicability": {"markets": ["africa"]}},
    )
    service.approve_request(db, admin_id, service.submit_document(db, admin_id, doc2.id).id)

    # Draft-only doc inside draft_only_folder -> folder must be pruned from catalog
    service.create_document(
        db,
        admin_id,
        pub_lib.id,
        parent_id=draft_only_folder.id,
        title="未发布草稿文档",
        content={"type": "doc", "content": [_para("仅草稿")]},
    )

    # Restricted library doc
    priv_doc = service.create_document(
        db,
        admin_id,
        priv_lib.id,
        title="未公开内部折扣底线",
        content={"type": "doc", "content": [_heading(2, "底线"), _para("内部底线 15%。")]},
    )
    service.approve_request(db, admin_id, service.submit_document(db, admin_id, priv_doc.id).id)

    # Managed announcement doc -> excluded from agent/catalog/MCP
    managed_doc = KnowledgeDocument(
        library_id=managed_lib.id,
        node_type="document",
        title="公告标题-应被托管排除",
        status="published",
        created_by=admin.id,
    )
    db.add(managed_doc)
    db.flush()
    mrev = KnowledgeRevision(
        document_id=managed_doc.id,
        version_no=1,
        title="公告标题-应被托管排除",
        content_json={"type": "doc", "content": [_heading(2, "公告"), _para("托管公告 Genius Weft 放假通知")]},
        content_text="公告\n托管公告 Genius Weft 放假通知",
        created_by=admin.id,
    )
    db.add(mrev)
    db.flush()
    managed_doc.published_revision_id = mrev.id
    sections.rebuild_revision_sections(db, managed_doc, mrev)
    db.commit()

    return {
        "admin": admin,
        "reader": reader,
        "admin_id": admin_id,
        "reader_id": reader_id,
        "pub_lib": pub_lib,
        "priv_lib": priv_lib,
        "managed_lib": managed_lib,
        "empty_folder": empty_folder,
        "live_folder": live_folder,
        "draft_only_folder": draft_only_folder,
        "doc1": doc1,
        "doc2": doc2,
        "priv_doc": priv_doc,
        "managed_doc": managed_doc,
    }


def test_kh3_catalog_acl_draft_privacy_pruning_pagination_and_beijing_midnight(db, monkeypatch):
    # Freeze clock to Beijing 2026-12-15 23:30 (+08:00) while simulating non-UTC+8 local TZ
    monkeypatch.setenv("TZ", "America/New_York")
    if hasattr(time, "tzset"):
        time.tzset()

    fake_bj_today = date(2026, 12, 15)
    monkeypatch.setattr(core_time, "beijing_today", lambda: fake_bj_today)
    monkeypatch.setattr(catalog, "beijing_today", lambda: fake_bj_today)
    monkeypatch.setattr(retrieval, "beijing_today", lambda: fake_bj_today)
    monkeypatch.setattr(service, "beijing_today", lambda: fake_bj_today)

    fx = _setup_kh3_knowledge_corpus(db)
    client = _knowledge_client(db, fx["reader_id"])

    resp = client.get("/api/knowledge/catalog")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["type_counts"] == {"product": 1, "sop": 1}
    assert data["truncated"] is False
    lib_ids = [lib["id"] for lib in data["libraries"]]
    assert fx["pub_lib"].id in lib_ids
    assert fx["priv_lib"].id not in lib_ids
    assert fx["managed_lib"].id not in lib_ids

    nodes = data["libraries"][0]["nodes"]
    folder_ids = {n["id"] for n in nodes if n["node_type"] == "folder"}
    doc_titles = {n["id"]: n["title"] for n in nodes if n["node_type"] == "document"}
    assert fx["live_folder"].id in folder_ids
    assert fx["empty_folder"].id not in folder_ids
    assert fx["draft_only_folder"].id not in folder_ids
    # Must show published title, never unapproved draft title
    assert doc_titles[fx["doc1"].id] == "Genius Weft 发质说明"
    assert "机密未审批草稿标题" not in json.dumps(data, ensure_ascii=False)

    # Markets + pagination cursor
    eu = client.get("/api/knowledge/catalog", params={"markets": ["eu_us"]}).json()["data"]
    assert eu["type_counts"] == {"product": 1}
    p1 = client.get("/api/knowledge/catalog", params={"max_docs": 1}).json()["data"]
    assert p1["truncated"] is True and p1["next_cursor"] is not None
    p2 = client.get("/api/knowledge/catalog", params={"max_docs": 1, "cursor": p1["next_cursor"]}).json()["data"]
    assert p2["truncated"] is False and p2["next_cursor"] is None

    # Roll across Beijing 00:00 midnight (2026-12-16 00:00:01 CST == 2026-12-15 16:00:01 UTC):
    # Section 0 of doc1 had valid_until=2026-12-15, while New York date is still Dec 15 -> must expire at Beijing 00:00!
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 16))
    monkeypatch.setattr(catalog, "beijing_today", lambda: date(2026, 12, 16))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 16))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 16))

    rolled_cat = client.get("/api/knowledge/catalog").json()["data"]
    doc1_node = next(n for n in rolled_cat["libraries"][0]["nodes"] if n["id"] == fx["doc1"].id)
    assert [s["section_index"] for s in doc1_node["sections"]] == [1]

    with pytest.raises(service.NotFoundError):
        service.get_document_section(db, fx["reader_id"], fx["doc1"].id, 0, exclude_managed=True)
    client.close()


def test_kh3_mcp_and_sales_automation_section_retrieval_and_references(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    fx = _setup_kh3_knowledge_corpus(db)
    reader_id = fx["reader_id"]

    # MCP search returns Genius Weft section + redline companion, excludes managed & restricted
    mcp_res = json.loads(mcp_knowledge_tools._search(db, reader_id, "Genius Weft"))
    assert mcp_res["ok"] is True
    assert all(item["document_id"] != fx["managed_doc"].id for item in mcp_res["items"])
    assert all(item["document_id"] != fx["priv_doc"].id for item in mcp_res["items"])
    assert any(item["audience"] == "redline" for item in mcp_res["redlines"])
    doc1_pub_rev = fx["doc1"].published_revision_id
    expected_ref = f"knowledge:{fx['doc1'].id}:{doc1_pub_rev}:0"
    assert any(ref["evidence_ref"] == expected_ref for ref in mcp_res["evidence_refs"])

    # MCP document & section reject managed library & non-ACL private library
    assert json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["managed_doc"].id))["ok"] is False
    assert json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["priv_doc"].id))["ok"] is False
    assert json.loads(mcp_knowledge_tools._get_section(db, reader_id, fx["managed_doc"].id, 0))["ok"] is False

    outline_doc = json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["doc1"].id, outline_only=True))
    assert outline_doc["ok"] is True and outline_doc["document"]["content"] == ""
    assert len(outline_doc["document"]["sections_outline"]) == 2

    sec_res = json.loads(mcp_knowledge_tools._get_section(db, reader_id, fx["doc1"].id, 0))
    assert sec_res["ok"] is True
    assert sec_res["section"]["evidence_ref"] == expected_ref
    assert len(sec_res["redlines"]) == 1

    # Sales automation REST endpoints (/agent/knowledge/*) + _validate_knowledge_references
    app = FastAPI()
    app.include_router(sales_agent_router.router, prefix="/api/sales-automation")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_sales_agent] = lambda: {
        **reader_id,
        "permissions": ["sales_automation:invoke", "knowledge:read"],
    }
    sa_client = TestClient(app)

    cat_http = sa_client.get("/api/sales-automation/agent/knowledge/catalog")
    assert cat_http.status_code == 200
    assert all(lib["id"] != fx["managed_lib"].id for lib in cat_http.json()["data"]["libraries"])

    search_http = sa_client.get("/api/sales-automation/agent/knowledge/search", params={"q": "Genius Weft"})
    assert search_http.status_code == 200
    assert any(r["audience"] == "redline" for r in search_http.json()["data"]["redlines"])

    sec_http = sa_client.get(
        "/api/sales-automation/agent/knowledge/sections",
        params={"document_id": fx["doc1"].id, "section_index": 0},
    )
    assert sec_http.status_code == 200
    sec_hash = sec_http.json()["data"]["content_hash"]

    # Valid section reference succeeds; tampered content_hash fails 409; managed doc fails
    sales_agent_router._validate_knowledge_references(db, reader_id, [{
        "document_id": fx["doc1"].id,
        "revision_id": doc1_pub_rev,
        "version_no": 1,
        "section_index": 0,
        "content_hash": sec_hash,
    }])
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as tampered_exc:
        sales_agent_router._validate_knowledge_references(db, reader_id, [{
            "document_id": fx["doc1"].id,
            "revision_id": doc1_pub_rev,
            "version_no": 1,
            "section_index": 0,
            "content_hash": "0" * 64,
        }])
    assert tampered_exc.value.status_code == 409
    with pytest.raises(HTTPException):
        sales_agent_router._validate_knowledge_references(db, reader_id, [{
            "document_id": fx["managed_doc"].id,
            "revision_id": fx["managed_doc"].published_revision_id,
            "version_no": 1,
        }])
    sa_client.close()


def test_kh3_agent_runtime_v6_knowledge_evidence_acl_and_fact_floor(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    runtime_seed.seed_default_profiles(db)
    fx = _setup_kh3_knowledge_corpus(db)
    sales_user = fx["reader"]

    # Grant agent_runtime + customer + knowledge:read to sales_user via ArkRole
    role = ArkRole(name="kh3_agent_user", label="KH3 Agent User")
    db.add(role)
    db.flush()
    existing_perms = {
        row.code: row
        for row in db.query(ArkPermission).filter(
            ArkPermission.code.in_(("agent_runtime:invoke", "customer:read", "knowledge:read"))
        ).all()
    }
    perm_objs = []
    for code in ("agent_runtime:invoke", "customer:read", "knowledge:read"):
        p = existing_perms.get(code)
        if p is None:
            p = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(p)
            db.flush()
        perm_objs.append(p)
    db.add(ArkUserRole(user_id=sales_user.id, role_id=role.id))
    db.add_all([ArkRolePermission(role_id=role.id, permission_id=p.id) for p in perm_objs])

    cust = CustomerAccount(
        customer_code="C-KH3-01",
        display_name="Salon Luxe",
        entity_type="registered_company",
        identity_status="verified",
        relationship_stage="qualified",
        relationship_stage_changed_at=datetime(2026, 8, 1),
        relationship_stage_reason="test",
        record_status="active",
        identity_confidence=1,
        profile_completeness=80,
        profile_input_seq=0,
    )
    db.add(cust)
    db.flush()
    cpv = CustomerProfileVersion(
        customer_id=cust.id,
        version_no=1,
        profile_schema_version="customer_profile_v1",
        canonicalization_version="jcs_v1",
        input_seq=1,
        profile_json={"identity": {"display_name": "Salon Luxe"}},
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
    db.add(CustomerAssignment(
        customer_id=cust.id,
        user_id=sales_user.id,
        assignment_role="primary",
        assignment_status="active",
        assignment_source="manual",
        effective_from=datetime(2026, 8, 1),
        operated_by=sales_user.id,
    ))
    src = CustomerSourceRecord(
        customer_id=cust.id,
        source_system="website",
        source_account_key="global",
        authority_level="official_company",
        source_entity_type="company_page",
        external_record_id="kh3-src-1",
        external_record_key_hash="1" * 64,
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="company_page_v1",
        payload_json={"value": "Salon buyer"},
        content_hash="2" * 64,
        captured_at=datetime(2026, 8, 1),
        processing_status="processed",
    )
    db.add(src)
    db.flush()
    fact = CustomerFact(
        customer_id=cust.id,
        subject_type="customer",
        fact_key="business.industry",
        value_type="string",
        value_json={"value": "Hair salon"},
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
        fact_fingerprint="3" * 64,
        observed_at=datetime(2026, 8, 1),
    )
    db.add(fact)
    db.commit()

    fact_hash = fact_evidence_content_hash(
        fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint,
    )
    sec_info = service.get_document_section(db, fx["reader_id"], fx["doc1"].id, 0, exclude_managed=True)
    kn_ref = sec_info["evidence_ref"]
    kn_hash = sec_info["content_hash"]

    fake_settings = type(
        "Settings",
        (),
        {
            "AGENT_RUNTIME_ENABLED": True,
            "AGENT_RUNTIME_DSH_ENABLED": True,
            "AGENT_RUNTIME_COPILOT_ENABLED": True,
            "AGENT_RUNTIME_REPURCHASE_ENABLED": True,
            "AGENT_RUNTIME_SALES_SHADOW_ENABLED": False,
            "AGENT_RUNTIME_WEB_SEARCH_ENABLED": False,
            "AGENT_RUNTIME_MAX_ACTIVE_PER_USER": 4,
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 12,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 300,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 200_000,
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-run-secret-at-least-32-characters",
            "JWT_SECRET_KEY": "test-jwt-secret-at-least-32-characters",
            "JWT_ALGORITHM": "HS256",
            "AGENT_RUNTIME_WORKER_RUNTIMES_JSON": '{"dsh-worker-01":["dsh"]}',
        },
    )()
    from app.agent_runtime import token_service
    monkeypatch.setattr(runtime_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: fake_settings)

    session = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "KH3", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales_user.id,
    )
    run = runtime_service.create_run(
        db,
        session.id,
        {
            "idempotency_key": "kh3-run-1",
            "input": {"question": "建议跟进方式", "customer_id": cust.id},
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=sales_user.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["kh3_agent_user"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-01", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-01",
        lease_token=claim["lease_token"],
        events=[
            WorkerEventInput(
                sequence_no=claim["next_sequence_no"],
                event_id="start-1",
                event_type="run.started",
                actor_type="runtime",
                payload={"runtime": "dsh"},
            ),
            WorkerEventInput(
                sequence_no=claim["next_sequence_no"] + 1,
                event_id="t1-req",
                event_type="tool.requested",
                actor_type="tool",
                payload={"call_id": "t-fact", "tool_name": "get_customer_facts"},
            ),
            WorkerEventInput(
                sequence_no=claim["next_sequence_no"] + 2,
                event_id="t1-ok",
                event_type="tool.succeeded",
                actor_type="tool",
                payload={
                    "call_id": "t-fact",
                    "output": {
                        "evidence_refs": [{
                            "evidence_ref": f"fact:{fact.id}",
                            "evidence_content_hash": fact_hash,
                            "customer_id": cust.id,
                            "profile_version": 1,
                            "freshness": "current",
                        }],
                    },
                },
            ),
            WorkerEventInput(
                sequence_no=claim["next_sequence_no"] + 3,
                event_id="t2-req",
                event_type="tool.requested",
                actor_type="tool",
                payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"},
            ),
            WorkerEventInput(
                sequence_no=claim["next_sequence_no"] + 4,
                event_id="t2-ok",
                event_type="tool.succeeded",
                actor_type="tool",
                payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}},
            ),
        ],
    )

    profile = db.get(runtime_models.AgentProfile, run.profile_id)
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
    kn_ev = {
        "claim_id": "c-kn",
        "tool_call_id": "t-kn",
        "source": "get_knowledge_section",
        "evidence_ref": kn_ref,
        "evidence_content_hash": kn_hash,
        "audience": "customer_request",
        "authority_level": "policy",
        "freshness": "current",
    }

    # 1. Knowledge-only customer judgment must fail in BOTH validate_claim_evidence and artifact creation
    kn_only_errors = evaluation_service.validate_claim_evidence(
        [kn_ev],
        returned_evidence=[{**sec_info["evidence_refs"][0], "tool_call_id": "t-kn"}],
        customer_id=cust.id,
        profile_version=1,
    )
    assert any("fact:*" in err for err in kn_only_errors)

    with pytest.raises(ConflictError, match="fact:\\*"):
        artifact_service.create_artifact(
            db,
            run,
            profile,
            artifact_type="copilot_answer",
            schema_version=1,
            title="仅知识依据（应拒绝）",
            content={
                "summary": "客户分析",
                "key_findings": [{"text": "只引用公司知识无客户事实", "evidence_call_ids": ["t-kn"]}],
                "risks": [],
                "recommended_actions": [],
                "evidence": [kn_ev],
                "open_questions": [],
            },
            evidence=[kn_ev],
        )

    # 2. Private ACL violation / tainted revision must fail validate_ark_claim_evidence even with a valid fact:*
    priv_sec = service.get_document_section(db, fx["admin_id"], fx["priv_doc"].id, 0, exclude_managed=True)
    priv_kn_ev = {
        "claim_id": "c-priv",
        "tool_call_id": "t-kn",
        "source": "get_knowledge_section",
        "evidence_ref": priv_sec["evidence_ref"],
        "evidence_content_hash": priv_sec["content_hash"],
    }
    acl_errs = evidence_validation.validate_ark_claim_evidence(
        db,
        citations=[fact_ev, priv_kn_ev],
        customer_id=cust.id,
        profile_version=1,
        max_classification="restricted_internal",
        max_visibility="customer_team",
        delegated_identity=artifact_service.delegated_run_identity(db, run),
    )
    assert any("ACL" in err for err in acl_errs)

    # 3. Valid mixed fact:* + knowledge:* passes complete_run cleanly
    completed, artifacts = runtime_worker.complete_run(
        db,
        run.id,
        worker_id="dsh-worker-01",
        lease_token=claim["lease_token"],
        runtime_run_id="kh3-complete",
        artifacts=[
            ArtifactInput(
                artifact_type="copilot_answer",
                title="合规Mixed证据成果",
                content={
                    "summary": "结合客户画像与产品卖点给出跟进方案",
                    "key_findings": [{"text": "客户属于专业沙龙且可推 Genius Weft", "evidence_call_ids": ["t-fact", "t-kn"]}],
                    "risks": [],
                    "recommended_actions": [{"text": "建议先寄送自然黑样品确认", "evidence_call_ids": ["t-fact", "t-kn"]}],
                    "evidence": [fact_ev, kn_ev],
                    "open_questions": [],
                },
                evidence=[fact_ev, kn_ev],
            )
        ],
        steps_used=2,
        prompt_tokens=20,
        completion_tokens=10,
        cost_usd=Decimal("0"),
    )
    assert completed.status == "completed"
    assert len(artifacts) == 1 and artifacts[0].validation_status == "valid"

    # 4. If that knowledge revision is later tainted, validate_ark_claim_evidence immediately rejects it
    lifecycle_service.flag_revision_tainted(db, fx["admin_id"], fx["doc1"].published_revision_id, reason="口径有误")
    tainted_errs = evidence_validation.validate_ark_claim_evidence(
        db,
        citations=[fact_ev, kn_ev],
        customer_id=cust.id,
        profile_version=1,
        max_classification="restricted_internal",
        max_visibility="customer_team",
        delegated_identity=artifact_service.delegated_run_identity(db, run),
    )
    assert any("withdrawn or tainted" in err for err in tainted_errs)

