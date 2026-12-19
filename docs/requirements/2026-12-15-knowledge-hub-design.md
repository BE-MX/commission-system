# 企业知识中枢：详细设计与开发方案

- 日期：2026-12-15（北京时间）
- 状态：设计开发方案 **v3（2026-12-17 范围收缩，见 0.6）**。v2 已按 Gemini Orchestrator (Carbon) 的第三轮审查修订，Claude 回到源码逐条复核了审查引用的事实。KH-00、批 1、批 2（含瘦身）2026-12-17 合入 main；KH-8b、KH-13、KH-10 精简版 2026-12-18 合入 main；均**未部署**。v3 范围内的开发包已全部完成。
- 输入：[优化方案 v2](2026-12-15-knowledge-agent-optimization.md)、[沉淀方案 v2](2026-12-15-knowledge-capture-pipeline.md)，以及两者第 5、7 节的决策记录
- 原型：[knowledge-hub-prototype/index.html](2026-12-15-knowledge-hub-prototype/index.html)（静态高仿真，数据为虚构；截图在 `screenshots/`）
- 分工：Codex 实现；Claude 拆解、验收、交叉审查。每个工作包合入前跑 `completion-checklist`。

## 0. 目标与验收口径

| 目标 | 可度量验收 |
|---|---|
| Agent 精准、完整调用 | 评测集：必含要点召回率 ≥ 0.85；红线伴随召回率 = 100%；无答案题识别率 ≥ 0.8；托管库、草稿、过期、未生效、blocked、"需确认"内容的污染率 = 0% |
| 业务员好查好用 | 扩展知识卡片查询 P95 < 300ms；已核准对客卡片可一键复制中/英，扩展内可直接填入输入框；未核准内容和内部策略不提供对客复制 |
| 知识持续更新 | 周会纪要、公告发布后，管理员能在「待更新」列表看到建议和可能受影响的文档；业务员能一键把问题提交给管理员。处理全由管理员手动完成，不自动升级 |
| 安全不降级 | 任一必带红线不可用时，自动接管一律转人工、零外发；编辑未绑定的段落不影响绑定；对客展示唯一取决于管理员核准 |

本期不做：
- 向量检索（条件触发，见第 9 节）
- 钉钉群零散通知（亮哥另定途径）
- TM 询盘提炼（试点仍是单店铺、单业务员、关闭 AI 外发）
- 以下几项 2026-12-17 收缩时砍掉，理由见 0.6：
  - 后台扫描 WhatsApp 聊天提炼知识，包括问题聚类、高频问题榜、水位、脱敏管线、自动准入；
  - 候选六类比对、收件箱、48 小时升级；
  - 主站知识首页、速查页、速查抽屉；
  - 复购与影子 Agent 接入知识工具，以及按 Agent 切分的日预算份额

## 0.5 现存风险：与本方案无关，建议先修（KH-00）

审查中核实了一个**已上线代码中的问题**：WhatsApp 自动接管模式下，知识绑定不可用时，`retrieve_reply_sources` 返回 `([], False)`。此时后端仍以空来源调用模型，只追加 `risk_flags=["knowledge_unavailable"]`（`reply_service.py:177`、`:204`），**并不强制转人工**。扩展端看到这个标记也只是写一行提示（`autoReply.ts:144`），只要模型返回 `auto_action="reply"` 且回复中不含金额，就会照常自动发送。

结果是：任何一条必带红线失效（比如被绑定的文档改过一次），自动接管就会在**没有红线约束**的情况下替业务员给客户发消息。

修复：在 `reply_direct.generate_direct` 中，当 `request.mode == "auto"` 且 `not policies_available` 时，代码层强制 `auto_action = "handoff"`、`reply_segments = []`；扩展端已有 handoff 分支，无需改动。同时补回归测试。

- 改动：约 2 个文件；估时 0.5 天
- 授权：属于生产修复，需亮哥授权后才实施和发布

**进展**：2026-12-15 亮哥授权实施，分支 `claude/kh00-auto-reply-knowledge-handoff`（Codex 实现 `fa487891` + 三轮审查修正）；2026-12-17 随批 1、批 2 合入 main，未部署。

最终行为：自动模式下只要知识不可用，就一律转人工并停止接管，同时满足以下几点。
- 有可用草稿时保留草稿，并标 `auto_reply_review_required` 供人工编辑。
- 模型自己选了 wait/handoff 时，它的理由附在「模型原判断：」之后。
- 草稿为空、过长或只含 BOM 时，返回知识故障文案，不报错。
- 交接理由按扩展的 240 个 UTF-16 单元截断，三个字段共用。

复审中另外发现三处**回复链路的既有缺陷**，不属于 KH-00，也不会导致误发。它们只会让扩展拒收响应或后端报错，结果是接管停止，但业务员看不到原因。建议单独立项：
1. 记忆更新的证据索引上限、文本长度（UTF-16）前后端约束不一致（`reply_memory.py` 与 `replyMemory.ts`）。
2. 模型原始输出超过 24,000 字符时，直接返回 `reply_model_format_invalid`。
3. 模型文本含孤立代理项（如 `\ud800`）时，Pydantic 校验失败，返回 503。

## 0.6 范围收缩（2026-12-17 亮哥决定）

**为什么砍**：批 1、批 2 写了约 2 万行业务代码（不含测试）。复审轮次越来越多，但新增的问题大多出在两块：
- **知识库之外的外溢**：原先给三个 Agent 都接了知识工具，token 消耗随之暴涨。为了压住消耗，又加了按 Agent 切分的日份额、预扣与退还、前瞻预留、收尾底线、复购排队闸门和失败重排。每轮审查都能在这套机制里找到新的边界问题。
- **按大平台规模做的预先设计**：捕获管线的聚类、水位、脱敏、六类比对、自动升级，是为大量文档和大量来源设计的。实际只有几十篇文档、每周一次周会，量用不上。

**留下的**：自动回复的安全底线（红线必带、知识不可用转人工、下架回滚）、统一检索、对客口径审批，以及业务员和 Agent 真正会用到的查询入口。

