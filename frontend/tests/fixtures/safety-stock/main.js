import { createApp, h, KeepAlive } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHashHistory, RouterLink, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as icons from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'
import '../../../src/styles/tokens.css'
import '../../../src/styles/app.css'
import '../../../src/styles/liquid-glass.css'
import '../../../src/styles/table-actions.css'
import GlassButton from '../../../src/components/GlassButton.vue'
import FilterBar from '../../../src/components/FilterBar.vue'
import ListPageStatus from '../../../src/components/ListPageStatus.vue'
import StatusBadge from '../../../src/components/StatusBadge.vue'
import DetailDrawer from '../../../src/components/DetailDrawer.vue'
import SafetyConfig from '../../../src/views/stock/SafetyConfig.vue'
import DailyReport from '../../../src/views/stock/DailyReport.vue'
import * as clients from '../../../src/api/clients'
import { useAuthStore } from '../../../src/stores/auth'
import { currentBeijingDate } from '../../../src/utils/datetime'
import { registerPermissionDirectives } from '../../../src/directives/permission'
import { registerStickyScrollbarDirective } from '../../../src/directives/stickyScrollbar'
import { registerSortableTables } from '../../../src/components/SortableTableColumn'

const safetyPath = '/stock/safety-config'
const reportPath = '/stock/daily-report'
const today = currentBeijingDate()
const alternateDate = today === '2026-11-28' ? '2026-11-27' : '2026-11-28'
const rows = Array.from({ length: 25 }, (_, index) => ({
  product_id: index === 0 ? 'ark:sku:101' : 101 + index,
  product_name: `示例发帘/${18 + index}/自然色/20g`,
  model: `SKU-${String(index + 1).padStart(2, '0')}`,
  sales_30d: 48, avg_daily_sales_30d: 1.6, enable_count: 8, production_in_transit: 3,
  safety_stock: index === 2 ? 0 : index + 10,
  lead_time_days: index === 2 ? 30 : 45 + index,
  safety_factor: index === 2 ? 1.5 : 2 + index / 4,
  source: index === 2 ? '' : 'manual',
  version: index === 0 ? 3 : undefined,
  updated_at: index === 2 ? null : '2026-11-20T09:00:00',
}))
const report = {
  report_date: today, shortage_count: 1, warning_count: 0, sufficient_count: 24,
  shortage_skus: [rows[0]], warning_skus: [], dingtalk_sent: false,
}
const reports = new Map([[today, report]])
const cartItems = [{ id: 1, product_id: rows[0].product_id, model: rows[0].model,
  product_name: rows[0].product_name, order_qty: 5, remark: '' }]
const state = window.safetyFixture = { calls: [], today, alternateDate, failIds: [], aiDelay: 0,
  generateDelay: 0, sentByScheduler: false, rejectPush: false,
  simulateThresholdChange: () => { rows[0].safety_stock = 33; rows[0].version += 1 } }
