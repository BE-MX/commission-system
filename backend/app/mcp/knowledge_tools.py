"""Published-only, ACL-enforced knowledge catalog and section tools for authenticated agents (KH-3)."""

import json
from contextlib import contextmanager

from mcp.server.fastmcp import Context
from pydantic import BaseModel, ConfigDict, Field

from app.core.database import SessionLocal
from app.knowledge import catalog, service
from app.mcp.auth import MCPAuthError, require_identity

MAX_MCP_KNOWLEDGE_BYTES = 12_000
MAX_MCP_DOCUMENT_BYTES = 24_000
AGENT_RUN_CATALOG_MAX_DOCS = 30


class KnowledgeCatalogInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    library_ids: list[int] | None = Field(default=None, max_length=20, description="库ID筛选")
    knowledge_types: list[str] | None = Field(default=None, max_length=12, description="分类编码")
    markets: list[str] | None = Field(default=None, max_length=12, description="市场筛选")
    include_sections: bool = Field(default=False, description="含段落大纲")
    max_docs: int = Field(default=200, ge=1, le=200, description="文档上限")
    cursor: str | None = Field(default=None, max_length=32, description="分页游标")


class KnowledgeSearchInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(min_length=1, max_length=128, description="检索词")
    limit: int = Field(default=8, ge=1, le=20, description="条数<=20")
    library_ids: list[int] | None = Field(default=None, max_length=20, description="库ID筛选")
    knowledge_types: list[str] | None = Field(default=None, max_length=12, description="分类编码")
    audiences: list[str] | None = Field(default=None, max_length=4, description="受众筛选")
    markets: list[str] | None = Field(default=None, max_length=12, description="市场筛选")


class KnowledgeSectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: int = Field(gt=0, description="文档ID")
    section_index: int = Field(ge=0, description="段落号")
    revision_id: int | None = Field(default=None, gt=0, description="修订号")


class KnowledgeDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: int = Field(gt=0, description="文档ID")
    outline_only: bool = Field(default=False, description="仅大纲")


@contextmanager
def _session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


_OK_ENVELOPE_OVERHEAD = len(json.dumps({"ok": True, "data": {}}, ensure_ascii=False).encode("utf-8"))


def _ok(data: dict) -> str:
    return _json({"ok": True, "data": data})


def _fit_ok(data: dict, *, max_bytes: int) -> str:
    inner_budget = max(256, max_bytes - _OK_ENVELOPE_OVERHEAD)
    fitted = service.fit_agent_knowledge_payload(data, max_bytes=inner_budget)
    encoded = _ok(fitted)
    while len(encoded.encode("utf-8")) > max_bytes and inner_budget > 256:
        overflow = len(encoded.encode("utf-8")) - max_bytes
        inner_budget = max(256, inner_budget - max(overflow, 16))
        fitted = service.fit_agent_knowledge_payload(fitted, max_bytes=inner_budget)
        encoded = _ok(fitted)
    return encoded


def _catalog(
    db,
    identity: dict,
    *,
    library_ids: list[int] | None = None,
    knowledge_types: list[str] | None = None,
    markets: list[str] | None = None,
    include_sections: bool = False,
    max_docs: int = 200,
    cursor: str | None = None,
) -> str:
    try:
        effective_max_docs = int(max_docs)
        if identity.get("_agent_run"):
            effective_max_docs = min(effective_max_docs, AGENT_RUN_CATALOG_MAX_DOCS)
        data = catalog.list_catalog(
            db,
            identity,
            library_ids=library_ids,
            knowledge_types=knowledge_types,
            markets=markets,
            include_sections=include_sections,
            max_docs=effective_max_docs,
            cursor=cursor,
        )
        data.setdefault("evidence_refs", [])
        return _fit_ok(data, max_bytes=MAX_MCP_KNOWLEDGE_BYTES)
    except service.KnowledgeError as exc:
        return _json({"ok": False, "error": str(exc)})


def _search(
    db,
    identity: dict,
    query: str,
    limit: int = 8,
    *,
    library_ids: list[int] | None = None,
    knowledge_types: list[str] | None = None,
    audiences: list[str] | None = None,
    markets: list[str] | None = None,
) -> str:
    try:
        res = service.search_sections(
            db,
            identity,
            query,
            library_ids=library_ids,
            knowledge_types=knowledge_types,
            audiences=audiences,
            markets=markets,
            top_k=min(max(int(limit), 1), 20),
            audit_action="mcp_search",
        )
        data = {
            "count": len(res["items"]),
            "items": res["items"],
            "redlines": res["redlines"],
            "evidence_refs": res["evidence_refs"],
            "generation": res["generation"],
            "truncated": bool(res.get("truncated", False)),
        }
        return _fit_ok(data, max_bytes=MAX_MCP_KNOWLEDGE_BYTES)
    except service.KnowledgeError as exc:
        return _json({"ok": False, "error": str(exc)})


