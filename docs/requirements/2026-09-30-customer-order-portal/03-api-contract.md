# 门户 API 开发契约

## 当前认证契约（2026-10-31 源码核对）

客户直接密码登录、员工建号/重置密码与申请获批后的邮件激活并存。客户入口为 `shop.leshine.cloud`，业务边界止于方舟 PI；回款和履约继续由既有模块处理。以下版本章节保留当时设计与验收证据，认证冲突以本节及对应路由源码为准，实际生产开关与验收见[交接文档](../../handoff.md)。

- 客户 `POST /api/portal/v1/auth/login` 使用 `email/password`，沿用 bootstrap 预登录 Cookie/CSRF、可信代理、精确 Origin 与正式安全会话。密码登录本身不依赖 SMTP。
- 公开 `POST /api/portal/v1/access-requests` 只提交申请；有权员工经 `/api/portal/admin/v1/access-requests/{id}/review` 审批，并绑定现有 enabled 且 can_order 的客户授权。内部邀请服务创建待激活账号、邀请及 outbox，公开输入不直接授予账号权限。
- 客户收到邀请后，经单数 `POST /api/portal/v1/auth/challenge` 以 `email/purpose=activate/invitation_token` 请求验证码，再以 `/auth/activate` 的 `challenge_id/code/password` 设置密码并激活，签发正式会话。challenge schema 也接受 `purpose=login`；旧复数 `/auth/challenges` 和 `/auth/verify` 未挂载，不应据此构造旧验证码登录流程。
- 员工 `POST /api/portal/admin/v1/customers/{access_id}/accounts` 使用 UUID `Idempotency-Key` 与 `email/contact_name/password`；同一原请求可恢复，不发邀请邮件。`PATCH /accounts/{id}/password` 使用 `If-Match`、`password/reason` 并撤销旧会话。员工直接创建/撤销邀请的旧路由未挂载，不等于审批流程的内部邀请机制退役。
- 密码 8–64 字符且 UTF-8 ≤72 字节，复用 bcrypt，不裁剪密码；不入回执、响应、日志或前端存储。员工创建/重置密码的锁外哈希前后均校验当前授权。重置不自动恢复停用账号；明确员工恢复时仅 invited 成员可转 active，disabled/revoked 成员不自动恢复。
- 迁移 `183_portal_password_login` 的父版本是 `182_announcement_reads`，只增加 nullable `password_hash`，不设默认密码或自动激活历史账号。后续升级以当前迁移链为准，不重跑旧首次上线步骤。
- `PORTAL_AUTH_SECRET` 为独立至少 32 字节密钥，参与耐久创建回执摘要；不能随意轮换，旧摘要 keyring 须另行验收。
- `PORTAL_ENABLED` 开启时每分钟注册 `portal_auth_cleanup`；总开关与 `PORTAL_MAIL_ENABLED` 同时开启时，每 5 秒注册 `portal_auth_mail`，投递邀请/验证码。业务通知另受通知开关控制；邮件激活依赖实际投递，不能用 outbox 入队或任务注册代替送达证明。
- 门户启用不自动接管出库；只有总开关与 `PORTAL_OUTBOUND_WORKER_ENABLED` 同时开启才启用该 worker，既有持久模式不得降级。

核对来源：`backend/app/portal/router.py`、`admin_router.py`、`access_request_service.py`、`auth_service.py`、`password_service.py` 与 `backend/app/schedulers/registry.py`。发布步骤见[部署专题](../../../deploy/customer-orders.md)；[10 月 10 日生产准备](09-production-readiness-2026-10-10.md)保留该阶段证据。

## v1.72 实际只读GET404与历史读取

fresh591/session69862 实际terminal exit0：2 passed、22 warnings、31.89s。两种只读价格能力各6组有限浏览器场景，商业API拦截0；这两项规格不能相加称12项测试或64T全部通过。

实际方舟API配置只读权限后，使用实际main/OTP/独占MySQL和已构建客户站，验证当前目录/价格、正常下单入口隐藏、三宽浏览提示及手工quote POST403。新增模拟key-only恢复参考：实际GET404响应结束、恢复按钮返回及两帧观察后，原参考仍保存、没有恢复POST或重试按钮；这不是已提交请求丢ACK实验。同公司历史请求通过真实domain服务在取证基线之前创建，来自另一有效采购成员；当前只读成员实际打开列表和详情，价格API/DOM按当前权限遮罩，动作为空。十个财务/订单模型全列取证不变。

本轮扩展七个测试/夹具/取证辅助文件；产品Vue、API、模型、角色、CSS/动效和已有构建不变，没有重复构建或将历史Node130结果冒称本轮执行。589实际2failed/22warnings/32.85s，原因是新driver的Request details标题匹配重复；明确level2后590实际2passed/22warnings/31.83s，但590在终态门槛补强前。591才是补强后的两项终态证据。独立定向源码复核不代跑认证日志。

广覆盖592/session8572实际terminal exit1：收集2503项，完成316项，293 passed, 12 failed, 0 errors, 11 skipped, 0 xfailed, 0 xpassed，946 warnings、534.95s，尚余2187项。采用有限maxfail12；原规格保留，因停止门槛本次未执行旧自动回款生成规格，不用历史失败冒充本轮结果。原始stdout/stderr只在父进程内存计bytes后丢弃，保留退出码、白名单结构摘要和失败sourceframe。启动器前两次exit4尚未收集/建DB，安全只读诊断确认缺少backend模块路径，修订后才开始上述实际运行，不能计为业务规格。广覆盖失败明细见安全JSON D:/commission-system/tmp/portal-v172-wide-result.json；没有启用full-chain专用历史回放或缺失Node mysql2的mode runtime，不等同完整迁移或2503项全绿。

上述12项为三类验收代码问题：9项在跨案例共享固定密钥的IP发码桶发生429；1项联系人选择器遇同名员工歧义；2项锁序观测器误把MySQL超时设置读取当作业务SQL。联系人593隔离单跑实际1pass/9warnings/31.21s；594同名员工反例实际1fail/3warnings/29.11s，安全driverframe29:76。同名修订按真实settings GET中员工id求候选顺序，仍通过真实UI选项点击并核对保存的精确actorID。595额度对照初稿IP撞夹具初始login导致2fail/1pass/23.63s，纠正测试IP后596实际2pass/1fail/23.63s：只有第二独立案例首次发码429形成干净RED，不能把595初稿错误称产品缺陷。

每trade只生成一次随机OTP密钥，不删除限流桶，不在登录或second_company再次换密钥，保留同案例共享IP额度、邮箱间隔和验证码绑定。锁序观测仅有限放行精确两条超时SQL，并要求顺序/SET参数；任意其他首SQL即中断，仍要求唯一首业务SQL是AuthorityBarrier FOR UPDATE。597/session75512修订后实际terminal exit0：22 passed、29 warnings、45.98s；包含2只读应用浏览器、1联系人router-only浏览器、6锁序参数、1身份重绑、8两成员拒绝事务、1邮箱HTTP及3真实额度/冷却规格。两个独立案例各30挑战/第31次429、桶count30/无邮件事件；同账户即时重发仍429。22项不是广覆盖2503全部重跑；未执行的2187项及广覆盖中未选入这22项的通过项未在夹具修订后重跑，不累计22+293。独立风险差异源码复核无新增具体P1/P2，不认证运行或整体完成。

完整历史迁移126、全部writer/旧自动ReceiptIntent执行身份与接入、真实库存/价格/供应商/SMTP/存储、完整双端64T、生产发布与恢复门禁仍OPEN。执行身份政策尚未得到人类答复，不默认created_by或接旧worker。P0仅本地PI与ReceiptIntent草稿，无供应商推送、预占或出库。以下章节按各历史时点阅读，不累计历次测试数量。

## v1.71 只读能力的真实API与UI对应

fresh587/session83971实际terminal exit0：11 passed、133 warnings、141.93s；4项实际应用浏览器、2项实际main API回归、2项仅挂载router的能力HTTP回归及3项诊断。两个新增只读参数各4组、开通8组、原交易18组有限浏览器场景，不能相加称34项测试或64T全部通过。

配置通过实际PATCH /api/portal/admin/v1/customers/{id}及If-Match；session输出有效place_order与view_price。目录和详情API直接核unit_price字段是否存在，再由实际商品弹窗核DOM。CollectionView.show使用已加载目录投影，不发detail GET，不将该GET冒称UI行为。手工POST /quotes带Origin/CSRF并保持真实403 ACTION_FORBIDDEN。

方舟身份/负责人/商品和上游为隔离前提，真实main/JWT/OTP/独占MySQL及已构建Vue受测；只读配置通过实际方舟API，非新增配置UI验收。新只读浏览器未植入恢复marker或打开历史Requests，这两项保护仅定向源码核对，不能冒称已以只读身份做浏览器复验。完整历史迁移126、全部writer/旧自动ReceiptIntent执行主体与接入、真实库存/价格/供应商/SMTP/存储、全部双端64T及生产门禁仍OPEN。自动回款主体政策已集中async提问，尚未答复，不默认created_by或接旧worker。P0仍仅本地PI与ReceiptIntent草稿，无推送、预占或出库。 以下章节按历史时点阅读。

最终页首微调后的有限复验：主线程查看587实际320图后，将仅浏览状态标题/说明改为Your collection及浏览说明；browsingOnly明确排除pending和receipt，不覆盖旧回执或未知提交页首。最终build34模块/561ms实际exit0，fresh588/session88178实际terminal exit0：2 passed、22 warnings、31.86s，两个只读价格参数各三宽新增h1阳性及原API/DOM/财务断言通过。587的11项是页首微调前联合回归；其余9项未在标题微调后重跑，不能合计13项或称最终全11重跑。独立只读复核确认新computed与该证据拆分，不代跑认证日志。

## v1.70 普通OTP登录与恢复后报价

fresh585/session54143已实际terminal exit0：7 passed、131 warnings、135.91s；2项浏览器、2项实际API回归与3项诊断。新开通浏览器8组、原交易18组有限场景，业务API拦截均0；不相加称26项测试或全部64T通过。

实际英文普通登录发送purpose=login且不带invitation_token，通过真实bootstrap/challenge/verify与session/catalog；严格只读broker仅允许本案例由真实已消费邀请建立的active、verified账号与原customer/site/assignment/identity/owner/member绑定，不扩成任意账号读取。新quote使用新会话CSRF和Origin；独立旧cookie上下文仍401。

本轮仅扩展四份测试/取证辅助，产品API、模型、角色及双端构建不变，原交易浏览器字节不变。方舟身份/归属/标准SKU为隔离前置数据；实际门户授权与采购账号来自服务。报价通过实际HTTP，非新增报价UI验收。上游及邮箱取证受控，非SMTP送达或生产认证。完整历史迁移126、全部writer/旧自动ReceiptIntent主体与接入、真实库存/价格/供应商/邮件/存储、完整双端64T与生产门禁仍OPEN。P0仅本地PI和ReceiptIntent草稿，不推送、预占或出库。 以下章节按历史时点阅读。

## v1.69 开通及商品授权的实际接口验证

中文UI实际调用onboarding/customers与标准商品候选、POST /api/portal/admin/v1/customers（201）、PATCH客户启用及PATCH商品授权。创建回执核对canonical_customer_id/负责人/身份与授权商品；更新发送当前If-Match、原因和明确确认，不能静默覆盖。另一个具有操作权限的业务员对目标授权读取/修改实际404。

新增浏览器的直接客户POST /api/portal/v1/quotes必须同时带真实Origin和X-Portal-CSRF。582失败源于驱动漏传Origin；修正驱动后583通过，未移除产品校验。API回归与原交易浏览器仍各自独立运行。

本轮目标客户的方舟身份、有效负责人和标准商品仍为隔离前置数据；门户授权、商品授权、邀请及采购账号由实际服务创建。邮件通过实际加密outbox的严格只读取证代理，不证明SMTP发送/送达。报价创建通过真实HTTP，未新增报价UI验收；恢复商品授权不复活已撤销会话，未证明新OTP登录后的恢复目录。完整历史迁移126、全部writer、旧自动ReceiptIntent执行主体与接入、真实库存/价格/供应商/SMTP/存储、完整双端64T与生产发布仍OPEN。P0只生成本地PI与ReceiptIntent草稿；不推送、预占或出库。

## v1.62 当前客户原动作回执查询

`GET /api/portal/v1/orders/{request_id}/action-receipt`，Query为action（cancel/accept_proposal/reject_proposal/accept_pi/reject_pi）、payload_hash（小写64hex）；cancel禁止revision_id/proposal_hash，其余二者必需且分别UUID/小写64hex。严格模型拒绝多余字段、错动作/类型/组合，固定422/INVALID_INPUT不回显输入；不需要CSRF/If-Match，不接受正文、reason、员工token代替客户cookie。当前代理入口与customer authenticate均生效；current cancel/accept/reject能力（含下单与价格能力）在查原回执前重新检查。权限减为只读后普通订单GET可用，不因此能取原动作回执。

返回ok(data)：`{found,command,receipt?}`。command恰含request_id、action、payload_hash及提案时revision_id/proposal_hash；found=true时receipt保留原result_reference_json，并单列current_state/row_version；PI增加当前amendment_state四枚举current/withdrawn/pending_customer/accepted，PI原回执无status。found=false不附receipt，也不证明尚未执行；服务端待提交事务、回滚及提交后不同正文等都须保持客户端unknown，不授权创建新动作。

以当前CustomerAccess限定OrderRequest，Revision须属于该单且kind匹配。自然键沿既有POST：cancel/cancel；提案accept/(rev:proposalhash)、reject_proposal/rev；PI pi_accepted/(rev:proposalhash)、pi_rejected/rev。要求保存的payload_hash匹配，revision.content_hash亦匹配；错误摘要只found=false，其他订单/修订返回404。原账号并非新授权边界，同公司另一当前授权联系人沿既有POST回放范围也能核原命令，UI只说Original action，不宣称查阅者就是发起人。

独立fresh Session边界拒绝已有事务/dirty/new/deleted状态，避免查询commit夹带调用者改动。统一当前authority屏障先于OrderRequest、Revision、CommandReceipt及PI amendment锁读；单事务快照与current-state响应一致。唯一允许DML为认证会话idle续期；无新表、无新商业回执、无提案/PI/库存/出库/供应商业务执行。查询允许在新写入禁用时读取已记录原回执；SQL/提交异常固定安全503并回滚。所有结果和拒绝沿PortalRoute no-store/no-cache。

摘要算法：`SHA256(UTF8(JSON({hash_schema:1,payload:body})))`，实际Python content_hash排序键/紧凑分隔/ensure_ascii=False；此处正文仅单字段proposal_hash或reason。客户端在发送/hash之前剥理由首尾JS空白及NEL，保留内部空白/字符；非法孤立surrogate在POST前拒绝，不做NFKC或改变内部内容。四向量来自实际Python ReasonInput.model_dump/content_hash，不能用同源JS自证兼容。

## 当前契约：原确认回执与风险摘要（v1.56）

不新增客户自行出库端点。既有confirm-outbound、reconcile-outbound原version/reason与ok(data)保持，没有新增服务端命令键。当前权限/原实际Invoice财务scope、原金融与目标/journal/proof重验保持；核对只GET原供应商单，无供应商POST。

outbound.confirmation仍仅安全八字段（state、requires_review、blocks_confirmation、in_progress、attempt_count、unresolved_count、sent_rounds、message）。普通GET只读、private/no-store，不创建proof/FINISH，也不证明旧请求未执行。缺摘要、active/unresolved/legacy/invalid/regression失败关闭。

前端确认/核对使用共享恢复请求选项，401/403/404在当前组件隐藏内容并保留原命令，不自动跳转丢失恢复。未知、错目标、同旧版本或不安全200回执均保持原确认；只有显式确认/核对返回完全同一Invoice/Settlement/Outbound/remote_id且版本高于原命令和本次提交版本、状态/摘要一致安全时才清槽。不是任意HTTP200或普通GET的none/resolved即可清槽。删除槽失败继续保守阻断。

