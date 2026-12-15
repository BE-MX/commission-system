"""Customer-facing knowledge disclosure service — single source of truth (KH-5)."""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
from typing import Any

from app.core.time import beijing_now
from app.knowledge import access, sections
from app.knowledge.models import (
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeRevision,
    KnowledgeSection,
    KnowledgeSectionMeta,
)

DISCLOSURE_PERMISSION = "knowledge_disclosure:review"
REPO_ROOT = Path(__file__).resolve().parents[3]


def has_disclosure_review(identity: dict) -> bool:
    if access.is_super_admin(identity):
        return True
    return DISCLOSURE_PERMISSION in set(identity.get("permissions", []))


def require_disclosure_review(identity: dict) -> None:
    if not has_disclosure_review(identity):
        from app.knowledge import service

        raise service.ForbiddenError(f"missing permission: {DISCLOSURE_PERMISSION}")


def _parse_date_opt(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    return date.fromisoformat(str(raw))


def _section_map(db, document: KnowledgeDocument, revision: KnowledgeRevision) -> dict[int, KnowledgeSection]:
    rows = sections.ensure_revision_sections(db, document, revision)
    return {row.section_index: row for row in rows if row.chunk_no == 0}


def import_disclosures_from_profile(
    db,
    identity: dict,
    bindings_data: list[dict[str, Any]] | None = None,
    *,
    profile_path: Path | str | None = None,
    commit: bool = True,
) -> dict[str, int]:
    """Import WHATSAPP_REPLY_SOURCE_PROFILE entries by content_hash lookup."""
    require_disclosure_review(identity)
    actor_id = access.user_id(identity)
    if bindings_data is None:
        target_path = Path(profile_path) if profile_path else (REPO_ROOT / "config" / "whatsapp-reply-phase12.json")
        bindings_data = json.loads(target_path.read_text(encoding="utf-8"))

    now = beijing_now()
    stats = {"total": 0, "active": 0, "needs_review": 0, "blocked": 0}

    for entry in bindings_data:
        stats["total"] += 1
        doc_id = int(entry["document_id"])
        legacy_rev_id = int(entry["revision_id"])
        legacy_sec_idx = int(entry["section_index"])
        target_hash = str(entry["content_hash"])
        purpose = str(entry.get("purpose") or "public_fact")
        is_mandatory = bool(entry.get("mandatory", False))
        is_shareable = bool(entry.get("shareable_text", False))
        has_price_auth = bool(entry.get("has_price_authority", False))
        aliases = list(entry.get("aliases") or [])
        applicability = str(entry.get("applicability") or "")[:240]
        valid_until = _parse_date_opt(entry.get("valid_until"))
        policy_version = str(entry.get("policy_version") or "phase12")[:64]

        doc = db.query(KnowledgeDocument).filter(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.deleted_at.is_(None),
        ).first()
        resolved_rev_id = legacy_rev_id
        resolved_sec_idx = legacy_sec_idx
        status = "needs_review"

        if doc is not None and doc.published_revision_id is not None:
            resolved_rev_id = doc.published_revision_id
            pub_rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == resolved_rev_id).first()
            if pub_rev is not None:
                sec_rows = sections.ensure_revision_sections(db, doc, pub_rev)
                matches = [
                    s for s in sec_rows
                    if s.chunk_no == 0 and s.content_hash == target_hash
                ]
                if len(matches) == 1:
                    resolved_sec_idx = matches[0].section_index
                    status = "blocked" if purpose == "blocked" else "active"
                else:
                    status = "needs_review"
        else:
            # Verify legacy_rev_id exists before inserting FK row; if missing, skip safely
            if db.query(KnowledgeDocument.id).filter(KnowledgeDocument.id == doc_id).first() is None:
                continue
            if db.query(KnowledgeRevision.id).filter(KnowledgeRevision.id == resolved_rev_id).first() is None:
                continue

        stats[status if status in stats else "needs_review"] += 1
        row = KnowledgeDisclosure(
            document_id=doc_id,
            revision_id=resolved_rev_id,
            section_index=resolved_sec_idx,
            content_hash=target_hash,
            purpose=purpose,
            is_mandatory=is_mandatory,
            is_shareable=is_shareable,
            has_price_authority=has_price_auth,
            aliases=aliases,
            applicability=applicability,
            valid_until=valid_until,
            policy_version=policy_version,
            status=status,
            approved_by=actor_id if status == "active" else None,
            approved_at=now if status == "active" else None,
            created_by=actor_id,
            created_at=now,
            updated_at=now,
        )
        db.add(row)

    db.flush()
    sections.bump_generation(db)
    if commit:
        db.commit()
    return stats


