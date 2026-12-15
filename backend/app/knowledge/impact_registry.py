"""Strictly read-only downstream impact inspection for knowledge revisions (KH-6)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import inspect as sa_inspect

from app.auth.models import ArkUser
from app.customer.models import CustomerAccount, CustomerResearchTask
from app.knowledge import service
from app.knowledge.models import KnowledgeDisclosure, KnowledgeRevision
from app.mail_outreach.models import MailOutreachMessage, MailOutreachRevision
from app.whatsapp.assistant_models import WhatsAppAssistantRun


def _safe_int_set(values: Any) -> set[int]:
    out: set[int] = set()
    if not isinstance(values, list):
        return out
    for val in values:
        try:
            out.add(int(val))
        except (TypeError, ValueError):
            continue
    return out


def _ref_matches_revision(refs: Any, revision_id: int) -> bool:
    if not isinstance(refs, list):
        return False
    for item in refs:
        if not isinstance(item, dict):
            continue
        try:
            if int(item.get("revision_id")) == revision_id:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _has_table(db, table_name: str) -> bool:
    bind = db.get_bind()
    if bind is None:
        return False
    return bool(sa_inspect(bind).has_table(table_name))


def _record_owner(owners: dict[int, dict[str, Any]], user_id: int | None, username: str | None, real_name: str | None, domain: str) -> None:
    if not user_id:
        return
    entry = owners.setdefault(
        int(user_id),
        {
            "user_id": int(user_id),
            "username": username or "",
            "real_name": real_name or username or f"#{user_id}",
            "domains": [],
        },
    )
    if domain not in entry["domains"]:
        entry["domains"].append(domain)


def _inspect_mail_outreach(db, revision_id: int, owners: dict[int, dict[str, Any]]) -> dict[str, Any]:
    if not (
        _has_table(db, MailOutreachRevision.__tablename__)
        and _has_table(db, MailOutreachMessage.__tablename__)
    ):
        return {"count": 0, "mechanism": "knowledge_changed", "items": []}

    has_customer = _has_table(db, CustomerAccount.__tablename__)
    query = (
        db.query(
            MailOutreachMessage,
            MailOutreachRevision,
            CustomerAccount.display_name if has_customer else MailOutreachMessage.customer_id,
            ArkUser.username,
            ArkUser.real_name,
        )
        .join(MailOutreachMessage, MailOutreachMessage.id == MailOutreachRevision.message_id)
        .outerjoin(ArkUser, ArkUser.id == MailOutreachMessage.created_by)
    )
    if has_customer:
        query = query.outerjoin(CustomerAccount, CustomerAccount.id == MailOutreachMessage.customer_id)

    per_message: dict[int, dict[str, Any]] = {}
    for msg, mail_rev, cust_label, username, real_name in query.order_by(MailOutreachRevision.id.desc()).all():
        snapshot = mail_rev.evidence_snapshot_json or {}
        if revision_id not in _safe_int_set(snapshot.get("knowledge_version_ids")):
            continue
        is_current = msg.current_revision_id == mail_rev.id
        prev = per_message.get(msg.id)
        if prev is not None and (prev["is_current"] or not is_current):
            continue
        per_message[msg.id] = {
            "message_id": msg.id,
            "revision_id": mail_rev.id,
            "customer_id": msg.customer_id,
            "customer_name": cust_label if has_customer else f"客户 #{msg.customer_id}",
            "status": msg.status,
            "subject": mail_rev.subject,
            "is_current": is_current,
            "owner_user_id": msg.created_by,
            "owner_name": real_name or username or (f"#{msg.created_by}" if msg.created_by else ""),
            "created_at": mail_rev.created_at.isoformat() if mail_rev.created_at else None,
        }
        _record_owner(owners, msg.created_by, username, real_name, "mail_outreach")

    items = list(per_message.values())
    return {"count": len(items), "mechanism": "knowledge_changed", "items": items}


def _inspect_sales_research(db, revision_id: int, owners: dict[int, dict[str, Any]]) -> dict[str, Any]:
    if not _has_table(db, CustomerResearchTask.__tablename__):
        return {"count": 0, "mechanism": "citation_flagged", "items": []}

    has_customer = _has_table(db, CustomerAccount.__tablename__)
    query = db.query(
        CustomerResearchTask,
        CustomerAccount.display_name if has_customer else CustomerResearchTask.customer_id,
    )
    if has_customer:
        query = query.outerjoin(CustomerAccount, CustomerAccount.id == CustomerResearchTask.customer_id)

    matched: list[tuple[CustomerResearchTask, Any]] = []
    owner_ids: set[int] = set()
    for task, cust_label in query.order_by(CustomerResearchTask.id.desc()).all():
        refs = (task.result_json or {}).get("knowledge_references")
        if not _ref_matches_revision(refs, revision_id):
            continue
        matched.append((task, cust_label))
        owner_id = task.reviewed_by or task.created_by
        if owner_id:
            owner_ids.add(int(owner_id))

    user_map: dict[int, tuple[str | None, str | None]] = {}
    if owner_ids:
        for uid, uname, rname in db.query(ArkUser.id, ArkUser.username, ArkUser.real_name).filter(
            ArkUser.id.in_(owner_ids)
        ).all():
            user_map[int(uid)] = (uname, rname)

    items: list[dict[str, Any]] = []
    for task, cust_label in matched:
        owner_id = task.reviewed_by or task.created_by
        uname, rname = user_map.get(int(owner_id), (None, None)) if owner_id else (None, None)
        _record_owner(owners, owner_id, uname, rname, "sales_research")
        items.append({
            "task_id": task.id,
            "customer_id": task.customer_id,
            "customer_name": cust_label if has_customer else f"客户 #{task.customer_id}",
            "task_type": task.task_type,
            "task_status": task.task_status,
            "result_review_status": task.result_review_status,
            "owner_user_id": owner_id,
            "owner_name": rname or uname or (f"#{owner_id}" if owner_id else ""),
            "created_at": task.created_at.isoformat() if task.created_at else None,
        })
    return {"count": len(items), "mechanism": "citation_flagged", "items": items}


def _inspect_whatsapp_assistant(db, revision_id: int, owners: dict[int, dict[str, Any]]) -> dict[str, Any]:
    if not _has_table(db, WhatsAppAssistantRun.__tablename__):
        return {"count": 0, "mechanism": "KNOWLEDGE_CHANGED", "items": []}

    rows = (
        db.query(WhatsAppAssistantRun, ArkUser.username, ArkUser.real_name)
        .outerjoin(ArkUser, ArkUser.id == WhatsAppAssistantRun.requested_by)
        .order_by(WhatsAppAssistantRun.id.desc())
        .all()
    )
    items: list[dict[str, Any]] = []
    for run, username, real_name in rows:
        sources = (run.input_manifest or {}).get("knowledge_sources")
        if not _ref_matches_revision(sources, revision_id):
            continue
        _record_owner(owners, run.requested_by, username, real_name, "whatsapp_assistant")
        items.append({
            "run_uid": run.run_uid,
            "account_uid": run.account_uid,
            "status": run.status,
            "owner_user_id": run.requested_by,
            "owner_name": real_name or username or f"#{run.requested_by}",
            "created_at": run.created_at.isoformat() if run.created_at else None,
        })
    return {"count": len(items), "mechanism": "KNOWLEDGE_CHANGED", "items": items}


def get_revision_impact(db, identity: dict, revision_id: int) -> dict[str, Any]:
    """Summarize downstream references to a knowledge revision without mutating any state."""
    service._require_platform(identity, "knowledge:admin")
    rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if rev is None:
        raise service.NotFoundError("knowledge revision not found")
    doc = service._document(db, identity, rev.document_id, "admin")

    owners: dict[int, dict[str, Any]] = {}
    mail_outreach = _inspect_mail_outreach(db, rev.id, owners)
    sales_research = _inspect_sales_research(db, rev.id, owners)
    whatsapp_assistant = _inspect_whatsapp_assistant(db, rev.id, owners)
    active_disclosures = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.revision_id == rev.id,
        KnowledgeDisclosure.status == "active",
    ).count()

    return {
        "revision_id": rev.id,
        "document_id": doc.id,
        "document_title": doc.title,
        "version_no": rev.version_no,
        "read_only": True,
        "mail_outreach": mail_outreach,
        "sales_research": sales_research,
        "whatsapp_assistant": whatsapp_assistant,
        "whatsapp_reply": {
            "count": 0,
            "persisted_drafts": False,
            "active_disclosures": active_disclosures,
            "note": "WhatsApp 自动回复不持久化草稿，授权撤销即时生效",
        },
        "total_references": (
            mail_outreach["count"] + sales_research["count"] + whatsapp_assistant["count"]
        ),
        "owners_to_notify": sorted(owners.values(), key=lambda x: x["user_id"]),
    }
