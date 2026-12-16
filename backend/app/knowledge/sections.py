"""Boundary-compatible Tiptap section splitter and index generation helpers (KH-1)."""

from __future__ import annotations

from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import logging
import threading
import time

from sqlalchemy import and_, exists, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time import beijing_now
from app.knowledge.content import extract_text
from app.knowledge.models import (
    KnowledgeDocument,
    KnowledgeIndexState,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
    KnowledgeSection,
)

logger = logging.getLogger(__name__)

MAX_SECTION_CHUNK_CHARS = 1200
BACKFILL_ADVISORY_LOCK_NAME = "ark_kh_section_backfill"
_PARKED_FAILURE_TTL_SECONDS = 21600.0
_BACKFILL_LOCK = threading.Lock()
_PARKED_LOCK = threading.Lock()
_PARKED_FAILED_REVISIONS: dict[int, float] = {}
_BACKFILL_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kh-section-backfill")


def reset_parked_failed_revisions() -> None:
    """Clear cooldown parking state for failed section backfill revisions (tests/ops)."""
    with _PARKED_LOCK:
        _PARKED_FAILED_REVISIONS.clear()


def _active_parked_revision_ids(now_mono: float) -> set[int]:
    with _PARKED_LOCK:
        expired = [rev_id for rev_id, until in _PARKED_FAILED_REVISIONS.items() if until <= now_mono]
        for rev_id in expired:
            _PARKED_FAILED_REVISIONS.pop(rev_id, None)
        return set(_PARKED_FAILED_REVISIONS.keys())


def _park_failed_revision(rev_id: int, now_mono: float) -> None:
    with _PARKED_LOCK:
        _PARKED_FAILED_REVISIONS[int(rev_id)] = now_mono + _PARKED_FAILURE_TTL_SECONDS


@dataclass(frozen=True)
class SectionSlice:
    section_index: int
    chunk_no: int
    heading_path: list[str]
    title: str
    body_text: str
    section_text: str
    content_hash: str
    is_heading_only: bool


def _extract_doc_text(nodes: list[dict]) -> str:
    if not nodes:
        return ""
    return extract_text({"type": "doc", "content": nodes})


def _subchunk_body_nodes(first_heading: dict | None, body_nodes: list[dict]) -> list[list[dict]]:
    """Group top-level Tiptap body nodes so tables and lists are never split mid-node."""
    chunks: list[list[dict]] = []
    buffer: list[dict] = []
    for node in body_nodes:
        candidate = buffer + [node]
        prefix = [first_heading] if first_heading is not None else []
        candidate_text = _extract_doc_text(prefix + candidate)
        if buffer and len(candidate_text) > MAX_SECTION_CHUNK_CHARS:
            chunks.append(buffer)
            buffer = [node]
        else:
            buffer = candidate
    if buffer:
        chunks.append(buffer)
    return chunks


