import test from 'node:test'
import assert from 'node:assert/strict'
import { h, KeepAlive, nextTick, reactive, ref } from 'vue'
import * as activity from '../src/views/invoice/composables/invoiceSyncActivity.js'
import { loadComponent, mountComponent } from './helpers/mountComponent.mjs'
import { viewController } from './helpers/viewController.mjs'
import * as state from '../src/views/invoice/composables/invoiceSyncTaskState.js'
import { emptyInvoiceForm } from '../src/views/invoice/composables/invoiceEditorState.js'
import { invoiceReceiptSyncGuidance } from '../src/views/invoice/composables/invoiceReceiptState.js'
import { readFileSync } from 'node:fs'

test('the real sync API helper explicitly requests durable asynchronous acceptance', async () => {
  const source = readFileSync(new URL('../src/api/invoice.js', import.meta.url), 'utf8')
  const handler = source.slice(source.indexOf('export function syncInvoice('), source.indexOf('export function getInvoiceSyncTask(')).replace('export ', '')
  let call
  const api = new Function('request', 'unwrap', `${handler}; return syncInvoice`)(
    { post: async (...args) => { call = args; return 'accepted' } }, promise => promise,
  )
  assert.equal(await api(42, { suppressToast: true, headers: { 'X-Fixture': 'kept' } }), 'accepted')
  assert.equal(call[0], '/invoices/42/sync')
  assert.equal(call[1], null)
  assert.equal(call[2].headers.Prefer, 'respond-async')
  assert.equal(call[2].headers['X-Fixture'], 'kept')
  assert.equal(call[2].showLoading, false)
})

test('queue status distinguishes accepted, running, uncertain and safely retryable failure', () => {
  for (const status of ['pending', 'running', 'uncertain']) assert.equal(state.invoiceSyncTaskBlocked({ status }), true)
  for (const status of ['done', 'failed']) assert.equal(state.invoiceSyncTaskBlocked({ status }), false)
  assert.equal(state.invoiceSyncTaskText({ status: 'pending' }), '已排队')
  assert.equal(state.invoiceSyncTaskText({ status: 'uncertain' }), '结果待核对')
  assert.match(state.invoiceSyncTaskMessage({ status: 'pending' }), /关闭页面/)
  assert.equal(state.invoiceSyncTaskMessage({ status: 'failed', message: '权限已变化，订单未发送' }), '权限已变化，订单未发送')
  assert.equal(state.invoiceSyncTaskMessage({ status: 'done' }), '订单已同步完成')
  assert.match(state.invoiceSyncTaskMessage({ status: 'failed' }), /核对原因后重试/)
  assert.equal(emptyInvoiceForm().sync_task, null)
  for (const status of ['pending', 'running', 'uncertain']) assert.equal(invoiceReceiptSyncGuidance({ id: 42, sync_task: { status } }).canSync, false)
})

test('queued outbound continuation never describes the already successful order as unsent', () => {
  for (const status of ['pending', 'running']) {
    const task = { status, result: { ok: true, receipt_generation_status: 'ready', outbound_sync: { message: '原出库等待库存办理' } } }
    assert.equal(state.invoiceSyncTaskText(task), '订单已同步，出库等待中')
    assert.match(state.invoiceSyncTaskMessage(task), /订单已同步.*出库等待.*原出库等待库存办理.*自动回款任务/)
    assert.equal(state.invoiceSyncTaskBlocked(task), true)
  }
})

function setup(t, request, { resolve, promptAction } = {}) {
  const props = reactive({ invoiceId: 42, task: { id: 'original', invoice_id: 42, status: 'pending' }, active: true })
  return { props, ...viewController(t, '../../src/views/invoice/components/InvoiceSyncTaskStatus.vue', 'refresh, current, error, resolveReview', {
    '@props': props,
    '../composables/invoiceSyncActivity': { useInvoiceSyncActivity: () => ref(true) },
    '@/api/invoice': { getInvoiceSyncTask: request, resolveInvoiceSyncUncertain: resolve },
    '@/utils/feedback': { promptAction },
    '../composables/invoiceSyncTaskState': state,
  }) }
}

