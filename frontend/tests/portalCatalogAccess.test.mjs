import assert from 'node:assert/strict'
import test from 'node:test'
import {
  UNCLASSIFIED, accessStatus, canChangeGrant, catalogImpact, changeDraft, desiredGrant, matchesCatalogFilters,
} from '../src/views/portal/catalogAccessDraft.mjs'

const withdrawn = { id: 'old', family_code: 'tape', family_name: 'Tape Hair', grade: 'super',
  status: 'disabled', granted: true }
const restored = { id: 'restored', family_code: 'tape', family_name: 'Tape Hair', grade: 'super',
  status: 'published', granted: false, has_retained_price: true, has_standard_price: true }
const baseline = { id: 'new', status: 'published', granted: false, has_standard_price: true }

test('a withdrawn grant can be kept in the draft but an ungranted withdrawn item cannot be added', () => {
  const original = new Map()
  const removed = changeDraft(original, [withdrawn], false)
  assert.equal(accessStatus(withdrawn, removed), 'remove-withdrawn')
  assert.equal(canChangeGrant(withdrawn, true, removed), true)
  const kept = changeDraft(removed, [withdrawn], true)
  assert.equal(kept.size, 0)
  assert.equal(desiredGrant(withdrawn, kept), true)
  assert.equal(changeDraft(original, [{ ...withdrawn, granted: false }], true).size, 0)
  assert.equal(original.size, 0)
})

test('confirmation and overview distinguish withdrawn, recovered specific prices and default prices', () => {
  const items = [withdrawn, restored, baseline]
  const draft = changeDraft(changeDraft(new Map(), [restored, baseline], true), [withdrawn], false)
  const impact = catalogImpact(items, draft)
  assert.deepEqual(impact.retainedPrices, [restored])
  assert.equal(impact.byDefaultPrice, 1)
  assert.equal(impact.withdrawnRemoved, 1)
  assert.equal(impact.visible, 2)
  assert.equal(impact.retained, 0)
  assert.deepEqual(impact.matrixDelta.get('tape|super'), { added: 1, removed: 0 })
  assert.deepEqual(impact.groups[0], { key: 'tape|super', name: 'Tape Hair', grade: 'super', added: 1, removed: 1 })
  assert.equal(changeDraft(draft, items).size, 0)
})

test('series filters include unclassified products and compose with keyword and grade', () => {
  const filters = { family: 'tape', grade: 'super', length: '', weight: '', color_type: '', keyword: ' TAPE ' }
  assert.equal(matchesCatalogFilters(restored, filters), true)
  assert.equal(matchesCatalogFilters(restored, { ...filters, grade: 'standard' }), false)
  assert.equal(matchesCatalogFilters(baseline, { ...filters, family: UNCLASSIFIED, grade: '', keyword: '' }), true)
})
