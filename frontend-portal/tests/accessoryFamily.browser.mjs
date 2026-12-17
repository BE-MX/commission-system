import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3210'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const output = process.env.PORTAL_QA_OUTPUT || 'tmp/browser-qa'
await mkdir(output, { recursive: true })
const id = n => `${String(n).padStart(8, '0')}-2222-4222-8222-222222222222`
const photo = n => `/api/portal/v1/catalog/${id(n)}/image?version=2`
const swatch = n => `/api/portal/v1/catalog/swatches/${id(n)}/image?version=3&size=thumb`
const base = { min_order_qty: 1, step_qty: 1, unit_weight_grams: null }
const shades = [1, 3, 5, 6, 7, 8, 11, 13, 15]
const threadShades = [1, 3, 5, 6, 8, 11, 13, 14]
const noPrice = 'Contact your representative for a price before ordering this item.'
const stockError = 'You can request up to 42. Reduce the quantity and try again.'

function product(n, shade, model, options, unit, price) {
  const color = '#' + shade
  return {
    ...base, item_id: id(n), category: 'accessory', model_name: model, customer_sku: null,
    sale_unit: unit, unit_price: price, currency: 'USD', price_status: 'available',
    availability: 'available', stock_display: '42', max_order_qty: 42, inventory_observed_at: '2026-10-12T12:00:00',
    option_values: options, color_name: color, color_label: color, color_key: String(shade), color_code: color,
    grade: null, grade_label: null, color_type: null, length: '', length_display: '', weight_display: '',
    image_url: photo(n), swatch_url: swatch(n),
  }
}

function fixtures({ restricted, browse }) {
  const packs = restricted ? ['Bottle'] : ['Bottle', 'Roll']
  const materials = restricted ? ['Cotton'] : ['Nylon', 'Cotton']
  const sizes = ['4 mm', '5 mm']
  const beads = packs.flatMap((pack, p) => sizes.flatMap((size, s) =>
    shades.filter(shade => !p || shade !== 7).map(shade => {
      const row = product(1000 + p * 200 + s * 100 + shade, shade, `Micro Beads - ${size} ${pack}`,
        [pack, size], pack.toLowerCase(), p ? '4.3200' : '3.2100')
      if (p && shade === 6) row.color_name = row.color_label = 'Sample alias'
      return row
    })))
  const thread = materials.flatMap((material, m) => (restricted ? [1] : threadShades).map(shade => {
    const row = product(2000 + m * 100 + shade, shade, 'Thread - ' + material, [material], 'piece', m ? '2.3400' : '1.2300')
    if (shade === 14) row.image_url = null
    if (shade === 14 || shade === 3) row.swatch_url = null
    if (shade === 8 || browse) Object.assign(row, { unit_price: null, price_status: 'unavailable' })
    if (shade === 6) Object.assign(row, { availability: 'unknown', stock_display: null, max_order_qty: null, inventory_observed_at: null })
    return row
  }))
  const hair = shades.map(shade => ({
    ...product(3000 + shade, shade, 'Sample Weft', null, 'piece', shade === 15 ? null : '6.5400'),
    category: 'hair', grade: 'standard', grade_label: 'Standard Double Drawn', color_type: 'solid',
    length: '18', length_display: '18"', weight_display: '20 g', unit_weight_grams: '20',
  }))
  return [
    { ...base, code: 'thread', display_name: 'Thread', sale_unit: 'piece', sale_units: ['piece'],
      option_axes: [{ label: 'Material', values: materials }], color_count: restricted ? 1 : 8, variants: thread },
    { ...base, code: 'micro_beads', display_name: 'Micro Beads', sale_unit: null, sale_units: packs.map(p => p.toLowerCase()),
      option_axes: [{ label: 'Packaging', values: packs }, { label: 'Size', values: sizes }], color_count: 9, variants: beads },
    { ...base, code: 'sample_weft', display_name: 'Sample Weft', sale_unit: 'piece', unit_weight_grams: '20',
      option_axes: null, grades: ['standard'], lengths: ['18'], variants: hair },
  ]
}

