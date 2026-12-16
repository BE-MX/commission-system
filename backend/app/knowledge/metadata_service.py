"""Revision and section metadata freeze, fork, and inheritance service (KH-5 / KH-7)."""

from __future__ import annotations

from datetime import date, datetime, time
import logging
from typing import Any

from sqlalchemy import inspect as sa_inspect, or_
from sqlalchemy.exc import OperationalError

from app.auth.models import ArkUser
from app.core.time import beijing_now, to_beijing_naive
from app.knowledge import access, sections
from app.knowledge.models import (
    KnowledgeApprovalRequest,
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
    KnowledgeSectionMeta,
)
from app.system.models import SysDict

logger = logging.getLogger("commission.knowledge.metadata")

AUDIENCES = frozenset({"internal", "customer_request", "redline"})
AUTHORITY_LEVELS = frozenset({"policy", "sop", "experience", "standard"})
KNOWLEDGE_DICT_TYPES: tuple[str, ...] = (
    "knowledge_type",
    "knowledge_unit_kind",
    "knowledge_market",
    "knowledge_customer_type",
    "knowledge_product_line",
)
_AUTHORITY_LEVEL_LABELS: tuple[dict[str, str], ...] = (
    {"code": "policy", "label": "制度红线"},
    {"code": "sop", "label": "标准 SOP"},
    {"code": "standard", "label": "常规标准"},
    {"code": "experience", "label": "实战经验"},
)
_AUDIENCE_LABELS: tuple[dict[str, str], ...] = (
    {"code": "customer_request", "label": "对客口径"},
    {"code": "internal", "label": "仅内部"},
    {"code": "redline", "label": "禁用红线"},
)


def _normalize_applicability(raw: Any) -> Any:
    if raw is None or not isinstance(raw, dict):
        return raw
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if isinstance(value, list):
            seen: list[str] = []
            for item in value:
                text = str(item).strip()
                if text and text not in seen:
                    seen.append(text[:64])
            cleaned[str(key)] = seen
        else:
            cleaned[str(key)] = value
    return cleaned


def _normalize_aliases(raw: Any) -> list[str]:
    if not raw:
        return []
    seen: list[str] = []
    for item in raw:
        text = str(item).strip()
        if text and text[:80] not in seen:
            seen.append(text[:80])
    return seen[:20]


def load_prompt_enum_domains(db) -> dict[str, list[dict[str, str]]]:
    """Load active knowledge taxonomy enums from sys_dict at runtime (Red Line 7)."""
    domains: dict[str, list[dict[str, str]]] = {dt: [] for dt in KNOWLEDGE_DICT_TYPES}
    bind = db.get_bind() if hasattr(db, "get_bind") else None
    if bind is None or not sa_inspect(bind).has_table(SysDict.__tablename__):
        return domains
    rows = (
        db.query(SysDict)
        .filter(SysDict.type.in_(KNOWLEDGE_DICT_TYPES), SysDict.is_active.is_(True))
        .order_by(SysDict.sort.asc(), SysDict.id.asc())
        .all()
    )
    for row in rows:
        domains.setdefault(row.type, []).append({
            "code": row.code,
            "label": row.label,
            **({"remark": row.remark} if row.remark else {}),
        })
    return domains


