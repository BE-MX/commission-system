/**
 * 业务域 API client 集合。
 *
 * 所有 API 模块应从此处导入 client,不要自建 axios 实例,
 * 以保证 token 注入、loading、401 跳转、错误提示等行为一致。
 *
 * 注意: authClient 不在此处提供 — 登录/刷新有特殊语义
 * (401 不能跳转、需要 withCredentials),独立维护在 @/api/auth.js。
 */
import { createApiClient } from './request'
import { getInviteAuthorization } from '@/views/customer-image/inviteSession'
import {
  getRetailTryOnAuthorization,
  isRetailTryOnPage,
} from '@/views/expo/retailTryOnSession'

export const v1Client = createApiClient({ baseURL: '/api/v1' })
export const inkboardClient = createApiClient({ baseURL: '/api/inkboard' })
export const designClient = createApiClient({ baseURL: '/api/design' })
export const receiptClient = createApiClient({ baseURL: '/api/receipts', timeout: 300000 })
export const salesReturnClient = createApiClient({ baseURL: '/api/sales-returns', timeout: 60000 })
export const invoiceClient = createApiClient({ baseURL: '/api/invoice' })
export const invoiceShippingClient = createApiClient({ baseURL: '/api/invoice-shipping' })
export const aiClient = createApiClient({ baseURL: '/api/ai', timeout: 300000 })
export const aiGatewayClient = createApiClient({ baseURL: '/api/ai-gateway/admin', timeout: 30000 })
export const insightClient = createApiClient({ baseURL: '/api/insight', timeout: 90000 })
export const projectRadarClient = createApiClient({ baseURL: '/api/project-radar', timeout: 90000 })
export const projectRadarPublicClient = createApiClient({ baseURL: '/api/project-radar', timeout: 30000, redirectOnUnauthorized: false })
export const customerHubClient = createApiClient({ baseURL: '/api/customer-hub', timeout: 90000 })
export const factoryInboundClient = createApiClient({ baseURL: '/api/factory-inbound', timeout: 45000 })
export const stockClient = createApiClient({ baseURL: '/api/stock', timeout: 90000 })
export const semifinishedClient = createApiClient({ baseURL: '/api/semifinished', timeout: 90000 })
export const systemClient = createApiClient({ baseURL: '/api/system', timeout: 30000 })
export const assetClient = createApiClient({ baseURL: '/api/assets', timeout: 120000 })
export const colorClient = createApiClient({ baseURL: '/api/color', timeout: 120000 })
export const reportClient = createApiClient({ baseURL: '/api/report', timeout: 30000 })
export const productionClient = createApiClient({ baseURL: '/api/production', timeout: 60000 })
export const governanceClient = createApiClient({ baseURL: '/api/governance', timeout: 30000 })
export const whatsappClient = createApiClient({ baseURL: '/api/whatsapp', timeout: 60000 })
export const whatsappTranslationClient = createApiClient({
  baseURL: '/api/whatsapp-translation',
  timeout: 30000,
})
export const expoClient = createApiClient({
  baseURL: '/api/expo',
  timeout: 300000,
  // Undefined deliberately means "use the normal Ark bearer" in request.js.
  // A retail page gets its own narrow grant and a separate API prefix.
  getAuthorization: () => isRetailTryOnPage() ? getRetailTryOnAuthorization() : undefined,
  getBaseURL: () => isRetailTryOnPage() ? '/api/expo/retail' : '/api/expo',
})
export const aftersalesClient = createApiClient({ baseURL: '/api/aftersales', timeout: 300000 })
export const adminClient = createApiClient({ baseURL: '/api/auth', timeout: 30000 }) // 用户/角色/绑定等管理端点（登录语义仍走 auth.js）
export const publicStockClient = createApiClient({ baseURL: '/api/public/stock', timeout: 30000 }) // 对外库存查询（无登录，全公开）
export const trainingClient = createApiClient({ baseURL: '/api/training', timeout: 30000 }) // 培训速递（AI 提炼单独放长超时）
export const taskClient = createApiClient({ baseURL: '/api/task', timeout: 60000 })
export const dashboardClient = createApiClient({ baseURL: '/api/dashboard', timeout: 15000 }) // 工作台布局配置
export const domesticClient = createApiClient({ baseURL: '/api/domestic', timeout: 60000 }) // 内贸订单（图片上传放宽超时）
export const domesticDecisionClient = createApiClient({ baseURL: '/api/domestic-decision', timeout: 90000 })
export const domesticFollowupClient = createApiClient({ baseURL: '/api/domestic-followup', timeout: 60000 }) // 内贸客户跟进（截图上传放宽超时）
export const shippingClient = createApiClient({ baseURL: '/api/shipping-inspection', timeout: 60000 }) // 发货检验（出库单打印/验货单）
export const cardClient = createApiClient({ baseURL: '/api/card', timeout: 60000 }) // 名片管家（业务员电子名片）
export const designImageClient = createApiClient({ baseURL: '/api/design-image', timeout: 300000 })
export const customerImageClient = createApiClient({
  baseURL: '/api/customer-image',
  timeout: 120000,
})
export const customerImagePublicClient = createApiClient({
  baseURL: '/api/customer-image/public',
  timeout: 120000,
  getAuthorization: getInviteAuthorization,
  redirectOnUnauthorized: false,
})
export const aiChatClient = createApiClient({ baseURL: '/api/ai-chat', timeout: 120000 })
export const salaryClient = createApiClient({ baseURL: '/api/salary', timeout: 60000 }) // 薪资计算（批量算薪/导出放宽超时）
export const publicReactivationClient = createApiClient({ baseURL: '/api/public-reactivation', timeout: 30000 }) // 公海激活工作台：人工七轮序列
export const salesAutomationClient = createApiClient({ baseURL: '/api/sales-automation', timeout: 30000 }) // 搜索由Agent异步执行，HTTP只提交任务与结果
export const knowledgeClient = createApiClient({ baseURL: '/api/knowledge', timeout: 30000 })
export const announcementClient = createApiClient({ baseURL: '/api/announcements', timeout: 30000 })
export const mcpClient = createApiClient({ baseURL: '/api/mcp', timeout: 30000 })
export const integrationClient = createApiClient({ baseURL: '/api/integrations/admin', timeout: 30000 })
export const festivalClient = createApiClient({ baseURL: '/api/festival', timeout: 30000 })
export const battleReportClient = createApiClient({ baseURL: '/api/battle-reports', timeout: 30000 })
export const orderIntelligenceClient = createApiClient({ baseURL: '/api/order-intelligence', timeout: 120000 })
export const productSalesClient = createApiClient({ baseURL: '/api/product-sales', timeout: 120000 })
export const operationsClient = createApiClient({ baseURL: '/api/operations', timeout: 15000 })
export const fxSettlementClient = createApiClient({ baseURL: '/api/fx-settlement', timeout: 150000 })
export const dingtalkClient = createApiClient({ baseURL: '/api/dingtalk', timeout: 120000 })
export const agentRuntimeClient = createApiClient({ baseURL: '/api/agent-runtime', timeout: 30000 })
export const customerMediaClient = createApiClient({
  baseURL: import.meta.env.VITE_CUSTOMER_MEDIA_API_BASE || '/api/customer-media',
  timeout: 120000,
})
export const mailOutreachClient = createApiClient({ baseURL: '/api/mail-outreach', timeout: 300000 }) // 草稿生成走 AI，放宽超时
export const colorworkClient = createApiClient({ baseURL: '/api/colorwork', timeout: 30000 })
export const perfGoalClient = createApiClient({ baseURL: '/api/perf-goals', timeout: 60000 })

