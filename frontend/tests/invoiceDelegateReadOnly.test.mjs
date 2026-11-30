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
const visible = (control, row) => control.conditions.every(condition => Function('row', 'column', 'invoiceIsLocal', 'usesRelatedInvoiceDeletion', `return (${condition})`)(row, { key: 'invoice_no' }, value => value.local, () => false))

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
    const target = list.found.find(control => pattern.test(control.events))
    assert.ok(target, pattern.toString())
    assert.ok(visible(target, { delegate_read_only: true }))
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
