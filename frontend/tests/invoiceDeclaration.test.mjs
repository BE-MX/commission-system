import test from 'node:test'
import assert from 'node:assert/strict'
import { effectScope, reactive } from 'vue'
import { viewController } from './helpers/viewController.mjs'
import { createInvoiceSubmissionGuard } from '../src/views/invoice/composables/invoiceSubmissionGuard.js'
import { declarationKindLabel, useInvoiceDeclaration } from '../src/views/invoice/composables/useInvoiceDeclaration.js'

const sample = (overrides = {}) => ({
  invoice_no: 'TEST-1', sandbox: true, shipments: [{ id: 1 }, { id: 2 }],
  selected: { shipment_id: 1, status: 'new', revision: 'v1', kind: 'C', manual: false, fields: [],
    form: { order_no: '', currency: 'USD', weight_kg: '0.5', extra: {},
      items: [{ quantity: 1, unit_price: '100.40', origin: 'CN', hs_code: '123456', weight_kg: '0.2',
        name_cn: '发帘', description: 'Hair extensions', extra: {} }] },
    ...overrides },
})
const yes = async () => true
function setup(t, read, write = () => assert.fail('unexpected write')) {
  const scope = effectScope()
  t.after(() => scope.stop())
  return scope.run(() => useInvoiceDeclaration(10, 1, { read, write }))
}

test('incomplete drafts can save but submitted data must include channel-specific fields and exact quantities', async t => {
  const fields = [{ item: true, key: 'unit', label: '单位', required: true }]
  const writes = []
  const vm = setup(t, () => sample({ kind: '9610', fields }), (id, action, body) => {
    writes.push({ id, action, body })
    return sample({ kind: '9610', fields, form: body.form, revision: 'v2', status: action === 'save' ? 'draft' : 'pending' })
  })
  await vm.read()
  vm.form.value.items[0].quantity = ''
  await vm.write('save')
  assert.equal(writes.length, 1)
  await vm.write('submit', yes)
  assert.match(vm.error.value, /订单号/)
  vm.form.value.order_no = 'PO-123'
  vm.form.value.items[0].quantity = '1junk'
  await vm.write('submit', yes)
  assert.match(vm.error.value, /数量/)
  vm.form.value.items[0].quantity = '3'
  await vm.write('submit', yes)
  assert.match(vm.error.value, /单位/)
  vm.form.value.items[0].extra.unit = 'PCS'
  await vm.write('submit', async () => false)
  assert.equal(writes.length, 1)
  await Promise.all([vm.write('submit', yes), vm.write('submit', yes)])
  assert.equal(writes.length, 2)
  assert.equal(writes[1].body.revision, 'v2')
  assert.equal(writes[1].body.form.items[0].quantity, 3)
  assert.equal(writes[1].body.form.items[0].unit_price, '100.40')
  assert.equal(vm.editable.value, false)
})

test('DHL D submits header and line codes once, with a contract required only for general trade', async t => {
  assert.deepEqual(['C', 'D', '9610', 'manual'].map(declarationKindLabel), ['C 类申报', 'D 类申报', '9610 申报', '官网申报'])
  const fields = [
    { key: 'tradeAreaCode', label: '贸易国别', required: true },
    { key: 'contrNo', label: '合同协议号', required: false },
    { key: 'districtCode', label: '境内货源地', item: true, required: true },
  ]
  const dhl = { kind: 'D', channel: 'DHL报关', fields }
  const writes = []
  const vm = setup(t, (_, id) => sample(id === 1 ? dhl : { shipment_id: id }), (_, action, body) => {
    writes.push({ action, body })
    return sample({ ...dhl, form: body.form, status: action === 'save' ? 'draft' : 'pending', revision: 'v2' })
  })
  await vm.read()
  vm.form.value.extra.tradeMode = '0110'
  await vm.write('save')
  const form = vm.form.value
  async function blocked(message) {
    await vm.write('submit', () => assert.fail('unexpected confirmation'))
    assert.match(vm.error.value, message)
  }
  await blocked(/贸易国别/)
  form.extra.tradeAreaCode = 'USA'
  await blocked(/合同协议号/)
  form.extra.tradeMode = '3010'
  await blocked(/商品第 1 行的境内货源地/)
  form.items[0].extra.districtCode = '37169'
  form.extra.tradeMode = '0110'
  await blocked(/合同协议号/)
  form.extra.contrNo = 'TEST-001'
  await vm.write('submit', yes)
  await vm.write('submit', yes)
  assert.deepEqual(writes.map(w => w.action), ['save', 'submit'])
  assert.equal(writes[1].body.revision, 'v2')
  assert.deepEqual(writes[1].body.form.extra, { tradeMode: '0110', tradeAreaCode: 'USA', contrNo: 'TEST-001' })
  assert.deepEqual(writes[1].body.form.items[0].extra, { districtCode: '37169' })
  assert.equal(vm.editable.value, false)
  await vm.read(2)
  assert.equal(vm.selected.value.kind, 'C')
  assert.deepEqual(vm.form.value.extra, {})
})