function envelope(config, data, message = 'ok') {
  return { data: { code: 200, message, data }, status: 200, statusText: 'OK', headers: {}, config }
}
for (const client of Object.values(clients)) {
  if (!client?.defaults) continue
  client.defaults.adapter = async request => {
    const { url, method, params } = request
    const body = request.data ? JSON.parse(request.data) : null
    state.calls.push({ url, method, params, body })
    if (url === '/safety' && method === 'get') {
      const filtered = rows.filter(row => row.model.includes(params.keyword || ''))
      const start = (params.page - 1) * params.page_size
      return envelope(request, { items: filtered.slice(start, start + params.page_size), total: filtered.length })
    }
    if (url === '/safety' && method === 'post') {
      const failed = []
      for (const item of body.items) {
        const row = rows.find(entry => entry.product_id === item.product_id)
        if (state.failIds.includes(item.product_id)) {
          failed.push({ product_id: item.product_id, reason: 'SKU 不存在或已停用，请刷新' })
        } else if ((row.version !== undefined && row.version !== item.expected_version)
          || (row.version === undefined && row.updated_at !== item.updated_at)) {
          failed.push({ product_id: item.product_id, reason: '安全库存配置已变化，请刷新列表后重新填写，再保存。' })
        } else {
          Object.assign(row, {
            safety_stock: item.safety_stock, source: 'manual', ...item.ai_trial, updated_at: '2026-11-29T09:00:00',
            version: row.version === undefined ? undefined : row.version + 1,
          })
        }
      }
      return envelope(request, { saved_count: body.items.length - failed.length, failed_items: failed })
    }
    if (url === '/safety/auto-generate' && method === 'post') {
      await new Promise(resolve => setTimeout(resolve, state.aiDelay))
      return envelope(request, {
        trial_parameters: { lead_time_days: body.lead_time_days, safety_factor: body.safety_factor },
        items: body.product_ids.map(product_id => ({
          ...rows.find(row => row.product_id === product_id), suggested_safety_stock: 70, source: 'formula',
        })),
      })
    }
    if (url === '/filter-options') return envelope(request, { models: rows.slice(0, 3).map(row => row.model) })
    if (url === '/production/cart' && method === 'get') return envelope(request, { items: [...cartItems], count: cartItems.length })
    if (url === '/production/orders' && method === 'post') {
      const index = cartItems.findIndex(item => body.cart_ids.includes(item.id))
      if (index < 0) throw new Error('没有选中的模拟购物车明细')
      const [ordered] = cartItems.splice(index, 1)
      rows.find(row => row.product_id === ordered.product_id).production_in_transit += ordered.order_qty
      return envelope(request, { order_no: 'PO-TEST-001' }, '生产订单创建成功')
    }
    const date = params?.report_date || today
    if (url === '/daily-report/generate' && method === 'post') {
      await new Promise(resolve => setTimeout(resolve, state.generateDelay))
      reports.set(date, { ...report, report_date: date, dingtalk_sent: false })
      return envelope(request, reports.get(date), '已生成')
    }
    if (url === '/daily-report/push' && method === 'post') {
      if (state.sentByScheduler) reports.set(date, { ...report, report_date: date, dingtalk_sent: true })
      if (reports.get(date)?.dingtalk_sent) {
        const error = new Error(`${date} 的日报已推送钉钉`)
        error.config = request
        error.response = { status: 409, data: { detail: error.message } }
        throw error
      }
      if (state.rejectPush) {
        const error = new Error(`${date} 的日报未获钉钉确认，请核对通知配置和接收人后重试。`)
        error.config = request
        error.response = { status: 502, data: { detail: error.message } }
        throw error
      }
      reports.set(date, { ...report, report_date: date, dingtalk_sent: true })
      return envelope(request, reports.get(date), '钉钉推送已发送')
    }
    if (url.startsWith('/daily-report') && method === 'get') {
      const entry = reports.get(url.split('/')[2] || today)
      if (entry) return envelope(request, { ...entry })
      const error = new Error('未找到日报')
      error.response = { status: 404, data: { detail: error.message } }
      throw error
    }
    throw new Error(`隔离夹具不支持 ${method} ${url}`)
  }
}

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', redirect: safetyPath },
    { path: safetyPath, component: SafetyConfig, meta: { title: '安全库存设置' } },
    { path: reportPath, component: DailyReport, meta: { title: '安全库存日报' } },
  ],
})
router.afterEach((to, _from, failure) => {
  if (!failure) document.title = to.meta.title || '安全库存测试'
})
const app = createApp({ render: () => h('main', { style: 'padding:24px 28px' }, [
  h('nav', { style: 'display:flex;gap:16px;margin-bottom:16px;position:relative;z-index:2' }, [
    h(RouterLink, { to: safetyPath }, () => '安全库存设置'),
    h(RouterLink, { to: reportPath }, () => '安全库存日报'),
  ]),
  h(RouterView, null, { default: ({ Component }) => h(KeepAlive, null, () => Component) }),
]) })
app.use(createPinia())
useAuthStore().user = { id: 1, roles: ['super_admin'], permissions: [] }
useAuthStore().accessToken = 'isolated-stock-fixture'
app.use(router)
app.use(ElementPlus, { locale: zhCn })
for (const [name, icon] of Object.entries(icons)) app.component(name, icon)
for (const [name, component] of Object.entries({ GlassButton, FilterBar, ListPageStatus, StatusBadge, DetailDrawer })) {
  app.component(name, component)
}
registerPermissionDirectives(app)
registerStickyScrollbarDirective(app)
registerSortableTables(app)
await router.isReady()
app.mount('#app')
