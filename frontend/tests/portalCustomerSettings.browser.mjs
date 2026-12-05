import { withPortalConfiguration } from './portalCustomerFixture.mjs'
import { createRequire } from 'node:module'
import assert from 'node:assert/strict'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_ADMIN_ORIGIN || 'http://127.0.0.1:33742'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const id = n => `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`
const customers = [1, 2].map(n => withPortalConfiguration({
  id: id(n), company_display_name: `Synthetic ${n}`, canonical_customer_id: String(n), sales_user_id: '5',
  row_version: 3, status: 'enabled', capabilities: { can_view_price: true, can_order: true },
  catalog_version: 7, mapping_version: 1, catalog_item_ids: [], accounts: { items: [], total: 0 },
}))
const browser = await chromium.launch({ headless: true, executablePath: process.env.PORTAL_CHROMIUM })
try {
  for (const width of [1440, 390]) {
    const context = await browser.newContext({ viewport: { width, height: 900 } })
    const page = await context.newPage(), errors = [], writes = [], reads = []
    let lose = false, wait = false, release, signalRead
    const gate = new Promise(resolve => { release = resolve })
    const delayedRead = new Promise(resolve => { signalRead = resolve })
    const delivery = n => ({ contact_name: `Buyer ${n}`, phone: '123456', address_line1: `Existing address ${n}`,
      address_line2: '', city: 'Paris', region: '', postal_code: '', country_code: 'FR' })
    const saved = { 1: delivery(1), 2: delivery(2) }, versions = { 1: 5, 2: 7 }
    await context.addInitScript(() => {
      localStorage.setItem('ark_access_token', 'synthetic-test-only')
      sessionStorage.setItem('leshine_welcome_shown_session', '1')
    })
    await context.route('https://**', route => route.abort())
    page.on('pageerror', error => errors.push(error.message))
    await context.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname
      const send = data => route.fulfill({ json: { code: 200, message: 'ok', data } })
      if (path === '/api/auth/me') return route.fulfill({ json: { id: 5, name: 'Synthetic Sales', roles: [], permissions: ['portal_access:read', 'portal_access:admin'] } })
      if (path === '/api/auth/refresh') return route.fulfill({ json: { access_token: 'synthetic-test-only' } })
      if (path === '/api/portal/admin/v1/customers') return send({ items: customers, total: 2 })
      const match = path.match(/\/customers\/([^/]+)(?:\/(delivery))?$/)
      if (!match) return send({})
      const n = customers.findIndex(customer => customer.id === match[1]) + 1
      if (!match[2]) return send(customers[n - 1])
      if (request.method() === 'PUT') {
        const body = request.postDataJSON(), version = request.headers()['if-match']
        assert.equal(version, `"${versions[n]}"`)
        saved[n] = body.delivery
        versions[n]++
        writes.push({ n, body, version })
        if (lose) { lose = false; return route.abort('failed') }
        return send({ delivery: saved[n], row_version: versions[n] })
      }
      reads.push(n)
      if (wait && n === 1) {
        wait = false
        signalRead()
        await gate
        return route.fulfill({ json: { code: 200, message: 'ok', data: { delivery: delivery(1), row_version: 5 } } })
          .catch(error => { if (!/closed|canceled|intercepted/i.test(error.message)) throw error })
      }
      return send({ delivery: saved[n], row_version: versions[n] })
    })
    const dialog = page.locator('.portal-customer-settings:visible')
    const address = dialog.getByLabel('地址', { exact: true })
    const button = label => dialog.getByRole('button', { name: label, exact: true })
    const open = async n => {
      await page.locator(`button[data-portal-access="${id(n)}"]`).click()
      await page.getByRole('button', { name: '客户地址', exact: true }).click()
      await dialog.waitFor()
    }
    try {
      await page.goto(origin + '/portal/customers')
      await open(1)
      await address.waitFor()
      assert.equal(await address.inputValue(), 'Existing address 1')
      await address.fill('Updated customer address')
      await button('保存').click()
      await dialog.waitFor({ state: 'hidden' })
      assert.equal(writes[0].version, '"5"')
      assert.equal(writes[0].body.delivery.address_line1, 'Updated customer address')

      await page.getByRole('button', { name: '客户地址', exact: true }).click()
      await address.fill('Committed despite response loss')
      lose = true
      await button('保存').click()
      await dialog.getByText('保存结果未确认，请读取当前资料核对后再编辑。', { exact: true }).waitFor()
      assert(await button('保存').isDisabled())
      assert(await address.isDisabled())
      const count = writes.length, readCount = reads.length
      await button('读取当前资料').click()
      await address.waitFor()
      assert.equal(await address.inputValue(), 'Committed despite response loss')
      assert.equal(writes.length, count)
      assert.equal(reads.length, readCount + 1)

      await button('关闭').click()
      await dialog.waitFor({ state: 'hidden' })
      wait = true
      await page.getByRole('button', { name: '客户地址', exact: true }).click()
      await delayedRead
      await page.goto(origin + '/portal/customers')
      await open(2)
      await address.waitFor()
      release()
      assert.equal(await address.inputValue(), 'Existing address 2')
      assert.deepEqual(errors, [])
    } finally { release(); await context.close() }
  }
  console.log('Customer delivery browser checks passed: version, recovery, late response, desktop and 390px.')
} finally { await browser.close() }