async function scenario(options, check) {
  const context = await browser.newContext({ viewport: options.viewport || { width: 1440, height: 900 }, hasTouch: !!options.touch })
  const families = fixtures(options)
  const items = families.flatMap(family => family.variants)
  const errors = [], images = [], checks = []
  const stockUpdates = []
  await context.route('**/api/portal/v1/**', route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname
    const send = (data, status = 200, message = 'OK') => route.fulfill({ status, json: { code: status, message, data } })
    if (path.endsWith('/image')) {
      images.push(path + url.search)
      if (path.endsWith('/families/thread/image') || path.endsWith(`/catalog/${id(2005)}/image`)) return send(null, 404)
      return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96"><circle cx="48" cy="48" r="46"/></svg>' })
    }
    if (path.endsWith('/session')) return send({ me: { account_public_id: id(99), company_display_name: 'Sample Salon' },
      capabilities: { view_catalog: true, view_price: !options.browse, place_order: !options.browse }, csrf_token: 'test-csrf' })
    if (path.endsWith('/sales-contact')) return send({ assigned: false })
    if (path.endsWith('/delivery-profile')) return send({ delivery: null, row_version: 1 })
    if (path.endsWith('/ordering-terms')) return send({ payment_terms: [], default_payment_term_code: null })
    if (path.endsWith('/catalog/families')) return send({
      items: families.map(({ variants, ...head }) => ({ grades: [], lengths: [], ...head, variant_count: variants.length,
        image_url: `/api/portal/v1/catalog/families/${head.code}/image?version=1`, fallback_image_url: variants[0].image_url })),
      ungrouped_count: 0, catalog_version: 1,
    })
    if (path.endsWith('/availability')) return send({ items: stockUpdates, catalog_version: 1 })
    const family = families.find(f => path.endsWith('/catalog/families/' + f.code))
    if (family) return send({ ...family, catalog_version: 1, mapping_version: 1 })
    if (path.endsWith('/catalog')) {
      const matches = items.filter(row => row.model_name.includes(url.searchParams.get('keyword') || ''))
      return send({ items: matches.slice(0, 24), total: matches.length, page: 1, page_size: 24, catalog_version: 1, mapping_version: 1 })
    }
    if (path.endsWith('/cart/validate-quantity')) {
      const body = request.postDataJSON()
      checks.push(body)
      if (body.quantity > 42) return send({ error_code: 'STOCK_CHANGED',
        issues: [{ item_id: body.item_id, code: 'STOCK_CHANGED', max_order_qty: 42 }] }, 409, stockError)
      return send({ max_order_qty: 42 })
    }
    if (path.endsWith('/quotes')) {
      const body = request.postDataJSON()
      return send({ ...body, quote_id: id(77), content_hash: 'b'.repeat(64), currency: 'USD', status: 'valid',
        expires_at: '2099-01-01T00:00:00+08:00', product_amount: '4.32', items: body.items.map(line => {
          const row = items.find(v => v.item_id === line.item_id)
          return { ...line, line_key: line.item_id, unit_price: row.unit_price, line_amount: '4.32', discount_amount: '0.00',
            display_snapshot: { model_name: row.model_name, color_name: row.color_name, customer_sku: row.customer_sku,
              length: row.length_display, weight: row.weight_display, unit: row.sale_unit } }
        }) })
    }
    errors.push(`Unexpected request ${path}`)
    return route.abort()
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  try {
    await check(page, { images, checks, stockUpdates })
    assert.deepEqual(errors, [])
  } finally { await context.close() }
}

const button = (page, name) => page.getByRole('button', { name, exact: true })
const shade = (page, n) => page.locator(`.swatch-chip[aria-label^="#${n},"]`)
const dock = page => page.locator('.family-purchase-dock')
const panel = page => page.locator('.family-selection')
const pressed = async locator => assert.equal(await locator.getAttribute('aria-pressed'), 'true')
const capture = (page, name) => page.screenshot({ path: `${output}/accessory-${name}.png` })
async function openFamily(page, code) {
  await page.locator(`.family-grid a[href="/collection/${code}"]`).click()
  await dock(page).waitFor()
  assert.equal(new URL(page.url()).pathname, '/collection/' + code)
}
async function photoLoaded(page, n) {
  await page.waitForFunction(source => {
    const image = document.querySelector('.family-image img')
    return image?.dataset.source === source && image.naturalWidth > 0
  }, photo(n) + '&size=full')
}
async function add(page) {
  await button(page, 'Add to selection').click()
  await dock(page).locator('.added-note').waitFor()
}

async function shopping(page, { images, checks, stockUpdates }) {
  await page.goto(origin + '/collection')
  const thread = page.locator('.family-grid a[href="/collection/thread"]')
  const beads = page.locator('.family-grid a[href="/collection/micro_beads"]')
  await thread.waitFor()
  assert.deepEqual(await thread.locator('p').allTextContents(), ['Nylon or cotton · 8 colors', 'Min. 1 piece'])
  assert.deepEqual(await beads.locator('p').allTextContents(), ['Bottle or roll · 4 mm, 5 mm · 9 colors', 'Min. 1 bottle or roll'])
  await thread.locator(`img[data-source="${photo(2001)}&size=full"]`).waitFor()
  await capture(page, 'list')
  await openFamily(page, 'micro_beads')
  await photoLoaded(page, 1001)
  assert.equal(await page.locator('.detail-price').innerText(), 'USD 3.21 / bottle')
  assert.deepEqual(await page.locator('.option-chip').allTextContents(), ['Bottle', 'Roll', '4 mm', '5 mm'])
  assert.equal(await page.locator('.color-group > span').count(), 0)
  assert.equal(await page.locator('.swatch-chip').count(), 9)
  await pressed(button(page, 'Bottle'))
  await pressed(button(page, '4 mm'))
  await pressed(shade(page, 1))
  await shade(page, 7).click()
  await button(page, 'Roll').click()
  await pressed(shade(page, 1))
  assert.equal(await page.locator('.swatch-chip').count(), 8)
  const notice = page.locator('.option-notice[role=status]')
  assert.equal(await notice.innerText(), '#7 isn’t available in roll. Showing #1.')
  await button(page, 'Bottle').click()
  await pressed(shade(page, 1))
  assert.equal(await notice.textContent(), '')
  await shade(page, 7).click()
  await button(page, 'Roll').click()
  await shade(page, 6).click()
  assert.equal(await notice.textContent(), '')
  await button(page, '5 mm').click()
  await pressed(shade(page, 6))
  await photoLoaded(page, 1306)
  await shade(page, 6).locator('img').waitFor()
  assert.ok(images.includes(photo(1306) + '&size=full'))
  assert.ok(images.includes(swatch(1306)))
  assert.equal(await page.locator('.family-caption').innerText(), '#6 · Roll · 5 mm')
  assert.equal(await page.locator('.detail-price').innerText(), 'USD 4.32 / roll')
  assert.doesNotMatch(await dock(page).innerText(), /\b0 g|·\s*·|—/)
  await add(page)
  assert.deepEqual(checks, [{ item_id: id(1306), quantity: 1 }])
  await dock(page).getByText(/Roll · 5 mm · #6 added\./).waitFor()
  assert.match(await panel(page).innerText(), /Sample alias · USD 4\.32 \/ roll/)
  assert.doesNotMatch(await panel(page).innerText(), /Total weight|\b0 g|·\s*·|—|^\s*·/m)
  stockUpdates.push({ item_id: id(1306), availability: 'unavailable', max_order_qty: 0, stock_display: null })
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await dock(page).getByText(/Out of stock/).waitFor()
  await pressed(shade(page, 6))
  await button(page, 'Finish selection').click()
  await page.waitForURL(/\/checkout$/)
  assert.equal(await page.locator('.cart-description .small.muted').innerText(), 'Sample alias')
  assert.doesNotMatch(await page.locator('.checkout-draft').innerText(), /Total weight|\b0 g|·\s*·/)
  await button(page, 'Review request').click()
  const quote = await page.locator('.quote-lines li').innerText()
  assert.match(quote, /Sample alias\s+1 roll × USD 4\.32/)
  assert.doesNotMatch(quote, /·|Length:|Weight:|Updated since selection/)
  await page.getByRole('button', { name: /Continue browsing/ }).click()
  await openFamily(page, 'sample_weft')
  await shade(page, 15).click()
  await dock(page).getByText(noPrice).waitFor()
  await shade(page, 1).click()
  await add(page)
  const footer = panel(page).locator('footer')
  await footer.getByText('Total weight', { exact: true }).waitFor()
  assert.equal(await footer.locator('strong').innerText(), '20 g')
  assert.equal(await footer.locator('.small').innerText(), '+ items with unconfirmed weight')
  await button(page, 'Finish selection').click()
  await page.getByText(/20 g \+ items to be weighed/).waitFor()
  await capture(page, 'mixed-cart')
}

async function threadAndSearch(page, { images }) {
  await page.goto(origin + '/collection')
  await button(page, 'All items & search').click()
  const results = page.waitForResponse(response => new URL(response.url()).searchParams.get('keyword') === 'Thread - Nylon')
  await page.getByRole('searchbox').fill('Thread - Nylon')
  await results
  const card = button(page, 'View Thread - Nylon, #1')
  assert.equal(await card.locator('.product-caption p').first().innerText(), 'Shade #1')
  await card.click()
  const dialog = page.getByRole('dialog')
  assert.deepEqual(await dialog.locator('dt').allTextContents(), ['Order unit', 'Minimum request', 'Quantity increment'])
  await button(page, 'Close product').click()
  await button(page, 'Products').click()
  await openFamily(page, 'thread')
  await pressed(button(page, 'Nylon'))
  await button(page, 'Cotton').click()
  await photoLoaded(page, 2101)
  assert.equal(await page.locator('.detail-price').innerText(), 'USD 2.34 / piece')
  await button(page, 'Nylon').click()
  await shade(page, 3).click()
  await photoLoaded(page, 2003)
  assert.equal(await shade(page, 3).locator('.swatch-thumb').count(), 0)
  assert.match(await shade(page, 3).getAttribute('class'), /text-only/)
  assert.ok(!images.includes(photo(2003) + '&size=thumb'))
  const missing = page.waitForResponse(origin + photo(2005) + '&size=full')
  await shade(page, 5).click()
  assert.equal((await missing).status(), 404)
  await shade(page, 5).locator('img').waitFor()
  await page.locator('.family-image .product-monogram').waitFor()
  await shade(page, 14).click()
  await page.locator('.family-caption').getByText('No photo of this item yet.').waitFor()
  assert.equal(await page.locator('.family-image img').count(), 0)
  assert.equal(await shade(page, 14).locator('.swatch-thumb').count(), 0)
  await shade(page, 8).click()
  await dock(page).getByText(noPrice).waitFor()
  assert.equal(await dock(page).locator('button').count(), 0)
  await shade(page, 6).click()
  await dock(page).getByText(/Availability pending/).waitFor()
  await button(page, 'Check stock and add').waitFor()
  assert.ok(!images.some(url => url.includes('/swatches/') && url.endsWith('&size=full')))
  await capture(page, 'thread-pending')
}

async function limitedAccess(page) {
  await page.goto(origin + '/collection')
  await page.getByText('Cotton · 1 color', { exact: true }).waitFor()
  await page.getByText('Bottle · 4 mm, 5 mm · 9 colors', { exact: true }).waitFor()
  await page.getByText('Min. 1 bottle', { exact: true }).waitFor()
  await openFamily(page, 'micro_beads')
  assert.equal(await page.locator('.option-fixed dt').textContent(), 'Packaging')
  assert.equal(await page.locator('.option-fixed dd').textContent(), 'Bottle')
  assert.deepEqual(await page.locator('.option-chip').allTextContents(), ['4 mm', '5 mm'])
  assert.doesNotMatch(await page.locator('.family-page').innerText(), /\broll\b/i)
  await page.locator('.family-back').click()
  await openFamily(page, 'thread')
  assert.equal(await page.locator('.option-fixed dd').textContent(), 'Cotton')
  assert.equal(await page.locator('.option-chip').count(), 0)
  assert.equal(await page.locator('.swatch-chip').count(), 1)
}

async function browsingOnly(page) {
  await page.goto(origin + '/collection/thread')
  await dock(page).getByText('Your access is for browsing. Contact your representative to request ordering access.').waitFor()
  assert.equal(await page.locator('.detail-price, .family-purchase, .family-selection').count(), 0)
  assert.equal(await page.getByText(noPrice).count(), 0)
}

async function keyboardAndMotion(page) {
  await page.goto(origin + '/collection/micro_beads')
  await photoLoaded(page, 1001)
  const duration = () => page.locator('.family-image img').evaluate(img => parseFloat(getComputedStyle(img).transitionDuration))
  assert.equal(await duration(), 0)
  await page.evaluate(() => {
    window.fades = []
    document.addEventListener('transitionrun', event => {
      if (event.target.matches('.family-image img') && event.propertyName === 'opacity') window.fades.push(event.target.dataset.source)
    })
  })
  await button(page, 'Roll').click()
  await photoLoaded(page, 1201)
  await page.waitForFunction(() => window.fades.length === 1)
  assert.equal(await duration(), 0.14)
  await page.locator('.family-back').focus()
  const activate = async (control, key, image) => {
    await page.keyboard.press('Tab')
    assert.ok(await control.evaluate(el => el === document.activeElement))
    await page.keyboard.press(key)
    await pressed(control)
    await photoLoaded(page, image)
    assert.ok(await control.evaluate(el => el === document.activeElement))
    assert.equal(await duration(), 0)
  }
  await activate(button(page, 'Bottle'), 'Enter', 1001)
  await activate(button(page, 'Roll'), 'Space', 1201)
  await page.keyboard.press('Tab') // 4 mm
  await activate(button(page, '5 mm'), 'Enter', 1301)
  await page.keyboard.press('Tab') // #1
  await activate(shade(page, 3), 'Space', 1303)
  await activate(shade(page, 5), 'Enter', 1305)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await shade(page, 6).click()
  await photoLoaded(page, 1306)
  assert.equal(await duration(), 0)
  assert.deepEqual(await page.evaluate(() => window.fades), [photo(1201) + '&size=full'])
}

async function assertReachable(page) {
  await page.waitForFunction(() => {
    const shell = document.querySelector('.portal-shell')
    const dock = document.querySelector('.family-purchase-dock')
    return parseFloat(shell.style.getPropertyValue('--purchase-dock-height')) === Math.ceil(dock.getBoundingClientRect().height)
  })
  const finish = button(page, 'Finish selection')
  const bounds = await finish.evaluate(el => {
    const rect = el.getBoundingClientRect()
    return { bottom: rect.bottom, top: rect.top, dock: document.querySelector('.family-purchase-dock').getBoundingClientRect().top,
      hit: el.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)) }
  })
  assert.ok(bounds.top >= 0 && bounds.bottom < bounds.dock && bounds.hit, JSON.stringify(bounds))
  await finish.click({ trial: true })
}

