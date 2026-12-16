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
from app.customer.workbench_models import CustomerDelegation  # noqa: F401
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
    KnowledgeAiProfile,
    KnowledgeAiProfileSource,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeLibraryMember,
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

    # AI prompt omits unused knowledge_taxonomy_domains bloat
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
    messages = ai_prompt_service.build_messages(fake_job, rev, [])
    payload = json.loads(messages[0]["content"].split("\n", 1)[1])
    assert "knowledge_taxonomy_domains" not in payload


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
    mcp_data = mcp_res["data"]
    assert all(item["document_id"] != fx["managed_doc"].id for item in mcp_data["items"])
    assert all(item["document_id"] != fx["priv_doc"].id for item in mcp_data["items"])
    assert any(
        item.get("section_text")
        and set(item.keys()) <= {"evidence_ref", "title", "section_text", "section_text_truncated"}
        for item in mcp_data["redlines"]
    )
    assert any(item["audience"] == "redline" for item in mcp_data["items"])
    doc1_pub_rev = fx["doc1"].published_revision_id
    expected_ref = f"knowledge:{fx['doc1'].id}:{doc1_pub_rev}:0"
    assert any(ref["evidence_ref"] == expected_ref for ref in mcp_data["evidence_refs"])

    # MCP document & section reject managed library & non-ACL private library
    assert json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["managed_doc"].id))["ok"] is False
    assert json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["priv_doc"].id))["ok"] is False
    assert json.loads(mcp_knowledge_tools._get_section(db, reader_id, fx["managed_doc"].id, 0))["ok"] is False

    outline_doc = json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["doc1"].id, outline_only=True))
    assert outline_doc["ok"] is True and outline_doc["data"]["document"]["content"] == ""
    assert len(outline_doc["data"]["document"]["sections_outline"]) == 2

    sec_res = json.loads(mcp_knowledge_tools._get_section(db, reader_id, fx["doc1"].id, 0))
    assert sec_res["ok"] is True
    assert sec_res["data"]["section"]["evidence_ref"] == expected_ref
    assert len(sec_res["data"]["redlines"]) == 1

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
    assert any(
        r.get("section_text")
        and set(r.keys()) <= {"evidence_ref", "title", "section_text", "section_text_truncated"}
        for r in search_http.json()["data"]["redlines"]
    )
    assert any(it["audience"] == "redline" for it in search_http.json()["data"]["items"])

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


# ---------------------------------------------------------------------------
# KH-4: visibility linkage, mail_outreach fix & coverage diagnosis
# ---------------------------------------------------------------------------


