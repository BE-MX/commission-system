import assert from 'node:assert/strict'
import test from 'node:test'
import { effectScope, nextTick, reactive } from 'vue'
import { viewController } from './helpers/viewController.mjs'
import { createInvoiceSubmissionGuard } from '../src/views/invoice/composables/invoiceSubmissionGuard.js'
import { hasWaybillEntry, printStatus, waybillPayload, waybillStatus } from '../src/views/invoice/composables/invoiceWaybill.js'
import { useInvoiceWaybill } from '../src/views/invoice/composables/useInvoiceWaybill.js'
import { currentBeijingDate } from '../src/utils/datetime.js'

const accept = async () => true
const issued = (id, print_status = 'sent') => ({ id, carrier: 'DHL', status: 'created', tracking_no: 'DHL-' + id, print_status, print_job_id: id * 10 })
function response(...shipments) {
  const party = { phone: '12345678', company: '', email: '', address1: 'Main St', address2: '' }
  return {
    sandbox: false, carrier: 'DHL', revision: 'a'.repeat(64), shipment: shipments[0] || null, shipments,
    draft: {
      service: 'P', ship_date: currentBeijingDate(), currency: 'USD',
      shipper: { ...party, name: 'Sender', city: 'Qingdao', country: 'CN', state: '', postal_code: '' },
      recipient: { ...party, name: ' Jamie ', city: 'Miami', country: 'us', state: 'FL', postal_code: '33101' },
      weight_kg: '0.3', width_cm: '20', height_cm: '15', length_cm: '15',
      items: ['0.1', '0.2'].map(weight_kg => ({ description: 'Hair', origin: 'cn', hs_code: '', quantity: '2', unit_price: '3.1425', weight_kg })),
    },
  }
}
let sequence = 0
async function open(t, api, id = ++sequence) {
  const scope = effectScope()
  t.after(() => scope.stop())
  const vm = scope.run(() => useInvoiceWaybill(id, api, { value: true }))
  await vm.read()
  return { ...vm, id, close: () => scope.stop() }
}

test('production, stock and presale expose supported channels without checking warehouse or sync state', () => {
  for (const order_type of ['production', 'stock', 'presale']) {
    for (const carrier of ['DHL', 'FEDEX', 'FedEx']) for (const suffix of ['', '普货', '9610', '报关']) {
      const row = { order_type, express_channel: carrier + suffix }
      assert.equal(hasWaybillEntry(row), true)
      assert.equal(hasWaybillEntry({ ...row, delegate_read_only: true }), false)
      assert.equal(hasWaybillEntry({ ...row, delegate_portal_followup: true }), false)
    }
  }
  assert.equal(hasWaybillEntry({ express_channel: '顺丰', shipping_carrier: 'FEDEX' }), true)
  for (const express_channel of ['', '其他快递', '转发 DHL', 'DHL代理']) assert.equal(hasWaybillEntry({ express_channel }), false)
})

test('payload uses line net weights, positive numeric dimensions, normalized party data and shipment predecessor', () => {
  const { draft, revision } = response()
  const { body, errors } = waybillPayload(draft, 'DHL', revision, 4)
  assert.deepEqual(errors, {})
  assert.equal(body.previous_id, 4)
  assert.equal(body.revision, revision)
  assert.equal(body.recipient.country, 'US')
  assert.equal(body.recipient.name, 'Jamie')
  assert.equal(draft.recipient.name, ' Jamie ')
  assert.deepEqual(body.items[0], { description: 'Hair', origin: 'CN', hs_code: '', quantity: 2, unit_price: 3.1425, weight_kg: 0.1 })
  assert.equal(body.weight_kg, 0.3)
  assert.equal(body.height_cm, 15)
  for (const [carrier, service] of [['DHL', 'Y'], ['FEDEX', 'INTERNATIONAL_PRIORITY'], ['FEDEX', 'INTERNATIONAL_ECONOMY']]) {
    assert.deepEqual(waybillPayload({ ...draft, service }, carrier, revision, null).errors, {})
  }
})

