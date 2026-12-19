import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const { chromium } = createRequire(import.meta.url)(process.env.PORTAL_PLAYWRIGHT_MODULE || 'playwright')
const origin = process.env.PORTAL_ADMIN_ORIGIN || process.env.PORTAL_PREVIEW_ORIGIN || 'http://127.0.0.1:3211'
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/)
const site = 'portal_site:admin', asset = 'asset:admin'
const admin = '/api/portal/admin/v1'
const family = { code: 'genius_weft_20g', display_name: 'Genius Weft 20g', status: 'enabled',
  option_axes: null, allowed_grades: ['standard', 'super'], unit_weight_grams: '20' }
const target = { family_code: family.code, family_name: family.display_name,
  family_public_id: '11111111-1111-4111-8111-111111111111', grade: 'super' }
const existing = '22222222-2222-4222-8222-222222222222'
const created = '33333333-3333-4333-8333-333333333333'
const unchanged = '44444444-4444-4444-8444-444444444444'
const conflict = { file_name: 'portal_video__genius_weft__super__60.mp4', reason: '缺少同名的 .jpg 封面。' }
const button = (root, name) => root.getByRole('button', { name, exact: true })
const row = (page, color) => page.locator('.portal-catalog tr.el-table__row').filter({ hasText: color })

function previewItem(action, key, public_id, expected_version) {
  return { ...target, action, public_id, expected_version, row_version: expected_version,
    color_key: key, color_code: '#' + key, shot_grade: 'super', borrowed: false,
    file_name: `portal_video__genius_weft__super__${key}.mp4`,
    video_asset_id: '10' + key, video_reference: `10${key}:${'v'.repeat(43)}`,
    cover_asset_id: '20' + key, cover_reference: `20${key}:${'c'.repeat(43)}` }
}

async function mockApi(context, permissions) {
  const calls = { lists: [], previews: [], binds: [], deletes: [], videos: [] }
  const missing = { public_id: null, row_version: null, missing: true, status: null, shot_grade: null,
    borrowed: false, video_asset_id: null, cover_asset_id: null }
  const first = { ...target, ...missing, color_key: '18', color_code: '#18' }
  const second = { ...target, color_key: '22', color_code: '#22', missing: false, status: 'enabled',
    shot_grade: 'standard', borrowed: true, public_id: existing, row_version: 7, video_asset_id: '99', cover_asset_id: '98' }
  const third = { ...second, color_key: '27', color_code: '#27', public_id: unchanged, row_version: 3,
    shot_grade: 'super', borrowed: false, video_asset_id: '1027', cover_asset_id: '2027' }
  await context.addInitScript(() => {
    localStorage.setItem('ark_access_token', 'synthetic-test-only')
    sessionStorage.setItem('leshine_welcome_shown_session', '1')
    const revoke = URL.revokeObjectURL.bind(URL)
    window.revokedVideos = []
    URL.revokeObjectURL = url => { window.revokedVideos.push(url); revoke(url) }
  })
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith('/api/')) return route.continue()
    if (url.pathname === '/api/auth/me') return route.fulfill({ json: { id: 5, name: 'Synthetic Admin', roles: [], permissions } })
    if (url.pathname === '/api/auth/refresh') return route.fulfill({ json: { access_token: 'synthetic-test-only' } })
    const path = url.pathname.replace(admin, '')
    let data = {}
    if (path === '/catalog-families') data = { items: [family] }
    else if (path === '/catalog') data = { items: [], total: 0 }
    else if (path === '/color-videos' && request.method() === 'GET') {
      const params = Object.fromEntries(url.searchParams)
      calls.lists.push(params)
      data = { items: [first, second, third].filter(item => params.missing_only !== 'true' || item.missing) }
    } else if (path === '/color-videos/batch-preview' && request.method() === 'POST') {
      calls.previews.push(request.postDataJSON())
      data = { items: [previewItem('create', '18', null, null), previewItem('update', '22', existing, second.row_version),
        previewItem('unchanged', '27', unchanged, 3)], conflicts: calls.previews.length === 1 ? [conflict] : [] }
    } else if (path === '/color-videos/batch-bind' && request.method() === 'POST') {
      calls.binds.push(request.postDataJSON())
      if (calls.binds.length === 1) {
        second.row_version++
        return route.fulfill({ status: 409, json: { code: 409, message: '绑定版本已变更。' } })
      }
      Object.assign(first, { public_id: created, row_version: 1, missing: false, status: 'enabled',
        shot_grade: 'super', video_asset_id: '1018', cover_asset_id: '2018' })
      Object.assign(second, { row_version: 9, shot_grade: 'super', borrowed: false, video_asset_id: '1022', cover_asset_id: '2022' })
      data = { items: [{ action: 'create', public_id: created, row_version: 1 },
        { action: 'update', public_id: existing, row_version: 9 }] }
    } else if (path === '/color-videos/' + existing && request.method() === 'DELETE') {
      calls.deletes.push({ version: request.headers()['if-match'], body: request.postDataJSON() })
      if (calls.deletes.length === 1) {
        second.row_version++
        return route.fulfill({ status: 409, json: { code: 409, message: '版本冲突。' } })
      }
      Object.assign(second, missing)
      data = { public_id: existing }
    } else if (['/video-assets/99/preview', '/video-assets/1018/preview'].includes(path) && request.method() === 'GET') {
      calls.videos.push([path, request.headers().authorization])
      return route.fulfill({ contentType: 'video/mp4', body: Buffer.from('synthetic-video') })
    }
    return route.fulfill({ json: { code: 200, message: 'ok', data } })
  })
  return calls
}

