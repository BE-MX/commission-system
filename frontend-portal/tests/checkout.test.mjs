import test from 'node:test'
import assert from 'node:assert/strict'
import { additionalQuantity, additionalStockLabel, createCheckout, minimumQuantity, quantityFor, quoteDeadline } from '../src/state/checkout.mjs'
import { createSubmission } from '../src/state/submission.mjs'
import { PortalError } from '../src/api/client.mjs'
import { money, beijingTime } from '../src/presentation.mjs'

const item = { item_id: '11111111-1111-4111-8111-111111111111', model_name: 'Test weft', color_name: 'Test blonde', customer_sku: 'CUSTOM-01', unit_price: '35.2750', sale_unit: 'pack', min_order_qty: 3, step_qty: 2, availability: 'available' }
const key = '33333333-3333-4333-8333-333333333333'
const receipt = { request_id: key, request_no: 'TEST-001' }
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }
function setup(overrides = {}) {
  const listeners = new Set(), calls = [], values = new Map()
  const api = { session: { me: { account_public_id: key }, capabilities: { place_order: true } },
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener) },
    async validateQuantity() { return { max_order_qty: '100+' } },
    async quote(body) { calls.push(body); return { ...structuredClone(body), quote_id: key, content_hash: 'a'.repeat(64), currency: 'USD', status: 'valid', expires_at: '2026-09-30T12:10:00', product_amount: '141.10' } },
    async submit(id, body) { calls.push({ id, body }); return receipt },
    async orderByKey() { return receipt }, ...overrides }
  const storage = { getItem: k => values.get(k), setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k) }
  const submission = createSubmission({ api, storage, newKey: () => key })
  const checkout = createCheckout({ api, submission, now: () => Date.parse('2026-09-30T04:00:00Z') })
  const fill = async () => {
    await checkout.add(item, 4)
    for (const [field, value] of Object.entries({ contact_name: 'Test buyer', phone: '123456', address_line1: 'Test address', country_code: 'gb' })) checkout.delivery(field, value)
  }
  const clear = () => { api.session = null; for (const listener of listeners) listener({ reason: 'another-tab', session: null }) }
  return { api, checkout, submission, calls, storage, values, fill, clear }
}
test('minimum is a multiple of step, not an offset from minimum; no fractional/coerced quantity', () => {
  assert.equal(minimumQuantity(item), 4)
  assert.equal(quantityFor(item, '6'), 6)
  for (const value of [3, 5, 4.5, -4, 0, true, '4e0', '04', '10002']) assert.throws(() => quantityFor(item, value))
  assert.equal(minimumQuantity({ min_order_qty: 9999, step_qty: 10001 }), null)
})
test('cart merges same SKU, validates sum and copies server display; absent price blocks add', async () => {
  const { checkout } = setup(), product = { ...item }
  await checkout.add(product, 4); await checkout.add(product, 6); product.model_name = 'Changed outside'
  assert.equal(checkout.state.lines.length, 1); assert.equal(checkout.state.lines[0].quantity, 10)
  assert.equal(checkout.state.lines[0].model_name, 'Test weft')
  assert.throws(() => checkout.add(item, 10000))
  assert.throws(() => checkout.add({ ...item, unit_price: null }, 4))
})
test('additional stock hints only offer step-aligned quantities that meet the minimum', () => {
  const product = { ...item, min_order_qty: 17, step_qty: 5, max_order_qty: 99 }
  const remaining = quantity => additionalQuantity(product, [{ item_id: item.item_id, quantity }])
  assert.equal(remaining(75), 20)
  assert.equal(remaining(80), 0)
  assert.doesNotMatch(additionalStockLabel(remaining(80)), /up to/i)
})
test('the 100+ stock band gives no additional quantity when 95 are already selected', () => {
  const product = { ...item, step_qty: 1, max_order_qty: '100+' }
  const additional = additionalQuantity(product, [{ item_id: item.item_id, quantity: 95 }])
  assert.equal(additional, null)
  assert.equal(additionalStockLabel(additional), '')
})
test('stock of 35 blocks adding, merging and editing above 35', async () => {
  const { checkout } = setup({ async validateQuantity(id, quantity) {
    if (quantity > 35) throw new PortalError('STOCK_CHANGED', 'Max 35', { issues: [{ item_id: id, code: 'STOCK_CHANGED', max_order_qty: 35 }] })
    return { max_order_qty: 35 }
  } })
  const product = { ...item, step_qty: 1, min_order_qty: 1, max_order_qty: 35 }
  await assert.rejects(async () => checkout.add(product, 125), { code: 'STOCK_CHANGED' })
  assert.deepEqual(checkout.state.lines, [])
  await checkout.add(product, 30)
  await assert.rejects(async () => checkout.add(product, 6), { code: 'STOCK_CHANGED' })
  await assert.rejects(async () => checkout.quantity(product.item_id, 125), { code: 'STOCK_CHANGED' })
  assert.equal(checkout.state.lines[0].quantity, 30)
  await checkout.add(product, 5)
  assert.equal(checkout.state.lines[0].quantity, 35)
})
test('rechecks stock after a previous rejection and accepts restocked quantities', async () => {
  let stock = 35
  const checked = []
  const { checkout } = setup({ async validateQuantity(id, quantity) {
    checked.push(quantity)
    if (quantity > stock) throw new PortalError('STOCK_CHANGED', 'Stock changed', { issues: [{ item_id: id, code: 'STOCK_CHANGED', max_order_qty: stock }] })
    return { max_order_qty: stock >= 100 ? '100+' : stock }
  } })
  const product = { ...item, min_order_qty: 1, step_qty: 1, max_order_qty: 35 }
  await checkout.add(product, 35)
  await assert.rejects(async () => checkout.quantity(item.item_id, 36), { code: 'STOCK_CHANGED' })
  stock = 173
  await checkout.add({ ...product, availability: 'unavailable', max_order_qty: 0 }, 10)
  await checkout.quantity(item.item_id, 165)
  assert.deepEqual(checked, [35, 36, 45, 165])
  assert.equal(checkout.state.lines[0].quantity, 165)
  assert.equal(checkout.state.lines[0].max_order_qty, '100+')
})
test('quote and submission stock errors update every affected line and preserve the quantities', async () => {
  const other = { ...item, item_id: '22222222-2222-4222-8222-222222222222' }
  const problem = new PortalError('STOCK_CHANGED', 'Insufficient stock', { status: 409, issues: [
    { item_id: item.item_id, code: 'STOCK_CHANGED', max_order_qty: 35 },
    { item_id: other.item_id, code: 'STOCK_CHANGED', max_order_qty: '100+' },
  ] })
  for (const phase of ['quote', 'submit']) {
    const { checkout } = setup({ [phase]: async () => { throw problem } })
    await checkout.add(item, 126)
    await checkout.add(other, 126)
    await checkout.quote()
    if (phase === 'submit') { checkout.acknowledge(true); await checkout.submit() }
    assert.equal(checkout.state.error.code, 'STOCK_CHANGED')
    assert.deepEqual(checkout.state.lines.map(line => [line.quantity, line.max_order_qty]), [[126, 35], [126, '100+']])
  }
})
test('server sees the combined quantity, and a delayed check cannot write to a signed-out draft', async () => {
  const waiting = deferred(), checked = []
  const { checkout, clear } = setup({ async validateQuantity(id, total) {
    checked.push([id, total])
    return total === 30 ? { max_order_qty: 35 } : waiting.promise
  } })
  const product = { ...item, step_qty: 1, min_order_qty: 1, max_order_qty: 35 }
  await checkout.add(product, 30)
  const pendingCheck = checkout.add(product, 5)
  assert.deepEqual(checked, [[item.item_id, 30], [item.item_id, 35]])
  assert.equal(checkout.state.lines[0].quantity, 30)
  assert.throws(() => checkout.quantity(item.item_id, 33), { code: 'STOCK_CHECK_PENDING' })
  clear()
  waiting.resolve({ max_order_qty: 35 })
  assert.equal(await pendingCheck, false)
  assert.deepEqual(checkout.state.lines, [])
  assert.equal(checkout.state.checkingQuantity, false)
})
test('quote sends stable IDs/quantities only; server owns price; editing any detail discards quote and consent', async () => {
  const { checkout, fill, calls } = setup(); await fill(); await checkout.quote()
  assert.deepEqual(calls[0].items, [{ item_id: item.item_id, quantity: 4 }])
  assert.equal(calls[0].delivery.country_code, 'GB')
  checkout.acknowledge(true); checkout.details('remark', 'Changed')
  assert.equal(checkout.state.quote, null); assert.equal(checkout.state.acknowledged, false)
  await checkout.quote(); checkout.acknowledge(true); await checkout.quantity(item.item_id, 6)
  assert.equal(checkout.state.quote, null); assert.equal(checkout.state.acknowledged, false)
})
test('late quote after edit cannot overwrite current selection', async () => {
  const waiting = deferred(), { checkout, fill } = setup({ quote: () => waiting.promise }); await fill()
  const request = checkout.quote(); checkout.delivery('city', 'Updated')
  waiting.resolve({ quote_id: key }); await request
  assert.equal(checkout.state.quote, null); assert.equal(checkout.state.quoting, false)
})
test('logout clears cart/address/PO/quote and drops late results', async () => {
  const waiting = deferred(), { checkout, fill, clear } = setup({ quote: () => waiting.promise }); await fill(); checkout.details('customer_po', 'PRIVATE')
  const request = checkout.quote(); clear(); waiting.resolve({ quote_id: key }); await request
  assert.equal(checkout.state.lines.length, 0); assert.equal(checkout.state.delivery.contact_name, '')
  assert.equal(checkout.state.customer_po, ''); assert.equal(checkout.state.quote, null)
})
test('no submit without explicit confirmation; one frozen body; pending cart cannot mutate; success clears PII', async () => {
  const waiting = deferred(), { checkout, fill, values } = setup({ submit: () => waiting.promise }); await fill(); await checkout.quote()
  assert.throws(() => checkout.submit(), { code: 'CONFIRMATION_REQUIRED' })
  checkout.acknowledge(true); const request = checkout.submit()
  assert.throws(() => checkout.submit(), { code: 'SUBMISSION_PENDING' })
  assert.throws(() => checkout.quantity(item.item_id, 6), { code: 'SUBMISSION_PENDING' })
  assert.throws(() => checkout.delivery('city', 'changed'), { code: 'SUBMISSION_PENDING' })
  assert.equal([...values.values()][0], JSON.stringify({ key }))
  waiting.resolve(receipt); await request
  assert.equal(checkout.state.receipt.request_no, 'TEST-001'); assert.equal(checkout.state.lines.length, 0)
  assert.equal(checkout.state.delivery.address_line1, ''); assert.equal(values.size, 0)
})
test('unknown submission and 404 recovery cannot create a new checkout key', async () => {
  const { checkout, submission, fill } = setup({ submit: async () => { throw new PortalError('NETWORK', 'Unknown', { uncertain: true }) }, orderByKey: async () => { throw new PortalError('NOT_FOUND', 'Not found', { status: 404 }) } })
  await fill(); await checkout.quote(); checkout.acknowledge(true); await checkout.submit()
  assert.equal(checkout.state.submission.status, 'uncertain')
  assert.throws(() => checkout.add(item, 4), { code: 'SUBMISSION_PENDING' })
  assert.throws(() => checkout.submit(), { code: 'SUBMISSION_PENDING' })
  await submission.recover(); assert.equal(checkout.state.submission.status, 'uncertain')
})
test('known submit rejection preserves draft but invalidates review; session capability blocks ordering', async () => {
  const { checkout, api, fill } = setup({ submit: async () => { throw new PortalError('PRICE_CHANGED', 'Refresh your quote.', { status: 409 }) } })
  await fill(); await checkout.quote(); checkout.acknowledge(true); await checkout.submit()
  assert.equal(checkout.state.quote, null); assert.equal(checkout.state.lines.length, 1)
  assert.equal(checkout.state.error.code, 'PRICE_CHANGED')
  api.session.capabilities.place_order = false
  assert.throws(() => checkout.add(item, 4), { code: 'ORDERING_UNAVAILABLE' })
})
test('expired or malformed server quote never enables submit', async () => {
  for (const expires_at of ['2026-09-30T12:00:00', 'garbage']) {
    const { checkout, fill } = setup({ quote: async body => ({ ...body, quote_id: key, content_hash: 'a'.repeat(64), currency: 'USD', status: 'valid', expires_at }) })
    await fill(); await checkout.quote(); assert.equal(checkout.state.quote, null)
    assert.equal(checkout.state.error.code, 'QUOTE_UNAVAILABLE')
  }
})
test('Beijing timestamps retain intended instant; currency formatting preserves exact decimal strings', () => {
  assert.equal(quoteDeadline('2026-09-30T00:01:00'), Date.parse('2026-09-29T16:01:00Z'))
  assert.equal(quoteDeadline('2026-09-29T16:01:00Z'), quoteDeadline('2026-09-30T00:01:00'))
  assert.match(beijingTime('2026-09-29T16:01:00Z'), /30 Sept 2026, 00:01 \(Beijing\)/)
  assert.equal(money('999999999999999999.99'), 'USD 999,999,999,999,999,999.99')
  assert.equal(money(null), 'To be confirmed'); assert.equal(money('3.275'), 'To be confirmed')
})