for (const [category, field, reason, label] of [
  ['negative_original_addition', '附加费', '小满原单附加费为 -2.25，请人工核对', '负附加费待人工核对'],
  ['invalid_original_exchange_rate', '汇率', '小满原单缺少兑人民币汇率，请人工核对', '汇率待人工核对'],
]) test(`${category} presents the reason and closes only the original task`, async t => {
  const task = { id: 'original', invoice_id: 42, status: 'uncertain',
    category, message: reason }
  let payload
  const h = setup(t, async () => task, {
    promptAction: async message => {
      assert.match(message, new RegExp(`请核对小满原单${field}`))
      return { value: `已在小满核对原单${field}并记录` }
    },
    resolve: async (id, data) => {
      assert.equal(id, 42)
      payload = data
      return { ...task, status: 'failed', message: '已人工核对并结束，方舟未更新小满原单' }
    },
  })
  await h.vm.refresh()
  assert.equal(state.invoiceSyncTaskText(h.vm.current.value), label)
  assert.equal(state.invoiceSyncTaskMessage(h.vm.current.value), reason)
  await h.vm.resolveReview()
  assert.equal(payload.resolution, 'close_before_send')
  assert.equal(payload.sync_task_id, 'original')
  assert.equal(state.invoiceSyncTaskText(h.vm.current.value), '已人工核对')
  assert.equal(state.invoiceSyncTaskBlocked(h.vm.current.value), false)
})

test('refresh observes the same task and reports completion without any write', async t => {
  const h = setup(t, async () => ({ id: 'original', invoice_id: 42, status: 'done' }))
  await h.vm.refresh()
  assert.equal(h.vm.current.value.status, 'done')
  assert.equal(h.messages.some(item => item.event === 'finished'), true)
})

test('task replacement is shown as order change rather than another success', async t => {
  const h = setup(t, async () => ({ id: 'other', invoice_id: 42, status: 'done' }))
  await h.vm.refresh()
  assert.match(h.vm.error.value, /任务已变化/)
  assert.equal(h.messages.some(item => item.event === 'finished'), false)
})

test('permission change discards a late result and stops observation', async t => {
  let release
  const h = setup(t, () => new Promise(resolve => { release = resolve }))
  const request = h.vm.refresh()
  h.auth.user.id = 9
  await Promise.resolve()
  release({ id: 'original', invoice_id: 42, status: 'done' })
  await request
  assert.equal(h.vm.current.value, null)
  assert.match(h.vm.error.value, /账号或权限/)
  assert.equal(h.messages.some(item => item.event === 'finished'), false)
})

test('denied result read shows actionable permission or order guidance', async t => {
  const h = setup(t, async () => { throw { response: { status: 403 } } })
  await h.vm.refresh()
  assert.match(h.vm.error.value, /权限或订单已变化/)
})

function polling(t, read) {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const calls = []
  const h = setup(t, async (id, options) => {
    calls.push({ id, ...options })
    return read(calls.length, id)
  })
  const tick = async milliseconds => {
    t.mock.timers.tick(milliseconds)
    await new Promise(resolve => setImmediate(resolve))
  }
  return { ...h, calls, tick }
}

function unavailable() {
  throw { response: { status: 503, data: { code: 503, data: { error_code: 'TRANSACTION_BUSY' } } } }
}

test('KeepAlive suspends replaced and newly mounted rows until the invoice page returns', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const visible = ref(true), calls = [], updates = []
  const task = (id, invoice_id) => ({ id, invoice_id, status: 'running' })
  const rows = ref([task('original', 42)])
  let rejectLate
  const Status = loadComponent('../../src/views/invoice/components/InvoiceSyncTaskStatus.vue', {
    '@/stores/auth': { useAuthStore: () => ({ user: { id: 7 } }) },
    '@/utils/feedback': {},
    '../composables/invoiceSyncActivity': activity,
    '../composables/invoiceSyncTaskState': state,
    '@/api/invoice': {
      async getInvoiceSyncTask(id, { signal }) {
        calls.push({ id, signal })
        if (calls.length === 1) return new Promise((_, reject) => { rejectLate = reject })
        if (calls.length <= 3) unavailable()
        return task('latest-' + id, id)
      },
    },
  })
  Status.directives = { permission: {} }
  const Page = { setup() {
    activity.provideInvoiceSyncActivity()
    return () => h('section', rows.value.map(row => h(Status, {
      key: row.invoice_id, invoiceId: row.invoice_id, task: row,
      onUpdated: value => updates.push(value.id),
    })))
  } }
  const Other = { render: () => h('p') }
  const mounted = ref(true)
  const Root = { render: () => mounted.value ? h(KeepAlive, null, () => h(visible.value ? Page : Other)) : null }
  mountComponent(t, Root, {}, {}, { ElButton: { render: () => null } })
  const tick = async ms => {
    await nextTick()
    t.mock.timers.tick(ms)
    await new Promise(resolve => setImmediate(resolve))
  }
  await tick(3000)
  assert.deepEqual(calls.map(c => c.id), [42])
  visible.value = false
  await nextTick()
  assert.ok(calls[0].signal.aborted)
  rows.value = [task('latest-42', 42), task('latest-43', 43)]
  await nextTick()
  rejectLate({ response: { status: 503 } })
  await tick(60000)
  assert.equal(calls.length, 1)
  visible.value = true
  await tick(2999)
  assert.equal(calls.length, 1)
  await tick(1)
  assert.deepEqual(calls.map(c => c.id).sort(), [42, 42, 43])
  visible.value = false
  await tick(60000)
  assert.equal(calls.length, 3)
  visible.value = true
  await tick(3000)
  assert.deepEqual(updates.sort(), ['latest-42', 'latest-43'])
  assert.equal(calls.length, 5)
  await tick(3000)
  assert.equal(calls.length, 7)
  mounted.value = false
  await tick(60000)
  assert.equal(calls.length, 7)
})

