"""Knowledge update queue: staff submissions and announcement/minutes extraction."""

from __future__ import annotations

import json
import logging

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.list_sort import apply_list_sort
from app.core.time import beijing_now
from app.knowledge import access, retrieval
from app.knowledge.models import KnowledgeDocument, KnowledgeLibrary, KnowledgeUpdateItem
from app.knowledge.service import (
    ConflictError,
    ForbiddenError,
    KnowledgeError,
    NotFoundError,
    ValidationError,
    _document,
)


logger = logging.getLogger("commission.knowledge.update_items")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


PRESET_NAME = "knowledge_update_extract"
MAX_SUGGESTED_REFS = 5
MAX_EXTRACTED_ITEMS = 50
UPDATE_STATUSES = frozenset({"open", "done", "ignored"})


class UpdateGenerationError(KnowledgeError):
    status_code = 502


def _require_admin(identity: dict) -> None:
    if not access.has_platform(identity, "knowledge:admin"):
        raise ForbiddenError("missing permission: knowledge:admin")


def _readable_document_ids(db: Session, identity: dict, items: list[KnowledgeUpdateItem]) -> set[int]:
    document_ids: set[int] = set()
    for item in items:
        if item.document_id is not None:
            document_ids.add(int(item.document_id))
        for ref in item.suggested_refs or []:
            if not isinstance(ref, dict) or ref.get("document_id") is None:
                continue
            try:
                document_ids.add(int(ref["document_id"]))
            except (TypeError, ValueError):
                continue
    if not document_ids:
        return set()
    rows = db.query(KnowledgeDocument.id, KnowledgeDocument.library_id).join(
        KnowledgeLibrary,
        KnowledgeLibrary.id == KnowledgeDocument.library_id,
    ).filter(
        KnowledgeDocument.id.in_(document_ids),
        KnowledgeDocument.deleted_at.is_(None),
        KnowledgeLibrary.deleted_at.is_(None),
        KnowledgeLibrary.status == "active",
    ).all()
    library_ids = {library_id for _, library_id in rows}
    readable_libraries = {
        library_id for library_id in library_ids
        if access.can(db, identity, library_id, "read")
    }
    return {document_id for document_id, library_id in rows if library_id in readable_libraries}


def _serialize(item: KnowledgeUpdateItem, readable_document_ids: set[int]) -> dict:
    suggested_refs = []
    for ref in item.suggested_refs or []:
        if not isinstance(ref, dict) or ref.get("document_id") is None:
            continue
        try:
            document_id = int(ref["document_id"])
        except (TypeError, ValueError):
            continue
        if document_id not in readable_document_ids:
            continue
        suggested_refs.append({
            "document_id": document_id,
            "section_index": ref.get("section_index"),
            "title": ref.get("title") or "",
        })
    return {
        "id": item.id,
        "source_type": item.source_type,
        "source_id": item.source_id,
        "document_id": item.document_id if item.document_id in readable_document_ids else None,
        "title": item.title,
        "content": item.content,
        "suggested_refs": suggested_refs,
        "status": item.status,
        "handle_note": item.handle_note,
        "created_by": item.created_by,
        "created_at": item.created_at,
        "handled_by": item.handled_by,
        "handled_at": item.handled_at,
    }


def _serialize_one(db: Session, identity: dict, item: KnowledgeUpdateItem) -> dict:
    return _serialize(item, _readable_document_ids(db, identity, [item]))


def _serialize_many(db: Session, identity: dict, items: list[KnowledgeUpdateItem]) -> list[dict]:
    readable_document_ids = _readable_document_ids(db, identity, items)
    return [_serialize(item, readable_document_ids) for item in items]


