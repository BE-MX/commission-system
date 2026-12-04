import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { withPortalConfiguration } from './portalCustomerFixture.mjs'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_ADMIN_ORIGIN || process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3211'
const output = process.env.PORTAL_QA_OUTPUT
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
if (output) await mkdir(output, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.PORTAL_CHROMIUM, headless: true })
const context = await browser.newContext({ viewport: { width: 1440, height: 950 }, reducedMotion: 'reduce' })
const page = await context.newPage()
const accessId = '11111111-1111-4111-8111-111111111111'
const accountId = '22222222-2222-4222-8222-222222222222'
const noteId = '33333333-3333-4333-8333-333333333333'
const company = 'Synthetic Buyer Company'
const customerNumber = '9007199254740993'
const author = 'Synthetic Reviewer'
const moment = '2026-12-04T09:00:00'
const originalNote = '交接时确认采购包装'
const revisedNote = '交接时确认采购包装和发票地址'
let permissions = ['portal_access:read', 'portal_access:admin']
let denied = false, failList = false, createLost = true, accountLost = true
let access = withPortalConfiguration({ id: accessId, company_display_name: company,
  canonical_customer_id: customerNumber, sales_user_id: '5', sales_user_name: author,
  status: 'enabled', row_version: 1, catalog_version: 1, mapping_version: 1,
  capabilities: { can_view_price: true, can_order: true }, catalog_item_ids: ['withdrawn-product'],
  catalog_summary: { granted_count: 1, visible_count: 1, retained_count: 0, published_total: 2,
    families: [{ code: 'tape', name: 'Tape Hair', status: 'enabled', cells: { super: { granted: 1, total: 2 } } }] },
  price_summary: { method: 'specific', specific_count: 1, without_specific_count: 0,
    missing_specific_count: 0, without_standard_count: 0, has_customer_rule: false,
    rule: null, markup: { typical: 10, min: 10, max: 10 } },
})
let account = { id: accountId, email: 'buyer@example.com', contact_name: 'Synthetic Buyer',
  status: 'active', row_version: 1, password_configured: true, membership_status: 'active' }
let note = null, versions = []
const calls = [], errors = [], receipts = new Map()
const root = `/api/portal/admin/v1/customers/${accessId}`
const rowData = () => ({ ...access, note_summary: note?.status === 'active'
  ? { count: 1, latest: note } : { count: 0, latest: null } })
page.on('pageerror', error => errors.push(error.message))
await context.addInitScript(() => {
  localStorage.setItem('ark_access_token', 'synthetic-test-only')
  sessionStorage.setItem('leshine_welcome_shown_session', '1')
})
await context.route('https://**', route => route.abort())
await context.route('**/api/**', async route => {
  const request = route.request(), path = new URL(request.url()).pathname, method = request.method()
  const result = (data, status = 200, message = 'ok') => route.fulfill({
    status, json: { code: status, message, data },
  })
  if (path === '/api/auth/me') return route.fulfill({ json: { id: 5, name: author, roles: [], permissions } })
  if (path === '/api/auth/refresh') return route.fulfill({ json: { access_token: 'synthetic-test-only' } })
  if (path === '/api/portal/admin/v1/customers') {
    return failList ? result({ error_code: 'SERVICE_UNAVAILABLE' }, 503, '列表暂不可用')
      : result({ items: [rowData()], total: 1 })
  }
  if (path === root && method === 'GET') {
    return denied ? result({ error_code: 'RESOURCE_NOT_FOUND' }, 404, '记录不存在或不在当前授权范围内。')
      : result({ ...rowData(), notes: note ? [note] : [],
        accounts: { items: [account], total: 1, active_count: Number(account.status === 'active'), page: 1, page_size: 20 } })
  }
  if (path === `${root}/notes/${noteId}/history`) return result({ items: versions })
  if (method === 'GET') return result({})
  const operation = { path, method, body: request.postDataJSON(),
    version: request.headers()['if-match'], key: request.headers()['idempotency-key'] }
  calls.push(operation)
  if (path === `${root}/notes`) {
    const previous = receipts.get(operation.key)
    assert.match(operation.key, /^[0-9a-f-]{36}$/i)
    if (previous) {
      assert.deepEqual(operation.body, previous)
      return result({ id: noteId, row_version: 1, replayed: true })
    }
    receipts.set(operation.key, operation.body)
    note = { id: noteId, content: operation.body.content, row_version: 1, status: 'active', author, created_at: moment }
    if (createLost) { createLost = false; return route.abort('failed') }
    return result({ id: noteId, row_version: 1, replayed: false }, 201)
  }
  if (path.startsWith(`${root}/notes/${noteId}`)) {
    assert.equal(operation.version, `"${note.row_version}"`)
    if (path.endsWith('/revoke')) {
      note = { ...note, row_version: 3, status: 'revoked', revoker: author, revoked_at: moment }
    } else {
      versions = [{ version: 1, content: note.content, editor: author, changed_at: moment }]
      note = { ...note, content: operation.body.content, row_version: 2, editor: author, updated_at: moment }
    }
    return result({ id: noteId, row_version: note.row_version })
  }
  if (path === root) {
    assert.equal('catalog_item_ids' in operation.body, false)
    access = { ...access, ...operation.body, row_version: access.row_version + 1 }
    return result(access)
  }
  if (path.endsWith(`/accounts/${accountId}`)) {
    account = { ...account, status: operation.body.status, row_version: account.row_version + 1 }
    if (accountLost) { accountLost = false; return route.abort('failed') }
    return result(account)
  }
  return result({})
})

