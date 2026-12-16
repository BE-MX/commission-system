import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createInvoiceSubmissionGuard } from '../src/views/invoice/composables/invoiceSubmissionGuard.js'
import { originalOrderReviewField } from '../src/views/invoice/composables/invoiceSyncTaskState.js'
import { feedbackFixture } from './helpers/feedbackFixture.mjs'

const source = readFileSync(new URL('../src/views/invoice/composables/invoiceSyncFlow.js', import.meta.url), 'utf8')
  .replace(/^import .*$/gm, '').replaceAll('export ', '')
const task = status => ({ id: 'original', invoice_id: 42, active: true, status,
  steps: { order: { status: status === 'done' ? 'done' : status, message: '原任务处理结果' } } })
function setup(api = {}) {
  const calls = [], messages = [], issues = []
  const mocks = { reactive: value => value, createInvoiceSubmissionGuard, originalOrderReviewField,
    getInvoiceLinked: async () => null,
    getInvoiceSyncTask: async () => null,
    runInvoiceLinked: async (id, identity) => { calls.push(['linked', id, identity]); return task('done') },
    validateInvoice: async () => { calls.push(['validate']); return { ok: true } },
    syncInvoice: async () => { calls.push(['sync']); return { accepted: true, task: { id: 'ordinary', invoice_id: 42, status: 'done' } } },
    ...feedbackFixture({ ElMessage: Object.fromEntries(['success', 'warning', 'info', 'error'].map(type =>
      [type, message => messages.push({ type, message })])) }), ...api }
  const run = new Function(...Object.keys(mocks), source + '\nreturn validateThenSync')(...Object.values(mocks))
  return { run: options => run(42, value => issues.push(value), options), calls, messages, issues }
}

test('rolling deployment legacy success preserves outbound and receipt hints without another POST', async () => {
  let posts = 0
  const c = setup({ syncInvoice: async () => { posts++; return { ok: true, receipt_generation_status: 'ready',
    outbound_sync: { status: 'manual', message: '库存待核对' } } } })
  assert.equal(await c.run(), 'success')
  assert.equal(posts, 1)
  assert.equal(c.messages.some(item => item.type === 'success' && /自动回款任务/.test(item.message)), true)
  assert.equal(c.messages.some(item => item.type === 'warning' && /出库：库存待核对/.test(item.message)), true)
})

test('rolling deployment legacy rejection displays exact issues and message without retry', async () => {
  let posts = 0
  const issues = [{ field: 'quantity', message: '数量已变化' }]
  const c = setup({ syncInvoice: async () => { posts++; return { ok: false, issues, message: '请核对订单数量' } } })
  assert.equal(await c.run(), 'failed')
  assert.equal(posts, 1)
  assert.deepEqual(c.issues, [issues])
  assert.equal(c.messages.some(item => /请核对订单数量/.test(item.message)), true)
  assert.equal(c.messages.some(item => item.type === 'success'), false)
})

test('accepted followup wait reports completed order and pending outbound separately', async () => {
  const c = setup({ syncInvoice: async () => ({ accepted: true, task: {
    id: 'original', invoice_id: 42, status: 'pending', result: { ok: true, receipt_generation_status: 'ready',
      outbound_sync: { status: 'pending', category: 'inventory_busy', message: '原出库等待库存办理' } },
  } }) })
  assert.equal(await c.run(), 'pending')
  assert.equal(c.messages.some(item => /订单已同步，出库等待.*原出库等待库存办理/.test(item.message)), true)
  assert.equal(c.messages.some(item => /订单已排队/.test(item.message)), false)
  assert.equal(c.messages.some(item => /自动回款任务/.test(item.message)), true)
})

test('ordinary accepted task returns immediately and keeps its durable identity', async () => {
  const accepted = { id: 'queued', invoice_id: 42, status: 'pending' }
  let observed
  const c = setup({ syncInvoice: async () => ({ accepted: true, task: accepted }) })
  assert.equal(await c.run({ onTask: task => { observed = task }, wait: () => { throw Error('must not wait') } }), 'pending')
  assert.equal(observed, accepted)
  assert.match(c.messages.at(-1).message, /已排队.*关闭页面/)
})

test('lost ordinary acceptance response recovers by reading without another POST', async () => {
  let posts = 0, reads = 0
  const c = setup({ syncInvoice: async () => { posts++; throw Error('lost') },
    getInvoiceSyncTask: async () => { reads++; return { id: 'queued', invoice_id: 42, status: 'running' } } })
  assert.equal(await c.run(), 'pending')
  assert.equal(posts, 1)
  assert.equal(reads, 1)
})

test('503 on submission and its verification read never replays the write', async () => {
  const calls = []
  const busy = { response: { status: 503 } }
  const c = setup({
    syncInvoice: async () => { calls.push('POST'); throw busy },
    getInvoiceSyncTask: async () => { calls.push('GET'); throw busy },
  })
  assert.equal(await c.run(), 'failed')
  assert.deepEqual(calls, ['POST', 'GET'])
  assert.match(c.messages.at(-1).message, /暂时无法确认.*不会重复提交/)
})

