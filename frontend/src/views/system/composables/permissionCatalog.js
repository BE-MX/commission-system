/**
 * 权限目录元数据 — 角色权限矩阵与用户权限预览的单一前端展示源。
 *
 * 约定：
 * - 所有权限 code、action、kind 仍以后端 seed_role_permissions（app/auth/service.py）为准；
 * - 本文件只负责把 132 个权限前缀整理为与侧边栏一致的 12 个业务域、标准中文模块名、
 *   父子层级关系与简明专项标签，避免裸英文前缀和“其他”大杂烩。
 */

/** 前缀 → 中文模块名（矩阵行头；覆盖后端全部活跃权限前缀） */
export const PREFIX_LABELS = {
  // ── 客户与私海经营 ──
  customer: '统一客户档案',
  customer_profile: '客户档案修订',
  customer_dedup: '客户查重接口',
  client_desk: '私海助理',
  customer_pcw: '私海客户工作台',
  customer_radar: '客户经营雷达',
  customer_opportunity: '客户机会台',
  customer_campaign: '客户营销活动',
  sales_automation: '智能获客',
  public_reactivation: '公海激活工作台',
  mail_outreach: '客户邮件触达',
  alibaba_feed: '阿里 TM 资料',
  product_sales: '产品风向标 · 选品',
  product_sales_trend: '趋势与备货',

  // ── 客户下单门户 ──
  portal_order: '客户下单请求',
  portal_access: '客户门户授权',
  portal_mapping: '客户产品映射',
  portal_site: '门户站点与目录',

  // ── 外贸订单与财务 ──
  invoice: '订单发票',
  invoice_shipping: '订单物流单',
  invoice_declaration: '订单申报单',
  invoice_price: '价格与产品配置',
  invoice_okki: 'OKKI 推单设置',
  invoice_repair: '回款日期修复',
  invoice_private_filter: '发票私海筛选',
  receipt: '订单回款单',
  shipment: '订单发货结算',
  sales_return: '外贸退货单',
  sales_return_receiving: '退货收货检验',
  cross_border: '跨境申报核对',
  fx_settlement: '结汇决策助手',
  order_intelligence: '订单经营决策台',
  perf_goal: '绩效目标与战报',
  battle_report: '临时战报',
  festival: '采购节看板',
  festival_order: '采购节订单明细',
  commerce_migration: '交易历史承接',
  commerce_transition: '交易试点配置',
  commerce_shadow: '交易双路线核对',

  // ── 内贸业务与经营 ──
  domestic: '内贸订单',
  domestic_customer: '内贸客户全量操作',
  domestic_report: '内贸代报工',
  domestic_skip: '内贸异常跳过',
  domestic_quantity_report: '数量报工模式',
  domestic_unit_report: '逐件扫码模式',
  domestic_followup: '内贸客户跟进',
  domestic_decision: '内贸经营决策台',
  domestic_decision_finance: '充值与资金分析',
  domestic_decision_action: '内部行动记录',
  domestic_decision_report: '经营简报与导出',

  // ── 售后与物流发货 ──
  aftersales: '客户售后单',
  aftersales_analytics: '售后分析',
  tracking: '物流跟踪',
  tracking_calculator: '运费计算工具',
  shipping_inspection: '发货检验',
  shipping_station: '共用手机发货质检',

  // ── 备货、仓储与生产 ──
  stock: '销量备货一览',
  stock_daily: '安全库存日报',
  catalog: '本地产品与 SKU',
  inventory: '本地成品库存账',
  factory_inbound: '工厂到货入库',
  semifinished: '半成品与库存',
  production: '生产订单',
  production_product: '生产产品管理',
  production_dashboard: '生产看板',
  production_route: '工序路线',
  colorwork: '库存色块图',
  colorwork_download: '库存色块图 · 直接下载',
  colorwork_edit: '库存色块图 · 实时修改',
  colorwork_master: '库存色块图 · 原始文件',

  // ── 小程序端 ──
  mini_export: '外贸报工',
  mini_domestic: '内贸报工',
  mini_lookup: '订单速查',
  mini_shipping: '出库检验',

  // ── 展会与名片营销 ──
  expo: 'AI 试戴 · 发型库与设备',
  expo_hair_color: '试戴发色库',
  expo_scene: '场景示意图',
  expo_script: '话术卡库',
  expo_lead: '展会线索台',
  expo_store: '试戴门店管理',
  card: '名片管家',

  // ── 设计、素材与色彩 ──
  design: '设计预约',
  design_customer: '设计预约客户',
  design_gantt: '排期甘特图',
  design_my: '我的预约',
  design_stats: '设计统计',
  design_image: 'AI 生图工作台',
  ai_chat: 'AI 方案对话',
  customer_image: '客户产品效果图',
  customer_media: '客户拍摄素材审核',
  customer_media_portal: '客户素材门户预览',
  customer_media_account: '客户素材门户账号',
  asset: '素材库',
  asset_favorites: '我的收藏',
  asset_stats: '下载统计',
  color: '色板数据库',
  color_blend: '混合色管理',
  color_trend: '色彩趋势',
  color_library: '色板库（公库/私库）',

  // ── 洞见、知识与协作 ──
  insight: '行业情报速览',
  insight_library: '情报采集库',
  insight_daily: '行业情报日报',
  insight_ai_tools: 'AI 工具速递',
  insight_case: '业务员案例库',
  insight_minutes: '周会纪要',
  project_radar: '项目雷达',
  training: '培训速递',
  knowledge: '企业知识库',
  knowledge_ai: '知识库 AI 优化',
  knowledge_disclosure: '知识对客口径',
  announcement: '公告管理',
  task: '任务中心',
  inkboard: 'Kindle 看板',

  // ── 人员、提成与薪资 ──
  employee: '员工属性',
  supervisor: '主管关系',
  commission: '提成批次',
  commission_my: '我的提成',
  payment: '回款同步',
  salary: '薪资计算',

  // ── 系统、报表与集成 ──
  user: '用户管理',
  role: '角色权限',
  dict: '基础字典',
  report: '报表中心',
  governance: '数据概念治理',
  governance_graph: '全景关系图',
  governance_log: '变更历史',
  ai: 'AI 接入管理',
  agent_runtime: 'AI Agent 任务中心',
  operations: '运行与自动化中心',
  devlog: '方舟开发动态',
  sales_monid_spend: 'Monid 费用统计',
  external_binding: '外部账号绑定',
  whatsapp: 'WhatsApp 同步',
  whatsapp_translation: 'WhatsApp 实时翻译',
  whatsapp_reply: 'WhatsApp 话术助手',
  dingtalk: '钉钉集成与日报',
  mcp: 'MCP Agent 凭证',
  integration: '外部站点接入凭证',
}

