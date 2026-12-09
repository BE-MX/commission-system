import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { parse } from '@vue/compiler-sfc'
import { baseParse } from '@vue/compiler-dom'

const source = readFileSync(new URL('../src/views/invoice/InvoiceManage.vue', import.meta.url), 'utf8')
const template = baseParse(parse(source).descriptor.template.content)
function sourceGate(node) {
  if (node.type === 1) {
    const gate = node.props.find(p => p.type === 7 && p.name === 'if' && p.exp.content.includes('row.source_type'))
    if (gate && node.loc.source.includes('customerReconcileId = row.id')) return gate.exp.content
  }
  for (const child of node.children || []) {
    const gate = sourceGate(child)
    if (gate) return gate
  }
}
const gate = sourceGate(template)

test('actual order-list customer action excludes portal and unknown sources', () => {
  assert.ok(gate, 'Customer action must declare its supported sources in the real template')
  const visible = new Function('row', 'invoiceIsLocal', `return (${gate})`)
  const base = { order_type: 'stock', xiaoman_order_id: '123' }
  for (const source_type of ['manual', 'okki_screenshot', 'external_api']) {
    assert.equal(Boolean(visible({ ...base, source_type }, () => false)), true)
  }
  for (const source_type of ['portal', 'unknown', undefined]) {
    assert.equal(Boolean(visible({ ...base, source_type }, () => false)), false)
  }
  for (const change of [{ delegate_read_only: true }, { delegate_portal_followup: true },
    { order_type: 'presale' }, { xiaoman_order_id: null }]) {
    assert.equal(Boolean(visible({ ...base, source_type: 'manual', ...change }, () => false)), false)
  }
  assert.equal(Boolean(visible({ ...base, source_type: 'manual' }, () => true)), false)
})
