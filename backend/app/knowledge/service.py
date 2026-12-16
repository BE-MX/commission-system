"""Knowledge use cases. HTTP and MCP adapters must both call this module."""

from __future__ import annotations

import copy
from datetime import date
import hashlib
import json
import logging
import math

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.auth.models import ArkUser
from app.core.time import beijing_today
from app.knowledge import access
from app.knowledge.content import ContentValidationError, extract_text, validate_content
from app.knowledge.models import (
    KnowledgeApprovalRequest,
    KnowledgeAuditLog,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeLibraryMember,
    KnowledgeRevision,
    KnowledgeRevisionFlag,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
    bj_now,
)


logger = logging.getLogger("commission.knowledge.service")


class KnowledgeError(Exception):
    status_code = 400


class ValidationError(KnowledgeError):
    status_code = 422


class InvalidMembersError(ValidationError):
    def __init__(self, invalid_user_ids: list[int]):
        super().__init__("knowledge member user is inactive or missing")
        self.invalid_user_ids = sorted(invalid_user_ids)


class ForbiddenError(KnowledgeError):
    status_code = 403


class NotFoundError(KnowledgeError):
    status_code = 404


class ConflictError(KnowledgeError):
    status_code = 409


LIBRARY_CATEGORIES = frozenset({"company", "department", "personal"})


def _require_platform(identity: dict, permission: str) -> None:
    if not access.has_platform(identity, permission):
        raise ForbiddenError(f"missing permission: {permission}")


def _library(db, identity: dict, library_id: int, capability: str = "read", *, for_update: bool = False) -> KnowledgeLibrary:
    query = db.query(KnowledgeLibrary).filter(
        KnowledgeLibrary.id == library_id,
        KnowledgeLibrary.deleted_at.is_(None),
        KnowledgeLibrary.status == "active",
    )
    if for_update:
        query = query.with_for_update()
    row = query.first()
    if not row or not access.can(db, identity, library_id, capability):
        raise NotFoundError("knowledge library not found")
    from app.knowledge.managed import in_scope, _scope
    if _scope.get() and not in_scope(library_id):
        raise NotFoundError("knowledge library not found")
    if capability != "read" and row.managed_by and not in_scope(library_id):
        raise ConflictError("该知识库由公告管理维护，请前往公告管理操作")
    return row


def _document(db, identity: dict, document_id: int, capability: str = "read", *, lock_library: bool = False) -> KnowledgeDocument:
    row = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.id == document_id,
        KnowledgeDocument.deleted_at.is_(None),
    ).first()
    if not row:
        raise NotFoundError("knowledge document not found")
    _library(db, identity, row.library_id, capability, for_update=lock_library)
    if lock_library:
        row = db.query(KnowledgeDocument).populate_existing().filter(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.deleted_at.is_(None),
        ).with_for_update().first()
        if not row:
            raise NotFoundError("knowledge document not found")
    return row


def _audit(db, identity: dict, library_id: int, action: str, object_type: str, object_id=None, revision_id=None, detail=None) -> None:
    db.add(KnowledgeAuditLog(
        library_id=library_id,
        actor_user_id=access.user_id(identity),
        action=action,
        object_type=object_type,
        object_id=object_id,
        revision_id=revision_id,
        detail=detail,
    ))


def _clean_title(title: str) -> str:
    value = title.strip()
    if not value:
        raise ValidationError("title is required")
    return value


def create_library(
    db, identity: dict, *, name: str, category: str, description: str | None = None, visibility: str = "members"
) -> KnowledgeLibrary:
    _require_platform(identity, "knowledge:admin")
    if category not in LIBRARY_CATEGORIES:
        raise ValidationError("invalid knowledge library category")
    if visibility not in {"members", "all_readers"}:
        raise ValidationError("invalid knowledge library visibility")
    if visibility == "all_readers" and category != "company":
        raise ValidationError("all_readers visibility is only allowed for company libraries")
    clean_name = name.strip()
    if not clean_name:
        raise ValidationError("library name is required")
    row = KnowledgeLibrary(
        name=clean_name,
        description=description,
        category=category,
        visibility=visibility,
        created_by=access.user_id(identity),
    )
    db.add(row)
    db.flush()
    db.add(KnowledgeLibraryMember(
        library_id=row.id, user_id=access.user_id(identity), role="admin", created_by=access.user_id(identity)
    ))
    _audit(db, identity, row.id, "create_library", "library", row.id)
    from app.knowledge import sections

    sections.bump_generation(db)
    db.commit()
    db.refresh(row)
    return row


def update_library(
    db,
    identity: dict,
    library_id: int,
    *,
    name: str | None = None,
    description: str | None = None,
    visibility: str | None = None,
) -> KnowledgeLibrary:
    _require_platform(identity, "knowledge:admin")
    row = db.query(KnowledgeLibrary).filter(
        KnowledgeLibrary.id == library_id,
        KnowledgeLibrary.deleted_at.is_(None),
        KnowledgeLibrary.status == "active",
    ).with_for_update().first()
    if not row or not access.can(db, identity, library_id, "admin"):
        raise NotFoundError("knowledge library not found")
    if row.managed_by is not None:
        raise ValidationError("managed libraries cannot change visibility")
    if visibility is not None:
        if visibility not in {"members", "all_readers"}:
            raise ValidationError("invalid knowledge library visibility")
        if visibility == "all_readers" and row.category != "company":
            raise ValidationError("all_readers visibility is only allowed for company libraries")

    old_name = row.name
    old_visibility = row.visibility
    changed = False
    visibility_changed = False
    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise ValidationError("library name is required")
        if clean_name != row.name:
            row.name = clean_name
            changed = True
    if description is not None and description != row.description:
        row.description = description
        changed = True
    if visibility is not None and visibility != row.visibility:
        row.visibility = visibility
        changed = True
        visibility_changed = True

    if not changed:
        return row

    _audit(
        db,
        identity,
        row.id,
        "update_library",
        "library",
        row.id,
        detail={
            "old_name": old_name,
            "new_name": row.name,
            "old_visibility": old_visibility,
            "new_visibility": row.visibility,
            "visibility": row.visibility,
            "visibility_changed": visibility_changed,
        },
    )
    if visibility_changed:
        from app.knowledge import sections

        sections.bump_generation(db)
    db.commit()
    db.refresh(row)
    return row


def list_libraries(db, identity: dict) -> list[dict]:
    _require_platform(identity, "knowledge:read")
    query = db.query(KnowledgeLibrary).filter(
        KnowledgeLibrary.deleted_at.is_(None), KnowledgeLibrary.status == "active"
    )
    if access.is_super_admin(identity):
        rows = [(library, "admin") for library in query.order_by(KnowledgeLibrary.name).all()]
    else:
        uid = access.user_id(identity)
        member_rows = query.join(KnowledgeLibraryMember).filter(
            KnowledgeLibraryMember.user_id == uid
        ).with_entities(KnowledgeLibrary, KnowledgeLibraryMember.role).all()
        by_id: dict[int, tuple[KnowledgeLibrary, str]] = {
            lib.id: (lib, role) for lib, role in member_rows
        }
        public_libs = query.filter(
            KnowledgeLibrary.managed_by.is_(None),
            KnowledgeLibrary.category == "company",
            KnowledgeLibrary.visibility == "all_readers",
        ).all()
        for lib in public_libs:
            by_id.setdefault(lib.id, (lib, "viewer"))
        rows = sorted(by_id.values(), key=lambda item: item[0].name)
    return [
        {
            "id": library.id,
            "name": library.name,
            "description": library.description,
            "category": library.category,
            "visibility": library.visibility,
            "role": role,
            "managed_by": library.managed_by,
        }
        for library, role in rows
    ]


def get_library(db, identity: dict, library_id: int) -> dict:
    _require_platform(identity, "knowledge:read")
    row = _library(db, identity, library_id)
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "category": row.category,
        "visibility": row.visibility,
        "role": access.member_role(db, identity, row.id),
        "managed_by": row.managed_by,
    }


def _active_user_ids(db, user_ids: list[int]) -> set[int]:
    if not user_ids:
        return set()
    rows = db.query(ArkUser.id).filter(
        ArkUser.id.in_(user_ids),
        ArkUser.is_active.is_(True),
        ArkUser.deleted_at.is_(None),
    ).all()
    return {row[0] for row in rows}


def replace_members(db, identity: dict, library_id: int, members: list[dict]) -> list[dict]:
    _require_platform(identity, "knowledge:admin")
    _library(db, identity, library_id, "admin")
    user_ids = [int(item["user_id"]) for item in members]
    if len(user_ids) != len(set(user_ids)):
        raise ValidationError("duplicate knowledge member user")
    invalid_user_ids = sorted(set(user_ids) - _active_user_ids(db, user_ids))
    if invalid_user_ids:
        raise InvalidMembersError(invalid_user_ids)
    normalized: dict[int, str] = {}
    for item in members:
        role = item["role"]
        if role not in access.ROLES:
            raise ValidationError("invalid knowledge role")
        normalized[int(item["user_id"])] = role
    actor_id = access.user_id(identity)
    if not access.is_super_admin(identity):
        normalized[actor_id] = "admin"
    db.query(KnowledgeLibraryMember).filter(KnowledgeLibraryMember.library_id == library_id).delete(synchronize_session=False)
    for member_user_id, role in normalized.items():
        db.add(KnowledgeLibraryMember(
            library_id=library_id, user_id=member_user_id, role=role, created_by=actor_id
        ))
    _audit(db, identity, library_id, "replace_members", "library", library_id, detail={"member_count": len(normalized)})
    from app.knowledge import sections

    sections.bump_generation(db)
    db.commit()
    return [{"user_id": uid, "role": role} for uid, role in sorted(normalized.items())]