/**
 * 子模块 → 父模块前缀（矩阵树状缩进与折叠挂载）。
 * 仅登记归属明确的同域子页/子能力，避免主列表过于扁平。
 */
export const PAGE_PARENTS = {
  // 客户与私海经营
  customer_profile: 'customer',
  customer_dedup: 'customer',
  product_sales_trend: 'product_sales',
  // 外贸订单与财务
  invoice_shipping: 'invoice',
  invoice_declaration: 'invoice',
  invoice_price: 'invoice',
  invoice_okki: 'invoice',
  invoice_repair: 'invoice',
  invoice_private_filter: 'invoice',
  sales_return_receiving: 'sales_return',
  festival_order: 'festival',
  // 内贸业务与经营
  domestic_customer: 'domestic',
  domestic_report: 'domestic',
  domestic_skip: 'domestic',
  domestic_quantity_report: 'domestic',
  domestic_unit_report: 'domestic',
  domestic_decision_finance: 'domestic_decision',
  domestic_decision_action: 'domestic_decision',
  domestic_decision_report: 'domestic_decision',
  // 售后与物流发货
  aftersales_analytics: 'aftersales',
  tracking_calculator: 'tracking',
  shipping_station: 'shipping_inspection',
  // 备货、仓储与生产
  stock_daily: 'stock',
  production_product: 'production',
  production_dashboard: 'production',
  production_route: 'production',
  colorwork_download: 'colorwork',
  colorwork_edit: 'colorwork',
  colorwork_master: 'colorwork',
  // 展会与名片营销
  expo_hair_color: 'expo',
  expo_scene: 'expo',
  expo_script: 'expo',
  expo_lead: 'expo',
  expo_store: 'expo',
  // 设计、素材与色彩
  design_customer: 'design',
  design_gantt: 'design',
  design_my: 'design',
  design_stats: 'design',
  customer_media_portal: 'customer_media',
  customer_media_account: 'customer_media',
  asset_favorites: 'asset',
  asset_stats: 'asset',
  color_blend: 'color',
  color_trend: 'color',
  color_library: 'color',
  // 洞见、知识与协作
  insight_library: 'insight',
  insight_daily: 'insight',
  insight_ai_tools: 'insight',
  insight_case: 'insight',
  insight_minutes: 'insight',
  knowledge_ai: 'knowledge',
  knowledge_disclosure: 'knowledge',
  // 人员、提成与薪资
  commission_my: 'commission',
  // 系统、报表与集成
  governance_graph: 'governance',
  governance_log: 'governance',
  whatsapp_translation: 'whatsapp',
  whatsapp_reply: 'whatsapp',
}

