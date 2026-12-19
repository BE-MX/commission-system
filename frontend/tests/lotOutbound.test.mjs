import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import { computed, ref } from 'vue'

const paper = 'ARK-I:local-9:abcdef12'
const label = 'ARK-LOT:TEST:FIRST:abcd'
const source = name => readFileSync(new URL('../src/views/lot_inventory/' + name + '.js', import.meta.url), 'utf8')
  .replace(/^import .*$/gm, '').replace('export function', 'function')
const progress = picked => ({ 7: { picked, ordered: 5 } })
const view = picked => ({ data: { outbound_no: 'WH-9', my_picks: [], items: [{ invoice_item_id: 7 }], progress: progress(picked) } })

function setup(overrides = {}) {
  const calls = [], locks = []
  const api = {
    outbound: async args => { calls.push(args); return view(2) },
    previewPick: async args => { calls.push(args); return { data: { invoice_item_id: 7, maximum: 3, batch_no: 'FIRST' } } },
    pick: async args => { calls.push(args); return { data: { pick_id: 98, progress: progress(5) } } },
    undoPick: async args => { calls.push(args); return { data: { progress: progress(2) } } },
    ...overrides,
  }
  let key = 0
  const start = vm.runInNewContext(source('useOutboundPick') + '\nuseOutboundPick', {
    computed, ref, api, onMounted() {}, onUnmounted() {}, newRequestKey: () => 'id-' + ++key,
    document: { hidden: false },
  })
  const state = start({ warehouseId: 2, canWrite: true }, (event, value) => { if (event === 'locked') locks.push(value) })
  return { ...state, calls, locks }
}

test('order first, enforce line maximum and keep paper context for undo', async () => {
  const s = setup()
  await s.scan(label)
  assert.match(s.error.value, /先扫出库单/)
  assert.equal(s.calls.length, 0)
  await s.scan(paper)
  await s.scan('ARK-I:local-10:abcdef12')
  assert.match(s.error.value, /换单/)
  await s.scan(label)
  assert.equal(s.target.value, null)
  await s.scan(paper)
  await s.scan(label)
  assert.equal(s.quantity.value, 3)
  assert.equal(s.rows.value[0].remaining, 3)
  assert.equal(s.locks.at(-1), true)
  const count = s.calls.length
  await s.scan(label)
  s.quantity.value = 4
  await s.submit()
  assert.equal(s.calls.length, count)
  s.quantity.value = 3
  await Promise.all([s.submit(), s.submit()])
  assert.equal(s.calls.length, count + 1)
  assert.equal(s.calls.at(-1).pick.invoice_item_id, 7)
  assert.equal(s.calls.at(-1).qr, paper)
  assert.equal(s.complete.value, true)
  assert.equal(s.locks.at(-1), false)
  await s.submit(true)
  assert.equal(s.calls.at(-1).pick_id, 98)
  assert.equal(s.rows.value[0].remaining, 3)
  assert.equal(s.last.value, null)
})

test('lost response keeps original payload and prevents switch or rescan', async () => {
  const writes = []
  const s = setup({ pick: async body => {
    writes.push(JSON.stringify(body))
    if (writes.length === 1) throw new Error('timeout')
    return { data: { pick_id: 53, progress: progress(5) } }
  } })
  await s.scan(paper)
  await s.scan(label)
  await s.submit()
  s.dismiss()
  s.clear()
  await s.scan(paper)
  assert.equal(s.locks.at(-1), true)
  assert.equal(s.intent.value.pick.request_id, 'id-1')
  s.quantity.value = 1
  await s.submit()
  assert.equal(writes[1], writes[0])
  assert.equal(s.complete.value, true)
})

test('late poll cannot overwrite pick or re-open a cleared order', async () => {
  let resolve, count = 0
  const s = setup({ outbound: () => ++count === 1 ? view(2) : new Promise(r => { resolve = r }) })
  await s.scan(paper)
  const poll = s.refresh()
  await s.scan(label)
  await s.submit()
  resolve(view(0))
  await poll
  assert.equal(s.complete.value, true)
  const late = s.refresh()
  s.clear()
  resolve(view(0))
  await late
  assert.equal(s.order.value, null)
})

test('keyboard scanner keeps the signed order intact and suppresses accidental form submit', () => {
  let listener
  class HTMLElement { matches() { return false } }
  class HTMLInputElement extends HTMLElement { inputMode = 'numeric' }
  const use = vm.runInNewContext(source('useLotScan') + '\nuseLotScan', {
    HTMLElement, HTMLInputElement, performance, onMounted: fn => fn(), onUnmounted() {},
    window: { addEventListener(name, fn) { listener = fn } },
  })
  const results = []
  use(value => results.push(value))
  for (const [target, value] of [[new HTMLElement(), paper], [new HTMLInputElement(), label]]) {
    for (const key of [...value, 'Enter']) {
      let blocked = false
      listener({ target, key, preventDefault() { blocked = true }, stopImmediatePropagation() {} })
      if (key === 'Enter') assert.equal(blocked, true)
    }
  }
  assert.deepEqual(results, [paper, label])
})


test('re-opening the order allows undo of an earlier batch and manual line selection', async () => {
  const data = view(2).data
  data.my_picks = [12, 11].map(id => ({ pick_id: id, invoice_item_id: 7, quantity: 1, batch_no: 'B-' + id }))
  const s = setup({ outbound: async () => ({ data }) })
  await s.scan(paper)
  assert.equal(s.last.value, null)
  await s.submit(true, 11)
  assert.equal(s.calls[0].pick_id, 11)
  assert.equal(s.order.value.my_picks.length, 1)
  assert.equal(s.order.value.my_picks[0].pick_id, 12)
  s.selectedLine.value = 7
  await s.scan(label)
  assert.equal(s.calls[1].invoice_item_id, 7)
})