test('DHL D activation blocker permits drafts only and an account mismatch blocks all writes', async t => {
  const writes = []
  const dhl = { kind: 'D', carrier: 'DHL', submit_blocker: '未开通' }
  const vm = setup(t, (_, shipment_id) => sample({ ...dhl, shipment_id, blocking_reason: shipment_id === 2 ? '账号不符' : '' }),
    (_, action) => { writes.push(action); return sample({ ...dhl, status: 'draft' }) })
  await vm.read()
  for (const id of [1, 2]) {
    if (id === 2) await vm.read(id)
    assert.equal(vm.editable.value, id === 1)
    assert.equal(vm.canSubmit.value, false)
    for (const action of ['submit', 'manual', 'save']) await vm.write(action, yes)
  }
  assert.deepEqual(writes, ['save'])
})

test('DHL C and D cap online submission at 50 items without restricting 9610', async t => {
  for (const kind of ['C', 'D', '9610']) {
    const vm = setup(t, () => sample({ kind, carrier: 'DHL' }))
    await vm.read()
    const form = vm.form.value
    form.order_no = 'ORDER-TEST'
    form.items = Array.from({ length: 50 }, () => sample().selected.form.items[0])
    const counts = []
    const cancel = (_, body) => { counts.push(body.form.items.length); return false }
    await vm.write('submit', cancel)
    form.items.push(form.items[0])
    await vm.write('submit', cancel)
    assert.deepEqual(counts, kind === '9610' ? [50, 51] : [50])
    if (kind !== '9610') assert.match(vm.error.value, /50 行/)
  }
})

test('manual-only channels require a receipt and cannot use the online endpoint', async t => {
  const writes = []
  const vm = setup(t, () => sample({ kind: '9610', manual: true, can_record: true }), (_, action, body) => {
    writes.push(action)
    return sample({ status: body.outcome, manual: true })
  })
  await vm.read()
  vm.form.value.order_no = 'PO-234'
  await vm.write('submit', yes)
  await vm.write('manual', yes)
  assert.match(vm.error.value, /回执/)
  vm.record.value.receipt = 'XYZ'
  await vm.write('manual', yes)
  assert.deepEqual(writes, ['manual'])
  assert.equal(vm.editable.value, false)
})

test('only confirmed rejection opens correction and resubmission, with a required reason', async t => {
  const writes = []
  const vm = setup(t, () => sample({ status: 'uncertain', can_record: true }), (_, action, body) => {
    writes.push(action)
    return sample({ status: body.outcome || 'completed', revision: 'v2' })
  })
  await vm.read()
  await vm.write('submit', yes)
  vm.record.value = { receipt: 'XYZ', outcome: 'rejected', note: '' }
  await vm.write('manual', yes)
  assert.match(vm.error.value, /退回原因/)
  vm.record.value.note = '品名有误'
  await vm.write('manual', yes)
  assert.equal(vm.editable.value, true)
  vm.form.value.items[0].name_cn = '假发'
  await vm.write('submit', yes)
  assert.deepEqual(writes, ['manual', 'submit'])
  assert.equal(vm.editable.value, false)
})