| 部分 | 收缩后 | 去掉的 |
|---|---|---|
| 批 1（KH-1/2/5/6） | 不变，收尾合入 | — |
| 批 2 Agent 接入（KH-3） | 只给**客户订单助手**接知识工具；MCP、OpenClaw 搜索保留。预算只保留三件事：全平台日总额、单次运行上限、最后一步不带工具收尾 | 复购、影子 Agent 回到 main 的现状（复购 v5、影子 v1，不升版本、不接知识工具）。去掉按 Agent 的日份额、收尾底线、前瞻预留算式、复购排队闸门和预算失败重排 |
| 批 2 其他（KH-4/7） | 不变 | — |
| 批 3 | 只做 **KH-8b**（扩展「知识」页签） | KH-8a 主站首页、速查页、速查抽屉暂不做；主站继续用现有知识工作台搜索 |
| KH-13 询盘必问项 | 不变 | — |
| 批 4 | 换成 **KH-10 精简版**：周会纪要、公告、业务员提交三种来源进同一个「待更新」列表，由管理员手动去编辑器改（见第 4 节） | KH-11、KH-12 取消：不扫描聊天、不聚类、不做问题榜、不做六类比对与收件箱、不自动升级 |

剩余开发量从约 30 天降到约 12 天。

**流程规则**（同日起执行）：
1. 审查发现问题时，先判断能不能删掉引发问题的需求，再考虑加机制修补。
2. 同一块代码连续两轮复审都没通过，就停下来交亮哥决定方向，不继续派修补。

## 1. 总体架构

```
              ┌──────────────────── 消费端 ────────────────────┐
 业务员：现有知识工作台搜索 / 扩展回复面板「知识」页签
 Agent：/mcp · OpenClaw 侧车(/agent/knowledge/*) · Agent Runtime（仅客户订单助手）
 自动回复：whatsapp_translation reply（只用已核准的对客授权段）
              └──────────────────────┬────────────────────────┘
                         knowledge.retrieval（唯一召回，纯读）
          ┌──────────────┬───────────┴──────────┬──────────────┐
   sections 段落索引   修订/段级元数据    disclosures 对客授权（唯一对客真相源）
          └──────────────┴───────────┬──────────┴──────────────┘
           knowledge.service（ACL / 修订 / 审批 / 下架 / 回滚 / generation）
                                     ▲
              knowledge「待更新」列表（管理员手动处理，见第 4 节）
             ┌───────────────────────┼───────────────────────┐
          公告发布后             周会纪要发布后            业务员提交
```

代码位置（红线 1：新业务一律放领域模块）：

```
backend/app/knowledge/
  sections.py           # 切分器（与现行 sections() 边界一致）+ 子块 + 索引维护
  retrieval.py          # 进程内 BM25 快照 + 术语扩展 + 实时 SQL 存活过滤（纯读）
  catalog.py            # 已发布目录与大纲
  metadata_service.py   # 修订级 / 段级元数据：继承、fork、随审批生效
  disclosure_service.py # 对客授权：申请、核准、熔断、哈希继承、下架恢复
  lifecycle_service.py  # 下架、回滚、污染名单
  impact_registry.py    # 下游影响面（只读汇总 + 通知；不跨域改状态）
  update_item_service.py # 「待更新」列表：三种来源入列、建议受影响文档、处理状态（KH-10 精简版）
```

## 2. 数据模型

迁移约定：
- **编号**：批 1 迁移最终为 `311_knowledge_hub_batch1`，接在 `310_ark_label_queue` 之后；批 4 为 `312_knowledge_update_items`（开发时曾用 303、合入时曾用 306/307，两次与 main 撞号后改号，均在推送前完成）。后续 M-2 动手前仍按 AGENTS.md 查全部分支的最新编号。
- **每个发布批次只合入一个纯结构迁移**，先于业务代码合入 main，各工作包再并行，避免 Alembic 多头。
- 类型用 `Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")`、`Text().with_variant(mysql.MEDIUMTEXT(), "mysql")`，保证 SQLite 测试可建表。
- 表名用复数，布尔列加 `is_`/`has_` 前缀，表和列都带中文注释（`docs/database.md` 命名宪法）。

### 2.1 修改现有表

| 表 | 变更 | 说明 |
|---|---|---|
| `ark_knowledge_libraries` | 加 `visibility VARCHAR(16) NOT NULL DEFAULT 'members'`（members / all_readers） | 迁移把 `category='company' AND managed_by IS NULL` 的库置为 all_readers（决策 5-2）。部署前在 KH-0a 导出中核对：没有受限内容放在公司库 |
| ~~`ark_meeting_minutes`~~ | ~~状态 Enum 追加 `ai_failed`、`draft_confirm`，加 `decisions_json` 等~~ | 2026-12-17 取消：周会不再走结构化确认页，纪要表不改（见第 4 节） |

### 2.2 新增表

**`ark_knowledge_sections` 已发布段落索引**

| 列 | 说明 |
|---|---|
| id, library_id, document_id, revision_id | 冗余列只用于过滤；存活判断一律实时关联 |
| section_index | 与现行 `reply_sources.sections()` **完全一致**的段序号 |
| chunk_no | 段内子块序号（默认 0；超过 1200 字的段按顶层段落边界切子块，仅用于召回） |
| heading_path JSON | 标题路径，只作元数据，不参与哈希 |
| title / body_text | 末级标题 / 不含标题的正文 |
| section_text | 与现行算法一致的段全文（标题 + 正文），用于哈希和回复 |
| content_hash | `sha256(section_text)`，与 `reply_sources.content_hash` 相同 |
| is_heading_only | 只有标题、没有正文的段：保留序号，不进召回 |

唯一键 `(revision_id, section_index, chunk_no)`。每次发布时为该修订建行，**历史发布修订保留**，供回退和旧引用解析使用。回填 CLI 会为**所有历史已批准修订**补建索引。

**`ark_knowledge_index_states`** 单行表，存 `generation BIGINT`。以下事务在**提交前最后一步** +1：发布、下架、回滚、删除节点或库、可见性或成员变化、对客授权变化（别名、核准、熔断）、停用词字典变化。

