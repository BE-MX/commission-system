import assert from 'node:assert/strict'
import test from 'node:test'
import {
  canPlayFestival, claimFestivalDay, festivalDensity, festivalPreviewQuery, getFestival, parseFestivalPreview,
} from '../src/components/festival/festivalCalendar.js'

test('Christmas runs on December 25 in Beijing, even for a browser in a different time zone', () => {
  assert.equal(getFestival(new Date('2026-12-24T07:59:59-08:00')), null)
  assert.equal(getFestival(new Date('2026-12-24T08:00:00-08:00'))?.id, 'xmas')
  assert.equal(getFestival(new Date('2026-12-25T07:59:59-08:00'))?.id, 'xmas')
  assert.equal(getFestival(new Date('2026-12-25T08:00:00-08:00')), null)
})

test('New Year crosses the UTC year boundary and stays active through Beijing January 4', () => {
  assert.equal(getFestival(new Date('2026-12-31T15:59:59Z')), null)
  assert.equal(getFestival(new Date('2026-12-31T16:00:00Z'))?.year, '2027')
  for (const day of ['01', '02', '03', '04']) {
    assert.equal(getFestival(new Date(`2027-01-${day}T12:00:00+08:00`))?.id, 'newyear')
  }
  assert.equal(getFestival(new Date('2027-01-04T15:59:59Z'))?.id, 'newyear')
  assert.equal(getFestival(new Date('2027-01-04T16:00:00Z')), null)
})

test('explicit preview dates are validated and use the same calendar', () => {
  const now = new Date('2026-12-07T08:00:00Z')
  for (const invalid of ['2027-02-29', '2027-02-30', '2026-13-01', '2027-1-01', 'xmas', ['2026-12-25']]) {
    assert.equal(parseFestivalPreview(invalid), null)
  }
  assert.equal(parseFestivalPreview('2028-02-29'), '2028-02-29')
  assert.equal(getFestival(now, parseFestivalPreview('2026-12-25'))?.id, 'xmas')
  assert.equal(getFestival(now, parseFestivalPreview('2026-12-22')), null)
})

test('the playback record is per account, per Beijing date, and isolated from previews', () => {
  const values = new Map()
  const storage = { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) }
  assert.equal(claimFestivalDay(storage, 16, '2027-01-01', { preview: true }), true)
  assert.equal(claimFestivalDay(storage, 16, '2027-01-02', { preview: true }), true)
  assert.equal(claimFestivalDay(storage, 16, '2027-01-01', { preview: true }), false)
  assert.equal(claimFestivalDay(storage, 16, '2027-01-01'), true)
  assert.equal(claimFestivalDay(storage, 16, '2027-01-01'), false)
  assert.equal(claimFestivalDay(storage, 18, '2027-01-01'), true)
  assert.equal(claimFestivalDay(storage, 16, '2027-01-02'), true)
  assert.equal(claimFestivalDay(storage, 16, '2027-01-01'), false)
})

test('disabled decoration, background tabs, reduced motion and anonymous pages cannot claim a play', () => {
  const options = { theme: { id: 'xmas' }, userId: 16, hidden: false, reducedMotion: false }
  assert.equal(canPlayFestival(options), true)
  for (const blocked of [{ theme: null }, { userId: null }, { hidden: true }, { reducedMotion: true }]) {
    assert.equal(canPlayFestival({ ...options, ...blocked }), false)
  }
})

test('mobile and low-spec hardware use the reduced particle budget', () => {
  assert.deepEqual(festivalDensity(1440, 8, 8), { small: false, lite: false })
  assert.deepEqual(festivalDensity(390, 8, 8), { small: true, lite: true })
  assert.deepEqual(festivalDensity(1440, 4, 8), { small: false, lite: true })
  assert.deepEqual(festivalDensity(1440, 8, 4), { small: false, lite: true })
  assert.deepEqual(festivalDensity(1440, undefined, undefined), { small: false, lite: false })
  assert.deepEqual(festivalDensity(1440, 4, undefined), { small: false, lite: true })
  assert.deepEqual(festivalDensity(1440, 8, undefined), { small: false, lite: false })
  assert.deepEqual(festivalDensity(1440, 8, 8, true), { small: false, lite: true })
})

test('only platform administrators can use either override in production', () => {
  const query = { festivalDate: '2026-12-25', lite: '1' }
  for (const user of [
    undefined, { roles: [] }, { roles: 'admin' }, { roles: { name: 'admin' } },
    { roles: ['sales'], permissions: ['expo:admin'] },
  ]) {
    assert.deepEqual(festivalPreviewQuery(query, null, false, user), { preview: null, forceLite: false })
  }
  for (const role of ['admin', 'super_admin']) {
    assert.deepEqual(festivalPreviewQuery(query, null, false, { roles: [role] }), { preview: '2026-12-25', forceLite: true })
  }
  assert.deepEqual(festivalPreviewQuery({}, query, true), { preview: '2026-12-25', forceLite: true })
  assert.deepEqual(festivalPreviewQuery({}, null, true), { preview: null, forceLite: false })
})
