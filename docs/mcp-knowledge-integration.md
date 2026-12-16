# 企业知识库 — 外部 Agent 调用说明

系统内用户可以在任意外部 agent（Claude Desktop / Cursor / 自研 agent 等支持远程 MCP 的客户端）里检索、读取企业知识库。通道是平台自带的 MCP 网关（挂在平台域名的 `/mcp`），全部调用沿用你账号在平台内的知识库权限，**只读、只返回已发布内容**。

> 物流、素材、产品价格等其他 MCP 能力见 [mcp-tracking-integration.md](mcp-tracking-integration.md)；社媒客户查询是另一套独立部署的 MCP 服务，见 [social-customer-mcp.md](social-customer-mcp.md)，别搞混。

## 一、前置条件

1. **账号权限**：你的平台账号需具备 `knowledge:read` 平台权限（`knowledge:write` / `knowledge:review` / `knowledge:admin` 及超级管理员天然包含），并对目标知识库具备可读权限：成员制库（`visibility='members'`）需加入为成员（viewer / editor / reviewer / admin 任意角色均可），全员可读公司库（`visibility='all_readers'` 且非托管库）具备 `knowledge:read` 即可访问。系统托管库（如公告库 `managed_by IS NOT NULL`）不通过知识 MCP 对外暴露。
2. **领取个人 access token**：找有 `mcp:admin` 权限的管理员发放。token 一人一个，映射到你的账号，agent 的所有调用都按你的身份鉴权与审计。

管理员发放操作：

```
POST /api/mcp/tokens
{ "user_id": <你的 ark_users.id>, "label": "张三的Claude" }
```

返回里的 `token` 明文**只显示一次**，请立即保存；丢失只能吊销重发（`DELETE /api/mcp/tokens/{id}` 吊销、`POST /api/mcp/tokens/{id}/rotate` 轮换）。

## 二、接入配置

- **Endpoint**：`https://leshine.work/mcp/`
- **传输**：Streamable HTTP（无状态 JSON，无需维持会话）
- **鉴权**：HTTP 头 `Authorization: Bearer <你的token>`

### Claude Desktop / Cursor 等 GUI 客户端

在 `mcpServers` 配置中加一项：

```json
{
  "mcpServers": {
    "leshine-knowledge": {
      "url": "https://leshine.work/mcp/",
      "headers": { "Authorization": "Bearer <你的token>" }
    }
  }
}
```

> 具体配置字段以你所用 agent 的 MCP 接入文档为准，关键就是 URL + Authorization 头两项。

### 自研 agent（裸 HTTP / JSON-RPC）

无状态模式下不需要 session，直接 POST JSON-RPC 报文即可。请求头必须带：

```
Content-Type: application/json
Accept: application/json, text/event-stream
Authorization: Bearer <你的token>
```

初始化（每个进程做一次）：

```bash
curl -X POST https://leshine.work/mcp/ \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "Authorization: Bearer <你的token>" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"my-agent","version":"1.0.0"}}}'
```

调用检索工具：

```bash
curl -X POST https://leshine.work/mcp/ \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "Authorization: Bearer <你的token>" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search_knowledge","arguments":{"params":{"query":"退换货流程","limit":10}}}}'
```

## 三、四个知识工具

> **破坏性变更说明（Breaking Change，KH-3）**：企业知识工具已由旧版文档级契约升级为**段落级（section-level）**契约，全部响应统一包裹在 `data` 字段内：
> - 旧版 `search_knowledge` 返回 `{"ok": true, "count": ..., "items": [<文档级 summary>]}`；
> - 新版 `search_knowledge` 返回 `{"ok": true, "data": {"count": ..., "items": [<段落级条目>], "redlines": [<精简红线条目>], "evidence_refs": [...], "generation": ..., "truncated": ..., "omitted_redlines": ..., "omitted_redline_refs": [...]}}`；其中 `data.redlines` 已精简为 `{"evidence_ref", "title", "section_text" | "snippet", "section_text_truncated"}`（移除 `library_name`、`heading_path`、`score`、`chunk_no`、`customer_status` 等冗余元数据），仅前 3 条（查询词重叠优先）带完整 `section_text`，第 4 条起带 ~200 字符 `snippet` 与 `section_text_truncated: true`；预算继续吃紧时会先把第 4 条起盈余红线降级为 `{"evidence_ref"}` 仅索引条目，仍超限时才从尾部移除并在顶层附带 `omitted_redline_refs: [evidence_ref, ...]` 与 `omitted_redlines: N` 计数；
> - `get_knowledge_section` 已**移除 `data.section.redline_companions`**，同文档红线伴随条目仅在顶层 `data.redlines`（同样采用上述精简结构）单份返回；
> - 旧版 `get_knowledge_document` 顶层 `{"ok": true, "document": {...}}` 也已迁移至 `{"ok": true, "data": {"document": {...}, "evidence_refs": []}}`。请外部调用方同步更新解析路径。

