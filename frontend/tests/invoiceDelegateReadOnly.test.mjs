import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { parse as parseSfc } from '@vue/compiler-sfc'
import { parse } from '@vue/compiler-dom'

function controls(file) {
  const text = fs.readFileSync(new URL(`../src/views/invoice/${file}`, import.meta.url), 'utf8')
  const root = parse(parseSfc(text).descriptor.template.content)
  const found = []
  function visit(node, conditions = []) {
    const condition = node.props?.find(p => p.type === 7 && p.name === 'if')?.exp?.content
    const current = condition ? [...conditions, condition] : conditions
    const events = node.props?.filter(p => p.type === 7 && p.name === 'on').map(p => p.exp?.content || '') || []
    if (events.length) found.push({ events: events.join(';'), conditions: current })
    for (const child of node.children || []) visit(child, current)
  }
  visit(root)
  return { text, found }
}
const list = controls('InvoiceManage.vue')
const visible = (control, row) => control.conditions.every(condition => Function('row', 'column', 'invoiceIsLocal', 'usesRelatedInvoiceDeletion', 'isMobile', `return (${condition})`)(row, { key: 'invoice_no' }, value => value.local, () => false, false))
// 宽屏分支（isMobile=false）承载桌面操作列；手机「⋯」菜单的同等条件由 invoiceMobile.test.mjs 逐项比对

for (const [action, pattern, row] of [
  ['edit', /^openEdit\(row.id\)$/, {}],
  ['sync', /^validateAndSync/, {}],
  ['uncertain sync recovery', /resolveUncertain/, { sync_status: 'sync_uncertain' }],
  ['shipment creation', /shipmentInvoice = row/, { order_type: 'presale' }],
  ['cancellation', /openLifecycle/, {}],
  ['deletion', /removeInvoice/, { status: 'draft' }],
  ['local fulfillment', /router.push.*invoice\/native/, { local: true }],
]) {
  test(`delegate-only readable invoices hide ${action} without changing ordinary rows`, () => {
    const targets = list.found.filter(control => pattern.test(control.events))
    assert.ok(targets.length, action)
    assert.ok(targets.every(control => !visible(control, { ...row, delegate_read_only: true })))
    assert.ok(targets.some(control => visible(control, { ...row, delegate_read_only: false })))
  })
}

