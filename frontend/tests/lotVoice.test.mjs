import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import { computed, nextTick, ref, shallowRef, watch } from 'vue'

async function lookup() {
  const calls = [], timers = new Map()
  const send = (wh, text, signal) => new Promise(resolve => calls.push({ wh, text, signal, resolve }))
  const imports = {
    vue: { computed, nextTick, onUnmounted() {}, ref, shallowRef, watch },
    '@/api/lotInventory': { lotInventory: { search: send, voiceSearch: send } },
  }
  const context = vm.createContext({
    window: { addEventListener() {} }, AbortController,
    setTimeout(fn) { timers.set(fn, fn); return fn }, clearTimeout(fn) { timers.delete(fn) },
  })
  const module = new vm.SourceTextModule(readFileSync(new URL('../src/views/lot_inventory/useLotLookup.js', import.meta.url), 'utf8'), { context })
  await module.link(name => new vm.SyntheticModule(Object.keys(imports[name]), function () {
    for (const [key, value] of Object.entries(imports[name])) this.setExport(key, value)
  }, { context }))
  await module.evaluate()
  const state = { warehouseId: ref(1), mode: ref('inbound_adjust'), arrivalMode: ref(false),
    activeNote: ref(''), arrivals: ref([]), onError: assert.fail }
  return { ...module.namespace.useLotLookup(state), ...state, calls, timers }
}

test('typing supersedes a late transcript, preserves spaces and schedules only the last lookup', async () => {
  const station = await lookup()
  const first = station.search('一号')
  for (const text of ['Genius', 'Genius ', 'Genius 18 #1B']) station.typeQuery(text)
  assert.equal(station.timers.size, 1)
  const last = [...station.timers.keys()][0]()
  assert.equal(station.calls.length, 2)
  assert.equal(station.calls[0].signal.aborted, true)
  assert.equal(station.calls[1].text, 'Genius 18 #1B')
  station.calls[1].resolve({ data: [{ sku_id: 12 }] })
  await last
  station.calls[0].resolve({ data: { terms: ['#1'], products: [], pending: [] } })
  await first
  assert.equal(station.query.value, 'Genius 18 #1B')
  assert.equal(station.products.value[0].sku_id, 12)
})

test('scan, changing warehouse, switching mode and changing arrival all discard late results', async () => {
  const station = await lookup()
  for (const stop of [station.interrupt, () => station.warehouseId.value++, () => { station.mode.value = 'print' },
    () => { station.arrivalMode.value = true }, () => { station.activeNote.value = 'NEW' }]) {
    const request = station.search('一号')
    stop()
    station.calls.at(-1).resolve({ data: { terms: ['#1'], products: [{ sku_id: 1 }], pending: [] } })
    await request
    assert.equal(station.searched.value, false)
    assert.equal(station.query.value, '')
  }
})

test('ambiguous turn retains prior results and an explicit bare color stays exact', async () => {
  const station = await lookup()
  station.activeNote.value = 'A'
  station.arrivals.value = [{ sku_id: 9, quantity: 6, received: 2 }, { sku_id: 4, quantity: 1, received: 0 }]
  const first = station.search('一号')
  station.calls[0].resolve({ data: { terms: ['#1'], products: [{ sku_id: 9 }], pending: [] } })
  await first
  assert.equal(station.visibleArrivals.value.length, 1)
  const next = station.search('八号')
  station.calls[1].resolve({ data: { terms: [], products: [], pending: [{ choices: ['8', '#8'] }] } })
  await next
  assert.equal(station.retained.value, true)
  assert.equal(station.visibleArrivals.value[0].received, 2)
  const selection = station.refine('8', 0)
  assert.equal(station.calls[2].text, '=8')
  station.calls[2].resolve({ data: { terms: ['8'], color: '8', products: [{ sku_id: 4 }], pending: [] } })
  await selection
  assert.equal(station.visibleArrivals.value[0].sku_id, 4)
  assert.equal(station.arrivals.value.length, 2)
})

test('worklet packs signed 16-bit mono and flushes a partial final chunk before end', () => {
  let Processor
  const messages = []
  vm.runInNewContext(readFileSync(new URL('../public/lot-voice-pcm.js', import.meta.url), 'utf8'), {
    AudioWorkletProcessor: class { port = { postMessage: message => messages.push(message) } },
    registerProcessor(name, type) { assert.equal(name, 'lot-pcm'); Processor = type },
  })
  const processor = new Processor()
  processor.process([[new Float32Array(1600).fill(-1)]])
  processor.process([[new Float32Array([1, 0])]])
  processor.port.onmessage()
  assert.equal(messages[0].byteLength, 3200)
  assert.equal(new Int16Array(messages[0])[0], -32767)
  assert.deepEqual([...new Int16Array(messages[1])], [32767, 0])
  assert.equal(messages[2], 'end')
  assert.equal(processor.process([]), false)
})

test('debounce keeps the matching arrival rows stable until the next query resolves', async () => {
  const station = await lookup()
  station.activeNote.value = 'A'
  station.arrivals.value = [{ sku_id: 1 }, { sku_id: 2 }]
  const first = station.search('一号')
  station.calls[0].resolve({ data: { terms: ['#1'], products: [{ sku_id: 1 }], pending: [] } })
  await first
  station.typeQuery('#1B')
  assert.equal(station.searching.value, true)
  assert.equal(station.visibleArrivals.value.length, 1)
  assert.equal(station.visibleArrivals.value[0].sku_id, 1)
  const request = [...station.timers.keys()][0]()
  station.calls[1].resolve({ data: [{ sku_id: 2 }] })
  await request
  assert.equal(station.searching.value, false)
  assert.equal(station.visibleArrivals.value[0].sku_id, 2)
})

test('typed stock query preserves the caret text, batch scope and replayable color alternatives', async () => {
  const station = await lookup()
  station.activeNote.value = 'ARRIVAL'
  station.arrivals.value = [{ sku_id: 4, batch_no: 'A-01' }, { sku_id: 4, batch_no: 'A-02' }]
  station.typeQuery('八号或一号 批次号 A-02 有库存 ')
  const request = [...station.timers.keys()][0]()
  station.calls[0].resolve({ data: { terms: ['8 或 #1', '批次号 A-02', '库存>0'],
    replay_terms: ['=8 或 #1', '批次号 A-02', '库存>0'],
    pending: [], products: [{ sku_id: 4, matched_batch: 'A-02' }] } })
  await request
  assert.equal(station.query.value, '八号或一号 批次号 A-02 有库存 ')
  assert.deepEqual(station.visibleArrivals.value.map(row => row.batch_no), ['A-02'])
  const refined = station.refine(null, null, 2)
  assert.equal(station.calls[1].text, '=8 或 #1 批次号 A-02')
  station.calls[1].resolve({ data: { terms: ['8 或 #1', '批次号 A-02'], products: [], pending: [] } })
  await refined
})

test('clarifying a second color preserves the union before the stock condition', async () => {
  const station = await lookup()
  const request = station.search('一号和一币号有库存')
  station.calls[0].resolve({ data: { terms: ['#1', '库存>0'], replay_terms: ['#1', '库存>0'],
    pending: [{ heard: '一币号', choices: ['#1', '#1B'], union_term: 0 }], products: [] } })
  await request
  const refinement = station.refine('#1B', 0)
  assert.equal(station.calls[1].text, '#1 或 #1B 库存>0')
  station.calls[1].resolve({ data: { terms: ['#1 或 #1B', '库存>0'], products: [], pending: [] } })
  await refinement
})
