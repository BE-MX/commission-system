# Isolated MySQL portal checks

## 自动回款的当前回归范围（I81 仍 OPEN）

下文 v1.72、v1.59 等保留当时的验收记录。a39f8d05 的六个旧定时任务反例不能整体视为已解决。以下测试把显式操作、定时转换和实际发送分开核验。

- 显式内核 `generation_service.generate` 仍要求当前回款写权限和实际订单的回款范围。停用、清空角色、撤掉写权限时返回 403，只有全部发票查看权限而没有该订单回款范围时返回 404。拒绝前不取外部证据。该内核不是线上回款登记路由。
- 定时任务把已预占的首款转为一张本地待发送回款。b64ee774 和后续发送人授权变更允许有权负责人在明确失败后重试接手。测试调用真实 `deliver` 和 `retry`，验证无资格时不产生发送声明或 POST，负责人接手后只发送一次、保留原登记人并追加接手审计。自动回款发送人还可通过发票范围或有效代办授权，仍须具有回款写权限。供应商响应由本地替身提供。
- 空登记人必须在读取手续费前拒绝，保留原意向和原因，不能创建匿名回款。文件核验期间应释放订单锁。这两条保留为独立安全断言。使用真实非空登记人约束，按案例清理意向、恢复人员权限，运行未过滤的定时队列。
- 5b146451 和 [预售资金规则](../../../docs/requirements/2026-10-09-presale-funding-rules.md) 允许预售资金池先于当前商品收款。用旧小满路线的真实建单服务创建零运费主单，模拟订单同步成功，再通过定时生成、手工登记和整笔回款核对正净额、预占和重放。客户费用与实际银行扣费分开。当前明细金额与已登记金额的差额可以为负，未生效付款不计入可用资金。零净额仍须拒绝。此处不证明真实小满接受新建超额回款，也不覆盖本地交易路线、全部写入入口或 I81 整体授权决策。

## v1.72 Finite broad audit and read-only terminal checks

fresh591/session69862 实际terminal exit0：2 passed、22 warnings、31.89s。两种只读价格能力各6组有限浏览器场景，商业API拦截0；这两项规格不能相加称12项测试或64T全部通过。

实际方舟API配置只读权限后，使用实际main/OTP/独占MySQL和已构建客户站，验证当前目录/价格、正常下单入口隐藏、三宽浏览提示及手工quote POST403。新增模拟key-only恢复参考：实际GET404响应结束、恢复按钮返回及两帧观察后，原参考仍保存、没有恢复POST或重试按钮；这不是已提交请求丢ACK实验。同公司历史请求通过真实domain服务在取证基线之前创建，来自另一有效采购成员；当前只读成员实际打开列表和详情，价格API/DOM按当前权限遮罩，动作为空。十个财务/订单模型全列取证不变。

本轮扩展七个测试/夹具/取证辅助文件；产品Vue、API、模型、角色、CSS/动效和已有构建不变，没有重复构建或将历史Node130结果冒称本轮执行。589实际2failed/22warnings/32.85s，原因是新driver的Request details标题匹配重复；明确level2后590实际2passed/22warnings/31.83s，但590在终态门槛补强前。591才是补强后的两项终态证据。独立定向源码复核不代跑认证日志。

广覆盖592/session8572实际terminal exit1：收集2503项，完成316项，293 passed, 12 failed, 0 errors, 11 skipped, 0 xfailed, 0 xpassed，946 warnings、534.95s，尚余2187项。采用有限maxfail12；原规格保留，因停止门槛本次未执行旧自动回款生成规格，不用历史失败冒充本轮结果。原始stdout/stderr只在父进程内存计bytes后丢弃，保留退出码、白名单结构摘要和失败sourceframe。启动器前两次exit4尚未收集/建DB，安全只读诊断确认缺少backend模块路径，修订后才开始上述实际运行，不能计为业务规格。广覆盖失败明细见安全JSON D:/commission-system/tmp/portal-v172-wide-result.json；没有启用full-chain专用历史回放或缺失Node mysql2的mode runtime，不等同完整迁移或2503项全绿。

上述12项为三类验收代码问题：9项在跨案例共享固定密钥的IP发码桶发生429；1项联系人选择器遇同名员工歧义；2项锁序观测器误把MySQL超时设置读取当作业务SQL。联系人593隔离单跑实际1pass/9warnings/31.21s；594同名员工反例实际1fail/3warnings/29.11s，安全driverframe29:76。同名修订按真实settings GET中员工id求候选顺序，仍通过真实UI选项点击并核对保存的精确actorID。595额度对照初稿IP撞夹具初始login导致2fail/1pass/23.63s，纠正测试IP后596实际2pass/1fail/23.63s：只有第二独立案例首次发码429形成干净RED，不能把595初稿错误称产品缺陷。

每trade只生成一次随机OTP密钥，不删除限流桶，不在登录或second_company再次换密钥，保留同案例共享IP额度、邮箱间隔和验证码绑定。锁序观测仅有限放行精确两条超时SQL，并要求顺序/SET参数；任意其他首SQL即中断，仍要求唯一首业务SQL是AuthorityBarrier FOR UPDATE。597/session75512修订后实际terminal exit0：22 passed、29 warnings、45.98s；包含2只读应用浏览器、1联系人router-only浏览器、6锁序参数、1身份重绑、8两成员拒绝事务、1邮箱HTTP及3真实额度/冷却规格。两个独立案例各30挑战/第31次429、桶count30/无邮件事件；同账户即时重发仍429。22项不是广覆盖2503全部重跑；未执行的2187项及广覆盖中未选入这22项的通过项未在夹具修订后重跑，不累计22+293。独立风险差异源码复核无新增具体P1/P2，不认证运行或整体完成。

完整历史迁移126、全部writer/旧自动ReceiptIntent执行身份与接入、真实库存/价格/供应商/SMTP/存储、完整双端64T、生产发布与恢复门禁仍OPEN。执行身份政策尚未得到人类答复，不默认created_by或接旧worker。P0仅本地PI与ReceiptIntent草稿，无供应商推送、预占或出库。以下章节按各历史时点阅读，不累计历次测试数量。

## v1.71 Actual read-only capability browser

fresh587/session83971实际terminal exit0：11 passed、133 warnings、141.93s；4项实际应用浏览器、2项实际main API回归、2项仅挂载router的能力HTTP回归及3项诊断。两个新增只读参数各4组、开通8组、原交易18组有限浏览器场景，不能相加称34项测试或64T全部通过。

Two parameter variants configure current access through actual Ark API, then use actual main/OTP/MySQL and built client. Hidden price is omitted in catalog/detail API and DOM; manual quote POST with real Origin/CSRF is forbidden. Six financial/order models are compared across all columns. Eleven selected specs comprise four app browser, two main API, two router-only capability HTTP and three diagnostic. Browser scenario groups are not individual test counts. New variants do not exercise pending marker or historical Requests.

最终页首微调后的有限复验：主线程查看587实际320图后，将仅浏览状态标题/说明改为Your collection及浏览说明；browsingOnly明确排除pending和receipt，不覆盖旧回执或未知提交页首。最终build34模块/561ms实际exit0，fresh588/session88178实际terminal exit0：2 passed、22 warnings、31.86s，两个只读价格参数各三宽新增h1阳性及原API/DOM/财务断言通过。587的11项是页首微调前联合回归；其余9项未在标题微调后重跑，不能合计13项或称最终全11重跑。独立只读复核确认新computed与该证据拆分，不代跑认证日志。

## v1.70 Restored catalog and independent old-session denial

fresh585/session54143已实际terminal exit0：7 passed、131 warnings、135.91s；2项浏览器、2项实际API回归与3项诊断。新开通浏览器8组、原交易18组有限场景，业务API拦截均0；不相加称26项测试或全部64T通过。

The test-only login-code broker accepts only the actual activated onboarding account bound to the original consumed invitation, current scoped access, verified active account and active member. The original commerce fixture and browser remain unchanged. Two activate/login OTP reads, a consumed invitation and consumed login challenge, two same-member sessions (one revoked, one current), and separate expired/valid quotes are verified. Real cooldown is respected. Seven specs cover two browser, two API and three diagnostic tests; eight/eighteen browser scenario groups are not independent test counts.

## v1.69 Actual new access and catalog authorization

test_mysql_application_onboarding.py starts without a target PortalAccess. Canonical identity, current primary assignment and standard SKU are isolated prerequisites; actual UI creates the access/grant, enables and invites. The other_scope_admin fixture parameter grants the foreign employee the action permission only for this case, preserving original commerce roles. Actual catalog removal/restoration revokes the session and expires the quote; all pre-existing access/grant/catalog rows and six financial/order models are compared across all columns. Mailbox reading is narrowly bound to the actual target and never sends mail. Run583 selected all seven specs across onboarding, original customer browser and application trade: 7 passed, 132 warnings, 77.31s. Browser reports contain separate six/eighteen scenario groups, no business route interceptions. Run582 failed only the new quote driver lacking Origin; Origin was added without changing the server checks. Full migrations, upstream contracts and production gates remain open.

## v1.68 Actual invitation mailbox and verified foreign-account counterexample

Run581 completed the current browser core and both actual-application API regressions: 3passed/3deselected、101既有warnings/62.98s. owned_invitation_mailbox.py is a test-only read helper, restricted to the fixture access/admin/new email, member binding/auth versions, validity and encrypted event AAD/token digest. Credentials are not in reports or raw-output logs. No SMTP or external service is called.

