# 批判性评审报告：门户业务员名片加 Instagram / WhatsApp 链接与二维码

- **评审对象**：
  - [design.md](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/design.md)
  - [prototype/index.html](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/prototype/index.html)
  - [codex-task.md](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/codex-task.md)
- **对照源码**：`backend/app/portal/{schemas,contact_service,site_service,admin_router,router,admin_service,image_service,auth_service,access_policy,models,model_base}.py`、`backend/app/card/schemas.py`、`deploy/nginx/customer-orders.conf.template`、`frontend/src/{api/portal.js,api/request.js,views/portal/PortalSettings.vue,views/portal/sitePolicy.mjs}`、`frontend-portal/src/{components/SalesContact.vue,components/ProductImage.vue,styles/tokens.css,styles/app.css}` 及相关测试。
- **总结论**：**改后再交 Codex**。方案大方向（字段扩展进 `policy_json.sales_contacts`、不改 `policy_version`、白名单外链、独立表存小图）合理，但存在多处会直接导致**接口 415 / 生产 502 / 真实截图传不上去 / 全局锁阻塞 / 既有测试必挂**的硬伤，且 OpenCV 硬拦截属于明显过度设计。

---

## 一、核心判断：是否过度设计？

1. **OpenCV 识别二维码并硬拦截：明显过度设计，且在真实业务中会反伤可用性（见 P0-1）**。
   - 目标用户是拥有 `portal_site:admin` 的内部站点管理员（仅 5–20 名业务员名片），不是公网匿名 UGC。
   - `cv2.QRCodeDetector`（普通 OpenCV，不含 `wechat_qrcode` 模型）对**真实 Instagram 渐变圆点带 Logo 截图**和**带中心图标/深色模式的 WhatsApp 整屏截图**误拒率极高，而方案将其做成 `422 QR_NOT_FOUND` 硬阻断，极易把 Shirley 的正版截图直接拦死。
   - 且 WhatsApp 官方二维码本身是 `wa.me/qr/<码>`，Shirley 给的链接是 `wa.me/message/<码>`，方案自己都承认短码无法与号码/另一条短码核对——花了最多复杂度，最核心场景反倒核对不了。
   - **更简单且够用的做法**：
     - **先拍板最简路线**：若业务核心诉求是“客户在桌面端能扫码加 WhatsApp / 关注 IG”，直接使用后端已有的 `qrcode[pil]`（或前端 SVG）按白名单规范链接**自动生成二维码**即可——零新表、零迁移、零上传、零 OpenCV、100% 与链接一致。
     - **若业务明确要求保留“上传二维码图片”**（展示官方带头像/样式截图）：只做 **Pillow 安全重编码**（大小/格式/像素上限/摆正/去 EXIF/缩至最长边 512–600px/白底 PNG），**砍掉 OpenCV 硬拦截**（最多改为非阻塞的尽力而为回填，识别不出不报错，由管理员看缩略图人工确认），并把 `design.md §9` 明确拍板为“有上传图用上传图，无上传图但有链接时桌面端自动生成”。
2. **单独建图片表 `ark_order_portal_contact_images`：不算过度设计，在当前架构下合理**。
   - 核实源码：`SitePolicy.model_validate(site.policy_json)` 在报价、下单、提案、PI 复核、会话等高频路径每次都会执行，图片绝不能塞进 `policy_json`。
   - 办公室/云端双实例共用 RDS MySQL，本地文件无法跨机直读，走素材库又要混入产品资产并叠 `asset:admin` 权限；项目内 `cross_border` / `alibaba_feed` 已有 `MEDIUMBLOB + deferred` 存私有小文件的先例。因此**独立小表方案可保留**（去掉 OpenCV 后可顺带删掉 `decoded_text` 列，表更干净）。

---

## 二、按严重程度列问题与建议改法

### P0 · 阻断级（不改会导致功能不可用、生产故障或直接翻车）

