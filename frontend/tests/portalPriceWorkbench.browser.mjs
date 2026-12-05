import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
import { withPortalConfiguration } from './portalCustomerFixture.mjs'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_ADMIN_ORIGIN || 'http://127.0.0.1:33742'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const output = process.env.PORTAL_QA_OUTPUT || '../tmp/price-workbench-screenshots'
await mkdir(output, { recursive: true })
const id = value => `${String(value).padStart(8, '0')}-1111-4111-8111-111111111111`
const customerId = id(1)
const requestToken = 'a'.repeat(64)
const permissionsBase = ['portal_access:read', 'portal_access:admin']
const row = (n, name, changed = {}) => ({
  id: id(n), model_name: name, family_code: 'ktip', family_name: 'K Tip', family_status: 'enabled',
  color_name: '#1B', color_type: '单色', length: '20', weight: '1g', sale_unit: 'piece', grade: 'standard',
  status: 'published', standard_price: '12.0000', quote_amount: '12.0000', quote_source: 'standard',
  default_amount: '12.0000', default_source: 'standard', unit_price: null, basis_hash: 'b'.repeat(64), ...changed,
})
const initialRows = () => [
  row(2, 'Standard Double Drawn Genius Weft Extra Long Name', { unit_price: '12.6000', quote_amount: '12.6000', quote_source: 'specific' }),
  row(3, 'K Tip 1g Pearl', { grade: 'super' }),
  row(4, 'K Tip Missing Standard', { standard_price: null, quote_amount: null, quote_source: 'unavailable',
    default_amount: null, quote_reason: 'standard', override_unavailable: 'standard' }),
  row(5, 'K Tip Withdrawn', { status: 'disabled', unit_price: '12.6000', quote_amount: '12.6000', quote_source: 'specific',
    percentage_drift: true, recalculated_price: '13.2000' }),
  row(6, 'K Tip Tracked', { unit_price: '12.6000', quote_amount: '12.6000', quote_source: 'specific',
    percentage_drift: true, recalculated_price: '13.2000', percentage: { mode: 'standard', percent: '10.0000', applied_standard: '11.4545' } }),
]
const added = row(7, 'K Tip Newly Granted')
const restored = row(8, 'K Tip Reactivated', { quote_amount: '13.0000', unit_price: '13.0000', quote_source: 'specific' })