test('invalid cross-border fields are identified before confirmation', () => {
  const { draft } = response()
  draft.items[0].hs_code = '123'
  draft.items[0].quantity = '1.5'
  draft.items[0].unit_price = '2.12345'
  draft.items[1].description = '中文'
  draft.items[1].weight_kg = 0.201
  draft.length_cm = '0.5'
  draft.recipient.state = 'Florida'
  draft.recipient.postal_code = ''
  draft.shipper.email = 'invalid'
  const { errors } = waybillPayload(draft, 'FEDEX', 'revision', null)
  assert.deepEqual(Object.keys(errors).sort(), ['service', 'items.0.hs_code', 'items.0.quantity', 'items.0.unit_price',
    'items.1.description', 'weight_kg', 'length_cm', 'recipient.state', 'recipient.postal_code', 'shipper.email'].sort())
})

test('shipping date uses the Beijing midnight boundary', t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-11T15:59:59Z') })
  const { draft } = response()
  assert.equal(draft.ship_date, '2026-12-11')
  assert.deepEqual(waybillPayload(draft, 'DHL', 'revision', null).errors, {})
  t.mock.timers.tick(1000)
  assert.ok(waybillPayload(draft, 'DHL', 'revision', null).errors.ship_date)
})

test('cancel, rapid clicks and pending printing never duplicate a shipment', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const writes = []
  let reads = 0
  const vm = await open(t, {
    read: async () => ++reads === 1 ? response() : response(issued(1)),
    create: async (_, body) => { writes.push(body); return response(issued(1, 'pending')) },
  })
  await vm.submit('create', async () => false)
  assert.equal(writes.length, 0)
  await Promise.all([vm.submit('create', accept), vm.submit('create', accept)])
  assert.equal(writes.length, 1)
  assert.equal(writes[0].previous_id, null)
  assert.equal(vm.canAdd.value, false)
  assert.equal(vm.canReprint.value, false)
  t.mock.timers.tick(2500)
  await Promise.resolve()
  assert.equal(reads, 2)
  assert.equal(vm.selected.value.print_status, 'sent')
  assert.equal(vm.canAdd.value, true)
  await vm.submit('create', accept)
  assert.equal(writes.length, 1)
  t.mock.timers.tick(10000)
  assert.equal(reads, 2)
})

test('a timeout and unchanged read stay locked across reopen until a new attempt is confirmed', async t => {
  let writes = 0
  let reply = response(issued(8))
  const api = { read: async () => reply, create: async () => { writes++; throw new Error('timeout') } }
  const vm = await open(t, api)
  vm.add()
  await vm.submit('create', accept)
  assert.equal(vm.uncertain.value, true)
  vm.close()
  const again = await open(t, api, vm.id)
  again.add()
  assert.equal(again.draft.value, null)
  await again.submit('create', accept)
  assert.equal(writes, 1)
  reply = response({ status: 'uncertain', id: 9 }, issued(8))
  await again.read()
  assert.equal(again.selected.value.id, 9)
  assert.equal(again.canAdd.value, false)
  assert.equal(again.draft.value, null)
  reply = response({ status: 'failed', id: 9 }, issued(8))
  await again.read()
  assert.equal(again.draft.value.recipient.name, ' Jamie ')
})

test('print failure preserves the original waybill and reprint only targets the chosen shipment', async t => {
  const calls = []
  const vm = await open(t, {
    read: async () => response(issued(15, 'failed'), issued(14)),
    create: async () => { calls.push('create') },
    reprint: async (_, id, jobId) => { calls.push([id, jobId]); return response(issued(15, 'failed'), issued(14, 'printing')) },
  })
  assert.equal(vm.canAdd.value, true)
  assert.equal(vm.draft.value, null)
  assert.equal(vm.canReprint.value, true)
  await vm.submit('create', accept)
  vm.select(14)
  await vm.submit('reprint', async () => false)
  assert.deepEqual(calls, [])
  await vm.submit('reprint', accept)
  assert.deepEqual(calls, [[14, 140]])
  assert.equal(vm.selected.value.id, 14)
  assert.equal(vm.canReprint.value, false)
  assert.equal(vm.canAdd.value, false)
})