test('unavailable rows preserve draft and recover after removal; foreign issue IDs are ignored', async () => {
  let unavailable = true
  const removed = '22222222-2222-4222-8222-222222222222'
  const { checkout, fill } = setup({ quote: async body => {
    if (unavailable) throw new PortalError('RESOURCE_NOT_FOUND', 'Remove unavailable products', { status: 404, issues: [
      { item_id: removed, code: 'ITEM_UNAVAILABLE' }, { item_id: 'foreign', code: 'ITEM_UNAVAILABLE' },
      { item_id: item.item_id, code: 'ARBITRARY' }, null] })
    return { ...body, quote_id: key, content_hash: 'a'.repeat(64), currency: 'USD', status: 'valid', expires_at: '2026-09-30T12:10:00', product_amount: '141.10' }
  } })
  await fill(); await checkout.add({ ...item, item_id: removed, model_name: 'Withdrawn weft' }, 4)
  checkout.details('customer_po', 'Keep PO')
  const delivery = structuredClone(checkout.state.delivery)
  await checkout.quote()
  assert.equal(checkout.state.lines.length, 2)
  assert.equal(checkout.state.lines.find(row => row.item_id === removed).unavailable, true)
  assert.equal(checkout.state.lines.find(row => row.item_id === item.item_id).unavailable, undefined)
  assert.throws(() => checkout.quantity(removed, 6), { code: 'ITEM_UNAVAILABLE' })
  assert.deepEqual(checkout.state.delivery, delivery)
  checkout.remove(removed); unavailable = false; await checkout.quote()
  assert.equal(checkout.state.lines.length, 1)
  assert.equal(checkout.state.quote.items[0].item_id, item.item_id)
  assert.equal(checkout.state.customer_po, 'Keep PO')
  assert.deepEqual(checkout.state.delivery, delivery)
})

