import test from 'node:test'
import assert from 'node:assert/strict'
import { productImageSource } from '../src/state/productImage.mjs'
test('family covers accept only canonical local family paths and supported renditions', () => {
  const base = '/api/portal/v1/catalog/families/k_tip/image?version=7'
  assert.equal(productImageSource(base, 'full'), base + '&size=full')
  assert.equal(productImageSource(base + '&size=thumb', 'full'), base + '&size=full')
  for (const code of ['../secret', '%2e%2e', 'K_Tip', 'a-b', 'a'.repeat(33), '']) {
    assert.equal(productImageSource(`/api/portal/v1/catalog/families/${code}/image?version=1`), null)
  }
  for (const url of [base.replace('version=7', 'version=0'), base + '&token=x', 'https://evil.example' + base, base + '#fragment']) assert.equal(productImageSource(url), null)
})
