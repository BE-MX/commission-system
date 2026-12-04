import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
const [origin, modulePath, executablePath, output] = process.argv.slice(2)
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
await mkdir(output, { recursive: true })
const { chromium } = createRequire(import.meta.url)(modulePath)
const browser = await chromium.launch({ executablePath, headless: true })
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
const page = await context.newPage(), errors = []
page.on('pageerror', error => errors.push(error.message))
const qr = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAEoAAABKAQAAAAA0q//cAAABHUlEQVR4nK2SMWrDMBSGf1daAgJlDRiKIeBVRYFQqJGhay/RA3TqOQpZC7lEDlCQcaFLigNeewgbCbIovBJowVLWeHr8fHzPP08Z4e9rbv4n4BpjxuH9mNVxaoZvkT9Swo41Gz/Ao5QDKG6Xdn6RssHX6TZpF9XChiRt5uWxrLLEQBhzpihpXH0+lXi7KCQO71gfohYcx5XyO3FHUwPIdVrqoMhGhplHsVlvIwNIkAMkJWzJf9r21CSsIh2sEwm7X4ke+RD9L8hKsrrtzJTleF1mqp+9sJgdCHo/hIgFGUZBQ0fbQERGtUZF7PnGOwkvbOw1TjlnWOJVugsdHpIWwHNfqK/klQBb1XeXN8ZJ1PfJNjAJKWLv+cYT2dXGXzCCc4YGQIXaAAAAAElFTkSuQmCC', 'base64')
const qrPath = '/api/portal/v1/sales-contact/qr/'
const fullContact = { display_name: 'April', email: 'april@example.com', whatsapp: '+8613800000000',
  whatsapp_link: 'https://wa.me/message/AbC123xyz', instagram: 'april.l',
  whatsapp_qr_url: qrPath + 'whatsapp?v=g-1111111111111111',
  instagram_qr_url: qrPath + 'instagram?v=g-2222222222222222' }
