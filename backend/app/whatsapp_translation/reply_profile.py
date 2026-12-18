"""Load reviewed release bindings from disclosures, with explicit environment overrides by hash or section."""

import json
import logging
from pathlib import Path

from sqlalchemy import or_

from app.knowledge import sections
from app.knowledge.models import KnowledgeDisclosure, KnowledgeDocument
from app.knowledge.reply_sources import SourceBinding, parse_bindings
from app.whatsapp_translation.reply_state import error

logger = logging.getLogger("commission.whatsapp_reply")
REPO_ROOT = Path(__file__).resolve().parents[3]
_VALID_DB_PURPOSES = frozenset({"method", "public_fact", "constraint", "blocked"})


def _mandatory_fail_closed_sentinel(
    *,
    document_id: int,
    revision_id: int,
    section_index: int,
    policy_version: str = "hub-invalid",
    disclosure_status: str = "needs_review",
) -> SourceBinding:
    return SourceBinding(
        document_id=max(1, int(document_id)),
        revision_id=max(1, int(revision_id)),
        section_index=max(0, int(section_index)),
        content_hash="0" * 64,
        policy_version=(policy_version or "hub-invalid")[:64],
        purpose="constraint",
        mandatory=True,
        aliases=[],
        applicability="",
        valid_until=None,
        shareable_text=False,
        has_price_authority=False,
        disclosure_status=disclosure_status if disclosure_status in {"needs_review", "blocked"} else "needs_review",
    )


def _should_use_db_disclosures(settings, db) -> bool:
    if db is None:
        return False
    if sections.is_disclosures_imported(db):
        return True
    if (getattr(settings, "WHATSAPP_REPLY_SOURCE_PROFILE", None) or "").strip():
        return False
    return db.query(KnowledgeDisclosure.id).limit(1).first() is not None


def _row_to_source_binding(row: KnowledgeDisclosure, *, is_orphan_mandatory: bool) -> SourceBinding | None:
    raw_purpose = (row.purpose or "").strip()
    if raw_purpose not in _VALID_DB_PURPOSES:
        logger.warning(
            "Skipping/failing closed disclosure with unknown purpose=%r id=%s document_id=%s",
            raw_purpose,
            row.id,
            row.document_id,
        )
        print(f"[reply_profile] unknown disclosure purpose={raw_purpose!r} id={row.id}", flush=True)
        if row.is_mandatory:
            return _mandatory_fail_closed_sentinel(
                document_id=row.document_id,
                revision_id=row.revision_id,
                section_index=row.section_index,
                policy_version=row.policy_version or "hub-invalid",
            )
        return None

    if row.is_mandatory:
        if raw_purpose not in {"constraint", "blocked"} or bool(row.is_shareable):
            logger.warning(
                "Invalid mandatory disclosure id=%s document_id=%s purpose=%r is_shareable=%s; forcing fail-closed",
                row.id,
                row.document_id,
                raw_purpose,
                row.is_shareable,
            )
            print(f"[reply_profile] invalid mandatory disclosure id={row.id} fail-closed", flush=True)
            return _mandatory_fail_closed_sentinel(
                document_id=row.document_id,
                revision_id=row.revision_id,
                section_index=row.section_index,
                policy_version=row.policy_version or "hub-invalid",
            )
        eff_purpose = "constraint"
        if is_orphan_mandatory:
            disc_status = "blocked" if (row.status == "blocked" or raw_purpose == "blocked") else "needs_review"
        else:
            disc_status = (
                "active"
                if row.status == "active"
                else ("blocked" if (row.status == "blocked" or raw_purpose == "blocked") else "needs_review")
            )
        eff_shareable = False
    else:
        if bool(row.is_shareable) and raw_purpose != "public_fact":
            logger.warning(
                "Invalid shareable non-public disclosure id=%s purpose=%r; skipping",
                row.id,
                raw_purpose,
            )
            print(f"[reply_profile] invalid non-mandatory shareable disclosure id={row.id}; skipped", flush=True)
            return None
        eff_purpose = "blocked" if row.status == "blocked" else raw_purpose
        disc_status = "blocked" if row.status == "blocked" else "active"
        eff_shareable = bool(row.is_shareable) if eff_purpose == "public_fact" else False

    try:
        return SourceBinding.model_validate(
            {
                "document_id": row.document_id,
                "revision_id": row.revision_id,
                "section_index": row.section_index,
                "content_hash": row.content_hash,
                "policy_version": row.policy_version or "hub-v1",
                "purpose": eff_purpose,
                "mandatory": bool(row.is_mandatory),
                "aliases": list(row.aliases or []),
                "applicability": row.applicability or "",
                "valid_until": row.valid_until,
                "shareable_text": eff_shareable,
                "has_price_authority": bool(row.has_price_authority),
                "disclosure_status": disc_status,
            }
        )
    except ValueError as exc:
        logger.warning(
            "Invalid DB disclosure id=%s document_id=%s (%s); failing closed",
            row.id,
            row.document_id,
            exc,
        )
        print(f"[reply_profile] invalid DB disclosure id={row.id}: {exc}", flush=True)
        if row.is_mandatory:
            return _mandatory_fail_closed_sentinel(
                document_id=row.document_id,
                revision_id=row.revision_id,
                section_index=row.section_index,
                policy_version=row.policy_version or "hub-invalid",
            )
        return None


