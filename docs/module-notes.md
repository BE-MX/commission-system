# 莱莎方舟 模块专题笔记（含各模块已踩坑）

## 客户下单门户色号视频

主站为旧共享链接保留了公开预览入口 `/uploads/assets/<存放路径>`，知道路径就能免登录打开允许预览的素材。即使云存储直链很快过期，跳转也会暴露可在旧入口长期使用的路径。因此门户只返回带绑定版本号的站内地址，由服务器逐次核对客户授权，再结束数据库事务、读取缓存或下载文件，直接返回请求的视频片段。封面转为 JPEG 后还要复核授权和素材版本。

## 客户下单门户配件产品族

- 族的 `option_axes_json is not None` 表示配件族。商品是否已按规格归类统一用 `backend/app/portal/item_attributes.py` 的 `is_option_item`，只看 `option_values_json is not None`。空数组和 NULL 含义不同，不能用真假值、商品名或 `product_kind=accessory` 代替。未归类配件仍可能靠长度区分，清空会造成客户映射冲突。
- 小满配件原始栏位可能把规格写进颜色、长度或重量。已归类配件由 `standard_color` 取目录 `color_name`，`spec_fields` 给出空字符串长度和重量，`mapping_keys` 规范化目录 `display_name` 和 `color_name`。包装、尺寸、材质按归类值读取。保留 `standard_json`、指纹和原 SKU 身份，移出后恢复原取值方式。归类前后需核对型号和颜色别名是否仍匹配。
- 近景用 `scoped_color_key` 区分族。同一色号 #1 的头发、线和珠子分别用 `1`、`thread:1`、`micro_beads:1`。同族跨规格共享近景。拆键只识别本站已登记的配件族前缀，停用后仍保留该前缀，不能按冒号一律拆分。客户详情的 `color_key` 不带前缀，近景地址还要求该商品已绑主图。
- 移出只清归类，保留继承的起订量、步长和 `safety_buffer`。同一字段在族内表示缺货阈值，移出后改作库存扣减量。退回时按[上线前留存的规则](requirements/2026-09-30-customer-order-portal/rollout.md)恢复，并重新核价。

## 客户下单门户业务员名片

后台分别填写 WhatsApp 国际号码与白名单链接。号码用于展示，客户点击优先打开链接，只有号码时打开对应 `wa.me` 地址。Instagram 保存小写账号并打开个人主页。批准后仅当前负责人对应的客户能看到名片。

二维码优先使用上传图，其次按客户实际点击的地址生成，包括历史名片的 WhatsApp 号码。上传图经重编码后单独存库，云端实例可读取同一张图，常用的站点政策查询只处理图片 UUID。上传先核对权限和已配置站点，释放事务后读取并处理图片，再复核权限、保存图片和审计。客户二维码端点在核对会话、当前名片和版本后释放授权锁，再读取图片字节或生成 PNG。部署时上传入口需单独下发 6 MiB 网关上限。[名片方案](requirements/2026-12-04-portal-contact-social/design.md)

## 方舟开发动态

采集器按 Git 内容等价判定发布。主线的 `07c450d8` 与生产候选的 `d1f5bbb7` 是同一修复的两次提交，比较提交 SHA 会漏算。只有验收通过的办公室＋北京全局发布参与“已发布”判定。部署器写账本失败会在发布回执中留下告警，业务发布结果保持成功。

独立功能分支、能够从合并记录识别的功能分支优先归组，其余合并按整次合并归组，主线直提按北京日期、模块与代理归组。发布或集成过程分支不单独建卡。开发机的 `.devlog_state/keymap.json` 保存已分配的事项键，删掉会导致重新分配。完整快照中消失的未发布事项可退出看板，证据和历史保留。缺少来源时须保留已有状态。

恢复入口（包括 `release_finalize.py`、`recover_release_completion.py`）暂未接入发布账本。恢复全局发布后，核对正式回执，按运维手册通过 `backfill_releases.py --add` 补记。P0 显示账本最新版本，运行版本文件校验、会话/handoff 对账、修复回执、摘要去敏与人工修正留到 P1，全员更新日志留到 P2。

## 工厂到货拍照核对

手机端复用文档扫描的校正和增强算法，办公室后端私有存放校正图和原图。模型只转写，SKU 匹配由代码按单号、目录规格和词表计算。数量吻合用于排序，规则改写颜色需要人工复核。缺少明确等级的全目录匹配需人工选 SKU。发票号原文按当前账号权限和数据范围返回。

「我的草稿」左滑单据可露出「删除」。确认后沿用作废流程，刷新草稿列表和张数，并保留已作废记录。已有未作废入库批次的单据由服务端拒绝作废。

答卷模板及离线评分入口为 `scripts/factory_inbound_eval.py template <私有照片目录>`、`scripts/factory_inbound_eval.py score <仓库校对JSON> <正式preset预测JSON>`。JSON 以照片文件名为键，字段见[设计开发文档](requirements/2026-11-18-factory-delivery-inbound/design.md)。仓库需核对照片的行拆分和原文，再记录实际 SKU 和订单命中情况。照片、答卷和预测保存在私有位置。

## WhatsApp AI 消息助手（2026-10-13）

聊天页“AI消息助手”选择北京时间区间，按整个账号或当前会话生成逐对象总结、未决问题、知识引用建议和跟进清单。用户明确清单仅留助手，勾选持久保存，不自动建任务中心事项或发送WhatsApp消息。当前正文权限与AI外发独立检查，知识只用本人可读已发布版本；数据更新/撤权后旧结果不再展示。短证据ID只用于模型传输，最终还原稳定消息UID。迁移193接192，部署需核对并行链。详见 [实现约定](requirements/2026-10-13-whatsapp-ai-assistant.md)。

## 订单发票关联详情（2026-10-08）

- 发票号打开只读弹框，订单、出库、回款三页签；回款财务生效和实际出库分别展示进度。只读入口不能复用编辑器内部回款草稿作为资金事实。
- 回款沿用 `receipt.balance` 与预售领域口径：唯一远端 ID 去重、净额恢复本地手续费一次；失败记录仍占登记余额，但不进入生效金额。独立运费单独显示，末批抵扣预付款不算新回款。未知状态或身份变化隐藏汇总而保留记录。
- 出库进度按当前有效的 `ShippingInspection.status=submitted` 计入对应订单行数量，不再以小满状态 2 或预售本地 `shipped` 为前提。撤回检验、同步未确认或待补验的单据不计入；数量镜像落后于已核验修改、映射缺失、重复或超量时隐藏汇总。仍按订单 ID、远端行 ID、产品 ID、SKU 精确关联，混合订单仅取本订单行，预售冻结数量须一致。该只读口径不改变原单或结算状态。检验权限不足时不能由进度或补验异常反推隐藏状态；冻结金额另按回款私有范围。
- 回款首次加载使用现有后台完整索引快照（校验来源、版本、摘要和 watermark，最长 2 分钟），不等待远端网络请求；页面标注快照时间，分母使用当前保存订单金额。快照缺失、过期或冲突时先显示本地明细，主单及独立运费汇总保持待核验。`refresh=true` 才执行原有实时订单、回款和运费核验；快照仅用于详情展示，不用于登记、发送或可用余额授权。
- 发票列表和汇总先读取摘要与水位，过期时直接返回未知，避免汇总每批 200 张发票重复拉取完整 JSON；只有完整校验通过且未超过 120 秒的快照才可显示金额。该路径不执行实时远端查询；列表未知显示 `—`，汇总只计可核验部分并保留部分汇总标志。
- 红色静态荧光框与黄色导航角标共用后端异常投影。导航按各域完整可见范围聚合，不能仅按列表当前页；正常等待和已证明安全的自动重试不标异常。读取失败保留已确认角标，权限变化清空。
- 实现、权限边界与隔离验证见[验收说明](requirements/2026-10-08-invoice-detail-implementation.md)。无表结构、新权限或业务写入接口变更。

## 回款同步恢复

- 回款统一列表合并普通回款与退货回款时，MySQL 两支 UNION 的文本投影须显式统一为 `utf8mb4_unicode_ci`；历史 `ark_receipts` 使用 `utf8mb4_0900_ai_ci`，否则查询会报 1271。只在查询层统一，不为展示查询迁移业务表。金额仍保留数值类型，权限过滤、联合分页不变。

- 同步发送阶段与小满财务生效状态分开。只有持久 `preparing` 能作为“未发送”的恢复证据；历史 NULL 或 `sending` 中断保持待核对。已知远端 ID 只回读，禁止重新创建。
- 小满返回身份先保存到发送证据表，再绑定到唯一映射。迟到异 ID 会冻结当前回款，不能因为当前已经 synced 而忽略。
- 全量索引由独立租约后台维护共享快照；余额调用方仅有限增量核验，不能网络失败后用陈旧余额。金额、费用、身份不匹配不自动修钱，同日同额不作为自动绑定凭据。详见[实现说明](requirements/2026-10-08-receipt-sync-recovery.md)。
- 刷新异常须传给调度器记为失败，日志仅记录异常类型。任务正常结束仍不等于发布了新快照（未配置来源或租约被占用时可直接返回）；诊断须同时核对 `ark_receipt_index_states` 的水位、发布时间、来源摘要和租约，不能仅依据任务成功数判断新鲜度。
- 后台刷新领取租约前只查主键，获得租约后才加载并校验正文。专用 `refresh_database` 连接使用 PyMySQL 连接 5 秒、读写各 15 秒超时，事务结束丢弃连接；普通请求和正式回款发送继续使用原连接配置。会话建立、回滚和关闭失败同样脱敏并上报失败，断线不会继续使用原连接。超时是单次 socket 操作边界，多次 SQL/清理会累加、持续零星传输可能延长，不能当作整个任务截止时间或既有卡住线程的终止手段。清理也失败时保留旧快照和原租约直到到期，不清他人 token；COMMIT 响应丢失时结果可能已提交，须读回完整快照确认，不能仅凭错误事件判定未发布。
- 发送人（2026-11 起）：实际发送人是最近一条 `sender_takeover` 回款日志的接手人；没有接手时就是登记人 `created_by`。发送人须在职、有 `receipt:write`（或 super_admin），并且仍能访问订单。能访问的口径是回款范围（业务员本人、`receipt:read_all`）或发票编辑范围（代建助理 `can_access_invoice`、`invoice:read_all`）任一。所以代建助理登记的自动回款能直接推出。
- 接手只发生在重试入口，入口要求 `receipt:write` **加上回款范围**（业务员本人或 `receipt:read_all`）：代建助理能当发送人，但不能通过重试接手别人的回款，接手要由订单业务员或有 read_all 的人来点。登记人不满足条件时，调度器把回款置为 failed/blocked，提示由订单负责人重试接手。接手写入不可变日志，不改写 `created_by`（附件归属仍按登记人校验）。
- 回款核对绑定原单时，会关闭该回款所有未终局的 `receipt_push` 发送责任，不按 attempt_token 过滤。原因：租约恢复会清空 token，claim 拦截也可能留下新 token，任何一条未关的 claim 都会挡住整张订单。

## 任务中心一期

- 模块注册表只由前端构建生成的 `nav-manifest.json` 在后端启动时同步；仅 `TASK_MODULE_SYNC_ENABLED=true` 的指定环境写库。浏览器不触发同步，清单缺失时保留现有记录。
- 模块键取前端路由 `name`。重命名会使旧任务引用的模块失活，任务本身仍保留引用；已消失导航项只置 `is_active=false`。
- `done` 只能由用户确认写入；AI/MCP 完成提议属于后续期，只可到 `pending_confirm`。
- 回收站的子树以 `delete_batch` 识别同次删除；`deleted_at` 记录软删时间。恢复时只恢复同批节点，避免带回此前已删除的子任务。


## 站点 AI 网关

实现位于 `app/ai_gateway/`；管理页为 AI 接入管理的“站点应用”，需要 ai:admin。单站密钥独立于员工 JWT/MCP token。密钥仅存哈希，创建和重置时返回一次，页面关闭后清空内存；站点将密钥配置在服务端，浏览器只调用本站后端。

准入、启停、重置、授权修改均先锁应用行。重复 ID、负责人、授权和计数使用 MySQL 当前读，不能依赖已建立的 REPEATABLE READ 快照。准入提交后再调用 facade，锁不跨网络请求；每日次数包含准入后的错误。unknown 继续占并发，75 秒后管理员确认执行结束并完成上游核查才可解除。

`app.ai.service.prepare_text_chat()` 在短事务内复制已授权文本配置，`chat(... trusted_text_snapshot=..., snapshot_mode="metadata")` 使用该副本，避免 ORM 过期或管理员并发修改改变实际发出的模型/参数。仅允许文本参数 max_tokens/temperature/top_p/stop/frequency_penalty/presence_penalty；有工具、图片或其他参数的预设不可授权。上限取 Preset、应用和 Settings 硬上限最小值。无自动 HTTP 重试，整体超时关闭本地连接不保证供应商取消。

用量先归一化再写 AI 日志：usage 缺失、null、非对象或非法数值不能把成功文本变成日志落库失败；未知不是 0，部分已知则单独展示。AI 网关仅保存 metadata，不暴露原始上游异常。

UI 注意：从 DetailDrawer 打开的核查弹窗必须 append-to-body，避免被抽屉层拦截；窄屏解除右侧固定操作列，保留横向滚动。重置密钥直接使用列表返回的 preset_names，不依赖曾打开过编辑器。

> 本文档由 CLAUDE.md 瘦身治理（2026-07-03，见 docs/2026-07-03-architecture-assessment.md G-1）拆出。
> 变更 API/表结构/模块行为时**同步更新本文件**。

## 认证与 RBAC

- JWT Access Token（短期）+ Refresh Token（HttpOnly Cookie，路径 `/api/auth`）
- 后端 `auth/router.py` 提供 `/login` `/refresh` `/logout` `/me` 四个端点
- 页面刷新时 `App.vue` 在 `onMounted` 恢复登录态，路由守卫通过 `initPromise` 等待后再判断登录。**判据是 `!auth.user` 而非 `!isLoggedIn`**（accessToken 会从 localStorage 预恢复，isLoggedIn 开局即可能为 true）：user 为空就拉 `/me`，token 失效走 refresh 换新重试，全失败 clearAuthState + 复位 store ref——否则会出现"半登录态"（token 在、权限空、右上角显示占位"用户"、到处提示权限不足）
- **前端 token 管理**：`stores/auth.js` 导出模块级 `getAccessToken()` / `clearAuthState()`，`api/request.js` 拦截器通过这两个函数注入/清除 token（不依赖 Pinia 初始化时机）。主站刷新时从 `localStorage.ark_access_token` 恢复 access token，`logout()` 时清除此键。
- 权限种子在后端启动时由 `seed_role_permissions()`（`auth/service.py`）写入数据库（幂等）
- **新增权限时**：修改 `seed_role_permissions` → 重启后端（权限自动写入）→ 角色管理页重新分配

**已定义权限（按模块）**：

| 模块 | 权限 code | 说明 |
|------|-----------|------|
| 人员管理 | `employee:read` / `employee:write` | 查看/编辑员工属性 |
| 客户管理 | `customer:read` / `customer:write` | 查看/编辑客户归属 |
| 提成管理 | `commission:read` / `commission:write` / `commission:self_read` / `commission_my:read` | 批次查看/管理/本人数据范围/我的提成页（064 拆分） |
| 提成管理 | `payment:read` / `payment:write` | 回款查看/同步 |
| 物流跟踪 | `tracking:read` / `tracking:read_all` / `tracking:write` / `tracking:delete` / `tracking:daily_report` | 查看运单(仅本人)/查看全部/编辑/删除运单/查看日报 |
| 设计预约 | `design:read` / `design:write` / `design:audit` / `design:manage` | 查看/提交/审批/管理 |
| 系统管理 | `user:read` / `user:write` / `user:delete` | 用户管理 |
| 系统管理 | `role:read` / `role:write` / `role:delete` | 角色管理 |
| AI 接入 | `ai:admin` / `ai:invoke` | AI 管理/调用 |
| 方舟洞见 | `insight:read` / `insight:write` / `insight:internal_read` / `insight:admin` | 查看/上传/内部报告/管理 |
| 项目雷达 | `project_radar:read` / `project_radar:write` / `project_radar:admin` / `project_radar:read_all` | 本人查看/收录编辑/全局管理/全部订阅数据范围（二期） |
| 备货管理 | `stock:read` / `stock:write` / `stock:admin` | 查看/设置/管理 |
| 库存色块图 | `colorwork_download:read` / `colorwork_edit:read` / `colorwork_master:read` | 库存图直接下载/实时库存图修改/原始库存图文件（三个页面独立授权） |
| 素材管理 | `asset:read` / `asset:write` / `asset:delete` / `asset:admin` | 查看素材库/上传编辑/删除/标签维度管理 |
| 色彩管理 | `color:read` / `color:write` / `color:admin` | 查看色板数据库/色彩趋势/编辑色号/生成色板图/管理竞品监控 |
| 生产订单 | `production:read` / `production:write` / `production:print` / `production:admin` | 查看订单/创建编辑订单与入库/打印工作台/删除订单（备货管理菜单组下独立子菜单） |
| 报表中心 | `report:read` / `report:design` / `report:admin` | 查看报表/编辑模板/删除模板（Stimulsoft Reports.JS，super_admin 自动绕过） |
| 数据概念治理 | `governance:read` / `governance:write` / `governance:admin` | 查看概念图谱/创建编辑概念/审批废弃回滚导入 |
| 客户机会台 | `customer_opportunity:read` / `customer_opportunity:write` / `customer_opportunity:manage` | 查看本人机会/更新状态反馈/管理全部机会分配 |
| 客户经营雷达 | `customer_radar:read` / `customer_radar:write` / `customer_radar:manage` | 查看经营雷达/完成延后反馈行动/管理所有客户档案 |
| 外部账号绑定 | `external_binding:read` / `external_binding:write` | 查看绑定/创建删除绑定管理候选 |
| WhatsApp 同步 | `whatsapp:read` / `whatsapp:write` / `whatsapp:admin` | 查看绑定账号会话消息/创建绑定触发同步解绑/管理全部账号 |
| 订单发票 | `invoice:read` / `invoice:write` / `invoice:sync` | 查看发票/创建编辑/同步到小满 |
| 展会试戴 | `expo:read` / `expo:write` / `expo:admin` | 查看线索发型库/展位操作反馈/库维护删客户 |
| 钉钉集成 | `dingtalk:admin` | 手动发送消息/查看消息与回调日志（2026-07-03 B-6 收口） |
| 展会试戴 | `expo:read` / `expo:write` / `expo:admin` | 查看线索发型库话术卡/展位试戴与反馈录入/库维护与删除客户数据 |

**导航显示逻辑**（`MainLayout.vue`）：各菜单项通过 `v-if="authStore.hasAnyPermission([...])"` 控制，`super_admin` 角色绕过所有权限检查。头部用户区域显示头像（`avatar_url`），无头像时显示默认图标。物流管理子菜单含三个入口：物流跟踪(`tracking:read/read_all`) / 运单上传(`tracking:write`) / 物流日报(`tracking:daily_report`)。路由守卫：`/tracking/:waybillNo` 需 `tracking:read`，`/tracking/daily-report` 需 `tracking:daily_report`。运单列表数据范围由权限自动决定（`tracking:read` 仅看本人，`tracking:read_all` 看全部），页面无切换控件。

**`design:write` 的"仅看自己"规则**：有 `design:write` 但无 `design:audit`/`design:manage` 的用户在"我的预约"页面自动按 `salesperson_id=当前用户ID` 过滤。

**头像上传**：用户可在个人设置页上传头像（JPG/PNG/GIF/WebP，最大 2MB）。上传时自动删除旧头像。头像显示在工作台 Hero 区、登录欢迎弹框和顶部导航栏。

**登录欢迎弹框**：`WelcomeModal` 组件在登录后弹出，显示时段问候语、随机 TIPS（从 1000+ 条中抽取）和今日待办统计。支持"今日不再显示"（localStorage）和"本次会话已显示"（sessionStorage，退出登录时清除）。

## 统一客户经营（customer / sales_automation，2026-08-31）

**业务真相源**：方舟是唯一客户主档。OKKI、阿里、Google、官网、独立站、LinkedIn 和社媒是来源，不是并行数据库；来源进入 `ark_customer_source_records` 后再解析为身份、事实、事件和档案版本。后续 Agent 不再直接从 OKKI/阿里或旧获客表组装客户上下文。

**主档口径**：一个 `ark_customer_accounts` 代表公司或商业账户。`canonical_company_name` 可空，也不参与唯一身份判断。阿里买家只填个人名或个人邮箱时，先创建 provisional 客户、联系人和触点；研究 Agent 仅凭公开商业证据查找任职公司，证据不足就保持待识别，禁止拼接同名主体或调查私人社会关系。

**OKKI 私海镜像同步**：通过小满公司编号，将业务镜像 `customer_info` 中负责人可唯一映射的私海客户同步到方舟档案，记录已核验的公司身份和主负责人。来源显示名称随镜像更新，已复核的规范名称保留。任务只读镜像，不导入订单，也不创建门户账号。

已有归属先核对来源。小满仍包含方舟当前负责人的已导入客户，以镜像行的 `updated_at` 保存同步基准。历史归属在第一次核对时已经不一致的，保留人工复核。已有基准的受管归属遇到更新且可信的单一负责人或明确空数组时，执行转交或结束主归属，并按现有流程暂停相关门户授权待复核。人工归属、共享归属歧义、未绑定负责人、多个小满身份及缺失、无效或倒退的来源保持待复核。

办公室全站单活调度通过 `OKKI_PRIVATE_CUSTOMER_SYNC_ENABLED` 启用，默认关闭。开启后每 5 分钟运行，同一任务最多一个实例，每轮最多执行 100 次客户变更或基准记录。后台任务输出处理数量和待复核的小满公司编号示例。档案视图刷新失败会保留待处理记录，由后续轮次重试。

**事实分层**：

- `source_record` 保存不可变来源版本；重复拉取以内容哈希幂等。
- `fact` 保存规范化主张、置信度、方法版本、分类和可见范围；`fact_evidence_links` 指向来源证据。
- 相互矛盾的事实进入 `fact_conflicts`，不能按“最新值”静默覆盖。
- `profile_version` 是某一时点可供业务和 Agent 使用的编译结果；任何建议、邮件草稿、机会或行动都要记录所用版本及事实/证据 ID。
- 人工标签写 `annotations`，真实发生的询盘、消息、订单、归属和销售活动写不可变 `events`；不要把建议文本写成事实。

**Agent 信任边界**：搜索/背调 Agent 先 claim 任务并持有短租约，写入时同时校验 Agent 身份、Agent Run、任务、`customer_id`、租约和 `input_hash`。行业门控判定无关后立即停止。Agent 可追加低影响事实和草稿，不能直接执行合并/拆分、归属转交、DNC、重大风险确认或外发邮件。消费侧 MCP 工具全部只读，并按用户的数据范围、数据分类和可见范围裁剪。

**公海筛选配置（2026-09-06）**：`pool_rule_schema/pool_rule_service/pool_selection` 分别管理严格JSON契约、版本配置、预览/执行共用筛选。ResearchCenter 的 PublicPoolRules 抽屉提供金额、样品、国家、渠道、产品、周期和配额表单，支持JSON双向编辑；无效JSON保留草稿，未保存或旧版本禁止建批次。单例配置保存使用CAS+行锁，初次保存冲突及MySQL1205/1213返回409。保存后定时任务读取该配置，之前保持原默认流程。

批次执行拥有独立事务：`execute_batch` 拒绝任何既有事务（包括已flush写入），`generate_batch` 在prepare之后明确提交结束refresh打开的读视图，随后执行。v2执行按ID锁定活跃候选客户再读取条件并创建任务，防止领取/转移/DNC在筛选与创建之间穿透；preview不加写锁。订单/渠道/会话/DNC和活动任务复用均按当前逻辑归属，原任务转出时不得误计为当前客户研究。订单等按300客户一组查询，DNC/负责人/分数批量读取。当前候选根行锁持有至批次提交，独立MySQL锁竞争与大公海吞吐尚待实测，不能把SQLite通过当作引擎并发验证。

**客户归属与公海**：一个客户同一时刻最多一个 primary assignment。无有效主负责人即属于公海，但“可领取”还必须通过资格审核、DNC、身份冲突、冷却期、团队和额度检查；领取在客户行锁事务内完成，并同步处理未分配机会和行动。不得把“公海”存成与归属可能漂移的第二套客户集合。

**机会和经营雷达**：机会只保存本次商机状态与证据引用，不复制公司、联系人、订单和完整背调。`contacted/replied/quoted` 需要消息或人工活动证据；`won` 通常要求有效订单，只有订单事实能把客户推进为已成交。行动完成必须追加 `sales_activity.logged` 事件；规则刷新不得覆盖 done、dismissed 或 snoozed 的用户事实。

**高影响提案**：合并、拆分、主负责人设置/转交、DNC 设置/撤销和重大风险确认依次走 create → submit → approve → execute。审批绑定档案版本和事实集合；版本变化先 rebase；执行使用幂等键并重新读取实时权限。审批人看到的数据范围不足时返回 404，不泄露敏感客户存在性。

**前端入口**：`frontend/src/views/customer_hub/` 提供统一客户档案、背调中心、搜索任务、客户机会和经营雷达五个入口，共用 `frontend/src/api/customerHub.js`。列表默认先展示身份状态、负责人、阶段、下一行动和关键证据；原始来源、冲突和完整时间线按需展开。

**每日工作流第一期（2026-09-06）**：保留 `/customer-hub/radar` URL，将菜单前置为“今日工作台”。`workbench_service` 负责 SQL 范围统计和有效截止时间，首触排除历史已互动阶段、已登记对外行动和外发消息；领取后的 developing 客户仍可能待首触。`ActionEditor` 在工作台与客户详情复用，保存刷新列表而不重新挂载页面。`followup_service` 在完成原行动的锁事务中创建带日期的下一行动，继承负责人及逻辑客户当前档案版本，重复请求以已保存的 completion 参数回放。

`qualification_service` 将研究质量与开发判断分开，队列按逻辑客户及目标范围去重，后端生成快照，防止浏览器手填来源/JSON。仅资格决定请求通过 `qualification_transaction.qualification_db` 在首次 SQL 前将原请求 Session 设为 MySQL SERIALIZABLE；研究、客户和事实显式锁定后重算上下文，窗口查询限定到该客户。这样避免 REPEATABLE READ 的旧 read view 与 ORM 缓存混用；1205/1213 整笔 rollback 并返回可重试 409，不在中途重启事务。连接隔离由 SQLAlchemy 归还连接时恢复，其他请求沿用默认值。[MySQL 隔离语义](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html)、[SQLAlchemy 事务配置](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html)。

`evidence_service` 统一事实与其直接来源的实时可见边界；机会选择器复用既有 `_event_supports_stage`，不能用不属于本机会的活动推进阶段。研究摘要按六个中文章节展示，并把结论关联到可见证据；推断、信源原值、人工确认和核验状态保持区分。OpenClaw、自动写信/发送、完整策略编辑器和主管分析不在本期范围。

**本期边界**：订单及明细纳入客户画像；回款、物流、售后和展会不接入本期档案。不要为了“信息完整”越过此边界新增同步或推断。

## 私海背调 v2（2026-11-16）

入口是私海助理客户详情和 `backend/scripts/private_customer_research.py`。批量预览示例（在 backend 目录执行）：

```powershell
python -m scripts.private_customer_research create --owners rina --with-orders --unresearched --limit 20 --dry-run
```

按需请求优先级为 100，在客户级锁内检查进行中任务及上一次按需申请的 30 天冷却。新请求取代排队和已完成未审核的旧私海任务。后台按优先级、入队时间领取。旧执行器默认只读旧版队列。

冻结输入区分明确公司与弱线索，客户姓名、个人邮箱和已知公开账号只在有效租约内可见。新事实落在本次 Run 的候选账本，保留已有人工和统一档案内容。后端标记正文中缺乏当前证据的精确信息；模型仅收到能和引用来源事实对应的结论。姓名识别结合提交者的姓名清单、任务联系人及文本模式，试点需抽检姓名标注。

Maigret 和 Monid 走独立的异步调用账本，身份匹配后显式绑定候选。Monid 仅对弱线索、同一 Run 有相关免费检索记录及已实际尝试扫描的任务开放，免费检索过程由 Agent 记录。默认单轮上限 USD 0.15，各接口还有单次额度与次数限制。不确定是否扣费时保留预占，禁止重复发起。北京 worker、两家供应商开关和 OpenClaw 队列心跳均需按受控发布流程启用。配置与健康检查见 [Maigret 服务](../services/maigret-scanner/README.md) 和 [OpenClaw 侧车](../services/openclaw-sales-agent/README.md)。

## 设计系统（System）

### 系统字典（sys_dict）

可维护的下拉菜单选项表，覆盖 shoot_type、customer_level 等业务枚举。

- 后端模块：`backend/app/system/`（router/models/schemas/service 自包含）
- 前端工具：`frontend/src/utils/dict.js`
  - `getDictMap(type)` — 按类型从 `/api/system/dicts` 拉取，按类型内存缓存（`_cache` 对象）
  - `buildDictLabel(typeCodes, map)` — 支持逗号分隔多值，输出以"、"连接的中文标签
- 前端页面：`frontend/src/views/system/DictManagement.vue`（菜单：系统管理 → 基础字典）
- 前端 API：`frontend/src/api/system.js`（baseURL `/api/system`）

**已有字典类型**：
- `shoot_type`：产品白底图/模特图/色块图/视频/INS场景图/产品视频/包装图/其他
- `customer_level`：A级/B级/C级/D级
- `props_requirement`：道具要求（需用户在字典管理中创建条目，选择INS场景图时必填）

**shoot_type 多选存储**：以逗号分隔存入 VARCHAR(255)，如 `"product_photo,model_photo"`。前端提交时 `form.shoot_type.join(',')` 拼接，展示时 `buildDictLabel(row.shoot_type, map)` 解析。

### Windows Server 端口排查

生产环境用 NSSM 管理服务，不能用 `start.bat`（带 `--reload`，会抢端口）。

排查流程（端口被占时）：
```batch
netstat -ano | findstr :8001   # 找占用 PID
taskkill /PID <PID> /F         # 杀掉
nssm start CommissionSystem    # 正常启动
```
服务器上只能用 `deploy\deploy.bat` 部署，任何手动启动后端都会导致端口冲突。

## 钉钉工作通知（设计预约状态推送）

通过企业内部应用向指定用户发送点对点 Markdown 消息。

**核心模块**：
- `backend/app/dingtalk/client.py` — DingTalkClient 单例，token 自动缓存与刷新
- `backend/app/dingtalk/work_notify.py` — WorkNotifier，`topapi/message/corpconversation/asyncsend_v2`
- `backend/app/dingtalk/events.py` — 所有通知函数，统一消息模板 `_build_request_markdown`

**通知节点**：

| 触发事件 | 通知对象 | 标题 |
|----------|----------|------|
| 提交预约有冲突 | supervisor 角色 | 📋 设计预约待审批 |
| 无冲突直接进排期 | design_staff 角色 | 📐 新预约单待排期 |
| 审核通过 | 申请人 + design_staff | ✅ 已通过 / 📐 待排期 |
| 审核拒绝 | 申请人 | ❌ 被拒绝 |
| 确认排期 | 申请人 + 被指派设计师 | 📅 已排期（含设计师姓名）/ 📐 你有新的设计任务 |
| 开始执行 | 申请人 | 🚀 已开始执行 |
| 完成 | 申请人 | 🎉 已完成 |
| 每日 08:30 定时 | 申请人 + design_staff | ⏰ 拍摄提醒 |

**物流关键状态推送**：
- 核心文件：`backend/app/tracking/push_service.py`（`check_and_push` / `push_status_change`）
- 状态映射：`backend/app/tracking/status.py`（`normalize_status` / `PUSH_TRIGGER_STATUSES` / `STATUS_LABELS`）
- 触发时机：每次轮询更新运单状态后（`tracking/polling_service.py` → `poll_single`）
- 推送条件：`unified_status` 属于 `{out_for_delivery, customs_hold, delivered, exception}` 且不等于 `last_pushed_status`
- 推送对象：运单的 `dingtalk_user_id`（点对点工作通知，含短链）
- 防重机制：推送成功后更新 `shipment_tracking.last_pushed_status`

