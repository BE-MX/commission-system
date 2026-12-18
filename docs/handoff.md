## 2026-12-18 知识中枢 KH-8b、KH-13、KH-10 精简版与 OpenCode 门禁识别合并回 main（已合并，随本次推送，未部署，Claude）

- 经亮哥授权，`claude/knowledge-update-items-integration` 快进合入本地 main，基点 `1eac5eb8`。实现由 Step 5（OpenCode，`opencode/*` 分支）完成，Claude 收尾修正。
  - KH-8b：WhatsApp 扩展「知识」页签和 `POST /api/whatsapp-translation/knowledge/cards`。只出 active、`is_shareable=true`、未过期、授权唯一且哈希匹配的 `public_fact` 段，正文不带标题，附适用条件与同主题红线；查询词只在请求体，审计只记长度和哈希。工具栏「知识」直接打开页签，不读聊天、不生成话术；「按当前对话推荐」须主动点击并已同意数据说明。
  - KH-13：询盘必问项。管理员在字典管理维护 `whatsapp_inquiry_must_ask`（code、label、sort、is_active、remark=判定说明），运行时注入；种子只有一条停用示例，未启用前回复行为不变。回复返回 `must_ask` 进度，扩展「询盘与接管」页签显示。KH-00 转人工与价格护栏不受影响。
  - KH-10 精简版：迁移 `307_knowledge_update_items`（接 306，单 head）。公告审批提交后异步提取要点入列（按发布修订幂等，失败不影响发布），纪要详情按需生成（可重试、不重复），业务员在工作台和扩展「提交给管理员」（文字不发 AI）。`/knowledge/manage/updates` 由 `knowledge:admin` 处理；引用按查看人权限过滤，不存正文摘要。
  - git 门禁：`opencode` 身份与 `OPENCODE_SESSION_ID` 运行时特征。
  - 扩展版本 1.9.0。
- **验证**：使用隔离 SQLite，未连生产。
  - 后端相关测试 700 项中，只有 2 项 `test_agent_runtime` 既有失败；询盘必问项、WhatsApp 回复及卡片测试 173 项全过。
  - 扩展 342 项通过；前端构建、权限矩阵、`test:knowledge-updates` 通过。
  - 门禁测试 76 项通过（2 跳过）；约定检查红 0，黄项为两个设备鉴权端点，均有豁免注释。
  - `scripts/knowledge_eval.py` 四项门禁达标：召回 0.9825、红线伴随 1.0、无答案识别 0.9667、污染 0。
  - 审查：KH-8b 两轮、KH-13 一轮、KH-10 两轮 Claude 独立复审；Claude 写的修正由 Codex（gpt-6.2-sol）审查，其 P2（清洗后同名 code 合并进度）已修。
- **部署前须知**（部署另行授权；批 1、2 的须知见下一条）：
  1. 迁移 307 随部署执行。
  2. 扩展 1.9.0 需重新分发；旧扩展可兼容新后端，无顺序约束。
  3. 上线后在字典管理填写并启用实际必问清单。
  4. 部署前建议在真实 WhatsApp 页面验收扩展知识页签与提交入口。
- 推送：2026-12-18 亮哥批准，连同上一条（KH-00、批 1、批 2）一次推 main，推送前已合入远端最新 main（含出库自动核对等三条分支），以远端 main 包含本条为准。部署：否，发布需另行授权。
- 亮哥 2026-12-18 决定暂不做：卡片 AI 草译、必问项按产品线或市场分清单；回复链路三个既有缺陷、扩展依赖漏洞升级、下列小项。
- 已知未修小项：熔断配置写错时每次检索重复告警；卡片填入合并换行；管理员无权看关联文档时提示文案易误导；扩展依赖 8 个已知漏洞（3 严重，非本次引入）。

## 2026-12-17 知识中枢 KH-00、批 1、批 2 与 DSH 证据上报修复合并回 main（已合并，随本次推送，未部署，Claude）

- 经亮哥授权，集成分支 `claude/knowledge-hub-integration` 快进合入本地 main，基点 `origin/main` `01fc2a65`。合入内容：
  - KH-00：自动接管在知识不可用时一律转人工；
  - 批 1：切段、统一检索、对客口径、下架与回滚；
  - 批 2：目录、MCP 与 OpenClaw 知识接口、订单助手 v6 接入知识工具、元数据侧栏、覆盖诊断。2026-12-17 已瘦身：复购 v5、影子 v1 与原 main 一致；预算只保留日总额（默认 2,000,000）、单次上限、最后一步不带工具收尾；
  - `antigravity/dsh-tool-succeeded-evidence`：DSH worker 的成功事件改为只上报 `{call_id, output.evidence_refs}`。此前自 2026-08-31 起这类事件全部被后端拒收，内置 Agent 拿不到工具证据。
- 设计与取舍见 [知识中枢设计 v3](requirements/2026-12-15-knowledge-hub-design.md) 0.6 节。
- **迁移改号**：开发时用的 `303_knowledge_hub_batch1` 与 main 的 `303_dynamic_print_channels` 撞号，已改为 `306_knowledge_hub_batch1`，接在 `305_invoice_declarations` 后，Alembic 只有一个 head。
- **验证**：使用不含 `.env` 的检出和 SQLite，未连生产。
  - 后端全量（排除需真实 MySQL 的 `tests/portal_mysql`）：75 失败、1 错误。同样命令在 `origin/main` 上为 74 失败、1 错误。唯一多出的 `test_platform_timezone` 时钟文本守卫已修复，修后相关 602 项中只剩 2 项既有失败。
  - DSH worker 26 项通过；OpenClaw 94 项通过。
  - 前端构建成功，权限矩阵通过；知识前端测试除 `knowledgeAiResources` 的 4 项既有失败外全过。
  - 约定检查无违规。
  - 独立审查：瘦身两轮（第二轮通过）；DSH 修复一轮，通过。
- **部署前须知**（部署另行授权）：
  1. 先部署后端，再部署 OpenClaw 侧车，因为搜索响应结构变了，侧车 Zod 为 `.strict()`。
  2. MCP `search_knowledge` / `get_knowledge_section` 为段级返回，需通知外部 MCP 使用方。
  3. 部署后：
     - 在 `/system/ai` 手动更新 `mail_outreach_generate` preset；
     - 给审批人手动授予 `knowledge_disclosure:review`；
     - 调用 `POST /api/knowledge/disclosures/import`，把对客口径从 JSON 切到数据库。
  4. 生产 `.env` 若写死 `AGENT_RUNTIME_DAILY_TOKEN_BUDGET=200000`，需删掉或改为 2000000。
  5. 21 条回复绑定都没有 `has_price_authority`，在亮哥指定可报价段落之前，带价格的自动回复会全部转人工。
  6. 公司库改为全员可读之前，必须先完成 KH-0a 生产只读导出核对。
  7. DSH 修复需要连同 worker 一起发布，内置 Agent 才能拿到证据；如有条件，跑一次 `RUN_REAL_DSH_SMOKE=1`。
- 主目录中别人未提交的 `docs/README.md`、`docs/document-catalog.md`、`docs/handoff.md` 改动，合并前暂存，合并后恢复，内容未动。

## 2026-12-18 出库自动核对、公开资料查询工具、发票删除按员工范围合并回 main（已合并，随本次推送，未部署，Claude）

- 经亮哥批准（待办 269「12-17 可合并清单」），三条分支依次以合并提交合入 main，基点 `01fc2a65`，无数据库迁移，无冲突：`codex/outbound-auto-verify`（`9e4292cb`，合并提交 `8d1d6e41`）让出库轮询器建单后自动核对；`codex/public-catalog-tool`（`27ef0b20`，合并提交 `c3c58d18`）新增公开资料查询脚本 `scripts/public_catalog/`；`codex/invoice-deletion-employee-scope`（`fcaeba6c`，合并提交 `cc22aa06`）让订单发票删除按员工数据范围判断。
- `codex/invoice-deletion-employee-scope` 改了已有测试 `backend/tests/test_invoice_deletion.py` 和 `backend/tests/test_invoice_soft_deleted_receipt.py`：拆分测试准备步骤，补齐导入和镜像数据，没有弱化断言。
- 合并后复跑：约定检查（以 `01fc2a65` 为基点）无违规，diff --check、node --check、compileall 通过；出库轮询器测试 196 项、公开资料 69 项全过；后台相关测试在不含 `.env` 的临时导出里用内存 SQLite 跑 326 项全过（含门户 5 个文件），没有连生产或小满；lint:design 0 错误，主站构建成功，git_sweep --no-fetch 已跑。新增失败 0。没有跑全量测试。
- 推送：本次已批准，仅推 main 一次，以远端 main 包含本条为准。部署：否，线上行为不变；发布需另行授权。

## 2026-12-17 建单后自动申报（隔离联调通过，未部署）

- `codex/waybill-auto-declaration` 支持建单确认后自动预填和提交，缺项打开本票草稿。使用隔离方舟测试订单，DHL C、D、9610 及 FedEx C 均获测试接口受理。另验 D 类漏填合同号先留草稿，补齐后受理。未验证最终放行，沙箱不打印。
- 正式启用前按[申报资料配置](invoice-shipping.md#配置已核准的申报资料)核准企业、平台及商品组合，确认各渠道默认值和 C 类外币汇率。空配置仅预填，旧客户端仍单独制单。沿用迁移 305。

## 2026-12-17 订单发票物流面单与申报（已完成测试环境联调，未部署）

- `codex/order-declarations` 已包含原 DHL 双账号改动并接入主分支多打印机管理，无需重复合入旧分支。订单发票电脑和手机菜单支持从已出单运单办理申报。上线前核对迁移 305、独立申报权限、月结绑定和分渠道开关。
- DHL 普货、报关共用原月结账号，分别提交 C、D 类，9610 锁定跨境账号。三票隔离方舟订单均在 MyDHL 测试环境建单并获 DPS 受理。D 类新增独立开关、合同协议号和代码表。
- 隔离方舟订单已接通 Ship 沙箱及 iClear 测试环境。已验证建单、面单预览、HS 查询和申报要素、草稿、漏填拦截、C 类受理、防重复以及手工和定时回查。测试环境尚无回执数据，未验证实际放行。DHL 受理后需人工核实最终结果，FedEx 9610 继续官网办理。后续按[配置与验收](invoice-shipping.md#在线申报配置与联调)核对正式权限，生产未启用。

## 2026-12-16 发票同步占锁、回款生成测试和发票进度恢复合并回 main（已合并，随本次推送，未部署，Claude）

- 经亮哥批准（待办 241），三条分支依次以合并提交合入 main，基点 `88dcc96b`，无数据库迁移：`codex/invoice-sync-lock-duration`（`251d59e8`，合并提交 `eccae70c`）缩短订单同步和回款生成的占锁时间；`codex/presale-receipt-net-guard`（`369a13ff`，合并提交 `b5ab66c7`）只改测试，核对预售收款金额和定时发送授权；`codex/investigate-invoice-progress-503`（`ce5c4bba`，合并提交 `1309819f`）让发票进度在服务器暂时不可用（503）后自动恢复查询，切到方舟其他页面时暂停查询。
- 只有 `backend/tests/portal_mysql/test_mysql_receipt_generation.py` 一处冲突，整份采用 `codex/presale-receipt-net-guard` 的版本，已核对逐字一致。
- 测试在不含 `.env` 的临时检出里跑，数据库用一次性的本机 MySQL 8.4.11，没有连生产。三条分支改过的后台测试 177 项全过，网页测试 46 项全过，网页构建成功，约定检查无违规。隔离数据库：回款生成 9 项和 55 项、占锁 48 项全过；回款权限 13 通过、21 失败，基点同为 13 通过、21 失败，失败项逐条同名，原因是隔离库缺少相关数据表。新增失败 0。没有跑全量测试。
- main 推送经批准仅此一次，以远端 main 包含本条为准。未部署，线上行为不变；发布需另行授权。

## 2026-12-16 北京历史发布目录清理工具合并回 main（已合并，未推送，新版未安装，Claude）

- 经亮哥批准（待办 223），`codex/beijing-checkout-retention`（`5876f47d`）以合并提交 `8730ff57` 合入本地 main，基点 `c2c5abf9`，无冲突。只合这一条，共 6 个提交、5 个新增文件，都在 `deploy/` 下，没有改动已有文件，无数据库迁移。用途、保留规则和安装步骤见[北京历史发布工作树](../deploy/checkout-retention.md)。
- 合并后在 Windows 上跑 `deploy/tests/test_checkout_retention.py`：43 项通过，5 项只适用于 Linux 的跳过。约定检查无违规，设计检查仅有 1 条已登记的对比度提示。
- 北京此前已用旧版工具删除批准清单内的 166 份历史发布目录，本地留存的执行清单逐份记为已删除。本次合并没有连接服务器。新版安装另行进行，结果见待办 223。

## 2026-12-15 选色工具图片加载优化已发布（北京与新加坡静态站）

- [北京站](https://color-guide.leshine.cloud/) 和 [新加坡站](https://color-guide.leshine.work/) 使用相同制品 `5f62a1a275689b2d98f3ff33463b64b41e957f8c12c0c03585080a4f57834ea7`。两站均已通过 HTTPS 逐文件核对 293 个文件，203 个按内容命名的图片资源启用长期缓存。构建与验收见[选色工具部署](../deploy/color-guide.md)。
- 39 个色样和 39 张模特图的原文件合计 92.94 MB。整套预览按浏览器选用的尺寸分别为 1.46 MB（384 像素）和 3.67 MB（640 像素）。放大图保留原尺寸。38 色和 39 色 ZIP 与上版逐字节一致，仍提供原图。回退版本为下方 39 色制品。

## 2026-12-15 39 色现货选色工具已发布至北京和新加坡（仅静态站）

- [北京站](https://color-guide.leshine.cloud/) 和 [新加坡站](https://color-guide.leshine.work/) 均已上线 39 色版。Piano Color 新增 `#P1B/2`，排在 `#P2/8` 之前。新下载包收录 78 张图片，原 38 色下载地址保留。
- 两地均通过[选色工具专项入口](../deploy/color-guide.md)发布，制品 `28e6433f7b0a261624d18bd7d63c019df114e0b359dcc1ad30c76b343acd3381` 与原 39 色候选一致。两站各 90 个文件经 HTTPS 读回比对通过。上一版本均保留为下方 38 色制品。未改方舟导航草稿、后端或数据库。

## 2026-12-15 现货选色工具新加坡镜像首次上线（38 色，已由上方 39 色版替代）

- [海外镜像](https://color-guide.leshine.work/) 使用新加坡本机文件，与[北京站](https://color-guide.leshine.cloud/) 当时的 38 色版一致。两地制品均为 `fcdc3feb31205fc5138b2a2059205ac292b2f5bd60afa76d7bd5f4aa81afc8cc`。首次镜像未改北京站、方舟菜单、后端或数据库。
- 新加坡公网 HTTPS 逐一下载 87 个文件，SHA-256 全部匹配北京线上文件，图片包内 76 张图片校验通过。HTTP 保留路径和查询参数跳转 HTTPS，隐藏文件、API 和不存在的资源均返回 404。独立证书已签发，Certbot 自动续期计时器处于活动状态。
- 两地更新独立执行，见[选色工具专项发布](../deploy/color-guide.md)。新加坡发布支持见提交 `4188fb8b`。

## 2026-12-15 原出库续同步合并回 main（已合并，随本条推送，未部署，Claude）

- 经亮哥批准，`codex/invoice-completion-outbound-sync`（`8e7623d1`）以合并提交 `aedc69b4` 合入 main，基点 `e7a11785`，无冲突。只合这一条。小满已受理但仍待核对的原出库任务，期间新增普通人工回款并核验生效后，可以继续原任务，不再被「完整本地绑定已变化」拦住。无数据库迁移。
- 测试在不含 `.env` 的导出副本里跑，数据库指向无效地址，没有连生产，也没有向小满或钉钉发送。后台 156 个回款、出库、发票、验货、库存相关文件：3114 通过、17 失败、6 跳过；基点 155 个文件为 3085 通过、17 失败、6 跳过，失败项逐条同名。
- 前端全部 `tests/*.test.mjs` 同命令对比：候选 2510 通过、57 失败，基点 2505 通过、57 失败，失败项逐条同名，新增 5 项全过。约定检查无违规。新增失败 0。
- main 推送经批准仅此一次，以远端 main 包含本条为准。未部署、未做浏览器或生产验收，线上行为不变；发布需另行授权。

## 2026-12-14 原出库续同步接入 main 并修复库存等待和仓库授权（本地候选，未推送、未部署）

- `codex/invoice-completion-outbound-sync` 在 `35b56b16` 合入 `aaa5fceb`，保留双方交接历史。库存忙异常原先被外层转成普通失败，现保留原异常，发票后续任务返回 `pending / inventory_busy`，不重复发送。
- 发票入口续接仓库发起的任务时，在读取回款前继承原仓库权限要求并检查单据范围。锁内核对原任务，取证后再次检查权限，撤权时返回 403，不写核验审计。小满受理后中断、再补回款仍报 409 的场景与 main 相同，未改动。
- 两条新增回归修复前均失败，修复后定向 215 项全过。两边按相同分组运行 149 个核心文件，候选 2711 通过、16 共同失败、23 跳过，main 另有 20 项失败。门户 SQLite 两边 1071 通过、14 共同失败、2 跳过，MySQL 默认组两边 34 通过、2953 跳过。共同失败同名同因，新增失败 0。两边运单 25 项、前端 39 项及主站构建通过。独立复审通过，未做浏览器或生产验收。

## 2026-12-11 原出库续同步接入 main（本地整合候选，未推送/部署）

- 原修复 `b7e8449028bff05181c93010c910bebeea0676c6` 保持不变，将只读冻结的远端 main `742db4efc9c483b5c8f1dd87289d2a7fb52c7aaa` 合入主题分支；包含 `280a4104`，不更新本地 main。唯一交接冲突逐条保留原产品改单修复条目、main 手机版发票与运费工具条目，各出现一次，没有覆盖另一侧或整理旧文档格式。
- 按任务允许的等效集成范围，同命令同环境运行143个发票/回款/出库/库存/资金/权限/办理权/共享锁测试文件；原批次候选 `2547/29/0/23`、main `2527/49/0/23`。本地假服务整文件补验两边12项通过，4项描述顺序差异固定种子复核同因；同2599节点纳入补验后候选 `2553/23/0/23`、main `2533/43/0/23`（通过/失败/错误/跳过），新增失败0，main新增规格独有失败20项，既有失败按节点与原因一致。原五文件定向213项全部通过，包含在这组中，不重复加算。
- 两份运单补验两边25项通过；门户SQLite两边1071通过、14失败、2跳过（本轮同名同因，旧Mock/范围校验未扩改）；门户MySQL默认组两边34通过、2950项因未提供显式隔离选项跳过。前端三文件两边38通过、1个既有 `updateReceiptScope` 模拟缺失失败，新增5项与手机版15项均通过；两边主站构建通过。严格约定、共享锁静态、83项Git/检查脚本测试通过，设计仅有1条已登记对比度提示。
- 历史现场状态以调度中心已留档的2026-12-10待办161验收记录为据：尹德魁261226已由另一条恢复路径完成，原出库已删除，历史旧单补齐方案已作废，不再安排该历史原单续接。本轮没有生产复验；本候选代码已由调度者确认独立审查通过，当前为待合并发布的通用修复。
- 全仓主体试跑曾因任务临时启动器缺Windows子进程入口保护而递归pytest，已停止自有进程并修好；原阻塞两规格1.52秒通过。该试跑未完成，不计通过；最终以等效集成及补验为准。未读取凭据、未连生产库/主机、未推送/部署；本轮实现与验证独立完成、未委派。命令、完整失败/跳过节点与树校验证据在 `tmp/invoice-completion-main-retest/report.md`。

## 2026-12-10 尹德魁产品改单后原出库待核对（Codex，本地验证，未提交）

- 已纠正原转述：原消息是尹德魁“修改了一下产品”，没有“只改顺序”的材料，也不能确认“完成”对应哪个编辑器按钮。真实商品增删/替换后同步原订单和待出库单属于既有设计；供应商接受但立即读回缺行的原因仍未知。
- 调度者只读证据：发票2709/小满订单28300（105989790178285）09:11已更新；原出库96158/105989791300033事件27702为sync_uncertain，目标7行、实际2行。09:49上一补齐行已出现，缺行6→5，满足继续原任务的进度条件；09:53点击的是订单发票同步，被保护拦截且无新发送，并未触发原出库的同步入口。
- 09:55正确原出库入口仍报“原出库执行权或完整本地绑定已变化”。调度者只读精确复算：仅在比较副本移除09:25新增并成功的无附件人工回款2567，即精确重建原v2哈希，其他业务均未变；根因已在隔离环境复现并局部修复。新模块outbound_receipt_recovery只允许任务后新增、已核验生效的无附件普通人工回款：先精确重建旧全量哈希，再解锁读取原订单/唯一出库/完整回款及详情，重新授权并比较全部当前投影、核验资金，记录不可变审计，只允许本次请求内同一完整投影继续。原START/计划/回款不改；v1及其他资金、业务变化仍阻止，后续请求重新取证。
- 正确现场入口为“出库管理（小满流程）→原单→更多→同步订单”，需invoice:sync与shipping_inspection:write及当前单据可见范围。recover状态下此点击会自动核对并逐行补齐，单次点击可连续补剩余5行，不能当只读预览。当前修复仅本地，先不要再点；独立审查及批准发布后，仍须另行批准原96158/27702继续补齐最多5行与对应审计/库存核验写入。接受回执不能用于“确认未生成”释放锁，完整7行核验后才允许按最新资料完成验货。
- 故障前测试以同一409失败；修复后资金、商品、并发变化及原防重复/重验保护均有针对性回归。较宽后台212项通过，最后定向27项通过，新增前端5项通过。约定检查代码增量无违规（本地缺设计检查依赖，本轮无界面修改）；git_sweep --no-fetch已跑，仅本地快照。原无关invoiceSavedSync测试存在1条缺模拟依赖的基线失败，未修改。
- 分支codex/invoice-completion-outbound-sync，基点本地main b59e019c；本工作区独立完成，实际gpt-6.1-sol/high，无生产/小满访问，无提交、合并、推送或发布。具体入口、停止条件、拟批准写入范围、尹德魁回复草稿及命令证据交调度者；此交付不能标记生产已恢复。

## 2026-12-14 订单发票物流面单（codex/invoice-carrier-labels，本地开发，未部署）

- 订单发票桌面和手机版操作菜单新增「物流面单」。直接从发票获取收件信息和商品，支持 FedEx / DHL 建单、历史面单预览、正式票登记跟踪、按渠道排队打印及补打，不生成出库、验货或独立申报记录。见[操作与配置](invoice-shipping.md)。
- 隔离库模拟生产订单通过方舟接口连接两家测试环境。DHL 中国至美国两页、FedEx 中国至英国四页均可逐页预览，测试票未写跟踪或打印任务。FedEx 至美国样例返回 503。正式项目认证可用，之前 FedEx 校验接口返回 403，须核实 Ship 权限。已在本地核对新增的九位发件账号及两家共用地址，联系人按发票归属业务员带入。DHL 正式制单权限及两台设备实物出纸仍待确认。
- [方舟打印助手](../services/ark-print/README.md)使用同一个 x64 安装包。办公室服务器管理队列，两台 USB 工作站主动领取 DHL 和 FedEx 面单，已移除后端直接向共享打印机发送任务的方式。已做隔离库与 Windows 客户端协议联调、内存渲染、安装包解包校验；未在现场安装。发布前须授权配置管理及两渠道独立密钥，核实 HTTPS、打印机和实际纸型。
- 未改线上配置或权限。发布前复核迁移 302 的前驱和其他分支 301 的合并顺序。默认测试模式，需按授权配置两端建单环境和办公室打印服务。

## 2026-12-12 main 3cec7750 发布办公室和北京：已全局发布完成（出库轮询器 15:25 经受审接续收尾，Claude）

- 发布前实读：办公室和北京都运行 `280a4104`（12-10 已全局发布，本文件此前缺这条记录），共享库 `299_invoice_delegate_receipt`。本次上线订单发票手机版、WhatsApp 保护性暂停修复、内贸跟进选同事加协作人（迁移 300）、内贸明细导出订单金额四项；运费计算器等其余项已在 `280a4104` 上线。12-08 遗留的仅准备计划任务此前已移除。办公室 WhatsApp 连接器 `.env` 与服务环境都没写 `WHATSAPP_MAX_DISK_BYTES`，新代码默认 2 GiB 直接生效，未改配置。
- 迁移账号：首次准备时 `ark_migrator` 被 RDS 拒绝，原因是办公室公网出口 IP 已从 `39.65.78.146` 变为 `112.255.100.180`（联通青岛）。经亮哥批准，调度方在数据库把该账号允许主机改为新地址（密码和权限不变），之后从办公室登录正常。办公室出口再变时，迁移会同样被拦。
- 已上线（受管发布 release_id `a7cb0f4ba7064f128b36c7e04cdde7d6`，不含新加坡）：办公室与北京后端均运行 `3cec7750`，`/health` 正常；办公室 `CommissionSystem`、`WhatsAppConnector` 运行中；北京主站、客户媒体、客户订单三个静态站已切换；共享库 `299` → `300_dom_fu_scope_source`，`ark_dom_followup_scopes.grant_source` 已读回。
- **13:53 首次收尾受阻**：最后一步北京 OKKI 出库轮询器激活失败（`Outbound mode control cannot be confirmed at ready`），发布状态 `failed`、迁移记录停在 `upgraded`、出库停在 `installed_paused`（计时器停用）。按 README 同目录重试一次，被「上次迁移需要核查」拒绝。
- 原因：部署器激活时以 0 秒等待抢数据库锁 `ark-okki-outbound-poller`（30 秒内反复重试），办公室后端的库存执行围栏（订单同步执行、发货、订单查询补查每 60 秒、关联同步每 15 秒及同步队列）同样 0 秒等待拿锁、释放后立即重取，部署器碰不到空档。**更正**：此前写的「门户出库任务 `portal_outbound`」不对，办公室未开门户，该任务没有注册。12-10 能过是碰巧抢到空隙。
- **15:25 已收尾**（经亮哥批准）：修复在分支 `claude/outbound-activation-resume`（`eb750ebc`，12-12 经亮哥批准已合并回本机 main，未推送）：部署器围栏改为排队等锁最多 20 秒、总截止 60 秒，业务侧零等待与互斥不变，出库工件摘要不变；`--recover-outbound-activation` 增加本次检查点（固定 3cec7750 / a7cb0f4b…、不含新加坡）。只读核对时发现北京 `shipment-tracking-mcp` 已于 12-12 14:03 被北京 OpenClaw 智能体 `pm2 start` + `pm2 save` 拉起（发布前本就运行），检查点改为接受它保持运行。以 `eb750ebc` 作受管控制候选，先 `--prepare-only` 通过、再正式执行，均退出码 0。
- 收尾后核对：办公室与北京均 `3cec7750`、`/health` 正常，`CommissionSystem`、`WhatsAppConnector` 运行；北京出库计时器 active + enabled，15:25 首轮执行成功、此后每分钟运行；`shipment-tracking-mcp` 运行；邮件 Worker `ark-mail-outreach` 保持停止停用（原基线）；`publish-current` succeeded、`publish-success` 为 3cec7750 / schema 300、`schema-writers` completed，接续回执 succeeded。`ark_okki_outbound_tasks` 只读查看：13:50 以后没有新建或更新的任务，也没有待处理/执行中/失败的任务（最近一条 12:32 创建、12:33 已处理），所以停用期间没有积压。
- 遗留：`maintenance-pending` 留有旧静态与候选清理待办。证据在办公室 `.deploy_state/main-3cec7750-20261212/`（首次与重试）和 `.deploy_state/outbound-resume-eb750ebc-20261212/`（接续计划、两阶段日志与结果）。本机 main 另有 `c14ee5e9`（登录页动画）不在本次发布内。

## 2026-12-12 内贸跟进：负责人直接选同事加协作人（Claude，本地分支 `claude/followup-collaborator-picker`，未推送、未合并、未部署）

- 现象：生产所有客户都加不了协作人（候选只取客户协作范围内的人，而范围只有负责人本人）。新规则：负责人可从全部在职、有内贸跟进读写权限的同事里选协作人，添加时同事务补该客户的客户级授权（`grant_source=collaborator`）；移除协作人或释放客户（手动释放、1 个月未跟进自动释放）时只撤回这条，转为常驻的（成为过负责人或管理员配置过）保留。交接接收人、重派仍须在协作范围内。规则见[需求定稿](requirements/2026-11-09-domestic-followup-collaboration.md) 5.1 节。
- 被移除的协作人仍可处理分给他的行动、维护待办（按承办人身份判定，不依赖范围），所以移除不因这类待办而拦截；只拦未完成的开发计划和待处理交接。
- 含迁移 `300_dom_fu_scope_source`（加可空列，随部署执行）。生产现有范围该列均为空，不会被撤回。
- 验证：内贸跟进/公海/客户相关后端 515 项 514 通过，1 项 `test_insight_to_task_requires_customer_write_and_is_idempotent` 在基线提交同样失败；前端跟进测试 70/70、构建通过；独立对抗审查三轮，无未决重要问题。

## 2026-12-11 订单发票手机版（已合入 main 并推送，未部署）

- `/invoice/manage` 在 `max-width: 640px` 切换卡片列表、全屏详情/编辑与明细底部面板；宽屏保留原模板。手机直接使用页面创建的列表与编辑器实例，沿用客户、结算、回款、同步及既有对话框。设计与决策见 `docs/requirements/2026-12-11-invoice-mobile-editor/design.md`，实现说明见同目录 `implementation.md`。
- Excel 粘贴收进产品明细和顶栏更多菜单；办理路线仅在本地新单能力明确开启或订单为方舟独立时显示（仅手机端，Web 是否同样隐藏待亮哥确认）。没有手机旧版或截图下单入口。
- Codex 实现（`31f64adf`），Claude 独立审查后修复（`14a71686`）：桌面生产单「重新计算」点击报错、手机样式全局泄漏到外汇结算页 `.mobile-section`、手机 Curl 触发重新取价、粘贴入口未随表单锁定等；Codex 复审后再修（`18b1ab68`）：出库菜单项 `v-permission` 挂在 Fragment 上失效、键盘可提交反向日期、配件勾选残留。
- 坑：`el-dropdown-item` 渲染为 Fragment，`v-permission` 必须挂在包裹的 `div role="none"` 上；手机样式未 scoped、全局注入，选择器一律挂在 `.invoice-mobile*` 根类下（测试已守护）。
- 验证：构建通过；手机测试 15/15；permissionMatrix 5/5；invoice 全量 507 项 479 通过，28 项失败与 main 基线逐条同名；规范检查（uv Python 3.12）无增量违规。浏览器 390×844 检查由 Codex 在修复前做过，修复后未重新目视；真实后端保存/同步/回款写入、上传、打印未联调。
## 2026-12-11 WhatsApp 保护性暂停根因修复：版本号跟随、分次重连、磁盘上限（Claude，已合入 main 并推送，未部署）

- 现象：张心茹、凯丽、毕晓珍等号保护性暂停，手动「恢复采集」后很快再次暂停。Claude 与 Gemini 独立分析一致：Baileys rc14 固定 WhatsApp Web 版本号 `1043857760`，当前 `web.whatsapp.com` 为 `1058535688`，被淘汰版本登录即收 405。**生产日志未核对**，断开码是否为 405 待上线后看 `socket_start.wa_version` / `wa_version_refresh` 确认。
- 分支 `claude/whatsapp-405-retries`（worktree `commission-system-claude-wa405`），仅连接器、发布白名单与文档；无依赖升级、无迁移。
  - 版本号：连接前经 WhatsApp 代理读 `sw.js`，全账号共享缓存 6 小时，失败沿用上次成功值；405 时强制重读一次，版本确实变化才立即重连，否则按保护规则。
  - 分次重连：405 与 `WebSocket Error` 类 500 在 1/2/4/8 小时共 4 次；每次先预约下一次（重启接续）、单次 2 分钟截止、锁竞争退避、其他存储故障 `protected_retry_failed` 终止。协议层 bad-session 500、授权变化、需重扫、被顶替仍永久暂停。502/504 按临时断线。
  - 磁盘上限：提交前为每页预留 WAL 的算法保留（批量删除/重新发布确实可能改写全部页，审查证实收紧估算会超限），上限语义明确为总占用，默认改 2 GiB（约存 1 GiB 数据）。**生产 `.env` 若写死 `WHATSAPP_MAX_DISK_BYTES=1073741824` 不会随代码变化，需发布时另改。**
  - 诊断日志补 `retention_capacity` 等原因及版本号字段；`--whatsapp-connector-only` 白名单加入 `src/store.js`、`src/server.js`、`.env.example`。
- 代理对 WebSocket 升级回 HTTP 500/502/504 时 rc14 会无限挂起（Baileys 转发 `unexpected-response` 后 ws 不再自行报错），已按状态码结束登录。
- 握手 HTTP 状态来自代理：401/440 不清凭据、不算被顶替，按临时断线或延迟重试处理。
- 验证：连接器 120 项、发布白名单 19 项测试通过，约定检查无增量违规；新增用例逐项在旧实现上确认失败。Codex 五轮对抗审查（28 项），除下条与「状态写入绕过容量检查」外均已修：后者只在远小于 WAL 自动整理量（约 4 MiB）的上限下复现，实际配置下数据写入停在约半个上限，状态写入余量充足，故不改。
- 未修（预先存在）：持有人暂停/撤销恰逢重试或版本读取进行中返回 `account_operation_busy`；建连前授权复查与 10 秒心跳兜底，撤销可能需再点一次。
- 上线：`deploy.bat --whatsapp-connector-only`，视磁盘情况同步改生产 `.env` 上限；上线后三号持有人各点一次「恢复采集」。亮哥 12-11 授权合并推送；发布与生产 `.env` 调整仍待授权。

## 2026-12-10 物流管理运费计算工具

- 「物流管理 → 运费计算工具」保留 `tracking_calculator:read` 和「BY 晓珍」，在方舟页面内嵌入 `https://fee.leshine.cloud/`。iPhone 直接使用同一网址和主屏幕离线功能。网址免登录，方舟权限控制导航和页面，嵌入来源由网址的安全标头控制。
- 晓珍更新费率时，只在 [工具源码](requirements/2026-12-10-shipping-calculator/tool/) 替换 `rates.js`、`remote-data.js`、`fedex-oda-data.js`。原版计算脚本同时更新时，再一并核对并替换 `app.js`、`remote.js`。**网址版**运行 `python deploy/build_shipping_calculator_pwa.py`，发布生成的站点制品，方舟随即使用同一网址版本。**单文件版**运行 `python -I docs/requirements/2026-12-10-shipping-calculator/offline/build_single.py`，验算后分发新版 HTML。首次上线需先在北京配置 DNS、证书和独立静态站，验收成功后再发布方舟的嵌入入口，见 [首次上线与回退](../deploy/shipping-calculator-pwa.md)。

## 2026-12-09 代下订单的代回款授权和门户产品族封面

- 将已在办公室、北京上线的产品族封面提交 `9df6ff74` 带回主线。代回款以该提交为基线，迁移 `299_invoice_delegate_receipt` 接在已发布的 `298_portal_family_cover` 后，已有授权默认不开通代回款。
- 代开人需具备登记回款操作权限，并获对应业务员的代回款授权，才能为自己代开的普通库存或生产订单补登记回款。撤权后限制即时生效。Pan 261207 的授权仅针对崔萌萌与 Shirley。
- 隔离验证：回款及订单权限后台回归 257 项通过，7 项失败与上线基线逐项一致。前端 46 项与构建通过，增量约定检查及独立复审通过。迁移在 SQLite 验证既有关系保留、新字段默认关闭，MySQL 离线 SQL 仅增加默认关闭的授权列。


## 2026-12-09 「12-09 可合并清单」五个分支合并到 main 并推送（Claude，随后全局部署，部署结果见下一条发布记录）

- 按亮哥 12-09 批准，先把远端已有的绩效战报合并（`61b3b956`）快进到本地，再以 `--no-ff` 依次合入，全部无冲突：`codex/qr-pay-integ-r2`（`e47b8b21`，二维码试点 + 发货付款条件，迁移 293–295）→ `2555c3f8`；`codex/customer-adjustment-vouchers-r2`（`c694b9a2`，客户余额调整凭证，迁移 296，含 `deploy/` 与凭证上传 nginx 片段）→ `1d2f48d7`；`codex/receipt-refresh-db-timeout-r2`（`921d786b`，回款快照刷新卡住）→ `5ac3c965`；`codex/portal-other-product-display`（`714eb2d9`，下单网页 Other products 封面与规格）→ `f56057e2`；`codex/cotton-accessory-standard-price`（`65a81d89`，棉线色号识别 + 配件标准价）→ `ca52055e`。北京此前专项发布的 `5965906c`（门户封面修复）内容已全部包含在合并结果中。迁移链单一最新版本 `296_domestic_adjustment_vouchers`。
- **补测试隔离**：全量混跑时新文件 `tests/test_receipt_refresh_database.py` 有 7 项失败（单独跑 12 项全过）。原因是 `tests/portal/conftest.py` 在导入时全局替换 `pymysql.connect` 并挂 Engine 级连接拦截，同进程里先跑过门户测试就会拦住这批只连 127.0.0.1 假对端的测试。按亮哥定的做法只改该测试文件：新增局部夹具 `loopback_pymysql`，每个用例内临时解除守卫、结束后恢复；门户守卫和所有断言未改。分支 `claude/receipt-test-isolation`（`b0370231`）→ `d551d1ff`。
- 验证（无 `.env` 的临时检出，数据库指向 `127.0.0.1:1`，未连共享库）：后端全量 72 失败、13244 通过、91 跳过，72 项与基点 `61b3b956` 名单逐项一致；门户 MySQL 组 34 通过；前端全部 `tests/*.test.mjs` 失败文件 33 个，与基点完全相同；`check_conventions.py --base 61b3b956` 代码增量无违规（设计检查 1 条已登记基线）；主站与门户构建通过（构建改写的两份导航 JSON 仅行尾变化，已还原）。
- 清理：本批 5 个分支和被 r2 取代的 6 个旧分支（`codex/qr-pay-integ`、`codex/qr-a0-r3`、`codex/qr-a1-r3`、`codex/pay-b1-r3`、`codex/customer-adjustment-vouchers`、`codex/receipt-refresh-db-timeout`）逐个核对内容已包含后删除本地分支及其 10 个工作区。保留：`codex/portal-thread-cotton-color` 及其工作区（内含 12-09 北京专项发布的 `.deploy_state` 回执与候选源码）；`D:/MyProgram/commission-system-codex-portal-other-product-display` 只剩 pnpm `node_modules`（含链接），未删；`codex/pay-b1`、`pay-b1-r2`、`qr-a0`、`qr-a0-r2`、`qr-a1` 五个停在旧 main `8fb585e1`、无独有提交的工作区不在本次清单，未动。远端分支未动。
- 办公室 12-08 遗留：`.deploy_state/main-c6b38687-20261208/prepare-result.json` 为 exit 0，`publish-current.json` 为 `prepared`（从未激活、未切换），计划任务 `ArkOfficeBeijingc6b38687-prepare` 已移除。办公室另有 `ArkPortalCartContact84ddd741r2-prepare` 等旧一次性任务，未在本次范围内，未动。

## 2026-12-09 绩效月度战报：三级预警、年度进度与手机看板（Claude，分支 `claude/perf-report-alerts` 已于 12-09 合并并推送 main，未部署）

- 以已上线的「钉钉缩略图 + 手机看板」为底座（亮哥 12-09 定），看板与预警按参考图只看新签客户、复购客户、业绩三项；文字战报正文仍是原四项，历史报告解析不受影响。
- 月度快照新增 `progress`（`perf_goal/report_progress.py`）：1 月起每月目标/完成/完成率、年度累计与「按计划此时应完成」、全年还差与剩余每月需完成、连续未达标月数，并给每位设标成员同样一份。红黄绿规则：全月按完成率（<80% 红，<100% 黄），月中按「完成率 ÷ 时间进度」；连续 2 个整月未达标强提醒；年度累计不足同期计划 95% 黄、80% 红。提醒文字同时喂给 AI 建议。只有新生成的报告有这些数据，老报告看板自动回退为本月三项。
- 钉钉缩略图改为 360×180 版式、3 倍输出（仍是 1080×540），最小字号 10px，含一句最重要的提醒与三项红黄绿色条，不再出现 GMV 等英文。手机看板依次为提醒条、本月完成、全年进度（带计划刻度）、剩余目标、每月完成柱图、战队排名、专项跟进、成员本月情况（主管版）、AI 评估与建议；金额统一写「美元」，短格式去掉多余小数。
- 验证：`pytest tests/perf_goal` 128 通过（缩略图用例需本机浏览器，`BATTLE_REPORT_BROWSER_PATH=` 置空自动发现）；前端 `reportBoard` 13 项与 `perfGoal*` 全部通过，`reportBoard.browser.py` 在 Chrome 通过（脚本固定 msedge，本机无 Edge 时临时改 channel）；主站构建通过；约定检查无违规。`requestAuthRace`、`salesReturnReceipt` 在未改动的 main 上同样失败，与本次无关。
- Codex（gpt-6.2-sol）独立审查后已修：跨年时连续未达标从去年 12 月、11 月的全月快照接着数；12 月结算仍有缺口时显示「今年已结束，目标未完成」；缺某月目标时按全年 1/12 补，不再拉低同期计划；临界值用十进制判断（完成 60%、时间过 75% 为黄色），提醒百分比向下取整；客户数的月均需求向上取整；成果卡、AI 输入与降级建议改称「业绩」且不再以复购金额为亮点；柱图整张统一单位、负业绩标红。未改：战队/公司的客户数仍按人分别计数（与现有绩效口径和目标汇总一致）；只在往月有退货、本月无设标成员的原战队不会单独生成年度节点；年度订单仍按每个范围各查一次（个人改为复用所在范围的事实），未做批次共享缓存。
- 12-09 亮哥确认：凡表示完成好坏的图表一律按数据用红黄绿（战队排名条、业务员明细条与完成率、月中进度提示、还差/超出文字也已改）；达标人数饼图、本期成果卡、名次数字保留品牌金色，进度环上的时间刻度为黑色参照线。黄色分两档：进度条、环、柱和圆点用明黄 `#f5b301`，文字用与明黄同色相的深黄 `#8d6700`（对白底、浅黄底对比度均≥4.6:1），钉钉缩略图同步。
- Gemini 12-09 未提交的长图海报草稿未采用（公开链接、手机不可读），保存在 `git stash`「Gemini perf monthly card v2 draft」和 `tmp/gemini-perf-card-draft-20261209/`，确认不要后可删。
- 部署待亮哥授权；上线后首个 1/10/20 号推送才会带年度数据。

## 2026-12-08 「12-08 可合并清单」五个分支合并到 main 并推送（Claude，未部署）

- 按亮哥批准，以 `--no-ff` 依次合入 `main`（基点 `86e8c691`），全部无冲突：`codex/fix-stale-migration-tests`（`1a543396`）→ `3a20947a`；`codex/okki-customer-reconcile`（`aab3b729`，订单列表「更多 → 从小满同步客户」）→ `1ee092a9`；`codex/reduce-backend-duplicate`（`fb012a60`）→ `e463fed8`；`codex/frontend-reduce-refresh`（`e4b13d83`）→ `2f55073a`；`codex/perf-baseline-production-timing`（`8eb84907`）→ `c6b38687`。无数据库迁移（head 仍为 `292_portal_price_workbench`）。小满推单计时、止血包、回款快照、二维码、客户余额凭证等分支本次未合。
- 验证：`check_conventions.py --base 86e8c691` 代码增量无违规（设计检查 1 条已登记基线）。后端全量在无 `.env` 的临时工作树跑（数据库指向 `127.0.0.1:1`，未连共享库）：72 失败、13110 通过、91 跳过，72 项与预验报告「两树共同失败」名单逐项一致，无新增失败；门户 MySQL 默认选项 34 通过、2949 跳过。前端全部 `tests/*.test.mjs` 2422 通过、59 失败，与预验组合树一致；主站构建通过（构建改写的两份导航 JSON 仅行尾变化，已还原）。本机开发 venv 补装了 `pytest-xdist` 以并行跑全量。
- 已清理本批 4 个 Orca 工作区（murex、hearturchin、elephantfish、merman）及 5 个本地分支；`WINDBREAKASH/okki-customer-reconcile` 工作区有 21 个未提交改动，保留。远端分支未动。
- 已推送 `main` 到 origin。**本批未部署**，生产仍为 `6f57c74e`：12-08 曾把候选 bundle 导入办公室（引用 `claude/release-20261208-office-beijing`、受管候选 `.deploy_state/sources/c6b38687…`），并经计划任务 `ArkOfficeBeijingc6b38687-prepare` 启动仅准备阶段，随后本机到办公室的远程映射端口全部断开，准备结果未读取、未激活、未切换。亮哥 12-09 定先不部署。下次发布前先读办公室 `.deploy_state/main-c6b38687-20261208/prepare-result.json` 与 `publish-current.json` 核对现场，移除该计划任务，再按当时的 main 重新准备。

## 2026-12-08 从小满同步客户本地复审完成（待发布）

- 本地分支 `codex/okki-customer-reconcile`。普通库存单在小满改好原订单、回款和出库客户后，可从订单列表「更多 → 从小满同步客户」核对差异并确认。方舟只读小满，单据不一致要求重新预览。验货条件有完整证据且一致时保留原照片，条件变化或证据不足时继续复验。
- 最终独立复审通过。隔离 MySQL 8.4.13 验证首次录入等级并发、同凭据防重、撤权、失败回滚和业务提交后回执丢失；正式小满接口与生产 MySQL 版本仍待验。合成浏览器环境复验普通成功、照片处理和两种实际 300 秒客户端超时；确认超时提示先刷新核对。浏览器证据以实屏记录及合成审计为准，报告末段有编码问题，未保存截图。
- 本次仅本地交付。发布需要公司授权，覆盖前端、后端和小满镜像服务。无数据库迁移。新版镜像只为后续撤回记录原验货证据，已撤回且缺少可靠基线的历史单仍需复验。

## 2026-12-08 从小满同步客户（Codex 实现候选，未提交、未上线）

- 工作区 `orca/workspaces/commission-system/okki-customer-reconcile`，分支 `WINDBREAKASH/okki-customer-reconcile`，基点 `86e8c691`。按协调者核实的启动回执使用 `gpt-6-astra`（high）；本次被调度任务禁止继续委派、提交、生产访问与远端操作。
- 订单列表「更多 → 从小满同步客户」新增独立预览和确认；普通保存/同步原限制未变。复用 `invoice:write + receipt:admin + shipping_inspection:admin`，四类数据范围分别核实，无新权限点。实时只读原订单、完整原回款与唯一原出库，五分钟确认绑定具体快照；远程读取不持本地单据锁，执行重新锁定和验证权限/版本。原单号、金额/手续费、币种、凭证、结清事实、业务员不变；客户、已转换回款意图、验货显示名称在同一事务校准，无小满业务写入、业务镜像写入、同步入队或通知。
- 电话仅来自上游本单明确绑定且身份匹配的唯一联系人；多号码无法唯一判断时清空。收货地址无本单可信字段时明确预览清空，不复用旧客户资料。客户等级读取目标客户的 `CustomerProfile`，确认事务锁定并核对等级快照，无可信等级才清空。联系人身份不完整或重复则阻断。
- 照片按原订单行 ID、产品/SKU、规格、数量、包装验货条件、仓库、备注唯一映射，空单位沿用既有 Piece/件语义。复用 carry 处理明细照，整单照及文件保留。镜像撤回审计增加受控旧明细/原提交/照片基线；只有无历史复验、新上传或人工操作且完整一致才恢复原提交人/时间。风险可独立时客户继续校准，照片保持复验，不豁免实物变化。
- 核心文件：`backend/app/invoice/customer_reconcile_{router,service,scope,evidence,photos}.py`；`frontend/src/views/invoice/components/InvoiceCustomerReconcileDialog.vue`；`services/okki-sync/inspection-contract.mjs` 与 `outbound-store.mjs`。接口已同步 `docs/api-reference.md`，无数据库迁移。
- 隔离验证：数据库配置指向 `127.0.0.1:1`，测试使用内存 SQLite 与合成上游数据。`cd backend; python -m pytest tests/test_invoice_customer_reconcile.py tests/test_outbound_invoice_sync.py tests/test_outbound_sync_manual_review.py -q --tb=short`：193 passed，48 条既有 jose UTC 弃用提示；其中新增42项涵盖三单一致、来源不一致、直接 API 权限/范围撤回、过期/重复确认、读取中版本变更、事务回滚、四条数量100/200/100/100与五张照片、Node 基线实际传入 Python 恢复。`node --test services/okki-sync/outbound-store.test.mjs`：33 passed。
- `npm --prefix frontend run build` 通过（既有动态导入及大包提示），最后构建日志 `tmp/customer-reconcile-build.log`；`node --test frontend/tests/invoiceLayout.test.mjs` 10 passed（既有编辑器布局回归，非新弹窗实际交互验收）；`python scripts/check_conventions.py` 通过，保留既有禁用按钮对比度提示；`git diff --check` 通过；`python scripts/git_sweep.py --no-fetch` 完成，仅本地远端快照，有其他工作区/分支欠账，未处置。构建生成的无内容变化导航文件已还原。
- 验收边界：未连接正式小满、生产库或主机，未写真实单。SQLite 验证了中途版本变化与重复/失败行为，不证明 MySQL 多连接锁等待。镜像新增基线仅对发布后的撤回生效；已被旧版本撤回且无完整证据，不能自动恢复历史照片。已有 verified overlay 的提交暂不作为新的恢复基线，保持复验。上线需协调后端、前端、镜像服务版本；若要保护后续客户改动的照片恢复能力，先让镜像记录基线，再在小满改客户。
- 协调者后续：独立代码审查、隔离 MySQL 并发确认/撤权/镜像交错验证、真实浏览器桌面/窄屏及深浅色关键流程、正式只读接口字段适配核验。`.agents/skills/completion-checklist/SKILL.md` 要求「涉及……发票、回款……跨模块契约时，派独立 agent 审查风险相关差异」；本任务明确禁止继续委派，因此交回协调者执行，未以自查代替独立审查。浏览器未启动，按任务要求交由指定模型执行。

### 2026-12-08 R1–R4 审查修复（同工作区，仍未提交、未上线）

- R1：完整扫描后再读原回款集合/详情、原出库关联/详情、客户和订单，比较全部读取字段并再次核验业务条件与有效状态；变化返回 409。远端读取前释放本地锁，读完再核对四类单据范围。两轮 GET 并不构成原子快照：各单据最后读取之后、其他末尾读取期间和本地提交前仍有变化窗口；不写小满或靠持有本地锁冻结远端。
- R2：仓库变化纳入镜像验货撤回条件，审计保留覆盖前仓库/明细/原验货/照片；verified 快照增加仓库，旧快照缺仓库时不能证明仍一致。镜像同秒或晚于原提交且无旧基线时，保守保持复验，避免已覆盖镜像充当旧依据。实际 `saveOutboundSnapshot` 产物交给 Python API 的配对测试覆盖仓库变化、明细编号保留/替换与仅编号变化可恢复。
- R3：Python/Node 基线版本升为 2，保留缺字段与显式空值差别；Python 额外检查真实历史表列，移除展示查询补出的 NULL 别名。版本 1 曾填补空值，无法证明完整，继续复验；空单位仍沿用 Piece/件规则。覆盖真实 SQLite 缺列、明确 NULL 和 Node→Python 跨端恢复。
- R4/范围：目标等级仅按已授权原小满单据的目标客户 ID 读取并锁定，等级新增/删除/修改或 GET 期间改变均要求重新预览；保留组织级客户资料可见性，无新私海权限。仅人工和导入来源 `manual/okki_screenshot/external_api` 进入；门户和未知来源在预览前中文拒绝，列表隐藏。确认体额外目标字段返回 422，客户端不能选择其他客户。
- 本轮验证：沿用审查者禁用 `.env`/环境/secret 来源和网络的 runner，`test_invoice_customer_reconcile.py + test_invoice_customer_reconcile_review.py + test_outbound_invoice_sync.py + test_outbound_sync_manual_review.py` **234 passed**，48 条既有 jose 弃用提示；Node 原镜像+新回归 **41 passed**；原审查回归 **8 passed / 1 deselected**（旧门户诊断预期已由新中文早拒绝回归替代），原 Node 仓库复现 **1 passed**；前端入口/布局 **11 passed**，构建通过，约定检查无违规（既有禁用按钮对比度提示）。证据与相对本轮开工状态的补丁在 `tmp/customer-reconcile-r1-r4/`，最终交付见其中 `report.md`。
- 尚未验证隔离 MySQL 多连接等待/撤权/镜像交错或真实浏览器；SQLite 不证明 MySQL 行锁。未读凭据、未连接生产或正式小满、未提交/推送/部署、未启子代理。原候选与其他修改保留，构建生成且经内容核验无变化的导航文件已恢复。

### 2026-12-08 C1：READ COMMITTED 下目标等级缺行并发保护（Codex，未提交、未上线）

- 原 C1 在全新独享 MySQL 8.4.13 实例复现：真实 `client_desk.router.put_grade` 先插入并提交等级，改户仍使用空等级成功，安全回归退出 1。最终本地事务改用一次性 RR，保留新事务授权守卫；客户主键缺行也加间隙锁，既有等级仍加记录锁。远端 GET 前释放锁，不改全局/连接默认隔离，不插入占位档案，不改等级写入口、前端或镜像实现。
- 新增 `backend/tests/portal_mysql/test_mysql_invoice_customer_reconcile_grade.py`，复用独享 MySQL 启动器和原业务夹具：**18 passed**，两种会话隔离均通过真实改户 HTTP 与等级 router 入口；观察真实锁等待、提交顺序、主键单一记录/间隙范围及范围外写入；同物理连接在成功、授权拒绝、启动/审计/提交前异常和锁超时后恢复原隔离及等待预算，超时后原凭据可重试。
- 原 MySQL 矩阵 **102/102**，RC 缺行用例已要求阻塞，不再接受旧不安全结果；独立 C1 安全回归退出 0。原后端 **234 passed**，原复审 **8 passed / 1 deselected**，Node **41 passed**，原仓库回归 **1 passed**；约定检查、差异检查、本地 Git 巡检通过（既有禁用按钮对比度提示、其他分支欠账未处置）。本轮证据、基线、补丁和冻结指纹在 `C:/Users/windb/AppData/Local/Temp/ark-c1-fix-92a0ce57/report.md`。
- 限制：测试使用合成领域表、真实本地事务和合成上游 GET，未覆盖生产 MySQL 8.0.30 的实际运行、历史迁移/全部外键、正式小满、浏览器或 COMMIT 已成功但响应丢失。间隙锁会阻塞同索引间隙的其他首次插入，空表时覆盖整个键空间；只在最终本地事务持有，等待沿用既有有限预算。注入事务启动失败时现有通用授权异常为 HTTP 500，完整回滚和连接恢复已验证；未扩展本轮为全局异常改造。独立审查按本任务禁止继续委派的约束交回协调者；无提交、推送或部署。

## 2026-12-08 回款过期快照读取与刷新失败记录（Codex 派单，本地未提交）

- `receipt-snapshot-freshness` 工作区：发票列表/汇总先查水位再取完整快照；过期仍返回未知。刷新任务异常向调度器传播，避免错误记成功。不改金额、120 秒阈值、正式回款核验或小满改户入口。
- 原候选 69 项回归继续保留；续轮新增 12 项租约前查询、作用域配置、收尾脱敏和真实定时调度器 + PyMySQL/TCP 故障测试，合计 81 项通过。无生产连接，未提交、推送、合并或部署。
- 协调者本轮提供现场证据：同一 PID 28580 / 线程 32336 在 10:38:46、10:38:56、10:39:06 均等待租约前首次 `db.get` 的完整 SELECT 响应；09:46:15 原轮到 10:39:58 仍 running、99 次跳过，updated_at=09:46:04、租约为空、快照 4,929,770 字节。本工作区未自行访问现场；具体服务端或传输故障仍未证实。
- 首次存在性查询改为仅取主键；仅回款快照刷新使用独立连接，连接超时 5 秒、读写各 15 秒，会话建立/回滚/关闭都在脱敏错误边界内。每次事务结束丢弃连接，不改全局 DB 或调度并发、不强停线程。socket 超时不是整个任务时限，也不会作用于已经卡住的旧进程连接。
- 新建 MySQL 8.4.13 隔离库实测 JSON/null、REPEATABLE READ 两连接可见性、租约抢占和旧快照保护；实际刷新在租约前、正文读取、发布前数据库不响应时超时，后续释放租约并用新连接刷新成功。两个测试实例均正常退出；未证明与生产版本一致或线上耗时达标。
- 原候选独立审查已结束且材料原样保留；此次新增差异待协调者集成审阅。生产水位稳定小于 120 秒、汇总小于 1 秒、原卡住进程恢复均未验收。本轮差异、命令、证据与剩余验收在 `tmp/receipt-db-timeouts/`，上一轮冻结材料仍在 `tmp/receipt-snapshot-freshness/`。
- 新分支 `codex/receipt-refresh-db-timeout-r2` 以 `7a7b4b72` 为基线，保留改户的实时回款核对和原快照修复。实际冲突只在本交接文档，两侧记录均保留。刷新测试显式使用合成小满配置，隔离对照组 198 项通过，候选 226 项通过，逐项比对无新增失败。独立复审通过，仍待合并及发布。

## 2026-12-08 「12-07 可合并清单」五个分支合并到 main 并推送（Claude，待部署）

- 按亮哥批准，以 `--no-ff` 依次合入 `main`（基点 `8fb585e1`），全部无冲突：`codex/dispatch-review-docs`（`af7d6887`）→ `58416bd2`；`codex/fix-three-failing-tests`（`53b22890`）→ `b6163e97`；`codex/fix-order-alias-tests`（`600d3058`）→ `075ac881`；`codex/fix-pending-outbound-order-specs`（`008d58b9`）→ `a1bdd996`；`codex/ai-preset-contract`（`b6ea7b14`）→ `011e4475`。合并结果与预验的五项组合 `c8dec6e4` 内容完全一致；无迁移。`codex/shared-lock-guard` 本次未合，待修复后重验。
- 验证：`check_conventions.py --base 8fb585e1` 代码增量无违规；`scripts/tests/test_git_hooks.py` 71 过（预验的 74 含共享锁分支的 3 项）；出库打印两份前端测试 7 过。后端全量在无 `.env` 的临时工作树跑（数据库指向不可用端口）：普通组 64 失败、门户 SQLite 组 14 失败、门户 MySQL 组 34 过 2931 跳过。与预验对照：基点已有的 75 个失败全部仍在，`test_complete_original_opening_runs_real_transfer_callback_and_preserves_quantities` 转为通过；另 3 项（`perf_goal` 画布截图 1 项、`test_cos_object_store` 2 项）因本机开发 venv 未装 `playwright`、`qcloud_cos` 报模块缺失，与本批改动无关。
- `codex/ai-preset-contract` 改了提交门禁，已在主目录重新 `python scripts/git_hooks.py install`，固定门禁 main@011e4475。
- 已清理五个分支的本地分支和对应 Orca 工作区（catfish、chromis、diatom、seanettle、whiting），远端分支未动。
- 已推送 `main` 到 origin。**未部署**。

## 2026-12-07 节日装饰合并到 main 并推送（Claude，待部署）

- 按亮哥批准，以 `--no-ff` 合入 `main`（基点 `bf7b839e`），无冲突：`codex/festival-theme-decoration`（`3da5620c`，主站圣诞与新年装饰、节日欢迎动画，后台标签页切回可见时才开始播放）→ 合并提交 `becdc0c9`。纯前端改动，无迁移、无权限点。
- 验证：`check_conventions.py --strict --base bf7b839e` 代码增量无违规；前端节日相关测试（`festival*.test.mjs`、`welcomeDisplay.test.mjs`）40 项全过；前端构建通过（构建改写了两份导航 JSON 的行尾，内容无差异，已还原）。
- 已推送 `main` 到 origin。**未部署**：亮哥定 12/24 前随下一次部署一起上办公室和北京。

## 2026-12-06 22:56 main 6f57c74e 已发布到办公室和北京（新加坡未更新）

- 办公室和北京均从 `bb64ba1e` 更新至 `6f57c74e1b10e65ad4f11fa39dcb1b4d8656d31d`（含商品价格批量编辑与分类查看、前端试点改色与对比度检查），两地运行版本实读一致；办公室 `CommissionSystem`、`WhatsAppConnector` 运行中，两地 `/health` 均 ok 且数据库已连接，北京 `ark-backend` active。
- 补记 12-04 那批：`bb64ba1e`（四分支合并，含迁移 291）已于 12-04 发布到两地，本文件此前缺这条记录；本次发布前实读两地均为 `bb64ba1e`、共享库为 `291_portal_customer_notes`。
- 受管发布回执 `2ff01a388ffc413d8c8ea52260559e22` 为 `succeeded`，`include_singapore=false`，无 deferred。生产迁移 `291_portal_customer_notes` → `292_portal_price_workbench`，读回新列 `ark_order_portal_catalog_grants.price_percentage_json` 与新表 `ark_order_portal_catalog_price_changes`（0 行，未改现有价格）。北京主站、客户订单站已切换，客户媒体站无变化；出库轮询器核验通过并保持原启用状态，邮件 Worker 保持未运行。
- 办公室管理 SSH 经 GameViewer 映射的 2224 端口。准备后候选源码两份导航 JSON 被构建改写行尾（内容无差异）导致激活前置检查拦截，按 12-02 做法还原行尾后激活成功。证据在办公室 `.deploy_state/main-6f57c74e-20261206/`，临时计划任务已移除。
- 只读核对：leshine.cloud、lan.leshine.cloud、办公室 8001 提供同一套主站制品（`main-BuoEIqXh.js`、`PortalCustomers-CIKvdPuq.js`），客户访问页的价格工作台代码（「全部批量调价」「定价状态」「调价方式」分组）已在线上制品中；主站深色滚动条改用 `--db-text-muted`、shop.leshine.cloud 的 `--portal-muted: #6b655c`、`--portal-gold-on-soft: #895b17` 已生效。未登录后台做页面走查与截图，未保存价格或改数据。
- **新加坡未更新**：leshine.work 仍为旧版本；需要时带 `--include-singapore` 另行授权发布。

## 2026-12-06 价格工作台与前端试点合并到 main 并推送（Claude，部署受阻未执行）

- 按亮哥 12-06 批准，以 `--no-ff` 依次合入 `main`（基点 `bb64ba1e`），均无冲突：`codex/price-workbench`（`0b0eca06`，客户访问 / 采购账号的商品价格批量编辑与分类查看，带迁移 292，只加结构、不改现有价格）→ 合并提交 `bad9c27a`；`codex/frontend-guidance-pilot`（`09c84a71`，改色、对比度设计检查、两处旧写法）→ `a32bebab`。
- 迁移链单一最新版本 `292_portal_price_workbench`（上一版 `291_portal_customer_notes`），尚未在生产执行。
- 合并后检查（与 `bb64ba1e` 在无 `.env` 的隔离检出上逐项对比）：约定检查（`--base bb64ba1e`）无违规；设计检查 0 错误、1 条已登记基线（按钮禁用态），基线无需刷新。门户后端 1037 通过、14 失败、2 跳过，14 项与 `bb64ba1e` 完全相同；`scripts/tests` 82 通过（`test_claude_mem_mem0_sync.py` 在两边都因缺依赖无法收集）；前端全部 `tests/*.test.mjs` 2413 项中 61 项失败，与 `bb64ba1e` 的 61 项名单完全相同；主站构建通过。价格工作台浏览器测试因本机未装 Playwright 未跑；门户 MySQL 用例需自带 mysqld，跳过。均未连生产库。
- 主目录已重新运行 `python scripts/git_hooks.py install`，门禁固定到 `main@a32bebab`。
- `main` 已推送到 `origin`（未推 `cloud`）。
- **未部署**：办公室管理 SSH 不可达（本机 127.0.0.1 的 2223/2233/2224/12224 均拒绝连接，GameViewer 当前无映射），未执行迁移 292。北京后端只读实读为 `bb64ba1e`（即 12-04 四分支合并已上线，但本文件缺该次发布记录）；办公室版本因 SSH 不通未能核对。恢复办公室 SSH 后，用 `deploy\deploy.bat`（默认不含新加坡）发布推送后的 main。

## 2026-12-04 四个分支合并到 main 并推送（Claude，部署见下一条）

- 按亮哥 12-04 批准，以 `--no-ff` 依次合入 `main`（基点 `1fadffe7`）：`codex/portal-catalog-access-redesign`（`b17896b7`，客户访问配置摘要、客户详情与备注、商品授权弹窗重设计，带迁移 291）→ 合并提交 `08e9b468`；`codex/retail-tryon-mall-domain`（`ac34ce1c`，AI 试戴放行 mall.leshine.cloud）→ `990ebf8d`；`codex/announcement-target-correction`（`b2dcd192`，公告目标群填错后可改回）→ `ad248231`；`codex/portal-enable-orders`（`390f4138`，门户配置预检修复与 `--customer-portal-application-revision`）→ `c99187b4`。后两个只在本文件冲突，保留双方条目（10-13、10-23 条目按日期插回原位置）。未动 `codex/alibaba-feed-pilot-admin`、`kimi/invoice-linked-preflight`、`accio/swatch-library`。
- 迁移链单一最新版本 `291_portal_customer_notes`（上一版 `290_add_portal_contact_images`）。
- 合并后检查：约定检查（`--base 1fadffe7`）无违规。公告与零售试戴后端 86 通过；门户后端（无 `.env` 的隔离导出）1014 通过、13 失败、2 跳过，13 项与 `1fadffe7` 完全相同（验货绑定 11、自动费用 1、出库回调门禁 1）；门户 MySQL 迁移测试需自带 mysqld，跳过；`deploy/tests` 1221 通过、18 跳过。前端：客户访问 3、零售试戴 22 通过；`permissionMatrix` 2 项失败与旧 main 相同；主站构建通过。门户浏览器测试（本地预览、接口全拦截）31 个中 19 个通过，含客户访问、客户列表、客户设置；其余 12 个在 `1fadffe7` 的构建上同样失败。均未连生产库。
- `main` 已推送到 `origin`（未推 `cloud`）。

## 2026-12-04 事故回归用例与发布热修核对已合并到 main 并推送（Claude，未部署）

- 按亮哥 12-04 批准的「12-04 可合并清单」（方舟BOT 待办 49），`codex/incident-regression-suite`（`006779bc`，3 个提交）以 `--no-ff` 合入 `main`，合并提交 `21a0a275`，基点 `bb8b007f`，无冲突。内容：5 个事故回归用例（`backend/tests/incident/`）、受管发布前核对生产热修（`deploy/hotfix-ledger.json`、`deploy/source_release.py`）及发布回执与热修历史对账，连带 `AGENTS.md`、`CLAUDE.md`、`deploy/README.md` 说明。
- 合并后检查：约定检查（`--base bb8b007f`）无违规；事故回归用例 5 通过；`deploy/tests`（`python -X utf8`）1216 通过、18 跳过、0 失败。均未连生产库。
- 删除了 8 个内容已在 main 的本地分支（逐个以补丁等价核对）：`codex/global-release-20261109`、`codex/invoice-paypal-dhl9610`、`codex/invoice-uncertain-audit`、`codex/outbound-proof-app-release`、`codex/private-research-gap-hotfix`、`codex/step5-private-sea`、`codex/tm-staff-access`、`codex/whatsapp-auto-resume`；后两条连同其干净工作区一并移除。`codex/incident-regression-suite` 及其 Orca 工作区已清理。远端分支未动。
- **跳过 `codex/alibaba-feed-pilot-release`（`2aba68f7`）**：它是合并提交，两个父提交都已在 main，但合并时额外加了「阿里业务资料须列入 `ALIBABA_FEED_BUSINESS_PILOT_USER_IDS` 才能访问」的门槛（配置、服务、测试、文档 8 个文件），这些改动从未进 main，分支和工作区保留待定。
- `main`（含本条记录）已推送到 `origin`；未推 `cloud`，未部署。生产仍为 12-04 14:32 记录的 `1711b7a8`。

## 2026-12-04 小满推单费用与汇率保护已合并到本地 main（Claude，未推送、未部署）

- 按亮哥 12-04 批准，`codex/xiaoman-clear-addition-cost`（`6071bbb9`，6 个提交）以 `--no-ff` 合入本地 `main`，合并提交 `2d48d3f8`，基点 `73873c5e`，无冲突。内容：小满订单更新后读回核对订单总额、原费用为负时停止更新、费用预检与读回保护、订单更新时保留小满汇率，以及汇率核对与恢复提示的界面文案。
- 合并后检查：约定检查（`--base 73873c5e`）无违规。后端相关测试 1015 通过、89 跳过（含需本机独立 MySQL 的 portal_mysql 用例）、3 失败；3 项均为 `test_receipt_management.py` 的 `test_stock_router_*`，在合并前 main 上同样失败。前端发票与联动同步相关 52 个测试文件中 47 个全过，`invoiceCustomerRemark`、`invoiceEntryUx`、`invoiceLifecycle`、`invoiceMerchandiser`、`invoiceRead` 共 27 项失败，与合并前 main 完全相同；主站构建通过。写入型测试只用内存 SQLite，未连生产。
- `main` 未推送到 `origin`，未部署；生产仍为上一条记录的 `1711b7a8`。分支 `codex/xiaoman-clear-addition-cost` 及其 Orca 工作区 naga、游离工作区 brittlestar 已在合并后清理（远端未动）。

## 2026-12-04 14:32 main 1711b7a8 已发布到办公室和北京（新加坡按决定未更新）

- 办公室和北京均从 `f24f05d5` 更新至 `1711b7a81d2efe5169ffd3d107421d486b7f5201`，两地运行版本实读一致，后端健康且数据库已连接。本次含门户购物车按库存限量（`codex/portal-cart-stock-limit`）、门户业务员名片 WhatsApp/Instagram 链接与二维码（`codex/portal-contact-social`），以及部署器默认不更新新加坡（`codex/deploy-skip-singapore`，加 `--include-singapore` 才更新）。
- 受管发布回执 `50102163d4ac47aa81f189887f2f043a` 为 `succeeded`，`include_singapore=false`。完成项：办公室、北京后端、北京色块路由、北京三个静态站（主站、客户媒体、商城）、北京出库轮询器、邮件 Worker 核验（保持未运行）。生产迁移 `289_order_sync_queue` → `290_add_portal_contact_images`，新表 `ark_order_portal_contact_images` 已读回。
- 首发用候选部署器 `.deploy_state/sources/1711b7a8…/deploy/deploy.bat --live-root --revision` 启动；之后已安装入口即为新部署器。准备阶段两次因北京 sshd `MaxStartups` 被外部扫描占满而断开，第三次在安静窗口成功；北京 sshd 配置未改。
- 迁移账号 `ark_migrator` 的来源主机按亮哥批准从 `124.129.118.68` 改为办公室当前出口 `39.65.78.146`（`RENAME USER`，权限、密码不变，证据在办公室 `.deploy_state/portal-cart-contact-20261204/rename-evidence.txt`）。办公室出口 IP 若再变，迁移会在停服务前被拦，需同样处理。
- 6MB 名片二维码上传网关已经 `--storage-routing-only` 只下发北京两个入口（leshine.cloud、北京 IP）：5.5MB 请求到达应用，7.4MB 被网关 413。探针清单在办公室 `.deploy_state/portal-cart-contact-20261204-r5/storage-probes.json`；`tag_images` 使用 2026-09-20 留在 COS 的 `cos-readiness-20260920.png`。
- **新加坡未更新**：leshine.work、pm.leshine.work 静态站仍为 12-03 版本，新加坡 Nginx（主站、hair、video）与发布前逐字一致；leshine.work 没有 6MB 上传规则，门户名片二维码请在 leshine.cloud 后台上传。需要补发时，带 `--include-singapore` 按[发布前核对生产热修](../deploy/README.md#发布前核对生产热修)核对被略过的目标再准备。办公室到新加坡上行当日实测约 13–16 KB/s，静态包可能超过 300 秒传输上限。
- 发布前测试：门户后端 1006 通过、13 失败（与基线相同的验货绑定 11、自动费用 1、出库回调门禁 1），存储路由 45、部署测试 1195 通过，门户单测 159、站点设置 9 通过，两前端构建通过；`permissionMatrix` 2 项失败在旧 main 同样存在。未做登录后的人工走查与截图（未上传图片、未下单）。

## 2026-12-03 23:24 最新 main f24f05d5 已全局部署

- 办公室和北京均从 `22ce00fa` 更新至 `f24f05d5e378b55f69d555cb737c809ec8473918`，两地运行版本实读一致，后端健康且数据库已连接。已将生产的私海助理 Step 5 结构化输出兼容修复纳入 `main`，并保留原生产提交历史。
- 受管发布回执 `5695307b9db64773a33ebc30f8dfc101` 为 `succeeded`，完成 11 项。办公室应用、WhatsApp 连接器和内网 PM 已核验，北京后端和两侧色块路由已核验，两个公网主站、PM、客户媒体、商城共五个登记站点均返回 HTTPS 200。新加坡出库调度原启用状态已恢复，北京邮件 Worker 保持未运行。数据库前后均为 `289_order_sync_queue`，无迁移。
- 销量备货一览可区分同型号的规格，状态筛选、表格和进度弹窗已调整。安全库存保留未保存编辑，逐项保留或保存试算参数，日报以钉钉确认接收为准并防止重复发送。客户访问的商品价格及商品授权支持搜索、多选标准型号，批量改价只作用于筛选后可见的已选行。发票明细支持多行 Excel 粘贴，钉钉绩效战报缩略图用横幅展示四项指标。
- 发布前相关后端 249 项、前端 64 项测试通过。两个公网主站的入口及四个指定页面制品均与发布构建摘要一致。登录后的销量备货一览、安全库存设置、安全库存日报、客户访问标准型号筛选及截图由调度者另行安排，未触发钉钉推送或保存操作。
- 回读证据见主工作区 `.deploy_state/full-main-release-20261203/` 的 `office.json`、`beijing.json`、`sites-verified.json` 和 `build-asset-hashes.json`。受管发布临时计划任务已移除。

## 2026-12-03 Git 门禁：拦截未声明身份与冒名的代理（Claude，已合并到本地 main、已 install、未推送）

- 2026-12-03 合并提交 `89069f9e`，主目录已运行 `python scripts/git_hooks.py install`：门禁固定在 `.git/ark-hooks/`（main@89069f9e），`ark.hooksPinned=true`，`core.hooksPath` 指向该目录。未设 `ARK_AGENT` 的代理会话提交已实测被拦。`main` 未推送到 `origin`；分支 `claude/hooks-undeclared-agent` 及其 Orca 工作区保留待清理。

- 门禁现在拦三类情况：代理会话里没设 `ARK_AGENT`；声明的代理与实际运行的代理不符；无冲突的自动合并提交（新增 pre-merge-commit）。门禁固定在 git 公共目录下的 `ark-hooks/`（install 时从 main 复制并校验，写标记 `ark.hooksPinned=true`），之后所有 worktree 只跑这份，不随切分支变化；缺失或被改动直接拦。install 之前（无标记）跑主目录检出的脚本并提示。钩子要求 Python 3.10+。新增 `antigravity/` 分支前缀。规则见 `AGENTS.md`「Git 门禁」。
- **合并后要做**：在主目录运行一次 `python scripts/git_hooks.py install`（把 main 上的门禁固定到 `.git/ark-hooks/` 并改 `core.hooksPath`）。不做的话，各 worktree 仍跑自己检出的旧垫片和旧脚本；合并后到 install 之前，用上新垫片的目录跑主目录的脚本并提示尚未固定，不会把提交拦死。**以后门禁（`scripts/git_hooks.py`、`.githooks/`）每次合入 main 都要重新 install**，`status` 与 `git_sweep` 会提示固定版本与 main 不一致。
- 调度流水线的提交步骤已同步：用户级 `agent-dispatch` 的 `dispatch.py` 代 Codex 提交时带 `ARK_AGENT_DELEGATOR=claude`（不在仓库里）；门禁只在 `<主目录名>-codex-<topic>` worktree 的 `codex/` 分支普通提交上认这个例外，合并与推送不认。
- **待发布注意事项（开发日志）**：采集器会把 `antigravity/` 分支标成 antigravity。生产后端部署新版本前会以 422 拒收整批；采集器遇 422 时把新代理值退回 unknown 重发一次，不受部署先后影响。后端部署后下一轮采集自动改回 antigravity。
- 未覆盖：Kimi Code（订阅 403，跑不起来）与 Accio Work（桌面应用）没有核实到运行时特征，只能靠自行声明。本地钩子只防误操作，挡不住刻意绕过的代理，推送的硬限制要靠远端。

## 2026-12-03 17:59 客户访问标准型号筛选已发布

- `claude/model-filter-customer-portal` 的 `d45c8466`、`168ddc04` 已快进合入本地 `main`（`168ddc04`），`main` 未推送到 `origin`。办公室与北京从 `cf2c3273` 更新到 `22ce00fa`（只在线上版本上叠加这两个提交，与 main 上这两个提交的改动逐字一致）。统一发布回执 `c57f7ab96e9c4812b81d7da7dea12d82` 完成 11 项，数据库版本保持 `289_order_sync_queue`，无迁移。
- 客户访问「商品价格」「管理商品授权」两个弹窗新增标准型号筛选（可输入关键字搜索、可多选）；价格页批量改价只改当前筛选结果里可见的已选行。两个公网主站已核到同一份新页面文件，两地后端健康、数据库已连接。登录后的弹窗实操未做（本机没有 codex-browser，未请亮哥登录），需业务账号上线后走查一次。
- `main` 上其余未发布改动（绩效战报钉钉截图横幅、发票明细多行粘贴修复、开发日志代理值、git 门禁）本次没有带上线，仍待发布。准备阶段构建改写了候选源码里两份导航 JSON 的行尾（内容无差异），还原后激活成功。证据在主工作区 `.deploy_state/portal-model-filter-20261203/verified.json`，发布临时任务已移除，候选分支 `claude/release-portal-model-filter-20261203` 保留。

## 2026-12-03 14:58 预售订单产品主表展示已发历史已发布

- 修复 `e1692b2f` 已合入并推送 `main`。办公室与北京运行 `cf2c3273`，发布回执 `da2dc636316a473ab94c9ba7d44c3b44` 完成 11 项。两处主站前端制品一致，数据库版本保持 `289_order_sync_queue`。
- 预售单已发历史并入产品明细主表，只读展示，待发行继续独立参与录入、全选和保存。办公室真实订单 `2026.Stephanie赊销1001` 的 11-11 分组在主表显示 15 行已发货、105 件，12-03 分组显示 11 行待发、72 件。发布前后订单明细、回款、结算和发送记录均一致，没有新增小满推送或出库单。
- 验收证据见主工作区 `.deploy_state/presale-order-items-20261203/verified.json`。

## 2026-12-03 14:31 预售单已发历史与待发明细修复已发布

- 修复提交 `29c6c7c8` 已合入并推送 `main`。办公室与北京从 `75fd8639` 更新到 `3bacea7a`，保留原有线上兼容改动。统一发布回执 `2b518f1519694988ac193d41c099d7c4` 完成 11 项，两地健康检查和两个主站前端制品核验通过。数据库仍为 `289_order_sync_queue`。
- 办公室实际订单 `2026.Stephanie赊销1001` 编辑页显示，11-11 分组仅有历史已发 15 行、105 件，12-03 分组仍待发 11 行、72 件。发布前后订单、回款、历史结算及发送记录一致。该订单仍为小满未同步，未推单或生成出库单。
- 发布与核对证据在主工作区 `.deploy_state/presale-shipped-20261203/verified.json`。发布临时任务已移除。


## 2026-12-03 12 月 1 日公司战报明细恢复与钉钉截图优化

- 在 117 号公司战报原链接上重新生成看板。对照已归档的公司和战队报告正文，逐一核对 11 月 30 日的历史快照，冻结 23 位业务员和 8 支战队的当期数据。生成后回读通过，原正文和原投递记录的摘要保持一致。未触发投递。核对记录见 `.deploy_state/perf-report-117-restoration-20261203/verified.json`。
- 钉钉工作通知与台账预览改用 1080×540 的横幅，在一张图内展示四项指标，业务员下钻仍从网页看板进入。浏览器无法解码配置中的内嵌中文字体时，支持使用服务器已安装的 Noto Sans CJK SC。截图改动待发布。

## 2026-12-02 23:56 最新 main c074cd7b 已全局部署（Claude）

- 办公室和北京运行 `75fd8639`：以线上 `bcd3669b` 为父、合入 `main` 的 `c074cd7b`，与 main 的差异逐项等于私海助理 Step 5 兼容改动（91ad9bb1→5b2bb2df）。本次无迁移，数据库仍为 `289_order_sync_queue`。发布入口完成 11 项，回执 `95322de4492f4f259832044eab109243`，outbound verified。
- 新上线：绩效战报看板改版（业务员明细排名、达标人数饼图、香槟浅金主卡与进度环、还差／超出差额、期中时间进度刻度），钉钉工作通知截图同步同一版式。两处公网站点均供应新 `ReportBoard-BOSqOY16.css`，两端 `/health` 数据库已连接；截图需下一次真实推送时再看实物。
- 准备后候选源码里两份导航 JSON 被构建改写行尾（内容无差异）导致激活前置检查拦截，已还原行尾后重试成功。`main` 未推送到 `origin`；候选分支 `claude/release-global-c074cd7b` 保留。办公室管理 SSH 经 UU 远程映射 2224。证据在办公室 `.deploy_state/global-c074cd7b-20261202/`，两个临时计划任务已移除。

## 2026-12-02 战报业务员明细数据（已随 c074cd7b 全局部署）

- 手机端点击业绩概览，页面定位到「业务员明细数据」。按当期完成值排名，每行显示完成值、目标值和完成率。公司直接读取当期公司员工汇总，进入战队后展示本队成员，个人报告仅显示本人。日贡献图已从看板下钻移除。
- 网页看板和钉钉截图的 GMV、新签客户卡片增加达标人数饼图。各自按同一期、同一范围内有正数目标和完成值的人员统计，两端共用同一结果。老报告缺少人员汇总时显示「暂无可统计人员」。
- 12-02 晚：看板概览改为「GMV 香槟浅金主卡 + 进度环列表」（页面底色同步提亮），参照 Apple 健身圆环、播客「剩余时长」与排行榜的做法；每项写明还差或超出多少，期中报告在环上标时间进度刻度并说明快慢；战队排行和业务员明细加名次、完成率与进度条。钉钉工作通知截图同步为同一版式（主卡、进度环、差额、时间进度刻度）。
- 正式看板采用浅色 B 版、LeShine 金色标志和金黑配色。点击卡片从底部打开业务员明细，关闭后保留原浏览位置。指标达到当期目标时显示成果，可在当前浏览器生成只含成果汇总的图片。网页与工作通知截图读取同一份成果数据。
- 窄屏回归覆盖排名、指标切换、返回概览、战队范围、个人报告和历史缺项。离线交互示例已更新。

## 2026-12-02 18:21 最新 main d09fce12 已全局部署

- 办公室和北京后端已切换到 `bcd3669b`，含远端 `main` 的 `d09fce12` 和线上私海助理 Step 5 兼容改动。两端服务与数据库连接正常，五个站点已核验发布文件。发布入口完成 11 项，回执 `a005cb179aa04d438afcb16887f0b61e`。
- 内贸公海认领、每日北京时间 00:10 回收和正余额保护已上线。线上只读复算 73 家有归属的正余额客户，全部保留归属。两处主站均核验了认领及余额保护页面文件。新版本的首次 00:10 回收将在 12 月 3 日执行。
- 订单同步队列与绩效战报手机看板同期上线。生产库升至 `289_order_sync_queue`，任务表及活动订单唯一索引已核对。办公室当前服务进程已注册 `domestic_public_sea_daily`、`invoice_order_pending`，后者发布后有成功执行记录。未代客户下单、同步真实订单或投递真实战报。
- 首次激活在迁移前因办公室到北京的 SSH 连接中断退出，两端旧服务与 288 库均经核对。连接恢复后，原候选按统一入口重试成功。写入服务已按发布前状态恢复，四个临时发布任务已清理。北京邮件服务维持停用，独立销售研究 Agent 仍运行 `893c2e66`。验收材料位于 `.deploy_state/global-d09fce12-20261202/`。

## 2026-12-02 内贸公海认领与正余额保护（待部署）

- 客户列表及下单页搜索只读。每天北京时间 00:10 检查到期客户，按当时可用余额判断。正余额保留归属，余额为零或负数时按原订单、跟进期限判断。流失态势图同步排除受保护客户的回收预警。
- 修复客户管理认领后没有提示和刷新。隔离测试已走通认领、查询、创建业务单，并验证锁后重读余额。桌面和手机宽度均以模拟接口验证了认领及下单页搜索。无需数据库迁移。

## 2026-12-02 绩效战报个人通知与手机看板（本地验证，待部署）

- 每份个人工作通知显示 GMV、新签客户、复购客户和复购金额的看板截图。点击通知进入同一份报告，登录后返回原链接。
- 新报告在生成时保存指标、战队与成员范围和按日贡献。老报告优先核对当期快照与正文，仅展示有依据的数据。12 月 1 日的公司战报已只读核对，可生成四指标截图；该期未保存按日贡献。
- 台账预览与通知共用截图渲染。截图依赖后端已有浏览器与中文字体，通知图片使用钉钉企业应用临时素材。尚未真实投递新版通知。

## 2026-12-02 普通订单同步排队、缩短库存锁占用（待部署）

- `codex/order-sync-queue` 增加普通订单持久排队。刷新列表、重新打开订单都可以查看原任务。原发送结果待核对时保留原任务，出库等待时可独立继续。旧关联出库的历史查询移出库存锁，发送前仍核验单据与库存。
- 发布需先执行迁移 `289_order_sync_queue`，再发布后端、调度进程和前端，确认在用调度器已注册 `invoice_order_pending`。隔离 MySQL 已验证旧单历史查询暂停期间，新单能独立完成且重复提交只推送一次。小满回执使用测试替身，生产库和线上应用尚未变更。
- 已验证小满明确拒绝后列表与详情保留原因、未知回执不得重发，以及出库等待时只续出库。前端 51 项相关行为测试与构建通过。扩展测试中零回款提示、关联重试完成提示和分组保存三项在修改前后均失败。浏览器走查覆盖桌面和手机宽度的浅色页面。

## 2026-12-02 12:27 最新 main 3cbda65f 已全局部署

- 办公室和北京运行 `77c705de`：以线上 `b5f4c3bc` 为父、合入 `main` 的 `3cbda65f`，与 main 的差异逐项等于私海助理 Step 5 兼容改动（91ad9bb1→5b2bb2df）。`main` 已推送到 `origin`（3cbda65f）。本次无迁移，数据库仍为 `288_invoice_paypal_bill_no`。
- 新上线：订单发票「库存月报」、绩效战报人资收件与钉钉个人工作通知、绩效只纳入有年度目标人员。两处主站发布文件逐一摘要核验，订单发票页面包含库存月报；`/invoices/stock-monthly` 未登录返回 403。两端后端与数据库连接正常，办公室调度、WhatsApp 连接器、北京出库定时器正常，北京邮件服务按原基线保持停用，独立销售研究 Agent 仍为 `893c2e66`。
- 当次候选目录里两份导航 JSON 被前端构建改成 LF，激活前手工还原了行尾。后续修复已在 `.gitattributes` 固定这两份文件的检出行尾为 LF，并用 `deploy/tests/test_navigation_checkout.py` 验证 Windows 自动换行设置下的检出字节。包含该修复的候选可直接使用构建结果。如仍有差异，核对生成内容与候选提交。
- 发布回执 `2d3b058cadda486b9da25330d9b3e3ed`，脚本、日志与核验记录见 `.deploy_state/global-3cbda65f-20261202/`，办公室临时计划任务已清理。

## 2026-12-02 库存单月度统计（Claude，已全局部署，见上条）

- 订单发票页「订单概览」新增「库存月报」：按下单日期统计库存单，按业务员、小满业绩部门汇总头发、运费、配件、手续费，可展开到单、导出 Excel；读取范围同订单列表（需 `invoice:read`）。设计与原型见 [需求目录](requirements/2026-12-01-stock-monthly-stats/design.md)，端点见 `docs/api-reference.md`。
- 月报以方舟为准，附和小满的只读核对清单。2026-11 线上只读试算：814 张，头发 514,974.45；小满里有、月报没算 17 张（12 张为方舟改动后未重新推送），金额不一致 66 张（差 44,577.56），类型或状态不符 2 张。业务部截图里的数字（潘康衡 30,444 / 2,178 / 662）仍无法用系统数据复现，来源待亮哥确认。
- 无迁移、无新权限。本机页面验收用替身接口加线上只读结果完成；上线后已核验发布文件与接口鉴权，登录后的真实页面操作尚未由业务账号走查。前端 `test:invoice-read` 与后端 `test_okki_flags_stored_and_null_recomputes_on_update` 为本次之前已有的失败，未处理。

## 2026-12-02 绩效分析仅纳入有年度目标人员（代码待部署）

- 公司战报新增人资行政收件角色，发布后按期生效。12 月 1 日的历史收件名单保持原记录。
- 看板、订单明细、战队汇总和新战报按统计年度的个人目标取数。目标设置保留完整名册。已设标人员调队前产生的退货按原部门归属，原队的个人排名与预警只展示本队当前设标成员。
- 12 月 1 日线上管理层月报已单独修正。5 份正文与对应公司快照中的个人明细由 32 人改为 23 人，公司四项汇总值保持一致。已核对当期全部 36 份正文和投递记录，本次无推送。

## 2026-12-01 19:20 最新 main 20e57bd0 已全局部署

- 办公室和北京运行 `b5f4c3bc`，候选包含远端 `main` 的 `20e57bd0` 及线上私海助理 Step 5 兼容修复。两端后端及数据库连接正常，五个登记站点逐文件摘要校验通过。生产数据库版本为 `288_invoice_paypal_bill_no`。
- 订单发票筛选联动已上线。两处主站和办公室直连页面通过发布文件核验。生产只读样本验证相同条件下列表与概览张数一致，无匹配时张数、GMV 和应收为零。新增设计预约全量权限已登记，显式授权角色为零。OKKI 私海客户自动同步处于关闭状态。
- 办公室调度和 WhatsApp 连接器运行正常，北京出库定时器已恢复。北京邮件发送服务通过安装核验，发布前后均停用。独立销售研究 Agent 正在运行 `893c2e66`，由专项入口管理。
- 发布回执 `cd32ab0ecb6147e5b68a94a969227276`。发布和核验记录见 `.deploy_state/global-20e57bd0-20261201/`，临时发布任务已清理。

## 2026-12-01 17:51 私海助理 Step 5 兼容改动已全局发布

- 固定候选 `5b2bb2df` 基于两端上次线上版本 `91ad9bb1`，仅包含本次兼容改动。办公室与北京后端的数据库连接和私海白名单均已验证。办公室保持调度单活，数据库版本为 `288_invoice_paypal_bill_no`，本次无迁移。主分支尚未合入此改动。
- 私海已绑定客户分析、TM 与 WhatsApp 未绑定线索及周梳理的两项预设均已改为阶跃 `step-5`。办公室用合成资料实测四条链路通过，北京也通过已绑定客户样本。客户跟进四项在用模型预设读回仍是 `step-5`。
- 发布回执 `5cf3cf90fac94ba68b80d4c863350d83`，核验记录在 `.deploy_state/step5-private-sea-20261201/production-health-proof.json`。

## 2026-12-01 15:35 最新 main e12903b3 已全局部署

- 办公室和北京运行 `91ad9bb1`，文件树与远端 `main` 的 `e12903b3` 一致。两地后端及数据库连接、WhatsApp 连接器、北京邮件 Worker 和新加坡出库调度验证通过。五个登记站点的发布文件逐一通过摘要核验。
- 生产数据库已升级到 `288_invoice_paypal_bill_no`，回读确认 `ark_invoices.paypal_invoice_no VARCHAR(64) NULL`。两处主站已提供带 PayPal 账单号的发票页面。PayPal 搭配 DHL9610 时须填写账单号，选择 PayPal 时手续费默认按商品净额、包装费和运费之和的 5% 计算。
- 发布回执 `f16f46652a714070b3f5594bb9d38e26`，只读核验记录位于 `.deploy_state/global-e12903b3-20261201/production-health-proof.json`。

## 2026-12-02 绩效战报统一使用钉钉个人工作通知（代码待部署）

- 自动推送、当期定时重试和单份手工补发均使用原收件人当前的钉钉绑定。未绑定时跳过发送，台账和预览显示原因。历史群机器人记录保留供查询。
- 12 月 2 日北京时间 11:20，已单独将 12 月 1 日的公司战报补发至牟亮亮的个人工作通知，钉钉回执确认本人已读。同一期其余 35 份按要求保留原投递记录。

## 2026-12-01 39色现货选色工具（本地候选，待发布）

- 分支 `codex/color-guide-39`。选色站构建方法及发布入口见 [选色工具部署](../deploy/color-guide.md)。新增 `#P1B/2`，排在 Piano Color 分组的 `#P2/8` 前，已同步网站标题、计数、方舟默认菜单与 78 图下载包。
- 北京线上菜单当前使用源码默认值。导航管理有一份仍为 38 色的草稿，更新草稿时应保留其他编辑。公开站和方舟菜单待授权发布。

## 2026-12-01 最新 main b0bc33bb 已全局部署

- 13:17 受管全局发布完成。办公室和北京运行 `65b9625e`，文件树与远端 `main` 的 `b0bc33bb` 一致。两个后端和 WhatsApp 连接器健康，五个登记站点制品逐文件核验通过，新加坡出库调度已恢复。数据库仍为 `287_qr_inventory_labels`。
- 生产库已登记「选品风向」和「趋势与备货」两个独立页面权限。原选品权限有 2 个角色授权，趋势权限当前有 0 个角色授权，按需在角色管理分配。两处主站的风向标接口均拒绝匿名请求。办公室和北京的候选环境均通过合成截图识别。
- 下钻审查发现「全部大类」点击单品时首次明细可能混入其他大类，切换个人或团队范围后已打开的抽屉可能保留旧范围。
- 发布回执 `e3210b2f77a6425083962fda4d667b0e`。核验记录在 `.deploy_state/global-b0bc33bb-20261201/production-health-proof.json`。

## 2026-11-30 最新 main 231b099b 已全局部署

- 18:03 受管发布完成。远端 `main` 为 `231b099b`，生产版本 `42ac6ed7` 保留已上线的 WhatsApp 修复。办公室与北京后端版本一致，数据库连接正常，五个登记站点逐文件核验通过。新加坡出库调度已恢复，邮件 Worker 核验完成。
- 数据库升级到 `287_qr_inventory_labels`，六张新增表已回读。库存仍走小满旧路线，扫码过账由后端拦截。切换方舟本地库存前需补上关联订单有效性、货品及数量校验。独立销售研究 Agent 仍在 `893c2e66`，公海两阶段背调尚未完成线上端到端验收。
- 发布回执 `694cd42bcd184448ab4244332daf78e7`。核验与回执保存在 `.deploy_state/global-231b099b-20261130/`。

## 2026-11-30 门户订单代办编辑和同步已全局部署

- 13:08 全局发布完成。远端 main 为 `34ac7bf9`，生产版本 `b055d737` 保留线上 WhatsApp 修复。办公室和北京后端均健康，五个登记站点制品核验通过，数据库版本仍为 `286_public_reactivation`。
- 13:09 用生产只读事务核验 Donna 对 Shirley-KC-1101（发票 2416）的有效授权。订单列表和编辑详情均允许代办跟进，Donna 具备编辑与同步权限。验收未改动订单或触发小满同步。
- 发布回执 `45bf1e8b157547d68b15bfeb948dbce0`。核验记录保存在 `.deploy_state/global-34ac7bf9-20261130/production-health-proof.json`。

## 2026-11-30 发票代办可见范围及最新 main 已全局部署

- 北京时间 12:07 发布完成。远端 main 为 `82a866ea`，发布版本 `f6356ae7` 保留原生产版本的 WhatsApp 恢复逻辑。办公室与北京后端版本一致、数据库连接正常，五个登记静态站点逐文件校验通过。
- 线上发票列表服务按 Donna 当前权限查到门户订单 `Shirley-KC-1101`（发票 2416），结果标记为只读。北京和新加坡主站均提供带该只读规则的同一份发票页面。数据库已升级至 `286_public_reactivation`，并核对三张新增表。
- 发布回执 `97eb6a9fe06f4087aa190566958c5f6b`，11 个阶段完成。核验记录在 `.deploy_state/global-82a866ea-20261130/production-health-proof.json`。

## 2026-11-30 下单请求列表读取失败、结账地址更新（待部署）

- 北京后端仍运行 `b6395c93` 时，10:04:04 的员工下单请求列表读操作等锁 5 秒后返回 503。列表遇到明确的锁超时会自动再读一次，仍失败时提示刷新；失败状态不展示空列表和总数。
- 核对本次反馈的订单，客户 04:44 保存默认收货资料，04:47 生成报价时没有带入地址第二行。原订单、发票和已发布 PI 的地址一致。客户门户已修复默认地址修改后结账草稿仍沿用旧值的问题。新地址会使旧报价和确认失效；手填地址和复购时选择沿用的地址按订单保留。
- 已发 PI 的运费和地址在「订单发票管理」编辑原 PI，运费位于「物流与备注」。保存后到「下单请求 → 处理原 PI」刷新、发送修改提案，客户确认后发布。此次修复未修改生产单据。

## 2026-11-30 客户下单请求处理弹窗锁等待（本地修复，待部署）

- 北京访问日志记录同一笔请求三次打开处理弹窗超时，随后审核成功。现场采样看到权限初始化持有审核共用的数据库锁并逐项查询管理员授权。历史日志未记录每次超时的持锁者。
- 分支 `codex/portal-review-lock-wait` 将重复启动时的权限读取从 536 次减为 2 次。保留原有权限校验与提交保护。员工门户读取超时时提示刷新，提交超时仍提示先核对原操作结果。
- 独占 MySQL 上给权限初始化连接的每条 SQL 加入 10 毫秒模拟延迟，并发打开同一订单弹窗。旧版持锁约 6.42 秒，弹窗超时；修复版持锁约 0.05 秒，弹窗成功。浏览器模拟首次读取超时后，点击“刷新状态”可显示原订单，全程仅查询。

## 2026-11-27 18:06 全局部署 main dabeb9ce

- 办公室统一发布入口已发布 `b6395c93`，包含远端主分支 `dabeb9ce` 并保留生产现用的 WhatsApp 修复。回执 `6ee5bb52b5224d87a2369cce83c63222` 成功，11 个阶段完成。
- 办公室、北京后端实际版本一致，两地公网健康检查均确认数据库已连接。第 284、285 版迁移已完成，已只读核对四张新表和七个新增字段。五个登记站点共 1,332 个文件通过摘要核验，两个公网主站均提供新版客户商品价格页面。核验未写入客户价格。
- 客户门户构建使用办公室已有的 pnpm 10.33.2，本轮仅在发布进程中补充工具路径。回执和核验记录在 `.deploy_state/global-dabeb9ce-20261127/production-health-proof.json` 和同目录 `schema-proof.json`。

## 2026-11-27 客户商品价格保存校验（已全局部署）

- 分支 `codex/portal-price-validation`。客户访问与账号 → 管理 → 商品价格接受带首尾空格、全角数字或全角小数点的单价。保存遇到无效值时显示商品规格、输入值和原因，并定位到对应输入框，包括筛选条件隐藏的商品。
- 只读核对反馈客户的 189 个规格，标准价均大于 0，专属价均为空。截图中的 48.29 可以通过原校验，触发提示的未保存原值无法从库中还原。

## 2026-12-01 TM 未绑定线索按业务员开放（待部署）

- 分支 `codex/tm-unlinked-staff-access`。店铺授权分析后，有私海权限的在用业务员可处理本人负责的 TM 未绑定线索。归属优先取有效且唯一的阿里账号绑定，历史资料沿用负责人精确映射。店铺撤权和业务员失权会阻止读取、操作及模型结果写回。
- 每日 06:45 扫描按业务员分开同步及计配额，每周梳理按本人生成。新开放的合格存量在线上下一次扫描后出现。现有店铺授权在发布后会覆盖符合条件的业务员，须在发布时确认扩大的 AI 分析范围。

## 2026-11-27 私海助理未绑定线索列表锁等待（Codex，已全局部署）

- 北京服务日志记录两次待处理线索接口返回 500，均在核对 TM 试点员工时遇到 MySQL 1205。分支 `codex/unlinked-list-lock` 将列表与每周梳理的查看操作改为不加行锁的授权及消息核验。业务员操作和分析写回沿用原有加锁检查。
- 修复版本在生产只读事务中查询 Rina 的待处理线索，返回 TM 25 条和 WhatsApp 4 条，未建档潜客 0 条。125 项相关测试通过，独立 MySQL 双连接验证复现了旧版等待，修复后的权限读取成功。尚待发布后用 Rina 登录页面核验。

## 2026-11-27 客户商城登录页背景（Codex，已全局部署）

- 分支 `codex/shop-login-photo`。客户门户登录页使用新的发制品实拍照，品牌标志、主文案和底部署名各有局部毛玻璃衬底。门户构建及 147 项单测通过。

## 2026-11-27 客户查重接口（Claude，已全局部署）

- 分支 `claude/customer-dedup`。新增 `POST /api/customer-dedup/check`：同事自建获客工具按社媒账号（10 个平台）或邮箱查重，返回已在同事私海（客户名+负责人姓名）、公海、未收录或无法判断四种结论，不返回联系人资料。接入说明见 [customer-dedup-api.md](customer-dedup-api.md)。
- 鉴权用现有个人 token（`ark_mcp_tokens`）或登录会话，新权限 `customer_dedup:read`（启动 seed 只自动给 admin，业务员角色要在角色管理页手动分配）；每人 30 次/分钟、600 次/天，迁移 `284_customer_dedup_checks` 建审计表。
- 生产只读核对（11-27）：社媒表 29,205 行，多为完整链接；抽样 298 个账号和 200 个 WhatsApp 号码全部能查回自身，单次约 0.05–0.3 秒，邮箱约 0.5 秒。生产事务隔离级别为 READ-COMMITTED。
- 上线前：合并 → 随 deploy.bat 发布（含迁移）→ 给相关角色分配权限 → 管理员发放个人 token。北京现有社媒客户 MCP 未改动，文档已指向新接口。

## 2026-11-27 12:04 全局部署 main 1a009b41

- 办公室统一入口将 `d22f13e8d9f4b752d766b70f7c4d30e78e18317f` 部署到生产，包含远端 main `1a009b41` 并保留生产 WhatsApp 恢复修复。回执 `49d6ea470fa748b8b55014aa6fec8c91` 成功，11 个阶段全部完成。
- 办公室、北京实际版本一致，两地后端和两个公网健康接口均确认数据库已连接。共享库版本为 `283_wa_unlinked_ai`，五个静态站点的 1,332 个文件均通过摘要校验。核验记录见 `.deploy_state/global-1a009b41-20261127/production-health-proof.json`。

## 2026-11-27 私海未绑定线索加入 WhatsApp（Claude，代码已全局部署）

- 分支 `claude/wa-unlinked-ai`（worktree `commission-system-wa-unlinked`），迁移 `283_wa_unlinked_ai` 接生产当前的 `282_client_desk_unlinked`。号码持有人在「WhatsApp 连接 → 授权范围」勾选「允许 AI 自动整理还没关联客户的单聊」，每天 7–22 点每小时扫描一次，和 TM 共用卡片、动作、每人每渠道每天 20 条配额和周报。
- 生产只读核对（11-27）：`client_desk_unlinked` 预设尚不存在；TM 试点用户 37 的未绑定分析授权为关；活跃 WhatsApp 号为用户 37 与 3，AI 外发均为关。办公室 SSH 本机 2223 转发未监听，生产 `.env` 未读到。
- 已完成：合并推送 main（`1dcb789f`）；生产预设 `client_desk_unlinked` 已创建（id 56，回读日分析 1200、周报 3000）。代码与迁移已随 12:04 全局发布上线。本次发布未调整两台后端的功能开关或 TM 授权。
- 上线顺序：合并发布（含迁移）→ 生产 `.env` 开 `CLIENT_DESK_UNLINKED_ENABLED/TM_ENABLED/WA_ENABLED/WEEKLY_REPORT_ENABLED` → 建预设 `client_desk_unlinked`（DeepSeek 提供商 4、`deepseek-flash`、无系统提示词、`max_tokens` 3000，周报取 3000、日分析取 1200）→ 管理员在 TM 来源配置点「授权分析」→ 持有人勾选 WhatsApp 开关。

## 2026-11-27 实时库存图色号匹配（已全局部署）

- 发布后已用线上两套现用母版和库存接口核对 20 个规格。运行版本的匹配代码在本地复算，Regular 两色仅 16 英寸低库存，Super 两色五个尺寸均正常。详见 `.deploy_state/global-1a009b41-20261127/colorwork-online-status-proof.json`。正式下载页验收等待亮哥重新登录。
- 分支 `codex/colorwork-stock-color-prefix`。实时预览和下载按同一尺寸兼容色名前导 `#`。核对当日线上 23 套母版和库存，有 8 套共 41 个规格受影响，其中 34 个应正常、7 个应标低库存。20g Genius Weft 的 Regular 和 Super 两套均涉及 Rose Golden 与 Cookies Cream。

## 2026-11-26 12:42 全局部署 main e321b6cd

- 办公室统一入口发布 `616a80ab7819b9d56cecd9b82f90471724067fcb`，包含远端 main `e321b6cd` 并保留生产 WhatsApp 恢复修复。回执 `fce3d5463893467ebac09927c7c04ca7` 成功，11 个发布阶段完成，含办公室、北京后端和五个登记静态目标。
- 共享库已核对版本 `282_client_desk_unlinked`、三张新表及试点授权列。办公室和北京服务均报告数据库已连接，开发动态发布账本已登记。客户跟进待办删除已上线，本次验收保留真实业务数据。验证记录见 `.deploy_state/global-e321b6cd-20261126/production-health-proof.json` 与同目录 `public-health-proof.json`。

## 2026-11-26 私海 B 轨审查修复（Codex）

- TM 试点可独立授权未绑定分析。列表、写动作和任务重查实时权限；分析与周报使用可校验的消息证据，清空动作可阻止在途周报重新带回旧信息。
- 关联及线索状态使用同一事务，可解除后重绑。「已处理」仅在新入站时回到待办。周报生成后重读正文，周报线索兼容字符串和数字 ID。
- 迁移以 `281_followup_recordings` 为基点，回退须在线检查三个表。已随本次全局发布部署，开关默认关闭。验收与范围见 [实施状态](requirements/2026-11-25-private-sea-unlinked-track/implementation-status.md)。

## 2026-11-26 客户跟进待办删除（Codex，已全局部署）

- `codex/followup-todo-delete` 在「待办」的已到期和即将到期卡片上增加删除。确认后从列表和待办计数中移除，保留来源、处理人及关闭时间。行动待办仍需填写理由。无需数据库迁移。

## 2026-11-25 18:46 全局部署 main 90ca03d6

- 从远端主分支 `90ca03d64f45256c076e53a3a4e21b0cceb91ea7` 取最新代码，合入原生产版本 `106c6dfed11fd220042598b121a13ce681fbcc44` 的发布历史。实际部署 `02dc1e57df05fae7a1265cc82588ced9e86425ac`，保留生产 WhatsApp 恢复修复。包含已提交生产订单的型号、数量和新增明细编辑，以及内贸跟进录音。
- 办公室统一发布入口完成 `office-and-cloud` 发布，回执 `1bf81b617b0e44a2a3976279f51ef2c5` 为 `succeeded`，11 个登记阶段完成。办公室和北京后端已核对提交，五个登记静态站点验收完成。共享库升级到 `281_followup_recordings`，已读回两个外键。开发动态发布账本已登记。
- 两个公网主站和办公室后端均返回数据库已连接。公网入口供应同一新版生产订单页面资源，匿名接口返回 403。出库轮询定时器恢复运行，邮件 Worker 保持发布前停用。四个临时发布任务已清理。
- 办公室录音转写模型可用，转写进程已启动。公网录音专用上传路由未激活，真实录音端到端验收待做。完整回执与验证记录保存在 `.deploy_state/global-90ca03d6-20261125/production-health-proof.json`。
## 2026-11-25 内贸跟进录音转写与 AI 整理（Accio，未提交未部署）

- 分支 `accio/followup-recording`（worktree `commission-system-accio-followup-recording`），设计见会话交付的《方舟-跟进录音转写与AI整理-功能设计》。录入跟进与已确认记录详情可上传录音（≤200MB、每条 ≤3 段），录音写共享 COS `domestic/audio/`；写不进 COS 直接报错，不落本地。
- 办公室实例 `ASR_WORKER_ENABLED=true` 时启动 `recording_worker` 线程：领取 queued → 局域网 ASR（`ASR_BASE_URL`，Bearer `ASR_API_KEY`）→ txt 写 `domestic/transcripts/` 并回读核对 → 删除原音频。ASR 离线或 401/403 只回队不计次；其他失败最多 3 次。北京保持默认 false。
- AI 整理只读转写，结果写录音行 `organize_*`，不改跟进记录；引用逐字核对，对不上的客户原话降为待确认。新 preset `domestic_followup_audio_organize`（启动自动创建）。
- 迁移 `281_followup_recordings`（新表，滚动安全）；Nginx `followup-recording-*.conf` 与 `deploy.bat --followup-recording-routing-only`。
- 待办：授权后合并、部署；办公室 `.env` 配 ASR 三项；ASR 防火墙仅放行 `192.168.100.3`；用真实录音做端到端验收。

## 2026-11-25 单产品库存同步保存失败（Codex，待部署）

- 北京生产版本 `106c6dfed1` 对产品 `86457595956461`（Super Double Drawn Genius Weft / 22 / #62 / 20g）记录三次 HTTP 503，该产品无成功的手动同步审计。用实际账号只读核验，MySQL 8.0.30 拒绝产品、SKU 和库存表的排他锁读取，也拒绝库存 UPDATE/INSERT。审计表及镜像表均存在并使用 InnoDB。
- 分支 `codex/stock-inventory-sync-fix` 改为共享锁读取产品与 SKU，保留库存排他锁。首次库存同步在写事务的同一 MySQL 连接持有产品级命名锁，防止并发写入不同的库存快照。库存与审计仍同事务提交。
- 独立审查通过。隔离 MySQL 8.4.6 的列级权限、首次同步并发用例均已验证先失败后通过。后端扩展测试 113 通过，1 条库存预占错误文案断言在基线 `e2d0e36f` 同样失败。
- 待授权按受管入口发布，并由 DBA 为北京后端实际使用的 `ark_app` 补齐 `okki_inventory` 列级权限，随后验收该产品的库存与同次审计。SQL 和验收方式见 [故障排查手册](runbook.md)。本次生产操作均为只读。

## 2026-11-26 重新编辑订单时的手续费重算（Codex，本地验证）

- `codex/reopened-payment-fee` 修复已保存的 PayPal 等按费率计价订单再次编辑时手续费停留在原值的问题。打开时按原明细和费率核对手续费，匹配的金额随商品、包装和运费更新。原值不匹配时保留，两个下单界面均可点「按费率重算」恢复自动计算。
- 已在隔离浏览器复现并验证修复，覆盖保存请求、已有约定费用和回款草稿手续费。此改动尚未发布。

## 2026-11-25 00:06 全局部署 main 9508fc9b（手机录物流单 P0、内贸充值核销迁移 280、产品雷达等）

- 生产原版本 `51be4eaa` 含 main 没有的 WhatsApp 恢复提交，故候选 `106c6dfed11fd220042598b121a13ce681fbcc44`（本地分支 `claude/release-global-9508fc9b-20261124`，未推 origin）以生产为基合入 main `9508fc9b`；相对 main 只多那 9 个 WhatsApp 文件，与 51be4eaa 一致。
- 包含 main 自上次发布以来 10 个提交：手机录物流单 P0 与动效 token、内贸充值跨批次核销（迁移 `280_domestic_recharge_allocate`）、内贸欠款口径、产品雷达分级、客户聊天 TeamRouter 路由代码、客户跟进抽屉与长草稿、工厂到货草稿滑动删除。
- 经办公室统一 `deploy.bat`（bundle 导入＋计划任务，`--revision 106c6dfe --no-pull`）发布，release_id `60de7108169a4a759ba388d915cbb761`。首次 activate 在新加坡静态准备时 SSH 握手超时失败（completed 为空、未冻结、未迁移，服务全程运行）；按 README 以同一 revision 重试成功：status succeeded、`deferred=[]`，schema 升至 `280_domestic_recharge_allocate`，出库轮询 verified 且 timer active，北京 ark-backend active。
- 外部核验：leshine.work、leshine.cloud、办公室 8001 `/health` 均 connected；两公网站点供应含新代码的 `MobileWaybills-CtyF5ZFt.js`、`DocumentScanner-M6XH1WXs.js`。三个临时计划任务已移除；证据位于办公室 `.deploy_state/global-9508fc9b-20261124/`。办公室管理 SSH 本次经 GameViewer 映射的 2224 端口。
- 未做：仓库手机真机拍单验收（定格校正、自动核对、返回手势与草稿恢复）；内贸充值核销的业务验收按其条目进行；静态与候选清理按受管维护入口 deferred。

## 2026-11-24 手机录物流单体验 P0 与动效 token（Claude，已全局部署）

- 拍完照定格当前帧并原地校正，不再闪过入口卡、校正、预览；只在找不到边或处理失败时进入手动校正。切到后台再回来自动重开相机（仅直拍模式）。
- 照片存好且单号、承运商、收件国家齐了自动核对物流，改字段停顿 0.7 秒再核；失败不自动重试，只给「重试核对」。
- 列表、拍摄、核对接入浏览器历史（`?step=capture`），返回手势回列表；核对页退出留内存草稿，列表顶部可恢复。恢复的草稿没有原片，只能重拍、不能调整边缘；开始另一张或 409 版本冲突时丢弃。
- `tokens.css` 新增 `--motion-press/fast/base/sheet` 与 `--ease-drawer`，用法登记在 DESIGN.md Motion；存量过渡随改随换。
- 验证：`test:mobile-waybills` 19 项、`documentScan` 11 项、主站 build、约定检查通过；两轮独立审查（测验验收按亮哥合并指令跳过）。未做：真机拍单（本机后端未隔离，未起后端）与帧率实测；已知未修：双击返回竞态、刷新后多一条历史、相册路径仍闪中间页。

## 2026-11-24 内贸发货对账支持已有充值核销（Codex，待部署）

- `codex/domestic-recharge-allocation` 为预存、先下单后付款客户增加充值流水和跨批次核销入口，兼容无原申请单的历史充值。页面区分账户余额、批次待核销和未分配到账资金；历史已发明细缺批次时提示核对期初。操作步骤见[内贸交付说明](domestic-delivery.md)。
- 核销沿用实际入账流水，仅增加批次分配证据。迁移 `280_domestic_recharge_allocate` 接 279，无历史自动分配。上线需随正式部署执行迁移；此任务未变更生产数据。
- 隔离后端用例 72 项、前端定向用例 22 项通过，主站构建通过。独立 MySQL 8.4.6 实例验证带旧分配记录的升级、无新分配时的降级再升级、相同请求并发重放、不同分配争用同一充值或批次的额度。前端内贸扩查 199 项有 6 项失败，同名测试在原版复现。

## 2026-11-24 客户聊天恢复 TeamoRouter Fable 5.2（新加坡路由和生产预设已启用）

- 生产预设 `customer_ai_chat`（20）已绑定专用 Provider `TeamRouter-Chat-SG`（18），模型 `claude-fable-5-2`。北京经新加坡 HTTPS 固定路径访问 TeamoRouter Messages，路由、校验和恢复步骤见 [专项部署说明](../deploy/README.md#客户聊天的-teamorouter-新加坡出口)。
- 北京生产后端切换前普通与流式日志为 41799、41800，切换后为 41801、41802。17:50 在 `leshine.cloud` 新建独立会话，页面显示 Fable 5.2 并收到完整回复 `OK`，生产日志 41803，耗时 7.145 秒。此次页面验收使用主站公网入口。
- 专项只调整新加坡 Nginx 的一个精确路径和一个聊天预设。已回读确认 Provider 18 只有此预设使用。回退目标为 `Fusecode`（16）及 `claude-opus-5-5`。结汇顾问仍使用 Provider 11。

## 2026-11-24 内贸经营决策台欠款口径（Codex，待部署）

- `codex/recharged-debt` 将欠款限定为截至统计期末曾有正向充值入账客户的负余额绝对值。客户明细、月末画像与汇总沿用同一口径，净余额仍汇总所有已知账本余额。指标版本升级为 `domestic-v4-recharged-debt`，旧分析快照需刷新。
- 本地实现只读核对生产账本：截至 10 月 31 日为 6 家、19,847.00 元，截至 11 月 24 日 13:27:32 为 7 家、38,171.00 元。

## 2026-11-24 12:14 全局部署订单快递渠道规则、办公室请求卡顿修复与跟进统计排序

- 生产原版本 `cc35a9c8` 含 main 没有的 WhatsApp 恢复等生产专有提交，故候选 `51be4eaae2fd0781479cb719f42dd889729c6809`（本地分支 `claude/release-global-0dd7f8ae-20261124`，未推 origin）以生产为基合入 main `0dd7f8ae`；相对生产只变 main 自上次发布以来的 44 个文件，无迁移、无 deploy/PM/门户改动。
- 包含：订单快递渠道按付款方式过滤（`0dd7f8ae`）、办公室上传与报工移出请求事件循环（`49656a91`）、客户跟进应跟未跟按等级排序（`11135095`）。
- 经办公室统一 `deploy.bat`（bundle 导入＋计划任务，`--revision 51be4eaa --no-pull`，先 prepare 后 activate）完成 office-and-cloud 发布，回执 `b7d2aa6ddbf340a0b02695136aa3d442` 为 succeeded、11 个目标全部完成、`deferred=[]`。办公室与北京后端均为 51be4eaa，schema 保持 `279_shipping_waybill_photos`，出库轮询 verified 且 timer active/enabled，邮件 Worker 保持原停用。
- 外部核验：leshine.work、leshine.cloud、办公室 8001 的 `/health` 均为数据库 connected；两个公网域名的发票编辑器资源已含新渠道规则表与提示文案。计划任务已清理，证据位于办公室 `.deploy_state/express-channel-20261124/`。
- 未做：正式订单页的真人点检（先选渠道、旧单拦截、整单粘贴）；办公室上传卡顿需按其条目在上传/报工期间复测首字节耗时。

## 2026-11-24 订单快递渠道按付款方式过滤（Claude，已全局部署）

- 分支 `claude/express-channel-rules`（主目录，基于 main `49656a91`），已合入 main 并推送 origin。新增渠道 `DHL报关`、`FEDEX报关`；付款方式与渠道按规则表配对，规则见 `docs/requirements/2026-11-24-express-channel-picker/README.md`，后端唯一来源 `app/invoice/shipping_policy.py`，前端镜像由测试锁定一致。
- 编辑器渠道改为按付款方式过滤的分段按钮（`InvoiceExpressChannelPicker.vue`），先选渠道时付款方式下拉把适用组排前面；改付款方式时同承运商自动切换。旧单不合规保存时拦下。门户/集成不带付款方式时只校验 9610 与精确的报关渠道值。
- 连带：便捷发货 + 其他快递不再显示「去 DHL 填 9610 申报」提示（`waybill_scope_service.is_9610` 与验货预填）。
- 验证：后端相关测试 184 项、前端发票测试通过，build 与约定检查通过；`test:invoice-read` 16 项与 `invoiceCustomerRemark.test.mjs` 3 项在改动前已失败。已做两轮独立审查（测验验收按亮哥合并指令跳过）。已于 12:14 随 `51be4eaa` 全局部署。

## 2026-11-24 办公室上传、报工期间其他页面卡顿（Codex，本地修复）

- 10:19 在办公室服务进程采样。一个本机预检请求等待 10.17 秒，期间主线程在处理验货或客户素材上传。另一次预检等待超过 12 秒，主线程多次停在验货照片入库。10:21 两台服务器对同一 RDS 各测八次，复用连接的 `SELECT 1` 在办公室为 184–253 毫秒，北京为 5 毫秒。脱敏时序保存在开发机主工作区的 `.deploy_state/office-latency-20261124/`。
- 本地分支 `codex/office-request-latency` 将验货工作站、客户素材上传、小程序内贸报工及运行实例心跳检查中的同步工作移到工作线程。客户素材入库时按目录、批次顺序加锁，并读取最新素材用量校验容量。无数据库迁移。
- 隔离并发回归覆盖上传等待时的 HTTP 预检、报工等待时的第二个请求、素材入库失败与清理。独立 MySQL 8.4 的 11 项并发验证通过，覆盖同批次争用容量和不同空批次同时首传。扩展回归 464 项通过，1 项既有调度任务清单断言遗漏了 5 个已注册任务，基线清单也出现相同差异。最终素材、验货和运行监控定向回归分别为 71、53 和 36 项通过。
- 尚未发布。上线验收需在办公室正常上传或报工期间，再测出库、发票、验货列表的首字节耗时。

## 2026-11-24 客户跟进统计看板应跟未跟名单（Codex，待部署）

- 个人、团队的应跟未跟弹框默认展示全部客户，按 S、A、B、C 级排序，同等级优先展示超期天数较多的客户。弹框顶部可按等级筛选，切换等级后从第一页查看。
- 回归覆盖个人与团队可见范围、同级排序、筛选后的总数、分页及首页预览。后端跟进统计测试 32 项、前端客户跟进测试 60 项通过，主站前端构建通过。
- 浏览器使用模拟接口验证了真实抽屉组件的四级筛选、翻页后切换等级、快速切换及关闭重开。后端接口另以隔离 SQLite 验证。

## 2026-11-23 22:21 全局部署手机录物流单、跨境申报与开发动态

- 办公室通过统一部署入口完成发布。办公室、北京后端实装 `8f2e831f`，包含远端 main `d229fb59` 和原生产 WhatsApp 修复。发布回执 `3f4fb8a95a27469e8fca52f52e93f9a3` 为 succeeded，开发动态发布账本已写入。
- 发布前按生产 `ark_users.id INT UNSIGNED` 修正迁移 277 的三处外键，在独占 MySQL 8.4.11 回放 275→279 后推送。生产共享库已读回 `279_shipping_waybill_photos`，三处外键和 11 张新增表均已核验。
- 五个登记静态目标完成，28 项必需检查全部通过。北京、新加坡与办公室内网的主站入口及手机录单、跨境申报、开发动态页面资源摘要一致，三个 API 均正确拒绝匿名请求。出库定时器恢复 active/enabled，邮件 Worker 保持原停用状态，办公室原有调度、回款同步和工厂到货开关与发布前一致。
- 办公室与北京的 `CROSS_BORDER_GO_LIVE_DATE` 和 `CROSS_BORDER_DXP_ID` 均未设置，正式导出前需配置。现场拍单和真实报关导出留待业务验收。回执与健康证据位于 `.deploy_state/global-4c571887-20261123-r2/`。

## 2026-11-23 手机录物流单（Codex，待部署）

- 根据 `fb462df4` 中的手机原型，个人账号可从发货检验的「手机录物流单」完成拍照、识别、物流核对与关联。原图、增强图和历史照片可在有权查看的验货单与物流跟踪详情中读取。
- 手机和电脑校验跨客户关联；手机要求先同步并确认国家差异。9610 报关导出保存验货单和运单关联快照，供后续更换时核对。迁移为 `279_shipping_waybill_photos`。
- 本地验收使用隔离 SQLite、模拟承运商及浏览器视频流，手机和三个桌面照片入口均已打开复核。扩大后端回归时，旧看板测试 `test_board_pending_excludes_legacy_outbound` 的固定单据日期已超出滚动 30 天窗口，在 main 基点也同样失败。现场反光面单、业务员真机和手机网络下的 AI 耗时仍待验证。详见[需求与验收记录](requirements/2026-11-23-mobile-waybill-capture/README.md)。

## 2026-11-23 方舟开发动态 P0（Codex，本地实现，待部署）

- 分支 `codex/devlog-p0`，基于 `b8c1bd75`。系统管理新增“方舟开发动态”（`/system/devlog`，权限 `devlog:read`）。日/周/月与自定义区间支持看板、事件时间线、待发布清单和证据抽屉。账本新增且尚未完成采集、数据过期及来源失败会提示。
- 采集器只读 Git，以 commit/patch-id 和全局发布账本计算状态。生产独有热修复回到主线后沿用事项键，有独有变更的合并保守检查覆盖范围。首次无账本离线采集得到 459 个唯一事项，末次工作树状态有变化，待发布数量须以接入完整账本后的结果为准。
- 回放主目录交接记录中 11 月 23 日 14:02 的全局候选 `d1f5bbb7`，验证 `07c450d8` 内容等价且已发布。跨境申报 `b8c1bd75` 为待发布，前提包括迁移 276/277、三项 `CROSS_BORDER_*` 配置和 `cross_border:read/write`。用内存 SQLite 经真实 API 写入 459 个事项，重放时 459 个均未变更，新增状态事件为 0；详情证据、清单与 KPI 一致。该回放只用一条真实账本样本，不能据此统计历史发布日。
- 68 项后端专项、66 项采集器和 67 项部署入口测试通过；前端 9 项看板、4 项导航测试与构建通过，项目约定检查通过。375px 无页面级横向溢出。页面状态截图在本地 `tmp/devlog-p0/`，真实快照及接口回放证据在 `tmp/devlog-acceptance/`。部署回归有 6 项既有失败，在实现前的干净基线复现。
- 全量后端对照以 `b8c1bd75` 为基线。常规套件基线 11,379 通过、65 失败、560 个准备阶段错误、89 跳过；候选首轮 11,428 通过、71 失败、560 个准备阶段错误、89 跳过。逐用例比对，多出的 6 项均为邮件审批测试在模块导入时设定的五分钟有效期过期，单独复跑该文件 9/9 通过。门户 MySQL 测试单独收集，两边均 37 通过、2,885 跳过。最终看板专项另行重跑，结果见上。实际 MySQL 并发和生产迁移尚未实测。对照证据保存在 `tmp/devlog-acceptance/backend-comparison.json`。
- 上线前需授权全局部署（迁移 `278_devlog_tables`），配置机器 token 哈希与开发机凭据，分配读取权限。历史回填预览有 7 条候选、3 个目录跳过；先补齐并核对自 09-01 起每次全局发布的范围和验收时间，再检查按日分布。历史回填、首次上传和定时任务尚未启用。恢复入口需人工补账。详见[运维手册](runbook.md)与[需求和分期](requirements/2026-11-23-ark-devlog-board-design.md)。

## 2026-11-23 年度新签复购奖三笔订单裁定（Codex，代码集成，待定发布时间）

- 工作树 `D:/MyProgram/commission-system-codex-annual-award-pan-orders`，分支 `codex/annual-award-pan-orders`。战报 2 内将 `Pan260611` 和 `Pan260717` 分别作为 John Watkins（小满客户序号 2096413）的新签、复购；`Pan 260605` 作为 Kaelyn Hawley（2090287）的新签，与 4 月首签同户。三笔原单和对应回款保持原状。
- 用 11 月 23 日 18:33:35 的小满镜像在只读事务中对照原代码和候选。潘康衡新签客户 50→51、复购客户 16→17、复购订单 72→72，新签加复购金额 USD 169,961.03→170,323.00，GMV 为 USD 406,716.45。其余 16 名参评人的金额和计数逐人一致。已对平候选的总览、按客户筛选的订单明细、海报快照。核对证据在主目录 `.deploy_state/annual-award-pan-orders-20261123/local-validation.json`。
- 189 项年度奖、指标明细及订单裁定测试通过，项目约定检查通过，独立审查没有阻断项。用户已授权合并推送，发布时间另定。当前生产战报未应用这三笔裁定；11 月 23 日 16:00 的已发送海报为当时快照 48/15。到 18:33:35，Chloe Speleers 的首单已标为新签，且新增了 Hair By Phyllicia，因此本次对照的起点为 50/16。

## 2026-11-23 方舟主站列表宽度适配（Codex，待部署）

- 主布局按路由声明保留阅读、录入等页面的宽度，列表默认随内容区伸缩，覆盖标签页、卡片和自定义表格。已移除私海助理、项目雷达、内贸经营决策台等列表的局部限宽，发票列表用测得的最小列宽分配可用空间。
- 本地 Chromium 模拟数据验收：2560px 窗口下，订单经营决策台的客户表格由 1400px 扩到 2224px，案例卡片区由 1440px 扩到 2264px。375px 窗口内发票可在表内横向滚至末列。工作台在大屏保持 1440px。

## 2026-11-23 标准列表大屏宽度适配（Codex，待部署）

- 主布局允许内贸订单等标准列表使用全部可用宽度。Chromium 以模拟订单实测，2560px 窗口中订单面板从 1440px 扩至 2264px，收起侧栏后为 2436px。1366px 窗口中面板仍为 1070px，800px 窗口中可在表内横向滚至操作列。
- 前端构建与项目约定检查通过。

## 2026-11-23 方舟开发动态看板（Claude Code，设计稿，未开发）

- 设计稿 `docs/requirements/2026-11-23-ark-devlog-board-design.md`：开发机采集 Git/会话/handoff 归并成「事项」，状态按内容等价（patch-id）推导，账本由部署器在生产侧写入，摘要去敏后经 ingest 接口上传；技术视图 + 全员更新日志两层。已做一轮独立审查并修订。原型 `docs/prototypes/ark-devlog-board.html`；P0 实施计划 `docs/superpowers/plans/2026-11-23-ark-devlog-p0.md`，经两轮独立审查已修订，尚未开始实现。待亮哥确认的事项：
  - 是否启用开发机→生产的定时写入；
  - 回填起点；
  - 摘要用什么通道生成；
  - P0 范围调整：运行版本文件推迟到 P1；恢复发布入口暂不写账本。

## 2026-11-23 手机录物流单提速与全屏取景（Claude，已全局部署）

- `main` 推送 `da8e72d0`（`554846f6` 后端批量判定本地出库：待录列表接口 14.5s→2.5s，开发机实测；`1f8f86ed` 列表每页 20 张滚动续载、拍运单全屏取景＋蒙版信息、动态找边取景框）。生产原版本 `8f2e831f` 含 main 没有的 WhatsApp 恢复，故候选 `cc35a9c8516e8c01ee4388c1319097578a397d0d`（分支 `claude/release-global-da8e72d0-20261123`）以生产为基合入 main，相对生产只多这 10 个文件。
- 23:46 经办公室统一 `deploy.bat`（bundle 导入＋计划任务，`--revision cc35a9c8 --no-pull`，先 prepare 后 activate）完成 office-and-cloud 发布，回执 `b3201c1ac9f3437fbc394bab9ac7dd2d` 为 succeeded、`deferred=[]`。办公室与北京后端均为 cc35a9c8，schema 保持 `279_shipping_waybill_photos`（无迁移），出库轮询 verified 且 timer active/enabled，邮件 Worker 保持原未运行状态。两公网主站 `/health` 200，均供应含新代码的 `MobileWaybills-P9Y6jt4H.js`。临时计划任务已移除；静态与候选清理按受管维护入口 deferred。证据 `D:/commission-system/.deploy_state/waybill-camera-20261123/`。
- 未做：真机拍照验收（内置浏览器用模拟相机流验证了找边与全屏布局）。

## 2026-11-23 客户跟进准备卡策略生成修复（Codex，已全局部署）

- 远端 `main` 已推送 `07c450d8f90bc0d2176ae7e652f2d5cf6dd9727e`。准备卡策略生成复用跟进 AI 的结构化输出，DeepSeek 默认关闭思考并返回 JSON，截断或无效 JSON 在同一时限内重试一次。合并结果与发布候选各通过 41 项定向测试。
- 14:02 经办公室 `deploy.bat` 完成全局发布。候选 `d1f5bbb7f83f0f8d96daf664d2c621bd0be61a3d` 从原生产 `433397e1` 只纳入本次修复。回执 `7dbf2343bb6449f3819f03985e0488da` 为 succeeded。办公室和北京的版本、策略源码摘要一致，5 个登记静态站点和 28 项必需健康检查通过。
- 共享库 schema 保持 `275_factory_inbound_batch`。出库轮询已恢复，邮件 Worker 保持原停用状态，办公室的调度、回款同步和工厂到货开关核对一致。真实准备卡未执行重试。发布证据见 `.deploy_state/followup-strategy-20261123/`。

## 2026-11-20 客户跟进 AI 与内贸导出全局部署（Codex，已部署）

- 22:08 经办公室统一 `deploy.bat` 完成全局发布。候选 `433397e1510436d018cf1e92f0def74ab44dfb2f` 包含最新 `origin/main@96e42ec3a3a8f6b2cabcafc181c363e39729507c`，并保留上一版生产 `4e5dc5aa` 的 WhatsApp 热修复。发布回执 `096e2679966440189a1070b4388c4e10` 为 succeeded。
- 办公室和北京后端实际版本一致，五个登记静态站点通过验收，28 项必需后检全部通过。内外网三个主站入口返回同一份带有客户跟进修复的前端制品，跟进草稿和原图接口鉴权正常。数据库仍为 `275_factory_inbound_batch`，本次无需迁移。
- 隔离候选通过 75 项测试，覆盖纯文字和多图整理截断重试、OCR 降级及内贸订单导出。出库轮询已恢复，邮件 Worker 保持原停用状态，办公室调度、回款同步和工厂到货开关与发布前一致。临时发布计划任务已移除。证据位于 `.deploy_state/global-release-96e42ec3-20261120/`。

## 2026-11-19 订单发票回款显示与最新 main 全局部署（Codex，已部署）

- 22:24 经办公室统一 `deploy.bat` 完成全局发布。候选 `4e5dc5aa6a0f7340a34a754846c752629c363ab4` 含最新 `origin/main@ee3e3a8c0e11bc086b7e7d3219cebd312ce70257`，并保留办公室已启用的 WhatsApp 热修复 `da3f52ff`。回执 `3c9c8d4c2ae44ef19801d54bbf601d72` 为 succeeded。办公室和北京后端版本一致，五个登记静态站点验收通过，28 项必需后检通过。数据库仍为 `275_factory_inbound_batch`。
- 用办公室已部署代码逐页只读核对 2,060 张发票。528 张回款金额全部与核对清单一致，另 7 张仍显示「—」。11 月已回款 USD 385,625.50，全历史 USD 1,632,445.03，两个汇总与各自统计范围内的列表逐单加总一致。发布前后本批方舟回款、小满镜像和首款记录的校验摘要一致。
- 出库轮询已恢复，邮件 Worker 保持原停用状态，办公室工厂到货拍照和入库同步开关已核实保持开启。发布用临时计划任务已移除。证据位于 `.deploy_state/global-release-ee3e3a8c-20261119/`。

## 2026-11-23 跨境申报核对一期（Codex，待部署）

- 按 `bfb1f6e7` 中的需求和原型实现 F1–F6，主站入口为「跨境申报核对」。
- 订单发票选择便捷发货时，每次保存都必须填写阿里信保订单号。新版编辑器和旧版开单入口共用校验。
- 迁移 276、277 依次增加发票阿里订单号、DHL 导入条目、人工审计及导出文件。上线需在目标环境配置启用日、DXP 传输编号并分配核对专员的读写权限。
- 脱敏夹具、原文件逐格比对、分票和并发验证及未取得的真实分票样本详见[实施笔记](requirements/2026-11-23-cross-border-declaration/implementation.md)。

## 2026-11-19 工厂到货拍照与入库同步启用（Codex，已部署）

- 办公室和北京后端已发布 `0746da2daa0363ed2afed65941a896a114af0c98`，回执 `ca3921eb3d544ed191067fb5acf2650c` 为 `succeeded`。数据库版本仍为 `275_factory_inbound_batch`。修复仅识别小满采购入库按未使用单号查询的精确空响应。未知或已发请求仍按原规则暂停。135 项工厂到货测试及独立审查通过。
- 办公室已开启拍照及小满入库同步。小满供应商为鄄城工厂 `SU0001`，目标为默认仓 `WH002`，采用已核实的采购中状态。北京和新加坡公网的工厂到货接口均转办公室。两公网和内网 HTTPS 验证页面、健康检查和受保护的入库预览。照片保存在办公室的私有目录，OCR 预设已创建。
- 现有管理员权限沿用；验收时有 1 个账号同时具备入库权限和有效小满绑定。开关验收时方舟到货单、入库批次均为 0，验收未创建真实小满单据。已部署的入库查回修复以 `e76bf9c4` 移植到 main。证据位于 `.deploy_state/factory-inbound-enable-20261119/` 与 `.deploy_state/factory-inbound-routing.json`。
- 生产 `factory_delivery_ocr` 预设切到 `deepseek-flash` 后关闭思考模式。两次获批调用同一失败样本：首次有 16 行 `quantity` 类型校验错误；补充数量整数、单位分列和不确定填 `null` 的规则后，16 行均返回整数数量并通过校验，随即保存生产预设。诊断只读单据，未写入库存。仓库默认 OCR 提示词同步了同一数量规则。

## 2026-11-18 最新 main 20d86027 全局部署（Codex，已部署）

- 以已拉取的 `origin/main@20d86027c6f86a1dcb710001767167bddeef1f2b` 为发布源码。固定候选 `aee14f98546e68f03182fbb0c506f02441457299` 的文件树与远端 main 完全一致，并保留上一版生产历史。办公室统一 `deploy.bat` 发布回执 `e73bac10cb9a44f1beb5d219bd26b740` 为 `succeeded`，北京时间 22:50 完成切换，随后恢复办公室及两地公网临时入口限制。
- 办公室、北京后端实装版本一致，五个登记静态目标发布并核验，两个公网主站返回相同新版入口和 SHA256。28/28 必需后检通过。共享数据库按 271→275 迁移并只读核实 `275_factory_inbound_batch`、11 张新表及到货明细批次列，writer 回执 `completed`。出库轮询继续 active/enabled，邮件 Worker 保持 inactive。工厂到货功能、专用上传路由和小满同步没有启用。
- 生产只读复算年度奖，翟佳盟 45 户复购、162 笔、146,352.55 美元，订单 22634 和 24977 已计入。最近已发海报仍为 11 月 18 日 16:00 档，本轮未补发。
- 发布前 326 项业务测试、110 项部署测试及隔离 MySQL 的四步迁移重放通过。临时发布任务已移除，历史制品清理由部署器留给受管维护。证据位于 `.deploy_state/global-release-20d86027-20261118/`。

## 2026-11-18 工厂到货 P2 同步与回写（本地）

- 在 `codex/factory-delivery-inbound` 接通批次预览、逐 SKU 确认 USD 单价、预占、一批一对小满单据及生产备货回写。可在单据内核对原单并从已验证阶段续办。本轮仅用模拟小满及隔离数据库验证。
- 三个远端阶段先保存请求，并在短事务内领取一次性发送权。失联后只有原单回读能推进进度。完成后单独提交回写，失败时只重试本地回写。已启动发送但查不到原单的批次保持待核对，详见[核验记录](requirements/2026-11-18-factory-delivery-inbound/p2-verification.md)。
- `FACTORY_INBOUND_SYNC_ENABLED` 默认关闭。正式启用需配置当前小满供应商、仓库和采购中状态 ID，并按授权范围验证真实测试单。

## 2026-11-18 工厂到货采购单与入库单联调

- 已按授权在小满完成一件货号 5603、默认仓 WH002、USD 1 的关联试单。采购单 `FI261118P4F71D9` 与入库单 `FI261118I4F71D9` 均保留指定单号，入库草稿按原 ID 转完成，实存 533→534、可用 332→333。
- 采购单回读仍为采购中，待安排数量 1。方舟的防重应按批次绑定两张外部单据和每条采购明细，并核对入库完成凭据。实际联调只写小满。多 SKU 同单验证和接入边界见[核验记录](requirements/2026-11-18-factory-delivery-inbound/p2-verification.md)。

## 2026-11-18 工厂到货 P2 接口验证

- 两次获批的一件采购入库草稿请求均被小满拒绝。零单价拒绝后经补充授权改用 USD 1，小满又要求至少关联一张采购订单。正式租户查询无采购订单可用，测试编号查无单据，库存实存 533、可用 332。
- 小满界面确认独立的「其他入库」和历史备货入库，现有采购入库开放平台接口查不到抽查的其他入库单。下一阶段需核实小满支持的其他入库建单与回读接口。
- 本地实现分配排序、小满采购完成凭据核验及生产单原子回写，迁移 `275_factory_inbound_batch` 保存批次和分配。发送编排、人工录入与预占共用写入口及最终防重模式等待正式业务路径。见[接口核验](requirements/2026-11-18-factory-delivery-inbound/p2-verification.md)。

## 2026-11-18 工厂到货拍照核对（P1）

- 在 `codex/factory-delivery-inbound` 开发 worktree 实现手机拍照识别与桌面核对。包含按单号匹配、候选选择、手工修正、查重、草稿与词表审核。迁移为 `274_factory_inbound_review`，办公室功能开关默认关闭。
- 390px 浏览器用合成 JPEG 和模拟接口验证校正、双图上传、候选选择、汇总与原扫描页导出。隔离 MySQL 验证新迁移、同日流水并发和活动单据唯一键。正式 preset 对 15 张样本的得分仍需仓库标准答案。
- P2 小满采购入库的防重模式、资源级办理权及生产单回写需在已授权的小满实测后定案。当前核对动作只保存草稿。办公私有图片路由的上线入口见[部署说明](../deploy/README.md#工厂到货拍照核对)。

## 2026-11-18 工厂发货单识别入库需求（Claude Code，历史设计记录）

- 设计开发文档与高保真原型（2026-11-18）：[design.md](requirements/2026-11-18-factory-delivery-inbound/design.md)、[prototype/](requirements/2026-11-18-factory-delivery-inbound/prototype/index.html)。拍照直接复用「文档扫描」DEMO 的真实算法模块，开发时抽成 `frontend/src/components/document-scanner/` 共用组件；原型须在仓库根起静态服务打开（`.claude/launch.json` 的 `factory-inbound-prototype`）。390px 与桌面已在内置浏览器验证完整流程。设计开发文档 v0.3 经两轮独立对抗审查（12 + 8 条）均已核实采纳：幂等键与已提交行、ark_invoices 行锁替代命名锁、疑似重复由人确认、识别 attempt_id、draft 模式 drafted 状态、单号多解释解析、快照按发票权限脱敏、整个 /api/factory-inbound 前缀转办公室。亮哥已确认核对页可改单号和等级（D18）。设计层面无待定项，下一步 P0：仓库校对 15 张标准答案，并实测小满采购入库接口。

- [需求与设计 v0.4](requirements/2026-11-18-factory-delivery-inbound/README.md)：手机拍工厂手写送货单 → 大模型识别 → 按生产单范围或小满 SKU 匹配 → 人工确认 → 切换前写小满采购入库（SU0001/USD/单价 0）并回写生产单。已定决策 D1–D9 来自亮哥。
- 15 张真实样本（`D:\发货单测试`，不进 Git）评估：表头被挪用、单号对应生产单 `batch_no` 后缀但多数单号不在方舟生产单里、颜色为工厂简写、单据不写等级。
- 两轮独立 Agent 对抗审查（15 条 + 8 条）均已核实采纳，文档升至 v0.3。亮哥已定：工厂以后在单据上注明等级（D10）；单号对不上或没写时按 SKU 跨单分配（D11）。回写生产单只需 `factory_inbound:write`（D12，权限放宽已登记）。亮哥更正对应逻辑（v0.4）：工厂回货只对应两类订单——生产备货订单（回写 received_qty）和订单发票里的生产单（只记录对应关系，不改发票）；库存单、预售单不对应；跨单分配只在备货单里；发票号里的生产单号按规则提取，重号人选。D13 作废。v0.4 已应亮哥要求补审（8 条，已核实采纳）：发现单号很可能是「月份 + 当月生产单序号」（与系统默认发票号 SC-MMNN 同规则，亮哥已确认；1071单 ↔ #20261071）；只对上库存单/预售单时改为按 SKU 跨单分配；发票定制行经 ark_custom_products 回填 ID 解析；对应记录存快照、不锁发票表、不显示发票客户名。需求层面已无待定项，下一步 P0：仓库校对 15 张标准答案。P2 前需实测小满采购入库能否指定 serial_id 或草稿转完成，并需在 `commerce_transition` 增加不绑定发票的资源级办理权。只读查询生产库，无代码、迁移或小满写入。

## 2026-11-24 产品风向标按大类改版（Claude，已合并 main，待部署）

- 页面改为 B1 / B3 / 50%幅度 三个标签页，每页 30/60/90/180 天的全部 SKU、颜色、尺寸、规格（去前缀的型号）及自定义组合排行与涨跌；每个大类可手动生成 AI 分析（规律 + 趋势预测）。口径见 [需求第 8 节](requirements/2026-11-18-product-sales-radar/README.md)。
- 新 preset `product_sales_grade_insight`（启动时自动创建，已存在则跳过）；沿用表 `ark_product_sales_ai_insights`，无新迁移。旧 preset `product_sales_insight` 不再被调用。
- 可信度分母 = 三大类行 + 识别不出型号的行（只看大类内会把 180 天上期误判为可信；配件等其他产品不参与）。当月标 `partial`，不参与 AI 趋势判断。规格统一全角括号/引号；`B10` 这类型号不归入 B1。
- AI 分析：同大类同窗口进程内单飞 + 「重新分析」5 分钟冷却；重新分析失败时保留上次 AI 结果。两轮对抗性审查共 16 条，除「详情国家分布可差分出隐藏国家合计」（与旧版款粒度相同，未改）外均已修复。
- 验证：后端定向 35 项、前端源码测试 6 项、构建与约定检查通过；浏览器用只读验收桩（真实库只读计算、AI 不调模型不落库）覆盖三个标签、视角切换、排行、抽屉、AI 降级和 375px。真实 AI 输出质量未验证。

## 2026-11-18 产品风向标 P0 + P1（Claude，已合并 main，待部署）

- 需求与分期见 [产品风向标需求](requirements/2026-11-18-product-sales-radar/README.md)。P0 只开放「备货管理 → 历史品名映射」（`product_sales:admin`），业务员页面在 P1。新表 `ark_product_sales_name_mappings` 迁移 272，未在任何库执行，随部署入口执行。
- 实测：旧产品库时期（2025 至 2026-03）品名只含型号，颜色/发长不可恢复，亮哥决定历史只看型号级 kg。2026 年确切 kg 2,419.580 与 Codex 报告一致；按件数口径，可信月从 2026-08 起。预填覆盖历史件数 58%，余下多为英文长品名需人工确认。
- P1：「客户经营 → 产品风向标」（`product_sales:read`）。颜色×发长涨跌、品类、小款冒头，点开看 12 个月走势与型号/国家分布，「解读这款」走 AI（preset `product_sales_insight`，表 `ark_product_sales_ai_insights` 迁移 273），可深链到决策台客户行动清单（带颜色/型号筛选，决策台读取 `?tab=&models=&colors=`）。当前近 90 天对比期（5–8 月）确切占比 74%，页面会提示涨跌只作参考。
- 同分支另含决策台颜色解析修复（982ada15，`#8TP8/18` 不再被截成 18）。
- 验证：后端定向 87 项、前端源码测试 5 项、构建与约定检查通过；P0、P1 各两轮对抗性审查已修复。浏览器验收用只读 mock 接口（真实库只读计算）覆盖总览、抽屉、AI 降级、深链与 390px；真实 AI 调用与新表写入未在浏览器验证（无隔离库）。
- 上线：部署入口执行迁移 272/273；角色页分配 `product_sales:read`（业务员）/`read_all`（主管）/`admin`（品名负责人）；负责人在「历史品名映射」点「扫描新品名」生成队列。

## 2026-11-18 方舟文档扫描（Codex，待部署）

- 主站新增「文档扫描」`/document-scan`。登录后可打开浏览器后摄实时找边或选择照片。浏览器相机不可用时可走系统拍照入口。拍后可拖动四角、应用透视校正，切换原图、增强或黑白，保存 JPG。照片在浏览器内处理，入口向已登录用户开放。
- 小米相机 `6.7.000480.0` 的安装包确认文档取景资源、三种效果及原生扫描和裁切增强调用。方舟用 Canvas 独立实现平面文档处理。初版依据为安装包静态分析，后续已补小米真机对照。
- 本地 390px Chromium 使用模拟登录和视频流覆盖直达、实时框、快门、权限拒绝回退、四角调整、效果和 JPG 导出。前端构建、约定检查及 93 项相关回归通过。扩展运行的登录传输用例有 5 项测试夹具错误，已在原目录独立复现。
- 小米真机同纸对照发现旧版取景会误识别表格内框，增强后纸面仍偏粉。候选已采用色差分区、纸面内外验证和四边直线拟合。实时扫描移至 Web Worker，采样间隔由 330ms 降至 135ms。增强通过局部白平衡校正纸色并提高印刷反差。
- 同一真机验收新版取景已框到纸张外沿。同一张裁切图重放的增强纸面 RGB 从 255/235/251 变为 255/255/255，P90–P5 灰阶差从 97 升至 163。真机复验发现自动裁切仍可压到标题顶部，默认裁切已增加每边约 4% 的安全余量，并恢复高质量缩放及不同尺寸重试。用保留的真机帧在浏览器重放，自动找边、标题、底部内容和 JPG 导出通过。前端构建、约定检查、97 项相关回归和窄屏 Worker 生命周期测试通过。实拍过程机位有变化，原生与网页间的首框耗时及尺寸比例无法作严格量化对比。
- 集成最新主站登录流程后，390px 移动浏览器验收未登录直达、登录返回扫描页、自动找边和 JPG 导出通过。集成回归 102 项通过。

## 2026-11-18 方舟主站登录与独立移动端素材停用（Codex，本地验证）

- 手机和桌面默认登录后进入主站工作台。受保护的主站业务深链仍会在登录后恢复。原独立素材应用及登录页已从构建移除，`/m` 和子路径统一回工作台。主站素材管理沿用原路由和权限。
- 主站构建和约定检查通过。最终构建的本地浏览器预览使用模拟 API 验证了 12 个路由场景，包括手机默认登录、旧书签、主站素材库和结汇深链。扩展前端测试通过 70 项，63 项失败在基线同名复现。尚未部署。

## 2026-11-18 工厂发货单识别入库需求（Claude Code，设计稿，未开发）

- 设计开发文档与高保真原型（2026-11-18）：[design.md](requirements/2026-11-18-factory-delivery-inbound/design.md)、[prototype/](requirements/2026-11-18-factory-delivery-inbound/prototype/index.html)。拍照直接复用「文档扫描」DEMO 的真实算法模块，开发时抽成 `frontend/src/components/document-scanner/` 共用组件；原型须在仓库根起静态服务打开（`.claude/launch.json` 的 `factory-inbound-prototype`）。390px 与桌面已在内置浏览器验证完整流程。设计开发文档 v0.3 经两轮独立对抗审查（12 + 8 条）均已核实采纳：幂等键与已提交行、ark_invoices 行锁替代命名锁、疑似重复由人确认、识别 attempt_id、draft 模式 drafted 状态、单号多解释解析、快照按发票权限脱敏、整个 /api/factory-inbound 前缀转办公室。亮哥已确认核对页可改单号和等级（D18）。设计层面无待定项，下一步 P0：仓库校对 15 张标准答案，并实测小满采购入库接口。

- [需求与设计 v0.4](requirements/2026-11-18-factory-delivery-inbound/README.md)：手机拍工厂手写送货单 → 大模型识别 → 按生产单范围或小满 SKU 匹配 → 人工确认 → 切换前写小满采购入库（SU0001/USD/单价 0）并回写生产单。已定决策 D1–D9 来自亮哥。
- 15 张真实样本（`D:\发货单测试`，不进 Git）评估：表头被挪用、单号对应生产单 `batch_no` 后缀但多数单号不在方舟生产单里、颜色为工厂简写、单据不写等级。
- 两轮独立 Agent 对抗审查（15 条 + 8 条）均已核实采纳，文档升至 v0.3。亮哥已定：工厂以后在单据上注明等级（D10）；单号对不上或没写时按 SKU 跨单分配（D11）。回写生产单只需 `factory_inbound:write`（D12，权限放宽已登记）。亮哥更正对应逻辑（v0.4）：工厂回货只对应两类订单——生产备货订单（回写 received_qty）和订单发票里的生产单（只记录对应关系，不改发票）；库存单、预售单不对应；跨单分配只在备货单里；发票号里的生产单号按规则提取，重号人选。D13 作废。v0.4 已应亮哥要求补审（8 条，已核实采纳）：发现单号很可能是「月份 + 当月生产单序号」（与系统默认发票号 SC-MMNN 同规则，亮哥已确认；1071单 ↔ #20261071）；只对上库存单/预售单时改为按 SKU 跨单分配；发票定制行经 ark_custom_products 回填 ID 解析；对应记录存快照、不锁发票表、不显示发票客户名。需求层面已无待定项，下一步 P0：仓库校对 15 张标准答案。P2 前需实测小满采购入库能否指定 serial_id 或草稿转完成，并需在 `commerce_transition` 增加不绑定发票的资源级办理权。只读查询生产库，无代码、迁移或小满写入。

## 2026-11-18 订单发票应收与回款卡片（Codex，待部署）

- 「应收/回款金额（USD）」上行汇总所选下单日期范围内可见、已同步且未取消的发票应付合计，包含手续费，下行显示已核验回款。后端定向 13 项、隔离 MySQL 3 项、前端定向 17 项通过。合成页浏览器验证桌面、窄屏、紧凑布局断点和七位数金额，并回归新签及首返筛选。

## 2026-11-18 订单发票概览与最新 main 全局部署（Codex，已部署，浏览器点击待验收）

- 订单发票概览展示 GMV、回款金额、新签个数、首返个数、总下单数。新签和首返按已标记客户去重，点卡片筛出全部对应订单，保留当前已应用条件和排序并回到第一页。再次点卡片、关闭标签或重置可取消筛选。
- 概览继续按选定下单日期统计可见、已同步且未取消的发票，排除取消处理中单据。回款采用列表「已回款」的独立权限与核验口径汇总 USD，部分金额可用时注明。平均订单金额从页面移除，原 API 字段保留。
- 后端定向回归 27 项、隔离 MySQL 9 项、前端定向回归 17 项通过。前端构建、约定检查及合成数据浏览器验收通过，覆盖 1440px 和 390px、两类筛选及键盘操作。扩大运行的发票前端套件有 26 项失败，同一批用例在原分支复现。
- 全局发布使用与 `origin/main@77b4da57` 文件树一致、保留生产历史的候选 `6ce15bbdda7aa896c7a9600d16703fe9f31accde`。办公室 `deploy.bat` 回执 `87a79ad882364ec7a4c4265bc73e2501` 为 `succeeded`。办公室与北京实装版本一致，五个静态站点均通过发布，28/28 必需后检通过。共享库升级到 `271_dom_fu_lost_record`，迁移 writer 回执已完成，两公网主站供应相同新版制品。
- 生产全量只读核对 11 月 1–30 日的 527 张统计范围内订单。GMV 和回款与对应口径一致，回款已核验 490 张订单并标记部分汇总。新签 52 个客户、52 张订单，首返 31 个客户、32 张订单，两类筛选的全部分页与数据库标记逐条一致。新版前端制品含五项指标及筛选。生产 Chrome 尚未登录，真实点击待验收。发布与核验证据位于 `.deploy_state/global-release-77b4da57-20261118/`。

## 2026-11-18 办公室校时与小满订单自动核对（Codex，校时完成 / 容差待发布）

- 办公室 Windows 时间服务原为手动且停止，阿里云 NTP 实测本机快约 21 秒。已备份 W32Time 注册表、移除工作组启动触发器，将服务改为开机自动启动并沿用 `ntp.aliyun.com` 同步。校时后五次 NTP 采样绝对偏差均小于 3 毫秒，W32Time 显示已同步，方舟原服务进程运行正常且数据库健康。服务器备份位于 `D:/commission-system/.deploy_state/office-w32time-before-20261118-111516.reg`。
- 方舟库存单首推结果待核对时，允许小满创建时间最早比原发送窗口起点早 30 秒，保持原上界及完整订单匹配要求。隔离测试覆盖两笔事件的时间差、30 秒边界、跨北京时间零点及超出租约的候选。以发票 2051、2078 的原始发送快照和小满实时 GET 只读回放，都能核对到原单（27616、27644）。容差补丁待生产发布。

## 2026-11-17 北京私海背调 V2 付费验收（Codex，已确认支出，证据绑定待修复发布）

北京的研究工具 Worker、Maigret 和 Monid 已开启，OpenClaw 自动领单保持 `0m`。Brianna Barcomb 的任务 #404 走弱线索，Run #421 扫描 88 站、2 站连接失败，Monid 一次 Instagram 查询实扣 USD 0.000810，钱包、供应商回执和方舟账目一致。付费候选的多行简介被事实校验拒绝，原 Run 随后超时。重领同任务的 #422 已提交报告且两入口回读一致，恢复轮无额外费用。候选绑定补丁在 `codex/monid-multiline-candidate`，28 项后端定向测试通过，尚未发布。见[验收记录](reports/2026-11-17-private-research-paid-acceptance.md)。

## 2026-11-17 流失客户跟进录入（Codex，待发布）

有实时跟进写权限的业务员可在录入表单按店名或编号查找启用的流失客户，支持直接保存及确认 AI 草稿。记录归实际录入人。仅凭流失例外提交的记录不改变跟进责任、待办、历史补录资格或公海释放周期。迁移 `271_dom_fu_lost_record` 接 `270_dom_fu_guided`。后端定向回归 89 项、前端测试 58 项、前端构建和隔离迁移验证通过。

## 2026-11-16 北京 OpenClaw 私海背调 V2（Codex，Agent 已更新，单客户生产验收完成）

- 北京专用 `ark-sales-agent` 已经受管入口更新到 `893c2e66`，Gateway RPC 与 `mimo-v2.6-flash` 实测通过，V2 技能和 MCP 工具已加载，heartbeat 为 0m。
- 用户指定的生产任务 #403 首轮网页检索超时，旧租约到期后重领同一任务。Run #420 已完成，3 条同 Run 引用，报告待人工复核，背调中心与私海助理按负责人权限回读一致。
- 方舟异步扫描与 Monid 的生产开关仍关闭。Maigret 独立扫描复测两份样本低于阈值，另一次明显较高。Monid 只读鉴权与余额查询通过。见[发布和验收记录](reports/2026-11-16-beijing-openclaw-private-research-v2.md)。

## 2026-11-16 最新主分支 893c2e66 全局部署（Codex，已完成）

- 本地和远端 main 均为 `893c2e66`。办公室、北京经统一发布入口部署 `d268716a85414da64db2a2be8d9923bfd43ce982`，候选保留原生产历史且文件树与远端 main 完全相同。发布回执 `c19a3c7ef8364e53a3915859d96ec72c` 为 succeeded。
- 五站发布成功，生产共享库从 263 升到 `270_dom_fu_guided`，28/28 必需检查通过。两公网主站返回同一主站制品。临时生成入口限制均恢复。
- 私海背调 V2 的独立 Agent 和生产 AI 预设未随本轮更新。见[全局发布记录](reports/2026-11-16-full-main-production-release-893c2e66.md)。

## 2026-11-16 私海背调 v2（Codex，本地候选）

工作区 `D:/MyProgram/commission-system-codex-private-research-v2`，分支 `codex/private-research-v2`，基点 `c2c36054`。实现按需重跑与 batch 筛选、租约内客户线索、证据校验与完整 Markdown 报告、Maigret 优先与弱线索 Monid 异步网关、OpenClaw 专用技能、按日/客户花费查看。迁移 `264_private_research_tools` 接 `263_customer_owner_claimed_at`。

验证使用隔离数据库与模拟供应商。研究与运行档案回归 170 项通过（其中含早期网关用例），最终 v2 与网关专项 20 项、私海助理后端 123 项、OpenClaw 89 项、发布脚本 29 项通过。Agent Runtime 有 2 项旧测试在基线复现失败。前端构建与模拟浏览器验收通过。迁移在隔离 SQLite 升降级通过并生成 MySQL 离线 SQL，Alembic 为单 head。

生产放行待配置 Monid 公司工作区及限额、新加坡认证代理、北京 Maigret 单独服务与 provider worker。打开队列前按服务文档验证跨境站点、实际搜索能力、模型长报告及并行 Agent 身份；完成 Rina 20 客户对照、按方案评估效果和花费后再启用分批补齐。估算用客户数 × 单客分钟 ÷ 并行数，按 15 分钟目标估计 1,000 位客户约 250 Agent 小时，4 路理论约 62.5 小时，实际以试点为准。

## 2026-11-16 私海助理今日建议（Codex，Git 交付，待发布）

- 本次按授权合并并推送 `origin/main`。包含 AI 输出和校验修复、R4/R8 入队调整、今日建议分组、R5 配置能力及 R3 复核的当日可见性。发布时需将专用 AI 预设的 1800 token 调整至 4000，再验收生产批次失败率和覆盖量。
- 只读核对运单现有可靠关联 0/528，R9 等运单绑定补齐。复购映射待业务校准。细节见[今日建议实施与验收](requirements/2026-11-04-private-sea-assistant/implementation-status.md#2026-11-16-今日建议)。

## 2026-11-15 Seedream 5.5 工作台参考图编辑（Codex，已发布）

- `499c5f369dcb42bbc602af1930c3238813aecbc8` 已快进合入并推送 `origin/main`。生产从两地原版本 `68f72bdd` 取仅含此修复的候选 `593488be4c085d3516af990c6d7754a5da4a5053`，通过办公室 `deploy.bat` 发布至办公室与北京，回执 `43f85b8ccc1146a5a7be024b58b84be5`。候选 130 项相关测试、严格增量约定检查及两地版本、代码摘要和公网健康检查通过。共享库 schema 为 `262_invoice_customer_sync_log`，本次无 DDL；客户跟进日期等 main 上的待发布改动仍按下方记录处理。
- 在已登录的 AI 生图工作台把会话 `174` 的失败任务 `550` 重试一次。任务 `551` 成功，仅调用 Seedream 一次，调用日志 `33891`，输出资产 `993` 为 `1024 × 1024` PNG。浏览器已验证该卡片缩略图和大图均正常显示。
- 发布与验收证据在主目录 `.deploy_state/seedream-release-20261115/`。办公室原管理端口 `2224` 被本机 `verge-mihomo` 占用，本次通过 GameViewer 临时映射 `12224` 及原固定 SSH 主机密钥完成发布；临时映射已停用，条目保留。

## 2026-11-16 客户跟进日期编辑（Codex，已全局发布）

- 修改提交 `3f1aa083` 已在 `origin/main`。办公室 SSH 恢复后，用全局发布候选 `a4f04b338b7ed65166ff4ad1e8dfcab1ba2eced9` 同时保留原生产 `593488be` 和远端 main `499c5f36` 的提交历史，候选文件树与后者一致。办公室 `deploy.bat` 回执 `c98e1165e4f146759b3c5b06e0b3f149` 为 succeeded，两地实装版本一致，28/28 必需检查通过，五站发布成功。
- 数据库经受管入口升级到 `263_customer_owner_claimed_at`，两个写入实例和原有外部 writer 已恢复。C 级频率原默认 60 迁为 30 天，一月未跟进释放规则尚无配置生效日。临时生成入口限制和办公室防火墙规则已恢复，临时发布任务已移除。
- 办公室和北京用实装跟进 API 和生产 MySQL 在可回滚事务里验证了两日期 PUT、GET、修改历史、清空下次日期、日期顺序校验和协作待办到期日，回滚后确认测试记录无残留。两公网主站返回同一含修复前端制品。生产浏览器原会话已过期，弹窗编辑路径另已通过本地浏览器验收。证据位于 `.deploy_state/global-release-followup-edit-dates-20261116/`。

## 2026-11-14 WhatsApp 未关联客户排除本人及平台通知（Codex，已发布）

- 用户授权候选 `68f72bdd1995fd5ed013c9ba0c186ae5c9774f7c`；办公室连接器及办公室/北京后端已通过受管入口发布，两地 HEAD 一致。schema262不变，无DDL，不含main其他新功能；发布ID `91595cc4551e45c3ba32fbb8beeb1582`。
- 默认未关联列表排除当前账号已验证本人PN/LID及WhatsApp平台通知，适用于所有业务员；退出/重绑同步撤回旧身份，信息不足不猜测。已有linked/ignored视图、消息存储和号码冲突保持原样。
- 63项后端、83项连接器测试和独立审查通过；发布后28/28必需检查及连接器鉴权健康检查通过。Rina本人真实页面103→101，剩余23通用名称/5号码未同步，五个冲突条目全部仍在。
- 紧邻发布的数据库快照逐项核对原8,387条消息ID和文本全部保留，5组冲突元数据和客户关联不变；本人221条+平台4条消息保留。与此前模拟224条的差异来自发布前新增1条消息。
- 实现分支 `codex/whatsapp-noncustomer-filter`（964b37ef）；生产专用分支 `codex/whatsapp-noncustomer-release`（68f72bdd）。用户后续授权将修复和发布记录集成main并推送，本次仅Git交付、不重复部署；集成63项后端回归和增量约定检查通过，运行代码与生产候选一致。证据归档于主目录 `.deploy_state/whatsapp-noncustomer-20261114/`；详见[实施与发布记录](reports/2026-11-14-whatsapp-noncustomer-filter.md)。

## 2026-11-14 Rina WhatsApp 联系人名称与手机号同步（Codex，办公室已发布）

- 用户授权仅办公室连接器发布并补全、核对 Rina 显示；`5c6e2704` 已经受管 `--whatsapp-connector-only` 入口发布成功。SQLite 一致性备份保留，schema262 不变；仅重启连接器，后端和北京未发布。Rina `active/connected`，无扫码要求。
- 真实页面、后端与连接器一致：103 未关联非群会话，缺名称 45→25、缺号码 101→7；原空字段新增20名称/94号码。启动前内存试运行19/94，运行后包含新消息/联系人同步，不混为启动补全数量。
- 103会话身份和原客户关联不变；备份中的8,385条消息ID与内容逐项保留，正常新增1条。实时同步另更新2条已有名称，已核验来源为可靠alias联系人；未变更原有非空号码。
- 77项连接器测试、46项部署相关测试通过；独立审查问题已修复，备份失败/健康失败恢复旧服务已隔离验证。Rina本人生产Chrome两页103条核验通过，25通用标题/7号码未同步；截图及发布证据归档至主工作区 `.deploy_state/rina-whatsapp-contact-20261114/`。
- 本轮按用户授权将 `codex/whatsapp-contact-metadata` 修复及发布记录合入 main 并推送 origin；不重复部署，办公室运行版本保持 `5c6e2704`。详见[调查与发布记录](reports/2026-11-14-whatsapp-contact-metadata.md)。

## 2026-11-13 私海筛选栏与最新主分支全局部署（Codex，生产已完成）

- 用户授权拉取最新代码并全局部署；固定 `origin/main@24d2cb6fc7b1050ca8bfa579599e1a73d24cb6f9`，办公室和北京实际 HEAD 已核验一致。主目录其他任务未提交内容未纳入候选。
- 统一发布回执 `df90230b56fd474399b2430617455c7e`，status=succeeded；两后端、两地色块路由、五个登记静态目标完成。共享 schema262 不变；出库 verified、timer active/enabled，邮件 Worker 保留停用；历史制品清理 deferred。
- 28/28 必需发布后检查通过。办公室、cloud、work 三处前端均为 `/assets/main-BFa2MOUe.js`，私海 CSS 摘要一致且含普通文档流定位，筛选栏滚动遮挡修复已上线。两公网主站健康及数据库连接正常。
- 三处生成入口已恢复至原配置，临时防火墙规则及两个一次性部署计划任务已清理；未中断活动图片任务、未改写 7 月旧 generating 记录。未执行终端应用商店发布或独立服务升级。
- 发布范围与限制见 [发布记录](reports/2026-11-13-private-sea-filter-global-release.md)；证据在 `.deploy_state/global-release-24d2cb6f-20261113/`。本记录取代下方本次修复的“未部署”状态。

## 2026-11-13 私海助理筛选栏滚动遮挡（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-private-sea-filter-scroll`，分支 `codex/private-sea-filter-scroll`，基于 `main@ca82e09e`；用户已授权提交、合并 main 并推送 origin；本次不部署。
- 私海筛选栏继承全局 `.toolbar` 的 `position: sticky`、导航栏顶部偏移和层级，滚动时覆盖客户卡片。`ClientDesk.vue` 的局部样式改为 `position: static; top: auto; z-index: auto`，筛选区域随页面正常滚动，其他页面的工具栏保持原样。
- 私海前端测试 22/22、前端生产构建（42.78 秒，保留既有分包大小警告）、增量约定检查通过；Git 巡检 `--no-fetch` 已执行，仅为本地快照。构建生成的两个无内容变化导航清单已恢复。验证材料保留至主目录 `tmp/private-sea-filter-scroll-check/`。
- 浏览器隔离验收：使用真实页面、分栏和客户卡片组件及模拟数据，1366×768 与 390×844 下滚/回滚通过，筛选栏计算样式为 `static/auto/auto`。旧样式对照在窄屏滚动 839px 后仍占据顶部 276px，并覆盖客户卡片；修复后随文档滚出视口。未连接生产后端，截图和夹具保留在上述验证目录。

## 2026-11-13 WhatsApp 同步授权回调超时（Codex，Git 交付，未部署）

- 用户反馈关联成功后同步消息返回 `HTTP 503 - authorization_unavailable`。生产只读核验：历史同步逐条更新账号时间、flush 后持账号排他锁数分钟，阻塞连接器 5 秒授权回调；现场 MySQL 锁等待关系及后端 1205 与连接器日志吻合。
- 分支 `codex/whatsapp-auth-lock-fix`，独立 worktree `D:/MyProgram/commission-system-codex-whatsapp-auth-lock-fix`。消息时间改为成功保存点后的局部聚合，批次末尾再更新账号，保留实时授权及批次原子性；无迁移、无前端或 Connector 变更。
- 受影响 SQLite 57 项、独立本机 MySQL 双连接 1 项通过；同一 MySQL 测试加载旧实现后确认 1205 失败。独立审查、约定检查和 diff 检查通过；Git 巡检为本地快照。
- 用户随后授权提交、合并并推送本次修复；Git 交付保留主目录其他任务的未提交修改，生产未部署。生产已提交 875 条消息/142 个会话只是现场快照，不能代表全量覆盖；授权超时仍待发布修复。上线需用户授权，经受管部署入口保留现有生产历史及账号授权。
- 证据与上线边界见 [修复记录](reports/2026-11-13-whatsapp-sync-authorization-lock.md)。

## 2026-11-13 客户跟进允许过去日期（Codex，Git 交付，未部署）

- 用户要求取消跟进录入的日期限制，允许选择前面的实际沟通日期，并明确授权合并推送。分支 `codex/followup-past-date`，基于 main `6dd163a3`；本次不包含生产部署。
- 日期选择器原本已允许过去日期；拦截来自协作客户保存时携带计划或当前进度的“日期必须今天”校验。移除该限制后，直接保存与草稿确认都支持过去日期及显式当前计划/进度；保留当前负责人权限、责任版本、计划用途、禁止未来跟进日期和下次日期不得早于跟进日期等校验，`historical_only` 入口约束不变。
- 新增 8 项回归，修改前 4 个过往日期用例失败复现；修改后相关 SQLite 隔离测试 44 项通过。覆盖 2 天前/45 天前、直接保存/草稿确认、实际日期统计归属、不倒退最近有效推进时间及既有校验；无前端代码或数据库迁移变更。
- API 与需求口径已同步，约定和差异检查、独立只读审查通过。Git 巡检使用 `--no-fetch` 本地快照，结果在 `tmp/followup-past-date-sweep.log`；未改动主目录其他跟进统计开发内容。

## 2026-11-13 客户跟进统计口径与本次结果必填（Codex，Git 交付，未部署）

- 分支 `codex/followup-next-step-rule`，worktree `D:/MyProgram/commission-system-codex-next-step-rule`。用户授权修改统计规则，随后要求本次结果必填，并明确授权提交、合并与推送；本次不包含生产发布。
- 「留下一步」改为选定周期内全部已确认跟进中，填写下次跟进日期的记录占比，不再要求沟通结果非空或有效；明细筛选、前端说明和需求文档同步。无记录仍为空，有记录无日期为 0%。有效沟通率等其他指标不变，无数据库迁移。
- 只读核对周笑雨 2026-10-15 至 2026-11-13：41 条已确认跟进、34 家客户、10 条有下次日期、0 条有本次结果，新口径为 10/41，页面取整 24%。截图中的 11 月 10 日记录 ID 166 已确认，但 result_code 为空，因此未计入有效沟通；未修改生产记录。
- 本次结果在直接保存/草稿确认/已确认记录修改时由前后端同时要求非空；草稿仍可空，历史不回填，已有结果省略时保留、不能清空。快捷「已回访无问题」保存有效沟通；字典项停用则提示从「记跟进」选择可用结果，保留待办。接口与需求说明同步。
- 新统计回归先在旧实现复现 3 个失败，必填回归先复现 5 个失败。统计 33 项通过；扩大全域 SQLite 回归 256 通过后，修复 1 处仍序列化空结果的旧测试夹具并复验受影响 50 项全通过（含新增停用边界），累计覆盖 258 个不同后端用例；前端跟进测试 43 项通过，最终构建成功（已有分包大小/混合导入警告）。原统计测试已固定业务日期以避免逾期天数随运行日期变化。MySQL 并发夹具同步，但本次未运行 MySQL 或真实浏览器验收。
- 独立只读审查及问题修复复核通过。验证日志在 `tmp/followup-tests-final.log`、`tmp/followup-build-final.log`；前者保留修复旧夹具前的结果，最终 50 项复验结果见本次会话。构建临时目录的清理被自动审批策略拒绝，保留现场；构建生成的无内容变化导航文件已恢复。
- 约定检查、diff 检查通过；已执行 Git 巡检 `--no-fetch`（本地快照），其他分支与未提交工作未处理。

## 2026-11-13 办公室公网入口迁北京（Codex，生产已切换，Git集成交付）

- 用户授权迁移主入口/隧道并处理客户端。任务worktree `D:/MyProgram/commission-system-codex-beijing-office-ingress`、分支 `codex/beijing-office-ingress`、基点 `db8328aa`；用户随后明确授权本次合入main并推送；新加坡回退通道保持现状。此次Git集成不触发再次部署。
- 两地应用已发布 `e868f077039add1611ef564e90fc5e0d4538cd87`，release_id `ede451dd85534d59b43d9dc584e3d7cc`，status=succeeded；schema262不变，五静态目标完成，出库verified/timer启用，邮件Worker保持停用，清理deferred。
- `.cloud`办公室专属API经北京回环8002 SSH隧道直达办公室8001；`ArkOfficeBeijingTunnel`专用账号/key、限权和真实自动重连已验证。原新加坡FRP及`.work`保留，独立PM/hair/video/outreach不迁移。DNSPod误指北京的work根A已暂停，权威与公共DNS只返新加坡，取代上一条的DNS待修状态。
- 28/28必需部署检查通过；部署/路由65项、前端地址15项、集成说明23项、发票创建隔离1项通过，前端构建通过。历史回款完整小文件校验及3种图片64KB样本对照、登录态只读接口/MCP初始化成功，未代做业务写入或发货。
- 小程序cloud源码preview成功（442694字节），用户确认合法域名已添加；二维码 `tmp/wechat-preview/preview.png`。手机登录/接口、审核/正式发布未完成。PDA1.0.6 APK已构建（31测试通过/1网络测试跳过），实体安装及扫码未完成；保留旧保存地址与待确认报工。
- 正常色块发布导致两处MCP/COLORWORK块换序，收尾控制器严格验证此唯一重排后允许回退，其他漂移仍阻断；16项测试与独立审查通过，现场只读验证匹配。回退从任务最新提交执行，生产e868旧控制器不识别换序。未实际切回演练。
- [实施报告](reports/2026-11-13-beijing-office-ingress.md)、[部署与回退](../deploy/office-beijing-ingress.md)、工作区 `.deploy_state/office-beijing-ingress/` 保留证据。未触碰主目录其他改动。

## 2026-11-13 小满旧出库删除后自动重建（Codex，已合并推送并全局发布）

- 工作区 `D:/MyProgram/commission-system-codex-deleted-outbound-auto-recovery`，分支 `codex/deleted-outbound-auto-recovery`，基于 `c4e89879`；实现 `c090e6d2` 已合并推送并发布，受控恢复工具提交 `514a5193`；后续文档提交不触发重新部署。
- 发票「同步」「保存并同步」先核对唯一待出库旧镜像在小满确已删除且无其他有效出库；安全结束已有明确接受、租约结束的明细更新链，保留发送回执、回款和验货照片，同事务隐藏旧镜像并等待新版发票成功推送后由原任务核库存、查重重建。缺证、未知结果或并发变化不重建；分批、预售及旧删除失败候选沿用原流程。
- 衔接修复包含本地镜像 ID 与小满 ID 区分、同秒推单代次，以及 Python/Node 仅使用成功 create/update 日志决定重建版本。无新迁移或前端修改；发布需同时包含后端与 Node 自动出库文件。
- SQLite 相关回归 273 项通过，最终专项 30 项通过（274 个不同用例）；Node 157 项、严格约定检查及差异检查通过，独立审查无剩余阻断。MySQL 独占实例验证被旧夹具缺少发送账本表阻断，在未修改基线复现，不能报集成通过。临时进程已关闭。
- 详细范围、验证及限制见[实现记录](reports/2026-11-13-deleted-outbound-auto-recovery.md)。Git 巡检为 `--no-fetch` 本地快照；未处理其他工作区改动。

- 发布 ID `2214cf999d394ecf85506c62aad1be20`；两地实际 HEAD `c090e6d2`、schema262，后端/色块/五静态目标完成，出库 verified 且 timer active/enabled，邮件沿用停用；共享迁移 writer 已恢复并 completed，AI 入口恢复。首次新加坡路由健康探测失败后，经固定回执恢复入口接续，未重复迁移或应用重启；102 项部署回归及独立审查通过。
- 26/26 必需部署检查通过；三处正确目标前端入口同为 `/assets/main-Cp9FhEou.js`。后续未固定地址的 .work 首页探测失败。
- 公网 `leshine.work` DNS 同时返回新加坡和北京；正确目标 HTTPS 健康，误选北京时 TLS 失败。未改 DNS，仍需独立处理该域名访问异常。真实删单→自动重建生产写入验收未做；清理按约定 deferred，测试数据清理审批拒绝后工作区暂留。证据在 `.deploy_state/deleted-outbound-release-20261113/`。

## 2026-11-13 Ginny / Tilly Gay 预约客户范围（Codex，Git 交付，未部署）

- 亮哥明确授权先补提成归属快照：客户 `104825242721250` 已创建快照 `1805`，Ginny / `55411216`，按已核验员工与主管规则为 2% / 1%，无二级主管；独立读回确认一条有效完整快照。当前代码下的客户搜索和提交前校验均已通过，未代提交预约、未重算回款。
- 任务工作区 `D:/MyProgram/commission-system-codex-design-customer-owner-scope`，分支 `codex/design-customer-owner-scope`，基于 `main@485f113c`。预约搜索、提交及预约上下文客户标签统一匹配小满 `owner_user_ids`，素材管理/门户权限不扩大范围，super_admin 保留全量；门户账号和业务预览的原快照范围不变。
- 搜索与提交均核验实时角色授权及绑定，旧 token 在撤销管理员或设计写权限后不能继续放行；不存在/越权 403，无有效绑定 409。
- 相关不同用例累计 102 项通过（含 14 项新增 API 回归）；3 个附件删除旧用例失败已在未修改 main 上复现。无前端与迁移，不做生产预约写入验收。完整证据及检查状态见[修复记录](reports/2026-11-13-design-customer-owner-scope.md)。
- 快照已生产生效；亮哥后续已授权提交、合并 main 并推送 origin，本轮明确不部署。操作脚本、写前状态和读回证据归档至主目录 `tmp/tilly-snapshot/`，本任务已合并分支与 worktree 在验证交付后清理。

## 2026-11-13 跟进统计日历左侧标签裁切（Codex，Git 交付，未部署）

- 分支 `codex/followup-calendar-labels`，基于 `main@6f4273fd`；亮哥已授权提交、合并并推送 main，本次不部署。验收证据交付时保留至主目录 `tmp/calendar-label-check/`。
- `StatsRhythmChart.vue` 的日历网格原本只留 12px 左边距，绘制在网格外的星期标签超出 canvas 后被裁切。左边距改为 36px，标签间距显式设为 8px，兼顾紧凑卡片与普通图表；不改变统计数据、日期或点击事件。
- 验证：统计看板 Node 测试 9/9、前端生产构建（32.27 秒，保留既有大包提示）、增量约定检查和 `git diff --check` 通过。`git_sweep --no-fetch` 已执行，仅为本地快照，未处理其他工作区欠账。构建日志位于 `tmp/calendar-label-check/build.log`。
- 浏览器隔离模拟验收通过：280/360px 紧凑图、280/720px 普通图的七个星期标签与跨月标签完整可见，日期格点击仍返回对应日期，每日数据表可展开；截图及夹具保留在 `tmp/calendar-label-check/`，未连接生产或写入业务数据。

## 2026-11-13 发票客户手动同步修复原表负责人（Codex，已授权全局发布）

- Git 交付已完成：拉取核对后，在主 worktree 快进合并并推送 `6f4273fde2aabf03e5bc5cf59134b21b7a703984`，远端 main 已再次核验一致；主目录原有六份重叠文档改动已恢复，保留备份 stash `684c18ac6bdd3f028191a7d221be84cc74c4b376`。
- 全局部署尚未开始：办公室 `office-prod` 的既有 SSH 转发端口 2223/2233 拒绝连接；已探测直连及新加坡转发路线仍不可用，UU 远程窗口未能通过现有获准接口恢复。需要恢复办公室 SSH 通道，或打开 UU 主窗口供接续。北京/新加坡健康检查正常，观察到北京代码为 `954e3ced`、共享 schema 为 `259_outbound_link_proof`；这些是本次预检快照，接续前需重新核对。
- 生产未切换、未授予客户表写权限、未执行迁移 260→262。预检另见 1 个 expo session/result 仍为 generating，发布前须核对任务并按既有 AI 排空流程处理。接续证据 `.deploy_state/customer-owner-release-20261113/preflight.json`；本任务 worktree 暂留以便继续，不能将 Git 交付当作线上生效。
- 用户指出选择客户的手动同步仅更新 Ark overlay，`customer_info.owner_user_ids` 未填充，直接读取原表的选择器仍不可见。截图客户 Hallie Ducharme 原表当前值由用户手工补入，不能当作旧代码同步成功证据。
- 工作区 `D:/MyProgram/commission-system-codex-invoice-customer-owner-sync`，分支 `codex/invoice-customer-owner-sync`，基于 `main@c819a31d`；保留主目录和其他任务改动。亮哥后续已明确授权合并推送、拉取最新代码并全局部署；实际发布结果以随后核验记录为准。实现与测试阶段未写生产、未调用真实 OKKI。
- 手动同步同事务更新原表负责人、方舟 overlay 和审计。已有原表行仅显式 UPDATE `owner_user_ids`，缺行只插入 ID/名称/国家/负责人，其他资料由原管道维护；原表 owner 使用数字 JSON 数组。数据库自身可更新 `updated_at`，外部资料版本 `update_time` 不变。
- 验证上游客户身份和完整 owner 列表；缺失/畸形归属拒绝，明确 `[]` 才清为公海。查询前后快照、版本判断和行锁拒绝慢响应覆盖较新归属；SQL/审计/commit 失败回滚并返回 503，不能只写 overlay 就报成功。搜索和写入共用北京时间解析，修复 ISO offset/Z 与 epoch 比较。
- 新增审计迁移 `262_invoice_customer_sync_log` 接 `261_followup_insights`，已检查全部分支迁移历史及单 head；迁移文件依项目约定暂存，未执行生产迁移。发布前仍需核对最新编号和 schema。
- 验证：原缺陷 5 个回归先失败；四个相关 SQLite 测试文件 71 项通过，收尾时间极值补丁再跑专项 41 项通过（合计 72 个不同相关用例）；真实临时 MySQL 8.4.6 的迁移、JSON_CONTAINS、跨库回滚、并发锁及最小列级权限共 6 项通过。独立复审无阻断项，约定严格检查和差异检查通过；仅保留 jose 既有弃用警告。无前端修改，未执行浏览器或生产功能验收。
- 只读核验 `customer_info` 为 InnoDB，`company_id` 唯一索引及最小插入所需默认值符合；`ark_app` 当前没有该表写权限。发布需要经授权增加 `UPDATE(owner_user_ids)`、`INSERT(company_id,company_name,country_name,owner_user_ids)`，并由统一部署入口执行审计迁移，详见 [运行手册](runbook.md)。本地 `.env` 连接权限不代表运行账号权限。
- Git 巡检使用 `--no-fetch` 本地快照，仅报告既有其他任务欠账。MySQL 测试进程由夹具正常关闭，运行元数据/日志位于 `tmp/mysql-customer-01/`；递归清理其中本次新建 data/temp 的动作被自动审批拒绝（仅返回 `blocked by policy`），目录暂留，未换工具绕过。

## 2026-11-12 客户跟进统计看板 P1/P2 接续完成（Codex，Git 交付未部署）

- 接续 Kimi 未完成分支，在 `D:/MyProgram/commission-system-codex-followup-stats`、`codex/domestic-followup-stats-complete` 独立完成；原 Kimi 工作区保留。亮哥已授权提交、合并 main 并推送 origin；本次不部署、未访问生产。
- 个人/团队统计、筛选与下钻、当前责任覆盖、质量口径、统计名单/非工作日设置、AI 八类建议、独立脱敏生成、证据重验、按人反馈、幂等转待办和调度恢复已实现；P3 钉钉推送与反馈回灌不在本次范围。
- 验证：客户跟进后端 246 项通过，最终两项补丁再跑相关 27 项通过；前端 39 项、隔离 MySQL 迁移及并发 4 项、前端构建与约定检查通过。浏览器在模拟环境完成管理者、业务员、桌面与窄屏主要操作。未调用真实 AI。
- 集成 `origin/main@45f8718a` 后复验：后端 248 项、前端 39 项、MySQL 4 项与构建均通过；唯一 Alembic head 为 261。
- 新迁移 `261_followup_insights` 接 `260_client_desk_board`；合并/发布前需再次核对编号、目标 schema、AI preset 与统计配置。生产结果字段填充率、实际性能和真实 AI 文案质量尚未验收。
- 详细交付与证据：[实施记录](requirements/2026-11-12-followup-stats-board/implementation.md)。
- Git 巡检已按 `--no-fetch` 完成（本地快照），临时预览已停止；测试 MySQL 目录清理遭工具策略拦截，暂留 `tmp/mysql-stats-*`，不影响本地代码交付。

## 2026-11-12 库存图文字白底纠正（Git 交付，未部署）

在同一 `codex/colorwork-label-redraw` 分支继续修正色号／尺寸白板：四套已核对源文件通过封存 SHA 与完整底图绑定，绘字透出真实背景；未知／新设计保留原流程，避免错用旧背景或阻断导出。已补回归及独立审查。亮哥已授权合并并推送 main；本次 Git 交付不包含部署。见 [修复与验证记录](reports/2026-11-12-colorwork-missing-label-redraw.md)。

## 2026-11-12 库存图尺寸补齐与导出叠字修复（母版已生效，代码未发布）

用户授权下通过页面补齐4套母版6个有货尺寸，另此前已补1个；23套前后快照仅预期条目变化，保留旧版本。实际下载发现源配置缺失文字位置时重绘会叠字，隔离分支 `codex/colorwork-label-redraw` 已修复 JPG 的同排文字定位与旧字清除，回归及构建通过；本次随白底修复交付 main，尚未部署。明细与证据见 [核验记录](reports/2026-11-12-colorwork-missing-label-redraw.md)。色号对应不确定的未改。

## 2026-11-12 私海助理读取提速（Codex，Git 交付，未发布）

- 工作区 `D:/MyProgram/commission-system-codex-private-sea-read-speed`，分支 `codex/private-sea-read-speed`，从 `main@4e6f269c` 创建；保留其他任务的未提交内容。亮哥已授权合并并推送 main，本次 Git 交付不包含部署，未访问生产。
- 普通档案冷请求的小满调用由 2 次降为 1 次，来源组装由 2～3 次降为 1 次，摘要和受限建议复用来源依赖。请求内归属和私海清单去重；档案/时间轴/查看详情的归属成功缓存 60 秒，私海清单 45 秒，按库、用户、当前 OKKI 绑定与客户隔离。写操作、WhatsApp 打开与复制草稿始终实时核验；TM 建议在列表中的实时归属检查也保留。失败不跨请求缓存，新转入缺卡刷新、转出返回 404，实时拒绝与并发读串行化。
- 全部客户先读取建议排序投影、按已存分数分页，当前页默认 20 行才做实时建议判定。已失效建议可保留排序但隐藏内容，总数、关键词、等级筛选不变；今日建议和原因筛选维持先实时判定再计数。消息仅查询所需列，普通列表最近接触用带现有来源 ACL 的数据库 MAX 聚合。
- 前端档案和时间轴并行，档案先显示，时间轴单独重试；轮询只刷新档案，结束后补刷时间轴。今日列表直接复用 today 数据，连续搜索/翻页最多 15 秒复用，避免叠加后端 45 秒后变成约 90 秒；手动刷新、切回、写后和分析完成重新获取。搜索保持 Unicode casefold 语义，旧响应不能覆盖新筛选/客户/写后结果。
- 验证：隔离 SQLite 私海 73 项、Alibaba 业务边界 31 项通过（正式 DB 配置指向本机哨兵端口）；`npm run test:client-desk` 16 项通过；`npm run build` 通过（28.10 秒，保留既有大包/混合导入提示）；`python scripts/check_conventions.py --strict`、`git diff --check` 通过。独立审查发现项均已修复复核；无迁移。
- 浏览器验收未完成：Computer Use 无法可靠识别 Windows Chrome 当前 URL，明确中止；未点击、导航或获取有效页面截图。前端交互行为已用真实 composable/Vue watcher 和延迟 API 验证，但不能替代浏览器验收或生产耗时测量。隔离恢复夹具在 `tmp/private-sea-ui/`，服务已停；构建证据在 `tmp/private-sea-read-speed/build.log`。
- 已同步接口摘要与私海契约/实现记录。收工 `git_sweep --no-fetch` 为本地快照，仅报告已有其他分支欠账，不自动处理。

## 2026-11-12 订单回款同步指引（Codex，Git 交付，未部署）

- 用户反馈“李宝珠261102”保存修改后未同步，首次回款入口已关闭，补登记也不可用。新旧订单编辑页的回款区现在明确提示“请先保存并同步，再补登记回款”，并提供受订单编辑及同步权限控制的同步入口；无权限时提示联系有权限同事。
- 保留回款登记的同步及金额校验。关联任务未结束、同步结果待核对、首次回款处理中、预售主单受限时显示对应处理指引，不提供新的同步入口；保存或同步期间锁定回款操作。
- 共用保存同步入口区分未保存修改与已保存未同步：前者沿用关联同步，后者直接校验同步；仅修改分组仍会补完未同步的订单，已同步且无修改不再重推。直接同步后重新读取订单状态，保留请求期间的本地编辑；状态读取失败时暂停重试和回款写入，提示重新打开核对。
- 验证：60 项相关 Node 回归、前端生产构建、约定检查及独立审查通过；隔离模拟页面在真实 Chrome 验证新旧版本的未同步、处理中、同步完成后打开补登记、关联任务、结果待核对、无权限场景及 390×844 窄屏。未提交回款，未修改生产数据；真实生产同步未执行。
- 实现分支 `codex/receipt-sync-guidance`。亮哥已授权合并并推送，本次交付至 `origin/main`，不部署。验收入口为 `frontend/tests/invoiceReceiptSyncGuidanceHarness.html`，其中回款请求全部由隔离适配器模拟。
- 扩大验证发现 `invoiceRead.test.mjs` 的 16 项旧用例在测试模块链接阶段失败（缺失 `useTableView` 等依赖替身）；在未修改的主工作区复现完全相同的 16 项失败，属基线测试夹具问题。本次未修改该测试或其目标 `useInvoiceManagePage.js`。构建日志和基线复现记录位于 `tmp/receipt-sync-guidance/`。Git 巡检按 `--no-fetch` 执行，仅反映本地快照。

## 2026-11-12 发票号复制反馈（Codex，Git 交付，未发布）

- 实现分支 `codex/invoice-copy-feedback`。订单发票列表点击复制后仅隐藏该发票号的复制图标，保留按钮占位和键盘焦点；复制成功提示「复制成功」，800ms 后恢复图标，失败立即恢复并提示重试。
- 同一发票在反馈期间防止重复触发，不同发票独立处理；页面停用或卸载时清理定时器并忽略已离开页面的异步回调。
- 已验证：前端 `npm run build`、`npm run test:invoice-layout`（10/10）、`python scripts/check_conventions.py` 和 `git diff --check` 通过。构建仍有既有混用动态/静态导入与大包提示。`python scripts/git_sweep.py --no-fetch` 已执行，结果为本地快照，未处理其他工作区的历史欠账。
- 浏览器模拟数据验收通过：剪贴板参数、两行独立反馈、重复点击防重、失败恢复、Enter/Space、焦点保留、布局稳定及不打开详情；未发起业务写入，独立审查无阻断问题。证据位于 `tmp/invoice-copy-feedback/results.json` 和 `two-rows-pending.png`；既有列表浏览器脚本已同步新文案与恢复时机。
- 同步后的 `frontend/tests/invoiceListDensity.browser.py` 完整回归通过（1920、1366、1440、390 像素宽度，复制成功/失败、排序及旧偏好）；证据位于 `tmp/invoice-copy-feedback/list-regression/`。本次启动的本地预览服务已停止。
- 亮哥授权合并并推送 `main`；本次交付不包含部署，生产界面仍待后续发布。验证证据随交付保存在主目录 `tmp/invoice-copy-feedback/`。

## 2026-11-11 项目雷达自动补救与主线全局部署（已完成）

- `main` 已合入并推送 `954e3ced023ad84f3773617adb9e256b8b2fc90f`。候选保留生产 `53c01bdc` 的提交历史，并包含主线已有的预售出库核算优化。
- 统一发布编号 `a4db54bf981540549b079d3578e60cc6`。办公室和北京后端、两处色块路由及五个云端静态目标完成验收。共享库保持 `259_outbound_link_proof`，出库轮询已恢复并核验。
- 两地运行身份均已配置项目雷达专用新加坡 SSH 通道。实际读取 Cleanly 和 Explee 时，两地均命中补抓并取得正文。模拟模型读取超时验证只重试一次。
- 首次激活在新加坡服务器访问本机公网地址时遇到 TLS 连接重置。验证同域名本地 HTTPS 后，临时调整该服务器本机解析，以原发布编号续跑。成功后已按原摘要恢复解析，并复核两个公网入口和色块健康。
- 96 项定向回归和 26/26 项必需生产检查通过，公网主站均加载 `/assets/main-DQvqzJBB.js`。部署与验收证据在 `.deploy_state/radar-auto-20261111/`。

## 2026-11-11 预售出库自动核算与业务指纹（Codex，Git 交付，未发布）

- 已补齐请求内去重、指纹精简、自动核算、单按钮提交和具体失败提示，并包含此前「待提交检验」显示修复。工作区 `D:/MyProgram/commission-system-codex-outbound-proof-release`。亮哥最新指令为「先合并推送不部署」：本次仅向 `main` 合并并推送 `origin`，不执行生产发布、迁移或 Stephanie 新提交；生产耗时验收留待后续发布。
- 每次核算或首次提交内复用一次主订单详情和一次已完整核验的回款索引，运费单共用本次索引。请求之间重新取证，原有两轮完整出库列表、关联单实时详情、防重复出库、回款、运费、库存、权限及最终事务复查保留。
- 用产品、金额、汇率、资金、出库、运费与发货资料七组业务摘要替代原始远端大对象/所有数据库列；观察时间、重试次数等不再触发过期。保留回款曾经生效、迟到发送结果等资金事实。新增可选 `quote_facts` 用于显示变化类别，不能代替服务端重算；已保存旧请求仍按原格式精确重放。
- 数量、运费、末批确认和条款改变后 600ms 自动核算，串行请求、忽略旧响应。主按钮仅「生成本批结算单」；无有效报价时先重算并要求确认新金额。明确失败保留数量并重新核算；不确定结果继续冻结原编号/原内容，禁止自动重提。
- MySQL 回归发现并修复 V2 原请求重放的旧资金关联缺口：已关联回款若移到其他订单、客户或币种，或引用缺失，返回 409；不以余额已消耗、后续付款或已取消后的用途纠正阻断合法回执。新增三项资金归属回归，修复后 106 项财务核心用例通过。
- 验证：隔离 SQLite 相关回归 495 通过、3 跳过；前端相关单元测试 35 项通过，构建与约定检查通过。新增浏览器桌面/手机 10 个场景通过；旧赊销、预付款、库存、数量、取消/撤销、提交恢复与确认冲突分支适配后通过。独立审查及修订复核无遗留阻塞。
- 独占回环 MySQL 8.0.46：92 个相关用例分批通过（35+20+11+12+13+1 个独立场景），回款关联修复后 6 个关键原请求场景再次通过。包含并发创建单一批次、原请求恢复、授权撤回、历史出库数量/关联及末批定金唯一占用。夹具补齐当前业务的合成表/字段及办理权初始化，适配一次回款索引与快照参数；请求明确声明实际手续费及末批标记，保留原有金额、分配、唯一性断言，核算的商业 DML 检查仅排除两种精确的授权锁更新。此夹具不作为完整生产迁移链证明。
- 本地证据保存在 `tmp/quote-validation-20261111/` 与 `tmp/browser-autoquote/`。合成 MySQL 数据目录的批量清理被工具执行策略拦截，暂保留在 `tmp/mysql-quote-facts-20261111*`，未尝试绕过拦截。
- 基线限制：`test_presale_migration` 仍把 Alembic head 写死为 180，而本分支原有 head 为 259，此项未纳入通过数字；旧 `shipmentConfirmation.browser.mjs` 完整流程依赖当前界面不存在的「确认实际出库」按钮，保留原断言并记录超时，自动核算涉及的 conflict 分支通过。未进行持续生产影子比对或新的 Stephanie 生产提交，也不把本地结果当作生产耗时。

## 2026-11-11 预售出库核算、提交与执行按单核验（Codex，已生产部署）

- Stephanie 赊销订单核算会扫描约 880 张小满出库详情。原实现逐张建立连接，实测 12 张耗时 3.89 秒，按相同并发估算，单详情扫描约 285 秒，另需分页复核、回款和库存检查。北京网关和前端请求时限均为 300 秒。
- `codex/shipment-quote-timeout` 的报价、创建结算、后台排队和发送前核验统一读取两轮小满有效列表摘要，按明细订单 ID 匹配，包括跨客户关联。已有证明须匹配当前有效列表的 ID、版本、状态和总量；本单关联与少量缺证记录实时读详情。超过 16 条缺证、列表在变或版本秒尚未结束时暂缓，不转回全量详情扫描。
- 迁移 `259_outbound_link_proof` 新增 `ark_outbound_link_proofs`。镜像写入器只有在小满列表响应的 `now` 晚于记录更新时间后才发起详情 GET，且详情时间、版本、状态、明细 ID、订单关联和总量均校验通过才保存证明。旧镜像时间不能充当证明。证据按小满 API 地址与应用 ID 隔离，与镜像在同一事务写入。该方案依赖小满的服务端时钟及更新版本语义，仍无法让方舟与小满手工操作共享原子事务。
- 正式提交仍独立重新取证并核对报价哈希、订单锁和原提交标识。后台保留冻结载荷、同编号查重、发送账本和结果不明禁止自动重发；仅在本轮尚未发出请求且原租约仍有效时允许等镜像证据。部署顺序和历史覆盖要求见 [出库镜像专项更新](../deploy/okki-sync.md)。
- 先在办公室和北京发布迁移 `259_outbound_link_proof`，再发布并启用镜像证明写入。自 2026-10-09 起回填并通过两轮小满实时列表核对，963 张有效出库全部匹配证明。随后两地启用应用 `53c01bdc`，统一发布完成于 14:54（UTC+8），公网 `/health` 返回数据库已连接。
- Stephanie 发票 1031 旧路径读约 880 张详情，用时约 203 秒。新版本实测核算和提交共用的实时取证及 15 行库存读取共 20.36 秒，只读 1 张出库详情。用第 2 批原参数调用生产版本路由，原样重放 0.41 秒返回原批次，变更原请求或另开批次均返回 409。首批原编号查重 0.78 秒命中。探测的授权锁事务已回滚，结算、出库任务、回款记录的身份未变；成功新建的端到端耗时待真实下一次提交测量。
- 第 2 批由用户于切换前创建，任务 11 在 14:51:19 被领取。14:52:32 办公室应用关闭时取消了 `receipt_delivery`，留下到 15:21:19 的发送租约。现场核验无发送凭证、无远端出库编号，小满按原号查无单据。用新版本对原任务跑发送前只读核验，14.19 秒且冻结载荷摘要一致。
- 用户授权立即恢复第 2 批。确认旧进程已终止后，在生产执行器互斥锁和原任务行锁下复核未发送证据，并将原任务 11 和原编号 `2026.Stephanie赊销1001-02` 于 15:04:25 重新排队，恢复审计为结算事件 50。由现有后台执行器发送，唯一发送凭证 735 成功。15:05:14 方舟回读校验通过，排队至核验 49 秒，发送凭证至核验 9 秒。15:06:02 镜像同步完成，距排队 97 秒。小满当天 39 张有效出库单中，同编号仅 ID `105922784583162` 一张，明细 15 行 105 件，与冻结载荷一致。结算详情的出库状态为「待提交检验」，结算列表仍显示「出库待同步」。
- 批次列表和详情摘要的显示修复已在本地验证，待生产发布。结算状态为 `outbound_pending`、出库任务为 `pending_remote` 且已有小满单据 ID 时显示「待提交检验」。用 Stephanie 第 2 批的生产状态快照在 1440、390 和 320 像素宽度验证，列表与详情显示一致。对照的发送中批次仍显示「出库待同步」。32 项相关测试与前端构建通过。
- 验证：191 项后端回归、33 项镜像写入测试、10 项专项发布测试通过（1 项跳过）；真实 GET 响应通过 Stephanie 原出库关联证明校验。SQLite 隔离迁移可升降级，MySQL 离线 SQL 与单一 Alembic head 已核验。MySQL 集成用例仅收集，未连接独占 MySQL 执行。

## 2026-11-11 全局生产发布 dc7e4bc4（已完成）

- 本轮从远端 `main` 固定 `dc7e4bc4f287665df19b0f8db57364be5a9eed5e`，发布 ID `d6cf967166ef430181806cb181a0b715`。包含办公室静态扫描优化、客户跟进手动成交状态、项目雷达 AI 预设名修复和登录页动效。
- 办公室和北京后端、两处色块路由及五个云端静态目标已发布。共享库从 `257_project_radar` 迁移到 `258_followup_deal_override`，读回新增的可空 `deal_override_status`。出库轮询已恢复并核验，临时入口限制均已撤回。
- 生产必需检查 26/26 通过，两个公网主站和办公室内网均加载 `/assets/main-DY6RlZPm.js`。两个公网色块健康检查均返回 200。候选定向后端及部署测试 10 项、登录页前端测试 15 项通过。
- 办公室静态阶段首次准备 167.4 秒，正式激活时复用暂存并复核约 3.0 秒。初次预检遇到腾讯 npm 镜像 504，以单次进程的官方 npm 源完成同版本锁文件构建后，统一预检和正式激活均通过。证据在本机 `.deploy_state/global-release-dc7e4bc4-20261111/`。

## 2026-11-11 全局生产发布（已完成）

- `main` 已合并并推送 `9bbb6698735ee5d7cd5542e9ab25bf509909bc64`。发布 ID `637384c31168411ebbb44b4d3fc8bdc5`。项目雷达追踪页保留完整 URL，以 `(target_id,url_hash)` 去重。两类发票回款待核对情形改为显示「—」。
- 隔离 MySQL 8.0 以生产形态依赖表验证 `256 → 257`。旧迁移复现 MySQL 1071，修复后核实 14 张表、种子、1024 字符 URL 和去重。164 项定向后端测试通过。
- 办公室和北京后端、两处色块路由和五个云端静态目标通过受管发布。生产库实测为 `257_project_radar`，14 张雷达表和唯一键已读回。出库轮询已核验并运行，邮件 Worker 沿用停用配置。
- 首次切换在北京 Uvicorn 等待 ASGI 后台任务时超时，发生于 DDL 前。恢复旧版所有 writer 和入口并归档原回执后，用同一候选和发布 ID 接续。最终切换只临时拦截办公室的图片和展会接口，普通内网 HTTPS 在准备期间持续代理。切换后两公网 Nginx 和办公室 Caddy 回到原摘要，临时防火墙规则已移除。
- 必需健康检查 26/26 通过，两个公网主站和办公室内网均加载同一前端制品，两个公网雷达 API 对匿名请求返回预期的 403。雷达钉钉侧车未安装，调度和两个 AI preset 保持关闭。发布与验证证据存放在本机 `.deploy_state/global-release-9bbb6698-20261111/`。
- 切换后私海队列继续处理。首次切换停机前发起的 3 笔文本调用已由 Worker 按租约超时标记为待核对，保留原始记录。

## 2026-11-11 客户跟进可手动修改成交情况（待部署）

- 客户详情的「成交情况」增加「修改」。有权人员可设置已成交、未成交、待核实或恢复自动判定，须填写原因。详情、列表、筛选和统计采用同一判定，保留原订单和历史档案。
- 增量迁移为 `258_followup_deal_override`。随正式发布执行。已完成后端回归、前端构建与本地抽屉验收。

## 2026-11-11 项目雷达一期（Kimi，本地候选，未部署）

- 工作区 `D:/MyProgram/commission-system-kimi-project-radar`，分支 `kimi/project-radar`。按 [一期设计](requirements/2026-11-10-project-radar/README.md) 实现 Web/钉钉统一收录、个人订阅隔离、GitHub/网站读取、AI 解读与字段锁、两层分级、扫描健康、每日早报、签名只读详情及 Stream 侧车。二期 agent 兜底、Star、MCP 和速递联动未做。
- 迁移 `257_project_radar` 为单 head，实际表名 `ark_project_radar_*`，笔记字段 `remark`；只在隔离 SQLite 实测建表、字典/AI preset 种子与降级顺序，未连接共享库、未执行生产迁移。两个 AI preset 默认关闭，调度默认 `PROJECT_RADAR_ENABLED=false`。
- 验证：39 项后端测试（含原子领取、发送中断不自动重放与迁移 DDL）、3 项前端防回归、2 项侧车测试、6 项检查器自测、前端生产构建及约定检查通过。真实浏览器连接隔离 API 验证收录原位完成、字段锁、状态/关注级别、关闭清未读与免登录只读详情；手机布局以实际 DOM 尺寸复核无横向溢出。
- 尚未验证真实钉钉收发、GitHub/X 网络与代理、20 条 X/公众号样本、生产 MySQL 迁移和定时任务实跑。部署前须完成这些验收，再配置机器人凭据、独立机器 token、签名密钥并开启调度。Git 提交、合并、推送和部署未执行。

## 2026-11-10 订单发票列表列宽、数量与回款（待部署）

- 订单发票列表的发票号、客户、型号/数量、订单金额、应付合计、已回款和订单/小满状态按当前页内容计算列宽。长发票号可换行，长客户名悬停可看全名。正式来源和对比状态从列表和列设置移除，旧偏好会自动过滤。
- 列表按当前有效明细汇总型号行数和总件数，包含配件、排除预售归档行。已回款显示原币财务生效金额，沿用回款权限和可见范围。小满回款取近期完整快照；方舟原生订单取累计核销；扣除已生效退款，不含独立运费。无可确认金额时显示「—」。
- 前后端一同交付，无需数据库迁移。46 项后端回归、11 项前端测试及前端构建通过，浏览器用合成数据验证 1920、1440、1366 和 390px 宽度。

## 2026-11-10 12:45 全局生产发布（已完成）

- 拉取 `origin/main` `8c62da215e656c80089fc23852ce6a3182e48086`。部署 `472c504a3c9b2f5bc6f32034ba06a47171f9a0fc`，合入原线上两项发票修复，覆盖删除预览使用已捕获版本及订单列表隐藏已关闭发票。发布 ID `93f2f8ef48ac4ace87b624f023a4b16a`。
- 办公室与北京后端、色块路由及五个登记静态站通过统一入口发布。出库轮询器制品和原有运行调度均已核验。北京邮件 Worker 制品已核验，沿用原停用状态。共享数据库从 `250_client_desk` 升到 `255_followup_collaboration`，五步迁移与 writer 恢复均完成。发布和迁移回执为办公室安装目录下 `.deploy_state/publish-success.json`、`publish-current.json` 和 `schema-writers.json`。
- 切换前封闭图片相关请求，复核办公室、北京后端线程和共享队列。没有运行中的图片任务，保留 7 月展会历史记录原状态。切换后移除临时访问限制，办公室直连和 HTTPS 恢复，云端 Nginx 配置摘要回到原值。
- 独立生产健康检查 26/26 通过，`.cloud`、`.work` 和办公室内网入口均返回候选前端版本，两公网色块健康检查均为 HTTP 200。制品留存清理按部署器默认策略登记为待维护。

## 2026-11-10 业务员私海助理开放（已生产启用）

- 办公室与北京发布 `4292fb45f3e88ddb3816ea6028041367d038a43a`，发布 ID `b28872b1023a4d2c9e0d9421cc8aad68`，数据库保持 `256_alibaba_feed_pilot`。包含「全部客户」分页提速和列表、详情独立加载。26 项生产必需检查通过，两个公网入口和办公室内网入口均返回对应版本。
- 两端确认当前 37 个有效 `salesperson` 账号均有私海读写权限，按本人小满归属读取。31 个已绑定，6 个仍需绑定。两名业务员返回各自的客户列表，名单外账号被拒绝。
- 办公室调度器单活。手动及工作日 06:30 例行分析使用专用 `client_desk_daily` 的 DeepSeek `deepseek-flash`，例行上限每人每天 40 条。合成调用及队列执行周期已验证，首个例行批次计划于 11 月 11 日 06:30 触发。钉钉早报开关为关闭，调度任务未注册且持久暂停。

## 2026-11-09 北京库存色块图 Wrangler 内存泄漏修复（已专项发布）

- 北京 `ark-colorwork` 于 16:08:40 从 `538369e0` 升级到 `9abd8c2d953b785991fc9f9316d2c640c4993e81`，Wrangler 4.92.0 → 4.100.0。专项使用 Git bundle，只切换工作台 unit。主后端仍为 `538369e0`、PID 3423433。D1/R2 已停机备份，迁移摘要一致，未执行生产迁移。
- 补丁关闭新版 Miniflare 本地 R2 直读入口，真实 Worker 回归覆盖直读和两种路径绕过。隔离持久存储验证新旧运行时均能读取同一份 D1/R2，升级前分片能在新版完成。21 项发布回归、13 项工作台回归、构建及约定检查通过。
- 在 `.cloud` 已登录页面实际下载并打开 `Tape Hair-Super Double Drawn.jpg`，645,729 字节，1000 × 1027。16:10:31–16:12:31 连续采样，期间刷新图库 6 次，服务日志确认 JPG 138 次返回 200，其他 JPG 状态、OOM 和 `Network.dataReceived` 调试事件均为 0。入口进程 RSS 从约 66 MiB 升至约 75 MiB，最后约半分钟稳定。采样记录在本任务工作区 `.deploy_state/colorwork-production-memory-20261109.log`。
- 本轮将修复纳入主线，供下次全量发布使用。北京工作台继续运行上述专项发布版本。

## 2026-11-09 客户跟进总览与接力协作（Codex，Git 交付，待部署）

- 亮哥确认全部 10 项口径，已写入[定稿与 28 项验收场景](requirements/2026-11-09-domestic-followup-collaboration.md)。P1/P2 实现在 `D:/MyProgram/commission-system-codex-followup-collaboration` 的 `codex/domestic-followup-collaboration`。
- 客户总览按客户去重，区分正式成交、仅样单成交、未成交和待核实。接手、交接及开发待办承接按客户范围和责任版本处理。客户归属、提成、维护及异常各按独立责任处理。前任可以更正授权历史，现任从新跟进或待办调整当前安排。
- 权限与状态机经独立审查和复审。内贸跟进后端回归 212 项通过，后续跟进责任、成交和任务专项复验 50 项通过。自建回环 MySQL 8.0.46 验证迁移及 5 项测试，包括并发接手和旧窗口等待后重新检查责任。前端回归 38 项、构建与 UI 约定通过。桌面和 390 像素手机用模拟接口通过客户筛选、受限联系方式和接受交接验收。复现脚本、请求记录和截图在 `tmp/browser-harness/`。
- 迁移为单头 `255_followup_collaboration`，生产启用前需配置试点地区、人员和协调员并核对存量初始化预览。亮哥授权本批提交、合并 main 和推送 origin。部署状态以独立发布记录为准。

## 2026-11-09 AI 动态模型与提供商/预设参数维护（Codex，Git 交付，未部署）

- 本批同时交付动态生图目录和运行参数维护：普通/流式/Agent/图片调用读取管理端配置；型号、供应商、提示词、端点、认证、超时、重试、图片选项与受控工作流参数可维护。去掉 ACCIO 固定 IP、型号门槛和启动时覆写管理员提示词。
- 新请求使用当前配置；图片任务保持原预设身份与配置指纹校验，知识库同一任务使用冻结配置。新增迁移 `254_ai_provider_runtime`，只完成隔离 SQLite / MySQL 离线 SQL 验证，未执行生产迁移。
- 最终扩展后端回归 745 项通过，2 项 main 既有基线失败；前端回归、构建、独立审查与实际页面模拟 API 的保存/重开及窄屏验收通过。完整证据与此前基线问题见交付报告。
- 2026-11-09 亮哥授权提交、合并并推送，Git 交付结果以仓库记录为准；本轮不部署、不改生产配置、不调用外部付费模型。部署前必须排空 Studio、客户图片、展会试戴与美颜的待执行/运行中任务，避免迁移影响旧任务指纹。
- 交付报告：[参数维护](reports/2026-11-09-ai-admin-settings.md)、[动态目录与统一配置](reports/2026-11-09-ai-runtime-configuration.md)。

## 2026-11-09 GPT Image 2.6 Sunburst C 生图目录支持（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-gpt-image-26`，分支 `codex/gpt-image-26-catalog`。修复已将 `design_image_generation_GPT_image_25` 配为 `gpt-image-2.6-sunburst-c`、但工作台目录和请求 schema 不接受新 ID 的问题。新增「GPT Image 2.6 Sunburst C」，按 preset 名与精确 model 联合匹配；2.5/2.6 共用原配置槽，仅当前版本可用，旧任务和确认消息仍可识别，不静默换型号。
- 默认 GPT Image 2、其他模型和供应商 HTTPS/精确域名/协议/API key 校验保留。现有前端使用服务端目录，不需前端源码修改；不新增迁移、不改生产配置、不触发付费请求。配置前序已在生产，此次代码需发布后才能让工作台使用 2.6。
- 新增回归在修改前复现目录拒绝和 schema 拒绝（3 failed），修改后 219 项相关后端测试通过；数据库只用 SQLite，环境指向本地端口 1 哨兵。独立契约审查通过，增量约定及差异检查通过。42 项前端相关回归通过（初次因干净工作区缺少依赖及 `dist` 目录失败，补齐环境后仅重跑失败项通过；未改前端源码）。`git_sweep --no-fetch` 为本地快照。
- 用户先前后台模型测试日志 26930（2026-11-09 09:23）记录上游成功返回 b64_json；这不是本次修复后的工作台实际生成/编辑、解码或视觉验收。亮哥已授权本批提交、合并 main 并推送 origin；生产部署另行授权。本轮未回写任何旧失败任务。

## 2026-11-06 订单发票指定列布局（Codex，带横线版，未部署）

- 最终选择：用户确认采用带横线版并授权合并、推送。恢复订单行间 `1px solid var(--border-hover)` 分隔线，贯通固定列；竖向列线、表头分隔和已确认列布局保留。不部署。无横线图仅保留在 `invoice-list-no-row-lines-20261106/` 作试版对照。
- 继续使用 `D:/MyProgram/commission-system-codex-invoice-list-density` / `codex/invoice-list-density`。按用户最新方案取消四组双行：发票号与类型/括号日期合并、号码后可复制；客户独立；明细改“型号/数量”；GMV、应付、已回款独立；业务/小满状态上下合并。来源与对比默认隐藏，创建人/时间保留本轮前默认隐藏、90/130px 及已有偏好。删除旧类型/日期/同步独立列及四组配对样式和元数据。
- 回款颜色按分币比较，等额主文字色/400、超额黄色/700、少额红色/700、缺失待核验；新增纯展示 helper 与边界测试，覆盖浮点 0.1+0.2、半分 1.005 和负值显示一致性。已回款暂不开放后端排序，型号按既有 item_count 排序，GMV 按 order_amount。复制复用共享 copyText，成功/失败均反馈且不打开详情、不改变路由。
- 本轮仅 UI 预览：真实列表 API 尚无 total_quantity / received_amount。截图与 fixture 全部为模拟数据，含配件明细3行、累计9件和回款三种颜色/未知示例；未把 internal_received 或未核验回款当作财务事实，未修改后端或数据库。后续接入需明确预售归档明细口径、有效回款/退款/独立运费与回款权限，批量投影避免 N+1。
- 27项相关 Node/金额渲染/偏好检查、前端构建、增量约定与独立风险审查通过；浏览器验证列布局、复制成功/失败、金额颜色/字重、未知不造0、排序及列设置/旧偏好。1920 client/scroll=1436/1436，1366=1066/1338，1440=1140/1338，按指定列保留横滚。预览与日志 `C:/Users/windb/.codex/visualizations/2026/11/04/01a1a59e-8001-79c3-9f3a-e4c57b29dbd1/invoice-list-requested-layout-20261106/`。本轮交付范围为提交、合并 main 及推送 origin/main；不部署，未访问真实业务接口或写业务数据。

## 2026-11-06 普通订单保存明细身份修复（Codex，Git 交付，待发布）

- 工作区 `D:/MyProgram/commission-system-codex-invoice-line-identity`，分支 `codex/invoice-line-identity`。普通订单保存复用已有明细 ID，过期/外单 ID 拒绝保存，实际删行才记录待删除小满行号，复制行不复用远端身份。
- 修复了“全删重建改变 ID → 旧 ID 再次提交被当成新增 → 原行号丢失”的可复现缺陷。Wasan 1751 生产当次具体页面操作无法从现存记录完整还原；该单之前的数据恢复与本轮代码修复分开记录。
- 同步预检显示基础字段和映射的具体原因；同 SKU 缺独立小满行号时明确指出行号和恢复/分次新增处理方式。无前端业务源码改动，无迁移，本轮无生产写入。
- 相关回归 221 passed / 3 skipped；增量补齐后，明细身份专门测试 15 passed，推单回归 52 项通过。前端保存/同步原 112 项通过，新增错误展示后所在文件 12 passed（共覆盖 113 项）。独立审查及增量复审无阻断问题。约定检查、差异检查通过，Git 巡检为 `--no-fetch` 本地快照。
- 亮哥已授权本修复提交、合并回 main 并推送 origin；生产部署另行授权，无迁移。详见[修复报告](reports/2026-11-06-invoice-line-identity.md)。

## 2026-11-06 Wasan Rashid1113 明细行号恢复（Codex，生产数据修复完成）

亮哥确认同型号两行须保留不同价格并授权修复。订单1751原两行行号脱离、被记入待删除列表，触发同SKU新增行保护；已按小满实时原单恢复11463→105910877660642、11464→105910877660833，并清除对应待删标记，保留50×1.40与50×1.38。经预演及独立审查后原子提交，审计b8497138-1d7a-5aa7-a9c4-d6e692eb7a65。

生产原订单105910877642700已由既有执行器同步成功，包含新增200×2.03=406.00明细；资金汇总无拦截，待收406.00美元。原回款432.10美元完整字段与出库任务1261均保持不变，未办理新回款或后续出库发送。生产代码仍538369e0，未部署/迁移；永久代码未修改，行号脱离的具体操作根因及报错文案尚未修复。证据与回滚边界见[恢复报告](reports/2026-11-06-wasan-1751-line-binding-recovery.md)，归档`.deploy_state/wasan-1751-repair-20261106/`。

## 2026-11-06 销量备货单产品库存同步（Codex，Git 交付，待发布）

- 工作区 `D:/MyProgram/commission-system-codex-stock-product-sync`，分支 `codex/stock-product-sync`。列表最右新增「库存同步」，有 `stock:write` 的用户可操作；每行独立加载并防重复点击。成功后刷新库存、建议备货量、状态和汇总；失败保留原库存，刷新失败与同步失败分开提示。
- 接口 `POST /api/stock/overview/{product_id}/sync-inventory` 使用现有小满 `product` scope 和 inventory-list 按 SKU 拉取，完整验证后限定该产品写镜像并保存前后审计。新增迁移 `253_inventory_sync_audit`，未执行生产迁移。只读镜像规则按本任务增加受审计窄例外，详见 CLAUDE.md / API / 数据库参考。
- 验证：后端库存同步31项、既有库存/排序29项通过；前端交互逻辑4项通过，前端构建通过（既有大包/混合导入告警）；独立审查发现并修复本地产品ID字符串比较和模型汇总注册问题。实际小满只读拉取1个SKU/1个仓库通过新校验，生产数据库写入0次。
- 验证边界：SQLite测试模拟拉取期间并发变更，不等同真实MySQL锁竞争；未验证外部定时镜像writer在晚到旧批次时的覆盖行为，上线前须核对该writer及调度。后台原有自动同步继续运行；当前方案只保证本接口不覆盖已检测到的更新，不声明跨writer互斥。
- 本地浏览器模拟API验收通过：成功后库存2→25且紧缺→充足；失败保留原值、按钮恢复可重试；桌面与768px宽操作列可见。约定检查与Alembic单head检查通过。Git巡检为--no-fetch本地快照，其他工作区既有改动未处理。
- 亮哥已授权合并推送，本次按授权提交至 main 并推送 origin；不部署、不执行生产迁移。生产完整点击与写入验收待明确发布授权及迁移后进行。

## 2026-11-06 客户素材门户批量 ZIP（Codex，Git 交付）

- 分支 `codex/media-zip-tags`。勾选或按筛选结果全选后，一次下载一个 ZIP。目录按 Product type → Textures type → Color names 取标签值；缺层跳过，无三类标签的原件在根目录，多值进入每个对应组合。保留原件内容，同目录重名自动编号。单文件下载入口不变。
- 打包前后验证客户授权、会话与发布状态；存储读取或原件校验失败不返回残缺 ZIP。无数据库迁移。接口见 [API 参考](api-reference.md) 的客户拍摄素材门户章节。
- 验证：49 项后端测试（含实际生成并解包的 ZIP 和标签回归）、10 项前端下载测试、Chrome 本地模拟 API 的勾选/筛选全选/重试流程、前端构建通过。本次按亮哥授权合并、推送；生产发布另行执行。

## 2026-11-05 出库回款进度校验修复（Codex，已生产部署）

修复提交538369e0从实际生产4fbc6cf9建立，并作为祖先经2dbb7b33整合回main、推送origin；本次定向生产发布仅含本修复，未部署main未上线的阿里Feed P1/P2、迁移251/252及批量标签功能。办公室受管deploy.bat完成office-and-cloud，release ID `6ddb23e5de634e1182460dfbe8bb7b11`，准备140.77秒／发布194.78秒，均退出0，最终succeeded。

26项必需后检通过；两地实际HEAD及三个源码摘要均为候选538369e0，安装后校验合成检查通过。schema保持唯一250_client_desk，无迁移；Scheduler办公室单活，出库回执verified/confirmed且timer active/enabled，邮件及旧新加坡同步维持原停用。

标准打印路径只读复验94089／发票1675仍为#62四件、#60五件、色板一个，共3行10件，可打印；验货draft、edit_version=1，整单补验要求保留。没有再次补货、提交验货或修改业务数据。144项隔离回归、严格约定和独立审查通过；原主目录131个改动文件与交接正文保留。恢复材料及发布证据归档主目录`.deploy_state/outbound-receipt-release-20261105/`。详见[发布报告](reports/2026-11-05-outbound-payment-guard-release.md)。此前本地未部署状态以本条为准。

## 2026-11-05 罗馨瑜浅色库存1108出库恢复与校验修复（Codex）

亮哥授权的单据恢复已在生产完成：发票1675／出库镜像94089／小满出库105908095256766，沿原发送事实逐行补齐#62发帘4件与#60发帘5件，连同色板1个共3行10件，商品475.83美元。原任务及两次补齐事实均已FINISH，标准打印路径和实时原单一致；单张已核验版本已允许先打印，验货仍draft、edit_version=1，整单补验要求保留。未重建出库、未提交验货、未修改原不可变账本。

原失败为全订单比较包含供应商派生回款/关联进度；后来新增80美元回款1688及其附件又使本地完整绑定变化。单据维护以固定目标与完整哈希证明新增回款/附件是唯一差异，原权限、库存锁、nonce、每次仅新增一行及完成回读保护保留。维护审计已写入；恢复材料在独立worktree的`tmp/recovery-94089/`。

永久修复在`D:/MyProgram/commission-system-codex-outbound-receipt-validation`，分支`codex/outbound-receipt-hotfix`（固定生产基点4fbc6cf9），已获提交、合并main、推送及定向生产发布授权；发布结果以之后回执为准。预览版本、发送前双读与补齐统一比较：排除六个供应商回款汇总字段，仅可信正整数status时排除状态展示名/关联进度；真实状态、商业内容、未知字段及本地回款绑定继续严格检查。新增用例原实现409、修复后通过；最终144项隔离回归、严格约定和diff检查通过，独立复审无剩余阻断。Git巡检为`--no-fetch`本地快照，未改主目录其他成果。详见[恢复与修复记录](reports/2026-11-05-outbound-94089-receipt-progress.md)。

## 2026-11-05 素材上传批量创建文件夹标签（Codex，Git 交付）

分支 `codex/batch-folder-tags`，基于 `558eb622`。同时拖入多个文件夹，系统在一个弹窗列出去重后的缺失标签，默认选择一次维度即可批量创建。混合维度可在同一弹窗分别指定。已匹配文件夹沿用原标签，各文件夹分别进入上传清单。接口继续使用现有的单标签创建接口。相关行为见[客户素材门户需求](requirements/2026-08-13-customer-media-portal.md)。

36 项前端回归、生产构建及增量约定检查通过。Chrome 使用本地模拟 API 和目录 drop 事件验证了共用维度、分别指定、取消、已有标签跳过弹窗及文件与标签的对应关系。浏览器验收材料在主工作区 `tmp/batch-folder-ui/`。

## 2026-11-05 阿里 Feed P2（Codex，Git 交付，保持关闭）

工作区 `D:/MyProgram/commission-system-codex-alibaba-feed-p2` / `codex/alibaba-feed-p2`，基点 `3d05c413`。按亮哥选择同时实现当前v1人工关联/查阅/显式重分析，以及v1.1稳定消息接入与规则资格闸门；252新增个人关联与规范消息，来源映射/能力、item覆盖、手动选择均持久化。manual_only闭包阻止例行/早报/自动派生，撤销/转出/撤回后旧正文与证据失效。私海助理、业务资料及自动开关默认关闭，无新增自动消费任务。

Git交付前后端联合309通过，已知旧发票race fixture缺表1项排除；前端24项相关检查及build通过，先前本地fixture浏览器关键流程/390px复验通过。隔离MySQL252保留既有来源、重复核验、autoincrement漂移拒绝、真实HTTP鉴权、4同键并发关联1行、大整数客户ID、tombstone旧依赖及旧RR快照失效通过。实际镜像范围与浏览器网络未冒称在该MySQL/fixture中验收，边界和基线告警见[完整实现记录](requirements/2026-11-05-alibaba-feed-integration/p2-implementation.md)。

亮哥已明确授权本批提交、合并 main 并推送 origin/main；交付仅包含本次 P2 代码与相关文档，主目录其他未提交修改保留。私海助理、业务资料及自动能力继续默认关闭。本次不部署、不执行生产迁移，不调用业务模型或外发、不发行生产凭据。真实Accio v1.1能力仍需核验，生产授权/自动能力另行放行。

## 2026-11-05 客户素材文件夹新标签创建（Codex，已部署）

- 已合并推送并通过统一入口发布 `4fbc6cf9671664e436b44032cbbd7d873e046b66`，发布 ID `10505eb596924ea68cf9b0b121b70e36`，最终 succeeded。办公室/北京实际版本、修复源码以及两个主站首页/功能脚本摘要均匹配固定候选；26 项必需后检通过。
- 新文件夹标签确认框支持选择客户维度，修复多个维度时创建失败；保留已锁定标签，取消不创建。33 项回归、构建、严格检查及本地模拟数据浏览器验收通过。生产浏览器无登录态，仅验证登录页可达，未进行业务写入或登录后的点击验收。
- schema 保持 `250_client_desk`，无迁移，Scheduler 办公室单活、出库回执 verified/confirmed。发布期间另一任务合入的阿里 Feed P1 `3d05c413` 未部署，本次没有执行迁移251。任务 worktree/本地分支已清理，证据已归档，缓存清理受工具策略拦截而保留。详见[发布报告](reports/2026-11-05-folder-tag-create-release.md)，证据 `.deploy_state/folder-tag-create-20261105/`。下方此前本地实现状态以本条为准。

## 2026-11-05 阿里 Feed P1 接收层（Codex，Git 交付，默认关闭）

工作区 `D:/MyProgram/commission-system-codex-alibaba-feed-p1`，分支 `codex/alibaba-feed-p1`，基于 `6cacc6fa`。当前 JSON 原文上传、来源专用凭据、语义幂等、耐久后台队列和安全分页回执已实现；新增冻结迁移251（三表，接250）。接收与 worker 独立默认关闭，私海助理关闭配置保留，未接入客户投影、CRM、AI 或消息发送。

隔离 MySQL8.4 实测半完成 DDL 恢复及漂移拒绝、6并发同键仅1批次、5新键按名额2接收/3退避、大小写/尾空格ID与微秒版本、等锁过期拒写及同批恢复通过。真实附件仅在隔离库经 HTTP/worker/GET/重放验证：49记录、1520消息、30日期精度不确定，业务关联与AI资格均0。来源/时间/租约与接口独立审查已修复复核。共享发票旧并发测试缺 `ark_commerce_transition_policy`，基点service代码同样复现，未扩大修改。详见[实现与验收](requirements/2026-11-05-alibaba-feed-integration/implementation.md)。

亮哥已明确授权本批提交、合并 main 与推送 origin/main；交付仅含 P1 接收层及对应设计/验收文档，主目录其他未提交修改保留。私海助理、feed 接收与 worker 默认关闭；本次不部署、不执行生产迁移、不发行生产凭据，未连接生产数据库，Accio 定时任务实推未执行。

## 2026-11-05 客户素材文件夹新标签创建（Codex，本地修复，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-folder-tag-create`，分支 `codex/folder-tag-create`，基于 main `6cacc6fa`。修复设计管理上传客户拍摄素材时，拖入新文件夹、确认创建标签后提示“未找到可用的客户标签维度”的问题。
- 原因：前端将创建目标限定为 `customer_general` 或唯一非托管维度；配置 Product type / Textures type / Color names 等多个维度时无法创建。确认框现在展示可写客户维度，选定后按该维度调用原创建接口；单一维度或既有通用维度保留默认选择，多个维度无明确默认时先选择再创建。隐藏/系统托管维度不提供创建；完全没有可写维度时在弹出创建确认前提示配置问题。
- 文件夹选择与拖拽共用修复，子目录不参与标签匹配、取消不创建、锁定标签保留等既有行为不变。无 API、数据库或生产数据变更。
- 33 项 Node 回归通过（`node --test tests/customerMediaFolderCreation.test.mjs tests/customerMediaFolderTags.test.mjs tests/customerMediaFolderUpload.test.mjs tests/customerMediaTagSelection.test.mjs`）；新增用例修改前失败、修改后通过，增量约定检查与 `git diff --check` 通过。`npm run build` 通过（32s，仅已有大包/混合导入警告），Git 巡检为 `--no-fetch` 本地快照。
- Chrome Computer Use 本地 fixture 交互通过：未选维度阻止创建；选 Color names 后唯一创建请求 `dimension_id=3` 且文件清单保留锁定标签；取消无新增请求/清单；已有标签匹配保留锁定标签且不请求创建。证据与复验 harness 在 `tmp/folder-tag-browser/`，服务已停止。浏览器使用构造 File + webkitRelativePath 进入真实 `onFolderSelected`，未操作系统文件夹选择器或真实拖放；拖拽入口由 Node 回归覆盖。用户已授权本次提交、合并 main、推送与部署；实际发布结果以发布记录为准。

## 2026-11-05 阿里询盘与 TM 推送接口（Codex，设计稿）

依据Accio Work提供的本地v1样例与对接建议完成[总体设计](requirements/2026-11-05-alibaba-feed-integration/design.md)和[接口契约](requirements/2026-11-05-alibaba-feed-integration/contract.md)。样例49商机含22询盘/27TM、1520消息，30条仅日期精度；店铺、买家、会话、消息稳定身份及旧商机活动覆盖尚需采集侧确认。拟采用独立接收快照与可查询回执，来源授权/负责人/本人私海分层校验，再分阶段进入人工AI与自动规则。

同窗重跑、同键异体、partial/failed、跨商机同会话去重、逐item租约、撤回覆盖历史和v1人工摘要继承边界已完成独立审查与修订。样例计数、20组分配、19条精确时间窗及JSON示例检查通过。当前产物为待实施契约。

## 2026-11-05 运单 OCR 识别后编辑单号（Codex，已部署）

- 已合并推送并通过统一入口发布 `6cacc6fadf11b807f6cd40d81ad3b66eb7eaf5da`；办公室/北京实际 HEAD 和两份功能源码摘要一致。发布 ID `d988d0c788ae45cda8e9471b5441f408`，最终 succeeded，26 项必需后检通过，五站 HTTPS 正常。
- 物流跟踪上传页和验货单弹框均允许修改/补填 OCR 单号，保留图片与收件信息；纠正重复号码、旧查重响应隔离、最终号码查重、保存/关联点击时序均已处理。19 项前端回归、构建、严格增量检查和独立复审通过。
- 两主域首页及运单功能脚本摘要匹配候选；schema 维持唯一 head `250_client_desk`，无迁移。Scheduler 办公室单活，出库 active/enabled 且回执 verified/confirmed，邮件与旧新加坡同步保持停用。
- Computer Use 因无法可靠识别当前网址而硬停止，未完成浏览器点击验收、无截图，不冒称已验收。首个 `1f353638` 仅 prepare 未上线；实际发布为最终 `6cacc6fa`。主目录已有改动保留，本任务开发 worktree/本地分支已清理。详见[发布报告](reports/2026-11-05-waybill-ocr-edit-release.md)，证据 `.deploy_state/waybill-ocr-edit-final-20261105/`。

## 2026-11-04 最新远端 main 全局生产发布（Codex，已部署）

- 最终远端与办公室/北京实际版本均为 `59f93e79e3d20f8217799cfbf0f200e32c93e45c`，统一入口 office-and-cloud 发布ID `9f5e677aa9f7499f801f30c505708242`，prepare/activate退出均0，26项必需后检通过，五站HTTPS200。schema由249经部署器迁移至唯一head `250_client_desk`，writer恢复记录completed。
- 本轮累计上线充值凭证粘贴、Kubai导航图标及私海助理代码/四表。两地实测私海助理开关false、试点与供应商白名单为空、四张新表0行、未注册本模块自动任务；不等于已开通试点/模型/早报。Scheduler办公室单活，出库active/enabled，邮件与旧新加坡同步保持原停用。
- 最新候选54项后端、64项前端及严格检查通过，独立迁移/关闭边界审查通过；两地各8份关键源码摘要一致。浏览器工具Transport closed，未完成生产登录态页面验收，不冒用隔离结果。发布期间并发main/本地变化保留，未提交内容未进固定候选。[最终发布报告](reports/2026-11-04-full-main-production-release-59f93e79.md)，证据 `.deploy_state/full-main-release-20261104-59f93e79/`；先行7b发布记录保留。下方此前“本地实现/未部署”以本条实际代码/开关边界为准。

## 2026-11-04 私海助理（Codex，已生产部署，保持关闭）

生产两地均已核验为 `59f93e79`，数据库唯一版本 `250_client_desk`，四张新表及关联唯一约束存在，新表记录数均为0。私海助理开关false、试点和供应商白名单为空；两地后端健康、出库调度恢复、Scheduler办公室单活，26项必需后检通过。发布ID `9f5e677aa9f7499f801f30c505708242`，详见[部署与关闭状态核验](reports/2026-11-04-private-sea-assistant-production-verification.md)。

工作目录 `D:/MyProgram/commission-system-codex-private-sea-assistant`，分支 `codex/private-sea-assistant`。私海页面、四表迁移250、来源授权、规则/模型队列、早报票据和 P0 评测/统计已实现。54项定向回归、隔离MySQL迁移与来源SQL、前端build、桌面/窄屏浏览器走查和独立审查问题复核已完成。开关默认关闭。

实际模型/钉钉、真实五日评测和两周试点仍待执行。R5需先校准订单分类映射；共同归属因连接器partial覆盖保守独立评估。实现边界、配置和验证证据见[实现记录](requirements/2026-11-04-private-sea-assistant/implementation-status.md)。临时MySQL已停止，清理目录被工具策略拒绝，测试文件保留在本工作区tmp。

## 2026-11-04 main 7b1248d8 全局生产发布（Codex，已部署）

- 通过办公室统一入口完成 office-and-cloud，release ID `1a5e2dd615e94e5a97dfa1964efcd02c`。两地实际 HEAD 均为 `7b1248d8c00c38029540f68c5aa867e43bb6d705`；26 项必需后检和五站 HTTPS 通过，schema249不变，出库恢复、Scheduler办公室单活。prepare/activate分别675.62/235.72秒。
- 60项相关前端、构建和严格检查通过。Computer Use仍Transport closed，未进行生产登录态页面验收，实际版本/源码/制品后检通过。发布期间新增main `59f93e79`，继续按用户“最新代码全局部署”授权核验该候选；此处仅确认7b已部署，不冒称59f已上线。过程证据 `.deploy_state/full-main-release-20261104-7b1248d8/`。

## 2026-11-04 内贸客户充值凭证粘贴（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-domestic-recharge-paste`，分支 `codex/domestic-recharge-paste`。客户充值转账凭证改用 `AppUpload` 粘贴/拖拽区，充值申请撤回后重提的替换凭证入口同步开启。保留 JPG / PNG / WebP / PDF、单文件、20MB 限制；已有凭证先移除再替换。
- 选择或粘贴只保留本地文件描述，仍随充值申请通过现有 multipart 接口提交；列表与原始文件同步更新，删除后清空原文件并触发必填校验。每次打开重置凭证和组件 key，提交时隐藏上传区。未改变充值金额、会员等级、审核与入账逻辑，无 API 或数据库变化。共享组件的非法格式提示在可选 PDF 时明确包含 PDF。
- 26 项相关 Node 回归、前端构建（33.17s）、严格约定检查及独立只读审查通过；Git 巡检为未 fetch 的本地快照。隔离浏览器五组验收通过：真实 Ctrl+V 仅本地选择，提交时 multipart 图片字节/文件名/金额/request_id 匹配；删除后阻止旧文件提交、PDF 重选、关闭重开清空、格式/大小限制、390px 窄屏及撤回重提入口粘贴。复验脚本 `frontend/tests/domesticRechargePaste.browser.py`，结果和截图 `tmp/domestic-recharge-paste/`；3037 测试服务已停止，未访问生产数据。用户已授权本次提交、合并 main 并推送 origin/main；不部署。交付仅包含本任务改动，主目录其他修改及本地独有历史保留。

## 2026-11-04 最新远端 main 全局生产发布（Codex，已部署）

- 按用户授权拉取并固定远端main `bc94fe8242570b2f9ec04dba6f762818810389c0`，通过统一 `deploy/deploy.bat` 完成office-and-cloud发布；两地HEAD独立读回一致，发布ID `917451dce3ea4e7fab95581fb472338d`，prepare/activate退出0，全部必需目标完成。
- schema由248升至唯一head `249_followup_revisions`，历史表及两新增可空时间列只读确认；迁移writer恢复记录completed。办公室Scheduler单活、新invoice_linked_pending已注册；北京出库调度恢复active/enabled，邮件Worker与新加坡旧同步保持原停用状态。
- 本轮上线报价分页核验、订单同步续跑、9610/付款校验、内贸参考图粘贴、跟进总览/编辑/潜在筛选及导航修复。后端454项、前端212项、独占MySQL92项通过，主站生产构建及26项必需后检通过，五站HTTPS200。
- 登录态只读验收订单、跟进筛选、导航图标/快捷任务+及四种快递渠道正常；Veronika05仍待提交检验，欠款0。未保存订单/回款/检验或发布导航配置。
- 主目录129个原改动在追加本记录前逐文件哈希未变，原本地未推送历史保留。静态/候选维护及未纳管服务保持既有边界；[发布报告](reports/2026-11-04-full-main-production-release-bc94fe82.md)，证据 `.deploy_state/full-main-release-20261104-bc94fe82/`。下方“未部署”为此前阶段状态，以本条为准。

## 2026-11-04 Veronika 新出库报价核验（Codex，Git交付，未部署）

- 分支 `codex/veronika-shipment-quote`，独立工作区 `D:/MyProgram/commission-system-codex-veronika-shipment-quote`。invoice981报价503定位到供应商出库列表核验阶段；已复现逐页穿插慢详情读取造成分页漂移。改为先连续枚举完整ID、再读详情、最后复核完整ID集合，补足同总数删增替换与详情不足的拒绝。已知列表变化在报价/创建前返回明确409重新取报价；技术坏数据仍503，无自动重发。
- 生产只读扫描743张约154秒成功，相关仅原第一批；前批检验/数量、资金和保留121.16美元运费守卫均通过，无活动新批次。浏览器当前本批数量均0，未猜选、核算或建单，原409业务原因仍待实际选值复现。未改生产数据、未合并/推送/部署。
- 11:18用户补图后重新只读核验：11:09已实际创建第05批settlement11，10行19件/商品结算404.57美元，原预付款全额覆盖；后台已推进outbound_pending，远端105905637545225草稿与冻结payload一致，镜像94069可见、尚无检验记录。截图“待回款”为较早状态，应继续原批检验，不取消重建；原运费保留。此进展不是候选代码部署结果，详情见同一报告后续段落。
- 新扫描/异常契约与关联同步36项通过，严格约定及diff检查通过；独立审查无新增阻断。扩大测试有已验证旧失败，MySQL历史fixture缺当前字段/策略表导致未执行，详见[排查与修复记录](reports/2026-11-04-veronika-shipment-quote.md)。
- 用户已授权本次提交、合并main与推送origin；从最新origin/main整合本次差异，不夹带本地main既有未推送历史，不部署。具体推送结果以远端读回为准。

## 2026-11-04 订单保存同步自动衔接与反馈（Codex，Git交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-invoice-save-sync`，分支 `codex/invoice-save-sync`，基于 main `13ff51b6`。已合入本地主目录main，并推送origin/main `64372ed7`；本地集成提交 `c8b26ba6`保留既有未推送历史，不夹带远端交付。用户反馈“翟 1110”修改后首次保存同步提示泛化失败，必须到编辑页继续原任务。只读复核该单任务后来已完成；本轮不改真实订单、不触发重试、不发布。
- 普通同步入口先读取活动关联任务，自动继续原任务；库存忙沿用已有持久排队与后台续跑。请求丢失先读回同一任务，done显示成功、pending/running显示“修改已保存，系统正在继续同步”，不先弹全局红色错误。列表有界观察且账号/权限/页面变化停止反馈；未知发送结果不重发。
- 后端活动指针优先及`active`字段、普通同步任务冲突专门响应头保证并发时衔接正确身份；同步权限读取进度沿用端点既有允许权限并核对数据范围。详见 [关联同步说明](invoice-linked-sync.md#保存后的自动衔接与反馈2026-11-04)。验证记录见 [实现报告](reports/2026-11-04-invoice-save-sync-continuation.md)。用户已授权本批提交、合并main及推送origin，不部署；本地既有未推送历史及主目录其他改动保留，不夹带远端交付。

## 2026-11-04 已提交跟进编辑与潜在客户筛选（Codex，Git 交付，未部署）

- 继续在 `codex/followup-overview` / `D:/MyProgram/commission-system-codex-followup-overview` 补齐本人/超级管理员编辑及不可变修改留痕。客户/原作者/来源不改；关联未完成计划同步或取消，已处理事实和转交负责人保留，归档截图仍可从历史读取。版本冲突不覆盖，不确定重试沿用原请求。
- 「仅显示潜在客户」统一过滤待办、异常、我的记录、总览、候选录入人、计数与草稿提示，按客户当前生命周期状态取原权限范围交集。切换清空旧范围、重置分页并隔离迟到请求。
- 新迁移 `249_followup_revisions`（接248），新增历史表及截图归档/发件箱发送租约字段；仅本地独立MySQL执行，生产未迁移。SQLite189项、真实MySQL迁移/并发3项、前端28项及构建通过；独立审查和模拟数据交互验收完成主要路径。[实现与验证](reports/2026-11-04-domestic-followup-overview.md)。用户已授权本批提交、合并 main 与推送 origin；交付基于最新远端主线，不夹带本地 main 原有 21 个未推送提交；未部署。

## 2026-11-04 客户跟进管理总览（Codex，本地实现，未部署）

- 分支 `codex/followup-overview`，工作区 `D:/MyProgram/commission-system-codex-followup-overview`，基点 `679d9888`。超级管理员/全部范围用户默认进入「管理总览」，按录入人、客户/内容和日期查已确认记录，支持分页、完整单条详情、截图及客户时间线；普通用户总览继续按原 visibility 范围过滤，「我的记录」仍仅本人录入。
- 列表接口新增录入人/日期/关键字筛选；录入人候选由可见已确认记录派生，保留历史停用人，不需要写权限。该阶段只读总览无迁移、无生产数据修改，未提交/合并/推送/部署；后续已提交编辑见本日上方最新记录。
- 后端 49 项、前端相关 30 项及构建通过；独立审查和本地模拟浏览器验收完成主要路径。约定检查、diff 检查与本地快照 Git 巡检完成。[实现与验证](reports/2026-11-04-domestic-followup-overview.md)。

## 2026-11-04 内贸下单参考图粘贴上传（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-domestic-paste-upload`，分支 `codex/domestic-paste-upload`。新建订单、草稿新增明细与编辑明细中的参考图统一复用 `AppUpload` 的粘贴/拖拽上传区，覆盖发型、颜色、发型要求、备注；生产订单沿用其现有字段子集。选择文件、原有预览与删除保留，格式与服务端一致为 JPEG / PNG / WebP，每张最多 20MB。
- 新建页把已上传数组传给上传组件，确保每区六张上限跨批次计数、删除后释放额度；草稿新增与编辑沿用原九张上限。新增明细保存期间隐藏上传入口，避免粘贴绕过表单禁用。上传仍由各字段闭包自行追加，保留并发上传不丢图的既有方式；无依赖、API、权限或数据库变化。
- 相关 Node 回归 62 项、`npm run build`（31.11s）、严格约定及 diff 检查通过；本地快照 Git 巡检完成（未 fetch）。Chrome 隔离验收通过三个真实入口的四区粘贴、字段隔离、并发、删除重传、文字粘贴及窄屏；有效 PNG / JPG / WebP 缩略图真实解码，草稿与编辑图片查看通过，新建页实际剪贴板写入后 Ctrl+V、数量/大小/格式限制、选图与拖拽均通过。复验入口 `frontend/tests/fixtures/domestic-paste-upload/index.html`，浏览器脚本 `frontend/tests/domesticPasteUpload.browser.py`，截图/结果保留在 `tmp/domestic-paste-upload/`，本次 3036 测试服务已停止。用户已授权本次提交、合并 main 并推送 origin/main；不部署。交付只包含本次改动，主目录已有修改及独有测试历史保留，不夹带推送。

## 2026-11-04 订单发票快递渠道与付款校验（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-express-9610`，分支 `codex/express-9610`，基于 main `679d9888`。DHL/FEDEX 选项改为 DHL普货/FEDEX普货，新增 DHL9610/FEDEX9610，保留顺丰与其他快递；存量旧值打开编辑映射为普货，不批量改库。整单粘贴保留 9610 标识。
- 新建/业务编辑/保存同步在前端提交前及后端持久化前执行「便捷发货 ⇔ 9610」双向校验，不匹配返回明确提示。修补本地路线付款方式字段传递与落库，空付款的历史幂等请求摘要保持稳定。仅改明细分组的独立接口不改变业务字段。
- 验证、独立审查和基线限制见 [实施与验证记录](reports/2026-11-04-invoice-payment-channel.md)。用户已授权本批提交、合并 main 与推送 origin；远端交付从最新 origin/main 整合本批差异，不夹带本地 main 原有 19 个未推送提交。无数据库迁移、生产数据写入或部署；主目录及他人 worktree 原有改动保留。

## 2026-11-03 改量后出库同步自动续跑（Codex，Git 交付，未部署）

- 分支 `codex/order-outbound-sync`，工作区 `D:/MyProgram/commission-system-codex-order-outbound-sync`，基点 `6d32cca0`。库存锁忙时当前保存意图进入 pending，由后台自动续跑；自动建单逐单释放共享锁，优先尝试已保存关联任务。原出库已受理的安全缺行沿原计划有限补齐；v2 绑定只排除 Invoice.updated_at，旧 v1 仍严格验证；未知发送保留账本和 claim，禁止自动重发。
- 数量变化继续撤回旧版验货并保留补拍和打印约束，不自动免验/授予打印。编辑器只读自动刷新待处理结果，关闭页面不影响后台续跑。无新增迁移、未写生产数据。用户已授权本批提交、合并 main 与推送 origin；未授权部署。本地 main 原有 18 个未推送提交与未提交内容保留，不纳入远端交付。
- SQLite 185 项、真实 MySQL 88 项、Node 10 项及前端构建通过；浏览器真实组件验收通过，覆盖慢读取无重叠、隐藏/终态/卸载停止和重开恢复。[修复报告](reports/2026-11-03-order-outbound-automatic-continuation.md)。独立审查通过，约定/diff 检查和本地快照 Git 巡检完成。

## 2026-11-03 导航标签玻璃材质修复（Codex，未部署）

- 内置BY加程角标、配置文字标签与管理页预览统一使用玻璃组件，恢复透明渐变、细边高光、模糊和柔和发光；保持角标位置与选中态可读性，支持减少透明效果降级。无数据和权限变化。
- 23项回归、生产构建44.17s及严格约定检查通过；浏览器已核验三色/两位置/折叠与减少透明模式，侧栏和预览样式一致。[修复记录](reports/2026-11-03-navigation-glass-badges.md)。

## 2026-11-03 导航图标与任务按钮回归修复（Codex，未部署）

- 用户报告图标统一、任务按钮hover动效消失，确认只存过草稿未发布。修正Vite SSR不同组件对象导致全量fallback Document，重建40种图标的默认目录；无法识别图标时阻断构建。
- 原scoped按钮样式提取为根/递归菜单共享样式，恢复hover/焦点/按下反馈及减少动态模式。旧草稿新增显式“恢复默认图标”，仅改编辑区图标、保留其他调整，不自动保存或发布。
- 真实浏览器核验四类SVG路径及任务按钮hover/移出/键盘/按下/折叠/减少动态模式；旧草稿恢复的取消、确认、保留名称角标、未保存状态均通过。[回归报告](reports/2026-11-03-navigation-icon-hover-regression.md)。工作区codex/navigation-regression；不增加迁移或写生产数据。

## 2026-11-03 最新远端 main 全局生产发布（Codex，已部署）

- 最终远端及办公室/北京实际版本均为 `09ea5c2aaf48850c769450cdf069f69287ea1a31`，发布 ID `a1273ebe264b427781068b534a39ab53`，通过统一 `deploy/deploy.bat` 完成 office-and-cloud 发布，prepare/activate退出码均0，26项必需后检通过，五站HTTPS 200。
- 本轮上线客户选择分组与确认失效后整组隐藏、员工库存入口修复及导航管理；迁移由247升至唯一head `248_navigation_config`，新增三张导航表且只读回查确认。出库调度恢复active/enabled，邮件及新加坡旧同步保持停用。
- 发布前补齐库存路由测试新增导航标题依赖，原断言保留，修复已合并推送；147项前端、72项后端目标检查通过。办公室真实登录态验明客户分组、失效组隐藏及重搜不回流，测试表单已放弃，未保存/推单/修改真实订单或发布导航。指定Rina发票编辑受现有代操作权限限制，采用新建未保存表单验收。
- 主目录127个既有文件在追加本记录前哈希不变，原未推送测试历史保留；本报告与交接保留本地未提交。原独立服务、DNS/TLS待办及维护deferred范围不扩展。
- [发布与验收记录](reports/2026-11-03-full-main-production-release-09ea5c2a.md)；证据 `.deploy_state/full-main-release-20261103-09ea5c2a/`。下方“未部署”均为此前阶段状态，以本条实际发布范围为准。

## 2026-11-03 导航管理实现（Codex，Git交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-navigation-management`，分支 `codex/navigation-management`，基于 `a8707d8f`。用户已授权本批提交、合并 main 与推送 origin；不部署。远端交付基于最新 origin/main，不夹带本地 main 既有未推送提交。
- 实现结构/名称/图标/文字角标维护、自建一二级分类、排序/移动/显隐、共享草稿、CAS、差异发布、版本恢复与审计；侧栏/搜索/常用/快捷导航统一消费发布配置，保留源权限、业务角标及交易阶段限制。
- 新迁移 `248_navigation_config` 新增配置、版本、审计表，未执行共享库迁移。导航 read/write/admin 权限需部署后分配。V0 可恢复当前构建默认；MySQL 首次初始化改为锁定当前读避免旧快照问题。
- [实现与验收报告](requirements/2026-11-03-navigation-management/implementation.md)记录真实 Vue + 隔离 SQLite 浏览器验收、测试、构建及边界；无生产业务写入，其余工作区内容保留。

## 2026-11-03 发票客户选择分组与有效性核对（Codex，Git交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-customer-picker`，分支 `codex/customer-picker`，基点 `a8707d8f`。用户要求优化客户下拉显示：客户与联系人按公司ID归组，展示名称/国家/编号，联系人缩进；相同名称的不同公司不合并，跨页追加按身份去重归组，底部分别统计当前客户和联系人。
- 新旧表单共用组件，选择时只读核对当前一个小满客户。仅明确不存在响应才隐藏该组客户及全部联系人，并从数量统计中剔除；负责人变化、网络或鉴权异常分别处理并保留原填写内容。切换客户/上下文、关闭抽屉或重置后迟到结果不能回填。新端点及边界见 `docs/api-reference.md`。
- 本次不更正 Rina-KC-1103 生产客户，不删除旧镜像、不修改客户合并关系，用户已授权本批提交、合并 main 与推送 origin；不部署，不夹带本地 main 原有未推送测试提交。相关验证证据与已知基线限制见 `docs/reports/2026-11-03-invoice-customer-picker.md`。

## 2026-11-03 导航管理设计与高保真原型（Codex，设计交付）

- 用户要求完善系统管理下的导航管理需求，并交付设计文档和高保真 UI；本次仅产出设计，不接入业务功能。
- [设计文档与原型入口](requirements/2026-11-03-navigation-management/README.md)：基于源码 23 个一级分类、141 个现有入口，补拟新增导航管理；支持分类/入口名称、图标、装饰角标、可选二级分类、排序/移动/显隐、草稿、差异发布与历史恢复。业务计数和异常角标保留来源，跨分类移动不放宽原访问限制。
- 独立 HTML 原型可本地操作，保存和发布仅模拟到浏览器；浏览器已验改名/图标/角标、创建一二级分类、跨分类移动、草稿刷新保留、差异发布、历史恢复、折叠预览及 390px 窄屏。源码语法检查、约定检查、Git 巡检通过；[验证边界与截图](requirements/2026-11-03-navigation-management/validation.md)。
- 没有业务源码改动、数据库/API 接入、提交、推送或生产部署。其余工作区改动保留；后续实现依本设计的访问策略、版本并发及验收标准执行。

## 2026-11-03 本地成品库存入口路由修复（Codex，Git交付，未部署）

- 根因：员工导航InventoryLedger和客户公开PublicInventory均注册为`/inventory`，按菜单路径导航时优先匹配公开页，跳过员工布局和库存权限守卫。
- 员工页面改为`/stock/inventory`，菜单“备货管理→本地成品库存账”及导航权限清单同步；客户公开`/inventory`保持原用途。入库API与库存数量逻辑未修改。
- 新回归运行真实Vue Router匹配及实际路由守卫，覆盖菜单点击/按名称跳转/路径重载、公开匿名访问、未登录跳登录、无库存权限拒绝；与常用导航/页签/入库表单组合21项通过。严格约定检查及生产构建通过（139条导航），构建证据`tmp/inventory-route-build.log`。本轮已获合并main及推送授权，仅交付库存入口修复；本地main原有7个未推送提交与119项工作区内容保留，不纳入远端交付。未执行生产部署。

## 2026-11-03 最新远端 main 完整生产发布（Codex，已部署）

- 已拉取并固定远端 main `cc2112e7ff3571934846afc350c737844a3bd6d1`，通过办公室受管候选 `deploy/deploy.bat` 完成 office-and-cloud 发布；release ID `1d6adf8542f84accbc1698e45cb2c288`，准备与激活退出码均为 0。
- 办公室/北京实际 HEAD 一致，26 项必需后检通过，五站 HTTPS 200；schema 保持 `247_sales_return_freight`，无需迁移。北京出库调度恢复 active/enabled，邮件及新加坡旧同步维持原停用状态。
- 本轮已上线发票 GMV 排除手续费/订单金额列、客户素材一键清空与弹窗标签重置、工资考勤修复，以及部署门禁改进。`0939` 的 44.17 运费误归手续费仍待单独数据更正；未执行真实退款、素材删除或考勤落库验收。
- 本次部署相关 59 项隔离测试及生产构建通过；主目录 119 个原有修改文件哈希不变。本地 main 的 7 个未推送提交保留，未追加 origin 推送；静态/候选历史清理继续 deferred。
- [发布与验收记录](reports/2026-11-03-full-main-production-release-cc2112e7.md)；证据 `.deploy_state/full-main-release-20261103-cc2112e7/`。下方“未部署”条目为此前阶段状态，以本次实际发布范围为准。

## 2026-11-02 客户素材上传弹窗重开重置标签（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-media-upload-color-tags`，分支 `codex/media-upload-color-tags`，基点 `d2d97904`。用户反馈产品类型锁定后关闭再开仍有旧高亮，拖入文件夹后选中消失，要求每次进入清缓存。用户已授权本次修复提交、合并 main 与推送 origin，暂不部署；未修改生产数据。交付分支 codex/media-tag-reset 基于远端 60c5c635，仅含本次修复，既有未推送测试提交不夹带。最终 Git 引用以回读为准。
- 原因：原关闭回调只清 `lockedTagIds`，却保留 `selectedTagIds`；旧选中高亮延续到下一次弹窗，但文件夹识别会把它作为未锁定项替换。统一为 resetTagSelection，同时清空选择和锁定，并绑定弹窗 open/close；提示文案及素材交付需求文档同步。
- 客户标签库与已加入清单的文件标签快照保留；重开后重新选择并锁定的产品标签可继续与文件夹标签共同入队。没有修改上传存储或已保存素材标签，因此不宣称此前数据库中颜色关联缺失已修复。
- 验证：新增重置/重开回归先失败后通过，相关前端 30 项通过；npm run build 成功，保留既有大包及 auth 混合导入提示；严格增量约定和 diff 检查通过，Git 巡检 --no-fetch 为本地远端引用快照。Chrome 本地模拟验收通过：锁定产品类型后合成文件夹 drop 入队有两标签；关闭/重开或 Esc/重开显示 0 选中/0 锁定，旧队列标签保持；重开后直接拖入只有文件夹标签，重新选并锁产品类型后再拖有两标签。该测试使用合成 drop 事件，不是真实系统拖拽；未点击开始上传。截图与恢复材料保留于当前会话 visualizations/media-tag-reset/。

## 2026-11-02 全域 GMV 手续费口径复核（Codex，只读核查）

- 延续 `codex/invoice-gmv` 工作区。绩效、临时/奖项战报、日报、订单分析使用小满 `amount_usd` 或已有排费经营投影，采购节方舟直读也已扣手续费；当前推单不把手续费传入小满金额，因此不在下游再次扣费。绩效仍为 OKKI 来源，本次不扩展本地双源。
- MySQL 强制 READ ONLY 核对 2026 年 815 张已同步、未取消、USD、有手续费且可关联有效小满单的发票：784 张净额一致，31 张逐笔只读 GET 后分为镜像差异 2、运费/包装差异 12、产品/多分项差异 12、费用分类冲突 1、远端已有等额负附加费 4。不是所有差异都属于手续费漏扣。详见 [口径核查与差异清单](reports/2026-11-02-gmv-fee-basis-audit.md)。
- `宋皓月浅色库存 0939` 的 44.17 美元在方舟为手续费、小满为运费；亮哥已确认是运费，应保留，小满来源 GMV 保持 477.67。方舟分项归类尚未更正，发票页按现存字段仍会计算出 433.50，包含该单的顶部 GMV 及平均订单金额也会受误分类影响；未调整生产记录或关联回款。2 张镜像差异及其他历史记录均未做生产修复，未发送消息或重算已发送快照。
- 现有来源链路隔离回归 230 项通过，独立只读审查通过；本轮仅同步核查文档，用户已授权本批代码与核查文档提交、合并 main、推送 origin；不部署。只读脚本及证据归档至主目录 `tmp/invoice-gmv-landing/gmv-audit/`，不含凭据。

## 2026-11-02 订单发票 GMV 排除手续费（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-invoice-gmv`，分支 `codex/invoice-gmv`，基点 `d2d97904`。顶部 GMV 与平均订单金额改为 `total_amount - surcharge_amount`；保留运费和包装费，沿用 USD、权限、日期、同步与取消状态范围。
- 应付合计前新增“订单金额”，使用相同不含手续费口径，支持服务端排序后分页；两列金额隐藏 USD 前缀，非 USD 保留币种。原含费应付合计、结算和业务数据不变，无数据库迁移；接口文档已同步。
- 验证：新增回归先复现 GMV 多计 20.25 手续费，修复后受影响后端 48 项通过（内存 SQLite，无生产数据访问）；前端列顺序、偏好恢复、排序、日期联动与实际金额模板渲染合计 13 项通过；`npm run build`、增量约定及 diff 检查通过。构建保留既有 auth 混合导入和大包警告，后端保留第三方 JWT 弃用警告。独立只读审查无阻断问题。
- 未进行真实浏览器或生产验收。用户已授权本批提交、合并 main 与推送 origin；不部署、不更正生产费用分项。推送只含本功能，main 原有未推送测试提交及主目录未提交改动保留；最终 Git 引用以回读为准。Git 巡检 `--no-fetch` 为本地远端引用快照。
- 收尾删除本工作区 `frontend/dist` 的命令被自动审批以 `blocked by policy` 拒绝，构建产物保留在 Git 忽略目录；未绕过拦截。

## 2026-11-02 客户拍摄素材一键清空（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-media-upload-color-tags`，分支 `codex/media-upload-color-tags`，基点 `bf1ffee4`。用户要求新增一键清空，并已明确授权本功能提交、合并 main 与推送 origin，暂不部署；未执行生产清空。此前颜色标签丢失排查材料不在本次提交范围。
- “本批素材”操作区新增“一键清空”：仅整理中/待修改且有写权限可用，确认全部已上传文件数量（包含筛选隐藏项），保留客户标签、共享目录、其他批次及待上传清单；处理中互斥，成功更新列表并重置筛选，失败读取当前批次后允许重试。
- 新增 `DELETE /api/customer-media/batches/{batch_id}/assets`，请求携带确认时全部素材 ID。服务端复用任务维护权限，锁批次/素材后核对快照；列表变化返回 409，空批次重复请求幂等。软删除与 clear_assets 审计原子提交，再清理原件/播放版/海报，存储失败有日志。无数据库迁移。
- 独立代码审查发现清空与送审的并发快照边界，已在实际清空时递增 lock_version，拒绝旧版本送审；测试覆盖版本递增、空批次重试不重复递增、新上传不被旧请求删除、权限/状态/跨批次、提交回滚及文件清理失败。
- 验证：合入远端 main 基线后，受影响后端 43 项通过（隔离 SQLite，不是生产写入或真实 MySQL 并发验收）；本轮前端 6 项通过，npm run build 成功，保留既有大包及 auth 静态/动态导入提示；增量约定和 diff 检查通过。Git 巡检 --no-fetch 为本地远端引用快照。
- Chrome 本地模拟 UI 验收通过：正常、筛选后全部范围、取消、成功空状态、继续上传、失败重试、空批次、已发布与只读权限；390×844 窄屏确认框完整可操作，打开弹窗时背景存在既有横向裁切。截图及模拟恢复材料：`C:/Users/windb/.codex/visualizations/2026/11/02/01a19ad5-a597-7952-abe6-dfcbf3d58eaa/media-clear/`。没有进行真实业务删除验收。
- 本次推送限定本功能；main 原有未推送的列表排序/短链接测试提交保留在本地，不夹带。实际远端提交以 Git 读回为准。主目录其他未提交改动保留。

## 2026-11-02 运费退款发布完成（Codex，生产已核验）

- 已部署应用 `b817650a69a6865886c9f4d7a0c61bc1ec9ec807`，release ID `6d6683095e704b818c90d3db43b1c57d`；schema 为 `247_sales_return_freight`。办公室/北京 HEAD 一致，26 项必需检查通过，发布最终 succeeded。原出库中断已通过受审恢复入口接续，轮询器 active/enabled，物流服务运行，邮件和新加坡旧服务维持原停用状态。
- 生产登录态两种退款预览均为商品 286.50 + 运费 11.18 = 现金 297.68 美元，未收减免 0，剩余运费 36.93。已放弃输入；未保存、生效或付款，最终只读确认目标订单退货记录仍为空。
- 最新 main `81bffc7d` 包含恢复控制器及另项薪资改动；本次生产应用仍为 b817650a，薪资修复未部署。报告与证据见[运费退款发布验收](reports/2026-11-02-sales-return-freight-release.md)。下方“本地完成/未部署”是开发时记录，以本条发布读回为准。

## 2026-11-02 工资工作台按钮与考勤同步（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-salary-attendance`，分支 `codex/salary-attendance`，基点 `b817650a`。修复标签内筛选栏 sticky 遮挡同步/计算按钮；当前操作人钉钉绑定传入假期接口，类型错误明确返回 502，请假分页由 50 改 20，年假按真实额度契约保守解析。
- 未分类或坏请假记录不再被当成零请假/全勤，自动列保持待人工核对，已有人工值不动；摘要显示需核对姓名。无数据库迁移。
- 薪资隔离回归 375 项、前端 9 项、构建及约定检查通过，独立复审通过。浏览器模拟验证滚动与窄屏；真实钉钉只读抽样验证 2026-10 单人考勤/请假/年假取数成功，未执行生产同步写入。详见 [验证记录](reports/2026-11-02-salary-attendance-fix.md)。
- 用户已授权本批提交、合并 main 与推送 origin，最终 Git 引用以回读为准；不部署。主目录其他成果保留。Git 巡检使用 `--no-fetch` 本地快照。预览进程已停，临时预览目录删除曾被自动审批审查阻止，恢复材料及具体路径见验证记录。

## 2026-11-02 退货单运费退款（Codex，本地完成，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-return-freight`，分支 `codex/return-freight`，基点 `a5b144a8`。独立运费贯通填写、预览、保存、编辑、生效与反向更正；现金合计包含运费，商品 GMV 不包含运费，应收与回款同步调整，附加费不退。
- 26008 实时来源只读核验：商品 286.50 + 运费 11.18 = 现金 297.68 美元，剩余运费 36.93，未收减免 0；两种退款方式均通过。只支持证据完整的 USD 现货单笔全额回款运费，其他费用分摊继续阻断。
- 迁移 `247_sales_return_freight` 接 246，五个新增零默认列；旧金额保持，非零运费禁止降级。未对共享生产库执行迁移或退货写入。
- 验证：退货域 220 项取得通过结果（初跑 219/1，补齐既有 mock 新字段后相关 17 项全过）；独立 MySQL 8 项、前端 29 项、构建通过。隔离 Chrome 完成超额拦截、保存回显、生效和冲销及详情分项检查。独立终审无阻断；完整证据、限制与实际命令见[验证记录](reports/2026-11-02-sales-return-freight.md)。
- 用户现已明确授权本批提交、合并、推送与部署；上线后仅预览验证 286.50 + 11.18 = 297.68，不实际生效退款。最终发布和验收状态以回读记录为准。Git 巡检按本地缓存远端引用执行，不代表远端实时状态。
- 自动审批以 `blocked by policy` 拦截停止验收进程、归档临时页面及删除隔离库的收尾命令；未执行清理，具体进程、端口和路径见验证记录。后续 Git 提交排除临时验收入口。

## 2026-11-02 回款列表修复与 1030 回款更正（Codex，已部署并核对金额）

- `fc18d0443d740a87aee6592c15409bae7744806d` 已合并 main、推送 origin 并通过正式入口部署；release ID `33a54d0377fd4b3a87726d66114cb5fc`，两地 HEAD 一致、26 项必需后检通过，schema246不变。MySQL UNION 排序规则冲突修复后，真实回款列表恢复。
- 用户确认手续费20.10并授权重建；旧回款1590经页面有审计删除，新1592（HK20261102-eb52bad8bc294be0）含费293.69、费20.10、净273.59，已同步并财务生效。原1459含费/净额128.46及其凭证逐项核对不变；最终含费422.15、费20.10、小满净402.05、待收0。数据库只读、实时小满GET及完整索引核验一致，没有重复新增或实际退款。
- [发布与验收记录](reports/2026-11-02-receipt-list-1030-release.md)；证据 `.deploy_state/receipt-1030-20261102/`。原主目录114项改动保护，任务worktree/本地分支已清理，发布后记录保留本地未提交。

## 2026-11-02 回款列表排序规则冲突与 1030 差额（Codex，本地修复，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-receipt-list-collation`，分支 `codex/receipt-list-collation`，基于 `a5b144a8`。MySQL 1271 的 UNION 文本排序规则冲突导致回款列表显示“数据库连接失败”；仅统一查询文本投影，不迁移、不修改金额或权限。
- 21 项隔离测试通过，新增编译回归先失败后通过；生产强制 READ ONLY 下候选列表、搜索、订单筛选、来源及排序查询通过。待合并部署，业务数据未修改。
- 1030 有效含费 422.15、手续费 13.99、净额 408.16；订单手续费 20.10、净额 402.05，差 6.11。更正前须核实费用事实及生产写入授权。详见 [核对与验证](reports/2026-11-02-receipt-list-collation-and-1030.md)。

## 2026-11-02 退货订单名称与 26008 回款修复（Codex，已合并推送并部署）

- 生产固定版本 `a5b144a89f942192d5bfbcadaff7fb79ee96c496`，release ID `7b7a6b5fe0344169b565e745606d36d5`。标准入口完整发布 main，办公室/北京实际 HEAD 一致，26 项必需检查通过；schema 保持 246，无迁移。本次亦包含此前主线客户跟进 UI 和发票日期筛选。
- Chrome 登录态确认：按 260960 搜索显示“翟 #260960”，三行明细正常，无手续费缺失报错。退货退款/仅退款预览均有效，商品可退本金及现金退款为 USD 570.00；仅计有效回款 649.02，另留运费/附加费 79.02。未保存生产草稿或实际退款。
- 开发回归、独立审查、真实只读数据与上线预览已通过；本次任务工作区清理，证据和原文件备份保留。发布后记录为本机材料，详见 [发布验收报告](reports/2026-11-02-sales-return-26008-release.md)。下方“未部署”记录属于发布前历史状态。

## 2026-11-02 退货单订单名称与回款取证（Codex，本地完成，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-return-order-name`，分支 `codex/return-order-name`。原订单选项显示小满订单名称，空名称回退编号；搜索同时匹配名称和编号，保留客户、业务员及实际出库范围。候选与明细提供 `order_name`，用于草稿重开和预填回显；展示名称不参与既有 `binding_hash`。
- 手续费口径已确认：数据库字段注释与小满原始详情一致，`service_fee_amount_usd` 来自 **`order_info.service_fee_amount_usd`**，不是顶层银行手续费。26008 的原始字段明确为 0。镜像缺失时先授权取证、结束只读事务，再 GET 原回款核验嵌套费用；最终事务重验权限、完整回款集合与本地状态指纹。取证失败返回 503，不把 NULL 当 0，不回写镜像；已成功创建/生效请求的幂等重试不依赖远端再次响应。
- 按回款远端 ID、订单、客户及币种精确关联方舟 `remote_deleted/synced` 记录并排除镜像残留。26008 旧回款 `105803338955437`（USD 618.11）在方舟回款 729 已删除，小满 `removed=1` 和详情 `enable_flag=0` 同时确认；当前新回款 `105894882267819`（方舟 1557）为 active/synced、USD 649.02、银行手续费 0、日期 2026-10-30。删除处理中、身份或金额冲突、未明确的远端删除均继续阻断。
- 真实预览还暴露含费回款误作全商品本金：26008 商品 570.00，运费 48.11，附加费 30.91。现仅对证据完整的 USD 现货单笔全额回款分离费用：本地总额、商品/费用分项、镜像净额、全部有效本地回款均严格一致；退货本金为商品 570.00，保留现金本金及提成基数 649.02、非商品款 79.02。部分/多笔/非 USD 或其他无法核验的费用分摊继续阻断，不截断未知超收。
- 验证：退货域隔离 SQLite 回归 196 项通过，之后补充一项 26008 金额组合的真实 service 草稿创建测试，并重跑受影响取证测试 49 项通过；前轮前端 25 项、构建通过。独立终审无代码阻断。MySQL 强制 READ ONLY + 小满 GET 对 26008 实数验收：只保留新回款、交易服务费 0，三行全商品 `return_refund/refund_only` 两种预览均为冲减/退款 570.00，商品余额归零；证据 `tmp/return-order-name/26008-readonly-verification.json`。生产未创建退货单或修改业务数据。
- 用户已明确授权本批修复提交、合并 main、推送并部署；按固定候选执行，最终版本、发布回执和上线验收以读回为准。增量约定、diff 空白检查和 Git 巡检（`--no-fetch`，本地快照）按本次差异执行。

## 2026-11-02 订单发票日期筛选同步列表（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-invoice-date`，分支 `codex/invoice-board-date-filter`，基于 `bf1ffee4`；主目录既有未提交改动未触碰。
- 顶部日期按同一发票日期闭区间同时筛选概览与列表，首次进入均使用北京时间当月。切换日期回到第一页，保留已应用的搜索、状态、类型及排序，不自动提交尚未搜索的输入；翻页、刷新、保存后刷新和列表筛选重置继续使用顶部日期。概览仍仅统计已同步且未取消订单，列表仍保留原状态范围与权限。
- 列表 API 新增可选 `date_from`/`date_to`，日期过滤在总数和分页前执行；无参数调用保留原行为，反向区间返回 422。接口文档已同步，无迁移及业务数据写入。
- 验证：前端日期联动与竞态 3 项、后端概览及日期边界/分页/权限 3 项、既有权限/代办/列表排序 21 项通过；前端构建、增量约定和 diff 检查通过。使用内存 SQLite，初次系统 Python 缺 reportlab 后切换项目 `.venv` 验证成功。保留现有 auth 混合导入、包体积及第三方 JWT 弃用警告。独立代码审查通过；未做真实浏览器或生产验收。
- 用户已授权本次提交、合并 main 并推送 origin，最终 Git 引用以读回为准；不部署。Git 巡检 `--no-fetch` 已按本地远端引用快照执行，结果不代表远端实时状态。

## 2026-11-02 客户跟进 UI 与截图粘贴（Codex，Git 交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-customer-followup`，分支 `codex/customer-followup-ui`，基于 `d4a6d3ff`；主目录既有未提交改动未触碰。
- 客户跟进改用统一 OverviewMetricCard、Liquid Glass 面板、卡片内操作行与带图标的轻量任务操作；我的记录和异常意见接入 TableTools 的刷新、列显示、行密度与全屏。首次加载失败显示错误和重试，刷新失败保留旧数据；空态区分分类无待办与全部完成。
- 沟通截图接入 AppUpload：点击区域后 Ctrl+V、拖拽或选图上传，PNG/JPG/WebP、最多 9 张、每张 10MB；区域内允许带文字格式的截图，文本框继续正常粘贴文字。附件仍由 composer 管理，同步占位防连续上传超过上限，上传失败释放名额并明确反馈，关闭重开后旧响应不进入新记录。
- 验证：跟进/上传及表格视图 24 项测试通过，表格偏好断言通过；前端构建、增量约定和 diff 检查通过。构建保留既有包体积及 auth 静态/动态导入提示。Git 巡检 `--no-fetch` 已运行，仅代表本地远端引用快照。
- 浏览器只验证了模拟数据下的桌面统计筛选、操作栏、待办卡和跟进抽屉。真实 Ctrl+V 验收先遇虚拟剪贴板无数据，随后原生浏览器控制因无法可靠确定 URL 被工具安全检查终止；未绕过。系统剪贴板、窄屏、拖拽及表格工具实点仍未完成；上传和拖拽事件通过组件方法与 composable 组合测试覆盖，不等同于浏览器实测。模拟验收入口备份在下述截图目录的 `recovery/frontend/tmp/followup-preview/`，复验时复制到前端同名 tmp 路径即可；所有 API 为模拟，无真实业务写入。
- 桌面和抽屉截图：`C:/Users/windb/.codex/visualizations/2026/11/02/01a19aaa-65c7-7a92-bce4-03ce443f219b/followup-ui/`。用户已明确授权本次提交、合并到 main 并推送 origin；暂不部署。合并后清理本任务 worktree，保留模拟验收恢复材料与构建日志。

## 2026-11-02 最新 main 全局托管发布（Codex，已部署）

- 用户授权拉取最新 Git 并全局部署；固定远端 main `d4a6d3ff`，通过办公室受管候选 `deploy/deploy.bat` 完成 office-and-cloud 准备和激活，发布 ID `a1f0c51de2684d16a94be2c387fd77a3`。
- 两地后端 HEAD 读回一致，数据库 `214_sales_return_ledger → 246_domestic_followup`；发布及 schema writer 回执成功，26 项必需后检通过，五站 HTTPS 200。44 张新表齐全，1494 张既有发票 authority 无漏单/错配，交易策略维持 legacy_only。
- 出库调度恢复原 active/enabled，邮件 Worker 保留 inactive/disabled；主目录107个原有改动文件完整保留，静态/候选清理延后为独立维护。未纳管服务与终端不计入本次升级；未追加Git提交或origin推送。
- [发布记录](reports/2026-11-02-full-main-production-release-d4a6d3ff.md)；证据 `.deploy_state/full-main-release-20261102-d4a6d3ff/`。

## 2026-11-02 PK海报突出人均新签（Codex，Git交付，未部署）

- 工作区 `D:/MyProgram/commission-system-codex-pk-average`，分支 `codex/pk-average-poster`，基于 `eecd47c8`。用户要求4人对5人时按平均新签优胜，并查看海报如何在总数之外展示平均值。
- 已核对 `award_statistics.pk` 使用人均新签数→人均新签金额→人均月GMV判定，本轮不改业务优胜/奖金规则。在固定底图下方增加人均对比条，保留原总数、目标与进度；显示人数、两位小数的人均值及“总数÷人数”，并解释真实领先/同分破局指标。未再重绘人物底图。
- 183项奖项与PK海报测试通过，新增25/4胜过30/5、24/4与30/5持平、金额/GMV破局、异常/未开赛/已结束显示回归；视觉反馈后定点28项通过。离线覆盖两侧领先、持平、金额破局、异常、未开赛、结束及大数值；使用同一HTML与Node Playwright，不冒充Python截图链路验收。修正已达标状态文案、未开赛人均遮蔽和数字行高。增量约定与diff检查通过，Git巡检--no-fetch完成。模拟图在当前会话visualizations的 `pk-average/`，不含真实经营数据、不外发。
- 用户已授权本次提交、合并与推送，按本需求范围交付Git；最终引用以读回为准。本轮不部署，主目录其他未提交成果保留。

## 2026-11-02 出库单退货退款入口收纳（Codex，Git 交付，未部署）



- 工作区 `D:/MyProgram/commission-system-codex-outbound-return-menu`，分支 `codex/outbound-return-menu`。将出库单列表的“退货退款”移入每行“更多”菜单；保留原单据条件、权限指令和跳转，补齐仅有退货权限时的菜单显示条件。

- 验证：前端构建、增量约定检查及 diff 检查通过；出库列表/队列 13 项与退货 19 项既有回归通过（退货测试须启用 `--experimental-vm-modules`）；菜单结构及 6 种显示场景检查通过。未进行浏览器实点验收。

- Git 巡检 `--no-fetch` 已执行。本轮用户已授权本次调整的提交、合并与推送，并明确确认将 main 的 70 个既有未推送提交一并推送 origin。按钮调整提交 `f032c84a` 已合入本地 main，最终远端状态以 Git 引用读回为准。本次不部署。



## 2026-11-02 commerce-transition 合入后旧流程修复 B/C/D 批（Claude Code，分支 claude/commerce-legacy-fixes，已合入 main，未部署）



- 范围：回款发送人放宽与重试接手、超时锁死的人工解锁（开票/回款/出库同步/补货出库/预售运费与出库/回款删除放弃）、发送 claim 租约（180 秒）、软删除草稿释放发票号与截图、native 菜单按交易阶段显示、冻结订单的运维解冻流程（`docs/runbook.md`「订单办理权冻结」）。

- 已知风险：

  - 订单删除（order_remove）与取消订单（cancel-order）超时未决时，没有「放弃并释放」入口。订单在发出删除前已置为 `cancel_pending`，生产版本里该状态本来就挡住同一订单的推单、回款和出库，所以影响范围与改造前相同：只影响这一张订单，不扩散。需要恢复时按原删除/取消入口继续核验。

  - 预售运费 uncertain 的管理员重试只开放了 API（`POST /api/shipments/{id}/retry-freight`），生产版本里也没有前端入口，目前只能由管理员通过 API 或 Codex 操作。

  - 冻结订单只能按运维手册走维护工单解冻，系统没有解冻入口。

- 状态：已合入本地 main（未推送），未部署。回归基线：`-k "commerce or receipt or invoice or outbound or presale or shipping" --ignore=tests/portal_mysql` 21 failed / 48 errors（portal 测试元数据），均为 main 既有失败，零新增。



## 2026-11-01 战报推送时段与 PK 名单（Codex，名单已保存，代码未部署）



- 用户确认年度奖周一至周五09:00/16:00、PK奖09:01/16:01（北京时间）；刘婷退出PK，一组4人/目标24/基础400。线上战报ID3通过设置保存，版本2→3，22:26:44审计核对其余9人及规则不变；未外发消息。

- 工作区 `D:/MyProgram/commission-system-codex-battle-awards-nov`，分支 `codex/battle-awards-nov`，本轮已获合并与推送授权，仅交付本需求 Git 变更、不部署；最终引用读回为准。实现独立调度及重试、旧账本去重、暂停策略继承、配置文案、4人预设、两张去除刘婷的底图及姓名数字覆盖层；按后续反馈修正罗馨瑜的头型、五官/眼镜比例和过度倾斜。

- 225项奖项/海报测试通过；最终调度及运营中心52项通过，合计277项不同测试；前端构建、增量约定、diff检查通过；独立审查已修复问题。三种完整海报以合成数据离线渲染、9人对位无溢出/外部请求。Python环境缺Playwright，图像验收使用同一HTML+Node Playwright。

- 线上新时间和底图仍待授权发布；办公室入口未登录，cloud页面配置状态不能代表单活调度器。详见 [交付记录](reports/2026-11-01-battle-awards-schedule-roster.md)。



## 2026-10-31 内贸客户跟进一期（Claude Code，待部署）



- 工作区 `D:/MyProgram/commission-system-followup`，分支 `claude/domestic-followup`；迁移 `246_domestic_followup`，接在 `245_commerce_transition` 之后，仅新建 8 张表（见 database.md）并种三个 `sys_dict` type 初值，不改既有表，非破坏性，不需要冻结写实例。部署只走 `deploy\deploy.bat`，由它统一执行迁移；Scheduler 单活，3 个新任务（每日汇总 + 两次补发、紧急异常推送、每日维护）只在办公室 scheduler 实例上跑。

- **部署后亮哥要在后台做的事**：

  - 角色管理页给业务员分配 `domestic_followup:read` / `domestic_followup:write`，给主管分配 `domestic_followup:read_all`，给管理员分配 `domestic_followup:admin`。**已登录用户要退出重新登录**才拿到新权限（权限在登录令牌里）。转交选人只列持有 `domestic_followup:write` 的在职用户（超管视同持有），没分配的人搜不到、也转不过去。

  - 工作台右上「跟进设置」里设置紧急异常接收人（`urgent_receiver_user_ids`）；不设则紧急异常只记日志、不推送。**接收人必须持有 `domestic_followup:read_all`**（或超管），否则保存会被拒——没有全部范围的人点开推送看不到客户。

  - 同一弹窗里配置**兜底负责人**（`fallback_assignee_user_id`）：客户无归属且发货经办人已停用时，收货回访交给他；不设则这类回访只记日志、不生成。

  - 确认生产 `DOMESTIC_REVIEW_NOTICE_BASE_URL` 指向业务员实际使用的站点（推送里的「打开跟进工作台」链接用它拼）。

  - 两个 preset 启动时自动绑定与发票截图导入相同的视觉模型（`TeamRouter-Chat` / `claude-fable-5`，不退回其他 provider）；若该 provider 未启用则不会自动建 preset，需在 AI 管理页手工建并绑定视觉模型。

  - 后台 AI 整理/截图 OCR 走独立线程池，**并发上限 3**；超出的排队，前端最多等约 150 秒，没整理完会提示稍后从「我的草稿」继续。

- **已知未做 / 一期简化**（详见 module-notes.md「内贸客户跟进」专题）：列表与时间线有 N+1 查询；未绑定截图的物理文件不清理；AI 整理中用骨架屏代替分阶段进度文案；时间线不展开 OCR 文本，只给原图按钮；工作台没有搜索与筛选；决策台画像接入、小程序/微信 Agent 录入、历史 Excel 导入三项留到二期。

- **已知测试环境问题（与本分支无关）**：`tests/portal_mysql/conftest.py` 在收集阶段报 `INTERNALERROR`，跑后端全量测试要加 `--ignore=tests/portal_mysql` 绕开，否则整个收集会被拖垮。



## 2026-10-30 外贸退货单（Codex，Git交付，未部署）



- 隔离目录 `D:/MyProgram/commission-system-codex-sales-return-design`，分支 `codex/sales-return-design`，基点 `ecfba4b7`；[设计契约](requirements/2026-10-30-sales-return-order-design.md)、[实施验收记录](reports/2026-10-30-sales-return-implementation.md)。本轮按用户授权提交、合入 main 并推送 origin，不部署、不执行生产迁移；最终 Git 交付状态以引用读回为准。

- 完成客户/已出库外贸订单/精确原产品行选择、退货或仅退款、草稿预览生效、不可变本地负数回款、净应收、当期GMV与原人员原比例提成扣回；实际现金付款证据和反向更正独立保护。用户例1000/实收600整退为GMV-1000、回款-600、未收减免400，零现金不生成假回款。

- 预售按原批次实收本金退款；剩余合法收款和后批发货使用净资金投影，原报价/应用/回款原值保留。后批已用信用与冻结退货来源不能再次退款或不合法冲销。合法先出库零实收支持D>0/R0；超净债权未收预登记必须核对原款。缺历史计提证据待核对，禁止套用现人员。

- 实收及分次续检已实现；**权威入库接口未接通，不自动增加可售库存**，页面明确待权威入库接入。首期无内贸、无小满负回款外发。

- Chrome实际验收已完成整退、统一回款、Q4提成、收货与两次检验、窄屏和保存关闭保护。前端25回归通过、build通过；扩大后端2393通过/18失败/3跳过，18失败在原HEAD独立导出全部复现。最终核心201通过，末次独立复验54通过，真实MySQL并发7通过，独立代码审查无剩余阻断；各组部分重叠，完整口径见验收记录。

- 新迁移214（8表及synced_payment.source）已在独占本地MySQL验证，不对共享RDS执行。严格增量约定及diff检查通过；Git巡检 `--no-fetch` 仅本地快照，其他任务未动。停止旧预览进程和清理本次隔离测试目录被自动审批拦截，均未执行；本地验收使用4323/4324新端口，临时材料保留。



## 2026-10-30 出库单按实际订单业务员过滤（Codex，Git交付，未部署）



- 分支 `codex/outbound-order-scope`，基点 `7b5fdd0b`；本轮按用户授权提交、合入 main 并推送 origin，不部署。无迁移及生产写入，原主工作区未提交改动须保留；实际 Git 交付状态以引用读回为准。

- 移除客户历史订单授予其他出库单访问权的规则；正式单按明细实际关联订单业务员及同客户过滤。订单镜像缺失时保留同一订单的成功首推核验，已有镜像实际归属优先。队列预览同步口径，防止旧本地归属的任务重新冒出。

- 共用范围覆盖出库列表/详情/打印/Word、库存、看板及继承范围的验货/媒体；缺关联不放行、缺关联列报错，全量权限不变。用户案例 93851 通过只读实库候选查询验证：宋化通 0 条且详情拒绝，罗馨瑜及全量范围各 1 条且详情可见。核心回归 79 通过；扩展出库/验货 595 通过、3 项失败均在未修改基线独立复现。独立审查发现并修复旧本地任务再现边界，最终复审通过。约定检查、diff 检查及本地 Git 巡检完成。见[验收记录](reports/2026-10-30-outbound-order-scope.md)。



## 2026-10-30 外贸回款截图改为选填（Codex，Git交付，未部署）



- 用户已授权本次提交、合入main并推送origin，不部署；仅交付本任务改动并保留主目录既有未提交成果。最终Git状态以引用回读为准。工作区 `D:/MyProgram/commission-system-codex-receipt-sync-message`，分支 `codex/receipt-sync-message`。只读核验订单 1528「李宝珠261005」：ready/not_synced，总额 USD 3184.63；回款草稿 USD 2939.48、日期/方式已填、截图为空，无执行令牌、小满订单号、推单日志或回款记录。未修改生产业务数据，未执行推单。

- 用户随后明确取消截图必填：统一放开订单同步、自动回款生成/发送、手工补登记、汇总回款、预售发货附带回款和已生成自动回款截图编辑。前端标注选填，汇总/发货未确认提交恢复记录允许空截图。创建可省略附件，修改必须显式传附件列表，`[]` 才表示清空；原文件与审计保留。非空截图的权限、归属、文件完整性、最多5张和去重校验继续执行；金额、日期、方式、资金占用、执行权和幂等保持原规则，无需迁移。其余明确回款校验继续通过 `ReceiptSyncBlocked` 展示安全提示，未知错误仍脱敏。

- 本轮相关后端 235 项通过，另新增2项修改必须显式选择附件的Schema回归通过；前端36项通过，最终前端构建、增量约定、diff空白检查通过。无图自动生成/投递、手工及汇总幂等、清空截图后旧图403/404边界和金额保留均有隔离验证。Chromium mock验收五场景通过：订单补登记、汇总回款、预售发货附带回款无截图实际POST，以及新版/旧版清空最后截图的实际PUT，截图选填且无必填星号，无页面异常；证据在 `frontend/tmp/optional-receipt-proofs/`，临时Vite已停止。独立审查发现并已修复汇总/发货恢复记录遗留限制和修改省略附件误清图风险，终审无阻断。前一轮扩大到未修改保存校验文件时有4项基线失败（fixture的inspection_requirement=None），以HEAD原业务模块复验确认，与本次无关，未扩大修复。测试均为隔离SQLite/替身，未调用真实Provider。`git_sweep.py --no-fetch`仅核对本地快照，不处理其他任务分支。本轮仅Git交付，不部署；该订单的缺截图拦截需本次规则上线才会解除。



## 2026-10-29 验货单上传物流单改为弹框录入＋自动关联（Claude Code，已提交 main，未推送，未部署）



- 需求：验货单列表操作列直接「上传物流单」，弹框复用运单上传页（OCR/手录/去重），按订单客户预填收件人与国家；保存同时进入物流跟踪并关联验货单。原实现要求先去运单上传页录入，再回抽屉手填运单号+物流商代码，且关联校验依赖 PC 上传从不写入的 `source_image_url`，PC 录入的运单实际关联不上。

- 后端：新增 `app/shipping_inspection/shipment_link_service.py`（预填口径、入库前置校验、录入后关联）与 `GET /records/{id}/shipment-prefill`、`POST /records/{id}/shipment`；原 `PUT /records/{id}/shipment` 保留作「关联已有运单」。去掉关联与客户门户发货可见性中的运单图片门槛（行为变化：员工关联的手录运单会在客户门户展示）。列表返回 `shipment` 简要信息。无新迁移（沿用已上线 212 的 `shipment_tracking_id/shipment_version`）。

- 前端：运单上传表单抽成 `tracking/components/WaybillUploadForm.vue`，独立页与验货单弹框共用；列表新增「物流单号」列和操作列按钮（需 `tracking:write` + 验货单 write/admin），详情抽屉改为展示+同一弹框入口。顺带清掉 `WaybillUpload.vue` 的 UI 债务基线条目。

- 对抗性审查后补：关联已有运单前核对接口 `shipment-candidate`（范围外不给必败按钮、收件信息不一致警告）；关联失败自动刷新版本号；预检/关联放线程池避免行锁等待卡事件循环；补齐路由兜底异常日志与 `upload_service` 吞异常的 print；预填降级不再二次查库；国家不再用档案国家代码。只有 `tracking:read` 的用户失去关联入口，属有意收紧。

- 验证：前端构建、`check_conventions` 增量通过；`test_shipping_shipment_link.py` 16 项 + 验货/物流跟踪相关共 121 项通过，门户 19 项在无 `.env` 的隔离副本通过。未在浏览器里实际点过弹框（本机未起后端，起后端会连共享库）。



## 2026-10-29 目标设置与绩效看板优化（Codex，Git 交付，未部署）



- 分支 `codex/perf-goal-ui-clarity`，工作区 `C:/Users/windb/.codex/worktrees/inspection-board-ui/commission-system`。用户已确认预览效果，授权本次优化提交、合入 main 并推送 origin；仅交付本次相关改动，不部署，保留主目录其他未提交改动。最终 Git 状态与保护文件恢复以引用回读和 SHA256 校验为准。

- 目标页按真实指标筛选战队行，允许有效未设目标成员录入，保留未绑定/归档/权限限制；目标草稿支持取消、放弃及保存后切换，写入中拦截离页。修正月度季度槽位、覆盖值明确清除、拆分预览跨季度合并/参数失效，保留服务端计算与留痕。

- 看板明细继承对象和周期日期，区分当前分析与权限内全员/本队对比；角色默认范围与服务端一致。新增向后兼容只读 `listed_only` 参数，默认 false，仅为公司默认明细收窄到有年度目标人员。修正空信封及比例显示单位，不改金额/人数/百分点计算。

- 首列/表头固定、校验短摘要与差异定位、保存栏可达；时间图及成员明细按需展开，累积/单期切换共用趋势区域；失败和真实空态分离。

- 后续两轮：明确完成率与零/空目标、将 pp 和双重负号改为直白百分点说明，指标口径按需展开；冲刺提醒区分空提示与无法判断。人员本地查找保留全队小计、全量校验/保存/草稿保护，补齐查找键盘定位和排序方向语义；合计差异为提示色，无效输入仍阻止保存；窄屏图例和触控目标收尾。未改后端、指标公式或权限。

- 验证：后续两轮后的 45 项相关前端 Node 测试、构建、严格增量约定、diff 空白检查通过；第一轮的 33 项 SQLite 内存后端测试通过，后续两轮未改后端；Impeccable 本次目标静态检测无发现。保留既有大分包和 SQLite 日期适配弃用警告。独立审查问题均已修复并定点读回；真实组件 Playwright 覆盖草稿三种选择、写入延迟、指标/日期/单位契约、空态错误、admin/captain/sales 权限、1440px/390px、首列固定、保存可达、图表切换与窄屏刻度，无页面运行错误或文档横向溢出。

- 后续两轮浏览器补测：零/缺目标、130% 完成率和负百分点、未知/零工作日进度、未来周期、查找隐藏草稿的保护与全量保存、全队小计不变、查找 Enter/Escape、键盘排序 aria-sort、reader/归档只读、1440px/390px 均通过。截图及实际回归证据以 `frontend/tmp/perf-goal-review/browser/after-rounds-*` 保存；既有 v4/baseline 证据保留。

- 已打开独立可见浏览器窗口的两个预览页签：`http://127.0.0.1:4319/tmp/perf-goal-review/index.html?view=target` / `?view=dashboard`。预览使用合成数据，模拟写入仅存内存，服务端/浏览器阻断真实 API 与外部请求；不代表生产验收。截图/回归脚本保留在忽略目录 `frontend/tmp/perf-goal-review/`。4319 服务 PID 37668，预览控制 PID 52540，用户关闭浏览器窗口后控制进程退出；旧 4317/4318 未动。



## 2026-10-29 Impeccable 按需接入规则（Codex，Git 交付，未部署）



- 将主目录已有的 Impeccable 项目适配规则单独纳入版本管理：`DESIGN.md` 是唯一维护来源，`CLAUDE.md` 13.5 只添加指针；保留已有设计体系、各前端 token 与组件、Emil 动效要求及业务权限边界。

- 按问题选择评审、强化边界或简化方法，复用现有检查和已取得的证据；不默认串联全套命令、初始化档案、重写设计规范、强制评分/追问、自动启用 Hook 或增加审批与 CI 门禁。技能缺失时继续既有流程。

- 用户授权本次独立提交、合入 main 并推送 origin，使后续从最新 main 创建的工作区继承规则；第三方技能仍按用户级安装，不复制进仓库。本次只交付规则和交接记录，不部署，保护主目录其他未提交改动；结果以 Git 引用及恢复校验回读为准。

- 验证按纯文档范围检查规则唯一性、引用锚点、内容边界与严格增量约定；不运行无关构建或业务/数据库操作。



## 2026-10-29 出库筛选恢复与快捷导航（Codex，Git 交付，未部署）



- 工作区 `C:/Users/windb/.codex/worktrees/inspection-board-ui/commission-system`；分支 `codex/list-state-quick-navigation`。用户已确认预览效果，授权本次提交、合入 main 并推送 origin；仅交付本次筛选恢复与快捷导航改动，保护主目录其他未提交内容，不部署。最终状态以 Git 引用回读和保护文件校验为准。

- 出库列表新增已生效条件文字回显、逐项移除及 URL 筛选/分页/排序恢复。未提交草稿不参与分页、刷新或条件移除请求；移除一项保留其他草稿。URL 为历史恢复依据，现有页签沿用完整地址；问题单跳转保留原业务入口。

- 顶栏新增 `Ctrl/⌘ + K` 页面快捷导航，复用现有 Element Plus、导航配置及 route/menu/group 权限交集；侧栏共用同一过滤源，支持实时撤权和点击前再检查。

- 验证：相关 36 项 Node 测试、前端构建、严格增量规范检查、diff 空白检查通过；Impeccable 新增 UI 组件静态检测无发现。独立审查发现的空历史地址被缓存条件覆盖、移除条件丢失其他草稿已修复并加入回归；排序列隐藏后再显示会同步方向，摘要可读且可清除。构建保留既有大分包警告。

- 真实组件 + 隔离模拟 API 浏览器验证覆盖 URL/刷新/前后退/问题链接、草稿隔离与单次请求、快捷键/焦点/实时撤权、错误空态。390px 弹框宽 366px，左右各留 12px；隐藏/恢复排序列不新增请求，移除排序保留草稿且只读一次。预览入口 `http://127.0.0.1:4318/tmp/list-navigation/shipping/outbound`，辅助文件在忽略目录 `frontend/tmp/list-navigation/`；预览已补正式 app.css，页面及模块 HTTP 200；最终样式复看时浏览器控制超时，应用内打开请求排队，尚未确认自动显示。业务写操作与生产验收不在本次范围。Git 巡检已运行 `--no-fetch`，仅本地引用快照。



## 2026-10-29 发货检验看板第一轮视觉简化（Codex，Git 交付，未部署）



- 独立工作区 `C:/Users/windb/.codex/worktrees/inspection-board-ui/commission-system`，分支 `codex/inspection-board-ui`，基点 `53a98a52`。用户已确认本地预览效果并授权本次提交、合入 main 和推送 origin；交付只含看板模板 / 局部 CSS 与对应设计说明，保留主目录其他未提交改动。Git 完成状态以提交和远端引用回读为准，不部署。

- 收敛行装饰：取消侧边色条、持续发光、行入场与随机头像色；保留业务标签和超时 / 大单语义色。顶部统计、今日成果改以读数为主，删除重复环图 / 分段条 / 工作量小格，完成率保留原计算。单号列更宽，表头和数字对齐，长数字自适应字号，长单号 / 姓名保留完整提示。

- 验证：现有看板逻辑 7 项通过；Vue 模板编译与源码对照确认统计 / 金额 / 分页计算、纯逻辑、运行态 composable、七天图表、全局 token 及新签提醒模板保持原样。浏览器用实际组件 + 隔离模拟 API，1366×768 / 1280×720 的常态、长单号 / 姓名、百万件数、三标签、十行、空态、读取失败、新签弹框关闭及轮播置顶通过；1920×1080 只做 DOM / 缩放坐标核对，浏览器截图裁切限制不作为完整截图通过证据。未接入生产数据，不代表仓库远距离业务验收。

- 读取失败提示遮挡顶部部分标题在改版前同样存在，本轮未扩展处理。临时验收夹具在 `frontend/tmp/inspection-board-ui/`，构建和检测证据在 `tmp/inspection-board-ui/`，不进入业务源码；最终前端生产构建、严格约定检查、差异空白检查与 Git 巡检（`--no-fetch`，本地引用快照）通过；Impeccable 定向检测 0 项。构建保留既有大包体提示；本地预览已按用户要求重新打开（仅模拟数据），完整结果在 `tmp/inspection-board-ui/validation.json`。



## 2026-10-29 出库单打印历史单据按已提交展示（DSH，已合入 main 并推送 origin，未部署）



- 需求：出库单打印页中出库日期早于 2026-10-01、当前「未检验」的出库单统一显示「已提交」。用户确认只改显示，不补建验货单记录。

- 生产只读核对：符合条件 5838 张（2025-03-28～2026-09-30；2025 年 65 张、2026 年 5773 张）；13 张草稿、431 张已提交保持真实状态。同日用真实队列查询只读复核：分界前 已提交 6212 / 检验中 12 / 未检验 0，口径生效。

- 实现：`app/shipping_inspection/constants.py` 的 `LEGACY_OUTBOUND_BEFORE` 是唯一分界；列表返回 `status=submitted` 并附 `inspection_legacy=true`；`inspection_status` 筛选和排序同口径（`list_sort_service`）；看板待检队列排除历史单。已有验货单的单据（含草稿）仍返回真实状态。验货单列表/照片/PDF、发票详情实际出库进度不受影响（发票侧仍按 `not_inspected` 计算）。

- 验证：新增 `tests/test_shipping_legacy_inspection.py` 12 项通过；发货检验/出库/发票详情相关共 527 项通过（`test_outbound_invoice_sync.py::test_invoice_sync_followup_rejects_another_users_invoice` 在基线 `53a98a52` 同样失败，与本改动无关）；前端生产构建通过。



## 2026-10-28 仓库发货检验看板（Accio，分支待合并，未部署）



- 分支 `accio/inspection-board`，独立worktree。新增全屏页 `/shipping/board`（菜单：发货检验 → 发货检验看板，沿用 `shipping_inspection:read/write/admin`，数据范围同出库单列表，无 read_all 只看本人绑定客户）与只读接口 `GET /api/shipping-inspection/board`；无迁移、无写操作。

- 待检：最近30天创建、检验未提交的 OKKI 镜像出库单（草稿标「检验中」，本地推单任务不计）；排序新签（最新在上）> S > A > 其余（等待最久在上），优先单固定，普通单10秒翻页。新签/详检/客户等级与出库打印同口径（明细订单精确关联+同客户校验）；客户名前3位脱敏。

- 今日：按北京时间提交日统计出库单/产品件数/客户数，订单金额取 `okki_orders.amount_usd` 按订单去重，缺金额的订单单独计数不猜；近7天柱=单数、线=件数；完成列表为单号-客户-业务员-提交时间-检验员（`submitted_by`=实际操作人）。完成率=今日完成/(今日完成+当前待检)。

- 新签弹框：30秒轮询，新出现的新签单弹全屏框（20秒自动关闭/点击关闭，多单排队）并提示音；已见列表存浏览器 localStorage，首次开机只弹30分钟内生成的。浏览器需允许该站自动播放声音。

- 验证：后端看板6项（含北京00:00跨日、服务器非东八区、拆单金额去重、权限/无绑定422）+发货检验相关共41项通过；前端逻辑7项、生产构建、增量约定检查通过；mock接口驱动真实组件在1920×1080与1366×768截图核对，控制台无错误、无溢出。`git_sweep.py` 需 tzdata，已用后端 venv 运行。



## 2026-10-27 订单明细分组与最新 main 全局发布（Kimi，已部署）



- 分支 `kimi/invoice-item-groups` 提供持久化明细分组、自定义名称、全部/分组视图、当前组新增/复制/Excel 粘贴、跨组移动及空组删除；已加入出库单的行显示出库与部分/实际发货状态。分组仅用于展示，不改变金额、库存、出库、打印导出、门户或 OKKI 同步。功能提交 `e962b982f5d59180660bf6add4ade290eb95d8dc`，迁移文档修正及最终发布版本 `081b7879cbfc489027ac3bafae86c862cb8e6053`，已合入并推送 main。

- 最新主线原有 `206`–`208` 已先集成，本期迁移顺延为 `209_invoice_item_groups`，接 `208_invoice_inspection_photos`；历史产品行按订单与创建日生成稳定分组，配件不归组。办公室统一 `deploy/deploy.bat` 固定候选预检及正式发布均成功，回执 `MANAGED APPLICATION RELEASE COMPLETED`，scope `office-and-cloud`、schema `209_invoice_item_groups`、`deferred=[]`，出库 timer 恢复原 active/enabled；静态与候选保留清理仍按受管维护入口 deferred。

- 验证：本期及迁移链后端 41 项、前端 140 项、生产构建和隔离浏览器全流程通过。合并后较大回归为 867 passed/11 failed，其中 9 个 `inspection_requirement` 失败在干净 `4154ae82` 同样复现，另 1 个为既有 `unique_id="line-1"` 严格回读夹具失败；未将这些主线基线问题夹带为本期修复。

- 生产独立核验：办公室 HEAD `081b7879`、health ok/database connected、`alembic current=209_invoice_item_groups (head)`；北京 health ok/database connected，`ark-backend` 与出库 timer 均 active。`leshine.cloud` 与 `leshine.work` 首页 SHA256 均为 `f4cf006ac33fa0c5c58ddd8d199324bf04b78c0b6c46616c605b446ddf6f3c47`，与本地候选一致；两站主 JS 摘要一致并引用 `InvoiceManage-9DNhVD5B.js`。PM 与客户门户均 HTTP 200。未纳管独立服务、APK、小程序与浏览器扩展安装不属于本次全局应用发布范围。



## 2026-10-27 订单检验要求与出库打印标记（Codex，Git交付，未部署）



- 分支 `codex/invoice-inspection-requirement`，独立工作区；新旧发票录入在小满标记下增加必选单张/明细检验照片，默认随新成交属性、手动修改优先、保存重开保留。出库打印右上角独立加粗大字显示“新签”“拍摄明细照片”，Word同步。

- 新迁移 `208_invoice_inspection_photos`；隔离SQLite验证存量回填、数据保留和单head，未执行共享/生产迁移。旧关联任务快照与原命令恢复保持严格内容/身份校验；历史NULL新签按明确成功推单证据识别。

- 后端117项、前端25项、生产构建、增量约定及差异检查通过；Edge隔离桌面/手机表单、保存回读、键盘和四种打印组合通过，页面异常0。独立审查问题均已修复并复核。用户已授权提交、合入main并推送origin，最终以Git引用回读为准；未部署。主目录无关改动按SHA256备份保护；见[验证与预览](reports/2026-10-27-invoice-inspection-requirement.md)。



## 2026-10-27 验货单查看超时（Codex，Git交付，未部署）



- 分支 `codex/inspection-view-timeout`，独立worktree；用户已授权提交、合入main并推送origin，最终状态以Git引用回读为准；未部署。用户确认所有单据；线上1006/1002详情200，约3MB原图跨办公室/新加坡/北京链路在前端60秒超时前只收到约半张，原照片墙还等待整组下载后才显示。

- 增加同权限媒体预览 `preview=true`（640像素JPEG），3并发逐张显示、单张失败重试；点击才取原图，切单/关闭取消并回收URL。原件、打印/PDF、验货状态及权限不变。大图先缩后校正方向，图库打开时冻结顺序，避免内存放大与当前照片跳变。

- 相关后端回归47项、最终预览7项、前端20项、生产构建及约定检查通过；Edge隔离验证6条交互路径、390px布局及页面异常0，独立复核通过。Git巡检已运行（`--no-fetch`，本地引用快照）。具体证据、环境与交付边界见[报告](reports/2026-10-27-inspection-view-timeout.md)。



## 2026-10-27 内贸发货批次取消（Codex，Git交付，未部署）



- 用户已授权本次提交、合入 main 并推送 origin；主目录无关改动按 SHA256 备份保护，最终交付以 Git 引用回读为准，不部署。

- 分支 `codex/domestic-cancel-batch`：交付对账新增取消批次按钮和确认提示，恢复可发件与原订单状态，保留已取消清单及件号/操作者/北京时间快照，不退订单款；已收货、存在任何核销关联或订单已终止/失效时拒绝取消。

- 确认收货只记交付事实，不扣客户余额；订单正式生效/价格审核通过时扣款，批次调价不修改原订单账本。新增回归验证收货重复请求、取消和重发均不重复记账。

- 迁移 `206_domestic_shipment_cancel` 增加三个可空审计字段，旧批次无回填，单一 head；未执行共享/生产迁移。取消与收款按客户行串行，退款计数不锁批次；原单条发货入口按取消次数换发货周期键，支持倒序取消旧批次后重发。

- 后端相关回归 165 项通过；前端选择测试4项和构建通过。Edge隔离验收覆盖取消确认/保留、历史及汇总恢复、CSV导出、同件重发与390px操作，页面异常为0。独立审查发现的锁顺序与原入口幂等边界已修复并复核通过。验证详情见 [报告](reports/2026-10-27-domestic-shipment-cancel.md)。



## 2026-10-27 内贸创建发货批次列顺序（Codex，Git 交付，未部署）



- 分支 `codex/domestic-shipment-columns`；创建发货批次列表将“本次发、订单单价、本批单价、本次金额”紧接“产品规格”，后接“下单、完工、已发、可发、具体件号”。只移动列声明，保留输入绑定、金额计算、选择和排序逻辑。

- 验证：前端构建、现有发货选择/状态测试 5 项、增量约定检查与差异空白检查通过；模板解析确认 15 列定义和脚本内容均保留，仅列顺序变化。未连接生产创建发货批次。Git 巡检已运行（`--no-fetch`，本地引用快照）。

- 用户已授权本次提交、合入 main 并推送 origin；主目录无关改动按 SHA256 备份保护，最终交付状态以 Git 引用回读为准，不部署。



## 2026-10-27 普通订单同步后的出库延续（Codex，三张生产单已更新；Git交付，未部署）



- 已按授权更新原出库：`Tessie-KC-1003 / 1407`、`Tessie-KC-1004 / 1415`、`田雯261011 / 1379`。每张仅一次实际出库 POST，分别回读后再独立进程全量核验；订单、回款和首次出库任务不变，方舟镜像已更新。田雯单并发上传的三张旧照片保留并失效，验货草稿需要仓库补验。

- 根因：订单 commit 后 ORM 失效，跨阶段读取 `invoice.id` 隐式重开事务，被出库的新事务授权入口拒绝。修复冻结身份及提交回执恢复结果；出库409/503单独返回待核对，401/403/404仍拒绝，返回前重新授权，未知发送不重发。

- 分支 `codex/invoice-outbound-followup`。无新迁移；用户已授权本次提交、合入main并推送origin，最终状态以Git引用回读为准；未部署。独立审查无阻断问题，测试使用独占隔离 MySQL，明细与执行证据见[处理报告](reports/2026-10-27-invoice-outbound-followup.md)。六文件去重274项通过，6项既有规格差异在未修改HEAD上全部复现；新增全链6项及延续权限51项全过，未宣称全量全绿。

- `check_conventions.py`、`git diff --check`通过；`git_sweep.py --no-fetch`已运行，仅表示本地引用快照。自动审批策略拦截已结束测试数据库目录清理；临时数据库、维护备份及日志保留，未绕过拦截。



## 2026-10-27 38色现货选色工具发布完成（Codex，北京专项）



- **已部署版本**：`55d3bc5f60f50c3d116c23985c1a03a626774d1f`，线上 Git 检出干净；方舟主前端制品 `65998d1f1e742ba192c5540852d0674868fc7b63769c3b3bb6609f10834e428c`。`leshine.cloud` 与 `www.leshine.cloud` 首页 SHA256 均匹配候选；公网 JS 含“38色现货选色工具”和正确 URL，服务端/静态权限清单绑定候选并沿用库存色块图分组权限。侧栏原有外链组件使用 `target="_blank"` 和 `rel="noopener"`。

- **选色站已上线**：`https://color-guide.leshine.cloud/`，制品 `977b8678ef72ff13358cabacc9406bca6d95ddea8388e9ffec32b3033c563b67`，86 个文件公网逐一 SHA256 匹配；证书覆盖子域名，有效至北京时间2027-01-25 08:39:29，既有自动续期已启用。原网站内容保持不变。

- **验证**：专项隔离测试34过、既有导航前端测试18过、构建/约定检查通过；Nginx语法通过（保留既有IP站点protocol options警告）。北京API PID `1076912`、启动时间2026-10-26 11:39:27未变，`/health`为ok/database connected。无数据库迁移、无后端重启，办公室/新加坡未发布。

- **浏览器边界**：首页已加载并展示38色；后续计算机工具因无法可靠识别当前浏览器URL而硬性中止，未绕过限制，搜索/选择/导航实际点击不宣称已实测。服务器制品及既有组件的新标签页配置已核验。

- **Git交付**：代码在 `codex/color-guide-site`，已通过受管bundle部署；随后用户授权将本次源码、部署支持与发布记录合并推送。此次Git整合保持上述线上版本，不重复部署；主目录无关改动按SHA256备份保护。

- 证据：本任务 `.deploy_state/color-guide/{site-current.json,public-verification.json,navigation/result.json,navigation/public-readback.json}`，服务器 `.deploy_state/color-guide-{site,navigation}/` 保留配置/源码恢复记录；操作见 [选色工具部署](../deploy/color-guide.md)。



## 2026-10-27 38色选色工具与方舟入口（Codex，静态站已上线；导航候选待切换）



- 用户授权将指定 v11 静态站部署到北京 `color-guide.leshine.cloud`，并在方舟“库存色块图”下新增“38色现货选色工具”，新标签页直开。源 ZIP SHA256：`4292d862ff2efd24d477daf30d411f459f4c0c360a7673c4e6c0d9f7b6e21cef`。

- 已通过 `deploy.bat --color-guide-site` 发布 86 个静态文件、独立 HTTPS 证书与 Nginx 站点；公网逐文件 SHA256 全部匹配，38 个颜色和 76 张使用中的图片完整。HTTP 转 HTTPS；API/隐藏文件/未知路径 404；既有 certbot.timer active/enabled，沿用续期 reload hook。

- 导航候选基于当前北京后端和主前端共同基线 `d6e56d82e6eef2d76744069c22b3a76dcdb26f45`；仅增加外链及生成权限清单，沿用 colorwork 分组任一权限。受管专项采用干净 Git bundle 候选与静态切换，避免生产脏文件阻断后续发布；不迁移数据库、不重启 API，不发布办公室/新加坡或其他本地主分支功能。

- 网站测试 14 项、导航既有前端测试 18 项通过，方舟构建成功；静态发布 Linux 专用单测在 Windows 跳过，不冒充执行通过。部署方法与回执位置见 [选色工具部署](../deploy/color-guide.md)。网站浏览器首页已加载并显示38色；后续点击因计算机工具无法可靠识别浏览器URL而中止，不计为交互验收通过。

- 此准备记录保留为历史；最终导航切换结果见上方发布完成记录。代码整合按随后用户的合并推送授权执行。



## 2026-10-27 客户门户登录页透明白字 LOGO（Codex，Git 交付，未部署）



- 分支 `codex/portal-login-white-logo`；登录页左上角改用仓库现有透明白色 LeShine 图片，复制至门户独立资源目录，保持 144px 显示宽度与原始比例。共享 BrandMark、申请/激活及登录后页面不变。

- `npm --prefix frontend-portal run build`、增量约定检查通过；Git 巡检已运行（`--no-fetch`，本地引用快照）。桌面 1440px / 手机 390px 的构建预览核对白字、透明背景、图片加载、表单和申请入口，无横向溢出或页面异常；仅以拦截的未登录会话响应展示页面，未提交真实登录或申请。

- 预览截图及检查结果保留在本 worktree 的 `tmp/portal-login-white-logo/`。用户已授权本次提交、合入 main 并推送 origin，最终以 Git refs 回读为准；不部署，线上只读核对仍使用原黄底 `logo.webp`。



## 2026-10-26 田雯261011 原单恢复与绑定参数契约（Codex，生产数据恢复；代码未部署）



- 用户授权将发票 `1379` 绑定既有小满订单 `26917 / 105885072282767` 并生成出库。已按完整实时证据恢复原绑定和两行 UID，保留原超时 unknown 事实及审计，未重新 POST 订单。

- 正常出库任务 `896` 已完成，尝试次数 1；回款意图 `439.89 USD / Other` 未改写或发送。原始备份和回读证据在主工作区 `tmp/maintenance/recover-1379-20261026-105450/`。

- `codex/invoice-bind-recovery` 修复门户 ID / 底层订单号参数错配引起的 500，并保留列表入口订单号。新增契约测试通过；相关回归及已核对基线失败见[报告](reports/2026-10-26-invoice-1379-recovery.md)。用户已授权提交、合入 main 并推送，最终以 Git refs 回读为准；本次不部署。

- 已实现自动 GET 原单核对：60 秒调度、新版本库存单首次推送、原租约过期后最多三轮，次数持久化；完整有效列表、原发送时间窗和全部商业/归属资料一致才恢复。原出库意图与当前开关同时允许才入队；回款意图不变。历史缺证据、生产半成品和资料冲突仍待人工核对。此能力尚未部署。



## 2026-10-26 PI导出隐藏中文内部型号（Codex，Git交付，未部署）



- 员工端 `leshine_pi` Excel/PDF 的 Product 列不再附加含中文的整段内部型号（如 `B3天才发帘（帘宽12″）`），保留英文产品名、纯英文型号、卷度、折扣和金额；不改原发票/订单数据，客户已发布PI快照路径不变。

- `tests/test_pi_template_export.py` 15项通过，覆盖两种格式、混合/纯中文型号移除、英文型号保留和源数据不变；独立审查通过。样例及可视核对图在 `tmp/pi-english-model-20261026/`。本次已授权提交、合入main并推送origin；未部署。



## 2026-10-26 内贸数量终止、整单跳过与完成状态（Codex，Git交付，未部署）



- 分支 `codex/domestic-termination-skip`，独立 worktree `C:/Users/windb/.codex/worktrees/domestic-termination-skip/commission-system`；用户已授权本次提交、合入 main 并推送；功能提交 `bce2c594`；集成验证已完成，最终 refs 以交付回读为准。未部署，主目录既有改动按备份与逐文件校验保护。

- 明细终止支持选择未发货数量，按原成交价差额退款；保留真实工时、发货与单件审计。已终止码不可复用，普通加量及整单/单件打印支持非连续编号；有终止记录的明细禁止硬删。网络失败后关闭重开弹窗也保留原请求号。

- 详情新增“一键跳过全部工序”，沿用 `domestic_skip:write`，逐道写人工跳过审计、不生成工资或发货。整单事务、订单级幂等保证重试不影响后来新增明细；无路线则整次回滚。有效跳过参与完成回算，订单状态 2 显示“已完成”，真实全部发货保留状态 3“已发货”；撤销后重新回算。无真实末道报工时不展示整行登记发货按钮。

- 新迁移 `205_domestic_item_termination` 为订单和明细各加 nullable JSON 审计列；集成后单 head，父 revision 为最新主线的 `204_portal_delivery_profile`；未对共享/生产库执行迁移或业务写入。

- 验证：内存 SQLite 后端相关回归 219 passed；最后的可发货信息及打印断言另 2 passed，迁移数据保留/DDL及主线迁移链测试 8 passed。前端定向 19 passed，`npm run build` 通过（既有 chunk 大小与 auth 模块混合导入提示）；增量约定与 diff 检查通过。桌面 1440px/手机 390px 实际 Vue → 拦截 HTTP → FastAPI/SQLite 验证数量、退款、跳过、完成状态及不能凭跳过登记发货；无页面异常/未覆盖 API，测试服务已停止。没有在真实 MySQL 上重现并发，当前读锁语义由 SQL 契约与独立静态审查覆盖。

- 独立审查发现并修复失效码复活、稀疏码漏印、旧快照读、扩大重试范围及审计硬删，最终复核无阻断问题。证据保留 `tmp/domestic-completion-browser/` 和 `tmp/domestic-completion-build.log`；API/数据库/业务说明已同步。Git 巡检使用 `--no-fetch` 本地引用快照，不代表远端实时状态。

## 2026-10-26 Veronika 第二批撤销与保留运费（Codex，本地已实现，生产维护待发布）



- 用户要求先处理已在小满删除的 2026.Veronika赊销1002-02，并允许删除整张出库；已明确保留原121.16美元运费及抵扣，原回款不删。固定对象 invoice981 / settlement7 / outbound6 / remote105879019644375；拟释放10行40件及1415.54商品款应用9/10/11，保留运费应用12和远端运费105878936774347。

- 已完成只读删除核实、原始备份及维修预览，未执行生产业务撤销。旧版取消必须释放全部资金，不能安全保留运费；新终态 cancelled_keep_freight 需完整发布后再定点处理。用户现已明确授权合并、推送、受管部署并立即定点处理；当前发布尚待执行。

- 分支 codex/presale-deleted-cancel 实现新动作、来源/删除证明、事务与执行器锁、运费沿用及前后端终态口径。新增29项SQLite/供应商证明、5项真实MySQL和8场景浏览器验证通过；扩大回归199过、1既有GET隔离失败，构建通过。独立审查未见具体P1/P2。详见 [处理报告](reports/2026-10-26-presale-deleted-outbound-cancellation.md)。



## 2026-10-26 客户门户访问复制、图片与下单资料（Codex，Git交付，未部署）



- 分支 `codex/portal-customer-experience`，独立worktree；本地基于已取得的 `origin/main` 快照5020c97e。客户访问列表新增“复制”：选另一家方舟客户、填邮箱密码，原子复制查价/下单和商品权限并开通账号；不复制订单、专属价格、客户映射或收货资料。

- 线上只读证据确认#2B素材14716绑定正常，swatch `2c4de915-a355-4499-b4a7-a1de3ffa7d3b` 多次因授权锁等待5秒超时返回503，而同素材full随后200。图片改为两并发、主图优先、可视区加载，503只重试一次；服务端16MB缩放缓存保留原件完整性及前后授权检查。

- 侧边购物车可手输数量，沿用最小量/步长/10000上限；“Delivery details”可提前维护账号默认收货资料，空白结算自动填充，保留手改/报价/重购资料。迁移 `204_portal_delivery_profile` 接203，仅新增账号nullable JSON列；未在生产执行。

- 验证结果与路径见[实施报告](reports/2026-10-26-portal-customer-experience.md)。本次已授权提交、主目录合并和推送origin；主目录原有改动须按SHA256备份逐项保留。未部署，生产改善尚待发布后实测。



## 2026-10-26 WhatsApp 扫码后无法关联：rc14 未处理 companion_reg_refresh（Accio，已合并推送 main，未部署）



- 现场（办公室 Connector 诊断日志，只读）：10-26 两次扫码均在扫码后出现 `companion_reg_refresh`，此后无配对成功，`registered=false`，二维码用尽后 408 循环；无授权超时。Baileys `7.0.0-rc14` 未处理该通知，二维码继续携带服务器已作废的 adv secret，手机报关联失败（上游 [#2737](https://github.com/WhiskeySockets/Baileys/issues/2737)，修复 PR #2765 未合并，npm 最新仍为 rc14）。

- 修复（仅 Connector `manager.js`，分支 `accio/whatsapp-qr-refresh`）：按 WA Web/PR #2765 收到含 `companion_reg_refresh` 或 `pair-device-rotate-qr` 子节点的通知时，生成 32 字节新 secret 并在受控租约下持久化，用新 secret 重绘当前 ref，不消耗服务器 ref；之后 rc14 轮换出的二维码也替换为当前 secret。已有 `me`/已注册会话不改。

- 验证：新增 3 项测试（去掉修复后失败）；Connector 60 项通过（跳过既有不稳定跨进程用例）；真实 rc14 socket 离线冒烟确认凭据对象共享、secret 轮换、ref 不变、二维码带新 secret；finish_check 通过。真实扫码需部署后持有人重新关联验收。

- 发布：只需发布 Connector（重启 WhatsAppConnector 服务）。Baileys 发布含此修复的正式版后应升级并移除本补丁。

## 2026-10-23 浏览器标签页 LeShine LOGO（Codex，Git 交付，未部署）



- 分支 `codex/leshine-tab-logo`；主站 `frontend/index.html` 的 favicon 从 Vite 默认图标改为现有 `/logo.webp`，与平台侧栏共用 LeShine 品牌资源，登录和主站路由共用。

- `npm --prefix frontend run build`、约定检查、图标引用与 WebP 解码检查通过；Git 巡检已运行（`--no-fetch`，本地引用快照）。构建仅有既有大 chunk 提示。

- 用户已授权本次提交、合入 main 并推送，最终状态以 Git refs 回读为准；未部署。



## 2026-10-23 预售出库创建中断的原任务恢复（Codex，本地修复，未部署）



- 新增管理员“核实未生成并恢复”：人工确认原请求已终止且未生成，填写核实依据；服务端双次当前授权/完整图与尝试挑战校验、实时原编号GET，并全程共享出库执行器锁直到最终提交。只恢复原任务，保留全部编号、明细、回款与资金分配，命令不发送小满POST。

- 迟到创建成功持久化不可变审计并阻断后续发送；已提交但回执中断安全返回待读回；恢复开始使旧详情请求失效。无迁移。

- 新增算法28项、真实MySQL20项、前端15项与浏览器7场景验证，构建、约定和独立审查收尾结果见[报告](reports/2026-10-23-shipment-absence-recovery.md)。扩展回归1项未隔离小满鉴权的旧测试在干净HEAD同样失败，未改弱断言或使用生产凭据。

- 本地修复已提交，尚未合并、推送或部署；未对Veronika第二批执行恢复、重发或财务变更。当前进度保留在 `codex/shipment-absent-recovery` 独立worktree。Git巡检 `--no-fetch` 于22:17退出0，仅为本地远端引用快照；任务代码无未提交改动，另有未纳入提交的临时UI夹具。

- 临时UI测试服务与隔离MySQL均已停止；测试夹具、基线副本及临时MySQL目录的递归清理被自动审批拒绝（blocked by policy），原目录暂留且不纳入提交；验证摘要与浏览器证据保留在 `tmp/shipment-absence-validation.json`、`tmp/recovery-browser/`。



## 2026-10-23 订单发票与出库体验优化（Codex，Git 交付，未部署）



- 分支 `codex/invoice-outbound-ux`，worktree `C:/Users/windb/.codex/worktrees/invoice-outbound-ux/commission-system`，基点 `569b1fe5`；按评估顺序落地金额命名、关联进度、列表动作、概览紧凑、明细工具、出库菜单、库存展开、结算分组和可选打印预览。

- 保留现有金额计算、资金抵扣、库存及实际出库口径；无后端逻辑、数据库或生产业务写入。独立审查指出的真实状态枚举、历史记录过滤及菜单权限包装已修复。

- 定向回归 119/119、构建通过；扩大回归 305/326，通过 main 同范围复跑确认其余 21 项均为既有夹具／断言失败，无新增失败。实际浏览器核对桌面及 390px 库存抽屉，另验证只读身份无编辑／删除。

- 实现范围、证据和边界见 [优化报告](reports/2026-10-23-invoice-outbound-ux.md)。用户已授权本次提交、合入 main 并推送，最终交付以 Git refs 回读为准；未部署。



## 2026-10-23 客户 PI PDF 字体故障（Codex，Git 交付，未部署）



- 北京现有 Noto CJK 字体为 CFF 轮廓：Pillow 可用，ReportLab 拒绝，导致客户下载报 PDF 服务未配置。现场没有 systemd/进程字体覆盖；有效配置来自 `backend/.env`。

- 共享中文字体预检增加 ReportLab 实际解析，北京受管 prepare 在停服务之前调用；PI 只补异常类型日志，金额、权限和快照选择不变。28 项后端测试、9 项既有部署测试及 1 项新增预检阻断测试通过，独立审查未见 P1/P2。

- 兼容字体已从 Ubuntu 包解压到私有暂存路径。对截图请求的当前已发布快照做只读渲染成功，2 页 PDF，快照哈希未变、业务库写入 0。证据含真实客户 PDF，仅留 `tmp/pi-font-proof/` 与北京私有 `.deploy_state`，不提交。

- 详见 [报告](reports/2026-10-23-portal-pi-font-repair.md)。用户已授权本批与结算高度修改一起提交、合入 main 并推送，以 Git refs 回读为准；本次不部署，线上字体配置与服务仍未切换。上线需先配置兼容字体，再走 `deploy/deploy.bat`，单独部署预检代码不会修复现有字体。



## 2026-10-23 客户结算双栏高度（Codex，Git 交付，未部署）



- `codex/portal-checkout-height`，独立 worktree `C:/Users/windb/.codex/worktrees/portal-checkout-height/commission-system`。桌面结算页收紧导航、标题及页脚，将更多视口高度给左右独立滚动区域；手机布局与业务逻辑不变。

- 1440×900 两栏高度 537→703px，1440×640 为 376→443px；浏览回归含几何、实际滚轮独立性、付款与提交，截图和尺寸在 `tmp/checkout-height/`。说明见 `docs/reports/2026-10-23-portal-checkout-pane-height.md`。

- 用户已授权与 PI 字体修复一起提交、合入 main 并推送；最终状态以 Git refs 回读为准，本次不部署。



## 2026-10-23 客户门户全页 UI 检查与优化（Codex，Git 交付，未部署）



- `codex/portal-oil-ui`；独立 worktree `C:/Users/windb/.codex/worktrees/portal-oil-ui/commission-system`。覆盖公开入口、集合/规格、选购、请求/方案/PI、再次下单、联系弹窗和共享导航。

- 补申请/激活样式、可读性、窄屏布局；修初始激活路由及验证码函数未调用；删高频 500ms 入场、误导性已确认标题及重复说明。无后端、数据库或生产业务写入。

- 与 main 的商品固定操作栏/结算独立滚动整合；横屏复验发现大图吸顶遮挡下一行数量按钮，已按 ≤1180px 布局关闭大图吸顶。

- 一轮独立视觉评审，受影响浏览器场景三轮通过；报告 `docs/reports/2026-10-23-portal-oil-ui.md`，截图对比 `tmp/portal-oil-ui/index.html`。线上只确认公开登录结构，已登录全站视觉检查受浏览器连接阻塞；不能称生产验收。用户已授权本次提交、合并 main 并推送，最终状态以 Git refs 回读为准；未部署。



## 2026-10-23 门户选购布局与 PI 模板导出（Codex，Git 交付，未部署）



- 用户已授权本批提交、合入 main 并推送：商品详情底部固定操作区、结算左右独立滚动、员工 PI 详情核对区及指定 Excel 模板的 Excel/PDF 直接导出。分支 `codex/portal-purchase-dock`，最终交付以 Git refs 回读为准；本次不部署、迁移或写生产业务数据。

- 主目录已有 79 个改动/未跟踪路径按文件副本、原始 HEAD/index、二进制补丁和 SHA256 清单保护；备份与 UI 证据在主目录 `tmp/portal-pi-main-integration-20261023-190956/`。集成仅带入本任务文件，主目录原有文档整理保留为未提交改动。

- 验证与范围见下方实现记录及 [PI 模板报告](reports/2026-10-23-pi-template-export.md)、[PI 详情报告](reports/2026-10-23-portal-pi-detail-ui.md)。既有发票默认导出与客户已发布快照服务保持原路径。



## 2026-10-23 员工 PI 按指定 Excel 模板导出（Codex，本地验证，未部署）



- 用户提供 `发票模板.xlsx` 并要求在处理 PI 详情直接导出 Excel/PDF。两按钮显式传 `template=leshine_pi`；原 Excel 模板随代码纳入 assets，保留原公司抬头、Logo、浮动 Proforma Invoice 标题和八列表格，多商品自动扩展。PDF 使用同一映射与原品牌素材独立分页，续页重复抬头，生产不依赖 Office。

- 实际成交价、折扣、行净额、费用与总额取已存单据值，不沿用样例 5% 公式；替换全部样例身份与旧邮箱链接。无实时 invoice:read 或不在单据范围内拒绝。原发票默认版式、客户发布快照 PDF 与 PI 状态流转未改；不提供 A/B 选择器。

- 61 项隔离后端回归、前端构建、连续三轮各 5 场景的按钮/命令浏览回归、约定与 diff 检查通过，独立风险审查通过；Git 巡检为 no-fetch 本地快照。模板来源、下载入口、测试范围及样例证据见 [报告](reports/2026-10-23-pi-template-export.md)。本次无真实业务写入，未提交、合并、推送或部署。



## 2026-10-23 员工下单请求 PI 详情优化（Codex，本地验证，未部署）



- 使用 oil-ui 沿用 Ark 品牌优化「下单请求 → 详情 → 处理原 PI」：客户/编号/版本/状态/总额前置；商品表格与费用、付款、收货条款保持原值；桌面单据和操作独立滚动，移动端上下排列，技术 ID 与运输联系信息按需展开。

- 顶部新增当前 PI Excel/PDF 导出，复用现有发票导出及 invoice:read；历史/提案页禁用，客户已发布快照下载保持原服务。旧入口在发票管理行「更多」。现有导出是固定版式，preferred_template A/B 尚未接入导出，不能称模板切换已完成。

- 下载改按钮 loading，403 局部提示；防重、关闭后迟到响应丢弃。提案/发布/作废、金额来源与幂等命令未变。最终浏览回归连续 3 次×5 场景通过，键盘/长文 15 场景、200% 等效重排、Node 10 项、构建及约定检查通过；独立代码审查通过。证据与边界见 [报告](reports/2026-10-23-portal-pi-detail-ui.md)。浏览证据使用模拟 API，不代表真实导出或生产验收。

- 与商品底部固定区、结算页独立滚动一起保留本地 diff；尚未提交、合并、推送或部署。



## 2026-10-23 客户结算页左右独立滚动（Codex，本地验证，未部署）



- 延续 `codex/portal-purchase-dock` 分支。桌面宽度 >1000px 时，结算页在视口内固定布局，左侧商品/收货资料与右侧服务端报价各自 overflow-y 滚动；两侧均可键盘聚焦，滚动到边界不带动另一侧或页面。较矮窗口收紧标题与页眉页脚空间；≤1000px 延续上下布局与自然页面滚动。

- 纯前端布局改动，金额、报价、下单、确认和恢复逻辑未改。构建成功；构建产物+内存 API 浏览测试验证 1440×900/640 的实际滚轮独立性、边界滚动及无整页偏移，手机端保持自然滚动，并完成付款切换、复核和提交路径。上一项商品底部固定操作区的四种窗口浏览回归仍通过。截图 `tmp/checkout-scroll-qa/`。

- 与商品底部固定操作区一起保留待审 diff；尚未提交、合并、推送或部署。



## 2026-10-23 客户商品详情底部固定操作区（Codex，本地验证，未部署）



- 分支 `codex/portal-purchase-dock`，worktree `D:/MyProgram/commission-system-codex-portal-dock`。库存状态、数量、Add to selection、单位步长、加入反馈及库存说明固定在视口底部；在动画列外渲染，避免祖先 transform 改变 fixed 定位参照。缺货隐藏加入控件的原逻辑保留。

- ResizeObserver 按实际高度预留页面底部空间，反馈/换行/窗口变化时同步更新，离开详情释放 observer 并清除预留。移动端兼顾 safe-area，短屏最多占半屏，超出部分在操作区内滚动；沿用门户 tokens，无新增动效。

- 门户构建与 142 项 Node 测试通过。构建产物+内存 API 浏览测试覆盖 1440×1000、375×812、320×640、812×375、80 个额外颜色的实际长页滚动、底部定位/页尾不遮挡/数量加选/缺货/离开清理，无页面错误或横向溢出。截图在 `tmp/purchase-dock-qa/`。本次不合并、推送或部署。



## 2026-10-23 客户门户开放下单与 PI（Codex，生产配置已验证）

- 用户明确批准“开放”客户下单和 PI。通过 `deploy/deploy.bat --customer-portal-config enable-orders` 修改北京 `shop.leshine.cloud` 配置并受管重启 `ark-backend`。应用保持 `73ed997b989c89c7212782f39832bc671dc1a092`，数据库保持 `202_presale_order_revision`，本次无应用代码发布或数据库迁移。
- 独立回读：仅 `PORTAL_WRITES_ENABLED`、`PORTAL_INVOICE_ENABLED` 从 false 变 true；门户 enabled 保持 true；邮件、通知、自动出库保持 false，其他配置和密钥保留。服务 active、health ok/database connected，站点 HTTP 200、匿名 session 401；quote require_writes 通过。未代客户创建报价、提交订单或建 PI，真实业务闭环仍待用户操作。
- 执行前修复工具内嵌预检脚本缩进，并新增配置工具/线上应用分别固定版本参数；配置控制器提交 `951ae6c81b20f8860cbec6495bc6c72faad75c0f` 位于 `codex/portal-enable-orders`，尚未合入 main 或推送。针对性测试 57 passed，独立审查通过；部署全测 946 passed / 18 skipped / 3 failed，3 项均在未改主目录复现，分别为旧迁移 head 断言和 storage routing mock 耗尽。
- 受限回滚备份和回读证据见 `docs/reports/2026-10-23-portal-enable-orders.md`。此前商品大图/详情性能修复仍仅合入 main，本次未部署该代码。

## 2026-10-23 客户门户商品大图与详情性能（Codex，Git 交付，未部署）



- 分支 `codex/portal-image-performance`，独立 worktree `D:/MyProgram/commission-system-codex-portal-images`。商品列表封面、详情主图请求 `size=full`（最长边 1200），色号按钮保留 `size=thumb`（96）；详情主图 eager 加载。

- 详情的颜色/标准价/客户规则使用请求内批量 SQL 读取，保留数据库匹配语义、系列歧义拒绝、命名空间和查看价格权限。下单与提交继续使用原权威解析，不复用浏览快照。2/200 个规格夹具的定价相关查询从逐规格增长降为 3 次，库存取证逻辑保持原路径。

- 验证细节见 `docs/reports/2026-10-23-portal-image-performance.md`。用户已授权本次提交、合并 main 并推送，最终状态以 Git refs 回读为准；未部署，无生产业务写入，线上登录态详情耗时需发布后实测。



## 2026-10-23 WhatsApp 绑定与消息同步稳定性加固（Accio，已合并推送 main，未部署）



- 分支 `accio/whatsapp-sync-resilience`。Connector：Ark 授权回调暂时失败（超时/不可达）在租期内容忍一次、持续不可用进入 `authorization_wait` 并按 5s~5min 退避自动重连，status/授权不变；明确拒绝/暂停/撤销仍立即停止并取消自动恢复。重连成功清零重试计数，重连耗尽也走自动恢复。显式重新关联带 `fresh_credentials` 清除旧凭据，强制新二维码。

- Ark：Connector 保护性 `paused` 记为 Ark `protected`，不再被 `owner_enabled` 当作撤销授权而触发 sticky 失效；持有人新增「恢复采集」（`POST /api/whatsapp/accounts/{uid}/resume`）。授权回调与同步批次对角色/权限/账号行改用共享锁（游标行仍排他、先锁游标）。CRM 投影失败独立 savepoint 不丢消息；存储类异常只隔离单条（断线仍整批重试），记 `quarantine_from_sequence`，`POST /accounts/{uid}/replay-quarantined` 回退游标重放。新号关联只复用 10 分钟内的待处理会话；自动同步遇游标并发不记失败，last_error 取最新原因。

- 采集：过滤 `status@broadcast`/`@newsletter`、表情回应、系统 stub、协议/密钥分发消息，拆开阅后即焚等外壳；`@lid` 会话用 `remoteJidAlt` 补 `contact_phone`。写入放大：每事件写一次账号，changes 每实体保留最新一行（新增索引 `changes_entity`），inbox 保留最近约 1000 条，容量检查改为上界缓存、近上限才全表计数。

- 前端：账号状态「保护性暂停」、Connector「等待自动恢复」、恢复采集按钮；重新关联提示会清空正文授权与 AI 外发；扫码状态查询失败自动重试 2 次。

- 验证：Connector 手写测试 57 项中 56 通过，唯一失败为改动前已存在的跨进程租约竞争用例（Windows 时序）；后端 WhatsApp 专项 66 passed，全部涉及 WhatsApp 的后端测试 648 passed / 1 skipped；前端 vite build 通过；finish_check 门禁、check_conventions --strict、diff --check 通过，git_sweep 因本机 Python 缺 tzdata 未运行。无迁移。

- 发布：Connector、后端、前端须同批发布。已被永久撤销授权的旧账号（consent_state=paused）不会自动修复，需持有人在「授权范围」重新保存一次。未做：LID/手机号会话合并、首次全量历史同步的根治、重启缺口自动清除、媒体下载，均需真实账号取证或另立功能。



## 2026-10-23 发票编辑关闭保护与同步完成提示（Codex，Git 交付，未部署）



- 分支 `codex/invoice-close-guard`，用户已授权本次提交、合并 main 并推送；最终交付以 Git refs 回读为准。现代/旧版编辑抽屉的右上角关闭及取消、站内离开、浏览器 beforeunload 共用保存状态；保存/同步/回款处理中阻止误关，未保存内容提供继续编辑或放弃关闭。已保存无改动不重复确认。

- 保存并同步确认成功后显示中心常驻提示“XXX订单号已保存并同步完成”，点击框外消失；关联任务仅 `done` 算成功，处理中/失败/人工结束不冒充完成。空回款初始化和独立保存回款不误报未保存，保存期间新增编辑不被响应覆盖。

- 验证：88 项 Node 相关回归及 14 项布局/旧版入口/同步守卫回归通过；真实 InvoiceManage + 内存 API 的 Edge 无头测试覆盖 1440/390 宽度、顶部关闭、取消/放弃、浏览器原生 beforeunload、同步与常驻提示的框内/框外点击；截图随集成备份保留。前端构建、增量约定检查和 diff 检查通过，保留既有构建 chunk/import 警告。独立审查发现的回款初始化误报已修复。git 巡检仅本地快照。本次无生产写入或部署。



## 2026-10-23 销量备货一览新增现货自由库存（Codex，Git 交付，未部署）



- 分支 `codex/stock-free-inventory`：按用户确认将“自由库存”放在“可用库存(小满)”后，列默认显示并参与列显隐设置。现货口径，不计生产在途；合计启用仓库小满镜像，默认仓库扣除尚未被原生占库承接的待出库保留。

- 复用 `stock_reservations.claims`，不触发外部库存请求。SKU/默认仓库/数量/时间缺失、原生交接后的镜像未更新、running/uncertain 或原生关联未决均显示“待核对”，不冒充零；悬停显示参与计算的最早库存同步时间（北京时间）。新增字段 `free_stock` / `free_stock_synced_at`，仅补充当前页，不改变现有排序、备货状态或建议数量。

- 验证：隔离 SQLite 下库存保留及排序测试 37 passed；增量约定检查通过；独立风险审查通过。实库仅 SELECT，在只读事务内查询 100 行，16.31 秒返回，未修改生产数据。前端生产构建通过（保留既有 chunk/import 警告）；`git diff --check` 通过，`git_sweep --no-fetch` 完成，巡检仅本地远端快照，不操作其他分支。



## 2026-10-23 翟 #261046 生产库存出库恢复及历史占用修复（Codex）



- 已按用户授权完成固定对象生产恢复：invoice 1310 / task 823；重新实时核实历史 invoice 748、786 的有效待出库单后，在共享出库锁下追加 native 占用事实，只唤醒当前库存等待任务。原订单、明细及回款字段回读未变。后台于 08:44:27 完成出库，小满出库 ID `105878558570280`，单号「翟 #261046 生产库存」，待出库、4 行 102 件；独立 GET 已核对订单关联、数量、单价、仓库和备注。未确认实际发货。

- 生产证据保留在主目录 `tmp/invoice-1310-native-recovery/`：前置快照、修改后回读与 `created-outbound-readback.json`；不含凭据。第一次未取得互斥锁，未写入；后续成功一次，没有重复创建。

- 任务分支 `codex/outbound-native-reservation`：Python/Node 出库核验对缺 native 基线的历史已完成任务，仅凭实时有效出库证据抵扣保留；保留未覆盖增量及未决修改，核验后再读实时库存。普通库存列表不触发历史扫描。用户已授权合并推送，主目录原改动以文件副本和 SHA256 备份保留，最终交付以 Git refs 回读为准；本次无部署或迁移。

- 验证：隔离 SQLite 下库存保留/native 核验/任务/关联同步一组 109 passed；新增手工增量回归后，库存保留/native 核验/出库同步一组 161 passed（两组有重叠，不相加）；Node creator/库存/隔离/原单守卫/备注/模式 157 passed。check_conventions 增量无违规、git diff --check 通过，独立审查通过；git_sweep --no-fetch 完成，仅本地远端快照，保留其他 worktree 改动。已有 Python/依赖弃用警告未影响测试。



## 2026-10-22 方舟后台客户下单门户 5 个导航页 UI 规范对齐（Accio，已合并推送 main，未部署）



- 仅 `frontend/src/views/portal`：下单请求、客户访问、账号申请、商品目录（含产品族/色块库子页）、站点设置。页头 17px/700 + 14px 描述且不放按钮；筛选统一 FilterBar 进表格卡片；主操作 + TableTools 进 action-bar；极光底 + 玻璃面板（共享 `portal-page.css`）；状态统一 `portalStatus.js` 字典 + StatusBadge；列补 max-width/tooltip/排序；申请时间按北京时间。

- 验证：管理端 vite build 通过；check_conventions --strict 与 audit_frontend_ui 通过；auditTableSorting 五页无违规；1440 与 390 宽 mock 截图无页面级横向溢出。仓库原有 `tests/portal*.browser.mjs` 在改动前代码上同样失败（环境问题），未作为本次验收依据。

- 未做：账号申请审核仍需手工粘贴授权 ID，需要后端新增授权查询接口后才能改下拉。



## 2026-10-22 客户门户选购页 UI 优化（Accio，oil-ui，已合并推送 main，未部署）



- 仅前端 `frontend-portal`：产品族卡片改为色块实拍满版、名称前置；删除首页旋转印章与 HAIR COLLECTION / YOUR COLLECTION 装饰标签；详情页主图下注明当前组合，色块放大，无货色块灰度加删除线，数量与加入按钮同行，加入提示改绿色；修复 skip link 在手机端露出。

- 验证：客户门户单测 141 通过；vite build 通过；`tests/family.browser.mjs` 桌面与 375px 通过；用素材文件夹真实色块图 + mock API 做前后截图（截图脚本与图片在 worktree 外 `ui-work/`，未入库）。未派独立评审；动效未改；登录、结算、订单页未改。



## 2026-10-21 客户门户受管开放下单与激活邮件调度（Accio，已合并推送 main，未部署）



## 2026-10-21 自由可用与缺货补货同步（Codex，Git 交付，未部署）



- 分支 `codex/outbound-replenishment-reservation`，worktree `C:/Users/windb/.codex/worktrees/outbound-replenishment-reservation/commission-system`，基点 `cb3c7a4a`。用户已授权提交、合并 main 并推送；主目录已有文件以补丁、副本与 SHA256 清单保护，证据在主目录 `tmp/outbound-replenishment-integration-20261021/`。最终远端提交以 Git refs 回读为准。本次无部署、真实小满写入、生产数据库写入、迁移或模式切换。

- 产品明细仅显示「自由可用」：目标仓库原生可用减所有有效本地待出库尚未原生承接的整单 SKU 数量，包含非缺货行、重复 SKU 与其他订单。保留不等于物理库存，本单缺货判断使用内部实际可分配量。已生成原生出库后新增需求继续保留差额，严格核验改量后更新原生快照，未确定结果不释放。历史证据缺失显示待核对。

- 缺货出库行新增「补货同步」，重新核实当前人员权限与可见范围，立即查实时库存并复用原发送事实/详情回读；仍缺货更新摘要，重复点击仅一次外发，超时不自动重发。订单确认、两种后台执行、手动补货与相关增量出库共用命名锁，防止前序保留中途改变。库存查询用独立 product scope，不改共享 invoice token。

- 复用现有事件表保存完整成功代次与原生数量；无结构迁移。Python 应用、`okki_outbound_stock.mjs`、creator/poller/mode 必须经受管入口同批发布。规则见 [requirements](requirements/2026-10-21-outbound-replenishment.md)，API、数据库事件约定、原出库同步及 legacy 部署文档已更新。

- 验证：最新核心 SQLite 147 passed；受影响广回归先前 314 passed、1 个新增测试的零保留映射期望错误，修正后在这 147 项中完整重跑通过。真实新建、随机端口、loopback MySQL 8.0.46：59 passed（5 个手动 HTTP/并发 + 54 个 worker 原协议）。隔离 fixture 为历史门户表补齐当前 ORM 缺列，仅验证服务行为，不代表生产迁移验收；供应商边界全部合成，不访问真实小满。MySQL 08 的日志确认 Shutdown complete，副本在 `tmp/outbound-replenishment-mysql/`。

- 验证：JS legacy/库存/前端逻辑 162 passed；受管发布制品 123 passed；前端生产构建通过（既有 chunk 警告）；真实 Vue 组件浏览器在 1440/390px 均通过，覆盖按钮权限、禁用、防重、缺货/失败/成功反馈、列表刷新及单列显示，截图在 `frontend/tmp/outbound-replenishment/`。独立审查修复 product scope、已有出库交接与订单并发问题后复核，无剩余可证实 P1/P2。约定检查与 diff 检查通过，`git_sweep.py --no-fetch` 已运行，仅本地远端快照，main 落后缓存 origin/main 3 提交；不自动合并他人工作。

- 复跑入口：backend 中 `python -B -m pytest tests/test_outbound_stock_reservations.py tests/test_outbound_invoice_sync.py -q`；MySQL 复跑同名 `tests/portal_mysql/test_mysql_outbound_replenishment.py`、`test_mysql_outbound_worker.py`，按该目录 conftest 提供验证过的 mysqld、全新 workspace 与 `--confcutdir=tests/portal_mysql -p no:cacheprovider`。frontend 中先 `npm run dev -- --host 127.0.0.1 --port 3039 --strictPort`，再用有 Playwright 的 Python 执行 `tests/outboundReplenishment.browser.py --browser <installed Chromium>`。

- 发布后仍需固定订单/SKU 验收小满真实占库、库存不足与补足、另一业务员同型号下单、取消释放；当前静态/隔离证据不能替代真实占库验收。自动审批拒绝本次 MySQL 临时目录递归清理（只返回策略拦截，未给具体原因），目录 `D:/MyProgram/tmp/stock-replenishment-mysql-01` 至 `-08` 及测试证据暂保留，未绕过拦截。



## 2026-10-20 素材库筛选与搜索栏布局修复（Codex，Git 交付，未部署）



- 修复分支 `codex/asset-library-layout`（合并后清理）。素材库的 sticky 重复计入主布局已预留的 101px 导航高度，导致左侧留白及搜索栏盖住首排图片；已取消重复偏移，嵌套 FilterBar 改为普通文档流，搜索与批量操作共用一个吸顶容器。窄屏取消筛选栏相对偏移，按钮按可用宽度换行，侧栏高度含内边距与边框。

- 验证：前端生产构建、增量约定及 diff 检查通过；本机 Chromium + 模拟 API 验证 12 个布局场景（1440/1024/769/768/390px、滚动、批量选择、列表与全屏）及回车查询，无页面异常。主目录 `tmp/asset-layout-evidence/` 保留修复前后截图与坐标记录。

- 按亮哥授权提交、合并 main 并推送 origin/main；不部署，不执行数据库操作。验证证据保留在主目录，临时修复分支与工作区在交付后清理。



## 2026-10-20 库存单回款草稿保存前校验（Codex，代码交付，未部署）



- 工作区 `C:/Users/windb/.codex/worktrees/invoice-receipt-save-validation/commission-system`，分支 `codex/invoice-receipt-save-validation`。针对库存单回款草稿超额却可保存的问题，前端在新增、编辑及保存并同步的请求前拦截，明确展示金额与币种；后端在重新计价后、凭证绑定及草稿修改前兜底。请求省略草稿时仍核验持久金额；拒绝则整次保存回滚。

- 保留零回款、部分及等额回款、预售首款与已提交回款原规则；存量超额草稿可修正后保存，不自动调整任何实际到账或订单金额。同步前校验继续保留。API与使用文档已同步，无迁移。

- 验证：新增保存专项 SQLite 13通过；现有回款/推单/预售147通过、回款纠错14通过、关联同步25通过；前端编辑与结算87通过，构建及严格增量约定检查通过（仅既有大chunk等构建提示）。回归测试在原实现明确复现缺陷；独立资金风险审查未发现阻断项。Git巡检为 `--no-fetch` 本地快照，其他工作区未清理。

- 用户已授权本次提交、合并 main 并推送；生产发布不在本次范围内，未写生产业务数据。需前后端一起发布后线上生效。构建日志 `tmp/invoice-receipt-save-build.log`。



## 2026-10-20 内贸扫码完成状态误提示（Codex，Git 交付，未部署）



- 工作目录 `C:/Users/windb/.codex/worktrees/domestic-scan-result/commission-system`，分支 `codex/domestic-scan-result`，基点 `7b2e9540`。修复本人负责工序已报完时仍提示“上一道未完成”：数量按本人绑定工序有效通过数量，逐件按单件有效通行事实，返回 `OWN_STEPS_DONE`；真正缺上游仍拦截，多绑定、跳过、撤销沿用原规则。小程序完成提示关闭后进入原单件历史，不自动报工。

- 生产 `DO20261010-002` 只读核对：杨森实际做发型 2 件，A4-01 为 10/19 16:13:08，A3-01 为 10/19 17:37:21，A2-01 未报；前序质检均已完成。用户确认截图提示来自 10/20 重新扫码，晚于已成功报工。当前代码读取生产数据复现 A3/A4 的重复扫码误提示，不修订历史记录。

- 专项隔离 SQLite 6 项、小程序相关 Node 23 项通过；扩展回归 170 通过 / 1 个既有发货提示断言失败，已在未改相关代码的主目录复现同样失败。严格约定与 diff 检查通过；Git 巡检已执行 `--no-fetch`，为本地快照。独立状态机/契约审查通过。用户已授权提交、合入 main 并推送；原有改动备份与交付核验保留在 `tmp/domestic-scan-main-integration-20261020/`。没有生产数据写入、迁移、部署或真机验收，小程序标题修改需随小程序发布。详见 [排查与验证记录](reports/2026-10-20-domestic-scan-feedback.md)。



## 2026-10-19 订单发票产品明细缺货筛选（Codex，Git交付，未部署）



- 分支 `codex/invoice-stock-shortage`，工作目录 `C:/Users/windb/.codex/worktrees/invoice-stock-shortage/commission-system`；新版创建/编辑及旧版创建复用产品明细组件，增加「仅显示库存不足的产品」、可用库存/未发货数量对照与浅红缺货整行。筛选默认关闭，先筛选再排序分页，不删除源明细，不影响金额及保存；新增/导入或定位数量错误时恢复全部行。





- 同分支（P3 已提交 `9e15f3da`）。新增迁移 `201_portal_access_requests` 与 `PortalAccessRequest`；公开申请 `POST /access-requests` 只收全名/电话/邮箱，限频、幂等，不创建权限；员工在「客户账号申请」页查看并批准/拒绝，批准必须绑定既有 enabled + can_order 客户授权，复用 invitation outbox 发激活邮件。

- 客户端新增登录页「Request customer portal access」、`/activate#token=...` 激活页；新增 `/auth/challenge` + `/auth/activate`，邮件 token 经验证码校验后设置密码并直接登录。申请、密码、token 不进入回执/日志；钉钉通知复用 dingtalk outbox，申请通知不包含权限或密码。

- 验证：P4 后端专测 13 项通过；后端 compileall 通过；客户门户和主站构建通过。浏览器视觉检查未运行：本地 Vite preview 未监听，且没有可用 CDP endpoint；未发送真实钉钉，未执行 MySQL/生产迁移。



## 2026-10-19 客户下单门户 P3：自动运费、PayPal 手续费、业务一键审核出 PI、钉钉推送（Accio，未部署）



- 同分支（P2 已提交 `e49d524b`）。新增 `fee_policy.py`、`dingtalk_notice.py`、迁移 `200_portal_quote_fee_estimate`；`SitePolicy.auto_fees` 与付款条款 `method_label/surcharge_percent`；客户端点 `/ordering-terms`，`/quotes` 支持 `payment_term_code`。

- 流程：启用后客户在结算页选付款方式，看到总重、运费、手续费、总额；提交即接受 → `ready_for_review`，业务在订单审核框一键「审核并生成正式 PI」（复用 approve，PI 模板 v2 含重量）。>2kg 或重量未知仍走原提案流程。默认关闭，需在后台「客户门户站点设置」开启并配置 PayPal 5.00 / 银行转账 0.00。

- 钉钉：设 `PORTAL_DINGTALK_WEBHOOK_URL/SECRET`（需同时配置 PORTAL_EMPLOYEE_ORIGIN）后注册 `portal_dingtalk_notices` 任务；链接为方舟登录后的订单页，不含公开 PI 下载链接。

- 验证：门户 SQLite 回归 795 通过/1 跳过，1 失败为本机缺 reportlab；P3 新测试 24 项；客户端单测 141、后台单测 13 通过；两端构建通过；`checkoutFees.browser.mjs`、`family.browser.mjs` 在 1440 与 375 宽度通过。既有 `checkout.browser.mjs`/`browser.smoke.mjs` 仍依赖旧 OTP 登录按钮，本就失败，仅补了新接口 mock。PDF 渲染因缺 reportlab 未实测。



## 2026-10-19 客户下单门户 P2：客户端产品族目录与规格选择（Accio，未部署）



- 同分支，P1 已提交（`5f8b7d5b` 方案、`2f17c343` 产品族/色块库）。

- 后端：`family_catalog_service.py` + 客户端点 `/catalog/families*`、`/catalog/swatches/{id}/image`；`catalog_service.projected_items(keep=)` 先缩小行再做库存/价格；新增 `stock_display`（扣阈值后 ≥100 显示 100+）；`image_service` 抽出 `approved_ticket` 并新增色块图授权（须持有该色已发布商品）。

- 客户端：Collection 默认显示产品族卡片（无产品族或接口失败自动回退平铺目录），`/collection/<code>` 详情页按 Ratio→Length→Color（按色型分组的色块）选择，数量步进对齐起订/步长，30 秒库存轮询（页面隐藏不轮询），右侧/底部「Your selection」可加减、显示总克重，Finish selection 进入现有 Checkout。购物车行新增 unit_weight_grams 快照。

- 验证：门户 SQLite 回归 769 通过/1 跳过，1 失败为本机缺 reportlab；客户端单测 137 通过；构建通过；新增 `tests/family.browser.mjs` 在 1440 与 375 宽度通过（无横向溢出）。既有 `tests/browser.smoke.mjs` 仍等待旧 OTP「Continue with email」按钮，在当前密码登录下本就失败，未改动。

- 未做（P3）：确认弹窗、运费阶梯、PayPal 5% 手续费、业务审核后出 PI、钉钉推送。



## 2026-10-19 客户下单门户 P1：产品族与色块库（Accio，已提交 2f17c343，未部署）



- 分支 `accio/optimize-order-portal-integration-ce44d944`（已快进到 main `e01194d0`）。方案与亮哥拍板结论见 [整合方案](requirements/2026-10-19-order-portal-material-integration.md)。

- 新迁移 `199_portal_catalog_families`（父198，只新增）；后端 `app/portal/family_service.py` + 管理端点 `/catalog-families*`、`/color-swatches*`；`catalog_admin_service._invalidate` 抽出批量 `invalidate_items`，`_apply` 对已归族商品强制继承族规则。后台「门户商品目录」拆为 商品SKU / 产品族 / 色块库 三个页签，支持批量归族。

- 验证：门户隔离 SQLite 回归 759 通过/1 跳过，1 失败为本机 venv 缺 reportlab（另 2 个测试文件同因未收集，与本次无关）；新增前端单测 5 项通过；`npm run build` 通过。未在 MySQL 执行迁移；客户端（P2）尚未改动，客户目录展示暂无变化。



## 2026-10-19 内贸发货批次独立单价（Codex，Git交付，未部署）



- 分支 `codex/domestic-batch-pricing`，工作树 `C:/Users/windb/.codex/worktrees/domestic-batch-pricing/commission-system`，基点 `bca7b607`。创建批次可按明细调整本批单价，金额及收款核销使用批次价；订单原价、总额、账户扣款、终止退款与后续批次默认价保持原口径，无迁移。

- 独立资金风险审查通过。专项隔离 SQLite 28 项、前端状态 5 项通过；构建、增量约定、diff 检查通过。Edge 隔离模拟 API 的 1440px/390px 操作验证通过，无页面异常。扩大回归另有 1 个既有旧迁移 head 断言失败，详见 [验证记录](reports/2026-10-19-domestic-batch-pricing.md)。Git 巡检为 `--no-fetch` 本地快照。

- 使用/API 文档已同步。用户已授权本次提交、合并 main 并推送；主目录既有改动经备份和校验保留。无部署、共享库迁移或生产业务数据写入。验证截图及集成恢复材料保留在主目录 `tmp/domestic-batch-main-integration-20261019/`。



## 2026-10-19 Disable new-sign DingTalk notices (Codex, deployment pending)



The event delivery query and database claim now allow only `big_deal` / `super_deal`. Newly detected, queued, retrying and stale-lease `new_sign_order` events cannot be sent. New-sign event detection, history and board rendering remain unchanged, and no rows are deleted or marked as sent. New-sign orders still qualify for one amount notice at the existing USD 5,000 / 30,000 thresholds after surcharge deduction. The daily board report is unchanged.



Validation: six focused assertions failed against the old implementation, then all 89 invoice-notification, festival-notification and event-transition tests passed (one existing Pillow warning). Tests use isolated SQLite and mocked senders; independent review found no blocking issues. No real test messages or deployment performed for this change.



## 2026-10-19 部署等待与停服优化（本地完成，未发布）



- 工作树：Codex 已有 managed worktree；分支 `codex/deployment-availability`，基于 `15d86b35`。本轮只修改 deploy 脚本/测试/说明，无业务、数据库、网络拓扑改动；未 commit、merge、push、SSH 或实际部署。

- 新增安全静态热更新、完整摘要绑定的暂存复用；北京就绪/回滚使用300秒重试预算并核验systemd；出库新fence回执复核不重复暂停timer；只恢复旧服务的readiness入口；默认清理延后并用独立维护回执闭合；切换阶段北京时间留证。

- 故障测试发现并修复回滚分阶段manifest校验错误。独立审查问题均已处理：未完成静态切换阻断所有Office路径、fresh模式下限保存、维护按当前release身份闭合。回滚备份损坏仍保留applying并要求核验恢复。

- 全部署隔离回归931通过/18跳过/3个既有失败，后补pipeline回归59通过；主目录重跑复现同样3个失败（旧迁移head断言2项、路由mock耗尽1项）。约定及差异检查通过。详细说明、证据和部署边界见 [交付记录](reports/2026-10-19-deployment-availability-optimization.md)。

- 默认不自动执行清理且未创建定时任务，维护窗口须用既有受管专项入口或显式inline选项。后端更新仍短暂停服，未启用双实例切流，不能称为零停机或线上已生效。





## 2026-10-19 年度榜表头与金色积分（Codex，Git交付，未部署）



- 在 `codex/battle-order-details` 工作树延续本轮改动：年度榜下方列表表头改为「年度GMV同比增长完成进度」；5个顶部卡片及12行列表积分统一使用金色独立令牌与900字重。只修改海报HTML/CSS和字段样式分类，原底图、数字计算与排序保持不变。

- 验证：年度奖项既有pytest 54项通过。用17人模拟快照生成HTML，在浏览器复用正式 `ANNUAL_FIT_JS` 字号适配，确认17处积分颜色/字重一致、无截断，新表头完整。证据 `tmp/battle-metric-orders/annual-gold-preview.html`、`annual-gold-table.png`。本地venv缺少playwright，未调用完整PNG渲染链成功；浏览器已实际检查模板渲染，截图是模拟数据。

- 资产README已同步。无新增前端应用改动，不重复全站构建。用户已授权本次提交、合并main并推送；生产待后续授权发布，新样式适用于重新生成海报，已缓存历史投递不自动更换。



## 2026-10-19 临时战报统计来源订单明细（Codex，Git交付，未部署）



- 工作树 `C:/Users/windb/.codex/worktrees/battle-order-details/commission-system`，分支 `codex/battle-order-details`，基点 `e4ecc7f1`。新增「新签客户 / 复购客户 / 新签+复购金额」标签及 `GET /api/battle-reports/{id}/metric-orders`；客户、订单名称、核算日期范围与可见业务员筛选，默认日期倒序，全结果排序后分页，默认20条、20/50/100档，表格按视口限高。

- 明细字段为客户名称、订单名称、订单号、下单日期、USD金额和统计归属业务员。下单日期明确沿用战报核算日期；合计展示完整筛选的订单数、去重客户数、金额，不随翻页变化。复用奖项事实清洗/裁定与原新签客户归属；转交后复购仍归原新签人。PK总览新签金额另按订单负责人统计，页面/API明确区别，既有PK规则不变。

- 权限保留业务员本人、组长本组、管理者全活动。新增 `battle_report:read_all`（kind=data），需配合read，需角色管理显式分配；允许非参与人查看已发布/归档战报，不开放草稿、管理动作、审计、海报或他人目标写入。普通范围继续核对有效OKKI绑定。无表结构迁移。

- 验证：隔离SQLite/纯函数后端149项通过；前端22项通过；生产构建通过（既有大chunk/混合动态导入提示）；增量约定检查和git diff检查通过；独立审查提出的PK金额歧义已补显式说明与转交回归。浏览器用62笔模拟数据验证三个标签、客户/订单名称筛选、重置、分页合计和失败重试状态，390px iframe确认筛选换行、表格独立滚动布局。未对真实订单进行生产验收。

- 证据：`tmp/battle-metric-orders/desktop.png`、`mobile.png`、`build.log`；可复用模拟页 `frontend/tests/fixtures/battle-metric-orders/`。Git巡检 `--no-fetch` 是本地快照，其他工作树与旧分支未清理。主目录既有改动未触碰；用户已授权本次提交、合并main并推送；未部署、分配生产权限或写生产数据。



## 2026-10-19 Business notification links default to cloud (Codex, deployment pending)



Business notification image URLs and short links now default to `https://leshine.cloud`. Domestic review, announcement, aftersales, training and shipping inspection detail defaults use the same domain. Tracking daily reports and missing-short-code redirects now use `SHORT_LINK_BASE_URL` instead of hard-coded work links. The shared setting also changes newly generated asset, customer-image invitation and WhatsApp pairing links. Environment overrides remain supported; `.env.example` documents the six defaults.



Read-only production inspection found no explicit overrides for these six settings in either backend `.env`; office battle posters already explicitly use cloud. Existing messages and persisted destinations are not rewritten. Infrastructure proxies, health checks, allowed origins and unrelated public API UI addresses remain outside this notification-link change. Validation: 163 notification/API tests passed; mocked link checks verified defaults, image path, short-code fallback, report date and a custom origin; independent review found no blocking issues. One explicitly authorized cloud-image test was sent to the supplied test group and DingTalk returned HTTP 200 / errcode 0; this confirms acceptance, not client loading speed. No deployment performed.



## 2026-10-19 Beijing unchanged-release checkout verification



A deployment-tool-only release must advance the installed Beijing checkout and backend-success receipt even when no backend restart is needed. The unchanged branch now verifies health and colorwork, advances the pinned checkout, and writes its receipt while preserving the running service. An isolated regression checks the Git/receipt update and absence of systemctl actions. Final delivery must verify both installed Git heads, rather than relying on the overall publish summary.



## 2026-10-19 Windows deployment journal checkpoint recovery



The resumed e4 release verified Office and Beijing without restarting the application, then Windows denied atomic replacement of publish-current.json. Runtime remains healthy and the original outbound/mail baselines remain bound. Journal updates now retry only the same Windows sharing-denied rename with a bounded delay. Recovery accepts only the inspected completed Office/backend prefix at the installed candidate and records each journal checkpoint separately. Complete the original release before the latest-main release; final status must come from live receipts.



## 2026-10-19 Office transient health-probe recovery



Annual amount release b59 completed all 11 managed targets and live amount verification (Zhai USD99,190.47, unchanged GMV/targets/counts). A later deploy-tool-only e4 release stopped at its unchanged-code 8-second health probe without stopping the application. Preflight and unchanged-code checks now use the bounded readiness policy too. Recovery binds an explicitly inspected running/stopped service state; running-service failures preserve it without start/stop. Resume the original pending release identity before publishing this fix. Final production status requires the release receipts and independent readback.



## 2026-10-19 Office cold-start deployment recovery



Annual amount release b59 hit the existing 30-second startup budget, followed by an immediate rollback health check. Both activation and rollback now allow 300 seconds with HTTP/database and NSSM readiness. A fixed-journal no-DDL recovery entry restores the verified old service under the legacy rollback fence, then resumes the original release binding through the full publisher; original outbound/mail baselines are preserved. Production status requires live readback after deployment.



## 2026-10-19 年度新签复购金额包含全部新签订单（Codex，本地验证，未合并部署）



- 用户最新确认：年度金额为所有2026新签客户的新签订单＋首签后2026复购订单合计，未复购客户也计新签金额；复购客户数/订单笔数不增加。工作树 `C:/Users/windb/.codex/worktrees/annual-battle-awards/commission-system`、分支 `codex/annual-battle-awards`，基于当前main `29960250`，保护主目录既有dirty内容。

- 年度 `repeat_amount` 与积分金额项改为合计口径；原新签人归属、订单去重、GMV-only裁定、日期/货品过滤、GMV门槛与11月PK均保留。页面说明及海报页脚同步；新计算带 `amount_rule=annual_new_customer_orders_v1`，旧已持久投递快照保持原金额/积分，不追加新口径解释。

- 同一只读镜像（同步2026-10-19 12:00:09，核查12:44:02，报告2/version6）对比：翟佳盟新签76笔USD22,640.87＋复购128笔USD76,549.60＝USD99,190.47，积分31.585952→34.3028564；复购36客户/128笔不变。17人GMV、目标、进度、新签/复购人数笔数均逐项一致，增量等于各原新签人客户池的新签订单额。

- 验证：旧实现先出现5个预期金额失败、PK保留测试通过；修改后战报/海报/裁定/调度/迁移隔离回归213项通过，Vue组件4项通过，前端构建及增量约定检查通过；构建保留已有动态导入/大chunk提示，独立只读审查无实质问题。

- 本轮无提交、main合并、推送、生产部署、数据库写入或群发送。只读重算证据及204笔翟佳盟订单明细位于主目录 `.deploy_state/battle-awards-adjudication-20261019/新签复购金额口径重算-20261019-124402.json` 和同前缀 `-翟佳盟订单.csv`。生产刷新需后续正式发布，不能把本地重算称为线上已生效。



## 2026-10-19 设计中心素材按业务员隔离（Codex，验证通过，未部署）



- 工作树 `C:/Users/windb/.codex/worktrees/media-sales-scope/commission-system`，分支 `codex/media-sales-scope`，基于 main `21d2c554`；主目录既有改动未触碰。

- 拍摄素材审核沿用预约发起人归属，新增 `customer_media:read_all`；门户保留 `customer_media_portal:read_all`，移除素材 admin 隐式全量；账号页新增 `customer_media_account:read` 与 `customer_media_account:read_all`，默认按 active OKKI 绑定和当前客户归属快照隔离。三种全量范围独立，data 权限不能单独进入页面，也不隐含操作权。

- 内部 API 使用 live RBAC；账号创建、修改、启停和候选查询均检查范围；审核只读全量不会放开他人审核/标签修改，任务详情、标签、跨任务删除亦无素材 admin 隐式旁路。设计师保留分配任务维护权。super_admin 继续按平台约定全量；三个 read_all 从 admin 启动自动补授中排除，发布后须在角色管理显式配置需要的全量范围。现有角色已授的权限保留。

- 账号页只读按钮权限、审核行 can_review、设计中心分组/页面/菜单和生成导航清单已同步。API 与模块说明已更新，无表结构迁移。既有媒体签名 URL 保留原有效期，未新增即时撤销机制。

- 验证：隔离 SQLite 后端 68 项通过（素材范围/状态/标签/目录/COS/导航），前端 11 项通过，`npm run build` 成功（保留既有 chunk 提示），定向独立复核无剩余阻断。旧目录测试 fixture 补齐已有门禁要求的客户标签绑定；未弱化生产校验或测试断言。证据 `tmp/media-sales-scope/`。本次按用户授权提交、合并并推送 main；未执行生产读写、生产角色分配、迁移或部署。



## 2026-10-19 素材门户显示密码按钮（Codex，Git 交付，未部署）



- 分支 `codex/media-password-toggle`。`frontend/public/customer-media/index.html` 与 `hub.css` 为登录密码框增加眼睛图标；默认隐藏，点击或键盘激活可显示/隐藏且保留输入。使用英文可访问名称、44px 点击区域及键盘焦点提示；成功登录或重新显示登录页时恢复隐藏。无 API、数据库或认证契约变更。

- 验证：前端构建通过（既有大 chunk 警告）；素材门户现有测试 3 项通过；增量约定检查与 diff 检查通过。Edge 无头浏览器在 1440px/390px 验证默认隐藏、鼠标/键盘切换、值保留、不误提交、密码框 Enter 提交、登录后清空与隐藏、无横向溢出及无页面错误。使用本地模拟接口，无真实账号操作；手机端既有退出按钮不可见，退出复位检查切回桌面执行。截图与验证脚本位于本工作树 `tmp/media-password/`。

- 用户授权本次提交、合并 main 并推送；不部署，线上状态未改变。主目录原有改动的 SHA256 备份及本次验证材料保存在 `.deploy_state/media-password-integration-20261019/`；Git 巡检使用 `--no-fetch` 本地快照。



## 2026-10-19 订单发票零回款提交（Codex，零回款实现，未部署）



- 分支 `codex/invoice-zero-receipt`，工作树 `C:/Users/windb/.codex/worktrees/invoice-zero-receipt/commission-system`。首次回款金额默认 0、取消预付款自动跟随；零金额/空金额无需日期和凭证即可同步。点击“保存并同步”先提示“当前回款金额为0，是否确认提交？”，取消/关闭不写入，确认后执行原流程；正数回款仍校验真实到账资料。

- 零回款保留同步租约和未知结果防重，不进入回款生成队列，出库沿用原规则。完整同步成功后关闭首次自动回款资格，后续到账使用“补登记回款”；已生成回款保持原状态。独立审查发现并修复零回款后补登记再改首次金额可能重复预占并卡住 ready 的边界。

- 验证结果见本工作树 `tmp/invoice-zero-receipt/`。前端 70 项回归通过，生产构建通过（既有 chunk 体积提示）；后端 217 项回归通过，使用隔离 SQLite 和替代远端接口，覆盖零/空金额、无凭证、出库入队、补登记幂等、未知/失败/过期回调及原有正数回款。约定增量检查、diff 检查通过；独立审查复核无阻断；Git 巡检为 `--no-fetch` 本地快照。

- 交付范围为本次功能的提交、合并与推送；不部署，不执行数据库迁移、生产数据修改或真实外部单据创建。主目录其他未提交改动保留。



## 2026-10-19 年度复购榜按积分统一排名（Codex，验证通过，未部署）



- 补充页面与海报备注：“系数前五且满足对应同比增长率的可参与本奖项的评选。”备注仅补展示说明，不修改计算。

- 工作树 `D:/MyProgram/commission-system-score-ranking`，分支 `codex/annual-score-ranking`，基于main 06b27d7d。年度总榜仅按Decimal积分降序，同分保留名单顺序，取消达标优先和未达标进度排序；页面合为总榜并用overall_rank展示，海报前五席位与表格同步规则。

- 实际GMV低于目标仅进度条标红，达到/超过100%不标红；未知进度保持待核对。未达标的百分比显示不舍入成100%；海报保留原图与进度封顶规则，删除已达/未达连续席位范围说明。原奖励资格、候选边界同分与数据异常保护保留，页面/海报告警明确为“获奖候选边界”。无持久数据结构、客户门户或PK规则变更。

- 隔离年度回归50项、前端排序/进度与既有战报测试11项通过；npm build成功（保留既有chunk/auth混合导入提示）。本地真实浏览器验证桌面/390px页面及海报顺序和红条，合成数据、无API/数据库/外部发信、无pageerror，证据 `tmp/score-ranking/`。独立审查无阻断P1/P2。用户授权本轮合并推送，不执行部署或发送战报；工作树清理前保留验证材料到主目录受限.deploy_state。



## 2026-10-15 11月新签PK双底图版式（Codex，本地样张，未部署）



- 继续在 `codex/annual-battle-awards` 工作树。原样复制亮哥提供的一组/二组领先底图（1672×941），按现有leading状态切换；计数相同沿用人均新签金额、月GMV决胜。按姓名对应10个固定人物，凯丽全名显示别名，两位队长保持中央突出。调换团队/名单顺序不影响数据位置；其他自定义名单保留通用布局，避免固定人物错配。

- 每个人的新签、团队总数/30个目标/完成率与条形、胜队奖金组成和队长询盘均填入底图位置。按既定规则，60:43示例胜队为目标奖550+PK奖500=1,050元，不沿用效果图的2,000元；双方达标后才授PK奖和询盘。结束后未达目标或无PK资格明确未获/不予发放，不继续提示未来达标或待评。

- 未开赛、完全持平及数据异常使用两侧非领先人物的裁切组合+VS隔板，无皇冠；数据异常时个人/团队计数、进度和奖金待填。此次仅交付已确认名单与模拟数值样张，画面和页脚双重标注，无业务库读写。证据在 `tmp/pk-layout-preview/`；高清交付为当前会话visualizations目录 `battle-awards/11月新签PK-一组领先-版式样张.png`、`11月新签PK-二组领先-版式样张.png`（另保留持平样张及HTML/JSON）。

- 受影响战报/海报/迁移/调度隔离回归165通过，包含17项PK底图/姓名映射/奖励/状态回归；Edge 9场景检查通过，10人数值、2队长/团队总数、两条5px进度条无溢出，0网络和pageerror。独立审查修复结束时29:28仍提示待达标，并经专项复核确认；约定与diff检查通过，Git巡检为 `--no-fetch` 本地快照。本轮无前端改动，无commit、merge、push、部署、迁移、生产活动创建或钉钉推送。



## 2026-10-15 年度新签复购业绩榜底图版式（Codex，本地样张，未部署）



- 沿用 `codex/annual-battle-awards` 工作树。年度海报改用亮哥提供的1199×1312底图，原图与仓库资产SHA256一致（`c55b932f132ebfac3b11300391ec43a4aef698fdbdf903541729402d8edcbe4e`）；保持4、2、1、3、5领奖台及06—17表格位置，填入姓名、积分、新签数、复购客户数、USD金额与橙色进度条，底部附来源/分组/规则说明。

- 新总榜规则：达100%者先列、按积分降序；未达100%者按准确GMV/目标比例降序、再按积分降序。Fraction比较精确比例，Decimal计算积分；完全相同保持名单顺序。目标继续直接取Excel I列USD门槛，不引入汇率。前五总榜席位与达标获奖候选区分，第五名边界同分显示待裁定。

- 10/15只读镜像最近同步11:30:03，年度成员相关46笔新成交标记空，其中4笔涉及2026新签客户。亮哥确认先做版式，正式数据等标记核对后填入；新底图数据不完整时全部个人字段留待填，明确席位编号不代表排名。未修业务源、未发送。

- 版式样张全部使用示例姓名和模拟数据，顶部及页脚均明确标注。PNG/HTML/JSON在 `tmp/annual-layout-preview/`；交付PNG为当前会话visualizations目录 `battle-awards/2026新签复购业绩榜-版式样张.png`。原有带告警实绩预览属于10/14历史证据，不是本次正式数据。

- 战报/海报/迁移/调度隔离回归148通过；前端生产构建通过（仅原有体积提示）。实际Edge检查模拟、待填、完整、6人达标、长姓名/百万金额美分/极高进度5种场景，85字段17进度条无溢出、零pageerror和网络请求；过长数值先缩字，仍不适配则阻止出图。独立审查与字体修复专项复审无阻断；约定与diff检查通过，Git巡检为 `--no-fetch` 本地快照。未commit、merge、push、部署、迁移、创建生产活动或开启群推送。



## 2026-10-14 年度新签复购奖与11月PK战报（Codex，本地实现，未部署）



- 分支 `codex/annual-battle-awards`，工作树 `C:/Users/windb/.codex/worktrees/annual-battle-awards/commission-system`。临时战报提供两份模板：附件17人及精确2025基数、两队10人/队长；新增附件美元目标、新签复购客户去重与系数、合格前五、PK人均决胜/奖金/询盘展示、确定性海报和周一三五09:00/16:00。年度推送10/19—12/31，PK11月内；保留旧GMV战报行为。

- 亮哥确认使用现有专用群、PK相同频率、复购成果归原新签人、沿用OKKI镜像并显示同步时间。只读取真实镜像及当前绑定；17位年度与10位PK人员均匹配，凯丽对应凯丽比努尔·阿伍提。亮哥最终确认直接引用Excel I2:I18“评比需满足最低门槛”作为USD目标；取消汇率、分档和目标推算。2026 OKKI USD实绩直接比较附件USD目标。GMV/门槛/复购金额取USD，奖金仍CNY。新签/2026实绩不引用附件缓存。

- 17:00:02镜像快照存在47笔新成交标记空。已保留有效美元GMV并逐人用独立SQL核对17人合计；按附件I列美元目标直接比较，当前5人达GMV门槛、12人未达，但完整系数/排名仍待47笔标记确认。带告警预览已生成，正式调度阻止不完整数据；未修改业务源、未创建生产活动或开启推送。核对CSV及两张预览在本工作树 `tmp/battle-awards-preview/`，交付副本在当前会话visualizations目录。

- 迁移197接196，仅增加award_kind/award_rules，downgrade拒绝删基数。开发机未执行共享生产库迁移。独立审查修复运费抢新签归属、同分小数精度、Vue Proxy复制、PK部分数据误显示完整奖励；专项复查通过。

- 后端战报/海报/迁移/调度隔离测试143通过（含附件直接目标、精度和目标审计回归）；前端构建通过（仅原有分包大小/混合导入提示）；真实Vue夹具验证两模板创建及设置、前五、PK领先/队长/10人、单图预览、桌面/390px，零pageerror。约定与diff检查通过，git_sweep --no-fetch为本地快照。未commit、merge、push或部署。详见[规则与发布说明](requirements/2026-10-14-battle-awards.md)。



## 2026-10-17 部署提速（Codex，本地实施，未发布）



- 分支`codex/deployment-speedup`，基于已发布main `d821f507`。完成静态资源单轮摘要规划、源树扫描去重、Windows主站/PM独立npm快照缓存、跨host有界并行静态准备和线程安全计时/日志。所有准备成功才freeze；迁移、激活及恢复顺序保持。

- 静态规划基准：3366 assets×3份，4.653秒→1.135秒（-75.6%），计划完全相同；摘要读取23565→10101。资产合入3.966→3.704秒。真实181包依赖独立恢复14771文件字节一致，Vite/esbuild通过；本机npm ci14.777秒、缓存命中12.132秒，首次归档另需5.386秒。不能把本地降幅当作线上完整部署收益。

- npm缓存按包/lock、实际Node平台/架构/ABI、npm与有效配置隔离，特殊脚本/链接依赖不用快照；每组件最多3份完整配对缓存、单包512MiB。缓存故障不留半套依赖，目录短暂占用仅在未切换事实已核验时有限重试；同artifact跨host传输包独占，用后清理。

- 独立审查三项P2均修复并定向复核通过；最终受影响回归162通过/4跳过（43.93秒），扩大测试883通过/18跳过/3项既有失败。无生产写入；主工作区其他改动保留。

- [提速方案、基准及边界](reports/2026-10-17-deployment-speedup-plan.md)，发布机制见[部署入口](../deploy/README.md)。本轮尚未合并、推送或部署，线上完整耗时应在下一次授权发布后读回。



## 2026-10-17 部署候选自动清理与耗时检查（Codex，本地完成，未部署）



- 分支 `codex/deployment-retention-audit`。完整发布成功后，在既有发布锁内小批量清理有创建回执且满 7 天的源码/静态暂存候选；当前/两级回滚/执行源码/恢复与运行引用受保护，未知旧目录不接管。每轮最多8项、60秒目标间软预算，已开始项可完成。依赖链接仅解除链接本身，复制配置变化或未知业务数据保留；删除 intent 与独立读回可查，失败不自动重发。

- 新增 `--candidate-retention-only [--prepare-only]`，只做候选维护，预览不覆盖中断回执。已安装版本先于静态维护登记，避免维护失败扰乱回滚顺序。构建缓存、Python环境、业务文件、数据库和现有回滚静态目录不属于新增清理范围。

- 准备和完整发布持久记录逐阶段耗时；依赖/编译/PM内网/各主机资源保留独立计时，绑定实际revision/release_id；北京时间时间戳、单调时钟耗时，计时写盘故障只告警，不改变业务动作结果。

- 历史日志明确：依赖安装48秒，主站编译20.43秒；正式发布三套前端命中缓存，静态传输0 bytes；Office就绪重试6次。代码发现重复准备、静态暂存复制、保留预览/执行重复规划、串行SSH与无变种子检查。旧日志无阶段时间，尚不能精确分摊总耗时。本次办公室SSH握手超时，未刷新生产状态或重跑发布。

- 最终相关回归147通过/4跳过；扩大全套857通过/18跳过/3项既有失败，未修改主目录原样复现。独立风险审查已修复；严格增量约定、diff检查通过，Git巡检为no-fetch快照。详见 [机制检查报告](reports/2026-10-17-deployment-mechanism-audit.md) 和 [部署规则](../deploy/README.md)。未提交、合并、推送或部署，不影响主目录其他未提交工作。



## 2026-10-16 上传素材标签锁定选择（Codex，Git 交付，未部署）



- 分支 `codex/customer-media-tag-lock`。手动选中客户标签后可点击标签旁的锁图标锁定；锁定项在文件夹识别或确认创建新标签后继续选中，与识别结果一起写入各文件的标签快照；未锁定项正常替换，同一标签去重。解锁保留当前选择但允许后续替换，关闭上传窗口（关闭按钮、Esc、遮罩）、离开页面或刷新页面后锁定失效，不保存到客户标签库。

- 标签选择及锁定逻辑提取到 `useCustomerMediaTagSelection.js`；客户标签刷新按 ID 保留锁定，删除值从选择和锁定中清除。单选维度出现冲突时保留锁定项并提示先解锁，不把互斥组合加入上传清单。既有文件的快照不随解锁或关闭窗口修改。锁按钮仅已选标签可用，支持键盘，读取和上传期间禁用；金色闭锁表示已锁定，锁与删除按钮的点击区域分离，不增加切换动效。

- 验证：36 项客户素材 Node 回归通过；真实本地 Chrome 18 项关键路径通过，含已有文件夹识别/预览/筛选、锁定与解锁、匹配和新建标签保留锁定项、`tags_json` 上传参数、清单快照保留、三种关窗方式及页面刷新失效。1440px/390px 下锁按钮至少 28×28px、与删除按钮不重叠，Enter/空格及减少动态模式可用；页面错误为 0。所有业务接口为本地内存替身，无生产数据写入。截图、构建日志和巡检记录保存在主目录 `tmp/customer-media-tag-lock-integration-20261016/verification/`。

- 前端生产构建、严格增量约定及 diff 检查通过，保留既有混合导入/大分包提示；Git 巡检为 `--no-fetch` 本地快照。需求说明同步至 `docs/requirements/2026-08-13-customer-media-portal.md`。用户授权本次提交、合并推送至 main，主目录原有改动备份后保留；生产未部署。



## 2026-10-16 订单经营决策台筛选遮挡修复（Codex，本地修改，未部署）



- 分支 `codex/order-intelligence-filter-layout`。筛选卡使用 `position: relative` 时仍继承全局 `.toolbar` 的导航高度 `top`，造成视觉下移和指标卡覆盖；页面局部设置 `top: auto`，保持原有文档流和层级。

- 本地浏览器使用真实 OrderFilters、FilterBar 和页面 scoped CSS 隔离复现：修复前 99px 偏移造成 81px 重叠；修复后在 2383、1440、1280、820、390px 宽度下，收起/展开、查询/重置事件、滚动及横向溢出检查通过，筛选卡与指标区保持 18px 间距。使用合成数据，无生产请求；证据及复验脚本在本 worktree 的 `tmp/oi-layout/`，夹具位于 `frontend/tmp/oi-layout/`。

- 验证：前端生产构建、严格增量约定检查及 diff 检查通过；构建保留现有混合导入/大分包提示。Git 巡检已执行，为 `--no-fetch` 本地快照。



## 2026-10-16 新版订单发票录入布局与包装费用入口（Codex，Git 交付，未部署）



- 分支 `codex/invoice-entry-packaging`：新建时隐藏币种输入，编辑已有单据保留；订单号/发票号、下单日期和小满标记前移至联系与收货信息上方。单号框沿用备注金色边框，文字增至 16px、金色加粗。

- 物流与备注卡在运费右侧增加包装数量、包装费用录入；右侧结算栏同字段改为灰底只读跟随。保持原字段、保存契约、金额计算、数量不乘费用及预售运费归零规则，未改后端或旧版布局。

- 验证：前端生产构建、94 项相关 Node 回归通过；隔离真实页面在 1440/1280/390px 验证字段顺序、金色样式、新建/编辑币种显隐、包装实时显示、零值/负值截断/小数精度、合计、保存重开与预售边界。测试接口均为本地模拟，无生产请求。证据位于本 worktree 的 `tmp/invoice-entry-browser/`；构建保留既有混合导入及大分包提示。约定增量、diff 检查通过，独立审查无阻断发现；Git 巡检已执行，为 `--no-fetch` 本地快照。



## 2026-10-16 设计素材文件夹自动匹配客户标签（Codex，Git 交付，未部署）



- 分支 `codex/customer-media-folder-tags`。设计管理 → 上传素材：拖入或选择文件夹后，仅取顶层文件夹名称并删除全部空白，与当前客户已有标签匹配；命中后替换所有原选中项，文件夹及子目录内文件仅使用该标签。未命中时提示“发现新标签，是否自动创建并选中？”，确认后通过现有客户标签接口创建并绑定当前客户；取消跳过该文件夹，创建失败不按旧标签加入清单、不自动重发。

- 多个顶层文件夹分别保留对应标签快照；混合拖入的独立文件保留原手动选择。无预选标签也可添加文件夹，匹配期间暂停继续添加、修改标签和上传。仍沿用“加入清单 → 开始上传”的提交方式，不改变送审或发布流程。文件夹处理提取到独立 composable；需求说明同步至 `docs/requirements/2026-08-13-customer-media-portal.md`。

- 验证：26 项客户素材 Node 回归通过；本地 Chrome 浏览器 10 项关键路径通过，覆盖实际 drop 处理、选择文件夹、去空格、替换旧选择、确认/取消/关闭、多根目录及上传 `tags_json`，页面错误为 0；原有草稿预览及分组筛选回归通过。浏览器接口均为内存替身，未请求生产库。夹具补齐正式页面已有的全局 DetailDrawer / StatusBadge 注册。

- 前端 `npm run build` 通过，保留既有混合导入/大分包提示；增量约定和 diff 检查通过。`python scripts/git_sweep.py --no-fetch` 完成，为本地快照；其他 worktree/分支欠账保留。用户授权本次提交、合并推送至 main，主目录原有改动备份后保留；生产未部署。



## 2026-10-15 预售出库弹框加宽与产品区滚动（Codex，本地完成，未合并部署）



- `ShipmentSettlementDialog.vue` 从 760px 加宽至 1120px，沿用视口减 24px 的上限；正常录入和恢复原提交的产品表使用 `max-height=clamp(220px, 42dvh, 420px)`、固定表头、独立滚动和可聚焦滚动容器。产品列可查看溢出提示，数量控件尺寸与提交行为沿用原逻辑。

- 产品表复用 `density-compact`，33 行夹具的实测行高由 59px 降为 51px。用户明确要求的 1120px 宽度通过既有 `ui_component_exceptions.json` 按组件登记一处例外，并同步 DESIGN.md；没有修改宽度通用白名单或抬高债务基线。

- 验证：1440×900、1280×720、390×844 三种屏宽实测无页面横向溢出，产品区高度约 378/302/354px，滚轮及键盘滚动、表头固定、外层位置和首尾产品数量保留均通过；另有桌面/手机共 10 个取消场景和 6 项 UI 门禁回归通过。前端生产构建、严格约定和本次 diff 检查通过，保留既有混合导入/大分包提示。浏览器使用本地真实组件及合成 API，无生产请求；证据在本 worktree 的 `tmp/shipment-layout/`、`tmp/shipment-layout-cancellation/` 和 `tmp/shipment-layout-build.log`。Git 巡检为 `--no-fetch` 本地快照。



## 2026-10-15 预售批次取消入口与暂停提示（Codex，本地实现，未合并发布）



- 分支 `codex/presale-cancel-actions`。修复资金池预占金额被前端误判为实际批次付款、导致取消入口隐藏的问题。批次读取返回后端共用的 `actions` 判定和原因，取消命令继续校验当前权限、版本、资金与出库关联；不放宽实际付款、运费绑定、执行中/不确定或已生成出库单的保护。

- 后续补齐缺货等“明确失败、没有生成小满出库单”的手工取消：`review_required + failed`、无远端 ID/租约/基线、编号及快照完整、无确认历史的任务可从同一取消入口提交。先锁外 GET 精确单号，规范无单后重新授权并比对完整业务绑定，最终一次提交取消结算/任务和释放占用；保留原失败证据及回款，两条审计分别保留完整用户原因和无单核验依据。远端已存在、查不清、版本/权限/资金/确认历史变化均不释放占用；原失败任务不再调度或重试。

- 暂停提示明确保留数量和资金占用；取消按钮显示不可用原因。取消成功后校验回执目标与版本、清除旧报价，刷新可出库数量和当前结算详情；原回款与审计保留，后续报价使用释放后的资金池。数量输入在额度/可用状态变化时重建，避免组件挂载时写入的 ARIA 上限和禁用状态残留。

- 验证入口：`backend/tests/test_shipment_actions.py`、既有预售 runtime/settlement 测试；`frontend/tests/shipmentSettlementState.test.mjs`、`shipmentCancellation.browser.mjs`。浏览器使用真实 Vue 组件和客户端、本地替身 API，覆盖桌面/手机的暂停、取消、重新报价和不可取消原因；不代表线上业务验收。本次未新增生产写入、迁移、合并、推送或部署。

- 最终验证：SQLite 联合回归 144 项、Node 状态/回执/恢复回归 19 项、1440px/390px 两种宽度各五类页面场景通过。独占 MySQL 8.4.6 上新增手工取消专项 15 项全部通过，涵盖真实 JWT/当前权限、锁外查询、最终授权和资金/任务/确认历史变更拒绝、全表变更白名单、取消后新建与阻止旧任务重试；扩大状态回归累计 72 passed 后遇既有手续费断言失败，不能称 MySQL 全套通过。在未修改的 Git `220632a34cea90e054a04bdd1ae71b8d3cfa1a8c` 完整源码快照上独立复现 `test_original_funding_sync_guard[syncing-cancel]` 同一创建阶段失败：`presale_goods.bank_charge` 实际 0.00、旧断言期待 2；未改动费用逻辑或弱化断言。

- 前端生产构建、增量约定和 diff 检查通过，独立审查无阻断。构建保留既有混合导入/大分包提示；Git 巡检为 `--no-fetch` 本地快照。最新浏览器证据在本 worktree 的 `tmp/shipment-failed-cancellation-browser/`，构建日志为 `tmp/presale-failed-cancel-build.log`，原版本复现日志为 `tmp/failed-cancel-baseline-pytest.log`；三个独占 MySQL 实例均正常关闭。测试使用合成业务数据和远端替身，没有生产写入。

- 收尾：Vite 本地预览已停止。自动审批拒绝清理本任务的独占 MySQL 数据目录和原版本源码快照，工具仅返回 `blocked by policy`；未改用其他路径绕过，`tmp/failed-cancel-*-mysql-*`、`tmp/failed-cancel-baseline*` 及日志保留。此限制不影响功能实现，但不能宣称临时目录已清理。



## 2026-10-15 WhatsApp 手机扫码失败调查（Codex，Git 交付，未部署）



- 现场只读确认本次凭据未注册、没有设备身份；15:43:13 发生内部 `authorization_unavailable` 并保护暂停。已记录的 133 次后端授权请求均 HTTP 200，旧日志无失败细分和耗时，不能锁定唯一根因。rc14 缺少上游提及的注册刷新处理，但尚无本次触发证据。

- `codex/whatsapp-pair-diagnostics` 补固定白名单诊断：配对阶段、通知名称、断线码、授权失败类型/耗时；不记录二维码、JID、凭据、正文或异常原文，不改变保护暂停和协议处理。用户授权本次合并推送；未部署或恢复账号，下一步需发布诊断候选后由持有人重新扫码取证。

- 验证：Connector 串行全套 49 项、非东八区诊断 4 项、语法/严格约定/diff 检查通过，独立审查无阻断；并行检查曾触发旧 500ms 租约用例时序失败，未改断言，已串行复验。Git 巡检为 `--no-fetch` 本地快照。

- [调查、证据与验收边界](reports/2026-10-15-whatsapp-pairing-diagnosis.md)。



## 2026-10-15 发票联系信息折叠与运费录入优化（Codex，Git 交付，未部署）



- 分支 `codex/invoice-editor-contact-freight`：新版新建/编辑共用客户资料折叠；联系人、电话、邮箱、收货地址四项全有才默认收起，空白按缺失处理，缺项展开。可手动查看修改，补齐时不抢焦点，编辑回显保留本单快照，客户/联系人异步切换沿用序列保护。

- 运费统一在左侧快递渠道下面录入，右侧只读同步同一字段；保存、合计、包邮标记及预售运费禁用/归零规则沿用原逻辑。折叠使用 `v-show` 保留输入组件，避免地址自动高度计算在卸载后报错；窄屏网格按内容排布，避免两栏退为单栏后互相覆盖。

- 验证：86 项相关 Node 回归、前端生产构建、增量约定检查通过，独立审查无待修问题；实际浏览器 1440px/390px 验证客户完整/缺项、键盘展开、修改、运费只读同步/零值、保存重载及预售禁用。所有业务请求为内存替身，未触达生产库。构建保留既有混合导入/大分包提示；Git 巡检为 `--no-fetch` 本地快照。

- 回归入口：`frontend/tests/invoiceContactFreight.browser.py`，夹具 `frontend/tests/fixtures/invoice-contact-freight/`。本次交付范围为合并推送至 main，不含部署；主目录其他改动备份保留。



## 2026-10-15 WhatsApp 二维码与关联恢复（Codex，Git 交付，未发布）



- 办公室 Connector 直连 WhatsApp 超时，本机 1080 HTTP 代理 HTTPS 200/WebSocket 101；补专用代理接入。解绑后旧绑定仍 pending 导致再次关联 403；修复解绑关闭会话、历史停止会话退出待处理队列、停止状态安全回读。有效未知操作不重复 POST，原撤销授权不恢复。

- 后端隔离回归 44 项、Connector 全套 45 项通过（含真实本地 WebSocket 与历史下载 CONNECT 传输）；独立审查发现的历史下载 dispatcher 缺口已修复，约定检查和本地 Git 巡检完成。用户授权本次合并推送，保留主目录既有修改；不含生产部署或代理配置。真实二维码/扫码尚未验收，上线仍需明确授权。

- [现场证据、修复与上线范围](reports/2026-10-15-whatsapp-qr-recovery.md)。





## 2026-10-15 公告图片点击查看原图（Codex，Git交付，未部署）



- 分支 `codex/announcement-image-preview`：右上角公告通知 → 选择公告 → 点击正文图片，打开原图预览，支持缩放、旋转与适应窗口/原始尺寸切换；关闭预览保留当前公告，焦点回到图片。Enter/空格可打开，Esc 只关闭最上层预览。

- 复用 `KnowledgeImageView.vue` 的鉴权 Blob 与 Element Plus 图片预览，不重新请求图片；同组件的知识文档阅读模式同步支持预览，编辑模式保留原有图片选择和编辑。加载失败图片无预览入口，组件卸载后丢弃迟到的加载结果并释放 Blob URL。

- 验证：公告 Node 回归 9 项、既有图片上传/粘贴/保存/编辑浏览器回归、前端生产构建、约定检查通过；隔离浏览器验证 1280px/390px 的通知入口、阅读状态、1600px 原始图片、缩放、键盘、焦点、公告切换与加载失败状态通过。业务请求全部使用本地替身；构建保留既有混合导入/大分包提示。Git 巡检为 `--no-fetch` 本地快照。

- 本次交付范围为合并推送至 main，不含部署；回归入口 `frontend/tests/announcementPreview.browser.py`，夹具 `frontend/tests/fixtures/announcement-preview/`。



## 2026-10-14 内贸订单详情操作权限拆分（Codex，已授权合并推送部署）



- 分支 `codex/domestic-operation-permissions`：新增 `domestic_report:write`（代报工、选工人、撤销报工）与 `domestic_skip:write`（异常跳过、跳过审计及撤销跳过）；按钮与后端接口同步校验。角色权限矩阵展示两个独立中文选项。

- 既有 `domestic:write`/`domestic:admin` 不替代新权限；seed 不自动补授普通管理员及既有角色，super_admin 保留平台豁免。上线重启后需在角色管理显式分配，重新登录刷新权限；小程序报工与订单阅读范围不变。撤销他人报工仍需管理权限，已发货、下游实际报工、异常原因与幂等保护保留。

- 验证：隔离 SQLite 联合后端 172 项通过；补充管理员撤销边界后权限专项 39 项通过（属于联合测试的扩展，不重复累加）；前端按钮显隐/条件工序/权限矩阵 14 项及 `npm run build` 通过；独立审查无阻断。构建保留既有混合导入/大分包提示；约定增量与 diff 检查通过，Git 巡检为 `--no-fetch` 本地快照。

- 已完成本地实现与验证；用户已授权合并推送及完整生产部署，执行结果另行登记。API 权限说明已同步。先前“管理员创建发货批次明细为空”的原因已定位，本次未改变发货权限。



## 2026-10-14 回款删除与内网 HTTP 修复（Codex，Git交付，未部署）



- 本轮按亮哥“合并推送”授权，将回款删除入口及统一浏览器兼容修复纳入main交付；实现与验证历史保留在以下条目及两份专题报告。摄像头不改，无生产权限修改、业务写入、部署或数据库迁移。

- 主目录未提交改动按SHA256备份并核验，整合时保留既有文档整理与历史；Git交付不代表生产功能已上线。

- 接入最新main后，隔离SQLite后端联合回归221项、Node相关154项、完整前端构建、基点覆盖本次提交的严格约定检查及diff检查通过。此前内网HTTP浏览器与独立审查证据保持有效；原有invoice controller夹具缺依赖单独记录。



## 2026-10-14 内网 HTTP 统一兼容修复（Codex，本地实现，未部署）



- 同 `codex/receipt-delete-entry` 分支：23个随机标识调用文件接入安全随机UUIDv4工具，保留原提交/重试生命周期；9个主站复制调用文件和手机素材页4个入口接入共享复制工具。手机页失败时提供实际链接手动复制，不报成功、不记复制动作；Vite生产输出包含同源码模块。摄像头按要求不改，无生产权限或业务数据写入。

- Node相关151项及回款列表3项通过；真实LAN HTTP复制粘贴、拒绝复制、焦点恢复、手机dev/生产构建、两角色补登记、批量回款与发货结算三宽度恢复测试均通过，业务API均本地替身。构建与独立复审通过。原有invoice controller测试夹具缺少依赖已用HEAD原测试复现，单独记录，未称全文件通过。

- 未合并、推送或部署；[实现及验证记录](reports/2026-10-14-browser-http-compatibility.md)。



## 2026-10-14 内网 HTTP 补登记回款无响应（Codex，本地修复，未部署）



- 对「翟 #261027」只读核验：所属业务员已有 `receipt:write`，生产服务允许访问且无登记阻塞；未修改生产权限或新建回款。

- LAN HTTP 下 `crypto.randomUUID` 缺失，弹窗 setup 抛错且未发起登记请求；相同访问环境下普通业务员和管理员均复现。改用 `crypto.getRandomValues` 生成 UUIDv4，单弹窗固定 request key，保留失败后重试幂等标识。

- 实际 LAN HTTP 浏览器两角色回归通过：打开弹窗、模拟上传、首次503保留资料、同键重试成功，全部业务API本地拦截；UUID格式及两次payload相同断言通过，独立只读复审无阻断。同 `codex/receipt-delete-entry` 分支保留，未合并、推送或部署。详见[验证记录](reports/2026-10-14-receipt-delete-entry.md#内网-http-补登记回款无响应)。



## 2026-10-14 单笔回款删除入口（Codex，本地实现，未部署）



- 分支 `codex/receipt-delete-entry`，独立worktree：订单「实际回款与待收」和回款详情底部新增删除入口，沿用 `receipt:delete` 当前数据库权限及本人订单范围，不自动修改角色授权。普通未发送款本地作废；已同步款最多一次小满删除请求，核实删除后归档，保留金额/手续费/凭证/自动生成意图/审计，不退款、不改订单或出库、不自动重建回款。

- 未知结果显示「删除待核验」，业务员可从原入口继续GET核验；额度继续冻结，后台回读、其他编辑/恢复及整单删除不能覆盖原删除意图。原生成意图保留converted。索引未反映移除时，等待现有后台重建后刷新资金汇总再补登记；无schema变更或手工改索引。

- 隔离SQLite相关联合回归220项、补充删除专项/证据39项、Node 11项、7组实际浏览器交互与最终前端构建通过，独立审查发现的后台回读竞态已修复且独立复现复审通过。审计只存财务证据，不存提供方私有文件URL。约定/diff检查通过，Git巡检为no-fetch本地快照。未合并、推送、部署或再次操作生产回款；详见[实现及验证记录](reports/2026-10-14-receipt-delete-entry.md)。



## 2026-10-14 物流跟踪分页被裁切（Codex，本地修复，未部署）



- 分支 `codex/tracking-pagination`，独立工作区 `C:/Users/windb/.codex/worktrees/tracking-pagination/commission-system`。分页进入表格卡片后，页面仍限制 `100vh - 100px` 高度并隐藏溢出，表格卡片被 flex 压缩，普通滚动无法到达分页；模拟运单在 1440×900 下复现。

- 移除旧页面高度与 flex 限制，让主内容区按内容滚动；CSS 全屏卡片显式允许纵向滚动。只调整物流页布局，不改变查询、分页参数或业务数据。

- `frontend/tests/trackingPagination.browser.mjs` 与真实 MainLayout/TrackingList 隔离测试入口覆盖 1440×900、1366×768、1024×600、390×844：正常翻页、每页100条、全屏翻页均通过，无浏览器运行异常。测试拦截全部 API，不连接业务库；截图和结果保存在 `tmp/tracking-pagination/`。

- 前端 `npm run build`、`python scripts/check_conventions.py` 与 diff 检查通过；构建仅有已有分包大小/混合导入提示。Git 巡检为 `--no-fetch` 本地快照。未提交、合并、推送或部署。



## 2026-10-14 内贸客户提成分配与订单快照（Codex，Git 交付，未部署）



- 分支 `codex/domestic-commission-snapshot`：新客户为保存时归属销售默认配置 4%；客户管理、下单就地建档和导入新客户均覆盖。客户编辑支持 1～2 人直接提成率，新建订单选客后展示分配及合计，配置变动返回 409 更新显示后再提交。

- 首次保存业务单（含草稿）同事务保存人员/姓名/比例快照；客户调整、人员改名/停用、提交/重审、追加明细和幂等重放保留快照。草稿实际换客户重建并审计；生产单不参与，公开进度不返回提成。历史缺快照不根据当前配置回填。

- 新迁移 `196_domestic_commission` 接 `195_main_portal_merge`，只建两张空表。上线前需配置存量客户的分配；未配置阻止新业务单，已有单正常编辑不受影响。生产升级只能走正式部署入口。本次不计算/发放提成，不改共享数据库。

- 独立审查发现并修复 MySQL 旧 read view、旧建单请求指纹兼容和换客快照事件客户归属问题，复审通过；前端构建、3 项展示逻辑与 11 项浏览器交互通过。原始 HEAD `974bfd8a` 已复现一个与本次无关的终止订单发货错误文案断言失败，保留业务行为和原断言。

- 本次按亮哥授权合并 main 并推送 origin，未执行生产部署或迁移。截图随 Git 交付，原始验证与主目录保护材料保留在 `.deploy_state/domestic-commission-main-20261014/`。最终测试及使用边界见 [实现记录](reports/2026-10-14-domestic-commission-snapshot.md)。

- 最终整个内贸域回归 1002 通过、1 个上述原有文案失败、1 个隔离 MySQL 可选测试跳过；严格约定检查与 diff 检查通过，Git 巡检为 `--no-fetch` 本地快照。



## 2026-10-14 WhatsApp业务号关联失败（Codex，已合并推送并部署）



- 北京连接器回环8787指向色块服务（健康404）；办公室唯一Baileys connector健康200。云端关联走错服务，原始创建错误被回查404覆盖。

- 分支 `codex/whatsapp-bind-error`：补云端域路由及原始错误保留；办公室另有同步锁账号后HTTP、connector回调再锁账号的互等路径，已改无锁fetch后锁定当前读验授权/游标，pending回查前释放锁，停止状态不再无限轮询。后端50项、部署99项、前端6项通过，独立审查通过。

- 最近关联13:37创建成功后自动同步两次失败authorization_unavailable、刷新502；13:38用户已发起撤销，现revoke_pending/consent revoked，保持该授权。后端与前端需普通应用发布，路由专项不能替代；并发回归为隔离SQLite，真实扫码与MySQL双事务未验收。

- 完整前端同源码镜像构建通过，临时依赖junction清理被自动审批拒绝并保留；构建证据在tmp/whatsapp-build。

- 用户授权后，修复4242440b接入最新main、合并推送974bfd8a；两地应用受管发布准备/正式均exit0，schema195不变，无迁移，发布身份47c2429b76ce4571b61623d692f86792。静态保留清理结束，发布锁释放。

- 两站WhatsApp路由已受管激活，配置摘要与候选一致。三个入口账号/关联查询均200，已有撤销关联显示revoke_pending且无QR；北京运行环境登录JWT经路由也通过办公室鉴权。原账号授权字段完全保留，两域前端摘要与构建一致；未代重新授权，真实扫码/历史同步仍待持有人验收。证据见主目录.deploy_state/whatsapp-bind-release-20261014/及[修复记录](reports/2026-10-14-whatsapp-bind-error.md)。



## 2026-10-14 出库费用行误触发整单补验（Codex，Git交付；固定单据已纠正，未部署）



- 分支 `codex/shipping-fee-recheck`，独立 worktree `C:/Users/windb/.codex/worktrees/shipping-fee-recheck/commission-system`。只读审计确认“翟 #261023”/记录93362/检验651的实物和发货备注未改；10月13日22:39清理两条重复 `Other Items` 费用行时，同步事件8109误将整单照片5760失效并自动撤回。10月14日已补拍此前缺失的实物明细342498，当时阻塞仅为错误的 `__whole__`。

- 费用行新增/变更/删除与实物变化分开计算，同步预览和完成采用同一判定；不误触发自动撤回/照片失效，实物与费用互换、未知身份、真实实物/备注变化仍需补验，已有待补验/失效证据保留。无数据库迁移或前端改动。

- 原实现新增费用回归先复现失败；最终隔离 SQLite 同步/补验/共用手机/镜像刷新联合回归203项通过，严格约定检查与diff检查通过，Git巡检为 `--no-fetch` 本地快照。独立 agent 审查无阻断问题，建议的 `auto_recall=True` 与同步级已有补验保留覆盖已补齐；仅既有JWT和SQLAlchemy弃用警告。

- 用户明确授权“允许移除整单补拍要求恢复有效性”后，固定对象重新只读预检通过，仅将事件8109的 `stale_media_ids=[5760]` 和 `required_recheck_ids=['__whole__']` 纠正为空；事务内新增维护审计8520。生产独立连接逐字段回读确认其余同步字段、全部检验字段与8张照片完整保留，草稿/版本1不变，未代提交。写入脚本默认dry-run、锁序沿用Invoice→同步事件→检验→媒体，镜像锁之前使用当前锁定读取；写前完整备份先于UPDATE，未知提交结果禁止重跑。

- 恢复材料与预检/回读证据保留在主目录 `.deploy_state/shipping-fee-main-20261014/evidence/`；固定对象脚本为 `repair-261023-fee-recheck.py` 与 `readback-261023-fee-recheck.py`。用户已授权合并main并推送origin，最终提交与保护校验以该目录Git交付回读为准；本轮不执行部署。



## 2026-10-14 出库单查询性能（Codex，Git 交付，未部署）



- 独立分支 `codex/outbound-search-performance`；目标为 leshine.cloud 出库单打印页查询「翟 #261023」。镜像客户归属改为用户客户集合子查询，免逐单检查；首页空结果免重复计数，后续空页仍返回真实总数。

- 北京云端只读、同一事务快照、每组 3 次候选/原代码处理函数对比：目标带归属查询 540→134ms、首次列表 708→151ms、空结果 930→42ms；6 组完整响应 SHA256 相同。未向运行服务写入候选代码，未变更业务数据、权限或 schema；未完整复现用户浏览器近 5 秒端到端等待。

- 105 项受影响回归、独立 agent 审查、严格约定检查和 diff 检查通过；本地 Git 巡检已运行（`--no-fetch`，本地快照）。用户已授权提交、合并 main 并推送 origin，最终结果以远端回读为准；本次不部署。证据与边界见[性能验证记录](reports/2026-10-14-outbound-search-performance.md)。

- 用户补充截图确认实际请求为 `www.leshine.cloud/api/shipping-inspection/outbound-records`，线上整模块经北京→新加坡→办公室转发。未鉴权即时 403：本地直连公网 1.30–1.83s，经截图同端口 MonoCloud 代理 2.29–3.27s；北京本机约 5ms。此前北京处理函数计时未覆盖实际转发链路。已补北京纯列表 exact 本机路由候选，其他子路径/媒体/写入仍办公室；41 项专项路由测试和独立复审通过。两端配置读回的数据库身份、JWT 及相关源文件一致；已基于线上配置仅在本地渲染两处受管块并验证幂等，未执行生产 prepare、激活或部署。后续需应用发布与 `--shipping-video-routing-only` 专项分别生效，并验收真实登录请求。

- 用户进一步要求打印、Word 也在北京处理：已先核对北京运行进程环境、办公室 NSSM 配置覆盖/.env 和早于进程启动的源文件；数据库/JWT、当前与旧版二维码密钥、二维码挑战摘要、小满 base/client 配置和共享 token 全一致。两端使用现有 token 读取固定目标均 200、出库身份/负责人一致，且实际内存生成含二维码 Word 成功；探针无 token 刷新、业务 POST 或 DB 写入。新增窄正则仅放行 print-data/word 到北京，其余上传/媒体/同步/删除继续办公室。43 项路由回归、170 项打印/同步回归通过；两个旧打印测试补齐替身字段/关键字支持，未弱化断言。应用原有打印状态锁和 token 懒刷新提交保留，不能把打印描述为严格无写。配置候选仍未部署。



## 2026-10-14 公告图片外框与比例（Codex，Git 交付，未部署）



- `codex/announcement-image-ratio`：原图保持比例，但 display 高度上限 640px 把 100×2000 长图缩成 32×640；灰底、120px 最小高度及 8px 内边距造成大框。已移除加载成功后的外框/灰底/内边距和高度上限，仅超出正文宽度时等比缩小；选中时描边只围绕图片，说明与删除控件保留。

- 浏览器六组尺寸/桌面与 375px 窄屏验证通过，100×2000/600×1800 长图完整显示，小图保持原尺寸，保存规范属性；选中框不占布局。原文件选择/原生粘贴/失败保护浏览器回归通过；Node 18 项、前端生产构建和严格约定检查通过。

- 本次只改展示，未改上传/COS/持久数据；用户已授权合并 main 并推送 origin，结果以远端回读为准；未部署。证据归档在主目录 `.deploy_state/announcement-image-ratio-main-merge-20261014/evidence/`，规则见 `docs/module-notes.md` 知识库图片段落。



## 2026-10-14 待审核角标静默刷新（Codex，已授权合并推送，未部署）



- 分支 `codex/quiet-review-badge`：内贸待审核数量请求关闭全屏遮罩，轮询改 60 秒；焦点与可见性事件合并，慢请求不重叠，成功操作仍补查更新。

- 失败保留上次数量；首次未知不显示 0。组件退出、账号或权限变化取消旧请求，迟到结果不能覆盖新身份。

- 34 项相关 Node 回归、8 场景真实 Edge 受控接口验证、完整构建、增量约定检查通过；0 真实业务 API 请求。旧鉴权测试替身缺少反馈模块导入，在未修改 HEAD 也复现，单独记录。

- 用户已授权本次提交、合并 main 并推送 origin；以远端回读为准，未部署。详见[修复与验证记录](reports/2026-10-14-quiet-review-badge.md)。



## 2026-10-14 发票明细表 UI 约定修复（Codex，已授权合并推送，未部署）



- 独立分支 `codex/invoice-ui-conventions`；产品/配件表16处固定width改min-width，数字控件用自身类撑满单元格，价格内部样式覆盖回到既有基线1；未改基线或业务计算。

- 69项受影响Node回归、5场景/10组件真实Edge布局与交互验证、原Vite配置同源码完整构建通过，独立审查无阻断项；约定门禁原17项已消除，其他冻结债务保留。0真实API请求。

- 用户已授权本次提交、合并 main 并推送 origin；未部署。验证依赖解析/源码镜像、临时链接清理拦截与证据见[修复记录](reports/2026-10-14-invoice-ui-conventions.md)。主目录既有整理和其他修改保留。



## 2026-10-14 内贸规格默认价（Codex，Git交付，生产数据已修正，代码未部署）



- 分支 `codex/domestic-spec-price`；用户已授权提交、合并main并推送origin，最终结果以远端读回为准，未部署。普通订单修改定价规格后刷新默认价和价格快照，保留成交价；同次改价用新原价校验，真实偏差仍审核，失败完整回滚。锁序与建单一致。

- DO20261013-003/A2（订单255/明细447）默认价已由2530修正为2498；按用户最终确认，保留实际生产中状态及扣款4496。独立全列读回：成交价、A1、订单、钱包和扣款流水不变；目标价格偏差标记false。修正留有备份与审计，不篡改真实审批。

- 新增13项回归通过，原实现9项失败证明缺陷；受影响8组联合验证477 passed、1 skipped，排除1项已在主目录复现的旧迁移head硬编码失败。完整门禁既有17项发票UI失败在主目录同样存在；增量约定无发现，独立审查通过，diff检查与本地Git巡检完成。

- 规则与数据证据见 [修复记录](reports/2026-10-14-domestic-spec-price.md)。主目录未提交文件及其他worktree未动；固定对象脚本与恢复证据保留在主目录 `.deploy_state/domestic-spec-price-repair-20261014/`。



## 2026-10-14 顶栏公告主题色圆点（Codex，Git 交付，未部署）



- 分支 `codex/announcement-unread-dot`。数字角标改为右上角 8px 主题色圆点，未读数 > 0 时才挂载；常亮中心 + 1 秒扩散淡出层，移除旧光晕及左下光点。减少动态偏好保留静态圆点；未读数量仍用于 title/aria-label。

- 控制器 8 项回归、生产构建与真实组件浏览器验证通过；覆盖已读失败/成功、0/1/120 未读、主题色、动画帧、触屏及减少动态。增量约定 0 问题，全量仍有既有 17 项发票 UI 门禁问题。

- 用户已授权合并 main 并推送 origin，结果以远端回读为准；未部署或修改生产已读数据。规则与证据见 [公告提醒验收](requirements/2026-10-10-announcement-inbox.md)。



## 2026-10-14 公告大图上传（Codex，Git 交付，未部署）



- `codex/announcement-large-image`：编辑公告约 2.2M 图片在 30–40 秒失败，与共享图片上传继承 30 秒超时一致。图片请求放宽到 180 秒；大图按 2400px 上限尝试同格式压缩，保留 PNG/WebP 透明背景；错误区分超时、断网、413 与业务信息，无自动重发。

- 线上只读确认北京 `knowledge` 已启用 COS、应用限制 10MiB。浏览器先传业务后端再写 COS；没有逐段耗时证据，不认定 COS 写入慢。

- Node 21 passed；真实浏览器约 34 秒 XHR 一次请求成功，压缩/透明背景及原有图片编辑回归通过，构建通过。约定脚本受既有 17 项发票 UI 问题阻断；差异检查、Git 本地巡检已执行。

- 用户已授权合并 main 并推送 origin，最终结果以远端回读为准；未部署或生产上传。证据及边界见 [大图上传修复](reports/2026-10-14-announcement-large-image.md)。



## 2026-10-14 出库单库存详情（Codex，合并推送交付，未部署）



- 分支 `codex/outbound-stock-details`；用户已授权提交、合并 main 并推送 origin，最终结果以远端 main 回读为准；未授权部署。交付代码与报告保留在主仓库。

- 出库单每行新增「库存详情」抽屉；支持待库存任务与正式单，展示需求、目标仓库可用/实存/不可用数量、缺口、SKU、原单行号及同步时间；缺失资料显示待核对。只读 GET 沿用出库权限/归属，已核实明细快照优先于旧镜像。

- 只读核对「翟 #261025」：invoice 1080 / order 105855231969009 / task 593，目标仓库 8193514242746；第 6 项平型 18/#P2/8/1g（产品 6481），需要 100、可用 40、缺 60、实存 500。小满创建报错序号与库存镜像一致，库存远端查询 scope 不足。没有补库、重发或修改业务数据。

- 后端库存详情/队列 43 passed；独立审查通过。构建通过；项目约定检查仍有 17 项发票编辑 UI 基线问题，本次新增 UI 检查项已修正。完整证据见 [库存详情交付记录](reports/2026-10-14-outbound-inventory-details.md)。



## 2026-10-13 公告群ID误配保存修复（Codex，验证完成，待发布）

- 北京只读确认线上c797c45e/schema186：无已发布公告，仅两条failed和两条queued通道测试。原所有未完成投递阻断换群导致误拦截，未修改生产记录。
- 更换群ID/机器人时，仅原子取消无业务关联、无回执/发送时间的test queued/retry/failed；保留原目标、载荷、错误和审计。当前锁定读防旧ORM/claim竞争；真实公告及发送中/不确定任务仍锁定。重置验证/推送/周报，旧配置测试不可复用。
- 公告78项回归通过（19项新增），隔离SQLite/模拟HTTP，独立审查通过；增量约定0问题、diff检查通过。全仓仍有17项既有发票UI问题，no-fetch巡检只代表本地快照。
- [修复报告](reports/2026-10-13-announcement-target-correction.md)。未合并/推送/部署；生产发布需本次明确授权及办公室SSH入口恢复（本机127.0.0.1:2223拒绝连接，北京只读可用）。原人工取消uncertain后的披露漏判另行保留，未扩大本次业务边界。

## 2026-10-13 翟 #261023 重复费用修正（Codex）



- 已按授权修正生产订单1067/小满26568及出库单：旧35+81.84费用删除，保留116.84，订单614.02、出库573.98；本地误绑UID已纠正。

- 原回款1147已通过标准重试/发送恢复，小满ID105852674092690；独立GET确认本金614.02已生效，方舟含费644.72及手续费30.70、原凭证不变。

- 五张验货照片保留；正式同步流程撤回原验货，需仓库补拍整单照片并重新提交。未代验货、未外发通知。

- 同商品多行身份匹配及受理待核对保护已在codex/invoice-261023-repair修复，独立审查通过；SQLite200、独占MySQL64通过。全约定检查仍被既有17项UI基线阻断，本次增量规则0问题。

- 用户已授权本次修复合并main并推送origin；代码未部署，Git交付结果以origin/main回读为准。详见[修复记录](reports/2026-10-13-invoice-261023-fee-repair.md)。



## 2026-10-13 生产历史与Agent修复主线交付（Codex）



- 用户明确授权将本次生产保留的迁移历史和Agent部署修复合并回main并推送，保留主目录已有修改。交付包含183/186门户历史、195双父迁移节点、部署恢复与Connector准备预检、旧Agent安全暂停和云端原模型复用；不包含主目录其他未提交工作。

- Git整合前对主目录29项未提交文件逐字备份并保存patch、状态和SHA256清单，暂存区为空。恢复时保留已有文档内容，生产报告由原未跟踪文件纳入版本控制；恢复证据保存在主目录tmp/full-main-integration-backup-20261013。

- 本次只执行Git交付；生产主平台仍a7d39aaa/schema195，专用Agent仍3c7448cc，未重复部署、迁移或模型探针。部署与独立审查证据见两份2026-10-13报告；实际推送结果以origin/main读回为准。



## 2026-10-13 旧研究任务收尾与专用Agent发布完成（Codex）



- 用户追加授权核验收尾task251/customer628并更新Agent。原private enrichment uncertain gate保留，事实0；现有API一次重领、一次完成research_gap_v1。旧Run267取消并保留、新Run268 completed，task completed/not_required，正式账号/事实/档案版本逐字不变，实际客户补全GET200。

- 专用Agent统一deploy.bat七阶段及最终exit0，实际runtime3c7448cc、active/enabled、Gateway RPC passed、原mimo-v2.6-flash及云key/地址不变，token11身份保持，旧7原inactive。heartbeat0m，不自动消费队列、不开邮件；主平台仍a7/schema195。

- 修复新版controller安全暂停旧runtime和云端模型复用入口：精确unit/旧ready检查后暂停，其余制品检查保留；reuse旧模型证明/key，拒绝漂移，最小模型探针仅一次，未知不自动重发。回归59 passed/1 POSIXskip、MCP17通过、独立审查完成，原17项UI基线保留。

- 实际安装版SDK/stdio以ark-sales用户探针通过：工具schema含research_gap_v1、task251 context completed、gap contract正确；没有90:* running研究。源文件摘要与本地一致。受保护原始快照仅云端；脱敏回执/日志.deploy_state/sales-agent-followup-20261013，旧服务配置保留。详情[追加更新记录](reports/2026-10-13-sales-agent-upgrade.md)。代码/195历史保留codex/full-main-production，本轮未推origin。



## 2026-10-13 最新main主平台生产发布（Codex，独立研究Agent待旧任务解锁）



- 用户授权根据远端全部最新合并代码部署。origin/main基点77622edf，生产固定候选a7d39aaaffff6a9d5337ecaac60edb4f3c86fcb2保留f526生产门户/恢复历史并包含全部main。两台实际HEAD一致，deploy.bat完整发布exit0，publish succeeded/deferred=[]；资源保留后检三目标succeeded，服务及两公网health200/connected。

- 共享库实际195_main_portal_merge，五步前向迁移仅186_domestic_delivery/192/193/194/195，八张新表读回存在，schema-writers completed。没有stamp/downgrade。原27处主目录修改逐字备份核验，不纳入发布；此新交接段单独追加。

- 预售批次先出库后回款、导航、内贸交付、WhatsApp/Baileys和助手、编辑器插图、小图喜报及研究资料不足主应用API/UI已发布。新Connector认证health200；旧4账号保持旧provider/pending，消息0，未重绑、未外发聊天或模型请求。出库legacy与timer active/enabled，邮件仍inactive/disabled；两地主站制品一致，其他三个静态目标未变。

- 后端898 passed/2 skipped；部署805 passed/18 skipped/1已在未修改main复现的storage mock失败；最终迁移/环境28 passed，隔离MySQL升级1 passed、前端52、Connector41、真实入口预检4 passed。17项原UI基线问题保留。独立迁移/发布审查完成。

- 独立Agent仍a9f0cd88/active/heartbeat0m，MCP无research_gap_v1。task251/customer628仍running、lease过期；专用发布器要求旧任务先结束，已async询问是否纳入该任务核验收尾，答复前保留事实和服务，不伪造完结。因此Agent端闭环尚未更新。

- 195及生产门户历史在codex/full-main-production，本轮未推origin（仍77622edf）；后续主线发布必须先合入已运行迁移历史，不能用194图覆盖195库。部署及恢复证据.deploy_state/full-main-release-20261013-r2，首个快进准备失败记录单独保留。详见[生产发布记录](reports/2026-10-13-full-main-production-release.md)。



## 2026-10-13 预售按批次先出库后回款（Codex，Git交付，未部署）



- 分支 codex/presale-credit-batches，独立 worktree C:/Users/windb/.codex/worktrees/presale-credit-batches/commission-system；基点c15b1d2c。本轮按用户授权合并main并推送origin；未部署，未写生产/小满或共享库；主目录已有27处修改备份并独立保留，不纳入本次提交。

- 每批冻结 payment_term，默认及历史先付款；信用批保留应收、真实欠款和原回款引用，检验完成仍可后补款，后补款及未发送纠错不回退出库。历史正常欠款允许下一先款批按自身资金规则出库；真实已生效资金失效仍阻断。回款提供历史信用批候选，多候选明确选择并冻结目标版本；一次到账仍每订单选择一批。

- 无新表/列/迁移。运费waiting_target精确绑定、共享预付款多批回读和旧版报价余额读取已覆盖。受影响后端312通过，最终信用/runtime63通过（重叠）；owned MySQL真实权限/并发/陈旧快照6通过；Node27通过；真实Vue/Chrome合成API桌面1440/手机390/320关键路径和生产构建通过；独立复审无阻断项。

- 严格约定检查保留主目录同样的17项产品表UI基线问题；git巡检已跑no-fetch，已有186编号分叉不在本次修改范围。正式小满“先出库后回款”完整顺序尚未联测。详见 [验收记录](reports/2026-10-13-presale-credit-batches.md) 与 [业务规则](requirements/2026-10-13-presale-credit-batches.md)。

- 与main个人收藏导航1eca312a整合后，受影响后端含导航327 passed、Node27 passed、生产构建通过；仅handoff冲突，两项记录均保留。

- 测试进程已停止，无本任务mysqld残留；临时数据库目录清理被工具自动审批拦截（blocked by policy，未提供详细原因），tmp/credit-mysql至credit-mysql-6保留。日志、运行元数据和页面证据已保存。



## 2026-10-13 常用导航（Codex，Git交付，未部署）



- 分支 `codex/favorite-navigation`；worktree `C:/Users/windb/.codex/worktrees/favorite-navigation/commission-system`。侧栏顶部支持添加/移除、拖拽与键盘排序，服务端按当前用户隔离保存，刷新恢复；复用既有菜单权限与路由。

- 新迁移 `194_navigation_preferences -> 193_wa_ai_assistant`，只新增本人配置表，已注册 Alembic metadata；未执行生产/共享库迁移。API、数据库与 DESIGN 文档已同步。

- 用户追加限制已落实：候选同时满足route/menu/group权限，PUT新增以数据库实时权限校验，无权/未知键403，旧JWT不能绕过。构建生成带navigation.js源哈希的后端权限清单（需与源码一并交付）；不依赖独立部署的前端dist，缺失/过期清单拒绝新增503。

- 后端隔离 SQLite 13 passed；前端权限/状态/导航/任务契约 24 passed、异步竞态5 passed；构建和真实侧栏+SQLite浏览器验收通过（含直接伪造无权新增403）。独立审查指出的迁移模型注册及北京清单部署路径已修复；本次增量规则0项，全仓仍有原17项发票UI债务。详见 [验收记录](reports/2026-10-13-favorite-navigation.md)。用户已授权提交、合并main并推送origin；不部署、不执行共享库迁移，保护主目录已有改动。



## 2026-10-13 两项发票同步修复合并推送与生产发布（Codex）



- 普通保存后同步原发货单号、重复SKU首次创建收尾与原单恢复两项修复已合并推送main，代码合并点55b4c5b7。主目录27个原修改/未跟踪文件已保护、恢复并核验。

- 生产使用固定f5269d9d候选，保留c797c45e现役门户及bf31b5f7部署恢复保护；仅挑入两修复，9个相关源码文件与main一致。未部署main的WhatsApp/内贸新模块或迁移，生产仍为186_portal_announcement_merge。后续全main发布必须保留这段生产历史并显式汇合迁移，不得覆盖/stamp/downgrade。

- 统一deploy.bat先准备再完整切换，publish-current/publish-success=succeeded、deferred=[]；办公室/北京实际HEAD均f5269d9d，服务健康，两公网health均200/ok/connected。出库保持原legacy和timer active/enabled；邮件Worker保持原disabled/inactive；五静态目标无变化。最终执行/资源保留回执在本轮归档目录。

- main整合及生产候选分别260回归passed；生产候选新增实际MySQL7 passed，部署协议102 passed。完整约定仍有既有17项发票UI债务。先前扩展恢复6项失败已在未修改主分支复现，未将其伪报通过。

- 两历史单只读核验：1053目标号可识别为翟 #261022，原发货单仍Ginny-KC-1001；1064实时8行UID可在内存正确匹配，但本地持久UID仍空、仍sync_uncertain。未发送改号/恢复业务POST、未重复建单。发布候选分支codex/invoice-sync-production及恢复材料保留。详见[发布报告](reports/2026-10-13-invoice-sync-production-release.md)。



## 2026-10-13 重复 SKU 首次创建收尾与已受理恢复修复（Codex，本地验证，未发布）



- 只读实查发票 1064 `ly1010复购库存单`：原小满订单 105851516280181 已受理，8 行、33 件商业数据一致；本地 8 个 UID 全空，卡在 sync_uncertain。两个同 SKU 的 5×18.20 与 1×18.21 分行在收尾/恢复时被编辑新增限制误拦截。已有原发货单 XSCK2610130502，未写生产数据。

- 分支 `codex/invoice-create-line-recovery`，worktree `C:/Users/windb/.codex/worktrees/invoice-create-line-recovery/commission-system`。仅已有行核对跳过 fresh duplicate 发送限制；重复行匹配数量/价格/金额，既有 UID 商业含义不改绑；accepted 先落事实，再无锁 GET 原单核验，不重发。现有授权、租约、库存、回款及版本保护保留。

- SQLite 117 passed；实际当前授权 MySQL 扩展 81 passed、6 个主分支已有绑定/迟到恢复失败（HEAD 基线同样复现）；最终新增场景独立复跑 4 passed。真实 8 行只读反序验证全部 UID 可在内存匹配，missing=0，线上仍为待核对。独立审查通过，diff/增量约定通过；完整约定仍阻断于既有 17 项发票 UI 债务。未合并、推送或部署。详见 [证据与限制](reports/2026-10-13-invoice-duplicate-line-recovery.md)。



## 2026-10-13 发票改号后原发货单单号同步修复（Codex，本地验证，未发布）



- 只读实查「翟 #261022」发票 1053：小满订单已在 11:25 更新新号；唯一待出库单 105851418127778 实时仍为 `Ginny-KC-1001`，与镜像一致；没有关联同步记录。根因是普通保存后同步未从成功推单历史恢复改号意图，原逻辑仅检查关联同步 before/after。

- 分支 `codex/invoice-outbound-number`、独立 worktree `C:/Users/windb/.codex/worktrees/invoice-outbound-number/commission-system`。新旧号通过同订单成功请求/响应历史确认；每次预览及发送重新检查当前发票号和出库旧号，防止覆盖并发仓库改号；沿用多单/预售/已出库/重号/不确定结果保护。

- 隔离 SQLite 143 passed；本地自有 MySQL 当前授权路径 3 passed；独立审查发现的旧号竞态已修复并复审通过。完整约定门禁仍被既有 17 项发票 UI 债务阻断，增量代码规则 0 项；diff 检查、Git 巡检已执行。诊断与证据见 [报告](reports/2026-10-13-invoice-outbound-number.md)。未合并、推送、部署或修改线上单据。



## 2026-10-13 公告编辑器插图与截图粘贴修复（Codex，已验证并获合并推送授权，未部署）



- 用户反馈编辑公告时截图/本地图片无法粘贴或插入。共享 `KnowledgeEditor` 的上传占位 ID 直接调用 `crypto.randomUUID()`；在缺此 API 的非安全页面环境，操作在上传前抛错。隔离 Edge 基线复现 `crypto.randomUUID is not a function`，上传请求为 0；正常环境的文件插入和原生 Ctrl+V 成功。未以推断替代用户实际访问地址核验。

- 临时占位 ID 改为页内模块级单调序号；仅用于上传结果关联，不作为权限/幂等凭据，不进入保存正文。上传入口检查可编辑状态；公告和知识库共享修复，不改变图片 API、权限、私有存储或规范 `assetId/alt/caption`。分支 `codex/announcement-editor-images`，独立 worktree `C:/Users/windb/.codex/worktrees/announcement-editor-images/commission-system`，不夹带上轮目标群修复候选。

- Node 回归 28 passed，前端生产构建通过（既有混合导入/chunk 警告）。`webapp-testing` 方法的真实 Vue/Tiptap + Edge 隔离适配器验证：选择文件、原生剪贴板图片 Ctrl+V、缺 UUID 情况、保存与重载、图片实际解码、上传中/失败保存阻断、撤销后再粘贴、重叠上传、知识库编辑与只读禁止上传全部通过，无真实业务写入或消息投递。浏览器回归入口 `frontend/tests/announcementImages.browser.py`，证据 `tmp/announcement-images/{before-confirmed,after}/`。

- 独立审查通过，无新增 P1/P2。完整约定检查仍被主分支同样存在的 17 项发票 UI 债务阻断；增量代码规则为 0 项，未弱化门禁。用户已授权将本次修复合并 main 并推送 origin；未授权部署。集成核验及主目录原改动保护回执位于主目录 `.deploy_state/announcement-images-main-merge-20261013/`，修复尚未上线。



## 2026-10-13 销售研究 Agent 与资料不足修复 Git 交付（Codex，已授权合并推送，未发布）



- 用户授权本次合并推送，仍保留“暂不发布”。从最新origin/main整合codex/sales-agent-cloud，交付范围为专用云端Agent配置/部署入口与research_gap_v1 API/MCP/UI修复；不合入独立候选分支中的其他门户历史提交，不执行生产发布、迁移或自动消费。

- 独立生产修复候选a99af84079114d7b73f6de918539ea42c5993e22 / codex/private-research-gap-hotfix继续保留，及其受管worktree、恢复资料和页面证据；运行中的云端Agent仍是2026-10-12已验版本。后续发布需按当时线上版本重新核对差异，并单独同步专用MCP/Skills/HEARTBEAT。

- 主目录他人未提交改动先做文件级备份与Git恢复快照，合并后核验恢复；不夹带其内容提交。实际集成验证与推送结果见本任务最终回执。

- 最新main整合后的隔离SQLite回归153 passed；部署安全20 passed、1项POSIX检查在Windows跳过；MCP/策略14 passed、前端逻辑42 passed，前端构建通过（既有混合导入/chunk警告）。约定检查仍命中main本身的17项发票UI债务，相关两文件与main逐字一致，未扩为本次修复。备份及恢复核验位于主目录.deploy_state/sales-agent-main-merge-20261013。



## 2026-10-12 销售研究 Agent 北京接入（Codex，MiMo 已验证，资料不足修复待发布）



- 独立分支 codex/sales-agent-cloud。专用runtime a9f0cd8856c9a5789c79a9e6a9ffec7424e283c1，deployer89ff4a2d；用户MiMo文件只通过SSH stdin进入私有0600文件。mimo-v2.6-flash真实提供商探针和Gateway回复、RPC/active/enabled读回通过，main heartbeat仍0m。专用profile清理未使用DeepSeek，原通用Gateway保留。

- MCP probe、实际 Parallel Free 搜索、HTTPS task251 context 契约与凭据权限通过；新凭据11有效、旧 Mac 凭据7已吊销，没有扩大90号账号权限。

- Crystal customer628/task251按attempt1做一次CAS重试，旧Run266保留，新Run267/attempt2实际MiMo研究未核实到主体，零事实。用户确认无其他线索。线上完成接口必须有facts/citations，无法正常结束资料不足；任务仍running，未改档案或假标完成。

- 已完成research_gap_v1 API/MCP/UI候选：仅私海full_research、uncertain门控、当前Run零事实；租约/Run/hash绑定仍有效，继承更严格分级，保留旧档案和门控，禁止质量审核/资格/编排采纳。独立审查修复两项风险后通过。原开发分支有线上外业务改动，另从两台后端实读9e16a4e1制作唯一修复提交a99af84079114d7b73f6de918539ea42c5993e22，worktree sales-gap-hotfix / codex/private-research-gap-hotfix；不发布原开发分支。

- 北京邮件 Worker disabled/inactive、冻结和既有数据保留；Mac 历史队列/会话无源快照，未迁移。未发邮件、未推送或合并main；主应用资料不足修复尚未获发布授权。报告 docs/reports/2026-10-12-sales-agent-cloud-preparation.md；运行边界 deploy/sales-agent-cloud.md。发布后受控恢复task251并验收，完成前不启自动消费。



# 当前交接与待办



整理日期：2026-10-31。以下依据仓库中的发布/验收报告与本地源码核对；本轮未连接生产、未刷新远端。部署版本是**最近已有记录**，不能代替操作前的实时核验。API、表结构与操作步骤分别维护在对应参考文档，本页只记录状态、证据与下一步。



## 最近生产发布记录



| 项目 | 最近已有证据 | 范围与出处 |

| --- | --- | --- |

| 主平台 | 2026-10-30 发布 `f79af9499de46f9609c93872648af9b2f519aa09`，release ID `454cbb57b56c4a0ababc34395ec7620c`；办公室与北京实际 HEAD 一致，26 项必需检查通过 | `office-and-cloud`；详见[发布报告](reports/2026-10-30-full-main-production-release-f79af949.md)。没有生产退货/退款验收写入。 |

| 共享数据库 | 标准入口执行 `213_salary_snap_export_cols → 214_sales_return_ledger`；8 张退货表、9 个外键、6 项权限及回款来源列已独立回读 | 仅代表该次发布后的核验；不据此执行降级、stamp 或重复迁移。 |

| 本次功能范围 | 外贸退货与本地负数回款、外贸回款截图选填、出库单按实际订单业务员过滤已包含在该次发布 | 实现记录中的“未部署”是当时状态。退货权威库存入库仍未接通。 |

| 上一轮发布 | 2026-10-29 `7b5fdd0b`：目标设置/绩效看板、验货单物流录入与薪资导出，schema 212→213 | [发布报告](reports/2026-10-29-full-main-production-release-7b5fdd0b.md)。不把构建和健康检查等同于登录态业务验收。 |

| 客户门户 | 2026-10-28 `c66daee6` 与迁移 212 已发布；随后有真实浏览器验收及修复记录 | [发布](reports/2026-10-28-full-main-production-release.md) · [验收范围](reports/2026-10-29-portal-live-acceptance.md)。报价阶段验收不等于实际下单、PI 或通知全链验收。 |

| 服务运行基线 | 最近发布保留北京出库 timer active/enabled；邮件 Worker inactive/disabled，新加坡历史 okki-sync inactive/masked | 指独立 Worker/历史服务，不代表所有模块邮件或门户认证邮件都关闭；具体开关与实际发送须分别核验。 |

| 本地 Git | 本地 `main` 与缓存 `origin/main` 均为 `f79af949`，工作区有既有未提交文档和登录页等其他任务成果 | 2026-10-31 本地快照；未 fetch，不能代表远端实时状态。文档整理保留未提交 diff，没有提交、推送或发布。 |



## 仍需处理或取得验收证据



| 事项 | 已有范围与下一步 | 依据 |

| --- | --- | --- |

| 外贸退货库存入库 | 已有退货财务、实收和续检；权威库存写入契约未接通，不能把收货当作已增加可售库存。后续需明确库存系统契约并完成对应验收 | [退货实施记录](reports/2026-10-30-sales-return-implementation.md) |

| 客户门户经营闭环 | 已验收地址、批价保存恢复、库存门槛和登录展示；实际订单提交、新短号、无样本物流入口及通知不能据报价验收推定完成。开展业务验收前核对真实开关、客户与授权范围 | [浏览器验收](reports/2026-10-29-portal-live-acceptance.md) · [发布与验收入口](../deploy/customer-orders.md) |

| 门户首次开放工具的版本限制 | `enable-access` 仍要求 schema 恰好为 183，`prepare` 拒绝已启用门户；对当前更高版本的环境不能照抄首次开放步骤。若需要在更高版本首次开通，先修正并验证版本条件；不影响已开放门户的发布记录，本轮仅修正文档 | [专题适用条件](../deploy/customer-orders.md)；`deploy/customer_portal_config_remote.py` |

| WhatsApp 真实关联和历史覆盖 | Connector 已有发布与多轮扫码修复；账号重新关联、覆盖缺口和 AI 外发授权仍需具体账号证据。10 月 13 日账号数量/状态不沿用为现状；服务健康不等于已登录 | [服务与恢复](../services/whatsapp-connector/README.md) · [扫码恢复记录](reports/2026-10-15-whatsapp-qr-recovery.md) · [10 月完整时间线](archive/handoff-2026-10-31.md) |

| Kindle 真机同步 | 207 迁移及后端代码已进入后续主线发布链；PW3 客户端可见和中文排版有历史确认。绑定账号、真实同步、休眠与耗电的端到端证据仍未在当前材料中补齐，不能按旧“未执行迁移”标题重跑迁移 | [设备契约](requirements/2026-10-25-kindle-dashboard.md) · [历史交接](archive/handoff-2026-10-31.md) |

| 内贸客户跟进一期 | 主目录保留设计 v2 和一期计划；本地巡检已发现 `claude/domestic-followup` 独立 worktree 有在途改动，不能仅据主目录材料判断实现状态，继续原任务时核对该工作区与验收证据 | [设计](requirements/2026-10-30-domestic-customer-followup.md) · [计划](superpowers/plans/2026-10-30-domestic-customer-followup-phase1.md) |

| 客户工作台 v2 与其他独立任务 | 本地实现记录、分支和历史待办保留；业务试点、来源覆盖、各自交付状态仍须查对应证据，不代替其他任务合并或清理 | [v2 实施与剩余证据](requirements/customer-workbench-v2-prototype/IMPLEMENTATION.md) · 本地 Git 巡检 |

| 旧业务验收待办 | 订单 261023 的仓库复核、预售信用批正式业务联测及早期展会/接口/监控待办仍保留线索；没有新的结案证据就不标完成，重新开展前先核查后续记录 | [10 月 14 日待办快照](archive/handoff-2026-10-31.md#仍需处理或核实) · [更早待办](archive/handoff-2026-10-14.md#待办事项优先级递减) |

| 部署制品维护 | 最近发布将静态/候选清理登记为 deferred 维护，不是应用发布失败；未在本轮执行清理 | [维护入口](../deploy/README.md) |



## 文档整理与已纠正的旧状态



2026-10-31 完成全项目 Markdown 目录与本地引用盘点；本轮整理证据见[报告](reports/2026-10-31-project-knowledge-tidy.md)。重点同步门户密码登录与申请邮件激活的并存契约、补齐绩效目标表与接口索引，并将散落的交付阶段状态移回本页。



- 原“当前交接”中 `4667d0c1 / a7d39aaa / schema 193` 是 10 月 14 日快照，不再作为最新版本。

- 原发票 UI 的 17 项约定错误已有后续修复记录，本轮 `check_conventions.py` 也通过；历史失败证据保留，不能继续当作当前未解决的 17 项。

- 完整原交接正文已转入[2026-10-31 快照](archive/handoff-2026-10-31.md)，保留记录顺序、当时结论和所有未完线索；归档不构成结案，也不延续其中历史操作授权。



## 维护与历史查找



| 信息 | 维护来源 |

| --- | --- |

| 协作、Git 与共享记忆边界 | [AGENTS.md](../AGENTS.md)；技术约定见 [CLAUDE.md](../CLAUDE.md) |

| 发布、迁移与恢复 | [deploy/README.md](../deploy/README.md)；故障依据见 [runbook.md](runbook.md) |

| 接口、表结构与领域知识 | [API 参考](api-reference.md)、[数据库参考](database.md)、[模块笔记](module-notes.md) |

| 全部文档与常用入口 | [完整目录](document-catalog.md)、[文档导航](README.md) |

| 历史进度、技术债与已知问题 | [10 月 31 日快照](archive/handoff-2026-10-31.md)、[10 月 14 日快照](archive/handoff-2026-10-14.md)、[9 月 17 日快照](archive/handoff-2026-09-17.md) |



后续记录先更新受影响事项及其证据；历史原始过程放日期型报告。生产变更前仍核验实际运行版本、schema、writer 与未完成恢复日志。



## 2026-10-31 交易双路线主线集成（未部署）



- 本次开发提交 `65ff00d0`，在 `codex/commerce-transition` 整合主线 `a77f50ac`，保留验货要求、订单分组、退货退款和主线文档归档。

- 候选迁移227–245下接主线214，已发布208–214保持不变；安装仍为legacy_only、独立对比默认关闭。本次不执行生产迁移或部署。

- 本轮集成冲突处理、复验及Git状态以[集成记录](reports/2026-10-31-commerce-transition-integration.md)为准；原实现与隔离验收证据见[开发报告](reports/2026-10-28-commerce-dual-route-implementation.md)。

- 主目录其他任务的未提交内容另行备份和恢复，不纳入本次开发提交。



## 2026-11-16 通用 AI 工作台首版（Codex，Git 交付，未部署）

- 独立分支 `codex/universal-ai-chat` / `D:/MyProgram/commission-system-codex-universal-ai-chat`：平台入口、每轮选模型、回答模型标识、推理折叠、复制/重生成、会话分页/改名/软删除和每日额度已实现。管理端通过预设开放模型、图片能力和角色。
- 迁移 265 保留旧历史；生成前重新核验模型配置及角色。隔离 MySQL 4 项、最终模型/生命周期/共享调用 80 项、补充模型/时区 20 项、前端状态与导航 46 项通过；批次有重叠，不累加唯一数量。构建、桌面/窄屏浏览器验收通过。两项原有草稿附件清理失败单列。
- 用户已授权提交、合并 main 并推送 origin，结果以远端回读为准；明确暂不部署，未接生产或真实模型。进程强杀后的 streaming 恢复仍是已知边界。临时数据库已停止，目录清理被自动审批审查拒绝后保留。配置、证据与发布前置见 [交付记录](reports/2026-11-16-universal-ai-chat.md)。

## 2026-11-16 AI 工作台第二版（Codex，已授权 Git 交付，未部署）

- 独立 `codex/ai-chat-v2` / `D:/MyProgram/commission-system-codex-ai-chat-v2` 完成前四项：真实双协议联调、租约/检查点恢复、回答版本与继续生成、用量/费用估算和角色日额度。迁移 266 保留历史；没有改生产配置或运行生产迁移。
- 后端扩展 261 passed / 1 平台符号链接能力 skip，最终增量 35 passed（批次重叠，不累加）；隔离 MySQL 6 passed，前端 47 passed，生产构建与增量约定通过。子进程硬退出后重开恢复、迟到写入防护及浏览器桌面/375px 窄屏已验。
- 19 次合成内容实际请求：DeepSeek 与备用 Anthropic 配置通过；原 `claude-fable-5` 预设返回上游 HTTP 错误，后续发布前仍须调整/复验。停止不保证供应商停止计费，部分用量不误作完整账单。详见[第二版交付与限制](reports/2026-11-16-ai-chat-v2.md)。
- 用户后续已授权提交、合并 main 和推送 origin，结果以远端回读为准；暂不部署，临时 MySQL 与浏览器服务已停止。自动审批审查拒绝临时数据库目录清理，按拦截保留。首版历史交付状态不代表本轮已经发布。


## 2026-11-16 客户跟进闭环四期本地实现与独立审查（Kimi）

- 工作区 `D:/MyProgram/commission-system-kimi-followup-closed-loop`，分支 `kimi/followup-closed-loop`，基于 main `6c04b175`；随后按最新 main 整合，迁移顺延为 267–270。范围仅内贸 `/domestic/followups`：T01–T10 模板后台、下一步转约定/行动待办、三步准备卡与历史卡、场景引导录入和四类事实。规范与原型见 [客户跟进闭环](requirements/2026-11-16-followup-closed-loop/README.md)。
- 迁移 267–270 已完成隔离 upgrade/downgrade/upgrade，`alembic heads` 仅 `270_dom_fu_guided`。后端跟进测试 302 passed、1 个基线失败；该失败 `test_insight_to_task_requires_customer_write_and_is_idempotent` 在修改前即可复现，未夹带修复。前端构建通过，跟进 Node 测试 57 passed；`check_conventions.py` 增量无违规。
- 真实 Vue + FastAPI + 独立 SQLite 浏览器验收：模板保存 v2 并保留 v1；T06 推荐、策略生成、准备卡关联、AI 核对、确认生成约定、行动待办填写说明后完成均通过。准备卡为 used，行动未被新跟进自动关闭。验收截图为 [桌面](reports/assets/2026-11-16-followup-closed-loop/desktop.png) 与 [手机](reports/assets/2026-11-16-followup-closed-loop/mobile.png)。模型输出为固定样例，未调用真实模型、未使用真实客户资料。
- 独立审查及两轮修复复核已完成，限定范围无剩余阻断。合并/推送按用户本次授权执行；部署与生产迁移另行请示。上线前仍需业务审阅模板种子，并按授权流程更新生产 parse preset（seed 不会更新既有 preset）；真实模型样例集人工评测未执行，不能据此宣称模型验收通过。
