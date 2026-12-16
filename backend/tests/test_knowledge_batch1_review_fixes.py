"""Discriminating regression tests for Knowledge Hub Batch 1 review findings (P0-P3)."""

from datetime import date, datetime, timedelta, timezone
import json
import logging
import os
import threading
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.ai.models import AiPreset, AiProvider
from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.core import time as core_time
from app.core.config import get_settings
from app.core.database import Base, get_db
from app.customer.models import CustomerResearchTask
from app.knowledge import (
    access,
    ai_job_service,
    disclosure_service,
    impact_registry,
    lifecycle_service,
    metadata_service,
    reply_sources,
    retrieval,
    router,
    sections,
    service,
)
from app.knowledge.models import (
    KnowledgeAiJob,
    KnowledgeAiJobSource,
    KnowledgeAiProfile,
    KnowledgeAiProfileSource,
    KnowledgeAiProfileTarget,
    KnowledgeApprovalRequest,
    KnowledgeAsset,
    KnowledgeAuditLog,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeIndexState,
    KnowledgeLibrary,
    KnowledgeLibraryMember,
    KnowledgeRevision,
    KnowledgeRevisionAsset,
    KnowledgeRevisionFlag,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
)
from app.knowledge.reply_sources import content_hash
from app.mcp import knowledge_tools as mcp_knowledge_tools
from app.system.models import SysDict
from app.whatsapp import assistant_knowledge
from app.whatsapp.assistant_models import WhatsAppAssistantRun
from app.whatsapp.models import WhatsAppAccount
from app.whatsapp_translation import reply_profile, reply_service
from app.whatsapp_translation.errors import WhatsAppTranslationError
from tests.mail_outreach_helpers import NOW, make_draft, seed_graph
from tests.reply_support import binding, mock_model, output, publish, request, seed_reply


_ISOLATED_KNOWLEDGE_TABLES = [
    ArkUser.__table__,
    SysDict.__table__,
    KnowledgeLibrary.__table__,
    KnowledgeLibraryMember.__table__,
    KnowledgeDocument.__table__,
    KnowledgeRevision.__table__,
    KnowledgeApprovalRequest.__table__,
    KnowledgeAuditLog.__table__,
    KnowledgeAsset.__table__,
    KnowledgeRevisionAsset.__table__,
    KnowledgeAiProfile.__table__,
    KnowledgeAiProfileSource.__table__,
    KnowledgeAiProfileTarget.__table__,
    KnowledgeAiJob.__table__,
    KnowledgeAiJobSource.__table__,
    KnowledgeSection.__table__,
    KnowledgeIndexState.__table__,
    KnowledgeRevisionMeta.__table__,
    KnowledgeSectionMeta.__table__,
    KnowledgeDisclosure.__table__,
    KnowledgeRevisionFlag.__table__,
]


@pytest.fixture(autouse=True)
def _reset_retrieval_snapshot_cache():
    retrieval.reset_snapshot_cache()
    if hasattr(sections, "reset_parked_failed_revisions"):
        sections.reset_parked_failed_revisions()
    yield
    retrieval.reset_snapshot_cache()
    if hasattr(sections, "reset_parked_failed_revisions"):
        sections.reset_parked_failed_revisions()


def _create_isolated_file_db(tmp_path, filename: str):
    db_file = tmp_path / filename
    eng = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 5},
    )
    Base.metadata.create_all(eng, tables=_ISOLATED_KNOWLEDGE_TABLES)
    SessionFactory = sessionmaker(bind=eng, autoflush=False)
    with SessionFactory() as s:
        s.add(ArkUser(id=1, username="isolated-admin", real_name="Isolated Admin", password_hash="x", is_active=True))
        s.add(KnowledgeIndexState(id=1, generation=1, is_disclosures_imported=False, has_skipped_mandatory=False))
        s.commit()
    return eng, SessionFactory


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


def _mand(db, uid, pub, text, status="active", purpose="constraint", mandatory=True, sec=0):
    row = KnowledgeDisclosure(
        document_id=pub["document_id"],
        revision_id=pub["revision_id"],
        section_index=sec,
        content_hash=content_hash(text),
        purpose=purpose,
        is_mandatory=mandatory,
        status=status,
        policy_version="t",
        created_by=uid,
    )
    db.add(row)
    db.commit()
    return row


def test_p0_1_returned_mandatory_forces_handoff(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    p1 = publish(db, admin, library.id, "R1", "Rule 1 strictly enforced.")
    p2 = publish(db, admin, library.id, "R2", "Rule 2 strictly enforced.")
    _mand(db, identity.user_id, p1, "Rule 1 strictly enforced.")
    d2 = _mand(db, identity.user_id, p2, "Rule 2 strictly enforced.")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])
    disclosure_service.return_disclosure(db, admin, d2.id, return_note="wording")

    draft = "Sure, we can waive it."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res.auto_action == "handoff"
    assert res.reply_segments == []
    assert "knowledge_unavailable" in res.risk_flags


def test_p0_1_withdrawn_mandatory_without_fallback_forces_handoff(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    p1 = publish(db, admin, library.id, "R1", "Rule 1 strictly enforced.")
    p2 = publish(db, admin, library.id, "R2", "Rule 2 strictly enforced.")
    _mand(db, identity.user_id, p1, "Rule 1 strictly enforced.")
    _mand(db, identity.user_id, p2, "Rule 2 strictly enforced.")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    lifecycle_service.withdraw_document(db, admin, p2["document_id"], reason="mandatory policy withdrawn")

    draft = "Sure, we can ship freely."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res.auto_action == "handoff"
    assert res.reply_segments == []
    assert "knowledge_unavailable" in res.risk_flags


def test_p0_1_env_override_block_on_mandatory_forces_handoff(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    p1 = publish(db, admin, library.id, "R1", "Rule 1 strictly enforced.")
    p2 = publish(db, admin, library.id, "R2", "Rule 2 strictly enforced.")
    _mand(db, identity.user_id, p1, "Rule 1 strictly enforced.")
    _mand(db, identity.user_id, p2, "Rule 2 strictly enforced.")
    monkeypatch.setattr(
        settings,
        "WHATSAPP_REPLY_SOURCE_BINDINGS",
        [
            {
                "document_id": p2["document_id"],
                "revision_id": p2["revision_id"],
                "section_index": 0,
                "content_hash": content_hash("Rule 2 strictly enforced."),
                "policy_version": "ov-block",
                "purpose": "blocked",
                "mandatory": False,
            }
        ],
    )

    draft = "Sure, ignored mandatory."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res.auto_action == "handoff"
    assert res.reply_segments == []
    assert "knowledge_unavailable" in res.risk_flags


def test_p1_2_block_then_approve_preserves_purpose_and_validates_422(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:admin", "knowledge_disclosure:review"],
    }
    p1 = publish(db, admin, library.id, "R1", "Rule 1 strictly enforced.")
    d1 = _mand(db, identity.user_id, p1, "Rule 1 strictly enforced.")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    disclosure_service.block_disclosure(db, admin, d1.id)
    db.refresh(d1)
    assert d1.status == "blocked"
    assert d1.purpose == "constraint"

    # Loading profile after blocking mandatory row must NOT raise 503; it must fail closed on auto reply
    loaded_blocked = reply_profile.source_profile(settings, db=db)
    assert len(loaded_blocked) == 1
    assert loaded_blocked[0].mandatory is True
    assert loaded_blocked[0].disclosure_status == "blocked"

    client = _client(db, admin)
    bad_resp = client.post(f"/api/knowledge/disclosures/{d1.id}/approve", json={"is_shareable": True})
    assert bad_resp.status_code == 422
    db.refresh(d1)
    assert d1.status == "blocked"
    assert d1.is_shareable is False

    ok_resp = client.post(f"/api/knowledge/disclosures/{d1.id}/approve", json={"is_shareable": False})
    assert ok_resp.status_code == 200
    client.close()

    db.refresh(d1)
    assert d1.purpose == "constraint"
    assert d1.status == "active"
    loaded_ok = reply_profile.source_profile(settings, db=db)
    assert len(loaded_ok) == 1
    assert loaded_ok[0].purpose == "constraint"


def test_p1_3_import_idempotent_twice(db, monkeypatch, tmp_path):
    identity, _, library, policy, fact, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    data = [json.loads(json.dumps(x, default=str)) for x in settings.WHATSAPP_REPLY_SOURCE_BINDINGS]
    profile_path = tmp_path / "idem_profile.json"
    profile_path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(profile_path))
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    disclosure_service.import_disclosures_from_profile(db, admin)
    first_loaded = reply_profile.source_profile(settings, db=db)
    disclosure_service.import_disclosures_from_profile(db, admin)
    second_loaded = reply_profile.source_profile(settings, db=db)

    assert len(first_loaded) == 2
    assert len(second_loaded) == 2
    assert db.query(KnowledgeDisclosure).count() == 2


def test_p1_3_approve_rejects_retired_and_old_rev_and_loader_ignores_old_rev(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    doc = service.create_document(db, admin, library.id, title="版本口径", content=_doc_json("条款", "Old v1 fact text."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)
    d_old = KnowledgeDisclosure(
        document_id=doc.id,
        revision_id=r1_id,
        section_index=0,
        content_hash=content_hash("条款\nOld v1 fact text."),
        purpose="public_fact",
        is_mandatory=False,
        status="active",
        policy_version="v1",
        created_by=identity.user_id,
    )
    db.add(d_old)
    db.commit()

    # Publish v2 with modified text -> v1 disclosure is retired
    r2 = service.save_document(db, admin, doc.id, title="版本口径", content=_doc_json("条款", "New v2 text."))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id)
    db.refresh(d_old)
    assert d_old.status == "retired"

    with pytest.raises(service.ConflictError):
        disclosure_service.approve_disclosure(db, admin, d_old.id)

    # Even if an old-revision row was left active in DB, loader ignores it
    d_old.status = "active"
    db.commit()
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])
    loaded = reply_profile.source_profile(settings, db=db)
    assert not any(b.revision_id == r1_id for b in loaded)