test('late reads cannot switch shipments, refresh sends only the selected reference and revision', async t => {
  let finish, request
  const vm = setup(t, (_, id) => id === 1 ? new Promise(resolve => { finish = resolve })
    : sample({ shipment_id: 2, status: 'pending', can_refresh: true }), (_, action, body) => {
    request = { action, body }
    return sample({ shipment_id: 2, status: 'completed' })
  })
  const slow = vm.read()
  await vm.read(2)
  finish(sample())
  await slow
  await vm.write('refresh')
  assert.deepEqual(request, { action: 'refresh', body: { shipment_id: 2, revision: 'v1' } })
  assert.equal(vm.selected.value.status, 'completed')
  assert.equal(vm.editable.value, false)
})

test('network ambiguity prevents a second submission, denied reads clear all shipment data', async t => {
  let attempts = 0
  const vm = setup(t, () => {
    if (attempts) throw { response: { status: 403 } }
    return sample()
  }, () => { attempts++; throw new Error('timeout') })
  await vm.read()
  await vm.write('submit', yes)
  await vm.write('submit', yes)
  assert.equal(attempts, 1)
  assert.equal(vm.stale.value, true)
  await vm.read()
  assert.equal(vm.data.value, null)
  assert.equal(vm.form.value, null)
})

test('invoice page drops private waybill and declaration dialogs synchronously on permission change', t => {
  const auth = reactive({ user: { id: 7 }, accessToken: 'fixture', roles: ['sales'],
    permissions: ['invoice:write', 'invoice_declaration:write', 'invoice_shipping:write'] })
  const { vm } = viewController(t, '../../src/views/invoice/composables/useInvoiceManagePage.js',
    'page: useInvoiceManagePage()', {
      '@/stores/auth': { useAuthStore: () => auth },
      './invoiceSubmissionGuard': { createInvoiceSubmissionGuard },
    })
  vm.page.declaration.value = { invoice: { id: 10 }, shipmentId: 3 }
  vm.page.waybillInvoice.value = { id: 10 }
  auth.permissions = ['invoice:write']
  assert.equal(vm.page.declaration.value, null)
  assert.equal(vm.page.waybillInvoice.value, null)
})

function hsSetup(t, lookup, patch = {}) {
  const scope = effectScope()
  t.after(() => scope.stop())
  const fixture = sample({ hs_lookup: true, fields: [{ key: 'model', item: true, required: true, label: '规格型号' }] })
  Object.assign(fixture.selected.form.items[0], { hs_code: '6704200000', name_cn: '', extra: { knockdownUnit: '011' } }, patch)
  const writes = []
  const vm = scope.run(() => useInvoiceDeclaration(10, 1, {
    read: () => structuredClone(fixture),
    lookupHs: lookup,
    write: (_, action, body) => {
      writes.push({ action, body })
      fixture.selected.form = body.form
      fixture.selected.status = action === 'save' ? 'draft' : 'pending'
      return structuredClone(fixture)
    },
  }))
  return { ...vm, writes, item: () => vm.form.value.items[0], row: () => vm.hsRows.get(vm.form.value.items[0]) }
}

const wig = {
  hs_code: '6704200000', name_cn: '人发制假发', restricted: false, unit1: '035', unit2: '011',
  elements: ['品牌类型', '出口享惠情况', '制作材料', '长度（英寸）', 'GTIN', 'CAS', '其他'].map((label, index) => ({
    key: 'element' + (index + 2), label, required: index < 4, options: index < 2 ? [{ value: '0' }, { value: '1' }] : [],
  })),
}
const settle = () => new Promise(resolve => setImmediate(resolve))

