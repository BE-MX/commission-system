import assert from 'node:assert/strict'
import test from 'node:test'
import { isShippingCalculatorReady, SHIPPING_CALCULATOR_URL } from '../src/views/tracking/shippingCalculatorFrame.js'

test('only the configured calculator iframe can finish loading', () => {
  assert.equal(SHIPPING_CALCULATOR_URL, 'https://fee.leshine.cloud/')
  const frame = {}
  const ready = { origin: 'https://fee.leshine.cloud', source: frame, data: 'shipping-calculator:ready' }
  assert.equal(isShippingCalculatorReady(ready, frame), true)
  assert.equal(isShippingCalculatorReady({ ...ready, origin: 'https://other.example' }, frame), false)
  assert.equal(isShippingCalculatorReady({ ...ready, source: {} }, frame), false)
  assert.equal(isShippingCalculatorReady({ ...ready, data: 'unrelated-message' }, frame), false)
  assert.equal(isShippingCalculatorReady(ready, null), false)
})
