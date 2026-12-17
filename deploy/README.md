# 统一部署入口

## 2026-12-14 客户核对审计导致启动中断

仅适用于发布 `95128f8741ee435ebdd0db50366321d5` 已完成 302 迁移、两地应用停用的原始检查点。在固定修复候选的受管源码目录运行 `deploy\deploy.bat --live-root D:/commission-system --revision <修复提交完整SHA> --no-pull --recover-legacy-audit --prepare-only`。核对原发布及迁移记录、停服状态、静态制品、邮件和出库基线后，去掉 `--prepare-only` 接续。保留原发布编号，两地后端使用修复提交，未变化的前端、路由和独立任务仍绑定原制品。跳过新加坡，不重跑迁移，不回退旧程序。激活开始后如再次中断，按 `startup-recovery-<发布编号>.json`、当前阶段和实际状态重新核验，禁止删除记录或盲目重试。

同次发布的两地应用和静态站已验证后，出库轮询因等待执行锁超时而保持暂停。此时只使用 `--recover-outbound-activation PLAN_JSON` 入口，按下文计划格式绑定应用版本 `f215e4a4`、原发布编号和中断记录摘要。先加 `--prepare-only` 逐项核验。出库和邮件仍使用原 `aaa5fceb` 制品及原启停状态，恢复时不切换应用、静态站或数据库结构。

## 内贸跟进录音上传

录音上传端点 `POST /api/domestic-followup/recordings` 业务上限 200 MiB，代理放宽到 201m 留 multipart 开销。北京 `ark-cloud.conf` 两个主域 server 直接转发本机 `127.0.0.1:8001`，录音写共享 COS；办公室 `.work`（frp 隧道入口）对该端点直接回 413，避免大文件压垮共享隧道（见 runbook Q9）。内网用户经 `lan.leshine.cloud`（Caddy 未设请求体上限）直达办公室 8001。仅精确匹配上传端点，`/recordings/{id}`、`transcript.txt` 等读取接口仍走通用 `/api/` 规则。取得路由变更授权后，用 `deploy.bat --followup-recording-routing-only --prepare-only` 核对北京候选，加 `--include-singapore` 才纳入 `.work`；激活去掉 `--prepare-only`。

## 工厂到货拍照核对

P1 的图片保存在办公室 `CommissionSystem` 的 `FACTORY_INBOUND_STORAGE_ROOT`，默认 `D:/WORKSOURCE/factory-inbound`。为该账号授予私有目录读写权限。功能默认关闭，授权发布后将 `FACTORY_INBOUND_ENABLED=true` 仅配置到办公室实例。迁移由常规发布流程执行。

路由沿用两地办公室通道。取得路由变更授权后，用 `deploy.bat --factory-inbound-routing-only --prepare-only` 核对北京候选，加 `--include-singapore` 才纳入 `.work`，激活去掉 `--prepare-only`。整个 `/api/factory-inbound` 前缀经本机 8002 转发，7 MiB 代理限制为 6 MiB 业务限制预留 multipart 开销。上线验收需覆盖本次公网目标和办公室内网的鉴权上传、识别与原图读取。

2026-11-13 办公室主入口与受限反向隧道已切到北京，原新加坡通道保留。分阶段命令、配置备份和精确回退见[办公室公网入口迁移](office-beijing-ingress.md)。小程序审核/发布及 PDA 安装独立记录，不由服务器发布自动完成。

## 2026-11-13 色块路由探测中断恢复

`deploy.bat --recover-routing-activation PLAN --include-singapore --prepare-only` 只接受已审查的 `c090e6d2` / `2214cf999d394ecf85506c62aad1be20` 发布及两份失败回执的固定 SHA256。schema262 已完成、两地应用已健康；从受管控制候选传 `--live-root` 与控制候选完整 `--revision`，去掉 `--prepare-only` 接续原范围内的路由、种子、五个静态目标、原出库与邮件基线和关联 writer。不会重复 DDL 或应用重启；任何中途失败必须重新审查现场，不能直接重复执行或删回执。原候选业务制品与基线保持绑定，清理仍另行登记待维护。

色块健康探测固定注册服务器地址，同时保留 HTTPS 域名、SNI 和证书校验，不跟随重定向或使用代理，避免多地址 DNS 把新加坡检查发到北京。它验证指定发布目标；公网 DNS 和各访问入口仍需单独验收。

现货选色工具的北京站与新加坡镜像各自使用静态站专项入口。方舟菜单名称随常规方舟发布同步，见 [选色工具部署](color-guide.md)。


## 可用性与发布等待（2026-10-19 实现约定）

- **先准备，后切换**：构建、依赖、远端准备继续在服务运行时完成。办公室每次准备时对每个线上静态目录生成一次完整摘要清单，用于判断制品是否已上线及暂存副本是否可复用。暂存按 revision、目标目录、完整线上内容及目标清单复用，每次复用逐文件核验暂存副本。数据库、协议与健康检查仍实时执行。暂存损坏会阻断发布，线上变化或暂存已被消费则重新准备。
- **安全的静态更新不重启 API**：仅在后端、连接器和 schema 均无变化、旧静态目录已挂载、共享非 HTML 文件未改写且没有新增 HTML 入口时启用。先复制所有新资源，再逐文件原子替换 HTML；旧哈希资源继续保留。共享配置/JS/CSS 等覆盖更新仍走原受管切换。多入口不是一个跨文件原子事务，但所有新资源会先到位，API 和静态根目录持续存在。
- **失败留有恢复依据**：静态切换记录 `office-static-switch.json` 及旧入口备份，普通异常恢复旧 HTML、Git 和回执，保留已向浏览器提供的新资源。回滚失败或进程被终止留下 applying 时，所有 Office prepare/activate 路径拒绝继续。先核对该记录的路径、摘要、Git、线上入口和备份，完成受审恢复并留存证据；当前没有自动接管此中断的入口，不能删日志盲目重跑。
- **冷启动与回滚使用同一就绪判据**：北京沿用办公室的 300 秒重试预算，要求 HTTP/数据库正常且 systemd active；单次探测超时受限。停止命令结果不确定也进入原协议保护的恢复路径。schema 已改变仍禁止自动降级。300 秒是等待预算，不是预定停服时间，也不是零停机保证。
- **应用成功与清理分开记录**：默认应用验收后即结束发布等待，`publish-success.json` 标记清理 deferred，`maintenance-pending.json` 绑定 revision/release_id。两类清理各自成功才关闭对应任务；失败和预览不关闭。未创建任何定时清理任务，需要在维护窗口使用下列入口，或发布时显式添加 `--inline-maintenance`。长期不执行维护会积累制品磁盘占用。

```powershell
# 维护预览；正式执行须另有授权，再去掉 --prepare-only。
deploy\deploy.bat --static-retention-only --live-root D:/commission-system --revision <controller-full-SHA> --no-pull --prepare-only
deploy\deploy.bat --candidate-retention-only --live-root D:/commission-system --revision <controller-full-SHA> --no-pull --prepare-only
```

两入口沿用发布锁、固定干净候选、路径摘要、引用与保留期保护。静态清理默认跳过新加坡，明确授权后加 `--include-singapore` 才覆盖 `leshine.work`。云端发布的静态清理范围限于云端；办公室候选维护要求已有办公室成功发布。`--inline-maintenance` 沿用应用发布选定的范围。应用验收已成功而清理失败时，按维护回执处理。

**优先恢复服务**：既有 `--recover-office-readiness <reviewed-plan.json>` 可加 `--restore-service-only`。它保留固定检查点、schema/协议/静态/服务命令核验，只恢复并验证旧服务；输出 `release_status=pending` 和 `resume_plan`。后续核验现场后，用同一入口传入输出计划，去掉 `--restore-service-only`，接续原 revision/release_id 与发布范围。原发布包含新加坡时，接续命令必须加 `--include-singapore`。该入口仅适用于原发布未执行 DDL 的失败检查点。

新增 `<office|beijing>-service-events-<revision>.json` 记录北京时间的 stop-requested、start-requested、http-ready 及回滚阶段。它们是命令发起/健康确认时间，不能冒充外部探测得到的精确中断时长；结合原 timings 和服务日志复盘。事件记录失败只告警，不阻止恢复。

后端更新仍使用单实例短暂停服切换；双实例预热/切流还需要隔离 Scheduler、启动副作用及办公室直连入口，本次不改应用角色和网络拓扑。设计与测试证据见[可用性优化交付记录](../docs/reports/2026-10-19-deployment-availability-optimization.md)。

## 部署提速与缓存

静态资源保留每轮仅扫描和计算必要文件摘要一次，预览/执行仍各自重新校验，保护清单、路径检查和执行后验证保持生效。办公室静态暂存先验证源树，仍生成独立副本。云端静态准备按主机最多两路并行，同一主机串行；全部成功才进入冻结与切换。上传使用独占临时包并在调用结束后清理；失败会等待已启动准备结束才释放发布锁。

Windows主站/PM的npm依赖使用受管快照缓存：package/lock、实际Node版本/平台/架构/ABI、npm、有效配置及相关环境共同决定键。新候选恢复独立文件，不共享可写node_modules；pnpm、未知安装脚本、链接依赖或特殊Node配置沿用正常安装。归档SHA、路径、链接、数量/大小均验证，完整提取后切换；损坏缓存阻断且不写成功标记。保存可选缓存失败只告警，并清理本次未完成提交。

缓存为`.deploy_state/npm-cache/<component>/<key>.zip`及同名回执，只保留每组件最近3份完整配对缓存；单包512MiB、展开2GiB/10万文件上限。当前仅两个组件，正常完整缓存总上限3GiB。首次冷缓存会增加归档成本，命中才跳过npm ci；配置内容仅参与内存指纹，不写入回执。中断产生的不完整缓存不能自动当作命中，应保留错误证据后核验指定缓存文件。

计时新增`static-prepare-all`及`dependency-cache-restore/store:<component>`。跨主机子阶段互相重叠，不能累加子阶段当作部署总时长。以顶层`elapsed_ms`和对应父阶段为准。方案、基线与本地验收见[部署提速方案](../docs/reports/2026-10-17-deployment-speedup-plan.md)。

## 办公室候选清理与耗时记录

完整发布验收成功后，默认登记待维护任务；独立维护入口或显式 `--inline-maintenance` 才在同一个 `publish.lock` 内清理本部署器新建并登记的 `sources/<SHA>` 和 `office-next-(frontend|frontend-pm|pm-lan)-<时间戳>`。准备、失败、云端专项发布不触发办公室候选清理。首次使用须从含此实现的候选部署器启动；已运行的旧部署器不会随源码更新自动替换自身。

