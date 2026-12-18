"""Authorized HTTP endpoints for the native knowledge base."""

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import require_any_permission, require_permission
from app.core.database import get_db
from app.core.response import ok
from app.knowledge import (
    asset_service,
    catalog,
    disclosure_service,
    impact_registry,
    lifecycle_service,
    metadata_service,
    service,
    update_item_service,
    visibility_service,
)
from app.knowledge import image_service
from app.knowledge.schemas import (
    DisclosureApproveInput,
    DisclosureBlockInput,
    DisclosureImportInput,
    DisclosureReturnInput,
    DocumentCreate,
    DocumentSave,
    LibraryCreate,
    LibraryUpdate,
    MemberInput,
    MembersReplace,
    RevertInput,
    ReviewInput,
    RevisionMetaUpdateInput,
    TaintInput,
    UpdateItemCreate,
    UpdateItemHandle,
    WithdrawInput,
)
from app.knowledge.ai_schemas import AiJobCreate, AiProfileInput, AiProfileTestInput
from app.knowledge import ai_job_service, ai_profile_service


router = APIRouter()
UPLOAD_CHUNK_BYTES = 1024 * 1024
READ = ("knowledge:read", "knowledge:write", "knowledge:review", "knowledge:admin")
WRITE = ("knowledge:write", "knowledge:admin")
REVIEW = ("knowledge:review", "knowledge:admin")
AI_WRITE = ("knowledge_ai:write", "knowledge_ai:admin")


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.InvalidMembersError as exc:
        raise HTTPException(exc.status_code, {
            "message": str(exc),
            "invalid_user_ids": exc.invalid_user_ids,
        }) from exc
    except service.KnowledgeError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def _library(row):
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "category": row.category,
        "visibility": row.visibility,
        "status": row.status,
    }


def _document(row):
    return {"id": row.id, "library_id": row.library_id, "parent_id": row.parent_id, "node_type": row.node_type, "title": row.title, "status": row.status}


def _approval(row):
    return {"id": row.id, "document_id": row.document_id, "revision_id": row.revision_id, "status": row.status, "remark": row.remark}


async def _read_image(upload: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    limit = image_service.max_upload_bytes()
    try:
        while True:
            chunk = await upload.read(min(UPLOAD_CHUNK_BYTES, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise HTTPException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    f"图片不能超过 {limit // image_service.MEBIBYTE}MiB",
                )
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        await upload.close()


@router.get("/catalog")
def get_catalog(
    library_ids: list[int] | None = Query(default=None),
    knowledge_types: list[str] | None = Query(default=None),
    markets: list[str] | None = Query(default=None),
    include_sections: bool = Query(default=True),
    max_docs: int = Query(default=200, ge=1, le=200),
    cursor: str | None = Query(default=None, max_length=32),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*READ)),
):
    return ok(_call(
        catalog.list_catalog,
        db,
        user,
        library_ids=library_ids,
        knowledge_types=knowledge_types,
        markets=markets,
        include_sections=include_sections,
        max_docs=max_docs,
        cursor=cursor,
    ))


@router.get("/libraries")
def list_libraries(db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*READ))):
    return ok(_call(service.list_libraries, db, user))


@router.post("/libraries")
def create_library(payload: LibraryCreate, db: Session = Depends(get_db), user: dict = Depends(require_permission("knowledge:admin"))):
    return ok(_library(_call(
        service.create_library,
        db,
        user,
        name=payload.name,
        category=payload.category,
        description=payload.description,
        visibility=payload.visibility,
    )))


@router.get("/libraries/{library_id}")
def get_library(library_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*READ))):
    return ok(_call(service.get_library, db, user, library_id))


@router.patch("/libraries/{library_id}")
def update_library(
    library_id: int,
    payload: LibraryUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_library(_call(
        service.update_library,
        db,
        user,
        library_id,
        name=payload.name,
        description=payload.description,
        visibility=payload.visibility,
    )))


@router.delete("/libraries/{library_id}")
def delete_library(library_id: int, db: Session = Depends(get_db), user: dict = Depends(require_permission("knowledge:admin"))):
    return ok(_call(service.delete_library, db, user, library_id))


@router.put("/libraries/{library_id}/members")
def replace_members(library_id: int, payload: MembersReplace, db: Session = Depends(get_db), user: dict = Depends(require_permission("knowledge:admin"))):
    return ok(_call(service.replace_members, db, user, library_id, [item.model_dump() for item in payload.members]))


@router.post("/libraries/{library_id}/members")
def add_member(library_id: int, payload: MemberInput, db: Session = Depends(get_db), user: dict = Depends(require_permission("knowledge:admin"))):
    return ok(_call(service.add_member, db, user, library_id, payload.user_id, payload.role))