def slice_document_sections(content: dict) -> list[SectionSlice]:
    """Slice Tiptap JSON using exact legacy reply_sources.sections() boundaries.

    Every heading node with preceding nodes starts a new section, guaranteeing
    identical section_index, section_text, and content_hash for chunk_no == 0.
    Sections exceeding MAX_SECTION_CHUNK_CHARS emit additional chunk_no >= 1
    slices grouped strictly by top-level nodes so tables/lists are never split.
    """
    groups: list[list[dict]] = []
    current_nodes: list[dict] = []
    for node in content.get("content", []):
        if node.get("type") == "heading" and current_nodes:
            groups.append(current_nodes)
            current_nodes = []
        current_nodes.append(node)
    if current_nodes:
        groups.append(current_nodes)

    heading_stack: list[tuple[int, str]] = []
    slices: list[SectionSlice] = []

    for section_index, group in enumerate(groups):
        first = group[0]
        has_heading = first.get("type") == "heading"
        if has_heading:
            raw_level = (first.get("attrs") or {}).get("level") or 1
            try:
                level = max(1, min(6, int(raw_level)))
            except (TypeError, ValueError):
                level = 1
            title = _extract_doc_text([first]).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            if title:
                heading_stack.append((level, title))
            heading_path = [text for _, text in heading_stack]
            body_nodes = group[1:]
        else:
            title = ""
            heading_path = [text for _, text in heading_stack]
            body_nodes = group

        section_text = _extract_doc_text(group)
        content_hash = hashlib.sha256(section_text.encode("utf-8")).hexdigest()
        body_text = _extract_doc_text(body_nodes) if body_nodes else ""
        is_heading_only = bool(has_heading and not body_text.strip())

        slices.append(
            SectionSlice(
                section_index=section_index,
                chunk_no=0,
                heading_path=heading_path,
                title=title[:256],
                body_text=body_text,
                section_text=section_text,
                content_hash=content_hash,
                is_heading_only=is_heading_only,
            )
        )

        if not is_heading_only and len(section_text) > MAX_SECTION_CHUNK_CHARS and body_nodes:
            first_heading = first if has_heading else None
            sub_groups = _subchunk_body_nodes(first_heading, body_nodes)
            for chunk_no, chunk_nodes in enumerate(sub_groups, start=1):
                chunk_body = _extract_doc_text(chunk_nodes)
                prefix = [first_heading] if first_heading is not None else []
                chunk_full = _extract_doc_text(prefix + chunk_nodes)
                slices.append(
                    SectionSlice(
                        section_index=section_index,
                        chunk_no=chunk_no,
                        heading_path=heading_path,
                        title=title[:256],
                        body_text=chunk_body,
                        section_text=chunk_full,
                        content_hash=content_hash,
                        is_heading_only=False,
                    )
                )

    return slices


def _build_section_rows(
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
    sliced: list[SectionSlice],
    now,
) -> list[KnowledgeSection]:
    return [
        KnowledgeSection(
            library_id=document.library_id,
            document_id=document.id,
            revision_id=revision.id,
            section_index=item.section_index,
            chunk_no=item.chunk_no,
            heading_path=item.heading_path,
            title=item.title,
            body_text=item.body_text,
            section_text=item.section_text,
            content_hash=item.content_hash,
            is_heading_only=item.is_heading_only,
            created_at=now,
        )
        for item in sliced
    ]


def _set_revision_empty_sections_flag(db: Session, revision_id: int, is_empty: bool) -> None:
    now = beijing_now()
    meta = (
        db.query(KnowledgeRevisionMeta)
        .filter(KnowledgeRevisionMeta.revision_id == revision_id)
        .first()
    )
    if meta is not None:
        if bool(meta.has_empty_sections) != bool(is_empty):
            meta.has_empty_sections = bool(is_empty)
            meta.updated_at = now
        return
    if not is_empty:
        return
    try:
        with db.begin_nested():
            db.add(
                KnowledgeRevisionMeta(
                    revision_id=revision_id,
                    has_empty_sections=True,
                    created_at=now,
                    updated_at=now,
                )
            )
            db.flush()
    except IntegrityError as exc:
        logger.warning("concurrent init on KnowledgeRevisionMeta revision_id=%s: %s", revision_id, exc)
        print(f"[knowledge.sections] concurrent revision meta init rev={revision_id}: {exc}", flush=True)
        db.query(KnowledgeRevisionMeta).filter(
            KnowledgeRevisionMeta.revision_id == revision_id
        ).update(
            {
                KnowledgeRevisionMeta.has_empty_sections: True,
                KnowledgeRevisionMeta.updated_at: now,
            },
            synchronize_session=False,
        )


def revision_has_built_sections(db: Session, revision_id: int) -> bool:
    """Return True if sections already exist or the revision is explicitly marked empty-content."""
    if (
        db.query(KnowledgeSection.id)
        .filter(KnowledgeSection.revision_id == revision_id)
        .limit(1)
        .first()
        is not None
    ):
        return True
    return (
        db.query(KnowledgeRevisionMeta.id)
        .filter(
            KnowledgeRevisionMeta.revision_id == revision_id,
            KnowledgeRevisionMeta.has_empty_sections.is_(True),
        )
        .limit(1)
        .first()
        is not None
    )