def test_kh4_library_visibility_update_acl_linkage_and_generation_bump(db):
    from app.ai.models import AiPreset, AiProvider
    from app.knowledge import ai_job_service
    from app.whatsapp import assistant_knowledge

    admin = _create_user(db, "kh4-admin", "知识管理员")
    reader = _create_user(db, "kh4-reader", "普通业务员")
    db.commit()

    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    reader_id = _actor(reader.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="公司标准话术", category="company", visibility="members")
    dept_lib = service.create_library(db, admin_id, name="外贸二部内部库", category="department", visibility="members")
    managed_lib = KnowledgeLibrary(
        name="系统公告库",
        category="company",
        visibility="all_readers",
        managed_by="announcement",
        status="active",
        created_by=admin.id,
    )
    db.add(managed_lib)
    db.flush()
    db.add(KnowledgeLibraryMember(library_id=managed_lib.id, user_id=admin.id, role="admin", created_by=admin.id))
    db.flush()

    doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="样品政策",
        content={"type": "doc", "content": [_heading(1, "样品规则"), _para("样品按标准单价收费，Kh4VisToken 60天内首单抵扣")]},
    )
    service.submit_document(db, admin_id, doc.id)
    req = service.list_approvals(db, admin_id)[0]
    service.approve_request(db, admin_id, req["id"])
    db.commit()

    provider = AiProvider(name="kh4-p", provider_type="openai", api_base="https://api.example.com", api_key="sk-x", is_enabled=True)
    db.add(provider)
    db.flush()
    preset = AiPreset(
        provider_id=provider.id,
        preset_name="kh4-preset",
        model="gpt-4o-mini",
        system_prompt="s",
        parameters={},
        is_enabled=True,
    )
    db.add(preset)
    db.flush()
    ai_profile = KnowledgeAiProfile(
        name="kh4-ai-prof",
        preset_id=preset.id,
        allow_cross_library=True,
        created_by=admin.id,
    )
    db.add(ai_profile)
    db.flush()
    db.add(KnowledgeAiProfileSource(profile_id=ai_profile.id, library_id=comp_lib.id))
    db.commit()

    reader_client = _knowledge_client(db, reader_id)
    assert reader_client.patch(f"/api/knowledge/libraries/{comp_lib.id}", json={"visibility": "all_readers"}).status_code == 403

    admin_client = _knowledge_client(db, admin_id)
    assert admin_client.patch(f"/api/knowledge/libraries/{dept_lib.id}", json={"visibility": "all_readers"}).status_code == 422
    assert admin_client.patch(f"/api/knowledge/libraries/{managed_lib.id}", json={"visibility": "members"}).status_code == 422

    # Initially members-only: non-member reader sees nothing across catalog, retrieval, assistant, or AI job sources
    assert catalog.list_catalog(db, reader_id)["libraries"] == []
    assert retrieval.search(db, reader_id, "Kh4VisToken") == []
    assert assistant_knowledge.retrieve_sources(db, reader_id, ["Kh4VisToken"]) == []
    assert ai_job_service.allowed_source_library_ids(db, reader_id, ai_profile, dept_lib.id) == []

    gen_before = sections.current_generation(db)
    resp = admin_client.patch(f"/api/knowledge/libraries/{comp_lib.id}", json={"visibility": "all_readers"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["visibility"] == "all_readers"
    assert sections.current_generation(db) > gen_before

    # Immediate linkage across catalog, retrieval, assistant + revalidation, and ai_job_service
    assert [lib["id"] for lib in catalog.list_catalog(db, reader_id)["libraries"]] == [comp_lib.id]
    assert len(retrieval.search(db, reader_id, "Kh4VisToken")) == 1
    sources = assistant_knowledge.retrieve_sources(db, reader_id, ["Kh4VisToken"])
    assert len(sources) == 1
    assert assistant_knowledge.revalidate_sources(db, reader_id, sources, fresh=True) is True
    assert ai_job_service.allowed_source_library_ids(db, reader_id, ai_profile, dept_lib.id) == [comp_lib.id]

    # Toggling back to members immediately revokes all consumers
    resp_off = admin_client.patch(f"/api/knowledge/libraries/{comp_lib.id}", json={"visibility": "members"})
    assert resp_off.status_code == 200
    assert retrieval.search(db, reader_id, "Kh4VisToken") == []
    assert assistant_knowledge.revalidate_sources(db, reader_id, sources, fresh=True) is False
    assert ai_job_service.allowed_source_library_ids(db, reader_id, ai_profile, dept_lib.id) == []


def test_kh4_mail_outreach_excludes_managed_and_rechecks_only_cited_sections(db, monkeypatch):
    from app.mail_outreach import approval_service, generation_service, worker_service
    from app.mail_outreach.context_service import build_outreach_snapshot, verify_cited_knowledge_live
    from app.mail_outreach.errors import MailOutreachError
    from app.mail_outreach.models import MailOutreachMessage, MailOutreachRevision, MailOutreachSendJob
    from app.mail_outreach.schemas import ApproveRequest
    from app.mail_outreach.worker_schemas import HeartbeatRequest
    from tests.mail_outreach_helpers import make_mailbox, seed_graph

    monkeypatch.setattr(core_time, "beijing_today", core_time.beijing_today)
    graph = seed_graph(db)
    graph.fact.value_json = {"focus": "Kh4SampleMoqTerm"}
    role = ArkRole(name="kh4-sales", label="销售")
    db.add(role)
    db.flush()
    for code in ("mail_outreach:write", "knowledge:read", "customer:write", "customer:read_all"):
        perm_row = db.query(ArkPermission).filter(ArkPermission.code == code).first()
        if perm_row is None:
            mod, act = code.split(":", 1)
            perm_row = ArkPermission(code=code, module=mod, action=act, label=code, kind="action")
            db.add(perm_row)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=perm_row.id))
    db.add(ArkUserRole(user_id=graph.user.id, role_id=role.id))

    admin = _create_user(db, "kh4-mo-admin", "知识库管理")
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    sales_id = _actor(graph.user.id, "knowledge:read", "mail_outreach:write", "customer:write", "customer:read_all")

    comp_lib = service.create_library(db, admin_id, name="产品知识库", category="company", visibility="all_readers")
    managed_lib = KnowledgeLibrary(
        name="企业公告通知",
        category="company",
        visibility="all_readers",
        managed_by="announcement",
        status="active",
        created_by=admin.id,
    )
    db.add(managed_lib)
    db.flush()

    ann_doc = KnowledgeDocument(library_id=managed_lib.id, title="假日放假公告", node_type="document", status="published", created_by=admin.id)
    db.add(ann_doc)
    db.flush()
    ann_rev = KnowledgeRevision(document_id=ann_doc.id, version_no=1, title="假日放假公告", content_json={"type": "doc", "content": [_para("SampleMOQAnnouncementTrap 2026放假安排")]}, content_text="SampleMOQAnnouncementTrap 2026放假安排", created_by=admin.id)
    db.add(ann_rev)
    db.flush()
    ann_doc.published_revision_id = ann_rev.id
    sections.ensure_revision_sections(db, ann_doc, ann_rev)

    # Company doc with 2 sections + an unrelated company doc
    doc_sample = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="打样与交期政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "样品政策"),
                _para("Kh4SampleMoqTerm 首单样品支持先付费后抵扣大货"),
                _heading(1, "包装备注"),
                _para("Kh4OtherSectionNote 默认采用中性透明袋包装"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_sample.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    doc_other = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="仓库盘点通知",
        content={"type": "doc", "content": [_heading(1, "盘点"), _para("月底盘点暂停出库一天")]},
    )
    service.submit_document(db, admin_id, doc_other.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # Retrieval excludes managed announcement library and retrieves relevant sample section
    snapshot = build_outreach_snapshot(db, graph.access, sales_id, query_hint="Kh4SampleMoqTerm")
    assert all(item["library_id"] != managed_lib.id for item in snapshot["knowledge_items"])
    sample_items = [item for item in snapshot["knowledge_items"] if item["document_id"] == doc_sample.id and item["section_index"] == 0]
    assert len(sample_items) == 1
    cited_item = sample_items[0]

    # Mock AI returning draft #1 citing ONLY section 0 of doc_sample
    def _chat_cited(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Sample policy for Acme",
                "body_text": "Hi Jane, we can credit the sample cost toward your bulk order.",
                "language": "en",
                "meaning_summary": "说明样品费可在首单抵扣。",
                "angle": "样品合作",
                "cta": "确认样品规格",
                "claims": [
                    {"claim": "客户从事发制品", "fact_id": graph.fact.id, "knowledge_version_id": None},
                    {
                        "claim": "样品费可抵扣首单",
                        "fact_id": None,
                        "knowledge_version_id": cited_item["knowledge_version_id"],
                        "section_index": 0,
                    },
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 1,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_cited)
    draft_cited = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="kh4-cited-001",
    )
    snap_cited = draft_cited["current_revision"]["evidence_snapshot"]
    assert len(snap_cited["cited_knowledge_sections"]) == 1
    assert snap_cited["cited_knowledge_sections"][0]["document_id"] == doc_sample.id
    assert snap_cited["cited_knowledge_sections"][0]["section_index"] == 0
    assert snap_cited["knowledge_version_ids"] == [cited_item["knowledge_version_id"]]

    # Mock AI returning draft #2 with NO knowledge citation (facts only)
    def _chat_uncited(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Quick intro for Acme",
                "body_text": "Hi Jane, reaching out regarding your purchasing plans.",
                "language": "en",
                "meaning_summary": "常规问候。",
                "angle": "初访",
                "cta": "约通话",
                "claims": [{"claim": "客户从事发制品", "fact_id": graph.fact.id, "knowledge_version_id": None}],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 2,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_uncited)
    draft_uncited = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="kh4-uncited-002",
    )
    snap_uncited = draft_uncited["current_revision"]["evidence_snapshot"]
    assert snap_uncited["cited_knowledge_sections"] == []
    assert snap_uncited["knowledge_version_ids"] == []

    # Now mutate the managed announcement AND withdraw uncited doc_other AND edit section 1 of doc_sample
    ann_rev.content_text = "公告已更新"
    lifecycle_service.withdraw_document(db, admin_id, doc_other.id, reason="盘点结束")
    service.save_document(
        db,
        admin_id,
        doc_sample.id,
        title="打样与交期政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "样品政策"),
                _para("Kh4SampleMoqTerm 首单样品支持先付费后抵扣大货"),
                _heading(1, "包装备注"),
                _para("Kh4OtherSectionNote 已改用定制品牌盒包装"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_sample.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # Neither uncited-doc withdrawal, announcement edit, nor sibling-section edit blocks Draft #1 or Draft #2!
    assert verify_cited_knowledge_live(db, sales_id, snap_uncited) is True
    assert verify_cited_knowledge_live(db, sales_id, snap_cited) is True

    mailbox = make_mailbox(db, owner_user_id=graph.user.id)
    approved = approval_service.approve(
        db,
        graph.access,
        sales_id,
        draft_cited["id"],
        ApproveRequest(
            revision_id=draft_cited["current_revision"]["id"],
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=draft_cited["current_revision"]["content_sha256"],
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=1),
            reason="核对无误",
        ),
    )

    # Worker pre-send authorize check also passes cleanly before the cited section changes
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "MAIL_OUTREACH_SEND_ENABLED", True)
    monkeypatch.setattr(get_settings(), "MAIL_OUTREACH_ALLOWED_RECIPIENTS", "jane@acme.com")
    worker_service.heartbeat(db, "worker-1", mailbox.id, HeartbeatRequest(sender_email=mailbox.sender_email, auth_status="active"))
    claimed = worker_service.claim(db, "worker-1", mailbox.id)

    # Now mutate the ACTUAL cited section 0 of doc_sample!
    service.save_document(
        db,
        admin_id,
        doc_sample.id,
        title="打样与交期政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "样品政策"),
                _para("Kh4SampleMoqTerm 样品费不再抵扣首单金额"),
                _heading(1, "包装备注"),
                _para("Kh4OtherSectionNote 已改用定制品牌盒包装"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_sample.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    assert verify_cited_knowledge_live(db, sales_id, snap_cited) is False
    # Draft #2 (no knowledge cited) is STILL unaffected!
    assert verify_cited_knowledge_live(db, sales_id, snap_uncited) is True
    # Worker pre-send check blocks the approved job citing the modified section with knowledge_changed
    job = db.get(MailOutreachSendJob, approved["job"]["id"])
    with pytest.raises(MailOutreachError) as exc_info:
        worker_service.authorize(db, "worker-1", job.id, claimed["fencing_token"])
    assert exc_info.value.error_code == "send_precheck_failed"
    assert "knowledge_changed" in exc_info.value.message
    db.refresh(job)
    assert job.status == "needs_review"


def test_kh4_admin_visibility_diagnosis_endpoint(db):
    from app.mcp.models import MCPToken

    seed_knowledge_hub_dicts_in_db(db)
    runtime_seed.seed_default_profiles(db)

    perm_read = db.query(ArkPermission).filter(ArkPermission.code == "knowledge:read").first()
    if perm_read is None:
        perm_read = ArkPermission(code="knowledge:read", module="knowledge", action="read", label="读取知识库", kind="action")
        db.add(perm_read)
        db.flush()
    role = ArkRole(name="kh4-viewer-role", label="知识只读")
    db.add(role)
    db.flush()
    db.add(ArkRolePermission(role_id=role.id, permission_id=perm_read.id))

    admin = _create_user(db, "kh4-diag-admin", "诊断管理员")
    sales = _create_user(db, "kh4-diag-sales", "张销售")
    db.add(ArkUserRole(user_id=sales.id, role_id=role.id))
    db.flush()

    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    sales_id = _actor(sales.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="产品公共库", category="company", visibility="all_readers")
    priv_lib = service.create_library(db, admin_id, name="管理层策略库", category="company", visibility="members")
    managed_lib = KnowledgeLibrary(
        name="托管公告库",
        category="company",
        visibility="all_readers",
        managed_by="announcement",
        status="active",
        created_by=admin.id,
    )
    db.add(managed_lib)
    db.flush()

    d_prod = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="蕾丝工艺",
        content={"type": "doc", "content": [_heading(1, "Swiss Lace"), _para("透气高强度瑞士蕾丝工艺详情")]},
    )
    metadata_service.put_revision_meta(db, admin_id, d_prod.draft_revision_id, {"knowledge_type": "product"})
    service.submit_document(db, admin_id, d_prod.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    d_sop = service.create_document(
        db,
        admin_id,
        priv_lib.id,
        title="大客审批规则",
        content={"type": "doc", "content": [_heading(1, "特批流程"), _para("需主管审批")]},
    )
    metadata_service.put_revision_meta(db, admin_id, d_sop.draft_revision_id, {"knowledge_type": "sop"})
    service.submit_document(db, admin_id, d_sop.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    db.add(MCPToken(token_hash="c" * 64, user_id=sales.id, label="OpenClaw Mac Mini", is_active=True, created_by=admin.id))
    db.commit()

    non_admin_client = _knowledge_client(db, sales_id)
    assert non_admin_client.get(f"/api/knowledge/admin/visibility?user_id={sales.id}").status_code == 403

    gen_before = sections.current_generation(db)
    admin_client = _knowledge_client(db, admin_id)
    resp = admin_client.get(f"/api/knowledge/admin/visibility?user_id={sales.id}")
    assert resp.status_code == 200, resp.text
    # Pure-read: never mutates generation
    assert sections.current_generation(db) == gen_before

    data = resp.json()["data"]
    assert data["target_user"]["id"] == sales.id
    assert data["target_user"]["has_knowledge_read"] is True

    libs_by_id = {item["id"]: item for item in data["libraries"]}
    assert libs_by_id[comp_lib.id]["accessible"] is True
    assert libs_by_id[comp_lib.id]["access_mode"] == "company_all_readers"
    assert libs_by_id[priv_lib.id]["accessible"] is False
    assert libs_by_id[priv_lib.id]["access_mode"] == "no_access"
    assert libs_by_id[priv_lib.id]["can_add_member"] is True
    assert libs_by_id[managed_lib.id]["searchable_by_agent"] is False
    assert libs_by_id[managed_lib.id]["access_mode"] == "managed_excluded"

    cats = {item["code"]: item for item in data["categories"]}
    assert len(cats) == 12
    assert cats["product"]["coverage_status"] == "covered"
    assert cats["product"]["visible_docs"] == 1
    assert cats["sop"]["coverage_status"] == "blocked_by_acl"
    assert cats["sop"]["total_docs"] == 1 and cats["sop"]["visible_docs"] == 0
    assert cats["faq"]["coverage_status"] == "gap"

    assert data["mcp_tokens"]["active_count"] == 1
    assert data["mcp_tokens"]["tokens"][0]["label"] == "OpenClaw Mac Mini"
    assert "token_hash" not in data["mcp_tokens"]["tokens"][0]

    profiles_by_key = {p["profile_key"]: p for p in data["agent_profiles"]}
    assert profiles_by_key["customer_order_copilot"]["version"] == 6
    assert profiles_by_key["customer_order_copilot"]["has_full_doc_tool"] is False
    assert "list_knowledge_catalog" in profiles_by_key["customer_order_copilot"]["knowledge_tools"]
    assert len(data["channels"]) == 5


def test_b1_v6_profiles_budget_accommodates_real_mcp_tools(db, monkeypatch):
    import asyncio
    from decimal import Decimal
    from app.ai import agent_service
    from app.ai.models import AiPreset, AiProvider
    from app.mcp.server import mcp

    settings = type(
        "Settings",
        (),
        {
            "AGENT_RUNTIME_ENABLED": True,
            "AGENT_RUNTIME_DSH_ENABLED": True,
            "AGENT_RUNTIME_COPILOT_ENABLED": True,
            "AGENT_RUNTIME_REPURCHASE_ENABLED": True,
            "AGENT_RUNTIME_SALES_SHADOW_ENABLED": True,
            "AGENT_RUNTIME_WEB_SEARCH_ENABLED": True,
            "AGENT_RUNTIME_MAX_ACTIVE_PER_USER": 4,
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 20,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 500_000,
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-b1-secret-at-least-32-characters",
            "JWT_SECRET_KEY": "test-b1-jwt-secret-at-least-32-characters",
            "JWT_ALGORITHM": "HS256",
        },
    )()
    monkeypatch.setattr(runtime_service, "get_settings", lambda: settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    owner = _create_user(db, "b1-owner", "B1 Owner")
    cust = CustomerAccount(
        customer_code="C-B1-01",
        display_name="B1 Customer",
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
    provider = AiProvider(name="b1-p", provider_type="direct", api_base="https://models.example/v1", api_type="openai", is_enabled=True)
    db.add(provider)
    db.flush()
    for p_name in ("agent_runtime_copilot", "agent_runtime_repurchase", "agent_runtime_sales_shadow"):
        if db.query(AiPreset).filter(AiPreset.preset_name == p_name).one_or_none() is None:
            db.add(AiPreset(preset_name=p_name, provider_id=provider.id, model="deepseek-chat", system_prompt="", parameters={"max_tokens": 2500}, is_enabled=True))
    db.commit()

    real_tools = [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in asyncio.run(mcp.list_tools())
    ]
    tools_by_name = {item["function"]["name"]: item for item in real_tools}

    for idx, profile_spec in enumerate(runtime_seed.PROFILE_SEEDS):
        profile_key = profile_spec["profile_key"]
        profile = runtime_service.get_active_profile(db, profile_key)
        allowlist = list(profile.tool_allowlist or [])
        assert set(allowlist) <= set(tools_by_name), f"{profile_key} tools missing from MCP server"
        effective_tools = [tools_by_name[name] for name in allowlist]
        run = runtime_models.AgentRun(
            id=1 + idx,
            session_id=1 + idx,
            profile_id=profile.id,
            owner_user_id=owner.id,
            idempotency_key=f"b1-{profile_key}",
            trigger_type="user",
            source_runtime=profile.runtime,
            mode=profile.mode,
            status="running",
            input_json={"customer_id": cust.id, "question": "Analyze customer and cite policy"},
            context_snapshot={},
            prompt_tokens=0,
            completion_tokens=0,
            cost_usd=Decimal("0"),
            steps_used=0,
        )
        desired_output = int((profile.limits_json or {}).get("max_output_tokens") or 0)
        governed_messages = [
            {"role": "system", "content": profile.system_prompt},
            {"role": "user", "content": "请给出带企业知识与客户事实依据的分析。"},
        ]
        allowed_output, reserved_tokens, estimated_prompt = agent_service._reserve_budget(
            db,
            run,
            profile,
            messages=governed_messages,
            tools=effective_tools,
            desired_output_tokens=desired_output,
        )
        assert allowed_output >= min(desired_output, 1500), f"{profile_key} output budget too small: {allowed_output}"
        assert reserved_tokens <= int(profile.limits_json["max_total_tokens"])
        assert estimated_prompt < int(profile.limits_json["max_total_tokens"]) - desired_output


def test_b2_v6_delegation_readiness_and_guard_accept_knowledge_tools(db, monkeypatch):
    from app.ai.models import AiPreset, AiProvider
    from app.core.config import get_settings
    from app.customer import delegation_guard_service, delegation_service
    from app.customer.pcw_models import CustomerWorkItem

    settings = get_settings()
    for key, value in {
        "AGENT_RUNTIME_ENABLED": True,
        "AGENT_RUNTIME_COPILOT_ENABLED": True,
        "AGENT_RUNTIME_DSH_ENABLED": True,
        "AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON": '{"worker-b2":"' + "b" * 64 + '"}',
        "AGENT_RUNTIME_WORKER_RUNTIMES_JSON": '{"worker-b2":["dsh"]}',
        "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-b2-secret-at-least-32-characters",
    }.items():
        monkeypatch.setattr(settings, key, value)

    runtime_seed.seed_default_profiles(db)
    owner = _create_user(db, "b2-owner", "B2 Owner")
    role = ArkRole(name="b2_delegation_role", label="B2 Role")
    db.add(role)
    db.flush()
    perms = ["customer:read", "customer_pcw:read", "customer_pcw:write", "agent_runtime:invoke", "knowledge:read"]
    for code in perms:
        p = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if p is None:
            p = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(p)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=p.id))
    db.add(ArkUserRole(user_id=owner.id, role_id=role.id))

    cust = CustomerAccount(
        customer_code="C-B2-01",
        display_name="B2 Customer",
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
    db.add(CustomerAssignment(
        customer_id=cust.id,
        user_id=owner.id,
        assignment_role="primary",
        assignment_status="active",
        assignment_source="manual",
        effective_from=datetime(2026, 8, 1),
        operated_by=owner.id,
    ))
    work_item = CustomerWorkItem(
        customer_id=cust.id,
        business_key="inquiry_sla:b2:1",
        business_cycle="cycle-1",
        work_type="inquiry",
        title="B2 delegation readiness check",
    )
    db.add(work_item)
    provider = AiProvider(name="b2-p", provider_type="direct", api_base="https://models.example/v1", api_type="openai", is_enabled=True)
    db.add(provider)
    db.flush()
    if db.query(AiPreset).filter(AiPreset.preset_name == "agent_runtime_copilot").one_or_none() is None:
        db.add(AiPreset(preset_name="agent_runtime_copilot", provider_id=provider.id, model="deepseek-chat", system_prompt="", parameters={"max_tokens": 2500}, is_enabled=True))
    db.commit()

    ready = delegation_service.readiness(db)
    assert ready["status"] == "ready", f"unexpected gaps: {ready['gaps']}"
    assert "缺少只读准备型 Agent 配置" not in ready["gaps"]

    user = {"sub": str(owner.id), "permissions": perms, "roles": [role.name]}
    created = delegation_service.create_delegation(
        db,
        user,
        work_item.id,
        {"goal": "Prepare reply using knowledge + customer facts", "scope": "prepare", "expected_item_version": work_item.row_version},
        "b2-delegate-key-0001",
    )
    assert created["delegation"]["state"] == "active"
    run = db.get(runtime_models.AgentRun, created["delegation"]["last_run_id"])
    assert run is not None
    delegation_guard_service.guard_run(db, run)
    delegation_guard_service.guard_runtime_run(db, run)


def test_b3_artifact_adoption_passes_delegated_identity_for_knowledge(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    runtime_seed.seed_default_profiles(db)
    fx = _setup_kh3_knowledge_corpus(db)
    sales_user = fx["reader"]

    role = ArkRole(name="b3_agent_user", label="B3 Role")
    db.add(role)
    db.flush()
    for code in ("agent_runtime:invoke", "customer:read", "knowledge:read"):
        p = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if p is None:
            p = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(p)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=p.id))
    db.add(ArkUserRole(user_id=sales_user.id, role_id=role.id))

    cust = CustomerAccount(
        customer_code="C-B3-01",
        display_name="B3 Salon",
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
        profile_json={"identity": {"display_name": "B3 Salon"}},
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
        external_record_id="b3-src-1",
        external_record_key_hash="4" * 64,
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="company_page_v1",
        payload_json={"value": "B3 buyer"},
        content_hash="5" * 64,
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
        fact_fingerprint="6" * 64,
        observed_at=datetime(2026, 8, 1),
    )
    db.add(fact)
    db.commit()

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
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-b3-secret-at-least-32-characters",
            "JWT_SECRET_KEY": "test-b3-jwt-secret-at-least-32-characters",
            "JWT_ALGORITHM": "HS256",
            "AGENT_RUNTIME_WORKER_RUNTIMES_JSON": '{"dsh-worker-b3":["dsh"]}',
        },
    )()
    from app.agent_runtime import token_service
    monkeypatch.setattr(runtime_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: fake_settings)

    sec_info = service.get_document_section(db, fx["reader_id"], fx["doc1"].id, 0, exclude_managed=True)
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)

    session = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "B3", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales_user.id,
    )
    run = runtime_service.create_run(
        db,
        session.id,
        {"idempotency_key": "b3-run-1", "input": {"question": "建议方案", "customer_id": cust.id}, "business_ref_type": "customer", "business_ref_id": str(cust.id)},
        user_id=sales_user.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["b3_agent_user"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-b3", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-b3",
        lease_token=claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id="b3-start", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=claim["next_sequence_no"] + 1, event_id="b3-t1-req", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
            WorkerEventInput(
                sequence_no=claim["next_sequence_no"] + 2,
                event_id="b3-t1-ok",
                event_type="tool.succeeded",
                actor_type="tool",
                payload={"call_id": "t-fact", "output": {"evidence_refs": [{"evidence_ref": f"fact:{fact.id}", "evidence_content_hash": fact_hash, "customer_id": cust.id, "profile_version": 1, "freshness": "current"}]}},
            ),
            WorkerEventInput(sequence_no=claim["next_sequence_no"] + 3, event_id="b3-t2-req", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"}),
            WorkerEventInput(sequence_no=claim["next_sequence_no"] + 4, event_id="b3-t2-ok", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}}),
        ],
    )
    fact_ev = {"claim_id": "c-f", "tool_call_id": "t-fact", "source": "get_customer_facts", "evidence_ref": f"fact:{fact.id}", "evidence_content_hash": fact_hash, "customer_id": cust.id, "profile_version": 1, "freshness": "current"}
    kn_ev = {"claim_id": "c-k", "tool_call_id": "t-kn", "source": "get_knowledge_section", "evidence_ref": sec_info["evidence_ref"], "evidence_content_hash": sec_info["content_hash"], "audience": "customer_request", "authority_level": "policy", "freshness": "current"}
    _, artifacts = runtime_worker.complete_run(
        db,
        run.id,
        worker_id="dsh-worker-b3",
        lease_token=claim["lease_token"],
        runtime_run_id="b3-complete",
        artifacts=[
            ArtifactInput(
                artifact_type="copilot_answer",
                title="B3 Artifact",
                content={
                    "summary": "Summary",
                    "key_findings": [{"text": "Finding", "evidence_call_ids": ["t-fact", "t-kn"]}],
                    "risks": [],
                    "recommended_actions": [],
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
    adopted = artifact_service.decide_artifact(
        db,
        artifact_id=artifacts[0].id,
        user_id=sales_user.id,
        decision="accepted",
        note="adopt with knowledge",
        can_read_all=False,
    )
    assert adopted.decision_status == "accepted"


def test_b4_pending_draft_on_published_doc_keeps_knowledge_citation_valid(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    fx = _setup_kh3_knowledge_corpus(db)
    sec_info = service.get_document_section(db, fx["reader_id"], fx["doc1"].id, 0, exclude_managed=True)

    # Save and submit a v2 draft on already-published doc1 -> doc1.status == "pending", published_revision_id stays v1
    service.save_document(
        db,
        fx["admin_id"],
        fx["doc1"].id,
        title=fx["doc1"].title,
        content={"type": "doc", "content": [_heading(1, "草稿更新"), _para("v2 pending update")]},
    )
    service.submit_document(db, fx["admin_id"], fx["doc1"].id)
    db.commit()
    db.refresh(fx["doc1"])
    assert fx["doc1"].status == "pending"
    assert fx["doc1"].published_revision_id is not None

    cust = CustomerAccount(
        customer_code="C-B4-01",
        display_name="B4 Salon",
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
    src = CustomerSourceRecord(
        customer_id=cust.id,
        source_system="website",
        source_account_key="global",
        authority_level="official_company",
        source_entity_type="company_page",
        external_record_id="b4-src-1",
        external_record_key_hash="7" * 64,
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="company_page_v1",
        payload_json={"value": "B4 buyer"},
        content_hash="8" * 64,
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
        value_json={"value": "Salon"},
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
        fact_fingerprint="9" * 64,
        observed_at=datetime(2026, 8, 1),
    )
    db.add(fact)
    db.commit()

    fact_ev = {
        "claim_id": "c-f",
        "tool_call_id": "t-fact",
        "source": "get_customer_facts",
        "evidence_ref": f"fact:{fact.id}",
        "evidence_content_hash": fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint),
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
    }
    errs = evidence_validation.validate_ark_claim_evidence(
        db,
        citations=[fact_ev, kn_ev],
        customer_id=cust.id,
        profile_version=1,
        max_classification="restricted_internal",
        max_visibility="customer_team",
        delegated_identity=fx["reader_id"],
    )
    assert errs == []


def test_b5_mcp_knowledge_tools_canonical_envelope_and_worker_event(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    runtime_seed.seed_default_profiles(db)
    fx = _setup_kh3_knowledge_corpus(db)
    reader_id = fx["reader_id"]

    cat_payload = json.loads(mcp_knowledge_tools._catalog(db, reader_id))
    assert cat_payload["ok"] is True
    assert isinstance(cat_payload.get("data"), dict)
    assert cat_payload["data"]["evidence_refs"] == []

    search_payload = json.loads(mcp_knowledge_tools._search(db, reader_id, "Genius Weft"))
    assert search_payload["ok"] is True
    assert isinstance(search_payload.get("data"), dict)
    assert len(search_payload["data"]["evidence_refs"]) >= 1

    sec_payload = json.loads(mcp_knowledge_tools._get_section(db, reader_id, fx["doc1"].id, 0))
    assert sec_payload["ok"] is True
    assert isinstance(sec_payload.get("data"), dict)
    assert len(sec_payload["data"]["evidence_refs"]) == 2
    assert any(r["evidence_ref"] == sec_payload["data"]["section"]["evidence_ref"] for r in sec_payload["data"]["evidence_refs"])

    doc_payload = json.loads(mcp_knowledge_tools._get_document(db, reader_id, fx["doc1"].id, outline_only=True))
    assert doc_payload["ok"] is True
    assert isinstance(doc_payload.get("data"), dict)
    assert doc_payload["data"]["evidence_refs"] == []

    # Real MCP tool outputs must validate under WorkerEventInput and record onto an AgentRun
    sales_user = fx["reader"]
    role = ArkRole(name="b5_agent_user", label="B5 Role")
    db.add(role)
    db.flush()
    for code in ("agent_runtime:invoke", "customer:read", "knowledge:read"):
        p = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if p is None:
            p = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(p)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=p.id))
    db.add(ArkUserRole(user_id=sales_user.id, role_id=role.id))
    cust = CustomerAccount(
        customer_code="C-B5-01",
        display_name="B5 Salon",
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
    db.add(CustomerAssignment(
        customer_id=cust.id,
        user_id=sales_user.id,
        assignment_role="primary",
        assignment_status="active",
        assignment_source="manual",
        effective_from=datetime(2026, 8, 1),
        operated_by=sales_user.id,
    ))
    db.commit()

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
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-b5-secret-at-least-32-characters",
            "JWT_SECRET_KEY": "test-b5-jwt-secret-at-least-32-characters",
            "JWT_ALGORITHM": "HS256",
            "AGENT_RUNTIME_WORKER_RUNTIMES_JSON": '{"dsh-worker-b5":["dsh"]}',
        },
    )()
    from app.agent_runtime import token_service
    monkeypatch.setattr(runtime_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: fake_settings)

    session = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "B5", "context_type": "customer", "context_id": str(cust.id)},
        user_id=sales_user.id,
    )
    run = runtime_service.create_run(
        db,
        session.id,
        {"idempotency_key": "b5-run-1", "input": {"question": "目录", "customer_id": cust.id}, "business_ref_type": "customer", "business_ref_id": str(cust.id)},
        user_id=sales_user.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["b5_agent_user"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-b5", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-b5",
        lease_token=claim["lease_token"],
        events=[
            WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id="b5-start", event_type="run.started", actor_type="runtime", payload={}),
            WorkerEventInput(sequence_no=claim["next_sequence_no"] + 1, event_id="b5-cat-req", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-cat", "tool_name": "list_knowledge_catalog"}),
            WorkerEventInput(sequence_no=claim["next_sequence_no"] + 2, event_id="b5-cat-ok", event_type="tool.succeeded", actor_type="tool", payload={"call_id": "t-cat", "output": cat_payload["data"]}),
        ],
    )
    assert db.query(runtime_models.AgentEvent).filter_by(run_id=run.id, event_type="tool.succeeded").count() == 1


def test_b11_b12_catalog_specs_logs_and_permissions(db, monkeypatch, caplog, capsys):
    import logging
    from app.invoice import catalog_specs

    assert catalog_specs.can_read_spec_vocabulary({"roles": [], "permissions": ["knowledge:read"]}) is False
    assert catalog_specs.can_read_spec_vocabulary({"roles": [], "permissions": ["invoice:read"]}) is True

    monkeypatch.setattr(catalog_specs, "sa_inspect", lambda *_a, **_kw: type("I", (), {"has_table": lambda *_: False})())
    monkeypatch.setattr("app.whatsapp_translation.reply_catalog.catalog_rules", lambda *_a: (_ for _ in ()).throw(RuntimeError("boom-rules")))
    monkeypatch.setattr(catalog_specs, "_lookup_specs_unlocked", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom-lookup")))

    with caplog.at_level(logging.WARNING):
        res = catalog_specs.list_catalog_spec_vocabulary(
            db,
            {"roles": [], "permissions": ["invoice:read"]},
            terms=["Genius"],
        )
    assert res["status"] == "unavailable"
    assert res["series_rules"] == []
    assert "catalog_rules failed" in caplog.text
    assert "_lookup_specs_unlocked failed" in caplog.text
    out = capsys.readouterr().out
    assert "[catalog_specs] catalog_rules failed" in out
    assert "[catalog_specs] okki_products spec lookup failed" in out


def test_b13_b14_mcp_openclaw_caps_outline_validity_catalog_cache_and_dt_tz(db, monkeypatch):
    from zoneinfo import ZoneInfo

    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    admin = _create_user(db, "b14-admin", "管理员")
    sales = _create_user(db, "b14-sales", "销售")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    sales_id = _actor(sales.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="原始公司库名", category="company", visibility="all_readers")
    dept_lib = service.create_library(db, admin_id, name="部门私有库", category="department", visibility="members")
    service.replace_members(db, admin_id, dept_lib.id, [{"user_id": sales.id, "role": "viewer"}])

    # Company doc with >5 sections & many redlines + 1 expired section + 1 future section
    blocks = []
    for i in range(6):
        blocks.append(_heading(1, f"红线 {i}"))
        blocks.append(_para(f"B13DenseToken 红线约束规则 {i} " + ("长文本内容" * 40)))
    blocks.extend([
        _heading(1, "有效条款"),
        _para("B13DenseToken 正常可执行回答。"),
        _heading(1, "已过期节标题"),
        _para("B13DenseToken 过期条款内容。"),
        _heading(1, "未生效节标题"),
        _para("B13DenseToken 未来条款内容。"),
    ])
    doc = service.create_document(db, admin_id, comp_lib.id, title="综合政策", content={"type": "doc", "content": blocks})
    sec_meta_payload = [{"section_index": i, "audience": "redline"} for i in range(6)]
    sec_meta_payload.append({"section_index": 7, "valid_until": "2026-12-01"})
    sec_meta_payload.append({"section_index": 8, "valid_from": "2026-12-30"})
    metadata_service.put_revision_meta(db, admin_id, doc.draft_revision_id, {"sections": sec_meta_payload})
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    dept_doc = service.create_document(
        db,
        admin_id,
        dept_lib.id,
        title="部门文档",
        content={"type": "doc", "content": [_heading(1, "部门章"), _para("仅部门可见")]},
    )
    service.submit_document(db, admin_id, dept_doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # B14.5: catalog no longer shadows built-in `list`
    assert not hasattr(catalog, "list")

    # B14.4: catalog cache refreshes on library rename
    cat1 = catalog.list_catalog(db, sales_id)
    assert cat1["libraries"][0]["name"] == "原始公司库名"
    comp_lib.name = "重命名公司库"
    db.flush()
    cat2 = catalog.list_catalog(db, sales_id)
    assert cat2["libraries"][0]["name"] == "重命名公司库"

    # B14.6: outline_only excludes expired/not-yet-valid section titles
    pub = service.get_published_document(db, sales_id, doc.id, outline_only=True)
    outline_titles = [s["title"] for s in pub["sections_outline"]]
    assert "有效条款" in outline_titles
    assert "已过期节标题" not in outline_titles
    assert "未生效节标题" not in outline_titles

    # B13: MCP search_knowledge & get_knowledge_section cap redlines <= 3 and total bytes <= 12000
    raw_search = mcp_knowledge_tools._search(db, sales_id, "B13DenseToken", 10)
    assert len(raw_search.encode("utf-8")) <= mcp_knowledge_tools.MAX_MCP_KNOWLEDGE_BYTES
    s_data = json.loads(raw_search)["data"]
    assert len(s_data["redlines"]) <= 3
    assert all("section_text" not in item for item in s_data["items"])
    assert all(bool(item.get("section_text")) for item in s_data["redlines"])

    raw_sec = mcp_knowledge_tools._get_section(db, sales_id, doc.id, 6)
    assert len(raw_sec.encode("utf-8")) <= mcp_knowledge_tools.MAX_MCP_KNOWLEDGE_BYTES
    assert len(json.loads(raw_sec)["data"]["redlines"]) <= 3

    # B1 + catalog _agent_run max_docs cap
    run_identity = {**sales_id, "_agent_run": {"run_id": 1}}
    run_cat = json.loads(mcp_knowledge_tools._catalog(db, run_identity, max_docs=200))
    assert run_cat["ok"] is True

    # B14.1 & B14.2: OpenClaw /documents/{id} & /sections forbid department library without writing audit rows!
    from app.knowledge.models import KnowledgeAuditLog
    app = FastAPI()
    app.include_router(sales_agent_router.router, prefix="/api/sales-automation")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_sales_agent] = lambda: {**sales_id, "permissions": ["sales_automation:invoke", "knowledge:read"]}
    sa_client = TestClient(app)
    try:
        audit_before = db.query(KnowledgeAuditLog).count()
        assert sa_client.get(f"/api/sales-automation/agent/knowledge/sections?document_id={dept_doc.id}&section_index=0").status_code == 403
        assert sa_client.get(f"/api/sales-automation/agent/knowledge/documents/{dept_doc.id}").status_code == 403
        assert db.query(KnowledgeAuditLog).count() == audit_before

        oc_search = sa_client.get("/api/sales-automation/agent/knowledge/search", params={"q": "B13DenseToken"})
        assert oc_search.status_code == 200
        assert len(oc_search.content) <= 16_500
    finally:
        sa_client.close()

    # B14.13: _parse_dt_opt converts offsets to UTC+8 naive regardless of host timezone
    monkeypatch.setenv("TZ", "America/New_York")
    if hasattr(time, "tzset"):
        time.tzset()
    try:
        assert metadata_service._parse_dt_opt("2026-08-01T10:30:00Z") == datetime(2026, 8, 1, 18, 30, 0)
        assert metadata_service._parse_dt_opt("2026-08-01T10:30:00+02:00") == datetime(2026, 8, 1, 16, 30, 0)
        aware_ny = datetime(2026, 8, 1, 6, 0, 0, tzinfo=ZoneInfo("America/New_York"))
        assert metadata_service._parse_dt_opt(aware_ny) == datetime(2026, 8, 1, 18, 0, 0)
    finally:
        monkeypatch.delenv("TZ", raising=False)
        if hasattr(time, "tzset"):
            time.tzset()

    # B14.14: validate knowledge_type against active sys_dict
    seed_knowledge_hub_dicts_in_db(db)
    db.commit()
    with pytest.raises(service.ValidationError, match="knowledge_type"):
        metadata_service.put_revision_meta(db, admin_id, doc.published_revision_id, {"knowledge_type": "invalid_type_xyz"})
    # Disabled sys_dict type is also rejected
    row_m = db.query(SysDict).filter(SysDict.type == "knowledge_type", SysDict.code == "market").one()
    row_m.is_active = False
    db.commit()
    with pytest.raises(service.ValidationError, match="knowledge_type"):
        metadata_service.put_revision_meta(db, admin_id, doc.published_revision_id, {"knowledge_type": "market"})


def _seed_mail_outreach_knowledge_fixture(db, *, query_token: str = "B6OutreachToken"):
    from tests.mail_outreach_helpers import seed_graph

    graph = seed_graph(db)
    graph.fact.value_json = {"focus": query_token}
    role = ArkRole(name=f"mo-role-{query_token}", label="销售")
    db.add(role)
    db.flush()
    for code in ("mail_outreach:write", "knowledge:read", "customer:write", "customer:read_all"):
        perm_row = db.query(ArkPermission).filter(ArkPermission.code == code).first()
        if perm_row is None:
            mod, act = code.split(":", 1)
            perm_row = ArkPermission(code=code, module=mod, action=act, label=code, kind="action")
            db.add(perm_row)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=perm_row.id))
    db.add(ArkUserRole(user_id=graph.user.id, role_id=role.id))

    admin = _create_user(db, f"mo-adm-{query_token}", "知识管理员")
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    sales_id = _actor(graph.user.id, "knowledge:read", "mail_outreach:write", "customer:write", "customer:read_all")
    comp_lib = service.create_library(db, admin_id, name=f"公司库-{query_token}", category="company", visibility="all_readers")
    return graph, admin_id, sales_id, comp_lib


def test_b6_mail_outreach_metadata_only_redline_blocks_approval_and_presend(db, monkeypatch):
    from app.mail_outreach import approval_service, generation_service, worker_service
    from app.mail_outreach.context_service import build_outreach_snapshot, verify_cited_knowledge_live
    from app.mail_outreach.errors import MailOutreachError
    from app.mail_outreach.models import MailOutreachMessage, MailOutreachRevision, MailOutreachSendJob
    from app.mail_outreach.schemas import ApproveRequest
    from app.mail_outreach.worker_schemas import HeartbeatRequest
    from tests.mail_outreach_helpers import make_mailbox

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="B6RedlineMeta")
    doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="B6 样品政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "样品抵扣"),
                _para("B6RedlineMeta 首单达到 30 套可抵扣样品费"),
                _heading(1, "常规包装"),
                _para("B6RedlineMeta 默认中性包装发货"),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        doc.draft_revision_id,
        {"sections": [{"section_index": 0, "audience": "customer_request"}]},
    )
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    snap = build_outreach_snapshot(db, graph.access, sales_id, query_hint="B6RedlineMeta")
    sec0 = next(it for it in snap["knowledge_items"] if it["document_id"] == doc.id and it["section_index"] == 0)
    assert sec0["audience"] == "customer_request"

    def _chat_ok(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Sample credit offer",
                "body_text": "Hi Jane, we can apply sample fee credit on qualifying orders.",
                "language": "en",
                "meaning_summary": "说明样品抵扣规则。",
                "angle": "样品",
                "cta": "确认需求",
                "claims": [
                    {"claim": "客户从事发制品", "fact_id": graph.fact.id, "knowledge_version_id": None, "section_index": None, "evidence_ref": None},
                    {
                        "claim": "首单达标可抵扣样品费",
                        "fact_id": None,
                        "knowledge_version_id": sec0["knowledge_version_id"],
                        "section_index": 0,
                        "evidence_ref": sec0["evidence_ref"],
                    },
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 1,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_ok)
    draft = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="b6-draft-001",
    )
    frozen_snap = draft["current_revision"]["evidence_snapshot"]
    assert frozen_snap["cited_knowledge_sections"][0]["audience"] == "customer_request"
    assert verify_cited_knowledge_live(db, sales_id, frozen_snap) is True

    # Approve before metadata change so we also test worker pre-send authorize check
    mailbox = make_mailbox(db, owner_user_id=graph.user.id)
    approved = approval_service.approve(
        db,
        graph.access,
        sales_id,
        draft["id"],
        ApproveRequest(
            revision_id=draft["current_revision"]["id"],
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=draft["current_revision"]["content_sha256"],
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=1),
            reason="核对无误",
        ),
    )
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "MAIL_OUTREACH_SEND_ENABLED", True)
    monkeypatch.setattr(get_settings(), "MAIL_OUTREACH_ALLOWED_RECIPIENTS", "jane@acme.com")
    worker_service.heartbeat(db, "worker-1", mailbox.id, HeartbeatRequest(sender_email=mailbox.sender_email, auth_status="active"))
    claimed = worker_service.claim(db, "worker-1", mailbox.id)

    # Metadata-only fork: same body content_hash, but section 0 is switched to audience="redline"
    forked = metadata_service.put_revision_meta(
        db,
        admin_id,
        doc.published_revision_id,
        {"sections": [{"section_index": 0, "audience": "redline"}]},
    )
    assert forked["forked"] is True
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # Live re-check MUST fail even though content_hash did not change!
    assert verify_cited_knowledge_live(db, sales_id, frozen_snap) is False

    # Pre-send worker authorize MUST block with knowledge_changed
    job = db.get(MailOutreachSendJob, approved["job"]["id"])
    with pytest.raises(MailOutreachError) as send_exc:
        worker_service.authorize(db, "worker-1", job.id, claimed["fencing_token"])
    assert send_exc.value.error_code == "send_precheck_failed"
    assert "knowledge_changed" in send_exc.value.message

    # Fresh approval on a draft citing that frozen snapshot MUST also fail with knowledge_changed
    approval_service.revoke(db, graph.access, sales_id, draft["id"], "recheck")
    re_draft = generation_service.create_human_revision(
        db, graph.access, sales_id, draft["id"], {"subject": "Sample credit offer updated"},
    )
    assert "claim_evidence_dropped" in [f["code"] for f in re_draft["current_revision"]["risk_flags"]]
    # Even directly testing approval with old frozen snapshot rejects via verify_cited_knowledge_live
    draft_msg = db.get(MailOutreachMessage, draft["id"])
    draft_rev = db.get(MailOutreachRevision, draft["current_revision"]["id"])
    draft_msg.current_revision_id = draft_rev.id
    draft_msg.status = "draft"
    db.flush()
    with pytest.raises(MailOutreachError) as app_exc:
        approval_service.approve(
            db,
            graph.access,
            sales_id,
            draft["id"],
            ApproveRequest(
                revision_id=draft_rev.id,
                mailbox_binding_id=mailbox.id,
                expected_content_sha256=draft_rev.content_sha256,
                scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
                reason="retry",
            ),
        )
    assert app_exc.value.error_code == "knowledge_changed"