test('a cancelled queue entry keeps the label and allows an explicitly confirmed new parcel', async t => {
  const writes = []
  const vm = await open(t, {
    read: async () => response(issued(17, 'cancelled')),
    create: async (_, body) => { writes.push(body); return response(issued(18), issued(17, 'cancelled')) },
  })
  assert.equal(vm.canReprint.value, true)
  assert.equal(vm.canAdd.value, true)
  await vm.submit('create', accept)
  assert.deepEqual(writes, [])
  vm.add()
  await vm.submit('create', async () => false)
  assert.deepEqual(writes, [])
  await vm.submit('create', accept)
  assert.equal(writes[0].previous_id, 17)
})

test('a new parcel requires a deliberate action, the latest revision and a fresh confirmation', async t => {
  const writes = []
  const vm = await open(t, {
    read: async () => response(issued(20), issued(19)),
    create: async (_, body) => { writes.push(body); return response(issued(21), issued(20), issued(19)) },
  })
  vm.select(19)
  vm.add()
  assert.equal(vm.draft.value, null)
  vm.select(20)
  vm.add()
  vm.draft.value.items.splice(1, 1)
  await vm.submit('create', accept)
  assert.equal(writes[0].previous_id, 20)
  assert.equal(writes[0].items.length, 1)
  assert.equal(vm.selected.value.id, 21)
  assert.equal(vm.draft.value, null)
})

test('server rejection keeps edits, conflict requires a lookup, and revoked permission discards sensitive state', async t => {
  let status = 422
  const fail = async () => { throw { response: { status, data: { detail: 'rejected' } } } }
  const vm = await open(t, {
    read: async () => status === 403 ? fail() : response({ id: 11, status: 'failed' }),
    create: fail,
  })
  vm.draft.value.recipient.name = 'Edited'
  await vm.submit('create', accept)
  assert.equal(vm.draft.value.recipient.name, 'Edited')
  assert.equal(vm.error.value, 'rejected')
  status = 409
  await vm.submit('create', accept)
  assert.equal(vm.draft.value, null)
  assert.equal(vm.needsRead.value, true)
  status = 403
  await vm.read()
  assert.equal(vm.data.value, null)
  assert.equal(vm.selected.value, undefined)
})

test('sandbox labels cannot print and blocking reasons disable new orders', async t => {
  const vm = await open(t, { read: async () => ({ ...response(issued(10, 'sandbox')), sandbox: true, blocking_reason: 'cancelled' }) })
  assert.equal(vm.draft.value, null)
  assert.equal(vm.canAdd.value, false)
  assert.equal(vm.canReprint.value, false)
})

async function openDialog(t, result, create) {
  const prompts = []
  const { vm, messages, exposed, auth } = viewController(t, '../../src/views/invoice/components/InvoiceWaybillDialog.vue',
    'read, autoDeclaration, draft, draftAccount, shipmentAccount, select, add, write, canAdd, canReprint', {
      '@props': { invoice: { id: ++sequence } },
      '@/api/invoiceShipping': { invoiceShipping: { read: async () => result, create } },
      '../composables/invoiceWaybill': { printStatus, waybillStatus },
      '../composables/useInvoiceWaybill': { useInvoiceWaybill },
      '@/utils/feedback': {
        confirmAction: async (message, title) => {
          prompts.push({ message, title })
          if (title === '确认重印面单') throw 'cancel'
        },
        isFeedbackCancelled: error => error === 'cancel',
      },
    })
  await vm.read()
  return { ...vm, prompts, messages, exposed, auth }
}