def get_metadata_options(
    db,
    identity: dict | None = None,
    *,
    owner_query: str | None = None,
    include_owner_id: int | None = None,
) -> dict[str, Any]:
    """Return active sys_dict taxonomy options and owner candidates for editor metadata panel."""
    from app.knowledge import service

    if identity is not None:
        service._require_platform(identity, "knowledge:read")
    options: dict[str, Any] = load_prompt_enum_domains(db)
    options["authority_levels"] = [dict(item) for item in _AUTHORITY_LEVEL_LABELS]
    options["audiences"] = [dict(item) for item in _AUDIENCE_LABELS]
    owners: list[dict[str, Any]] = []
    if identity is not None and (
        access.is_super_admin(identity)
        or bool(set(identity.get("permissions", [])) & {"knowledge:write", "knowledge:admin"})
    ):
        bind = db.get_bind() if hasattr(db, "get_bind") else None
        if bind is not None and sa_inspect(bind).has_table(ArkUser.__tablename__):
            clean_owner_query = (owner_query or "").strip()
            owner_stmt = db.query(ArkUser).filter(ArkUser.is_active.is_(True), ArkUser.deleted_at.is_(None))
            if clean_owner_query:
                escaped_q = clean_owner_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                pattern = f"%{escaped_q}%"
                owner_stmt = owner_stmt.filter(
                    or_(
                        ArkUser.username.ilike(pattern, escape="\\"),
                        ArkUser.real_name.ilike(pattern, escape="\\"),
                    )
                )
            user_rows = (
                owner_stmt
                .order_by(ArkUser.id.asc())
                .limit(200)
                .all()
            )
            owners = [
                {
                    "id": u.id,
                    "username": u.username,
                    "display_name": (u.real_name or u.username).strip(),
                }
                for u in user_rows
            ]
            if (
                include_owner_id is not None
                and not clean_owner_query
                and all(item["id"] != int(include_owner_id) for item in owners)
            ):
                extra = (
                    db.query(ArkUser)
                    .filter(
                        ArkUser.id == int(include_owner_id),
                        ArkUser.is_active.is_(True),
                        ArkUser.deleted_at.is_(None),
                    )
                    .first()
                )
                if extra is not None:
                    owners.insert(
                        0,
                        {
                            "id": extra.id,
                            "username": extra.username,
                            "display_name": (extra.real_name or extra.username).strip(),
                        },
                    )
    options["owners"] = owners
    return options


def _section_heading_key(heading_path: list[str] | None) -> tuple[str, ...] | None:
    if not heading_path:
        return None
    cleaned = tuple(str(item).strip() for item in heading_path if str(item).strip())
    return cleaned or None


def _base_section_slices(content_json: dict | None) -> list[sections.SectionSlice]:
    return [
        item for item in sections.slice_document_sections(content_json or {})
        if item.chunk_no == 0
    ]