@router.get("/libraries/{library_id}/members")
def list_members(library_id: int, db: Session = Depends(get_db), user: dict = Depends(require_permission("knowledge:admin"))):
    return ok(_call(service.list_members, db, user, library_id))


@router.get("/libraries/{library_id}/member-candidates")
def search_member_candidates(
    library_id: int,
    q: str = Query(default="", max_length=50),
    limit: int = Query(default=20, ge=1, le=20),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(service.search_member_candidates, db, user, library_id, q, limit=limit))


@router.get("/libraries/{library_id}/tree")
def get_tree(library_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*READ))):
    return ok(_call(service.get_tree, db, user, library_id))


@router.post("/libraries/{library_id}/documents")
def create_document(library_id: int, payload: DocumentCreate, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*WRITE))):
    if payload.node_type == "folder":
        row = _call(service.create_folder, db, user, library_id, title=payload.title, parent_id=payload.parent_id)
    else:
        if payload.content is None:
            raise HTTPException(422, "document content is required")
        row = _call(service.create_document, db, user, library_id, title=payload.title, content=payload.content, parent_id=payload.parent_id)
    return ok(_document(row))


@router.post("/libraries/{library_id}/assets")
async def upload_image(
    library_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*WRITE, 'announcement:write', 'announcement:admin')),
):
    content = await _read_image(file)
    try:
        row = _call(
            asset_service.create_image_asset,
            db,
            user,
            library_id,
            original_name=file.filename or "image",
            mime_type=file.content_type or "application/octet-stream",
            content=content,
        )
    except (image_service.ImageValidationError, image_service.ImageStorageError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return ok({
        "id": row.id,
        "mime_type": row.mime_type,
        "file_size": row.file_size,
        "width": row.width,
        "height": row.height,
        "alt": "",
        "caption": "",
    })


@router.get("/assets/{asset_id}/content")
def read_image(
    asset_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*READ, 'announcement:read', 'announcement:write', 'announcement:admin')),
):
    row = _call(asset_service.get_image_asset, db, user, asset_id)
    path = image_service.resolve_private_path(row.storage_path)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "knowledge image not found")
    return FileResponse(
        path,
        media_type=row.mime_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/assets/{asset_id}")
def delete_image(
    asset_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*WRITE, 'announcement:write', 'announcement:admin')),
):
    return ok(_call(asset_service.delete_temporary_image, db, user, asset_id))


@router.get("/documents/{document_id}")
def get_document(document_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*READ))):
    return ok(_call(service.get_document, db, user, document_id))


@router.put("/documents/{document_id}")
def save_document(document_id: int, payload: DocumentSave, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*WRITE))):
    row = _call(service.save_document, db, user, document_id, title=payload.title, content=payload.content)
    return ok({"id": row.id, "document_id": row.document_id, "version_no": row.version_no})


@router.delete("/documents/{document_id}")
def delete_document(document_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*WRITE))):
    return ok(_call(service.delete_node, db, user, document_id))


@router.post("/documents/{document_id}/submit")
def submit_document(document_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*WRITE))):
    return ok(_approval(_call(service.submit_document, db, user, document_id)))


@router.get("/approvals")
def list_approvals(db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*REVIEW))):
    return ok(_call(service.list_approvals, db, user))


@router.get("/approvals/{approval_id}")
def get_approval(approval_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*REVIEW))):
    return ok(_call(service.get_approval_detail, db, user, approval_id))


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: int, payload: ReviewInput, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*REVIEW))):
    return ok(_approval(_call(
        service.approve_request,
        db,
        user,
        approval_id,
        remark=payload.remark,
        confirm_cross_library_sources=payload.confirm_cross_library_sources,
        approve_disclosures=payload.approve_disclosures,
        disclosure_overrides=[item.model_dump() for item in payload.disclosure_overrides],
    )))


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: int, payload: ReviewInput, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*REVIEW))):
    return ok(_approval(_call(service.reject_request, db, user, approval_id, remark=payload.remark or "")))


@router.get("/documents/{document_id}/sections/{section_index}")
def get_document_section(
    document_id: int,
    section_index: int,
    revision_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*READ)),
):
    return ok(_call(service.get_document_section, db, user, document_id, section_index, revision_id=revision_id))


