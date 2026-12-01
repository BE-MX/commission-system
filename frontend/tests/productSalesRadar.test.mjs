import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8').replace(/\r\n/g, '\n')

test('product radar and mapping pages are registered with their permissions', () => {
  const nav = read('../src/config/navigation.js')
  assert.match(nav, /PRODUCT_RADAR_SELECTION_PERMISSION = 'product_sales:read'/)
  assert.match(nav, /PRODUCT_RADAR_TREND_PERMISSION = 'product_sales_trend:read'/)
  assert.match(nav, /customerOperations: \{[\s\S]*?anyPermission: \[\s*\.\.\.PRODUCT_RADAR_PERMISSIONS/)
  const radarEntry = nav.split("path: '/customer-hub/product-radar'")[1].split("path:")[0]
  assert.equal(radarEntry.match(/anyPermission: PRODUCT_RADAR_PERMISSIONS/g)?.length, 2)
  assert.match(nav, /path: '\/stock\/product-name-mappings'[\s\S]*?permission: 'product_sales:admin'/)
})

test('radar tabs, deep links and exclusive content respect the available views', () => {
  const state = read('../src/views/product_sales/composables/useProductRadar.js')
  const page = read('../src/views/product_sales/ProductRadar.vue')
  assert.match(state, /ROLE_VIEW_OPTIONS\.filter\(option => auth\.hasPermission\(option\.permission\)\)/)
  assert.match(state, /permittedRoleView\(route\?\.query\?\.mode\)/)
  assert.match(state, /filters\.roleView = permittedRoleView\(mode\)/)
  assert.match(page, /:options="roleViews"/)
  assert.match(page, /filters\.roleView === 'sales' && radar\.selection/)
  assert.match(page, /filters\.roleView === 'supervisor' && radar\.macro/)
  assert.match(page, /<RadarRankingDrawer\s+v-if="radar\?\.selection"/)
})

test('radar list parameters use repeated keys accepted by FastAPI', () => {
  const api = read('../src/api/productSales.js')
  assert.match(api, /paramsSerializer: \{ indexes: null \}/)
  for (const endpoint of ['/radar', '/radar/cockpit', '/radar/segment', '/radar/stock-cell', '/radar/item', '/radar/scopes', '/radar/insight']) {
    assert.ok(api.includes(`'${endpoint}'`), endpoint)
  }
})

test('deep link keys match what the decision desk reads (including KeepAlive updates)', () => {
  const radar = read('../src/views/product_sales/ProductRadar.vue')
  const desk = read('../src/views/order_intelligence/composables/useOrderIntelligence.js')
  assert.match(radar, /path: '\/invoice\/order-intelligence', query: \{ tab: 'customers', \.\.\.\(color \? \{ colors: color \} : \{\}\), models: linkModels\.value/)
  assert.match(radar, /MAX_LINK_MODELS = 20/)
  assert.match(desk, /slice\(0, 20\)/)
  assert.match(desk, /export function applyRouteQuery/)
  for (const key of ['query.tab', 'query.models', 'query.colors']) assert.ok(desk.includes(key))
  // 深链预置的筛选不能写进「重置」基线
  assert.ok(desk.indexOf('const initialFilters = copy(filters)') < desk.indexOf('applyRouteQuery(useRoute()'))
  // KeepAlive 复用时再次从风向标跳入需同步 query 并重新分析
  assert.match(desk, /watch\(\(\) => route\.fullPath/)
  assert.match(desk, /deepLinkSignature\(route\.query\)/)
})

test('stale drawer and AI requests cannot overwrite the current view', () => {
  const state = read('../src/views/product_sales/composables/useProductRadar.js')
  assert.match(state, /const seq = \+\+detailSeq/)
  for (const guard of ['if (seq === detailSeq) detail.data', 'if (seq === detailSeq) detail.error']) assert.ok(state.includes(guard), guard)
  assert.match(state, /seq === insightSeq && target\.grade === radar\.value\?\.grade/)
  assert.match(state, /grade: radar\.value\.grade, window: radar\.value\.window\.days, \.\.\.row\.values/)
  assert.match(state, /if \(switched && !insight\.loading\)/)
  // 切换大类或窗口时旧内容保留（淡出），不整页清空；加载期间禁止点行和生成分析
  assert.match(state, /function switchScope\(\)[\s\S]*?\n  \}/)
  assert.doesNotMatch(state.match(/function switchScope\(\)[\s\S]*?\n  \}/)[0], /radar\.value = null/)
  assert.match(state, /async function openItem\(row[\s\S]*?if \(loading\.value \|\| !radar\.value\) return/)
  assert.match(state, /async function explain\(\) \{\n    if \(loading\.value \|\| !radar\.value\) return/)
  assert.match(state, /const refresh = !!insight\.data/)
})

test('grade options, windows, role views and dimension views match the backend contract', () => {
  const state = read('../src/views/product_sales/composables/useProductRadar.js')
  assert.match(state, /\[30, 60, 90, 180\]/)
  for (const grade of ["value: 'ALL'", "value: 'B1'", "value: 'B3'", "value: '50'"]) assert.ok(state.includes(grade), grade)
  for (const dim of ["'spec'", "'color'", "'size'"]) assert.ok(state.includes(dim), dim)
  for (const mode of ["value: 'sales'", "value: 'supervisor'"]) assert.ok(state.includes(mode), mode)
  const radar = read('../src/views/product_sales/ProductRadar.vue')
  assert.match(radar, /DOMPurify\.sanitize\(marked\.parse/)
})

test('customer link is hidden without decision desk permission', () => {
  const radar = read('../src/views/product_sales/ProductRadar.vue')
  assert.match(radar, /hasPermission\('order_intelligence:read'\)/)
})

test('Product Radar 2.0 cockpit, stock action cards, regional/channel and Apple motion contracts hold', () => {
  const radar = read('../src/views/product_sales/ProductRadar.vue')
  const state = read('../src/views/product_sales/composables/useProductRadar.js')
  const selection = read('../src/views/product_sales/components/RadarSelectionView.vue')
  const rc = read('../src/views/product_sales/components/RadarRegionalChannel.vue')
  const sup = read('../src/views/product_sales/components/RadarSupervisorView.vue')
  const drawer = read('../src/views/product_sales/components/RadarDetailDrawer.vue')
  const mappings = read('../src/views/product_sales/NameMappings.vue')
  const sharedDrawer = read('../src/components/DetailDrawer.vue')

  // 0 销量不误标新出现；内置「仅看我的」一键切换
  assert.match(state, /export function isNewAppearance\(row\)/)
  assert.match(state, /only_mine: filters\.onlyMine/)
  assert.match(radar, /toggleOnlyMine/)
  // 业务员选品四象限 + 轻量现货灯（不暴露具体库存数）
  for (const label of ['主力热销', '爆发新星', '我的机会款', '降温提醒', 'stock_light']) {
    assert.ok(selection.includes(label), label)
  }
  assert.doesNotMatch(selection, /enable_count/)
  // 国家地域偏好倍数 + 阿里/TM vs 自主开发对比，均支持点击下钻明细
  assert.match(rc, /国家与大区偏好/)
  assert.match(rc, /阿里\/TM vs 自主开发/)
  assert.match(rc, /lf\.lift/)
  assert.match(rc, /\$emit\('open-segment', 'region'/)
  assert.match(rc, /\$emit\('open-segment', 'country'/)
  assert.match(rc, /\$emit\('open-segment', 'channel'/)
  // 主管视角：通俗中文文案（热销集中程度 / 备货分层矩阵）+ 点击格子下钻明细
  for (const label of ['急需提前备货', '高周转优先备货', '滞销建议停备', '热销集中程度', '备货分层矩阵']) {
    assert.ok(sup.includes(label), label)
  }
  assert.match(sup, /\$emit\('open-stock-cell', cell\.code\)/)
  const segDrawer = read('../src/views/product_sales/components/RadarSegmentDrawer.vue')
  const cellDrawer = read('../src/views/product_sales/components/RadarStockCellDrawer.vue')
  assert.match(segDrawer, /偏好排行明细/)
  assert.match(cellDrawer, /STOCK_MATRIX_META/)
  // 抽屉保留 partial 未满月 + GPU scaleY transition + 下钻
  assert.match(drawer, /is-partial/)
  assert.match(drawer, /scaleY\(var\(--ratio, 0\)\)/)
  assert.match(sharedDrawer, /--ease-drawer/)
  // 映射页保护
  assert.match(mappings, /onBeforeRouteLeave/)
})
