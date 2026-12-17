# 实施任务测试与发布

## 配件族验收

以下为验收条件，本次回归结果见下表及说明。使用隔离环境和合成数据，按[商品清单](rollout-items.csv)的规格分布准备 50 个测试商品。

1. 从已有头发族初始化到 9 族，再次初始化不覆盖配置。按 6 批归类，核对授权和调价页分组、销售单位、起订与步长。同规格同色冲突、错序或缺失选项、混入头发、固定单位不符时，整批不写入。改色也不能制造重复。
2. 绑定主图和分族近景，分别授权完整目录、仅 Roll / 5 mm、仅头发。核对列表、详情、库存刷新和直接取图。未授权的规格、颜色、单位不出现在选项、计数或提示里。同色号不跨族取图，没有主图的配件不展示近景。头发仍可按工艺档和长度选择。
3. 将 Roll / 5 mm / #6 与一件头发一起加购、核价、提交。业务员确认运费，客户接受完整提案，员工审核生成 PI，再次下单。核对原 SKU、颜色别名和单位，运费不能自动按头发重量结算。混合 PI 显示 Products 和已称重部分的重量，不出现 Hair cost。另验纯配件单无重量列，纯头发单保留原计费规则。
4. 移出全部 50 个商品，核对原始规格和别名，按事前记录恢复数量规则。隔离环境换回旧代码后检查目录和核价。另测迁移 306 保留旧数据且在仍有配件族数据时拒绝降级。退回代码和数据库降级分别验收。

### 2026-12-17 配件族回归结果

后端全量 pytest 在收集测试时因既有的 `portal_mysql` 收集钩子报错而中断，改跑下表中的相关模块。两组后端测试范围有重叠，结果分别记录，不累加。

| 测试范围 | 通过 | 失败 | 跳过 | 基线对照 |
|---|---:|---:|---:|---|
| 门户全量（`tests/portal`） | 1135 | 14 | 2 | 14 项失败逐项复现 |
| `portal`、`invoice`、`stock`、`outbound` 相关测试 | 3444 | 29 | 15 | 29 项失败全部复现 |

- MySQL 迁移、历史升级、`catalog_scope`、`quote_constraints`、`mapping_race`、`assignment_races` 和 `services` 均通过。`order_outbound_chain` 返回 HTTP 500，基线也复现了该错误。
- 主站 `portal` 单测 71 项通过，客户门户单测 167 项通过，两站构建均通过。
- 浏览器新增用例和主要回归通过。`portalMapping` 和 `images` 两个脚本失败，在基线同样失败。
- 在一次性 MySQL 隔离库中创建并归类 50 个合成配件商品。配件与一件头发混合加购、核价、提交均通过。人工确认运费后，客户接受提案，员工审核生成 PI，货款项显示 `Products`。再次下单成功。
- 退回验证通过。移出全部 50 个配件商品后，确认映射来源均恢复原值。以上结果仅限隔离环境，配件族功能未部署。

## v1.74 员工登记密码登录（2026-10-10）

用户确认 shop.leshine.cloud 由北京承接，员工登记采购邮箱/联系人/密码；客户直接密码登录，不再邀请或验证码认证。业务边界仍止于方舟 PI。旧邀请/OTP内容为历史记录，本节优先。

- 客户 POST `/api/portal/v1/auth/login`，email/password，沿用 bootstrap preauth Cookie/CSRF、可信代理、Origin和安全会话；原 challenges/verify 未挂载。
- 员工 POST `/api/portal/admin/v1/customers/{access_id}/accounts`，Idempotency-Key及email/contact_name/password，同一原请求可恢复，不发邮件。PATCH `/accounts/{id}/password` 使用If-Match及password/reason，撤销旧会话；邀请/撤销邀请路由不再挂载。
- 密码8–64字符且UTF-8≤72字节，复用bcrypt，不裁剪密码；不入回执/响应/日志/前端存储。锁外哈希前短事务核当前员工范围，完成时重新鉴权。
- 183在182后仅增nullable password_hash，不设默认密码或激活历史账号。明确员工恢复时仅invited成员转active，disabled成员保持原值。
- PORTAL_AUTH_SECRET为独立至少32字节密钥，参与耐久创建回执摘要；当前不得随意轮换，旧摘要keyring须另行验收。密码登录可关闭邮件和邮件密钥。
- 门户启用不接管出库；必须同时显式开启OUTBOUND_WORKER才安装模式，既有持久模式不降级。旧认证邮件只保留过期秘密清理，不调度发送。

实际部署、升级、证书、配置和未完成业务验收见[生产准备记录](09-production-readiness-2026-10-10.md)与[发布步骤](../../../deploy/customer-orders.md)。本节是契约，不能证明生产已开放。


## v1.72 终态门槛补强与广覆盖结果

fresh591/session69862 实际terminal exit0：2 passed、22 warnings、31.89s。两种只读价格能力各6组有限浏览器场景，商业API拦截0；这两项规格不能相加称12项测试或64T全部通过。

实际方舟API配置只读权限后，使用实际main/OTP/独占MySQL和已构建客户站，验证当前目录/价格、正常下单入口隐藏、三宽浏览提示及手工quote POST403。新增模拟key-only恢复参考：实际GET404响应结束、恢复按钮返回及两帧观察后，原参考仍保存、没有恢复POST或重试按钮；这不是已提交请求丢ACK实验。同公司历史请求通过真实domain服务在取证基线之前创建，来自另一有效采购成员；当前只读成员实际打开列表和详情，价格API/DOM按当前权限遮罩，动作为空。十个财务/订单模型全列取证不变。

本轮扩展七个测试/夹具/取证辅助文件；产品Vue、API、模型、角色、CSS/动效和已有构建不变，没有重复构建或将历史Node130结果冒称本轮执行。589实际2failed/22warnings/32.85s，原因是新driver的Request details标题匹配重复；明确level2后590实际2passed/22warnings/31.83s，但590在终态门槛补强前。591才是补强后的两项终态证据。独立定向源码复核不代跑认证日志。

广覆盖592/session8572实际terminal exit1：收集2503项，完成316项，293 passed, 12 failed, 0 errors, 11 skipped, 0 xfailed, 0 xpassed，946 warnings、534.95s，尚余2187项。采用有限maxfail12；原规格保留，因停止门槛本次未执行旧自动回款生成规格，不用历史失败冒充本轮结果。原始stdout/stderr只在父进程内存计bytes后丢弃，保留退出码、白名单结构摘要和失败sourceframe。启动器前两次exit4尚未收集/建DB，安全只读诊断确认缺少backend模块路径，修订后才开始上述实际运行，不能计为业务规格。广覆盖失败明细见安全JSON D:/commission-system/tmp/portal-v172-wide-result.json；没有启用full-chain专用历史回放或缺失Node mysql2的mode runtime，不等同完整迁移或2503项全绿。

上述12项为三类验收代码问题：9项在跨案例共享固定密钥的IP发码桶发生429；1项联系人选择器遇同名员工歧义；2项锁序观测器误把MySQL超时设置读取当作业务SQL。联系人593隔离单跑实际1pass/9warnings/31.21s；594同名员工反例实际1fail/3warnings/29.11s，安全driverframe29:76。同名修订按真实settings GET中员工id求候选顺序，仍通过真实UI选项点击并核对保存的精确actorID。595额度对照初稿IP撞夹具初始login导致2fail/1pass/23.63s，纠正测试IP后596实际2pass/1fail/23.63s：只有第二独立案例首次发码429形成干净RED，不能把595初稿错误称产品缺陷。

每trade只生成一次随机OTP密钥，不删除限流桶，不在登录或second_company再次换密钥，保留同案例共享IP额度、邮箱间隔和验证码绑定。锁序观测仅有限放行精确两条超时SQL，并要求顺序/SET参数；任意其他首SQL即中断，仍要求唯一首业务SQL是AuthorityBarrier FOR UPDATE。597/session75512修订后实际terminal exit0：22 passed、29 warnings、45.98s；包含2只读应用浏览器、1联系人router-only浏览器、6锁序参数、1身份重绑、8两成员拒绝事务、1邮箱HTTP及3真实额度/冷却规格。两个独立案例各30挑战/第31次429、桶count30/无邮件事件；同账户即时重发仍429。22项不是广覆盖2503全部重跑；未执行的2187项及广覆盖中未选入这22项的通过项未在夹具修订后重跑，不累计22+293。独立风险差异源码复核无新增具体P1/P2，不认证运行或整体完成。

完整历史迁移126、全部writer/旧自动ReceiptIntent执行身份与接入、真实库存/价格/供应商/SMTP/存储、完整双端64T、生产发布与恢复门禁仍OPEN。执行身份政策尚未得到人类答复，不默认created_by或接旧worker。P0仅本地PI与ReceiptIntent草稿，无供应商推送、预占或出库。以下章节按各历史时点阅读，不累计历次测试数量。

## v1.71 实际只读两参数与联合回归

fresh587/session83971实际terminal exit0：11 passed、133 warnings、141.93s；4项实际应用浏览器、2项实际main API回归、2项仅挂载router的能力HTTP回归及3项诊断。两个新增只读参数各4组、开通8组、原交易18组有限浏览器场景，不能相加称34项测试或64T全部通过。

新增test_mysql_application_capabilities.py两参数和applicationCapabilities.browser.mjs，共用stdin seed只加readonlyPrice布尔值，安全frame文件名白名单增加有限新文件。原交易/开通浏览器及commerce fixture字节保持v1.70，原断言不弱化。586/session67791旧构建terminal1：2 failed、22 warnings、31.79s，安全frame43:9实际Selection仍可见。新驱动按源码先纠正无UI detail GET等待及实际ACTION_FORBIDDEN码，不把这两项当产品漏洞。新构建34模块/1.17s与130项Node状态测试exit0；修复后的联合十一规格见本节终态。

方舟身份/负责人/商品和上游为隔离前提，真实main/JWT/OTP/独占MySQL及已构建Vue受测；只读配置通过实际方舟API，非新增配置UI验收。新只读浏览器未植入恢复marker或打开历史Requests，这两项保护仅定向源码核对，不能冒称已以只读身份做浏览器复验。完整历史迁移126、全部writer/旧自动ReceiptIntent执行主体与接入、真实库存/价格/供应商/SMTP/存储、全部双端64T及生产门禁仍OPEN。自动回款主体政策已集中async提问，尚未答复，不默认created_by或接旧worker。P0仍仅本地PI与ReceiptIntent草稿，无推送、预占或出库。 以下章节按历史时点阅读。

最终页首微调后的有限复验：主线程查看587实际320图后，将仅浏览状态标题/说明改为Your collection及浏览说明；browsingOnly明确排除pending和receipt，不覆盖旧回执或未知提交页首。最终build34模块/561ms实际exit0，fresh588/session88178实际terminal exit0：2 passed、22 warnings、31.86s，两个只读价格参数各三宽新增h1阳性及原API/DOM/财务断言通过。587的11项是页首微调前联合回归；其余9项未在标题微调后重跑，不能合计13项或称最终全11重跑。独立只读复核确认新computed与该证据拆分，不代跑认证日志。

## v1.70 授权恢复的阳性与旧会话对照

fresh585/session54143已实际terminal exit0：7 passed、131 warnings、135.91s；2项浏览器、2项实际API回归与3项诊断。新开通浏览器8组、原交易18组有限场景，业务API拦截均0；不相加称26项测试或全部64T通过。

商品授权恢复后，英文320px页面实际普通login OTP登录并读取当前唯一SKU，再获取新有效报价。保留原cookie的独立上下文仍对session/catalog返回401；原报价继续expired，新会话/报价保存恢复后的权限版本，没有复活旧会话或旧报价。自然等待实际验证码发送后的61秒，不改时钟、限流、历史挑战或数据库来绕过60秒间隔。 两次目标OTP读取分别activate/login；Python核对消费挑战、两个session及新旧quote归属/权限版本，原全列不变量保持。584/session34014 terminal1：1 failed、6 passed、131 warnings、134.64s，浏览器成功，但新增Python错用Quote.catalog_version；按实际authority_versions_json修正并加强版本/账号断言后585重跑，不登记产品缺陷RED。

本轮仅扩展四份测试/取证辅助，产品API、模型、角色及双端构建不变，原交易浏览器字节不变。方舟身份/归属/标准SKU为隔离前置数据；实际门户授权与采购账号来自服务。报价通过实际HTTP，非新增报价UI验收。上游及邮箱取证受控，非SMTP送达或生产认证。完整历史迁移126、全部writer/旧自动ReceiptIntent主体与接入、真实库存/价格/供应商/邮件/存储、完整双端64T与生产门禁仍OPEN。P0仅本地PI和ReceiptIntent草稿，不推送、预占或出库。 以下章节按历史时点阅读。

## v1.69 独立开通浏览器与原交易回归

fresh583/session30582已实际terminal exit0：7 passed、132 warnings、77.31s。包括独立新开通浏览器规格1项、原交易浏览器规格1项、实际应用API回归2项及诊断规格3项；两个浏览器分别6组和18组有限场景、商业API拦截均0，不能相加称24项测试或64T全部通过。

新增test_mysql_application_onboarding.py和applicationOnboarding.browser.mjs；原applicationTrade.browser.mjs字节保持v1.68。commerce只在新规格other_scope_admin参数下添加方舟前置身份/归属数据及另一业务员操作权限，未预建目标门户授权/采购账号，原规格角色保持。严格邮箱代理绑定实际新授权、签发者、邀请及指定邮箱，检查信封AAD/摘要/到期，不任意解密其他事件。

582/session18218实际terminal1：1 failed、6 passed、119 warnings、75.28s；新报价POST缺Origin属于驱动合同错误，原交易通过。583补Origin后七项实际通过；测试目录首次收集路径错误未启动数据库，不登记产品RED。所有原交易断言与新案例全列不变量保留，未弱化权限/版本/CSRF检查。

本轮目标客户的方舟身份、有效负责人和标准商品仍为隔离前置数据；门户授权、商品授权、邀请及采购账号由实际服务创建。邮件通过实际加密outbox的严格只读取证代理，不证明SMTP发送/送达。报价创建通过真实HTTP，未新增报价UI验收；恢复商品授权不复活已撤销会话，未证明新OTP登录后的恢复目录。完整历史迁移126、全部writer、旧自动ReceiptIntent执行主体与接入、真实库存/价格/供应商/SMTP/存储、完整双端64T与生产发布仍OPEN。P0只生成本地PI与ReceiptIntent草稿；不推送、预占或出库。 T01–T64、R/W门禁保留原规格含义。

## v1.68 邀请身份反例与实际账号生命周期

fresh581/session70058实际terminalexit0，3passed/3deselected、101既有warnings/62.98s；选中原浏览器交易内核及两项实际应用API回归，浏览器18组有限场景、商业API拦截0。三项未选纯诊断未重跑，不累加成64T整体验收。

新增邀请打开的hash/query两形式、地址清理、零自动API/会话；三次目标Account/Membership/Invitation全列快照不变。管理员实际UI签发后同邮箱实际OTP消费一次，最终目标邮箱已验证、成员正确且一条有效激活challenge/会话；账号实际UI停用后会话撤销，原buyer仍200。

RV168-01/P2反例区分力修订：用独立有效外公司账号替代不存在邮箱，保留原otherBuyer邮箱及60秒限频；broker有限放行该已知账号login以捕捉错误回退，实际activate挑战必须无account/invitation、无auth_code事件及无会话，外国Account/Membership全列保持。没有降低限频或固定睡眠。原MappingRevision v1、财务五模型、PDF全文/页数/唯一PI和原动作回执断言保持。

579错用不存在/auth/me断言失败，580按实际/session修订后通过但负例仍用不存在邮箱；581为加强后最终批次，不相加通过次数或宣称产品RED/GREEN。本轮以隔离的已有客户绑定及目录授权为前提，不称新客户绑定/商品授权页面已完成实际服务验收。邮件仅实际进入加密outbox队列，测试只读取证，不证明SMTP发送或送达。完整历史迁移126、全部writer及旧自动ReceiptIntent主体/接入、真实库存/价格/供应商/SMTP/存储、完整64T与生产门禁继续OPEN；P0仅本地PI和ReceiptIntent草稿，无推送、预占或出库。 命令与终态见[交接](../../handoff.md)。

## v1.67 映射管理与历史快照验收

fresh578/session6544实际terminalexit0，3passed/3deselected、87既有warnings/60.11s：真实英文客户端与中文管理端、实际main/OTP/JWT和独占MySQL；浏览器报告13组场景、商业API拦截0。本批包含原浏览器交易内核与两项实际应用API回归；未选三项纯诊断，不累加为全量验收。

新增MappingRevision v1所有列的实际MySQL对比及版本严格[1,2]；原Publication/Invoice/InvoiceItem/Conversion/ReceiptIntent五模型所有列、三份PDF响应与两份下载文件全文和页数不变、原接受POST1/回执来源及唯一PI/草稿继续成立。另一业务员当前customers成功响应含本人项、不含目标项，本人按钮可见后才做目标按钮缺失断言；另一客户catalog成功响应含获授权标准展示项及其可见按钮，再排除另一客户的型号/货号。

fixture仅对两个隔离业务员角色增加portal_access:read，并传私有otherAccessId和默认展示名；不改产品权限/业务逻辑。575、576为ElementPlus隐藏输入/实际wrapper驱动失败；577为期待名称误取原始标准字段，三批各2APIpassed/1browserfailed，不能称业务产品RED/GREEN。578按实际控件及字段修订后通过。这是一条有限链路，三项纯诊断规格未选；64T仍为验收规格，不能称全部通过。完整历史迁移126、全部writer/旧自动ReceiptIntent执行主体及接入、真实库存/价格/供应商/SMTP/存储、生产发布与完整双端验收继续OPEN。P0仍仅本地PI和ReceiptIntent草稿，无供应商推送、预占或出库。 精确命令与终态见[交接](../../handoff.md)。

## v1.66 当前双端真实应用联调

新增实际中文员工页面登录、完整提案预览/发送、客户接受后审核/审计、其他业务员页面拒绝及停用后刷新清列表。两构建静态入口统一到真实main；OTP/JWT与独占MySQL真实，商业API无拦截。fresh574实际terminalexit0、1passed/3deselected、45warnings/46.85s；原唯一PI、ReceiptIntent草稿、原接受回执、历史PDF全文/页数与五模型全列断言未删弱。三项纯诊断未选，不能相加称全64通过。

独立只读差异确认无新增具体P1/P2，未认证执行；571–573为测试驱动定位失败，随后按实际页面标题、Element Plus可见确认标签和中文locale修订。新增三宽仅为提案/审核/审计弹窗宽度及截图，不称全后台/键盘/无障碍验收；映射仍员工真实HTTP。上游/初始化/调度受控、HTTP loopback与ACK替换的范围、完整writer/旧Intent政策/历史迁移/生产OPEN以[交接](../../handoff.md)为准。v1.65及以下保留历史，P0无自动推送/预占/出库。

## v1.64 原动作回执与当前订单状态的时间口径

RV163-02/P2已作局部修订：确认提示把原回执中的状态标为“Request status when checked”，并提示Refresh details；不再称其为持续更新的当前状态，也不无条件声称详情GET已成功刷新。原request_id限定、原回执来源和客户授权保持，普通GET不能据此确认原动作成功。页面当前订单徽标继续取实际详情，允许核对时待审核与当前PI created并存。

新增真实应用浏览器对照：客户接受的已提交ACK由测试外壳一次替换503、刷新核原回执，再由真实员工审核建PI。旧构建569实际1failed/3deselected、27warnings/30.70s，安全摘要指向新增状态断言153:9；修订后构建34模块/578ms通过，fresh570实际1passed/3deselected、32既有warnings/31.76s。保留原八组链路断言，原POST1/成功回执观测1、PI唯一、历史PDF全文/页数/五模型全列不变和当前隔离/撤权仍通过。三项未选纯诊断规格为v1.63既有结果，不相加称本轮4pass或全64通过。

当前bundle原orders浏览器回归实际exit0、36合成API调用，精确PI created/Cancelled状态断言仅更新标签，原交互和三宽保持。真实应用截图1440/390/320及1440主线程视觉检查证明提示时间口径修订；非全无障碍/视觉验收。独立源码/断言定向确认局部修订，无新增具体P1/P2；不认证运行或生产。详情见[handoff](../../handoff.md)。

v1.63及更早章节按历史时点阅读，RV163-02当时OPEN由本节局部关闭；完整writer/旧自动Intent、真实供应商/邮件/存储、历史schema/进程/生产及64项整体验收仍OPEN，自动Intent主体政策待用户回答。P0仍仅本地PI和ReceiptIntent草稿，不自动推送、预占或出库。

## v1.63 当前客户端与真实应用链路的定向验证

本轮补齐当前英文客户构建产物到真实 app.main 路由/生命周期、真实客户 OTP/会话、员工登录 JWT 和独占 MySQL 的定向联调；浏览器不拦截替换商业 API。员工映射发布、完整提案和审核通过实际 HTTP 调用，不能把这些 API 操作称为本轮中文管理页面的 UI 验收。非门户初始化/调度任务、上游库存价格仍为隔离夹具；本地 HTTP 的测试代理及 OTP 取证入口不部署到产品。

客户明确接受后，应用已提交成功回执，再由测试外壳一次替换为503；刷新仅核对原动作 GET 回执，客户接受 POST 两侧均只有一次。随后员工审核和原版本重复审核只产生一个本地 PI、一个 ReceiptIntent 草稿；不同业务员/客户读取拒绝，撤销当前客户权限或停用员工后旧会话/JWT失效。该受控响应故障不是物理断网或进程崩溃。

修改客户别名后，目录显示新别名，历史请求与 PI 保留旧别名。验证比较所有实际 PDF 的完整文本、页数、发布快照及原 Publication/Invoice/InvoiceItem/Conversion/ReceiptIntent 五类模型所有列。真实 ReportLab 实验确认同载荷生成时间会使文件字节变化，所以不以二进制相同替代商业内容不变。

