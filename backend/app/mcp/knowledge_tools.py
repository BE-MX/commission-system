"""Published-only, ACL-enforced knowledge catalog and section tools for authenticated agents (KH-3)."""

import json
from contextlib import contextmanager

from mcp.server.fastmcp import Context
from pydantic import BaseModel, ConfigDict, Field

from app.core.database import SessionLocal
from app.knowledge import catalog, service
from app.mcp.auth import MCPAuthError, require_identity


class KnowledgeCatalogInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    library_ids: list[int] | None = Field(default=None, max_length=20, description="可选限定知识库 ID 列表")
    knowledge_types: list[str] | None = Field(default=None, max_length=12, description="可选 12 类知识编码过滤")
    markets: list[str] | None = Field(default=None, max_length=12, description="可选适用市场过滤")
    include_sections: bool = Field(default=True, description="是否返回文档段落大纲")
    max_docs: int = Field(default=200, ge=1, le=200, description="最多返回文档数（默认 200）")
    cursor: str | None = Field(default=None, max_length=32, description="分页游标（上一次返回的 next_cursor）")


class KnowledgeSearchInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(min_length=1, max_length=128, description="知识库检索关键词")
    limit: int = Field(default=8, ge=1, le=20, description="返回主检索条数，最多 20 条")
    library_ids: list[int] | None = Field(default=None, max_length=20, description="可选知识库 ID 列表")
    knowledge_types: list[str] | None = Field(default=None, max_length=12, description="可选 12 类知识编码过滤")
    audiences: list[str] | None = Field(default=None, max_length=4, description="可选受众过滤: internal/customer_request/redline")
    markets: list[str] | None = Field(default=None, max_length=12, description="可选适用市场过滤")


class KnowledgeSectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: int = Field(gt=0, description="目录或检索返回的 document_id")
    section_index: int = Field(ge=0, description="段落编号 section_index")
    revision_id: int | None = Field(default=None, gt=0, description="可选校验修订号；已过期将返回 revision_superseded")


class KnowledgeDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: int = Field(gt=0, description="catalog 或 search_knowledge 返回的 document_id")
    outline_only: bool = Field(
        default=False,
        description="是否只返回标题与段落大纲；默认 false 保持全文兼容，建议优先使用 list_knowledge_catalog 与 get_knowledge_section",
    )


@contextmanager
def _session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def _catalog(
    db,
    identity: dict,
    *,
    library_ids: list[int] | None = None,
    knowledge_types: list[str] | None = None,
    markets: list[str] | None = None,
    include_sections: bool = True,
    max_docs: int = 200,
    cursor: str | None = None,
) -> str:
    try:
        data = catalog.list_catalog(
            db,
            identity,
            library_ids=library_ids,
            knowledge_types=knowledge_types,
            markets=markets,
            include_sections=include_sections,
            max_docs=max_docs,
            cursor=cursor,
        )
        return _json({"ok": True, **data})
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
        return _json({
            "ok": True,
            "count": len(res["items"]),
            "items": res["items"],
            "redlines": res["redlines"],
            "evidence_refs": res["evidence_refs"],
            "generation": res["generation"],
        })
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
        return _json({
            "ok": True,
            "section": row,
            "redlines": row.get("redline_companions", []),
            "evidence_refs": row.get("evidence_refs", []),
        })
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
        return _json({
            "ok": True,
            "document": {
                "document_id": row["document_id"],
                "revision_id": row.get("revision_id"),
                "title": row["title"],
                "content": row["content_text"],
                "version_no": row["version_no"],
                "outline_only": bool(row.get("outline_only")),
                "sections_outline": row.get("sections_outline", []),
            },
        })
    except service.KnowledgeError as exc:
        return _json({"ok": False, "error": str(exc)})


def register_knowledge_tools(mcp) -> None:
    @mcp.tool(
        name="list_knowledge_catalog",
        annotations={
            "title": "浏览企业知识目录与段落大纲",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def list_knowledge_catalog(params: KnowledgeCatalogInput, ctx: Context) -> str:
        """列出当前账号有权访问的已发布、非托管知识库目录、分类计数与段落大纲；推荐先看目录再按段精确读取。"""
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
            "title": "按段落检索企业知识库",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def search_knowledge(params: KnowledgeSearchInput, ctx: Context) -> str:
        """按段落检索当前账号有权访问的已发布企业知识（排除托管库），伴随置顶返回红线约束与 evidence_refs。"""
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
            "title": "读取企业知识指定段落",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def get_knowledge_section(params: KnowledgeSectionInput, ctx: Context) -> str:
        """精确读取指定已发布非托管文档的单个段落全文、同文档红线约束及可引用 evidence_refs。"""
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
            "title": "读取企业知识文档",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    )
    async def get_knowledge_document(params: KnowledgeDocumentInput, ctx: Context) -> str:
        """读取外部调用方有权访问的单个已发布非托管文档纯文本（建议优先使用 list_knowledge_catalog 与 get_knowledge_section；传 outline_only=true 可仅取大纲）。"""
        with _session() as db:
            try:
                identity = require_identity(ctx, db, tool_name="get_knowledge_document")
            except MCPAuthError as exc:
                return _json({"ok": False, "error": str(exc)})
            return _get_document(db, identity, params.document_id, outline_only=params.outline_only)
