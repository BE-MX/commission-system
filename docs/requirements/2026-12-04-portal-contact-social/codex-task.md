# 实现任务书：门户业务员名片加 Instagram / WhatsApp 链接与二维码

> v2.1 · 方案：[design.md](design.md)（字段规则、接口、交互以它为准）· 原型：[prototype/index.html](prototype/index.html) · 评审处理：[review/round1-response.md](review/round1-response.md)、[review/round2-response.md](review/round2-response.md)
> 执行前读：根目录 `CLAUDE.md`（红线 1–8、11–13、23）、`AGENTS.md`（分支、迁移编号）、`docs/database.md` 命名宪法。

## 目标

站点管理员在「客户下单门户 → 站点设置 → 获准对外展示的业务员名片」里，可为每位业务员填 WhatsApp 链接、Instagram 账号，并可各上传一张二维码；客户在门户联系弹窗里一键打开这些渠道。电脑端显示二维码：有上传图用上传图，没上传但有链接时按链接自动生成。

## 不许做

- 不改共享层（`app/api|services|models|schemas`），只动 `app/portal/` 和下列文件。
- 不识别二维码图里的内容（不引入 OpenCV 识别），不做「图与链接是否一致」的核对。
- 不接受白名单以外的网址；客户端 href 只用服务端规范化结果或固定模板拼接。
- Pydantic `pattern=` 里不许出现 `(?=`、`(?!`、`(?<=`、`(?<!`（pydantic-core 不支持，会在建模时让应用起不来）。
- 图片解码、编码、二维码生成不许在 `admin.begin` / `authenticate` 持有的全局锁事务里做。
- 不放宽 `AdminRoute` 的 JSON 限制，只给一个上传接口单独开 multipart。
- 不改 `policy_version` 规则；不把二维码放素材库、本地 uploads 或 COS；不在开发机对共享库跑迁移，写入型测试只用 SQLite 夹具或隔离库。

## 后端

1. `backend/app/portal/schemas.py`
   - 新增模块级 `normalize_whatsapp(number, link) -> (number|None, link|None)` 与 `normalize_instagram(raw) -> handle|None`，用 `urllib.parse.urlsplit` / `parse_qsl` 实现 design.md §2 全部规则（主机精确白名单、无用户名/端口/反斜杠/控制字符、短码保留大小写、丢弃追踪参数、`_u/<账号>`、保留路径、预填消息 ≤100 字、整条链接 ≤300 字符）。
   - `SalesContact` 新增 `whatsapp_link`、`instagram`、`whatsapp_qr`、`instagram_qr`（均可空；后两者 UUID 字符串）。`field_validator(mode="before")` 先判 `isinstance(value, str)`，只对字符串规范化，非字符串原样交回，保留现有 `strict=True` 对数字、布尔等类型的拒绝；`model_validator` 调用上面两个函数；获准至少一个渠道（四选一）；有上传二维码必须有对应渠道；号码与链接内号码冲突报错。
2. `backend/app/portal/contact_models.py`（新）+ Alembic 迁移：表 `ark_order_portal_contact_images`，列见 design.md §3；`content` 用 `LargeBinary().with_variant(MEDIUMBLOB(), "mysql")` 且 `deferred`；表注释、列 `comment=`、`created_at` 用 `beijing_now`；`downgrade()` 抛错拒绝（照 `204_portal_delivery_profile.py`）。迁移编号先按 AGENTS.md 查全部分支最新编号，revision ID ≤32 字符，建完立即 `git add`。模型按门户现有方式注册；`immutability.install_guards()` 把 `ContactImage` 加入只增不改不删的守卫。
3. `backend/app/portal/contact_image_service.py`（新）
   - `upload(db, actor_id, kind, stream)`：两段式（design.md §3）。有界读取 `MAX_BYTES + 1`（5MB）；像素上限检查在 `exif_transpose` 之前；最长边 640、铺白、PNG `optimize=True`；捕获 `UnidentifiedImageError`、`Image.DecompressionBombError`、`OSError`、`ValueError` → 422 `IMAGE_INVALID`；超大 → 413 `IMAGE_TOO_LARGE`；按红线 6 记日志并 `print(flush=True)`。第二段写审计（`object_type="site_contact_image"`、`action="contact_image_uploaded"`、`safe_diff_json` 只含 kind/byte_size/width/height/sha256）。
   - `admin_image(db, actor_id, public_id)` → PNG 字节。
   - `customer_qr(db, token, kind, version)`：鉴权 → 取当前负责人、已获准名片的上传图引用或可点地址 → 计算期望版本（上传图 `public_id`，或 `g-` + 地址 sha256 前 16 位），不匹配 404 `IMAGE_UNAVAILABLE` → `db.commit()` → 无锁阶段：上传图按 id 单独查 `content`（行已不存在也 404 `IMAGE_UNAVAILABLE`），查完 `db.commit()` 结束读事务；否则用 `qrcode` 生成 PNG（纠错 M、border 4）。只填号码的名片（含上线前的老名片）按 `wa.me/<号码>` 生成。
