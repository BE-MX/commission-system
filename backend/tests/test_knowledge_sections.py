"""Tests for KH-1 boundary-compatible section splitter, index maintenance, and backfill."""

import json
from pathlib import Path
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT_BACKEND = Path(__file__).resolve().parents[1]
ROOT_REPO = Path(__file__).resolve().parents[2]
if str(ROOT_BACKEND) not in sys.path:
    sys.path.insert(0, str(ROOT_BACKEND))

from app.ai.models import AiCallLog, AiPreset, AiProvider  # noqa: E402
from app.auth.models import ArkUser  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.knowledge import content as knowledge_content  # noqa: E402
from app.knowledge import reply_sources, sections, service  # noqa: E402
from app.knowledge.models import (  # noqa: E402
    KnowledgeAiJob,
    KnowledgeAiJobSource,
    KnowledgeAiProfile,
    KnowledgeAiProfileLog,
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
from app.system import service as system_service  # noqa: E402
from app.system.models import SysDict  # noqa: E402
from app.system.schemas import DictItemCreate, DictItemUpdate  # noqa: E402
from scripts import backfill_knowledge_sections  # noqa: E402

TABLES = [
    ArkUser.__table__,
    SysDict.__table__,
    AiProvider.__table__,
    AiPreset.__table__,
    AiCallLog.__table__,
    KnowledgeLibrary.__table__,
    KnowledgeLibraryMember.__table__,
    KnowledgeDocument.__table__,
    KnowledgeRevision.__table__,
    KnowledgeAsset.__table__,
    KnowledgeRevisionAsset.__table__,
    KnowledgeAiProfile.__table__,
    KnowledgeAiProfileLog.__table__,
    KnowledgeAiProfileSource.__table__,
    KnowledgeAiProfileTarget.__table__,
    KnowledgeAiJob.__table__,
    KnowledgeAiJobSource.__table__,
    KnowledgeApprovalRequest.__table__,
    KnowledgeAuditLog.__table__,
    KnowledgeSection.__table__,
    KnowledgeIndexState.__table__,
    KnowledgeRevisionMeta.__table__,
    KnowledgeSectionMeta.__table__,
    KnowledgeDisclosure.__table__,
    KnowledgeRevisionFlag.__table__,
]


def _identity(uid: int = 1) -> dict:
    return {
        "sub": str(uid),
        "username": f"user-{uid}",
        "roles": [],
        "permissions": ["knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin"],
    }


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=TABLES)
    session = sessionmaker(bind=engine)()
    session.add(ArkUser(id=1, username="admin1", real_name="Admin 1", password_hash="x", is_active=True))
    session.add(ArkUser(id=2, username="member2", real_name="Member 2", password_hash="x", is_active=True))
    session.add(KnowledgeIndexState(id=1, generation=1))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _heading(level: int, text: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text}]}


