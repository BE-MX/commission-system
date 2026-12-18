import { expect, it } from 'vitest'
import { validMustAskProgress } from '@/shared/replyValidation'

it('accepts missing, null, empty, and ordered checklist progress', () => {
  expect(validMustAskProgress(undefined)).toBe(true)
  expect(validMustAskProgress(null)).toBe(true)
  expect(validMustAskProgress({ items: [], next_key: null })).toBe(true)
  expect(validMustAskProgress({ next_key: 'beta', items: [
    { key: 'alpha', label: 'Alpha', status: 'collected' },
    { key: 'beta', label: 'Beta', status: 'pending' },
  ] })).toBe(true)
  expect(validMustAskProgress({ next_key: '键'.repeat(64), items: [
    { key: '键'.repeat(64), label: '😀'.repeat(128), status: 'pending' },
  ] })).toBe(true)
})

it('rejects malformed checklist progress without accepting it as old-backend data', () => {
  expect(validMustAskProgress({ items: [], next_key: 'beta' })).toBe(false)
  expect(validMustAskProgress({ items: [{ key: 'alpha', label: 'Alpha', status: 'unknown' }], next_key: 'alpha' })).toBe(false)
  expect(validMustAskProgress({ items: [
    { key: 'alpha', label: 'Alpha', status: 'pending' },
    { key: 'alpha', label: 'Duplicate', status: 'pending' },
  ], next_key: 'alpha' })).toBe(false)
  expect(validMustAskProgress({ items: [{ key: 'alpha', label: 'Alpha', status: 'collected' }], next_key: 'alpha' })).toBe(false)
})
