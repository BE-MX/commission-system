"""Pure-read visibility and knowledge coverage diagnosis service (KH-4)."""

from __future__ import annotations

from sqlalchemy import func, or_

from app.agent_runtime.models import AgentProfile
from app.auth.models import ArkUser
from app.auth.service import get_user_permissions, get_user_roles
from app.core.time import beijing_today, to_beijing_time
from app.invoice.catalog_specs import can_read_spec_vocabulary
from app.knowledge import access, metadata_service, retrieval, service
from app.knowledge.models import (
    KnowledgeDisclosure,
    KnowledgeDocument,
    KnowledgeLibrary,
    KnowledgeLibraryMember,
    KnowledgeRevision,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
)
from app.mcp.models import MCPToken

KNOWLEDGE_TOOL_SPECS: tuple[dict[str, str], ...] = (
    {
        "name": "list_knowledge_catalog",
        "scope": "外部 MCP · OpenClaw · 内置 Agent",
        "description": "浏览授权目录计数与文档大纲（不含托管库）",
    },
    {
        "name": "search_knowledge",
        "scope": "外部 MCP · OpenClaw · 内置 Agent",
        "description": "段落级 BM25 + 术语扩展检索与红线伴随召回",
    },
    {
        "name": "get_knowledge_section",
        "scope": "外部 MCP · OpenClaw · 内置 Agent",
        "description": "精确读取单段正文、内容哈希与同文档红线约束",
    },
    {
        "name": "get_knowledge_document",
        "scope": "仅外部 MCP · OpenClaw（内置 Agent 禁用）",
        "description": "读取外部可读完整文档正文（内部 Agent 须按段落取证）",
    },
    {
        "name": "list_product_catalog_specs",
        "scope": "外部 MCP · OpenClaw",
        "description": "只读标准品名、规格长度与单位词表（不含报价与库存）",
    },
)
KNOWLEDGE_TOOL_NAMES = frozenset(spec["name"] for spec in KNOWLEDGE_TOOL_SPECS)


def _iso_bj(value) -> str | None:
    aware = to_beijing_time(value)
    return aware.isoformat() if aware is not None else None


def _meta_dates_valid(meta, today) -> bool:
    if meta is None:
        return True
    if isinstance(meta, tuple):
        valid_from, valid_until = meta
    else:
        valid_from, valid_until = meta.valid_from, meta.valid_until
    if valid_from is not None and valid_from > today:
        return False
    if valid_until is not None and valid_until < today:
        return False
    return True


def _build_target_identity(user: ArkUser) -> dict:
    roles = get_user_roles(user)
    permissions = sorted(set(get_user_permissions(user)))
    return {
        "sub": str(user.id),
        "username": user.username,
        "roles": roles,
        "permissions": permissions,
    }


def _evaluate_library_access(
    db,
    library: KnowledgeLibrary,
    *,
    target_user: ArkUser,
    target_identity: dict,
    explicit_role: str | None,
    has_knowledge_read: bool,
) -> tuple[bool, str, str]:
    if not target_user.is_active:
        return False, "user_inactive", "目标账号已停用，无法通过 ACL 检索知识库"
    if library.managed_by is not None:
        return False, "managed_excluded", f"由 {library.managed_by} 托管，统一检索与 Agent 目录自动排除"
    if library.status != "active":
        return False, "inactive_library", f"知识库状态为 {library.status}，未纳入实时检索"
    if access.is_super_admin(target_identity) and target_user.is_active:
        return True, "super_admin", "super_admin 角色具备全库读取权限"
    if explicit_role in access.CAPABILITIES["read"]:
        if not has_knowledge_read:
            return (
                False,
                "missing_platform_read",
                f"已加入该库成员（{explicit_role}），但目标账号缺少平台权限 knowledge:read",
            )
        return True, "member", f"显式知识库成员（{explicit_role}）"
    if library.category == "company" and library.visibility == "all_readers":
        if has_knowledge_read:
            return True, "company_all_readers", "公司库已设为全员只读（all_readers），账号持有 knowledge:read"
        return False, "missing_platform_read", "公司库已设为全员只读，但目标账号缺少平台权限 knowledge:read"
    return False, "no_access", "既未加入该库成员，公司库也未设为全员只读（all_readers）"