成功核对已提交的版本推进可围栏尚未START的旧确认请求；已有4个HTTP竞争实测。该事实不外推到未持久在途FACT、全部worker/真实供应商或旧确认接口稳定幂等。

## 实施增量：confirm-outbound 接口（v1.54）

POST /api/shipments/{identity}/confirm-outbound 沿用 SettlementAction 的原 version/reason 和 ok(data) 信封，成功返回当前发货结算 DTO。当前 shipment:write 和实际 Invoice 财务范围必需；不新增客户端 attempt token，不把旧 body 重放称为稳定幂等回执。重复/变更版本先 GET 原结算，未知不能换目标或再次确认。

403 为当前主体停用/撤权，404 为原对象不存在或无财务范围，409 为当前版本/关联/lease 或业务条件冲突；技术取证/token/数据库结果不可确认为固定 503。成功与依赖/验证/异常响应使用 private, no-store；不回显供应商响应、凭证、SQL 或私密输入。可读取完整有效证据后的显式业务不满足与坏形状技术错误分别处理。

内部只向冻结原 outbound ID 发送 status=2，保原 line ID、成本/数量/费用/载荷。只有明确鉴权拒绝可至多重试一次；第二轮重新取 token、当前授权/绑定并持久 SEND。超时、错 ID、布尔 ID、缺 ID、坏形状或其他不明结果不能进入第二 POST。显式拒绝仍需完整活动原待出库单回读才允许恢复待确认。

结果已发但当前失权/归属或执行权变化：保原 FACT，拒绝商业状态应用。新确认事实恢复和 GET 风险摘要仍为待实现契约；普通 GET 当前 DTO 不充当 durable FINISH 或“可以再次发送”的证明。

## 实施增量：原出库核对接口（v1.53）

POST /api/shipments/{id}/reconcile-outbound 使用原 SettlementRemoteReview（version、reason、可选 remote_id），返回 ok 信封的当前 Settlement DTO。手工仅原 uncertain/failed/verifying 且未绑定其他 ID；已知 ID 刷新不会改号。当前动作/范围见01，数量、编号、费用、金额保持，无供应商 POST。

正常、依赖401/403/404及固定422均 private,no-store/Pragma。坏本地 ID/版本/全关联及手工合法不匹配409；远端坏形状、空白币种、缺回款手续费或实到账金额、技术故障为固定503，不能当不存在或业务不匹配写入。已知原单合法身份/数量不匹配则沿原规则隔离 uncertain，保留 ID。

响应 outbound 使用 last_error 字段。参与回款失效且原出库已核实：balance=null 与固定 balance_error；客户端显示“待核对”。其余正常原余额结构保持。无稳定命令键；提交未知先 GET 原出库状态/版本/审计，不能换 ID 或盲重发。该入口每次成功使原 Settlement.version 和 outbound.version 手工各+2、已知各+1；旧 body.version 不可再次提交。version 变化和 GET 不是唯一命令回执。

## 实施增量：原运费核对与绑定（v1.52）

POST /api/shipments/{id}/reconcile-freight 保持 SettlementRemoteReview(version、reason、可选 remote_id) 和 ok/current Settlement DTO。始终当前 shipment:write＋原实际 Invoice 财务范围；仅 body 提供 remote_id 时追加当前 shipment:admin。手工绑定仅原 uncertain/verifying/failed，已有不同 ID 冲突；已知 ID 刷新保留原隔离规则。无 ID 时提示先核对原单，禁止创建。

原版本/完整关联变化、原 ID 不规范及手工远端不匹配为 409；当前动作/管理权不足 403、范围不可见 404。远端详情/活动列表不完整、技术错误和数据库结果不明固定 503，不改成 inactive 或写入隔离状态，不回显 provider/SQL。成功、依赖及固定422 private, no-store/Pragma。合法但不活动/不匹配的已知原 ID 刷新返回200，保原 ID并设uncertain及固定错误说明；手工同证据拒绝，无新增金额/编号。

无稳定 command key。未知结果先 GET 原目标状态/ID/version 和审计；Settlement.version 不变不能证明动作未执行。已知 ID 刷新是可重复观察，重发可能再增目标 version/审计，不宣称原键唯一回放；手工已成功 bound 后旧请求不可再次绑定。原核对不新增 ready 条件。其他出库核对/确认与执行器不在此局部契约范围。

## 实施增量：原运费与出库失败重试（v1.51）

员工接口 POST /api/shipments/{id}/retry-freight、POST /api/shipments/{id}/retry-outbound 使用既有 SettlementAction body（version、reason），返回 ok 信封的当前 Settlement DTO。始终当前 shipment:write 和原实际 Invoice 财务范围；并非客户前缀 API，也不新增权限动作或 body 字段。预售主单、原主运费为零及原 active 规则保持；仅原目标明确 failed、无远端 ID，原编号/冻结载荷有效及对应原结算状态可以重新排队，uncertain/sending/已绑定不能按此流程重发。

当前停用/缺动作 403、范围不可见 404，原版本/关联变化及当前授权后查到同名运费或同 serial 出库为 409。坏形状、列表不完整/变化、供应商技术错误和数据库结果不明固定 503，不泄露 provider/SQL 细节，也不能降为“不存在”。所有正常、依赖错误及固定 422 均 private, no-store 和 Pragma: no-cache。

没有稳定 command key。提交结果不明先 GET 原结算核对原状态、版本及审计，不能自动重发、改编号或把旧版本 409 当原提交失败。两个接口只重新排队本地原任务，无供应商 POST；其他确认/核对入口和投递执行器仍待各自协议验证。

## 实施增量：原发货提交核对（v1.50）

POST /api/invoices/{id}/shipment-settlements/submission-status沿用ShipmentCreate严格body，不接受缩减key-only查询。始终要求当前invoice:write+shipment:write及原实际Invoice财务scope；仅含payment时额外要求receipt:write；与原create replay共用原actor、完整hash、quote_hash、Invoice URL和实际历史关联，不应用新创建ready/余额/文件条件遮原回执。

ok信封data包含state=found|not_found、request_key、invoice{id,invoice_no,currency,items[{id,product_name,model,color,length,quantity=原请求数量}]}。仅found有settlement原当前describe DTO加request_key/quote_hash。客户端核对原invoice/key、items唯一id/数量，found必须核id/version/单号/state/对象quote及原hash；不一致保守冻结。原创建200成功同步增加request_key/quote_hash。

not_found只观察，原POST可能锁外取证或仍执行，不能证明失败/取消，也不能换键创建。该入口无商业commit/金融DML/外部IO/文件取证，finally rollback放锁。401/403/404/409遵守原权限/范围/冲突语义，技术失败503不能改not_found；422固定原发货参数提示，不回显备注/金额/附件input。成功、依赖及校验错误均Cache-Control: private, no-store和Pragma: no-cache。其他发货执行接口尚未迁移不据此关闭。

## 通用协议

以下路径定义门户目标 API 契约；文末带日期的实施增量补充本地接入边界，不表示已部署或已完成真实联调。客户前缀 `/api/portal/v1`，管理前缀 `/api/portal/admin/v1`。默认 Content-Type application/json，未知字段拒绝；外部客户请求体不能传 employee、customer、sales、price、amount、currency 等权威字段；管理端仅接受各接口下文明确允许的配置和费用字段。下文标记为服务器输出的字段不接受回写。

成功沿用 `ok()` 信封，HTTP 状态和 code 一致：首次创建 201、接受异步通知 202、读/回放 200。错误使用同形信封，不能把异常放在 HTTP 200。

```json
{
  "code": 409,
  "message": "The quote has changed. Please review your selection.",
  "data": {
    "error_code": "QUOTE_CHANGED",
    "trace_id": "trace-example",
    "retryable": false,
    "issues": [{"field": "items[0].quantity", "code": "STOCK_CHANGED"}]
  }
}
```

客户 message 英文、管理端中文，客户端按 error_code 显示稳定操作建议。金额字符串；ID 字符串；时间 RFC3339 `+08:00`；日期 YYYY-MM-DD。路径 ID 格式先校验，再鉴权和查范围，不能因报错差异透露对象存在。

列表 `page>=1`、`1<=page_size<=100`，默认 20；固定 `submitted_at DESC,id DESC`。响应 data 包含 items/total/page/page_size，total 在相同范围过滤后计算。筛选/排序字段白名单；P0 无任意 SQL 字段、无任意嵌套过滤。

登录后客户写请求必带 Cookie、精确 Origin、X-Portal-CSRF；管理端使用员工 Bearer 并实时 DB 鉴权。`If-Match: "<row_version>"` 用于所有更新、提案、接受、审批、启停、映射发布；缺失 428。新动作版本过期 409；已成功同命令先按当前权限回放持久回执，再跳过新动作的版本/有效期校验，顺序以交易文档为准。创建订单和邀请必带 `Idempotency-Key` UUID；业务操作不能只靠按钮禁用去重。后续 PI 提案/接受/发布均以 request.row_version 作为 If-Match；pi_amendments.row_version 是服务器内部额外一致性校验，不让客户端猜两个版本。

## 认证接口

| 方法及客户路径 | 请求 | 响应 / 特殊校验 |
| --- | --- | --- |
| GET `/auth/bootstrap` | 无 | 200，预登录 nonce + CSRF；设置短期预登录 Cookie；no-store |
| POST `/auth/challenges` | email、purpose=login/activate；activate 另传 invitation_token | 202，challenge_id、expires_in=PORTAL_OTP_MINUTES×60（默认600）、resend_after=60；不存在/禁用邮箱同结构，伪 challenge 不发送邮件 |
| POST `/auth/verify` | challenge_id、code 六位字符串 | 200，成功 Set-Cookie 正式会话、移除预登录 Cookie；返回 me 与 csrf_token；失败统一 AUTH_FAILED |
| POST `/auth/logout` | 空对象 | 200；撤销会话。已无效会话可幂等清 Cookie，但仍检查 Origin |
| GET `/session` | Cookie | 200，me、capabilities、csrf_token；无效会话 401 |

验证码HMAC绑定账号、成员、客户访问标识及三类授权版本；兑换时以新鲜权限重算，改绑或版本变化使旧码失效。邀请激活与登录共用 verify，但 purpose 来自服务器 challenge，不接受客户端切换。邀请令牌与 challenge 绑定，verify 成功时同事务消费 invitation 并激活 membership；已消费/撤销/过期邀请不激活。邮件打开 GET 不改变状态。

`me` 输出白名单：account_public_id、company_display_name、contact_display_name、sales_contact（对外授权联系信息）、currency、language、capabilities(view_catalog/view_price/place_order)。内部 canonical ID、OKKI ID、员工角色/权限列表、其他联系人均不下发。

预登录 CSRF 以 bootstrap Cookie 对应的服务端 nonce/TTL 验证；不能仅把 body 中 nonce 原样相信。登录与同源保护同时限频，IP 必须来自受信反代覆盖的头，直连后端不得允许伪造 X-Real-IP。

## 目录与报价

| 方法及客户路径 | 参数 | 返回 |
| --- | --- | --- |
| GET `/catalog` | keyword<=100；category；in_stock_only；page/page_size；sort=curated/name | 授权商品卡片，过滤后的分类/facet/count |
| GET `/catalog/families` | 当前客户目录权限 | 只统计已授权且已发布的可见成员。配件族按原顺序返回裁剪后的 `option_axes`、去重颜色数和销售单位列表 |
| GET `/catalog/families/{code}` | 启用且有可见成员的族编码 | 按实际商品返回 `variants`。配件按 `option_values` 和颜色定位商品，不从选项拼出未授权组合 |
| GET `/catalog/{item_id}` | 当前授权目录中的 item_id | 该系列/颜色的允许规格、标准单位的展示、价格/库存状态 |
| POST `/quotes` | items、delivery、customer_po、remark | 创建客户绑定 quote，201；过期/失效目录返回明确错误 |
| GET `/quotes/{quote_id}` | 仅创建该 quote 的账号 | 不可变报价预览与到期时间；不重新计算覆盖 |

