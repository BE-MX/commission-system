"""Customer-facing knowledge disclosure service — single source of truth (KH-5)."""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
from typing import Any

from sqlalchemy import and_, or_

from app.core.config import get_settings
from app.core.list_sort import apply_list_sort
from app.core.response import page_result
from app.core.time import beijing_now
from app.knowledge import access, sections
from app.knowledge.models import (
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
)

DISCLOSURE_PERMISSION = "knowledge_disclosure:review"
REPO_ROOT = Path(__file__).resolve().parents[3]
VALID_BINDING_PURPOSES = frozenset({"method", "public_fact", "constraint"})
VALID_RAW_PURPOSES = frozenset({"method", "public_fact", "constraint", "blocked"})
APPROVABLE_STATUSES = frozenset({"needs_review", "returned", "blocked"})
RETURNABLE_STATUSES = frozenset({"needs_review", "active", "blocked"})


def has_disclosure_review(identity: dict) -> bool:
    if access.is_super_admin(identity):
        return True
    return DISCLOSURE_PERMISSION in set(identity.get("permissions", []))


def require_disclosure_review(identity: dict) -> None:
    if not has_disclosure_review(identity):
        from app.knowledge import service

        raise service.ForbiddenError(f"missing permission: {DISCLOSURE_PERMISSION}")