**`ark_knowledge_revision_meta`（与修订 1:1）**：`knowledge_type`、`unit_kind`、`applicability JSON`、`authority_level`、`source_occurred_at DATETIME NULL`（依据发生时间，缺省取审批通过时间）、`review_due_at`、`valid_from`、`valid_until`、`owner_user_id`。

**`ark_knowledge_section_meta`（按修订、按段）**：`revision_id`、`section_index`、`content_hash`（继承锚点）、`audience`（customer_request / internal / redline）、`aliases JSON`、`en_text`、`is_en_verified`、**段级 `valid_from` / `valid_until` / `applicability JSON`**（为空时继承修订级）。

> 段级有效期解决"临时覆盖"：春节交期作为一个带 `valid_until` 的段追加在原文档中，到期只下线这一段，基线口径自动恢复，不会把整篇下线。

**`ark_knowledge_disclosures` 对客授权（唯一对客真相源）**

字段：
- 定位：`document_id`、`revision_id`、`section_index`、`content_hash`
- 用途与约束：`purpose`、`is_mandatory`、`is_shareable`、`has_price_authority`、`aliases`、`applicability`、`valid_until`、`policy_version`
- 状态：`status`（active / needs_review / retired / returned），`returned` 表示退回作者修改
- 审批与追溯：`approved_by`、`approved_at`、`return_note`、`inherited_from_id`

导入现有 JSON 时，**按 `(document_id, 当前发布 revision_id, content_hash)` 在 sections 中反查新的 section_index**，不照搬旧序号。哈希反查不到的条目置为 needs_review。

**`ark_knowledge_revision_flags`**：`revision_id`、`flag`（withdrawn / tainted）、`reason`、`created_by`、`created_at`。

**`ark_knowledge_update_items`「待更新」列表（KH-10 精简版，M-2 唯一一张表）**

| 列 | 说明 |
|---|---|
| source_type | announcement / minutes / staff |
| source_id | 公告发布修订 ID 或纪要 ID；业务员提交为空 |
| title / content | 一句话标题；公告、纪要为 AI 提取的要点，业务员提交为提交人原文 |
| suggested_refs JSON | retrieval 给出的可能受影响段落（document_id、section_index、title），最多 5 条，仅供参考 |
| status | open / done / ignored |
| handle_note | 处理说明（忽略时必填） |
| created_by / created_at / handled_by / handled_at | 均用 `beijing_now()` |

v2 设计的候选、证据、问题簇、水位四张表取消。

### 2.3 字典（复用 `sys_dict`）

`knowledge_type`（12 类）、`knowledge_unit_kind`、`knowledge_market`、`knowledge_customer_type`、`knowledge_product_line`、`knowledge_stopword`。种子只插入缺失项；AI 提示需要的值域在运行时注入（红线 7）。

## 3. 后端核心设计

### 3.1 切分器：与现有绑定兼容由构造保证

现有 21 条绑定依赖 `reply_sources.sections()` 的分段方式：遇到任一标题且前面已有节点就切段，段文本包含标题本身。新切分器**保持这一边界规则不变**，所以 `section_index` 和 `section_text` 按构造就与现状一致，哈希不会变。在此基础上只做附加：
1. **标题路径**：维护 H1~H6 标题栈，写入 `heading_path`；
2. **纯标题段**：段内只有标题、没有正文的，标记 `is_heading_only`，不进召回，序号仍保留；
3. **超长段**：超过 1200 字的段，按顶层段落边界切成 `chunk_no ≥ 1` 的子块，只用于召回；绑定和回复仍以整段为单位（现有"超长段排除"规则不变）。

合入门禁：在生产快照（只读）上离线比对，21/21 绑定的 section_index 与 content_hash 必须一致。

### 3.2 统一检索 `retrieval.search(db, identity, query, *, filters, limit, purpose)`

**纯读**：不写审计、不 commit，调用方持有的锁在检索后仍然有效。审计由外层适配器写，每次检索写一条聚合记录；`purpose` 为 whatsapp 或 assistant 时只记录查询的长度和哈希。

**存活过滤**（每次查询实时 SQL）：
- 发布修订：`sections.revision_id = documents.published_revision_id`，`documents.deleted_at IS NULL`
- 库状态：`libraries.status='active' AND deleted_at IS NULL AND managed_by IS NULL`
- 可读性：超级管理员；或库 `visibility='all_readers'` 且具备 `knowledge:read`；或满足成员 ACL
- 未被标记为 withdrawn / tainted
- **修订级和段级**都满足：`(valid_from IS NULL OR valid_from <= beijing_today())` 且 `(valid_until IS NULL OR valid_until >= beijing_today())`

日期过滤每次实时执行，生效或到期**不依赖定时任务**。

**内存索引**：
- 每个进程持有一份不可变的 `IndexSnapshot`，按 generation 懒加载；
- 重建由 `threading.Lock` 保护，同一进程只有一个线程重建，完成后原子替换引用；
- 实时 SQL 返回、但快照中缺失的 section_id，回表补读，不丢结果；
- 部署拓扑为办公室 + 北京双活，共连北京 RDS（新加坡后端已退役），generation 表对两节点都可见。

**分词**：
- 英文 / 数字 token 用正则 `#[0-9A-Za-z/"]+|(?:\d+/)?[0-9A-Za-z]+(?:/[0-9A-Za-z]+)*|\d+"`，保留 `#1`、`#1B`、`T1B/613`、`P4/27`、`20"`；
- 中文用二元组，并保留"1号"这类单字色号写法；
- 中文停用二元组来自 `sys_dict knowledge_stopword`。

**评分**：
- BM25（k1=1.2，b=0.75），字段权重：标题 ×3、标题路径 ×2、别名 ×4、正文 ×1；
- 查询词用 `whatsapp_glossary_<lang>` 双向扩展，扩展词权重 ×0.6。

**红线伴随召回**：top-K 命中某文档或某 knowledge_type 时，自动附带同文档、以及同 knowledge_type 中命中查询词的 `audience='redline'` 段（置顶返回，不占 top-K 名额）。

**对客状态**：每条结果带 `customer_status`（approved / pending / none）。**approved 唯一取决于是否存在该段的 active disclosure**。