def list_items(
    db: Session,
    identity: dict,
    *,
    status: str | None = None,
    q: str = "",
    page: int = 1,
    page_size: int = 20,
    sort_field: str = "created_at",
    sort_order: str = "desc",
) -> dict:
    _require_admin(identity)
    if status and status not in UPDATE_STATUSES:
        raise ValidationError("invalid update-item status")
    query = db.query(KnowledgeUpdateItem)
    if status:
        query = query.filter(KnowledgeUpdateItem.status == status)
    clean_query = (q or "").strip()
    if clean_query:
        query = query.filter(or_(
            KnowledgeUpdateItem.title.contains(clean_query),
            KnowledgeUpdateItem.content.contains(clean_query),
        ))
    total = query.count()
    open_count = db.query(KnowledgeUpdateItem).filter(KnowledgeUpdateItem.status == "open").count()
    rows = apply_list_sort(
        query,
        sort_field,
        sort_order,
        {
            "source_type": KnowledgeUpdateItem.source_type,
            "title": KnowledgeUpdateItem.title,
            "status": KnowledgeUpdateItem.status,
            "created_at": KnowledgeUpdateItem.created_at,
            "handled_at": KnowledgeUpdateItem.handled_at,
        },
        default=(KnowledgeUpdateItem.created_at.desc(),),
        tie_breakers=(KnowledgeUpdateItem.id.desc(),),
    ).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": _serialize_many(db, identity, rows), "total": total, "open_count": open_count}


def get_item(db: Session, identity: dict, item_id: int) -> dict:
    _require_admin(identity)
    item = db.get(KnowledgeUpdateItem, item_id)
    if item is None:
        raise NotFoundError("待更新事项不存在")
    return _serialize_one(db, identity, item)


def submit_staff(
    db: Session,
    identity: dict,
    *,
    title: str,
    content: str,
    document_id: int | None = None,
) -> dict:
    if not access.has_platform(identity, "knowledge:read"):
        raise ForbiddenError("missing permission: knowledge:read")
    clean_title = (title or "").strip()
    clean_content = (content or "").strip()
    if not clean_title or not clean_content:
        raise ValidationError("标题和内容不能为空")
    if document_id is not None:
        document = _document(db, identity, document_id, "read")
        if document.node_type != "document":
            raise ValidationError("请关联知识文档")
    item = KnowledgeUpdateItem(
        source_type="staff",
        source_id=None,
        document_id=document_id,
        title=clean_title[:256],
        content=clean_content[:20000],
        suggested_refs=_suggested_refs(db, identity, f"{clean_title}\n{clean_content}"),
        status="open",
        created_by=access.user_id(identity),
        created_at=beijing_now(),
    )
    db.add(item)
    _commit(db)
    db.refresh(item)
    return _serialize_one(db, identity, item)


def mark_done(db: Session, identity: dict, item_id: int, *, handle_note: str | None = None) -> dict:
    _require_admin(identity)
    item = db.query(KnowledgeUpdateItem).filter_by(id=item_id).with_for_update().one_or_none()
    if item is None:
        raise NotFoundError("待更新事项不存在")
    if item.status != "open":
        raise ConflictError("该待更新事项已处理")
    item.status = "done"
    item.handle_note = ((handle_note or "").strip() or None)
    if item.handle_note:
        item.handle_note = item.handle_note[:512]
    item.handled_by = access.user_id(identity)
    item.handled_at = beijing_now()
    _commit(db)
    db.refresh(item)
    return _serialize_one(db, identity, item)


def ignore_item(db: Session, identity: dict, item_id: int, *, handle_note: str) -> dict:
    _require_admin(identity)
    note = (handle_note or "").strip()
    if not note:
        raise ValidationError("忽略时必须填写原因")
    item = db.query(KnowledgeUpdateItem).filter_by(id=item_id).with_for_update().one_or_none()
    if item is None:
        raise NotFoundError("待更新事项不存在")
    if item.status != "open":
        raise ConflictError("该待更新事项已处理")
    item.status = "ignored"
    item.handle_note = note[:512]
    item.handled_by = access.user_id(identity)
    item.handled_at = beijing_now()
    _commit(db)
    db.refresh(item)
    return _serialize_one(db, identity, item)


