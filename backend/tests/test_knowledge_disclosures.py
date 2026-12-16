"""Comprehensive tests for KH-5 disclosures, hash inheritance, fail-closed bindings, price authority, and metadata."""

from datetime import date, datetime
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.auth.dependencies import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.knowledge import disclosure_service, metadata_service, router, service
from app.knowledge.models import (
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
)
from app.knowledge.reply_sources import content_hash
from app.whatsapp_translation import reply_direct, reply_profile, reply_service
from tests.reply_support import binding, mock_model, output, publish, request, seed_reply


def _heading(level: int, text_str: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text_str}]}


def _para(text_str: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text_str}]}


def _client(db, identity: dict) -> TestClient:
    app = FastAPI()
    app.include_router(router.router, prefix="/api/knowledge")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity
    return TestClient(app)


def test_metadata_409_pending_auto_fork_published_and_en_verified_reset(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": [],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }
    client = _client(db, admin)

    doc = service.create_document(
        db,
        admin,
        library.id,
        title="色号英文对照",
        content={"type": "doc", "content": [_heading(2, "色号A"), _para("#1B 自然黑文本。")]},
    )
    rev1_id = doc.draft_revision_id
    r_meta = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={
            "knowledge_type": "product_spec",
            "unit_kind": "rule",
            "authority_level": "policy",
            "sections": [
                {
                    "section_index": 0,
                    "audience": "customer_request",
                    "en_text": "#1B Natural Black.",
                    "is_en_verified": True,
                    "aliases": ["1B"],
                }
            ],
        },
    )
    assert r_meta.status_code == 200, r_meta.text
    assert r_meta.json()["data"]["sections"][0]["is_en_verified"] is True

    app1 = service.submit_document(db, admin, doc.id)
    # 1. Pending approval revision rejects metadata writes with 409
    pending_edit = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={"knowledge_type": "sales_sop"},
    )
    assert pending_edit.status_code == 409

    service.approve_request(db, admin, app1.id)
    db.refresh(doc)
    assert doc.published_revision_id == rev1_id

    # 2. Writing metadata on published revision auto-forks a new draft revision and can submit without body edits
    forked = client.put(
        f"/api/knowledge/revisions/{rev1_id}/meta",
        json={"knowledge_type": "oem_policy", "valid_until": "2028-12-31"},
    )
    assert forked.status_code == 200, forked.text
    fork_data = forked.json()["data"]
    assert fork_data["forked"] is True
    assert fork_data["revision_id"] != rev1_id
    assert fork_data["knowledge_type"] == "oem_policy"
    assert fork_data["sections"][0]["is_en_verified"] is True  # unchanged text hash keeps verified flag

    app2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, app2.id)
    db.refresh(doc)
    assert doc.published_revision_id == fork_data["revision_id"]

    # 3. Changing body text under same heading_path inherits audience/en_text but resets is_en_verified=False
    rev3 = service.save_document(
        db,
        admin,
        doc.id,
        title="色号英文对照",
        content={"type": "doc", "content": [_heading(2, "色号A"), _para("#1B 自然黑已修改正文。")]},
    )
    meta3 = metadata_service.get_revision_meta(db, admin, rev3.id)
    assert meta3["sections"][0]["audience"] == "customer_request"
    assert meta3["sections"][0]["en_text"] == "#1B Natural Black."
    assert meta3["sections"][0]["is_en_verified"] is False
    client.close()