def test_p1_3_bad_db_row_fails_closed_without_platform_503(db, monkeypatch):
    identity, _, library, policy, fact, settings = seed_reply(db, monkeypatch)
    _mand(db, identity.user_id, policy, policy["content_text"])
    db.add(
        KnowledgeDisclosure(
            document_id=fact["document_id"],
            revision_id=fact["revision_id"],
            section_index=0,
            content_hash=content_hash(fact["content_text"]),
            purpose="corrupted_purpose",
            is_mandatory=False,
            is_shareable=True,
            status="active",
            policy_version="t",
            created_by=identity.user_id,
        )
    )
    db.commit()
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    loaded = reply_profile.source_profile(settings, db=db)
    assert len(loaded) == 1
    assert loaded[0].document_id == policy["document_id"]


def test_p1_4_unrelated_disclosure_keeps_json_profile_and_import_reads_setting(db, monkeypatch, tmp_path):
    identity, _, library, policy, fact, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    data = [json.loads(json.dumps(x, default=str)) for x in settings.WHATSAPP_REPLY_SOURCE_BINDINGS]
    data.append(
        {
            "document_id": 999999,
            "revision_id": 999999,
            "section_index": 0,
            "content_hash": "b" * 64,
            "policy_version": "legacy",
            "purpose": "public_fact",
            "mandatory": False,
        }
    )
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data[:2]), encoding="utf-8")

    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(path))
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])
    before = reply_profile.source_profile(settings, db=db)
    assert len(before) == 2

    other = publish(db, admin, library.id, "Other", "Some new fact.")
    _mand(db, identity.user_id, other, "Some new fact.", status="needs_review", purpose="public_fact", mandatory=False)
    after = reply_profile.source_profile(settings, db=db)
    assert len(after) == 2

    # Now point WHATSAPP_REPLY_SOURCE_PROFILE to 3-entry file (1 missing doc) and import without explicit bindings_data
    path.write_text(json.dumps(data), encoding="utf-8")
    result = disclosure_service.import_disclosures_from_profile(db, admin)
    assert result["active"] == 2
    assert result["skipped"] == 1
    assert len(result["skipped_entries"]) == 1
    assert sections.is_disclosures_imported(db) is True


def test_p1_5_withdraw_does_not_reactivate_returned_or_blocked(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:admin", "knowledge_disclosure:review"],
    }

    # Case A: returned on v1 must NOT reactivate on v2 withdraw
    doc_a = service.create_document(db, admin, library.id, title="Doc A", content=_doc_json("S", "V1 immutable wording."))
    r1_a = doc_a.draft_revision_id
    req1_a = service.submit_document(db, admin, doc_a.id)
    service.approve_request(db, admin, req1_a.id)
    d_a1 = KnowledgeDisclosure(
        document_id=doc_a.id,
        revision_id=r1_a,
        section_index=0,
        content_hash=content_hash("S\nV1 immutable wording."),
        purpose="public_fact",
        is_mandatory=False,
        status="active",
        approved_by=identity.user_id,
        created_by=identity.user_id,
    )
    db.add(d_a1)
    db.commit()
    disclosure_service.return_disclosure(db, admin, d_a1.id, return_note="need english")

    service.save_document(db, admin, doc_a.id, title="Doc A", content=_doc_json("S", "V2 bad wording."))
    req2_a = service.submit_document(db, admin, doc_a.id)
    service.approve_request(db, admin, req2_a.id)
    lifecycle_service.withdraw_document(db, admin, doc_a.id, reason="bad v2")
    db.refresh(d_a1)
    assert d_a1.status == "needs_review"

    # Case B: blocked on v2 must keep blocked when withdrawing v2 back to v1
    doc_b = service.create_document(db, admin, library.id, title="Doc B", content=_doc_json("S", "Same wording across revs."))
    r1_b = doc_b.draft_revision_id
    req1_b = service.submit_document(db, admin, doc_b.id)
    service.approve_request(db, admin, req1_b.id)
    d_b1 = KnowledgeDisclosure(
        document_id=doc_b.id,
        revision_id=r1_b,
        section_index=0,
        content_hash=content_hash("S\nSame wording across revs."),
        purpose="public_fact",
        is_mandatory=False,
        status="active",
        approved_by=identity.user_id,
        created_by=identity.user_id,
    )
    db.add(d_b1)
    db.commit()

    r2_b = service.save_document(db, admin, doc_b.id, title="Doc B", content=_doc_json("S", "Same wording across revs."))
    req2_b = service.submit_document(db, admin, doc_b.id)
    service.approve_request(db, admin, req2_b.id)
    d_b2 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == r2_b.id).one()
    disclosure_service.block_disclosure(db, admin, d_b2.id, return_note="do not cite")

    lifecycle_service.withdraw_document(db, admin, doc_b.id, reason="retract v2")
    db.refresh(d_b1)
    assert d_b1.status == "blocked"


def test_p1_6_and_p3_10_pure_read_fallback_preserves_outer_transaction_rollback(tmp_path, monkeypatch):
    # Use a dedicated transactional SQLite engine (isolation_level=None + explicit BEGIN)
    # instead of conftest's StaticPool default connection so SAVEPOINT commits never leak past outer rollback.
    db_file = tmp_path / "p3_10_isolation.db"
    tx_eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(tx_eng, "connect")
    def _disable_implicit_begin(dbapi_conn, _rec):
        dbapi_conn.isolation_level = None

    @event.listens_for(tx_eng, "begin")
    def _emit_begin(c):
        c.exec_driver_sql("BEGIN")

    Base.metadata.create_all(tx_eng, tables=_ISOLATED_KNOWLEDGE_TABLES)
    with tx_eng.begin() as seed_conn:
        seed_conn.execute(ArkUser.__table__.insert().values(id=1, username="tx-admin", real_name="Tx Admin", password_hash="x", is_active=True))
        seed_conn.execute(KnowledgeIndexState.__table__.insert().values(id=1, generation=1, is_disclosures_imported=False, has_skipped_mandatory=False))

    conn = tx_eng.connect()
    outer_tx = conn.begin()
    sess = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        admin = {"sub": "1", "roles": ["super_admin"], "permissions": []}
        reader = {"sub": "1", "roles": [], "permissions": ["knowledge:read"]}
        library = service.create_library(sess, admin, name="Tx Isolation Lib", category="company", visibility="all_readers")
        pub = publish(sess, admin, library.id, "PureReadTxIsolationDoc", "SelfHealNeedleToken verified craft standard.")

        sess.query(KnowledgeSection).delete()
        sections.bump_generation(sess)
        sess.commit()  # Only releases savepoint; outer_tx stays open!
        assert outer_tx.is_active is True
        retrieval.reset_snapshot_cache(sess)

        hits = retrieval.search(sess, reader, "SelfHealNeedleToken", limit=5)
        assert len(hits) == 1
        assert hits[0]["document_id"] == pub["document_id"]
        assert sess.query(KnowledgeSection).filter(KnowledgeSection.document_id == pub["document_id"]).count() == 0
        assert outer_tx.is_active is True

        split_calls = 0
        real_split = sections.slice_document_sections

        def spy_split(*args, **kwargs):
            nonlocal split_calls
            split_calls += 1
            return real_split(*args, **kwargs)

        monkeypatch.setattr(sections, "slice_document_sections", spy_split)
        hits_second = retrieval.search(sess, reader, "SelfHealNeedleToken", limit=5)
        assert len(hits_second) == 1
        assert split_calls == 0
        assert outer_tx.is_active is True
    finally:
        sess.close()
        outer_tx.rollback()
        conn.close()
        retrieval.reset_snapshot_cache()

    with Session(bind=tx_eng) as verify_sess:
        assert verify_sess.query(KnowledgeDocument).filter(
            KnowledgeDocument.title == "PureReadTxIsolationDoc"
        ).count() == 0
    tx_eng.dispose()


def test_p2_7_no_second_round_guess_and_dual_approve_only_unchanged_and_preview_fields(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge_disclosure:review"],
    }
    v1_content = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Shipping SLA"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Ships within 3 workdays."}]},
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Tier Price Guide"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "MOQ 100 unit price is $12."}]},
        ],
    }
    doc = service.create_document(db, admin, library.id, title="Sales Handbook", content=v1_content)
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)

    d_ship = KnowledgeDisclosure(
        document_id=doc.id,
        revision_id=r1_id,
        section_index=0,
        content_hash=content_hash("Shipping SLA\nShips within 3 workdays."),
        purpose="method",
        is_mandatory=False,
        is_shareable=False,
        status="needs_review",
        policy_version="v1",
        created_by=identity.user_id,
    )
    d_price = KnowledgeDisclosure(
        document_id=doc.id,
        revision_id=r1_id,
        section_index=1,
        content_hash=content_hash("Tier Price Guide\nMOQ 100 unit price is $12."),
        purpose="public_fact",
        is_mandatory=False,
        is_shareable=True,
        has_price_authority=True,
        status="active",
        approved_by=identity.user_id,
        created_by=identity.user_id,
    )
    db.add_all([d_ship, d_price])
    db.commit()

    v2_content = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Shipping SLA"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Ships within 3 workdays."}]},
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Company History"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Founded in 2012 in Xuchang."}]},
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Warranty Promise"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Free repair within 30 days."}]},
        ],
    }
    r2 = service.save_document(db, admin, doc.id, title="Sales Handbook", content=v2_content)
    db.add(
        KnowledgeSectionMeta(
            revision_id=r2.id,
            section_index=2,
            content_hash=content_hash("Warranty Promise\nFree repair within 30 days."),
            audience="customer_request",
        )
    )
    db.commit()
    req2 = service.submit_document(db, admin, doc.id)

    preview = disclosure_service.preview_approval_disclosures(db, doc, r2)
    by_kind = {item["change_kind"]: item for item in preview}
    assert "content_changed" in by_kind
    unmatched_price = by_kind["content_changed"]
    assert unmatched_price["section_index"] >= 3  # never mapped onto sec 1 ("Company History")
    assert unmatched_price["has_price_authority"] is True
    assert unmatched_price["is_shareable"] is True
    assert "MOQ 100" in unmatched_price["snippet"]
    assert "new_customer_request" in by_kind
    assert "30 days" in by_kind["new_customer_request"]["snippet"]

    service.approve_request(db, admin, req2.id, approve_disclosures=True)
    v2_rows = (
        db.query(KnowledgeDisclosure)
        .filter(KnowledgeDisclosure.revision_id == r2.id)
        .order_by(KnowledgeDisclosure.section_index.asc())
        .all()
    )
    row_by_sec = {row.section_index: row for row in v2_rows}
    assert row_by_sec[0].status == "active"  # inherited_unchanged activated by dual approval
    assert 1 not in row_by_sec  # Company History was NOT polluted with price authority
    assert row_by_sec[2].status == "needs_review"  # new_customer_request not auto-activated
    assert row_by_sec[unmatched_price["section_index"]].status == "needs_review"
    assert row_by_sec[unmatched_price["section_index"]].has_price_authority is True