| 工具 | 作用 | 主要参数 |
|------|------|----------|
| `list_knowledge_catalog` | 浏览已发布知识目录与大纲 | `library_ids`、`knowledge_types`、`markets`、`include_sections`（默认 `false`）、`max_docs`（1–200，默认 200）、`cursor` |
| `search_knowledge` | 按段落检索已发布知识与红线 | `query`（1–128 字符，必填）；`limit`（1–20，默认 `8`）；可选 `library_ids`、`knowledge_types`、`audiences`、`markets` |
| `get_knowledge_section` | 精确读取单个已发布段落全文与同文档红线 | `document_id`（必填）、`section_index`（≥0，必填）、`revision_id`（可选） |
| `get_knowledge_document` | 读取单篇已发布文档纯文本或大纲 | `document_id`（必填）、`outline_only`（默认 `false`，传 `true` 仅取 `sections_outline`） |

四个工具均为只读、幂等。返回统一为 JSON 字符串：成功 `{"ok": true, "data": {...}}`，失败 `{"ok": false, "error": "..."}`。响应严格控制在 UTF-8 字节预算内（目录/检索/段落工具整包上限 12,000 B，文档工具上限 24,000 B，Agent Run 身份下所有工具统一上限 12,000 B）：`search_knowledge` 中红线条目在 `items` 仅保留标识字段与 `evidence_ref`（不含 `section_text`），红线仅在 `redlines` 返回一次；`redlines` 精简为 `{"evidence_ref", "title", "section_text" | "snippet", "section_text_truncated"}`（极紧预算下第 4 条起可降级为 `{"evidence_ref"}`），仅伴随优先级前 3 条返回 `section_text`（单条上限约 2,500 B，`redlines` 合计不超过总预算 60%），第 4 条起仅返回 ~200 字符 `snippet` 并标记 `section_text_truncated: true`。超限时按顺序缩减：丢弃普通条目冗余元数据 → 缩短第 4 条起红线摘要 → 缩短普通摘要（不低于 48 字符）→ 裁剪第 4 条起尾部普通条目（始终保留至少 3 条普通条目）→ 将第 4 条起盈余红线降级为 `{"evidence_ref"}` 仅索引条目 → 仍超限时从尾部移除第 4 条起红线并置顶层 `omitted_redline_refs: [evidence_ref, ...]` 与 `omitted_redlines: N` → 仍超限时才按比例裁剪前 3 条红线正文（每条保留 ≥ ~360 B 且标 `section_text_truncated: true`）。Agent 遇到 `section_text_truncated: true`、仅含 `{"evidence_ref"}` 的红线条目或 `omitted_redline_refs` 时，可调用 `get_knowledge_section`（按 `evidence_ref` 即 `knowledge:<doc>:<rev>:<sec>` 解析参数）读取单段完整正文；`get_knowledge_section` 自身受 12,000 B 上限约束（OpenClaw `/sections` 16,000 B），超限时先清除重复 `body_text`、再优先裁剪或清空 `en_text`（置 `en_text_truncated: true`），最后才裁剪中文 `section_text`（置 `section_text_truncated: true`）。

### list_knowledge_catalog 返回示例

