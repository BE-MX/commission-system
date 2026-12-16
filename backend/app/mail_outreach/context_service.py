"""触达安全快照：生成/审批共用的客户证据视图。

在 app.customer.outreach_service.get_outreach_context 的基础上补齐：
客户/联系人两级语言、时区、国家，联系人身份与采购角色，事实正文，
以及每个邮箱点的资格快评（eligible + missing[]）。
鉴权模式沿用：入参为已完成 require_customer_access 的 CustomerAccess。
"""

import hashlib
import json
import re

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.time import beijing_now, beijing_today
from app.customer.access_service import CustomerAccess, apply_record_access
from app.customer.models import (
    CustomerAccount,
    CustomerContact,
    CustomerContactPoint,
    CustomerContactRelationship,
    CustomerFact,
    CustomerProfileVersion,
    CustomerSourceRecord,
    CustomerSuppressionRegistry,
)
from app.mail_outreach.errors import not_found
from app.sales_automation import public_pool_service

# 联系人关系只采纳当前有效且已识别/已核验的（与 outreach_service 口径一致）
_RELATIONSHIP_OK_STATUSES = ("identified", "verified")


def _point_quick_missing(
    point: CustomerContactPoint,
    *,
    contact: CustomerContact | None,
    customer: CustomerAccount,
    suppressed: bool,
    customer_suppressed: bool,
) -> list[str]:
    """联系点级资格快评缺项；与 eligibility_service 的规则编码保持一致。"""
    missing: list[str] = []
    if not ((contact and contact.timezone) or customer.timezone):
        missing.append("timezone")
    if not ((contact and contact.default_language) or customer.default_language):
        missing.append("language")
    if point.verification_status != "valid":
        missing.append("email_verification")
    if point.contactability_status != "allowed":
        missing.append("contactability")
    if suppressed or customer_suppressed:
        missing.append("suppression")
    return missing


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _meta_dates_valid(meta, today) -> bool:
    if meta is None:
        return True
    if meta.valid_from is not None and meta.valid_from > today:
        return False
    if meta.valid_until is not None and meta.valid_until < today:
        return False
    return True


def _outreach_query_text(
    query_hint: str | None,
    customer: CustomerAccount,
    contacts: dict[int, CustomerContact],
    rel_by_contact: dict[int, CustomerContactRelationship],
    facts: list[CustomerFact],
) -> str:
    parts: list[str] = []
    if query_hint and query_hint.strip():
        parts.append(query_hint.strip()[:120])
    if customer.primary_country_code:
        parts.append(customer.primary_country_code)
    for cid in sorted(contacts)[:4]:
        rel = rel_by_contact.get(cid)
        if rel:
            if rel.job_title:
                parts.append(rel.job_title[:60])
            if rel.buying_role:
                parts.append(rel.buying_role[:40])
    for fact in facts[:5]:
        if fact.fact_key:
            parts.append(fact.fact_key.replace(".", " "))
        value = fact.value_json
        if isinstance(value, dict):
            for key, item in list(value.items())[:4]:
                if isinstance(item, str) and item.strip() and "@" not in item:
                    parts.append(item.strip()[:80])
                elif isinstance(key, str):
                    parts.append(key[:40])
    return " ".join(parts)[:320].strip()


