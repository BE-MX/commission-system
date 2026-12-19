import test from 'node:test'
import assert from 'node:assert/strict'
import { assignBody, familyBody, isAccessory, packHint, specText, swatchSearch } from '../src/views/portal/familyConfiguration.mjs'
import { sourceOptions } from '../src/views/portal/mappingDraft.mjs'
import { proposalLine } from '../src/views/portal/proposalPreparation.mjs'

const thread = [{ label: 'Material', values: ['Nylon', 'Cotton'] }]
const beads = [{ label: 'Packaging', values: ['Bottle', 'Roll'] }, { label: 'Size', values: ['4 mm', '5 mm'] }]
const rules = { min_qty: 1, step_qty: 1, out_of_stock_below: '6.50', sort_order: 4, status: 'enabled', reason: 'review' }
const assignment = { item_ids: ['a', 'b', 'a'], grade: 'super', reason: ' review ' }

for (const [code, name, axes, values] of [
  ['thread', 'Thread', thread, ['Cotton']],
  ['micro_beads', 'Micro Beads', beads, ['Bottle', '4 mm']],
]) {
  test(`${code} saves shared rules and assigns exactly the selected options in axis order`, () => {
    const form = { ...rules, display_name: name, option_axes: axes, allowed_grades: ['super'], unit_weight_grams: '8' }
    const expected = { ...rules, display_name: name, allowed_grades: null, unit_weight_grams: null }
    assert.deepEqual(familyBody(form), expected)
    assert.deepEqual(familyBody({ ...expected, option_axes: axes }), expected)
    for (const change of [{ min_qty: 0 }, { step_qty: 2 }, { out_of_stock_below: '-1' }, { reason: '' }]) {
      assert.throws(() => familyBody({ ...form, ...change }))
    }
    assert.deepEqual(assignBody({ ...assignment, family_code: code, option_axes: axes, option_values: values }),
      { item_ids: ['a', 'b'], family_code: code, grade: null, option_values: values, reason: 'review' })
  })
}

test('missing and invalid choices identify the first affected axis', () => {
  const form = { ...assignment, family_code: 'micro_beads', option_axes: beads }
  assert.throws(() => assignBody({ ...assignment, family_code: 'thread', option_axes: thread }), { message: '请选择Material。' })
  for (const option_values of [[], ['Cotton'], [undefined, '4 mm']]) {
    assert.throws(() => assignBody({ ...form, option_values }), { message: '请选择Packaging。' })
  }
  for (const option_values of [['Bottle'], ['Roll', '6 mm'], ['Roll', 'Bottle']]) {
    assert.throws(() => assignBody({ ...form, option_values }), { message: '请选择Size。' })
  }
})

test('switching to hair or clearing sends no accessory fields', () => {
  const previous = { ...assignment, family_code: 'thread', option_axes: thread, option_values: ['Cotton'] }
  assert.deepEqual(assignBody({ ...previous, family_code: 'k_tip', option_axes: null }),
    { item_ids: ['a', 'b'], family_code: 'k_tip', grade: 'super', reason: 'review' })
  assert.deepEqual(assignBody({ ...previous, clear: true }),
    { item_ids: ['a', 'b'], family_code: null, grade: null, reason: 'review' })
  const hair = { ...rules, display_name: 'K Tip', unit_weight_grams: '1.50', allowed_grades: ['standard', 'super'] }
  assert.deepEqual(familyBody({ ...hair, option_axes: null, allowed_grades: ['super', 'standard'] }), hair)
  assert.throws(() => assignBody({ ...assignment, family_code: 'k_tip', grade: null }), { message: '请选择工艺档。' })
})

test('accessory hints use the sale unit when available and never infer grams', () => {
  assert.equal(isAccessory({ option_axes: [] }), true)
  assert.equal(isAccessory({ option_axes: null }), false)
  assert.equal(packHint({ option_axes: beads, sale_unit: null, step_qty: 1 }), '按商品单位，每步 1')
  assert.equal(packHint({ option_axes: thread, sale_unit: 'piece', step_qty: 2 }), '每步 2 piece')
  assert.equal(specText(['Bottle', '4 mm']), 'Bottle / 4 mm')
  assert.equal(specText(null), '')
})

test('swatch search uses family file names and keeps the hair prefix convention', () => {
  assert.equal(swatchSearch({ family_code: 'thread', color_code: '#1' }), 'swatch-thread-1')
  assert.equal(swatchSearch({ family_code: 'micro_beads', color_code: '1' }), 'swatch-beads-1')
  assert.equal(swatchSearch({ family_code: 'other', color_code: '#2-4' }), '2-4')
  assert.equal(swatchSearch({ family_code: null, color_code: '#2/4' }), '2')
  assert.equal(swatchSearch({ color_code: '#9A-1' }), '9A')
})

test('mapping and proposal labels omit only the empty measurements', () => {
  const item = { item_id: 'a', model_name: 'Sample', color_name: '#1', unit: 'piece', length: '', weight: '' }
  const mapping = changes => sourceOptions([{ ...item, ...changes }], 'sku')[0].label
  assert.equal(mapping({}), 'Sample / #1 · piece · a')
  assert.equal(mapping({ length: '18' }), 'Sample / #1 · 长度 18 · piece · a')
  assert.equal(mapping({ weight: '5g' }), 'Sample / #1 · 重量 5g · piece · a')
  assert.equal(mapping({ length: '18', weight: '5g' }), 'Sample / #1 · 长度 18 · 重量 5g · piece · a')
  assert.equal(proposalLine({ item_id: 'a', min_order_qty: 1, step_qty: 1, display_snapshot: item }, []).label, 'Sample / #1')
})
