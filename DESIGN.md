---
version: alpha
name: LeShine Ark Platform
colors:
  primary: "#E0A50B"
  button-primary-ink: "#211903"
  white: "#FFFFFF"
  button-disabled-bg: "#F3F4F6"
  button-disabled-text: "#9CA3AF"
  pm-paper: "#FAF8F5"
  pm-paper-sunken: "#F3F0EA"
  pm-ink-3: "#625D55"
  pm-ink-4: "#6D665C"
  pm-gold-wash: "#FBF3D5"
  pm-gold-on-wash: "#80600B"
  portal-soft: "#EEEBE3"
  portal-muted: "#6B655C"
  portal-gold-on-soft: "#895B17"
  qr-light-ok: "#0C645B"
  qr-light-warn: "#874509"
  qr-light-bad: "#A82731"
  qr-dark-ink: "#0C0F14"
  qr-dark-ok: "#14B8A6"
  qr-dark-warn: "#F59E0B"
  qr-dark-bad: "#EF4444"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.button-primary-ink}"
  button-disabled:
    backgroundColor: "{colors.button-disabled-bg}"
    textColor: "{colors.button-disabled-text}"
  portal-muted-on-soft:
    backgroundColor: "{colors.portal-soft}"
    textColor: "{colors.portal-muted}"
  portal-order-heading-on-soft:
    backgroundColor: "{colors.portal-soft}"
    textColor: "{colors.portal-gold-on-soft}"
  pm-material-delivery-notice:
    backgroundColor: "{colors.pm-gold-wash}"
    textColor: "{colors.pm-gold-on-wash}"
  pm-ink-3-on-paper:
    backgroundColor: "{colors.pm-paper}"
    textColor: "{colors.pm-ink-3}"
  pm-ink-3-on-paper-raised:
    backgroundColor: "{colors.white}"
    textColor: "{colors.pm-ink-3}"
  pm-ink-3-on-paper-sunken:
    backgroundColor: "{colors.pm-paper-sunken}"
    textColor: "{colors.pm-ink-3}"
  pm-ink-4-on-paper:
    backgroundColor: "{colors.pm-paper}"
    textColor: "{colors.pm-ink-4}"
  pm-ink-4-on-paper-raised:
    backgroundColor: "{colors.white}"
    textColor: "{colors.pm-ink-4}"
  pm-ink-4-on-paper-sunken:
    backgroundColor: "{colors.pm-paper-sunken}"
    textColor: "{colors.pm-ink-4}"
  qr-light-banner-ok:
    backgroundColor: "{colors.qr-light-ok}"
    textColor: "{colors.white}"
  qr-light-banner-warn:
    backgroundColor: "{colors.qr-light-warn}"
    textColor: "{colors.white}"
  qr-light-banner-bad:
    backgroundColor: "{colors.qr-light-bad}"
    textColor: "{colors.white}"
  qr-dark-banner-ok:
    backgroundColor: "{colors.qr-dark-ok}"
    textColor: "{colors.qr-dark-ink}"
  qr-dark-banner-warn:
    backgroundColor: "{colors.qr-dark-warn}"
    textColor: "{colors.qr-dark-ink}"
  qr-dark-banner-bad:
    backgroundColor: "{colors.qr-dark-bad}"
    textColor: "{colors.qr-dark-ink}"
---

# Design System — LeShine Ark Platform

## Product Context
- **What this is:** 莱莎方舟平台 — 提成管理、物流跟踪、客户归属、设计预约一体化后台
- **Who it's for:** 莱莎发制品内部员工（业务员、主管、财务、管理员）
- **Project type:** 企业后台管理系统 (SPA)

## Aesthetic Direction
- **Direction:** Luxury/Utilitarian — 深色侧边栏 + 浅色内容区，金色点缀，grain 纹理
- **Decoration level:** intentional — 纹理叠加、几何装饰、卡片阴影层次
- **Mood:** "专业但有温度" — 不是冷冰冰的企业后台，是经过精心打磨的内部工具

## UI 设计工具的按需使用