#### P0-1. OpenCV `QRCodeDetector` 硬阻断会拦截真实的 IG / WhatsApp 手机截图
- **位置**：`design.md` §1(5)、§3；`codex-task.md` §3、测试与验收标准 §2。
- **问题**：
  - 后台明确引导管理员“WhatsApp → 设置 → 二维码，截图即可 / Instagram → 个人主页 → 分享 → 二维码”，但真实 App 截图含整屏 UI 边框、渐变色彩、圆点模块、中心 Logo、深色背景。`cv2.QRCodeDetector` 对这类样式码识别率很差，压缩到 1024px 后更易失败，设为 `422 QR_NOT_FOUND` 会导致真实业务员截图无法上传。
  - 任务书测试仅用 `qrcode` 生成标准黑白合成码，**会完美掩盖这一线上致命问题**。
  - 同时，原型和实际场景中 `whatsapp_link` 是 `wa.me/message/AAA` 而截图是 `wa.me/qr/BBB`，`design.md` §2 未定义两者不一致时的处理逻辑，规范自身存在缺口。
- **建议改法**：
  - **推荐**：取消 OpenCV 识别与 `decoded_text` 核对（删除 `QR_NOT_FOUND` / `QR_KIND_MISMATCH` / `CONTACT_QR_MISMATCH` 及 `decoded_text` 列），仅保留 Pillow 真实图片校验与重编码 + 管理员缩略图人工核对；同时在 `design.md §9` 拍板“有链接无图时自动生成二维码”。
  - 若坚持保留识别，只允许作为**非阻塞辅助回填**（识别失败静默放行，不拦截上传），且必须用真实的 IG 渐变圆点截图与 WA 官方截图实测验证。

#### P0-2. `AdminRoute` 强制拦截非 `application/json` 请求，上传接口会直接 415
- **位置**：`backend/app/portal/admin_router.py:28-29`；`codex-task.md` §5 漏写。
- **证据**：
  ```python
  if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
      reject("INVALID_INPUT", "请使用 JSON 格式提交。", 415)
  ```
- **问题**：`codex-task.md` 让 Codex 直接在 `admin_router.py` 加 `POST /settings/contact-images`（multipart），未提及 `AdminRoute` 拦截；Codex 若随手放宽全局 `AdminRoute` 还会削弱其他管理端接口的 Content-Type 约束。
- **建议改法**：在 `codex-task.md` §5 明确指出只在 `POST /settings/contact-images` 单点允许 `multipart/form-data`（例如独立路由或按精确路径白名单豁免），其余所有管理端写接口仍严格要求 `application/json`，并补测试验证其他管理端 POST 传 multipart 仍返回 415。

#### P0-3. Instagram 正则包含前瞻/后顾，放进 Pydantic `StringConstraints(pattern=...)` 会触发本仓库已发生过的生产 502
- **位置**：`design.md` §2（`^(?!.*\.\.)(?!\.)[a-z0-9._]{1,30}(?<!\.)$`）；对照 `backend/app/card/schemas.py:22-24`。
- **证据**：本仓库 `card/schemas.py` 已有血泪注释：`pydantic-core` 的 Rust 正则引擎不支持 look-around，`(?!...)` 会在建模时直接炸掉应用（2026-08-02 生产 502 实案，本地版本可能测不出来）。
- **建议改法**：在 `design.md` §2 和 `codex-task.md` §1 明确禁止在 Pydantic `StringConstraints(pattern=...)` 里使用 `(?!...)` / `(?<!...)`；改为 `pattern=r"^[a-z0-9._]{1,30}$"`，把首尾点、连续 `..` 和保留路径检查写在 Python `field_validator` 中（如 `value.startswith('.') or value.endswith('.') or '..' in value`）。

#### P0-4. `upload` 在持有全局 `AuthorityBarrier` 锁期间执行 Pillow / OpenCV，违背门户锁纪律
- **位置**：`codex-task.md` §3（`admin.begin(...)` → 校验/Pillow 缩放编码/OpenCV 识别 → 入库）。
- **证据**：`admin_service.begin()` 调用 `lock_authority(db, force=True)` 锁住全局唯一的 `ark_order_portal_auth_barriers` 行。门户内所有耗时操作（`admin_router.py:172` bcrypt、`image_service.py:166,220` 图片解码编码、`test_product_images.py:94` 断言 `assert not ctx.db.in_transaction()`）均严禁在持锁事务内执行，否则一次 16MP 图片上传会卡死全站客户登录、下单与管理操作。
- **建议改法**：按 `image_service.admin_preview` 两段式模式：先 `admin.begin` + `site_for_admin` 鉴权并 `db.commit()` 释放锁 → 无锁状态执行文件读取、Pillow 解码重编码（及可选识别）→ 再次 `admin.begin` + `site_for_admin` 复核权限并短事务落库 + 写 `AuditEvent` + `commit`。

