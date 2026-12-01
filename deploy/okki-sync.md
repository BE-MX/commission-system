# 出库镜像专项更新

源码在 `services/okki-sync/`。初始版本取自北京实际运行文件，不复制 `auth.js`、`db.js`、`.env`、凭据或业务文件。既有每分钟 cron 保留，主应用不参与这次专项更新。

`deploy/platforms.json` 登记 `ark-okki-outbound-mirror`。运行目录是 `/root/.openclaw/workspace/okki-sync`，准备与备份目录仅限其 `.deploy-state/ark-sync/<artifact SHA>/`。`okki-index` 不调度出库；现有 `daily-sync.sh` 不调用出库。旧的 `resync-outbound-by-order.js` 引用未导出的函数，不能将其当作已验证的手动修复入口。

## 固定候选与准备

计划文件只包含 `expected_live` 和 `candidate`，两者键固定为 `inspection-contract.mjs`、`outbound-store.mjs`、`sync-outbound.js`。值为 SHA-256；线上尚不存在的 helper 在 `expected_live` 中为 `null`。计划放本工作树 `.deploy_state/`，必须根据实际核验的线上摘要和本地候选生成，不能用旧摘要绕过漂移检查。

```powershell
deploy\deploy.bat --okki-sync-only .deploy_state\okki-sync-plan.json --prepare-only
```

准备检查线上基线、制品摘要及 Node 语法，只写受限准备目录。两个阶段均使用独立远端发布锁，正式激活另取既有 `/tmp/okki-outbound.lock`，等待 cron 排空并拒绝仍在运行的手动出库同步。各级目录及文件拒绝符号链接。候选或线上原版变化须重新核验和准备。

## 正式激活

用户明确授权此生产变更后，使用同一个计划执行：

```powershell
deploy\deploy.bat --okki-sync-only .deploy_state\okki-sync-plan.json
```

不能混用主应用发布参数。保留旧文件受限备份，helpers 先替换、入口最后替换；只有运行文件摘要全部匹配才记 `verified`。替换失败恢复已改文件并移除本轮新增 helper；journal 为 `activating` 时必须先核验，不自动重试。发布完成后重复执行核验实际运行摘要，不重写已验证状态。

后检需核对实际入口/helper 摘要、下一轮 cron 结果、关键单据明细 ID 和照片分组。手动命令也必须遵守既有出库锁，不能在专项激活期间另外启动。

## 同步合同

- 按单据内 `outbound_record_id` 更新明细，保留本地 `id`；只插入新增项、删除确实消失的项。
- 列表和完整详情必须属于同一单据与同一版本；详情失败不推进镜像表头。旧版本不能覆盖新版本。
- 表头、明细、照片身份收敛、补验状态与审计在同一 MySQL 事务内。使用既有 event → inspection 锁顺序；跨库表须全为 InnoDB。
- 照片从人工核验远端身份收敛至本地身份；verified 保留远端身份，让主应用按原始镜像匹配后清除 overlay（主应用须包含 b245f534），保留业务快照、补验状态与打印授权；真实产品/数量变更则保留照片历史，撤回已提交检验并要求新证据。
- 不修复无法证明对应关系的历史照片，不改原上传审计，不把机器同步冒充人工操作。

## 预售出库关联证明上线顺序

- 用标准发布入口先发布仅含兼容性新增表迁移 `259_outbound_link_proof` 的阶段候选，保持旧报价、提交和出库代码。现有 `--migrate-only` 固定用于其他历史迁移。核对北京镜像账号对 `ARK_INSPECTION_DB_NAME.ark_outbound_link_proofs` 有查询、插入、更新和删除权限；其小满 API 地址与应用 ID 要和承接预售的服务一致。
- 用本文的镜像专项入口发布写入器，再在镜像运行环境启用 `OUTBOUND_LINK_PROOFS=1`。运行既有出库互斥锁下的 `node sync-outbound.js range YYYY-MM-DD YYYY-MM-DD`，分段覆盖最早仍可发货的小满预售订单创建日至今的更新范围。已存在完整镜像但无证明的出库单也会重读；在后续日常增量中补齐刚发生的更新。
- 切换应用前，按有效出库列表的 ID、更新时间、状态与总量核对同租户证明覆盖，验证最早在用预售订单和 Stephanie 原单可完成双轮核验，未匹配的单据不超过实时补查预算。仅有表、cron 成功或镜像表头数相符均不足以启用。候选应用启用后，缺证超过预算会暂缓报价、提交或发送。
- 回退时先切回兼容旧应用，再停证明写入。保留衍生证明表可缩短再次上线时间。

验证命令：`node --test services/okki-sync/outbound-store.test.mjs`；`python -m pytest deploy/tests/test_okki_sync_release.py`。部署测试只用临时目录和模拟进程。生产 SQL 只读规划不能证明实际并发锁行为，正式激活后仍需运行验证。

## 客户归属与档案调度候选

客户任务由北京的 `/etc/cron.d/ark-agent-sync` 调度。候选配置见 [客户任务调度](okki-customer-sync.cron)，用于替换原有客户档案增量、凌晨档案全量和整点归属三条配置。两份脚本及归属模块在 `services/okki-sync/`。上文的出库专项发布入口只接收出库文件，客户候选需要独立的受管发布授权和入口。

| 北京时间 | 任务 | 写入范围 |
|---|---|---|
| 每 3 分钟 | `sync-owner-daily.js reconcile` | 更新 `customer_info.owner_user_ids`。同时发现名称变更时标记档案待补，由档案任务更新名称。镜像缺行时插入 ID、名称、国家、负责人，档案待补标记沿用默认值。 |
| 每 30 分钟 | `sync-customer-info.js incremental` | 客户基础资料、详情和联系人。额外轮转补齐待完善的私海档案，每轮最多 50 条。 |
| 每小时第 1 分钟 | `sync-owner-daily.js audit` | 只读比较私海列表和本地镜像，记录差异。与归属写入共用锁，留出整点归属任务启动时间。 |
| 04:00 | `sync-customer-info.js all` | 全量更新档案基础字段，再处理非私海的待补详情。与半小时任务共用档案锁。 |

归属对账校验私海分页总数、每页条数及公司 ID 唯一性，按 `company_id` 比较数字 JSON 归属。只回查差异、缺行和疑似移出私海的客户，列表和详情归属成员一致后才补齐或转移。疑似移出须由同一客户详情明确返回公海状态和空负责人列表，才把镜像写成 `[]`。详情 404 保留原有归属并在该条镜像归属未变化时延后一小时再查，缓存保存在现有日志目录的 `owner-not-found.json`。写入时核对读到的镜像原值，遇到其他同步先写入则下轮重新核对。

正式切换需要核对线上脚本和计划文件摘要，排空旧客户归属与档案任务，协调安装两份脚本、归属模块和使用 LF 换行的调度配置。保留原脚本和原客户调度供回退。部署后用真实运行账号检查一次归属执行、一次只读核验和一次档案增量，读回实际归属及档案写入结果。

隔离验证命令为 `node --test services/okki-sync/customer-owner-reconcile.test.mjs services/okki-sync/customer-profile-sync.test.mjs`。
