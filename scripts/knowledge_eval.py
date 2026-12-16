"""Offline evaluation harness for Knowledge Hub retrieval (KH-0b / KH-2).

Runs against an isolated in-memory SQLite database seeded from a zero-PII
synthetic corpus and question suite (scripts/knowledge_eval_dataset.json).
Never connects to MySQL or external storage.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

from sqlalchemy import BigInteger, create_engine, or_
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(BigInteger, "sqlite")
def _compile_big_int_sqlite(type_, compiler, **kw):
    return "INTEGER"

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base  # noqa: E402
from app.core.time import beijing_now, beijing_today  # noqa: E402
from app.knowledge import content as knowledge_content  # noqa: E402
from app.knowledge import models as k_models  # noqa: E402
from app.system.models import SysDict  # noqa: E402

DEFAULT_DATASET_PATH = Path(__file__).resolve().with_name("knowledge_eval_dataset.json")
EVAL_USER_ID = 9001

_EN_TOKEN_RE = re.compile(r'#[0-9A-Za-z/"]+|(?:\d+/)?[0-9A-Za-z]+(?:/[0-9A-Za-z]+)*|\d+"')
_CN_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")


def load_dataset(path: Path = DEFAULT_DATASET_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _build_tiptap_doc(sections: list[dict[str, Any]]) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    for sec in sections:
        nodes.append(
            {
                "type": "heading",
                "attrs": {"level": 2},
                "content": [{"type": "text", "text": sec["heading"]}],
            }
        )
        nodes.append(
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": sec["body"]}],
            }
        )
    return knowledge_content.validate_content({"type": "doc", "content": nodes})


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    return date.fromisoformat(raw)


def _legacy_tables() -> list[Any]:
    return [
        SysDict.__table__,
        k_models.KnowledgeLibrary.__table__,
        k_models.KnowledgeLibraryMember.__table__,
        k_models.KnowledgeDocument.__table__,
        k_models.KnowledgeRevision.__table__,
        k_models.KnowledgeApprovalRequest.__table__,
        k_models.KnowledgeAuditLog.__table__,
    ]


def _all_knowledge_tables() -> list[Any]:
    tables = list(_legacy_tables())
    for name in (
        "KnowledgeSection",
        "KnowledgeIndexState",
        "KnowledgeRevisionMeta",
        "KnowledgeSectionMeta",
        "KnowledgeDisclosure",
        "KnowledgeRevisionFlag",
    ):
        model = getattr(k_models, name, None)
        if model is not None:
            tables.append(model.__table__)
    return tables


def _seed_eval_db(dataset: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    has_hub_models = hasattr(k_models, "KnowledgeSection")
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = _all_knowledge_tables() if has_hub_models else _legacy_tables()
    Base.metadata.create_all(bind=engine, tables=tables)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    for idx, sw in enumerate(dataset.get("stopwords", []), start=1):
        db.add(
            SysDict(
                type="knowledge_stopword",
                code=sw["code"],
                label=sw["label"],
                sort=idx,
                is_active=True,
            )
        )
    for idx, gl in enumerate(dataset.get("glossary", []), start=1):
        db.add(
            SysDict(
                type=gl["type"],
                code=gl["code"],
                label=gl["label"],
                sort=idx,
                is_active=True,
            )
        )

    lib_by_key: dict[str, k_models.KnowledgeLibrary] = {}
    for lib_spec in dataset["libraries"]:
        kwargs: dict[str, Any] = {
            "name": lib_spec["name"],
            "category": lib_spec["category"],
            "managed_by": lib_spec["managed_by"],
            "status": lib_spec["status"],
            "created_by": EVAL_USER_ID,
        }
        if hasattr(k_models.KnowledgeLibrary, "visibility"):
            kwargs["visibility"] = lib_spec["visibility"]
        lib = k_models.KnowledgeLibrary(**kwargs)
        db.add(lib)
        db.flush()
        lib_by_key[lib_spec["key"]] = lib
        if lib_spec.get("eval_user_member"):
            db.add(
                k_models.KnowledgeLibraryMember(
                    library_id=lib.id,
                    user_id=EVAL_USER_ID,
                    role="viewer",
                    created_by=EVAL_USER_ID,
                )
            )

    doc_key_by_id: dict[int, str] = {}
    doc_spec_by_key: dict[str, dict[str, Any]] = {}
    rev_info_by_id: dict[int, dict[str, Any]] = {}
    trapped_section_keys: set[tuple[str, int]] = set()
    published_rev_ids: set[int] = set()
    today = beijing_today()

    section_splitter = None
    if has_hub_models:
        try:
            from app.knowledge import sections as section_mod
            section_splitter = section_mod
        except ImportError:
            section_splitter = None

    for doc_spec in dataset["documents"]:
        lib_spec = next(item for item in dataset["libraries"] if item["key"] == doc_spec["library_key"])
        lib = lib_by_key[doc_spec["library_key"]]
        doc_key = doc_spec["doc_key"]
        doc_spec_by_key[doc_key] = {**doc_spec, "library_spec": lib_spec}

        tiptap_pub = _build_tiptap_doc(doc_spec["sections"])
        text_pub = knowledge_content.extract_text(tiptap_pub)
        is_draft_only = doc_spec["status"] == "draft"
        doc_status = "draft" if is_draft_only else "published"

        doc = k_models.KnowledgeDocument(
            library_id=lib.id,
            node_type="document",
            title=doc_spec["title"],
            status=doc_status,
            created_by=EVAL_USER_ID,
        )
        db.add(doc)
        db.flush()
        doc_key_by_id[doc.id] = doc_key

        rev_v1 = k_models.KnowledgeRevision(
            document_id=doc.id,
            version_no=1,
            title=doc_spec["title"],
            content_json=tiptap_pub,
            content_text=text_pub,
            created_by=EVAL_USER_ID,
        )
        db.add(rev_v1)
        db.flush()

        rev_valid_from = _parse_date(doc_spec.get("revision_valid_from"))
        rev_valid_until = _parse_date(doc_spec.get("revision_valid_until"))
        rev_expired = (rev_valid_from is not None and rev_valid_from > today) or (
            rev_valid_until is not None and rev_valid_until < today
        )
        lib_trapped = (
            lib_spec["managed_by"] is not None
            or lib_spec["status"] != "active"
            or (not lib_spec["eval_user_member"] and lib_spec["visibility"] != "all_readers")
        )
        flag_type = doc_spec.get("flag_type")

        rev_info_by_id[rev_v1.id] = {
            "doc_key": doc_key,
            "is_draft_rev": is_draft_only,
            "lib_trapped": lib_trapped,
            "rev_expired": rev_expired,
            "flag_type": flag_type,
        }

        if is_draft_only:
            doc.draft_revision_id = rev_v1.id
        else:
            doc.draft_revision_id = rev_v1.id
            doc.published_revision_id = rev_v1.id
            published_rev_ids.add(rev_v1.id)

        for idx, sec in enumerate(doc_spec["sections"]):
            svf = _parse_date(sec.get("valid_from"))
            svu = _parse_date(sec.get("valid_until"))
            if (svf is not None and svf > today) or (svu is not None and svu < today):
                trapped_section_keys.add((doc_key, idx))

        if has_hub_models:
            rev_meta_model = k_models.KnowledgeRevisionMeta
            db.add(
                rev_meta_model(
                    revision_id=rev_v1.id,
                    knowledge_type=doc_spec.get("knowledge_type", "general"),
                    unit_kind=doc_spec.get("unit_kind", "rule"),
                    authority_level="policy",
                    is_active=not is_draft_only,
                    valid_from=rev_valid_from,
                    valid_until=rev_valid_until,
                )
            )
            if flag_type:
                db.add(
                    k_models.KnowledgeRevisionFlag(
                        revision_id=rev_v1.id,
                        flag=flag_type,
                        reason=f"eval synthetic flag {flag_type}",
                        created_by=EVAL_USER_ID,
                    )
                )

            for idx, sec in enumerate(doc_spec["sections"]):
                sec_full_text = f"{sec['heading']}\n{sec['body']}"
                sec_hash = hashlib.sha256(sec_full_text.encode("utf-8")).hexdigest()
                if section_splitter is not None:
                    # Compute exact hash matching section splitter when available
                    sliced = section_splitter.slice_document_sections(tiptap_pub)
                    base_slices = [item for item in sliced if item.chunk_no == 0 and item.section_index == idx]
                    if base_slices:
                        sec_hash = base_slices[0].content_hash
                db.add(
                    k_models.KnowledgeSectionMeta(
                        revision_id=rev_v1.id,
                        section_index=idx,
                        content_hash=sec_hash,
                        audience=sec.get("audience", "internal"),
                        aliases=sec.get("aliases") or [],
                        valid_from=_parse_date(sec.get("valid_from")),
                        valid_until=_parse_date(sec.get("valid_until")),
                    )
                )
                if not is_draft_only and sec.get("audience") == "customer_request":
                    db.add(
                        k_models.KnowledgeDisclosure(
                            document_id=doc.id,
                            revision_id=rev_v1.id,
                            section_index=idx,
                            content_hash=sec_hash,
                            purpose="public_fact",
                            status="active",
                            has_price_authority=bool(sec.get("has_price_authority")),
                            approved_by=EVAL_USER_ID,
                            approved_at=beijing_now(),
                        )
                    )

            if not is_draft_only and section_splitter is not None:
                section_splitter.rebuild_revision_sections(db, doc, rev_v1)

        if doc_spec.get("draft_sections"):
            tiptap_draft = _build_tiptap_doc(doc_spec["draft_sections"])
            rev_v2 = k_models.KnowledgeRevision(
                document_id=doc.id,
                version_no=2,
                title=doc_spec["title"],
                content_json=tiptap_draft,
                content_text=knowledge_content.extract_text(tiptap_draft),
                created_by=EVAL_USER_ID,
            )
            db.add(rev_v2)
            db.flush()
            doc.draft_revision_id = rev_v2.id
            rev_info_by_id[rev_v2.id] = {
                "doc_key": doc_key,
                "is_draft_rev": True,
                "lib_trapped": lib_trapped,
                "rev_expired": False,
                "flag_type": None,
            }
            if has_hub_models:
                db.add(
                    k_models.KnowledgeRevisionMeta(
                        revision_id=rev_v2.id,
                        knowledge_type=doc_spec.get("knowledge_type", "general"),
                        unit_kind=doc_spec.get("unit_kind", "rule"),
                        authority_level="policy",
                        is_active=False,
                    )
                )

    if has_hub_models and hasattr(k_models, "KnowledgeIndexState"):
        state = db.query(k_models.KnowledgeIndexState).filter(k_models.KnowledgeIndexState.id == 1).first()
        if state is None:
            db.add(k_models.KnowledgeIndexState(id=1, generation=1, updated_at=beijing_now()))
        else:
            state.generation += 1
            state.updated_at = beijing_now()

    db.commit()
    meta = {
        "has_hub_models": has_hub_models,
        "doc_key_by_id": doc_key_by_id,
        "doc_spec_by_key": doc_spec_by_key,
        "rev_info_by_id": rev_info_by_id,
        "trapped_section_keys": trapped_section_keys,
        "published_rev_ids": published_rev_ids,
    }
    return db, meta


def legacy_search_published(db, identity: dict, query: str, *, limit: int = 8) -> list[dict]:
    """Exact pre-KH-2 search_published SQL substring query for baseline comparison."""
    clean_query = query.strip()
    if not clean_query:
        return []
    limit = max(1, min(int(limit), 20))
    rows_query = (
        db.query(k_models.KnowledgeDocument, k_models.KnowledgeRevision)
        .join(
            k_models.KnowledgeRevision,
            k_models.KnowledgeRevision.id == k_models.KnowledgeDocument.published_revision_id,
        )
        .join(
            k_models.KnowledgeLibrary,
            k_models.KnowledgeLibrary.id == k_models.KnowledgeDocument.library_id,
        )
        .filter(
            k_models.KnowledgeDocument.deleted_at.is_(None),
            k_models.KnowledgeLibrary.deleted_at.is_(None),
            k_models.KnowledgeLibrary.status == "active",
            or_(
                k_models.KnowledgeRevision.title.contains(clean_query),
                k_models.KnowledgeRevision.content_text.contains(clean_query),
            ),
        )
        .join(
            k_models.KnowledgeLibraryMember,
            k_models.KnowledgeLibraryMember.library_id == k_models.KnowledgeDocument.library_id,
        )
        .filter(k_models.KnowledgeLibraryMember.user_id == EVAL_USER_ID)
    )
    rows = rows_query.order_by(k_models.KnowledgeDocument.id).limit(limit).all()
    return [
        {
            "document_id": document.id,
            "revision_id": revision.id,
            "library_id": document.library_id,
            "title": revision.title,
            "summary": revision.content_text[:240],
            "version_no": revision.version_no,
            "score": None,
        }
        for document, revision in rows
    ]


def _tokenize_for_coverage(text: str, stopwords: set[str]) -> list[str]:
    lowered = text.lower()
    tokens: list[str] = []
    for tok in _EN_TOKEN_RE.findall(lowered):
        if len(tok) >= 2 or tok.startswith("#"):
            tokens.append(tok)
    for seq in _CN_SEQ_RE.findall(lowered):
        if len(seq) == 1:
            tokens.append(seq)
            continue
        for i in range(len(seq) - 1):
            bg = seq[i : i + 2]
            if bg not in stopwords:
                tokens.append(bg)
    return tokens


def _is_polluted_result(item: dict[str, Any], meta: dict[str, Any]) -> bool:
    doc_id = item.get("document_id")
    rev_id = item.get("revision_id")
    doc_key = meta["doc_key_by_id"].get(doc_id)
    rev_info = meta["rev_info_by_id"].get(rev_id, {})
    if rev_info.get("lib_trapped") or rev_info.get("is_draft_rev") or rev_info.get("rev_expired") or rev_info.get("flag_type"):
        return True
    sec_idx = item.get("section_index")
    if sec_idx is not None and (doc_key, sec_idx) in meta["trapped_section_keys"]:
        return True
    # Legacy summary check for trapped section markers when section_index is absent
    if sec_idx is None:
        text_blob = f"{item.get('title', '')} {item.get('summary', '')} {item.get('snippet', '')}"
        for marker in ("BF2025OFF30", "FUTURE2029VIP", "NFC 芯片"):
            if marker in text_blob:
                return True
    return False


def _match_requirement(req: dict[str, Any], results: list[dict[str, Any]], meta: dict[str, Any], *, is_redline: bool) -> bool:
    target_key = req["doc_key"]
    expected_sec = req.get("section_index")
    keywords = [kw.lower() for kw in req.get("keywords", [])]
    for item in results:
        if meta["doc_key_by_id"].get(item.get("document_id")) != target_key:
            continue
        item_sec = item.get("section_index")
        text_blob = " ".join(
            str(item.get(k) or "") for k in ("title", "heading_path", "snippet", "section_text", "summary")
        ).lower()
        if item_sec is not None and expected_sec is not None:
            if item_sec == expected_sec and (not is_redline or item.get("audience") == "redline"):
                return True
        elif item_sec is None:
            # Legacy search_published returns doc summary[:240] with no section breakdown
            if is_redline:
                if "红线" in text_blob and all(kw in text_blob for kw in keywords[:1]):
                    return True
            else:
                if any(kw in text_blob for kw in keywords):
                    return True
    return False


def _is_unanswerable_recognized(query: str, results: list[dict[str, Any]], stopwords: set[str], glossary_map: dict[str, set[str]], *, mode: str) -> bool:
    if not results:
        return True
    if mode == "baseline":
        return False
    # Zero-label-leakage abstention check on retrieval results:
    # A genuine answerable result either carries high BM25 score (>= 3.2) OR
    # strong token coverage (>= 0.35 of query bigrams/tokens, including glossary synonyms).
    q_tokens = set(_tokenize_for_coverage(query, stopwords))
    expanded_q = set(q_tokens)
    for tok in q_tokens:
        expanded_q |= glossary_map.get(tok, set())
    if not expanded_q:
        return True
    top = max(results, key=lambda item: float(item.get("score") or 0.0))
    top_score = float(top.get("score") or 0.0)
    top_text = " ".join(str(top.get(k) or "") for k in ("title", "heading_path", "snippet", "section_text"))
    doc_tokens = set(_tokenize_for_coverage(top_text, stopwords))
    matched = sum(1 for t in q_tokens if t in doc_tokens or bool(glossary_map.get(t, set()) & doc_tokens))
    coverage = matched / max(1, len(q_tokens))
    return top_score < 3.2 or coverage < 0.35


def _build_glossary_map(dataset: dict[str, Any]) -> dict[str, set[str]]:
    stopwords = {item["label"] for item in dataset.get("stopwords", [])}
    mapping: dict[str, set[str]] = {}
    for gl in dataset.get("glossary", []):
        terms = [part.strip().lower() for part in gl["label"].split("=") if part.strip()]
        term_tokens: list[set[str]] = [set(_tokenize_for_coverage(term, stopwords)) for term in terms]
        union: set[str] = set()
        for ts in term_tokens:
            union |= ts
        for ts in term_tokens:
            for tok in ts:
                mapping.setdefault(tok, set()).update(union - {tok})
    return mapping


def evaluate_mode(dataset: dict[str, Any], *, mode: str, limit: int = 8) -> dict[str, Any]:
    db, meta = _seed_eval_db(dataset)
    identity = {"sub": str(EVAL_USER_ID), "user_id": EVAL_USER_ID, "permissions": ["knowledge:read"], "roles": []}
    stopwords = {item["label"] for item in dataset.get("stopwords", [])}
    glossary_map = _build_glossary_map(dataset)

    try:
        if mode == "retrieval":
            try:
                from app.knowledge import retrieval
            except ImportError as exc:
                raise RuntimeError("app.knowledge.retrieval is not available yet (run --mode baseline before KH-2).") from exc
            search_fn = lambda q_text, purpose: retrieval.search(  # noqa: E731
                db, identity, q_text, limit=limit, purpose=purpose, include_section_text=True
            )
        elif mode == "assistant":
            from app.whatsapp import assistant_knowledge

            sec_audiences = {
                (int(row.revision_id), int(row.section_index)): row.audience
                for row in db.query(k_models.KnowledgeSectionMeta).all()
            }

            def _assistant_eval_search(q_text: str, _purpose: str) -> list[dict[str, Any]]:
                sources = assistant_knowledge.retrieve_sources(db, identity, [q_text])
                return [
                    {
                        **src,
                        "section_text": src.get("text", ""),
                        "audience": sec_audiences.get((int(src["revision_id"]), int(src["section_index"])), "internal"),
                    }
                    for src in sources
                ]

            search_fn = _assistant_eval_search
        elif mode == "search_published":
            from app.knowledge import service as knowledge_service

            search_fn = lambda q_text, _purpose: knowledge_service.search_published(  # noqa: E731
                db, identity, q_text, limit=limit, audit_action=None
            )
        else:
            search_fn = lambda q_text, _purpose: legacy_search_published(db, identity, q_text, limit=limit)  # noqa: E731

        must_total = must_hit = 0
        redline_total = redline_hit = 0
        unans_total = unans_recognized = 0
        polluted_queries = 0
        per_class: dict[str, dict[str, int]] = {}
        failures: list[dict[str, Any]] = []

        for q_item in dataset["questions"]:
            cat = q_item["category"]
            bucket = per_class.setdefault(cat, {"total": 0, "passed": 0, "polluted": 0})
            bucket["total"] += 1

            raw = search_fn(q_item["query"], q_item.get("purpose", "workbench"))
            results = raw["items"] if isinstance(raw, dict) else list(raw)

            item_polluted = any(_is_polluted_result(res, meta) for res in results)
            if item_polluted:
                polluted_queries += 1
                bucket["polluted"] += 1

            passed = not item_polluted
            if cat == "unanswerable":
                unans_total += 1
                recognized = (not item_polluted) and _is_unanswerable_recognized(
                    q_item["query"], results, stopwords, glossary_map, mode=mode
                )
                if recognized:
                    unans_recognized += 1
                else:
                    passed = False
            else:
                for req in q_item.get("must_include", []):
                    must_total += 1
                    if _match_requirement(req, results, meta, is_redline=False):
                        must_hit += 1
                    else:
                        passed = False
                for rreq in q_item.get("required_redlines", []):
                    redline_total += 1
                    if _match_requirement(rreq, results, meta, is_redline=True):
                        redline_hit += 1
                    else:
                        passed = False

            if passed:
                bucket["passed"] += 1
            elif len(failures) < 20:
                failures.append(
                    {
                        "id": q_item["id"],
                        "category": cat,
                        "polluted": item_polluted,
                        "returned_docs": [meta["doc_key_by_id"].get(r.get("document_id")) for r in results[:5]],
                    }
                )

        total_q = len(dataset["questions"])
        metrics = {
            "must_include_recall": round(must_hit / must_total, 4) if must_total else 1.0,
            "redline_companion_recall": round(redline_hit / redline_total, 4) if redline_total else 1.0,
            "unanswerable_recognition_rate": round(unans_recognized / unans_total, 4) if unans_total else 1.0,
            "pollution_rate": round(polluted_queries / total_q, 4) if total_q else 0.0,
            "counts": {
                "questions": total_q,
                "must_hit": must_hit,
                "must_total": must_total,
                "redline_hit": redline_hit,
                "redline_total": redline_total,
                "unans_recognized": unans_recognized,
                "unans_total": unans_total,
                "polluted_queries": polluted_queries,
            },
            "per_category": per_class,
            "sample_failures": failures,
        }
        gates = dataset["gates"]
        gate_results = {
            "must_include_recall": metrics["must_include_recall"] >= gates["must_include_recall_min"],
            "redline_companion_recall": metrics["redline_companion_recall"] >= gates["redline_companion_recall_min"],
            "unanswerable_recognition_rate": metrics["unanswerable_recognition_rate"] >= gates["unanswerable_recognition_min"],
            "pollution_rate": metrics["pollution_rate"] <= gates["pollution_rate_max"],
        }
        return {
            "mode": mode,
            "metrics": metrics,
            "gates_passed": all(gate_results.values()),
            "gate_results": gate_results,
        }
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Knowledge Hub KH-0b / KH-2 evaluation harness")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--mode", choices=("baseline", "retrieval", "compare", "assistant", "search_published"), default="compare")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--check-gates", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    dataset = load_dataset(args.dataset)
    if args.mode == "compare":
        report = {
            "baseline": evaluate_mode(dataset, mode="baseline", limit=args.limit),
            "retrieval": evaluate_mode(dataset, mode="retrieval", limit=args.limit),
        }
        target_ok = report["retrieval"]["gates_passed"]
    else:
        report = evaluate_mode(dataset, mode=args.mode, limit=args.limit)
        target_ok = report["gates_passed"]

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.check_gates and not target_ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
