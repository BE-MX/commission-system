"""Discriminating tests for Enterprise Knowledge Hub Batch 2 (KH-7, KH-3, KH-4)."""

from datetime import date, datetime
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.bootstrap.seed_knowledge_hub import seed_knowledge_hub_dicts_in_db
from app.core.database import get_db
from app.knowledge import ai_prompt_service, metadata_service, router, service
from app.knowledge.models import (
    KnowledgeAiJob,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
)
from app.knowledge.reply_sources import content_hash
from app.system.models import SysDict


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
