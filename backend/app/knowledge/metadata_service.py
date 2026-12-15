"""Revision and section metadata freeze, fork, and inheritance service (KH-5 / KH-7)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.core.time import beijing_now, to_beijing_naive
from app.knowledge import access, sections
from app.knowledge.models import (
    KnowledgeApprovalRequest,
    KnowledgeDocument,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
    KnowledgeSectionMeta,
)

AUDIENCES = frozenset({"internal", "customer_request", "redline"})
AUTHORITY_LEVELS = frozenset({"policy", "sop", "experience", "standard"})


def _section_heading_key(heading_path: list[str] | None) -> tuple[str, ...] | None:
    if not heading_path:
        return None
    cleaned = tuple(str(item).strip() for item in heading_path if str(item).strip())
    return cleaned or None


def _base_section_slices(content_json: dict | None) -> list[sections.SectionSlice]:
    return [
        item for item in sections.slice_document_sections(content_json or {})
        if item.chunk_no == 0
    ]


def inherit_metadata_on_new_revision(
    db,
    base_revision_id: int | None,
    new_revision: KnowledgeRevision,
) -> None:
    """Copy revision metadata and inherit section metadata onto a newly saved draft."""
    if not base_revision_id or base_revision_id == new_revision.id:
        return
    base_rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == base_revision_id).first()
    if base_rev is None:
        return

    base_rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == base_rev.id
    ).first()
    now = beijing_now()
    if base_rev_meta is not None:
        db.add(
            KnowledgeRevisionMeta(
                revision_id=new_revision.id,
                knowledge_type=base_rev_meta.knowledge_type,
                unit_kind=base_rev_meta.unit_kind,
                applicability=base_rev_meta.applicability,
                authority_level=base_rev_meta.authority_level,
                is_active=False,
                source_occurred_at=base_rev_meta.source_occurred_at,
                review_due_at=base_rev_meta.review_due_at,
                valid_from=base_rev_meta.valid_from,
                valid_until=base_rev_meta.valid_until,
                owner_user_id=base_rev_meta.owner_user_id,
                created_at=now,
                updated_at=now,
            )
        )

    base_sec_metas = db.query(KnowledgeSectionMeta).filter(
        KnowledgeSectionMeta.revision_id == base_rev.id
    ).order_by(KnowledgeSectionMeta.section_index.asc()).all()
    if not base_sec_metas:
        db.flush()
        return

    base_slices = {item.section_index: item for item in _base_section_slices(base_rev.content_json)}
    by_hash: dict[str, list[KnowledgeSectionMeta]] = {}
    by_heading: dict[tuple[str, ...], list[KnowledgeSectionMeta]] = {}

    for meta in base_sec_metas:
        sl = base_slices.get(meta.section_index)
        eff_hash = sl.content_hash if sl is not None else meta.content_hash
        by_hash.setdefault(eff_hash, []).append(meta)
        hkey = _section_heading_key(sl.heading_path if sl is not None else None)
        if hkey is not None:
            by_heading.setdefault(hkey, []).append(meta)

    new_slices = _base_section_slices(new_revision.content_json)
    for new_sl in new_slices:
        matched_meta: KnowledgeSectionMeta | None = None
        hash_changed = False

        hash_candidates = by_hash.get(new_sl.content_hash, [])
        if len(hash_candidates) == 1:
            matched_meta = hash_candidates[0]
            hash_changed = False
        elif len(hash_candidates) > 1:
            # Disambiguate repeated hashes using heading_path before falling back
            hkey = _section_heading_key(new_sl.heading_path)
            for cand in hash_candidates:
                cand_sl = base_slices.get(cand.section_index)
                if _section_heading_key(cand_sl.heading_path if cand_sl else None) == hkey:
                    matched_meta = cand
                    hash_changed = False
                    break
            if matched_meta is None:
                matched_meta = hash_candidates[0]
                hash_changed = False
        else:
            hkey = _section_heading_key(new_sl.heading_path)
            heading_candidates = by_heading.get(hkey, []) if hkey is not None else []
            if heading_candidates:
                matched_meta = heading_candidates[0]
                hash_changed = True

        if matched_meta is None:
            continue

        db.add(
            KnowledgeSectionMeta(
                revision_id=new_revision.id,
                section_index=new_sl.section_index,
                content_hash=new_sl.content_hash,
                audience=matched_meta.audience,
                aliases=list(matched_meta.aliases or []) if matched_meta.aliases is not None else None,
                en_text=matched_meta.en_text,
                is_en_verified=False if hash_changed else bool(matched_meta.is_en_verified),
                valid_from=matched_meta.valid_from,
                valid_until=matched_meta.valid_until,
                applicability=matched_meta.applicability,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()


def activate_revision_meta(
    db,
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
    approved_at: datetime,
) -> None:
    """Activate target revision metadata within approve/withdraw transaction."""
    doc_rev_ids = [
        row[0]
        for row in db.query(KnowledgeRevision.id).filter(
            KnowledgeRevision.document_id == document.id
        ).all()
    ]
    if doc_rev_ids:
        db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id.in_(doc_rev_ids)
        ).update({KnowledgeRevisionMeta.is_active: False}, synchronize_session=False)

    now = beijing_now()
    meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == revision.id
    ).first()
    if meta is None:
        db.add(
            KnowledgeRevisionMeta(
                revision_id=revision.id,
                knowledge_type="general",
                unit_kind="rule",
                authority_level="standard",
                is_active=True,
                source_occurred_at=approved_at,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        meta.is_active = True
        if meta.source_occurred_at is None:
            meta.source_occurred_at = approved_at
        meta.updated_at = now
    db.flush()


def get_revision_meta(db, identity: dict, revision_id: int) -> dict[str, Any]:
    from app.knowledge import service

    service._require_platform(identity, "knowledge:write")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if not revision:
        raise service.NotFoundError("knowledge revision not found")
    document = service._document(db, identity, revision.document_id, "write")

    rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == revision.id
    ).first()
    sec_metas = {
        row.section_index: row
        for row in db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id == revision.id
        ).all()
    }
    base_slices = _base_section_slices(revision.content_json)
    return {
        "revision_id": revision.id,
        "document_id": document.id,
        "version_no": revision.version_no,
        "is_published": document.published_revision_id == revision.id,
        "knowledge_type": rev_meta.knowledge_type if rev_meta else "general",
        "unit_kind": rev_meta.unit_kind if rev_meta else "rule",
        "applicability": rev_meta.applicability if rev_meta else None,
        "authority_level": rev_meta.authority_level if rev_meta else "standard",
        "is_active": bool(rev_meta.is_active) if rev_meta else False,
        "source_occurred_at": rev_meta.source_occurred_at if rev_meta else None,
        "review_due_at": rev_meta.review_due_at if rev_meta else None,
        "valid_from": rev_meta.valid_from if rev_meta else None,
        "valid_until": rev_meta.valid_until if rev_meta else None,
        "owner_user_id": rev_meta.owner_user_id if rev_meta else None,
        "sections": [
            {
                "section_index": sl.section_index,
                "heading_path": sl.heading_path,
                "title": sl.title,
                "content_hash": sl.content_hash,
                "is_heading_only": sl.is_heading_only,
                "audience": sec_metas[sl.section_index].audience if sl.section_index in sec_metas else "internal",
                "aliases": list(sec_metas[sl.section_index].aliases or []) if sl.section_index in sec_metas else [],
                "en_text": sec_metas[sl.section_index].en_text if sl.section_index in sec_metas else None,
                "is_en_verified": bool(sec_metas[sl.section_index].is_en_verified) if sl.section_index in sec_metas else False,
                "valid_from": sec_metas[sl.section_index].valid_from if sl.section_index in sec_metas else None,
                "valid_until": sec_metas[sl.section_index].valid_until if sl.section_index in sec_metas else None,
                "applicability": sec_metas[sl.section_index].applicability if sl.section_index in sec_metas else None,
            }
            for sl in base_slices
        ],
    }


def _parse_date_opt(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    return date.fromisoformat(str(raw))


def _parse_dt_opt(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    return to_beijing_naive(dt)


def put_revision_meta(
    db,
    identity: dict,
    revision_id: int,
    payload: dict[str, Any],
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """Update revision/section metadata; auto-forks published revisions and returns 409 on pending."""
    from app.knowledge import service

    service._require_platform(identity, "knowledge:write")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if not revision:
        raise service.NotFoundError("knowledge revision not found")
    document = service._document(db, identity, revision.document_id, "write", lock_library=True)
    if document.node_type != "document":
        raise service.ValidationError("folders have no metadata")

    if document.pending_approval_id:
        pending = db.query(KnowledgeApprovalRequest).filter(
            KnowledgeApprovalRequest.id == document.pending_approval_id
        ).first()
        if pending is not None and pending.status == "pending" and pending.revision_id == revision.id:
            raise service.ConflictError("cannot edit metadata of pending approval revision")

    forked = False
    target_rev = revision
    if document.published_revision_id == revision.id:
        target_rev = service._create_revision(
            db,
            identity,
            document,
            revision.title,
            revision.content_json,
            base_revision_id=revision.id,
        )
        forked = True
    elif document.draft_revision_id != revision.id:
        raise service.ConflictError("only active draft or published revision metadata can be edited")

    now = beijing_now()
    rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == target_rev.id
    ).first()
    if rev_meta is None:
        rev_meta = KnowledgeRevisionMeta(
            revision_id=target_rev.id,
            knowledge_type="general",
            unit_kind="rule",
            authority_level="standard",
            is_active=False,
            created_at=now,
            updated_at=now,
        )
        db.add(rev_meta)

    if "knowledge_type" in payload and payload["knowledge_type"] is not None:
        rev_meta.knowledge_type = str(payload["knowledge_type"]).strip() or "general"
    if "unit_kind" in payload and payload["unit_kind"] is not None:
        rev_meta.unit_kind = str(payload["unit_kind"]).strip() or "rule"
    if "applicability" in payload:
        rev_meta.applicability = payload["applicability"]
    if "authority_level" in payload and payload["authority_level"] is not None:
        auth = str(payload["authority_level"]).strip()
        if auth not in AUTHORITY_LEVELS:
            raise service.ValidationError("invalid authority_level")
        rev_meta.authority_level = auth
    if "source_occurred_at" in payload:
        rev_meta.source_occurred_at = _parse_dt_opt(payload["source_occurred_at"])
    if "review_due_at" in payload:
        rev_meta.review_due_at = _parse_dt_opt(payload["review_due_at"])
    if "valid_from" in payload:
        rev_meta.valid_from = _parse_date_opt(payload["valid_from"])
    if "valid_until" in payload:
        rev_meta.valid_until = _parse_date_opt(payload["valid_until"])
    if "owner_user_id" in payload:
        rev_meta.owner_user_id = payload["owner_user_id"]
    rev_meta.updated_at = now

    sec_items = payload.get("sections") or []
    if sec_items:
        slice_by_idx = {sl.section_index: sl for sl in _base_section_slices(target_rev.content_json)}
        existing_sec = {
            row.section_index: row
            for row in db.query(KnowledgeSectionMeta).filter(
                KnowledgeSectionMeta.revision_id == target_rev.id
            ).all()
        }
        for item in sec_items:
            idx = int(item["section_index"])
            if idx not in slice_by_idx:
                raise service.ValidationError(f"section_index {idx} not found in revision")
            sl = slice_by_idx[idx]
            row = existing_sec.get(idx)
            if row is None:
                row = KnowledgeSectionMeta(
                    revision_id=target_rev.id,
                    section_index=idx,
                    content_hash=sl.content_hash,
                    audience="internal",
                    is_en_verified=False,
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
                existing_sec[idx] = row
            row.content_hash = sl.content_hash
            if "audience" in item and item["audience"] is not None:
                aud = str(item["audience"]).strip()
                if aud not in AUDIENCES:
                    raise service.ValidationError("invalid section audience")
                row.audience = aud
            if "aliases" in item:
                row.aliases = list(item["aliases"] or [])
            if "en_text" in item:
                row.en_text = item["en_text"]
            if "is_en_verified" in item and item["is_en_verified"] is not None:
                row.is_en_verified = bool(item["is_en_verified"])
            if "valid_from" in item:
                row.valid_from = _parse_date_opt(item["valid_from"])
            if "valid_until" in item:
                row.valid_until = _parse_date_opt(item["valid_until"])
            if "applicability" in item:
                row.applicability = item["applicability"]
            row.updated_at = now

    service._audit(
        db,
        identity,
        document.library_id,
        "update_revision_meta",
        "revision",
        target_rev.id,
        detail={"forked_from_revision_id": revision.id if forked else None},
    )
    db.commit() if commit else db.flush()
    result = get_revision_meta(db, identity, target_rev.id)
    result["forked"] = forked
    return result
