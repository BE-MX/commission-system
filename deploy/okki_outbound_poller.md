# OKKI 出库单轮询器（目标以受管部署配置为准）

2026-10-23 本地候选修复历史任务重复占用：已完成出库后又更新订单、且缺少原生占库快照时，执行端仅核验与当前需求重叠的前序历史任务。镜像只发现出库 ID；小满实时详情与有效列表共同确认仍有效的待出库单，按已核实数量抵扣保留，未覆盖增量继续保留。查询失败、未决同步、混单或错仓不放行，已删除/未发现/不支持状态不释放。先核验历史占用，再读取实时库存。Python 自动/补货/增加出库数量与 Node creator 使用同一口径；普通库存列表不触发历史扫描。没有新增迁移，需应用与出库执行端同批发布。

2026-10-21 本地候选新增整单库存保留模块 `okki_outbound_stock.mjs`，必须与 poller、creator、mode 模块同批发布；不能只更新页面。库存等待任务可由出库列表「补货同步」立即核验并生成，不等待 15 分钟。后台原定时补查保留。

2026-12-12 部署围栏改为有界排队：发布时部署器持有 `ark-okki-outbound-poller` 锁做模式核验，原来零等待抢锁，遇到办公室库存执行围栏「释放即重取」会一直抢不到。现在部署器排队等待最多20秒、总截止60秒，业务方仍是零等待，互斥不变；持锁的几秒内办公室库存入口照常延后。改动在部署器控制端，不改出库工件，详见 [部署说明](README.md#2026-12-12-出库激活等待共享锁超时接续)。

同一个数据库命名锁覆盖订单成功同步、自动/手动出库及增加数量的相关入口；loop 每轮结束释放，等待下一轮时不持锁。legacy 认领和 creator 均检查 Python 原始发送事实，存在未完成事实或完成后迟到事实时不接管、不重发。手动入口不调用 install_mode，也不改变后台开关。

应用账户新增需要 `ark_shipping_operation_events` SELECT/INSERT、成功推单摘要与产品明细 SELECT；既有镜像仍只读。已有出库关联的实时数量写入 `outbound-stock-native`，未占用余量继续保留；非标跳过与确认删除不混入库存保留。开发规则与验证见 [补货同步](../docs/requirements/2026-10-21-outbound-replenishment.md)。

发票首推成功 → `ark_okki_outbound_tasks` → `okki_outbound_poller.js` →
受管 `okki_outbound_creator.mjs` → OKKI 待出库单（status=1，保持待出库，不自动确认真实发货）。库存交接以严格核验后的原生明细和可用库存读回计算，真实小满占库仍需发布后业务验收。出库单号 serial_id 默认取对应方舟发票 invoice_no，缺少发票号则阻止创建。提交前按 serial_id 全局实时查重（不受订单创建日期窗口限制）；其他订单已占用时改用 `invoice_no [order_id]` 并再次查重，两者均被占用则阻止提交。只有该精确查询返回 `HTTP 200 / code 404 / Not Found Resource` 才证明单号空闲，其他错误不得当成不存在。

订单编辑后点击「保存并同步」，只有订单成功同步、原出库单在方舟留下已核实删除记录、且实时查无有效关联出库单时，后端才把原任务重新入队；未建品非标行仍须人工核对，提交结果不确定的任务只允许核对，不能直接重排。任务原因中保留本次成功同步日志 ID，执行端再次核查实时关联、任务状态和最新同步日志。新批次的提交意图与成功台账写在 `logs/ark-outbound-regenerations/sync-<日志ID>/logs/`，保留原批次证据；同一同步批次发生不确定提交后不自动重发。新单按当前订单明细和发票号生成，仍通过每分钟轮询器消费，库存不足则等待库存恢复。出库单被删除本身不会触发重建，须在删除后再次成功保存并同步。
按单号仍能读到已软删除的旧单时，重新生成会将该单号视为占用并尝试带订单 ID 的备用单号；两者都被占用则停止提交。
出库备注 `remark` 取同一任务关联方舟发票的 `remark`，保留换行与空格，空值写空串；不取 OKKI 订单备注。创建后与持久意图恢复时回读备注，仅忽略首尾空白（小满保存时会去除）；正文、内部空格和换行仍严格比较。实质不一致进入 `uncertain` 待核对，不重复提交。已有单据仍跳过，不自动补填或覆盖备注。
原独立 `create-outbound.js` 保留，轮询器不再调用它。

## 部署

普通 `deploy.bat`（含 `--cloud-only`）已纳入本服务：从同一候选 revision 准备脚本，应用切换前暂停并排空，在应用/schema就绪后替换并校验，恢复原启用/运行状态，最后将出库版本校验计入整体发布成功判据。`--prepare-only` 不暂停服务。完整顺序和失败恢复见 [统一发布说明](README.md#okki-出库轮询器专项)。

单独维修入口仍保留；以下命令只更新本服务，不发布其他应用或执行数据库迁移，激活时显式启用调度：

```powershell
deploy\deploy.bat --okki-outbound-only --prepare-only
deploy\deploy.bat --okki-outbound-only
```

目标 `/root/.openclaw/workspace/okki-sync`；Node 使用已核验的
`/root/.nvm/versions/node/v22.22.1/bin/node`。运行依赖沿用该目录 mysql2、auth.js、
OKKI 配置。方舟数据库参数单独存远端 `.ark-outbound.env`（root:root / 600），
包含 ARK_DB_HOST/PORT/USER/PASSWORD/NAME、ARK_BUSINESS_DB_NAME、OUTBOUND_SCRIPT_DIR。
应用账户需要任务表 SELECT/UPDATE 及业务出库明细 SELECT；不授予镜像写权限。
不得把凭据文件纳入代码制品或日志。

预检校验 SHA-256、Node 语法、systemd 配置、数据库 SELECT 与 EXPLAIN UPDATE 权限；
制品在目标 `.deploy-state/ark-outbound/<digest>`，旧文件备份保留在该目录 backup。
启用前停 timer 并检查 service 空闲，避免运行途中换代码；timer 每分钟触发，
同一 MySQL named lock 限制一个受管轮询器，逐笔认领，回写校验 attempts 版本。
启用后的真实单据结果须再查任务表与 OKKI，不以 timer active 代替业务验证。

## 已有单与防重

1. 用镜像查关联出库 ID，再实时读取 OKKI 详情核对 order_id。
2. 未命中时，按销售订单 create_time 当天零点起查询全部出库更新时间列表，逐页、逐单核对详情关联。
   不只检查“已出库数量”：实测人工待出库单存在时，订单的 to_outbound_count 与 task_outbound_count 仍可能是 0。
3. 任一关联出库单存在即 `skipped`，包括人工创建、待出库、已出库和部分出库；不自动补差额。
4. 提交前用独占文件持久化 `logs/ark-outbound-intents/<order_id>.json`；成功后核验关联并记
   `logs/created-outbound.jsonl`。已有意图却查不到实时关联时，不自动再次提交。
5. 明确的 `HTTP=200 / code=404 / Operation Failed. 序号为[N]可用库存数量不足` 拒绝进入 `waiting_stock`，每15分钟复查，不受5次上限限制。其余业务错误仍按结果不确定处理。
6. 查询失败不创建。提交超时、响应丢失、结果缺字段、验证失败、子进程被杀且无法证明尚未提交时进入 `uncertain`，只读核对，禁止自动重发。
   明确的提交前错误进入 `failed`，默认最多尝试5次（`OUTBOUND_MAX_ATTEMPTS` 可调整），按 (attempts+1)×5分钟退避。
   该失败的 `last_error` 使用 JSON 记录 `outcome=pre_submit_failed`、`attempts`、实际 `max_attempts` 及原错误文本 `error`。每轮认领前按当前配置刷新失败任务策略，覆盖历史文本和变更后的上限；CAS 复核状态、次数及原错误，显式保留 `updated_at`，不重置退避或修改任务状态。后端只有核实记录与当前次数匹配且未达到上限时才显示“出库单正在自动生成，请稍后刷新查看。”；已耗尽或结果不确定提示人工处理。应用与轮询器应作为同一候选发布，旧执行端未补齐策略记录时显示重试状态待核对。

官方列表接口不支持 order_id 筛选；count 是总数、start_index 是页码、time_type=1 是更新时间：
[OKKI 销售出库单列表](https://open.xiaoman.cn/api-3484729)。

限制：OKKI 未提供此流程可用的跨客户端原子幂等键，人工或旧脚本在查询与提交的短窗口同时建单，
仍可能形成外部竞态。受管轮询器的锁与意图文件只约束本服务。
长时间积压使关联扫描超过 120 秒且未完成查重时，仍可能进入 `uncertain`。不得盲目重置。

## 结果不确定时的自动核对

仅限原独立轮询器产生的任务。整轮没有认领普通任务，才在现有互斥锁和 legacy 模式下核对一张。首次和后续核对均至少间隔 15 分钟，每张最多 3 次。发起查询前在 `last_error` 保存核对次数、北京时间和原错误，更新 `updated_at`，不增加创建次数。进程中断也消耗本次额度。失败时日志和 `last_error.check_reason` 记录简短原因，按任务状态、次数、原因和本次核对记录条件写入，不延长等待间隔。

先按意图单号读详情，查不到或不匹配立即停止本次核对。匹配后完整扫描订单创建日起更新的有效出库单。超过 500 张时写入 `auto_stopped=true`，不再自动核对，保留待人工核对。500 张按每页 100 张计算，两遍列表共 10 次、详情 500 次、按单号和订单各读两次，共 514 次。单次核对最多 520 次逻辑读取，详情最多 4 路并发，每次读取含重试最多尝试两次，合计最多 1040 次业务接口请求。全部读取共用 120 秒截止时间，超时中止，不为重试续期。核对期间持有共享锁，最慢一轮的小满读取可占锁 120 秒，另加本地文件、数据库查询和事务耗时。该时限不保证数据库阻塞时也能在 120 秒内释放锁。

正常建单和自动核对都允许无关联的手工单。空明细数组或订单 ID 为 null、空串、0 的行不算关联。详情 ID 不符、明细不是数组、订单 ID 缺字段或其他非法值会阻止确认无单。同一张单混有本订单和无关联行时仍拒绝。按单号查到手工单仍算占用。正常建单时如翻页总数变化或 ID 重复，丢弃已读分页，从第一页重新完整列一次，仍不稳定则停止建单。

新意图记录成功同步日志 ID 和订单业务快照摘要。重建使用对应的 `sync-<日志ID>/logs/`，按连续的库存拒绝记录找到最后一次意图。旧任务缺重建标记时先查最新成功同步对应的重建目录。旧普通意图没有同步 ID，只有开始时间严格晚于最新成功同步、且不晚于任务处理时间才可核对。同秒无法区分时留给人工。旧任务没有意图时不改状态、不自动重排。

核对前后读取订单及有效出库列表，按详情逐张判断订单关联，要求只关联一张并按单号复读。核对客户、目标仓库、待出库状态、单号、备注（沿用首尾空白规则）和每行的订单、订单明细 ID、产品、SKU、数量、单价。查不到、读失败、列表变动、多张或内容不一致均保持待核对。核对通过后锁定发票和任务，复查同步代次、状态、认领次数、原始发送记录与本地证据。同一事务写入 `outbound-stock-native` 和 `done`，销量备货一览按已核实的原生占库重新计算。结案时间看 `processed_at`，`reason` 中的 `auto-verified` 记录同步日志 ID、出库 ID、核对序号与意图 SHA-256。

新任务完成有效关联扫描、确认原单号空闲后，创建器通过进程通信通知轮询器。若其后等待库存等步骤超时，轮询器等子进程关闭，再确认同代次没有意图和台账，才转入 `waiting_stock`，15 分钟后重新执行全套查重。重启回收过期 `running` 时发现未决意图或成功台账，先转待核对，避免走普通已有单跳过流程。

发布时同批更新 poller 和 creator，保留原始日志及全部重建目录，沿用现有任务表和事件表权限，无迁移。上线后抽查结案记录、原生占库及销量备货一览。超过次数或查询预算仍未结案的任务由人工核对。

## 运维

```bash
systemctl list-timers ark-okki-outbound-poller.timer
journalctl -u ark-okki-outbound-poller.service -n 80 --no-pager
```

任务表 `reason` 记录 created/existing 与单号，`last_error` 记录错误。
`skipped` 也包括后端识别的未建品非标合并行；此类不进入执行器。
仍为 `uncertain` 的任务人工处理前要核对 OKKI 实际关联和提交意图，不得直接删除意图或 force 重发。
暂停自动执行使用 `systemctl stop ark-okki-outbound-poller.timer`；需要跨重启暂停用 disable --now。
不要停止执行中的 service，以免制造不确定提交。后端总开关只控制入队与对账，不会暂停已经入队的任务。

验证：`node --test deploy/tests/test_okki_outbound.mjs deploy/tests/test_okki_outbound_verify.mjs`，覆盖自动核对、进程中断、人工/部分已有单、查询失败、
响应丢失、意图防重、真实结果验证、分页、并发认领和旧 worker 回写。

## 2026-10-08 提交前业务快照与自动重试显示

受管执行端提交前不再比较完整订单接口 JSON，而按实际出库 payload 的业务字段比较：客户、处理人、币种及汇率、每行订单明细 ID、产品、SKU、数量、单价、单位与产品名称/型号；另保留订单状态及删除标记检查。忽略更新时间、库存等不进入出库请求的动态元数据。数字格式归一化不舍入小数，明细按唯一 ID 比较，保留同 SKU 多行；重复明细 ID、非法数字或无法精确表示的 ID 在提交前拦截。

业务内容发生变化时，本次不写提交意图、不发送出库请求。保留现有有上限退避机制；每次重试重新读取最新订单、核实任务认领次数及方舟最新成功同步日志、重新查关联出库和全局单号。取消、关联同步冻结和非同步状态仍阻止创建。提交后的超时、响应丢失或回读异常继续进入 `uncertain`，禁止自动重发。

变化失败输出 `ARK_OUTBOUND_FAILURE`：仅包含 `order_changed`、至多20个字段路径与前后快照 SHA-256，不输出原始订单快照或字段值。轮询器将其保存在 `last_error.failure`，刷新重试上限时保留该证据；`retry_delay_minutes` 记录本次实际退避 `(attempts+1)×5` 分钟，刷新政策不修改 `updated_at` 或任务次数。

出库列表对执行端已证明尚未提交、未耗尽重试、同步状态允许执行的失败任务显示 `retrying`（等待自动重试），提供 `retry_next_at`、`retry_attempt`，展示和排序共用资格表达式。时间是按数据库北京时间 `updated_at` 计算的最早认领时间，实际执行可能受轮询或其他任务影响。缺少有效执行端策略、次数不匹配、订单冻结或结果不确定时，不承诺自动重试。新代码应通过统一发布入口同时更新后端、前端和出库执行端；本节描述实现，不表示已生产发布。

回归：`node --test deploy/tests/test_okki_outbound_order_guard.mjs deploy/tests/test_okki_outbound.mjs deploy/tests/test_okki_outbound_isolation.mjs deploy/tests/test_okki_outbound_remarks.mjs`；后端 `tests/test_shipping_outbound_queue.py` 与 `tests/test_shipping_table_sorting.py`，前端 `tests/outboundQueueActions.test.mjs`。

## 等待库存恢复

等待任务每15分钟认领一次，按最久未处理优先，不限制等待次数。每轮先实时核对已有出库单，再按 SKU 合并需求量，查询 `/v1/product/inventory-list`，只使用目标仓库 `8193514242746` 的启用库存 `enable_count`。其他仓库库存、实物库存 `real_count` 和订单详情库存字段不作替代；列表不完整、字段异常或查询失败时不提交。库存足够才提交整单，若检查后库存又被占用，明确的库存拒绝会重新等待。

提交意图不删除：明确拒绝时持久记录 `stock_rejected` 与错误，下一次真正提交使用 `.retry-N` 独占意图文件，保留每次拒绝证据。响应丢失或超时仍为 `uncertain`，不得凭库存补足自动解锁。等待期间人工已建单则 `skipped`，不补差额。已有 `uncertain` 历史任务不自动转等待，因为旧日志可能缺少明确拒绝证据。

历史明确库存拒绝任务恢复：在同一轮询锁下重新核对无关联出库单，读取远端人工恢复审计中的明确拒绝证据；把对应最后一次意图标为 `stock_rejected`，把任务改为 `waiting_stock`。保留原始文件备份和恢复审计，生产状态转换须有授权，不能仅按 `code=404` 批量解锁。

## 数据库迁移保护

此服务是 commission_db 任务表 writer，已登记在 platforms.json 的迁移 writer 清单。
迁移控制器支持停止 timer 并排空在途 oneshot，不强杀提交中的服务。普通应用发布还会先保存
本服务原始调度状态并冻结，待应用与出库脚本共同就绪后恢复；数据库迁移模块看到的已暂停
状态不能覆盖发布模块保存的原基线。writer 清单仍须现场核实，不能因代码已支持而跳过核对。

## 2026-09-20 重名单号混单修复

实证：`outbound/push` 即使不传 outbound_invoice_id，同 serial_id 仍可能编辑旧单并追加明细。
创建前的订单关联检查不能代替全局单号检查。已有关联混入其他订单时进入 uncertain，不能当 existing 成功跳过。
创建后按出库 ID、单号、客户、待出库状态以及全部明细的订单/订单行/产品/SKU/数量/单价逐项回读；任何额外行、缺行或差异进入 uncertain，不写成功 ledger，不自动重复提交。
外部人工在查重与提交之间并发使用同一单号仍存在竞态；回读负责发现并隔离，不能声称上游提供了原子新建保护。
验证：`node --test deploy/tests/test_okki_outbound.mjs deploy/tests/test_okki_outbound_isolation.mjs`。

提交意图保存实际 payload；异常恢复发现已有关联单时，有本服务意图的单据须按最后一次提交快照重新核验，错误数量等不能在重试时绕过检查。旧意图缺快照时按当前订单保守核验，人工部分单无意图则继续防重跳过。

## 订单生命周期冻结（161）

poller 仅认领关联发票 sync_status=synced 且 status 不为 cancel_pending/cancelled、没有 linked_sync_id 的任务。后端漏建对账改按 outbound_auto_requested 登记，移除 OKKI_OUTBOUND_RECONCILE_WINDOW_HOURS；不再受24小时窗口限制，也不追建未登记历史订单。普通完整发布现在自动协调暂停poller、迁移161及应用更新、出库脚本更新与恢复，不再要求另跑专项发布；outbound-only 入口不能代替数据库迁移及后端发布。


## 客户门户开发分支1.18的新worker切换门禁

历史上文描述独立Node轮询器；新内部worker启用范围与契约另见客户门户开发文档，不以两种机制混合运行。PORTAL_ENABLED时后台调度建立已有authority barrier的outbound-worker-v1模式，更新后的poller/直接creator读取此持久模式并拒绝旧创建；worker另须PORTAL_OUTBOUND_WORKER_ENABLED、OKKI_OUTBOUND_AUTO_ENABLED和PORTAL_OUTBOUND_WORKER_ACTOR_ID当前员工权限/PI范围。worker默认false、员工默认0。共享数据库锁ark-okki-outbound-poller由新版旧创建器/父poller和后台worker核对或持有，不能由独立.env绕过。

这是开发接入说明，不是生产切换证据。现有统一发布入口尚未完整证明“先排空旧writer、建立模式、更新全部旧二进制、启动单活后端、再验证”的原子阶段，不得把首次30秒tick当切换。旧删除对账/linked-run/其他writer还须迁移；真实进程/供应商回读头合同与全schema也未通过。不能直接启用旧timer或删除mode/原事实作为回退。客户P0建PI不自动创建出库；生产启用仍须覆盖具体环境的发布授权。


## 开发分支1.22持久模式读取

1.18“调度首次建立模式”为历史说明；当前bootstrap在调度/就绪之前同步核对或首建，独立worker/SCHED开关。已有模式后的OFF不恢复旧创建。Node读取完整outbound-worker-%及version，未知/多条/坏记录或数据库错误失败关闭，日志使用安全模式错误。当前本地Node回归是纯函数/假SQL，未执行实际远端poller或供应商；模式目标timer、协议回退和成功凭据共同核验仍为待实施门禁，不能按旧timer基线直接启用。


## 开发分支1.23模式表权限边界

Node不再用元数据COUNT=0判断legacy；直接读取模式表，权限不足或连接错误安全拒绝。模式表确实缺失时，仅同连接唯一精确171_customer_tag_display_value或175_receipt_recovery版本允许兼容；未知/空/多head及版本表不可读均拒绝，不stamp或删除mode恢复旧执行器。2026-10-09门户合并将建表迁移重编号为176（父175），部署只读确认当前生产唯一175且模式表确实缺失，三个reader同步补充精确175边界；176及之后缺表仍拒绝。此前“缺表/未迁移”泛称以这个已核证范围为准。实际本地Node/mysql2/隔离MySQL仅验证reader/gate，没有启动完整poller/creator；版本head是手工fixture值，非历史迁移证明。目标mode决定timer及发布竞争的后续实施与实际结果见docs/handoff.md。


## 开发分支1.24旧timer模式目标

remote不再无条件恢复基线：规范v1保持旧timer禁用/停止，专项旧activate拒绝；仅初始legacy采用原baseline。模式与目标库由专用Node/mysql2连接核验，legacy取共享锁后新读并保持至目标及待释放journal，收到规范释放确认后才记录阶段成功。独立mode-floor不可降级，completed同发布身份的完整重试不覆盖原baseline。失败仅停止旧timer，不杀或声明排空在途service。真实控制子进程/隔离MySQL测试与模拟systemd目标分别是局部证据，未验证目标Node22、业务poller/creator、实际cgroup或供应商；全writer、回退和finalize门禁继续开放。


## 开发分支1.25发布恢复共同凭据

2026-10-09受管全量发布允许接续上一部署器的精确五字段completed回执：仅缺mode/fingerprint的旧格式，必须核验实际legacy模式、永久mode-floor、原timer基线，以及四个已安装文件的组合摘要。预检不改写历史回执；freeze按原规则暂停timer并生成本次规范回执，activate/verify保留现有ModeFence。部分缺字段、新模式、未完成回执或文件/基线不符均拒绝，不能用此入口补造历史成功或恢复旧执行器。

受管publish、migration resume及历史159/160 finalizer现共用outbound回执/候选/实际verify核验。managed timer不再按原running记录无条件start；已知v1目标暂停，初始legacy按经核验baseline。缺receipt或仅installed_paused不能finalize，历史凭据不补造，需受审协调发布。fresh mode floor不能由历史legacy降低。共同guard失败只向受信登记目标请求pause，保留active service/字节/mode/业务事实；SSH/IO/审计/状态不明固定报未确认，不宣称已排空。success摘要含最新绑定outbound，静态后再check。当前本地替身/实际函数体证据不代表生产、真实systemd/cgroup或完整协议回退；I78/I79/I80现场门禁保持，具体终态见docs/handoff.md。


### 本地交易模式的独立出库围栏

切换时独立 worker 的受保护 `.ark-outbound.env` 必须与后端设置同为 `TRANSACTION_MODE=local`。poller 认领前、creator 入口与每次小满请求前均拒绝非 legacy；手工运行也读取受保护文件，进程旧 legacy 不能覆盖文件 local，显式空值/未知值拒绝。本地模式部署不探测交易镜像，freeze 与 activate 排空正在运行的工作后立即持久 disable timer；即使后续安装失败，也不会保留开机启用状态，verify 拒绝 local+active/enabled。

上述围栏只覆盖仓库管理的独立出库 worker。部署本身不自动修改受保护配置，也不代表已完成全部外部同步器、存量任务与期初数据的切换核验；完整切换仍须逐实例检查并保留恢复证据。开发验证仅运行本地模拟进程，未操作云端服务。