def _parse_date_opt(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    return date.fromisoformat(str(raw))


def _section_map(db, document: KnowledgeDocument, revision: KnowledgeRevision) -> dict[int, KnowledgeSection]:
    rows = sections.ensure_revision_sections(db, document, revision)
    return {row.section_index: row for row in rows if row.chunk_no == 0}


def _readonly_section_map(db, revision: KnowledgeRevision) -> dict[int, KnowledgeSection | sections.SectionSlice]:
    rows = (
        db.query(KnowledgeSection)
        .filter(
            KnowledgeSection.revision_id == revision.id,
            KnowledgeSection.chunk_no == 0,
        )
        .order_by(KnowledgeSection.section_index.asc())
        .all()
    )
    if rows:
        return {row.section_index: row for row in rows}
    if (
        db.query(KnowledgeRevisionMeta.id)
        .filter(
            KnowledgeRevisionMeta.revision_id == revision.id,
            KnowledgeRevisionMeta.has_empty_sections.is_(True),
        )
        .limit(1)
        .first()
        is not None
    ):
        return {}
    return {
        item.section_index: item
        for item in sections.slice_document_sections(revision.content_json or {})
        if item.chunk_no == 0
    }


def _resolve_profile_path(raw_path: Path | str) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    for base in (Path.cwd(), REPO_ROOT / "backend", REPO_ROOT):
        resolved = base / candidate
        if resolved.exists():
            return resolved
    return REPO_ROOT / candidate


def _validate_binding_candidate(
    db,
    *,
    document_id: int,
    revision_id: int,
    section_index: int,
    content_hash: str,
    purpose: str,
    is_mandatory: bool,
    is_shareable: bool,
    aliases: list[str],
    policy_version: str = "hub-v1",
    applicability: str = "",
    valid_until: date | None = None,
    has_price_authority: bool = False,
    current_disclosure_id: int | None = None,
    check_duplicate: bool = True,
) -> None:
    from app.knowledge import service
    from app.knowledge.reply_sources import SourceBinding

    if purpose not in VALID_BINDING_PURPOSES:
        raise service.ValidationError(f"invalid disclosure purpose: {purpose}")
    if is_mandatory and purpose != "constraint":
        raise service.ValidationError("mandatory disclosure must have purpose 'constraint'")
    if is_shareable and purpose != "public_fact":
        raise service.ValidationError("only public_fact disclosures can be shareable")

    try:
        SourceBinding.model_validate(
            {
                "document_id": document_id,
                "revision_id": revision_id,
                "section_index": section_index,
                "content_hash": content_hash,
                "policy_version": policy_version or "hub-v1",
                "purpose": purpose,
                "mandatory": bool(is_mandatory),
                "aliases": list(aliases),
                "applicability": applicability or "",
                "valid_until": valid_until,
                "shareable_text": bool(is_shareable),
                "has_price_authority": bool(has_price_authority),
                "disclosure_status": "active",
            }
        )
    except ValueError as exc:
        raise service.ValidationError(str(exc)) from exc

    if check_duplicate:
        dup_query = db.query(KnowledgeDisclosure.id).filter(
            KnowledgeDisclosure.document_id == document_id,
            KnowledgeDisclosure.revision_id == revision_id,
            KnowledgeDisclosure.section_index == section_index,
            KnowledgeDisclosure.status != "retired",
        )
        if current_disclosure_id is not None:
            dup_query = dup_query.filter(KnowledgeDisclosure.id != current_disclosure_id)
        if dup_query.first() is not None:
            raise service.ValidationError("duplicate disclosure exists for this document revision and section")


def _upsert_disclosure_row(
    db,
    existing_by_sec: dict[int, KnowledgeDisclosure],
    *,
    document_id: int,
    revision_id: int,
    section_index: int,
    content_hash: str,
    purpose: str,
    is_mandatory: bool,
    is_shareable: bool,
    has_price_authority: bool,
    aliases: list[str],
    applicability: str,
    valid_until: date | None,
    policy_version: str,
    status: str,
    actor_id: int,
    now: datetime,
    preserve_existing_block: bool = False,
) -> KnowledgeDisclosure:
    row = existing_by_sec.get(section_index)
    if row is None:
        row = KnowledgeDisclosure(
            document_id=document_id,
            revision_id=revision_id,
            section_index=section_index,
            content_hash=content_hash,
            purpose=purpose,
            is_mandatory=is_mandatory,
            is_shareable=is_shareable,
            has_price_authority=has_price_authority,
            aliases=aliases,
            applicability=applicability,
            valid_until=valid_until,
            policy_version=policy_version,
            status=status,
            approved_by=actor_id if status == "active" else None,
            approved_at=now if status == "active" else None,
            created_by=actor_id,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        existing_by_sec[section_index] = row
        return row

    effective_status = (
        "blocked"
        if preserve_existing_block and row.status == "blocked" and row.content_hash == content_hash and status != "blocked"
        else status
    )
    row.content_hash = content_hash
    row.purpose = purpose
    row.is_mandatory = is_mandatory
    row.is_shareable = is_shareable
    row.has_price_authority = has_price_authority
    row.aliases = aliases
    row.applicability = applicability
    row.valid_until = valid_until
    row.policy_version = policy_version
    row.status = effective_status
    if effective_status == "blocked":
        row.return_note = row.return_note or "blocked on import"
    elif effective_status == "active":
        row.return_note = None
    if effective_status == "active":
        row.approved_by = actor_id
        row.approved_at = now
    else:
        row.approved_by = None
        row.approved_at = None
    row.updated_at = now
    return row


def _record_import_skip(
    skipped_entries: list[dict[str, Any]],
    mandatory_skipped_entries: list[dict[str, Any]],
    *,
    index: int,
    mandatory: bool,
    reason: str,
    document_id: int | None = None,
) -> None:
    record: dict[str, Any] = {
        "index": index,
        "mandatory": bool(mandatory),
        "reason": reason,
    }
    if document_id is not None:
        record["document_id"] = document_id
    skipped_entries.append(record)
    if mandatory:
        mandatory_skipped_entries.append(record)


def import_disclosures_from_profile(
    db,
    identity: dict,
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """Import WHATSAPP_REPLY_SOURCE_PROFILE entries idempotently by content_hash and upsert."""
    from app.knowledge import service

    require_disclosure_review(identity)
    actor_id = access.user_id(identity)
    raw_path = get_settings().WHATSAPP_REPLY_SOURCE_PROFILE
    if not raw_path or not str(raw_path).strip():
        raise service.ValidationError("WHATSAPP_REPLY_SOURCE_PROFILE is not configured")
    target_path = _resolve_profile_path(raw_path)
    try:
        if target_path.stat().st_size > 2_000_000:
            raise service.ValidationError("disclosure profile file too large")
        loaded = json.loads(target_path.read_text(encoding="utf-8"))
    except service.ValidationError:
        raise
    except (OSError, ValueError) as exc:
        raise service.ValidationError(f"unable to read disclosure profile: {exc}") from exc
    if not isinstance(loaded, list):
        raise service.ValidationError("disclosure profile must be a JSON array")
    if not loaded:
        raise service.ValidationError("disclosure profile is empty")
    bindings_data = loaded

    now = beijing_now()
    already_imported = sections.is_disclosures_imported(db)
    skipped_entries: list[dict[str, Any]] = []
    mandatory_skipped_entries: list[dict[str, Any]] = []
    stats: dict[str, Any] = {
        "total": 0,
        "active": 0,
        "needs_review": 0,
        "blocked": 0,
        "skipped": 0,
        "mandatory_skipped": 0,
        "skipped_entries": skipped_entries,
        "mandatory_skipped_entries": mandatory_skipped_entries,
        "import_completed": False,
    }

    parsed_by_doc_rev: dict[tuple[int, int], tuple[KnowledgeDocument | None, list[KnowledgeSection], list[dict[str, Any]]]] = {}
    for entry_idx, entry in enumerate(bindings_data):
        stats["total"] += 1
        if not isinstance(entry, dict):
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=False,
                reason="invalid_entry_type",
            )
            continue
        is_mandatory = bool(entry.get("mandatory", False))
        try:
            doc_id = int(entry["document_id"])
            legacy_rev_id = int(entry["revision_id"])
            legacy_sec_idx = int(entry["section_index"])
            target_hash = str(entry["content_hash"]).strip()
        except (KeyError, TypeError, ValueError):
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=is_mandatory,
                reason="missing_or_invalid_identifiers",
            )
            continue

        if doc_id <= 0 or legacy_rev_id <= 0 or legacy_sec_idx < 0 or len(target_hash) != 64:
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=is_mandatory,
                document_id=doc_id,
                reason="invalid_identifiers",
            )
            continue

        raw_purpose = str(entry.get("purpose") or "").strip()
        if raw_purpose not in VALID_RAW_PURPOSES:
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=is_mandatory,
                document_id=doc_id,
                reason=f"unknown_purpose:{raw_purpose}",
            )
            continue

        is_shareable = bool(entry.get("shareable_text", False))
        if is_mandatory and raw_purpose not in {"constraint", "blocked"}:
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=is_mandatory,
                document_id=doc_id,
                reason="mandatory_non_constraint",
            )
            continue
        if is_shareable and raw_purpose != "public_fact":
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=is_mandatory,
                document_id=doc_id,
                reason="shareable_non_public_fact",
            )
            continue

        effective_purpose = (
            "constraint" if is_mandatory else ("public_fact" if raw_purpose == "blocked" else raw_purpose)
        )
        aliases = [str(a).strip() for a in (entry.get("aliases") or []) if str(a).strip()][:20]
        try:
            valid_until = _parse_date_opt(entry.get("valid_until"))
        except ValueError:
            _record_import_skip(
                skipped_entries,
                mandatory_skipped_entries,
                index=entry_idx,
                mandatory=is_mandatory,
                document_id=doc_id,
                reason="invalid_valid_until",
            )
            continue

        doc = db.query(KnowledgeDocument).filter(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.deleted_at.is_(None),
        ).first()
        sec_rows: list[KnowledgeSection] = []
        has_published = False
        if doc is not None and doc.published_revision_id is not None:
            resolved_rev_id = doc.published_revision_id
            pub_rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == resolved_rev_id).first()
            if pub_rev is None:
                _record_import_skip(
                    skipped_entries,
                    mandatory_skipped_entries,
                    index=entry_idx,
                    mandatory=is_mandatory,
                    document_id=doc_id,
                    reason="published_revision_missing",
                )
                continue
            has_published = True
            sec_rows = [s for s in sections.ensure_revision_sections(db, doc, pub_rev) if s.chunk_no == 0]
        else:
            if db.query(KnowledgeDocument.id).filter(KnowledgeDocument.id == doc_id).first() is None:
                _record_import_skip(
                    skipped_entries,
                    mandatory_skipped_entries,
                    index=entry_idx,
                    mandatory=is_mandatory,
                    document_id=doc_id,
                    reason="document_not_found",
                )
                continue
            if db.query(KnowledgeRevision.id).filter(KnowledgeRevision.id == legacy_rev_id).first() is None:
                _record_import_skip(
                    skipped_entries,
                    mandatory_skipped_entries,
                    index=entry_idx,
                    mandatory=is_mandatory,
                    document_id=doc_id,
                    reason="revision_not_found",
                )
                continue
            resolved_rev_id = legacy_rev_id

        key = (doc_id, resolved_rev_id)
        if key not in parsed_by_doc_rev:
            parsed_by_doc_rev[key] = (doc if has_published else None, sec_rows, [])
        parsed_by_doc_rev[key][2].append({
            "index": entry_idx,
            "legacy_sec_idx": legacy_sec_idx,
            "target_hash": target_hash,
            "raw_purpose": raw_purpose,
            "effective_purpose": effective_purpose,
            "is_mandatory": is_mandatory,
            "is_shareable": is_shareable,
            "has_price_auth": bool(entry.get("has_price_authority", False)),
            "aliases": aliases,
            "applicability": str(entry.get("applicability") or "")[:240],
            "valid_until": valid_until,
            "policy_version": str(entry.get("policy_version") or "phase12")[:64],
            "has_published": has_published,
        })

    for (doc_id, resolved_rev_id), (_doc, sec_rows, items) in parsed_by_doc_rev.items():
        existing_rows = (
            db.query(KnowledgeDisclosure)
            .filter(
                KnowledgeDisclosure.document_id == doc_id,
                KnowledgeDisclosure.revision_id == resolved_rev_id,
            )
            .order_by(KnowledgeDisclosure.id.asc())
            .all()
        )
        existing_by_sec: dict[int, KnowledgeDisclosure] = {row.section_index: row for row in existing_rows}
        existing_by_hash: dict[str, list[KnowledgeDisclosure]] = {}
        for row in existing_rows:
            existing_by_hash.setdefault(row.content_hash, []).append(row)

        hash_to_secs: dict[str, list[KnowledgeSection]] = {}
        for sec in sec_rows:
            hash_to_secs.setdefault(sec.content_hash, []).append(sec)

        claimed_indices: set[int] = set()
        unmatched_items: list[dict[str, Any]] = []

        # Pass 1: exact unique content_hash matches claim target section_index first
        for item in items:
            matches = hash_to_secs.get(item["target_hash"], []) if item["has_published"] else []
            if len(matches) == 1:
                resolved_sec_idx = matches[0].section_index
                if resolved_sec_idx in claimed_indices:
                    _record_import_skip(
                        skipped_entries,
                        mandatory_skipped_entries,
                        index=item["index"],
                        mandatory=item["is_mandatory"],
                        document_id=doc_id,
                        reason="duplicate_hash_target",
                    )
                    continue
                claimed_indices.add(resolved_sec_idx)
                status = "blocked" if item["raw_purpose"] == "blocked" else "active"
                row = _upsert_disclosure_row(
                    db,
                    existing_by_sec,
                    document_id=doc_id,
                    revision_id=resolved_rev_id,
                    section_index=resolved_sec_idx,
                    content_hash=item["target_hash"],
                    purpose=item["effective_purpose"],
                    is_mandatory=item["is_mandatory"],
                    is_shareable=item["is_shareable"],
                    has_price_authority=item["has_price_auth"],
                    aliases=item["aliases"],
                    applicability=item["applicability"],
                    valid_until=item["valid_until"],
                    policy_version=item["policy_version"],
                    status=status,
                    actor_id=actor_id,
                    now=now,
                    preserve_existing_block=already_imported,
                )
                stats[row.status] += 1
            else:
                unmatched_items.append(item)

        # Pass 2: unmatched entries upsert by previous unmatched row hash or pick an unclaimed index
        used_pool = {s.section_index for s in sec_rows} | claimed_indices | set(existing_by_sec.keys())
        next_free_idx = (max(used_pool) + 1) if used_pool else 0
        for item in unmatched_items:
            prior_matches = [
                r for r in existing_by_hash.get(item["target_hash"], [])
                if r.section_index not in claimed_indices
            ]
            if prior_matches:
                resolved_sec_idx = prior_matches[0].section_index
            else:
                legacy_idx = item["legacy_sec_idx"]
                existing_at_legacy = existing_by_sec.get(legacy_idx)
                if legacy_idx not in claimed_indices and (
                    existing_at_legacy is None or existing_at_legacy.content_hash == item["target_hash"]
                ):
                    resolved_sec_idx = legacy_idx
                else:
                    while next_free_idx in claimed_indices or next_free_idx in existing_by_sec:
                        next_free_idx += 1
                    resolved_sec_idx = next_free_idx
                    next_free_idx += 1

            claimed_indices.add(resolved_sec_idx)
            status = "blocked" if item["raw_purpose"] == "blocked" else "needs_review"
            row = _upsert_disclosure_row(
                db,
                existing_by_sec,
                document_id=doc_id,
                revision_id=resolved_rev_id,
                section_index=resolved_sec_idx,
                content_hash=item["target_hash"],
                purpose=item["effective_purpose"],
                is_mandatory=item["is_mandatory"],
                is_shareable=item["is_shareable"],
                has_price_authority=item["has_price_auth"],
                aliases=item["aliases"],
                applicability=item["applicability"],
                valid_until=item["valid_until"],
                policy_version=item["policy_version"],
                status=status,
                actor_id=actor_id,
                now=now,
                preserve_existing_block=already_imported,
            )
            stats[row.status] += 1

    stats["skipped"] = len(skipped_entries)
    stats["mandatory_skipped"] = len(mandatory_skipped_entries)
    imported_rows = stats["active"] + stats["needs_review"] + stats["blocked"]
    import_completed = len(mandatory_skipped_entries) == 0 and imported_rows > 0
    effective_imported = bool(already_imported or import_completed)
    stats["import_completed"] = import_completed
    stats["switched_to_db"] = effective_imported
    db.flush()
    sections.set_disclosures_import_state(
        db,
        imported=effective_imported,
        has_skipped_mandatory=len(mandatory_skipped_entries) > 0,
    )
    sections.bump_disclosures_version(db)
    sections.bump_generation(db)
    if commit:
        db.commit()
    return stats