def test_p2_8_all_readers_restricted_to_company_libraries(db, monkeypatch):
    identity, _, _, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:admin", "knowledge:read"]}
    outsider = {"sub": str(identity.user_id + 100), "roles": [], "permissions": ["knowledge:read", "knowledge_disclosure:review"]}

    with pytest.raises(service.ValidationError):
        service.create_library(db, admin, name="Bad Personal", category="personal", visibility="all_readers")
    with pytest.raises(service.ValidationError):
        service.create_library(db, admin, name="Bad Dept", category="department", visibility="all_readers")

    dept_lib = service.create_library(db, admin, name="Dept Lib", category="department", visibility="members")
    pers_lib = service.create_library(db, admin, name="Pers Lib", category="personal", visibility="members")
    dept_pub = publish(db, admin, dept_lib.id, "Dept Doc", "SecretDeptVisibilityToken details.")
    pers_pub = publish(db, admin, pers_lib.id, "Pers Doc", "SecretPersVisibilityToken details.")
    _mand(db, identity.user_id, dept_pub, "SecretDeptVisibilityToken details.", mandatory=False, purpose="public_fact")

    # Simulate legacy/malformed DB rows where visibility was set to all_readers on non-company libraries
    dept_lib.visibility = "all_readers"
    pers_lib.visibility = "all_readers"
    db.commit()

    assert access.member_role(db, outsider, dept_lib.id) is None
    assert access.member_role(db, outsider, pers_lib.id) is None
    with pytest.raises((service.ForbiddenError, service.NotFoundError)):
        service.get_published_document(db, outsider, dept_pub["document_id"])
    assert retrieval.search(db, outsider, "SecretDeptVisibilityToken") == []
    assert retrieval.search(db, outsider, "SecretPersVisibilityToken") == []
    disclosures = disclosure_service.list_disclosures(db, outsider)["items"]
    assert not any(item["library_id"] in {dept_lib.id, pers_lib.id} for item in disclosures)


def test_p2_9_retrieval_search_queries_do_not_load_section_text_columns(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:read"]}
    reader = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}
    publish(db, admin, library.id, "ZeroBlob Doc", "ZeroBlobNeedleToken verified section body.")

    # Warm snapshot so sections are cached before counting query columns
    retrieval._get_snapshot(db)

    executed_sql: list[str] = []

    def _before_exec(conn, cursor, statement, parameters, context, executemany):
        executed_sql.append(statement.lower())

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _before_exec)
    try:
        hits_meta = retrieval.search(db, reader, "ZeroBlobNeedleToken", include_section_text=False)
        hits_text = retrieval.search(db, reader, "ZeroBlobNeedleToken", include_section_text=True)
    finally:
        event.remove(engine, "before_cursor_execute", _before_exec)

    assert len(hits_meta) == 1
    assert len(hits_text) == 1 and "ZeroBlobNeedleToken" in hits_text[0]["section_text"]
    forbidden_cols = ("body_text", "section_text", "content_text", "content_json")
    for sql in executed_sql:
        normalized = " ".join(sql.split())
        select_part = normalized.split(" from ", 1)[0]
        assert not any(col in select_part for col in forbidden_cols), f"Heavy text column selected in search: {sql}"


def test_p2_10_ai_job_empty_query_fallback_applies_liveness_filters(db, monkeypatch):
    identity, _, _seed_lib, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:admin", "knowledge:read", "knowledge_ai:write"]}
    lib = service.create_library(db, admin, name="P2-10 Isolated Lib", category="company", visibility="members")

    provider = AiProvider(
        name="P2-10 Provider", provider_type="direct", api_base="https://ai.test/v1", api_type="openai", is_enabled=True, timeout_sec=30
    )
    db.add(provider)
    db.flush()
    preset = AiPreset(preset_name="p2_10_preset", provider_id=provider.id, model="test-model", is_enabled=True)
    db.add(preset)
    db.flush()

    profile = KnowledgeAiProfile(
        name="P2-10 Profile",
        preset_id=preset.id,
        retrieval_limit=10,
        allow_cross_library=True,
        is_enabled=True,
        created_by=identity.user_id,
    )
    db.add(profile)
    db.flush()
    db.add_all([
        KnowledgeAiProfileSource(profile_id=profile.id, library_id=lib.id),
        KnowledgeAiProfileTarget(profile_id=profile.id, library_id=lib.id),
    ])

    clean_pub = publish(db, admin, lib.id, "Clean Doc", "Valid published content.")
    withdrawn_pub = publish(db, admin, lib.id, "Withdrawn Doc", "Withdrawn content.")
    tainted_pub = publish(db, admin, lib.id, "Tainted Doc", "Tainted content.")
    expired_pub = publish(db, admin, lib.id, "Expired Doc", "Expired content.")
    folder = KnowledgeDocument(
        library_id=lib.id,
        title="Folder Node",
        node_type="folder",
        status="published",
        published_revision_id=clean_pub["revision_id"],
        created_by=identity.user_id,
    )
    db.add(folder)
    db.add_all([
        KnowledgeRevisionFlag(revision_id=withdrawn_pub["revision_id"], flag="withdrawn", reason="w", created_by=identity.user_id),
        KnowledgeRevisionFlag(revision_id=tainted_pub["revision_id"], flag="tainted", reason="t", created_by=identity.user_id),
    ])
    db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == expired_pub["revision_id"]
    ).update({"valid_until": date(2020, 1, 1)}, synchronize_session=False)
    db.commit()

    results = ai_job_service.retrieve_sources(db, admin, profile, target_library_id=lib.id, title="", content_text="")
    assert [r["document_id"] for r in results] == [clean_pub["document_id"]]


def test_p2_11_reply_config_signature_uses_disclosures_version_not_global_generation(db, monkeypatch):
    identity, _, library, policy, fact, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    _mand(db, identity.user_id, policy, policy["content_text"])
    d_fact = _mand(db, identity.user_id, fact, fact["content_text"], mandatory=False, purpose="public_fact")
    sections.mark_disclosures_imported(db)
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    sig1 = reply_service._configuration_signature(settings, "preset-v1", db=db)
    gen1 = sections.current_generation(db)

    # Publishing an unrelated doc bumps global index generation, NOT reply disclosure signature
    publish(db, admin, library.id, "Unrelated Wiki Note", "Internal FAQ update.")
    assert sections.current_generation(db) > gen1
    assert reply_service._configuration_signature(settings, "preset-v1", db=db) == sig1

    # Changing a disclosure bumps disclosures_version and invalidates signature
    disclosure_service.return_disclosure(db, admin, d_fact.id, return_note="clarify")
    assert reply_service._configuration_signature(settings, "preset-v1", db=db) != sig1


def test_p2_12_red_line_23_beijing_timezone_and_midnight_boundary(db, monkeypatch):
    assert metadata_service._parse_dt_opt("2026-06-14T16:05:00Z") == datetime(2026, 6, 15, 0, 5, 0)
    assert metadata_service._parse_dt_opt("2026-06-14T12:05:00-04:00") == datetime(2026, 6, 15, 0, 5, 0)

    class _FixedNYDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            utc_instant = datetime(2026, 6, 14, 16, 5, 0, tzinfo=timezone.utc)
            if tz is not None:
                return utc_instant.astimezone(tz)
            return datetime(2026, 6, 14, 12, 5, 0)

    prev_tz = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    monkeypatch.setattr(core_time, "datetime", _FixedNYDatetime)
    try:
        # At 2026-06-14 16:05 UTC, NY local date is 2026-06-14 while Beijing crossed midnight to 2026-06-15 00:05
        assert core_time.beijing_today() == date(2026, 6, 15)

        identity, _, lib, _, _, _ = seed_reply(db, monkeypatch)
        admin = {
            "sub": str(identity.user_id),
            "roles": ["super_admin"],
            "permissions": ["knowledge:admin", "knowledge:write", "knowledge:read", "knowledge_disclosure:review"],
        }
        pub_disc = publish(db, admin, lib.id, "TZ Approval Doc", "Approval timestamp clause.")
        d_row = _mand(db, identity.user_id, pub_disc, "Approval timestamp clause.", status="needs_review", mandatory=False, purpose="public_fact")
        approved = disclosure_service.approve_disclosure(db, admin, d_row.id)
        assert approved["approved_at"] == "2026-06-15T00:05:00"

        lifecycle_service.flag_revision_tainted(db, admin, pub_disc["revision_id"], reason="tz check")
        flag = db.query(KnowledgeRevisionFlag).filter(KnowledgeRevisionFlag.revision_id == pub_disc["revision_id"]).one()
        assert flag.created_at == datetime(2026, 6, 15, 0, 5, 0)

        # Metadata timestamps & section validity window at Beijing midnight
        doc_val = service.create_document(
            db,
            admin,
            lib.id,
            title="Midnight Validity Doc",
            content={
                "type": "doc",
                "content": [
                    {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "ExpiredJune14"}]},
                    {"type": "paragraph", "content": [{"type": "text", "text": "MidnightNeedleExpired rule."}]},
                    {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "StartsJune15"}]},
                    {"type": "paragraph", "content": [{"type": "text", "text": "MidnightNeedleActive rule."}]},
                ],
            },
        )
        draft_rev = doc_val.draft_revision_id
        metadata_service.put_revision_meta(
            db,
            admin,
            draft_rev,
            {
                "source_occurred_at": "2026-06-14T16:05:00Z",
                "review_due_at": "2026-06-14T12:05:00-04:00",
                "sections": [
                    {"section_index": 0, "valid_until": "2026-06-14"},
                    {"section_index": 1, "valid_from": "2026-06-15"},
                ],
            },
        )
        req_val = service.submit_document(db, admin, doc_val.id)
        service.approve_request(db, admin, req_val.id)

        rev_meta = db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == draft_rev).one()
        assert rev_meta.source_occurred_at == datetime(2026, 6, 15, 0, 5, 0)
        assert rev_meta.review_due_at == datetime(2026, 6, 15, 0, 5, 0)

        with pytest.raises(service.NotFoundError):
            service.get_document_section(db, admin, doc_val.id, 0)
        sec1 = service.get_document_section(db, admin, doc_val.id, 1)
        assert sec1["section_index"] == 1
        assert retrieval.search(db, admin, "MidnightNeedleExpired") == []
        active_hits = retrieval.search(db, admin, "MidnightNeedleActive")
        assert len(active_hits) == 1 and active_hits[0]["section_index"] == 1
    finally:
        if prev_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = prev_tz
        time.tzset()


