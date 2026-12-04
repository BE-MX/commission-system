# 业务员名片加 Instagram / WhatsApp 链接与二维码：方案

> v2.1 · 2026-12-04 · 状态：第 2 轮评审已处理，可直接交 Codex
> 原型：[prototype/index.html](prototype/index.html) · 实现任务书：[codex-task.md](codex-task.md) · 评审与处理：[review/](review/)
> 起因：业务员 Shirley 要在下单网站展示 WhatsApp 和 Instagram；她给的 WhatsApp 是 wa.me 链接，不是手机号。
> 已拍板（亮哥 2026-12-04）：只填链接、没传二维码时，电脑端按链接自动生成二维码。

## 1. 结论

1. **名片仍存在站点政策 `policy_json.sales_contacts` 里，只加 4 个可选字段**：`whatsapp_link`、`instagram`、`whatsapp_qr`、`instagram_qr`。老名片缺这些字段时按空值读取，不做数据迁移。
2. **WhatsApp 号码负责展示，链接负责点击**：两个都填时点击用链接；只填号码就打开 `wa.me/<号码>`。粘进来的 `wa.me/<号码>` 其实就是号码，自动挪进号码框；号码框里粘了链接，自动挪进链接框。
3. **Instagram 只存账号，不存网址**；客户端统一拼 `https://www.instagram.com/<账号>/`。
4. **链接只收白名单格式**，用标准库解析网址（不手写长正则）。WhatsApp 短码原样保留大小写，追踪参数一律丢掉。
5. **二维码：有上传图用上传图，没上传但有链接时自动按链接生成**。上传图只做安全重编码（Pillow），不识别图里的内容，由管理员看缩略图人工确认。上传图存在数据库新表里。
6. **客户弹窗改成渠道列表**：WhatsApp / Email / Instagram 三行，整行可点；有二维码时桌面端在下方并排显示，≤560px 默认收起成「Show QR codes / Hide QR codes」。

## 2. 字段与规范化

`SalesContact`（`backend/app/portal/schemas.py`）新增：

| 字段 | 保存形式 | 客户端用途 |
|---|---|---|
| `whatsapp`（已有） | `+国家码号码` | 展示文本；无链接时拼 `wa.me/<号码>` |
| `whatsapp_link` | 规范化 https 链接或空 | 点击「Chat」打开 |
| `instagram` | 小写账号，不带 @ | 展示 `@账号`；点击打开主页 |
| `whatsapp_qr` / `instagram_qr` | 上传图片记录的 `public_id` 或空 | 有值用上传图，空且有链接时自动生成 |

**校验写法约束**：Pydantic 的 `pattern=` 只放不含前瞻/后顾的简单正则（`pydantic-core` 不支持 look-around，`card/schemas.py` 有 2026-08-02 生产 502 先例）；其余规则写在 `field_validator` / `model_validator` 里。

**网址解析**（后端 `urllib.parse.urlsplit` + `parse_qsl`，后台前端 `new URL` + `URLSearchParams`，两边同一套规则）：

- 没写协议时补 `https://`；协议只能是 http/https；不能带用户名密码、端口、反斜杠、控制字符；主机名必须**精确**等于白名单之一。
- WhatsApp 主机：`wa.me`、`www.wa.me`、`api.whatsapp.com`。
  - `wa.me/message/<码>`、`wa.me/qr/<码>`（码为 6–32 位字母数字，**保留原大小写**）→ `https://wa.me/message|qr/<码>`，丢弃全部查询参数（`src` 等）。
  - `wa.me/<号码>`（路径只能一段）或 `api.whatsapp.com/send?phone=<号码>`（路径只能是一段 `send`，不分大小写）：只取 `text` 参数，丢弃 `type`、`app_absent` 等；没有 `text` → 只存号码、链接置空；有 `text` → 链接存 `https://wa.me/<号码>?text=<编码后>`，号码框为空时同时填号码，不一致则报错。
  - 预填消息 ≤100 字、不含控制字符；规范化后整条链接 ≤300 字符（自动生成二维码要在 148px 内能扫，链接越长码越密）。
- Instagram 主机：`instagram.com`、`www.`、`m.`、`instagr.am`。路径只能是一段 `<账号>`，或两段 `_u/<账号>`（`_u` 不分大小写）；`<账号>/p/123` 这类多段路径一律拒绝。账号规则：`^[a-z0-9._]{1,30}$`，不能以点开头或结尾、不能有连续两个点；排除 `p reel reels stories explore accounts share direct tv channel about legal privacy terms directory nametag _n`。
- 获准名片至少要有一个渠道：`email / whatsapp / whatsapp_link / instagram` 任一（只有 wa.me 链接的 Shirley 也能获准）。
- 有上传二维码就必须有对应渠道（号码/链接/账号），保证手机上也能一键打开；后台在原位实时提示，服务端保存时兜底拒绝。