async function setup(browser, width, colorScheme) {
  const context = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 900 }, colorScheme, reducedMotion: 'reduce' })
  const page = await context.newPage(), errors = [], writes = []
  const state = { rows: initialRows(), version: 1, permissions: [...permissionsBase], lose: false, hiddenRule: false, readCount: 0 }
  await context.addInitScript(() => {
    localStorage.setItem('ark_access_token', 'synthetic-test-only')
    sessionStorage.setItem('leshine_welcome_shown_session', '1')
  })
  await context.route('https://**', route => route.abort())
  page.on('pageerror', error => errors.push(error.message))
  const profile = () => {
    const live = state.rows.filter(item => item.status === 'published')
    const specific = live.filter(item => item.unit_price != null).length
    const missing = live.filter(item => item.unit_price == null && item.standard_price != null).length
    return withPortalConfiguration({
      id: customerId, status: 'enabled', company_display_name: 'Synthetic Studio', canonical_customer_id: '25',
      sales_user_id: '5', row_version: state.version, catalog_version: state.version, mapping_version: 0,
      capabilities: { can_view_price: true, can_order: true }, catalog_item_ids: state.rows.map(item => item.id), accounts: { items: [], total: 0 },
      price_summary: { method: 'specific', specific_count: specific, missing_specific_count: missing, without_standard_count: 1 },
    })
  }
  await context.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname
    const ok = data => route.fulfill({ json: { code: 200, message: 'ok', data } })
    if (path === '/api/auth/me') return route.fulfill({ json: { id: 5, name: 'Synthetic Sales', roles: [], permissions: state.permissions } })
    if (path === '/api/auth/refresh') return route.fulfill({ json: { access_token: 'synthetic-test-only' } })
    if (path.endsWith('/catalog/workspace')) return ok({ ...profile(), can_manage: true, families: [], can_view_price: true,
      items: state.rows.map(item => ({ ...item, granted: true, has_standard_price: Boolean(item.standard_price) }))
        .concat([{ ...added, granted: false, has_standard_price: true }, { ...restored, granted: false, has_retained_price: true, has_standard_price: true }]) })
    if (path.endsWith(`/${customerId}/catalog`) && request.method() === 'PATCH') {
      state.rows = [...state.rows, added, restored]
      state.version++
      return ok({ ...profile(), price_setup_ids: [added.id, restored.id], restored_price_count: 1 })
    }
    if (path.endsWith('/prices')) {
      if (request.method() === 'PUT') {
        const body = request.postDataJSON()
        if (state.rejectSave) return route.fulfill({ status: 422, json: { code: 422, message: '请核对确认。', data: { error_code: 'PRICE_RISK_CONFIRMATION_REQUIRED' } } })
        writes.push({ body, version: request.headers()['if-match'] })
        state.version++
        state.rows = state.rows.map(item => {
          const change = body.items.find(line => line.item_id === item.id)
          if (!change) return item
          return { ...item, unit_price: change.unit_price, quote_amount: item.override_unavailable ? null : change.unit_price ?? item.default_amount,
            percentage_drift: false, recalculated_price: null }
        })
        if (state.lose) { state.lose = false; return route.abort('failed') }
        return ok({ id: customerId, row_version: state.version, changed_count: body.items.length, expired_quotes: 1 })
      }
      state.readCount++
      return ok({ ...profile(), can_manage: state.permissions.includes('portal_access:admin'), can_view_price: true,
        rule_unavailable: state.hiddenRule, family_count: 3,
        items: state.hiddenRule ? state.rows.map(item => ({ ...item, quote_amount: null, default_amount: null,
          quote_source: 'unavailable', quote_reason: 'rule', override_unavailable: 'rule' })) : state.rows,
        open_requests: [{ number: 'REQ-1187', status: 'awaiting_customer', item_ids: [id(3)], confirmation: requestToken }],
      })
    }
    if (path.endsWith(`/customers/${customerId}`)) {
      if (state.detailGate) await state.detailGate
      return ok(profile())
    }
    if (path.endsWith('/portal/admin/v1/customers')) return ok({ items: [profile()], total: 1 })
    return ok({})
  })
  const dialog = page.locator('.portal-price-workbench:visible')
  const confirm = page.locator('.price-confirm:visible')
  const button = (name, target = dialog) => target.getByRole('button', { name, exact: true })
  const manage = () => page.getByRole('button', { name: '管理', exact: true }).click()
  const fromDetail = async (label = '管理商品价格') => {
    await manage()
    await button(label, page).click()
    await dialog.getByText('价格概览', { exact: true }).waitFor()
  }
  await page.goto(`${origin}/portal/customers`)
  const close = async () => { await button('关闭').click(); await dialog.waitFor({ state: 'hidden' }) }
  return { page, dialog, confirm, button, fromDetail, manage, close, writes, state, errors, context }
}