- 候选创建满 7 天才进入检查；源码保留当前、最近两级已安装版本、执行中的控制源码，以及部署控制/恢复计划、运行进程、服务、启用计划任务、安装配置中的引用。静态暂存按目录引用保护，当前 SHA 的废弃“仅准备”副本也可在宽限期后清理。
- 每次最多删除 8 个目录，60 秒为开始下一项前的软预算；已开始的一项完成核验与删除后才停，单个大目录可能超过 60 秒。未处理项留给后续受管维护。无待清理项时跳过 Windows 运行引用枚举。
- 源码须为注册的分离 HEAD、当前版本祖先、无本地改动和未知忽略数据。部署器复制的 `.env*` 只记录路径和 SHA256，改动后保留；不会记录内容。已知依赖目录里的链接只解除链接本身，不跟随目标；其他位置出现链接则保留。
- 无创建回执的旧源码、旧静态副本不自动接管；现存恢复候选继续保留。构建缓存、Python 环境、`office-previous-*`（已有主站保留策略仍负责它）、业务上传和数据库不属于本机制。

回执位于 `.deploy_state/candidate-retention/`：`inventory.json` 为归属与最近成功版本，`current.json` 为当前处理状态，按 run id 归档结果包含已删、跳过、剩余数量。先写删除 intent，再删除并读回目录/Git 注册；删除失败或进程中断后拒绝自动重发。控制记录损坏、引用读取失败时停止清理，应用成功状态保留并单独记录 `candidate_retention_error`。

可通过相同部署入口单独预览或执行清理，不重启服务、不重跑应用发布：

```powershell
deploy\deploy.bat --candidate-retention-only --live-root D:/commission-system --revision <controller-full-SHA> --no-pull --prepare-only
# 核验后去掉 --prepare-only 执行同一受管范围；仍需实际发布成功和干净的固定控制源码。
```

中断恢复先检查 `current.json` 的 intent、路径是否存在及 Git worktree 注册；预览不会覆盖中断回执。完成独立读回、明确未完成/已完成对象后，将原回执保留为事故证据，再以专项入口继续；不能直接删锁或清除回执后盲目重试。

普通准备及完整发布都会写 `.deploy_state/timings/<run-id>.json`，含北京时间开始/结束、单调时钟耗时、每阶段状态和异常类型；不记录命令参数或错误原文。依赖安装、各前端编译、PM 内网站、办公室与各云端资源保留均有独立阶段。父阶段包含子阶段，不可把所有行相加当总时长；应使用顶层 `elapsed_ms`。写计时失败仅告警，不改变部署动作结果。桌面进度协议追加 `elapsed_ms`，原消费者仍可读取。

```powershell
$timing = Get-ChildItem .deploy_state/timings/*.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$record = Get-Content -LiteralPath $timing.FullName -Raw | ConvertFrom-Json
$record | Select-Object revision,prepare_only,status,elapsed_ms
$record.steps | Sort-Object elapsed_ms -Descending | Select-Object key,status,elapsed_ms
```

2026-10-17 的日志证据、重复开销及优化顺序见 [部署耗时检查](../docs/reports/2026-10-17-deployment-mechanism-audit.md)。代码实现与本地测试不代表服务器已安装。

## 2026-12-12 出库激活等待共享锁超时接续

3cec7750（release_id a7cb0f4ba7064f128b36c7e04cdde7d6，办公室+北京，未发新加坡）的迁移300、两地应用、路由和三个北京静态目标都已完成，只在激活出库轮询器时失败：部署器的出库围栏以零等待抢 `ark-okki-outbound-poller` 命名锁，而办公室库存执行围栏（订单同步执行、发货、补查等）同样零等待「释放后立即重取」，部署器在30秒截止前始终碰不到空档。出库仍是 installed_paused，计时器停用，`schema-writers` 停在 upgraded，北京 `shipment-tracking-mcp` 保持停止。

根因修复在部署器控制端 `okki_outbound_remote.py`：部署围栏改为排队等待命名锁最多20秒（MySQL 在持有者释放时按等待顺序交给排队者，持有者下一次零等待重取会失败），整体截止60秒。业务侧的零等待语义、锁名和互斥范围都不变：围栏持锁期间，办公室库存入口照旧得到「忙」并延后，和旧轮询器运行时一样。改动只在控制端，出库工件摘要不变，所以原候选可以原样接续。若将来工件里的围栏语句变了，控制端在建立连接前拒绝执行，不会退回零等待。

`deploy.bat --recover-outbound-activation PLAN_JSON --prepare-only` 现增加这一检查点。计划只含 `revision`、`release_id` 和当前 `publish-current.json` 的 SHA256；检查点固定 `include_singapore=false` 与上述六项已完成目标，不能接受含新加坡的回执，也不能加 `--include-singapore`。从受管控制候选启动，用 `--live-root D:/commission-system --revision <控制候选完整SHA> --no-pull`；去掉 `--prepare-only` 才激活出库、恢复原停止的关联写入服务、按原基线恢复邮件 Worker（原为停止，仍保持停止）与维护任务、关闭迁移记录并写成功回执。不重跑 DDL、不切换应用、不改静态站。失败时计时器保持暂停，回执与 `outbound-activation-recovery-<release_id>.json` 保留，须重新核验现场后再审查，不能直接重试。

## 2026-10-12 办公室启动等待中断接续

`deploy.bat --recover-office-activation PLAN --include-singapore --prepare-only` 仅核验已审查的 c797c45e 候选、schema186、原 release_id b68389384a5e4e8b8f69bf4223f0ee8e、全部停止 writer 和 installed_paused 出库回执。计划固定包含 revision 与 release_id；去掉 prepare-only 接续同次发布及原目标范围，不重跑 DDL、不回退旧代码、不生成新的发布身份。

从包含恢复入口的受管控制候选启动时，使用 `--live-root D:/commission-system --revision <控制候选完整SHA> --no-pull`。业务代码仍为计划内 c797c45e。Office 当前新安装在共享锁内等待最多300秒并核验真实健康；启动失败停止并确认。之后接续北京、路由/静态、原身份出库、邮件及原 writer/维护基线；阶段与回执即时保存，归档原事故记录。既有成功记录或已发生恢复尝试不能冒充首次现场，结果未知先只读核实。

同一入口也只允许接续两种已核实检查点：仅 Office 完成且下一阶段为北京，或两地应用、两项路由及五个静态目标均完成、下一阶段为出库核验。前者重新核验 Office 并跳过启动；后者核对原迁移归档、真实版本/健康、五站当前制品、原出库身份及远端 failed_paused、timer 停止、service 自然排空后，只恢复出库与后台任务。控制候选不得改变原五个出库工件；应用仍固定 c797c45e，不重跑 DDL、种子或站点切换。每次尝试单独归档，失败后的其他阶段不能盲目重试。

出库 verify 先核对现有模式目标及调度状态。新部署器在激活 fence 释放确认后登记 verification_protocol=2；对同一候选/发布身份的该回执，复核字节、数据库指纹、两次模式观测、原始基线和 timer，不再次暂停及等待批次。旧回执仍暂停 timer、最多180秒等待批次自然结束，再在 fence 内核验并升级回执。任何不一致仍暂停调度，保留执行中批次及原始基线；新模式观测永久保存，不能由旧回执降低。

客户邮件 Worker 使用北京独立 systemd 服务并纳入同一候选的准备、发送排空、激活及版本核验。首次 CLI/OAuth 准备和耐久回执恢复见 [邮件 Worker 部署](mail-worker.md)。
客户下单门户已登记北京shop.leshine.cloud发布目标；登记不证明静态站已发布或经营验收已通过。构建、HTTPS与经营门禁见[客户下单门户发布接入](customer-orders.md)，实际服务器状态见[生产准备记录](../docs/requirements/2026-09-30-customer-order-portal/09-production-readiness-2026-10-10.md)。

OpenClaw、MCP、中继及配套同步已于 2026-09-26 统一到北京 `leshine.cloud`；后续新增 Agent 服务同样部署北京。部署归属、迁移入口、回滚和验证见 [Agent 服务部署](agent-cloud-migration.md)。出库发布与 DDL writer 必须使用本次主机调整后的部署器，旧新加坡 unit 已 mask。

## Windows 远程更新界面

操作者电脑可运行 `ArkDeploy.exe`，通过办公室 SSH 由 `deploy.bat` 完成发布，显示逐项自检、固定候选版本与改动文件、真实组件进度、更新后健康检查及错误诊断。默认发布办公室和北京，获得授权后可勾选「同时更新新加坡」。构建与使用见 [桌面更新中心](desktop/README.md)。该入口沿用发布锁、迁移及恢复流程；准备和激活分别出具结果。

桌面进度协议由 `desktop_events.py` 提供，只在带有效桌面 run id 的子进程中输出，普通命令行行为不变。桌面运行证据位于 `.deploy_state/desktop/`；断线恢复使用本轮 run id，不读取旧成功标记推断本轮结果。办公室 SSH 与逐项只读自检已实测；进度协议安装、真实发布和 SSH 断线保活演练尚未完成，首次使用需将本次部署器改动按正常流程集成到服务器。

`deploy.bat` 默认在办公室已安装 NSSM 服务的仓库运行。先在候选 worktree 准备源码、依赖、主站和内网 PM 制品，再发布办公室应用及静态文件、北京后端和已登记的北京静态站。`leshine.work`、`pm.leshine.work` 及新加坡路由仅在明确授权并传入 `--include-singapore` 时纳入。准备和激活使用相同参数，默认日志打印「已跳过新加坡」及所跳过的目标。完整登记见 `platforms.json`。

```powershell
deploy\deploy.bat                           # 跟踪分支的最新提交；办公室和北京
deploy\deploy.bat --no-pull                 # 使用当前已提交、审查的 HEAD
deploy\deploy.bat --cloud-only --no-pull    # 明确只处理云端，不代表办公室已更新
deploy\deploy.bat --cloud-only --no-pull --prepare-only # 准备并校验，暂不切换
deploy\deploy.bat --include-singapore --prepare-only   # 已获授权时，把新加坡纳入候选
deploy\deploy.bat --revision <full-commit-sha> --migration-credentials <protected-file> --prepare-only
```

## 色卡工作台备份保留策略

`deploy\deploy.bat --colorwork-backup-policy --prepare-only` 在北京只读核验候选策略与保留备份；去掉 `--prepare-only` 安装独立的 `ark-colorwork-backup-retention.timer` 并核验首次执行。该专项不发布业务代码、不重启应用，也不修改服务器受 Git 管理的文件。不得与普通发布参数混用。

发布前 D1/R2 完整备份保持原流程。定时任务每小时检查一次（最多5分钟随机延迟，错过的执行会在开机后补跑），保留最近两份及当前成功恢复引用；因此受保护恢复点较老时可能保留超过两份。任务取得既有 `backend.lock`，仅在 `current.json`、`success.json` 都成功且一致、服务健康时清理。发布中跳过，失败或恢复异常时保留全部。保留备份必须通过 SQLite quick_check、R2对象/分片文件存在及大小检查；不把这些检查等同于完整恢复演练。