## 3. 二维码

**来源规则**：上传图优先；没上传、但渠道有可点地址时，服务端按该地址现场生成。只填了号码的名片也算有可点地址（`wa.me/<号码>`），包括上线前已有的老名片——客户在电脑上扫码加业务员，号码和链接效果相同，不区别对待（`qrcode[pil]` 已在依赖里，纠错等级 M、四格静区、PNG）；两者都没有就不显示。生成内容就是客户点击打开的那条地址，天然一致。

**上传图为什么放数据库**：门户客户接口在云端实例读取，本地文件要走跨机同步登记；素材库要额外的 `asset:admin`，还会把个人二维码混进产品素材；放进 `policy_json` 会让报价、下单等高频路径每次多解析一大段。重编码后的二维码约 10–60KB，项目里已有 MEDIUMBLOB 存小文件的先例（`cross_border`、`alibaba_feed`）。

新表 `ark_order_portal_contact_images`：`id`、`public_id`、`site_id`、`kind`(whatsapp/instagram)、`content`(PNG，deferred)、`sha256`、`byte_size`、`width`、`height`、`uploaded_by`、`created_at`。记录只增不改不删：加入 `immutability.install_guards()` 的守卫；换图就是新记录、名片改引用；没被引用的旧图留作审计，不做清理任务（只有站点管理员能上传，量极小）。

**上传处理**（`contact_image_service.py`，参照 `image_service.admin_preview` 的两段式，**图片处理不在全局锁事务里做**）：

1. 第一段：`admin.begin(..., "portal_site:admin")` + `site_for_admin` 鉴权，`db.commit()` 释放锁。
2. 无锁：从上传流有界读取最多 5MB+1 字节，超出即 413 `IMAGE_TOO_LARGE`；Pillow 打开前设好像素上限，先读尺寸判断 ≤1600 万像素，再 `exif_transpose` → 缩到最长边 ≤640 → 透明底铺白 → `optimize=True` 存 PNG（去掉 EXIF/定位等附带信息）。真实格式只认 JPEG/PNG/WEBP（不信扩展名）。`UnidentifiedImageError`、`Image.DecompressionBombError`、`OSError`、`ValueError` 一律 422 `IMAGE_INVALID`「请上传 PNG / JPG / WEBP 截图」。
3. 第二段：再次 `admin.begin` + `site_for_admin` 复核，短事务入库并写审计 `AuditEvent(object_type="site_contact_image", action="contact_image_uploaded", safe_diff_json={"kind", "byte_size", "width", "height", "sha256"})`，提交。

**客户读取**同样两段：鉴权（会锁）→ 取当前引用或要生成的地址 → 提交释放锁 → 读出图片字节或现场生成 PNG。

**网关上限**：主站入口按接口单独登记请求体上限，新接口要在 `deploy/storage_upload_routes.py` 的 `LIMITS` 里加一行（业务 5MB，网关 6MB），否则走默认 `/api/` 位置会被 nginx 默认 1MB 挡下。后台上传前也先判 `file.size ≤ 5MB` 给出提示。

## 4. 接口

| 接口 | 权限 | 说明 |
|---|---|---|
| `POST /api/portal/admin/v1/settings/contact-images`（multipart：`kind`、`file`） | `portal_site:admin` | 返回 `{id, kind, width, height, byte_size}`；只建记录不改站点。**只有这一个管理端接口收 multipart**：单独的 `AdminUploadRoute(AdminRoute)` 只接受 `multipart/form-data`，其他管理端写接口仍只收 JSON（补测试证明）。端点与本文件其他端点一样写成同步 `def`，把 `file.file` 交给 service 有界读取 |
| `GET /api/portal/admin/v1/settings/contact-images/{id}` | 同上 | `image/png` 预览；前端用 axios 取 blob（浏览器 `<img src>` 不带员工令牌） |
| `PATCH /api/portal/admin/v1/settings`（已有） | 同上 | `validate_contacts(db, site, contacts)` 额外核对：图片存在、同站点、同类型；站点还没初始化（`site is None`）时拒绝任何 `*_qr` |
| `GET /api/portal/v1/sales-contact`（已有） | 客户会话 | 新增 `whatsapp_link`、`instagram`、`whatsapp_qr_url`、`instagram_qr_url`；`/session` 里的 `sales_contact` 同源，自动一致 |
| `GET /api/portal/v1/sales-contact/qr/{kind}?v=<版本>`（`kind` 限 whatsapp/instagram，`v` 必填、1–64 字符） | 客户会话 | 只给**当前负责人、已获准名片**的当前二维码；`v` 为上传图 `public_id`，或自动生成时 `g-` + 链接 sha256 前 16 位；不匹配即 404，换负责人、取消批准、换图、改链接后旧地址立刻失效。响应头与商品图一致：`Cache-Control: private, no-store`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'`（`PortalRoute` 和生产 nginx 本来也会强制 no-store） |

