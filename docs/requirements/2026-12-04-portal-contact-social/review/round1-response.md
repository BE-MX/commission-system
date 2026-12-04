# 第 1 轮评审逐条处理记录

> 评审：[round1-antigravity.md](round1-antigravity.md) · 处理日期 2026-12-04
> 每条都对照代码核实过；「核实」列写依据。改动落在 design.md v2、codex-task.md v2、prototype/index.html。
> 亮哥拍板：只填链接、没传二维码时，电脑端按链接自动生成二维码。

## 方向性判断

| 条目 | 处理 | 核实 / 理由 |
|---|---|---|
| 一-1 OpenCV 识别属过度设计 | 采纳 | 按指示整体去掉识别与核对（`decoded_text` 列、`QR_NOT_FOUND`、`QR_KIND_MISMATCH`、`CONTACT_QR_MISMATCH` 全删）。上传图只做 Pillow 安全重编码，管理员看缩略图确认；无上传图有链接时自动生成 |
| 一-2 独立图片表合理 | 保留 | `SitePolicy.model_validate(site.policy_json)` 在报价、会话等多处调用，图片不能进 policy |

## P0

| 条目 | 处理 | 核实 / 理由 |
|---|---|---|
| P0-1 OpenCV 硬拦截误拒真实截图 | 采纳 | 同上，识别整体删除 |
| P0-2 `AdminRoute` 拦非 JSON → 415 | 采纳 | `admin_router.py:26-27` 确认。任务书改为 `AdminUploadRoute(AdminRoute)` 只给上传接口开 multipart，其余管理端写接口仍只收 JSON，并补「JSON 传上传接口 415、multipart 传其他接口 415」测试。核对过 FastAPI `include_router` 会保留子路由的 route class |
| P0-3 Pydantic pattern 前后瞻导致 502 | 采纳 | `card/schemas.py:22-24` 有 2026-08-02 生产 502 注释。账号 pattern 改为 `^[a-z0-9._]{1,30}$`，首尾点、连续点、保留路径放 `field_validator`；任务书「不许做」明确禁用，并加「模块导入即建模」测试 |
| P0-4 持全局锁做图片处理 | 采纳 | `admin_service.begin()` 调 `lock_authority(force=True)`；`image_service.admin_preview`（212-226 行）是两段式先例，`test_product_images.py:94` 断言处理时不在事务里。上传与客户读取（含自动生成，`authenticate` 同样加锁）都改两段式，并照搬该断言 |

## P1

| 条目 | 处理 | 核实 / 理由 |
|---|---|---|
| P1-1.1 短码强制大写 | 采纳 | 原样保留大小写 |
| P1-1.2 官方分享参数被吞或误拒 | 采纳 | 改用 `urlsplit`/`parse_qsl` 与 `new URL`/`URLSearchParams`；短码链接丢弃全部参数，号码链接只取 `text`。原型实测 `?text=Hi&type=…&app_absent=0` 只留 `text` |
| P1-1.3 `decodeURIComponent` 遇 `%` 抛错 | 采纳 | 改用 `URLSearchParams`，原型实测 `text=10% off` 不抛错 |
| P1-1.4 `_u/<账号>`、保留路径不全 | 采纳 | 支持 `_u`，保留路径补齐 `share direct tv channel about legal privacy terms directory nametag _n` |
| P1-1.5 长度上限矛盾 | 采纳并收紧 | `decoded_text` 列已删除；改为预填消息 ≤100 字、整条链接 ≤300 字符。比建议的 512 更紧：自动生成的二维码要在 148px 底板里能扫，链接越长码越密 |
| P1-2 `max-age=86400` 与 `PortalRoute`/nginx 冲突 | 采纳 | `router.py:46` 强制 `no-store`，nginx 模板 38-39 行同样覆盖；改为与 `catalog_image`（505 行）一致的 `private, no-store` + `nosniff` + CSP。版本号 `v` 仍保留，用于旧地址立刻 404 |
| P1-3.1 漏 `site_service.py` | 采纳 | 42 行 `validate_contacts` 不带 site；任务书改签名并处理 `site is None` |
| P1-3.2 漏 `test_models.py` 表数 | 采纳 | 14 行 `== 27` 确认，改 28 |
| P1-3.3 漏 `mysql_schema.py` | 采纳 | 45-47 行迁移元组确认 |
| P1-3.4 漏迁移测试与 downgrade 策略 | 采纳 | 照 `test_customer_settings_migration.py` 加迁移测试；downgrade 照 `204_portal_delivery_profile.py` 抛错拒绝 |
| P1-3.5 `customer_image` 缺 db、`filename` 多余、审计字段未定 | 采纳 | 改为 `customer_qr(db, token, kind, version)`；`upload` 去掉 `filename`；审计 `object_type`、`safe_diff_json` 写明 |
| P1-3.6 未初始化站点 | 采纳 | `site_for_admin` 在站点不存在时 503（`admin_service.py:35-36`）；后台小方块禁用并提示先保存站点，服务端拒绝未初始化时带 `*_qr` 的名片。自动生成不依赖上传，未初始化也能用 |
| P1-4 有界读取、解压炸弹、nginx 上限 | 采纳并补全 | 有界读、像素检查前置、捕获四类异常。另核实到评审没写到的一点：主站入口按接口登记上限的唯一来源是 `deploy/storage_upload_routes.py` 的 `LIMITS`，`/api/` 默认位置没设 `client_max_body_size`（nginx 默认 1MB），任务书加一行「业务 5MB / 网关 6MB」并同步 `deploy/tests/test_storage_routing.py` |
| P1-5.1 刷新后拿不到识别结果 | 不再适用 | 识别已删除，后台不再显示「已识别」 |
| P1-5.2 保存后不回刷、未失焦就保存 | 采纳 | `PortalSettings.vue:69` 确认保存后未回刷名片；任务书要求回刷，`sitePolicyPayload` 内再规范化一次 |
| P1-5.3 失焦回写清掉「已核对」 | 采纳 | `PortalSettings.vue:34` 的深度 watch 与 `portalSettingsKeyboard.browser.mjs` 的断言确认；原型与任务书都改为值真的变了才回写 |