The fixture adds one active foreign-company account for the forwarded-link counterexample; its email is private stdin and does not replace the existing foreign-login case. Real rejected activate challenge has no linked account/invitation/auth-code event/session, and its account/member all columns stay unchanged. Three preactivation invitation graph snapshots, one consumed target activation/session and current account-disable are asserted alongside every prior mapping/financial/PDF invariant. Three diagnostics remain deselected; the same owned runtime arguments and two-file selection apply. Full migration/external/production gates remain open.

## v1.67 Actual mapping revisions and data-loaded isolation

Run578 completed the selected browser core plus both test_mysql_application_trade.py regressions: 3passed/3deselected、87既有warnings/60.11s. The same owned runtime options apply; select both files with -k "current_customer_bundle_actual_application_trade_and_receipt_recovery or actual_application". No production/shared database is used.

Both isolated salesperson roles additionally get portal_access:read for their actual customer page; no read_all/admin privilege is added. Private stdin seeds supply the other access public ID and actual CatalogItem display fields. Real Chinese mapping UI publishes v1/v2; original mapping v1 all columns, original five-model financial graph and complete historical PDF text/page counts remain invariant. Foreign list/catalog negatives require actual successful responses, own positive data and visible own buttons first. Three diagnostics are deselected, not counted as this run. Full production/external/historical-migration coverage remains open.

## v1.66 Two current built UIs, one actual application

The existing customer application browser core now also requires frontend/dist/index.html and drives the real Chinese employee proposal, approval and audit pages. Test-only static routing selects the employee bundle for /login and /portal; all /api paths still enter actual main. The same explicit Node/Playwright/Chrome and newly owned MySQL arguments apply. Original secret-input/output guards, OTP isolation, lifecycle cleanup and business/PDF assertions remain. Run574 actually passed the selected core (1 passed, 3 deselected, 45 warnings in 46.85s). Dialog widths and bounded role flows are not all admin UI, keyboard, external-service or production coverage. Detailed commands, failed driver attempts and remaining gates are recorded in docs/handoff.md.

## v1.63 Bounded actual application browser evidence

test_mysql_customer_application_browser.py executes the current customer bundle against actual app.main with an owned loopback MySQL, actual OTP/customer cookies and employee JWT. Pass explicit --portal-browser-node, --portal-browser-module and --portal-browser-chromium paths. The controlled committed-ACK response fault is followed by refresh GET-only receipt recovery. Full PDF text/page counts and the original five-model financial graph are compared. Arbitrary runner output is never persisted; fixed safe summaries and schema-controlled reports retain diagnostics. Actual run results and scoped limitations are recorded in docs/handoff.md.

## v1.59 显式生成内核与旧worker分开

本轮继续完整开发目标。新增generation_service.generate(db, invoice_id, actor)显式主体内核：当前receipt:write/实际Invoice财务范围，永久屏障和原PI谱系；冻结Intent、Invoice/行、Allocation、参与回款/日志/批次/附件的全列有限关联，释放业务锁后取余额、费用及文件证据；两份远端ID/金额核一致，最终当前授权/同一原绑定、排除本Intent占用后保留其他回款与原手续费算法，回款/Intent/凭证/日志同事务。converted只当前授权后核原关联回放，不重取证或建第二单，不新增ready条件遮住合法历史。

只改新内核及_make_row纯本地构造；旧new_row保留原费用计算，旧generate_ready与scheduler没有接入新内核。执行主体政策（原创建人/最近同步员工/服务账号）已向用户询问，答案尚未收到；不能为跑绿默认取created_by。I81自动Intent/全writer门禁继续OPEN，旧worker反例仍未关闭。P0仍仅本地PI+ReceiptIntent草稿，不自动转换/外发/预占/出库；无新API/表/权限/前端/生产操作。

独立金融审查发现新内核未最终重验预售首付款净额的P1，已在实际fee计算后、建行前补净额>0且<=当前product_amount；部分首款、商品净额上限合法阳性和stock末笔余费分别验证。运行、夹具错误和局部证据限制只按docs/handoff.md终态，不将旧worker六RED或旧历史数量改称本内核GREEN。

562/session45459 actualexit0 118passed/196warnings/206.98s：54显式内核+64原手工创建同批；旧worker六RED未被选入或替换，不称全面通过。123金融SQLite为另批actualpass/26warnings/20.17s，不累计为全T64。独立源码复核确认预售guard修订及当前差异无新增具体P1/P2，未代跑或认证562/生产；新增Receipt/Log只核主要字段，有限15既有行逐列白名单不称新增行全字段或全DB验证。

557/session86119 actualexit1 1failed+5errors/35.05s；558/session25067 actualexit1 6failed/22warnings/34.03s；559/session64084 actualexit1 1failed45passed/26warnings/91.10s；560/session42125 actualexit1 2failed52deselected/18warnings/28.95s；561/session44783 actualexit1 2failed52deselected/18warnings/28.94s。主体问题仍pending，本轮first blocker不等于goal blocked，无auto-review拒绝。

金融/session88553 actualexit0 123passed26warnings20.17s。562/session45459 actualexit0 118passed/196warnings/206.98s（54core+64原manualcreate），日志portal-authority-562.log；旧worker六例未入GREEN范围。所有runtime/日志是独占loopback MySQL8.0.46、薄上游列与显式request_key/auto_key唯一键、真实当前角色/生成算法；main/ASGI只用于fixture/管理员改权限，core本身不是JWT端点。provider/file伪服务/实际本地文件、有限15、事件ACK非完整schema/供应商/崩溃。当前scope末笔commit事件只覆盖final caller commit，不覆盖capture/token提交。


## 当前后台出库诊断验收（v1.57）

新test_mysql_outbound_worker_diagnostics.py共13规格；555改产品前6实际反例均失败，556原test_mysql_outbound_worker.py54+诊断13同批实际67passed/94.10s。覆盖logger/stdout两通道×实际POST超时、回读失败、真实20阻断任务跨页后项；补原FACT commit错误503/单次发送恢复、builder坏handler409/零写快照、pure unit双通道独立失败/SystemExit传播。六处诊断保护只捕获普通Exception，不改变金融/权限/发送。

直接实际worker和调度器，非worker HTTP/ASGI API；真实当前角色、真实MySQL/产品builder/POST parser/实际扫描，HTTP/remote/serial证据合成及上游薄schema。pure unit硬中断不作为完整worker进程清理，事件ACK不作为真正崩溃，整个worker/allwriter/自动Intent/真实schema/供应商/生产仍OPEN。精确运行/清理以docs/handoff.md为准。

## 当前恢复/proof与版本围栏验收（v1.56）

test_mysql_confirmation_recovery.py当前35项（原26+5proof/ORM+4受控HTTP版本围栏），与test_mysql_outbound_reconciliation_boundaries.py33项同批554实际68passed/419warnings/178.07s。proof独立读取全部AuditEvent列，覆盖最终commit前后ACK、重复核对不增、GET无DML、期间追加/元数据变化、ORM不可变与删除保护。快照不独立重算全部摘要内容，不等于全AuditEvent/所有writer。

围栏用threading.Event明确控制首次capture前/claim前；安全核对先提交新版本后释放原confirm，旧请求409且有限21商业图/原journal/proof不变、零新增START/POST。只证明START前两个窗口；事件ACK不等于真实进程崩溃。553两个共享旧状态断言修为准确confirm_uncertain，并加强二次核对仍阻断/noPOST，不计产品反例。薄上游schema、合成provider/token、真实金融和actual ASGI范围保持，后端产品本版未改。Node/Chrome和文档检查分别记录handoff，不累计历史测试或称全64通过。

## 实施增量：实际出库确认对抗验收（v1.54）

test_mysql_shipment_confirmation.py 定义51项：4当前权限撤销/新增授权、1完整金融成功与原载荷、8锁外取证期间变更、3 token 期间变更、5实际发送后撤权/归属/资金/lease/token 变更、8远端分类及有限鉴权重试、2诊断失败后的事实重试、4事实改名/删除保护、3实际 token helper 坏期限、6 START/SEND/FINISH 精确 commit 前后 ACK、2第二次强制 token 期间撤权/资金变更、2实际财务范围、3无新增 ready 的历史状态阳性。

反例与阳性必须区分：544旧 JWT 是实际业务失败；545为薄 ArkUserExternalBinding 外键类型夹具问题，未进入业务；546两个诊断异常为实际失败，不可变两对照当时已通过。547两个删除被既有守卫拒绝，只是错误消息断言不匹配，不计产品失败。当前代码和最终运行结果以 docs/handoff.md 为准；不可变持久原值和 OverflowError 属审查修订，不虚构旧实现 RED。

使用 actual main/ASGI/JWT/admin/autoflush=False/隔离独占 MySQL8.0.46 和真实金融/纯候选算法；新增员工映射表为无FK薄表，与完整生产 schema 不等价。provider、token、相关单 helper 均有明确替身；坏期限用真实 ensure_access_token/fetch_token 及合成 HTTP、内存 cache，非真实持久凭证证明。失败核有限21商业图和独立提交基线，原 FACT 另读准确 AuditEvent 命名空间；不称全DB、Core/raw SQL 或全部 writer 证明。

COMMIT事件故障的3/5/8检查点必须观测实际同 Session；不是物理断电/进程崩溃。原事实恢复、全字段成功商业白名单、worker/all writer、真实多页字段合同/生产和64条整体验收继续开放；本批无UI/表变更，不重复无关浏览器构建。47金融 SQLite 单测为旧 helper/纯金融回归，不能认证本次服务鉴权。

