"""Synthetic endpoint coverage for approved WhatsApp knowledge cards."""

import hashlib
import json
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.auth.models import ArkPermission, ArkRolePermission, ArkUser
from app.core.database import get_db
from app.core.time import beijing_today
from app.knowledge import sections, service
from app.knowledge.models import (
    KnowledgeAuditLog,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeIndexState,
    KnowledgeLibrary,
    KnowledgeRevision,
    KnowledgeRevisionFlag,
    KnowledgeSection,
    KnowledgeSectionMeta,
    KnowledgeUpdateItem,
)
from app.whatsapp_translation import knowledge_cards
from app.whatsapp_translation.errors import register_whatsapp_translation_error_handler
from app.whatsapp_translation.router import router
from tests.test_whatsapp_translation_auth import make_device


ADMIN = {"sub": "999", "roles": ["super_admin"], "permissions": []}


def _heading(text: str) -> dict:
    return {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": text}]}


def _para(text: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _publish(db, library_id: int, title: str, sections: list[tuple[str, str]]) -> tuple:
    document = service.create_document(db, ADMIN, library_id, title=title, content={
        "type": "doc",
        "content": [node for section_title, text in sections for node in (_heading(section_title), _para(text))],
    })
    approval = service.submit_document(db, ADMIN, document.id)
    service.approve_request(db, ADMIN, approval.id)
    db.refresh(document)
    return document, int(document.published_revision_id)


def _section(db, revision_id: int, index: int) -> KnowledgeSection:
    return db.query(KnowledgeSection).filter_by(revision_id=revision_id, section_index=index, chunk_no=0).one()


def _disclose(
    db,
    document_id: int,
    revision_id: int,
    index: int,
    *,
    status: str = "active",
    purpose: str = "public_fact",
    audience: str = "customer_request",
    is_shareable: bool = False,
    applicability: str = "",
    valid_until: date | None = None,
    content_hash: str | None = None,
    en_text: str | None = None,
    verified: bool = False,
    meta_hash: str | None = None,
    create_meta: bool = True,
) -> KnowledgeDisclosure:
    section = _section(db, revision_id, index)
    if create_meta:
        db.add(KnowledgeSectionMeta(
            revision_id=revision_id,
            section_index=index,
            content_hash=meta_hash or section.content_hash,
            audience=audience,
            en_text=en_text,
            is_en_verified=verified,
        ))
    row = KnowledgeDisclosure(
        document_id=document_id,
        revision_id=revision_id,
        section_index=index,
        content_hash=content_hash or section.content_hash,
        purpose=purpose,
        status=status,
        is_shareable=is_shareable,
        applicability=applicability or None,
        valid_until=valid_until,
        approved_by=1 if status == "active" else None,
    )
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def paired_client(db):
    db.add(KnowledgeIndexState(id=1, generation=1))
    db.add(ArkUser(id=999, username="knowledge-admin", real_name="Knowledge Admin", password_hash="x", is_active=True))
    user, device, token = make_device(db, username="knowledge-worker", role_name="knowledge-worker-role")
    permission = ArkPermission(code="knowledge:read", module="knowledge", action="read", label="查看知识")
    db.add(permission)
    db.flush()
    db.add(ArkRolePermission(role_id=user.roles[0].id, permission_id=permission.id))
    db.commit()

    app = FastAPI()
    app.include_router(router, prefix="/api/whatsapp-translation")
    app.dependency_overrides[get_db] = lambda: db
    register_whatsapp_translation_error_handler(app)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}", "X-Ark-Extension-Version": "1.6.7"}
    yield client, headers, user, device, permission, db
    client.close()


def _get(client, headers, query: str):
    return client.post("/api/whatsapp-translation/knowledge/cards", json={"q": query}, headers=headers)


def test_unpaired_device_and_missing_knowledge_grant_are_rejected(paired_client):
    client, headers, _, _, permission, db = paired_client
    assert _get(client, {}, "sample").status_code == 401

    db.query(ArkRolePermission).filter_by(permission_id=permission.id).delete()
    db.commit()
    denied = _get(client, headers, "sample")
    assert denied.status_code == 403
    assert denied.json()["data"]["error_code"] == "knowledge_permission_denied"


def test_library_acl_hides_cards_and_redlines_for_non_members(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic members only", category="company", visibility="members")
    document, revision_id = _publish(db, library.id, "Synthetic private", [
        ("Private sample", "SyntheticPrivateNeedle sample terms"),
        ("Private redline", "SyntheticPrivateNeedle never promise refunds"),
    ])
    _disclose(db, document.id, revision_id, 0, is_shareable=True)
    _disclose(db, document.id, revision_id, 1, audience="redline", purpose="constraint")
    db.commit()

    response = _get(client, headers, "SyntheticPrivateNeedle")
    assert response.status_code == 200
    assert response.json()["data"] == {"cards": [], "redlines": []}


def test_only_active_public_facts_become_cards_and_redlines_are_attached(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic public", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic approved facts", [
        ("Approved sample", "SyntheticAuditNeedle approved sample fee text"),
        ("Unverified English", "SyntheticAuditNeedle unverified English text"),
        ("Needs review", "SyntheticAuditNeedle NEEDS_REVIEW_ONLY"),
        ("Retired", "SyntheticAuditNeedle RETIRED_ONLY"),
        ("Blocked", "SyntheticAuditNeedle BLOCKED_ONLY"),
        ("Constraint", "SyntheticAuditNeedle CONSTRAINT_ONLY"),
        ("Method", "SyntheticAuditNeedle METHOD_ONLY"),
        ("Internal", "SyntheticAuditNeedle INTERNAL_ONLY"),
        ("Redline", "SyntheticAuditNeedle REDLINE_ONLY never promise refunds"),
    ])
    _disclose(db, document.id, revision_id, 0, is_shareable=True, applicability="仅限已确认订单", en_text="Approved synthetic English.", verified=True)
    _disclose(db, document.id, revision_id, 1, is_shareable=True, en_text="Unverified synthetic English.", verified=False)
    _disclose(db, document.id, revision_id, 2, status="needs_review", is_shareable=True)
    _disclose(db, document.id, revision_id, 3, status="retired", is_shareable=True)
    _disclose(db, document.id, revision_id, 4, status="blocked", is_shareable=True)
    _disclose(db, document.id, revision_id, 5, purpose="constraint")
    _disclose(db, document.id, revision_id, 6, purpose="method")
    _disclose(db, document.id, revision_id, 8, audience="redline", purpose="constraint")
    db.commit()

    response = _get(client, headers, "SyntheticAuditNeedle")
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["code"] == 200
    data = response.json()["data"]
    cards = {card["title"]: card for card in data["cards"]}
    assert set(cards) == {"Approved sample", "Unverified English"}
    assert cards["Approved sample"]["en_text"] == "Approved synthetic English."
    assert cards["Approved sample"]["applicability"] == "仅限已确认订单"
    assert cards["Approved sample"]["text"] == "SyntheticAuditNeedle approved sample fee text"
    assert "Approved sample" not in cards["Approved sample"]["text"]
    assert "en_text" not in cards["Unverified English"]
    assert cards["Approved sample"]["evidence_ref"].startswith(f"knowledge:{document.id}:{revision_id}:")
    assert len(cards["Approved sample"]["content_hash"]) == 64
    assert [item["title"] for item in data["redlines"]] == ["Redline"]
    assert "REDLINE_ONLY" in data["redlines"][0]["text"]
    serialized = json.dumps(data, ensure_ascii=False)
    for forbidden in ("NEEDS_REVIEW_ONLY", "RETIRED_ONLY", "BLOCKED_ONLY", "CONSTRAINT_ONLY", "METHOD_ONLY", "INTERNAL_ONLY"):
        assert forbidden not in serialized

    audit = db.query(KnowledgeAuditLog).filter_by(action="whatsapp_knowledge_search").one()
    assert audit.library_id == 0
    assert set(audit.detail) == {"query_length", "query_hash"}
    assert audit.detail["query_length"] == len("SyntheticAuditNeedle")
    assert audit.detail["query_hash"] == hashlib.sha256(b"SyntheticAuditNeedle").hexdigest()
    assert "SyntheticAuditNeedle" not in json.dumps(audit.detail)


def test_active_public_fact_must_explicitly_allow_customer_copy(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic shareable", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic shareable facts", [
        ("Shareable", "SyntheticShareNeedle copyable"),
        ("Internal wording", "SyntheticShareNeedle internal only"),
    ])
    _disclose(db, document.id, revision_id, 0, is_shareable=True)
    _disclose(db, document.id, revision_id, 1, is_shareable=False)
    db.commit()

    data = _get(client, headers, "SyntheticShareNeedle").json()["data"]
    assert [card["title"] for card in data["cards"]] == ["Shareable"]


def test_duplicate_disclosures_block_the_whole_section(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic duplicate", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic duplicate", [("Duplicate", "SyntheticDuplicateNeedle fact")])
    _disclose(db, document.id, revision_id, 0, is_shareable=True, applicability="first")
    _disclose(db, document.id, revision_id, 0, is_shareable=True, applicability="second", create_meta=False)
    db.commit()

    assert _get(client, headers, "SyntheticDuplicateNeedle").json()["data"] == {"cards": [], "redlines": []}


def test_expired_public_fact_and_valid_method_never_become_cards(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic expiry", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic expiry", [
        ("Expired fact", "SyntheticExpiryNeedle expired"),
        ("Current method", "SyntheticExpiryNeedle method"),
    ])
    _disclose(db, document.id, revision_id, 0, is_shareable=True, valid_until=beijing_today() - timedelta(days=1))
    _disclose(db, document.id, revision_id, 1, purpose="method", is_shareable=True)
    db.commit()

    assert _get(client, headers, "SyntheticExpiryNeedle").json()["data"] == {"cards": [], "redlines": []}


def test_active_disclosure_with_stale_content_hash_never_becomes_a_card(paired_client, monkeypatch):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic stale hash", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic stale hash", [("Stale hash", "SyntheticStaleHashNeedle fact")])
    section = _section(db, revision_id, 0)
    _disclose(db, document.id, revision_id, 0, is_shareable=True, content_hash="0" * 64)
    db.commit()

    assert _get(client, headers, "SyntheticStaleHashNeedle").json()["data"] == {"cards": [], "redlines": []}
    # Card assembly must independently enforce the hash even if retrieval regresses.
    monkeypatch.setattr(knowledge_cards.retrieval, "search", lambda *args, **kwargs: [{
        "document_id": document.id,
        "revision_id": revision_id,
        "section_index": 0,
        "content_hash": section.content_hash,
        "audience": "customer_request",
        "customer_status": "approved",
        "section_title": "Stale hash",
    }])
    assert _get(client, headers, "SyntheticStaleHashNeedle").json()["data"] == {"cards": [], "redlines": []}


def test_invalid_env_bindings_fail_closed_for_cards(paired_client, monkeypatch, caplog, capsys):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic env fail closed", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic env fail closed", [("Blocked by config", "SyntheticEnvNeedle fact")])
    section = _section(db, revision_id, 0)
    _disclose(db, document.id, revision_id, 0, is_shareable=True)
    db.commit()
    settings = SimpleNamespace(WHATSAPP_REPLY_SOURCE_BINDINGS=[{
        "document_id": document.id,
        "revision_id": revision_id,
        "section_index": 0,
        "content_hash": section.content_hash,
        "policy_version": "synthetic",
        "purpose": "blocked",
    }, {}])
    monkeypatch.setattr("app.knowledge.retrieval.get_settings", lambda: settings)

    assert _get(client, headers, "SyntheticEnvNeedle").json()["data"] == {"cards": [], "redlines": []}
    assert "failing closed" in caplog.text
    assert "invalid WHATSAPP_REPLY_SOURCE_BINDINGS" in capsys.readouterr().out