def _compute_publish_plan(
    db,
    document: KnowledgeDocument,
    new_revision: KnowledgeRevision,
    prev_revision_id: int | None,
) -> list[dict[str, Any]]:
    """Build deterministic disclosure inheritance & new customer_request plan for preview or apply."""
    new_secs = _section_map(db, document, new_revision)
    hash_to_secs: dict[str, list[KnowledgeSection]] = {}
    for sl in new_secs.values():
        hash_to_secs.setdefault(sl.content_hash, []).append(sl)

    sec_metas = {
        m.section_index: m
        for m in db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id == new_revision.id
        ).all()
    }

    plan: list[dict[str, Any]] = []
    covered_sec_indices: set[int] = set()

    prior_disclosures: list[KnowledgeDisclosure] = []
    if prev_revision_id:
        prior_disclosures = db.query(KnowledgeDisclosure).filter(
            KnowledgeDisclosure.document_id == document.id,
            KnowledgeDisclosure.revision_id == prev_revision_id,
            KnowledgeDisclosure.status.in_(("active", "needs_review", "blocked")),
        ).order_by(KnowledgeDisclosure.id.asc()).all()

    matched_items: dict[int, dict[str, Any]] = {}
    unmatched_olds: list[KnowledgeDisclosure] = []

    # Pass 1: exact unique content_hash matches claim their new section_index first
    for old in prior_disclosures:
        matches = hash_to_secs.get(old.content_hash, [])
        if len(matches) == 1:
            target_sec = matches[0]
            covered_sec_indices.add(target_sec.section_index)
            next_status = "blocked" if old.status == "blocked" else ("active" if old.status == "active" else "needs_review")
            matched_items[old.id] = {
                "kind": "inherited_unchanged",
                "old_disclosure": old,
                "section": target_sec,
                "section_index": target_sec.section_index,
                "content_hash": target_sec.content_hash,
                "next_status": next_status,
                "needs_attention": next_status != "active",
            }
        else:
            unmatched_olds.append(old)

    # Pass 2: changed/ambiguous disclosures fall back to same section_index if unclaimed, else next uncovered section
    for old in unmatched_olds:
        fallback_sec = None
        if old.section_index in new_secs and old.section_index not in covered_sec_indices:
            fallback_sec = new_secs[old.section_index]
        else:
            uncovered = [sec for idx, sec in sorted(new_secs.items()) if idx not in covered_sec_indices and not sec.is_heading_only]
            if uncovered:
                fallback_sec = uncovered[0]
            elif old.section_index in new_secs:
                fallback_sec = new_secs[old.section_index]
        if fallback_sec is not None:
            covered_sec_indices.add(fallback_sec.section_index)
        sec_hash = fallback_sec.content_hash if fallback_sec is not None else old.content_hash
        sec_idx = fallback_sec.section_index if fallback_sec is not None else old.section_index
        matched_items[old.id] = {
            "kind": "mandatory_recheck" if old.is_mandatory else "content_changed",
            "old_disclosure": old,
            "section": fallback_sec,
            "section_index": sec_idx,
            "content_hash": sec_hash,
            "next_status": "blocked" if old.status == "blocked" else "needs_review",
            "needs_attention": old.status != "blocked",
        }

    for old in prior_disclosures:
        plan.append(matched_items[old.id])

    for sec_idx, meta in sorted(sec_metas.items()):
        if meta.audience != "customer_request" or sec_idx in covered_sec_indices:
            continue
        sec_obj = new_secs.get(sec_idx)
        if sec_obj is None or sec_obj.is_heading_only:
            continue
        plan.append({
            "kind": "new_customer_request",
            "old_disclosure": None,
            "section": sec_obj,
            "section_index": sec_idx,
            "content_hash": sec_obj.content_hash,
            "section_meta": meta,
            "next_status": "needs_review",
            "needs_attention": True,
        })

    return plan