def test_p2_13_impact_registry_sql_pushdown_and_permission_redaction(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:admin"]}
    pub = publish(db, admin, library.id, "Impact Security Doc", "Silk treatment guide.")
    rev_id = pub["revision_id"]

    graph = seed_graph(db, username="p2-13-owner")
    graph.customer.display_name = "TopSecret Hair Boutique"
    mail_hit, mail_rev_hit = make_draft(db, graph)
    mail_hit.status = "approved"
    mail_rev_hit.subject = "Private Quote Subject"
    mail_rev_hit.evidence_snapshot_json = {"knowledge_version_ids": [rev_id]}

    decoy_msg, decoy_rev = make_draft(db, graph)
    decoy_rev.subject = "Unrelated Decoy Subject"
    decoy_rev.evidence_snapshot_json = {"knowledge_version_ids": [rev_id + 9999]}

    task_hit = CustomerResearchTask(
        customer_id=graph.customer.id,
        task_type="public_pool",
        task_status="completed",
        gate_status="passed",
        result_review_status="accepted",
        selection_reason=[],
        research_policy_version="v1",
        task_fingerprint=f"{8888:064x}",
        input_snapshot={},
        result_json={"knowledge_references": [{"document_id": pub["document_id"], "revision_id": rev_id, "version_no": 1}]},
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
    task_decoy = CustomerResearchTask(
        customer_id=graph.customer.id,
        task_type="public_pool",
        task_status="completed",
        gate_status="passed",
        result_review_status="accepted",
        selection_reason=[],
        research_policy_version="v1",
        task_fingerprint=f"{8889:064x}",
        input_snapshot={},
        result_json={"knowledge_references": [{"document_id": pub["document_id"], "revision_id": rev_id + 9999, "version_no": 2}]},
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
    wa_user = ArkUser(username="p2-13-wa", password_hash="x", real_name="WA Owner", is_active=True)
    db.add_all([task_hit, task_decoy, wa_user])
    db.flush()
    wa_acc = WhatsAppAccount(
        account_uid="wa_p2_13",
        ark_user_id=wa_user.id,
        provider="baileys",
        status="active",
        consent_state="active",
        consent_version=1,
        session_generation=1,
        crm_shared=False,
    )
    wa_acc_decoy = WhatsAppAccount(
        account_uid="wa_p2_13_decoy",
        ark_user_id=wa_user.id,
        provider="baileys",
        status="active",
        consent_state="active",
        consent_version=1,
        session_generation=1,
        crm_shared=False,
    )
    db.add_all([wa_acc, wa_acc_decoy])
    db.flush()
    db.add_all([
        WhatsAppAssistantRun(
            run_uid="wai_p2_13_hit",
            account_uid=wa_acc.account_uid,
            requested_by=wa_user.id,
            client_request_uid="req_p2_13_hit",
            start_at=datetime(2026, 6, 15, 0, 0),
            end_at=datetime(2026, 6, 15, 23, 59),
            status="succeeded",
            active_slot=None,
            session_generation=1,
            consent_version=1,
            input_manifest={"knowledge_sources": [{"document_id": pub["document_id"], "revision_id": rev_id, "version_no": 1}]},
            task_state={},
            warnings_json=[],
        ),
        WhatsAppAssistantRun(
            run_uid="wai_p2_13_decoy",
            account_uid=wa_acc_decoy.account_uid,
            requested_by=wa_user.id,
            client_request_uid="req_p2_13_decoy",
            start_at=datetime(2026, 6, 15, 0, 0),
            end_at=datetime(2026, 6, 15, 23, 59),
            status="succeeded",
            active_slot=None,
            session_generation=1,
            consent_version=1,
            input_manifest={"knowledge_sources": [{"document_id": pub["document_id"], "revision_id": rev_id + 9999, "version_no": 2}]},
            task_state={},
            warnings_json=[],
        ),
    ])
    db.commit()

    # Check SQL pushdown & zero full JSON payload SELECTs
    sql_log: list[str] = []

    def _spy(conn, cursor, statement, parameters, context, executemany):
        sql_log.append(statement.lower())

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _spy)
    try:
        full_impact = impact_registry.get_revision_impact(
            db,
            {"sub": str(identity.user_id), "roles": [], "permissions": [
                "knowledge:admin", "mail_outreach:read", "sales_automation:read", "whatsapp:admin", "customer:read_all",
            ]},
            rev_id,
        )
    finally:
        event.remove(engine, "before_cursor_execute", _spy)

    domain_tables = ("ark_mail_outreach_revisions", "ark_customer_research_tasks", "ark_whatsapp_assistant_runs")
    for tbl in domain_tables:
        tbl_sqls = [s for s in sql_log if tbl in s]
        assert tbl_sqls, f"expected query against {tbl}"
        assert any("json_each" in s for s in tbl_sqls), f"expected SQL json_each pushdown for {tbl}"
        for s in tbl_sqls:
            normalized = " ".join(s.split())
            sel = normalized.split(" from ", 1)[0]
            assert "evidence_snapshot_json" not in sel
            assert "result_json" not in sel
            assert "input_manifest" not in sel

    assert full_impact["mail_outreach"]["count"] == 1
    assert full_impact["sales_research"]["count"] == 1
    assert full_impact["whatsapp_assistant"]["count"] == 1
    assert full_impact["mail_outreach"]["items"][0]["subject"] == "Private Quote Subject"
    assert full_impact["mail_outreach"]["items"][0]["customer_name"] == "TopSecret Hair Boutique"
    assert full_impact["sales_research"]["items"][0]["customer_name"] == "TopSecret Hair Boutique"

    # Without customer:read_all, customer_name must be redacted to None while domain items appear
    no_cust_impact = impact_registry.get_revision_impact(
        db,
        {"sub": str(identity.user_id), "roles": [], "permissions": [
            "knowledge:admin", "mail_outreach:read", "sales_automation:read", "whatsapp:admin",
        ]},
        rev_id,
    )
    assert no_cust_impact["mail_outreach"]["items"][0]["subject"] == "Private Quote Subject"
    assert no_cust_impact["mail_outreach"]["items"][0]["customer_name"] is None
    assert no_cust_impact["sales_research"]["items"][0]["customer_name"] is None

    # Knowledge-admin without downstream permissions sees counts only, zero items across all downstream domains
    counts_only = impact_registry.get_revision_impact(
        db,
        {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:admin"]},
        rev_id,
    )
    assert counts_only["mail_outreach"] == {"count": 1, "mechanism": "knowledge_changed", "items": []}
    assert counts_only["sales_research"] == {"count": 1, "mechanism": "citation_flagged", "items": []}
    assert counts_only["whatsapp_assistant"] == {"count": 1, "mechanism": "KNOWLEDGE_CHANGED", "items": []}


def test_p2_14_env_override_unique_hash_keeps_matched_section_index_and_revision(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:read"]}
    multi_doc = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Intro"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "General background section."}]},
            {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Delivery Rule"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "Air freight dispatches within 48 hours."}]},
        ],
    }
    doc = service.create_document(db, admin, library.id, title="Logistics Guide", content=multi_doc)
    rev_id = doc.draft_revision_id
    req = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req.id)

    sec1_hash = content_hash("Delivery Rule\nAir freight dispatches within 48 hours.")
    db.add(
        KnowledgeDisclosure(
            document_id=doc.id,
            revision_id=rev_id,
            section_index=1,
            content_hash=sec1_hash,
            purpose="public_fact",
            is_mandatory=False,
            status="active",
            created_by=identity.user_id,
        )
    )
    db.commit()
    sections.mark_disclosures_imported(db)

    monkeypatch.setattr(
        settings,
        "WHATSAPP_REPLY_SOURCE_BINDINGS",
        [
            {
                "document_id": doc.id,
                "revision_id": 999999,
                "section_index": 0,
                "content_hash": sec1_hash,
                "policy_version": "ov-hash",
                "purpose": "method",
                "aliases": ["air-freight"],
            }
        ],
    )
    loaded = reply_profile.source_profile(settings, db=db)
    matched = [b for b in loaded if b.document_id == doc.id]
    assert len(matched) == 1
    assert matched[0].section_index == 1
    assert matched[0].revision_id == rev_id
    assert matched[0].purpose == "method"
    assert matched[0].aliases == ["air-freight"]


def test_p2_15_unknown_purpose_skips_non_mandatory_and_fails_closed_mandatory(db, monkeypatch):
    identity, _, library, policy, fact, settings = seed_reply(db, monkeypatch)
    _mand(db, identity.user_id, fact, fact["content_text"], mandatory=False, purpose="mystery_unknown")
    sections.mark_disclosures_imported(db)
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    loaded_non_mand = reply_profile.source_profile(settings, db=db)
    assert not any(b.document_id == fact["document_id"] for b in loaded_non_mand)

    _mand(db, identity.user_id, policy, policy["content_text"], mandatory=True, purpose="mystery_unknown")
    loaded_mand = reply_profile.source_profile(settings, db=db)
    assert any(b.document_id == policy["document_id"] and b.mandatory and b.disclosure_status == "needs_review" for b in loaded_mand)

    draft = "Reply should not auto-send."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res.auto_action == "handoff"
    assert res.reply_segments == []
    assert "knowledge_unavailable" in res.risk_flags


def test_p2_16_flagged_binding_logs_warning_and_prints_operator_notice(db, monkeypatch, caplog, capsys):
    identity, _, library, policy, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:admin"]}
    caller = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}
    sb = binding(policy, "constraint", mandatory=True)
    lifecycle_service.flag_revision_tainted(db, admin, policy["revision_id"], reason="wrong price")

    audit: list[dict] = []
    capsys.readouterr()
    with caplog.at_level(logging.WARNING, logger="commission.knowledge"):
        resolved = reply_sources.resolve_binding(db, caller, sb, audit=audit)
    captured = capsys.readouterr()

    assert resolved is None
    assert audit == [{"document_id": policy["document_id"], "section_index": 0, "reason": "flag_tainted"}]
    assert "reply source binding dropped due to revision flags" in caplog.text
    assert "[reply_sources] dropped flagged binding" in captured.out


def test_p3_disclosures_acl_retired_hidden_and_meta_get_requires_write(db, monkeypatch):
    identity, _, seed_lib, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:admin", "knowledge_disclosure:review"]}
    pub_lib = service.create_library(db, admin, name="Public Lib", category="company", visibility="all_readers")
    priv_lib = service.create_library(db, admin, name="Private Lib", category="department", visibility="members")
    pub_doc = publish(db, admin, pub_lib.id, "Pub Clause", "Public disclosure rule.")
    priv_doc = publish(db, admin, priv_lib.id, "Priv Clause", "Private disclosure rule.")
    _ = seed_lib

    d_pub_active = _mand(db, identity.user_id, pub_doc, "Public disclosure rule.", status="active", mandatory=False, purpose="public_fact")
    d_pub_retired = KnowledgeDisclosure(
        document_id=pub_doc["document_id"],
        revision_id=pub_doc["revision_id"],
        section_index=1,
        content_hash=content_hash("retired clause"),
        purpose="public_fact",
        is_mandatory=False,
        status="retired",
        created_by=identity.user_id,
    )
    d_priv_active = _mand(db, identity.user_id, priv_doc, "Private disclosure rule.", status="active", mandatory=False, purpose="public_fact")
    db.add(d_pub_retired)
    db.commit()

    outsider_reviewer = {
        "sub": str(identity.user_id + 55),
        "roles": [],
        "permissions": ["knowledge:read", "knowledge_disclosure:review"],
    }
    res_default = disclosure_service.list_disclosures(db, outsider_reviewer)
    assert [row["id"] for row in res_default["items"]] == [d_pub_active.id]

    res_with_retired = disclosure_service.list_disclosures(db, outsider_reviewer, include_retired=True)
    assert {row["id"] for row in res_with_retired["items"]} == {d_pub_active.id, d_pub_retired.id}
    assert d_priv_active.id not in {row["id"] for row in res_with_retired["items"]}

    # GET /revisions/{id}/meta must require knowledge:write
    reader_only = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}
    writer = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read", "knowledge:write"]}
    client_reader = _client(db, reader_only)
    assert client_reader.get(f"/api/knowledge/revisions/{pub_doc['revision_id']}/meta").status_code == 403
    client_reader.close()

    client_writer = _client(db, writer)
    ok_resp = client_writer.get(f"/api/knowledge/revisions/{pub_doc['revision_id']}/meta")
    assert ok_resp.status_code == 200
    client_writer.close()