/**
 * 12 个业务域分组（对齐侧边栏导航结构，供左侧分类栏与矩阵分组共用）。
 */
export const PERMISSION_GROUPS = [
  {
    key: 'customer_ops',
    label: '客户与私海经营',
    shortLabel: '客户经营',
    prefixes: [
      'customer', 'customer_profile', 'customer_dedup',
      'client_desk', 'customer_pcw', 'customer_radar',
      'customer_opportunity', 'customer_campaign',
      'sales_automation', 'public_reactivation', 'mail_outreach',
      'alibaba_feed', 'product_sales', 'product_sales_trend',
    ],
  },
  {
    key: 'customer_portal',
    label: '客户下单门户',
    shortLabel: '下单门户',
    prefixes: ['portal_order', 'portal_access', 'portal_mapping', 'portal_site'],
  },
  {
    key: 'trade_orders',
    label: '外贸订单与财务',
    shortLabel: '外贸订单',
    prefixes: [
      'invoice', 'invoice_shipping', 'invoice_declaration', 'invoice_price', 'invoice_okki', 'invoice_repair', 'invoice_private_filter',
      'receipt', 'shipment', 'sales_return', 'sales_return_receiving',
      'cross_border', 'fx_settlement', 'order_intelligence',
      'perf_goal', 'battle_report', 'festival', 'festival_order',
      'commerce_migration', 'commerce_transition', 'commerce_shadow',
    ],
  },
  {
    key: 'domestic_business',
    label: '内贸业务与经营',
    shortLabel: '内贸业务',
    prefixes: [
      'domestic', 'domestic_customer', 'domestic_report', 'domestic_skip',
      'domestic_quantity_report', 'domestic_unit_report',
      'domestic_followup',
      'domestic_decision', 'domestic_decision_finance', 'domestic_decision_action', 'domestic_decision_report',
    ],
  },
  {
    key: 'aftersales_logistics',
    label: '售后与物流发货',
    shortLabel: '售后物流',
    prefixes: [
      'aftersales', 'aftersales_analytics',
      'tracking', 'tracking_calculator',
      'shipping_inspection', 'shipping_station',
    ],
  },
  {
    key: 'supply_production',
    label: '备货、仓储与生产',
    shortLabel: '备货生产',
    prefixes: [
      'stock', 'stock_daily',
      'catalog', 'inventory', 'factory_inbound', 'semifinished',
      'production', 'production_product', 'production_dashboard', 'production_route',
      'colorwork_download', 'colorwork_edit', 'colorwork_master',
    ],
  },
  {
    key: 'miniprogram',
    label: '小程序端',
    shortLabel: '小程序',
    prefixes: ['mini_export', 'mini_domestic', 'mini_lookup', 'mini_shipping'],
  },
  {
    key: 'expo_marketing',
    label: '展会与名片营销',
    shortLabel: '展会营销',
    prefixes: ['expo', 'expo_hair_color', 'expo_scene', 'expo_script', 'expo_lead', 'expo_store', 'card'],
  },
  {
    key: 'design_creative',
    label: '设计、素材与色彩',
    shortLabel: '设计素材',
    prefixes: [
      'design', 'design_customer', 'design_gantt', 'design_my', 'design_stats',
      'design_image', 'ai_chat', 'customer_image',
      'customer_media', 'customer_media_portal', 'customer_media_account',
      'asset', 'asset_favorites', 'asset_stats',
      'color', 'color_blend', 'color_trend', 'color_library',
    ],
  },
  {
    key: 'insight_collab',
    label: '洞见、知识与协作',
    shortLabel: '洞见协作',
    prefixes: [
      'insight', 'insight_library', 'insight_daily', 'insight_ai_tools', 'insight_case', 'insight_minutes',
      'project_radar', 'training',
      'knowledge', 'knowledge_ai', 'knowledge_disclosure',
      'announcement', 'task', 'inkboard',
    ],
  },
  {
    key: 'people_finance',
    label: '人员、提成与薪资',
    shortLabel: '人员提成',
    prefixes: ['employee', 'supervisor', 'commission', 'commission_my', 'payment', 'salary'],
  },
  {
    key: 'system_ops',
    label: '系统、报表与集成',
    shortLabel: '系统集成',
    prefixes: [
      'user', 'role', 'dict', 'report',
      'governance', 'governance_graph', 'governance_log',
      'ai', 'agent_runtime', 'operations', 'devlog', 'sales_monid_spend',
      'external_binding', 'whatsapp', 'whatsapp_translation', 'whatsapp_reply',
      'dingtalk', 'mcp', 'integration',
    ],
  },
]