def _suggested_refs(db: Session, identity: dict, query: str) -> list[dict]:
    try:
        hits = retrieval.search(
            db,
            identity,
            query,
            limit=MAX_SUGGESTED_REFS,
            purpose="knowledge_update",
            include_section_text=False,
            include_managed=False,
        )
    except Exception as exc:
        # Suggestions are advisory; a retrieval failure must not discard a staff submission.
        logger.warning("Knowledge update suggested-ref lookup failed: %s", type(exc).__name__)
        print(f"[knowledge.update-items] suggested-ref lookup failed: {type(exc).__name__}", flush=True)
        db.rollback()
        return []
    refs: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for hit in hits or []:
        key = (int(hit["document_id"]), int(hit["section_index"]))
        if key in seen:
            continue
        seen.add(key)
        refs.append({
            "document_id": key[0],
            "section_index": key[1],
            "title": hit.get("title") or "",
        })
        if len(refs) >= MAX_SUGGESTED_REFS:
            break
    return refs


def _parse_extraction(content: object) -> list[dict]:
    raw = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("AI extraction did not return a JSON object")
        payload = json.loads(raw[start:end + 1])
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("AI extraction must contain an items array")
    cleaned: list[dict] = []
    for value in payload["items"][:MAX_EXTRACTED_ITEMS]:
        if not isinstance(value, dict):
            raise ValueError("AI extraction item must be an object")
        title_value = value.get("title")
        body_value = value.get("content")
        if not isinstance(title_value, str) or not isinstance(body_value, str):
            raise ValueError("AI extraction title and content must be strings")
        title = title_value.strip()
        body = body_value.strip()
        if not title or not body:
            raise ValueError("AI extraction item requires title and content")
        cleaned.append({"title": title[:256], "content": body[:20000]})
    return cleaned


def _extract(db: Session, identity: dict, *, source_type: str, title: str, text: str) -> list[dict]:
    from app.ai.service import chat

    task = (
        "请将公告正文中需要知识库更新的要点提炼为一条；没有知识要点时返回空 items。"
        if source_type == "announcement"
        else "请将周会原文中的每条明确决策分别提炼为一项知识更新。"
    )
    try:
        response = chat(
            db,
            PRESET_NAME,
            [{"role": "user", "content": json.dumps({
                "task": task,
                "source_type": source_type,
                "title": title,
                "text": text,
            }, ensure_ascii=False)}],
            caller_module="knowledge",
            caller_user_id=access.user_id(identity),
            snapshot_mode="metadata",
            prefer_json_output=True,
        )
        items = _parse_extraction(response.get("content"))
    except Exception as exc:
        logger.warning("Knowledge update extraction failed (%s): %s", source_type, type(exc).__name__)
        print(f"[knowledge.update-items] extraction failed ({source_type}): {type(exc).__name__}", flush=True)
        raise UpdateGenerationError("知识待更新提取失败，请稍后重试") from exc
    if source_type == "announcement" and len(items) > 1:
        raise UpdateGenerationError("公告知识更新提取结果应为空或一条")
    if source_type == "minutes" and not items:
        raise UpdateGenerationError("未从纪要中提取到明确决策，请确认纪要内容后重试")
    return items


def _existing(db: Session, source_type: str, source_id: int) -> list[KnowledgeUpdateItem]:
    return db.query(KnowledgeUpdateItem).filter_by(source_type=source_type, source_id=source_id).order_by(
        KnowledgeUpdateItem.id
    ).all()


def _end_read_snapshot(db: Session) -> None:
    """End the extraction transaction before locking the source row.

    MySQL REPEATABLE READ fixes the read view at the first plain read. Retrieval
    during extraction would otherwise pin a snapshot older than a concurrent
    generator's insert. After this commit the source-row lock (a locking read)
    comes first, so the duplicate check below sees every committed row without
    taking gap locks that could deadlock unrelated sources.
    """
    _commit(db)


