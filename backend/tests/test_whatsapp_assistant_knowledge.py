"""Assistant knowledge tests use only an isolated synthetic SQLite database."""

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Query, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.models import ArkUser
from app.core.database import Base
from app.core.time import beijing_now
from app.knowledge import service
from app.knowledge.content import extract_text
from app.knowledge.models import (
    KnowledgeAuditLog, KnowledgeDisclosure, KnowledgeDocument, KnowledgeIndexState,
    KnowledgeLibrary, KnowledgeLibraryMember, KnowledgeRevision,
    KnowledgeRevisionFlag, KnowledgeRevisionMeta, KnowledgeSection, KnowledgeSectionMeta,
)
from app.system.models import SysDict
from app.whatsapp import assistant_knowledge as knowledge


ACTOR = {"sub": "1", "roles": [], "permissions": ["knowledge:read"]}


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[
        ArkUser.__table__, SysDict.__table__, KnowledgeLibrary.__table__,
        KnowledgeLibraryMember.__table__, KnowledgeDocument.__table__,
        KnowledgeRevision.__table__, KnowledgeAuditLog.__table__,
        KnowledgeSection.__table__, KnowledgeIndexState.__table__,
        KnowledgeRevisionMeta.__table__, KnowledgeSectionMeta.__table__,
        KnowledgeDisclosure.__table__, KnowledgeRevisionFlag.__table__,
    ])
    session = sessionmaker(bind=engine)()
    session.add(ArkUser(id=1, username="synthetic", real_name="Synthetic", password_hash="test-only"))
    session.add(KnowledgeLibrary(id=1, name="Shared", category="company", created_by=1))
    session.add(KnowledgeLibrary(id=2, name="Private", category="personal", created_by=2))
    session.add(KnowledgeLibraryMember(library_id=1, user_id=1, role="viewer", created_by=1))
    session.flush()
    yield session
    session.close()
    engine.dispose()


def node(kind, text):
    value = {"type": kind, "content": [{"type": "text", "text": text}]}
    if kind == "heading":
        value["attrs"] = {"level": 2}
    return value


def document(db, title, text=None, *, library_id=1, published=True, nodes=None):
    content = {"type": "doc", "content": nodes or [node("paragraph", text)]}
    row = KnowledgeDocument(library_id=library_id, title=title, created_by=1,
                            status="published" if published else "draft")
    db.add(row)
    db.flush()
    revision = KnowledgeRevision(document_id=row.id, version_no=1, title=title,
                                 content_json=content, content_text=extract_text(content), created_by=1)
    db.add(revision)
    db.flush()
    row.draft_revision_id = revision.id
    if published:
        row.published_revision_id = revision.id
    db.flush()
    return row, revision


@pytest.mark.parametrize("query", ["客户想知道发帘的接缝厚度", "What are the Genius Weft seam conditions?"])
def test_chinese_and_english_retrieve_only_readable_published_revision(db, query):
    public, _ = document(db, "Genius 发帘", "Genius Weft 接缝厚度条件：先确认安装方式。")
    document(db, "Draft Genius 发帘", "Genius Weft 接缝厚度价格秘密", published=False)
    document(db, "Private Genius 发帘", "Genius Weft 接缝厚度内部成本", library_id=2)
    sources = knowledge.retrieve_sources(db, ACTOR, [query])
    assert [source["document_id"] for source in sources] == [public.id]
    assert set(sources[0]) == {"source_id", "document_id", "revision_id", "library_id", "title", "version_no", "section_index", "content_hash", "text"}
    assert sources == knowledge.retrieve_sources(db, ACTOR, [query])


def test_missing_platform_permission_is_safe_and_does_not_search(db, monkeypatch):
    document(db, "Genius", "Genius details.")
    def forbidden_search(*args, **kwargs):
        pytest.fail("unauthorized retrieval must not search")
    monkeypatch.setattr(service, "search_published", forbidden_search)
    denied = {**ACTOR, "permissions": ["whatsapp:admin"]}
    assert knowledge.retrieve_sources(db, denied, ["Genius"]) == []
    assert knowledge.revalidate_sources(db, denied, [])
    assert not knowledge.revalidate_sources(db, denied, [{"document_id": 1}])


def test_private_acl_and_revoked_membership_fail_closed(db):
    document(db, "Genius", "Genius details.")
    sources = knowledge.retrieve_sources(db, ACTOR, ["Genius"])
    db.query(KnowledgeLibraryMember).filter_by(library_id=1, user_id=1).delete()
    db.flush()
    assert knowledge.retrieve_sources(db, ACTOR, ["Genius"]) == []
    assert not knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)


def test_pending_draft_never_replaces_current_published_content(db):
    row, _ = document(db, "Genius public", "Genius published specification.")
    draft = KnowledgeRevision(document_id=row.id, version_no=2, title="Confidential price",
                              content_json={"type": "doc", "content": [node("paragraph", "Secret draft Genius cost.")]},
                              content_text="Secret draft Genius cost.", created_by=1)
    db.add(draft)
    db.flush()
    row.draft_revision_id = draft.id
    row.status = "pending"
    db.flush()
    sources = knowledge.retrieve_sources(db, ACTOR, ["Genius"])
    assert sources[0]["revision_id"] != draft.id
    assert sources[0]["text"] == "Genius published specification."
    assert knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)


