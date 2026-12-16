"""Knowledge use cases. HTTP and MCP adapters must both call this module."""

from __future__ import annotations

import hashlib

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


def get_published_document(db, identity: dict, document_id: int, *, audit_action: str | None = None) -> dict:
    _require_platform(identity, "knowledge:read")
    document = _document(db, identity, document_id, "read")
    if not document.published_revision_id:
        raise NotFoundError("published document not found")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == document.published_revision_id).first()
    if not revision:
        raise NotFoundError("published document not found")
    if audit_action:
        _audit(db, identity, document.library_id, audit_action, "document", document.id, revision.id)
        db.commit()
    return {
        "document_id": document.id,
        "revision_id": revision.id,
        "library_id": document.library_id,
        "title": revision.title,
        "content_json": revision.content_json,
        "content_text": revision.content_text,
        "version_no": revision.version_no,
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
) -> dict:
    """Read a published document section; returns 409 revision_superseded when revision is stale."""
    _require_platform(identity, "knowledge:read")
    document = _document(db, identity, document_id, "read")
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
    sec_meta = db.query(KnowledgeSectionMeta).filter(
        KnowledgeSectionMeta.revision_id == revision.id,
        KnowledgeSectionMeta.section_index == section_index,
    ).first()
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

    return {
        "document_id": document.id,
        "revision_id": revision.id,
        "version_no": revision.version_no,
        "library_id": document.library_id,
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
        "knowledge_type": rev_meta.knowledge_type if rev_meta else "general",
        "unit_kind": rev_meta.unit_kind if rev_meta else "rule",
        "authority_level": rev_meta.authority_level if rev_meta else "standard",
        "valid_from": (sec_meta.valid_from if sec_meta and sec_meta.valid_from is not None else (rev_meta.valid_from if rev_meta else None)),
        "valid_until": (sec_meta.valid_until if sec_meta and sec_meta.valid_until is not None else (rev_meta.valid_until if rev_meta else None)),
        "en_text": sec_meta.en_text if sec_meta else None,
        "is_en_verified": bool(sec_meta.is_en_verified) if sec_meta else False,
    }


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