def test_import_by_hash_lookup_inheritance_and_same_screen_dual_approval(db, monkeypatch, tmp_path):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    reviewer_only = {
        "sub": str(identity.user_id),
        "roles": [],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }
    dual_admin = {
        **reviewer_only,
        "permissions": [*reviewer_only["permissions"], "knowledge_disclosure:review"],
    }

    # Publish doc with 2 unique sections and 1 duplicated-hash scenario later
    doc = service.create_document(
        db,
        dual_admin,
        library.id,
        title="核心规则文档",
        content={
            "type": "doc",
            "content": [
                _heading(2, "条款一"),
                _para("不变量条款内容"),
                _heading(2, "条款二"),
                _para("旧版对客参数 500 个起订"),
            ],
        },
    )
    app1 = service.submit_document(db, dual_admin, doc.id)
    service.approve_request(db, dual_admin, app1.id)
    db.refresh(doc)
    rev1_id = doc.published_revision_id

    secs = db.query(KnowledgeSection).filter(
        KnowledgeSection.revision_id == rev1_id,
        KnowledgeSection.chunk_no == 0,
    ).order_by(KnowledgeSection.section_index).all()

    # Import using shifted wrong section_index; hash lookup must resolve exact index 0 and mark active,
    # while unfound hash becomes needs_review
    profile_path = tmp_path / "import_hash_lookup.json"
    profile_path.write_text(
        json.dumps([
            {
                "document_id": doc.id,
                "revision_id": rev1_id,
                "section_index": 99,
                "content_hash": secs[0].content_hash,
                "policy_version": "test-v1",
                "purpose": "public_fact",
                "mandatory": False,
            },
            {
                "document_id": doc.id,
                "revision_id": rev1_id,
                "section_index": 1,
                "content_hash": "a" * 64,
                "policy_version": "test-v1",
                "purpose": "constraint",
                "mandatory": True,
            },
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(profile_path))
    imp = disclosure_service.import_disclosures_from_profile(db, dual_admin)
    assert imp["active"] == 1
    assert imp["needs_review"] == 1
    imported_rows = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == doc.id,
        KnowledgeDisclosure.status == "active",
    ).all()
    assert len(imported_rows) == 1
    assert imported_rows[0].section_index == 0

    # Approve imported needs_review mandatory constraint (must reject is_shareable=True with 422, accept False)
    pending_row = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == doc.id,
        KnowledgeDisclosure.status == "needs_review",
    ).one()
    with pytest.raises(service.ValidationError):
        disclosure_service.approve_disclosure(db, dual_admin, pending_row.id, is_shareable=True, has_price_authority=False)
    disclosure_service.approve_disclosure(db, dual_admin, pending_row.id, is_shareable=False, has_price_authority=False)

    service.save_document(
        db,
        dual_admin,
        doc.id,
        title="核心规则文档",
        content={
            "type": "doc",
            "content": [
                _heading(2, "新增导语"),
                _para("新增纯介绍段落"),
                _heading(2, "条款一"),
                _para("不变量条款内容"),
                _heading(2, "条款二"),
                _para("新版已修改对客参数 300 个起订"),
            ],
        },
    )
    app2 = service.submit_document(db, dual_admin, doc.id)

    # Normal reviewer without knowledge_disclosure:review cannot dual-approve
    with pytest.raises(service.ForbiddenError):
        service.approve_request(db, reviewer_only, app2.id, approve_disclosures=True)

    # Normal approval keeps unchanged hash active (inherited to new section_index 1!) and changed entry needs_review
    service.approve_request(db, reviewer_only, app2.id, approve_disclosures=False)
    db.refresh(doc)
    rev2_id = doc.published_revision_id
    v2_discs = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == rev2_id).order_by(KnowledgeDisclosure.id).all()
    inherited_active = [d for d in v2_discs if d.content_hash == secs[0].content_hash and d.status == "active"]
    assert len(inherited_active) == 1
    assert inherited_active[0].section_index == 1
    assert inherited_active[0].inherited_from_id is not None

    # Same-screen dual approval on v3 activates inherited_unchanged rows only, leaving new_customer_request needs_review
    rev3_pre = service.save_document(
        db,
        dual_admin,
        doc.id,
        title="核心规则文档",
        content={
            "type": "doc",
            "content": [
                _heading(2, "条款一"),
                _para("不变量条款内容"),
                _heading(2, "待双批延续条款"),
                _para("固定说明等待同屏核准"),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        dual_admin,
        rev3_pre.id,
        {"sections": [{"section_index": 1, "audience": "customer_request", "aliases": ["延续说明"]}]},
    )
    app3_pre = service.submit_document(db, dual_admin, doc.id)
    service.approve_request(db, reviewer_only, app3_pre.id, approve_disclosures=False)

    rev3 = service.save_document(
        db,
        dual_admin,
        doc.id,
        title="核心规则文档",
        content={
            "type": "doc",
            "content": [
                _heading(2, "条款一"),
                _para("不变量条款内容"),
                _heading(2, "待双批延续条款"),
                _para("固定说明等待同屏核准"),
                _heading(2, "全新对客条款"),
                _para("双批核准内容 USD 99"),
            ],
        },
    )
    metadata_service.put_revision_meta(
        db,
        dual_admin,
        rev3.id,
        {"sections": [{"section_index": 2, "audience": "customer_request", "aliases": ["双批报价"]}]},
    )
    app3 = service.submit_document(db, dual_admin, doc.id)
    detail = service.get_approval_detail(db, dual_admin, app3.id)
    assert detail["can_approve_disclosures"] is True
    assert any(item["section_index"] == 2 and "双批核准内容" in item["snippet"] for item in detail["pending_disclosures"])

    service.approve_request(
        db,
        dual_admin,
        app3.id,
        approve_disclosures=True,
    )
    v3_inherited = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.revision_id == rev3.id,
        KnowledgeDisclosure.section_index == 1,
    ).one()
    assert v3_inherited.status == "active"

    v3_new_req = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.revision_id == rev3.id,
        KnowledgeDisclosure.section_index == 2,
    ).one()
    assert v3_new_req.status == "needs_review"

    approved_new = disclosure_service.approve_disclosure(
        db,
        dual_admin,
        v3_new_req.id,
        is_shareable=True,
        has_price_authority=True,
    )
    assert approved_new["status"] == "active"
    assert approved_new["is_shareable"] is True
    assert approved_new["has_price_authority"] is True