def build_outreach_snapshot(
    db: Session,
    access: CustomerAccess,
    user: dict | None = None,
    *,
    query_hint: str | None = None,
    include_knowledge: bool = True,
) -> dict:
    """组装触达安全快照；所有查询过 access.allowed_classifications() 投影。"""
    customer_id = access.customer_id
    customer = db.query(CustomerAccount).filter(CustomerAccount.id == customer_id).one_or_none()
    if customer is None:
        raise not_found("客户不存在")

    profile = None
    if customer.current_profile_version_id is not None:
        profile = db.query(CustomerProfileVersion).filter(
            CustomerProfileVersion.id == customer.current_profile_version_id,
            CustomerProfileVersion.customer_id == customer.id,
        ).one_or_none()

    relationships = db.query(CustomerContactRelationship).filter(
        CustomerContactRelationship.customer_id == customer.id,
        CustomerContactRelationship.effective_to.is_(None),
        CustomerContactRelationship.verification_status.in_(_RELATIONSHIP_OK_STATUSES),
    ).all()
    rel_by_contact = {row.contact_id: row for row in relationships}
    contact_ids = sorted(rel_by_contact)
    contacts = {
        row.id: row for row in db.query(CustomerContact).filter(
            CustomerContact.id.in_(contact_ids),
            CustomerContact.record_status == "active",
        ).all()
    } if contact_ids else {}

    email_points = db.query(CustomerContactPoint).filter(
        CustomerContactPoint.contact_id.in_(contacts),
        CustomerContactPoint.point_type == "email",
        CustomerContactPoint.data_classification.in_(access.allowed_classifications()),
    ).all() if contacts else []
    email_point_ids = [point.id for point in email_points]
    suppressed_point_ids = {
        row[0] for row in db.query(
            CustomerSuppressionRegistry.mapped_contact_point_id,
        ).filter(
            CustomerSuppressionRegistry.mapped_contact_point_id.in_(email_point_ids),
            CustomerSuppressionRegistry.status == "active",
            CustomerSuppressionRegistry.effective_at <= beijing_now(),
        ).all()
    } if email_point_ids else set()
    customer_suppressed = public_pool_service.is_development_denied(
        db, customer.id, "channel", "email",
    )

    candidate_facts = apply_record_access(
        db.query(CustomerFact).filter(
            CustomerFact.fact_key == "research.source.business_contact",
            CustomerFact.verification_status.notin_(("rejected", "disputed", "superseded")),
            CustomerFact.effective_to.is_(None),
            or_(CustomerFact.expires_at.is_(None), CustomerFact.expires_at > beijing_now()),
        ), CustomerFact, access, logical_object_type="fact",
    ).all()
    fact_ids = sorted(set((profile.evidence_fact_ids or []) if profile else []) | {fact.id for fact in candidate_facts})
    fact_query = apply_record_access(
        db.query(CustomerFact).filter(CustomerFact.id.in_(fact_ids), CustomerFact.verification_status.notin_(("rejected", "disputed", "superseded")), CustomerFact.effective_to.is_(None), or_(CustomerFact.expires_at.is_(None), CustomerFact.expires_at > beijing_now())),
        CustomerFact,
        access, logical_object_type="fact",
    ) if fact_ids else None
    facts = fact_query.order_by(CustomerFact.id).all() if fact_query is not None else []

    source_ids = sorted({
        source_id for source_id in (
            [row.source_record_id for row in facts]
            + [row.source_record_id for row in email_points]
        ) if source_id is not None
    })
    source_query = apply_record_access(
        db.query(CustomerSourceRecord).filter(CustomerSourceRecord.id.in_(source_ids)),
        CustomerSourceRecord,
        access, logical_object_type="source_record",
    ) if source_ids else None
    sources = {
        row.id: row for row in source_query.all()
    } if source_query is not None else {}
    facts = [
        row for row in facts
        if row.source_record_id is None or row.source_record_id in sources
    ]
    email_points = [
        row for row in email_points
        if row.source_record_id is None or row.source_record_id in sources
    ]

    visible_contact_ids = {point.contact_id for point in email_points}
    contacts = {key: value for key, value in contacts.items() if key in visible_contact_ids}
    points_by_contact: dict[int, list] = {}
    for point in email_points:
        contact = contacts.get(point.contact_id)
        suppressed = point.id in suppressed_point_ids
        missing = _point_quick_missing(
            point, contact=contact, customer=customer,
            suppressed=suppressed, customer_suppressed=customer_suppressed,
        )
        points_by_contact.setdefault(point.contact_id, []).append({
            "contact_point_id": point.id,
            "email": point.normalized_value,
            "verification_status": point.verification_status,
            "contactability_status": point.contactability_status,
            "suppressed": suppressed,
            "verified_at": point.verified_at.isoformat() if point.verified_at else None,
            "eligible": not missing,
            "missing": missing,
        })

    visible_fact_ids = {fact.id for fact in facts}
    recipient_candidates = []
    for fact in candidate_facts:
        if fact.id not in visible_fact_ids:
            continue
        value = fact.value_json or {}
        text = json.dumps(value, ensure_ascii=False)
        for email in sorted(set(re.findall(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))):
            recipient_candidates.append({"fact_id": fact.id, "source_fact_id": fact.id, "email": email,
                "display_name": value.get("display_name") or value.get("name") or "",
                "value_json": value, "verification_status": fact.verification_status,
                "source_url": sources[fact.source_record_id].source_url if fact.source_record_id in sources else None,
                "language_tag": customer.default_language, "timezone": customer.timezone, "country_code": customer.primary_country_code})
    if user and include_knowledge:
        knowledge_items, knowledge_constraints = _company_knowledge_and_constraints(
            db,
            user,
            query_text=_outreach_query_text(query_hint, customer, contacts, rel_by_contact, facts),
        )
    else:
        knowledge_items, knowledge_constraints = [], []
    return {
        "customer_id": customer.id,
        "display_name": customer.display_name,
        "canonical_company_name": customer.canonical_company_name,
        "record_status": customer.record_status,
        "identity_status": customer.identity_status,
        "default_language": customer.default_language,
        "timezone": customer.timezone,
        "primary_country_code": customer.primary_country_code,
        "current_profile_version_id": customer.current_profile_version_id,
        "customer_level_suppressed": customer_suppressed,
        "contacts": [{
            "contact_id": contact.id,
            "display_name": contact.display_name,
            "canonical_name": contact.canonical_name,
            "default_language": contact.default_language,
            "timezone": contact.timezone,
            "country_code": contact.country_code,
            "job_title": rel_by_contact[contact.id].job_title,
            "buying_role": rel_by_contact[contact.id].buying_role,
            "relationship_type": rel_by_contact[contact.id].relationship_type,
            "points": points_by_contact.get(contact.id, []),
        } for contact in (contacts[cid] for cid in sorted(contacts))],
        "evidence": [{
            "fact_id": fact.id,
            "fact_key": fact.fact_key,
            "value_json": fact.value_json,
            "fact_fingerprint": fact.fact_fingerprint,
            "verification_status": fact.verification_status,
            "source_record_id": fact.source_record_id,
            "source_url": sources.get(fact.source_record_id).source_url
            if fact.source_record_id in sources else None,
        } for fact in facts],
        "contact_candidates": recipient_candidates,
        "knowledge_items": knowledge_items,
        "knowledge_constraints": knowledge_constraints,
        "captured_at": beijing_now().isoformat(),
    }