def test_metadata_only_sources_invalidate_when_revision_or_hash_changes(db):
    row, revision = document(db, "Genius", "Genius seam conditions.")
    sources = knowledge.retrieve_sources(db, ACTOR, ["Genius"])
    metadata = [{key: value for key, value in sources[0].items() if key != "text"}]
    assert knowledge.revalidate_sources(db, ACTOR, metadata, fresh=True)
    assert not knowledge.revalidate_sources(db, ACTOR, [{**metadata[0], "title": "Invented authority"}])
    metadata[0]["content_hash"] = "0" * 64
    assert not knowledge.revalidate_sources(db, ACTOR, metadata)
    revised = KnowledgeRevision(document_id=row.id, version_no=2, title="Genius",
                                content_json=revision.content_json, content_text=revision.content_text, created_by=1)
    db.add(revised)
    db.flush()
    row.published_revision_id = revised.id
    db.flush()
    assert not knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)


@pytest.mark.parametrize("change", ["archived", "deleted_document", "deleted_library", "disabled_user", "deleted_user", "removed_revision"])
def test_fresh_validation_rejects_removed_or_inactive_resources(db, change):
    row, revision = document(db, "Genius", "Genius conditions.")
    sources = knowledge.retrieve_sources(db, ACTOR, ["Genius"])
    if change == "archived":
        db.query(KnowledgeLibrary).filter_by(id=1).update({"status": "archived"})
    elif change == "deleted_document":
        row.deleted_at = beijing_now()
    elif change == "deleted_library":
        db.query(KnowledgeLibrary).filter_by(id=1).update({"deleted_at": beijing_now()})
    elif change == "disabled_user":
        db.query(ArkUser).filter_by(id=1).update({"is_active": False})
    elif change == "deleted_user":
        db.query(ArkUser).filter_by(id=1).update({"deleted_at": beijing_now()})
    else:
        db.delete(revision)
    db.flush()
    assert not knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)


def test_fresh_current_reads_refresh_stale_identity_map_and_lock_all_authority_rows(db, monkeypatch):
    row, _ = document(db, "Genius", "Genius conditions.")
    sources = knowledge.retrieve_sources(db, ACTOR, ["Genius"])
    locked_models = []
    original = Query.with_for_update
    def tracked_lock(query, *args, **kwargs):
        locked_models.append(query.column_descriptions[0]["entity"])
        return original(query, *args, **kwargs)
    monkeypatch.setattr(Query, "with_for_update", tracked_lock)
    assert knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)
    assert set(locked_models) == {ArkUser, KnowledgeLibrary, KnowledgeLibraryMember, KnowledgeDocument, KnowledgeRevision}
    db.execute(update(KnowledgeDocument).where(KnowledgeDocument.id == row.id).values(published_revision_id=None),
               execution_options={"synchronize_session": False})
    assert row.published_revision_id == sources[0]["revision_id"]  # deliberately stale ORM value
    assert not knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)
    assert row.published_revision_id is None


def test_whole_sections_and_budgets_never_cut_conditions(db):
    whole = "Genius\n" + "A" * 3990 + "\nApproval required."
    row, _ = document(db, "Genius", nodes=[
        node("heading", "Genius"), node("paragraph", "A" * 3990),
        node("paragraph", "Approval required."), node("heading", "Genius excess"),
        node("paragraph", "B" * 8001),
    ])
    for index in range(8):
        document(db, f"Genius {index}", "Genius smaller complete paragraph.")
    sources = knowledge.retrieve_sources(db, ACTOR, ["Genius"])
    assert len(sources) <= 6
    assert sum(len(source["text"]) for source in sources) <= 8000
    assert next(source["text"] for source in sources if source["document_id"] == row.id) == whole
    assert not any(source["section_index"] == 1 and source["document_id"] == row.id for source in sources)


def test_search_terms_cover_chat_end_and_queries_are_not_audited_or_committed(db, monkeypatch):
    from app.knowledge import retrieval

    row, _ = document(db, "Zirconium", "Zirconium care conditions.")
    before = db.query(KnowledgeAuditLog).count()
    searches = []
    orig_search = retrieval.search

    def tracked_search(*args, **kwargs):
        searches.append(kwargs.get("purpose"))
        return orig_search(*args, **kwargs)

    monkeypatch.setattr(retrieval, "search", tracked_search)
    monkeypatch.setattr(db, "commit", lambda: pytest.fail("source retrieval must not commit"))
    query = " ".join(f"synthetictopic{index}" for index in range(300)) + " zirconium"
    sources = knowledge.retrieve_sources(db, ACTOR, [query])
    assert searches == ["assistant"]
    assert [source["document_id"] for source in sources] == [row.id]
    assert knowledge.revalidate_sources(db, ACTOR, sources, fresh=True)
    assert db.query(KnowledgeAuditLog).count() == before