仅能写 `.deploy_state/colorwork/backups`、`maintenance` 和部署锁文件；不清理运行 `data`、候选代码、迁移资料或前端版本。脚本固定在 `/usr/local/lib/ark-colorwork-backup-retention.py`，不随候选代码切换消失。安装有独立锁，先停timer并确认旧oneshot无在途进程，再更新；失败恢复原策略文件和timer基线。运行回执为 `maintenance/retention-outcome.json`（绑定唯一安装批次、实际脚本SHA和systemd InvocationID），排序/删除审计为 `maintenance/retention-last.json`；跳过执行不会冒用旧删除结果。完成的首次oneshot可能被systemd回收，安装不依赖其仍保留InvocationID属性，日志可按worker回执中的InvocationID查询。暂停与排障见 [运维手册](../docs/runbook.md)。

## COS 公网文件路由

`deploy.bat --storage-routing-only <probes.json> --prepare-only` 准备北京主域和平板 IP 的 Nginx 候选并验证语法。加 `--include-singapore` 同时准备 `leshine.work`、`hair.leshine.work` 和 `video.leshine.work`。去掉 `--prepare-only` 前必须完成应用、schema、历史引用和域配置切换。探针 JSON 为各公开命名空间的真实已迁移文件 URL 相对路径列表，空列表仅允许准备。切换失败按站回滚，完成范围记在 `.deploy_state/storage-routing.json`。该入口只调整公开文件和封闭色块机器网关。

源码发布制品仍不包含uploads或其他业务数据。用户授权的COS历史迁移使用独立清单及SHA256回执；代码发布成功不等于数据迁移和实际手机验收完成。

## OKKI 出库轮询器专项

普通完整发布和 `--cloud-only` 现在都包含北京出库轮询器。脚本及 systemd 配置从本次候选源码取件，与应用绑定同一 revision；不再依赖另跑专项命令。发布成功回执包含出库制品摘要，缺少部署登记、准备失败、更新失败或版本核验不一致均阻断整体成功。

顺序为：准备完整五制品并在无配置staging实际加载三个JS模块 → 保存timer原启用/运行状态、禁用调度并排空service/MainPID → 迁移 → 安装五制品且保持inactive/disabled → 应用/静态站切换 → 激活及核验摘要/调度 → 写整体成功标记。协调activate要求已完成installed_paused；安装回执绑定候选revision/release_id/digest和严格布尔暂停状态。同身份重试保留原基线和已安装阶段；文件替换或回执失败保持暂停及备份。`--prepare-only`不暂停服务、不切换代码；待迁移时新列检查仅prepare/freeze可延期，install必须通过。这里的安装暂停不证明持久mode已建立或新worker接管。

独立维修仍可用 `deploy\deploy.bat --okki-outbound-only --prepare-only` 预检，去掉 `--prepare-only` 仅更新并启用该服务，不做应用发布或迁移。此专项入口显式启用调度，与普通发布保留原状态不同；存在未完成的协调发布时拒绝穿越其暂停边界。

门户候选已实现持久mode选择、旧调度门禁和finalize核验；这些代码与隔离验证不代替实际发布及供应商业务验收。门户开启不默认开启出库执行器、小满推送或自动回款。三个模块的静态import不验证main内动态auth.js/mysql2、真实远端子进程或供应商合同；实际通过范围及尚未验收项见客户门户生产准备记录。

普通发布中途失败，出库可能保持暂停。先检查本机 `.deploy_state/publish-current.json` 的 `outbound` 阶段及北京 `.deploy-state/ark-outbound/release-current.json`，核实应用/schema状态后从同一本地发布目录、同一完整 revision 和发布范围重试；本地持久 `release_id` 与原调度基线会被保留。不同机器、发布范围、revision 或专项发布不能覆盖未完成的恢复记录，即使脚本摘要相同也不能接管；不要删除日志或直接启动旧脚本来绕过恢复。迁移自身失败仍遵循下方数据库恢复规则。

首次启用这个机制时，应从包含本修复的受管候选 `deploy.bat --live-root ... --revision ...` 启动：正在运行的旧部署器不会因为候选里有新代码而自动更换自身。其他不属于本仓库的独立服务仍逐项列为 `unmanaged_services / not_deployed`，不计入本次已更新范围。运行配置与单据防重规则见 [轮询器说明](okki_outbound_poller.md)。

## 目录与版本规则

### 出库检验视频（迁移 152）

发布时先通过统一入口部署后端与 PC 制品，再启用视频上传路由并更新小程序。需要在两站启用时，准备和激活都加 `--include-singapore`。旧小程序默认编辑版本为 0，无法编辑已撤回单据，应使用新版后再启用撤回操作。

```powershell
deploy\deploy.bat --shipping-video-routing-only --prepare-only
deploy\deploy.bat --shipping-video-routing-only
```

该专用入口支持 `--prepare-only` 和 `--include-singapore`。默认仅处理北京，经明确授权后可同时处理新加坡。它增加视频上传精确路径：Nginx 请求上限 101m（含表单开销），应用单视频上限 100 MiB，上传超时 300 秒。视频依旧存于各后端私有存储。使用独立 shipping-video 状态目录和日志，候选检查隔离 Nginx 临时目录，激活前校验配置摘要，失败自动恢复配置。路由准备和激活须按目标环境取得部署授权。

双击或右键「以管理员身份运行」时，发布结束会保留窗口，按任意键关闭；失败时先查看上方 `DEPLOY FAILED` 或 Python 启动错误，再处理具体原因。窗口关闭本身不代表部署成功。入口从 PATH 定位 Git，并优先使用该安装自带的 `usr/bin/ssh.exe`，避免系统 OpenSSH 在非交互 Python 子进程中挂起；无需手动调整 PATH。无人值守调用前设置 `DEPLOY_NO_PAUSE=1`（PowerShell：`$env:DEPLOY_NO_PAUSE='1'`），跳过等待并保留发布程序的退出码。

旧版入口若闪退，可先打开管理员命令提示符，在现有窗口中运行服务器仓库下的 `deploy\deploy.bat`，以保留错误输出。无需先改服务器受 Git 管理的脚本，以免触发下方的干净工作区检查。

- 仓库必须干净；候选源码、构建缓存、依赖、传输包、状态只在 `.deploy_state/`。
- Git 只传缺失对象到北京 `repo.git` 的独立 `deploy/<SHA>` 引用；不会 push origin/main。
- 远程 Python 脚本和 JSON 请求通过 SSH 标准输入传递，命令参数保持短小，避免 Windows SSH 启动链截断长脚本。换机器或更新 Git 后先用 `--prepare-only` 验证连接和制品。
- 默认 fetch 后只接收可快进的新提交；本地已审查提交领先远端时保留本地 HEAD，分叉时停止发布。无需为了部署先推送 main。
- 维护窗口使用 `--revision` 固定审查过的完整 40 位提交 SHA；即使远端有更新也不改变本次候选，拒绝倒退或分叉。`--no-pull` 仅控制是否 fetch。

遇到 `Deployment source is not a fast-forward; reconcile Git first` 时，在实际安装目录只读查看 `git log --left-right --oneline HEAD...@{upstream}`。生产独有的热修复应保留并集成回主线，候选必须同时包含生产 HEAD 和远端 main；不能用强制 reset 覆盖生产分支，`--no-pull` 只会继续使用旧 HEAD，并不能更新到远端新功能。合并前核对生产数据库 revision 和所有分支迁移图，避免两个分支各自新增同一编号造成 multiple heads。

### 发布前核对生产热修

候选准备先核对发布范围内各受管目标的版本。普通发布和激活成功的色块路由、出库、北京选色导航专项都按目标更新 `.deploy_state/source-targets.json`。后续发布跳过某个目标时，保留该目标上次核验的版本。WhatsApp 连接器使用办公室独立成功回执。北京选色导航另核对远端成功回执、静态指针和干净检出。邮件 Worker 的专项入口只处理准备、部署前配置、授权和发信开关，Worker 程序切换由普通发布记录。其他专项路由管理各自的配置段。

- **`Production hotfix check blocked`** 会列出目标、生产提交及候选遗漏或冲突的文件。先对照生产改动，把修复纳入候选再检查。热修已由另一个提交接管时，在候选的 `deploy/hotfix-ledger.json` 登记完整的 `production` 和 `replacement` 提交号，以及可追溯的 `evidence`（审核人、日期和交接记录）。核对会验证接管提交确实保留了原生产改动，并继续检查生产后来增加的改动。可审查的接管提交允许主线随后再修改同一行。Git 无法证明内容被接管时，应先完成并审查集成说明及改动；单有提交号登记不会放行。
- **`Production source unresolved`** 会列出缺证据的目标，暂停在候选写入之前。先找该目标最近的成功记录并核对现场，勿借用其他站点或被跳过发布的版本。北京报 SSH、超时或连接错误时，先恢复只读联通再重试。已经实读到的运行版本以现场为准。

#### 给缺回执的目标补证

经发布负责人核对后，把以下结构写到办公室安装仓库的 `.deploy_state/source-confirmations.json`。填写固定候选的完整提交号、实际范围（`office-and-cloud` 或 `cloud-only`）和是否纳入新加坡。`journal_sha256` 填当时 `publish-current.json` 的 SHA-256 小写值，用 `(Get-FileHash .deploy_state/publish-current.json).Hash.ToLowerInvariant()` 取得。第一次运行无该文件时填 `null`。

```json
{
  "candidate": "<固定候选的完整提交号>",
  "scope": "office-and-cloud",
  "include_singapore": true,
  "journal_sha256": "<当时发布日志的完整 SHA-256>",
  "targets": {
    "colorwork-routing:office": {
      "revision": "<已核对的生产完整提交号>",
      "reviewed_by": "<核对人>",
      "evidence": "<历史成功回执及现场配置比对记录>"
    }
  }
}
```

目标键按未决提示填写，每项都要有核对人和具体证据。目标存在且能核对源码时填 `revision`，静态站还可附 `artifact_sha256`。没有源码回执的静态站，可在本候选部署器的 `deploy` 目录运行以下只读命令。把末尾的主机和目录替换为清单中的值。

```powershell
python -X utf8 -c "import sys, static_sync; print(static_sync.remote(sys.argv[1], {'action': 'active-artifact', 'root': sys.argv[2]})['artifact_sha256'])" 'user@host' '/registered/root'
```

先对照线上文件与能取得的历史制品，审查候选是否保留线上内容和回退制品，再填 `artifact_sha256` 及比对记录。只能核对制品时可省略 `revision`，此时现场字节由工具复核，业务热修是否保留由登记的审核人确认。仅当核实从未部署、旧清单也未登记时才填 `"first_release": true`，附登记和现场检查记录。已经登记的旧站点即使被跳过，也不能算首发。

以同一 `--revision` 和范围运行 `--prepare-only`，核对输出和发布日志里的确认项。准备及随后激活可以复用同候选的已接受确认，静态摘要仍会重新比对。每次接受的证明保存在 `.deploy_state/source-confirmation-history/<release-id>.json`。改候选、改范围或日志在首次使用确认前发生变化时，重新核对后再填。

#### 发布中断后的接续或改发