---

### P1 · 高风险（安全漏洞、数据/契约破坏或运行期必炸）

#### P1-1. WhatsApp 短码被强制 `.toUpperCase()`，且用正则解析 URL 存在多处解析/安全漏洞
- **位置**：`design.md` §2、`prototype/index.html:272-296`、`codex-task.md` §1 与测试段。
- **问题**：
  1. **强制大写破坏外部不透明 Token**：`prototype/index.html:277` 和 `codex-task.md:54` 把 `wa.me/message/abc123xyz` 强制转为大写。WhatsApp 短码为第三方不透明标识，若含小写/区分大小写字符，强改大小写会静默破坏链接。
  2. **官方分享参数被吞进预填消息或被误拒**：WhatsApp 官方复制的链接常带 `?text=Hi&type=phone_number&app_absent=0` 或 `wa.me/message/XXXX?src=qr`。原型正则 `(?:\?text=([^#]*))?` 会把 `&type=phone_number&app_absent=0` 整个吞进 `text` 参数发给客户，而 `wa.me/message/XXXX?src=qr` 会直接被拒。
  3. **非法 `%` 触发前端未捕获异常**：`decodeURIComponent(m[2]...)` 遇到 `?text=10% off` 会抛 `URIError`。
  4. **Instagram 官方二维码常见格式 `instagram.com/_u/<handle>` 被错误解析成 `_u`**，且保留路径缺少 `share`、`direct`、`tv` 等常见非主页路径。
  5. **长度上限自相矛盾导致 DB 溢出**：`codex-task.md` 允许预填消息 ≤ 500 字，中文/特殊字符 URL 编码后可达 1500–4500 字节，远超 `design.md` §3 中 `decoded_text` 的 `VARCHAR(512)` 与前端 `maxlength="600"`。
- **建议改法**：
  - 后端用 `urllib.parse.urlsplit` + `parse_qsl`，前端用 `new URL` + `URLSearchParams` 解析（先校验 `scheme in ("http", "https")`、无 `username/password`、无非标准端口、无反斜杠、无控制字符、`hostname` 精确在白名单集合内），不要手写长正则解析 URL。
  - `wa.me/message/<code >` 与 `wa.me/qr/<code>` **原样保留大小写**，忽略/剥离 `src`、`igsh`、`utm_*`、`type`、`app_absent` 等跟踪参数。
  - Instagram 支持 `instagram.com/_u/<handle>` 提取 `<handle>`，保留路径补齐 `share`、`direct`、`tv`、`channel`、`about`、`legal`、`privacy`、`terms`、`directory`、`nametag`。
  - 预填消息限制 ≤ 200 字，且**规范化后的完整 URL 总长 ≤ 512 字节**（前后端统一校验）。

#### P1-2. `Cache-Control: private, max-age=86400` 与 `PortalRoute` 和生产 Nginx 冲突，且违背即时撤销语义
- **位置**：`design.md` §4；`codex-task.md` §5；对照 `backend/app/portal/router.py:46-47` 与 `deploy/nginx/customer-orders.conf.template:38-39`。
- **证据**：
  - `PortalRoute` 在路由返回后强制覆盖 `response.headers["Cache-Control"] = "no-store"` 与 `Pragma: no-cache`。
  - 生产 Nginx 模板同样写了 `proxy_hide_header Cache-Control; add_header Cache-Control "private, no-store" always;`。
  - 而且对个人二维码若允许浏览器缓存 24 小时，管理员取消批准或客户换负责人后，同一浏览器仍可能命中缓存，违背门户的即时撤权原则。
- **建议改法**：统一改为 `Cache-Control: private, no-store`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'`（与 `router.py:505` 的 `catalog_image` 一致），删除 `max-age=86400` 要求。

