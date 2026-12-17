import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { withPortalConfiguration } from './portalCustomerFixture.mjs'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_ADMIN_ORIGIN || process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3211'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const customerId = '11111111-1111-4111-8111-111111111111'
const beadId = '22222222-2222-4222-8222-222222222222'
const threadId = '33333333-3333-4333-8333-333333333333'
const rules = { row_version: 1, status: 'enabled', min_qty: 1, step_qty: 1, sort_order: 2,
  out_of_stock_below: '5', unit_weight_grams: null, allowed_grades: null, item_counts: { unclassified: { total: 1, published: 1 } } }
const families = [
  { ...rules, code: 'thread', display_name: 'Thread', sale_unit: 'piece',
    option_axes: [{ label: 'Material', values: ['Nylon', 'Cotton'] }] },
  { ...rules, code: 'micro_beads', display_name: 'Micro Beads', sale_unit: null,
    option_axes: [{ label: 'Packaging', values: ['Bottle', 'Roll'] }, { label: 'Size', values: ['4 mm', '5 mm'] }] },
]
const product = { color_name: '#1', status: 'published', grade: null, conversion_factor: '1' }
const thread = { ...product, id: threadId, product_id: '13', sku_id: '14', display_name: 'Sample Cord',
  inventory_unit: 'piece', sale_unit: 'piece', family_code: 'thread', option_values: ['Cotton'] }
const swatches = [null, 'thread', 'micro_beads'].map((family_code, index) => ({
  id: String(index + 1), family_code, color_code: '#1', status: 'enabled', row_version: 1,
  color_type: 'solid', color_type_source: 'exact', item_count: 1, image_asset_id: null, display_name: null,
}))
const access = withPortalConfiguration({
  id: customerId, company_display_name: 'Synthetic Buyer', canonical_customer_id: '12', sales_user_id: '5',
  status: 'draft', row_version: 1, catalog_version: 1, mapping_version: 0, catalog_item_ids: [beadId, threadId],
  capabilities: { can_view_price: false, can_order: false }, accounts: { items: [], total: 0 },
})

async function mockApi(context) {
  const writes = [], filters = []
  const bead = { ...product, id: beadId, product_id: '11', sku_id: '12', display_name: 'Sample Ring',
    inventory_unit: 'bottle', sale_unit: 'bottle', family_code: null, option_values: null }
  await context.addInitScript(() => {
    localStorage.setItem('ark_access_token', 'synthetic-test-only')
    sessionStorage.setItem('leshine_welcome_shown_session', '1')
  })
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith('/api/')) return route.continue()
    if (url.pathname === '/api/auth/me') return route.fulfill({ json: { id: 5, name: 'Synthetic Admin', roles: [],
      permissions: ['portal_site:admin', 'portal_access:read', 'portal_access:admin'] } })
    if (url.pathname === '/api/auth/refresh') return route.fulfill({ json: { access_token: 'synthetic-test-only' } })
    const path = url.pathname.replace('/api/portal/admin/v1', '')
    let data = {}
    if (path === '/catalog-families') data = { items: families }
    else if (path === '/catalog') data = { items: [bead, thread], total: 2 }
    else if (path === '/catalog-families/assign' && request.method() === 'POST') {
      const body = request.postDataJSON()
      writes.push(body)
      bead.family_code = body.family_code
      bead.option_values = body.option_values
      data = { assigned: 1, affected_customers: 0 }
    } else if (path === '/color-swatches') {
      const code = url.searchParams.get('family')
      filters.push(code)
      data = { families: families.map(({ code, display_name }) => ({ code, display_name })),
        items: swatches.filter(row => !code || (row.family_code || 'hair') === code),
        unregistered_colors: !code || code === 'thread' ? ['thread:2'] : [] }
    } else if (path === '/customers') data = { items: [access], total: 1 }
    else if (path === `/customers/${customerId}`) data = access
    else if (path === `/customers/${customerId}/catalog/workspace`) {
      data = { ...access, can_manage: true,
        items: [bead, thread].map(item => ({ ...item, granted: true, model_name: item.display_name,
          family_name: families.find(family => family.code === item.family_code)?.display_name, length: '', weight: '' })),
        families: families.map(family => ({ code: family.code, name: family.display_name,
          status: 'enabled', cells: { unclassified: { total: 1, granted: 1 } } })),
      }
    }
    return route.fulfill({ json: { code: 200, message: 'ok', data } })
  })
  return { writes, filters }
}

const button = (root, name) => root.getByRole('button', { name, exact: true })
const row = (root, name) => root.locator('tr.el-table__row').filter({ hasText: name })
async function choose(page, root, label) {
  await root.locator('.el-select').click()
  await page.getByRole('option', { name: label, exact: true }).click()
}
async function checkWidth(page, stage) {
  const overflow = await page.evaluate(() => [
    document.documentElement, ...document.querySelectorAll('.el-dialog, .el-dialog__body'),
  ].filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
    .map(el => [el.className, el.clientWidth, el.scrollWidth]))
  assert.deepEqual(overflow, [], `${stage} horizontal overflow: ${JSON.stringify(overflow)}`)
}