__all__ = ["build_outreach_snapshot", "verify_cited_knowledge_live"]


def _format_knowledge_section_item(
    *,
    library_id: int,
    document_id: int,
    revision_id: int,
    section_index: int,
    content_hash: str,
    title: str,
    text: str,
    heading_path: list[str] | None = None,
    audience: str | None = None,
    customer_status: str | None = None,
) -> dict:
    return {
        "knowledge_version_id": revision_id,
        "document_id": document_id,
        "library_id": library_id,
        "section_index": section_index,
        "content_hash": content_hash,
        "evidence_ref": f"knowledge:{document_id}:{revision_id}:{section_index}",
        "heading_path": heading_path or [],
        "audience": audience or "internal",
        "customer_status": customer_status,
        "title": title,
        "content_text": (text or "")[:4000],
    }


def _company_knowledge_and_constraints(
    db: Session,
    user: dict,
    *,
    query_text: str = "",
) -> tuple[list[dict], list[dict]]:
    """Only active non-managed company libraries pass ACL; separate redline constraints from usable items."""
    from app.knowledge import access as knowledge_access, retrieval, sections
    from app.knowledge.models import (
        KnowledgeDocument,
        KnowledgeLibrary,
        KnowledgeRevision,
        KnowledgeRevisionMeta,
        KnowledgeSection,
        KnowledgeSectionMeta,
    )

    if not knowledge_access.has_platform(user, "knowledge:read"):
        return [], []
    libraries = db.query(KnowledgeLibrary).filter(
        KnowledgeLibrary.category == "company",
        KnowledgeLibrary.status == "active",
        KnowledgeLibrary.deleted_at.is_(None),
        KnowledgeLibrary.managed_by.is_(None),
    ).all()
    allowed = [library.id for library in libraries if knowledge_access.can(db, user, library.id, "read")]
    if not allowed:
        return [], []

    max_items = 8
    items: list[dict] = []
    constraints: list[dict] = []
    seen_items: set[tuple[int, int, int]] = set()
    seen_constraints: set[tuple[int, int, int]] = set()

    def _record_section(entry: dict, *, is_redline: bool) -> None:
        key = (entry["document_id"], entry["knowledge_version_id"], entry["section_index"])
        if is_redline:
            if key not in seen_constraints and len(constraints) < max_items:
                seen_constraints.add(key)
                constraints.append(entry)
        else:
            if key not in seen_items and len(items) < max_items:
                seen_items.add(key)
                items.append(entry)

    clean_query = (query_text or "").strip()
    if clean_query and retrieval.tokenize_text(clean_query):
        hits = retrieval.search(
            db,
            user,
            clean_query,
            filters={"library_ids": allowed},
            limit=max_items,
            purpose="mail_outreach",
            include_section_text=True,
            include_managed=False,
        )
        for hit in hits:
            text = hit.get("section_text") or hit.get("snippet") or ""
            if not text.strip():
                continue
            audience = hit.get("audience") or "internal"
            is_redline = audience == "redline" or bool(hit.get("is_redline_companion"))
            if is_redline:
                audience = "redline"
            _record_section(
                _format_knowledge_section_item(
                    library_id=hit["library_id"],
                    document_id=hit["document_id"],
                    revision_id=hit["revision_id"],
                    section_index=hit["section_index"],
                    content_hash=hit["content_hash"],
                    title=hit["title"],
                    text=text,
                    heading_path=hit.get("heading_path") or [],
                    audience=audience,
                    customer_status=hit.get("customer_status"),
                ),
                is_redline=is_redline,
            )
        if items:
            return items, constraints

    today = beijing_today()
    rows = (
        db.query(KnowledgeDocument, KnowledgeRevision)
        .join(
            KnowledgeRevision,
            (KnowledgeRevision.id == KnowledgeDocument.published_revision_id)
            & (KnowledgeRevision.document_id == KnowledgeDocument.id),
        )
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .outerjoin(KnowledgeRevisionMeta, KnowledgeRevisionMeta.revision_id == KnowledgeRevision.id)
        .filter(
            KnowledgeDocument.library_id.in_(allowed),
            *retrieval.published_document_liveness_clauses(today, include_managed=False),
        )
        .order_by(KnowledgeDocument.id.asc())
        .limit(max_items)
        .all()
    )
    for doc, revision in rows:
        sec_meta_map = {
            row.section_index: row
            for row in db.query(KnowledgeSectionMeta).filter(
                KnowledgeSectionMeta.revision_id == revision.id
            ).all()
        }
        sec_rows = (
            db.query(KnowledgeSection)
            .filter(
                KnowledgeSection.revision_id == revision.id,
                KnowledgeSection.chunk_no == 0,
            )
            .order_by(KnowledgeSection.section_index.asc())
            .all()
        )
        if sec_rows:
            for sec in sec_rows:
                meta = sec_meta_map.get(sec.section_index)
                if not _meta_dates_valid(meta, today):
                    continue
                if not (sec.section_text or "").strip():
                    continue
                audience = meta.audience if meta is not None and meta.audience else "internal"
                _record_section(
                    _format_knowledge_section_item(
                        library_id=doc.library_id,
                        document_id=doc.id,
                        revision_id=revision.id,
                        section_index=sec.section_index,
                        content_hash=sec.content_hash,
                        title=revision.title,
                        text=sec.section_text,
                        heading_path=sec.heading_path or [],
                        audience=audience,
                    ),
                    is_redline=(audience == "redline"),
                )
                if len(items) >= max_items:
                    return items, constraints
            continue

        base_slices = [
            sl for sl in sections.slice_document_sections(revision.content_json or {})
            if sl.chunk_no == 0
        ]
        if base_slices:
            for sl in base_slices:
                meta = sec_meta_map.get(sl.section_index)
                if not _meta_dates_valid(meta, today) or not (sl.section_text or "").strip():
                    continue
                audience = meta.audience if meta is not None and meta.audience else "internal"
                _record_section(
                    _format_knowledge_section_item(
                        library_id=doc.library_id,
                        document_id=doc.id,
                        revision_id=revision.id,
                        section_index=sl.section_index,
                        content_hash=sl.content_hash,
                        title=revision.title,
                        text=sl.section_text,
                        heading_path=sl.heading_path or [],
                        audience=audience,
                    ),
                    is_redline=(audience == "redline"),
                )
                if len(items) >= max_items:
                    return items, constraints
        elif (revision.content_text or "").strip():
            meta = sec_meta_map.get(0)
            if _meta_dates_valid(meta, today):
                audience = meta.audience if meta is not None and meta.audience else "internal"
                _record_section(
                    _format_knowledge_section_item(
                        library_id=doc.library_id,
                        document_id=doc.id,
                        revision_id=revision.id,
                        section_index=0,
                        content_hash=_sha256_text(revision.content_text),
                        title=revision.title,
                        text=revision.content_text,
                        heading_path=[],
                        audience=audience,
                    ),
                    is_redline=(audience == "redline"),
                )
                if len(items) >= max_items:
                    return items, constraints
    return items, constraints