def test_zero_hits_still_write_metadata_only_audit(paired_client):
    client, headers, _, _, _, db = paired_client
    query = "SyntheticNoHitNeedle"
    assert _get(client, headers, query).json()["data"] == {"cards": [], "redlines": []}
    audit = db.query(KnowledgeAuditLog).filter_by(action="whatsapp_knowledge_search").one()
    assert audit.library_id == 0
    assert audit.detail == {
        "query_length": len(query),
        "query_hash": hashlib.sha256(query.encode("utf-8")).hexdigest(),
    }


def test_verified_english_is_withheld_when_metadata_hash_is_stale(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic stale English", category="company", visibility="all_readers")
    document, revision_id = _publish(db, library.id, "Synthetic stale", [("Stale English", "SyntheticStaleNeedle approved text")])
    _disclose(db, document.id, revision_id, 0, is_shareable=True, en_text="Stale English must not leak.", verified=True, meta_hash="0" * 64)
    db.commit()

    data = _get(client, headers, "SyntheticStaleNeedle").json()["data"]
    assert len(data["cards"]) == 1
    assert "en_text" not in data["cards"][0]


def test_managed_withdrawn_and_tainted_sources_never_appear(paired_client):
    client, headers, _, _, _, db = paired_client
    managed = KnowledgeLibrary(
        name="Synthetic managed", category="company", visibility="all_readers",
        managed_by="announcement", created_by=1,
    )
    db.add(managed)
    db.flush()
    managed_doc = KnowledgeDocument(
        library_id=managed.id, title="Synthetic managed doc", status="published", created_by=1,
    )
    db.add(managed_doc)
    db.flush()
    managed_revision = KnowledgeRevision(
        document_id=managed_doc.id, version_no=1, title=managed_doc.title,
        content_json={"type": "doc", "content": [_heading("Managed"), _para("SyntheticHiddenNeedle managed")]},
        content_text="SyntheticHiddenNeedle managed", created_by=1,
    )
    db.add(managed_revision)
    db.flush()
    managed_doc.published_revision_id = managed_revision.id
    sections.rebuild_revision_sections(db, managed_doc, managed_revision)
    _disclose(db, managed_doc.id, managed_revision.id, 0, is_shareable=True)

    library = service.create_library(db, ADMIN, name="Synthetic lifecycle", category="company", visibility="all_readers")
    withdrawn_doc, withdrawn_rev = _publish(db, library.id, "Synthetic withdrawn", [("Withdrawn", "SyntheticHiddenNeedle withdrawn")])
    _disclose(db, withdrawn_doc.id, withdrawn_rev, 0, is_shareable=True)
    db.add(KnowledgeRevisionFlag(revision_id=withdrawn_rev, flag="withdrawn", reason="synthetic", created_by=1))
    tainted_doc, tainted_rev = _publish(db, library.id, "Synthetic tainted", [("Tainted", "SyntheticHiddenNeedle tainted")])
    _disclose(db, tainted_doc.id, tainted_rev, 0, is_shareable=True)
    db.add(KnowledgeRevisionFlag(revision_id=tainted_rev, flag="tainted", reason="synthetic", created_by=1))
    db.commit()

    data = _get(client, headers, "SyntheticHiddenNeedle").json()["data"]
    assert data == {"cards": [], "redlines": []}


def test_empty_and_oversized_queries_are_bounded(paired_client):
    client, headers, _, _, _, _ = paired_client
    assert _get(client, headers, "   ").json()["data"] == {"cards": [], "redlines": []}
    rejected = _get(client, headers, "x" * 201)
    assert rejected.status_code == 422
    assert rejected.json()["data"]["error_code"] == "knowledge_query_too_long"


def test_cards_and_redlines_have_fixed_result_caps(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic caps", category="company", visibility="all_readers")
    sections = [(f"Fact {index}", f"SyntheticCapNeedle fact {index}") for index in range(12)]
    sections += [(f"Redline {index}", f"SyntheticCapNeedle redline {index}") for index in range(4)]
    document, revision_id = _publish(db, library.id, "Synthetic caps", sections)
    for index in range(12):
        _disclose(db, document.id, revision_id, index, is_shareable=True)
    for index in range(12, 16):
        _disclose(db, document.id, revision_id, index, audience="redline", purpose="constraint")
    db.commit()

    data = _get(client, headers, "SyntheticCapNeedle").json()["data"]
    assert len(data["cards"]) == 10
    assert len(data["redlines"]) == 3


def test_paired_extension_can_submit_manual_knowledge_update(paired_client):
    client, headers, user, _, _, db = paired_client
    response = client.post(
        "/api/whatsapp-translation/knowledge/update-items",
        json={"title": "Synthetic manual title", "content": "Synthetic manual content"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    item = db.query(KnowledgeUpdateItem).one()
    assert item.source_type == "staff"
    assert item.created_by == user.id
    assert item.title == "Synthetic manual title"
    assert item.content == "Synthetic manual content"


def test_paired_extension_update_requires_live_knowledge_grant(paired_client):
    client, headers, _, _, permission, db = paired_client
    db.query(ArkRolePermission).filter_by(permission_id=permission.id).delete()
    db.commit()
    response = client.post(
        "/api/whatsapp-translation/knowledge/update-items",
        json={"title": "Synthetic manual title", "content": "Synthetic manual content"},
        headers=headers,
    )
    assert response.status_code == 403
    assert response.json()["data"]["error_code"] == "knowledge_permission_denied"
    assert db.query(KnowledgeUpdateItem).count() == 0


def test_paired_extension_cannot_reference_an_unreadable_document(paired_client):
    client, headers, _, _, _, db = paired_client
    library = service.create_library(db, ADMIN, name="Synthetic update private", category="company", visibility="members")
    document, _ = _publish(db, library.id, "Synthetic update private", [("Private", "Synthetic private update")])
    db.commit()
    response = client.post(
        "/api/whatsapp-translation/knowledge/update-items",
        json={"title": "Synthetic manual title", "content": "Synthetic manual content", "document_id": document.id},
        headers=headers,
    )
    assert response.status_code == 404
    assert response.json()["data"]["error_code"] == "knowledge_document_not_found"
    assert db.query(KnowledgeUpdateItem).count() == 0