export const shipmentClient = createApiClient({ baseURL: '/api', timeout: 300000 })

export const portalAdminClient = createApiClient({ baseURL: '/api/portal/admin/v1', timeout: 30000 })

export const catalogClient = createApiClient({ baseURL: '/api/catalog' })
export const inventoryClient = createApiClient({ baseURL: '/api/inventory' })
export const qrInventoryClient = createApiClient({ baseURL: '/api/qr-inventory', timeout: 60000 })
export const tradeClient = createApiClient({ baseURL: '/api/trade' })

export const nativeInvoiceClient = createApiClient({ baseURL: '/api/invoice/local' })
export const financeClient = createApiClient({ baseURL: '/api/finance' })
export const commerceMigrationClient = createApiClient({ baseURL: '/api/commerce-migration', timeout: 120000 })

export const commerceTransitionClient = createApiClient({ baseURL: '/api/commerce-transition' })
export const commerceShadowClient = createApiClient({ baseURL: '/api/commerce-shadow', timeout: 120000 })

export const clientDeskClient = createApiClient({ baseURL: '/api/client-desk' })
export const alibabaFeedClient = createApiClient({ baseURL: '/api/alibaba-feed' })
export const clientDeskPublicClient = createApiClient({ baseURL: '/api/client-desk', redirectOnUnauthorized: false })

export const crossBorderClient = createApiClient({ baseURL: '/api/cross-border', timeout: 120000 })

export const devlogClient = createApiClient({ baseURL: '/api/devlog', timeout: 30000 })

export const lotInventoryClient = createApiClient({ baseURL: "/api/lot-inventory" })
