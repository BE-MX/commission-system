"""Manage notes within the same live employee scope as customer access."""
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.auth.models import ArkUser
from app.core.time import beijing_now
from app.portal import admin_service as admin
from app.portal.domain import content_hash, require_version
from app.portal.errors import reject
from app.portal.models import CommandReceipt, CustomerNote, CustomerNoteRevision


def _view(note, author, editor=None, revoker=None):
    return {"id": note.public_id, "content": note.content, "status": note.status,
            "row_version": note.row_version, "created_at": note.created_at,
            "author": author or f"员工 {note.created_by}",
            "updated_at": note.updated_at if note.updated_by else None,
            "editor": (editor or f"员工 {note.updated_by}") if note.updated_by else None,
            "revoked_at": note.revoked_at,
            "revoker": (revoker or f"员工 {note.revoked_by}") if note.revoked_by else None}


def latest_notes(db, access_ids):
    if not access_ids:
        return {}
    ranked = select(
        CustomerNote.access_id.label("access_id"), CustomerNote.id.label("note_id"),
        func.row_number().over(partition_by=CustomerNote.access_id, order_by=CustomerNote.id.desc()).label("rank"),
        func.count().over(partition_by=CustomerNote.access_id).label("total"),
    ).where(CustomerNote.access_id.in_(access_ids), CustomerNote.status == "active").subquery()
    query = (select(CustomerNote, ArkUser.real_name, ranked.c.total)
             .join(ranked, ranked.c.note_id == CustomerNote.id)
             .outerjoin(ArkUser, ArkUser.id == CustomerNote.created_by).where(ranked.c.rank == 1))
    return {note.access_id: {"count": total, "latest": {
        "id": note.public_id, "content": note.content, "created_at": note.created_at,
        "author": name or f"员工 {note.created_by}",
    }} for note, name, total in db.execute(query)}


def notes_for_access(db, access):
    editor, revoker = aliased(ArkUser), aliased(ArkUser)
    query = (select(CustomerNote, ArkUser.real_name, editor.real_name, revoker.real_name)
             .outerjoin(ArkUser, ArkUser.id == CustomerNote.created_by)
             .outerjoin(editor, editor.id == CustomerNote.updated_by)
             .outerjoin(revoker, revoker.id == CustomerNote.revoked_by)
             .where(CustomerNote.access_id == access.id).order_by(CustomerNote.id.desc()))
    return [_view(*row) for row in db.execute(query)]


def _target(db, access, public_id):
    note = db.scalar(select(CustomerNote).where(
        CustomerNote.access_id == access.id, CustomerNote.public_id == str(public_id))
        .execution_options(populate_existing=True))
    if note is None:
        reject("RESOURCE_NOT_FOUND", "注意事项不存在或不在当前授权范围内。", 404)
    return note


def create(db, actor_id, access_id, command_key, body):
    actor = admin.begin(db, actor_id)
    access = admin.scoped_access(db, access_id, actor)
    action, key = "customer_note.create", str(command_key)
    digest = content_hash({"actor_id": actor["id"], "content": body.content})
    receipt = db.scalar(select(CommandReceipt).where(CommandReceipt.action == action,
        CommandReceipt.object_public_id == access.public_id, CommandReceipt.command_key == key))
    if receipt is not None:
        if receipt.payload_hash != digest:
            reject("IDEMPOTENCY_CONFLICT", "同一操作标识已用于其他内容，请重新核对。", 409)
        return {**receipt.result_reference_json, "replayed": True}
    note = CustomerNote(access_id=access.id, content=body.content, created_by=actor["id"])
    db.add(note)
    db.flush()
    result = {"id": note.public_id, "row_version": note.row_version}
    db.add(CommandReceipt(action=action, object_public_id=access.public_id, command_key=key,
        payload_hash=digest, result_reference_json=result, first_actor_type="employee",
        first_actor_id=actor["id"], completed_at=beijing_now()))
    db.flush()
    return {**result, "replayed": False}


def change(db, actor_id, access_id, note_id, expected, *, body=None):
    actor = admin.begin(db, actor_id)
    access = admin.scoped_access(db, access_id, actor)
    note = _target(db, access, note_id)
    require_version(note.row_version, expected)
    if note.status != "active":
        reject("NOTE_REVOKED", "这条注意事项已撤销，请刷新详情。", 409)
    now = beijing_now()
    if body is None:
        note.status = "revoked"
        note.revoked_by = actor["id"]
        note.revoked_at = now
    elif note.content == body.content:
        return {"id": note.public_id, "row_version": note.row_version}
    else:
        db.add(CustomerNoteRevision(note_id=note.id, note_version=note.row_version,
                                   content=note.content, changed_at=now, changed_by=actor["id"]))
        note.content = body.content
        note.updated_by = actor["id"]
        note.updated_at = now
    note.row_version += 1
    db.flush()
    return {"id": note.public_id, "row_version": note.row_version}


def history(db, actor_id, access_id, note_id):
    actor = admin.begin(db, actor_id, "portal_access:read")
    access = admin.scoped_access(db, access_id, actor)
    note = _target(db, access, note_id)
    query = (select(CustomerNoteRevision, ArkUser.real_name)
             .outerjoin(ArkUser, ArkUser.id == CustomerNoteRevision.changed_by)
             .where(CustomerNoteRevision.note_id == note.id)
             .order_by(CustomerNoteRevision.note_version.desc()))
    return {"items": [{"version": revision.note_version, "content": revision.content,
                       "changed_at": revision.changed_at, "editor": name or f"员工 {revision.changed_by}"}
                      for revision, name in db.execute(query)]}
