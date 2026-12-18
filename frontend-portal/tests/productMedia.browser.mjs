import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3210'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const id = n => `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`
const catalog = '/api/portal/v1/catalog'
const photo = n => `${catalog}/${id(n)}/image?version=1`
const swatch = n => `${catalog}/swatches/${id(n)}/image?version=1`
const video = n => `${catalog}/videos/${id(n)}?version=2`
const poster = n => `${catalog}/videos/${id(n)}/poster?version=2`
const grades = ['Standard', 'Super', 'Ultra']
const variants = grades.flatMap((label, grade) => ['18', '20'].flatMap((length, size) =>
  ['8', '2B', '1006'].map((shade, color) => {
    const binding = 10 * grade + color + 1, recording = color === 0 ? 1 : binding
    const filmed = grade < 2 && color < 2
    return {
      item_id: id(100 * size + binding), grade: label.toLowerCase(), grade_label: label + ' Double Drawn',
      length, color_code: '#' + shade, color_key: shade, color_label: '#' + shade, color_type: 'solid',
      model_name: 'Genius Weft', sale_unit: 'piece', unit_weight_grams: '20', unit_price: '20.00',
      availability: 'available', min_order_qty: 1, step_qty: 1,
      image_url: color === 0 ? photo(binding) : null, swatch_url: color === 2 ? null : swatch(binding) + '&size=thumb',
      video_url: filmed ? video(binding) : null, video_poster_url: filmed ? poster(binding) : null,
      video_key: filmed ? recording.toString(16).padStart(24, '0') : null,
    }
  })))
const families = [
  { code: 'genius_weft_20g', display_name: 'Genius Weft 20g/piece', variants },
  { code: 'k_tip', display_name: 'K Tip', variants: variants.filter(v => v.grade === 'ultra') },
  { code: 'thread', display_name: 'Thread', option_axes: [{ label: 'Material', values: ['Nylon'] }],
    variants: [{ ...variants[1], option_values: ['Nylon'], grade: null, grade_label: null, length: '', category: 'accessory' }] },
]

// Record a small portrait clip in memory so the browser exercises its actual
// decoder, play/pause events and network errors without external media or files.
async function makeClip(browser) {
  const page = await browser.newPage()
  try {
    return Buffer.from(await page.evaluate(async () => {
      const canvas = document.createElement('canvas')
      canvas.width = 54
      canvas.height = 96
      const ctx = canvas.getContext('2d')
      const stream = canvas.captureStream(12)
      const recorder = new MediaRecorder(stream, { mimeType: 'video/webm;codecs=vp8' })
      const parts = []
      recorder.ondataavailable = event => parts.push(event.data)
      const stopped = new Promise((resolve, reject) => {
        recorder.onstop = resolve
        recorder.onerror = event => reject(event.error)
      })
      recorder.start()
      for (let i = 0; i < 24; i++) {
        ctx.fillStyle = i % 2 ? 'sienna' : 'tan'
        ctx.fillRect(0, 0, 54, 96)
        await new Promise(resolve => setTimeout(resolve, 100))
      }
      recorder.stop()
      await stopped
      return Array.from(new Uint8Array(await new Blob(parts).arrayBuffer()))
    }))
  } finally { await page.close() }
}

