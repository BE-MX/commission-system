import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'

// Family browsing: grid -> detail -> selectors -> add -> mini selection, desktop and 375px.
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3210'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const output = process.env.PORTAL_QA_OUTPUT || 'tmp/browser-qa'
await mkdir(output, { recursive: true })
const identity = { me: { account_public_id: '11111111-1111-4111-8111-111111111111', company_display_name: 'Atelier Test Salon', contact_display_name: 'Test buyer' }, capabilities: { view_catalog: true, view_price: true, place_order: true }, csrf_token: 'test-csrf' }
const id = n => `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`
const variant = (n, grade, length, color, type, availability = 'available', stock = '100+') => ({ item_id: id(n), category: 'hair', model_name: 'Genius Weft', color_name: color, customer_sku: null, length_display: length, weight_display: '20', sale_unit: 'piece', image_url: null, availability, inventory_observed_at: availability === 'unknown' ? null : '2026-10-19T10:00:00', stock_display: availability === 'available' ? stock : null, min_order_qty: 1, step_qty: 1, currency: 'USD', unit_price: '27.3500', price_status: 'available', grade, grade_label: grade === 'super' ? 'Super Double Drawn' : 'Standard Double Drawn', length, color_key: color.toLowerCase().replace('#', '').replace('/', '-'), color_code: color, color_label: color === '#9ATP9A/613' ? 'Rose Golden' : color, color_type: type, swatch_url: `/api/portal/v1/catalog/swatches/${id(n)}/image?version=1&size=thumb`, unit_weight_grams: '20' })
const lowStock = { ...variant(2, 'super', '18', '#2', 'solid', 'available', '35'), min_order_qty: 10, step_qty: 5, max_order_qty: 35 }
const familyCover = '/api/portal/v1/catalog/families/genius_weft_20g/image?version=4'
const familyFallback = `/api/portal/v1/catalog/swatches/${id(1)}/image?version=1&size=thumb`
const variants = [variant(1, 'standard', '18', '#2', 'solid'), lowStock, variant(3, 'super', '18', '#P2/8', 'piano', 'unavailable'), variant(4, 'super', '18', '#9ATP9A/613', 'balayage'), variant(5, 'super', '20', '#2', 'solid')]
const mainProductPhoto = `/api/portal/v1/catalog/${id(1)}/image?version=1`
variants[0].image_url = mainProductPhoto
variants[2].image_url = `/api/portal/v1/catalog/${id(3)}/image?version=1`
const otherCover = `/api/portal/v1/catalog/${id(21)}/image?version=1`
const otherItems = ['#5ATP5/1006', '#4TPB/22', '#2B'].map((shade, index) => ({
  ...variant(21 + index, 'standard', '18', shade, 'solid', index === 0 ? 'unavailable' : 'available'),
  image_url: index === 0 ? otherCover : null, unit_price: '20.6300',
}))
// A long color list ensures desktop scrolling is exercised too.
variants.push(...Array.from({ length: 80 }, (_, n) => variant(100 + n, 'standard', '18', `#${600 + n}`, 'solid')))
let polls = 0
async function run(viewport, name) {
  const browser = await chromium.launch({ headless: true, ...(process.env.PORTAL_CHROMIUM ? { executablePath: process.env.PORTAL_CHROMIUM } : {}) })
  const context = await browser.newContext({ viewport })
  const errors = []
  let currentLimit = 173, lowStockLimit = 35
  await context.route('**/api/portal/v1/**', async route => {
    const url = new URL(route.request().url())
    const send = (data, status = 200, message = 'OK') => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify({ code: status, message, data }) })
    if (url.pathname.endsWith('/image')) {
      if (name === 'landscape' && url.pathname.endsWith('/catalog/families/genius_weft_20g/image')) return send(null, 404)
      if (url.pathname.endsWith(`/catalog/${id(3)}/image`)) return send(null, 404)
      const dimension = url.searchParams.get('size') === 'full' ? 1200 : 96
      return route.fulfill({ contentType: 'image/svg+xml', body: `<svg xmlns="http://www.w3.org/2000/svg" width="${dimension}" height="${dimension}"><rect width="100%" height="100%" fill="sienna"/></svg>` })
    }
    if (url.pathname.endsWith('/session')) return send(identity)
    if (url.pathname.endsWith('/cart/validate-quantity')) {
      const { item_id, quantity } = route.request().postDataJSON()
      const limit = item_id === lowStock.item_id ? lowStockLimit : item_id === id(3) ? 0 : currentLimit
      const max_order_qty = limit >= 100 ? '100+' : limit
      if (quantity > limit) {
        const message = limit >= 100 ? 'Insufficient stock. Reduce the quantity and try again.' : `You can request up to ${limit}.`
        return send({ error_code: 'STOCK_CHANGED', issues: [{ item_id, code: 'STOCK_CHANGED', max_order_qty }] }, 409, message)
      }
      return send({ max_order_qty })
    }
    if (url.pathname.endsWith('/sales-contact')) return send({ assigned: false })
    if (url.pathname.endsWith('/delivery-profile')) return send({ delivery: null, row_version: 1 })
    if (url.pathname.endsWith('/ordering-terms')) return send({ payment_terms: [], default_payment_term_code: null, auto_fees: { enabled: false, shipping_tiers: [] } })
    if (url.pathname.endsWith('/catalog/families')) return send({ items: [{ code: 'genius_weft_20g', display_name: 'Genius Weft 20g/piece', sale_unit: 'piece', unit_weight_grams: '20', min_order_qty: 1, step_qty: 1, image_url: familyCover, fallback_image_url: familyFallback, variant_count: variants.length, grades: ['standard', 'super'], lengths: ['18', '20'] }], ungrouped_count: otherItems.length, ungrouped_image_url: otherCover, catalog_version: 1 })
    if (url.pathname.endsWith('/catalog/families/genius_weft_20g/availability')) { polls++; return send({ items: [], catalog_version: 1 }) }
    if (url.pathname.endsWith('/catalog/families/genius_weft_20g')) return send({ code: 'genius_weft_20g', display_name: 'Genius Weft 20g/piece', sale_unit: 'piece', unit_weight_grams: '20', min_order_qty: 1, step_qty: 1, grades: ['standard', 'super'], variants, catalog_version: 1, mapping_version: 1 })
    if (url.pathname.endsWith('/catalog')) {
      const items = url.searchParams.get('ungrouped_only') === 'true' ? otherItems : [lowStock, ...otherItems]
      return send({ items, total: items.length, page: 1, page_size: 24, facets: { categories: [], colors: [] }, catalog_version: 1, mapping_version: 1 })
    }
    throw new Error(`Unexpected request: ${url.pathname}`)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  const noOverflow = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false)
  try {
    await page.goto(origin + '/collection')
    await page.getByRole('heading', { name: 'Genius Weft 20g/piece' }).waitFor()
    assert.ok(await page.getByRole('heading', { name: 'Other products' }).isVisible())
    await page.locator('.family-grid .product-art').first().scrollIntoViewIfNeeded()
    const expectedFamilyImage = name === 'landscape' ? familyFallback.replace('size=thumb', 'size=full') : familyCover + '&size=full'
    await page.waitForFunction(source => {
      const img = document.querySelector('.family-grid a img')
      return img?.dataset.source === source && img.naturalWidth === 1200
    }, expectedFamilyImage)
    const otherTile = page.getByRole('button', { name: /Other products/ })
    const cover = otherTile.locator('img')
    await otherTile.scrollIntoViewIfNeeded()
    await cover.waitFor()
    assert.equal(await cover.getAttribute('data-source'), otherCover + '&size=full')
    await page.waitForFunction(source => [...document.images].some(img => img.dataset.source === source && img.naturalWidth === 1200), otherCover + '&size=full')
    await noOverflow()
    await page.screenshot({ path: `${output}/families-${name}.png`, fullPage: true })
    await otherTile.click()
    assert.equal(await page.getByRole('heading', { name: 'Other products' }).evaluate(el => el === document.activeElement), true)
    for (const item of otherItems) {
      const card = page.getByRole('button', { name: `View Genius Weft, ${item.color_name}`, exact: true })
      await card.waitFor()
      assert.equal(await card.getByText(`Shade ${item.color_name}`, { exact: true }).isVisible(), true)
      assert.equal(await card.getByText('· Length 18', { exact: true }).isVisible(), true)
      assert.equal(await card.getByText('· Weight 20', { exact: true }).isVisible(), true)
      assert.equal(await card.getByText(/20\.63/).isVisible(), true)
      assert.equal(await card.getByText(item.availability === 'unavailable' ? 'Currently unavailable' : 'Available to request').isVisible(), true)
    }
    assert.equal(await page.getByRole('button', { name: 'View Genius Weft, #2', exact: true }).count(), 0)
    await noOverflow()
    await page.screenshot({ path: `${output}/other-products-${name}.png`, fullPage: true })
    await page.getByRole('button', { name: 'All items & search' }).click()
    await page.getByRole('button', { name: 'View Genius Weft, #2', exact: true }).waitFor()
    await page.getByRole('button', { name: 'Products', exact: true }).click()
    await page.getByRole('link', { name: /Genius Weft 20g\/piece/ }).click()
    await page.getByRole('heading', { level: 1, name: 'Genius Weft 20g/piece' }).waitFor()
    assert.equal(new URL(page.url()).pathname, '/collection/genius_weft_20g')
    await page.waitForFunction(() => document.querySelector('.family-image img')?.naturalWidth === 1200)
    assert.equal(await page.locator('.family-image img').getAttribute('data-source'), mainProductPhoto + '&size=full')
    assert.equal(await page.locator('.family-image img').getAttribute('loading'), 'eager')
    await page.locator('.swatch-thumb').first().scrollIntoViewIfNeeded()
    assert.equal(await page.locator('.swatch-thumb').first().locator('img').getAttribute('data-source'), variants[0].swatch_url)
    const dock = page.getByRole('complementary', { name: 'Product purchase' })
    await dock.waitFor()
    await page.waitForFunction(() => parseFloat(document.querySelector('.portal-shell').style.getPropertyValue('--purchase-dock-height')) > 0)
    for (const offset of [0, 250, 10000]) {
      await page.evaluate(y => window.scrollTo(0, y), offset)
      const rect = await dock.boundingBox()
      assert.ok(Math.abs(rect.y + rect.height - viewport.height) < 2, 'purchase dock stays at viewport bottom')
      assert.ok(rect.height <= viewport.height / 2 + 1, 'dock leaves room for product content')
    }
    assert.ok(await page.evaluate(() => window.scrollY > 0), 'long product page really scrolls')
    const footer = await page.locator('.portal-footer').boundingBox()
    const bottomDock = await dock.boundingBox()
    assert.ok(footer.y + footer.height <= bottomDock.y + 2, 'footer stays above dock at end of page')
    await page.screenshot({ animations: 'disabled', path: `${output}/purchase-dock-${name}.png` })
    await page.evaluate(() => window.scrollTo(0, 0))
    // First available grade/length/color is preselected.
    assert.equal(await page.getByRole('button', { name: 'Standard Double Drawn' }).getAttribute('aria-pressed'), 'true')
    await page.getByRole('button', { name: 'Super Double Drawn' }).click()
    await page.locator(`.family-image img[data-source="${lowStock.swatch_url.replace('size=thumb', 'size=full')}"]`).waitFor()
    assert.ok(await page.getByText('35 in stock').isVisible())
    const quantity = dock.getByRole('spinbutton', { name: 'Quantity' })
    const increase = dock.getByRole('button', { name: 'Increase quantity' })
    assert.equal(await quantity.getAttribute('max'), '10000')
    await quantity.fill('125')
    await dock.getByRole('button', { name: 'Add to selection' }).click()
    await dock.getByRole('alert').getByText(/up to 35/i).waitFor()
    await quantity.fill('30')
    await increase.click()
    assert.equal(await quantity.inputValue(), '35')
    assert.ok(await increase.isEnabled())
    await increase.click()
    assert.equal(await quantity.inputValue(), '40')
    await page.getByRole('button', { name: /#9ATP9A\/613/ }).click()
    assert.ok(await page.getByText('Rose Golden').isVisible())
    assert.ok(await page.getByText('Balayage').isVisible())
    await page.getByRole('button', { name: /#P2\/8/ }).click()
    await page.locator(`.family-image img[data-source="${variants[2].swatch_url.replace('size=thumb', 'size=full')}"]`).waitFor()
    assert.ok(await page.getByText('Out of stock').first().isVisible())
    await dock.getByRole('button', { name: 'Check stock and add' }).click()
    await dock.getByRole('alert').getByText(/up to 0/i).waitFor()
    await page.getByRole('button', { name: 'Standard Double Drawn' }).click()
    await page.waitForFunction(source => {
      const img = document.querySelector('.family-image img')
      return img?.dataset.source === source && img.naturalWidth > 0
    }, mainProductPhoto + '&size=full')
    await page.getByRole('button', { name: 'Super Double Drawn' }).click()
    await page.getByRole('button', { name: /#9ATP9A\/613/ }).click()
    await page.getByRole('button', { name: 'Increase quantity' }).click()
    await page.getByRole('button', { name: 'Increase quantity' }).click()
    assert.equal(await page.getByRole('spinbutton', { name: 'Quantity' }).inputValue(), '3')
    await page.getByRole('button', { name: 'Add to selection' }).click()
    const panel = page.getByRole('complementary', { name: 'Your selection' })
    await panel.getByText('#9ATP9A/613').first().waitFor()
    assert.ok(await panel.getByText('60 g').first().isVisible())
    await panel.getByRole('button', { name: /^Increase Genius Weft/ }).click()
    await panel.getByText('80 g · 100+ available at last check', { exact: true }).waitFor()
    await noOverflow()
    await page.waitForFunction(() => {
      const shell = document.querySelector('.portal-shell'), dock = document.querySelector('.family-purchase-dock')
      return parseFloat(getComputedStyle(shell).paddingBottom) >= dock.getBoundingClientRect().height
    })
    await page.screenshot({ animations: 'disabled', path: `${output}/family-detail-${name}.png`, fullPage: true })
    await panel.getByRole('button', { name: 'Finish selection' }).click()
    await page.waitForURL(/\/checkout$/)
    assert.equal(await dock.count(), 0)
    assert.equal(await page.locator('.portal-shell').evaluate(el => el.style.getPropertyValue('--purchase-dock-height')), '')
    const cartQuantity = page.getByRole('spinbutton', { name: 'Quantity' })
    assert.equal(await cartQuantity.inputValue(), '4')
    currentLimit = 35
    await cartQuantity.fill('40'); await cartQuantity.press('Tab')
    await page.getByRole('alert').getByText(/up to 35/i).waitFor()
    assert.equal(await cartQuantity.getAttribute('max'), '10000')
    assert.equal(await cartQuantity.inputValue(), '4')
    const changed = page.waitForResponse(response => response.url().endsWith('/cart/validate-quantity') && response.ok())
    await cartQuantity.fill('35'); await cartQuantity.press('Tab'); await changed
    const cartLine = page.locator('.cart-line')
    await cartLine.getByText('Max 35 at last check').waitFor()
    assert.equal(await cartQuantity.inputValue(), '35')
    await noOverflow()
    await page.screenshot({ animations: 'disabled', path: `${output}/cart-stock-limit-${name}.png` })
    currentLimit = 173
    await cartQuantity.fill('160'); await cartQuantity.press('Tab')
    await cartLine.getByText('100+ available at last check').waitFor()
    assert.equal(await cartQuantity.inputValue(), '160')
    await cartQuantity.fill('180'); await cartQuantity.press('Tab')
    await page.getByRole('alert').getByText('Insufficient stock. Reduce the quantity and try again.').waitFor()
    assert.equal(await cartQuantity.inputValue(), '160')
    await page.getByRole('button', { name: /Continue browsing/ }).click()
    await page.getByRole('button', { name: 'All items & search' }).click()
    await page.getByRole('button', { name: 'View Genius Weft, #2', exact: true }).click()
    const dialog = page.getByRole('dialog')
    assert.equal(await dialog.getByLabel('Quantity').getAttribute('max'), '10000')
    await dialog.getByLabel('Quantity').fill('125')
    await dialog.getByRole('button', { name: 'Add to selection' }).click()
    await dialog.getByRole('alert').getByText(/up to 35/i).waitFor()
    assert.equal(await dialog.getByRole('button', { name: 'Review selection' }).count(), 0)
    await dialog.getByLabel('Quantity').fill('30')
    await dialog.getByRole('button', { name: 'Add to selection' }).click()
    await dialog.getByRole('button', { name: 'Review selection' }).waitFor()
    await dialog.getByRole('button', { name: 'Close product' }).click()
    await page.getByRole('button', { name: 'View Genius Weft, #2', exact: true }).click()
    await dialog.getByText('Last check: below the minimum to add').waitFor()
    assert.equal(await dialog.getByText(/Up to 5 more/i).count(), 0)
    lowStockLimit = 173
    await dialog.getByRole('button', { name: 'Check stock and add' }).click()
    await dialog.getByRole('button', { name: 'Review selection' }).click()
    await page.locator('.cart-line').filter({ hasText: '#2' }).getByText('100+ available at last check').waitFor()
    assert.deepEqual(errors, [])
  } finally { await browser.close() }
}
await run({ width: 1440, height: 1000 }, 'desktop')
await run({ width: 375, height: 812 }, 'mobile')
await run({ width: 320, height: 640 }, 'small-mobile')
await run({ width: 812, height: 375 }, 'landscape')
console.log(`family browser checks passed (availability polls observed: ${polls})`)