def _load_db_disclosures(db) -> list[SourceBinding]:
    group_a = (
        db.query(KnowledgeDisclosure)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeDisclosure.document_id)
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.published_revision_id.isnot(None),
            KnowledgeDisclosure.revision_id == KnowledgeDocument.published_revision_id,
            or_(
                KnowledgeDisclosure.is_mandatory.is_(True),
                KnowledgeDisclosure.status.in_(("active", "blocked")),
            ),
        )
        .order_by(KnowledgeDisclosure.id.asc())
        .all()
    )

    covered_mandatory_docs = {int(r.document_id) for r in group_a if r.is_mandatory}
    orphan_query = db.query(KnowledgeDisclosure).filter(KnowledgeDisclosure.is_mandatory.is_(True))
    if covered_mandatory_docs:
        orphan_query = orphan_query.filter(KnowledgeDisclosure.document_id.notin_(sorted(covered_mandatory_docs)))
    orphan_candidates = orphan_query.order_by(
        KnowledgeDisclosure.document_id.asc(),
        KnowledgeDisclosure.revision_id.desc(),
        KnowledgeDisclosure.id.asc(),
    ).all()

    latest_rev_by_doc: dict[int, int] = {}
    group_b: list[KnowledgeDisclosure] = []
    orphan_row_ids: set[int] = set()
    for row in orphan_candidates:
        doc_id = int(row.document_id)
        if doc_id not in latest_rev_by_doc:
            latest_rev_by_doc[doc_id] = int(row.revision_id)
        if int(row.revision_id) == latest_rev_by_doc[doc_id]:
            group_b.append(row)
            orphan_row_ids.add(id(row))

    grouped: dict[tuple[int, int], list[KnowledgeDisclosure]] = {}
    for row in [*group_a, *group_b]:
        grouped.setdefault((int(row.document_id), int(row.section_index)), []).append(row)

    result: list[SourceBinding] = []
    for (doc_id, sec_idx), dup_rows in grouped.items():
        if len(dup_rows) > 1:
            logger.warning(
                "Duplicate DB disclosure rows for document_id=%s section_index=%s (count=%s)",
                doc_id,
                sec_idx,
                len(dup_rows),
            )
            print(
                f"[reply_profile] duplicate DB disclosure rows document_id={doc_id} section_index={sec_idx}",
                flush=True,
            )
            if any(bool(r.is_mandatory) for r in dup_rows):
                result.append(
                    _mandatory_fail_closed_sentinel(
                        document_id=doc_id,
                        revision_id=dup_rows[0].revision_id,
                        section_index=sec_idx,
                        policy_version="hub-duplicate",
                    )
                )
            else:
                result.append(
                    SourceBinding(
                        document_id=max(1, doc_id),
                        revision_id=max(1, int(dup_rows[0].revision_id)),
                        section_index=max(0, sec_idx),
                        content_hash="0" * 64,
                        policy_version="hub-duplicate",
                        purpose="blocked",
                        mandatory=False,
                        disclosure_status="blocked",
                    )
                )
            continue

        single = dup_rows[0]
        converted = _row_to_source_binding(single, is_orphan_mandatory=(id(single) in orphan_row_ids))
        if converted is not None:
            result.append(converted)

    if sections.has_skipped_mandatory(db):
        max_doc_id = max((b.document_id for b in result), default=0)
        result.append(
            _mandatory_fail_closed_sentinel(
                document_id=max_doc_id + 1,
                revision_id=1,
                section_index=0,
                policy_version="hub-import-incomplete",
            )
        )

    return result