const browser = await chromium.launch({ headless: true, executablePath: process.env.PORTAL_CHROMIUM })
try {
  let light
  for (const [width, theme] of [[1440, 'light'], [390, 'light'], [1440, 'dark'], [390, 'dark']]) {
    const scene = await setup(browser, width, theme)
    const { page, dialog, button, state, fromDetail } = scene
    try {
      await fromDetail()
      assert.equal(new URL(page.url()).pathname, '/portal/customers')
      assert.equal(await page.title(), '客户访问与账号 - 莱莎方舟')
      const table = dialog.locator('.price-table-scroll')
      const price = dialog.getByRole('columnheader').filter({ hasText: '客户单价 USD' })
      const bounds = await price.boundingBox(), clip = await table.boundingBox()
      const priceInput = dialog.getByRole('textbox', { name: /Extra Long Name .*客户单价/ })
      const inputBounds = await priceInput.boundingBox()
      assert(bounds.x >= 0 && bounds.x + bounds.width <= Math.min(width, clip.x + clip.width), JSON.stringify({ bounds, clip }))
      const bodyClip = await dialog.locator('.el-dialog__body').boundingBox()
      assert(inputBounds.y + inputBounds.height <= bodyClip.y + bodyClip.height, JSON.stringify({ inputBounds, bodyClip }))
      assert.equal(await table.evaluate(el => el.scrollLeft), 0)
      const bg = await dialog.evaluate(el => getComputedStyle(el).getPropertyValue('--card-bg').trim())
      if (theme === 'light') light = bg
      else assert.notEqual(bg, light)
      assert.equal(await priceInput.inputValue(), '12.60')
      const emptyPrice = dialog.getByRole('textbox', { name: /Pearl .*客户单价/ })
      assert.equal(await emptyPrice.inputValue(), '')
      assert.equal(await emptyPrice.getAttribute('placeholder'), '标准 12.00')
      await dialog.getByText('1 个商品已偏离设定比例', { exact: true }).waitFor()
      const missingRow = dialog.locator('.price-table tbody tr').filter({ hasText: 'K Tip Missing Standard' })
      assert.equal(await missingRow.getByRole('cell', { name: '无法报价', exact: true }).count(), 1)
      await page.screenshot({ path: `${output}/workspace-${width}-${theme}.png`, animations: 'disabled' })
      if (width === 390) {
        await dialog.getByRole('checkbox', { name: /选择 Standard Double/ }).check()
        await dialog.getByRole('textbox', { name: '搜索型号或色号' }).fill('Missing')
        await button('只看这 1 个').click()
        assert.equal(await dialog.getByRole('textbox', { name: '搜索型号或色号' }).inputValue(), '')
        assert.equal(await dialog.locator('.price-table tbody tr').count(), 1)
        assert.equal(await dialog.locator('.price-table tbody input[type="checkbox"]:checked').count(), 0)
        await button('批量调价（1）').click()
        await dialog.getByRole('textbox', { name: '调价数值' }).fill('10')
        const apply = button('应用到 1 个商品')
        const applyBox = await apply.boundingBox()
        const batchClip = await dialog.locator('.el-dialog__body').boundingBox()
        assert(applyBox.y + applyBox.height <= batchClip.y + batchClip.height, JSON.stringify({ applyBox, batchClip }))
        await page.screenshot({ path: `${output}/batch-${width}-${theme}.png`, animations: 'disabled' })
        if (theme === 'dark') {
          const tag = dialog.locator('.el-tag').first()
          assert.equal(await tag.evaluate(el => getComputedStyle(el).backgroundColor), 'rgba(224, 169, 58, 0.13)')
        }
        await dialog.getByLabel('在售商品的设定比例').getByRole('button', { name: '查看', exact: true }).click()
        await dialog.getByRole('region', { name: '批量调价' }).waitFor({ state: 'hidden' })
        assert.equal(await dialog.locator('.price-table tbody tr').count(), 1)
        await dialog.getByText('K Tip Tracked', { exact: true }).waitFor()
      }
      assert.equal(state.readCount, 1)
      assert.deepEqual(scene.errors, [])
    } catch (error) {
      await page.screenshot({ path: `${output}/failure-${width}-${theme}.png` })
      console.error((await page.locator('body').innerText()).slice(-1800), scene.errors)
      throw error
    } finally { await scene.context.close() }
  }

  const scene = await setup(browser, 1440, 'light')
  const { page, dialog, confirm, button, fromDetail, manage, close, writes, state } = scene
  try {
    const list = button('去设价', page)
    await list.click()
    await dialog.getByText('未设专属价的在售商品', { exact: true }).waitFor()
    assert.equal(await dialog.locator('.price-table tbody tr').count(), 1)
    await close()
    await page.waitForFunction(() => document.activeElement?.dataset.priceEntry === 'list')
    await fromDetail()
    const price = dialog.getByRole('textbox', { name: /Pearl .*客户单价/ })
    await price.fill('100000000')
    await price.press('Tab')
    assert.equal(await price.getAttribute('aria-invalid'), 'true')
    await price.fill('９．５')
    await price.press('Tab')
    await button('保存价格（1）').click()
    await confirm.getByText(/REQ-1187.*提案待客户确认/).waitFor()
    await confirm.getByText(/涉及 1 个改价商品/).waitFor()
    await confirm.getByText(/1 个新单价低于标准价/).waitFor()
    await confirm.getByText(/1 个价格与已保存的价格相比变动超过 20%/).waitFor()
    assert.equal(await confirm.getByText(/旧价 12.00 → 新价 9.50 USD/).count(), 2)
    assert.equal(await confirm.locator('details').count(), 0)
    const save = button('确认保存 1 个价格', confirm)
    assert(await save.isDisabled())
    await confirm.getByRole('checkbox', { name: /我已核对/ }).check()
    await page.screenshot({ path: `${output}/confirmation-1440-light.png`, animations: 'disabled' })
    state.lose = true
    await save.click()
    const recover = button('读取当前价格并放弃草稿')
    await recover.waitFor()
    assert(await button('关闭').isDisabled())
    await page.keyboard.press('Escape')
    assert.equal(await dialog.count(), 1)
    await recover.click()
    await dialog.getByRole('textbox', { name: /Pearl .*客户单价/ }).waitFor()
    assert.equal(writes.length, 1)
    assert.equal(writes[0].version, '"1"')
    assert.deepEqual(writes[0].body, { reason: '', risk_confirmed: true, confirmed_requests: [requestToken],
      items: [{ item_id: id(3), basis_hash: 'b'.repeat(64), unit_price: '9.5000' }] })
    const recalc = dialog.getByRole('button', { name: '按原比例重算', exact: true }).first()
    await recalc.click()
    assert.equal(await dialog.getByLabel('在售商品的设定比例').count(), 0)
    await button('保存价格（1）').click()
    await button('确认保存 1 个价格', confirm).click()
    await dialog.waitFor({ state: 'hidden' })
    assert.equal(writes.at(-1).body.items[0].recalculate, true)
    assert.equal(writes.at(-1).body.items[0].unit_price, '13.2000')

    await button('管理商品授权', page).click()
    const grants = page.locator('.portal-catalog-access:visible')
    for (const name of ['K Tip Newly Granted', 'K Tip Reactivated']) {
      await grants.getByRole('row').filter({ hasText: name }).getByRole('button', { name: '授权', exact: true }).click()
    }
    await button('保存授权（2）', grants).click()
    const grantConfirm = page.locator('.portal-catalog-confirm:visible')
    await grantConfirm.getByRole('textbox', { name: '商品授权操作原因' }).fill('授权两件')
    await grantConfirm.getByRole('button', { name: '确认授权 2 个', exact: true }).click()
    await button('给这 2 个商品设价', page).click()
    await dialog.getByText('本次新授权、还没有专属价').waitFor()
    assert.equal(await dialog.locator('.price-table tbody tr').count(), 1)
    assert.equal(await dialog.getByText('K Tip Reactivated', { exact: true }).count(), 0)
    await close()

    await button('管理商品价格', page).click()
    const fresh = dialog.getByRole('textbox', { name: /Newly Granted .*客户单价/ })
    await fresh.fill('13')
    await fresh.press('Tab')
    await button('保存价格（1）').click()
    let releaseDetail
    state.detailGate = new Promise(resolve => { releaseDetail = resolve })
    await button('确认保存 1 个价格', confirm).click()
    await dialog.waitFor({ state: 'hidden' })
    assert.equal(await page.getByRole('button', { name: /给这 .* 个商品设价/ }).count(), 0)
    await button('客户地址', page).click()
    const delivery = page.locator('.portal-customer-settings:visible')
    const deliveryInput = delivery.getByRole('textbox', { name: '联系人', exact: true })
    await deliveryInput.focus()
    const refreshed = page.waitForResponse(response => new URL(response.url()).pathname.endsWith(`/customers/${customerId}`))
    releaseDetail()
    await refreshed
    await page.waitForFunction(() => Boolean(document.activeElement?.closest('.portal-customer-settings')))
    await delivery.getByRole('button', { name: '关闭', exact: true }).click()

    state.permissions = ['portal_access:read']
    state.hiddenRule = true
    await page.reload()
    assert.equal(await button('去设价', page).count(), 0)
    await fromDetail('查看商品价格')
    await dialog.getByRole('button', { name: /按客户规则/ }).waitFor()
    await dialog.getByText('客户规则（需核对）', { exact: true }).first().waitFor()
    assert.equal(await dialog.getByRole('textbox', { name: /客户单价/ }).count(), 0)
    assert.equal(await dialog.getByRole('button', { name: /保存价格/ }).count(), 0)
    assert.deepEqual(scene.errors, [])
  } catch (error) {
    await page.screenshot({ path: `${output}/failure-flow.png` })
    console.error((await page.locator('body').innerText()).slice(-2500), scene.errors)
    throw error
  } finally { await scene.context.close() }

  const precise = await setup(browser, 1440, 'light')
  try {
    const { state, dialog, button, confirm, fromDetail } = precise
    state.rows[4] = { ...state.rows[4], recalculated_price: '12.6000', unit_price_set_at: '2026-11-10T09:00:00' }
    await fromDetail()
    const superCell = dialog.getByRole('button', { name: /K Tip Super.*专属价/ })
    assert.equal((await superCell.innerText()).match(/按标准价/g)?.length, 1)
    const existing = dialog.locator('.price-table tbody tr').filter({ hasText: 'Extra Long Name' })
    await existing.getByRole('button', { name: '清除专属价', exact: true }).click()
    await dialog.getByText('1 个按标准价', { exact: true }).nth(1).waitFor()
    await button('撤销上一步').click()

    const search = dialog.getByRole('textbox', { name: '搜索型号或色号' })
    await search.fill('Tracked')
    const tracked = dialog.locator('.price-table tbody tr').filter({ hasText: 'K Tip Tracked' })
    const check = tracked.getByRole('checkbox')
    await check.check()
    await tracked.getByRole('button', { name: '按原比例重算', exact: true }).click()
    assert.equal(await search.inputValue(), 'Tracked')
    assert(await check.isChecked())
    await tracked.getByText('待同步比例').waitFor()
    await tracked.getByText('2026-11-10', { exact: true }).waitFor()
    assert.equal(await tracked.getByText('保存后记录', { exact: true }).count(), 0)
    await button('撤销上一步').click()
    await button('批量调价（1）').click()
    await dialog.getByRole('textbox', { name: '调价数值' }).fill('8')
    await button('应用到 1 个商品').click()
    await tracked.getByText('按标准价 +8%', { exact: true }).waitFor()
    const trackedPrice = tracked.getByRole('textbox', { name: /客户单价/ })
    await trackedPrice.fill('13')
    await trackedPrice.press('Tab')
    assert.equal(await tracked.getByText(/按标准价 \+/).count(), 0)
    await search.fill('Pearl')
    const quote = dialog.getByRole('textbox', { name: /Pearl .*客户单价/ })
    await quote.fill('11.996')
    await quote.press('Tab')
    const pearl = dialog.locator('.price-table tbody tr').filter({ hasText: 'Pearl' })
    await pearl.getByText('低于标准价', { exact: true }).waitFor()
    await pearl.getByText(/不足 0.1%/).waitFor()
    await button('保存价格（2）').click()
    await confirm.getByText('旧价 12.00 → 新价 11.996 USD', { exact: true }).waitFor()
    assert.deepEqual(precise.errors, [])
  } finally { await precise.context.close() }

  for (const theme of ['light', 'dark']) {
    const mobile = await setup(browser, 390, theme)
    try {
      const { state, dialog, button, confirm, page, fromDetail } = mobile
      state.rows = Array.from({ length: 55 }, (_, i) => row(100 + i, 'K Tip Bulk', { color_name: `#R${i + 1}` }))
      await fromDetail()
      await dialog.getByRole('button', { name: '下一页' }).click()
      const errorInput = dialog.getByRole('textbox', { name: /K Tip Bulk #R55 .*客户单价/ })
      await errorInput.fill('invalid')
      await errorInput.press('Tab')
      await dialog.getByRole('button', { name: '上一页' }).click()
      await button('保存价格（0）').click()
      await page.waitForFunction(() => document.activeElement?.getAttribute('aria-invalid') === 'true')
      assert.equal(await errorInput.inputValue(), 'invalid')
      await errorInput.fill('')
      await errorInput.press('Tab')
      await button('批量调价（55）').click()
      await dialog.getByRole('textbox', { name: '调价数值' }).fill('-50')
      await button('应用到 55 个商品').click()
      await button('保存价格（55）').click()
      assert.equal(await confirm.locator('details').count(), 0)
      assert.equal(await confirm.getByText('旧价 12.00 → 新价 6.00 USD', { exact: true }).count(), 55)
      assert.equal(await confirm.getByText('旧价 12.00 → 新价 6.00 USD（-50%）', { exact: true }).count(), 55)
      assert(await button('确认保存 55 个价格', confirm).isDisabled())
      await page.screenshot({ path: `${output}/confirmation-390-${theme}.png`, animations: 'disabled' })
      if (theme === 'dark') {
        state.rejectSave = true
        await confirm.getByRole('checkbox', { name: /我已核对/ }).check()
        await button('确认保存 55 个价格', confirm).click()
        const alert = confirm.getByRole('alert')
        await alert.waitFor()
        assert.equal(await alert.evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(63, 36, 37)')
      }
      assert.deepEqual(mobile.errors, [])
    } finally { await mobile.context.close() }
  }
  console.log('Portal price workbench passed desktop and 390px light/dark, three entry points, approval, retry, drift and read-only checks.')
} finally { await browser.close() }
