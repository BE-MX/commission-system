"""Load reviewed release bindings from disclosures, with explicit environment overrides by hash or section."""

import json
from pathlib import Path

from app.knowledge.models import KnowledgeDisclosure
from app.knowledge.reply_sources import parse_bindings
from app.whatsapp_translation.reply_state import error

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_db_disclosures(db) -> list[dict] | None:
    if db is None:
        return None
    total = db.query(KnowledgeDisclosure.id).limit(1).first()
    if total is None:
        return None
    rows = (
        db.query(KnowledgeDisclosure)
        .filter(
            (KnowledgeDisclosure.status == "active")
            | (KnowledgeDisclosure.status == "blocked")
            | (
                KnowledgeDisclosure.is_mandatory.is_(True)
                & (KnowledgeDisclosure.status == "needs_review")
            )
        )
        .order_by(KnowledgeDisclosure.id.asc())
        .all()
    )
    items: list[dict] = []
    for row in rows:
        purpose = "blocked" if row.status == "blocked" else row.purpose
        if purpose not in {"method", "public_fact", "constraint", "blocked"}:
            purpose = "public_fact"
        items.append(
            {
                "document_id": row.document_id,
                "revision_id": row.revision_id,
                "section_index": row.section_index,
                "content_hash": row.content_hash,
                "policy_version": row.policy_version or "hub-v1",
                "purpose": purpose,
                "mandatory": bool(row.is_mandatory),
                "aliases": list(row.aliases or []),
                "applicability": row.applicability or "",
                "valid_until": row.valid_until,
                "shareable_text": bool(row.is_shareable),
                "has_price_authority": bool(row.has_price_authority),
                "disclosure_status": "blocked" if row.status == "blocked" else (
                    "needs_review" if row.status == "needs_review" else "active"
                ),
            }
        )
    return items


def source_profile(settings, db=None):
    values = _load_db_disclosures(db)
    if values is None:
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
    # Validate both lists before merging; env overrides match (document_id, content_hash) first,
    # then fallback to (document_id, section_index). An explicit blocked override stays blocked.
    try:
        base = list(parse_bindings(values))
        overrides = parse_bindings(settings.WHATSAPP_REPLY_SOURCE_BINDINGS)
        for ov in overrides:
            exact_matches = [
                idx for idx, b in enumerate(base)
                if (b.document_id, b.section_index, b.content_hash) == (ov.document_id, ov.section_index, ov.content_hash)
            ]
            if exact_matches:
                base[exact_matches[0]] = ov
                continue
            hash_matches = [
                idx for idx, b in enumerate(base)
                if (b.document_id, b.content_hash) == (ov.document_id, ov.content_hash)
            ]
            if len(hash_matches) == 1:
                base[hash_matches[0]] = ov
                continue
            sec_matches = [
                idx for idx, b in enumerate(base)
                if (b.document_id, b.section_index) == (ov.document_id, ov.section_index)
            ]
            if sec_matches:
                base[sec_matches[0]] = ov
                continue
            base.append(ov)
        return parse_bindings([b.model_dump(mode='json') for b in base])
    except (ValueError, TypeError):
        raise error('reply_configuration_invalid', 503) from None