test('FedEx restores draft elements in order, preserves trailing blanks and validates choices before submit', async t => {
  const vm = hsSetup(t, (id, body) => {
    assert.equal(id, 10)
    assert.deepEqual(body, { shipment_id: 1, code: wig.hs_code, name: '' })
    return { items: [wig] }
  })
  await vm.read()
  await settle()
  const item = vm.item()
  assert.equal(item.name_cn, wig.name_cn)
  assert.equal(item.extra.unitLegalFirst, '035')
  assert.equal(item.extra.qtyLegalFirst, '0.2')
  assert.equal(item.extra.qtyLegalSecond, '1')
  item.weight_kg = '0.3'
  item.quantity = '3'
  await settle()
  assert.equal(item.extra.qtyLegalFirst, '0.3')
  assert.equal(item.extra.qtyLegalSecond, '3')
  const row = vm.row()
  row.edit(0, '0')
  row.edit(1, '1')
  row.edit(2, '人发')
  row.edit(3, '14|CAS')
  assert.match(row.error, /竖线/)
  await vm.write('submit', yes)
  assert.match(vm.error.value, /长度/)
  row.edit(3, '14')
  await vm.write('save')
  await settle()
  assert.equal(vm.item().extra.model, '0|1|人发|14|||')
  assert.equal(vm.dirty.value, false)
  vm.row().edit(1, '9')
  await vm.write('submit', yes)
  assert.match(vm.error.value, /出口享惠/)
  vm.row().edit(1, '0')
  await vm.write('submit', yes)
  assert.deepEqual(vm.writes.map(write => write.action), ['save', 'submit'])
  assert.equal(vm.writes[1].body.form.items[0].extra.model, '0|0|人发|14|||')
})

test('name and prefix are suggestions only, exact response is bound to row and code even on late arrival', async t => {
  const blocked = { ...wig, hs_code: '6704110000', restricted: true }
  const calls = []
  let finish, oldSignal
  const vm = hsSetup(t, (_, query, signal) => {
    calls.push(query)
    if (query.code === wig.hs_code) return new Promise(resolve => { finish = resolve; oldSignal = signal })
    if (query.code === blocked.hs_code) return { items: [blocked] }
    return { items: [wig, blocked] }
  }, { hs_code: '6704', name_cn: '假发' })
  await vm.read()
  const row = vm.row()
  await row.search()
  assert.equal(row.candidates.length, 2)
  await row.search(true)
  assert.deepEqual(calls, [{ shipment_id: 1, code: '6704', name: '' }, { shipment_id: 1, code: '', name: '假发' }])
  assert.equal(vm.item().hs_code, '6704')
  vm.item().hs_code = wig.hs_code
  await settle() // Let the exact request start before superseding it.
  vm.item().hs_code = blocked.hs_code
  assert.equal(oldSignal.aborted, true)
  finish({ items: [wig] })
  await settle()
  assert.equal(row.match.hs_code, blocked.hs_code)
  assert.equal(vm.item().name_cn, '假发')
  await vm.write('submit', yes)
  assert.match(vm.error.value, /受限/)
  assert.equal(vm.writes.length, 0)
  vm.item().hs_code = wig.hs_code
  const removed = vm.item()
  vm.form.value.items.splice(0, 1)
  await settle()
  finish({ items: [wig] })
  await settle()
  assert.equal(vm.hsRows.size, 0)
  assert.equal(removed.extra.model, '')
})