async function sixLines(page, code, width) {
  await page.goto(origin + '/collection/' + code)
  for (const n of shades.slice(0, 6)) {
    await shade(page, n).click()
    await add(page)
  }
  assert.equal(await panel(page).locator('li').count(), 6)
  assert.ok(await panel(page).locator('ul').evaluate(el => el.scrollHeight > el.clientHeight && el.clientHeight > 0))
  await shade(page, 1).click()
  await page.evaluate(() => window.scrollTo(0, 0))
  await assertReachable(page)
  const before = await dock(page).boundingBox()
  await dock(page).getByRole('spinbutton').fill('50')
  await button(page, 'Add to selection').click()
  assert.equal(await dock(page).getByRole('alert').innerText(), stockError)
  assert.ok((await dock(page).boundingBox()).height > before.height)
  await assertReachable(page)
  await capture(page, `${code}-error-${width}`)
  await page.evaluate(() => window.scrollTo(0, 180))
  await assertReachable(page)
  await button(page, 'Finish selection').click()
  await page.waitForURL(/\/checkout$/)
  await page.locator('.cart-line').first().waitFor()
  assert.equal(await page.locator('.cart-line').count(), 6)
}

async function checkMobileLayout(page) {
  const issues = await page.evaluate(() => {
    const failures = []
    if (document.documentElement.scrollWidth > innerWidth) failures.push('page overflow')
    const nodes = document.querySelectorAll('.family-page :is(button, h1, legend, p, dt, dd, .purchase-row, .family-purchase-dock)')
    for (const el of nodes) {
      const rect = el.getBoundingClientRect()
      if (el.matches('button') && rect.height < 44) failures.push('short button: ' + el.textContent)
      if (rect.left < -1 || rect.right > innerWidth + 1 || el.scrollWidth > el.clientWidth + 1 ||
        (!el.matches('.family-purchase-dock') && el.scrollHeight > el.clientHeight + 1)) failures.push('clipped: ' + el.textContent)
    }
    return failures
  })
  assert.deepEqual(issues, [])
}

