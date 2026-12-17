import test from 'node:test'
import assert from 'node:assert/strict'
import {
  accessoryColors, axisOptions, colorGroups, gradeOptions, isAccessory,
  lengthOptions, resolveAccessory, resolveSelection, switchNotice,
} from '../src/state/family.mjs'

const axes = [
  { label: 'Packaging', values: ['Bottle', 'Roll'] },
  { label: 'Size', values: ['4 mm', '5 mm'] },
]
const beads = axes[0].values.flatMap(pack => axes[1].values.flatMap(size =>
  [1, 3, 5, 6, 7, 8, 11, 13, 15].filter(n => pack !== 'Roll' || n !== 7).map(n => ({
    item_id: `${pack}-${size}-${n}`, option_values: [pack, size], color_code: '#' + n, color_key: String(n),
    color_label: '#' + n, availability: 'available', unit_price: '3.2100',
  }))))

test('only an array of axes identifies accessories, and only classified items supply choices', () => {
  assert.equal(isAccessory({ option_axes: [] }), true)
  assert.equal(isAccessory({ option_axes: null, sale_units: ['piece'] }), false)
  assert.equal(isAccessory({ category: 'accessory' }), false)
  const ungrouped = { ...beads[0], option_values: null }
  assert.deepEqual(axisOptions(axes, [ungrouped], [], 0), [])
  assert.deepEqual(accessoryColors([ungrouped], []), [])
  assert.deepEqual(resolveAccessory(axes, []), { optionValues: [], colorKey: null, variant: null })
})

test('34 bead variants default to Bottle, 4 mm, #1 and preserve API color order', () => {
  assert.equal(beads.length, 34)
  assert.deepEqual(resolveAccessory(axes, beads), { optionValues: ['Bottle', '4 mm'], colorKey: '1', variant: beads[0] })
  for (const size of axes[1].values) {
    assert.equal(accessoryColors(beads, ['Bottle', size]).length, 9)
    const colors = accessoryColors(beads, ['Roll', size])
    assert.deepEqual(colors.map(v => v.color_key), ['1', '3', '5', '6', '8', '11', '13', '15'])
    assert.deepEqual(accessoryColors([...colors].reverse(), ['Roll', size]), [...colors].reverse())
  }
})

test('automatic replacement becomes the current color when returning to Bottle', () => {
  const bottle = resolveAccessory(axes, beads, { colorKey: '7' })
  const roll = resolveAccessory(axes, beads, { ...bottle, optionValues: ['Roll', '4 mm'] })
  assert.equal(roll.colorKey, '1')
  assert.equal(switchNotice(bottle.variant, roll.variant, 'Roll'), '#7 isn’t available in roll. Showing #1.')
  assert.equal(switchNotice(bottle.variant, roll.variant, '5 mm'), '#7 isn’t available in 5 mm. Showing #1.')
  assert.equal(switchNotice(bottle.variant, roll.variant), '')
  const back = resolveAccessory(axes, beads, { ...roll, optionValues: ['Bottle', '4 mm'] })
  assert.equal(back.colorKey, '1')
  assert.equal(switchNotice(roll.variant, back.variant, 'Bottle'), '')
})

test('keep #6 across pack and size changes, even with a different alias or no stock', () => {
  const variants = beads.map(v => v.item_id === 'Roll-5 mm-6'
    ? { ...v, color_label: 'Sample shade', availability: 'unavailable' } : v)
  let current = resolveAccessory(axes, variants, { colorKey: '6' })
  for (const optionValues of [['Roll', '4 mm'], ['Roll', '5 mm'], ['Bottle', '5 mm'], ['Bottle', '4 mm']]) {
    const next = resolveAccessory(axes, variants, { optionValues, colorKey: current.colorKey })
    assert.deepEqual(next.optionValues, optionValues)
    assert.equal(next.colorKey, '6')
    assert.equal(switchNotice(current.variant, next.variant, optionValues[0]), '')
    if (next.variant.item_id === 'Roll-5 mm-6') {
      assert.equal(next.variant.color_label, 'Sample shade')
      assert.equal(next.variant.availability, 'unavailable')
    }
    current = next
  }
})

test('axes use family order and only values matching the prefix, including unavailable choices', () => {
  const variants = [...beads].reverse().filter(v => v.option_values[0] === 'Bottle' || v.option_values[1] === '5 mm')
    .map(v => v.option_values[0] === 'Bottle' ? { ...v, unit_price: null } : v)
  assert.deepEqual(axisOptions(axes, variants, [], 0), [
    { value: 'Bottle', available: false }, { value: 'Roll', available: true },
  ])
  assert.deepEqual(axisOptions(axes, variants, ['Roll', '4 mm'], 1), [{ value: '5 mm', available: true }])
  assert.deepEqual(resolveAccessory(axes, variants).optionValues, ['Roll', '5 mm'])
  assert.deepEqual(resolveAccessory(axes, variants, { optionValues: ['Bottle'] }).optionValues, ['Bottle', '4 mm'])
  assert.deepEqual(resolveAccessory(axes, variants, { optionValues: ['Roll', '4 mm'] }).optionValues, ['Roll', '5 mm'])
})

test('prefer stock with a price at every level, then the first remaining option', () => {
  const variants = beads.map(v => v.option_values[1] === '4 mm' || v.color_key === '1'
    ? { ...v, availability: 'unavailable' } : v.color_key === '3' ? { ...v, unit_price: null } : v)
  assert.equal(resolveAccessory(axes, variants).variant.item_id, 'Bottle-5 mm-5')
  assert.equal(resolveAccessory(axes, variants, { colorKey: '3' }).variant.item_id, 'Bottle-5 mm-3')
  for (const patch of [{ availability: 'unavailable' }, { unit_price: null }]) {
    const all = beads.map(v => ({ ...v, ...patch }))
    assert.equal(resolveAccessory(axes, all).variant, all[0])
    assert.equal(resolveAccessory(axes, all, { colorKey: '7' }).colorKey, '7')
  }
  const cotton = { ...beads[0], option_values: ['Cotton'] }
  const material = [{ label: 'Material', values: ['Cotton'] }]
  assert.deepEqual(resolveAccessory(material, [cotton], { optionValues: ['Nylon'] }),
    { optionValues: ['Cotton'], colorKey: '1', variant: cotton })
})

test('hair fixture retains its exact grade, length, grouped shades and resolved fields', () => {
  const solid = { item_id: 'a', grade: 'standard', grade_label: 'Standard Double Drawn', length: '18',
    color_key: '2', color_code: '#2', color_type: 'solid', availability: 'available', unit_price: '8.7600' }
  const piano = { ...solid, item_id: 'b', color_key: 'p2-8', color_code: '#P2/8', color_type: 'piano', availability: 'unavailable' }
  const hair = [piano, solid]
  assert.deepEqual(gradeOptions(hair), [{ value: 'standard', label: 'Standard Double Drawn', available: true }])
  assert.deepEqual(lengthOptions(hair, 'standard'), [{ value: '18', available: true }])
  assert.deepEqual(colorGroups(hair, 'standard', '18'), [
    { type: 'solid', label: 'Solid', colors: [solid] }, { type: 'piano', label: 'Piano', colors: [piano] },
  ])
  assert.deepEqual(resolveSelection(hair), { grade: 'standard', length: '18', colorKey: '2', variant: solid })
  assert.deepEqual(resolveSelection(hair, { colorKey: 'p2-8' }),
    { grade: 'standard', length: '18', colorKey: 'p2-8', variant: piano })
})
