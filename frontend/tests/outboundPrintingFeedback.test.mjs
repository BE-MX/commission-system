import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ref } from 'vue'

const detail = '系统正在同步订单和原出库单，请 5 分钟后刷新。'
const row = { outbound_record_id: '17', can_print: true }

function harness({ print, word }) {
  const source = readFileSync(new URL('../src/views/shipping/composables/useOutboundRecords.js', import.meta.url), 'utf8')
    .replace(/^import .*\r?\n/gm, '').replace('export function', 'function')
  const messages = []
  const downloads = []
  const create = new Function('ref', 'useListPage', 'msgError', 'getOutboundPrintData', 'downloadOutboundWord', 'downloadBlob',
    `${source}\nreturn useOutboundRecords`)
  const actions = create(ref, () => ({}), message => messages.push(message), print, word,
    (...args) => downloads.push(args))()
  return { actions, messages, downloads }
}

function conflict(data) {
  return Object.assign(new Error('Conflict'), { response: { status: 409, data } })
}

function expectVisibleConflict(messages) {
  assert.deepEqual(messages, [{ message: detail, duration: 8000, showClose: true }])
}

test('Word download shows the API conflict from the JSON Blob long enough to read', async () => {
  const h = harness({ word: async (id, config) => {
    assert.equal(id, '17')
    assert.equal(config.suppressToast, true)
    throw conflict(new Blob([JSON.stringify({ detail })], { type: 'application/json' }))
  } })
  await h.actions.downloadWord(row)
  expectVisibleConflict(h.messages)
  assert.equal(h.downloads.length, 0)
  assert.equal(h.actions.downloadingId.value, null)
})

test('cancelling an obsolete Word download during JSON decoding suppresses its late feedback', async () => {
  let startReading, finishReading
  const reading = new Promise(resolve => { startReading = resolve })
  const result = new Promise(resolve => { finishReading = resolve })
  const data = new Blob()
  data.text = () => { startReading(); return result }
  const h = harness({ word: async () => { throw conflict(data) } })
  const pending = h.actions.downloadWord(row)
  await reading
  h.actions.cancelMediaReads()
  finishReading(JSON.stringify({ detail }))
  await pending
  assert.deepEqual(h.messages, [])
  assert.deepEqual(h.downloads, [])
})

test('direct printing shows the same actionable 409 without a second global toast', async () => {
  const h = harness({ print: async (id, config) => {
    assert.equal(id, '17')
    assert.equal(config.suppressToast, true)
    throw conflict({ detail })
  } })
  await h.actions.openPrint(row)
  expectVisibleConflict(h.messages)
  assert.equal(h.actions.printingId.value, null)
})
