"""Pure-read hierarchical knowledge catalog with ACL, liveness, and generation cache (KH-3)."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
import threading
from typing import Any

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.time import beijing_today
from app.knowledge import access, retrieval, sections
from app.knowledge.models import (
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeLibraryMember,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
)

_MAX_CACHE_ENTRIES = 64
_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: OrderedDict[tuple[str, int, str, int, str, str], dict[str, Any]] = OrderedDict()


def reset_catalog_cache() -> None:
    with _CATALOG_LOCK:
        _CATALOG_CACHE.clear()


def _cache_get(key: tuple[str, int, str, int, str, str]) -> dict[str, Any] | None:
    with _CATALOG_LOCK:
        entry = _CATALOG_CACHE.get(key)
        if entry is not None:
            _CATALOG_CACHE.move_to_end(key)
        return entry


def _cache_put(key: tuple[str, int, str, int, str, str], value: dict[str, Any]) -> None:
    with _CATALOG_LOCK:
        _CATALOG_CACHE[key] = value
        _CATALOG_CACHE.move_to_end(key)
        while len(_CATALOG_CACHE) > _MAX_CACHE_ENTRIES:
            _CATALOG_CACHE.popitem(last=False)


def _date_in_range(valid_from: date | None, valid_until: date | None, today: date) -> bool:
    if valid_from is not None and valid_from > today:
        return False
    if valid_until is not None and valid_until < today:
        return False
    return True


def _library_snapshot(db: Session, library: KnowledgeLibrary, *, generation: int, today: date) -> dict[str, Any]:
    key = (
        retrieval._engine_uid(db),
        generation,
        today.isoformat(),
        library.id,
        str(library.name or ""),
        str(library.visibility or ""),
    )
    cached = _cache_get(key)
    if cached is not None:
        return cached

    nodes = (
        db.query(KnowledgeDocument)
        .filter(
            KnowledgeDocument.library_id == library.id,
            KnowledgeDocument.deleted_at.is_(None),
        )
        .order_by(KnowledgeDocument.sort_order.asc(), KnowledgeDocument.id.asc())
        .all()
    )
    folder_nodes = {
        n.id: {"id": n.id, "parent_id": n.parent_id, "node_type": "folder", "title": n.title}
        for n in nodes
        if n.node_type == "folder"
    }

    pub_rows = (
        db.query(
            KnowledgeDocument,
            KnowledgeRevision,
            KnowledgeRevisionMeta,
        )
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeDocument.published_revision_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .outerjoin(KnowledgeRevisionMeta, KnowledgeRevisionMeta.revision_id == KnowledgeRevision.id)
        .filter(
            KnowledgeDocument.library_id == library.id,
            *retrieval.published_document_liveness_clauses(today, include_managed=False),
        )
        .order_by(KnowledgeDocument.sort_order.asc(), KnowledgeDocument.id.asc())
        .all()
    )

    rev_ids = [rev.id for _, rev, _ in pub_rows]
    secs_by_rev: dict[int, list[dict[str, Any]]] = {}
    if rev_ids:
        sec_metas = {
            (m.revision_id, m.section_index): m
            for m in db.query(KnowledgeSectionMeta).filter(
                KnowledgeSectionMeta.revision_id.in_(rev_ids)
            ).all()
        }
        persisted_secs = (
            db.query(KnowledgeSection)
            .filter(KnowledgeSection.revision_id.in_(rev_ids), KnowledgeSection.chunk_no == 0)
            .order_by(KnowledgeSection.revision_id.asc(), KnowledgeSection.section_index.asc())
            .all()
        )
        revs_with_secs = set()
        for sec in persisted_secs:
            revs_with_secs.add(sec.revision_id)
            if sec.is_heading_only:
                continue
            smeta = sec_metas.get((sec.revision_id, sec.section_index))
            if smeta is not None and not _date_in_range(smeta.valid_from, smeta.valid_until, today):
                continue
            heading_parts = [str(p).strip() for p in (sec.heading_path or []) if str(p).strip()]
            secs_by_rev.setdefault(sec.revision_id, []).append({
                "section_index": sec.section_index,
                "heading": " / ".join(heading_parts) if heading_parts else (sec.title or ""),
                "audience": smeta.audience if smeta else "internal",
            })

        for _, rev, _ in pub_rows:
            if rev.id in revs_with_secs:
                continue
            for sl in sections.slice_document_sections(rev.content_json or {}):
                if sl.chunk_no != 0 or sl.is_heading_only:
                    continue
                smeta = sec_metas.get((rev.id, sl.section_index))
                if smeta is not None and not _date_in_range(smeta.valid_from, smeta.valid_until, today):
                    continue
                heading_parts = [str(p).strip() for p in (sl.heading_path or []) if str(p).strip()]
                secs_by_rev.setdefault(rev.id, []).append({
                    "section_index": sl.section_index,
                    "heading": " / ".join(heading_parts) if heading_parts else (sl.title or rev.title),
                    "audience": smeta.audience if smeta else "internal",
                })

    docs = []
    for doc, rev, rev_meta in pub_rows:
        # Use strictly the published revision title so unapproved draft titles never leak.
        docs.append({
            "id": doc.id,
            "parent_id": doc.parent_id,
            "node_type": "document",
            "title": rev.title,
            "revision_id": rev.id,
            "version_no": rev.version_no,
            "knowledge_type": rev_meta.knowledge_type if rev_meta else "general",
            "unit_kind": rev_meta.unit_kind if rev_meta else "rule",
            "authority_level": rev_meta.authority_level if rev_meta else "standard",
            "applicability": rev_meta.applicability if rev_meta else None,
            "sections": secs_by_rev.get(rev.id, []),
        })

    snap = {
        "library": {
            "id": library.id,
            "name": library.name,
            "category": library.category,
            "visibility": library.visibility,
        },
        "folders": folder_nodes,
        "documents": docs,
    }
    _cache_put(key, snap)
    return snap


def _accessible_libraries(
    db: Session,
    identity: dict,
    *,
    library_ids: list[int] | None = None,
    library_category: str | None = None,
) -> list[KnowledgeLibrary]:
    query = db.query(KnowledgeLibrary).filter(
        KnowledgeLibrary.deleted_at.is_(None),
        KnowledgeLibrary.status == "active",
        KnowledgeLibrary.managed_by.is_(None),
    )
    if library_category:
        query = query.filter(KnowledgeLibrary.category == library_category)
    if library_ids is not None:
        clean_ids = [int(x) for x in library_ids if int(x) > 0]
        if not clean_ids:
            return []
        query = query.filter(KnowledgeLibrary.id.in_(clean_ids))
    if not access.is_super_admin(identity):
        uid = access.user_id(identity)
        member_libs = db.query(KnowledgeLibraryMember.library_id).filter(
            KnowledgeLibraryMember.user_id == uid
        )
        query = query.filter(
            or_(
                KnowledgeLibrary.id.in_(member_libs),
                and_(
                    KnowledgeLibrary.category == "company",
                    KnowledgeLibrary.visibility == "all_readers",
                    KnowledgeLibrary.managed_by.is_(None),
                ),
            )
        )
    return query.order_by(KnowledgeLibrary.id.asc()).all()


def list_catalog(
    db: Session,
    identity: dict,
    *,
    library_ids: list[int] | None = None,
    library_category: str | None = None,
    knowledge_types: list[str] | None = None,
    markets: list[str] | None = None,
    include_sections: bool = True,
    max_docs: int = 200,
    cursor: str | None = None,
) -> dict[str, Any]:
    """List ACL-authorized published non-managed knowledge catalog without draft titles or empty folders."""
    from app.knowledge import service

    service._require_platform(identity, "knowledge:read")
    safe_max_docs = max(1, min(int(max_docs or 200), 200))
    req_ktypes = {str(x).strip() for x in (knowledge_types or []) if str(x).strip()}
    req_markets = {str(x).strip() for x in (markets or []) if str(x).strip()}

    cursor_doc_id: int | None = None
    if cursor is not None and str(cursor).strip():
        try:
            cursor_doc_id = int(str(cursor).strip())
        except ValueError as exc:
            raise service.ValidationError("invalid catalog cursor") from exc
        if cursor_doc_id < 0:
            raise service.ValidationError("invalid catalog cursor")

    generation = sections.current_generation(db)
    today = beijing_today()
    libs = _accessible_libraries(
        db,
        identity,
        library_ids=library_ids,
        library_category=library_category,
    )

    type_counts: dict[str, int] = {}
    matching_docs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    lib_snapshots: dict[int, dict[str, Any]] = {}

    for lib in libs:
        snap = _library_snapshot(db, lib, generation=generation, today=today)
        lib_snapshots[lib.id] = snap
        for doc in snap["documents"]:
            if req_ktypes and doc["knowledge_type"] not in req_ktypes:
                continue
            if req_markets and not retrieval._applicability_matches_markets(doc["applicability"], req_markets):
                continue
            ktype = doc["knowledge_type"]
            type_counts[ktype] = type_counts.get(ktype, 0) + 1
            if cursor_doc_id is not None and doc["id"] <= cursor_doc_id:
                continue
            matching_docs.append((snap["library"], doc))

    matching_docs.sort(key=lambda pair: pair[1]["id"])
    truncated = len(matching_docs) > safe_max_docs
    page_docs = matching_docs[:safe_max_docs]
    next_cursor = str(page_docs[-1][1]["id"]) if truncated and page_docs else None

    docs_by_lib: dict[int, list[dict[str, Any]]] = {}
    for lib_meta, doc in page_docs:
        entry = {
            "id": doc["id"],
            "document_id": doc["id"],
            "parent_id": doc["parent_id"],
            "node_type": "document",
            "title": doc["title"],
            "revision_id": doc["revision_id"],
            "version_no": doc["version_no"],
            "knowledge_type": doc["knowledge_type"],
            "unit_kind": doc["unit_kind"],
            "authority_level": doc["authority_level"],
        }
        if include_sections:
            entry["sections"] = doc["sections"]
        docs_by_lib.setdefault(lib_meta["id"], []).append(entry)

    out_libraries: list[dict[str, Any]] = []
    for lib in libs:
        lib_docs = docs_by_lib.get(lib.id)
        if not lib_docs:
            continue
        snap = lib_snapshots[lib.id]
        folders = snap["folders"]
        needed_folder_ids: set[int] = set()
        for doc_entry in lib_docs:
            pid = doc_entry["parent_id"]
            while pid and pid in folders and pid not in needed_folder_ids:
                needed_folder_ids.add(pid)
                pid = folders[pid]["parent_id"]
        nodes = [
            dict(folders[fid])
            for fid in folders
            if fid in needed_folder_ids
        ] + lib_docs
        out_libraries.append({
            **snap["library"],
            "nodes": nodes,
        })

    return {
        "generation": generation,
        "libraries": out_libraries,
        "type_counts": type_counts,
        "truncated": truncated,
        "next_cursor": next_cursor,
        "evidence_refs": [],
    }