def add_member(db, identity: dict, library_id: int, member_user_id: int, role: str = "viewer") -> dict:
    """Atomically grant library membership to an active user without overwriting existing members."""
    _require_platform(identity, "knowledge:admin")
    if role not in access.ROLES:
        raise ValidationError("invalid knowledge role")
    _library(db, identity, library_id, "admin", for_update=True)
    uid = int(member_user_id)
    if uid not in _active_user_ids(db, [uid]):
        raise InvalidMembersError([uid])

    existing = (
        db.query(KnowledgeLibraryMember)
        .filter(
            KnowledgeLibraryMember.library_id == library_id,
            KnowledgeLibraryMember.user_id == uid,
        )
        .first()
    )
    if existing is not None:
        return {"user_id": uid, "role": existing.role, "already_member": True, "added": False}

    actor_id = access.user_id(identity)
    try:
        with db.begin_nested():
            db.add(
                KnowledgeLibraryMember(
                    library_id=library_id,
                    user_id=uid,
                    role=role,
                    created_by=actor_id,
                )
            )
            db.flush()
    except IntegrityError as exc:
        logger.warning("knowledge add_member concurrent insert lib=%s user=%s: %s", library_id, uid, exc)
        print(f"[knowledge.service] add_member concurrent insert lib={library_id} user={uid}: {exc}", flush=True)
        existing = (
            db.query(KnowledgeLibraryMember)
            .filter(
                KnowledgeLibraryMember.library_id == library_id,
                KnowledgeLibraryMember.user_id == uid,
            )
            .first()
        )
        if existing is not None:
            return {"user_id": uid, "role": existing.role, "already_member": True, "added": False}
        raise

    _audit(
        db,
        identity,
        library_id,
        "add_member",
        "library",
        library_id,
        detail={"user_id": uid, "role": role},
    )
    from app.knowledge import sections

    sections.bump_generation(db)
    db.commit()
    return {"user_id": uid, "role": role, "already_member": False, "added": True}


def list_members(db, identity: dict, library_id: int) -> list[dict]:
    _require_platform(identity, "knowledge:admin")
    _library(db, identity, library_id, "admin")
    rows = db.query(
        KnowledgeLibraryMember.user_id,
        ArkUser.username,
        ArkUser.real_name,
        KnowledgeLibraryMember.role,
    ).join(
        ArkUser, ArkUser.id == KnowledgeLibraryMember.user_id
    ).filter(
        KnowledgeLibraryMember.library_id == library_id,
        ArkUser.deleted_at.is_(None),
    ).order_by(ArkUser.username).all()
    return [
        {
            "user_id": row.user_id,
            "username": row.username,
            "real_name": row.real_name,
            "role": row.role,
        }
        for row in rows
    ]


def search_member_candidates(
    db, identity: dict, library_id: int, query: str, limit: int = 20
) -> list[dict]:
    _require_platform(identity, "knowledge:admin")
    _library(db, identity, library_id, "admin")
    rows = db.query(ArkUser.id, ArkUser.username, ArkUser.real_name).filter(
        ArkUser.is_active.is_(True),
        ArkUser.deleted_at.is_(None),
    )
    clean_query = query.strip()
    if clean_query:
        pattern = f"%{clean_query}%"
        rows = rows.filter(or_(ArkUser.username.like(pattern), ArkUser.real_name.like(pattern)))
    safe_limit = max(1, min(limit, 20))
    rows = rows.order_by(ArkUser.username).limit(safe_limit).all()
    return [
        {"user_id": row.id, "username": row.username, "real_name": row.real_name}
        for row in rows
    ]


def _delete_summary(target_id: int, nodes: list[KnowledgeDocument], cancelled_count: int) -> dict:
    return {
        "id": target_id,
        "folder_count": sum(node.node_type == "folder" for node in nodes),
        "document_count": sum(node.node_type == "document" for node in nodes),
        "cancelled_approval_count": cancelled_count,
    }


def _cancel_pending_approvals(db, identity: dict, nodes: list[KnowledgeDocument], now) -> int:
    document_ids = [node.id for node in nodes if node.node_type == "document"]
    if not document_ids:
        return 0
    approvals = db.query(KnowledgeApprovalRequest).filter(
        KnowledgeApprovalRequest.document_id.in_(document_ids),
        KnowledgeApprovalRequest.status == "pending",
    ).all()
    actor_id = access.user_id(identity)
    for approval in approvals:
        approval.status = "cancelled"
        approval.pending_slot = None
        approval.reviewed_by = actor_id
        approval.reviewed_at = now
        approval.remark = "content deleted"
    for node in nodes:
        if node.id in document_ids:
            node.pending_approval_id = None
    return len(approvals)


def _soft_delete_nodes(db, identity: dict, target_id: int, nodes: list[KnowledgeDocument], action: str) -> dict:
    now = bj_now()
    cancelled_count = _cancel_pending_approvals(db, identity, nodes, now)
    for node in nodes:
        node.deleted_at = now
    summary = _delete_summary(target_id, nodes, cancelled_count)
    library_id = nodes[0].library_id
    _audit(db, identity, library_id, action, nodes[0].node_type, target_id, detail={
        key: value for key, value in summary.items() if key != "id"
    })
    return summary


def delete_node(db, identity: dict, document_id: int) -> dict:
    _require_platform(identity, "knowledge:write")
    target = _document(db, identity, document_id, "write", lock_library=True)
    library_nodes = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.library_id == target.library_id,
        KnowledgeDocument.deleted_at.is_(None),
    ).all()
    target_ids = {target.id}
    if target.node_type == "folder":
        while True:
            children = {node.id for node in library_nodes if node.parent_id in target_ids}
            new_ids = children - target_ids
            if not new_ids:
                break
            target_ids.update(new_ids)
    nodes = [target, *(node for node in library_nodes if node.id in target_ids and node.id != target.id)]
    summary = _soft_delete_nodes(db, identity, target.id, nodes, f"delete_{target.node_type}")
    from app.knowledge import sections
    from app.knowledge.models import KnowledgeDisclosure

    doc_ids = [n.id for n in nodes if n.node_type == "document"]
    if doc_ids and db.query(KnowledgeDisclosure.id).filter(KnowledgeDisclosure.document_id.in_(doc_ids)).limit(1).first() is not None:
        sections.bump_disclosures_version(db)
    sections.bump_generation(db)
    db.commit()
    return summary


def delete_library(db, identity: dict, library_id: int) -> dict:
    _require_platform(identity, "knowledge:admin")
    library = _library(db, identity, library_id, "admin", for_update=True)
    nodes = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.library_id == library.id,
        KnowledgeDocument.deleted_at.is_(None),
    ).all()
    now = bj_now()
    cancelled_count = _cancel_pending_approvals(db, identity, nodes, now)
    for node in nodes:
        node.deleted_at = now
    library.deleted_at = now
    from app.knowledge import asset_service

    asset_paths = asset_service.retire_library_assets(db, library.id)
    summary = _delete_summary(library.id, nodes, cancelled_count)
    _audit(db, identity, library.id, "delete_library", "library", library.id, detail={
        key: value for key, value in summary.items() if key != "id"
    })
    from app.knowledge import sections
    from app.knowledge.models import KnowledgeDisclosure

    doc_ids = [n.id for n in nodes if n.node_type == "document"]
    if doc_ids and db.query(KnowledgeDisclosure.id).filter(KnowledgeDisclosure.document_id.in_(doc_ids)).limit(1).first() is not None:
        sections.bump_disclosures_version(db)
    sections.bump_generation(db)
    db.commit()
    for storage_path in asset_paths:
        asset_service.image_service.remove_quietly(storage_path)
    return summary


def _create_revision(
    db,
    identity: dict,
    document: KnowledgeDocument,
    title: str,
    content: dict,
    *,
    base_revision_id: int | None = None,
) -> KnowledgeRevision:
    try:
        validate_content(content)
    except ContentValidationError as exc:
        raise ValidationError(str(exc)) from exc
    source_base_rev_id = base_revision_id or document.draft_revision_id or document.published_revision_id
    last_version = db.query(KnowledgeRevision.version_no).filter(
        KnowledgeRevision.document_id == document.id
    ).order_by(KnowledgeRevision.version_no.desc()).first()
    version_no = (last_version[0] if last_version else 0) + 1
    revision = KnowledgeRevision(
        document_id=document.id,
        version_no=version_no,
        title=_clean_title(title),
        content_json=content,
        content_text=extract_text(content),
        created_by=access.user_id(identity),
    )
    db.add(revision)
    db.flush()
    from app.knowledge.asset_service import attach_revision_assets
    from app.knowledge import metadata_service

    attach_revision_assets(db, identity, document, revision, content)
    document.title = revision.title
    document.draft_revision_id = revision.id
    metadata_service.inherit_metadata_on_new_revision(db, source_base_rev_id, revision)
    return revision