4. `backend/app/portal/contact_service.py`
   - `validate_contacts(db, site, contacts)`：增加图片引用核对（存在、`site_id` 一致、`kind` 一致，错误码 `CONTACT_IMAGE_UNAVAILABLE` 422）；`site is None` 时任何非空 `*_qr` 都拒绝。
   - `contact_view` 白名单返回 `display_name, email, whatsapp, whatsapp_link, instagram, whatsapp_qr_url, instagram_qr_url`，二维码地址形如 `/api/portal/v1/sales-contact/qr/whatsapp?v=<版本>`，无图且无可点地址时为 null。
5. `backend/app/portal/site_service.py`：`update_settings` 改为 `validate_contacts(db, site, body.policy.sales_contacts)`（站点可能为 None）。
6. 路由
   - `admin_router.py`：`AdminRoute` 把允许的请求类型提成类属性（默认 `application/json`）；新建 `AdminUploadRoute(AdminRoute)` 只接受 `multipart/form-data`，用它的独立 `APIRouter` 只挂 `POST /settings/contact-images`（同步 `def`，与本文件其他端点一致；`UploadFile` + `Form(kind: Literal["whatsapp","instagram"])`，把 `file.file` 传给 `upload(db, actor, kind, file.file)` 做有界读取），在 `admin_router.py` 内 `include_router` 并核对路由类被保留。`GET /settings/contact-images/{public_id}` 留在原 router，返回 `Response(media_type="image/png")`。身份依赖照 `/settings` 用 `_require_portal_employee`，权限在 service 里校验。
   - `router.py`：`GET /sales-contact/qr/{kind}`，`kind: Literal["whatsapp", "instagram"]`、`v: str = Query(..., min_length=1, max_length=64)`，依赖照 `/sales-contact`；响应头 `Cache-Control: private, no-store`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'`（照 `catalog_image`）。
7. `deploy/storage_upload_routes.py`：`LIMITS` 加 `(r'/api/portal/admin/v1/settings/contact-images', 6)`，并同步 `deploy/tests/test_storage_routing.py` 的断言。线上生效要另走 `deploy.bat --storage-routing-only`（部署动作，不在本任务内执行，交付说明里写明）。

## 主站后台前端（`frontend/`）

8. `src/api/portal.js`：`uploadContactImage(kind, file)`（FormData，`portalAdminClient`）、`contactImageBlob(id)`（`responseType: 'blob'`）。不自建 axios。
9. `src/views/portal/sitePolicy.mjs`：导出 `normalizeWhatsappInput(number, link)`、`normalizeInstagramInput(raw)`（`new URL` + `URLSearchParams`，与后端同规则）；`sitePolicyPayload` 内对每张名片再跑一遍完整规范化并带上 4 个新字段；校验文案「请为获准名片至少填写一个联系渠道」「上传了二维码，请同时填写对应的号码、链接或账号」。
10. 名片区块拆成 `src/views/portal/SalesContactEditor.vue`（照原型「后台编辑表单」）：三列首行、两条渠道行、每渠道一行反馈、64px 二维码小方块四种状态（空 / 自动生成预览 / 已上传 / 上传中）。自动生成预览用已装的 `qrcode` npm 包按同一条地址生成；已上传预览用 blob URL，换图或卸载时 `URL.revokeObjectURL`。失焦只在规范化结果与当前值不同时回写。接收 `:disabled="locked"`，冻结时禁止点击、键盘、拖拽上传；`current.configured === false` 时小方块不可用并提示先保存站点。上传前判 `file.size ≤ 5MB`。颜色只用 `tokens.css` 现有变量（`--color-primary*`、`--border-color`、`--text-*`、`--color-success-text`、`--color-danger-text`、`--card-bg` 等；白色表面用 `--card-bg`，仓库里没有 `--bg-white`）；按钮用 `GlassButton`。输入框 `aria-label`：`WhatsApp 号码 N`、`WhatsApp 链接 N`、`Instagram N`。
11. `src/views/portal/PortalSettings.vue`：用新组件替换原名片模板；新增名片默认对象补 4 个新字段；`save()` 成功后用 `result.policy.sales_contacts` 回刷 `form.sales_contacts`。