def _effective_disclosure_purpose(old: KnowledgeDisclosure) -> str:
    if old.is_mandatory:
        return "constraint"
    if old.purpose in VALID_BINDING_PURPOSES:
        return old.purpose
    return "public_fact"


def _prior_disclosure_status(
    old: KnowledgeDisclosure,
    latest_audit_by_id: dict[int, str],
    tainted_rev_ids: set[int],
) -> str:
    if old.status == "blocked" or old.purpose == "blocked":
        return "blocked"
    if old.status != "retired":
        return str(old.status)
    last_action = latest_audit_by_id.get(old.id)
    if last_action == "block_disclosure":
        return "blocked"
    if old.revision_id in tainted_rev_ids or last_action == "return_disclosure" or old.approved_by is None:
        return "needs_review"
    return "active"


def _compute_publish_plan(
    db,
    document: KnowledgeDocument,
    new_revision: KnowledgeRevision,
    prev_revision_id: int | None,
) -> list[dict[str, Any]]:
    """Build deterministic hash inheritance & customer_request plan without index guessing."""
    new_secs = _readonly_section_map(db, new_revision)
    hash_to_secs: dict[str, list[KnowledgeSection | sections.SectionSlice]] = {}
    for sl in new_secs.values():
        hash_to_secs.setdefault(sl.content_hash, []).append(sl)

    sec_metas = {
        m.section_index: m
        for m in db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id == new_revision.id
        ).all()
    }

    plan: list[dict[str, Any]] = []
    covered_sec_indices: set[int] = set()

    prior_disclosures: list[KnowledgeDisclosure] = []
    if prev_revision_id:
        prior_disclosures = db.query(KnowledgeDisclosure).filter(
            KnowledgeDisclosure.document_id == document.id,
            KnowledgeDisclosure.revision_id == prev_revision_id,
            KnowledgeDisclosure.status.in_(("active", "needs_review", "returned", "blocked")),
        ).order_by(KnowledgeDisclosure.id.asc()).all()
    else:
        latest_mandatory_rev_id = (
            db.query(KnowledgeDisclosure.revision_id)
            .filter(
                KnowledgeDisclosure.document_id == document.id,
                KnowledgeDisclosure.is_mandatory.is_(True),
                KnowledgeDisclosure.revision_id != new_revision.id,
            )
            .order_by(
                KnowledgeDisclosure.updated_at.desc(),
                KnowledgeDisclosure.revision_id.desc(),
                KnowledgeDisclosure.id.desc(),
            )
            .limit(1)
            .scalar()
        )
        if latest_mandatory_rev_id is not None:
            prior_disclosures = (
                db.query(KnowledgeDisclosure)
                .filter(
                    KnowledgeDisclosure.document_id == document.id,
                    KnowledgeDisclosure.revision_id == latest_mandatory_rev_id,
                    KnowledgeDisclosure.is_mandatory.is_(True),
                )
                .order_by(KnowledgeDisclosure.id.asc())
                .all()
            )

    latest_audit_by_id: dict[int, str] = {}
    tainted_rev_ids: set[int] = set()
    retired_ids = [int(r.id) for r in prior_disclosures if r.status == "retired"]
    if retired_ids:
        for log in (
            db.query(KnowledgeAuditLog)
            .filter(
                KnowledgeAuditLog.object_type == "disclosure",
                KnowledgeAuditLog.object_id.in_(retired_ids),
                KnowledgeAuditLog.action.in_(("approve_disclosure", "return_disclosure", "block_disclosure")),
            )
            .order_by(KnowledgeAuditLog.id.desc())
            .all()
        ):
            if log.object_id is not None and log.object_id not in latest_audit_by_id:
                latest_audit_by_id[int(log.object_id)] = log.action
        retired_rev_ids = sorted({int(r.revision_id) for r in prior_disclosures if r.status == "retired"})
        tainted_rev_ids = {
            int(row[0])
            for row in db.query(KnowledgeRevisionFlag.revision_id)
            .filter(
                KnowledgeRevisionFlag.revision_id.in_(retired_rev_ids),
                KnowledgeRevisionFlag.flag == "tainted",
            )
            .all()
        }

    matched_items: dict[int, dict[str, Any]] = {}
    unmatched_olds: list[KnowledgeDisclosure] = []

    # Pass 1: unique content_hash matches inherit onto their exact new section_index
    for old in prior_disclosures:
        eff_old_status = _prior_disclosure_status(old, latest_audit_by_id, tainted_rev_ids)
        matches = hash_to_secs.get(old.content_hash, [])
        if len(matches) == 1 and matches[0].section_index not in covered_sec_indices:
            target_sec = matches[0]
            covered_sec_indices.add(target_sec.section_index)
            next_status = "blocked" if eff_old_status == "blocked" else (
                "active" if eff_old_status == "active" else "needs_review"
            )
            matched_items[old.id] = {
                "kind": "inherited_unchanged",
                "old_disclosure": old,
                "eff_old_status": eff_old_status,
                "section": target_sec,
                "section_index": target_sec.section_index,
                "content_hash": target_sec.content_hash,
                "next_status": next_status,
                "needs_attention": next_status != "active",
            }
        else:
            unmatched_olds.append(old)

    # Unmatched (0 or >1 hash hits) NEVER guess an unrelated section: keep synthetic unmapped index
    next_unmapped_idx = max([*new_secs.keys(), *covered_sec_indices], default=-1) + 1
    for old in unmatched_olds:
        eff_old_status = _prior_disclosure_status(old, latest_audit_by_id, tainted_rev_ids)
        unmapped_idx = next_unmapped_idx
        next_unmapped_idx += 1
        next_status = "blocked" if eff_old_status == "blocked" else "needs_review"
        matched_items[old.id] = {
            "kind": "mandatory_recheck" if old.is_mandatory else "content_changed",
            "old_disclosure": old,
            "eff_old_status": eff_old_status,
            "section": None,
            "section_index": unmapped_idx,
            "content_hash": old.content_hash,
            "next_status": next_status,
            "needs_attention": next_status != "blocked",
        }

    for old in prior_disclosures:
        plan.append(matched_items[old.id])

    for sec_idx, meta in sorted(sec_metas.items()):
        if meta.audience != "customer_request" or sec_idx in covered_sec_indices:
            continue
        sec_obj = new_secs.get(sec_idx)
        if sec_obj is None or sec_obj.is_heading_only:
            continue
        plan.append({
            "kind": "new_customer_request",
            "old_disclosure": None,
            "section": sec_obj,
            "section_index": sec_idx,
            "content_hash": sec_obj.content_hash,
            "section_meta": meta,
            "next_status": "needs_review",
            "needs_attention": True,
        })

    return plan