def preview_approval_disclosures(
    db,
    document: KnowledgeDocument,
    candidate_revision: KnowledgeRevision,
) -> list[dict[str, Any]]:
    plan = _compute_publish_plan(db, document, candidate_revision, document.published_revision_id)
    out: list[dict[str, Any]] = []
    for item in plan:
        old: KnowledgeDisclosure | None = item["old_disclosure"]
        sec_obj: KnowledgeSection | None = item["section"]
        meta: KnowledgeSectionMeta | None = item.get("section_meta")
        if not item["needs_attention"] and old is None:
            continue
        out.append({
            "section_index": item["section_index"],
            "title": sec_obj.title if sec_obj is not None else f"第 {item['section_index']} 段",
            "snippet": (sec_obj.body_text or sec_obj.section_text)[:240] if sec_obj is not None else "",
            "content_hash": item["content_hash"],
            "change_kind": item["kind"],
            "previous_status": old.status if old is not None else None,
            "next_status": item["next_status"],
            "is_mandatory": bool(old.is_mandatory) if old is not None else False,
            "is_shareable": bool(old.is_shareable) if old is not None else False,
            "has_price_authority": bool(old.has_price_authority) if old is not None else False,
            "aliases": list(old.aliases or []) if old is not None else (list(meta.aliases or []) if meta else []),
            "purpose": old.purpose if old is not None else "public_fact",
        })
    return out