def inherit_metadata_on_new_revision(
    db,
    base_revision_id: int | None,
    new_revision: KnowledgeRevision,
) -> None:
    """Copy revision metadata and inherit section metadata onto a newly saved draft."""
    if not base_revision_id or base_revision_id == new_revision.id:
        return
    base_rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == base_revision_id).first()
    if base_rev is None:
        return

    base_rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == base_rev.id
    ).first()
    now = beijing_now()
    if base_rev_meta is not None:
        db.add(
            KnowledgeRevisionMeta(
                revision_id=new_revision.id,
                knowledge_type=base_rev_meta.knowledge_type,
                unit_kind=base_rev_meta.unit_kind,
                applicability=base_rev_meta.applicability,
                authority_level=base_rev_meta.authority_level,
                is_active=False,
                source_occurred_at=base_rev_meta.source_occurred_at,
                review_due_at=base_rev_meta.review_due_at,
                valid_from=base_rev_meta.valid_from,
                valid_until=base_rev_meta.valid_until,
                owner_user_id=base_rev_meta.owner_user_id,
                created_at=now,
                updated_at=now,
            )
        )

    base_sec_metas = db.query(KnowledgeSectionMeta).filter(
        KnowledgeSectionMeta.revision_id == base_rev.id
    ).order_by(KnowledgeSectionMeta.section_index.asc()).all()
    if not base_sec_metas:
        db.flush()
        return

    base_slices = {item.section_index: item for item in _base_section_slices(base_rev.content_json)}
    by_hash: dict[str, list[KnowledgeSectionMeta]] = {}
    by_heading: dict[tuple[str, ...], list[KnowledgeSectionMeta]] = {}

    for meta in base_sec_metas:
        sl = base_slices.get(meta.section_index)
        eff_hash = sl.content_hash if sl is not None else meta.content_hash
        by_hash.setdefault(eff_hash, []).append(meta)
        hkey = _section_heading_key(sl.heading_path if sl is not None else None)
        if hkey is not None:
            by_heading.setdefault(hkey, []).append(meta)

    new_slices = _base_section_slices(new_revision.content_json)
    for new_sl in new_slices:
        matched_meta: KnowledgeSectionMeta | None = None
        hash_changed = False

        hash_candidates = by_hash.get(new_sl.content_hash, [])
        if len(hash_candidates) == 1:
            matched_meta = hash_candidates[0]
            hash_changed = False
        elif len(hash_candidates) > 1:
            # Disambiguate repeated hashes using heading_path before falling back
            hkey = _section_heading_key(new_sl.heading_path)
            for cand in hash_candidates:
                cand_sl = base_slices.get(cand.section_index)
                if _section_heading_key(cand_sl.heading_path if cand_sl else None) == hkey:
                    matched_meta = cand
                    hash_changed = False
                    break
            if matched_meta is None:
                matched_meta = hash_candidates[0]
                hash_changed = False
        else:
            hkey = _section_heading_key(new_sl.heading_path)
            heading_candidates = by_heading.get(hkey, []) if hkey is not None else []
            if heading_candidates:
                matched_meta = heading_candidates[0]
                hash_changed = True

        if matched_meta is None:
            continue

        db.add(
            KnowledgeSectionMeta(
                revision_id=new_revision.id,
                section_index=new_sl.section_index,
                content_hash=new_sl.content_hash,
                audience=matched_meta.audience,
                aliases=list(matched_meta.aliases or []) if matched_meta.aliases is not None else None,
                en_text=matched_meta.en_text,
                is_en_verified=False if hash_changed else bool(matched_meta.is_en_verified),
                valid_from=matched_meta.valid_from,
                valid_until=matched_meta.valid_until,
                applicability=matched_meta.applicability,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()


def activate_revision_meta(
    db,
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
    approved_at: datetime,
) -> None:
    """Activate target revision metadata within approve/withdraw transaction."""
    doc_rev_ids = [
        row[0]
        for row in db.query(KnowledgeRevision.id).filter(
            KnowledgeRevision.document_id == document.id
        ).all()
    ]
    if doc_rev_ids:
        db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id.in_(doc_rev_ids)
        ).update({KnowledgeRevisionMeta.is_active: False}, synchronize_session=False)

    now = beijing_now()
    meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == revision.id
    ).first()
    if meta is None:
        db.add(
            KnowledgeRevisionMeta(
                revision_id=revision.id,
                knowledge_type="general",
                unit_kind="rule",
                authority_level="standard",
                is_active=True,
                source_occurred_at=approved_at,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        meta.is_active = True
        if meta.source_occurred_at is None:
            meta.source_occurred_at = approved_at
        meta.updated_at = now
    db.flush()


def get_revision_meta(db, identity: dict, revision_id: int) -> dict[str, Any]:
    from app.knowledge import service

    service._require_platform(identity, "knowledge:write")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if not revision:
        raise service.NotFoundError("knowledge revision not found")
    document = service._document(db, identity, revision.document_id, "write")

    rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == revision.id
    ).first()
    sec_metas = {
        row.section_index: row
        for row in db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id == revision.id
        ).all()
    }
    disclosures_rows = (
        db.query(KnowledgeDisclosure)
        .filter(
            KnowledgeDisclosure.document_id == document.id,
            KnowledgeDisclosure.status != "retired",
        )
        .order_by(KnowledgeDisclosure.id.desc())
        .all()
    )
    disc_by_exact: dict[tuple[int, int], KnowledgeDisclosure] = {}
    disc_by_hash: dict[str, KnowledgeDisclosure] = {}
    for drow in disclosures_rows:
        disc_by_exact.setdefault((drow.revision_id, drow.section_index), drow)
        if drow.content_hash:
            disc_by_hash.setdefault(drow.content_hash, drow)
    base_slices = _base_section_slices(revision.content_json)
    is_pending_revision = False
    if document.pending_approval_id:
        pending = db.query(KnowledgeApprovalRequest).filter(
            KnowledgeApprovalRequest.id == document.pending_approval_id
        ).first()
        is_pending_revision = bool(
            pending is not None and pending.status == "pending" and pending.revision_id == revision.id
        )
    section_items: list[dict[str, Any]] = []
    for sl in base_slices:
        sec_meta = sec_metas.get(sl.section_index)
        disc = disc_by_exact.get((revision.id, sl.section_index)) or disc_by_hash.get(sl.content_hash)
        section_items.append({
            "section_index": sl.section_index,
            "heading_path": sl.heading_path,
            "title": sl.title,
            "content_hash": sl.content_hash,
            "is_heading_only": sl.is_heading_only,
            "audience": sec_meta.audience if sec_meta else "internal",
            "aliases": list(sec_meta.aliases or []) if sec_meta else [],
            "en_text": sec_meta.en_text if sec_meta else None,
            "is_en_verified": bool(sec_meta.is_en_verified) if sec_meta else False,
            "valid_from": sec_meta.valid_from if sec_meta else None,
            "valid_until": sec_meta.valid_until if sec_meta else None,
            "applicability": sec_meta.applicability if sec_meta else None,
            "disclosure_status": disc.status if disc else None,
            "disclosure_is_shareable": bool(disc.is_shareable) if disc else False,
            "disclosure_has_price_authority": bool(disc.has_price_authority) if disc else False,
            "disclosure_return_note": disc.return_note if disc else None,
        })
    return {
        "revision_id": revision.id,
        "document_id": document.id,
        "document_status": document.status,
        "pending_approval_id": document.pending_approval_id,
        "is_pending_revision": is_pending_revision,
        "version_no": revision.version_no,
        "is_published": document.published_revision_id == revision.id,
        "knowledge_type": rev_meta.knowledge_type if rev_meta else "general",
        "unit_kind": rev_meta.unit_kind if rev_meta else "rule",
        "applicability": rev_meta.applicability if rev_meta else None,
        "authority_level": rev_meta.authority_level if rev_meta else "standard",
        "is_active": bool(rev_meta.is_active) if rev_meta else False,
        "source_occurred_at": rev_meta.source_occurred_at if rev_meta else None,
        "review_due_at": rev_meta.review_due_at if rev_meta else None,
        "valid_from": rev_meta.valid_from if rev_meta else None,
        "valid_until": rev_meta.valid_until if rev_meta else None,
        "owner_user_id": rev_meta.owner_user_id if rev_meta else None,
        "sections": section_items,
    }