def _get_section(
    db,
    identity: dict,
    document_id: int,
    section_index: int,
    *,
    revision_id: int | None = None,
) -> str:
    try:
        row = service.get_document_section(
            db,
            identity,
            document_id,
            section_index,
            revision_id=revision_id,
            exclude_managed=True,
            audit_action="mcp_read",
        )
        section_payload = {
            k: v for k, v in row.items()
            if k not in ("redline_companions", "evidence_refs")
        }
        data = {
            "section": section_payload,
            "redlines": row.get("redline_companions", []),
            "evidence_refs": row.get("evidence_refs", []),
        }
        return _fit_ok(data, max_bytes=MAX_MCP_KNOWLEDGE_BYTES)
    except service.KnowledgeError as exc:
        return _json({"ok": False, "error": str(exc)})


def _get_document(db, identity: dict, document_id: int, *, outline_only: bool = False) -> str:
    try:
        row = service.get_published_document(
            db,
            identity,
            document_id,
            audit_action="mcp_read",
            exclude_managed=True,
            outline_only=outline_only,
        )
        data = {
            "document": {
                "document_id": row["document_id"],
                "revision_id": row.get("revision_id"),
                "title": row["title"],
                "content": row["content_text"],
                "version_no": row["version_no"],
                "outline_only": bool(row.get("outline_only")),
                "sections_outline": row.get("sections_outline", []),
            },
            "evidence_refs": [],
        }
        target_bytes = MAX_MCP_KNOWLEDGE_BYTES if identity.get("_agent_run") else MAX_MCP_DOCUMENT_BYTES
        return _fit_ok(data, max_bytes=target_bytes)
    except service.KnowledgeError as exc:
        return _json({"ok": False, "error": str(exc)})


def register_knowledge_tools(mcp) -> None:
    @mcp.tool(
        name="list_knowledge_catalog",
        annotations={
            "title": "浏览知识目录",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def list_knowledge_catalog(params: KnowledgeCatalogInput, ctx: Context) -> str:
        """列出有权限的已发布知识目录。"""
        with _session() as db:
            try:
                identity = require_identity(ctx, db, tool_name="list_knowledge_catalog")
            except MCPAuthError as exc:
                return _json({"ok": False, "error": str(exc)})
            return _catalog(
                db,
                identity,
                library_ids=params.library_ids,
                knowledge_types=params.knowledge_types,
                markets=params.markets,
                include_sections=params.include_sections,
                max_docs=params.max_docs,
                cursor=params.cursor,
            )

    @mcp.tool(
        name="search_knowledge",
        annotations={
            "title": "检索知识段落",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def search_knowledge(params: KnowledgeSearchInput, ctx: Context) -> str:
        """按段落检索已发布知识与红线（红线精简返回于 data.redlines，前 3 条含 section_text、其余含 snippet 与 section_text_truncated=true；超限先将第 4 条起红线降级为 {evidence_ref} 仅索引条目，仍超限则移除并在顶层返回 omitted_redline_refs 与 omitted_redlines；请对带 section_text_truncated=true、仅含 evidence_ref 或列在 omitted_redline_refs 的段落调用 get_knowledge_section 读取全文）。"""
        with _session() as db:
            try:
                identity = require_identity(ctx, db, tool_name="search_knowledge")
            except MCPAuthError as exc:
                return _json({"ok": False, "error": str(exc)})
            return _search(
                db,
                identity,
                params.query,
                params.limit,
                library_ids=params.library_ids,
                knowledge_types=params.knowledge_types,
                audiences=params.audiences,
                markets=params.markets,
            )

    @mcp.tool(
        name="get_knowledge_section",
        annotations={
            "title": "读取知识段落",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def get_knowledge_section(params: KnowledgeSectionInput, ctx: Context) -> str:
        """读取指定段落完整正文与同文档红线（当 search_knowledge 返回 section_text_truncated=true 时调用以取单段全文；整包超限时优先裁剪英文 en_text 并标 en_text_truncated=true，再裁剪中文正文并标 section_text_truncated=true）。"""
        with _session() as db:
            try:
                identity = require_identity(ctx, db, tool_name="get_knowledge_section")
            except MCPAuthError as exc:
                return _json({"ok": False, "error": str(exc)})
            return _get_section(
                db,
                identity,
                params.document_id,
                params.section_index,
                revision_id=params.revision_id,
            )

    @mcp.tool(
        name="get_knowledge_document",
        annotations={
            "title": "读取知识文档",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def get_knowledge_document(params: KnowledgeDocumentInput, ctx: Context) -> str:
        """读取指定已发布文档纯文本或大纲。"""
        with _session() as db:
            try:
                identity = require_identity(ctx, db, tool_name="get_knowledge_document")
            except MCPAuthError as exc:
                return _json({"ok": False, "error": str(exc)})
            return _get_document(db, identity, params.document_id, outline_only=params.outline_only)