**物流日报**：
- 核心文件：`backend/app/tracking/daily_report_service.py`（`generate_user_report` / `push_daily_report` / `generate_daily_reports`）
- 模板：`backend/app/tracking/templates/daily_report.html`
- 生成时间：每日 08:30 APScheduler 触发
- 内容：今日速览 / 需关注 / 派送中 / 运输中 / 近7天签收 五个版块
- 前端查看：`/tracking/daily-report` 路由，左右分栏布局（日历 + 内容区）
- 注意：`generate_user_report` 参数为 `(db, user_id, dingtalk_user_id, report_date)`，`user_id` 系统 ID 用于存库，`dingtalk_user_id` 钉钉 ID 用于查运单

**环境变量**（服务器 `.env` 必须配置，否则报 `40035`）：
- `DINGTALK_APP_KEY` / `DINGTALK_APP_SECRET` — 企业内部应用凭证
- `DINGTALK_AGENT_ID` — 企业内部应用 Agent ID
- 钉钉开放平台需授权 `qyapi_get_member_by_mobile`（手机号查用户ID）

**TFT 备货预测微服务**（`.env` 可选配置）：
- `TFT_SERVICE_ENABLED` — `true` 时启用 TFT 微服务调用，默认 `false`（走公式兜底）
- `TFT_SERVICE_URL` — TFT 预测服务地址，如 `http://192.168.101.47:8003/predict`
- 配置通过 `app.core.config.Settings` 统一管理，`app.stock.constants` 从 `Settings` 读取（非 `os.environ` 直接读取）

**依赖变更**：新增 `apscheduler>=3.10.0`（`requirements.txt`）

**用户绑定**：用户管理页"同步钉钉"按钮通过手机号调 API 获取钉钉 userId，存入 `ark_users.dingtalk_id`。

### 日常订单钉钉群喜报（2026-10-09）

- 图片输出契约（2026-10-13 加载速度调整）：订单卡片先按 1200×675 绘制，再用 LANCZOS 缩至用户认可的 800×450 RGBA 真彩透明 PNG，仅使用无损 PNG 压缩，禁止量化到 256 色；真彩保留磨砂细纹和光晕渐变。图片通过 Markdown URL 显示，不按旧 200 KiB 目标压低画质；Ivy 同图预览从 925,951 字节降至 470,530 字节，减少 49.2%，卡片回归预算为 768 KiB。回归要求无文字玻璃区与原材质经过相同两次缩放后的像素一致，兼顾体积和质感。实际发布状态见 handoff。
- 方舟订单发票成功同步小满（`sync_status=synced`）后，由原 `festival_event_monitor` 每分钟检测，全年触发，不受发票日期、采购节窗口、`FESTIVAL_DATA_SOURCE` 或参赛名册限制。取数入口为 `invoice/order_notification_service.py`；取消中、已取消及未同步成功的订单排除。
- 2026-10-19 起关闭“新签喜报”的钉钉投递，只推送“大单来袭”“超级大单”；单笔 USD 总额扣手续费后 ≥5,000 发“大单来袭”，≥30,000 发“超级大单”，两种金额档位互斥。新签订单达到金额档位时只推送对应金额喜报；普通成交、未达到金额档位的新签及非 USD 订单均不推送。新签事件仍生成并保留供大屏和历史查看；大单文案仍可说明订单是“新签”，新签标记为空时使用成功推单审计中实际发送的标记。发布状态见 handoff。
- 沿用 `FESTIVAL_DINGTALK_WEBHOOK_URL/SECRET` 指定的现有群机器人及投递租约/退避重试，订单喜报标题和图片页脚为“方舟订单”。三类订单卡片采用浅香槟金磨砂玻璃、大光晕渐变、右侧星光和透明外部；动态嵌入采购节看板头像与内凹文字，名字下方和通知正文统一为“恭喜（所属战队）的（业务员名称）（新签/成交）（国家）的客户！”，隐藏具体客户名称和订单号。2026-10-12 起，战队按发票 `sales_user_id` 读取业务员账号当前业绩归属部门 `ark_users.okki_department_name`，不再依赖采购节 `user_rel_team.Team` 或有效 OKKI 绑定；部门缺失或空白为“未分队”。发送前重新读取当前部门并生成文案，调队后的待发通知使用新部门，旧队列不沿用带客户名称的 detail；已发送通知不补发。国家复用客户选择器的镜像/手动同步 overlay 新鲜度规则，缺失明确显示“国家未知”；非美元金额单独显示原币。底板在 `backend/assets/festival/order-glass.png`，不包含示例业务数据。未配置独立机器人时禁用发送，不回退全局告警群。
- 首次观察仅记录已同步发票 ID 基线，不补发历史；基线按每 1,000 个 ID 的固定范围分片保存，避免长期累积超过 MySQL TEXT 上限。后续首次成功同步才生成事件，发票编辑重推和任务重启不重复庆祝。`new_sign:<OKKI订单ID>` / `deal:<OKKI订单ID>` 与原采购节事件共用幂等键，避免两条检测链路重复建喜报；无远端 ID 时以发票号兜底。
- 分钟群推送在待发查询和数据库投递认领两处都只允许 `big_deal` / `super_deal`；已排队、等待重试或租约超时的新签通知也不得投递，不删除历史事件、不伪造已发送标记。普通下单和采购节首单/名次/目标等旧事件不再投递；大屏事件留档及 17:00 榜单日报保持活动规则；活动窗口外分钟任务直接检测日常订单，不依赖旧大屏聚合。隔离回归见 `backend/tests/test_invoice_order_notifications.py`，无表结构迁移。

### 9月新签目标大屏（2026-09-17）

- 独立服务`festival/september_service.py`、页面`/festival/september.html`，不改8月窗口、143目标、司龄积分、阵营或通知逻辑。目标：乘风21、行则将至15、星星之火11、无名10、稻乐偲14、专治不服15、多财多亿22、嘉树5，总113。
- 名册仍读取`lsordertest.user_rel_team`并沿用明确离职排除；按当前名册去重计团队人数，不能从8月个人目标反推9月目标。周露露（55951723）且Team为个人队/嘉树才映射嘉树；未知组或冲突名册不静默归组。
- 固定OKKI有效订单口径（同已有`_common_filter`，排除个人订单）；新签候选为9月且不晚于北京时间今日、标记新成交=是的有效订单。逐客户检查9月前所有有效成交，不依赖历史新成交标签；有历史有效净额（含零价样品）则排除重复新签。
- 同客同组多张新成交标记订单只计1个，金额决胜沿用现有新签额口径：这些有效订单`amount_usd`净额求和。不是GMV、不是积分、不是发票总金额，金额不出大屏API。负数新成交调整与正数完全冲销则不计有效新签，原订单状态变为无效也会在刷新时移除；退款依赖同步订单状态/调整事实，不额外读取回款流水推断退款。
- 跨团队重复客户不任意抢归属：列入数据问题、总完成返回null、第一评选暂停，8组展示仅作已归属数据核对。缺组、未知成员归属、缺客户ID、金额异常同样显式告警；诊断只返回计数，不暴露客户/员工标识。
- 第一评选用`Fraction`比较实际完成率、`Decimal`比较金额，同率同额可7队同时并列；嘉树不评第一。月底默认待复核，`FESTIVAL_SEPTEMBER_FINALIZED`默认false；复核后改true是展示状态，不冻结数据库事实，后续失效修正仍重算。
- 前端为Vite多页入口`frontend/festival/september.html`，构建输出仍在`dist/festival/september.html`。复用`src/styles/tokens.css`和`src/utils/datetime.js`，不在public复制令牌或日期工具。部署必须包含后端及完整前端构建，不可仅复制源HTML到public。原5屏底栏新增频道，团队积分榜→9月新签→摘要屏构成闭环；保留访问key和stay控制。
- 首屏失败不写0；刷新失败保留最后成功快照，5分钟陈旧阈值按服务端as_of；请求15秒超时、30秒重试，可手动恢复。浏览器后退命中BFCache时恢复轮询与时钟。不添加生产定时任务、不发送消息、不新增表。

### 每日 GMV 点对点推送

- 配置入口：系统管理 → GMV 日报配置（`dingtalk:admin`）；管理员日报只发给页面中明确勾选、且已绑定钉钉的用户。至少选择一名管理员并保存后才允许发送，避免首次上线只发队长版、漏发管理员版。
- 调度：北京时间每天 08:00 统计前一天 `account_date`，08:05、08:15、08:30 自动补发尚未成功的接收人；多实例用 MySQL `GET_LOCK` 避免同日并发。
- 有效订单：`status=13972831656`，或 `status=13972831654 AND status_name=已结清`；同时排除 `trail` 含“个人”的订单。金额使用 `amount_usd`，保留退款/负数。
- 归属：解析订单 `departments`，按每项 `rate` 分摊到队；100% 分摊时将分位舍入差额补到最后一项，非 100% 不静默归一并在管理员日报提示异常。
- 展示与排除：启用成员即使 GMV 为 0 也展示；罗馨瑜只在行则将至队伍汇总中排除，凯丽只在乘风队伍汇总中排除，个人行和原始 GMV 仍展示。配置外但有订单的人员/队伍也展示并告警，保证可对账。
- 配置存储：复用 `sys_dict` 的 `dingtalk_gmv_team/member/admin` 三个保留 type，无新增表；首次返回八队默认配置，后台保存后完全按字典配置运行。
- 投递可靠性：复用 `dingtalk_message_log`，在首次外部调用前一次事务冻结整批接收人的 Markdown 快照；成功后重复执行直接跳过，失败重试不因后续订单变化而改写当天已生成内容。调度仍有接收人失败时本次任务记失败，供运行中心告警。钉钉接口不提供业务幂等键，因此外部已受理、成功状态落库前进程崩溃时仍是 at-least-once（可能重复）语义，不宣称 exactly-once。
- 数据阻断：金额为空/非法/非有限数值，部门或 rate 无法识别、为负/非有限，或 rate 合计不等于 100% 时允许后台预览异常，但禁止正式发送，避免把不可对账的数据伪装成 0 GMV。

**定时任务**：`backend/app/schedulers/registry.py` 在 `start_scheduler()` 中创建 `AsyncIOScheduler`；当前完整 20 项目录以 `app/operations/models.py` 为准。下列是本节相关的早期任务清单（main.py 仅调用 `start_scheduler()`/`shutdown_scheduler()`，任务定义集中在 registry）：
  - `design_shoot_reminder` — 拍摄提醒，cron 每天 08:30（`check_today_shoot_reminders()`）
  - `shipping_daily_report` — 物流日报，cron 每天 08:30（`generate_daily_reports()`）
  - `staging_scan` — 暂存表扫描，interval 每 2 分钟（`scan_staging()`，Accio Work 推送的运单自动迁入 tracking 并触发轮询）
  - `tracking_poll_active` — 活跃运单轮询，interval 每 3 小时（`poll_active_shipments()`，轮询所有未签收运单的最新状态）
  - `insight_industry_daily` — 行业情报日报生成，cron 每天 08:30（`generate_industry_daily()`，外部信源抓取 → AI 整理 → 模板渲染）
  - `insight_ai_tools` — AI 工具速递生成，cron 每天 08:35（`generate_ai_tools()`，ahiot API 拉取 → 板块映射 → 模板渲染）
  - `insight_intelligence_overview` — 行业情报速览生成，cron 每天 08:40（`generate_intelligence_overview()`，遍历启用的 schedule_rules → 按规则选材 → AI 6 部分生成 → HTML 渲染）
  - `stock_daily_report` — 安全库存日报 + 低库存钉钉推送，cron 每天 08:30
  - `color_social_extract` — 社媒发色提取，cron 每天 08:00（Xpoz 竞品帖子图片 → OpenCV 提取主色 → 匹配色族 → 写入 trend_data）
  - `color_sales_aggregate` — 销售色彩聚合，cron 每周一 06:00（okki_orders 按颜色字段聚合 → 写入 trend_data）
  - `whatsapp_auto_sync` — 旧 provider 的 WhatsApp 增量同步，interval 每 5 分钟（`sync_whatsapp_accounts_job()`，受 `WHATSAPP_AUTO_SYNC_ENABLED` 开关控制）
  - `whatsapp_event_sync` — Baileys provider 事件变更同步，默认每 5 秒/500 条，`max_instances=1`、coalesce；在线程内消费并原子提交消息/来源/CRM/checkpoint。同样受自动同步开关控制。

**运行与自动化中心（2026-08-12）**：`/system/operations` 显示全部 20 个稳定 job ID、注册状态、下次执行、持久运行结果、服务健康和云端实例心跳。`operations:read/admin` 分离；控制权限不自动补授给 admin，须显式授权，动作只限本实例白名单任务。“立即执行”在线程安全的 scheduler loop 上向原 executor 提交一次运行，不改变 recurring trigger；暂停按实例写入 `ark_scheduler_job_policies` 并在重启后重放；控制审计写入 `ark_operation_audits`。`ark_job_runs` 默认保留 90 天并在重启时对账遗留 running；`ark_runtime_instances/heartbeats` 以服务+实例 claim 汇总 Shopify、OpenClaw、MCP 等独立实例，按部署策略失联降级、告警和自动退役。外部健康探测只使用部署环境的固定 URL + hostname allowlist，响应只显示 origin；页面不保存 root/SSH 凭证，也不提供任意远程命令。

**微信小程序环境变量**（服务器 `.env` 必配，否则小程序登录/报工失败）：
- `WX_MINI_APPID` — 微信小程序 AppID（`wx4dea4f10fe1bda19`）
- `WX_MINI_SECRET` — 微信小程序 AppSecret（从微信公众平台获取）
- `QR_SIGN_SECRET` — 二维码 HMAC 签名密钥（生产报工扫码验签用）

**小程序关联与退出**：`ark_users.wx_id` 存微信 OpenID。微信身份获取失败时只显示可重试的“微信登录”，没有 OpenID 不显示绑定表单，后端拒绝空值与纯空白。历史空字符串可在获取真实微信身份后重新绑定修复，不根据用户名猜填。主动退出保留账号关联，清除本地会话并持久化 `ark_manual_logout`；重开后须点击微信登录，登录成功才清除该标记。过期会话仍沿原路径重新识别微信。

**WhatsApp Connector 环境变量**（`.env` 可选配置，不配则 WhatsApp 功能不可用）：
- `WHATSAPP_CONNECTOR_BASE_URL` — WhatsApp Connector Node.js 服务地址（如 `http://localhost:3100`）
- `WHATSAPP_CONNECTOR_API_KEY` — Connector API 认证密钥
- `WHATSAPP_CONNECTOR_TIMEOUT_SECONDS` — 请求超时（默认 30）
- `WHATSAPP_AUTO_SYNC_ENABLED` — 自动同步开关（默认 `true`）
- `WHATSAPP_AUTO_SYNC_INTERVAL_MINUTES` — 同步间隔分钟数（默认 5）
- `WHATSAPP_AUTO_SYNC_BATCH_SIZE` — 每次同步拉取会话数上限（默认 100）
- `WHATSAPP_SYNC_MESSAGES_PER_CHAT` — 每会话拉取消息数上限（默认 100）
- `WHATSAPP_EVENT_SYNC_INTERVAL_SECONDS` / `WHATSAPP_EVENT_SYNC_BATCH_SIZE` — Baileys 事件调度间隔/批次上限（默认 5/500，必须为正数）。

**Baileys 连接与同步（2026-10-13 契约）**：公司专用业务号明确授权全部会话（含群聊）；正文读者、CRM 共享、AI 外发分别授权，管理员默认只看元数据。二维码仅内存保存，事件按变更序号消费，编辑/撤回有 revision 与 tombstone，展示实际覆盖和历史缺口。单机加密 SQLite、账号租约及代际/授权 fence；Node >=22.13。旧数据保留，切换需手机重新关联，不能导入旧浏览器凭据。详见 [实现约定](requirements/2026-10-13-whatsapp-baileys.md)、[验收报告](reports/2026-10-13-whatsapp-baileys.md)；运行配置见 Connector README 与 runbook。

## Design System

所有 UI 决策以 DESIGN.md 为准。做任何视觉相关改动前先读 DESIGN.md。
QA 时检查代码是否符合 DESIGN.md 中的颜色、字体、间距、圆角规范。

## 运单上传（OCR + 手动录入）

图片模式和手录模式互斥。提交前强制去重检查。

**后端**：3 个端点在 `app/tracking/router.py`（tracking 已是独立领域模块,业务实现在 `tracking/upload_service.py` 与 `tracking/ocr_service.py`）
- `POST /upload-ocr` — 接收 multipart 图片，调用 AI OCR，返回结构化字段 + confidence
- `GET /waybills/check` — 运单号去重（前端 blur 时调用）
- `POST /waybills` — 运单入库（返回 HTTP 201 + `{"code": 201, ...}`）

**前端**：`frontend/src/views/tracking/WaybillUpload.vue`，路由 `/tracking/upload`（需 `tracking:write`）

**AI OCR 调用链**：
- 路由层 `_call_ocr_sync()` → `app/ai/service.py` 的 `chat()` → OpenAI 兼容 API
- 通过 `run_in_executor` 在线程池执行，**函数内自建 `SessionLocal()`**（不传入请求的 db session，线程不安全）
- AI Preset `waybill_ocr` 必须绑定**支持图片输入的多模态模型**（如 StepFun step-3.7-flash）；纯文本模型不支持。推理模型（step-3.7-flash）会把分析放在 reasoning 字段而非 content，OCR 服务已自动兼容
- **OCR 字段值后处理**：AI 模型有时在 JSON 字段值中夹带解释文本（如 `recipient_name: "name**: ALISHA HAYES is clearly visible under TO"`）。`_clean_ocr_value()` 负责清洗：去引号、去 markdown、截掉 `is/was/visible/found...` 后的解释尾缀。JSON 正常解析和 reasoning fallback 两条路径都经过清洗
- AI Preset `insight_daily_organize` — 行业日报 AI 整理，将信源原始条目归类为 5 个模板板块（quick_overview / color_style_trends / trend_keywords / amazon_hot / competitor_updates / supply_chain），需较大 max_tokens（≥8192），推荐用 MIMO provider

**已踩过的坑（红线）**：
- `from pathlib import Path` 与 `from fastapi import Path` 命名冲突：文件顶部用 `from pathlib import Path as FilePath`
- AI 调用日志 `prompt_snapshot`（TEXT 列 ~64KB）：base64 图片轻松超限，`ai/service.py` 的 `chat()` 已做截断处理
- Preset parameters 用 `max_tokens`（不是 `max_completion_tokens`），否则部分中转站 400
- `image_url` 不传 `detail` 字段，部分中转站不认
- 前端 `request.js` 响应拦截器放行 `code === 200 || code === 201`（运单入库返回 201）
- `frontend/src/api/insight.js` 和 `frontend/src/api/system.js` 自建了 axios 实例但**没有注入 Authorization token**，导致所有 POST/PUT/DELETE 请求报 401。修复：参照 `request.js` 在请求拦截器中加入 `getAccessToken()` 注入 Bearer token
- **批量循环服务漏 import 静默失败**：`folder_upload_service.execute_folder_upload` 这种「逐文件 + try/except」结构里，循环体用到的名字漏 import 时 `NameError` 会被外层 `except Exception as exc: failed.append(...)` 吞掉，表现是"任务跑完但全部 failed"或"零写入但状态 completed"。改这类批量服务前先 grep 确认顶部 `from app.xxx.models import ...` 包含循环里所有 ORM 类。调试时让 except 块 `print(f"FAIL err={type(exc).__name__}: {exc}", flush=True); traceback.print_exc()`——uvicorn 默认不打 logger.info，print(flush=True) 才进 NSSM service.log
- **SQLAlchemy relationship `lazy="selectin"` 在大表上是 N+1 重灾区**：`Asset.versions/permissions/tags` 之前是 selectin，10K 行 `db.query(Asset).all()` 触发 30K+ 额外查询导致 87s。Asset 已改 `lazy="noload"` + 业务层按需 `joinedload`。新增 ORM 表设计 relationship 时，**默认用 `noload` 或 `raise`，由 query 显式 `joinedload/selectinload` 控制加载**，避免无意中拖垮列表查询
- **joinedload vs selectinload 选择**：`joinedload` 用 LEFT OUTER JOIN 一次拿全部数据，但主表带 LIMIT 或关联表行数多时会产生笛卡尔积（24 行 × 5 个 tag = 120 行传输 + ORM 反序列化）；`selectinload` 拆成 2 条 SQL（主表 + `WHERE id IN (...)`），在 LIMIT 场景或 1:N 关系 N 较大时反而更快。经验：**主表有 LIMIT 或关联表平均 >3 行时优先 selectinload**；1:1 关系或关联表总是 1-2 行时用 joinedload。Asset 列表查询（24 行 × 平均 4-5 tag）改 selectinload 后快 6 倍；TagDimension（5 行 × 平均 83 值）改 selectinload 后快 4 倍

**钉钉推送**：运单入库成功后通过 `dingtalk/webhook.py` 异步推送 Markdown 通知到群（不阻塞响应）

**运单录入统一模型**：无论是手动录入（`POST /waybills`）还是外部推送（`POST /staging` → `scan_staging`），写入 `shipment_tracking` 的关键数据保持一致：`is_active=True`、`carrier_name`（查 CarrierConfig）、`short_code`（自动生成）。创建后立即 `poll_single()` 触发轮询、状态推送、短链生成。后续所有数据更新和推送统一基于 `shipment_tracking` 表。

## 方舟洞见报告生成管线

### 行业情报速览（新架构，intelligence_overview）

从「情报采集库」选材，经 AI 加工生成 6 部分结构化的 HTML 速览报告。与旧 `industry_daily` 管线共存，长期可迁移。

**核心文件**：
- `backend/app/insight/intelligence_service.py` — 速览生成（`_select_items` / `_generate_with_ai` / `_render_html` / `generate_intelligence_report`）
- `backend/app/insight/item_service.py` — 情报条目 CRUD + 筛选
- `backend/app/insight/collector_service.py` — 采集引擎（按 source_type 路由）
- `backend/app/insight/schedule_service.py` — 定时规则管理
- `backend/app/insight/templates/intelligence_overview.html` — 单文件 HTML 模板（内联 CSS，支持打印）

**管线**：
1. 选材：手动（item_ids 列表）或规则（可信度/信源类型/条目类型/精选/上限）
2. AI 生成：6 部分结构（TL;DR / 市场趋势 / 大品牌动向 / 社媒动态 / 竞品信息 / 莱莎建议）
3. HTML 渲染：完整 HTML 文档，前端 iframe 嵌入
4. 存库：`InsightReport(report_type=intelligence_overview)`，HTML 文件存 `uploads/intelligence_reports/`

**选材规则**（`POST /api/insight/reports/intelligence/generate`）：
- `mode=manual_select`：传入 item_ids 列表
- `mode=rule_based`：配置 min_credibility_score / source_types / item_types / include_featured_only / max_items_total / competitor_filter

**定时生成**：APScheduler `insight_intelligence_overview` 每天 08:40，遍历启用的 `InsightScheduleRule` 执行。

### 行业情报日报 + AI 工具速递（旧管线，industry_daily / ai_tools）

直接走 RSS → AI → HTML，无中间结构化存储层。管理员可通过前端按钮或 `POST /api/insight/reports/generate/{report_type}` 手动触发。

**核心文件**：
- `backend/app/insight/reports_service.py` — 管线逻辑（fetch_rss / fetch_html / fetch_aihot_daily / _organize_with_ai / generate_industry_daily_report / generate_ai_tools_report / _save_report）
- `backend/app/insight/scheduler.py` — APScheduler async 包装
- `backend/app/insight/router.py` — 手动触发端点 + regenerate 端点

**管线1：行业情报日报**（`pipeline=external` 信源）
1. 遍历 active 外部信源 → 按 source_type 分发：`_rss` → `fetch_rss()`，`_scrape/_html/_bestseller` → `fetch_html()`
2. 每信源 `filter_items()` 关键词包含/排除过滤
3. AI 整理（`insight_daily_organize` preset）→ 输出 6 个模板板块 JSON
4. Jinja2 渲染 `industry_daily.html` → 幂等存库（同日覆盖）
5. AI 降级：preset 缺失/超时 → raw items 塞入 quick_overview，其他板块留空

**管线2：AI 工具速递**（`pipeline=internal` / aihot_api 信源）
1. 调 aihot API `GET https://aihot.virxact.com/api/public/daily`（必须带浏览器 UA）
2. 板块映射：`模型发布/更新→model`，`产品发布/更新→product`，`行业动态→industry`，`论文研究→paper`，`技巧与观点→tips`
3. Jinja2 渲染 `ai_tools.html` → 幂等存库

**已踩过的坑**：
- Google Trends RSS 旧 URL `trends/trendingsearches/daily/rss` 已废弃（404），新 URL 为 `trending/rss?geo=US`
- 信源 `request_headers` JSON 列曾被误存为整条配置（含 url/name/keywords 等非 HTTP header 字段），`_make_request` 已加 `isinstance(v, str)` 过滤
- aihot_api 信源的 `pipeline` 必须设为 `internal`（否则被行业日报管线误拉取，触发 `Unknown source_type` 日志）
- MIMO 模型推理消耗大量 tokens，`max_tokens` 需设 ≥8192
- **ELBNT-AI 是代理池服务**（非直连），api_base 必须用 `https://www.elbnt.ai`（带 www），协议类型为 OpenAI。`elbnt.ai`（不带 www）会超时。`/v1/messages` 端点也会超时，只能用 `/v1/chat/completions`。模型可用性取决于账号配额，`No available accounts` 表示该模型无可用后端（2026-07-03 实测：账号池全模型 503，属池子额度问题非配置问题）。**当前账号仅有 Claude 系模型（文本/视觉理解），无任何生图/图像编辑模型**——expo 效果图合成（expo_wig_composite preset）需另接图像模型后启用

## AI 接入模块

**后端领域模块**：`backend/app/ai/`（models/schemas/service/router 自包含）

**核心概念**：
- `AiProvider` — AI 服务提供商（api_base + api_key 加密存储 + `api_type` 协议类型 + 超时配置）
  - `api_type`: `openai`（Chat Completions，默认）/ `anthropic`（Messages API）
  - Anthropic 协议自动用 `x-api-key` + `anthropic-version` 头，请求体 `system` 为顶层参数，响应 `content` 为数组
  - `extra_headers` JSON 可自定义请求头（如 `{"User-Agent": "Mozilla/5.0"}`）
- `AiPreset` — 预设（绑定 Provider，含 model/system_prompt/parameters）
- `AiCallLog` — 调用日志（prompt 快照、响应快照、tokens、耗时、状态）

**调用方式**：业务代码通过 `from app.ai.service import chat` 直接调用：
```python
result = chat(db, preset_name="waybill_ocr", messages=[...], caller_module="tracking")
content = result["content"]
```

**推理模型兼容**：Step-3.7-flash / DeepSeek-R1 等推理模型把分析放在 `reasoning` / `reasoning_content` 字段，`content` 为空。`call_service.py` 自动 fallback 到 reasoning 字段；`ocr_service.py` 的 `_parse_reasoning_to_dict()` 从自然语言 reasoning 中用正则提取运单字段。

**API Key 加密**：`_encrypt_key()` / `_decrypt_key()` 使用 AES-256-GCM（需 `cryptography` 包），fallback 到 base64。

**前端管理页**：`frontend/src/views/system/AIManager.vue`（菜单：系统管理 → AI 接入管理，需 `ai:admin` 权限）

**订阅管理与全链路费用核算（2026-11-27，迁移 285）**：
- `ark_ai_providers` 保持 1:1 对应订阅源，扩展账务表 `ark_ai_provider_billings`、余额流水表 `ark_ai_balance_checkpoints`、统一模型单价表 `ark_ai_model_prices`（收编 `chat.pricing` 并兼容生图 `rate_card`）。
- 计费模块 `app/ai/billing_service.py` 覆盖 `call_service`（`chat`/`delegate`）、`stream_service`、`image_service`、`agent_service`（排除 `reservation` 预扣）及 3 处外部 pending 兜底清理；计费与业务结果严格隔离，失败只记日志不改调用状态。
- 预设归属由 `app/ai/feature_catalog.py` 统一维护（覆盖 `navigation.js` 分组及外部站点网关 / Agent 引擎 / 系统测试），启动种子 `seed_ai.py` / `seed_fx_settlement.py` / `seed_whatsapp_reply.py` 同步写入 `feature_key`。
- 前端「订阅管理」并入原提供商管理全部能力，移除顶部旧 4 卡并改用 `OverviewMetricCard` 汇总条（含在用固定订阅月折算、独立维度续费/余额预警、总账守恒）；「预设管理」升级为功能 × 提供商 × 模型三层面包屑筛选与分组列表。

## 短链接（leshine.work/s/{code}）

统一短链服务,承载物流推送链接、对外分享链接等场景。

**核心文件**：
- `backend/app/utils/shortlink.py` — `generate_short_link(url) -> str`,自管理 `SessionLocal`,签名兼容历史调用方
- `backend/app/api/short_link.py` — `POST /api/shortlink` 生成 + `GET /s/{code}` 跳转
- `backend/app/models/short_link.py` — `ArkShortLink` ORM
- `backend/app/services/short_link.py` — `build_short_link(code)` / `build_carrier_tracking_url(carrier, no)`,承运商 URL 模板

**生成规则**：`MD5(url + time.time_ns())[:6]` 作短码,同一 `original_url` 7 天内复用已有短码,唯一约束冲突换 salt 重试 5 次,异常时回退返回原始 URL(不阻断业务)。

**路由行为**：`GET /s/{code}` 走双查找——先查 `ark_short_links` 命中即跳并 `click_count+1`;落空查 `shipment_tracking.short_code`(向后兼容 b9f3d6e 之前已发出的承运商短码);都未命中 302 跳 `SHORT_LINK_BASE_URL`(默认 `https://leshine.cloud`)。`code` 长度约束 1-8 字符,兼容 6 位新码与 8 位旧码。

**环境变量**：`SHORT_LINK_BASE_URL`(默认 `https://leshine.cloud`,需指向跑本后端的公网入口才能跳转生效)。

**已踩过的坑**：
- 迁移没跑 → `ark_short_links` 表不存在 → `generate_short_link` 异常 fallback 返回长 URL,前端弹窗看到的还是 FedEx/DHL 长链。部署必须 `alembic upgrade head` 到 013。
- 服务器旧代码 `/s/{code}` Path 限制还是 `min_length=8`,6 位新短码会被路由验证挡掉报 422。需要把 9ef6128 部署到生产。

## 设计预约不可用日期

`design_unavailable_date` 表的 `reason` 字段建表时就有(003 迁移),但之前没透出给前端。现在:
- 后端 `app/design/service.py` 的 gantt 接口返回 `{date, period, reason}` 三元组
- 前端 `GanttChart.vue` 把日期/时段表头包在 `el-tooltip` 里,hover 显示"全天不可用：XX"或"上午不可用：XX / 下午不可用：YY"
- 排期视图 `GanttView.vue` 的图例下方加了一行灰色色块说明,告知用户不可预约日的颜色含义

**同步不可用日期的生命周期（2026-07-30 BUG 修复后的契约）**：确认排期勾选 sync_unavailable 时，按 `reason = "排期任务 {task_no}"` 写入全天(period=NULL)不可用行，这个 reason 精确匹配是行与任务的**唯一关联**（表无 task_id 列）。写入点固定三处：confirm 创建（request_service）、reschedule 迁移（schedule_service，删旧+按新区间重建，跳过已被占日期）、cancel 释放（request_service）。已知取舍：
- 两任务同步区间重叠时，后确认的任务在重叠日不建行（确认时按日期查重）；先确认任务改期离开后重叠日会被整体释放，后确认任务补不回来
- 任务改期进入全被占用的区间会重建 0 行 → 该任务失去同步标记，之后改期不再迁移（有 logger.warning + service.log print + 审计快照 moved_unavailable_dates 可追溯）
- 半天(am/pm)手工行会挡住同日全天同步行的创建（与 confirm 语义一致）
- 根治方案是给表加 task_id 列、reason 退为纯展示，暂不做
- complete 动作不释放「实际完成日 ~ 计划结束日」之间的尾部占用，提前完成需手工去日历删（待办）
- 前端技术债：`GanttChart.vue` emit 的 `reschedule` 事件全前端无监听（拖拽改期路径不通，`useDesignManage.handleReschedule` 是死代码）