test('reprint uses the recorded DHL account, another parcel uses the current account, and neither is sent in the payload', async t => {
  const regular = { ...issued(2), dhl_account_label: '普货 / 报关 · 尾号 1100' }
  const legacy = { ...issued(1), dhl_account_label: '' }
  const current = '跨境电商 · 尾号 4243'
  const writes = []
  const vm = await openDialog(t, { ...response(regular, legacy), dhl_account_label: current }, async (_, body) => {
    writes.push(body)
    return { ...response({ ...issued(3), dhl_account_label: current }, regular, legacy), dhl_account_label: regular.dhl_account_label }
  })
  assert.equal(vm.draftAccount.value, '')
  assert.equal(vm.shipmentAccount.value, regular.dhl_account_label)
  await vm.write('reprint')
  assert.match(vm.prompts[0].message, /1100/)
  assert.doesNotMatch(vm.prompts[0].message, /4243/)
  vm.select(1)
  assert.equal(vm.shipmentAccount.value, '')
  await vm.write('reprint')
  assert.doesNotMatch(vm.prompts[1].message, /月结账号|1100|4243/)
  vm.select(2)
  vm.add()
  assert.equal(vm.draftAccount.value, current)
  await vm.write('create')
  assert.match(vm.prompts[2].message, /4243/)
  assert.doesNotMatch(vm.prompts[2].message, /1100/)
  assert.equal(writes.length, 1)
  assert.equal(writes[0].previous_id, 2)
  assert.doesNotMatch(JSON.stringify(writes[0]), /account|1100|4243/)
  assert.equal(vm.draftAccount.value, '')
  assert.equal(vm.shipmentAccount.value, current)
})

test('blocked DHL account never offers a draft or a new parcel and keeps old labels available', async t => {
  const previous = { ...issued(1), dhl_account_label: '普货 / 报关 · 尾号 1100' }
  for (const shipments of [[], [previous]]) {
    const vm = await openDialog(t, { ...response(...shipments), blocking_reason: 'DHL9610 未开通', dhl_account_label: '跨境电商' })
    assert.equal(vm.canAdd.value, false)
    vm.add()
    assert.equal(vm.draft.value, null)
    assert.equal(vm.draftAccount.value, '')
    await vm.write('create')
    assert.deepEqual(vm.prompts, [])
    assert.equal(vm.canReprint.value, !!shipments.length)
    assert.equal(vm.shipmentAccount.value, shipments[0]?.dhl_account_label || '')
  }
})

test('failed attempt and retry keep distinct DHL accounts, while FedEx never displays a DHL account', async t => {
  const failed = { ...issued(1), status: 'failed', dhl_account_label: '普货 / 报关 · 尾号 1100' }
  const result = { ...response(failed), dhl_account_label: '跨境电商 · 尾号 4243' }
  const vm = await openDialog(t, result, async () => response(issued(2)))
  assert.equal(vm.draftAccount.value, result.dhl_account_label)
  assert.equal(vm.shipmentAccount.value, failed.dhl_account_label)
  await vm.write('create')
  assert.match(vm.prompts[0].message, /4243/)
  assert.doesNotMatch(vm.prompts[0].message, /1100/)
  const fedex = { ...response(), carrier: 'FEDEX', dhl_account_label: result.dhl_account_label }
  fedex.draft.service = 'INTERNATIONAL_PRIORITY'
  const other = await openDialog(t, fedex, async () => response({ ...issued(3), carrier: 'FEDEX' }))
  assert.equal(other.draftAccount.value, '')
  await other.write('create')
  assert.match(other.prompts[0].message, /FEDEX/)
  assert.doesNotMatch(other.prompts[0].message, /月结账号|4243/)
})