def test_p3_retrieval_and_section_validity_expired_disclosure_and_env_block(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:read"]}
    doc_exp = publish(db, admin, library.id, "Expired Disc Doc", "ExpiredDiscNeedle fact wording.")
    doc_env = publish(db, admin, library.id, "Env Blocked Disc Doc", "EnvBlockedDiscNeedle fact wording.")
    doc_sec_exp = publish(db, admin, library.id, "Expired Section Meta", "SecMetaValidityNeedle clause.")

    db.add_all([
        KnowledgeDisclosure(
            document_id=doc_exp["document_id"],
            revision_id=doc_exp["revision_id"],
            section_index=0,
            content_hash=content_hash("ExpiredDiscNeedle fact wording."),
            purpose="public_fact",
            is_mandatory=False,
            is_shareable=True,
            valid_until=core_time.beijing_today() - timedelta(days=1),
            status="active",
            created_by=identity.user_id,
        ),
        KnowledgeDisclosure(
            document_id=doc_env["document_id"],
            revision_id=doc_env["revision_id"],
            section_index=0,
            content_hash=content_hash("EnvBlockedDiscNeedle fact wording."),
            purpose="public_fact",
            is_mandatory=False,
            is_shareable=True,
            status="active",
            created_by=identity.user_id,
        ),
        KnowledgeSectionMeta(
            revision_id=doc_sec_exp["revision_id"],
            section_index=0,
            content_hash=content_hash("SecMetaValidityNeedle clause."),
            audience="customer_request",
            valid_until=core_time.beijing_today() - timedelta(days=1),
        ),
    ])
    db.commit()

    monkeypatch.setattr(get_settings(), "WHATSAPP_REPLY_SOURCE_BINDINGS", [
        {
            "document_id": doc_env["document_id"],
            "revision_id": doc_env["revision_id"],
            "section_index": 0,
            "content_hash": content_hash("EnvBlockedDiscNeedle fact wording."),
            "policy_version": "block-v1",
            "purpose": "blocked",
            "mandatory": False,
        }
    ])
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", get_settings().WHATSAPP_REPLY_SOURCE_BINDINGS)

    exp_hits = retrieval.search(db, admin, "ExpiredDiscNeedle", filters={"customer_status": "approved"})
    assert exp_hits == []
    assert service.get_document_section(db, admin, doc_exp["document_id"], 0)["customer_status"] == "none"

    env_hits = retrieval.search(db, admin, "EnvBlockedDiscNeedle", filters={"customer_status": "approved"})
    assert env_hits == []
    assert service.get_document_section(db, admin, doc_env["document_id"], 0)["customer_status"] == "none"

    with pytest.raises(service.NotFoundError):
        service.get_document_section(db, admin, doc_sec_exp["document_id"], 0)


def test_p2_3_companions_returned_on_top_without_consuming_limit_and_adapter_trims(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:read"]}
    reader = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}

    doc_main = service.create_document(
        db,
        admin,
        library.id,
        title="Keratin Craft",
        content={
            "type": "doc",
            "content": [
                {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Process Spec"}]},
                {"type": "paragraph", "content": [{"type": "text", "text": "KeratinSlotToken process spec standard."}]},
                {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Safety Redline"}]},
                {"type": "paragraph", "content": [{"type": "text", "text": "KeratinSlotToken mandatory safety redline."}]},
            ],
        },
    )
    r_main = doc_main.draft_revision_id
    db.add(KnowledgeRevisionMeta(revision_id=r_main, knowledge_type="product_spec", is_active=False))
    db.add(KnowledgeSectionMeta(revision_id=r_main, section_index=1, content_hash="a" * 64, audience="redline"))
    db.commit()
    req_main = service.submit_document(db, admin, doc_main.id)
    service.approve_request(db, admin, req_main.id)

    for idx in range(2):
        pub_n = publish(db, admin, library.id, f"Keratin Normal {idx}", f"KeratinSlotToken normal guide {idx}.")
        db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == pub_n["revision_id"]).update(
            {"knowledge_type": "product_spec"}, synchronize_session=False
        )
    db.commit()

    hits_1 = retrieval.search(db, reader, "KeratinSlotToken", limit=1)
    assert len(hits_1) == 2
    assert hits_1[0]["is_redline_companion"] is True
    assert hits_1[1]["is_redline_companion"] is False

    hits_2 = retrieval.search(db, reader, "KeratinSlotToken", limit=2)
    assert len(hits_2) == 3
    assert hits_2[0]["is_redline_companion"] is True
    assert sum(1 for h in hits_2 if not h["is_redline_companion"]) == 2

    hits_3 = retrieval.search(db, reader, "KeratinSlotToken", limit=3)
    assert len(hits_3) == 4
    assert sum(1 for h in hits_3 if not h["is_redline_companion"]) == 3
    assert sum(1 for h in hits_3 if h["is_redline_companion"]) == 1

    # Adapter (search_published / MCP / workbench) enforces hard cap without letting companions evict primary hits
    adapter_1 = service.search_published(db, reader, "KeratinSlotToken", limit=1)
    assert len(adapter_1) == 1
    assert adapter_1[0]["is_redline_companion"] is False
    assert "safety redline" not in adapter_1[0]["snippet"]


def test_p3_snapshot_cache_older_gen_no_eviction_and_lock_cleanup_on_error(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:read"]}
    publish(db, admin, library.id, "Snap Doc", "SnapCacheToken content.")

    retrieval.reset_snapshot_cache(db)
    uid = retrieval._engine_uid(db)
    gen = sections.current_generation(db)

    real_build = retrieval._build_snapshot
    monkeypatch.setattr(retrieval, "_build_snapshot", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        retrieval._get_snapshot(db)
    assert (uid, gen) not in retrieval._BUILD_LOCKS

    monkeypatch.setattr(retrieval, "_build_snapshot", real_build)
    newer_snap = real_build(db, uid, gen + 5)
    retrieval._SNAPSHOT_CACHE[(uid, gen + 5)] = newer_snap
    # Current generation build must not overwrite/evict cached newer generation
    snap_old = retrieval._get_snapshot(db)
    assert snap_old.generation == gen
    assert (uid, gen + 5) in retrieval._SNAPSHOT_CACHE
    assert (uid, gen) not in retrieval._SNAPSHOT_CACHE


def test_p3_withdraw_fallback_uses_approval_time_and_workbench_vs_agent_managed_search(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:admin", "knowledge:read"]}
    doc = service.create_document(db, admin, library.id, title="ApprovalTime Doc", content=_doc_json("S", "V1 body."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)

    expected_reviewed_at = datetime(2026, 1, 10, 9, 30, 0)
    db.query(KnowledgeApprovalRequest).filter(KnowledgeApprovalRequest.id == req1.id).update(
        {"reviewed_at": expected_reviewed_at}, synchronize_session=False
    )
    db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == r1_id).delete(synchronize_session=False)
    db.commit()

    service.save_document(db, admin, doc.id, title="ApprovalTime Doc", content=_doc_json("S", "V2 faulty body."))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id)
    lifecycle_service.withdraw_document(db, admin, doc.id, reason="retract v2")

    restored_meta = db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == r1_id).one()
    assert restored_meta.is_active is True
    assert restored_meta.source_occurred_at == expected_reviewed_at

    # Managed announcement library stays excluded for agents (include_managed=False) and searchable for workbench members (include_managed=True)
    ann_lib = service.create_library(db, admin, name="公司公告", category="company", visibility="members")
    ann_lib.managed_by = "announcement"
    db.flush()
    ann_doc = KnowledgeDocument(
        library_id=ann_lib.id,
        title="Spring Holiday Announcement",
        node_type="document",
        status="published",
        created_by=identity.user_id,
    )
    db.add(ann_doc)
    db.flush()
    from app.knowledge.models import KnowledgeRevision
    ann_rev = KnowledgeRevision(
        document_id=ann_doc.id,
        version_no=1,
        title="Spring Holiday Announcement",
        content_json=_doc_json("Notice", "ManagedAnnNeedle holiday notice."),
        content_text="Notice\nManagedAnnNeedle holiday notice.",
        created_by=identity.user_id,
    )
    db.add(ann_rev)
    db.flush()
    ann_doc.published_revision_id = ann_rev.id
    db.commit()

    member = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}
    outsider = {"sub": str(identity.user_id + 88), "roles": [], "permissions": ["knowledge:read"]}

    assert retrieval.search(db, member, "ManagedAnnNeedle") == []
    assert service.search_published(db, member, "ManagedAnnNeedle") == []
    wb_hits = service.search_published(db, member, "ManagedAnnNeedle", include_managed=True)
    assert len(wb_hits) == 1 and wb_hits[0]["document_id"] == ann_doc.id
    assert service.search_published(db, outsider, "ManagedAnnNeedle", include_managed=True) == []

    # HTTP workbench /search keeps include_managed=True, while MCP and assistant stay excluded
    client_member = _client(db, member)
    client_outsider = _client(db, outsider)
    try:
        http_hits = client_member.get("/api/knowledge/search", params={"q": "ManagedAnnNeedle"}).json()["data"]
        assert len(http_hits) == 1 and http_hits[0]["document_id"] == ann_doc.id
        assert client_outsider.get("/api/knowledge/search", params={"q": "ManagedAnnNeedle"}).json()["data"] == []
    finally:
        client_member.close()
        client_outsider.close()

    mcp_payload = json.loads(mcp_knowledge_tools._search(db, member, "ManagedAnnNeedle", 5))
    assert mcp_payload["ok"] is True and mcp_payload["data"]["count"] == 0
    assert assistant_knowledge.retrieve_sources(db, {**member, "user_id": identity.user_id}, ["ManagedAnnNeedle"]) == []


def test_p0_1_skipped_mandatory_import_keeps_auto_mode_failing_closed(db, monkeypatch, tmp_path):
    identity, _, library, policy, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    profile_entries = [
        binding(policy, "constraint", mandatory=True).model_dump(mode="json"),
        {
            "document_id": 999999,
            "revision_id": 999999,
            "section_index": 0,
            "content_hash": "a" * 64,
            "policy_version": "synthetic-v1",
            "purpose": "constraint",
            "mandatory": True,
        },
    ]
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(profile_entries), encoding="utf-8")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(profile_path))
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    draft = "Sure, we can waive this rule."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))

    before = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert before.auto_action == "handoff"
    assert before.reply_segments == []
    assert "knowledge_unavailable" in before.risk_flags

    imp = disclosure_service.import_disclosures_from_profile(db, admin)
    after = reply_service.suggest_reply(
        db, identity, request(mode="auto", request_id="33333333-3333-4333-8333-333333333333")
    )
    assert after.auto_action == "handoff"
    assert after.reply_segments == []
    assert "knowledge_unavailable" in after.risk_flags
    assert imp.get("mandatory_skipped") == 1
    assert imp.get("import_completed") is False
    assert sections.is_disclosures_imported(db) is False
    assert sections.has_skipped_mandatory(db) is True

    # Even if WHATSAPP_REPLY_SOURCE_PROFILE is later cleared, DB mode still fails closed!
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    after_cleared = reply_service.suggest_reply(
        db, identity, request(mode="auto", request_id="44444444-4444-4444-8444-444444444444")
    )
    assert after_cleared.auto_action == "handoff"
    assert after_cleared.reply_segments == []
    assert "knowledge_unavailable" in after_cleared.risk_flags

    # Also verify duplicate_hash_target skipping a mandatory second entry still blocks completion
    dup_entries = [
        binding(policy, "constraint", mandatory=False).model_dump(mode="json"),
        {
            **binding(policy, "constraint", mandatory=True).model_dump(mode="json"),
            "section_index": 99,
        },
    ]
    dup_path = tmp_path / "dup_profile.json"
    dup_path.write_text(json.dumps(dup_entries), encoding="utf-8")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(dup_path))
    dup_imp = disclosure_service.import_disclosures_from_profile(db, admin)
    assert dup_imp["mandatory_skipped"] == 1
    assert dup_imp["skipped_entries"][0]["reason"] == "duplicate_hash_target"
    assert sections.is_disclosures_imported(db) is False
    assert sections.has_skipped_mandatory(db) is True