def _channel_matrix(
    *,
    has_read: bool,
    accessible_libs: list[dict],
    disclosures_active_count: int,
    agent_profiles_with_tools: int,
    mcp_active_count: int,
) -> list[dict]:
    accessible_company = [item for item in accessible_libs if item["category"] == "company"]
    return [
        {
            "channel": "workbench_mcp",
            "label": "工作台 · 外部 MCP · OpenClaw",
            "ready": has_read and len(accessible_libs) > 0,
            "summary": (
                f"可检索 {len(accessible_libs)} 个启用库（MCP 活跃 Token {mcp_active_count} 个）"
                if has_read and accessible_libs
                else "需账号拥有 knowledge:read 且至少有 1 个可读非托管库"
            ),
            "note": "只读取当前已发布、非托管、未下架/污染且在有效期内段落",
        },
        {
            "channel": "whatsapp_assistant",
            "label": "私海聊天助手（WhatsApp Assistant）",
            "ready": has_read and len(accessible_libs) > 0,
            "summary": (
                f"与统一检索一致，可召回 {len(accessible_libs)} 个可读库"
                if has_read and accessible_libs
                else "缺少 knowledge:read 或可读知识库"
            ),
            "note": "仅内部助手参考，落库前按内容哈希复核实时 ACL 与有效期",
        },
        {
            "channel": "whatsapp_auto_reply",
            "label": "自动接管回复（KH-00）",
            "ready": disclosures_active_count > 0,
            "summary": (
                f"全局已核准对客口径 {disclosures_active_count} 段"
                if disclosures_active_count > 0
                else "尚无 active 状态对客口径，自动接管将转人工兜底"
            ),
            "note": "仅使用 active 对客口径及同主题必带红线（不受个人成员配置影响）",
        },
        {
            "channel": "agent_runtime",
            "label": "内置 Agent（订单助手 / 复购风险）",
            "ready": has_read and len(accessible_libs) > 0 and agent_profiles_with_tools > 0,
            "summary": (
                f"{agent_profiles_with_tools} 个启用 Agent 版本已配置段落级知识工具"
                if agent_profiles_with_tools > 0 and has_read and accessible_libs
                else "需已激活包含知识工具的 Agent Profile 且运行人具备库权限"
            ),
            "note": "执行时校验调用人 ACL，禁用整篇读取工具，客户判断须附至少一条 fact:* 证据",
        },
        {
            "channel": "mail_outreach",
            "label": "外贸开发信（Mail Outreach）",
            "ready": has_read and len(accessible_company) > 0,
            "summary": (
                f"可引用 {len(accessible_company)} 个可读公司库（已排除托管公告库）"
                if has_read and accessible_company
                else "需对至少 1 个非托管公司库具备可读权限"
            ),
            "note": "按开发信语境检索相关段落，批准/发送前仅复核实际引用的段落",
        },
    ]


