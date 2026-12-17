# 莱莎方舟平台 架构说明

本文维护结构与数据流；运行版本、迁移完成情况和业务开放范围统一见[交接文档](handoff.md)，不以源码存在推定生产已启用。

## WhatsApp AI 消息助手

聊天页提交北京时间范围 → 服务端当前正文/外发许可检查、完整范围容量检查与幂等入库 → FastAPI同步BackgroundTask在线程内自建Session → 按对象检索本人可读发布知识 → 完整消息分段分析并合并 → 当前消息hash/授权版本/知识ACL及修订复验 → 发布请求人私有报告。消息引用在模型传输中使用短ID，最终映射回稳定方舟UID，避免长历史引用膨胀。

模型统一走AI facade、独立 `whatsapp_message_assistant` 可配置预设，日志metadata-only；不执行聊天内指令，模型引用必须在输入集合。运行进度持久化，原始聊天/模型中间结果不入运行manifest；最终结果、清单在助手内保存。读取和勾选也重验来源。运行是进程内后台任务，进程退出不自动恢复或再次调用模型；900秒默认截止后释放活动槽，由员工明确新建分析。

## WhatsApp Baileys 接入（2026-10-13）

独立 Connector 以每号 Baileys Socket 接收事件，认证和规范当前投影保存在单主机加密 SQLite；engine 时钟、单调 fencing token 和 CAS 保护凭据与事件提交。变更记录只存对象指针，编辑/撤回不在队列复制旧正文。方舟按持久 sequence 每 5 秒消费，标准消息、来源映射、既有客户投影与 checkpoint 原子提交。

业务 account_uid 保持稳定。原文范围、CRM 共享与已有 AI 外发独立授权；管理权只提供运行元数据。实时员工状态和 consent/generation 在 Socket、feed、消费、正文读取和 AI 执行前后复查。普通号协议与历史可得性仍受上游影响；单主机实现不能作为多主机分布式租约。现有翻译扩展保持独立设备链路。详见 [实施说明](requirements/2026-10-13-whatsapp-baileys.md)。

> 2026-09-26 Agent 拓扑更新：OpenClaw、钉钉群监听、客户/库存/物流/社媒 MCP、中继、OKKI 与 Shopify 配套同步统一运行在北京 `154.8.205.162`，公网入口为 `leshine.cloud`。新加坡只转发旧 Agent URL，实例与业务调度均已退役；办公室/方舟后端归属不变。后续 Agent 服务同样部署北京，详见 [部署约定](../deploy/agent-cloud-migration.md)。

## 云存储结构（2026-10-10 核对）

公网文件经北京应用接入LighthouseCOS；办公室手机检验保持局域网直达办公室，原件落盘并fsync后，在同一业务事务登记持久同步队列，由实例自己的worker上传并回读SHA256验证。数据库仅保存引用、权限和同步状态。公网中转并不改变仍由办公室负责的业务控制API；各域Nginx切换需逐项验收。

读取采用有容量上限的本机缓存，文件响应持有跨进程租约，防止下载期间被淘汰。应用鉴权后才读取私有对象；短时签名只用于允许的下载流程。LighthouseCOS现场CORS/OPTIONS受限，当前实施不依赖浏览器直传或cosfs挂载。

色块工作台的R2接口通过服务端适配器访问同机FastAPI存储网关，稳定逻辑键由SQL别名映射到COS不可变对象。R2仅继续承载未完成分片及重试回执；完成操作在SQL内幂等，避免旧上传重试覆盖新版文件。已有D1业务引用不变。

北京现已启用 21 个 COS 领域；内贸凭证的历史 COS 引用已现场验证。COS 对象归属与业务 API 执行归属分别核验，启用 COS 不代表旧 Nginx 转发已撤除。生产状态、迁移进度和阻塞维护在 `docs/handoff.md`；逐域路由证据见[附件审计](reports/2026-10-10-attachment-routing-audit.md)。

> **版本**：v1.0  
> **整理日期**：2026-10-13；各专题的核验日期与范围以正文为准
> **目标读者**：技术接手人、新后端开发

## 系统概览

莱莎方舟平台是企业内部综合中台，采用 FastAPI + Vue 3 的模块化单体。业务覆盖提成/薪资、发票/回款、外贸与内贸生产履约、备货、售后、物流、设计/素材/发色、生图/AI 对话、展会/名片、客户经营、知识库、培训、报表与集成运维；PM 协作站、客户门户和小程序具有各自的入口与鉴权边界。当前模块与页面注册分别以 `backend/app/routers.py`、`frontend/src/config/navigation.js` 为准；[2026-09-06 平台审查](requirements/2026-09-06-platform-audit.md)保留当时覆盖范围，不代表当前完整清单。

> 「内贸」在本仓库有两个不相干的含义，别混：**内贸品牌**指展会试戴用的「莱莎健康假发」品牌线；**内贸订单管理**（`app/domestic/`）指国内订单的下单与按数量拆批报工。

2026-09-06本地审查保留模块化单体与现有领域service边界，重点修复中央请求状态、路线引用/查询、连接器鉴权与读取超时。主站API client统一登记在`clients.js`；PM保留独立身份体系。WhatsApp Connector缺密钥必须启动失败，默认只监听本机。当次验证范围见上述历史审查报告；后续发布状态以[交接文档](handoff.md)及对应发布证据为准，不从历史“本地完成”推断当前线上状态。

### 部署架构

2026-11-13 办公室公网主入口已切到北京；原新加坡 FRP 通道保留供旧客户端与人工回退。PM/hair/video/outreach 的独立站点归属不随本次主站入口迁移改变。办公室内网地址与 DNS 条件见[换址说明](../deploy/office-lan-address-change.md)，各服务实时状态仍需在发布前核验。