先保留 `publish-current.json` 和各目标回执。优先从同一个办公室安装目录，固定原完整 `--revision` 和原范围（含 `--cloud-only` 或 `--include-singapore`），带 `--prepare-only` 复核再接续，保留原发布编号。北京检出已在候选、成功回执仍为旧版本时，会用匹配的候选准备回执和干净检出识别这一情形。若同时变更了依赖，先由运维核对数据库和协议是否容许回退。允许回退时，按原准备记录恢复旧版本的检出与依赖，并验证旧版本的服务和成功回执一致，再接续。已迁移且无法回退时，走对应数据库恢复流程。

必须改发时，先核对上次日志的 `completed` 和 `pending_sources`。前者有已核验的完成回执，后者可能只切了一部分，必须重查该组件的实际版本或制品。旧日志没有逐项记录时，对未核验目标补证。若北京只留下未完成检出，先用同候选接续或按既有恢复流程把北京恢复到可核验的版本。出库或数据库处于暂停、迁移或待恢复状态时，先走本文件对应的恢复流程，直至原发布的写入方、调度和数据库状态核清。之后再用新候选、原日志 SHA-256 和逐项目标证据做准备。禁止删除失败记录来继续。

2026-09-22 实例：生产源码 `5ae1f07b` 已执行 `163_okki_presence_days`，远端 `698dd57f` 尚未包含该提交且新增了战报迁移。集成保留生产163，未上线的战报迁移顺延为 `164_battle_posters`、父163；从生产当前数据库仅执行164。修复合入并推送 main 后，可重跑统一入口，候选准备成功再切换。此处记录不代表修复已发布或迁移已执行。

- 本地源码以内容及 Node 版本计算构建指纹；相同输入复用同一制品。扩展包缓存也复用，避免仅因打包时间变化导致全站重建。
- 每个云目标一次计算 SHA-256 清单，变化文件打成一个包传输。未变文件零传输，不按单文件重复建立 SSH。
- 制品全部校验后才切换。首次发布用 Linux `renameat2` 原子地将原 Nginx 根目录换成受管符号链接；Nginx 原配置与别名仍指向相同路径。
- 应用发布成功后自动保留当前版本、最近两份回滚备份与最近 7 天退役版本的 `assets/`；同名不同内容阻断。旧版本首次过渡、未激活候选保护、独立清理与回执见 [主站静态资源保留](static-retention.md)。
- 切换后通过本机 HTTPS、真实域名和证书验证 Nginx 返回的 index.html 摘要；失败恢复旧指针。
- 后端依赖在候选环境中安装；启动失败且 schema 未变化时回退代码/环境。数据库变更后失败保持停止，不能自动将旧代码接回新 schema。

## 数据库

2026-09-17 回款/公告补发：新加坡 `ark-okki-outbound-poller.timer` 已作为 `systemd_timer` writer 纳管。迁移前只停止计时器，等待对应 oneshot 为 inactive 且 MainPID=0（最多120秒），不强杀正在提交小满的任务；排空失败阻断DDL并按原基线恢复计时器。原来未运行的计时器不自动启用。迁移后仅恢复本次暂停的调度；原应用/PM2 writer 检查照常执行。配置中的外部出库轮询器存在时，遗漏此writer会直接阻断。

生产菜单缺失排障先核对实际运行HEAD和静态入口；`publish-current.json` 的 failed 可能沿用此前版本/完成列表（预检在写新journal之前失败），不能据其中 completed 认定新版本已上线。2026-09-17 公告/回款已由固定候选 `dab19815` 完成155/156生产迁移，详见[发布记录](../docs/reports/2026-09-17-receipt-release-fix.md)。该候选补充的新加坡出库 timer 暂停、排空与恢复逻辑现已合入 main；后续生产版本与迁移状态以部署日志和实时核查为准。

办公室与北京共享 `commission_db`，每次发布都读数据库 revision，并检查发布代码的唯一 head 和迁移链。数据库已到目标则跳过 DDL；未知 revision、数据库领先、分叉均阻断。不会复制、覆盖或 downgrade 数据库。

有待执行迁移时，必须核实 `platforms.json` 中所有 writer 的归属。2026-09-07 已按生产连接与进程核实并登记办公室 `CommissionSystem` / `WhatsAppConnector`、北京 `ark-backend`、新加坡 PM2 `shipment-tracking-mcp`；PM2 只控制该进程，不操作整个 PM2 管理器。新增或迁移写入实例后必须重新核实清单，不能沿用旧确认。数据库 revision 每次读取，不使用历史版本号推断是否有 DDL。

2026-09-05 实施时数据库为 137、当次无需 DDL，见 [实施记录](../docs/requirements/2026-09-05-deployment-adjustment-implementation.md)；这属于历史记录，后续发布必须重新读取实际 revision，与候选代码比较。

迁移使用独立 DBA 身份。默认读取办公室运行仓库下 `.deploy_state/credentials/migration.env`，只含 `COMMISSION_DB_USER` 和 `COMMISSION_DB_PASSWORD` 两项；配置一次后双击入口即可复用。`--migration-credentials` 可以显式覆盖路径，显式文件不存在时直接报错，不偷偷换用默认文件。无 pending 时不需要该文件。

该文件由服务器管理员预先配置，NTFS 权限仅授予部署账号、SYSTEM 和 Administrators；目录禁用权限继承，不复制到候选源码、云服务器或开发机。使用独立、限定办公室来源与 `commission_db` 的迁移账号，仅授予 `SELECT/INSERT/UPDATE/DELETE/CREATE/ALTER/DROP/INDEX/REFERENCES`，不授予账号管理或转授权。账号与文件长期留在该服务器供后续部署使用；轮换时更新受限文件，停用部署能力时撤销账号并删除文件。程序不会创建账号，也不会从应用 `.env` 自动提升为 DBA。

库地址和库名沿用已校验运行配置；停机前检查 DBA 权限。凭据只进入受控迁移子进程，禁止替换运行服务 `.env`，禁止把文件提交 Git。缺少凭据、权限不足、迁移链异常或恢复日志未关闭时，仍在停服务和 DDL 之前阻断。

迁移子进程先取得 MySQL 命名锁，再复核准备阶段的迁移链；停服务前持久化原始状态，停后再次核验全部 writer 已停止，才执行一次 Alembic upgrade。两个后端激活成功后恢复其他原本运行的 writer。DDL 前失败按原始状态恢复；DDL 开始后的失败不自动恢复旧程序，需检查 MySQL 实际结构。

展会分析、生图和话术使用后台 daemon 线程，发布前须冻结两台后端的新试戴提交（含办公室直连入口），以线程栈和数据库状态确认排空，再停服务。会话 `done` 不代表话术线程已结束；历史卡死记录单独核实，不批量改状态来伪造排空。

### 仅执行已审查的 137 → 138 迁移

`deploy\deploy.bat --migrate-only PLAN_JSON --migration-credentials PROTECTED_ENV --prepare-only` 先验证，移除 `--prepare-only` 才执行。此入口只支持已审查的新增表脚本及兼容应用版本，不构建前端、不切换应用代码、不写完整发布成功标记。

计划固定 `live_root`、`.deploy_state/sources/<revision>` 下的候选源码、办公室与北京 `application_revisions`、`nssm` 路径，以及完整 `migration_writers` 和核实标记。仅对本次从运行状态停止的 writer 恢复原状态，再检查两个后端数据库健康。PM2 按明确进程名操作，禁止整组 stop/resurrect 或改写 save 清单。`reviewed_unaffected_events` 只记录已审查为无影响的事件，不代表暂停事件。

状态写入 `.deploy_state/migration-138-current.json`。若上次停留在迁移、验证或恢复阶段（含这些阶段失败），普通重跑会保留原记录并阻断，必须先根据原始 writer 基线检查恢复；不能把服务仍停着的新基线误报为成功。

此历史专项入口仍遵守主线 `.deploy_state/schema-writers.json` 恢复保护：无 pending 也检查未完成记录，恢复与健康核验成功后才标记共享日志完成。候选由计划指定，不能与 `--revision`、`--cloud-only` 或 `--no-pull` 混用；不适用于 138 之后的迁移。

### 164 → 167 订单字段紧急修复

办公室应用已使用 `ark_invoices.merchandiser_id`，而共享生产库仍为 `164_battle_posters` 时，订单列表和出库打印会报 MySQL 1054。固定的迁移链是 `166_presale_settlement` → `167_invoice_merchandiser`；166 同时新增发运结算与回款账本表，并调整 `ark_receipts`。不可仅手工增加两列或修改版本号。

专用入口 `deploy.bat --invoice-schema-only PLAN_JSON --prepare-only` 从受管候选执行预检；去掉 `--prepare-only` 才暂停登记的写入实例、运行两步 Alembic、验证订单两列并恢复原本运行的实例。计划固定安装根目录、候选源码与完整提交 SHA、NSSM 路径、两台应用当前提交和完整 `migration_writers` 清单；候选脚本锁定两份迁移文件的摘要，并只接受办公室 `491f5a62`、北京 `8939da1b`。DBA 凭据仍取安装目录受限文件。此入口不发布应用、前端或出库脚本；它使用独立 `migration-167-current.json` 记录并遵守共享 `schema-writers.json` 恢复门禁。任何应用版本变化都要重新审查，不应放宽固定版本检查。

2026-09-24 首次执行 166 时，`ark_receipt_batch_attachments.attachment_id` 继承库默认 `utf8mb4_unicode_ci`，但所引用的 `ark_receipt_attachments.id` 使用 `utf8mb4_0900_ai_ci`，外键建表失败。四张新表已建且为空、版本仍为 164，五个 writer 保持停止，共享日志为 `failed-after-ddl`。修正后的迁移显式指定相同排序规则；从受管候选运行 `deploy.bat --recover-invoice-166 PLAN_JSON --prepare-only` 核对原始日志、实际结构及全部停止状态，去掉 `--prepare-only` 才在共享数据库锁下逐张清理这四张空表，重跑 166→167 并恢复原始 writer 基线。恢复入口保留原始日志和每步清理进度；其他迁移入口继续受共享恢复日志阻断。

办公室 Windows 自带 OpenSSH 在 Python 子进程内发生过建立连接前卡住；已用同机 Git SSH 验证可运行。执行时可仅在当前进程 PATH 中将 `C:/Program Files/Git/usr/bin` 置于系统 OpenSSH 前，保留非交互认证与严格主机密钥校验，不修改系统 PATH。

## 色块路由与 COS 安全封禁共存

COS 公共文件规则会在受管 `ARK STORAGE PUBLIC ROUTING` 块内增加 `location ^~ /api/colorwork/storage/ { return 404; }`，封闭内部机器网关。旧 colorwork 部署器把它误判成 `Conflicting colorwork routing`；不得删除这条封禁或改成代理来绕过。修复后的冲突检查仅识别受管块里的精确 404 规则，实际配置原样保留，其他色块路由仍拒绝。