**返回字段**：`library_id`、`document_id`、`revision_id`、`version_no`、`section_index`、`chunk_no`、`content_hash`、`heading_path`、`title`、`snippet`、`section_text`（可选）、`score`、`knowledge_type`、`unit_kind`、`audience`、`customer_status`、`authority_level`、`review_due`、`disputed`。

**四条现有链路的改造**（保留各自已有的行为）：

| 调用方 | 改造 | 必须保留的行为 |
|---|---|---|
| `/api/knowledge/search` 与现有工作台 | 改为调用 retrieval | 结果保留 `library_id` 并按文档去重；**同批**适配 `KnowledgeWorkbench.vue` 的搜索结果（key 改为文档+段落，字段由 summary 改为 snippet）。现有工作台从批 1 到批 3 期间始终可用 |
| `ai_job_service.retrieve_sources` | 召回改用 retrieval | 按 revision_id 聚合最高分，转为整数后写入 `KnowledgeAiJobSource`（唯一键为 job + revision）；`allowed_source_library_ids` 补上 all_readers |
| `whatsapp/assistant_knowledge` | 删除 32 次循环检索 | `_refresh_sources` / `revalidate_sources(fresh=True)` 支持 all_readers、新段落索引和污染标记；需要的完整段文本从 `section_text` 读取 |
| `reply_sources.retrieve_reply_sources` | retrieval 只用于在已授权段内打分 | **候选范围仍只限 disclosures**；保留"非 method 优先 + focus 分"的二次排序；保留 6 段 / 6000 字上限 |

### 3.3 目录 `catalog.list`

- 只读取发布修订的标题和大纲；排除托管库；裁掉没有已发布后代的目录；可按库和 knowledge_type 过滤；
- 超出上限时返回 `truncated` 和游标；
- 缓存键包含 generation 与 `beijing_today()`，日期变化时目录自动失效。

### 3.4 元数据：冻结与继承

- **写入边界**：`PUT /revisions/{id}/meta`
  - 目标是当前待审修订：返回 409；
  - 目标是当前已发布修订（审批通过后 `draft_revision_id` 仍等于 `published_revision_id`）：**自动 fork 一个新的草稿修订**（复制正文与元数据），在新修订上写入；
  - 只改元数据不改正文时，同样产生新修订，可以正常提交审批。
- **保存时继承**：`_create_revision` 自动继承基底修订的 `revision_meta`。段级元数据先按 `content_hash` 精确继承，未命中时按 `heading_path` 继承 `audience` / `aliases`。**正文哈希改变的段，`is_en_verified` 置为 false**：标准英文需要重新确认，在此之前不按"已审核英文"提供复制。
- **生效时机**：`approve_request` 在同一事务内依次执行：
  1. 切换 `published_revision_id`
  2. 重建 `sections`
  3. 激活元数据
  4. 执行 `disclosure_service.inherit`
  5. generation +1（事务最后一步）
  
  公告联动等外部钩子，**在事务提交后异步触发**，不进入审批事务，也不破坏 `announcement.review` 用 `commit=False` 的外层事务控制。

### 3.5 对客授权：单一真相源

- 编辑器把段落设为 `audience='customer_request'`，只表示"申请对客"。前台、扩展、自动回复中出现"已核准对客"及对客复制入口的**唯一条件**是该段存在 active disclosure。未核准的段和存量没有 section_meta 的段，一律按内部只读展示。
- **同屏双批**：审批人同时具备 `knowledge:review` 与 `knowledge_disclosure:review` 时（当前管理员即是），文档审批页直接列出本次变化的对客段，可一键"发布文档并核准对客口径"。只有普通审核人先批了文档的，对客段才落入 `/knowledge/disclosures` 待办。
- **哈希继承**：新修订中 `content_hash` 唯一命中的段，迁移授权（`inherited_from_id`）；零命中或多命中的段置为 needs_review，并通知管理员。
- **必带红线失败关闭**：`reply_profile.source_profile` 读取 `status='active'`，**以及 `is_mandatory AND status='needs_review'`**。后者会让 `resolve_binding` 显式失败，从而 `policies_available=False`，配合 KH-00 强制转人工。环境变量覆盖同时支持按 `(document_id, content_hash)` 和按 `(document_id, section_index)` 匹配（优先哈希），`blocked` 熔断仍然有效。
- **金额护栏**：`SourceChunk` 透传 `has_price_authority`，`reply_direct._price_unverified` 只用有价格授权的段为金额背书。`_configuration_signature` 改为接收 db，把授权表版本纳入签名。

### 3.6 下架、回滚与影响面

**`withdraw(document_id, reason)`**（需 `knowledge:admin`），同一事务内依次：
1. 从 `approval_requests(status='approved')` 按审批时间逆序，找首个未被标记 withdrawn / tainted 的修订作为回退目标；找不到则置 `published_revision_id=NULL`，状态回到 draft；
2. 回退目标还没有 sections 行时，即时重建；
3. 被下架修订的 disclosures 置 retired；回退目标恢复其历史已核准绑定（或执行一次 inherit）；
4. 取消挂起的待审请求；
5. 写入 flag 与审计；
6. generation +1。

**`revert(document_id, revision_id)`**：禁止指向 tainted 修订；复制正文与元数据生成新草稿，走正常审批。

**影响面 `GET /revisions/{id}/impact`**：只读汇总，加通知负责人。
- 邮件触达：沿用其已有的 `knowledge_changed` 复查机制，**不跨域写入非法状态值**；
- 销售研究：报告中的引用标红；
- 消息助手：结果标记需要复核；
- WhatsApp 回复：不持久化草稿，无需处理。

### 3.7 可见性与覆盖诊断

`GET /api/knowledge/admin/visibility?user_id=`：返回该账号可读的库及原因，以及其 MCP token、Agent profile 的知识工具情况。入口放在 `/knowledge/manage` 下的「覆盖诊断」子页。

**连带修复 `mail_outreach._company_knowledge`**：它目前取公司库前 20 篇文档，且**没有排除公告库**。公司库改为全员可读后，任何一次公告或文档改动都会让大量待发开发信因 `knowledge_changed` 集体阻断。改为：排除托管库；改用 retrieval 只取与本次开发信相关的段；复查时只校验实际引用的段。这项纳入 KH-4。