[Impeccable](https://github.com/pbakaus/impeccable) 作为现有 UI 流程的补充，按当前问题选择命令或参考章节，不作为所有 UI 任务的前置步骤。本节是项目接入规则的唯一维护来源。

### 设计边界

- 本文、各前端自己的 tokens 与已有组件体系继续决定视觉实现；保留品牌金、字体、Liquid Glass、表格密度及主站 / PM / 客户门户的差异。Impeccable 的字体、卡片、装饰、骨架屏等通用建议须结合已有设计和使用场景判断，不能直接替换项目规范。
- 业务操作页采用 `Operate`：扫描效率、熟悉的控件、完整状态与高频操作速度优先；文档按 `Read`，营销或展示页面按实际目标选择 `Persuade` / `Experience`。不把展示页的动效和装饰推广到业务页。
- 动效继续执行 `CLAUDE.md` 的 Emil 规则及本文 Motion / 性能约束；不为使用 Impeccable 再跑一轮同类动效审查，也不自动引入动画库。

### 按问题选方法

| 当前问题 | 按需使用 | 项目约束 |
|---|---|---|
| 信息层级、可发现性、操作路径不清 | `critique` | 给出目标页面的证据和优先问题；仅评审时不修改实现 |
| 长文本、大金额、多语言、慢网、超时、权限变化等边界 | `harden` | 只补受影响场景；保留输入与恢复入口，不改变金额、权限、业务状态或不确定写入的重试语义 |
| 容器嵌套、重复说明、操作竞争、装饰过多 | `distill` | 减少理解和操作负担；保留必要标签、业务事实、确认与恢复入口，不删除业务能力 |
| 已定位到视觉噪声、文案、适配或技术问题 | `quieter` / `clarify` / `adapt` / `audit` 等 | 只选择解决当前问题的部分；检测结果核实上下文并区分误报，静态扫描不等于实际交互验收 |

- 不固定串联 `critique → harden → distill → audit → polish`。沿用现有实现与验收步骤，复用已取得的检查、截图和交互证据，仅补未覆盖部分；简单文案或样式修改不升级成完整设计审查。
- 不因上游默认流程自动初始化产品档案、重建 DESIGN.md、生成方案、创建额外报告、强制评分 / 双代理 / 追问或新增批准节点；需要独立审查时按现有完工清单与当前平台规则执行。缺失资料仅在实质影响目标或验收时澄清。
- 自动设计 Hook、独立快捷技能、全仓扫描及新增 CI / Git 门禁均不随安装启用。需要检测时只扫描本次目标，复用 `scripts/audit_frontend_ui.py` / `scripts/check_conventions.py`；不重复新增已有规则。

### 本机安装与调用

Codex 使用用户级技能 `~/.codex/skills/impeccable/SKILL.md`，不把第三方技能副本复制进业务源码。可按目标调用 `$impeccable critique <页面>`、`$impeccable harden <页面>` 或 `$impeccable distill <页面>`；自然语言任务也仅在存在上述需要时采用相应方法。Windows CLI 使用实际技能目录下的 `scripts/impeccable.cmd`，工作目录保持项目目录；不使用分发包内假定的项目相对路径。

安装来源固定为官方提交 `5e745ace7e151feb2a93d360d0281fe39448b857`（技能 4.8.0）。保留上游技能原文，项目适配只维护本节，避免更新覆盖；更新需重新核对流程差异，不自动运行 `init` / `document` / `doctor --fix`。其他机器尚未安装时继续既有流程，不将工具缺失当作 UI 工作阻塞。

## UI 文案基本规则

**让布局解释界面，让文案补充必要信息。** 优先用信息层级、分组、位置和控件本身表达用途，避免不必要的辅助标签、描述性文案和冗余微文案（Let the layout do the explaining）。

- **删除重复解释**：不复述标题、按钮或布局已经表达的内容；不为每个区域、卡片或控件默认添加副标题和说明。
- **保留必要名称**：保留清晰的表单标签、控件名称和可访问名称；不能仅用占位符或无说明的图标替代必要标签。
- **按需补充说明**：仅在影响理解、输入正确性或操作决策时提供简短提示，例如格式限制、业务含义、操作后果、状态反馈和错误恢复方法；放在相关位置，适合时按需展示。
- **删减判据**：删掉一句文案后，用户仍能明确“这是什么、怎么操作、结果如何”，就删掉；若不能，先改善布局与命名，再补最少必要说明。

## 体验原则（2026-12-03）

方舟是员工每天用的业务工具，目标是业务后台里的顶级水准，不是"能用就行"。以下六条用于方案设计和验收，具体做法仍以本文各 Spec 为准。

1. **新功能不打扰没有这个需求的人**：先判断谁会用、多久用一次。高频操作放在最顺手的位置；低频、少数人用的放进"更多"、高级设置或按权限显示，不在主界面加按钮、加列、加说明。设置项逐步展开，不一次铺满。
2. **改版先定对标物**：重做一个页面或弹层时，先写明对标哪个产品的哪一处（如飞书多维表格的筛选、Linear 的列表、Apple 系统设置的分组），再动手；对标只借交互和层级，视觉仍守本文的品牌金、Liquid Glass 和表格密度。
3. **发现一处就扫一类**：指出一处没对齐、多一条分割线、留白不均，同一页和同类页面（其他列表页、弹窗、手机宽度、深浅色）一起查一遍，一次改齐；能机械判断的加进 `scripts/audit_frontend_ui.py`。
4. **觉得"不好看又说不出"时先调研**：查 3 到 5 个同类优秀产品或开源后台的同一场景，列出可借鉴的做法再选，不闭门改样式。
5. **层次靠字号、字色、间距和留白，少用线**：成段的中文正文（说明、公告、详情描述）行高 1.6 以上，表格和表单保持现有密度；分组之间用间距分开，能不用分割线和边框就不用（表格边框按 List Page Spec 保留）。每个页面的加载中、无数据、未配置、无权限、读取失败都要有设计过的样子，并给出下一步（重置筛选、去配置、重试），具体做法见 Feedback Spec 与表格三态。
6. **关键成果处给一点克制的回应**：只在少数里程碑（如结算确认、月度目标达成、批量导入成功）用一次短动效或醒目结果页，让人愿意截图分享；日常增删改查不加。动效遵守 Motion 一节和 Emil 规则。

**全局体检**（要求"整体检查一遍"时用）：按信息架构、操作路径、操作效率、反馈、视觉层级、组件一致性六个方面逐页走查；影响使用的直接修，其余整理成按优先级排好的修改清单。

## Typography
- **Display/Hero:** Outfit — 几何无衬线，粗体有力量感，用于标题、标签、按钮、导航
- **Body:** DM Sans — 柔和的人文无衬线，用于正文、表格数据、表单内容
- **UI/Labels:** Outfit（与 Display 同）
- **Data/Tables:** DM Sans + tabular-nums（保证数字列对齐）
- **Code:** 未使用
- **Loading:** Google Fonts CDN (`<link>` in index.html)
- **Scale:**
  - Hero title: 28px / 800
  - Page title: 17px / 700
  - Section heading: 15px / 700
  - Body text: 14px / 500
  - Table data: 13px / 400
  - Label/caption: 12px / 600
  - Micro label: 10-11px / 700, letter-spacing 0.1em+, uppercase

## Color
- **Approach:** restrained — 品牌金 + 中性色系统，操作按钮使用科技轻快色系：能量金、青碧、杏橙、绯红
- **Primary:** #D4941C — LeShine Gold，用于品牌强调、导航与表单聚焦；按钮独立使用 `--button-*`
- **Button Primary:** #E0A50B，hover #C9930A，active #A87C08；深墨字 #211903。链接使用深金 #8F6508。按钮色值以 `frontend/src/styles/tokens.css` 的 `--button-*` 为准；正常、hover、active 文字对比度均 ≥4.5:1。
- **Primary Hover:** #BB8218
- **Primary Light:** rgba(212,148,28,0.08) — hover 背景、输入聚焦光晕
- **Gold Accent:** #F5CB5C — 侧边栏活跃态、标签、徽章、装饰
- **Gold Soft:** #FDF4DC — 极浅金底色（hover/徽章；表格 header 已改用冷灰）
- **Button Danger:** 实心 #D5363C + 白字；链接 #C62A30。状态标签独立引用 `--tag-danger-*`。
- **Button Success:** 实心 #0F8479 + 白字；链接 #0B6E63。状态标签独立引用 `--tag-success-*`。
- **Button Warning:** 实心 #B75B09 + 白字；链接 #9A4E08。提醒使用杏橙，区别于主操作的品牌金。
- **Neutrals (cool gray):**
  - Text primary: #1a1a2e
  - Text secondary: #4a5568
  - Text muted / placeholder: #a0aec0
  - Border: #e2e5ef
  - Border hover: #c5cce0
  - Page background: #f0f2f7
  - Card background: #ffffff
  - Toolbar / Table header: #fafbfe
  - Table row hover: #fef9f0（极浅金，行 hover 时使用）
- **Dark sidebar:**
  - From: #141210
  - To: #1E1B18
  - Menu text: #9C9590
  - Menu hover text: #D4C4A8
  - Active text: #F5CB5C

## Spacing
- **Base unit:** 4px
- **Density:** comfortable
- **Scale:**
  - 2xs: 2px
  - xs: 4px
  - sm: 8px
  - md: 16px
  - lg: 24px
  - xl: 32px
  - 2xl: 48px

## Layout
- **Approach:** grid-disciplined — 左侧固定侧边栏 + 右侧弹性内容区
- **Sidebar:** 240px（展开）/ 68px（折叠），dark gradient 背景
- **Header:** 56px 高，与页面标签栏共用浅色毛玻璃表面，细分隔线；见下方 Navigation Chrome Spec
- **Content padding:** 24px 28px
- **Content width:** 列表默认使用主内容区的全部可用宽度，沿用页面内边距。分页表格、标签页内的表格和卡片列表均遵循此规则。需要限制阅读或录入宽度的页面在 `navigation.js` 的路由条目设置 `constrainContent: true`，内容区上限为 1440px。
- **Grid:** 表格页用 100% 宽度；Dashboard 用 3 列 metric + 2 列 action grid
- **Border radius:**
  - Card/button: 12px (card-radius)
  - Input/select/dropdown: 8px
  - Tag/badge: 6px
  - Dialog/drawer: 16px
  - Menu item: 10px
  - Alert: 10px

## Motion
- **Approach:** intentional — 有意义的过渡，不滥用动画。动效用来交代「东西从哪来、到哪去、变成了什么」，不做装饰
- **Tokens（2026-11-24 起，新写和改到的过渡一律用变量，不写裸时长和裸曲线；存量随改随换）：**

  | 变化类型 | 时长 | 曲线 | 例子 |
  | --- | --- | --- | --- |
  | 按下 / 松开 | `--motion-press` 120ms | `--ease-out-strong` | 按钮 `:active` 的 `scale(.97)` |
  | 颜色、悬停、小文字换内容、消失 | `--motion-fast` 160ms | `ease`（颜色）/ `--ease-out-strong` | Tab 底色、提示语交叉淡化、元素淡出 |
  | 区块出现、层淡入、滑块移动 | `--motion-base` 220ms | `--ease-out-strong`（进入）/ `--ease-in-out-strong`（屏内移动） | 提示卡、相机层、分段控件滑块 |
  | 抽屉、底部面板、共享元素位移 | `--motion-sheet` 320ms | `--ease-drawer` | 照片从取景缩到缩略图位置 |

  规则：退出比进入快一档；高频重复操作宁可不动；不用 `ease-in`、不用 `transition: all`；只动 `transform` / `opacity`；需要可打断的用 transition 或 WAAPI，一次性的才用 keyframes；JS/WAAPI 动画自己判断 `prefers-reduced-motion`，减少动态时只保留透明度变化
- **Page transition:** 主站高频页面切换只淡入/淡出，进入 120ms、退出 80ms；不位移业务表格。
- **Stagger:** 业务表单和列表不延迟显示；低频介绍场景才使用短交错入场。
- **Card hover:** translateY(-2px) + shadow 加深, 250ms ease
- **Sidebar toggle:** width transition 300ms cubic-bezier(0.4, 0, 0.2, 1)
- **Menu item hover:** background color 200ms ease
- **Input focus:** box-shadow ring 200ms ease
- **Reduced motion:** 主站全局缩短 CSS 动画/过渡并关闭平滑滚动；组件中的持续 JS/Canvas 动画须自行遵循系统偏好和页面生命周期。GlassButton 在触屏、键盘聚焦及减少动态模式不产生位移；加载状态始终保留可读文字。

## Component Patterns
- **Toolbar:** 独立筛选卡可吸顶；表格卡片内筛选区使用普通文档流，筛选区下方为独立操作行。
- **Data table:** 无斑马纹，hover 高亮（`#fef9f0` 极浅金背景），header 用 `#fafbfe` 冷灰底色 + 13px/600 次字色（非 uppercase）。详细规范见「List Page Spec」一节
- **Status tags:** 自定义 Element Plus tag 颜色，语义明确（info/primary/success/danger/warning）
- **Button System:** 见下方「Button Spec」完整规范
- **Metric card:** 浅色语义渐变 + 图标图片 + 大数字 + 同图标淡水印；统计卡与筛选卡按下方「看板概览卡片」规范实现
- **Dialog:** 16px 圆角，header 带 bottom border
- **Small viewport:** 主站窄屏导航使用抽屉，页面使用完整可用宽度；筛选栏允许换行，多列表单和上传/配置双栏转为单列。保留表格内部横向滚动，不通过隐藏整个页面溢出来掩盖不可达控件。
- **Overlay boundaries:** 非全屏弹窗最大宽度为视口减 24px，最大高度为动态视口减 32px；正文滚动、页头页尾保留。详情抽屉挂到 body，最大宽度不超过视口。欢迎提示使用标准 Dialog，支持焦点管理、Escape 与原生复选框。
- **PM overlays:** PM 站保留独立设计系统；Modal/Drawer 共用焦点栈，只有顶层处理 Tab/Escape，关闭后恢复触发控件焦点及原有页面滚动状态。

## 常用导航（2026-10-13）

主站侧栏在品牌区下方、普通菜单上方展示“常用导航”。空态提供添加入口，右侧设置按钮打开可搜索的管理弹窗，勾选添加、取消勾选移除并即时保存。展开侧栏通过行前手柄拖拽排序；同手柄支持 `Alt + ↑/↓`，保持键盘焦点。折叠侧栏保留带名称提示的图标链接。常用列表独立滚动，最高占视口 32%，给原菜单保留空间。

常用导航复用当前菜单名称、图标、目标与权限过滤，不保存旧文案或跳转地址。外部菜单保留新标签打开；内部当前页面用品牌金背景和 `aria-current` 标记。拖拽重排不增加动画。管理弹窗遵守全局视口边界；保存中禁用修改并提供状态文案，失败提示重新读取。不同用户配置保存在服务端并隔离，暂时失去权限的条目隐藏且保留位置。

候选导航同时满足菜单、分组和路由守卫的权限声明，不能仅依据菜单显隐。保存接口按数据库实时授权拒绝无权或未登记的新增项；权限变化后提示刷新页面，不因常用配置获得额外权限。

## 一级导航立体图标（2026-11-04）

侧栏一级分组、顶级入口（工作台 / AI Agent 任务中心 / 公告管理）与顶栏账号菜单使用 Kubai 立体动态图标（后片 + 内容 + 前片分层、外描边，全部颜色由 `--color-primary` 推导）；二级菜单、常用导航与快捷导航继续用 Element Plus 线性图标，保持主次层级。实现与新增流程见 `frontend/src/components/kubai/README.md`，映射见 `frontend/src/views/layout/kubaiNavIcons.js`。

- **尺寸：** 侧栏 24px、右边距 8px（分组标题文字与二级菜单 52px 缩进对齐）；账号下拉 20px。金色选中底上的图标放在白色小底板上，不让金色图标发虚。
- **动效例外：** 这是业务外壳中唯一允许的装饰性悬停形变，理由是它不阻塞任何操作、只在鼠标悬停时播放一次。只响应鼠标，触屏与键盘焦点不播放；减少动态模式直接停在终点。其他业务页不据此新增装饰动效。
- **节日开场：** 主站在节日期间允许每天首次可见时播放一次节日开场。欢迎框开场仅在工作台出现，全屏装饰放在卡片下层，不接收点击。点击或按键可结束装饰。减少动态效果和手机导航抽屉只使用静止装饰，登录卡也始终使用静止装饰。切换标签不重播。
- **与导航管理的关系：** 只换呈现，不改图标名、目录或已保存配置。节点仍是默认源图标时显示立体图标；管理员改选其他图标后显示所选线性图标（改选回同名源图标视为默认）。被挪进其他分组的内置分组按二级处理，用线性图标。

## Navigation Chrome Spec（2026-10-02）

主站顶栏和已打开页面标签栏作为一个连续的浅色磨砂表面。参考 [shadcn-admin 的 Header 实现](https://github.com/satnaing/shadcn-admin/blob/main/src/components/layout/header.tsx) 的半透明底色、背景模糊和轻阴影，沿用平台品牌金、Vue / Element Plus 与现有标签交互。

- **材质**：外层 `.navigation-chrome` 使用 `--dash-glass-nav-bg`（白色 0.58 → 0.38 渐变）、`blur(16px) saturate(1.4)`、细边和顶部内高光；顶栏、标签栏内部透明，共用一层模糊，单个标签不另加滤镜。
- **环境**：右侧布局顶部使用 `--dash-glass-nav-backdrop` 静态浅金 / 蜜桃 wash。导航绝对定位覆盖正文滚动区顶部，内容从真实玻璃后方滚过，透出被模糊的色块 / 轮廓；不新增滚动监听或材质动画。
- **滚动安全**：正文首屏 padding 和 scroll-padding 为 `--navigation-chrome-height` 加原内容间距，初始内容与定位目标在导航下方。直接依赖正文滚动区的吸顶元素（共享独立工具栏、提成标签头、回款同步卡、素材筛选 / 工具栏、概念章节导航）使用该高度作为 top 偏移；内部独立滚动区的 sticky 仍采用内部坐标。壳内 fullscreen 元素将导航高度归零。
- **层级**：顶栏高度仍为 `--header-height: 56px`，标签栏保留 7px 顶部留白及 36px 标签高度。顶栏下为淡分隔线，两栏整体底部为细边与轻阴影；选中标签保留深金文字、金色顶线和较实的浅色底。
- **可用性**：保留标签切换、关闭、方向键 / Home / End、焦点环及窄屏横向滚动；切换标签和栏宽变化后立即露出当前标签，高频操作不加平滑滚动动画。用户菜单和记任务浮层挂到 body，不在玻璃表面上裁切。
- **降级**：不支持 backdrop-filter 或系统选择减少透明效果时使用 `--dash-glass-nav-fallback` 实色底，关闭模糊；文字颜色与选中标记保持清晰。
- **令牌**：颜色与阴影集中在 `tokens.css` 的 `--dash-glass-nav-*`；遵循 Liquid Glass 命名与性能约定。两栏只算一个局部滤镜区域，不给页面、卡片或表格增加模糊。

## Liquid Glass 页面材质体系（2026-07-25 起）

工作台首发的整页材质方案，已推广至订单发票管理及备货/售后/物流/设计预约模块全部列表页。材质配方源自「方案B-赛事直播频道-v2」大屏（渐变玻璃卡 + 彩色环境阴影 + 斜向光带），色调保持品牌暖金。

实现载体：`frontend/src/styles/liquid-glass.css`（main.js 全局引入）+ `tokens.css` 的 `--dash-glass-*` / `--dash-wash-*` / `--dash-aurora-*` / `--dash-card-radius` 令牌（`--dash-` 前缀是历史命名，令牌本身已跨页面共享）。

### 命名红线

禁止新增裸 `--glass-*` 变量或 `.glass-card` 类名：`kimi-design.css`（登录页深色主题）在 `:root` 重定义了 `--glass-bg`/`--glass-border` 且 main.js 后加载，会覆盖同名令牌把卡片染成深灰（2026-07-25 实翻车）。页面级玻璃一律用 `--dash-glass-*` 令牌 + `.lg-*` 类。

### 极光 backdrop（.lg-aurora）

页面根容器 `position: relative`，第一个子元素放：

```html
<div class="xxx-aurora lg-aurora" aria-hidden="true">
  <div class="lg-aurora__blob lg-aurora__blob--gold" />
  <div class="lg-aurora__blob lg-aurora__blob--amber" />
  <div class="lg-aurora__blob lg-aurora__blob--peach" />
</div>
```

- **底色 wash**：`linear-gradient(155deg, #fdf8ec 0%, #f8f3ea 52%, #f9efe7 100%)`（暖米白→暖桃）
- **三色 wash 光斑（全部静态）**：金 `rgba(245,203,92,.55)` 右上 640px / 琥珀 `rgba(230,160,60,.45)` 左中 560px / 蜜桃 `rgba(242,165,110,.38)` 右下 600px，径向渐变 68% 处衰减至透明
- **斜向光带**：两条 115° 高光带横扫（白 .55→.18、金 .30→.10）
- **底缘淡出**：最后 260px 渐出到 `--page-bg`，内容不满一屏时无硬接缝
- **页面级外溢**：scoped 里写 `.xxx-aurora { inset: -24px -28px; }`，盖住 main-content 的 padding 环
- **内容层叠**：点名列出内容块（页头/卡片栅格/面板/分页）设 `position: relative; z-index: 1`。**禁止** `> :not(.lg-aurora)` 通配——el-drawer/el-dialog 默认 `append-to-body=false` 就地渲染，通配选择器会覆盖 `.el-overlay` 的 `position: fixed`，抽屉打开后不可见（2026-07-25 实翻车）

### 玻璃卡片（.lg-card）

| 参数 | 值 |
|------|------|
| 背景 | `linear-gradient(160deg, rgba(255,255,255,.78), rgba(255,255,255,.5))`（0.78→0.5 白磨砂渐变） |
| 描边 | `1px solid rgba(255,255,255,.85)`，hover `.95` |
| 圆角 | `--dash-card-radius: 16px` |
| 阴影 | `0 10px 30px rgba(146,103,24,.14)`（暖金调彩色阴影，**不用灰色**）+ 顶部内高光 `inset 0 1px 0 rgba(255,255,255,.9)` |
| hover 阴影 | `0 14px 36px rgba(146,103,24,.18)` |
| hover 位移 | `translateY(-2px)`（仅 `@media (hover:hover) and (pointer:fine)`）；`.is-static` 非交互卡只加深阴影不上浮 |
| 按压 | `scale(.98)`（`:active`） |
| 过渡 | 200ms `cubic-bezier(0.23, 1, 0.32, 1)`，只 transition 具体属性不用 all |

### 看板概览卡片（全局，2026-10-02）

适用于主站页面顶部的统计、分类与筛选看板。以订单发票管理的 `InvoiceOverview.vue` 为视觉标杆；客户工作台的「客户事项」「客户组合」统一使用 `components/OverviewMetricCard.vue`。新增或改动同类卡片应遵循本节。

- **必须同时具备三层识别**：浅色语义渐变、左上图标图片、右下同图标水印。图片采用项目已有 Element Plus SVG 图标，选与指标含义相关的图形，不使用无关照片。标签和数字始终保留，不能仅靠颜色区别。
- **渐变与色彩**：`linear-gradient(145deg, var(--dash-glass-bg-strong), var(--metric-bg))`，沿用 `.lg-card` 的圆角、细边与阴影。前景/底色成对引用 `tokens.css` 的 `--tag-{gold,success,info,warning,neutral}-{text,bg}` 与 `--metric-violet-{ink,bg}`；禁止按数组位置随机配色、裸色值和跨页面覆盖通用选择器。
- **固定业务映射**：客户事项：待我处理=金 / Bell、推进中=蓝 / Promotion、已结束=紫 / FolderChecked、今日行动已完成=绿 / CircleCheck。客户组合：复购窗口=金 / Refresh、活跃客户=绿 / UserFilled、新客培育=蓝 / Sunrise、需唤醒=橙 / Bell、沉睡客户=紫 / Moon、待核验=灰 / Search。分类配色不替代正式状态标签，也不更改统计口径。
- **图片与水印尺寸**：前景图标 34×34px、图形 20px、底板圆角 10px；水印 112×112px，右偏 -12px、下偏 -18px、旋转 -12°、透明度 0.09。卡片相对定位并裁切溢出，水印层为 0、文字和前景图标层为 1；装饰层 `aria-hidden="true"`，水印 `pointer-events: none`，不得遮挡数字或拦截点击。
- **排版与响应式**：内边距 15px 18px，纵向间距 9px，最小高度 142px；标签 13px，数字 22–26px / 700 / `tabular-nums`，说明 12px。网格列使用 `minmax(0, 1fr)`；4 卡在窄屏降为 2 列，6 卡在中等宽度降为 3 列、手机降为 2 列，长文案与大数字允许换行，不横向撑破页面。
- **交互与无障碍**：可筛选卡使用原生 button，提供 `aria-pressed`；选中用同色加粗边框与勾选图标，键盘聚焦有独立可见轮廓，Enter / Space 保留原生行为。纯统计卡使用 div，不伪装成按钮。高频筛选不添加位移、缩放或入场动画；hover 反馈仅用于精确指针，减少动态模式保持静态；禁止给卡片加实时模糊。
- **验收**：核对全卡渐变/图片/水印、已选与未选、键盘筛选、0 与缺失值、长数字/说明、桌面与窄屏。业务计数、权限、请求与筛选语义保持原契约。

### 表格融入玻璃

表格面板容器用 `--dash-glass-bg` 同款渐变 + 上述描边/阴影/圆角（scoped 覆盖全局 `.table-card` 白底），内部 el-table 透明化：

```css
.xxx-panel :deep(.el-table) {
  --el-table-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-header-bg-color: rgba(255, 255, 255, 0.5);
  --el-table-row-hover-bg-color: rgba(255, 255, 255, 0.7);
  background: transparent;
}
```

- 工具栏条：`background: rgba(255,255,255,.4)` + 底部 1px `var(--border-color)` 分隔线
- **固定列必须磨砂不透明**（Element 2.13 起固定列是 sticky 单元格 + `background: inherit`，行透明时滑到它下面的内容会重影；Element 的 hover 规则还会把固定列刷回半透明白，必须单独覆盖）：

```css
.xxx-panel :deep(.el-table-fixed-column--right) { background-color: rgba(249, 244, 234, 0.97); }
.xxx-panel :deep(th.el-table-fixed-column--right) { background-color: rgba(246, 239, 226, 0.98); }
.xxx-panel :deep(.el-table__body tr:hover > td.el-table-fixed-column--right) { background-color: rgba(245, 236, 220, 0.98); }
```

### 页头按钮

主操作按钮位置已统一到卡片内操作行（Action Bar Spec，2026-10-01 起），页头不再放按钮。主操作 `variant="primary"`（亮金实心深墨字），次操作 `variant="secondary"`（白底灰边），共享 GlassButton、Element Plus 与独立操作按钮统一引用 `--button-*`；`v-permission` 行为不变。操作列 link 按钮使用对应语义的深色文字。

### 性能红线（2026-07-25 滚动卡顿的教训）

- **backdrop 全静态**：禁止给极光光斑加无限位移动画——动态 backdrop 会让与之重叠的 `backdrop-filter` 表面每帧重采样，合成器持续满负载、滚动掉帧
- **大面积重复卡片/表格禁用 backdrop-filter**（20+ 张卡滚动时逐帧重采样必卡）；实时模糊只留给 ≤5 个小浮层（Hero、提醒条、悬浮按钮），规格 `blur(16px) saturate(1.4~1.6)`
- **禁止给大面积元素叠 `filter: blur()`**——柔和效果一律用大半径径向渐变实现

## Button Spec

按钮统一使用 **GlassButton** 的现有尺寸、圆角和接口。最新组件规范为科技轻快色系（2026-10-02）：主操作亮金底 + 深墨字，次操作白底灰边，成功青碧、提醒杏橙、危险绯红。主站 GlassButton、Element Plus、`.tech-btn-primary` 和 PM 原生按钮共用按钮语义；主站、PM 的独立 token 文件分别维护相同 `--button-*` 色值，由回归测试核对一致性，部署制品互不依赖。导航、状态标签、表单及专属展会/客户门户场景采用对应 token。完整接口、颜色与验收示例见 [操作列与按钮设计契约](docs/requirements/2026-10-02-action-button-design.md)。

### 尺寸体系

| 尺寸 | 名称 | 高度 | 内边距 | 字号 |
|------|------|------|--------|------|
| `xs` | 极小 | 28px | 0 10px | 11px |
| `sm` | 小 | 32px | 0 12px | 12px |
| `md` | 中（默认） | 36px | 0 16px | 13px |
| `lg` | 大 | 40px | 0 20px | 13px |
| `xl` | 极大 | 48px | 0 24px | 14px |

工具栏使用 `md`（36px）。操作列 link 覆盖尺寸体系：桌面最小高度 24px、padding 4px 8px、13px/500、line-height 16px、图文间距 4px；触屏或粗指针最小高度 44px。长文案自然增高。

### 圆角体系

`none` / `sm` / `md` / `lg`（默认） / `xl` / `full`

列表页工具栏按钮默认 `12px`（对应 `lg`），操作列 link 按钮无圆角。

### 变体与适用场景

| 变体 | 风格 | 适用场景 |
|------|------|----------|
| `primary` | 亮金实心 + 深墨字 | 主操作、提交、确认 |
| `secondary` | 白底 + 灰色边框 | 次操作、批量操作 |
| `outline` | 白底 + 灰色描边 | 筛选、配置类操作 |
| `ghost` | 完全透明，hover 才显背景 | 工具栏、弱操作 |
| `soft` | 浅金底 + 深金字 | 收藏、标记类柔和操作 |
| `link` | 深色语义文字 + hover 同族浅底 | 操作列跳转、查看 |
| `danger` | 红色实心 + 白字 | 删除、禁用、强警告 |
| `success` | 青碧实心 + 白字 | 保存成功、通过、启用 |
| `warning` | 杏橙实心 + 白字 | 提交审核、提醒 |
| `info` | 亮金实心 + 深墨字 | 帮助、提示、信息 |
| `white` | 白底 + 灰边 | 叠加在复杂背景上 |

### 列表页按钮映射

**工具栏按钮**
- 主操作：`variant="primary"`（亮金实心深墨字）
- 次操作：`variant="secondary"`（白底 + 边框）
- 筛选/切换：`variant="outline"` 或 `variant="ghost"`

**操作列按钮**
- 编辑/查看：GlassButton `variant="link"`（默认 primary 深金文字），Element Plus `link type="primary"`；带前缀图标
- 通过/启用：GlassButton `variant="link" link-tone="success"`；Element Plus `link type="success"`
- 删除/拒绝：GlassButton `variant="link" link-tone="danger"`；Element Plus `link type="danger"`
- 暂停/禁用/撤销发布等可恢复状态变更：warning；恢复/启用为 success。业务失败或破坏性动作使用 danger
- 发送确认、待审核提醒：warning；普通查看、编辑、打印、AI 辅助为 primary，明确提醒场景可选 warning
- 统一要求：图标 + 文字，操作列不传 size、不写内联颜色、不使用实心/描边按钮；link 无圆角、无边框、无阴影、无按压缩放。相邻按钮间距 4px 8px

### 特殊状态

- **加载状态**：`loading` 显示旋转图标，保留变体颜色，阻止重复点击
- **禁用状态**：`disabled` 使用浅灰底、灰字、灰边；文字/ghost 按钮保持透明底，不响应 hover/active
- **激活状态**：实心按钮 `active` 显示品牌金 ring；键盘 `:focus-visible` 显示 2px 品牌金轮廓、offset 3px。link 无阴影，鼠标点击不保留 hover 背景，键盘焦点保留轮廓
- **Element Plus**：solid/plain/text/link 使用同一语义色族；默认实心按钮保持中性配色；默认 link 与 primary link 一致使用深金文字；warning link 使用深杏橙；hover/active 使用对应 `--button-{tone}-text-hover/active`，不借用实心底色
- **图标组合**：支持 `leftIcon` / `rightIcon` / 纯图标按钮
- **全宽按钮**：`fullWidth` 撑满容器（表单底部提交场景）
- **阴影层级**：实心/描边 `shadow` 支持 `sm/md/lg/xl`；link 忽略 shadow，频繁行操作只做 160ms 颜色反馈，减少动态模式关闭过渡

## List Page Spec

所有列表页（含表格的页面）必须遵循本规范。样式优先通过全局类实现，页面级只做最小化定制。

规范条目用以下标注区分执行方式（2026-09-30 起，适用于 List Page Spec 及其后各组件规范节）：

- **[门禁]**：已由 `scripts/audit_frontend_ui.py` / `check_conventions.py` 机器强制，提交即检查。现有表格门禁：`stripe` / `border` / `list-table` 类 / 固定 `width` / `align="center"` / 按钮 `size="small"` / `v-sticky-scrollbar`（宽表悬浮横滚条）
- **[可门禁]**：可静态判定的条目已接入 `scripts/audit_frontend_ui.py`，当前有 21 项度量。存量计数冻结进债务基线，变动即报 stale，白名单项按违例计数冻结；标注保留，用于区分其「冻结存量、渐进消化」与 **[门禁]** 「硬失败」的性质差异
- **[评审]**：无法静态判定，靠 code review 与 QA 对照本节核查

### 1. 表格基础

**表头排序（2026-10-04）**

- 所有记录表的数据列必须支持点击表头排序，包含列表、弹窗明细、树表、原生 HTML 表格及 PM 任务表。交互统一为升序 → 降序 → 清除；清除恢复原业务默认顺序。显示排序方向，键盘可聚焦并用 Enter/Space 操作，表头提供 `aria-sort`。不增加行位移动画。**[评审]**
- 分页表排序覆盖当前权限与已提交筛选条件内的**全部查询结果**，先排序再分页；切换排序回到第一页，翻页保持排序。不得对服务器返回的单页套用本地排序，也不得因排序提交尚未查询的筛选输入。失败保留已加载数据并提供重试。**[评审]**
- 数字、金额、日期按原始值比较，文本按名称排序（客户端采用自然顺序，SQL 列表采用数据库排序规则）；组合列按主要展示值或明确的派生值排序。空值始终置末，服务端以唯一 ID 等字段稳定打破并列。客户端只排序已有完整数据的副本，树表在同层排序并保留父子关系，不改变业务编辑索引或源数组。**[评审]**
- Element Plus 数据列默认通过 `SortableTableColumn` 启用本地排序；模板列必须声明 `prop`、`sort-by` 或 `sort-method`。分页列必须显式 `sortable="custom"` 并接通列表 `handleSortChange`；后端只接受字段白名单，禁止拼入用户提交的字段或方向。原生记录表复用 `TableSortHeader` / `useLocalTableSort`；生产 `DetailTable` 的计算插槽在列配置中声明 `sortValue`。静态列巡检：`node frontend/scripts/auditTableSorting.mjs`。**[可门禁]**
- 选择、序号、展开、操作按钮、图片/凭证预览及无实际数据来源的恒空统计列不显示排序入口，显式 `:sortable="false"` 或专用列类型。字段详情的键值表、打印固定版式、权限矩阵等不是记录列表，不打乱固定结构；分组标题由其叶子数据列提供排序。**[评审]**

**DOM 结构**

```html
<div class="table-card">
  <div class="toolbar">…筛选区（见第 5 节）…</div>
  <div class="action-bar">…主操作按钮组 + TableTools（见 Action Bar Spec）…</div>
  <el-table
    :data="tableData"
    v-loading="loading"
    :max-height="maxHeight"
    class="list-table"
    border
    v-sticky-scrollbar
  >
    ...
  </el-table>
  <el-pagination class="pager" layout="total, sizes, prev, pager, next" ... />
</div>
```

- **必须**包裹在 `.table-card` 中（圆角白底卡片）
- **必须**设置 `class="list-table"`
- **必须**保留 `border`（提供纵向边框 + 列宽拖拽把手）
- **禁止**使用 `stripe`（无斑马纹）

**列宽规则**

| 规则 | 说明 |
|------|------|
| 不固定 `width` | 全部使用 `min-width` + `max-width` |
| 下限保证表头完整 | `min-width` 必须 ≥ 表头文字完整显示所需宽度（含排序图标）**[可门禁]** |
| 上限防溢出 | `max-width` = `min-width` × 1.3 ~ 2.0 |
| 纯文本列 | 全部加 `show-overflow-tooltip` |
| 默认左对齐 | **禁止**使用 `align="center"`，全表左对齐 |

估算公式（13px/600 表头，2026-12-03 浏览器实测）：中文每字 ≈ 13px、数字与字母 ≈ 8px；单元格内外边距与边框共 49px；可排序列再加排序图标 24px。即 `min-width = 文字宽 + 49 (+ 24)`，4 个汉字的可排序列至少 125。`audit_frontend_ui.py` 的 `narrow_column_header` 按此式检查静态 label + 静态 min-width 的列（存量冻结在债务基线，只许减少）。

**横向滚动（宽表，2026-10-04 起）**

| 规则 | 说明 |
|------|------|
| 悬浮横滚条 **[门禁]** | 所有 `el-table` 必须声明 `v-sticky-scrollbar`（`frontend/src/directives/stickyScrollbar.js` 全局注册，样式在 `app.css`）；表格底边滚出视口时横滚条固定到视口底部，与表体 `scrollLeft` 双向同步 |
| 自动隐藏 | 无横向溢出、表底可见（原生滚动条可达）或表格不可见时悬浮条不显示；小表格、弹窗内表格、固定高度表格零影响 |
| 评审豁口 | 特殊表格可显式 `v-sticky-scrollbar="false"` 关闭，必须在 code review 说明理由 |
| 输入习惯 | 不拦截默认行为，保留 `Shift+滚轮` 横滚与触控板双指横滑 |

列多优先做减法：高频关键列留表内（左冻结定位列、右冻结操作列），低频字段入行内展开或详情抽屉；列显隐由 TableTools 提供（见 Action Bar Spec）。悬浮条是最后兜底，不是堆列的理由。

**行高**

- cell padding: `10px 12px`（上下 10px，左右 12px）
- 普通文本列单行省略；操作列与多标签单元格按对应规范换行

### 2. 字体与排版

| 元素 | 字号 | 字重 | 颜色 | 其他 |
|------|------|------|------|------|
| 表头 | 13px | 600 | `var(--text-secondary)` | 非 uppercase，无 letter-spacing |
| 内容 | 13px | 400 | `var(--text-primary)` | — |
| 链接/主键 | 13px | 600 | `var(--color-primary)` | — |
| 操作按钮文字 | 13px | 500 | `var(--button-{tone}-text)` | link 样式；默认 primary |

### 3. 标签与徽章

**状态标签（pill）**

最新科技轻快标签使用独立 `--tag-*` 色族，不从按钮实心底色推导文字色；按钮加深色阶不会改变标签。浅底 + 同族深字为默认，`dark` 使用 solid，Gold dark 配深墨字：

| type / 色族 | 浅底 | 文字 | 边框 | solid |
|---|---|---|---|---|
| primary / gold | #FDF6DD | #8F6508 | #F0D889 | #E0A50B |
| success / 青碧 | #E4F7F3 | #0B6E63 | #A8E3D6 | #0D9488 |
| warning / 杏橙 | #FEF0DE | #9A4E08 | #F4CCA0 | #C2610A |
| danger / 绯红 | #FDEBEC | #C62A30 | #F6C6CA | #E5484D |
| 电光蓝（信息备用色族） | #EBF1FE | #1D4ED8 | #BFD4FB | #2563EB |
| info / neutral | #F6F7F9 | #4A5563 | #E2E5EA | #64748B |

Element Plus `info` 当前映射 neutral；电光蓝为备用 token，不把所有 info 标签改蓝。

```html
<el-tag size="small" effect="plain">...</el-tag>
```

- 圆角 `9999px`（胶囊）、padding `2px 10px`、字号 12px、字重 500
- 用 Element Plus `type` 控制颜色（全局已覆盖为品牌色）
- 状态标签保持单行，禁止 `white-space: normal` 或任意位置换行把中文压成竖排。表格列宽应包含标签、单元格的内边距，完整展示已登记状态；超长未知值可省略，并通过列的 overflow tooltip 查看全文。
- 单个 StatusBadge 不换行；同一普通单元格内的多个标签可以在标签之间换行。操作列继续遵守下方按钮布局约定。
- 标签文字始终保留完整 `title`，插槽文字变化时同步更新；调用方显式提供的 title（包括空值）优先。可关闭标签只截断文字，为关闭按钮保留空间。
- 状态列至少100px；按实际最长状态文案增加宽度，不把100px当作所有状态都够用。新增或修改状态列后在 frontend 运行 `npm run audit:status-badges`；脚本检查静态列宽和字面量文案，并单独核对发票动态列控制器。动态字典文案还需按最长值检查实际显示。

**属性徽章**

仅用于「开发/分配」类业务属性：

```html
<span class="badge-dev">开发</span>
<span class="badge-assign">分配</span>
```

token 见 `tokens.css` 的 `--badge-dev-*` / `--badge-assign-*`。

### 4. 按钮

**操作列按钮**

```html
<el-button link type="primary" @click="...">
  <el-icon><Refresh /></el-icon> 刷新
</el-button>
```

- **禁止** `size="small"`
- 必须图标 + 文字
- link 样式，使用 Button Spec 的深色语义文字、尺寸、状态与无阴影规则

操作/处理列统一加 `class-name="table-action-column"`，布局由 `frontend/src/styles/table-actions.css` 管理：按钮按原顺序换行，单元格随内容增高，不继承普通文本列的单行省略。需要额外包裹按钮时使用 `<div class="table-actions">`，不要另设 `nowrap`、固定高度或裁切。长按钮文字允许换行，间距统一使用 `gap`，不叠加相邻按钮的 margin。

表格容器宽度不超过 768px 时取消左右固定列，通过表格横向滚动访问所有列，避免手机和窄抽屉中固定列互相覆盖；桌面宽表仍保留原固定列配置。普通文本列继续按原规则省略，既有下拉菜单、权限、加载和禁用状态不变。PM 站使用独立样式实现相同的换行与横向可达原则。

新增操作列后运行 `node --test frontend/tests/tableActions.test.mjs` 检查接入。浏览器布局验证页见 `frontend/tests/fixtures/table-actions/index.html`（Vite 开发服务下访问；隔离数据，不调用业务 API），覆盖多按钮、长文案、窄图标列、下拉及确认弹层。

运行 `python frontend/tests/actionButtons.browser.py --url http://localhost:3000/tests/fixtures/table-actions/` 验证共享按钮状态、单个加载图标、次操作对比度、键盘焦点、点击后移出、权限切换及触屏目标；需要 Python Playwright 与 Chrome。

**工具栏按钮**

- 次操作：默认样式（白底 + 边框）
- 主操作：`type="primary"`（亮金实心深墨字）
- 统一高度 36px

### 5. 筛选区（FilterBar）

职责划分（借鉴 Art Design Pro `ArtSearchBar`）：**页面负责筛选字段与业务逻辑，`components/FilterBar.vue` 负责布局、展开收起与查询/重置操作区**。发票、回款、内销订单已接入；存量页面按业务域逐批迁移。

**布局**

- 筛选区统一放在全局 `.toolbar`（`app.css`）容器内，flex 横向排列、允许换行；**禁止**另造 `el-row` 分栏或原生 `<form>` 容器 **[评审]**
- 控件高度统一 36px（与按钮 md 对齐）；**禁止** `el-input` / `el-select` / `el-date-picker` 使用 `size="small"` **[可门禁：`_tags` 扫描这三类标签的 `size="small"`，存量计数进债务基线]**
- 控件宽度只用三档：`160px`（短文本/状态）/ `200px`（默认）/ `280px`（日期范围）；**禁止**内联 `style="width:…"` 写任意值 **[可门禁：`.toolbar` 区块内控件标签的 `style=` 宽度计数进债务基线]**

**操作区**

- 「查询 + 重置」必须成对出现，固定在筛选区末尾；查询用主按钮（GlassButton `variant="primary"`），重置用次按钮 **[评审]**
- 默认插槽放最多 4 个常用字段，其余放 `#advanced`，默认收起；收起保留输入，不自动查询；窄屏宽度不超过可用空间 **[评审]**
- 文本输入 Enter 由 FilterBar 统一触发一次查询；输入法确认、下拉/日期选项的 Enter 不提交查询，字段不重复绑定 Enter **[评审]**
- `useListPage.searchForm` 是编辑中的条件，`appliedSearchForm` 是已提交快照（日期也包含在内）。只有查询、Enter 或重置提交条件并回到第一页；翻页、切换每页条数、刷新均读取已提交条件。`hasPendingSearch` 驱动“查询后生效”提示 **[评审]**
- FilterBar 通过 `@search` / `@reset` 调用页面方法；`loading` 禁用查询，重置仍可取消旧查询；`advancedCount` 表达已提交高级条件数。内销重置保留当前订单大类标签 **[评审]**

### 6. 分页

现状 `el-pagination` layout 有 5 种并存，按本节收敛为唯一形态；存量页面在下次触碰时补齐，不一蹴而就。

- layout 固定为 `total, sizes, prev, pager, next`；`page-sizes` 固定 `[20, 50, 100]`，默认 20 **[可门禁：`_tags("el-pagination")` 的 `layout` 属性白名单比对]**
- 类名统一 `class="pager"`，置于表格卡片内底部 **[评审]**
- 分页状态走 `useListPage.js`（新列表页必须使用），不自建分页状态 **[评审]**
- 成功编辑使用 `refreshUpdate()` 保留有效页；删除使用 `refreshRemove()`，根据服务端 total 修正失效末页并重读；新增使用 `refreshCreate({ firstPage })`，依据业务排序定位。发票（created_at 倒序）、回款（id 倒序）新增回第一页；内销新增通过带新单号的返回路由查询定位，缓存实例也接收该查询 **[评审]**

### 7. 表格三态（loading / empty / error）

借鉴 Art Design Pro 通用组件状态清单，所有列表表格必须显式处理三种状态：

- **loading**：`v-loading`（全站既有做法，不变）
- **empty**：统一用 `el-table` 的 `empty` 插槽或 `el-empty`，文案「暂无数据」，有筛选条件时给出「重置筛选」引导；**禁止**新增手写「暂无…」裸 div，`empty-text` 属性不再新增 **[可门禁：`empty-text=` 属性计数进债务基线冻结]**
- **error**：列表用 `components/ListPageStatus.vue` 展示首次失败与重试；已有行时保留上次成功结果，提示结果所在页码和可能过期。列表请求传 `suppressToast: true` 避免重复消息；401 仍由拦截器处理，写入失败沿用域内反馈。首次失败不得展示为无数据 **[评审]**
- `fetchList()` / 查询 / 刷新成功返回 `true`，读取失败保存 `error` / `errorMessage` 并返回 `false`；写入成功后的读取失败不能反向报告为写入失败。调用方若原本依赖列表异常抛出，须改读共享错误状态 **[评审]**
- 请求带 `signal` 和 `isCurrent()`；仅最新请求可更新行、total、loading、错误及域元数据；卸载取消请求。发票概览有独立请求序号，回款同步开关须在 `isCurrent()` 后更新 **[评审]**

### 8. 快速检查清单

新增/修改列表页时逐项核对：

- [ ] 表格包裹在 `.table-card` 中
- [ ] 表格有 `class="list-table"` + `border`，无 `stripe` **[门禁]**
- [ ] 列宽用 `min-width` + `max-width`，无固定 `width`、无 `align="center"` **[门禁]**
- [ ] 表格声明 `v-sticky-scrollbar`（宽表悬浮横滚条） **[门禁]**
- [ ] 纯文本列有 `show-overflow-tooltip`
- [ ] 操作按钮无 `size="small"`，带图标 **[门禁]**
- [ ] 筛选区在 `.toolbar` 内，控件无内联宽度、无 `size="small"`
- [ ] 「查询 + 重置」成对出现；筛选字段 > 4 个时有展开/收起
- [ ] 分页 layout 为 `total, sizes, prev, pager, next`
- [ ] 表格有统一 empty 处理，无新增 `empty-text`
- [ ] 状态 tag 用 pill 样式（如需），状态映射查域字典
- [ ] 不在 scoped style 里重复写表格样式
- [ ] 主操作按钮在 `.action-bar`（卡片内、筛选区下方），页头无操作按钮
- [ ] 操作行右侧为 TableTools 四图标（密度/列显隐已接线）
- [ ] 分页在卡片内底部 `class="pager"`

### 9. 扩展增强项

以下条目来自 2026-09-30 参考框架调研（Art Design Pro / vue-pure-admin / Soybean / shadcn-admin 等）。表格工具栏四图标已于 2026-10-01 转为列表页标配并推广全站，接入方式见「Action Bar Spec」。

**列配置数组驱动**（借鉴 pure-admin / Art Design Pro）

- 列定义为配置数组（`key / label / prop / minWidth / maxWidth / align / tooltip / className`），渲染层仍输出标准 `el-table-column`，列宽等既有规则不变 **[评审]**
- 列配置数组是 TableTools 列显隐的数据源；复杂单元格用 `key` 分发插槽，操作列保持独立模板列、不进配置数组
- 配置化只是组织方式，不追求「页面无模板代码」（Art Design Pro 自身亦警示过度配置化会隐藏业务流程）
- 配置数组便于机器检查列宽规则，是未来把列宽门禁做到字段级的前提

**行密度**（借鉴 Soybean / shadcn-admin）

- 三档值固定在 `tokens.css`：`--table-cell-padding-compact / -default / -comfort`（纵向 6/10/14px），由 `app.css` 的 `.list-table.density-compact / .density-comfort` 全局类消费；页面不手写像素值 **[评审]**
- 用户级切换通过 TableTools 密度图标提供，状态持久化到 localStorage 页面键（见 Action Bar Spec）

## Action Bar Spec（操作行）

列表页主操作按钮的统一位置（2026-10-01 起）：**操作行位于筛选区与表格之间，同在表格卡片内**。

筛选区、操作行、表格、分页必须依次占据普通文档流；窄屏控件换行后，下一行随实际高度下移。卡片内 `.toolbar` 必须清除吸顶偏移（`top: auto; bottom: auto`），页面为装饰层设置 `position: relative` 时不得保留全局 sticky 的 `top`。禁止用绝对定位或负外边距使按钮覆盖表头。桌面、768px、390px及全屏模式验收四区边界，筛选区底部 ≤ 操作行顶部，操作行底部 ≤ 表格顶部。**[评审]**

**布局**

- 左侧：页面主操作按钮组（新建 / 批量操作 / 导入导出等），GlassButton 变体按 Button Spec（主操作 `primary`、次操作 `secondary`、配置类 `outline`/`ghost`） **[评审]**
- 右侧：TableTools 四图标（刷新 → 列显示 → 密度 → 全屏），统一用全局组件 `components/TableTools.vue` **[评审]**
- 换行与窄屏行为同筛选区（flex-wrap，不裁切）
- 全局结构类：`.table-card > .action-bar`（`app.css`），页面级只做玻璃皮肤等最小覆写

**页头**

- 页头只保留标题 + 一句描述，**不再放操作按钮**（原页头主操作全部迁入操作行） **[评审]**
- 页面级提示（`el-alert`）留在页头与卡片之间，不入操作行

**TableTools 接入**

- 四图标顺序固定；`columns` 传列配置数组（驱动列显隐，可空——空时不渲染列设置图标），`density` / `visibleKeys` 用 `v-model`，状态持久化到 localStorage 页面级键（`<页面名>-table-view`）
- 表格挂 `:class="`density-${density}`"`；全屏切换让表格卡片覆盖视口，全屏时取消 `max-height`，Esc 退出。保持弹窗、抽屉仍在页面根节点内可见。
- 列配置数组的字段约定见 List Page Spec 第 9 节

## Dialog & Form Spec

弹窗与表单的用途、尺寸与底部操作区统一约定。主站已按三档宽度、顶部标签和标准footer收敛，具体实现与专业场景边界见下文「规范实现与验收索引」。

### 1. 用途边界

| 场景 | 组件 |
|------|------|
| 新增 / 编辑 / 短流程操作 | `el-dialog` |
| 详情 / 预览 / 长内容查看 | `el-drawer`，新页面统一走 `components/DetailDrawer.vue` |
| 危险确认 | `utils/feedback.js` 的 `confirmDanger`，不自建确认弹窗 |

**[评审]**；存量混用（如 drawer 做编辑器）在下次触碰时归位。

### 2. 宽度档位

- `el-dialog` 宽度只允许三档：`480px`（简单表单/确认）/ `640px`（标准表单）/ `760px`（宽表单、多列栅格）**[可门禁：`_tags("el-dialog")` 的 `width` 值白名单比对，其余值计数进债务基线]**
- 预售出库专用例外（2026-10-15 用户明确要求）：`ShipmentSettlementDialog` 使用 `1120px`，仍限制为视口减 24px；产品表固定表头、内部纵向滚动，上限 `clamp(220px, 42dvh, 420px)`，使用现有 `density-compact`。恢复原提交时的产品表沿用同一规则。例外仅在 `scripts/ui_component_exceptions.json` 登记该组件的一处宽度。
- A4 打印预览专用例外（2026-10-23）：`ShippingPrintDialog` 使用 `960px`，避免 760px 弹窗裁掉 A4 实宽内容；仍受视口减 24px 约束。仅在 `scripts/ui_component_exceptions.json` 登记该组件的一处宽度，不扩大全局白名单。
- `el-drawer` 默认 `640px`（DetailDrawer 默认值即锚点），宽详情可用 `760px`；**禁止**新增 `94%` 等百分比尺寸 **[可门禁：`_tags("el-drawer")` 的 `size` 值白名单比对]**
- 仍受「Overlay boundaries」节约束：最大宽度为视口减 24px

### 3. 表单

- 弹窗内表单统一 `label-position="top"`（FilterBar 筛选用行内控件，不用 `el-form-item` 标签）**[门禁：主站 form_label_position]**
- 通用校验使用已落地 `utils/validators.js`，新表单不自写手机号/邮箱正则；国际号码、展会号码及金额精度由业务明确选择策略，不能扩大原校验范围 **[门禁：inline_public_validator]**
- 必填标记、错误提示位置沿用 Element Plus 默认，不自定义 **[评审]**

### 4. 底部按钮区

- dialog：统一 `#footer` 插槽 + `class="dialog-footer"`，取消在左、主按钮在右 **[评审]**；`form-actions` / `drawer-actions` 别名不再新增 **[可门禁：后两者类名计数进债务基线冻结]**
- drawer：用 DetailDrawer 内置 footer，不另写按钮区
- 提交按钮必须带 loading（GlassButton `:loading` 或 `el-button :loading`），防重复提交 **[评审]**

## Status Badge & 状态字典

状态色的唯一职责是「让状态一眼可辨」，颜色映射必须单点维护。

- **状态字典**：每个业务域在自己的 `use*.js` 或共享字典文件中维护 `状态枚举 → { label, tagType }` 映射；新增状态字段必须先登记字典 **[评审]**。参照 PM 站 `utils/labels.js`（标签 + 语义色单点维护，「状态色仅用于徽标」纪律）
- **渲染**：表格/详情中状态一律用 pill tag（见 List Page Spec 第 3 节），`type` 从字典取；存量模板里静态 `type="success"` 等裸映射在触碰时迁入字典 **[可门禁：`el-tag` 标签上静态 `type=` 属性计数进债务基线，只许降不许升]**
- 主站已落地 `components/StatusBadge.vue` 与 `utils/status.js`，支持域字典和未知值可读兜底。PM 站继续使用自己的组件、token与反馈规范。

## Feedback Spec

消息、确认、加载、空态的统一出口。主站裸消息/确认已收敛到 `utils/feedback.js`；原动作、标题、校验条件与精确成功文案必须保留。

- **操作反馈**：成功/失败消息一律 `utils/feedback.js` 的 `msgSuccess` / `msgError`；**禁止**新代码直接 `import { ElMessage } / ElNotification` **[可门禁：`.vue`/`.js` 中两者 import 计数进债务基线，只许降不许升]**
- **危险确认**：删除、禁用、驳回等必须 `confirmDanger`，不裸调 `ElMessageBox.confirm` **[可门禁：ElMessageBox import 计数冻结，同上]**
- **接口错误**：普通请求由 `api/request.js` 拦截器提示；具有行内错误/重试的读取传 `suppressToast: true` 和 AbortSignal，页面负责展示。`msgError(text, error)`识别已提示错误，避免重复消息。取消确认正常退出 **[评审]**
- **加载**：按钮提交带 loading；表格 `v-loading`；首屏大区块可用 `el-skeleton`（适度使用，不为每个列表补骨架）**[评审]**
- **空状态**：使用 `EmptyState` 或组件 empty 插槽，按已应用条件提供清筛选/创建等恢复动作。读取失败由 `ListPageStatus` 展示，首次失败不能显示成功空态；刷新失败保留旧数据并说明过期 **[评审]**
- PM 站对应纪律：`toast.success/error` + `EmptyState.vue`，维持不变

## Format Spec（金额与数字）

时间是全站规范执行最好的样例（`utils/datetime.js` + 机器检查），金额按同一路径收敛。

- **金额**：使用已有 `utils/money.js` 的 `formatMoney`；按币种、精度、缺失值、正负号明确配置。金额计算、cents解析、序列化不交给显示函数；百分比/重量/数量不改成金额。新代码禁止新增散写金额格式化 **[门禁：money_format 计数冻结，共享实现自身有精确路径豁免]**。列表默认两位小数 + 千分位；负金额前置 `-`。
- **数字列**：表格数字沿用 DM Sans + tabular-nums（见 Typography）；维持全表左对齐红线，数字列暂不强制右对齐
- **日期控件**：`el-date-picker` 的 `value-format` 统一 `YYYY-MM-DD`（纯日期）与 `YYYY-MM-DD HH:mm:ss`（日期时间），不新增 ISO `T` 格式 **[可门禁：`_tags("el-date-picker")` 的 `value-format` 白名单比对]**

## Component Adoption（复用与晋升）

共享能力按真实资源契约采用；分页、全量树、限量历史、游标事件与辅助详情分别处理，覆盖证据见资源账本。引用数量不能证明采用完成。

### Element Plus 使用三原则

1. 动手前先查项目已有高层封装：`AppUpload`、`DetailDrawer`、`utils/feedback.js`、`useListPage.js`、`GlassButton`；有封装必须用封装 **[评审]**
2. 相同功能保持一致的尺寸、状态与反馈方式（36px 控件高度、md 按钮、pill tag、feedback.js 消息）**[评审]**
3. 不在页面 scoped 里大面积覆盖组件库内部选择器；全局视觉调整放 `tokens.css` / 全局样式层 **[可门禁：`:deep(.el-` 计数进债务基线冻结，弱信号]**

### 公共组件晋升流程

新组件先放页面/域目录（`views/<域>/components/`），满足以下条件再晋升到 `components/`：

1. 已在至少两个独立业务域复用
2. props / emits / slots 脱离原页面可理解，不依赖特定 API、Store 或路由
3. 覆盖完整状态清单：**loading / empty / disabled / error / readonly / 超长文本 / 小屏布局**
4. 在真实页面完成至少一次复用验证

**[评审]**；晋升时同步在 DESIGN.md 登记一行。

### 新页面基建采用红线

- 新服务端分页列表基于 `useListPage.js`；完整数组/树用 `useAsyncResource.js`，游标历史用 `useCursorResource.js` 或经验证的等价控制器，不为无分页接口制造分页 **[评审]**
- 新详情抽屉**必须**基于 `DetailDrawer.vue` **[评审]**
- 已晋升公共组件登记：`components/TableTools.vue`（2026-10-01，发票页首发后晋升，全站列表页推广）
- 已晋升公共组件登记：`components/FilterBar.vue`、`components/ListPageStatus.vue`（2026-10-01，发票/回款/内销三试点）。验证入口为 `tests/useListPage.test.mjs`、`tests/listPagePilots.test.mjs`、`tests/listPageComponents.test.mjs`；完整验收记录见 `docs/requirements/2026-10-01-list-filter-phase-one.md`。

## 规范实现与验收索引（2026-10-02）

本轮四阶段本地实现以 [最终验收](docs/requirements/2026-10-02-ui-convergence-acceptance.md) 和 [资源账本](docs/requirements/2026-10-02-list-resource-coverage.md) 为证据。主站为采用范围；PM、外部客户门户和登录展示页按各自界面纪律保留边界。

| 清单 | 实现入口 | 验证入口 |
| --- | --- | --- |
| 1–4 列表、查询、CRUD、筛选 | useListPage / useAsyncResource / useCursorResource / FilterBar / ListPageStatus | useListPage、listPagePilots、各域 *Resources / *ListAdoption 回归；逐项资源账本 |
| 5 弹窗/表单 | 三档 el-dialog、DetailDrawer、顶部标签与共享footer；专业长编辑器登记用途 | UI audit 尺寸/表单门禁；样例窄屏与实际 mounted 验证 |
| 6 状态 | StatusBadge、utils/status.js、域内字典 | status、badge及领域枚举边界回归 |
| 7 反馈/空态 | utils/feedback.js、EmptyState、ListPageStatus | feedback、组件及写成功读失败回归 |
| 8–9 金额/校验 | utils/money.js、utils/validators.js | money、validators及财务边界回归；精度/国际号码策略 |
| 10 分页/详情 | 真实P列表默认20/档位20、50、100；ResponsiveDescriptions观察容器宽度 | audit分页门禁；响应式列数、390px长详情验证 |
| 11 表格偏好 | useTableView、TableTools恢复默认，版本化持久化、列集交集、至少一列 | tableView、tablePreferences；浏览器显隐/密度/刷新/恢复默认 |
| 12 颜色/尺寸 | tokens.css、app.css、语义色映射、md按钮和36px筛选 | token对比度回归、控件尺寸门禁；精确例外登记 |
| 13 样例 | system/ComponentShowcase.vue，navigation.js注册；本地无业务API夹具 | 桌面/390px、Enter/Escape、焦点、失败恢复、减少动态验证 |

门禁位于 `scripts/audit_frontend_ui.py`，负例位于 `scripts/test_audit_frontend_ui.py`。分页档位/默认20、顶部标签、GlassButton合法尺寸与md、公共校验规则已受控；`scripts/ui_component_exceptions.json` 按路径、精确数量与业务理由登记紧凑按钮，数量变化即失败。`--write-baseline` 也禁止提高既有度量预算。旧债务只许下降；剩余 specialized/PM 计数须按最终报告解释，不能宣称全站零债务。

文件超过500行只作职责复核线索，不作为UI正确性指标，不为达行数机械拆分；本轮移除该UI债务度量。专业看板、任务树、打印/导入预览与完整选项集合保留各自布局和真实边界，明确限量及错误恢复；数据结构、业务计算和危险确认条件仍按领域约束。

## Login Page — Kimi Design (Dark Theme)

登录页采用独立的深色科技风设计，与内部页面的 Luxury/Utilitarian 风格区分。

### 登录页设计语言
- **背景:** 纯黑 `#0a0a0f`，Canvas 实时渲染世界地图粒子动效
- **主题:** Glass Morphism — 半透明模糊卡片，浮于地图动效之上
- **色彩:**
  - 金色: `#d4af6e` / `#a08040`（与内页 #D4941C 不同，更柔和）
  - 青色: `#00d4ff`（装饰、粒子、大洋点阵）
  - 红色: `#ff6b6b`（青岛位置标记）
  - 绿色: `#54d468` / 橙色: `#ff9f43`（目的地高亮）

### 核心 CSS 类（来自 `kimi-design.css`）
| 类名 | 用途 |
|------|------|
| `.glass-card` | 玻璃态容器：`backdrop-filter: blur(20px)`，半透明深色背景 |
| `.gold-glow` | 金色外发光：`box-shadow` 三层叠加，用于登录卡片 |
| `.tech-btn-primary` | 主按钮：引用 `--button-primary`，亮金底深墨字，hover/active 使用同色族 |
| `.tech-btn-secondary` | 次要按钮：半透明白色描边 |
| `.tech-input` | 输入框：近透明底色，聚焦时金色边框 + 光晕 |
| `.badge-cyan/gold/green/amber` | 标签徽章，对应四种目的地颜色 |

### Canvas 世界地图动效
- **组件:** `frontend/src/components/WorldMapCanvas.vue`
- **渲染内容:** 大陆点阵（land/ocean 区分着色）、经纬度网格、星空闪烁
- **粒子轨迹:** 从青岛 (120.383°E, 36.067°N) 出发，沿贝塞尔曲线飞向 4 个目的地
- **涟漪效果:** 青岛位置每 4 秒发出一次扩散圆环
- **目的地:** 北美 (cyan)、欧洲 (gold)、中东 (amber)、澳洲 (green)

### 入场动画规范
| 类名 | 效果 | 时长 |
|------|------|------|
| `.animate-fade-in` | opacity 0→1 | 600ms |
| `.animate-fade-in-left` | opacity 0→1 + translateX(-30px→0) | 800ms |
| `.animate-fade-in-right` | opacity 0→1 + translateX(30px→0) | 800ms |
| `.animate-fade-in-up` | opacity 0→1 + translateY(30px→0) | 800ms |

延迟类：`.delay-200`、`.delay-300`、`.delay-350`、`.delay-500`、`.delay-650`

以上长入场类是历史展示页模式，不用于新的业务操作页。新组件默认可见；如展示场景使用 `.will-animate`，必须提供减少动态及初始化失败时的可见兜底。当前登录页以文末 2026-09-06 航行主题记录及其后的 2026-11-11 动效升级为准。

## Decisions Log
| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-12-03 | 表头列宽下限按文字宽加 49px 估算，可排序列再加 24px | 「销量备货一览」浏览器走查发现排序图标挤掉列名。49px 含单元格内外边距及边框，`narrow_column_header` 冻结存量并阻止新增违例 |
| 2026-11-11 | 登录页在航行主题内升级动效：开场光波揭图、航线彗星与抵达脉冲、指针点亮海岸线、文案后方压暗与标签避让、登录卡受光 | 用户要求不改主题内容、把动效和呈现提升一档。原版地图是一张不动的图，入场只有 280ms 淡入，航线是每条 8 个小点；小字压在亮海岸线上难读。新增动效都落在「青岛出发、通达四个市场」这条既有叙事上，不引入新元素。评估过给背景加两团缓慢漂移的暖光，因肉眼几乎不可见却要常驻重合成整个视口而弃用 |
| 2026-10-04 | 宽表交互规范：全站 `el-table` 统一 `v-sticky-scrollbar` 悬浮横向滚动条并纳入表格硬门禁 | 长表格原生横滚条在表底不可达（要先滚到底、拖条、再滚回）；指令全局注册 + `normalize_list_tables.py` 一次铺满 + `audit_frontend_ui.py` 硬门禁防回流；列宽继续沿用 `min-width`/`max-width` 既有门禁，两者合并为宽表规范 |
| 2026-10-02 | 科技轻快按钮与操作列组件规范收口 | 主站/PM 按钮 token 对齐；link 深色语义文字、24px/触屏44px、无圆角/阴影/缩放、显式图标；新增 warning tone，静态扫描与浏览器状态验收 |
| 2026-04-29 | 统一 DESIGN.md，提取现有设计系统 | 之前设计变量分散在 App.vue 和各组件 scoped 样式中，需要集中管理 |
| 2026-04-29 | 字体 Outfit + DM Sans 已确认 | 系统已在使用，直接记录为正式方案 |
| 2026-04-29 | 语义色 Warning 复用 Gold 色系 | 系统已有实现，统一记录 |
| 2026-04-29 | 操作列按钮统一规范 | link style + `<el-icon>` 前缀图标 + 文字，无 `size` 属性；适用所有表格操作列；参考基准：CommissionBatch.vue |
| 2026-05-01 | 登录页采用 kimi 深色科技风设计 | 与内部页面差异化，营造进入平台的仪式感；Canvas 世界地图强化全球业务属性 |
| 2026-05-01 | 中性色从暖灰切换到冷灰（蓝调） | tokens.css 已落地新调色（页底 #f0f2f7、文字 #1a1a2e、表头 #fafbfe），DESIGN.md 同步对齐；列表页规范从 frontend/DESIGN.md 合并为 List Page Spec 节 |
| 2026-09-29 | 登录页地图去点阵与经纬网，改渐变光效填色 + 等高线，目标市场海岸线柔光 | 点阵与网格显碎，非目标大陆单调偏暗；目标市场要一眼可辨但不抢标题与登录卡。对比过“光墙”竖向挤出方案，因北欧碎海岸线过密、压标语而弃用 |
| 2026-07-25 | 整页 Liquid Glass 材质体系（.lg-aurora + .lg-card + --dash-glass-* 令牌） | 工作台首发，配方源自赛事大屏、色调保暖金；含命名/层叠/固定列/性能四条红线（均为当日实翻车教训）；同日推广至发票/备货/售后/物流/设计预约模块 |
| 2026-09-30 | 组件规范扩容：List Page Spec 增补筛选区/分页/三态三节，新增 Dialog & Form / Status Badge / Feedback / Format / Component Adoption 五个规范节 | 参考 Art Design Pro、vue-pure-admin、Soybean Admin、vben5、shadcn-admin 调研结论（表格之外无统一规范：筛选区 6 种写法并存、dialog 宽度 11 档、裸 ElMessage 497 处、money 格式化 4 份并存）；条目按 [门禁]/[可门禁]/[评审] 三级标注，[可门禁] 项同日扩展进 scripts/audit_frontend_ui.py（债务基线 + 白名单比对，新基线随本行文档一并提交后 check_conventions 门禁生效） |
| 2026-10-01 | 调研剩余四条目处置：工具栏右侧标配/列配置驱动/行密度写入「扩展增强项」试点规范；操作列溢出维持换行方案，不引入 dropdown 收敛 | 操作列换行已有 table-actions.css + tableActions.test.mjs 回归门禁，dropdown 仅放「更多」低频动作；筛选按钮组保持跟随字段末尾（与存量页面一致），不采用右对齐 |
| 2026-10-01 | 试点条款落地发票页：TableTools 四图标（刷新/列显示/密度/全屏）+ 列配置数组驱动渲染 + 密度三档入 tokens.css | TableTools 暂居 `views/invoice/components/`（晋升流程：回款单采用后升 `components/`）；列显隐与密度持久化于 localStorage 页面键；density 类挂在 list-table 上由 app.css 消费 token；全屏时取消 max-height |
| 2026-10-01 | 主操作按钮从页头迁入卡片内操作行（左按钮组 + 右 TableTools 四图标），TableTools 晋升全局 components/，列表页结构推广全站 | 用户决策：新建类按钮统一在列表上方、筛选项下方、与四图标同一行；页头只留标题描述。结构类（.table-card>.toolbar/.action-bar/.pager + filter-w 三档）全局化到 app.css |

## 平台公告提醒（2026-10-10）

顶部导航右侧显示公告铃铛。未读时显示红色数量角标（超过 99 显示 99+），金色光点以 3.2 秒缓慢呼吸，仅使用 opacity/transform；全部已读或无公告时保留入口并移除角标与光点。减少动态偏好关闭循环动画。

弹框沿用金色品牌与全局 token，宽度上限 900px，距视口至少 12px，最大高度为视口减 32px。桌面左侧 300px 列表、右侧正文，头尾固定、内容独立滚动；640px 以下切换为列表或详情单栏，详情提供返回列表。入口支持键盘、弹框焦点约束与关闭后回到入口。

打开弹框只加载列表；点击公告后先成功展示正文，再提交已读，服务器确认后更新条目和未读数。失败保留未读并显示重试，已读条目可重复查看。提供全部/未读筛选、分页、下一条未读、全部已读；无公告、全部已读、列表或详情失败各有对应反馈。

## 登录页背景与动效（2026-09-06）

登录页延续黑金品牌，以静态暖光、低透明度水印和品牌区中部的金色光效地图组成背景。“莱莎方舟”叠在地图上，标题左侧向后散开的金色粒子形成航行尾迹；地图止于登录卡左侧。卡片使用近不透明渐变与细金边，不对动态背景实时模糊。颜色统一引用 `tokens.css` 的 `--login-*`。

- 入场见下节「登录页动效升级（2026-11-11）」；表单无延迟，不等待装饰入场。
- 标题 7 秒缓慢浮动（横向 8px、纵向 3px）；标题即飞船，尾迹由 `components/ArkWakeCanvas.vue` 单独一层 canvas 绘制（2026-09-29 起取代 DOM 粒子），`mix-blend-mode: screen` 叠加在地图上只加光不遮挡，四周羽化无硬边：①光尾（主体）——首字后方一道沿航向拉长的渐变光晕，贴近文字最亮、向后变细消散，内含一条细亮芯；尾内是发丝级细粒子（0.3–0.75px、低透明度），沿 5 条喷口轨道喷出后先快后稳、逐渐散开，只做质感不抢眼（2026-09-29 用户反馈粒子过大过抢眼后定稿）；②航迹——记录标题真实经过的位置并以航速后退，浮动会在其上留下轻微波纹；③航道——船后两条缓缓张开的弧形边线与船前虚线航向，刻度向后流动；④远处尘埃只在船后，提供视差。模拟上限 30fps、DPR 上限 2，预热后首帧即满尾迹；减少动态模式保留一帧静态尾迹，关闭浮动与运动。
- 世界地图使用静态与动态双 canvas；静态层只在尺寸变化时重绘，不画点阵与经纬线（2026-09-29 起）：陆地为左上受光的渐变填色 + 海岸内缘微光 + 4 圈向内渐隐的等高线 + 极淡颗粒，并在五个节点处晕开暖光；目标市场（北美仅美国与加拿大、欧洲、中东、澳洲）海岸线加亮金描边与向外扩散的柔光，区域由 `GLOW_REGIONS` 粗略经纬度外壳加羽化圈定，非洲与墨西哥/加勒比由 `EXCLUDED_REGIONS` 沿边界扣除。模糊一律用 canvas shadowBlur（各引擎均支持），不用 `ctx.filter`。四条航线保留固定起点、控制点与终点，按时间推进，DPR 上限 2，帧率与航线画法见下节。青岛为主节点：核心半径 4.5px、静态光晕半径 34px，动态核心轻微呼吸、双层光圈在 3.6 秒内向外扩散（半径 10–38px）；减少动态/窄屏保留静态光晕。
- 页面隐藏时暂停；系统切换减少动态偏好即时生效；宽度小于 1024px 使用静态地图。卸载清理帧请求、ResizeObserver 和事件监听。
- 短屏允许纵向滚动，备案信息始终位于表单下方；手机输入字号 16px，密码显隐有可访问名称、焦点轮廓与 40px 点击区域。

登录页文案按能力概括，不按模块数量或菜单逐项罗列：定位“AI 驱动的企业协同平台”；价值主张“贯通业务 · 沉淀知识 · 智能协同”；能力分类“客户经营 · 产销履约 · 业绩核算 · 创意设计 · 知识洞察”。依据当前导航与已实现功能归纳，避免绑定易过时的模块数量。

地图来源：[Natural Earth 1:110m land](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_land.geojson)，[public domain 使用条款](https://www.naturalearthdata.com/about/terms-of-use/)。本地资源 `frontend/src/assets/world-land.json` 保留陆地外环、去掉完全位于南纬 60° 以南的南极多边形，经纬度取两位小数；119 个多边形、4,427 个坐标点，65,219 字节，不依赖页面运行时网络加载。原始下载 SHA-256：`9e0729ee253ca7d7a5c4ae9395fb1902264c5377c52e224d13dd85010e2835d9`。只展示海岸线，不绘制行政区界。


## 登录页动效升级（2026-11-11）

在 2026-09-06 航行主题之上只加「光」和「时间」，地图、航线、标题尾迹、文案、登录卡内容、静态背景不变。实现：`components/WorldMapCanvas.vue`（动效与生命周期）+ `components/worldMapPainter.js`（静态底图，纯 canvas 绘制、无组件状态）+ `views/auth/composables/usePointerGlow.js`（登录卡指针光）+ `views/auth/LoginPage.vue`。新增颜色在 `tokens.css` 的 `--login-rim-*` / `--login-glare*` / `--login-focus-ring` / `--login-button-sheen`。

- **开场（约 2 秒，不挡表单）**：青岛先亮起一次，光波以青岛为圆心向外扩散，经过哪里哪里的地图才显现，波前扫过的海岸线同步提亮；四条航线的彗星相继出发（各错开 110ms），到达时节点泛起一圈涟漪、该市场海岸线亮一下。静态底图只在尺寸变化时画一次（ResizeObserver 挂上后的首次回报尺寸未变，不重画），揭示靠给底图 canvas 逐帧改一条 CSS `mask-image`（同时写 `-webkit-` 前缀，旧 Chromium 只认前缀），不逐帧重画底图（底图含多次全幅模糊）。后台标签页打开时保持遮住，切到前台才播放。
- **常驻**：彗星有渐细的拖尾和发光头，四条航线各自的飞行与停顿时长不同（5.2/4.3/3.5/3.1 秒飞行 + 1.5–2.6 秒停顿），到达节奏不会变成节拍器；每 11 秒青岛再放出一道较弱的光波（首次在第 7 秒）；青岛双层光圈沿用。
- **指针**：鼠标在地图上时，附近的海岸线和陆地被提亮，像打着一支手电；地图整体朝指针反方向滑动最多 9×6px，制造地图在文案与登录卡后方的层次。位置都用与帧率无关的指数趋近；鼠标停住后手电保持亮着，循环回落到空闲帧率。只对鼠标/触控笔（`hover: hover` 且 `pointer: fine`）生效，触屏不触发。
- **光的画法**：开场光波、常驻光波、抵达脉冲、指针手电共用一张 CSS 像素分辨率的「海岸辉光」位图（全部海岸线的柔光 + 20% 陆地填色）。每盏灯只在自己的包围盒内合成：画遮罩 → `source-in` 贴辉光 → 垫到动效层最底下，所以脉冲和手电只是一小块贴图，只有光波是大面积。彗星头和闪光用一张预渲染的光斑贴图。
- **帧率与慢机器**：开场和指针移动时跟随屏幕刷新（两帧间隔不小于 12ms），其余时间 30fps；隐藏、减少动态、宽度 <1024px 时不跑循环。跳过开头 3 帧（页面启动的卡顿不算）后，出现 4 帧慢于 50ms（低于 20fps），或 12 帧平均超过 40ms（低于 25fps），即判定为慢机器：立刻显示完整地图，此后锁 30fps，关闭手电、视差和常驻光波，只保留彗星、抵达脉冲和青岛光圈。
- **文字可读性**：`WorldMapCanvas` 接收 `avoid`（返回品牌文案容器的函数），按布局位置（offset 链，不受入场位移和标题浮动影响）取每一行文案的矩形。底图在每行文案正后方被羽化擦淡约 62%（画在静态底图上，只擦文字正后方，不动动效层和尾迹，市场高亮在文字之外保持原亮度）；市场标签依次尝试下、上、右、左，仍被文字挡住时逐级外移并画一条细引线，不隐藏标签。眉标与能力分类小字加 `--login-bg` 色的文字阴影。2026-11-11 初版用过一整块椭圆 CSS 遮罩压暗文案区，因连带把北美等市场高亮压到约一半亮度而改为逐行擦淡。
- **品牌文案入场**：各行 560ms 从 12px 位移 + 6px 模糊落定，错开 60ms；标题 760ms；金色短线用 `clip-path` 从左展开；尾迹延后 420ms 亮起，像方舟启航，预热按标题的布局位置而不是入场中途的位置。标题每 9 秒扫过一道光；眉标圆点 3.2 秒缓慢呼吸。
- **登录卡**：300ms 从 `translateY(10px) scale(0.985)` 进入（表单是所有人每天要用的，不为惊艳多等）；1px 描边朝地图一侧受光，鼠标靠近（260px 内）时沿描边出现一处跟随指针的金色高光，卡面有极淡的同步光晕；输入框聚焦时图标变金、3px 光环；登录按钮按下 `scale(0.97)`，鼠标移入时扫过一道光（600ms，移出即复位）。空提交、登录失败、展会/结汇权限不足时先给出文字提示，再让卡片横向抖动 360ms。卡片保持不透明，不对动态背景做实时模糊。
- **降级**：减少动态模式下无开场、无循环、无指针效果、无抖动，入场统一 200ms 淡入，标题扫光、圆点呼吸关闭；宽度 <1024px 地图为完整静图。
- **有意的例外**：标题扫光动的是 `background-position`、开场揭示动的是 `mask-image`，都会触发重绘而非纯合成；前者只作用于标题四个字、后者只持续约 2 秒，换来的是不逐帧重画底图。
- 测试：`frontend/tests/loginMapMotion.test.mjs`（底图只画一次且首次回报不重画、开场揭示与收尾及前缀属性、后台标签页、帧率档位与鼠标停住回落、时间与刷新率无关、灯光按包围盒合成、慢机器降级、指针与触屏、标签避让与按布局取文案位置、卸载清理）。

### 登录页星空与流星（2026-12-12）

地图留白处点缀稀疏的暖金色星光，避开陆地、地名、航线节点和品牌文案。星点之间至少相隔 48px，数量随地图面积变化，最多 68 颗。标题左侧的尾迹减少粒子，光晕放缓，保留原有的航线和登录卡。

星点随底图一起显现，位置固定。地图原有的动画层只叠加亮度变化，每颗星用 6.5–13 秒独立起落，少数亮星在最亮时泛出细小星芒。慢设备仅保留较亮星点的明暗变化，窄屏和减少动态模式保留静态星点。密度、避让和降级由 `frontend/tests/loginMapMotion.test.mjs` 检查。

桌面端在开场约 4.5 秒后出现第一颗流星，之后每隔约 20–31 秒一颗，沿三条不同的直线斜掠过地图，约 1.3–1.6 秒内淡出。轨迹与品牌文案相交时会自动缩短，在文字前淡出。流星与弧形航线共用动画循环，切到后台时暂停。窄屏和减少动态模式保留静态地图和星点，不播放流星。

## 客户门户独立界面（2026-10-23）

`frontend-portal` 保留暖白/墨色/品牌金、现有产品图片与衬线展示标题，颜色集中在自己的 tokens.css。正文 15px，支持信息通常至少 13px；窄屏输入 16px。申请与激活沿用同一表单语法。缺货以文字、虚线与删除线表达，不靠整块降透明；频繁选品不做延迟入场。普通摘要用轻阴影，弹窗保留浮层阴影。核对页标题不宣称未完成的费用确认，对比只省略双方都空的地址字段，必须保留清空事实。详见 [门户检查记录](docs/reports/2026-10-23-portal-oil-ui.md)。

## 订单发票与出库操作（2026-10-23）

- 列表及详情的 `total_amount` 展示为“应付合计”，编辑汇总和页脚的 `baseAmount` 明确标注“不含手续费”。币种随每行显示，不使用固定 USD 表头代表混合币种；名称调整不改变金额计算或预售账面口径。
- 订单概览默认紧凑，提供展开、收起并记忆浏览器偏好。紧凑模式为统计卡的特例，保留图标、渐变、水印、数字及统计口径；不加入模式切换动画。创建时间默认隐藏，保留用户已保存的列设置。
- 发票列表按 2026-11-06 用户指定布局，以单列字段为主：发票号、客户、型号/数量、订单金额（GMV）、应付合计、已回款、订单/小满状态，加操作。发票号 14px / 600，紧跟复制图标；第二行显示类型标签及括号日期。型号/数量为明细行数（含配件）/累计件数。两种金额分别单行，正文 13px。业务状态与小满同步上下显示，其余字段不再采用四组双行；正式来源、对比状态默认隐藏，创建人/时间保留原显隐偏好与格式。1920 普通窗口可见全部默认列，较窄窗口保留表内横滚，不因宽度隐藏指定字段。
- 已回款与应付按显示的两位金额比较：相等用正常主文字色/400，超额用 `--color-warning-text` / 700，不足用 `--tag-danger-text` / 700。缺失或不可核验时显示“待核验”，不得当作零回款或使用手填预付款替代。当前新增累计数量和已回款为 UI 预览字段，正式接入须补充有权限和有效性核验的列表读模型。
- 页面沿用主布局留白，单元格横向留白仅由 `.cell` 承担，三档密度继续有效，全屏使用不透明底色。2026-11-06 用户最终选择保留带横线版：订单之间使用 `1px solid var(--border-hover)` 分隔，贯通普通与固定列；保留竖向列线和表头分隔。长单号与额外动作允许自然增高，复制使用共享剪贴板工具并提供成功/失败反馈。
- 零进度不等于流程进行中：结合当前关联单据显示未开始、生成中、待生效、待检验、待核对、已完成；已确认数量和进度算法保持原契约。历史取消批次及撤销回款不阻碍当前完成态，快照明确标识。
- 列表优先保留编辑、同步及当前业务主动作；删除放在更多菜单的分隔区。Element Plus DropdownItem 为 Fragment，权限指令放在真实元素包装上。多动作行允许安全换行，不强制单行隐藏操作。
- 出库页保留快捷打印；更多菜单提供打印预览、Word 下载。预览仍取同一打印资料并在打印前二次核验。预览窗最大 960px，受视口减 24px 限制；A4 单据格式与脱敏保持原样。
- 库存简表保留产品、需要、可用、缺口、状态和同步时间，实存与不可用数量放在行展开区域。未知数量始终保留为“—／待核对”。预售结算按本批商品、结算确认、历史记录分组；活动或待确认结算自动展开历史记录，不隐藏恢复入口。


## 发货检验看板：信息优先（2026-10-29）

`/shipping/board` 保留仓库远距离阅读的独立深色体系与 1920×1080 等比布局，颜色继续引用 `tokens.css` 的 `--qc-*`，不套用主站浅色统计卡规范。

- 待检区以单号、已等待时间和检验工作量为主。行使用细分隔线，新签只保留低强度底色；新签 / 等级 / 详检标签与超时、大单语义色保留，不再叠加行发光、侧边条或随机头像色。
- 顶部统计平铺展示原有数字及新签 / S / A 分项；取消待检分布环、产品分段条与大装饰图标。行内等待条及工作量小格改为直接读数，仍保留等待分级颜色、明细行数、件数和大单阈值。
- 今日四项指标继续使用原数据与格式，完成率改为文字百分比，计算仍为 `今日完成 /（今日完成＋当前待检）`；七天趋势的数据、系列与口径保持原样。
- 强化单号和数字，表头使用次级正文色并跟随数字列对齐；为单号分配更多宽度。长单号和业务员姓名省略时提供完整 title，客户信息继续脱敏；顶部大数字仅调整字号，不缩写或改变总量。
- 待检行取消轮播入场与新签行持续发光。30 秒刷新、10 秒普通单轮播、优先单置顶、20 秒新签提醒及其提示音 / 去重 / 关闭行为保持原规则。提醒弹框与七天图表的视觉重设计不在本轮范围。


## 列表条件回显与快捷导航试点（2026-10-29）

- 出库列表 `/shipping/outbound` 复用 `FilterBar` 的摘要插槽和 `useListPage`：只在明确查询后展示“当前查询”，使用紧凑的可移除文字条件；空条件不占一行。颜色、边框和焦点使用现有 token，不增加统计卡、动效或新组件库。
- 输入草稿与生效条件保持独立。分页、刷新与排序使用生效条件；移除一项立即查询并回第一页，保留其他未提交输入，未提交内容不会进入请求或地址。重置恢复空条件。
- 已提交筛选、分页、每页数量和排序写入 URL，刷新、链接打开、浏览器前进后退按地址恢复；现有页签记录完整地址并携带条件返回。裸菜单入口恢复无筛选视图。问题单深链接继续优先使用自身条件。非法枚举、日期、分页和排序不进入请求。排序同时显示在条件摘要，隐藏排序列时仍可读且可清除；重新显示该列后同步表头方向，不额外查询。
- 顶栏“搜索页面”及 `Ctrl/⌘ + K` 打开快捷导航，只检索当前可访问页面名称和分组；支持方向键、Home/End、Enter、Esc 与关闭后焦点恢复。编辑器输入法组合、重复按键以及其他已打开的对话框不被快捷键打断。
- 快捷面板与侧栏共用 `navigation.js` 和现有权限判断，取路由、菜单、分组权限的交集；权限撤销立即过滤，点击前重新核对。外部页面标明“新窗口”。窄屏入口收为图标，面板沿用 Element Plus 并显式限制最大宽度为视口减 24px，确保窄屏关闭按钮可见。
- 本轮只在出库列表试点条件回显与恢复；不新增偏好存储、业务接口或第二套导航配置。继续使用 Vue 3 / Element Plus 和现有设计体系。


## 目标设置与绩效看板：范围和编辑状态（2026-10-29）

- 目标设置按当前周期展示人员年度/季度/月度及战队指标；已绑定账号的未设目标成员可录入，未绑定成员注明原因。草稿与生效状态分开表达：保存写入当前周期，设为看板生效周期会替换原生效周期；归档周期保持只读。
- 草稿在周期、战队指标或离页切换时提供取消、放弃、保存后继续；人员在同一周期切粒度/指标保留按槽位暂存的修改。写入期间等待完成，不能用“放弃修改”暗示撤回已发出的写请求。校验保持原规则与非强制边界，仅以短摘要加差异定位呈现。
- 人员/战队目标表固定首列与表头，在表内横向滚动；保存栏保持可达。窄屏不铺开全部错误姓名，详细差异按需展开。
- 看板顶部明确对象、完整年月/季度和统计截止；明细默认继承对象及期间。全员分析沿用有年度目标人员口径；独立调整明细后明确标识范围并可恢复。全员/本队对比单独标明权限内对比范围，不误称为上方所选战队合计；角色与对象选项以既有服务端权限为边界。
- 四指标保留完成/目标/完成率及时间差；时间进度图按需展开，累积与单期共用一个趋势区域切换，战队成员明细按需展开。窄屏战队图隐藏密集横轴刻度，保留条尾读数与完整提示，不改变数据。
- 无生效周期、读取失败、真实空结果分别表达；没有有效汇总数据时不显示“无需冲刺”。金额、人数、完成率和时间进度计算仍由后端定义；前端 API 仅将比例转换成既有组件所需的百分数单位。


### 信息层级与查找收尾（2026-10-29）

- 指标数字明确标注完成率；零目标保留数字 0，未设目标与暂不可计算分别表达。完成率与时间进度、上期的差异用百分点说明方向，不叠加“落后”和负号；指标与工作日口径集中在可展开说明内。
- 人员查找只定位姓名或战队，不改变全队小计、校验范围或全部草稿的保存范围。存在查找时明确保存包含范围外修改；回到差异行时先恢复完整人员表并聚焦输入。
- 合计差异为可保存的提醒，使用提示色；非数字、负数等无效输入保持错误状态并阻止保存。两种状态不能混为一类。
- 空冲刺提醒仅表示暂无提示；目标缺失、进度未知、尚无工作日进度或指标数据不完整分别表达，不据空数组宣称全部可达标。提醒过多时按原顺序先显示三项，余项按需展开。
- 排序表头提供键盘按钮及方向语义；趋势图图例可横向翻阅、日期标签避免重叠，保留所有原数据系列与完整提示；触屏控件使用至少 44px 点击高度。

## 客户流失态势：业务页内的沉浸展示层（2026-11-13）

客户跟进统计看板的「客户流失态势」是业务页里唯一允许的三维展示层，规格见 `docs/requirements/2026-11-13-followup-churn-ship/README.md`。例外只限沉浸层本身，不外推到其他业务页：

- **入口分层**：看板内只放 2D 甲板缩略卡（SVG，不加载三维库），标注「当前快照，不随时间范围变化」。点卡片才进入 teleport 到 body 的全屏沉浸层，并在此时动态加载 three.js（`three@0.170.0`，精确版本）。这是对第 21 行「不自动引入动画库」的登记例外。
- **装饰动效**：只限沉浸层内的环境氛围——海面起伏（含船首推浪、船尾尾迹的白沫流动）、雷达旋转、浮标随浪摆动、镜头呼吸（约 ±2.5° 的极慢环绕），均无数据含义；帧率上限 30、渲染分辨率上限 1.5 倍、不可见即停，系统减少动态时全部关闭。船体摇摆、倾斜不做。
- **建模与质感**（2026-11-13 亮哥要求不用贴图）：表面一律几何与着色器代码实现，不用图片贴图，也不用画布生成的纹理贴图。船体按横截面放样（V 形底、外飘船首、方尾，三段顶点色涂装 + 清漆）；集装箱为实体几何——梯形截面瓦楞侧板与端板、角柱、上下边梁、顶板加强筋、八个角件、门端双门板 + 锁杆 + 把手 + 铰链，底部接触暗部写在顶点颜色里，磨损感靠每箱粗糙度 / 清漆参数差异；驾驶楼窗户为实体窗格（部分亮灯）。海面与天空为着色器。唯一例外是文字：船名与货箱「跟 / 单」标记仍用画布绘字（着色器内画字形不现实）。PBR 材质 + 物理天空环境反射 + 低角度暖色斜阳 + 冷色逆光 + ACES 色调映射；镜头后期（着色器）：环境光遮蔽 GTAO → 泛光（只溢出 HDR 高光）→ 分离调色 / S 曲线 / 移轴景深 / 暗角 / 细颗粒 → SMAA；画质分三档（2026-11-16，起因：集显上高档单帧约 30ms 导致卡顿）——高：2 倍分辨率 + 4096 阴影 + AO + 泛光；标准：1.25 倍 + 2048 阴影 + 泛光，无 AO；省电：1 倍 + 1024 阴影，无 AO / 泛光 / 移轴 / SMAA。默认「自动」：开场在标准档同步实测十几帧显卡耗时直接选档（标准档 < 9ms 上高，> 26ms 降省电），之后每约 2 秒抽测一帧，连续中位数 > 30ms 再降一档；不用帧间隔判断（后台标签、切窗口会被浏览器限帧，误判成卡）。全屏页右上角可手动选档，选择记在本机。稳固箱垛合并为每种漆面一次绘制；阴影 4096 且只罩住整船。
- **浮层材质**：沉浸层内的客户卡、侧栏、浮签、时间条一律实色底，不用 backdrop-filter（动态画面上的实时模糊会逐帧重采样）。
- **配色**：本功能使用取自 LESHINE logo 的品牌绿主题（`--churn-brand*`：翡翠绿主色、深绿、玫瑰粉描边），覆盖三维场景与沉浸层内的按钮、选中态、推演水印；平台其余页面仍以金色为主色，看板内的「进入全屏」按钮沿用平台样式。三档风险色（稳固偏绿灰 / 预警琥珀 / 临界红）表达业务含义，不随主题改。
- **颜色**：三维材质不能用带透明度的语义色，`tokens.css` 新增一组 `--churn-*` 实色（稳固 / 预警 / 临界 / 已落海箱体与海、天、船体、甲板），运行时读变量传给材质。三档风险同时用颜色、位置（离船舷距离）和形态（临界箱探出舷外）表达，不只靠颜色。
- **降级**：无 WebGL、系统减少动态或窄屏（< 768px）时，沉浸层改用同一套布局的 2D 甲板图，功能不缺。
- **生命周期**：页面在路由级 KeepAlive 里；切换页签、路由或页面不可见时停止渲染循环，关闭沉浸层时释放几何体、材质与渲染器。
