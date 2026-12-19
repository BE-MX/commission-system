# 莱莎方舟 数据库表参考

## 方舟打印助手与仓库标签（310_ark_label_queue）

迁移从主线 `307_portal_color_videos` 依次升级到 308、309、310。保留已有渠道、历史指令和面单任务，不自动重放旧任务。

- `ark_invoice_print_channels.qr_warehouse_id` 为可空唯一仓库外键。仅新建的 WH 专用渠道绑定仓库，已有 QR1 外部测试渠道保持独立。
- `ark_invoice_shipment_print_jobs` 复用助手任务编号、渠道、设备、回执和状态。每次投递仅关联 `shipment_id`、`external_ref`、`label_job_id` 三者之一。每份标签 PDF 最多 12 页，确认后追加下一份。已有仓库渠道或任务时阻止降级。
- `ark_stock_label_print_jobs` 使用 `PDF` 标识和不可变的标签内容快照，`delivered_count` 只累计 Windows 队列已接收的页数。已确认送达不等于实体出纸。

## 生产批次库存（309_stock_lot_inventory）

| 表 | 批次库存变更 |
|---|---|
| `ark_stock_lots` | 全局批次，唯一键 `sku_id + batch_no`，保存首次生成的二维码 |
| `ark_stock_lot_balances` | 一仓一批次一仓位，在库、冻结、已拣、更新版本 |
| `ark_stock_lot_picks` | 本地出库单与订单明细的批次拣货，状态为已拣、已发或已撤销 |
| `ark_stock_lot_movements` | 在库、冻结、已拣的变化前后数量和仓位，关联库存单据 |
| `ark_stock_balances` | 增加 `frozen_manual`，约束在库不能低于订单占用与手动冻结之和 |
| `ark_warehouses` | 增加 `lot_count_frozen` 和 `lot_activated`。暂停期初过账与完成切换分别记录，旧试点设置原样保留 |
| `ark_stock_label_print_jobs` | 增加批次、复制张数和请求幂等键；历史打印任务保留 |
| `ark_factory_inbound_notes/lines` | 本地收货仓库、应收到货批次、应收与累计实收 |

可售库存写入沿用原有库存单据和库存流水。同一事务校验批次余额并写入批次流水。期初录入有库存的 SKU 必须逐一确认，零实盘也须录入。仓库期初对账完成后开启 `lot_activated` 并解除盘点暂停。`qr_tracked` 仅保留历史值。首批切换需先处理旧标签待放行箱、在途打印和有效库存责任。

## 二维码标签打印小程序（308_qr_print_agents）

接 `307_portal_color_videos`。此处只保留历史标签表结构，旧打印程序的接口不再挂载。

| 表 | 变更 |
|---|---|
| `ark_stock_label_print_jobs`（加列） | 可空 `queued_at`（最近排队时间，空值按 `created_at`）、`attempt_count INT` 默认 0、可空 `claimed_by VARCHAR(64)`、`claim_token VARCHAR(64)`（本次领取随机凭据）、`claimed_at`、`heartbeat_at`、`finished_at`、`last_error VARCHAR(500)`；新增索引 `ix_ark_stock_label_print_jobs_wh_status(warehouse_id, status, id)`。`status` 保留默认 `generated`，存储值为 `generated` / `printing` / `printed`（已交给打印机）/ `failed`（确认未打印）/ `unconfirmed`（可能部分打印），历史 `dispatched` 按已打印显示 |
| `ark_stock_labels`（加列） | 可空 `batch_no VARCHAR(32)`：入库批次号（入库日期-打印批次），打印在标签第四行；补打换码与拆批沿用原值，历史标签为空时按原打印批次推算 |
| `ark_stock_label_print_agents`（新表） | 打印小程序登记：唯一 `agent_key`（来自后端凭证登记）、服务仓库 `warehouse_id`（FK RESTRICT）、打印机名称、`printer_ready`、`printer_status`、版本、`last_seen_at`、`created_at` |

不回填、不改历史数据。排队超过 30 分钟的历史 `generated` 任务按「已过期」显示，不会被自动打印。时间均为北京时间。已有任务进入打印小程序状态后拒绝降级。

## 客户下单门户色号视频（307_portal_color_videos）

迁移继承 `306_portal_accessory_families`，新增 `ark_order_portal_color_videos`。每行绑定一个头发产品族的一个展示档次和色号，唯一键为 `(site_id, family_id, grade, color_key)`。站点、产品族分别引用门户站点表和产品族表。`color_code` 保存展示色号，`color_key` 用于规范化匹配，长度不参与绑定。

`grade` 和 `shot_grade` 分别是展示档次和拍摄档次，均限 standard、super、ultra。两者不同时表示借用。`video_asset_id`、`cover_asset_id` 各保存素材编号及获批版本指纹。`status` 为 enabled 或 disabled。对外使用唯一的 `public_id` 和 `row_version`，替换时递增版本，解绑后重建使用新编号。

## 客户下单门户配件产品族（306_portal_accessory_families）

父迁移为 `305_invoice_declarations`。只改表结构，不建默认族，不回填商品，不改小满快照。原有头发族和商品的两个新增字段均为 SQL NULL。

| 表 | 列 | 含义 |
| --- | --- | --- |
| `ark_order_portal_product_families` | 新增 `option_axes_json` JSON，可空 | NULL 表示头发族。配件族按顺序保存各层的 `label` 和候选 `values`，颜色单独取商品颜色 |
| `ark_order_portal_catalog_items` | 新增 `option_values_json` JSON，可空 | 配件商品按层级顺序保存所选值，如 `["Roll","5 mm"]`。未按规格归类时为 NULL |
| `ark_order_portal_product_families` | `sale_unit` VARCHAR(32) 改为可空 | NULL 表示沿用各成员的销售单位，允许 Micro Beads 同族按瓶或卷销售。Thread 固定用 `piece` |
| `ark_order_portal_product_families` | `unit_weight_grams` NUMERIC(14,6) 改为可空 | 配件族为 NULL，表示没有用于自动算运费的单重。头发族仍要求正克重 |

配件族的 `allowed_grades` 存空数组。商品的 `grade` 为 NULL 时，须结合 `family_id` 和 `option_values_json` 判断归属。未归类商品三列都为空，已归类配件有族和规格值，已归类头发有族和工艺档。199 的 `ck_op_catalog_family_grade` 未改，已有族且工艺档为空时，`grade IN (...)` 的结果为 UNKNOWN，MySQL 的 CHECK 允许通过。服务层按族类型校验组合。

**降级限制**　只要任一族有规格层级、销售单位为空或单位克重为空，或任一商品仍有规格值，降级就会在改表前中止。只移出商品或停用配件族仍不足以降级。检查通过后才恢复两列非空并删除新增列。生产退回按[配件族上线步骤](requirements/2026-09-30-customer-order-portal/rollout.md)处理，不执行数据库降级。

## 订单申报（305_invoice_declarations）

- `ark_invoice_declarations` 以 `shipment_id` 为主键并关联已创建的物流单。一票一单，订单、客户与环境沿运单关联。记录制单渠道、表单、状态、操作版本、回执和后续查询时间。`query_until` 避免后台与人工同时查询同票。按下次查询时间与运单记录编号建索引。
- `ark_invoice_declaration_events` 以运单和版本唯一，记录操作人、时间、结果、凭证及提交或人工登记当时的申报快照。后台操作人为空。两个外键均禁止级联删除。申报应用凭据不入库，历史数据与表单按订单申报权限保护。
- 本次起制单快照保留 `express_channel`，FedEx 另记录 `fedex_account_fingerprint`。不按订单当前值倒推旧运单的制单渠道或账号。既有跨境核对导入记录独立保留。

## 订单发票物流面单（302_invoice_shipping）

- `ark_invoice_shipments` 关联 `ark_invoices.id`，保存申请人、客户标识、订单版本、渠道、参考号、寄递信息、运单号、PDF、页数和结果。状态依次为 creating 及 created、failed 或 uncertain 之一。唯一键 `(invoice_id, sandbox, previous_id)` 约束同一次确认只能提交一次，首票的 previous_id 为 0。按运单号、环境索引，验货关联会检查客户。PDF 按需加载，面单及收寄资料按订单权限保护。新增 DHL 建单在 `request_data` 保存 `dhl_channel`、`dhl_account_label` 和 `dhl_account_fingerprint`，记录当次渠道、账号用途及尾号和用于区分同尾号账号的带密钥摘要，不存完整月结账号或 MyDHL 登录凭据。旧记录不回填，接口只展示用途及尾号。
- `ark_invoice_shipment_print_jobs` 记录正式票首次打印及每次人工重印，外键指向物流单。按状态与编号取任务，按物流单和编号取最近状态。状态为 pending、printing、sent、failed 或 cancelled。保存订单版本、执行设备和回执摘要，数据库不保存原始回执。sent 表示队列接受，不能据此断言实物已出纸。
- 迁移 `303_dynamic_print_channels` 增加 `ark_invoice_shipment_print_jobs.channel_code` 和渠道、状态、编号联合索引。入队后目标固定，旧任务空值按原运单承运商处理。
- `ark_invoice_print_channels` 以 `carrier` 为渠道代码，预置 DHL、FEDEX，记录显示名、暂停标志、接单设备和最后操作时间及设备。自定义渠道仅存随机密钥的 SHA-256 摘要 `key_hash`，唯一索引允许预置渠道留空。预置行的 `route_to` 表示该承运商新任务的目标代码，默认本渠道，仅解析一次。`ark_invoice_print_devices` 按角色和设备标识登记最近心跳、版本、本机打印机、暂停和错误。各表业务时间均为北京时间。
- 迁移 `304_print_center` 在 `ark_invoice_print_channels` 新增唯一的 `submit_key_hash`。非空表示专用测试渠道，只保存提交密钥的 SHA-256 摘要，与打印端密钥独立。正式渠道不设置此字段。创建后不能切换用途。
- `ark_invoice_shipment_print_jobs` 共用任务编号及回执机制。正式面单保留物流单外键与发起人。专用测试任务不关联物流或员工，`shipment_id`、`created_by` 为空，按 `(channel_code, external_ref)` 唯一识别。测试任务的 `source_version` 为原 PDF 的 SHA-256，同号不同内容拒绝。仅等待领取时在 `test_pdf` 保存标记后的 PDF，领取、撤销或超时后清空，保留核对记录。历史正式任务的 `external_ref` 和 `test_pdf` 均为空。
- 面单和首次打印任务一起提交，随后单独登记 `ark_waybills` 和 `shipment_tracking`。测试票不登记、不打印。此功能不创建出库或验货记录。

## 二维码库存配码与待处理事项（294_qr_label_allocations_issues）

| 表 / 改造 | 数据与约束 |
|---|---|
| `ark_stock_labels`（加列） | 新增 `tag_status VARCHAR(16)`（默认 `stuck`）、可空 `inbound_at DATETIME`、`inbound_seq BIGINT`、`source_document_id BIGINT`（关联生成标签的 `ark_stock_documents.id`），以及 `print_fail_count INT`（默认 0）。 |
| `ark_stock_label_boxes`（改列、加列） | `document_id` 改为可空，新增可空 `outbound_id BIGINT`，关联 `ark_shipment_outbounds.id`。订单箱码填 `outbound_id`，其他库存出库箱码填 `document_id`，数据库约束要求恰好一列有值。存在订单箱码时迁移拒绝降级。 |
| `ark_stock_label_allocations`（新表） | 保存仓库、SKU、出库来源、建议码、实际码、占用码、配码数量和已核销数量（件或克）、配码状态、不可读原因、占用到期时间、操作人、创建和更新时间，`version` 默认 1。`outbound_id` 与 `document_id` 恰好一列有值，可空 `hold_label_id` 唯一。索引 `idx_stock_label_allocations_outbound_sku_status(outbound_id, sku_id, status)`、`idx_stock_label_allocations_status_hold_expires(status, hold_expires_at)`。 |
| `ark_stock_label_issues`（新表） | 保存仓库、SKU、事项类型、有符号数量差异、标签和逐码数量（JSON）、业务来源、负责人、截止时间、处理状态（`open` / `closed` / `escalated`）、处理结果及创建和关闭时间。`unique_key` 按 `type:source_type:source_id:sku_id` 去重。索引 `idx_stock_label_issues_warehouse_status(warehouse_id, status)`、`idx_stock_label_issues_status_due(status, due_at)`。 |

`ark_stock_labels.status` 表示标签在库存业务中的状态，`outbound_pending` 表示出库待核，仅用于单件码。`tag_status` 表示打印和实物贴码进度，包括待打印 `pending_print`、待贴 `pending_stick`、已贴 `stuck` 和作废 `void`。迁移将已打印且待贴的 `printed` 回填为 `pending_stick`，将 `voided` 回填为 `void`，其余历史记录回填为 `stuck`。入库时间和序号取按流水 ID 排序的第一条 `inbound` 或 `opening` 流水，无匹配时分别取标签的 `created_at` 和 `id`。业务时间使用北京时间。

## 订单发票 PayPal 账单号（288_invoice_paypal_bill_no）

迁移在 `ark_invoices` 增加可空的 `paypal_invoice_no VARCHAR(64)`。PayPal 与 DHL9610 同时选用时保存账单号。历史订单的该字段初始为空。

## AI 订阅管理与统一计费（285_ai_subscription_billing）

迁移接 `282_client_desk_unlinked`（避开其他分支已占用的 283/284），位于提成系统库，所有业务时间使用北京时间，审计人列为 MySQL `INT UNSIGNED`。

| 表 / 改造 | 数据与约束 |
|---|---|
| `ark_ai_provider_billings` | 1:1 关联 `ark_ai_providers`，保存接入渠道（`service_kind: official/relay`，不改原 `provider_type`）、计费周期、是否按调用扣减余额、续费日与人工确认时间、https 外链、LOGO 对象存储键、最新余额流水指针及低余额预警线 |
| `ark_ai_balance_checkpoints` | 余额核对与充值流水（`reconcile/topup`），精确到秒的北京截点 `recorded_at` 与登记瞬间系统估算值快照 `estimated_before_amount`，支持漂移复盘 |
| `ark_ai_model_prices` | 全平台统一模型单价表，`(provider_id, model)` 唯一；支持 `token`（6 位小数）、`per_call`、`image_rate_card` 三种计价模式，收编 `chat.pricing` |
| `ark_ai_presets`（加列） | 新增 `feature_key VARCHAR(64) NULL` 与索引；迁移内按静态快照回填存量预设 |
| `ark_ai_call_logs`（加列） | 新增 `provider_id`、`finished_at`、`cost_status`（`priced/unpriced/no_usage/failed/not_billed/legacy/test`）、`cost_amount`、`cost_currency`、`price_snapshot` 及三组统计索引；存量日志统一回填 `cost_status='legacy'` |

## 方舟开发动态（278_devlog_tables）

迁移接在 `277_cross_border_review` 之后。以下五张表位于提成系统库，业务时间使用北京时间。

| 表 | 数据与约束 |
|---|---|
| `ark_devlog_items` | 以稳定事项键唯一标识。保存过滤后的标题、类型、模块、代理、当前状态、上线前提与证据指纹；已移出完整快照的事项可标记隐藏 |
| `ark_devlog_evidences` | 以事项、证据类型、标识联合去重，只保存标识与时间 |
| `ark_devlog_item_events` | 每次状态变化记录事项、前后状态、发生和入库时间，供按日回看 |
| `ark_devlog_releases` | 发布身份 `release_id` 唯一；保存完整 Git revision、范围、验收时间和来源 |
| `ark_devlog_sync_runs` | 记录采集起止时间、来源健康、事项数、失败键及完整成功快照标志 `snapshot_complete` |

## 跨境申报核对（276、277）

`276_invoice_alibaba_order` 为 `ark_invoices` 增加可空的 `alibaba_order_no VARCHAR(20)` 和普通索引。一个信保订单可对应多张发票。

| 277 新表 | 数据与约束 |
| --- | --- |
| `ark_cross_border_imports` | 文件 SHA-256 唯一。保存导入人、北京时间、条目数、首次新增数、疑似修改数和本批全部条目哈希 |
| `ark_cross_border_declarations` | 以稳定内容哈希去重，保存原始头、逐行明细、传输企业、首次行号、最近批次、有效状态与疑似修改标记 |
| `ark_cross_border_receipts` | 独立累积的收款原行及传输企业，以内容哈希和出现序号区分同额多票 |
| `ark_cross_border_reviews` | 绑定申报哈希的操作、原因、操作人和时间。指定配对或确认交运同时记录运单跟踪 ID |
| `ark_cross_border_exports` | 所选哈希、导出人、北京时间及两份私有 XLSX 的原始字节。同一事务保存，读取清单时延迟加载文件 |

迁移 B 依赖 A。发票、验货单、现有物流事件和 OKKI 出库镜像用于实时只读核对。

## 工厂到货核对（274_factory_inbound_review）

迁移接 `273_product_sales_insights`。所有业务时间按北京时间保存。

| 表 | 范围 |
| --- | --- |
| `ark_factory_inbound_note_sequences` | 按北京业务日期锁行分配流水号 |
| `ark_factory_inbound_notes` | 私有图片相对路径、原始识别、识别尝试、人工确认编号和草稿版本。生成列对未作废的工厂加编号组合实施唯一约束 |
| `ark_factory_inbound_lines` | 识别原文、复核字段、匹配和人工决定快照、勾选与回写意图 |
| `ark_factory_inbound_line_types` | 识别时注入的行类型。待核对类型须人工归类 |
| `ark_factory_inbound_aliases` | 工艺、颜色和等级共用一张表，以 `kind + factory_term` 唯一。种子含已知初始工艺和 GC，等级留待确认 |
| `ark_factory_inbound_alias_suggestions` | 颜色建议及其审核状态 |
| `ark_factory_inbound_edit_logs` | 编号更正、明细核对、重识别和作废的操作历史 |

P2 迁移 `275_factory_inbound_batch` 增加 `ark_factory_inbound_batches` 与 `ark_factory_inbound_allocations`。批次保存确认快照、`purchase_intent`（单号、价格、数量、经办人与小满租户配置指纹）、`sync_checkpoint`（阶段、请求、已领取的发送权及核对结果）、小满完成凭据及回写状态。确认幂等键和小满入库内部 ID 均唯一。分配保存到货行、订单明细、数量和生效状态，`ark_factory_inbound_lines.batch_id` 绑定已提交行。

## 单产品库存同步审计（253_inventory_sync_audit，本地实现，待发布）

接 `252_alibaba_feed_business`，新增方舟库 `ark_inventory_sync_logs`：`id`、`product_id`、`created_by`、`observed_at`、`before_data`、`after_data`、`created_at`，按产品与创建时间索引。前后库存快照为 JSON；时间为北京时间，`observed_at` 是小满拉取开始时间，防止把拉取期间新发生的占库误判为已反映。

不修改小满镜像表结构。行级同步是受限写例外：仅写选中产品的 `okki_inventory` 数量、停用状态、观察时间及新增 SKU/仓库键；保留现有行的编号、单位等元数据，缺失旧仓库拒绝而不删除。库存和审计同事务提交；外部同步期间映射或库存改变会拒绝本次落库。线上已有镜像表字段/主键经只读信息架构查询核对，尚未执行生产迁移或生产同步写入。

## 阿里 Feed P2（252_alibaba_feed_business，本地实现，待发布）

接251，新增个人关联 `ark_alibaba_feed_links`（用户/来源/代次/记录类型/记录ID/generated active_slot有效唯一，用户/请求键幂等唯一）和 `ark_alibaba_feed_messages`（来源/代次/会话/消息ID唯一，顺序、修订/会话版本、观察时间、冲突、最高tombstone及规范正文）。来源增加精确负责人JSON、映射/能力版本、核验依据和旧身份阻断；item增加schema/会话/商机/覆盖版本；私海建议增加 `selected_feed_item_ids`。

旧来源JSON回填为空，授权默认关闭；外键用户unsigned匹配，ID精确比较、审计北京时间DATETIME(6)。冻结迁移核验类型、计算列、唯一键、FK、索引及AUTO_INCREMENT后续建，漂移拒绝，不删除既有审计作降级。正文读取始终过滤撤回与版本冲突，旧快照/原包不能绕过。实际MySQL边界和数据保留证据见[P2 实现与验收](requirements/2026-11-05-alibaba-feed-integration/p2-implementation.md)。

## 阿里 Feed P1（251_alibaba_feed，本地实现，待发布）

接 `250_client_desk`，仅在方舟写库新增三表，不改业务镜像、客户或私海数据。原始包为私有 MEDIUMBLOB，无公开文件接口；时间为北京时间 DATETIME(6)。MySQL 8 的 `utf8mb4_0900_bin` 保留逻辑 ID 大小写及尾空格差异。

| 表 | 字段及约束 |
| --- | --- |
| `ark_alibaba_feed_sources` | 来源 UID 唯一，Integration App 外键且唯一；ingest/consent、固定禁用 private_feed/CRM/AI、采集代次、授权及并发 version |
| `ark_alibaba_feed_batches` | 批次、来源、run_id、原始/语义 hash、原文、固化消息限额、来源/处理状态、观察时间、计数、问题与租约；来源+run_id 唯一；队列和接收时间索引 |
| `ark_alibaba_feed_items` | 批次+原数组索引唯一；来源/代次/type/inquiry_id/观察时间逻辑索引；私有快照 JSON/hash、outcome、当前指针、窗口质量与问题 |

逐条事务先核对 batch 租约，再锁来源串行推进版本。冻结迁移核验已有结构后支持半完成 DDL 续建，差异拒绝；不 stamp/downgrade 掩盖问题。详细实现和隔离迁移证据见[P1 实现说明](requirements/2026-11-05-alibaba-feed-integration/implementation.md)，生产迁移仅由指定发布入口执行。

## 私海助理 B 轨 WhatsApp（283_wa_unlinked_ai）

接 `282_client_desk_unlinked`。`ark_whatsapp_accounts` 增加 `unlinked_ai_allowed`（布尔，默认 0）：号码持有人明确允许 AI 整理还没关联客户的单聊。只有授权采集、客户工作台共享和 AI 外发同时开启时才能为 1；重新扫码关联、撤销或关闭授权都会把它清回 0。WhatsApp 线索复用 B 轨三张表，`channel='whatsapp'`，`source_account_uid` 为账号 `account_uid`，`thread_key` 为 `conversation_uid`，水位为最新入站消息的 `[id, source_revision]`。

## 私海助理 B 轨（282_client_desk_unlinked）

接 `281_followup_recordings`。为 `ark_alibaba_feed_pilot` 增加默认关闭的 `unlinked_ai_allowed`，试点配置版本用于区分撤权与再授权。新增 `ark_client_desk_unlinked_threads`、`ark_client_desk_unlinked_runs`、`ark_client_desk_unlinked_reviews`，分别保存线索状态和水位、日分析与消息证据指纹、周报与依赖的日分析 ID。写入时间为北京时间，用户外键为 MySQL INT UNSIGNED。回退仅在线执行，并要求三张表都为空。

## 私海助理（250_client_desk，本地实现，待发布）

新增 `ark_client_desk_states`（本人×客户人工状态与 AI 画像）、`ark_client_desk_followups`（手工跟进）、`ark_client_desk_suggestions`（全量候选、分析租约、独立质量反馈/行动事实及早报发送状态）、`ark_client_desk_wa_links`（手工会话关联与忽略）。客户键 BIGINT，用户外键与 ark_users 一致；会话关联用 generated active_slot 保证仅一条有效版本。公司等级复用发票 profile，业务镜像只读。

迁移从 `249_followup_revisions` 接续。字段、索引和写入边界见[存储契约](requirements/2026-11-04-private-sea-assistant/contracts.md)和冻结迁移 `backend/alembic/versions/250_client_desk.py`。默认不开通用户，真实生产迁移须由部署入口执行。

## 全局导航配置（248_navigation_config，待部署）

迁移继承 `247_sales_return_freight`，新增 `ark_navigation_configs`（组织共享草稿、draft_revision、base_version、当前版本指针与目录 hash）、`ark_navigation_versions`（不可变发布快照、唯一版本、唯一 request_id、请求指纹、字段差异）、`ark_navigation_config_audits`（保存/发布/恢复审计）。时间均为无时区北京时间。

草稿使用条件 UPDATE 比较修订号及发布版本；发布在同事务切换指针、插入版本及审计。回退复制历史为新草稿，不修改历史快照。只保存展示字段，权限/路由/交易阶段仍由代码与构建目录决定。降级遇到任何配置或历史记录时阻断，避免删除管理员配置。没有从开发机执行共享库迁移。

本文维护表结构与迁移说明；源码依据为 `backend/alembic/versions/` 与对应模型。迁移编号代表结构依赖，不代表当前生产 head。部署、开关和真实业务验收统一见[交接文档](handoff.md)。 本轮 2026-10-31 核对本地迁移链至 `214_sales_return_ledger`；这不是实时生产查询。

本文维护表结构与迁移说明；源码依据为 `backend/alembic/versions/` 与对应模型。迁移编号代表结构依赖，不代表当前生产 head。部署、开关和真实业务验收统一见[交接文档](handoff.md)。 本轮 2026-10-31 核对本地迁移链至 `214_sales_return_ledger`；这不是实时生产查询。

## 外贸退货运费扩展（247_sales_return_freight）

迁移接 `246_domestic_followup`，只增加五个 `Numeric(14,2) NOT NULL DEFAULT 0` 字段：`ark_sales_returns.freight_refund_amount`；`ark_sales_return_allocations.freight_refund_amount/freight_refund_amount_usd`；`ark_sales_return_effects.freight_amount/freight_amount_usd`。旧单运费为零，原商品和现金事实不变。退款单及原款分摊的现金金额包含运费，effect 的原 `amount/amount_usd` 仍仅表示商品调整，运费列独立记录正负方向。

升级支持 MySQL 加列中断后的再次执行，已存在列须核验精度、非空和零默认值；任何运费事实非零时拒绝 downgrade，不能以降级删除已记录金额。生产迁移仍仅由部署入口执行，候选验证与发布状态见[交接文档](handoff.md)。

## 外贸退货与本地负数回款（214_sales_return_ledger）

迁移继承 `213_salary_snap_export_cols`；只在方舟写库建账，不修改小满镜像。生产迁移与结构回读证据见交接文档及对应发布报告。金额 `Numeric(14,2)`、所有业务日期/审计时间为北京时间。

| 表 | 主要字段和约束 |
| --- | --- |
| `ark_sales_returns` | `return_no`、原 `order_id/customer_id`、可空 `invoice_id`、原业务员、币种、`reduction_amount/refund_amount/waived_amount`、原因、`draft/effective/reversed/deleted`、实际 `cash_status`、冻结来源、乐观 `version`；创建、生效、反向请求键唯一 |
| `ark_sales_return_items` | 原出库、出库行、订单行、产品/SKU 的精确标识，计划/涉及数量、原币/美元冲减及源行快照；`(return_id,source_key)` 唯一 |
| `ark_sales_return_order_guards` | 外部原订单 ID 唯一，本地事务互斥及版本；历史无 PI 订单也受保护 |
| `ark_return_receipts` | 正式本地负数回款与冲正，原币/美元有符号金额、生效日、原退款引用；`(return_id,effect_kind)` 与单号唯一；不兼任外发任务 |
| `ark_sales_return_allocations` | 原回款本金、本次退款原币/美元、冻结原受益人/实际规则 `basis`、预售原批次 `funding` 分摊；`(return_id,original_payment_id)` 唯一 |
| `ark_sales_return_effects` | 商品冲减/冲销有符号事实、美元值、生效日、原 GMV 资格、新签/复购类别和部门分摊；`(return_id,effect_kind)` 唯一 |
| `ark_sales_return_receivings` | 每次真实收货的计划行、实收与合格/不合格/待检量、检验版本、权威入库核验状态、证据、唯一幂等键 |
| `ark_sales_return_events` | 不可变操作审计、操作者、摘要和创建时间 |