### 3.8 展会话术：不并入（2026-12-15 亮哥决定）

审查核实：`ark_expo_scripts` 服务于**内贸线下展会的 C 端试戴**，有三轨话术、C 端人群标签、证据点、品牌禁用词校验，`opener` 固定筛选 `track == "emotional"`。它与外贸 B2B 的 12 类骨架是两套东西。

**决定**：展会话术属于内贸，暂不并入知识库，也不做只读镜像；`/expo/scripts` 继续是它自己的唯一事实源，本方案不改动展会域。"话术以知识库为准"只适用于外贸销售话术与异议应对（12 类骨架中的「销售 SOP」「百问百答」等类）。原 KH-9 取消，日后若要并入，再按当时的需求单独立项。

### 3.9 对外接口

**HTTP（`/api/knowledge`）**

| 方法 | 路径 | 权限 | 用途 |
|---|---|---|---|
| GET | `/catalog` | knowledge:read | 首页计数与目录 |
| GET | `/search` | knowledge:read | 段落级检索，参数 `q, knowledge_type, unit_kind, audience, library_id, limit` |
| GET | `/documents/{id}/sections/{index}?revision_id=` | knowledge:read | 修订已过期时返回 409 `revision_superseded` |
| GET/PUT | `/revisions/{id}/meta` | knowledge:write | 见 3.4 的 fork / 409 规则 |
| POST | `/documents/{id}/withdraw` · `/revert` | knowledge:admin | 下架 / 回滚 |
| GET | `/revisions/{id}/impact` | knowledge:admin | 影响面 |
| GET | `/disclosures?status=` | knowledge_disclosure:review | 待重审 / 新申请 / 生效中 / 已熔断 |
| POST | `/disclosures/{id}/approve` | knowledge_disclosure:review | 入参：`is_shareable, has_price_authority, aliases, valid_until` |
| POST | `/disclosures/{id}/return` · `/block` | knowledge_disclosure:review | 退回修改（附意见）/ 熔断 |
| GET | `/update-items?status=` · POST `/update-items/{id}/done` · `/ignore` | knowledge:admin | 「待更新」列表与处理（KH-10 精简版） |
| POST | `/update-items` | knowledge:read | 业务员提交问题或建议（source_type=staff） |
| GET | `/admin/visibility` | knowledge:admin | 覆盖诊断 |

**MCP（外部 Agent）**
- 工具：`list_knowledge_catalog`、`search_knowledge`（段落级）、`get_knowledge_section`、`get_knowledge_document`。`get_knowledge_document` 的 `outline_only` **默认 false**，保持与现有 Skill 兼容；工具描述引导 Agent 优先用 catalog + section。
- 新增 `list_product_catalog_specs`：只读、不含价格，复用 `invoice.catalog_specs` / `reply_catalog`，打通"知识卖点 → 规范名 → 精确查价"。
- `search_knowledge` 与 `get_knowledge_section` 返回 `evidence_refs: [{evidence_ref: "knowledge:<doc>:<rev>:<sec>", content_hash, audience, authority_level}]`。

**OpenClaw**
- `/api/sales-automation/agent/knowledge/{catalog,search,sections}` 与 MCP 同义；
- 同步扩展 `sales_automation/schemas.py` 的 `ResearchKnowledgeReference`（当前 `extra="forbid"`）、侧车 `server.mjs` 的 Zod `.strict()` 与 `ark-client.mjs`；
- `_validate_knowledge_references` 接受段级引用，补上排除托管库、存活、污染、有效期和段哈希校验，文档级引用继续兼容。

**Agent Runtime**（决策 5-2，2026-12-17 收窄）
- **只有 `customer_order_copilot`** 升到 v6，白名单加入 `list_knowledge_catalog`、`search_knowledge`、`get_knowledge_section` 三个工具；6 步，单次运行上限 215,000 token。
- `repurchase_risk_analyst` 保持 main 上的 v5，`sales_discovery_shadow` 保持 v1：不升版本、不接知识工具，种子内容（提示词、输出 schema、limits）与 main 一致。理由：复购主要依据订单和跟进记录，话术知识帮助不大；影子 Agent 从来没有知识工具，它的预算变化只是预扣算法的连带影响。
- **预算（2026-12-16 选方案 A，12-17 简化）**，只保留三件事：
  - 全平台日预算默认值 2,000,000（`config.py` 默认值随代码发布，`.env.example` 同步）；
  - 单次运行上限沿用 profile 的 `max_total_tokens` 与 `max_steps`；
  - 最后一步不带工具收尾：到达 `max_steps`，或剩余额度不够再走一轮工具时，请求里去掉 `tools` 让模型直接给结论；还没有任何证据时直接失败。
- 知识工具对 Run 身份的单次输出不超过 12,000 B（前 3 条红线保留全文，其余降为摘要和引用编号），保证红线不被截断。
- ~~按 profile 切分日份额、`min_final_output_tokens` 收尾底线、前瞻预留算式、复购排队闸门与预算失败重排、客户工具 12 KB 上限~~：2026-12-17 取消。只有订单助手使用知识工具后，这些机制都没有存在的必要。
- `seed._evidence_array` 改为 `oneOf`：`fact:*` 保留客户信封；`knowledge:*` 用知识信封（evidence_ref、tool_call_id、source、evidence_content_hash）。同步更新 `_CUSTOMER_EVIDENCE_PROMPT`。
- 同步改造 `evaluation_service.validate_claim_evidence`（识别知识证据的 returned envelope）与 `evidence_validation.validate_ark_claim_evidence`（传入冻结在 AgentRun 上的委托人身份，校验库级 ACL 和段哈希）。
- **业务判断项（`risk_signals` / `next_actions` 等）至少要有一条 `fact:*` 证据**，知识证据只作为"公司口径"，不能单独支撑对客户的判断。