def inherit_on_publish(
    db,
    document: KnowledgeDocument,
    new_revision: KnowledgeRevision,
    *,
    prev_revision_id: int | None,
    actor_id: int,
    can_dual_approve: bool = False,
    approve_disclosures: bool = False,
    disclosure_overrides: list[dict[str, Any]] | None = None,
) -> None:
    """Apply disclosure hash inheritance & optional same-screen dual approval on publish."""
    now = beijing_now()
    plan = _compute_publish_plan(db, document, new_revision, prev_revision_id)

    # Retire previous disclosures on this document (non-new revisions)
    db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == document.id,
        KnowledgeDisclosure.revision_id != new_revision.id,
        KnowledgeDisclosure.status.in_(("active", "needs_review", "blocked")),
    ).update({KnowledgeDisclosure.status: "retired", KnowledgeDisclosure.updated_at: now}, synchronize_session=False)

    override_by_sec = {
        int(o["section_index"]): o
        for o in (disclosure_overrides or [])
        if "section_index" in o
    }
    dual = bool(approve_disclosures and can_dual_approve)

    for item in plan:
        old: KnowledgeDisclosure | None = item["old_disclosure"]
        meta: KnowledgeSectionMeta | None = item.get("section_meta")
        sec_idx = item["section_index"]
        ov = override_by_sec.get(sec_idx, {})
        next_status = item["next_status"]
        if dual and next_status == "needs_review" and item["section"] is not None:
            next_status = "active"

        is_shareable = bool(ov.get("is_shareable", old.is_shareable if old is not None else False))
        has_price_auth = bool(ov.get("has_price_authority", old.has_price_authority if old is not None else False))
        aliases = ov.get("aliases")
        if aliases is None:
            aliases = list(old.aliases or []) if old is not None else (list(meta.aliases or []) if meta else [])
        valid_until = _parse_date_opt(ov["valid_until"]) if "valid_until" in ov else (old.valid_until if old is not None else None)
        applicability = str(ov.get("applicability", old.applicability if old is not None else "") or "")[:240]

        approved_by = actor_id if next_status == "active" else None
        approved_at = now if next_status == "active" else None
        if old is not None and next_status == "active" and not dual and item["kind"] == "inherited_unchanged":
            approved_by = old.approved_by or actor_id
            approved_at = old.approved_at or now

        db.add(
            KnowledgeDisclosure(
                document_id=document.id,
                revision_id=new_revision.id,
                section_index=sec_idx,
                content_hash=item["content_hash"],
                purpose=old.purpose if old is not None else "public_fact",
                is_mandatory=bool(old.is_mandatory) if old is not None else False,
                is_shareable=is_shareable,
                has_price_authority=has_price_auth,
                aliases=list(aliases),
                applicability=applicability,
                valid_until=valid_until,
                policy_version=old.policy_version if old is not None else "hub-v1",
                status=next_status,
                approved_by=approved_by,
                approved_at=approved_at,
                inherited_from_id=old.id if old is not None else None,
                created_by=actor_id,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()


def list_disclosures(
    db,
    identity: dict,
    *,
    status_filter: str | None = None,
    document_id: int | None = None,
) -> list[dict[str, Any]]:
    require_disclosure_review(identity)
    query = (
        db.query(KnowledgeDisclosure, KnowledgeDocument, KnowledgeLibrary, KnowledgeRevision)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeDisclosure.document_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeDisclosure.revision_id)
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeLibrary.deleted_at.is_(None),
        )
    )
    if status_filter:
        query = query.filter(KnowledgeDisclosure.status == status_filter)
    if document_id is not None:
        query = query.filter(KnowledgeDisclosure.document_id == document_id)

    rows = query.order_by(
        KnowledgeDisclosure.is_mandatory.desc(),
        KnowledgeDisclosure.updated_at.desc(),
        KnowledgeDisclosure.id.desc(),
    ).all()

    rev_sec_pairs = [(d.revision_id, d.section_index) for d, _, _, _ in rows]
    sections_map: dict[tuple[int, int], KnowledgeSection] = {}
    meta_map: dict[tuple[int, int], KnowledgeSectionMeta] = {}
    if rev_sec_pairs:
        rev_ids = sorted({r for r, _ in rev_sec_pairs})
        for s in db.query(KnowledgeSection).filter(
            KnowledgeSection.revision_id.in_(rev_ids),
            KnowledgeSection.chunk_no == 0,
        ).all():
            sections_map[(s.revision_id, s.section_index)] = s
        for m in db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id.in_(rev_ids)
        ).all():
            meta_map[(m.revision_id, m.section_index)] = m

    items: list[dict[str, Any]] = []
    for disc, doc, lib, rev in rows:
        sec_obj = sections_map.get((disc.revision_id, disc.section_index))
        sec_meta = meta_map.get((disc.revision_id, disc.section_index))
        items.append({
            "id": disc.id,
            "document_id": disc.document_id,
            "document_title": rev.title or doc.title,
            "library_id": lib.id,
            "library_name": lib.name,
            "revision_id": disc.revision_id,
            "version_no": rev.version_no,
            "section_index": disc.section_index,
            "section_title": sec_obj.title if sec_obj is not None else "",
            "section_text": sec_obj.section_text if sec_obj is not None else "",
            "body_text": sec_obj.body_text if sec_obj is not None else "",
            "content_hash": disc.content_hash,
            "audience": sec_meta.audience if sec_meta is not None else "internal",
            "en_text": sec_meta.en_text if sec_meta is not None else None,
            "is_en_verified": bool(sec_meta.is_en_verified) if sec_meta is not None else False,
            "purpose": disc.purpose,
            "is_mandatory": bool(disc.is_mandatory),
            "is_shareable": bool(disc.is_shareable),
            "has_price_authority": bool(disc.has_price_authority),
            "aliases": list(disc.aliases or []),
            "applicability": disc.applicability or "",
            "valid_until": disc.valid_until.isoformat() if disc.valid_until else None,
            "policy_version": disc.policy_version,
            "status": disc.status,
            "approved_by": disc.approved_by,
            "approved_at": disc.approved_at.isoformat() if disc.approved_at else None,
            "return_note": disc.return_note,
            "inherited_from_id": disc.inherited_from_id,
            "updated_at": disc.updated_at.isoformat() if disc.updated_at else None,
        })
    return items