def preview_approval_disclosures(
    db,
    document: KnowledgeDocument,
    candidate_revision: KnowledgeRevision,
) -> list[dict[str, Any]]:
    plan = _compute_publish_plan(db, document, candidate_revision, document.published_revision_id)
    old_sec_pairs = [
        (item["old_disclosure"].revision_id, item["old_disclosure"].section_index)
        for item in plan
        if item["section"] is None and item["old_disclosure"] is not None
    ]
    old_secs: dict[tuple[int, int], KnowledgeSection] = {}
    if old_sec_pairs:
        old_rev_ids = sorted({r for r, _ in old_sec_pairs})
        for s in db.query(KnowledgeSection).filter(
            KnowledgeSection.revision_id.in_(old_rev_ids),
            KnowledgeSection.chunk_no == 0,
        ).all():
            old_secs[(s.revision_id, s.section_index)] = s

    out: list[dict[str, Any]] = []
    for item in plan:
        old: KnowledgeDisclosure | None = item["old_disclosure"]
        sec_obj: KnowledgeSection | None = item["section"]
        meta: KnowledgeSectionMeta | None = item.get("section_meta")
        if not item["needs_attention"] and old is None:
            continue
        fallback_old_sec = old_secs.get((old.revision_id, old.section_index)) if (sec_obj is None and old is not None) else None
        if sec_obj is not None:
            title = sec_obj.title or f"第 {item['section_index']} 段"
            snippet = (sec_obj.body_text or sec_obj.section_text)[:240]
        elif fallback_old_sec is not None:
            old_title = f" · {fallback_old_sec.title}" if fallback_old_sec.title else ""
            title = f"原第 {old.section_index} 段（待重新绑定）{old_title}"
            snippet = (fallback_old_sec.body_text or fallback_old_sec.section_text)[:240]
        else:
            title = f"第 {item['section_index']} 段（待重新绑定）"
            snippet = ""
        purpose = _effective_disclosure_purpose(old) if old is not None else "public_fact"
        out.append({
            "section_index": item["section_index"],
            "title": title,
            "snippet": snippet,
            "content_hash": item["content_hash"],
            "change_kind": item["kind"],
            "previous_status": old.status if old is not None else None,
            "next_status": item["next_status"],
            "is_mandatory": bool(old.is_mandatory) if old is not None else False,
            "is_shareable": bool(old.is_shareable and purpose == "public_fact") if old is not None else False,
            "has_price_authority": bool(old.has_price_authority) if old is not None else False,
            "aliases": list(old.aliases or []) if old is not None else (list(meta.aliases or []) if meta else []),
            "purpose": purpose,
        })
    return out