如果失败发生在 colorwork prepare、日志只到 `Beijing backend: ... prepared`，本轮尚未切换服务或静态目录；以 publish-current 的阶段复核。服务器安装目录仍是旧部署器时，应按下节“候选已含部署器修复”流程，从包含本修复的受管候选 `deploy.bat --live-root ... --revision ...` 启动；只给旧入口换 revision 不会替换已启动的 Python 模块。`frontend: unchanged, build skipped` 表示复用候选构建缓存，不代表候选未包含新前端。

## 状态与恢复

### 候选已含部署器修复，但安装目录仍在运行旧部署器

2026-09-15 的 `520c22ca` 安装目录启动部署 `7efe0cf0` 时，旧进程的预检只算出 152，候选迁移 runner 则正确算出美颜分支 146 + 152。记录为 `failed` / `restored-before-ddl`、writers 与 stopped 均为空；取到新源码不等于当前 Python 进程已加载新部署器。

这种情况可从已审查、固定版本的受管候选启动同一个 `deploy.bat`，显式传 `--live-root`。候选必须位于 `<live>/.deploy_state/sources/<完整 SHA>`，且 SHA 与 `--revision` 一致；支持普通完整发布及其 `--prepare-only`，以及独立 `--static-retention-only` 维护，不用于部分发布或迁移事故恢复。全部部署模块取自候选，服务目录、状态、锁和 DBA 凭据仍使用安装目录。不要先更新正在运行的业务 checkout，也不要删除迁移日志。

```powershell
# 候选提交须已安全传入本机 Git 并准备为受管 worktree。
$releaseRoot = 'D:\commission-system'
$releaseRevision = '<reviewed-full-commit-sha>'
$env:PATH = "$releaseRoot\backend\.venv\Scripts;$env:PATH"
& "$releaseRoot\.deploy_state\sources\$releaseRevision\deploy\deploy.bat" --live-root $releaseRoot --revision $releaseRevision --no-pull --prepare-only
# 准备成功后，同一命令去掉 --prepare-only 才开始生产切换。
```

正常入口的命令不变；修复版本完整部署成功后，安装目录本身也具备新部署器，可继续双击原入口。固定候选分支后续仍需按 Git 授权规则集成到 main，避免与将来的发布来源分叉。

优先读取 `.deploy_state/publish-current.json`：本轮 revision、阶段、已成功目标。`publish-success.json` 仅代表最近一次成功，不表示当前运行成功。跨机器发布不是分布式事务：后面的目标失败时，前面已验证的目标可能已更新，脚本返回非零并保留阶段记录。

`--prepare-only` 成功后当前状态为 `prepared`，代表候选已校验但未切换；完整发布成功才更新 `publish-success.json`。

迁移恢复证据在 `.deploy_state/schema-writers.json`。`stopping`、`running-ddl`、`upgraded`、`failed-after-ddl`、`recovery-required` 等未完成阶段都阻断新一轮发布，即使数据库已到 head、没有 pending 也不能绕过。所有发布目标验证完成后才写 `completed`。检查实际结构、原始 writer 基线及当前应用版本后处理恢复记录，不能直接删除日志重跑。

### 2026-09-14：149 版本编号超长的专项恢复

旧 revision `149_domestic_order_review_columns` 长 33 字符，超过 `alembic_version.version_num` 的 32 字符。已只读确认的现场是版本停在 148，而 149 的三个审核字段与外键都已存在。修正版使用 `149_dom_order_review_columns`（27 字符）；迁移先严格校验已有列类型、可空性及外键，复用兼容对象，只补缺项，不 stamp、不删除字段。

此专项入口只接受原始 `failed-after-ddl`、147→148→旧149 的完整日志，四个 writer 原本均 running 且有完整停止证据。原始日志保存在 `recovery_original` 中；当前清单必须完全一致。当前数据库必须为 148 或修正版149，代码唯一 head 必须为修正版149。其他事故仍阻断，不能把此开关当通用强制发布。

在生产恢复获得授权、服务器已具备本次修复的部署脚本后，使用经审查的完整提交 SHA 固定候选。先执行只准备命令，检查通过后再执行完整恢复：

```powershell
deploy\deploy.bat --recover-migration-149 --revision <reviewed-full-commit-sha> --prepare-only
deploy\deploy.bat --recover-migration-149 --revision <reviewed-full-commit-sha>
```

仍使用原有受限 DBA 凭据，可按需加 `--migration-credentials`。只准备阶段不启停服务、不执行 DDL、不改迁移日志；办公室服务若因原事故仍停止，允许准备。正式恢复重新取得数据库发布锁、核验结构及四个 writer，保持原始运行基线，确认全部停止后由 Alembic 完成迁移版本登记。随后沿正常入口激活办公室/北京后端及静态站，恢复原本运行的附属 writer，全部成功才关闭恢复记录。任何恢复失败保留记录，不自动启动旧代码；后续仍须使用同一固定候选和专项入口核验后重试。

此入口要求完整办公室/云发布，不支持 `--cloud-only`、`--migrate-only` 或未固定 `--revision`。部署脚本自身不会在运行中切换到新版本；如果服务器启动入口仍是旧代码，应在维护窗口核对办公室服务已停止后，将服务器 checkout 快进到经审查的修复提交，再运行新入口。不能从未安装服务的候选 worktree 直接启动完整发布，也不能删除日志以绕过旧入口。

旧 `rollback.bat` 已阻断，不能再消费旧 `dist_backup` 并 SCP 覆盖受管版本。失败激活在 schema 不变时有自动回退。已完成发布的人工回退必须先核对候选旧代码是否认识当前 schema，再按受管后端与静态发布流程执行；不得直接覆盖 `current` 下文件或降级数据库。

## 验证

```powershell
backend\.venv\Scripts\python.exe -m compileall -q deploy
backend\.venv\Scripts\python.exe -m pytest deploy/tests -q
```

从仓库根目录运行；Linux 使用对应虚拟环境的 Python。pytest 同时收集 unittest 类和函数式回归，避免遗漏新增发布流程测试。静态文件语义测试必须在 Linux 临时目录执行（包含原子目录交换和符号链接），不连接生产数据库、不修改站点根目录。Windows 会明确跳过该组；源码准备及数据库阻断测试在 Windows 执行。实际部署完成后，再次运行相同发布命令验证无变化构建/文件传输被跳过。

## 当前边界

### 充值凭证使用共享 COS


#### 上传 500 与预检查临时目录隔离

若充值/图片上传在 Nginx 错误日志出现 `/var/lib/nginx/body/... Permission denied`，先核对运行 worker 的账号及临时目录属主。请求此时尚未到达业务 API，不能据此修改充值申请或余额。

`voucher_routing_remote.py` 与 `colorwork_routing_remote.py` 的语法预检查必须显式指定五种临时路径（client_body/proxy/fastcgi/uwsgi/scgi），以及 pid、error_log、access_log，并通过 `-e stderr` 隔离配置解析前的启动日志；路径仅落各自备份目录内的区域 syntax 子目录。仅指定 `-c` 或 `-p` 不足以隔离编译时的绝对默认路径。root 执行 `nginx -t/-T` 会创建或调整临时目录属主：最小配置省略 user 时可能改成 nobody，使正式 www-data worker 无法写入；即使没有 reload、候选无变化或准备后停止也会影响线上。

生产排障先直接读取配置文件、worker 账号、目录元数据及日志，不把 `nginx -T` 当成无副作用读取。恢复目录权限属于生产操作，先获得授权、记录原属主/模式并核对实际路径和 worker；不递归修改业务目录，不使用 777。用超过缓冲区大小的匿名请求检查传输层时，预期到达后端并返回鉴权失败，不能将其当作真实充值审核成功。


`deploy\deploy.bat --voucher-routing-only --prepare-only` 准备北京的凭证路由并执行独立 Nginx 语法检查。加 `--include-singapore` 才同时准备新加坡。应用路由时移除 `--prepare-only`。此专项使用当前工作目录中的路由脚本及配置，执行前必须完成 diff 审查。

- 充值提交 `/api/domestic/customers/{id}/recharges`、充值凭证读取 `/api/domestic/customer-requests/{id}/voucher` 和调整凭证预上传 `/api/domestic/customers/{id}/adjustment-vouchers` 在新加坡走办公室 `127.0.0.1:8002` 隧道，在北京直接走 `127.0.0.1:8001`。专项覆盖 `ark-cloud.conf` 中两个主域 server，独立平板 IP 配置使用原有的北京直连路由。
- 各入口后端保留原始 URI、表单和用户 Authorization，执行相同的归属/审核权限、文件类型及大小检查。`domestic` 必须已启用并纳管 COS，数据库保存逻辑键，原件存入共享 COS，鉴权后用有容量预算的本机缓存读取。其他内贸 API 不变；此专项不迁移对象、不修改数据库或应用代码。
- 请求体限额 21MiB（后端文件上限20MiB），上传与响应均关闭 Nginx buffering，凭证禁止缓存，充值禁止 upstream 自动重试；读写超时 300 秒。`.cloud` 充值不再依赖办公室隧道；`.work` 保持原有业务入口归属。
- 准备和激活均先验证北京正在运行的 `ark-backend` 服务身份，继承该进程环境，拒绝配置/相关代码晚于服务启动或检查期间重启。以 `ubuntu` 服务账号显式只读查询全部历史凭证键，逐一 COS HEAD 验证大小和 SHA256 元数据，抽样下载三个校验摘要，并检查容量预算下缓存可写；任何失败阻断北京切换。探针不写业务记录或 COS 对象，不证明生产 PUT 权限或满上限上传成功。
- 选定目标都准备成功后开始切换；纳入新加坡时先切新加坡再切北京。激活前及检查后核对配置摘要，漂移则阻断。每台切换前备份至该机 `/etc/nginx/.ark-backups/domestic-voucher/`；全局 `nginx -t` 或 reload 失败且配置仍为本次候选时恢复原文件。如遇外部并发修改，保留备份并拒绝覆盖。按 `.deploy_state/voucher-routing.json` 的 `completed` 核对实际范围。
- 准备验证片段语法、目标文件结构和 COS 就绪；完整运行配置在激活时检查。发布后检查匿名大请求能到后端鉴权，再由用户正常提交验证 pending、审核前余额不变、两入口私有凭证可读；没有凭证的记录保持404。禁止为了探活制造真实充值或审批。
- 历史文件缺失、无校验元数据或未完成 COS 纳管时，先另行处理迁移和验证。修改路由不会自动找回缺失文件。2026-10-10 用户授权后两站已激活，切换时 81 个历史凭证 HEAD、3 次下载 SHA256 校验通过，匿名大请求及转发日志核验通过；审计见[附件路由检查](../docs/reports/2026-10-10-attachment-routing-audit.md)。