目录 item 字段包括 item_id、model_name、color_name、customer_sku nullable、length_display、weight_display、sale_unit、image_url（本站受控资源）、availability=available/unavailable/unknown、inventory_observed_at、min_order_qty、step_qty、unit_price nullable、currency。已按规格归类的配件返回空字符串长度和重量，按商品销售单位下单。无 view_price 时不返回 unit_price、价格区间或价格排序功能。库存展示用 `stock_display` 分档。目录与产品族库存刷新里的 `max_order_qty` 仅向有下单及价格权限的客户返回，按下文购物车规则分档。归类、近景筛选、图片权限和错误条件见[产品族与色块库](../../api-reference.md#客户下单门户产品族与色块库2026-10-19)。

请求结构：

```json
{
  "items": [{"item_id": "5e43af74-05ea-4ed5-8b59-9ab44f602089", "quantity": 3}],
  "delivery": {
    "contact_name": "Olivia Martin", "phone": "+44 20 0000 0000",
    "address_line1": "24 Example Street", "address_line2": "",
    "city": "London", "region": "", "postal_code": "SW1A 1AA", "country_code": "GB"
  },
  "customer_po": "AUTUMN-2026", "remark": "Please review shade pairing."
}
```

限制：items 1..100，quantity 严格整数 1..10000；前台重复添加同一 item_id 合并为一行；接口只接受每个标准 SKU 一行。客户重复 item_id 或标准 SKU 直接 422，服务端按该行的 SKU 总量核验库存、MOQ 与 step；同站目录的标准 SKU 唯一约束禁止通过多个 item_id 拆分总量。contact_name 1..100，phone 3..40，address_line1 1..200，line2 0..200，city/region 0..100，postal_code 0..32，country_code ISO 两位白名单；city/邮编按国家规则校验，不全球强制存在邮编。PO<=80，remark<=1000。未知字段 422，特殊字符只按纯文本处理。

响应核心字段：quote_id、expires_at、content_hash、currency=USD、items（line_key、item_id、display_snapshot、quantity、min_order_qty、step_qty、unit_price、discount_amount、line_amount）、product_amount、fees(status=pending, shipping_amount=null, packaging_amount=null, surcharge_amount=null)、total_amount=null、payment_terms_snapshot、inventory_observed_at。content_hash 为服务器报价与交付快照的摘要，不是浏览器生成的信任凭证。

报价时间持久化契约：现有MySQL DATETIME为秒精度，expires_at必须在计算content_hash前规范到秒；不能对Python微秒值计算摘要后再让数据库截断。GET保留原始报价证据，now>=expires_at时展示expired，不通过重算延长有效期。

## 订单请求接口

| 方法及客户路径 | 请求 | 正常响应及前置条件 |
| --- | --- | --- |
| POST `/orders` | quote_id、quote_content_hash、customer_po、remark；Idempotency-Key | 201 首次，200 replay；订单内容从 quote 快照取得；重复 PO/remark 要与 quote 一致，否则重新报价 |
| GET `/orders/by-key/{key}` | key + 当前账号 | 200 原订单；无记录 404。只回查当前 account/access 命名空间 |
| GET `/orders` | status 白名单、page/page_size | 公司授权范围内请求，金额按 view_price 裁剪 |
| GET `/orders/{request_id}` | 当前账号范围 | 精简订单、当前有效提案、快照、customer_safe_timeline、可用动作 |
| POST `/orders/{id}/cancel` | If-Match、reason<=500 | 200，submitted/awaiting_customer/ready_for_review 可取消；已建 PI 409 |
| POST `/orders/{id}/proposals/{revision_id}/accept` | proposal_hash；If-Match | 200；新接受须当前且未过期；首次提案→ready_for_review，pi_amendment→后续 accepted，主请求仍 invoice_created |
| POST `/orders/{id}/proposals/{revision_id}/reject` | reason 1..500；If-Match | 200；首次提案回到 submitted，PI 后续提案转 withdrawn，均保留被拒修订 |
| POST `/orders/{id}/reorder-quote` | 空对象或选定 line_key 集合 | 201 新报价或 409 差异清单；不得沿用旧价格/授权 |
| GET `/orders/{id}/pi` | 当前账号 view_price + 有效 published PI | 200 受控 PDF 流；无发布/待再确认 409；越权 404 |

创建成功示例：

```json
{
  "code": 201, "message": "Order request received.",
  "data": {
    "request_id": "95ee5b94-086c-4bcb-90ed-caa0c09391e0",
    "request_no": "POR-20260930-000123", "status": "submitted",
    "row_version": 1, "replayed": false,
    "product_amount": "105.81", "total_amount": null,
    "fees_status": "pending", "inventory_reserved": false
  }
}
```

请求号由服务器唯一序列/事务安全生成；日期按北京时间。示例数字不作为算法测试向量。账号有下单权限才可创建 quote/orders；权限撤销后回查不能绕过读取控制，但管理员仍可处理既有记录。

accept/reject/cancel/reorder-quote 同样要求当前 can_order AND can_view_price；仅保留查看权限时 403。详情内 proposal 固定返回 revision_id、kind、content_hash、expires_at、payment_terms_snapshot、前后差异、金额/地址、bound_invoice_document_version（后续修订才有），不下发内部 authority_versions。已成功回放返回 original_receipt（对象 ID、首次操作时间、结果引用）、replayed=true、current_state；前端不得把历史成功回执当作当前可支付状态。

订单详情禁止返回内部备注、成本、提成、银行凭据、员工权限、错误堆栈、其他客户报价或身份候选。`allowed_actions` 是前端便利字段，服务端每个动作仍校验。

## 管理端客户与映射

管理路径前缀省略。所有 `access_id` 先受员工范围控制；创建客户授权只能 portal_access:admin，且核对当前 CustomerAssignment 和唯一外部身份。只读管理列表不能借参数 `owner=all` 自动扩大权限。非super_admin的功能权限不授予跨业务员范围；读取与写入均核对当前有效primary归属和门户快照一致，review_required先失败关闭。普通更新不能将review_required变为suspended再启用，只有显式复核命令可解除。

| 方法及管理路径 | 权限 | 请求 / 结果 |
| --- | --- | --- |
| GET `/customers` | portal_access:read + scope | keyword、status、分页；仅合法范围，不能套公海客户默认查询 |
| GET `/catalog` | portal_site:admin | 当前站点标准商品管理列表，page/page_size、status=draft/published/disabled；不等于客户可见授权集合 |
| POST `/catalog/import` | portal_site:admin | If-Match 新建为0、重新导入为当前商品版本；精确 product_id/sku_id/product_kind 和销售配置；只存草稿 |
| PATCH `/catalog/{item_id}` | portal_site:admin | If-Match、销售配置和status；发布前再次读取标准源核对指纹；不接受改写标准属性/价格 |
| GET `/customers/{access_id}` | portal_access:read + scope | 授权详情、目录与分页账号/最近邀请摘要；无令牌或密文 |
| POST `/customers` | portal_access:admin | canonical_customer_id、assignment_id、okki_identity_id、binding_fingerprint、catalog_item_ids、能力；201 access 草稿 |
| PATCH `/customers/{access_id}` | portal_access:admin | If-Match、status、capabilities、reason；catalog_item_ids省略或null保留原授权，显式[]撤销全部，非空仅接受当前已发布的同站点商品；禁止直接 patch 归属/外部 ID |
| POST `/customers/{access_id}/transfer` | portal_access:admin | 新 assignment_id、待审核请求 ID 列表、历史读取决策、review_fingerprint、reason、If-Match；事务输出影响清单 |
| POST `/customers/{access_id}/rebind` | portal_access:admin | 明确审核后的 identity_id、review_fingerprint、reason、If-Match；旧会话/报价失效，既有订单不重写 |
| POST `/customers/{access_id}/invitations` | portal_access:admin | email、contact_name、Idempotency-Key；201 草稿/发送事件 ID，不回传明文邀请 token |
| POST `/invitations/{id}/revoke` | portal_access:admin + scope | If-Match、reason；撤销邀请；账号已激活时应单独停用 |
| PATCH `/accounts/{id}` | portal_access:admin + scope | status=active/disabled/invited、If-Match、reason；停用提升版本与撤会话；invited仅恢复已停用且未验证邮箱的账号，须重新邀请 |
| GET `/customers/{access_id}/mapping` | portal_mapping:read + scope | 当前版本、可映射标准来源、草稿 |
| POST `/customers/{access_id}/mapping/preview` | portal_mapping:write + scope | base_version、entries；200 完整展开效果、冲突和影响 SKU 数；不发布 |
| POST `/customers/{access_id}/mapping/publish` | portal_mapping:write + scope | 同 preview 输入、If-Match；201 新版本；服务器重做校验，不信 preview 结果 |
| GET `/settings` / PATCH `/settings` | portal_site:admin | 配置白名单；PATCH If-Match；不可通过 UI 编辑密钥/任意 URL |

transfer的history_policy=explicit_grant须提供history_days，授权对象是新负责人，只逐单覆盖交接时已存在且未被选中重新指派的记录；remove不新增历史权限。所有旧历史授权撤销。selected pending重置为submitted并清当前接受指针，旧revision和归属快照保留；未选中pending在影响清单中单列。身份与归属同时失效时，可先transfer，仍保留review_required，再rebind；完整复核后进入suspended，须显式启用，不能误开放。

settings首次GET无站点时返回configured=false、row_version=0；首次PATCH要求If-Match:"0"，已有站点仍严格校验实际版本。白名单name/status/reason/policy，域名取部署配置、USD/en固定。policy包含quote_valid_minutes（1..30，默认15）、proposal_valid_hours（1..168且去重，默认[24,48]）、payment_terms（code/display_text/deposit_percent，最多20条）与default_payment_term_code。未配置付款条款不能启用。站点启停撤销旧会话、预登录、未消费OTP；政策修改提升policy_version、失效有效报价，不重写历史交易快照。

`mapping entries`：`kind=sku/model/color`、`source_key`（受控标准键）、`display_value` 1..128、可选 customer_sku 1..64；sku kind 另有 item_id，model/color 用服务端标准维度标识。HTML、控制字符、换行货号拒绝；保留对原文控制字符的检查，并对 Unicode NFKC、trim、合并空白后的最终值重新校验尖括号与长度（名称128、货号64），拒绝全角/小型括号转成标签或规范化扩展后超限。显示文本其余字符按纯文本转义；引号、&及公式前缀可以作为文字，P0不生成CSV或执行公式。精确字段与 snapshot_schema=1 由 mapping schema 定义，禁止把预览 HTML 存库。

P0 不提供任意文件上传、CSV 导出、异步批量导入和全公司模拟登录接口。管理员“预览客户”应使用独立只读预览 endpoint，返回该客户目录投影，页面突出 Preview，不设置客户 Cookie、不允许下单和下载 PI。

### 标准商品导入与发布

上述三个商品管理接口应遵守以下服务端契约；本节不表示实现验收已通过。source_namespace仅取部署配置PORTAL_OKKI_NAMESPACE；请求不能选择任意业务镜像。product_id/sku_id为规范正整数字符串，实际源适配上限为有符号BIGINT。product_kind只能hair/accessory，已存在商品不能改变类别；源标准属性由精确在售SKU读取，不接受客户端standard_json或价格。

销售配置必填display_name/color_name（1–128字）、inventory_unit/sale_unit（1–32字）、conversion_factor/safety_buffer（非负定点字符串，最多8位整数6位小数；conversion_factor必须大于0）、min_qty/step_qty（1–10000的整数；min_qty是step_qty的倍数）和reason。单位与换算系数必须由经营配置核实，不根据商品名猜测。此配置不证明库存镜像新鲜或单位可信，报价仍须核验可信库存观测。

首次导入要求If-Match: "0"；同SKU已存在返回409，客户端按列表查回，不能通过重复新建覆盖。重新导入要求当前商品版本，保留商品public_id，刷新标准快照并退回draft，需要单独发布。发布调用PATCH并要求源指纹/属性仍一致；撤下商品不依赖源镜像可用性。所有操作权限为portal_site:admin，取得授权屏障后重查员工权限，不因员工拥有本人客户而获得全站商品管理权限。

修改/重新导入会递增所有有效授权客户的catalog_version与row_version，使valid报价失效；consumed报价、订单与历史映射快照不重写。读取已发布映射时仅应用当前有效目录中仍存在的标准键，撤下商品的旧映射不阻断其他商品；保留原revision，不自动改写别名。新预览/发布映射仍严格拒绝失效源键。发布商品或修改已发布配置时，事务内校验所有有效授权客户的完整投影，别名/展示规格冲突则整事务回滚。商品、目录版本、报价失效与审计同事务提交或回滚。

## 管理端请求处理

| 方法及管理路径 | 权限 | 契约 |
| --- | --- | --- |
| GET `/orders` / GET `/orders/{id}` | portal_order:read + scope | 范围内分页/详情；显示标准 SKU 与客户快照、地址、PO、备注、报价差异 |
| GET `/orders/summary` | portal_order:read + scope | 同范围统计；必须注册在 `/{id}` 路由之前或明确约束 UUID |
| POST `/orders/{id}/proposals` | portal_order:write + scope | If-Match；items、delivery、fees、payment_terms、valid_for_hours、reason；只限未建票请求，创建新修订并进入 awaiting_customer |
| POST `/orders/{id}/pi-proposals` | 同 approve + scope | If-Match、invoice_document_version、valid_for_hours、reason；从当前 PI 生成不可变 amendment，不接收客户端金额/明细；主请求保持 invoice_created |
| POST `/orders/{id}/reject` | portal_order:write + scope | If-Match、reason；未建票请求可拒绝 |
| POST `/orders/{id}/void-pi` | portal_order:write + invoice:write + 当前客户及原PI scope | If-Match、invoice_document_version、reason；每request唯一local-void命令，完整body入hash，成功回执先于版本/tombstone判断，同键异载荷409；仅已证明未同步且无进行中关联业务的本地PI，保留永久lineage与交易证据 |
| POST `/orders/{id}/approve` | portal_order:write + invoice:write + 当前代办规则 | If-Match、accepted_revision_id；200 返回唯一 PI；不接收金额或任意 sales_user_id |
| POST `/orders/{id}/publish-pi` | 同 approve + scope | invoice_document_version、accepted_revision_id、If-Match；用于受控后续版本发布，逐项对比快照 |
| GET `/orders/{id}/audit` | portal_order:read + scope | 脱敏审计，不返回安全令牌或底层全请求 |
| POST `/customers/{access_id}/preview` | portal_mapping:read + scope | 只读已发布目录投影或映射草稿预览；不建立客户登录态 |

proposal 中金额由服务器计算。P0 业务员可填写 shipping/packaging/surcharge（两位非负字符串和原因），商品单价仍来自服务端当前合同价；手工改价、任意折扣不是 P0 公开能力。要新增则需独立权限与客户确认。

首次 proposal 输入：items 同 quote 的 item_id/quantity；delivery 同 quote；fees 包含 shipping_amount、packaging_amount、surcharge_amount（均必填两位非负字符串，明确零才用 0.00），surcharge_name（非零时 1..100 字）；payment_terms 为站点受控 code；valid_for_hours 取站点允许集合（工程初值 [24,48]）；reason 1..500 字。付款展示文案和 deposit_percent 由服务器解析成固定快照。输出完整 revision、expires_at、content_hash、row_version 和差异；不让员工上传任意价格引用或付款 JSON。

pi-proposals 的付款/费用/行内容从锁定 invoice 编辑版本读取；若内部资料不能完整还原付款快照，返回 CUSTOMER_ACCEPTANCE_REQUIRED 并要求内部补齐，不能猜默认。相同 PI 版本可在旧提案过期后生成新 revision；同一 request 只保留一个 active amendment。

publish-pi 只能发布源 request 对应 invoice，且受控修订已接受、币种/标准商品/数量/价格/费用/交付一致，invoice 校验通过；缺任何条件返回 409。它不是把任意内部 invoice ID 授权给客户的接口。

## 错误码与恢复动作

| HTTP | error_code | 客户端行为 |
| --- | --- | --- |
| 400/422 | INVALID_INPUT / DUPLICATE_ITEM / UNSUPPORTED_CURRENCY | 显示字段错误，不盲重试 |
| 401 | AUTH_REQUIRED / SESSION_REVOKED / AUTH_FAILED | 清私密内存，重新登录；不丢失已发送请求的原键 |
| 403 | ACTION_FORBIDDEN / CSRF_REJECTED | 不重试写入；不显示其他客户数据 |
| 404 | RESOURCE_NOT_FOUND | 通用不可访问，不暴露其他对象存在 |
| 409 | VERSION_CONFLICT / IDEMPOTENCY_CONFLICT / QUOTE_ALREADY_CONSUMED | 拉取当前获准版本；不得覆盖或换键重放原意图 |
| 409 | QUOTE_EXPIRED / QUOTE_CHANGED / STOCK_CHANGED | 重新预检并显示差异，客户明确确认 |
| 409 | IDENTITY_REVIEW_REQUIRED / ASSIGNMENT_CHANGED | 暂停下单，管理员复核 |
| 409 | PROPOSAL_SUPERSEDED / PROPOSAL_EXPIRED / CUSTOMER_ACCEPTANCE_REQUIRED | 展示当前提案与下一步 |
| 409 | INVOICE_ALREADY_CREATED / PI_REVISION_PENDING / CONVERSION_TOMBSTONED | 返回可见原请求结果或转受控处理，禁止重建 |
| 428 | VERSION_REQUIRED | 客户端补齐 If-Match；服务端不猜默认版本 |
| 429 | RATE_LIMITED | 尊重 Retry-After，保持原请求键 |
| 503 | INVENTORY_UNAVAILABLE / PRICE_UNAVAILABLE / SERVICE_UNAVAILABLE | 不显示假库存/0价；只读可重试，写请求先回查 |
| 503 | TRANSACTION_BUSY | 参与门户授权的事务发生受控 MySQL 行锁超时；no-store，retryable=true。已发写请求先按原命令身份核对，允许重试时仍用原键、原 body，不自动换键 |

任何 5xx、代理超时或连接断开都不能判断业务未执行；已发写请求先按原 ID/key 查询。客户端展示“结果确认中”，不自动新建订单。所有错误中的 issue/item ID 必须经过当前客户目录过滤，不能泄露隐藏 SKU。

报价行的 `min_order_qty`、`step_qty` 和 `max_order_qty` 来自已校验摘要的不可变库存快照，供客户编辑数量。上限按购物车规则分档，缺少记录时为 `null`。提交仍重查当前规则。复购前端可直接用报价快照构建新选择。公共响应不返回源库存数量、换算系数或内部身份。

### 员工审核上下文（2026-10-03 实现增量）

`GET /api/portal/admin/v1/orders/{request_id}/review` 同时要求当前 `portal_order:read`、`portal_order:write` 与对象 can_act_for，校验站点/客户绑定；跨范围404。响应 data 为 order、customer、standard_lines、available_actions、policy。customer含字符串customer_id/okki_company_id/sales_user_id及company_name；standard_lines按line_key关联商品客户快照，含product_kind、字符串product_id/sku_id、standard白名单。该额外身份/标准商品证据仅给已授权员工，不能加入客户订单投影。

available_actions目前为propose/approve/reject提示；每次写入仍独立校验，不接受客户端动作提示作为授权。policy仅提供payment_terms、proposal_valid_hours、default_payment_term_code，不读取库存可用量。新approve在持久成功回执分支之后要求PORTAL_INVOICE_ENABLED，关闭返回503 SERVICE_UNAVAILABLE，已完成回放不再创建票据。

### 员工原 PI 审核上下文（2026-10-03 实现增量）

GET `/api/portal/admin/v1/orders/{request_id}/pi-review` 要求当前portal_order:read/write、invoice:write及当前客户负责人/原PI业务员的can_act_for。返回request_id/request_no/row_version、字符串invoice_id、invoice_document_version、invoice_status/amendment_status、customer、current_invoice、last_published、proposal、available_actions、blocked_reasons、policy.proposal_valid_hours。

current_invoice按员工白名单读取当前发票商业抬头/商品/金额/地址；last_published保留最近发布revision，额外商业抬头和版本来自对应Publication（snapshot_hash完整验证），不得用live回填；proposal是仍有效绑定的客户修订证据。动作值propose_pi/publish_pi/void_pi只提示当前可尝试操作，不替代POST授权、If-Match及证据校验。无库存/价格源读取，无新建发票副作用。政策不可用时明确原因并移除发送/发布；本地作废仍按原业务限制判定。


### 客户访问更新的目录保留语义（2026-10-03 实现增量）

访问启停/能力调整不需要重发商品列表。catalog_item_ids省略或null时不重新校验目录、不修改grants或catalog_version；访问row_version/auth_version仍递增并撤销该公司的旧会话。这样已下架商品不会阻止管理员暂停访问，且不会默默撤销以后复核所需的授权记录。显式[]才撤销全部商品，显式非空仍验证发布状态和同站点。保存客户访问仍受当前员工权限、归属、If-Match及review_required门禁约束；启用继续验证客户绑定。保留disabled商品grant不让客户看到该商品，读取/报价仍按当前published状态过滤。

邀请成功响应表示创建回执与邮件事件入队，不表示送达或激活。未知结果保留原Idempotency-Key和原body重试，不以GET读取后更换键；账号/访问PATCH与邀请revoke只有版本保护，未知结果不自动重发。前端可重新读取当前客户状态，但必须明确这不是原操作成功回执，不能显示保存成功。


### 映射完整冲突预览（2026-10-03 实现增量）

`POST /customers/{access_id}/mapping/preview`返回access_id/base_version/row_version/items/affected_sku_count，并新增valid布尔值和conflicts数组。标准来源有效、字段合法但存在展示歧义时仍返回200、valid=false和全部冲突；每项含code（COLOR_AMBIGUOUS、SPEC_AMBIGUOUS、CUSTOMER_SKU_DUPLICATE）及item_ids（首次冲突规格与当前规格的两个ID），仅引用当前员工范围中已授权且published的商品。数量为整个展开目录的规格数，不是仅修改的行数。未知/失效来源、非法标签和过期base_version仍按既有错误码拒绝，不返回越权对象。

客户端不能因HTTP200即允许发布，须valid=true、conflicts为空并由操作者确认当前预览。预览不创建revision、审计或报价失效记录。publish保持独立校验：要求当前access.row_version的If-Match及mapping base_version，重新从标准目录展开；任何冲突仍返回409 MAPPING_CONFLICT。客户目录投影同样拒绝冲突，错误不带内部冲突item_ids。发布接口没有成功命令回放合同，未知结果不得自动重发；GET读取当前版本只能用于核对，不能当原操作成功回执。


## 客户开通候选与选择证据（2026-10-03 接入增量）

新增 GET `/onboarding/customers`、GET `/onboarding/customers/{canonical_customer_id}`、GET `/onboarding/catalog`，前缀为 `/api/portal/admin/v1`，均要求当前 `portal_access:admin`。客户查询限定当前有效 primary 主负责人，非 super_admin 仅本人；不使用公海读取范围。列表支持 keyword、page、page_size（最多100），名称按字面包含、客户编码精确查询。（2026-11-27 起 `/onboarding/catalog` 不再用 keyword，改为 color/length/weight/grade/color_type 筛选，见 `docs/api-reference.md`。）单客户编号使用十进制字符串并限制 signed BIGINT 范围。

候选返回 canonical_customer_id、assignment_id、sales_user_id/name、公司显示名/编码、唯一已验证 OKKI 公司 identity_id/value、binding_fingerprint、ready、blocked_reasons、existing_access。外部身份解析服从方舟逻辑归属，含 identity 与 source_record 归属覆盖；只接受配置来源下 active/verified/strong/one_to_one 的公司身份。缺失、多义、争议、非法外部值及已有授权均不可新建。已有授权不在当前可读快照时不返回 access ID。

POST `/customers` 必须回传候选的64位十六进制 binding_fingerprint；不得由浏览器根据自由输入生成。服务端在共享授权屏障内重新读取归属与身份并逐项比较；同 identity ID 的公司值原地变化也拒绝旧选择。catalog_item_ids 只含本次明确选择的已发布标准规格，空数组不自动授予整个站点目录；服务端重查发布状态。创建只生成 draft，不创建采购账号、不启用访问、不发送邀请。启用与邀请仍是独立操作。

创建未知结果时浏览器冻结原公司、身份、能力和商品；仅查询已有授权或重试完整原内容。已有授权唯一约束阻止重复创建；返回409不是原请求成功凭证。查询到现有记录只允许查看当前设置，不宣称之前命令成功；未查到不能证明请求未执行。商品选项只暴露公开规格，不返回价格、成本、库存数量或内部来源键。此增量未执行真实环境联调。


## 客户商品授权独立编辑（2026-10-03 接入增量）

GET `/api/portal/admin/v1/customers/{access_id}/catalog` 要求当前 portal_access:read；PATCH 同路径要求 portal_access:admin 和 If-Match。两者独立核对当前主负责人范围与当前站点。GET 返回访问状态/能力/版本及最多5000条已授予商品的安全规格（含已下架状态），不返回价格、成本、库存数量、内部来源键。

PATCH 请求为 catalog_item_ids（必填UUID数组，最多5000、无重复）及 reason；不接受 status/capabilities，不隐式启用草稿。采用完整选择集：[]明确清空；当前已授予的下架项可保留或移除，但新授予/移除后重新授予必须为同站点published商品。普通 CustomerUpdate 的原有非空列表仍要求全部published；需要上述保留语义时使用独立catalog接口。

保存先在共享授权屏障内重查权限、范围与记录版本，review_required拒绝；应用授权后验证全量有效映射，防新增商品引出已有别名歧义，冲突返回MAPPING_CONFLICT并回滚。成功提升row_version/auth_version，授权集合变化时提升catalog_version；撤销现有会话、使valid报价失效，审计增删public ID及原因。客户启停/能力、映射不可变历史、已提交订单和PI快照均不改写。接口无幂等回执，不自动重放PATCH；返回丢失时只能GET核对当前状态。


## 商品导入来源预览与结果恢复（2026-10-03）

以下均要求当前portal_site:admin，限定当前站点及配置来源：

- GET `/api/portal/admin/v1/catalog/source`：product_id、sku_id为规范十进制字符串，product_kind为hair/accessory；返回source标准快照、已有existing_item和expected_version（未导入0）。读取镜像并验证精确有效SKU，不落商品或审计，不推断conversion_factor、安全余量或销售单位。
- POST `/api/portal/admin/v1/catalog/import`新增必填standard_fingerprint（64位十六进制），必须回传source预览值。服务端重新读取来源快照，先比对指纹，后应用单位/标签配置；同ID规格变化报SKU_CHANGED并回滚。If-Match仍核对已有本站记录版本。导入和重新导入均落draft，重新导入会撤下原发布项、失效相关报价，需单独确认再发布。
- GET `/api/portal/admin/v1/catalog/import-status`：按原product_id/sku_id查本站持久记录，返回found/item，不读取镜像。用于导入响应丢失后查询；found仅为当前状态，不能证明原命令成功，未找到也不是请求未执行证明。
- GET `/api/portal/admin/v1/catalog/{item_id}`：按public UUID读取当前商品及版本，不依赖镜像，可用于编辑/未知更新恢复。不存在或其他站点404。
- GET `/api/portal/admin/v1/catalog`新增keyword：名称/颜色按字面包含（转义SQL通配符），product_id/sku_id精确匹配，支持原status与分页。

静态/source/import-status路由先于UUID详情路由登记。查询不提供写入副作用；经营单位仍需B02的真实确认，不能将标准price_unit直接当库存数量单位。新UI应先预览来源并冻结指纹再导入；更换来源必须清除旧预览、换算确认及草稿。未知POST/PATCH不自动重发，仅查询当前记录核对。


## 归属与身份复核上下文（2026-10-03）

GET `/api/portal/admin/v1/customers/{access_id}/binding-review`要求当前portal_access:admin及当前客户范围，返回公司名称、访问版本/状态、当前归属及外部公司绑定、有效主负责人候选、配置来源下已验证强公司身份候选、待交接订单的public ID/编号/状态/版本/服务人、订单总数与含PI订单数、review_fingerprint。不含订单金额、地址、账号秘密。待处理列表最多1000项，pending_total/pending_truncated明确标注；指纹始终覆盖全部订单，不能把截断列表当全部。

普通业务员不因有admin功能权限而获得其他业务员客户范围；上游归属已变或review_required时通常须super_admin完成复核。候选身份遵循方舟逻辑归属，限定配置namespace；变更主负责人首先在方舟客户归属完成，此端点不会创建新归属关系。

POST transfer/rebind新增必填review_fingerprint（64位十六进制）。服务在共享授权屏障、当前员工范围和If-Match通过后重算：包括客户记录/身份状态、当前有效负责人/外部身份选项，以及全部请求ID、版本、状态、服务人和PI关联。任何差异返回REVIEW_CHANGED，无业务写入。选择的assignment_id/identity_id必须属于当前复核选项，不能配同一指纹伪造其他来源或客户的对象；随后仍执行原归属/身份/历史处理校验。

同ID外部公司值或负责人原地修改、复核后新增订单、订单状态变化都会拒绝旧复核。转交只重置明确选中的未建票请求；旧归属快照和PI不重写，历史读取授权继续遵守既有history_policy。重绑/转交仍撤会话/邀请/旧报价，完成后暂停或保留review_required，须另行启用。指纹不是认证凭证，不赋予权限，也不是写入幂等键。


## 提案选品与差异预览契约（2026-10-03）

以下员工接口必须同时具备当前 portal_order:write/read，以及该请求的当前处理范围（负责人或明确代办）。read_all 不提供处理权。共享授权屏障内复查归属、站点/客户启用和查价/下单能力、请求状态及永久建票关联；待客户确认且未过期的提案、已建票/取消/拒绝请求不能用于准备初始新提案。

| 接口 | 输入与输出 |
| --- | --- |
| GET `/api/portal/admin/v1/orders/{request_id}/proposal-catalog` | keyword最多100字、page>=1、page_size=1..100；仅当前客户已授权published商品，按稳定ID顺序分页；返回request_id/row_version/catalog_version/mapping_version/items/total/page/page_size。每项含item_id、客户display_snapshot、标准型号颜色长度重量、product_id/sku_id字符串、类别、销售单位、min_order_qty/step_qty；不返回价格、原始库存或定价依据 |
| POST `/api/portal/admin/v1/orders/{request_id}/proposal-preview` | 完整ProposalInput及带引号If-Match；不接收客户端单价/总额。返回当前服务端核价items、按商品ID关联的changes（added/removed/changed/unchanged、changed_fields、before/after）、新旧商品总额/总额/费用/地址/付款条件、input_hash、calculated_at、row_version、valid_for_hours、requires_customer_acceptance=true、binding=false |

预览复用正式提案prepare校验与金额算法，完整重查标准SKU、客户价、库存观测及数量步长；新增或移除商品仍按客户当前授权。失效目录404、版本冲突409、缺If-Match428、输入非法422、价格或库存不可信按既有错误拒绝。返回Cache-Control: private, no-store。预览不新增quote/revision/receipt/audit/outbox，不改变订单版本或客户接受记录。

这是发送前的即时参考，不是锁价凭证、锁货或客户确认；input_hash只关联本次输入，不作为创建授权。正式POST proposals仍按当时权威数据重新核算，生成完整新修订并等待客户确认；即使预览后价格变化也不得沿用旧客户接受。旧proposals成功回执仍在核价/库存读取前回放，不受新增准备接口影响。前端应明确标识即时预览，编辑后撤销预览及操作确认；具体接入和验证进度以docs/handoff.md为准。


### 审核上下文当前数量规则

`GET /api/portal/admin/v1/orders/{request_id}/review` 增加 `quantity_rules`，只包含原当前修订中仍在该客户授权published目录内的商品：item_id/min_order_qty/step_qty。使用当前目录配置，不修改历史订单数量/快照；不依赖库存或价格源。缺失规则意味着前端不能据旧快照继续编辑该商品，应明确提示移除或先由管理员恢复授权。ReviewDialog 使用本字段及proposal-catalog/preview完成授权选品和即时价差核对。


## 业务通知查询与受控恢复

员工入口 `/api/portal/admin/v1`：

| 方法与路径 | 请求 | 权限与结果 |
| --- | --- | --- |
| GET /orders/{request_id}/notifications | page>=1、page_size 1..100，默认20 | 实时 portal_order:read + employee_query 当前订单范围。返回 request_id/items/total/page/page_size |
| POST /orders/{request_id}/notifications/{event_id}/retry | Idempotency-Key UUID；JSON fingerprint（64位小写hex）、reason（1..500字符）；禁止多余字段 | 当前 portal_order:write + managed_request 当前负责人/代办及绑定，额外 read + 对象范围；只恢复允许的 dead 业务事件 |

列表仅支持业务源事件和 business_mail，不包含邀请、验证码。每项字段为 id/event_type/status/recipient_kind/attempt_count/created_at/next_attempt_at/lease_until/error_code/retry_eligible/fingerprint；不返回 payload、密文、邮箱、事件键或租约 token。源事件 expanded 表示展开完成，邮件成功必须看子事件 sent。retry_eligible 是状态提示，不能替代写入鉴权和开关检查。未知错误仅显示 DELIVERY_FAILED。

重试只允许 dead 且错误为 MAIL_TRANSPORT_FAILED、AUTHORITY_UNAVAILABLE、NOTIFICATION_CONFIGURATION_INVALID、LEASE_EXPIRED_BEFORE_SEND、ATTEMPTS_EXHAUSTED。sent/cancelled/expanded/pending/sending、损坏源事件、无效收件人不能重发；认证事件即使 aggregate 被污染也返回404。通知开关与邮件开关必须开启，站点/access/绑定须当前有效；worker投递时再次检查实际收件人。

命令身份为 notification_retry + event_public_id + Idempotency-Key，fingerprint/reason 完整入 hash。当前鉴权后先查持久成功回执：同键同载荷返回原回执与当前投递状态，同键异载荷409 IDEMPOTENCY_CONFLICT。新命令才检查开关、当前指纹、可恢复状态。指纹覆盖事件ID、状态、尝试次数、下次时间、错误码及租约时间。过期指纹409 VERSION_CONFLICT、不可恢复409 NOTIFICATION_NOT_RETRYABLE、通知关闭409 NOTIFICATION_DISABLED。

成功仅表示重新排队：原事件 pending、本轮 attempt_count=0、next_attempt_at=北京时间当前、清租约和错误；保留稳定event_key，既有sent兄弟任务不变。旧尝试次数和错误写入 notification.retry_requested 审计，连同员工、原因、请求引用及成功回执在同事务提交。回滚不改变dead任务。响应包含 replayed、original_receipt（request_id/event_id/command_key/status=pending）、current（当前安全事件视图）。回放时current可已sent，不能把原pending回执当当前投递状态。接口不修改订单/PI版本、不直接发信、不能指定收件人。

## 订单审计读取实施增量（2026-10-03）

`GET /api/portal/admin/v1/orders/{request_id}/audit`：员工当前 `portal_order:read` 权限，复用订单读取对象范围；分页 `page>=1`、`1<=page_size<=100`，默认 20。范围外返回 404；权限撤销按当前鉴权拒绝。响应为统一信封，data 包含 request_id、items、total、page、page_size；每条包含 id、actor_type/actor_id、object_type/object_id、action、created_at、before_version/after_version、reason、trace_id、changes。时间为北京时间，响应禁止缓存。

changes 只投影已知数量/引用/状态字段，不直接返回 safe_diff_json。订单类按目标公开 ID 绑定，发票类按 Conversion.request_id 关联，通知类按业务 Outbox.aggregate_public_id 关联；不信任 JSON 声明的 request_id。允许合法系统审计 access_id 为 NULL。该端点不扩大客户安全时间线。

## 映射差异预览实施增量（2026-10-03）

已有 mapping/preview 响应增加 changes 与 change_counts。changes 每项包含 kind、source_key、change（added/modified/removed）、before、after；前后值为 display_value/customer_sku，新增时 before=null、删除时 after=null。按稳定来源键对比当前已发布快照，规范化方式与展示一致；base_version 是比较基线，过期则409。change_counts 按三种变更类型统计。预览仍返回原投影及冲突；发布仍独立鉴权、版本校验和重建，不信任浏览器差异。

## 获准业务员名片实施增量（2026-10-03）

站点 `policy.sales_contacts` 最多 200 条，每位员工一条。字段包括稳定员工 ID 字符串 `user_id`、纯文本对外称呼 `display_name`、默认 false 的 `approved`，以及可空的 `email`、`whatsapp`、`whatsapp_link`、`instagram`、`whatsapp_qr`、`instagram_qr`。批准前核对员工当前启用且未删除，并至少填写邮箱、WhatsApp 号码、WhatsApp 链接或 Instagram 账号之一。二维码引用为 UUID，必须所属当前站点、匹配渠道，并同时填有对应的联系地址。站点尚未初始化时禁止保存二维码引用。读取与保存站点返回 `contact_employee_options`（员工 ID 和姓名），账号私有邮箱和手机号独立保管。

WhatsApp 号码存为带 `+` 的 7–15 位国际号码。链接接受 `wa.me`、`www.wa.me` 和 `api.whatsapp.com` 白名单，短码保留大小写，号码链接保留最多 100 字的可选 `text`，清除追踪参数。号码型链接与已填号码须相符，最终链接最长 300 字符。Instagram 接受账号或 `instagram.com`（含 `www.`、`m.`）与 `instagr.am`（含 `www.`）的个人主页链接，存小写账号。链接仅允许 HTTP(S)，拒绝用户信息、端口、反斜杠、控制字符和功能页路径。具体规则见[名片方案](../2026-12-04-portal-contact-social/design.md)。

使用现有 Site.policy_json 存储，无新增列。仅名片变动递增row_version并留下站点审计，不改变商业policy_version或令报价失效；并发保存仍受If-Match约束。

客户 `GET /api/portal/v1/sales-contact` 使用当前门户会话、受信代理及实时客户归属校验。响应 `data.contact` 为 null 或包含 `display_name`、`email`、`whatsapp`、`whatsapp_link`、`instagram`、`whatsapp_qr_url`、`instagram_qr_url` 的对象。登录及会话的 `me.sales_contact` 使用同一投影。弹窗重新打开或刷新时读取当前名片。已填 WhatsApp 号码的历史名片也可自动生成二维码，只有邮箱时两个二维码地址均为 null。

| 图片接口 | 权限与结果 |
|---|---|
| `POST /api/portal/admin/v1/settings/contact-images` | `portal_site:admin`。仅此管理端写接口接受 `multipart/form-data`，字段为 `kind`（`whatsapp`、`instagram`）和 `file`。接受 5 MiB 以内的 PNG、JPEG、WEBP，重编码 PNG 后返回 `{id, kind, width, height, byte_size}`。格式或像素无效为 422 `IMAGE_INVALID`，超限为 413 `IMAGE_TOO_LARGE`。 |
| `GET /api/portal/admin/v1/settings/contact-images/{id}` | `portal_site:admin`。以员工身份读取本站图片，响应为 `image/png`。 |
| `GET /api/portal/v1/sales-contact/qr/{kind}?v=<版本>` | 仅当前负责人获准名片。上传图版本为图片 UUID，自动码版本为 `g-` 加点击地址 SHA-256 前 16 位。当前引用或版本不匹配为 404 `IMAGE_UNAVAILABLE`。PNG 响应使用 `private, no-store`、`nosniff` 与 `default-src 'none'`。 |

## 商品图片实施增量（2026-10-03）

管理端均需当前 portal_site:admin AND asset:admin：GET /image-assets（keyword/page/page_size，候选仅latest且image、jpg/jpeg/png/webp、0<size<=20MiB、全员且允许预览和下载）；GET /image-assets/{asset_id}/preview 返回受控JPEG和X-Portal-Image-Reference；PATCH /catalog/{item_id}/image 需If-Match及asset_id/asset_reference/reason，解绑两个asset字段均null。版本或预览引用变化409，越权拒绝；保存增加商品row_version并使相关目录/旧报价失效，有审计。未知写不自动重发，通过现有商品读取核对。

客户目录image_url为同源GET /api/portal/v1/catalog/{item_id}/image?version={row_version}。端点通过当前客户会话验证目录grant、商品发布/版本和素材权限/批准引用；存储IO与JPEG重编码在释放DB锁后完成，返回前重新核对权限和引用。无重定向、无存储地址、no-store/nosniff；最大原图20MiB、1600万像素、输出边长1200，剥离原元数据。素材失效404；受控存储暂不可用503 IMAGE_STORAGE_UNAVAILABLE，不暴露提供商异常正文。此流程不撤回客户此前已经合法获取的图片副本。

## 已发布目录只读预览（I05）

POST /api/portal/admin/v1/customers/{access_id}/preview，请求为严格空对象{}。当前员工portal_mapping:read及当前客户归属/站点范围校验；不要求mapping:write，也不签发客户Cookie。返回preview=true、access_id、mapping_version、catalog_version、access_status及items，items仅含item_id/model_name/color_name/customer_sku/length/weight/unit。使用客户读取相同的current_projection，从不可变已发布映射展开当前有效授权商品，下架商品不出现；不写revision/quote/audit/outbox/session或版本。此入口为已发布名称规格展示预览；价格、库存、图片仍通过真实客户授权入口，不返回内部源ID、员工或采购凭据。响应no-store，范围外404。映射草稿预览继续走原mapping/preview写权限端点。
## 购物车不可用行恢复（I06）

POST /quotes及复用build_lines的受控调用，在已鉴权后发现请求公开item_id不在当前published且获授权集合时，仍返回404 RESOURCE_NOT_FOUND；issues为[{item_id,code:ITEM_UNAVAILABLE}]，只回显此次提交且不可用的公开ID。不存在、下架和未授权不区分，不返回商品名称/内部源ID/可用数量或其他对象；不创建半份quote。客户端只把匹配本次提交的安全行问题应用到已有快照。

`POST /api/portal/v1/cart/validate-quantity` 使用客户下单权限、当前会话、Origin 和 CSRF 校验。请求为 `{item_id, quantity}`，其中 quantity 是该商品加入或修改后的合计数量。服务端按当前已授权目录和可信库存观测校验。成功返回 `{max_order_qty}`，只确认该数量可请求，购物车仍在浏览器内存中，且不创建报价或预占库存。不可见商品统一返回 404，库存观测不可确认返回 503。

数量校验与报价共用的库存试探风险接受口径，见[库存展示 Q1 的 2026-12-04 决定](../2026-10-19-order-portal-material-integration.md#q1-stock-probing-risk)。

`max_order_qty` 以销售单位表示，受起订量、步长和每商品 10,000 的上限约束。所有客户响应遵循同一分档。可下单上限低于 100 时返回整数，`0` 表示当前达不到下单要求；100 起仅返回字符串 `"100+"`。目录观测不可确认时上限为 `null`。前端把最近一次库存结果用于提示，加入和改量提交服务端复核。

购物车校验、报价、首次提交及复购库存不足时返回 `409 STOCK_CHANGED`，`issues` 一次列出超量商品的 `{item_id, code, max_order_qty}`。上限属于 `"100+"` 档时，提示库存不足并请客户减少数量。

## 映射通知查询与受控恢复（1.3 开发目标）

员工入口 /api/portal/admin/v1；以下为独立映射通知契约，已有本地实现接入，完整验收状态以docs/handoff.md为准，不以订单通知管理 API 代替。

| 方法与路径 | 请求 | 权限与范围 |
| --- | --- | --- |
| GET /customers/{access_id}/mapping/notifications | page/page_size 同订单通知 | 实时 portal_mapping:read + 当前客户 scope，只查询该 access 的 mapping_published/mapping_mail |
| POST /customers/{access_id}/mapping/notifications/{event_id}/retry | Idempotency-Key UUID、fingerprint、reason；结构同订单通知恢复 | 实时 portal_mapping:write，另查 portal_mapping:read + 同一当前客户 scope；当前 site/access/绑定有效 |

列表字段同订单通知，data 使用 access_id 而非 request_id；不返回 payload、别名、邮箱、密文、事件键或租约 token。事件 aggregate 与 payload/revision/source 必须同本站该 access；类型白名单在查询中生效，认证和订单事件即使 aggregate 被污染也不可借此读取或恢复。NOTIFICATION_SUPERSEDED 是不可恢复的安全错误码。

恢复沿用 notification_retry + event_public_id + Idempotency-Key、完整 fingerprint/reason 摘要与持久回执；新命令仅允许 dead 的受控暂时失败，source 必须仍是当前已发布修订。过期指纹409、损坏来源/已替换映射/取消事件不可恢复；新恢复命令同时验证成员引用格式、实际site/access归属与稳定子事件键，损坏引用返回NOTIFICATION_RECIPIENT_INVALID且无重排队/回执/审计。成员启停和邮箱验证由 worker 在发送时再复核。权限成功回放优先于新命令版本校验，但已失效主体不能取得私密结果。

成功只重新排队原事件，attempt_count=0、next_attempt_at=北京时间当前、清租约和错误；原稳定事件键、sent兄弟任务与映射版本不变。回执含 access_id/event_id/command_key/status=pending，current 为安全投递视图；审计保存原尝试次数/错误、员工、reason与access引用，并同事务提交。不接收指定邮箱、别名或新映射内容，不直接发信。

后续 pi-proposals 和客户 reject 的稳定身份、原 If-Match 回放与 reason 冲突按交易文档1.3命令表执行。quote/proposal/pi_amendment 的 expires_at 都应先规范到秒再生成摘要及持久化；不会因回读截秒而得到不同 content_hash。

## 既有内部 PI 入口的接入约束

本节约束现有发票 API 的门户接入，不新增或替换其路由、JWT 格式、响应信封及内容 SHA-256 edit_version 合同。普通 PUT、linked-save、linked-close、linked-resolve 的当前员工权限与对象范围按[架构契约](01-architecture-and-access.md#员工-pi-编辑与本地恢复的当前授权契约)执行；远端取证与最终短事务按[交易契约](04-transactions-and-state.md#员工-pi-编辑的远端证据与最终写入)执行。

拒绝当前权限返回安全 403，隐藏越权/不存在对象按既有规则返回 404，取证期间 PI 内容或同步绑定变化返回 409，回款证据不可用或参与事务行锁超时返回安全 503。客户端不得从 503 推断原写一定未执行，也不得将旧版本或空回款证据当作成功：先重新读取 PI 和关联任务，按既有请求键/版本协议恢复；普通 PUT 不因本节新增幂等回执能力。linked-close/resolve 仍要验证失败/不确定状态与租约，不能仅凭当前权限直接结束任意任务。

### 内部 PI 写入口分类与兼容要求

以下路径沿用现有 invoice 模块挂载前缀，不能从本表另造 Portal 路由；请求字段和既有内容 hash 版本语义保持不变。

| 现有入口 | 当前动作权限 | 开发要求 |
| --- | --- | --- |
| POST /invoices/{invoice_id}/lifecycle，action=begin/retain/abort | invoice:admin | 本地短事务；confirmed/reason/既有版本、取消状态与租约规则仍由领域服务校验；不可越权恢复发布 |
| POST /invoices/{invoice_id}/validate | invoice:write OR invoice:sync | 状态写入，不是只读验证；任一当前权限即可，仍须对象范围；不等于客户确认或正式发布 |
| DELETE /invoices/{invoice_id} | invoice:delete | 门户 PI 永久 lineage 禁止硬删；普通 PI 保留远端绑定、回款/意图/分摊等既有删除限制 |
| POST /invoices/{invoice_id}/lifecycle，action=refresh/remove/outbound_retry/ack_outbound | invoice:admin；remove 另需 invoice:delete | 明确外部观测/操作阶段；网络等待不持 authority；按状态、绑定、令牌与租约保护结果 |
| POST /invoices/{invoice_id}/sync；linked-sync/{identity}/run | invoice:sync | 采用同步任务协议，不把外部调用包进全局锁事务；成功/不确定结果均可追踪 |
| POST /invoices/{invoice_id}/sync-uncertain/resolve | invoice:admin | 按 resolution 区分本地证明和远端核对，不能一律当作零 I/O 的 linked-resolve |

生命周期 begin/retain/abort 不因本节获得新的 Idempotency-Key 回执能力。未知结果先读取当前取消记录、状态及版本，再决定是否重试；终态不能被原操作恢复。外部操作结果未知时沿用原任务、绑定和令牌恢复，禁止再建 PI 或另起重复远端删除任务。未覆盖全部相关入口前，T62 保持未完成。


### 生命周期读取与refresh实施接入

启用门户时，GET lifecycle对旧JWT角色、停用员工及当前发票范围实时检查；POST refresh不先走旧scope锁定发票的外部调用路径。两阶段核对期间当前权限失效403、当前范围消失404、PI或取消/任务绑定变化409、远端证据不完整/暂不可用503，错误文案固定且不回显上游正文。当前实现对已取消终态不重新取证，aborted流程不可refresh；有效删除租约只返回原状态，不抢执行权。1.6 已接入下节定义的终态待核对例外；没有待核对事实时仍零远端 I/O。

无已执行删除证据的pending流程即使远端暂时不存在，refresh仍不擅自宣布完成删除；expired uncertain/deleting且可信不存在及最终无本地/远端阻塞时才允许原领域转remote_deleted。真实远端读源与全部下游writer的完整验证仍为独立门禁。

### 执行事实的安全读取与恢复响应（1.5 开发目标）

沿用现有 GET/POST lifecycle 路由及信封，不新增客户端事实写入入口。GET 在当前 `invoice:admin` 和发票范围通过后只读取本地状态，增加受控 `recovery_summary`：`review_required` 布尔值、`pending_attempt_count` 非负整数、`last_observed_at` 北京时间或 null、`remote_observation` 枚举 `absent/present/unknown/not_checked`。它是风险摘要，不是取消执行权或供应商承诺。原始 token、事实全文、提供商正文、输入摘要、客户地址和其他对象的信息均不得返回；no-store，401/403/404后前端清私密内容。

终态 retained/remote_deleted 没有未核对证据时保持原行为；有待核对原 attempt 时，现有 POST action=refresh 按04的受控只读核对契约处理，返回原本地终态和最新安全摘要，不重启取消、不抢有效租约、也不重新 DELETE。aborted 且从未外发的流程仍拒绝 refresh，不能借此新增外部执行。绑定或捕获后原 attempt/事实集合变化409、权限失效403、对象隐藏404、取证或事实保存不可用503；失败不能清除待核对标记。POST成功只确认核对记录已持久化，不表示终态已被恢复或所有远端风险消除。

DELETE 已外发而随后操作者停用的403，以及事实保存503，都不表示原外部动作未执行。客户端冻结原命令，用有权员工读取/核对同一任务；禁止把403/503当作更换 attempt 或重复删除的理由。claim 提交不确定先查原记录，不新增原接口没有的幂等键要求。

### 1.6 生命周期响应接入范围

当前GET/POST lifecycle对所有正常及401/403/404/409/503响应设置 `Cache-Control: private, no-store`；取消视图移除原执行token。refresh在有效删除租约期间只返回安全本地视图；终态待核对仅允许只读远端取证，不重复DELETE。GET返回前述四字段recovery_summary，客户端没有写事实或指定目标的接口。

启用门户的remove先当前授权捕获、锁外预读、最终当前授权及本地证据检查，再独立提交原claim；claim提交不确定返回503并保留原身份，不能再DELETE。外部DELETE与原目标readback分开记录；事实/状态先提交，再按当前员工及范围读取响应。因停用而403不撤销已发生效果；客户端冻结原动作，由有权员工核对原任务。实际测试范围只在交接维护。

### 1.7 出库恢复和确认接入

沿用POST lifecycle的outbound_retry/ack_outbound、invoice:admin、confirmed/reason和expected_version合同。启用门户时先当前员工/对象范围捕获、锁外GET订单/出库证据（retry另读取完整回款，ack不新查回款）、最终重新当前授权及完整绑定比较。旧身份403、越权404、版本/任务/完整绑定/本地保护冲突409；提供商证据格式不可信或绑定无法验证固定503且无正文。不直接调用出库创建/删除接口，不新增客户幂等键。

retry只恢复明确未发送或漏建任务；现有任务必须同invoice/order，running/uncertain/done/pending/deleted或delete_pending/regenerate标记拒绝，不能清掉旧删除/再生成fence。最终成功只将原任务排队并审计，实际worker必须继续查重、当前订单及提交意图。ack要求最新本版本manual关联操作、order步骤done、outbound尚未done；数量、产品/SKU/远端行及文档状态一致才记录员工/依据/北京时间。其他步骤仍manual时保留整体manual，但已确认outbound不可被重复ack覆盖。

### 1.8 同步不确定核对的开发契约与当前接入

沿用 `POST /invoices/{invoice_id}/sync-uncertain/resolve`、现有请求信封与 `resolution` 字段，不新增门户写接口、外部发送能力或客户端任意指定的证据目标。三个 resolution 均需当前 `invoice:admin`、当前对象范围、未取消、`sync_uncertain`、原推送租约已结束以及完整核对依据。

| resolution | 证据与前置条件 | 成功含义 |
| --- | --- | --- |
| `confirm_existing` | 仅核对 PI 已绑定的原订单；原关联任务须归属同一 PI、为 uncertain 且无活租约；锁外读取原订单，最终重新授权和完整绑定比较 | 原订单身份、客户、币种、规范唯一 UID、商品/SKU、数量、单价、行金额及总金额一致后记录核对；不能另绑订单或认定库存已经恢复 |
| `bind_order` | 仅未绑定订单、无关联执行指针的首次推送不确定；当前本地经营订单镜像必须匹配目标、客户和既有业务校验，不可借接口任选其他客户订单 | 记录原流程人工绑定，不外发创建/修改请求；镜像证据不等于供应商实时观测 |
| `confirm_not_created` | 仅未绑定订单、无关联执行指针的首次推送不确定；有权员工提供明确核对依据 | 记录人工“未创建”核对，不等于系统已穷尽证明不存在，也不自动重发 |

停用/当前权限不足403，对象范围消失404，状态/租约/完整绑定变化或证据不一致409；读取原订单不可用或基本身份形状无法验证503。当前接入正常响应及由恢复处理器产生的受控错误带 `Cache-Control: private, no-store`；不能据此宣称框架依赖层的所有401/422已覆盖。错误不返回供应商正文。业务提交成功后的403/404不表示该次核对未提交，客户端应冻结原动作，由有权员工读取同一 PI，而非换目标或新建 PI。

规范 UID 契约：供应商整数值或 ASCII 十进制文本须表达正整数且没有前导零；拒绝布尔、零/负数、浮点、指数、符号、空白和 Unicode 数字。身份比较、唯一性检查及回写采用一致规范形式，表示/长度上限以核验后的供应商合同与实际持久字段为准，不在此猜测新数值范围。规范化只在内存中进行。开发目标错误分类：原订单缺失或基本订单身份无法解析503；已取得同一原订单但明细/UID/数字非法、缺失或商业证据不匹配409；全部固定安全错误且零业务写。先完整验证整组行，再写 UID、核对日志或解除保护。`"501"`/`"0501"` 必须拒绝，不能因为字符串不同就认为唯一。1.8时点此契约有I48开放实施缺陷；1.9已在本批原订单核对入口落实并定向验证，不能外推其他推单/worker的UID处理。


### 1.9 同步核对UID实施边界

当前confirm_existing接受真正正整数或无前导零ASCII正整数文本，长度不得超过实际InvoiceItem.xiaoman_unique_id的64字符持久字段；规范copy通过完整明细/商业比较后才交给原回写服务。重复、混合int/string同值、bool/非正/前导零/float/指数/空白/符号/Unicode/缺失/超长UID统一固定409且零业务写；原订单缺失或order_id基本身份不可信503。有效int/string/mixed独立身份可成功，回写一致规范文本。

提交后响应授权失败403/404仍保留唯一已提交核对；无旧私密响应并no-store。该结论只覆盖正常及恢复处理器受控响应，不扩展依赖层401/422。真实供应商合同、初始OFF、提交确认丢失和真实进程恢复仍须各自验证。

### 1.11 普通推送与迟到原结果核对

启用门户时现有 POST sync 按捕获→锁外凭证→最终当前授权及原子 claim→锁外 POST→原事实→业务收尾→当前响应授权执行。不得在凭证慢窗口前预占库存或绑定回款证明。claim 同事务保存 START、原执行键/租约、回款意图与库存准备；提交确认不明固定503且零外发。当前明细及原删行快照 UID 必须符合规范格式，删行快照必须为 list[dict] 且组内唯一，实际发送行 UID 唯一；无效时在凭证和 claim 前拒绝。

原 POST 的 accepted/rejected/unknown/auth_rejected 事实先独立持久化，保存安全引用与指纹，不返回 token 或供应商正文。只有当前原 token/租约/完整绑定仍匹配才收尾。已接受但 UID 或库存收尾失败时保留已知原订单、uncertain 与原预占，不把它当明确未创建。未知、迟到及保存503不能触发新创建；最多一次已知401刷新并在再次发送前重新授权。

sync-uncertain/resolve 保留原三个 resolution。存在已接受原事实时 confirm_not_created 拒绝，bind/confirm 只能使用唯一原 provider_reference。人工确认捕获当前事实集合指纹，锁外 GET 后新增事实必须409；核对记录以事实集合为身份，新迟到事实使旧核对失效。

新增受控迟到分支仅用于原 unresolved START、单一 accepted 引用且无活执行租约的 ready/not_synced 或 synced/synced。未绑定只允许 bind_order，已绑定只允许 confirm_existing；完整原单商业与规范 UID 纯验证后，再核对本地镜像绑定并回写全组 UID。无可信引用、多原 attempt、draft 或当前 receipt lease 拒绝，不猜测订单身份。该分支不自动完成库存、回款或出库任务。后端沿用现有接口；前端安全摘要和 ready 恢复可达性仍为独立工作项。

### 1.12 原推送安全摘要与管理端恢复

启用门户的 GET lifecycle 在当前 invoice:admin 与对象范围通过后增加 order_push_summary。该字段为当前未核对事实的本地风险摘要，不是外部订单实时状态或业务执行许可；关闭门户仍返回 null。字段白名单如下，取消 recovery_summary 保持原义。

| 字段 | 值与含义 |
| --- | --- |
| review_required / pending_attempt_count | 未被同集合 FINISH/REVIEW 解决的原执行布尔值/数量 |
| last_observed_at | 待核对事实中可信最近时间，统一 +08:00，缺失为 null |
| result_class | accepted / rejected / unknown / conflicting / not_observed；只归类待核对原事实 |
| original_order_id | 唯一规范已接受原订单引用，非唯一或不可信为 null；仅当前有权员工可见 |
| resolution | bind_order / confirm_existing / null；仅符合基本迟到 ready/synced 状态与原引用时提示；其他业务守卫仍由 POST 重查 |

不返回 attempt、token、载荷/绑定指纹、供应商正文或事实全文，不设客户端事实写入口。读取只 SELECT、不保存 REVIEW、不发送供应商 GET/POST；响应 private/no-store。恢复仍使用原 sync-uncertain/resolve，调用方固定服务端原引用并填写10–500字依据，不提供其他目标输入。旧摘要、请求改 ID、活租约、商业变化或新事实不能绕过原恢复检查。成功后读同一原任务，已解决集合从风险摘要消失，不代表库存/回款/出库已自动恢复。

### 1.13 普通推送后续履约的响应契约

现有 POST sync 的原推送结果、后续出库结果及响应读取权限是三个独立判定。原推送已经提交成功，后续排队/出库核对失败不能转为“原订单未创建”或诱导客户端重新POST；客户端仅查询原订单及其原执行状态，恢复动作使用对应的受控入口。当前权限或范围已失效仍返回403/404及private/no-store，不返回旧私密原单或出库摘要。此拒绝本身不能作为零副作用的证据。以下后续阶段错误使用所规定HTTP状态，不以200/manual替代；原成功事实仍可由当前有权员工查询，不据错误状态猜测原订单未创建。

followup开始和最终本地队列变更均须当前 invoice:sync 与原PI对象范围。任务等待库存→待执行、更新再生成代次、写缺货原因/错误、删除后重新排队都属于受保护写动作。供应商身份/形状不可信或不可用固定HTTP503；可信但商业绑定、前后观测或当前商业/谱系/任务证据变化固定HTTP409；这些分支不得追加新出库执行或改写当前任务。已发生的原外部结果仍按不可变原事实协议留存。原订单成功且后续未完成时，有权员工可读响应分别说明两者；不能用一个总成功布尔值隐去后续失败。

以上为开发目标，I52已证实当前legacy followup缺口；尚未实现上述阶段协议，不新增客户站自动出库API。完整锁序与证据身份见04，验收见06。

### 1.14 后续排队接入与兼容边界

普通推送的门户启用执行器在原成功提交后调用safely_run(force_authority=True)，将本地queue委托outbound_followup_execution；强制参数由原执行路径固定，期中关闭开关仍使用当前授权协议。默认legacy safely_run和其他linked-run/初始OFF调用未改变，不以这一增量背书这些路径。

新队列阶段按1.13分类返回HTTP403/404/409/503及private/no-store，原成功结果独立保留。删除事件必须明确匹配原outbound_invoice_id、order_ids当前目标、tasks当前task.id；再生成原代次及最新日志限同PI成功create/update，响应中规范order_id必须匹配当前原目标。不以其他success审计或同PI其他目标的日志授权队列。缺数值字段/非有限值503，可信商业不匹配409。队列与outbound_queue审计同事务，动作名符合现有16字符持久字段，无新迁移。关联出库现存更新仍转原执行器，属于独立未闭环的外部写路径。

### 1.15 队列竞争与关联出库身份边界

最终 queue 持有当前权限屏障及 PI/task 锁时，独立撤权事务必须等待：queue 成功提交后撤权可以生效，响应重新鉴权403但已授权提交的队列及审计保留；queue 提交失败则整组回滚，固定503，不能留下半条队列或审计。附件、成功日志、原再生成日志、删除事件的任意捕获字段变化，以及扫描不完整、二次订单回读变化均需拒绝后续迁移；不要把缺失证据当无关联。

关联出库规划对 unique_id、order_record_id、outbound_record_id 使用规范正整数身份：接受正 int 或 ASCII 数字文本，二者规范十进制文本均不超过64位；禁止 bool、前导零、Unicode 数字、浮点、非正、空值、符号及空白。整数与同值文本仍视为同一身份并判重，拒绝发生在生成增改删计划前，不静默改写供应商标识。原始本地 InvoiceItem UID 必须在事件写入及产品 builder 转整数前逐项规范校验、组内判重；规范 source_items 贯穿计划与回查快照。回查原出库明细身份双方规范比较，允许整数/同值文本，不接受歧义。预览原有 ValueError 对应409并回滚。现存外部执行器的当前授权、锁外调用和迟到事实协议仍待实施。

### 1.16 出库共享准备阶段与启用入口

门户启用时，现有出库invoice-sync/preview与invoice-sync路由在首次镜像读取前走当前employee的invoice:sync AND shipping_inspection:write；当前仓库范围按实时read_all或active OKKI绑定查询，随后当前invoice范围复核。业务员所属订单的普通关联出库跟进只要求invoice:sync与该PI范围，不额外要求仓库全局能力。两种入口不能相互借用。启用请求固定force协议，期中关闭不恢复旧JWT授权；初始OFF仍走历史路径，不能据本批证明其授权安全。

共享准备先当前身份/范围、镜像唯一原目标、永久request/conversion→PI、原UID及产品行、财务/附件/任务/删除/event/验货与媒体捕获，再提交释放，只在锁外读供应商订单/出库/关联扫描/改号占用/回读，最后force当前授权及全捕获比较，才创建idle或更改recheck。ACTIVE原计划必须匹配同一PI与原出库目标；本阶段只允许返回recover提示，不由提示证明后续旧计划恢复已完成。

预览成功提交后再次当前身份、仓库/PI范围与原绑定检查，才能返回version及差异；403/404/409/503固定private/no-store。币种必须非空文本，客户ID必须受支持标量；缺失/坏类型或扫描未完成固定503，合法商业不同或已出库状态409。版本包括本地商业绑定指纹，idle/recheck事件自身创建不使版本递归变化；重复预览及实际同步开始使用相同version。

调用方已有事务（包括仅查询、已flush或Core写）不由准备或关联跟进方法提交。_follow_existing在首个查询前拒绝；只允许方法自己创建的当前授权只读阶段commit。普通force跟进在commit前冻结PI引用，旧run仅可丢弃自己创建的只读阶段后交给新方法。历史调用方仍需显式迁移事务入口，不能宣称默认linked-run兼容已验收。

**范围限制：** 本批改造共享prepare与preview响应，并保留实际sync/验货/补缺行能力；sync的pending/sending、token后外发、POST结果、回查和repair仍为现存协议，当前员工/完整绑定与不可变原执行事实尚须逐段改造。不要从准备完成推断外部执行权、迟到结果保存或全writer门禁通过。

### 1.16 提交故障的响应边界

共享准备的只读捕获提交失败或真实提交后确认丢失，返回固定503与private, no-store，并在供应商GET前停止。新sync_idle预览事件提交前失败时事件为零；真实提交后确认丢失时唯一事件保留，响应仍503。后续预览只能读取/复用该唯一事件，不触发供应商POST。此处仅描述prepare/preview，不能推广到外发或repair提交协议。

## 1.17 已启用的出库同步执行契约

现有invoice-sync路由不变；enabled或内部force调用进入outbound_execution。手动入口仍同时要求invoice:sync、shipping_inspection:write和当前仓库范围，业务跟进入口按自己的权限契约执行。初始OFF保持原实现，期中OFF不能切换执行协议。expected_version对应完整当前准备计划，不能只比较旧edit_version。

响应固定private, no-store。当前动作撤销403、对象范围失效404、完整商业/照片/谱系/任务或事实集合变化409。发送前外部证据缺失或不可确认返回503；持久提交不可确认亦503，禁止盲目重发。发生POST后的未知回执或回读作为原事实留存，在当前授权及完整绑定不变时可HTTP200返回sync_uncertain；后续完整原GET核对成功可返回sync_done，不把未知事实一律映射为503。原外发结果一旦发生，先独立保存原START对应安全FACT；之后的403/409不能解释为供应商未受理，也不触发重发。known401记录auth_rejected，本执行器不刷新重发；非法、缺失或非原目标响应引用归unknown，不能授权自动补齐。原单GET完整核对可确认结果，响应正文与凭证不进入事实或客户端。

活pending/sending只返回原任务处理状态。过期pending只有无持久SEND和FACT才可结束为未发送；sending或未知回执只能核对原单。repair仍需missing_only严格证明，且原FACT明确accepted；无FACT或unknown不会自动新建step。历史active缺少可信新START返回409，仓库需人工核对，不能从可变历史payload生成可信新发送。

完整FINISH保存安全结果；无新差异时回读该结果且不再次修改验货版本。FINISH后新到的真实POST FACT需要当前授权的只读REVIEW；原验货资料/overlay必须仍匹配FINISH后完整绑定，不重复召回、版本递增或外发。迟到只读READ作为独立证据保留，不自动产生新外发风险。此契约的实际通过范围、提交故障与历史限制以交接为准，不能认定全部writer已迁移。

1.17恢复继承原START的warehouse要求，内部跟进入口不能放宽原手动仓库权限；若新入口要求更强则保留更强检查。原发送姓名从START快照读取。另一位当前有权员工可以只核对原任务，FINISH保留原actor及finished_by；实际验货召回/updated_by/领域审计使用当前核对人，不把停用原发送人当作当前操作者。普通仓库账号按规范sub及有效OKKI绑定通过原范围校验。

终态无差异的重读同样继承可信START的仓库要求，必须在供应商取证前重新核验；不能用internal warehouse=False返回旧FINISH绕过原动作。enabled对draft验货的真实版本/出库号更新亦署当前finisher，召回仅按实际状态记录。

执行器的前置授权捕获与后续prepare之间也须防并发替换：冻结完整business+event binding，prepare首次当前捕获在提交/任何供应商GET前一致性比较，变化409零取证；末次仍比较完整binding。执行恢复两次capture采用相同executing语义；默认preview保持其active只读行为。不能让另一请求的新START/FINISH降级成旧入口权限。


## 1.18 内部自动出库 worker 契约

本增量没有客户自动出库 API。scheduler 每30秒调用实际后台 run_once，配置当前员工执行身份，已有明确 outbound_auto_requested、synced、非 presale 的 PI 才是候选。逐 PI process 返回内部 status/posted；这些状态不直接作为公开响应或订单成功通知。旧公开 retry/ack 不能据 worker 私有事实自动解锁全部 uncertain 历史。

当前动作/身份无权403、当前 PI 范围失效404、绑定/原代次/占号商业冲突409，已知供应商证据不可用和提交不可确认503，固定脱敏及 private,no-store。供应商异常继承 ValueError 不能被误写成可信商业409；新 worker 将 OkkiApiError 和外部 token 数值溢出分类为503。POST之后先保留原 FACT，再核对当前执行权；403或503不证明供应商未受理。明确401不刷新重发，unknown/缺失/非法响应ID不产生第二次 POST。

完整回读须核对原出库身份、单号、客户、币种、待出库状态、备注、全部订单行/产品/SKU/数量/价格/单位/型号，以及 invoice_warehouse_info.id、handler_info[].user_id、exchange_rate、exchange_rate_usd 与原命令一致。缺失/不符不能 FINISH done。上述头字段映射为代码接入合同，真实供应商现场字段与数值语义尚需核证，不能据合成响应背书；缺失时保持 uncertain。

占号详情必须是同查询单号、规范出库 ID、完整非空规范明细，逐行订单/订单行/出库行/产品/SKU 身份有效并判重，才可以判断他单占号并尝试备用号。缺详情/空数组/非法身份返回503且零 START/SEND/POST；空关联索引不能替代占号详情。


## 1.31 完整应用HTTP接入证据边界

新增实际app.main路由链路验证：员工/api/auth/login及用户停用/恢复管理API；客户auth/bootstrap→challenges→verify（错误码反向对照）→catalog→quotes→orders；员工mapping/publish、proposals、approve；客户proposal accept及PI下载。测试采用真实依赖定义和JWT/客户cookie/CSRF校验，无dependency_overrides。客户资料、权限关系与镜像价格为owned fixture，OTP只从本地加密Outbox取码；不据此声称SMTP/invitation落地投递或生产商业配置已通过。

提交PO不同于报价必须QUOTE_CHANGED，取消仍须ReasonInput.reason；无效请求体的422不能作为跨公司404证据。跨客户命令须用他客有效session/CSRF、真实已创建提案及正确If-Match，确认accept/reject/cancel范围404且交易状态不变，再保留原客户接受阳性。员工停用用实际方舟管理API，旧JWT仍携带权限但当前有效员工校验必须拒绝；恢复后合法同员工审批阳性。

## 回款旧入口的接入边界（1.32开发目标）

门户P0审批仅生成本地PI，不创建回款意图草稿，不调用下表接口、不创建实收或发送供应商请求；回款完全经方舟既有入口处理。后续方舟员工操作既有回款时，仍须遵循当前员工权限与对象范围；门户订单权限不替代receipt权限，receipt:read_all提供既有财务对象范围，不单独授予动作权限；使用统一回款财务scope的写入口仍须其当前receipt动作权限，具备相应动作加read_all时沿用原财务scope；凭证上传按下表receipt:write或invoice:write的OR集合执行。本轮不擅自收紧或扩大其跨归属写范围。

按 2026-10-08 范围决定（见 README v1.73），下表各回款入口的接入契约连同旧自动 ReceiptIntent 生成路径、后台出库执行器切换与全部 writer 共同协议，整体划入独立加固专项，不再是门户上线门禁；门户 PI 作为普通方舟发票由既有回款流程按其原有身份与规则处理。

| 当前入口 | 必须补齐的接入契约 |
| --- | --- |
| `/api/receipts`列表、`/{id}`详情、`/order-options`、`/order-balance/{invoice_id}` | JWT只提供身份，实时重建员工主体；在目标数据/金额返回前核验有效账号、当前动作权限及Invoice财务归属范围。统计/筛选候选与明细同范围 |
| `/api/receipts/attachments`上传与`/attachments/{id}`下载 | 按当前关联Invoice、Receipt或Batch校验，不以文件创建者或旧JWT当永久许可；未关联私有文件继续遵循现有创建者范围。存储代理/文件IO不持数据库行锁，下载开始前短事务复核 |
| `POST /api/receipts/{id}/void`、`/{id}/retry`及`PUT /{id}/attachments` | 新鲜员工主体、同一短事务的最终范围与状态校验；保留原version/执行状态/批次/意图/结算保护。retry可能恢复后续投递，不能当无业务影响的按钮操作 |
| 创建、PATCH、reconcile、resolve、remote-change等涉及远端证据/状态的入口 | 初始授权捕获绑定→释放事务→远端IO→重新授权/核验绑定→本地写入；供应商写请求另有持久执行身份/不确定结果恢复，不能套一个全请求锁 |
| `/api/receipts/batches`及`/{id}/void-entry` | 实时动作权限；批次所有关联Invoice均通过当前范围，任一不允许即统一404，整批不部分生效 |

当前源码的动作集合如下；这是需要以DB实时重算的集合，不包含对象scope。实现若调整动作集合，必须同步接口契约与合法业务回归，不能为修复旧JWT而静默收紧。

| 入口 | 当前动作权限集合 |
| --- | --- |
| 回款列表、详情、order-options、order-balance；batch详情 | OR：receipt:read、receipt:write、receipt:admin |
| types与凭证下载 | OR：receipt:read、receipt:write、receipt:admin、invoice:read、invoice:write、invoice:sync；下载还保留文件关联分支的动作/范围检查，入口OR通过不等于有文件权限 |
| 凭证上传 | OR：receipt:write、invoice:write |
| 单笔create、PATCH、attachments绑定、retry、void；batch创建 | receipt:write |
| reconcile | OR：receipt:write、receipt:admin |
| resolve、remote-change预览/接受；batch void-entry | receipt:admin |

当前接口的AND/OR权限语义须保持：require_permission所列动作全部满足；require_any_permission至少一个当前动作权限满足，不能误改成全部要求，也不能把read_all计作动作权限。对于使用统一财务scope的旧写入口，read_all仅与已经满足的当前write/admin共同决定范围；“不单独授予写”不能解释成拥有当前write也禁止使用原财务scope。当前DB的super_admin沿用项目规则，JWT中的历史super_admin标志不参与判断。

本表是已有接口必须接入的开发要求，不宣布新增路由或改变旧body字段。具体授权时点、共享锁序和事实恢复见[回款事务契约](04-transactions-and-state.md#回款旧入口的授权与事务契约)；验收细则见[回款补充验收](06-implementation-and-tests.md#回款旧入口的补充验收)。

有效JWT对应员工已停用、无有效角色或已不满足该入口当前动作权限时返回安全403；部分降权但仍满足原OR集合及对象范围时保留合法访问。身份token无效仍401；有效员工的范围外对象与不存在对象统一404。数据库/授权不可确认时不得降级为历史roles，按既有安全503规则失败。禁止在拒绝回复中泄露客户、金额、凭证或供应商正文。重放先校验当前权限和范围，不能以旧成功回执续用被撤销的权限。

截至1.32核对，旧入口require_permission/require_any_permission只读取JWT，receipt.access信任传入主体；1.33仅迁移下列选定读入口与本地void，其余旧调用链仍属I81开放项。上表是完整开发目标，不是所有接口已安全的证明。

## 1.33 回款选定入口的局部接入

未增加路由、请求字段或迁移。GET列表、详情及order-options，POST `/{id}/void`以现有JWT依赖只取得身份，动作权限与角色随后从当前DB重建。读入口保持receipt:read/write/admin的OR；void保持receipt:write，当前super_admin沿用项目规则。旧JWT没有动作但DB已授权仍允许合法访问；JWT历史read_all/super_admin不延续已撤范围。对象scope仍按原Invoice.sales_user_id及当前财务范围执行，不将客户转交当作迁移历史发票归属。

read_user必须是该请求首个业务DB读取；local_receipt必须在新事务边界进入。调用方已有读事务、dirty/new/deleted或已flush事务均固定409，不能由helper提交或回滚调用方。身份token无效仍401，当前动作不足403，范围外或不存在对象404；关联或业务状态冲突409。授权/关联定位/取锁阶段SQLAlchemyError固定503和private,no-store，不包含驱动细节；查询事件测试不证明物理断连，普通查询结果序列化、提交及外部IO不因该局部catch自动获得统一503保证。

选定void的公开service入口接收fresh Session、receipt id、JWT身份和reason，内置当前授权；私有_void只负责原财务算法，不提供旧公开签名兼容层，也不是恶意内部调用的沙箱。execute继续持有事务到原commit/rollback。合法pending/failed作废仍按原规则执行，不要求同步PI；uncertain/syncing/synced、有远端单号、预收款、批次或已作废仍按原冲突规则拒绝。不会修改portal_document_version或Publication。

本批没有迁移余额、types、附件下载/上传/绑定、create/PATCH/retry/reconcile/resolve/remote-change、批次或worker。完整动作表继续适用于待接入入口；门禁不以这四处通过关闭。

## 1.34 门户OFF下上游权限写参与

不增加API。已接入begin_employee_authority_write/document_write的当前动作检查在安装schema后ON/OFF均执行，原JWT只作为身份入口，当前DB角色/权限不能由关开关绕过。原员工/角色更新body与提交边界保留，锁等待走原TransactionBusy专用安全handler；授权不可确认PortalError转安全HTTP503及private,no-store，其他原领域错误不改。

1.33所述OFF mutation跳过屏障在共同helper范围已修订，有实际管理/回款两序对照；未接入的raw SQL、维护脚本和其他旧接口仍不受本批背书。精确171无表仅保留既有员工路径，阳性是在运行受控主应用中的实际HTTP操作，不声称历史制品或完整pre172启动成功。门户客户API关闭规则保持。

## 1.35 回款辅助读取入口的当前主体

未增加路由、body、权限code或迁移。GET `/api/receipts/types` 与 `/api/receipts/attachments/{id}` 首业务读调用 current principal，OR保持receipt:read/write/admin与invoice:read/write/sync；GET `/api/receipts/order-balance/{invoice_id}`仅receipt三动作OR。read_all只改变对应域范围，不独立授予动作；旧JWT当前新授权可用，已撤动作/角色或停用不能使用历史claims。

余额在当前receipt范围校验后调用原order_balance；原完整金额/状态/手续费/Intent/预售/摘要规则不变。凭证初始OR仅为入口许可：未绑定仅上传人；仅绑定Intent可依原receipt动作与财务scope访问，或依原invoice动作及委派scope访问；已绑定Receipt还必须是当前有效attachment_ids关联且具receipt动作与财务范围；批次必须具receipt动作且所有子单可见。invoice:read_all不能扩大Receipt或余额范围。

授权时点是首业务DB读。该读事务可跨原remote/storage调用，但不取authority屏障或对象FOR UPDATE；在途慢读开始后管理员可提交撤权，在途合法读可能成功，后续请求403。不是响应前再次鉴权或物理代理/云存储安全验收。授权查询失败固定503/no-store；后续外部/文件/财务查询错误保持各自原规则，不将本helper当全域异常拦截。原其他写入口仍开放。

## 1.36 回款重试的当前授权接入

沿用 `POST /api/receipts/{id}/retry` 的原路由和空 body，无新增客户幂等键、权限code或迁移。JWT仅提供员工身份，公开 retry_service.retry 从 fresh Session 进入，重建当前 receipt:write；当前 receipt:read_all 或 super_admin 只按原财务范围生效，invoice:read_all不扩大回款范围。旧JWT缺动作而DB新授权允许；已停用/无角色/撤写权限403，范围外或不存在404，当前状态/绑定变化409。

只有 active、明确 failed、没有小满回款ID的原单可重试。原 uncertain/syncing/pending/synced、已作废或已获ID不允许；批次所有当前子单均须在财务范围内，预售 goods/freight 须有有效 Application 及原可发送 Settlement。合法成功保留原金额，按原自动手续费算法补齐适用费用，原单 pending、last_error清空、version加1，并写一次 retry 日志和适用 fee_allocated 日志。不直接调用供应商创建/删除接口，不改PI商业版本。

需要手续费证据时，首阶段捕获后释放锁；只有不可变标量目标传入 IO，最终重新授权并比较完整绑定。供应商证据格式/协议失败及落入本 retry 安全边界的不可确认 SQLAlchemy 故障固定503、private/no-store，不返回驱动或供应商正文。原 execute 成功处理的 IntegrityError 完整性冲突仍回滚并返回409，不将其统称503。提交成功但回执丢失可返回同类“结果暂不能确认”，客户端刷新原单：已 pending 的重复请求409，不能自动重发或重置 failed。受控 MySQL 锁超时仍走原 TransactionBusy handler，非全局异常拦截。其他路由异常和其他 writer 未获得该局部保证。

## 1.37 回款PATCH的当前授权接入

保持 `PATCH /api/receipts/{id}` 原ReceiptUpdate body（version、amount、bank_charge、collection_date、payment_type、remark、attachment_ids），无新客户幂等键、权限code或迁移。当前receipt:write与原财务scope，旧JWT不保留历史roles/read_all/super_admin；当前receipt:read_all结合合法动作保持原scope，invoice:read_all不替代回款范围。停用/无角色/撤动作403、范围外或不存在404。批次先检查所有当前子单范围：混合越权404；整批可见仍按原不能单独修改规则409，不能提前409绕过原范围检查。

只允许非batch/非presale_deposit、active且pending/failed、无远端ID、当前version相同的原单。PI仍须原synced/远端ID、未取消、无linked处理中状态、无pending Allocation。取证前拒绝不访问供应商或文件。合法修改保留原金额/手续费校验、远端净额与本地毛额去重、失败/待核对占用及Intent预留规则；仅更新原字段、version加1、sync_status=failed、last_error提示待重试及一次edited日志，不直接发送、不改PI商业版本。

初始当前授权及冻结目标/文件身份→释放业务锁→订单/支付方式及原存储规则取证→结束token/cache事务→当前授权/目标版本和完整绑定→当前余额与文件关联→caller提交。文件移到他单/批次、Intent占图、旧图已移除或文件身份改变均不能绑定；纯未绑定仍仅上传人。最终版本/状态/余额/关联冲突409。取证格式/协议、存储OSError/StorageError/HTTPException及安全边界内不可确认SQLA固定503/no-store，原execute成功处理的IntegrityError仍rollback→409，受控锁超时仍TransactionBusy；不改变其他路由错误分类。

最终commit结果不能确认时固定503“请刷新原单核对”：已提交保留修正值/version/日志，不改回旧金额或重复提交；旧version再次PATCH409。没有新幂等键即不能称成功响应重放，同版本冲突与原单回查是恢复合同。

## 1.38 自动回款截图PUT接入

保持 `PUT /api/receipts/{id}/attachments` 原ReceiptProofUpdate（version、1–5不重复attachment_ids），当前receipt:write及原财务scope；旧JWT仅身份，receipt:read_all结合合法动作保留原scope，invoice全量不能替代。范围外或不存在404、当前账号/动作失效403；混合批次先全scope404，全部可见仍不能单独改409。

仅source=auto、active、非batch、当前version相同，且Intent当前converted/receipt_id匹配。原只拒syncing，synced/uncertain或未ready PI仍合法；不增加PATCH金额入口的ready/余额/费用限制。冻结Receipt/Invoice/Intent与文件身份后释放锁，文件按原origin规则检查；最终重建当前权限与完整绑定、当前Intent和附件关联，变化409。

相同截图集合（可不同排序）在完成合法性与文件验证后no-op，不增加版本/日志或改同步状态。真正替换原子更新Receipt与Intent截图、Receipt version+1及一条proofs_updated日志；金额、费用、远端ID、lease/token/attempts及sync_status保持，不发送。已从同单移除旧图、纯未绑定上传人、跨单/Batch及其他原截图限制保持。

存储格式/文件/配置故障固定503/private,no-store；安全边界内不可确认SQLA503，原execute成功处理的IntegrityError409，受控锁超时TransactionBusy。最终结果不能确认先刷新原单：已换图保留版本与日志；旧version再次409，当前version同集合验证后200 no-op。不自动重发或回退旧截图，没有新幂等键或新路由。


## v1.39 私有凭证上传入口接入

POST /api/receipts/attachments保留multipart file、10MB/原三格式/4000万像素、随机私有键、文件名255与decode MIME及SHA256。JWT仅身份；当前receipt:write或invoice:write原OR在捕获与最终注册时分别验证，super_admin按当前DB角色。成功仅注册未绑定ReceiptAttachment，由当前主体created_by，不创建Receipt/Intent/日志/金额/队列或发供应商。

空/超大413、损坏/不支持409保持；当前停用/撤权403；代理目标拒绝保持其受控403等。授权/存储/代理配置不可用、提交不能确认固定503/private,no-store，不能暴露内部路径/provider正文或盲目重传。原execute已处理IntegrityError409规则保持。无上传幂等键，不宣称重复上传同资源或自动恢复原请求。

代理仅单次POST并沿用Authorization/hop。源首次当前鉴权不替代canonical最终鉴权；目标必须部署当前协议。目标可能已注册但源端未拿回执时只503，不转本地、不二次POST。


## v1.40 手工回款创建当前授权与原键回放

POST /api/receipts保持ReceiptCreate原字段/request_key/原body hash（排除balance_version）、原receipt:write及财务scope；JWT仅身份。已有键按其真实Invoice当前授权，隐藏目标404，可见但真实invoice_id/actor/hash不一致409；不能只信hash。两次授权均当前DB主体，最终键若改变实际目标安全拒绝，不跨锁序追锁。相同已完成请求直接返回原行，不再检查ready/过期余额/截图或追加日志，撤权后仍403/404。

新单仍只允许原ready且非presale订单，有效payment_type/本次金额/手工bank_charge不变。取证后全PI与当前Allocation/Receipt/Intent/截图关联重验，body balance_version需等于当前摘要，超余额或Intent占图/非法附件409。无法核验证据或提交结果固定503/private,no-store，不暴露底层数据；原execute已处理IntegrityError409保持。原键恢复优先于新单限制，不改变请求键来绕过余额或制造重复。成功仅manual/active/pending、当前actor、原金额/费用、关联截图及一条created日志，不直接push/改PI商业版本。


## v1.41 员工回款核对与人工处理

POST /api/receipts/{id}/reconcile仍为receipt:write OR receipt:admin；POST /api/receipts/{id}/resolve仍仅receipt:admin。JWT只识别主体，两阶段以当前DB权限及原receipt全量/业务员范围授权；invoice:read_all不替代。批次全部子单先授权，混合不可见批次404、无部分处理。

reconcile仅active且synced/uncertain；已有ID精确GET绑定，无ID只返回候选，不因单一候选自动绑定。resolve仅active/uncertain；bind_receipt必须填写ID，原已知ID不可换绑；confirm_not_created在已有ID、已知late_result或gross/net原订单/币种/日期候选时拒绝。Receipt的xiaoman_order_id为证据目标，不能用Invoice当前ID替换，亦不增加ready或余额限制。

捕获完整目标/批次/children/日志并释放锁；锁外冻结远端标量证据；结束token/cache后最终重新授权并核对完整绑定和当前日志。坏详情/候选结构、重复ID、坏数值、无效或非规范日期前十位、空白/超长币种是固定503/private,no-store，不能表示已确认不存在。合法日期时间后缀保持原前十位匹配；合法不同日期仍非候选。原本地精确净额、零远端手续费、real amount、币种、订单及日期绑定保持；collect_status只0/1，已有绑定不改绑，远端ID当前唯一关联核验。

提交结果不明固定503/no-store，要求先GET刷新原单核对；这两动作没有稳定命令键，不能用创建原键恢复或声称自动幂等。reconcile再次合法调用仍可递增版本；resolve已完成状态拒绝再次应用。无外部POST，本调用只读供应商；未持久化的在途sender窗口仍OPEN。最终测试证据只由handoff维护。


## v1.42 远端回款变更的当前主体与全索引删除证据

GET /api/receipts/{id}/remote-change 保持现有证据 body/hash；使用 JWT 身份重建当前 receipt:admin，在首业务 DB 读按原财务范围及整批范围授权。普通预览不持业务锁跨 GET；在途响应不承诺响应时再次撤权，下一请求必须用当前主体。batch/presale 保留原合法预览规则。

POST 同路径保持 RemoteChange(version,evidence_hash,confirmed,reason)。两次当前 receipt:admin/完整 group 授权先于单独调整 batch/presale 守卫；可见禁调409、混合范围404。锁外只读冻结的原 Receipt remote ID/order/currency/before/version，最后重新核 Receipt/Invoice/Batch/children/当前 ReceiptLog 全字段及目标，重复状态/用途/版本守卫。最终 current/scope/全绑定先于纯商业证据及 hash 检查，才应用原财务变化。

详情明确缺失时，必须读 receipt_index.verified_rows 的完整可信全索引按原回款 ID 核存在。原 ID 仍在任何订单均409，不得按原订单过滤并释放本地占用；坏形状、重复 ID、bool/空白订单关联或不可确认索引固定503/private,no-store，不把不可读当不存在。已知原 ID 缺关联只用于拒删除，不证明缺失。完整真实供应商索引合同仍需现场验证。

金额采用原净额加本地费用，零远端手续费/实到一致/日期/状态校验保持；不新增 PI ready/余额要求。修改、版本与 remote_change 日志最后原子提交；删除保留原 ID/凭证/金额费用，明确不代表退款。版本/hash变化409、撤当前动作403、范围外404。SQLA不可确认固定503/no-store（原execute IntegrityError409及TransactionBusy保持）；无稳定命令键，未知结果先GET原单，不换键重发或承诺自动回放。


## 1.43 批次详情和本地整批作废

GET /api/receipts/batches/{identity}：JWT仅身份，首业务DB读重建当前receipt:read/write/admin原OR和整个批次原财务范围；不承诺响应前再次鉴权。POST同路径/void-entry：原SettlementAction(version,reason)不变，当前receipt:admin及全批范围；新事务永久授权屏障及精确成员锁读持至最终提交。receipt:read_all只为范围，不独立授予动作；invoice:read_all不扩大回款范围。

排序全量应用与结算current FOR UPDATE，结算必须存在并对应每个child Invoice，current日志中late_result阻止作废。所有guard通过后释放应用、按原规则修改结算与每个子回款、一次Batch版本递增及每子单一条原voided审计。保留金额、手续费、图和原ID，未退款、未外发。不增加PI ready或结算发送条件；paused/released/failed/waiting_target及非ready合法对照保持。

动作丢失403、范围外404、成员/关联/版本/原财务冲突409；授权/锁SQL故障和最终结果不明固定503/private,no-store，先GET原批次，不按503断言回滚或盲重发。无稳定作废命令键，成功后的旧version409，不宣称自动幂等回放。原execute的IntegrityError409及TransactionBusy分类保持。create与其他结算入口本批未迁移。


## 1.45 批次创建与原键回查

POST /api/receipts/batches保持BatchCreate原body和响应。必须当前receipt:write以及全部所选/原批次Invoice财务范围；新单同一客户币种，amount等于各allocation，原bank_charge输入处理不变，手续费使用原算法。既有Batch fingerprint排除request_key但包含balance_version；未知提交须保存原完整body和键，不能刷新版本后复用该键，也不能换键盲重发。

新单捕获完整当前资金图与未绑定、当前上传者的1至5张凭证；自动eligible draft/armed/ready Intent占用凭证时拒绝。显式结束捕获事务后只读取冻结目标的订单回款/手续费及文件证据，两个付款集合必须ID和数值金额一致，余额摘要保留合法amount表示。最终当前授权、完整绑定、版本/余额/目标/文件重新核验后原子创建本地Batch、组件、应用与日志；本调用无外部POST。

同键当前合法的原批次回放先于新单ready、文件存在、取证和余额校验，核实际actor/body/子单Invoice集合、稳定Receivable key与归属、原Settlement存在/Invoice归属及Application组件。首次无目标合法创建；回放目标缺失或关联错误409零重建。原Batch voided、PI非ready、结算paused/shipped、应用released、预售功能关闭仍可回查正确原关联。

技术取证不可确认及SQLA未知提交固定503/private,no-store，先按原完整键/body核对，不从503推定回滚；原execute IntegrityError409及TransactionBusy保留。动作403、范围404、资金/关联409；资金guard先于手续费计算，原错误语义保留。GET预售order-balance已经返回组合版本，不应再次在客户端digest。


## 1.46 批次原提交只读核对

POST /api/receipts/batches/submission-status，完整BatchCreate原body（含request_key及每行原balance_version），当前receipt:write和原全部财务scope。HTTP方法使用POST承载必要原body，该动作只读；不调用create/_capture、余额刷新、provider/文件验证或execute提交包装。成功及依赖/校验错误都private,no-store、Pragma:no-cache。

成功data为state/request_key。found另含当前batch，其request_key与原键一致，保留id/status/items等当前描述；not_found另含已授权Invoice白名单invoices，不返回原body。not_found仍可能有原创建在锁外取证，不能取消或解除未知冻结。create成功data新增request_key，用于UI核对真实原回执，原字段与金融语义保持。

401无效JWT；403未登录HTTPBearer或当前动作被撤；404任何实际Invoice范围不足；409原actor/body/历史关联变化；422参数缺失或金额分配校验失败，固定detail、不回显input；503授权SQL/当前锁等待失败。错误不转换为not_found。明确成功回执仍不受新余额/ready/文件丢失遮挡，零新目标或日志。

客户端两个按钮分别为“核对原提交（只查询）”和“按原请求重试”；后者使用完全相同body/key，若原操作尚未提交，可创建该原操作，不可宣传为只读查询。初次明确拒绝可回编辑；任何已经未知后的拒绝仍未知，先重新取得当前授权核对。


## 发货结算创建补充契约（v1.47）

沿用POST /api/invoices/{invoice_id}/shipment-settlements、ShipmentCreate和统一ok信封，不增加外部发送。body含原request_key、quote_hash、原items及可选payment；完整model_dump(mode=json)包含request_key及quote_hash参与原操作摘要。未知结果必须保留完全原body/key，不换键、不替换quote_hash或凭证。

已有原键先当前动作/实际Invoice范围授权，再核URL、actor、摘要和原历史资金关联后返回当前原Settlement。此路径先于新ready、预售开关、余额、文件及取证检查；合法paused/shipped、凭证文件缺失或后续正常回款不遮原回执。已成功操作关联缺失或错组件返回409，不创建或修复历史目标。

新建初始捕获→释放锁→订单/出库/历史运费目标与类型/凭证取证→最终新事务重新授权及当前完整资金图重验→原本地财务应用。技术上不可信的供应商形状、ID、重复行、非有限或非整数出库数量在锁外固定503/private,no-store；合法但实际数量差异为409。SQL事务结果不能确认同样固定503/private,no-store，指引原提交核对，禁止把它当作失败后改键新建。

报价、读取、状态与执行端点的迁移范围分别管理；本轮不提供新的发货只读submission-status API或前端持久恢复承诺。


## 四路发货报价与读取接入（v1.48）

沿用POST /api/invoices/{identity}/shipment-quotes与ShipmentQuote、GET /api/shipments/capabilities、GET /api/shipments/order/{identity}、GET /api/shipments/{identity}及原ok响应字段。报价不调用execute的自动commit包装；最终current计算后返回独立JSON DTO并rollback放锁，报价不创建结算/目标/回款、不外发POST。

新权限按01的原动作OR及原财务范围执行。报价期间管理员先提交撤权/转交时最终403/404；完整资金图变化返回409重新获取报价。合法原金额/业务行顺序/hash保持。技术SQL/供应商坏形状固定503/private,no-store，不返回内部诊断；四路依赖/参数错误同样no-store，422固定detail不回显body或非法ID。

普通order/detail允许原合法历史not-ready状态读取。四路接入不证明发货状态/恢复/确认/worker和所有上游writer均完成；无新的客户站登录或发货提交恢复API。


## 发货本地状态动作接入（v1.49）

沿用 POST /api/shipments/{id}/cancel、pause、resume，SettlementAction 请求为 version 与 reason，原 ok 返回完整结算描述和资金余额。正常、依赖401/403、范围404、业务409及参数422均 private,no-store/Pragma:no-cache；422固定安全消息，不回显原因或非法 ID。SQL/提交结果不明固定503，先GET原结算核对当前version/state；审计事件由后台原记录核验。

这些动作没有稳定命令键或专用原命令回执，不承诺自动幂等重试。提交已成功但丢ACK后重复旧version返回409，不能解释为原操作没发生；未提交且当前仍合法，核对后方可按现有版本人工处理。该协议不同于 shipment-create 的稳定 request_key，也不等于批次对话框已实现的当前tab恢复。


## 客户后续命令回执的一致性（v1.61）

接受/拒绝提案和PI、取消的客户端响应必须核原request_id、规范原/当前row_version（精确整数且current>=original）及受控current_state。提案另核冻结revision_id/content_hash和原接受ready_for_review/拒绝submitted；取消原cancelled。PI原回执无status，另核revision/hash/invoice_document_version匹配冻结bound_invoice_document_version及当前amendment_state=current/withdrawn/pending_customer/accepted。原回执version不能强制大于发送If-Match，成功回放优先于新命令版本校验；当前已发布/撤回或后续提案不抹除原成功。拒绝过期提案仍允许。

不完整/错对象/错修订/hash/文档版本/非法版本的POST响应保持uncertain，不允许新动作；仅核对当前原request_id。GET本身永不作为命令成功回执，异对象及非法状态/版本不进入latest展示，GET期间换身份保持已发送命令uncertain且清迟到数据。组件仅验证现有可见字段，不独立证明未返回的actor/动作/原因摘要；真实性仍由当前服务端授权、自然键/完整载荷冲突及原子保存保障。此版未新建端点、表或响应字段，没有把本地字段校验扩写为完整交易证明。

operation冻结数据仅内存；刷新/关tab/清存储后不能重建原reason或POST，本版不提供耐久恢复保证，不因GET状态相似自动宣称成功。端到端真实接口和当前权限联调仍须单独完成；T49–T50/T64不因105前端测试或合成API浏览器局部通过整体关闭。