#### P1-3. 任务书漏掉多处必改同类文件与测试，`pytest` / MySQL 测试必挂
- **位置**：`codex-task.md` 全文。
- **具体遗漏**：
  1. **`backend/app/portal/site_service.py` 未列出**：第 42 行调用 `validate_contacts(db, body.policy.sales_contacts)` 未传 `site`，无法校验二维码是否属于当前站点，也未处理首次初始化 `site is None` 时提交带二维码字段的边界。
  2. **`backend/tests/portal/test_models.py:14` 未列出**：硬编码 `assert len(tables) == 27`，新增表注册后 `pytest tests/portal` 立即失败（须同步改为 28）。
  3. **`backend/tests/portal_mysql/mysql_schema.py:45-47` 未列出**：硬编码门户 MySQL 迁移文件元组，不加入新迁移文件会导致 `test_mysql_migrations.py` 与 `test_mysql_contact.py` 建表缺失失败。
  4. **新增 Alembic 迁移单测未列出**：门户历次迁移（如 `test_catalog_families_migration.py`、`test_access_request_migration.py`）均有独立 DDL/downgrade 测试；且任务书未说明新迁移的 `downgrade()` 策略（按门户惯例或为空表允许 drop / 非空拒绝）。
  5. **`contact_image_service.customer_image(principal, kind, version)` 签名漏了 `db`**（`content` 为 `deferred` 列必须查库；且最好按 `image_service.customer_image(db, token, ...)` 由 service 统一鉴权与查询）；`upload(..., filename, ...)` 参数多出未使用的 `filename`，且未指定 `AuditEvent` 的 `object_type` 与 `safe_diff_json`。
  6. **首次未初始化站点（`configured: False`, `site is None`）上传二维码未定义**：此时 `site_for_admin(db)` 直接抛 503，后台界面若允许此时点上传会报错；需在未初始化时禁用上传位并提示“请先保存初始化站点配置后再上传二维码”，后端 `validate_contacts` 在 `site is None` 时拒绝非空 `*_qr`。

#### P1-4. 上传文件读取未要求有界读取，且缺少解压炸弹异常处理与 Nginx 请求体上限核查
- **位置**：`design.md` §3；`codex-task.md` §3。
- **问题**：
  - 若在路由或 service 直接 `await file.read()` 再判 `> 5MB`，恶意/误传的大文件会先完整读入内存。
  - 未显式要求捕获 `Image.DecompressionBombError` / `UnidentifiedImageError`（参照 `image_service.py:178`），超大尺寸压缩图会抛 500。
  - `frontend/nginx.conf` 的 `location /api/` 未设置 `client_max_body_size`（Nginx 默认 1MB），手机原图截屏（常为 1.5–4MB）在走 Nginx 时可能直接 413 根本到不了 FastAPI。
- **建议改法**：
  - 读取文件用有界分块读 `MAX_BYTES + 1` 字节（超限立即 413 `IMAGE_TOO_LARGE`）。
  - 像素上限检查放在 `exif_transpose` / `convert` 之前，并显式捕获 `Image.DecompressionBombError`、`UnidentifiedImageError`、`OSError` 返回 422 `IMAGE_INVALID`。
  - 顺带核对生产主站 Nginx 的 `client_max_body_size`（或前端上传前检查 `file.size <= 5MB` 并在文档中注明 Nginx 限制）。

#### P1-5. 刷新页面后后台拿不到已存二维码的 `decoded_link`；直接点保存可能绕过失焦规范化
- **位置**：`design.md` §4–§5；`frontend/src/views/portal/PortalSettings.vue:69`、`sitePolicy.mjs`。
- **问题**：
  - 页面刷新读取 `GET /settings` 时，`sales_contacts` 只存了 UUID，`GET /settings/contact-images/{id}` 只返回 PNG 字节，前端无法还原原型里展示的 `✓ 已识别：wa.me/qr/...`（若按 P0-1 砍掉 OpenCV 识别文案，该断层自然消除；若保留，必须由接口补元数据）。
  - `PortalSettings.vue:69` 保存成功后未用服务端返回的 `result.policy.sales_contacts` 回刷 `form.sales_contacts`，若用户未失焦直接提交，前端界面会残留旧的未规范化文本；且 `sitePolicyPayload(form)` 必须在打包提交前再执行一次规范化，不能只依赖 `blur`。
  - `PortalSettings.vue:34` 有 `watch(form, () => { confirmed.value = false }, { deep: true, flush: 'sync' })`，而 `portalSettingsKeyboard.browser.mjs:65` 明确测试“Tab 经过输入框不编辑时不能取消勾选确认框”。如果新输入框的 `blur` 处理器在值未变化时仍赋值（如 `null` ↔ `''` 或强加 `@`），会破坏键盘交互测试。