@router.get("/search")
def search(
    q: str = Query(min_length=1, max_length=128),
    knowledge_type: str | None = Query(default=None, max_length=64),
    unit_kind: str | None = Query(default=None, max_length=32),
    audience: str | None = Query(default=None, max_length=32),
    library_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=20, ge=1, le=20),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*READ)),
):
    return ok(_call(
        service.search_published,
        db,
        user,
        q,
        limit=limit,
        knowledge_type=knowledge_type,
        unit_kind=unit_kind,
        audience=audience,
        library_id=library_id,
        include_managed=True,
    ))


@router.get("/update-items")
def list_update_items(
    status: str | None = Query(default=None, max_length=16),
    q: str = Query(default="", max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_field: str = Query(default="created_at", max_length=32),
    sort_order: str = Query(default="desc", max_length=8),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(
        update_item_service.list_items,
        db,
        user,
        status=status,
        q=q,
        page=page,
        page_size=page_size,
        sort_field=sort_field,
        sort_order=sort_order,
    ))


@router.post("/update-items")
def create_update_item(
    payload: UpdateItemCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*READ)),
):
    return ok(_call(update_item_service.submit_staff, db, user, **payload.model_dump()))


@router.get("/update-items/{item_id}")
def get_update_item(
    item_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(update_item_service.get_item, db, user, item_id))


@router.post("/update-items/{item_id}/done")
def done_update_item(
    item_id: int,
    payload: UpdateItemHandle | None = None,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(
        update_item_service.mark_done,
        db,
        user,
        item_id,
        handle_note=payload.handle_note if payload else None,
    ))


@router.post("/update-items/{item_id}/ignore")
def ignore_update_item(
    item_id: int,
    payload: UpdateItemHandle,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(update_item_service.ignore_item, db, user, item_id, handle_note=payload.handle_note))


@router.get("/meta-options")
def get_meta_options(
    owner_q: str | None = Query(default=None, max_length=100),
    owner_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*READ)),
):
    return ok(_call(metadata_service.get_metadata_options, db, user, owner_query=owner_q, include_owner_id=owner_id))


@router.get("/revisions/{revision_id}/meta")
def get_revision_meta(revision_id: int, db: Session = Depends(get_db), user: dict = Depends(require_any_permission(*WRITE))):
    return ok(_call(metadata_service.get_revision_meta, db, user, revision_id))


@router.put("/revisions/{revision_id}/meta")
def put_revision_meta(
    revision_id: int,
    payload: RevisionMetaUpdateInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*WRITE)),
):
    return ok(_call(metadata_service.put_revision_meta, db, user, revision_id, payload.model_dump(exclude_unset=True)))


@router.get("/disclosures")
def list_disclosures(
    status_filter: str | None = Query(default=None, alias="status", max_length=16),
    include_retired: bool = Query(default=False),
    document_id: int | None = Query(default=None, gt=0),
    library_id: int | None = Query(default=None, gt=0),
    keyword: str | None = Query(default=None, max_length=120),
    sort_field: str | None = Query(default=None, max_length=32),
    sort_order: str | None = Query(default=None, max_length=8),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_disclosure:review")),
):
    return ok(_call(
        disclosure_service.list_disclosures,
        db,
        user,
        status_filter=status_filter,
        include_retired=include_retired,
        document_id=document_id,
        library_id=library_id,
        keyword=keyword,
        sort_field=sort_field,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    ))


@router.post("/disclosures/import")
def import_disclosures(
    payload: DisclosureImportInput | None = Body(default=None),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_disclosure:review")),
):
    _ = payload
    return ok(_call(disclosure_service.import_disclosures_from_profile, db, user))


@router.post("/disclosures/{disclosure_id}/approve")
def approve_disclosure(
    disclosure_id: int,
    payload: DisclosureApproveInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_disclosure:review")),
):
    return ok(_call(
        disclosure_service.approve_disclosure,
        db,
        user,
        disclosure_id,
        section_index=payload.section_index,
        is_shareable=payload.is_shareable,
        has_price_authority=payload.has_price_authority,
        aliases=payload.aliases,
        valid_until=payload.valid_until,
        applicability=payload.applicability,
    ))


@router.post("/disclosures/{disclosure_id}/return")
def return_disclosure(
    disclosure_id: int,
    payload: DisclosureReturnInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_disclosure:review")),
):
    return ok(_call(disclosure_service.return_disclosure, db, user, disclosure_id, return_note=payload.return_note))


@router.post("/disclosures/{disclosure_id}/block")
def block_disclosure(
    disclosure_id: int,
    payload: DisclosureBlockInput = DisclosureBlockInput(),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_disclosure:review")),
):
    return ok(_call(disclosure_service.block_disclosure, db, user, disclosure_id, return_note=payload.return_note))