def create_document(db, identity: dict, library_id: int, *, title: str, content: dict, parent_id: int | None = None, commit: bool = True) -> KnowledgeDocument:
    _require_platform(identity, "knowledge:write")
    _library(db, identity, library_id, "write", for_update=True)
    if parent_id:
        parent = _document(db, identity, parent_id, "write")
        if parent.library_id != library_id or parent.node_type != "folder":
            raise ValidationError("parent must be a folder in the same library")
    document = KnowledgeDocument(
        library_id=library_id, parent_id=parent_id, node_type="document", title=_clean_title(title), created_by=access.user_id(identity)
    )
    db.add(document)
    db.flush()
    revision = _create_revision(db, identity, document, title, content)
    _audit(db, identity, library_id, "create_document", "document", document.id, revision.id)
    db.commit() if commit else db.flush()
    db.refresh(document)
    return document


def create_folder(db, identity: dict, library_id: int, *, title: str, parent_id: int | None = None, commit: bool = True) -> KnowledgeDocument:
    _require_platform(identity, "knowledge:write")
    _library(db, identity, library_id, "write", for_update=True)
    if parent_id:
        parent = _document(db, identity, parent_id, "write")
        if parent.library_id != library_id or parent.node_type != "folder":
            raise ValidationError("parent must be a folder in the same library")
    folder = KnowledgeDocument(
        library_id=library_id, parent_id=parent_id, node_type="folder", title=_clean_title(title), created_by=access.user_id(identity)
    )
    db.add(folder)
    db.flush()
    _audit(db, identity, library_id, "create_folder", "document", folder.id)
    db.commit() if commit else db.flush()
    db.refresh(folder)
    return folder


def save_document(db, identity: dict, document_id: int, *, title: str, content: dict, commit: bool = True) -> KnowledgeRevision:
    _require_platform(identity, "knowledge:write")
    document = _document(db, identity, document_id, "write", lock_library=True)
    if document.node_type != "document":
        raise ValidationError("folders have no content")
    revision = _create_revision(db, identity, document, title, content)
    _audit(db, identity, document.library_id, "save_revision", "document", document.id, revision.id)
    db.commit() if commit else db.flush()
    db.refresh(revision)
    return revision


def submit_document(db, identity: dict, document_id: int, commit: bool = True) -> KnowledgeApprovalRequest:
    _require_platform(identity, "knowledge:write")
    document = _document(db, identity, document_id, "write", lock_library=True)
    if not document.draft_revision_id:
        raise ConflictError("document has no draft")
    if document.pending_approval_id:
        raise ConflictError("document already has a pending approval")
    approval = KnowledgeApprovalRequest(
        document_id=document.id,
        revision_id=document.draft_revision_id,
        submitted_by=access.user_id(identity),
    )
    try:
        db.add(approval)
        db.flush()
        document.pending_approval_id = approval.id
        document.status = "pending"
        _audit(db, identity, document.library_id, "submit", "approval", approval.id, approval.revision_id)
        db.commit() if commit else db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("document already has a pending approval") from exc
    db.refresh(approval)
    return approval


def _approval(db, identity: dict, approval_id: int, *, lock: bool = False) -> tuple[KnowledgeApprovalRequest, KnowledgeDocument]:
    approval = db.query(KnowledgeApprovalRequest).filter(KnowledgeApprovalRequest.id == approval_id).first()
    if not approval:
        raise NotFoundError("approval not found")
    document = _document(db, identity, approval.document_id, "review", lock_library=lock)
    if lock:
        approval = db.query(KnowledgeApprovalRequest).populate_existing().filter(
            KnowledgeApprovalRequest.id == approval_id
        ).with_for_update().first()
        if not approval:
            raise NotFoundError("approval not found")
    return approval, document


def approve_request(
    db,
    identity: dict,
    approval_id: int,
    *,
    remark: str | None = None,
    confirm_cross_library_sources: bool = False,
    approve_disclosures: bool = False,
    disclosure_overrides: list[dict] | None = None,
    commit: bool = True,
) -> KnowledgeApprovalRequest:
    _require_platform(identity, "knowledge:review")
    from app.knowledge import disclosure_service, metadata_service, sections

    can_dual = disclosure_service.has_disclosure_review(identity)
    if approve_disclosures and not can_dual:
        raise ForbiddenError("missing permission: knowledge_disclosure:review")

    approval, document = _approval(db, identity, approval_id, lock=True)
    if approval.status != "pending" or document.pending_approval_id != approval.id:
        raise ConflictError("approval is not pending")
    from app.knowledge.models import KnowledgeAiJob, KnowledgeAiJobSource

    applied_job = db.query(KnowledgeAiJob).filter(
        KnowledgeAiJob.applied_revision_id == approval.revision_id
    ).first()
    if applied_job:
        from app.knowledge import ai_job_service

        if not ai_job_service._job_sources_are_readable(db, identity, applied_job.id):
            raise ForbiddenError("reviewer cannot read every AI source document")
        source_library_ids = {row[0] for row in db.query(
            KnowledgeAiJobSource.library_id
        ).filter(KnowledgeAiJobSource.job_id == applied_job.id).all()}
        cross_library_ids = source_library_ids - {document.library_id}
        if cross_library_ids and not confirm_cross_library_sources:
            raise ConflictError("cross-library AI sources require explicit reviewer confirmation")
        readable_library_ids = {row[0] for row in db.query(KnowledgeLibrary.id).filter(
            KnowledgeLibrary.id.in_(source_library_ids or [-1]),
            KnowledgeLibrary.status == "active",
            KnowledgeLibrary.deleted_at.is_(None),
        ).all()}
        if readable_library_ids != source_library_ids or any(
            not access.can(db, identity, library_id, "read")
            for library_id in source_library_ids
        ):
            raise ForbiddenError("reviewer cannot read every AI source library")
    now = bj_now()
    prev_published_rev_id = document.published_revision_id
    approval.status = "approved"
    approval.pending_slot = None
    approval.reviewed_by = access.user_id(identity)
    approval.remark = remark
    approval.reviewed_at = now
    document.published_revision_id = approval.revision_id
    document.pending_approval_id = None
    document.status = "published"

    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == approval.revision_id).first()
    if revision is not None:
        sections.rebuild_revision_sections(db, document, revision)
        metadata_service.activate_revision_meta(db, document, revision, now)
        disclosure_service.inherit_on_publish(
            db,
            document,
            revision,
            prev_revision_id=prev_published_rev_id,
            actor_id=access.user_id(identity),
            can_dual_approve=can_dual,
            approve_disclosures=approve_disclosures,
            disclosure_overrides=disclosure_overrides,
        )
    _audit(db, identity, document.library_id, "approve", "approval", approval.id, approval.revision_id)
    sections.bump_generation(db)
    db.commit() if commit else db.flush()
    db.refresh(approval)
    return approval


def reject_request(db, identity: dict, approval_id: int, *, remark: str, commit: bool = True) -> KnowledgeApprovalRequest:
    _require_platform(identity, "knowledge:review")
    if not remark.strip():
        raise ValidationError("rejection reason is required")
    approval, document = _approval(db, identity, approval_id, lock=True)
    if approval.status != "pending" or document.pending_approval_id != approval.id:
        raise ConflictError("approval is not pending")
    approval.status = "rejected"
    approval.pending_slot = None
    approval.reviewed_by = access.user_id(identity)
    approval.remark = remark.strip()
    approval.reviewed_at = bj_now()
    document.pending_approval_id = None
    document.status = "draft" if not document.published_revision_id else "published"
    _audit(db, identity, document.library_id, "reject", "approval", approval.id, approval.revision_id)
    db.commit() if commit else db.flush()
    db.refresh(approval)
    return approval


def _published_rev_meta_and_flags_check(db, revision: KnowledgeRevision, today: date) -> tuple[KnowledgeRevisionMeta | None, str]:
    flagged = db.query(KnowledgeRevisionFlag.id).filter(
        KnowledgeRevisionFlag.revision_id == revision.id,
        KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
    ).first()
    if flagged is not None:
        raise NotFoundError("published document not found")
    rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == revision.id
    ).first()
    if rev_meta is not None:
        if (rev_meta.valid_from is not None and rev_meta.valid_from > today) or (
            rev_meta.valid_until is not None and rev_meta.valid_until < today
        ):
            raise NotFoundError("knowledge document is outside validity window")
    return rev_meta, (rev_meta.knowledge_type if rev_meta else "general")


def _section_is_valid_on(smeta: KnowledgeSectionMeta | None, today: date) -> bool:
    if smeta is None:
        return True
    if smeta.valid_from is not None and smeta.valid_from > today:
        return False
    if smeta.valid_until is not None and smeta.valid_until < today:
        return False
    return True


def _json_utf8_len(payload: dict) -> int:
    return len(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))


def _trim_str_to_utf8(value: str, budget_bytes: int) -> str:
    if not value or budget_bytes <= 0:
        return ""
    encoded = value.encode("utf-8")
    if len(encoded) <= budget_bytes:
        return value
    suffix = "…"
    target = max(0, budget_bytes - len(suffix.encode("utf-8")))
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(value[:mid].encode("utf-8")) <= target:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo] + suffix if target > 0 else ""