`synced_payment.source` 新增 `String(24) NOT NULL DEFAULT 'okki'`。本地负数回款投影为 `source=ark_return`、`payment_id=ark_return:<id>`、手续费 0，独立于外部回款 ID。生效单、负数回款、原款分摊、GMV 事实和计提输入在同一事务落地；失败全部回滚。

ORM 层禁止更新/删除回款、GMV 调整和审计事实，错误用引用原事实的反向记录处理。降级入口拒绝直接删除财务历史。原客户归属改变不改变原提成受益人；计提按冻结的原实际基数和各角色实际金额累计扣回，保留现金本金与计提本金的区别。

## 订单产品明细展示分组（209_invoice_item_groups）

`ark_invoice_item_groups` 保存展示专用分组：`id`、`invoice_id`、`key`、`name`、`sort_order`、`created_at/updated_at`（北京时间）。`(invoice_id,key)` 与 `(invoice_id,name)` 分别唯一，`invoice_id` 关联 `ark_invoices.id` 并 CASCADE；稳定 key 供编辑器及行归属使用，自定义名称不参与业务版本。`ark_invoice_items.group_id` 可空，关联分组 id 并 SET NULL，仅产品行使用，配件不分组。历史产品行按“订单＋明细创建日期”生成稳定 legacy 分组并回填归属，不改产品、数量、价格、OKKI 或出库字段。分组不是发货批次，不进入业务 `edit_version`，也不触发外部同步；降级不删除用户分组数据。

## 预售整单修订（202）

`202_presale_order_revision` 接 `201_portal_access_requests`，仅为 `ark_invoices` 增加 nullable JSON `presale_order_revision`，无历史回填。NULL 保留原追加批次规则。显式修订单保存模式、版本、当前行到历史行的来源链、逐行数量/成交额依据、已发调价抵扣及最后完整核验的远端投影。来源及抵扣参与业务版本；远端核验投影仅是操作证据，不改变关联任务的业务快照。

首次维护和以后编辑均写 `ark_shipping_operation_events`，scope `presale-order-revision`，保留前后值、请求ID和操作者。抵扣占用保存在非取消结算的 quote 中，不生成回款、资金分配或现金余额。升级可中断续跑，降级禁止删除来源/财务证据；生产仅由受管部署入口迁移。详见[整单修订规则](requirements/2026-10-23-presale-whole-order-revision.md)。

## 待出库库存保留（2026-10-21，无新迁移）

复用 `ark_okki_outbound_tasks`、成功 `ark_invoice_sync_logs` 与 `ark_shipping_operation_events`。事件 scope `outbound-stock-reservation` 保存任务ID/完整成功日志ID代次的整单 product_id、sku_id、count 及 order_id、warehouse_id；`outbound-stock-native` 保存严格核验后的原生关联数量，或历史严格完成代次的原占用基线。系统观察的 operator/login 为 0，并保留系统名称。原生快照只在核验后更新；未知外发和未同步草稿不能释放成功代次。无新增表、索引、迁移或镜像写入，不能仅上线前端；应用与受管 legacy 模块需同批发布。业务规则见[补货同步](requirements/2026-10-21-outbound-replenishment.md)。


## 客户素材视频播放版（198）

`ark_customer_media_assets` 新增可空 `playback_key`（H.264 播放版对象键，`VARCHAR(768)` ascii，与 `object_key` 同类型）和 `playback_size`（BIGINT）。原件 `object_key` 不变，`thumbnail_key` 由“预留”改为首帧 JPEG 海报的实际对象键。播放版与海报由上传时的 ffmpeg 转码产生，目录约定 `customers/{客户}/batches/{批次}/playback|thumbnails/{uuid}`。

迁移 `198_customer_media_playback` 父版本 `197_battle_awards`，只新增两列、不改既有数据；升级使用列存在判断，可中断续跑，且不为列注释重建生产表。历史视频的派生文件不由迁移生成，需在装有 ffmpeg 的实例执行 `python -m scripts.backfill_customer_media_playback --apply`（默认 dry-run，逐素材提交）。

## 常用导航（194）

`ark_navigation_preferences`：`user_id` 为 `INT UNSIGNED` 主键，外键指向 `ark_users.id`，删除用户时级联删除配置；`items` JSON 保存按用户排列的导航标识数组；`created_at/updated_at` 为无时区北京时间。每用户一行；清空以空数组保存。配置与工作台布局独立，重置工作台不影响常用导航。

迁移 `194_navigation_preferences` 父版本 `193_wa_ai_assistant`，只新增表。ORM 已注册到 Alembic metadata。开发验收仅使用隔离 SQLite；生产迁移仍由统一部署入口执行，不从开发机升级共享库。

## WhatsApp AI 消息助手（193）

`ark_whatsapp_assistant_runs` 保存请求人私有报告：账号/请求人/客户端请求ID、带北京时间语义的起止范围、可选单会话范围、运行状态/唯一活动槽、generation/consent版本、消息/会话数与进度、输入hash和知识引用元数据、按对象的结构化结果、清单完成状态、错误分类与业务时间。输入manifest不复制聊天正文，AI调用日志仅元数据。

唯一键 `(requested_by,client_request_uid)` 保证提交幂等，`(account_uid,requested_by,active_slot)` 约束单个账号的本员工在途分析；终态活动槽为NULL。正文和知识来源变更时结果失效并清空可读派生结果，历史运行元数据保留。报告访问/清单更新均重验来源，不因管理权限开放结果。

迁移 `193_wa_ai_assistant` 接 `192_wa_sync_fencing`，只建报告表和索引；用户FK为MySQL unsigned INTEGER，账号FK匹配原account_uid。隔离SQLite升级保留原消息，离线MySQL DDL已验证。降级阻止删除报告，回退代码保留扩展结构。集成并行分支时仍须对账其他迁移及唯一head。

## WhatsApp 接入、版本与正文范围（192）

`192_wa_sync_fencing` 父节点 186，号码避开并行未合并 187–191。新增 `ark_whatsapp_body_grants`（account_uid+user_id 唯一，MySQL 用户外键 INTEGER UNSIGNED，consent_version）、`ark_whatsapp_message_sources`（account_uid+provider+完整来源键 SHA256 唯一，source_key JSON、稳定 message_uid、exact/new/unverified）。不按文本、时间或昵称合并身份，LID 保留原键。

账号增加 provider、session_generation、consent_version、consent_state、crm_shared、ai_egress_allowed；旧行默认旧 Provider、待确认授权、客户共享和 AI 外发关闭。会话增加 history_state/gap_reason/earliest_seen_at/latest_seen_at/last_ingested_at；消息增加 source_revision/deleted_at，墓碑不被晚到历史复活。业务审计时间为北京时间。

旧账号、会话、消息、附件、游标及客户绑定不删除；仅清除临时二维码。events checkpoint 与规范消息、来源映射和已有 CRM 投影在同一事务提交。downgrade 禁止删映射，回退保留扩展 schema。认证不在方舟业务库：独立 Connector 单主机加密 SQLite 保存认证域、规范投影域、变更指针与租约；不能复制到多主机充当单活协调器。隔离 SQLite 升级及 MySQL 离线 DDL 不代替生产容量与锁验证；迁移执行证据见[交接文档](handoff.md)与对应发布记录。
## 绩效目标、快照与报告（203_perf_goals）

迁移接 `202_presale_order_revision`，新增 8 张表；来源为 `backend/alembic/versions/203_perf_goals.py` 与 `backend/app/perf_goal/models.py`。目标定义和计算口径见[绩效目标契约](requirements/2026-10-23-performance-goal-management.md)。

| 表 | 维护内容 |
| --- | --- |
| `ark_perf_goal_periods` | 年度目标周期、状态、版本及发布审计；`(year,name)` 唯一 |
| `ark_perf_goals` | 周期内人员的指标、年/季/月粒度与目标值；用户 FK 使用与 `ark_users.id` 一致的 unsigned 类型 |
| `ark_perf_goal_team_overrides` | 战队目标的自动值、系数、覆盖值、有效值与 stale 标记 |
| `ark_perf_goal_audits` | 目标对象、字段前后值、原因、操作人及北京时间 |
| `ark_perf_snapshots` | 统计周期、截止日、company/team/person 范围及截至 `as_of` 的指标 payload；同周期快照可更新，不是不可变财务快照 |
| `ark_perf_reports` | 时段、可见范围、关联快照、AI preset、Markdown/JSON 内容及生成状态 |
| `ark_perf_report_deliveries` | 报告渠道、目的地、投递状态、尝试次数与发送时间 |
| `ark_perf_goal_configs` | 按 key 保存配置 payload 及更新审计 |

快照、报告生成和投递是不同事实；定时任务与权限见 API 参考及源码，不由表存在推断通知已送达。

## 客户默认收货资料（204_portal_delivery_profile）

`ark_order_portal_accounts.delivery_json` 新增 nullable JSON，按采购账号保存联系人、电话、地址、城市/州、邮编和两位大写国家代码。旧账号为NULL；不回填或改写历史订单。保存复用账号 `row_version` 做并发检查，不增加 `auth_version`，不撤销当前登录。公司和客户身份仍从已绑定方舟客户取得。

迁移204接当前主线 `203_perf_goals`，只新增一列，downgrade拒绝删除已保存资料；隔离SQLite升级验证保留已有账号，生产迁移仍须经统一部署入口执行。实际执行记录见[交接文档](handoff.md)。

## 客户采购账号密码（183_portal_password_login）

ark_order_portal_accounts.password_hash为nullable VARCHAR(255)，保存员工配置或客户邮件激活时设置的 bcrypt 密码哈希；父revision182。无默认密码或迁移自动激活。重置增加授权/记录版本并撤销旧会话；明确恢复账号可激活invited成员。downgrade拒绝丢弃哈希，升级及备份/隔离恢复见deploy/customer-orders.md。


## 账号解锁（`178_account_unlock`）

`ark_account_unlock_audits` 记录被解锁用户、操作人 ID/用户名快照、解除的失败日志 ID 上界、失败次数和北京时间。用户外键为 MySQL `INTEGER UNSIGNED`，按 `user_id` 建索引；原 `ark_login_logs` 的状态、原因和时间不变。窗口内仅计入最近解锁边界之后的新失败，避免同秒失败被误清除。管理员解锁和密码登录以目标用户行锁串行化；重复解锁未锁定账号不写审计。迁移只新增表，父 revision 为 `177_portal_pi_header`；禁止删除审计数据的 downgrade，生产迁移走统一发布入口。

## 任务中心一期（`173_task_center`）

| 表 | 关键字段与约束 |
| --- | --- |
| `ark_task_modules` | `key` 主键（导航条目用路由 name）；`kind`、分组、标题、路由、排序、`owner_id`、有效标记、同步时间；个人分类按 owner 隔离。 |
| `ark_task_items` | 自增 `id` 派生 `T-<id>`；`owner_id`、`parent_id`、标题/描述/验收标准、优先级、状态/受阻原因、模块、截止日、排序/来源、创建/更新/完成/软删时间、`delete_batch`。按 owner+状态和 owner+父任务建索引。 |
| `ark_task_links` | 任务、类型、引用、标题、匹配方式/`status`、附加信息、创建时间；`(task_id, kind, ref)` 唯一。 |
| `ark_task_events` | 任务、操作者、事件类型、JSON 详情与发生时间；按任务索引。 |
| `ark_task_briefs` | `owner_id`、北京时间日期、简报内容/来源、推送/创建时间；`(owner_id, brief_date)` 唯一。 |

迁移父版本为 `172_workbench_lifecycle`。开发机不对共享库执行迁移；生产由统一发布入口检查并执行。


## 客户级素材标签（168_customer_media_customer_tags）

`ark_customer_media_customer_tags` 以 `(customer_id, dimension_id, tag_value_id)` 为联合主键，保存客户长期持有的标签，独立于预约单、设计任务和素材批次。`dimension_id`、`tag_value_id` 关联现有标签库，`created_by` 关联方舟用户，`created_at` 使用北京时间；按 `(tag_value_id, customer_id)` 建索引。新增标签采取追加和重复写幂等语义。迁移从未删除素材的既有打标记录按客户去重回填，不改动现有素材标签、目录或文件。2026-09-25 的生产恢复与验证见[恢复报告](reports/2026-09-25-migration168-collation.md)。

171 迁移增加可空 `display_value` 并从原标签值回填，唯一索引为 `(customer_id, dimension_id, display_value)`。此列保存客户专属名称；底层 `ark_tag_values` ID 仍作为素材关联键。客户改名不影响其他客户，删除客户绑定时同步删除该客户素材的标签关联，不删除共享的底层标签值。

生产库中客户标签表的 `customer_id` 为 `utf8mb4_0900_ai_ci`，素材批次表为 `utf8mb4_unicode_ci`。两列联结时需对客户标签侧显式使用 `utf8mb4_unicode_ci`，否则 MySQL 报 1267；素材预览与客户门户的标签查询均按此规则比较，不改变已有表和数据。

## 预售资金池与当批明细（179_presale_funding）

父 `178_account_unlock`；只新增七列，不猜测或回填历史资金用途，不改原回款金额、手续费、日期或凭证。`ark_invoices.presale_current_accessory/presale_current_handling` 可空 NUMERIC(14,2)，保存当前包装/手续费，与含历史费用的账本分离。`ark_invoice_items.presale_archived`、`presale_shipped_quantity` INT默认0，`presale_shipped_amount` NUMERIC(14,2)默认0；归档保留原商品ID、数量、价格、金额及小满UID，远端投影只使用实际已发数量金额。`ark_receipt_intents.purpose` 可空VARCHAR(32)、`bank_charge` 可空NUMERIC(14,2)，冻结首款用途及实际银行手续费；新预售省略手续费按零，历史NULL不擅自认定零。

`ark_receipts.purpose` 新增 `presale_advance`，复用原类型列。V2结算quote保存资金用途、原收款分配、手续费、余额及人工末批；保留V1历史报价。取消只释放分配，收款本身保留；用途纠错保留已取消报价的历史含义。迁移downgrade拒绝删除财务或发货事实。

## 预售结算与汇总回款（166_presale_settlement）

2026-10-13 行为扩展（无 schema 迁移）：ark_shipment_settlements.quote.payment_term 冻结 pay_first|ship_first，历史缺字段按先付款；复用原快照金额与 ark_settlement_applications 记录批次应收和真实回款引用，欠款通过应收减生效应用计算，不创建虚拟 Receipt。ark_receipt_logs.action=credit_effective 保存先出库批次补款曾生效事实，撤生效不能变成普通欠款；可复用多批的原定金/预付货款不套用单批补款标记。详见 [批次约定](requirements/2026-10-13-presale-credit-batches.md)。

开发分支新增 `170_presale_freight_name`（父 `169_pcw_customer_workbench`）：为 `ark_receivables` 增加唯一的 `remote_order_name`、冻结的 `remote_payload` 和摘要，以及发送令牌、租约、错误和版本列；为 `ark_shipment_outbounds` 增加首次远端明细核验快照和 `last_check_attempt_at`，分别用于确认实际出库时固定行 ID/成本单价、以及远端读取失败后的公平轮询。运费目标在远端写入前先预留可匹配名称；远端 ID 回读核验后绑定。生产迁移仍只能经候选发布入口执行，本地未对共享数据库升级。

父 revision 为 `164_battle_posters`。八个新账本表，不更新原订单金额、不回填推测历史预售记录；详细实施限制见 [实现报告](reports/2026-09-23-presale-implementation.md)。

| 表 | 责任及约束 |
| --- | --- |
| ark_shipment_settlements | 每批报价快照/状态/版本/请求摘要；唯一 invoice_id+sequence、settlement_no、request_key |
| ark_outbound_link_proofs | 小满出库关联证明；主键 source_key+outbound_id。保存远端更新版本、列表时钟、状态、总数量、关联订单 ID；随镜像写入，可按小满来源重建 |
| ark_shipment_settlement_items | 原始商品行 ID、数量、金额及远端行快照；唯一 settlement_id+invoice_item_id，商品行删除 RESTRICT |
| ark_receivables | 商品/运费应收、客户币种、远端映射；business_key 与可空 remote_order_id 唯一 |
| ark_receipt_batches | 一笔客户付款的总额、手续费、日期、方式、幂等键和版本 |
| ark_receipt_batch_attachments | 共享凭证关联；attachment_id 唯一，不能跨付款批次复用 |
| ark_settlement_applications | 款项对结算的 reserved/applied/released 分配；settlement_id+receipt_id+component 唯一 |
| ark_shipment_outbounds | 未来投递器的冻结 payload/hash、租约和远端映射；settlement_id、outbound_no、可空 remote_id 各唯一，目前无投递执行器 |
| ark_settlement_events | 创建、暂停、恢复、取消的操作者、原因与北京时间审计 |

2026-10-26 扩展（d6e56d82 已部署，无 schema 迁移）：结算终态 `cancelled_keep_freight` 表示商品已撤销、原运费保留。其商品应用必须 released，原报价冻结的运费应用必须 applied 且足额对应原 bound 运费目标，保留原金额和资金来源；不修改 Receipt。商品数量、商业调价抵扣及活动批次口径将其视为已撤销，运费财务汇总继续包含它。重建批次的 quote JSON 冻结 `retained_freight_settlement_id` / `retained_freight_amount`，不重复建立运费应收。撤销证明复用不可变 `shipment_create_cancelled` 审计及 `outbound-delete/outbound_deleted` 回执，原出库任务保留远端 ID、快照和错误，状态改 cancelled，不能被读回或重试复活。

`ark_receipts` 新增 batch_id、receivable_id 外键和索引，purpose 默认 ordinary（新增用途 presale_deposit/presale_goods/freight）；唯一 batch_id+receivable_id；xiaoman_order_id 改可空以表达运费目标未建立。金额 NUMERIC(14,2)，时间由 beijing_now 写入。单活动批次由原订单锁和服务校验保证。迁移只做新增/放宽可空，不允许 downgrade 删除财务事实。

## 临时战报（162_battle_reports）

奖项扩展迁移 `197_battle_awards`（父 `196_domestic_commission`，本地实现未部署）为 `ark_battle_reports` 增加 `award_kind VARCHAR(24) NOT NULL DEFAULT 'gmv'` 和可空 `award_rules JSON`。旧战报默认gmv；规则快照含附件2025美元基数gmv_2025_usd、入职日、source_sha256、push_start_date及Excel I列美元目标target_gmv_usd，与配置更正及审计同事务。奖项currency=USD，人民币只用于奖金，年度直接以USD实绩比较附件USD目标；旧target_usd仅供gmv，奖项目标不写该列。迁移只加列，downgrade拒绝删除奖项基数，应用回滚保留数据。业务镜像保持只读；无需复制或修正OKKI订单。

| 表 | 责任与关键约束 |
| --- | --- |
| `ark_battle_reports` | 名称、日期范围、目标截止时间、draft/published/archived、visibility、USD币种、order_gmv_roster_v1口径、version、创建人及时间 |
| `ark_battle_report_members` | report_id/ark_user_id外键（用户ID匹配MySQL INT UNSIGNED），OKKI账号与姓名/活动小组快照、组长标记、可空NUMERIC(16,2)目标、目标version与修改时间；唯一(report_id,ark_user_id)及(report_id,okki_user_id) |
| `ark_battle_report_audits` | report_id外键及索引，actor_id、action、before/after JSON、reason和创建时间；与目标或配置修改同事务提交 |

北京时间日期/时间，目标未填为NULL。成员表report_id索引；已有绑定改变不自动替换历史OKKI身份。查询只读业务镜像 `okki_orders` 与 `customer_info`，不复制成交账本、不改订单、不依赖采购节固定周期。162父节点161_invoice_lifecycle，downgrade拒绝删除目标/审计，不执行生产迁移或历史回填。详见 [实现与验收](requirements/2026-09-22-battle-report.md)。

## 云存储队列与可替换文件引用（159）

| 表 | 责任与关键约束 |
| --- | --- |
| `ark_storage_transfers` | `id=SHA256(domain + NUL + key)`；保存不可变文件键、源实例、大小、SHA256、MIME、pending/running/ready/deleted状态、重试次数、租约令牌/到期与下次执行时间。按实例/status/next_attempt_at索引领取；删除墓碑保留，防止迟到上传重新暴露文件 |
| `ark_storage_aliases` | 同样以domain+logical_key摘要为主键；`target_key`指向不可变对象，NULL表示显式删除。用于展会固定场景名和色块工作台逻辑文件名；先上传新对象，再在行锁事务中切换引用并登记旧对象墓碑 |

| `ark_storage_publications` | 色块分片完成操作的不可变回执，主键绑定domain/key/upload identity，与别名切换同事务提交；响应丢失后重试只返回原结果，不复活已删除或被替换文件 |

时间列均为北京时间。客户素材继续使用原表的 `storage_provider/object_key`，仅在完整回读校验后受控切换provider。159依赖158，禁止开发机升级共享生产库；downgrade不自动删除队列或引用数据。

## 回款同步恢复（175_receipt_recovery）

`ark_receipts` 新增可空 `send_phase`、`recovery_kind`、`next_attempt_at` 和默认 0 的 `recovery_attempts`；后两类调度字段有索引。历史阶段保持 NULL，不能推测未发送。

| 表 | 责任与关键约束 |
| --- | --- |
| `ark_receipt_attempts` | token 主键、receipt_id BIGINT FK/索引、发送摘要、准确远端 ID/编号、handled_at 与创建时间；先保存返回证据，再接纳唯一映射 |
| `ark_receipt_index_states` | 租户摘要 source 主键、最小完整快照/校验摘要 JSON、租约令牌/截止、发布时间；跨实例租约与事务原子发布 |

新增时间均为北京时间。父 revision 为 174，迁移只新增字段/表；保留历史金额、费用、财务状态，不进行发送阶段回填，downgrade 拒绝删除证据。详见[实现与验收](requirements/2026-10-08-receipt-sync-recovery.md)。

## 回款管理（156_receipt_management）

| 表 | 责任与关键约束 |
| --- | --- |
| `ark_receipts` | 原币回款账本及持久发送状态；invoice_id FK，receipt_no/request_key/auto_key/远端回款ID各自唯一；金额NUMERIC(14,2)，version、attempt_token、lease_until防重复与迟到覆盖 |
| `ark_receipt_intents` | 每张库存单唯一意图；invoice_id唯一FK；draft→armed→ready→converted；eligible区分新单自动资格，保存截图/金额与订单同步租约 |
| `ark_receipt_attachments` | UUID资源ID、存储键唯一、SHA256/MIME/大小、上传人、可空invoice_id/receipt_id FK；图片在固定主存储目录，数据库不存二进制 |
| `ark_receipt_logs` | receipt_id FK、操作、原因、操作人和北京时间；保留创建/修改/重试/核对审计 |

回款 status=active/voided，sync_status=pending/syncing/synced/failed/uncertain；collect_status=0/1/NULL，与同步结果独立。所有普通时间列采用北京时间；回款日期为业务日期。数据范围由关联订单推导，创建人仅作审计。作废不删除账本，凭证绑定与日志保留；未做历史回填，downgrade拒绝删除财务数据。

迁移父节点155_announcements，已确认154→155→156单head。凭证多实例配置、原币余额去重口径、备份及生产启用限制见[实现说明](requirements/2026-09-17-receipt-management-implementation.md)。

## 站点 AI 网关（146_ai_site_gateway）

- `ark_ai_gateway_apps`：站点身份、负责人、密钥 SHA-256/掩码、启停、日/分钟/并发/输出限额、创建/更新人和北京时间。key_hash 唯一；owner_user_id 的 FK 使用 INT UNSIGNED 与真实 ark_users 一致。
- `ark_ai_gateway_app_presets`：app_id BIGINT + preset_id INT 联合主键，分别关联应用与现有 AI Preset。独立于 MCP/员工权限。
- `ark_ai_gateway_requests`：准入账本；`(app_id, request_id)` 唯一，索引 `(app_id, created_at)`、`(app_id, status)`。保存归属及预设/模型快照、pending/success/error/timeout/unknown、可空 AI log FK、可空 token 与 usage_status、耗时、脱敏错误、时间和解除占用审计。无消息/回答正文。

日/分钟限额以准入记录计数；pending/unknown 持续占并发，不能由日志清理或过期任务自动释放。所有普通时间列由 beijing_now 写入；新表不物理清理历史，生产回滚不得 downgrade 删除账本。迁移仅新增三表，父 revision 为 145_domestic_order_guest。

> 本文档由 CLAUDE.md 瘦身治理（2026-07-03，见 docs/2026-07-03-architecture-assessment.md G-1）拆出。
> 变更 API/表结构/模块行为时**同步更新本文件**。

## 公海规则配置（迁移 138_public_pool_rules）

新增 `ark_public_pool_rule_configs`：固定主键 `id=1`（CHECK）、递增 `version`、`rules_json`、`quotas_json`、`updated_by`（unsigned用户外键）、`updated_at`（北京时间）。不重写任何客户/订单数据，不预置生效规则。管理员首次保存后启用；新批次把配置与评估时间冻结到既有 `ark_sales_public_pool_batches.selection_snapshot`，修改全局配置不会改变已创建批次。


## 命名宪法（2026-07-08 起对增量强制，评估见 docs/2026-07-08-db-naming-assessment.md；check_conventions.py 机器检查）

**表名**
1. 新表一律 `ark_<domain>_<entity>`，entity 用**复数**（`ark_invoices`、`ark_production_orders`）
2. 日志类统一 `_logs` 复数；单行配置表用 `_settings`；不把第三方系统名嵌入新表名
3. 关联表也走 `ark_` 前缀；用 `Table()` 声明的关联表必须在本文档登记（盘点工具会漏 `Table()`，全库现仅 `ark_asset_tags`）

**字段**
1. 审计四件套：`created_at` / `updated_at` DATETIME + `created_by` / `updated_by` INT（=ark_users.id）。存姓名一律 `xxx_name` 后缀，禁止用 `created_by` 存字符串
2. 软删除用 `deleted_at` DATETIME NULL；`is_active` 仅表示"启用/停用开关"，不当软删用；`deleted_flag`/`is_deleted` 禁止新增
3. 备注统一 `remark`；禁用 `note`/`notes`/`comment` 作列名；状态用 `status` 禁 `state`；操作人不再新增 `operator`/`operator_id`
4. 布尔列 `is_` 前缀；外键列 `<entity>_id`；**新列必须带 `comment=` 注释（中文优先，术语/外部系统字段可英文），新表必须带表注释**；枚举/状态列把可选值写进注释，金额列注明币种口径

**迁移**：revision ID `NNN_动词_对象` ≤32 字符；重命名类迁移必须写可逆 `downgrade()`

## 数据库

- 提成库 `commission_db`：读写，存放提成系统自有数据
- 业务库 `lsordertest`：只读，跨库查询订单/回款原始数据
- 两库在同一 RDS 实例，通过库名前缀跨库访问
- 生产后端使用 `ark_app@%`：`commission_db.*` 授予 `SELECT, INSERT, UPDATE, DELETE`，`lsordertest.*` 授予 `SELECT`；唯一跨库写例外是 `lsordertest.okki_receipts.collection_date` 的列级 `UPDATE`，由回款修复服务写入并在 `ark_receipt_repair_log` 审计。迁移与 DDL 由单独 DBA 账号执行。

## 统一客户经营库（迁移 126，2026-08-31）

迁移 126 将公海背调、智能搜索、客户池、客户机会台和经营雷达统一到一个客户域。`ark_customer_accounts.id` 是唯一客户主键；主档代表公司或商业账户，`canonical_company_name` 可以为空，不能用公司名、个人邮箱或联系人姓名作为身份键。阿里、OKKI、Google、官网、LinkedIn 等只作为来源，经过身份解析、事实化和证据绑定后进入方舟；下游 Agent 只读方舟。

迁移冻结了 **39 张表、778 个字段**的 MySQL 物理契约。每张表都有数据库 `TABLE_COMMENT`，每个字段都有 `COLUMN_COMMENT`；完整逐字段类型、约束和备注保存在 `backend/alembic/versions/126_unified_customer_domain_schema.json`，并由 SHA-256 固定。2026-08-31 在 MySQL 8.4.11 严格模式下通过 `information_schema` 核验：空表备注 0、空字段备注 0。