- COS 数据归属与 API 执行归属分别核验；不得根据旧文件路径或 COS 已启用就把全部业务 API 切到北京。出货新原件仍先落接收实例再异步转存，后续域迁移需独立验收。
- `pm.leshine.cloud` 尚缺 DNS/TLS，已列为 pending；不得未开通就显示成功。
- hair/video 权威源码仍在本仓库之外；独立 MCP、同步器、中继、OpenClaw、n8n 和终端安装分别列出，不盲目升级 latest。
- 办公室服务器实际远程更新、内网 DNS 和办公室直连北京隧道，需要可用的办公室管理入口才能完成。
- 使用 `--cloud-only --include-singapore` 时，有变化的新加坡前端会列为 deferred，等待对应办公室后端发布。完全一致的页面可核验并接入受管目录。
- `tls_setup.py` 用于已有域名的 ACME 路径与证书路径调整；正式配置切换前先 `nginx -t`，每次备份到服务器受限目录。新发型站配置见 `nginx/hair.leshine.cloud.conf`。

## 库存色块内部模块

北京后端发布同时纳管 colorwork-workbench：浏览器使用方舟 `/api/colorwork/workbench/`，不使用子域名。
完整发布和 `--cloud-only` 默认准备北京 `/api/colorwork/` 路由。加 `--include-singapore` 时，在北京模块通过就绪检查并激活北京路由后，再激活新加坡 `.work` 路由，
使 `.work` 的 SSO、会话、文件全部落北京。办公室 8787 属于 WhatsApp Connector，
不得用它承接色块工作台。两个入口仍使用既有方舟 Bearer 鉴权，工作台使用路径受限 Cookie。
局域网直连办公室不会经过这两条 Nginx 路由，需更新办公室后端代码：Windows 默认使用
`COLORWORK_GATEWAY_ORIGIN=https://leshine.cloud` 代理 SSO 与工作台，Linux 默认使用本地运行服务。
无需为办公室复制工作台密钥或数据；显式空网关表示本地模式，办公室生产环境不得设为空。
`--cloud-only` 不更新办公室后端，因此不能用它验收局域网修复。发布后须通过局域网 HTTP
验证三个入口、刷新、上传与退出，确认 Cookie 仍为局域网模块路径。
新加坡到北京校验 TLS；仅将两个合法 `.work` Origin 转为北京 Origin，其他 Origin 保留给后端拒绝。
26MiB 请求上限覆盖 25MiB JPG 和 8MiB PSD 分片；禁用 upstream 重试与缓存，SSO 请求不写访问日志。

已有健康北京模块时，可用 `deploy\deploy.bat --colorwork-routing-only --prepare-only` 单独准备路由，
正式应用去掉 `--prepare-only`，授权纳入新加坡时两个阶段都加 `--include-singapore`。北京模块未就绪时在改配置前阻断。
准备期只生成候选并检查 Nginx 语法，不 reload；正式切换前复核原配置摘要，失败恢复原文件并重载。
路由备份在各服务器 `/etc/nginx/.ark-backups/colorwork/`，专项激活状态在本地 `.deploy_state/colorwork-routing.json`，准备状态在 `.deploy_state/colorwork-routing-prepare.json`。
每站激活后核验真实域名 readiness；新加坡失败时北京可能已切换，按 `completed` 查看实际完成范围。

`remote_backend.py` 依次调用 `colorwork_release.py` prepare/activate，自动准备固定 Node/pnpm、构建、受限运行配置、
隔离 D1 验证、正式 D1/R2 整体备份与迁移、回环运行服务 `ark-colorwork` 及 readiness 检查。
北京构建使用腾讯 npm 镜像时，单次请求超时设为 15 秒。镜像请求超时或返回 HTTP 504 时，
当前命令改用 npm 官方源重试一次，本轮后续构建命令沿用官方源。发布日志会记录切换，服务器 npm 配置无需修改。
`--prepare-only` 不启动服务、不改正式 D1/R2。同候选复用校验后的制品，同成功候选重跑不重启模块。

仅更新 Wrangler 时，从当前北京工作台成功版本切出候选并提交依赖锁文件。用候选工作区的
`deploy\deploy.bat --colorwork-runtime-only <线上工作台SHA> --revision <候选SHA> --prepare-only` 预检，
移除 `--prepare-only` 激活。候选通过经校验的 Git bundle 传输，隔离构建与验证迁移。激活要求 D1 迁移文件完全一致，
只停止并备份 `ark-colorwork` 的 D1/R2，切换工作台 unit 后等待健康；失败则恢复旧 unit，并保留备份和回执。
主站后端、MySQL、Nginx 和其他站点不进入该流程。后续完整发布的候选也需包含 Wrangler 升级。
Wrangler 4.100.0 启用了本地 R2 对象直读路由。工作台通过锁定的 Miniflare 补丁关闭该路由，文件读取仍由工作台鉴权。

数据位于北京 `.deploy_state/colorwork/data`，**此子目录是业务持久存储，不可清理**。
失败时 `current.json` 和本轮 `backups/<revision>-<attempt>` 必须保留；普通重试会阻断，先按
`colorwork-workbench/README.md` 核验失败现场、备份及 schema。北京原先没有 Node 时由准备阶段下载官方固定版本并校验摘要，
不要求手工全局安装。首次使用的真实 PSD/JPG 素材包需单独导入，不能通过代码发布复制业务数据。
# 共用手机发货质检发布补充（2026-09-15）

入口为方舟同域名 HTTPS `/shipping/scan`，手机登录后返回该页面。摄像头使用浏览器 API，HTTP 普通局域网地址不能代替 HTTPS 验收。

上线依赖：备份并按标准发布流程应用迁移 `153_shipping_station`，更新实际承接请求的后端、前端与小程序刷新接口。迁移不创建账号或授予权限；管理员需给专用登录账号配置 `shipping_station:write`，不要将其作为实际操作人员。候选角色由 `SHIPPING_STATION_ROLE_ID` 指定，当前安装已只读核验为 28（fhqc，发货质检）；异库部署必须核对。空闲/最长会话分别配置 `SHIPPING_STATION_IDLE_MINUTES=15`、`SHIPPING_STATION_MAX_HOURS=8`。

现有 `--shipping-video-routing-only` 专用入口同时纳管 station 会话照片、视频路径：照片请求上限 21m、视频 101m，300 秒上传超时；普通 API 限制和各站后端归属保持原值。仍先 prepare-only 检查，再在取得目标环境发布授权后激活。主站代码发布不会自动执行此专项入口。

真机验收需覆盖 Android Chrome / iPhone Safari：扫码授权与后置摄像头、相册视频、弱网重试、多人交接、PC 撤回后继续编辑；当前已完成本地组件/模拟摄像头识别和隔离数据库验收，未代替真实手机或生产 MySQL 并发验收。
# 办公室内网 HTTPS 专项入口

`deploy.bat --office-lan-https PLAN_JSON --prepare-only` 校验指定办公室安装、健康、证书和 Caddy 配置；移除 `--prepare-only` 才安装独立 `ArkOfficeHttps` NSSM 服务。此入口不发布应用、不运行迁移、不触碰其他服务。

计划包含 `live_root`、`address`、`subnet`、`backend_port`；当前已核验分别为 `D:/commission-system`、`192.168.100.3`、`192.168.100.0/23`、`8001`。入口固定 `lan.leshine.cloud`。证书放运行根目录 `.deploy_state/office-lan-https/certs/fullchain.pem` 和 `privkey.pem`，目录权限仅管理员和 SYSTEM；不得提交或作为代码制品传输。证书应覆盖域名、密钥匹配且有效，最终使用系统 CA 和真实 SNI 校验线上证书及本地 PEM 一致。

使用固定 Caddy 2.11.4 官方 Windows 包及 SHA-512 校验，只绑定指定内网地址 443；防火墙仅允许指定局域网，反向代理本机 8001。保留现有 HTTP 入口。首次安装失败清理本次服务与规则并核验残留，已有服务配置漂移则拒绝覆盖。

### 证书续期与恢复

办公室计划任务 `ArkOfficeHttpsExpiryReminder` 每天北京时间 09:00 检查实际提供给扫码页的证书，首次进入到期前七天时用方舟企业应用向负责人发送一条钉钉工作通知。按证书指纹去重，提前续签后随新证书重新计算。收件人来自受限目录的 `reminder-recipient.txt`，仅允许一个已核实的用户编号。任务从 CommissionSystem 服务登记读取当前 Python 路径，在 backend 工作目录执行 `office_lan_reminder.py`。加 `--check` 可只读验证应用鉴权和日期，不发消息。

查看 `reminder-status.json` 和 `reminder-receipt.json`。accepted 表示钉钉已受理，明确拒绝的请求次日再试。pending 或 unknown 表示发送结果不确定，先查钉钉接收情况，避免重复发送。任务运行失败时查看 Windows 任务计划程序的运行结果。

北京 Certbot 的 `lan.leshine.cloud` 使用 DNS-01 和 `reuse_key = True`。采用到期前钉钉提醒和人工 DNS 验证，不保留 DNS 写入凭据。续签时用现有 Certbot 账户、相同证书名和 `--reuse-key`。若要轮换私钥，另行安排两端密钥更新与发布脚本公钥摘要更新，禁止将私钥写入公开目录。

北京 `ark-office-lan-publish.timer` 每小时运行 `/etc/letsencrypt/ark-office-lan/office_lan_publish.py`，仅将域名、公钥摘要、信任链均匹配的公开证书链原子写入已有的 `/var/www/letsencrypt/.well-known/acme-challenge/office-lan-fullchain.pem`。通过 `systemctl status ark-office-lan-publish.timer` 和 `journalctl -u ark-office-lan-publish.service` 排查。证书剩余不足 14 天时服务返回失败。

办公室计划任务 `ArkOfficeHttpsRenewal` 由 SYSTEM 每天 01:35、07:35、13:35、19:35 执行。工作目录为上述受限的 `office-lan-https`，使用其中的独立 Python 运行环境。手工只读检查用 `renewal-python\python.exe -I -B office_lan_renew.py --check`。来自 HTTP 的证书链按不可信输入处理，限定大小和格式，拒绝重定向，验证本机系统信任链、唯一域名、私钥匹配和有效期。仅在新证书延长有效期时备份并替换，校验 Caddy 配置并重启 ArkOfficeHttps。通过系统信任校验、线上证书对比、`/health` 与 `/shipping/scan` 后更新 `installed.json`。失败自动恢复原文件，必要时重启同一服务。方舟后端不重启。

查看 `renewal-status.json`、任务的 LastTaskResult 和 Windows 应用程序事件日志（来源 ArkOfficeHttpsRenewal，事件 401）。检查失败或余期不足 14 天会写本机告警。紧急暂停先禁用该计划任务，必要时从 `certs/fullchain.previous.pem` 恢复仍有效且匹配私钥的证书，重启独立 HTTPS 服务并核对线上证书。北京暂停同步可用 `systemctl disable --now ark-office-lan-publish.timer`，勿停其他站点共用的 certbot.timer。


## 2026-09-16：151 外键失败后的兼容服务恢复