def _company_knowledge(db: Session, user: dict, *, query_text: str = "") -> list[dict]:
    """Return usable non-redline company knowledge sections for callers expecting a flat list."""
    items, _constraints = _company_knowledge_and_constraints(db, user, query_text=query_text)
    return items


def verify_cited_knowledge_live(db: Session, user: dict | None, evidence_snapshot: dict | None) -> bool:
    """Re-verify ONLY knowledge sections actually cited in frozen claims."""
    from app.knowledge import access as knowledge_access, sections
    from app.knowledge.models import (
        KnowledgeDocument,
        KnowledgeLibrary,
        KnowledgeRevision,
        KnowledgeRevisionFlag,
        KnowledgeRevisionMeta,
        KnowledgeSection,
        KnowledgeSectionMeta,
    )

    frozen = evidence_snapshot or {}
    today = beijing_today()
    raw_legacy = frozen.get("knowledge_version_ids")
    if raw_legacy is not None and not isinstance(raw_legacy, list):
        return False
    legacy_ids = raw_legacy or []
    has_explicit_legacy = "legacy_knowledge_version_ids" in frozen
    explicit_legacy_ids: list = []
    if has_explicit_legacy:
        raw_explicit_legacy = frozen.get("legacy_knowledge_version_ids")
        if not isinstance(raw_explicit_legacy, list):
            return False
        explicit_legacy_ids = raw_explicit_legacy
    covered_rev_ids: set[int] = set()

    if "cited_knowledge_sections" in frozen:
        raw_cited = frozen.get("cited_knowledge_sections")
        if not isinstance(raw_cited, list):
            return False
        if raw_cited:
            if not user or not knowledge_access.has_platform(user, "knowledge:read"):
                return False
            for item in raw_cited:
                if not isinstance(item, dict):
                    return False
                frozen_audience = item.get("audience")
                if frozen_audience == "redline":
                    return False
                doc_id = item.get("document_id")
                if type(doc_id) is not int or doc_id <= 0:
                    return False
                doc = db.query(KnowledgeDocument).filter(
                    KnowledgeDocument.id == doc_id,
                    KnowledgeDocument.deleted_at.is_(None),
                    KnowledgeDocument.node_type == "document",
                    KnowledgeDocument.published_revision_id.is_not(None),
                ).first()
                if doc is None:
                    return False
                lib = db.query(KnowledgeLibrary).filter(
                    KnowledgeLibrary.id == doc.library_id,
                    KnowledgeLibrary.category == "company",
                    KnowledgeLibrary.status == "active",
                    KnowledgeLibrary.deleted_at.is_(None),
                    KnowledgeLibrary.managed_by.is_(None),
                ).first()
                if lib is None or not knowledge_access.can(db, user, lib.id, "read"):
                    return False
                pub_rev_id = doc.published_revision_id
                revision = db.query(KnowledgeRevision).filter(
                    KnowledgeRevision.id == pub_rev_id,
                    KnowledgeRevision.document_id == doc.id,
                ).first()
                if revision is None:
                    return False
                flagged = db.query(KnowledgeRevisionFlag.id).filter(
                    KnowledgeRevisionFlag.revision_id == pub_rev_id,
                    KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
                ).first()
                if flagged is not None:
                    return False
                rev_meta = db.query(KnowledgeRevisionMeta).filter(
                    KnowledgeRevisionMeta.revision_id == pub_rev_id,
                ).first()
                if not _meta_dates_valid(rev_meta, today):
                    return False

                sec_meta_map = {
                    row.section_index: row
                    for row in db.query(KnowledgeSectionMeta).filter(
                        KnowledgeSectionMeta.revision_id == pub_rev_id
                    ).all()
                }

                def _section_audience_ok(sec_idx: int) -> bool:
                    meta = sec_meta_map.get(sec_idx)
                    live_audience = meta.audience if meta is not None and meta.audience else "internal"
                    if live_audience == "redline":
                        return False
                    if frozen_audience is not None and live_audience != frozen_audience:
                        return False
                    return True

                expected_hash = item.get("content_hash")
                if expected_hash:
                    base_rows = db.query(KnowledgeSection).filter(
                        KnowledgeSection.revision_id == pub_rev_id,
                        KnowledgeSection.chunk_no == 0,
                    ).all()
                    if base_rows:
                        matched = any(
                            row.content_hash == expected_hash
                            and _meta_dates_valid(sec_meta_map.get(row.section_index), today)
                            and _section_audience_ok(row.section_index)
                            for row in base_rows
                        )
                    else:
                        base_slices = [
                            sl for sl in sections.slice_document_sections(revision.content_json or {})
                            if sl.chunk_no == 0
                        ]
                        if base_slices:
                            matched = any(
                                sl.content_hash == expected_hash
                                and _meta_dates_valid(sec_meta_map.get(sl.section_index), today)
                                and _section_audience_ok(sl.section_index)
                                for sl in base_slices
                            )
                        elif (revision.content_text or "").strip():
                            matched = (
                                _sha256_text(revision.content_text) == expected_hash
                                and _meta_dates_valid(sec_meta_map.get(0), today)
                                and _section_audience_ok(0)
                            )
                        else:
                            matched = False
                    if not matched:
                        return False
                else:
                    if pub_rev_id != item.get("knowledge_version_id"):
                        return False
                    raw_sec_idx = item.get("section_index")
                    if isinstance(raw_sec_idx, int):
                        if not _meta_dates_valid(sec_meta_map.get(raw_sec_idx), today) or not _section_audience_ok(raw_sec_idx):
                            return False

                item_rev_id = item.get("knowledge_version_id")
                if item_rev_id is not None:
                    if type(item_rev_id) is not int or item_rev_id <= 0:
                        return False
                    if item_rev_id != pub_rev_id:
                        rev_exists = db.query(KnowledgeRevision.id).filter(
                            KnowledgeRevision.id == item_rev_id,
                            KnowledgeRevision.document_id == doc.id,
                        ).first()
                        if rev_exists is None:
                            return False
                        rev_flagged = db.query(KnowledgeRevisionFlag.id).filter(
                            KnowledgeRevisionFlag.revision_id == item_rev_id,
                            KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
                        ).first()
                        if rev_flagged is not None:
                            return False
                    covered_rev_ids.add(item_rev_id)

    uncovered_legacy_ids = [
        rev_id for rev_id in legacy_ids
        if type(rev_id) is not int or rev_id not in covered_rev_ids
    ]
    if has_explicit_legacy:
        revision_check_ids: list = []
        seen_rev_ints: set[int] = set()
        for rev_id in [*explicit_legacy_ids, *uncovered_legacy_ids]:
            if type(rev_id) is int:
                if rev_id in seen_rev_ints:
                    continue
                seen_rev_ints.add(rev_id)
            revision_check_ids.append(rev_id)
    else:
        revision_check_ids = uncovered_legacy_ids
    if not revision_check_ids:
        return True
    if not user or not knowledge_access.has_platform(user, "knowledge:read"):
        return False
    for rev_id in revision_check_ids:
        if type(rev_id) is not int or rev_id <= 0:
            return False
        row = (
            db.query(KnowledgeDocument, KnowledgeLibrary)
            .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
            .filter(
                KnowledgeDocument.published_revision_id == rev_id,
                KnowledgeDocument.deleted_at.is_(None),
                KnowledgeDocument.node_type == "document",
                KnowledgeLibrary.category == "company",
                KnowledgeLibrary.status == "active",
                KnowledgeLibrary.deleted_at.is_(None),
                KnowledgeLibrary.managed_by.is_(None),
            )
            .first()
        )
        if row is None or not knowledge_access.can(db, user, row[1].id, "read"):
            return False
        flagged = db.query(KnowledgeRevisionFlag.id).filter(
            KnowledgeRevisionFlag.revision_id == rev_id,
            KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
        ).first()
        if flagged is not None:
            return False
        rev_meta = db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id == rev_id,
        ).first()
        if not _meta_dates_valid(rev_meta, today):
            return False
    return True
