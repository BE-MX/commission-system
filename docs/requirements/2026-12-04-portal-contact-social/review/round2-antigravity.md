# 第 2 轮评审报告：门户业务员名片社交渠道方案（v2）

- **评审对象**：
  - [design.md](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/design.md)（v2）
  - [codex-task.md](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/codex-task.md)（v2）
  - [prototype/index.html](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/prototype/index.html)
  - [review/round1-response.md](file:///C:/Users/windb/orca/workspaces/commission-system/portal-card-social/docs/requirements/2026-12-04-portal-contact-social/review/round1-response.md)
- **总结论**：**仍需小改后再交 Codex（改完可直接派单，无需第 3 轮评审）**。第 1 轮全部 P0 阻断项和绝大多数 P1/P2 项均已对照源码改到位；本轮无 P0，仅发现 **1 处新引入的 P1 口径冲突**与 **3 处 P2 细节缺陷**，5 分钟补齐即可避免 Codex 在验收断言或样式/部署上返工。

---

## 一、第 1 轮改动核实结果（对照源码）

以下均已对照仓库真实源码与运行环境逐项核实，**已真正改到位**：

- **OpenCV 整体移除 + 自动生成拍板**：`decoded_text`、`QR_NOT_FOUND`、`QR_KIND_MISMATCH`、`CONTACT_QR_MISMATCH` 已从方案、任务书、原型三处彻底删除；`frontend/package.json:63` 实测已装 `"qrcode": "^1.5.4"`，后台前端预览无需新增依赖。
- **`AdminUploadRoute(AdminRoute)` 隔离**：已用当前环境 FastAPI 实测验证，`APIRouter.include_router` 会完整保留子路由的 `AdminUploadRoute` 路由类，且不影响其余管理端写接口的 JSON 限制。
- **Pydantic 正则前瞻/后顾禁用**：已写入 `design.md §2`、`codex-task.md`「不许做」与模块导入建模测试。
- **全局锁 `AuthorityBarrier` 两段式释放**：上传与客户读取（含自动生成）均已改为无锁处理，并要求照 `test_product_images.py:94` 断言 `not db.in_transaction()`。
- **响应头与安全属性**：已统一改为 `Cache-Control: private, no-store`、`nosniff`、`CSP: default-src 'none'`（对齐 `PortalRoute` 和生产 Nginx）；客户端 `<img>` 已加 `referrerpolicy="no-referrer"`、地址前缀校验与 `@error` 兜底。
- **遗漏同类文件补齐**：`site_service.py`、`test_models.py`（27→28）、`mysql_schema.py`、迁移测试（照 `test_customer_settings_migration.py`、`downgrade()` 照 `204_portal_delivery_profile.py` 拒绝）、`immutability.py`、`account-switch.browser.mjs`、`--confcutdir=tests/portal`、`deploy/storage_upload_routes.py` 均已核实到位。
- **两条不采纳/部分采纳理由评估**：
  1. **P3-2 多业务员折叠（不采纳）——理由成立**。改版后单卡高度已压到约 420px（三列首行 + 紧凑单行渠道 + 64px 小方块），不折叠反而省一次点击，当前规模下完全合理。
  2. **P2-2.5 弹窗头部四层文案（部分采纳）——理由成立**。号码已改为原样 E.164，保留既有产品文案不扩需求边界、只压紧间距，处理得当。

---

## 二、仍未解决或本轮新引入的问题（按严重程度）

### P1 · 高风险（任务书口径自相矛盾，Codex 实现会直接撞车）

#### P1-1. 「无图有链接时自动生成二维码」与「已有名片读写/展示与上线前一致」直接矛盾
- **位置**：`design.md` §3（第 43 行）vs §7（第 94 行）；`codex-task.md` 第 62 行、第 76 行、第 84 行（验收标准 4）。
- **问题**：
  - 亮哥拍板的新规则是：没有上传二维码、但渠道有可点地址时，服务端按该地址自动生成二维码。
  - 线上已有的旧名片（`policy_json` 只有 `user_id / display_name / email / whatsapp / approved`，不含 4 个新键）只要填了 `whatsapp` 号码（如 `+8613800000000`），就具备可点地址 `https://wa.me/8613800000000`。
  - 因此按新规则，这种旧名片经 `contact_view` / `GET /sales-contact` 返回时，**`whatsapp_qr_url` 必然是非空的 `/api/portal/v1/sales-contact/qr/whatsapp?v=g-...`**，桌面端联系弹窗也会**比上线前多出一张自动生成的 WhatsApp 二维码**（仅含 `email`、无 `whatsapp` 的旧名片才不显示二维码）。
  - 但 `codex-task.md` 第 62 行写「直接写入不含 4 个新键的旧 policy JSON，`read_settings`、`contact_view`、`GET /sales-contact` 结果与现在一致」、第 84 行写「已有名片（无新字段）读写、展示与上线前一致」。Codex 按字面实现时会在“给含号码旧名片自动生成 QR”与“旧名片输出/展示与现在完全一致”之间直接冲突。
- **建议改法**：把 `design.md` §7 和 `codex-task.md` 第 62 / 76 / 84 行改准确：
  - 旧 `policy_json` 缺 4 个新键时读取、校验、保存均不报错，新字段按 `null` 处理；
  - 含 `whatsapp` 号码的旧名片自动返回 `whatsapp_qr_url = /api/portal/v1/sales-contact/qr/whatsapp?v=g-...`（桌面端新增自动生成的 WhatsApp 二维码）；仅含 `email` 的旧名片两项 `*_qr_url` 均为 `null`，无扫码区；
  - `contact.browser.mjs` 单独测试「服务端未返回 `*_qr_url` 字段的旧响应体」时前端不报错、不显示扫码区。

---

### P2 · 中等问题（原型新 Bug、不存在的 CSS 变量、部署测试遗漏）

#### P2-1. 原型使用了 `frontend/src/styles/tokens.css` 里不存在的变量 `--bg-white`
- **位置**：`prototype/index.html:17, 60, 77, 85, 95`；对照 `frontend/src/styles/tokens.css:47, 244`。
- **核实**：`round1-response.md` 称「后台段用 `tokens.css` 现有变量名」，但实际核查 `frontend/src/styles/tokens.css`，**不存在 `--bg-white`**（白色表面令牌叫 `--card-bg: #ffffff` / `--button-surface: #ffffff`）。Codex 若照原型写 `var(--bg-white)`，输入框、二维码小方块和加载遮罩背景会退化为透明。
- **建议改法**：将原型与 `codex-task.md` §10 中的 `--bg-white` 改为 `--card-bg`。

#### P2-2. 原型新增的「号码框粘链接」与「无变化失焦提示」有两处交互 Bug，且 URL 路径校验略宽
- **位置**：`prototype/index.html:288, 303, 328, 330-332`。
- **问题**：
  1. **静默丢输入并弹虚假提示（第 328 行）**：当链接框**已有内容**（如原型默认已填 `wa.me/message/...`）时，用户在号码框粘贴一条链接，`if (!linkIn.value.trim())` 为假导致链接框未更新，但下一句 `setIfChanged(numIn, '')` 直接把号码框清空，随后仍显示绿字「已把链接移到链接框。」。
  2. **无修改失焦仍弹整理提示（第 330–332 行）**：当号码框已是 `+8613800000000`、链接框已是规范化后的 `https://wa.me/8613800000000?text=Hi`，用户只聚焦并 Tab 离开（零修改），第 332 行仍无条件写入 `state.notice.whatsapp = '已识别号码，保留了预填消息。'`。
  3. **路径边界偏松（第 288 / 303 行）**：`api.whatsapp.com` 只判了 `parts[0] === 'send'`，会放行 `api.whatsapp.com/send/foo/bar?phone=...` 且拒掉大写 `/SEND`；Instagram 判了 `parts[0] === '_u'`（区分大小写），且未拒绝 `instagram.com/<handle>/p/123` 这类多段子路径。
- **建议改法**：
  - 号码框粘入链接且链接框非空时，**不要清空号码框**，改为原位报错提示「链接框已有内容，请直接在链接框修改」（若粘入的是无 `text` 的 `wa.me/<号码>` 则直接提取为号码留在号码框）；
  - 仅在 `setIfChanged` 实际改动了至少一个字段时才展示绿字整理提示；
  - 明确后端/前端路径严格校验：`api.whatsapp.com` 须 `len(parts) == 1 and parts[0].lower() == "send"`；Instagram 须 `len(parts) == 1` 或 `len(parts) == 2 and parts[0].lower() == "_u"`。

#### P2-3. `deploy/storage_upload_routes.py` 改动漏了测试命令与上线生效前提
- **位置**：`design.md` §3（第 57 行）；`codex-task.md` §7（第 37 行）与验收标准 §5；对照 `deploy/publish.py:627-631`、`deploy/README.md:128`。
- **核实**：
  - `codex-task.md` §7 要求修改 `deploy/storage_upload_routes.py` 和 `deploy/tests/test_storage_routing.py`，但**验收标准 §5 漏列了运行 `pytest deploy/tests/test_storage_routing.py`**。
  - 更重要的是：`deploy/storage_upload_routes.py` **不会随常规应用发布自动刷新线上 Nginx**，必须通过独立命令 `deploy.bat --storage-routing-only <probes.json>` 下发；否则线上 >1MB 的高分屏截图仍会被 Nginx 默认 1MB 拦成 413。
- **建议改法**：验收标准 §5 补跑 `pytest deploy/tests/test_storage_routing.py`；在 `design.md` §7 写明发布前提（上线后若需支持 >1MB 原图上传，须同步执行 `--storage-routing-only`）。

#### P2-4. 后端 3 处实现细节建议在任务书里一句话补死，防止 Codex 猜测
- **位置**：`codex-task.md` §1、§3、§6。
- **细节**：
  1. `GET /sales-contact/qr/{kind}`（`router.py`）：明确路径参数 `kind: Literal["whatsapp", "instagram"]`、必填查询参数 `v: str = Query(..., min_length=1, max_length=64)`；在 `customer_qr` 第二段无锁查 `ContactImage.content` 后显式 `db.commit()` 收尾读事务，行缺失时抛 404 `IMAGE_UNAVAILABLE`。
  2. `POST /settings/contact-images`（`admin_router.py`）：与该文件其他同步 `def` 端点保持一致，将 `file.file` 传给 `upload(db, actor, kind, file.file)` 做有界读取。
  3. `SalesContact` 的 `mode="before"` 规范化校验器：必须先判 `isinstance(v, str)` 再做规范化，保留原字段 `strict=True` 对 `int`/`bool` 等非字符串类型的拒绝行为。

---

## 三、结论

- **结论**：**仍需小改后再交 Codex**（把上面 1 条 P1 + 4 条 P2 直接补进 `design.md`、`codex-task.md` 和 `prototype/index.html`，改完即可直接交 Codex，不需要再开第 3 轮评审）。