def rebuild_revision_sections(
    db: Session,
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
) -> list[KnowledgeSection]:
    """Rebuild KnowledgeSection rows for a revision within the caller transaction."""
    has_existing = (
        db.query(KnowledgeSection.id)
        .filter(KnowledgeSection.revision_id == revision.id)
        .limit(1)
        .first()
        is not None
    )
    if has_existing:
        db.query(KnowledgeSection).filter(
            KnowledgeSection.revision_id == revision.id
        ).delete(synchronize_session=False)

    now = beijing_now()
    sliced = slice_document_sections(revision.content_json or {})
    rows = _build_section_rows(document, revision, sliced, now)
    if rows:
        db.add_all(rows)
        _set_revision_empty_sections_flag(db, revision.id, False)
    else:
        _set_revision_empty_sections_flag(db, revision.id, True)
    db.flush()
    return rows


def insert_revision_sections_if_absent(
    db: Session,
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
) -> bool:
    """Idempotently build sections for a revision without deleting an empty range.

    Returns True when rows or an empty-content marker were written, False when already present.
    """
    if revision_has_built_sections(db, revision.id):
        return False

    now = beijing_now()
    sliced = slice_document_sections(revision.content_json or {})
    rows = _build_section_rows(document, revision, sliced, now)
    try:
        with db.begin_nested():
            if rows:
                db.add_all(rows)
                _set_revision_empty_sections_flag(db, revision.id, False)
            else:
                _set_revision_empty_sections_flag(db, revision.id, True)
            db.flush()
        return True
    except IntegrityError as exc:
        logger.warning("concurrent section backfill insert for revision_id=%s: %s", revision.id, exc)
        print(f"[knowledge.sections] concurrent backfill insert rev={revision.id}: {exc}", flush=True)
        return False


def ensure_revision_sections(
    db: Session,
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
) -> list[KnowledgeSection]:
    """Return existing section rows for a revision, rebuilding lazily if absent."""
    existing = (
        db.query(KnowledgeSection)
        .filter(KnowledgeSection.revision_id == revision.id)
        .order_by(KnowledgeSection.section_index.asc(), KnowledgeSection.chunk_no.asc())
        .all()
    )
    if existing:
        return existing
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
        return []
    return rebuild_revision_sections(db, document, revision)


def _ensure_state_row(db: Session, *, generation: int = 1) -> None:
    now = beijing_now()
    existing = db.query(KnowledgeIndexState.id).filter(KnowledgeIndexState.id == 1).first()
    if existing is not None:
        return
    try:
        with db.begin_nested():
            db.add(
                KnowledgeIndexState(
                    id=1,
                    generation=generation,
                    is_disclosures_imported=False,
                    has_skipped_mandatory=False,
                    disclosures_version=1,
                    updated_at=now,
                )
            )
            db.flush()
    except IntegrityError as exc:
        logger.warning("concurrent init on ark_knowledge_index_states: %s", exc)
        print(f"[knowledge.sections] concurrent init: {exc}", flush=True)


def current_generation(db: Session) -> int:
    """Read current retrieval index generation without modifying DB state."""
    row = (
        db.query(KnowledgeIndexState.generation)
        .filter(KnowledgeIndexState.id == 1)
        .first()
    )
    return int(row[0]) if row else 1


def bump_generation(db: Session) -> int:
    """Increment singleton index generation inside caller transaction (flush only, no commit)."""
    now = beijing_now()
    updated = (
        db.query(KnowledgeIndexState)
        .filter(KnowledgeIndexState.id == 1)
        .update(
            {
                KnowledgeIndexState.generation: KnowledgeIndexState.generation + 1,
                KnowledgeIndexState.updated_at: now,
            },
            synchronize_session=False,
        )
    )
    if not updated:
        _ensure_state_row(db, generation=2)
        if db.query(KnowledgeIndexState.generation).filter(KnowledgeIndexState.id == 1).scalar() == 1:
            db.query(KnowledgeIndexState).filter(KnowledgeIndexState.id == 1).update(
                {
                    KnowledgeIndexState.generation: KnowledgeIndexState.generation + 1,
                    KnowledgeIndexState.updated_at: now,
                },
                synchronize_session=False,
            )
    db.flush()
    return current_generation(db)


def is_disclosures_imported(db: Session) -> bool:
    """Return True once historical JSON bindings have been explicitly imported into DB disclosures."""
    row = (
        db.query(KnowledgeIndexState.is_disclosures_imported)
        .filter(KnowledgeIndexState.id == 1)
        .first()
    )
    return bool(row[0]) if row else False