| 分层 | 表 | 职责 |
|---|---|---|
| 客户身份 | `ark_customer_accounts`、`ark_customer_names`、`ark_customer_external_identities`、`ark_customer_resolution_keys`、`ark_customer_relationships` | 公司/商业账户主档、名称别名、外部身份、解析键和公司关系；弱身份只能形成候选，不能自动合并 |
| 联系人与触点 | `ark_customer_contacts`、`ark_customer_contact_points`、`ark_customer_contact_relationships` | 联系人、邮箱/电话/社媒触点和联系人—公司任职关系；个人邮箱归联系人，不等于公司身份 |
| 来源、事实与证据 | `ark_customer_source_records`、`ark_customer_facts`、`ark_customer_fact_evidence_links`、`ark_customer_fact_conflicts`、`ark_customer_events`、`ark_customer_annotations` | 不可变来源版本、可计算事实、证据链接、冲突、业务事件和人工标记；推断与原始事实分开保存 |
| 档案与 Agent 上下文 | `ark_customer_profile_versions`、`ark_customer_agent_contexts`、`ark_customer_list_projections` | 可迭代档案版本、面向 Agent 的受控上下文和列表投影；Agent 必须携带所读档案版本及事实/证据 ID |
| 归属与治理 | `ark_customer_assignments`、`ark_customer_object_ownerships`、`ark_customer_change_proposals`、`ark_customer_agent_run_scopes`、`ark_customer_suppression_registry` | 唯一主负责人、合并后逻辑归属、高影响变更提案、Agent Run 数据范围和禁止联系/抑制登记 |
| 沟通与订单 | `ark_customer_conversations`、`ark_customer_messages`、`ark_customer_conversation_analyses`、`ark_customer_orders`、`ark_customer_order_items` | 阿里/邮件/社媒等会话消息及分析、OKKI 订单与明细；订单决定真实成交与采购周期，不由机会状态替代 |
| 获客与公海 | `ark_sales_search_jobs`、`ark_sales_search_results`、`ark_sales_search_result_sources`、`ark_sales_public_pool_batches`、`ark_customer_target_matches`、`ark_customer_acquisition_attributions`、`ark_customer_research_tasks`、`ark_customer_qualification_reviews`、`ark_customer_sync_cursors` | 目标画像快照、搜索候选及逐来源证据、公海批次、目标匹配、归因、背调、资格审核和同步游标 |
| 机会与行动 | `ark_customer_opportunities`、`ark_customer_opportunity_events`、`ark_customer_actions` | 客户机会当前态、不可变机会事件和经营雷达行动；完成行动必须落真实销售活动事件，不能把建议当成已触达 |

`ark_sales_target_profiles` 保留原表，并由迁移增加版本化策略字段；`ark_inquiry_import_batches`、旧 `ark_sales_companies/contacts/research_*`、旧 `ark_customer_profiles/profile_events` 等重复主档在切换时删除。回款、物流、售后、展会数据不在本期客户档案范围内。

关键数据库不变量：

- 公司名是可验证属性，不是必填身份键。仅有个人名/个人邮箱时创建 provisional 客户与联系人，再通过公开商业证据反查公司；禁止调查私人社会关系。
- 一个客户同一时刻最多一个有效主负责人；无有效主负责人表示进入公海，是否“可领取”必须结合资格、DNC、冷却期、团队和额度实时计算。
- 来源记录不可变；事实必须保存置信度、方法版本、分类、可见范围和证据。冲突不静默覆盖。
- 合并、拆分、主负责人转交、DNC 设置/撤销和重大风险确认走 `ark_customer_change_proposals`，审批与执行分离并校验档案版本。
- 迁移 126 无 downgrade，必须通过 `scripts/customer_domain_cutover.py` 的维护窗证据链执行；禁止直接运行裸 `alembic upgrade head` 完成这次重建。

**业务库常用表口径（lsordertest，OKKI 同步投影，只读）**：
- `customer_info` — 客户主表（company_id bigint 主键，company_name，country_name，**owner_user_ids JSON 数组**=归属 OKKI user_id 列表、空数组=公海；私海过滤用 `JSON_CONTAINS`）
- `customer_contacts` — 客户联系人（company_id→customer_info，name/email/tel/is_main；发票录入「按联系人搜客户」数据源，2026-07-14 起）
- `customer_contact_socials` — 联系人社交账号（customer_id→customer_contacts.customer_id，platform/value；社媒客户 MCP 查询源）
- 社媒客户 MCP 查询索引（2026-07-22，业务库手工在线 DDL，不进 Alembic）：`customer_info.idx_social_mcp_customer_email(email(191))`、`customer_contacts.idx_social_mcp_contact_phone(tel)`、`customer_contact_socials.idx_social_mcp_social_value(value(191))`
- 订单智能分析索引（2026-08-13，业务库幂等在线 DDL，不进 Alembic）：`okki_orders.idx_order_intel_user_account_date(user_id, account_date)`，加速个人范围和由团队成员反查订单的日期区间查询；执行 `cd backend && python -m scripts.ensure_order_intelligence_indexes`

**主要业务表（commission_db）**：
- `ark_semifinished_materials` — 半成品主数据；`(size,color_key)` 唯一，数量业务统一用 g，颜色类型描述物料本身（solid/t/named_t）。
- `ark_semifinished_product_mappings` / `ark_semifinished_product_components` — OKKI 产品解析快照与半成品组成；产品唯一键 `(source_type,product_id)`，组成比例合计由服务层保证为 1，自动结果可进入 `needs_review`。
- `ark_semifinished_orders` / `ark_semifinished_order_items` — 手工或随生产订单创建的半成品订单及明细；状态 `submitted/partial/completed/terminated`，订购量和累计入库量均为 `DECIMAL(14,3)` g。
- `ark_semifinished_inventory_balances` — 每物料唯一余额快照，分 `on_hand_grams` 与 `reserved_grams`；可用量实时计算为实存减占用，更新时持有行锁。
- `ark_semifinished_inventory_ledger` — 不可变库存流水；全局 `idempotency_key` 唯一，记录变化后实存/占用、业务来源及操作人。
- `ark_semifinished_cart_plans` — 生产购物车行的半成品同步下单计划；购物车数量变化时按比例缩放，创建生产订单后级联删除。
- `ark_invoice_semifinished_allocations` — 发票当前已出库量和 OKKI 同步期间待处理差额；`(invoice_id,material_id)` 唯一，`pending` 批次通过 `operation_key` 串联预占、完成或释放。
- `ark_invoice_sync_logs.inventory_operation_key` — 121 迁移新增；把 OKKI 成功日志与本次半成品预占批次精确关联，管理员恢复时禁止用历史成功日志误确认新批次。
- `ark_invoice_items.semifinished_enabled` / `semifinished_plan` — 生产型发票行是否使用半成品及当次计划快照；JSON 只保存 `material_id/quantity_grams`，同步前重新校验已审核映射。
- `sys_dict` — 系统字典（type, code, label, sort, is_active）；`(type, code)` 唯一索引。GMV 钉钉日报复用三个保留 type：`dingtalk_gmv_team`（部门/队长）、`dingtalk_gmv_member`（人员/所属队/是否排除）、`dingtalk_gmv_admin`（明确勾选的管理员接收人），不增加专用配置表；三个 type 从通用字典列表/读取中隐藏，通用 CRUD 明确拒绝，只能经 `dingtalk:admin` 专页校验后写入
- `dingtalk_message_log` — 钉钉消息日志；GMV 日报用 `related_type + related_id` 标识日期、队伍/管理员接收人，保存首次消息快照并实现成功幂等、失败重试
- `ark_permissions` — 权限表（code 唯一, module, action, label；046 起新增 **kind** page/action/data、**is_legacy** 下架标记、**sort**；seed 为 upsert，元数据每次启动刷新）
- `ark_permission_audit` — 角色权限变更审计（046 迁移：role_id/role_name, operator, added_codes/removed_codes JSON）
- `ark_waybills` — 运单录入表（waybill_no 唯一，carrier, recipient_name, recipient_country, ship_date, status, estimated_delivery_date, entry_source, created_by）；通过图片 OCR 或手动录入
- `shipment_tracking` — 运单跟踪表（waybill_no, carrier, current_status, unified_status, last_pushed_status, dingtalk_user_id, short_code, estimated_delivery_date, deleted_at）；轮询自动维护，`unified_status` 为统一状态码（picked_up/in_transit/customs_hold/out_for_delivery/delivered/exception），`last_pushed_status` 防重复推送；`deleted_at` 软删标记（056 迁移，与 `is_active` 轮询开关语义分离，已删行对列表/详情/统计不可见，钉钉重新提交自动恢复）
- `ark_short_links` — 短链记录表(short_code VARCHAR(8) UNIQUE, original_url TEXT, created_at, click_count);承载 `https://leshine.work/s/{code}` 跳转,与历史 `shipment_tracking.short_code`(8 位旧承运商短码)共用 `/s/{code}` 路由
- `design_schedule_request` — 拍摄预约申请；`shoot_type VARCHAR(255)` 逗号分隔多选值，`customer_level VARCHAR(64)`，`props_requirement VARCHAR(512)` 逗号分隔道具要求，`preferred_designer_id INT` 期望设计师
- `design_schedule_task` — 设计排期任务；`shoot_type VARCHAR(255)` 逗号分隔多选值
- `design_request_attachment` — 预约附件（file_name, file_path, file_size）；物理文件存 `backend/uploads/design/`
- `design_unavailable_date` — 设计不可预约日(date, period am/pm/NULL=全天, reason);`(date, period)` 唯一约束,reason 用于甘特图 hover 展示
- `ark_ai_providers` — AI 服务提供商配置（name, provider_type, api_base, api_key 加密存储, api_type: openai/anthropic, extra_headers JSON, timeout_sec, runtime_config JSON）。迁移 `254_ai_provider_runtime` 增加 runtime_config 存储可维护的协议路径、认证映射、独立超时、重试及探测参数；不存 API Key，凭据继续使用加密列。另仅对 Grok 预设缺失的尺寸映射/参考数作一次性回填，保留用户已有值。
- `ark_ai_presets` — AI 预设（preset_name, provider_id, model, system_prompt, parameters）
- `ark_ai_call_logs` — AI 调用日志（caller_module, preset_name, tokens, duration_ms, status）
- `ark_shipping_daily_reports` — 物流日报（user_id, report_date, html_content, short_url, is_pushed）；`(user_id, report_date)` 唯一约束，每日 08:30 自动生成
- **项目雷达（257 迁移，一期候选）**：目标与个人订阅分离，业务时间均为 naive 北京时间，外部带 offset 时间先换算再落库。
  - `ark_project_radar_target` — 全局追踪目标；`canonical_url` 保留归一地址，`url_hash` 为唯一键；版本、Release 日期、Star、协议、语言等事实与 AI 解读分列；含 ETag、读取状态、连续失败与扫描配置。
  - `ark_project_radar_tracked_page` — 网站 changelog/RSS/价格/文档追踪页；保留最多 1024 字符的完整地址，以 `(target_id,url_hash)` 唯一去重，`url_hash` 是完整地址的 SHA-256。
  - `ark_project_radar_update` — Release、tag 或页面文本变化产生的更新；`(target_id,event_key)` 幂等，保留规则/AI 分级、理由、摘要与原文证据。
  - `ark_project_radar_subscription` — 个人收藏；`(user_id,target_id)` 唯一，含状态、关注级别、标签、笔记 `remark`、字段锁 `overrides`、AI 建议、未读和普通推送冷却；`removed_at` 软删除，30 天内可恢复。
  - `ark_project_radar_source` — 个人来源，保留原始链接、渠道与输入，`ingest_job_id` 防止任务重试重复追加来源。
  - `ark_project_radar_snapshot` — 去噪正文压缩快照，保留最近 5 版和文本 hash。
  - `ark_project_radar_ingest_job` — 持久收录任务，`request_key` 唯一，含候选、结果、错误与重试次数。
  - `ark_project_radar_dialog` — 每人一个候选/补充/卡片上下文，含过期时间。
  - `ark_project_radar_user_setting` / `ark_project_radar_global_setting` — 个人早报设置与全局扫描设置。
  - `ark_project_radar_scan_run` — 每日扫描健康度，记录成功/失败数。
  - `ark_project_radar_digest` — 早报；`(user_id,digest_date)` 唯一，保存正文、投递状态和钉钉回执。
  - `ark_project_radar_delivery` — 订阅与更新的个人投递关系；`(subscription_id,update_id)` 唯一，防止重复推送。
  - `ark_project_radar_outbox` — 钉钉异步消息发件箱，`dedup_key` 唯一，失败可见，不把网络不确定结果冒充成功。
  - 同迁移为 `project_radar_type`、`ark_module` 字典播种，并在存在启用 Provider 时创建默认关闭的 `ark_project_radar_analyze`、`ark_project_radar_update_classify` 预设；启用前需在 AI 接入管理配置模型。
- `ark_insight_sources` — 信源配置表（name, source_type, url, keywords JSON, exclude_keywords JSON, proxy_url, css_selector, request_headers JSON, config_json JSON, fetch_interval_hours, is_active, pipeline, sort_order）；source_type 扩展为 `google_alerts_rss/pinterest_scrape/google_trends_rss/amazon_bestseller/competitor_rss/competitor_html/aihot_api/xpoz/competitor_monitor/perplexity/amazon/manual`；config_json 存差异化配置（cron/target_accounts/monitor_fields 等）；keywords 做「包含」过滤，exclude_keywords 做「排除」过滤，proxy_url 供 Google Alerts / Trends / Pinterest 走代理
- `ark_safety_stock` — 安全库存配置（product_id UNIQUE, safety_stock, lead_time_days, safety_factor, source: 0手动/1公式/2TFT）
- `ark_stock_daily_reports` — 安全库存日报（report_date UNIQUE, shortage_skus/warning_skus JSON, dingtalk_sent）
- **生产订单（025/026 迁移）**：
  - `ark_production_orders` — 生产订单主表（order_no UNIQUE, status 0已提交/1已终止/2已完成, deleted_flag 软删, created_by, remark；新写入的 created_at/updated_at 均为北京时间；123 只平移写路径确定为 UTC 的历史 created_at，历史 updated_at 因 ORM UTC 与 SQL NOW() 混写不盲改）
  - `ark_production_order_items` — 生产订单明细（order_id, product_id, product_name, model, spec_info, order_qty, received_qty, status, is_urgent SmallInteger, expected_delivery_date Date, remark；无独立软删字段，靠 FK CASCADE 跟随订单删除）
  - `ark_production_cart` — 生产购物车（user_id + product_id UNIQUE, product_name, model, spec_info, order_qty, remark）
  - `ark_production_audit_log` — 生产订单审计日志（order_id, action, old_value, new_value, operator_id）
  - `ark_platform_time_backup_123` — 123 时间治理迁移对 58 张表、142 个经逐写路径确认的 UTC-naive 字段保存逐表/逐行/逐字段原值；仅用于核对和可逆回滚，不参与业务查询。存在 `NOW()`/旧 UTC/外部时间混写证据的列（如素材 `updated_at`、设计生图提示词模板时间）不猜测平移。
  - `ark_production_print_logs` — 打印日志（039 迁移，order_id, order_no, scope order/category, category_index, category_label, item_ids_json JSON, printed_by, printed_by_name, printed_at）
- **生产报工（027 迁移）**：
  - `process` — 工序基础表（name UNIQUE, description, sort_order, status 0禁用/1启用）
  - `process_route` — 工序路线表（name UNIQUE, description, status）
  - `process_route_step` — 路线明细（route_id + step_order UNIQUE, route_id + process_id UNIQUE; FK route CASCADE, process RESTRICT）
  - `product_process_route` — 产品路线绑定（product_id BIGINT UNIQUE, route_id; 一个产品只绑一条路线）
  - `order_product_process_progress` — 工序进度（order_product_id FK ark_production_order_items CASCADE, process_id, route_id, step_order, status 0待完成/1已完成, completed_at, completed_by_user_id, completed_by_wx_id）
  - `user_process_binding` — 用户工序绑定（user_id + process_id UNIQUE）
  - `ark_users` 新增 `wx_id VARCHAR(100) UNIQUE` — 微信原始 ID（FromUserName），报工时匹配方舟账号
  - `ark_users` 新增 `okki_department_id BIGINT` + `okki_department_name VARCHAR(100)`（068）— OKKI 业绩归属部门（推单 departments 必填；选项从 okki_orders 聚合，id=0「我的企业」合法）
- `ark_insight_reports` — 洞见报告表（report_type: industry_daily/ai_tools/shop_analysis/competitor_analysis/inquiry_analysis/intelligence_overview, report_date, html_content LONGTEXT, file_path, source_data JSON, status: pending/published/failed/generating/completed, trigger_type: manual/scheduled, date_range_start/date_range_end, item_ids JSON, config_snapshot JSON, is_pinned）；`(report_type, report_date)` 为业务唯一键，幂等生成覆盖旧记录
- `ark_case_library` — 业务员案例库（title, scenario, what_was_done, result, customer_name, customer_country, communication_channel, communication_period, total_rounds, final_result, background_check_status, tags JSON, rounds_analysis JSON, dimension_scores JSON, golden_phrases JSON, red_flags JSON, core_strengths JSON, result_analysis JSON, improvements JSON, next_actions JSON, ai_draft JSON, user_corrections JSON, original_content, source_type, uploaded_by, share_person, share_date, status: draft/published/archived/processing/failed, like_count, view_count）；AI 整理时加载 `chat-analysis SKILL` 进行分析，支持用户评价修正；作者可编辑/删除自己的案例，admin 可编辑/删除全部
- **情报采集库（3 张表，021 迁移）**：
  - `ark_insight_items` — 情报条目（source_id, source_type, collected_at, published_at, original_url, title, content_mode: full_text/summary, content_md LONGTEXT, credibility_score 1-5, credibility_label: verified/plausible/uncertain/unverifiable, credibility_note, tags JSON, item_type, related_competitor, is_featured, status: active/archived/flagged, xpoz_post_id, like_count, comment_count, media_type, ai_signal, ai_meaning, ai_action_hint, priority: high/medium/low）
  - `ark_insight_collection_logs` — 采集任务日志（source_id, run_at, status: success/partial/failed, items_fetched/written/filtered, error_message, duration_ms）
  - `ark_insight_schedule_rules` — 速览定时生成规则（rule_name, is_active, cron_expression, config_json, notify_dingtalk, last_run_at）
- **外部账号绑定（2 张表，031 迁移，auth/models.py）**：
  - `ark_user_external_bindings` — 用户外部账号绑定（provider + external_account_id 唯一，ark_user_id FK ark_users，binding_status active/inactive/conflict/pending，软删 deleted_at）
  - `ark_external_binding_candidates` — 外部账号绑定候选（provider + external_account_id 唯一，suggested_user_id 自动匹配，candidate_status pending/bound/ignored）
- **统一客户经营（迁移 126）**：客户机会、机会事件和经营行动均以非空 `customer_id` 关联本文顶部的统一客户主档；迁移 031/034 的导入批次、活画像和 `profile_id` 关联已退役。
- **素材管理（7 张表，020 迁移；078 标签体系 v2 加列）**：
  - `ark_tag_dimensions` — 标签维度（078 加 `is_visible` 可见开关=新旧体系并存/退役机制、`is_managed` 系统托管标记——色系维度由派生脚本独占写入禁人工编辑）
  - `ark_tag_values` — 标签值（078 加 `name_en` 英文名、`aliases` JSON 别名数组（agent 检索匹配用）、`parent_value_id` 自引用 FK unsigned——内容子类挂内容大类/产品型号挂产品族）
  - `ark_assets` — 素材主表（078 加 `orientation` 画幅 landscape/portrait/square，上传时自动算，存量由 `scripts/tag_taxonomy/retag.py` 回填）
  - `ark_asset_versions` — 版本历史
  - `ark_asset_tags` — 素材-标签关联
  - `ark_asset_permissions` — 权限
  - `ark_favorite_folders` — 收藏夹
  - `ark_favorite_items` — 收藏项
  - `ark_download_logs` — 下载日志
- **发色数字化（7 张表，022 迁移）**：
  - `ark_color_palette` — 基础色号（industry_code, hex_code, rgb, lab, hsl, undertone, color_family, pantone_tcx）
  - `ark_color_blend` — 混合色号（blend_code, blend_type, computed_hex, source）
  - `ark_color_blend_component` — 混合色成分（blend_id, palette_id, position, weight, sort_order）
  - `ark_competitor_color_watch` — 竞品色号监控（brand, color_code, extracted_hex, social_mentions_30d, popularity_score）
  - `ark_color_trend_data` — 色彩趋势时序（color_family, data_source, period_date, raw_value, normalized_score）
  - `ark_color_swatch_image` — 色板图生成记录（palette_id/blend_id, prompt, model_used, image_path, delta_e, pass_check, status）
  - `ark_pantone_reference` — Pantone 参考色库（AI 生图提示词使用 Solid Coated V5 3219 条；另保留其他 collection；pantone_code, hex_code, rgb, lab, collection）
- **色板库与色差仪测量（3 张表，210/211 迁移）**：
  - 迁移 `210_color_swatch_library` 接 `209_invoice_item_groups`，新增下列三表；`211_color_measure_record_type` 随后增加标准/批次类型及位置标签，历史测量默认 `record_type=standard`。
  - `ark_color_library_swatches` — 公库/私库色板（私库绑定客户，同库同客户下色号+尺寸唯一）；`stat_*` 为**标准色板测量**参与组重算的平均 Lab、组内平均/最大 ΔE00 与对基准 ΔE00
  - `ark_color_library_measurements` — 测量组（一行一次 CRC 有效 44 帧，原始值不可改，只能剔除 `is_included=0`，剔除原因可空）。211 新增 `record_type`（`standard`=标准色板，参与色板统计；`batch`=批次产品，只与标准平均 Lab 比对 ΔE*ab，不改色板统计、不随晋升复制）、`position_tag`（`sys_dict: color_measure_tag`，新测量必填；211 之前的历史行为空）与 `position_label`（标签名快照）。详情接口不再返回已剔除组
  - `ark_color_library_events` — 审计事件（新建、修改、测量、剔除/恢复、晋升）
  - `sys_dict.color_measure_tag` — 测量位置标签（211 种子：样本头部/中部/尾部/头部1/4处/头部1/2处，已存在同编码不覆盖），在字典管理页维护
- **WhatsApp 同步（7 张表，035 迁移）**：
  - `ark_whatsapp_accounts` — 已绑定 WhatsApp 账号（account_uid UNIQUE, ark_user_id FK, phone_number, status binding/active/revoked, connector_status）
  - `ark_whatsapp_bind_sessions` — 扫码绑定会话（bind_session_uid UNIQUE, ark_user_id FK, status pending/scanning/bound/expired/failed, qr_code_url）
  - `ark_whatsapp_conversations` — 会话投影（conversation_uid UNIQUE, account_uid + chat_id 唯一, contact_phone, contact_name, is_group, last_message_at）
  - `ark_whatsapp_messages` — 消息投影（message_uid UNIQUE, account_uid + external_message_id 唯一, direction in/out, content_type text/image/video/document, content_text, sent_at）
  - `ark_whatsapp_attachments` — 附件元数据（message_uid, file_name, mime_type, file_size, storage_url）
  - `ark_whatsapp_pull_cursors` — 增量拉取游标（account_uid + resource + scope_uid 唯一, cursor_value, last_pulled_at）
  - `ark_whatsapp_audit_logs` — 操作审计（account_uid, ark_user_id FK, action, result, detail）
- **数据概念治理（3 张表，030 迁移）**：
  - `data_concepts` — 概念主表（id VARCHAR(64) PK 语义化业务 ID，~20 业务字段，status pending/active/deprecated/archived，layer/confidence/priority ENUM）
  - `concept_relationships` — 关联关系（source_id + target_id + relation_type 唯一约束，relation_type: parent_of/influences/conflicts_with/composed_of/derived_from/requires，is_auto_generated 标记双向边）
  - `concept_change_logs` — 变更记录（concept_id FK, action, snapshot JSON 全量, changed_fields JSON diff, operator）
- **提成批次确认（3 张表/变更，041-043 迁移）**：
  - `commission_batch` — status ENUM 新增 `confirming`（draft/calculated/confirming/confirmed/voided）
  - `commission_batch_feedback` — 业务员反馈（batch_id FK, ark_user_id, user_name, business_user_ids, content TEXT）；`(batch_id)` + `(ark_user_id)` 索引
  - `commission_batch_confirmation` — 业务员确认（batch_id FK, ark_user_id, user_name, business_user_ids, confirmation_text, status confirmed/revoked）；`(batch_id, ark_user_id)` 唯一约束