def test_mandatory_one_of_three_needs_review_forces_auto_handoff_zero_send(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}

    p1 = publish(db, admin, library.id, "Redline One", "Rule 1 strictly enforced.")
    p2 = publish(db, admin, library.id, "Redline Two", "Rule 2 strictly enforced.")
    p3 = publish(db, admin, library.id, "Redline Three", "Rule 3 strictly enforced.")

    # Clear profile and seed DB disclosures directly: 2 active + 1 needs_review mandatory constraints
    for idx, (pub_doc, st) in enumerate(((p1, "active"), (p2, "active"), (p3, "needs_review")), start=1):
        sec_text = f"Rule {idx} strictly enforced."
        db.add(
            KnowledgeDisclosure(
                document_id=pub_doc["document_id"],
                revision_id=pub_doc["revision_id"],
                section_index=0,
                content_hash=content_hash(sec_text),
                purpose="constraint",
                is_mandatory=True,
                status=st,
                policy_version="test-v1",
                created_by=identity.user_id,
            )
        )
    db.commit()

    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])
    draft = "Sure, we can ship with special waiver."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))

    res_fail = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res_fail.auto_action == "handoff"
    assert res_fail.reply_segments == []
    assert "knowledge_unavailable" in res_fail.risk_flags

    # Approve the 3rd mandatory disclosure -> next request succeeds cleanly
    d3 = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == p3["document_id"],
        KnowledgeDisclosure.status == "needs_review",
    ).one()
    disclosure_service.approve_disclosure(db, admin, d3.id)

    res_ok = reply_service.suggest_reply(db, identity, request(mode="auto", request_id="22222222-2222-4222-8222-222222222222"))
    assert res_ok.auto_action == "reply"
    assert res_ok.reply_segments == [draft]
    assert "knowledge_unavailable" not in res_ok.risk_flags