def _disclosure_for_update(db, disclosure_id: int) -> KnowledgeDisclosure:
    from app.knowledge import service

    row = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.id == disclosure_id
    ).with_for_update().first()
    if row is None:
        raise service.NotFoundError("knowledge disclosure not found")
    return row


def approve_disclosure(
    db,
    identity: dict,
    disclosure_id: int,
    *,
    is_shareable: bool = False,
    has_price_authority: bool = False,
    aliases: list[str] | None = None,
    valid_until: date | str | None = None,
    applicability: str | None = None,
) -> dict[str, Any]:
    from app.knowledge import service

    require_disclosure_review(identity)
    row = _disclosure_for_update(db, disclosure_id)
    doc = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.id == row.document_id,
        KnowledgeDocument.deleted_at.is_(None),
    ).first()
    if doc is None:
        raise service.NotFoundError("knowledge document not found")

    now = beijing_now()
    row.is_shareable = bool(is_shareable)
    row.has_price_authority = bool(has_price_authority)
    if aliases is not None:
        row.aliases = [str(a).strip() for a in aliases if str(a).strip()][:20]
    row.valid_until = _parse_date_opt(valid_until)
    if applicability is not None:
        row.applicability = applicability.strip()[:240]
    if row.purpose == "blocked":
        row.purpose = "public_fact"
    row.status = "active"
    row.approved_by = access.user_id(identity)
    row.approved_at = now
    row.return_note = None
    row.updated_at = now

    service._audit(
        db,
        identity,
        doc.library_id,
        "approve_disclosure",
        "disclosure",
        row.id,
        row.revision_id,
        detail={
            "is_shareable": row.is_shareable,
            "has_price_authority": row.has_price_authority,
        },
    )
    sections.bump_generation(db)
    db.commit()
    return {
        "id": row.id,
        "document_id": row.document_id,
        "revision_id": row.revision_id,
        "section_index": row.section_index,
        "status": row.status,
        "is_shareable": bool(row.is_shareable),
        "has_price_authority": bool(row.has_price_authority),
        "aliases": list(row.aliases or []),
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
        "applicability": row.applicability or "",
        "approved_by": row.approved_by,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
    }


def return_disclosure(
    db,
    identity: dict,
    disclosure_id: int,
    *,
    return_note: str,
) -> dict[str, Any]:
    from app.knowledge import service

    require_disclosure_review(identity)
    clean_note = (return_note or "").strip()
    if not clean_note:
        raise service.ValidationError("return_note is required")
    row = _disclosure_for_update(db, disclosure_id)
    doc = db.query(KnowledgeDocument).filter(KnowledgeDocument.id == row.document_id).first()
    now = beijing_now()
    row.status = "returned"
    row.return_note = clean_note[:512]
    row.updated_at = now
    if doc is not None:
        service._audit(
            db,
            identity,
            doc.library_id,
            "return_disclosure",
            "disclosure",
            row.id,
            row.revision_id,
            detail={"return_note": row.return_note},
        )
    sections.bump_generation(db)
    db.commit()
    return {"id": row.id, "status": row.status, "return_note": row.return_note}


def block_disclosure(
    db,
    identity: dict,
    disclosure_id: int,
    *,
    return_note: str = "",
) -> dict[str, Any]:
    from app.knowledge import service

    require_disclosure_review(identity)
    row = _disclosure_for_update(db, disclosure_id)
    doc = db.query(KnowledgeDocument).filter(KnowledgeDocument.id == row.document_id).first()
    now = beijing_now()
    row.status = "blocked"
    row.purpose = "blocked"
    row.return_note = (return_note or "").strip()[:512] or "blocked by reviewer"
    row.updated_at = now
    if doc is not None:
        service._audit(
            db,
            identity,
            doc.library_id,
            "block_disclosure",
            "disclosure",
            row.id,
            row.revision_id,
            detail={"return_note": row.return_note},
        )
    sections.bump_generation(db)
    db.commit()
    return {"id": row.id, "status": row.status, "return_note": row.return_note}


