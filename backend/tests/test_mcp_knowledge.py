import json

import pytest

from app.mcp.knowledge_tools import _catalog, _get_document, _get_section, _search


def test_mcp_search_caps_limit_and_uses_section_retrieval_service(monkeypatch):
    captured = {}

    def fake_search_sections(
        db,
        identity,
        query,
        *,
        library_ids,
        knowledge_types,
        audiences,
        markets,
        top_k,
        audit_action,
    ):
        captured.update(query=query, top_k=top_k, audit_action=audit_action, identity=identity)
        return {
            "items": [{"document_id": 8, "section_index": 0, "title": "制度", "evidence_ref": "knowledge:8:10:0"}],
            "redlines": [],
            "evidence_refs": [{"evidence_ref": "knowledge:8:10:0", "content_hash": "a" * 64}],
            "generation": 3,
        }

    monkeypatch.setattr("app.mcp.knowledge_tools.service.search_sections", fake_search_sections)
    identity = {"sub": "2", "permissions": ["knowledge:read"], "roles": []}
    payload = json.loads(_search(object(), identity, "制度", 999))

    assert payload["ok"] is True
    assert payload["data"]["count"] == 1
    assert payload["data"]["evidence_refs"][0]["evidence_ref"] == "knowledge:8:10:0"
    assert captured == {"query": "制度", "top_k": 20, "audit_action": "mcp_search", "identity": identity}


def test_mcp_get_returns_plain_text_not_editor_json_and_supports_outline_only(monkeypatch):
    calls = []

    def fake_get_published(db, identity, document_id, *, audit_action, exclude_managed, outline_only):
        calls.append((document_id, audit_action, exclude_managed, outline_only))
        return {
            "document_id": document_id,
            "revision_id": 12,
            "title": "流程",
            "content_text": "" if outline_only else "只返回纯文本",
            "content_json": {"type": "doc"},
            "version_no": 3,
            "outline_only": outline_only,
            "sections_outline": [{"section_index": 0, "title": "条款", "audience": "internal", "content_hash": "b" * 64}],
        }

    monkeypatch.setattr("app.mcp.knowledge_tools.service.get_published_document", fake_get_published)
    payload = json.loads(_get_document(object(), {"sub": "2"}, 7))
    assert payload["ok"] is True
    doc_data = payload["data"]["document"]
    assert doc_data["content"] == "只返回纯文本"
    assert doc_data["outline_only"] is False
    assert payload["data"]["evidence_refs"] == []
    assert "content_json" not in doc_data

    outline_payload = json.loads(_get_document(object(), {"sub": "2"}, 7, outline_only=True))
    assert outline_payload["ok"] is True
    assert outline_payload["data"]["document"]["content"] == ""
    assert outline_payload["data"]["document"]["outline_only"] is True
    assert calls[0] == (7, "mcp_read", True, False)
    assert calls[1] == (7, "mcp_read", True, True)


def test_mcp_catalog_and_section_delegate_cleanly(monkeypatch):
    monkeypatch.setattr(
        "app.mcp.knowledge_tools.catalog.list_catalog",
        lambda db, identity, **_kw: {"generation": 5, "libraries": [], "type_counts": {}, "truncated": False, "next_cursor": None},
    )
    monkeypatch.setattr(
        "app.mcp.knowledge_tools.service.get_document_section",
        lambda db, identity, doc_id, sec_idx, **_kw: {
            "document_id": doc_id,
            "revision_id": 10,
            "section_index": sec_idx,
            "evidence_refs": [{"evidence_ref": f"knowledge:{doc_id}:10:{sec_idx}", "content_hash": "c" * 64}],
            "redline_companions": [],
        },
    )
    cat = json.loads(_catalog(object(), {"sub": "2"}))
    sec = json.loads(_get_section(object(), {"sub": "2"}, 9, 1))
    assert cat["ok"] is True and cat["data"]["generation"] == 5 and cat["data"]["evidence_refs"] == []
    assert sec["ok"] is True and sec["data"]["evidence_refs"][0]["evidence_ref"] == "knowledge:9:10:1"


@pytest.mark.asyncio
async def test_mcp_server_registers_knowledge_tools():
    from app.mcp.server import mcp

    names = {tool.name for tool in await mcp.list_tools()}
    assert {
        "list_knowledge_catalog",
        "search_knowledge",
        "get_knowledge_section",
        "get_knowledge_document",
        "list_product_catalog_specs",
    } <= names
