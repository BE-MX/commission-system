"""Tests for KH-6 revision withdraw, revert, taint management, and read-only impact view."""

from datetime import datetime
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.core.database import get_db
from app.customer.models import CustomerResearchTask
from app.knowledge import disclosure_service, retrieval, router, sections, service
from app.knowledge.models import (
    KnowledgeApprovalRequest,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeRevisionFlag,
    KnowledgeRevisionMeta,
)
from app.knowledge.reply_sources import content_hash
from app.whatsapp.assistant_models import WhatsAppAssistantRun
from app.whatsapp.models import WhatsAppAccount
from app.whatsapp_translation import reply_profile, reply_service
from tests.mail_outreach_helpers import NOW, make_draft, seed_graph
from tests.reply_support import binding, mock_model, output, publish, request, seed_reply


def _doc_json(heading: str, body: str) -> dict:
    return {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": heading}]},
            {"type": "paragraph", "content": [{"type": "text", "text": body}]},
        ],
    }


def _client(db, identity: dict) -> TestClient:
    app = FastAPI()
    app.include_router(router.router, prefix="/api/knowledge")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: identity
    return TestClient(app)


def test_withdraw_falls_back_restores_disclosures_cancels_pending_and_updates_retrieval(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin", "knowledge_disclosure:review"],
    }
    client = _client(db, admin)

    # Publish v1 and approve a customer disclosure on section 0
    doc = service.create_document(db, admin, library.id, title="工艺政策", content=_doc_json("标准工期", "AlphaLegacy7days production turnaround."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)
    db.add(
        KnowledgeDisclosure(
            document_id=doc.id,
            revision_id=r1_id,
            section_index=0,
            content_hash=content_hash("AlphaLegacy7days production turnaround."),
            purpose="public_fact",
            is_shareable=True,
            aliases=["7days"],
            status="active",
            approved_by=identity.user_id,
            approved_at=NOW,
        )
    )
    db.commit()

    # Publish v2 with changed text + disclosure override, then submit v3 (pending)
    r2 = service.save_document(db, admin, doc.id, title="工艺政策", content=_doc_json("标准工期", "BetaFaulty30days withdrawn phrasing."))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id, approve_disclosures=True, disclosure_overrides=[{"section_index": 0, "is_shareable": True}])
    db.commit()

    r3 = service.save_document(db, admin, doc.id, title="工艺政策", content=_doc_json("标准工期", "GammaPending20days draft."))
    req3 = service.submit_document(db, admin, doc.id)
    db.commit()
    gen_before = sections.current_generation(db)

    # Withdraw v2
    resp = client.post(f"/api/knowledge/documents/{doc.id}/withdraw", json={"reason": "v2 包含错误交期承诺"})
    assert resp.status_code == 200, resp.text
    payload = resp.json()["data"]
    assert payload["withdrawn_revision_id"] == r2.id
    assert payload["published_revision_id"] == r1_id
    assert payload["status"] == "published"
    assert payload["cancelled_approvals"] == 1
    assert payload["generation"] > gen_before

    db.expire_all()
    refreshed_doc = db.query(KnowledgeDocument).filter(KnowledgeDocument.id == doc.id).one()
    assert refreshed_doc.published_revision_id == r1_id
    assert refreshed_doc.pending_approval_id is None

    # v2 flagged withdrawn
    flag_row = db.query(KnowledgeRevisionFlag).filter(KnowledgeRevisionFlag.revision_id == r2.id, KnowledgeRevisionFlag.flag == "withdrawn").one()
    assert "错误交期" in flag_row.reason

    # Pending v3 request cancelled
    refreshed_req3 = db.query(KnowledgeApprovalRequest).filter(KnowledgeApprovalRequest.id == req3.id).one()
    assert refreshed_req3.status == "cancelled"

    # Disclosures: v2 retired, v1 restored active
    d_r2 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == r2.id).all()
    assert d_r2 and all(d.status == "retired" for d in d_r2)
    d_r1 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == r1_id).one()
    assert d_r1.status == "active"

    # Retrieval hides v2 and finds v1
    v2_hits = retrieval.search(db, admin, "BetaFaulty30days", limit=5)
    assert not any(h["revision_id"] == r2.id for h in v2_hits)
    v1_hits = retrieval.search(db, admin, "AlphaLegacy7days", limit=5)
    assert any(h["revision_id"] == r1_id for h in v1_hits)