- **订单发票（11 张业务表，另有 3 张 108 迁移备份表；044 迁移 + 049 扩展 + 107 代创建授权 + 108 北京时间 + 119 截图来源 + 154 出库任务队列 + 209 展示分组）**：
  - `ark_invoices` — 发票主表（invoice_no UNIQUE, order_type stock/production, customer_id/name, 联系人快照 contact_name/phone/email + delivery_address, 业务员快照 sales_user_id/name/phone/email, invoice_date, currency, status draft/ready/synced/sync_failed, express_channel/shipping_fee/surcharge_name/surcharge_amount/payment_term, product_amount=行净额合计, total_amount=行净额+包装费+运费+手续费, internal_discount=仅头发明细折扣合计的只读兼容快照, internal_accessory=包装费, packaging_quantity=包装数量且不参与金额乘算——071 迁移, internal_received=预付款, internal_balance=尾款, xiaoman_order_id/no, sync_status/error/synced_at, xiaoman_removed_lines 已推明细删除快照 JSON——066 迁移，编辑删行时累积、推单成功清空; okki_new_deal/okki_free_shipping/okki_first_return 三个 OKKI 必填业务标记——068 迁移，1是/0否/NULL 推单时兜底：新成交=客户无 okki 历史订单、包邮=运费为 0、首返=客户恰好一张有效历史订单（已结束/已结清、排除个人单；0/≥2 张均为否）；119 新增 `source_type` manual/okki_screenshot、`source_order_id/no/name`、`source_image_sha256`，外部接入功能再将 `external_api` 纳入应用层来源值域，并以接入请求 `public_id` 写 `source_order_id`；不保存原图，`(source_type, source_order_id)` 与 `(source_type, source_image_sha256)` 唯一防重复；108 起 created_at/updated_at/synced_at 直接存北京时间）
  - `ark_invoice_items` — 发票明细（invoice_id FK CASCADE, `group_id` 可空展示分组 FK SET NULL（209）, `product_kind` hair/accessory（073）, item_type stock/custom, product_id 可空, sku_id, custom_product_id, product_name/display, net_weight_grams/curl/length 对配件可空, model 可空, color, quantity, standard_price+customer_price 双价快照, price_per_piece, discount_amount 行级折扣负数/0——070 迁移, total_price=`ROUND_HALF_UP(单价×数量,2)+ROUND_HALF_UP(折扣,2)`, price_source customer_rule/manual/missing_std, xiaoman_unique_id）。hair 保持原规格校验；accessory 仅使用 Name/Model/Color 与真实 product_id+sku_id。
  - `ark_invoice_item_groups`（209）— 订单产品明细展示分组（invoice_id FK CASCADE, key/name/sort_order/created_at/updated_at；订单内 key 与名称分别唯一）。只用于编辑器筛选和自定义标签，不表示发货批次。
  - `ark_custom_products`（049）— 生产单沉淀产品（match_key UNIQUE=归一化 display|model|color|size|unit, product_display/name, model/color/size/unit, okki_product_id/okki_sku_id 对账回填, use_count）；**okki_products 保持只读，本地产品一律进此表**
  - `ark_price_color_types`（049）— 色号→色型（color_code UNIQUE 归一化小写无#, color_type solid/piano/ombre/balayage）
  - `ark_std_prices`（049，073 扩展，074 唯一键隔离）— 标准价矩阵。`product_kind=hair` 使用 product_kind+series_grade+length+weight_unit+color_type 唯一键；`product_kind=accessory` 使用 product_kind+product_id+sku_id 唯一组合及 accessory_name/model/color 快照。配件不从 OKKI `group_name` 推断，一个 SKU 一条标准价。
  - `ark_customer_price_rules`（049）— 客户调价规则（customer_id UNIQUE, adjust_type fixed/percent, adjust_value 有符号, enabled, preferred_template）
  - `ark_invoice_sync_logs`（049）— OKKI 推送日志（invoice_id FK CASCADE, action, success, request_digest/response_body/error_message, operator_id）
  - `ark_invoice_delegate_grants`（107、297）— 订单代创建授权（delegate_user_id 代办人、sales_user_id 归属业务员、created_by 授权操作人；代办人和归属业务员组合唯一，三列均关联 ark_users）。`can_register_receipts` 默认关闭，开启后允许代办人在现有回款操作权限下补登记本人代开的普通订单回款。
  - `ark_invoice_time_backup_108` / `ark_invoice_item_time_backup_108` / `ark_invoice_sync_log_time_backup_108` — 108 历史 UTC→北京时间迁移前逐行时间备份，仅用于核对与可逆回滚，不参与业务查询
  - `ark_xiaoman_settings`（049）— OKKI 推送配置单行表（generic_product_no/id/sku_id 通用产品, default_order_status, default_currency, access_token）
  - `ark_invoice_customer_overlays`（135）— 发票客户手动同步 overlay（company_id PK, company_name, country_name, origin_name, archive_type, trail_status_name, owner_user_ids JSON, source_update_time=OKKI 侧 update_time, synced_by）。补客户展示资料延迟；`search_customers` 合并两源，镜像 update_time 追上后自动让位。手动同步同时修复 `lsordertest.customer_info.owner_user_ids`；已有行只改归属，缺行插入最小客户记录（ID/名称/国家/负责人），不代替外部全量资料管道。
  - `ark_invoice_customer_sync_logs`（262）— 客户镜像手动同步审计（id BIGINT PK, company_id, created_by, source_update_time, before_data/after_data JSON, created_at 北京时间；company_id+created_at 索引）。仅镜像实际变更时写入；新建前快照为 null，前后快照保留原 owner JSON 类型，和镜像/overlay 同事务提交。迁移不改业务库表结构、不回填生产数据。
  - `customer_info` 写入范围说明：业务代码只 UPDATE `owner_user_ids`；MySQL 的 `updated_at ON UPDATE CURRENT_TIMESTAMP` 可随更新自动维护，审计保留实际写后时间。外部资料版本 `update_time` 不改。
  - `ark_okki_outbound_tasks`（154）— OKKI 销售出库单自动生成任务队列（invoice_id FK CASCADE, order_id UNIQUE=OKKI 订单 ID, status pending/running/done/failed/skipped/uncertain/waiting_stock, reason, attempts, last_error, processed_at）。登记自动出库意图的发票完整同步成功即幂等入队，覆盖首推、超时绑定后更新及首推缺行后补齐；北京受管轮询器消费执行 `okki_outbound_creator.mjs`。含未建品非标合并行或实时核查已有关联出库单的任务落 skipped；明确库存不足落 waiting_stock，每15分钟按目标仓库/SKU复查，不受普通失败次数限制；提交结果不确定落 uncertain，禁止自动重发；`okki_outbound_reconcile` 对账 job 只补已登记意图、当前 synced 且有成功 create/update 日志的缺失任务，不追建未登记历史订单；总开关 `OKKI_OUTBOUND_AUTO_ENABLED`。复用既有字段，无新增迁移。
  - `ark_receipt_repair_log`（052）— 回款日期修复审计表（batch_id 分组一次执行, cash_collection_id, order_no, company_name, old_date→new_date, source_file, operator_id, created_at）；**唯一写 `lsordertest.okki_receipts.collection_date` 的入口，每条改动留回滚记录**
- **外部站点发票接入（2 张表，125 迁移）**：
  - `ark_integration_apps` — 站点机器凭证（`public_id` UNIQUE、name、`owner_user_id` FK→`ark_users` CASCADE、`token_hash` CHAR(64) UNIQUE、仅展示用 `token_suffix`、scopes JSON、is_active、expires_at、last_used_at、`created_by` FK→`ark_users` SET NULL、北京时间审计字段）。明文 Token 不落库；当前固定 scope 为 `invoice:write`。
  - `ark_invoice_ingest_requests` — 外部订单幂等与结果恢复记录（`public_id` UNIQUE、`integration_app_id` FK→`ark_integration_apps` CASCADE、external_order_id、规范化请求 `request_sha256`、`invoice_id` FK→`ark_invoices` SET NULL、status=`processing/created/rejected`、稳定 error_code、结构化 error_json、attempt_count、完成/审计时间）。`(integration_app_id, external_order_id)` 唯一，保证不同 App 可复用同一外部订单号、同一 App 不能重复建单。方舟安全删除 `external_api` 发票时，service 同一事务先删除接入记录再删发票，释放 App + `external_order_id`，避免 FK `SET NULL` 留下 `created` 孤儿记录。
- **展会 AI 试戴（7 张表，045 迁移；047 加发色/场景；048 加发色库）**：
  - `ark_expo_customers` — 试戴客户（name 称呼, phone, wechat_id, primary_need volume/gray_cover/style_change, style_pref, **consent_at 非空才允许存照片**, expo_code 届次）
  - `ark_expo_wigs` — 发型库（model_no UNIQUE, series classic/zhizhen 驱动至臻锚点, angle_photos JSON, composite_prompt, fit_tags JSON, evidence_refs JSON, priority, must_recommend 主推=置顶推荐 060 加列/065 语义升级）
  - `ark_expo_hair_colors` — 发色库（code UNIQUE 色号, name, hex_code UI 色块可自动提取, swatch_path 色板图**仅 UI 色块与溯源**（2026-07-14 起不进合成）, color_description, priority, is_active）
  - `ark_expo_wig_colors` — 发型×发色组合三角度参考图（072）：wig_id/hair_color_id 双 FK（BigInteger，ON DELETE CASCADE）, UNIQUE(wig_id,hair_color_id), angle_photos JSON 三角度图组, cover_path, is_active。稀疏存储只存备图组合；合成时按选择匹配唯一颜色图组（参考图即目标色，取代文字/色板图上色）；「原色」用发型自身 angle_photos 不在此表
  - `ark_expo_scripts` — 话术卡库（script_type opener/demo/objection/closer/faq, track emotional/rational/identity, audience_tags JSON, evidence_points JSON；写入时禁用词强校验）
  - `ark_expo_sessions` — 试戴会话（**mode tryon/scene 双入口**——scene=佩戴实拍生成场景图跳过分析, photo_path, analysis_json 含 **internal 内部字段仅销售端可见**, matched_wig_ids JSON 全量排名, strategy_json 双轨话术（scene 模式不生成）, status pending/analyzed/generating/done/failed）。146 增加 `client_request_id` + `request_hash`（同客户唯一，防网络重试重复建会话）、`photo_processing_mode`（original/beauty）、`beautify_status`、`beautified_photo_path`、不可变 `beautify_snapshot`、错误/attempt/token/queued/start/finish 北京时间；美颜产物按会话复用，原图不覆盖。
  - `ark_expo_prompt_versions`（139）— 完整生图配置版本：name（唯一）、hint、config_json（15 个文本分区、25 个场景描述、穿搭/首饰候选）、revision（乐观锁）、is_active、default_slot（NULL 或唯一的 1；默认必须启用）、updated_by（ark_users unsigned FK）、created_at/updated_at（北京时间）。初始真实/柔光/美颜由迁移写入，运行时不读取种子、不覆盖运营编辑。
  - `ark_expo_beautify_prompt_versions`（146）— 独立美颜预处理提示词：name（唯一）、prompt_text、status（draft/published/archived）、revision（乐观锁）、published_slot（当前发布唯一槽位）、更新/发布操作人与北京时间。迁移写入“强美颜·焕颜级 V1”；最终生图提示词不读取此表。
  - `ark_expo_results` — 效果图（session_id FK CASCADE, wig_id 可空，scene 模式为 NULL；hair_color_json 发色快照、scene_json 场景快照、reaction、short_code、gen_ms、quality）。139 新增 `prompt_version_id`（版本 FK RESTRICT + index）与 `prompt_snapshot`（版本 id/名称/修订号、最终 text、image_paths、size），与任务创建及扣额同事务写入；后台只读该快照。历史 `prompt_variant` 原值保留，不再写入；历史无快照保持 NULL，不凭现有配置伪造历史。

  - `ark_expo_feedback` — 销售反馈（intent_level A/B/C/D 直通客户机会台口径, next_action）
- **客户查重（1 张表，284 迁移）**：
  - `ark_customer_dedup_checks` — 查重调用审计（user_id ark_users.id 无 FK, auth_channel personal_token/session, platform, normalized_value 统一格式后的账号或邮箱, result_status private/public/not_found/inconclusive/pending（查询前先写 pending 占额度）, matched_count, created_at 北京时间）；`(user_id, created_at)` 索引供按人限频。查询只读 `lsordertest.customer_contact_socials/customer_contacts/customer_info/user_basic`
- **MCP 网关（1 张表，051 迁移）**：
  - `ark_mcp_tokens`（053 更名，原 mcp_tokens）— 业务员个人 access token（token_hash sha256 UNIQUE 只存哈希, user_id FK ark_users.id CASCADE 归属, label 用途备注, is_active 停用即撤销, last_used_at, created_by）；`(user_id)` 索引。供入口无关的 MCP 工具鉴权→复用登录 claims 产出 current_user dict

## 客户售后管理（迁移 057-059）

- `ark_aftersales_cases`：售后主单、业务快照、证据判定、AI/措施、赔偿、审批快照、执行结果和乐观锁版本。
- `ark_aftersales_evidence`：图片/视频证据元数据和受控存储路径，随主单级联删除。
- `ark_aftersales_ai_runs`：每次 AI 输入摘要、结构化结果、模型信息、耗时和错误。
- `ark_aftersales_reviews`：主管/总监审核轮次、决定、意见、代理原因和幂等键。
- `ark_aftersales_events`：不可变审计事件；`case_id` 可空以记录 SOP 启用等模块级事件。
- `ark_aftersales_sop_versions`：原始 SOP、解析条款、问题映射、版本状态及启用信息。
- `ark_aftersales_notification_logs`：按业务事件与接收人幂等的钉钉 outbox、重试次数和下次重试时间；接收人未绑定钉钉时 ID 可空。

## PM 项目资料协作站（迁移 076_pm_hub，8 张表，2026-07-17）