async function scenario(width, check) {
  const context = await browser.newContext({ viewport: { width, height: width === 1440 ? 1000 : 812 }, hasTouch: width < 900 })
  const errors = [], requests = []
  const network = { requests, fail: false }
  await context.route('**/api/portal/v1/**', async route => {
    const url = new URL(route.request().url()), path = url.pathname
    const send = data => route.fulfill({ json: { code: 200, message: 'OK', data } })
    if (path.endsWith('/session')) return send({ me: { account_public_id: id(99), company_display_name: 'Sample Salon' },
      capabilities: { view_catalog: true, view_price: true, place_order: true }, csrf_token: 'test-csrf' })
    if (path.endsWith('/sales-contact')) return send({ assigned: false })
    if (path.endsWith('/delivery-profile')) return send({ delivery: null, row_version: 1 })
    if (path.endsWith('/ordering-terms')) return send({ payment_terms: [], auto_fees: { enabled: false } })
    if (path.endsWith('/availability')) return send({ items: [], catalog_version: 1 })
    if (path.endsWith('/image') || path.endsWith('/poster')) {
      return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="54" height="96"><rect width="54" height="96" fill="tan"/></svg>' })
    }
    if (path.startsWith(catalog + '/videos/')) {
      requests.push(path + url.search)
      if (network.hold) await network.hold
      if (network.fail) return route.fulfill({ status: 503, body: 'Unavailable' })
      return route.fulfill({ contentType: 'video/webm', headers: { 'Cache-Control': 'no-store' }, body: clip })
    }
    const family = families.find(item => path === catalog + '/families/' + item.code)
    if (family) return send({ ...family, catalog_version: 1, mapping_version: 1 })
    errors.push('Unexpected request ' + path)
    return route.abort()
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  try {
    await page.goto(origin + '/collection/genius_weft_20g')
    await page.getByRole('heading', { name: families[0].display_name, level: 1 }).waitFor()
    await check(page, network)
    await noOverflow(page)
    assert.deepEqual(errors, [])
  } finally { await context.close() }
}

const noOverflow = async page => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
const button = (page, name) => page.getByRole('button', { name, exact: true })
const shade = (page, code) => page.locator('.swatch-chip').filter({ hasText: '#' + code })
const ratio = (page, name) => button(page, name + ' Double Drawn')
const duration = locator => locator.evaluate(node => parseFloat(getComputedStyle(node).transitionDuration))
const playing = (page, src) => page.waitForFunction(path => {
  const el = document.querySelector('.media-video')
  return el?.getAttribute('src') === path && !el.paused && el.currentTime > 0
}, src)
const paused = page => page.waitForFunction(() => document.querySelector('.media-video')?.paused)
const hidden = (page, value) => page.evaluate(hide => {
  Object.defineProperty(document, 'hidden', { configurable: true, value: hide })
  document.dispatchEvent(new Event('visibilitychange'))
}, value)
async function photoLoaded(page, main, thumb) {
  await page.waitForFunction(([full, small]) => {
    const image = document.querySelector('.family-image img')
    const first = document.querySelector('.media-thumb img')
    return image?.dataset.source === full && image.naturalWidth && first?.dataset.source === small && first.naturalWidth
  }, [main + '&size=full', thumb + '&size=thumb'])
}

async function desktop(page, { requests }) {
  const player = page.locator('.media-video'), play = page.locator('.media-play')
  const sound = button(page, 'Sound'), expand = button(page, 'Full screen')
  const thumbs = page.locator('.media-thumb'), image = page.locator('.family-image img')
  await photoLoaded(page, photo(1), photo(1))
  assert.equal(await thumbs.count(), 2)
  const cover = thumbs.last().locator('img')
  await cover.waitFor()
  assert.equal(await cover.getAttribute('data-source'), poster(1) + '&size=thumb')
  assert.equal(await cover.evaluate(el => getComputedStyle(el).objectFit), 'cover')
  assert.equal(await player.count(), 0)
  assert.equal(await sound.count(), 0)
  assert.deepEqual(requests, [])
  await shade(page, '2B').click()
  await photoLoaded(page, swatch(2), swatch(2))
  assert.equal(await duration(image), 0.14)
  await shade(page, '8').press('Enter')
  await photoLoaded(page, photo(1), photo(1))
  assert.equal(await duration(image), 0)
  await ratio(page, 'Super').click()
  await photoLoaded(page, photo(11), photo(11))
  assert.equal(await duration(image), 0.14)
  await ratio(page, 'Standard').press('Space')
  await photoLoaded(page, photo(1), photo(1))
  assert.equal(await duration(image), 0)

  await thumbs.last().click()
  await playing(page, video(1))
  assert.equal(await duration(player), 0.14)
  assert.equal(await player.getAttribute('poster'), poster(1) + '&size=full')
  assert.ok(await player.evaluate(el => el.muted && el.loop && el.playsInline && getComputedStyle(el).objectFit === 'contain'))
  assert.equal(await sound.getAttribute('aria-pressed'), 'false')
  for (const control of [sound, expand, play, thumbs.first(), thumbs.last()]) {
    const box = await control.boundingBox()
    assert.ok(box.width >= 44 && box.height >= 44)
  }
  assert.ok(await expand.isEnabled())
  await player.evaluate(el => {
    el.requestFullscreen = undefined
    el.webkitEnterFullscreen = () => { window.triedFullscreen = true; throw new Error('Fullscreen denied') }
  })
  await expand.click()
  assert.ok(await page.evaluate(() => window.triedFullscreen))
  await page.locator('.family-back').focus()
  await page.keyboard.press('Tab')
  assert.ok(await play.evaluate(el => el === document.activeElement))
  await page.keyboard.press('Space')
  await paused(page)
  await button(page, 'Play video').waitFor()
  await hidden(page, true)
  await hidden(page, false)
  assert.ok(await player.evaluate(el => el.paused))
  await page.keyboard.press('Space')
  await playing(page, video(1))
  await button(page, 'Pause video').waitFor()
  await page.keyboard.press('Tab')
  assert.ok(await sound.evaluate(el => el === document.activeElement))
  await page.keyboard.press('Space')
  assert.equal(await sound.getAttribute('aria-pressed'), 'true')
  assert.equal(await player.evaluate(el => el.muted), false)
  await hidden(page, true)
  await paused(page)
  assert.equal(await sound.getAttribute('aria-pressed'), 'true')
  await hidden(page, false)
  await playing(page, video(1))
  await player.evaluate(el => {
    window.originalPlayer = el
    el.addEventListener('emptied', () => { window.sourceReset = true })
  })
  await button(page, '20"').click()
  assert.equal(await duration(player), 0)
  assert.ok(await player.evaluate(el => el === window.originalPlayer && !el.paused))
  await ratio(page, 'Super').click()
  await playing(page, video(1))
  assert.ok(await player.evaluate(el => el === window.originalPlayer && !el.muted && !window.sourceReset))
  assert.ok(!requests.includes(video(11)))
  await shade(page, '2B').click()
  await playing(page, video(12))
  assert.equal(await player.evaluate(el => el.muted), false)
  await ratio(page, 'Standard').click()
  await playing(page, video(2))
  assert.equal(await player.evaluate(el => el.muted), false)
  await sound.click()
  assert.ok(await player.evaluate(el => el.muted))
  assert.equal(await sound.getAttribute('aria-pressed'), 'false')
  await player.click({ position: { x: 80, y: 100 } })
  await paused(page)
  await play.click()
  await playing(page, video(2))

  const row = page.locator('.media-thumbs'), height = (await row.boundingBox()).height
  await shade(page, '1006').click()
  assert.equal(await player.count(), 0)
  assert.equal(await sound.count(), 0)
  assert.equal(await thumbs.count(), 1)
  assert.equal((await row.boundingBox()).height, height)
  assert.equal(await page.locator('.family-image .product-monogram, .media-thumb .product-monogram').count(), 2)
  await shade(page, '8').click()
  await playing(page, video(1))
  await ratio(page, 'Ultra').click()
  await photoLoaded(page, photo(21), photo(21))
  assert.equal(await thumbs.count(), 1)
  await ratio(page, 'Super').click()
  await playing(page, video(11))
  await thumbs.last().press('ArrowLeft')
  await photoLoaded(page, photo(11), photo(11))
  assert.equal(await duration(image), 0)
  assert.ok(await thumbs.first().evaluate(el => el === document.activeElement))
  await page.keyboard.press('ArrowRight')
  await playing(page, video(11))
  assert.equal(await duration(player), 0)
  assert.ok(await thumbs.last().evaluate(el => el === document.activeElement))
  await sound.click()
  await page.evaluate(() => {
    const play = HTMLMediaElement.prototype.play
    HTMLMediaElement.prototype.play = function () {
      if (!this.muted) {
        window.audibleBlocked = true
        return Promise.reject(new DOMException('Muted only', 'NotAllowedError'))
      }
      return play.call(this)
    }
  })
  await shade(page, '2B').click()
  await playing(page, video(12))
  assert.ok(await player.evaluate(el => window.audibleBlocked && el.muted))
  assert.equal(await sound.getAttribute('aria-pressed'), 'false')
  for (const family of families.slice(1)) {
    await page.goto(origin + '/collection/' + family.code)
    await page.locator('.family-image').waitFor()
    assert.equal(await page.locator('.media-thumbs, video').count(), 0)
  }
  assert.equal(await page.locator('.family-image .product-monogram').count(), 1)
}

async function failure(page, network) {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  let release
  network.hold = new Promise(resolve => { release = resolve })
  network.fail = true
  await page.evaluate(() => {
    const frame = document.querySelector('.family-image')
    const observe = new MutationObserver(() => {
      if (frame.querySelector('video')) window.started ??= performance.now()
      if (frame.querySelector('.media-spinner')) {
        window.waitDuration = performance.now() - window.started
        observe.disconnect()
      }
    })
    observe.observe(frame, { childList: true, subtree: true })
  })
  try {
    await page.locator('.media-thumb').last().click()
    await page.locator('.media-play').focus()
    assert.ok(await button(page, 'Full screen').isDisabled())
    const spinner = page.locator('.media-spinner')
    await spinner.waitFor()
    assert.ok(await page.evaluate(() => window.waitDuration >= 390))
    assert.equal(await spinner.evaluate(el => getComputedStyle(el).animationDuration), '1.6s')
  } finally { release() }
  const retry = button(page, 'Retry')
  await page.getByText('Video unavailable.', { exact: true }).waitFor()
  assert.ok(await retry.evaluate(el => el === document.activeElement))
  assert.equal(await page.locator('.media-spinner').count(), 0)
  await ratio(page, 'Super').click()
  network.fail = false
  await retry.press('Enter')
  await playing(page, video(11))
  assert.ok(await page.locator('.media-play').evaluate(el => el === document.activeElement))
  assert.equal(await retry.count(), 0)
  assert.ok(await button(page, 'Full screen').isEnabled())
}

async function mobile(page) {
  const session = await page.context().newCDPSession(page)
  const frame = page.locator('.family-image')
  const swipe = async dx => {
    await frame.scrollIntoViewIfNeeded()
    const box = await frame.boundingBox()
    const x = Math.round(box.x + box.width / 2), y = Math.round(box.y + box.height * 0.68)
    const touch = (type, offset) => session.send('Input.dispatchTouchEvent', {
      type, touchPoints: type === 'touchEnd' ? [] : [{ x: x + offset, y }],
    })
    await touch('touchStart', 0)
    await touch('touchMove', dx / 2)
    await touch('touchMove', dx)
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(resolve)))
    const transform = await page.locator('.media-stage').evaluate(el => el.style.transform)
    await touch('touchEnd')
    return transform
  }
  await photoLoaded(page, photo(1), photo(1))
  assert.match(await swipe(100), /translateX\(15px\)/)
  assert.equal(await page.locator('video').count(), 0)
  assert.match(await swipe(-100), /translateX\(-40px\)/)
  await playing(page, video(1))
  await noOverflow(page)
  const size = await frame.boundingBox()
  assert.ok(Math.abs(size.width - size.height) < 1)
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
  await paused(page)
  await page.evaluate(() => window.scrollTo(0, 0))
  await playing(page, video(1))
  await swipe(100)
  await photoLoaded(page, photo(1), photo(1))
  await shade(page, '1006').click()
  assert.equal(await page.locator('.media-thumb').count(), 1)
  assert.equal(await swipe(-100), '')
  assert.equal(await page.locator('video').count(), 0)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await shade(page, '8').click()
  await photoLoaded(page, photo(1), photo(1))
  assert.equal(await duration(frame.locator('img')), 0)
  assert.equal(await swipe(-100), '')
  await playing(page, video(1))
  assert.equal(await duration(frame.locator('video')), 0)
  assert.equal(await swipe(100), '')
  await photoLoaded(page, photo(1), photo(1))
}

const browser = await chromium.launch({ headless: true, executablePath: process.env.PORTAL_CHROMIUM })
let clip
try {
  clip = await makeClip(browser)
  await scenario(1440, desktop)
  await scenario(1440, failure)
  await scenario(375, mobile)
  await scenario(320, mobile)
  console.log('Product media browser checks passed')
} finally { await browser.close() }