REDLINE_SECTION_TEXT_MAX_BYTES = 2_500
REDLINE_PAYLOAD_MAX_RATIO = 0.60
REDLINE_SNIPPET_MAX_CHARS = 200
MIN_REGULAR_SNIPPET_CHARS = 48
MIN_TOP_REDLINE_TEXT_BYTES = 360
MIN_AGENT_REGULAR_ITEMS = 3
_REDLINE_ITEM_STUB_KEYS = (
    "document_id",
    "revision_id",
    "version_no",
    "library_id",
    "section_index",
    "audience",
    "is_redline_companion",
    "evidence_ref",
    "section_text_truncated",
)
_REDUNDANT_AGENT_ITEM_KEYS = (
    "heading_path",
    "library_name",
    "library_category",
    "chunk_no",
    "score",
    "unit_kind",
    "review_due",
    "section_title",
)
_CORE_AGENT_ITEM_KEYS = (
    "document_id",
    "revision_id",
    "version_no",
    "library_id",
    "section_index",
    "title",
    "snippet",
    "audience",
    "customer_status",
    "knowledge_type",
    "authority_level",
    "is_redline_companion",
    "evidence_ref",
    "content_hash",
)


def _json_list_utf8_len(items: list) -> int:
    return len(json.dumps(items, ensure_ascii=False, default=str).encode("utf-8"))


def _slim_redline_entry(entry: dict, *, allow_full_text: bool) -> dict:
    ev_ref = entry.get("evidence_ref") or ""
    if set(entry.keys()) == {"evidence_ref"}:
        return {"evidence_ref": ev_ref}
    title = entry.get("title") or entry.get("section_title") or ""
    sec_text = entry.get("section_text")
    if allow_full_text and isinstance(sec_text, str) and sec_text != "":
        return {
            "evidence_ref": ev_ref,
            "title": title,
            "section_text": sec_text,
            "section_text_truncated": bool(entry.get("section_text_truncated", False)),
        }
    raw_snip = entry.get("snippet")
    snip_src = raw_snip if isinstance(raw_snip, str) and raw_snip != "" else (sec_text if isinstance(sec_text, str) else "")
    snip = snip_src.strip()
    if len(snip) > REDLINE_SNIPPET_MAX_CHARS:
        snip = snip[:REDLINE_SNIPPET_MAX_CHARS].rstrip() + "…"
    return {
        "evidence_ref": ev_ref,
        "title": title,
        "snippet": snip,
        "section_text_truncated": True,
    }


def _degrade_surplus_redlines(redlines: list[dict], should_continue) -> bool:
    changed = False
    for idx in range(len(redlines) - 1, 2, -1):
        if not should_continue():
            break
        rl = redlines[idx]
        if not isinstance(rl, dict) or set(rl.keys()) == {"evidence_ref"}:
            continue
        redlines[idx] = {"evidence_ref": rl.get("evidence_ref") or ""}
        changed = True
    return changed


def _trim_redline_title(rl: dict) -> None:
    title = rl.get("title")
    if not isinstance(title, str):
        return
    if len(title) > 80:
        title = title[:80].rstrip() + "…"
    rl["title"] = _trim_str_to_utf8(title, 200)


def _shorten_snippets(
    entries: list[dict],
    caps: tuple[int, ...],
    *,
    predicate=None,
    check_budget=None,
) -> None:
    for cap in caps:
        if check_budget is not None and check_budget():
            break
        for entry in entries:
            if not isinstance(entry, dict) or (predicate is not None and not predicate(entry)):
                continue
            snip = entry.get("snippet")
            if isinstance(snip, str) and len(snip) > cap:
                entry["snippet"] = snip[:cap].rstrip() + "…"


def _drop_redundant_agent_item_metadata(item: dict) -> None:
    for key in _REDUNDANT_AGENT_ITEM_KEYS:
        item.pop(key, None)
    if item.get("valid_until") is None:
        item.pop("valid_until", None)
    if not item.get("disputed"):
        item.pop("disputed", None)
    if isinstance(item.get("title"), str) and len(item["title"]) > 80:
        item["title"] = item["title"][:80].rstrip() + "…"


def _proportionally_cut_top_redlines(
    redline_list: list[dict],
    target_reduction_bytes: int,
    *,
    min_bytes: int = MIN_TOP_REDLINE_TEXT_BYTES,
) -> bool:
    top = [
        r for r in redline_list[:3]
        if isinstance(r, dict) and isinstance(r.get("section_text"), str) and r["section_text"] != ""
    ]
    if not top or target_reduction_bytes <= 0:
        return False
    cur = [len(r["section_text"].encode("utf-8")) for r in top]
    floors = [min(c, min_bytes) for c in cur]
    reducible = [max(0, c - f) for c, f in zip(cur, floors)]
    tot_red = sum(reducible)
    if tot_red <= 0:
        return False
    to_cut = min(tot_red, target_reduction_bytes + 12 * len(top))
    changed = False
    for rl, cur_len, floor_len, red_len in zip(top, cur, floors, reducible):
        if red_len <= 0:
            continue
        cut_i = min(red_len, max(16, int(math.ceil(to_cut * (red_len / tot_red)))))
        new_budget = max(floor_len, cur_len - cut_i)
        trimmed = _trim_str_to_utf8(rl["section_text"], new_budget)
        if trimmed != rl["section_text"]:
            rl["section_text"] = trimmed
            rl["section_text_truncated"] = True
            changed = True
    return changed


def _trim_text_field_with_flag(entry: dict, key: str, budget_bytes: int) -> bool:
    val = entry.get(key)
    if not isinstance(val, str) or len(val.encode("utf-8")) <= budget_bytes:
        return False
    entry[key] = _trim_str_to_utf8(val, budget_bytes)
    entry["section_text_truncated"] = True
    return True


def _shrink_section_text_field(
    out: dict,
    sec: dict,
    field: str,
    flag_key: str,
    max_bytes: int,
) -> None:
    while _json_utf8_len(out) > max_bytes and isinstance(sec.get(field), str) and sec[field]:
        overflow = _json_utf8_len(out) - max_bytes
        cur_bytes = len(sec[field].encode("utf-8"))
        target_bytes = max(0, cur_bytes - max(overflow, 16) - 16)
        trimmed = _trim_str_to_utf8(sec[field], target_bytes)
        sec[flag_key] = True
        if trimmed == sec[field] or target_bytes == 0:
            sec[field] = ""
            break
        sec[field] = trimmed


def _cap_redline_list(
    redline_list: list[dict],
    *,
    per_item_bytes: int,
    total_budget_bytes: int,
) -> bool:
    did_cut = False
    for rl in redline_list:
        if not isinstance(rl, dict):
            continue
        if rl.get("section_text"):
            rl.pop("snippet", None)
        if _trim_text_field_with_flag(rl, "section_text", per_item_bytes):
            did_cut = True

    while redline_list and _json_list_utf8_len(redline_list) > total_budget_bytes:
        rl_dicts = [r for r in redline_list if isinstance(r, dict)]
        if not rl_dicts:
            break
        probe = [{**r, "section_text": "", "section_text_truncated": True} for r in rl_dicts]
        overhead = len(json.dumps(probe, ensure_ascii=False, default=str).encode("utf-8"))
        avail = max(0, total_budget_bytes - overhead - 8 * len(rl_dicts))
        max_cur = max((len((r.get("section_text") or "").encode("utf-8")) for r in rl_dicts), default=0)
        if max_cur <= 0:
            break
        per_share = avail // len(rl_dicts)
        if per_share >= max_cur:
            per_share = max(0, max_cur - 32)
        changed = False
        for r in rl_dicts:
            txt = r.get("section_text")
            if isinstance(txt, str) and len(txt.encode("utf-8")) > per_share:
                r["section_text"] = _trim_str_to_utf8(txt, per_share)
                r["section_text_truncated"] = True
                did_cut = True
                changed = True
        if not changed:
            break
    return did_cut


