"""Bounded, actor-scoped published knowledge for the chat assistant.

No chat text is audited or persisted here. The caller supplies a live identity
and owns the transaction, including locks held by final source revalidation.
"""

from sqlalchemy.orm import lazyload

from app.auth.models import ArkUser
from app.core.time import beijing_today
from app.knowledge import access, retrieval, service
from app.knowledge.models import (
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeLibraryMember,
    KnowledgeRevision,
    KnowledgeRevisionFlag,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
)
from app.knowledge.reply_sources import content_hash, sections


MAX_SOURCES = 6
MAX_TEXT_CHARS = 8000


def _source_id(document_id: int, revision_id: int, section_index: int) -> str:
    return f"knowledge:{document_id}:{revision_id}:{section_index}"


def retrieve_sources(db, actor: dict, queries: list[str]) -> list[dict]:
    """Return at most six complete readable published sections / 8000 chars.

    Uses a single unified retrieval pass instead of multi-round SQL LIKE loops.
    Pure-read: never audits or commits.
    """
    if not access.has_platform(actor, "knowledge:read"):
        return []
    combined_query = "\n".join(q for q in queries if (q or "").strip()).strip()
    if not combined_query:
        return []
    hits = retrieval.search(
        db,
        actor,
        combined_query,
        limit=24,
        purpose="assistant",
        include_section_text=True,
    )
    selected: list[dict] = []
    seen_sources: set[tuple[int, int, int]] = set()
    chars = 0
    regular_hits = [item for item in hits if not item.get("is_redline_companion")]
    companion_hits = [item for item in hits if item.get("is_redline_companion")]
    for item in [*regular_hits, *companion_hits]:
        text = item.get("section_text") or ""
        if not text.strip() or len(text) > MAX_TEXT_CHARS:
            continue
        key = (item["document_id"], item["revision_id"], item["section_index"])
        if key in seen_sources:
            continue
        seen_sources.add(key)
        if len(selected) >= MAX_SOURCES:
            break
        if chars + len(text) <= MAX_TEXT_CHARS:
            selected.append(
                {
                    "source_id": _source_id(item["document_id"], item["revision_id"], item["section_index"]),
                    "document_id": item["document_id"],
                    "revision_id": item["revision_id"],
                    "library_id": item["library_id"],
                    "title": item["title"],
                    "version_no": item["version_no"],
                    "section_index": item["section_index"],
                    "content_hash": item["content_hash"],
                    "text": text,
                }
            )
            chars += len(text)
    return selected


def _current_read(db, model, *filters):
    # MySQL REPEATABLE READ needs locking reads, not merely expire()/refresh().
    return db.query(model).options(lazyload("*")).populate_existing().filter(*filters).with_for_update().first()


def _refresh_sources(db, actor: dict, sources: list[dict]) -> bool:
    today = beijing_today()
    user = _current_read(db, ArkUser, ArkUser.id == access.user_id(actor))
    if user is None or not user.is_active or user.deleted_at is not None:
        return False
    for library_id in sorted({source["library_id"] for source in sources}):
        library = _current_read(db, KnowledgeLibrary, KnowledgeLibrary.id == library_id)
        if (
            library is None
            or library.deleted_at is not None
            or library.status != "active"
            or library.managed_by is not None
        ):
            return False
        if not access.is_super_admin(actor):
            member = _current_read(
                db, KnowledgeLibraryMember,
                KnowledgeLibraryMember.library_id == library_id,
                KnowledgeLibraryMember.user_id == access.user_id(actor),
            )
            can_all_readers = (
                library.category == "company"
                and library.visibility == "all_readers"
                and access.has_platform(actor, "knowledge:read")
            )
            if (member is None or member.role not in access.CAPABILITIES["read"]) and not can_all_readers:
                return False
    for source in sorted(sources, key=lambda item: (item["document_id"], item["revision_id"])):
        document = _current_read(db, KnowledgeDocument, KnowledgeDocument.id == source["document_id"])
        if (document is None or document.deleted_at is not None
                or document.node_type != "document"
                or document.library_id != source["library_id"]
                or document.published_revision_id != source["revision_id"]):
            return False
        revision = _current_read(db, KnowledgeRevision, KnowledgeRevision.id == source["revision_id"])
        if revision is None or revision.document_id != document.id:
            return False
        flagged = db.query(KnowledgeRevisionFlag.id).filter(
            KnowledgeRevisionFlag.revision_id == revision.id,
            KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
        ).first()
        if flagged is not None:
            return False
        rev_meta = db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id == revision.id
        ).first()
        if rev_meta is not None:
            if (rev_meta.valid_from is not None and rev_meta.valid_from > today) or (
                rev_meta.valid_until is not None and rev_meta.valid_until < today
            ):
                return False
        sec_meta = db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id == revision.id,
            KnowledgeSectionMeta.section_index == source["section_index"],
        ).first()
        if sec_meta is not None:
            if (sec_meta.valid_from is not None and sec_meta.valid_from > today) or (
                sec_meta.valid_until is not None and sec_meta.valid_until < today
            ):
                return False
    return True