test('late unavailable error after draft edit cannot mark a newer selection', async () => {
  let reject
  const waiting = new Promise((_, fail) => { reject = fail })
  const { checkout, fill } = setup({ quote: () => waiting }); await fill()
  const pending = checkout.quote(); checkout.delivery('city', 'New city')
  reject(new PortalError('RESOURCE_NOT_FOUND', 'Old response', { issues: [{ item_id: item.item_id, code: 'ITEM_UNAVAILABLE' }] }))
  await pending
  assert.equal(checkout.state.lines[0].unavailable, undefined)
  assert.equal(checkout.state.error, null)
})


test('saved delivery fills only an untouched empty draft and never overrides edits or review', async () => {
  const { checkout, fill } = setup()
  const saved = { contact_name: 'Saved buyer', phone: '123456', address_line1: 'Saved address', country_code: 'US' }
  const original = checkout.state.delivery
  assert.equal(checkout.defaultDelivery(saved, original), true)
  assert.equal(checkout.state.delivery.contact_name, 'Saved buyer')
  assert.equal(checkout.defaultDelivery({ ...saved, contact_name: 'Late buyer' }, original), false)
  const another = setup().checkout, expected = another.state.delivery
  another.delivery('contact_name', 'Typing'); another.delivery('contact_name', '')
  assert.equal(another.defaultDelivery(saved, expected), false)
  await fill()
  const delivery = checkout.state.delivery
  await checkout.quote()
  assert.equal(checkout.defaultDelivery(saved, delivery), false)
})