## 客户门户前端（`frontend-portal/`）

12. `src/components/SalesContact.vue`：照原型「客户联系弹窗」改为渠道列表 + 二维码区（design.md §6 全部要求：可访问名称、Show/Hide 文案、`referrerpolicy`、地址前缀校验、`@error` 去卡、320px 不横向滚动、`@starting-style` 打开动效、关闭立即）。保留现有加载/错误/空态、刷新、Esc 关闭回焦、切账号清空等行为。
13. `src/styles/tokens.css`：新增 `--portal-qr-plate: #ffffff`；其余颜色只用现有 `--portal-*` 令牌。

## 文档

14. `docs/requirements/2026-09-30-customer-order-portal/03-api-contract.md` 第 437 行附近：把「不接受任意链接」改为白名单规则，补新字段与 3 个图片接口。
15. `docs/api-reference.md`（portal 段）、`docs/database.md`（新表）、`docs/module-notes.md`（门户名片：号码/链接分工、二维码来源规则、存库原因、上传两段式）。

## 测试（同类一起改）

后端（本地必跑，SQLite，不能有 `backend/.env`）：`cd backend && pytest --confcutdir=tests/portal tests/portal`
- `tests/portal/test_sales_contact.py`：
  - 规范化：`wa.me/8613800000000` → 号码；`api.whatsapp.com/send?phone=8613800000000&text=Hi&type=phone_number&app_absent=0` → `https://wa.me/8613800000000?text=Hi`；`wa.me/message/AbC123xyz?src=qr` → `https://wa.me/message/AbC123xyz`（大小写不变）；`instagram.com/Shirley.X?igsh=…` → `shirley.x`；`instagram.com/_u/abc` → `abc`；`text=10% off` 不抛异常。 `api.whatsapp.com/SEND?phone=…`、`instagram.com/_U/abc` 也接受。字段传数字或布尔仍 422（strict 不被 before 校验器绕过）。
  - 拒绝：`https://evil.example/wa.me/…`、`https://wa.me.evil.com/message/…`、`https://user@wa.me/…`、`https://wa.me:8443/…`、`javascript:`、`instagram.com/p/xxx`、`instagram.com/share/…`、`instagram.com/abc/p/123`、`api.whatsapp.com/send/foo?phone=…`、`.abc`、`abc.`、`a..b`、预填消息 101 字、整条链接超 300 字符、号码冲突、只有二维码没有渠道。
  - 只有 `whatsapp_link` 的名片可获准；`contact_view` 键集合等于白名单；改名片不改 `policy_version`；**直接写入不含 4 个新键的旧 policy JSON**：`read_settings`、保存、`contact_view`、`GET /sales-contact` 都不报错，新字段为空，原有字段值不变；含号码的旧名片 `whatsapp_qr_url` 为 `…/qr/whatsapp?v=g-…` 且该地址返回 200 PNG，只有邮箱的旧名片两项 `*_qr_url` 均为 null。
  - 模块导入即建模：断言 `SalesContact` 构建成功（防 look-around 回归）。
