"""Strictly read-only downstream impact inspection for knowledge revisions (KH-6)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, inspect as sa_inspect, or_, text

from app.auth.models import ArkUser
from app.customer.access_service import CustomerAccessDenied, require_customer_access
from app.customer.models import CustomerAccount, CustomerResearchTask
from app.knowledge import access, service
from app.knowledge.models import KnowledgeDisclosure, KnowledgeRevision
from app.mail_outreach.models import MailOutreachMessage, MailOutreachRevision
from app.whatsapp.assistant_models import WhatsAppAssistantRun

_MAIL_READ_PERMS = frozenset({"mail_outreach:read", "mail_outreach:write", "mail_outreach:admin"})
_SALES_READ_PERMS = frozenset({"sales_automation:read", "sales_automation:write", "sales_automation:admin"})
_WA_ADMIN_PERMS = frozenset({"whatsapp:admin", "client_desk:admin", "client_desk:read_all"})
_WA_SELF_PERMS = frozenset({"whatsapp:read", "whatsapp:write", "client_desk:read"})
_CUSTOMER_GLOBAL_PERMS = frozenset({"customer:admin", "customer:read_all"})
_CUSTOMER_ACTION_PERMS = frozenset({"customer:read", "customer:read_all", "customer:write", "customer:admin"})


def _has_any_perm(identity: dict, codes: frozenset[str]) -> bool:
    if access.is_super_admin(identity):
        return True
    perms = set(identity.get("permissions") or [])
    return bool(perms & codes)


def _dialect_name(db) -> str:
    bind = db.get_bind()
    return str(getattr(getattr(bind, "dialect", None), "name", "") or "").lower()


def _has_table(db, table_name: str) -> bool:
    bind = db.get_bind()
    if bind is None:
        return False
    return bool(sa_inspect(bind).has_table(table_name))


def _record_owner(
    owners: dict[int, dict[str, Any]],
    user_id: int | None,
    username: str | None,
    real_name: str | None,
    domain: str,
) -> None:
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


def _readable_customer_names(db, identity: dict, customer_ids: set[int]) -> dict[int, str]:
    if not customer_ids or not _has_table(db, CustomerAccount.__tablename__):
        return {}
    if _has_any_perm(identity, _CUSTOMER_GLOBAL_PERMS):
        allowed_ids = set(customer_ids)
    elif _has_any_perm(identity, _CUSTOMER_ACTION_PERMS):
        allowed_ids = set()
        for cid in customer_ids:
            try:
                require_customer_access(
                    db,
                    customer_id=cid,
                    user=identity,
                    action_permissions=_CUSTOMER_ACTION_PERMS,
                    manage_permissions={"customer:admin"},
                    allow_public_pool=True,
                )
                allowed_ids.add(cid)
            except CustomerAccessDenied:
                continue
    else:
        return {}

    if not allowed_ids:
        return {}
    return {
        int(cid): str(label or f"客户 #{cid}")
        for cid, label in (
            db.query(CustomerAccount.id, CustomerAccount.display_name)
            .filter(CustomerAccount.id.in_(sorted(allowed_ids)))
            .all()
        )
    }


def _mail_revision_filter(db, revision_id: int):
    rev_int = int(revision_id)
    if _dialect_name(db) == "sqlite":
        return text(
            "(CASE WHEN json_valid(ark_mail_outreach_revisions.evidence_snapshot_json) = 1 "
            "THEN (CASE WHEN json_type(ark_mail_outreach_revisions.evidence_snapshot_json, '$.knowledge_version_ids') = 'array' "
            "THEN EXISTS (SELECT 1 FROM json_each(ark_mail_outreach_revisions.evidence_snapshot_json, '$.knowledge_version_ids') "
            "WHERE json_each.type IN ('integer', 'text') AND CAST(json_each.value AS INTEGER) = :mail_rev_id) "
            "ELSE 0 END) ELSE 0 END) = 1"
        ).bindparams(mail_rev_id=rev_int)
    extracted = func.json_extract(MailOutreachRevision.evidence_snapshot_json, "$.knowledge_version_ids")
    return or_(
        func.json_contains(extracted, str(rev_int)) == 1,
        func.json_contains(extracted, json.dumps(str(rev_int))) == 1,
    )


def _sales_research_filter(db, revision_id: int):
    rev_int = int(revision_id)
    if _dialect_name(db) == "sqlite":
        return text(
            "(CASE WHEN json_valid(ark_customer_research_tasks.result_json) = 1 "
            "THEN (CASE WHEN json_type(ark_customer_research_tasks.result_json, '$.knowledge_references') = 'array' "
            "THEN EXISTS (SELECT 1 FROM json_each(ark_customer_research_tasks.result_json, '$.knowledge_references') "
            "WHERE json_each.type = 'object' AND CAST(json_extract(json_each.value, '$.revision_id') AS INTEGER) = :task_rev_id) "
            "ELSE 0 END) ELSE 0 END) = 1"
        ).bindparams(task_rev_id=rev_int)
    extracted = func.json_extract(CustomerResearchTask.result_json, "$.knowledge_references")
    return or_(
        func.json_contains(extracted, func.json_object("revision_id", rev_int)) == 1,
        func.json_contains(extracted, func.json_object("revision_id", str(rev_int))) == 1,
    )


def _whatsapp_assistant_filter(db, revision_id: int):
    rev_int = int(revision_id)
    if _dialect_name(db) == "sqlite":
        return text(
            "(CASE WHEN json_valid(ark_whatsapp_assistant_runs.input_manifest) = 1 "
            "THEN (CASE WHEN json_type(ark_whatsapp_assistant_runs.input_manifest, '$.knowledge_sources') = 'array' "
            "THEN EXISTS (SELECT 1 FROM json_each(ark_whatsapp_assistant_runs.input_manifest, '$.knowledge_sources') "
            "WHERE json_each.type = 'object' AND CAST(json_extract(json_each.value, '$.revision_id') AS INTEGER) = :wa_rev_id) "
            "ELSE 0 END) ELSE 0 END) = 1"
        ).bindparams(wa_rev_id=rev_int)
    extracted = func.json_extract(WhatsAppAssistantRun.input_manifest, "$.knowledge_sources")
    return or_(
        func.json_contains(extracted, func.json_object("revision_id", rev_int)) == 1,
        func.json_contains(extracted, func.json_object("revision_id", str(rev_int))) == 1,
    )


def _inspect_mail_outreach(
    db,
    identity: dict,
    revision_id: int,
    owners: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    if not (
        _has_table(db, MailOutreachRevision.__tablename__)
        and _has_table(db, MailOutreachMessage.__tablename__)
    ):
        return {"count": 0, "mechanism": "knowledge_changed", "items": []}

    rows = (
        db.query(
            MailOutreachMessage.id,
            MailOutreachMessage.current_revision_id,
            MailOutreachMessage.customer_id,
            MailOutreachMessage.status,
            MailOutreachMessage.created_by,
            MailOutreachRevision.id,
            MailOutreachRevision.subject,
            MailOutreachRevision.created_at,
            ArkUser.username,
            ArkUser.real_name,
        )
        .join(MailOutreachMessage, MailOutreachMessage.id == MailOutreachRevision.message_id)
        .outerjoin(ArkUser, ArkUser.id == MailOutreachMessage.created_by)
        .filter(_mail_revision_filter(db, revision_id))
        .order_by(MailOutreachRevision.id.desc())
        .all()
    )

    per_message: dict[int, dict[str, Any]] = {}
    for msg_id, current_rev_id, customer_id, status, created_by, rev_id, subject, created_at, username, real_name in rows:
        is_current = current_rev_id == rev_id
        prev = per_message.get(msg_id)
        if prev is not None and (prev["is_current"] or not is_current):
            continue
        per_message[msg_id] = {
            "message_id": msg_id,
            "revision_id": rev_id,
            "customer_id": customer_id,
            "status": status,
            "subject": subject,
            "is_current": is_current,
            "owner_user_id": created_by,
            "owner_name": real_name or username or (f"#{created_by}" if created_by else ""),
            "created_at": created_at.isoformat() if created_at else None,
        }
        _record_owner(owners, created_by, username, real_name, "mail_outreach")

    count = len(per_message)
    if not per_message or not _has_any_perm(identity, _MAIL_READ_PERMS):
        return {"count": count, "mechanism": "knowledge_changed", "items": []}

    cust_ids = {int(entry["customer_id"]) for entry in per_message.values() if entry["customer_id"]}
    customer_names = _readable_customer_names(db, identity, cust_ids)
    items = [
        {
            **entry,
            "customer_name": customer_names.get(int(entry["customer_id"])) if entry["customer_id"] else None,
        }
        for entry in per_message.values()
    ]
    return {"count": count, "mechanism": "knowledge_changed", "items": items}


def _inspect_sales_research(
    db,
    identity: dict,
    revision_id: int,
    owners: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    if not _has_table(db, CustomerResearchTask.__tablename__):
        return {"count": 0, "mechanism": "citation_flagged", "items": []}

    rows = (
        db.query(
            CustomerResearchTask.id,
            CustomerResearchTask.customer_id,
            CustomerResearchTask.task_type,
            CustomerResearchTask.task_status,
            CustomerResearchTask.result_review_status,
            CustomerResearchTask.reviewed_by,
            CustomerResearchTask.created_by,
            CustomerResearchTask.created_at,
        )
        .filter(_sales_research_filter(db, revision_id))
        .order_by(CustomerResearchTask.id.desc())
        .all()
    )

    owner_ids = {int(row[5] or row[6]) for row in rows if (row[5] or row[6])}
    user_map: dict[int, tuple[str | None, str | None]] = {}
    if owner_ids:
        for uid, uname, rname in db.query(ArkUser.id, ArkUser.username, ArkUser.real_name).filter(
            ArkUser.id.in_(sorted(owner_ids))
        ).all():
            user_map[int(uid)] = (uname, rname)

    for _tid, _cid, _ttype, _tstatus, _rstatus, rev_by, crt_by, _cat in rows:
        owner_id = rev_by or crt_by
        uname, rname = user_map.get(int(owner_id), (None, None)) if owner_id else (None, None)
        _record_owner(owners, owner_id, uname, rname, "sales_research")

    count = len(rows)
    if not rows or not _has_any_perm(identity, _SALES_READ_PERMS):
        return {"count": count, "mechanism": "citation_flagged", "items": []}

    cust_ids = {int(row[1]) for row in rows if row[1]}
    customer_names = _readable_customer_names(db, identity, cust_ids)
    items: list[dict[str, Any]] = []
    for tid, cid, ttype, tstatus, rstatus, rev_by, crt_by, cat in rows:
        owner_id = rev_by or crt_by
        uname, rname = user_map.get(int(owner_id), (None, None)) if owner_id else (None, None)
        items.append({
            "task_id": tid,
            "customer_id": cid,
            "customer_name": customer_names.get(int(cid)) if cid else None,
            "task_type": ttype,
            "task_status": tstatus,
            "result_review_status": rstatus,
            "owner_user_id": owner_id,
            "owner_name": rname or uname or (f"#{owner_id}" if owner_id else ""),
            "created_at": cat.isoformat() if cat else None,
        })
    return {"count": count, "mechanism": "citation_flagged", "items": items}


def _inspect_whatsapp_assistant(
    db,
    identity: dict,
    revision_id: int,
    owners: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    if not _has_table(db, WhatsAppAssistantRun.__tablename__):
        return {"count": 0, "mechanism": "KNOWLEDGE_CHANGED", "items": []}

    rows = (
        db.query(
            WhatsAppAssistantRun.run_uid,
            WhatsAppAssistantRun.account_uid,
            WhatsAppAssistantRun.status,
            WhatsAppAssistantRun.requested_by,
            WhatsAppAssistantRun.created_at,
            ArkUser.username,
            ArkUser.real_name,
        )
        .outerjoin(ArkUser, ArkUser.id == WhatsAppAssistantRun.requested_by)
        .filter(_whatsapp_assistant_filter(db, revision_id))
        .order_by(WhatsAppAssistantRun.id.desc())
        .all()
    )

    for _run_uid, _acc_uid, _status, requested_by, _created_at, username, real_name in rows:
        _record_owner(owners, requested_by, username, real_name, "whatsapp_assistant")

    count = len(rows)
    can_view_all = _has_any_perm(identity, _WA_ADMIN_PERMS)
    can_view_self = _has_any_perm(identity, _WA_SELF_PERMS)
    if not rows or not (can_view_all or can_view_self):
        return {"count": count, "mechanism": "KNOWLEDGE_CHANGED", "items": []}

    actor_id = access.user_id(identity)
    items: list[dict[str, Any]] = []
    for run_uid, account_uid, status, requested_by, created_at, username, real_name in rows:
        if not can_view_all and int(requested_by or 0) != actor_id:
            continue
        items.append({
            "run_uid": run_uid,
            "account_uid": account_uid,
            "status": status,
            "owner_user_id": requested_by,
            "owner_name": real_name or username or f"#{requested_by}",
            "created_at": created_at.isoformat() if created_at else None,
        })
    return {"count": count, "mechanism": "KNOWLEDGE_CHANGED", "items": items}


def get_revision_impact(db, identity: dict, revision_id: int) -> dict[str, Any]:
    """Summarize downstream references to a knowledge revision without mutating or leaking PII."""
    service._require_platform(identity, "knowledge:admin")
    rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if rev is None:
        raise service.NotFoundError("knowledge revision not found")
    doc = service._document(db, identity, rev.document_id, "admin")

    owners: dict[int, dict[str, Any]] = {}
    mail_outreach = _inspect_mail_outreach(db, identity, rev.id, owners)
    sales_research = _inspect_sales_research(db, identity, rev.id, owners)
    whatsapp_assistant = _inspect_whatsapp_assistant(db, identity, rev.id, owners)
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