test('blank and partial delivery details do not block quote review', async () => {
  const { checkout, calls } = setup()
  await checkout.add(item, 4)
  await checkout.quote()
  assert.equal(calls[0].delivery.address_line1, '')
  checkout.delivery('city', 'Paris')
  await checkout.quote()
  assert.equal(calls[1].delivery.city, 'Paris')
  checkout.delivery('country_code', 'USA')
  await assert.rejects(checkout.quote(), { code: 'INVALID_DELIVERY' })
})

test('returning to checkout refreshes saved defaults and requires a new quote and consent', async () => {
  const { checkout, calls } = setup()
  await checkout.add(item, 4)
  const saved = { contact_name: 'Saved buyer', address_line1: 'Old default' }
  checkout.defaultDelivery(saved, checkout.state.delivery)
  await checkout.quote(); checkout.acknowledge(true)
  const quoted = checkout.state.quote
  assert.equal(checkout.defaultDelivery({ ...saved }, checkout.state.delivery), false)
  assert.equal(checkout.state.quote, quoted); assert.equal(checkout.state.acknowledged, true)
  assert.equal(checkout.defaultDelivery({ ...saved, address_line1: 'Updated default' }, checkout.state.delivery), true)
  assert.equal(checkout.state.delivery.address_line1, 'Updated default')
  assert.equal(checkout.state.quote, null); assert.equal(checkout.state.acknowledged, false)
  assert.throws(() => checkout.submit(), { code: 'QUOTE_EXPIRED' })
  await checkout.quote()
  assert.equal(calls.at(-1).delivery.address_line1, 'Updated default')
  assert.throws(() => checkout.submit(), { code: 'CONFIRMATION_REQUIRED' })
})