仅针对数据库仍在 `152_shipping_media_recall`、151只添加 `tag_scope` 及普通索引，关联表和153/154表均不存在、两端应用保持 `ba491dfe` 的已核实现场。使用 `deploy.bat --restore-pre151 PLAN --prepare-only` 验证；去掉 `--prepare-only` 才恢复原本运行的四个 writer。PLAN含 `live_root` 与原 `schema-writers.json` 的 SHA-256 `journal_sha256`。入口在安装目录发布锁及共享数据库锁内重新核实应用、服务归属、schema和原writer基线；不执行DDL，不移动业务文件，不更新应用代码。

已运行的兼容旧服务保持运行，只启动停止的服务。恢复结果写入安装目录 `.deploy_state/restore-152.json`，原失败迁移日志保持不变，普通发布继续阻断。此操作恢复旧版可用性，不代表迁移或新版本发布完成。后续继续迁移需要另行审查原始日志与当前writer状态，禁止删除日志或手工stamp。此入口不能与 `--live-root`、普通发布、HTTPS、其他专项发布参数组合。


### 继续完成 151 → 153 → 154 的恢复发布

`--recover-migration-151` 仅用于 2026-09-16 的外键符号类型不匹配事故：原日志为数据库152、目标154、pending151/153/154，四个原writer均running且有完整停机证据。恢复完整保留 `recovery_original`，重新核对当前数据库结构和迁移链；无stamp/downgrade/清日志操作。

必须固定经审查的完整 `--revision`，执行完整办公室+云发布。先带 `--prepare-only` 验证；去掉该参数才停止writers、执行迁移并切换两端应用和静态站，最终完成健康验证后关闭事故日志。旧安装目录缺少该入口时，可从 `.deploy_state/sources/<revision>/deploy/deploy.bat` 加 `--live-root <安装目录>` 启动候选部署器；服务和状态始终归安装目录。数据库已完成部分revision时重新校验；不完整的未知结构或缺失原始writer证据仍阻断。中途失败不得启动不兼容旧程序。

## 回款固定办公室入口

`deploy/deploy.bat --receipt-routing-only --prepare-only` 预检北京路由，加 `--include-singapore` 才纳入新加坡，去掉 `--prepare-only` 正式应用。两站 `/api/receipts` 及其子路径统一到办公室，保留用户鉴权、关闭缓存和上游重试；北京使用校验证书的 HTTPS 连接新加坡入口。网关 11 MiB 覆盖 multipart 开销，后端仍严格限制每张 10 MiB。先归集并核对历史凭证 SHA256，保留来源备份，切换后再核对新增文件。订单保存 `/api/invoice` 仍在北京运行，北京必须配置 `RECEIPT_STORAGE_PROXY_URL=https://leshine.work` 以识别办公室主存储；办公室该配置留空，负责文件存在性校验。局域网入口须直达办公室。

回款核验私有索引位于 `backend/data/receipt-index`，与凭证一样不作为代码制品覆盖或复制。首次全量核验后后续请求增量刷新，重启保留。办公室该目录仅授予SYSTEM、Administrators、服务维护账户访问；云端文件权限0600。损坏可自动重建，但重建耗时数分钟；部署不得通过清空业务data目录来更新代码。应用与小满时间须保持同步（增量重叠60秒）。

### 158 关联单据同步发布约束

此版本同时修改后端、前端及Singapore的okki_outbound_poller.js。发布关联同步前暂停旧poller，经统一deploy.bat完成158迁移和相关实例更新后才恢复，避免旧执行器绕过ark_invoices.linked_sync_id。若候选入口将poller列为deferred，关联同步功能不得启用，需将Singapore执行器更新纳入本次发布。参见[关联同步说明](../docs/invoice-linked-sync.md)。

换址时可额外指定 `previous_address`，必须匹配已安装地址且处于原子网。入口核验旧配置、归属、防火墙与新网卡，备份后仅重启 ArkOfficeHttps，HTTPS 校验成功才更新 marker；失败恢复原配置，但旧 IP 已移除时无法保证旧地址可访问。


## COS 生产切换入口

`deploy.bat --storage-maintenance PLAN --include-singapore [--prepare-only]` 独立记录北京、新加坡和办公室 LAN 的维护状态。计划包含 attempt、action（freeze/restore）；该切换窗口需要覆盖全部写入入口，恢复时按同一范围移除本轮维护规则。

`deploy.bat --storage-cutover PLAN [--prepare-only]` 分 prepare、stop、configure、register、start 五步，固定实际发布 revision 与维护 attempt。配置和共享引用登记前，两机文件写入服务必须停止；最终回执 SHA 和域/来源矩阵固定证据。register 只由办公室在一个数据库事务中执行；start 要求登记完成记录、运行配置及 Colorwork 配置一致。保留原件、受限环境备份和 R2 未完成分片；不可删除状态日志强行重跑，产生新云文件后不可直接改回本地存储。

`storage_snapshot.py` 只复制文件，默认计算当前原件 SHA 后复用匹配的云回读收据；缺少源目录需显式空源审计。用户明确同意时可指定 `--reuse-asset-receipts`，对大小/mtime 未变的素材复用原回执，不能把该模式称为新一轮完整内容校验。

`--storage-routing-only` 切换公开文件与上传入口，新加坡到北京仍启用 TLS 校验，链深度为3。Nginx reload 后短暂等待新 worker 接管。办公室原件保留，局域网上传先持久化原件与队列，再由后台同步 COS。

内贸客户调整凭证沿用 `domestic` 私有文件存储。发布该功能时按内贸凭证路由流程应用更新后的 `--voucher-routing-only` 路由，将单张预上传入口 `/api/domestic/customers/{id}/adjustment-vouchers` 纳入现有 21 MiB 请求上限。调整提交只传 JSON 和已上传的凭证编号，凭证读取经应用鉴权。

`--finalize-release PLAN --include-singapore` 仅恢复已经完成办公室/北京后端激活与 schema 升级、但后续原范围静态发布失败的已记录发布；重新核对日志、revision、tracked 状态及受管候选，不重复DDL。


### 色块服务与北京后端的启动顺序

色块服务启用 COS 后，`/api/colorwork/workbench/api/health` 会调用北京后端
`127.0.0.1:8001` 的存储桥。部署必须先激活并验证北京后端，再激活色块服务。
色块服务单独失败仍判定整次发布失败，但不能回滚或停止已经验证健康的北京后端。

2026-09-20 的 `d021ece8` 发布在 schema 160 已升级、办公室已激活后，因旧启动顺序
导致色块健康检查持续 503，停在北京激活阶段。此状态不适用普通重跑，也不适用
只接受 schema 159 且两端后端已激活的 `--finalize-release`。恢复必须保留原始
`schema-writers.json`、`publish-current.json` 和色块 `current.json`/备份，核对候选、
实际 schema 与原始 writer 基线，先恢复同版本北京后端，再恢复色块及其余发布步骤；
不得清日志绕过保护或再次执行 DDL。


本次专项恢复入口（仅匹配上述事故）：

```bat
deploy\deploy.bat --recover-colorwork-start-order PLAN_JSON --include-singapore --prepare-only
deploy\deploy.bat --recover-colorwork-start-order PLAN_JSON --include-singapore
```

计划内容为 `{"revision":"d021ece8b5fbe261fe95cb6f48ef87def85fedfc"}`。
恢复脚本核验两端代码、schema160、原始五个writer基线、色块已安装unit和备份；
先恢复北京后端/色块，再恢复外部writer并完成路由、静态发布。
原始证据另存 `start-order-original-<revision>.json`，成功后才关闭恢复状态。
此入口不适用于其他候选或未完成的DDL，不可用于绕过普通发布保护。


## 168 客户标签排序规则事故恢复

`deploy.bat --recover-migration-168 --revision <完整修复SHA> --no-pull --prepare-only` 预检，移除 `--prepare-only` 接续完整发布。旧安装入口不含此参数时，从同一固定候选的 `.deploy_state/sources/<SHA>/deploy/deploy.bat` 加 `--live-root D:/commission-system` 启动。

仅接受2026-09-25原284c399b发布、release_id ed95cba16bf44357bbc6f08a9662011b、167→168失败记录和原五writer基线。原publish日志归档为recovery-168-original-publish.json，schema日志保留recovery_original。验证目标列/外键/索引/排序规则、167空目标表或168完整回填；共享锁内停止writers后正常Alembic升级，不stamp/删表/清日志。168已完成时跳过升级并复验完整性。

仅本次未变化的出库工件在digest一致时沿用原revision/release_id完成被冻结的远端事务，主应用使用修复revision；通用writer恢复仅包含原running四项，timer由原事务恢复其active/enabled基线。准备阶段不激活服务，完成阶段按标准流程校验应用和静态站；任何失败保留证据，不自动启动不兼容旧代码。该入口不允许夹带其他业务变更或与其他专项参数混用。

## 出库检验媒体统一办公室归属

`--shipping-video-routing-only` 同时纳管整个 `/api/shipping-inspection` 与 `/api/mini/shipping-inspection` 模块。北京经验证 TLS 的新加坡 HTTPS 转发到办公室 8002 隧道；新加坡直达该隧道。原用户 Authorization/URI 保留，业务权限在办公室后端照常验证，禁止公开静态媒体和失败自动重试/缓存。具体上传规则先匹配：视频 101m，照片/其他模块请求 21m、300 秒超时，其他业务 API 不变。打印签名、扫描会话、上传、删除和读取均由同一后端处理，避免共享 DB 记录与两台机器私有文件分离。

激活前核实现存媒体的实际存储、办公室后端版本/健康及云端已无独有媒体，再经同一入口 prepare-only、正式激活。本入口不迁移文件或修改数据库。候选渲染替换既有受管 shipping 块，发现未知块外 shipping 路由即拒绝；激活前检查配置摘要，失败恢复原配置，备份保留在各机 `/etc/nginx/.ark-backups/shipping-video/`。

办公室已有独立的 exact `/api/mini/shipping-inspection/photos` 规则保留原文：21m、办公室 8002、120 秒超时。渲染器只允许该完整固定内容且仅出现一次；其他内容、重复规则或云端同类规则仍阻断。上述 300 秒、禁缓存/重试保证仅适用于本次受管规则。


2026-10-14 候选增加三类业务读取例外（本记录不代表生产已激活）：北京 exact `/api/shipping-inspection/outbound-records` 列表，以及严格正则 `/api/shipping-inspection/outbound-records/[^/]+/(print-data|word)$` 的打印/Word 端点，直达本机 8001。这三个 URL 当前只有 GET 处理器，不读取私有媒体或扫码会话；打印/Word 沿用共享数据库的打印状态行锁、小满负责人读取及惰性 token 刷新提交，不能称为严格无数据库写入。URI、查询参数和 Bearer 保留，权限仍由北京应用验证，响应不缓存、失败不自动重试；后续增加同 URL 写处理器时必须重审归属。同步、删除、验货资料、上传和媒体仍由办公室处理。上线前核对两端运行配置的 JWT、共享数据库、当前/旧版 QR_SIGN_SECRET、小满 API base/client 凭据、相关代码和 qrcode/python-docx 运行依赖，并用同一登录身份验证权限、打印限制与办公室扫码验签；配置指纹与现有 token 的 GET 成功不冒充 OAuth 换新验证。应用后端查询优化与专项路由需分别交付，普通应用发布不会自动应用此路由。沿用本专项入口，在取得生产路由变更授权后执行 `--shipping-video-routing-only --prepare-only`（含隔离 `nginx -t`），审阅候选再激活，不能手工改 live Nginx。