async function classify(page, writes) {
  await page.goto(`${origin}/portal/catalog`)
  const catalog = page.locator('.portal-catalog')
  const threadRow = row(catalog, 'Sample Cord')
  await threadRow.getByText('Cotton', { exact: true }).waitFor()
  await threadRow.getByText('Thread', { exact: false }).first().waitFor()
  await row(catalog, 'Sample Ring').locator('.el-checkbox').click()
  await button(catalog, '归入产品族（1）').press('Enter')
  const dialog = page.locator('.portal-assign-dialog:visible')
  await dialog.getByText('Sample Ring · #1', { exact: true }).waitFor()
  await choose(page, dialog, 'Thread（piece）')
  await dialog.getByRole('radio', { name: 'Cotton', exact: true }).press('Space')
  await choose(page, dialog, 'Micro Beads（按商品单位）')
  const bottle = dialog.getByRole('radio', { name: 'Bottle', exact: true })
  const size = dialog.getByRole('radio', { name: '4 mm', exact: true })
  await dialog.getByText('Bottle', { exact: true }).waitFor()
  assert.equal(await dialog.locator('input[type=radio]:checked').count(), 0)
  await bottle.press('Space')
  await button(dialog, '确认').press('Enter')
  await dialog.getByText('请选择Size。', { exact: true }).waitFor()
  assert.equal(writes.length, 0)
  await size.press('Space')
  await choose(page, dialog, 'Thread（piece）')
  await choose(page, dialog, 'Micro Beads（按商品单位）')
  await dialog.getByText('Bottle', { exact: true }).waitFor()
  assert.equal(await dialog.locator('input[type=radio]:checked').count(), 0)
  await bottle.press('Space')
  await size.press('Space')
  await dialog.getByRole('textbox', { name: '操作原因' }).fill('Verified options')
  await checkWidth(page, 'assign')
  await button(dialog, '确认').press('Enter')
  await dialog.waitFor({ state: 'hidden' })
  assert.deepEqual(writes, [{ item_ids: [beadId], family_code: 'micro_beads', grade: null,
    option_values: ['Bottle', '4 mm'], reason: 'Verified options' }])
  await row(catalog, 'Sample Ring').getByText('Bottle / 4 mm', { exact: true }).waitFor()
  await checkWidth(page, 'catalog')
  await page.getByRole('tab', { name: '产品族', exact: true }).click()
  await row(catalog, 'Micro Beads').getByText('Packaging：Bottle、Roll；Size：4 mm、5 mm', { exact: true }).waitFor()
  await button(row(catalog, 'Thread'), '编辑').press('Enter')
  const editor = page.locator('.portal-family-dialog:visible')
  await editor.getByText('Material：Nylon、Cotton', { exact: true }).waitFor()
  assert.doesNotMatch(await editor.innerText(), /克重|工艺档/)
  await checkWidth(page, 'family editor')
  await button(editor, '取消').press('Enter')
  await editor.waitFor({ state: 'hidden' })
}