def revalidate_sources(db, actor: dict, sources: list[dict], fresh: bool = False) -> bool:
    """Check metadata-only sources against current ACL, revision and section hash.

    ``fresh`` locks current authority/resource rows and leaves the caller's
    transaction open. Actor roles and permission codes must already be live.
    """
    if not sources:
        return True
    if not access.has_platform(actor, "knowledge:read"):
        return False
    required = ("document_id", "revision_id", "library_id", "section_index", "content_hash")
    if any(not isinstance(source, dict) or any(key not in source for key in required)
           or any(type(source[key]) is not int or source[key] <= 0
                  for key in ("document_id", "revision_id", "library_id"))
           or type(source["section_index"]) is not int or source["section_index"] < 0
           for source in sources):
        return False
    if fresh and not _refresh_sources(db, actor, sources):
        return False
    today = beijing_today()
    documents = {}
    for source in sources:
        document_id = source["document_id"]
        if document_id not in documents:
            try:
                documents[document_id] = service.get_published_document(db, actor, document_id)
            except (service.ForbiddenError, service.NotFoundError):
                return False
        document = documents[document_id]
        index = source["section_index"]
        if document["revision_id"] != source["revision_id"] or document["library_id"] != source["library_id"]:
            return False
        flagged = db.query(KnowledgeRevisionFlag.id).filter(
            KnowledgeRevisionFlag.revision_id == document["revision_id"],
            KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
        ).first()
        if flagged is not None:
            return False
        rev_meta = db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id == document["revision_id"]
        ).first()
        if rev_meta is not None and (
            (rev_meta.valid_from is not None and rev_meta.valid_from > today)
            or (rev_meta.valid_until is not None and rev_meta.valid_until < today)
        ):
            return False
        sec_meta = db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id == document["revision_id"],
            KnowledgeSectionMeta.section_index == index,
        ).first()
        if sec_meta is not None and (
            (sec_meta.valid_from is not None and sec_meta.valid_from > today)
            or (sec_meta.valid_until is not None and sec_meta.valid_until < today)
        ):
            return False

        sec_row = db.query(KnowledgeSection).filter(
            KnowledgeSection.revision_id == document["revision_id"],
            KnowledgeSection.section_index == index,
            KnowledgeSection.chunk_no == 0,
        ).first()
        if sec_row is not None:
            sec_text = sec_row.section_text
            sec_hash = sec_row.content_hash
        else:
            parts = sections(document["content_json"])
            if index >= len(parts):
                return False
            sec_text = parts[index]
            sec_hash = content_hash(sec_text)
        if sec_hash != source["content_hash"]:
            return False
        if any(key in source and source[key] != document[key] for key in ("title", "version_no")):
            return False
        if "text" in source and source["text"] != sec_text:
            return False
        if "source_id" in source and source["source_id"] != _source_id(document_id, document["revision_id"], index):
            return False
    return True