def restore_disclosures_for_fallback(
    db,
    document: KnowledgeDocument,
    fallback_rev: KnowledgeRevision,
    retired_sources: list[tuple[KnowledgeDisclosure, str]],
    *,
    actor_id: int,
    now: datetime,
) -> None:
    """Restore existing disclosures on fallback revision or fail-closed inherit from withdrawn revision."""
    existing = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == document.id,
        KnowledgeDisclosure.revision_id == fallback_rev.id,
    ).order_by(KnowledgeDisclosure.id.asc()).all()
    if existing:
        for row in existing:
            if row.status == "retired":
                if row.purpose == "blocked":
                    row.status = "blocked"
                elif row.approved_by is not None:
                    row.status = "active"
                else:
                    row.status = "needs_review"
                row.updated_at = now
        db.flush()
        return

    if not retired_sources:
        return

    new_secs = _section_map(db, document, fallback_rev)
    hash_to_secs: dict[str, list[KnowledgeSection]] = {}
    for sec in new_secs.values():
        hash_to_secs.setdefault(sec.content_hash, []).append(sec)

    covered: set[int] = set()
    planned: dict[int, tuple[KnowledgeDisclosure, str, KnowledgeSection | None, int, str, str]] = {}
    unmatched: list[tuple[KnowledgeDisclosure, str]] = []

    for old, old_status in retired_sources:
        matches = hash_to_secs.get(old.content_hash, [])
        if len(matches) == 1:
            sec = matches[0]
            covered.add(sec.section_index)
            if old_status == "blocked" or old.purpose == "blocked":
                next_status = "blocked"
            elif old_status == "active" and old.approved_by is not None:
                next_status = "active"
            else:
                next_status = "needs_review"
            planned[old.id] = (old, old_status, sec, sec.section_index, sec.content_hash, next_status)
        else:
            unmatched.append((old, old_status))

    for old, old_status in unmatched:
        sec = None
        if old.section_index in new_secs and old.section_index not in covered:
            sec = new_secs[old.section_index]
        else:
            uncovered = [s for idx, s in sorted(new_secs.items()) if idx not in covered and not s.is_heading_only]
            if uncovered:
                sec = uncovered[0]
            elif old.section_index in new_secs:
                sec = new_secs[old.section_index]
        if sec is not None:
            covered.add(sec.section_index)
        sec_idx = sec.section_index if sec is not None else old.section_index
        sec_hash = sec.content_hash if sec is not None else old.content_hash
        next_status = "blocked" if (old_status == "blocked" or old.purpose == "blocked") else "needs_review"
        planned[old.id] = (old, old_status, sec, sec_idx, sec_hash, next_status)

    for old, _ in retired_sources:
        old_row, _, _, sec_idx, sec_hash, next_status = planned[old.id]
        db.add(
            KnowledgeDisclosure(
                document_id=document.id,
                revision_id=fallback_rev.id,
                section_index=sec_idx,
                content_hash=sec_hash,
                purpose=old_row.purpose,
                is_mandatory=bool(old_row.is_mandatory),
                is_shareable=bool(old_row.is_shareable),
                has_price_authority=bool(old_row.has_price_authority),
                aliases=list(old_row.aliases or []),
                applicability=old_row.applicability or "",
                valid_until=old_row.valid_until,
                policy_version=old_row.policy_version,
                status=next_status,
                approved_by=old_row.approved_by if next_status == "active" else None,
                approved_at=old_row.approved_at if next_status == "active" else None,
                return_note=old_row.return_note if next_status == "blocked" else None,
                inherited_from_id=old_row.id,
                created_by=actor_id,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()