test('prefilled facts survive lookup, conflicts block submit, unavailable lookup still permits draft', async t => {
  let offline = false
  const vm = hsSetup(t, () => {
    if (offline) throw new Error('offline')
    return { items: [wig] }
  }, { name_cn: '定制假发', extra: { knockdownUnit: '035', qtyLegalFirst: '0.4', model: '0|1|人发|18|||' } })
  await vm.read()
  await settle()
  assert.equal(vm.item().name_cn, '定制假发')
  assert.equal(vm.item().extra.qtyLegalFirst, '0.4')
  await vm.write('submit', yes)
  assert.match(vm.error.value, /成交数量/)
  vm.item().extra.qtyLegalFirst = '1'
  await vm.write('submit', yes)
  assert.match(vm.error.value, /应为 0.2/)
  offline = true
  await vm.row().search()
  await vm.write('submit', yes)
  assert.match(vm.error.value, /先查询/)
  await vm.write('save')
  assert.deepEqual(vm.writes.map(write => write.action), ['save'])
})
test('returning to the same code restores only its own declaration facts', async t => {
  const vm = hsSetup(t, (_, { code }) => ({ items: [{ ...wig, hs_code: code }] }))
  await vm.read()
  await settle()
  vm.row().edit(2, '真发')
  vm.item().extra.qtyLegalFirst = '0.50001'
  vm.item().hs_code = '6704'
  vm.item().hs_code = '6704110000'
  await settle()
  assert.equal(vm.item().extra.model, '||||||')
  assert.equal(vm.item().extra.qtyLegalFirst, '0.2')
  vm.item().hs_code = wig.hs_code
  await settle()
  assert.equal(vm.item().extra.model, '||真发||||')
  assert.equal(vm.item().extra.qtyLegalFirst, '0.50001')
})

test('HS lookup forwards invoice, selected shipment and abort signal without writing a declaration', async t => {
  const signal = new AbortController().signal
  const query = { shipment_id: 3, code: '', name: '假发' }
  const calls = []
  const { vm: { invoiceDeclarations } } = viewController(t, '../../src/api/invoiceShipping.js', 'invoiceDeclarations', {
    './clients': { invoiceShippingClient: { async post(...args) { calls.push(args); return { data: { items: [wig] } } } } },
  })
  assert.deepEqual(await invoiceDeclarations.lookupHs(10, query, signal), { items: [wig] })
  assert.deepEqual(calls, [['/10/declarations/hs-code', query, { showLoading: false, suppressToast: true, signal }]])
})

test('invalid precision and excess lines are blocked before submission confirmation', async t => {
  const vm = hsSetup(t, () => ({ items: [wig] }))
  await vm.read()
  await settle()
  vm.item().extra.qtyLegalFirst = '0.200001'
  await vm.write('submit', () => assert.fail('unexpected confirmation'))
  assert.match(vm.error.value, /五位/)
  vm.form.value.items.push(...Array(20).fill(vm.item()))
  await vm.write('submit', () => assert.fail('unexpected confirmation'))
  assert.match(vm.error.value, /20 行/)
})

test('saved automatic name follows the new code after reopen, an edited name survives', async t => {
  const vm = hsSetup(t, (_, { code }) => ({ items: [{ ...wig, hs_code: code, name_cn: code === wig.hs_code ? wig.name_cn : '化纤假发' }] }))
  await vm.read()
  await settle()
  await vm.write('save')
  await vm.read()
  await settle()
  vm.item().hs_code = '6704110000'
  await settle()
  assert.equal(vm.item().name_cn, '化纤假发')
  vm.item().name_cn = '定制发套'
  await vm.write('save')
  await vm.read()
  await settle()
  vm.item().hs_code = wig.hs_code
  await settle()
  assert.equal(vm.item().name_cn, '定制发套')
})

test('invalid edits stay visible and prevent saving stale values, even after other edits and repeat lookup', async t => {
  const vm = hsSetup(t, () => ({ items: [wig] }), { extra: { knockdownUnit: '011', model: '0|1|人发|18|||' } })
  await vm.read()
  await settle()
  await vm.write('save')
  await settle()
  vm.row().edit(2, '混合|纤维')
  assert.equal(vm.dirty.value, true)
  vm.row().edit(3, '20|英寸')
  vm.row().edit(3, '20')
  await vm.row().search()
  for (const action of ['save', 'submit']) {
    await vm.write(action, () => assert.fail('invalid edits must not reach confirmation'))
    assert.match(vm.error.value, /制作材料.*竖线/)
  }
  assert.equal(vm.row().invalid[2], '混合|纤维')
  vm.row().edit(2, '混合纤维')
  await vm.write('submit', yes)
  assert.deepEqual(vm.writes.map(w => w.action), ['save', 'submit'])
  assert.equal(vm.writes[1].body.form.items[0].extra.model, '0|1|混合纤维|20|||')
})