**Chrome 扩展**
- 在现有回复面板（输入框上方的展开面板：建议回复 / 聊天上下文 / 询盘与接管）新增「知识」页签，沿用 closed shadow root、纯 DOM 构建（不用 innerHTML）和深浅主题。
- 默认只有手动搜索框和快捷词；**用户主动点「按当前对话推荐」**且已同意数据说明后，才读取最近消息的关键词。
- 已核准卡片的主操作是「填入输入框」（复用 `composerController.ts` 的写锁与恢复原草稿），次操作是复制。
- 后端 `POST /api/whatsapp-translation/knowledge/cards`（JSON body `q`，最多 200 字符）：与 `reply_service._resolve_live_actor` 一样实时构造用户身份，校验 `knowledge:read` 与库级 ACL；**只返回 active、`is_shareable=true`、未过期且授权唯一的 public_fact disclosures**，以及同主题的红线提醒文本。

### 3.10 权限（红线 8）

| code | label | 说明 |
|---|---|---|
| `knowledge_disclosure:review` | 审批对客知识口径 | 入 `manual_grant_codes`，暂只授予管理员（决策 5-5） |

- `permissionCatalog.js`：`PREFIX_LABELS.knowledge_disclosure='知识对客口径'`；加入 `insight_collab.prefixes`，紧随 `knowledge_ai`（**现有知识权限归在 insight_collab 分组，不存在 knowledge 分组**）；在 `PAGE_PARENTS` 挂到 knowledge 下；`CODE_ACTION_LABELS` 设为「审批」。
- `navigation.js`：`MENU_GROUPS.knowledge.anyPermission` 加入 `'knowledge_disclosure:review'`。
- 跑 `permissionMatrix.test.mjs`。

## 4. 知识更新：「待更新」列表（KH-10 精简版，2026-12-17 起替代 v2 的捕获管线）

目标只有一个：事实变了，管理员能及时知道、知道该改哪篇。改知识仍由管理员在现有编辑器里完成，走现有审批（对客段同屏双批，见 3.5）。

**三种来源，进同一个列表**

| 来源 | 触发 | 入列内容 |
|---|---|---|
| 公告 | `announcement.review` 提交成功后**异步**触发（不进审批事务） | 用 preset `knowledge_update_extract` 从公告正文提取要点（有要点时一项，无要点时不入列），retrieval 给出最多 5 个可能受影响的段落 |
| 周会纪要 | 纪要发布后，管理员或上传人在纪要详情点「生成知识待更新」（按需触发，失败当场提示，可重试） | 同上，一条决策一项。纪要表和现有上传流程不改 |
| 业务员提交 | 扩展「知识」页签和现有知识工作台的「提交给管理员」按钮 | 提交人自己填写的问题与建议答复（可选关联文档）。不自动读取聊天记录；输入框提示不要粘贴客户联系方式 |

**处理**
- 管理员页 `/knowledge/manage` 下新增「待更新」子页：列表（来源、标题、可能受影响的文档、时间），操作「去编辑器」「已处理」「忽略」（忽略需填一句原因）。
- 「去编辑器」打开对应文档，在右侧显示这条待更新的内容，作为参考。不在服务端自动改写正文。
- 「待更新」子页标签上显示未处理数量。不发钉钉通知、不做超时升级；量起来以后再评估。

**约束**
- AI 调用走 `app.ai.service`，`snapshot_mode="metadata"`；提取要点用的值域在运行时注入（红线 7）。业务员提交的文字不发给外部模型。
- 公告触发的异步任务失败时，`logger.warning` + `print(flush=True)`，不影响公告发布。
- 不新增定时任务。

**v2 中取消的内容**：WhatsApp 后台扫描与准入、规则脱敏、问题聚类与高频问题榜、水位表、六类比对与权威门禁、收件箱与候选合并、48 小时升级、`disputed` 标记、案例库触发、周会结构化确认页、四个定时任务。日后若手动处理的量明显超出管理员能力，再按当时的数据单独立项。

## 5. 前端（对应原型）

| 路由 | 组件 | 权限 | 原型页 |
|---|---|---|---|
| `/knowledge/disclosures` | `DisclosureReview.vue` | knowledge_disclosure:review | ⑤ 对客口径 |
| `/knowledge/manage` | 现有工作台 + `KnowledgeMetaPanel.vue` + 「待更新」参考侧栏 + 「提交给管理员」按钮 | knowledge:read/write | ⑦ 编辑器 |
| `/knowledge/manage/updates` | `KnowledgeUpdateItems.vue`（「待更新」列表） | knowledge:admin | 原型无，按 `DictManagement.vue` 标杆做 |
| Chrome 扩展 | 回复面板「知识」页签 + 「提交给管理员」 | 设备配对 + knowledge:read | ⑨ 扩展 |
| `/knowledge/manage/diagnosis` | `CoverageDiagnosis.vue` | knowledge:admin | ⑩ 覆盖诊断 |

原型中的 ① 首页、② 速查、③ 收件箱、④ 问题榜、⑥ 周会确认、⑧ 速查抽屉，2026-12-17 收缩后不实施，仅留作日后参考。

**防误发规则**（代码层面强制）：
- 只有已核准卡片有对客复制和填入；
- 未核准的显示"对客口径待核准"，不提供对客操作；
- 内部策略只读；
- 红线置顶；
- AI 综合回答**不提供复制**，标注"仅供内部速读"；
- 没有标准英文时，先「生成 AI 草译」并在卡片内展开（黄底提示核对数字与条件），展开后才出现「复制草译」；
- 段落正文变了的，标准英文需要重新确认后才按"已审核"提供。

**规范**：
- 列表页按 `DictManagement.vue` 标记加 `ExpoLeads.vue` 编排（useListPage、FilterBar、TableTools、分页、`ListPageStatus` 五态）；
- 数字列左对齐，不固定列宽；操作列使用图标 + 文字的 link；
- 页头只放标题和一句描述，按钮和筛选放进卡片的操作行；
- 状态标签为胶囊样式；
- 弹窗 480 / 640 / 760 三档，抽屉 640；
- 概览卡用 `OverviewMetricCard`；
- 颜色只用 tokens.css；
- 动效按 DESIGN.md 的 motion token，完工后按 `review-animations/STANDARDS.md` 自查。

**原型说明**：原型中的样式变量已对齐 2026-12-15 的 tokens.css，但它只是视觉参考。Vue 落地时**不搬运原型 CSS**，直接复用 tokens.css 和现有组件。