## v1.53 outbound reconciliation scope

reconcile-outbound uses current shipment:write and actual Invoice financial scope; manual remote_id additionally current shipment:admin. Unlocked immutable GET evidence, final full graph/current authorization, original financial readback/status and one final transaction. No supplier POST/new ready guard. Outbound/Settlement versions manual +2 / known +1, no stable-key replay. Invalid participating Receipt under proven shipped_unfunded returns balance=null with fixed balance_error; never fake zero. Three scoped files define 82+16+33 cases; original retry and financial/Chrome checks separate. Exact executed terminals and all limits only docs/handoff.md. Full workers/provider/schema/production remain open.

This opt-in Windows suite starts and owns a new MySQL 8.0 process. It does not
accept a database URL or connect to an existing database. Run it in its own pytest
invocation from `backend`, with no `backend/.env`:

```powershell
python -B -m pytest tests/portal_mysql/test_mysql_followup_recovery.py --confcutdir=tests/portal_mysql -p no:cacheprovider -q -s --tb=short -x --portal-mysqld="D:/path/mysql/bin/mysqld.exe" --portal-mysql-workspace="D:/path/new-disposable-run"
```

The workspace parent must exist, but the selected workspace MUST NOT exist.
Always use a new run directory after a failure: MySQL DDL cannot be rolled back.
Do not use a production datadir. The suite never stamps, downgrades, drops an
existing database, installs a service, or modifies a Windows firewall rule.

Without both arguments the opt-in MySQL checks skip. Collection/default skips install no
connection interception; ordinary SQLite tests remain unaffected. Explicit runs
install scoped SQLAlchemy/PyMySQL guards accepting only the newly allocated local
port, generated credentials and test database. These are removed on teardown.

## Runtime and isolation