let contact = fullContact, denied = false
const missingImages = new Set()
await context.route('**/api/**', async route => {
  const path = new URL(route.request().url()).pathname
  let data = {}, status = 200
  if (path.endsWith('/session')) data = { me: { account_public_id: '11111111-1111-4111-8111-111111111111', company_display_name: 'Contact QA' }, capabilities: { view_catalog: true, view_price: true, place_order: true }, csrf_token: 'test-csrf' }
  else if (path.endsWith('/catalog')) data = { items: [], total: 0, page: 1, page_size: 24 }
  else if (path.endsWith('/catalog/families')) data = { items: [], ungrouped_count: 0 }
  else if (path.endsWith('/sales-contact')) { data = denied ? { error_code: 'AUTH_REQUIRED' } : { contact }; status = denied ? 401 : 200 }
  else if (path.startsWith(qrPath)) {
    assert.equal(route.request().headers().referer, undefined)
    if (missingImages.has(path.slice(qrPath.length))) return route.fulfill({ status: 404 })
    return route.fulfill({ contentType: 'image/png', headers: { 'Cache-Control': 'no-store' }, body: qr })
  }
  else throw new Error('Unexpected API: ' + path)
  return route.fulfill({ status, json: { code: status, message: status === 200 ? 'ok' : 'Please sign in again.', data } })
})
try {
  await page.goto(origin)
  await page.getByRole('button', { name: 'Contact your representative', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Your LeShine representative', exact: true })
  await dialog.getByRole('heading', { name: 'April', exact: true }).waitFor()
  assert.equal(await dialog.getByRole('link', { name: 'Email April' }).getAttribute('href'), 'mailto:april%40example.com')
  assert.equal(await dialog.getByRole('link', { name: 'Chat with April on WhatsApp' }).getAttribute('href'), fullContact.whatsapp_link)
  assert.equal(await dialog.getByRole('link', { name: 'Follow April on Instagram' }).getAttribute('href'), 'https://www.instagram.com/april.l/')
  assert.deepEqual(await dialog.getByRole('link').evaluateAll(links => links.map(link => link.getAttribute('aria-label'))),
    ['Chat with April on WhatsApp', 'Email April', 'Follow April on Instagram'])
  const whatsappQr = dialog.getByAltText('WhatsApp QR code'), instagramQr = dialog.getByAltText('Instagram QR code')
  const show = dialog.getByRole('button', { name: 'Show QR codes' }), hide = dialog.getByRole('button', { name: 'Hide QR codes' })
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    if (width < 560) {
      await show.waitFor()
      await whatsappQr.waitFor({ state: 'hidden' })
      assert.equal(await show.getAttribute('aria-expanded'), 'false')
      await show.click()
      await hide.waitFor()
      assert.equal(await hide.getAttribute('aria-expanded'), 'true')
    } else {
      assert.equal(await show.isVisible(), false)
    }
    await whatsappQr.waitFor()
    await instagramQr.waitFor()
    for (const image of [whatsappQr, instagramQr]) {
      assert.equal(await image.getAttribute('referrerpolicy'), 'no-referrer')
      await page.waitForFunction(img => img.complete && img.naturalWidth > 0, await image.elementHandle())
    }
    assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1))
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await dialog.screenshot({ animations: 'disabled', path: `${output}/contact-${width}.png` })
    if (width < 560) {
      await hide.click()
      await show.waitFor()
      await whatsappQr.waitFor({ state: 'hidden' })
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  missingImages.add('whatsapp')
  contact = { ...fullContact, whatsapp_qr_url: qrPath + 'whatsapp?v=g-3333333333333333' }
  const refresh = dialog.getByRole('button', { name: 'Refresh contact' })
  await refresh.click()
  await instagramQr.waitFor()
  await whatsappQr.waitFor({ state: 'detached' })
  missingImages.add('instagram')
  contact = { ...contact, instagram_qr_url: qrPath + 'instagram?v=g-4444444444444444' }
  await refresh.click()
  await dialog.getByRole('heading', { name: 'April', exact: true }).waitFor()
  await dialog.getByRole('region', { name: 'Contact QR codes' }).waitFor({ state: 'detached' })
  assert.equal(await dialog.locator('img').count(), 0)
  contact = { ...fullContact, whatsapp_qr_url: 'https://example.test/qr.png', instagram_qr_url: qrPath + 'instagram/../../session?v=g-123' }
  await refresh.click()
  await dialog.getByRole('heading', { name: 'April', exact: true }).waitFor()
  assert.equal(await dialog.locator('img').count(), 0)
  contact = { display_name: 'April', email: 'april@example.com', whatsapp: '+8613800000000' }
  await refresh.click()
  await dialog.getByRole('link', { name: 'Chat with April on WhatsApp' }).waitFor()
  assert.equal(await dialog.getByRole('link', { name: 'Chat with April on WhatsApp' }).getAttribute('href'), 'https://wa.me/8613800000000')
  assert.equal(await dialog.getByRole('link', { name: 'Email April' }).count(), 1)
  assert.equal(await dialog.getByRole('region', { name: 'Contact QR codes' }).count(), 0)
  contact = null
  await dialog.getByRole('button', { name: 'Refresh contact' }).click()
  await dialog.getByText('Your representative’s contact details are not available here yet.', { exact: false }).waitFor()
  assert.equal(await dialog.getByRole('link').count(), 0)
  contact = { display_name: 'Bella', email: 'bella@example.com', whatsapp: null }
  await dialog.getByRole('button', { name: 'Refresh contact' }).click()
  await dialog.getByRole('heading', { name: 'Bella', exact: true }).waitFor()
  assert.equal(await dialog.getByRole('link', { name: 'Email April' }).count(), 0)
  await page.keyboard.press('Escape')
  await dialog.waitFor({ state: 'hidden' })
  assert.equal(await page.getByRole('button', { name: 'Contact your representative' }).evaluate(el => el === document.activeElement), true)
  await page.getByRole('button', { name: 'Contact your representative' }).click()
  await dialog.getByRole('heading', { name: 'Bella', exact: true }).waitFor()
  denied = true
  await dialog.getByRole('button', { name: 'Refresh contact' }).click()
  await dialog.waitFor({ state: 'hidden' })
  assert.equal(await page.getByText('bella@example.com', { exact: false }).count(), 0)
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({ status: 'pass', scope: 'mocked APIs; real built customer UI', checks: [
    'accessible link names and priority', '1440/390/320', 'mobile show-hide', 'QR 404 cleanup', 'reject other image paths',
    'legacy contact response', 'approval withdrawal empty state', 'current owner replacement', 'escape focus', 'expired session clears contact',
  ] }))
} finally { await browser.close() }