test('busy reads back off, clear the warning on recovery and resume the normal interval', async t => {
  const h = polling(t, n => n <= 2 ? unavailable() :
    { id: 'original', invoice_id: 42, status: n === 3 ? 'running' : 'done' })
  await h.tick(3000)
  assert.match(h.vm.error.value, /自动刷新.*无需重复提交/)
  await h.tick(6000)
  await h.tick(11999)
  assert.equal(h.calls.length, 2)
  assert.deepEqual(h.messages, [])
  await h.tick(1)
  assert.equal(h.vm.error.value, '')
  assert.equal(h.vm.current.value.status, 'running')
  await h.tick(3000)
  await h.tick(60000)
  assert.equal(h.calls.length, 4)
  assert.ok(h.calls.every(call => call.id === 42 && call.suppressToast))
  assert.deepEqual(h.messages.map(m => m.event), ['updated', 'updated', 'finished'])
})

test('persistent 503 keeps the original task blocked and caps polling at one read per 30s', async t => {
  const h = polling(t, unavailable)
  for (const [i, delay] of [3000, 6000, 12000, 24000, 30000, 30000].entries()) {
    await h.tick(delay - 1)
    assert.equal(h.calls.length, i)
    await h.tick(1)
    assert.equal(h.calls.length, i + 1)
    assert.equal(h.vm.current.value.status, 'pending')
    assert.equal(state.invoiceSyncTaskBlocked(h.vm.current.value), true)
  }
  assert.deepEqual(h.messages, [])
  h.props.active = false
  await Promise.resolve()
  await h.tick(60000)
  assert.equal(h.calls.length, 6)
})

for (const status of [401, 403, 404, 500]) test(`HTTP ${status} stops a busy read retry`, async t => {
  const h = polling(t, n => {
    if (n === 1) unavailable()
    throw { response: { status } }
  })
  await h.tick(3000)
  await h.tick(6000)
  await h.tick(60000)
  assert.equal(h.calls.length, 2)
  assert.match(h.vm.error.value, status === 500 ? /请刷新订单/ : /权限或订单/)
  assert.deepEqual(h.messages, [])
})

test('real uncertainty after 503 stops polling and still blocks submission', async t => {
  const h = polling(t, n => n === 1 ? unavailable() : { id: 'original', invoice_id: 42, status: 'uncertain' })
  await h.tick(3000)
  await h.tick(6000)
  await h.tick(60000)
  assert.equal(h.calls.length, 2)
  assert.equal(h.vm.error.value, '')
  assert.equal(state.invoiceSyncTaskText(h.vm.current.value), '结果待核对')
  assert.equal(state.invoiceSyncTaskBlocked(h.vm.current.value), true)
  assert.deepEqual(h.messages.map(m => m.event), ['updated', 'finished'])
})

for (const action of ['switch', 'leave']) test(`${action} aborts an outstanding retry and discards its late result`, async t => {
  let release
  const h = polling(t, n => n === 1 ? unavailable() : new Promise(resolve => { release = resolve }))
  await h.tick(3000)
  await h.tick(6000)
  if (action === 'switch') {
    h.props.invoiceId = 43
    h.props.task = { id: 'new', invoice_id: 43, status: 'done' }
  } else h.props.active = false
  await Promise.resolve()
  assert.ok(h.calls[1].signal.aborted)
  release({ id: 'original', invoice_id: 42, status: 'done' })
  await h.tick(0)
  await h.tick(60000)
  assert.equal(h.calls.length, 2)
  assert.equal(h.vm.current.value, h.props.task)
  assert.deepEqual(h.messages, [])
})