- `tests/portal/test_contact_images.py`（新）：用 `qrcode` 生成 PNG、JPEG、带 EXIF 旋转的图上传成功且输出 PNG 最长边 ≤640、无 EXIF；纯文本伪装 `.png` → `IMAGE_INVALID`；5MB+1 → `IMAGE_TOO_LARGE`；超像素/解压炸弹 → `IMAGE_INVALID`；无 `portal_site:admin` → 403；站点未初始化 → 503 且保存带 `*_qr` 的名片被拒；图片处理期间 `assert not db.in_transaction()`（照 `test_product_images.py:94`）；`ContactImage` 更新/删除被守卫拒绝。
  - 客户接口：上传图版本 → 200 PNG；无上传有链接 → 200 自动生成 PNG 且 `v=g-…`；非当前负责人、取消批准、旧 `v`、改链接后的旧 `g-` 版本 → 404；响应头含 `private, no-store`、`nosniff`、CSP。
- 管理端请求类型：`POST /settings/contact-images` 用 JSON → 415；`PATCH /settings` 及任选两个其他管理端写接口用 multipart → 仍 415。
- `tests/portal/test_models.py:14` 表数 27 → 28；新迁移测试 `tests/portal/test_contact_images_migration.py`（照 `test_customer_settings_migration.py`：建表、表注释、downgrade 拒绝）。

隔离 MySQL（阶段验证，有隔离库时跑）：
- `tests/portal_mysql/mysql_schema.py` 迁移文件元组加入新迁移；`test_mysql_contact.py`、`test_mysql_contact_browser.py` 补新字段往返与 MEDIUMBLOB 存取。

前端：
- `node --test frontend/tests/portalSitePolicy.test.mjs`：两个规范化函数（同上用例）+ payload 新字段 + 未失焦直接保存也被规范化。
- `frontend/tests/portalSettingsKeyboard.browser.mjs`：WhatsApp 输入框改用 `WhatsApp 号码 1`；第 42 行期望请求体补 4 个新字段（该断言目前已缺 `auto_fees`、`method_label`、`surcharge_percent`，一并对齐）；保留「Tab 经过不算修改」断言。
- `frontend/tests/portalLiveContacts.browser.mjs`：同上改定位与期望值；补粘贴 `wa.me/<号码>` 自动挪号码、号码框粘链接自动挪到空的链接框；链接框已有内容时号码框粘链接不清空输入、原位提示；零修改失焦不出整理提示。
- `frontend-portal/tests/contact.browser.mjs`：链接名改为 `Chat with April on WhatsApp`、`Email April`、`Follow April on Instagram`；断言 Chat 优先用 `whatsapp_link`；二维码在 1440 可见，390/320 收起、展开后可见且按钮文案切换；二维码请求 404 时卡片消失无裂图；320 无横向滚动；**服务端返回不含 `*_qr_url` 等新键的旧响应体**时不报错、不显示扫码区，号码与邮箱照常显示。
- `frontend-portal/tests/designAudit.browser.mjs`、`account-switch.browser.mjs`（contact 模式）：mock 加新字段；切换账号后旧账号二维码 `<img>` 不残留。

## 验收标准

1. 后台粘贴 Shirley 的 wa.me 链接（带 `?src=` 等参数）、`@账号` 或带追踪参数的 IG 主页链接，失焦后变成规范写法并显示「客户点击打开 …」；只经过输入框不改值时，「已核对」勾选不会被取消。
2. 没上传二维码时，小方块显示按链接自动生成的预览；上传截图后显示缩略图，可移除；传非图片、超 5MB 当场给出中文原因，站点不受影响；站点未初始化时不能上传。
3. 保存后，该业务员负责的客户在门户弹窗看到 WhatsApp / Email / Instagram 三行，点击打开正确地址；桌面看得到二维码（上传图优先，否则自动生成），手机宽度默认收起、展开可见；其他业务员的客户直接访问图片地址 404。
4. 已有名片（无新字段）读写不报错，号码、邮箱等原有信息照常显示；填了号码的老名片在电脑端新增一张按号码生成的 WhatsApp 二维码，只有邮箱的不显示扫码区。
5. 上述本地必跑测试全部通过，另跑 `pytest deploy/tests/test_storage_routing.py`；`frontend` 与 `frontend-portal` 构建通过；浏览器测试通过并留 1440/390/320 截图；`python scripts/check_conventions.py` 无新增红项。隔离 MySQL 用例在有隔离库时跑，没跑要在交付说明里写明。