def has_skipped_mandatory(db: Session) -> bool:
    """Return True when the latest historical disclosure import skipped a mandatory entry."""
    row = (
        db.query(KnowledgeIndexState.has_skipped_mandatory)
        .filter(KnowledgeIndexState.id == 1)
        .first()
    )
    return bool(row[0]) if row else False


def set_disclosures_import_state(
    db: Session,
    *,
    imported: bool,
    has_skipped_mandatory: bool,
) -> None:
    """Update historical disclosure import completion and skipped-mandatory flags (flush only)."""
    now = beijing_now()
    _ensure_state_row(db)
    db.query(KnowledgeIndexState).filter(KnowledgeIndexState.id == 1).update(
        {
            KnowledgeIndexState.is_disclosures_imported: bool(imported),
            KnowledgeIndexState.has_skipped_mandatory: bool(has_skipped_mandatory),
            KnowledgeIndexState.updated_at: now,
        },
        synchronize_session=False,
    )
    db.flush()


def mark_disclosures_imported(db: Session) -> None:
    """Mark historical disclosure import completed on the singleton state row (flush only)."""
    set_disclosures_import_state(db, imported=True, has_skipped_mandatory=False)


def current_disclosures_version(db: Session) -> int:
    """Read current disclosure/binding version without modifying DB state."""
    row = (
        db.query(KnowledgeIndexState.disclosures_version)
        .filter(KnowledgeIndexState.id == 1)
        .first()
    )
    return int(row[0]) if row else 1


def bump_disclosures_version(db: Session) -> int:
    """Increment singleton disclosures_version inside caller transaction (flush only, no commit)."""
    now = beijing_now()
    updated = (
        db.query(KnowledgeIndexState)
        .filter(KnowledgeIndexState.id == 1)
        .update(
            {
                KnowledgeIndexState.disclosures_version: KnowledgeIndexState.disclosures_version + 1,
                KnowledgeIndexState.updated_at: now,
            },
            synchronize_session=False,
        )
    )
    if not updated:
        _ensure_state_row(db)
        db.query(KnowledgeIndexState).filter(KnowledgeIndexState.id == 1).update(
            {
                KnowledgeIndexState.disclosures_version: KnowledgeIndexState.disclosures_version + 1,
                KnowledgeIndexState.updated_at: now,
            },
            synchronize_session=False,
        )
    db.flush()
    return current_disclosures_version(db)


def find_missing_published_revision_ids(
    db: Session,
    *,
    limit: int = 50,
    exclude_revision_ids: Collection[int] = (),
) -> list[int]:
    """Return published document revision IDs lacking sections and not marked empty-content."""
    clauses = [
        KnowledgeDocument.deleted_at.is_(None),
        KnowledgeDocument.node_type == "document",
        KnowledgeDocument.published_revision_id.isnot(None),
        ~exists().where(KnowledgeSection.revision_id == KnowledgeDocument.published_revision_id),
        ~exists().where(
            and_(
                KnowledgeRevisionMeta.revision_id == KnowledgeDocument.published_revision_id,
                KnowledgeRevisionMeta.has_empty_sections.is_(True),
            )
        ),
    ]
    excluded = sorted({int(rev_id) for rev_id in exclude_revision_ids if rev_id is not None})
    if excluded:
        clauses.append(KnowledgeDocument.published_revision_id.notin_(excluded))
    rows = (
        db.query(KnowledgeDocument.published_revision_id)
        .filter(*clauses)
        .order_by(KnowledgeDocument.id.asc())
        .limit(max(1, int(limit)))
        .all()
    )
    return sorted({int(row[0]) for row in rows if row[0] is not None})