def fit_agent_knowledge_payload(payload: dict, *, max_bytes: int = 12_000) -> dict:
    """Bound an MCP / OpenClaw knowledge payload cleanly under a UTF-8 byte ceiling."""
    out = copy.deepcopy(payload)
    if "libraries" in out and isinstance(out["libraries"], list):
        if _json_utf8_len(out) <= max_bytes:
            return out
        out["truncated"] = True
        for lib in out["libraries"]:
            for node in lib.get("nodes") or []:
                node.pop("sections", None)
        while _json_utf8_len(out) > max_bytes and out["libraries"]:
            last_lib = out["libraries"][-1]
            nodes = last_lib.get("nodes") or []
            doc_idx = next(
                (i for i in range(len(nodes) - 1, -1, -1) if nodes[i].get("node_type") == "document"),
                None,
            )
            if doc_idx is not None:
                nodes.pop(doc_idx)
                if not any(n.get("node_type") == "document" for n in nodes):
                    out["libraries"].pop()
            else:
                out["libraries"].pop()
        return out

    if "items" in out and isinstance(out["items"], list):
        def _is_redline(entry: dict) -> bool:
            return bool(entry.get("is_redline_companion") or entry.get("audience") == "redline")

        def _sync_refs_and_count() -> None:
            kept_refs = {item.get("evidence_ref") for item in out["items"] if isinstance(item, dict) and item.get("evidence_ref")}
            if isinstance(out.get("redlines"), list):
                kept_refs |= {r.get("evidence_ref") for r in out["redlines"] if isinstance(r, dict) and r.get("evidence_ref")}
            if isinstance(out.get("evidence_refs"), list):
                out["evidence_refs"] = [ref for ref in out["evidence_refs"] if ref.get("evidence_ref") in kept_refs]
            if "count" in out:
                out["count"] = len(out["items"])

        def _sync_stub_truncation() -> None:
            if not isinstance(out.get("redlines"), list):
                return
            trunc_refs = {
                r.get("evidence_ref")
                for r in out["redlines"]
                if isinstance(r, dict)
                and (r.get("section_text_truncated") or set(r.keys()) == {"evidence_ref"})
                and r.get("evidence_ref")
            }
            for item in out["items"]:
                if isinstance(item, dict) and _is_redline(item) and item.get("evidence_ref") in trunc_refs:
                    item["section_text_truncated"] = True

        prior_omitted_refs = [
            r for r in (out.get("omitted_redline_refs") or []) if isinstance(r, str) and r
        ]
        newly_omitted_rev: list[str] = []
        omitted_non_ref_count = max(0, int(out.get("omitted_redlines") or 0) - len(prior_omitted_refs))

        def _pop_and_record_omitted_redline() -> None:
            nonlocal omitted_non_ref_count
            popped = out["redlines"].pop()
            pref = popped.get("evidence_ref") if isinstance(popped, dict) else None
            if pref:
                out["items"] = [
                    it for it in out["items"]
                    if not (isinstance(it, dict) and _is_redline(it) and it.get("evidence_ref") == pref)
                ]
                newly_omitted_rev.append(pref)
            else:
                omitted_non_ref_count += 1
            combined = list(reversed(newly_omitted_rev)) + [
                r for r in prior_omitted_refs if r not in newly_omitted_rev
            ]
            if combined:
                out["omitted_redline_refs"] = combined
            out["omitted_redlines"] = omitted_non_ref_count + len(combined)
            _sync_refs_and_count()

        # Deduplicate: redline entries in `items` carry compact stub metadata + evidence_ref only;
        # slimmed redline entries appear once in `redlines` (top 3 with section_text, rest with snippet).
        normalized_items: list[dict] = []
        redlines_list = out.get("redlines") if isinstance(out.get("redlines"), list) else None
        existing_rl_refs = {
            r.get("evidence_ref") for r in (redlines_list or []) if isinstance(r, dict) and r.get("evidence_ref")
        }
        for item in out["items"]:
            if not isinstance(item, dict):
                normalized_items.append(item)
                continue
            if _is_redline(item):
                if (
                    redlines_list is not None
                    and (item.get("section_text") or item.get("snippet"))
                    and item.get("evidence_ref") not in existing_rl_refs
                ):
                    redlines_list.append(dict(item))
                    if item.get("evidence_ref"):
                        existing_rl_refs.add(item["evidence_ref"])
                stub = {k: item[k] for k in _REDLINE_ITEM_STUB_KEYS if k in item}
                normalized_items.append(stub)
            else:
                item.pop("section_text", None)
                normalized_items.append(item)
        out["items"] = normalized_items

        rl_total_budget = int(max_bytes * REDLINE_PAYLOAD_MAX_RATIO)
        if isinstance(out.get("redlines"), list):
            slimmed_rls: list[dict] = []
            for idx, rl in enumerate(out["redlines"]):
                if not isinstance(rl, dict):
                    continue
                had_full_text = isinstance(rl.get("section_text"), str) and rl["section_text"] != ""
                slim = _slim_redline_entry(rl, allow_full_text=(idx < 3))
                if idx >= 3 and had_full_text:
                    out["truncated"] = True
                if idx < 3 and _trim_text_field_with_flag(slim, "section_text", REDLINE_SECTION_TEXT_MAX_BYTES):
                    out["truncated"] = True
                slimmed_rls.append(slim)
            out["redlines"] = slimmed_rls

            if _json_list_utf8_len(out["redlines"]) > rl_total_budget:
                out["truncated"] = True
                for rl in out["redlines"]:
                    _trim_redline_title(rl)
                _shorten_snippets(
                    out["redlines"][3:],
                    (160, 120, 80, MIN_REGULAR_SNIPPET_CHARS),
                    check_budget=lambda: _json_list_utf8_len(out["redlines"]) <= rl_total_budget,
                )
                if _json_list_utf8_len(out["redlines"]) > rl_total_budget:
                    for rl in out["redlines"][3:]:
                        if isinstance(rl, dict) and isinstance(rl.get("snippet"), str):
                            rl["snippet"] = _trim_str_to_utf8(rl["snippet"], 180)
                if _json_list_utf8_len(out["redlines"]) > rl_total_budget:
                    _degrade_surplus_redlines(
                        out["redlines"],
                        lambda: _json_list_utf8_len(out["redlines"]) > rl_total_budget,
                    )
                while _json_list_utf8_len(out["redlines"]) > rl_total_budget:
                    if not _proportionally_cut_top_redlines(
                        out["redlines"],
                        _json_list_utf8_len(out["redlines"]) - rl_total_budget,
                    ):
                        break
                while _json_list_utf8_len(out["redlines"]) > rl_total_budget and len(out["redlines"]) > 3:
                    _pop_and_record_omitted_redline()

        _sync_stub_truncation()
        _sync_refs_and_count()
        if _json_utf8_len(out) <= max_bytes:
            return out

        out["truncated"] = True
        # Shrink order when over cap:
        # 1. Drop redundant metadata
        for item in out["items"]:
            if isinstance(item, dict) and not _is_redline(item):
                _drop_redundant_agent_item_metadata(item)
        if isinstance(out.get("redlines"), list):
            for rl in out["redlines"]:
                if isinstance(rl, dict):
                    _trim_redline_title(rl)
        if _json_utf8_len(out) <= max_bytes:
            return out

        # 2. Shorten redlines beyond the top 3 to shorter snippets
        if isinstance(out.get("redlines"), list) and len(out["redlines"]) > 3:
            _shorten_snippets(
                out["redlines"][3:],
                (140, 100, 64, MIN_REGULAR_SNIPPET_CHARS),
                check_budget=lambda: _json_utf8_len(out) <= max_bytes,
            )
            if _json_utf8_len(out) > max_bytes:
                for rl in out["redlines"][3:]:
                    if isinstance(rl, dict) and isinstance(rl.get("snippet"), str):
                        rl["snippet"] = _trim_str_to_utf8(rl["snippet"], 140)
            if _json_utf8_len(out) <= max_bytes:
                return out

        # 3. Shorten regular snippets (not below ~48 chars)
        _shorten_snippets(
            out["items"],
            (180, 120, 80, MIN_REGULAR_SNIPPET_CHARS),
            predicate=lambda item: not _is_redline(item),
            check_budget=lambda: _json_utf8_len(out) <= max_bytes,
        )
        if _json_utf8_len(out) <= max_bytes:
            return out

        # 4. Drop tail regular items, never below 3, before cutting top-3 red-line texts
        initial_regs = sum(1 for it in out["items"] if isinstance(it, dict) and not _is_redline(it))
        min_keep_regs = min(MIN_AGENT_REGULAR_ITEMS, initial_regs)
        while _json_utf8_len(out) > max_bytes:
            cur_regs = sum(1 for it in out["items"] if isinstance(it, dict) and not _is_redline(it))
            if cur_regs <= min_keep_regs:
                break
            drop_idx = next(
                (
                    i for i in range(len(out["items"]) - 1, -1, -1)
                    if isinstance(out["items"][i], dict) and not _is_redline(out["items"][i])
                ),
                None,
            )
            if drop_idx is None:
                break
            out["items"].pop(drop_idx)
            _sync_refs_and_count()
        if _json_utf8_len(out) <= max_bytes:
            return out

        # 5. Degrade surplus redlines beyond top 3 to {evidence_ref}-only, then omit tail
        #    while recording omitted_redline_refs + omitted_redlines before cutting top-3 text
        if isinstance(out.get("redlines"), list):
            if _degrade_surplus_redlines(
                out["redlines"],
                lambda: _json_utf8_len(out) > max_bytes or _json_list_utf8_len(out["redlines"]) > rl_total_budget,
            ):
                _sync_stub_truncation()
            if _json_utf8_len(out) <= max_bytes and _json_list_utf8_len(out["redlines"]) <= rl_total_budget:
                return out
            while (
                (_json_utf8_len(out) > max_bytes or _json_list_utf8_len(out["redlines"]) > rl_total_budget)
                and len(out["redlines"]) > 3
            ):
                _pop_and_record_omitted_redline()
            if _json_utf8_len(out) <= max_bytes and _json_list_utf8_len(out["redlines"]) <= rl_total_budget:
                return out

        # 6. Cut top-3 red-line texts proportionally (never to empty; keep >= ~360 B each, flagged)
        if isinstance(out.get("redlines"), list):
            while _json_utf8_len(out) > max_bytes or _json_list_utf8_len(out["redlines"]) > rl_total_budget:
                over = max(
                    _json_utf8_len(out) - max_bytes,
                    _json_list_utf8_len(out["redlines"]) - rl_total_budget,
                )
                if not _proportionally_cut_top_redlines(out["redlines"], over):
                    break
            _sync_stub_truncation()
            if _json_utf8_len(out) <= max_bytes and _json_list_utf8_len(out["redlines"]) <= rl_total_budget:
                return out

        # 7. Emergency guard for pathologically tight budgets / custom non-standard keys
        for item in out["items"]:
            if isinstance(item, dict) and not _is_redline(item):
                for key in list(item.keys()):
                    if key not in _CORE_AGENT_ITEM_KEYS:
                        item.pop(key, None)
        if isinstance(out.get("redlines"), list):
            while _json_utf8_len(out) > max_bytes and out["redlines"]:
                _pop_and_record_omitted_redline()
        while _json_utf8_len(out) > max_bytes and out["items"]:
            out["items"].pop()
            _sync_refs_and_count()
        if max_bytes < 512 and _json_utf8_len(out) > max_bytes:
            out.pop("omitted_redline_refs", None)
        return out

    if "section" in out and isinstance(out["section"], dict):
        sec = out["section"]
        rl_total_budget = int(max_bytes * REDLINE_PAYLOAD_MAX_RATIO)
        if isinstance(out.get("redlines"), list) and out["redlines"]:
            out["redlines"] = [
                _slim_redline_entry(rl, allow_full_text=(idx < 3))
                for idx, rl in enumerate(out["redlines"])
                if isinstance(rl, dict)
            ]
        for rl_container in (out.get("redlines"), sec.get("redline_companions")):
            if isinstance(rl_container, list) and rl_container:
                if _cap_redline_list(
                    rl_container,
                    per_item_bytes=REDLINE_SECTION_TEXT_MAX_BYTES,
                    total_budget_bytes=rl_total_budget,
                ):
                    out["truncated"] = True

        if _json_utf8_len(out) <= max_bytes:
            return out

        out["truncated"] = True
        if isinstance(sec.get("body_text"), str) and sec["body_text"] and sec.get("section_text"):
            sec["body_text"] = ""
        if _json_utf8_len(out) <= max_bytes:
            return out

        # Trim or drop translated en_text before touching the Chinese body.
        _shrink_section_text_field(out, sec, "en_text", "en_text_truncated", max_bytes)
        if _json_utf8_len(out) <= max_bytes:
            return out

        if sec.get("audience") == "redline":
            tight_rl_budget = min(int(max_bytes * 0.25), 1_500)
            for rl_container in (out.get("redlines"), sec.get("redline_companions")):
                if isinstance(rl_container, list) and rl_container:
                    _cap_redline_list(
                        rl_container,
                        per_item_bytes=tight_rl_budget,
                        total_budget_bytes=tight_rl_budget,
                    )

        _shrink_section_text_field(out, sec, "section_text", "section_text_truncated", max_bytes)
        if _json_utf8_len(out) <= max_bytes:
            return out

        sec.pop("heading_path", None)
        if isinstance(sec.get("section_title"), str) and len(sec["section_title"]) > 80:
            sec["section_title"] = sec["section_title"][:80].rstrip() + "…"
        if isinstance(sec.get("title"), str) and len(sec["title"]) > 80:
            sec["title"] = sec["title"][:80].rstrip() + "…"
        if _json_utf8_len(out) > max_bytes:
            for rl_container in (sec.get("redline_companions"), out.get("redlines")):
                if isinstance(rl_container, list) and rl_container:
                    _cap_redline_list(
                        rl_container,
                        per_item_bytes=min(REDLINE_SECTION_TEXT_MAX_BYTES, max(256, max_bytes // 4)),
                        total_budget_bytes=max(256, max_bytes // 3),
                    )
        for rl_container in (sec.get("redline_companions"), out.get("redlines")):
            sec_omitted_rev: list[str] = []
            while _json_utf8_len(out) > max_bytes and isinstance(rl_container, list) and rl_container:
                popped = rl_container.pop()
                if rl_container is out.get("redlines"):
                    pref = popped.get("evidence_ref") if isinstance(popped, dict) else None
                    prior = [r for r in (out.get("omitted_redline_refs") or []) if isinstance(r, str) and r]
                    if pref:
                        sec_omitted_rev.append(pref)
                    combined = list(reversed(sec_omitted_rev)) + [r for r in prior if r not in sec_omitted_rev]
                    if combined:
                        out["omitted_redline_refs"] = combined
                    out["omitted_redlines"] = int(out.get("omitted_redlines") or 0) + 1
        _shrink_section_text_field(out, sec, "section_text", "section_text_truncated", max_bytes)
        return out

    if "document" in out and isinstance(out["document"], dict):
        if _json_utf8_len(out) <= max_bytes:
            return out
        out["truncated"] = True
        doc = out["document"]
        doc["truncated"] = True
        if _json_utf8_len(out) > max_bytes and doc.get("content_json") is not None:
            doc["content_json"] = None
        for content_key in ("content", "content_text"):
            while _json_utf8_len(out) > max_bytes and isinstance(doc.get(content_key), str) and doc[content_key]:
                overflow = _json_utf8_len(out) - max_bytes
                cur_bytes = len(doc[content_key].encode("utf-8"))
                trimmed = _trim_str_to_utf8(doc[content_key], max(0, cur_bytes - max(overflow, 16) - 32))
                if trimmed == doc[content_key]:
                    doc[content_key] = ""
                    break
                doc[content_key] = trimmed
        if isinstance(doc.get("sections_outline"), list):
            while _json_utf8_len(out) > max_bytes and doc["sections_outline"]:
                doc["sections_outline"].pop()
        return out

    return out


def get_published_document(
    db,
    identity: dict,
    document_id: int,
    *,
    audit_action: str | None = None,
    exclude_managed: bool = False,
    outline_only: bool = False,
    require_library_category: str | None = None,
) -> dict:
    _require_platform(identity, "knowledge:read")
    document = _document(db, identity, document_id, "read")
    library = db.get(KnowledgeLibrary, document.library_id)
    if exclude_managed and (library is None or library.managed_by is not None):
        raise ForbiddenError("managed library excluded")
    if require_library_category and (library is None or library.category != require_library_category):
        raise ForbiddenError("restricted library category")
    if not document.published_revision_id:
        raise NotFoundError("published document not found")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == document.published_revision_id).first()
    if not revision:
        raise NotFoundError("published document not found")
    today = beijing_today()
    rev_meta = None
    if exclude_managed:
        rev_meta, _ = _published_rev_meta_and_flags_check(db, revision, today)
    else:
        rev_meta = db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == revision.id).first()

    from app.knowledge import sections as knowledge_sections

    sec_rows = (
        db.query(KnowledgeSection)
        .filter(KnowledgeSection.revision_id == revision.id, KnowledgeSection.chunk_no == 0)
        .order_by(KnowledgeSection.section_index.asc())
        .all()
    )
    sec_metas = {
        m.section_index: m
        for m in db.query(KnowledgeSectionMeta).filter(KnowledgeSectionMeta.revision_id == revision.id).all()
    }
    sections_outline: list[dict] = []
    if sec_rows:
        for sec in sec_rows:
            smeta = sec_metas.get(sec.section_index)
            if not _section_is_valid_on(smeta, today):
                continue
            sections_outline.append({
                "section_index": sec.section_index,
                "heading_path": list(sec.heading_path or []),
                "title": sec.title,
                "audience": smeta.audience if smeta else "internal",
                "content_hash": sec.content_hash,
                "is_heading_only": bool(sec.is_heading_only),
            })
    else:
        for sl in knowledge_sections.slice_document_sections(revision.content_json or {}):
            if sl.chunk_no != 0:
                continue
            smeta = sec_metas.get(sl.section_index)
            if not _section_is_valid_on(smeta, today):
                continue
            sections_outline.append({
                "section_index": sl.section_index,
                "heading_path": list(sl.heading_path or []),
                "title": sl.title,
                "audience": smeta.audience if smeta else "internal",
                "content_hash": sl.content_hash,
                "is_heading_only": sl.is_heading_only,
            })

    if audit_action:
        _audit(db, identity, document.library_id, audit_action, "document", document.id, revision.id)
        db.commit()
    return {
        "document_id": document.id,
        "revision_id": revision.id,
        "library_id": document.library_id,
        "library_name": library.name if library else "",
        "library_category": library.category if library else "company",
        "title": revision.title,
        "knowledge_type": rev_meta.knowledge_type if rev_meta else "general",
        "unit_kind": rev_meta.unit_kind if rev_meta else "rule",
        "authority_level": rev_meta.authority_level if rev_meta else "standard",
        "content_json": None if outline_only else revision.content_json,
        "content_text": "" if outline_only else revision.content_text,
        "version_no": revision.version_no,
        "outline_only": bool(outline_only),
        "sections_outline": sections_outline,
    }


def get_document(db, identity: dict, document_id: int) -> dict:
    _require_platform(identity, "knowledge:read")
    document = _document(db, identity, document_id, "read")
    role = access.member_role(db, identity, document.library_id)
    can_edit = role in access.CAPABILITIES["write"] and access.has_platform(identity, "knowledge:write")
    if db.get(KnowledgeLibrary, document.library_id).managed_by:
        can_edit = False
    revision_id = document.draft_revision_id if can_edit else document.published_revision_id
    if document.node_type == "document" and not revision_id:
        raise NotFoundError("document not found")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first() if revision_id else None
    return {
        "id": document.id,
        "library_id": document.library_id,
        "parent_id": document.parent_id,
        "node_type": document.node_type,
        "title": revision.title if revision else document.title,
        "status": document.status,
        "content_json": revision.content_json if revision else None,
        "revision_id": revision.id if revision else None,
        "version_no": revision.version_no if revision else None,
        "can_edit": can_edit,
        "pending_approval_id": document.pending_approval_id,
    }


def get_tree(db, identity: dict, library_id: int) -> list[dict]:
    _require_platform(identity, "knowledge:read")
    _library(db, identity, library_id)
    rows = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.library_id == library_id, KnowledgeDocument.deleted_at.is_(None)
    ).order_by(KnowledgeDocument.sort_order, KnowledgeDocument.id).all()
    role = access.member_role(db, identity, library_id)
    can_edit = role in access.CAPABILITIES["write"] and access.has_platform(identity, "knowledge:write")
    if db.get(KnowledgeLibrary, library_id).managed_by:
        can_edit = False
    if can_edit:
        visible_ids = {row.id for row in rows}
    else:
        by_id = {row.id: row for row in rows}
        visible_ids = {row.id for row in rows if row.node_type == "document" and row.published_revision_id}
        for row_id in tuple(visible_ids):
            parent_id = by_id[row_id].parent_id
            while parent_id and parent_id in by_id:
                visible_ids.add(parent_id)
                parent_id = by_id[parent_id].parent_id
    return [
        {"id": row.id, "parent_id": row.parent_id, "node_type": row.node_type,
         "title": (db.get(KnowledgeRevision, row.published_revision_id).title
                   if not can_edit and row.node_type == "document" and row.published_revision_id else row.title),
         "status": row.status if can_edit or row.node_type == "folder" else "published"}
        for row in rows if row.id in visible_ids
    ]


