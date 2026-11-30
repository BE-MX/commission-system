import { createRequire } from 'node:module'
import assert from 'node:assert/strict'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ executablePath: process.env.PORTAL_CHROMIUM, headless: true })
const origin = process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3211'
const order = { request_id: '12345678-1234-1234-1234-123456789abc', request_no: 'REQ-READ-QA', customer_po: 'QA-PO', status: 'submitted', submitted_at: '2026-09-30T09:00:00', currency: 'USD', product_amount: '100.00', total_amount: '120.00' }

async function scenario(failures, { empty = false } = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' })
  const page = await context.newPage()
  const calls = [], posts = [], errors = []
  let releasePending, announcePending, announceFinished
  const pending = new Promise(resolve => { announcePending = resolve })
  const finished = new Promise(resolve => { announceFinished = resolve })
  page.on('pageerror', error => errors.push(error.message))
  await context.addInitScript(() => { localStorage.setItem('ark_access_token', 'synthetic-list-test'); sessionStorage.setItem('leshine_welcome_shown_session', '1') })
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (request.method() !== 'GET') { posts.push(`${request.method()} ${url.pathname}`); return route.abort() }
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith('/api/')) return route.continue()
    if (url.pathname === '/api/auth/me') return route.fulfill({ json: { id: 5, name: 'QA', roles: [], permissions: ['portal_order:read'] } })
    if (url.pathname === '/api/portal/admin/v1/orders') {
      calls.push(url.search)
      const failure = failures.shift()
      if (failure) {
        if (failure.wait) { await new Promise(resolve => { releasePending = resolve; announcePending() }) }
        try { await route.fulfill({ status: failure.status, json: { code: failure.status, message: '读取超时，请刷新后重试。', data: { error_code: failure.code } } }) }
        catch (error) { if (!failure.wait) throw error }
        finally { if (failure.wait) announceFinished() }
        return
      }
      return route.fulfill({ json: { code: 200, message: 'ok', data: { items: empty ? [] : [order], total: empty ? 0 : 1 } } })
    }
    return route.fulfill({ json: { code: 200, message: 'ok', data: {} } })
  })
  await page.goto(`${origin}/portal/orders`)
  return { context, page, calls, posts, errors, pending, finished, release: () => releasePending() }
}

const busy = () => ({ status: 503, code: 'TRANSACTION_BUSY' })
try {
  {
    const { context, page, calls, posts, errors } = await scenario([busy()])
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    assert.equal(calls.length, 2); assert.equal(calls[0], calls[1])
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  {
    const { context, page, calls, posts, errors } = await scenario([busy(), busy()])
    await page.getByText('读取超时，请点击刷新重试。', { exact: true }).waitFor()
    assert.equal(calls.length, 2); assert.equal(calls[0], calls[1])
    assert.equal(await page.getByText('暂无数据', { exact: true }).count(), 0)
    assert.equal(await page.locator('.el-pagination').count(), 0)
    await page.getByRole('button', { name: '刷新', exact: true }).click()
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    assert.equal(calls.length, 3)
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  for (const failure of [{ status: 503, code: 'SERVICE_UNAVAILABLE' }, { status: 500, code: 'TRANSACTION_BUSY' }]) {
    const { context, page, calls, posts, errors } = await scenario([failure])
    await page.getByText('暂时无法读取数据，请重试。', { exact: true }).waitFor()
    assert.equal(calls.length, 1); assert.equal(await page.locator('.el-pagination').count(), 0)
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  {
    const { context, page, posts, errors } = await scenario([], { empty: true })
    await page.getByText('暂无数据', { exact: true }).waitFor()
    assert.equal(await page.locator('.el-pagination').count(), 1)
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  {
    const failures = []
    const { context, page, calls, posts, errors } = await scenario(failures)
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    failures.push(busy())
    await page.locator('.filter-bar .el-select').click()
    await page.getByRole('option', { name: '待业务员审核', exact: true }).click()
    await page.getByRole('button', { name: '查询', exact: true }).click()
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    assert.equal(calls.length, 3); assert.equal(calls[1], calls[2])
    assert.equal(new URLSearchParams(calls[1]).get('status'), 'submitted')
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  {
    const failures = []
    const { context, page, calls, posts, errors, pending, finished, release } = await scenario(failures)
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    failures.push({ ...busy(), wait: true })
    await page.getByRole('button', { name: '刷新', exact: true }).click()
    await pending
    await page.getByRole('button', { name: '重置', exact: true }).click()
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    release(); await finished
    await page.waitForTimeout(100)
    assert.equal(calls.length, 3)
    assert.equal(await page.getByText('读取超时，请点击刷新重试。', { exact: true }).count(), 0)
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  {
    const failures = []
    const { context, page, calls, posts, errors, pending, finished, release } = await scenario(failures)
    await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).waitFor()
    failures.push({ ...busy(), wait: true })
    await page.getByRole('button', { name: '刷新', exact: true }).click()
    await pending
    await page.evaluate(() => {
      const auth = document.querySelector('#app').__vue_app__.config.globalProperties.$pinia._s.get('auth')
      auth.user = { ...auth.user, id: 6 }
    })
    release(); await finished
    await page.waitForTimeout(100)
    assert.equal(calls.length, 2)
    assert.equal(await page.getByRole('cell', { name: 'REQ-READ-QA', exact: true }).count(), 0)
    assert.equal(await page.getByText('读取超时，请点击刷新重试。', { exact: true }).count(), 0)
    assert.equal(await page.locator('.el-pagination').count(), 0)
    assert.deepEqual(posts, []); assert.deepEqual(errors, [])
    await context.close()
  }
  console.log(JSON.stringify({ status: 'pass', scenarios: ['busy retry success', 'busy retry fails and manual refresh recovers', 'other errors do not retry', 'successful empty list', 'retry retains filter', 'new query cancels stale read', 'identity change cancels pending read'], postCount: 0 }))
} finally { await browser.close() }