def get_visibility_diagnosis(
    db,
    identity: dict,
    *,
    target_user_id: int | None = None,
    user_query: str | None = None,
) -> dict:
    """Return a pure-read visibility, ACL, and 12-category coverage report for an admin."""
    service._require_platform(identity, "knowledge:admin")
    today = beijing_today()
    resolved_user_id = int(target_user_id or access.user_id(identity))
    target = (
        db.query(ArkUser)
        .filter(ArkUser.id == resolved_user_id, ArkUser.deleted_at.is_(None))
        .first()
    )
    if target is None:
        raise service.NotFoundError("user not found")

    target_identity = _build_target_identity(target)
    has_knowledge_read = bool(target.is_active and access.has_platform(target_identity, "knowledge:read"))
    has_catalog_specs = bool(target.is_active and can_read_spec_vocabulary(target_identity))

    clean_user_query = (user_query or "").strip()
    user_stmt = db.query(ArkUser).filter(ArkUser.is_active.is_(True), ArkUser.deleted_at.is_(None))
    if clean_user_query:
        escaped_q = clean_user_query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped_q}%"
        user_stmt = user_stmt.filter(
            or_(
                ArkUser.username.ilike(pattern, escape="\\"),
                ArkUser.real_name.ilike(pattern, escape="\\"),
                ArkUser.okki_department_name.ilike(pattern, escape="\\"),
            )
        )
    user_rows = (
        user_stmt
        .order_by(ArkUser.id.asc())
        .limit(300)
        .all()
    )
    users_out = [
        {
            "id": row.id,
            "username": row.username,
            "real_name": row.real_name,
            "department": row.okki_department_name,
            "is_active": bool(row.is_active),
        }
        for row in user_rows
    ]
    if not clean_user_query and all(item["id"] != target.id for item in users_out):
        users_out.insert(
            0,
            {
                "id": target.id,
                "username": target.username,
                "real_name": target.real_name,
                "department": target.okki_department_name,
                "is_active": bool(target.is_active),
            },
        )

    libs = (
        db.query(KnowledgeLibrary)
        .filter(KnowledgeLibrary.deleted_at.is_(None))
        .order_by(KnowledgeLibrary.category.asc(), KnowledgeLibrary.id.asc())
        .all()
    )
    target_member_roles = {
        lib_id: role
        for lib_id, role in (
            db.query(KnowledgeLibraryMember.library_id, KnowledgeLibraryMember.role)
            .filter(KnowledgeLibraryMember.user_id == target.id)
            .all()
        )
    }
    member_counts = {
        lib_id: int(count or 0)
        for lib_id, count in (
            db.query(KnowledgeLibraryMember.library_id, func.count(KnowledgeLibraryMember.id))
            .group_by(KnowledgeLibraryMember.library_id)
            .all()
        )
    }

    live_doc_rows = (
        db.query(
            KnowledgeDocument.library_id.label("library_id"),
            KnowledgeRevision.id.label("revision_id"),
            KnowledgeRevisionMeta.knowledge_type.label("knowledge_type"),
        )
        .join(
            KnowledgeRevision,
            (KnowledgeRevision.id == KnowledgeDocument.published_revision_id)
            & (KnowledgeRevision.document_id == KnowledgeDocument.id),
        )
        .join(KnowledgeLibrary, KnowledgeLibrary.id == KnowledgeDocument.library_id)
        .outerjoin(KnowledgeRevisionMeta, KnowledgeRevisionMeta.revision_id == KnowledgeRevision.id)
        .filter(*retrieval.published_document_liveness_clauses(today, include_managed=True))
        .all()
    )
    live_rev_ids = [row.revision_id for row in live_doc_rows]

    valid_section_counts_by_rev: dict[int, int] = {}
    if live_rev_ids:
        sec_meta_map: dict[tuple[int, int], tuple] = {
            (rev_id, sec_idx): (valid_from, valid_until)
            for rev_id, sec_idx, valid_from, valid_until in db.query(
                KnowledgeSectionMeta.revision_id,
                KnowledgeSectionMeta.section_index,
                KnowledgeSectionMeta.valid_from,
                KnowledgeSectionMeta.valid_until,
            )
            .filter(KnowledgeSectionMeta.revision_id.in_(live_rev_ids))
            .all()
        }
        sec_pairs = (
            db.query(KnowledgeSection.revision_id, KnowledgeSection.section_index)
            .filter(
                KnowledgeSection.revision_id.in_(live_rev_ids),
                KnowledgeSection.chunk_no == 0,
            )
            .all()
        )
        for rev_id, sec_idx in sec_pairs:
            if _meta_dates_valid(sec_meta_map.get((rev_id, sec_idx)), today):
                valid_section_counts_by_rev[rev_id] = valid_section_counts_by_rev.get(rev_id, 0) + 1

    docs_count_by_lib: dict[int, int] = {}
    sections_count_by_lib: dict[int, int] = {}
    for row in live_doc_rows:
        docs_count_by_lib[row.library_id] = docs_count_by_lib.get(row.library_id, 0) + 1
        sections_count_by_lib[row.library_id] = (
            sections_count_by_lib.get(row.library_id, 0)
            + valid_section_counts_by_rev.get(row.revision_id, 0)
        )

    caller_is_super_admin = access.is_super_admin(identity)
    caller_admin_lib_ids: set[int] = set()
    if not caller_is_super_admin:
        caller_admin_lib_ids = {
            lib_id
            for (lib_id,) in db.query(KnowledgeLibraryMember.library_id)
            .filter(
                KnowledgeLibraryMember.user_id == access.user_id(identity),
                KnowledgeLibraryMember.role == "admin",
            )
            .all()
        }

    libraries_out: list[dict] = []
    for lib in libs:
        explicit_role = target_member_roles.get(lib.id)
        accessible, access_mode, reason = _evaluate_library_access(
            db,
            lib,
            target_user=target,
            target_identity=target_identity,
            explicit_role=explicit_role,
            has_knowledge_read=has_knowledge_read,
        )
        is_admin_of_lib = caller_is_super_admin or (lib.id in caller_admin_lib_ids)
        libraries_out.append({
            "id": lib.id,
            "name": lib.name,
            "category": lib.category,
            "visibility": lib.visibility,
            "status": lib.status,
            "managed_by": lib.managed_by,
            "searchable_by_agent": bool(lib.managed_by is None and lib.status == "active"),
            "accessible": accessible,
            "access_mode": access_mode,
            "reason": reason,
            "member_role": explicit_role,
            "member_count": member_counts.get(lib.id, 0),
            "published_doc_count": docs_count_by_lib.get(lib.id, 0),
            "section_count": sections_count_by_lib.get(lib.id, 0),
            "can_toggle_visibility": bool(
                lib.managed_by is None
                and lib.category == "company"
                and lib.status == "active"
                and is_admin_of_lib
            ),
            "can_add_member": bool(
                lib.managed_by is None
                and lib.status == "active"
                and target.is_active
                and explicit_role is None
                and not accessible
                and is_admin_of_lib
            ),
        })

    accessible_library_ids = {item["id"] for item in libraries_out if item["accessible"]}
    managed_library_ids = {lib.id for lib in libs if lib.managed_by is not None}

    disclosure_counts_by_rev: dict[tuple[int, str], int] = {}
    if live_rev_ids:
        disc_rows = (
            db.query(
                KnowledgeDisclosure.revision_id,
                KnowledgeDisclosure.status,
                func.count(KnowledgeDisclosure.id),
            )
            .filter(
                KnowledgeDisclosure.revision_id.in_(live_rev_ids),
                KnowledgeDisclosure.status.in_(("active", "needs_review")),
            )
            .group_by(KnowledgeDisclosure.revision_id, KnowledgeDisclosure.status)
            .all()
        )
        for rev_id, disc_status, count in disc_rows:
            disclosure_counts_by_rev[(rev_id, disc_status)] = int(count or 0)

    dict_categories = metadata_service.load_prompt_enum_domains(db).get("knowledge_type", [])
    cat_stats: dict[str, dict[str, int]] = {
        item["code"]: {
            "total_docs": 0,
            "visible_docs": 0,
            "total_sections": 0,
            "visible_sections": 0,
            "active_disclosures": 0,
            "pending_disclosures": 0,
        }
        for item in dict_categories
    }
    unclassified_doc_count = 0
    total_non_managed_docs = 0
    visible_non_managed_docs = 0
    total_non_managed_sections = 0
    visible_non_managed_sections = 0
    global_active_disclosures = 0

    for row in live_doc_rows:
        if row.library_id in managed_library_ids:
            continue
        total_non_managed_docs += 1
        sec_cnt = valid_section_counts_by_rev.get(row.revision_id, 0)
        total_non_managed_sections += sec_cnt
        is_visible = row.library_id in accessible_library_ids
        if is_visible:
            visible_non_managed_docs += 1
            visible_non_managed_sections += sec_cnt
        active_disc = disclosure_counts_by_rev.get((row.revision_id, "active"), 0)
        pending_disc = disclosure_counts_by_rev.get((row.revision_id, "needs_review"), 0)
        global_active_disclosures += active_disc

        ktype = row.knowledge_type
        if not ktype or ktype not in cat_stats:
            unclassified_doc_count += 1
            continue
        bucket = cat_stats[ktype]
        bucket["total_docs"] += 1
        bucket["total_sections"] += sec_cnt
        bucket["active_disclosures"] += active_disc
        bucket["pending_disclosures"] += pending_disc
        if is_visible:
            bucket["visible_docs"] += 1
            bucket["visible_sections"] += sec_cnt

    categories_out: list[dict] = []
    covered_category_count = 0
    for item in dict_categories:
        code = item["code"]
        bucket = cat_stats[code]
        if bucket["total_docs"] == 0:
            coverage_status = "gap"
            gap_hint = "知识库中尚无该类已发布文档，需要补齐沉淀"
        elif bucket["visible_docs"] == 0:
            coverage_status = "blocked_by_acl"
            gap_hint = f"已有 {bucket['total_docs']} 篇发布文档，但目标账号均无库读权限"
        elif bucket["active_disclosures"] == 0 and bucket["pending_disclosures"] > 0:
            coverage_status = "needs_disclosure_review"
            gap_hint = f"账号可见 {bucket['visible_docs']} 篇，但有 {bucket['pending_disclosures']} 段对客口径待核准"
        else:
            coverage_status = "covered"
            gap_hint = f"已覆盖 {bucket['visible_docs']} 篇 / {bucket['visible_sections']} 段"
        if bucket["visible_docs"] > 0:
            covered_category_count += 1
        categories_out.append({
            "code": code,
            "label": item["label"],
            **bucket,
            "coverage_status": coverage_status,
            "gap_hint": gap_hint,
        })

    token_rows = (
        db.query(MCPToken)
        .filter(MCPToken.user_id == target.id)
        .order_by(MCPToken.is_active.desc(), MCPToken.last_used_at.desc(), MCPToken.id.desc())
        .all()
    )
    active_tokens = [row for row in token_rows if row.is_active]
    used_times = [row.last_used_at for row in token_rows if row.last_used_at is not None]
    mcp_tokens_out = {
        "active_count": len(active_tokens),
        "revoked_count": len(token_rows) - len(active_tokens),
        "last_used_at": _iso_bj(max(used_times)) if used_times else None,
        "tokens": [
            {
                "id": row.id,
                "label": row.label or f"Token #{row.id}",
                "is_active": bool(row.is_active),
                "last_used_at": _iso_bj(row.last_used_at),
                "created_at": _iso_bj(row.created_at),
            }
            for row in token_rows
        ],
    }

    profile_rows = (
        db.query(AgentProfile)
        .filter(AgentProfile.status == "active")
        .order_by(AgentProfile.profile_key.asc(), AgentProfile.version.desc())
        .all()
    )
    agent_profiles_out = []
    for row in profile_rows:
        allowlist = list(row.tool_allowlist or [])
        k_tools = [name for name in allowlist if name in KNOWLEDGE_TOOL_NAMES]
        agent_profiles_out.append({
            "profile_key": row.profile_key,
            "version": row.version,
            "name": row.name,
            "runtime": row.runtime,
            "mode": row.mode,
            "knowledge_tools": k_tools,
            "has_full_doc_tool": "get_knowledge_document" in allowlist,
            "all_tools_count": len(allowlist),
        })

    tools_out = []
    for spec in KNOWLEDGE_TOOL_SPECS:
        name = spec["name"]
        enabled = has_catalog_specs if name == "list_product_catalog_specs" else has_knowledge_read
        tools_out.append({
            **spec,
            "permitted_for_user": enabled,
            "reason": (
                "账号具备对应读取权限"
                if enabled
                else (
                    "账号缺少 invoice:read / invoice:write / invoice_price:read"
                    if name == "list_product_catalog_specs"
                    else "账号缺少 knowledge:read"
                )
            ),
        })

    agent_profiles_with_tools = sum(1 for item in agent_profiles_out if item["knowledge_tools"])
    active_searchable_libs = [item for item in libraries_out if item["searchable_by_agent"]]
    accessible_libs = [item for item in libraries_out if item["accessible"]]
    channels_out = _channel_matrix(
        has_read=has_knowledge_read,
        accessible_libs=accessible_libs,
        disclosures_active_count=global_active_disclosures,
        agent_profiles_with_tools=agent_profiles_with_tools,
        mcp_active_count=mcp_tokens_out["active_count"],
    )

    return {
        "as_of_date": today.isoformat(),
        "target_user": {
            "id": target.id,
            "username": target.username,
            "real_name": target.real_name,
            "department": target.okki_department_name,
            "is_active": bool(target.is_active),
            "roles": target_identity["roles"],
            "permissions": target_identity["permissions"],
            "has_knowledge_read": has_knowledge_read,
            "has_knowledge_write": bool(target.is_active and access.has_platform(target_identity, "knowledge:write")),
            "has_knowledge_admin": bool(target.is_active and access.has_platform(target_identity, "knowledge:admin")),
        },
        "users": users_out,
        "summary": {
            "accessible_library_count": len(accessible_libs),
            "total_active_library_count": len(active_searchable_libs),
            "managed_library_count": len(managed_library_ids),
            "visible_doc_count": visible_non_managed_docs,
            "total_doc_count": total_non_managed_docs,
            "visible_section_count": visible_non_managed_sections,
            "total_section_count": total_non_managed_sections,
            "unclassified_doc_count": unclassified_doc_count,
            "covered_category_count": covered_category_count,
            "total_category_count": len(categories_out),
            "active_mcp_token_count": mcp_tokens_out["active_count"],
            "agent_profile_with_knowledge_count": agent_profiles_with_tools,
            "total_agent_profile_count": len(agent_profiles_out),
        },
        "libraries": libraries_out,
        "categories": categories_out,
        "tools": tools_out,
        "mcp_tokens": mcp_tokens_out,
        "agent_profiles": agent_profiles_out,
        "channels": channels_out,
    }