test('the invoice list closes the private label when the reader loses the shipping permission', t => {
  const auth = reactive({ user: { id: 31 }, accessToken: 'fixture', roles: [], permissions: ['invoice:write', 'invoice_shipping:write'] })
  const { vm: { page } } = viewController(t, '../../src/views/invoice/composables/useInvoiceManagePage.js', 'page: useInvoiceManagePage()', {
    '@/stores/auth': { useAuthStore: () => auth },
    './invoiceSubmissionGuard': { createInvoiceSubmissionGuard },
  })
  page.waybillInvoice.value = { id: 12 }
  auth.permissions.pop()
  assert.equal(page.waybillInvoice.value, null)
})

test('read and write contracts keep shipment ids, print id and binary responses distinct from envelope data', async t => {
  const calls = []
  const client = {
    async get(path, options) { calls.push([path, options]); return { data: 'read' } },
    async post(path, body, options) { calls.push([path, options, body]); return { data: 'write' } },
  }
  const { vm: { invoiceShipping } } = viewController(t, '../../src/api/invoiceShipping.js', 'invoiceShipping', {
    './clients': { invoiceShippingClient: client },
  })
  const signal = new AbortController().signal
  assert.equal(await invoiceShipping.read(11, signal), 'read')
  assert.equal(await invoiceShipping.create(11, { previous_id: 10 }), 'write')
  assert.equal(await invoiceShipping.reprint(11, 10, 123), 'write')
  assert.deepEqual(await invoiceShipping.label(11, 10, signal), { data: 'read' })
  assert.deepEqual(await invoiceShipping.preview(11, 10, 3, signal), { data: 'read' })
  assert.deepEqual(calls.map(([path]) => path), ['/11', '/11', '/11/reprint', '/11/label', '/11/preview/3'])
  assert.deepEqual(calls[1][2], { previous_id: 10 })
  assert.deepEqual(calls[2][1].params, { shipment_id: 10, print_job_id: 123 })
  assert.ok(calls.slice(1, 3).every(([, options]) => options.timeout === 90000))
  for (const [, options] of calls.slice(3)) {
    assert.equal(options.responseType, 'blob')
    assert.equal(options.signal, signal)
    assert.deepEqual(options.params, { shipment_id: 10 })
  }
})

test('switching label pages discards a late image, keeps the PDF available, and never requests a new shipment', async t => {
  const calls = [], downloads = []
  let firstPage
  const invoiceShipping = {
    async preview(invoice, shipment, page, signal) {
      calls.push({ invoice, shipment, page, signal })
      if (page === 1) return new Promise(resolve => { firstPage = resolve })
      return { data: new Blob(['second'], { type: 'image/png' }) }
    },
    async label(invoice, shipment) { return { data: [invoice, shipment] } },
  }
  const { vm } = viewController(t, '../../src/views/invoice/components/InvoiceLabelPreview.vue', 'url, page, failed, download', {
    '@props': { invoiceId: 21, shipment: issued(301) },
    '@/api/invoiceShipping': { invoiceShipping },
    '@/utils/download': { downloadBlob: (response, name) => downloads.push([response.data, name]) },
  })
  vm.page.value = 2
  await nextTick()
  assert.equal(calls[0].signal.aborted, true)
  assert.deepEqual(calls.map(c => [c.invoice, c.shipment, c.page]), [[21, 301, 1], [21, 301, 2]])
  firstPage({ data: new Blob(['first']) })
  await nextTick()
  assert.equal(vm.failed.value, '')
  assert.equal(await (await fetch(vm.url.value)).text(), 'second')
  await vm.download()
  assert.deepEqual(downloads, [[[21, 301], 'DHL-301.pdf']])
})

