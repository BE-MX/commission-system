import test from 'node:test'
import assert from 'node:assert/strict'
import { reactive } from 'vue'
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
