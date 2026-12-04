import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3210'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const id = n => `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`
const identity = { me: { account_public_id: id(99), company_display_name: 'Synthetic Buyer' }, capabilities: { view_catalog: true, view_price: true, place_order: true }, csrf_token: 'synthetic-csrf' }
const product = { item_id: id(1), model_name: 'Genius Weft', color_name: '#2', customer_sku: null, length_display: '18', weight_display: '20', sale_unit: 'piece', min_order_qty: 1, step_qty: 1, category: 'hair', unit_price: '27.0000', availability: 'available', stock_display: '100+', currency: 'USD' }
const initial = { contact_name: 'Synthetic buyer', phone: '12345678', address_line1: '1 Test Street', address_line2: '', city: 'London', region: '', postal_code: '', country_code: 'GB' }

for (const width of [1440, 375]) {
  const browser = await chromium.launch({ headless: true, ...(process.env.PORTAL_CHROMIUM ? { executablePath: process.env.PORTAL_CHROMIUM } : {}) })
  const context = await browser.newContext({ viewport: { width, height: 900 } })
  let delivery = { ...initial }, version = 1, failNextGet = false, loseNextSave = false
  const quotes = [], errors = []
  await context.route('**/api/portal/v1/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname
    const send = (data, status = 200) => route.fulfill({ status, json: { code: status, message: 'OK', data } })
    if (path.endsWith('/cart/validate-quantity')) return send({ max_order_qty: '100+' })
    if (path.endsWith('/session')) return send(identity)
    if (path.endsWith('/sales-contact')) return send({ assigned: false })
    if (path.endsWith('/catalog/families')) return send({ items: [], ungrouped_count: 0, catalog_version: 1 })
    if (path.endsWith('/catalog')) return send({ items: [product], total: 1, page: 1, page_size: 24, facets: { categories: [], colors: [] } })
    if (path.endsWith('/ordering-terms')) return send({ payment_terms: [], auto_fees: { enabled: false } })
    if (path.endsWith('/delivery-profile')) {
      if (request.method() === 'PUT') {
        assert.equal(request.headers()['if-match'], `"${version}"`)
        delivery = request.postDataJSON().delivery; version++
        if (loseNextSave) { loseNextSave = false; return route.abort('failed') }
      }
      else if (failNextGet) { failNextGet = false; return send({}, 503) }
      return send({ delivery, row_version: version })
    }
    if (path.endsWith('/quotes')) {
      const body = request.postDataJSON(); quotes.push(body)
      return send({ quote_id: id(80), status: 'valid', content_hash: 'a'.repeat(64), currency: 'USD', expires_at: new Date(Date.now() + 600000).toISOString(), product_amount: '27.00', total_amount: null, fees: { status: 'pending' }, delivery: body.delivery, customer_po: body.customer_po, remark: body.remark, payment_terms_snapshot: {}, items: [{ line_key: id(1), item_id: id(1), display_snapshot: { model_name: 'Genius Weft', color_name: '#2', customer_sku: null, length: '18', weight: '20', unit: 'piece' }, quantity: 1, unit_price: '27.0000', discount_amount: '0.00', line_amount: '27.00' }] }, 201)
    }
    throw new Error(`Unexpected API ${request.method()} ${path}`)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  const line2 = () => page.getByLabel('Address line 2 (optional)', { exact: true })
  const openAddress = async () => { if (!await page.locator('.delivery-details').getAttribute('open')) await page.getByText('Delivery address (optional)', { exact: true }).click() }
  const saveProfile = async (value, { failCheckoutGet = false, uncertain = false } = {}) => {
    await page.getByRole('link', { name: 'Delivery details' }).click()
    await line2().fill(value)
    loseNextSave = uncertain
    await page.getByRole('button', { name: 'Save delivery details' }).click()
    if (uncertain) await page.getByRole('button', { name: 'Check saved details' }).click()
    await page.getByText('Your delivery details are saved.', { exact: true }).waitFor()
    assert.equal(delivery.address_line2, value)
    failNextGet = failCheckoutGet
    await page.getByRole('link', { name: /^Selection/ }).click()
    await openAddress()
  }
  try {
    await page.goto(origin + '/collection')
    await page.getByRole('button', { name: 'View Genius Weft, #2' }).click()
    await page.getByRole('button', { name: 'Add to selection', exact: true }).click()
    await page.getByRole('button', { name: 'Review selection', exact: true }).click()
    await openAddress()
    await page.waitForFunction(() => document.querySelector('input[name="contact_name"]')?.value === 'Synthetic buyer')
    await page.getByRole('button', { name: 'Review request', exact: true }).click()
    await page.getByRole('complementary', { name: 'Server review' }).getByText(/Synthetic buyer/).waitFor()
    assert.equal(quotes.at(-1).delivery.address_line2, '')

    await saveProfile('New suite', { failCheckoutGet: true })
    await page.getByText('Saved delivery details could not be loaded. Enter them below or open Delivery details.').waitFor()
    await line2().waitFor()
    await page.waitForFunction(() => document.querySelector('input[name="address_line2"]')?.value === 'New suite')
    assert.equal(await page.getByRole('button', { name: 'Submit order request' }).count(), 0, 'old quote is invalidated')
    await page.getByRole('button', { name: 'Review request', exact: true }).click()
    await page.getByRole('complementary', { name: 'Server review' }).getByText('New suite').waitFor()
    assert.equal(quotes.at(-1).delivery.address_line2, 'New suite')

    await saveProfile('Recovered suite', { uncertain: true })
    await page.waitForFunction(() => document.querySelector('input[name="address_line2"]')?.value === 'Recovered suite')
    assert.equal(await page.getByRole('button', { name: 'Submit order request' }).count(), 0, 'recovered profile invalidates the old quote')
    await page.getByRole('button', { name: 'Review request', exact: true }).click()
    await page.getByRole('complementary', { name: 'Server review' }).getByText('Recovered suite').waitFor()
    assert.equal(quotes.at(-1).delivery.address_line2, 'Recovered suite')

    await line2().fill('One-off suite')
    await saveProfile('Latest default suite')
    assert.equal(await line2().inputValue(), 'One-off suite')
    await page.getByRole('button', { name: 'Review request', exact: true }).click()
    await page.getByRole('complementary', { name: 'Server review' }).getByText('One-off suite').waitFor()
    assert.equal(quotes.at(-1).delivery.address_line2, 'One-off suite')
    assert.deepEqual(errors, [])
    console.log(`delivery profile sync browser check passed (${width}px)`)
  } finally { await browser.close() }
}