- **建议改法**：`sitePolicyPayload` 内执行完整规范化；`blur` 仅在规范化结果与当前值确实不同时才回写；`save()` 成功后同步刷新 `form.sales_contacts`；`SalesContactEditor.vue` 显式接收 `:disabled="locked"`，冻结态禁止点击/键盘/拖拽上传。

---

### P2 · 中等问题（原型体验、细节一致性与测试完备性）

#### P2-1. 后台原型存在冗余文案、纵向高度膨胀与明显交互 Bug
- **位置**：`prototype/index.html:214-246, 307-331`。
- **问题**：
  1. **纵向过于臃肿**：当前 `PortalSettings.vue` 每张名片仅 2 行输入框；原型中拆出独立 Email 空半行（第 221 行空 `<div>`）+ 两个高大通道卡片（含多层提示文字 + 148px 上传框），单张名片高达 ~580px，10 个业务员就会拉到近 6000px，管理员滚动到底部填原因和保存非常费劲。
  2. **说明文字过多、重复**：WhatsApp 区同时存在区块副标题（「号码和链接填一个即可…」）+ 号码下固定说明（「显示给客户看的号码。」）+ 链接下固定说明（「如 wa.me/message/…」，与 placeholder 重复）+ 实时预览（「客户点击打开…」）+ 上传框内 3 行字 + 上传框下截图指引。
  3. **原型 Bug — Instagram 失焦永远误报“已去掉追踪参数”**：`prototype/index.html:329` 回写 `'@' + r.value`，下一次失焦拿 `'@shirley...' !== 'shirley...'` 比较永远为真，就算只输入 `@shirley` 也会绿字提示「已整理为账号；链接里的追踪参数已去掉」。
  4. **自动挪框单向不对称**：往链接框粘 `wa.me/86138...` 会自动挪到号码框；但往第一个框（号码框）粘 `wa.me/message/...` 却直接报红错，不符合直觉。
  5. **移除链接但留着二维码时无即时提醒**：清空号码和链接但保留已上传二维码，表单不提示，点底部保存才报错。
  6. **原型含大量裸 Hex**：`#cfc6b3`、`#fffaf0`、`#fff4dc` 等未走 `frontend/src/styles/tokens.css`，照搬会触发 `CLAUDE.md` 红线 13 与 `check_conventions.py` 报错。
- **建议改法**：
  - 合并第一行为 3 列（方舟员工 / 对外称呼 / 对外邮箱）或保持 2×2 紧凑排布，去掉空半行；缩小上传位到 `108–120px` 或横向紧凑条（缩略图 64px + 操作按钮），避免多业务员页面过长。
  - 删除「显示给客户看的号码。」和链接框与 placeholder 重复的默认说明；只在出错或确实发生自动改写时显示反馈行；截图指引收成简短单行或 tooltip。
  - 修复 IG 失焦 diff 判断（按是否真有 URL/参数变化给出准确文案）；号码框粘入 `wa.me/` 链接也自动挪入链接框（或进一步评估是否干脆合并成单一 WhatsApp 输入框）。
  - 实时校验“有二维码时须有对应渠道”，清除链接时给原位提示。