test('only a confirmed eligible create returns a matching declaration to open, once', async t => {
  for (const status of ['needs_input', 'blocked', 'rejected', 'pending', 'uncertain', 'unavailable']) {
    const receipt = { shipment_id: 2, status, message: status, issues: [{ item: 1, msg: '请填写中文品名' }] }
    let latest = { ...response(issued(1)), auto_declare: true }
    let creates = 0
    const vm = await open(t, {
      read: async () => latest,
      create: async (_, body) => {
        creates++
        assert.equal(body.auto_declare, true)
        latest = { ...response(issued(2), issued(1)), auto_declare: true }
        return { ...latest, auto_declaration: receipt }
      },
      reprint: async () => ({ ...latest, auto_declaration: receipt }),
    })
    vm.add()
    const confirm = async body => body.auto_declare === true
    const [result, duplicate] = await Promise.all([vm.submit('create', confirm), vm.submit('create', confirm)])
    assert.equal(creates, 1)
    assert.equal(result, ['needs_input', 'blocked', 'rejected'].includes(status) ? receipt : undefined)
    assert.equal(duplicate, undefined)
    assert.equal(await vm.read(), undefined)
    assert.equal(vm.autoDeclaration.value, receipt)
    vm.select(1)
    assert.equal(vm.autoDeclaration.value, null)
    assert.equal(await vm.submit('reprint', accept), undefined)
    vm.select(2)
    vm.clearDeclaration(1)
    assert.equal(vm.autoDeclaration.value, receipt)
    vm.clearDeclaration(2)
    assert.equal(vm.autoDeclaration.value, null)
  }
})

test('ineligible or mismatched declarations never surface after a shipment write', async t => {
  for (const auto_declare of [undefined, false, true]) {
    let request
    const vm = await open(t, {
      read: async () => ({ ...response(), auto_declare }),
      create: async (_, body) => {
        request = body
        return { ...response(issued(1)), auto_declare,
          auto_declaration: { status: 'needs_input', shipment_id: auto_declare ? 2 : 1 } }
      },
    })
    assert.equal(await vm.submit('create', accept), undefined)
    assert.equal(Object.hasOwn(request, 'auto_declare'), auto_declare === true)
    assert.equal(vm.autoDeclaration.value, null)
  }
})

test('disposed dialog ignores a late auto declaration and reopening never replays it', async t => {
  let finish
  const vm = await open(t, {
    read: async () => ({ ...response(), auto_declare: true }),
    create: () => new Promise(resolve => { finish = resolve }),
  })
  const result = vm.submit('create', accept)
  await nextTick()
  vm.close()
  const issuedResponse = { ...response(issued(3)), auto_declare: true,
    auto_declaration: { shipment_id: 3, status: 'needs_input' } }
  finish(issuedResponse)
  assert.equal(await result, undefined)
  const reopened = await open(t, { read: async () => issuedResponse }, vm.id)
  assert.equal(reopened.autoDeclaration.value, null)
  assert.equal(reopened.selected.value.id, 3)
})

test('confirmation discloses the automatic submission and opens only the exact incomplete waybill', async t => {
  const auto_declare_hint = '建单后将自动提交申报。'
  const receipt = { shipment_id: 9, status: 'needs_input', issues: [{ item: 1, msg: '请填写中文品名。' }] }
  const vm = await openDialog(t, { ...response(), auto_declare: true, auto_declare_hint },
    async () => ({ ...response(issued(9)), auto_declare: true, auto_declaration: receipt }))
  await vm.write('create')
  assert.ok(vm.prompts[0].message.includes(auto_declare_hint))
  assert.deepEqual(vm.messages, [{ event: 'auto-declaration', args: [receipt] }])
  vm.exposed.clearDeclaration(9)
  assert.equal(vm.autoDeclaration.value, null)
})

test('a local reader without declaration permission does not receive declaration details or opt in', async t => {
  let sent
  const vm = await openDialog(t, { ...response(), auto_declare: true, auto_declare_hint: '自动提交申报。' },
    async (_, body) => {
      sent = body
      return { ...response(issued(9)), auto_declare: true, auto_declaration: { shipment_id: 9, status: 'blocked' } }
    })
  vm.auth.hasPermission = () => false
  await vm.write('create')
  assert.doesNotMatch(vm.prompts[0].message, /自动提交申报/)
  assert.equal(Object.hasOwn(sent, 'auto_declare'), false)
  assert.deepEqual(vm.messages, [])
})
