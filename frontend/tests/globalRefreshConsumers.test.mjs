import assert from 'node:assert/strict'
import test from 'node:test'
import * as Vue from 'vue'
import { viewController } from './helpers/viewController.mjs'
import { loadComponent, mountComponent, slotShell } from './helpers/mountComponent.mjs'
import * as polling from '../src/composables/useForegroundPolling.js'
import * as inbox from '../src/components/announcement/inboxState.js'
import { mergeAnomalyOverview } from '../src/views/invoice/composables/invoiceDetailState.js'

const flush = () => new Promise(resolve => setImmediate(resolve))
const denied = { response: { status: 403 } }

function browserTimers() {
  const intervals = new Map(), timeouts = new Map()
  let sequence = 0
  const window = Object.assign(new EventTarget(), {
    setInterval(callback, delay) { const id = ++sequence; intervals.set(id, { callback, delay }); return id },
    clearInterval(id) { intervals.delete(id) },
    setTimeout(callback) { const id = ++sequence; timeouts.set(id, callback); return id },
    clearTimeout(id) { timeouts.delete(id) },
  })
  const document = Object.assign(new EventTarget(), { hidden: false })
  Object.assign(globalThis, { window, document })
  return {
    intervals, timeouts,
    interval() { assert.equal(intervals.size, 1); return [...intervals.values()][0] },
    dispatch(name) { window.dispatchEvent(new Event(name)) },
    foreground() {
      document.dispatchEvent(new Event('visibilitychange'))
      window.dispatchEvent(new Event('focus'))
    },
    resume() { for (const callback of [...timeouts.values()]) callback() },
  }
}

function requests() {
  const calls = []
  return {
    calls,
    load(config) { return new Promise((resolve, reject) => calls.push({ signal: config.signal, resolve, reject })) },
    async resolve(data) { calls.shift().resolve(data); await flush() },
    async deny() { calls.shift().reject(denied); await flush() },
  }
}

test('document anomaly badge skips route changes, keeps its 30s poll and clears denied or old-scope values', async t => {
  const browser = browserTimers(), api = requests(), route = Vue.reactive({ path: '/dashboard' })
  const { vm, auth } = viewController(t, '../../src/views/layout/useDocumentAnomalyBadge.js', 'useDocumentAnomalyBadge', {
    'vue-router': { useRoute: () => route },
    '@/api/invoice': { getDocumentAnomalies: api.load },
    '@/composables/useForegroundPolling': polling,
    '@/views/invoice/composables/invoiceDetailState': { mergeAnomalyOverview },
  })
  auth.user = { id: 1, permissions: ['invoice:read'] }
  auth.hasAnyPermission = permissions => permissions.some(perm => auth.user?.permissions.includes(perm))
  const scope = Vue.effectScope()
  t.after(() => scope.stop())
  const overview = scope.run(vm.useDocumentAnomalyBadge)
  const data = { domains: { order: { state: 'ready', count: 4, has_anomaly: true } } }
  assert.equal(browser.interval().delay, 30000)
  await api.resolve(data)
  route.path = '/announcements'
  await Vue.nextTick()
  assert.equal(api.calls.length, 0)
  assert.equal(overview.value.order.count, 4)
  browser.interval().callback()
  await api.deny()
  assert.deepEqual(overview.value, {})
  browser.dispatch('ark-document-anomalies-changed')
  const previous = api.calls.shift()
  auth.user = { id: 1, permissions: ['receipt:read'] }
  assert.equal(previous.signal.aborted, true)
  await api.resolve({ domains: { receipt: { state: 'ready', count: 2, has_anomaly: true } } })
  previous.resolve(data)
  await flush()
  assert.equal(overview.value.receipt.count, 2)
  assert.equal(overview.value.order.has_anomaly, undefined)
})