def test_b7_mail_outreach_claim_evidence_ref_and_revision_only_behaviour(db, monkeypatch):
    from app.mail_outreach import generation_service
    from app.mail_outreach.context_service import build_outreach_snapshot, verify_cited_knowledge_live

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="B7ClaimRef")
    doc_multi = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="B7 多段文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "B7ClaimRef 首单规则"),
                _para("B7ClaimRef 首单至少 20 件起订"),
                _heading(1, "B7ClaimRef 发货规则"),
                _para("B7ClaimRef 常规 3 个工作日发出"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_multi.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    snap = build_outreach_snapshot(db, graph.access, sales_id, query_hint="B7ClaimRef")
    doc_items = [it for it in snap["knowledge_items"] if it["document_id"] == doc_multi.id]
    assert len(doc_items) == 2
    rev_id = doc_items[0]["knowledge_version_id"]

    # 1. Ambiguous revision-only claim (no evidence_ref / section_index when >1 section in snapshot) is dropped
    def _chat_rev_only(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Order terms",
                "body_text": "Hi Jane, sharing our order rules.",
                "language": "en",
                "meaning_summary": "只传修订号。",
                "angle": "合作",
                "cta": "确认",
                "claims": [
                    {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
                    {"claim": "模糊修订引用", "fact_id": None, "knowledge_version_id": rev_id},
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 1,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_rev_only)
    ambig_draft = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="b7-ambig-001",
    )
    assert "claim_evidence_dropped" in [f["code"] for f in ambig_draft["current_revision"]["risk_flags"]]
    assert ambig_draft["current_revision"]["evidence_snapshot"]["cited_knowledge_sections"] == []

    # 2. Explicit evidence_ref binds only that section (editing sibling section does NOT invalidate)
    sec0 = next(it for it in doc_items if it["section_index"] == 0)

    def _chat_ref(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Exact ref offer",
                "body_text": "Hi Jane, MOQ starts from 20 pcs.",
                "language": "en",
                "meaning_summary": "精确引用第 0 段。",
                "angle": "合作",
                "cta": "确认",
                "claims": [
                    {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
                    {"claim": "首单 20 件起订", "fact_id": None, "knowledge_version_id": None, "evidence_ref": sec0["evidence_ref"]},
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 2,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_ref)
    exact_draft = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="b7-exact-002",
    )
    cited = exact_draft["current_revision"]["evidence_snapshot"]["cited_knowledge_sections"]
    assert len(cited) == 1
    assert cited[0]["section_index"] == 0
    assert cited[0]["knowledge_version_id"] == rev_id

    # Edit sibling section 1 only
    service.save_document(
        db,
        admin_id,
        doc_multi.id,
        title="B7 多段文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "B7ClaimRef 首单规则"),
                _para("B7ClaimRef 首单至少 20 件起订"),
                _heading(1, "B7ClaimRef 发货规则"),
                _para("B7ClaimRef 改为 5 个工作日发出"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_multi.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()
    assert verify_cited_knowledge_live(db, sales_id, exact_draft["current_revision"]["evidence_snapshot"]) is True

    # 3. Single-section unique snapshot hit with revision-only claim normalizes to that sole section
    doc_single = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="B7 单段命中",
        content={
            "type": "doc",
            "content": [
                _heading(1, "唯一命中段"),
                _para("B7UniqueSoleToken 专属手工钩织质保"),
                _heading(1, "无关附注"),
                _para("其他内部仓库流程"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_single.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()
    graph.fact.value_json = {"focus": "B7UniqueSoleToken"}
    db.flush()
    snap_single = build_outreach_snapshot(db, graph.access, sales_id)
    sole_rev_id = next(it["knowledge_version_id"] for it in snap_single["knowledge_items"] if it["document_id"] == doc_single.id)

    def _chat_single_rev(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Craft warranty",
                "body_text": "Hi Jane, we provide hand-tied craft warranty.",
                "language": "en",
                "meaning_summary": "单段唯一命中。",
                "angle": "品质",
                "cta": "回复",
                "claims": [
                    {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
                    {"claim": "手工钩织质保", "fact_id": None, "knowledge_version_id": sole_rev_id},
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 3,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_single_rev)
    single_draft = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="b7-single-003",
    )
    assert "claim_evidence_dropped" not in [f["code"] for f in single_draft["current_revision"]["risk_flags"]]
    sole_cited = single_draft["current_revision"]["evidence_snapshot"]["cited_knowledge_sections"]
    assert len(sole_cited) == 1 and sole_cited[0]["section_index"] == 0


def test_b8_mail_outreach_manual_edit_validates_unchanged_claims_with_frozen_sections(db, monkeypatch):
    from app.mail_outreach import approval_service, generation_service
    from app.mail_outreach.schemas import ApproveRequest
    from tests.mail_outreach_helpers import make_mailbox

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="B8FrozenEdit")
    doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="B8 手工钩织政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "核心工艺"),
                _para("B8FrozenEdit 瑞士蕾丝采用手工单根钩织工艺"),
                _heading(1, "备注"),
                _para("普通出货备注"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    from app.mail_outreach.context_service import build_outreach_snapshot
    snap = build_outreach_snapshot(db, graph.access, sales_id, query_hint="B8FrozenEdit")
    sec0 = next(it for it in snap["knowledge_items"] if it["document_id"] == doc.id and it["section_index"] == 0)

    def _chat_b8(db_arg, **kwargs):
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Swiss Lcae introduction for Acme",
                "body_text": "Hi Jane, our Swiss lace uses hand-knotted craft.",
                "language": "en",
                "meaning_summary": "介绍手工钩织工艺。",
                "angle": "工艺",
                "cta": "约沟通",
                "claims": [
                    {"claim": "客户从事发制品", "fact_id": graph.fact.id, "knowledge_version_id": None},
                    {
                        "claim": "瑞士蕾丝采用手工单根钩织",
                        "fact_id": None,
                        "knowledge_version_id": sec0["knowledge_version_id"],
                        "section_index": 0,
                        "evidence_ref": sec0["evidence_ref"],
                    },
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 1,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_b8)
    draft = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="b8-draft-001",
    )

    # 1. Edit sibling section 1 of the cited doc (produces rev 2) AND flood retrieval with 10 higher-scoring docs
    #    so the cited doc falls completely out of fresh top-8 retrieval!
    service.save_document(
        db,
        admin_id,
        doc.id,
        title="B8 手工钩织政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "核心工艺"),
                _para("B8FrozenEdit 瑞士蕾丝采用手工单根钩织工艺"),
                _heading(1, "备注"),
                _para("已修改的备注段内容"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    for idx in range(10):
        flood_doc = service.create_document(
            db,
            admin_id,
            comp_lib.id,
            title=f"B8FrozenEdit 热门指南 {idx}",
            content={"type": "doc", "content": [_heading(1, f"B8FrozenEdit {idx}"), _para("B8FrozenEdit " * 8)]},
        )
        service.submit_document(db, admin_id, flood_doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # 2. Salesperson fixes typo in subject ("Lcae" -> "Lace") without modifying claims
    edited = generation_service.create_human_revision(
        db,
        graph.access,
        sales_id,
        draft["id"],
        {"subject": "Swiss Lace introduction for Acme"},
    )
    edit_rev = edited["current_revision"]
    assert edit_rev["subject"] == "Swiss Lace introduction for Acme"
    assert [f["code"] for f in edit_rev["risk_flags"]] == []
    assert len(edit_rev["claims"]) == 2
    assert len(edit_rev["evidence_snapshot"]["cited_knowledge_sections"]) == 1
    assert edit_rev["evidence_snapshot"]["cited_knowledge_sections"][0]["document_id"] == doc.id

    # Approval still succeeds cleanly
    mailbox = make_mailbox(db, owner_user_id=graph.user.id)
    approved = approval_service.approve(
        db,
        graph.access,
        sales_id,
        draft["id"],
        ApproveRequest(
            revision_id=edit_rev["id"],
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=edit_rev["content_sha256"],
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
            reason="拼写修正",
        ),
    )
    assert approved["message_status"] == "approved"


def test_b9_mail_outreach_separates_redline_constraints_and_drops_redline_claims(db, monkeypatch):
    from app.mail_outreach import generation_service
    from app.mail_outreach.context_service import build_outreach_snapshot

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="B9RedlineSplit")
    doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="B9 发制品口径",
        content={
            "type": "doc",
            "content": [
                _heading(1, "红线禁止承诺"),
                _para("B9RedlineSplit 严禁向客户承诺 48 小时必达或免退货费"),
                _heading(1, "对外标准卖点"),
                _para("B9RedlineSplit 采用 100% 真人发丝并支持色板比对"),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        doc.draft_revision_id,
        {"sections": [
            {"section_index": 0, "audience": "redline"},
            {"section_index": 1, "audience": "customer_request"},
        ]},
    )
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    snap = build_outreach_snapshot(db, graph.access, sales_id, query_hint="B9RedlineSplit")
    assert all(it["audience"] != "redline" for it in snap["knowledge_items"])
    assert any(it["section_index"] == 1 for it in snap["knowledge_items"])
    assert len(snap["knowledge_constraints"]) == 1
    redline_item = snap["knowledge_constraints"][0]
    assert redline_item["audience"] == "redline"
    assert redline_item["section_index"] == 0

    captured_prompt = {}

    def _chat_redline_claim(db_arg, **kwargs):
        captured_prompt.update(json.loads(kwargs["messages"][0]["content"]))
        return {
            "content": json.dumps({
                "ready": True,
                "missing_requirements": [],
                "subject": "Fast delivery offer",
                "body_text": "Hi Jane, we guarantee 48h delivery.",
                "language": "en",
                "meaning_summary": "误用红线作为对外承诺。",
                "angle": "交期",
                "cta": "下单",
                "claims": [
                    {"claim": "客户从事发制品", "fact_id": graph.fact.id, "knowledge_version_id": None},
                    {
                        "claim": "支持 48 小时必达",
                        "fact_id": None,
                        "knowledge_version_id": redline_item["knowledge_version_id"],
                        "section_index": 0,
                        "evidence_ref": redline_item["evidence_ref"],
                    },
                ],
                "risk_flags": [],
            }, ensure_ascii=False),
            "log_id": 1,
        }

    monkeypatch.setattr("app.mail_outreach.generation_service.chat", _chat_redline_claim)
    draft = generation_service.generate_draft(
        db,
        graph.access,
        sales_id,
        customer_id=graph.customer.id,
        contact_id=graph.contact.id,
        contact_point_id=graph.point.id,
        relationship_goal="first_intro",
        request_key="b9-redline-001",
    )
    assert all(it["audience"] != "redline" for it in captured_prompt["knowledge_items"])
    assert len(captured_prompt["knowledge_constraints"]) == 1
    assert "claim_evidence_dropped" in [f["code"] for f in draft["current_revision"]["risk_flags"]]
    assert all(c.get("evidence_ref") != redline_item["evidence_ref"] for c in draft["current_revision"]["claims"])
    assert draft["current_revision"]["evidence_snapshot"]["cited_knowledge_sections"] == []


def test_b14_mail_outreach_empty_cited_sections_fail_closed_and_worker_skips_retrieval(db, monkeypatch):
    from app.mail_outreach import approval_service, worker_service
    from app.mail_outreach.context_service import verify_cited_knowledge_live
    from app.mail_outreach.models import MailOutreachMessage, MailOutreachRevision, MailOutreachSendJob
    from app.mail_outreach.schemas import ApproveRequest
    from app.mail_outreach.worker_schemas import HeartbeatRequest
    from tests.mail_outreach_helpers import make_draft, make_mailbox

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="B14EmptyCited")
    doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="B14 政策",
        content={"type": "doc", "content": [_heading(1, "规则"), _para("B14EmptyCited 条款")]},
    )
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    assert verify_cited_knowledge_live(
        db,
        sales_id,
        {"cited_knowledge_sections": None, "knowledge_version_ids": []},
    ) is False
    assert verify_cited_knowledge_live(
        db,
        sales_id,
        {"cited_knowledge_sections": [], "knowledge_version_ids": [doc.published_revision_id + 9999]},
    ) is False
    assert verify_cited_knowledge_live(
        db,
        sales_id,
        {"cited_knowledge_sections": [], "knowledge_version_ids": [doc.published_revision_id]},
    ) is True
    assert verify_cited_knowledge_live(
        db,
        sales_id,
        {"cited_knowledge_sections": [], "knowledge_version_ids": []},
    ) is True

    # Worker pre-send recheck must NOT run an unused knowledge retrieval per mail
    message, revision = make_draft(db, graph)
    revision.evidence_snapshot_json = {
        "profile_version_id": graph.profile.id,
        "fact_fingerprints": [],
        "cited_knowledge_sections": [],
        "knowledge_version_ids": [],
        "contact_point_id": graph.point.id,
        "email": "jane@acme.com",
    }
    db.flush()
    mailbox = make_mailbox(db, owner_user_id=graph.user.id)
    approved = approval_service.approve(
        db,
        graph.access,
        sales_id,
        message.id,
        ApproveRequest(
            revision_id=revision.id,
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=revision.content_sha256,
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=1),
            reason="ok",
        ),
    )
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "MAIL_OUTREACH_SEND_ENABLED", True)
    monkeypatch.setattr(get_settings(), "MAIL_OUTREACH_ALLOWED_RECIPIENTS", "jane@acme.com")
    worker_service.heartbeat(db, "worker-1", mailbox.id, HeartbeatRequest(sender_email=mailbox.sender_email, auth_status="active"))
    claimed = worker_service.claim(db, "worker-1", mailbox.id)

    monkeypatch.setattr(
        retrieval,
        "search",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("worker precheck must not run retrieval.search")),
    )
    job = db.get(MailOutreachSendJob, approved["job"]["id"])
    auth_payload = worker_service.authorize(db, "worker-1", job.id, claimed["fencing_token"])
    assert auth_payload["to"] == "jane@acme.com"


def test_b10_visibility_diagnosis_projects_scalar_columns_and_prefetches_memberships(db):
    from sqlalchemy import event

    from app.knowledge import visibility_service

    admin = _create_user(db, "b10-admin", "B10 管理员")
    target = _create_user(db, "b10-target", "B10 目标用户")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")

    for i in range(6):
        lib = service.create_library(db, admin_id, name=f"B10 测试库 {i}", category="company", visibility="members")
        service.replace_members(db, admin_id, lib.id, [{"user_id": target.id, "role": "viewer"}])
        doc = service.create_document(
            db,
            admin_id,
            lib.id,
            title=f"B10 文档 {i}",
            content={"type": "doc", "content": [_heading(1, f"章节 {i}"), _para("超长正文 " * 200)]},
        )
        service.submit_document(db, admin_id, doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    executed_sql: list[str] = []
    engine = db.get_bind()

    def _capture_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        executed_sql.append(statement)

    event.listen(engine, "before_cursor_execute", _capture_sql)
    try:
        report = visibility_service.get_visibility_diagnosis(db, admin_id, target_user_id=target.id)
    finally:
        event.remove(engine, "before_cursor_execute", _capture_sql)

    assert len(report["libraries"]) == 6
    member_queries = [sql for sql in executed_sql if "ark_knowledge_library_members" in sql]
    assert len(member_queries) <= 4, f"expected prefetched membership queries, got {len(member_queries)}: {member_queries}"

    rev_doc_queries = [sql for sql in executed_sql if "ark_knowledge_revisions" in sql]
    assert rev_doc_queries
    for sql in rev_doc_queries:
        for heavy_col in ("content_md", "content_html", "extracted_text", "content_json", "summary"):
            assert heavy_col not in sql, f"heavy column {heavy_col} projected in visibility query: {sql}"


def test_b14_visibility_member_without_platform_read_searchable_users_atomic_add_and_library_audit(db, monkeypatch):
    from app.knowledge import visibility_service
    from app.knowledge.models import KnowledgeAuditLog

    admin = _create_user(db, "b14v-admin", "权限管理员")
    no_read_user = _create_user(db, "b14v-noread", "无平台读权限成员")
    alice = _create_user(db, "b14v-alice", "爱丽丝")
    bob = _create_user(db, "b14v-bob", "鲍勃")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")

    monkeypatch.setattr(visibility_service, "get_user_roles", lambda _user: [])
    monkeypatch.setattr(
        visibility_service,
        "get_user_permissions",
        lambda user: (
            ["knowledge:read"]
            if user.id == alice.id
            else ([] if user.id == no_read_user.id else ["knowledge:read", "invoice:read"])
        ),
    )

    lib = service.create_library(db, admin_id, name="原始私有库", category="department", visibility="members")
    service.replace_members(
        db,
        admin_id,
        lib.id,
        [
            {"user_id": admin.id, "role": "admin"},
            {"user_id": no_read_user.id, "role": "viewer"},
            {"user_id": alice.id, "role": "editor"},
        ],
    )

    # Member lacking platform knowledge:read must NOT appear accessible, and catalog_specs uses invoice perms only
    diag_no_read = visibility_service.get_visibility_diagnosis(db, admin_id, target_user_id=no_read_user.id)
    assert diag_no_read["libraries"][0]["accessible"] is False
    assert diag_no_read["libraries"][0]["access_mode"] == "missing_platform_read"

    diag_read_only = visibility_service.get_visibility_diagnosis(db, admin_id, target_user_id=alice.id)
    tools_by_name = {item["name"]: item for item in diag_read_only["tools"]}
    assert tools_by_name["list_product_catalog_specs"]["permitted_for_user"] is False

    # update_library audit records old & new name and visibility
    comp = service.create_library(db, admin_id, name="原公司库", category="company", visibility="members")
    service.update_library(db, admin_id, comp.id, name="新公司库", visibility="all_readers")
    audit_row = (
        db.query(KnowledgeAuditLog)
        .filter(KnowledgeAuditLog.library_id == comp.id, KnowledgeAuditLog.action == "update_library")
        .order_by(KnowledgeAuditLog.id.desc())
        .first()
    )
    assert audit_row is not None
    assert audit_row.detail["old_name"] == "原公司库"
    assert audit_row.detail["new_name"] == "新公司库"
    assert audit_row.detail["old_visibility"] == "members"
    assert audit_row.detail["new_visibility"] == "all_readers"

    # Server-side searchable account dropdown & owner candidates + atomic add_member HTTP endpoint
    client = _knowledge_client(db, admin_id)
    try:
        vis_resp = client.get("/api/knowledge/admin/visibility", params={"user_q": "b14v-bob"})
        assert vis_resp.status_code == 200
        vis_users = vis_resp.json()["data"]["users"]
        assert [u["id"] for u in vis_users] == [bob.id]

        meta_resp = client.get("/api/knowledge/meta-options", params={"owner_q": "爱丽丝"})
        assert meta_resp.status_code == 200
        meta_owners = meta_resp.json()["data"]["owners"]
        assert [o["id"] for o in meta_owners] == [alice.id]

        meta_with_selected = client.get("/api/knowledge/meta-options", params={"owner_id": bob.id})
        assert meta_with_selected.status_code == 200
        assert any(o["id"] == bob.id for o in meta_with_selected.json()["data"]["owners"])

        # POST add_member adds bob without touching alice's editor role, and does not downgrade alice
        add_bob = client.post(f"/api/knowledge/libraries/{lib.id}/members", json={"user_id": bob.id, "role": "viewer"})
        assert add_bob.status_code == 200
        assert add_bob.json()["data"]["added"] is True

        noop_alice = client.post(f"/api/knowledge/libraries/{lib.id}/members", json={"user_id": alice.id, "role": "viewer"})
        assert noop_alice.status_code == 200
        assert noop_alice.json()["data"]["already_member"] is True
        assert noop_alice.json()["data"]["role"] == "editor"

        members_after = {m["user_id"]: m["role"] for m in service.list_members(db, admin_id, lib.id)}
        assert members_after == {admin.id: "admin", alice.id: "editor", no_read_user.id: "viewer", bob.id: "viewer"}
    finally:
        client.close()


def test_b14_parse_dt_opt_real_subprocess_non_utc8_tz_and_beijing_midnight():
    import subprocess
    import sys

    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    script = """
import os, time
if hasattr(time, "tzset"):
    time.tzset()
from datetime import datetime
from app.knowledge.metadata_service import _parse_dt_opt

assert _parse_dt_opt(None) is None
assert _parse_dt_opt("2026-12-15") == datetime(2026, 12, 15, 0, 0, 0)
assert _parse_dt_opt("2026-12-15T16:00:00Z") == datetime(2026, 12, 16, 0, 0, 0)
assert _parse_dt_opt("2026-12-15T23:30:00-05:00") == datetime(2026, 12, 16, 12, 30, 0)
assert _parse_dt_opt("2026-12-15T00:00:00") == datetime(2026, 12, 15, 0, 0, 0)
"""
    env = {**os.environ, "TZ": "America/New_York", "PYTHONPATH": backend_root}
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert proc.returncode == 0, f"stderr={proc.stderr} stdout={proc.stdout}"


def test_a4_startup_backfill_respects_scheduler_enabled_flag():
    from pathlib import Path

    main_py = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(encoding="utf-8")
    assert "if settings.SCHEDULER_ENABLED:" in main_py
    assert "trigger_startup_section_backfill()" in main_py


def test_r3_item1_legacy_mail_draft_edit_and_mixed_verification(db):
    from app.mail_outreach import approval_service, generation_service
    from app.mail_outreach.context_service import build_outreach_snapshot, verify_cited_knowledge_live
    from app.mail_outreach.errors import MailOutreachError
    from app.mail_outreach.schemas import ApproveRequest
    from tests.mail_outreach_helpers import make_draft, make_mailbox

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="R3LegacyDraft")
    doc_multi = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R3Legacy 多段制度",
        content={
            "type": "doc",
            "content": [
                _heading(1, "首段规范"),
                _para("R3LegacyDraft 定制订单生产周期 15 天"),
                _heading(1, "二段补充"),
                _para("R3LegacyDraft 加急订单需提前确认排期"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_multi.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    doc_single = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R3Legacy 单段升级",
        content={
            "type": "doc",
            "content": [
                _heading(1, "唯一命中段"),
                _para("R3SingleUpgradeToken 免费提供色卡对比样"),
                _heading(1, "无关仓库说明"),
                _para("仓库盘点时间每月最后一天"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_single.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    doc_x2 = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R3Mixed 历史文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "历史条款一"),
                _para("R3MixedToken 支持定制长度混装"),
                _heading(1, "历史条款二"),
                _para("R3MixedToken 支持定制克重规格"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_x2.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    doc_y = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R3Mixed 段落文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "现代引用段"),
                _para("R3MixedSectionY 采用 100% 真人发丝"),
                _heading(1, "现代无关段"),
                _para("常规包装备注"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_y.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    mailbox = make_mailbox(db, owner_user_id=graph.user.id)

    # 1. Legacy draft (no cited_knowledge_sections, multi-section X) + subject-only edit -> approvable
    rev_multi = doc_multi.published_revision_id
    legacy_claims = [
        {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
        {"claim": "定制周期 15 天", "fact_id": None, "knowledge_version_id": rev_multi},
    ]
    msg_multi, rev1_multi = make_draft(db, graph, subject="Old Subject", body_text="Body text", claims=legacy_claims)
    rev1_multi.evidence_snapshot_json = {
        "profile_version_id": graph.profile.id,
        "fact_fingerprints": [{"fact_id": graph.fact.id, "fact_fingerprint": graph.fact.fact_fingerprint}],
        "knowledge_version_ids": [rev_multi],
        "contact_point_id": graph.point.id,
        "email": "jane@acme.com",
    }
    db.flush()

    edited_multi = generation_service.create_human_revision(
        db,
        graph.access,
        sales_id,
        msg_multi.id,
        {"subject": "New Subject"},
    )
    edit_multi_rev = edited_multi["current_revision"]
    assert "cited_knowledge_sections" not in edit_multi_rev["evidence_snapshot"]
    assert edit_multi_rev["evidence_snapshot"]["knowledge_version_ids"] == [rev_multi]
    assert len(edit_multi_rev["claims"]) == 2

    approved_multi = approval_service.approve(
        db,
        graph.access,
        sales_id,
        msg_multi.id,
        ApproveRequest(
            revision_id=edit_multi_rev["id"],
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=edit_multi_rev["content_sha256"],
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
            reason="主题微调",
        ),
    )
    assert approved_multi["message_status"] == "approved"
    approval_service.revoke(db, graph.access, sales_id, msg_multi.id, "test cleanup")

    # Withdrawing legacy X must block verification and approval
    lifecycle_service.withdraw_document(db, admin_id, doc_multi.id, reason="政策废止")
    db.commit()
    assert verify_cited_knowledge_live(db, sales_id, edit_multi_rev["evidence_snapshot"]) is False
    msg_multi_2, rev2_multi = make_draft(db, graph, subject="Withdrawn Check", body_text="Body", claims=legacy_claims)
    rev2_multi.evidence_snapshot_json = dict(edit_multi_rev["evidence_snapshot"])
    db.flush()
    with pytest.raises(MailOutreachError) as exc_withdrawn:
        approval_service.approve(
            db,
            graph.access,
            sales_id,
            msg_multi_2.id,
            ApproveRequest(
                revision_id=rev2_multi.id,
                mailbox_binding_id=mailbox.id,
                expected_content_sha256=rev2_multi.content_sha256,
                scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
                reason="应阻断",
            ),
        )
    assert exc_withdrawn.value.error_code == "knowledge_changed"

    # 2. Legacy draft whose X maps to one section in retrieval snapshot still keeps revision-level contract on edit
    graph.fact.value_json = {"focus": "R3SingleUpgradeToken"}
    db.flush()
    rev_single = doc_single.published_revision_id
    single_claims = [
        {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
        {"claim": "免费提供色卡", "fact_id": None, "knowledge_version_id": rev_single},
    ]
    msg_single, rev1_single = make_draft(db, graph, subject="Single Old", body_text="Single body", claims=single_claims)
    rev1_single.evidence_snapshot_json = {
        "profile_version_id": graph.profile.id,
        "fact_fingerprints": [{"fact_id": graph.fact.id, "fact_fingerprint": graph.fact.fact_fingerprint}],
        "knowledge_version_ids": [rev_single],
        "contact_point_id": graph.point.id,
        "email": "jane@acme.com",
    }
    db.flush()

    edited_single = generation_service.create_human_revision(
        db,
        graph.access,
        sales_id,
        msg_single.id,
        {"subject": "Single New"},
    )
    edit_single_rev = edited_single["current_revision"]
    carried_claim = edit_single_rev["claims"][1]
    assert "section_index" not in carried_claim
    assert "evidence_ref" not in carried_claim
    assert "cited_knowledge_sections" not in edit_single_rev["evidence_snapshot"]
    assert edit_single_rev["evidence_snapshot"]["knowledge_version_ids"] == [rev_single]
    approved_single = approval_service.approve(
        db,
        graph.access,
        sales_id,
        msg_single.id,
        ApproveRequest(
            revision_id=edit_single_rev["id"],
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=edit_single_rev["content_sha256"],
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
            reason="旧版契约保持可审批",
        ),
    )
    assert approved_single["message_status"] == "approved"
    approval_service.revoke(db, graph.access, sales_id, msg_single.id, "test cleanup")

    # 3. Mixed legacy (doc_x2) + section-level (doc_y sec 0): both must be checked
    graph.fact.value_json = {"focus": "R3MixedToken R3MixedSectionY"}
    db.flush()
    snap_y = build_outreach_snapshot(db, graph.access, sales_id, query_hint="R3MixedSectionY")
    y_sec0 = next(it for it in snap_y["knowledge_items"] if it["document_id"] == doc_y.id and it["section_index"] == 0)
    rev_x2 = doc_x2.published_revision_id
    rev_y = doc_y.published_revision_id
    mixed_claims = [
        {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
        {"claim": "混装规格", "fact_id": None, "knowledge_version_id": rev_x2},
        {
            "claim": "真人发丝",
            "fact_id": None,
            "knowledge_version_id": rev_y,
            "section_index": 0,
            "evidence_ref": y_sec0["evidence_ref"],
        },
    ]
    msg_mixed, rev1_mixed = make_draft(db, graph, subject="Mixed Old", body_text="Mixed body", claims=mixed_claims)
    rev1_mixed.evidence_snapshot_json = {
        "profile_version_id": graph.profile.id,
        "fact_fingerprints": [{"fact_id": graph.fact.id, "fact_fingerprint": graph.fact.fact_fingerprint}],
        "cited_knowledge_sections": [
            {
                "library_id": comp_lib.id,
                "document_id": doc_y.id,
                "knowledge_version_id": rev_y,
                "section_index": 0,
                "content_hash": y_sec0["content_hash"],
                "audience": y_sec0["audience"],
            }
        ],
        "knowledge_version_ids": sorted([rev_x2, rev_y]),
        "contact_point_id": graph.point.id,
        "email": "jane@acme.com",
    }
    db.flush()

    edited_mixed = generation_service.create_human_revision(
        db,
        graph.access,
        sales_id,
        msg_mixed.id,
        {"subject": "Mixed New"},
    )
    edit_mixed_rev = edited_mixed["current_revision"]
    mixed_snap = edit_mixed_rev["evidence_snapshot"]
    assert len(mixed_snap["cited_knowledge_sections"]) == 1
    assert mixed_snap["cited_knowledge_sections"][0]["document_id"] == doc_y.id
    assert mixed_snap["knowledge_version_ids"] == sorted([rev_x2, rev_y])
    assert verify_cited_knowledge_live(db, sales_id, mixed_snap) is True

    # Mutate cited doc_y section 0 while doc_x2 is still live -> blocked
    bad_y_snap = {
        **mixed_snap,
        "cited_knowledge_sections": [{**mixed_snap["cited_knowledge_sections"][0], "content_hash": "0" * 64}],
    }
    assert verify_cited_knowledge_live(db, sales_id, bad_y_snap) is False

    # Withdraw legacy rev_x2 while doc_y sec 0 remains intact -> mixed verify & approval MUST fail
    lifecycle_service.withdraw_document(db, admin_id, doc_x2.id, reason="历史版本下架")
    db.commit()
    assert verify_cited_knowledge_live(db, sales_id, mixed_snap) is False
    with pytest.raises(MailOutreachError) as exc_mixed:
        approval_service.approve(
            db,
            graph.access,
            sales_id,
            msg_mixed.id,
            ApproveRequest(
                revision_id=edit_mixed_rev["id"],
                mailbox_binding_id=mailbox.id,
                expected_content_sha256=edit_mixed_rev["content_sha256"],
                scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
                reason="混用撤回阻断",
            ),
        )
    assert exc_mixed.value.error_code == "knowledge_changed"


def test_r3_item2_7_agent_redline_full_text_and_snippet_first_trimming(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    admin = _create_user(db, "r3-i2-admin", "管理员")
    reader = _create_user(db, "r3-i2-reader", "读者")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    reader_id = _actor(reader.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="R3 红线全文测试库", category="company", visibility="all_readers")
    trailing_cond = "除非质检确认存在工厂钩织缺陷并由售后主管书面签批，否则一律不得免除海外退货运费。"
    long_redline_body = (
        "R3RedlineFullToken " + ("售后退换货必须严格核对发丝批次、原包装封条与签收时效记录，禁止客服擅自口头免除费用。" * 12)
        + trailing_cond
    )
    assert len(long_redline_body) > 450

    doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R3 退货红线政策",
        content={
            "type": "doc",
            "content": [
                _heading(1, "红线禁止条款"),
                _para(long_redline_body),
                _heading(1, "常规流程"),
                _para("R3RedlineFullToken 正常申请需提交开箱视频与订单号。"),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        doc.draft_revision_id,
        {"sections": [{"section_index": 0, "audience": "redline"}, {"section_index": 1, "audience": "internal"}]},
    )
    service.submit_document(db, admin_id, doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # 1. MCP search_knowledge keeps redline full text once in redlines and stub-only in items
    mcp_payload = json.loads(mcp_knowledge_tools._search(db, reader_id, "R3RedlineFullToken"))
    assert mcp_payload["ok"] is True
    mcp_data = mcp_payload["data"]
    assert len(mcp_data["redlines"]) == 1
    assert trailing_cond in mcp_data["redlines"][0]["section_text"]
    comp_items = [it for it in mcp_data["items"] if it.get("is_redline_companion")]
    reg_items = [it for it in mcp_data["items"] if not it.get("is_redline_companion")]
    assert len(comp_items) == 1
    assert comp_items[0]["evidence_ref"] == mcp_data["redlines"][0]["evidence_ref"]
    assert "section_text" not in comp_items[0] and "snippet" not in comp_items[0]
    assert len(reg_items) == 1 and "section_text" not in reg_items[0]

    # 2. OpenClaw /agent/knowledge/search keeps full redline section_text
    app = FastAPI()
    app.include_router(sales_agent_router.router, prefix="/api/sales-automation")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_sales_agent] = lambda: {**reader_id, "permissions": ["sales_automation:invoke", "knowledge:read"]}
    sa_client = TestClient(app)
    try:
        http_res = sa_client.get("/api/sales-automation/agent/knowledge/search", params={"q": "R3RedlineFullToken"})
        assert http_res.status_code == 200
        http_data = http_res.json()["data"]
        assert len(http_data["redlines"]) == 1
        assert trailing_cond in http_data["redlines"][0]["section_text"]
        assert all("section_text" not in it for it in http_data["items"])
    finally:
        sa_client.close()

    # 3. fit_agent_knowledge_payload: (a) trims regular snippets first;
    #    (b) drops tail regular items down to 3 before proportionally cutting top-3 redline text (>= 300 B floor)
    redline_entry = {
        "document_id": 1,
        "revision_id": 1,
        "section_index": 0,
        "audience": "redline",
        "is_redline_companion": True,
        "evidence_ref": "knowledge:1:1:0",
        "snippet": long_redline_body[:240],
        "section_text": long_redline_body,
    }
    redline_stub = {
        "document_id": 1,
        "revision_id": 1,
        "section_index": 0,
        "audience": "redline",
        "is_redline_companion": True,
        "evidence_ref": "knowledge:1:1:0",
    }
    regular_entries = [
        {
            "document_id": 10 + i,
            "revision_id": 10 + i,
            "section_index": 0,
            "audience": "internal",
            "is_redline_companion": False,
            "evidence_ref": f"knowledge:{10 + i}:{10 + i}:0",
            "snippet": f"RegItem{i} " + ("x" * 220),
        }
        for i in range(5)
    ]
    sample_payload = {
        "count": 6,
        "items": [dict(redline_entry), *[dict(r) for r in regular_entries]],
        "redlines": [{k: v for k, v in redline_entry.items() if k != "snippet"}],
        "evidence_refs": [
            {"evidence_ref": it["evidence_ref"], "content_hash": "a" * 64}
            for it in [redline_entry, *regular_entries]
        ],
    }

    slim_rl = {
        "evidence_ref": "knowledge:1:1:0",
        "title": "",
        "section_text": long_redline_body,
        "section_text_truncated": False,
    }
    trimmed_only_probe = {
        "count": 6,
        "truncated": True,
        "items": [
            dict(redline_stub),
            *[{**r, "snippet": r["snippet"][:180] + "…"} for r in regular_entries],
        ],
        "redlines": [dict(slim_rl)],
        "evidence_refs": sample_payload["evidence_refs"],
    }
    trim_fits_bytes = len(json.dumps(trimmed_only_probe, ensure_ascii=False).encode("utf-8")) + 40
    assert len(json.dumps(sample_payload, ensure_ascii=False).encode("utf-8")) > trim_fits_bytes
    fitted_trim = service.fit_agent_knowledge_payload(sample_payload, max_bytes=trim_fits_bytes)
    assert fitted_trim["count"] == 6
    assert len(fitted_trim["items"]) == 6
    assert trailing_cond in fitted_trim["redlines"][0]["section_text"]
    assert "section_text" not in fitted_trim["items"][0]

    # When budget forces shrinking past 48-char snippets, tail regular items are dropped down to 3 first
    drop_first_probe = {
        "count": 4,
        "truncated": True,
        "items": [
            dict(redline_stub),
            *[{**r, "snippet": r["snippet"][:48] + "…"} for r in regular_entries[:3]],
        ],
        "redlines": [dict(slim_rl)],
        "evidence_refs": sample_payload["evidence_refs"][:4],
    }
    drop_first_bytes = len(json.dumps(drop_first_probe, ensure_ascii=False).encode("utf-8")) + 20
    fitted_drop = service.fit_agent_knowledge_payload(sample_payload, max_bytes=drop_first_bytes)
    assert len(fitted_drop["redlines"]) == 1
    assert trailing_cond in fitted_drop["redlines"][0]["section_text"]
    assert fitted_drop["redlines"][0].get("section_text_truncated") is False
    assert sum(1 for it in fitted_drop["items"] if not it.get("is_redline_companion")) == 3

    # Once regular items reach the 3-item floor, top-3 redline text is cut proportionally (keeping >= 300 B)
    prop_cut_probe = {
        "count": 4,
        "truncated": True,
        "items": [
            {**redline_stub, "section_text_truncated": True},
            *[{**r, "snippet": r["snippet"][:48] + "…"} for r in regular_entries[:3]],
        ],
        "redlines": [{**slim_rl, "section_text": "x" * 500, "section_text_truncated": True}],
        "evidence_refs": sample_payload["evidence_refs"][:4],
    }
    prop_cut_bytes = len(json.dumps(prop_cut_probe, ensure_ascii=False).encode("utf-8")) + 20
    fitted_prop = service.fit_agent_knowledge_payload(sample_payload, max_bytes=prop_cut_bytes)
    assert any(it["evidence_ref"] == "knowledge:1:1:0" and "section_text" not in it for it in fitted_prop["items"])
    assert len(fitted_prop["redlines"]) == 1
    assert len(fitted_prop["redlines"][0]["section_text"].encode("utf-8")) >= 300
    assert fitted_prop["redlines"][0].get("section_text_truncated") is True
    assert sum(1 for it in fitted_prop["items"] if not it.get("is_redline_companion")) == 3

    # 4. Section payload also trims regular section body/text before ever touching redline_companions
    sec_payload = {
        "section": {
            "document_id": 1,
            "revision_id": 1,
            "section_index": 1,
            "audience": "internal",
            "evidence_ref": "knowledge:1:1:1",
            "body_text": "Regular body " + ("y" * 2000),
            "section_text": "常规流程\nRegular body " + ("y" * 2000),
            "redline_companions": [dict(redline_entry)],
            "evidence_refs": [
                {"evidence_ref": "knowledge:1:1:1", "content_hash": "b" * 64},
                {"evidence_ref": "knowledge:1:1:0", "content_hash": "a" * 64},
            ],
        },
        "redlines": [dict(redline_entry)],
        "evidence_refs": [
            {"evidence_ref": "knowledge:1:1:1", "content_hash": "b" * 64},
            {"evidence_ref": "knowledge:1:1:0", "content_hash": "a" * 64},
        ],
    }
    fitted_sec = service.fit_agent_knowledge_payload(sec_payload, max_bytes=4500)
    assert len(json.dumps(fitted_sec, ensure_ascii=False).encode("utf-8")) <= 4500
    assert len(fitted_sec["redlines"]) == 1
    assert trailing_cond in fitted_sec["redlines"][0]["section_text"]
    assert trailing_cond in fitted_sec["section"]["redline_companions"][0]["section_text"]


def test_r3_item3_v6_profiles_multistep_budget_consistency(db, monkeypatch):
    import asyncio
    from app.ai import agent_service
    from app.ai.models import AiCallLog, AiPreset, AiProvider
    from app.mcp.server import mcp

    settings = type(
        "Settings",
        (),
        {
            "AGENT_RUNTIME_ENABLED": True,
            "AGENT_RUNTIME_DSH_ENABLED": True,
            "AGENT_RUNTIME_COPILOT_ENABLED": True,
            "AGENT_RUNTIME_REPURCHASE_ENABLED": True,
            "AGENT_RUNTIME_SALES_SHADOW_ENABLED": True,
            "AGENT_RUNTIME_WEB_SEARCH_ENABLED": True,
            "AGENT_RUNTIME_MAX_ACTIVE_PER_USER": 4,
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 20,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 2_000_000,
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-r3-secret-at-least-32-characters",
            "JWT_SECRET_KEY": "test-r3-jwt-secret-at-least-32-characters",
            "JWT_ALGORITHM": "HS256",
        },
    )()
    monkeypatch.setattr(runtime_service, "get_settings", lambda: settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    owner = _create_user(db, "r3-i3-owner", "R3 Owner")
    cust = CustomerAccount(
        customer_code="C-R3-03",
        display_name="R3 Customer",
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
    provider = AiProvider(name="r3-p", provider_type="direct", api_base="https://models.example/v1", api_type="openai", is_enabled=True)
    db.add(provider)
    db.flush()
    for p_name in ("agent_runtime_copilot", "agent_runtime_repurchase"):
        if db.query(AiPreset).filter(AiPreset.preset_name == p_name).one_or_none() is None:
            db.add(AiPreset(preset_name=p_name, provider_id=provider.id, model="deepseek-chat", system_prompt="", parameters={"max_tokens": 2500}, is_enabled=True))
    db.commit()

    real_tools = [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in asyncio.run(mcp.list_tools())
    ]
    tools_by_name = {item["function"]["name"]: item for item in real_tools}
    realistic_unit = '外贸"红线"说明：严禁免运费退货。\n'
    unit_json_bytes = len(json.dumps(realistic_unit, ensure_ascii=False).encode("utf-8")) - 2
    unit_count = (11_800 - 200) // unit_json_bytes
    max_tool_output = json.dumps(
        {"ok": True, "data": {"items": [{"note": realistic_unit * unit_count, "extra": {"k": "v\n\"1\""}}]}},
        ensure_ascii=False,
    )
    assert 11_400 <= len(max_tool_output.encode("utf-8")) <= 12_000

    for idx, profile_key in enumerate(("customer_order_copilot", "repurchase_risk_analyst")):
        db.query(AiCallLog).delete()
        db.flush()
        profile = runtime_service.get_active_profile(db, profile_key)
        effective_tools = [tools_by_name[name] for name in (profile.tool_allowlist or [])]
        max_steps = int(profile.limits_json["max_steps"])
        max_total_tokens = int(profile.limits_json["max_total_tokens"])
        desired_output = int(profile.limits_json["max_output_tokens"])
        expected_steps = 6 if profile_key == "customer_order_copilot" else 4
        expected_cap = 215_000 if profile_key == "customer_order_copilot" else 115_000
        assert max_steps == expected_steps
        assert max_total_tokens == expected_cap

        run = runtime_models.AgentRun(
            id=900 + idx,
            session_id=900 + idx,
            profile_id=profile.id,
            owner_user_id=owner.id,
            idempotency_key=f"r3-i3-{profile_key}",
            trigger_type="user",
            source_runtime=profile.runtime,
            mode=profile.mode,
            status="running",
            input_json={"customer_id": cust.id, "question": "Full multi-step analysis"},
            context_snapshot={},
            prompt_tokens=0,
            completion_tokens=0,
            cost_usd=Decimal("0"),
            steps_used=0,
        )
        governed_messages = [
            {"role": "system", "content": profile.system_prompt},
            {"role": "user", "content": "请结合客户事实与企业知识给出完整分析。"},
        ]

        for step in range(1, max_steps + 1):
            step_messages = (
                governed_messages
                if step < max_steps
                else [*governed_messages, {"role": "user", "content": agent_service._FINAL_STEP_INSTRUCTION}]
            )
            step_tools = effective_tools if step < max_steps else []
            allowed_output, reserved_tokens, estimated_prompt = agent_service._reserve_budget(
                db,
                run,
                profile,
                messages=step_messages,
                tools=step_tools,
                desired_output_tokens=desired_output,
            )
            assert allowed_output == desired_output, f"{profile_key} step {step}/{max_steps}: clamped {allowed_output} < {desired_output}"
            assert reserved_tokens <= max_total_tokens

            # Settle conservative 3 B/token prompt + tool/final completion tokens
            step_prompt_tok = (estimated_prompt + 2) // 3
            step_comp_tok = 350 if step < max_steps else desired_output
            run.prompt_tokens += step_prompt_tok
            run.completion_tokens += step_comp_tok
            run.steps_used = step
            db.add(AiCallLog(
                task_id=f"r3-{profile_key}-s{step}",
                caller_module="agent_runtime",
                caller_user_id=owner.id,
                preset_id=None,
                preset_name=profile.model_preset,
                provider_id=provider.id,
                provider_type="direct",
                model="deepseek-chat",
                prompt_snapshot="{}",
                status="success",
                tokens_prompt=step_prompt_tok,
                tokens_completion=step_comp_tok,
                tokens_used=step_prompt_tok + step_comp_tok,
                created_at=core_time.beijing_now(),
            ))
            db.flush()

            if step < max_steps:
                call_id = f"call_{step}"
                governed_messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": call_id, "type": "function", "function": {"name": "search_knowledge", "arguments": '{"query":"policy"}'}}],
                })
                governed_messages.append({"role": "tool", "tool_call_id": call_id, "content": max_tool_output})

        assert run.steps_used == max_steps
        assert run.prompt_tokens + run.completion_tokens <= max_total_tokens
        assert run.prompt_tokens + run.completion_tokens <= 2_000_000


def test_option_a_item4_v6_profiles_complete_full_multistep_runs_with_real_mcp_tools_and_12kb_outputs(
    db, monkeypatch,
):
    import asyncio
    from app.agent_runtime import token_service
    from app.agent_runtime.token_service import decode_run_token
    from app.ai import agent_service
    from app.ai.models import AiCallLog, AiPreset, AiProvider
    from app.core.config import Settings
    from app.mcp.server import mcp

    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    runtime_seed.seed_default_profiles(db)
    fx = _setup_kh3_knowledge_corpus(db)
    sales_user = fx["reader"]

    role = ArkRole(name="opt_a_i4_role", label="Option A I4 Role")
    db.add(role)
    db.flush()
    for code in ("agent_runtime:invoke", "customer:read", "knowledge:read"):
        perm = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if perm is None:
            perm = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(perm)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=perm.id))
    db.add(ArkUserRole(user_id=sales_user.id, role_id=role.id))

    cust = CustomerAccount(
        customer_code="C-OPT-A-I4",
        display_name="Option A I4 Salon",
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
        profile_json={"identity": {"display_name": "Option A I4 Salon"}},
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
        external_record_id="opt-a-i4-src",
        external_record_key_hash="d" * 64,
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="company_page_v1",
        payload_json={"value": "VIP buyer"},
        content_hash="e" * 64,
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
        fact_fingerprint="f" * 64,
        observed_at=datetime(2026, 8, 1),
    )
    db.add(fact)
    provider = AiProvider(
        name="opt-a-i4-provider",
        provider_type="direct",
        api_base="https://models.example/v1",
        api_type="openai",
        is_enabled=True,
    )
    db.add(provider)
    db.flush()
    for p_name, max_tok in (("agent_runtime_copilot", 4000), ("agent_runtime_repurchase", 2500)):
        if db.query(AiPreset).filter(AiPreset.preset_name == p_name).one_or_none() is None:
            db.add(AiPreset(
                preset_name=p_name,
                provider_id=provider.id,
                model="deepseek-chat",
                system_prompt="",
                parameters={"max_tokens": max_tok},
                is_enabled=True,
            ))
    db.commit()

    monkeypatch.delenv("AGENT_RUNTIME_DAILY_TOKEN_BUDGET", raising=False)
    default_settings = Settings(
        _env_file=None,
        APP_ENV="development",
        AGENT_RUNTIME_ENABLED=True,
        AGENT_RUNTIME_DSH_ENABLED=True,
        AGENT_RUNTIME_COPILOT_ENABLED=True,
        AGENT_RUNTIME_REPURCHASE_ENABLED=True,
        AGENT_RUNTIME_MAX_ACTIVE_PER_USER=10,
        AGENT_RUNTIME_MAX_STEPS_PER_RUN=20,
        AGENT_RUNTIME_RUN_TIMEOUT_SECONDS=600,
        AGENT_RUNTIME_WORKER_LEASE_SECONDS=180,
        AGENT_RUNTIME_RUN_TOKEN_SECRET="test-opt-a-i4-secret-32-characters",
        JWT_SECRET_KEY="test-opt-a-i4-jwt-secret-32-characters",
        JWT_ALGORITHM="HS256",
        AGENT_RUNTIME_WORKER_RUNTIMES_JSON='{"dsh-worker-opt-a-i4":["dsh"]}',
    )
    assert default_settings.AGENT_RUNTIME_DAILY_TOKEN_BUDGET == 2_000_000
    monkeypatch.setattr(runtime_service, "get_settings", lambda: default_settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: default_settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: default_settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: default_settings)

    sec_info = service.get_document_section(db, fx["reader_id"], fx["doc1"].id, 0, exclude_managed=True)
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)
    real_tools = [
        {
            "type": "function",
            "function": {
                "name": f"mcp__ark__{t.name}",
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in asyncio.run(mcp.list_tools())
    ]
    tools_by_name = {item["function"]["name"].split("__", 2)[-1]: item for item in real_tools}
    base_json = {
        "ok": True,
        "data": {
            "items": [
                {
                    "title": '红线"免运费"规范\n说明',
                    "nested": {"market": "eu_us", "rules": ['第一条"核对视频"\n', ""]},
                }
            ]
        },
    }
    pad_unit = '禁止"口头承诺"\n'
    escaped_unit_bytes = len(json.dumps(pad_unit, ensure_ascii=False).encode("utf-8")) - 2
    pad_len = (11_950 - len(json.dumps(base_json, ensure_ascii=False).encode("utf-8"))) // escaped_unit_bytes
    base_json["data"]["items"][0]["nested"]["rules"][1] = pad_unit * pad_len
    max_tool_output = json.dumps(base_json, ensure_ascii=False)
    assert 11_800 <= len(max_tool_output.encode("utf-8")) <= 12_000

    expectations = (
        ("repurchase_risk_analyst", "repurchase_action_card", 4, 2500, 115_000, 0.5),
        ("customer_order_copilot", "copilot_answer", 6, 4000, 215_000, None),
    )

    for profile_key, artifact_type, exp_steps, exp_output, exp_total_cap, exp_share in expectations:
        db.query(AiCallLog).delete()
        db.commit()
        profile = runtime_service.get_active_profile(db, profile_key)
        assert int(profile.limits_json["max_steps"]) == exp_steps
        assert int(profile.limits_json["max_output_tokens"]) == exp_output
        assert int(profile.limits_json["max_total_tokens"]) == exp_total_cap
        assert profile.limits_json.get("max_daily_share") == exp_share

        eff_tools = [tools_by_name[name] for name in (profile.tool_allowlist or [])]
        sess = runtime_service.create_session(
            db,
            {"profile_key": profile_key, "title": f"I4-{profile_key}", "context_type": "customer", "context_id": str(cust.id)},
            user_id=sales_user.id,
            system_initiated=True,
        )
        run = runtime_service.create_run(
            db,
            sess.id,
            {
                "idempotency_key": f"opt-a-i4-{profile_key}",
                "input": {"customer_id": cust.id, "question": "结合客户事实与企业知识给出完整分析"},
                "trigger_type": "schedule" if profile_key == "repurchase_risk_analyst" else "user",
                "business_ref_type": "customer",
                "business_ref_id": str(cust.id),
            },
            user_id=sales_user.id,
            permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
            roles=["opt_a_i4_role"],
            system_initiated=profile_key == "repurchase_risk_analyst",
        )
        db.commit()
        claim = runtime_worker.claim_run(db, worker_id="dsh-worker-opt-a-i4", runtimes=["dsh"])
        seq = claim["next_sequence_no"]
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-opt-a-i4",
            lease_token=claim["lease_token"],
            events=[
                WorkerEventInput(sequence_no=seq, event_id=f"i4-{profile_key}-start", event_type="run.started", actor_type="runtime", payload={}),
                WorkerEventInput(sequence_no=seq + 1, event_id=f"i4-{profile_key}-f1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
                WorkerEventInput(
                    sequence_no=seq + 2,
                    event_id=f"i4-{profile_key}-f2",
                    event_type="tool.succeeded",
                    actor_type="tool",
                    payload={"call_id": "t-fact", "output": {"evidence_refs": [{"evidence_ref": f"fact:{fact.id}", "evidence_content_hash": fact_hash, "customer_id": cust.id, "profile_version": 1, "freshness": "current"}]}},
                ),
                WorkerEventInput(sequence_no=seq + 3, event_id=f"i4-{profile_key}-k1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"}),
                WorkerEventInput(
                    sequence_no=seq + 4,
                    event_id=f"i4-{profile_key}-k2",
                    event_type="tool.succeeded",
                    actor_type="tool",
                    payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}},
                ),
            ],
        )

        step_holder = {"prompt": 0, "comp": 0, "body": None}

        class _StepResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def raise_for_status(self):
                return None

            def iter_lines(self):
                chunks = [
                    {"id": "i4-step", "choices": [{"delta": {"content": "{}"}, "finish_reason": "stop"}]},
                    {"id": "i4-step", "choices": [], "usage": {
                        "prompt_tokens": step_holder["prompt"],
                        "completion_tokens": step_holder["comp"],
                        "total_tokens": step_holder["prompt"] + step_holder["comp"],
                    }},
                ]
                for chunk in chunks:
                    yield f"data: {json.dumps(chunk)}"
                    yield ""
                yield "data: [DONE]"
                yield ""

        class _StepClient:
            def __init__(self, **_kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def stream(self, *_args, **kwargs):
                step_holder["body"] = kwargs.get("json")
                return _StepResponse()

        monkeypatch.setattr(agent_service.httpx, "Client", _StepClient)
        claims = decode_run_token(claim["run_token"])
        messages = [{"role": "user", "content": "请结合客户事实与企业知识给出完整分析。"}]

        for step in range(1, exp_steps + 1):
            db_run = db.get(runtime_models.AgentRun, run.id)
            if step < exp_steps:
                est_bytes = len(json.dumps(
                    {"messages": [{"role": "system", "content": profile.system_prompt}, *messages], "tools": eff_tools},
                    ensure_ascii=False, sort_keys=True, default=str,
                ).encode("utf-8"))
                step_holder["prompt"] = (est_bytes + 2) // 3
                step_holder["comp"] = 350
            else:
                est_bytes = len(json.dumps(
                    {
                        "messages": [
                            {"role": "system", "content": profile.system_prompt},
                            *messages,
                            {"role": "user", "content": agent_service._FINAL_STEP_INSTRUCTION},
                        ],
                        "tools": [],
                    },
                    ensure_ascii=False, sort_keys=True, default=str,
                ).encode("utf-8"))
                step_holder["prompt"] = (est_bytes + 2) // 3
                step_holder["comp"] = exp_output

            stream, _ = agent_service.prepare_agent_chat(
                db,
                claims=claims,
                messages=messages,
                tools=eff_tools,
                tool_choice="auto",
            )
            b"".join(stream)
            assert step_holder["body"]["max_tokens"] == exp_output
            if step < exp_steps:
                assert "tools" in step_holder["body"]
                call_id = f"call_{step}"
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": call_id, "type": "function", "function": {"name": "mcp__ark__get_knowledge_section", "arguments": '{"document_id":341,"section_index":12}'}}],
                })
                messages.append({"role": "tool", "tool_call_id": call_id, "content": max_tool_output})
            else:
                assert "tools" not in step_holder["body"]

        db.refresh(db_run)
        assert db_run.prompt_tokens + db_run.completion_tokens <= exp_total_cap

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
        if artifact_type == "repurchase_action_card":
            content = {
                "action_reason": "发廊复购潜力高且符合公司口径",
                "suggested_next_action": "联系客户安排补货",
                "suggested_message": "Checking in on your next restock.",
                "evidence": [fact_ev, kn_ev],
            }
        else:
            content = {
                "summary": "发廊客户符合政策支持条件",
                "key_findings": [{"text": "客户属于发廊行业", "evidence_call_ids": ["t-fact", "t-kn"]}],
                "risks": [],
                "recommended_actions": [{"text": "按标准政策报价跟进", "evidence_call_ids": ["t-fact"]}],
                "evidence": [fact_ev, kn_ev],
                "open_questions": [],
            }
        completed_run, artifacts = runtime_worker.complete_run(
            db,
            run.id,
            worker_id="dsh-worker-opt-a-i4",
            lease_token=claim["lease_token"],
            runtime_run_id=f"opt-a-i4-{profile_key}",
            artifacts=[
                ArtifactInput(
                    artifact_type=artifact_type,
                    title=f"Option A {profile_key}",
                    content=content,
                    evidence=[fact_ev, kn_ev],
                )
            ],
            steps_used=exp_steps,
            prompt_tokens=db_run.prompt_tokens,
            completion_tokens=db_run.completion_tokens,
            cost_usd=Decimal("0"),
        )
        assert completed_run.status == "completed"
        assert completed_run.steps_used == exp_steps
        assert len(artifacts) == 1 and artifacts[0].validation_status == "valid"



def test_r3_item5_allowed_knowledge_types_logs_operational_error(caplog, capsys):
    import logging
    from sqlalchemy.exc import OperationalError

    class _BrokenDb:
        def query(self, *_args, **_kwargs):
            raise OperationalError("SELECT sys_dict", {}, Exception("no such table: sys_dict"))

    with caplog.at_level(logging.WARNING, logger="commission.knowledge.metadata"):
        allowed = metadata_service._allowed_knowledge_types(_BrokenDb())
    assert "general" in allowed
    assert "product" in allowed
    assert "Failed to query sys_dict knowledge_type" in caplog.text
    assert "[knowledge.metadata] sys_dict knowledge_type query failed" in capsys.readouterr().out


def test_r4_item1_legacy_mail_claim_blocks_when_unretrieved_section_changes_or_turns_redline(db):
    from app.mail_outreach import approval_service, generation_service
    from app.mail_outreach.context_service import verify_cited_knowledge_live
    from app.mail_outreach.errors import MailOutreachError
    from app.mail_outreach.schemas import ApproveRequest
    from tests.mail_outreach_helpers import make_draft, make_mailbox

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="R4LegacySecA")

    def _make_two_sec_doc(title: str):
        doc = service.create_document(
            db,
            admin_id,
            comp_lib.id,
            title=title,
            content={
                "type": "doc",
                "content": [
                    _heading(1, "首段产品说明"),
                    _para("R4LegacySecA 瑞士蕾丝网帽透气轻薄"),
                    _heading(1, "次段质保条款"),
                    _para("大货订单提供十二个月钩织质保服务"),
                ],
            },
        )
        service.submit_document(db, admin_id, doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
        return doc

    doc_a = _make_two_sec_doc("R4 旧版文档A")
    doc_b = _make_two_sec_doc("R4 旧版文档B")
    db.commit()

    mailbox = make_mailbox(db, owner_user_id=graph.user.id)
    rev_a = doc_a.published_revision_id
    rev_b = doc_b.published_revision_id

    def _edit_legacy_draft(rev_id: int, label: str):
        legacy_claims = [
            {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
            {"claim": "提供十二个月质保", "fact_id": None, "knowledge_version_id": rev_id},
        ]
        msg, rev1 = make_draft(db, graph, subject=f"{label} Old", body_text="Body text", claims=legacy_claims)
        rev1.evidence_snapshot_json = {
            "profile_version_id": graph.profile.id,
            "fact_fingerprints": [{"fact_id": graph.fact.id, "fact_fingerprint": graph.fact.fact_fingerprint}],
            "knowledge_version_ids": [rev_id],
            "contact_point_id": graph.point.id,
            "email": "jane@acme.com",
        }
        db.flush()
        edited = generation_service.create_human_revision(
            db,
            graph.access,
            sales_id,
            msg.id,
            {"subject": f"{label} New"},
        )
        return msg, edited["current_revision"]

    msg_a_ok, edit_a_ok_rev = _edit_legacy_draft(rev_a, "DocAOk")
    msg_a, edit_a_rev = _edit_legacy_draft(rev_a, "DocA")
    msg_b, edit_b_rev = _edit_legacy_draft(rev_b, "DocB")

    # Unchanged knowledge stays approvable
    assert verify_cited_knowledge_live(db, sales_id, edit_a_ok_rev["evidence_snapshot"]) is True
    approved = approval_service.approve(
        db,
        graph.access,
        sales_id,
        msg_a_ok.id,
        ApproveRequest(
            revision_id=edit_a_ok_rev["id"],
            mailbox_binding_id=mailbox.id,
            expected_content_sha256=edit_a_ok_rev["content_sha256"],
            scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
            reason="知识未变可审批",
        ),
    )
    assert approved["message_status"] == "approved"

    # Scenario (a): publish a new revision of doc_a changing ONLY unretrieved Section B (index 1)
    service.save_document(
        db,
        admin_id,
        doc_a.id,
        title="R4 旧版文档A",
        content={
            "type": "doc",
            "content": [
                _heading(1, "首段产品说明"),
                _para("R4LegacySecA 瑞士蕾丝网帽透气轻薄"),
                _heading(1, "次段质保条款"),
                _para("大货订单改为仅提供三个月有限质保"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_a.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    assert verify_cited_knowledge_live(db, sales_id, edit_a_rev["evidence_snapshot"]) is False
    with pytest.raises(MailOutreachError) as exc_a:
        approval_service.approve(
            db,
            graph.access,
            sales_id,
            msg_a.id,
            ApproveRequest(
                revision_id=edit_a_rev["id"],
                mailbox_binding_id=mailbox.id,
                expected_content_sha256=edit_a_rev["content_sha256"],
                scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
                reason="B段正文变更应阻断",
            ),
        )
    assert exc_a.value.error_code == "knowledge_changed"

    # Scenario (b): metadata fork turns unretrieved Section B (index 1) on doc_b into redline
    metadata_service.put_revision_meta(
        db,
        admin_id,
        rev_b,
        {"sections": [{"section_index": 0, "audience": "internal"}, {"section_index": 1, "audience": "redline"}]},
    )
    service.submit_document(db, admin_id, doc_b.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    assert verify_cited_knowledge_live(db, sales_id, edit_b_rev["evidence_snapshot"]) is False
    with pytest.raises(MailOutreachError) as exc_b:
        approval_service.approve(
            db,
            graph.access,
            sales_id,
            msg_b.id,
            ApproveRequest(
                revision_id=edit_b_rev["id"],
                mailbox_binding_id=mailbox.id,
                expected_content_sha256=edit_b_rev["content_sha256"],
                scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
                reason="B段转红线应阻断",
            ),
        )
    assert exc_b.value.error_code == "knowledge_changed"


def test_r4_item2_redline_worst_case_payload_cap_dedup_and_single_section_read(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    admin = _create_user(db, "r4-i2-admin", "管理员")
    reader = _create_user(db, "r4-i2-reader", "读者")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    reader_id = _actor(reader.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="R4 红线预算库", category="company", visibility="all_readers")

    docs = []
    markers = []
    for i in range(3):
        marker = f"R4_RL_END_{i}"
        markers.append(marker)
        rl_body = (
            f"R4RedlineCapToken 文档{i}红线要求："
            + ("严禁未经总监书面签批擅自免除运费或承诺加急七天交货，违者按制度追责。" * 52)
            + marker
        )
        assert 1650 <= len(rl_body) <= 1850
        doc = service.create_document(
            db,
            admin_id,
            comp_lib.id,
            title=f"R4 售后与交付红线政策 {i}",
            content={
                "type": "doc",
                "content": [
                    _heading(1, f"红线禁止条款 {i}"),
                    _para(rl_body),
                    _heading(1, f"常规流程说明 {i}-A"),
                    _para(f"R4RedlineCapToken 常规处理步骤 {i}-A：" + ("核对签收单、批次号与开箱视频后按标准退换流程登记。" * 8)),
                    _heading(1, f"常规流程说明 {i}-B"),
                    _para(f"R4RedlineCapToken 常规处理步骤 {i}-B：" + ("客户可在签收七日内申请质检复核并提供完整照片记录。" * 8)),
                    _heading(1, f"常规流程说明 {i}-C"),
                    _para(f"R4RedlineCapToken 常规处理步骤 {i}-C：" + ("包装整新费及往返快递承担标准按仓库核验结果执行。" * 8)),
                ],
            },
        )
        metadata_service.put_revision_meta(
            db,
            admin_id,
            doc.draft_revision_id,
            {
                "knowledge_type": "product",
                "sections": [
                    {"section_index": 0, "audience": "redline"},
                    {"section_index": 1, "audience": "internal"},
                    {"section_index": 2, "audience": "internal"},
                    {"section_index": 3, "audience": "internal"},
                ],
            },
        )
        service.submit_document(db, admin_id, doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
        docs.append(doc)

    mega_marker = "R4_MEGA_RL_END"
    mega_body = (
        "R4MegaSingleToken 超长红线正文："
        + ("严禁在未获得商标授权或质检复核前对外承诺品牌代工与无条件全额退款。" * 155)
        + mega_marker
    )
    assert len(mega_body.encode("utf-8")) > 12_000
    mega_doc = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R4 超长单段红线文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "超长红线条款"),
                _para(mega_body),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        admin_id,
        mega_doc.draft_revision_id,
        {"knowledge_type": "sop", "sections": [{"section_index": 0, "audience": "redline"}]},
    )
    service.submit_document(db, admin_id, mega_doc.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # 1. Worst-case search (limit=8 and limit=20): whole response strictly <= 12,000 B, >= 3 regular items, redlines deduplicated & capped
    for lim in (8, 20):
        raw_search = mcp_knowledge_tools._search(db, reader_id, "R4RedlineCapToken", limit=lim)
        search_bytes = len(raw_search.encode("utf-8"))
        assert search_bytes <= 12_000, f"limit={lim} response {search_bytes} B exceeds 12,000 B cap"

        payload = json.loads(raw_search)
        assert payload["ok"] is True
        data = payload["data"]
        assert len(data["redlines"]) == 3
        redlines_json_bytes = len(json.dumps(data["redlines"], ensure_ascii=False).encode("utf-8"))
        assert redlines_json_bytes <= int(12_000 * 0.60)
        for rl in data["redlines"]:
            assert rl.get("section_text")
            assert len(rl["section_text"].encode("utf-8")) <= 2_500
            assert rl.get("section_text_truncated") is True

        rl_items = [it for it in data["items"] if it.get("is_redline_companion") or it.get("audience") == "redline"]
        reg_items = [it for it in data["items"] if not it.get("is_redline_companion") and it.get("audience") != "redline"]
        assert len(rl_items) == 3
        for rl_it in rl_items:
            assert rl_it.get("evidence_ref", "").startswith("knowledge:")
            assert "section_text" not in rl_it
            assert "snippet" not in rl_it
        assert len(reg_items) >= 3

    # 2. get_knowledge_section on a ~1,700-char (~5.1 KB) redline returns full untruncated text within 12 KB cap
    raw_sec = mcp_knowledge_tools._get_section(db, reader_id, docs[0].id, 0)
    assert len(raw_sec.encode("utf-8")) <= 12_000
    sec_data = json.loads(raw_sec)["data"]
    assert markers[0] in sec_data["section"]["section_text"]
    assert not sec_data["section"].get("section_text_truncated")

    # 3. get_knowledge_section on an oversized (>12 KB) single redline still enforces 12 KB cap and sets section_text_truncated
    raw_mega = mcp_knowledge_tools._get_section(db, reader_id, mega_doc.id, 0)
    assert len(raw_mega.encode("utf-8")) <= 12_000
    mega_data = json.loads(raw_mega)["data"]
    assert mega_data["truncated"] is True
    assert mega_data["section"].get("section_text_truncated") is True
    assert mega_data["section"]["section_text"]


def test_r4_item3_explicit_legacy_knowledge_version_ids_blocks_same_revision_mixed_snapshot(db):
    from app.mail_outreach import approval_service, generation_service
    from app.mail_outreach.context_service import build_outreach_snapshot, verify_cited_knowledge_live
    from app.mail_outreach.errors import MailOutreachError
    from app.mail_outreach.schemas import ApproveRequest
    from tests.mail_outreach_helpers import make_draft, make_mailbox

    graph, admin_id, sales_id, comp_lib = _seed_mail_outreach_knowledge_fixture(db, query_token="R4SameRevMixToken")
    doc_x = service.create_document(
        db,
        admin_id,
        comp_lib.id,
        title="R4 同版本混合引用文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "首段样品条款"),
                _para("R4SameRevMixToken 首单样品费可在大货抵扣"),
                _heading(1, "次段交期条款"),
                _para("R4SameRevMixToken 常规交期 10 个工作日"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_x.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    snap = build_outreach_snapshot(db, graph.access, sales_id, query_hint="R4SameRevMixToken")
    sec0 = next(it for it in snap["knowledge_items"] if it["document_id"] == doc_x.id and it["section_index"] == 0)
    rev_x1 = doc_x.published_revision_id
    mixed_claims = [
        {"claim": "客户行业", "fact_id": graph.fact.id, "knowledge_version_id": None},
        {
            "claim": "样品费抵扣",
            "fact_id": None,
            "knowledge_version_id": rev_x1,
            "section_index": 0,
            "evidence_ref": sec0["evidence_ref"],
        },
        {"claim": "常规交期", "fact_id": None, "knowledge_version_id": rev_x1},
    ]
    msg, rev1 = make_draft(db, graph, subject="SameRev Old", body_text="Body", claims=mixed_claims)
    rev1.evidence_snapshot_json = {
        "profile_version_id": graph.profile.id,
        "fact_fingerprints": [{"fact_id": graph.fact.id, "fact_fingerprint": graph.fact.fact_fingerprint}],
        "cited_knowledge_sections": [
            {
                "library_id": comp_lib.id,
                "document_id": doc_x.id,
                "knowledge_version_id": rev_x1,
                "section_index": 0,
                "content_hash": sec0["content_hash"],
                "audience": sec0["audience"],
            }
        ],
        "knowledge_version_ids": [rev_x1],
        "contact_point_id": graph.point.id,
        "email": "jane@acme.com",
    }
    db.flush()

    edited = generation_service.create_human_revision(
        db,
        graph.access,
        sales_id,
        msg.id,
        {"subject": "SameRev New"},
    )
    edit_rev = edited["current_revision"]
    edited_snap = edit_rev["evidence_snapshot"]
    assert len(edited_snap["cited_knowledge_sections"]) == 1
    assert edited_snap["cited_knowledge_sections"][0]["section_index"] == 0
    assert edited_snap["knowledge_version_ids"] == [rev_x1]
    assert edited_snap["legacy_knowledge_version_ids"] == [rev_x1]
    assert verify_cited_knowledge_live(db, sales_id, edited_snap) is True

    # Publish rev_x2 changing ONLY section 1 (leaving section 0 hash identical)
    service.save_document(
        db,
        admin_id,
        doc_x.id,
        title="R4 同版本混合引用文档",
        content={
            "type": "doc",
            "content": [
                _heading(1, "首段样品条款"),
                _para("R4SameRevMixToken 首单样品费可在大货抵扣"),
                _heading(1, "次段交期条款"),
                _para("R4SameRevMixToken 常规交期调整为 25 个工作日"),
            ],
        },
    )
    service.submit_document(db, admin_id, doc_x.id)
    service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    # Explicit legacy_knowledge_version_ids must force revision-level check and block despite section 0 covering rev_x1
    assert verify_cited_knowledge_live(db, sales_id, edited_snap) is False
    mailbox = make_mailbox(db, owner_user_id=graph.user.id)
    with pytest.raises(MailOutreachError) as exc_info:
        approval_service.approve(
            db,
            graph.access,
            sales_id,
            msg.id,
            ApproveRequest(
                revision_id=edit_rev["id"],
                mailbox_binding_id=mailbox.id,
                expected_content_sha256=edit_rev["content_sha256"],
                scheduled_at_utc=datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=5),
                reason="同版本混合legacy应阻断",
            ),
        )
    assert exc_info.value.error_code == "knowledge_changed"

    # Legacy snapshot WITHOUT legacy_knowledge_version_ids preserves old section-coverage behavior
    old_style_snap = {
        "cited_knowledge_sections": edited_snap["cited_knowledge_sections"],
        "knowledge_version_ids": [rev_x1],
    }
    assert verify_cited_knowledge_live(db, sales_id, old_style_snap) is True

    # Invalid explicit field fails closed
    assert verify_cited_knowledge_live(
        db,
        sales_id,
        {**edited_snap, "legacy_knowledge_version_ids": None},
    ) is False


def test_option_a_item1_global_daily_token_budget_default(monkeypatch):
    from pathlib import Path
    from app.core.config import Settings

    monkeypatch.delenv("AGENT_RUNTIME_DAILY_TOKEN_BUDGET", raising=False)
    settings = Settings(_env_file=None, APP_ENV="development")
    assert settings.AGENT_RUNTIME_DAILY_TOKEN_BUDGET == 2_000_000

    env_example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    lines = env_example.splitlines()
    idx = lines.index("AGENT_RUNTIME_DAILY_TOKEN_BUDGET=2000000")
    assert idx > 0 and lines[idx - 1].startswith("#")


def test_option_a_item2_profile_daily_share_isolates_repurchase_from_copilot(db, monkeypatch):
    from decimal import Decimal
    from app.agent_runtime.errors import ConflictError
    from app.ai import agent_service
    from app.ai.models import AiCallLog, AiPreset, AiProvider

    settings = type(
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
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 20,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 200_000,
        },
    )()
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    owner = _create_user(db, "opt-a-i2-owner", "Option A Item2 Owner")
    provider = AiProvider(
        name="opt-a-i2-provider",
        provider_type="direct",
        api_base="https://models.example/v1",
        api_type="openai",
        is_enabled=True,
    )
    db.add(provider)
    db.flush()
    for p_name in ("agent_runtime_copilot", "agent_runtime_repurchase"):
        if db.query(AiPreset).filter(AiPreset.preset_name == p_name).one_or_none() is None:
            db.add(AiPreset(
                preset_name=p_name,
                provider_id=provider.id,
                model="deepseek-chat",
                system_prompt="",
                parameters={"max_tokens": 4000},
                is_enabled=True,
            ))

    rep_profile = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    cop_profile = runtime_service.get_active_profile(db, "customer_order_copilot")
    assert rep_profile.limits_json.get("max_daily_share") == 0.5
    assert "max_daily_share" not in cop_profile.limits_json

    custom_profile = runtime_models.AgentProfile(
        profile_key="custom_unshared_ops",
        version=1,
        name="Unshared Ops",
        description="Shares model preset without max_daily_share",
        runtime="dsh",
        mode="scheduled",
        model_preset="agent_runtime_repurchase",
        system_prompt="ops",
        prompt_hash="ops-hash-v1",
        skill_manifest=[],
        tool_allowlist=[],
        limits_json={"max_steps": 4, "timeout_seconds": 120, "max_output_tokens": 2000, "max_total_tokens": 60000},
        policy_json={},
        output_schema={},
        status="active",
    )
    db.add(custom_profile)
    db.flush()

    def _new_run(profile, key: str) -> runtime_models.AgentRun:
        sess = runtime_models.AgentSession(
            owner_user_id=owner.id,
            profile_id=profile.id,
            title=key,
            context_type="customer",
            context_id="1",
        )
        db.add(sess)
        db.flush()
        run = runtime_models.AgentRun(
            session_id=sess.id,
            profile_id=profile.id,
            owner_user_id=owner.id,
            idempotency_key=key,
            trigger_type="schedule",
            source_runtime=profile.runtime,
            mode=profile.mode,
            status="running",
            input_json={"customer_id": 1},
            context_snapshot={},
            prompt_tokens=0,
            completion_tokens=0,
            cost_usd=Decimal("0"),
            steps_used=0,
        )
        db.add(run)
        db.flush()
        return run

    rep_run_1 = _new_run(rep_profile, "opt-a-i2-rep-1")
    rep_run_2 = _new_run(rep_profile, "opt-a-i2-rep-2")
    cop_run = _new_run(cop_profile, "opt-a-i2-cop-1")
    custom_run_1 = _new_run(custom_profile, "opt-a-i2-custom-1")
    custom_run_2 = _new_run(custom_profile, "opt-a-i2-custom-2")

    # A custom profile sharing `agent_runtime_repurchase` consumes 40k tokens:
    # relational attribution must NOT charge this against repurchase_risk_analyst's 50% share.
    db.add(AiCallLog(
        task_id=f"agent-run-{custom_run_1.id}-1000",
        caller_module="agent_runtime",
        caller_user_id=owner.id,
        preset_name="agent_runtime_repurchase",
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_prompt=38_000,
        tokens_completion=2_000,
        tokens_used=40_000,
        created_at=core_time.beijing_now(),
    ))
    # Repurchase consumes 60k tokens (only 60k / 100k repurchase share used so far).
    db.add(AiCallLog(
        task_id=f"agent-run-{rep_run_1.id}-1000",
        caller_module="agent_runtime",
        caller_user_id=owner.id,
        preset_name="agent_runtime_repurchase",
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_prompt=58_000,
        tokens_completion=2_000,
        tokens_used=60_000,
        created_at=core_time.beijing_now(),
    ))
    db.flush()

    # Repurchase still has 40k share left (not poisoned by custom_unshared_ops's 40k).
    allowed_rep, _, _ = agent_service._reserve_budget(
        db,
        rep_run_2,
        rep_profile,
        messages=[{"role": "user", "content": "check share"}],
        tools=[],
        desired_output_tokens=2500,
    )
    assert allowed_rep == 2500

    # Once repurchase itself reaches 50% of the global pool (100k / 200k), next repurchase fails,
    # while both customer_order_copilot and custom_unshared_ops still succeed on the same day.
    db.add(AiCallLog(
        task_id=f"agent-run-{rep_run_1.id}-2000",
        caller_module="agent_runtime",
        caller_user_id=owner.id,
        preset_name="agent_runtime_repurchase",
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_prompt=38_000,
        tokens_completion=2_000,
        tokens_used=40_000,
        created_at=core_time.beijing_now(),
    ))
    db.flush()

    with pytest.raises(ConflictError, match="Token 预算已用尽"):
        agent_service._reserve_budget(
            db,
            rep_run_2,
            rep_profile,
            messages=[{"role": "user", "content": "blocked"}],
            tools=[],
            desired_output_tokens=2500,
        )

    allowed_cop, _, _ = agent_service._reserve_budget(
        db,
        cop_run,
        cop_profile,
        messages=[{"role": "user", "content": "copilot still works"}],
        tools=[],
        desired_output_tokens=4000,
    )
    assert allowed_cop == 4000

    allowed_custom, _, _ = agent_service._reserve_budget(
        db,
        custom_run_2,
        custom_profile,
        messages=[{"role": "user", "content": "custom still works"}],
        tools=[],
        desired_output_tokens=2000,
    )
    assert allowed_custom == 2000


def test_option_a_item2_beijing_midnight_and_non_utc8_server_tz(db, monkeypatch):
    import subprocess
    import sys
    import time
    from decimal import Decimal
    from app.agent_runtime.errors import ConflictError
    from app.ai import agent_service
    from app.ai.models import AiCallLog, AiPreset, AiProvider

    settings = type(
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
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 20,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 200_000,
        },
    )()
    monkeypatch.setattr(agent_service, "get_settings", lambda: settings)

    runtime_seed.seed_default_profiles(db)
    owner = _create_user(db, "opt-a-i2-tz-owner", "Option A TZ Owner")
    provider = AiProvider(
        name="opt-a-i2-tz-provider",
        provider_type="direct",
        api_base="https://models.example/v1",
        api_type="openai",
        is_enabled=True,
    )
    db.add(provider)
    db.flush()
    if db.query(AiPreset).filter(AiPreset.preset_name == "agent_runtime_repurchase").one_or_none() is None:
        db.add(AiPreset(
            preset_name="agent_runtime_repurchase",
            provider_id=provider.id,
            model="deepseek-chat",
            system_prompt="",
            parameters={"max_tokens": 2500},
            is_enabled=True,
        ))
    rep_profile = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    sess = runtime_models.AgentSession(
        owner_user_id=owner.id,
        profile_id=rep_profile.id,
        title="tz-boundary",
        context_type="customer",
        context_id="1",
    )
    db.add(sess)
    db.flush()
    rep_run = runtime_models.AgentRun(
        session_id=sess.id,
        profile_id=rep_profile.id,
        owner_user_id=owner.id,
        idempotency_key="opt-a-i2-tz-rep",
        trigger_type="schedule",
        source_runtime=rep_profile.runtime,
        mode=rep_profile.mode,
        status="running",
        input_json={"customer_id": 1},
        context_snapshot={},
        prompt_tokens=0,
        completion_tokens=0,
        cost_usd=Decimal("0"),
        steps_used=0,
    )
    db.add(rep_run)
    db.flush()
    db.add(AiCallLog(
        task_id=f"agent-run-{rep_run.id}-1000",
        caller_module="agent_runtime",
        caller_user_id=owner.id,
        preset_name="agent_runtime_repurchase",
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_prompt=98_000,
        tokens_completion=2_000,
        tokens_used=100_000,
        created_at=datetime(2026, 12, 15, 23, 59, 58),
    ))
    db.commit()

    # Part A: Server running in America/New_York (non-UTC+8) across Beijing 00:00 boundary.
    prev_tz = os.environ.get("TZ")
    try:
        os.environ["TZ"] = "America/New_York"
        if hasattr(time, "tzset"):
            time.tzset()

        # 2026-12-15 23:59:59 Beijing (same Beijing day; 10:59:59 EST in New York) -> denied.
        monkeypatch.setattr(agent_service, "beijing_now", lambda: datetime(2026, 12, 15, 23, 59, 59))
        with pytest.raises(ConflictError, match="Token 预算已用尽"):
            agent_service._reserve_budget(
                db,
                rep_run,
                rep_profile,
                messages=[{"role": "user", "content": "before midnight"}],
                tools=[],
                desired_output_tokens=2500,
            )

        # 2026-12-16 00:00:00 Beijing (new Beijing day; still 2026-12-15 11:00:00 EST / 16:00 UTC) -> reset.
        monkeypatch.setattr(agent_service, "beijing_now", lambda: datetime(2026, 12, 16, 0, 0, 0))
        allowed, _, _ = agent_service._reserve_budget(
            db,
            rep_run,
            rep_profile,
            messages=[{"role": "user", "content": "after midnight"}],
            tools=[],
            desired_output_tokens=2500,
        )
        assert allowed == 2500
    finally:
        if prev_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = prev_tz
        if hasattr(time, "tzset"):
            time.tzset()

    # Part B: Real Python subprocess with TZ=America/New_York and unpatched core_time.beijing_now.
    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    script = """
import os, time
from datetime import timedelta
from decimal import Decimal
if hasattr(time, "tzset"):
    time.tzset()
assert "EST" in time.tzname or "EDT" in time.tzname, time.tzname

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import tests.conftest  # noqa: F401
from app.core.database import Base
from app.core.time import beijing_now
from app.auth.models import ArkUser
from app.agent_runtime import models as runtime_models, seed as runtime_seed, service as runtime_service
from app.agent_runtime.errors import ConflictError
from app.ai import agent_service
from app.ai.models import AiCallLog, AiPreset, AiProvider

engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
_seen_idx = set()
for _t in Base.metadata.tables.values():
    for _idx in list(_t.indexes):
        if _idx.name in _seen_idx:
            _t.indexes.discard(_idx)
        else:
            _seen_idx.add(_idx.name)
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
db = Session()
runtime_seed.seed_default_profiles(db)

settings = type("Settings", (), {
    "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
    "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 200_000,
})()
agent_service.get_settings = lambda: settings

user = ArkUser(username="tz-sub", password_hash="x", real_name="TZ Sub", is_active=True)
db.add(user)
db.flush()
provider = AiProvider(name="tz-sub-p", provider_type="direct", api_base="https://models.example/v1", api_type="openai", is_enabled=True)
db.add(provider)
db.flush()
rep_profile = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
cop_profile = runtime_service.get_active_profile(db, "customer_order_copilot")

def mk_run(prof, key):
    s = runtime_models.AgentSession(owner_user_id=user.id, profile_id=prof.id, title=key, context_type="customer", context_id="1")
    db.add(s)
    db.flush()
    r = runtime_models.AgentRun(
        session_id=s.id, profile_id=prof.id, owner_user_id=user.id,
        idempotency_key=key, trigger_type="schedule", source_runtime=prof.runtime, mode=prof.mode,
        status="running", input_json={"customer_id": 1}, context_snapshot={},
        prompt_tokens=0, completion_tokens=0, cost_usd=Decimal("0"), steps_used=0,
    )
    db.add(r)
    db.flush()
    return r

rep_run = mk_run(rep_profile, "sub-rep")
cop_run = mk_run(cop_profile, "sub-cop")
today_bj = beijing_now().replace(hour=0, minute=0, second=0, microsecond=0)

# Usage 1 second before Beijing midnight does not count toward today's share even under TZ=America/New_York.
db.add(AiCallLog(
    task_id=f"agent-run-{rep_run.id}-prev",
    caller_module="agent_runtime",
    caller_user_id=user.id,
    preset_name="agent_runtime_repurchase",
    provider_id=provider.id,
    provider_type="direct",
    model="deepseek-chat",
    prompt_snapshot="{}",
    status="success",
    tokens_used=100_000,
    created_at=today_bj - timedelta(seconds=1),
))
db.commit()
allowed, _, _ = agent_service._reserve_budget(
    db, rep_run, rep_profile, messages=[{"role": "user", "content": "ok"}], tools=[], desired_output_tokens=2500,
)
assert allowed == 2500

# Usage at Beijing 00:00:00 exhausts repurchase's 50% share while copilot still succeeds.
db.add(AiCallLog(
    task_id=f"agent-run-{rep_run.id}-today",
    caller_module="agent_runtime",
    caller_user_id=user.id,
    preset_name="agent_runtime_repurchase",
    provider_id=provider.id,
    provider_type="direct",
    model="deepseek-chat",
    prompt_snapshot="{}",
    status="success",
    tokens_used=100_000,
    created_at=today_bj,
))
db.commit()
try:
    agent_service._reserve_budget(
        db, rep_run, rep_profile, messages=[{"role": "user", "content": "deny"}], tools=[], desired_output_tokens=2500,
    )
    raise AssertionError("expected ConflictError")
except ConflictError:
    pass
allowed_cop, _, _ = agent_service._reserve_budget(
    db, cop_run, cop_profile, messages=[{"role": "user", "content": "cop"}], tools=[], desired_output_tokens=4000,
)
assert allowed_cop == 4000
"""
    env = {**os.environ, "TZ": "America/New_York", "PYTHONPATH": backend_root}
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert proc.returncode == 0, f"stderr={proc.stderr} stdout={proc.stdout}"


def test_option_a_item3_graceful_tool_free_final_step_completes_and_validates_output(db, monkeypatch):
    import asyncio
    from app.agent_runtime import token_service
    from app.agent_runtime.token_service import decode_run_token
    from app.ai import agent_service
    from app.ai.models import AiCallLog, AiPreset, AiProvider
    from app.mcp.server import mcp

    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(evidence_validation, "beijing_today", lambda: date(2026, 12, 15))

    runtime_seed.seed_default_profiles(db)
    fx = _setup_kh3_knowledge_corpus(db)
    sales_user = fx["reader"]

    role = ArkRole(name="opt_a_i3_role", label="Option A I3 Role")
    db.add(role)
    db.flush()
    for code in ("agent_runtime:invoke", "customer:read", "knowledge:read"):
        perm = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if perm is None:
            perm = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(perm)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=perm.id))
    db.add(ArkUserRole(user_id=sales_user.id, role_id=role.id))

    cust = CustomerAccount(
        customer_code="C-OPT-A-I3",
        display_name="Option A I3 Salon",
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
        profile_json={"identity": {"display_name": "Option A I3 Salon"}},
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
        external_record_id="opt-a-i3-src",
        external_record_key_hash="a" * 64,
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        payload_schema_version="company_page_v1",
        payload_json={"value": "Repeat buyer"},
        content_hash="b" * 64,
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
        fact_fingerprint="c" * 64,
        observed_at=datetime(2026, 8, 1),
    )
    db.add(fact)
    provider = AiProvider(
        name="opt-a-i3-provider",
        provider_type="direct",
        api_base="https://models.example/v1",
        api_type="openai",
        is_enabled=True,
    )
    db.add(provider)
    db.flush()
    for p_name, max_tok in (("agent_runtime_copilot", 4000), ("agent_runtime_repurchase", 2500)):
        if db.query(AiPreset).filter(AiPreset.preset_name == p_name).one_or_none() is None:
            db.add(AiPreset(
                preset_name=p_name,
                provider_id=provider.id,
                model="deepseek-chat",
                system_prompt="",
                parameters={"max_tokens": max_tok},
                is_enabled=True,
            ))
    db.commit()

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
            "AGENT_RUNTIME_MAX_ACTIVE_PER_USER": 10,
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 20,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 200_000,
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-opt-a-i3-secret-32-characters",
            "JWT_SECRET_KEY": "test-opt-a-i3-jwt-secret-32-characters",
            "JWT_ALGORITHM": "HS256",
            "AGENT_RUNTIME_WORKER_RUNTIMES_JSON": '{"dsh-worker-opt-a":["dsh"]}',
        },
    )()
    monkeypatch.setattr(runtime_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: fake_settings)

    rep_profile = runtime_service.get_active_profile(db, "repurchase_risk_analyst")
    sec_info = service.get_document_section(db, fx["reader_id"], fx["doc1"].id, 0, exclude_managed=True)
    fact_hash = fact_evidence_content_hash(fact_id=fact.id, value=fact.value_json, fingerprint=fact.fact_fingerprint)

    real_tools = [
        {
            "type": "function",
            "function": {
                "name": f"mcp__ark__{t.name}",
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in asyncio.run(mcp.list_tools())
    ]
    rep_tools = [
        item for item in real_tools
        if item["function"]["name"].split("__", 2)[-1] in set(rep_profile.tool_allowlist)
    ]

    messages = [
        {"role": "user", "content": "结合客户事实与企业知识生成复购行动卡"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "t-fact", "type": "function", "function": {"name": "mcp__ark__get_customer_facts", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "t-fact", "content": json.dumps({"ok": True, "data": {"industry": "Hair salon"}})},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "t-kn", "type": "function", "function": {"name": "mcp__ark__get_knowledge_section", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "t-kn", "content": json.dumps({"ok": True, "data": {"policy": "standard MOQ"}})},
    ]
    governed_base = [{"role": "system", "content": rep_profile.system_prompt}, *messages]
    bytes_with_tools = len(json.dumps(
        {"messages": governed_base, "tools": rep_tools}, ensure_ascii=False, sort_keys=True, default=str,
    ).encode("utf-8"))
    final_instr = getattr(agent_service, "_FINAL_STEP_INSTRUCTION", "")
    bytes_final = len(json.dumps(
        {"messages": [*governed_base, {"role": "user", "content": final_instr}], "tools": []},
        ensure_ascii=False, sort_keys=True, default=str,
    ).encode("utf-8"))
    desired_output = int(rep_profile.limits_json["max_output_tokens"])
    assert bytes_final + desired_output < bytes_with_tools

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
    valid_artifact_json = json.dumps({
        "action_reason": "客户为发廊客户，结合公司政策可安排复购触达",
        "suggested_next_action": "联系客户确认补货计划",
        "suggested_message": "Hi, checking in on your next restock order.",
        "evidence": [fact_ev, kn_ev],
    }, ensure_ascii=False)

    captured_requests: list[dict] = []

    class _GracefulFakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            chunks = [
                {"id": "graceful-1", "choices": [{"delta": {"content": valid_artifact_json}, "finish_reason": "stop"}]},
                {"id": "graceful-1", "choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 180, "total_tokens": 1080}},
            ]
            for chunk in chunks:
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}"
                yield ""
            yield "data: [DONE]"
            yield ""

    class _GracefulFakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def stream(self, *_args, **kwargs):
            captured_requests.append(kwargs.get("json"))
            return _GracefulFakeResponse()

    monkeypatch.setattr(agent_service.httpx, "Client", _GracefulFakeClient)

    def _create_started_run(idem_key: str):
        sess = runtime_service.create_session(
            db,
            {"profile_key": "repurchase_risk_analyst", "title": idem_key, "context_type": "customer", "context_id": str(cust.id)},
            user_id=sales_user.id,
            system_initiated=True,
        )
        run = runtime_service.create_run(
            db,
            sess.id,
            {
                "idempotency_key": idem_key,
                "input": {"customer_id": cust.id, "question": "复购分析"},
                "trigger_type": "schedule",
                "business_ref_type": "customer",
                "business_ref_id": str(cust.id),
            },
            user_id=sales_user.id,
            permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
            roles=["opt_a_i3_role"],
            system_initiated=True,
        )
        db.commit()
        claim = runtime_worker.claim_run(db, worker_id="dsh-worker-opt-a", runtimes=["dsh"])
        runtime_worker.append_worker_events(
            db,
            run.id,
            worker_id="dsh-worker-opt-a",
            lease_token=claim["lease_token"],
            events=[
                WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id=f"{idem_key}-s", event_type="run.started", actor_type="runtime", payload={}),
                WorkerEventInput(sequence_no=claim["next_sequence_no"] + 1, event_id=f"{idem_key}-f1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-fact", "tool_name": "get_customer_facts"}),
                WorkerEventInput(
                    sequence_no=claim["next_sequence_no"] + 2,
                    event_id=f"{idem_key}-f2",
                    event_type="tool.succeeded",
                    actor_type="tool",
                    payload={"call_id": "t-fact", "output": {"evidence_refs": [{"evidence_ref": f"fact:{fact.id}", "evidence_content_hash": fact_hash, "customer_id": cust.id, "profile_version": 1, "freshness": "current"}]}},
                ),
                WorkerEventInput(sequence_no=claim["next_sequence_no"] + 3, event_id=f"{idem_key}-k1", event_type="tool.requested", actor_type="tool", payload={"call_id": "t-kn", "tool_name": "get_knowledge_section"}),
                WorkerEventInput(
                    sequence_no=claim["next_sequence_no"] + 4,
                    event_id=f"{idem_key}-k2",
                    event_type="tool.succeeded",
                    actor_type="tool",
                    payload={"call_id": "t-kn", "output": {"evidence_refs": sec_info["evidence_refs"]}},
                ),
            ],
        )
        return db.get(runtime_models.AgentRun, run.id), claim

    # Subcase A: Repurchase share (50% of 200k = 100k) leaves just enough for tool-free final step (E_final + desired_output),
    # while a tool-bearing call (E_tools + desired_output) would exceed remaining budget.
    run_a, claim_a = _create_started_run("opt-a-i3-run-a")
    share_cap = int(fake_settings.AGENT_RUNTIME_DAILY_TOKEN_BUDGET * 0.5)
    remaining_for_final = bytes_final + desired_output + 100
    assert remaining_for_final < bytes_with_tools
    db.add(AiCallLog(
        task_id=f"agent-run-{run_a.id}-prior",
        caller_module="agent_runtime",
        caller_user_id=sales_user.id,
        preset_name=rep_profile.model_preset,
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_used=share_cap - remaining_for_final,
        created_at=core_time.beijing_now(),
    ))
    db.commit()

    stream, _ = agent_service.prepare_agent_chat(
        db,
        claims=decode_run_token(claim_a["run_token"]),
        messages=messages,
        tools=rep_tools,
        tool_choice="auto",
        parallel_tool_calls=True,
    )
    b"".join(stream)
    assert len(captured_requests) == 1
    body_a = captured_requests[0]
    assert "tools" not in body_a
    assert "tool_choice" not in body_a
    assert "parallel_tool_calls" not in body_a
    assert body_a["max_tokens"] == desired_output
    assert body_a["messages"][-1] == {"role": "user", "content": agent_service._FINAL_STEP_INSTRUCTION}

    final_log = db.query(AiCallLog).filter(AiCallLog.task_id.like(f"agent-run-{run_a.id}-%")).order_by(AiCallLog.id.desc()).first()
    assert final_log.usage_detail["graceful_final_step"] is True
    assert final_log.usage_detail["final_step_reason"] == "budget"

    completed_run, artifacts = runtime_worker.complete_run(
        db,
        run_a.id,
        worker_id="dsh-worker-opt-a",
        lease_token=claim_a["lease_token"],
        runtime_run_id="opt-a-i3-a",
        artifacts=[
            ArtifactInput(
                artifact_type="repurchase_action_card",
                title="Graceful Final Card",
                content=json.loads(valid_artifact_json),
                evidence=[fact_ev, kn_ev],
            )
        ],
        steps_used=2,
        prompt_tokens=900,
        completion_tokens=180,
        cost_usd=Decimal("0"),
    )
    assert completed_run.status == "completed"
    assert len(artifacts) == 1 and artifacts[0].validation_status == "valid"

    # Subcase B: Graceful conclusion still enforces output & evidence validation (knowledge-only judgment rejected).
    db.query(AiCallLog).delete()
    db.commit()
    run_b, claim_b = _create_started_run("opt-a-i3-run-b")
    run_b.prompt_tokens = int(rep_profile.limits_json["max_total_tokens"]) - (bytes_final + desired_output + 100)
    db.commit()
    stream_b, _ = agent_service.prepare_agent_chat(
        db,
        claims=decode_run_token(claim_b["run_token"]),
        messages=messages,
        tools=rep_tools,
        tool_choice="auto",
    )
    b"".join(stream_b)
    knowledge_only_content = {
        "action_reason": "仅凭公司政策做客户判断",
        "suggested_next_action": "联系客户",
        "suggested_message": "Hello",
        "evidence": [kn_ev],
    }
    with pytest.raises(ConflictError, match="成果校验失败"):
        runtime_worker.complete_run(
            db,
            run_b.id,
            worker_id="dsh-worker-opt-a",
            lease_token=claim_b["lease_token"],
            runtime_run_id="opt-a-i3-b",
            artifacts=[
                ArtifactInput(
                    artifact_type="repurchase_action_card",
                    title="Invalid Knowledge Only",
                    content=knowledge_only_content,
                    evidence=[kn_ev],
                )
            ],
            steps_used=2,
            prompt_tokens=900,
            completion_tokens=180,
            cost_usd=Decimal("0"),
        )

    # Subcase C: Conclusion degrades output tokens down to the 800-token floor; below floor fails closed.
    db.query(AiCallLog).delete()
    db.commit()
    run_c_deg, claim_c_deg = _create_started_run("opt-a-i3-run-c-deg")
    db.add(AiCallLog(
        task_id=f"agent-run-{run_c_deg.id}-prior",
        caller_module="agent_runtime",
        caller_user_id=sales_user.id,
        preset_name=rep_profile.model_preset,
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_used=share_cap - (bytes_final + 1_200),
        created_at=core_time.beijing_now(),
    ))
    db.commit()
    stream_deg, _ = agent_service.prepare_agent_chat(
        db,
        claims=decode_run_token(claim_c_deg["run_token"]),
        messages=messages,
        tools=rep_tools,
        tool_choice="auto",
    )
    b"".join(stream_deg)
    assert captured_requests[-1]["max_tokens"] == 1_200
    assert "tools" not in captured_requests[-1]

    db.query(AiCallLog).delete()
    db.commit()
    run_c, claim_c = _create_started_run("opt-a-i3-run-c")
    db.add(AiCallLog(
        task_id=f"agent-run-{run_c.id}-prior",
        caller_module="agent_runtime",
        caller_user_id=sales_user.id,
        preset_name=rep_profile.model_preset,
        provider_id=provider.id,
        provider_type="direct",
        model="deepseek-chat",
        prompt_snapshot="{}",
        status="success",
        tokens_used=share_cap - (bytes_final + 799),
        created_at=core_time.beijing_now(),
    ))
    db.commit()
    with pytest.raises(ConflictError, match="Token 预算已用尽"):
        agent_service.prepare_agent_chat(
            db,
            claims=decode_run_token(claim_c["run_token"]),
            messages=messages,
            tools=rep_tools,
            tool_choice="auto",
        )


def test_option_a_item3_max_steps_reached_forces_tool_free_final_step(db, monkeypatch):
    import asyncio
    from app.agent_runtime import token_service
    from app.agent_runtime.token_service import decode_run_token
    from app.ai import agent_service
    from app.ai.models import AiCallLog, AiPreset, AiProvider
    from app.mcp.server import mcp

    runtime_seed.seed_default_profiles(db)
    owner = _create_user(db, "opt-a-i3-steps-owner", "Steps Owner")
    role = ArkRole(name="opt_a_i3_steps_role", label="Option A Steps Role")
    db.add(role)
    db.flush()
    for code in ("agent_runtime:invoke", "customer:read", "knowledge:read"):
        perm = db.query(ArkPermission).filter(ArkPermission.code == code).one_or_none()
        if perm is None:
            perm = ArkPermission(code=code, module=code.split(":")[0], action=code.split(":")[1], label=code)
            db.add(perm)
            db.flush()
        db.add(ArkRolePermission(role_id=role.id, permission_id=perm.id))
    db.add(ArkUserRole(user_id=owner.id, role_id=role.id))

    cust = CustomerAccount(
        customer_code="C-OPT-A-STEPS",
        display_name="Option A Steps Salon",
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
    db.add(CustomerAssignment(
        customer_id=cust.id,
        user_id=owner.id,
        assignment_role="primary",
        assignment_status="active",
        assignment_source="manual",
        effective_from=datetime(2026, 8, 1),
        operated_by=owner.id,
    ))
    provider = AiProvider(
        name="opt-a-i3-steps-provider",
        provider_type="direct",
        api_base="https://models.example/v1",
        api_type="openai",
        is_enabled=True,
    )
    db.add(provider)
    db.flush()
    if db.query(AiPreset).filter(AiPreset.preset_name == "agent_runtime_copilot").one_or_none() is None:
        db.add(AiPreset(
            preset_name="agent_runtime_copilot",
            provider_id=provider.id,
            model="deepseek-chat",
            system_prompt="",
            parameters={"max_tokens": 4000},
            is_enabled=True,
        ))
    db.commit()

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
            "AGENT_RUNTIME_MAX_STEPS_PER_RUN": 20,
            "AGENT_RUNTIME_RUN_TIMEOUT_SECONDS": 600,
            "AGENT_RUNTIME_WORKER_LEASE_SECONDS": 180,
            "AGENT_RUNTIME_DAILY_TOKEN_BUDGET": 2_000_000,
            "AGENT_RUNTIME_RUN_TOKEN_SECRET": "test-opt-a-steps-secret-32-chars",
            "JWT_SECRET_KEY": "test-opt-a-steps-jwt-secret-32-chars",
            "JWT_ALGORITHM": "HS256",
            "AGENT_RUNTIME_WORKER_RUNTIMES_JSON": '{"dsh-worker-steps":["dsh"]}',
        },
    )()
    monkeypatch.setattr(runtime_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(runtime_worker, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(token_service, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(agent_service, "get_settings", lambda: fake_settings)

    cop_profile = runtime_service.get_active_profile(db, "customer_order_copilot")
    max_steps = int(cop_profile.limits_json["max_steps"])
    real_tools = [
        {
            "type": "function",
            "function": {
                "name": f"mcp__ark__{t.name}",
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in asyncio.run(mcp.list_tools())
    ]
    cop_tools = [
        item for item in real_tools
        if item["function"]["name"].split("__", 2)[-1] in set(cop_profile.tool_allowlist)
    ]

    sess = runtime_service.create_session(
        db,
        {"profile_key": "customer_order_copilot", "title": "Steps Cap", "context_type": "customer", "context_id": str(cust.id)},
        user_id=owner.id,
    )
    run = runtime_service.create_run(
        db,
        sess.id,
        {
            "idempotency_key": "opt-a-i3-steps-run",
            "input": {"customer_id": cust.id, "question": "分析客户"},
            "business_ref_type": "customer",
            "business_ref_id": str(cust.id),
        },
        user_id=owner.id,
        permissions=["agent_runtime:invoke", "customer:read", "knowledge:read"],
        roles=["opt_a_i3_steps_role"],
    )
    db.commit()
    claim = runtime_worker.claim_run(db, worker_id="dsh-worker-steps", runtimes=["dsh"])
    runtime_worker.append_worker_events(
        db,
        run.id,
        worker_id="dsh-worker-steps",
        lease_token=claim["lease_token"],
        events=[WorkerEventInput(sequence_no=claim["next_sequence_no"], event_id="steps-start", event_type="run.started", actor_type="runtime", payload={})],
    )

    captured_bodies: list[dict] = []

    class _StepsFakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            chunks = [
                {"id": "step-ok", "choices": [{"delta": {"content": "{}"}, "finish_reason": "stop"}]},
                {"id": "step-ok", "choices": [], "usage": {"prompt_tokens": 500, "completion_tokens": 50, "total_tokens": 550}},
            ]
            for chunk in chunks:
                yield f"data: {json.dumps(chunk)}"
                yield ""
            yield "data: [DONE]"
            yield ""

    class _StepsFakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def stream(self, *_args, **kwargs):
            captured_bodies.append(kwargs.get("json"))
            return _StepsFakeResponse()

    monkeypatch.setattr(agent_service.httpx, "Client", _StepsFakeClient)
    claims = decode_run_token(claim["run_token"])
    msgs = [{"role": "user", "content": "请分析客户订单"}]

    for step in range(1, max_steps + 1):
        stream, _ = agent_service.prepare_agent_chat(
            db,
            claims=claims,
            messages=msgs,
            tools=cop_tools,
            tool_choice="auto",
        )
        b"".join(stream)
        log = db.query(AiCallLog).filter(AiCallLog.task_id.like(f"agent-run-{run.id}-%")).order_by(AiCallLog.id.desc()).first()
        body = captured_bodies[-1]
        if step < max_steps:
            assert "tools" in body and len(body["tools"]) == len(cop_tools)
            assert body.get("tool_choice") == "auto"
            assert log.usage_detail["graceful_final_step"] is False
        else:
            assert "tools" not in body
            assert "tool_choice" not in body
            assert body["messages"][-1] == {"role": "user", "content": agent_service._FINAL_STEP_INSTRUCTION}
            assert log.usage_detail["graceful_final_step"] is True
            assert log.usage_detail["final_step_reason"] == "max_steps"

    with pytest.raises(ConflictError, match="步骤数超过 Profile 限制"):
        agent_service.prepare_agent_chat(
            db,
            claims=claims,
            messages=msgs,
            tools=cop_tools,
            tool_choice="auto",
        )


def test_r5_item1_many_redline_hits_slim_entries_top3_text_and_min_regulars(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    admin = _create_user(db, "r5-i1-admin", "管理员")
    reader = _create_user(db, "r5-i1-reader", "读者")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    reader_id = _actor(reader.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="R5 多红线高密度测试库", category="company", visibility="all_readers")

    def _publish_redline_docs(count: int, shared_tok: str, overlap_tok: str, overlap_indices: set[int]) -> tuple[list[int], set[int]]:
        doc_ids: list[int] = []
        overlap_doc_ids: set[int] = set()
        filler = "严禁未经总监书面签批擅自承诺免运费退换货或品牌代工违规操作条款细则说明。" * 10
        body_base = filler[:205]
        assert 600 <= len(body_base.encode("utf-8")) <= 680
        for idx in range(count):
            extra = f" {overlap_tok} {overlap_tok}" if idx in overlap_indices else ""
            rl_body = f"{shared_tok}{extra} 编号{idx:02d}：{body_base}"
            doc = service.create_document(
                db,
                admin_id,
                comp_lib.id,
                title=f"R5 红线规范 {shared_tok} #{idx:02d}",
                content={
                    "type": "doc",
                    "content": [
                        _heading(1, f"红线禁止条款 {idx:02d}"),
                        _para(rl_body),
                    ],
                },
            )
            metadata_service.put_revision_meta(
                db,
                admin_id,
                doc.draft_revision_id,
                {"knowledge_type": "sop", "sections": [{"section_index": 0, "audience": "redline"}]},
            )
            service.submit_document(db, admin_id, doc.id)
            service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
            doc_ids.append(doc.id)
            if idx in overlap_indices:
                overlap_doc_ids.add(doc.id)
        db.commit()
        return doc_ids, overlap_doc_ids

    # Case A: 9 red-line sections (~660 B each), default limit=8 via real MCP _search on SQLite
    _case_a_docs, case_a_overlap_docs = _publish_redline_docs(9, "R5CaseAToken", "R5OverlapA", {2, 5, 7})
    raw_a = mcp_knowledge_tools._search(db, reader_id, "R5CaseAToken R5OverlapA")
    assert len(raw_a.encode("utf-8")) <= 12_000
    data_a = json.loads(raw_a)["data"]
    assert len(data_a["redlines"]) + int(data_a.get("omitted_redlines") or 0) == 9
    assert len(data_a["redlines"]) == 9
    top3_a_doc_ids = {int(rl["evidence_ref"].split(":")[1]) for rl in data_a["redlines"][:3]}
    assert top3_a_doc_ids == case_a_overlap_docs
    for rl in data_a["redlines"][:3]:
        assert set(rl.keys()) <= {"evidence_ref", "title", "section_text", "section_text_truncated"}
        assert "snippet" not in rl
        assert len(rl["section_text"].encode("utf-8")) >= 300
    for rl in data_a["redlines"][3:]:
        assert set(rl.keys()) <= {"evidence_ref", "title", "snippet", "section_text_truncated"}
        assert "section_text" not in rl
        assert rl.get("section_text_truncated") is True
        assert rl.get("snippet") and len(rl["snippet"]) <= 201

    # Case B: 23 red-line sections (~660 B each), limit=20 via real MCP _search on SQLite
    _case_b_docs, case_b_overlap_docs = _publish_redline_docs(23, "R5CaseBToken", "R5OverlapB", {4, 11, 18})
    raw_b = mcp_knowledge_tools._search(db, reader_id, "R5CaseBToken R5OverlapB", limit=20)
    assert len(raw_b.encode("utf-8")) <= 12_000
    data_b = json.loads(raw_b)["data"]
    assert len(data_b["redlines"]) >= 3
    top3_b_doc_ids = {int(rl["evidence_ref"].split(":")[1]) for rl in data_b["redlines"][:3]}
    assert top3_b_doc_ids == case_b_overlap_docs
    for rl in data_b["redlines"][:3]:
        assert set(rl.keys()) <= {"evidence_ref", "title", "section_text", "section_text_truncated"}
        assert "snippet" not in rl
        assert len(rl["section_text"].encode("utf-8")) >= 300
    for rl in data_b["redlines"][3:]:
        assert "section_text" not in rl
        if set(rl.keys()) == {"evidence_ref"}:
            assert bool(rl["evidence_ref"])
        else:
            assert set(rl.keys()) <= {"evidence_ref", "title", "snippet", "section_text_truncated"}
            assert rl.get("section_text_truncated") is True
            assert rl.get("snippet") and len(rl["snippet"]) <= 201
    if data_b.get("omitted_redlines"):
        assert len(data_b.get("omitted_redline_refs") or []) == data_b["omitted_redlines"]
    assert len(data_b["redlines"]) + int(data_b.get("omitted_redlines") or 0) == 23
    redline_refs_in_items_b = {
        it["evidence_ref"]
        for it in data_b["items"]
        if it.get("is_redline_companion") or it.get("audience") == "redline"
    }
    redline_refs_in_redlines_b = {rl["evidence_ref"] for rl in data_b["redlines"]}
    assert redline_refs_in_items_b == redline_refs_in_redlines_b

    # Case C1: Real SQLite _search with 3 long red-lines (~3,000 B) + 10 heavy regular sections (>= 3 regular items preserved)
    heavy_lib = service.create_library(
        db,
        admin_id,
        name="R5 知识总库" + ("规范名称" * 20),
        category="company",
        visibility="all_readers",
    )
    long_title_suffix = "超长标题文档说明条款规范细则" * 16
    long_sec_suffix = "超长章节小节标题条款要求说明" * 16
    rl_long_body = ("R5MixedHeavyToken 严禁未获书面签批擅自免除运费或承诺加急交期。" * 52)[:1000]
    for i in range(3):
        rl_doc = service.create_document(
            db,
            admin_id,
            heavy_lib.id,
            title=f"R5红线文档{i}{long_title_suffix}"[:250],
            content={
                "type": "doc",
                "content": [_heading(1, f"红线{i}{long_sec_suffix}"[:250]), _para(rl_long_body)],
            },
        )
        metadata_service.put_revision_meta(
            db,
            admin_id,
            rl_doc.draft_revision_id,
            {"knowledge_type": "craft", "sections": [{"section_index": 0, "audience": "redline"}]},
        )
        service.submit_document(db, admin_id, rl_doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])

    reg_body = "R5MixedHeavyToken 常规售后处理与质检复核流程详细说明：" + ("收到客户反馈后核验开箱视频与单号。" * 10)
    for j in range(10):
        reg_doc = service.create_document(
            db,
            admin_id,
            heavy_lib.id,
            title=f"R5常规文档{j}{long_title_suffix}"[:250],
            content={
                "type": "doc",
                "content": [
                    _heading(1, f"一级{j}{long_sec_suffix}"[:250]),
                    _para("概述背景。"),
                    _heading(2, f"二级{j}{long_sec_suffix}"[:250]),
                    _para("适用范围。"),
                    _heading(3, f"三级{j}{long_sec_suffix}"[:250]),
                    _para(reg_body),
                ],
            },
        )
        metadata_service.put_revision_meta(
            db,
            admin_id,
            reg_doc.draft_revision_id,
            {
                "knowledge_type": "craft",
                "sections": [
                    {"section_index": 0, "audience": "internal"},
                    {"section_index": 1, "audience": "internal"},
                    {"section_index": 2, "audience": "internal"},
                ],
            },
        )
        service.submit_document(db, admin_id, reg_doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
    db.commit()

    for lim in (8, 20):
        raw_c1 = mcp_knowledge_tools._search(db, reader_id, "R5MixedHeavyToken", limit=lim)
        assert len(raw_c1.encode("utf-8")) <= 12_000
        data_c1 = json.loads(raw_c1)["data"]
        assert len(data_c1["redlines"]) + int(data_c1.get("omitted_redlines") or 0) == 3
        assert len(data_c1["redlines"]) == 3
        for rl in data_c1["redlines"]:
            assert len(rl["section_text"].encode("utf-8")) >= 300
        kept_regs_c1 = [
            it for it in data_c1["items"]
            if not it.get("is_redline_companion") and it.get("audience") != "redline"
        ]
        assert len(kept_regs_c1) >= 3

    # Case C2: Combined 9 redlines + 8 regular items AND 23 redlines + 20 regular items through _fit_ok
    def _build_mixed_payload(n_rl: int, n_reg: int) -> dict:
        rl_txt = ("严禁未经总监书面签批擅自承诺免运费退换货或品牌代工。" * 25)[:220]
        reg_txt = ("收到买家退货申请后须在二十四小时内核对签收单、批次号与完整开箱视频记录。" * 6)[:240]
        items, rls, evs = [], [], []
        for i in range(n_rl):
            ref = f"knowledge:{1000 + i}:{2000 + i}:0"
            hit = {
                "library_id": 1,
                "library_name": "外贸业务知识库",
                "library_category": "company",
                "document_id": 1000 + i,
                "revision_id": 2000 + i,
                "version_no": 1,
                "section_index": 0,
                "chunk_no": 0,
                "content_hash": f"{i:064x}",
                "heading_path": [f"红线条款 {i}"],
                "title": f"外贸红线政策文档 {i}",
                "section_title": f"红线条款 {i}",
                "snippet": rl_txt[:240],
                "score": 5.0 - i * 0.01,
                "knowledge_type": "sop",
                "unit_kind": "rule",
                "audience": "redline",
                "customer_status": "none",
                "authority_level": "policy",
                "review_due": None,
                "valid_until": None,
                "disputed": False,
                "is_redline_companion": i < 3,
                "evidence_ref": ref,
            }
            if i < 3:
                hit["section_text"] = f"红线条款 {i}\n{rl_txt}"
            items.append({k: hit[k] for k in service._REDLINE_ITEM_STUB_KEYS if k in hit})
            rls.append(dict(hit))
            evs.append({
                "evidence_ref": ref,
                "content_hash": hit["content_hash"],
                "evidence_content_hash": hit["content_hash"],
                "audience": "redline",
                "authority_level": "policy",
                "freshness": "current",
            })
        for j in range(n_reg):
            ref = f"knowledge:{3000 + j}:{4000 + j}:1"
            hit = {
                "library_id": 1,
                "library_name": "外贸业务知识库",
                "library_category": "company",
                "document_id": 3000 + j,
                "revision_id": 4000 + j,
                "version_no": 1,
                "section_index": 1,
                "chunk_no": 0,
                "content_hash": f"{100 + j:064x}",
                "heading_path": [f"常规流程 {j}"],
                "title": f"外贸售后标准流程 {j}",
                "section_title": f"常规流程 {j}",
                "snippet": reg_txt[:240],
                "score": 4.0 - j * 0.01,
                "knowledge_type": "sop",
                "unit_kind": "rule",
                "audience": "internal",
                "customer_status": "none",
                "authority_level": "sop",
                "review_due": None,
                "valid_until": None,
                "disputed": False,
                "is_redline_companion": False,
                "evidence_ref": ref,
            }
            items.append(hit)
            evs.append({
                "evidence_ref": ref,
                "content_hash": hit["content_hash"],
                "evidence_content_hash": hit["content_hash"],
                "audience": "internal",
                "authority_level": "sop",
                "freshness": "current",
            })
        return {
            "count": len(items),
            "items": items,
            "redlines": rls,
            "evidence_refs": evs,
            "generation": 1,
            "truncated": False,
        }

    for n_rl, n_reg in ((9, 8), (23, 20)):
        raw_c2 = mcp_knowledge_tools._fit_ok(_build_mixed_payload(n_rl, n_reg), max_bytes=12_000)
        assert len(raw_c2.encode("utf-8")) <= 12_000
        data_c2 = json.loads(raw_c2)["data"]
        assert len(data_c2["redlines"]) >= 3
        for rl in data_c2["redlines"][:3]:
            assert len(rl["section_text"].encode("utf-8")) >= 300
        for rl in data_c2["redlines"][3:]:
            if set(rl.keys()) == {"evidence_ref"}:
                assert bool(rl["evidence_ref"])
            else:
                assert rl.get("snippet")
                assert rl.get("section_text_truncated") is True
        if data_c2.get("omitted_redlines"):
            assert len(data_c2.get("omitted_redline_refs") or []) == data_c2["omitted_redlines"]
        assert len(data_c2["redlines"]) + int(data_c2.get("omitted_redlines") or 0) == n_rl
        kept_regs_c2 = [
            it for it in data_c2["items"]
            if not it.get("is_redline_companion") and it.get("audience") != "redline"
        ]
        assert len(kept_regs_c2) >= 3


def test_r5_item2_section_read_trims_en_text_before_chinese_body(db, monkeypatch):
    monkeypatch.setattr(core_time, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 12, 15))
    monkeypatch.setattr(service, "beijing_today", lambda: date(2026, 12, 15))

    admin = _create_user(db, "r5-i2-admin", "管理员")
    reader = _create_user(db, "r5-i2-reader", "读者")
    db.commit()
    admin_id = _actor(admin.id, "knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
    reader_id = _actor(reader.id, "knowledge:read")

    comp_lib = service.create_library(db, admin_id, name="R5 英文超长裁剪测试库", category="company", visibility="all_readers")

    def _publish_sec(title: str, zh_body: str, en_text: str):
        doc = service.create_document(
            db,
            admin_id,
            comp_lib.id,
            title=title,
            content={"type": "doc", "content": [_heading(1, f"{title} 条款"), _para(zh_body)]},
        )
        metadata_service.put_revision_meta(
            db,
            admin_id,
            doc.draft_revision_id,
            {
                "knowledge_type": "sop",
                "sections": [{"section_index": 0, "audience": "customer_request", "en_text": en_text}],
            },
        )
        service.submit_document(db, admin_id, doc.id)
        service.approve_request(db, admin_id, service.list_approvals(db, admin_id)[0]["id"])
        return doc

    # (a) ~1.5 KB Chinese body + 15,000-char en_text -> <= 12,000 B, Chinese body intact, en_text trimmed
    zh_end_a = "R5_ZH_END_A"
    zh_body_a = ("R5EnTrimA 售后核验流程：收到买家退货申请后须核对签收单、批次号与完整开箱视频。" * 13) + zh_end_a
    assert 1_400 <= len(zh_body_a.encode("utf-8")) <= 1_700
    en_15k = ("English customer policy detail for hair extensions orders. " * 260)[:15_000]
    doc_a = _publish_sec("R5 场景A", zh_body_a, en_15k)

    # (b) ~6 KB Chinese body + 8,000-char en_text -> <= 12,000 B, full 6 KB Chinese body intact, en_text trimmed
    zh_end_b = "R5_ZH_END_B"
    zh_body_b = ("R5EnTrimB 外贸定制发块交付及质量异议标准作业指导细则说明。" * 76) + zh_end_b
    assert 5_800 <= len(zh_body_b.encode("utf-8")) <= 6_300
    en_8k = ("English standard operating guidance for salon orders. " * 160)[:8_000]
    doc_b = _publish_sec("R5 场景B", zh_body_b, en_8k)

    # (c) ~13.5 KB Chinese body + 8,000-char en_text -> en_text dropped first, then Chinese body trimmed to fit <= 12,000 B
    zh_end_c = "R5_ZH_END_C"
    zh_body_c = ("R5EnTrimC 超长中文技术标准与交付条款规范说明。" * 210) + zh_end_c
    assert len(zh_body_c.encode("utf-8")) >= 13_000
    doc_c = _publish_sec("R5 场景C", zh_body_c, en_8k)

    # (d) OpenClaw /agent/knowledge/sections (~2 KB Chinese body + 18,000-char en_text)
    zh_end_d = "R5_ZH_END_D"
    zh_body_d = ("R5EnTrimD 对客回复与售后核验规范说明。" * 35) + zh_end_d
    assert 1_800 <= len(zh_body_d.encode("utf-8")) <= 2_200
    en_18k = ("English extended policy details for overseas salons. " * 360)[:18_000]
    doc_d = _publish_sec("R5 场景D", zh_body_d, en_18k)
    db.commit()

    raw_a = mcp_knowledge_tools._get_section(db, reader_id, doc_a.id, 0)
    assert len(raw_a.encode("utf-8")) <= 12_000
    data_a = json.loads(raw_a)["data"]
    sec_a = data_a["section"]
    assert data_a["truncated"] is True
    assert zh_end_a in sec_a["section_text"]
    assert not sec_a.get("section_text_truncated")
    assert sec_a.get("en_text_truncated") is True
    assert len(sec_a["en_text"]) < 15_000

    raw_b = mcp_knowledge_tools._get_section(db, reader_id, doc_b.id, 0)
    assert len(raw_b.encode("utf-8")) <= 12_000
    data_b = json.loads(raw_b)["data"]
    sec_b = data_b["section"]
    assert data_b["truncated"] is True
    assert zh_end_b in sec_b["section_text"]
    assert not sec_b.get("section_text_truncated")
    assert sec_b.get("en_text_truncated") is True
    assert len(sec_b["en_text"]) < 8_000

    raw_c = mcp_knowledge_tools._get_section(db, reader_id, doc_c.id, 0)
    assert len(raw_c.encode("utf-8")) <= 12_000
    data_c = json.loads(raw_c)["data"]
    sec_c = data_c["section"]
    assert data_c["truncated"] is True
    assert sec_c["en_text"] == ""
    assert sec_c.get("en_text_truncated") is True
    assert sec_c.get("section_text_truncated") is True
    assert len(sec_c["section_text"].encode("utf-8")) >= 9_000

    app = FastAPI()
    app.include_router(sales_agent_router.router, prefix="/api/sales-automation")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_sales_agent] = lambda: {
        **reader_id,
        "permissions": ["sales_automation:invoke", "knowledge:read"],
    }
    sa_client = TestClient(app)
    try:
        http_res = sa_client.get(
            "/api/sales-automation/agent/knowledge/sections",
            params={"document_id": doc_d.id, "section_index": 0},
        )
        assert http_res.status_code == 200
        http_sec = http_res.json()["data"]
        http_bytes = len(json.dumps(http_sec, ensure_ascii=False).encode("utf-8"))
        assert http_bytes <= 16_000
        assert zh_end_d in http_sec["section_text"]
        assert not http_sec.get("section_text_truncated")
        assert http_sec.get("en_text_truncated") is True
        assert len(http_sec["en_text"]) < 18_000
    finally:
        sa_client.close()