```json
{
  "ok": true,
  "data": {
    "generation": 12,
    "libraries": [
      {
        "id": 4,
        "name": "外贸业务知识库",
        "category": "company",
        "visibility": "all_readers",
        "nodes": [
          {
            "id": 101,
            "document_id": 101,
            "parent_id": null,
            "node_type": "document",
            "title": "海外退换货标准流程",
            "revision_id": 330,
            "version_no": 3,
            "knowledge_type": "aftersales",
            "unit_kind": "sop",
            "authority_level": "sop"
          }
        ]
      }
    ],
    "type_counts": {"aftersales": 1},
    "truncated": false,
    "next_cursor": null,
    "evidence_refs": []
  }
}
```

### search_knowledge 返回示例

```json
{
  "ok": true,
  "data": {
    "count": 2,
    "items": [
      {
        "document_id": 101,
        "revision_id": 330,
        "version_no": 3,
        "library_id": 4,
        "section_index": 0,
        "audience": "redline",
        "is_redline_companion": true,
        "evidence_ref": "knowledge:101:330:0"
      },
      {
        "library_id": 4,
        "library_name": "外贸业务知识库",
        "library_category": "company",
        "document_id": 101,
        "revision_id": 330,
        "version_no": 3,
        "section_index": 1,
        "chunk_no": 0,
        "content_hash": "c3d4...64hex",
        "heading_path": ["处理步骤"],
        "title": "海外退换货标准流程",
        "section_title": "处理步骤",
        "snippet": "收到买家退货申请后，先核对签收时间与开箱视频……",
        "score": 6.15,
        "knowledge_type": "aftersales",
        "unit_kind": "sop",
        "audience": "internal",
        "customer_status": "none",
        "authority_level": "sop",
        "review_due": null,
        "valid_until": null,
        "disputed": false,
        "is_redline_companion": false,
        "evidence_ref": "knowledge:101:330:1"
      }
    ],
    "redlines": [
      {
        "evidence_ref": "knowledge:101:330:0",
        "title": "海外退换货标准流程",
        "section_text": "禁止条款\n严禁未经质检签批口头承诺免运费退货……（前 3 条返回 section_text；超约 2.5 KB、占满 60% 预算或按比例裁剪时附 section_text_truncated: true）",
        "section_text_truncated": false
      },
      {
        "evidence_ref": "knowledge:102:331:0",
        "title": "发块定制补充规范",
        "snippet": "严禁未经审核向客户承诺免费改色或加急直发……（第 4 条起红线仅返回约 200 字 snippet）",
        "section_text_truncated": true
      }
    ],
    "evidence_refs": [
      {
        "evidence_ref": "knowledge:101:330:0",
        "content_hash": "a1b2...64hex",
        "evidence_content_hash": "a1b2...64hex",
        "audience": "redline",
        "authority_level": "policy",
        "freshness": "current"
      },
      {
        "evidence_ref": "knowledge:101:330:1",
        "content_hash": "c3d4...64hex",
        "evidence_content_hash": "c3d4...64hex",
        "audience": "internal",
        "authority_level": "sop",
        "freshness": "current"
      }
    ],
    "generation": 12,
    "truncated": false
  }
}
```

检索逻辑：基于进程内 BM25 段落索引 + 实时 SQL 存活/权限/有效期过滤，返回普通命中段落（摘要 `snippet`）并置顶伴随召回同文档或同分类红线段落（`items` 中仅保留精简标识与 `evidence_ref`，`redlines` 精简为 `evidence_ref`、`title`、`section_text` 或 `snippet`、`section_text_truncated`，仅前 3 条按查询词重叠优先带全文、第 4 条起带 ~200 字摘要并受 12,000 B / 60% 预算受控；预算吃紧先将第 4 条起红线降级为 `{"evidence_ref"}`，仍超限移除尾部红线时置 `omitted_redline_refs` 与 `omitted_redlines`；遇到 `section_text_truncated: true`、`{"evidence_ref"}` 条目或 `omitted_redline_refs` 时可调用 `get_knowledge_section` 取全文），每条均附带可核验的 `evidence_ref`（`knowledge:<doc>:<rev>:<sec>`）与 `content_hash`。

### get_knowledge_section 返回示例