独立审查 RV163-01/P2 指出 Playwright 超时日志可能携带 JWT/Cookie/CSRF。已改为固定安全摘要和受控结构证据，不持久化任意原始子进程输出；敏感输入及原输出限定在执行helper并在失败断言前清理，补合成凭据反例。没有宣称发生真实泄露。当前执行不启用pytest --showlocals；测试fixture仍持有隔离账号资料，本验证不承诺任意调试输出安全。另修测试夹具的精确表单标签、catalog字段和 stdin读取，未削弱商业断言。运行、复核及终态见[handoff](../../handoff.md)。

以上仅证明这一有限链路。64项整体验收、全部 writer/旧自动回款 worker、完整历史 schema、真实供应商/邮件/存储、生产 TLS/Nginx 和关标签后的恢复仍 OPEN。自动 ReceiptIntent 执行身份政策仍待业务确认；P0仅生成本地 PI 与草稿，不自动供应商推送、预占或出库。以下历史章节按各自时点阅读。

主线程视觉复核另记录 RV163-02/P2：原回执确认提示中的“Current request status”保留核对时状态，之后刷新已建PI的页面时，仍可能写Awaiting final approval，与当前PI created状态冲突。证据为568的actual-main-confirmed-pi-1440.png。需将提示明确为核对时状态或与当前原单同步更新；本轮尚未修订该文案。后端唯一建票事实已验证，界面状态口径仍OPEN。这是视觉发现，独立runner源码复核未覆盖它。

## v1.62 局部恢复验证与验收边界

新增18恢复规格在产品未改前实际18failed/0passed；实现后追加独立审查的跨语言理由、digest竞态与存储降级规格。真实Python向量的25规格阶段24passed/1failed，明确复现NEL正文规范化不一致；修后客户全套130 Node通过。两项既有异步竞态测试只增加等待实际POST分发的信号，原断言未弱化；不把夹具时序调整称业务漏洞。新浏览器脚本首次因测试标签拼写错误超时，改成真实控件标签后，当前bundle七刷新场景18合成请求/1POST通过；正常orders36/错revision38请求均通过，构建34模块通过。

后台新增原回执只读服务、GET路由与真实隔离MySQL HTTP规格。端点不存在时五动作RED，随后执行真实命令提交但丢响应、不同payload_hash不回显内容、条件参数/类型/余字段422、旧/新权限拒绝、同公司他联系人阳性/他公司404、原命令提交/回滚锁等待与新写入关闭后的历史回执等。最终565实际82通过/53.21s；此前564的非法能力组合fixture失败保留，不称产品漏洞。真实运行的批次、fixture限制与终态只按[handoff](../../handoff.md)，不将浏览器拦截API当真实HTTP证据。查询期间观察全部SQL DML事件，允许仅PortalSession idle更新，同时有限商业行快照保持；不声称全库/全writer/全进程证明。

T01–T64/F01–F20/A01–A18不新增不整体关闭。v1.62解决同tab刷新后原动作的查询引用与回执确认，关tab、清存储、不可用storage和首次查询found=false等不能授权新POST。完整writer/worker、自动Intent主体、实际接口、历史schema、进程/生产与B01–B07继续OPEN。

## v1.59 显式内核与旧后台反例分别验收

test_mysql_receipt_generation.py六例调用真实旧generate_ready，未以monkeypatch替换；558 actual6failed/22warnings/34.03s，保持OPEN。557为1业务失败+5重复索引夹具错误，不能算六产品RED。索引夹具按现存SHOW INDEX核列和Non_unique，缺失才建。

test_mysql_receipt_generation_core.py当前54规格，只直接调用新显式主体内核；覆盖当前动作/实际财务范围、三外部阶段独立Invoice NOWAIT、17期间授权/资金/Intent/文件/行/谱系变更、坏证据/余额、stock/预售/手续费合法阳性、converted当前授权/非ready历史回放、双内核竞争、准确final caller commit前/后ACK故障与有限15既有行逐列变化白名单（新增Receipt/Log仅主要字段另核）。不是scheduler接入、workerAPI或全数据库/完整schema证明。

559的1failed/45passed是request夹具写unmapped assigned_sales_user_id，无真实持久负责人变化；已改servicing_user_id并断言映射，不计产品漏洞。560两个预售反例失败，但零净额行夹具有两个非持久字段，修price_per_piece/total_price并断言列后561 actual2failed/52deselected/18warnings/28.94s；guard才随后修，不能把初始presale108/net100>product81当原合法阳性。

123原回款/批次/截图导入SQLite金融回归actualpassed/26warnings/20.17s，只SQLite且禁止PyMySQL/真实HTTP/无.env/-p no:cacheprovider；验证_make_row/new_row原金融行为，不认证新当前授权或旧worker。562联合54内核+64手工创建 actual118passed/196warnings/206.98s；只此范围，旧worker六例仍OPEN，具体命令/终态仅docs/handoff.md。无新时间列/UI，本轮不重复无关Chrome/build。

## v1.58 文档交付与明确门禁

本轮只做文档/只读源码审查，不新增业务实现或业务测试结果；R01–R06/W01–W07/T01–T64/F01–F20不变。以下v1.57及更早测试数据为历史实际运行，不能累计或称本轮验证。