def inherit_on_publish(
    db,
    document: KnowledgeDocument,
    new_revision: KnowledgeRevision,
    *,
    prev_revision_id: int | None,
    actor_id: int,
    can_dual_approve: bool = False,
    approve_disclosures: bool = False,
    disclosure_overrides: list[dict[str, Any]] | None = None,
) -> None:
    """Apply disclosure hash inheritance & optional same-screen dual approval on publish."""
    from app.knowledge import service

    now = beijing_now()
    plan = _compute_publish_plan(db, document, new_revision, prev_revision_id)

    retired_count = (
        db.query(KnowledgeDisclosure)
        .filter(
            KnowledgeDisclosure.document_id == document.id,
            KnowledgeDisclosure.revision_id != new_revision.id,
            KnowledgeDisclosure.status.in_(("active", "needs_review", "returned", "blocked")),
        )
        .update({KnowledgeDisclosure.status: "retired", KnowledgeDisclosure.updated_at: now}, synchronize_session=False)
    )

    override_by_sec = {
        int(o["section_index"]): o
        for o in (disclosure_overrides or [])
        if "section_index" in o
    }
    dual = bool(approve_disclosures and can_dual_approve)

    for item in plan:
        old: KnowledgeDisclosure | None = item["old_disclosure"]
        meta: KnowledgeSectionMeta | None = item.get("section_meta")
        sec_idx = item["section_index"]
        ov = override_by_sec.get(sec_idx, {})
        next_status = item["next_status"]
        # One-click dual approval activates only unchanged hash-inherited rows (never unmapped/new items)
        if dual and next_status == "needs_review" and item["kind"] == "inherited_unchanged":
            next_status = "active"

        purpose = _effective_disclosure_purpose(old) if old is not None else "public_fact"
        is_mandatory = bool(old.is_mandatory) if old is not None else False

        if "is_shareable" in ov and ov["is_shareable"] and purpose != "public_fact":
            raise service.ValidationError("only public_fact disclosures can be shareable")
        raw_shareable = bool(ov.get("is_shareable", old.is_shareable if old is not None else False))
        is_shareable = raw_shareable if purpose == "public_fact" else False

        has_price_auth = bool(ov.get("has_price_authority", old.has_price_authority if old is not None else False))
        aliases = ov.get("aliases")
        if aliases is None:
            aliases = list(old.aliases or []) if old is not None else (list(meta.aliases or []) if meta else [])
        valid_until = _parse_date_opt(ov["valid_until"]) if "valid_until" in ov else (old.valid_until if old is not None else None)
        applicability = str(ov.get("applicability", old.applicability if old is not None else "") or "")[:240]

        if next_status == "active":
            approved_by = actor_id
            approved_at = now
            if old is not None and not dual and item["kind"] == "inherited_unchanged":
                approved_by = old.approved_by or actor_id
                approved_at = old.approved_at or now
        else:
            approved_by = None
            approved_at = None

        db.add(
            KnowledgeDisclosure(
                document_id=document.id,
                revision_id=new_revision.id,
                section_index=sec_idx,
                content_hash=item["content_hash"],
                purpose=purpose,
                is_mandatory=is_mandatory,
                is_shareable=is_shareable,
                has_price_authority=has_price_auth,
                aliases=[str(a).strip() for a in aliases if str(a).strip()][:20],
                applicability=applicability,
                valid_until=valid_until,
                policy_version=old.policy_version if old is not None else "hub-v1",
                status=next_status,
                approved_by=approved_by,
                approved_at=approved_at,
                return_note=old.return_note if (old is not None and next_status == "blocked") else None,
                inherited_from_id=old.id if old is not None else None,
                created_by=actor_id,
                created_at=now,
                updated_at=now,
            )
        )
    if plan or retired_count:
        sections.bump_disclosures_version(db)
    db.flush()