@router.post("/documents/{document_id}/withdraw")
def withdraw_document(
    document_id: int,
    payload: WithdrawInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(lifecycle_service.withdraw_document, db, user, document_id, reason=payload.reason))


@router.post("/documents/{document_id}/revert")
def revert_document(
    document_id: int,
    payload: RevertInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(lifecycle_service.revert_document, db, user, document_id, revision_id=payload.revision_id))


@router.get("/documents/{document_id}/revisions")
def list_document_revisions(
    document_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(lifecycle_service.list_document_revisions, db, user, document_id))


@router.post("/revisions/{revision_id}/taint")
def taint_revision(
    revision_id: int,
    payload: TaintInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(lifecycle_service.flag_revision_tainted, db, user, revision_id, reason=payload.reason))


@router.delete("/revisions/{revision_id}/taint")
def untaint_revision(
    revision_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(lifecycle_service.unflag_revision_tainted, db, user, revision_id))


@router.get("/revision-flags")
def list_revision_flags(
    document_id: int | None = Query(default=None, gt=0),
    flag: str | None = Query(default=None, max_length=16),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(lifecycle_service.list_revision_flags, db, user, document_id=document_id, flag=flag))


@router.get("/revisions/{revision_id}/impact")
def get_revision_impact(
    revision_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(impact_registry.get_revision_impact, db, user, revision_id))


@router.get("/ai-profiles")
def list_ai_profiles(
    target_library_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*AI_WRITE)),
):
    return ok(_call(
        ai_profile_service.list_profiles,
        db,
        user,
        target_library_id=target_library_id,
    ))


@router.get("/ai-profiles/preset-candidates")
def ai_preset_candidates(
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(ai_profile_service.list_preset_candidates, db, user))


@router.get("/ai-profiles/library-candidates")
def ai_library_candidates(
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(ai_profile_service.list_library_candidates, db, user))


@router.post("/ai-profiles")
def create_ai_profile(
    payload: AiProfileInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(ai_profile_service.create_profile, db, user, payload.model_dump()))


@router.put("/ai-profiles/{profile_id}")
def update_ai_profile(
    profile_id: int,
    payload: AiProfileInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(ai_profile_service.update_profile, db, user, profile_id, payload.model_dump()))


@router.delete("/ai-profiles/{profile_id}")
def delete_ai_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(ai_profile_service.delete_profile, db, user, profile_id))


@router.get("/ai-profiles/{profile_id}/logs")
def ai_profile_logs(
    profile_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(ai_profile_service.list_profile_logs, db, user, profile_id))


@router.post("/ai-profiles/{profile_id}/retrieval-preview")
def ai_retrieval_preview(
    profile_id: int,
    payload: AiProfileTestInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(
        ai_job_service.preview_retrieval,
        db,
        user,
        profile_id,
        payload.target_library_id,
        payload.sample_text,
    ))


@router.post("/ai-profiles/{profile_id}/test")
def ai_profile_test(
    profile_id: int,
    payload: AiProfileTestInput,
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge_ai:admin")),
):
    return ok(_call(
        ai_profile_service.test_profile_connection,
        db,
        user,
        profile_id,
        payload.target_library_id,
        payload.sample_text,
    ))


@router.post("/documents/{document_id}/ai-jobs")
def create_ai_job(
    document_id: int,
    payload: AiJobCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*AI_WRITE)),
):
    row = _call(
        ai_job_service.create_job,
        db,
        user,
        document_id,
        **payload.model_dump(),
    )
    return ok(ai_job_service.serialize_job(db, row))


@router.get("/documents/{document_id}/ai-jobs")
def list_ai_jobs(
    document_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*AI_WRITE)),
):
    return ok(_call(ai_job_service.list_document_jobs, db, user, document_id))


@router.get("/ai-jobs/{job_id}")
def get_ai_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*AI_WRITE)),
):
    return ok(_call(ai_job_service.get_job, db, user, job_id))


@router.post("/ai-jobs/{job_id}/cancel")
def cancel_ai_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*AI_WRITE)),
):
    return ok(_call(ai_job_service.cancel_job, db, user, job_id))


@router.post("/ai-jobs/{job_id}/apply")
def apply_ai_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(require_any_permission(*AI_WRITE)),
):
    return ok(_call(ai_job_service.apply_job, db, user, job_id))


@router.get("/admin/visibility")
def get_admin_visibility(
    user_id: int | None = Query(default=None, gt=0),
    user_q: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
    user: dict = Depends(require_permission("knowledge:admin")),
):
    return ok(_call(visibility_service.get_visibility_diagnosis, db, user, target_user_id=user_id, user_query=user_q))