I81静态P1的generate_ready子路径未迁移；执行身份政策、当前动作/实际财务范围、锁外费用/文件证据和最终原绑定以[04 自动回款生成门禁](04-transactions-and-state.md#自动回款生成明确的未接入路径)为准。

验收归入T55/T64与W02/W05/W07：停用/撤角色/只有invoice:read_all的阴性及合法范围阳性；撤权两提交顺序；取证期间管理员仍可提交及Intent/归属/金额/费用/附件变化；另连接NOWAIT证明取证时Invoice锁已释放；双worker唯一转换；提交前失败与提交后丢ACK按原身份核对；有限商业图拒绝无变化（独立合法并发变化另记）；20阻断项不饿死后续合法项。原库存单/预售首付款/手续费算法的合法阳性不能被收缩，异常last_error也要授权。未实际运行前全部保持OPEN，真实外部/完整schema/物理进程故障单列，不以静态描述关闭。

## 当前契约：后台出库诊断边界验收（v1.57）

outbound_worker的六处诊断使用本模块diagnose(db,phase,error)：readback_unknown、post_unknown、supplier_unavailable、invalid_binding、commit_unconfirmed、action_deferred。分别尝试logger/stdout，各自只catch普通Exception，在当前Session.info记录受控phase/sink/异常类名，不存body/凭证/SQL/业务错误文本；BaseException传播。保护仅覆盖诊断，不包供应商、金融、权限或数据库，不改变unknown/409/503/当前授权/租约/原载荷/发送次数。

新test_mysql_outbound_worker_diagnostics定义13项：2实际POST接受后HTTP超时、2实际回读失败、2真实20阻断任务后项跨>=2LIMIT分页、2原FACT commit错误503及原单次发送恢复、2真实builder坏handler409且零START/POST/原快照不变；另1pure unit双sink独立失败、2pure unit SystemExit传播。新增6原反例在产品未改时555实际全部失败，29.45s；其余7是修订后补充对照，不虚构旧版运行RED。

556实际联合原worker54+诊断13，67passed/94.10s。直接actual worker/process/run_once与当前角色/实际Invoice谱系、产品payload builder/POST parser/实际关联扫描、真实MySQL8.0.46；supplier HTTP/remote与serial证据替身。worker不是员工JWT/ASGI端点，这些fixture的真实门户/schema/auth准备不能外推为worker API认证。薄上游表/FK/UQ限制及事件式ACK非物理崩溃保持；双sink/硬中断对照仅诊断函数，不承诺完整进程排空/硬中断清理。

独立定向源码复核未见新增P1/P2或明显假绿，不代跑或认证日志。前端/持久表/权限/时间字段未改，未重跑无关build/Chrome或历史金融单测。其他writer、自动Intent/完整worker/真实服务/历史schema/生产门禁保持OPEN；下一实际MySQL557仅新变更/失败需运行时使用。

## 当前契约：proof、版本围栏与浏览器证据（v1.56）

test_mysql_confirmation_recovery当前35项（原26+5proof/ORM+4受控HTTP围栏），与共享test_mysql_outbound_reconciliation_boundaries33项同批运行：554实际68passed/419warnings/178.07s。553为2failed/62passed，两个旧共享状态断言已滞后永久proof保护；改为准确confirm_uncertain并补第二次核对仍阻断/noPOST，不计新增产品漏洞。后端产品本轮未改。

proof按独立namespace全部AuditEvent列快照，覆盖最终commit前后ACK与去重、普通GET零DML、期间新增/元数据变化和ORM保护；不把原journal数量当全审计不变。4围栏仅START前受控时点；实际ASGI/JWT/管理依赖/真实金融，薄上游schema、合成provider/token、有限21图、事件故障仍不能证明真实合同/物理崩溃/全部writer。

当前Node15passed；真实Chrome确认恢复30场景全部通过，三个宽度并含存储失败零POST、错/未知回执、scope拒绝、旧账号迟到和新草稿槽冲突。迟到测试已排除固定等待假绿。共享创建恢复和资金风险各三宽回归通过，build15.79s成功但仍有既有大chunk警告。每条实际命令/日志及终态单列docs/handoff.md，不相加为全64通过或重称历史47金融为本轮运行。

E155-01局部proof断言和RV155-02局部新UI浏览器缺口已补，不关闭全DB/proof语义/worker/rawSQL/allwriter、真实schema/外部/生产、关tab/清存储耐久。文档检查/hash/AST只证明对应结构和字节。

## 实施增量：实际出库确认对抗验收（v1.54）

test_mysql_shipment_confirmation.py 定义51项：4当前权限撤销/新增授权、1完整金融成功与原载荷、8锁外取证期间变更、3 token 期间变更、5实际发送后撤权/归属/资金/lease/token 变更、8远端分类及有限鉴权重试、2诊断失败后的事实重试、4事实改名/删除保护、3实际 token helper 坏期限、6 START/SEND/FINISH 精确 commit 前后 ACK、2第二次强制 token 期间撤权/资金变更、2实际财务范围、3无新增 ready 的历史状态阳性。

反例与阳性必须区分：544旧 JWT 是实际业务失败；545为薄 ArkUserExternalBinding 外键类型夹具问题，未进入业务；546两个诊断异常为实际失败，不可变两对照当时已通过。547两个删除被既有守卫拒绝，只是错误消息断言不匹配，不计产品失败。当前代码和最终运行结果以 docs/handoff.md 为准；不可变持久原值和 OverflowError 属审查修订，不虚构旧实现 RED。

使用 actual main/ASGI/JWT/admin/autoflush=False/隔离独占 MySQL8.0.46 和真实金融/纯候选算法；新增员工映射表为无FK薄表，与完整生产 schema 不等价。provider、token、相关单 helper 均有明确替身；坏期限用真实 ensure_access_token/fetch_token 及合成 HTTP、内存 cache，非真实持久凭证证明。失败核有限21商业图和独立提交基线，原 FACT 另读准确 AuditEvent 命名空间；不称全DB、Core/raw SQL 或全部 writer 证明。

COMMIT事件故障的3/5/8检查点必须观测实际同 Session；不是物理断电/进程崩溃。原事实恢复、全字段成功商业白名单、worker/all writer、真实多页字段合同/生产和64条整体验收继续开放；本批无UI/表变更，不重复无关浏览器构建。47金融 SQLite 单测为旧 helper/纯金融回归，不能认证本次服务鉴权。

## 实施增量：出库核对对抗验收（v1.53）

原单专项98规格：82当前权限/锁外竞争/合法mismatch与技术坏形状/真实回款金融算法，16独立审查反例与阳性（空白币种、缺手续费/实到账、失效回款、诊断normal/logger/stdout）。新增33边界规格覆盖精确同Session第三commit前后ACK故障、脏caller、财务范围、历史非ready、原单价精度、真实活动列表parser、状态降回待出库、首次无基线已出库、活跃确认租约。

成功/丢ACK full21逐列白名单允许原target/Settlement版本状态、已接受回款回读/日志、已足额原reserved App及一条当前actor/reason事件变化，原金额/手续费/载荷/attempt/lease等保持。失败按独立已提交基线核全图；失效阳性还核GET后21持久快照一致，不宣称SQL DML事件探针零命中。列表parser只替HTTP transport，不能以整个helper stub当解析覆盖。

actual main/ASGI/JWT/admin、生产autoflush=False、随机loopback独占MySQL8.0.46、薄五索引和synthetic provider/token；finite21不是全部表/writer，event故障不是进程/物理故障。原金融47 SQLite禁止MySQL/HTTP，Chrome风险与共享恢复回归另列。上述是定义与范围，精确实际终态只见handoff，既有/初步/最终数量不相加。完整schema历史迁移、真实多页字段合同、confirm/worker、生产门禁继续OPEN。

## 实施增量：运费核对验收范围（v1.52）

test_mysql_freight_reconciliation.py 定义95项：8当前JWT撤权/新增grant，16锁外独立Invoice NOWAIT及权限/归属/资金图变化，1最终手工管理权撤销，18手工拒绝/已知原单隔离金融对照，20远端技术坏形状/失败，4同Session准确第三commit before/after ACK，2脏caller，4invoice_all/receipt_all实际财务范围，8真实order_active活动/不存在/坏列表，6主单同步异常/未同步/pending allocation合法历史恢复，4实际InnoDB Invoice等待后current归属/目标，4持久非规范远端ID。

成功和丢ACK finite21全列白名单：仅原目标remote_id/status/error/version及一条准确当前actor/reason审计，Settlement及全部金额/费用/关联/历史事件保持。失败与外部变更以独立已提交基线核全图零变更；真正等待由performance_schema.data_lock_waits确认，不靠sleep。实际运行分批与受影响54重试联合范围只见handoff，不累计初步/最终/RED规格为全部通过。

实际main/ASGI/JWT/admin/生产autoflush=False、独占随机loopback MySQL8.0.46/薄五索引，真实HTTP禁止、provider/token合成。活动列表规格保留ACTUAL_ORDER_ACTIVE只替GET，不把whole-helper stub视解析证据；金融纯helper/原worker未借此认证。finite21非全DB/allwriter、event故障非物理故障，真实字段/多页合同、worker、迁移/生产开放。本轮无UI/表改变，不跑无关前端构建。

## 实施增量：明确失败重试验收规格（v1.51）

test_mysql_shipment_retry.py 定义 54 项定向规格：8 旧 JWT 撤权/当前新增 grant；16 锁外独立 Invoice NOWAIT 与当前主体/归属/Invoice/明细/Receipt/原目标/结算变化；6 查到原单/坏形状/技术异常；4 精确同 Session 第三 commit 前/后 ACK 故障；2 脏调用者；4 查到原单同时撤权/转交的顺序反例；8 实际 freight scanner 坏页；1 两遍完整 ID 变化；5 实际 scanner 合法空表/其他单/同名单/重排序/改名称对照。

失败逐字段核 finite21 模型原资金图不变；成功和丢 ACK 用全列白名单，只允许原目标状态/租约/错误/version、出库原 Settlement.state/version/updated_at 与一条准确 actor/reason 事件变化。保留原 47 项 SQLite 预售金融单测，查重 found 阻重试/absence 原算法对照不减断言；它不证明当前 JWT/MySQL 权限。实际终态只见 docs/handoff.md，不将初步、最终和历史测试计数相加。

真实 main/ASGI/JWT/admin/生产 autoflush=False、独占随机 loopback MySQL8.0.46，薄上游五唯一索引，供应商/Token 证据合成，禁止真实 HTTP/无 .env。实际 scanner 只替 remote.read，不能拿替整个 scanner 的坏形状测试作解析覆盖。finite21 不是全 DB/allwriter；事件故障非物理故障；真实分页合同、confirm/reconcile、worker、迁移与生产门禁保持开放。本轮无前端改变，无新增构建或浏览器验证。

## 实施增量：发货原命令核对规格（v1.50）

新增test_mysql_shipment_status.py定义36项：found/absent×可选payment、旧JWT当前撤权/新增grant、实际全量scope与invoice_all反例、原actor/hash/URL/item/target绑定、历史状态/文件失效/开关关闭不遮原key、锁外在途原POST只读not_found→found、匿名/无效JWT/固定422、SQL/Busy503及脏caller、原第三commit前/后准确事件故障×payment。每次核对engine DML探针、finite21模型全字段快照、provider/真实storage-helper零IO，before/after ACK命中同一Session第三commit；不是全DB/allwriter或物理故障。

与原82创建和22共享router批次status共140项；新创建helper核原响应request_key/quote_hash。实际运行分批仅handoff，不能将32初步与140联合相加。生产Session.autoflush=False，本地随机口令/端口独占MySQL8.0.46/实际main/JWT/admin/portalDDL及薄五索引，禁止真实HTTP/无.env。历史state通过直接DB构造，仅证明回执兼容，不证明合法人工取消/暂停流程；其他shipmentconfirm/reconcile/retry、workers与生产OPEN。

Node测试记录原金额/body冻结、actor/槽冲突、存储故障、非法数据、原完整回执/观察和未知分类。Chrome真实控件三屏对照可靠保存未知安全退出、零POST首次确定拒绝与真正未知后拒绝、换账号/迟到/原Invoice恢复、重开/刷新及几何。具体终态/构建与独立审查只见handoff，无新客户视觉设计、迁移或真实外部服务验收。

## 依赖顺序和交付物

| 工作包 | 范围 | 依赖 | 完成证据 |
| --- | --- | --- | --- |
| W01 身份与配置 | 核对 schema、客户身份桥接、站点 Settings、新权限与空表迁移 | B01/B07 的隔离环境配置 | MySQL 迁移升级验证、权限 seed 可重复、无生产连接 |
| W02 登录与访问范围 | 邀请、OTP、会话、共享限频、CSRF、员工实时鉴权、客户启停；授权屏障及全部上游写入口接入 | W01 | T01–T12、T55、T58、T61；撤销按共同提交顺序生效 |
| W03 目录映射报价 | 标准 SKU、目录授权、映射发布、客户价、库存观测来源 | W01/W02 | T13–T24；实际单位转换和报价来源证据 |
| W04 请求和客户确认 | 幂等提交、修订、地址、提案接受/拒绝、取消、outbox | W02/W03 | T25–T36；双客户端和故障注入证据 |
| W05 发票适配 | portal 来源、原子建票、删除保护、新增 Invoice.portal_document_version、发布快照、受控后续编辑及独立 amendment 流程 | W04 | T37–T47、T56–T60、T62–T64；既有 invoice/receipt/integration 回归 |
| W06 两端 UI | 客户站、后台配置/审核/映射、错误和恢复体验 | 可先 mock API 并与 W02–W05 联调 | T48–T54；双端截图、真隔离测试 |
| W07 试点与运维 | 部署目标登记、邮件、监控、回退、两个业务员两个客户 | W01–W06、B01–B07 已填 | 发布门禁完整，开关可关闭，实际端到端验收 |

不以文件写完、mock 成功或子代理报告代替完成证据。工作包可在接口契约冻结后并行，但订单状态、授权和迁移编号必须有单一负责人整合。不得在实施前把 P1 需求当 P0 强制任务。

## 可执行验收矩阵

下列为**待实现的测试规格**，不是本轮已通过测试。测试记录要有具体代码版本、环境、请求/并发屏障、DB 行数与断言结果，不能只放 UI 截图。

| ID | 对抗输入或操作 | 必须成立的断言 |
| --- | --- | --- |
| T01 | 只提交已批准邮箱，无 OTP | 不签发会话，不返回客户数据 |
| T02 | 错误/过期/已消费 OTP，两个进程并发 verify | 最多一次成功；失败数原子增加 |
| T03 | 反复重发、大小写/空格变体、伪造 X-Real-IP | 邮箱窗口不重置；受信代理外请求被拒绝 |
| T04 | 启用/不存在/禁用邮箱请求 challenge | 响应结构无存在性差异；不向无效账号发邮件 |
| T05 | 邀请 GET、转发给另一邮箱、过期邀请并发接受 | GET 不消费；不能跨邮箱激活；只能成功一次 |
| T06 | 客户/成员/站点停用，继续旧 Cookie | 目录、订单、写入和下载均拒绝 |
| T07 | 员工撤权限或停用后复用旧 super_admin JWT | 按实时 DB 拒绝，不继承旧权限 |
| T08 | A 请求 B 的订单、quote、proposal、PI、统计 | 404 或裁剪，DB 未写；不存在性回复一致 |
| T09 | April 请求 Bella 的数据和审核接口 | 范围外全部拒绝；全量读不授予写 |
| T10 | 同站不同子域 Origin、null Origin、缺/错 CSRF | 所有写接口拒绝；不因 SameSite 放行 |
| T11 | 客户合并/拆分、外部身份改绑、归属改变；管理员转交未建票请求后用旧接受修订审批 | access 进入复核；会话/quote 不扩大到新公司；旧提案拒绝建票，新提案归属入 hash 并经客户确认后仅按新归属建一张 PI，原提交归属审计和既有 PI 归属不变 |
| T12 | 暂停与提交/审核并发，固定屏障控制提交顺序 | 撤销先提交则写失败；写先提交则有审计且不丢订单 |
| T13 | 伪造内部 SKU、未上架 item、目录外 facet/search | 不泄露或下单，不只检查 ID 是否存在 |
| T14 | 缺价、标准价错误、外币、四位以上小数 | 拒绝或精确错误；不退回 0 价或原型价格 |
| T15 | 修改 model/color 别名后再次报价 | 标准 SKU 和价格来源不变 |
| T16 | 同客户别名冲突、Unicode 变体、空值、控制字符 | 完整发布前拒绝；不半发布 |
| T17 | 两人基于同 base_version 发布映射 | 只有一个成功，另一方 409，无丢更新 |
| T18 | 改映射/下架后查看历史单或复购 | 历史快照不变；复购用新授权并显示差异；下架行不可用，其他有效商品仍可见，新映射发布拒绝失效键 |
| T19 | SQL/XSS 载荷及 P1 CSV 公式前缀 | 参数化/转义；P0 无导出执行公式，P1 专门防护 |
| T20 | 库存负数、无单位、缺观测时间、过期 | unavailable/unknown，不能提交为可售 |
| T21 | 重复 SKU 行绕过单行库存/MOQ/step | 前台重复添加合并总量；服务端拒绝重复行及同站重复 SKU 目录，按唯一 SKU 总量核验库存/MOQ/step，不能超量或绕阈值 |
| T22 | 件/套/克、非 20g 配件、SKU 多义匹配 | 正确转换或拒绝，不把配件当 hair |
| T23 | 3×35.2750 与负折扣 -5.00 | 按真实 invoice 算法得到一致行额与总额 |
| T24 | 无查价能力访问 quote、订单金额、PI、排序 | 金额不返回、PI 拒绝，无隐藏字段泄露 |
| T25 | 同键同 body 100 并发提交 | 一条 request、一份快照、一个接受事件；回放原结果 |
| T26 | 同键改 body、同 quote 改新键 | 冲突且不新建第二请求 |
| T27 | 订单 commit 后模拟响应断开，报价随后过期 | 原键回查/回放仍找到原单，不要求新建 |
| T28 | commit 前故障/数据库回滚 | 请求、明细、quote消费、outbox 全部回滚 |
| T29 | 创建报价后撤目录/权限/价格变化 | 提交失败或差异确认，不使用过期授权 |
| T30 | 未知运费、0运费两种提交 | 未知 total=null 不建 PI；确认0费用才允许包邮口径 |
| T31 | 替换/过期提案的旧接受请求 | 409，不接受错误版本，不把 A 的 revision 关联 B |
| T32 | 两人同时接受同提案 | 幂等成功一次，接受人记录稳定 |
| T33 | 确认后再次改变价格/地址/数量 | 新修订与再次确认，不静默覆盖 |
| T34 | 客户取消与员工 approve 并发；取消成功后用旧/新 If-Match 重试，同/不同 reason | 一个合法后继，不出现 cancelled 又有新 PI；同 reason 回原回执，不同 reason 返回 IDEMPOTENCY_CONFLICT，当前身份/能力仍须有效 |
| T35 | 结果确认期间改购物车/换账号 | 原操作冻结，不把同键内容/归属换掉 |
| T36 | outbox 入队后禁用/转交，最终prepare与撤权两种提交顺序，通知重试 | 撤权先提交则取消或解析新负责人；prepare先提交的在途窗口明确不可召回，不含金额/地址/能力token；SMTP不持DB事务，原订单保留 |
| T37 | 两个业务员/浏览器同时 approve | 一条 conversion、一张 PI，不产生回款意图草稿 |
| T38 | invoice flush 后故障、关联前故障、commit断开 | 原子回滚或回查唯一结果，不留下孤儿 PI |
| T39 | 发票号唯一冲突 | 仅已知冲突有限整事务重试，其他异常正常失败 |
| T40 | 手工 API 伪造 source_type=portal 或 source_order_id | 拒绝；只有内部 adapter 可建立来源 |
| T41 | 删除门户 PI / 清 ingest / 再 approve；本地作废成功后响应断开，原 If-Match/原body重试，再改reason或invoice_document_version重试 | FK/删除保护阻止；永久 lineage/tombstone 不重建；原命令回原成功回执且不重复作废/审计/outbox，异载荷409 IDEMPOTENCY_CONFLICT，撤权后仍拒绝私密回放 |
| T42 | 发票缺项校验不通过 | 不给客户发布半成品，不自动填0运费通过 |
| T43 | 发布后内部改 PI，客户并发下载 | 老发布撤回/版本不一致拒绝，不静默交付新版 |
| T44 | 员工传另一张 invoice_id 发布 | 必须 request-conversion-invoice 同域绑定 |
| T45 | 修改行别名进行 PI 渲染 | 金额/SKU/行数与该 invoice版本一致；内部定价不受影响 |
| T46 | 建 PI 后观察 OKKI/库存/回款接口 | 无外部写请求、无占用/出库/实收；仅本地草稿 |
| T47 | 邀请/映射/订单 outbox 服务宕机恢复，映射发布与入队间故障、并发展开、旧修订替换、按access查询/恢复 | 发布与入队原子；每成员唯一mapping_mail、跨access/类型不可读不可恢复、旧修订取消；有界重试可追踪，邮件可重复但不增映射版本/业务状态；回执丢失与权限变化覆盖 |
| T48 | 桌面1440px、手机390px/320px、键盘 | 可完成全流程，无不可达控件/整页溢出 |
| T49 | 旧请求晚返回、新账号已登录 | 不渲染旧账号结果，清除原PI/价格缓存 |
| T50 | 图片/字体失败，长色名/长地址 | 页面仍可用，按钮不被挤出，换行合理 |
| T51 | 表单错误、加载/无货/未知库存、reduced-motion | 文案准确，可恢复，焦点和状态可访问 |
| T52 | UTC/非东八区服务器，北京23:59:59与次日00:00:01分别提交、次日重放原命令 | 完整请求号及提交/审计/outbox时间按北京跨日；原请求号/时间/快照不变且无新增业务事件；PI日期、HTTP及前端展示一致；JWT按UTC epoch，协议例外有登记 |
| T53 | 跨站缓存、预览、同域员工与客户角色 | 无客户数据共享缓存，无预览到真实登录提权 |
| T54 | 登记为兼容的旧制品在保留新schema的隔离库实际启动，关闭新提交/建票并暂停worker，再恢复当前worker新PID | 新命令拒绝；订单/PI lineage及pending/sending任务完整保留；现存PI版本/删除保护仍生效；原任务可按租约和幂等规则恢复，不删数据或重复建票 |
| T55 | 员工/角色/权限/代办/归属/外部身份变更分别与 approve 并发 | 全部上游入口先取得 authority 屏障；撤销先提交则拒绝，不能只测门户停用 |
| T56 | 提案接受前到期、接受后审批前到期、重启、跨日，带微秒创建并回读三类修订 | 付款快照/秒精度expires_at与content_hash稳定；新接受/审批到期拒绝；不延长原提案 |
| T57 | PI 发布→内部改运费→后续提案→客户接受→再次发布 | 主请求始终 invoice_created；同一个 invoice_id，总数不增加，客户只下载已接受版本 |
| T58 | can_order 撤销后旧页面 accept/reject/cancel | 管理撤权后旧会话三路均401；重新验证邮箱获得当前会话后三路均403。无修订/接受人/订单状态改变；新会话读取按保留能力返回或裁剪 |
| T59 | approve/accept/pi-proposals/reject成功断线后原If-Match重放；提案到期/替换、库存/价格503、同PI版本新If-Match重提；拒绝同/异reason和双会员竞争 | 原成功回执及首次actor稳定；异reason409；合法新命令生成新revision、旧回放不激活旧修订；后续提案/拒绝不增PI数量 |
| T60 | 校验失败建票→修正提案→重新审核 | 失败 conversion 完全回滚；只有失败审计，无唯一键永久卡死；最后仅一 PI |
| T61 | 邀请/OTP密文读取、发送回执丢失、过期/重启、prepare前后撤销两种顺序 | payload/日志无明文；仅受限worker解密；撤销先提交不发送、已授权在途窗口明确；重试不增授权，成功或到期清密文 |
| T62 | 各现有 PI 编辑/关联修改/脚本入口与发布/下载并发；旧hash版本合同回归 | 客户可见变更均升 portal_document_version；共享锁序，撤回旧 publication；无未接受版本外泄 |
| T63 | 客户接受 A 修订后内部变为 B，重放 A 接受/发布 | 仅返回 A 原回执与当前待确认状态；不重新发布 A、不误发布 B |
| T64 | 全局屏障竞争、慢库存/邮件服务、MySQL 锁超时 | 无外部 I/O 持屏障；锁等待有界失败可回查；记录 P95/P99，不跳过鉴权换吞吐 |

### T52 时间边界的证据要求

同一隔离环境冻结北京时间到23:59:59及次日00:00:01，分别使用不同key创建报价和两个新意图的提交请求；记录完整请求号、提交时间、落库时间、修订hash、审计与outbox时间。次日以第一单原key/body回查和回放，断言原业务快照、首次提交时间和回执稳定；会话续期须与业务字段分开比较。随后完成客户确认与首次建票，PI业务日期按实际建票的北京日期，不沿用原提交日期。原提案的到期时间不得因跨日或重放延长。

用实际HTTP时间字段验证前端固定Asia/Shanghai的展示，包含naive北京时间和Z/offset等价时间，避免二次加8小时。JWT签名与iat/exp须实际校验UTC epoch及有效期；业务DATETIME与门户outbox租约当前均采用北京时间，不以“协议例外”将普通审计字段改为UTC。仅测试日期工具或快照hash不足以关闭T52。

### T54 回退演练的证据要求

先登记旧制品实际版本及制品摘要、支持的schema revision、现存门户PI版本递增/发布撤回/禁止硬删保护能力，以及发布入口的兼容判定；schema领先候选代码时按项目规则阻断，不能用stamp/downgrade绕过。没有兼容制品时记录T54未通过，不编造一次回退，也不用当前制品切换配置冒充旧制品回退。

演练前在隔离库建立待审核请求、现存PI与待通知任务，留存业务及任务快照。关新提交/建票、暂停对应worker后，验证worker不领取或投递任务；以全新命令验证拒绝且业务数据不变；合法既有回执读取/回放不算新写，仍按当前身份和总开关决定能否读取。旧制品必须实际启动并验证PI版本/删除保护，只有health成功不够。明确重新启用后恢复当前worker，记录新PID、租约到期、原任务状态及投递次数；有效旧租约不得被新PID抢占或提交完成；保留至少一次投递可能重复通知的边界，但不得重复建票。单独的DDL保留、停站拒绝和worker重启测试不能替代此连贯演练。

### 回款旧入口的补充验收

以下RCP01–RCP08为既有T55/T62/T64的具体子场景，不新增或标记完成T编号。归W02/W05共同整合；本轮仅写规格，没有运行这些新反例。使用隔离MySQL、真实员工登录/JWT与实际路由/服务。准备两个财务归属不同的Invoice、独立Receipt、一个共享凭证/多单Batch；需要门户PI的用例先形成真实永久谱系。每个拒绝案例均先证明原主体原动作能成功，并在恢复授权后证明合法动作仍可用。

| 子场景 | 可区分验证与完成证据 |
| --- | --- |
| RCP01 停用/移除角色/撤receipt动作权限 | 保留实际登录旧JWT及有效body。用真实管理写入口提交撤权：停用或移除全部角色时读写403；移除某接口全部OR动作权限时该接口403；仅撤write而保留read时读阳性、void/retry403；仅撤read而保留write时相应OR读入口仍阳性。逐入口冻结实际OR集合（含凭证接口的invoice权限分支），OR仍有任一合法权限即阳性、全部撤除才403；AND缺一必需动作即拒绝。不得把OR误测成AND，不以422或初始缺对象当通过。精确DB快照无业务变化、无文件泄露/投递；当前恢复后新合法动作阳性 |
| RCP02 撤receipt:read_all/旧super_admin | 保留相应JWT，先证明他人财务归属对象原可见；撤销后对象/凭证404、列表/金额/候选/计数无外溢，本人合法数据仍可读。仅保留read_all而无对应write/admin不能执行写动作；不以门户read_all替代财务范围 |
| RCP03 财务归属/代办变更 | Invoice范围或invoice_context有效代办在期间改变，旧对象缓存/JWT不得继续扩大范围；历史Invoice归属不会因门户客户转交自动改写。证明两种授权按各自领域作用 |
| RCP04 撤权与本地写竞争 | 固定屏障两种提交顺序，撤权先提交则拒绝且Receipt/Intent/Batch/分摊/任务不变；写先提交则一次合法业务变更及审计，后续新动作拒绝。保存实际锁等待/根事务证据，不能只用sleep制造竞争 |
| RCP05 慢远端证据与中途撤权/关开关 | 外部取证前阻塞，独立连接证明authority/Invoice/Receipt行锁已释放，实际管理撤权能提交；恢复取证后最终写拒绝。分别改变绑定/版本/财务状态，要求409且原对象不被覆盖；关开关不退回历史主体 |
| RCP06 已外发结果与重试 | 授权新动作、持久执行身份后真实受控供应商替身返回成功/unknown，再停用/租约接管；原事实保存但不覆盖新执行、不误发第二次。uncertain不得以retry进入pending，合法definitive failed按原规则重试成功 |
| RCP07 批次/共享凭证混合范围 | 同批一张有权一张无权，读取/作废/凭证均统一404且整批状态、子回款、分摊不变；全部有权后合法整批成功。不能只检查创建者或第一张Invoice |
| RCP08 原请求重放/下载与旧普通业务对照 | 既有创建幂等命中无新增回款/日志/手续费/通知/外发；撤权后同键不返回私密结果。门户客户PI和受控商品图片下载按各自发送前复核契约；既有回款凭证读取按03的1.35首业务DB授权时点，合法在途慢读可200、后续请求拒绝，不新增响应前重验，已授权在途字节无法召回；未安装协议的普通业务基线可运行，已安装门户PI关提交后永久保护仍有效 |

源级调用链检查只证明设计缺口，不能替代上述HTTP/MySQL执行结果。外部替身明确记录证据边界，不宣称真实供应商或存储验收；仅补void一条的403也不能关闭RCP01–RCP08或I81。锁超时/进程中断、原始SQL、后台Receipt投递/恢复、其他结算/维护入口仍各自登记，保留原开放门禁。

## 测试层次与执行条件

单元层验证金额、规范化、权限谓词、hash、状态转移；SQLite 可辅助，但 MySQL 隔离库必须覆盖行锁、唯一约束、collation、FK、Numeric 舍入和并发。HTTP 集成层覆盖 Cookie/Origin/CSRF、真实路由顺序、字段裁剪。端到端层使用两个业务员、两个客户、一个管理员；不能只在前端切换演示角色。

故障注入在 quote消费前后、request commit前后、invoice flush后、publication前、commit响应丢失、邮件供应商接受后连接断开设置可控屏障。预期状态以数据库行数、唯一键和引用完整性为证据。

严禁加载指向共享生产库的 backend/.env 运行写测试。隔离库需显式环境标识、独立 credentials 和阻止业务镜像写入的 guard。构建/测试命令在实施后按新增项目 scripts 固定，本轮不编造已存在的 `test:portal` 命令。

## 配置与监控

Settings 至少提供：门户总开关、邀请/下单/建票分项开关、允许 origin、session/CSRF/OTP 密钥引用、邮件配置、限频/有效期、库存时效上限、金额/数量限制、outbox 退避。运行时密钥来自受限环境配置，不进前端、不写文档样例值、不打日志。

另需专用邮件 secret_envelope 加密密钥引用/版本、允许付款条件、提案有效期集合；不能复用会话/OTP/邮件加密密钥。屏障锁超时与竞争指标纳入部署配置，T64 失败不得以移除屏障解决。

监控指标：登录失败/限频、授权拒绝、缺价/库存过期、提交成功与回放、幂等冲突、待审核超时、待客户确认、建票失败/关联异常、outbox dead。日志使用 trace_id/request_id/phase/error_code，个人资料脱敏。不要把客户 ID 作为无界指标标签造成高基数。

有创建写入的进程必须登记 writer；新轮询任务遵守 scheduler 单活。授权状态查询不可用时停止新交易，不从旧缓存继续。

## 发布与回退门禁

1. 填写 B01–B07、域名/证书/邮件验证及数据映射清单；库存口径和实测时效由业务与技术共同确认。没有这些输入不开放真实下单，但不阻止隔离开发。
2. 审阅 migrations，检查所有分支编号、单 head、目标 FK 类型；部署入口完成一次生产 schema 检查。开发机不 upgrade 共享库。
3. 在 deploy/platforms.json 按实际拓扑登记 frontend-portal 制品、反向代理和 writer；使用项目 deploy/deploy.bat prepare-only 再受控发布。不假设新目录会自动进入现有发布范围。
4. 默认开关关闭部署，先受控账号验证邀请和只读目录，再开试点提交，最后开审核建票。正式环境演练需明确授权和可区分测试资料，不污染真实交易。
5. 灰度证据：两个业务员两客户正常链路 + 交叉越权 + 权限撤销 + 同键重放 + PI版本一致。只有所有关键用例通过才扩大客户范围。
6. 回退先关新提交/建票，暂停对应 worker，保留 outbox、订单、PI lineage 和已发消息记录；以兼容 schema 的旧制品恢复页面。不能通过删表、清订单、重放邮件或重建 PI 恢复“干净状态”。

内部发票创建/编辑/删除保护属于 W05 的必需改动，必须在服务层覆盖全部入口，不能只改 Portal 页面。发布前全局搜索来源枚举、创建/删除/编辑调用点，回归现有手工、截图、外部接入与回款关联路径。

## 本轮文档检查范围

本轮仅核对源码与文档契约、进行独立对抗性审查、验证相对链接和结构、运行项目约定检查与本地 Git 巡检。本次文档复核没有执行 T01–T64 的完整业务验收。后续实施批次可能覆盖其中部分断言，其历史结果不能等同于整条规格、真实 MySQL 并发或真实环境联调已经通过；最新覆盖与缺口以 docs/handoff.md 及可复现测试证据为准。不把静态文档审查写成真实安全测试通过。审查结果和剩余门禁以 [对抗审查记录](07-adversarial-review.md) 为准。


## 库存镜像接入配置与历史批次证据

实际代码 `backend/app/portal/inventory_source.py` 经目录、报价、提交及后续校验的
公共观察读取入口调用。默认配置不产生可售观察，不能用查询时间充当库存更新时间。
上线配置必须有如下独立证据：

| Settings | 配置要求与证明 |
| --- | --- |
| PORTAL_OKKI_NAMESPACE | 与客户身份及标准SKU镜像为同一来源；不能跨租户复用ID |
| PORTAL_INVENTORY_OBSERVED_COLUMN | 目前仅支持 synced_at；需确认导入器每次成功获取库存均更新各行此字段，未变数量也更新；仅记录最后业务修改时间不合格 |
| PORTAL_INVENTORY_SOURCE_TIMEZONE | 明确 naive 值为 Asia/Shanghai 或 UTC；带offset/Z的值按自身时区转换到北京时间，不能按开发机时区猜测 |
| PORTAL_INVENTORY_UNIT_BY_SKU | 逐个 product_id:sku_id 映射源数量单位代码，如 g/piece/set；不得从产品名中的20g推断enable_count按克。需与目录inventory_unit一致，由conversion_factor换算销售单位 |
| PORTAL_INVENTORY_MAX_AGE_SECONDS | 同步周期与可接受时效共同决定；默认120秒，不能为掩盖停滞随意加大 |

数量契约为非负、最多18位整数且可精确表示6位小数，单行和合计均不超过
999999999999999999。超精度不四舍五入，FLOAT源不作为精确数量；确认实际源的
DECIMAL precision/scale或整数类型。库存聚合仅针对标准product+sku和活跃记录，
不叠加生产在途。每行都须有可信且未过期/未来的时间，采用最早时间表示整体口径。
缺记录为unknown，明确0为unavailable；负数不能与正数抵销，错误不泄露到客户响应。
上游重复记录、漏删仓库行及不完整同步也必须在导入器侧得到排除证据。

以下为库存接入批次历史记录，不是本次复核重新执行的结果。该批次45项隔离SQLite/精确驱动值测试覆盖按SKU聚合、单位与时区、北京时间跨日、
最旧时间、坏行、精度边界、批量查询，以及真实SQL源经目录→报价→提交；提交时
库存变化阻断新单，成功订单的幂等回放不依赖当前库存。独立审查发现的精度P2已
修复复核。全门户516项通过，仍有2条既有Query.get弃用警告。没有执行真实MySQL
库存采样、同步器刷新语义验证、并发库存预占或生产配置写入，不能据此关闭B02/W07。


## 业务通知配置与验收补充

- PORTAL_NOTIFICATION_ENABLED 默认 false；启用须同时打开 PORTAL_ENABLED 和 PORTAL_MAIL_ENABLED，并提供 PORTAL_EMPLOYEE_ORIGIN。后者必须是无路径/查询/片段/凭据的可信 HTTPS origin，仅非生产本机允许 HTTP。不得从请求 Host 推断员工入口。
- scheduler 单活，业务通知任务每 5 秒领取一次，max_instances=1/coalesce；worker 入口再次检查开关，关闭时不打开数据库。已有认证邮件任务独立保留。
- T36/T47 补充：客户身份原地变化、账号撤销、邮箱验证撤销、员工权限撤销、负责人转交后实际收件人、多人部分失败、重复展开、旧租约完成被拒绝、SMTP 前过期不得记成功、错误脱敏、SMTP 期间无数据库事务。
- 本地 SQLite/模拟邮件测试不证明真实 SMTP 可达或 MySQL 并发正确。上线前仍须在隔离环境验证真实邮件回执、单活调度、重启与跨进程租约；未获真实发送和部署授权前保持关闭。


通知管理验收补充：读隔离/分页/敏感字段排除、read_all不可写、撤权后回执不可读、同键异内容冲突、过期指纹拒绝、失败任务恢复/审计/回执原子回滚、成功后再次原键回放不重排队、禁止恢复sent/取消/处理中/结构损坏事件、HTTP缺键428及额外字段422。UI验证未知响应冻结、迟到拒绝清记录但保留命令、同键原body回放、未知态beforeunload、只读按钮、失败查询清列表和320/390宽度。模拟HTTP测试不替代真实Cookie/权限/MySQL联调。


授权覆盖验收补充：MCP发放/轮换/撤销先取得与Agent身份写相同的authority屏障，旧管理JWT在任何token目标查询前拒绝；轮换提交失败不遗留新token、不撤旧token、不递增屏障版本。隔离MySQL阶段须使用两个真实事务验证：身份写先持屏障时撤销等待；撤销先提交时新身份写拒绝；同库各writer配置一致。SQLite查询顺序与回滚证据不能替代这两个并发时序。


### 真实浏览器与本机隔离后端认证联调（2026-10-03）

新增 `backend/tests/portal/test_live_browser_auth.py` 与
`frontend-portal/tests/liveAuth.browser.mjs`：构建真实客户前端，临时回环 HTTPS
代理到真实 ASGI 客户路由，独立 TCP 来源验证受信代理，没有拦截客户 API。
10 组检查覆盖 Cookie 属性/不可读及不落浏览器存储、会话 no-store、伪造代理拒绝、
Origin/CSRF、双标签退出、旧 Cookie 重放拒绝、重新登录及账号停用后拒绝。
第二次登录实际等待验证码 60 秒冷却，不跳过限频。

此批实际结果为 1 个端到端用例通过（10 组检查）；运行方法及运行时参数见
frontend-portal/README.md。临时证书仅测试浏览器忽略信任错误，未修改系统信任；
测试 QA 邮箱/停用路由仅挂载于 pytest 本机应用，正式应用没有这些入口。
OTP 从加密本地 outbox 读取，无真实 SMTP。客户绑定检查真实，停用操作的员工
principal 为夹具；SQLite 单连接加锁串行，不能证明 MySQL 并发/真实员工登录。
测试服务器结束后关闭；生产 TLS/代理、真实邮件、MySQL 及 B01–B07 仍是独立门禁。


### 客户真实 HTTP 交易闭环（2026-10-03）

新增 test_live_browser_trade.py 与 liveTrade.browser.mjs，提取共享回环 HTTPS
server。实际客户前端选品、报价、提交、接受提案、下载 PI；员工发送提案与审批
走实际管理 HTTP 路由，员工身份/RBAC仍为测试替身，未验证中文后台与员工JWT联调。
从实际认证服务建立的隔离会话开始，登录页面本身由上一节独立用例验证。

此批交易用例1 passed（9组检查）：27×3=81，运费45和包装2后128；客户确认前
审批409；原提交/审批回放只产生1请求/PI/明细/回款草稿/转换/发布；合成另一业务员
读取及审批回放404。实际InvoiceItem使用标准product_id/sku_id/model/color与27/81，
RequestLine和下载PDF使用客户别名，解析PDF校验128及型号颜色。
库存观测和外部辅助查询为夹具，SQLite请求串行，不证明MySQL/真实库存/JWT/生产字体。

真实完整请求编号曾造成390px溢出，已修复：可读订单标题下完整显示可换行编号，
回执、命令通知同样可换行。最终构建29模块通过；1440/390/320提案、390/320回执、
320已发布状态无横向溢出，390截图已查看。共享server提取后原认证用例再跑1 passed
（10组检查）；客户产品鉴权/交易后端未改，不以此替代独立MySQL及B01–B07门禁。


### 隔离 MySQL 迁移增量与事务基础（2026-10-03）

新增独立 opt-in `backend/tests/portal_mysql`，仅接受 mysqld 路径和全新目录，
不接受外部数据库URL。官方MySQL8.0.46 ZIP发布校验值及Oracle数字签名验证后运行；
新datadir、--no-defaults、回环地址、随机凭据，建库前核验实际datadir/port/bind。
显式运行时才启用连接白名单，退出恢复；默认5skipped后同进程SQLite SELECT1通过。

最终004实例5 passed（15.14秒），InnoDB REPEATABLE READ：实际执行176/177，
校验列名/null、FK目标及删除规则、CHECK名称集合、UNIQUE列集合、旧发票号及新增版本；
两个独立连接通过performance_schema确认真实锁等待，覆盖屏障提交/回滚后的读取，
以及重复命令唯一键冲突回滚此前业务修改、首事务回滚后等待者成功提交。测试完无mysqld进程。

基线仅五个上游FK锚点及发票号，员工ID按054迁移unsigned类型构造；不是全部历史
Alembic链或生产schema验证。CHECK表达式、全部类型/普通索引未穷尽比较；并发用例
是屏障/数据库约束基础，不是实际提交/撤权/审批服务的完整并发验收，也不证明旧RR
快照恢复。运行方法与限制见backend/tests/portal_mysql/README.md，剩余门禁继续保留。


### 隔离 MySQL 真实服务并发增量（2026-10-03）

在以上基础上，实际auth/下单/提案/接受/审批/建票及员工停用服务新增8例，单独run-006
8 passed（22.22秒），完整run-007共13 passed（22.48秒）。数据库真实角色权限与客户
绑定检查不mock；独立连接通过performance_schema证明锁等待，覆盖重复提交/审批的
首事务提交与回滚、客户停用和提交的两个先后次序、员工停用和审批的两个先后次序。
已提交交易保留，撤权后的新操作及审批回放拒绝；PI金额128且相关记录不重复。

上游表为合成列夹具，补齐客户来源/联系关系表后通过；不含上游完整约束或全部历史迁移。
门户表仍由实际176/177创建。库存观测、外部客户辅助信息/编号与末端SKU辅助查询为夹具，
无真实HTTP/JWT/SMTP；不能将这8个定向并发用例当成全部状态竞争已经验收。完整历史
迁移链、其余并发边界、真实员工JWT与中文管理端联调、B01–B07配置和试点继续保留。


### 真实员工 JWT 与中文审核 UI 联调（2026-10-03）

test_mysql_browser.py及portalLiveEmployee.browser.mjs将真实登录路由、bcrypt、JWT签发/
验签、实时角色权限与构建后的中文管理端接到同一个本机隔离MySQL后端；仅替换get_db。
预置已接受请求，页面登录→中文审核→实际建票→回放，另业务员列表/详情隔离、篡改JWT
拒绝、真实管理员停用员工后旧JWT读取及审批回放拒绝。独立登录API上下文不替换当前
页面的refresh cookie，无API拦截。1440/390/320弹窗布局检查，最终落库检查128 USD唯一
PI及关联记录、登录审计/refresh记录。run-010单项通过（9组，27.05秒），13项jose依赖
utcnow弃用警告不影响断言。

联调发现并修复订单列表遗漏ACTION_FORBIDDEN中文权限提示；刷新后显示明确提示并
清空列表。初次抽屉关闭按钮选择器不符中文组件，第二次中文输出被Windows默认GBK
破坏，分别修正真实按钮选择器和UTF-8，不改变业务断言。主站3322模块构建通过，保留
既有chunk大小与auth混合导入警告。普通无显式参数14 skipped。

范围仍有限：HTTP回环不证明部署TLS/Cookie；预置待审核不等于本用例完成客户全链路；
关闭抽屉后刷新列表不等于自动移除已打开详情；上游表/库存辅助夹具仍存在。完整历史
迁移链、其余竞争场景、B01–B07真实经营配置与完整试点仍待验证。


最终组合run-011：14 passed（28.09秒，13项jose依赖弃用警告），独立定向审查无新增P1/P2。普通默认14 skipped。


### 历史迁移重放定位（2026-10-03，未通过全链）

新增独立opt-in test_mysql_full_chain.py，要求只选择本文件；混跑在收集阶段拒绝，
不启动数据库。真实历史Auth/钉钉SQL的7+2建表DDL作为Alembic前置基线，不播种账号；
独占无应用writer的临时实例设置123要求的维护标志，再经原env执行upgrade head。
run012无历史基线时停020（缺ark_users，已提交019）；run013补基线后停123维护门禁
（已提交122）；run014满足维护条件后已提交125_invoice_integration，126因缺少绑定的
customer_cutover_contract正确拒绝，1 failed/44.96秒。没有修改历史迁移、stamp、跳过
门禁或伪造批准。chain-result.json明确complete:false，保留提交版本及表清单。

该结果只证明已执行区间和门禁拦截，完整历史迁移门禁仍未满足；需要合规隔离基线及
客户切换测试材料。此前14项门户增量/服务/UI通过结果保持其原范围，不扩展为全链通过。
普通默认现为15 skipped。试点客户/业务员/商品、价格库存规则、域名邮件配置已请求
用户提供，未收到前不设置真实账号、不开放真实下单、不部署或发信。


### 客户站发布接入准备（2026-10-03）

统一publish仅在static_targets登记frontend-portal时调用pnpm冻结安装与构建，未登记
不新增发布机工具要求。platforms只列pending；固定云静态root登记，模板未激活。
办公室只接收既有主站/PM产物。独立审查发现首次登记门户误传办公室可能造成缺目录
激活失败的P2，已修复并添加旧live无门户目录反例，定向复核关闭无新增P1/P2。

发布构建/协调/源码本地回归53 passed，原Uvicorn中间件构造ASGI scope边界3 passed，
不等同实际Nginx/TCP验收。临时目录真实pnpm11.25.0冻结安装（保留策略校验/ignore-scripts）
及Vite29模块构建通过；离线缺策略元数据，按原命令联网读取元数据后成功，未升级依赖。
环境模板由真实Settings校验五个开关false且秘密/绑定为空。说明和未激活HTTPS模板见
deploy/customer-orders.md、deploy/nginx/customer-orders.conf.template。

没有执行deploy.bat、SSH、TLS申请、Nginx安装/重载、迁移或SMTP；已登记云目标的实际
激活与Linux静态语义仍待授权环境验证。域名/TLS/后端归属、B01–B07与历史迁移切换
材料未齐，不能因本地构建通过启用真实下单。

### T52 隔离实现证据（2026-10-04）

test_mysql_beijing_midnight.py现实现本条核心跨日断言。应用无参默认时钟通过core.time的datetime替身模拟UTC/洛杉矶，MySQL session是真实SET +00:00/-07:00；宿主时区未变。两单提交、首单实际HTTP原键回放、完整业务/outbox/会话行比较、Fresh Session回读审计与PI建票日期以及JWT签名/有效期均有实际结果。HTTP投影由真实客户路由返回，浏览器另消费其原naive字段及等价Z/+08字段。

最终180批次MySQL2pass22.48s、真实Chrome12组pass；Node presentation4pass（其中新时间项1个）。178/179/180重叠不相加；测试层次与替身边界见对应README及交接文档。完整历史迁移、生产时区/代理环境、其他UTC消费者和T54回退演练不能从本组通过推断。
## 站点配置与导航键盘验收增量

frontend/tests/portalSettingsKeyboard.browser.mjs扩充T48/T50/T51的站点配置与导航证据：1440/390/320、reduce及no-preference两种动效设置、合法最大名称/条款代码/说明/联系人/邮箱/WhatsApp/原因、实际字体请求失败、具名加载、重复错误焦点、编辑撤销确认、未知保存冻结与GET恢复、原生beforeunload取消、读取/保存拒绝清私密、折叠导航和原生外链Enter。以对应批次实际result/日志及handoff为证；不能把接口截获当真实权限或数据库证明，也不能以站点配置一页关闭T48全门户流程。旧popup关闭期间的visible不是焦点完成证据；测试等待真实activeElement和实际命中几何。已有站点设置与客户账号指针回归保留，其通过不替代账号弹窗完整纯键盘验收。

## 账号邀请与访问管理键盘验收增量

portalAccountsKeyboard.browser.mjs补T48/T50/T51账号操作这一组证据：1440/390/320，reduce与正常动效，合法最大邮箱/联系人/公司/原因，重复校验焦点、具名加载、确认同步撤销、真实beforeunload取消、unknown邀请原key/body重放、普通账号unknown仅GET、读写拒绝后的资料清理、未验证邮箱恢复invited、撤销邀请、暂停与价格撤销保留商品授权、当前触发按钮焦点及父详情关闭后的迟到刷新不夺焦。195/199分别真实复现错误不聚焦及旧刷新夺焦；最终200/201在200构建上三宽通过，逐项证据与范围在handoff。既有portalCustomers浏览器202也通过。

本批API全截获，合成员工权限、Map去重和模拟写数量均不等同真实RBAC/持久化/SMTP验证；401和真正身份切换时序未单独覆盖。账号操作这一组补证不关闭客户开通、目录配置、身份复核等其余管理UI，也不关闭T48/T50/T51全条或T49/T53/T54/T62/T64门禁。


## 客户开通与共享规格选择验收增量

portalOnboardingKeyboard.browser.mjs补T48/T50/T51开通这一组：三宽、两种动效、100公司/负责人、128标准型号/颜色、重复候选/商品错误、具名加载、商品过滤保留授权、键盘原生移除与确认失效、私密资料遮蔽、unknown冻结及beforeunload取消、GET503/未查到/404、原body三次一致、draft完成后详情焦点。race模式另固定商品403到达创建sending后，证明原绑定/body仍用于查询和恢复；idle拒绝父级反馈同时验证。

203实际错误不聚焦、205实际手机规格越界、206实际在途创建恢复目标丢失；207产品构建后212/213最终默认路径与208/210 race路径三宽均通过。全文cell检查的空数组假阳性经独立审查补强，212/213等待真实cell且数量/文本/换行断言通过。211既有开通、商品授权及身份复核回归通过，原商品授权回归仅改新的移除按钮定位，交易断言未弱化。API/权限/创建结果仍为合成夹具；未模拟初次DB commit、401或真实身份切换时序，不据此证明后台幂等/RBAC。CatalogAccess与BindingReview完整键盘仍待验；T48/T50/T51全条和生产试点不因本组关闭。


## 商品授权与身份复核键盘验收增量（I26–I28）

frontend/tests/portalCustomerReviewKeyboard.browser.mjs在最终224构建上使用真实Tab/Enter/Space/方向键与输入，不用click/fill/强制focus代替操作。API/员工身份全部截获为合成数据。225 reduce/226 no-preference商品授权三宽每宽7次模拟PATCH；230 reduce/231 no-preference身份复核三宽每宽6次模拟POST，均exit0/pageerror0。227/228为补强截断夹具前的结果，不当新夹具证明；各重叠运行不累加为独立业务测试。

覆盖重复错误与焦点、503、409草稿保留、500字原因与100字公司、编辑撤销确认、unknown冻结/Escape、真实beforeunload dismiss且写计数不变、GET失败/403、私密清理、仅GET核对且不报原写成功、成功刷新后返回焦点、父drawer关闭后迟到刷新不夺取新搜索、原控件禁用回详情刷新。商品辅助GET403在PATCH sending时到达，直到出现unknown后才按原access读取，写次数不增加。绑定上下文仅1000/总待办1002，实际跨第1/2页选order-1/order-21并限时365天，body/fingerprint/If-Match严格相等；重绑只发identity_id，不夹带assignment/历史授权。

229既有商品授权10场景4写、身份复核12场景3写、客户账号10场景6写和开通11场景5写全部通过；前两旧脚本只同步拒绝GET为隐藏私密+明确核对恢复，原body/version/empty/write-count断言保持。Node portalAccess.test.mjs+portalBindingReview.test.mjs共10项通过；核心命令逻辑没有改动。214/215是真实错误未聚焦失败，223是真实禁用触发按钮焦点失败；218/220是测试对Element Plus空输入/隐藏原生checkbox的观察误判，分别改观察可见选中标签/商品cell，交互断言未放宽。

本组lost在合成version++前abort，不模拟数据库commit；409未模拟并发写者递增远端版本。标准字段128/128属于商品授权场景，不能用结果元数据宣称绑定界面也展示了这些字段。1002全量回执是合成数据，不证明后端全量交接或历史授权数量。T48/T50/T51只补这两个管理流程；其他UI、T49/T53真实经营身份与代理缓存、T54旧制品连续回退、T62全PI写入口、T64性能及正式迁移/经营配置/试点门禁仍按各自证据核验。

## T64 行锁与慢外部阶段验收增量（2026-10-04）

配置 PORTAL_LOCK_WAIT_SECONDS 默认5，范围1..30秒，两个环境样例仅列出变量，不开启功能或修改生产配置。测试必须证明原连接会话值精确恢复，并覆盖正常提交/回滚/关闭、内外savepoint、原生Pool归还、恢复失败连接失效、参与事务超时后拒绝外层提交；其他错误及非参与事务不被转换。

backend/tests/portal_mysql/test_mysql_lock_timeout.py 使用全新自有 MySQL，performance_schema 观察第二独立连接的真实锁等待。客户实际 ASGI POST503、原键查询404、释放后原键创建201/回放200及唯一订单同时验证。上游员工 PUT 的后续用户行等待对比未注册500/注册503，并验证用户/屏障版本未变。四类邮件先真实 claim commit，再门控 prepare 真实超时，释放屏障才执行 finish；零发送、原事件/密文保留及原 Message-ID 成功重试均必须成立，不能在 claim 卡住时冒称 prepare 已验。

与 test_mysql_concurrency.py、test_mysql_services.py、test_mysql_notification_authority.py、test_mysql_pi_download_race.py、test_mysql_load.py 共同运行，保留实际 SMTP 替身连接阻塞和 PDF 渲染阶段竞争证明；没有向外部供应商发信。服务夹具各合成客户使用独立 loopback IP，生产30次/小时规则不变；这不是同IP/NAT限频验收。

100独立连接负载记录提交至commit时长及实际屏障等待P95/P99；完整样本为自有实例下 duplicate-submit-evidence.json，最新结果仅在 docs/handoff.md 维护。运行使用测试README的显式 mysqld 路径和不存在的新 workspace；每次实例实际校验并关闭，不复用旧 datadir、不读取生产 .env。

当前本地库存适配读取同库镜像，没有远端库存客户端；不能声称已实测慢远端库存。行锁有界失败不证明元数据锁、外网、连接池、整体请求时限或生产吞吐，部署后的SLA、若新增远端库存适配的超时验收与 B07 仍待证据。SQLite结果也不能替代真实MySQL竞争。T64只补这些范围，不关闭整体开发或发布门禁。

## 通知界面纯键盘验收增量（I32）

frontend/tests/portalNotificationKeyboard.browser.mjs 使用真实Tab/Enter/Space/方向键与键盘输入，覆盖订单/映射通知、1440/390/320、reduce/no-preference。必须检查重复GET503/写409错误焦点、具名读取/发送状态、20条列表横向滚动、500字原因、修改撤销确认、unknown冻结/Escape和beforeunload取消、403/503/错误scope回执后的原key/body/path重放、成功后的关闭焦点及映射草稿保留。

以实际route门控在GET挂起时关闭通知、Tab到父层其他控件，再释放旧请求，检查读6/写7及新焦点不变；关闭已调用AbortController.abort，因此只证明取消/卸载路径，不证明不可取消旧响应进入Vue回调。脚本检查完整弹窗上下左右边界及页脚按钮。身份切换/强制不可取消响应没有新增证据；未知API默认合成响应不作为严格拒绝接口证明。

运行需设置PORTAL_PLAYWRIGHT_MODULE、PORTAL_CHROMIUM、PORTAL_QA_OUTPUT和回环PORTAL_PREVIEW_ORIGIN，PORTAL_NOTIFICATION_TARGET为order/mapping，PORTAL_UI_MOTION为reduce/no-preference；三宽默认全跑。主站构建、既有两通知浏览器回归及命令/通知/映射单元检查一起验收。当前结果只由docs/handoff.md维护；合成API不证明真实RBAC、数据库丢响应持久化或SMTP，也不关闭T48/T50/T51全条及T49/T53等门禁。

## T62 员工真实 JWT 与远端取证的补充验收

T62 在原全 PI writer/生命周期/旧 hash 合同回归之外，增加以下必须区分的反例，不以 SQLite hook 或模拟 JWT 代替真实 HTTP/MySQL：

- 真实登录后停用员工、撤销 write/sync/admin 或降权管理员，持原 JWT 调用普通 PUT、linked-save、linked-close、linked-resolve；最终当前权限/范围拒绝，业务状态不变。撤权先提交与先回滚作对照；编辑先取得屏障时撤权实际等待，双方提交顺序明确。
- 关联远端订单的普通/关联编辑，在远端回款替身真实暂停期间，独立连接能够取得 authority 并完成撤权或另一次 PI 编辑；暂停期间不能持全局屏障。恢复后分别拒绝旧授权或旧 PI 绑定，不能覆盖新内容。不得仅用立即返回 [] 的替身声称覆盖慢 I/O。
- 远端失败/不完整证据安全 503，业务写入为零；最终写事务不再次调用远端。取证期间本地有效回款、分摊、意图或同步任务变化仍执行原保护，覆盖金额下限和客户/币种/类型不可变限制，核对相关 writer 锁序；替身回款不能替代真实上游验收。
- 本地关闭/人工核对以真实权限、合法失败/不确定任务及实际租约作成功与拒绝对照；远端调用计数为零。正文、旧 edit_version 合同、永久建票 lineage 和未接受发布均不能被恢复入口绕过。

253 日志记录旧 JWT 普通编辑实际返回 200 的反例；255 为此前版本的 21 项 MySQL 通过记录。19:49 文档复核时最新远端预读及本地恢复守卫重构尚未重新验证，不能据 255 关闭这部分或 T62 全条。20:16 实施批已补下列反例，最新实际结果以交接记录为准。当前实现进度以 docs/handoff.md 为准。


## PI 员工编辑补充反例与恢复协议（I33–I36）

真实HTTP夹具使用expire_on_commit=False，CONNECTION_ID在HttpSession after_begin中通过Connection观察，不提前开启业务Session事务。新增期中保留动作权限但撤全局范围的404、直接SQL改明细且不增文档版本但旧hash变化的409；该SQL仅为隔离防御反例，不授权实际writer绕过生命周期。

捕获入口分别拒绝未flush、已flush ORM与Core UPDATE三种既有事务，rollback后原员工仍active。关联命令初次真实服务commit后由ASGI测试客户端丢弃成功响应产生ReadError；原键/原body在远端失败时仍返回原operation，绑定变化仍回原操作、异body409、当前撤权403，均不进行新的远端取证。此为真实服务commit配合客户端模拟丢响应，不是实际网络断线验收。

并发同键测试先让A完成捕获并暂停，再启动B完成捕获并暂停；两者均未结束后才释放A成功提交，保存全业务快照，再释放B。B须200同operation，唯一同key任务、快照完全不变；两次各自必要取证以外零远端调用。它验证保存回执，不调用真实linked-run或发送任何远端订单/回款。

本批仍不证明全部脚本/rawSQL/其他PI写路由、回款writer全覆盖、远端与本地分布式原子、完整经营身份或生产SLA。T62/T64与试点门禁依完整范围核验；功能关闭时原发票行为与既有内容hash合同保持。

### T62 生命周期及校验删除的追加断言

这些断言补充原 T62，不新增一组可以用数量替代整条验收的完成门槛。

- begin/retain/abort 各验证停用旧 JWT、移除角色、保留动作权限但移除全量范围、当前授权成功；撤销先提交/回滚及操作先提交两顺序均保留真实数据库证据。当前授权拒绝时，PI、发布、接受记录、取消元数据和审计不得变化。
- 本地动作通过禁止远端调用探针证明零外部 I/O；有效执行租约不能被人工 retain/abort 绕过；retain 终态后 abort 不得恢复已取消 PI，成功 abort 不自动恢复客户发布。
- validate 分别仅授予 write、仅授予 sync、两者都无、账号停用；前两者可按完整性调整状态，后两者拒绝且无写入。不得把 OR 语义改成 AND 来规避反例。
- DELETE 验证有权员工仍不能硬删门户 PI；有权普通 PI 在既有限制允许时可删除；停用旧 JWT 两类均拒绝。门禁不弱化原回款、远端绑定与证据保存限制。
- 远端已接受操作后主动使原租约失效或由新 token 接管，再返回旧结果：原 attempt 留下唯一不可变安全事实，推进保存重试时钟后重复原结果仍只留一条事实且首次观测/保存时间不变，不能覆盖新任务/PI/发布；当前拥有者核对前不再次外发。操作者停用不丢事实，不解锁新操作权限；伪造 attempt 或串对象拒绝。
- 各入口观察真实锁序，并覆盖回滚和 ORM 缓存边界。外部 refresh/remove/retry/ack、sync、uncertain/resolve、linked-run 与 worker 分别记录授权阶段、外部阶段、结果阶段及租约/token；有效在途结果不丢弃，不因重试创建第二张 PI。

测试本身在准备阶段报错不算业务断言已通过；应在交接中保留失败原因及尚未执行的用例。静态审查认可上述契约也不代表实现已通过这些断言。


### PI写入口候选与核对证据

[PI写入口候选清单](pi-writer-inventory.json)记录invoice/receipt相关路由、服务字段写入候选及源文件SHA-256。它是源码发现材料，配置路由或task/receipt字段不能自动算PI writer；rawSQL、脚本、其他模块和在线实例仍须继续查，不能据候选数量关闭T62。

1.4当时实现快照（后续remove接入见1.6与交接）：三个本地取消动作与撤销的两种顺序；validate的OR能力与作用域、DELETE保护；GET/refresh旧角色和全局范围失效；三处外部取证门控时独立连接在1秒锁等待限制内取得authority和PI；改版/远端绑定/取消token变化拒绝、最终本地回款/意图/分配和pending_delta阻塞、终态/有效租约零取证、固定503错误及先前已提交缓存刷新。外部读全部是受控替身；真实远端调用序列、remove迟到事实、其他同步任务和完整回款writer仍待实施。实际运行结果仅以docs/handoff.md为当前来源。

### T62/F20 执行提交与终态核对补充规格（1.5）

以下为验收规格，不新增 T 编号；1.6已按下文限定范围实施remove，其余入口仍需证据，不能按规格本身判定通过：

- claim 提交前失败、数据库已提交但提交响应丢失、claim后进程退出三类分开注入；按稳定原 attempt 查证，未能确定时零新增 DELETE，恢复只读核对且不换身份重发。
- DELETE已接受而readback超时，分别保留 succeeded/delete_response 和 unknown/readback_observation，首次时间冻结、稳定唯一事件；重复保存或移动重试时钟不增加同一事实。
- 外部暂停期间独立连接能锁 authority 和 PI；期中关闭门户，结果阶段仍按完整 authority/request/conversion/invoice 顺序取得锁，不能反向等待或漏锁原谱系。
- DELETE外发后员工停用：原事实已独立提交而HTTP403，当前权限拒绝不使事实回滚；事实提交失联按原 event_id查证，有界失败503且原claim保留、不再次外发。
- A外发后租约过期，B以当前权限retain，A迟到回读absent：B的retained与publication不变，A事实保留；GET显示待核对，授权只读refresh能追加核对证据，零DELETE且不改本地终态。核对后再来新事实须重新提示；另设核对远端观测门控，在其观测后/最终提交前插入迟到absent事实，最终集合变化409、零reconciled追加、待核对保持，不得用旧present观测清除；目标改变或伪造fact/attempt绑定拒绝。
- API、同步审计、浏览器存储均无原始执行token；只有受控安全摘要且按当前对象范围读取，客户不可获取内部执行事实。原 DELETE/refresh 状态与版本合同回归须与新故障注入同时核验。

1.5当时267隔离真实JWT/HTTP反例显示，停用管理员后旧JWT调用remove返回200而预期403（外部接口为替身），当时为开放实现缺口。1.6已修订此入口并取得定向实际验证，不能以这一局部修复关闭T62全条；当前结果和剩余边界由docs/handoff.md维护。

### 1.6 已落地的定向证据与未覆盖项

新增test_mysql_invoice_cancellation_remove.py使用实际bcrypt/JWT、ASGI和独立MySQL连接；仅get_db覆盖，OKKI读写替身。覆盖旧身份拒绝、捕获及外部等待时撤权/改绑定/改版、租约失效/接管、分开DELETE和readback事实、保存重试/全部失败、实际commit后确认丢失、终态核对集合竞争、伪造原身份/额外敏感字段、取消JSON重置及in-flight开关OFF的强制锁序。正常及受控错误响应检查no-store和无token。

InvoiceLifecycle浏览器harness只使用合成身份及严格拦截的API，实际Chrome三宽检查迟到GET/POST、403私密清理、503重复聚焦、切身份/发票清原因及可见几何；旧响应须finished后再检查副作用，截图须等待过渡结束。开发harness不加入生产build入口。当前数量、失败修订及最终日志仅见docs/handoff.md，不累加历史测试数字。

仍不关闭整个T62：初始OFF、实际进程崩溃恢复、outbound_retry/ack/sync/uncertain/linked-run、所有本地财务和脚本writer及完整历史迁移/真实SMTP/COS/经营试点需要独立完成证据。

### 1.7 出库恢复的定向验收

新增test_mysql_outbound_recovery.py使用实际员工登录/JWT/ASGI和独立MySQL连接；覆盖两动作的停用/动作权限撤销/全局范围失效、order/outbounds/receipts锁外门控、期中改版/绑定/任务/终态、同捕获双请求单次迁移、重复确认不覆盖原证据、原delete/regenerate标记不清除。Core更改币种/总金额/UID明确保持旧内容hash和portal version不变，仍要求409且原任务/审计不写。

token用例保留实际ensure_access_token与首次remote.read，fetch_token/_get_json为替身，回款和关联出库观测也为合成；在慢token获取期间另一连接可锁authority+PI并停用员工，最终拒绝恢复。形状用例恢复实际find_related扫描逻辑，remote.read/_read_details取证为替身，验证列表/明细/记录primitive及缺失/null订单引用，必须503不能当无关联。in-flight OFF分别验证撤权拒绝及正常最终authority/request/conversion/invoice SQL锁顺序。当前结果仅交接维护；上述不是真实供应商或出库worker联调。

### 1.8 同步不确定核对的定向证据与开放门禁

本节是1.8时点的证据快照；后续实施见1.9与交接，不能将历史缺证当最新状态。

已有 `test_mysql_sync_recovery.py` 使用实际员工登录/JWT/ASGI和独立 MySQL 事务，仅替换请求数据库依赖。覆盖三个 resolution 的停用/撤权/范围丢失、允许与重复请求、cancel_pending/cancelled/ready 状态拒绝；confirm_existing 锁外门控期间改版/币种/金额/UID/attempt/linked/分摊/取消与 in-flight OFF。Core 商业字段变化用例保留旧 hash/version，仍拒绝且业务快照不变。

该批 `lifecycle_remote.read` 为完整证据替身，token 获取由测试禁止；不能用它证明实际 token helper 的慢窗口。`bind_order` 使用隔离库内自有精简 `okki_orders` 表，保留实际 SHOW COLUMNS/SELECT，仅 schema 指向隔离库；不是真实经营投影、生产约束或真实供应商合同证明。成功执行局部43项与相关SQLite108项的日志在交接记录；不与历史批次相加，也不能计作 T62 全条完成。

以下补充原 T62，保持 T01–T64 编号；均为尚需证明的门禁，不能按文档已有文字判通过：

- 原 sync_attempt 活租约、linked 活租约/不归属/状态错误在请求开始及锁外期间变化：拒绝，初始拒绝零远端读，期中变化零业务写；不能抢原执行权。
- 真实 token helper 保留，仅外部 fetch/HTTP 门控；另一独立连接可取得 authority 与 PI 后撤权，最终拒绝且无恢复写入。不得用整个 read 的替身冒充该证据。
- 两个 confirm_existing 重叠捕获、同一远端门控放行：仅一处成功，另一409，唯一 verify_update；本地 bind/clear 并发也验证真实 InnoDB 等待和单次迁移。
- 成功业务提交后、当前响应授权前撤权或降范围：403/404、no-store、零旧私密响应；原 verify/bind/clear 日志、UID、状态保持唯一已提交，不误回滚已确认业务。
- I48：实际纯验证器已复现数字等价UID漏拒绝；修复后先以两条不同 product/SKU、无本地 UID、远端 `"501"`/`"0501"` 反例要求拒绝，再真实HTTP证明原状态/UID/attempt/linked/分摊/日志全部不变。两条行的产品、数量、单价、小计与总金额必须完全匹配且都无本地UID，不能沿用501/502锚定夹具后因502缺失误通过。以两条不同规范正UID作为成功对照；另测 bool、0、负数、前导零、浮点、指数、Unicode 数字、缺失 UID及合法整数/规范文本。身份格式与业务不匹配按03各自固定错误分类断言，不以409/503宽集合替代。纯函数拒绝不能代替HTTP回滚证据。

1.8时点I48开放；这些当时缺证不自动等于其他代码缺陷。文档交付可以完成，整体开发与试点门禁不能据此关闭。


### 1.9 原单核对UID及并发证据

新增纯身份测试使用两条无锚定行/不同SKU且全部商业数字一致的反例；实际HTTP同前提验证非法身份固定409、合法独立身份成功。业务快照包含Invoice/Item/SyncLog、Receipt/Intent、linked、请求/修订/命令/conversion/publication/amendment/audit/outbox以及完整任务/Allocation，不只检查响应或状态字符串。原订单坏基本身份503与同原单明细错误409分别断言，已取消/非uncertain/活租约初始拒绝零GET。

postcommit响应门控先在独立连接确认原结果已提交、唯一日志和attempt清除，再停用或降范围，要求403/404及无旧私密结果，原业务保持。token用例保留actual ensure_access_token和lifecycle_remote.read，仅fetch_token/request替身；其他原订单读取仍为完整证据替身。慢token期另一连接在1秒行锁限制内能取得authority+PI并撤权，最终拒绝，外部阶段未提交临时token。

本地并发门控识别本次new恢复日志，实际flush并确认ready/not_synced/attempt=None后停在实际commit；不能依赖不发生的文档版本增加。root/savepoint可能重复产生同连接事件，先收集第一请求连接再明确取得不同的第二连接，performance_schema.data_lock_waits证明真实等待；200/409及唯一原日志断言保留。原单两readonly capture通过独立远端门控证明只迁移一次。

bind使用每PI独立合成目标，实际SHOW/SELECT与错客户/错名称/缺失镜像拒绝保留。自有精简投影表没有证明全生产唯一约束或历史schema。正常sync/linked-run/worker、初始OFF、commit确认丢失/process crash、真实供应商/投影口径、完整财务writer与试点仍待证据。

### 1.11 普通推送与迟到事实的定向验证

test_mysql_order_push_execution.py 与 test_mysql_order_push_recovery.py 联合既有 test_mysql_sync_recovery.py。实际 bcrypt/JWT/ASGI/独立 MySQL 与原 token helper、HTTP POST 解析、receipt arm、库存 reserve/finalize/release 服务保留；仅 fetch_token 与供应商 httpx.post/GET 为替身。实际 stock balance/ledger 验证成功扣货、明确拒绝释放、未知保留，claim/事实/收尾 Session.commit 的前后确认丢失验证零或单次外发及唯一安全事实。实际出库 followup 整体边界被替换，不能声称它或 worker 已通过。

补充 T62/T64 的区分性断言：凭证窗口独立连接取得屏障/PI后停用、降范围或更改商业/明细/附件/意图/任务；重叠 capture 仅一处 claim/POST；外发期间期中 OFF 保留强制锁序与当前响应授权；401至多刷新一次，撤权后零二次POST；当前明细和删行快照的坏 UID/结构/重复身份在凭证前拒绝，凭证缓存实际提交并复用；已接受但真实库存 finalize 失败保留原预占/订单且阻塞再次 sync。

迟到事实在实际人工 clear/bind 后抵达，必须使旧核对失效；只能 GET 原 accepted 单、纯验证完整商业及 UID，再合法 bound/unbound 核对。GET 期间追加新 FACT、撤权/改商业或 active receipt lease 均拒绝；伪造 actor/inventory/token 不能留证。正常 bound/clear 并发的真实 InnoDB 等待沿用原 suite；普通推送的重叠线程门控不冒称等待表观测。最终数量与失败历史以交接为准，不相加历史批次。

开放：迟到 ready 分支前端摘要/入口、遗留 followup/linked-run/worker及全 writer、初始 OFF、真实进程崩溃、完整 upstream schema/历史迁移与回退、真实供应商和 B01–B07/SMTP/COS/双业务员双客户试点。

### 1.12 安全摘要与恢复可达性证据范围

test_mysql_order_push_summary.py 实际 JWT/HTTP/MySQL 验证最小字段、零业务写/零外部调用、当前停用/动作与范围、bound/unbound原引用和恢复后风险清除；联合普通推送/迟到恢复。原 cancellation refresh 的 GET/权限案例另作共享端点回归。实际数量、失败夹具与最终终态均只以交接为准。

portalOrderPushRecovery.browser.mjs 使用实际组件，在1440/390/320与 reduce/no-preference 下验证严格 resolver body/捕获引用、500字/不足10字、未知摘要不出现核对按钮、503只GET不重发、失败焦点、Escape返回、旧POST换账号/旧GET换发票响应 finished 后无副作用、403/404及执行拒绝清私密、同账号角色清依据、真实客户端401跳转合成登录页。最终错误断言覆盖401之后；focus/fill+Enter证明处理器和焦点，不声称全程 Tab 可达。原 portalInvoiceLifecycle.browser.mjs 三宽回归保留取消行为。

测试预览仅127.0.0.1且禁用后端proxy，所有根/api/响应模拟；不拦截/src/api/模块。构建完成、截图/几何与无pageerror只是局部UI证据。完整页面真实API、经营试点、followup/linked-run/worker、全writer/迁移/回退及供应商/SMTP/COS保持独立门禁。

### 1.13 T62/T64 后续出库排队的追加验收（I52开放）

已有303实际HTTP/MySQL反例：供应商库存取证期间，独立当前授权事务停用员工并提交；最终HTTP403、原推单POST一次，但任务waiting_stock→pending。1 failed/1既有jose warning/23.16秒。该失败证明局部本地队列副作用，不证明真实供应商出库已创建；供应商read为替身，没有真实外部写。原订单成功已在撤权前提交，不能要求全请求回滚或据403判断无副作用。

以下断言追加至T62/T64，不另加验收编号。每例在并发事件提交后捕获全业务快照，最终比较PI/items/永久谱系/publication/任务/回款意图/分摊/附件等；日志与不可变原外部事实按其明确追加规则独立比较，不能用“允许任何日志变化”掩盖写入。

| 场景 | 区分力与必需结果 |
| --- | --- |
| 取证前及inventory/order/list慢窗口中停用员工、撤动作权限或失去范围 | 实际JWT/HTTP+独立连接；403/404且原已成功推单保留，followup业务全快照不变；POST总数仅原推单，不新增履约外发 |
| 慢窗口中修改币种/金额/UID/附件或回款意图，旧hash保持不变 | 最终HTTP409；零队列/当前PI改写，证明使用全绑定而非旧hash |
| 等待任务被worker接管、新租约/取消/关联操作或新迟到原事实提交 | 保留新拥有者和原事实集合；不重置token/lease/状态/原因，不消费旧核对集合 |
| 供应商错误身份/商业行、歧义UID、分页不全、缺字段、503或前后订单不同 | 身份/形状/不可用固定HTTP503，可信但商业绑定或前后证据不同固定HTTP409；零队列写；无原供应商正文 |
| 合法库存齐全、仍缺货、pending再生成、删除后新成功代次 | 每个拒绝场景配成功对照；保持各原合法迁移，不通过禁用followup或跳过测试取巧；非create/update成功日志不授权再生成 |
| 供应商等待时独立连接取得authority/PI/task；期中总开关关闭 | 真实锁等待观测及有界取锁证明锁外I/O；完整原执行锁序仍生效，不能回落legacy |
| 最终迁移先持authority，撤权随后发起 | 两个真实连接及锁等待证明撤权等待；迁移commit则该次合法结果保留，迁移rollback则零后续写，撤权提交后新迁移拒绝；任务与审计原子 |
| 队列提交确认丢失、同一已捕获推单代次重复处理及两次后续恢复交错 | 只回查原队列/代次与原推单事实，不重调普通sync、不覆盖新任务；原事实不丢失。不把没有稳定命令身份的普通sync新请求视为原命令回放；外层未知仅GET原记录 |
| 既有出库更新与实际worker | 单独验证外部claim/一次发送/原不可变事实及迟到结果fencing、验货版本保护；queue局部成功不作为此项通过证据 |

I52未修复/未复跑通过前阻断对应普通同步后续链路上线；还须继续完成既有完整writer、迁移/回退、真实供应商/SMTP/COS和经营试点门禁。本轮只是文档审查，未新启数据库写测试。

### 1.14 后续排队的实际局部证据

最终308独立MySQL联合107passed/119既有josewarnings/139.44秒：43条实际followup及64条普通推送回归。前版305的91、306的102不累加为最新通过；304合法排队因审计动作17字超过String(16)失败，修为outbound_queue；307同PI借另一远端目标代次实际错误200，修订后409且零读取。失败日志保留。

43项包括三种权限变化×三个供应商窗口、正常齐货/缺货、币种/金额/UID/任务reason/回款意图变化、未知身份/商业/UID与四缺字段、独立连接取authority/PI/task、合法再生成及可信删除、四借用删除反例、三非法代次与同PI另一目标、worker状态接管、期中OFF撤权、真实remote.read/token helper/401刷新、队列提交前失败与实际commit确认丢失。供应商HTTP/凭证fetch及存储/镜像依赖仍为替身，真实JWT/ASGI/MySQL及受控领域服务保留；实际GET/helper两例只替换最外fetch/httpx.get，其余read用例替换整个供应商read。

既有SQLite出库核对72passed/41warnings/14.61秒只回归共享helper提取，未证明新force分支或实际供应商。直接内部followup恢复只证明一次queue/audit和原POST，不能当公开HTTP恢复或跨进程恢复完成。没有前端变更，不重跑无关build。

仍缺：最终迁移先取得authority后撤权的真实等待/commit与rollback两顺序、更多分页/回读/附件/删除/代次事实期中变化、全部related出库更新/worker、linked-run、初始OFF、真实process恢复、完整schema/迁移回退、真实供应商/SMTP/COS和经营试点。I52定向反例通过不是整个门禁关闭。

### 1.15 最终队列竞态与出库身份回归

310实际MySQL定向51passed/53既有josewarnings/79.01秒：原43加8项，包含真实独立连接锁等待的提交/回滚两分支、附件/最新日志/原代次/删除事件四来源变化、分页未完成和二次订单回读两反例。commit-first只允许目标task的status/reason/last_error/updated_at和一条outbound_queue审计变化，其他业务全快照相同；rollback-first全快照相同。删除事件另作全列快照，不能依赖未包含该模型的通用business快照。原POST保持一次。309前版51通过后独立审查指出断言覆盖缺口，强化后另建310全库复验；两批不相加。

311纯规划反例中0100未抛ValueError，1failed/75deselected/1既有warning/1.29秒；不是实际供应商或HTTP出库事故。修订规范身份后312完整既有出库同步回归87passed/41既有warnings/17.14秒：原72加15项（12非法值、两个实际build锚点反例、合法混合及等价重复对照）。实际build拒绝前输入不变且fake POST为空；该套供应商为替身，并不证明外部执行器当前授权、迟到事实或真实provider契约。

8篇开发契约、7工作包、64验收规格和F01–F20设计统计保留。上述运行结果不累计旧批次、不关闭整体I52/T62/T64。剩余门禁包括关联外部出库更新/验货/worker、linked-run、全部财务及脚本writer、初始OFF、实际process恢复、完整schema/历史迁移回退、真实供应商/SMTP/COS和B01–B07试点。

独立审查继而发现真实service路径在builder前尚未校验本地UID、verify按原始载体比较ID。313实际路由/SQLite四反例失败：三非法本地UID预览错误200，合法文本出库ID回查sync_uncertain，4failed/87deselected/6warnings/2.10秒；未执行的后续断言不计通过。前置规范校验、组判重、canonical source_items/snapshot及双侧ID比较后，314在87pass后新用例误预期400（已有接口契约为409）失败，纠正测试状态码而保留全部零写/零builder断言。315最终92passed/46既有warnings/16.76秒（87加3实际预览拒绝、1实际同步成功及1补缺行成功）。312/314前版结果不作为最新版或累加通过数。

实际路由使用_pc_client注入测试身份、SQLite和sync_case供应商/产品builder替身，并非真实JWT/MySQL/provider。零builder调用探针证明拒绝在整数转换前；事件payload/result与原UID不变。合法ID回查要求持久sync_done且POST一次，补缺行返回唯一101。历史持久plan非法身份、active原发送后恢复及完整外部执行器权限/迟到事实保持开放。

### 1.16 出库共享准备的实际验证范围

新增test_mysql_outbound_prepare.py保留actual employee bcrypt/JWT、现有ASGI路由、独立MySQL连接、当前权限/PI锁和实际product builder。镜像与大部分供应商读取为替身。指定窗口的独立事务在1秒锁等待上限内取得authority及PI并提交停用/撤动作/撤invoice范围，原预览固定403/404、财务+shipping event/inspection/photos全快照不变；另覆盖当前仓库绑定、金额/币种/UID/附件/回款意图/任务/验货内容与照片内容/原event变化及期中OFF。

成功对照要求重复preview和实际_prepare的version相同；实际启用invoice-sync通过真实POST parser与token helper、替身HTTP保存同一原出库ID，唯一POST、持久sync_done。含照片的remark变化仍要求确认重验、未确认零POST；fresh跟进成功，未flush/已flush/Core调用方写在自己rollback前独立快照不变。预览提交后撤权保留已授权event，但响应403零version。门控观察已savepoint flush的identity map，不能只看db.new；限定本例request_id。

一例首次token慢窗口保留actual remote.read/ensure_access_token/_get_json，仅fetch/httpx.get替身；其余order/outbound reader整边界替身。一个扫描不完整用例保留actual find_related（空分页），供应商reader替身；不证明正常全分页/详情并行或真实provider。首次和回读坏头/None均需503零event/POST，合法EUR或已出库status2仍409。ACTIVE原计划错PI/错目标拒409，正确目标recover零供应商读取，不当作完整历史计划恢复证明。

本批最新运行、失败历史和数量以交接为唯一来源。初始OFF、现存外发/回查/repair/worker与完整writer、历史迁移/回退、真实process/供应商/SMTP/COS及经营试点保持门禁；不把局部prepare和正常合成POST成功当全T62/T64通过。

### 1.16 提交故障补充验收

四个区分性用例分别在只读capture提交前、真实commit后ACK丢失，以及新sync_idle事件提交前、真实commit后ACK丢失注入。捕获两例要求503、供应商GET/POST均零、全持久快照相同；预览两例要求503及事件零/唯一一条，其他全表逐值相同，后续实际HTTP预览200且事件仍唯一、POST零。门控限定目标请求，检查identity_map与new，以覆盖savepoint已flush的事件。范围不包含已有recheck或verified提交、真实进程崩溃。最终本轮数量与日志由交接维护，不累加前版。

## 1.17 出库 writer 的区分性验收

新隔离MySQL测试文件test_mysql_outbound_execution.py使用真实员工JWT/ASGI、实际token helper/POST parser、产品builder、独立DB连接及全列快照；供应商HTTP/镜像仍是替身，表类型/default来自模型，不能替代完整上游约束或真实供应商合同。SQLite原改号/核对/补缺回归与新enabled路径分别说明。

关键用例覆盖四窗口(token、pending后取证、POST、回读)×当前停用/动作/范围/同ID照片内容变化；外发期间authority/PI锁可取，原accepted FACT保存但当前验货零覆盖；期中OFF与当前event接管；明确401/未知HTTP结果不重发；坏/缺失/他单响应ID不会授权repair；合法单行补齐保留ID/成本/handler；过期SEND在途且无FACT时新恢复零repair POST；两HTTP恢复中旧READ晚到不阻塞已完成原单。

START/SEND/FACT/FINISH分别注入commit前异常与真实commit后ACK丢失。START/SEND故障零POST；FACT故障保留sending，不重发；FINISH与验货版本、overlay、召回审计应全0或全1，原GET恢复不再次增版本。FACT同nonce重存保留首次observed_at，分类/响应指纹不同拒绝；过期scope改namespace/删除零写，普通event更新阳性保留。时间同时覆盖UTC、负时差与北京时间00:00跨日边界。

FINISH后原FACT首次迟到须经当前只读REVIEW，原业务/验货快照不变且preview可继续；GET中新原链观察使旧取证409，原任务不变。当前用例的实际数量、失败历史、复核范围和后续待证由交接唯一维护。尚须扩展真实发送锁竞争/进程崩溃、更多repair失败和真实经营联调，不能按纯规格宣布全T62/T64或试点门禁完成。

补充跨入口warehouse冻结回归：原手动发送后仅撤仓库write、保留invoice:sync，内部warehouse=False恢复403且全快照/读计数/POST不变。test_mysql_outbound_attribution.py包含真实非super_admin登录、有效OKKI绑定和当前姓名的合法同步；另一个源为内部业务跟进恢复，用当前PI所属业务员核对停用原sender，原START不变、POST仍一次、验货召回/updated_by及FINISH分别归当前核对人。后者是内部服务授权验证，不冒称新actor的公开HTTP恢复链。三时间用例验证输入UTC/负offset到北京午夜的租约比较，不宣称实际切换Windows服务器时区。

终态分支须另验：已完成手动任务无新差异、无新FACT时撤销write，内部False入口也必须403，且原业务快照、供应商GET和POST计数不变。跨actor验货恢复分别覆盖submitted自动召回和draft真实版本更新；draft更新人必须为当前核对人，不得伪造召回audit。此类新增反例与前版成功用例分别保留，最终数量不累加。

双请求门控另覆盖内部False请求前置commit后暂停、另一真实JWT手动True请求完成、前者继续：409且供应商读/POST计数及全持久快照不变。正常active pending、过期GET恢复、终态lateFACT REVIEW、首次发送保留阳性对照，防止统一expected_binding后误拒正常恢复。

上述前置→prepare竞争中，手动请求A走实际员工JWT/HTTP路由；内部False请求B走实际Session服务入口。两请求真实并发，不宣称两个公开HTTP请求的全链验证。


## 1.18 自动出库 worker 的区分性验收与切换门禁

选择 test_mysql_outbound_worker.py，并与实际 execution/attribution/prepare/followup-authority 文件联验。worker 测试直接调用实际后台服务和 Session/run_once，使用当前方舟角色、真实 MySQL、产品 builder、token helper/POST parser、实际关联列表/详情扫描；供应商 HTTP、remote.read 与 serial 证据仍为替身。不是员工 JWT/ASGI worker API，也不是实际新旧 Node 进程联调；精简表实际列类型/default 不代表完整 FK/UQ/历史迁移。

新增回归包括：单POST完整合法头阳性；停用/撤动作/撤PI范围×order/list/stock/serial/POST窗口，独立连接可取 authority/PI 锁；撤权后仅原 FACT 追加，全业务/原 shipping 行不变；错/缺仓库、处理人、汇率保持 uncertain 零FINISH；缺/空/坏占号明细零claim/POST与合法他单备用号阳性；永久删除再生成缺货→补货仍保留代次及空备用号。

实际 run_once 须证明20阻断 ID均小于合法目标、至少两次实际LIMIT分页、全部阻断 task 全列不变；首项取证持续不可用仍可处理后项。实际共享 DB fence busy 时零业务GET/POST；关闭 worker 仍建立持久模式。Node 门禁纯函数与假SQL测试单列报告，不能混称实际多进程单活。

START/SEND/FACT/FINISH 各有提交前故障与真实 commit 后ACK丢失；START/SEND故障零POST，已持久SEND且未观察发送只能GET/uncertain，不能自动重发；FACT/FINISH恢复保留原一次POST，重复读不再写业务。三个原offset覆盖北京午夜租约，不声称切实际Windows服务器时区。实际fetch_token接极大expires_in时503且零claim/POST，已知供应商错误亦脱敏503。

两真实代次回归使用A FACT持久提交失败、过期原GET完成、永久删除与新成功log、B actual POST窗口追加原A FACT：两原响应事实保留，B409零新FINISH/第三POST。该门控是迟到持久观察，不是原网络sender线程仍在途或真实进程崩溃。

正式启用仍需：发布入口先排空全部旧writer→确认持久模式和新版Node门禁→配置有权员工与单活scheduler→验证实际进程切换/旧历史任务/故障恢复。当前release协调器尚无完整该门禁证据，不得直接恢复旧timer或删mode记录回退。已发生事实不得随开关回退删除。自动跨代次人工处置工具、旧删除对账/linked-run/其他财务writer、完整schema与真实供应商/SMTP/COS及B01–B07试点仍开放。

1.18另有done-only迟到候选回归：原FACT持久失败、过期GET已完成、原FACT后到且task仍done，实际run_once必须选入目标并只GET核对，原业务全库快照不变、POST仍一次；不能由running普通候选证明该筛选。owned fixture仅将自己提供HTTP证据的当前PI登记为auto_requested，其前序fixture不在本tick候选；公平性用例另外构造20明确候选。

## 1.19 发布切换的实施契约与对抗验收

本节细化W07、T54及T64，C01–C06为这两条的子场景，不增加或冒充64条总验收已完成。仅修订文档；当前对应发布/启动源码存在I76–I81，尚未修复。实现应落在项目现有受管发布入口，不另建绕过凭据的脚本。

### 发布阶段及完成证据

| 阶段 | 实现要求 | 失败行为与证据 |
| --- | --- | --- |
| prepare | 固定revision/release_id；清单包含poller、creator、mode模块、service及timer；五文件摘要一致；在隔离staging实际安全import三个JS模块，不执行main入口 | 缺依赖、摘要不符或导入副作用立即拒绝；node --check不能代替模块解析；不读取供应商凭证进行业务调用 |
| freeze/drain | 保存原enabled/active基线，冻结所有已登记旧writer入口；停止timer并等待service及子进程真实退出，记录PID和最后任务/事实 | 超时保持暂停，不强杀后重发；未更新的手工creator必须有禁止启动的可核证门禁 |
| install_paused | 在排空后安装完整五制品、复核实际import及systemd单元；timer保持disabled/inactive | 持久保存原基线与实际暂停状态；不能在安装阶段恢复基线；恢复同候选不能生成另一份基线 |
| establish_mode | 后端bootstrap独立于worker/SCHED开关，在调度和就绪判定前确认规范mode；首次写须共享执行锁与确认提交 | 锁忙、DB不可读、提交不明、未知mode版本阻断新writer；已有mode只核对保留，不降级 |
| start_new | 登记唯一scheduler所有者和有权执行员工；确认目标数据库、三开关及新进程身份；按配置启动 | worker或scheduler关闭只能报告installed_paused；开关开启但缺员工/归属不能默默转旧创建或报告接管 |
| verify | 复核同release_id/revision/五制品digest/目标DB/mode、旧timer目标状态及新执行器身份 | mode存在时旧timer目标为disabled/inactive；缺凭据、状态漂移或库身份不符保持暂停，禁止success |
| recover/finalize | 重读实际状态与原凭据，核验上述阶段后再决定续做；旧制品另核验持久协议兼容 | 无DDL不等于兼容；不能仅补静态文件后标整体成功，不能用原基线自动恢复旧writer |

五制品名称为`okki_outbound_poller.js`、`okki_outbound_creator.mjs`、`okki_outbound_mode.mjs`、`ark-okki-outbound-poller.service`和`ark-okki-outbound-poller.timer`。staging不得复制.env、密钥、上传文件或用户资料；安全import必须有入口不执行的断言和零供应商调用证据。目标配置从受限环境注入，不输出原凭证。

mode读取遵循三态：从未建立的legacy；规范outbound-worker-v1；不可确认/不支持。第三态一律不恢复旧执行器。原timer基线和目标schedule同时保留；`installed_paused`与`verified_running`为目标契约状态，不能描述为现有receipt已经支持。

### 区分性反例和阳性对照

| 子场景 | 反例与对照 | 通过证据 |
| --- | --- | --- |
| C01 / I76 | 从候选删除mode模块；模式模块语法正确但其依赖缺失；合法五制品阳性 | 缺模块和缺依赖在启用前非零拒绝；合法实际import成功且无main、供应商或DB业务写副作用；本地/远端摘要逐项一致 |
| C02 / I77 | 门户ON分别关闭worker、SCHED或二者；初次建立时旧Node独立进程持共享锁；已有规范mode时新合法worker占锁 | ON均在调度前建立/确认mode；首建锁忙不启动/就绪；已有mode不删除重建；前两类报告installed_paused而非接管 |
| C03 / I78 | 原timer四种enabled/active组合；install/bootstrap/verify之间失败；模式读取异常；专项activate | 原基线完整保留，mode存在时目标始终disabled/inactive；专项启用拒绝，读取失败不恢复；无mode初始OFF合法基线对照单独验证 |
| C04 / I81 | 已建mode后门户OFF重启或回退；初始OFF且无mode对照；旧补任务/删除调度注册 | 已建mode时旧创建/补任务不注册或不执行；初始OFF兼容对照保持原行为；删除对账单独记录开放状态，不能假定同锁覆盖 |
| C05 / I79 | 未DDL但mode已提交，随后auto_init或其他startup失败；不认识mode的旧制品；实际兼容旧制品阳性 | 不兼容旧制品及其writer保持停止，不自动重启；兼容制品实际启动、原任务/事实/PI保护保留；Health200不足以通过 |
| C06 / I80 | finalize/resume缺receipt、旧release_id、异revision/digest/DB/mode/schedule；正常受管恢复阳性 | 任一错配非零拒绝并不写整体success；正确恢复逐阶段核证，真实新PID及任务不重复外发；页面与静态成功不替代writer核验 |

发布编排测试先用mock进程与临时目录验证顺序、凭据和失败保持暂停；mode/fence须另用真实隔离MySQL与两个独立Node/后端进程验证同锁争用、退出释放和重启，假SQL或线程替身不能关闭真实进程门禁。供应商未知结果仍使用原事实核对，不能为了测试方便允许第二POST。

生产执行仍须覆盖具体环境的授权。不要直接运行现有prepare命令来证明只读：其调用链可能包含远端git push或其他写操作；本轮源码审查不授权这些动作。全部旧writer、完整历史schema/迁移、真实供应商合同、SMTP/COS及B01–B07试点仍各有独立完成证据。


## 1.20 制品与安装阶段的实施验收范围

对应deploy/tests/test_outbound_release.py及test_pipeline_contract.py新增真实Node加载和受管安装阶段反例。完整五制品逐项摘要；静态缺依赖不能因node --check成功通过；staging出现.env或.ark-outbound.env在模块加载前拒绝。Node实际加载测试拦截候选引发的文件写、子进程、socket/HTTP/fetch，并断言环境变量不变；这仅证明当前三个模块安全静态import，不覆盖main内动态运行依赖或真实供应商。

freeze持久禁用timer并等待原service/MainPID，安装前保持暂停；frozen才能install，installed_paused才能协调activate。同身份prepare/freeze/install重试保留原baseline和已安装阶段；未知状态/坏baseline拒绝重新采集。第二个受管文件替换失败保留暂停、原备份和未完成journal，重试补齐字节；安装journal已保存后回执丢失，重读确认并零重复文件替换。mode文件实际字节被篡改时拒绝freeze重试，不把已安装凭据降级为新基线。

allow_pending只延迟prepare/freeze的新列探测，install缺新列即拒绝且无文件安装。安装回执逐项核对release_id/revision/digest及active=false、enabled=false两个严格布尔值；错误身份、不完整或数字0冒充false均拒绝。编排反例覆盖Office和cloud-only安装先于后端启动，以及安装失败不启动后端、不写success。

本增量触及I76及I78部分，未关闭C02/C03的持久mode、C04旧writer、C05回退或C06恢复旁路；真实service子进程、Node/MySQL双进程及崩溃仍需独立证明。installed_paused为安装阶段回执，不能当作模式建立或worker接管成功。实际测试记录、版本及失败历史仍只在交接维护。

## 1.21 启动模式的追加对抗验收

以下属于C02/C04及T54/T64的子断言，不新增或弱化64条原验收。新测试文件`backend/tests/portal_mysql/test_mysql_outbound_mode.py`只是部分证据；当前运行结果、失败历史和限制以交接为准。

| 场景 | 必须观察的结果 |
| --- | --- |
| ON且worker/SCHED四种开关组合 | 调度调用及就绪前规范mode已提交；除模式记录外业务快照不变 |
| 首建共享锁busy；已有模式且合法owner仍活跃 | 前者停止启动；后者只读核对，保留mode与原owner |
| 初始OFF/已有模式OFF、未知版本/多条模式/DB失败 | 仅初始OFF允许legacy；其余不能恢复旧创建，坏状态失败关闭 |
| 首建提交前失败/实际commit后ACK丢失及两starter竞争 | 业务不变，规范模式最多一条；重试读持久结果，不假设第一次未提交 |
| 注册时legacy、回调前模式已建立；旧排队先持锁 | 回调取锁后新事务读当前mode零排队；锁忙时首建拒绝，队列commit/rollback后重试 |
| GET_LOCK服务器成功后客户端确认丢失；首个rollback失败（I82） | 启动/回调失败关闭，物理连接被invalidate；独立连接IS_USED_LOCK无残留，后续合法启动可取得锁 |
| RELEASE_LOCK结果未知 | 物理连接不能回池；不以释放日志或Session.close推断成功 |

新增I82故障必须对真实隔离MySQL连接实际取得锁后注入异常，并同时有合法取得/释放阳性对照。1.21的28例没有上述取得不确定及完整真实ASGI启动证据；1.22追加锁故障验收的实际结果见交接，完整ASGI仍未证明；不要改测试替身或弱化锁残留断言来关闭它。真实Node/MySQL双进程、目标Node版本、旧队列实际body、worker install调用方回归和所有旧writer仍需单独完成。


## 1.22 I82及Node模式读取的追加验收

以上C02/C04子断言继续保留。命名锁回归必须预先持有独立observer连接，实际服务器GET_LOCK=1后注入ACK/rollback故障，观测原物理socket关闭、独立IS_USED_LOCK无残留及后续正常启动。释放故障覆盖发送前、实际释放后ACK丢失、rollback失败和返回值不可确认；模式已经提交时保留它，不能因释放异常删mode重试首建。

单连接池预置同名锁两次后回池，fence必须识别原owner为自身并废弃该物理连接，不能重复取得后仅释放一层。中断在实际取得/释放之后注入；另一物理连接在释放后立即取得锁时允许合法接管。worker业务修改真实flush后注入rollback失败，必须先关闭业务socket，再执行RELEASE_LOCK，完整业务快照不变。这些是局部故障注入，不等于真实进程崩溃。

Node完整模式命名空间、规范version与目标表访问/缺表兼容证据、脱敏SQL失败，以及初始legacy/已知mode阳性均需纯函数回归；实际Node/MySQL双进程仍另验。受影响旧scheduler注册及删除独立job使用禁止MySQL连接的隔离SQLite冒烟；发布制品真实静态Node加载与模拟远端编排作为相关回归，不执行真实prepare/publish入口。上述不把旧删除writer本身、完整迁移或经营试点视作已验收。


## 1.23 I83真实Node/MySQL权限验收

本子项细化C03/C04及既有T54/T64，不增加64条规格总数，不把Node函数探针称为整进程切换验收。使用显式Node路径及mysql2 promise.js路径，启动套件自己拥有的随机端口、随机口令、127.0.0.1 MySQL；子进程通过stdin接收仅该实例配置，核验server_uuid/bind_address/port，测试后关闭实例。

| 区分性条件 | 必须观察 |
| --- | --- |
| 仅有PI/队列表权限，模式记录存在或初始空表 | 实际metadata_count=0，但readExecutionMode及assertLegacyMode均安全拒绝；完整隔离库行快照不变 |
| 特权账号、规范mode或初始空命名空间 | 前者已知mode且禁止legacy，后者合法legacy；提供阳性对照 |
| 实际模式表缺失，唯一精确171/176/177/未知head | 仅171允许legacy；其他版本拒绝，不能用缺表推断没有进入过新协议 |
| 实际缺表且head空、多行、缺失或无权限 | 拒绝；无权限对照先确认同账号实际1146与1142错误，避免测试误走其他分支 |
| 可读未来mode、坏已知version、多mode | 拒绝，不能只查已知code后把空结果当legacy |

纯Node测试另覆盖三项缺表错误标识有任何一项不匹配、字符串errno、坏结果、重复/旧/空白head及脱敏SQL失败。真实Node探针使用actual产品reader/gate和mysql2，业务main不启动；头版本为隔离fixture手工设定，实际176/177仅应用于精简上游anchor，不是完整历史迁移链。当前本机Node24不等于远端配置Node22；完整poller/creator、真实两执行器及现场权限均继续验收。具体命令与终态只由交接维护，历史数量不能累加。


C03追加竞争验收：在legacy预读后用另一实际连接建立v1，取锁后的模式必须决定disabled/inactive目标；若恢复者先持共享锁，另一bootstrap须在其timer/journal窗口不能建立mode，待释放后再按当前模式保护旧执行。已知v1已有合法worker占锁时只读核验不能把它误报为首建失败。数据库摘要变化、mode降级/未知、错误schedule、错误release/revision/digest或锁结果不明均拒绝成功并保持旧调度暂停；实际系统d状态与新进程仍另做现场验收。这些是待实现要求，不纳入I83的15项局部通过。

锁内journal写入之后注入释放失联或坏返回值，必须拒绝成功资格、保持调度暂停；resume/finalize不能凭这份待释放或已失效journal绕过。另有释放正常及绑定一致的成功阳性对照。


## 1.24 C03模式目标、真实专用fence及重试验收

本批仍是T54/T62/T64的子断言，不增加64条规格。deploy/tests/test_outbound_mode_release.py与既有release/pipeline用例验证四组合baseline、v1暂停、专项拒绝、失败后模式下限、数字bool回执、释放失败失效、同身份completed整流程重试及锁保持至待释放checkpoint；systemd/DB观测为替身，不执行真实发布。completed重试模拟远端已完成但调用方未消费回执的状态，不是网络丢包实验。

backend/tests/portal_mysql/test_mysql_deployment_mode_fence.py使用与I83相同的显式runtime选项和新建独立mysqld workspace。Python实际ModeFence启动实际Node控制协议，真实mysql2专用连接通过仅子进程环境取得随机口令，查询uuid/port确认测试自有目标；不加载生产env。区分条件包括：legacy持锁时实际Python bootstrap拒绝且业务快照不变；v1已有owner不被争抢；busy legacy owner不被释放；GET后ACK丢失和RELEASE发送前/实际释放后/坏值；实际kill本测试Node子进程后物理连接释放；GET前门控实际bootstrap先提交v1，再新读mode；实际USE切换默认schema后check拒绝。故障用例含独立IS_USED_LOCK、原行快照及正常后续bootstrap对照。

这证明专用发布控制器和数据库锁边界，未运行完整远端execute/systemd或poller/creator供应商main；实际bootstrap同进程调用，不是完整ASGI双进程启动。kill的是专用控制子进程，不是业务worker。Node24/mysql2与隔离MySQL结果不能代替目标Node22、生产权限、全历史schema或真实cgroup排空。失败paused不授予新进程接管资格；I78剩余真实切换、I79回退与I80共同成功凭据以及全部其他writer仍开放。命令、终态和失败历史仅由交接维护。


## 1.25 C06指定恢复入口局部验收

本批仍为T54/T64及C06子断言，不增加64规格总数。新增test_outbound_completion.py覆盖历史/当前回执各自绑定、释放资格、数字bool、候选/DB错配、缺历史凭据、模式下限、实际phase发送floor、managed timer恢复及其他writer对照；缺/坏context必须调用只暂停补偿，不能确认必须报inspection。新pause client测试涵盖正常回复、错target/状态/数字bool、直接TimeoutExpired/OSError/登记故障的安全错误；远端pause用模拟systemd保留active service、bytes和在途PID，拒候选额外参数。八条state-link测试替换is_symlink结果，不声称Windows真实链接试验。

新增test_outbound_finalize_completion.py执行实际历史159/160 finalizer的execute函数体和共同guard，外部SSH/NSSM/health/路由/static/schema/phase均替身，writers清单为空。阳性含prepare-only及最终success；阴性缺/坏回执在效果前拒绝，第二verify异DB发生于静态效果后且success/schema-completed仍不写。它证明guard在实际控制流程的位置，不能推断非空writer现场恢复、实际service暂停/排空、真实DB或新worker运行。

正常publish额外验证伪造verify不写success，相关timer/source/schema-recovery/发票迁移替身回归按影响扩展。实际结果、harness失败和非累加数量只由交接维护；上一批真实专用Node/MySQL证据不因本批复用接口而冒称重跑或扩大。I80在这些指定入口的本地旁路修复有证据，完整C06真实单活PID、无重复供应商动作、所有success标记和现场权限仍开放；I79/I78及所有其他原门禁保留。


## 1.26 C05回退专项验收补充

以下细化T54/T64的C05，不增加T01–T64总数。两个office/beijing模拟反例只证明：候选模拟提交v1后失败，不应切回并启动未验证旧制品。probe、guard、数据库、Git和服务全部为替身；测试未执行专用Python脚本和真实锁，不代表兼容回退或发布回归通过。

| 验收场景 | 判别证据 |
| --- | --- |
| 无额外PYTHONPATH的绝对脚本入口、可信backend cwd、隔离Settings | 实际子进程能导入同候选模块；禁止读取生产env或连接共享库；I91修复后必须覆盖 |
| legacy候选失败后旧制品恢复阳性 | 实际controller与隔离MySQL：锁跨恢复/就绪持有，旧代码和环境正确，原业务快照不变；失败不得写候选success |
| 预读后模式提交/目标库切换/锁忙/未知模式 | 取得后新读拒绝，旧制品不启动，不误释放其他owner |
| GET实际取得后ACK丢失、RELEASE前/后ACK丢失、控制子进程崩溃 | 独立连接查询owner、确认专用socket终止；失败保持暂停，未知释放不授予兼容资格 |
| v1旧制品兼容与不兼容对照 | 实际受核制品启动，所有相关writer和原任务/事实保护保留；不兼容制品不启动；Health200不足 |
| legacy恢复后另一个合法进程建立v1 | 控制锁释放后触发实际bootstrap，再调用旧制品回调；必须拒绝旧写入，保留任务/PI/事实；不认识模式的旧制品writer仍停止 |
| Office/北京激活及既有部署回归 | 新探针/guard调用不被fixture全替换的集成用例；受影响旧部署测试仍须通过 |

当前这些专项用例尚未执行完成；既有两模拟用例不替代上述阳性、真实SQL或整体部署回归。当前源修改尚未获得完整回归或发布资格。命令结果和未完成项以docs/handoff.md为唯一来源。


## 1.27 实际Python回退控制器专项证据边界

test_mysql_rollback_protocol.py运行原产品脚本字节的实际绝对子进程、实际rollback_guard和真实SQLAlchemy/PyMySQL，自有随机端口MySQL；临时Settings模块只允许自有loopback端口/随机口令/固定数据库，并在首次产品查询前验证uuid/port。没有生产env、实际服务、Git切换、供应商或完整ASGI启动。

区分用例包括legacy持锁阻止实际bootstrap、busy既有owner不被释放、baseline之后实际mode提交、未知/坏版本/多mode、真实GET取得后ACK故障、RELEASE前/后ACK故障及坏结果、实际控制子进程kill、GET前门控真实bootstrap提交v1再新读。目标schema漂移用例必须新旧库均有可读空模式表、确认同为合法legacy但指纹不同，再实际USE验证拒绝；只建空数据库会因缺表拒绝而构成假阳性，不计为目标身份比较证据。

新增当前reconcile_legacy回调：控制锁内busy；释放后实际事务提交测试队列行；bootstrap建立v1后回调disabled且原业务快照不变。queue body是替身，不是旧制品或全旧writer验收。最终结果不累加此前批次，命令/终态由交接维护。I91入口反例局部修复；legacy恢复/兼容旧制品阳性、原任务/PI/事实保护、I92持续协议、I79/C05及现场所有门禁仍开放。

## 1.28 Python模式reader区分验收

沿用T54/T64，不新增T01–T64数量。实际隔离MySQL套件test_mysql_python_mode_boundary.py覆盖：模式缺表与空/173/未知/多head；模式及版本表同时缺失；低权限空/已装模式拒绝；实际Session mapper/默认bind分别指向两个schema的正反对照。正反用例要求模式和head查询的DATABASE()及CONNECTION_ID()相同，分别验证目标173/默认171拒绝、目标171/默认173允许legacy，业务行前后不变。head为手工fixture，不是完整迁移证据。

现有pre172模式用例明确设置唯一171 head且finally恢复原表/版本状态；ON仍要求门户表/迁移齐备，不能把legacy reader准入当可开启门户。最终回归涵盖模式锁、实际worker及Python控制器；供应商HTTP/镜像、queue body及控制器Settings各有替身，实际计数及终态只由交接维护。多bind仅reader证据，不证明executor_fence跨服务器写协议。全ASGI、真实新旧业务进程、受核旧制品、全writer、完整历史迁移和真实外部合同门禁保持开放。

## 1.29 当前旧队列入口的实际验收边界

沿用T54/T64，不增加64项规格总数。test_mysql_legacy_queue_entry.py运行实际ORM选择、savepoint和OkkiOutboundTask写入：公开factory合法legacy一次入队及重复零新增；v1在ON/OFF均disabled且全业务快照不变；其他owner忙且归属不变；caller Session/陈旧dirty factory拒绝；cancelled/cancel_pending/presale排除；坏limit拒绝。

根commit前实际flush后注入RuntimeError/KeyboardInterrupt/SystemExit，根rollback事件证明仍持fence、实际任务未落库。savepoint也触发before_commit/after_rollback，故门控排除nested，不能把nested容错当根提交保护。rollback本身中断两例用预先持有的独立observer，核对业务连接ID不同，RELEASE前PROCESSLIST=0和任务=0，随后合法补任务成功；并非业务进程kill或生产连接池故障。

原有test_invoice_outbound_tasks.py测试内部队列算法（SQLite/HTTP替身）；公开协议由上述真实MySQL联合测试覆盖，不能用内部算法通过证明入口安全。mode/controller历史替身body测试改patch内部body；本批实际body证据独立描述，不能扩大为旧制品运行、全writer、完整ASGI、历史迁移或真实供应商/服务切换。原门禁保持。


## 1.30 实际应用入口与生命周期验收边界

沿用T54/T64，不增加64条规格总数。test_mysql_full_application.py正常导入app.main和完整路由图，由Starlette TestClient发送真实ASGI startup/shutdown消息；使用实际FastMCP会话管理、AsyncIOScheduler、数据库连通检查、mode bootstrap及实际客户路由，无dependency_overrides。Settings复制为owned随机loopback MySQL；文件挂载、业务规则/种子、job注册和持久策略受控替换，scheduler不执行业务jobs。客户会话由服务fixture建立，库存镜像/合同价受控，不声称实际登录投递或供应商验证。

验证正常health/会话/目录/报价/提交及同键重试；晚启动AI种子失败；storage/scheduler/MCP实际清理成功后的回执异常单项与组合，不跳过后续owner；scheduler启动后报告失败；ASGI生命周期内注入CancelledError；busy既有owner；失败后新真实应用实例正常启动。storage用真实线程，但run_once=False；MCP每个实例新建真实SDK管理器，不能复用单次上下文掩盖重启失败。

清理回执注入证明清理调用顺序与成功停止后的异常传播，不证明真实stop函数本身失败仍已停止资源；内部CancelledError不是外部task.cancel、kill或systemd终止证据。必须独立断言scheduler不running、registry及main引用清除、真实storage线程终止、engine.dispose执行、持久mode保留。I77整体、完整历史schema/种子/job、生产资源/整进程切换及全部原门禁保持。终态、确切版本、计数和清理只由docs/handoff.md维护。


追加区分场景：scheduler实际启动后报告失败，诊断stdout/logger也故障，仍须停止本次owner并保留报告错误；AI种子晚启动失败同时engine.dispose成功后回执RuntimeError/KeyboardInterrupt，实际异常组须同时保留两类错误并证明其余owner完成。仍不声称engine实际dispose自身失败后的物理关闭。


## 1.31 实际应用商业链路与双主体隔离

沿用T06–T18/T23/T25–T29/T33/T43/T54/T55/T60，不增加64项总数。test_mysql_application_trade.py复用真实main/MCP/ASGI装配，实际员工bcrypt密码登录、JWT及客户挑战/验证码验证；错误验证码拒绝后正确码成功。开通身份及目录为隔离fixture，OTP从实际加密Outbox解码，不连接邮件服务。PDF使用实际ReportLab/LeShine Logo和可用Vera字体，以pypdf解析实际PDF校验完整费用/付款条件、别名和历史内容；不是生产CJK字体或视觉排版验收。

链路必须覆盖映射发布、客户目录别名与稳定SKU、报价/PO篡改拒绝/提交同键重放、业务员完整费用提案、接受前审批拒绝、客户接受后唯一PI及审批重放、PDF下载。首次审批与重放前后比较交易/发票/通知/回执/转换/发布快照，并按 v1.73 范围决定确认无回款意图草稿产生，另核证成功审计和通知唯一。映射v2改名后当前目录变化，但历史请求及实际PDF文本保持旧别名，内部发票标准product/model/color仍原样。

两个业务员各有实际请求与列表/详情阳性，交叉请求404；两个客户交叉详情/PI及有效accept/reject/cancel命令404，交易快照不变；无关业务员有write/invoice权限也不能审核他人请求。实际方舟管理API停用后旧JWT的原权限仍存在，但查看/审批403，恢复后原请求审批成功且另一个请求保持submitted无PI。

DML observer记录ORM常用INSERT/REPLACE/UPDATE/DELETE，允许认证表、PI/items/receipt_intents及portal表，其他匹配写入失败；不是触发器/存储过程/任意raw SQL或全网络沙箱。供应商推单/出库/补队列边界和HTTP transport/urllib/SMTP.sendmail设拒绝spy；SMTP sendmail不代表禁止所有SMTP连接。无provider/job执行。实际计数/终态/资源清理与剩余门禁只由交接维护；不得据本批关闭I77整体、旧制品/allwriter、历史schema/现场/供应商/SMTP/COS/B01–B07。

## 1.33 回款实时授权的区分验收

沿用RCP01–RCP08及T55/T62/T64，不增加64项总数。test_mysql_receipt_authority.py经实际app.main、完整路由图、MCP/ASGI生命周期发送员工密码登录、旧JWT及真实管理API请求，无dependency_overrides；owned MySQL随机端口/口令，拒绝实际HTTP transport。Receipt/Attachment/Log列为精简合成表，未证明原回款FK或历史迁移链；portal谱系与商业接受/审批由实际服务fixture建立。种子、挂载、job注册与任务体受控，没有生产账号、外部发信或供应商请求。

| 子场景 | 本批可区分证据与限制 |
| --- | --- |
| RCP01/RCP02当前权限与scope | 真实管理停用、撤全部角色、仅撤write保留读OR、仅撤read保留writeOR；旧read_all/super_admin移除后跨归属404；同JWT当前新授权阳性。不将仅撤一种OR动作误判为所有读都403 |
| RCP04本地竞争 | 真实InnoDB data_lock_waits；void先持屏障的commit/rollback对照与实际管理员HTTP等待，撤权先持屏障/commit时等待的实际void HTTP403。OFF仅已提交撤权测试，不是OFF竞争 |
| RCP06原财务约束部分 | pending/failed合法作废；uncertain/syncing/synced、远端号、预收、批次、voided原拒绝；原PI版本/Publication不变。不是远端已发送事实保存或批次全部原子性证明 |
| 本地根事务与故障 | 调用方read/dirty/new/flushed事务拒绝且保留原状态；五个授权查询事件故障，加logger/stdout故障，固定503脱敏/no-store、独立财务快照零改、随后合法读/作废 |
| RCP03/RCP05/RCP07/RCP08未覆盖部分 | 全量财务代办、远端慢IO与中途撤权、混合批次/凭证、新旧schema或全部回放仍待实施；不能由选定范围或状态阳性代替 |

事件故障点为employee、barrier、lineage及Receipt.invoice_id定位，定位查询并非最终Receipt锁查询；未模拟物理服务器停机或socket丢失。快照覆盖Receipt/Log/Attachment/Intent/Invoice/Item及选定portal交易表，不涵盖全auth/audit/库存或任意SQL；拒绝HTTP transport不等于全网络沙箱。原71项SQLite财务回归使用真实RBAC和独立请求Session，但JWT身份依赖仍是子应用替身，不是主应用登录证据。

最终专项与相关MySQL回归、SQLite回归各自范围/终态以docs/handoff.md记录，历史失败和中间成功不累加。47个主应用用例与4个员工RBAC子应用用例合属本批51项MySQL，不将其统称完整生产入口认证。原I81全量、OFF上游围栏及全部生产门禁仍开放。

## 1.34 OFF永久权限与旧版本区分验收

沿用RCP04/T54/T55/T62/T64，不增加64项总数。原31回款专项新增三种OFF竞争对照为34项；test_mysql_authority_off补22项服务/SQL/真实管理HTTP边界：八种head/ON/force、已装空mode持锁版本/缺authority行、mapper/default两个schema正反且timeout/屏障/head同CONNECTION_ID、1142隐藏表/1044连接拒绝、OFF suspend/review及重ON不复活、精确171运行主应用员工更新阳性、RR先171后真实173、@@/SET故障、helper首锁和legacy能力过期/force失败拒绝。新head为手工fixture，非完整历史迁移；低权限明确观察实际1142，连接失败另计。

已有lock_timeout/concurrency、完整ASGI/商业链路及旧JWT管理一并回归。SQLite财务回归另计，不相加为全系统认证。实际结果/确切终态以docs/handoff.md为唯一来源。Invitation用实际Membership.version；既有OFF=None限时规格改为已安装OFF仍持锁且rollback恢复，原1054与未超时断言保留。邮件试验前置以实际owned各topic行数+一次idle有限排空，原禁止真实发送和最终idle保持；固定100上限不能代表真实队列数量，也不改产品邮件worker。

新用例包括未提交Core写入后helper不得提交/回滚，独立连接仍看旧值、caller仍看新值，结束回滚后旧值恢复。scope缺锁不自动补拿。查询事件异常不等于物理DB停机；同连接reader/限时不证明跨服务器write原子性。完整旧制品、所有上游writer、剩余回款/初始OFF执行器及原经营/现场门禁保持。

扩展七个上游/身份/绑定/令牌/发票SQLite套件保留原64项；两条OFF无DB旧规格改当前权限403及屏障版本零写。一次writer范围误删原normal/linked两项HTTP规格，差异与数量审计发现后立即原样恢复；62项中间通过不作最终证据。最终64项、99项MySQL与71项财务SQLite属不同范围，终态/日志看交接，不合并为全验收。

## 1.35 回款辅助读取的定向验收

沿用RCP01–RCP03/RCP07，不增加64项总数。test_mysql_receipt_reads.py通过实际main/JWT/真实管理API/owned MySQL建立对照；上游回款、批次、分配和委派为薄合成schema，真实PNG经过实际路径校验及FileResponse，provider查询/proxy出口受控。不是真实供应商、token刷新、COS、全历史迁移或生产启动验收。

- 旧token停用/撤全部角色，types/balance与未绑定、Receipt、Intent、批次凭证全部拒绝；当前恢复阳性，无IO调用或相应业务快照变化。
- 当前撤read_all/super_admin后跨归属余额和Receipt凭证404；invoice:read_all不替代receipt范围。原自己订单仍合法。
- 仅数据scope不能授动作；旧token当前新增每个OR动作仍合法。invoice-only可读未绑定/自己Intent，转换Receipt后404；批次需receipt动作。真实委派删除和加入他单的混合批次拒绝。
- 实际授权查询事件失败503/no-store且驱动细节不泄露；异常点必须命中，拒绝无IO和业务快照变化，移除事件后正常读取。事件不等于物理DB故障。
- 三种慢IO门控期间实际管理撤权可以提交，在途200、下一GET403。证明普通首读授权点及没有authority锁跨IO；不证明响应时重验、外部task取消、真实token刷新或实际proxy执行。

余额走原完整算法，既有财务单测另跑；数量、终态、限定快照及审查结果以docs/handoff.md为准。其他回款写/文件绑定/remote/batch/worker和全部原现场门禁保持开放。

## 1.36 回款 retry 定向验收

沿用RCP04–RCP08/T55/T62/T64，不增加64项总数。test_mysql_receipt_retry.py的45项通过受控实际main、真实JWT与管理员API、随机loopback owned MySQL验证；回款/Batch/结算是薄合成上游schema，provider查询、token与存储出口受控，不是完整历史schema或真实供应商验收。拒绝路径快照覆盖原15类加Application/Shipment两类，17模型按真实PK/全字段；不代表全库、全SQL或全网络零写。

- 当前停用/撤角色/撤写权限与恢复、旧token新增write、撤read_all/super_admin后的他单404及自身合法；原六种不允许状态拒绝且无费IO。
- 自动费比例/最后余数阳性；锁外实际管理员撤权、归属/远端ID/目标金额/兄弟uncertain变化拒绝；批次混合scope、结算paused/released、加外部成员拒绝。
- 真正InnoDB锁等待：最终授权先建立RR，独立事务持Invoice并变更兄弟费用，performance_schema等待命中，提交后最终费必须当前读到0.01，而非旧快照比例。
- ON/OFF权限屏障与管理员的commit/rollback竞争、双费命令最终200/409、日志/费用/版本唯一。
- 坏证据形状、provider错误安全503；三例保留实际receipt_info解析，仅替底层read为None/list/string，要求实际详情路径和参数命中。
- 三阶段before/after commit六例事件必须命中同一真实Session。第二阶段真实专用metadata UPDATE形成物理提交，独立连接核对其结果。最终after_commit丢回执仍pending/费用/日志一次且再次409，其他商业快照原样并可恢复重试。事件注入不是物理网络/数据库断连。

原SQLite回款财务与预售结算套件另跑、原断言保持；单测私有算法调用不作为公开授权证据。最初阶段3门控依赖弱identity-map对象而未触发，测试红项已改同Session首次匹配标记后计数，不能以未命中当成功。实际最终计数、终态、失败历史与日志仅看docs/handoff.md。

## 1.37 回款PATCH的定向验收

沿用RCP04–RCP08/T55/T62/T64，不增加64项总数。test_mysql_receipt_edit.py为61项实际主应用/JWT/管理员与owned MySQL对照，使用薄合成上游Receipt/附件/Batch/Allocation及真实portalDDL、受控provider/proxy/cloud出口与本地PNG，不是全历史schema或真实外部服务。有限15模型业务/关联全字段快照，不包含全auth/audit/token或任意SQL。

- 实际管理员停用/撤角色/撤write后旧token403、撤all/super_admin后他单404；当前新grant合法、原scope保持。八种原状态/version守卫、完全可见batch409与混合batch404，拒绝无订单/types/文件取证。
- order/types/storage三个门控，各自实际管理员撤权可以提交，最终403无商业或关联变化；冻结目标/版本/归属、余额、Intent、Allocation、文件他单/批次/storage_key变化均拒绝。
- 三个真InnoDB等待对照：final授权建立RR、独立持Invoice后改变兄弟账本/武装Intent/新增pending Allocation，performance_schema确认等待、提交后最终409；不能以旧RR余额允许越额。
- draft/armed/ready Intent已占图、同回款已移除旧图、他人未绑定/批次凭证保护；合法已有图、新图替换阳性。IO期间新增Intent占图的金额仍有余额，最终409能区分截图守卫而非额度拒绝。
- 坏订单/支付方式/provider证据安全503，三例保留真实order_snapshot解析仅替底层read为None/list/string，必须命中实际路径/参数。存储配置用真实origin解析且固定no-store，不称真实proxy/COS执行。
- 两个同version并发PATCH只200/409及一次edited日志。六个三阶段before/after commit故障必须命中同一实际Session；第二阶段专用metadata真实UPDATE、独立持久结果检查；最终after_commit丢回执仍修正值/version2/日志1，旧版本再次409；其他失败财务快照原样、后续可恢复。不当物理断网/数据库故障证明。

原财务71与预售47套件分别回归，不累加历史或合成全系统数字。最终终态/日志以docs/handoff.md为准；其他create、上传绑定、remote/batch/worker及原现场门禁仍OPEN。

## 1.38 自动回款截图的定向验收

沿用RCP04–RCP08/T55/T62/T64，不增加64项。test_mysql_receipt_proofs.py的39项通过实际main/JWT/管理员与owned MySQL、薄合成上游/实际portalDDL、本地PNG和受控存储配置验证。15类业务/关联全字段快照不含全auth/audit/token；禁止实际HTTP不当全网络沙箱。

- 六个实际撤权/全scope/新grant对照，当前财务scope与原合法批次409/混合404；八种状态/version/Intent守卫拒绝零文件和provider取证。
- synced/uncertain/notready PI合法阳性，直接比较金额、手续费、sync、远端身份、token/attempts等保持；截图只版本/关联/日志变化。
- 真文件IO独立AttachmentBinding门控期间管理员撤权可提交，final403；Intent/worker/归属/金额/文件他单/Batch/key变化拒绝，快照保持外部已提交状态。
- 真实RR授权后Invoice锁等待，performance_schema命中，独立Intent状态提交后最终409。文件阶段没有持业务锁或虚构token事务。
- 同集合换排序no-op；同集合文件缺失/配置无效/OSError仍安全503，不提前200绕验证。两次同版本并发200/409、一次proofs_updated。
- 四个capture/final前后commit事件必须同一实际Session命中；独立DB核最终已提交Receipt/Intent/version/log。最终丢回执时旧版本409、当前版本同集合200且快照不再改变；未提交失败原样并可恢复。事件不是物理网络/数据库故障证明。

39与原61PATCH/45retry/17read/34authority联合范围、71财务/47预售独立范围，终态仅看docs/handoff.md，不累加历史通过数或宣称完整生产入口。其他write/upload/remote/batch/worker及原现场门禁OPEN。


## v1.39 上传定向验收

29项通过真实main/MCP/ASGI/JWT/管理员与隔离MySQL验证：3种先撤权、2种原OR新授权旧token阳性；6种本地/受控云门控期间撤权能提交，最终403且零注册、冻结backend删除；清理/诊断失败不覆盖403；3种存储失败/托管暂停无本地fallback；PNG/JPEG/WebP元数据与权限对象隔离；4种空/超大/损坏/GIF；4次capture/final before/after_commit必须同实际Session事件命中；after_flush Session标记与performance_schema真实锁等待证明最终注册先提交、管理员撤权后下一请求拒绝；2种真实ASGI canonical同入口经受控transport，目标先撤权403或先提交源端回执丢失503，单次POST/零本地重传。

最终commit丢回执保留唯一该ID的行和原图；注册前明确拒绝可清理、注册/提交不明不删。原无上传幂等键，不能把这一证据写成自动恢复/重复上传不新增资源。有限15模型快照不包含所有auth/audit/token表，不代表全库零写；云客户端和proxy transport替身、目标本地存储条件受控，不是实际跨部署/COS/物理DB故障/全网络证据。

456初次扩展中代理误捕获read_app的替身，未实际到达receiver；修为模块装载时保存真实forward并断言单次目标POST，不弱化断言。SQLite旧批次对象权限用例原仅假JWT缺当前员工，补真实员工/角色/权限，保留原404；首补漏real_name已修。这些夹具失败与旧产品454五红分开记录。终态、联合225和独立123/47范围仅看handoff，不把历史次数相加。其他write/production门禁仍OPEN。


## v1.40 创建的64项定向验收

64项为实际main/MCP/ASGI/JWT/admin/隔离MySQL：6先撤权/原财务全量撤销/新grant旧token；3已完成原键撤权仍拒绝；5真实键隐藏/可见/伪一致hash错误目标/错误actor/错误body；3void/synced/notready且不同balance_version仍原键零IO回放；5Intent draft/armed/ready占图/他人未绑定/Batch限制和4ready/远端ID/Allocation/presale；3锁外证据期间真实管理员可撤权并提交；8归属/PI金额/远端ID/Intent占图/ledger/附件owner/Batch/key变化；3performance_schema真正RR→Invoice等待→独立ledger/Intent/Allocation提交后拒绝，非sleep伪竞争；6非法远端形状/方式/provider；3文件缺失/配置/OS错误；6真实capture/token/final before/after_commit故障精确同Session命中、第二阶段真实独占metadata UPDATE、独立DB核结果；2双方均捕获后同键200/200同ID同日志、异键200/409一行；7合法原金额表示保持GET摘要，包括+7/007.0/7e0。

上游薄schema额外只复制request_key实际唯一约束（uq_owned_create_key），不冒充完整回款历史迁移/FK。有限15模型快照不含全部auth/audit/token/SQL、metadata独立核；真实local PNG检查与provider/proxy/cloud替身，不能作为真实服务/物理断网/进程宕机证据。最后commit已提交丢回执独立核唯一原键row/原费用/截图/一日志，重请求零IO回放，撤权原键仍拒绝。

459旧代码6实际红与460初6绿分开；461夹具自引用57setup错误未启动MySQL，462原57的1失败56通过为异键误用Intent占图导致Barrier失败，已换两张独立合法凭证保持断言。463常规4金额表示实际通过，不能写为统一两位误差；464补+7/007.0/7e0才实际3红/4绿并推动I108修复。SQLite460原路由403被过薄_authorize替身放过，补原动作守卫而不改403断言。最终64+225及独立123/47的终态仅handoff，不累加历史次数或假称整体验收；其他writer及全部现场门禁仍OPEN。


## v1.41 reconcile/resolve验收增量

新增test_mysql_receipt_reconciliation.py的95项实际main/JWT/admin/MySQL验收规格：18项旧JWT撤权/全量范围/新grant；9原状态守卫；3动作OR与admin专属；3原Receipt目标及非ready/低余额合法；4gross/net候选不自动绑定；8精确详情/财务状态；9锁外IO真实admin先提交撤权；7目标/归属/批次/金额/只新增late_result变化；1初始late_result禁absence；3混合批次404；2真实RR授权快照→Invoice等待→current日志；6同Session三commit故障；3双capture仅一应用；7坏远端形状；6坏候选日期/币种与1合法不同日期；2合法datetime/已生效状态；3原ID/他行唯一绑定/已知ID禁absence。

临时上游薄schema复制xiaoman_receipt_id唯一索引，不等同全历史FK/迁移。15有限业务/关联模型快照不是全auth/audit/token/SQL/DB零写。真实performance_schema等待与只追加ReceiptLog反例必须保留；metadata独立真实更新及同一实际请求Session定位避免空事件假阳性。final丢ack独立核row/两条原因审计；GET核对不写、不再取证；已完成resolve重复409，未完成才合法重做。reconcile无命令键，不承诺幂等。

95新范围与既有289联合为384，需记录实际终态；SQLite123/47独立，不相加历史或构成整体验收。I109/I110为source对抗风险及守卫回归，不虚称此前实际运行过旧源码反例；467旧JWT实际18红与46818绿、469修订前83项中间范围分别记录handoff。受控provider/token/index替身、薄schema、事件故障不是真实外部或进程验证。其余writer、未持久sender窗口及所有现场门禁保持OPEN。


## v1.42 远端回款变更的108项补充验收

专项为 tests/portal_mysql/test_mysql_receipt_remote_change.py，附属于原T55/T62/T64，不增新T编号；实际终态只看handoff。

| 子范围 | 数量 | 必须观察的断言 |
| --- | --- | --- |
| 当前JWT动作/财务范围/新增grant | 18 | preview/modify/delete分别撤停用/role/admin及全量/super；invoice全量不能代receipt范围，新grant合法 |
| 跨订单原ID删除反例 | 2 | detail缺失但完整索引原ID改关联，预览/确认409，保留active及所有原财务字段 |
| 锁外撤权，两种实际portal开关 | 12 | patch并assert portal.authority.get_settings，慢GET期间真实admin先提交，最终403/404且有限财务快照不变 |
| 完整绑定竞争 | 20 | modify/delete期间amount/fee/order/Invoice currency/owner/batch/purpose/version/remoteID/仅late_result日志变化拒绝 |
| 原状态/用途、全批次授权 | 9 | 七初始状态/用途守卫无GET；合法batch preview允许、单独confirm409；混合batch404先于业务守卫 |
| 原金融语义与旧body复核 | 4 | synced/uncertain及非ready/低总额仍合法；净额加原fee、原ID/PNG/审计保留；旧version不再读或写 |
| 技术详情及商业证据 | 20 | 十二shape固定503/no-store（含bool/空/空白）；八有效结构的关联/费用/实到/状态/远端变化409 |
| 完整删除索引shape | 8 | 坏ID、重复、缺关联、非list、bool/空/空白均503，不释放占用 |
| 双捕获及三commit故障 | 8 | 两种并发只200/409、一版本一审计；同实际Session三阶段before/after，真实metadata独立持久查询、金融已提交与未提交分别核对 |
| 当前日志锁等待 | 1 | performance_schema证明实际Invoice等待；竞争只追加日志，final当前读拒绝，无假sleep |
| 最终授权优先及业务先提交 | 6 | 四远端业务不一致+撤权/降scope必须先403/404；两实际ON/OFF业务先commit后撤权仍保留唯一结果 |

合计108。provider详情/全索引、token/proxy/cloud与上游薄schema受控，实际HTTP transport禁止；有限15模型快照不是全DB/auth/token/cache零写。三commit事件是Session注入，非物理断网/进程崩溃；真实global索引、完整历史FK/迁移、生产启动和其他writer不能据此关闭。原SQLite lifecycle financial与持久index回归另行保留，不把各suite或历史数量相加成整体通过。


## 1.43 批次当前主体与金融守卫补充规格

新增test_mysql_receipt_batches.py共57项：12实际旧JWT撤权/范围/当前新增授权；13原财务及坏关联/late_result拒绝；6原paused/verification/failed/waiting_target/notready/released阳性；6动作与范围；5实际Invoice锁等待后current应用/结算/日志/成员变化；2实际绑定ON/OFF撤权先提交；2同一Session before/after_commit结果不明；1同version双请求；6当前授权/图查询SQL故障及合法恢复；4实际HTTP ON/OFF业务commit/rollback先于管理员撤权。

5项等待用performance_schema实际观察目标connection等待Invoice，并在同connection的FOR UPDATE返回后门控暂停目标，拍外部已提交状态的基线，再放行，防止目标错误写进入基线。有限17模型全字段金融/关联快照，不是全auth/token/SQL或全库零写；4项业务commit/rollback竞争另核其目标金融字段，不当所有模型保护证明。最终提交故障精确同Session命中，独立查原批次和每子单日志；无稳定命令回放、无物理DB断网证明。

实际主应用/JWT/admin/MySQL、portal DDL和薄合成上游Receipt/Batch/Application/Settlement表；本批无HTTP/存储IO，provider/其他任务受控、实际HTTP transport禁止、无.env。真实完整历史FK/迁移、真实provider/SMTP/COS、全writer和整进程切换仍OPEN；实际终态只看docs/handoff.md。57不与中间12/47或修订5复验相加，T01至T64及7个W保持原规格。


## 1.45 批次创建补充验收

原F01–F20、T01–T64、W01–W07和R01–R06保留。新增92项局部规格分为：test_mysql_receipt_batch_create.py 44项当前授权/回放/图变化/技术证据；test_mysql_receipt_batch_targets.py 6项同客户A/B实际目标与合法absence；test_mysql_receipt_batch_create_races.py 22项三阶段同Session commit、同/异键资金竞争、真实Invoice等待、7种合法amount表示及4项业务先提交/回滚管理员竞争；test_mysql_receipt_batch_presale.py 20项实际GET组合版本、分摊/尾费/历史资金/关联及历史回放。

非法首捕获/回放同时核全18类有限金融/关联模型和零新增日志；目标测试显式观察真实verify_storage调用，不能仅用c.io==[]宣称零文件取证。等待目标的after_cursor门在独立提交后、基线前暂停目标，避免错误写进baseline。不同键使用不同合法凭证，避免仅凭证占用拒绝造成假绿；真实metadata UPDATE和独立读取验证第二事务并非空commit。

预售quote/上游表与provider事实合成，功能策略仅在隔离Settings启用；实际HTTP和GET版本不等于真实报价/全预售流/外部服务证据。原123/47单元断言保留且有SQLite-only/PyMySQL/HTTP守卫；实际运行和中间失败仅看handoff，不累计为整体验收。I116前端冻结恢复、其他writer/全I81/在途sender/生产门禁仍开放。


## 1.46 原提交核对与批次恢复验收

沿用W02/W05/W06、T27/T48/T53/T55/T59/T62/T64，不新增64条总数。test_mysql_receipt_batch_status.py定义22项，原四批次创建文件92项联合范围为114规格：未知/已提交/非ready/voided/丢文件只读、撤动作/停用、原body/actor/真实目标、在途POST锁外not_found再成功found、dirty caller、匿名403/无效JWT401/两类422私密cache、另一真实员工JWT范围和旧token新增grant、SQL事件及busy故障。

observe的engine探针断言本调用无INSERT/UPDATE/DELETE/REPLACE，有限18模型财务关联快照不变，provider和真实文件helper调用禁止；这不是完整rawSQL沙箱或全DB/所有writer证明。上游为薄合成schema/三唯一索引，实际main/JWT/admin/MySQL受控制种子/jobs，不证明完整生产启动或历史迁移。SQL事件故障不是物理停机。

另保留10项Node状态规格（原5+新5），真实Chrome生产Vue/共享client与vue-router的合成API三屏流程。初始拒绝、余额拒绝、首次明确POST拒绝可退出；已经未知后403仍冻结；not_found零财务POST，exact retry同完整body/key；组件重开、刷新、换号回原号先授权；存储失败零POST；handler与真实网络取消终态后迟到显示/通知不得发生；完整横纵viewport。只保存当前tab恢复，不把关闭标签页算通过。

实际终态与失败原因以handoff为准：错误预期anonymous401与实际HTTPBearer403属于fixture，错误测试路径collection属于命令失误，不能冒称产品RED或实际运行。F01–F20设计统计与64条T总数保持；整条实现验收、其他writer及生产/B01–B07继续OPEN，当前UI局部通过不关闭全I81。


## 发货创建专项规格与证据边界（v1.47）

新增test_mysql_shipment_create.py定义57项，test_mysql_shipment_create_boundaries.py定义25项。覆盖旧JWT停用/撤角色/撤动作及当前grant、原键/历史关联、后续正常回款、锁外取证与真实管理员变化、完整资金图变化、三阶段同Session before/after提交故障、same/different key竞争、技术供应商坏形状与合法差异对照；补canonical UID、全局eligible Intent占图、末批预付款、脏调用方、三真实Invoice等待及ON/OFF最终commit/rollback→实际管理员等待。

82项发货规格与原114项批次创建/状态规格可联合执行；原47项预售金融单测与123项回款/批次/截图导入单测分别验证金额算法，不提供MySQL当前员工授权证据。准确终态和失败原因只以docs/handoff.md为准，不把收集、live日志、历史中间结果或不同批次数量相加成全部产品通过。

隔离随机loopback/口令MySQL8.0.46、真实main/ASGI/JWT/admin/portalDDL，五项薄schema唯一索引与21类有限快照；受控seed/jobs/MCP挂载、禁止真实HTTP、无.env。实际linked_outbound_service.find_related和remote.target_snapshot reader受测，但其provider/token/active-list及报价事实为合成。不是全部历史FK/迁移、物理故障、实际供应商/存储、所有writer或生产启动证明。原64T、F20、七W和R01–R06编号保持，局部专项不能关闭整体门禁。


## 报价/读取专项规格（v1.48）

test_mysql_shipment_reads.py有16项当前权限反例/阳性，test_mysql_shipment_quote_order.py有1项实际反序多行报价→创建并与原金融路径全字典/hash对照；test_mysql_shipment_read_boundaries.py有49项，覆盖依赖/422缓存、全部10个原OR、not-ready历史读、当前实际范围、ON/OFF锁外撤权、全图变化、精确两提交故障/真实metadata、脏caller、两真实Invoice等待与无关NULL-key批次；test_mysql_shipment_quote_failures.py有9项SQL/供应商技术失败及成功两个commit/最终rollback/零商业DML对照。

75新规格与原196发货create/批次创建状态可组成271项局部联合回归；这是规格数，准确运行终态以docs/handoff.md为准。47原SQLite预售金额单测分别验算法，不是MySQL当前员工权限证据。薄上游五唯一索引、21有限关联模型，真实main/ASGI/JWT/admin/portalDDL，合成provider/token/quote和受控启动；不是完整历史FK/迁移、真实服务、所有writer、物理故障或生产切换。原64T/F20/7W/R01–R06与整体门禁保持。


## 发货三状态操作的定向验收（v1.49）

test_mysql_shipment_state.py、test_mysql_shipment_state_boundaries.py、test_mysql_shipment_state_races.py定义119项局部规格：当前JWT/admin动作与原scope、原状态/资金守卫、完整实际关联、依赖/422私密响应、共享预付款仅原App释放、持久迟到事实、真实Invoice/authority等待、两种ON/OFF撤权提交序、实际回款与状态竞争、单commit前后故障及原version/event核对。所有新state_app请求SessionLocal.autoflush=False，另有显式False/True取消对照，匹配生产配置而非默认fixture假绿。

正向current余额等待用受控直接数据库变更维持Receipt/App及Batch汇总一致，只证明该次当前读取，不证明所有rawSQLwriter受授权屏障。共享deposit的reserved构造用于“不能释放另一App”的关联隔离，不证明该合成历史的原分配容量合法。现存89默认autoflush=True运行不能替代119生产会话范围；516导入失败不是业务反例。实际终态与联合回归仅由docs/handoff.md记录，不累计历史数量。

原47项预售SQLite金融单测保留两条取消断言，通过显式financial_state纯算法helper，不能当当前员工授权证明。薄五索引schema、有限21模型、合成外部证据和受控启动，不证明完整历史迁移、物理故障、真实供应商/SMTP/COS、全部writer或生产；F20/64T/W01–W07及全部上线门禁不因此关闭。


成功、提交已成功丢ACK、ON/OFF业务先commit及同版本竞争使用21模型全字段白名单：仅目标Settlement.state/version/updated_at、取消时本Settlement App.status和唯一action/reason/actor事件可改变。Receipt金额/费用/状态、其他App、历史事件及其余关联行精确不变。实际资金先commit的竞争在等待状态请求Invoice FOR UPDATE返回后、资金捕获前暂停，先取得外部已提交基线；失败状态409后全21图须相同。该门防止错误状态写入被吸收到baseline；不扩大为全DB/所有writer证明。

联合519中的status[target]准备提交与state-boundary[target_key]共用固定非法唯一键，造成1062夹具碰撞，未进入该status产品断言。两处仅改每例UUID非法键，status独立Session核坏键持久化；520同库按原先后顺序复验，原409/零写/noIO断言保留。准确终态在handoff，不声称修订后390整套新绿，也不新增产品F/I编号。


## 当前客户提交恢复记录的完整性（v1.60）

已配置Storage时，只有当前账号槽真正缺失才表示无恢复记录；读取失败、JSON损坏、非key-only对象或非法UUID均固定安全错误，先于newKey/POST拒绝，不吞为null或回显存储原文。App局部捕获并保留已认证身份、Requests和退出，安全提示允许重新读参考；不能让恢复错误变成登录失败。写后读回原raw才显示refreshRecovery=true，缺存储/写失败仍为有明确提示的内存模式。

operation在内存保留原marker raw；成功或确定首次拒绝仅移除当前账号同key且完整raw一致的marker。被替换/损坏或清理读失败时保留，已确认结果仍可展示，下一begin不能跨过残留标记。正常restore只保留key和原raw、不重建地址/PO/备注或POST；GET404保持不确定。当前sessionStorage属于同tab刷新恢复，不提供跨tab/关闭tab/清存储后的耐久保证，不是服务端授权或交易锁。


## 客户后续命令回执的一致性（v1.61）

接受/拒绝提案和PI、取消的客户端响应必须核原request_id、规范原/当前row_version（精确整数且current>=original）及受控current_state。提案另核冻结revision_id/content_hash和原接受ready_for_review/拒绝submitted；取消原cancelled。PI原回执无status，另核revision/hash/invoice_document_version匹配冻结bound_invoice_document_version及当前amendment_state=current/withdrawn/pending_customer/accepted。原回执version不能强制大于发送If-Match，成功回放优先于新命令版本校验；当前已发布/撤回或后续提案不抹除原成功。拒绝过期提案仍允许。

不完整/错对象/错修订/hash/文档版本/非法版本的POST响应保持uncertain，不允许新动作；仅核对当前原request_id。GET本身永不作为命令成功回执，异对象及非法状态/版本不进入latest展示，GET期间换身份保持已发送命令uncertain且清迟到数据。组件仅验证现有可见字段，不独立证明未返回的actor/动作/原因摘要；真实性仍由当前服务端授权、自然键/完整载荷冲突及原子保存保障。此版未新建端点、表或响应字段，没有把本地字段校验扩写为完整交易证明。

operation冻结数据仅内存；刷新/关tab/清存储后不能重建原reason或POST，本版不提供耐久恢复保证，不因GET状态相似自动宣称成功。端到端真实接口和当前权限联调仍须单独完成；T49–T50/T64不因105前端测试或合成API浏览器局部通过整体关闭。