def list_approvals(db, identity: dict) -> list[dict]:
    _require_platform(identity, "knowledge:review")
    query = db.query(KnowledgeApprovalRequest, KnowledgeDocument).join(
        KnowledgeDocument, KnowledgeDocument.id == KnowledgeApprovalRequest.document_id
    ).filter(KnowledgeApprovalRequest.status == "pending")
    rows = query.order_by(KnowledgeApprovalRequest.created_at).all()
    return [
        {"id": approval.id, "document_id": document.id, "library_id": document.library_id, "title": document.title, "revision_id": approval.revision_id, "submitted_by": approval.submitted_by}
        for approval, document in rows if access.can(db, identity, document.library_id, "review")
    ]


def get_approval_detail(db, identity: dict, approval_id: int) -> dict:
    _require_platform(identity, "knowledge:review")
    approval, document = _approval(db, identity, approval_id)
    revision = db.query(KnowledgeRevision).filter(
        KnowledgeRevision.id == approval.revision_id
    ).first()
    if not revision:
        raise NotFoundError("approval revision not found")
    from app.knowledge.models import KnowledgeAiJob, KnowledgeAiJobSource

    applied_job = db.query(KnowledgeAiJob).filter(
        KnowledgeAiJob.applied_revision_id == revision.id
    ).first()
    ai_sources: list[dict] = []
    if applied_job:
        source_rows = db.query(
            KnowledgeAiJobSource, KnowledgeLibrary, KnowledgeDocument
        ).join(
            KnowledgeLibrary,
            KnowledgeLibrary.id == KnowledgeAiJobSource.library_id,
        ).join(
            KnowledgeDocument,
            KnowledgeDocument.id == KnowledgeAiJobSource.document_id,
        ).filter(KnowledgeAiJobSource.job_id == applied_job.id).order_by(
            KnowledgeAiJobSource.position
        ).all()
        if any(
            library.deleted_at is not None
            or library.status != "active"
            or source_document.deleted_at is not None
            or source_document.published_revision_id is None
            or not access.can(db, identity, source.library_id, "read")
            for source, library, source_document in source_rows
        ):
            raise ForbiddenError("reviewer cannot read every AI source library")
        ai_sources = [{
            "library_id": source.library_id,
            "library_name": library.name,
            "document_id": source.document_id,
            "revision_id": source.revision_id,
            "title": source.title_snapshot,
        } for source, library, _source_document in source_rows]
    from app.knowledge import disclosure_service

    return {
        "id": approval.id,
        "document_id": document.id,
        "library_id": document.library_id,
        "title": revision.title,
        "content_json": revision.content_json,
        "content_text": revision.content_text,
        "version_no": revision.version_no,
        "submitted_by": approval.submitted_by,
        "status": approval.status,
        "ai_sources": ai_sources,
        "requires_cross_library_confirmation": any(
            item["library_id"] != document.library_id for item in ai_sources
        ),
        "can_approve_disclosures": disclosure_service.has_disclosure_review(identity),
        "pending_disclosures": disclosure_service.preview_approval_disclosures(db, document, revision),
    }