名片变化不改 `policy_version`（现有 `exclude={"sales_contacts"}` 已覆盖新字段），客户的有效报价不受影响。

## 5. 后台表单

见原型「后台编辑表单」。每张名片：

- 第一行三列：方舟员工 / 对外称呼（英文）/ 对外邮箱。
- WhatsApp 一行：号码、链接（标签写明「两个都填时客户点链接」）、右侧 64px 二维码小方块。Instagram 一行：账号或主页链接、二维码小方块。窄屏时输入框单列、小方块在右侧。
- 每个渠道下只有一行反馈：平时显示「客户点击打开 …」；有整理动作时前面加一句绿字（「这条链接就是号码，已移到号码框」「已整理为账号，去掉了链接和追踪参数」）；出错时整行换成红字说明。只在值真的变了时回写输入框，避免误把「已核对」勾选框清掉（`portalSettingsKeyboard` 测试要求只经过输入框不算修改）。
- 二维码小方块四种状态：空（虚线 ＋二维码）、自动生成（半透明预览 + 「自动 · 点击换图」，让管理员知道客户在电脑上会看到什么）、已上传（缩略图 + 「移除上传」）、上传中。站点还没初始化时小方块不可点，提示先保存站点。
- 保存前 `sitePolicyPayload` 再跑一遍完整规范化（不依赖失焦）；保存成功后用服务端返回的 `policy.sales_contacts` 回刷表单。保存中、状态不确定时整块不可编辑、不可上传。

## 6. 客户弹窗

见原型「客户联系弹窗」，可切「全部渠道 / WA 只有链接 / 老名片（只有号码）/ 二维码加载失败 / 未获准」和桌面 / 390 / 320。

- 名字 + 一句服务说明，下面是渠道列表，顺序 WhatsApp → Email → Instagram；WhatsApp 是实心「Chat」，其余描边「Email」「Follow」。整行是链接，可访问名称分别为 `Chat with <名字> on WhatsApp`、`Email <名字>`、`Follow <名字> on Instagram`。
- WhatsApp 副标题：有号码显示号码（原样 E.164，与现状一致）；只有链接显示 `Message <名字> directly`。
- 二维码：白色底板（新增令牌 `--portal-qr-plate`）148px，说明「Scan to chat / Scan to follow」；≤560px 收起，按钮文案随状态在 Show / Hide 间切换；`<img>` 带 `referrerpolicy="no-referrer"`，只接受 `/api/portal/v1/sales-contact/qr/` 开头的地址；加载失败就去掉那张卡，一张不剩就去掉整个扫码区，不留裂图。
- 320px 不横向滚动：渠道行不用负外边距，图标和按钮在 ≤340px 缩小，长邮箱折行。
- 保持原生 `<dialog showModal>`：打开用 `@starting-style` 200ms 淡入 + 0.96→1 缩放，关闭不做动画、立即关闭（不延迟 `close()`，避免和切换账号、Esc 清理抢时序）；收起区 220ms；按压 0.97–0.985；悬停只在鼠标设备生效；`prefers-reduced-motion` 去掉位移缩放。
- 门户目前没有深色主题，本次不新增；二维码底板固定白色，将来加深色也能扫。

## 7. 兼容与迁移

- 已有名片：policy JSON 不含 4 个新字段时，读取、校验、保存都不报错，新字段按空处理；号码、邮箱等原有信息照常显示。**填了 WhatsApp 号码的老名片，电脑端会新增一张按号码生成的二维码**（`whatsapp_qr_url` 非空）；只有邮箱的老名片不显示扫码区。用自动化测试直接写入旧格式 JSON 验证全链路。
- 数据库：只新增一张表，迁移随部署入口执行；`downgrade()` 按门户惯例拒绝回滚（保留已上传图片），与 `204_portal_delivery_profile` 一致。
- 门户前后端随 `deploy.bat` 一起发布；旧前端只读 `email/whatsapp`，不会坏；新前端遇到不含 `*_qr_url` 的旧响应也不报错、不显示扫码区。
- **上传上限要单独下发**：`deploy/storage_upload_routes.py` 不随常规发布刷新线上 nginx，要另走 `deploy.bat --storage-routing-only <probes.json>`（先 `--prepare-only`，见 `deploy/README.md`），属于部署动作，须亮哥授权。没下发前，超过 1MB 的截图会被网关挡下，其余功能（含自动生成二维码）不受影响。

## 8. 范围之外

- **名片管家**（`app/card/`，展会纸质名片二维码落地页）是另一套业务员资料，不读门户名片；它已有 `links_json` 可放任意链接，Instagram 现在就能填，不在本次范围。
- 门户里展示名片的只有页脚联系弹窗；`/session` 的 `sales_contact` 前端未使用，但同源自动带上新字段。
