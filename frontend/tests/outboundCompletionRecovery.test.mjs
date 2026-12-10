import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

// Run the actual action handler; API, notifications and ref containers are isolated.
const source = readFileSync(new URL('../src/views/shipping/composables/useOutboundInvoiceSync.js', import.meta.url), 'utf8')
  .replace(/^import .*\r?\n/gm, '').replace('export function', 'function')
const build = new Function('ref', 'msgError', 'msgSuccessText', 'previewOutboundInvoiceSync', 'syncOutboundInvoice',
  `${source}; return useOutboundInvoiceSync`)
const row = { record_source: 'okki', outbound_invoice_id: '77', outbound_record_id: 'OB001' }
const recover = { status: 'sync_uncertain', recover: true, repair_limit: 7, message: '原出库待核对' }

function setup(preview, synchronize) {
  const messages = [], errors = [], calls = []
  let refreshes = 0
  const api = build(value => ({ value }), message => errors.push(message), message => messages.push(message),
    preview, async (...args) => { calls.push(args); return synchronize(...args) })(async () => { refreshes += 1 })
  return { api, calls, messages, errors, refreshes: () => refreshes }
}

test('one click on an existing partial task can continue five rows after the previous row landed', async () => {
  let remaining = 5
  const f = setup(async () => ({ data: recover }), async (id, version, check, confirm, repair) => {
    assert.deepEqual([id, version, check, confirm, repair], ['OB001', null, false, false, true])
    remaining -= 1
    return { data: remaining ? { status: 'sync_uncertain', repairable: true }
      : { status: 'sync_done', message: '七行已完整核验' } }
  })
  await f.api.previewSync(row)
  assert.equal(f.calls.length, 5)
  assert.deepEqual(f.messages, ['七行已完整核验'])
  assert.equal(f.refreshes(), 1)
  assert.equal(f.api.syncVisible.value, false)
})

test('a conflict for an unconfirmed previous row stops the click after reloading the original preview', async () => {
  let previews = 0
  const f = setup(async () => { previews += 1; return { data: recover } }, async () => {
    throw { response: { status: 409, data: { detail: '原补齐明细仍未出现，禁止重复推送' } } }
  })
  await f.api.previewSync(row)
  assert.equal(f.calls.length, 1)
  assert.equal(previews, 2)
  assert.equal(f.api.syncPreview.value.recover, true)
  assert.equal(f.api.syncingId.value, null)
  assert.deepEqual(f.messages, [])
  assert.equal(f.refreshes(), 0)
})

test('an unknown recovery result stops automatic iteration and preserves the review state', async () => {
  const f = setup(async () => ({ data: recover }), async () => ({ data: {
    status: 'sync_uncertain', repairable: false, recover: true, message: '原发送结果尚不能确认',
  } }))
  await f.api.previewSync(row)
  assert.equal(f.calls.length, 1)
  assert.equal(f.api.syncVisible.value, true)
  assert.equal(f.api.syncPreview.value.repairable, false)
  assert.deepEqual(f.messages, [])
  assert.equal(f.refreshes(), 0)
})

test('double clicking while original recovery is running cannot start a second loop', async () => {
  let release
  const f = setup(async () => ({ data: recover }), async () => {
    await new Promise(resolve => { release = resolve })
    return { data: { status: 'sync_uncertain', repairable: false } }
  })
  const original = f.api.previewSync(row)
  await Promise.resolve()
  await f.api.previewSync(row)
  await f.api.applySync()
  assert.equal(f.calls.length, 1)
  release()
  await original
  assert.equal(f.api.syncingId.value, null)
})

test('new product changes still require explicit confirmation and preserve the recheck flag', async () => {
  const preview = { version: 'a'.repeat(64), changed: true, requires_recheck: true, inspection_status: 'draft' }
  const f = setup(async () => ({ data: preview }), async () => ({ data: { status: 'sync_done', message: '待补验' } }))
  await f.api.previewSync(row)
  assert.deepEqual(f.calls, [])
  await f.api.applySync()
  assert.deepEqual(f.calls, [['OB001', preview.version, false, true]])
  assert.deepEqual(f.messages, ['待补验'])
})
