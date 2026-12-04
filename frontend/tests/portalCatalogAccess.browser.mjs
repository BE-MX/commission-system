import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { withPortalConfiguration } from './portalCustomerFixture.mjs'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ executablePath: process.env.PORTAL_CHROMIUM, headless: true })
const context = await browser.newContext({ viewport: { width: 1366, height: 768 }, reducedMotion: 'reduce' })
const page = await context.newPage()
const id = '11111111-1111-4111-8111-111111111111'
const old = { id: '22222222-2222-4222-8222-222222222222', model_name: 'Withdrawn Model', color_name: 'Black',
  length: '20', weight: '100', sale_unit: 'pack', status: 'disabled', color_type: '单色' }
const fresh = { ...old, id: '33333333-3333-4333-8333-333333333333', model_name: 'Published Model',
  status: 'published', has_standard_price: true }
const origin = process.env.PORTAL_ADMIN_ORIGIN || process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3211'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
let items = [old], version = 1, writeMode = 'success', readMode = 'success'
let permissions = ['portal_access:read', 'portal_access:admin']
const calls = [], errors = []
const access = () => withPortalConfiguration({
  id, company_display_name: 'Synthetic Catalog Buyer', canonical_customer_id: '12', sales_user_id: '5', status: 'draft',
  row_version: version, capabilities: { can_view_price: true, can_order: false }, catalog_version: version,
  mapping_version: 0, catalog_item_ids: items.map(item => item.id), accounts: { items: [], total: 0 },
})
page.on('pageerror', error => errors.push(error.message))
await context.addInitScript(() => {
  localStorage.setItem('ark_access_token', 'synthetic-test-only')
  sessionStorage.setItem('leshine_welcome_shown_session', '1')
})
await context.route('https://**', route => route.abort())
await context.route('**/api/**', async route => {
  const req = route.request(), path = new URL(req.url()).pathname
  if (path === '/api/auth/me') return route.fulfill({ json: { id: 5, name: 'Synthetic Sales', roles: [], permissions } })
  if (path === '/api/auth/refresh') return route.fulfill({ json: { access_token: 'synthetic-test-only' } })
  const fail = (status, error_code, message) => route.fulfill({ status, json: { code: status, message, data: { error_code } } })
  let data = {}
  if (path.endsWith('/catalog/workspace')) {
    if (readMode === 'denied') return fail(403, 'ACTION_FORBIDDEN', '当前员工无此操作权限。')
    if (readMode === 'failure') return fail(500, 'SERVER_ERROR', '暂时无法读取。')
    data = { ...access(), can_manage: permissions.includes('portal_access:admin'), families: [],
      can_view_price: true, uses_specific_prices: true,
      items: [old, fresh].filter(item => item === fresh || items.includes(item))
        .map(item => ({ ...item, granted: items.includes(item) })) }
  } else if (path.endsWith(`/customers/${id}/catalog`) && req.method() === 'PATCH') {
    const body = req.postDataJSON()
    calls.push({ body, version: req.headers()['if-match'] })
    if (writeMode === 'mapping') return fail(409, 'MAPPING_CONFLICT', '客户型号、颜色或货号存在歧义，请调整后重试。')
    if (writeMode === 'stale') return fail(409, 'VERSION_CONFLICT', '记录已变化，请刷新确认。')
    if (writeMode === 'denied') return fail(404, 'RESOURCE_NOT_FOUND', '记录不存在或不在当前授权范围内。')
    items = [old, fresh].filter(item => body.catalog_item_ids.includes(item.id))
    version++
    if (writeMode === 'lost') return route.abort('failed')
    data = { ...access(), items }
  } else if (path.endsWith(`/customers/${id}`)) data = access()
  else if (path.endsWith('/portal/admin/v1/customers')) data = { items: [access()], total: 1 }
  return route.fulfill({ json: { code: 200, message: 'ok', data } })
})