def backfill_missing_published_sections(
    session_factory=None,
    *,
    batch_size: int = 50,
    max_batches: int = 10,
) -> int:
    """Backfill missing published sections in bounded batches with cross-instance exclusion."""
    if not _BACKFILL_LOCK.acquire(blocking=False):
        return 0

    if session_factory is None:
        from app.core.database import SessionLocal as default_session_factory
        factory = default_session_factory
    else:
        factory = session_factory

    lock_db: Session | None = None
    total_healed = 0
    excluded_rev_ids = _active_parked_revision_ids(time.monotonic())
    try:
        probe_db = factory()
        try:
            bind = probe_db.get_bind()
            dialect_name = bind.dialect.name if bind is not None else ""
            if dialect_name == "mysql":
                acquired = probe_db.execute(
                    text("SELECT GET_LOCK(:lock_name, 0)"),
                    {"lock_name": BACKFILL_ADVISORY_LOCK_NAME},
                ).scalar()
                if int(acquired or 0) != 1:
                    probe_db.close()
                    return 0
                lock_db = probe_db
            else:
                probe_db.close()
        except Exception:
            probe_db.close()
            raise

        for _ in range(max(1, int(max_batches))):
            batch_wrote = 0
            missing_ids: list[int] = []
            with factory() as batch_db:
                try:
                    missing_ids = find_missing_published_revision_ids(
                        batch_db,
                        limit=batch_size,
                        exclude_revision_ids=excluded_rev_ids,
                    )
                    if not missing_ids:
                        batch_db.rollback()
                        break
                    pairs = (
                        batch_db.query(KnowledgeDocument, KnowledgeRevision)
                        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeDocument.published_revision_id)
                        .filter(
                            KnowledgeDocument.deleted_at.is_(None),
                            KnowledgeDocument.published_revision_id.in_(missing_ids),
                        )
                        .order_by(KnowledgeDocument.id.asc())
                        .all()
                    )
                    for doc, rev in pairs:
                        try:
                            if insert_revision_sections_if_absent(batch_db, doc, rev):
                                batch_wrote += 1
                        except Exception as exc:
                            rev_id_int = int(rev.id)
                            excluded_rev_ids.add(rev_id_int)
                            _park_failed_revision(rev_id_int, time.monotonic())
                            logger.warning(
                                "failed to backfill sections for document_id=%s revision_id=%s: %s",
                                doc.id,
                                rev.id,
                                exc,
                            )
                            print(
                                f"[knowledge.sections] backfill failed doc={doc.id} rev={rev.id}: {exc}",
                                flush=True,
                            )
                    if batch_wrote > 0:
                        bump_generation(batch_db)
                        batch_db.commit()
                        total_healed += batch_wrote
                    else:
                        batch_db.rollback()
                except Exception as exc:
                    try:
                        batch_db.rollback()
                    except Exception as rb_exc:
                        logger.warning("rollback failed during section backfill: %s", rb_exc)
                        print(f"[knowledge.sections] backfill rollback failed: {rb_exc}", flush=True)
                    logger.warning("knowledge section backfill batch failed: %s", exc)
                    print(f"[knowledge.sections] backfill batch failed: {exc}", flush=True)
                    break

            if len(missing_ids) < batch_size:
                break
    except Exception as exc:
        logger.warning("knowledge section backfill failed: %s", exc)
        print(f"[knowledge.sections] backfill failed: {exc}", flush=True)
    finally:
        if lock_db is not None:
            try:
                lock_db.execute(
                    text("SELECT RELEASE_LOCK(:lock_name)"),
                    {"lock_name": BACKFILL_ADVISORY_LOCK_NAME},
                )
            except Exception as exc:
                logger.warning("failed to release MySQL advisory lock %s: %s", BACKFILL_ADVISORY_LOCK_NAME, exc)
                print(f"[knowledge.sections] release lock failed: {exc}", flush=True)
            finally:
                try:
                    lock_db.close()
                except Exception as close_exc:
                    logger.warning("failed to close backfill lock session: %s", close_exc)
                    print(f"[knowledge.sections] close lock session failed: {close_exc}", flush=True)
        _BACKFILL_LOCK.release()
    return total_healed


def trigger_startup_section_backfill(session_factory=None) -> None:
    """Schedule bounded startup section backfill on the dedicated 1-worker thread pool."""
    def _run_startup():
        try:
            backfill_missing_published_sections(session_factory=session_factory, batch_size=50, max_batches=10)
        except Exception as exc:
            logger.warning("startup knowledge section backfill skipped/failed: %s", exc)
            print(f"[knowledge.sections] startup backfill skipped/failed: {exc}", flush=True)

    try:
        _BACKFILL_EXECUTOR.submit(_run_startup)
    except Exception as exc:
        logger.warning("unable to submit startup section backfill: %s", exc)
        print(f"[knowledge.sections] submit startup backfill failed: {exc}", flush=True)