def test_price_authority_guardrail_and_env_override_by_hash_and_section(db, monkeypatch):
    identity, _, library, policy, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    priced = publish(db, admin, library.id, "Sample Price List", "Standard price is USD 150 per pack.")

    sec_hash_price = content_hash("Standard price is USD 150 per pack.")
    pol_hash = content_hash(policy["content_text"])

    db.add_all([
        KnowledgeDisclosure(
            document_id=policy["document_id"],
            revision_id=policy["revision_id"],
            section_index=0,
            content_hash=pol_hash,
            purpose="constraint",
            is_mandatory=True,
            status="active",
            policy_version="v1",
            created_by=identity.user_id,
        ),
        KnowledgeDisclosure(
            document_id=priced["document_id"],
            revision_id=priced["revision_id"],
            section_index=0,
            content_hash=sec_hash_price,
            purpose="public_fact",
            is_mandatory=False,
            has_price_authority=False,  # NOT authorized for pricing!
            aliases=["price", "pack"],
            status="active",
            policy_version="v1",
            created_by=identity.user_id,
        ),
    ])
    db.commit()
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    draft = "Our sample price is USD 150 per pack."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res_unauth = reply_service.suggest_reply(
        db,
        identity,
        request(mode="auto", messages=[{"role": "customer", "text": "What is the pack price?"}]),
    )
    assert res_unauth.auto_action == "handoff"
    assert res_unauth.reply_segments == []
    assert "price_unverified" in res_unauth.risk_flags

    # Direct env override matched by (document_id, content_hash) to blocked suppresses the disclosure
    monkeypatch.setattr(
        settings,
        "WHATSAPP_REPLY_SOURCE_BINDINGS",
        [
            {
                "document_id": priced["document_id"],
                "revision_id": priced["revision_id"],
                "section_index": 9,  # intentionally mismatched index; hash must match first!
                "content_hash": sec_hash_price,
                "policy_version": "override-block",
                "purpose": "blocked",
                "mandatory": False,
            }
        ],
    )
    loaded = reply_profile.source_profile(settings, db=db)
    blocked_entries = [b for b in loaded if b.document_id == priced["document_id"]]
    assert len(blocked_entries) == 1
    assert blocked_entries[0].purpose == "blocked"


def test_disclosure_review_endpoints_return_block_and_acl(db, monkeypatch):
    identity, _, library, policy, _, _ = seed_reply(db, monkeypatch)
    no_disc_perm = {
        "sub": str(identity.user_id),
        "roles": [],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }
    disc_reviewer = {
        **no_disc_perm,
        "permissions": [*no_disc_perm["permissions"], "knowledge_disclosure:review"],
    }
    disc = KnowledgeDisclosure(
        document_id=policy["document_id"],
        revision_id=policy["revision_id"],
        section_index=0,
        content_hash=content_hash(policy["content_text"]),
        purpose="public_fact",
        status="needs_review",
        created_by=identity.user_id,
    )
    db.add(disc)
    db.commit()

    denied_client = _client(db, no_disc_perm)
    assert denied_client.get("/api/knowledge/disclosures").status_code == 403
    assert denied_client.post(f"/api/knowledge/disclosures/{disc.id}/approve", json={}).status_code == 403
    denied_client.close()

    client = _client(db, disc_reviewer)
    listed = client.get("/api/knowledge/disclosures", params={"status": "needs_review"})
    assert listed.status_code == 200
    assert len(listed.json()["data"]["items"]) == 1

    returned = client.post(f"/api/knowledge/disclosures/{disc.id}/return", json={"return_note": "请补充英文译文"})
    assert returned.status_code == 200
    assert returned.json()["data"]["status"] == "returned"
    assert returned.json()["data"]["return_note"] == "请补充英文译文"

    approved = client.post(
        f"/api/knowledge/disclosures/{disc.id}/approve",
        json={"is_shareable": True, "has_price_authority": True, "aliases": ["红线别名"]},
    )
    assert approved.status_code == 200
    assert approved.json()["data"]["status"] == "active"
    assert approved.json()["data"]["has_price_authority"] is True

    blocked = client.post(f"/api/knowledge/disclosures/{disc.id}/block", json={"return_note": "临时停用"})
    assert blocked.status_code == 200
    assert blocked.json()["data"]["status"] == "blocked"
    client.close()