def test_p1_2_retrieval_search_pure_read_no_writes_and_never_blocks_or_fails_on_heal(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": []}
    reader = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}
    pub = publish(db, admin, library.id, "Pure Read Doc", "PureReadFallbackNeedle verified standard.")

    db.query(KnowledgeSection).delete()
    sections.bump_generation(db)
    db.commit()
    retrieval.reset_snapshot_cache(db)

    def fail_backfill(*args, **kwargs):
        raise RuntimeError("backfill failure must not reach search")
    monkeypatch.setattr(sections, "backfill_missing_published_sections", fail_backfill)

    write_sql: list[str] = []
    commits: list[int] = []
    eng = db.get_bind()

    def _before_exec(conn, cursor, statement, parameters, context, executemany):
        head = (statement or "").lstrip().split(None, 1)[0].upper() if statement and statement.strip() else ""
        if head in {"INSERT", "UPDATE", "DELETE", "REPLACE"}:
            write_sql.append(statement)

    def _on_commit(conn):
        commits.append(1)

    event.listen(eng, "before_cursor_execute", _before_exec)
    event.listen(eng, "commit", _on_commit)
    # Also hold _BACKFILL_LOCK to verify retrieval.search does not block behind backfill
    assert sections._BACKFILL_LOCK.acquire(blocking=False)
    try:
        t0 = time.monotonic()
        hits = retrieval.search(db, reader, "PureReadFallbackNeedle", limit=5)
        elapsed = time.monotonic() - t0
        assert elapsed < 0.5
        assert len(hits) == 1
        assert hits[0]["document_id"] == pub["document_id"]
        assert write_sql == []
        assert commits == []

        split_calls = 0
        real_split = sections.slice_document_sections

        def spy_split(*args, **kwargs):
            nonlocal split_calls
            split_calls += 1
            return real_split(*args, **kwargs)

        monkeypatch.setattr(sections, "slice_document_sections", spy_split)
        hits_second = retrieval.search(db, reader, "PureReadFallbackNeedle", limit=5)
        assert len(hits_second) == 1
        assert split_calls == 0
    finally:
        sections._BACKFILL_LOCK.release()
        event.remove(eng, "before_cursor_execute", _before_exec)
        event.remove(eng, "commit", _on_commit)


def test_p1_2_backfill_bounded_batches_generation_bump_idempotent_and_lock_skip(tmp_path, monkeypatch):
    eng, TestSession = _create_isolated_file_db(tmp_path, "kh_p1_backfill.db")
    delete_sql: list[str] = []

    def _spy_delete(conn, cursor, statement, parameters, context, executemany):
        head = (statement or "").lstrip().split(None, 1)[0].upper() if statement and statement.strip() else ""
        if head == "DELETE" and "ark_knowledge_sections" in (statement or "").lower():
            delete_sql.append(statement)

    try:
        admin = {"sub": "1", "roles": ["super_admin"], "permissions": []}
        with TestSession() as s:
            lib = service.create_library(s, admin, name="Backfill Lib", category="company", visibility="all_readers")
            for idx in range(5):
                publish(s, admin, lib.id, f"BF Doc {idx}", f"BackfillNeedle{idx} standard body.")
            s.query(KnowledgeSection).delete()
            s.query(KnowledgeIndexState).filter(KnowledgeIndexState.id == 1).update(
                {KnowledgeIndexState.generation: 1}, synchronize_session=False
            )
            s.commit()

        event.listen(eng, "before_cursor_execute", _spy_delete)
        # 1. Bounded batches (batch_size=2, max_batches=2 -> heals 4 docs, bumps generation +2)
        healed_1 = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=2, max_batches=2)
        assert healed_1 == 4
        with TestSession() as s:
            assert sections.current_generation(s) == 3

        # 2. Second bounded run heals final 1 doc (+1 generation)
        healed_2 = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=2, max_batches=2)
        assert healed_2 == 1
        with TestSession() as s:
            assert sections.current_generation(s) == 4

        # 3. Third run is a no-op (idempotent, no generation bump, zero DELETE statements)
        healed_3 = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=2, max_batches=2)
        assert healed_3 == 0
        with TestSession() as s:
            assert sections.current_generation(s) == 4
        assert delete_sql == []

        # 4. Concurrent local backfill skips immediately when lock is held
        with TestSession() as s:
            first_doc = s.query(KnowledgeDocument).order_by(KnowledgeDocument.id.asc()).first()
            s.query(KnowledgeSection).filter(KnowledgeSection.revision_id == first_doc.published_revision_id).delete()
            s.commit()

        entered = threading.Event()
        proceed = threading.Event()
        real_insert = sections.insert_revision_sections_if_absent

        def blocked_insert(sess, doc, rev):
            entered.set()
            proceed.wait(timeout=3.0)
            return real_insert(sess, doc, rev)

        monkeypatch.setattr(sections, "insert_revision_sections_if_absent", blocked_insert)
        worker_res: list[int] = []
        t = threading.Thread(
            target=lambda: worker_res.append(
                sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=2, max_batches=1)
            )
        )
        t.start()
        assert entered.wait(timeout=2.0)
        skipped_res = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=2, max_batches=1)
        assert skipped_res == 0
        proceed.set()
        t.join(timeout=3.0)
        assert worker_res == [1]
        monkeypatch.setattr(sections, "insert_revision_sections_if_absent", real_insert)

        # 5. Cross-instance MySQL GET_LOCK loser skips; winner runs and always calls RELEASE_LOCK
        class _FakeScalar:
            def __init__(self, val):
                self._val = val

            def scalar(self):
                return self._val

        class _FakeMySQLBind:
            class dialect:
                name = "mysql"

        class _FakeLockSession:
            def __init__(self, get_lock_return: int, log_ops: list[tuple[str, dict]]):
                self._ret = get_lock_return
                self._ops = log_ops
                self.closed = False

            def get_bind(self):
                return _FakeMySQLBind()

            def execute(self, stmt, params=None):
                sql_str = str(stmt)
                self._ops.append((sql_str, dict(params or {})))
                if "GET_LOCK" in sql_str:
                    return _FakeScalar(self._ret)
                return _FakeScalar(1)

            def close(self):
                self.closed = True

        with TestSession() as s:
            first_doc = s.query(KnowledgeDocument).order_by(KnowledgeDocument.id.asc()).first()
            s.query(KnowledgeSection).filter(KnowledgeSection.revision_id == first_doc.published_revision_id).delete()
            s.commit()

        loser_ops: list[tuple[str, dict]] = []
        loser_sess = _FakeLockSession(0, loser_ops)
        calls = {"n": 0}

        def _loser_factory():
            calls["n"] += 1
            return loser_sess if calls["n"] == 1 else TestSession()

        assert sections.backfill_missing_published_sections(session_factory=_loser_factory, batch_size=2, max_batches=1) == 0
        assert calls["n"] == 1
        assert loser_sess.closed is True
        assert any("GET_LOCK" in s for s, _ in loser_ops)
        assert not any("RELEASE_LOCK" in s for s, _ in loser_ops)

        winner_ops: list[tuple[str, dict]] = []
        winner_sess = _FakeLockSession(1, winner_ops)
        calls["n"] = 0

        def _winner_factory():
            calls["n"] += 1
            return winner_sess if calls["n"] == 1 else TestSession()

        assert sections.backfill_missing_published_sections(session_factory=_winner_factory, batch_size=2, max_batches=1) == 1
        assert winner_sess.closed is True
        assert any("GET_LOCK" in s and p.get("lock_name") == sections.BACKFILL_ADVISORY_LOCK_NAME for s, p in winner_ops)
        assert any("RELEASE_LOCK" in s and p.get("lock_name") == sections.BACKFILL_ADVISORY_LOCK_NAME for s, p in winner_ops)
    finally:
        event.remove(eng, "before_cursor_execute", _spy_delete)
        eng.dispose()


