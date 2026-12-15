"""Knowledge revision lifecycle governance: withdraw, revert, and taint management (KH-6)."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from app.auth.models import ArkUser
from app.core.time import beijing_now
from app.knowledge import access, disclosure_service, metadata_service, sections, service
from app.knowledge.models import (
    KnowledgeApprovalRequest,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeRevision,
    KnowledgeRevisionFlag,
    KnowledgeRevisionMeta,
)


def _clean_reason(reason: str) -> str:
    clean = (reason or "").strip()
    if not clean:
        raise service.ValidationError("reason is required")
    return clean[:512]


def _upsert_flag(
    db,
    revision_id: int,
    *,
    flag: str,
    reason: str,
    actor_id: int,
    now: datetime,
) -> KnowledgeRevisionFlag:
    row = db.query(KnowledgeRevisionFlag).filter(
        KnowledgeRevisionFlag.revision_id == revision_id,
        KnowledgeRevisionFlag.flag == flag,
    ).first()
    if row is None:
        row = KnowledgeRevisionFlag(
            revision_id=revision_id,
            flag=flag,
            reason=reason,
            created_by=actor_id,
            created_at=now,
        )
        db.add(row)
    else:
        row.reason = reason
        row.created_by = actor_id
        row.created_at = now
    db.flush()
    return row


def _cancel_pending_approvals(
    db,
    document: KnowledgeDocument,
    *,
    actor_id: int,
    remark: str,
    now: datetime,
) -> int:
    pending = db.query(KnowledgeApprovalRequest).filter(
        KnowledgeApprovalRequest.document_id == document.id,
        KnowledgeApprovalRequest.status == "pending",
    ).all()
    for approval in pending:
        approval.status = "cancelled"
        approval.pending_slot = None
        approval.reviewed_by = actor_id
        approval.reviewed_at = now
        approval.remark = remark[:512]
    document.pending_approval_id = None
    db.flush()
    return len(pending)


def _deactivate_all_revision_meta(db, document_id: int) -> None:
    doc_rev_ids = [
        row[0]
        for row in db.query(KnowledgeRevision.id).filter(
            KnowledgeRevision.document_id == document_id
        ).all()
    ]
    if doc_rev_ids:
        db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id.in_(doc_rev_ids)
        ).update({KnowledgeRevisionMeta.is_active: False}, synchronize_session=False)
        db.flush()


def _find_fallback_revision(db, document_id: int) -> KnowledgeRevision | None:
    flagged_ids = {
        row[0]
        for row in db.query(KnowledgeRevisionFlag.revision_id)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeRevisionFlag.revision_id)
        .filter(
            KnowledgeRevision.document_id == document_id,
            KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
        )
        .all()
    }
    approved_rows = (
        db.query(KnowledgeApprovalRequest)
        .filter(
            KnowledgeApprovalRequest.document_id == document_id,
            KnowledgeApprovalRequest.status == "approved",
        )
        .order_by(KnowledgeApprovalRequest.reviewed_at.desc(), KnowledgeApprovalRequest.id.desc())
        .all()
    )
    for req in approved_rows:
        if req.revision_id in flagged_ids:
            continue
        rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == req.revision_id).first()
        if rev is not None:
            return rev
    return None


def withdraw_document(
    db,
    identity: dict,
    document_id: int,
    *,
    reason: str,
    commit: bool = True,
) -> dict[str, Any]:
    """Withdraw the active published revision, falling back safely and bumping index generation."""
    service._require_platform(identity, "knowledge:admin")
    clean_reason = _clean_reason(reason)
    document = service._document(db, identity, document_id, "admin", lock_library=True)
    if document.node_type != "document":
        raise service.ValidationError("folders cannot be withdrawn")
    if document.published_revision_id is None:
        raise service.ConflictError("document has no published revision to withdraw")

    now = beijing_now()
    actor_id = access.user_id(identity)
    withdrawn_rev_id = int(document.published_revision_id)

    _upsert_flag(
        db,
        withdrawn_rev_id,
        flag="withdrawn",
        reason=clean_reason,
        actor_id=actor_id,
        now=now,
    )

    source_disclosures = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == document.id,
        KnowledgeDisclosure.revision_id == withdrawn_rev_id,
        KnowledgeDisclosure.status.in_(("active", "needs_review", "returned", "blocked")),
    ).order_by(KnowledgeDisclosure.id.asc()).all()
    retired_sources = [(row, str(row.status)) for row in source_disclosures]

    retired_total = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == document.id,
        KnowledgeDisclosure.status.in_(("active", "needs_review", "blocked", "returned")),
    ).update({KnowledgeDisclosure.status: "retired", KnowledgeDisclosure.updated_at: now}, synchronize_session=False)
    db.flush()

    fallback_rev = _find_fallback_revision(db, document.id)
    if fallback_rev is not None:
        document.published_revision_id = fallback_rev.id
        document.status = "published"
        sections.ensure_revision_sections(db, document, fallback_rev)
        fallback_approval = (
            db.query(KnowledgeApprovalRequest.reviewed_at)
            .filter(
                KnowledgeApprovalRequest.document_id == document.id,
                KnowledgeApprovalRequest.revision_id == fallback_rev.id,
                KnowledgeApprovalRequest.status == "approved",
            )
            .order_by(KnowledgeApprovalRequest.reviewed_at.desc(), KnowledgeApprovalRequest.id.desc())
            .first()
        )
        fallback_approved_at = (
            fallback_approval[0]
            if fallback_approval is not None and fallback_approval[0] is not None
            else (fallback_rev.created_at or now)
        )
        metadata_service.activate_revision_meta(db, document, fallback_rev, fallback_approved_at)
        disclosure_service.restore_disclosures_for_fallback(
            db,
            document,
            fallback_rev,
            retired_sources,
            actor_id=actor_id,
            now=now,
        )
    else:
        document.published_revision_id = None
        document.status = "draft"
        _deactivate_all_revision_meta(db, document.id)

    if retired_total or retired_sources:
        sections.bump_disclosures_version(db)

    cancelled_approvals = _cancel_pending_approvals(
        db,
        document,
        actor_id=actor_id,
        remark=f"document withdrawn: {clean_reason}",
        now=now,
    )

    service._audit(
        db,
        identity,
        document.library_id,
        "withdraw",
        "document",
        document.id,
        withdrawn_rev_id,
        detail={
            "reason": clean_reason,
            "fallback_revision_id": fallback_rev.id if fallback_rev is not None else None,
            "cancelled_approvals": cancelled_approvals,
        },
    )
    gen = sections.bump_generation(db)
    db.commit() if commit else db.flush()
    return {
        "document_id": document.id,
        "status": document.status,
        "withdrawn_revision_id": withdrawn_rev_id,
        "published_revision_id": document.published_revision_id,
        "cancelled_approvals": cancelled_approvals,
        "generation": gen,
    }


def revert_document(
    db,
    identity: dict,
    document_id: int,
    *,
    revision_id: int,
    commit: bool = True,
) -> dict[str, Any]:
    """Copy a clean historical revision into a new draft revision for normal approval."""
    service._require_platform(identity, "knowledge:admin")
    document = service._document(db, identity, document_id, "admin", lock_library=True)
    if document.node_type != "document":
        raise service.ValidationError("folders cannot be reverted")

    target_rev = db.query(KnowledgeRevision).filter(
        KnowledgeRevision.id == revision_id,
        KnowledgeRevision.document_id == document.id,
    ).first()
    if target_rev is None:
        raise service.NotFoundError("target revision not found")

    tainted = db.query(KnowledgeRevisionFlag).filter(
        KnowledgeRevisionFlag.revision_id == target_rev.id,
        KnowledgeRevisionFlag.flag == "tainted",
    ).first()
    if tainted is not None:
        raise service.ConflictError("cannot revert to a tainted revision")

    new_rev = service._create_revision(
        db,
        identity,
        document,
        target_rev.title,
        deepcopy(target_rev.content_json),
        base_revision_id=target_rev.id,
    )
    if document.published_revision_id is None and document.pending_approval_id is None:
        document.status = "draft"

    service._audit(
        db,
        identity,
        document.library_id,
        "revert",
        "document",
        document.id,
        new_rev.id,
        detail={"source_revision_id": target_rev.id, "source_version_no": target_rev.version_no},
    )
    db.commit() if commit else db.flush()
    db.refresh(new_rev)
    return {
        "document_id": document.id,
        "draft_revision_id": new_rev.id,
        "version_no": new_rev.version_no,
        "source_revision_id": target_rev.id,
        "status": document.status,
    }


def _revision_with_admin_doc(db, identity: dict, revision_id: int, *, lock_library: bool = False) -> tuple[KnowledgeRevision, KnowledgeDocument]:
    rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if rev is None:
        raise service.NotFoundError("knowledge revision not found")
    doc = service._document(db, identity, rev.document_id, "admin", lock_library=lock_library)
    return rev, doc


def flag_revision_tainted(
    db,
    identity: dict,
    revision_id: int,
    *,
    reason: str,
    commit: bool = True,
) -> dict[str, Any]:
    service._require_platform(identity, "knowledge:admin")
    clean_reason = _clean_reason(reason)
    rev, doc = _revision_with_admin_doc(db, identity, revision_id, lock_library=True)
    now = beijing_now()
    actor_id = access.user_id(identity)
    row = _upsert_flag(
        db,
        rev.id,
        flag="tainted",
        reason=clean_reason,
        actor_id=actor_id,
        now=now,
    )
    service._audit(
        db,
        identity,
        doc.library_id,
        "taint_revision",
        "revision",
        rev.id,
        rev.id,
        detail={"reason": clean_reason, "document_id": doc.id},
    )
    if db.query(KnowledgeDisclosure.id).filter(KnowledgeDisclosure.revision_id == rev.id).first() is not None:
        sections.bump_disclosures_version(db)
    gen = sections.bump_generation(db)
    db.commit() if commit else db.flush()
    return {
        "id": row.id,
        "revision_id": rev.id,
        "document_id": doc.id,
        "flag": row.flag,
        "reason": row.reason,
        "generation": gen,
    }


def unflag_revision_tainted(
    db,
    identity: dict,
    revision_id: int,
    *,
    commit: bool = True,
) -> dict[str, Any]:
    service._require_platform(identity, "knowledge:admin")
    rev, doc = _revision_with_admin_doc(db, identity, revision_id, lock_library=True)
    deleted = db.query(KnowledgeRevisionFlag).filter(
        KnowledgeRevisionFlag.revision_id == rev.id,
        KnowledgeRevisionFlag.flag == "tainted",
    ).delete(synchronize_session=False)
    service._audit(
        db,
        identity,
        doc.library_id,
        "untaint_revision",
        "revision",
        rev.id,
        rev.id,
        detail={"removed": deleted > 0, "document_id": doc.id},
    )
    if db.query(KnowledgeDisclosure.id).filter(KnowledgeDisclosure.revision_id == rev.id).first() is not None:
        sections.bump_disclosures_version(db)
    gen = sections.bump_generation(db)
    db.commit() if commit else db.flush()
    return {
        "revision_id": rev.id,
        "document_id": doc.id,
        "removed": deleted > 0,
        "generation": gen,
    }


def list_revision_flags(
    db,
    identity: dict,
    *,
    document_id: int | None = None,
    flag: str | None = None,
) -> list[dict[str, Any]]:
    service._require_platform(identity, "knowledge:admin")
    query = (
        db.query(
            KnowledgeRevisionFlag,
            KnowledgeRevision,
            KnowledgeDocument,
            KnowledgeLibrary,
            ArkUser.username,
            ArkUser.real_name,
        )
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeRevisionFlag.revision_id)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeRevision.document_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .outerjoin(ArkUser, ArkUser.id == KnowledgeRevisionFlag.created_by)
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeLibrary.deleted_at.is_(None),
        )
    )
    if document_id is not None:
        query = query.filter(KnowledgeDocument.id == document_id)
    if flag:
        query = query.filter(KnowledgeRevisionFlag.flag == flag)
    rows = query.order_by(KnowledgeRevisionFlag.created_at.desc(), KnowledgeRevisionFlag.id.desc()).all()

    out: list[dict[str, Any]] = []
    for flag_row, rev, doc, lib, username, real_name in rows:
        if not access.can(db, identity, lib.id, "admin"):
            continue
        out.append({
            "id": flag_row.id,
            "revision_id": rev.id,
            "document_id": doc.id,
            "document_title": doc.title,
            "library_id": lib.id,
            "library_name": lib.name,
            "version_no": rev.version_no,
            "flag": flag_row.flag,
            "reason": flag_row.reason or "",
            "created_by": flag_row.created_by,
            "created_by_name": real_name or username or f"#{flag_row.created_by}",
            "created_at": flag_row.created_at.isoformat() if flag_row.created_at else None,
        })
    return out


def list_document_revisions(db, identity: dict, document_id: int) -> list[dict[str, Any]]:
    service._require_platform(identity, "knowledge:admin")
    document = service._document(db, identity, document_id, "admin")
    if document.node_type != "document":
        return []
    revs = db.query(KnowledgeRevision).filter(
        KnowledgeRevision.document_id == document.id
    ).order_by(KnowledgeRevision.version_no.desc(), KnowledgeRevision.id.desc()).all()
    rev_ids = [r.id for r in revs]
    if not rev_ids:
        return []

    flag_rows = db.query(KnowledgeRevisionFlag).filter(
        KnowledgeRevisionFlag.revision_id.in_(rev_ids)
    ).all()
    flags_by_rev: dict[int, list[dict[str, Any]]] = {}
    for row in flag_rows:
        flags_by_rev.setdefault(row.revision_id, []).append({
            "id": row.id,
            "flag": row.flag,
            "reason": row.reason or "",
            "created_at": row.created_at.isoformat() if row.created_at else None,
        })

    approved_rev_ids = {
        row[0]
        for row in db.query(KnowledgeApprovalRequest.revision_id)
        .filter(
            KnowledgeApprovalRequest.document_id == document.id,
            KnowledgeApprovalRequest.status == "approved",
        )
        .all()
    }
    return [
        {
            "revision_id": rev.id,
            "document_id": document.id,
            "version_no": rev.version_no,
            "title": rev.title,
            "created_by": rev.created_by,
            "created_at": rev.created_at.isoformat() if rev.created_at else None,
            "is_published": document.published_revision_id == rev.id,
            "is_draft": document.draft_revision_id == rev.id,
            "was_approved": rev.id in approved_rev_ids,
            "flags": flags_by_rev.get(rev.id, []),
        }
        for rev in revs
    ]
