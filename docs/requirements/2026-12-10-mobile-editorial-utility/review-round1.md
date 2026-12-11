# 只读评审报告：`claude/mobile-editorial-utility` (`3e8ec816`)

- **评审对象**：分支 `claude/mobile-editorial-utility`（commit `3e8ec816`），目录 `docs/requirements/2026-12-10-mobile-editorial-utility/`（`design.md`、`prototype/index.html`、`screenshots/`）
- **对照来源**：`ark-mobile-ui-xiaoyuzhou`（`SKILL.md`、`references/token-and-motion-spec.md`）与仓库现状代码（含未合入 `main` 的 `codex/qr-scanner-warning-contrast` 分支 `05041db8`）
- **验证方式**：仓库源码核对 + Python WCAG 2.1（含 Alpha 合成）实算 + Playwright（Chrome/Edge, 375px / 360px, light / dark / hc / `prefers-reduced-motion: reduce`）实测 + 截图走查

---

## 一、四项核实明细

### 1. 差距表对方舟现状的描述核对

**属实部分**：
- `DESIGN.md` 为唯一 UI 决策来源，frontmatter 登记扫码仓浅/深色反馈条并由 `scripts/check_design.py` + `frontend/tests/sharedUi.test.mjs` 核对；Motion 四档时长（120/160/220/320ms）与「不用 `ease-in`、只动 `transform`/`opacity`、退出快一档」均属实（[DESIGN.md](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/DESIGN.md#L1-L78), [DESIGN.md](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/DESIGN.md#L214-L233)）。
- `tokens.css` 存在 `.qr-app` 与 `.qr-app[data-theme="dark"]`（深色底 `#0c0f14`，卡片 9% 描边 + 两层 4–5% 阴影），`qr-scanner.css` 确实零裸色值（[tokens.css](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/styles/tokens.css#L488-L575)）。
- `codex/qr-scanner-warning-contrast`（`05041db8`）确未合入 `main`，且包含 `#0C645B` / `#874509` / `#A82731`、加深 `--qr-ink-3` 及 `frontend/tests/helpers/qrScannerContrast.mjs`。
- 乐观更新（本地草稿）、5 秒撤销（[useQrScanner.js](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/composables/useQrScanner.js#L172)）、`/m/` 已停用（[CLAUDE.md](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/CLAUDE.md#L116)）、小程序 `#1A1A1A` 顶栏与 `darkmode: false`（[app.json](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/miniprogram/app.json)）属实。

**失实或遗漏部分**：
1. **漏掉 3 个已上线的全屏手机作业页**：`design.md` 1.1 / 4 称「手机网页只有扫码仓一个真正为手机做的作业页」，2.1 移动端入口表完全漏列 [navigation.js](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/config/navigation.js#L993-L1234) 中 3 个 `fullscreen: true` 手机作业页：
   - `/shipping/scan`（[ShippingScan.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/shipping/ShippingScan.vue)，共用手机发货质检，已有悬浮快捷条 [StationQuickNav.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/shipping/components/StationQuickNav.vue)）
   - `/shipping/waybills`（[MobileWaybills.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/shipping/MobileWaybills.vue)，手机录物流单，已有底部固定提交栏）
   - `/factory-inbound/scan`（[FactoryInboundScan.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/factory-inbound/FactoryInboundScan.vue)，工厂到货拍照，已有左滑删除 `InboundDraftRow.vue`）
2. **深色模式盘点遗漏**：2.3 称主站业务页均无深色，实际 [tokens.css](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/styles/tokens.css#L578-L615) 与 [PriceWorkbenchDialog.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/portal/PriceWorkbenchDialog.vue#L225) 的商品价格工作台通过 `@media (prefers-color-scheme: dark)` 支持深色模式；生产看板在 `.db-root` 上也挂了 `:data-theme="theme"`，不只是 `html`。
3. **动效违规盘点不完整且节号写错**：
   - 3.1 写「扫码仓里有 4 处没守住，见第 5 节」，实际应为**第 6 节（6.1）**；
   - 6.1 表漏了 `qrDupRow`（[qr-scanner.css](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/styles/qr-scanner.css#L450-L455)，关键帧里同时改 `background-color` + `translateX`）；
   - 漏记 `qr-scanner.css:438`（`150ms`）、`qr-scanner.css:605`（`260ms`）两处未用 `--motion-*` 的裸时长；
   - 未提及 `.qr-svg-draw` 同时存在于门禁屏 [QrGateOverlay.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/components/QrGateOverlay.vue#L10-L13)。
4. **「数字等宽」现状误差**：3.2 说「订单进度没有等宽」，实际 `.qr-prog-num` 在 [qr-scanner.css](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/styles/qr-scanner.css#L587) **已设 `font-variant-numeric: tabular-nums`**；缺失的是 `.qr-hero-sub`、`.qr-cta`、`.qr-route-arrow`、`.qr-toast` 及弹窗内数字（直接挂到 `.qr-app` 根最彻底）。
5. **窄屏顶栏第 6 个按钮的现网缺陷**：3.2 称「6 个 36px 纯图标」，实际第 6 个「后台」按钮（[QrScannerStation.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/QrScannerStation.vue#L65-L67)）没有图标，窄屏 `.t-lbl { display: none }` 后变成 36×36px 空白方框（收进「更多」顺带修掉该现网 Bug）。

---

### 2. 「不采用」理由与对比度实算核验

#### 2.1 WCAG 2.1 对比度实算（含 Alpha 合成）

| 颜色组合 | `design.md` 声称 | 实算结果 | 结论 |
|---|---:|---:|---|
| 规范浅色警告 `#C77D16` on `#FFFFFF` | 3.29:1 | **3.29:1** | 属实，不达标（<4.5） |
| 规范浅色成功 `#1E8E4E` on `#FFFFFF` | 4.17:1 | **4.17:1** | 属实，不达标（<4.5） |
| 规范浅色危险 `#DC2626` on `#FFFFFF` / `#F2F2F7` | — | **4.83:1 / 4.30:1** | 白底达标，分组底不达标 |
| 规范浅色二级字 `rgba(60,60,67,0.60)` on `#FFFFFF` | 3.44:1 | **3.44:1** | 属实，不达标（<4.5） |
| 规范浅色三级字 `rgba(60,60,67,0.35)` on `#FFFFFF` | 1.92:1 | **1.92:1** | 属实，不达标（<4.5） |
| 规范深色三级字 `rgba(235,235,245,0.38)` on `#232125` | 3.15:1 | **3.15:1** | 属实，不达标（canvas 上 3.21:1） |
| 规范高对比三级字 `rgba(22,21,23,0.60)` on `#EBEBF0` | — | **4.49:1** | 补充：规范高对比分组底亦边缘不达标 |
| 方舟 codex 分支 `#0C645B` / `#874509` / `#A82731` on `#FFFFFF` | 7.28:1（警告） | **7.02 / 7.28 / 7.00:1** | 属实（注：`main` 现为 4.57 / 6.06 / 4.75:1） |
| 主按钮 `#211903` on `#E0A50B` | 7.9:1 | **7.93:1** | 属实 |

#### 2.2 「不采用」10 条理由审查
- **8 条理由完全成立**：品牌蓝、规范浅色状态色、半透明文字、暖炭深色、底部 50px 模式栏、页面 8% 平移、数字子集字体、弹层退出 `ease-in` 曲线。
- **2 条理由存在事实偏差（结论对扫码仓仍成立，但理由需更正）**：
  1. **列表左滑**：扫码仓不采用成立，但「方舟目前也没有需要左滑的手机列表」**失实**——`FactoryInboundScan.vue` 的 `InboundDraftRow.vue` 已在用左滑删除。
  2. **场景矩阵**：说「方舟没有对应的手机页面，等真有了再说」**失实**——已有 3 个主站全屏手机作业页和 11 个小程序页面；合理拒绝理由是「矩阵包含未上线/消费级场景，本轮先聚焦扫码仓，不套用全局默认动效等级」。

#### 2.3 规范中该采用却被遗漏的条目
1. **高危 / 表单编辑 BottomSheet 的 `Non-Draggable`（防误滑关闭）**（`SKILL.md:115, 147`）：扫码仓有「补打作废旧码」「少货提前出库」「确认调库」「清空确认」「批次克数键盘」「手输标签码」等弹层，未在差距表和样稿中区分可拖拽与不可误滑关闭的弹层。
2. **触控热区 `≥44×44px` 门禁**（`SKILL.md:144`）：未列为正式采用项，导致现网多处 `<44px` 控件（`.qr-row-del` 34px、`.qr-wh-select` 36px、`.qr-seg-btn` 36px、清空按钮 28px、`.qr-gate-btn` 38px）及样稿本身均出现漏网。
3. **圆角阶梯（4/8/12–16px）与 1.35 行高**：C 版样稿代码实际已经采用，但 1 / 3.2 节「采用清单」未写明，文档与样稿口径不一致。

---

### 3. 三版样稿（375 宽 / 浅色 / 深色 / 强光）可用性实测

1. **触控热区（`<44×44px`，Playwright 实测）**：
   - **A 版**：`.scan-pill`（93×36）、`.wh-select`（105×36）、`.seg button`×4（86×36）、更多弹层 `.theme-seg button`（167×40）均不达标。
   - **C 版（推荐版）**：`.seg button`×4（**86×36px**，无热区扩展）、更多弹层 `.theme-seg button`×3（**110×40px**）均 `<44px`。（`.scan-pill` 视觉 85×32，靠 `::before { inset: -6px 0 }` 纵向扩到 44px，合格。）
   - **B 版**：主屏全 ≥44px，但更多弹层 `.theme-seg button`×3 为 **110×40px**。
   - **三版共通**：弹层拖拽手柄 `.grab` 高仅 **24px**。
2. **对比度**：
   - **A / C（`ark-light` & `ark-dark`）**：全组合 ≥ 4.5:1（最低 5.05:1）。
   - **B 版暖炭深色（`eu-dark`）**：`.cta:disabled`（`--ink-3` on `--pill` over `#232125`）= **4.12:1（<4.5:1 不达标）**；`.job-cta:disabled` 在半透明 `--float-bg` 上 4.69:1，毛玻璃透出下方亮卡时会跌破 4.5:1。另：`design.md` 5 节遗漏披露 B 版同样改掉了规范的浅色半透明文字、深色三级字透明度（38%→55%）与浅色成功/错误色。
   - **C / B 强光模式（`hc`）**：全组合 > 4.5:1，但 `.prog.done .prog-top`（`#0C645B` on `#f1f1f4`）= **6.23:1**，未达 `design.md` 自称的「正文 ≥7:1」；实心结果条 `.hero-icon`（白图标 on 18% 白叠层）为 **4.64–4.94:1**（满足 3:1 图形与 4.5:1，但低于 7:1）。
3. **溢出与布局/交互缺陷**：
   - 375px 视口下三版均无横向溢出（`scrollWidth === clientWidth`），外层 `.phone` 固定 375px 在 360px 设备有 15px 横向溢出（评审壳问题，非业务代码）。
   - **Undo Toast 与悬浮作业条冲突**：样稿未实现 5 秒移除撤销；现网 `.qr-toast-wrap` 在 `bottom: 18px`，落地后会与 58px 悬浮作业条直接重叠。
   - **非出库模式（入库/调库/盘点）未覆盖且底部留白冗余**：切到 `inb/tr/cnt` 时作业条消失，但 `.stage` 仍固定留 `padding-bottom: 78px`；且未设计入库模式（目标库位 + 8 个快捷打标 SKU 按钮 + 上架 CTA）在窄屏作业条方案下的承载方式。
   - **B 版无障碍缺陷**：左滑按钮写死 `tabindex="-1"` 键盘不可达，且「查码」未绑定事件；C/B 点「清空」直接清空，缺现网 `clearOut` 二次确认。
4. **动效属性与 `prefers-reduced-motion: reduce`**：
   - 常规动效无 `transition: all`、无 layout 属性、无 `infinite`、无 `scale(0)`；除 `.hero` 160ms 颜色过渡（符合 `DESIGN.md` Motion，6.2 节表述应补全）外，其余仅动 `transform` / `opacity`。
   - **`prefers-reduced-motion: reduce` 存在实测 Bug**：Playwright 在 `reduced_motion='reduce'` 下实测关闭 C 版弹层，移除 `.open` 瞬间 `transform` 立即从 `translateY(0)` 跳到 `translateY(473.8px)`（移出视口），`opacity` 淡出在屏幕外空跑，视觉上是**瞬间闪退**而非「只淡入淡出」（[index.html](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/docs/requirements/2026-12-10-mobile-editorial-utility/prototype/index.html#L418-L422)）；此外 `.press:active:not(:disabled)` 仍执行 `scale(.97)` 瞬时跳变。

---

### 4. 实施步骤、工期与漏掉的同类页面核验

1. **第 1 步范围描述失实**：说「只改 `qr-scanner.css`，约半天」，实际必须同时改 [QrScannerStation.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/QrScannerStation.vue)（去掉 `.pulse`、`.qr-svg-draw`、`.qr-seg-badge` 改 `hidden`、行高亮）、[QrGateOverlay.vue](file:///C:/Users/windb/orca/workspaces/commission-system/dovekie/frontend/src/views/qr_inventory/components/QrGateOverlay.vue)（含 `.qr-svg-draw`），以及同步更新 `codex` 分支的 `frontend/tests/helpers/qrScannerContrast.mjs`（该测试严格校验选择器集合一一对应，删改 `@qrRowIn` / `@qrDupRow` / `.qr-collapse` 或新增颜色类会立即红灯）。建议 **0.5–1 天**。
2. **第 2 步（更多弹层 + 44px 顶栏，原估 1 天）**：需补权限指令（`inventory:print` / `inventory:write`）、焦点管理、`Escape` 与 `useQrScanner.js:781` 全局扫码枪键盘监听联动、全页热区 `≥44px`、高危/表单弹层 `Non-Draggable`。建议 **1–1.5 天**。
3. **第 3 步（悬浮作业条，原估 1.5 天）偏乐观**：需先补齐「自由出库 / 入库（含 8 个快打 SKU）/ 调库 / 盘点」4 模式的窄屏方案，解决 Undo Toast 避让、断网/割接提示条叠层、安全区与软键盘顶起问题，并同步更新 `qrScannerContrast.mjs`。建议 **2–2.5 天**。
4. **第 4 步（三级震动，原估 0.5 天）**：需明确现有 5 种提示音（`ok`/`done`/`dup`/`err`/`alarm`）与 3 级震动的映射（含 `QrQtySheet` 和 `QrGateOverlay`），并真机验证安卓浏览器下扫码枪键盘事件触发 `navigator.vibrate` 是否受用户手势激活策略限制。
5. **第 6 步（`audit_frontend_ui.py` 规则）存在误杀风险**：「扫码页禁止 `infinite` 动画」若直接扫 CSS 关键字，会误杀合法加载旋转器 `.qr-spinner`（`qr-scanner.css:703`）和 `FactoryInboundScan` 的 `.sweep` 识别进度条（`scan.css:79`），必须豁免加载/进度类。
6. **总工期建议**：由 4–5 个工作日上调至 **5.5–7 个工作日**。
7. **漏掉的同类页面/组件**：
   - 同模块关联组件：`QrGateOverlay.vue`（`.qr-svg-draw`、38px 退出按钮、震动）、`QrQtySheet.vue`（底部弹层动效、错误震动）、`QrAuxModals.vue`（6 个业务弹层防误关）。
   - 主站同类全屏手机作业页：`/shipping/scan`（`ShippingScan.vue`）、`/shipping/waybills`（`MobileWaybills.vue`）、`/factory-inbound/scan`（`FactoryInboundScan.vue`）——第 6 步往 `DESIGN.md` 写入「手机作业页」规范时，必须明确它们与新规范的关系（存量渐进对齐，不触发全量返工或门禁误报）。

---

## 二、结论：必须改项清单（Must-Fix）

1. **修正 `design.md` 现状与论证中的事实错误**：
   - 2.1 入口表与 1.1 / 4 节补全 3 个全屏手机作业页（`/shipping/scan`、`/shipping/waybills`、`/factory-inbound/scan`），删除「只有扫码仓一个手机作业页」表述；
   - 2.3 补全 `PriceWorkbenchDialog.vue`（`.portal-price-workbench`）深色模式；
   - 3.1 节号「见第 5 节」改为「见第 6 节」，6.1 表补入 `qrDupRow` 关键帧变色、两处裸时长及 `QrGateOverlay.vue` 的 `.qr-svg-draw`；
   - 3.2 更正「订单进度未等宽」（`.qr-prog-num` 已有 `tabular-nums`）与顶栏第 6 按钮现状（无图标的空白框）；
   - 3.3 更正「列表左滑」和「场景矩阵」的拒绝理由（承认 `InboundDraftRow.vue` 已有左滑及其他手机作业页存在）；5 节补全 B 版实际改动的规范项。
2. **修复样稿与落地设计中的硬性可用性缺陷**：
   - **修复 `prefers-reduced-motion: reduce` 弹层关闭闪退**：减少动态时固定 `.sheet { transform: none }` 并用 `opacity` + `visibility`/`pointer-events` 控制显隐，同时关闭 `.press:active` 的 `transform: scale(.97)`；
   - **补齐 `<44×44px` 触控热区**：将「触控热区 ≥44×44px」正式纳入采用项，修复 C 版分段 tab（36px → 44px 或热区扩展）、外观切换分段（40px → 44px）及现网 `.qr-row-del`（34px）、清空按钮（28px）、`.qr-gate-btn`（38px）；
   - **补齐高危 / 表单弹层的 `Non-Draggable` 规则**：明确「手输标签码」「补打换码」「少货提前出库」「确认调库」「清空确认」「批次克数键盘」禁用下拉误关并保留二次确认；
   - **解决悬浮作业条与 Undo Toast / 4 个模式的布局冲突**：落地前补齐 Undo Toast 抬高避让方案，并明确入库（含 8 个快打 SKU）、自由出库、调库、盘点在窄屏作业条方案下的交互结构（非作业条模式去掉多余 `78px` 底部留白）；
   - **如保留强光模式或 B 版对比参考**：将强光 `.prog.done .prog-top` 提至 ≥7:1（如白底或更深青碧色），将 B 版 `eu-dark` 禁用按钮对比度从 4.12:1 提至 ≥4.5:1。
3. **修正第 7 节实施计划与门禁边界**：
   - 第 1 步明确包含 `QrScannerStation.vue`、`QrGateOverlay.vue` 与 `frontend/tests/helpers/qrScannerContrast.mjs` 同步更新；
   - 第 6 步 `audit_frontend_ui.py` 禁止 `infinite` 规则明确豁免加载/进度动画（`.qr-spinner`、`.sweep`），并界定 `DESIGN.md`「手机作业页」对 3 个存量全屏手机页的适用边界；
   - 1–6 步总工期调整为 **5.5–7 个工作日**，并在第 4 步前加真机验证扫码枪键盘事件触发 `navigator.vibrate` 的可行性。

## 三、可选建议（Optional）

1. **第 1 步前先直接在 `.qr-app` 根统一设置 `font-variant-numeric: tabular-nums`**，一次性覆盖结果条副标题、CTA 件数、调库箭头、撤销提示和所有弹层数字，避免逐个选择器遗漏。
2. **增大弹层 `.grab` 拖拽热区**（从 24px 扩至 ≥36px，或允许从弹层标题栏整体下拉关闭），并给 B 版左滑动作按钮在展开态动态恢复 `tabindex="0"`。
3. **补充扫码仓冷启动加载态**：借鉴规范 4.2 的 `>300ms` 骨架屏思路，避免 `bootstrap()` 完成前闪现空状态（可放进后续优化，不阻塞一期）。
4. **明确圆角阶梯（4/8/12–16px）与 1.35 行高的取舍**：要么写进 `design.md` 3.2 采用清单，要么在 C 版保持现网 16px 面板圆角，消除文档与样稿的不一致。
5. **在 `DESIGN.md` 新增「手机作业页」一节时，顺便把另外 3 个全屏手机作业页列为对照表**，作为后续统一收口（如触控热区、减少动态、空态 CTA）的索引。