def test_withdraw_skips_tainted_prior_revision_and_drops_to_draft_when_no_clean_target(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }
    client = _client(db, admin)

    doc = service.create_document(db, admin, library.id, title="测试回退", content=_doc_json("S", "TaintV1UniquePhrase here."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)

    r2 = service.save_document(db, admin, doc.id, title="测试回退", content=_doc_json("S", "BadV2UniquePhrase here."))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id)
    db.commit()

    # Taint v1 first
    taint_resp = client.post(f"/api/knowledge/revisions/{r1_id}/taint", json={"reason": "historical inaccurate price"})
    assert taint_resp.status_code == 200

    # Withdrawing v2 cannot fall back to tainted v1 -> falls all the way to draft
    wd_resp = client.post(f"/api/knowledge/documents/{doc.id}/withdraw", json={"reason": "v2 must go offline"})
    assert wd_resp.status_code == 200
    data = wd_resp.json()["data"]
    assert data["published_revision_id"] is None
    assert data["status"] == "draft"

    db.expire_all()
    meta_rows = db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id.in_([r1_id, r2.id])).all()
    assert all(not m.is_active for m in meta_rows)
    assert retrieval.search(db, admin, "TaintV1UniquePhrase", limit=5) == []
    assert retrieval.search(db, admin, "BadV2UniquePhrase", limit=5) == []


def test_withdraw_mandatory_disclosure_fails_closed_when_fallback_hash_absent(db, monkeypatch, tmp_path):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin", "knowledge_disclosure:review"],
    }

    # Publish v1 without importing disclosures onto v1
    doc = service.create_document(db, admin, library.id, title="售后红线", content=_doc_json("红线", "Old unverified wording before compliance update."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)

    # Publish v2 and import mandatory compliance disclosure onto v2
    v2_text = "Never promise refund without quality inspection report."
    r2 = service.save_document(db, admin, doc.id, title="售后红线", content=_doc_json("红线", v2_text))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id)
    profile_path = tmp_path / "withdraw_fallback.json"
    profile_path.write_text(
        json.dumps([{
            "document_id": doc.id,
            "revision_id": r2.id,
            "section_index": 0,
            "content_hash": content_hash(v2_text),
            "purpose": "constraint",
            "mandatory": True,
            "shareable_text": False,
        }]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(profile_path))
    disclosure_service.import_disclosures_from_profile(db, admin)
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    # Withdraw v2 -> falls back to r1; mandatory disclosure hash isn't on r1 -> inherited needs_review (fail closed)
    from app.knowledge import lifecycle_service

    wd = lifecycle_service.withdraw_document(db, admin, doc.id, reason="撤回 v2 合规条款")
    assert wd["published_revision_id"] == r1_id

    disc_r1 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == r1_id).one()
    assert disc_r1.is_mandatory is True
    assert disc_r1.status == "needs_review"

    bindings = reply_profile.source_profile(settings, db=db)
    assert any(b.mandatory and b.disclosure_status == "needs_review" for b in bindings)

    draft = "We can accept returns without inspection."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res.auto_action == "handoff"
    assert res.reply_segments == []
    assert "knowledge_unavailable" in res.risk_flags


def test_revert_creates_draft_from_clean_revision_and_rejects_tainted_with_flag_listing(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }
    client = _client(db, admin)

    doc = service.create_document(db, admin, library.id, title="RevertDoc", content=_doc_json("A", "CleanRev1Text."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)

    r2 = service.save_document(db, admin, doc.id, title="RevertDoc", content=_doc_json("A", "BadRev2Text."))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id)
    db.commit()

    # Taint r2
    assert client.post(f"/api/knowledge/revisions/{r2.id}/taint", json={"reason": "fabricated claim"}).status_code == 200
    assert retrieval.search(db, admin, "BadRev2Text", limit=5) == []

    # Reverting to tainted r2 returns 409
    bad_revert = client.post(f"/api/knowledge/documents/{doc.id}/revert", json={"revision_id": r2.id})
    assert bad_revert.status_code == 409

    # Flag list contains tainted entry
    flags_resp = client.get("/api/knowledge/revision-flags")
    assert flags_resp.status_code == 200
    flags_data = flags_resp.json()["data"]
    assert any(f["revision_id"] == r2.id and f["flag"] == "tainted" for f in flags_data)

    # Revert to clean r1 creates v3 draft while published_revision_id remains untouched
    good_revert = client.post(f"/api/knowledge/documents/{doc.id}/revert", json={"revision_id": r1_id})
    assert good_revert.status_code == 200
    rev_payload = good_revert.json()["data"]
    assert rev_payload["version_no"] == 3
    assert rev_payload["source_revision_id"] == r1_id

    db.expire_all()
    refreshed_doc = db.query(KnowledgeDocument).filter(KnowledgeDocument.id == doc.id).one()
    assert refreshed_doc.draft_revision_id == rev_payload["draft_revision_id"]
    assert refreshed_doc.published_revision_id == r2.id

    # Untaint r2 restores searchability
    untaint_resp = client.delete(f"/api/knowledge/revisions/{r2.id}/taint")
    assert untaint_resp.status_code == 200
    assert untaint_resp.json()["data"]["removed"] is True
    assert any(h["revision_id"] == r2.id for h in retrieval.search(db, admin, "BadRev2Text", limit=5))