```text
公司内网 → lan.leshine.cloud / Caddy :443 → 办公室 CommissionSystem :8001
leshine.cloud / www → 北京 Nginx → 普通 API / 平台 MCP：北京 ark-backend :8001
                               → 回款 / 验货 / WhatsApp / 设计图片：127.0.0.1:8002 → SSH 反向隧道 → 办公室 :8001
leshine.work / pm.leshine.work → 新加坡 Nginx + frps :8002 → 办公室 :8001（保留）
media.leshine.cloud / hair.leshine.cloud → 北京既有站点
hair.leshine.work / video.leshine.work / outreach.leshine.work → 新加坡既有独立站点
color-guide.leshine.cloud / color-guide.leshine.work → 北京 / 新加坡各自的选色工具静态站，独立发布
所有方舟后端 → 同一北京 RDS commission_db / lsordertest
```

办公室 `ArkOfficeBeijingTunnel` 由 NSSM 管理、自动重连；独立密钥只保存在办公室。北京专用 SSH 账号只允许上述回环远端转发，禁止 shell/PTY/本地转发/agent 转发。路由保留原鉴权、上传大小、禁缓存和禁止自动重试写请求；验货出库列表/打印资料继续交北京8001。数据库和业务文件不搬迁，Scheduler 单活位置不变。配置与回退见[办公室公网入口](../deploy/office-beijing-ingress.md)。

- 北京与办公室应用、主站和 PM 等受管静态制品均通过统一发布入口；当前固定版本及终端未发布项以 handoff 最新记录为准。
- 代码发布入口为 `deploy/deploy.bat`，先在候选 worktree 构建，再按 SHA-256 只传变化文件。共享数据库每轮核对一次目标版本，云节点不单独重复迁移。运行细节见 [部署说明](../deploy/README.md)。
- Windows 桌面更新中心通过现有 SSH 连接办公室，辅助 worker 在 `.deploy_state/desktop/` 持久化逐次任务，并调用同一 `deploy.bat`。桌面仅承担自检、候选确认、进度和诊断，不持有生产数据库凭据、不创建远程 HTTP 管理服务。组件成功由运行中的部署器关联 run id 事件与退出码证明；客户端断线后重新读取原任务。构建及接入条件见 [桌面程序说明](../deploy/desktop/README.md)，实际接入状态以 handoff 为准。
- COS 文件已按领域纳管；本机原件目录和缓存目录不能代表最终存储归属。在历史对象、登录/签名、后台处理及出货异步转存依赖验证前，不能把全部业务 API 无差别切到北京。
- 办公室 NSSM 管理 `CommissionSystem`、`WhatsAppConnector`、`ArkOfficeBeijingTunnel`；新加坡保留 frps 和独立站点，Agent、中继、MCP 和配套同步按[北京迁移约定](../deploy/agent-cloud-migration.md)登记，已迁北京的服务不在新加坡重启。完整登记与未纳管项见 [platforms.json](../deploy/platforms.json)。
- 已有主域、发型 `.cloud`、素材 `.cloud`、中继 `.work` 的证书已修复并接入自动续期；新加坡 PM/hair/video 沿用既有自动续期。
- hair 的历史源码位置是亮哥 Downloads 下「莱莎16款明星发型静态网页」，本机两个历史路径均未找到。两机已上线副本仍保留，内容变更前需找回并确认权威源码。video 同样尚未纳入本仓库源码发布；不以任一临时副本冒充权威源。

完整功能盘点、地域测速和目标部署结构见 [部署调整方案](requirements/2026-09-05-deployment-adjustment-plan.md)，实际落地与阻断见 [实施记录](requirements/2026-09-05-deployment-adjustment-implementation.md)。

