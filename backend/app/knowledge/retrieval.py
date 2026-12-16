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

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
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
MAX_REDLINE_COMPANIONS = 3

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
    sections_by_revision_id: dict[int, tuple[IndexedSection, ...]]
    full_text_by_rev_sec: dict[tuple[int, int], str]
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


def published_document_liveness_clauses(
    today: date | None = None,
    *,
    include_managed: bool = False,
) -> list:
    """Reusable SQL predicates enforcing published doc, active lib, non-flagged rev & validity window."""
    ref_day = today or beijing_today()
    flagged_subq = select(KnowledgeRevisionFlag.revision_id).where(
        KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted"))
    )
    clauses = [
        KnowledgeDocument.deleted_at.is_(None),
        KnowledgeDocument.node_type == "document",
        KnowledgeDocument.published_revision_id.isnot(None),
        KnowledgeLibrary.deleted_at.is_(None),
        KnowledgeLibrary.status == "active",
        ~KnowledgeRevision.id.in_(flagged_subq),
        or_(
            KnowledgeRevisionMeta.id.is_(None),
            and_(
                or_(KnowledgeRevisionMeta.valid_from.is_(None), KnowledgeRevisionMeta.valid_from <= ref_day),
                or_(KnowledgeRevisionMeta.valid_until.is_(None), KnowledgeRevisionMeta.valid_until >= ref_day),
            ),
        ),
    ]
    if not include_managed:
        clauses.append(KnowledgeLibrary.managed_by.is_(None))
    return clauses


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
            KnowledgeLibrary.managed_by,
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
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.node_type == "document",
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.status == "active",
        )
        .all()
    )

    chunked_sections: set[tuple[int, int]] = set()
    full_text_by_rev_sec: dict[tuple[int, int], str] = {}
    revs_indexed_from_table: set[int] = set()
    docs_by_section_id: dict[int, IndexedSection] = {}
    secs_by_rev_mut: dict[int, list[IndexedSection]] = {}
    for sec, _, _, _ in rows:
        revs_indexed_from_table.add(sec.revision_id)
        secs_by_rev_mut.setdefault(sec.revision_id, [])
        if sec.chunk_no == 0:
            full_text_by_rev_sec[(sec.revision_id, sec.section_index)] = sec.section_text or ""
        if sec.chunk_no >= 1:
            chunked_sections.add((sec.revision_id, sec.section_index))

    empty_marked_revs = (
        db.query(KnowledgeRevisionMeta.revision_id)
        .join(KnowledgeDocument, KnowledgeDocument.published_revision_id == KnowledgeRevisionMeta.revision_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .filter(
            KnowledgeRevisionMeta.has_empty_sections.is_(True),
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.node_type == "document",
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.status == "active",
        )
        .all()
    )
    for (empty_rev_id,) in empty_marked_revs:
        revs_indexed_from_table.add(empty_rev_id)
        secs_by_rev_mut.setdefault(empty_rev_id, [])

    df_counter: Counter[str] = Counter()
    total_dl = 0.0
    corpus_doc_count = 0

    for sec, rev_title, aliases, managed_by in rows:
        if sec.is_heading_only:
            continue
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
        secs_by_rev_mut.setdefault(sec.revision_id, []).append(indexed)
        if managed_by is None:
            corpus_doc_count += 1
            total_dl += indexed.weighted_dl
            for tok in indexed.all_tokens:
                df_counter[tok] += 1

    # Published revisions that still lack KnowledgeSection rows (e.g. before background backfill
    # finishes or uncommitted fixture state) are sliced once here and cached in snapshot memory.
    missing_query = (
        db.query(KnowledgeDocument, KnowledgeRevision, KnowledgeLibrary.managed_by)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeDocument.published_revision_id)
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.node_type == "document",
            KnowledgeDocument.published_revision_id.isnot(None),
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.status == "active",
        )
    )
    if revs_indexed_from_table:
        missing_query = missing_query.filter(~KnowledgeRevision.id.in_(revs_indexed_from_table))
    still_missing = missing_query.order_by(KnowledgeDocument.id.asc()).limit(200).all()
    if still_missing:
        missing_rev_ids = [rev.id for _, rev, _ in still_missing]
        meta_aliases_map: dict[tuple[int, int], list[str]] = {}
        for rev_id, sec_idx, aliases in db.query(
            KnowledgeSectionMeta.revision_id,
            KnowledgeSectionMeta.section_index,
            KnowledgeSectionMeta.aliases,
        ).filter(KnowledgeSectionMeta.revision_id.in_(missing_rev_ids)).all():
            meta_aliases_map[(rev_id, sec_idx)] = list(aliases or [])

        synthetic_id = -1
        for document, revision, managed_by in still_missing:
            secs_by_rev_mut.setdefault(revision.id, [])
            sliced = sections.slice_document_sections(revision.content_json or {})
            fb_chunked = {s.section_index for s in sliced if s.chunk_no >= 1}
            for s in sliced:
                if s.chunk_no == 0:
                    full_text_by_rev_sec[(revision.id, s.section_index)] = s.section_text
                if s.is_heading_only:
                    continue
                if s.chunk_no == 0 and s.section_index in fb_chunked:
                    continue
                indexed = _index_one_section(
                    section_id=synthetic_id,
                    library_id=document.library_id,
                    document_id=document.id,
                    revision_id=revision.id,
                    section_index=s.section_index,
                    chunk_no=s.chunk_no,
                    content_hash=s.content_hash,
                    doc_title=revision.title or "",
                    section_title=s.title or "",
                    heading_path=s.heading_path,
                    aliases=meta_aliases_map.get((revision.id, s.section_index), []),
                    body_text=s.body_text,
                    section_text=s.section_text,
                    stopwords=stopwords,
                )
                synthetic_id -= 1
                secs_by_rev_mut.setdefault(revision.id, []).append(indexed)
                if managed_by is None:
                    corpus_doc_count += 1
                    total_dl += indexed.weighted_dl
                    for tok in indexed.all_tokens:
                        df_counter[tok] += 1

    avgdl = (total_dl / corpus_doc_count) if corpus_doc_count > 0 else 1.0
    return IndexSnapshot(
        engine_uid=engine_uid,
        generation=generation,
        stopwords=stopwords,
        glossary=glossary,
        docs_by_section_id=docs_by_section_id,
        sections_by_revision_id={rid: tuple(items) for rid, items in secs_by_rev_mut.items()},
        full_text_by_rev_sec=full_text_by_rev_sec,
        chunked_sections=frozenset(chunked_sections),
        df=dict(df_counter),
        doc_count=corpus_doc_count,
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

    try:
        with build_lock:
            with _CACHE_LOCK:
                cached = _SNAPSHOT_CACHE.get(key)
                if cached is not None:
                    return cached
            snap = _build_snapshot(db, uid, gen)
            with _CACHE_LOCK:
                max_cached_gen = max((k[1] for k in _SNAPSHOT_CACHE if k[0] == uid), default=-1)
                _SNAPSHOT_BUILD_COUNTS[uid] = _SNAPSHOT_BUILD_COUNTS.get(uid, 0) + 1
                if gen >= max_cached_gen:
                    for stale_key in [k for k in _SNAPSHOT_CACHE if k[0] == uid and k[1] < gen]:
                        _SNAPSHOT_CACHE.pop(stale_key, None)
                        _BUILD_LOCKS.pop(stale_key, None)
                    _SNAPSHOT_CACHE[key] = snap
                return snap
    finally:
        with _CACHE_LOCK:
            if key not in _SNAPSHOT_CACHE and _BUILD_LOCKS.get(key) is build_lock:
                _BUILD_LOCKS.pop(key, None)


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


@dataclass(frozen=True)
class _SecMetaView:
    audience: str
    valid_from: date | None
    valid_until: date | None


def _redline_priority_key(
    indexed: IndexedSection,
    score: float,
    same_doc: bool,
    all_query_token_set: frozenset[str],
) -> tuple[bool, int, bool, float, int, int]:
    overlap_count = len(indexed.all_tokens & all_query_token_set)
    return (
        not (overlap_count > 0),
        -overlap_count,
        not same_doc,
        -score,
        indexed.document_id,
        indexed.section_index,
    )


def _collect_companions(
    eligible_redlines: dict[tuple[int, int], tuple[float, IndexedSection, _SecMetaView]],
    hit_doc_ids: set[int],
    hit_ktypes: set[str],
    all_query_token_set: frozenset[str],
    rev_meta_by_rev_id: dict[int, dict[str, Any]],
    exclude_pairs: set[tuple[int, int]] | frozenset[tuple[int, int]] = frozenset(),
    *,
    max_companions: int = MAX_REDLINE_COMPANIONS,
) -> list[tuple[bool, float, IndexedSection, _SecMetaView]]:
    ranked: list[tuple[bool, float, IndexedSection, _SecMetaView]] = []
    for pair, (rl_score, rl_idx, rl_meta) in eligible_redlines.items():
        if pair in exclude_pairs:
            continue
        same_doc = rl_idx.document_id in hit_doc_ids
        rl_ktype = rev_meta_by_rev_id[rl_idx.revision_id]["knowledge_type"]
        overlap_count = len(rl_idx.all_tokens & all_query_token_set)
        same_ktype_overlap = rl_ktype in hit_ktypes and overlap_count > 0
        if same_doc or same_ktype_overlap:
            ranked.append((same_doc, rl_score, rl_idx, rl_meta))
    ranked.sort(
        key=lambda item: _redline_priority_key(item[2], item[1], item[0], all_query_token_set)
    )
    cap = max(0, int(max_companions))
    return ranked[:cap]


def _applicability_matches_markets(raw_app: Any, req_markets: set[str]) -> bool:
    if not req_markets:
        return True
    if not isinstance(raw_app, dict):
        return True
    doc_markets = [str(x).strip() for x in (raw_app.get("markets") or []) if str(x).strip()]
    if not doc_markets or "all" in doc_markets:
        return True
    return bool(set(doc_markets) & req_markets)


def search(
    db: Session,
    identity: dict,
    query: str,
    *,
    filters: dict[str, Any] | None = None,
    limit: int = 20,
    purpose: str = "workbench",
    include_section_text: bool = False,
    include_redline_section_text: bool = False,
    include_managed: bool = False,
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

    # 1. Live SQL for eligible published documents & revision-level guards (scalar columns only; zero text scan)
    doc_query = (
        db.query(
            KnowledgeDocument.id,
            KnowledgeDocument.library_id,
            KnowledgeLibrary.name,
            KnowledgeLibrary.category,
            KnowledgeRevision.id,
            KnowledgeRevision.version_no,
            KnowledgeRevisionMeta.knowledge_type,
            KnowledgeRevisionMeta.unit_kind,
            KnowledgeRevisionMeta.authority_level,
            KnowledgeRevisionMeta.review_due_at,
            KnowledgeRevisionMeta.valid_until,
            KnowledgeRevisionMeta.applicability,
        )
        .join(
            KnowledgeRevision,
            KnowledgeRevision.id == KnowledgeDocument.published_revision_id,
        )
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .outerjoin(
            KnowledgeRevisionMeta,
            KnowledgeRevisionMeta.revision_id == KnowledgeRevision.id,
        )
        .filter(*published_document_liveness_clauses(today, include_managed=include_managed))
    )

    if filters.get("library_id") is not None:
        doc_query = doc_query.filter(KnowledgeDocument.library_id == int(filters["library_id"]))
    if filters.get("library_ids") is not None:
        lib_ids = [int(x) for x in filters["library_ids"]]
        if not lib_ids:
            return []
        doc_query = doc_query.filter(KnowledgeDocument.library_id.in_(lib_ids))
    if filters.get("library_category"):
        doc_query = doc_query.filter(KnowledgeLibrary.category == str(filters["library_category"]))

    if not access.is_super_admin(identity):
        uid = access.user_id(identity)
        member_libs = db.query(KnowledgeLibraryMember.library_id).filter(
            KnowledgeLibraryMember.user_id == uid
        )
        doc_query = doc_query.filter(
            or_(
                KnowledgeLibrary.id.in_(member_libs),
                and_(
                    KnowledgeLibrary.category == "company",
                    KnowledgeLibrary.visibility == "all_readers",
                    KnowledgeLibrary.managed_by.is_(None),
                ),
            )
        )

    doc_rows = doc_query.all()
    if not doc_rows:
        return []

    rev_meta_by_rev_id: dict[int, dict[str, Any]] = {}
    rev_version_by_id: dict[int, int] = {}
    doc_lib_by_rev_id: dict[int, tuple[int, int]] = {}
    eligible_rev_ids: list[int] = []

    req_ktype = filters.get("knowledge_type")
    req_ktypes = {str(x) for x in (filters.get("knowledge_types") or []) if str(x).strip()}
    req_ukind = filters.get("unit_kind")
    req_markets = {str(x).strip() for x in (filters.get("markets") or []) if str(x).strip()}

    for (
        doc_id,
        lib_id,
        lib_name,
        lib_cat,
        rev_id,
        version_no,
        raw_ktype,
        raw_ukind,
        raw_auth,
        raw_review_due,
        raw_valid_until,
        raw_app,
    ) in doc_rows:
        ktype = raw_ktype or "general"
        ukind = raw_ukind or "rule"
        if req_ktype and ktype != req_ktype:
            continue
        if req_ktypes and ktype not in req_ktypes:
            continue
        if req_ukind and ukind != req_ukind:
            continue
        if req_markets and not _applicability_matches_markets(raw_app, req_markets):
            continue
        eligible_rev_ids.append(rev_id)
        doc_lib_by_rev_id[rev_id] = (doc_id, lib_id)
        rev_version_by_id[rev_id] = int(version_no)
        rev_meta_by_rev_id[rev_id] = {
            "library_name": lib_name,
            "library_category": lib_cat,
            "knowledge_type": ktype,
            "unit_kind": ukind,
            "authority_level": raw_auth or "standard",
            "review_due": raw_review_due,
            "valid_until": raw_valid_until,
        }

    if not eligible_rev_ids:
        return []

    # 2. Fetch ONLY lightweight ID/metadata columns for sections (never MEDIUMTEXT section_text/body_text)
    sec_rows = (
        db.query(
            KnowledgeSection.id,
            KnowledgeSection.revision_id,
            KnowledgeSection.section_index,
            KnowledgeSection.chunk_no,
            KnowledgeSection.is_heading_only,
            KnowledgeSectionMeta.audience,
            KnowledgeSectionMeta.valid_from,
            KnowledgeSectionMeta.valid_until,
        )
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

    sec_meta_by_rev_sec: dict[tuple[int, int], _SecMetaView] = {}
    revs_with_sections: set[int] = set()
    live_chunked_pairs: set[tuple[int, int]] = set()
    miss_section_ids: list[int] = []

    for sec_id, rev_id, sec_idx, chunk_no, is_heading_only, aud, v_from, v_until in sec_rows:
        revs_with_sections.add(rev_id)
        meta_view = _SecMetaView(
            audience=aud or "internal",
            valid_from=v_from,
            valid_until=v_until,
        )
        sec_meta_by_rev_sec[(rev_id, sec_idx)] = meta_view
        if chunk_no >= 1:
            live_chunked_pairs.add((rev_id, sec_idx))
        if not is_heading_only and sec_id not in snapshot.docs_by_section_id:
            miss_section_ids.append(sec_id)

    miss_sections_by_id: dict[int, IndexedSection] = {}
    if miss_section_ids:
        for sec, rev_title, aliases in (
            db.query(KnowledgeSection, KnowledgeRevision.title, KnowledgeSectionMeta.aliases)
            .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeSection.revision_id)
            .outerjoin(
                KnowledgeSectionMeta,
                and_(
                    KnowledgeSectionMeta.revision_id == KnowledgeSection.revision_id,
                    KnowledgeSectionMeta.section_index == KnowledgeSection.section_index,
                ),
            )
            .filter(KnowledgeSection.id.in_(miss_section_ids))
            .all()
        ):
            miss_sections_by_id[sec.id] = _index_one_section(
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
                stopwords=snapshot.stopwords,
            )

    candidates: list[tuple[IndexedSection, _SecMetaView]] = []
    for sec_id, rev_id, sec_idx, chunk_no, is_heading_only, _, _, _ in sec_rows:
        if is_heading_only:
            continue
        if chunk_no == 0 and (rev_id, sec_idx) in live_chunked_pairs:
            continue
        meta_view = sec_meta_by_rev_sec[(rev_id, sec_idx)]
        if not _date_in_range(meta_view.valid_from, meta_view.valid_until, today):
            continue
        indexed = snapshot.docs_by_section_id.get(sec_id) or miss_sections_by_id.get(sec_id)
        if indexed is not None:
            candidates.append((indexed, meta_view))

    # Revisions without persisted KnowledgeSection rows (e.g. uncommitted transaction or >heal budget):
    # read pre-sliced IndexedSections from snapshot first, slicing from DB only on true cache miss.
    missing_sec_revs = [rid for rid in eligible_rev_ids if rid not in revs_with_sections]
    if missing_sec_revs:
        extra_meta_rows = (
            db.query(
                KnowledgeSectionMeta.revision_id,
                KnowledgeSectionMeta.section_index,
                KnowledgeSectionMeta.audience,
                KnowledgeSectionMeta.valid_from,
                KnowledgeSectionMeta.valid_until,
                KnowledgeSectionMeta.aliases,
            )
            .filter(KnowledgeSectionMeta.revision_id.in_(missing_sec_revs))
            .all()
        )
        aliases_by_rev_sec: dict[tuple[int, int], list[str]] = {}
        for rid, sidx, aud, vf, vu, als in extra_meta_rows:
            sec_meta_by_rev_sec[(rid, sidx)] = _SecMetaView(audience=aud or "internal", valid_from=vf, valid_until=vu)
            aliases_by_rev_sec[(rid, sidx)] = list(als or [])

        unindexed_revs: list[int] = []
        for rid in missing_sec_revs:
            snap_items = snapshot.sections_by_revision_id.get(rid)
            if snap_items is not None:
                for indexed in snap_items:
                    meta_view = sec_meta_by_rev_sec.get(
                        (rid, indexed.section_index),
                        _SecMetaView(audience="internal", valid_from=None, valid_until=None),
                    )
                    if _date_in_range(meta_view.valid_from, meta_view.valid_until, today):
                        candidates.append((indexed, meta_view))
            else:
                unindexed_revs.append(rid)

        if unindexed_revs:
            synthetic_id = -10000
            for rev_id, rev_title, rev_content_json in db.query(
                KnowledgeRevision.id,
                KnowledgeRevision.title,
                KnowledgeRevision.content_json,
            ).filter(KnowledgeRevision.id.in_(unindexed_revs)).all():
                doc_id, lib_id = doc_lib_by_rev_id[rev_id]
                sliced = sections.slice_document_sections(rev_content_json or {})
                fb_chunked = {s.section_index for s in sliced if s.chunk_no >= 1}
                for s in sliced:
                    if s.is_heading_only or (s.chunk_no == 0 and s.section_index in fb_chunked):
                        continue
                    meta_view = sec_meta_by_rev_sec.get(
                        (rev_id, s.section_index),
                        _SecMetaView(audience="internal", valid_from=None, valid_until=None),
                    )
                    if not _date_in_range(meta_view.valid_from, meta_view.valid_until, today):
                        continue
                    indexed = _index_one_section(
                        section_id=synthetic_id,
                        library_id=lib_id,
                        document_id=doc_id,
                        revision_id=rev_id,
                        section_index=s.section_index,
                        chunk_no=s.chunk_no,
                        content_hash=s.content_hash,
                        doc_title=rev_title or "",
                        section_title=s.title or "",
                        heading_path=s.heading_path,
                        aliases=aliases_by_rev_sec.get((rev_id, s.section_index), []),
                        body_text=s.body_text,
                        section_text=s.section_text,
                        stopwords=snapshot.stopwords,
                    )
                    synthetic_id -= 1
                    candidates.append((indexed, meta_view))

    if not candidates:
        return []

    doc_count = snapshot.doc_count if snapshot.doc_count > 0 else len(candidates)
    avgdl = snapshot.avgdl if snapshot.doc_count > 0 else (
        sum(c.weighted_dl for c, _ in candidates) / max(1, len(candidates))
    )
    df_map = snapshot.df
    if not df_map:
        live_df: Counter[str] = Counter()
        for c, _ in candidates:
            for t in c.all_tokens:
                live_df[t] += 1
        df_map = dict(live_df)

    req_audience = filters.get("audience")
    req_audiences = {str(x).strip() for x in (filters.get("audiences") or []) if str(x).strip()}
    scored_by_pair: dict[tuple[int, int], tuple[float, IndexedSection, _SecMetaView]] = {}
    eligible_redlines: dict[tuple[int, int], tuple[float, IndexedSection, _SecMetaView]] = {}

    for indexed, sec_meta in candidates:
        audience = sec_meta.audience
        pair = (indexed.document_id, indexed.section_index)
        score = _bm25_score(indexed, query_terms, doc_count=doc_count, avgdl=avgdl, df_map=df_map)

        if audience == "redline" and (req_audience is None or req_audience == "redline"):
            prev_rl = eligible_redlines.get(pair)
            if prev_rl is None or score > prev_rl[0]:
                eligible_redlines[pair] = (score, indexed, sec_meta)

        if req_audience and audience != req_audience:
            continue
        if req_audiences and audience not in req_audiences:
            continue
        if score <= 0.0:
            continue
        prev = scored_by_pair.get(pair)
        if prev is None or score > prev[0]:
            scored_by_pair[pair] = (score, indexed, sec_meta)

    if not scored_by_pair:
        return []

    all_ranked = sorted(
        scored_by_pair.values(),
        key=lambda item: (-item[0], item[1].document_id, item[1].section_index, item[1].chunk_no),
    )

    # 3. Redline companion recall: pin matching redline companions on top without consuming top-K slots
    ordered_entries: list[tuple[bool, float, IndexedSection, _SecMetaView]] = []
    hit_doc_ids: set[int] = set()
    if req_audience == "redline":
        ordered_entries = [(False, sc, idx, meta_obj) for sc, idx, meta_obj in all_ranked[:limit]]
    else:
        non_redline_ranked = [item for item in all_ranked if item[2].audience != "redline"]
        if non_redline_ranked:
            selected_normals = list(non_redline_ranked[:limit])
            context_items = all_ranked[:limit] + selected_normals
            exclude_pairs: set[tuple[int, int]] = set()
        else:
            selected_normals = list(all_ranked[:limit])
            context_items = selected_normals
            exclude_pairs = {(idx.document_id, idx.section_index) for _, idx, _ in selected_normals}

        hit_doc_ids = {item[1].document_id for item in context_items}
        hit_ktypes = {
            rev_meta_by_rev_id[item[1].revision_id]["knowledge_type"]
            for item in context_items
            if rev_meta_by_rev_id[item[1].revision_id]["knowledge_type"] != "general"
        }
        companions = _collect_companions(
            eligible_redlines,
            hit_doc_ids,
            hit_ktypes,
            all_query_token_set,
            rev_meta_by_rev_id,
            exclude_pairs=exclude_pairs,
        )
        ordered_entries = [
            (True, rl_score, rl_idx, rl_meta)
            for _same_doc, rl_score, rl_idx, rl_meta in companions
        ] + [
            (False, sc, idx, meta_obj)
            for sc, idx, meta_obj in selected_normals
        ]
        if not non_redline_ranked:
            # All hits are redlines: rank primary + companions together in companion-priority order (query overlap first).
            ordered_entries.sort(
                key=lambda entry: _redline_priority_key(
                    entry[2], entry[1], entry[2].document_id in hit_doc_ids, all_query_token_set
                )
            )

    # 4. Hydrate disclosure customer_status (enforce active, hash match, valid_until >= today, and not env-blocked)
    from app.whatsapp_translation.reply_profile import is_section_blocked_by_env

    res_rev_ids = sorted({entry[2].revision_id for entry in ordered_entries})
    disc_rows = (
        db.query(KnowledgeDisclosure)
        .filter(
            KnowledgeDisclosure.revision_id.in_(res_rev_ids),
            KnowledgeDisclosure.status.in_(("active", "needs_review")),
        )
        .all()
    )
    settings = get_settings()
    active_disc_hashes: set[tuple[int, int, str]] = set()
    pending_disc_secs: set[tuple[int, int]] = set()
    for drow in disc_rows:
        if drow.status == "active":
            if drow.valid_until is not None and drow.valid_until < today:
                continue
            if is_section_blocked_by_env(
                settings,
                document_id=drow.document_id,
                section_index=drow.section_index,
                content_hash=drow.content_hash,
            ):
                continue
            active_disc_hashes.add((drow.revision_id, drow.section_index, drow.content_hash))
        elif drow.status == "needs_review":
            pending_disc_secs.add((drow.revision_id, drow.section_index))

    req_cust_status = filters.get("customer_status")
    hydrated_entries: list[tuple[bool, float, IndexedSection, _SecMetaView, str]] = []
    for is_companion, sc, indexed, sec_meta in ordered_entries:
        audience = sec_meta.audience
        if (indexed.revision_id, indexed.section_index, indexed.content_hash) in active_disc_hashes:
            cust_status = "approved"
        elif (indexed.revision_id, indexed.section_index) in pending_disc_secs or audience == "customer_request":
            cust_status = "pending"
        else:
            cust_status = "none"

        if req_cust_status and cust_status != req_cust_status:
            continue
        hydrated_entries.append((is_companion, sc, indexed, sec_meta, cust_status))

    full_text_redline_pairs: set[tuple[int, int]] = set()
    if include_redline_section_text and not include_section_text:
        redline_entries = [
            entry for entry in hydrated_entries if entry[0] or entry[3].audience == "redline"
        ]
        redline_entries.sort(
            key=lambda entry: _redline_priority_key(
                entry[2], entry[1], entry[2].document_id in hit_doc_ids, all_query_token_set
            )
        )
        full_text_redline_pairs = {
            (entry[2].revision_id, entry[2].section_index)
            for entry in redline_entries[:MAX_REDLINE_COMPANIONS]
        }

    fallback_text_by_pair: dict[tuple[int, int], str] = {}
    if include_section_text or full_text_redline_pairs:
        missing_text_revs = sorted({
            entry[2].revision_id
            for entry in hydrated_entries
            if (
                include_section_text
                or (entry[2].revision_id, entry[2].section_index) in full_text_redline_pairs
            )
            and (entry[2].revision_id, entry[2].section_index) not in snapshot.full_text_by_rev_sec
        })
        if missing_text_revs:
            for r_id, s_idx, s_txt in (
                db.query(
                    KnowledgeSection.revision_id,
                    KnowledgeSection.section_index,
                    KnowledgeSection.section_text,
                )
                .filter(
                    KnowledgeSection.revision_id.in_(missing_text_revs),
                    KnowledgeSection.chunk_no == 0,
                )
                .all()
            ):
                fallback_text_by_pair[(r_id, s_idx)] = s_txt or ""

    results: list[dict[str, Any]] = []
    for is_companion, sc, indexed, sec_meta, cust_status in hydrated_entries:
        audience = sec_meta.audience
        rev_meta = rev_meta_by_rev_id[indexed.revision_id]
        eff_valid_until = sec_meta.valid_until or rev_meta["valid_until"]
        payload: dict[str, Any] = {
            "library_id": indexed.library_id,
            "library_name": rev_meta["library_name"],
            "library_category": rev_meta["library_category"],
            "document_id": indexed.document_id,
            "revision_id": indexed.revision_id,
            "version_no": rev_version_by_id[indexed.revision_id],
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
            "valid_until": eff_valid_until.isoformat() if eff_valid_until else None,
            "disputed": False,
            "is_redline_companion": is_companion,
        }
        is_redline_entry = is_companion or audience == "redline"
        want_full_redline = (
            include_redline_section_text
            and is_redline_entry
            and (indexed.revision_id, indexed.section_index) in full_text_redline_pairs
        )
        if include_section_text or want_full_redline:
            payload["section_text"] = (
                snapshot.full_text_by_rev_sec.get((indexed.revision_id, indexed.section_index))
                or fallback_text_by_pair.get((indexed.revision_id, indexed.section_index))
                or indexed.section_text
            )
        elif include_redline_section_text and is_redline_entry:
            snip = (indexed.snippet or "").strip()
            if len(snip) > 200:
                snip = snip[:200].rstrip() + "…"
            payload["snippet"] = snip
            payload["section_text_truncated"] = True
        results.append(payload)

    return results