def test_revision_impact_is_strictly_read_only_across_downstream_domains(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }
    client = _client(db, admin)

    doc = service.create_document(db, admin, library.id, title="ImpactDoc", content=_doc_json("Spec", "Real Silk Protein treatment spec."))
    rev_id = doc.draft_revision_id
    req = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req.id)
    db.commit()

    # Seed MailOutreach approved message referencing rev_id
    graph = seed_graph(db, username="impact-mail-owner")
    mail_msg, mail_rev = make_draft(db, graph)
    mail_msg.status = "approved"
    mail_rev.evidence_snapshot_json = {"knowledge_version_ids": [rev_id]}

    # Seed CustomerResearchTask referencing rev_id
    task = CustomerResearchTask(
        customer_id=graph.customer.id,
        task_type="public_pool",
        task_status="completed",
        gate_status="passed",
        result_review_status="accepted",
        selection_reason=[],
        research_policy_version="v1",
        task_fingerprint=f"{7777:064x}",
        input_snapshot={},
        result_json={"knowledge_references": [{"document_id": doc.id, "revision_id": rev_id, "version_no": 1}]},
        data_classification="internal_business",
        visibility_scope="customer_team",
        classification_reason="test",
        evidence_fact_ids=[],
        lease_generation=0,
        attempt_count=1,
        created_by=graph.user.id,
        reviewed_by=graph.user.id,
        created_at=NOW,
        updated_at=NOW,
    )
    db.add(task)

    # Seed WhatsAppAccount + WhatsAppAssistantRun referencing rev_id
    wa_user = ArkUser(username="impact-wa-owner", password_hash="x", real_name="助手负责人", is_active=True)
    db.add(wa_user)
    db.flush()
    wa_acc = WhatsAppAccount(
        account_uid="wa_impact_test",
        ark_user_id=wa_user.id,
        provider="baileys",
        status="active",
        consent_state="active",
        consent_version=1,
        session_generation=1,
        crm_shared=False,
    )
    db.add(wa_acc)
    db.flush()
    wa_run = WhatsAppAssistantRun(
        run_uid="wai_impact_test_1",
        account_uid=wa_acc.account_uid,
        requested_by=wa_user.id,
        client_request_uid="req_impact_1",
        start_at=datetime(2026, 12, 15, 0, 0),
        end_at=datetime(2026, 12, 15, 23, 59),
        status="succeeded",
        active_slot=None,
        session_generation=1,
        consent_version=1,
        input_manifest={"knowledge_sources": [{"document_id": doc.id, "revision_id": rev_id, "version_no": 1}]},
        task_state={},
        warnings_json=[],
    )
    db.add(wa_run)
    db.commit()

    resp = client.get(f"/api/knowledge/revisions/{rev_id}/impact")
    assert resp.status_code == 200, resp.text
    impact = resp.json()["data"]
    assert impact["read_only"] is True
    assert impact["mail_outreach"]["count"] == 1
    assert impact["sales_research"]["count"] == 1
    assert impact["whatsapp_assistant"]["count"] == 1
    assert impact["whatsapp_reply"]["count"] == 0
    assert impact["whatsapp_reply"]["persisted_drafts"] is False
    assert impact["total_references"] == 3
    owner_ids = {item["user_id"] for item in impact["owners_to_notify"]}
    assert owner_ids == {graph.user.id, wa_user.id}

    # Strictly read-only: zero status changes across downstream entities
    db.expire_all()
    assert mail_msg.status == "approved"
    assert task.task_status == "completed"
    assert task.result_review_status == "accepted"
    assert wa_run.status == "succeeded"


def test_lifecycle_and_impact_require_knowledge_admin_permission(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    editor = {
        "sub": str(identity.user_id),
        "roles": [],
        "permissions": ["knowledge:read", "knowledge:write"],
    }
    doc = service.create_document(db, {**editor, "permissions": ["knowledge:write", "knowledge:admin"]}, library.id, title="PermDoc", content=_doc_json("H", "B"))
    rev_id = doc.draft_revision_id
    db.commit()

    client = _client(db, editor)
    assert client.post(f"/api/knowledge/documents/{doc.id}/withdraw", json={"reason": "x"}).status_code == 403
    assert client.post(f"/api/knowledge/documents/{doc.id}/revert", json={"revision_id": rev_id}).status_code == 403
    assert client.post(f"/api/knowledge/revisions/{rev_id}/taint", json={"reason": "x"}).status_code == 403
    assert client.get("/api/knowledge/revision-flags").status_code == 403
    assert client.get(f"/api/knowledge/revisions/{rev_id}/impact").status_code == 403