async function checkWidth(page, stage) {
  const overflow = await page.evaluate(() => [
    document.documentElement, ...document.querySelectorAll(
      '.main-content, .portal-catalog .portal-panel, .portal-catalog .toolbar, .portal-catalog .action-bar, .el-dialog, .el-dialog__body',
    ),
  ].filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
    .map(el => [el.className, el.clientWidth, el.scrollWidth]))
  assert.deepEqual(overflow, [], `${stage} horizontal overflow: ${JSON.stringify(overflow)}`)
}

async function checkList(page, calls) {
  const search = page.getByRole('search', { name: '商品视频筛选' })
  const bound = row(page, '#22')
  assert.match(await bound.innerText(), /借用/)
  for (const [index, name] of [family.display_name, 'Super Double Drawn'].entries()) {
    await search.locator('.el-select').nth(index).click()
    await page.getByRole('option', { name, exact: true }).click()
  }
  await search.getByText('只看缺视频', { exact: true }).click()
  await button(search, '查询').press('Enter')
  await bound.waitFor({ state: 'detached' })
  await row(page, '#18').waitFor()
  assert.deepEqual(calls.lists.at(-1), { family_code: family.code, grade: 'super', missing_only: 'true' })
  await button(search, '重置').press('Enter')
  await bound.waitFor()
  assert.deepEqual(calls.lists.at(-1), {})
  await checkWidth(page, 'list')
  await button(bound, '看视频').press('Enter')
  await checkPlayer(page)
  assert.deepEqual(calls.videos, [['/video-assets/99/preview', 'Bearer synthetic-test-only']])
}

async function checkPlayer(page) {
  const player = page.locator('.portal-video-player:visible')
  const video = player.locator('video[src^="blob:"]')
  await video.waitFor()
  const src = await video.getAttribute('src')
  await checkWidth(page, 'player')
  await button(player.locator('.el-dialog__footer'), '关闭').press('Enter')
  await player.waitFor({ state: 'hidden' })
  await page.waitForFunction(url => window.revokedVideos.includes(url), src)
}

async function checkBatch(page, calls) {
  await button(page, '按文件名批量绑定').press('Enter')
  const dialog = page.locator('.portal-video-batch:visible')
  const preview = button(dialog, '预览'), confirm = button(dialog, '确认绑定')
  const reason = dialog.getByRole('textbox', { name: '操作原因' })
  await dialog.getByRole('textbox', { name: '产品代码' }).fill('genius_weft')
  await preview.press('Enter')
  for (const [label, key] of [['新建', '18'], ['更新', '22'], ['不变', '27'], ['对不上', '60']]) {
    const group = dialog.locator('section').filter({ hasText: label + '（1）' })
    await group.getByText(`portal_video__genius_weft__super__${key}.mp4`).waitFor()
    if (label === '对不上') await group.getByText(conflict.reason).waitFor()
    if (label === '不变') assert.equal(await group.getByRole('checkbox').count(), 0)
  }
  await dialog.getByText('已选 2 条').waitFor()
  await button(dialog.locator('section').filter({ hasText: '新建（1）' }), '看视频').press('Enter')
  await checkPlayer(page)
  assert.deepEqual(calls.videos.at(-1), ['/video-assets/1018/preview', 'Bearer synthetic-test-only'])
  await reason.fill('核对素材')
  assert.ok(await confirm.isDisabled())
  assert.equal(calls.binds.length, 0)
  await checkWidth(page, 'conflicts')
  await reason.fill('')
  await preview.press('Enter')
  await dialog.getByText(conflict.reason).waitFor({ state: 'hidden' })
  await dialog.getByText('新建（1）').waitFor()
  assert.ok(await confirm.isDisabled())
  await reason.fill('核对素材')
  const selections = dialog.getByRole('checkbox')
  assert.equal(await selections.count(), 2)
  for (const box of await selections.all()) await box.press('Space')
  await dialog.getByText('已选 0 条').waitFor()
  assert.ok(await confirm.isDisabled())
  for (const box of await selections.all()) await box.press('Space')
  await dialog.getByText('已选 2 条').waitFor()
  await confirm.click()
  await dialog.getByText(/重新预览/).waitFor()
  assert.ok(await confirm.isDisabled())
  assert.equal(calls.binds.length, 1)
  assert.equal(calls.binds[0].items[1].expected_version, 7)
  await preview.press('Enter')
  await dialog.getByText('更新（1）').waitFor()
  await reason.fill('核对最新素材')
  await confirm.click()
  await page.getByText('已新建 1 条，更新 1 条', { exact: true }).waitFor()
  await dialog.waitFor({ state: 'hidden' })
  await button(row(page, '#18'), '看视频').waitFor()
  assert.deepEqual(calls.previews, Array(3).fill({ product_code: 'genius_weft' }))
  assert.equal(calls.binds.length, 2)
  assert.equal(calls.binds[1].reason, '核对最新素材')
  assert.deepEqual(calls.binds[1].items.map(item => [item.public_id, item.expected_version, item.video_asset_id]),
    [[null, null, '1018'], [existing, 8, '1022']])
}

