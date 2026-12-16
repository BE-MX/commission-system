"""Backfill KnowledgeSection rows for all historically approved/published revisions (KH-1)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT_BACKEND = Path(__file__).resolve().parents[1]
if str(ROOT_BACKEND) not in sys.path:
    sys.path.insert(0, str(ROOT_BACKEND))

from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.knowledge.models import (  # noqa: E402
    KnowledgeApprovalRequest,
    KnowledgeDocument,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
    KnowledgeSection,
)
from app.knowledge import sections  # noqa: E402


def backfill_sections(db: Session, *, dry_run: bool = False, force: bool = False) -> dict:
    approved_rev_ids = {
        row[0]
        for row in db.query(KnowledgeApprovalRequest.revision_id)
        .filter(KnowledgeApprovalRequest.status == "approved")
        .all()
        if row[0] is not None
    }
    published_rev_ids = {
        row[0]
        for row in db.query(KnowledgeDocument.published_revision_id)
        .filter(KnowledgeDocument.published_revision_id.isnot(None))
        .all()
        if row[0] is not None
    }
    target_rev_ids = sorted(approved_rev_ids | published_rev_ids)
    existing_rev_ids = set()
    if target_rev_ids and not force:
        existing_rev_ids = {
            row[0]
            for row in db.query(KnowledgeSection.revision_id)
            .filter(KnowledgeSection.revision_id.in_(target_rev_ids))
            .distinct()
            .all()
        } | {
            row[0]
            for row in db.query(KnowledgeRevisionMeta.revision_id)
            .filter(
                KnowledgeRevisionMeta.revision_id.in_(target_rev_ids),
                KnowledgeRevisionMeta.has_empty_sections.is_(True),
            )
            .all()
        }

    processed = 0
    skipped = 0
    sections_written = 0

    for rev_id in target_rev_ids:
        if rev_id in existing_rev_ids and not force:
            skipped += 1
            continue
        revision = db.query(KnowledgeRevision).filter(KnowledgeRevision.id == rev_id).first()
        if revision is None:
            skipped += 1
            continue
        document = db.query(KnowledgeDocument).filter(KnowledgeDocument.id == revision.document_id).first()
        if document is None:
            skipped += 1
            continue
        if dry_run:
            sections_written += len(sections.slice_document_sections(revision.content_json or {}))
        else:
            rows = sections.rebuild_revision_sections(db, document, revision)
            sections_written += len(rows)
        processed += 1

    generation = sections.current_generation(db)
    if not dry_run and processed > 0:
        generation = sections.bump_generation(db)

    return {
        "dry_run": dry_run,
        "force": force,
        "target_revisions": len(target_rev_ids),
        "processed_revisions": processed,
        "skipped_revisions": skipped,
        "sections_written": sections_written,
        "generation": generation,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill ark_knowledge_sections for approved revisions.")
    parser.add_argument("--dry-run", action="store_true", help="Inspect without writing to the database.")
    parser.add_argument("--force", action="store_true", help="Rebuild sections even if rows already exist.")
    args = parser.parse_args()

    with SessionLocal() as db:
        summary = backfill_sections(db, dry_run=args.dry_run, force=args.force)
        if args.dry_run:
            db.rollback()
        else:
            db.commit()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