test('navigation consumers share one poll and release the title cache when the last consumer leaves', async t => {
  const browser = browserTimers(), api = requests()
  const { vm, auth } = viewController(t, '../../src/composables/useNavigationConfig.js',
    'useNavigationConfig, navigationRouteTitle, navigationDisplayConfig', {
      '@element-plus/icons-vue': {},
      '@/api/navigation': { getEffectiveNavigationConfig: api.load },
      '@/config/navigation': { MENU_GROUPS: [], NAV_ENTRIES: [] },
      '@/views/layout/navigationSearch': { accessibleNavigationSections: () => [] },
      './useForegroundPolling': polling,
    })
  const a = Vue.effectScope(), b = Vue.effectScope()
  t.after(() => { a.stop(); b.stop() })
  const phase = Vue.ref('legacy_only')
  const first = a.run(() => vm.useNavigationConfig(auth, phase))
  const second = b.run(() => vm.useNavigationConfig(auth, phase))
  assert.equal(first.effective, second.effective)
  assert.equal(browser.interval().delay, 60000)
  assert.equal(api.calls.length, 1)
  const title = name => ({ data: { nodes: [{ id: 'Dashboard', titleSync: true, label: name }] } })
  await api.resolve(title('账号甲菜单'))
  a.stop()
  assert.equal(vm.navigationRouteTitle('Dashboard', '工作台'), '账号甲菜单')
  browser.foreground()
  browser.resume()
  const old = api.calls.shift()
  auth.user = { id: 8, roles: ['staff'] }
  assert.equal(old.signal.aborted, true)
  assert.equal(vm.navigationRouteTitle('Dashboard', '工作台'), '工作台')
  old.resolve(title('过期菜单'))
  await api.resolve(title('账号乙菜单'))
  assert.equal(vm.navigationRouteTitle('Dashboard', '工作台'), '账号乙菜单')
  browser.interval().callback()
  await api.deny()
  assert.equal(vm.navigationDisplayConfig.value, null)
  browser.dispatch('ark-navigation-updated')
  await api.resolve(title('仍在显示的菜单'))
  browser.foreground()
  browser.resume()
  const pending = api.calls.shift()
  b.stop()
  assert.equal(pending.signal.aborted, true)
  assert.equal(browser.intervals.size, 0)
  assert.equal(vm.navigationRouteTitle('Dashboard', '工作台'), '工作台')
  pending.resolve(title('卸载后的过期菜单'))
  await flush()
  assert.equal(vm.navigationDisplayConfig.value, null)
})

test('announcement bell coalesces foreground reads and clears an unrendered notice when switching account', async t => {
  const browser = browserTimers(), summary = requests()
  let controller, marks = 0
  const auth = Vue.reactive({
    user: { id: 1, permissions: ['announcement:read'] },
    hasAnyPermission(permissions) { return permissions.some(permission => this.user?.permissions.includes(permission)) },
  })
  const notice = { id: 1, revision_id: 3, title: '账号甲公告' }
  const counts = { total: 1, unread_count: 1 }
  const component = loadComponent('../../src/components/announcement/AnnouncementBell.vue', {
    vue: { ...Vue, defineAsyncComponent: () => slotShell, resolveDirective: () => ({}) },
    '@element-plus/icons-vue': { Bell: slotShell },
    '@/stores/auth': { useAuthStore: () => auth },
    '@/composables/useForegroundPolling': polling,
    '@/api/announcement': { announcementInboxApi: {
      summary: summary.load, list: async () => ({ ...counts, items: [notice] }),
      detail: async () => notice, markRead: async () => { marks++; return counts },
    } },
    './inboxState': { ...inbox, createInboxController(options) {
      controller = inbox.createInboxController(options)
      return controller
    } },
  })
  const view = mountComponent(t, component, {}, undefined, { 'el-icon': slotShell })
  const bell = () => view.find(node => node.type === 'button')[0].props
  assert.equal(browser.interval().delay, 60000)
  await summary.resolve(counts)
  assert.equal(bell()['aria-label'], '公告，1 条未读')
  browser.foreground()
  assert.equal(browser.timeouts.size, 1)
  browser.resume()
  browser.interval().callback()
  assert.equal(summary.calls.length, 1)
  await bell().onClick()
  const viewing = controller.selectNotice(1)
  await flush()
  assert.equal(bell()['aria-expanded'], true)
  assert.equal(marks, 0)
  const previous = summary.calls.shift()
  auth.user = { id: 2, permissions: [] }
  await viewing
  previous.resolve(counts)
  await flush()
  assert.equal(previous.signal.aborted, true)
  assert.equal(bell()['aria-expanded'], false)
  assert.equal(bell()['aria-label'], '公告，无未读公告')
  assert.equal(summary.calls.length, 0)
  assert.equal(marks, 0)
})