def _readable_libraries_clause(db, identity: dict):
    uid = access.user_id(identity)
    member_lib_ids = db.query(KnowledgeLibraryMember.library_id).filter(
        KnowledgeLibraryMember.user_id == uid
    )
    return or_(
        KnowledgeLibrary.id.in_(member_lib_ids),
        and_(
            KnowledgeLibrary.category == "company",
            KnowledgeLibrary.visibility == "all_readers",
            KnowledgeLibrary.managed_by.is_(None),
        ),
    )


def list_disclosures(
    db,
    identity: dict,
    *,
    status_filter: str | None = None,
    include_retired: bool = False,
    document_id: int | None = None,
    library_id: int | None = None,
    keyword: str | None = None,
    sort_field: str | None = None,
    sort_order: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    require_disclosure_review(identity)
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 200))

    query = (
        db.query(KnowledgeDisclosure, KnowledgeDocument, KnowledgeLibrary, KnowledgeRevision)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeDisclosure.document_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeDisclosure.revision_id)
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeLibrary.deleted_at.is_(None),
        )
    )
    if not access.is_super_admin(identity):
        query = query.filter(_readable_libraries_clause(db, identity))

    if status_filter:
        query = query.filter(KnowledgeDisclosure.status == status_filter)
    elif not include_retired:
        query = query.filter(KnowledgeDisclosure.status != "retired")

    if document_id is not None:
        query = query.filter(KnowledgeDisclosure.document_id == document_id)
    if library_id is not None:
        query = query.filter(KnowledgeDocument.library_id == library_id)

    clean_kw = (keyword or "").strip()
    if clean_kw:
        like_pat = f"%{clean_kw}%"
        sec_hit_subq = db.query(KnowledgeSection.revision_id).filter(
            KnowledgeSection.chunk_no == 0,
            or_(
                KnowledgeSection.title.ilike(like_pat),
                KnowledgeSection.section_text.ilike(like_pat),
            ),
        )
        query = query.filter(
            or_(
                KnowledgeDocument.title.ilike(like_pat),
                KnowledgeRevision.title.ilike(like_pat),
                KnowledgeLibrary.name.ilike(like_pat),
                KnowledgeDisclosure.applicability.ilike(like_pat),
                KnowledgeDisclosure.return_note.ilike(like_pat),
                KnowledgeDisclosure.revision_id.in_(sec_hit_subq),
            )
        )

    total = query.count()
    ordered_query = apply_list_sort(
        query,
        sort_field,
        sort_order,
        {
            "document_title": KnowledgeDocument.title,
            "library_name": KnowledgeLibrary.name,
            "purpose": KnowledgeDisclosure.purpose,
            "status": KnowledgeDisclosure.status,
            "is_shareable": KnowledgeDisclosure.is_shareable,
            "valid_until": KnowledgeDisclosure.valid_until,
            "updated_at": KnowledgeDisclosure.updated_at,
        },
        default=(KnowledgeDisclosure.is_mandatory.desc(), KnowledgeDisclosure.updated_at.desc()),
        tie_breakers=(KnowledgeDisclosure.id.desc(),),
    )
    rows = ordered_query.offset((page - 1) * page_size).limit(page_size).all()

    rev_ids = sorted({d.revision_id for d, _, _, _ in rows} | {doc.published_revision_id for _, doc, _, _ in rows if doc.published_revision_id})
    sections_map: dict[tuple[int, int], KnowledgeSection] = {}
    rev_sections_list: dict[int, list[dict[str, Any]]] = {}
    meta_map: dict[tuple[int, int], KnowledgeSectionMeta] = {}
    if rev_ids:
        for s in db.query(KnowledgeSection).filter(
            KnowledgeSection.revision_id.in_(rev_ids),
            KnowledgeSection.chunk_no == 0,
        ).order_by(KnowledgeSection.section_index.asc()).all():
            sections_map[(s.revision_id, s.section_index)] = s
            if not s.is_heading_only:
                rev_sections_list.setdefault(s.revision_id, []).append({
                    "section_index": s.section_index,
                    "title": s.title or f"第 {s.section_index} 段",
                })
        for m in db.query(KnowledgeSectionMeta).filter(
            KnowledgeSectionMeta.revision_id.in_(rev_ids)
        ).all():
            meta_map[(m.revision_id, m.section_index)] = m

    items: list[dict[str, Any]] = []
    for disc, doc, lib, rev in rows:
        sec_obj = sections_map.get((disc.revision_id, disc.section_index))
        sec_meta = meta_map.get((disc.revision_id, disc.section_index))
        is_current = bool(doc.published_revision_id is not None and doc.published_revision_id == disc.revision_id)
        items.append({
            "id": disc.id,
            "document_id": disc.document_id,
            "document_title": rev.title or doc.title,
            "library_id": lib.id,
            "library_name": lib.name,
            "revision_id": disc.revision_id,
            "version_no": rev.version_no,
            "is_current_published": is_current,
            "section_index": disc.section_index,
            "section_title": sec_obj.title if sec_obj is not None else "",
            "section_text": sec_obj.section_text if sec_obj is not None else "",
            "body_text": sec_obj.body_text if sec_obj is not None else "",
            "available_sections": rev_sections_list.get(disc.revision_id, []) if sec_obj is None and is_current else [],
            "content_hash": disc.content_hash,
            "audience": sec_meta.audience if sec_meta is not None else "internal",
            "en_text": sec_meta.en_text if sec_meta is not None else None,
            "is_en_verified": bool(sec_meta.is_en_verified) if sec_meta is not None else False,
            "purpose": disc.purpose,
            "is_mandatory": bool(disc.is_mandatory),
            "is_shareable": bool(disc.is_shareable),
            "has_price_authority": bool(disc.has_price_authority),
            "aliases": list(disc.aliases or []),
            "applicability": disc.applicability or "",
            "valid_until": disc.valid_until.isoformat() if disc.valid_until else None,
            "policy_version": disc.policy_version,
            "status": disc.status,
            "approved_by": disc.approved_by,
            "approved_at": disc.approved_at.isoformat() if disc.approved_at else None,
            "return_note": disc.return_note,
            "inherited_from_id": disc.inherited_from_id,
            "updated_at": disc.updated_at.isoformat() if disc.updated_at else None,
        })
    return page_result(items, total, page, page_size)


