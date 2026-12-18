"""Approved customer-facing knowledge cards for the paired extension."""

from __future__ import annotations

import hashlib
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field

from app.auth.models import ArkUser
from app.auth.service import get_live_user_authorization
from app.core.time import beijing_now, beijing_today
from app.knowledge import access, retrieval
from app.knowledge.models import (
    KnowledgeAuditLog,
    KnowledgeDisclosure,
    KnowledgeSection,
    KnowledgeSectionMeta,
)
from app.whatsapp_translation.auth import require_supported_extension
from app.whatsapp_translation.errors import WhatsAppTranslationError
from app.whatsapp_translation.models import TranslationDevice


MAX_QUERY_CHARS = 200
MAX_CARDS = 10
MAX_REDLINES = 3


class KnowledgeCardsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    q: str = Field(default="", max_length=MAX_QUERY_CHARS)


def _error(code: str, status: int = 403) -> WhatsAppTranslationError:
    return WhatsAppTranslationError(status, code, "WhatsApp knowledge request could not be completed")


def _live_knowledge_actor(db, identity) -> dict:
    """Rebuild the paired human identity and current grants at request time."""
    db.rollback()
    db.expire_all()
    device = db.query(TranslationDevice).filter(
        TranslationDevice.id == identity.device_id,
        TranslationDevice.user_id == identity.user_id,
        TranslationDevice.is_active.is_(True),
        TranslationDevice.expires_at > beijing_now(),
    ).first()
    if device is None:
        raise _error("device_revoked")
    user = db.get(ArkUser, identity.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise _error("user_inactive")
    roles, permissions = get_live_user_authorization(db, user.id)
    actor = {"sub": str(user.id), "roles": roles, "permissions": permissions}
    if not access.has_platform(actor, "knowledge:read"):
        raise _error("knowledge_permission_denied")
    return actor


def _approved_disclosures(db, hits: list[dict]) -> dict[tuple[int, int, int, str], KnowledgeDisclosure]:
    candidate_keys = {
        (int(hit["document_id"]), int(hit["revision_id"]), int(hit["section_index"]), str(hit["content_hash"]))
        for hit in hits
        if hit.get("audience") != "redline" and hit.get("customer_status") == "approved"
    }
    if not candidate_keys:
        return {}
    candidate_pairs = {key[:3] for key in candidate_keys}
    revision_ids = sorted({key[1] for key in candidate_keys})
    rows = db.query(KnowledgeDisclosure).filter(
        KnowledgeDisclosure.revision_id.in_(revision_ids),
    ).all()
    pair_counts = Counter(
        (int(row.document_id), int(row.revision_id), int(row.section_index))
        for row in rows
        if (int(row.document_id), int(row.revision_id), int(row.section_index)) in candidate_pairs
    )
    today = beijing_today()
    approved: dict[tuple[int, int, int, str], KnowledgeDisclosure] = {}
    for row in rows:
        pair = (int(row.document_id), int(row.revision_id), int(row.section_index))
        key = (*pair, str(row.content_hash))
        if pair_counts[pair] != 1 or key not in candidate_keys:
            continue
        if row.status != "active" or row.purpose != "public_fact" or not row.is_shareable:
            continue
        if row.valid_until is not None and row.valid_until < today:
            continue
        approved[key] = row
    return approved


def _card_payloads(db, hits: list[dict], approved: dict[tuple[int, int, int, str], KnowledgeDisclosure]) -> list[dict]:
    selected: list[tuple[dict, KnowledgeDisclosure]] = []
    seen: set[tuple[int, int, int]] = set()
    for hit in hits:
        if hit.get("audience") == "redline" or hit.get("customer_status") != "approved":
            continue
        key = (int(hit["document_id"]), int(hit["revision_id"]), int(hit["section_index"]), str(hit["content_hash"]))
        disclosure = approved.get(key)
        pair = key[:3]
        if disclosure is None or pair in seen:
            continue
        seen.add(pair)
        selected.append((hit, disclosure))
        if len(selected) >= MAX_CARDS:
            break
    if not selected:
        return []

    revision_ids = sorted({hit["revision_id"] for hit, _ in selected})
    section_rows = db.query(KnowledgeSection).filter(
        KnowledgeSection.revision_id.in_(revision_ids),
        KnowledgeSection.chunk_no == 0,
    ).all()
    sections_by_key = {
        (int(row.document_id), int(row.revision_id), int(row.section_index)): row
        for row in section_rows
    }
    meta_rows = db.query(KnowledgeSectionMeta).filter(
        KnowledgeSectionMeta.revision_id.in_(revision_ids),
    ).all()
    meta_by_key = {
        (int(row.revision_id), int(row.section_index)): row
        for row in meta_rows
    }

    cards: list[dict] = []
    for hit, disclosure in selected:
        section_key = (int(hit["document_id"]), int(hit["revision_id"]), int(hit["section_index"]))
        section = sections_by_key.get(section_key)
        if section is None or str(section.content_hash) != str(disclosure.content_hash):
            continue
        text = (section.body_text or "").strip()
        if not text:
            continue
        meta = meta_by_key.get((int(hit["revision_id"]), int(hit["section_index"])))
        en_text = None
        if (
            meta is not None
            and str(meta.content_hash) == str(disclosure.content_hash)
            and bool(meta.is_en_verified)
            and (meta.en_text or "").strip()
        ):
            en_text = meta.en_text.strip()
        document_id, revision_id, section_index = section_key
        cards.append({
            "title": (section.title or hit.get("section_title") or hit.get("title") or "").strip(),
            "text": text,
            "applicability": disclosure.applicability or "",
            **({"en_text": en_text} if en_text else {}),
            "evidence_ref": f"knowledge:{document_id}:{revision_id}:{section_index}",
            "content_hash": disclosure.content_hash,
        })
    return cards


def _redline_payloads(hits: list[dict]) -> list[dict]:
    redlines: list[dict] = []
    seen: set[tuple[int, int, int]] = set()
    for hit in hits:
        if hit.get("audience") != "redline":
            continue
        key = (int(hit["document_id"]), int(hit["revision_id"]), int(hit["section_index"]))
        text = str(hit.get("section_text") or "").strip()
        if key in seen or not text:
            continue
        seen.add(key)
        document_id, revision_id, section_index = key
        redlines.append({
            "title": (hit.get("section_title") or hit.get("title") or "红线提醒").strip(),
            "text": text,
            "evidence_ref": f"knowledge:{document_id}:{revision_id}:{section_index}",
            "content_hash": hit["content_hash"],
        })
        if len(redlines) >= MAX_REDLINES:
            break
    return redlines


def _audit_search(db, actor: dict, query: str) -> None:
    db.add(KnowledgeAuditLog(
        # Search can span libraries; zero is the explicit no-single-library sentinel.
        library_id=0,
        actor_user_id=int(actor["sub"]),
        action="whatsapp_knowledge_search",
        object_type="search",
        detail={
            "query_length": len(query),
            "query_hash": hashlib.sha256(query.encode("utf-8")).hexdigest(),
        },
    ))


def search_cards(db, identity, query: str) -> dict:
    require_supported_extension(identity)
    actor = _live_knowledge_actor(db, identity)
    clean_query = (query or "").strip()
    if len(clean_query) > MAX_QUERY_CHARS:
        raise _error("knowledge_query_too_long", 422)
    if not clean_query:
        _audit_search(db, actor, clean_query)
        db.commit()
        return {"cards": [], "redlines": []}

    hits = retrieval.search(
        db,
        actor,
        clean_query,
        limit=50,
        purpose="whatsapp",
        include_section_text=False,
        include_redline_section_text=True,
        include_managed=False,
    )
    if hits:
        approved = _approved_disclosures(db, hits)
        cards = _card_payloads(db, hits, approved)
        redlines = _redline_payloads(hits)
    else:
        cards, redlines = [], []
    _audit_search(db, actor, clean_query)
    db.commit()
    return {"cards": cards, "redlines": redlines}
