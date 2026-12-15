"""Boundary-compatible Tiptap section splitter and index generation helpers (KH-1)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import logging

from sqlalchemy import exists
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.time import beijing_now
from app.knowledge.content import extract_text
from app.knowledge.models import (
    KnowledgeDocument,
    KnowledgeIndexState,
    KnowledgeRevision,
    KnowledgeSection,
)

logger = logging.getLogger(__name__)

MAX_SECTION_CHUNK_CHARS = 1200
_HEAL_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kh-section-heal")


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


def rebuild_revision_sections(
    db: Session,
    document: KnowledgeDocument,
    revision: KnowledgeRevision,
) -> list[KnowledgeSection]:
    """Rebuild KnowledgeSection rows for a revision within the caller transaction."""
    db.query(KnowledgeSection).filter(
        KnowledgeSection.revision_id == revision.id
    ).delete(synchronize_session=False)

    now = beijing_now()
    sliced = slice_document_sections(revision.content_json or {})
    rows = [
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
    if rows:
        db.add_all(rows)
    db.flush()
    return rows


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


def mark_disclosures_imported(db: Session) -> None:
    """Mark historical disclosure import completed on the singleton state row (flush only)."""
    now = beijing_now()
    _ensure_state_row(db)
    db.query(KnowledgeIndexState).filter(KnowledgeIndexState.id == 1).update(
        {
            KnowledgeIndexState.is_disclosures_imported: True,
            KnowledgeIndexState.updated_at: now,
        },
        synchronize_session=False,
    )
    db.flush()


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


def find_missing_published_revision_ids(db: Session, *, limit: int = 50) -> list[int]:
    """Return published document revision IDs that currently lack KnowledgeSection rows."""
    rows = (
        db.query(KnowledgeDocument.published_revision_id)
        .filter(
            KnowledgeDocument.deleted_at.is_(None),
            KnowledgeDocument.node_type == "document",
            KnowledgeDocument.published_revision_id.isnot(None),
            ~exists().where(KnowledgeSection.revision_id == KnowledgeDocument.published_revision_id),
        )
        .order_by(KnowledgeDocument.id.asc())
        .limit(max(1, int(limit)))
        .all()
    )
    return sorted({int(row[0]) for row in rows if row[0] is not None})


def can_heal_persistently(db: Session) -> bool:
    """Return True when a dedicated healer session can safely commit without disturbing caller tx."""
    if db.new or db.dirty or db.deleted:
        return False
    bind = db.get_bind()
    if bind is None:
        return False
    root_engine = getattr(bind, "engine", bind)
    if isinstance(getattr(root_engine, "pool", None), StaticPool):
        try:
            conn = db.connection()
            raw_conn = getattr(conn.connection, "dbapi_connection", conn.connection)
            if bool(getattr(raw_conn, "in_transaction", False)):
                return False
        except Exception as exc:
            logger.warning("unable to inspect StaticPool transaction state: %s", exc)
            print(f"[knowledge.sections] StaticPool state check failed: {exc}", flush=True)
            return False
    return True


def _heal_sections_worker(bind, batch_size: int, max_batches: int, bump_gen: bool) -> int:
    root_engine = getattr(bind, "engine", bind)
    total_healed = 0
    for _ in range(max(1, int(max_batches))):
        batch_healed = 0
        with Session(bind=root_engine) as heal_db:
            missing_ids = find_missing_published_revision_ids(heal_db, limit=batch_size)
            if not missing_ids:
                break
            pairs = (
                heal_db.query(KnowledgeDocument, KnowledgeRevision)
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
                    with heal_db.begin_nested():
                        rebuild_revision_sections(heal_db, doc, rev)
                    batch_healed += 1
                    total_healed += 1
                except Exception as exc:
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
            if bump_gen and batch_healed > 0:
                bump_generation(heal_db)
            heal_db.commit()
        if len(missing_ids) < batch_size:
            break
    return total_healed


def heal_missing_published_sections(
    bind,
    *,
    batch_size: int = 50,
    max_batches: int = 4,
    bump_gen: bool = False,
) -> int:
    """Persistently backfill missing published KnowledgeSection rows in bounded batches via worker session."""
    if bind is None:
        return 0
    future = _HEAL_EXECUTOR.submit(_heal_sections_worker, bind, batch_size, max_batches, bump_gen)
    return int(future.result(timeout=30))


def trigger_startup_section_backfill(bind) -> None:
    """Schedule bounded startup section backfill on the dedicated 1-worker thread pool."""
    if bind is None:
        return

    def _run_startup():
        try:
            _heal_sections_worker(bind, 50, 10, True)
        except Exception as exc:
            logger.warning("startup knowledge section backfill skipped/failed: %s", exc)
            print(f"[knowledge.sections] startup backfill skipped/failed: {exc}", flush=True)

    _HEAL_EXECUTOR.submit(_run_startup)