def test_p2_4_withdrawn_mandatory_republish_inherits_and_approves_full_cycle(db, monkeypatch):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:admin", "knowledge:read", "knowledge:write", "knowledge:review", "knowledge_disclosure:review"],
    }
    doc = service.create_document(db, admin, library.id, title="Compliance Cycle", content=_doc_json("Rule", "V1 strict policy."))
    r1_id = doc.draft_revision_id
    req1 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req1.id)

    d1 = KnowledgeDisclosure(
        document_id=doc.id,
        revision_id=r1_id,
        section_index=0,
        content_hash=content_hash("Rule\nV1 strict policy."),
        purpose="constraint",
        is_mandatory=True,
        status="needs_review",
        policy_version="t",
        created_by=identity.user_id,
    )
    db.add(d1)
    db.commit()
    disclosure_service.approve_disclosure(db, admin, d1.id, is_shareable=False)
    sections.mark_disclosures_imported(db)
    db.commit()

    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])
    draft = "Confirmed under policy."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))

    res1 = reply_service.suggest_reply(db, identity, request(mode="auto", request_id="55555555-5555-4555-8555-555555555551"))
    assert res1.auto_action == "reply"

    # Withdraw without fallback -> published_revision_id=None, disclosure retired -> auto hands off
    wd = lifecycle_service.withdraw_document(db, admin, doc.id, reason="retract v1 for rewrite")
    assert wd["published_revision_id"] is None
    res_wd = reply_service.suggest_reply(db, identity, request(mode="auto", request_id="55555555-5555-4555-8555-555555555552"))
    assert res_wd.auto_action == "handoff"
    assert "knowledge_unavailable" in res_wd.risk_flags

    # Edit and republish v2 (prev_revision_id is None, wording changed) -> inherits needs_review onto current v2
    r2 = service.save_document(db, admin, doc.id, title="Compliance Cycle", content=_doc_json("Rule", "V2 updated strict policy."))
    req2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req2.id)

    d2 = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == doc.id,
        KnowledgeDisclosure.revision_id == r2.id,
    ).one()
    assert d2.is_mandatory is True
    assert d2.status == "needs_review"

    res_repub_pending = reply_service.suggest_reply(db, identity, request(mode="auto", request_id="55555555-5555-4555-8555-555555555553"))
    assert res_repub_pending.auto_action == "handoff"

    # Approve on current published revision r2 -> auto mode resumes replying
    approved = disclosure_service.approve_disclosure(db, admin, d2.id, section_index=0, is_shareable=False)
    assert approved["status"] == "active"
    res_recovered = reply_service.suggest_reply(db, identity, request(mode="auto", request_id="55555555-5555-4555-8555-555555555554"))
    assert res_recovered.auto_action == "reply"
    assert res_recovered.reply_segments == [draft]

    # Withdraw again and republish v3 with identical content_hash -> unique hash recovers active automatically
    lifecycle_service.withdraw_document(db, admin, doc.id, reason="temporary pause")
    r3 = service.save_document(db, admin, doc.id, title="Compliance Cycle", content=_doc_json("Rule", "V2 updated strict policy."))
    req3 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req3.id)
    d3 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == r3.id).one()
    assert d3.is_mandatory is True
    assert d3.status == "active"

    # Prior blocked mandatory row stays blocked across withdraw -> republish
    disclosure_service.block_disclosure(db, admin, d3.id, return_note="compliance block")
    lifecycle_service.withdraw_document(db, admin, doc.id, reason="withdraw blocked")
    r4 = service.save_document(db, admin, doc.id, title="Compliance Cycle", content=_doc_json("Rule", "V2 updated strict policy."))
    req4 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req4.id)
    d4 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.revision_id == r4.id).one()
    assert d4.status == "blocked"


def test_p2_5_empty_content_published_revisions_marked_and_do_not_starve_backfill(tmp_path):
    eng, TestSession = _create_isolated_file_db(tmp_path, "kh_p2_empty_revs.db")
    select_content_json: list[str] = []

    def _spy_select(conn, cursor, statement, parameters, context, executemany):
        if "content_json" in (statement or ""):
            select_content_json.append(statement)

    try:
        admin = {"sub": "1", "roles": ["super_admin"], "permissions": ["knowledge:read"]}
        with TestSession() as s:
            lib = service.create_library(s, admin, name="EmptyRevs Lib", category="company", visibility="all_readers")
            empty_rev_ids: list[int] = []
            for idx in range(55):
                doc = service.create_document(s, admin, lib.id, title=f"Empty {idx}", content={"type": "doc", "content": []})
                req = service.submit_document(s, admin, doc.id)
                service.approve_request(s, admin, req.id)
                empty_rev_ids.append(int(doc.published_revision_id))
            trailing_rev_ids: list[int] = []
            for idx in range(3):
                pub = publish(s, admin, lib.id, f"Trailing Doc {idx}", f"TrailingNonEmptyDocNeedle{idx} live text.")
                trailing_rev_ids.append(int(pub["revision_id"]))

            # Simulate pre-marker DB state
            s.query(KnowledgeSection).delete()
            s.query(KnowledgeRevisionMeta).delete()
            s.commit()

        healed = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=50, max_batches=3)
        assert healed == 58

        with TestSession() as s:
            marked_count = s.query(KnowledgeRevisionMeta).filter(
                KnowledgeRevisionMeta.revision_id.in_(empty_rev_ids),
                KnowledgeRevisionMeta.has_empty_sections.is_(True),
            ).count()
            assert marked_count == 55
            for rid in trailing_rev_ids:
                assert s.query(KnowledgeSection).filter(KnowledgeSection.revision_id == rid).count() >= 1
            assert sections.find_missing_published_revision_ids(s, limit=50) == []
            gen_after_first = sections.current_generation(s)

        # Second backfill run does nothing and never retries the 55 empty revisions
        assert sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=50, max_batches=3) == 0
        with TestSession() as s:
            assert sections.current_generation(s) == gen_after_first

            retrieval.reset_snapshot_cache(s)
            hits_cold = retrieval.search(s, admin, "TrailingNonEmptyDocNeedle0", limit=5)
            assert len(hits_cold) == 1

            event.listen(eng, "before_cursor_execute", _spy_select)
            try:
                hits_warm = retrieval.search(s, admin, "TrailingNonEmptyDocNeedle1", limit=5)
                assert len(hits_warm) == 1
                assert select_content_json == []
            finally:
                event.remove(eng, "before_cursor_execute", _spy_select)
    finally:
        retrieval.reset_snapshot_cache()
        eng.dispose()


def test_p2_6_import_endpoint_rejects_client_bindings_and_empty_or_unreadable_profile(db, monkeypatch, tmp_path):
    identity, _, _, _, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    client = _client(db, admin)
    try:
        resp_bindings = client.post("/api/knowledge/disclosures/import", json={"bindings": []})
        assert resp_bindings.status_code == 422
        assert sections.is_disclosures_imported(db) is False

        empty_path = tmp_path / "empty.json"
        empty_path.write_text("[]", encoding="utf-8")
        monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(empty_path))
        resp_empty = client.post("/api/knowledge/disclosures/import", json={})
        assert resp_empty.status_code == 422
        assert sections.is_disclosures_imported(db) is False

        monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(tmp_path / "missing.json"))
        resp_missing = client.post("/api/knowledge/disclosures/import", json={})
        assert resp_missing.status_code == 422
        assert sections.is_disclosures_imported(db) is False
    finally:
        client.close()


