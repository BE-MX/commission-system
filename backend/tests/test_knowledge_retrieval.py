"""Comprehensive tests for KH-2 unified retrieval, concurrency, ACL, dates, and endpoints."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import get_current_user
from app.auth.models import ArkUser
from app.core.database import Base, get_db
from app.knowledge import retrieval, router, sections, service
from app.knowledge.models import (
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
from app.system.models import SysDict

TABLES = [
    ArkUser.__table__,
    SysDict.__table__,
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


def _identity(uid: int, perms: list[str] | None = None, roles: list[str] | None = None) -> dict:
    return {
        "sub": str(uid),
        "username": f"user-{uid}",
        "roles": roles or [],
        "permissions": perms if perms is not None else ["knowledge:read"],
    }


def _heading(level: int, text_str: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text_str}]}


def _para(text_str: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text_str}]}


def _publish(db, admin: dict, lib_id: int, title: str, nodes: list[dict], *, managed: bool = False) -> tuple[KnowledgeDocument, int]:
    doc = service.create_document(db, admin, lib_id, title=title, content={"type": "doc", "content": nodes})
    app_req = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, app_req.id)
    db.refresh(doc)
    return doc, int(doc.published_revision_id)


@pytest.fixture()
def engine_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=TABLES)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    db.add_all([
        ArkUser(id=1, username="admin1", real_name="Admin", password_hash="x", is_active=True),
        ArkUser(id=2, username="reader2", real_name="Reader", password_hash="x", is_active=True),
        ArkUser(id=3, username="outsider3", real_name="Outsider", password_hash="x", is_active=True),
        KnowledgeIndexState(id=1, generation=1),
    ])
    db.commit()
    try:
        yield engine, SessionLocal, db
    finally:
        retrieval.reset_snapshot_cache(db)
        db.close()
        engine.dispose()


def test_retrieval_excludes_deleted_archived_managed_withdrawn_tainted_and_heading_only(engine_session):
    _, _, db = engine_session
    admin = _identity(1, ["knowledge:admin", "knowledge:write", "knowledge:review", "knowledge:read"])
    reader = _identity(2, ["knowledge:read"])

    lib_active = service.create_library(db, admin, name="公司通用库", category="company", visibility="all_readers")
    lib_archived = KnowledgeLibrary(name="已归档库", category="company", visibility="all_readers", status="archived", created_by=1)
    lib_managed = KnowledgeLibrary(name="公告库", category="company", managed_by="announcement", visibility="all_readers", status="active", created_by=1)
    db.add_all([lib_archived, lib_managed])
    db.flush()

    doc_good, _ = _publish(
        db,
        admin,
        lib_active.id,
        "正品发帘说明",
        [_heading(1, "纯标题目录节"), _heading(2, "标准规格"), _para("Genuine Remy 发帘每条100g。")],
    )
    doc_withdrawn, rev_wd = _publish(db, admin, lib_active.id, "撤回说明书", [_heading(2, "旧条款"), _para("Genuine Remy 旧退货条款。")])
    db.add(KnowledgeRevisionFlag(revision_id=rev_wd, flag="withdrawn", reason="撤回", created_by=1))

    doc_tainted, rev_td = _publish(db, admin, lib_active.id, "污染说明书", [_heading(2, "错误参数"), _para("Genuine Remy 污染温度300度。")])
    db.add(KnowledgeRevisionFlag(revision_id=rev_td, flag="tainted", reason="错误", created_by=1))

    doc_draft = service.create_document(db, admin, lib_active.id, title="草稿说明书", content={"type": "doc", "content": [_para("Genuine Remy 草稿。")]})
    assert doc_draft.published_revision_id is None

    doc_deleted, _ = _publish(db, admin, lib_active.id, "已删除", [_para("Genuine Remy 删除内容。")])
    service.delete_node(db, admin, doc_deleted.id)

    # Seed published doc in archived & managed libs directly
    for lib_bad in (lib_archived, lib_managed):
        d_bad = KnowledgeDocument(library_id=lib_bad.id, title=f"{lib_bad.name}文档", status="published", created_by=1)
        db.add(d_bad)
        db.flush()
        r_bad = KnowledgeRevision(
            document_id=d_bad.id,
            version_no=1,
            title=d_bad.title,
            content_json={"type": "doc", "content": [_para("Genuine Remy 隐藏渠道。")]},
            content_text="Genuine Remy 隐藏渠道。",
            created_by=1,
        )
        db.add(r_bad)
        db.flush()
        d_bad.published_revision_id = r_bad.id
        sections.rebuild_revision_sections(db, d_bad, r_bad)
    sections.bump_generation(db)
    db.commit()

    hits = retrieval.search(db, reader, "Genuine Remy", limit=10)
    assert [(h["document_id"], h["section_index"]) for h in hits] == [(doc_good.id, 1)]
    assert hits[0]["heading_path"] == ["纯标题目录节", "标准规格"]


def test_section_level_dates_and_beijing_midnight_non_utc8_host(engine_session, monkeypatch):
    _, _, db = engine_session
    admin = _identity(1, ["knowledge:admin", "knowledge:write", "knowledge:review", "knowledge:read"])
    reader = _identity(2, ["knowledge:read"])
    lib = service.create_library(db, admin, name="节日排期", category="company", visibility="all_readers")

    doc, rev_id = _publish(
        db,
        admin,
        lib.id,
        "春节交期通知",
        [
            _heading(2, "常态交期"),
            _para("常态交期7天发货。"),
            _heading(2, "临时春节档期"),
            _para("临时春节档期暂停发货3天。"),
        ],
    )
    # Section 0 has no date limit; Section 1 valid ONLY on 2026-02-01..2026-02-10 Beijing time
    db.add(
        KnowledgeSectionMeta(
            revision_id=rev_id,
            section_index=1,
            content_hash="x" * 64,
            audience="customer_request",
            valid_from=date(2026, 2, 1),
            valid_until=date(2026, 2, 10),
        )
    )
    db.commit()

    # Simulate host clock in UTC-5 (New York): 2026-01-31 11:00 EST -> 2026-02-01 00:00 Beijing (+8)
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 1, 31))
    before = retrieval.search(db, reader, "临时春节档期 常态交期", limit=5)
    assert [(r["document_id"], r["section_index"]) for r in before] == [(doc.id, 0)]

    # Beijing midnight flips to 2026-02-01 -> section 1 becomes live without any background cron
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 2, 1))
    active = retrieval.search(db, reader, "临时春节档期 常态交期", limit=5)
    assert {r["section_index"] for r in active} == {0, 1}

    # Beijing 2026-02-11 00:00 -> only temporary section expires; base section remains active
    monkeypatch.setattr(retrieval, "beijing_today", lambda: date(2026, 2, 11))
    after = retrieval.search(db, reader, "临时春节档期 常态交期", limit=5)
    assert [(r["document_id"], r["section_index"]) for r in after] == [(doc.id, 0)]


def test_code_tokens_idf_glossary_expansion_and_redline_companions(engine_session):
    _, _, db = engine_session
    admin = _identity(1, ["knowledge:admin", "knowledge:write", "knowledge:review", "knowledge:read"])
    reader = _identity(2, ["knowledge:read"])
    db.add_all([
        SysDict(type="whatsapp_glossary_product", code="g1", label="发套=头套=wig", is_active=True),
        SysDict(type="knowledge_stopword", code="s1", label="请问", is_active=True),
    ])
    lib = service.create_library(db, admin, name="产品口径", category="company", visibility="all_readers")

    doc_colors, rev_c = _publish(
        db,
        admin,
        lib.id,
        "色号头套说明",
        [
            _heading(2, "浅色头套工艺"),
            _para("现货支持 #1、#1B 与 T1B/613 蕾丝头套，长度 20\"。"),
            _heading(2, "染色红线要求"),
            _para("红线规定：T1B/613 禁止客户二次强漂。"),
        ],
    )
    db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == rev_c).update(
        {"knowledge_type": "product_spec"}, synchronize_session=False
    )
    db.add(KnowledgeSectionMeta(revision_id=rev_c, section_index=1, content_hash="c" * 64, audience="redline"))

    doc_other, rev_o = _publish(
        db,
        admin,
        lib.id,
        "同类红线文档",
        [_heading(2, "通用头套宣传红线"), _para("红线：不得对头套承诺五年不掉色。")],
    )
    db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == rev_o).update(
        {"knowledge_type": "product_spec"}, synchronize_session=False
    )
    db.add(KnowledgeSectionMeta(revision_id=rev_o, section_index=0, content_hash="o" * 64, audience="redline"))

    # Add filler docs containing generic word "现货" to verify IDF suppresses generic word vs "#1B"
    for idx in range(5):
        _publish(db, admin, lib.id, f"常规现货清单{idx}", [_para("常规现货清单仅供内部查询。")])

    hits = retrieval.search(db, reader, "请问 T1B/613 发套 现货", limit=4)
    # Redline companions from same document + same knowledge_type are pinned on top without consuming limit slots
    assert sum(1 for h in hits if not h["is_redline_companion"]) <= 4
    assert any(h["document_id"] == doc_colors.id and h["section_index"] == 0 and not h["is_redline_companion"] for h in hits)
    assert any(h["document_id"] == doc_colors.id and h["section_index"] == 1 and h["is_redline_companion"] for h in hits)
    assert any(h["document_id"] == doc_other.id and h["is_redline_companion"] for h in hits)
    first_normal_idx = next(idx for idx, h in enumerate(hits) if not h["is_redline_companion"])
    assert all(h["is_redline_companion"] for h in hits[:first_normal_idx])

    # Small limit (limit=1) keeps the real top hit and adds matching companions on top
    top_only = retrieval.search(db, reader, "请问 T1B/613 发套 现货", limit=1)
    assert sum(1 for h in top_only if not h["is_redline_companion"]) == 1
    assert any(h["document_id"] == doc_colors.id and h["section_index"] == 0 and not h["is_redline_companion"] for h in top_only)
    assert any(h["is_redline_companion"] for h in top_only)

    exact_num = retrieval.search(db, reader, "#1", limit=3)
    assert exact_num[0]["document_id"] == doc_colors.id


def test_concurrent_rebuild_builds_once_snapshot_miss_fallback_and_pure_read(engine_session, monkeypatch):
    _, SessionLocal, db = engine_session
    admin = _identity(1, ["knowledge:admin", "knowledge:write", "knowledge:review", "knowledge:read"])
    lib = service.create_library(db, admin, name="并发库", category="company", visibility="all_readers")
    doc, rev_id = _publish(db, admin, lib.id, "并发文档", [_heading(2, "Q"), _para("Concurrent BM25 token alpha.")])
    retrieval.reset_snapshot_cache(db)

    build_calls = 0
    real_build = retrieval._build_snapshot
    entered = threading.Event()
    proceed = threading.Event()

    def wrapped_build(sess, uid, gen):
        nonlocal build_calls
        build_calls += 1
        entered.set()
        proceed.wait(timeout=2.0)
        return real_build(sess, uid, gen)

    monkeypatch.setattr(retrieval, "_build_snapshot", wrapped_build)
    monkeypatch.setattr(db, "commit", lambda: pytest.fail("retrieval.search must never commit"))

    def worker():
        with SessionLocal() as s:
            return retrieval.search(s, _identity(2), "alpha")

    with ThreadPoolExecutor(max_workers=4) as pool:
        f1 = pool.submit(worker)
        assert entered.wait(timeout=2.0)
        f2 = pool.submit(worker)
        f3 = pool.submit(worker)
        proceed.set()
        r1, r2, r3 = f1.result(), f2.result(), f3.result()

    assert build_calls == 1
    assert retrieval.snapshot_build_count(db) == 1
    assert r1 and r2 and r3 and r1[0]["document_id"] == doc.id

    # Snapshot-miss fallback: insert section out-of-band WITHOUT bumping generation
    fallback_sec = KnowledgeSection(
        library_id=lib.id,
        document_id=doc.id,
        revision_id=rev_id,
        section_index=99,
        chunk_no=0,
        heading_path=["补读段"],
        title="补读段",
        body_text="OutOfBandFallbackToken 特殊补读测试",
        section_text="补读段\nOutOfBandFallbackToken 特殊补读测试",
        content_hash="f" * 64,
        is_heading_only=False,
    )
    db.add(fallback_sec)
    db.flush()
    miss_hits = retrieval.search(db, _identity(2), "OutOfBandFallbackToken")
    assert len(miss_hits) == 1 and miss_hits[0]["section_index"] == 99


def test_section_endpoint_returns_409_when_revision_superseded(engine_session):
    _, SessionLocal, db = engine_session
    admin = _identity(1, ["knowledge:admin", "knowledge:write", "knowledge:review", "knowledge:read"])
    lib = service.create_library(db, admin, name="接口库", category="company", visibility="all_readers")
    doc, rev1 = _publish(db, admin, lib.id, "标准", [_heading(2, "第一段"), _para("旧版本文本。")])
    service.save_document(db, admin, doc.id, title="标准", content={"type": "doc", "content": [_heading(2, "第一段"), _para("新版本文本。")]})
    app2 = service.submit_document(db, admin, doc.id)
    service.approve_request(db, admin, app2.id)
    db.refresh(doc)
    rev2 = doc.published_revision_id

    app = FastAPI()
    app.include_router(router.router, prefix="/api/knowledge")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: _identity(2)
    client = TestClient(app)

    stale = client.get(f"/api/knowledge/documents/{doc.id}/sections/0", params={"revision_id": rev1})
    assert stale.status_code == 409
    assert "revision_superseded" in stale.text

    fresh = client.get(f"/api/knowledge/documents/{doc.id}/sections/0", params={"revision_id": rev2})
    assert fresh.status_code == 200
    assert fresh.json()["data"]["body_text"] == "新版本文本。"
    client.close()