def _disclosure_for_update(db, disclosure_id: int) -> KnowledgeDisclosure:
    from app.knowledge import service

    row = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.id == disclosure_id
    ).with_for_update().first()
    if row is None:
        raise service.NotFoundError("knowledge disclosure not found")
    return row


def _can_read_disclosure_library(db, identity: dict, library_id: int) -> bool:
    if access.can(db, identity, library_id, "read"):
        return True
    if has_disclosure_review(identity):
        lib = db.query(KnowledgeLibrary).filter(
            KnowledgeLibrary.id == library_id,
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.status == "active",
            KnowledgeLibrary.managed_by.is_(None),
            KnowledgeLibrary.category == "company",
            KnowledgeLibrary.visibility == "all_readers",
        ).first()
        return lib is not None
    return False


def _require_current_published_doc(db, identity: dict, row: KnowledgeDisclosure) -> tuple[KnowledgeDocument, KnowledgeRevision]:
    from app.knowledge import service

    doc = db.query(KnowledgeDocument).filter(
        KnowledgeDocument.id == row.document_id,
        KnowledgeDocument.deleted_at.is_(None),
    ).first()
    if doc is None or not _can_read_disclosure_library(db, identity, doc.library_id):
        raise service.NotFoundError("knowledge document not found")
    if row.status == "retired" or doc.published_revision_id is None or int(row.revision_id) != int(doc.published_revision_id):
        raise service.ConflictError("disclosure is retired or not on current published revision")
    rev = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == row.revision_id).first()
    if rev is None:
        raise service.NotFoundError("published revision not found")
    return doc, rev


def approve_disclosure(
    db,
    identity: dict,
    disclosure_id: int,
    *,
    section_index: int | None = None,
    is_shareable: bool = False,
    has_price_authority: bool = False,
    aliases: list[str] | None = None,
    valid_until: date | str | None = None,
    applicability: str | None = None,
) -> dict[str, Any]:
    from app.knowledge import service

    require_disclosure_review(identity)
    row = _disclosure_for_update(db, disclosure_id)
    doc, rev = _require_current_published_doc(db, identity, row)
    if row.status not in APPROVABLE_STATUSES:
        raise service.ConflictError(f"disclosure in status '{row.status}' cannot be approved")

    target_sec_idx = int(section_index) if section_index is not None else int(row.section_index)
    sec_map = _section_map(db, doc, rev)
    target_sec = sec_map.get(target_sec_idx)
    if target_sec is None or target_sec.is_heading_only:
        raise service.ValidationError("target section does not exist in current published revision")

    candidate_purpose = _effective_disclosure_purpose(row)
    candidate_shareable = bool(is_shareable)
    candidate_price = bool(has_price_authority)
    candidate_aliases = (
        [str(a).strip() for a in aliases if str(a).strip()]
        if aliases is not None
        else [str(a).strip() for a in (row.aliases or []) if str(a).strip()]
    )
    candidate_valid_until = _parse_date_opt(valid_until)
    candidate_app = applicability.strip()[:240] if applicability is not None else (row.applicability or "")

    _validate_binding_candidate(
        db,
        document_id=row.document_id,
        revision_id=row.revision_id,
        section_index=target_sec_idx,
        content_hash=target_sec.content_hash,
        purpose=candidate_purpose,
        is_mandatory=bool(row.is_mandatory),
        is_shareable=candidate_shareable,
        aliases=candidate_aliases,
        policy_version=row.policy_version or "hub-v1",
        applicability=candidate_app,
        valid_until=candidate_valid_until,
        has_price_authority=candidate_price,
        current_disclosure_id=row.id,
        check_duplicate=True,
    )

    now = beijing_now()
    row.section_index = target_sec_idx
    row.content_hash = target_sec.content_hash
    row.purpose = candidate_purpose
    row.is_shareable = candidate_shareable
    row.has_price_authority = candidate_price
    row.aliases = candidate_aliases
    row.valid_until = candidate_valid_until
    row.applicability = candidate_app
    row.status = "active"
    row.approved_by = access.user_id(identity)
    row.approved_at = now
    row.return_note = None
    row.updated_at = now

    service._audit(
        db,
        identity,
        doc.library_id,
        "approve_disclosure",
        "disclosure",
        row.id,
        row.revision_id,
        detail={
            "section_index": row.section_index,
            "is_shareable": row.is_shareable,
            "has_price_authority": row.has_price_authority,
        },
    )
    sections.bump_disclosures_version(db)
    sections.bump_generation(db)
    db.commit()
    return {
        "id": row.id,
        "document_id": row.document_id,
        "revision_id": row.revision_id,
        "section_index": row.section_index,
        "purpose": row.purpose,
        "status": row.status,
        "is_shareable": bool(row.is_shareable),
        "has_price_authority": bool(row.has_price_authority),
        "aliases": list(row.aliases or []),
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
        "applicability": row.applicability or "",
        "approved_by": row.approved_by,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
    }


def return_disclosure(
    db,
    identity: dict,
    disclosure_id: int,
    *,
    return_note: str,
) -> dict[str, Any]:
    from app.knowledge import service

    require_disclosure_review(identity)
    clean_note = (return_note or "").strip()
    if not clean_note:
        raise service.ValidationError("return_note is required")
    row = _disclosure_for_update(db, disclosure_id)
    doc, _ = _require_current_published_doc(db, identity, row)
    if row.status not in RETURNABLE_STATUSES:
        raise service.ConflictError(f"disclosure in status '{row.status}' cannot be returned")

    now = beijing_now()
    row.status = "returned"
    row.approved_by = None
    row.approved_at = None
    row.return_note = clean_note[:512]
    row.updated_at = now
    service._audit(
        db,
        identity,
        doc.library_id,
        "return_disclosure",
        "disclosure",
        row.id,
        row.revision_id,
        detail={"return_note": row.return_note},
    )
    sections.bump_disclosures_version(db)
    sections.bump_generation(db)
    db.commit()
    return {"id": row.id, "status": row.status, "return_note": row.return_note}