def get_document_section(
    db,
    identity: dict,
    document_id: int,
    section_index: int,
    *,
    revision_id: int | None = None,
    exclude_managed: bool = False,
    require_library_category: str | None = None,
    audit_action: str | None = None,
) -> dict:
    """Read a published document section; returns 409 revision_superseded when revision is stale."""
    _require_platform(identity, "knowledge:read")
    document = _document(db, identity, document_id, "read")
    library = db.get(KnowledgeLibrary, document.library_id)
    if exclude_managed and (library is None or library.managed_by is not None):
        raise ForbiddenError("managed library excluded")
    if require_library_category and (library is None or library.category != require_library_category):
        raise ForbiddenError("restricted library category")
    if not document.published_revision_id:
        raise NotFoundError("published document not found")
    if revision_id is not None and int(revision_id) != int(document.published_revision_id):
        raise ConflictError("revision_superseded")
    flagged = db.query(KnowledgeRevisionFlag.id).filter(
        KnowledgeRevisionFlag.revision_id == document.published_revision_id,
        KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
    ).first()
    if flagged is not None:
        raise ConflictError("revision_superseded")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == document.published_revision_id).first()
    if not revision:
        raise NotFoundError("published document not found")

    sec_row = db.query(KnowledgeSection).filter(
        KnowledgeSection.revision_id == revision.id,
        KnowledgeSection.section_index == section_index,
        KnowledgeSection.chunk_no == 0,
    ).first()
    if sec_row is None:
        from app.knowledge import sections

        sliced = [item for item in sections.slice_document_sections(revision.content_json or {}) if item.chunk_no == 0 and item.section_index == section_index]
        if not sliced:
            raise NotFoundError("knowledge section not found")
        sec_slice = sliced[0]
        heading_path = sec_slice.heading_path
        sec_title = sec_slice.title
        body_text = sec_slice.body_text
        section_text = sec_slice.section_text
        content_hash_val = sec_slice.content_hash
        is_heading_only = sec_slice.is_heading_only
    else:
        heading_path = list(sec_row.heading_path or [])
        sec_title = sec_row.title
        body_text = sec_row.body_text
        section_text = sec_row.section_text
        content_hash_val = sec_row.content_hash
        is_heading_only = bool(sec_row.is_heading_only)

    rev_meta = db.query(KnowledgeRevisionMeta).filter(KnowledgeRevisionMeta.revision_id == revision.id).first()
    all_sec_metas = {
        row.section_index: row
        for row in db.query(KnowledgeSectionMeta).filter(KnowledgeSectionMeta.revision_id == revision.id).all()
    }
    sec_meta = all_sec_metas.get(section_index)
    today = beijing_today()
    if rev_meta is not None:
        if (rev_meta.valid_from is not None and rev_meta.valid_from > today) or (
            rev_meta.valid_until is not None and rev_meta.valid_until < today
        ):
            raise NotFoundError("knowledge document is outside validity window")
    if sec_meta is not None:
        if (sec_meta.valid_from is not None and sec_meta.valid_from > today) or (
            sec_meta.valid_until is not None and sec_meta.valid_until < today
        ):
            raise NotFoundError("knowledge section is outside validity window")

    from app.core.config import get_settings
    from app.whatsapp_translation.reply_profile import is_section_blocked_by_env

    audience = sec_meta.audience if sec_meta else "internal"
    disc = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.revision_id == revision.id,
        KnowledgeDisclosure.section_index == section_index,
        KnowledgeDisclosure.status.in_(("active", "needs_review")),
    ).order_by(KnowledgeDisclosure.id.desc()).first()
    disc_valid = (
        disc is not None
        and disc.status == "active"
        and disc.content_hash == content_hash_val
        and (disc.valid_until is None or disc.valid_until >= today)
        and not is_section_blocked_by_env(
            get_settings(),
            document_id=document.id,
            section_index=section_index,
            content_hash=content_hash_val,
        )
    )
    if disc_valid:
        customer_status = "approved"
    elif (disc and disc.status == "needs_review") or audience == "customer_request":
        customer_status = "pending"
    else:
        customer_status = "none"

    ktype = rev_meta.knowledge_type if rev_meta else "general"
    auth_level = rev_meta.authority_level if rev_meta else "standard"
    evidence_ref = f"knowledge:{document.id}:{revision.id}:{section_index}"
    evidence_refs = [{
        "evidence_ref": evidence_ref,
        "content_hash": content_hash_val,
        "evidence_content_hash": content_hash_val,
        "audience": audience,
        "authority_level": auth_level,
        "freshness": "current",
    }]

    redline_companions: list[dict] = []
    redline_indices = sorted(
        (
            idx for idx, m in all_sec_metas.items()
            if idx != section_index
            and m.audience == "redline"
            and (m.valid_from is None or m.valid_from <= today)
            and (m.valid_until is None or m.valid_until >= today)
        ),
        key=lambda idx: (abs(idx - section_index), idx),
    )
    if redline_indices:
        from app.knowledge import retrieval, sections

        rl_rows = {
            r.section_index: r
            for r in db.query(KnowledgeSection).filter(
                KnowledgeSection.revision_id == revision.id,
                KnowledgeSection.section_index.in_(redline_indices),
                KnowledgeSection.chunk_no == 0,
            ).all()
        }
        rl_slices = {
            s.section_index: s
            for s in sections.slice_document_sections(revision.content_json or {})
            if s.chunk_no == 0 and s.section_index in set(redline_indices)
        } if len(rl_rows) < len(redline_indices) else {}
        for ridx in redline_indices:
            rl_src = rl_rows.get(ridx) or rl_slices.get(ridx)
            if rl_src is None or rl_src.is_heading_only:
                continue
            if len(redline_companions) >= retrieval.MAX_REDLINE_COMPANIONS:
                break
            rl_ref = f"knowledge:{document.id}:{revision.id}:{ridx}"
            redline_companions.append({
                "document_id": document.id,
                "revision_id": revision.id,
                "version_no": revision.version_no,
                "section_index": ridx,
                "heading_path": list(rl_src.heading_path or []),
                "title": revision.title,
                "section_title": rl_src.title,
                "section_text": rl_src.section_text,
                "content_hash": rl_src.content_hash,
                "audience": "redline",
                "evidence_ref": rl_ref,
            })
            evidence_refs.append({
                "evidence_ref": rl_ref,
                "content_hash": rl_src.content_hash,
                "evidence_content_hash": rl_src.content_hash,
                "audience": "redline",
                "authority_level": auth_level,
                "freshness": "current",
            })

    if audit_action:
        _audit(
            db,
            identity,
            document.library_id,
            audit_action,
            "section",
            document.id,
            revision.id,
            detail={"section_index": section_index},
        )
        db.commit()

    return {
        "document_id": document.id,
        "revision_id": revision.id,
        "version_no": revision.version_no,
        "library_id": document.library_id,
        "library_name": library.name if library else "",
        "library_category": library.category if library else "company",
        "section_index": section_index,
        "content_hash": content_hash_val,
        "heading_path": heading_path,
        "title": revision.title,
        "section_title": sec_title,
        "body_text": body_text,
        "section_text": section_text,
        "is_heading_only": is_heading_only,
        "audience": audience,
        "customer_status": customer_status,
        "knowledge_type": ktype,
        "unit_kind": rev_meta.unit_kind if rev_meta else "rule",
        "authority_level": auth_level,
        "valid_from": (sec_meta.valid_from if sec_meta and sec_meta.valid_from is not None else (rev_meta.valid_from if rev_meta else None)),
        "valid_until": (sec_meta.valid_until if sec_meta and sec_meta.valid_until is not None else (rev_meta.valid_until if rev_meta else None)),
        "en_text": sec_meta.en_text if sec_meta else None,
        "is_en_verified": bool(sec_meta.is_en_verified) if sec_meta else False,
        "evidence_ref": evidence_ref,
        "evidence_refs": evidence_refs,
        "redline_companions": redline_companions,
    }


