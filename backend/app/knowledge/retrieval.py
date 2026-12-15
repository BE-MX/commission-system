"""Unified pure-read Knowledge Hub retrieval engine (KH-2)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
import math
import re
import threading
from typing import Any
import uuid

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.time import beijing_today
from app.knowledge import access, sections
from app.knowledge.models import (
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
from app.system.models import SysDict

BM25_K1 = 1.2
BM25_B = 0.75
WEIGHT_TITLE = 3.0
WEIGHT_HEADING_PATH = 2.0
WEIGHT_ALIASES = 4.0
WEIGHT_BODY = 1.0
GLOSSARY_EXPANSION_WEIGHT = 0.6

_EN_CODE_RE = re.compile(r'#[0-9A-Za-z/"]+|(?:\d+/)?[0-9A-Za-z]+(?:/[0-9A-Za-z]+)*|\d+"')
_CN_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_CN_CODE_RE = re.compile(r"\d+号")
_EN_STOPWORDS = frozenset(
    "a an the and or of to for from in on at by with is are was were be been being "
    "do does did have has had i we you your our it its this that these those what which "
    "how any all as so can could would should".split()
)


@dataclass(frozen=True)
class IndexedSection:
    section_id: int
    library_id: int
    document_id: int
    revision_id: int
    section_index: int
    chunk_no: int
    content_hash: str
    doc_title: str
    section_title: str
    heading_path: tuple[str, ...]
    body_text: str
    section_text: str
    snippet: str
    tf_title: dict[str, int]
    tf_heading: dict[str, int]
    tf_aliases: dict[str, int]
    tf_body: dict[str, int]
    weighted_dl: float
    all_tokens: frozenset[str]


@dataclass(frozen=True)
class IndexSnapshot:
    engine_uid: str
    generation: int
    stopwords: frozenset[str]
    glossary: dict[str, tuple[str, ...]]
    docs_by_section_id: dict[int, IndexedSection]
    chunked_sections: frozenset[tuple[int, int]]
    df: dict[str, int]
    doc_count: int
    avgdl: float


_CACHE_LOCK = threading.Lock()
_SNAPSHOT_CACHE: dict[tuple[str, int], IndexSnapshot] = {}
_BUILD_LOCKS: dict[tuple[str, int], threading.Lock] = {}
_SNAPSHOT_BUILD_COUNTS: dict[str, int] = {}


def _engine_uid(db: Session) -> str:
    bind = db.get_bind()
    if bind is not None and hasattr(bind, "info"):
        uid = bind.info.get("_kn_retrieval_uid")
        if uid is None:
            uid = uuid.uuid4().hex
            bind.info["_kn_retrieval_uid"] = uid
        return str(uid)
    return str(id(bind))


def snapshot_build_count(db: Session) -> int:
    uid = _engine_uid(db)
    with _CACHE_LOCK:
        return _SNAPSHOT_BUILD_COUNTS.get(uid, 0)


def reset_snapshot_cache(db: Session | None = None) -> None:
    with _CACHE_LOCK:
        if db is None:
            _SNAPSHOT_CACHE.clear()
            _BUILD_LOCKS.clear()
            _SNAPSHOT_BUILD_COUNTS.clear()
            return
        uid = _engine_uid(db)
        for k in [key for key in _SNAPSHOT_CACHE if key[0] == uid]:
            _SNAPSHOT_CACHE.pop(k, None)
            _BUILD_LOCKS.pop(k, None)
        _SNAPSHOT_BUILD_COUNTS.pop(uid, None)


def tokenize_text(
    text: str,
    stopwords: frozenset[str] = frozenset(),
    *,
    strip_en_stopwords: bool = True,
) -> list[str]:
    """Extract whole ASCII/code tokens, N号 color codes, and filtered Chinese bigrams."""
    if not text:
        return []
    lowered = text.casefold()
    tokens: list[str] = []
    for tok in _EN_CODE_RE.findall(lowered):
        has_special = tok.startswith("#") or tok.endswith('"') or "/" in tok or any(ch.isdigit() for ch in tok)
        if not has_special:
            if len(tok) < 2:
                continue
            if strip_en_stopwords and tok in _EN_STOPWORDS:
                continue
        tokens.append(tok)
    for num_tok in _CN_CODE_RE.findall(lowered):
        tokens.append(num_tok)
    for run in _CN_RUN_RE.findall(lowered):
        if len(run) == 1:
            continue
        for idx in range(len(run) - 1):
            bg = run[idx : idx + 2]
            if bg not in stopwords:
                tokens.append(bg)
    return tokens


def load_stopwords(db: Session) -> frozenset[str]:
    rows = (
        db.query(SysDict.label)
        .filter(SysDict.type == "knowledge_stopword", SysDict.is_active.is_(True))
        .all()
    )
    items: set[str] = set()
    for (label,) in rows:
        clean = (label or "").strip().casefold()
        if clean:
            items.add(clean)
    return frozenset(items)


def load_glossary(db: Session, stopwords: frozenset[str]) -> dict[str, tuple[str, ...]]:
    rows = (
        db.query(SysDict.code, SysDict.label)
        .filter(SysDict.type.like("whatsapp_glossary_%"), SysDict.is_active.is_(True))
        .all()
    )
    mapping: dict[str, set[str]] = {}
    for code, label in rows:
        raw_label = (label or "").strip()
        if not raw_label:
            continue
        if "=" in raw_label:
            parts = [part.strip() for part in re.split(r"[=|｜/,，;；]+", raw_label) if part.strip()]
        else:
            parts = [part.strip() for part in re.split(r"[=|｜/,，;；]+", raw_label) if part.strip()]
            clean_code = (code or "").strip()
            if clean_code and clean_code not in parts:
                parts.append(clean_code)
        token_groups = [set(tokenize_text(part, stopwords)) for part in parts if part]
        all_tokens: set[str] = set()
        for grp in token_groups:
            all_tokens |= grp
        if len(all_tokens) <= 1:
            continue
        for grp in token_groups:
            # Map both individual tokens and joined CJK/ASCII phrase keys
            for tok in grp:
                mapping.setdefault(tok, set()).update(all_tokens - {tok})
            if len(grp) > 1:
                sorted_key = "\x00".join(sorted(grp))
                mapping.setdefault(sorted_key, set()).update(all_tokens)
    return {key: tuple(sorted(vals)) for key, vals in mapping.items()}


def _expand_query_terms(
    base_tokens: list[str],
    glossary: dict[str, tuple[str, ...]],
) -> dict[str, float]:
    weights: dict[str, float] = {}
    for tok in base_tokens:
        weights[tok] = 1.0
    if not glossary or not base_tokens:
        return weights
    for idx, tok in enumerate(base_tokens):
        for exp in glossary.get(tok, ()):
            weights.setdefault(exp, GLOSSARY_EXPANSION_WEIGHT)
        if idx + 1 < len(base_tokens):
            pair_key = "\x00".join(sorted((tok, base_tokens[idx + 1])))
            for exp in glossary.get(pair_key, ()):
                weights.setdefault(exp, GLOSSARY_EXPANSION_WEIGHT)
    return weights


def _index_one_section(
    *,
    section_id: int,
    library_id: int,
    document_id: int,
    revision_id: int,
    section_index: int,
    chunk_no: int,
    content_hash: str,
    doc_title: str,
    section_title: str,
    heading_path: list[str],
    aliases: list[str],
    body_text: str,
    section_text: str,
    stopwords: frozenset[str],
) -> IndexedSection:
    title_str = f"{doc_title} {section_title}".strip()
    heading_str = " ".join(heading_path or [])
    alias_str = " ".join(str(a) for a in (aliases or []))

    title_toks = tokenize_text(title_str, stopwords)
    heading_toks = tokenize_text(heading_str, stopwords)
    alias_toks = tokenize_text(alias_str, stopwords)
    body_toks = tokenize_text(body_text or section_text, stopwords)

    tf_title = dict(Counter(title_toks))
    tf_heading = dict(Counter(heading_toks))
    tf_aliases = dict(Counter(alias_toks))
    tf_body = dict(Counter(body_toks))

    weighted_dl = (
        WEIGHT_TITLE * len(title_toks)
        + WEIGHT_HEADING_PATH * len(heading_toks)
        + WEIGHT_ALIASES * len(alias_toks)
        + WEIGHT_BODY * len(body_toks)
    )
    all_tokens = frozenset(tf_title) | frozenset(tf_heading) | frozenset(tf_aliases) | frozenset(tf_body)
    snippet_src = (body_text or section_text or "").strip()
    if len(snippet_src) > 240:
        snippet_src = snippet_src[:240]
    if not snippet_src and section_title:
        snippet_src = section_title[:240]

    return IndexedSection(
        section_id=section_id,
        library_id=library_id,
        document_id=document_id,
        revision_id=revision_id,
        section_index=section_index,
        chunk_no=chunk_no,
        content_hash=content_hash,
        doc_title=doc_title,
        section_title=section_title,
        heading_path=tuple(heading_path or ()),
        body_text=body_text,
        section_text=section_text,
        snippet=snippet_src,
        tf_title=tf_title,
        tf_heading=tf_heading,
        tf_aliases=tf_aliases,
        tf_body=tf_body,
        weighted_dl=float(max(1.0, weighted_dl)),
        all_tokens=all_tokens,
    )


def _build_snapshot(db: Session, engine_uid: str, generation: int) -> IndexSnapshot:
    stopwords = load_stopwords(db)
    glossary = load_glossary(db, stopwords)

    rows = (
        db.query(
            KnowledgeSection,
            KnowledgeRevision.title,
            KnowledgeSectionMeta.aliases,
        )
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeSection.document_id)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeSection.revision_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeSection.library_id)
        .outerjoin(
            KnowledgeSectionMeta,
            and_(
                KnowledgeSectionMeta.revision_id == KnowledgeSection.revision_id,
                KnowledgeSectionMeta.section_index == KnowledgeSection.section_index,
            ),
        )
        .filter(
            KnowledgeSection.revision_id == KnowledgeDocument.published_revision_id,
            KnowledgeSection.is_heading_only.is_(False),
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.node_type == "document",
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.status == "active",
            KnowledgeLibrary.managed_by.is_(None),
        )
        .all()
    )

    chunked_sections: set[tuple[int, int]] = set()
    for sec, _, _ in rows:
        if sec.chunk_no >= 1:
            chunked_sections.add((sec.revision_id, sec.section_index))

    docs_by_section_id: dict[int, IndexedSection] = {}
    df_counter: Counter[str] = Counter()
    total_dl = 0.0

    for sec, rev_title, aliases in rows:
        if sec.chunk_no == 0 and (sec.revision_id, sec.section_index) in chunked_sections:
            continue
        indexed = _index_one_section(
            section_id=sec.id,
            library_id=sec.library_id,
            document_id=sec.document_id,
            revision_id=sec.revision_id,
            section_index=sec.section_index,
            chunk_no=sec.chunk_no,
            content_hash=sec.content_hash,
            doc_title=rev_title or "",
            section_title=sec.title or "",
            heading_path=list(sec.heading_path or []),
            aliases=list(aliases or []),
            body_text=sec.body_text or "",
            section_text=sec.section_text or "",
            stopwords=stopwords,
        )
        docs_by_section_id[sec.id] = indexed
        total_dl += indexed.weighted_dl
        for tok in indexed.all_tokens:
            df_counter[tok] += 1

    doc_count = len(docs_by_section_id)
    avgdl = (total_dl / doc_count) if doc_count > 0 else 1.0
    return IndexSnapshot(
        engine_uid=engine_uid,
        generation=generation,
        stopwords=stopwords,
        glossary=glossary,
        docs_by_section_id=docs_by_section_id,
        chunked_sections=frozenset(chunked_sections),
        df=dict(df_counter),
        doc_count=doc_count,
        avgdl=avgdl,
    )


def _get_snapshot(db: Session) -> IndexSnapshot:
    uid = _engine_uid(db)
    gen = sections.current_generation(db)
    key = (uid, gen)
    with _CACHE_LOCK:
        cached = _SNAPSHOT_CACHE.get(key)
        if cached is not None:
            return cached
        build_lock = _BUILD_LOCKS.get(key)
        if build_lock is None:
            build_lock = threading.Lock()
            _BUILD_LOCKS[key] = build_lock

    with build_lock:
        with _CACHE_LOCK:
            cached = _SNAPSHOT_CACHE.get(key)
            if cached is not None:
                return cached
        snap = _build_snapshot(db, uid, gen)
        with _CACHE_LOCK:
            for stale_key in [k for k in _SNAPSHOT_CACHE if k[0] == uid and k[1] != gen]:
                _SNAPSHOT_CACHE.pop(stale_key, None)
                _BUILD_LOCKS.pop(stale_key, None)
            _SNAPSHOT_CACHE[key] = snap
            _SNAPSHOT_BUILD_COUNTS[uid] = _SNAPSHOT_BUILD_COUNTS.get(uid, 0) + 1
        return snap


def _bm25_score(
    doc: IndexedSection,
    query_terms: dict[str, float],
    *,
    doc_count: int,
    avgdl: float,
    df_map: dict[str, int],
) -> float:
    score = 0.0
    n_docs = max(1, doc_count)
    norm_avgdl = max(1.0, avgdl)
    dl_ratio = doc.weighted_dl / norm_avgdl
    denom_const = BM25_K1 * (1.0 - BM25_B + BM25_B * dl_ratio)

    for tok, q_weight in query_terms.items():
        if tok not in doc.all_tokens:
            continue
        tf = (
            WEIGHT_TITLE * doc.tf_title.get(tok, 0)
            + WEIGHT_HEADING_PATH * doc.tf_heading.get(tok, 0)
            + WEIGHT_ALIASES * doc.tf_aliases.get(tok, 0)
            + WEIGHT_BODY * doc.tf_body.get(tok, 0)
        )
        if tf <= 0:
            continue
        df = df_map.get(tok, 1)
        idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
        tf_norm = (tf * (BM25_K1 + 1.0)) / (tf + denom_const)
        score += q_weight * idf * tf_norm
    return score


def score_binding_text(
    text: str,
    title: str,
    aliases: list[str],
    query_text_tokens: dict[str, float] | set[str],
    *,
    stopwords: frozenset[str] = frozenset(),
) -> float:
    """Lexical scorer restricted to already-authorized binding text/aliases (KH-2 chain 4)."""
    if isinstance(query_text_tokens, dict):
        term_weights = query_text_tokens
    else:
        term_weights = {t: 1.0 for t in query_text_tokens}
    title_toks = set(tokenize_text(title, stopwords))
    text_toks = set(tokenize_text(text, stopwords))
    alias_toks = set(tokenize_text(" ".join(aliases or []), stopwords))
    total = 0.0
    for term, weight in term_weights.items():
        hit = (
            (3.0 if term in title_toks else 0.0)
            + (1.0 if term in text_toks else 0.0)
            + (5.0 if term in alias_toks else 0.0)
        )
        total += hit * weight
    return total


def _date_in_range(valid_from: date | None, valid_until: date | None, today: date) -> bool:
    if valid_from is not None and valid_from > today:
        return False
    if valid_until is not None and valid_until < today:
        return False
    return True


def search(
    db: Session,
    identity: dict,
    query: str,
    *,
    filters: dict[str, Any] | None = None,
    limit: int = 20,
    purpose: str = "workbench",
    include_section_text: bool = False,
) -> list[dict[str, Any]]:
    """Unified pure-read retrieval over immutable BM25 snapshots + live SQL liveness/ACL/date."""
    if not access.has_platform(identity, "knowledge:read"):
        return []
    clean_query = (query or "").strip()
    if not clean_query:
        return []

    filters = filters or {}
    limit = max(1, min(int(limit), 50))
    today = beijing_today()
    snapshot = _get_snapshot(db)

    query_tokens = tokenize_text(clean_query, snapshot.stopwords)
    if not query_tokens:
        return []
    query_terms = _expand_query_terms(query_tokens, snapshot.glossary)
    all_query_token_set = frozenset(query_terms)

    # 1. Live SQL for eligible published documents & revision-level guards
    flagged_subq = (
        db.query(KnowledgeRevisionFlag.revision_id)
        .filter(KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")))
    )
    doc_query = (
        db.query(KnowledgeDocument, KnowledgeRevision, KnowledgeRevisionMeta)
        .join(
            KnowledgeRevision,
            KnowledgeRevision.id == KnowledgeDocument.published_revision_id,
        )
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .outerjoin(
            KnowledgeRevisionMeta,
            KnowledgeRevisionMeta.revision_id == KnowledgeRevision.id,
        )
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.node_type == "document",
            KnowledgeDocument.published_revision_id.isnot(None),
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.status == "active",
            KnowledgeLibrary.managed_by.is_(None),
            ~KnowledgeRevision.id.in_(flagged_subq),
            or_(
                KnowledgeRevisionMeta.id.is_(None),
                and_(
                    or_(KnowledgeRevisionMeta.valid_from.is_(None), KnowledgeRevisionMeta.valid_from <= today),
                    or_(KnowledgeRevisionMeta.valid_until.is_(None), KnowledgeRevisionMeta.valid_until >= today),
                ),
            ),
        )
    )

    if filters.get("library_id") is not None:
        doc_query = doc_query.filter(KnowledgeDocument.library_id == int(filters["library_id"]))
    if filters.get("library_ids") is not None:
        lib_ids = [int(x) for x in filters["library_ids"]]
        if not lib_ids:
            return []
        doc_query = doc_query.filter(KnowledgeDocument.library_id.in_(lib_ids))

    if not access.is_super_admin(identity):
        uid = access.user_id(identity)
        member_libs = db.query(KnowledgeLibraryMember.library_id).filter(
            KnowledgeLibraryMember.user_id == uid
        )
        doc_query = doc_query.filter(
            or_(
                KnowledgeLibrary.id.in_(member_libs),
                KnowledgeLibrary.visibility == "all_readers",
            )
        )

    doc_rows = doc_query.all()
    if not doc_rows:
        return []

    rev_meta_by_rev_id: dict[int, dict[str, Any]] = {}
    rev_by_rev_id: dict[int, KnowledgeRevision] = {}
    doc_by_rev_id: dict[int, KnowledgeDocument] = {}
    eligible_rev_ids: list[int] = []

    req_ktype = filters.get("knowledge_type")
    req_ukind = filters.get("unit_kind")

    for document, revision, rev_meta in doc_rows:
        ktype = rev_meta.knowledge_type if rev_meta else "general"
        ukind = rev_meta.unit_kind if rev_meta else "rule"
        if req_ktype and ktype != req_ktype:
            continue
        if req_ukind and ukind != req_ukind:
            continue
        eligible_rev_ids.append(revision.id)
        doc_by_rev_id[revision.id] = document
        rev_by_rev_id[revision.id] = revision
        rev_meta_by_rev_id[revision.id] = {
            "knowledge_type": ktype,
            "unit_kind": ukind,
            "authority_level": rev_meta.authority_level if rev_meta else "standard",
            "review_due": rev_meta.review_due_at if rev_meta else None,
        }

    if not eligible_rev_ids:
        return []

    # 2. Fetch live KnowledgeSection + KnowledgeSectionMeta
    sec_rows = (
        db.query(KnowledgeSection, KnowledgeSectionMeta)
        .outerjoin(
            KnowledgeSectionMeta,
            and_(
                KnowledgeSectionMeta.revision_id == KnowledgeSection.revision_id,
                KnowledgeSectionMeta.section_index == KnowledgeSection.section_index,
            ),
        )
        .filter(KnowledgeSection.revision_id.in_(eligible_rev_ids))
        .all()
    )

    sec_meta_by_rev_sec: dict[tuple[int, int], KnowledgeSectionMeta] = {}
    revs_with_sections: set[int] = set()
    live_chunked_pairs: set[tuple[int, int]] = set()
    full_text_by_rev_sec: dict[tuple[int, int], str] = {}

    for sec, sec_meta in sec_rows:
        revs_with_sections.add(sec.revision_id)
        if sec_meta is not None:
            sec_meta_by_rev_sec[(sec.revision_id, sec.section_index)] = sec_meta
        if sec.chunk_no == 0:
            full_text_by_rev_sec[(sec.revision_id, sec.section_index)] = sec.section_text
        if sec.chunk_no >= 1:
            live_chunked_pairs.add((sec.revision_id, sec.section_index))

    # Load SectionMeta separately for revisions that lack KnowledgeSection rows (fallback path)
    missing_sec_revs = [rid for rid in eligible_rev_ids if rid not in revs_with_sections]
    if missing_sec_revs:
        extra_metas = (
            db.query(KnowledgeSectionMeta)
            .filter(KnowledgeSectionMeta.revision_id.in_(missing_sec_revs))
            .all()
        )
        for sec_meta in extra_metas:
            sec_meta_by_rev_sec[(sec_meta.revision_id, sec_meta.section_index)] = sec_meta

    candidates: list[tuple[IndexedSection, KnowledgeSectionMeta | None]] = []

    for sec, sec_meta in sec_rows:
        if sec.is_heading_only:
            continue
        if sec.chunk_no == 0 and (sec.revision_id, sec.section_index) in live_chunked_pairs:
            continue
        if sec_meta is not None and not _date_in_range(sec_meta.valid_from, sec_meta.valid_until, today):
            continue
        indexed = snapshot.docs_by_section_id.get(sec.id)
        if indexed is None:
            # Snapshot-miss fallback: hydrate directly from DB row (pure read)
            revision = rev_by_rev_id[sec.revision_id]
            aliases = list(sec_meta.aliases or []) if sec_meta else []
            indexed = _index_one_section(
                section_id=sec.id,
                library_id=sec.library_id,
                document_id=sec.document_id,
                revision_id=sec.revision_id,
                section_index=sec.section_index,
                chunk_no=sec.chunk_no,
                content_hash=sec.content_hash,
                doc_title=revision.title or "",
                section_title=sec.title or "",
                heading_path=list(sec.heading_path or []),
                aliases=aliases,
                body_text=sec.body_text or "",
                section_text=sec.section_text or "",
                stopwords=snapshot.stopwords,
            )
        candidates.append((indexed, sec_meta))

    # Fallback in-memory slicing for published revisions lacking KnowledgeSection rows
    synthetic_id = -1
    for rid in missing_sec_revs:
        document = doc_by_rev_id[rid]
        revision = rev_by_rev_id[rid]
        sliced = sections.slice_document_sections(revision.content_json or {})
        fallback_chunked = {(s.section_index) for s in sliced if s.chunk_no >= 1}
        for s in sliced:
            if s.chunk_no == 0:
                full_text_by_rev_sec[(rid, s.section_index)] = s.section_text
            if s.is_heading_only:
                continue
            if s.chunk_no == 0 and s.section_index in fallback_chunked:
                continue
            sec_meta = sec_meta_by_rev_sec.get((rid, s.section_index))
            if sec_meta is not None and not _date_in_range(sec_meta.valid_from, sec_meta.valid_until, today):
                continue
            aliases = list(sec_meta.aliases or []) if sec_meta else []
            indexed = _index_one_section(
                section_id=synthetic_id,
                library_id=document.library_id,
                document_id=document.id,
                revision_id=rid,
                section_index=s.section_index,
                chunk_no=s.chunk_no,
                content_hash=s.content_hash,
                doc_title=revision.title or "",
                section_title=s.title or "",
                heading_path=s.heading_path,
                aliases=aliases,
                body_text=s.body_text,
                section_text=s.section_text,
                stopwords=snapshot.stopwords,
            )
            synthetic_id -= 1
            candidates.append((indexed, sec_meta))

    if not candidates:
        return []

    # Use live corpus stats when snapshot was empty/unbuilt (e.g. legacy fixture tests without sections rows)
    doc_count = snapshot.doc_count if snapshot.doc_count > 0 else len(candidates)
    avgdl = snapshot.avgdl if snapshot.doc_count > 0 else (sum(c.weighted_dl for c, _ in candidates) / max(1, len(candidates)))
    df_map = snapshot.df
    if not df_map:
        live_df: Counter[str] = Counter()
        for c, _ in candidates:
            for t in c.all_tokens:
                live_df[t] += 1
        df_map = dict(live_df)

    req_audience = filters.get("audience")
    scored_by_pair: dict[tuple[int, int], tuple[float, IndexedSection, KnowledgeSectionMeta | None]] = {}
    eligible_redlines: dict[tuple[int, int], tuple[float, IndexedSection, KnowledgeSectionMeta | None]] = {}

    for indexed, sec_meta in candidates:
        audience = sec_meta.audience if sec_meta else "internal"
        pair = (indexed.document_id, indexed.section_index)
        score = _bm25_score(indexed, query_terms, doc_count=doc_count, avgdl=avgdl, df_map=df_map)

        if audience == "redline" and (req_audience is None or req_audience == "redline"):
            prev_rl = eligible_redlines.get(pair)
            if prev_rl is None or score > prev_rl[0]:
                eligible_redlines[pair] = (score, indexed, sec_meta)

        if req_audience and audience != req_audience:
            continue
        if score <= 0.0:
            continue
        prev = scored_by_pair.get(pair)
        if prev is None or score > prev[0]:
            scored_by_pair[pair] = (score, indexed, sec_meta)

    if not scored_by_pair:
        return []

    ranked = sorted(
        scored_by_pair.values(),
        key=lambda item: (-item[0], item[1].document_id, item[1].section_index, item[1].chunk_no),
    )[:limit]

    # 3. Redline companion recall (top-K document_id OR same knowledge_type with query overlap)
    hit_doc_ids = {item[1].document_id for item in ranked}
    hit_ktypes = {
        rev_meta_by_rev_id[item[1].revision_id]["knowledge_type"]
        for item in ranked
        if rev_meta_by_rev_id[item[1].revision_id]["knowledge_type"] != "general"
    }

    companions: list[tuple[float, IndexedSection, KnowledgeSectionMeta | None]] = []
    companion_pairs: set[tuple[int, int]] = set()
    for pair, (rl_score, rl_idx, rl_meta) in eligible_redlines.items():
        same_doc = rl_idx.document_id in hit_doc_ids
        rl_ktype = rev_meta_by_rev_id[rl_idx.revision_id]["knowledge_type"]
        same_ktype_overlap = rl_ktype in hit_ktypes and bool(rl_idx.all_tokens & all_query_token_set)
        if same_doc or same_ktype_overlap:
            companions.append((rl_score, rl_idx, rl_meta))
            companion_pairs.add(pair)

    companions.sort(key=lambda item: (-item[0], item[1].document_id, item[1].section_index))
    ordered_entries: list[tuple[bool, float, IndexedSection, KnowledgeSectionMeta | None]] = []
    for rl_score, rl_idx, rl_meta in companions:
        ordered_entries.append((True, rl_score, rl_idx, rl_meta))
    for sc, idx, meta_obj in ranked:
        if (idx.document_id, idx.section_index) not in companion_pairs:
            ordered_entries.append((False, sc, idx, meta_obj))

    # 4. Hydrate disclosure customer_status (single customer-facing truth)
    res_rev_ids = sorted({entry[2].revision_id for entry in ordered_entries})
    disc_rows = (
        db.query(KnowledgeDisclosure)
        .filter(
            KnowledgeDisclosure.revision_id.in_(res_rev_ids),
            KnowledgeDisclosure.status.in_(("active", "needs_review")),
        )
        .all()
    )
    active_disc_hashes: set[tuple[int, int, str]] = set()
    pending_disc_secs: set[tuple[int, int]] = set()
    for drow in disc_rows:
        if drow.status == "active":
            active_disc_hashes.add((drow.revision_id, drow.section_index, drow.content_hash))
        elif drow.status == "needs_review":
            pending_disc_secs.add((drow.revision_id, drow.section_index))

    req_cust_status = filters.get("customer_status")
    results: list[dict[str, Any]] = []
    for is_companion, sc, indexed, sec_meta in ordered_entries:
        audience = sec_meta.audience if sec_meta else "internal"
        if (indexed.revision_id, indexed.section_index, indexed.content_hash) in active_disc_hashes:
            cust_status = "approved"
        elif (indexed.revision_id, indexed.section_index) in pending_disc_secs or audience == "customer_request":
            cust_status = "pending"
        else:
            cust_status = "none"

        if req_cust_status and cust_status != req_cust_status:
            continue

        revision = rev_by_rev_id[indexed.revision_id]
        rev_meta = rev_meta_by_rev_id[indexed.revision_id]
        payload: dict[str, Any] = {
            "library_id": indexed.library_id,
            "document_id": indexed.document_id,
            "revision_id": indexed.revision_id,
            "version_no": revision.version_no,
            "section_index": indexed.section_index,
            "chunk_no": indexed.chunk_no,
            "content_hash": indexed.content_hash,
            "heading_path": list(indexed.heading_path),
            "title": indexed.doc_title,
            "section_title": indexed.section_title,
            "snippet": indexed.snippet,
            "score": round(float(sc), 6),
            "knowledge_type": rev_meta["knowledge_type"],
            "unit_kind": rev_meta["unit_kind"],
            "audience": audience,
            "customer_status": cust_status,
            "authority_level": rev_meta["authority_level"],
            "review_due": rev_meta["review_due"].isoformat() if rev_meta["review_due"] else None,
            "disputed": False,
            "is_redline_companion": is_companion,
        }
        if include_section_text:
            payload["section_text"] = full_text_by_rev_sec.get(
                (indexed.revision_id, indexed.section_index),
                indexed.section_text,
            )
        results.append(payload)

    return results