## 出库镜像同步专项

`deploy\deploy.bat --okki-sync-only PLAN_JSON --prepare-only` 准备北京三文件固定候选；正式激活须用户授权后使用同计划去掉 `--prepare-only`。既有 cron 和主应用保持现有配置，入口有独立发布锁、原版漂移核验及回滚备份。详见 [出库镜像更新说明](okki-sync.md)。

## 开发分支1.25发布恢复共同凭据

受管publish、migration resume及历史159/160 finalizer现共用outbound回执/候选/实际verify核验。managed timer不再按原running记录无条件start；已知v1目标暂停，初始legacy按经核验baseline。缺receipt或仅installed_paused不能finalize，历史凭据不补造，需受审协调发布。fresh mode floor不能由历史legacy降低。共同guard失败只向受信登记目标请求pause，保留active service/字节/mode/业务事实；SSH/IO/审计/状态不明固定报未确认，不宣称已排空。success摘要含最新绑定outbound，静态后再check。当前本地替身/实际函数体证据不代表生产、真实systemd/cgroup或完整协议回退；I78/I79/I80现场门禁保持，具体终态见docs/handoff.md。

销售研究专用 Agent 的停用准备、凭据及验收见 [北京销售 Agent](sales-agent-cloud.md)。

## 客户聊天的 TeamoRouter 新加坡出口

`customer_ai_chat` 通过独立的 Anthropic Provider 访问 `https://leshine.work/_ark/teamrouter/v1/messages`。新加坡 Nginx 校验请求携带的聊天 Key，只将 POST 发往 `https://api.teamorouter.com/v1/messages`，验证上游证书并实时传送 SSE。模型和 Provider 在方舟 AI 接入管理中配置。

路由专项通过 `deploy/deploy.bat --teamrouter-chat-route prepare` 准备。准备进程从环境变量 `ARK_TEAMROUTER_CHAT_VERIFIER` 接收 Nginx secure_link 所需的校验值。算法取固定 ASCII 前缀 `ark-teamrouter-chat-v1|` 与聊天 Key 的拼接字节，计算 MD5，再使用 URL-safe Base64 编码并去除尾部填充。运维时在持有加密 Provider 的受信环境中计算，只传校验值。更换上游 Key 时需同步更新路由校验值。

同一工作目录运行 `deploy/deploy.bat --teamrouter-chat-route activate` 激活已准备的候选。验收依次覆盖生产后端的普通与流式生成、保存后预设以及主站独立测试会话。恢复时先将预设绑定回切换前验证可用的供应商和模型，再执行 `deploy/deploy.bat --teamrouter-chat-route rollback`。本地恢复回执在 `.deploy_state/teamrouter-chat-route.json`，服务器原始配置备份在 `/etc/nginx/.ark-backups/teamrouter-chat/`。

## WhatsApp业务号API路由

`deploy/deploy.bat --whatsapp-routing-only --prepare-only` 准备北京路由并检查 Nginx 语法，加 `--include-singapore` 才纳入新加坡。获得生产切换授权后移除 `--prepare-only` 激活，保留所选范围。

办公室持有唯一业务号connector，北京回环8787属于色块服务。云端 `/api/whatsapp(?:/|$)` 经验证TLS的新加坡入口透传原URI和Authorization至办公室后端，涵盖关联、状态、同步和AI助手；独立 `/api/whatsapp-translation` 不受影响。关闭重试、缓存及访问日志，不复制凭据、不启动第二个connector、不迁移数据库。沿用受管路由摘要防漂移、备份及失败恢复；服务器备份在 `/etc/nginx/.ark-backups/whatsapp/`，本地状态在 `.deploy_state/whatsapp-routing.json`。激活前核验办公室后端和connector健康；真实扫码和历史同步另需业务验收证据。

诊断及候选准备状态见[关联修复记录](../docs/reports/2026-10-14-whatsapp-bind-error.md)。准备成功不代表生产流量已切换。



### Office cold-start readiness recovery

Office preflight, unchanged-code verification, activation and rollback all wait up to 300 seconds for HTTP/database readiness and all affected NSSM services. A slow cold import must not be mistaken for a failed rollback.

For an inspected no-DDL failure that has restored the previous clean checkout/static files/service command but held CommissionSystem stopped, use the pinned candidate controller's `deploy.bat --live-root <installed-root> --revision <controller-SHA> --recover-office-readiness <reviewed-plan.json> [--prepare-only]`. The plan binds `previous`, failed `revision`, `release_id`, `schema`, SHA256 of `publish-current.json`, exact NSSM `service` Application/AppDirectory/AppParameters, and the inspected `service_state` (SERVICE_STOPPED or SERVICE_RUNNING). It verifies static manifests, both schema heads, legacy database protocol/fingerprint, and exact service state under managed locks. It starts only a confirmed stopped Office service inside the rollback fence; an already running service is only checked and is never restarted or stopped on a failed health probe. It records a separate recovery receipt, then resumes the original failed revision and release ID through the full normal publisher. Frozen outbound/mail baselines are retained. A second invocation is rejected; inspect the persisted outcome before further recovery. After the original release completes, deploy the current main revision normally.


Windows journal replacement retries only transient WinError 5/32/33 on the same atomic rename for a bounded 2.25 seconds; it never replays a deployment phase. A persistent denial preserves the previous JSON and candidate `.next` for inspection. Readiness recovery also accepts inspected failed checkpoints with exactly `office` or `office, beijing-backend` completed, only when the installed candidate and running-service receipt match. It re-runs the normal publisher under the original release binding rather than skipping unverified phases. Recovery receipts include the inspected journal hash so a new reviewed checkpoint never overwrites earlier evidence.


## 项目雷达 Stream 侧车（一期候选，未部署）

`deploy/project-radar-bot/` 是北京单活的轻量 Stream 转发服务，仅把单聊文本转发到本机 `POST /api/project-radar/inbound/dingtalk`，业务与 AI 均在方舟后端执行。依赖锁定在侧车自己的 `requirements.txt`，不污染后端环境；`environment.example` 只列变量名，实际凭据放 `/etc/leshine/project-radar-bot.env`，不得写入仓库或复制 `.env`。

- 服务登记：`platforms.json` 的 `project-radar-bot`；unit 模板：`deploy/systemd/project-radar-bot.service`。
- 后端先完成 `257_project_radar` 迁移，配置独立入站 token、详情签名密钥和雷达机器人 `app_key/app_secret/robotCode`，并给用户同步钉钉 ID、分配 `project_radar:write`。
- 调度默认 `PROJECT_RADAR_ENABLED=false`。只有真实 Stream 回执、异步卡片、每日扫描/早报和失败告警验收后才开启；开启前分别实测办公室/北京到 GitHub API 与 X 嵌入接口的直连或代理。
- 普通应用发布会携带侧车源码和 unit 模板，但目前没有自动安装或启用该常驻服务的授权与发布步骤；不得把登记视为已部署。安装、单活切换、真实消息验收与回滚仍需单独候选发布确认。

## 项目雷达新加坡网站抓取

方舟后端设置 `PROJECT_RADAR_SINGAPORE_SSH_HOST=radar-singapore` 后，网站读取遇到本地 DNS、连接或传输故障，或 HTTP 403、408、5xx 时，会经新加坡补抓一次。留空时使用现有主线路。该通道接受公开 HTTPS 网页和追踪页的 URL 与 ETag，逐跳校验并固定公网地址，保留站点证书校验、5 MiB 正文上限和最多 5 次跳转。

1. 将固定候选的 `backend/app/project_radar/singapore_worker.py` 安装到新加坡 `/opt/ark-project-radar/singapore_worker.py`。文件和父目录由 root 持有。为读取建立专用非 root SSH 账号，例如 `ark-radar-fetch`，在其 `authorized_keys` 为每个方舟后端专用公钥配置以下固定命令。[OpenSSH 密钥限制](https://man.openbsd.org/sshd#AUTHORIZED_KEYS_FILE_FORMAT)

   ```text
   restrict,command="/usr/bin/python3 -I /opt/ark-project-radar/singapore_worker.py" ssh-ed25519 <backend-public-key>
   ```

2. 在办公室 NSSM 和北京 systemd **实际运行身份**的 SSH 配置中建立 `radar-singapore` 别名，指定新加坡主机、专用账号、独立的 `IdentityFile` 与经核验的 `UserKnownHostsFile`。从该身份用下面的固定命令检查返回的状态、正文和最终网址。检查私网目标会失败，并核验专用密钥只能启动固定抓取命令。

   ```powershell
   '{"url":"https://getcleanly.vercel.app/","etag":null}' | ssh -T -S none -o BatchMode=yes -o StrictHostKeyChecking=yes radar-singapore /usr/bin/false
   ```

3. 将两端后端的 `PROJECT_RADAR_SINGAPORE_SSH_HOST` 设置为该别名，随受管后端发布生效。验收从项目雷达详情重新分析直连失败的网站，确认日志显示新加坡补抓且详情写回。恢复原抓取路径时清空该设置，按受管入口重新加载配置。

## 仅办公室 WhatsApp 连接器专项发布

联系人元数据、同步恢复、WhatsApp 版本号跟随与连接器磁盘上限的专项修复可用此窄入口（白名单含 `src/store.js`、`src/server.js`、`.env.example`，不含依赖与迁移）。生产 `.env` 的 `WHATSAPP_MAX_DISK_BYTES` 不随代码更新，调整上限须在发布时另行修改并经授权。从已导入并核验的 `.deploy_state/sources/<候选完整SHA>/deploy/deploy.bat` 执行：

```powershell
deploy.bat --whatsapp-connector-only <线上基线完整SHA> --live-root D:/commission-system --revision <候选完整SHA> --no-pull --prepare-only
# 同一候选通过后去掉 --prepare-only；必须已有本次办公室连接器发布授权。
```

白名单逐个列出经审查的连接器源文件、测试、文档和入口支持。其他业务文件、依赖和迁移变更会阻断。共用发布锁，拒绝未结束全量发布/迁移/连接器回执。源代码必须干净、固定且从线上基线快进；schema必须无pending，原连接器须健康且开启启动恢复。现有rollback_guard仅支持legacy，因此切换前再次核实该协议模式；不满足则不停止任何服务。

只停止/启动WhatsAppConnector，停止后以SQLite一致备份保存加密状态并收紧备份目录ACL；不导出密钥。复用依赖准备、Git快进及失败回滚，启动和回滚均验鉴权loopback健康。专用回执 `.deploy_state/whatsapp-connector-release.json`，保留全量office-success回执和其静态回滚引用。失败/中断必须先核查，不删除日志盲重跑；SQLite备份是恢复依据，不自动覆盖已接收的新消息。生产结果另核对后端消费及本人页面。
