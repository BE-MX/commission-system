"""Agent acquisition endpoints scoped to search and unified research tasks."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.response import ok, page_result
from app.customer import outreach_service
from app.customer.access_service import CustomerAccessDenied, require_customer_access
from app.core.time import beijing_today
from app.knowledge import catalog as knowledge_catalog, service as knowledge_service
from app.knowledge.models import KnowledgeLibrary, KnowledgeRevisionFlag, KnowledgeRevisionMeta
from app.sales_automation import public_pool_service, service, enrichment_service
from app.sales_automation.dependencies import require_sales_agent, require_sales_agent_for_identity_write
from app.sales_automation.private_research_policy import (
    LEGACY_ENRICHMENT_POLICY, PRIVATE_RESEARCH_POLICY, PRIVATE_RESEARCH_RESULT, is_private_research_v2,
)
from app.sales_automation.router import _call, _iso, _job, _research_task, _user_id
from app.sales_automation.schemas import (
    AgentClaim,
    AgentFailure,
    AgentLease,
    CandidateBatch,
    PublicPoolIndustryGateSubmit,
    PublicPoolResearchSubmit,
    ResearchFactBatch,
    ResearchToolBind,
    ResearchToolStatus,
    ResearchToolSubmit,
)


router = APIRouter()


def _knowledge_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except knowledge_service.KnowledgeError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


def _validate_knowledge_references(db: Session, agent: dict, references: list[dict]) -> None:
    today = beijing_today()
    for reference in references:
        try:
            document_id = int(reference["document_id"])
            revision_id = int(reference["revision_id"])
            version_no = int(reference["version_no"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(422, "企业知识库引用格式无效") from exc
        raw_section_index = reference.get("section_index")
        raw_content_hash = reference.get("content_hash")
        if (raw_section_index is None) != (raw_content_hash is None):
            raise HTTPException(422, "段落级知识引用必须同时提供 section_index 和 content_hash")

        if raw_section_index is not None:
            row = _knowledge_call(
                knowledge_service.get_document_section,
                db,
                agent,
                document_id,
                int(raw_section_index),
                exclude_managed=True,
                audit_action="sales_agent_research_reference",
            )
            if (
                row["revision_id"] != revision_id
                or row["version_no"] != version_no
                or row["content_hash"] != str(raw_content_hash)
            ):
                raise HTTPException(409, "企业知识库引用版本或段落内容已变化，请重新读取后提交")
        else:
            row = _knowledge_call(
                knowledge_service.get_published_document,
                db,
                agent,
                document_id,
                audit_action="sales_agent_research_reference",
            )
            if row["revision_id"] != revision_id or row["version_no"] != version_no:
                raise HTTPException(409, "企业知识库引用版本已变化，请重新读取后提交")
            flagged = db.query(KnowledgeRevisionFlag.id).filter(
                KnowledgeRevisionFlag.revision_id == revision_id,
                KnowledgeRevisionFlag.flag.in_(("withdrawn", "tainted")),
            ).first()
            if flagged is not None:
                raise HTTPException(409, "引用的企业知识修订已下架或被标记异常")
            rev_meta = db.query(KnowledgeRevisionMeta).filter(
                KnowledgeRevisionMeta.revision_id == revision_id
            ).first()
            if rev_meta is not None:
                if (rev_meta.valid_from is not None and rev_meta.valid_from > today) or (
                    rev_meta.valid_until is not None and rev_meta.valid_until < today
                ):
                    raise HTTPException(409, "引用的企业知识已不在有效期内")

        library = db.query(KnowledgeLibrary).filter(
            KnowledgeLibrary.id == row.get("library_id"),
            KnowledgeLibrary.status == "active",
            KnowledgeLibrary.deleted_at.is_(None),
            KnowledgeLibrary.managed_by.is_(None),
        ).one_or_none()
        if library is None or library.category != "company":
            raise HTTPException(409, "共享客户研究只能引用非托管公司级知识库")


def _research_context(db: Session, task_id: int, *, private_lease=False) -> dict:
    detail = _call(public_pool_service.get_task_detail, db, task_id)
    task = detail["task"]
    customer = detail["customer"]
    private = is_private_research_v2(task)
    if task.research_policy_version == PRIVATE_RESEARCH_POLICY and (not private or not private_lease):
        return {
            "research_task_id": task.id,
            "execution_contract": "external_research_run_v1",
            "task_status": task.task_status,
            "gate_status": task.gate_status,
            "task_type": task.task_type,
            "customer_id": task.logical_customer_id,
            "policy_version": task.research_policy_version,
            "requires_lease_for_context": True,
        }
    input_snapshot = dict(task.input_snapshot or {})
    if "customer_id" in input_snapshot:
        input_snapshot["customer_id"] = task.logical_customer_id
    context = {
        "research_task_id": task.id,
        "execution_contract": "external_research_run_v1",
        "task_status": task.task_status,
        "gate_status": task.gate_status,
        "customer_id": task.logical_customer_id,
        "task_type": task.task_type,
        "tier": task.tier,
        "policy_version": task.research_policy_version,
        "input_hash": public_pool_service.research_input_hash(task),
        "input_snapshot": input_snapshot,
        "customer": {
            "customer_id": customer.id,
            "customer_code": customer.customer_code,
            "display_name": customer.display_name,
            "canonical_company_name": customer.canonical_company_name,
            "identity_status": customer.identity_status,
            "relationship_stage": customer.relationship_stage,
        },
        "fact_contract": enrichment_service.research_fact_contract(private=private),
        "gap_contract": {
            "schema_version": "research_gap_v1",
            "allowed_policy": LEGACY_ENRICHMENT_POLICY,
            "rules": ["Only an uncertain industry gate with zero facts in this Run may finish with an evidence gap.",
                      "Use the current input_hash, a gap_reason and missing_information; never submit claims or citations.",
                      "An evidence gap does not verify identity, change the customer profile or authorize outreach."],
        },
        "research_rules": {
            "identity_boundary": "仅围绕商业身份和公开业务证据调查；主体不明时保留待识别，不拼接同名主体资料",
            "industry_gate": "先验证业务相关性；明确无关时停止，不猜联系方式、不生成触达草稿或正向成交分",
            "output_language": "研究摘要、结论与门控理由一律使用简体中文撰写；公司名、产品名等专有名词保留原文",
            "required_evidence": ["source_record", "captured_at", "confidence"],
            "task_request": input_snapshot.get("research_request"),
            "forbidden": ["猜测邮箱", "个人社会关系调查", "无来源事实", "跨客户读取", "直接触达"],
        },
    }

    if private:
        context.pop("gap_contract")
        context["result_contract"] = {"schema_version": PRIVATE_RESEARCH_RESULT}
        context["research_rules"] = {
            "identity_boundary": "可用个人姓名、邮箱、账号和昵称检索公开来源，区分同名主体并核实归属。",
            "industry_gate": "先用免费网页核实相关性，主体待识别可用 uncertain 门控后继续。",
            "output_language": "简体中文；专有名词保留原文。",
            "task_request": input_snapshot.get("research_request"),
            "forbidden": ["无来源事实", "外传订单和方舟内部资料", "跨客户读取", "直接触达"],
        }
    return context


@router.get("/agent/knowledge/catalog")
def get_agent_knowledge_catalog(
    knowledge_types: list[str] | None = Query(default=None),
    markets: list[str] | None = Query(default=None),
    include_sections: bool = Query(default=False),
    max_docs: int = Query(default=200, ge=1, le=200),
    cursor: str | None = Query(default=None, max_length=32),
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    data = _knowledge_call(
        knowledge_catalog.list_catalog,
        db,
        agent,
        library_category="company",
        knowledge_types=knowledge_types,
        markets=markets,
        include_sections=include_sections,
        max_docs=max_docs,
        cursor=cursor,
    )
    return ok(knowledge_service.fit_agent_knowledge_payload(data, max_bytes=24_000))


@router.get("/agent/knowledge/search")
def search_agent_knowledge(
    q: str = Query(..., min_length=1, max_length=128),
    limit: int = Query(10, ge=1, le=20),
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
    knowledge_types: Annotated[list[str] | None, Query()] = None,
    markets: Annotated[list[str] | None, Query()] = None,
):
    data = _knowledge_call(
        knowledge_service.search_sections,
        db,
        agent,
        q,
        library_category="company",
        knowledge_types=knowledge_types,
        markets=markets,
        top_k=limit,
        audit_action="sales_agent_knowledge_search",
    )
    return ok(knowledge_service.fit_agent_knowledge_payload(data, max_bytes=16_000))


@router.get("/agent/knowledge/sections")
def get_agent_knowledge_section(
    document_id: int = Query(..., gt=0),
    section_index: int = Query(..., ge=0),
    revision_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _knowledge_call(
        knowledge_service.get_document_section,
        db,
        agent,
        document_id,
        section_index,
        revision_id=revision_id,
        exclude_managed=True,
        require_library_category="company",
        audit_action="sales_agent_knowledge_read",
    )
    fitted = knowledge_service.fit_agent_knowledge_payload({"section": row}, max_bytes=16_000)
    return ok(fitted["section"])


@router.get("/agent/knowledge/documents/{document_id}")
def get_agent_knowledge_document(
    document_id: int,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
    outline_only: Annotated[bool, Query()] = False,
):
    row = _knowledge_call(
        knowledge_service.get_published_document,
        db,
        agent,
        document_id,
        audit_action="sales_agent_knowledge_read",
        exclude_managed=True,
        outline_only=outline_only,
        require_library_category="company",
    )
    fitted = knowledge_service.fit_agent_knowledge_payload({"document": row}, max_bytes=32_000)
    return ok(fitted["document"])


@router.get("/agent/research-tasks")
def list_agent_research_tasks(
    page: int = Query(1, ge=1),
    include_private_v2: bool = Query(False),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _agent=Depends(require_sales_agent),
):
    rows, total = public_pool_service.list_claimable_tasks(db, page, page_size, include_private_v2=include_private_v2)
    return ok(page_result([_research_task(row) for row in rows], total, page, page_size))


@router.get("/agent/customers/{customer_id}/outreach-context")
def get_agent_customer_outreach_context(
    customer_id: int,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    try:
        access = require_customer_access(
            db,
            customer_id=customer_id,
            user=agent,
            action_permissions={"customer:read", "customer:read_all", "customer:admin"},
            manage_permissions={"customer:read_all", "customer:admin"},
            allow_public_pool=False,
        )
    except CustomerAccessDenied:
        raise HTTPException(404, "CUSTOMER_NOT_FOUND_OR_FORBIDDEN") from None
    return ok(_call(outreach_service.get_outreach_context, db, access))


@router.get("/agent/research-tasks/{task_id}/context")
def get_agent_research_context(
    task_id: int,
    db: Session = Depends(get_db),
    _agent=Depends(require_sales_agent),
):
    return ok(_research_context(db, task_id))


@router.post("/agent/research-tasks/{task_id}/context")
def get_leased_research_context(
    task_id: int,
    payload: AgentLease,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    _call(public_pool_service._leased_task, db, task_id, _user_id(agent), payload.agent_id, payload.lease_token)
    return ok(_research_context(db, task_id, private_lease=True))


@router.post("/agent/research-tasks/{task_id}/claim")
def claim_agent_research_task(
    task_id: int,
    payload: AgentClaim,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row, token = _call(
        public_pool_service.claim_task,
        db,
        task_id,
        _user_id(agent),
        payload.agent_id,
        external_run=True,
        supports_private_v2=payload.supports_private_v2,
    )
    return ok({
        "research_task_id": row.id,
        "agent_run_id": row.agent_run_id,
        "customer_id": row.logical_customer_id,
        "lease_token": token,
        "lease_generation": row.lease_generation,
        "policy_version": row.research_policy_version,
        "lease_expires_at": _iso(row.lease_expires_at),
        "input_hash": public_pool_service.research_input_hash(row),
    })


@router.post("/agent/research-tasks/{task_id}/heartbeat")
def heartbeat_agent_research_task(
    task_id: int,
    payload: AgentLease,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _call(
        public_pool_service.heartbeat_task,
        db,
        task_id,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
    )
    return ok({"research_task_id": row.id, "lease_expires_at": _iso(row.lease_expires_at)})


@router.post("/agent/research-tasks/{task_id}/industry-gate")
def submit_agent_industry_gate(
    task_id: int,
    payload: PublicPoolIndustryGateSubmit,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _call(
        public_pool_service.submit_industry_gate,
        db,
        task_id,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
        payload.industry_relevance,
        payload.reason,
        business_type=payload.business_type,
    )
    return ok({
        "research_task_id": row.id,
        "customer_id": row.logical_customer_id,
        "task_status": row.task_status,
        "gate_status": row.gate_status,
    })


@router.post("/agent/research-tasks/{task_id}/facts")
def append_agent_research_facts(
    task_id: int,
    payload: ResearchFactBatch,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    from app.sales_automation.research_run_service import append_facts
    return ok(_call(append_facts, db, task_id, _user_id(agent), payload.agent_id,
                    payload.lease_token, payload.agent_run_id, payload.facts))


ResearchTool = Literal["username_scan", "monid"]


@router.post("/agent/research-tasks/{task_id}/tools/{tool}/submit")
def submit_research_tool_call(
    task_id: int,
    tool: ResearchTool,
    payload: ResearchToolSubmit,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    from app.sales_automation.research_tools_service import submit_call

    return ok(_call(
        submit_call, db, task_id, _user_id(agent), payload.agent_id, payload.lease_token,
        payload.agent_run_id, tool=tool, operation=payload.operation, target=payload.target,
        idempotency_key=payload.idempotency_key, gap=payload.gap, maigret_call_id=payload.maigret_call_id,
        free_search=payload.free_search.model_dump() if payload.free_search else None,
    ))


@router.post("/agent/research-tasks/{task_id}/tools/{tool}/status")
def get_research_tool_call(
    task_id: int,
    tool: ResearchTool,
    payload: ResearchToolStatus,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    from app.sales_automation.research_tools_service import get_call

    return ok(_call(
        get_call, db, task_id, _user_id(agent), payload.agent_id, payload.lease_token,
        payload.agent_run_id, tool=tool, call_id=payload.call_id,
    ))


@router.post("/agent/research-tasks/{task_id}/tools/{tool}/bind")
def bind_research_tool_evidence(
    task_id: int,
    tool: ResearchTool,
    payload: ResearchToolBind,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    from app.sales_automation.research_tools_service import bind_call

    return ok(_call(
        bind_call, db, task_id, _user_id(agent), payload.agent_id, payload.lease_token,
        payload.agent_run_id, tool=tool, call_id=payload.call_id, candidate_ids=payload.candidate_ids,
    ))


@router.post("/agent/research-tasks/{task_id}/complete")
def complete_agent_research_task(
    task_id: int,
    payload: PublicPoolResearchSubmit,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    result_json = payload.result_json.model_dump(mode="json")
    references = result_json.get("knowledge_references") or []
    if references:
        _validate_knowledge_references(db, agent, references)
    row = _call(
        public_pool_service.complete_task_research,
        db,
        task_id,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
        result_json,
        agent_run_id=payload.agent_run_id,
        data_classification=payload.data_classification,
        visibility_scope=payload.visibility_scope,
    )
    return ok({
        "research_task_id": row.id,
        "customer_id": row.logical_customer_id,
        "task_status": row.task_status,
        "result_review_status": row.result_review_status,
        "evidence_fact_ids": row.evidence_fact_ids or [],
    })


@router.post("/agent/research-tasks/{task_id}/fail")
def fail_agent_research_task(
    task_id: int,
    payload: AgentFailure,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _call(
        public_pool_service.fail_task,
        db,
        task_id,
        payload.error_code,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
    )
    return ok({
        "research_task_id": row.id,
        "customer_id": row.logical_customer_id,
        "task_status": row.task_status,
    })


@router.get("/agent/search-jobs")
def list_agent_jobs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    _agent=Depends(require_sales_agent),
):
    rows, total = service.list_claimable_search_jobs(db, page, page_size)
    return ok(page_result([_job(row) for row in rows], total, page, page_size))


@router.get("/agent/search-jobs/{job_id}/context")
def get_agent_context(
    job_id: int,
    db: Session = Depends(get_db),
    _agent=Depends(require_sales_agent),
):
    row = _call(service.get_search_job, db, job_id)
    return ok({
        "job_id": row.id,
        "criteria_json": row.criteria_json or {},
        "profile_snapshot": row.profile_snapshot or {},
        "policy_version": row.policy_version,
        "profile_snapshot_hash": row.profile_snapshot_hash,
        "output_contract": {
            "identifier": "customer_id",
            "source_record_first": True,
            "company_name_nullable": True,
        },
    })


@router.post("/agent/search-jobs/{job_id}/claim")
def claim_search_job(
    job_id: int,
    payload: AgentClaim,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row, token = _call(service.claim_search_job, db, job_id, _user_id(agent), payload.agent_id)
    return ok({
        "job_id": row.id,
        "lease_token": token,
        "lease_expires_at": _iso(row.lease_expires_at),
        "attempt_count": row.attempt_count,
    })


@router.post("/agent/search-jobs/{job_id}/heartbeat")
def heartbeat_search_job(
    job_id: int,
    payload: AgentLease,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _call(
        service.heartbeat_search_job,
        db,
        job_id,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
    )
    return ok({"job_id": row.id, "lease_expires_at": _iso(row.lease_expires_at)})


@router.post("/agent/search-jobs/{job_id}/candidates")
def submit_candidates(
    job_id: int,
    payload: CandidateBatch,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent_for_identity_write),
):
    summary = _call(
        service.ingest_candidates,
        db,
        job_id,
        payload.candidates,
        payload.request_key,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
    )
    return ok({"job_id": job_id, **summary})


@router.post("/agent/search-jobs/{job_id}/complete")
def complete_search_job(
    job_id: int,
    payload: AgentLease,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _call(
        service.complete_search_job,
        db,
        job_id,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
    )
    return ok({"job_id": row.id, "status": row.status})


@router.post("/agent/search-jobs/{job_id}/fail")
def fail_search_job(
    job_id: int,
    payload: AgentFailure,
    db: Session = Depends(get_db),
    agent=Depends(require_sales_agent),
):
    row = _call(
        service.fail_search_job,
        db,
        job_id,
        payload.error_code,
        _user_id(agent),
        payload.agent_id,
        payload.lease_token,
    )
    return ok({"job_id": row.id, "status": row.status})


__all__ = ["router"]