def _prepare_extracted(db: Session, identity: dict, items: list[dict]) -> list[dict]:
    return [{
        **value,
        "suggested_refs": _suggested_refs(db, identity, f"{value['title']}\n{value['content']}"),
    } for value in items]


def _insert_extracted(
    db: Session,
    identity: dict,
    *,
    source_type: str,
    source_id: int,
    items: list[dict],
) -> list[KnowledgeUpdateItem]:
    created = []
    for value in items:
        item = KnowledgeUpdateItem(
            source_type=source_type,
            source_id=source_id,
            title=value["title"],
            content=value["content"],
            suggested_refs=value["suggested_refs"],
            status="open",
            created_by=access.user_id(identity),
            created_at=beijing_now(),
        )
        db.add(item)
        created.append(item)
    _commit(db)
    for item in created:
        db.refresh(item)
    return created


def generate_from_announcement(
    db: Session,
    identity: dict,
    *,
    source_id: int,
    document_id: int,
    title: str,
    text: str,
) -> list[dict]:
    from app.announcement.models import Announcement

    existing = _existing(db, "announcement", source_id)
    if existing:
        _commit(db)
        return _serialize_many(db, identity, existing)
    items = _extract(db, identity, source_type="announcement", title=title, text=text)
    items = _prepare_extracted(db, identity, items)
    _end_read_snapshot(db)
    announcement = db.query(Announcement).filter_by(document_id=document_id).with_for_update().one_or_none()
    if announcement is None or announcement.withdrawn_at is not None:
        _commit(db)
        return []
    existing = _existing(db, "announcement", source_id)
    if existing:
        _commit(db)
        return _serialize_many(db, identity, existing)
    return _serialize_many(db, identity, _insert_extracted(
        db, identity, source_type="announcement", source_id=source_id, items=items,
    ))


def generate_from_announcement_background(
    *,
    source_id: int,
    document_id: int,
    title: str,
    text: str,
    identity: dict,
) -> None:
    """Run after the announcement transaction commits; never affect publication."""
    try:
        with SessionLocal() as db:
            generate_from_announcement(
                db,
                identity,
                source_id=source_id,
                document_id=document_id,
                title=title,
                text=text,
            )
    except Exception as exc:
        logger.warning("Announcement knowledge update task failed (%s/%s): %s", document_id, source_id, type(exc).__name__)
        print(f"[knowledge.update-items] announcement task failed ({document_id}/{source_id}): {type(exc).__name__}", flush=True)


def generate_from_minutes(db: Session, identity: dict, minutes_id: int) -> dict:
    from app.insight.models import MeetingMinutes

    minutes = db.get(MeetingMinutes, minutes_id)
    if minutes is None:
        raise NotFoundError("纪要不存在")
    permissions = set(identity.get("permissions") or [])
    if not access.is_super_admin(identity) and access.user_id(identity) != minutes.uploaded_by and not permissions.intersection({
        "insight_minutes:write", "insight:admin", "knowledge:admin",
    }):
        raise ForbiddenError("只有上传人、纪要管理员或知识管理员可以生成知识待更新")
    if minutes.status != "published":
        raise ConflictError("纪要发布后才能生成知识待更新")
    existing = _existing(db, "minutes", minutes_id)
    if existing:
        _commit(db)
        return {"created": 0, "items": _serialize_many(db, identity, existing)}
    items = _extract(db, identity, source_type="minutes", title=minutes.title, text=minutes.original_text)
    items = _prepare_extracted(db, identity, items)
    _end_read_snapshot(db)
    minutes = db.query(MeetingMinutes).filter_by(id=minutes_id).with_for_update().one_or_none()
    if minutes is None or minutes.status != "published":
        _commit(db)
        return {"created": 0, "items": []}
    existing = _existing(db, "minutes", minutes_id)
    if existing:
        _commit(db)
        return {"created": 0, "items": _serialize_many(db, identity, existing)}
    created = _insert_extracted(db, identity, source_type="minutes", source_id=minutes_id, items=items)
    return {"created": len(created), "items": _serialize_many(db, identity, created)}