def search_sections(
    db,
    identity: dict,
    query: str,
    *,
    library_ids: list[int] | None = None,
    library_category: str | None = None,
    knowledge_types: list[str] | None = None,
    audiences: list[str] | None = None,
    markets: list[str] | None = None,
    top_k: int = 8,
    audit_action: str | None = "agent_search",
) -> dict:
    """Unified section-level retrieval with redline companions pinned first and evidence_refs."""
    _require_platform(identity, "knowledge:read")
    clean_query = (query or "").strip()
    from app.knowledge import retrieval, sections as knowledge_sections

    generation = knowledge_sections.current_generation(db)
    if not clean_query:
        return {"items": [], "redlines": [], "evidence_refs": [], "generation": generation}

    safe_top_k = max(1, min(int(top_k or 8), 20))
    filters: dict = {}
    if library_ids is not None:
        filters["library_ids"] = list(library_ids)
    if library_category:
        filters["library_category"] = library_category
    if knowledge_types:
        filters["knowledge_types"] = list(knowledge_types)
    if audiences:
        filters["audiences"] = list(audiences)
    if markets:
        filters["markets"] = list(markets)

    raw_hits = retrieval.search(
        db,
        identity,
        clean_query,
        filters=filters,
        limit=safe_top_k,
        purpose="agent",
        include_section_text=False,
        include_redline_section_text=True,
        include_managed=False,
    )

    items: list[dict] = []
    redlines: list[dict] = []
    evidence_refs: list[dict] = []
    for hit in raw_hits:
        ref_str = f"knowledge:{hit['document_id']}:{hit['revision_id']}:{hit['section_index']}"
        is_rl = bool(hit.get("is_redline_companion") or hit.get("audience") == "redline")
        if is_rl:
            stub = {k: hit[k] for k in _REDLINE_ITEM_STUB_KEYS if k in hit}
            stub["evidence_ref"] = ref_str
            rl_src = {**hit, "evidence_ref": ref_str}
            rl_entry = _slim_redline_entry(
                rl_src,
                allow_full_text=(len(redlines) < 3 and isinstance(hit.get("section_text"), str) and hit["section_text"] != ""),
            )
            if rl_entry.get("section_text_truncated"):
                stub["section_text_truncated"] = True
            items.append(stub)
            redlines.append(rl_entry)
        else:
            entry = {k: v for k, v in hit.items() if k != "section_text"}
            entry["evidence_ref"] = ref_str
            items.append(entry)
        evidence_refs.append({
            "evidence_ref": ref_str,
            "content_hash": hit["content_hash"],
            "evidence_content_hash": hit["content_hash"],
            "audience": hit["audience"],
            "authority_level": hit["authority_level"],
            "freshness": "current",
        })

    if audit_action and items:
        detail = {
            "query": clean_query[:128],
            "result_count": len(items),
            "redline_count": len(redlines),
            "section_refs": [item["evidence_ref"] for item in items],
        }
        _audit(db, identity, items[0]["library_id"], audit_action, "search", None, detail=detail)
        db.commit()

    res_payload: dict = {
        "items": items,
        "redlines": redlines,
        "evidence_refs": evidence_refs,
        "generation": generation,
    }
    if any(rl.get("section_text_truncated") for rl in redlines):
        res_payload["truncated"] = True
    return res_payload


def search_published(
    db,
    identity: dict,
    query: str,
    *,
    limit: int = 20,
    audit_action: str | None = None,
    knowledge_type: str | None = None,
    unit_kind: str | None = None,
    audience: str | None = None,
    library_id: int | None = None,
    include_managed: bool = False,
) -> list[dict]:
    _require_platform(identity, "knowledge:read")
    clean_query = query.strip()
    if not clean_query:
        return []
    limit = max(1, min(int(limit), 20))
    from app.knowledge import retrieval

    filters: dict = {}
    if knowledge_type:
        filters["knowledge_type"] = knowledge_type
    if unit_kind:
        filters["unit_kind"] = unit_kind
    if audience:
        filters["audience"] = audience
    if library_id is not None:
        filters["library_id"] = library_id

    purpose = "assistant" if audit_action and "assistant" in audit_action else (
        "whatsapp" if audit_action and "whatsapp" in audit_action else (audit_action or "workbench")
    )
    raw_hits = retrieval.search(
        db,
        identity,
        clean_query,
        filters=filters,
        limit=max(limit * 3, 20),
        purpose=purpose,
        include_section_text=False,
        include_managed=include_managed,
    )

    deduped: list[dict] = []
    seen_docs: set[int] = set()
    primary_hits = [item for item in raw_hits if not item.get("is_redline_companion")]
    companion_hits = [item for item in raw_hits if item.get("is_redline_companion")]
    for item in [*primary_hits, *companion_hits]:
        doc_id = item["document_id"]
        if doc_id in seen_docs:
            continue
        seen_docs.add(doc_id)
        deduped.append(
            {
                **item,
                "summary": item["snippet"],
            }
        )
        if len(deduped) >= limit:
            break

    if audit_action and deduped:
        if purpose in {"whatsapp", "assistant"}:
            detail = {
                "query_length": len(clean_query),
                "query_hash": hashlib.sha256(clean_query.encode("utf-8")).hexdigest(),
                "result_count": len(deduped),
            }
        else:
            detail = {
                "query": clean_query[:128],
                "result_count": len(deduped),
                "document_ids": [row["document_id"] for row in deduped],
            }
        _audit(db, identity, deduped[0]["library_id"], audit_action, "search", None, detail=detail)
        db.commit()
    return deduped