def test_p2_7_env_override_preserves_mandatory_flag_and_rejects_non_constraint_downgrade(db, monkeypatch):
    identity, _, library, policy, _, settings = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge_disclosure:review"]}
    _mand(db, identity.user_id, policy, policy["content_text"], status="needs_review", purpose="constraint", mandatory=True)
    sections.mark_disclosures_imported(db)
    db.commit()

    # Override matching mandatory row by hash with mandatory=False must still keep mandatory=True
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", "")
    monkeypatch.setattr(
        settings,
        "WHATSAPP_REPLY_SOURCE_BINDINGS",
        [
            {
                "document_id": policy["document_id"],
                "revision_id": policy["revision_id"],
                "section_index": 0,
                "content_hash": content_hash(policy["content_text"]),
                "policy_version": "ov-keep-mandatory",
                "purpose": "constraint",
                "mandatory": False,
            }
        ],
    )
    loaded = reply_profile.source_profile(settings, db=db)
    matched = [b for b in loaded if b.document_id == policy["document_id"]]
    assert len(matched) == 1
    assert matched[0].mandatory is True

    # Auto mode still fails closed because the underlying DB disclosure is needs_review
    draft = "Sure, we can waive it."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res.auto_action == "handoff"
    assert "knowledge_unavailable" in res.risk_flags

    # Override attempting to downgrade mandatory constraint to public_fact fails closed by forcing constraint needs_review
    # (auto hands off; manual still drafts without platform-wide 503).
    monkeypatch.setattr(
        settings,
        "WHATSAPP_REPLY_SOURCE_BINDINGS",
        [
            {
                "document_id": policy["document_id"],
                "revision_id": policy["revision_id"],
                "section_index": 0,
                "content_hash": content_hash(policy["content_text"]),
                "policy_version": "ov-downgrade",
                "purpose": "public_fact",
                "mandatory": False,
            }
        ],
    )
    downgraded = reply_profile.source_profile(settings, db=db)
    matched_downgraded = [b for b in downgraded if b.document_id == policy["document_id"]]
    assert len(matched_downgraded) == 1
    assert matched_downgraded[0].purpose == "constraint"
    assert matched_downgraded[0].mandatory is True
    assert matched_downgraded[0].disclosure_status == "needs_review"

    res_downgraded = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert res_downgraded.auto_action == "handoff"
    assert res_downgraded.reply_segments == []
    assert "knowledge_unavailable" in res_downgraded.risk_flags

    manual_downgraded = reply_service.suggest_reply(db, identity, request(mode="draft"))
    assert manual_downgraded.reply_text == draft


def test_a1_reimport_after_switch_stays_on_db_source_and_fails_closed(db, monkeypatch, tmp_path):
    identity, _, library, _, _, settings = seed_reply(db, monkeypatch)
    admin = {
        "sub": str(identity.user_id),
        "roles": ["super_admin"],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:admin", "knowledge_disclosure:review"],
    }
    p1 = publish(db, admin, library.id, "Mandatory Policy", "Rule 1 mandatory red line.")
    p2 = publish(db, admin, library.id, "Shareable Spec", "Color 1B natural black spec.")
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", [])

    profile_v1 = tmp_path / "profile_v1.json"
    profile_v1.write_text(
        json.dumps([
            {
                "document_id": p1["document_id"],
                "revision_id": p1["revision_id"],
                "section_index": 0,
                "content_hash": content_hash(p1["content_text"]),
                "policy_version": "v1",
                "purpose": "constraint",
                "mandatory": True,
                "shareable_text": False,
            },
            {
                "document_id": p2["document_id"],
                "revision_id": p2["revision_id"],
                "section_index": 0,
                "content_hash": content_hash(p2["content_text"]),
                "policy_version": "v1",
                "purpose": "public_fact",
                "mandatory": False,
                "shareable_text": True,
            },
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(profile_v1))

    first = disclosure_service.import_disclosures_from_profile(db, admin)
    assert first["import_completed"] is True
    assert sections.is_disclosures_imported(db) is True

    # Reviewer blocks p2 in DB; this review decision must survive later broken re-imports
    d2 = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.document_id == p2["document_id"]).one()
    disclosure_service.block_disclosure(db, admin, d2.id, return_note="blocked by reviewer")
    db.refresh(d2)
    assert d2.status == "blocked"

    # Re-import with a broken mandatory entry (which would also 503 if JSON profile became active again)
    profile_v2 = tmp_path / "profile_v2.json"
    profile_v2.write_text(
        json.dumps([
            {
                "document_id": p1["document_id"],
                "revision_id": p1["revision_id"],
                "section_index": 0,
                "content_hash": content_hash(p1["content_text"]),
                "policy_version": "v2",
                "purpose": "constraint",
                "mandatory": True,
                "shareable_text": False,
            },
            {
                "document_id": p2["document_id"],
                "revision_id": p2["revision_id"],
                "section_index": 0,
                "content_hash": content_hash(p2["content_text"]),
                "policy_version": "v2",
                "purpose": "public_fact",
                "mandatory": True,
                "shareable_text": False,
            },
        ]),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", str(profile_v2))

    second = disclosure_service.import_disclosures_from_profile(db, admin)
    assert second["mandatory_skipped"] == 1
    assert second["import_completed"] is False

    # Must stay on DB source, preserve reviewer block, and trigger the DB skipped-mandatory sentinel
    assert sections.is_disclosures_imported(db) is True
    assert sections.has_skipped_mandatory(db) is True
    db.refresh(d2)
    assert d2.status == "blocked"

    loaded = reply_profile.source_profile(settings, db=db)
    assert any(b.policy_version == "hub-import-incomplete" and b.mandatory for b in loaded)
    blocked_p2 = [b for b in loaded if b.document_id == p2["document_id"]]
    assert blocked_p2 and blocked_p2[0].disclosure_status == "blocked"

    # Auto mode fails closed (handoff), manual mode still drafts (never 503)
    draft = "Color 1B is available for sample orders."
    mock_model(monkeypatch, generator=output(reply_text=draft, auto_action="reply", reply_segments=[draft]))
    auto_res = reply_service.suggest_reply(db, identity, request(mode="auto"))
    assert auto_res.auto_action == "handoff"
    assert auto_res.reply_segments == []
    assert "knowledge_unavailable" in auto_res.risk_flags

    manual_res = reply_service.suggest_reply(db, identity, request(mode="draft"))
    assert manual_res.reply_text == draft
    assert all(src.document_id != p2["document_id"] for src in manual_res.sources)


def test_a2_companions_capped_and_assistant_takes_regular_hits_first(db, monkeypatch):
    identity, _, library, _, _, _ = seed_reply(db, monkeypatch)
    admin = {"sub": str(identity.user_id), "roles": ["super_admin"], "permissions": ["knowledge:read", "knowledge:write", "knowledge:review"]}
    reader = {"sub": str(identity.user_id), "roles": [], "permissions": ["knowledge:read"]}

    # Document with 8 red-line sections and 1 answer section at index 8
    blocks = []
    for i in range(8):
        blocks.append({"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": f"Redline {i}"}]})
        overlap = " CrowdedAnswerTerm" if i in (2, 5, 7) else ""
        blocks.append({"type": "paragraph", "content": [{"type": "text", "text": f"Mandatory guard clause {i}{overlap}."}]})
    blocks.append({"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Direct Answer"}]})
    blocks.append({"type": "paragraph", "content": [{"type": "text", "text": "CrowdedAnswerTerm genuine shipping answer body."}]})

    doc = service.create_document(db, admin, library.id, title="Crowded Policy", content={"type": "doc", "content": blocks})
    rev_id = doc.draft_revision_id
    db.add(KnowledgeRevisionMeta(revision_id=rev_id, knowledge_type="product_spec", is_active=False))
    for i in range(8):
        db.add(KnowledgeSectionMeta(revision_id=rev_id, section_index=i, content_hash=f"{i:064x}", audience="redline"))
    db.commit()
    req = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, req.id)
    db.commit()

    hits = retrieval.search(db, reader, "CrowdedAnswerTerm", limit=4)
    companions = [h for h in hits if h["is_redline_companion"]]
    normals = [h for h in hits if not h["is_redline_companion"]]
    assert len(companions) == retrieval.MAX_REDLINE_COMPANIONS == 3
    assert {c["section_index"] for c in companions} == {2, 5, 7}
    assert any(h["section_index"] == 8 for h in normals)

    # Assistant has MAX_SOURCES=6; regular answer sections must never be crowded out
    sources = assistant_knowledge.retrieve_sources(db, reader, ["CrowdedAnswerTerm"])
    assert len(sources) <= 6
    assert any(src["section_index"] == 8 for src in sources)
    assert sources[0]["section_index"] == 8

    # search_published adapter also retains the primary answer section first
    pub_hits = service.search_published(db, reader, "CrowdedAnswerTerm", limit=2)
    assert len(pub_hits) == 1
    assert pub_hits[0]["section_index"] == 8
    assert pub_hits[0]["is_redline_companion"] is False


def test_a4_backfill_parks_failing_revisions_and_heals_beyond_batch_size(tmp_path, monkeypatch):
    eng, TestSession = _create_isolated_file_db(tmp_path, "a4_backfill_starvation.sqlite")
    try:
        admin = {"sub": "1", "roles": ["super_admin"], "permissions": ["knowledge:read"]}
        failing_rev_ids: set[int] = set()
        expected_healed_rev_ids: set[int] = set()
        with TestSession() as s:
            lib = KnowledgeLibrary(name="A4 Backfill Lib", category="company", visibility="all_readers", status="active", created_by=1)
            s.add(lib)
            s.flush()
            for idx in range(55):
                doc = KnowledgeDocument(library_id=lib.id, title=f"Doc {idx}", node_type="document", status="published", created_by=1)
                s.add(doc)
                s.flush()
                rev = KnowledgeRevision(
                    document_id=doc.id,
                    version_no=1,
                    title=f"Doc {idx}",
                    content_json=_doc_json(f"H{idx}", f"Body {idx}"),
                    content_text=f"Body {idx}",
                    created_by=1,
                )
                s.add(rev)
                s.flush()
                doc.published_revision_id = rev.id
                if idx < 50:
                    failing_rev_ids.add(rev.id)
                else:
                    expected_healed_rev_ids.add(rev.id)
            s.commit()

        real_insert = sections.insert_revision_sections_if_absent
        attempted: list[int] = []

        def flaky_insert(sess, doc, rev):
            attempted.append(rev.id)
            if rev.id in failing_rev_ids:
                raise RuntimeError("simulated parse failure")
            return real_insert(sess, doc, rev)

        monkeypatch.setattr(sections, "insert_revision_sections_if_absent", flaky_insert)
        # First 50 fail -> must NOT starve revisions 51..55 across batches
        healed = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=50, max_batches=5)
        assert healed == 5

        with TestSession() as s:
            healed_revs = {
                row[0]
                for row in s.query(KnowledgeSection.revision_id).filter(
                    KnowledgeSection.revision_id.in_(expected_healed_rev_ids)
                ).all()
            }
            assert healed_revs == expected_healed_rev_ids

        # Second immediate run skips parked failing revisions without retrying all 50 again
        attempted.clear()
        healed_again = sections.backfill_missing_published_sections(session_factory=TestSession, batch_size=50, max_batches=5)
        assert healed_again == 0
        assert attempted == []
    finally:
        if hasattr(sections, "reset_parked_failed_revisions"):
            sections.reset_parked_failed_revisions()
        eng.dispose()