def is_section_blocked_by_env(
    settings,
    *,
    document_id: int,
    section_index: int,
    content_hash: str,
) -> bool:
    """Return True if explicit env override blocks this (doc, section, hash) binding."""
    raw = getattr(settings, "WHATSAPP_REPLY_SOURCE_BINDINGS", None) or []
    if not raw:
        return False
    try:
        overrides = parse_bindings(list(raw))
    except (ValueError, TypeError) as error:
        logger.warning(
            "Invalid WHATSAPP_REPLY_SOURCE_BINDINGS; failing closed for document_id=%s section_index=%s error=%s",
            document_id,
            section_index,
            type(error).__name__,
        )
        print(
            f"[reply_profile] invalid WHATSAPP_REPLY_SOURCE_BINDINGS; failing closed "
            f"document_id={document_id} section_index={section_index} error={type(error).__name__}",
            flush=True,
        )
        return True
    for ov in overrides:
        if ov.document_id != document_id:
            continue
        is_block = ov.purpose == "blocked" or ov.disclosure_status == "blocked"
        if not is_block:
            continue
        if ov.content_hash == content_hash or ov.section_index == section_index:
            return True
    return False


def source_profile(settings, db=None):
    if _should_use_db_disclosures(settings, db):
        base = _load_db_disclosures(db)
    else:
        values = []
        if settings.WHATSAPP_REPLY_SOURCE_PROFILE:
            path = Path(settings.WHATSAPP_REPLY_SOURCE_PROFILE)
            if not path.is_absolute():
                path = REPO_ROOT / path
            try:
                if path.stat().st_size > 512000:
                    raise ValueError('profile too large')
                values = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(values, list):
                    raise ValueError('profile must be a list')
            except (OSError, ValueError):
                raise error('reply_configuration_invalid', 503) from None
        try:
            base = list(parse_bindings(values))
        except (ValueError, TypeError):
            raise error('reply_configuration_invalid', 503) from None

    # Env overrides match (document_id, section_index, content_hash) -> unique (document_id, content_hash) ->
    # (document_id, section_index). On unique hash match keep matched section_index/revision_id; blocking a mandatory
    # red line preserves mandatory=True and fails closed instead of removing the constraint.
    try:
        overrides = parse_bindings(settings.WHATSAPP_REPLY_SOURCE_BINDINGS)
        for ov in overrides:
            exact_matches = [
                idx for idx, b in enumerate(base)
                if (b.document_id, b.section_index, b.content_hash) == (ov.document_id, ov.section_index, ov.content_hash)
            ]
            match_idx: int | None = None
            match_kind = "new"
            if exact_matches:
                match_idx = exact_matches[0]
                match_kind = "exact"
            else:
                hash_matches = [
                    idx for idx, b in enumerate(base)
                    if (b.document_id, b.content_hash) == (ov.document_id, ov.content_hash)
                ]
                if len(hash_matches) == 1:
                    match_idx = hash_matches[0]
                    match_kind = "hash"
                else:
                    sec_matches = [
                        idx for idx, b in enumerate(base)
                        if (b.document_id, b.section_index) == (ov.document_id, ov.section_index)
                    ]
                    if sec_matches:
                        match_idx = sec_matches[0]
                        match_kind = "section"

            if match_idx is None:
                base.append(ov)
                continue

            matched = base[match_idx]
            target_sec_idx = matched.section_index if match_kind == "hash" else ov.section_index
            target_rev_id = matched.revision_id if match_kind == "hash" else ov.revision_id
            if matched.mandatory and (ov.purpose == "blocked" or ov.disclosure_status == "blocked"):
                base[match_idx] = matched.model_copy(
                    update={
                        "revision_id": target_rev_id,
                        "section_index": target_sec_idx,
                        "purpose": "constraint",
                        "mandatory": True,
                        "disclosure_status": "blocked",
                        "shareable_text": False,
                        "policy_version": ov.policy_version,
                    }
                )
            elif matched.mandatory and ov.purpose != "constraint":
                logger.warning(
                    "Env override attempted to downgrade mandatory binding document_id=%s section_index=%s to purpose=%s; forcing constraint needs_review",
                    matched.document_id,
                    target_sec_idx,
                    ov.purpose,
                )
                base[match_idx] = matched.model_copy(
                    update={
                        "revision_id": target_rev_id,
                        "section_index": target_sec_idx,
                        "purpose": "constraint",
                        "mandatory": True,
                        "disclosure_status": "needs_review",
                        "shareable_text": False,
                        "policy_version": ov.policy_version,
                    }
                )
            else:
                updates = {
                    "revision_id": target_rev_id,
                    "section_index": target_sec_idx,
                }
                if matched.mandatory:
                    updates["mandatory"] = True
                if matched.disclosure_status != "active" and ov.disclosure_status == "active":
                    updates["disclosure_status"] = matched.disclosure_status
                base[match_idx] = ov.model_copy(update=updates)
        return parse_bindings([b.model_dump(mode='json') for b in base])
    except (ValueError, TypeError):
        raise error('reply_configuration_invalid', 503) from None