#### P2-2. 客户弹窗在 320px 窄屏、展开按钮文案、原生 `<dialog>` 动效与图片失败态存在隐患
- **位置**：`prototype/index.html:145, 173-187, 406-425`；`codex-task.md` §10。
- **问题**：
  1. **320px 窄屏溢出风险**：`.channel-row` 使用 `margin: 0 -8px`，且 320px 下内容区仅 248px，扣除 40px 图标、间距与右侧按钮后中间文本仅剩约 100px，长邮箱易把行撑宽或因负外边距触犯 `contact.browser.mjs:28` 的 `dialog.scrollWidth <= dialog.clientWidth + 1` 断言。
  2. **展开/收起按钮文案不变**：手机端点击 `Show QR codes` 展开后，文字依然是 `Show QR codes` 而非 `Hide QR codes`（或中性文案 `QR codes`）。
  3. **原样 `<dialog showModal()>` 动效陷阱**：原型用普通 `<div class="backdrop">` 模拟弹窗，但真实 `SalesContact.vue` 用原生 `<dialog showModal()>`。原生 `dialog.close()` 会立刻移出渲染层，140ms 关闭动效若硬写 `setTimeout` 再 `close()`，容易与 `SalesContact.vue` 的 `@close="clear"`、切换账号即时关闭及 Playwright `waitFor({ state: 'hidden' })` 产生竞态。
  4. **图片加载失败无兜底 & 缺少安全属性**：`<img>` 未设 `referrerpolicy="no-referrer"`，且若二维码请求 404/503（例如刚被管理员撤图或网络波动），白色 156px 底板上会出现难看的浏览器裂图图标。
  5. **手机号格式化只认 `+86`**：原型 `fmtPhone` 仅匹配中国 `+86` 11 位，其他国家号码原样无空格；且弹窗头部叠了 `PERSONAL SUPPORT` / `Your LeShine representative` / `Shirley` / `Here to help...` 四层文案，在手机端略占高度。
- **建议改法**：
  - 取消 `.channel-row` 的负外边距（改为内边距或让 `<ul>` 承担留白），在 320px 窄屏缩小图标/gap 或允许次要文本折行，确保严格通过 320px 零横向滚动检查。
  - 展开态按钮改为 `Hide QR codes`（或统一用 `QR codes` 配旋转箭头）。
  - 明确保留原生 `<dialog>`，动效采用现代 CSS `@starting-style` + `transition-behavior: allow-discrete`（不支持则优雅降级无动画直接开闭），不要用延迟 `setTimeout` 延后 `dialog.close()`，确保切账号/Esc 立即清理无竞态。
  - 给二维码 `<img>` 加 `referrerpolicy="no-referrer"`、只接受 `/api/portal/v1/sales-contact/qr/` 开头路径，并处理 `@error`（隐藏失效卡片或展示轻量提示，不留裂图）；同时在 `frontend-portal/src/styles/tokens.css` 补齐新增语义令牌（如 `--portal-qr-plate`、`--portal-row-hover`，或直接复用 `--portal-page`）。
  - 压缩弹窗头部间距，手机号统一直接展示 E.164 或按通用国际格式展示，不特化 `+86`。

#### P2-3. 验收标准与测试命令细节不够精确，部分条目无法直接按字面跑通
- **位置**：`codex-task.md` 测试与验收标准 §1–§5。
- **问题**：
  1. **pytest 命令缺 `--confcutdir`**：`codex-task.md:69` 写 `cd backend && pytest tests/portal`，但 `backend/tests/portal/conftest.py:3` 明确要求 `pytest --confcutdir=tests/portal tests/portal`（且不能存在 `backend/.env`）。
  2. **既有测试断言漂移与覆盖盲区**：
     - `frontend/tests/portalSettingsKeyboard.browser.mjs:42`、`portalLiveContacts.browser.mjs:46`、`portalSitePolicy.test.mjs:24`、`backend/tests/portal/test_sales_contact.py:24`、`backend/tests/portal_mysql/test_mysql_contact.py:51` 均做了精确 `==` / `deepEqual` 断言，全部要同步更新（其中 `portalSettingsKeyboard.browser.mjs:42` 目前连 `auto_fees` 都未同步，需提前告知 Codex）。
     - `frontend-portal/tests/contact.browser.mjs:24-25` 断言旧链接名 `Email April` / `Chat on WhatsApp`，改为渠道行后可访问名称会变化，需明确新可访问名并同步测试。
     - 验收标准 §4“已有名片（无新字段）读写、展示与上线前一致”缺少明确自动化用例：应要求在测试中直接向 `site.policy_json` 写入**不含 4 个新键的旧格式 JSON**，验证 `read_settings`、`contact_view`、`GET /sales-contact`、前端渲染全链路兼容。
  3. **多张二维码场景下的 `account-switch.browser.mjs` 回归**：未要求在 `contact` 模式下验证账号切换后不残留旧账号二维码 DOM。