def test_ascii_matches_whole_words_and_invalid_metadata_fails_closed(db):
    document(db, "Silicone", "Silicone specification.")
    assert knowledge.retrieve_sources(db, ACTOR, ["cone"]) == []
    sources = knowledge.retrieve_sources(db, ACTOR, ["silicone"])
    assert not knowledge.revalidate_sources(db, ACTOR, [{**sources[0], "text": "Invented specification."}])
    assert not knowledge.revalidate_sources(db, ACTOR, [{**sources[0], "section_index": -1}])
    assert not knowledge.revalidate_sources(db, ACTOR, [{**sources[0], "source_id": "invented"}])
    assert not knowledge.revalidate_sources(db, ACTOR, [{"document_id": 1}])


def test_r3_item6_assistant_reserves_slot_for_top_redline_companion(db):
    # 7 regular docs + 1 redline companion in the top doc -> 5 regulars + 1 reserved companion = 6 sources
    doc_main, rev_main = document(
        db,
        "R3Slot Main",
        nodes=[
            node("heading", "正常工艺"),
            node("paragraph", "R3AssistSlotToken 正常交付周期与接缝工艺说明。"),
            node("heading", "红线禁止"),
            node("paragraph", "R3AssistSlotToken 严禁承诺 48 小时必达或免退货费。"),
        ],
    )
    db.add(KnowledgeRevisionMeta(revision_id=rev_main.id, knowledge_type="product", is_active=True))
    db.add(KnowledgeSectionMeta(revision_id=rev_main.id, section_index=1, content_hash="r" * 64, audience="redline"))
    for idx in range(6):
        _, r = document(db, f"R3Slot Extra {idx}", f"R3AssistSlotToken 常规产品参考条目 {idx}。")
        db.add(KnowledgeRevisionMeta(revision_id=r.id, knowledge_type="product", is_active=True))

    # Separate topic with 7 regular docs and NO redline companion -> fills all 6 slots with regulars
    for idx in range(7):
        _, r = document(db, f"R3NoRedline {idx}", f"R3NoCompanionToken 常规解答 {idx}。")
        db.add(KnowledgeRevisionMeta(revision_id=r.id, knowledge_type="product", is_active=True))
    db.commit()

    sources = knowledge.retrieve_sources(db, ACTOR, ["R3AssistSlotToken"])
    assert len(sources) == 6
    assert sum(len(s["text"]) for s in sources) <= 8000
    assert not (sources[0]["document_id"] == doc_main.id and sources[0]["section_index"] == 1)
    assert any(s["document_id"] == doc_main.id and s["section_index"] == 1 for s in sources)
    assert sum(1 for s in sources if not (s["document_id"] == doc_main.id and s["section_index"] == 1)) == 5

    no_redline_sources = knowledge.retrieve_sources(db, ACTOR, ["R3NoCompanionToken"])
    assert len(no_redline_sources) == 6
    assert all("R3NoCompanionToken" in s["text"] for s in no_redline_sources)


def test_r4_item4_same_doc_zero_overlap_redline_does_not_take_reserved_slot(db):
    doc_main, rev_main = document(
        db,
        "通用售后手册",
        nodes=[
            node("heading", "常规安装"),
            node("paragraph", "R4ZeroOverlapSlotToken R4UniqueSingleDocToken 常规安装与护理指南。"),
            node("heading", "开票禁令"),
            node("paragraph", "严禁擅自更改正式商业发票币种。"),
        ],
    )
    db.add(KnowledgeRevisionMeta(revision_id=rev_main.id, knowledge_type="product", is_active=True))
    db.add(KnowledgeSectionMeta(revision_id=rev_main.id, section_index=1, content_hash="z" * 64, audience="redline"))
    for idx in range(5):
        _, r = document(db, f"R4Zero Extra {idx}", f"R4ZeroOverlapSlotToken 常规条目 {idx}。")
        db.add(KnowledgeRevisionMeta(revision_id=r.id, knowledge_type="product", is_active=True))
    db.commit()

    # 6 regular hits + 1 same-document zero-overlap redline -> all 6 slots stay regular
    sources = knowledge.retrieve_sources(db, ACTOR, ["R4ZeroOverlapSlotToken"])
    assert len(sources) == 6
    assert not any(s["document_id"] == doc_main.id and s["section_index"] == 1 for s in sources)
    assert all("R4ZeroOverlapSlotToken" in s["text"] for s in sources)

    # When fewer than 6 regular hits match, the same-doc zero-overlap redline still fills an unused slot
    single_doc_sources = knowledge.retrieve_sources(db, ACTOR, ["R4UniqueSingleDocToken"])
    assert len(single_doc_sources) == 2
    assert any(s["document_id"] == doc_main.id and s["section_index"] == 1 for s in single_doc_sources)