## 6. 工作包与顺序

| 包 | 内容 | 依赖 | 估时 |
|---|---|---|---|
| **KH-00** | 自动接管在知识不可用时强制转人工（见 0.5）+ 回归测试 | 亮哥授权 | 0.5 天 |
| KH-0a | 生产只读导出 → 冲突清单 → 管理员拍板 → 清洗。**被绑定的 5 篇文档（341/343/350/351/398）冻结到 KH-5 上线后再洗** | 导出 | 2 天 |
| KH-0b | 合成评测集（四类，约 150 条）+ `scripts/knowledge_eval.py` + 基线 | — | 2 天 |
| M-1 | 批 1 结构迁移（sections、index_states、revision/section meta、disclosures、flags、visibility） | 迁移收口 | 1 天 |
| KH-1 | 切分器（边界兼容）+ 索引维护 + 历史发布回填 + 21/21 离线比对 | M-1 | 3 天 |
| KH-2 | retrieval + 四链路替换 + 工作台搜索适配 | KH-1 | 5 天 |
| KH-5 | disclosures 导入（哈希反查）+ 继承 + 必带失败关闭 + 金额授权 + 同屏双批 + 对客审批页 + 新权限 | KH-1、KH-00 | 4.5 天 |
| KH-6 | withdraw / revert / 污染名单 / 影响面（只读） | KH-1、KH-5 | 3 天 |
| KH-4 | visibility + ACL 联动（assistant、ai_job、mail_outreach）+ 覆盖诊断 | KH-2 | 2.5 天 |
| KH-3 | catalog + MCP 工具（含产品规格词表）+ OpenClaw（schemas、server.mjs、ark-client）+ Agent Runtime（**仅订单助手** v6、schema oneOf、两个校验器、身份）。2026-12-17 加一个瘦身包：复购、影子回到 main 现状，预算回到三件事（见 3.9） | KH-2 | 6 天（已完成）+ 瘦身约 1 天 |
| M-2 | 批 4 结构迁移：只建 `ark_knowledge_update_items` 一张表 | 批 1 合入 | 0.5 天 |
| KH-7 | 元数据冻结与继承、编辑器元数据侧栏、sys_dict 种子 | KH-1 | 4 天 |
| ~~KH-8a~~ | ~~主站前台：首页、速查、速查抽屉~~ | — | 2026-12-17 暂不做 |
| KH-8b | 扩展「知识」页签 + 卡片接口 + 填入输入框 | KH-5 | 4 天 |
| KH-10（精简） | 「待更新」列表：公告异步入列、纪要按需入列、业务员提交（扩展与工作台），管理员列表页与编辑器参考侧栏（见第 4 节） | KH-2、M-2；提交按钮依赖 KH-8b | 3~4 天 |
| ~~KH-11~~ / ~~KH-12~~ | ~~权威闭环、一线闭环~~ | — | 2026-12-17 取消 |
| KH-13 | 询盘必问项：自动接管按管理员维护的必问清单判断"还缺哪项、下一句问什么"（见 6.1） | KH-8b 上线 | 约 3~4 天（粗估，立项时细化） |

**发布批次**：
- 批 1：KH-00 → KH-1、KH-2、KH-5、KH-6。**哈希继承和必带失败关闭随批 1 上线**，之后才允许清洗被绑定文档。
- 批 2：KH-3（含瘦身包）、KH-4、KH-7。
- 批 3：KH-8b。（原 KH-9 展会话术已取消，见 3.8；KH-8a 暂不做，见 0.6）
- 批 3 之后：KH-13 询盘必问项（2026-12-16 亮哥决定）。
- 批 4：M-2 + KH-10 精简版。

### 6.1 KH-13 询盘必问项（2026-12-16 立项，批 3 之后开工）

来源：同行自动回复 Agent 的「挖需求·答证问推」模板（按产品类型 → 纹理 → 长度 → 密度依次追问，每个答案配证明话术与推进话术）。只借鉴其"按固定顺序补齐询盘信息"的结构，不照搬其内容与分类。

- **问题**：自动接管的 `AUTO_RULES` 只要求"推进一个下一步"，问什么由模型临场决定，存在漏问、重复问、顺序乱。
- **做法**：
  - 必问项清单（项名、顺序、判定"已获取"的说明、适用产品线或市场）存 `sys_dict` 或专表，由管理员维护，运行时注入（红线 7），不写死在提示词里。
  - 复用回复记忆（`reply_memory`）已有的 need / question 记录判断哪些项已获取，模型每轮只追问顺序最靠前的缺项，一次最多一项，客户已答或已拒答的不再追问。
  - 扩展面板展示"已获取 / 待问"进度，供业务员接管时参考。
- **边界**：
  - 我方产品线与同行不同，**不引入同行的纹理分类**；必问项的具体内容由管理员按我方产品定。纹理字典与"证明要点 / 推进话术"单元类型本期不加（2026-12-16 亮哥决定）。
  - 推进类话术与其他对客内容一样必须经对客口径核准，自动接管只用已核准内容。
  - 证明图片随回复发送不在本包范围，待批 3 扩展页签上线后再评估。

**进度**（2026-12-18）：批 2 瘦身、KH-8b、KH-13、M-2 + KH-10 精简版均已完成并合入本地 main。本期刻意未做，2026-12-18 亮哥确认暂不做：卡片 AI 草译（第 5 节防误发规则中的草译流程）、必问项按产品线或市场分清单；回复链路三个既有缺陷（0.5 节）、扩展依赖漏洞升级同样暂缓。

~~KH-12 开工前的离线回放门禁~~：KH-12 已取消，门禁随之取消。

## 7. 测试计划