async function checkSwatches(page, filters) {
  await page.getByRole('tab', { name: '色块库', exact: true }).click()
  const panel = page.locator('.portal-catalog .tab-body')
  const search = panel.getByRole('search', { name: '色块筛选' })
  const rows = panel.locator('tr.el-table__row')
  await panel.getByText(/尚未登记色块：Thread #2/).waitFor()
  await rows.nth(2).waitFor()
  assert.equal(await rows.count(), 3)
  for (const [name, code, keyword] of [
    ['头发', 'hair', '1'], ['Thread', 'thread', 'swatch-thread-1'], ['Micro Beads', 'micro_beads', 'swatch-beads-1'],
  ]) {
    await choose(page, search, name)
    await search.getByText('筛选条件已修改，查询后生效。', { exact: true }).waitFor()
    const response = page.waitForResponse(res => new URL(res.url()).pathname.endsWith('/color-swatches'))
    await button(search, '查询').press('Enter')
    await response
    await rows.nth(1).waitFor({ state: 'detached' })
    const match = row(panel, name)
    await match.getByText('#1', { exact: true }).waitFor()
    assert.equal(await rows.count(), 1)
    assert.equal(filters.at(-1), code)
    const type = await match.locator('td').nth(3).innerText()
    if (code === 'hair') assert.match(type, /纯色 Solid/)
    else assert.equal(type.trim(), '—')
    await button(match, '编辑').press('Enter')
    const editor = page.locator('.portal-swatch-dialog:visible')
    await editor.getByText(`编辑色块 · ${name} #1`, { exact: true }).waitFor()
    assert.equal(await editor.getByRole('textbox', { name: '搜索图片素材' }).inputValue(), keyword)
    await checkWidth(page, `swatch ${name}`)
    await button(editor, '取消').press('Enter')
    await editor.waitFor({ state: 'hidden' })
  }
  await button(search, '重置').press('Enter')
  await rows.nth(2).waitFor()
  assert.deepEqual(filters, [null, 'hair', 'thread', 'micro_beads', null])
  await checkWidth(page, 'swatches')

  await page.route(url => url.pathname === '/api/portal/admin/v1/color-swatches', route =>
    route.fulfill({ json: { code: 200, message: 'ok', data: {
      items: [swatches[0]], unregistered_colors: ['thread:2'],
    } } }), { times: 1 })
  await button(search, '查询').press('Enter')
  await panel.getByText(/尚未登记色块：thread:2/).waitFor()
  await row(panel, '头发').getByText('#1', { exact: true }).waitFor()
  assert.equal(await rows.count(), 1)
}

async function checkBatchPreview(page) {
  const items = Array.from({ length: 11 }, (_, index) => ({
    ...thread, id: `33333333-3333-4333-8333-${String(index + 1).padStart(12, '0')}`,
    display_name: `Sample Cord ${index + 1} ${'Cotton '.repeat(20).trim()}`,
  }))
  await page.route(url => url.pathname === '/api/portal/admin/v1/catalog', route =>
    route.fulfill({ json: { code: 200, message: 'ok', data: { items, total: items.length } } }))
  let submitted
  await page.route(url => url.pathname === '/api/portal/admin/v1/catalog-families/assign', route => {
    submitted = route.request().postDataJSON()
    return route.fulfill({ json: { code: 200, message: 'ok', data: { assigned: items.length, affected_customers: 0 } } })
  })
  await page.goto(`${origin}/portal/catalog`)
  const catalog = page.locator('.portal-catalog')
  await row(catalog, 'Sample Cord 11').waitFor()
  await catalog.locator('thead .el-checkbox').click()
  await button(catalog, '归入产品族（11）').press('Enter')
  const dialog = page.locator('.portal-assign-dialog:visible')
  const list = dialog.getByRole('list', { name: '所选商品名称和色号' })
  await list.waitFor()
  assert.deepEqual(await list.locator('li').allTextContents(),
    items.slice(0, 10).map(item => `${item.display_name} · ${item.color_name}`))
  assert.equal(await list.evaluate(el => {
    el.scrollTop = el.scrollHeight
    return el.scrollTop > 0 && ['auto', 'scroll'].includes(getComputedStyle(el).overflowY)
  }), true)
  await dialog.getByRole('checkbox', { name: /移出产品族/ }).press('Space')
  await dialog.getByRole('textbox', { name: '操作原因' }).fill('Verify batch selection')
  await button(dialog, '确认').press('Enter')
  await dialog.waitFor({ state: 'hidden' })
  assert.deepEqual(submitted.item_ids, items.map(item => item.id))
}

async function checkMatrix(page) {
  await page.goto(`${origin}/portal/customers`)
  await button(page, '管理').click()
  await button(page, '管理商品授权').click()
  const dialog = page.locator('.portal-catalog-access:visible')
  const table = dialog.locator('.catalog-table-wrap')
  await row(table, 'Sample Cord').waitFor()
  const expand = button(dialog, '展开概览')
  if (await expand.isVisible()) await expand.press('Enter')
  const matrixRow = dialog.locator('.catalog-matrix tbody tr').filter({ hasText: 'Micro Beads' })
  const cell = matrixRow.locator('td[colspan="3"] button.matrix-cell')
  await cell.press('Enter')
  await row(table, 'Sample Cord').waitFor({ state: 'detached' })
  await row(table, 'Sample Ring').waitFor()
  assert.equal(await cell.getAttribute('aria-pressed'), 'true')
  assert.equal(await row(table, 'Sample Ring').getByText('—', { exact: true }).count(), 2)
  await checkWidth(page, 'access matrix')
  await cell.press('Space')
  await row(table, 'Sample Cord').waitFor()
  assert.equal(await cell.getAttribute('aria-pressed'), 'false')
}

const browser = await chromium.launch({ executablePath: process.env.PORTAL_CHROMIUM, headless: true })
try {
  for (const width of [1440, 390]) {
    const context = await browser.newContext({ viewport: { width, height: 960 }, reducedMotion: 'reduce', serviceWorkers: 'block' })
    try {
      const { writes, filters } = await mockApi(context)
      const page = await context.newPage()
      const errors = []
      page.on('pageerror', error => errors.push(error.message))
      await classify(page, writes)
      await checkSwatches(page, filters)
      await checkMatrix(page)
      await checkBatchPreview(page)
      assert.deepEqual(errors, [])
      console.log(JSON.stringify({ width, status: 'pass', simulatedAssignments: writes.length, filters }))
    } finally {
      await context.close()
    }
  }
} finally {
  await browser.close()
}