- `ark_pm_projects`：咨询项目（本期仅 1 条 alibaba-ai-agent；code UNIQUE，project 维度为后续项目复用留口）。
- `ark_pm_members`：用户名白名单（username UNIQUE 非真名拼音；is_active=0 即移出名单，token 每请求回查立即失效）。
- `ark_pm_materials`：资料条目。`(project_id, name)` UNIQUE——名称即下载文件名前缀，软删时改名 `name#del{id}` 让位；delivery_type=file/offline(凭据禁传原文)/link(外部链接)；status 状态机 not_started/preparing/submitted/confirmed/not_required；phase 1-4 按清单「准备顺序」批次，与 importance 无关。
- `ark_pm_material_versions`：资料版本。`(material_id, version_no)` UNIQUE 并发上传靠约束+重试；版本号只增不复用，当前版本=未删除最大版本号；diff_status=pending/done/failed/not_applicable + diff_summary/diff_error；软删后下载端点立即拒绝。
- `ark_pm_tasks` / `ark_pm_task_materials`：任务看板（todo/in_progress/done/blocked，blocked_reason 必填）与任务-资料关联（复合主键 task_id+material_id）。
- `ark_pm_comments`：评论（2026-07-19 起**版本评论已启用**：version_id 必挂未删版本、parent_id 单层回复、软删占位；anchor_text/anchor_context 留给划线锚点评论，未启用）。
- `ark_pm_activity_logs`：审计日志（username/action/object_type/object_id/object_name 快照/detail JSON；idx (project_id, created_at)）。
- 文件存储：`REPO_ROOT/backend/data/pm/{material_id}/{uuid}{ext}`——**绝不放 uploads/**（公开静态挂载）；下载/预览一律 300s 短时效签名 URL（PM_TOKEN_SECRET 派生 HMAC）。时间戳统一北京时间（bj_now）。
## 培训速递（迁移 075）

- `ark_training_digests`：培训速递主表——基本信息（培训名/机构/讲师/日期/参训人/标签）、一句话总结、`sections_json` 结构化分区（重点/亮点/可应用点/方法/参训人点评）、draft/published 状态、阅读时长与浏览/有用计数。
- `ark_training_digest_files`：原始资料附件元数据，`storage_path` 相对 `TRAINING_STORAGE_ROOT` 私有目录；删除主表行时 service 层负责删行+清盘（不依赖 CASCADE）。077 加 `file_type`（类型 code 白名单见 app/training/schemas.py，NULL=未分类存量）+ `remark`（备注 ≤200 字）。
- `ark_training_digest_feedback`：「有用」轻反馈，`(digest_id, user_id, kind)` 唯一约束防重复。

## 工作台配置（迁移 080，2026-07-25）

- `ark_dashboard_preference`：每用户一行的工作台布局配置。`user_id`（INT UNSIGNED FK→ark_users.id ON DELETE CASCADE，UNIQUE）+ `prefs`（JSON：`{version, metrics:{hidden,order}, actions:{hidden,order}}`）+ 时间戳。卡片 key 的合法性不在库层校验——真相源是前端 `views/dashboard/cards.js` 注册表，未知 key 前端忽略（注册表增删卡片对存量配置向前兼容）。

## 内贸订单（迁移 081～145，2026-07-27 至 2026-09-11）
迁移 `196_domestic_commission`（接 `195_main_portal_merge`，本地实现）：新增客户配置表 `ark_domestic_customer_commissions`（id/customer_id/user_id/rate/created_at）及订单快照表 `ark_domestic_order_commissions`（id/order_id/user_id/user_name_snapshot/rate/created_at）。`rate NUMERIC(5,4)` 是订单金额直接提成率，0.04=4%；客户与订单分别以父 ID + user_id 唯一，用户 FK 为 INT UNSIGNED / RESTRICT。配置由服务校验 1～2 名不同在职用户、单项正数且合计不超过 100%，默认新客户归属销售 4%；时间为无时区北京时间。订单与快照在同一事务创建。配置和快照变化复用 `ark_domestic_analysis_events` 留痕。迁移不回填存量客户或订单、不修改余额、账本、金额；降级拒绝删除业务证据，只由正式部署入口升级生产。


迁移 `184_domestic_request_withdraw`：`ark_domestic_orders.review_version INT NOT NULL DEFAULT 0`记录价格审核提交轮次，存量默认0，新待审建单为1，后续进入待审递增；锁内比对页面所见版本，防止旧页面批准撤回后重新提交的新报价。`ark_domestic_customer_requests.status`的CHECK增加`withdrawn`，新增可空`withdrawn_at DATETIME`（北京时间）与`resubmitted_request_id BIGINT`（关联重新提交的新申请ID，逻辑引用）；原申请保留，不覆盖金额、说明与凭证。无账本或余额回填，迁移只由统一部署入口执行，降级禁止删除这些业务证据。

迁移 `160_domestic_price_review` 新增 `ark_domestic_order_items.default_discount_price DECIMAL(14,2) NULL`，保存系统默认商品优惠价，供审核比较，独立于手工成交价且不含手工费。新报价写入；历史 NULL 使用已保存系统价或按原价、会员及属性快照重建人工价的默认对照。新增 `sys_dict.domestic_order_type` 的 `sample=样单`，保留已有同编码配置。迁移不更改历史订单状态、金额或客户等级，生产由统一部署入口执行。


迁移 `150_domestic_item_guest` 在 `ark_domestic_order_items` 新增 `guest_name VARCHAR(120) NULL`，业务顾客按产品明细保存；同一未发布迁移增加 `guest_order_date DATE NULL` 保存顾客下单日期，历史日期未知保持 NULL，不以订单创建日期回填。将历史业务订单头顾客复制到其已有明细，不覆盖已有明细顾客；订单头的旧列仅保留历史数据，应用不再录入或展示。生产明细不使用。迁移由正式部署入口执行，开发机不升级共享库。

业务订单客户订单号现为选填，`order_no` 未填存空串，沿用现有 NOT NULL 列，无 schema 迁移。渠道字典改为 recharge/cash，历史按客户 prepay/credit 结算属性转换，仅改订单渠道及更新时间；客户来源直接查询客户档案 `customer_source`，订单不新增来源副本。

2026-09-07 导出/编辑优化不新增数据库结构。订单详情的 `balance_snapshot` 是只读派生值，读取 `ark_domestic_customer_ledger` 内该订单最近一次结算；不用当前客户余额回填历史。明细 `unit_price` 包含 `labor_fee`，手工改价的优惠额按 `original_price - (unit_price - labor_fee)` 更新，原价/手工费快照不变。

与外贸生产订单/报工**平行**的一套表。不复用 `order_product_process_progress`：那张表 FK 硬绑 `ark_production_order_items` 且是整行 0/1 流转，内贸要按数量拆批，结构不同；平行建表换取外贸链路零改动。共用的是 `process` / `process_route` / `process_route_step` / `user_process_binding`（工序、路线、工人分工内外贸同一套）。

> **116 必须停写升级，禁止滚动混部。** 升级前停止全部旧版主站/小程序写实例，确认无建单、改单、充值、报工请求后执行 116，再只启动含 116 逻辑的新版本。旧版不会维护预存款账本与逐件报工映射；迁移后若让旧实例继续写，会造成漏扣款或逐件链路断裂。回填与一致性校验在迁移内完成，任一进度累计与有效流水不一致会直接中止迁移。

> **127 同样必须在停写维护窗口升级，禁止新旧写实例混部。** 旧代码不认识分流结果与跳过事实；先停止主站、小程序和 PDA 的旧版写流量，再执行 `alembic upgrade head` 并确认唯一 head，最后只启动新版本。127 只加结构，不修改任何工艺映射、产品路线或在制明细；业务切换必须在应用验证后单独走受控 cutover。

> **129 是破坏性字段改名，也必须停写切换。** `ark_domestic_orders.order_type` 原本表示 `normal/special`，迁移中直接重命名为 `order_category`，再新增另一个语义不同的可空 `order_type` 和可空 `order_channel`；没有旧接口兼容层。结构升级、新版应用部署与 `domestic_attribute_cutover` 必须在同一维护窗口完成，旧写实例不得与新结构混用。

> **130/131 是会员定价两阶段停写迁移，禁止滚动混部。** 130 建原价表和定价请求表、回填客户最近充值会员快照及历史订单 `legacy_manual` 价格快照；131 先拒绝任何空或非法快照，再移除旧 `unit_price DEFAULT 0.00`、收紧非空并建立金额/枚举 CHECK。MySQL DDL 不可事务回滚，必须停止全部内贸写入并等待在途事务排空，在隔离 MySQL 先演练 upgrade/downgrade，再执行生产迁移和数据复核；开发验证不得直接应用生产库。

**140 订单大类迁移**：`ark_domestic_orders.order_kind` 为非空 `business/production`，数据库默认 `business` 使存量单原样归入业务单；新增 `(order_kind, deleted_flag)` 索引。`customer_id/order_category` 改为可空，CHECK 区分业务单必须有客户和有效类别，140 原约束要求生产单客户为空；142 起允许关联已有客户，其类别、类型、渠道和发货日期仍为空且总额/已扣金额为 0。生产单号 `DP{YYYYMMDD}-{NNN}` 独立递增，自动用作 `order_no`，不创建虚拟客户。下文订单定价与客户规则仅适用于业务单。

140 从两条原路线各克隆生产（确认下单～入库）与普单（毛坯出库～发货完成）路线，复制保留区段内的条件规则并裁剪跳过目标；跨区段控制、边界缺失/重复、源路线停用或目标重名会在 DDL 前报错。未配置源路线的空安装只升级结构，建单会提示缺少路线，配置后按对应固定路线补挂才能报工。已有订单、逐件数据、报工、产品档案和明细路线快照不改写。旧应用不了解生产单的 NULL 客户，上线须协调 schema 与全部读写应用切换，完成前不开放生产单入口。存在生产订单或分段路线引用时拒绝 downgrade，防止数据丢失。

- `ark_domestic_customers`：内贸客户，`shop_name` UNIQUE，`custom_code` 可选且 UNIQUE，另存派生会员等级、`last_recharge_amount/last_recharged_at` 和 `balance`。会员只看最近一次成功充值金额，与余额和历史合计无关；充值事务在客户行锁下同时更新余额、会员快照和流水。有订单的客户禁删只停用。133 迁移补客户档案列：`customer_source`（来源）、`store_type`（门店类型）、`customer_level`（S/A/B/C）、`lifecycle_status`（活跃/潜在/沉默/流失，四个值域均为 sys_dict，与 `status` 停用开关不同）、`owner_user_id`（归属销售 FK ark_users）、`first_contact_date/first_order_date/last_order_date`、`total_order_count/total_sales_amount`（历史档案口径，不随系统订单联动）。 263 迁移加 `owner_claimed_at`（DATETIME 北京时间，可空）：最近一次从公海认领的时间，公海跟进钟从此重新计时，订单钟不受影响；只在认领入口写，客户编辑改派不写。同一迁移把跟进设置里恰好为旧默认 60 的 C 级频率改为 30（另写标记行 `_c_level_aligned_by_263`，降级只还原它改过的值）。
- `ark_domestic_customer_ledger`：客户充值/订单扣款/差额补扣/退款流水。`amount` 是有符号变动额，`balance_after` 是变动后快照，`business_key` 唯一；充值时将客户端 `request_id` 编码为业务键实现幂等。所有余额变动在客户行锁下完成，不允许透支。
- `ark_domestic_customer_requests`（148 迁移，2026-09-14）：客户资金申请审核单。`request_type` 为 recharge/adjust/receipt，`amount`、`change_membership` 和 `membership_level` 描述金额与等级变化。`voucher_path` 保存充值或收款凭证相对路径。`request_id` 和 `business_key` 分别是提交与入账的唯一幂等键。另存状态、申请/审核经办人与审核意见。审核通过前余额与会员等级不变，驳回不落账本。296 迁移新增可空 `adjustment_vouchers`，保存调整图片的私有相对路径和内容指纹。调整入账的余额与等级流水均通过 `ark_domestic_customer_ledger.adjustment_request_id` 关联同一申请，历史行保持原样。

调整图片沿用内贸私有存储，在 `domestic` 存储域的 `adjustment-vouchers/` 下保存。未启用该域的对象存储时，使用 `DOMESTIC_STORAGE_ROOT` 的同名子目录。

- `ark_domestic_adjustment_vouchers`（296 迁移）记录预上传编号、客户、上传人、图片类型、内容指纹、存储路径和首次绑定的调整申请。提交申请时在同一事务绑定。未绑定图片 24 小时后失效，由每小时清理任务删除，失败时保留记录等下一次重试。原申请在凭证快照中保留图片类型、路径和上传编号，撤回重提不会改写原证据。

296 接在 295 后，是当前唯一的最新迁移。回退前先暂停写入，只有预上传表无记录、申请无凭证快照、资金流水无调整申请关联时才允许回退。任一项已有数据，迁移会在修改表结构前拒绝回退，以保留审计证据。资金流水外键变更可能短时阻塞写入，安排在低峰执行。
- `ark_domestic_products`：下单选属性后 find-or-create 沉淀，`attrs_key` 使用稳定 JSON 数组编码 `product_type/craft/net_color/size/length/density/hair_style_series`，UNIQUE 即产品身份，避免属性值含分隔符时碰撞；`route_id` 按工艺映射自动绑定，可人工改绑。129 新增可空 `hair_style_series`，并将 `size/density` 放宽为可空：头套使用工艺、发长、可选网帽颜色、必填尺码和发型系列，只有 `15厘米` 头套有必填发量；发片将工艺和尺寸合并存入 `craft`，只再保存发长，其余头套专属字段均为 `NULL`。标准属性值存 `domestic_cap_*` 与 `domestic_piece_*` 字典，特单自定义值存对应 `_special` 字典。
- `ark_domestic_base_prices`：共享原价表，唯一键为 `(product_type, craft, length)`；发片的尺寸已合并进 `craft`，因此不另设 size 列。`original_price > 0`，`version >= 1`，每次维护递增版本并记录操作人。130 内置截图确认的 131 条种子；标准和特单 SKU 都可由管理员补充精确价格，缺价时可以进入产品清单和创建生产订单，但不能报价或创建业务订单。
- `ark_domestic_craft_routes`：`(product_type, craft)` UNIQUE → `route_id`。此表维护产品档案默认路线；140 起新订单明细由订单大类/类别/产品类型独立选路线，不能用共享 SKU 的路线覆盖明细快照。
- `ark_domestic_orders`：`domestic_no`（系统号 `DO{YYYYMMDD}-{NNN}` UNIQUE）+ `order_no`（客户订单号）+ 客户 + `order_category`（`normal=普货 / special=特单`）+ `order_type`（`sys_dict: domestic_order_type`）+ `order_channel`（`sys_dict: domestic_order_channel`）+ `status`（0草稿/1生产中/2已完工/3已发货/4已终止/5待审核/6已驳回）+ `total_amount` + `charged_amount` + 软删。应用层要求新建和每次编辑后的最终订单类型/渠道都非空且命中启用字典；数据库列暂时可空是为了保留历史行，读取历史 `NULL` 时展示“未填写”，不做猜测或回填，编辑时必须一次补齐两项。`request_id` UNIQUE 与 `request_hash` 防止弱网重试重复建单/扣款；`next_line_no` 在订单行锁下分配 A1/A2/…，避免追加明细与改单/报工发生反向锁序；`item_count` / `total_unit_qty` 在同一订单锁下维护当前行数和合计件数。草稿不扣款，提交时一次性扣款；在制单改数量/单价只结算差额，终止或可删除时退回已扣金额。149 迁移补 `reviewed_by/reviewed_at/review_remark` 审核留痕列（仅优惠价审核单有值）。
- `ark_domestic_order_items`：一单多品，`line_no` 是订单内稳定非空序号（展示 A1/A2/…）。`original_price / unit_price / discount_amount / membership_level_snapshot / pricing_rule / pricing_version / base_price_version_snapshot` 冻结下单时定价事实；除会员快照可空外均非空且无应用或数据库兜底默认。CHECK 保证金额非负、优惠价不高于原价、会员/规则枚举有效；历史 `legacy_manual` 与内部 `production` 行允许原价为 0；生产行用 `pricing_rule=production`，CHECK 强制原价、单价、优惠额、手工费和基础价格版本为 0、会员快照为 NULL，不参与客户账务。`unit_price × order_qty` 推导明细金额，后续充值或原价变化不追改正式订单。逐件码需同步物化，API 限制每单最多 50 行、合计 5000 件、单明细 2000 件。其余含四组图文要求、路线快照和明细级发货信息。
- `ark_domestic_order_pricing_requests`：草稿提交和草稿换客户的持久化定价幂等记录，`(order_id, request_id)` UNIQUE，保存操作类型、请求 SHA-256 与首次成功结果。同键同内容只重放结果，不重复扣款；同键改内容拒绝；报价已变化的 409 不写成功记录。
- `ark_domestic_item_append_requests`：追加明细的持久化幂等占位，`(order_id, request_id)` UNIQUE 并保存请求指纹与首次创建的 `item_id`；明细后来删除也保留占位，避免弱网旧请求再次创建和扣款。
- `ark_domestic_item_units`：每个明细数量物化为一行，`(item_id, unit_no)` UNIQUE；显示码如 `A1-01`。数量报工始终选取当前工序最小可报 `unit_no`，保证 01/02/03 后续从 04 开始。
- `ark_domestic_report_units`：报工流水到具体单件的映射，`(log_id, unit_id)` UNIQUE；127 新增 `outcome_code`，冻结该单件在 `decision` 工序选择的结果。撤销保留映射供审计，因此同一单件+工序历史上可有多条映射；「当前只有一条有效映射」由明细行锁下的服务校验保证，有效性由关联流水的 `revoked` 决定。
- `ark_domestic_item_progress`：**按数量累计，不是 0/1**。`completed_qty` 永远只统计真实报工；条件路线的通行真相为 `有效通过单件 = 有效报工单件 ∪ 有效跳过单件`，因此另派生 `skipped_qty / passed_qty / required_qty / reportable_qty`，跳过绝不伪装成完成工作。无规则的旧路线仍退化为严格线性口径。`step_order` 由 `init_item_progress` 按位置从 1 重排，不沿用路线表编号。
- `ark_domestic_report_logs`：报工流水；127 新增 `outcome_json` 保存一次 `decision` 报工的结果数量分配。`report_mode` 记录 quantity/unit；撤销是 `revoked=1` 而非删行，`request_id` UNIQUE 保证弱网幂等。计件统计唯一口径仍是 `revoked=0` 的 `report_qty` 求和。
- `ark_domestic_route_rules`：127 新增，`(route_id, process_id)` UNIQUE 且复合 FK 必须命中真实路线步骤。没有记录即 `required`；存储类型只有 `decision`（报工必须给结果分配）和 `optional`（允许下一道扫码自动绕过）。分流 JSON 由服务端校验：编码唯一且格式固定、至少两个选项、跳过目标必须是同路线后续启用工序。
- `ark_domestic_skip_logs` / `ark_domestic_skip_units`：127 新增的稀疏跳过审计。来源为 `decision / optional_bypass / manual`，按具体单件记录；`manual` 还保存数量/逐件模式、稳定请求号、操作人和 5～500 字原因。跳过不写 `ark_domestic_report_logs`，所以不产生工资。撤销触发报工时会在同一事务撤销它生成的跳过；只要任一对应单件已有更后面的真实报工，就必须先撤最早的下游实际报工。
- 共用 `process.show_in_domestic_track`：控制该工序是否出现在客户免登录进度页；内部订单页和报工不受影响。

### 迁移 129 的字典与切换口径

- `domestic_order_type` 的稳定编码为 `first_order/repurchase/return_order/supplementary/after_sales_remake`，标签分别为首单/复购/返单/补单/售后重做；`domestic_order_channel` 为 `wechat/phone/exhibition/offline_visit/other`，标签分别为微信/电话/展会/线下拜访/其他。
- 订单类型、订单渠道和普货属性的字典 `code` 必须大小写精确匹配。特单属性输入若与启用标准项仅大小写不同，保存为标准项的 canonical `code`；否则若与启用 `_special` 项仅大小写不同，保存为该特单项的 canonical `code`，不存在时才创建。唯一索引竞争若出现启用的大小写变体胜方，同样统一为胜方 canonical `code`；停用胜方明确拒绝。MySQL 对 `sys_dict.code`、工艺映射 `craft` 和产品 `attrs_key` 显式使用二进制精确查询并在取行后再次核对原始字符串，不能依赖 `utf8mb4_unicode_ci`，下游冲突不得误复用仅大小写不同的行。
- 头套标准字典为 `domestic_cap_craft`、`domestic_cap_net_color`、`domestic_cap_size`、`domestic_cap_length`、`domestic_cap_density`、`domestic_cap_hair_style_series`；发片标准字典为 `domestic_piece_craft_size`、`domestic_piece_length`。特单值使用相同 type 加 `_special`，只允许在特单保存事务中按当前可见属性创建和复用；普货只接受启用的标准字典项。
- 特单自定义属性与订单/草稿同事务保存，失败不残留字典项；自定义工艺没有映射时才在同一事务建立默认路线映射，头套使用“头套网帽（递针）”、发片使用“发片网底（递针）”。仅新建映射时校验默认路线；已有映射直接沿用且不被默认路线覆盖，唯一键竞争后读取并保留数据库中的胜方映射。SQLite 下单和追加明细在任何读后写判断前使用 `BEGIN IMMEDIATE` 取得写者槽位，避免双连接同时创建特单字典、映射或重复明细序号；MySQL 继续使用行锁和唯一键收敛逻辑。
- `python -m scripts.domestic_attribute_cutover` 默认只读预检；执行必须同时显式传入 `--apply --confirm-writes-stopped DOMESTIC_WRITES_STOPPED`，否则拒绝。它保留所有 `_special` 字典与特单映射，不更新/删除 `ark_domestic_products`、`ark_domestic_orders`、`ark_domestic_order_items` 或属性/路线快照；必须与 129 结构升级和新版应用部署处于同一停写维护窗口，并先由运维真实停止所有内贸写入、等待在途事务排空。
- 本次迁移和切换不清理历史订单。即使业务确认未来可以全部清空，也必须作为后续单独授权的破坏性操作执行，不能夹带在 Alembic 或属性切换命令中。

## 采购节大屏（迁移 084/087，2026-07-30、2026-08-04）

- `ark_festival_events` — 大屏事件流（摘要屏滚动记录 + 弹窗触发源）：event_type/level(L3插播条|L4全屏弹窗)/subject_type(person|team|camp|company)/subject_id/subject_name/amount/detail，**dedup_key UNIQUE 幂等**。迁移 087 增加钉钉投递时间、租约、下次重试、次数和最近错误；成功后才标记完成，失败按 1/2/4/8/16/30 分钟退避，15 分钟僵尸租约可接管；迁移时历史事件全部标记已发送，运行时首轮基线再屏蔽尚未落库的旧事实，避免上线补发旧弹框。
- `ark_festival_states` — 排名、里程碑、当日连击与日报投递的持久状态。首轮观察只建立基线、不补发历史；后续用前后快照识别重复名次上升、149 目标每 10%、阵营 110% 起每 10% 超额和同日第 2 单起的连击。日报用 `delivery:daily:YYYY-MM-DD` 主键 claim 防止 17:30 cron 与分钟恢复任务重复发送。

## 名片管家（迁移 086，2026-08-01）

业务员电子名片（`leshine.work/card/<slug>/`）的口令层。口令 = 客户自己的邮箱或 WhatsApp 号，归一化（邮箱小写去空格 / 号码纯数字，<5 位数字视为无效）后存查询列——录入与解锁两侧共用 `service.normalize_passcode` 同一入口，防「录得进、解不开」。

- `ark_card_salespersons` — 业务员档案：`slug` UNIQUE（**与印刷二维码绑定，禁改**，086 种子 ginny/janny/katy/sylvia）、name/title/email/whatsapp（可空待补）/intro/links_json/is_active。
- `ark_card_customers` — 客户档案：`email_norm`/`whatsapp_norm`（各自建索引，即口令查询口径，至少一个非空由端点校验）、display_name（解锁问候语）、expo_code 届次、remark 内部备注（不对客户展示）、created_by（ark_users.id，无 FK 随 expo 先例）。同口令重复建档时 unlock 取最新一条（现场录重是常态）。
- `ark_card_entries` — 沟通纪要：entry_type text/image、title/content、attachment_path（`uploads/card/` uuid 命名，公开静态可读）；客户凭口令可见，FK CASCADE 随客户删除。
- `ark_card_inquiries` — 客户询盘：contact 原文 + message、customer_id 命中档案时回填（FK SET NULL）、status new/handled 驱动跟进。

## 设计部 AI 生图工作台（迁移 089/091/103/115，2026-08-05）

迁移 `089_design_image_studio` 在 `ark_ai_call_logs` 增加 nullable JSON `usage_detail`，并建立五张领域表。迁移采用存在性检查以收敛已有对象；`downgrade()` 刻意不删审计数据或表，回滚走权限/Preset 开关，结构清理由单独审计迁移完成。

- `ark_design_image_sessions`：owner 会话；`owner_user_id → ark_users.id RESTRICT`。索引 `idx_di_session_owner_updated(owner_user_id, updated_at)`。
- `ark_design_image_messages`：用户/助手消息；`session_id → sessions.id RESTRICT`。迁移 `103_di_message_interact` 增加 nullable `client_request_id VARCHAR(64)` 与 `interaction_json JSON`；`uq_di_message_session_client_request(session_id, client_request_id)` 让无 job 的确认轮次也能按会话幂等。`interaction_json` 只保存输出方式确认所需的结构化状态和最小请求快照：`output_mode_confirmation` 必须含 `pending|resolved` 状态、`count`、`item_kind=angle|variant` 与最小附件请求；HTTP 序列化使用字段白名单，不返回提示词快照、Provider 参数或内部错误。索引 `idx_di_message_session_created(session_id, created_at)`。
- `ark_design_image_assets`：私有上传与输出元数据，保存相对路径、MIME、字节数、宽高、SHA-256、draft/attached 状态和软删除时间。JPEG/PNG/WebP 原图经清理后保存；单页 PDF 与 SVG 刀版在入口转成白底 PNG 预览，原始文档不落库。`session_id → sessions`、`message_id → messages`、`source_asset_id → assets`、`created_by → ark_users` 均为 RESTRICT。索引 `idx_di_asset_session_created(session_id, created_at)`、`idx_di_asset_draft(status, expires_at)`。
- `ark_design_image_jobs`：状态、输入/配置快照、租约、用量、计费确定性及错误。`owner_user_id → ark_users.id`、`session_id → ark_design_image_sessions.id`、`request_message_id/response_message_id → ark_design_image_messages.id`、`base_asset_id/output_asset_id → ark_design_image_assets.id`、`ai_call_log_id → ark_ai_call_logs.id`、`retry_of_job_id → ark_design_image_jobs.id` 均为 RESTRICT；`uq_di_job_owner_idem(owner_user_id, idempotency_key)` 保证用户范围幂等。索引 `idx_di_job_claim(status, lease_expires_at, created_at)`、`idx_di_job_owner_day(owner_user_id, created_at, status)`、`idx_di_job_session_created(session_id, created_at)`。
- `ark_design_image_job_assets`：任务参考图顺序；`job_id → jobs.id CASCADE`、`asset_id → assets.id RESTRICT`，唯一约束 `uq_di_job_asset(job_id, asset_id)`，检查约束 `ck_di_job_asset_position(position >= 0)`，索引 `idx_di_job_asset_position(job_id, position)`。
- `ark_design_image_prompt_templates`：迁移 091 建立的提示词模板，保存 category/name/content/options/is_active/sort。迁移 115 将历史“包装效果图”分类改为“LOGO生成包装效果图”，并按 `(category, name)` 幂等新增“刀版图生成包装效果图 / 通用刀版包装效果图”；不覆盖现有模板正文或参数配置。该迁移为 forward-only 数据变更，downgrade 不回改用户可能已编辑的数据。
- `ark_design_image_library_assets`：迁移 091 建立的公/私参考图库；public 全员可见、private 仅 owner 可见，上传仅支持 JPEG/PNG/WebP 图片。

关联真相链为 `request_message → job → ai_call_log/output_asset/response_message`；一条用户消息可对应 1 个组合图 root job，或 2～4 个共享该消息的独立 root jobs。输出资产的 `source_asset_id` 指回显式编辑基准，参考图顺序在 job_assets 中冻结。用量不另建汇总表：`/usage` 从 jobs LEFT JOIN `AiCallLog` 派生，job token 快照优先、日志 token 兜底。成本只有配置了调用时的 rate-card 快照且细分 usage 可计算时才为估算值，否则 `billing_certainty=unknown`。

每日额度按 `Asia/Shanghai` 自然日统计该用户当天所有已接受 job；clarification 不建 job、不计额度，组合图计 1 次，N 张独立图计 N 次，成功、失败和重试都计数。提交和 worker claim 都遵循 `ark_users owner → ark_design_image_jobs` 的统一锁序；提交在 owner 锁内一次性检查整批额度与幂等，worker 在每用户 running 上限内领取。SQLite 自动化只能验证语义，MySQL 两连接下的 InnoDB 等待、当前读和 `FOR UPDATE SKIP LOCKED` 仍是上线外部门禁。

## 客户产品效果图门户（迁移 102/104，2026-08-07）

迁移 `102_customer_image_portal` 建立八张领域表：产品、产品素材、产品选项、选项值、邀请、邀请产品关联、邀请素材和生成记录。产品素材是稳定副本，不引用可变图库文件；cover 是单槽，reference 是按 `position` 排序的多槽。替换、下移或删除只把旧行标为 retired，历史 generation 继续通过冻结的素材 ID 读取当时版本，不物理覆盖旧文件。

| 实际表名 | 归属与核心字段 | FK 删除策略、唯一与检查约束 |
|---|---|---|
| `ark_customer_image_products` | `created_by` 是模板管理员；`config_version/is_published/sort` 驱动发布目录 | `created_by → ark_users.id RESTRICT`；检查 `config_version > 0` |
| `ark_customer_image_product_assets` | 产品稳定 cover/reference 副本；`role/position/retired_at` 表示当前或历史槽位 | `product_id → products CASCADE`；检查 role 仅 cover/reference、`position >= 0`；当前多 reference 的连续唯一位置由产品行锁内 service 维护 |
| `ark_customer_image_product_options` | 产品内的 `key/label/control_type/required/default_value/sort` | `product_id → products CASCADE`；唯一 `(product_id, key)` |
| `ark_customer_image_option_values` | 选项值及隐藏 `prompt_fragment`、颜色/Pantone、启停和顺序 | `option_id → product_options CASCADE`；唯一 `(option_id, value)` |
| `ark_customer_image_invites` | `created_by` 是业务 owner；冻结客户/OKKI owner；只存 `token_hash/token_suffix`；额度为 `quota_total/quota_used` | `created_by → ark_users.id RESTRICT`、`current_logo_asset_id → assets RESTRICT`；`token_hash` 唯一；检查总额度为正、已用非负且不超过总额、结束晚于开始 |
| `ark_customer_image_invite_products` | 邀请获准产品集合 | `invite_id → invites CASCADE`、`product_id → products RESTRICT`；唯一 `(invite_id, product_id)` |
| `ark_customer_image_assets` | 邀请归属的 LOGO/生成结果，`deleted_at` 是保留清理边界 | `invite_id → invites RESTRICT`；检查 asset type 仅 logo/generated；当前 LOGO 由 invites 的反向 RESTRICT FK 保护 |
| `ark_customer_image_generations` | owner 继承 `invite.created_by`；冻结产品、素材、选项、提示词、参数与计价；`quota_refunded_at` 保证最多退款一次 | invite/product/logo/output/AI call log 均为 `RESTRICT`；唯一 `(invite_id, request_id)`；检查 `claim_count/provider_attempt_count >= 0` |

邀请只存定长 SHA-256 token hash 与末 6 位 suffix，`ark_customer_image_invites` 冻结客户外部 ID/显示名、创建人、有效期和正数额度。非管理员查询必须以 `created_by` 为数据边界。额度以邀请行的 `quota_total/quota_used` 为原子账本，并由 generation 与 `quota_refunded_at` 留下审计依据；提交在邀请锁内检查 `(invite_id, request_id)` 幂等键、当前配置和剩余额度，再一次性增加已用额度并创建 generation，避免重复请求重复扣减。

`ark_customer_image_generations` 冻结产品/LOGO/reference、公开选项、隐藏提示词、计价与执行参数。迁移 `104_ci_generation_snapshots` 增加 nullable `requirement_snapshot` 与非空 JSON `parameters_snapshot`：补充要求单独冻结去除首尾空白后的原文；参数快照只供 worker 使用，保存尺寸、质量、Provider/config version、下载白名单等非公开参数。102 已建立的 `provider_attempt_count` 仅统计真实 Provider 请求次数，不能与数据库领取次数混用。`option_snapshot` 只保存按产品定义顺序排列的客户安全选择项，`pricing_snapshot` 只保存调用时 rate card，`prompt_snapshot` 保存最终隐藏提示词。公开 API 不返回补充要求、提示词、Provider/config、rate card、token/hash 或磁盘路径。

worker 通过 queued/running、lease 与 claim 字段实现可恢复领取。失败只在明确属于可退款分类且尚未 `refunded_at` 时原子退款一次；不能证明未计费的 Provider 失败不退款。`ark_customer_image_assets.deleted_at` 是邀请 LOGO/输出的软删除边界；邀请过期满保留期且不存在 queued/running generation 时才进入清理，数据库先提交软删除，再按记录的精确原图/缩略图路径 best-effort 删除，文件失败由下一次任务重试。

## 客户拍摄素材交付与门户（迁移 114，2026-08-14；业务预览无新迁移，2026-08-17）

- `ark_customer_media_batches`：一条设计任务一个交付批次，保存客户与申请人快照、审核状态、修订号、乐观锁和发布/下架时间；`task_id` 唯一。
- `ark_customer_media_assets`：批次图片/视频私有原件元数据，存储适配器与 object key 唯一；`deleted_at` 是软删除边界。视频另有 `playback_key`（H.264 播放版）与 `thumbnail_key`（首帧 JPEG 海报），原件 `object_key` 保留；迁移 `198_customer_media_playback` 新增 `playback_key/playback_size`，历史视频需运行回填脚本。
- `ark_customer_media_reviews`：送审、通过、退回、下架等不可变审计记录，按批次与时间索引。
- `ark_customer_portal_accounts`：一个 customer_id 一个门户账号、登录邮箱唯一；只保存 bcrypt 密码哈希和会话失效版本。
- `ark_customer_portal_sessions`：只保存会话 token 的 SHA-256、版本、IP/UA、过期和撤销时间；账号删除级联会话。
- `ark_customer_media_downloads`：客户下载素材审计，素材和账号均为 RESTRICT，避免历史记录悬空。

业务员客户切换与预览复用以上表，不新增副本或迁移。客户范围实时联结 active `ark_user_external_bindings(provider='okki')` 与当前 `customer_commission_snapshot.salesperson_id`；门户内容仍由 `ark_customer_media_batches.status='published'` 和素材 `deleted_at IS NULL` 决定，因此业务预览与客户实际可见内容保持同一真相源。

## 通用 AI 工作台（迁移 100/124/265/266）

- `ark_ai_chat_sessions`：owner 会话；`owner_user_id → ark_users.id RESTRICT`，索引 `idx_ai_chat_session_owner_updated(owner_user_id, updated_at)` 支撑最近会话分页。
  - 迁移 `124_ai_chat_modes` 新增可空 JSON `mode_snapshot`：首次发送时保存固定方式 ID、显示元数据、完整规则正文及 SHA-256 版本；已发送会话不可更换方式，重试/历史预览均读取此快照。原有会话保持 NULL，仍为普通聊天；内置规则不复用附件表。
- `ark_ai_chat_messages`：用户/助手 Markdown 消息，状态为 `completed/streaming/stopped/failed`。`session_id → ark_ai_chat_sessions.id RESTRICT`，`ai_call_log_id → ark_ai_call_logs.id RESTRICT`；`uq_ai_chat_message_session_request(session_id, request_id)` 保证会话内发送幂等，`uq_ai_chat_message_session_id(session_id, id)` 是复合外键目标。助手消息用 `reply_to_message_id` 指向触发它的用户消息；重生成助手消息用 `retry_of_message_id` 指向原 completed/stopped/failed 助手消息。两条自引用均通过 `(session_id, message_id)` 复合 FK 限定在同一会话，禁止跨会话串链。
  - 迁移 `265_universal_ai_chat` 新增消息 `model_snapshot` JSON（模型标识、能力、配置摘要哈希；不含密钥、URL、私有提示词或参数）、`reasoning_content` MEDIUMTEXT。MySQL 正文 `content` 由 TEXT 扩至 MEDIUMTEXT；SQLite 仍用 Text。旧记录保留，新增字段 NULL，不猜测历史模型。
  - 同迁移增加会话 `selected_preset_id`（最近模型选择，不设 FK，以便预设下架后保留历史）、`deleted_at`（北京时间软删除）。访问统一排除软删除会话，额度统计保留其消息。没有删除业务数据或缩小正文列的自动 downgrade。
- 迁移 `266_ai_chat_recovery` 为消息增加 `lease_expires_at`、`finish_reason`、`first_token_ms`、`selected_answer_id`、`continuation_of_message_id`，既有记录保持 NULL；版本指针与继续来源使用同会话复合自引用 FK。`idx_ai_chat_generation_lease(status,lease_expires_at)` 支撑恢复筛选。运行时 `model_snapshot.pricing` 保存每次受理价格，不回填旧价格。
- `ark_ai_chat_role_limits`：`role_id INT UNSIGNED PK/FK → ark_roles.id CASCADE`，`daily_limit` CHECK 0–10000，`updated_by INT UNSIGNED → ark_users.id RESTRICT`，`updated_at` 北京时间。删除角色同步删除其额度配置，不删调用历史。
- `ark_ai_chat_attachments`：私有附件元数据与抽取正文；`session_id → ark_ai_chat_sessions.id RESTRICT`、`created_by → ark_users.id RESTRICT`。发送前 `message_id=NULL/status=draft`，发送事务绑定用户消息后为 `attached`，状态值域为 `draft/attached/failed`；`failed` 还表示已提交删除意图、待重试清理的未发送附件，不可被新消息绑定；`fk_ai_chat_attachment_message_session(session_id, message_id)` 强制附件只能绑定同一会话内的消息。

owner 真相在 session；消息访问必须经 session 的 `owner_user_id`，附件访问同时校验 session owner 与 `created_by`，跨 owner 与不存在统一 404。数据库 FK/复合 FK 保证引用边界，service 在绑定附件的同一事务中再校验 owner、session 与 draft 状态。

## 薪资计算（迁移 092，2026-08-06）

一次建 10 张表。所有引用 `ark_users.id` 的列（`user_id` / `created_by` / `confirmed_by` / `modified_by`）都是 `INT UNSIGNED`——目标列是 unsigned，模型侧靠 `USER_ID = Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")` 对齐，SQLite 测试库回落普通 Integer。金额统一 `DECIMAL(12,2)`、工时 `DECIMAL(8,2)`（`day_hours=7.83` 要两位）、天数 `DECIMAL(6,2)`。

**PII 双列**：身份证与银行卡各存 `_cipher`（AES-256-GCM，随机 IV）+ `_hash`（HMAC-SHA256）。唯一约束与社保/公积金导入的匹配 JOIN 都建在哈希列上——随机 IV 的密文既不能做唯一索引也无法跨表比对，这是双列存在的唯一理由。

主数据（M1 已用）：
- `ark_salary_employee_profile` — 员工档案。`emp_no` UNIQUE（服务端去空格去前导零，3 与 003 归一）、`id_card_hash` UNIQUE、`bank_card_hash` **只建普通索引 `idx_salary_profile_bank_card`**（迁移 093 从 UNIQUE 降级：夫妻/亲属共用一张卡代发是真实存在的，UNIQUE 会让第二个人永远建不了档案）、`user_id → ark_users.id SET NULL`。`dept_group_override` 与 `base_salary_override` 是两个「按人覆盖」列，优先级高于映射表与职级表。`payroll_included` / `fund_included` 控是否进工资表与公积金。
- `ark_salary_dept_mapping` — 明细部门 → 汇总大部门，`dept_detail` UNIQUE。
- `ark_salary_grade_table` — 职级薪级表，版本化：`uk_salary_grade_ver(scheme, grade_code, effective_from)`。`manage` 赛道取 `std_salary`，其余取 `base_salary`。
- `ark_salary_rule_param` — 规则参数 KV，版本化 `uk_salary_param_ver(param_key, effective_from)`，值一律按字符串存、由 `value_type` 决定解析。注意 `full_month_days=31`（日工资折算分母）与 `mid_month_weight_base=30`（月中入离职权重基数）是两个不同参数，不是笔误。
- `ark_salary_change_logs` — 调薪/调级/转正台账，`employee_id → profile CASCADE`。

批次与计算（M2~M4 落地，表已建）：
- `ark_salary_period` — 月度批次，`year_month` UNIQUE，`status_version` 是批次级乐观锁，`param_snapshot` 在锁定时冻结规则参数。
- `ark_salary_attendance` — 考勤汇总，`uk_salary_attendance_pe(period_id, employee_id)`，`raw_payload` 留钉钉原始返回便于对账。
- `ark_salary_insurance_import` / `ark_salary_fund_import` — 社保、公积金导入行。`employee_id` 可空 + `SET NULL`：匹配不上的行也要留在库里让 HR 看到，不能静默丢弃；`match_status` 与 `idx_*_hash(period_id, id_card_hash)` 支撑二次匹配。
- `ark_salary_record` — 工资明细行，`uk_salary_record_pe(period_id, employee_id)` + `row_version` 行级乐观锁。三类列口径不同：单字段引擎列（底薪/工龄/全勤/社保/公积金/缺勤，减项存负数与 HR 源表一致）、`*_auto` / `*_manual` / `*_final` 三元组（奖励/绩效/其他/补贴，人工覆盖不抹掉引擎值以便追溯）、纯手动列（个税、税后实发）。`snap_*` 是批次锁定时冻结的档案快照——工资条必须能复现发放当时的部门/职务/银行卡，档案后续变更不得回溯改写历史。

历史 092 的 `downgrade()` 含反序删表，仅作为代码历史说明，不能用于生产恢复。已执行的迁移不得通过改表名后手工回滚重跑来修补；结构修正使用经审阅的前向迁移，生产恢复遵循[统一部署入口](../deploy/README.md)，保留工资与审计数据。

**迁移 093（2026-08-06）**：`bank_card_hash` 由 UNIQUE 降级为普通索引，见上。

**迁移 094 / 095（2026-08-07）**：`ark_salary_period_event` 批次事件时间线；`ark_salary_period.workday_source` 工作日数来源标记（`weekday_auto` / `needs_review` / `manual`）。自动推算只按周一~五数、不含法定节假日与调休，标记落在批次行上前端才拿得到——只写进事件 payload 等于发不出去，而 2 月批次的 20 天是所有月中入离职人员缺勤扣款的分母。

**迁移 096（2026-08-07）**：`dingtalk_userid` 的普通索引升为 UNIQUE（`uk_salary_profile_dingtalk`）。两份档案共用一个 userid 时考勤同步会静默丢掉其中一个人：钉钉按 userid 只回一条，字典推导让后来者覆盖前者，而 `source_count == synced`、`failed == 0`、`unbound` 为空——**所有告警指标全绿**，被覆盖的人在失败清单、未绑定清单、考勤列表里都不出现，M3 只能按全勤给他发钱。UNIQUE 允许多个 NULL，所以没绑钉钉的人不受影响；空串不同（彼此相等），所以升级脚本先把空串归一成 NULL，否则约束建不上而 MySQL DDL 不可回滚。service 层另有一道同名检查，管的是 096 之前的存量数据和绕过 ORM 的写入路径。

PII 密钥 `ARK_SALARY_ENCRYPTION_KEY` / `ARK_SALARY_HASH_KEY` 在 `backend/.env`，**未配置时 `pii.py` 直接抛 `SalaryKeyNotConfigured`，不回落占位密钥**。同一生产数据集的各受管实例必须使用匹配的密钥；值不同会使同一身份证生成不同 HMAC，破坏匹配与唯一性。开发验证使用隔离数据库和独立测试密钥，不为调试复制生产凭据或对共享 RDS 写入。

**迁移 098（2026-08-07，请假自动拉取）**：`ark_salary_attendance.leave_source`——请假四列（事假/病假小时、年假天/余额）的归属标记：`NULL`=从没写过（同步可填）/ `dingtalk`=同步在管（重同步刷新）/ `manual`=人工改过（同步永远让路）。钉钉权限 `qyapi_get_attendance_data` 开通后请假走 `getleavestatus` 明细接口自动填充，这列就是「人工值不被同步覆盖」红线在自动拉取时代的精确化。

**迁移 213（2026-10-29，M4 导出）**：`ark_salary_record.snap_hire_date`（快照-入职日期，汇总表/明细表都要）与 `snap_insurance_entity`（快照-参保主体，银行代发盘按它拆盘）。锁定时与其余 `snap_*` 同事务冻结；存量只回填已冻结（`snapshot_at` 非空）且仍为空的行、取当前档案值。另加 `ark_salary_period.export_seq`（导出计数，NOT NULL 默认 0，每导出一次 +1 即导出编号）。每列加列前先查是否存在，半途失败可重跑。导出记录不建新表，复用 `ark_salary_period_event`（`event_type=export`，payload 不含卡号）。

**迁移 097（2026-08-07，M3 计算引擎前置）**：四个新列，全部可空/带默认、纯新增。`ark_salary_employee_profile.special_calc`（特殊计薪：不发全勤、工龄按钉值或 0——姜妮妮/刘德明类，§9.5 的 HR 确认标记）与 `seniority_override`（工龄手动钉值，刘德明 3 月工龄 1000 规则复原不了）；`ark_salary_attendance.due_days_manual`（应出天数手动钉值，李晓雨 21.75；独立成列是因为同步每轮重写 `due_days`，钉值混在里面会被冲掉）；`ark_salary_record.calc_flags`（引擎判定标记 JSON：negative_net / guaranteed_topup / mid_month_weighted / absence_clamped 等，异常面板的记录级检查直接读它，不必每次重算推导过程）。

## 订单经营 AI 简报（迁移 109，2026-08-12）

- `ark_product_sales_ai_insights`（迁移 273，2026-11-18）：产品风向标「解读这款」结果缓存。`cache_key` 为范围+维度+款+窗口+日期+映射版本的 SHA-256（唯一 `uq_ps_insight_cache_key`），`expires_at` 为生成后 24 小时；`evidence` 保存提交给模型的结构化证据，`source` 区分 ai/rules；`created_by_user_id → ark_users.id SET NULL`。
- `ark_product_sales_name_mappings`（迁移 272，2026-11-18）：旧产品库时期订单品名 → 型号 + 每件默认克重。`name_hash` 为规范化品名 SHA-256（唯一 `uq_ps_mapping_name_hash`）；`status` 为 suggested/confirmed/ignored，confirmed 只代表采纳克重假设（口径仍是 assumed），ignored 为非发制品不计重量；`line_count/quantity_total/last_seen_date` 是扫描时的统计快照；`catalog_sku_id` 预留给产品主档挂钩；`confirmed_by_user_id → ark_users.id SET NULL`。`idx_ps_mapping_status_qty` 支撑按状态、件数排序的确认队列。
- `ark_order_intelligence_brief_jobs`：持久化后台简报任务，`owner_user_id → ark_users.id CASCADE`，状态为 `queued/running/succeeded/failed`。`active_key` 在活动期固定为 `user:{ark_user_id}` 并建唯一约束，终态置 NULL，从数据库层阻止同一用户双击、多标签页和并发提交重复调用 AI。任务冻结提交时的日期、focus 与数据范围快照，并保存简报内容、来源、证据及失败原因。`idx_oi_brief_owner_created` 支撑用户历史，`idx_oi_brief_status_updated` 支撑状态与超时扫描。

## 运行与自动化治理（迁移 110 / 111，2026-08-12）

- `ark_operation_audits`：运行中心任务控制的追加式审计，保存操作人、来源 IP、实例 hostname、job/action、requested→accepted/rejected/failed 结果与安全摘要。控制前必须先写 requested；审计库不可用则拒绝动作。
- `ark_scheduler_job_policies`：按 `(instance_id, job_id)` 保存暂停策略。scheduler 启动注册任务后重新应用 paused 行，避免应用重启把人工暂停静默恢复；多实例之间不互相污染。

迁移 111 增加跨进程观测事实：

- `ark_job_runs`：按实例、任务与计划时间的 SHA-256 唯一键幂等保存 running/success/failed/missed/skipped；异常只保存类型摘要，不落原始消息与 traceback。默认保留 90 天，调度实例重启时会把本机遗留 running 标成失败，避免永久“执行中”。
- `ark_runtime_instances`：按 `(service_id, instance_id)` 保存实例最新状态、版本、启动/活动/心跳时间与能力依赖。心跳凭证绑定服务和实例；超过失联阈值降级，长期失联自动退役，恢复上报可重新激活。
- `ark_runtime_heartbeats`：采样保存实例心跳历史，默认保留 7 天，避免高频上报无限增长。

## 发货检验（迁移 128，2026-09-01）

- 迁移 152（2026-09-15）：检验单增加 `edit_version INT NOT NULL DEFAULT 0`、`recalled_at DATETIME`、`recalled_by BIGINT`；媒体表增加 `media_type VARCHAR(10) NOT NULL DEFAULT 'image'`（image/video）。历史照片自动归为 image，表名保留；`item_id=NULL` 同样代表整单视频。撤回保留照片、视频、备注与上次提交信息，递增编辑版本并记录最新撤回人/时间；再次提交刷新提交信息，`photo_count` 始终只计图片。迁移可续跑已部分完成的同型 DDL，禁止 downgrade 删除字段和历史数据。
- `ark_shipping_inspections`：每个 OKKI 出库单一行，`outbound_record_id` 唯一键（存业务库出库单 id 字符串，不建跨库外键）；冗余 `outbound_no / customer_name` 便于检索；`status` 为 `draft/submitted`，提交时落 `photo_count / submitted_at / submitted_by`（BigInteger 存 ark_users.id，未建 FK——ark_users.id 为 INT UNSIGNED，类型不匹配）。
- `ark_shipping_inspection_photos`：`inspection_id → ark_shipping_inspections.id CASCADE`；`item_id` 为出库明细 id 字符串、NULL 表示整单照片；`file_path` 存相对路径（私有存储根 `SHIPPING_INSPECTION_STORAGE_ROOT`，鉴权端点读图，不挂静态目录）。
- `ark_shipping_waybill_photos`（迁移 279）按验货单、关联的物流跟踪记录保存原图与增强图的私有相对路径。OCR 初始收件国和收件人用于核对，独立于人工编辑值，并从照片列表响应中省略。唯一 token 用于提交，未绑定的记录 24 小时后可清理；提交后的照片保留拍摄人、识别来源及同步结果，更换物流单记录替换时间与操作人。两图使用现有发货检验私有存储域，验货打印和门户仅使用原有数据源。
- `ark_okki_outbound_presence_days`（迁移 163）：以 `creation_date` 为主键保存 OKKI 有效出库单两轮一致快照，包含 active_ids、列表行版本摘要、逐出库单已解析订单关联、待补查详情 ID、数量、摘要、最近尝试/完成时间及 pending/ready/error 状态。删除对账每轮最多刷新8个创建日，全局最多补查16张缺少镜像关联的详情（单次15秒），逐张持久化进度供下轮续跑；列表行变化只重查对应单。完整日期覆盖之前不据此登记删除，当天在补查后再次确认，只保护替代单、不证明当天候选缺席。
- 数据源 `lsordertest.okki_outbound_records / okki_outbound_record_items` 为 OKKI 同步只读镜像（2026-09-01 已实库摸底，3966 单 / 14125 明细）：单头单号 `serial_id`、出库时间 `warehouse_invoice_time`、客户 `company_name`、制单人 `create_user_name`；明细数量 `outbound_count`、单位 `product_unit`、规格 `product_model`、SKU `sku_code`。**明细关联单头走 `outbound_invoice_id` 桥**（两表都有此列，全量命中）；`items.outbound_record_id` 是 OKKI 侧另一实体 id，与 `records.id` 完全不相交，不能 join。自适应候选映射见 `app/shipping_inspection/outbound_service.py`。
- 归属过滤（2026-09-14 实库核验）：`okki_outbound_records.company_id`（bigint，4290 单全量命中 `okki_orders.company_id`）→ `okki_orders.user_id`（varchar(50)，单值）= 当前用户绑定的 OKKI 业务员 id；无 `shipping_inspection:read_all` 时强制，`company_id` 列缺失时 fail-closed 报错而非返回未过滤数据。

## 已退役：智能获客旧表（迁移 099，迁移 126 删除）

> 以下仅保留迁移 126 之前的历史口径用于审计，不得用于新代码或运维。`ark_sales_companies`、`ark_sales_contacts`、`ark_sales_research_runs`、`ark_sales_research_facts` 已删除；当前结构见本文顶部“统一客户经营库”。

<!-- 迁移 126 前的旧智能获客表仅保留在源码中用于历史审计。

主动获客是独立领域，不写入只读 OKKI `lsordertest.customer_info/customer_contacts`，也不复用入站询盘 `ark_customer_opportunities`。候选被人工确认后，后续阶段才允许投影成销售机会。

- `ark_sales_target_profiles`：本公司产品能力、优势、目标国家/行业/角色和排除条件；`profile_key=default` 唯一。
- `ark_sales_search_jobs`：异步 Agent 任务、冻结画像、补充条件、任务幂等键、批次回执、统计、15 分钟租约和失败原因；迁移 117 增加 `public_pool_deduplicated_count`，单独记录命中当前 OKKI 公海而被阻止入开发池的候选；只保存 `lease_token_hash`，原始租约只在领取响应中返回一次；状态 `pending/running/completed/failed`。
- `ark_sales_companies`：候选公司主档；`normalized_domain` 非空唯一，是公司身份真相源，显示名称不参与去重；状态 `candidate/approved/rejected`；确认后 `owner_user_id → ark_users.id SET NULL`。
- `ark_sales_search_results`：任务与公司多对多来源快照；`(job_id,company_id)` 唯一，保留来源 URL、采集时间、原始载荷、排名和本次评分。
- `ark_sales_contacts`：公司联系人；`(company_id,identity_key)` 唯一，邮箱优先作为身份，保存 `unknown/valid/risky/invalid` 验证状态及来源证据。
- `ark_sales_research_runs`：一次企业研究的摘要、触达角度、风险、执行方/模型、状态与公司范围幂等键。
- `ark_sales_research_facts`：原子事实；每条必须有来源 URL、采集时间和 0~1 置信度，`(run_id,fact_hash,source_url_hash)` 唯一。

所有表具备 `created_by/updated_by/created_at/updated_at/deleted_at` 审计字段。M1 只覆盖搜索、联系人和研究，不建邮件发送、回复或 WhatsApp 外发表。

-->

## AI Agent 控制面（迁移 118，2026-08-20）

- `ark_agent_profiles`：不可变 Profile 版本，冻结 Runtime、模型 Preset、系统提示词与哈希、Skill 清单、工具白名单、预算/策略和输出 Schema；`(profile_key,version)` 唯一。
- `ark_agent_sessions`：用户围绕客户、订单或 SearchJob 的业务会话；owner 与 Profile 均为 `RESTRICT`，业务对象用 `context_type/context_id` 软引用。
- `ark_agent_runs`：单次执行、用户范围幂等键、触发方式、冻结权限上下文、租约哈希、重试次数、步骤/Token/成本和终态错误。`(owner_user_id,idempotency_key)` 唯一；`idx_agent_run_claim` 支撑 Worker 原子领取。
- `ark_agent_events`：每个 Run 的追加式事件账本；`(run_id,sequence_no)` 与 `(run_id,event_id)` 双唯一保证连续顺序和提交幂等。`payload_json` 只保存标准化脱敏载荷，`raw_payload_cipher` 为可选密文。每日 03:50 仅清空超过 `AGENT_RUNTIME_RAW_EVENT_RETENTION_DAYS` 的原始密文，标准事件和哈希不删除。
- `ark_agent_artifacts`：通过 Profile Schema 与 evidence policy 校验的结构化成果；`(run_id,artifact_type,content_sha256)` 唯一，人工决策为 `draft/accepted/rejected`。

迁移同时给 `ark_customer_actions` 增加 `source_type/source_run_id/source_fingerprint/policy_version/evidence_status/generated_at`。
规则刷新沿用稳定 fingerprint 幂等，禁止覆盖 `done/dismissed/snoozed` 用户事实；DSH 复购成果仅在人工接受、归属匹配且原行动仍为 `pending` 时投影。`downgrade()` 会删除控制面五表及以上行动来源列，因此生产回滚应优先关闭 Feature Flag 并保留 118 结构，不执行破坏性 downgrade。

### 已退役：公海背调旧表（迁移 106/113，迁移 126 删除）

> 以下为历史设计记录。`ark_sales_research_subjects`、`ark_sales_public_pool_tasks`、`ark_sales_deal_assessments` 等旧表和双主档逻辑已删除；当前公海、研究任务、资格审核及机会统一使用 `customer_id`。

<!-- 迁移 126 前的旧公海表仅保留在源码中用于历史审计。

迁移 106 只在方舟库建表；`lsordertest` 仍由 `BusinessPoolGateway` 用只读 SQL 查询，不建立跨库外键，也不回写 OKKI。

- `ark_sales_research_subjects`：统一研究主体。OKKI 客户用 `external_key=okki:{company_id}`，智能获客高分候选用 `external_key=lead_company:{company_id}`，并由 `(source_system,source_customer_id)` 双重唯一约束；允许在尚无官网域名时进入背调。保存初筛档位、信息完整度、历史订单/画像评分摘要和来源快照哈希。
- `ark_sales_public_pool_batches`：每日抽样批次。`idempotency_key=日期+策略版本+每档配额+规范化画像哈希（有画像时）`，保存生成时公海审计快照、冻结的 `audit_snapshot.profile_conditions`、T1/T2/T3 配额和实际选取数；画像条件变化会创建独立批次，同画像重试保持幂等。
- `ark_sales_public_pool_tasks`：逐客户背调任务。状态 `pending/running/completed/failed/skipped`，具备 15 分钟租约；人工审核状态与 Agent 执行状态分列，确认后可关联 `ark_customer_opportunities`。
- `ark_sales_public_pool_tasks`：迁移 113 增加 `gate_status` / `gate_snapshot` 两阶段止损；只有行业门控通过才允许昂贵的深入背调，无关客户在门控提交时直接完成。
- `ark_sales_deal_assessments`：后端重算的 A/B/C/D 成交研判。业务质量分、成交分、证据置信度和优先分分开保存；迁移 113 增加行业相关性与停止原因、调研深度、社媒活跃画像、企业知识不可变版本引用、客户类型/采购阶段/体量/正负信号，以及真实性、采购潜力、需求准备度、专业度、产品市场匹配、增长、决策权、交易合规、互动和战略价值十维资格研判。后端另算已评分维度的归一资格分与证据覆盖率。行业无关由 schema 与 service 双层清空社媒关系、风险、资格研判、正向得分、联系人、供应商判断和触达内容。
- `ark_sales_contacts` / `ark_sales_research_runs`：新增 nullable `subject_id`，并将原 `company_id` 改为 nullable，使无官网的 OKKI 主体也能复用有来源联系人与原子事实模型。两种主体至少命中一种由服务层保证。

T1 = 当前公海且有历史订单；T2 = 无历史订单但有企业邮箱、独立站或非 WhatsApp 业务社媒；T3 = 不满足 T2、但有私人邮箱、电话或 WhatsApp；其余进入冷藏区。每日默认每档选 20 条，其中 16 条按确定性质量排序、最多 4 条固定种子探索，180 天内已进入有效任务的客户不重复抽取。

手工与定时的 v3 默认画像先取满足任一成交条件的 T1 客户：`成交数 >=2 且累计金额 > USD 1500`、`任一单 > USD 1000`、`全部历史成交单名均为 Sample/样品/样单`；再同时限制历史成交额 Top 10 国家、Instagram/Facebook/电话至少一项、历史产品包含天才/平型/贴发任一关键词、至少 60 天未下单、客户资料至少 30 天未更新。成交单沿用订单经营分析有效口径（已结束，或终止且已结清；排除 `trail` 含“个人”），金额、最近下单、样单及产品均只从该口径计算。联系方式排序为 Instagram → Facebook → 电话。同步业务库没有独立跟进记录表，`customer_info.update_time` 仅作为最近跟进的代理字段；空值按从未跟进纳入，批次快照通过 `followup_time_source` 明示该口径。

2026-08-25 已对 `lsordertest` 做只读列检查并以 `LIMIT 1` 执行完整画像 SQL，确认 `customer_info.update_time`、`okki_order_items.product_cn_name` 及画像查询链路可用；该检查不写入同步业务库。

智能获客候选在创建 `ark_sales_companies` 前，以归一化官网域名（无官网时可用非免费企业邮箱域名）精确查询当前 OKKI 公海，命中即拦截；未命中且画像匹配分 `>=70` 时创建 `lead_company` 研究主体和 T2 形态任务，继续复用 `ark_sales_deal_assessments` 的结构化背调结果。

-->

## 企业知识库（迁移 101/105/112，2026-08-09 至 2026-08-13）

- `ark_knowledge_libraries`：知识库主表，软删除；迁移 105 增加 `category VARCHAR(16) NOT NULL`，值为 company/department/personal，存量行回填 company 后再收紧为非空；迁移 `311_knowledge_hub_batch1` 新增 `visibility VARCHAR(16) NOT NULL DEFAULT 'members'`（`members`/`all_readers`），仅迁移 SQL 回填 `category='company' AND managed_by IS NULL` 为 `all_readers`。
- `ark_knowledge_library_members`：资源 ACL，`(library_id,user_id)` 唯一，角色为 viewer/editor/reviewer/admin。
- `ark_knowledge_documents`：目录和文档树；`draft_revision_id`、`published_revision_id` 与 `pending_approval_id` 分开保存，避免草稿覆盖线上内容。
- `ark_knowledge_revisions`：不可变 Tiptap JSON 和派生纯文本，`(document_id,version_no)` 唯一。
- `ark_knowledge_approval_requests`：审批绑定不可变 revision；`(document_id,pending_slot)` 唯一，pending 时 slot=1，approved/rejected/cancelled 终态置 NULL，数据库层阻止并发双待审。知识库或节点软删除时关联待审批进入 cancelled。
- `ark_knowledge_audit_logs`：成员、编辑、审批和 MCP 读取的追加式安全审计。

## 企业知识中枢 Batch 1（迁移 `311_knowledge_hub_batch1`，前置 `310_ark_label_queue`）

- `ark_knowledge_sections`：已发布段落及超过 1200 字子块索引；与现行 `reply_sources.sections()` 切分边界一致，`(revision_id, section_index, chunk_no)` 唯一，`body_text`/`section_text` MySQL 使用 `MEDIUMTEXT`。
- `ark_knowledge_index_states`：单行全局索引代次表（`id=1` 检查约束，`generation` 每次影响索引/权限/停用词字典的事务提交前 +1；`is_disclosures_imported` 记录是否已完成对客口径历史 JSON 配置导入切换；`has_skipped_mandatory` 标记最近一次导入是否因跳过必带红线而须保持失败关闭；`disclosures_version` 为对客授权口径版本号）。
- `ark_knowledge_revision_metas`：修订级元数据 1:1 表（12 类骨架、unit_kind、applicability JSON、authority_level、`has_empty_sections` 标记已确认零段落的修订、source_occurred_at/review_due_at/valid_from/valid_until、owner_user_id）。
- `ark_knowledge_section_metas`：段落级元数据表，`(revision_id, section_index)` 唯一，`content_hash` 作为修订保存时的继承锚点，`audience` 为 internal/customer_request/redline，正文哈希变化时重置 `is_en_verified=false`。
- `ark_knowledge_disclosures`：对客知识口径授权单一真相源（`active`/`needs_review`/`retired`/`returned`/`blocked`），含 `is_mandatory`/`is_shareable`/`has_price_authority`、继承指针 `inherited_from_id` 与审批追溯列。
- `ark_knowledge_revision_flags`：修订下架与污染标记（`(revision_id, flag)` 唯一，值为 withdrawn/tainted）。

## 企业知识中枢 Batch 4（迁移 `312_knowledge_update_items`，前置 `311_knowledge_hub_batch1`）

- `ark_knowledge_update_items`：KH-10 精简版待更新列表，来源为 announcement/minutes/staff，状态为 open/done/ignored。公告以发布修订 ID、纪要以纪要 ID 作为 `source_id`，按 `(source_type, source_id)` 做来源级幂等，因此公告每次重新发布都可生成一项；纪要多条决策分别占一行。业务员提交可选关联 `document_id`，因此表增加该可空外键列；`suggested_refs` 只保存检索返回的 `document_id`、`section_index`、`title`，最多 5 条。忽略时 `handle_note` 必填，处理人与处理时间仅在已处理或已忽略时写入。所有业务时间均为北京时间。

## WhatsApp 实时翻译（迁移 136）与话术请求（迁移 141，2026-09-07）

迁移 `143_whatsapp_reply_inquiries`（前置 142）新增 `ark_whatsapp_reply_inquiries`：`id/instance_id/user_id/device_id/label/revision/entries/last_commit_request/created_at/updated_at/expires_at`。这是用户授权的第一二阶段业务复盘持久化例外，不改变下述翻译/请求元数据表的无正文边界。每条记录最多 80 项，每项摘要/摘录各最多 240 字符，最多 3 条消息证据；只保存脱敏片段与人工修正，不存整段聊天、未发送草稿或真实 WhatsApp 标识。准确 user/device 归属、CAS、不可复用实例标识保护删除重建；默认固定 30 天后不可读并由既有清理任务物理删除。降级代码保留表，不自动 downgrade 删除业务资料。MySQL 外键保持 user INTEGER UNSIGNED/device BIGINT UNSIGNED；业务时间均为北京时间。上线前须经统一部署入口迁移。

- `translation_pairings`：一次性配对。存 `device_code_hash`、`proposed_token_hash`、设备/浏览器/扩展元数据、状态、审批人、时间；`(device_code_hash)` 唯一。明文 token/device code 不入库。
- `translation_devices`：已授权设备。存 `token_hash`（唯一）、员工、设备元数据、过期时间、启用状态和撤销原因；employee/device 查询建索引。设备撤销保留原因与审计时间，不保存聊天密钥。
- `translation_usage_daily`：北京时间日聚合，键为 `(user_id,device_id,usage_date)`。只保存请求数、成功率、字符数、token、方向/语言对与错误码计数。
- 三张翻译表均不含 WhatsApp 文本、译文、联系人、电话、消息/聊天 ID、页面 HTML、prompt 或 response。模型层测试会拒绝含明文字段的迁移。
- `ark_whatsapp_reply_requests`：迁移 `141_whatsapp_reply_requests`（前置 `140_domestic_order_kinds`）新增话术共享幂等及配额元数据。字段为 `id/user_id/device_id/request_id/payload_hash/owner_id/status/input_chars/source_revisions/timings_ms/error_code/created_at/lease_until/finished_at`；不存聊天、草稿、模型输出或原始检索词。`request_id` 是扩展随机 UUID，不是 WhatsApp ID。
- 唯一键 `(device_id,request_id)`；索引 `(user_id,created_at)`、`(user_id,status,lease_until)`。用户外键为 `INTEGER UNSIGNED`、设备外键为 `BIGINT UNSIGNED`，匹配现有目标列。请求准入持用户行锁，完成后只更新元数据。租约过期释放并发槽但绝不允许接管同请求重跑；不同进程或重启后无法取回内存结果时返回明确错误。
- 新时间字段由 `beijing_now()` 写北京时间，含非东八区主机/北京零点测试。隔离 SQLite 迁移上下行及 MySQL DDL 编译已验证；尚未执行真实 MySQL 141 迁移。生产仅允许授权后通过统一部署入口执行，不从开发机升级共享库。
- `ark_knowledge_assets`：私有图片元数据和相对存储路径；状态为 temporary/attached，临时图带过期时间。
- `ark_knowledge_revision_assets`：修订与图片的不可变有序引用，`(revision_id,asset_id)` 唯一；图片不能跨库附着。
- `ark_knowledge_ai_profiles`：AI Preset、两类业务提示词、安全与配额配置；每次更新递增 `config_version`。
- `ark_knowledge_ai_profile_sources` / `ark_knowledge_ai_profile_targets`：配置允许读取的来源库及适用目标库；两表均按 `(profile_id,library_id)` 唯一。
- `ark_knowledge_ai_profile_logs`：配置 create/update/delete 追加式审计，不保存知识正文。
- `ark_knowledge_ai_jobs`：冻结基准修订、配置/Preset 指纹、状态、租约、确定性校验与独立语义审计结果及应用修订；`ai_call_log_id` 和 `verification_ai_call_log_id` 分别关联生成与语义审计调用日志，`(owner_user_id,idempotency_key)` 唯一。
- `ark_knowledge_ai_job_sources`：任务创建时冻结的已发布来源修订、顺序和评分；引用只能落在这些 revision 上。

正文事实源是受服务端节点白名单校验的 ProseMirror/Tiptap JSON；`content_text` 仅用于检索和 Agent 纯文本输出。发布操作只能把 `published_revision_id` 指向 approval 中冻结的 `revision_id`。

同一知识库内的新建、保存、提交、审批和软删除共用 `ark_knowledge_libraries` 行锁串行化；获取锁后重新校验文档与审批状态，避免删除期间产生活跃孤儿节点或残留待审批。

图片文件不进入数据库，存放在 `KNOWLEDGE_STORAGE_ROOT/{library_id}/...` 私有目录，数据库只保存相对路径。修订事务会锁定并校验图片所有权后写 `ark_knowledge_revision_assets`；24 小时仍为 temporary 且无引用的图片由每日清理任务软删后移除文件。

AI Worker 用 `status + lease_token + lease_expires_at` 领取任务，模型网络调用期间不持有业务行锁。租约按 Provider timeout 延长，过期任务最多领取 3 次；达到上限转 failed，避免无限重放。应用结果时重新锁定知识库/文档/任务并核对 `base_revision_id`，因此不会覆盖任务创建后的编辑。

**142 生产客户关联迁移**：仅放松 `ck_dom_order_kind_fields` 中生产单 customer_id 必须为空的限制，保留业务客户必填、生产零金额和客户外键；不清空、不回填现有订单。MySQL 单条 ALTER 替换 CHECK；已存在生产客户关联时拒绝回退。部署入口执行，开发验证只使用隔离库。
## 共用手机发货质检：迁移 153_shipping_station

父版本 `151_customer_media_tags`（集成最新 main 后接续，151 已在 152 之后）。新增两张表，原出库检验和媒体表继续共用，不复制业务数据：

- `ark_shipping_station_sessions`：UUID 会话，绑定 login_user_id、operator_user_id、姓名快照和 outbound_record_id；记录创建、最近活动、最长有效期及结束时间。`(login_user_id, scan_request_id)` 唯一，保证扫码重试只创建一个会话。
- `ark_shipping_operation_events`：记录来源、动作、登录人与实际操作人的 ID/姓名快照、出库单/检验单/媒体、编辑版本、请求内容及回执。`(scope, request_id)` 唯一；按 `(outbound_record_id,id)` 索引读取最近事件。时间为北京时间。

扫描只创建事件和会话，不创建空检验单；上传/删除/提交与审计同事务。保留历史媒体上传人，换人接手不覆盖原记录。事件不级联删除、不回填虚构的历史操作。迁移支持中途建表后重入，并核验已有表列、主键和唯一约束；降级拒绝删除身份历史，应采用审查后的前向迁移。仅在隔离 SQLite 验证过迁移，未执行生产迁移。


## 公告管理（迁移 155_announcements）

`ark_knowledge_libraries.managed_by` 为 nullable varchar(32)，公告库值 announcement。正文、目录、修订、审批、图片与成员均复用知识库，不复制正文。

| 表 | 责任及关键约束 |
|---|---|
| ark_announcement_config | 单例 id=1；library_id 唯一；目标群、机器人、执行账号、配置版本、周报时刻和通道验证 |
| ark_announcement_items | document_id 主键/FK；置顶、发布时间/发布人、撤回信息 |
| ark_announcement_revision_meta | revision_id 主键/FK；类别名称快照、重要、生效/截止、变更说明；迁移 185 新增 push_dingtalk 非空布尔值，默认 true 保留历史推送行为 |

迁移 186 汇合已部署的 183_portal_password_login 与 185_announcement_push_option 两支，保留原有 183/184/185 父节点，不重复修改密码列。生产实读 183 时升级计划为 184 → 185 → 186；186 本身不执行表结构或业务数据变更。
| ark_announcement_publications | 发布/撤回事件；唯一 document_id+revision_id+kind |
| ark_announcement_weekly | 唯一 library_id+period_start；冻结来源、正文、generation、旧版历史、生成租约 |
| ark_announcement_deliveries | 唯一 source_key+sequence；内容和目标快照、授权指纹、租约、尝试、回执、错误 |
| ark_announcement_reads | 迁移 182；复合主键 user_id+document_id+revision_id，首次 read_at（北京时间）；用户/文档/修订 FK |

新迁移接 154_okki_outbound_tasks，重复执行检查已存在结构，保留数据；降级拒绝自动删除历史。已验证 SQLite 升级/重复执行与 MySQL DDL 编译，未执行真实 MySQL 升级。生产按既有发布入口先备份与迁移演练。

`182_announcement_reads` 接当前 main 的 `180_settlement_funding_amendment`。user_id 在 MySQL 使用 INT UNSIGNED，与 ark_users.id 一致；document_id/revision_id 使用 BIGINT。重复阅读保留首次时间，重新发布新的修订独立计算未读；全部已读只写当前可见版本，不改其他用户。撤回/失效/删除后保留阅读事实，但不计入提醒。升级重复执行保留数据，降级拒绝删除阅读历史。该公告功能原实现阶段仅验证隔离 SQLite 升级及 MySQL DDL 编译；该阶段未执行生产迁移。客户门户任务随后实查生产已为182；未发布的密码迁移183接在182后，保持单 head。


### 发票检验照片要求（208，2026-10-27）

`ark_invoices.inspection_requirement VARCHAR(16) NOT NULL DEFAULT 'single'`，值域 single=单张检验照片、detail=明细检验照片。迁移只新增该列：存量明确 `okki_new_deal=1` 回填 detail，其余（含 NULL）single；不修改原业务字段或明细。新建经服务端解析新成交后赋默认，显式选择优先，编辑未传保留存值。降级保留该列和已保存仓库要求；生产迁移仅由正式部署入口执行。

新关联同步快照显式保存该字段并纳入内容版本。迁移前快照仅在本字段仍是确定性迁移默认、其余原版本内容一致时允许继续核对；旧命令重放只排除当时尚不存在且请求确实未传的新字段，身份与其余命令哈希仍严格一致。

### 发票客户等级（157）

- `ark_invoice_customer_profiles`：方舟本地客户资料，`customer_id` 主键关联只读镜像 `customer_info.company_id`，`customer_grade` 为可空的 S/A/B/C/D/E，`updated_by` 记录修改人。客户等级与发票共用事务保存，原子 upsert 防止首次建档冲突；不写 `lsordertest.customer_info`。
- `ark_invoices.customer_grade`：本单等级快照。存量 NULL 不做回填；客户端未提交字段时，新建继承客户默认等级、编辑保留本单值。显式修改等级（包括清空）更新客户资料，编辑旧单但未改变等级不会覆盖客户的新默认值。

## 158 订单关联同步

ark_invoices.linked_sync_id：当前关联任务写锁标识，结束后清除。新增ark_invoice_linked_syncs：id、invoice_id（索引/FK）、request_key（唯一）、request_hash、status、before/after/steps（JSON）、run_token、lease_until、created_by、created_at、updated_at。日期统一北京时间。保存与占用订单在同一事务；运行令牌保护中间提交与恢复。降级禁止删除审计记录，使用前向迁移。详见[invoice-linked-sync.md](invoice-linked-sync.md)。

### 普通订单同步任务（289）

`ark_invoice_order_sync_tasks` 保存原申请人、受理时的订单版本与办理资料摘要、原发送身份、执行租约、状态和结果。`active_invoice_id` 上的唯一约束保证一张订单同时只有一个活动任务。收到不确定回执时保留活动身份，已明确成功或失败后释放。业务保存标记被修改取代的任务。原发送完成事务记录确认成功或明确拒绝时的资料摘要，刷新后仍可查看当前版本的结果。此表按需登记新任务，迁移无需回填历史订单。

### 出库删除审计复用（2026-09-20，无迁移）

`ark_shipping_operation_events` 复用 `(scope,request_id)` 唯一约束，`scope=outbound-delete`、`request_id=小满outbound_invoice_id`；`outbound_record_id` 保存本地镜像记录 ID，`action` 为 delete_pending/delete_uncertain/delete_failed/outbound_deleted。payload 保存删除前小满快照、关联订单及自动任务原状态，result 保存状态与北京时间核对时间。outbound_deleted 为单调完成标识，用于屏蔽迟到镜像；不直接删除 lsordertest 记录。相关 ark_okki_outbound_tasks 暂停为 skipped/delete_pending:<id>，成功改为 skipped/deleted:<id>；明确失败恢复原状态，不确定状态不自动恢复。

## 161_invoice_lifecycle

ark_invoices 新增 nullable JSON sync_attempt（推单令牌/北京时间租约）、nullable JSON cancellation（取消阶段/原因/执行权/证据）、非空 SmallInteger outbound_auto_requested 默认0（自动出库登记，历史数据不追建）。复用 InvoiceSyncLog 保存取消及恢复审计，ReceiptLog 保存回款变更前后证据；回款业务状态增加 remote_deleted，原远端ID和凭证仍保留。迁移可重入，不允许降级删除审计字段。

## 164_battle_posters（父163_okki_presence_days）

`ark_battle_reports` 增加 nullable JSON `work_dates`（北京时间计时日期数组）、Boolean `poster_push_enabled`（非空、默认false）。新增 `ark_battle_report_deliveries`：id、report_id(FK)、report_date、slot、snapshot(JSON)、destination_hash(SHA256，无凭据)、deliveries(JSON，两图各自状态/次数/安全错误)、created_at/updated_at（北京时间）。唯一约束 `(report_id,report_date,slot)` 防重复时段；report_id索引支持历史查询。新迁移仅增量加字段和表，不自动启用群推送，不删除或重算已有目标。

JSON状态：pending/sending/sent/failed/uncertain；先提交sending再外发，未知结果不自动重发。snapshot保存两张图共用的统计时间、名单、目标、GMV、精确判色结果及计时日历。图片位于私有缓存，业务JSON不走匿名端点。降级拒绝删除投递历史，需前向迁移。

## 169_pcw_customer_workbench（父168_customer_media_customer_tags，2026-09-25 生产迁移完成）

私海客户工作台（PCW-01..06）。新增 19 张表：`ark_customer_work_items`（事项，unique(business_key,business_cycle) 跨日去重）、`ark_customer_evaluation_runs/items`（每日评估批次与逐客户结果，unique(business_date,rule_version,scope_hash,run_kind,attempt) 与 unique(run_id,customer_id)）、`ark_customer_fact_reviews`（AI 建议审核，unique(candidate_fact_id)）、`ark_customer_conversation_bindings/_events`（会话绑定与不可变审计，unique(source_system,account,conversation)）、`ark_customer_conversation_analysis_jobs`（分析任务，unique(conversation,input_hash,binding_version,rule_version)）、`ark_customer_order_batch_map`（商业采购批次映射）、`ark_customer_reorder_windows`（复购窗口，unique(occurrence_key)）、`ark_customer_monitor_subscriptions/_events/_event_sources`（监控订阅/变化事件/多源证据）、`ark_customer_maintenance_plans/_occurrences`（六类维护计划与稳定实例，unique(plan_id,occurrence_key)）、`ark_customer_sample_cases`（样品阶段机，unique(sample_order_id,item_set_hash,feedback_round)）、`ark_customer_shipment_order_links`（物流-订单多对多）、`ark_customer_campaigns`（活动）、`ark_customer_operation_receipts`（幂等回执，unique(actor,scope,key_hash)）、`ark_customer_notification_deliveries`（通知 outbox）。

`ark_customer_actions` 扩展 7 列：work_item_id（FK，存量行为空）、action_round、parent_action_id（自引用行动链）、row_version（server_default 1）、original_due_at（原期限，改约不变）、business_due_at（当前期限）、due_provenance；unique(work_item_id,action_round)（历史 NULL 行不受约束）+ 索引 (owner,status,business_due_at)。126 冻结契约测试以显式 post-126 列登记方式扩展，冻结资源文件不动。

## 172_workbench_lifecycle（父 171_customer_tag_display_value）

客户工作台 v2 在已有 `ark_customer_work_items` 上增补目标类型/定义、负责人、八态等待与暂停字段、结果有效性与来源版本。原 `awaiting_reply` 确定性映射为 `waiting/customer`；旧 `resolved` 保留历史而标记 `legacy_unverified`，不会补造证据或自动纳入当前有效解决数。迁移前须暂停相关写入并按项目发布流程备份；迁移不运行旧事项生成任务，也不自动发送客户消息。迁移设计为前向修复，downgrade 不删除审计/容量账本。

新增七张表：

| 表 | 持久约束与用途 |
| --- | --- |
| `ark_customer_work_item_events` | 事项状态、来源失效、归属变更与纠正的不可变事件；保存版本、原因、证据和输入版本。 |
| `ark_customer_work_item_dependencies` | 事项对行动/物流/设计源任务的有版本观察；`(item_id,source_domain,source_id)` 唯一。源任务仍由原模块执行。 |
| `ark_customer_delegations` | 准备型委派的代次、来源版本、状态和真实 Agent Run 关联；旧代次不重新激活。 |
| `ark_customer_daily_plans`、`ark_customer_daily_admissions` | 北京业务日容量快照与每项入选账本；计划按 `(actor_user_id,business_date)` 唯一，入选按 `(plan_id,item_id)` 唯一。 |
| `ark_customer_work_item_feedback` | 目标修订下按准确性、适用性、采纳分开的反馈，重复提交受唯一键与回执约束。 |
| `ark_customer_work_item_source_deliveries` | 来源观察的持久去重水位；重复或乱序通知以实时源对象重新观察，不将旧载荷覆盖新状态。 |

网站、选品页等服务入口复用已有 `ark_customer_annotations` 的受治理备注：`content_schema_version=v1`、`content_json.kind=service_asset_v1`，保留登记和撤销记录，不新增网站效果指标表。客户合并/拆分继续由现有 annotation 逻辑归属和隐私裁剪处理。


## 174_domestic_decision（父173_task_center）

新增七张分析域表，原内贸订单/账本作为事实源，没有复制生产业务库或改写历史。

| 表 | 用途及约束 |
| --- | --- |
| `ark_domestic_analysis_attr_mappings` | 人工标准属性；property/product_type/raw_value唯一，版本避免覆盖修改，不回写原单。 |
| `ark_domestic_analysis_config` | key主键，JSON值、版本、维护人；迁移仅登记受控AI假设模板，不伪造历史覆盖起点。 |
| `ark_domestic_analysis_events` | 原业务事务内必要before/after，稳定source_event_key唯一，实体/客户/订单/归属/操作人/业务日/北京时间；删除明细保留必要快照，不含联系方式或凭证。 |
| `ark_domestic_analysis_runs` | UUID、本人、查询、结果、授权客户集合、资金标识、数据指纹、创建/到期；交互证据1天，读取重复鉴权，下钻检查来源版本。 |
| `ark_domestic_analysis_views` | 本人查询与rolling/fixed时间模式；共享仅过滤条件，乐观版本。 |
| `ark_domestic_analysis_actions` | 当前客户内部行动、来源/请求指纹、固定证据、负责人、期限、状态、实际结果与条件变化；(owner,source_key)和(owner,request_key)唯一，转交查重在客户锁内完成。 |
| `ark_domestic_analysis_jobs` | 本人brief/export/plan任务、请求指纹、固定run引用、queued/running/succeeded/failed、开始/结束与结果；(owner,kind,request_key)唯一，下载24小时有效且重复鉴权。 |

所有用户FK为unsigned INT，账本源entity_id支持BIGINT；时间统一北京时间。六项新权限只登记，旧角色不自动获得读取、资金或全量范围。权限撤销/客户转移立即作用于新请求的结果读取、任务、证据和下载。迁移降级明确拒绝删除审计/报告/行动数据，修复采用前向迁移。

初始迁移曾在内存 SQLite 隔离验证；生产执行证据见[交接文档](handoff.md)，后续发布仍依[统一发布入口](../deploy/README.md)核验实际 schema 与容量。数据库约束、MySQL 并发及大样本性能须按具体变更选择目标环境验证。详见[模块说明](domestic-decision.md)。

## 客户下单门户（迁移176/177）

新增模型位于 `backend/app/portal/`，统一前缀 `ark_order_portal_`，不复用客户素材门户账号。基础迁移为 `176_customer_order_portal`；初始开发阶段的离线 SQL 验证与后续实际迁移是不同证据，当前执行状态见[交接文档](handoff.md)。

| 分组 | 表后缀 |
| --- | --- |
| 身份和授权（11） | auth_barriers、sites、customer_access、accounts、memberships、invitations、auth_challenges、rate_buckets、preauth_sessions、sessions、history_grants |
| 目录和映射（3） | catalog_items、catalog_grants、mapping_revisions |
| 交易与永久记录（8） | quotes、requests、revisions、request_lines、conversions、pi_amendments、publications、command_receipts |
| 审计和通知（2） | audit_events、outbox |

模型采用复合外键约束账号/公司/站点、请求/修订及PI绑定，保护同一报价最多一个请求和同一请求永久建票标识；不允许破坏引用删除发票。新增 `ark_invoices.portal_document_version BIGINT NOT NULL DEFAULT 1`，不改变既有API中内容SHA256形式的edit_version。

字段设计见[门户数据模型](requirements/2026-09-30-customer-order-portal/02-data-model.md)，实施进展见[交接记录](handoff.md)。状态列统一为status；quotes不保存冗余consumed_request_id，由requests.quote_id唯一键回查结果。


`invitations`、`auth_challenges` 及账号 `verified_at/invited` 状态仍用于申请获批后的邮件激活与审计；员工直接建号和密码登录同时保留。183 仅增加可空 `password_hash`，不会通过迁移自动激活账号。认证与发信流程见 [API 参考](api-reference.md)，实际开关见交接记录。

## 177_portal_pi_header

父迁移176_customer_order_portal；为ark_order_portal_revisions新增invoice_presentation_json JSON NULL，持久化后续PI客户确认的商业头部。旧NULL不回填，不改旧交易摘要；新非空快照进入revision hash且受ORM不可变保护。客户视图裁剪内部来源/ID，发布仅使用已接受快照。该迁移只做加列，禁止删除已确认证据的降级；初始开发验证包括 MySQL 离线 DDL 和隔离 SQLite 保留旧行测试；后续迁移和交付状态统一见[交接文档](handoff.md)。

## 门户名片二维码（290_add_portal_contact_images）

接 `289_order_sync_queue`，在方舟库新增 `ark_order_portal_contact_images`。每行保存主键、唯一对外 UUID、所属站点、渠道（WhatsApp 或 Instagram）、重编码后的 PNG 字节（MySQL `MEDIUMBLOB`，延迟读取）、SHA-256、字节数、宽高、上传员工和北京时间。站点与上传员工外键限制删除。应用以不可变记录保留旧图和上传审计。名片引用存于 `sites.policy_json.sales_contacts`，历史 JSON 缺少新字段时按空值处理。迁移只建表，应用回滚时保留图像数据。

## 201_portal_access_requests（开发中）

父迁移200。新增 `ark_order_portal_access_requests`：客户公开提交全名、电话、邮箱，状态为 pending/approved/rejected/cancelled；批准时记录审核员工、原因，并绑定已存在的客户账号与客户门户授权。客户输入不含密码，申请也不创建权限。批准复用现有 invitation outbox，客户通过一次性激活邮件请求验证码并设置密码。申请数据有站点/状态/邮箱索引，所有时间使用北京时间。申请表不保存密码或明文 token。

## 200_portal_quote_fee_estimate（开发中）

父迁移199。`ark_order_portal_quotes` 新增 nullable JSON `fee_estimate_json`：自动运费（按总克重阶梯）与所选付款方式手续费的计算结果，status 为 confirmed（含 weight_grams/shipping/surcharge/total）或 manual（over_limit/unknown_weight）。仅在非空时纳入报价证据哈希，旧报价哈希不变；只新增不回填，降级被拒绝。配置位于 `Site.policy_json.auto_fees`（enabled 默认 false、shipping_tiers 默认 300/600/800/1000/1300/1600/1800/2000g→40…96 USD）与 `payment_terms[].method_label/surcharge_percent`，无表结构变化。初始隔离验证不代替后续生产迁移回读，执行记录见[交接文档](handoff.md)。

## 199_portal_catalog_families（开发中）

父迁移198_customer_media_playback。新增 `ark_order_portal_product_families`（站点内产品族：销售单位、单位克重、起订/步长、无货阈值（销售单位）、展示工艺档、排序、状态）与 `ark_order_portal_color_swatches`（站点内按规范化色号键 color_key 唯一的色块图、展示名、状态）；`ark_order_portal_catalog_items` 新增 nullable `family_id`（FK→product_families，RESTRICT）与 `grade`（standard/super/ultra），MySQL 加检查约束“二者同空或同时有值”。只做新增，不回填，旧商品保持未归类；降级被拒绝。归入产品族的商品由服务层继承起订/步长，safety_buffer = 无货阈值 × conversion_factor（换算为库存单位）。色型不另存，读取 `ark_price_color_types` 与标准价保持一致。隔离验证与生产迁移执行记录分别留证，后者见[交接文档](handoff.md)。

## 180_settlement_funding_amendment（未付款旧批升级审计）

父迁移 `179_presale_funding`，新增 `ark_settlement_funding_amendments`，不回填或改写旧报价/收款。保存原结算、发票、回款FK，独立唯一 request_key 和输入摘要；同一 settlement 最多一次升级。before_snapshot/after_snapshot/evidence 为非空JSON，完整保留前后报价、原创建身份、付款事实与验证证据；actor_id、reason 与北京时间 created_at 可追溯操作。原结算/产品/远端运费身份不变；升级只新建余额占用应用，未实际出库不核销。downgrade拒绝删除审计，修复使用前向迁移。


## 内贸交付批次与货款核销（186）

迁移 `206_domestic_shipment_cancel`（接 `205_domestic_item_termination`）为 `ark_domestic_shipments` 增加可空 `cancelled_at DATETIME`（北京时间）、`cancelled_by INT UNSIGNED`（FK → `ark_users.id`）、`cancelled_units JSON`（按批次明细ID保存取消时具体件ID/件号）。旧行不回填。取消保留批次/明细与具体件，只释放 `ark_domestic_shipment_units` 占用关联；核销表不改，已有任意核销关联禁止取消。降级拒删审计字段。

迁移 `186_domestic_delivery` 接 185。新增 `ark_domestic_shipments`（同客户跨订单批次、发货/收货事实、幂等指纹）、`ark_domestic_shipment_lines`（订单明细及顾客/规格/价格/数量快照）、`ark_domestic_shipment_units`（具体件唯一交付关联）、`ark_domestic_receipt_allocations`（资金申请到批次的不可删增量核销，`ledger_id` 为已入账证据，`business_key` 唯一）。FK 保持目标类型一致。资金申请增加可空 `receipt_date`、`payload_hash`，类型扩展 `receipt`；历史字段和资金记录不猜配、不回填。所有新审计时间用北京时间，downgrade 拒删。行为及历史对账边界见 [内贸交付说明](domestic-delivery.md)。

迁移 `280_domestic_recharge_allocate` 接 279。充值核销在同一分配表追加记录，`ledger_id` 指向实际入账的正向充值，`request_id` 为空。货款申请沿用原关联方式；约束要求申请和资金流水至少有一个来源。迁移保留已有记录，存在已保存的充值核销时拒绝降级，避免丢失资金与交付的对应关系。

内贸 `ark_domestic_order_items.status` 值域补充：`3=已终止`（原 `0=生产中,1=已完工,2=已发货` 保持）。复用现有 SmallInteger 列，不修改 schema；原因保存在现有 remark，资金差额记录在客户余额账本，历史报工和逐件记录保留。


## 内贸数量终止与整单跳过（迁移 205）

- `ark_domestic_order_items.termination_records`：nullable JSON，记录每次终止的 qty、原请求 qty、单件 ID/码、原因、user_id、request_id 与北京时间 terminated_at。订单/明细锁下追加；用于幂等退款与审计，带记录明细禁止硬删。部分终止从 order_qty 和订单 total_unit_qty 减去取消件数；整行终止保持原数量，status=3，不参与履约金额。
- `ark_domestic_item_units.status`：新增应用值 `2=已终止`，不复用、不删除；`0=普通改量停用,1=有效` 保持。单件编号允许空洞，后续加量保留历史身份。
- `ark_domestic_orders.skip_all_records`：nullable JSON，记录整次跳过的 request_id、原因、操作者、北京时间和首次结果，订单锁保证同键重试不扩大到新增工序或明细。逐工序事实继续写现有 skip_logs/skip_units，计件工资仍只读实际报工。
- 迁移 `205_domestic_item_termination` 衔接主线 `204_portal_delivery_profile`，保持单 head。迁移只由正式部署入口执行，实际执行记录见[交接文档](handoff.md)。

## Kindle 看板（207_inkboard）

仅新增个人数据表；迁移执行与真实设备同步验收分别记录在[交接文档](handoff.md)，不能由表已存在推断设备已完成绑定或同步。

| 表 | 主键与约束 | 主要字段 |
| --- | --- | --- |
| ark_ink_devices | id BIGINT；token_hash 唯一；owner_id 为 ark_users.id 的 unsigned FK | name、SHA256 token_hash、created_at、last_received_at、revoked_at |
| ark_ink_notes | id BIGINT；owner_id unsigned FK | title、body、version、created_at、updated_at、deleted_at |
| ark_ink_messages | id BIGINT；owner_id unsigned FK；(owner_id, request_key) 唯一 | title、body、priority、created_at、expires_at、withdrawn_at |
| ark_ink_receipts | (device_id, message_id) 复合主键与 FK | received_at、read_at |

所有 DATETIME 为北京时间。原始设备 token 只在签发响应出现，不入库。迁移禁止通过 downgrade 删除消息/备忘/回执。接口与边界见 [Kindle 看板](requirements/2026-10-25-kindle-dashboard.md)。


### 212_portal_customer_settings（2026-10-28）

`ark_invoice_customer_profiles` 新增 nullable JSON delivery_json 与 delivery_version（默认1），门户/员工共用地址；`ark_order_portal_catalog_grants.unit_price` nullable NUMERIC(12,4)，仅当前客户授权商品USD专属价；`ark_shipping_inspections.shipment_tracking_id` nullable BIGINT 外键到 shipment_tracking.id，删除RESTRICT；另有 shipment_version（默认0），物流绑定不改变验货版本。迁移更新已有产品族缺货阈值及继承规格换算字段。不改 customer_info，不回写历史订单。

迁移 `291_portal_customer_notes` 新增 `ark_order_portal_customer_notes` 和 `ark_order_portal_customer_note_revisions`，分别保存门户共享注意事项（含作者、编辑人、撤销人和时间）及修改前的正文。注意事项所属访问及员工外键使用 RESTRICT。授权表新增 `unit_price_set_at` 保存当前专属价的设置时间，迁移前缺少逐条证据的历史时间保留为空。

迁移 `292_portal_price_workbench` 给商品授权添加可空的 `price_percentage_json`，保存百分比调价方式、比例、基准价和采用的标准价。新表 `ark_order_portal_catalog_price_changes` 逐商品记录专属价和实际报价的调整前后金额、比例、当时标准价、原因、员工和北京时间。迁移只增加结构，已有授权、价格和设置时间原样保留。

## 内贸客户跟进（246_domestic_followup，接 245_commerce_transition，本地实现未部署）

新建 8 张表，不改既有表；不建 ORM relationship（红线 9），关联由 service 显式查询。FK 类型与目标列一致：客户 `ark_domestic_customers.id` 为有符号 INT，用户 `ark_users.id` 为 unsigned INT，发货批次 `ark_domestic_shipments.id` 为 BIGINT。downgrade 只删表，三个 sys_dict type 的初值不随降级删除。

后续 `249_followup_revisions`（接 `248_navigation_config`，2026-11-04 本地实现）新增修改历史表，并为截图增加 `archived_at DATETIME NULL`、发件箱增加 `send_claimed_at DATETIME NULL`；不改已有业务数据。已提交编辑递增原 `version`，客户和原作者不变。条目 `withdrawn` 表示编辑移除，保留行和关联任务；截图归档仍保留原 followup_id 和物理文件。新增时间均为无时区北京时间。

| 新增表 | 主键与约束 | 主要字段 |
| --- | --- | --- |
| `ark_domestic_followup_revisions` | id BIGINT；request_id 唯一；(followup_id,version) 唯一 | followup_id FK BIGINT、editor_user_id FK INT UNSIGNED、version、request_hash、reason、before_snapshot/after_snapshot JSON（原文、条目、截图和任务快照）、created_at |

修改历史只追加，不提供删除/覆盖入口；249 降级遇到已有历史时阻断。发送前以 `send_claimed_at` 领取五分钟租约，编辑只取消/更新尚未领取或租约过期的通知，发送失败解除租约后重试；已发送或有效租约内的在途消息不撤回。

| 表 | 主键与约束 | 主要字段 |
| --- | --- | --- |
| `ark_domestic_followups` | id BIGINT；`request_id` 唯一（客户端幂等键） | customer_id（草稿可空）、author_user_id、followup_date、channel、raw_text（业务员原文，永不被 AI 覆盖）、summary、state_changes JSON、next_date/next_plan/next_method、chat_title、source、status（draft/confirmed/discarded）、ai_status/ai_result/ai_error/ai_log_id、version（乐观锁）、confirmed_at |
| `ark_domestic_followup_items` | id BIGINT；索引 (kind,status,customer_id) 和 (handler_user_id,status) | followup_id、customer_id（冗余供看板查询）、seq、kind（content/issue/suggestion）、text、category、severity、origin（user/ai_inferred）、status、handler_user_id、resolution、resolved_at、resolved_by_followup_id |
| `ark_domestic_followup_attachments` | id BIGINT | followup_id（上传后未绑定为空）、uploader_user_id、seq、file_path（domestic 存储相对路径）、file_name、mime_type、file_size、ocr_status（pending/done/failed）、ocr_text、unreadable_note |
| `ark_domestic_customer_aliases` | id INT；(alias_norm, customer_id) 唯一 | customer_id、alias、alias_norm（去空白小写）、hit_count、created_by |
| `ark_domestic_followup_tasks` | id BIGINT；`source_key` 唯一（一个来源只生一次任务） | task_type（plan/receipt/issue/suggestion）、customer_id、assignee_user_id、title、due_date、status（todo/done/expired/cancelled）、snooze_count、payload JSON（批次列表/计划内容/条目摘要快照）、source_followup_id、source_item_id、closed_by_followup_id、closed_reason、closed_by_user_id、closed_at |
| `ark_domestic_followup_task_shipments` | id BIGINT；`shipment_id` 唯一（保证每批次只提醒一次） | task_id（FK → 任务）、shipment_id（FK → `ark_domestic_shipments.id`） |
| `ark_domestic_followup_digests` | id BIGINT；(user_id, digest_date, kind, ref_key) 唯一 | user_id、digest_date、kind（daily=每日汇总/urgent=紧急异常）、ref_key（daily 为空串，urgent 为 `item:<id>`）、title、markdown、attempts、last_error、pushed_at |
| `ark_domestic_followup_config` | key VARCHAR(64) 主键 | value JSON、updated_by、updated_at |

同迁移种三个 `sys_dict` 值域初值（迁移不 import 业务代码，初值与 `app/domestic_followup/constants.py` 的 `DICT_SEEDS` 手动保持一致）：`domestic_followup_state_change`（订单减少/增长等 14 项）、`domestic_followup_category`（质量/发货物流/色差/尺寸/价格/售后退换/服务/产品需求/其他）、`domestic_followup_channel`（微信/电话/视频号/到店/展会/其他）。口径与盲区见[模块说明](module-notes.md)。

### 跟进闭环（267–270，本地实现未部署）

| 对象 | 约束与用途 |
| --- | --- |
| `ark_dom_followup_templates`（264） | `(code,version)` 唯一；保存 T01–T10 不可变版本。生效/退休状态、准备与录入字段 JSON、最短写法、AI 场景要点、预算参数、禁用补全规则、维护人和北京时间。 |
| `ark_domestic_followups.disposition/disposition_note`（265） | 无采纳下一步时选填等待客户、暂停或关闭及一句理由；不生成任务。 |
| `ark_dom_followup_preps`（266） | `request_id` 唯一、`followup_id` 可空唯一；保存作者、模板版本、目标、联系依据、已知事实、待确认、答案、策略与次数、证据版本、来源待办和乐观锁。未使用卡超期或换人收口为 expired。 |
| `ark_domestic_followups.prep_id`（266） | 普通索引；草稿即可关联，确认时由准备卡唯一 `followup_id` 保证只能使用一次。 |
| `ark_domestic_followups.template_code/template_version/template_answers`（267） | 保存当时的场景版本及 `{fields,questions}` 答案，历史不随模板新版改变。 |
| `ark_domestic_followups.recorded_outside_scope`（271） | 布尔，非空，默认 false。由服务端标记仅凭流失客户例外录入的记录；它不授予后续历史补录资格，也不用于延长公海的未跟进释放周期。 |
| `ark_domestic_followup_items.nature`（267） | 可空 `customer_said/business_fact/assessment/to_confirm`，与 `origin` 正交；旧记录为空，前端显示未分类。 |

`ark_domestic_followup_tasks.task_type` 新增 `action` 取值，不加列。`source_key=action:{followup_id}:{step_key}` 保证幂等；`payload` 保存步骤依据、事件、完成标准、出处、完成说明和取消理由。行动待办不进入 `CLOSABLE_BY_FOLLOWUP`、约定兑现或留下一步统计，完成/取消必须人工填写说明；归属变化按规则转移或关闭，第三人承办的技术任务在普通转手中保留。

### 跟进责任与接力协作（255_followup_collaboration）

迁移接 `254_ai_provider_runtime`。新表仅存跟进业务，客户归属与提成快照继续使用原表。时间列使用北京时间。

| 表 | 约束与用途 |
| --- | --- |
| `ark_dom_followup_responsibilities` | 客户 ID 主键。保存唯一主要跟进人、协作状态、阶段、责任版本、有效推进和计划日期。 |
| `ark_dom_followup_scopes` | 用户和范围键唯一。授权指定客户，或指定省及可选城市。`grant_source=collaborator` 表示添加协作人时自动补的客户级授权，移除协作人或释放客户时撤回；空为管理员配置或负责人接手（300 迁移）。 |
| `ark_dom_followup_collaborators` | 客户 ID 和用户 ID 组合主键。记录明确授予的协作关系。 |
| `ark_dom_followup_handoffs` | `(customer_id,pending_marker)` 唯一，只有待接收单使用非空标记。保留双方、版本、原因、交接内容和待办核对快照。 |
| `ark_dom_followup_collab_events` | `(customer_id,actor_user_id,idempotency_key)` 唯一。保存责任变更、原人及新人、原因、版本、任务结果和核实事件。 |
| `ark_dom_followup_customer_profiles` | 客户 ID 主键。保存微信联系方式和人工成交核实结果、依据、人员及时间。迁移 `258_followup_deal_override` 增加可空的 `deal_override_status`，空值沿用自动判定。修改及恢复记录到 `ark_dom_followup_collab_events`。 |

`ark_domestic_followups` 增加沟通结果、障碍、证据类型、共享摘要、有效推进与责任版本。`ark_domestic_followup_tasks` 增加可空计划用途，历史任务保留未分类。迁移登记沟通结果和推进障碍字典。已存在协作数据、结构化记录、计划用途或协调配置时，迁移拒绝降级。

# 本地产品与库存账（迁移 227，开发分支）

| 表 | 用途与约束 |
| --- | --- |
| `ark_catalog_products` | 本地产品身份，唯一编码、名称/展示名、类别、型号、停用标记 |
| `ark_catalog_skus` | 本地 SKU，唯一编码、产品外键、颜色/尺寸/卷度/克重；成品计量为整数件 |
| `ark_catalog_external_identities` | 来源+租户+外部产品/SKU 四元组唯一映射；不把外部 ID 当本地主键 |
| `ark_warehouses` | 仓库编码、名称、停用；主键顺序锁是库存操作互斥边界 |
| `ark_stock_balances` | 仓库+SKU+质量状态唯一余额，实存/预占/版本；非负且实存不低于预占 |
| `ark_stock_documents` | 库存操作头、幂等键及请求摘要、来源、操作者和北京时间；冲销关系唯一 |
| `ark_stock_ledger` | 单据+行号唯一的有符号实存/预占变动和变后余额；只增事实，不覆盖历史 |

迁移只增加结构，不猜测历史身份、不自动建立期初、不重放旧库存。不支持删除账本式 downgrade，修复走经审计的向前迁移。库存服务保存点保证多行原子性，调用方提交外层事务；HTTP 边界失败回滚。并发验收使用隔离 MySQL RR，不以 SQLite 证明行锁。

## 本地订单及预占（迁移 228，开发分支）

继续使用 `ark_invoices/ark_invoice_items` 主账。订单新增 `transaction_mode`（既有行默认 `legacy`）、`commerce_status`、`commerce_version` 和可空 `local_customer_id`；明细新增本地 `local_sku_id` 及事务维护的 `stock_reserved_quantity/stock_shipped_quantity`。外部 ID 原字段保留，不自动推断历史客户或产品对应关系。

`ark_stock_reservations` 按订单行+仓库唯一记录本地 SKU、当前预占和累计正式出库。预占/释放/消费同时更新订单行跨仓投影、责任行、库存余额和库存单据流水。订单行当前读保护跨仓需求上限；空责任行及空余额用先插入认领，避免 MySQL RR 的缺失键 gap lock。缺失余额的预占直接拒绝，不创建零库存。

`ark_invoice_commerce_events` 保存全局唯一请求键、请求摘要、动作、完整命令快照、订单外键、操作者和北京时间。确认订单在同事务建立现有 `ark_receivables` 应收（货款/运费分别记录）；取消保留原应收面额及事件，活动应收查询须排除已取消订单。已有出库或活动收款/发货结算时不能直接取消。

## 本地资金账结构（migration 229，开发分支）

- `ark_finance_books`：唯一账簿和已结账截止日。持久policy协调之后，资金变更先锁账簿，再依序锁订单、付款、应收等；关闭期间与资金写入原子互斥。
- `ark_finance_currencies`、`ark_bank_accounts`：币种汇率和收款账户。账户币种创建后不可变；不会迁移或猜测生产汇率。
- `ark_receipt_batches` 新增本地客户、交易模式、账户与银行流水唯一身份、确认状态/操作者/时间/业务日期、实际银行费/净到账、核销/退款累计、登记时人民币及美元汇率。既有批次默认为legacy，原记录不回放为新确认收款。
- `ark_receivables` 新增本地有效核销累计、应收调整累计、到期日；原面额保留，余额按面额+调整−核销计算。
- `ark_finance_events`：不可变资金命令、请求摘要、业务日期、相关付款/核销/应收、金额、美元提成基数与操作证据。收款/退款流水跨表在账簿锁下核验；仅未确认作废可释放当前流水占用，事件保留原始引用。
- `ark_receipts` 移除批次+应收唯一限制，保留请求键唯一；允许同一付款对应应收多次分配及撤销重分配。历史bank_charge是客户附加费分摊，绝不覆盖为银行实际费用。旧远端同步入口不处理本地not_applicable核销。

229及保留旧结构与数据的完整链已在本轮独立MySQL随机schema验证，证据见双路线开发验收报告；不会自动downgrade删除资金事实。

## 231 本地履约合同与检验绑定（开发分支）

`231_local_fulfillment`接230：`ark_invoices.local_deposit_amount/local_deposit_charge`保存首款合同组成；不拿实时internal_received代替合同首款。`ark_shipping_inspections.local_outbound_id`唯一外键关联`ark_shipment_outbounds`，`local_outbound_version`冻结检验对应明细版本；历史记录保持NULL。

复用ShipmentSettlement/SettlementItem/SettlementApplication/ShipmentOutbound，不另建销售或现金主账。local出库payload保存本地行身份/仓库/明细快照，状态local_pending/local_ready/local_shipped/local_cancelled，不进入远端发送状态。资金占用分别守恒gross本金和客户附加费；库存出库单ID、检验身份及版本写InvoiceCommerceEvent。预售批次运费成立/取消分别写FinanceEvent，业务日不能逆序或跨已关闭期间。实际银行费继续只在ReceiptBatch，不能混入商品附加费。

本迁移已在隔离MySQL实际执行；此证据不替代历史迁移全链和生产切换对账。禁止downgrade丢弃合同事实。


## 本地部分冲回与售后凭证（232–234，开发分支未部署）

- `232_partial_receipt_reversal`（父231）：`ark_receipts` 增加 `reversed_amount/reversed_bank_charge NUMERIC(14,2) NOT NULL DEFAULT 0`，保留原金额与费用。仅旧本地已全额冲回记录重建累计投影，legacy不回填。有效额为原额减累计冲回，FinanceEvent保存每次负向经济事实和USD提成调整。
- `233_local_aftersales`（父232）：`ark_aftersales_cases.local_invoice_item_id` 可空外键关联本地订单行；`product_name_snapshot` 扩为512字符匹配订单事实，旧记录保留。
- `ark_aftersales_executions`：售后执行ID、case外键、可空发货行外键、动作、数量、库存单据外键、补发订单外键、业务日期、唯一请求键/摘要、不可变JSON依据、执行人及北京时间。库存凭证和补发订单关联各自唯一；查询按case/发货行索引。JSON记录批准快照、原应用/核销/资金事件、实际冲回/贷项/退款、币种/冻结汇率等来源证据。退货不减少原订单或发货行已发数量。
- `234_aftersales_money_release`（父233）：`ark_settlement_applications` 增加累计 `released_amount/released_bank_charge NUMERIC(14,2) NOT NULL DEFAULT 0`；原占用金额与费用保留。有效占用按状态与累计释放计算；已全部释放的应用有效额为零。`aftersales_release` 资金事件和Execution引用证明部分释放；通用退款接口不能伪造或消费未释放占用。

这些迁移只允许前向纠正，不提供删除经济事实的downgrade。开发验证仅使用隔离随机MySQL schema，不代表生产已迁移，也不替代空库历史全链验收。


### 本地提成依据与消费（235_local_commission，开发分支）

- `ark_commission_bases`：唯一原核销 `event_id`、稳定客户身份、冻结受益人/实际比例/规则版本/原佣金分金额；缺配置保存原因并等待有审计的一次补全，不阻断合法收款。
- `ark_commission_event_projections`：资金事件主键、原 basis 外键、唯一 `payment_id` 和每角色提成金额。退款按同一 basis 的累计应冲额之差投影；不以新身份重放历史已计提原款。
- `synced_payment.payment_amount` 及 `commission_detail` 金额/各角色佣金从 DECIMAL(12,2) 扩为 (14,2)，保留数据、默认值、nullable 和注释；本地原币与汇率仍以付款/资金事件为准。

### 本地经营投影（236_local_trade_projection，开发分支）

- `ark_invoices.local_rate_to_usd DECIMAL(18,8)` 在确认时冻结；`local_commercial JSON`保存业务来源、新签/首返/私单及客户地域快照。`ark_invoice_items.commercial_kind`区分sample/bulk，旧单保持NULL等待核验。
- `ark_customer_orders.local_invoice_id`是可空唯一外键，经营事实复用客户订单投影，不增加第二套订单主账；明细名称/型号/长度扩为512/200/128。
- `ark_trade_projections`以invoice_id为主键，customer_order_id唯一，保存已完成的订单版本、该订单资金事件/售后执行水位、内容摘要与投影完成时间。只有客户事实和复购窗口同时成功后才更新，失败回滚整个单笔投影。
- `ark_sales_roster`以本地业务员ID为主键，维护英文名、分队、阵营、目标、启用状态、并发版本、维护人和时间；可空唯一历史业务员ID仅供经核验的承接映射。
- 经营金额为合同金额减客户附加费，加非后补运费应收的调整，并加回已退客户附加费；现金核销冲回不减少经营金额。后补预售运费不纳入主订单GMV，物理退货也不直接改写合同购买数量。取消和零经营金额排除有效订单统计。

236的实际DDL、名册竞争及投影事务可见性/重复消费已在隔离MySQL验证；投影运行在独立READ COMMITTED事务，拒绝沿用旧RR快照。此证据不代替历史全链迁移验收。私单与取消、贷项归零订单排除；原合同零额且全为样品的正常订单保留既有新客口径，零元售后补发不计。已发货和部分发货保持有效，普通合同运费贷项扣减GMV，后补预售运费除外。

### 本地战报人员（237_native_battle_members）

`ark_battle_report_members.okki_user_id` 改为可空，历史值完整保留；`(report_id, ark_user_id)` 唯一约束仍是本地成员去重依据，历史非空外部ID仍受原唯一键保护。本地模式按 ArkUser 和 CustomerOrder 统计，不将方舟ID伪装成OKKI账号。多个无外部账号的员工可同时参与战报。降级不猜造外部ID，须使用经核验备份恢复。

### 本地销售部门（238_local_sales_department）

复用 `sys_dict.type=sales_department`，稳定身份为字典行ID；部门名称/代码可维护，但历史订单冻结名称和比例不随字典修改。`ark_sales_roster.department_id` 可空、外键指向该ID且删除受限。订单 `local_commercial.departments` 保存已确认分摊（本地部门ID、名称、Decimal字符串比例合计100%），`department_allocations` 保留制单输入。缺配置不阻断正常接单，但日报披露异常并阻止产生发送快照；管理员可通过带版本/原因/幂等键的归属核验动作补全或更正，InvoiceCommerceEvent保存前后值。

本地钉钉日报使用独立 `dingtalk_gmv_local_team/member/admin` 三类受保护字典；队长与人员均为 ArkUser ID，不能与历史外部ID混用，原日报三类配置保留供切换核验。部门分币按最大余数法，保证非负金额的各项非负且总和精确守恒。

### 本地配件价格（239_local_accessory_price）

`ark_std_prices.local_sku_id` 为可空唯一外键，引用本地SKU，删除受限；旧 `product_id/sku_id` 仍表示外部身份，迁移不猜测映射或覆盖历史价。本地价格写入只接受 `ark:product:ID` 与 `ark:sku:ID`，校验配件类别、父子关系及启用状态。旧价格需在历史承接阶段通过已核验映射转入本地引用。239已在隔离MySQL实际执行，并验证旧值、多NULL、唯一和外键约束；此证据不替代全链迁移。

### 完整本地迁移验证（base至240）

2026-10-03隔离MySQL8.4.6实际执行原始auth/DingTalk九表bootstrap、base至125、受控126专用证据链及复验、173至240，唯一head。126严格使用自身冻结物理合同，后续新增字段不回写该合同。修复138单例规则表禁自增以兼容CHECK(id=1)，233售后执行case_id匹配057既有BIGINT UNSIGNED，ORM引用同步；历史主键不改。合成旧订单/行/售后/媒体及已有统一客户逐列保留，原生资金/检验/出库/隔离退货在实际外键结构上通过。详见[迁移报告](reports/2026-10-03-local-commerce-migration.md)，不替代生产批准、真实数据期初对账或其余切换验收。

### 本地备货策略与生产购物车（240_local_replenishment）

`ark_safety_stock.product_id`、`ark_production_cart.product_id` 允许 NULL；各新增 `local_sku_id` 外键，分别以 SKU、用户+SKU 唯一。历史外部 ID 行原样保留，本地服务只访问明确的本地行。策略增加 `version`，首次保存使用 expected_version=0，更新须匹配版本。购物车名称扩至512、型号扩至200，由服务端目录生成规格，客户端名称不能覆盖产品事实。

备货销量按有效本地订单投影计算，未投影时拒绝返回旧销量；库存使用启用仓库可售在手减预占。生产完工但未验收入库仍计在途，已分配给客户订单且未收货部分不计自由补货能力。数量汇总转换为整数以支持日报 JSON 持久化，SKU 销量键二进制比较避免 MySQL 列与连接排序规则不一致。240历史保留、首次并发写、反序批量写及真实查询/日报写入已有隔离 MySQL 回归，不能替代完整历史迁移验收。

### 核验导入身份与只读归档（241_commerce_migration）

`ark_commerce_migration_batches`保存稳定batch_key、规范清单SHA256、源文件摘要、核验说明、业务基准日、原始结果、实际操作者及北京时间。`ark_commerce_migration_records`保存首次批次、source/tenant/object_type/external_id唯一组合、不可变content_hash/snapshot、catalog/archive角色及可空本地SKU外键。不是销售或资金主账。

新表来源身份与父子batch_key采用utf8mb4_bin；既有`ark_catalog_external_identities`四个来源身份列前向改为相同二进制比较，保留行和本地ID，允许不同大小写的真实源身份分别映射。归档JSON不做字段名/值归一化。迁移不重放资金、库存或提成，downgrade拒绝丢弃已核验身份。完整base至241真实MySQL链13项通过；目录/归档21项定向回归通过，详见[导入验证报告](reports/2026-10-03-local-commerce-reviewed-import.md)。尚未证明未结责任及期初可继续办理。

库存/半成品期初复用241的来源证据表，以opening角色、stock_balance/material_balance类型认领目标；成品local_sku_id有真实外键，仓库/质量及物料身份存于强类型核验快照，不增加平行库存表。initialize写现有StockDocument/StockLedger或InventoryLedger一次，acknowledge_existing只记录核对依据。金额/订单/已付提成责任尚未接入。

余额version与该目标流水条数匹配用于确认RR快照完整；所有受控成品/半成品写入每条流水递增一次版本（含0数量损耗）。旧半成品收货与调整统一Material共享当前锁→Balance当前排他锁→insert-first流水认领，fresh后才更新余额及收货数量；整笔SAVEPOINT避免失败认领残留。期初操作者/物料共享锁与原生生产领料FK锁兼容。真实完整迁移结构的同/异物料竞争、旧RR幂等与净零历史检测已验证，见[库存期初报告](reports/2026-10-03-local-commerce-inventory-opening.md)。

### 历史明细关联与提成人民币冻结（242_commerce_opening_links）

`ark_customer_order_items.local_invoice_item_id` 新增可空、唯一、RESTRICT 外键，引用原生发票明细；旧外部明细ID和原投影ID保持原样，迁移不自动猜测绑定。

`synced_payment.exchange_rate` 从 Numeric(12,6) 前向扩为 Numeric(18,8)，只扩大精度，旧缩放原值不除100、不覆盖。新本地投影保存实际冻结有效汇率；历史期初依据明确转换既有缩放口径。`ark_commission_event_projections` 三角色新增可空 Numeric(14,2) 的 `*_commission_rmb`；已有行保留 NULL，查询继续沿用原显示舍入；后续冲回从实际已付/已扣余额分摊剩余责任，不改写旧批次。

资金期初沿用241来源证据表，以 `opening/payment_opening` 保存完整原付款/核销/已发生退款/逐笔负提成核验快照。经济责任写现有 ReceiptBatch、Receipt、Receivable 和 FinanceEvent 的 opening_payment/opening_allocation/opening_refund；CommissionBasis 保存原已付消费身份及剩余USD/RMB。不生成历史正 SyncedPayment。242 已通过完整真实MySQL迁移及旧数据保留、三个并发旧RR请求和后续全额退款/重放验证，见[资金期初报告](reports/2026-10-03-local-commerce-finance-opening.md)。

### 完整订单承接与放行（243_commerce_order_bindings）

`ark_commerce_migration_records.local_invoice_id`、`local_customer_order_id` 新增可空、分别唯一、RESTRICT外键，指向现有发票主账及客户经营投影；旧行不猜测填充。opening/order_binding保存完整原合同、原明细及应收/经营事实与全部原身份，`_original_links`保留承接前的关联依据。沿用原 Invoice/InvoiceItem/CustomerOrder/CustomerOrderItem 主键及外部来源；非本地历史经营投影按已核验一对一行关联更新，原同步不得覆盖。

订单准备使用现有 commerce_status=opening，生产准备使用 transaction_mode=opening；普通写入口拒绝办理。shipment_opening、production_opening、material_allocation复用来源证据记录及现有发货/生产/领料模型。历史 SettlementApplication 标记已消费，原出库/API身份写不可变原依据并映射原检验媒体；历史已发出/已验收/已领料不生成新的物理运动。InvoiceCommerceEvent.opening_activate 保存整次联合放行命令和稳定结果，当前待供货预占通过原 StockLedger 建立一次。

合同变更已计入 Invoice.total_amount 时，应收 contract_change 事件引用真实 amend/opening_order 事件，经营统计不再次增加同额；独立贷项仍减少经营金额，释放客户费用按实际凭证加回。售后贷项同时减少当前应收费用额度，原合同和原核销事实保留。

完整真实MySQL链已升级至唯一head190并保留旧列；核验资金/历史履约/生产后放行、旧RR写入口拒绝、双请求一次预占及后续正常收款发货/生产验收已有实际证据。管理员导入工作台仅使用既有来源表，不增加表；摘要分页单独读取当前责任状态，原始snapshot通过详情读取。未决动作核验及完整R01–R22候选验收仍需继续，不代表生产已切换。

### 原非标聚合身份保留（244_customer_item_aliases）

`ark_customer_order_items.projection_role` 默认为active；核验后的原通用聚合行改为historical_alias，保留其全部原值、时间、主键及历史引用。真实活动行的可空 `historical_alias_id` 为同表RESTRICT外键，同时明确关联原 `local_invoice_item_id`。CHECK限制两种角色，并要求别名不再充当活动InvoiceItem或指向其他别名。活动统计显式排除别名；历史按ID读取继续可用，旧样品/物流关联不会被删除，新关联须避免与尚未结束的原聚合责任重复。

产品族四列前向扩为256：order_items.product_family、order_batch_map.product_family、reorder_windows.product_family、list_projections.primary_product_family。迁移读取并保留原nullable/comment；旧值不截断，长经营窗口/事项键使用确定性摘要，短键格式保留。既有原发票编号、真实规格及共享远端UID不改写。

未决物料核验不新增表；241来源记录以opening/material_resolution保存原operation身份和处置前后快照，typed local_invoice_id保持NULL，避免冒用243整单唯一关联。真正运动仍写现有InventoryLedger原finalize/release身份，余额version每次运动递增；再以material_balance认领期末并核对全流水。244完整实际MySQL迁移、旧聚合数量1保留、真实4+6行接续履约、256字符产品族及原生预售尾款均已验证，最新完整链证据见[双路线开发验收](reports/2026-10-28-commerce-dual-route-implementation.md)；原191候选为历史记录。


过渡期承接不新增表：完整期初批次结果关联现有 `ark_commerce_transfer_preparations.id`；原子放行回执保存在该准备记录的 verification 中，引用实际 InvoiceCommerceEvent。支付期初 snapshot 的 `_bank_identity_id` 指向复用的唯一银行身份；BankIdentity 的 payer_evidence 保留前归属和真实准备记录ID，不复制付款本金。旧责任结清使用现有 InvoiceAuthority/BankIdentity 的 settled_evidence，并复用 MigrationBatch/MigrationRecord 保存 request_key、清单摘要、审核依据和原账读回对象；不增加金额字段或完成布尔开关。

## 交易双路线协调（245_commerce_transition，开发分支未发布）

唯一新增迁移链为 `214_sales_return_ledger → 227_local_commerce → … → 244_customer_item_aliases → 245_commerce_transition`。旧候选174–191未曾发布，已整体重编号为227–244；不改main已发布的同号迁移。245使用冻结DDL，不能用当前ORM模型动态生成历史迁移。历史138内容保持主线版本，MySQL单例表的隐式自增冲突通过Alembic局部DDL适配修正，不stamp跳过。

245新增21张协调/对比表，不另建正式合同、库存或资金主账。核心表为 `ark_commerce_transition_policy`、`ark_commerce_writer_receipts`、`ark_commerce_invoice_authorities`、`ark_commerce_authority_events`、`ark_commerce_sending_claims`、`ark_commerce_claim_evidence`、`ark_commerce_resource_scopes`、`ark_commerce_bank_domains`、`ark_commerce_bank_identities` 及共享责任/移交表；对比表位于 `commerce_shadow/models.py`。

安装策略为 `legacy_only`，writer、资源和账户域均不自动伪造核验。按原Invoice.transaction_mode回填办理权，固化时间是安装时刻，不猜历史批准时间。InvoiceAuthority对Invoice使用RESTRICT；未生效草稿删除改为归档，合同、行、接入幂等与审计保留，正常查询隐藏归档。无经济事实的新草稿归档记录非经济结清依据，有原请求/物料审计等历史则继续保留待核清责任。

银行身份按主体/真实账户域/渠道/原流水唯一，payment_ref还有独立唯一约束，同一原付款不能再绑定第二个身份。源ReceiptBatch/Receipt、金额、原手续费和历史缩放汇率不重新生成；承接更新原身份的归属并追加依据。发送claim与原动作同事务提交，HTTP在提交后执行；unknown不因租约到期解除。所有并发协调以持久policy单例及当前读为起点，避免RR旧快照覆盖新办理权。

完整空库链及原数据保留已在自有回环MySQL8.4验证；具体结果见[开发验收报告](reports/2026-10-28-commerce-dual-route-implementation.md)，不代表生产数据库已升级。


## 客户跟进 AI 洞见（261_followup_insights，本地实现未部署）

接 `260_client_desk_board`，只新增两张 InnoDB 表，不改历史跟进字段。迁移已在隔离 MySQL 8.0.46 执行验证；正式库只能由部署入口升级。

| 表 | 关键结构与约束 |
|---|---|
| `ark_dom_followup_insight_snapshots` | BIGINT id；scope、目标 user_id（INT UNSIGNED FK ark_users）；status=queued/running/done/failed；trigger、period_start/end、record_count、payload JSON、错误类型、run_token；请求人/request_day 用于每日配额；generated_at/created_at/updated_at 为北京时间；读取及配额索引。 |
| `ark_dom_followup_insights` | BIGINT id / snapshot_id FK；category、可空 customer_id、theme_key；title/body/suggested_action/date/signals；evidence_followup_ids 和 evidence_versions JSON 只记录 ID/版本，不拷贝原文；public_summary 为独立匿名聚合生成内容；sample_customer_ids/sample_size/numeric_values 用于复核；source_insight_id 自引用绑定沿用评语；feedbacks JSON 按反馈人保存；task_id FK 且唯一；采纳人/时间/说明。 |

队列入场由既有配置表 `_insight_queue_lock` 行锁序列化；AI 网络调用不持有入场锁。执行令牌配合条件 UPDATE 阻止超时执行器覆盖结果。证据版本、当前责任人、有效成交样本均在读取时复核；task_service 的 `source_key=insight:<id>` 与建议行锁共同保证待办幂等。配置新增统计名单、非工作日、AI 生成开关，使用既有配置表；无统计汇总表。

实施证据与操作限制见[实施记录](requirements/2026-11-12-followup-stats-board/implementation.md)。


## 私海背调 v2（264_private_research_tools）

迁移接在 `263_customer_owner_claimed_at`。为 `ark_customer_research_tasks` 添加 `priority`（默认 0）和优先级与创建时间索引。旧任务保留优先级 0。被按需重跑取代的任务以 `task_status/result_review_status=superseded` 留档；有效运行通过原租约代次及 Run 状态围栏保护。

`ark_customer_research_tool_calls` 关联研究任务和 Agent Run。对 task/run/idempotency_key 唯一，记录租约代次、请求哈希、操作和目标、扫描先决记录、状态、供应商执行 ID、原始响应、绑定回执以及北京时间。调用记录和预占在请求供应商前提交。Monid 按整数微美元保存预占和已确认花费，已确认花费为空时仍占用额度。原始响应只用于服务侧审计与候选绑定，不进入客户读接口。