export const MATRIX_COLUMNS = [
  { key: 'view', label: '查看' },
  { key: 'edit', label: '编辑' },
  { key: 'del', label: '删除' },
  { key: 'admin', label: '管理' },
]

export const KIND_LABELS = {
  data: '数据范围',
  page: '页面',
  action: '专项',
}

export const ACTION_LABELS = {
  read: '查看',
  write: '编辑',
  delete: '删除',
  admin: '管理',
  manage: '管理',
  read_all: '查看全部',
  self_read: '仅本人',
  inspection_read_all: '查看全部验货单',
  internal_read: '内部经营报告',
  daily_report: '物流日报',
  sync: '同步',
  review: '审核',
  audit: '审批',
  print: '打印',
  recharge: '充值',
  invoke: 'Agent 调用',
  design: '报表设计',
  import: '导入询盘',
  coordinate: '协作交接',
  manage_dnc: '禁联设置',
  confirm_material_risk: '重大风险确认',
  confirm_without_order: '无单确认成交',
  worker: '发信引擎',
}

/** 少数同 action 名但在不同模块语义不同的精确短标签 */
export const CODE_ACTION_LABELS = {
  'ai:invoke': 'AI 调用',
  'sales_automation:invoke': 'Agent 获客调用',
  'shipping_inspection:read_all': '全部出库单',
  'shipping_inspection:inspection_read_all': '全部验货单',
  'knowledge:review': '审批',
  'knowledge_disclosure:review': '审批',
}

/** 判定是否为数据范围权限（视觉上用蓝色范围徽章区分高影响读范围） */
export function isDataScopePerm(perm) {
  if (!perm) return false
  if (perm.kind === 'data') return true
  const action = perm.code?.split(':')[1] || perm.action
  return action === 'read_all' || action === 'self_read' || action === 'inspection_read_all'
}

/** 专项/数据范围 chip 短标题 */
export function specialChipLabel(perm) {
  if (!perm) return ''
  if (CODE_ACTION_LABELS[perm.code]) return CODE_ACTION_LABELS[perm.code]
  const action = perm.code?.split(':')[1] || perm.action
  return ACTION_LABELS[action] || perm.label || '专项操作'
}

/** 权限完整展示名（用于变更确认、搜索命中与反查提示） */
export function formatPermissionSummary(perm) {
  if (!perm) return ''
  const prefix = perm.code?.split(':')[0] || ''
  const moduleName = PREFIX_LABELS[prefix] || prefix
  const label = (perm.label || '').trim()
  if (!label) return `${moduleName} · ${specialChipLabel(perm)}`
  if (label.includes(moduleName)) return label
  return `${moduleName} · ${label}`
}