const dialog = page.locator('.portal-catalog-access:visible')
const confirm = page.locator('.portal-catalog-confirm:visible')
const button = (root, name) => root.getByRole('button', { name, exact: true })
const row = name => dialog.getByRole('row').filter({ hasText: name })
async function open(mode = '管理') {
  await page.goto(`${origin}/portal/customers`)
  await button(page, '管理').click()
  await button(page, `${mode}商品授权`).click()
  await dialog.waitFor()
}
async function prepare() {
  await button(dialog, '保存授权（1）').click()
  await confirm.getByRole('textbox', { name: '商品授权操作原因' }).fill('Reviewed customer range')
}
try {
  readMode = 'failure'
  await open()
  await button(dialog, '重新读取').waitFor()
  readMode = 'success'
  await button(dialog, '重新读取').press('Enter')
  await button(row('Published Model'), '授权').press('Enter')
  await button(dialog, '保存授权（1）').waitFor()
  await page.keyboard.press('Escape')
  await button(page, '继续编辑').click()
  assert.equal(await dialog.count(), 1)
  await prepare()
  await confirm.getByText(/保存后会直接按标准价报给客户/).waitFor()
  writeMode = 'mapping'
  await button(confirm, '确认授权 1 个').press('Enter')
  await confirm.getByRole('alert').filter({ hasText: '存在歧义' }).waitFor()
  await button(confirm, '返回修改').press('Enter')
  await prepare()
  writeMode = 'stale'
  await button(confirm, '确认授权 1 个').press('Enter')
  await button(dialog, '读取最新授权').waitFor()
  assert.equal(await confirm.count(), 0)
  assert.equal(await button(dialog, '保存授权（1）').isDisabled(), true)
  readMode = 'failure'
  await button(dialog, '读取最新授权').press('Enter')
  await dialog.getByText('商品授权读取失败，请重新读取。', { exact: true }).waitFor()
  assert.equal(await button(dialog, '关闭').isDisabled(), false)
  await page.keyboard.press('Escape')
  await button(page, '放弃改动').click()
  await dialog.waitFor({ state: 'hidden' })
  readMode = 'success'
  await open()

  await button(row('Published Model'), '授权').press('Enter')
  await prepare()
  writeMode = 'lost'
  await button(confirm, '确认授权 1 个').press('Enter')
  await button(dialog, '读取当前授权并放弃草稿').waitFor()
  assert.equal(await button(dialog, '关闭').isDisabled(), true)
  await page.keyboard.press('Escape')
  assert.equal(await dialog.count(), 1)
  readMode = 'failure'
  await button(dialog, '读取当前授权并放弃草稿').press('Enter')
  await dialog.getByText('商品授权读取失败，请重新读取。', { exact: true }).waitFor()
  assert.equal(await button(dialog, '保存授权（1）').isDisabled(), true)
  readMode = 'success'
  await button(dialog, '读取当前授权并放弃草稿').press('Enter')
  await row('Published Model').getByText('已授权', { exact: true }).waitFor()
  assert.equal(calls.length, 3)
  assert.deepEqual(calls[2], {
    body: { catalog_item_ids: [old.id, fresh.id], reason: 'Reviewed customer range' }, version: '"1"',
  })
  await button(row('Withdrawn Model'), '取消授权').press('Enter')
  await button(row('Withdrawn Model'), '撤销取消，保留授权').press('Enter')
  await button(row('Published Model'), '取消授权').press('Enter')
  await prepare()
  writeMode = 'denied'
  await button(confirm, '确认取消 1 个').press('Enter')
  await dialog.getByText('当前无法查看此客户的商品授权，请核对登录状态和客户归属。', { exact: true }).waitFor()
  assert.equal(await page.getByText('Synthetic Catalog Buyer', { exact: true }).count(), 0)
  await button(dialog, '关闭').press('Enter')
  await dialog.waitFor({ state: 'hidden' })
  await page.waitForFunction(refresh => document.activeElement === refresh, await button(page, '刷新').elementHandle())

  permissions = ['portal_access:read']
  await open('查看')
  await row('Published Model').getByText('已授权', { exact: true }).waitFor()
  assert.equal(await dialog.getByRole('checkbox').count(), 0)
  assert.equal(await dialog.getByRole('button', { name: /保存授权/ }).count(), 0)
  assert.equal(calls.length, 4)
  assert.deepEqual(errors, [])
  console.log('Portal catalog browser checks passed: keyboard, recovery, mapping, version conflict, read-only.')
} finally {
  await browser.close()
}