test('default refresh preserves hand-entered fields even when later cleared', () => {
  const { checkout } = setup()
  checkout.defaultDelivery({ address_line1: 'Saved' }, checkout.state.delivery)
  checkout.delivery('city', 'Typed'); checkout.delivery('city', '')
  const current = checkout.state.delivery
  assert.equal(checkout.defaultDelivery({ address_line1: 'New saved' }, current), false)
  assert.equal(checkout.state.delivery, current)
})

test('changed defaults invalidate an in-flight quote and discard its late old-address response', async () => {
  const waiting = deferred(), { checkout } = setup({ quote: () => waiting.promise })
  await checkout.add(item, 4)
  checkout.defaultDelivery({ address_line1: 'Old' }, checkout.state.delivery)
  const operation = checkout.quote()
  assert.equal(checkout.defaultDelivery({ address_line1: 'New' }, checkout.state.delivery), true)
  waiting.resolve({ quote_id: key }); await operation
  assert.equal(checkout.state.delivery.address_line1, 'New')
  assert.equal(checkout.state.quote, null); assert.equal(checkout.state.quoting, false)
})

test('default refresh cannot alter a submitted request while its result is pending', async () => {
  const waiting = deferred(), { checkout } = setup({ submit: () => waiting.promise })
  await checkout.add(item, 4); checkout.defaultDelivery({ address_line1: 'Original' }, checkout.state.delivery)
  await checkout.quote(); checkout.acknowledge(true)
  const operation = checkout.submit(), current = checkout.state.delivery
  assert.equal(checkout.defaultDelivery({ address_line1: 'New' }, current), false)
  assert.equal(checkout.state.delivery, current)
  waiting.resolve(receipt); await operation
  assert.equal(checkout.defaultDelivery({ address_line1: 'Next request' }, checkout.state.delivery), true)
})

test('identity changes reject late saved defaults and clear manual address ownership', () => {
  const { checkout, api, clear } = setup()
  checkout.delivery('address_line1', 'Private')
  const old = checkout.state.delivery
  clear()
  assert.equal(checkout.defaultDelivery({ address_line1: 'Private default' }, old), false)
  api.session = { capabilities: { place_order: true } }
  assert.equal(checkout.defaultDelivery({ address_line1: 'Other customer' }, checkout.state.delivery), true)
  assert.equal(checkout.state.delivery.address_line1, 'Other customer')
})

test('checking and uncertain submission recovery preserve the original delivery', async () => {
  const waiting = deferred()
  const { checkout } = setup({
    submit: async () => { throw new PortalError('NETWORK', 'Unknown', { uncertain: true }) },
    orderByKey: () => waiting.promise,
  })
  await checkout.add(item, 4); checkout.defaultDelivery({ address_line1: 'Original' }, checkout.state.delivery)
  await checkout.quote(); checkout.acknowledge(true)
  const operation = checkout.submit(), current = checkout.state.delivery
  await Promise.resolve()
  assert.equal(checkout.state.submission.status, 'checking')
  assert.equal(checkout.defaultDelivery({ address_line1: 'Changed' }, current), false)
  waiting.resolve(Promise.reject(new PortalError('NOT_FOUND', 'Not found', { status: 404 })))
  await operation
  assert.equal(checkout.state.submission.status, 'uncertain')
  assert.equal(checkout.defaultDelivery({ address_line1: 'Changed' }, current), false)
  assert.equal(checkout.state.delivery, current)
})