const listRow = page.getByRole('row').filter({ hasText: company }).filter({ hasText: customerNumber })
const drawer = page.getByRole('dialog', { name: '客户访问与账号', exact: true })
const action = page.locator('.portal-access-action:visible')
const notes = drawer.getByRole('region', { name: '注意事项' })
const button = (scope, name) => scope.getByRole('button', { name, exact: true })
async function open() {
  await page.goto(`${origin}/portal/customers`)
  await openDrawer()
}
async function openDrawer() {
  await listRow.getByText(company, { exact: true }).waitFor()
  await button(listRow, '管理').click()
  await drawer.getByRole('heading', { name: company, exact: true }).waitFor()
  await drawer.getByText('buyer@example.com', { exact: true }).waitFor()
}
async function saveAction(reason) {
  await action.getByRole('textbox', { name: '操作原因' }).fill(reason)
  await action.getByRole('checkbox', { name: '我已核对客户与影响，确认本次操作' }).press('Space')
  await button(action, '确认操作').click()
}

try {
  await open()
  await drawer.getByText('Tape Hair', { exact: true }).waitFor()
  await drawer.getByText(/多为标准价 \+10%/).waitFor()
  assert.equal(await listRow.getByText(/\+10%/).count(), 0)

  await notes.getByRole('textbox', { name: '新增注意事项' }).fill(originalNote)
  await button(notes, '添加注意事项').click()
  await page.getByText(/添加结果需要核对/).waitFor()
  await notes.getByText(originalNote, { exact: true }).waitFor()
  await drawer.locator('.el-drawer__close-btn').click()
  await drawer.waitFor({ state: 'hidden' })
  await open()
  await notes.getByRole('textbox', { name: '新增注意事项' }).fill(originalNote)
  await button(notes, '添加注意事项').click()
  await page.getByText('添加注意事项成功', { exact: true }).waitFor()
  assert.equal(receipts.size, 1)
  assert.equal(calls[0].key, calls[1].key)
  assert.equal(await notes.getByRole('article').count(), 1)
  await listRow.getByText(originalNote, { exact: true }).waitFor()

  await button(notes, '编辑').click()
  await notes.getByRole('textbox', { name: '修改注意事项' }).fill(revisedNote)
  await button(notes, '保存修改').click()
  await notes.getByText(revisedNote, { exact: true }).waitFor()
  await button(notes, '查看历史').click()
  await notes.getByText(originalNote, { exact: true }).waitFor()
  await button(notes, '撤销').click()
  await button(page, '确定撤销注意事项').click()
  await notes.getByText('暂无有效注意事项').waitFor()
  assert.equal(await listRow.getByText(revisedNote, { exact: true }).count(), 0)
  await button(notes, '已撤销 1 条 · 查看').click()
  await notes.getByText(revisedNote, { exact: true }).waitFor()
  if (output) await page.screenshot({ path: `${output}/customer-notes-1440.png` })

  await button(drawer, '停用账号').click()
  await saveAction('Account no longer used')
  await button(action, '读取当前状态').click()
  await button(drawer, '恢复账号').waitFor()
  assert.equal(calls.filter(call => call.path.endsWith(`/accounts/${accountId}`)).length, 1)
  await button(drawer, '恢复账号').click()
  await saveAction('Reviewed configured account')
  await button(drawer, '停用账号').waitFor()
  assert.equal(calls.filter(call => call.path.endsWith(`/accounts/${accountId}`))[1].version, '"2"')

  await page.setViewportSize({ width: 390, height: 844 })
  await button(drawer, '设置客户访问').click()
  await action.getByRole('radio', { name: '暂停', exact: true }).press('Space')
  await action.getByRole('checkbox', { name: '允许查看价格、订单金额与 PI' }).press('Space')
  assert.equal(await action.getByRole('checkbox', { name: '允许下单及确认交易条件' }).isChecked(), false)
  assert.ok(await action.evaluate(element => element.scrollWidth <= element.clientWidth + 1))
  await saveAction('Suspend customer access')
  await drawer.getByText('已暂停', { exact: true }).waitFor()
  assert.equal(await button(drawer, '创建采购账号').isDisabled(), true)
  assert.deepEqual(access.catalog_item_ids, ['withdrawn-product'])

  denied = true
  await button(drawer, '刷新详情').click()
  await drawer.getByText('记录不存在或不在当前授权范围内。', { exact: true }).waitFor()
  assert.equal(await drawer.getByText('buyer@example.com', { exact: true }).count(), 0)
  denied = false
  permissions = ['portal_access:read']
  await open()
  assert.equal(await button(drawer, '设置客户访问').isVisible(), false)
  assert.equal(await button(notes, '添加注意事项').isVisible(), false)
  await drawer.locator('.el-drawer__close-btn').click()
  await drawer.waitFor({ state: 'hidden' })
  failList = true
  await button(page, '刷新').click()
  await page.getByText('列表暂不可用', { exact: true }).waitFor()
  assert.equal(await listRow.count(), 0)
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({ status: 'pass', writeCalls: calls.length, noteEffects: receipts.size,
    scenarios: ['list and drawer', 'note replay after reload', 'edit, history and revoke', 'account readback',
      '390px access settings', 'read-only controls', 'scope denial', 'list failure'] }))
} finally {
  await browser.close()
}