Use the official MySQL noinstall Windows ZIP and verify its published checksum
and executable signature before supplying it. The executed local runtime was
MySQL 8.0.46, whose official ZIP MD5 was `003f527d5df61b663ff191038cd676bd`;
Windows reported a valid Oracle executable signature. Sources:
[official download](https://dev.mysql.com/downloads/mysql/8.0.html) and
[noinstall guide](https://dev.mysql.com/doc/refman/8.0/en/windows-install-archive.html).
This is test infrastructure, not a production-version recommendation.

The launcher uses `--no-defaults`, a fresh datadir, a hidden owned process,
`127.0.0.1`, an ephemeral port and disabled MySQLX. Initialization runs without a
listener; an init file sets a random root password before normal connections.
The file is removed after readiness. Before creating the test database the suite
attests `@@datadir`, `@@port`, `@@bind_address`, and server version. It never reads
production credentials. Both engines and the owned server are closed at teardown;
fallback termination targets only the process it started.

`runtime.json` records version, server UUID, port and datadir, without credentials.
Server logs and data remain within the run directory for diagnosis. Once the owned
process is confirmed stopped, remove unneeded test data only within that exact
directory. Preserve relevant runtime/log evidence. The reusable runtime itself
can be retained for subsequent checks.

## Evidence covered

The original five foundation cases passed on MySQL 8.0.46 / InnoDB / REPEATABLE READ:

1. Execute the actual 172 and 173 migration `upgrade()` operations. Compare portal
   column names/nullability, FK columns/targets/delete rules, CHECK names and
   UNIQUE column sets against registered models; preserve an existing invoice
   number and initialize its document version to 1; verify barrier seed version.
2. A competing transaction actually waits for the authority barrier, then sees
   the first transaction's committed account status/version.
3. The same wait followed by rollback preserves the previous account status/version.
4. A duplicate command insert waits for the first transaction's commit, gets
   MySQL 1062, and rolls back its earlier Account mutation; exactly one receipt remains.
5. If the first transaction rolls back, the waiting insert commits its receipt and
   Account mutation; exactly one receipt remains.

Waiting is established by the second connection's ID in
`performance_schema.data_lock_waits`, not inferred from elapsed time. Independent
pooled connections are used without a Python serialization lock.

## Scope still unproven

The migration fixture creates only the five upstream FK anchor tables with their
relevant ID types plus an existing invoice number. The historical migration 054
defines `ark_users.id` as unsigned; the generic ORM type alone is insufficient to
recreate that schema. This fixture intentionally does not run all Ark historical
migrations, Alembic version-table transitions, production schema drift or data-volume
upgrades. It does not compare every type/index/default or CHECK expression.

The barrier cases start a new transaction before acquiring the barrier; they do
not prove recovery from a previously established stale InnoDB consistent-read
snapshot. They test the real barrier helper and database current-read ordering,
not actual concurrent customer submission, employee revocation or approval services.
The duplicate-key cases test database enforcement and rollback, not API receipt
replay. The service cases below extend these foundation checks. Full migration-chain verification,
remaining service races, deployment configuration and trial business inputs remain separate gates.


## Actual service concurrency

The full suite passed 13 cases in 22.48 seconds on a fresh owned MySQL 8.0.46
instance (run-007). The eight new service cases also passed independently in
22.22 seconds (run-006). They use actual portal auth, submission, proposal,
customer acceptance, approval, invoice creation and employee-disable services.
Employee roles and permissions are read from seeded database rows, without
mocking employee principals or customer binding checks.

- Duplicate submit: first transaction commits or rolls back; the waiting service
  respectively replays the committed request or creates it, with one request/event.
- Customer account disable versus submit: either disable commits first and the
  request fails with 401, or submission commits first and remains after disable;
  the session is revoked and subsequent writes fail.
- Duplicate approval: commit or rollback first, then exactly one PI/item/
  conversion/publication/approval receipt/notification survives. Portal PIs no
  longer create a receipt-intent draft at approval; collection reuses the
  existing Ark receipt entries. The amount
  is 128 USD (27 x 3 plus 45 shipping and 2 packaging).
- Real employee disable versus approval: disable first rejects approval with 403
  and creates no invoice/conversion; approval first commits one PI before disable.
  A replay after disable also fails current authorization.

Every case observes the competing connection in performance_schema lock waits,
using independent sessions without a Python serialization lock. The upstream
employee endpoint owns its commit; the test acquires its actual shared authority
barrier before starting the competing approval when arranging revoke-first.

`mysql_service_fixture.py` adds synthetic upstream columns/tables based on model
types. It does not recreate all upstream constraints, defaults or historical
migrations. Portal tables retain the actual 172/173 migration constraints.
Inventory observations, external customer flags/grade, invoice numbering and a
terminal source-SKU helper are fixtures; pricing rows and source-SKU reads use
local SQL. No production inventory, SMTP, HTTP authentication or employee JWT is
validated here. Previously established stale RR snapshots, other state races and
the complete historical migration chain remain separate verification work.


## Real employee JWT and Chinese UI

`test_mysql_browser.py` additionally requires all three explicit browser options
and an existing `frontend/dist` build. Without those options it skips even when
the MySQL-only checks are enabled. Append to the command above:

```powershell
--portal-browser-node="C:/path/node.exe" --portal-browser-module="C:/path/node_modules/playwright" --portal-browser-chromium="C:/Program Files/Google/Chrome/Application/chrome.exe" --basetemp="C:/path/new-test-output"
```

Use a new test output path: pytest owns basetemp and may clear it. The test seeds
an accepted request through actual services, serves the built Chinese frontend
and actual auth/admin routers on an owned loopback HTTP listener, and overrides
only `get_db`. Real password login, bcrypt, JWT signing/verification and live RBAC
run against the isolated MySQL database. Test passwords and the random signing
key are not production credentials; credentials go to Node through stdin.

The browser signs in through the Chinese form, approves via the actual UI,
checks 1440/390/320 dialog layout, replays approval, denies an unrelated sales
user's list/detail access, rejects a tampered JWT, and disables the employee
through the actual authenticated admin endpoint. The original signed JWT then
fails reading and approval replay. Closing detail and refreshing the current
page clears the list and displays a permission message. Independent API contexts
for other logins preserve the page's own refresh cookie. No API interception or
synthetic employee principal is installed. Python checks the unique PI aggregate,
128 USD amount, login audit and refresh-token row.

This does not prove automatic removal of already-open detail, refresh-token
identity isolation, production TLS/cookie configuration, or the complete customer
and employee lifecycle in one browser scenario. Upstream schema and inventory
fixture limitations above still apply. Normal exits close Node/Chrome and Uvicorn;
a hard Python subprocess timeout does not guarantee Chromium descendant cleanup.
The test-only static/API app is not imported by the production application.


最终组合run-011：14 passed（28.09秒，13项jose依赖弃用警告），独立定向审查无新增P1/P2。普通默认14 skipped。


## Historical SQL + Alembic replay (currently blocked at revision 126)

This is separate from the successful portal delta/service suite. Select only
`tests/portal_mysql/test_mysql_full_chain.py` and add `--portal-full-chain` plus
the explicit mysqld/new workspace arguments. Collection rejects mixing this
option with other test files before any database starts. Without that option the
historical replay skips; the ordinary full collection now has 15 opt-in cases.

The test requires an empty owned database, executes the actual CREATE TABLE DDL
from `database/auth_init.sql` (7 tables) and `database/dingtalk_init.sql` (2 tables),
then invokes the unmodified Alembic env via `command.upgrade(..., 'head')`.
It does not seed accounts, stamp revisions, bypass cutover checks, or patch old
migrations. The owned instance has no app/worker writers, so the existing 123
maintenance prerequisite is explicitly set for this test and restored afterward.

Observed on MySQL 8.0.46:

- run-012, before adding the historical SQL initializers: stopped at 020 because
  ark_users did not exist; committed revision 019.
- run-013, after the real initializer DDL: committed through 122 and stopped at
  the required 123 maintenance flag.
- run-014, with the owned maintenance prerequisite: committed through
  125_invoice_integration; revision 126 rejected the missing bound
  customer_cutover_contract. Result: 1 failed in 44.96 seconds, not a pass.

`chain-result.json` retains `complete:false`, committed revision and table names
without credentials. This proves neither all historical migrations nor a
production-data upgrade. Revision 126 is a guarded customer data cutover with
bound evidence, not a normal schema-only step. Continue only with a legitimate
isolated baseline and suitable cutover test evidence; do not forge approval files
or skip the guard. Portal 172/173 delta and service results remain valid within
their separately documented synthetic-upstream scope.

### Image and contact service regression (2026-10-03)

`test_mysql_images.py` passed 7 cases on owned run-018 (21.98s). It exercises real authorization and separate MySQL connections committing asset permission/fingerprint, catalog grant, and account changes during unlocked image IO. Admin previews recheck permission/fingerprint. Assets use typed upstream fixture tables and local generated raster files; cloud storage is not covered. Supply a new writable `--basetemp` explicitly on Windows: run-017 failed setup at the default OS temp ACL before assertions.

`test_mysql_contact.py` passed 3 cases on run-019 (21.00s). Real customer-session ASGI HTTP and real assignment/user rows reject old contact projection after assignment change, employee disable, or approved-contact withdrawal. Contact-only configuration preserves commercial policy_version. Full transfer/re-enable/re-login and employee settings browser save remain separate gates.
`test_mysql_contact_browser.py` is opt-in with the same three `--portal-browser-*` paths as the employee browser suite and a new writable `--basetemp`. Run-021 passed in 25.92s: real admin UI login, employee selection, approved profile save/readback, withdrawal/readback, three screen widths, unchanged commercial version and valid quote, two database audit events. No API interception. This does not cover full customer reassignment/re-enable/new login or production deployment.
Full contact transfer is now covered by `test_real_mysql_full_contact_transfer_and_new_login`: real upstream assignment rows, reviewed fingerprint, portal handoff/suspension, explicit re-enable, old-session rejection, HTTP bootstrap/OTP verify/new Cookie, and only the new approved contact. OTP clock advances 61s and the code is read from the isolated encrypted outbox; no real email delivery. Run-024 all 4 contact cases passed (21.00s); after aligning old assignment state to `ended`, final run-025 passed the transfer case (21.04s). This is not a blanket historical-order/PI transfer acceptance claim.
`test_mysql_customer_preview.py` uses real employee login/JWT and a role holding only portal_mapping:read. Run-027 passed (22.26s): scoped published preview200, outsider404, draft preview403, permission withdrawal rejects old JWT403, no customer Cookie and no business/session row additions. Five warnings are existing jose UTC deprecations. This complements the mocked-API browser test without claiming a production deployment.

### Mapping notification concurrency and recovery

`test_mysql_mapping_notifications.py` verifies competing worker claim commit/rollback with actual independent connections and performance_schema lock evidence, atomic child expansion, stable references, MySQL JSON-scoped history, retry rollback and durable same-key recovery. Run it with `test_mysql_mapping_race.py` to retain the two existing publication races, using a new owned MySQL workspace and writable basetemp. The injected sender forbids real SMTP. Upstream fixture tables are synthetic; portal 172/173 DDL is real. These tests do not prove process restart, production SMTP or full historical migration replay. Actual run evidence remains in docs/handoff.md.

### Fresh-process recovery and real employee notification scope

`notification_process_worker.py` and `test_mysql_notification_process.py` use actual spawned interpreters, independent Engines and an owned MySQL database. The parent terminates a worker after an injected sender accepts; a fresh worker checks the lease boundary, recovers with the same Message-ID, or cancels expired/revoked/superseded deliveries. A blocked recovery sender lets the parent prove that the old lease cannot finish the still-active new lease. The sender verifies closed database transactions and never connects to SMTP. Business snapshots include actual primary keys and 31 business/authorization models; they intentionally exclude expected outbox delivery changes. Targets drain only the owned test queue, and fixture cleanup cancels only newly created pending deliveries. Do not run against an application database.

`test_mysql_mapping_notifications_http.py` uses genuine password-login JWTs for two non-admin employees. It checks positive own-access reads, reciprocal denial, mapping scope despite order read_all, corrupt event/revision and missing IDs, and denial of old JWT/recovery replay after live role-permission withdrawal. Role-association changes are test setup; they do not prove the admin withdrawal endpoint or its concurrent behavior. ASGI routing is real, but TCP, browser, TLS and production mail are separate checks.

Actual run records belong to docs/handoff.md. The two-member prepare test observes two independent connections contending on the same source and lease, in commit and rollback orders. A before_insert fault on the second child verifies that the first child has actually been inserted, then the full outbox and business snapshots return to baseline on rollback. Exact per-member keys/payloads and only two new rows distinguish uniqueness from lost fan-out. Both resulting deliveries finish through the real worker with an injected sender, preventing runnable test rows from contaminating the next case. These cases close the prior local multi-member expansion evidence gap after actual passing execution. Injected send acceptance proves process/lease recovery only, not a real SMTP provider's delivery guarantees.
### Three snapshot types and persistent second precision

`test_mysql_snapshot_precision.py` drives actual quote, order proposal, accepted PI creation and edited PI amendment with the platform clock returning nonzero microseconds. A new Session reads committed MySQL DATETIME values and verifies quote and revision hashes against the exact second-precision expiry expected before commit. `proposal_process_worker.py` has a read-only `read_snapshots` operation that reimports services/models in a new spawned interpreter and verifies the same three objects after Beijing midnight, with UTC or Los Angeles as the deterministic default process clock zone. This does not change the host timezone or rewrite stored evidence. All 31 business/authorization models and the full outbox remain unchanged by reads.

Run with `test_mysql_proposal_process.py` in a new owned MySQL workspace to preserve the twelve actual accept/approve expiry-boundary and process-restart cases. The new read-only branch does not replace those state-transition assertions. Actual results and upstream/inventory/numbering fixture limits are recorded in docs/handoff.md.
### Follow-up proposal and rejection command recovery

`test_mysql_followup_recovery.py` adds real employee-password/JWT and customer-session ASGI HTTP coverage for PI proposals, initial proposal rejection and PI amendment rejection. The transport drops only a successful committed response, then replay uses the same body and original If-Match. Expiry/replacement and actual failing price/inventory probes have positive control requests. Same-reason replay and changed-reason conflict preserve the complete business snapshot and old revision; replacing evidence does not activate an old revision or create another PI.

Both buyers in rejection races use real invitation/OTP sessions. Independent MySQL connections and observed InnoDB waiting prove commit/rollback order and the first committed actor, with one rejection receipt, event and audit. A separate same-document PI case rejects a new proposal before expiry, then accepts a new If-Match after expiry without changing the invoice version; both old/new proposal receipts replay while the latest revision remains active.

Run this 21-case module and `test_mysql_decision_recovery.py` separately, each against a new owned MySQL instance. Combining them in one database reached the real 30-per-hour shared-IP OTP limit during fixture setup (run-136); this is not a product-rule failure and must not be hidden by weakening the limit or deleting the rate bucket. Actual independent runs and limits are recorded in docs/handoff.md. ASGI response loss is an injected local transport fault, not a public network outage; synthetic upstream/inventory and real portal delta schema limits remain unchanged.
### Final mail authorization versus revocation and ownership transfer

`test_mysql_notification_authority.py` runs actual `run_once` and `smtp_sender`; only `SMTP_SSL` is replaced to forbid external delivery. A tracked Session factory pauses after the real claim commit and before the real prepare commit. Independent connections compete on the authorization barrier; performance_schema confirms InnoDB waiting rather than inferring it from a sleep.

Invitation/OTP account disable, the real employee disable endpoint and the actual customer ownership workflow run in both commit orders. Revocation committed first cancels before SMTP and clears the secret. Prepare committed first enters the transport with all worker Sessions outside transactions; revocation commits while transport connection is blocked, then the already-authorized delivery completes. Business/authorization snapshots remain unchanged after that intentional revocation, and order/PI/receipt snapshots do not change because of delivery.

A separate case performs the upstream ownership change, portal binding review, explicit selected-request handoff and explicit re-enable. The still-pending employee notification resolves the new representative, without reviving old sessions or rewriting immutable order evidence. Ownership workflow tables are test-owned synthetic upstream fixtures, not evidence of full historical migrations. Actual runs, the corrected overlong test username, and independent review are recorded in docs/handoff.md. No SMTP provider, external recipient or production environment is contacted.
### Beijing midnight and protocol-time regression

Run `test_mysql_beijing_midnight.py` with a new owned MySQL workspace and writable
basetemp, using the existing opt-in launcher options and isolation guard. The two
cases simulate the application's default clock as UTC/Los Angeles while actual
MySQL connections use +00:00/-07:00. The host clock/timezone is never changed.
Actual services submit before/after Beijing midnight; customer ASGI HTTP replays
the original key/body and reads both orders. Complete business/outbox snapshots
remain stable during replay. Every session row/field is also compared, allowing
only the current session's legitimate idle deadline and update timestamp renewal.

Fresh Sessions check full request numbers, dates, audit/outbox timestamps and the
PI's actual creation date. JWT signing and decoding keep signature and expiry
validation enabled against a deterministic protocol clock, including exp+1.
The synthetic upstream schema/inventory/invoice-number boundaries remain; this
is not a complete historical-migration or production-timezone proof.

Each case writes `http-time-evidence.json` under its pytest tmp_path. This contains
only synthetic scoped customer HTTP projections, no JWT/cookie/OTP/credentials.
Those two files can feed `frontend-portal/tests/beijing-midnight.browser.mjs`.
Latest actual results and remaining acceptance gates live in docs/handoff.md.

### Bounded participating row waits and original-event recovery

Run test_mysql_lock_timeout.py with test_mysql_concurrency.py, test_mysql_services.py,
test_mysql_notification_authority.py, test_mysql_pi_download_race.py and
test_mysql_load.py using a fresh owned workspace and the existing explicit options.
The lock suite observes actual InnoDB waiting, checks same-physical-connection session
restoration, rejects outer commit after timed-out external savepoints, and drives
customer/employee HTTP plus four real worker claim/prepare/finish recovery paths.
Claim commits before the prepare gate; finish runs only after releasing the competing
barrier. SMTP is synthetic and no external recipient is contacted.

The common trade fixture assigns different synthetic customers distinct loopback IPs;
production rate limits are unchanged. This isolates fixture creation, not NAT throughput
or same-IP quota acceptance. Load evidence contains submit-through-commit and authority
wait P95/P99 with 100 independent connections, one created order and 99 replays. This is
local synthetic-upstream evidence, not a production SLA. Latest results and unresolved
gates are recorded only in docs/handoff.md.


### Real employee PI editing, remote preflight and local recovery

Select test_mysql_invoice_editor_authority.py with test_mysql_invoice_edit_race.py,
test_mysql_invoice_source_http.py and test_mysql_pi_download_race.py using a new
owned workspace and the explicit runtime options above. It uses actual bcrypt
login, signed JWT, ASGI endpoints and independent MySQL transactions, with an
expire_on_commit=False request Session. after_begin observes the connection ID
through Connection without beginning a business read before authorization.

A held receipt-reader substitute proves other connections can acquire authority
and the PI while external I/O is paused. Current revocation/scope, document/hash,
remote binding, task token/lease and local receipts are rechecked. Existing
transactions (dirty, flushed ORM, Core UPDATE) are refused before capture.
Close/resolve retain their status/lease checks and contact no remote system.
Original linked commands replay before external evidence and again after both
concurrent preflights. The response-loss case discards a real committed ASGI
response in the client; it does not represent a real network disconnect.

Remote receipts and sends remain synthetic; the raw line update is deliberately
invalid isolated input testing legacy-hash defense. This suite does not prove all
PI writers or local receipt writers participate, full upstream schema, distributed
atomicity or production readiness. Actual results and remaining gates are recorded
only in docs/handoff.md.


### Local lifecycle and unlocked cancellation reconciliation

Use test_mysql_invoice_lifecycle_authority.py and
 test_mysql_invoice_cancellation_refresh.py together with the editor/source/download
suites in a fresh owned MySQL workspace. All editor tests share mysql_editor_fixture
through conftest. It creates actual bcrypt/JWT login and uses expire_on_commit=False;
CustomerProfile and financial dependencies are isolated local tables, not mocked
service calls. Local actions cover both revocation orderings, terminal/lease guards,
OR permission and object scope. Reconciliation pauses each external reader while
an independent transaction acquires authority and invoice with a one-second wait
limit, then changes live authority, document/binding/cancellation or local blockers.
Committed Session cache regressions verify current reads after expiry.

External reads are substitutes; response loss remains an ASGI-client observation.
These suites do not prove real OKKI effects; remote remove/late attempt facts are covered separately below,
all local receipt writers or the whole T62 inventory. Latest counts, logs and
remaining gates are maintained only in docs/handoff.md.

### Remote remove, immutable original facts and terminal reconciliation

Add test_mysql_invoice_cancellation_remove.py to the lifecycle/refresh/editor/edit-race/source/download selection with a fresh owned workspace. Actual bcrypt/JWT and ASGI authorization use independent MySQL connections; OKKI token, readers and DELETE are substitutes. Cases preserve original attempt identity and first observation time, separate acceptance/readback, fence lease/takeover/binding changes, reject forged facts, commit facts before current response authorization, and refuse repeats after cancellation JSON resets. Real Session commit followed by an injected SQLAlchemyError tests lost commit acknowledgment, not process termination.

The in-flight OFF cases start enabled, then disable the flag; actual SQL observers assert forced lock ordering and current permissions. They do not cover the initially disabled legacy path. Terminal refresh freezes START/FACT IDs and refuses a late-fact race with 409/no reconciliation. Final results and evidence remain only in docs/handoff.md; no real remote effects, all PI writers, full upstream schema or production readiness are claimed.

### Outbound recovery and manual acknowledgment

Select test_mysql_outbound_recovery.py with the lifecycle/remove/refresh/editor/edit-race/source/download files in a new owned MySQL workspace. It uses actual JWT/ASGI and independent SQL transactions; external evidence is synthetic. The token cases retain actual ensure_access_token and the first remote.read, replacing fetch_token/_get_json plus receipt and related-outbound observations. Only the provider-shape cases retain actual find_related scanning, with remote.read/_read_details evidence substitutes. Bad shapes and unknown order references must reject without queue mutation.

Core changes to currency/total_amount/line UID explicitly retain legacy hash and portal version, proving extra binding checks. Two overlapping captures allow one local queue/ack transition; a partial manual operation with outbound done cannot overwrite its original confirmation. In-flight OFF observes actual SQL lock order, while revoked actors stop at current authorization. Initial OFF and real worker/provider operations remain outside this suite. Results are maintained only in docs/handoff.md.


### Sync-uncertain reconciliation and canonical identity

Select test_mysql_sync_recovery.py in a fresh owned workspace. Actual employee JWT/ASGI and independent MySQL cover three resolutions, authority/scope, state/lease guards, in-flight binding/lease changes, post-commit response revocation and concurrent single transitions. The dedicated token case retains ensure_access_token and lifecycle_remote.read, replacing only fetch_token/request; other provider reads are full evidence substitutes. bind_order uses a per-PI synthetic target and owned reduced okki_orders with actual SHOW COLUMNS/SELECT; no real projection/provider schema or full uniqueness constraints are claimed.

I48 has a distinguishing pre-fix actual HTTP failure and post-fix zero-write rejection of aliases/invalid UID. Two unanchored lines have different product/SKU and exact matching commercial evidence; valid independent int/string/mixed controls prove canonical assignment. Local concurrency gates actual flush/log/state and commit, separates root/savepoint connection events and observes a distinct second connection in data_lock_waits. Post-commit authorization rejection preserves unique durable business state without returning old private data.

Results and failed fixture corrections are only in docs/handoff.md. Ordinary sync/linked-run/workers, initially OFF, commit-ack loss/process crash, full upstream schema and real external effects remain outside this proof. Requirements 03/04/06 define the target contract; whole T62 remains open.

### Ordinary order POST and late original acceptance

Select test_mysql_order_push_execution.py, test_mysql_order_push_recovery.py and test_mysql_sync_recovery.py in a new owned MySQL workspace. Actual JWT/ASGI, token helper, POST parser, receipt claim and stock reserve/finalize/release are retained. Only fetch_token/provider HTTP and the whole legacy outbound followup boundary are substitutes; this suite does not prove that executor or workers.

Claims and immutable safe facts are exercised with real Session.commit before/after injected acknowledgment errors. Provider POST is held while independent SQL changes authority, binding, leases and stock; canonical outgoing UID and accepted finalize failures must prevent duplicate creation. In-flight OFF observes forced SQL lock order. Overlapping HTTP capture proves a single POST, without claiming InnoDB wait-table instrumentation in that test.

Late accepted facts arrive after actual manual clear/bind; collection-bound reviews must become stale. Recovery reads only the original accepted reference, validates detached commercial evidence, then binds the reduced local mirror and fills canonical UID. New FACT during GET rejects without writes. Real providers, full upstream schema, process crashes, initially OFF, legacy executors/workers and frontend ready recovery remain outside this proof. Latest results and failures are only in docs/handoff.md.

### Safe local push summary

Select test_mysql_order_push_summary.py with ordinary execution/recovery in a fresh owned workspace. It uses actual JWT/ASGI/MySQL and validates the six-field whitelist, scoped read-only summary, current revocation/object scope, late bound/unbound reference and risk clearing after actual resolver. No raw facts/token/provider body is public; resolution is a UI hint, not permission. Existing cancellation GET authorization cases are selected separately as shared endpoint regressions. Actual results and limits live only in docs/handoff.md; browser tests use actual Vue with synthetic root /api/ responses and disabled preview proxy.

### Ordinary followup queue authority

test_mysql_outbound_followup_authority.py exercises actual ordinary HTTP push plus the current-authorized followup queue. Synthetic supplier reads are the boundary in most cases; two cases restore actual remote.read/ensure_access_token/_get_json and substitute only fetch/httpx.get. Full business snapshots are taken after the original successful push and concurrent revocation, so preservation does not incorrectly demand rollback of the original acceptance. Queue audit-before-commit and lost-ACK faults retain the original order and verify atomic queue/audit; subsequent recovery is a direct internal service call, not a public HTTP recovery or process-crash test. Final queue-first revocation tests observe the exact independent connection in InnoDB data_lock_waits, then compare full business snapshots for commit and rollback. Deletion-evidence mutation separately snapshots all ShippingOperationEvent columns. Pagination incompleteness and second order readback changes reject without queue writes. Existing outbound edit executors/workers remain separate gates.

### Existing outbound preparation and private preview

Select test_mysql_outbound_prepare.py with the followup-authority suite in a fresh owned workspace. It uses actual employee login/JWT/ASGI and product builder, independent MySQL connections and financial/shipping all-column snapshots. The shipping tables copy actual column types/defaults; full schema/FK/historical migration evidence is separate. Mirror records and most supplier readers are synthetic. One token case retains actual remote.read/ensure_access_token/_get_json and substitutes fetch/httpx.get; the incomplete empty-page case retains actual find_related, without proving valid complete pagination/details.

Initial/current action, invoice and warehouse scope, locked capture/unlocked evidence/final binding, in-flight OFF, post-commit response revocation, raw caller unflushed/flushed/Core writes and repeated version success controls are covered. The normal enabled sync success retains the actual token helper/POST parser with synthetic provider POST/readback; it does not prove authority or immutable late facts after that prepare stage. Initial OFF, active historical recovery, send/verify/repair/workers and all writer migration remain separate. Latest outcomes and failed gates are recorded only in docs/handoff.md.

共享prepare另覆盖四个Session提交故障：只读capture提交前/真实commit后ACK丢失，及新sync_idle事件提交前/真实commit后ACK丢失。capture在GET前停止；新事件持久结果为0/1，后续实际HTTP预览复用唯一事件且无POST。不是进程崩溃，也未覆盖已有recheck/verified提交。

### 出库发送执行回归

test_mysql_outbound_execution.py覆盖enabled原发送/恢复/单行补齐，使用真实JWT/ASGI/MySQL/token helper/POST parser/产品builder，供应商HTTP和镜像替身。含四阶段撤权/全照片变化、原FACT与终态review、START/SEND/FACT/FINISH提交故障、过期在途sender、两HTTP恢复迟到READ及坏响应身份。完整schema/供应商合同、真实进程崩溃、worker和默认legacy调用方不是本文件的证明范围；最终数量、反例和门控修订见交接。


### Actual backend automatic outbound creation worker

Select test_mysql_outbound_worker.py with the execution/attribution/prepare/followup-authority suites in a new owned MySQL workspace. Worker cases call actual process/run_once and Session directly, current DB roles, actual product builder, token helper, POST parser and related-list/detail scanner. Supplier HTTP, remote reader and serial evidence are synthetic. Reduced actual-column tables are not full schema/FK/UQ or migration proof. No worker JWT endpoint, production supplier, real process crash or old/new Node multi-process switch is claimed.

Distinguishing cases include original single creation, five unlocked revocation windows, full post-revocation business/shipping comparisons with only original FACT addition, warehouse/handler/rate readback, incomplete occupied-serial rejection, preserved regeneration after stock wait, all four before-commit/lost-ACK boundaries, live shared DB fence and disabled permanent mode. Fairness requires twenty smaller blocked IDs, two real LIMIT pages and complete blocked-row equality, including unavailable first evidence. The two-generation gate persists a delayed original observation during B's actual synthetic HTTP POST; it is not a live A network thread. Offset leases cross Beijing midnight without changing server timezone. Actual fetch_token with malformed huge TTL must reject 503 before claim/send. Latest failures/results and independent-review boundaries remain only in docs/handoff.md.


### Durable mode bootstrap and physical executor fence

Select test_mysql_outbound_mode.py with test_mysql_outbound_worker.py in a new owned MySQL workspace. The mode fixture applies actual172/173 with minimal upstream anchors; it compiles the actual lifespan AST body with other resources replaced, not full app import/ASGI readiness. Legacy queue body is synthetic. Independent observer connections and actual PyMySQL sockets distinguish acquired-lock ACK/rollback loss, release failures, two recursive locks returned to a one-slot pool, BaseException cleanup and immediate successor ownership. Worker rollback-failure testing flushes actual business writes and requires business socket closure before RELEASE_LOCK, then full snapshot equality. These injections do not prove production pool state or process crashes. Exact outcomes and limitations remain only in docs/handoff.md.


### Actual Node/mysql2 mode-table privilege boundary

Select test_mysql_node_mode_privileges.py with explicit --portal-mode-node <node.exe> and --portal-mode-mysql2 <mysql2/promise.js>, in addition to this suite's owned mysqld/workspace options and --confcutdir=tests/portal_mysql. The native child receives only the owned loopback credentials via stdin and validates server identity. It calls the actual product mode reader/gate; metadata COUNT is diagnostic only. Low-privilege users have PI/task SELECT+UPDATE grants but no mode-table grant. Tests compare all isolated table rows and include readable mode/empty-table controls, real missing-table errors, exact parent head, unknown/multiple/missing/unreadable heads and future/bad modes. Only the function probe is executed; no poller/creator provider entry point, supplier call or queue mutation occurs. Head rows are synthetic fixture values, not a historical migration replay. Exact local Node/mysql2 versions, terminal outcomes and remaining process/release gates are maintained only in docs/handoff.md.


### Actual dedicated Node/MySQL deployment fence

Select test_mysql_deployment_mode_fence.py with the explicit owned mysqld/workspace and Node/mysql2 options above. Actual Python ModeFence starts the product Node control protocol and a dedicated physical mysql2 connection; child-only environment carries owned random credentials, with uuid/port identity checks before product queries. Independent SQL connections observe ownership. Cases cover actual bootstrap blocked by the legacy fence, existing v1 worker ownership, busy old owner, acquired/released ACK loss, child kill, actual bootstrap between pre-read and GET_LOCK, and real default-schema USE drift. Full business snapshots exclude only the intentionally bootstrapped mode row. No systemd, provider entry point, production env or shared DB is used. This verifies the control child, not a business-worker crash or complete ASGI startup. Actual versions, terminal results and remaining release gates are recorded only in docs/handoff.md.


### Actual Python rollback protocol controller

Select test_mysql_rollback_protocol.py with a new explicit owned mysqld/workspace and --confcutdir=tests/portal_mysql. The exact product script is copied to an owned candidate and executed as an absolute subprocess. A temporary Settings substitute limits connection to the owned random loopback target and checks UUID/port before protocol queries; SQLAlchemy, PyMySQL, main and rollback_guard are actual. No production env or application startup is used.

Cases distinguish live fence/busy owner, real bootstrap pre/post-acquisition races, unknown mode, GET/RELEASE acknowledgment failures, owned child kill, and actual USE into a second readable empty legacy schema with a different fingerprint. Current legacy callback tests execute the actual wrapper/transaction with a synthetic queue body. These are not older artifact compatibility, actual backend service readiness or all-writer/PI protection evidence. Exact terminal counts, harness interruption and remaining C05/I92 gates are maintained only in docs/handoff.md.

### Actual Python missing-table and mapper-connection boundary

Select test_mysql_python_mode_boundary.py with a fresh owned mysqld/workspace and --confcutdir=tests/portal_mysql. Actual OFF bootstrap distinguishes absent mode table with empty/post-portal/unknown/multiple heads, absent version table, and low-privilege controls. Heads are synthetic branch fixtures, not historical migration replay. Dual-bind cases route AuthorityBarrier to a second owned schema, reverse the two heads and assert DATABASE()/CONNECTION_ID() for both reads. This proves reader connection consistency, not multi-server executor-fence/write coordination. The existing fence still uses the default bind; production SessionLocal is single-bind. Exact terminal results and all open rollout gates remain in docs/handoff.md.

### Actual public legacy queue entry and business-connection cleanup

test_mysql_legacy_queue_entry.py uses the actual public factory entry, queue selection, savepoint and task row, not a queue-body substitute. It distinguishes legal legacy commit/idempotency, persistent v1 ON/OFF rejection, other live fence owners, stale/caller Session rejection and excluded documents. Root commit/rollback hooks exclude nested transactions. Actual flushed task failures and interrupted rollback use independent connection-ID/PROCESSLIST observations before RELEASE, then a legal subsequent queue call. This is owned single-bind MySQL evidence, not an older artifact, actual service/cgroup cutover, supplier action or all-writer proof. Internal algorithm unit tests remain SQLite and cannot substitute for this public-entry suite. Terminal results stay in docs/handoff.md.


### Actual assembled application and ASGI resource ownership

test_mysql_full_application.py normally imports app.main, the full router graph and real FastMCP; TestClient drives actual ASGI lifespan messages with owned Settings/MySQL, actual mode bootstrap and an empty real AsyncIOScheduler. No dependency overrides are used. File mounts, seeds/rules, job registration/persisted policies are controlled; customer sessions/catalog prices originate from service fixtures. Actual customer HTTP quote/submission/idempotency and health are checked.

Cases cover late startup failure, successful cleanup followed by injected acknowledgment errors, reporting failure after scheduler start before handle return, internal lifespan CancelledError, busy ownership and a new real app after failure. Storage runs an actual thread with run_once=False. These are not actual stop-operation failure, external task cancellation, production job bodies, full historical schema or systemd/process-cutover evidence. Exact outcomes/runtime and all remaining gates stay in docs/handoff.md.


### Actual application customer/employee commercial HTTP chain

test_mysql_application_trade.py reuses the assembled real main/router/MCP/ASGI fixture. Both employees use real password login/JWT; two fixture customers use bootstrap/challenge/verify, reading OTP only from owned encrypted Outbox. Real mapping→quote→submission→proposal→customer accept→approval/replay→ReportLab PI PDF runs without dependency overrides. pypdf extracts actual bytes; the test Vera font is not production CJK/font/layout certification.

Cases distinguish altered PO rejection; accepted full fees/terms; transaction snapshot stability on approval replay and unique success audit/notice; changed current aliases versus unchanged historical request/PDF; own lists/details for both salespeople and cross-company customer read/write refusal; actual employee-admin disable with an old JWT then restore/approve. DML observation covers matched ORM INSERT/REPLACE/UPDATE/DELETE in allowed auth/PI/portal tables, not arbitrary SQL/triggers or a full network sandbox. Provider actions and HTTP transports/urllib/SMTP.sendmail are forbidden spies; no actual mail/provider/jobs run. Exact terminal results and all remaining production/schema/old-artifact/cutover gates remain in docs/handoff.md.

## 回款当前授权与本地作废（1.33）

test_mysql_receipt_authority.py新增31项：实际main完整路由/MCP/ASGI、密码/JWT和真实管理API；旧JWT停用/角色/动作/范围撤销、当前新授权阳性、原财务状态、调用方既有事务拒绝、ON两序InnoDB屏障等待/commit/rollback、OFF已提交撤权与恢复、五个SQLAlchemy查询事件及两种诊断故障的安全503与恢复。31专项与相关20项为51项owned MySQL；其中47项经主应用，4项是现有员工RBAC子应用。SQLite71项财务算法及子应用测试另计，不相加为整体验收。

Receipt/Attachment/Log为薄列fixture，不证明真实FK/迁移；上游portal商业链路由实际服务fixture建立，种子/挂载/job受控。财务快照为选定表，transport spy不是全网络沙箱；查询事件故障不等于物理DB/socket故障，Receipt故障点为关联定位而非最终行锁。OFF mutation尚未force持同authority，仅证明committed撤权，不证明OFF竞争。其余回款/凭证/批次/远端/worker与全生产门禁仍开放。最终运行终态、警告、失败原因及资源清理只由docs/handoff.md维护。

## OFF永久权限与精确旧schema（1.34）

test_mysql_authority_off.py22项边界，原receipt专项新增3项OFF竞争为34项。实测共同上游屏障、同mapper timeout/屏障/head连接ID、真实1142隐藏表与1044连接拒绝、未提交caller写保留、parent RR当前读、timeout事件故障、身份辅助撤session/邀请/quote和重ON不复活、legacy能力只属于根事务，以及运行主应用的真实员工更新阳性。head手工fixture/薄schema不证明pre172整体启动或迁移；初始OFF旧执行器、rawSQL/未注册writer及其他财务门禁仍开放。共享timeout/concurrency/fullmain/commerce/stale-admin及财务SQLite回归结果分别看docs/handoff.md，不累加。

## Auxiliary receipt reads (1.35)

`test_mysql_receipt_reads.py` adds 17 actual-main/JWT/owned-MySQL cases for payment
types, original-currency balance and private proof reads. Current employee roles,
actions and scope are rebuilt at the first business DB read. The original six
OR actions for types/proof and three receipt actions for balance remain; each
six-action branch has a single-permission positive control. Scope-only grants
cannot authorize actions. Invoice-only Intent proof becomes inaccessible after
Receipt conversion. Actual grant deletion, another uploader and mixed batch
scope have denial and legitimate controls.

Receipt/batch/allocation/delegation columns are synthetic upstream scaffolding;
portal lineage is migrated. A finite 15-model financial/association snapshot,
actual PNG bytes/path checks/FileResponse and controlled IO counters verify the
selected behavior. Provider reads and storage proxy are substitutes; cloud mode
is disabled for local files. This is not full historical constraints/migrations,
real provider/token-refresh/COS or whole-database/network certification.

Query-event failures must hit current authorization and produce safe 503/no-store,
then allow legitimate recovery. Slow provider/proxy gates allow actual admin
revocation to commit before releasing a read, with the authorized in-flight read
200 and subsequent GET 403. These are first-business-read authorization semantics,
not response-time revocation or physical IO failure/cancellation tests.

The final 442 joint run has 75 passes: 17 auxiliary reads, 34 receipt authorization,
22 permanent-authority boundaries and two application trade cases. Existing 71
financial SQLite cases are separate. Terminal results and full open gates belong
to `docs/handoff.md`; no other writer, deployment or production gate is closed.

## Receipt retry current authorization and fee phases (v1.36)

Select test_mysql_receipt_retry.py together with test_mysql_receipt_authority.py and test_mysql_receipt_reads.py using a new owned MySQL workspace. The 45 retry cases retain actual JWT/main/admin paths with synthetic upstream receipt/batch/settlement tables and provider/storage substitutes. They cover current grants/scopes, unlocked fee evidence, exact bindings, current settlement and participating-receipt lock reads under a real RR/Invoice wait, ON/OFF commit/rollback races, and a single apply after parallel evidence captures.

Commit fault cases require events to hit the same identified Session, a real phase-two metadata UPDATE, independent persisted-result checks, and after-final-commit pending/fee/log uniqueness plus repeat409. Three malformed-detail cases keep the real remote.receipt_info helper and only substitute its underlying read. These are injected faults, not real provider or physical DB/network failure proof. The finite snapshot covers 17 business/association model tables, not the whole database. Original SQLite financial/presale suites are separate evidence. Actual terminal results and remaining gates are maintained only in docs/handoff.md.

## Receipt PATCH order and file phases (v1.37)

Select test_mysql_receipt_edit.py with the retry/read/authority suites and a new owned MySQL directory. The 61 PATCH cases use actual JWT/main/admin paths, local PNGs, synthetic upstream receipt/batch/allocation tables and controlled provider/storage exits. They preserve original financial/Intent/attachment guards, full batch scope before the edit prohibition, unlocked order/types/storage revocation, final immutable bindings, and current Receipt/Intent/Allocation reads under three real RR/Invoice waits.

The finite snapshot has 15 business/association models, not the whole DB or token/auth state. Commit faults require a real phase-two metadata UPDATE and exact Session events; final lost acknowledgment preserves the edited original row and rejects old versions. Three malformed order cases retain actual order_snapshot parsing, and bad storage configuration retains real origin validation. They do not prove physical DB/network failure, real provider/token/proxy/COS or full schema replay. Independent SQLite financial/presale suites and actual terminal evidence stay separate in docs/handoff.md. Remaining writer and production gates remain open.

## Automatic receipt proof binding (v1.38)

Select test_mysql_receipt_proofs.py with the existing edit/retry/read/authority suites using a fresh owned MySQL directory. The 39 cases retain actual JWT/main/admin paths, synthetic upstream schema, local PNG storage and controlled configuration. They cover original synced/uncertain/not-ready PI legality, financial/execution fields unchanged, full batch scope, unlocked file revocation, immutable Receipt/Invoice/Intent/file bindings and a real RR/Invoice wait before current Intent validation.

Same sets validate files before no-op. Four exact same-Session capture/final commit fault cases independently inspect durable associations/version/logs; final lost acknowledgment rejects old versions and permits current-version validated no-op. There is no provider token/cache or artificial middle commit. Fifteen finite model snapshots and local file/configuration checks do not prove real proxy/COS, physical faults or the whole DB/network. Actual terminal results and independent SQLite financial/presale evidence remain in docs/handoff.md; other writer and production gates stay open.

### v1.39 私有上传

新增test_mysql_receipt_upload.py的29项真实JWT/admin/MySQL用例：原OR、撤权、冻结实际backend清理、注册前拒绝/注册后提交不明保图、真实屏障等待、受控transport下相同ASGI canonical目标撤权与回执丢失。source首次当前授权不能证明真实receiver已部署新协议；不宣称真实COS/代理或进程故障。有限15模型快照与薄上游schema，最终225联合范围及SQLite123/47独立结果仅看handoff。原财务/批次/截图导入断言保留，旧fixture补当前角色与必填real_name；代理测试保存真实forward避免read_app替身误用。

### v1.40 创建

新增test_mysql_receipt_create.py的64项原键回放/current authority/真实管理员/锁外证据/当前RR账本与Intent占图/同键与异键并发/三阶段commit事件及I108金额表示用例。薄上游schema额外复制request_key唯一约束，不是完整历史迁移。metadata独立真实UPDATE核三阶段事件，15有限模型非全auth/token/SQL证明。64项数量与225联合、SQLite123/47分别终态以handoff为准；真实provider/COS/进程与其余writer仍OPEN。


### v1.41 回款核对与人工处理

test_mysql_receipt_reconciliation.py有95项真实main/JWT/admin/MySQL规格，保留reconcile原OR/resolve admin及整个批次范围，Receipt原远端目标、gross/net候选及精确绑定；无新增ready/余额限制。capture、只读远端标量证据、final三阶段，current完整日志防late_result被误当未创建，坏候选日期/币种不可当absence。两次真实performance_schema/RR等待与六次同Session commit事件+metadata独立持久核验；没有稳定命令键，未知提交先GET核对，不自动回放。

薄上游schema仅复制远端ID唯一索引；15有限模型非全库/token/SQL证据。95与既有289联合384实际终态以handoff为准，SQLite123/47独立。46983项是I110修订前范围；真实provider/索引跨进程/未持久sender/其他writer/生产门禁仍OPEN。

### v1.41 联合夹具唯一ID修订

470联合运行实际3failed/381passed：旧共享上游夹具重复998/999，在真实uq_owned_recovery_remote唯一约束下分别导致proofs原合法uncertain/not_ready与PATCH原remote_id守卫的准备阶段IntegrityError。只把三处seed ID改为随Receipt.id唯一的数字串，保留唯一索引、原money_state全财务字段、原状态拒绝及零写断言。独立定向复核无新增P1/P2或弱断言；不把夹具失败当产品反例，不删测试换绿。471重新验证完整384范围，实际终态仍以handoff为准，不将470的381通过冒称全联合通过。


## Receipt remote change (v1.42)

`test_mysql_receipt_remote_change.py` contains 108 cases for actual JWT/current
admin and original financial scope, immutable detail/global-index evidence,
unlocked provider reads, final binding/log guards, original financial semantics,
two confirmations, three exact Session commit phases and a real Invoice wait.
The fourteen ON/OFF cases explicitly bind and assert the authority module's
Settings; merely changing the main app Settings is not evidence for that module.
Provider detail/index and token/storage contracts remain synthetic; finite
financial snapshots, upstream thin schema and injected Session errors do not
prove full migrations, real provider APIs, all writers or process-crash recovery.
Read actual runs, intermediate failures and remaining gates in docs/handoff.md.


## Batch reads and local voids (v1.43)

`test_mysql_receipt_batches.py` has 57 scoped actual main/JWT/admin/MySQL cases.
It preserves original money/proof/state rules and exercises current action/scope,
all-member locking, current settlement/application/log facts, real Invoice waits,
commit acknowledgment faults and ON/OFF revocation ordering. The five Invoice
wait tests gate the target after current SQL returns, before photographing the
independently committed baseline. Upstream tables are thin synthetic schemas;
finite 17-model financial snapshots and Session faults are not full migrations,
physical outages or all-writer coverage. Batch create and unsettled sender
results remain open. Read exact run versions and terminal results in handoff.


## Batch create current authority and funds (v1.45)

Four batch-create files define 92 scoped cases: core44, targets6, races22,
presale20. Actual JWT/main/admin/MySQL, current Invoice waits with post-SQL
baseline gating, exact three Session commits and metadata UPDATE, separate
proofs for competing funds, actual balance-version representations and real
local storage-helper probes. Presale uses isolated real policy flags, actual
GET compound versions and synthetic quotes/provider facts. Thin upstream
tables copy three key uniqueness constraints, not full historical migrations.
Finite18-model snapshots exclude auth/cache/token/all-SQL; Session event
faults do not prove physical outages. Runs/failures/final result only in handoff;
do not add historical or intermediate counts to the latest suite. Remaining
writers, sender persistence, real provider/pilot/production and batch UI unknown
result recovery stay open.


## Original batch submission inspection (v1.46)

test_mysql_receipt_batch_status.py defines22 actual main/JWT/owned MySQL cases;
the existing92 create cases plus this file comprise114 scoped specifications.
Read-only observations include current rights, actual secondary JWT/current scope
grant, original actor/hash/target, missing files and historical state, dirty callers,
in-flight original POST absence then unique commit, dependency403/401, sanitized422,
SQL event/busy failures, private no-store and no provider/storage/DML calls.
Finite18-model financial snapshots and thin schemas remain limited evidence;
event failures are not physical outages. Read exact terminal results in handoff.
Actual Vue browser recovery uses synthetic APIs/identity; it is not a JWT/MySQL
integration proof. Current-tab recovery does not prove recovery after tab closure.
Other writers, sender persistence, real services, migration and production remain open.


## Current-authorized shipment create (v1.47)

test_mysql_shipment_create.py and test_mysql_shipment_create_boundaries.py
define57+25 scoped actual main/JWT/admin/MySQL specifications. Combined with
the original114 batch-create/status specifications, this is196 specifications,
not an assertion that a live run passed. Exact terminal results only in handoff.
The scope covers current actions/original financial scope, authorized historical
key replay including later valid funds, immutable unlocked provider/file evidence,
full current graph, three exact same-Session commit stages, final deposit-once,
global Intent proof occupancy, actual InnoDB waits and admin commit ordering ON/OFF.
Thin upstream schema has five explicit unique indexes; finite21 financial models
are not all-DB/raw-SQL evidence. Real outbound/freight readers use synthetic
provider/token/active-list/quote facts; real HTTP is prohibited. Remaining shipment
routes, workers/senders, full schema/migration, real services and production stay open.


## Current-authorized shipment quotes and reads (v1.48)

The four new files define16+1+49+9=75 scoped specifications, including actual
JWT/admin rights, original OR/scope, private dependency/422 responses, unlocked
quote evidence and current graph, real Invoice waits, exact two-commit metadata
faults, and a successful two-commit/final-rollback/no-business-DML control.
Reverse business item ordering is compared to the original pure financial
quote including its full hash before actual create. Joined with prior196 cases,
this defines271 scoped specifications; only handoff records actual terminal runs.
The shared metadata fixture uses a unique per-case row identity. Thin five-index
schema and finite21-model observations, synthetic provider/token/quotes and
controlled startup remain limited; not full history/migration, physical outages,
all writers, actual services or production. Ordinary reads authorize once before
business data; quote reauthorizes after unlocked evidence. Remaining shipment
operations/workers and the full product gates stay open. UI unchanged this batch.


## Current-authorized local shipment state commands (v1.49)

Three new state files define119 scoped specifications. state_app configures the
actual request SessionLocal with autoflush=False, matching production, with an
explicit False/True cancellation control. Single caller commit includes only
local state, original selected Applications and audit; explicit flush must
precede populate_existing response reads. Real Invoice/authority waits use
performance_schema and post-lock baseline gates, actual JWT/admin scopes,
funding/state final transaction competition and exact same-Session before/after
commit failures. Unknown result recovery reads the original state/version/event;
these commands have no stable command key or automatic idempotent replay.
Controlled raw fund mutations synchronize Receipt/App and Batch totals but are
not proof of raw-writer protocol coverage. Shared-reference cancellation does
not validate synthetic historic capacity. Legacy free-text late/reconciled logs
do not prove all effects resolved; cancel/resume conservatively reject current
unreleased funding late facts, pause adds no late restriction. Complete legal
manual-bind recovery, other writers/full schema/external services/production
remain open. Actual results only in docs/handoff.md; no UI change this batch.

状态成功/after-commit ACK故障等对21模型全字段使用仅state/version/updated_at、目标cancel App.status和唯一事件白名单；实际资金胜者提交后、失败state进入_capture前门控外部基线，409后全图不变。具体实际终态只见handoff，不累加定向与联合数量。

## Original shipment submission inspector and current-tab recovery (v1.50)

test_mysql_shipment_status.py defines36 owned actual main/JWT/admin/MySQL cases.
The status endpoint reuses original current authority/scope/actor/hash/history,
performs no business commit or DML, no external/file evidence, and rolls back
its read transaction. Absence does not cancel/prove failure of in-flight create.
Finite21 full-model snapshots and engine DML/no-I/O probes include exact third
business-commit before/after ACK failures with/without payment. Combined with82
original create and22 shared batch-status cases defines140 scoped specifications;
actual terminal results only in docs/handoff.md. Thin five-index schema,
synthetic provider, injected event failures and controlled historical states are
not full schema/migration, legal manual transitions, physical failures, all
writers or real services. Frontend real Vue/Chrome/storage recovery is separately
recorded; APIs/auth are synthetic. Tab closure durability, remaining shipment
execution/workers and production gates stay open.

## Definite failed shipment retry scope (v1.51)

`test_mysql_shipment_retry.py` defines 54 scoped checks for the two actual retry
routes: current JWT authority and financial Invoice scope, unlocked original-target
lookup, final complete graph validation, exact third commit acknowledgment faults,
dirty callers, and final authority before a found-original business conflict.
Real freight scanner controls restore the actual helper and replace only remote GET
pages: malformed/incomplete observations never prove absence; complete empty,
other-name, same-name, reordered and changed-name controls distinguish outcomes.
Success and committed-but-ACK-failed cases compare every column of the finite
21-model snapshot with an explicit original-target/state/one-event whitelist.
The original 47 SQLite presale units retain financial and found/absent controls;
they do not prove JWT/MySQL authorization. Actual terminal runs are recorded only
in `docs/handoff.md`, not inferred from specification counts.
No remote POST, live supplier contract, full schema, physical fault, all-writer or
production proof is claimed. Confirm/reconcile and full delivery workers remain
separate gates. There is no new stable command key; unknown commits require a
current original-state/version/event read before any manual recovery.

## Freight reconciliation scope (v1.52)

`test_mysql_freight_reconciliation.py` defines 95 scoped cases for actual manual
binding/known-ID refresh: current shipment write and conditional admin, actual
financial Invoice scope, unlocked original-target evidence, final current complete
graph, original rejection/quarantine controls and atomic final target/event commit.
Finite21 full-column success/ACK deltas preserve Settlement and all financial data.
Actual activity-helper GET controls, physical InnoDB wait observations and original
not-ready recovery positives distinguish source semantics from all-reject tests.
Stored noncanonical IDs are local private conflicts; incomplete remote evidence is
technical503, never quarantine. Exact RED/final runs and related54 retries belong
only to `docs/handoff.md`; they are not inferred from specifications or accumulated.
Manual target version advances2, known refresh1, Settlement version stays unchanged.
There is no stable key; unknown commits require current target/event inspection,
and another known-ID refresh can produce a new audit/version. No provider POST,
full worker, supplier/multipage contract, all-schema/all-writer or production proof.
Other outbound reconciliation/confirmation and original production gates remain open.