async function mobile(page) {
  const { width } = page.viewportSize()
  await page.goto(origin + '/collection')
  await openFamily(page, 'micro_beads')
  const tap = async locator => {
    await locator.evaluate(el => el.scrollIntoView({ block: 'start' }))
    await locator.tap()
  }
  await tap(shade(page, 7))
  await tap(button(page, 'Roll'))
  await photoLoaded(page, 1201)
  assert.equal(await page.locator('.option-notice').innerText(), '#7 isn’t available in roll. Showing #1.')
  assert.equal(await page.locator('.family-image img').evaluate(img => parseFloat(getComputedStyle(img).transitionDuration)), 0.14)
  await add(page)
  await checkMobileLayout(page)
  await capture(page, `beads-${width}`)
  if (width === 320) {
    await page.addStyleTag({ content: '.family-page :is(button, legend, p, dt, dd, .muted) { font-size: 20px !important; }' })
    await checkMobileLayout(page)
    await capture(page, 'beads-larger-text')
    await page.locator('.family-back').click()
    await openFamily(page, 'thread')
    await tap(shade(page, 14))
    await page.getByText('No photo of this item yet.').waitFor()
    await checkMobileLayout(page)
  }
}

const browser = await chromium.launch({ headless: true, ...(process.env.PORTAL_CHROMIUM ? { executablePath: process.env.PORTAL_CHROMIUM } : {}) })
try {
  await scenario({}, shopping)
  await scenario({}, threadAndSearch)
  await scenario({ restricted: true }, limitedAccess)
  await scenario({ browse: true }, browsingOnly)
  await scenario({}, keyboardAndMotion)
  for (const [width, height] of [[1440, 900], [1366, 768], [1280, 720]]) {
    for (const code of ['micro_beads', 'sample_weft']) {
      await scenario({ viewport: { width, height } }, page => sixLines(page, code, width))
    }
  }
  for (const [width, height] of [[390, 844], [320, 640]]) {
    await scenario({ viewport: { width, height }, touch: true }, mobile)
  }
  await scenario({ viewport: { width: 320, height: 640 }, restricted: true }, async page => {
    await page.goto(origin + '/collection/micro_beads')
    await page.locator('.option-fixed').waitFor()
    await checkMobileLayout(page)
  })
  console.log('Accessory family browser checks passed')
} finally { await browser.close() }
