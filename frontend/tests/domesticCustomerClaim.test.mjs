import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

const cases = [
  { name: 'customer list', file: '../src/views/domestic/composables/useDomesticCustomers.js', start: '  const claimingId = ref(null)', end: '  async function loadOptions()', exported: 'handleClaim', busy: 'claimingId' },
  { name: 'churn map', file: '../src/views/domestic_followup/components/stats/churn/ChurnShipStage.vue', start: 'async function claim(item)', end: 'function onKeydown(event)', exported: 'claim', busy: 'claiming' },
]
function harness(entry, request) {
  const events = [], state = { value: false }
  const context = vm.createContext({
    ref: value => ({ value }), claiming: state,
    claimCustomer: request,
    msgSuccessText: message => events.push(['success', message]),
    msgWarning: message => events.push(['warning', message]),
    msgError: (message, error) => events.push(['error', message, error]),
    apiError: (error, fallback) => error?.response?.data?.message || error?.message || fallback,
    listPageState: { refreshRemove: async () => events.push(['refresh']) },
    ship: { load: async () => events.push(['refresh']) },
  })
  const source = readFileSync(new URL(entry.file, import.meta.url), 'utf8')
  // Execute the production handler and its busy state verbatim, with only external effects stubbed.
  vm.runInContext(`${source.slice(source.indexOf(entry.start), source.indexOf(entry.end))}\nglobalThis.run = ${entry.exported}; globalThis.busy = ${entry.busy}`, context)
  return { run: context.run, busy: context.busy, events }
}
for (const entry of cases) {
  for (const expired of [false, true]) {
    test(`${entry.name}: successful claim shows ${expired ? 'warning' : 'success'} and refreshes`, async () => {
      const h = harness(entry, async () => ({ data: { order_expired: expired }, message: '已认领：具体服务端提示' }))
      await h.run({ id: 38, shop_name: '测试店' })
      assert.deepEqual(h.events, [[expired ? 'warning' : 'success', '已认领：具体服务端提示'], ['refresh']])
      assert.ok(!h.busy.value)
    })
  }
  test(`${entry.name}: duplicate clicks issue one request, lock remains until refresh`, async () => {
    let resolve, count = 0
    const h = harness(entry, () => { count++; return new Promise(done => { resolve = done }) })
    const pending = h.run({ id: 38 })
    await h.run({ id: 39 })
    assert.equal(count, 1)
    assert.ok(h.busy.value)
    resolve({ data: {} })
    await pending
    assert.equal(h.events[0][0], 'success')
    assert.ok(!h.busy.value)
  })
  test(`${entry.name}: failed claim releases lock and forwards original error for toast deduplication`, async () => {
    const error = { response: { data: { message: '客户已被别人认领' } } }
    let count = 0
    const h = harness(entry, async () => { if (++count === 1) throw error; return {} })
    await h.run({ id: 38 })
    assert.deepEqual(h.events, [['error', '客户已被别人认领', error]])
    assert.ok(!h.busy.value)
    await h.run({ id: 39 })
    assert.equal(count, 2)
    assert.equal(h.events.at(-1)[0], 'refresh')
  })
}