**充值凭证归属（2026-10-10，两站已激活）**：凭证原件在共享 COS。9 月本地文件时期留下的 `.cloud → .work → 办公室` 专项路由造成新加坡磁盘满时充值 500，现已撤除。`.cloud` 两个 API 直接交北京后端，`.work` 保持办公室后端；各自执行原有鉴权、幂等和审核规则，通过同一 COS 逻辑键读取私有凭证。上传/下载关闭 Nginx 请求与响应 buffering，原有其他业务路由保留。切换时 81 个历史凭证 HEAD、3 次下载校验通过，匿名大请求及日志确认 cloud 不再经过新加坡；真实业务提交由用户正常操作验收。配置、准备/切换和恢复入口见 [部署说明](../deploy/README.md#充值凭证使用共享-cos)。

## 技术栈

| 层级 | 技术选型 | 说明 |
|------|----------|------|
| 后端框架 | Python 3.12 + FastAPI | 异步 API，OpenAPI 文档自动生成 |
| ORM | SQLAlchemy 2.0 | 迁移工具 Alembic |
| 前端框架 | Vue 3 (Composition API) | 构建工具 Vite 5 |
| UI 组件库 | Element Plus | - |
| 数据库 | 腾讯云 RDS MySQL 8.0 | 双库：`commission_db`（读写）+ `lsordertest`（只读） |
| 定时任务 | APScheduler | 开关与时区由 Settings 控制，任务由 registry 注册；实际任务与单活实例以运行与自动化中心和部署登记为准 |
| 特殊依赖 | colour-science | 色彩计算（LAB/ΔE2000） |
| 特殊依赖 | OpenCV | 图片主色提取 |
| 特殊依赖 | python-docx | Word 导出（延迟导入） |
| 部署 | Windows Server + NSSM | 服务托管 |

## 后端模块结构

新增领域沿用同一注册入口：`app/receipt/`负责方舟回款/凭证与小满发送状态，`app/announcement/`负责公告/周报及知识库关联；接口和表结构分别维护在[API参考](api-reference.md)和[数据库参考](database.md)，此处不重复清单。

后端分**共享层**和**领域模块**两种组织方式：

### 共享层（提成相关老模块）

- `app/core/` — 配置、数据库连接
- `app/models/` — ORM 模型
- `app/schemas/` — Pydantic 验证模型
- `app/api/` — 路由
- `app/services/` — 业务逻辑

### 领域模块（新模块）

每个领域目录自包含 `router.py` `models.py` `schemas.py` `service.py`（facade，re-export 子模块函数）：

- `app/auth/` — 认证 & RBAC
- `app/customer/` — 统一客户域（公司/商业账户主档、身份解析、事实证据、档案编译、归属、提案、机会和行动查询）；所有客户消费者以 `customer_id` 读取方舟，不直读 OKKI/阿里/网页来源
- `app/sales_automation/` — 获客生产端（目标画像、搜索任务、公海背调、资格审核和受控 Agent 租约写入）；只负责把外部信源事实化后写入客户域，不维护第二套客户主档
- `app/design/` — 设计预约（service.py facade + 子模块：audit_log / request / schedule / stats / import_service + notifications.py 钉钉通知）
- `app/system/` — 系统字典
- `app/dingtalk/` — 钉钉集成
- `app/whatsapp/` — WhatsApp 同步（router/models/schemas/service + connector_client + scheduler）
- `app/ai/` — AI 接入（service.py facade + provider / preset / call / log_service + keyring / http_client）
- `app/customer_image/` — 客户产品效果图门户（内部 RBAC 管理 + 邀请令牌公开 API + 产品稳定素材/多 reference + 幂等额度提交 + lease worker + 30 天邀请素材清理）；只复用 `app/ai/image_job_runtime.py` 的 Provider 执行、图片下载和用量/错误分类，不依赖内部 `design_image` 会话模型
- `app/insight/` — 方舟洞见（service.py facade + sources / reports / item / collector / intelligence；机会与雷达服务继续承载规则计算，但 ORM 主档统一使用 `app/customer/models.py`）
- `app/stock/` — 备货管理（service.py facade + constants / sku_query / overview / safety / daily_report_service / production_cart_service / production_order_service）
- `app/tracking/` — 物流跟踪（router + shipment / upload / ocr / polling / staging / daily_report / push_service + carriers/ + status.py）
- `app/asset/` — 素材管理（router/models/schemas/service facade + analyze / batch / stats / tag / favorite / asset_service / folder_upload_service；标签体系定义 `taxonomy_def.py` 是唯一真相源，色系派生规则 `color_rules.py`；11 维正交标签体系 2026-07-22 切换，078 迁移，专题见 `docs/module-notes.md`）
- `app/color/` — 发色数字化（router/models/schemas/service facade + palette / blend / calc / trend / swatch / social_extract）
- `app/production/` — 生产报工（router/models/schemas/service facade + process / route / binding / report / dashboard_service）
- `app/report/` — 报表中心（router/models/schemas/data_service / category_service / docx_export）
- `app/governance/` — 数据概念治理（router/models/schemas/service facade + concept / relationship / changelog / import_service）
- `app/invoice/` — 订单发票管理（router/models/schemas/service + product_service / export_service / xiaoman_service）
- `app/expo/` — 展会 AI 试戴（router/models/schemas/service + matching 规则匹配引擎 + ai_pipeline 三管线（面容分析/效果图合成/双轨话术）+ script_service 话术卡库；合成双入口 mode=tryon 换发（单选发型 + 发色库色板图三图合成 + 可选生成场景 `TRYON_SCENES` 原景/居家/办公/聚会）/ scene 佩戴实拍生成场景大片（跳过分析，场景清单 `ai_pipeline.SCENES` 服务端硬编码）；参考图送模型前统一压缩（最长边 1280）；pending/generating 卡死看门狗读取时自愈；匹配权重 `config/expo_matching.yaml`（主推 must_recommend 置顶 2026-07-13 起、至臻锚点只换非主推位、性别过滤全灭自动降级）；设计文档 `docs/requirements/2026-07-03-expo-ai-wig-tryon.md`）
- `app/mini/` — 微信小程序端（router/service/auth/schemas — 扫码报工/历史/总览/撤销/登录绑定）
- `app/training/` — 培训速递（router/models/schemas/service + push_service 钉钉推送；参训人自助发布 + AI 提炼草稿（文字/图片/PDF 多模态）+ 发布必填分区校验，075 迁移，2026-07-18 合入）
- `app/pm/` — PM 项目资料协作站（**独立 HMAC 门牌鉴权，不接平台 RBAC**；材料/版本/版本评论/任务/动态审计 + AI 差异管线，076 迁移；前端为 `frontend-pm/` 独立应用，2026-07-18 合入，版本评论 2026-07-19）
- `app/mcp/` — MCP 网关（FastMCP streamable HTTP，`mount("/mcp")`；含统一客户 9 个只读工具；**个人 opaque token 鉴权**，解析出与登录 JWT 一致的 claims，继续执行领域 service 的权限、分类和数据范围；客户 Agent 不能借 MCP 绕过方舟或直接写外部来源。接入说明 `docs/mcp-tracking-integration.md`）
- `app/operations/` — 运行与自动化中心（实例/任务/外部服务状态；任务结果、控制审计和暂停策略落库；跨服务器实例以服务+实例 claim 机器凭证主动心跳；`operations:read/admin` 分权，控制权限仅显式授予，不保存 root 凭证、不提供任意远程命令）
- `app/domestic_followup/` — 内贸客户跟进（router/models/schemas + followup_service / task_service / ai_parse_service / attachment_service / config_service / dict_service / receipt_service / visibility / event_hooks；8 张新表，246 迁移，本地实现未部署）；AI 整理走 `app.ai.service` facade，归属变化由 `event_hooks.py` 的 `before_flush` 监听统一处理，内贸主模块 `app/domestic/` 不感知；专题见 `docs/module-notes.md`

## 前端结构

```
frontend/src/
├── api/           # Axios 请求封装（createApiClient factory + clients.js 集中导出）
├── stores/        # Pinia stores（auth 全局状态）
├── config/        # navigation.js — 路由 + 菜单单一来源
├── views/         # 页面组件（按领域分目录，大页面拆 composables/use*.js + components/*.vue）
├── router/        # Vue Router（从 navigation.js 生成 + 登录守卫 + 权限校验）
├── composables/   # 共享 composable（useTableMaxHeight, useTableSort）
├── components/    # 共享组件（WorldMapCanvas, WelcomeModal）
├── styles/        # 设计 token、全局样式（tokens.css 单一真相源）
└── utils/         # 工具函数
```

**API client 规则**：所有 API 模块从 `clients.js` 取，禁止新建 axios 实例（`auth.js` 是唯一例外）。

**客户生图双入口**：内部管理页仍使用方舟 JWT 和 `customer_image:read/write/admin`；外部 `/create/{invite-token}` 在首次导航后立即把 token 捕获到当前标签页 `sessionStorage` 并把地址替换为 `/create`。公开 client 只注入 `Authorization: Invite ...`，不会携带方舟 Bearer，也不会在 401 时跳转内部登录。产品、LOGO、结果和任务历史都以邀请为唯一数据边界；公开响应不得出现 hidden prompt、Provider/config、计价、token hash 或存储路径。

**frontend-pm/**：PM 协作站独立前端应用（自研设计系统，无 Element Plus，与主站互不引用）；构建与 SCP 同步已入 `deploy.bat`。双入口（2026-07-21 起）：外网 pm.leshine.work（云 Nginx 静态直出 `dist/` + frp 反代 API），内网 `http://192.168.101.193:8001/pm/`（本机后端托管 `dist-lan/`，base=/pm/ 构建，大文件上传绕开隧道；`bootstrap/static_files.py::_mount_pm_lan_entry`）。

## 数据库设计

### 双库架构

- **提成库 `commission_db`**：读写，存放提成系统自有数据
- **业务库 `lsordertest`**：只读，跨库查询订单/回款原始数据
- 两库在同一 RDS 实例，通过库名前缀跨库访问
- 应用运行账号固定为 `ark_app`：对 `commission_db.*` 仅有 DML，对 `lsordertest.*` 有 `SELECT`；业务镜像唯一写例外是管理员回款日期修复对 `okki_receipts.collection_date` 的受审计列级 `UPDATE`。`root` 只用于受控迁移/维护，不运行后端。登录会读取 `lsordertest.user_rel_team`，因此仅验证 `commission_db.alembic_version` 不能代表运行权限完整。

### 核心表（commission_db）

| 表名 | 用途 | 关键字段 |
|------|------|----------|
| `sys_dict` | 系统字典 | `(type, code)` 唯一索引 |
| `ark_users` | 用户表 | `dingtalk_id`, `wx_id`（微信 FromUserName） |
| `ark_roles` | 角色表 | - |
| `ark_permissions` | 权限表 | `code` 唯一；046 起含 kind/is_legacy/sort 元数据 |
| `ark_permission_audit` | 角色权限变更审计 | added_codes/removed_codes JSON（046 迁移） |
| `ark_user_roles` | 用户-角色关联 | - |
| `ark_role_permissions` | 角色-权限关联 | - |
| `shipment_tracking` | 运单跟踪 | `waybill_no` 唯一，`unified_status`, `last_pushed_status` |
| `ark_short_links` | 短链记录 | `short_code` 唯一 |
| `design_schedule_request` | 设计预约申请 | `shoot_type` 逗号分隔多选 |
| `design_schedule_task` | 设计排期任务 | - |
| `ark_ai_providers` | AI 提供商 | `api_key` 加密存储 |
| `ark_ai_presets` | AI 预设 | `preset_name` 唯一 |
| `ark_insight_sources` | 洞见信源 | `source_type`, `keywords` JSON |
| `ark_insight_items` | 情报条目 | `credibility_score` 1-5 |
| `ark_customer_accounts` | 统一客户主档 | `customer_code` 唯一；公司名可空，身份状态与关系阶段分离 |
| `ark_customer_profile_versions` | 可迭代客户档案 | `(customer_id, version_no)` 唯一，保存事实/证据引用和编译策略 |
| `ark_customer_opportunities` | 客户机会 | 非空 `customer_id`，阶段变化与不可变事件同事务写入 |
| `ark_customer_actions` | 经营雷达行动 | 非空 `customer_id`、档案版本和事实证据；用户结果不会被规则刷新覆盖 |
| `ark_production_orders` | 生产订单主表 | `order_no` 唯一，`delete_flag` 软删 |
| `ark_production_order_items` | 生产订单明细 | `order_id` FK CASCADE |
| `process` | 工序基础表 | `name` 唯一 |
| `process_route` | 工序路线 | `name` 唯一 |
| `product_process_route` | 产品路线绑定 | `product_id` 唯一 |
| `order_product_process_progress` | 工序进度 | `order_product_id` FK CASCADE |
| `ark_assets` | 素材主表 | `file_hash` + `tag_fingerprint` 去重 |
| `ark_tag_dimensions` | 标签维度 | `dim_key` 唯一 |
| `ark_color_palette` | 基础色号 | `industry_code` 唯一 |
| `ark_whatsapp_accounts` | WhatsApp 账号 | `account_uid` 唯一 |
| `data_concepts` | 数据概念 | `id` VARCHAR(64) 语义化业务 ID |
| `ark_report_templates` | 报表模板 | `report_code` 唯一 |
| `commission_batch_feedback` | 提成批次反馈 | `batch_id` FK, `ark_user_id` |
| `commission_batch_confirmation` | 提成批次确认 | `(batch_id, ark_user_id)` 唯一 |
| `ark_invoices` | 订单发票主表 | `invoice_no` 唯一, `customer_id`, `status`, OKKI 推单状态与三业务标记 |
| `ark_invoice_items` | 发票明细 | `invoice_id` FK CASCADE, `xiaoman_unique_id` OKKI 行号 |
| `ark_custom_products` 等发票域 6 表 | 非标沉淀/价格矩阵/客户规则/同步日志/推单设置 | 见 database.md 订单发票节（044/049/066/068） |
| `ark_expo_customers` | 展会试戴客户 | `consent_at` 非空才允许存照片 |
| `ark_expo_wigs` | 试戴发型库 | `model_no` 唯一, `series`(classic/zhizhen), `fit_tags` JSON |
| `ark_expo_hair_colors` | 试戴发色库 | `code` 唯一, `swatch_path` 色板图随合成送模型, `color_description` 喂 prompt（048） |
| `ark_expo_scripts` | 话术卡库 | 营销文档结构化落点, 写入时禁用词校验 |
| `ark_expo_sessions` | 试戴会话 | `mode`(tryon/scene) 双入口, `analysis_json.internal` 仅销售端可见 |
| `ark_expo_results` | 试戴效果图 | `wig_id` 可空(scene), `hair_color_json` 发色快照, `scene_json` 场景快照, `short_code` 分享短码, `reaction`(loved/soso) |
| `ark_expo_feedback` | 销售反馈 | `intent_level`(A/B/C/D) 直通客户机会台口径 |
| `ark_training_digests` 等培训域 3 表 | 培训速递（主表/附件/有用反馈） | 见 database.md 培训速递节（075） |
| `ark_pm_members` 等 PM 域 8 表 | PM 资料协作站（独立鉴权，文件存 `backend/data/pm/`） | 见 database.md PM 节（076） |

完整表结构见 `backend/sql/` 或 `alembic/versions/`。

## API 路由设计

### 路由前缀规则

- **共享层**：`/api/v1/*`（提成/客户/员工/回款/委托单）
- **领域模块**：`/api/*`（auth/design/system/dingtalk/ai/insight 等）
- **健康检查**：`/health`
- **短链跳转**：`/s/{code}`

### 认证与权限

- JWT Access Token（短期）+ Refresh Token（HttpOnly Cookie，路径 `/api/auth`）
- 权限粒度：模块级 + 操作级（read / write / admin）+ 数据范围级（kind=data，如 read_all/self_read，控查询口径不控显隐）
- `super_admin` 角色绕过所有权限检查
- **权限体系 2026-07-03 重设计**（方案见 `requirements/2026-07-03-permission-redesign.md`）：权限带 kind/is_legacy/sort 元数据（046 迁移），12 个历史死码已下架；角色配置为 23 行×5 列**权限矩阵抽屉**（模板套用/搜索/变更差异确认/按导航反查）；角色权限变更自动写 `ark_permission_audit` 审计；按钮级权限统一 `v-permission` / `v-any-permission` 全局指令

### 已定义权限（部分）

| 权限 code | 说明 |
|-----------|------|
| `tracking:read` / `tracking:read_all` | 查看运单（仅本人 / 全部） |
| `design:read` / `design:write` / `design:audit` | 设计预约（查看 / 提交 / 审批） |
| `insight:read` / `insight:write` / `insight:admin` | 方舟洞见（查看 / 上传 / 管理） |
| `customer_opportunity:read` / `customer_opportunity:write` / `customer_opportunity:manage` | 客户机会台（查看本人 / 更新状态 / 管理全部） |
| `customer_radar:read` / `customer_radar:write` / `customer_radar:manage` | 客户经营雷达（查看 / 完成行动 / 管理档案） |
| `customer:read` / `customer:write` / `customer:admin` / `customer:read_all` | 统一客户（范围内读取 / 归属写入 / 部门治理 / 全量数据范围） |
| `customer:manage_dnc` / `customer:confirm_material_risk` | DNC 设置撤销 / 重大风险人工确认；仅在高影响提案执行时检查实时权限 |
| `external_binding:read` / `external_binding:write` | 外部账号绑定（查看 / 创建删除） |
| `asset:read` / `asset:write` / `asset:admin` | 素材管理（查看 / 上传 / 标签维度管理） |
| `production:read` / `production:write` / `production:print` / `production:admin` | 生产订单（查看 / 创建编辑 / 打印 / 删除） |
| `report:read` / `report:design` / `report:admin` | 报表中心（查看 / 编辑模板 / 删除模板） |
| `governance:read` / `governance:write` / `governance:admin` | 数据概念治理（查看 / 创建编辑 / 审批废弃回滚） |
| `whatsapp:read` / `whatsapp:write` / `whatsapp:admin` | WhatsApp 同步（查看 / 创建绑定同步 / 管理全部账号） |
| `invoice:read` / `invoice:write` / `invoice:sync` / `invoice:read_all` | 订单发票（查看 / 创建编辑 / 同步到小满 / 数据范围：本人及当前有效授权业务员名下全部发票，含门户来源；有效代办人可编辑并同步授权业务员的门户小满订单，独立回款、出库及删除另按原权限办理，独立客户权限继续适用；read_all 沿用既有全量范围——067） |
| `expo:read` / `expo:write` / `expo:admin` | 展会试戴（查看线索发型库 / 展位操作与反馈 / 库维护与删除客户数据） |
| `dingtalk:admin` | 钉钉手动发送消息 / 查看消息与回调日志（2026-07-03 B-6 收口，原先仅登录即可） |
| `domestic_followup:read` / `domestic_followup:write` / `domestic_followup:read_all` / `domestic_followup:admin` | 内贸客户跟进（查看 / 录入与处理待办 / 数据范围全部客户 / 配置回访天数与推送接收人，246 迁移，本地实现未部署） |

完整权限清单见 `backend/app/auth/service.py` 的 `seed_role_permissions()`。

## 定时任务

定时任务由 `backend/app/schedulers/registry.py` 按配置注册，下表为常用任务摘录；完整任务及启用条件以源码为准，运行状态见交接记录。门户认证邮件、业务通知、出库等任务分别受配置门控，不能由某一个 Worker 的状态推断所有通知状态。

| Job | 类型 | 调度 | 功能 |
|-----|------|------|------|
| `design_shoot_reminder` | cron | 每天 08:30 | 拍摄提醒钉钉推送 |
| `shipping_daily_report` | cron | 每天 08:30 | 物流日报生成 |
| `staging_scan` | interval | 每 2 分钟 | 暂存表扫描（Accio Work 运单自动迁入） |
| `tracking_poll_active` | interval | 每 3 小时 | 活跃运单轮询 |
| `insight_industry_daily` | cron | 每天 08:30 | 行业情报日报生成 |
| `insight_ai_tools` | cron | 每天 08:35 | AI 工具速递生成 |
| `insight_intelligence_overview` | cron | 每天 08:40 | 行业情报速览生成 |
| `stock_daily_report` | cron | 每天 08:30 | 安全库存日报 + 低库存钉钉推送 |
| `color_social_extract` | cron | 每天 08:00 | 社媒发色提取 |
| `color_sales_aggregate` | cron | 每周一 06:00 | 销售色彩聚合 |
| `whatsapp_auto_sync` | interval | 配置项（默认 5 分钟） | WhatsApp 账号同步（受 `WHATSAPP_AUTO_SYNC_ENABLED` 控制） |
| `whatsapp_event_sync` | interval | 配置项（默认 5 秒） | Baileys 变更事件消费（同受自动同步开关控制） |
| `aftersales_notification_retry` | interval | 每 1 分钟 | 售后通知重试与卡住分析恢复 |
| `festival_event_monitor` | interval | 每 1 分钟 | 采购节事件监控与日报 claim 恢复 |
| `festival_daily_report` | cron | 每天 17:00 | 采购节日报 |
| `design_image_queue` | interval | 配置项（默认 10 秒） | 设计生图队列 |
| `customer_image_queue` | interval | 配置项（默认 10 秒） | 客户生图队列 |
| `customer_image_cleanup` | cron | 每天 03:30 | 客户生图保留期清理 |
| `sales_public_pool_daily` | cron | 配置项（默认 07:30） | 智能获客公海日批次（受开关控制） |
| `runtime_heartbeat_monitor` | interval | 每 60 秒 | 云端实例失联降级、告警与退役巡检 |
| `operations_history_cleanup` | cron | 每天 03:45 | 运行历史与心跳保留期清理 |
| `domestic_followup_daily` | cron | 周一至周六 09:00 | 内贸客户跟进每日钉钉汇总 |
| `domestic_followup_daily_retry_05` | cron | 周一至周六 09:05 | 同上补发一次（钉钉抖动兜底，发件箱唯一键防重） |
| `domestic_followup_daily_retry_15` | cron | 周一至周六 09:15 | 同上再补发一次 |
| `domestic_followup_urgent` | interval | 每 60 秒 | 内贸客户跟进紧急异常/意见即时推送 |
| `domestic_followup_maintenance` | cron | 每天 02:10 | 收货回访批次扫描、任务过期收口、草稿清理 |

## 核心数据流

### 1. 物流跟踪数据流

```
运单录入 → shipment_tracking
  ├── 手动录入（前端表单）
  └── AI OCR 识别（图片上传）

定时轮询 → 更新状态
  ├── 每 3 小时轮询活跃运单
  ├── 状态归一化（统一到 unified_status）
  └── 关键状态推送（派送中/清关/已签收/异常）

物流日报生成
  ├── 每日 08:30 自动生成
  ├── 五个版块：今日速览/需关注/派送中/运输中/近7天签收
  └── 钉钉推送 + 前端查看
```

### 2. 统一客户经营数据流

```
阿里 / OKKI / Google / 官网 / LinkedIn / 社媒
  → source_record（不可变原始版本）
  → identity resolution（强键自动、弱键候选、冲突人工）
  → customer_id（公司/商业账户主档；公司名可空）
  → facts + evidence links + conflicts
  → profile_versions + agent_contexts
  ├── 客户池 / 公海（无有效主负责人；领取时实时判定资格）
  ├── 背调与资格审核（任务租约、行业门控、人工结果审核）
  ├── 客户机会（阶段变化写 opportunity_event + customer_event）
  └── 经营雷达行动（完成时写真实 sales_activity 事件）

Agent 消费：受控 Agent Run MCP → 只读 Ark 当前版本、事实和证据
触达确认：独立 operator token + 实时客户归属 → outreach-context 最小权限快照
Agent 生产：claim + lease + input_hash → 仅向所属任务/customer_id 追加来源与事实
```

### 3. 生产订单数据流

```
安全库存设置 → ark_safety_stock
  ├── 手动设置
  └── AI 批量生成（TFT 微服务预测，服务不可用时公式兜底）

加入购物车 → ark_production_cart
  └── user_id + product_id 唯一

批量生成订单 → ark_production_orders + ark_production_order_items
  ├── 订单号：PO{YYYYMMDD}-{NNN}
  ├── 初始化工序进度（根据产品路线绑定）
  └── 状态流转：0已提交/1已终止/2已完成

入库录入
  └── received_qty == order_qty 时自动改状态为已完成
```

### 4. 生产报工数据流

```
工序管理 → process + process_route + process_route_step
  └── 产品路线绑定：product_process_route

扫码报工
  ├── 微信小程序扫描二维码
  ├── 调用 /api/mini/scan/submit
  ├── 更新 order_product_process_progress.status = 1
  └── 记录 completed_by_user_id / completed_by_wx_id

生产看板
  └── 4 条批量 SQL + 内存聚合（无 N+1）
```

## 外部集成

### 阿里、OKKI 与外部公开信源（统一客户域）

- 阿里询盘和 OKKI 客户/订单先写不可变来源记录，再解析到 `customer_id`；个人邮箱、个人名称不能直接当公司身份。
- Google、官网、独立站、LinkedIn 和其他社媒只提供公开商业证据；禁止私人关系调查和无来源联系方式猜测。
- 外部 Agent 通过 `/api/sales-automation/agent/*` 的任务租约写入；普通消费 Agent 只通过受控 Agent Run 的客户 MCP 工具读取方舟。`outreach-context` 仅供 Agent 外的触达确认 operator 使用，并同时校验客户读取权限、实时归属及记录级数据分级。
- 历史 `POST /api/insight/customer-opportunities/import/accio` 客户写入口已退役；ACCIO 仍可作为通用 AI Provider，但不能维护独立客户副本。

### WhatsApp Connector（WhatsApp 同步）

- **集成方式**：方舟调用 Connector 内网 HTTP API
- **Connector 地址**：`WHATSAPP_CONNECTOR_BASE_URL`（服务默认监听 `http://127.0.0.1:8787`，实际值按部署配置）
- **认证**：`WHATSAPP_CONNECTOR_API_KEY`
- **详细契约**：[Connector 当前配置与接口](../services/whatsapp-connector/README.md)、[Baileys 实施范围](requirements/2026-10-13-whatsapp-baileys.md)；旧 6 月契约仅用于历史追溯。

### OKKI 开放平台（订单推送，2026-07-13 推单已落地）

- **集成方式**：方舟调用 OKKI Open API（`https://api-sandbox.xiaoman.cn`，此即正式域名，无沙箱环境）
- **认证**：client_credentials（`OKKI_CLIENT_ID` / `OKKI_CLIENT_SECRET`，scope=invoices），token ~8h，缓存于 `ark_xiaoman_settings` 自动续期
- **HTTP 边界**：`app/invoice/okki_client.py`（token 生命周期 + orderEnums + push_order；调用约定见文件头注释）
- **推单**：`xiaoman_service.build_push_payload`——库存品真实 ID、非标合并单条通用产品行、幂等编辑（order_id + 明细 unique_id + 删行 remove:1）、企业必填字段（业绩归属部门挂用户设置 + 订单类型/新成交/包邮/首返 4 个自定义字段）；每次推送落 `ark_invoice_sync_logs`
- **配置入口**：订单管理 → OKKI 推单设置（`/invoice/okki-settings`，invoice:admin）
- **业务员映射**：ark_users → `ark_external_bindings`(provider='okki') → 小满 user_id，候选从业务库 `user_basic` 镜像同步
- **专题细节与坑**：[module-notes.md](module-notes.md) 的「OKKI 开放平台对接」章节

### 微信小程序（生产报工）

- **AppID**：`wx4dea4f10fe1bda19`
- **代码目录**：`miniprogram/`
- **主要页面**：scan（扫码报工）/ history（报工历史）/ overview（报工总览）
- **后端 API**：`/api/mini/*`（JWT 鉴权，无 RBAC 权限）

## 技术债务

1. **测试覆盖不足**：当前 825 tests（2026-07-24 实测全绿，明细见 `docs/handoff.md`）；仍欠 tracking 轮询编排 / insight 完整链路 / stock 跨库 SQL 聚合 / design router 端到端
2. **ORM relationship lazy 策略**：历史遗留 `lazy="selectin"` 在大表上有 N+1 风险，新增表应默认 `lazy="noload"`，由 query 显式控制加载
3. **批量循环服务容易漏 import**：`folder_upload_service` 这类「逐文件 + try/except」结构里，循环体用到的名字漏 import 时 `NameError` 被外层 except 吞掉，表现为"任务跑完但全部 failed"

## 性能优化记录

| 模块 | 优化前 | 优化后 | 手段 |
|------|--------|--------|------|
| 素材列表查询 | 未知 | 73% 提升 | selectinload + INNER JOIN |
| 标签维度加载 | 未知 | 75% 提升 | selectinload（5 行 × 平均 83 值） |
| 生产看板 | 78s | 5.7s | 4 条批量 SQL + 内存聚合，消除 N+1 |

## 参考资料

- **项目根 CLAUDE.md**：AI 协作宪法（2026-07-03 瘦身为 ~110 行，只写改变行为的规则；清单类内容拆到 `docs/`）
- **alembic/versions/**：数据库迁移历史；`078_tag_taxonomy_v2` 是 2026-07-22 的历史 head，当前唯一 head 为 `089_design_image_studio`
- **backend/sql/**：DDL 脚本归档

## 设计部 AI 生图工作台（089，2026-08-05）

该领域以“可恢复任务”而不是 HTTP 长连接为核心：前端提交本轮意图后立即得到 queued job，DB 是状态真相源，APScheduler 仅周期唤醒 worker。共享 `app.ai.service` facade 根据 job 模式调用 `/images/generations` 或重复 multipart image edit，并统一 Provider 配置、重试、usage、request ID 和脱敏 `AiCallLog`；业务层不能传入模型、Provider 或密钥。

```text
Vue 工作台 → /api/design-image → sessions/messages/assets/jobs（短事务）
                                   ↓ APScheduler: design_image_queue
                          原子 claim + lease token
                                   ↓ 释放事务
                  AI facade → gpt-image-2 Provider（长 I/O）
                                   ↓
                 归一化/私有落盘 → 持 lease 条件终结 job
```

Worker 每轮先恢复 stale running、清理未引用过期 draft，再按 `DESIGN_IMAGE_WORKER_CONCURRENCY` claim。MySQL 使用 `FOR UPDATE SKIP LOCKED` 选最老 queued，并以 `status=queued` 条件更新；Provider I/O 不占数据库事务。租约每 `lease/3` 续期，终结时再次验证 running + lease token + 未过期。迟到 worker 失去租约后不得覆盖终态，已落盘响应立即按原图和缩略图精确删除；stale job 收口为 `worker_timeout / billing_certainty=unknown`。

Phase 0 已验证当前 TeamRouter 的 `gpt-image-2` generation、两图 edit、三种尺寸和 low/medium/high 均可调用，成功响应是 `b64_json` PNG，usage 含文本/图像细分；实测耗时约 16～119 秒。无效模型与 moderation 阻断返回 400。未观察到 429、502、503、504 或 ReadTimeout，也未核验供应商价格和视觉盲评，因此不能据此承诺错误体、官方价格或质量档位的视觉收益。原始脱敏记录见 [Provider 探针](requirements/evidence/2026-08-05-design-image-provider-probe.json)。

目标生产拓扑（**尚未部署、尚未验证**）：`office-primary` 单实例同时承接 `/api/design-image`、`design_image_queue` worker 与 `D:\WORKSOURCE\design-image` 私有根；云/展会实例不得启用该 worker。若将来多 API 实例，必须先切共享私有存储，否则数据库共享但本地文件不共享会随机 404。实际主机、调度开关、两账号跨入口读取仍须写入 [Phase 5 证据](requirements/evidence/2026-08-05-design-image-phase5-pilot.json)。

## WhatsApp 实时翻译（2026-09-03）

WhatsApp Web → Chrome/Edge MV3 extension（1.2.6 起）→ `leshine.cloud` API → 北京 Nginx → FastAPI → `app.ai.service.chat`。配对确认页使用当前北京后端 `SHORT_LINK_BASE_URL=https://leshine.cloud` 生成；旧版扩展仍走 work 的新加坡／办公室路径，升级不要求重建设备身份。扩展只访问当前 WhatsApp Web 页面 DOM，收译结果用 closed Shadow DOM 展示；发译先显示预览，由员工执行 WhatsApp 原生发送动作。

`backend/app/whatsapp_translation` 是独立域，不复用、不导入、不连接 `backend/app/whatsapp` 和 `services/whatsapp-connector`。它只拥有设备配对、授权、用量、配额、管理和 AI metadata 调用；数据库不保存聊天文本、译文、联系人、电话、消息/聊天 ID 或页面 HTML。

## 库存色块工作台同源集成

`/colorwork/download|edit|master` 菜单 → 方舟 SSO → `/api/colorwork/workbench/` 同源 iframe。
两个公网入口的 `/api/colorwork/`（含 SSO 签发）统一路由北京 FastAPI，
由 colorwork.proxy 流式转发北京回环 workerd（8787）；`.work` 经新加坡 TLS 代理北京，
不经过办公室后端的 8787（该端口属于 WhatsApp Connector）。部署入口按所选范围准备路由，
北京模块健康后激活北京配置。指定 `--include-singapore` 的发布随后激活新加坡配置。当前现场与未部署项见 `docs/handoff.md`。
局域网直连办公室时，由 Windows 后端的 `COLORWORK_GATEWAY_ORIGIN`（默认 `https://leshine.cloud`）
代理 SSO 与工作台，浏览器仍使用局域网同源地址。仅 SSO 转发方舟 Bearer，业务请求只转模块 Cookie；
办公室校验同源后转换上游 Origin，并按浏览器入口 HTTP/HTTPS 调整模块 Cookie 的 Secure 属性。
Linux 北京默认空网关，使用本地 workerd；代理标记阻断误配置回环。
浏览器不连接内部地址，不需要额外 DNS/TLS。工作台保留独立的 D1/R2 数据格式与逐视图会话权限，
作为内部运行模块由统一部署入口纳管，持久存储唯一归属北京，详见 `colorwork-workbench/README.md`。


### 办公室内网 HTTPS（2026-09-16 已验证）

`https://lan.leshine.cloud` 解析到 192.168.100.3（2026-09-20 已同步公共 DNS、办公室网关 DNS、Caddy 监听与防火墙），由独立 NSSM ArkOfficeHttps/Caddy 提供443并代理现有8001。仅放行192.168.100.0/23，未新增公网端口映射；原业务服务不变。2026-12-15 已续签并启用公开证书链自动同步。办公室每天 09:00 检查实际证书，到期前七天通过钉钉工作通知提醒负责人手动续签。办公室每天四次检查证书更新和扫码入口。配置及恢复约束见 deploy/README.md 的办公室内网HTTPS专项入口。证书健康和匿名鉴权已验证，物理手机扫码未验收；上述 2026-09-20 记录当时未覆盖 station 接口；后续应用发布见交接文档，不能由 HTTPS 启用推断物理手机扫码已验收。


## 项目雷达（一期候选，未部署）

项目雷达由 `backend/app/project_radar/` 自包含领域模块实现，目标与个人订阅分表，个人笔记、状态和字段锁互不可见。Web 与钉钉共用持久收录任务；固定程序先检测 Release/tag/changelog/追踪页变化，`app.ai.service.chat` 只做解读与一级以内复核，事实版本与日期不交给模型生成。所有用户 URL 和每一跳重定向经共享公网校验，限制协议、端口、5MB、15 秒与最多 5 跳。

```text
钉钉单聊 → 北京 project-radar-bot（Stream，仅转发）
          → 北京 FastAPI inbound（机器 token + 钉钉 ID + 写权限）
          → 持久 ingest job / 后台读取与 AI / 钉钉 outbox
办公室单活 Scheduler → 每日扫描与健康记录 → 个人早报 → 钉钉 outbox
共享 MySQL：ark_project_radar_*（目标、订阅、更新、投递与健康）
```

签名详情通过主站公开路由 `/insight/project-radar/shared/:id` 和单订阅只读 API 提供，24 小时绑定本人，不能修改数据。调度默认关闭；agent 兜底、GitHub Star、MCP 与团队共享属于后续阶段。部署登记见 `deploy/platforms.json`，真实外部连通性与生产状态以交接记录为准。