## P2

| 条目 | 处理 | 核实 / 理由 |
|---|---|---|
| P2-1.1 单卡太高 | 采纳 | 首行三列；每个渠道一行；二维码位 148px → 64px。桌面单卡高度从 v1 原型约 830px 降到约 420px（浏览器实测） |
| P2-1.2 说明文字重复 | 采纳 | 删去区块副标题、「显示给客户看的号码」、与 placeholder 重复的说明、上传框里的三行字和截图指引；每个渠道只剩一行反馈 |
| P2-1.3 IG 失焦误报 | 采纳 | 原型实测：输入 `@shirley` 失焦不再出现「已去掉追踪参数」 |
| P2-1.4 号码框粘链接报错 | 采纳 | 号码框粘链接自动挪到链接框，原型实测通过 |
| P2-1.5 移除链接留着二维码不提示 | 采纳 | 原位红字「已上传二维码，还需要填号码或链接」 |
| P2-1.6 裸色值 | 采纳 | 原型色值只在 `:root` 令牌里；后台段用 `tokens.css` 现有变量名，门户只新增 `--portal-qr-plate` |
| P2-2.1 320px 溢出 | 采纳 | 去掉负外边距，≤340px 缩小图标和按钮；原型实测 390 与 320 弹窗 `scrollWidth == clientWidth`，后台无越界元素 |
| P2-2.2 展开后文案不变 | 采纳 | Show / Hide 随状态切换 |
| P2-2.3 原生 dialog 动效竞态 | 采纳 | 保持原生 `<dialog>`，打开用 `@starting-style`，关闭不做动画立即关闭 |
| P2-2.4 裂图与 referrer | 采纳 | `referrerpolicy="no-referrer"`、地址前缀校验、`@error` 去卡，全失败去掉扫码区；原型加「二维码加载失败」场景实测 |
| P2-2.5 号码只格式化 +86；头部文案层数 | 部分采纳 | 号码改为原样 E.164（与现状一致）。头部四层文案是现有产品文案，本需求不改，只压缩间距 |
| P2-3.1 pytest 缺 `--confcutdir` | 采纳 | `tests/portal/conftest.py` 头注释确认 |
| P2-3.2 精确断言漂移、旧数据兼容用例 | 采纳 | 已逐个列入任务书；`portalSettingsKeyboard.browser.mjs:42` 现有期望值本来就缺 `auto_fees` 等字段（既有欠账），要求一并对齐 |
| P2-3.3 `account-switch` 残留二维码 | 采纳 | 列入任务书 |

## P3

| 条目 | 处理 | 理由 |
|---|---|---|
| P3-1 缩到 512/600px 并 optimize | 采纳（640px） | 弹窗最大 148px，2 倍屏约 300px；640 给带头像的官方截图留余量 |
| P3-2 多业务员折叠 | 不采纳 | 单卡已降到约 420px；折叠会让管理员每次编辑多一步点击；等名片多到翻找困难时再加 |
| P3-3 加入不可变守卫 | 采纳 | `immutability.install_guards()` 加 `ContactImage` |
| P3-4 自动生成先拍板 | 已拍板 | 亮哥选「无上传图有链接时自动生成」 |

## 本轮仍需亮哥拍板

无。