test('a lost response cannot borrow a historical success or another order task', async () => {
  for (const task of [{ id: 'old', invoice_id: 42, status: 'done' }, { id: 'other', invoice_id: 43, status: 'running' }]) {
    const c = setup({ syncInvoice: async () => { throw Error('lost') }, getInvoiceSyncTask: async () => task })
    assert.equal(await c.run(), 'failed')
    assert.equal(c.messages.some(message => message.type === 'success'), false)
  }
})

for (const status of ['pending', 'failed']) test(`list sync continues ${status} original task without an ordinary push`, async () => {
  const c = setup({ getInvoiceLinked: async () => task(status) })
  assert.equal(await c.run(), 'success')
  assert.deepEqual(c.calls, [['linked', 42, 'original']])
  assert.equal(c.messages.some(item => item.type === 'error'), false)
})

test('uncertain original result never submits another write', async () => {
  const c = setup({ getInvoiceLinked: async () => task('uncertain') })
  assert.equal(await c.run(), 'failed')
  assert.deepEqual(c.calls, [])
  assert.match(c.messages.at(-1).message, /核对/)
})

test('ordinary sync displays the concrete preflight reason and does not retry', async () => {
  const detail = '订单同步校验未通过：第 2、3 行为同一产品/SKU，缺少可用的独立小满行号'
  let posts = 0
  const c = setup({ syncInvoice: async () => {
    posts++
    throw { response: { status: 409, data: { detail } } }
  } })
  assert.equal(await c.run(), 'failed')
  assert.equal(posts, 1)
  assert.deepEqual(c.messages, [{ type: 'warning', message: detail }])
})

test('lost continuation response reads completed original result without another POST or failure toast', async () => {
  let reads = 0, posts = 0
  const c = setup({ getInvoiceLinked: async () => task(++reads === 1 ? 'pending' : 'done'),
    runInvoiceLinked: async () => { posts++; throw Error('lost response') } })
  assert.equal(await c.run(), 'success')
  assert.equal(posts, 1)
  assert.equal(c.messages.some(item => ['error', 'warning'].includes(item.type)), false)
})

test('a completed historical task does not suppress an ordinary sync', async () => {
  const c = setup({ getInvoiceLinked: async () => ({ ...task('done'), active: false }) })
  assert.equal(await c.run(), 'success')
  assert.deepEqual(c.calls, [['validate'], ['sync']])
})

test('a newly created linked task between read and ordinary push resumes once', async () => {
  let reads = 0
  const c = setup({ getInvoiceLinked: async () => ++reads === 1 ? null : task('pending'),
    syncInvoice: async () => { throw { response: { status: 409, headers: { 'x-ark-linked-sync': 'pending', 'x-ark-linked-sync-id': 'original' } } } } })
  assert.equal(await c.run(), 'success')
  assert.deepEqual(c.calls, [['validate'], ['linked', 42, 'original']])
})

test('conflicting original task completed before readback is reported as success', async () => {
  let reads = 0
  const c = setup({ getInvoiceLinked: async () => ++reads === 1 ? null : { ...task('done'), active: false },
    syncInvoice: async () => { throw { response: { status: 409, headers: { 'x-ark-linked-sync': 'pending', 'x-ark-linked-sync-id': 'original' } } } } })
  assert.equal(await c.run(), 'success')
  assert.deepEqual(c.calls, [['validate']])
  assert.equal(c.messages.some(item => ['warning', 'error'].includes(item.type)), false)
})

test('account or view changes during lookup stop all writes and feedback', async () => {
  let current = true
  const c = setup({ getInvoiceLinked: async () => { current = false; return task('pending') } })
  await c.run({ isCurrent: () => current })
  assert.deepEqual(c.calls, [])
  assert.deepEqual(c.messages, [])
})

test('lost response cannot borrow success from a different task', async () => {
  let reads = 0
  const c = setup({ getInvoiceLinked: async () => ++reads === 1 ? task('pending') : { ...task('done'), id: 'other' },
    runInvoiceLinked: async () => { throw Error('lost response') } })
  assert.notEqual(await c.run(), 'success')
  assert.equal(c.messages.some(item => item.type === 'success'), false)
})

test('running task is only observed until background completion', async () => {
  let reads = 0, waits = 0
  const c = setup({ getInvoiceLinked: async () => task(++reads < 3 ? 'running' : 'done') })
  assert.equal(await c.run({ wait: async () => { waits++ } }), 'success')
  assert.equal(waits, 2)
  assert.deepEqual(c.calls, [])
  assert.match(c.messages[0].message, /修改已保存.*继续同步/)
})

test('observation has a bound while background processing remains pending', async () => {
  let waits = 0, posts = 0
  const c = setup({ getInvoiceLinked: async () => task('pending'),
    runInvoiceLinked: async () => { posts++; return task('pending') } })
  assert.equal(await c.run({ wait: async () => { waits++ } }), 'pending')
  assert.equal(waits, 20); assert.equal(posts, 1)
  assert.equal(c.messages.some(item => ['warning', 'error'].includes(item.type)), false)
})