def _parse_date_opt(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    return date.fromisoformat(str(raw))


def _parse_dt_opt(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return to_beijing_naive(raw)
    if isinstance(raw, date):
        return datetime.combine(raw, time.min)
    text = str(raw).strip()
    if len(text) == 10:
        return datetime.combine(date.fromisoformat(text), time.min)
    return to_beijing_naive(datetime.fromisoformat(text))


def _allowed_knowledge_types(db) -> set[str]:
    try:
        rows = (
            db.query(SysDict.code, SysDict.is_active)
            .filter(SysDict.type == "knowledge_type")
            .all()
        )
        if rows:
            return {code for code, is_active in rows if code and is_active} | {"general"}
    except OperationalError as exc:
        logger.warning("Failed to query sys_dict knowledge_type; using seed fallback: %s", exc)
        print(
            f"[knowledge.metadata] sys_dict knowledge_type query failed, using seed fallback: {exc}",
            flush=True,
        )
    from app.bootstrap.seed_knowledge_hub import KNOWLEDGE_HUB_DICT_SEEDS

    return {
        row[1] for row in KNOWLEDGE_HUB_DICT_SEEDS if row[0] == "knowledge_type"
    } | {"general"}


def put_revision_meta(
    db,
    identity: dict,
    revision_id: int,
    payload: dict[str, Any],
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """Update revision/section metadata; auto-forks published revisions and returns 409 on pending."""
    from app.knowledge import service

    service._require_platform(identity, "knowledge:write")
    revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == revision_id).first()
    if not revision:
        raise service.NotFoundError("knowledge revision not found")
    document = service._document(db, identity, revision.document_id, "write", lock_library=True)
    if document.node_type != "document":
        raise service.ValidationError("folders have no metadata")

    if document.pending_approval_id:
        pending = db.query(KnowledgeApprovalRequest).filter(
            KnowledgeApprovalRequest.id == document.pending_approval_id
        ).first()
        if pending is not None and pending.status == "pending" and pending.revision_id == revision.id:
            raise service.ConflictError("cannot edit metadata of pending approval revision")

    validated_ktype: str | None = None
    if "knowledge_type" in payload and payload["knowledge_type"] is not None:
        validated_ktype = str(payload["knowledge_type"]).strip() or "general"
        if validated_ktype not in _allowed_knowledge_types(db):
            raise service.ValidationError("invalid knowledge_type")

    forked = False
    target_rev = revision
    if document.published_revision_id == revision.id:
        target_rev = service._create_revision(
            db,
            identity,
            document,
            revision.title,
            revision.content_json,
            base_revision_id=revision.id,
        )
        forked = True
    elif document.draft_revision_id != revision.id:
        raise service.ConflictError("only active draft or published revision metadata can be edited")

    now = beijing_now()
    rev_meta = db.query(KnowledgeRevisionMeta).filter(
        KnowledgeRevisionMeta.revision_id == target_rev.id
    ).first()
    if rev_meta is None:
        rev_meta = KnowledgeRevisionMeta(
            revision_id=target_rev.id,
            knowledge_type="general",
            unit_kind="rule",
            authority_level="standard",
            is_active=False,
            created_at=now,
            updated_at=now,
        )
        db.add(rev_meta)

    if validated_ktype is not None:
        rev_meta.knowledge_type = validated_ktype
    if "unit_kind" in payload and payload["unit_kind"] is not None:
        rev_meta.unit_kind = str(payload["unit_kind"]).strip() or "rule"
    if "applicability" in payload:
        rev_meta.applicability = _normalize_applicability(payload["applicability"])
    if "authority_level" in payload and payload["authority_level"] is not None:
        auth = str(payload["authority_level"]).strip()
        if auth not in AUTHORITY_LEVELS:
            raise service.ValidationError("invalid authority_level")
        rev_meta.authority_level = auth
    if "source_occurred_at" in payload:
        rev_meta.source_occurred_at = _parse_dt_opt(payload["source_occurred_at"])
    if "review_due_at" in payload:
        rev_meta.review_due_at = _parse_dt_opt(payload["review_due_at"])
    if "valid_from" in payload:
        rev_meta.valid_from = _parse_date_opt(payload["valid_from"])
    if "valid_until" in payload:
        rev_meta.valid_until = _parse_date_opt(payload["valid_until"])
    if rev_meta.valid_from and rev_meta.valid_until and rev_meta.valid_until < rev_meta.valid_from:
        raise service.ValidationError("valid_until cannot precede valid_from")
    if "owner_user_id" in payload:
        owner_id = payload["owner_user_id"]
        if owner_id is not None:
            owner_exists = db.query(ArkUser.id).filter(
                ArkUser.id == int(owner_id),
                ArkUser.is_active.is_(True),
                ArkUser.deleted_at.is_(None),
            ).first()
            if owner_exists is None:
                raise service.ValidationError("owner user not found")
        rev_meta.owner_user_id = owner_id
    rev_meta.updated_at = now

    sec_items = payload.get("sections") or []
    if sec_items:
        slice_by_idx = {sl.section_index: sl for sl in _base_section_slices(target_rev.content_json)}
        existing_sec = {
            row.section_index: row
            for row in db.query(KnowledgeSectionMeta).filter(
                KnowledgeSectionMeta.revision_id == target_rev.id
            ).all()
        }
        for item in sec_items:
            idx = int(item["section_index"])
            if idx not in slice_by_idx:
                raise service.ValidationError(f"section_index {idx} not found in revision")
            sl = slice_by_idx[idx]
            row = existing_sec.get(idx)
            if row is None:
                row = KnowledgeSectionMeta(
                    revision_id=target_rev.id,
                    section_index=idx,
                    content_hash=sl.content_hash,
                    audience="internal",
                    is_en_verified=False,
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
                existing_sec[idx] = row
            row.content_hash = sl.content_hash
            if "audience" in item and item["audience"] is not None:
                aud = str(item["audience"]).strip()
                if aud not in AUDIENCES:
                    raise service.ValidationError("invalid section audience")
                row.audience = aud
            if "aliases" in item:
                row.aliases = _normalize_aliases(item["aliases"])
            if "en_text" in item:
                row.en_text = item["en_text"]
            if "is_en_verified" in item and item["is_en_verified"] is not None:
                row.is_en_verified = bool(item["is_en_verified"])
            if "valid_from" in item:
                row.valid_from = _parse_date_opt(item["valid_from"])
            if "valid_until" in item:
                row.valid_until = _parse_date_opt(item["valid_until"])
            if row.valid_from and row.valid_until and row.valid_until < row.valid_from:
                raise service.ValidationError("section valid_until cannot precede valid_from")
            if "applicability" in item:
                row.applicability = _normalize_applicability(item["applicability"])
            row.updated_at = now

    service._audit(
        db,
        identity,
        document.library_id,
        "update_revision_meta",
        "revision",
        target_rev.id,
        detail={"forked_from_revision_id": revision.id if forked else None},
    )
    db.commit() if commit else db.flush()
    result = get_revision_meta(db, identity, target_rev.id)
    result["forked"] = forked
    return result