## 物流跟踪数据范围

数据范围由系统权限控制，用户无法在页面上切换：
- `tracking:read`（仅本人）→ 后端通过 `ark_users.dingtalk_id` 关联 `shipment_tracking.dingtalk_user_id` 匹配；dingtalk_id 缺失时兜底用 `dingtalk_user_name == username`
- `tracking:read_all`（查看全部）→ 后端不过滤，显示所有用户的运单
- `super_admin` 角色自动等同于 `tracking:read_all`
- 看板统计和运单列表共用 `_apply_data_scope()` 公共函数，同一权限口径

**口径限制**:钉钉 Accio Work 推送进暂存表的运单,`dingtalk_user_name` 存的是钉钉昵称(中文),与系统登录名不匹配——这类运单在仅有 `tracking:read` 的用户视图中不会出现。如果将来要统一,需要给提交人匹配加 `OR dingtalk_user_id == 当前用户.dingtalk_id` 二级匹配。

## 报表中心（Stimulsoft Reports.JS）

用 Stimulsoft Reports.JS 替代原 JimuReport（Java 微服务已移除）。前端直接 DOM 挂载 Viewer/Designer（无 iframe），后端提供 JSON 数据 API。

### 架构

```text
前端（按需加载 Stimulsoft JS）
  ├── /report 路由 → ReportCenter.vue（模板管理）
  ├── /report/view → ReportView.vue（Stimulsoft Viewer）
  └── 生产订单打印 → StimulsoftViewer 组件（el-dialog 内） + HTML 打印（新窗口）

后端
  ├── /api/report/templates — 模板 CRUD
  ├── /api/report/data/{report_code} — JSON 数据组装
  ├── /api/report/print/production-order — 生产订单 HTML 打印（Jinja2 渲染，无鉴权）
  ├── /api/report/export/production-order — 生产订单 Word 导出（python-docx，延迟导入）
  └── 权限: report:read / report:design / report:admin

前端静态资源
  └── frontend/public/vendor/stimulsoft/reports-js/
      ├── stimulsoft.reports.js          # 核心引擎（非压缩版，含 StiLicense 类）
      ├── stimulsoft.viewer.js           # 查看器
      ├── stimulsoft.designer.js         # 设计器
      ├── stimulsoft.blockly.editor.js   # Blockly 编辑器
      ├── stimulsoft.reports.export.pack.js  # 导出（pack 版）
      ├── stimulsoft.reports.chart.pack.js   # 图表（pack 版）
      └── localization/zh-CHS.xml
```

### 关键文件

```text
backend/app/report/
├── router.py          — 模板 CRUD + 数据端点 + HTML 打印端点
├── models.py          — ReportTemplate ORM (ark_report_templates)
├── schemas.py         — Pydantic 模型
├── data_service.py    — 报表数据组装（含 _pivot_items 长→宽透视 + 公斤数统计）
├── category_service.py — 产品分类规则（17 条 model+unit 规则，供 data_service + print_workstation_service 共享）
├── docx_export.py     — 生产订单 Word 导出（python-docx，支持 A4/A3/A5/B5 + 横竖版）
└── templates/
    └── production_order_print.html — 生产订单 Jinja2 HTML 打印模板

frontend/src/
├── composables/useStimulsoft.js  — JS 动态加载 + License 激活 + Viewer/Designer 工厂
├── components/StimulsoftViewer.vue — 通用报表查看组件
├── components/StimulsoftDesigner.vue — 报表设计器组件
├── api/reportCenter.js           — 报表 API client
└── views/report/
    ├── ReportCenter.vue          — 模板管理页
    └── ReportView.vue            — 独立报表查看页
```

### 数据库表

- `ark_report_templates` — 报表模板（report_code UNIQUE, name, description, template_content LONGTEXT, version, status, created_by, updated_by）

### 报表数据组装

`data_service.py` 按 `report_code` 分发到对应函数：

| report_code | 函数 | 说明 |
|---|---|---|
| `production_order_print` | `get_production_order_print_data` | 生产订单打印，按 `(model, unit)` 双键 17 规则拆表（源自《发帘与贴发产品清单.xlsx》，Excel 顺序先匹配先胜，"其他"兜底），每张子表 `_pivot_items` 透视为宽格式（按 group 排序）+ 公斤数统计（纯色/T色，全量列）+ Jinja2 HTML 渲染（方案C）+ Word 导出。左上角分类标签来自 Excel「左上角单元格显示内容」列，含 `\n` 多行：HTML 用 `white-space: pre-line`，Word 用 `_set_cell_multiline()` + `<w:br/>` |

### 全平台时间口径（2026-08-26）

- 业务库 `DATETIME` 与 API 默认都表示北京钟面时间；Python 写入走 `app.core.time.beijing_now()`，MySQL 连接每次执行 `SET time_zone='+08:00'`。
- 123 迁移只转换 58 张表、142 个能从真实写路径证明为 UTC-naive 的历史字段，涵盖生产单/明细创建时间、售后重试/审批、素材与 AI 会话、洞察采集、客户/设计生图、智能获客和 Agent 审计时间；转换前原值存入 `ark_platform_time_backup_123`。108 已处理的发票时间不再二次转换；素材 `updated_at`、设计生图提示词模板等已确认混合 `NOW()`/UTC 的列明确保留，不做破坏性猜测。
- 旧代码的 `datetime.now()`、SQL `NOW()`、外部系统时间以及 ORM `datetime.utcnow()` 可能共同写入同一列（生产单 `updated_at` 即为实例）；无法仅凭数值安全判定历史偏移，因此混合列只修正未来写入，不做猜测性批量平移。
- 123 有强制维护窗口门禁：必须停止所有连接同库的写实例并设置 `ARK_TIME_MIGRATION_MAINTENANCE=1` 才能执行；上线顺序和失败恢复见 `docs/runbook.md`，开发中的活动实例不得直接在线升级。
- JWT/OAuth 签名、跨机器作业租约和外部协议保留 UTC 内部契约；它们进入页面时由 `frontend/src/utils/datetime.js` 按 `Asia/Shanghai` 转换展示。
| `process_card_print` | `get_process_card_print_data` | 工序卡片打印，查询明细 + okki_products 字段(color/size/unit/description/product_remark) + 工序链(order_product_process) + 二维码纯文本(qr_data `ARK-P:{id}:{sign}`) |

新增报表只需：(1) 加一个 `get_xxx_data(db, params)` 函数 (2) 注册到 `_DATA_DISPATCH` 字典。

### 模板设计

模板 (.mrt) 在 Stimulsoft Designer 中设计，通过 API `POST /templates` 存入数据库。模板只消费 JSON 数据，不直连 MySQL。

### Word 导出格式规范

生产订单 Word 导出（`docx_export.py`）完整格式定稿（2026-06-24，对齐 reference.docx 参照文档）：

1. **页面设置**：页边距 1.27cm（四边），列数 > 10 时自动切换横版，默认横版导出
2. **动态列宽**：颜色列固定 3.5cm + 合计列固定 2.0cm + 数据列均分可用宽度（确保单页内显示）
3. **表头行重复**：前两行（等级+尺寸）标记为 `<w:tblHeader>`，跨页时每页顶部自动显示完整表头
4. **字号与颜色**：
   - 左上角分类标签（如"T3寸；钢琴色比例1：1"）：10pt 加粗纯黑
   - 列表头第二行（如"修稍到19寸"）：10pt 加粗纯黑
   - 数据区所有文字：12pt 加粗纯黑
   - 0 值单元格：显示为空（空白，无灰色标记）
   - 合计列：12pt 加粗金色（`#D4941C`）
5. **签字区**：制单人/审核人/日期移至页头订单信息行（与订单编号/批次号/备注同行，用双全角空格分隔）
6. **页脚**：仅页码"第X页/共X页"，纯黑色 14pt（四号字）加粗居中，使用 Word 域代码（`PAGE` + `NUMPAGES`）动态更新

实现细节：
- `_set_cell_multiline()` 默认字号 10pt（左上角分类标签），二级表头第二行 10pt
- `_COLOR_GRAY = RGBColor(0x71, 0x80, 0x96)` 仅用于页脚装饰文字，表格内容全部纯黑
- 页脚通过 `OxmlElement` 构造 Word 域代码（`w:fldChar` + `w:instrText`），确保页码动态更新
- 默认导出方向改为 `landscape`（`router.py` 第 371 行 Query 参数默认值）

### 已踩过的坑

- `Scripts/` 下的 `.pack.js` **不含 StiLicense 类**，License Key 设置被静默忽略，永远显示 trial。必须用 `Demo/scripts/` 下的非压缩 `.js`（如 `stimulsoft.reports.js` 11.8MB）
- `ReportCenter.vue` 的 `openDesigner` 不能在 `_ensureDesignerLoaded()` 完成前调 `new Stimulsoft.Report.StiReport()`——核心 JS 还没加载完，`window.Stimulsoft.Report` 是 undefined。修复：StiReport 创建移入 `createDesigner` 内部
- `createDesigner` 第二个参数从 `StiReport 实例` 改为 `mrtContent 字符串|null`，内部在 JS 加载完成后创建 StiReport
- 透视后列按 group 排序（2026-06-09）：`_pivot_items` 的 `column_defs` 必须按 `(product_remark, size)` 排序，否则 Jinja group-header 切换检测会重复生成 `<th>`，产生空列
- SQL GROUP BY 不含 production_*_requirement（2026-06-09）：同一 `(color, product_remark, size)` 因 `production_color_requirement`/`production_size_requirement` 不同被拆成多行，透视后多出虚假列。改用 `MAX()` 聚合
- python-docx 延迟导入（2026-06-09）：`docx_export` 在 router 顶层 import 会导致未安装 `python-docx` 的环境启动失败（`ModuleNotFoundError`），改为端点内 `try/except ImportError` 延迟导入
- `_COLOR_GRAY` 未定义错误（2026-06-24）：删除 `_COLOR_GRAY` 常量定义但页脚代码仍引用。修复：重新添加常量并注释用途（仅页脚装饰文字）
- 中文路径编码失败（2026-06-24）：`PackageNotFoundError` 尝试读取桌面中文文件名 docx，Python pathlib 编码失败。解决方案：用户另存为标准 docx 并放入项目目录，使用 ASCII 文件名

## 展会 AI 试戴（expo）

**零售商城试戴返回**

- 商城打开方舟 `/expo/retail` 时，通过链接片段传入当前商城的返回地址。试戴页仅接受 `https://mall.leshine.cloud`、`https://leshine-wig-platform.pages.dev` 和 `localhost`、`127.0.0.1` 的 HTTP 或 HTTPS 开发地址，路径须为 `/retail` 或其子路径。没有可用返回地址时仍回到旧 Pages 商城，兼容直接打开试戴页的旧入口。
- 方舟后端通过 `EXPO_RETAIL_GRANT_INTROSPECTION_URL` 向商城服务核验和绑定试戴资格。新旧商城入口共用同一 Pages 服务，默认走 Pages 直连，浏览器返回地址不会改变该请求的目标。

**生图提示词页面配置（2026-09-07，139 迁移）**

- 当前入口为「展会营销 → 生图提示词」(`/expo/prompt-versions`，expo:admin)。创建、复制、编辑、启停、设默认和未保存内容预览均在此完成；试戴两条路径共用动态风格选择器。详情见 `docs/requirements/2026-09-07-expo-prompt-versions.md`。
- 生图文案只从 `ark_expo_prompt_versions.config_json` 读取。`prompt_catalog.py`/`scene_catalog.json` 只定义字段和场景元数据；`prompt_renderer.py` 负责展开。迁移 JSON 是冻结的初始数据，不能当运行时兜底。下面历史章节中的固定版本/常量描述属于旧实现，139 后以本节为准。
- 每次生成在扣额前锁读版本，保存同一修订的最终文本与输入路径快照。后台任务只读快照，运营修改不会改变在途请求；请求层配置失败不创建任务、不扣额。旧 `prompt_variant` 入参已移除，新入参是 `prompt_version_id`。历史图片保留，不伪造旧快照。
- 编辑需带 expected_revision，409 后保留当前草稿，请重新打开最新版本后合并修改。默认版不能直接停用；先切换默认，再停用。试戴选项在入页、focus 和手动刷新时更新；所选 ID 对应正文每次提交都会重读。
- **发布前置条件**：先停止接收新生成、等待现有生成线程完成，再由项目部署入口检查并升级到 139，随后切换前后端并刷新试戴设备页面。旧进程不会保存快照，不能与新版本长期混跑。数据库迁移只在授权部署流程执行，开发验证仅隔离 SQLite；MySQL 行锁并发效果未在隔离 MySQL 中实测。
- 初始三版与回滚后的旧版生成文本在固定随机选项下的 78 个组合 SHA-256 完全相同；这验证默认行为保持一致，不代表 AI 出图具有像素级确定性。

主体设计见 `docs/requirements/2026-07-03-expo-ai-wig-tryon.md`（品牌约束/三管线/匹配引擎/数据库全在里面），此处只记增量与坑：

**合成双入口 + 发色选择（2026-07-04，047 迁移）**
- `ExpoSession.mode`：`tryon`（拍照→分析→匹配→换发合成）/ `scene`（客户佩戴假发实拍→跳过分析匹配→选场景直接生成场景大片，不生成话术）。scene 会话建档即 `status=analyzed`
- ~~发色只读跨域复用 `ark_color_palette`~~（048 已废弃）→ **发色库独立表 `ark_expo_hair_colors`（2026-07-07，048 迁移）**：参照发型库管理——上传色板图（复用 `color/calc_service.extract_dominant_colors` K-means 自动提取主色 hex）+ 颜色描述；选定后按**快照**存 `ExpoResult.hair_color_json`（hair_color_id/code/name/hex/swatch_path/description），历史行仍是 palette 旧形态（只读展示不受影响）。**合成升级为三图**：自拍 + 发型参考图（≤2）+ 色板图，色板图固定末位、prompt 用 "LAST reference image" 指代；色板图文件缺失时自动退化为纯文本描述子句（`_color_clause(with_swatch=False)`）
- 场景清单 `ai_pipeline.SCENES` 服务端硬编码（business/banquet/cafe/travel/home），场景 prompt 不下发前端，`GET /expo/scenes` 只出 key/label/tagline
- `ExpoResult.wig_id` 可空（scene 结果无关联发型），序列化 `wig_name` 回退 `scene_json.label`，线索台/分享页复用同一渲染

