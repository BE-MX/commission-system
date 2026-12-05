import assert from 'node:assert/strict'
import test from 'node:test'
import { effective, parsePrice, percentagePrice, planBatch, priceImpact, suggestedRate, typicalMarkups } from '../src/views/portal/priceWorkbench.mjs'

const row = (id, options = {}) => ({
  id, family_code: 'ktip', family_name: 'K Tip', grade: 'standard', status: 'published',
  standard_price: '30.0000', unit_price: null, quote_amount: '30.0000',
  default_amount: '30.0000', override_unavailable: null, ...options,
})
const money = value => BigInt(parsePrice(value).value.replace('.', ''))

test('decimal inputs and percentage thresholds preserve half-up and reject out-of-range results', () => {
  assert.equal(parsePrice(' ４８．２９ ').value, '48.2900')
  assert.equal(parsePrice(' ').value, null)
  assert.match(parsePrice('100000000.0000').reason, /8 位/)
  assert.match(parsePrice('3.01234').reason, /4 位/)
  assert.match(parsePrice('-2.0000').reason, /大于 0/)
  assert.equal(percentagePrice(money('35.855'), 0n), money('35.86'))
  assert.equal(percentagePrice(money('9.9995'), 0n), money('10'))
  assert.equal(percentagePrice(money('10.005'), 0n), money('10.01'))
  assert.equal(percentagePrice(money('1.2665'), 0n), money('1.267'))
  const invalid = planBatch([row('max', { standard_price: '99999999.9000' })], new Map(), 'standard', '1')
  assert.match(invalid.error, /超出/)
})

test('batch skip reasons distinguish missing standard, blocked rule, and withdrawn products', () => {
  const scoped = [
    row('missing', { standard_price: null, quote_amount: null, default_amount: null, override_unavailable: 'standard' }),
    row('rule', { quote_amount: null, default_amount: null, override_unavailable: 'rule' }),
    row('nonpositive', { quote_amount: null, default_amount: null }),
    row('withdrawn', { status: 'disabled' }),
    row('valid'),
  ]
  const delta = planBatch(scoped, new Map(), 'delta', '0.005')
  assert.equal(delta.missingStandard, 1)
  assert.equal(delta.noQuote, 2)
  assert.equal(delta.withdrawn, 1)
  assert.deepEqual(delta.changes.map(change => change.change.unit_price), ['30.0050'])
  const set = planBatch(scoped, new Map(), 'set', '31')
  assert.equal(set.unquotable, 2)
  assert.equal(set.changes.length, 4)
  const blocked = new Map([['rule', { unit_price: '31.0000' }]])
  assert.equal(effective(scoped[1], blocked), null)
  const standard = planBatch(scoped, new Map(), 'standard', '10')
  assert.equal(standard.unquotable, 1)
  assert.equal(standard.missingStandard, 1)
})

test('relative comparisons use saved quotes, ignore no-quote rows, and require a usable strict majority within one series', () => {
  const base = [row('a', { unit_price: '33.0000', quote_amount: '33.0000' }),
    row('b', { unit_price: '32.9000', quote_amount: '32.9000' }),
    row('c', { unit_price: '28.0000', quote_amount: '28.0000' }),
    row('d', { family_code: 'tape', family_name: 'Tape Hair' })]
  const typical = typicalMarkups(base)
  assert.equal(suggestedRate(base.slice(0, 3), typical), 10)
  assert.equal(suggestedRate(base, typical), null)
  assert.equal(typicalMarkups(base.slice(1, 3)).size, 0)
  const item = row('compare')
  const draft = new Map([[item.id, { unit_price: '33.0000' }]])
  const batch = planBatch([item], draft, 'delta', '3.005')
  assert.equal(batch.changes[0].change.unit_price, '36.0050')
  assert.equal(batch.impact.large.length, 1)
  assert.equal(priceImpact([item], new Map([[item.id, { unit_price: '36.0000' }]])).large.length, 0)
  const impact = priceImpact([item], new Map([[item.id, { unit_price: '29.0000' }]]), [
    { item_ids: ['else'] }, { item_ids: [item.id] },
  ])
  assert.equal(impact.requests.length, 1)
  assert.equal(impact.below.length, 1)
})