| 层 | 必测项 |
|---|---|
| 自动回复安全 | **3 条必带红线中只有 1 条 needs_review、其余 2 条 active 时，自动接管强制转人工、零外发**；`knowledge_unavailable` 时强制 handoff；`has_price_authority` 护栏；环境变量 blocked 覆盖（按哈希和按序号两种匹配） |
| 切分器 | 生产快照 21/21 序号与哈希一致；纯标题段不进召回；超长段子块；表格和列表不拆 |
| 检索 | 软删、归档、撤回、托管库、withdrawn、tainted 不出现；**段级 valid_from 生效前不召回，valid_until 到期只下线该段**；all_readers 与成员 ACL；`#1` / `#1B` / `T1B/613` 精确命中；IDF 压制泛词；术语扩展；红线伴随召回；SQLite 与 MySQL 结果同构 |
| 并发与一致性 | 多线程同时触发 generation 重建只重建一次；快照缺段时回表补读；检索不 commit，助手外层锁在检索后仍持有 |
| 元数据 | 已发布修订写元数据会自动 fork；待审修订写元数据返回 409；正文变化后 `is_en_verified` 置 false；只改元数据也能提交审批 |
| 对客授权 | 唯一命中继承、零命中或多命中置 needs_review；未核准段在扩展和工作台中不可对客复制；同屏双批；退回修改；扩展卡片接口校验 knowledge:read 与 ACL |
| 生命周期 | withdraw 回到上一已批准且未污染的修订，授权恢复、待审取消；revert 拒绝 tainted 修订；影响面只读，不写非法状态 |
| Agent | MCP、OpenClaw、Runtime 三条接入面：白名单、段级与文档级引用、`evidence_refs`、`oneOf` schema、两个校验器、"至少一条 `fact:*`"规则；目录不泄露草稿标题；`outline_only` 默认兼容；复购 v5、影子 v1 的种子与 main 一致且白名单不含知识工具；到达 `max_steps` 或额度不够再走一轮工具时，最后一步不带 `tools` |
| 待更新列表 | 公告发布成功后异步入列，提取失败不影响公告发布；纪要按需生成可重试且不重复入列；业务员提交不调用外部模型；只有 knowledge:admin 能看列表和处理；忽略必须填原因；时间字段覆盖服务器非东八区 |
| 兼容 | 批 1 上线后、批 3 上线前，`KnowledgeWorkbench.vue` 搜索与打开文档正常；邮件触达不会因公告改动被集体阻断 |
| 时间 | 全部用 `beijing_now/today`；覆盖服务器非东八区，以及北京时间 00:00 前后的 valid_from / valid_until / review_due |
| 前端 | 权限矩阵；三类卡片的操作显示规则；五态；390 / 768 / 1280 宽度 |
| 评测门禁 | `knowledge_eval.py` 达到第 0 节阈值，作为 KH-2、KH-3、KH-8b 的合入条件 |

## 8. 发布与回滚

- 只用 `deploy/deploy.bat`；生产迁移由部署入口执行。
- **批 1 发布前**：在生产只读快照上离线验证 21/21；发布后与发布前 7 天对比 WhatsApp 回复的转人工率与失败关闭率。
- **回滚**：
  - 代码按工作包回退；迁移都是新增表或列，不 downgrade；
  - 对客授权用环境变量 blocked 可以不发版就熔断任意段；
  - 错误知识用 withdraw。
- 每批发布后在 `docs/handoff.md` 登记全局发布记录。

## 9. 条件阶段：语义检索

KH-8b 上线 4 周后，若评测集跨语言 / 同义问法子集的召回率 < 0.8，才立项。届时扩展 `app.ai` 的 embedding 协议与计价方式（不改动现有聊天 Provider 协议），段向量存表，在进程内与 BM25 用 RRF 融合。

## 10. 风险

| 风险 | 缓解 |
|---|---|
| 清洗或改版让必带红线失效，自动回复无约束外发 | KH-00 强制转人工；needs_review 的必带红线显式失败；被绑定文档冻结到 KH-5 上线 |
| 员工私人聊天被送往外部模型 | 2026-12-17 起不扫描聊天；业务员提交的文字只给管理员看，不发外部模型 |
| 公司库改为全员可读 | KH-0a 人工核对；只改公司库且非托管库；连带修复邮件触达的知识耦合 |
| 管理员单点负担 | 待更新列表只做提醒，改动走同屏双批；先跑 4 周看量，再决定是否按模块分配负责人或恢复部分自动化 |
| 展会话术 | 不并入（3.8），本方案不触碰展会域 |

## 附：v1 → v2 修订对照（第三轮审查）

| 审查项 | 处理 |
|---|---|
| S1 必带红线失败关闭 | 采纳。另外发现这是现存的线上问题，单列 KH-00 |
| S2 哈希与序号兼容 | 采纳，并改用更稳的做法：切分边界与现行算法一致，由构造保证兼容，超长段只切召回子块 |
| S3 元数据冻结 | 采纳：fork / 409 规则 + 按哈希与标题路径继承 + 英文失效标记 |
| S4、R1 对客双轨 | 采纳：disclosure 为唯一真相源 + 同屏双批 |
| S5 Agent Runtime 契约 | 采纳：oneOf schema、两个校验器、身份入参、"至少一条 `fact:*`"、3 个工具、max_steps 12 |
| S6 私人聊天与水位 | 采纳：四重门禁、水位表、只读入站、例句 ≥ 3 个会话；删除不存在的 actor_type 假定 |
| S7 段级有效期 | 采纳：段级 valid_from / valid_until / applicability，实时日期过滤 |
| M1 下架联动 | 采纳 |
| M2、R5 展会话术 | 列为二选一交亮哥决定；亮哥定为不并入（3.8） |
| M3 链路兼容 | 采纳五项，含邮件触达 |
| M4 OpenClaw schema、outline_only | 采纳 |
| M5 迁移与命名 | 采纳：末尾追加 Enum、方言类型、复数与布尔前缀、影响面只读 |
| M6 检索细节 | 采纳：红线伴随召回方向、色号分词、快照锁、钩子移出事务 |
| M7 捕获缺列 | 采纳；R2 取消服务端自动改写 AST，改为编辑器侧栏 |
| M8 顺序与估时 | 采纳：KH-5 进批 1、每批一个迁移、估时上调、补测试 |
| R3 管理员直达编辑器 | 采纳 |
| R4 产品规格词表 | 采纳 |
| R6 权限分组 key | 采纳 |
| P1~P4 原型 | 已改，详见原型目录 README |