def _paragraph(text: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _bullet_list(*items: str) -> dict:
    return {
        "type": "bulletList",
        "content": [{"type": "listItem", "content": [_paragraph(item)]} for item in items],
    }


def _table(rows: list[list[str]]) -> dict:
    return {
        "type": "table",
        "content": [
            {
                "type": "tableRow",
                "content": [
                    {
                        "type": "tableHeader" if r_idx == 0 else "tableCell",
                        "content": [_paragraph(cell)],
                    }
                    for cell in row
                ],
            }
            for r_idx, row in enumerate(rows)
        ],
    }


def test_21_whatsapp_reply_bindings_section_equivalence_fixture():
    profile_path = ROOT_REPO / "config" / "whatsapp-reply-phase12.json"
    bindings = reply_sources.parse_bindings(json.loads(profile_path.read_text(encoding="utf-8")))
    assert len(bindings) == 21

    max_idx_by_doc: dict[int, int] = {}
    bound_indices_by_doc: dict[int, set[int]] = {}
    for binding in bindings:
        max_idx_by_doc[binding.document_id] = max(max_idx_by_doc.get(binding.document_id, 0), binding.section_index)
        bound_indices_by_doc.setdefault(binding.document_id, set()).add(binding.section_index)

    # Verify across all 5 bound documents (341, 343, 350, 351, 398) and all 21 bindings
    assert sorted(max_idx_by_doc.keys()) == [341, 343, 350, 351, 398]
    checked_bindings = 0

    for doc_id, max_idx in max_idx_by_doc.items():
        nodes: list[dict] = []
        bound_set = bound_indices_by_doc[doc_id]
        for idx in range(max_idx + 1):
            if idx == 0 and doc_id == 343:
                # Leading preamble before any heading (matches doc 343 index 0 pattern)
                nodes.append(_paragraph(f"Doc {doc_id} preamble section 0 text."))
                continue
            if idx not in bound_set:
                # Unbound gap slot: mix pure heading-only containers and unbound body sections
                nodes.append(_heading(1 if idx % 3 == 0 else 2, f"Doc {doc_id} Group {idx}"))
                if idx % 2 == 1:
                    nodes.append(_paragraph(f"Unbound detail {doc_id}-{idx}"))
                continue
            nodes.append(_heading(2, f"Doc {doc_id} Bound Heading {idx}"))
            nodes.append(_paragraph(f"Bound core fact for doc {doc_id} sec {idx}."))
            if idx % 2 == 0:
                nodes.append(_bullet_list(f"Condition A {idx}", f"Condition B {idx}"))
            else:
                nodes.append(_table([["Spec", "Value"], [f"Item-{idx}", f"{100 + idx}g"]]))

        doc_json = knowledge_content.validate_content({"type": "doc", "content": nodes})
        legacy = reply_sources.sections(doc_json)
        sliced = sections.slice_document_sections(doc_json)
        base_chunks = [item for item in sliced if item.chunk_no == 0]

        assert len(base_chunks) == len(legacy) == max_idx + 1
        for sec_idx in bound_set:
            legacy_text = legacy[sec_idx]
            legacy_hash = reply_sources.content_hash(legacy_text)
            row = base_chunks[sec_idx]
            assert row.section_index == sec_idx
            assert row.section_text == legacy_text
            assert row.content_hash == legacy_hash
            checked_bindings += 1

    assert checked_bindings == 21


def test_heading_path_and_heading_only_markers():
    doc_json = knowledge_content.validate_content(
        {
            "type": "doc",
            "content": [
                _heading(1, "产品手册"),
                _heading(2, "基础色号"),
                _paragraph("#1B 为自然黑。"),
                _heading(3, "渐变色"),
                _paragraph("T1B/613 为黑金渐变。"),
                _heading(2, "售后条款"),
                _paragraph("7天内提交视频。"),
            ],
        }
    )
    sliced = sections.slice_document_sections(doc_json)
    base = [s for s in sliced if s.chunk_no == 0]
    assert len(base) == 4
    assert base[0].section_index == 0
    assert base[0].is_heading_only is True
    assert base[0].heading_path == ["产品手册"]

    assert base[1].section_index == 1
    assert base[1].is_heading_only is False
    assert base[1].heading_path == ["产品手册", "基础色号"]

    assert base[2].section_index == 2
    assert base[2].heading_path == ["产品手册", "基础色号", "渐变色"]

    assert base[3].section_index == 3
    assert base[3].heading_path == ["产品手册", "售后条款"]


def test_overlong_section_chunks_without_splitting_tables_or_lists():
    long_p1 = "第一段详细规范说明：" + ("标准流程条款。" * 75)  # ~600+ chars
    table_rows = [[f"单元格R{r}C0", f"参数R{r}C1_" + ("X" * 35)] for r in range(25)]  # >1300 chars table
    long_list = _bullet_list(*[f"列表条款-{i}：" + ("内容" * 30) for i in range(12)])
    doc_json = knowledge_content.validate_content(
        {
            "type": "doc",
            "content": [
                _heading(2, "超长规范段落"),
                _paragraph(long_p1),
                _table(table_rows),
                long_list,
            ],
        }
    )
    sliced = sections.slice_document_sections(doc_json)
    assert sliced[0].chunk_no == 0
    assert len(sliced[0].section_text) > sections.MAX_SECTION_CHUNK_CHARS
    sub_chunks = [item for item in sliced if item.chunk_no >= 1]
    assert len(sub_chunks) >= 3
    # Every sub-chunk carries parent section_index and content_hash
    for idx, chunk in enumerate(sub_chunks, start=1):
        assert chunk.section_index == 0
        assert chunk.chunk_no == idx
        assert chunk.content_hash == sliced[0].content_hash
        assert chunk.is_heading_only is False
    # Table rows and list items are kept intact in single chunks, never fragmented across chunks
    combined_chunks = [c.body_text for c in sub_chunks]
    assert any("单元格R0C0" in txt and "单元格R24C0" in txt for txt in combined_chunks)
    assert any("列表条款-0：" in txt and "列表条款-11：" in txt for txt in combined_chunks)


def test_approve_delete_member_and_dict_updates_bump_generation(db):
    actor = _identity(1)
    lib = service.create_library(db, actor, name="规则库", category="company")
    content = {
        "type": "doc",
        "content": [
            _heading(2, "色号"),
            _paragraph("#1 与 #1B 色号说明"),
        ],
    }
    doc = service.create_document(db, actor, lib.id, title="色号规范", content=content)
    rev1_id = doc.draft_revision_id
    approval1 = service.submit_document(db, actor, doc.id)

    gen0 = sections.current_generation(db)
    # Test commit=False preserves caller transaction without calling commit
    service.approve_request(db, actor, approval1.id, remark="outer tx", commit=False)
    gen_pending_tx = sections.current_generation(db)
    assert gen_pending_tx == gen0 + 1
    assert db.query(KnowledgeSection).filter(KnowledgeSection.revision_id == rev1_id).count() == 1
    db.rollback()
    assert sections.current_generation(db) == gen0
    assert db.query(KnowledgeSection).filter(KnowledgeSection.revision_id == rev1_id).count() == 0

    # Real approve with commit=True
    service.approve_request(db, actor, approval1.id, remark="publish", commit=True)
    gen1 = sections.current_generation(db)
    assert gen1 == gen0 + 1
    assert db.query(KnowledgeSection).filter(KnowledgeSection.revision_id == rev1_id).count() == 1

    # Members replacement bumps generation
    service.replace_members(db, actor, lib.id, [{"user_id": 1, "role": "admin"}, {"user_id": 2, "role": "viewer"}])
    gen2 = sections.current_generation(db)
    assert gen2 == gen1 + 1

    # Dict stopword & whatsapp_glossary_* mutations bump generation; unrelated dicts do not
    sw = system_service.create_item(db, DictItemCreate(type="knowledge_stopword", code="sw1", label="请问"))
    gen3 = sections.current_generation(db)
    assert gen3 == gen2 + 1

    system_service.create_item(db, DictItemCreate(type="unrelated_dict", code="u1", label="无关"))
    assert sections.current_generation(db) == gen3

    gl = system_service.create_item(db, DictItemCreate(type="whatsapp_glossary_product", code="g1", label="发套=头套"))
    gen4 = sections.current_generation(db)
    assert gen4 == gen3 + 1

    system_service.update_item(db, gl.id, DictItemUpdate(label="发套=假发=wig"))
    gen5 = sections.current_generation(db)
    assert gen5 == gen4 + 1

    system_service.delete_item(db, sw.id)
    gen6 = sections.current_generation(db)
    assert gen6 == gen5 + 1

    # Soft delete node and library bump generation
    service.delete_node(db, actor, doc.id)
    gen7 = sections.current_generation(db)
    assert gen7 == gen6 + 1

    service.delete_library(db, actor, lib.id)
    assert sections.current_generation(db) == gen7 + 1


def test_backfill_knowledge_sections_handles_history_and_dry_run(db):
    actor = _identity(1)
    lib = service.create_library(db, actor, name="回填库", category="company")
    c1 = {"type": "doc", "content": [_heading(2, "V1"), _paragraph("V1 content")]}
    doc = service.create_document(db, actor, lib.id, title="历史文档", content=c1)
    rev1_id = doc.draft_revision_id
    a1 = service.submit_document(db, actor, doc.id)
    service.approve_request(db, actor, a1.id)

    c2 = {"type": "doc", "content": [_heading(2, "V2"), _paragraph("V2 content"), _heading(2, "V2B"), _paragraph("More")]}
    rev2 = service.save_document(db, actor, doc.id, title="历史文档V2", content=c2)
    a2 = service.submit_document(db, actor, doc.id)
    service.approve_request(db, actor, a2.id)

    # Simulate pre-KH-1 DB state where historical approved revisions have 0 section rows
    db.query(KnowledgeSection).delete(synchronize_session=False)
    db.commit()
    gen_before = sections.current_generation(db)

    dry = backfill_knowledge_sections.backfill_sections(db, dry_run=True)
    db.rollback()
    assert dry["target_revisions"] == 2
    assert dry["processed_revisions"] == 2
    assert dry["sections_written"] == 3
    assert db.query(KnowledgeSection).count() == 0
    assert sections.current_generation(db) == gen_before

    real = backfill_knowledge_sections.backfill_sections(db, dry_run=False)
    db.commit()
    assert real["processed_revisions"] == 2
    assert real["sections_written"] == 3
    assert sections.current_generation(db) == gen_before + 1
    assert db.query(KnowledgeSection).filter(KnowledgeSection.revision_id == rev1_id).count() == 1
    assert db.query(KnowledgeSection).filter(KnowledgeSection.revision_id == rev2.id).count() == 2

    # Second run skips existing rows cleanly
    second = backfill_knowledge_sections.backfill_sections(db, dry_run=False)
    db.commit()
    assert second["processed_revisions"] == 0
    assert second["skipped_revisions"] == 2