- **建议改法**：修正测试命令为 `cd backend && pytest --confcutdir=tests/portal tests/portal`；补齐上述遗漏测试文件清单（含 `test_models.py`、`mysql_schema.py`、新迁移测试、老 `policy_json` 缺键兼容性测试、表单 `aria-label` 约定）；明确区分无需 MySQL 的本地必跑验证与需要隔离 MySQL 的可选/阶段验证。

---

### P3 · 建议优化（可顺手改进）

1. **上传 PNG 尺寸上限从 1024px 降为 512px（或 600px）并开启 `optimize=True`**：弹窗最大展示 `156px`（2× 视网膜屏 `312px`），`512px` 足够扫码清晰，且彩色渐变截图体积可缩小 3–4 倍（从 1–2MB 压到 ~100–300KB），减轻 RDS 存储与海外客户手机加载耗时。
2. **后台多业务员折叠或分组展示**：若已配置 5+ 位业务员，考虑给每张名片一个清晰标题栏（员工名 + 渠道标签摘要 + 批准状态），或把二维码上传区做紧凑，减少误改他人名片的风险。
3. **`immutability.py` 明确口径**：`design.md` §3 声明图片记录“只增不改、留作审计”，决定是否把 `ContactImage` 加入 `app/portal/immutability.py` 的 ORM 不可变守卫，写进 `codex-task.md` 避免歧义。
4. **`design.md §9` 应在交 Codex 前拍板定案**：不要把未拍板的“是否自动生成二维码”留给 Codex 猜测；建议拍板为“**支持上传 + 未上传但有链接时自动生成**”（或在确认业务不需要品牌截图后直接选最简“纯自动生成”）。

---

## 三、最终结论与交付前最小修改清单

**结论：改后再交 Codex。**

在把 `codex-task.md` 交给 Codex 前，建议先完成以下 **6 项收口**（改动量很小，但能直接避免返工和线上事故）：

1. **拍板二维码策略**：砍掉 OpenCV 硬拦截（最推荐：要么纯自动生成零新表；要么保留独立表 + Pillow 重编码 + 管理员看图确认，并顺手支持无图时桌面端自动生成）。
2. **修正 4 个后端硬约束**：
   - 明确 `AdminRoute` 仅对 `POST /settings/contact-images` 放行 `multipart/form-data`；
   - 禁止在 Pydantic `pattern=` 中使用正则前瞻/后顾（防 502）；
   - 上传改为“鉴权释放锁 → 无锁有界读 + Pillow 处理 → 复核入库”两段式，不持 `AuthorityBarrier` 锁做图像处理；
   - 客户端图片接口响应头对齐 `PortalRoute`/Nginx（`private, no-store` + `CSP: default-src 'none'` + `nosniff`），去掉矛盾的 `max-age=86400`。
3. **重写链接白名单规范化规则**：改用标准 URL 解析库（非脆弱正则），保留 `wa.me/message|qr` 短码大小写，兼容 `instagram.com/_u/` 与官方分享 query 参数，统一 URL 总长 ≤ 512 字节。
4. **补全任务书遗漏文件与边界**：加入 `site_service.py`、`test_models.py`、`mysql_schema.py`、新迁移测试；补全 `customer_image` 的 `db` 参数、首次未初始化站点（`site is None`）处理、`AuditEvent` 字段、以及无变化失焦不误清 `confirmed` 与保存后回刷表单。
5. **精简原型交互与文案**：修复 IG 失焦提示 Bug、320px 负外边距隐患、展开按钮文案、砍掉重复辅助文字并压缩单卡高度；明确保留原生 `<dialog>` 与图片 `@error` 兜底、不用裸 Hex。
6. **修正验收命令与用例**：`pytest --confcutdir=tests/portal tests/portal`，补齐老 `policy_json` 缺 4 个新键的兼容测试。