```json
{
  "ok": true,
  "data": {
    "section": {
      "document_id": 101,
      "revision_id": 330,
      "version_no": 3,
      "library_id": 4,
      "library_name": "外贸业务知识库",
      "library_category": "company",
      "section_index": 1,
      "content_hash": "c3d4...64hex",
      "heading_path": ["处理步骤"],
      "title": "海外退换货标准流程",
      "section_title": "处理步骤",
      "body_text": "收到买家退货申请后，先核对签收时间与开箱视频……",
      "section_text": "处理步骤\n收到买家退货申请后，先核对签收时间与开箱视频……",
      "en_text": "After receiving a return request, verify delivery date and unboxing video...",
      "is_en_verified": true,
      "audience": "internal",
      "customer_status": "none",
      "knowledge_type": "aftersales",
      "unit_kind": "sop",
      "authority_level": "sop",
      "evidence_ref": "knowledge:101:330:1"
    },
    "redlines": [
      {
        "evidence_ref": "knowledge:101:330:0",
        "title": "海外退换货标准流程",
        "section_text": "禁止条款\n严禁未经质检签批口头承诺免运费退货……",
        "section_text_truncated": false
      }
    ],
    "evidence_refs": [
      {
        "evidence_ref": "knowledge:101:330:1",
        "content_hash": "c3d4...64hex",
        "evidence_content_hash": "c3d4...64hex",
        "audience": "internal",
        "authority_level": "sop",
        "freshness": "current"
      }
    ]
  }
}
```

> 注：`get_knowledge_section` 中 `data.section` 不再包含 `redline_companions` 字段，同文档红线统一返回在顶层 `data.redlines`；整包超限时先清空重复 `body_text`、再优先裁剪/清空 `en_text`（附 `en_text_truncated: true`），之后才裁剪中文 `section_text`（附 `section_text_truncated: true`）。

### get_knowledge_document 返回示例

```json
{
  "ok": true,
  "data": {
    "document": {
      "document_id": 101,
      "revision_id": 330,
      "title": "海外退换货标准流程",
      "content": "正文纯文本全文……（outline_only=true 时为空字符串）",
      "version_no": 3,
      "outline_only": false,
      "sections_outline": [
        {
          "section_index": 0,
          "heading_path": ["禁止条款"],
          "title": "禁止条款",
          "audience": "redline",
          "content_hash": "a1b2...64hex"
        }
      ]
    },
    "evidence_refs": []
  }
}
```

只返回标题、大纲与正文纯文本，不返回编辑器 JSON、附件或原文件下载地址。

### 典型对话流程

1. "帮我查一下知识库里退换货是怎么规定的" → agent 先调 `list_knowledge_catalog`（了解目录）或 `search_knowledge`（拿到段落候选、红线约束与 `evidence_ref`）；
2. "把第 2 段的完整规定展开给我" → agent 用 `document_id` + `section_index` 调 `get_knowledge_section` 精确取该段全文及同文档红线；仅需整篇浏览时再调 `get_knowledge_document`。

## 四、权限边界与安全

- **只读已发布**：草稿、待审版本永不返回；Agent 看不到未发布内容。
- **库级成员边界**：只检索/读取你账号所在知识库的内容。Agent 不能靠传库 ID 扩权，服务端始终按 token 对应的真实账号计算可见范围（超级管理员除外，可见全部 active 库）。
- **全程审计**：每次检索和读取都会落审计日志（动作分别为 `mcp_search` / `mcp_read`），含检索关键词，可追溯。
- **token 即身份**：不要外泄、不要提交进代码仓库；离职或泄露立即找管理员吊销/轮换。

## 五、常见报错

| 返回（`ok:false` 的 `error`） | 原因与处理 |
|------|------|
| `缺少 access token：请在 Authorization: Bearer <token> 头中携带个人 token` | 没带 Authorization 头，检查 agent 配置 |
| `access token 无效或已被撤销，请联系管理员重新发放` | token 错误或已吊销，找管理员重发/轮换 |
| `token 对应的账号不存在或已被禁用` | 账号被停用，联系管理员 |
| `missing permission: knowledge:read` | 账号没有知识库平台权限，找管理员开通 |
| `knowledge library not found` / `knowledge document not found` | 文档不存在、已删除，或你不是该库成员（无权时按不存在处理，不泄露存在性） |
| `published document not found` | 文档存在但还没有已发布版本 |
| 检索结果为空 | 关键词未命中，或命中的库你没有成员权限——先确认自己已被加进对应知识库 |