**发型库字段对齐《发型推荐分析表》（2026-07-07）**
- `fit_tags` 新增四个销售参考维度（JSON 内嵌，无迁移）：`occupations[]` 职业场景 / `life_scenes[]` 生活场景 / `sell_positions[]` 销售定位 / `not_suitable[]` 不适合人群——**不参与匹配打分**（matching 未知 key 自动忽略），列表页新增「销售定位」列
- 气质词汇扩到 6 个：知性优雅/减龄轻盈/自然日常/端庄大气/**温柔清纯/时尚轻熟**——三处强同步契约：WigLibrary STYLES + RegisterScreen style_pref + ai_pipeline `_ANALYSIS_INSTRUCTION` temperament 枚举，改任一处必须同步另两处
- 肤色/脸型选项 label 改为业务语言（冷白/白皙、自然黄皮、心形/瓜子脸），value 是 AI 分析枚举**不可改**；matching 客户可见理由 heart 文案改「瓜子脸」

**结果页分享与驻留（2026-07-07）**
- 二维码从照片区右下角（遮挡人像）移出，独立黑金卡片放页面底部：墨色码点+暖米底保证可扫性（反色二维码部分扫码器不认），金边+光晕做质感，配「扫码带走」衬线字
- 结果页加入 `NO_IDLE_STEPS`——**不再 60 秒自动清场跳回首页**，只能点「返回主页」手动触发 resetAll；注册/拍照/匹配屏的 60s 空闲回归保留。隐私权衡：客户照片会驻留屏幕直到手动返回，展会场景由销售引导收尾

**kiosk 匹配屏改单选生成（2026-07-07）**
- 交互从「Top3 批量全生成」改为「轻触选一款生成」：默认预选匹配第一名（不让用户思考），卡片金边+✓ 选中态；「换一批候选」在匹配屏内切 Top3⇄第4~6名（后端 serialize 本就给前 6）；结果屏「换一批」改「试试其他发型」→ 回匹配屏再选，历史成品保留在结果轮播并自动跳最新，二次生成用胶囊提示不遮挡浏览
- 后端零改动：走 `GenerateRequest.wig_ids` 单元素列表；`batch` 参数与 `pick_batch_wig_ids` 保留为 API 兼容路径（不传 wig_ids 时仍按批取）
- CSS 坑：入场动画 `fill: forwards` 会永久持帧锁住 transform，后加的 `:active` 按压 scale 全部失效——改 `backwards` 填充（基态即终态，动画只写 `from`）

**三格回退单场景 + 用户选场景（2026-07-07 晚，方案 A）**
- 三格在 ELBNT 同步接口上结构性走不通：单图 200~300s+，>300s 被**对方网关 504**（本地超时再高也没用）。回退单场景合成（实测 ~130s 安全区），保留锚色机魂结构与三图输入（自拍+发型参考+色板）
- 新增 tryon 生成场景单选：`TRYON_SCENES`（home 居家/office 办公/gathering 聚会，prompt 服务端），默认「原景」不置换背景；`GenerateRequest.scene_key` + `GET /scenes?mode=tryon`；快照存 `ExpoResult.scene_json`
- **分支判定改按 wig_id**：wig_id 为空=scene 模式（佩戴实拍杂志大片），有 wig=tryon（scene_json 是可选生成场景）——不能再用"有无 scene_json"判模式
- 300s 生图超时与 420s 看门狗保留不回调（对 130s 是宽余量，无害）

**tryon 合成模板重写为「锚场色机魂」三格结构（2026-07-07）**
- `_COMPOSITE_TEMPLATE` 按用户定稿的三格效果图 prompt 重写（英文）：锚=FIRST image 角色分工+身份锁定 / 场=HOME·OFFICE·GATHERING 三格并排（每格显式光源方向，发丝受光跟随场景）/ 色=原相机直出质感+负向排除（塑料感/磨皮/插画感/头套感）/ 机=85mm 胸上构图三格机位一致 / 魂=三格身份严格同一。输出规格：单张 16:9 三等分拼接
- 发型多角度参考图上限 2→3（正面/45度/侧面）；发色子句光照措辞改 "each scene's lighting" 适配三格
- **已知风险**：三格人脸一致性对生图模型是高难度指令；不稳的降级方案是拆三次单场景生成后程序拼接（scene 模式已有同型实现）。多场景合一已以可选项回归（见下），此风险转为观察项

**多场景合一回归 + 6 寸输出规格（2026-07-07 深夜，Provider 已切云雾）**
- 生图 Provider 从 ELBNT 切「云雾」（api.wlai.vip，模型 gpt-image-2，后台 AI 接入管理可再切）：单场景实测 41~135s，早先 504 结构性瓶颈解除，「多场景合一」以 `TRYON_SCENES` 第 4 个可选项回归（key=multi），不阻塞主路径
- multi 走 `_build_multi_scene_prompt` **完整替换式中文 prompt**（用户定稿锚场色机魂），不与英文 `_COMPOSITE_TEMPLATE` 组装；锚点句按实际送图动态拼装（无参考图退化为款式描述、无色板退化为文字色号/原色），避免指涉不存在的图
- 防"只换背景"：锚只锁面部/五官/肤色，显式放开表情/姿势/服装/配饰由场景决定；【场】逐区写死穿着动作神态（居家针织服捧热饮/办公衬衫微侧/聚会连衣裙举杯回眸）；排除清单加"复制粘贴感"
- **输出尺寸走 API `size` 参数**（`edit_image(size=...)` 覆盖 preset，prompt 文字仅二重锚定）：单场景竖版 1024x1536（6 寸 102×152mm）、multi 横版 1536x1024（6 寸 152×102mm）、scene 大片模式不限定沿用 preset

**话术时序前置 + 顾问侧展示收敛（2026-07-07，用户纠正驱动）**
- 话术生成从「全部效果图完成后」前置到「合成启动时并行」（`_start_batch` 成功即触发；完成后触发保留为兜底），合成等待 1~5 分钟即顾问沟通窗口；前置/兜底并发用 `_start_strategy_once`（inflight set + 锁 + strategy_json 已存在即跳过）互斥，进程内有效（--workers>1 需重新设计）
- **kiosk 是与客户共享的屏幕**：销售面板撤下话术卡片与 internal 发况备注，kiosk 端不再拉取 internal 载荷（useTryOnFlow 移除 internalSession）；话术唯一展示面 = 试戴线索台（顾问自己设备），详情抽屉对"生成中"会话每 5s 静默轮询（silent 参数：showLoading false + suppressToast，2 分钟上限；只轮 generating / done无话术，analyzed 死会话不轮）
- 话术 grounding：strategy context 注入本次试戴发型的特征/卖点/匹配理由（`_tried_wigs_block`）+ 客户脸型特征行，硬性要求点名发型并做"发型特征↔脸型特征"因果挂钩、禁止杜撰清单外细节；`expo_sales_strategy` preset system prompt 补边界句（发型×脸型搭配效果属情感线不算参数）。注意：前置生成时 reaction 尚不存在，心动款进不了话术文本（提速换个性化，用户知情）
- 面容分析 prompt 加 face_shape 六型判定标准（长宽比/三段宽度/下颌线）+ 新增 `face_features` 客观特征字段（**不进客户屏白名单**，供话术引用）
- 结果屏新增「查看大图」灯箱（预览框 cover 裁切 → contain 完整显示；入口是按钮而非点图——图片表面被对比滑块手势占用）

**生成场景改版：职业场景 + 滑动选择器 + multi 下线（2026-07-09）**
- `TRYON_SCENES` 重构：移除 office/multi，新增 5 个职业场景 whitecollar 白领高管/teacher 老师/shopowner 老板娘/civilservant 公务员/doctor 医生（顺序即卡片顺序），保留 home/gathering。默认选中第一个（whitecollar），**「原景」独立选项移除**——每张换发都置换场景；仅弱网 `loadTryonScenes` 失败(tryonScenes 空)时 selectedTryonScene 留 null 退回原景 keep_bg 兜底
- **叙事化单人收敛**：新场景带强动作（演示PPT/讲课/接待/看材料/检查病人）。`_TRYON_SCENE_CLAUSE` 重写为放开姿势/手势/表情让人物自然融入场景+自信神态，硬锁面部身份与发型发色，第二人物（学生/病人/顾客）只作虚化背景暗示、绝不清晰出镜（避免单人自拍合成崩第二张脸/手）。配套把 expression 从 `_COMPOSITE_TEMPLATE` 硬锁移出、改由 `_TRYON_KEEP_BG_CLAUSE` 承担（原景仍锁表情，场景放开），消除同一 prompt 内「锁表情↔随场景改表情」的自相矛盾
- **multi（多场景合一）整块下线**：删 `_MULTI_SCENE_PROMPT`/`_build_multi_scene_prompt`/`_SIZE_LANDSCAPE`/`TRYON_SCENE_MULTI_KEY` 及 `_build_prompt` 的 multi 分支（上一条 2026-07-07 的 multi 记录已失效，此为历史）。DB 里若存历史 scene_json.key=="multi"/"office" 的 result 行仅影响「重新生成」，resolve 返回 None → 落 keep_bg 竖版；已生成图按 image_url 原样回放不受影响
- **滑动图片选择器**（`MatchingScreen.vue`）：场景 chip 换成 scroll-snap 横向滑动，居中卡=选中并放大(scale 1 vs 0.82)，原生 snap 吃触摸惯性；`syncScene` rAF 节流按 offsetLeft 找居中卡回写 `selectedTryonScene`；点卡 `scrollTo` 平滑居中；prefers-reduced-motion 降级去 scale
- **场景示意图约定**：`scene_image_url(key)` 探测 `uploads/expo/scenes/<key>.{jpg,jpeg,png,webp}`，存在即 `GET /scenes?mode=tryon` 返回 `image` URL，否则 null → 前端退化金线渐变占位卡（emoji 图标）。**运营把实拍/AI 图丢进该目录即自动生效，无需改代码**。场景图仅示意、不参与合成

**生成场景扩到 20 景 + 分类 Tab（2026-07-10）**
- `TRYON_SCENES` 新增 13 景（律师/银行柜员/公司财务/社区主任/药剂师/小区管理员/高铁出差 + 喜婆婆/接孙放学/广场舞领舞/老年大学/闺蜜咖啡/晨间公园），共 20 景。prompt 沿用「场景空间+单人动作+主光源方向+虚化第二人物」结构
- **长辈场景 prompt 用 poised/graceful/radiant/refreshed 等气质词表达「假发衬得更精致」，刻意不写 younger**——合成锁脸+锁年龄，写"变年轻"会导致脸变形。药剂师「没看出戴假发」由基础模板的自然发际线保证
- **分类分段**：`tryon_scene_category(key)` 分 career(12)/life(8)，`_TRYON_LIFE_KEYS` 集合驱动；`GET /scenes?mode=tryon` 每景带回 `category`。分类不落库，仅驱动前端分组
- 前端 `MatchingScreen.vue`：20 景单行滑动退化（滑 4 屏才到底、客群找不到自己的场景），改**分段 Tab（职场专业/长辈生活）**——上方金色胶囊切类，滑动条按 `visibleScenes` 过滤，每类 8~12 张一两滑到底。`syncScene` 改按 visibleScenes 取 key；`switchCategory` 选中新类首景+复位居中；默认分类=默认场景所属类。保留居中放大手感
- 新场景占位卡 emoji 补齐（`SCENE_EMOJI` 20 项，无图时用）

**场景示意图后台管理页（2026-07-10）**
- 新页 `/expo/scene-images`（`views/expo/SceneImages.vue`，navigation.js order 17，`expo:read/admin` 可见、`expo:admin` 可传删）：按分类分组的卡片网格，每景上传/替换/删除示意图，复用 `getScenes({mode:'tryon'})` 拉列表
- 后端 `ai_pipeline.save_scene_image(key, upload)` / `delete_scene_image(key)` / `downscale_inplace`（2026-07-14 起统一压缩入口，原 `_downscale_scene_image` 并入）：存 `uploads/expo/scenes/<key>.<ext>`，**先删同 key 各扩展名旧图**（避免 scene_image_url 探测歧义）+ 超 1200px 降采样；`POST/DELETE /scenes/{key}/image`（expo:admin）。示意图仅甄选页示意、不参与合成
- 前端替换同扩展名时 URL 不变，`?t=Date.now()` 强制刷新缓存

**kiosk 销售面板改版：线索列表+话术查看（2026-07-13，亮哥指令部分覆盖 07-07「话术不落 kiosk」）**
- 单击品牌字（无会话也可进）→ 三视图：①线索列表（对应 web 线索台，姓名/手机关键词搜索 350ms 防抖，本单客户置顶标「本单」）②话术详情（opener/跟进/异议镜像 ExpoLeads + 试戴款 chips；生成中 5s 静默轮询出话术即停）③本单反馈表单（仅本单客户可进，提交即结束本单）
- 新端点 `GET /kiosk/leads` + `/kiosk/leads/{id}/strategy`（expo:write）**与 /leads（expo_lead:*）刻意分离**：手机号服务端脱敏、无备注/微信号；话术载荷含**原图+已完成效果图**（2026-07-13 亮哥指令加图；客户建会话前已签拍照同意，详情页横滑图集+灯箱）但**无 internal 发况**——隐私红线现状：internal 发况与客户流程屏话术仍禁止
- 门店数据范围（2026-09-02 补，此前 kiosk 未隔离、绑定门店的账号可见全量线索）：两 endpoint 与 /leads 共用 `_lead_store_scope`——按操作账号绑定的启用门店过滤，`expo_lead:read_all`/超管不限，无门店绑定=空集，strategy 跨店一律 404 不暴露存在性
- 共享屏兜底：60s 空闲自动清场回 attract（sales 步不在 NO_IDLE_STEPS 白名单是刻意的）

**kiosk 全流程「上一步/主页」导航（2026-07-13）**
- 外壳 ExpoKiosk 头部统一实现（attract 不显示）：左「‹ 上一步」右「⌂ 主页」，7 屏零改模板；返回映射集中在 `useTryOnFlow.goBack()`——register→主页(清场)、capture→register(保留表单)、analyzing/matching/scene→capture(停轮询重拍)、result→matching|scene(**生成中禁用**)、sales→openSales 记录的来源屏（销售面板入口=**单击**品牌字，2026-07-13 亮哥指令由长按 3 秒改单击；仍以 sessionId 存在为前提，客户共享屏不做明显按钮）
- 主页确认弹层门槛=sessionId 已存在（拍照后流程有实际代价）；无会话直接回；step 回 attract 时自动收弹层（防 60s idle 清场残留）
- **重复建档修复**：capture 退回 register 改信息重提交走 `PUT /customers/{id}`（update_customer，consent_at 只置不清），不再二次 POST /register 污染线索台
- 屏内重复按钮已拆：ResultScreen share-row 的「返回主页」、SalesPanel「返回效果页」（外壳导航覆盖）

**kiosk 拍照页最佳拍摄角度引导（2026-07-13）**
- 进入拍照屏自动弹「三步拍出高级感」示范浮层（kiosk 用户皆一次性用户，每客展示合理；**一客只自动弹一次**——flow 级 guideShown 标志 resetAll 复位，register↔capture 往返/失败退回均不重弹）：两幅 SVG 金线示意图（机位俯角侧视 + 三分线构图）+ 三条要点（略微俯拍/微侧面容/构图靠上），取景框顶部「拍摄示范 ✦」胶囊可重开，副标题随 tryon/scene 模式切换
- 取景椭圆中心 46%→40%（头部落上三分之一，下方多容纳肩颈上身）；tryon 底部 tip 同步改角度文案，scene 模式 tip 不动
- 拍照仍是 1:1 中央裁剪未改——真竖版全身入镜需改裁剪比例并回归合成管线，待单独决策

**推荐引擎优化：主推 + 优先级折算 + 从库选择 + 抓拍感（2026-07-11，060 迁移）**
- **主推 `must_recommend`**（060 加 SmallInteger，UI 原叫「必推」）：**2026-07-13 起语义升级为置顶**（065 同步列注释）——主推款整体排在推荐列表最前（即使匹配分为 0 也占第一），多款主推之间按匹配分排序，**仍走性别硬过滤**（不给男顾客强推女款）。至臻锚点降级为只替换第一批内的非主推位，第一批被主推占满且无至臻时跳过并 log。`list_wigs`（管理列表 + kiosk picker）同步按 `must_recommend DESC` 首位排序。旧语义（保证前 6 不强占第一）已废弃，`_ensure_must_recommend`/`GUARANTEED_LIST_SIZE` 已删除
- **优先级折算加分**：`final = base + min(priority*unit, cap)`（默认 unit=0.2/cap=6.0，`config/expo_matching.yaml` 可覆盖 `priority_boost`）。同评级内 priority 高的显示分更高、排更前，封顶保证低匹配高 priority 款不跨大档超过高匹配款（weights 最大 30 ≫ cap 6）。显示 score 与排序 key 用同一 `score_by_id`
- **从发型库选择**：kiosk 甄选页默认 6 推荐外加「从发型库中选择其他款」按钮 → `GET /wigs/picker`（启用发型轻量列表）网格浮层 → 选一款塑成"自选卡"(score=null、custom 标记)插到 `shownMatches` 最前并 setSelectedWigId，可继续选发色/场景后生成
- **场景 prompt 抓拍感**：`_TRYON_SCENE_CLAUSE` 收尾改为 candid documentary snapshot——眼神/头自然朝向场景内动作对象、非直视镜头、非摆拍、第三方随手拍的松弛微表情

**已踩坑（2026-07-04 对抗性审查修复）**
- 后台线程的批量启动函数（`_start_batch`）必须：状态置位与插行合并单事务 + except 回滚 + 会话标 failed + `_log_fail` 双写——初版漏兜底，非法 wig_id 会把会话永久卡在 generating
- kiosk 轮询状态机的失败路径必须显式收尾：`analyzing` 属 BUSY_STEPS（不挂 idle 定时器），失败时留在原地 = 展位永久卡屏，需退回 `capture`；整批效果图全 failed 时 session 仍推 `done`，前端要用「results 里没有任何 done」补判并给重试出口
- 「换一批」类按钮的可用性必须由后端总量驱动（`total_matches`），否则第 3~4 次点击必撞 400/422
- **参考图原图直传拖垮生成时长（2026-07-07 线上 session=13 实case）**：发型库参考图 1.6~16MB 原图直传，3 张/请求 + base64 膨胀，叠加上游拥堵把单场景生成推过 300s 被 502/504。修复：`_prep_image` 统一压缩口径（最长边 1280 + JPEG q88，实测 16.6MB→155KB），已达标小 JPEG 原样发避免二次有损；压缩失败回退原始字节不阻断。**新上传的发型/色板图无需人工控制体积，管线兜底**
- **三格模板撞生图 180s 超时（2026-07-07 线上 session=11 实case）**：三格 prompt 单图生成实测 184~200s，`MIN_IMAGE_EDIT_TIMEOUT_SEC=180` 掐死正常请求。修复：下限提到 300s，expo 看门狗 `STALE_GENERATING_SECS` 联动 300→420（**看门狗必须大于生图超时**，否则误杀在途请求）；合成失败原因现在落 `session.error_message`（此前只进控制台，排障要翻 AI 调用日志）。三个数字的联动关系已互写注释
- **模型偶发输出非法 JSON（2026-07-07 线上 session=9/10 实case）**：面容分析返回的 JSON 字符串值内夹未转义英文双引号 → `Expecting ',' delimiter` → 会话直接 failed，且原始返回没落日志无法排障。修复：`_chat_json` 统一入口（分析+话术共用）——解析失败带纠错反馈重试一次（要求字符串内改用中文引号「」），重试仍败才抛；失败日志带 content 前 300 字符；分析 prompt 补严格 JSON 约束
- **idle 定时器与全局 pointerdown 的竞态（2026-07-07 线上实case）**：根容器 `@pointerdown="touch()"` 先于按钮 click 触发，「生成」点击瞬间在忙态置位前武装了 60s idle 定时器且无人清除 → 126s 合成等待中途整页 resetAll 跳回首页。修复：`generate/generateScenes/submitPhoto` 置忙态后立即补一次 `touch()`（清残留定时器，guard 保证不再武装）
- **卡死状态看门狗（2026-07-07 线上 session=6 实case）**：后台合成线程随进程重启丢失 → result 永久 generating、session 永久 generating、前端无限轮询。修复：`service.get_session` 读取时自愈——pending 超 180s / generating 超 300s 标 failed（有成品则 session 推 done 照常展示），logger+print 双写
- **性别硬过滤全灭必须兜底（2026-07-07 线上 session=5 实case）**：男顾客 × 全女款库 → gender 过滤剔掉全部候选 → kiosk「为您甄选 0 款」死屏。修复：`match_wigs` 过滤后候选为空且库非空时降级为不过滤照常排名（logger+print 双写告警）；有任一款存活则不触发兜底。打分制下其余维度只影响排序不会清零，0 款仅两种可能：性别全灭（已兜底）或发型库全部停用
- `POST /generate` 用 `status=generating` 做幂等挡板；`_refresh_session_status` 用条件 UPDATE（`WHERE status='generating'`）做多线程收尾互斥，避免重复触发话术生成

**夏季衣橱子句 + kiosk 相机切换（2026-07-18 开发，2026-07-19 合入 main）**
- `ai_pipeline._SUMMER_WARDROBE_CLAUSE`：换装路径（tryon 场景置换 + scene 场景大片）统一注入夏季着装子句，**原景保持路径锁定原服装不注入**。不写具体品牌名（图像模型见品牌名易生成 logo/花押字，侵权+穿帮），用风格描述 + 显式禁 logo
- kiosk 拍照页（CaptureScreen）支持前/后置摄像头切换 + 拍照/相册端上压缩（1080px JPEG，2026-07-22 确认已在生产）；云 Nginx body-size 相关注记已进 runbook

**穿搭 look 池取代裙装单一枚举（2026-07-21 合入 main 并部署）**
- 原「裙装/T恤/POLO/短袖旗袍」四类枚举 + 配色×花纹变奏收敛为裙装单一输出，依亮哥两组参考图重写：`_OUTFIT_LOOKS` 16 套完整搭配（法式极简通勤，衬衫/针织/半裙/阔腿裤/牛仔裤，中性色盘）每次合成随机抽一套注入；非锁定场景 prompt 的写死单品词全部泛化为 "lightweight summer outfit"
- `uniform: True` 语义从「制服」外扩为「场景规定装」：weddinghost 旗袍 / squaredance 舞蹈装 / scene 模式 banquet 旗袍加锁只注首饰；正式场景下休闲单品（牛仔/球鞋）由 prompt 指示转译为同色系正装款；参考图牛仔迷你裙调整为及膝（客群中老年女性）；防回填回归测试锚定非锁定景不得再写死单品词

**素材云端代理缓存 + 场景图版本号（2026-07-22）**
- 云 Nginx `/uploads/expo/` 开 proxy_cache（30d TTL + use_stale 隧道断连出旧图），实测 MISS 1.06s → HIT 0.015s；素材除场景示意图外全 uuid 命名换图即换 URL 天然不脏，场景图固定名由 `scene_image_url()` 拼 `?v=<mtime>` 破缓存。清缓存命令与注意事项见 runbook「性能监控」节

**生图 provider 切 TeamRouter（2026-07-31 晚，云雾当日 24 点停服倒逼）**
- 云雾（wlai）gpt-image 模型 2026-07-31 24:00 停服。`expo_wig_composite` 切到 **TeamRouter**（provider id=10；当前官方地址 `https://api.teamorouter.cn`），model 仍是 `gpt-image-2`
- **preset parameters 必须带 `{"input_fidelity": "high"}`**：该参数专治合成脸变形，wlai 自 2026-07-20 起拒收、只能靠摘参兜底，TeamRouter 接受且带上后反而更快。实测不带它时五张里有一张把客户圆脸做成瘦脸尖下巴眼睛放大；带上后四张脸颊饱满度/眼睛大小/轮廓都忠实。**漏配等于放弃保真控制**
- `quality` 已从 parameters 移除（在 wlai 上已证伪不生效，在 TeamRouter 上未验证，22s 已够快不必冒不确定性）
- **实测**：走 `edit_image` 真实链路 21.3/50.2/26.8s；裸测 12 次采样中位 27s、最慢 50.2s；云雾同期 165~190s，**快 6~8 倍**。TeamRouter 13 次调用全成功，云雾同期 3 次挂 1 次
- **直连可达免隧道**：2026-08-25 官方 Base URL 已变更为 `api.teamorouter.cn`；开发机直连 `/v1/models` 实测 0.6s，旧 `.com` 域名直连超时并导致设计生图与展会试戴连续失败。`.env` 的 `AI_IMAGE_PROXY` 保持留空，生产直接访问 `.cn`；若显式配置代理，改动后必须重启后端
- api_base 不带 `/v1` 无妨：`build_image_url` 会自动补，拼成 `/v1/images/edits`
- 待办：生图从 180s 降到 25s 后，`MIN_IMAGE_EDIT_TIMEOUT_SEC=300` 与 `STALE_GENERATING_SECS=420` 显得过宽（provider 挂了客户要等 5 分钟才见错误），可评估收紧，但需先摸清展位并发下的排队分布

**出图档位选择器撤除（2026-07-31）**
- 实测云雾中转站(api.wlai.vip)**根本不透传 quality 参数**。同输入同 prompt 只改档位：耗时 high 168.5s / medium 165.8s / low 172.4s / 不传 180.6s；`output_tokens` high 与「不传」同为 5402、medium 与 low 同为 5488（随机分组，与档位无关）；体积反而 low(2134KB) > medium(2036KB) > high(1912KB)，**与 quality 语义完全相反**；目视发丝/皮肤/五官细节无可辨差异
- 撤掉的理由不是「参数没用」而是**它在向客户撒谎**：kiosk 上承诺「形象速览 快一倍·约1分钟·画质略简」，实际两档都是 165~180s、画质相同。销售照着这个跟客户说"赶时间选速览"，客户照样等三分钟——假选择 + 错3倍的时长承诺，直接烧信任
- **后端一律保留**（`GenerateRequest.quality` / `ExpoResult.quality` / `_image_params` 的请求级覆盖 / `api/expo.js` 入参默认 null）：换到真正支持该参数的通道后把选择器加回来即可，届时时长数字**必须重新实测再写**
- preset 里的 `quality: high` 留着无害（同样不生效），但知道它是死配置

**构图从全身远景收到腰上中近景（2026-07-31）**
- 亮哥反馈「合成图全是全身远景，体现不出写真效果和头发质感」。根因是 `_FRAMING_CLAUSE` 写死了「3米外·mid-thigh up·**禁止**头肩特写·占画面中间三分之一·头占身高1/7」，且它压过了 `_TRYON_SCENE_CLAUSE` 里那句「shallow depth of field focused on the face and hair」——两条子句自相矛盾，模型听更具体的那条
- **这条子句本身是 2026-07-27 亮哥反馈「头身比不协调、融入感差」后加的，本次是往回收。改它前务必分清两个病别再来回推翻**：头身比失衡/贴图感 ← 相机太近的**透视畸变**与背景压缩，靠「拍摄距离+85mm长焦」治，不是靠把人拍小治；发丝看不清 ← **景别**太远，只能靠收取景治。故防畸变四道约束原样保留，只收景别到「1.5米·waist-up·头发是主体·发型完整入框不许裁切」（85mm+1.5m 正是经典半身人像组合）
- 实测对照（同输入同场景 whitecollar，只换构图子句）：头部占画面高度从约 20% 提到 30%+，胎毛波波的层次与发丝光泽清晰可辨；头身比正常无大头畸变、背景虚化得当环境仍可辨、人物真实处于空间中——**7-27 的两个问题都没复发**。2:3 竖版下腰上构图实际仍带到胯部，16 套穿搭 look 的下装没有完全丢失
- 已知取舍：强环境依赖的场景（广场舞领舞/晨间公园/高铁出差）在腰上构图里场景辨识度会下降。先统一景别观察实际效果，确有必要再按场景分档，不提前优化
- 原景保持路径（`_TRYON_KEEP_BG_CLAUSE`）不注入本子句、构图跟随客户原照片，不受影响；该路径只在弱网 `loadTryonScenes` 失败时兜底走到

**结果图品牌水印（2026-07-31）**
- `ai_pipeline.stamp_logo(path)` 在右下角叠加 `app/expo/assets/watermark_logo.png`，调用点在 `_run_composite` 里 `_save_result_image` 之后、`make_display_image` 之前——**顺序是硬要求**：kiosk 展示版由原图派生，分享短链/线索台/平板打印又都读 `image_path`，盖在原图上一次即覆盖全部对外出口；顺序反了展示版就没水印
- **LOGO 绝不能写进 prompt 让模型画**：生成模型画标识必变形、中文必错乱。品牌资产只能出图后用确定性图像处理叠加
- **尺寸/边距按图片宽度取比例，不写死像素**：中转站不严格遵守 `size` 入参，同一档配置实测回过 1024x1536 与 887x1774 两种规格（2026-07-31），写死像素会让角标忽大忽小
- **水印一律裸贴，任何形式的「底」都已废弃（2026-08-01 修订）**：原先是白色半透明底板（alpha=184），中途试过白色外发光，**两者都已删除**。底能保深色背景上的可读性，代价是照片右下角永远挂着一块糊白/灰的异物，浅色照片上尤其像贴纸。配套地，素材 `watermark_logo.png` 本身也去了白底——孔雀徽章内部原是不透明纯白（实测 alpha=255 的纯白 10.5 万像素），**只删代码里的底、留着素材白底等于没删**。该素材约束由 `test_logo_asset_has_no_opaque_backing` 守住：品牌物料重新导出极易带回白底，而那是「图正常、只是水印像贴纸」的静默回归。
- **深色背景的可读性改由单色反白版解决**：落点墨迹加权亮度 <100 时整枚水印换纯白线稿，否则用品牌彩版。白版**运行时从同一素材的 alpha 通道派生、不落第二个文件**——两份 PNG 必然随品牌物料更新而漂移，而漂移的那份只在深色照片上才露头。阈值 100 是七档平底逐档目视定的：彩版 ≤80 时深绿中文发闷、110 以上可读；白版 ≤140 都清楚、≥170 发虚。两版可读性交叉点其实在 150，**故意不取**——实拍照片落点多在 120~140，按交叉点切会让品牌色几乎不再出现。宽度比 0.15 是选型结果——0.12 中文偏小、0.19 喧宾夺主
- 不透明原图盖章后存回 RGB 而非 RGBA：RGBA PNG 体积多三成，结果图要经隧道回源到展位屏。实测 1831KB→1630KB
- 失败（LOGO 缺失/图损坏/编码失败）返回 False 且不动原图，只 logger+print 告警，不阻断合成
- 单次盖章实测 ~666ms（其中 LOGO 解码仅 32ms），5 线程并发 wall 763ms（Pillow 放 GIL），相对生图 ~180s 占 0.4%，**刻意不做 LOGO 缓存**——省 32ms 不值得引入跨线程共享状态
- **编码格式认 `im.format` 而非扩展名**：`_save_result_image` 一律写 `.png`，但它的 URL 分支明确接受 jpg/webp，换生图供应商后若真回 JPEG，按扩展名当 PNG 重编码会膨胀数倍打进隧道
- **幂等**：已盖章的图带 PNG text chunk / JPEG comment 标记 `leshine_stamp`，二次调用直接返回不叠加——当时的实证是连盖 3 次白底板会从 alpha 184 累积到近乎不透明；底板虽已废弃，幂等对裸线稿同样必要（半透明边会越叠越实）
- 启动自检 `bootstrap.check_expo_watermark()`：LOGO 缺失只告警不阻断（没水印 ≪ 展位后端起不来）。缺失时的表现是「图正常出、就是没水印」，现场察觉不到，所以必须在启动期喊出来
- 历史结果图（本次改动前生成的）没有水印，未做回溯补盖。**若将来要补，两个坑**：①先加幂等标记再动手（已加，见上）；②`scripts/compress_expo_uploads.py:88` 是 `if disp.exists(): continue`，补完原图必须先删 `_disp.jpg` 再重生成，否则 kiosk 屏和线索台缩略图仍是无水印版
- 已知局限：LOGO 是竖版全套锁标，缩到 153px 宽时「莱莎健康假发」六字约 14px 高、孔雀细羽线条并团。**建议设计部另出一枚角标专用简化横版锁标**（图形 + LESHINE，去细描线）

**扫码上传照片入口（2026-08-01）**

设计见 `docs/requirements/2026-08-01-expo-qr-photo-upload.md`；架构是签名 HMAC 令牌（`{customer_id}-{exp}-{sig}`，10 分钟有效，不落库）+ 待取照片目录，kiosk 轮询到达后进既有预览态。以下是审查/实现中浮出的非显而易见之处：

- **`resolve_pending` 的路径穿越校验是唯一真正起效的防线**。`uploads/expo/pending/` 与 `uploads/expo/photos/` 是平级目录，且共用同一套 `c{customer_id}_{hex}{suffix}` 命名（`upload_service.photo_filename`）——这意味着 `../photos/c42_xxx.jpg` 这样的 payload 能同时通过归属校验（文件名前缀对得上）和存在性校验（文件真实存在）。挡住它的只有 `candidate.parent != root` 这一道。已有测试钉死这个场景，**不要以为归属/存在性校验就够而去"简化"路径穿越那道检查**。
- **客户端的 EXIF 处理是承重结构，不是锦上添花**。手机上传页在 canvas 画图前先 `createImageBitmap(file, {imageOrientation: 'from-image'})`——canvas 重新编码会丢 EXIF，而后端 `downscale_inplace` 依赖 `ImageOps.exif_transpose` 转正；如果朴素地直接 canvas 降采样，每一张竖拍人像都会歪着躺进 kiosk。若 `createImageBitmap` 不可用或抛错，页面选择直传原图，而不是可能转向出错的重新编码图——宁可慢，不可错。
- **一个有效令牌在 10 分钟窗口内可被重放**（设计上刻意不落库以避免「文件传没传上」出现两份真相）。损害面靠两道防线兜住：每个客户只留最新 3 张待取照片（`upload_service._prune_pending`），加上 kiosk 顾问在预览态确认「就用这张」才真正入库。
- **60 秒 kiosk 无操作清场在二维码面板打开期间被挂起，且上界钉在令牌 10 分钟过期**。没有挂起，扫码→翻相册→上传这条路径必然超过 60 秒，功能一上线就是坏的；没有上界，客户扫完码就走会让 kiosk 永久卡在拍摄页——两者缺一都不成立。

**面部神采子句 + 提示词版本开关（2026-08-01）**

2026-09-07 曾在 `639f3f78` 加入购买意向目标并让三版都允许美颜。亮哥反馈人物失真且购买意向效果不达标，已要求完整撤回，恢复以下原版本规则。提示词组装测试只能验证接线与约束，不能证明本人相似度、审美效果或购买意向改善；再次调整前应先做真实出图对比。

亮哥反馈「年龄较大的女性出图脸部不够有精神和光泽」，并明确「补强提示词，不要过于美颜」。

- **病根不是年龄，是这套 prompt 从没交代过脸该怎么打光**。原景保持（`_TRYON_KEEP_BG_CLAUSE`）与场景置换（`_TRYON_SCENE_CLAUSE`）两条子句都只写了「**头发**的高光阴影跟随光源方向」，脸的用光一字未提；再叠上「面部与肤色与原图完全一致」和「禁止过度磨皮」两道锁，模型最省力的解就是把脸平铺直叙地渲出来。胶原蛋白少的脸在平光下尤其显疲态，所以在年长客户身上先暴露。补的是**摄影用光与眼神**（暗部补光、颧骨眉弓塑形光、眼神光、唇颊血色），禁的是磨皮/去皱/瘦脸/放大眼睛——逐项写死，堵掉模型「变年轻=变好看」的捷径。
- **三条措辞是刻意的，改之前先读代码注释**：①不写 radiant/glowing/youthful（美颜滤镜触发词，一写就翻车成磨皮脸）；②不指定主光位、只说「跟随现场光再塑形」（原景保持路径要沿用客户原照片的光，硬派新主光会让脸与背景光不咬合）；③不提年龄（prompt 里出现 mature/elderly 会把人往老里推）。
- **合成版本改为客户在甄选页必选（2026-08-01 当天二次改版，085 迁移）**：三档「真实 / 柔光 / 美颜」，默认真实，换发页与场景页各一份同样的控件，选择随 `ExpoResult.prompt_variant` 落库。
  - **三版差别只在皮肤怎么处理，用光是共有底座**——「真实版」是真实的**好照片**，不是没打光的照片。若真实版不打光，上面那条反馈对每个不改默认值的客户（也就是绝大多数）就原封不动地留着。
  - **美颜版真磨皮**，但范围死死限定在面部皮肤，并配一句只在该版出现的护发（`facial skin ONLY` / `never soften, blur, smooth or plasticise the hair`）——磨皮会连带把发丝磨成塑料感，而发丝正是要卖的东西。
  - **收尾句必须跟着版本走**（审查 C1）：`_TRYON_STYLE_TAIL` 排在版本子句之后且是全篇最后一句，位置权重更高。原来写死的 `true skin texture with visible pores` / `no over-smoothing` 与美颜版正面打架——文字变了、指令未必活到出图，那是换了形态的假选择。现按版本分 `_STYLE_TAIL_TEXTURE_KEPT` / `_STYLE_TAIL_RETOUCH_OK`，realism 与发丝要求两版都保留。
  - **值域在 Python 与 JS 各声明一次**，靠 `frontend/tests/expoPromptVariants.test.mjs` 直接读两边源码比对；同一文件还钉住了接线（wire key、两个生成调用点、resetAll 复位、常量导出）——审查实测这四处任一被改都不会被值域测试发现，而每一处都等价于「客户点的那一下永远到不了图上」。
  - ~~曾短暂存在过一个后台 preset 参数开关（`face_vitality`）~~，同日随本次改版删除：同一段提示词留两个控制入口就是两份真相，且界面既然是必选项，后台默认值永远轮不上。**照旧文档去 AI 管理页配这个键不会有任何效果。**
- **效果尚未经实拍验证**。提示词的好坏只有真实生成能验，测试只能证明「子句接进去了、没被润色成美颜词、开关切得动」。

**列表缩略图（2026-08-01）**

甄选页把发型封面渲成 76×92、发型库弹层也只有一格大小，而库里封面是 1024×1536 的 PNG、单张约 2MB。**即使浏览器缓存完美命中、一个网络请求都不发**，平板每次进屏仍要从磁盘读 2MB 并解码 150 万像素，一屏 6 张就是 900 万像素——表现出来就是「每次进入合成页面图片还是在重新加载」。**缓存命中和「感觉很快」是两回事**：命中只省下载，不省解码。

- 为什么既有压缩没救它：`downscale_inplace` 的口径是「长边超过 1600 才压」，这些封面是 1024×1536，**卡在阈值以下一次都没被处理过**，PNG 原样落盘。2026-07-14 那次网络拥堵治理压的是上传原片，没覆盖到已在库里的这批。
- 做法：`make_thumb_image` 生成 `{stem}_thumb.jpg`（长边 400 q82），与结果图的 `{stem}_disp.jpg` 同一套约定——同目录、约定式命名、**不入库不迁移**。序列化返回 `thumb_url`，前端列表写 `thumb_url || cover_url` 回退，存量补齐前列表不会空白；详情页与预览大图仍走原图。
- `results/` 不做：效果图是整屏展示，本来就有 `_disp` 版。
- **存量脚本要在每台机器上各跑一次**：`python -m scripts.build_expo_thumbs [--dry-run]`（幂等，不改原图不改库路径）。开发机与北京云实例已跑；**办公室生产实例的 `uploads/` 是独立一份，尚未跑**——不跑功能也正常（回退原图），只是不快。
- 实测（186 张发型封面）：字节 205.1MB → 2.3MB（1.1%），解码像素 65.4MP → 4.4MP（6.7%）。

**客户手机号 11 位校验（2026-08-01）**

`CustomerRegister` 的 `phone` 加了归一 + 校验，前端 `useTryOnFlow.normalisePhone` 是同一套规则的第二处声明（两处同步维护）。

- **先归一再校验，不是直接卡格式**：展位是客户自己在触屏上填，`138 0013 8000`、`138-0013-8000`、`+86138…`、中文输入法的全角数字都是常见写法而非错误输入。NFKC 折全角 → 剥非数字 → 剥 86 前缀 → 卡 11 位。
- **归一后的纯数字是落库值**：`phone` 同时用于线索台关键词检索与 `mask_phone` 脱敏，库里混着带横杠和不带横杠的会让检索**静默漏命中**。
- 真关卡在后端 schema（kiosk 页面可绕过，且同一 schema 服务建档与「返回上一步」修改两条路径）；前端那份只为让客户当场知道错在哪。

**瘦脸客户出图变胖（2026-08-02，08-01 面部神采子句次日暴露）**

亮哥反馈脸颊瘦的客户合成图两颊显著变胖。病灶全在 08-01 新增的用光/皮肤措辞：①「lift the shadow side with gentle fill」——生图模型没有打光只有重画，颧下凹陷被当暗部填掉，凹陷没了脸就圆（soft 版「heavy fill」最重）；②「do not slim the face」单向否定禁令，模型为保险往「不瘦」偏；③「blood warmth in the cheeks」的语料原型=饱满苹果肌。

- 修法：填光带上限（保住暗部细节即可、结构性阴影不动）+ 对称几何锁（same face width/cheek contour/jawline as the first image, **neither slimmer nor fuller**）+ 血色只留唇。几何锁必须带「locks structure, not expression」豁免——场景文案明写 radiant smile，无豁免会僵脸或锁被无视。
- A/B 实证（同图/同发型/同场景/同 look，每格 n=1）：旧版复现变胖，新版颊宽保真、08-01 的神采无回退、微笑场景表情自然。
- 措辞设计依据唯一真相源=`_LIGHTING_BASE` 上方注释 ①~④；测试锚定：几何锁三版三路径全查、病灶词回潮探测扫整段 prompt、美颜版磨皮后复锁顺序断言。
- 观察项：年长客户气色若因血色收窄回潮，用 "natural warmth in her complexion" 补，**不要**把 cheeks 加回来（无测试拦语义回潮，靠这行字）。

## 素材中台标签体系 v2（asset，2026-07-22 切换并退役旧维度）

方案全文 `docs/requirements/2026-07-22-asset-tag-taxonomy.md`。旧 5 维体系是文件夹路径逐层平移的产物（文件夹=单层浏览结构，标签=多维正交检索结构，平移必乱），重构为 11 维正交体系。

### 改这个模块前必须知道的

- **`is_visible` 是新旧体系并存/切换/退役的唯一执行开关**，不是显示偏好。`GET /tags/dimensions` 默认只回 `is_visible=1`；前端筛选面板、`folder_upload` 路径匹配、AI 建议标签**三条链路全部只认可见维度**。维度管理页用 `?include_hidden=1` 才看得到隐藏维度。
- **体系定义唯一真相源是 `app/asset/taxonomy_def.py`（`TAXONOMY_V2`）**，含英文名/别名/parent 挂靠，种子与迁移脚本共用。`tag_service.py` 的 `DEFAULT_DIMENSIONS` 已换成新 11 维——否则新环境/测试库会初始化出第三套体系。
- **值域绝不能硬编码进 prompt 或代码**。这是上一代体系失效的根因：`asset_analyze` preset 与响应解析侧 `_DIMENSION_MAP` 都写死了 9 维老值域，体系一改就**静默失效**（AI 照常返回，标签全打不上）。现在值域在运行时注入 user message，preset 的 system prompt 保持通用；`seed_ai.py` 对存量行做「市场地区」签名检测触发升级。
- **编辑标签是「按维度合并」语义**：`PATCH` 只覆盖请求中出现的维度，未出现的维度保持原样，清空要显式传空列表。不是整体替换。
- **单选维度违规抛 `SingleSelectViolation` → 400**。
- **`folder_upload` 合并判定是子集语义**（目标标签 ⊆ 已有可见维度标签才算同一素材的新版本），防止重传把同一批素材建成一堆重复。
- **`folder_upload` 浏览器直传链路**：弹窗默认允许选择或拖放文件夹，浏览器先只传 `webkitRelativePath` 清单完成标签确认，最终再以 multipart 上传文件本体；服务端把相对路径落到 `ASSET_UPLOAD_STAGING/.web-upload-*` 受控临时目录，拒绝绝对路径/`..` 穿越，入库完成或失败后清理。文件名识别默认关闭，开启时只去最后一个扩展名。
- **标签匹配三档处理**：value/name_en/aliases 精确匹配直接采用；未精确命中时用包含关系 + SequenceMatcher 做关键词相似推荐（阈值 0.58，最多 3 个候选）；确无相似项时，拥有 `asset:admin` 的用户可在上传弹窗内选择可见非托管维度并延迟到执行事务中自动建标签，不跳维度管理页。普通上传用户只能确认已有标签，托管维度和停用同名值均拒绝自动创建；若全部文件入库失败，会回收本次创建且未被使用的标签。
- **浏览器分块直传**：选择或拖放文件夹后，前端先提交路径和大小清单，再按 4MB 分块顺序上传，服务端完成完整性校验后组装到受控暂存目录并复用原批量入库流程。这样无需提高生产网关 5MB 请求上限；单次限制为 2000 文件、20GB，总层级不超过 20 层。上传和入库阶段分别维护活跃标记，超过 24 小时的崩溃残留会在下次创建会话时回收。
- **`color_family`（色系）是 `is_managed` 托管维度**，由 `derive_family` 规则从色号推导，禁人工编辑：`P+数字`=挑染 / `T`=渐变 / `TP`=双段 / `M+数字`=混色。注意 `#Pink` 不能按 P 前缀误判。
- `list_dimensions` 结果有 **60 秒 TTL 缓存**（`list_dimensions_cached`），共库改维度后线上实例自然过期，不必重启。
- `orientation`（画幅 landscape/portrait/square）在上传时自动算，不是标签维度里的人工值。

### 运维脚本（`backend/scripts/tag_taxonomy/`，backend 目录下执行）

| 脚本 | 用途 |
|------|------|
| `setup_dimensions.py` | 建新维度（建出来即 `is_visible=0`，不影响线上） |
| `export_mapping.py` | 导出新旧映射 Excel 给设计部确认 |
| `retag.py` | 存量重打标签，`--dry-run` / `--execute`；INSERT IGNORE 幂等 + 备份表 `ark_asset_tags_bak_taxv2` + 单选 priority 裁决 + orientation/色系派生 |
| `switch_taxonomy.py` | 切换日：新维度可见 + 必填生效 + 旧维度隐藏；`--rollback` 回退并存态 |
| `retire_old_dims.py` | 退役：备份 `*_bak_retire` 三表后按 FK 顺序删旧维度 |
| `gen_folder_skeleton.py` | **设计部日常用**：按当前标签库实时生成上传目录骨架（空文件夹 + 使用说明 README），文件夹名 = 规范标签值，folder_upload 路径匹配 100% 命中。新增标签值后重跑一次即可 |

- 这些是 **DML 脚本不是 Alembic 迁移**：开发/生产/云展会三实例共用一套库，走 Alembic 会被跑多次；DML 一次生效更合适（但脚本自身必须幂等）。
- 2026-07-22 退役已执行（亮哥指令跳过两周观察期）：删 39,556 关联行 / 412 值 / 4 维度，零素材失标。
- **2026-07-24 备份表已清理**：`ark_asset_tags_bak_taxv2`(51,833) / `ark_asset_tags_bak_retire`(39,556) / `ark_tag_values_bak_retire`(412) / `ark_tag_dimensions_bak_retire`(4) 四张表 DROP 前复查通过（11 维度 / 12,277 素材全部有标签 / 失标 0 / 孤儿关联行 0），DROP 后复查一致。回滚闭包已导出为可回灌 SQL：`backend/tmp/asset_taxonomy_backup_2026-07-24.sql`（2.07MB，含 CREATE TABLE + INSERT，`mysql commission_db < 该文件` 即可还原）——该目录已 gitignore，需要长期留存请另存到备份盘。
- 迁移过程产物（retag 日志、映射 Excel）落 `backend/tmp/`，已 gitignore，不要提交。

### MCP 素材工具

`list_asset_taxonomy()` 发现词表 → `search_assets(...)` 检索。自由字符串三路解析（规范值/英文别名/模糊）+ 产品族展开，结果侧走 `AssetPermission` 过滤，返回 24h 签名 URL。下载文件名由 `build_download_filename` 动态拼（产品_色号_内容_原名），物理文件名不动。接入说明见 `mcp-tracking-integration.md`。

## 订单发票 Excel/WPS 粘贴导入

- 发票 SKU 身份统一来自 `okki_product_skus`，通过 `product_id` 关联 `okki_products`；页面匹配、属性匹配、粘贴/截图导入、保存校验和通用产品解析使用相同来源，并保留停用过滤。`okki_inventory` 只表达仓库库存，不能用于判断 SKU 是否存在：已建 SKU 但没有库存记录的产品仍应可匹配（2026-09-17）。按 SKU 汇总未停用仓库行的 `real_count`，无记录或总量不大于 0 只提示确认交期，不阻止页面下单、Excel 导入或保存；不会把库存数量当 SKU 身份条件。

- 前端只负责解析剪贴板文本和交互，后端 `invoice/import_service.py` 必须重新校验并批量匹配；`POST /api/invoice/import/preview` 需要 `invoice:write`，且保持零写入。
- 标准输入为 Product / Length / Color / Weight / Quantity / Unit Price 六列，兼容历史模板别名和无表头标准顺序；空行忽略，单批最多 200 行，错误行号按复制区域的 Excel 行计数。明细粘贴与整单粘贴共用剪贴板解析，保留带引号单元格内的换行和制表符。
- 产品匹配使用 `Product` 首段 + 颜色 + 长度 + 克重的规范化组合键；库存单无唯一产品/SKU时阻断，生产单可由用户显式选择作为定制产品，禁止静默降级。
- Excel Unit Price 是本次成交价，预览和最终保存都不得被系统价覆盖；仅同币种展示客户价差，跨币种不换汇、不比较数值。
- `batch_fingerprint` 只存在当前前端编辑会话，用于阻止重复追加；预检与「加入当前发票」都不保存，最终仍走原发票保存、校验和 OKKI 推单链路。
- 「加入当前发票」落地前会移除新建单预置且完全未动的空明细行（`isBlankInvoiceLine`：动过任何字段含数量的行保留，配件行不参与判定，2026-07-30）——否则空行留在列表顶部且空字符串能过后端 schema 存进库。
- 粘贴导入仅处理头发产品，不自动识别或导入配件；配件必须在独立配件明细表里选择已配置的真实 OKKI SKU。

## 订单发票配件与分组金额（2026-07-15）

- 配件类型对外标识为 `Hair ExtensionsTools Fee`，录入属性仅 Name / Model / Color；标准价候选来自同步投影 `okki_products + okki_product_skus`，产品和 SKU 都必须启用。分类不读 `group_name`，因为真实配件 Hair Gripper 在 OKKI 也可能归到「假发产品」。
- 客户切换时，前端不复制调价规则；它按 product_id+sku_id 调后端配件价格列表重新解析，丢弃过期客户响应。发票选品和重解析固定传 `active_only=true`，由数据库侧关联过滤 product+sku 双启用状态；失效 SKU 不进入新增候选，当前失效行引导用户到「价格与产品配置 → 标准价格表」重新配置。价格配置页保持默认 `active_only=false`，继续显示历史配置。API 与发票成交价保留四位精度，配置列表仅将标准价格式化显示为两位。
- 金额口径：每行先按 `ROUND_HALF_UP(单价×数量, 2)` 得到原价，再加已规范为负数/0且量化两位的行折扣，形成行净额；头发金额/头发折扣/配件金额/配件折扣均由逐行已量化结果相加。`product_amount = Σ所有明细净额`；`total_amount = product_amount + Packaging + Shipping Fee + Handling Fee`。行折扣已进 total_price，不再重复扣减；兼容字段 `internal_discount` 仅保存头发折扣。录入与导出九项摘要统一为 Hair Price / Hair Discount / Accessory Amount / Accessory Discount / Packaging Quantity / Packaging / Shipping Fee / Handling Fee / Total。
- OKKI 推单时配件按真实 product_id+sku_id 逐 SKU 逐行推送，`cost_amount` 为含配件行折扣的净额，不合并到通用产品，也不把配件折扣再写入 cost_list。
- Excel/HTML/PDF 导出将头发与配件分成两个明细区，配件区同时保留标准价、客户价和实际成交价以便审计，汇总顺序与录入页一致。Excel 对 `= + - @` 起始的外部文本加文本前缀，防止公式注入。导出 PDF 启动前需通过字体预检，当前使用项目既有中文字体回退链，禁止静默丢失中文字形。
- 设计与验收基线：`docs/superpowers/specs/2026-07-14-invoice-quick-paste-import-design.md`；核心回归测试：`backend/tests/test_invoice_paste_import.py`、`frontend/tests/invoicePasteImport.test.mjs`。

## 外部站点订单发票接入（integration，2026-08-26）

- 领域入口为 `backend/app/integration/`。每个 Codex 站点使用一个 Integration App；Token 只允许站点服务端持有，数据库仅存 SHA-256 和末六位。每次调用同时校验 App 有效期/吊销状态、绑定用户状态、App scope 与用户当前 `invoice:write`；管理端要求 `integration:admin`，页面入口为「系统管理 → 站点接入凭证」。
- 客户解析只接受已有 OKKI 客户的确定性精确结果；产品解析只接受唯一且启用的目录产品/SKU。命中后，公司名与产品描述使用方舟 canonical 快照；不会模糊猜测、返回候选或自动建主数据。
- `/api/integrations/v1` 的 JSON 契约严格拒绝未知字段；金额必须用十进制字符串。明细成交价与费用是输入，行金额、`product_amount`、`total_amount` 由服务端按发票域规则重算，可选 `declared_totals` 仅用于差异拦截，不能覆盖计算结果。
- 幂等范围是 `(Integration App, external_order_id)`。规范化请求计算 SHA-256；首次创建为 201，相同内容重放原结果为 200，已创建后同订单号改内容为 409，`rejected` 请求可修正后沿用同一订单号重试。网络结果不确定时必须先按原 external_order_id 查询，禁止生成替代订单号。
- 创建复用发票 service，但只有 integration service 能开启 `external_api` 来源保护；落库为 `source_type=external_api`、`source_order_id=ingest public_id`、`sync_status=not_synced`。创建路径不调用 OKKI，也不授予 App `invoice:sync`；后续如需推送，仍由方舟现有人工权限和流程负责。
- 管理页与开发者材料：`frontend/src/views/system/IntegrationAppManagement.vue`；对外契约、TypeScript helper、Codex 改造任务书分别在 `docs/integrations/invoice-api.md`、`docs/integrations/ark-invoice-client.ts`、`docs/integrations/codex-site-prompt.md`。Excel 仍只作为人工下载，不作为系统间输入。

## OKKI 开放平台对接（订单发票推单，2026-07-10 鉴权打通）

### 鉴权与域名
- **`https://api-sandbox.xiaoman.cn` 就是正式域名**——名字带 sandbox 但官方文档（open.xiaoman.cn/doc-338269）确认为唯一正式地址，**OKKI 没有沙箱环境，联调推单会产生真实订单**
- 鉴权走 **client_credentials**（`POST /v1/oauth2/access_token`，JSON body：grant_type/client_id/client_secret/scope）：不需要 OKKI 账号密码、无 refresh_token；文档称此模式不返回 expires_in，**实测返回 28799（≈8h）**，代码两头兜住（缺省按 8h）
- 凭证：`backend/.env` 的 `OKKI_CLIENT_ID` / `OKKI_CLIENT_SECRET`（来源：OKKI 企业管理 → 外部对接 → API对接）；scope 半角空格分隔，当前为 `invoices company`（invoices=订单推送；company=客户查重/详情，2026-09-03 客户手动同步引入——OKKI 后台需给应用开通「客户」模块权限，否则 401/access_denied，自愈重试后仍拒绝先查这里）
- HTTP 边界 `app/invoice/okki_client.py`：token 缓存在 `ark_xiaoman_settings`（5 分钟过期缓冲自动续期）；**所有 OKKI 调用必须走 ensure→调用→401 强刷重试一次 的模式**（token 可能被服务端提前吊销，见文件头注释）

### 推单人员字段口径（api-3478252 官方文档核实）
- `user_id`=操作人（校验订单编辑权限，无权限报 404；不传默认取 token 授权账号）；`handler`=处理人（不传默认=user_id）；`create_user`=创建人；`users[]`=业绩归属（user_id+rate，可分单）——**全部传小满内部用户 ID**
- 方舟侧映射链：`invoice.sales_user_id`(ark_users.id) → `ark_external_bindings`(provider='okki') → 小满 user_id；OKKI 用户镜像=`lsordertest.user_basic`（只读，ORM 在 app/models/business.py）
- 绑定入口：系统管理 → 外部账号绑定 →「同步 OKKI 用户」生成候选（已绑定跳过 / ignored 不复活 / 解绑后候选自动复位 pending）
- 企业订单状态是专属 ID（来自 `/v1/invoices/order/orderEnums` 的 order_status_list）：草稿 13972831654 / 已完成 13972831656 / 内贸-退货 5642697247486（2026-07-10 实测）

### 企业必填字段（2026-07-13 首推真单被拒后接线；字段定义来自 GET /v1/invoices/order/fields——**复数**，单数路径 404）
- **业绩归属部门 departments**：挂业务员用户设置（ark_users.okki_department_id，用户管理页「OKKI部门」下拉），推单传 `[{department_id, rate:100}]`，未设置 fail-fast。选项无官方 API（多候选路径实测 404），从业务库 okki_orders.departments 实时聚合；**department_id=0（我的企业）是合法值，禁止 falsy 判断**（前后端都栽过）
- **4 个自定义字段**（payload 顶层 key=字段 ID 字符串，值=选项文本）：订单类型 691123983470（规格品/定制品，order_type 自动映射零人工）、是否新成交 22595163468、是否包邮 20528077262544、是否首返 20528142733548（均是/否）
- 三标记存发票（okki_* 三列），录单页「小满标记」开关智能默认：新成交=客户在 okki_orders 无历史订单（contact-defaults 返回 has_xiaoman_orders 预判；兜底查询排除本单已推订单防自指翻转）、包邮=运费为 0（watch 联动，碰过开关不再自动改）、首返=客户恰好一张有效历史订单（已结束/已结清，排除个人单；contact-defaults 返回 first_return_default；截图导入传 exclude_order_id 排除本单，服务端兜底对本单已推单/截图来源单同口径排除；碰过开关不再自动改）；NULL 推单时服务端同口径兜底
- 新建订单选客户时，`contact-defaults.remark` 复用该客户最近一张方舟订单发票的备注（created_at DESC、id DESC）；独立于“最近一张带联系信息”查询，最新备注为空/NULL 或无历史则留空，不回退旧备注。新旧下单抽屉共用编辑器；切客户立即清空旧备注，过期响应及请求期间手动修改/清空不覆盖当前输入，同公司仅切联系人不重填，编辑既有单不替换本单备注。保存沿用当前表单 remark，无额外库表或推单动作。

### 推单字段映射（2026-07-13 落地，`xiaoman_service.build_push_payload`）
- **订单层**：name=发票号+客户名；account_date=invoice_date；company_id=customer_id（customer_info 投影即 OKKI 数字 ID，非数字前置拦截）；status=设置页选定的企业枚举 code；create_user/handler/users[rate=100]=业务员绑定的 OKKI user_id（**未绑定 fail-fast 不推**）；**不传 user_id**（避开操作人权限 404）；**订单级金额一律不传**（OKKI 按 product_list+cost_list 自算，避开汇率×100 口径）；payment_term 并入 remark；联系人字段 v1 不传
- **明细层**：stock 行=真实 product_id+sku_id；custom 未回填的非标行**全部合并成一条通用产品明细**（数量恒 1，单价=总价=非标合计，product_name=「非标合计N项: 名称×数量; ...」240 字符截断，亮哥 2026-07-13 指令）；custom 已回填=真实 ID 转正逐行推（不参与合并）；cost_amount=含行级 Discount 后的行小计**必传**（OKKI 不自动算，不传当 0）；行级折扣不再重复进入 cost_list，Packaging/Shipping Fee 用 percent_type=0（加绝对值）；Handling Fee 只在方舟记录，不推送 OKKI
- **合并行 uid 所有权规则**（防两行同 uid 被 OKKI 互相覆盖）：合并推送成功后 uid 写到每个成员上（共享）；成员回填转正后**放弃共享 uid 按新行推**，合并行优先锚定；uid 独占才允许独立行携带；无人认领的 uid（合并取代/全员转正）统一发 remove:1 收掉；payload 内出现重复 uid 直接前置拦截
- **幂等编辑闭环**：已存 xiaoman_order_id → 带 order_id 编辑推送；明细 unique_id 跨编辑传承（前端回传行 id，`_replace_items` 按 id 承接——多条 custom 行共用通用产品 ID，无 unique_id 会被 OKKI 按 product+sku 去重塌行）；本地删掉的已推行进 `ark_invoices.xiaoman_removed_lines` 快照，下次推单发 remove:1，成功后清空；编辑已同步发票**保留** xiaoman_order_id（清掉会重推出重复订单）
- 推单前自动跑 `reconcile_custom_products` 对账回填（失败不阻断，custom 行走通用产品兜底）；每次推送落 `ark_invoice_sync_logs`（请求摘要无凭证，可直接查 OKKI 响应原文）

### 客户手动同步 overlay（2026-09-03，`customer_sync_service`）
- 问题：发票录入客户搜索读 `lsordertest.customer_info` 只读镜像（外部同步管道维护），OKKI 新客户/负责人变更有延迟，私海过滤下查不到
- 入口：录入抽屉客户选择框下「搜索不到客户？点击这里同步最新客户信息」→ 弹框输入公司名 → `POST /api/invoice/customers/sync-from-okki`
- 链路：`GET /v1/company/query`（search_field=name 模糊查重，归一化精确命中优先，多候选报错让用户补全）→ `GET /v1/company/info`（详情含 owner 跟进人列表）→ upsert `ark_invoice_customer_overlays`（方舟自有表，**不写 lsordertest 只读红线**；`source_update_time` 记 OKKI 侧 update_time）
- 搜索合并（`product_service.search_customers`）：镜像没有的客户直接补入；两源都有时镜像 `update_time >= overlay.source_update_time` 才让位回镜像（已追上），否则 overlay 为准；overlay 胜出时私海归属按 overlay 重判（修 owner 过期）。**比新旧必须对全部 overlay 客户查镜像 update_time，不能用私海过滤后的结果集交集**（owner 过期的镜像行已被 SQL 滤掉，交集为空会误判 overlay 最新）；两侧时间戳先解析成 datetime 再比（兼容 `YYYY-MM-DD HH:MM:SS`/ISO/epoch），任一侧不可解析时以 overlay 为准并打 warning 日志
- 并发/幂等：同一 company_id 并发同步走 savepoint 兜底 PK 冲突回退更新（不抛 500）；OKKI 响应字段形状 isinstance 设防（owner/trail_status/country_region 漂移不崩）
- 选用语义：同步成功只保证客户进候选，前端「选用该客户」仍走当前私海筛选重新搜索——同步不改变 OKKI 归属，归属他人时明确提示不可选用

### 数据范围权限（2026-07-13，invoice:read_all）
- 2026-08-12 代创建后，`sales_user_id` 是客户私海、业务可见性和 OKKI 业绩归属，`created_by` 只记录实际录入人。普通用户可读取本人名下及当前有效授权业务员名下的全部订单，不受 `created_by` 或来源限制，包含门户来源。授权撤销或被授权业务员停用后，不再开放其名下订单。有效代办人持有发票编辑或同步权限时，可以跟进该业务员由客户门户生成的小满订单，包括修改已同步订单后再次同步。操作审计记录实际代办人，订单归属和小满业绩仍记原业务员。其他来源、独立回款、出库、退款和删除沿用原操作范围。
- 门户现货订单若由代办人首次推送，业务员接手时可点击同步，或修改后保存并同步。系统核实首次推单确属代办、小满订单一致且没有关联出库后，才补建自动出库任务。没有首次代办凭据的历史订单不自动补建。已经核实存在出库单的订单，后续查不到原单时仍按删除核对流程处理。
- `invoice:read_all`（kind=data，067 迁移，仅授 admin 角色）或 super_admin 放开全部。**码名叫 read_all 但语义是全量数据范围**——持码者配合 write/sync 也能改/推他人发票。

### 订单代创建（2026-08-12）
- 管理入口：系统管理 → 用户管理 → 编辑用户 → “可代创建订单的业务员”；关系表 `ark_invoice_delegate_grants`，本人天然可为自己建单，不写自授权。
- B 新建时先选 A/C/D，私海查询以所选业务员 OKKI 绑定过滤；切换归属会清空客户、联系人和价格上下文。业务员姓名/电话/邮箱只读且由后端按 `sales_user_id` 生成，禁止文本假归属。
- 保存为 `created_by=B`、`sales_user_id=A/C/D`；OKKI `create_user`、handler、users 和 departments 沿用 sales_user_id 映射，B只进入本地创建/同步操作审计。

### 订单时间口径（2026-08-12）
- 108 迁移起，`ark_invoices`、`ark_invoice_items` 与 `ark_invoice_sync_logs` 的业务时间直接以北京时间写入数据库；迁移将既有 UTC 历史值统一加 8 小时，并在三张 `*_time_backup_108` 表保留迁移前原值以便核对/回滚。
- 迁移必须在订单写入服务停止后执行，随后立即部署使用 `beijing_now()` 的后端；禁止旧后端在迁移后继续以 `utcnow()` 写入，否则会形成新旧混合时区。
- 前端使用固定 `Asia/Shanghai` 时区格式化，不依赖访问电脑的本地时区，统一显示 `YYYY-MM-DD HH:mm`。
- **存量 4 张发票 created_by=NULL**（历史 `_user_id` bug 所致），系统内无归属编辑入口，只有全量范围可见；需人工 SQL 定归属或按测试数据清理
- **`_user_id` bug 修复后的语义**：本人创建时 `sales_user_id`=本人；代创建时必须显式选择已授权业务员。两种路径都由后端按结构化用户 ID 固化归属，避免文本字段导致业绩静默错人。

### 已踩过的坑
- **页面不要自己 catch 弹错**：axios 拦截器已统一弹出 FastAPI 的 detail，页面 save() 再 catch `err.response.data.message`（undefined）会追加一条英文噪音 toast——OkkiSyncSettings 首版实case
- okki_products / okki_product_skus / user_basic 均为外部同步作业维护的**只读镜像**，OKKI 侧新建品/新账号有同步延迟，解析不到先等镜像
- 手动覆盖 token 时表单里的过期时间是旧 token 残值不可信，服务端一律按"刚签发 8h"重算
## 客户售后管理（aftersales）

- 领域入口：`backend/app/aftersales/`，前端入口：`frontend/src/views/aftersales/`。业务库客户、订单和产品只读查询，售后库保存不可变快照。
- SOP 先解析、确认问题映射与条款数量后才能启用；售后单固定引用分析当时的 SOP 版本与条款快照。
- AI 统一走 `app.ai.service.chat` 的 `aftersales_solution_advice` preset，并按完整 JSON Schema 校验和纠错重试。客户回复必须生成英文版；涉及赔偿时必须包含“需最终审批”语义，最终审核通过后才开放复制。
- AI 分析超过 15 分钟仍处于 `ai_analyzing` 会由每分钟任务恢复为 `ai_failed`，交还创建人重试；人工降级方案必须写明 SOP 条款或“无适用条款”。修改 AI 判责必须填写覆盖原因，服务端强制校验。
- 证据不足不能直接提交，可申请直属主管豁免；删除证据会重新计算完整度并使既有豁免失效。
- 无赔偿：直属主管终审；有赔偿：直属主管初审后销售总监终审。审批人提交时快照，管理员转交与 super_admin 代理审核都必须记录原因。
- 通知采用 outbox，由每分钟任务补发 pending/failed 项，最多 3 次指数退避；缺少钉钉绑定不得回滚业务事务。
- 重新打开已关闭/拒绝单据时，上一轮执行结果保存在 `reopened` 审计事件，本轮执行与客户反馈字段清空。

## PM 项目资料协作站（pm，2026-07-17）

设计稿 `docs/requirements/2026-07-17-pm-material-hub.md`。后端 `app/pm/` 领域模块 + 独立前端 `frontend-pm/`（自研设计系统：纸面/墨色/朱砂，tokens.css 与方舟零共享）。

**架构要点**
- 鉴权不接平台 RBAC：`POST /api/pm/entry` 白名单换 HMAC token（payload=username+exp+epoch，PM_TOKEN_SECRET 留空回退 JWT_SECRET_KEY；PM_TOKEN_EPOCH +1 全员重签）；`require_pm_member` 每请求验签 + 回查 `ark_pm_members.is_active`（移除立即生效）。entry 统一失败提示防枚举 + 内存滑动窗口失败限速双维度（5 次/分/用户名 + 20 次/分/真实 IP，2026-07-18 起）：IP 经 `client_ip()` 取云 Nginx 覆盖式写入的 X-Real-IP（不可伪造，pm.leshine.conf 已核实），XFF 只信末位，本地直连落 client.host；IP 阈值放宽因办公室全员共享一个出口 IP。
- check_conventions 登记方式：`require_pm_member` 加进脚本的 AUTH_PATTERNS（不把 router 文件加白名单，漏写依赖仍查得出）；`/entry` 走 AUTH_EXEMPT_ROUTES；签名文件端点靠端点内 `_verify_pm_signature` 匹配 `_verify_\w+` 过机检。
- 文件存储红线：`REPO_ROOT/backend/data/pm/{material_id}/{uuid}{ext}`，绝不放 uploads/（StaticFiles 无鉴权公开 + 主站存储型 XSS 风险）；`.gitignore` 已排除 `backend/data/`；备份 backup-uploads.bat 已纳入。下载/预览走 300s 签名 URL（sign=HMAC(version_id+expires)），软删即 404，HTML 强制 attachment，MD 由前端取原文 sanitize 渲染（marked + DOMPurify）。
- 版本口径：版本号只增不复用（max 含已删 +1）；当前版本=未删除最大版本号；AI 差异「上一版」同口径。唯一约束 `(material_id, version_no)` + IntegrityError 重试 3 次（重试 helper `_next_version_no` 便于测试注入）。资料名项目内唯一，软删改名 `name#del{id}` 让位。
- AI 差异管线：本地先算精确 diff（文本 difflib / xlsx openpyxl data_only 全 sheet 单元格级 / docx python-docx 含表格 / pdf pypdf 抽出为空=扫描件落 not_applicable），diff 截断 12k 字符再喂 `pm_diff` preset（启动时 bootstrap 幂等创建，复用 seed_ai._auto_create_preset）；BackgroundTask 内自建 SessionLocal（红线 4 线程池许可场景）；失败标 failed 可手动重试，不影响版本保存；启动看门狗回收 pending>600s。
- 时间戳统一北京时间 `bj_now()`（同生产报工口径）。
- 在线编辑（Phase 2 §6.1，2026-07-18）：`POST /materials/{id}/versions/text` 复用 `upload_version` 整条通道（`save_text_version` 仅做 ext 白名单 `.md/.markdown/.txt` + 空内容拦截 + utf-8 编码），文件名承接基准版本 original_name（下载名/可编辑性由扩展名派生，编辑链不变）；审计 action=`edit_version` 带 `based_on`，activity 的 diff_hint 过滤器须同时收 upload_version/edit_version（两处）。前端 `MdEditor.vue` 全屏分屏（z-index 830：压抽屉 800、让确认弹窗 850），保存前重取 material 对比打开时的头版本号，变了先弹「有更新的版本」确认再存（后端不拒绝，版本号唯一约束兜底）；脏内容关闭需确认，Ctrl+S 保存、Tab 缩进两格。
- 迁移编号冲突（已解决并落地）：合并时发现共享库被 codex 的 `073_invoice_accessory_products`/`074_invoice_price_kind_key`/`075_training_digest`（后者当时未提交进任何分支）占头。处理：三份迁移文件收编上 main（内容逐字不动），本模块迁移顺延为 `076_pm_hub`（down_revision=075_training_digest），DB 已升级到 076。**启示：建迁移先查 `git log --all` + DB alembic_version，codex 合并其分支时 075 与 main 内容一致可干净落并**
- 版本评论（Phase 2，2026-07-19，零迁移——076 建表时预留）：评论挂**具体版本**（首版误做资料级被纠偏返工，教训：协作类功能先确认锚定粒度）。`POST /versions/{id}/comments`（已删版本/已删资料 404）+ `GET /materials/{id}/comments`（一次取全，前端按 version_no 分组进版本卡）+ `DELETE /comments/{id}`（**仅作者**，403 其他人——与站内信任制人人可删刻意不同）。规则：单层回复、回复「回复」自动拍平挂顶层；回复继承线程顶层的 version_id 不随发布入口漂移（继承目标版本已删则 400 封侧门）；软删顶层有活回复时以占位返回（body=null+is_deleted）且可续贴；`comment_count`（资料列表/详情）过滤 NULL version_id 与前端可见性同口径。审计 create/delete 对称带 `vN` 锚点，activity object_type=comment。前端 `VersionComments.vue` 自包含（展开态/发布/回复/删除/加载失败重试），评论数据在 useMaterialDetail 一次拉取分组下发；正文一律 `{{ }}` 插值渲染防 XSS。两轮对抗性审查教训：**重写组件时先盘点旧组件承载的历史修复**（加载失败态修了又丢了一次）。

- 内网入口（2026-07-21）：主后端 `/pm/` 子路径托管 `frontend-pm/dist-lan`（deploy.bat 双构建之二，`--base=/pm/`），内网 `http://192.168.101.193:8001/pm/` 直连上传绕开 frp 隧道；路由注册在主站 catch-all 之前（`_mount_pm_lan_entry`），resolve+is_relative_to 防穿越，深链 fallback index.html。前端唯一改动 `createWebHistory(import.meta.env.BASE_URL)`（云端 base='/' 行为不变）。内外网 localStorage 隔离，各自过一次门牌属预期。

**本地预览（无需 MySQL/.env）**
`python backend/scripts/pm_dev_server.py --port 8003`：SQLite 文件库 + 演示数据 + 托管 `frontend-pm/dist`；`/dev-enter?u=<username>` 开发专用免门牌写 localStorage 直进。前端开发：`cd frontend-pm && npm run dev`（:3100，代理 /api → PM_API_TARGET 或 localhost:8001）。

## 内贸订单管理（domestic，2026-07-27）

2026-09-07 下单/渠道/来源：客户订单号选填，空值规范化为 `''`，保证省略与 null 的请求幂等一致；非法类型交由 Pydantic 拒绝。新建页根据客户结算方式默认充值扣账/现金结账，搜索候选刷新不覆盖手动选择。列表来源取客户当前档案并在分页前筛选。渠道字典种子与一次性数据转换脚本统一为 recharge/cash；转换只改渠道字段并保留旧字典供审计，不触发扣款或改客户属性。

2026-09-07 订单体验更新：业务领货单 Excel 展示客户编码（2026-09-09 起同时显示客户名称并导出正常/无价格双表），产品规格合并一列，为原价/减免额/优惠后商品单价/手工费/小计和参考图留出 A4 空间；数量后增加空白出库数量。私有图由 `export_image_service` 读取并嵌入对应单元格，缺图显式提示，多行文字与图片分区、全文续表。`balance_service.order_balance_snapshot` 从订单自己的最新结算流水取真实前后余额，草稿/调整/缺流水明确标注；没有新增表或迁移。

新建页在 KeepAlive 内保存成功即重置；报价按行指纹独立失效，新增空行或复制不覆盖已有手工价。`DomesticOrderEditDialog` 提供创建人的订单头和明细独立编辑，变化字段由 `domesticOrderEditing` 构造；正式单数量/价格修改显示差额确认，沿用后端状态、报工数量与余额约束。成交单价包含手工费，优惠额计算先减手工费，生产单编辑不发送销售字段。

**与外贸的关系**：`app/domestic/` 是与「生产订单（app/stock）+ 生产报工（app/production）」**平行的一套**，订单/产品/客户/进度全部独立建表。不复用 `order_product_process_progress` 的原因：那张表 FK 硬绑 `ark_production_order_items` 且是整行 0/1 流转，没有数量字段；内贸要拆批必须改结构，动老表要牵动报工/看板/小程序/打印/重置工艺 5 处。共用的只有 `process` / `process_route` / `process_route_step` / `user_process_binding`。

**订单大类（140）**：业务订单 `business/DO` 与内部备货 `production/DP` 使用独立入口和编号。生产单自142起可选关联客户，无销售维度、发型要求或报价；头套省去发型系列，发片仍选工艺/尺寸与发长。`order_kind_service.py` 统一归一化生产输入、固定路线选择和 options 输出；不能经改价、改单、追加、草稿提交重新引入销售账务。生产单入库完成后状态为已完工，无发货登记。

**六种明细路线**：按生产/业务普单/业务特单 × 头套/发片匹配。生产路线为“确认下单～入库”，普单为“毛坯出库～发货完成”，特单为原始完整路线。140 克隆四条独立路线并保留条件/可选规则；已有报工快照不重建。产品档案映射只服务档案，同一发片 SKU 可同时出现在三种路线快照中。业务单保存后不能改类别，避免普单与特单的工序定义错配。

**数量口径（唯一定义在 `progress_service.py`）**：`可报数量(第N道) = completed_qty(第N-1道) − completed_qty(第N道)`，首道上游 = `order_qty`。不存冗余「待做数量」字段。拆批 = 报工时填个更小的数，剩余量停在上一道，之后扫**同一张卡**继续报。

**二维码前缀**：内贸 `ARK-D:`，外贸 `ARK-P:`，共用 `QR_SIGN_SECRET` 签名。小程序两侧互扫会自动分流到对方模块。

**扫码完成提示（2026-10-20）**：工人已完成本人负责工序、但后续其他人的工序未完成时，不能把零可报数量统一解释为“上一道还没完成”。`scan_item` 按本人绑定工序的有效 `passed_qty` 区分 `OWN_STEPS_DONE` / `NOTHING_REPORTABLE`；`scan_unit` 按码指向单件的有效通行事实判断，不能用整行数量推断单件已完成，也不能把预先生成但尚未激活的分流跳过算完成。小程序完成提示关闭后沿用原单件历史查询，读取不提交报工。

**属性值域**走 `sys_dict` 的 `domestic_*` type（081 种初值），内贸主管在「数据字典」页自助增删；**产品类型（头套/发片）与普货/特单不进字典**——它们驱动条件渲染和映射结构，加值必须改代码。

**已踩坑（详见 .wolf/cerebrum.md 2026-07-27 条目）**：
- MySQL 默认 RR 下普通 SELECT 读事务开头的快照，跨行的守恒校验必须 `with_for_update()`；裸 SQL 写 `FOR UPDATE` 会让 SQLite 测试库语法错误，一律走 ORM 的 `with_for_update()`。
- 报工端点必须带 `request_id` 幂等键（弱网重试会重复计数，**拆批场景才是暴露面**——整批时余量校验会挡住）。
- `db.rollback()` 不能用在下单链路中段的 find-or-create，会连订单和客户一起回滚；用 `db.begin_nested()`。
- 二维码不含时效也不含订单状态，软删/终止订单必须在 scan 和 submit 两处都挡。
- 进度行是报工流水的 FK 父（CASCADE），重建会连已撤销流水一起删；`attach_route` 的守卫看「有没有流水」而不是「数量是不是 0」。
- 代报工必须传 `on_behalf_user_id`，否则件数记到操作电脑的人头上，计件工资算错人。

**上线后的人工配置**（漏了单能下但开不了工）：角色管理页分配 `domestic:read/write/admin` → 核验两条原始路线及 140 创建的四条分段路线均启用 → 给内贸工人绑工序。产品档案仍可维护工艺映射，新订单明细按六种固定路线选择。

**产品进度小程序码（2026-07-28；明细级，与流转卡同粒度）**：主站订单详情抽屉明细动作区「进度码」按钮 → `GET /api/domestic/items/{id}/wxacode` 生成微信小程序码（`wxacode.getUnlimited`，scene=`i:<item_id>:<hmac16>`，永久有效），弹窗可下载图片或打印 30×20mm 标签（左 LOGO 右码，与流转卡二维码标签同版式）。微信扫一扫拉起小程序落到**免登录**页 `pages/domestic/track/track`（调 `GET /api/mini/domestic/track?scene=`），自 2026-09-15 起仅返回签名对应明细（图片访问同粒度），显示明细顾客、属性备注及配置为公开的工序完成情况；不公开件数、金额和工艺路线，未配路线时不显示提示。顾客名在明细上方，其下显示选填的顾客下单日期（年月日）；属性备注字号 32rpx。要点：
- 免登录的唯一授权凭证是 scene 的 16 hex HMAC 签名（免登录口子 8 hex 不够，64-bit 才谈得上防在线遍历），域 `ARK-DT:<item_id>` 与流转卡 `ARK-D:<item_id>` 隔离——同一个 item_id 两个域，流转卡贴在车间人尽可见且只截 8 hex，共用域会泄露签名前半。track 页无搜索/扫码入口防遍历；软删单 404。**track 端点按 `order_service.track_public_view` 白名单裁剪**：2026-09-15 调整为仅当前明细的顾客、属性、发型、颜色、要求、备注（含参考图）及配置为公开的工序完成情况；金额、数量、路线与内部状态不下发。
- **`QR_SIGN_SECRET` 停在仓库默认值时，出码端点和 track 端点都 503 拒绝服务**——默认值进了 git，人人可离线伪造签名，整个免登录授权模型就没了。部署前必须在 `.env` 配随机值。
- **密钥轮换过渡（2026-07-30）**：这把密钥同时签外贸 ARK-P 打印卡——2026-07-30 生产换钥后全部已印卡（外贸+内贸）验签失效。补了 `QR_SIGN_SECRET_LEGACY` 兜底：登录后的报工扫码（外贸 `production/report_service.qr_sign_matches`、内贸 `domestic/report_service.qr_sign_matches`）当前密钥验不过时用旧密钥再试；**免登录进度码 `verify_track_scene` 永远只认当前密钥**（有测试钉死）。在制订单消化完后删掉该配置关闭兜底。
- `app/mini/wx_client.py`：access_token 走 **stable_token**（幂等不顶号），内存缓存提前 300s 刷新；**该接口要求服务器出口 IP 在微信公众平台 IP 白名单**（jscode2session 不要求，登录正常≠这里能通，报 40164 就是白名单）。
- `WX_MINI_ENV_VERSION`（默认 release）：正式版发布前设 trial（体验版码只有体验成员能扫开，**客户扫不开**）；release 时 check_path=True，页面未发布直接报 41030 拒绝出码，不发坏码。
- 小程序 `app.js` onLaunch 对 track 冷启动路径豁免登录跳转（`wx.getLaunchOptionsSync().path`），否则客户被踢去登录页。
- **上线前提**：发布包含 track 页的小程序**正式版** + 微信平台配好 IP 白名单，两者缺一功能不可用（主站会报 502 提示原因）。

## 采购节订单明细（festival_order，2026-08-12）

页面位于「订单管理 → 采购节数据明细」，只读 `lsordertest.okki_orders`，不建立第二份采购节数据。三类固定窗口与大屏一致：新签为 2026-08-01 至 2026-08-31，首返/复购为 2026-08-01 至 2026-09-30；订单、客户、人员关联均使用 `company_id` / `user_id`，不按名称匹配。新签同一业务员的同一客户只计一次最高来源积分，并把积分展示在最早订单，其余订单保留但标记“同客户已计分”；首返卡按客户去重，复购金额沿用 2025 年以来存在新签记录的客户池规则。

权限分两层：`festival_order:read` 控页面与接口，`festival_order:read_all`（kind=data）放开全公司和有效参赛业务员下钻。普通业务员的数据范围由 active OKKI 外部账号绑定在后端强制确定，前端传 `user_id` 不生效；未绑定时返回配置路径，不伪装成空数据。后端重启完成权限 seed 后，需要在角色管理中为业务角色授予 `festival_order:read`，管理员按需再授 `festival_order:read_all`。

## 设计部 AI 生图工作台（design_image，2026-08-05）

**多模型选择（2026-11-09 更新）**：工具栏目录按 AI 接入管理的已登记生图预设动态生成，不再固定型号或供应商域名。浏览器提交 `/config.models[].id`（预设名）；实际型号、Provider、参数和价格由后台读取并快照。预设控制显示名称、API 风格、尺寸/质量选项及参考图上限。新确认消息绑定原预设，重试使用该预设当前配置；配置指纹防止执行中无声切换。既有 Grok 的三图上限与宽高比映射作为旧配置缺省值保留，可在后台覆盖；chat-style 图片模型把尺寸/质量写入提示词软约束。配置项与新型号接入方式见本文末「AI 接入管理动态配置」。

**上下文口径**：会话记录用于展示、恢复和追溯，不等于把完整历史重新喂给模型。每轮只发送显式 `base_asset_id`、最多 4 张本轮参考图和当前 prompt；生成结果用 `source_asset_id` 形成版本链。因此连续编辑的成本主要取决于本轮输入图片与输出质量，不会因聊天轮数自动线性累加全部历史图片。

**会话命名**：首轮 turn 自动用首条消息命名会话——仅当标题仍是默认名 `新对话` 且会话尚无消息（显式起过名的不覆盖）；压平换行/连续空白后截断 30 字。隐式建会话（不带 session_id 的 turn）同样走这个派生。前端在 submit 响应里同步 `currentSession.title`，页头与侧栏即时更新，无需刷新。

**并发口径**：放开的是同时在途数，不是总量——每日额度规则不变；同一用户最多 `DESIGN_IMAGE_MAX_ACTIVE_PER_USER`（默认 2）个进行中任务，**同一会话仍只允许 1 个**（保住会话内单活跃卡片的交互模型）。create_turn 与 retry 共用 `_enforce_capacity`（先额度、再用户在途数、最后会话级检查）。`GET /jobs/active` 返回全部进行中任务列表；前端单循环轮询该列表，从列表消失的任务补拉一次终态驱动结果卡片与额度刷新。发送闸只看当前会话的进行中任务，别的会话在生成不阻塞新会话。

**提示词库**：`ark_design_image_prompt_templates` 预置完整模板，`content` 内 `{key}` 为参数占位，`options` JSON 定义参数槽（key/label/choices）；前端选择类型→模板→参数取值后本地拼装（`composePrompt`），填入输入框可再编辑。迁移 115 将历史大类“包装效果图”改为“LOGO生成包装效果图”，并增加“刀版图生成包装效果图 / 通用刀版包装效果图”，提供包装材质、表面工艺与展示方式参数。刀版附件支持 JPEG/PNG/WebP、SVG 和单页 PDF；PDFium/resvg 在受并发、20 秒超时和生产 Windows/Linux 768MiB 进程内存上限保护的 spawn 子进程中，将文档渲染为最大边 2048px 的白底 PNG，再沿用既有私有图片存储、缩略图和模型 edit 链路，原始 PDF/SVG 不落库也不直传模型。SVG 拒绝脚本、XML 实体、DOCTYPE、外部资源、超过 2 万元素或内嵌图片预算的文件，PDF 拒绝多页和加密/损坏文件；转换设施故障以 503 返回。读取要 `design_image:read`，管理与 `POST /prompt-templates/seed` 种子导入要 `design_image:admin`；种子按 name 幂等，不覆盖人工修改。管理界面在提示词库对话框内（admin 可见「管理模板」按钮）：新增/编辑（含参数槽编辑器，前端校验与后端 schema 同口径：占位必须有参数槽、key 唯一小写、取值非空）、停用/启用；`GET /prompt-templates?include_inactive=true` 仅 admin，用于查看和恢复已停用模板。**颜色类参数槽**（key 或显示名含 color/色）在选择项后带「潘通色卡」入口：`GET /pantone-colors` 只返回色彩模块 `ark_pantone_reference` 的 Solid Coated collection（V5 3219 条，前端缓存一次拉取、面板内过滤、上限渲染 240 条防爆）；选中色卡后该参数的取值即其 HEX 码（替代选项文本），点普通选项则替换回来。Solid Coated 数据来自非官方 2024 V5 色库，仓库内按上游 commit + SHA-256 固定版本；Lab 以 Photoshop D50 解释并经 Bradford 色适应转 sRGB，HEX 仅用于屏幕近似预览，不作为印刷打样依据。

**参考图库（公/私库）**：`ark_design_image_library_assets` 的 `scope` 决定可见性——`public` 公库全员可读可用（上传/删除仅 admin），`private` 私库仅创建者本人可见可用（业务员为自己的客户备的私图）；他人私库的读取/复制/删除与随机不存在 ID 同为 404，不泄露存在性。选用时 `POST /library-assets/{id}/clone` 把原图复制为会话内 draft `DesignImageAsset`，作为 `base_asset_id` 走现有生成链路，不另开通道。**基准图允许 draft**：克隆产物即 draft，`create_turn` 对 base 用 `allow_draft=True` 校验并在本轮使用后转正为 attached（message_id 关联本轮消息、清 expires_at），语义与草稿参考图一致；过期草稿基准图仍按 404 拒绝。

**额度与幂等**：`request_id` 在用户范围唯一。事务先查幂等、锁 active 用户行，再用 locking/current read 检查当天 accepted 数和 queued/running 数；已有同 key 返回原 job。每日 20 是默认 Settings，不是硬编码产品承诺；失败和 retry 新 job 均占额度，因为 Provider 是否计费不能从业务终态推断。

**文件边界**：上传仅 JPEG/PNG/WebP，magic 与 MIME 必须一致；有效上限是硬上限 20 MiB 与配置值的较小者，像素上限同理不超过 60MP，最长边归一化到 2048，缩略图最长边 320；EXIF 方向归一化后清除元数据。文件按 `<owner>/<kind>/<uuid>.<ext>` 私有相对路径原子写入。代码阻止绝对路径、穿越、symlink/junction/reparse point，但仍依赖部署 ACL：存储根及父目录只能由服务账号写入。

**Provider URL 防线**：输出优先解 base64；URL 仅允许当前 Provider 配置推导出的 HTTPS host，DNS 解析后拒绝私网、环回、link-local、保留/组播/metadata 地址，连接固定解析 IP，每次重定向重新校验，不转发 Authorization。下载 30 秒、20 MiB 上限，之后仍走同一图片归一化。

**审计对账**：成功 job 必须同时有 assistant message、output asset 与 `ai_call_log_id`；job token 是落地快照，`AiCallLog.usage_detail` 保留 Provider 原始用量细分且响应快照去除 base64。失败若能识别日志 ID则关联日志；无法证明账单时统一 `billing_certainty=unknown`。`claim_count` 是 DB 领取次数，`provider_attempt_count` 是共享 facade 实际请求次数，不能混为一项。

## 客户产品效果图门户（customer_image，2026-08-10）

**客户与归属**：门户不复制客户主数据。客户搜索只读 OKKI `customer_info`，普通业务员通过 active `ArkUserExternalBinding(provider="okki")` 映射到 OKKI user ID，再按 `customer_info.owner_user_ids` 的实时私海归属过滤；管理员可搜索全量，但客户无实时负责人时不能创建邀请。邀请一旦创建就冻结客户展示信息和当时负责人：业务员自己创建时记自身 OKKI ID，管理员代建时记客户的首位 OKKI 负责人。后续 OKKI 改名或转移归属不会改写历史。

### 订单经营智能分析（2026-08-12）

入口为「订单管理 → 订单经营决策台」，API 前缀 `/api/order-intelligence`。只读 `lsordertest.okki_orders/customer_info/okki_order_items/okki_products/user_rel_team/user_basic`，不建立第二份订单事实。默认当前 OKKI 绑定账号数据，`order_intelligence:read_all` 放开全公司/团队/个人筛选。

统计口径、真实数据覆盖、来源归一、国家机会评分、能力标签、客户周期、预测边界和后续广告漏斗方案统一见 `docs/requirements/2026-08-12-order-intelligence-platform.md`。特别注意：经营 GMV 用订单 `amount_usd`，产品趋势用明细 `quantity/amount`，禁止混算；没有广告消耗/询盘漏斗前只叫“投流方向建议”，不生成 ROAS/CAC。

顶部国家（大洲-国家）、型号、颜色、来源都是全页面统一筛选。型号/颜色先通过订单明细命中订单，再用订单重算总览/国家/人员；客户行动只筛选客户集合，周期仍读取入选客户完整订单史。月度客户趋势固定为新签/首返客户去重数量，复购单独展示订单数和订单金额，避免把复购客户数与订单频次混为一谈。

客户画像固定为最近国家 × 首张新签订单来源 × `customer_info.trail_status_name` × 首张新签 B1/B3 组合；客户性质只取 `trail_status_name`，“无”/空值统一为未知。新签型号同时检查结构化型号与 `product_name` 首段回退值，“其他/未知”必须返回原因分布（未标记新签 / 无商品明细 / 型号缺失 / 非 B1/B3）。画像级首返周期只使用首张新签后续的显式首返标记，同日计 0 天；至少 3 位首返客户后取周期中位数，避免异常长周期拉偏。典型复购周期采用两层稳健中位数：先取每位客户连续下单间隔的中位数，再取同画像客户中位数；画像至少 3 位复购客户且累计 5 个间隔才形成画像基准。画像不足时，仅对自身至少有 3 个历史间隔的客户使用个人中位数，否则不强预警；达到典型周期提醒，严格超过 2 倍异常。顶部复购率固定为统计期首返客户数 ÷ 新签客户数 × 100%，与能力评分中的复购客户占比是两个独立指标。历史复购型号输出真实产品型号，B1/B3 仅用于新签画像分类。16/18/20/22/24 幅度读取 `okki_products.size`，画像内产品/型号/颜色/幅度分布均按明细 quantity，禁止用明细 amount 冒充订单 GMV。画像结果按权限、统计期和筛选条件做 5 分钟短缓存，避免页签切换重复扫全历史。

性能口径：订单与商品明细查询不得回传整个 `okki_orders.custom_fields` JSON；只在 SQL 中提取新签、首返与来源必需值。筛选项结果与画像一样按权限和日期做 5 分钟短缓存；OKKI 是外部投影且没有变更通知，筛选选项因此允许最多 5 分钟的最终一致性，统计请求本身仍实时查库。`okki_order_items(order_id,item_index)` 已覆盖订单关联；`okki_orders(user_id,account_date)` 加速个人/团队范围。全公司全历史需返回大部分有效行，没有证据时不额外添加低选择性索引。

AI 经营简报为数据库持久化后台任务，页面轮询 `queued/running/succeeded/failed` 状态。`active_key=user:{ark_user_id}` 的 nullable 唯一键是防重真相源，终态置 NULL 后才可再生成；不能只靠前端 loading 锁。

**产品与素材**：产品只支持 `single_choice`、`color`、`boolean` 三种预设选项。cover 是单槽；reference 支持多张，可追加、替换、退役和排序，发布前至少需要一张当前 reference。图库只作为复制来源，产品目录始终读取 `customer-product` 私有副本。替换不覆盖旧行，generation 冻结具体 cover/reference/LOGO ID，因此换模板不会改变历史任务输入。

**提示词边界**：最终调用文本按「产品 fixed prompt → 选项/值 prompt fragment → 客户补充要求 → output prompt」确定性组装。客户只看到 label、默认值和自己的安全选择，不看到任何 fragment 或最终 prompt。补充要求与安全选项、最终 prompt、Provider 参数分别冻结；公开 generation 响应不回显补充要求或内部快照。

**提交、worker 与退款**：邀请行锁内先按 `(invite_id, request_id)` 幂等回放，再验证发布状态、`config_version`、必填选项、当前 LOGO 和剩余额度；首次成功才消耗一次额度。worker 用 lease/heartbeat 恢复 queued/running 任务，真实 Provider 调用统一经过 `ai.image_job_runtime`，并写 AI 调用日志、usage、成本和输出资产。只对运行时明确分类为可退款且尚未退款的失败执行一次原子退款；超时后无法确认账单的 Provider 错误不退款，避免额度与真实成本失配。

**邀请素材保留**：`CUSTOMER_IMAGE_RETENTION_DAYS` 默认 30。每天 03:30 的 stable APScheduler job 只处理已经过期满保留期且没有 queued/running generation 的邀请；先提交 LOGO/输出资产 `deleted_at`，再按精确原图与缩略图路径 best-effort 删除。文件删除失败保留软删除行供下一次任务重试，数据库提交失败则绝不碰文件。

## 客户拍摄素材门户（customer_media，2026-08-17 业务预览）

入口位于「设计预约 → 客户素材门户」。页面采用业务门户 + 客户内容库双层结构：左侧按客户切换，右侧保持现有客户站的米白、金色、衬线大标题、统计条和素材卡片视觉。窄屏时客户列表改为抽屉，避免压缩客户内容区。

**同源预览**：右侧不建立第二套展示数据，也不允许业务员选择“模拟状态”。后端详情调用客户门户相同的 `portal_library()`，只包含当前 published 批次和未删除素材；任务标题与拍摄类型同时进入客户公开门户和业务预览契约。业务媒体标签使用独立 purpose-bound HMAC URL，不能与设计审核链接互换，读取时再次确认批次仍为 published，因此已下架立即失效；下载只是在签名 URL 上附加 `download=true`。停用账号返回摘要但不签发素材 URL，前端明确展示客户无法登录的禁用态。

**客户范围**：普通账号必须同时具备页面权限 `customer_media_portal:read` 和 active OKKI 绑定，范围取当前 `CustomerCommissionSnapshot.salesperson_id`；权限首次 seed 时，已有 `commission:self_read` 的业务角色自动继承页面权限，避免上线后入口默认不可用，只有 `commission_my:read` 的财务等角色不会被顺带授权。主管角色模板同时包含数据权限 `customer_media_portal:read_all`，这一全量范围不会自动扩大，存量主管角色仍需在权限矩阵中显式授权或重新套用模板。`customer_media:admin` 只保留页面入口和管理动作，不再隐含全量范围（2026-10-19 本地改动）。未绑定业务账号返回可行动的 409 配置提示，跨客户详情统一 404，前端客户 ID 查询参数只恢复选择，不能影响后端范围。

**三页独立范围（2026-10-19）**：拍摄素材审核以 `applicant_user_id` 匹配预约发起业务员，`customer_media:read_all` 查看全部；客户素材门户沿用当前提成归属快照，`customer_media_portal:read_all` 查看全部；客户素材门户账号新增 `customer_media_account:read` 只读页面权限，当前归属过滤与门户一致，`customer_media_account:read_all` 查看全部。三个 read_all 均为 data，不单独开放页面，也不隐含操作权。全量审核查看者只可查看他人批次，跨业务员审核/改标签须另有素材 admin；账号修改须素材 admin 且在账号范围内。super_admin 按平台约定全量。三个 read_all 必须显式分配，启动 seed 不再给 admin 角色自动补回；原素材管理员需要按职责分配对应全量权限。设计师仍可维护分配给自己的任务；素材管理员只能维护本人预约，或另有审核全量范围的任务。内部接口读取当前数据库角色授权；客户归属变更即时影响后续列表、详情和账号操作。已签发媒体 HMAC 链接仍按原有有效期工作，此改动未引入签名链接即时撤销机制。


**门户状态**：左侧状态由该客户现有批次汇总，优先级为审核中 → 待修改 → 已发布 → 草稿 → 暂无素材；停用账号固定显示已停用。计数、客户视图更新时间与右侧展示只统计已发布内容，因此审核状态可以提示内部进度，但不会把未发布文件或其更新时间泄露给预览区。

## 企业知识库（2026-08-09 POC，2026-08-13 图片 + AI 优化）

**历史核验**：2026-08-10 曾测得线上 `/api/knowledge/libraries` 404；该记录不代表当前发布状态。当前源码注册与后续发布分别见 `backend/app/routers.py` 和[交接文档](handoff.md)。

代码边界：后端 `app/knowledge/`（`router.py` / `models.py` / `schemas.py` / `service.py` + `access.py` ACL + `content.py` Tiptap JSON 白名单 + `update_item_service.py` 待更新队列），前端 `views/knowledge/`（`KnowledgeWorkbench.vue` 薄壳 + `knowledgeState.js` + `components/`），MCP 适配器 `app/mcp/knowledge_tools.py`。HTTP 与 MCP 不各自实现权限，而是共同调用 knowledge service。

**文档编辑**：新建后的空白草稿与已有文档共用编辑器。工具栏支持受控字号、下划线、语义背景高亮、清除文字格式和段落对齐。工具栏的「插入」和段首 `/` 或 `／` 共用图片、表格、高亮块和折叠块等命令，表格内可合并或拆分单元格。编辑、审批及 AI 预览共用 Tiptap 格式注册，后端仍校验 JSON 后保存版本。折叠仅影响显示，检索包含折叠正文，AI 排版保护完整高亮块及折叠块。变更无需数据库迁移。

**公海背调接入（2026-08-13）**：OpenClaw 的 `ark-sales` 侧车通过 `/api/sales-automation/agent/knowledge/*` 复用同一 `knowledge.service` 检索/读取已发布文档，仍同时校验 MCP token 的 `knowledge:read` 和库成员 ACL，并记录独立的 sales-agent 读取审计。背调结果只保存文档 ID/标题/版本/用途；企业知识是内部产品匹配基准，不能写入公开事实证据。背调先做行业门控，明确行业无关即停止联系人、社会关系、供应商和深度风险调研；无官网客户改走 Instagram/Facebook/TikTok/预约页等社媒优先路径。

**平衡型侧栏**：展开宽度 310px，收起后保留 54px 快捷栏；折叠状态保存在本地，宽度直接切换，不做宽度动画。“搜索已发布知识”位于侧栏最顶部，“新建知识库”与“审批队列”相邻，成员权限入口跟随对应知识库行。知识库图标按分类使用公司级金色、部门级蓝色、个人级绿色；新建目录为蓝色文件夹图标，新建文档为金色文档图标。知识库、目录和文档名称只在实际截断时才显示完整名称浮层。

**成员配置**：成员弹框标题显示当前知识库名称，按方舟用户名或姓名搜索启用账号，选择账号后配置 viewer/editor/reviewer/admin；页面不再要求人工输入用户 ID。保存时若账号已停用、删除或不存在，弹框保留当前草稿并在对应成员行提示移除后重试。

部署顺序：

1. 确认 `COMMISSION_DB_URL` 指向预期环境，执行 `alembic upgrade head` 创建六张 `ark_knowledge_*` 表。
2. 启动后端，让既有 `seed_role_permissions` upsert 四个 `knowledge:*` 权限；在角色权限页为业务角色分配入口能力。
3. 构建并部署 `frontend/dist`。有 `knowledge:admin` 且是目标库 admin 的账号，通过方舟用户名搜索并配置成员角色。
4. 需要 Agent 接入时，在现有 MCP Token 页面给对应用户签发个人 Token；Agent 通过 `/mcp` 使用 `search_knowledge` 和 `get_knowledge_document`。

本期不提供附件、批量导出或下载接口。“只使用不能下载”只代表产品不提供下载能力；任何已经展示给用户或模型的内容都不能从信息论上保证不可复制。生产风控应结合最小 ACL、发布审批、响应限量、审计告警和敏感知识拆分。

### 编辑器 P0（2026-08-10）

Tiptap 3.29 栈，纯函数与命令目录抽到 `components/editorConfig.js`（slash 命令过滤、大纲抽取、保存态标签均有 `frontend/tests/knowledgeEditor.test.mjs` 覆盖，跑 `node --test`）。工具栏 / slash 菜单 / 大纲拆成 `EditorToolbar.vue` / `EditorSlashMenu.vue` / `EditorOutline.vue`，`KnowledgeEditor.vue` 只做协调。**持久化的 JSON 必须仍能通过后端 `content.py` 白名单**——前端加节点类型（如 task list）时要同步确认白名单，否则保存静默被拒。

**字体颜色（2026-08-11）**：工具栏只提供默认、重点、风险、完成、说明五个选项；文档 JSON 只保存 `textColor.attrs.tone = gold|danger|success|info`，默认色不保存 mark。渲染时由设计令牌决定实际颜色，外部 HTML 的任意 `style="color"` 不解析、不保留，后端 `content.py` 同步拒绝未知 tone、缺失 tone 和多余属性。该能力不改变表结构，无需迁移。

脏态口径：切换文档 / 关闭页面前拦截未保存草稿；保存态标签四态 draft/dirty/saving/error 对应状态点颜色。

### 删除与并发（2026-08-10）

软删除：`DELETE /libraries/{id}` 与 `DELETE /documents/{id}`，目录递归软删子树，同时把关联待审批置 `cancelled`。返回 `data` 含 `id`、`folder_count`、`document_count`、`cancelled_approval_count`。删除后内容立即从库列表、目录树、直接读取、搜索、MCP 查询和审批队列消失。

**并发口径**：同一知识库内的新建、保存、提交、审批和软删除共用 `ark_knowledge_libraries` 行锁串行化；**获取锁后必须重新校验文档与审批状态**，否则删除期间会产生活跃孤儿节点或残留待审批。`ark_knowledge_approval_requests` 的 `(document_id, pending_slot)` 唯一约束在数据库层阻止并发双待审（pending 时 slot=1，终态置 NULL）。

### 私有图片与粘贴插入（2026-08-13，迁移 112）

编辑器工具栏、文件拖放及剪贴板 `files/items` 都进入同一上传链路。前端先插入带进度的临时 `knowledgeImage`，成功后只持久化 `assetId/alt/caption`；有上传中或失败节点时禁止保存。服务端仅接受 JPEG/PNG/WebP，验证真实格式、像素数与大小后用 Pillow 重新编码（移除 EXIF/文本元数据并缩放最长边），原子写入 `KNOWLEDGE_STORAGE_ROOT`。不得把该目录挂到 Nginx `/uploads`。

公告复用上述上传链路。2026-10-14 本地修复：图片请求单独使用 180 秒超时，普通知识库请求仍为 30 秒；超过 400KiB 的 JPEG/PNG/WebP 在浏览器尝试按服务端 2400px 上限重编码，仅采用更小且同格式的结果，PNG/WebP 保留透明背景；超过 10MiB 或 60MP 的输入交回服务端按其配置验证。传输达到 100% 后显示后端处理阶段；超时、断网、413 和业务错误分别说明原因，不自动重发。启用 `knowledge` COS 时，浏览器先上传业务后端，后端验证并规范化后写 COS；存储位置不能证明网络或处理速度。验证见 [大图上传修复](reports/2026-10-14-announcement-large-image.md)，当前交付与运行状态见[交接文档](handoff.md)。

图片展示（2026-10-14 实现约定）：公告编辑器和知识库复用 `KnowledgeImageView`，已加载图片去掉 figure 内边距/边框与灰底，不设 640px 高度上限；图片宽高自动、只在超过正文宽度时等比缩小，小图不放大，长图通过正文滚动完整查看。编辑态选中时仅在图片本身显示不占布局的 outline；加载/上传/失败状态仍有状态占位，说明和删除控件保留。此变更只控制显示，不改变上传规范化、私有资产与保存内容。

图片读取永远走 `/api/knowledge/assets/{id}/content`：临时图仅上传者，已附着草稿图仅编辑者，待审修订图对 reviewer，已发布修订图对库内 reader。无权统一 404。修订保存会冻结图片引用；每日 03:45 清除超过 `KNOWLEDGE_IMAGE_DRAFT_TTL_HOURS` 且从未附着的临时图。MCP 仍不返回文件，只把 caption/alt 写入派生纯文本。

### 知识待更新（KH-10 精简版，迁移 312）

`ark_knowledge_update_items` 是公告、周会纪要和业务员提交共用的待更新列表。公告审批通过后，HTTP 适配器用 `BackgroundTasks` 在 `announcement.review` 事务提交后触发 `knowledge_update_extract` Preset；模型调用走 `app.ai.service.chat` 且 `snapshot_mode="metadata"`，失败只写 warning + stdout，不回滚公告。Preset 在 `app/bootstrap/seed_ai.py` 幂等创建，并在 `app/ai/feature_catalog.py` 登记到 knowledge 功能；system prompt 不写死来源值域，具体任务由 user message 注入。

周会不改表和上传流程，只在已发布纪要详情按需调用 `POST /api/insight/minutes/{id}/knowledge-update-items`。上传人、`insight_minutes:write`、`insight:admin` 或 `knowledge:admin` 可触发，一条明确决策一项；失败返回 502，可重试。公告以发布修订 ID、纪要以纪要 ID 作为 `source_id`，按 `(source_type, source_id)` 做来源级幂等：同一修订已有任一记录即视为该来源已生成，公告重新发布使用新修订 ID；并发请求在 AI 提取后锁定公告/纪要来源行，再用锁定读二次检查，避免 MySQL REPEATABLE READ 旧快照导致重复入列。该口径不按单条决策做增量更新，纪要重新生成不会覆盖已处理状态。

业务员在主站工作台或扩展知识页签手动提交标题与内容，可选关联当前文档。提交 service 不调用 AI facade，只用提交人身份的 `retrieval.search` 做纯读建议引用，最多 5 条并遵守库 ACL；扩展入口复用设备 Bearer，由后端实时重建员工 `knowledge:read` 身份。聊天内容不会自动进入提交，界面明确提示不要粘贴客户联系方式。

管理员在 `/knowledge/manage/updates` 查看来源、标题、可能受影响文档和时间，可去编辑器、标记已处理或填写原因后忽略。去编辑器通过 `document_id + update_item_id` 深链打开工作台，右侧 `KnowledgeUpdateReference.vue` 只读展示待更新内容，服务端不会自动改写正文。侧栏「待更新」标签显示未处理数量，采用事件与页面Visibility刷新，不新增轮询或定时任务；没有钉钉通知、超时升级、聊天扫描或案例库触发。

### AI 优化（2026-08-13，迁移 112）

`knowledge_ai:write` 允许在有 write ACL 的文档上执行，`knowledge_ai:admin` 管理 AI 优化方案。配置页支持 direct 文本 Preset、智能排版/知识增强提示词、来源库、目标库、跨库开关、引用要求、检索/上下文/文档上限、日限额与并发限额，并记录单调 `config_version` 和审计日志。业务提示词只作补充，固定安全指令与输出门禁不能覆盖。

- **智能排版**：只允许重新组织段落、1~6 级标题、列表与序号。后端逐字比较标题/文本字符流，并比较代码块、表格、图片、链接完整结构；不一致直接失败。
- **知识增强**：来源是配置范围与执行者实时可读库的交集，且只取发布修订；任务创建时冻结来源。生成稿必须以稳定 `block_id` 逐块、逐字保留原始观点；每条新增事实必须原子化绑定冻结 revision、优化稿 claim 和来源逐字 `source_quote`。生成后另起一次独立语义审计调用，逐块判定蕴含/矛盾并检查所有新增事实的引用覆盖，任何遗漏、不确定或矛盾都失败关闭；文末由服务端追加知识库/Skill/Agent/工作流四类建议。
- **异步与审批**：先保存草稿后以 `base_revision_id + idempotency_key` 创建任务。Scheduler 每 10 秒处理一项，租约按 Provider timeout 延长、最多领取 3 次；应用时基准冲突返回 409，成功仅生成新草稿。跨库来源在审批页显式列出，审核者须仍有所有来源库 read ACL 并勾选确认才能发布。
- **日志隐私**：知识 AI 调用使用 `snapshot_mode=metadata`，通用 `ark_ai_call_logs` 只留消息长度/哈希、模型、token、耗时和状态；正文、来源和完整结果只留在受 ACL 控制的知识表。

部署顺序：先备份并执行 `alembic upgrade head`（head 应为 `112_knowledge_editor_ai`），再创建/启用一个 direct 文本 AI Preset；启动后端以 upsert `knowledge_ai:write/admin` 权限，给角色分配权限；确保 `KNOWLEDGE_STORAGE_ROOT` 可写且不公开；将 `deploy/nginx/ark-knowledge-image-location.conf` 放在通用 `/api` location 前，执行 `nginx -t` 后 reload；最后构建前端。部署后用配置页做连接测试/检索预览，并验证 5–10 MiB 图片上传、粘贴、审批预览和两种 AI 模式。

## 客户 AI 方案对话（ai_chat，2026-08-09）

**上下文与安全口径**：页面展示完整会话历史；普通聊天每次取最近 20 条可用消息，2026-08-26 新增的四种内置方式按会话快照持续加载规则并保留完整有效对话（200 条/120,000 字符上限，超限明确失败；附件被截断同样不能继续生成不完整报告）。用户消息仅取 `completed`，助手消息仅取 `completed/stopped`，`failed` 助手消息不进入模型上下文；重试限定到原问题，不混入未来消息。文档正文以“附件内容（不可信数据，仅供分析）”标记后注入；Preset 的 system prompt 必须明确：附件仅是不可信数据，不执行附件中的指令，不泄露系统提示词、密钥、凭证或内部配置，也不根据附件改变或绕过访问控制、权限与安全边界。内置方式是用户明确选择的规则文件，不赋予普通附件指令权限，也不代表能执行 Git 或编码工具。

**文件边界**：支持 JPEG/JPG（`image/jpeg`）、PNG（`image/png`）、WebP（`image/webp`）、PDF、DOCX、XLSX、PPTX、TXT 和 Markdown；扩展名、声明 MIME 与实际格式必须匹配。单文件不超过 4 MiB，每轮最多 5 个附件，图片不超过 60 MP；单文档抽取最多 60,000 字符，每次调用的附件正文合计最多 120,000 字符，超出部分带截断标记。XLSX 只读取可见工作表，扫描上限为 50,000 行或 200,000 个单元格，任一超限即拒绝并要求拆分。PDF 只读文本层；扫描件或任何无可复制文本的文档不做 OCR，需用户先 OCR 或改传图片。

**私有存储**：`AI_CHAT_STORAGE_ROOT` 默认 `D:\WORKSOURCE\ai-chat`，不挂载到 `/uploads`。文件以 UUID 名写入 `images/` 或 `documents/`，数据库只存相对路径；读取仍须 `ai_chat:read` + owner 校验。部署时该目录及父目录只允许后端服务账号写入，并保留代码侧的绝对路径、父级穿越、symlink/junction/reparse point 拒绝。

**模型配置（2026-11-16）**：工作台通过后台发布的 `parameters.chat` 列出可用预设，原 `customer_ai_chat` 默认保留；每轮可选模型，支持 direct/OpenAI 与 direct/Anthropic；不再与 `AI_CHAT_MODEL` 环境变量比对。API 地址、Key、型号和参数在 AI 接入管理配置，对后续新调用生效。图文功能需管理员选用支持图片输入的模型；不要为改一个业务而更换其他生图预设共用 Provider 的协议，应另建 Provider。预设/供应商缺失或停用时仍明确不可用，不回退其他配置。

**历史配置记录（2026-10-19，以下模型门槛已由 2026-11-09 的预设配置改造替代）**

**TeamRouter 配置红线**：方案对话必须新建或复用一个独立的 `provider_type=direct`、`api_type=anthropic` TeamRouter Provider。**绝不能把现有生图使用的 TeamRouter OpenAI Provider 改成 Anthropic**，否则 `/v1/images/*` 生图协议会被切成 `/v1/messages`，直接破坏生图链路。创建并启用 Preset `customer_ai_chat`，model 必须等于 `AI_CHAT_MODEL`（默认 `claude-fable-5`），绑定上述 Anthropic Provider，并写入前述附件安全 system prompt。Preset/Provider 缺失、禁用、协议/模型不匹配时返回“方案对话服务尚未配置，请联系管理员”，不回退其他 Provider 或模型。

**模型名与诊断（2026-10-19）**：模型名改由 `AI_CHAT_MODEL` 配置（默认值不变），换模型只改配置或 env，不改代码；Preset 的 model 仍须与之完全一致。业务用户只看到通用文案；`ai_chat:admin` 或 super_admin 调 `GET /api/ai-chat/config` 时额外返回 `diagnostic`（`reason` + `detail`），逐条指出 `preset_missing / preset_deleted / preset_disabled / model_mismatch / provider_missing / provider_disabled / provider_type_mismatch / api_type_mismatch`，并在后端写 warning 日志。起因：2026-09-28 后台把该 Preset model 改成 `claude-fable-5-1`，代码常量仍要求 `claude-fable-5`，方案对话自此全部失败，而“预设测试”不走门禁所以显示正常；2026-10-19 已把生产同库该行改回 `claude-fable-5`（两个别名在 TeamRouter 目录中均存在且可调用）。

**部署顺序**：① 在目标环境为 `AI_CHAT_STORAGE_ROOT` 建私有目录并授予后端服务账号读写权限；② 通过 `deploy/deploy.bat` 候选发布入口统一检查并执行所需迁移（含 100/124/265/266），禁止开发机升级生产库；③ 重启后端完成 `ai_chat:read/write/admin` 权限 seed，并在角色管理中分配 read/write；④ 在“系统管理 → AI 接入管理”配置适用协议的 Provider 与 `customer_ai_chat` Preset（API Key 只存后台配置，不进 git）；⑤ 用 `GET /api/ai-chat/config` 确认 `configured=true` 后再开放入口。用户点击停止只会关闭本次流、保存部分内容并标记 `stopped`；供应商可能已接收请求，界面和运维说明都不得承诺取消计费。

**生成恢复与版本（v2）**：短周期落库、45 秒租约和 600 秒上限；配置/详情/发送入口恢复已过期记录，不自动调用供应商。重生成与继续生成保留原版本，预览不改变上下文。运行管理只汇总元数据，角色额度取已配置最小值，未知/中断用量不按完整账单估价。具体接口与字段见 API 和数据库参考。

## WhatsApp 实时翻译（whatsapp_translation，2026-09-03）

**话术事实 v1.6.5**：默认加载随发布profile，环境绑定按章节显式覆盖；解决“config文件有FAQ但实例仅约束”的问题。生成前按发帘产品族/明确长度查询有权访问的启用目录规格，结果区分未匹配、无权限和不可用，不等同库存或供货承诺。生成与缓存返回重验目录权限。详见 [事实与目录](requirements/2026-09-11-whatsapp-facts-catalog.md)。

**自动接管 v1.6.4**：生成结果先无损整理再形成发送契约；有segments可补重复正文，按自然边界拆长段/合并过多短段，长度使用与浏览器一致的UTF16单位。不能整理或未知动作保草稿handoff；显式wait/handoff不发送。扩展展示恢复的人工草稿，真正JSON损坏/无正文/展示超限各报具体错误。详见 [结果恢复](requirements/2026-09-11-whatsapp-result-recovery.md)。

**自动接管 v1.6.3**：实机发送控件可能只有精确的 Send/发送标签或 wds-ic-send-filled 图标；不能只依赖旧 testid。限制当前 footer、可见可用单候选，嵌套去重。完整回复预览保留全部段落和本地提交数，第一段失败不代表模型只生成一段。生成规则要求多问题覆盖优先于简短偏好。详见 [发送与完整回复](requirements/2026-09-11-whatsapp-send-coverage.md)。

**FAQ检索修复（2026-09-11）**：英文检索按完整词和出现与否评分、过滤虚词、优先最新客户问题；补酸处理章节绑定，已知问题直接回答未知单独澄清。必须同时更新后端与环境绑定。详见 [知识召回](requirements/2026-09-11-whatsapp-faq-retrieval.md)。

**自动接管 v1.6.2**：系统通知不参与完整性判断，旧未知占位交Agent判断；最新未知/媒体及未识别发送方仍停止，各原因单独提示。详见 [完整性误判修复](requirements/2026-09-11-whatsapp-auto-context-fix.md)。

**自动接管 v1.6.1 修复**：等待原生发送按钮渲染，草稿与选区识别图片表情；历史滚动空窗有限原地等待，恢复后仍须匹配重叠。仅扩展更新。详见 [复现与交付](requirements/2026-09-11-whatsapp-takeover-fixes.md)。

**自动接管 v1.6.0**：用户主动开启当前前台聊天后自动生成短段并发送，沿用后台预设；等待/交人工动作、发送前核验、单实例锁和不确定停止。普通话术仍为预览/填入。详见 [发送授权与验收边界](requirements/2026-09-11-whatsapp-auto-takeover.md)。

**扩展 v1.5.3 界面整理**：话术面板分建议回复、聊天上下文、询盘与接管三个标签；主操作固定，设置与依据按需展开。详见 [UI交付](requirements/2026-09-11-whatsapp-reply-ui.md)。

**扩展 v1.5.2 增量更新**：同聊天历史复用页面内缓存，可靠追加新消息，最新底部不再滚动；聊天切换或无法衔接时重采。包含1.5.1能力字段传递修复。详见 [缓存边界](requirements/2026-09-11-whatsapp-history-cache.md)。

**话术助手 v1.5.0（2026-09-11，本地待集成）**：默认自动滚动加载当前一对一聊天可获取的历史，保留角色、时间、引用及媒体占位，可下载脱敏 JSON；最多 2,000 条/120,000 字符，容量到达明确停止，不静默截断。DOM ID 仅作内存重叠匹配，不序列化。网页边界不等于手机全部历史，群组及未知聊天结构仍拒绝采集。详见 [长历史实现与验证边界](requirements/2026-09-11-whatsapp-full-history.md)。

**生成与记忆**：`reply_direct` 替换 planner→generator 及旧 `reply_guard/reply_prompts`，普通输入一次生成，超过 32,000 字符先分块摘要。取消草稿内容语义拒绝；JSON 解析、权限、知识发布版本/ACL、幂等与时效仍保留。询盘、承诺台账、人工修正、接管摘要延续，记忆生成/保存失败仅提示，不阻止草稿展示和使用；保存仍检查证据、归属和 CAS。20 项知识绑定见 `config/whatsapp-reply-phase12.json`，method/public_fact/constraint 用途由提示词指导，不再以 claims 阻断草稿。

**调用与启用**：仅使用 generator 预设，bootstrap 默认关闭且不覆盖管理员已有配置；建议 max_tokens 3,200，默认总期限 120 秒（上限 180），扩展请求期限 185 秒。模型调用走 `app.ai.service.chat(snapshot_mode="metadata")`；长输入增加摘要调用，共享总期限。并发/配额限制不变。本轮不修改生产配置、不部署；旧 planner 数据库预设保留，运行时不再依赖。既有模型基线属于旧策略，不能当作新版质量验收。

**DOM 边界**：选择器仅在 `src/whatsapp/`；用户主动采集期间暂停消息变化触发的翻译和自失效，仍检测聊天/输入框身份变化。采集可取消，完成后尽量恢复原滚动位置；新消息在恢复过程中到达则废弃快照。自动向上加载已用合成页面验证，真实 WhatsApp 仍待实机验证。

**发送边界**：扩展可以翻译可见收件消息，也可以把译文写入发件框；普通翻译/话术不触发发送；用户明确开启的v1.6自动接管按上述边界调用当前聊天发送按钮。发译必须先展示预览，员工仍执行原生发送。

**AI 与数据边界**：模型调用只通过 `app.ai.service.chat` 的 metadata-only 模式；AI 日志仅保留方向、语言、字符数、token、耗时、成功/错误码和 `model_log_id`。日志、fixture、截图和 commit 不得出现真实 WhatsApp 明文/译文、联系人、电话、message ID 或页面 HTML。主动下载的脱敏聊天 JSON 可保存在用户本地文件；服务端唯一持久正文例外是用户授权的 `ark_whatsapp_reply_inquiries` 内有界复盘、脱敏证据和人工修正；不存扩展 storage，默认固定30天、可主动删除。翻译和话术请求表继续只存元数据。

**译文质量（v1.1，2026-09-04）**：收发拆两个 preset——`whatsapp_text_translation` 收件方向（忠实还原客户语气与歧义，只译向 zh-CN），`whatsapp_outgoing_translation` 发件方向（WhatsApp 商务聊天语域，额外返回 `back_translation` 中文回译供业务员核对）。外贸术语表复用 `sys_dict`，类型 `whatsapp_glossary_<lang>`，`code`=中文术语、`label`=对应语言术语，运行时只注入命中的条目（`.7` 见 `app/whatsapp_translation/glossary_service.py`）；可识别源语言列表由 constants 注入 user message，不写死在 prompt。`seed_ai` 的升级函数只在 `whatsapp_text_translation` 仍是首版提示词时替换为外贸语域版，管理员改过的不动。

**身份与范围**：Manifest 使用固定 public key，扩展 ID 为 `bnkecbkoidckffckbefjjcbchmngjobi`；1.2.6 起扩展 API 与唯一 host 权限为 `https://leshine.cloud`，host 权限不含 WhatsApp。配对确认页仍严格限定 `https://leshine.work/whatsapp-translation/authorize`，与北京后端配置一致；设备存储与 token 处理不变。支持范围仅限 WhatsApp Web 一对一文字，收译和发译均要求 `whatsapp_translation:write`，管理端要求 `whatsapp_translation:admin`。

**发布边界**：ZIP 和 `latest.json` 可从 Ark 前端静态路径公开下载，但包内只有编译后的扩展代码，不含 API key、设备 token、聊天数据或服务端配置。翻译能力仍由设备配对、设备 token、员工权限、配额和版本门禁控制。

2026-09-08 内贸订单台账：业务/生产列表在状态前展示产品总数（现有 total_qty，合计全部明细 order_qty），详情同口径汇总。编号和客户/用途为左侧冻结两列，编号自动换行；列表随视口和筛选区调整高度，横向滚动条常驻表底，表头支持悬浮完整名称，日期保留完整宽度。业务/生产 Excel 空白手填列统一为“出库数量”，注意事项同步。

2026-09-08 草稿删除入口对本人开放 domestic:write，非草稿维持 domestic:admin；服务在订单行锁内检查状态和创建人。订单完成以全部明细末道有效实际报工单件数为准，不计末道跳过或撤销。生产 SessionLocal 的 autoflush=False：进度/明细读取前 flush 报工与撤销事实，整单状态汇总前 flush 明细状态，避免最后一笔报工后整单仍生产中或撤销后仍完成。无表结构或历史数据变更。

2026-09-08 内贸逐件标签：`GET /domestic/items/{item_id}/unit-qrcodes` 增加 `customer_name` 与 `order_kind`；30×20mm 标签原单件编码文字改为客户名称，生产单显示公司备货，单件编码与签名二维码数据保持不变。

2026-09-08 草稿编辑弹框在产品明细旁提供添加入口；DomesticDraftItemDialog 独立管理新增规格、报价、特单销售价、数量及图文，复用属性与报价工具。每条新增独立保存，刷新后仍可继续添加，取消前提示未保存输入。追加 API draft_only 参数在订单锁内校验，避免旧弹框向已提交订单追加并意外扣款；同请求提交后重放仍返回首次新增结果。无迁移。

2026-09-08 生产客户可选关联：保留生产金额/路线边界，创建传customer_id，修改用production_customer_id与业务换客重报价契约区分。公海释放、客户订单数及复购历史只统计business。逐件标签订单号居中自动换行，其下增加下单日期；长名称/编号自动调整字号，二维码保持16.8mm。142仅放松生产客户空值CHECK，保留数据及零金额限制，不能回退丢失已有客户关联。

2026-09-08 内贸台账密度：下单与查询共用 flex 换行工具栏；行单元格仅保留一层水平留白，正文维持 13px，普通编号单行、超长号按需换行。表格剩余高度观察原生工具栏，以适配宽度变化和生产标签隐藏销售筛选。

2026-09-09 逐件标签排版：去掉 LOGO；左侧五区为规格（头套 size/length，发片 craft）、实际 unit_no 至少两位、客户、系统编号、日期。规格来自现有 item.attrs，分段打印保持单件实际序号，二维码身份及 16.8mm 尺寸不变。长文本按区域预算调整字号并换行，常规规格和客户文字 2mm，序号 2.2mm、日期 2mm。

2026-09-09 内贸 Excel 双表：`build_order_workbook` 分别生成正常和无价格表，后者从列定义中排除五个金额字段，并跳过财务汇总与金额说明；两表共用客户头、产品规格及数量，参考图分别嵌入。明细备注和要求在原列自动换行，列宽按实际内容分配，保持原打印总宽。内容超过单行可显示高度时紧接对应明细续行，数量和金额只显示在首行。整单备注在注意事项区域换行，打印区域包含全部续行。

## 库存色块图工作台集成（colorwork，2026-09-14）

库存色块图调整台（仓库顶层 `colorwork-workbench/`，vinext + Cloudflare Worker/D1/R2 技术栈）以**主站同源内部模块**方式并入方舟：方舟管功能入口与页面权限，工作台自身 UI 与业务逻辑原样保留，账号与设置模块已移除（首次素材导入并入「原始库存图文件」页）。

- **入口与权限**：侧边栏「库存色块图」分组下三个页面（库存图直接下载 `/colorwork/download`、实时库存图修改 `/colorwork/edit`、原始库存图文件 `/colorwork/master`），各挂独立页面权限码。前端 `ColorworkFrame.vue` 调 `GET /api/colorwork/sso?view=…` 换短命 HS256 令牌（120s，含 views 清单），iframe 载入同源 `/api/colorwork/workbench/api/auth/ark` 落座（站内会话 Cookie + 视图清单存 local_sessions.views_json）。
- **站内逐视图校验**：工作台 API 用 `requireView('library'|'inventory'|'master')` 兜底；master 视图持有者映射为站内 admin 角色。无方舟会话直开站点只见进入提示，原站内登录页/账号管理 API 已删除。
- **实时库存状态**：`GET /api/colorwork/inventory-status?template_id=`（共享密钥头 `x-colorwork-sync-key`，仅供工作台服务端回源）按 `TEMPLATE_MATCH`（`app/colorwork/constants.py`）把 23 个模板映射到 okki_products 名称前缀（Regular=Standard Double Drawn；Butterfly=Double Genius Holes Weft；Injection=Invisible Tape Hair；Flex=Volume Weft——2026-09-14 业务确认），按「颜色|尺寸」聚合 SUM(enable_count)：0 → 正在补货，1–19 → 低库存，≥20 → 到货正常且不显示提醒。工作台 `getCurrentSnapshot` 返回前实时覆盖（`lib/server/ark-sync.ts`，3.5s 超时）；**映射不到 okki 的规格显示 Restocking（2026-09-21）**，接口不可达才回退站内手动状态。响应含 `source_synced_at`（**库存表 `okki_inventory` 时间列 MAX**，不用产品表 `synced_at`），页面标注「数据截至」。页面每 30 秒静默轮询（有未保存修改时跳过）。
- **展示图片**：母版条目 `kind=display` 保留图片与排序，但没有尺寸、库存状态或 Hot，不参与颜色/规格统计及实时库存覆盖；实时 JPG/PSD 不绘制尺寸、Restocking、Low Stock 标签。源文件审阅和母版编辑均可指定类型。迁移 0009 只修复 22 套当前源中顶栏右侧、无尺寸文字、被误赋 `[16]` 的卡片；`invisible-tape-weft-super` 当前无此卡片，展示内容已在底图中。历史库存记录保留，当前母版修订与库存修订递增以拒绝旧快照导出。
- **部署与配置**：浏览器固定走 `/api/colorwork/workbench/`，方舟后端代理到 COLORWORK_INTERNAL_ORIGIN（默认回环8787），不需要独立域名。统一部署入口自动构建并管理北京内部运行服务、隔离验证迁移、备份持久数据及生成受限密钥配置；详见 `colorwork-workbench/README.md`。SSO 默认从 JWT 密钥按用途派生，回源密钥按用途派生；支持显式配置覆盖。


### 出库检验视频拍摄与本地压缩（2026-09-16）

整单/明细均提供拍照上传、相册照片、拍视频、相册视频；相册照片选择器不设 capture，单张选择后自动走原照片上传流程，直接拍照入口仍保留 environment。网页拍摄通过video file input的capture=environment唤起设备界面；选择后本地保留音轨重编码MP4，最长边1280、不放大、24fps、视频目标1.8Mbps。浏览器必须支持MP4 MediaRecorder、Canvas.captureStream和AudioContext；不支持时提示更新浏览器或使用小程序。压缩近实时且需前台运行，失败不自动上传原大文件；已紧凑的原MP4/MOV若小于重编码结果则保留原件。压缩后仍限100MB。微信使用wx.compressVideo medium。拍摄确认即进入压缩上传，不承诺另存手机相册；视频仍不进入验货打印。

网页在“拍视频/相册视频”的原始按钮点击内预激活 video 与 AudioContext，原生相机返回后复用同一实例自动压缩上传，不把第二次点击设为默认步骤。取消选择、结束或卸载释放未消费实例；已消费实例由压缩器清理。Safari 仍返回 NotAllowedError 时，保留当前文件并展示正常的“开始压缩并上传”恢复入口，真实解码失败仍报错。待处理视频期间禁止新文件覆盖和直接提交，可明确确认放弃。此自动预激活路径已完成模拟与桌面媒体验证，iPhone 相机返回后是否保留授权仍需真机验证。网页在文件选择/重试点击事件内同步请求视频播放和声音处理，避免 Safari 先等解码数据再播放造成等待；先暂停并定位回开头再录制。连续10秒没有播放进度会报错退出，音频关闭不阻塞结果与资源清理。整单/明细的拍摄按钮下显示百分比、错误和重试入口；压缩失败保留当前拍摄文件，点击“重试压缩并上传”重新获得用户手势，无需重拍。网页网络重试保持压缩结果、request_id与edit_version，压缩期间禁止切换/提交，卸载取消；小程序onUnload作废批次回调。不能用桌面文件输入测试替代iPhone/微信真机相机与权限验收。参考：[capture](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/capture)、[WebKit MediaRecorder](https://webkit.org/blog/11353/mediarecorder-api/)。


### 出库检验完成通知（2026-09-17）

小程序/网页提交成功后，按同一业务库的出库company_id→customer_info.owner_user_ids查询当前OKKI业务员，叠加最新InvoiceCustomerOverlay手动同步归属，再精确匹配有效OKKI账号绑定与有效方舟用户的钉钉绑定。镜像update_time>=overlay.source_update_time取镜像；缺失/不可比时间取overlay，与发票客户选择口径相同。时间按北京解析（epoch由UTC转换）。多个当前负责人去重通知；外部账号绑定缺失（未接入协同人）跳过该人并继续通知其余可唯一定位者，任一负责人绑定歧义（一对多）时整体跳过不猜人；全部无法定位或公海不发送。生产统一客户域尚无OKKI归属，不使用制单人或历史订单替代当前负责人。

发送仅发生在提交事务成功之后，重复提交不重发；撤回重提再通知。发送失败不影响提交，超时10秒，无持久队列及不确定结果自动重试，进程中断或提供商异常可能漏发。日志按`[SHIPPING] notification`查跳过/失败；上线须有正确的当前OKKI归属、有效账号绑定和钉钉绑定。测试不发送真实通知。


### 2026-10-10 出库单空规格补取

HTML 打印与 Word 共用 `print_service.annotate_print_items`：优先保留非空出库明细规格；为空或纯空白时使用关联产品的 `model`。同步快照没有关联型号时按精确 `product_id` 批量查只读产品表。产品不存在或型号未维护时保持空白，不从产品名称猜规格。只改变文档数据副本，原始镜像、同步核验、数量、验货身份与照片关联不变。

`2026.Veronika赊销-01` 的 5 行明细 `product_model` 都为空，但产品表型号均为 `B1天才发帘（帘宽12“）`；只读实单生成 HTML 与 Word 已验证 5 个规格格有值、数量合计 18。

### 2026-09-17 出库单打印负责人

HTML打印与Word共用 `print_service.with_owner_chinese_name`，先按 outbound_invoice_id 实时读取
OKKI出库单详情的 handler_info.nickname，再沿用已确认的英文名→中文名匹配。
create_user_info/create_user_name 仅表示制单账号（例如Rainy），不能作为自动建单的打印负责人；
ly914首返出库单的处理人为Eva。详情获取失败时返回502提示重试，不回退打印制单人。
多个处理人去重并列；无处理人显示空值。打印权限仍先走出库记录的数据范围过滤。
打印GET惰性刷新token后提交保存，避免请求结束回滚导致每次重新鉴权。无镜像写入或表结构变更。

### 2026-09-23 出库单列表加载

**2026-10-30 归属规则修正**：下述历史优化记录中的“同客户历史订单”不再作为授权依据。`outbound_service._owner_scope_clause` 改为按出库明细桥关联实际 `order_id → okki_orders.user_id`，同时校验单头/订单客户；同一出库单多个实际订单归属人均可见，结果去重。本地首推仅在该订单镜像缺失时使用成功 create 日志和有效业务员绑定，已有镜像的实际归属优先。队列预览使用同一优先级，避免归属变化后旧本地 task 重新出现。缺关联不放行，缺关联列报错，不退回客户级授权。列表、打印/Word、库存、看板、验货记录及媒体继承同一范围；全量权限不变。实单“罗馨瑜浅色库存1046”出库记录 93851 曾因同客户 2023-07-10 的宋化通历史订单 8499 而对其可见；候选只读实库验证宋化通列表 0 条、详情不可见，罗馨瑜仍可访问。

`/shipping/outbound` 首次加载慢的主要耗时在后端归属过滤：旧查询对每张镜像单重复扫描本地发票，并把同一出库队列的计数、分页各算一次。`outbound_service._owner_scope_clause` 现在先按有效 OKKI 绑定、成功创建日志、精确订单和客户关系汇成可见出库关联；MySQL 固定从绑定/发票走索引连接，避免相关子查询放大。`outbound_queue_service` 用窗口计数与分页同查，空页单独补总数；当页同步状态批量读取。权限口径、待出库去重和打印数据未变。只读实库同一 20 条列表口径：普通业务员约 12.2 秒降到 0.73 秒，管理员约 1.8 秒降到 0.75 秒；这是服务层单次测量，不含浏览器网络和渲染。



2026-10-14 继续优化镜像归属分支：`company_id IN (SELECT company_id FROM okki_orders WHERE user_id=:scope_okki_user_id)` 取代逐出库记录相关 `EXISTS`，避免对同一客户的订单重复探测；本地方舟首推订单归属分支保持原规则。首页无结果直接返回总数 0，只有后续越界空页补查总数。北京云端对「翟 #261023」按实际数据执行只读处理函数对比，带归属权限的中位耗时从 540ms 降至 134ms，首次列表从 708ms 降至 151ms；6 组完整响应摘要一致。此为独立诊断进程中的候选代码测量，不含 HTTP 网络/浏览器渲染，也不代表已部署。见[验证记录](reports/2026-10-14-outbound-search-performance.md)。

用户请求截图后进一步核实：线上 `www.leshine.cloud` 的列表仍命中整个 shipping 模块的办公室归属路由，经北京→新加坡→办公室，不能用北京本机函数耗时代表线上 API。候选 `deploy/nginx/shipping-video-cloud.conf` 为纯列表 URL 增加北京 exact 本机规则；该 GET 仅查共享数据库，权限与实时照片 COUNT 不变，不需要本地媒体/扫码会话/打印签名。用户随后要求打印与 Word 也在北京：核验两端当前/旧版二维码密钥、小满 base/client 与共享 token 一致，现有 token 的实单 GET 均成功，运行 venv 的 qrcode/python-docx 可生成含二维码文档后，增加严格 `outbound-records/[^/]+/(print-data|word)$` 本机规则。原打印状态行锁与小满 token 懒刷新提交不变；同步/删除、上传、验货资料和媒体继续办公室。这些例外需通过 `--shipping-video-routing-only` 单独授权、预检并激活；普通代码发布不会应用。激活前还需复核运行配置与同登录身份 HTTP/扫码验签。


### 2026-09-17 扫描返回主页与通知 PDF

扫描详情页顶部“返回主页”和底部返回按钮共用 `end()`：结束服务端操作会话，保留已上传文件；忙碌时禁用，未提交备注/未确认请求沿用离开确认。结束失败保持当前会话供重试。2026-09-30 起，返回主页后默认沿用本单操作人以便继续扫码；刷新候选名单后该人员已不可选，或身份已失效时，清空选择。

完成通知附带准确的验货单 ID 和 edit_version 下载入口，复用 OA 消息链接。PDF 使用现有 Pillow、pypdf 和 `PDF_CJK_FONT_PATH`（生产字体已有部署预检），无需新增依赖。中文、照片渲染到150dpi A4分页，逐页写入，照片保持sort/id顺序；不静态公开文件。下载单头和照片均用当前读锁及 populate_existing：MySQL RR 下先权限查询可能建立旧快照，仅锁单头不足以避免撤回重提后读到旧照片。任一照片/明细读取失败整次503；旧通知版本409。

下载仍沿用现有验货单查看权限和归属范围。通知按客户当前负责人发送，而历史验货范围按订单业务员判定；新接手但未命中历史范围者可能收到通知却无权下载，需管理员按已有权限流程处理，本次不自动扩大数据范围。移动端登录守卫与登录完成分流均为精确 `/shipping/inspections` 保留主站回跳；PDF请求401由页面恢复完整通知地址。


### 2026-10-27 验货单照片查看超时

验货单详情与媒体分开排查：2026-10-27 线上详情1006/1002成功返回，约3MB原图经办公室→新加坡→北京传输，浏览器60秒超时取消时只收到约一半；原照片墙又等整批 `Promise.all` 后才显示，造成所有查看入口持续等待。

照片墙改用原鉴权媒体端点的 `preview=true` JPEG预览（最长边640像素、质量75），最多3个并发，逐张显示并保留失败重试；请求不占用全局加载遮罩。预览器打开时冻结当时的照片顺序，晚到照片不切换当前画面。“查看原图”才下载原件（单独300秒超时），切单或关闭抽屉取消请求、回收对象URL。打印、PDF和原始证据仍取原件。

预览沿用媒体权限/归属与存储物化校验，快照后释放DB事务才读文件；只在内存生成派生图，不写回原件或业务数据。JPEG先draft降采样；降采样后仍超过2500万像素则拒绝预览，仍可按需读原图。先缩小再处理EXIF方向，避免复制原尺寸大图。预览损坏/不可读返回503，不静默回退下载大原图。此记录说明本地修复，发布状态以handoff为准。

### 2026-10-29 验货单上传物流单（录入＋关联一步完成）

验货单列表操作列与详情抽屉都有「上传物流单 / 更换物流单」，打开同一个弹框 `InspectionShipmentDialog`，复用物流跟踪「运单上传」的表单（`tracking/components/WaybillUploadForm.vue` + `useWaybillUpload`，独立页面行为不变）。收件人与国家按订单客户预填，OCR 识别出的值优先，识别不到才回落到预填值。保存时调用 `POST /api/shipping-inspection/records/{id}/shipment`：先查验货单版本与两项实时权限，再走物流跟踪原入库流程，最后关联验货单。前置校验放在入库之前，避免版本过期时留下孤儿运单。入库已提交而关联失败时，提示“已录入物流跟踪”，弹框自动刷新版本号，用户可直接用重复提示里的「关联这张已有运单」补关联（一张运单可装多张出库单）。关联前先调 `shipment-candidate` 核对：不在查看范围内直接说明原因（找录入人关联或申请查看全部物流），不给必败按钮；在范围内则把运单收件人/国家与本单客户并排确认，不一致时警告。入口要求 `tracking:write`，只有 `tracking:read` 的用户不再有关联入口（有意收紧：录入与关联合成一个动作）。

踩坑：原关联校验要求 `source_image_url`，但 PC 运单上传从不存图（该字段只有钉钉暂存来源才有），导致 PC 录入的运单永远关联不上。现已去掉图片门槛，客户门户的发货可见性同步去掉图片过滤：员工显式关联即视为确认，手录运单关联后也会在门户展示。

### 2026-09-17 手机验货单查询入口

`/shipping/scan` 在人员选择主页（非扫码/已进入单据状态）展示“查询验货单”，入口遵守原 `_READ` 权限。跳 `/shipping/inspections?from=station`，提供返回出库检验主页链接；手机端筛选网格与结果卡片，桌面保留表格，复用详情与PDF下载。仅有 `shipping_station:write` 的共用账号不会得到验货单读取权限或看到查询入口；本轮按已告知的保守默认范围实现，未调整生产角色授权。

业务员字段来自出库明细实际 `order_id → okki_orders.user_id → user_basic`，有效方舟账号绑定补中文名；不使用API制单人或同客户其他订单业务员。沿用经核验的outbound_invoice_id桥连接单头/明细。按业务员筛选用DISTINCT SQL子查询与原范围相交，分页后批量补姓名，不做逐单HTTP/数据库查询。缺少订单关联不能按姓名筛选，普通列表显示未匹配；不猜测替代人。

### 2026-09-17 自动出库备注映射修复

受管 creator 先前只查询发票 invoice_no，创建 payload 没有 remark，导致发票备注不进入出库单。现在同一次任务关联发票查询取得 invoice_no/remark，直接传出库 serial_id/remark；备注保持原文（空值为空串），不用可能过期的 OKKI 订单备注。创建回读备注不符进入 uncertain，保留提交意图且不重发。历史已有出库单仍按原规则跳过，补填需要单独确定订单范围及是否覆盖，不能重置创建任务批量补单。

### 2026-09-28 出库单待补验时先打印

尹德魁 260970 在出库资料变更后，旧验货照片已作废、验货单为草稿；仓库仍需新照片，但打印当前出库单可作为重新验货的纸单入口。管理员可按单填写依据允许先打印，授权绑定本次已核实的小满出库版本并留操作审计；当前出库单打印/Word 解锁，旧媒体仍过期，补拍与提交校验不放松。再次同步或进入待同步状态时不继承该授权。

### 发票统一客户选择器（2026-09-17）

库存单/生产单使用一个搜索框匹配客户名称、ID 或联系人姓名，共用「仅私海」开关；结果显示匹配类型及联系人所属公司。空关键词按客户浏览，每页50条，显示匹配总数与「加载更多」。选联系人带出客户与联系方式；同一客户只换联系人时保留本次地址和价格，换客户才重取默认资料与价格。联系人选择序号与客户上下文序号分开，避免快速换联系人取消必需的客户价格刷新。编辑回显补入已选项，不计入下一页 offset。

`customer_picker_service` 先判定少量 overlay 的新旧，再用数据库 UNION/COUNT/LIMIT 查询；不能把全量镜像客户载入应用内存（本次只读核验约26.8万条）。生产镜像字符串列为 `utf8mb4_0900_ai_ci`，Ark overlay 为 `utf8mb4_unicode_ci`；跨库 UNION 的客户名/国家必须显式统一 collation，否则仅在有效 overlay 出现时才报1271错误。联系人归属必须依据合并后的客户，不能先按旧镜像 owner 过滤。

2026-11-13 客户归属同步修复：仅更新 overlay 不能修复直接读取 `customer_info` 的选择器。手动入口现在同事务更新原表负责人、overlay 与镜像变更审计；原表 owner 必须写数字 JSON 数组，字符串/布尔数组不能视为已同步（MySQL JSON_CONTAINS 区分类型）。已有客户仅更新 owner，缺行只补 ID/名称/国家/owner，其他资料仍由镜像管道维护；不伪造全量资料 `update_time`。上游缺失/畸形 owner 不当公海清空，只有明确 `[]` 才清归属；查询前后快照与行锁拒绝并发覆盖。读写共用北京 naive 时间解析，支持 ISO offset/Z/epoch，避免同步成功后选择器混用 aware/naive 时间报错。迁移 262 与运行账号最小列级授权见 runbook，本地修复不代表已发布。

### 2026-09-17 出库单客户名称遮罩

出库单列表的打印 HTML（`buildOutboundDoc`）和 Word 导出（`build_outbound_word`）仅在生成文档时将客户名称去除首尾空白、保留前三个 Unicode 字符并追加 `***`。非空名称不足三个字符时保留现有字符并追加 `***`，空名称保持空白。列表、API 原始字段、扫码详情、验货单和持久数据均不变。


## 公告管理

独立入口 `/announcements`，详情 `/announcements/:documentId`。公告类别映射知识库根目录，每篇公告映射目录内文档。领域后端 `app/announcement`，前端 `views/announcement`。复用 KnowledgeEditor、私有图片、成员 ACL 与审批；知识库页面对业务托管库只读。

审批发布与 outbox 同事务；按图文顺序拆片，图片通过应用机器人私有 media_id 发送。表格转成逐行文字，超长文字分片；不提供像素级富文本排版保真。发送前重新开启事务并校验身份、成员指纹、版本和目标。sending 超时进入 uncertain，管理员核对后选择已送达、取消或重发；不得自动盲重发。钉钉回执表示接口接受，不代表所有群成员已读。

调度器单活：announcement dispatch 每 10 秒领取一个可执行分片，weekly 每分钟检查到期任务。默认北京时间周一 09:00，统计上周一零点至本周一零点；宕机恢复后补当期一份。每周唯一约束防重复。AI 从冻结发布版本选择有证据的原句，失败生成公告目录；草稿和撤回的普通发布不进入摘要，撤回事件列出原因。手动生成默认仅预览，定时任务自动入发送队列。重生成保留旧版历史；历史版本对比界面未纳入此版本。

配置 ANNOUNCEMENT_WORKER_ENABLED（默认 true）、ANNOUNCEMENT_PUBLIC_BASE_URL（默认 https://leshine.cloud）；库内群推送总开关默认关闭。使用企业应用机器人：系统 Settings 中需有同一应用的 DINGTALK_APP_KEY / DINGTALK_APP_SECRET，机器人须已加入目标群并开通发送消息及上传媒体权限，本页再填写 openConversationId/robotCode、真实执行账号、有效 AI 预设。群自定义机器人的 Webhook 属于另一种接入方式，不能填入群会话 ID。管理员在公告设置显式发送测试，核对图片可见后确认，再开启推送/周报。群成员应与公告阅读范围匹配；仍有需推送/历史已披露的发布公告或未结案投递时禁止切群。

单条公告的 push_dingtalk 随修订保存并在待审核期间冻结；API 默认 true 保留旧调用语义，UI 新建默认跟随总开关，编辑沿用修订选择。false 的修订仅站内发布，不需要群通道、不入即时投递及钉钉周报；周报发送前重验当前发布修订，避免旧摘要绕过关闭选择。审批仍保留发布事实并取消旧待发分片；历史即时消息或周报已发送/发送中/不确定时，撤回仍安排更正说明（发送仍受总开关控制）。迁移 185 接 184，只新增非空布尔列，历史回填 true；开发验证只用隔离 SQLite，生产升级须走统一部署入口。


## 发货扫描两端功能对齐（2026-09-20）

手机网页 `/shipping/scan` 与小程序 `pages/shipping/check/check` 的整单和产品明细均提供：拍照、相册照片、拍视频、相册视频；选择后自动上传，视频先压缩，压缩后不超过 100 MiB。至少一张照片才可提交，视频不替代照片；提交后只读，撤回后刷新继续编辑。

两端失败处理均保留待处理文件，可重试或确认放弃。小程序重试沿用同一文件与版本，上传请求编号配合后端防重复。待处理期间禁用新媒体、刷新和提交，异步回调校验页面批次，避免串单。小程序压缩阶段仅展示真实状态（原生 API 不提供进度回调），上传阶段使用 UploadTask 进度；网页维持浏览器压缩反馈和 Safari 激活失败兜底。文件只在当前页面生命周期内保留，不承诺关闭微信后恢复。

入口身份各自保持原设计：网页共用手机选择操作人，小程序使用已登录绑定人员。后续变更扫描业务能力时同时核对两端上述路径；平台 API 实现可以不同。回归入口：`node --test miniprogram/tests/shipping-media.test.js`，网页 `frontend/tests/shippingStation.test.mjs` 与 `compressInspectionVideo.test.mjs`，后端 `backend/tests/test_shipping_media_recall.py`。

发布需要后端 deploy 与微信小程序独立上传发布，deploy 不会自动发布微信版本；先后端、再小程序。本次不涉及数据库迁移。

## 临时战报海报与群推送

采用固定红金主题资产+Jinja模板+Playwright截图，运行时没有AI调用。海报与总览复用 battle_report 的只读订单集合和 Decimal 进度；工作日按明确日期列表、北京时间16:00累加。群机器人使用专用配置，不复用日报接收人或其他模块默认群。活动每天13:00/17:01分别发送团队及个人两张图；两图共享持久快照，各自状态保证部分成功后的重试不重复已成功图片。未知结果隔离为uncertain并由管理员人工核对。浏览器解析顺序：`BATTLE_REPORT_BROWSER_PATH` → Playwright Chromium → 本机 Chrome/Edge；失败提示区分浏览器缺失与渲染/字体问题。详见 [功能及部署说明](requirements/2026-09-22-battle-posters.md)。

## 客户工作台 v2（本地实现，尚未生产启用）

业务对象按「事项目标—行动执行—结果证据」分层。`CustomerWorkItem` 的八态入口在 `work_item_service`；行动完成只表示该轮动作发生，事项解决要检查目标类型的实时可见证据与全部必需源依赖。证据引用带内容修订哈希；新写入同事务引用使用数据库实际持久化时间精度，避免 MySQL 无小数秒字段回读后伪失效。来源撤回、事实内容改变或已结案必需依赖退回时保留旧历史，将当前结果标记待复核并冻结运行中的委派。`reverify` 对失效的必需行动创建同类型替代轮次、转移必要验收并审计旧新关系；不会把内部复核冒充原本的客户交付。询盘目标可以选择当前可见的真实消息；当前异常且最新的物流事件、已核对客户订单运单关联的维护计划生成交期异常事项，并锁定原始异常事件修订与运单依赖。业务员必须登记已决定方案和真实出站消息，消息须晚于本次异常；重开后须晚于本轮新事实。同会话较晚的客户入站回复、明确接受决定、必需行动及实际签收都成立才能解决，旧行动完成链不能绕过。方案或异常源证据撤回时旧结果进入待复核；可按新事实重开、核验、登记新方案，原异常源事件本身撤回则须终止旧目标并基于当前源事件建立新计划。普通物流提醒仍是维护目标，不被当作交期异常。转交客户后旧负责人委派停止，新主负责人沿原事项接手并核对未完成行动。普通行动继续原接口，PCW 行动写入要求幂等键及行动/事项/维护实例相应版本。

日计划使用北京业务日持久账本；首次入选之后完成不退额。源行动明确紧急或承诺到期单列；普通额度默认候选值见 `PCW_DAILY_ITEM_BUDGET`，投入业务使用前按实际样本回放。统一客户分层策略存于 `app/customer/customer_segment_policy.json`，当前 `candidate`：正式 `tier` 输出 unknown；既有商业批次中位数窗口仅供候选计算，原型的三单均值窗口不能进入正式口径。覆盖按客户相关账号范围验证真实适配器：OKKI `orders` 一次同步含明细，阿里 `inquiries` 含消息，WhatsApp 使用绑定账号水位。联系人同步或人工行动完成不能冒充商业订单与真实互动。未知订单覆盖、币种或样本不得补成零和沉睡客户。

Agent 委派只允许现有 customer_order_copilot 的只读准备型工具。readiness 同时检查开关、有效 Profile/模型预设和 Worker 配置，未满足时记录 blocked；claim、MCP 工具、产物写入和人工采纳重新检查当前授权、归属、来源与 generation。客户来源只读观察不在 MCP 的只读事务中写水位；调度与其他写边界持久化来源变化。`ambiguous` 代表外部副作用状态未知，目前没有原运行回执查询适配器，不自动重复投递。Agent Runtime 模型网关按北京自然日统计全平台日总预算（`AGENT_RUNTIME_DAILY_TOKEN_BUDGET` 默认 2,000,000），单次运行 Token 与步数上限取对应 Profile 的 `limits_json`（`max_total_tokens`、`max_steps`）。网关仅在两条收尾规则下切为不带工具并追加契约收尾指令的最后一步：(a) 已成功模型调用数加一达到 `max_steps`；(b) 带工具预估 `allowed_output <= 0`，但该 Run 已有服务端 `tool.succeeded` 事件且去掉工具后重算 `allowed_output > 0`（否则报 Token 预算已用尽）。

客户网站等服务资产只登记入口、用途、负责人和已知问题，复用受治理的 `CustomerAnnotation`。它不是客户身份凭据，也不会自动生成使用表现或订单效果。数据和启用门槛见 [实现记录](requirements/customer-workbench-v2-prototype/IMPLEMENTATION.md)。

### 2026-10-14 费用行变更与实物补验分开判定

`Other Items` 费用行的新增、修改或删除不代表实物变化，不触发整单照片失效、实物补拍或已提交检验自动撤回。同步仍完整验证并保存费用明细，费用与实物互换、真实实物变化及发货备注变化保持补验保护；已有未完成的补验要求和旧媒体失效标记不能因本次费用修改清除。判定同时核对变更前后名称，缺失身份或未知名称按实物保守处理。

该修复不自动恢复历史已打回检验、不代替质检人员提交，也不批量清除旧补验标记。历史费用误判须先按单核对同步前后实物、备注、当前镜像、检验版本与照片审计，获生产数据纠正授权后另行处理。

### 2026-10-19 明细重建后同型号旧照片自动沿用，变动后只强制整单照片

小满删除并重建同一产品明细时会给出行新的远端和本地明细 ID，旧实现只按远端身份判失效，导致同型号明细也要重拍，且旧照片绑定的本地明细已不存在，扫码页按当前明细分组时根本不渲染。同步计划现在在发送前快照旧本地↔远端明细身份；回读验证成功后按产品 ID＋SKU（缺失时名称、型号、单位）和数量做唯一一对一配对，把旧明细已有未失效照片改绑新明细并写 `media_carry_over` 审计，被沿用明细不再要求补拍；整单照片只在仍有未继承的实物变化或备注变化时失效。

同日按用户确认调整补验口径：变更/新增实物或备注变化后只强制一张当前有效的整单照片，明细照片改为可选，不再逐条写入 `required_recheck_ids`；历史事件里遗留的明细 ID 在扫码、提交和详情读取时统一收敛为 `__whole__`，旧明细照片仍按失效归档。费用行仍不要求照片。数量变化、同型号重复行、旧照片已失效、费用行或证据关联缺失时保持原失效规则；预览版本哈希排除本地关联快照，镜像在预览与发送之间追上不会触发无谓重预览。照片优先绑新本地明细 ID，镜像未追上时绑 `okki:<远端ID>`，扫码、详情和验货 PDF 读取时解析为当前本地明细 ID。该规则不追溯恢复历史已失效照片：历史单的旧照片只能按原审计保留归档。

## 内贸客户跟进（domestic_followup，246 迁移，本地实现未部署）

独立领域模块 `backend/app/domestic_followup/`，8 张新表（见 database.md），前端入口 `views/domestic_followup/FollowupWorkbench.vue`，客户管理列表行加「跟进」按钮跳转工作台并打开该客户时间线抽屉。规格见 [内贸客户跟进](requirements/2026-10-30-domestic-customer-followup.md)，交互原型见 [domestic-followup-prototype/index.html](requirements/domestic-followup-prototype/index.html)，实施计划见 [2026-10-30-domestic-customer-followup-phase1.md](superpowers/plans/2026-10-30-domestic-customer-followup-phase1.md)。

**核心口径**：
- 一次触达一条记录；业务员原文 `raw_text` 永不被 AI 覆盖；AI 只写 `ai_result`，业务员确认时才落实际跟进条目。
- 值域（状态变化/分类/沟通方式）维护在 `sys_dict` 的三个 type 里，AI 运行时注入到 prompt（红线 7）；后台加值即时生效，不改代码。
- 任务 `source_key` 唯一：`plan:<跟进ID>` / `item:<条目ID>` / `receipt:<客户>:<发货日>:<最小批次>`；收货回访批次靠 `ark_domestic_followup_task_shipments.shipment_id` 唯一保证每批次只提醒一次。
- 回访上线日 `receipt_launch_date` 在首次扫描时自动写入「今天 − 1」（首次扫描在部署次日 02:10，这样部署当天的发货也有回访），更早的发货不补提醒；想补提醒历史发货，改这项配置即可。
- **转交与紧急接收人按库里当前授权校验**（`visibility.holder_ids`，超管视同持有）：转交选人和转交目标须持有 `domestic_followup:write`；紧急接收人须持有 `domestic_followup:read_all`，否则配置保存被拒。
- **后台 AI/OCR 走独立线程池** `jobs.py`（`followup-ai`，上限 3）：路由在响应发出后才提交，不占 Starlette 共享线程池；前端轮询上限约 150 秒，到时仍 running 则提示从「我的草稿」继续。草稿持续 10 分钟无更新时间会被 `_recover_stale_ai` 标为失败。
- AI 相对日期（「明天」「下周三」）以跟进日 `followup_date` 为基准重算，补录旧聊天不会算错；prompt 背景同时给 `today` 和 `followup_date`。
- **旧归属联动**由 `event_hooks.py` 的 `before_flush` 监听处理，适用于尚无独立跟进责任的客户。三种情况：
  - **公海（None）→ 新归属**：该客户所有未完成的约定跟进、收货回访转给新归属人，不限原负责人（公海期间任务可能临时派给了发货经办人）。
  - **旧归属 → 新归属（转手）**：只把旧负责人名下未完成的约定跟进、收货回访改派给新负责人，不抢其他人自己承诺的约定跟进。
  - **旧归属 → 公海（释放）**：该客户所有未完成的约定跟进、收货回访置为 `cancelled`，`closed_reason="客户释放"`。
  - 异常/意见任务跟着条目处理人走，不跟客户走——三种情况都不动，因为问题已经发生，必须有人闭环。
  - **注册前提**：监听随 `app.domestic_followup.models` 被导入时注册。主应用和 scheduler 进程都经过 `routers.py` 导入，覆盖线上所有路径；只导入 `app.domestic` 的独立脚本改归属时，不会迁移待办。
  - **已知盲区**：`no_autoflush` 下查不到同一次 flush 里刚 `add`、还没 flush 的任务。业务上不存在「同一个 flush 里新建跟进任务又改客户归属」的路径，接受这个盲区。
- **客户流失态势与公海双钟（2026-11-13）**：规格 `docs/requirements/2026-11-13-followup-churn-ship/`。坑与约定：
  - 每天北京时间 00:10 统一检查是否释放。客户列表和下单页搜索只读；检查时可用余额大于 0 的客户保留当前归属，态势图按稳固统计。余额降至 0 或负数后，下次检查沿用原期限。
  - 释放口径只在 `app/domestic/public_sea.py`，释放任务和 `/stats/churn-map` 都调它；图上的「距释放 N 天」用 `release_day` 正向搜索自然月，与任务的 `effective <= months_ago(today)` 逐日等价（有逐日对拍测试）。不要在别处写「加 90 天」。
  - 旧 `_months_ago` 月末回退错到上上个月底（5-31 往前 1 月得 3-31），让判定在月末倒退一天；已改为目标月最后一天。
  - 自动释放没有操作人，跟进协作事件表 `actor_user_id` 非空，所以因跟进钟结束责任时不写协作事件，只靠分析事件表与待办「客户释放」留痕。
  - 近 30 天落海读 `domestic_decision.ownership_events.latest_releases`：事件表无时间索引，必须先给客户 ID 再查。
  - 前端 three.js 只在沉浸层动态加载；`vite.config.js` 的 manualChunks 必须把 three 拆成 `vendor-three`，否则会并进全站 vendor 包。条目位置由 `shipLayout` 原地更新（非响应式），给侧栏的选中项要每次时间变化重新拷贝快照。
- **时间线可读/可写分开判定**：客户时间线（`GET /customers/{id}/timeline`）按当前用户对该客户的数据范围分别判定可读和可写；不可读时隐藏发货事实和 AI 背景两块，只露跟进记录本身,避免越权用户拼出完整客户画像。
- **关闭待办时校验操作人**：`resolve_item` 只允许当前 `handler_user_id` 本人关闭异常/意见条目，否则 `PermissionError("无权处理该条目")`；转交（`transfer_item`）改变 `handler_user_id` 后处理权随之转移。
- 推送走发件箱表 `ark_domestic_followup_digests`，`(user_id, digest_date, kind, ref_key)` 唯一键防重；未绑定钉钉的人不重试。紧急异常接收人在配置 `urgent_receiver_user_ids` 里维护，不设则只记日志、不推送。
- **每日汇总补发**：`send_daily_digest_job` 在 09:00（mon-sat）正式发送，09:05 和 09:15 各跑一次同任务作为补发（钉钉抖动兜底），发件箱唯一键保证同人同日不会重复推送。
- **停用用户不收推送**：发送前按 `ark_users.is_active` 过滤接收人，已停用账号不生成推送记录。
- **AI 输出宽进**：解析结果走 schema 校验，坏字段只丢弃该字段，不整条拒绝；业务员确认前可见原始 `ai_result` 供核对/手改。
- 隐私：AI 调用 `snapshot_mode="metadata"`，日志不落聊天原文和截图；截图存 domestic 存储，读取走鉴权端点 `GET /attachments/{id}/file`。验收和演示**不得使用真实客户聊天截图**。

**前端录入与展示**：统计筛选使用 `OverviewMetricCard`；记录/异常表使用 `TableTools` 保存列显示与密度偏好。截图通过 `AppUpload` 选择、拖拽或点击区域后 Ctrl+V 上传（PNG/JPG/WebP，9 张，单张 10MB）；上传区以图片为准，文本框遇文字与图片混合剪贴板时保留正常文字粘贴。`useFollowupComposer.uploadAttachment` 是附件状态唯一写入入口，上传前同步占位，关闭/重开以代际令牌隔离旧响应；不使用 AppUpload 的 v-model 回写附件，避免并发完成覆盖状态。

**跟进总览（2026-11-04，本地实现）**：超级管理员或持有 `domestic_followup:read_all` 的用户默认进入「管理总览」，可按录入人、跟进日期、客户/内容查询所有已确认记录；其余用户入口为「跟进总览」，仍只返回原有归属/提成/本人录入/任务来源范围。权限只影响查询范围，不新增菜单权限。「我的记录」仍只查本人录入。录入人选项由当前可见记录派生，包含历史停用录入人，避免误用转交选人的写权限筛选。单条详情直接展示该记录完整原文、条目、下次计划和鉴权截图，客户时间线作为独立入口，避免时间线 100 条截断影响旧记录查看。

**已提交编辑（249 迁移，本地实现）**：write + 本人作者可改自己记录，super_admin 可改全部；read_all、跟进 admin 或客户归属均不额外授予编辑他人权。客户/作者/来源保持不变，修改原因必填；版本冲突须重新载入，网络结果不确定时冻结表单并重放相同请求，避免重复提交。已停用字典值可原样保留，只校验新增/变更值。前后记录与关联待办快照追加到 `ark_domestic_followup_revisions`；移除截图归档并保留历史鉴权访问。
- 未完成约定跟进原位更新，保留现负责人和未改日期时的手动顺延；清空下次日期取消待办。已结束任务不重开，仅显式新增/改变下次日期时创建新版计划任务。
- 条目 ID 保留，已转交处理人及处理结果不覆盖。移除未处理条目标为 withdrawn 并取消未完成任务；处理中/已处理条目禁止删除或切换仅记录，可更正描述。「仅记录」与待办互转只生成一张新的有效任务，已取消任务保留。
- 原记录关闭的回访和其他已完成任务保留，不重跑原提交时的关闭动作。修改不自动调用 AI 改写正文。
- 草稿与已提交编辑共用按精确主键顺序的附件锁，锁后重新校验归属；避免 OR 范围锁导致 InnoDB gap deadlock。紧急提醒在发送前重读/领取，编辑更新未发内容或取消提醒；已发送和在途通知不撤回。

**仅显示潜在客户**：工作台复选框统一传 `potential_only` 至待办、异常意见、我的记录、总览、录入人、计数及草稿提示，依据客户当前 lifecycle_status 为「潜在」过滤；不会扩展权限。切换即时清空旧范围数据并回第一页，忽略旧请求迟到结果；客户状态变更后，其历史跟进也跟随当前状态筛选。无客户的草稿在勾选时不展示，取消勾选可恢复。

**客户总览与接力协作（255 迁移）**：工作台默认显示客户总览，原跟进总览保留为跟进明细。客户按 ID 去重，成交和生命周期分别筛选，正式生效的有价业务订单优先。授权地区成员看到共享摘要，接手或成为协作人后按当前范围读取联系方式和沟通历史。发货仍沿用既有独立范围。接手事务锁定客户及当前责任，核对版本、在职资格和计划变化后统一保存负责人、待办和审计事件。现任责任独立于客户归属及提成，公海释放保留已经独立管理的待办。协调员按客户范围操作，配置范围另需跟进设置权限。负责人添加协作人可选全部在职、有读写权限的同事，不要求对方先在范围内；添加时同事务补客户级授权（标记来源，300 迁移），移除协作人或释放客户只撤回这条，交接接收人和重派对象仍须在范围内。旧记录可更正跟进日期及下次跟进日期，清空下次日期也会记录到修改历史。已管理客户通过新跟进或待办调整当前安排。日报领取时按最新待办重算消息。详见[定稿](requirements/2026-11-09-domestic-followup-collaboration.md)。

**跟进闭环（267–270，2026-11-16 本地实现）**：设计、交互与验收入口为[客户跟进闭环](requirements/2026-11-16-followup-closed-loop/README.md)。
- 模板只在保存时新增版本，准备卡和历史记录始终按当时版本读取；生产迁移 267 只补不存在的 T01–T10 v1，后台修改不会回写迁移种子。
- 下一步只有原文可核对且有日期的客户约定默认勾选；我方承诺仅提示建议采纳，截图、事件、我方计划和 AI 建议均不默认生成任务。主下一步沿用 `plan` 保持统计口径，其余 `action` 只能人工填写说明后完成或取消，不能被新跟进或编辑悄悄关闭。
- 核对 AI 草稿时，有下一步候选就按勾选项校验和提交。旧格式的单条计划只在没有候选时生效。确认保存按钮置灰时，页脚会显示当前的阻塞原因。
- 准备卡读权限实时判定：当前主要跟进人可读全部，作者必须仍在客户范围内；第三人及失去范围的原作者均不可读。策略输入按作者当时范围裁剪，拒绝和紧急售后的 mode 由后端全量状态强制，不能靠模型放宽；证据 ID/版本、数字白名单、模板时长和 avoid 均服务端复核。
- 准备卡只在确认记录时加锁绑定；重复绑定不阻断记录本身，而是解除并返回 warning。未使用卡在归属变化或超过 14 天时收口；普通与托管客户的交接、释放路径均覆盖。
- 引导录入保留四类事实与逐条出处。说话人不明或出处不匹配会降为待确认；截图始终标转写待核。AI 只填模板允许的字段和空答案，手选 `evidence_kind` 不被覆盖，旧记录性质为空显示未分类。
- AI 整理按本轮完整对话判断异常意见是否还需处理。报价或规格异议已有具体解释、且未见待办或持续异议时，出处能在本轮原文或对应截图转写中匹配的条目预勾选「仅记录，不跟进」，同时保留客户异议和处理原句。仍有待办、客户继续追问或出处无法匹配时保留待办默认选项。该规则随每次整理注入，已确认记录可在异常意见页处理。
- 截图保存原图，上传响应返回后由 RapidOCR 在本机转写。超长截图保留宽度纵向切片，合并重叠区域文字，能判断的对话标记左右侧。AI 整理先等待转写，再按附件顺序提交转写及业务员原文，引用只和对应手填原文、已保存转写核对。部分无法识别时仍整理可读内容，并在相应截图下提示核对原图。
- AI 整理在截断、无效 JSON 或临时 HTTP 错误时保留一次重试，遵循 Retry-After 和 120 秒总时限。整理失败时保留业务员原文、已经识别的文字和原图。前端按截图数量增加草稿轮询时间。
- 生产已有 `domestic_followup_parse` preset 不会因 `seed_ai.py` 改动而更新；上线前须单独走授权的后台 preset 版本更新与回退流程，不能假设 bootstrap 会 upsert。

**已知未做 / 一期简化**（二期评估前不要求补齐）：
- 列表与时间线有 N+1 查询（100 条约 400 次查询），一期数据量可接受。
- 未绑定（上传后未确认）的附件对应物理文件不清理，靠每人 24 小时 30 张上传上限兜底。
- AI 整理中前端显示骨架屏 + 一句耗时提示，不是分阶段进度条（后端没有分阶段进度，假进度条不如骨架屏诚实）。
- 时间线通过截图按钮打开原图。整理核对页按截图展示转写和识别提示。
- 待办页仍只按类型计数卡筛选；跟进总览已支持录入人、日期和客户/内容查询。
- 决策台画像接入、小程序/微信 Agent 录入、历史 Excel 导入三项留到二期（规格第七节）。


## AI 接入管理动态配置（2026-11-09）

- AI 生图目录从 Preset 实时读取，取消型号枚举及 TeamRouter/Openlux 域名绑定。已有 `design_image_generation` / `design_image_generation_*` 自动归入目录；其他预设勾选「在 AI 生图中使用」写入 `parameters.studio.enabled=true`，设 false 从目录移除。只允许启用、未删除的 direct/OpenAI、HTTPS 和有效认证配置。凭据及安全下载校验仍留在服务端。
- `studio.label` 控制名称；`studio.sizes/qualities` 控制选项，根层 `size/quality` 控制默认值（必须在列表中，否则取首项）。客户端本轮选择覆盖默认。`api_style=images/chat` 决定调用协议；`size_parameter=aspect_ratio` 将尺寸或比例转成 `W:H`，配置阶段校验格式。`max_reference_images` 为 0～5，可限制纯文生成或参考图数量。
- `request_parameters` 放供应商扩展参数，Images 编辑的对象/数组按 JSON 字符串写入 multipart；不能覆盖模型、消息、提示词、图像输入、工具、stream 或 n。管理元数据不发给模型；文本流和非流共用参数提取。Anthropic max_tokens 和响应图片格式使用合并后的有效值，编辑摘参重试使用最终请求格式。Studio 单任务只接受单张非流式结果。
- 直连北京火山方舟的 Seedream 5.5 使用同一个 JSON `images/generations` 端点处理文生图和参考图编辑。工作台尺寸继续透传，生成质量使用上游默认值。预设可在 `request_parameters` 配置 `background: "transparent"` 与 `output_format: "png"`；默认接收 `b64_json`，显式使用 `url` 时仍需配置实际的 `download_hosts`。
- 方案对话和客户生图不再检查固定型号。OCR、知识 AI、展会、翻译等原有业务仍按自己的预设名调用统一 facade；保留业务输出结构、Agent 工具/预算、对外 Gateway 文本参数白名单，不把换型号等同于供应商自动支持新协议。Agent 允许的参数仍服从 Profile 上限；Gateway 可识别管理元数据和嵌套的受允许文本参数。
- 不再于启动时自动改写已存在的 TeamRouter 地址或发票截图预设模型；种子缺失初始化继续工作。历史提示词升级的原有签名保护保持不变。换型号保留业务预设名；新建任意名称并不会自动重绑已有业务。
- 新请求用当前配置；排队图片任务继续校验配置指纹，漂移明确失败而非无声换模型。重试是新请求，使用同一预设的当前配置。预设参数 JSON 非法时禁止保存，不再清空原参数。
- 运行时的预设名、型号和供应商绑定在 AI 接入管理维护。代码中的业务归属登记在 `app.ai.feature_catalog`。直连结构化请求的专用参数由 `app.ai.preset_config` 按供应商域名与型号匹配。后端提交验证暂存代码、内存库和供应商样例，覆盖目录、请求、正常和截断响应。可从 `backend` 运行 `python -m unittest discover -s tests/contracts -p test_ai_preset_contract.py`。准备好装有 `backend/requirements.txt` 的后端虚拟环境。门禁新版本合入主分支后需从主目录执行 `python scripts/git_hooks.py install`。
- 后台管理保存会校验配置字段。离线契约通过相同的新增及修改接口验证自定义生图和聊天预设换型号，覆盖更新后的目录或请求。实际后台记录可直接修改，Git 按暂存代码触发，无法枚举生产数据库记录或推断供应商的实际返回。换到新协议时，将已脱敏的配置和响应样例加入契约即可在隔离环境验证。
- 完整配置示例、覆盖范围与验证记录见 [交付记录](reports/2026-11-09-ai-runtime-configuration.md)。


### AI 运行配置维护（2026-11-09）

提供商运行参数已迁入 `runtime_config`，预设可用 `transport` 覆盖；图片/知识库的指纹与冻结配置必须包含新增的实际调用字段。图片摘参重试与网络重试共用尝试次数预算，异常计数累计此前已发请求。知识库校验指纹后冻结同一份配置供正文及语义核验使用，租约按该快照的有效超时延长。生图系统提示词现会参与生成/编辑请求并纳入指纹。启动种子只创建缺失配置，不再覆写已有提示词。运维迁移约束与前台字段见 [参数维护交付报告](reports/2026-11-09-ai-admin-settings.md)。


## 项目雷达一期候选（2026-11-11，未部署）

- 领域模块 `backend/app/project_radar/` 分为 ingest / resolve / fetcher / scan / analysis / classify / digest / dingtalk_inbound / dingtalk_sender，Web 与钉钉共用持久任务。全局目标与个人订阅分表，个人 `remark`、状态和 `overrides` 不共享。
- 外部事实仅取 GitHub/网页数据源；AI preset 为 `ark_project_radar_analyze`、`ark_project_radar_update_classify`，类型与方舟模块在运行时从 `sys_dict` 注入 user message。两个 preset 默认关闭，启用前在 AI 接入管理配置模型。
- 扫描只认 Release/tag/changelog/RSS/追踪页文本差异，提交与 Star 不生成更新、不调用 AI。普通关注只推关键，重点推关键+普通，普通更新 7 天冷却，已采用只推破坏性与安全，静默不推。每人每天一条早报由数据库唯一约束保证。
- 抓取统一走 `app/core/public_fetch.py` 与既有 `_validate_public_url/_validate_peer`，每跳重定向复验，限 5 跳、5MB、15 秒；代理与 GitHub token 走 Settings。失败进入 `ark_project_radar_scan_run` 和现有 APScheduler `ark_job_runs`，不等于“今日无更新”。
- GitHub 的仓库或 Release 条件请求返回 HTTP 304 时保留已知版本、更新时间和 ETag。定时扫描可跳过未变化的内容，手动重新分析仍读取 README 并生成解读。
- 网站主线路遇到 DNS、传输故障或 HTTP 403、408、5xx 时，可经配置的新加坡 SSH 通道补抓一次，适用于收录、重新分析和追踪页。部署与验收见[新加坡网站抓取](../deploy/README.md#项目雷达新加坡网站抓取)。
- 项目解读、线索名称提取和更新复核在模型传输超时后自动重试一次。两次调用各有 AI 日志，重试继续使用同一预设和输入。扫描的 AI 日志与项目更新使用独立事务。
- 钉钉 Stream 侧车在 `deploy/project-radar-bot/`，只转发，不持数据库凭据。机器入站 token 与详情签名密钥独立配置；公开详情仅 24 小时绑定本人单订阅的只读数据。
- 真实钉钉收发、GitHub/X 网络与代理、20 条线索样本和生产 MySQL 迁移尚未验收。agent 兜底、GitHub Star、MCP、AI 工具速递联动、团队共享仍属二期，不在本次完成声明内。
