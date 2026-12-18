import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  canBindVideos, groupVideoPreview, selectedChanges, videoBindBody, videoBindSummary, videoPreviewBody,
} from '../src/views/portal/colorVideos.mjs'

const target = {
  family_public_id: '11111111-1111-4111-8111-111111111111', grade: 'super', color_key: '1',
  video_asset_id: '9007199254740993', video_reference: '9007199254740993:' + 'v'.repeat(43),
  cover_asset_id: '12', cover_reference: '12:' + 'c'.repeat(43), shot_grade: 'standard',
}
const create = { ...target, public_id: null, expected_version: null }
const update = { ...target, grade: 'standard', public_id: '22222222-2222-4222-8222-222222222222', expected_version: 7 }
const display = { family_name: 'Genius Weft 20g', color_code: '#1', file_name: 'portal_video__genius_weft__standard__1.mp4' }
const items = [
  { ...display, ...update, action: 'update', row_version: 7, borrowed: false },
  { ...display, ...create, action: 'create', row_version: null, borrowed: true },
  { ...display, ...update, action: 'unchanged', family_public_id: '33333333-3333-4333-8333-333333333333' },
]
const reason = '核对视频和封面'

test('optional product filter follows the filename code schema', () => {
  assert.deepEqual(videoPreviewBody('  '), {})
  assert.deepEqual(videoPreviewBody(' genius_weft '), { product_code: 'genius_weft' })
  for (const code of ['A', 'a/b', 'a'.repeat(33)]) assert.throws(() => videoPreviewBody(code), /产品代码/)
})

test('group by target action, keeping separate rows that share a video', () => {
  const groups = groupVideoPreview({ items, conflicts: [] })
  assert.deepEqual(groups.create, [{ ...items[1], selected: true }])
  assert.deepEqual(groups.update, [{ ...items[0], selected: true }])
  assert.deepEqual(groups.unchanged, [items[2]])
  assert.equal(selectedChanges(groups).length, 2)
  assert.equal('selected' in items[1], false)
  assert.throws(() => groupVideoPreview({ items: [{ action: 'unknown' }], conflicts: [] }), /重新预览/)
})

test('any conflict prevents confirmation even when other changes are selected', () => {
  const conflicts = [{ file_name: 'duplicate.mp4', reason: '同名或同一档次色号有多条素材，请先消除重复。' }]
  const groups = groupVideoPreview({ items, conflicts })
  assert.deepEqual(groups.conflicts, conflicts)
  assert.equal(canBindVideos(groups, reason), false)
  assert.throws(() => videoBindBody(groups, reason))
})

test('no preview, no changes, blank or long reasons and oversized batches cannot be confirmed', () => {
  const groups = groupVideoPreview({ items, conflicts: [] })
  assert.equal(canBindVideos(null, reason), false)
  assert.equal(canBindVideos(groupVideoPreview({ items: [items[2]], conflicts: [] }), reason), false)
  for (const text of ['  ', 'x'.repeat(501)]) assert.equal(canBindVideos(groups, text), false)
  const many = groupVideoPreview({ items: Array(501).fill(items[1]), conflicts: [] })
  assert.equal(canBindVideos(many, reason), false)
  many.create[0].selected = false
  assert.equal(canBindVideos(many, 'x'.repeat(500)), true)
})

test('bind uses only selected changes and exact signed fields, preserving string IDs and version nulls', () => {
  const groups = groupVideoPreview({ items, conflicts: [] })
  assert.deepEqual(videoBindBody(groups, ' ' + reason + ' '), { items: [create, update], reason })
  groups.create[0].selected = false
  assert.deepEqual(videoBindBody(groups, reason), { items: [update], reason })
  groups.update[0].selected = false
  assert.equal(canBindVideos(groups, reason), false)
  assert.throws(() => videoBindBody(groups, reason))
})

test('success counts come from the server actions, including unchanged results', () => {
  assert.equal(videoBindSummary({ items: [{ action: 'update' }, { action: 'update' }, { action: 'unchanged' }] }),
    '已新建 0 条，更新 2 条，不变 1 条')
})