def block_disclosure(
    db,
    identity: dict,
    disclosure_id: int,
    *,
    return_note: str = "",
) -> dict[str, Any]:
    from app.knowledge import service

    require_disclosure_review(identity)
    row = _disclosure_for_update(db, disclosure_id)
    doc, _ = _require_current_published_doc(db, identity, row)
    if row.status == "retired":
        raise service.ConflictError("retired disclosure cannot be blocked")

    now = beijing_now()
    # Keep original purpose intact so a subsequent approve restores constraint vs public_fact accurately
    row.status = "blocked"
    row.approved_by = None
    row.approved_at = None
    row.return_note = (return_note or "").strip()[:512] or "blocked by reviewer"
    row.updated_at = now
    service._audit(
        db,
        identity,
        doc.library_id,
        "block_disclosure",
        "disclosure",
        row.id,
        row.revision_id,
        detail={"return_note": row.return_note, "purpose": row.purpose},
    )
    sections.bump_disclosures_version(db)
    sections.bump_generation(db)
    db.commit()
    return {"id": row.id, "status": row.status, "purpose": row.purpose, "return_note": row.return_note}


def restore_disclosures_for_fallback(
    db,
    document: KnowledgeDocument,
    fallback_rev: KnowledgeRevision,
    retired_sources: list[tuple[KnowledgeDisclosure, str]],
    *,
    actor_id: int,
    now: datetime,
) -> None:
    """Restore existing disclosures on fallback revision without reactivating returned/blocked items."""
    blocked_hashes = {src.content_hash for src, st in retired_sources if st == "blocked" or src.purpose == "blocked"}
    blocked_parent_ids = {
        int(src.inherited_from_id)
        for src, st in retired_sources
        if (st == "blocked" or src.purpose == "blocked") and src.inherited_from_id
    }
    returned_hashes = {src.content_hash for src, st in retired_sources if st == "returned"}
    returned_parent_ids = {
        int(src.inherited_from_id)
        for src, st in retired_sources
        if st == "returned" and src.inherited_from_id
    }

    existing = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.document_id == document.id,
        KnowledgeDisclosure.revision_id == fallback_rev.id,
    ).order_by(KnowledgeDisclosure.id.asc()).all()
    if existing:
        existing_ids = [r.id for r in existing]
        latest_audit_by_id: dict[int, str] = {}
        for log in (
            db.query(KnowledgeAuditLog)
            .filter(
                KnowledgeAuditLog.object_type == "disclosure",
                KnowledgeAuditLog.object_id.in_(existing_ids),
                KnowledgeAuditLog.action.in_(("approve_disclosure", "return_disclosure", "block_disclosure")),
            )
            .order_by(KnowledgeAuditLog.id.desc())
            .all()
        ):
            if log.object_id is not None and log.object_id not in latest_audit_by_id:
                latest_audit_by_id[int(log.object_id)] = log.action

        for row in existing:
            if row.status != "retired":
                continue
            last_action = latest_audit_by_id.get(row.id)
            if (
                row.id in blocked_parent_ids
                or row.content_hash in blocked_hashes
                or row.purpose == "blocked"
                or last_action == "block_disclosure"
            ):
                row.status = "blocked"
                row.approved_by = None
                row.approved_at = None
            elif (
                row.id in returned_parent_ids
                or row.content_hash in returned_hashes
                or last_action == "return_disclosure"
                or row.approved_by is None
            ):
                row.status = "needs_review"
                row.approved_by = None
                row.approved_at = None
            else:
                row.status = "active"
            row.updated_at = now
        db.flush()
        return

    if not retired_sources:
        return

    new_secs = _section_map(db, document, fallback_rev)
    hash_to_secs: dict[str, list[KnowledgeSection]] = {}
    for sec in new_secs.values():
        hash_to_secs.setdefault(sec.content_hash, []).append(sec)

    covered: set[int] = set()
    planned: dict[int, tuple[KnowledgeDisclosure, str, KnowledgeSection | None, int, str, str]] = {}
    unmatched: list[tuple[KnowledgeDisclosure, str]] = []

    for old, old_status in retired_sources:
        matches = hash_to_secs.get(old.content_hash, [])
        if len(matches) == 1 and matches[0].section_index not in covered:
            sec = matches[0]
            covered.add(sec.section_index)
            if old_status == "blocked" or old.purpose == "blocked":
                next_status = "blocked"
            elif old_status == "active" and old.approved_by is not None:
                next_status = "active"
            else:
                next_status = "needs_review"
            planned[old.id] = (old, old_status, sec, sec.section_index, sec.content_hash, next_status)
        else:
            unmatched.append((old, old_status))

    next_unmapped_idx = max([*new_secs.keys(), *covered], default=-1) + 1
    for old, old_status in unmatched:
        sec_idx = next_unmapped_idx
        next_unmapped_idx += 1
        next_status = "blocked" if (old_status == "blocked" or old.purpose == "blocked") else "needs_review"
        planned[old.id] = (old, old_status, None, sec_idx, old.content_hash, next_status)

    for old, _ in retired_sources:
        old_row, _, _, sec_idx, sec_hash, next_status = planned[old.id]
        purpose = _effective_disclosure_purpose(old_row)
        db.add(
            KnowledgeDisclosure(
                document_id=document.id,
                revision_id=fallback_rev.id,
                section_index=sec_idx,
                content_hash=sec_hash,
                purpose=purpose,
                is_mandatory=bool(old_row.is_mandatory),
                is_shareable=bool(old_row.is_shareable) if purpose == "public_fact" else False,
                has_price_authority=bool(old_row.has_price_authority),
                aliases=list(old_row.aliases or []),
                applicability=old_row.applicability or "",
                valid_until=old_row.valid_until,
                policy_version=old_row.policy_version,
                status=next_status,
                approved_by=old_row.approved_by if next_status == "active" else None,
                approved_at=old_row.approved_at if next_status == "active" else None,
                return_note=old_row.return_note if next_status == "blocked" else None,
                inherited_from_id=old_row.id,
                created_by=actor_id,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()