test('simultaneous exact queries share a shipment batch, independent row cancellation and shipment change are safe', async t => {
  const calls = []
  const scope = effectScope()
  t.after(() => scope.stop())
  const vm = scope.run(() => useInvoiceDeclaration(10, 1, {
    read(_, id) {
      const result = sample({ shipment_id: id, hs_lookup: true })
      const form = result.selected.form
      form.items = [wig.hs_code, '6704110000', wig.hs_code].map(hs_code => ({ ...form.items[0], hs_code, name_cn: '', extra: {} }))
      return result
    },
    lookupHs(_, query, signal) { return new Promise(resolve => calls.push({ query, signal, resolve })) },
  }))
  await vm.read()
  await settle()
  assert.deepEqual(calls.map(c => c.query), [{ shipment_id: 1, codes: [wig.hs_code, '6704110000'] }])
  const [first, second, last] = vm.form.value.items
  first.hs_code = '6704'
  assert.equal(calls[0].signal.aborted, false)
  calls[0].resolve({ items: [wig, { ...wig, hs_code: '6704110000', name_cn: '化纤假发' }] })
  await settle()
  assert.deepEqual([first.name_cn, second.name_cn, last.name_cn], ['', '化纤假发', wig.name_cn])
  await vm.read(2)
  await settle()
  assert.equal(calls[1].query.shipment_id, 2)
  await vm.read(1)
  await settle()
  assert.equal(calls[1].signal.aborted, true)
  calls[1].resolve({ items: [wig] })
  await settle()
  assert.equal(vm.form.value.items[0].name_cn, '')
})

test('exact lookup groups at most twenty unique codes and retains single-code request shape', async t => {
  const calls = []
  const vm = hsSetup(t, (_, query) => {
    calls.push(query)
    return { items: (query.codes || [query.code]).map(hs_code => ({ ...wig, hs_code })) }
  }, { hs_code: '' })
  await vm.read()
  const codes = Array.from({ length: 21 }, (_, index) => String(6704200000 + index))
  vm.form.value.items = codes.map(hs_code => ({ hs_code, extra: {} }))
  await settle()
  assert.deepEqual(calls, [{ shipment_id: 1, codes: codes.slice(0, 20) }, { shipment_id: 1, code: codes[20], name: '' }])
  for (const item of vm.form.value.items) assert.equal(vm.hsRows.get(item).match.hs_code, item.hs_code)
})

test('opening a declaration uses current issues and clears the create receipt on save or switch', async t => {
  const current = [{ item: 1, field: 'name_cn', msg: '请核对中文品名。' }]
  const invoiceDeclarations = {
    read: async (_, id) => sample({ shipment_id: id, issues: id === 1 ? current : [] }),
    write: async () => sample({ status: 'draft', revision: 'v2', issues: [] }),
  }
  const { vm, messages } = viewController(t, '../../src/views/invoice/components/InvoiceDeclarationDialog.vue',
    'read, act, change, issues, initialNotice', {
      '@props': { invoice: { id: 10 }, shipmentId: 1,
        autoDeclaration: { shipment_id: 1, message: '请核对', issues: [{ item: 0, msg: '旧提示' }] } },
      '@/api/invoiceShipping': { invoiceDeclarations },
      '../composables/useInvoiceDeclaration': { declarationKindLabel, useInvoiceDeclaration },
    })
  await vm.read()
  assert.deepEqual(vm.issues.value, current)
  await vm.act('save')
  assert.deepEqual(vm.issues.value, [])
  assert.equal(vm.initialNotice.value, undefined)
  assert.deepEqual(messages[0], { event: 'declaration-updated', args: [1] })
  await vm.change(2)
  assert.deepEqual(vm.issues.value, [])
  assert.equal(vm.initialNotice.value, undefined)
})
