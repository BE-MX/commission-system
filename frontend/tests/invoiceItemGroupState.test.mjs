import test from 'node:test'
import assert from 'node:assert/strict'
import { reactive } from 'vue'

import { emptyHairRow, emptyInvoiceForm, invoiceEditableItems, presaleHistoryNeedsArchiving, acceptSavedInvoiceLine, buildInvoicePayload, normalizeHairRow } from '../src/views/invoice/composables/invoiceEditorState.js'
import { ALL_ITEM_GROUPS, itemGroupNameError, suggestedItemGroupName, useInvoiceItemGroups } from '../src/views/invoice/composables/useInvoiceItemGroups.js'

function setup(form, prompts = [], names = []) {
  let sequence = 0
  return useInvoiceItemGroups(form, {
    today: () => '2026-10-27',
    newKey: () => `new-${++sequence}`,
    prompt: async (message, title, options) => {
      prompts.push(options)
      return { value: names.length ? names.shift() : options.inputValue }
    },
    confirm: async () => true,
    warn: () => {},
  })
}

test('new editor creates a Beijing-date default group and assigns imported rows', () => {
  const form = reactive({ ...emptyInvoiceForm(), items: [normalizeHairRow({ product_display: 'Imported' }), emptyHairRow()] })
  const api = setup(form)
  api.resetItemGroups({ id: null })

  assert.equal(form.item_groups.length, 1)
  assert.equal(form.item_groups[0].name, '2026-10-27')
  assert.equal(api.activeGroupKey.value, form.item_groups[0].key)
  assert.ok(form.items.every(row => row.group_key === form.item_groups[0].key))
  assert.equal(api.getTargetGroupKey(), form.item_groups[0].key)
  assert.equal(suggestedItemGroupName(form.item_groups, '2026-10-27'), '2026-10-27 追加 2')
})

test('custom create, rename and move preserve stable keys and only change display assignment', async () => {
  const form = reactive(emptyInvoiceForm())
  const prompts = []
  const api = setup(form, prompts, ['二次补单', '补单改名'])
  api.resetItemGroups({ id: null })
  const firstKey = form.item_groups[0].key
  form.items.push({ ...normalizeHairRow({ group_key: firstKey, product_display: 'Product' }), created_at: '2026-10-01T09:00:00' })

  const second = await api.createItemGroup()
  assert.equal(api.activeGroupKey.value, second.key)
  assert.equal(second.name, '二次补单')
  assert.equal(await api.renameItemGroup(second.key), true)
  assert.equal(second.key, form.item_groups[1].key)
  assert.equal(form.item_groups[1].name, '补单改名')
  assert.equal(api.moveRowsToGroup(form.items, second.key), true)
  assert.equal(form.items[0].group_key, second.key)
  assert.equal(form.items[0].created_at, '2026-10-01T09:00:00')
  assert.equal(itemGroupNameError('首批', form.item_groups, second.key), '')
})

test('non-empty groups cannot be deleted and saved editor keeps the active stable key', async () => {
  const form = reactive(emptyInvoiceForm())
  const api = setup(form)
  api.resetItemGroups({ id: null })
  const firstKey = form.item_groups[0].key
  form.items.push(normalizeHairRow({ group_key: firstKey, product_display: 'Product' }))
  assert.equal(await api.deleteItemGroup(firstKey), false)

  const second = await api.createItemGroup()
  api.moveRowsToGroup(form.items, second.key)
  assert.equal(await api.deleteItemGroup(firstKey), true)
  assert.equal(api.activeGroupKey.value, second.key)
  assert.equal(await api.deleteItemGroup(second.key), false)
  api.moveRowsToGroup(form.items, second.key)
  form.items.splice(0)
  api.resetItemGroups({ id: 42, item_groups: form.item_groups })
  assert.equal(api.activeGroupKey.value, second.key)
  api.resetItemGroups({ id: 42, item_groups: form.item_groups })
  assert.equal(api.activeGroupKey.value, second.key)
})


test('presale editor uses pending rows, including empty projection, without changing whole-order readers', () => {
  const items = [{ id: 1, quantity: 10 }]
  const pending = [{ id: 1, quantity: 3 }]
  assert.equal(invoiceEditableItems({ items, presale_pending_items: pending }), pending)
  assert.deepEqual(invoiceEditableItems({ items, presale_pending_items: [] }), [])
  assert.equal(invoiceEditableItems({ items, presale_edit_mode: 'whole_order' }), items)
})

test('shipped history keeps an empty group navigable and cannot enter editable payload', async () => {
  const form = reactive({ ...emptyInvoiceForm(), id: 42,
    item_groups: [{ key: 'old', name: '11-11' }, { key: 'next', name: '12-03' }],
    items: [normalizeHairRow({ group_key: 'next', quantity: 3, product_name: 'Pending' })],
    presale_history: [{ id: 1, group_key: 'old', product_name: 'Shipped', quantity: 7, amount: 70 }],
  })
  const api = setup(form)
  api.resetItemGroups({ id: 42 })
  assert.equal(api.groupCounts.value.old, 1)
  api.activeGroupKey.value = 'old'
  assert.deepEqual(api.getSourceItems('old'), [])
  assert.equal(await api.deleteItemGroup('old'), false)
  assert.equal(form.item_groups.length, 2)
  const payload = buildInvoicePayload(form)
  assert.equal(payload.items.length, 1)
  assert.equal(payload.items[0].quantity, 3)
  assert.equal('presale_history' in payload, false)
})


test('unarchived shipped segments require ordinary save even when only groups changed', () => {
  const data = { presale_pending_items: [], presale_history: [{ archived: false }] }
  assert.equal(presaleHistoryNeedsArchiving(data), true)
  assert.equal(presaleHistoryNeedsArchiving({ ...data, presale_history: [{ archived: true }] }), false)
  assert.equal(presaleHistoryNeedsArchiving({ ...data, presale_pending_items: null }), false)
  assert.equal(presaleHistoryNeedsArchiving(emptyInvoiceForm()), false)
})


test('pending writes declare authoritative shipped quantity and copied rows do not inherit it', () => {
  const source = normalizeHairRow({ id: 21, quantity: 4, product_name: 'Partial' })
  source.quantity_is_pending = true
  const copy = normalizeHairRow({ ...source, id: null })
  const form = { ...emptyInvoiceForm(), order_type: 'presale', items: [source, copy],
    presale_history: [{ id: 21, quantity: 6, archived: false }] }
  assert.deepEqual(buildInvoicePayload(form).expected_presale_shipped, { 21: 6 })
  assert.equal(copy.quantity_is_pending, undefined)
  assert.equal('expected_presale_shipped' in buildInvoicePayload({ ...form, presale_edit_mode: 'whole_order' }), false)
  assert.equal('expected_presale_shipped' in buildInvoicePayload({ ...form, items: [copy] }), false)
  acceptSavedInvoiceLine(source, { id: 22, created_at: '2026-12-03T12:00:00' })
  assert.equal(source.quantity_is_pending, false)
  assert.equal(source.quantity, 4)
  assert.equal('expected_presale_shipped' in buildInvoicePayload(form), false)
})