async function checkUnbind(page, calls) {
  const unbind = button(row(page, '#22'), '解绑')
  await unbind.press('Enter')
  const dialog = page.locator('.portal-video-unbind:visible')
  const confirm = button(dialog, '确认解绑')
  await confirm.waitFor()
  assert.ok(await confirm.isDisabled())
  assert.equal(calls.deletes.length, 0)
  await dialog.getByRole('textbox', { name: '解绑原因' }).fill('素材需重拍')
  await checkWidth(page, 'unbind')
  const refresh = page.waitForResponse(res => new URL(res.url()).pathname === admin + '/color-videos')
  await confirm.click()
  await page.getByText(/正在刷新列表，请核对后再解绑/).waitFor()
  await refresh
  await dialog.waitFor({ state: 'hidden' })
  await unbind.click()
  await dialog.getByRole('textbox', { name: '解绑原因' }).fill('复核后重拍')
  await confirm.click()
  await page.getByText('已解绑商品视频', { exact: true }).waitFor()
  await dialog.waitFor({ state: 'hidden' })
  await unbind.waitFor({ state: 'detached' })
  await row(page, '#22').waitFor()
  assert.deepEqual(calls.deletes, [{ version: '"9"', body: { reason: '素材需重拍' } },
    { version: '"10"', body: { reason: '复核后重拍' } }])
}

async function exercise(page, permissions, calls) {
  await page.goto(origin + '/portal/catalog')
  if (permissions.includes(site)) {
    await page.getByRole('tab', { name: '商品视频', exact: true }).click()
    await row(page, '#22').waitFor()
    assert.equal(new URL(page.url()).pathname, '/portal/catalog')
    assert.match(await page.title(), /商品目录/)
  } else {
    await page.waitForURL(origin + '/dashboard')
    assert.deepEqual(calls.lists, [])
  }
  if (permissions.length === 1) {
    for (const name of ['按文件名批量绑定', '预览', '确认绑定', '解绑', '确认解绑', '看视频']) {
      assert.equal(await button(page, name).count(), 0, `${permissions} must not see ${name}`)
    }
    assert.deepEqual([calls.previews, calls.binds, calls.deletes, calls.videos], [[], [], [], []])
    return
  }
  await checkList(page, calls)
  await checkBatch(page, calls)
  await checkUnbind(page, calls)
}

const browser = await chromium.launch({ executablePath: process.env.PORTAL_CHROMIUM, headless: true })
try {
  for (const width of [1440, 390]) {
    for (const permissions of [[site], [asset], [site, asset]]) {
      const context = await browser.newContext({ viewport: { width, height: 960 }, reducedMotion: 'reduce', serviceWorkers: 'block' })
      try {
        const calls = await mockApi(context, permissions)
        const page = await context.newPage()
        const errors = []
        page.on('pageerror', error => errors.push(error.message))
        await exercise(page, permissions, calls)
        assert.deepEqual(errors, [])
        console.log(JSON.stringify({ width, permissions, status: 'pass' }))
      } finally {
        await context.close()
      }
    }
  }
} finally {
  await browser.close()
}