test('delegate-only rows retain invoice details, logs and all export actions', () => {
  for (const pattern of [/invoiceDetailRef.open/, /openSyncLogs/, /handleExport\('excel'/, /handleExport\('pdf'/, /handleExport\('print'/]) {
    const targets = list.found.filter(control => pattern.test(control.events))
    assert.ok(targets.length, pattern.toString())
    assert.ok(targets.some(target => visible(target, { delegate_read_only: true })))
  }
})

test('delegate-only details show remark text and hide remark edits and returns', () => {
  const detail = controls('components/InvoiceDetailDialog.vue')
  const returns = detail.found.find(control => control.events === 'createReturn')
  assert.ok(returns)
  assert.equal(Function('order', `return (${returns.conditions.at(-1)})`)({ xiaoman_order_id: '1', delegate_read_only: true }), false)
  assert.equal(Function('order', `return (${returns.conditions.at(-1)})`)({ xiaoman_order_id: '1', delegate_read_only: false }), true)
  const order = controls('components/InvoiceDetailOrder.vue')
  assert.match(order.text, /<p v-if="order.delegate_read_only"[^>]*>\{\{ order.remark \|\| '暂无备注' \}\}<\/p><DocumentRemarkEditor v-else/)
})


test('direct editor entry rejects freshly read delegate-only invoices before loading editor data', async () => {
  const source = fs.readFileSync(new URL('../src/views/invoice/composables/useInvoiceEditor.js', import.meta.url), 'utf8')
  const body = source.replace(/\r/g, '').match(/async function openEdit\(id\) \{([\s\S]*?)\n  \}\n\n  function cancelEntry/)[1]
  const effects = []
  const execute = Function('getInvoice', 'msgWarning', 'resetForm', `let entrySequence = 0; return async id => {${body}}`)
  await execute(async () => ({ delegate_read_only: true }), message => effects.push(message), () => effects.push('reset'))(19)
  assert.equal(effects.length, 1)
  assert.match(effects[0], /仅可查看/)
})

for (const [action, pattern, row, allowed] of [
  ['edit', /^openEdit\(row.id\)$/, {}, true],
  ['sync', /^validateAndSync/, {}, true],
  ['uncertain recovery', /resolveUncertain/, { sync_status: 'sync_uncertain' }, false],
  ['shipment creation', /shipmentInvoice = row/, { order_type: 'presale' }, false],
  ['cancellation', /openLifecycle/, {}, false],
  ['deletion', /removeInvoice/, { status: 'draft' }, false],
  ['local fulfillment', /router.push.*invoice\/native/, { local: true }, false],
]) {
  test(`portal follow-up ${allowed ? 'allows' : 'hides'} ${action}`, () => {
    const targets = list.found.filter(control => pattern.test(control.events))
    assert.ok(targets.length)
    const followup = { ...row, delegate_read_only: false, delegate_portal_followup: true }
    assert.equal(targets.some(control => visible(control, followup)), allowed)
  })
}

test('portal follow-up details cannot create returns', () => {
  const target = controls('components/InvoiceDetailDialog.vue').found.find(control => control.events === 'createReturn')
  assert.equal(Function('order', `return (${target.conditions.at(-1)})`)({ xiaoman_order_id: '1', delegate_portal_followup: true }), false)
})

test('portal follow-up hides receipt and settlement write fields', () => {
  assert.match(list.text, /<InvoiceReceiptFields v-if="drawerVisible && !invoiceIsLocal\(form\) && !form.delegate_portal_followup"/)
  for (const file of ['components/InvoiceSettlementFields.vue', 'components/legacy/InvoiceLegacySettlementFields.vue']) {
    const root = parse(parseSfc(controls(file).text).descriptor.template.content)
    const fields = []
    function visit(node, hidden = false) {
      hidden ||= Boolean(node.props?.some(p => p.type === 7 && p.name === 'if' && p.exp?.content.includes('!form.delegate_portal_followup')))
      if (node.props?.some(p => p.type === 7 && p.name === 'model' && ['form.internal_received', 'form.internal_balance'].includes(p.exp?.content))) fields.push(hidden)
      for (const child of node.children || []) visit(child, hidden)
    }
    visit(root)
    assert.ok(fields.length)
    assert.ok(fields.every(Boolean))
  }
})

test('portal follow-up cannot manually close or resolve linked synchronization', () => {
  const { found } = controls('components/LinkedSyncResult.vue')
  for (const event of ['close', 'resolve', 'recheck']) {
    const target = found.find(control => control.events === `$emit('${event}')`)
    assert.ok(target.conditions.some(condition => condition.includes('!followupOnly')))
  }
})

test('portal follow-up payload omits financial fields and resets scope for the next invoice', async () => {
  const { emptyInvoiceForm, buildInvoicePayload } = await import('../src/views/invoice/composables/invoiceEditorState.js')
  const form = { ...emptyInvoiceForm(), items: [], delegate_portal_followup: true, receipt_draft: { amount: 10 }, internal_received: 10, internal_balance: 20 }
  const payload = buildInvoicePayload(form)
  for (const key of ['receipt_draft', 'internal_received', 'internal_balance', 'local_deposit_amount', 'local_deposit_charge']) assert.equal(Object.hasOwn(payload, key), false)
  const ordinary = buildInvoicePayload({ ...form, delegate_portal_followup: false })
  assert.equal(ordinary.internal_received, 10)
  assert.equal(ordinary.receipt_draft.amount, '10')
  Object.assign(form, emptyInvoiceForm())
  assert.equal(form.delegate_portal_followup, false)
})

test('delegate detail receipt remarks stay read-only for both delegated scopes', () => {
  assert.match(controls('components/InvoiceDetailDialog.vue').text, /:delegate-read-only="order.delegate_read_only \|\| order.delegate_portal_followup"/)
  assert.match(controls('components/InvoiceDetailReceipts.vue').text, /<p v-if="delegateReadOnly">.*?<\/p><DocumentRemarkEditor v-else/)
})
