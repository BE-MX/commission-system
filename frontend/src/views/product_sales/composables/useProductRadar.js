/**
 * 产品风向标 2.0 驾驶舱状态：
 * - 双视角切换（选品风向 / 趋势与备货），按权限智能选择默认视角
 * - 大类范围（全部 / B1 / B3 / 50%幅度）× 窗口（30/60/90/180 天）× 维度（SKU/颜色/尺寸/规格）
 * - 顶部「看全盘对照 ↔ 仅看我的」一键切换；URL query 同步可分享
 * - 详情下钻抽屉（支持 12 月走势 + 维度下钻 + 上一项/下一项）+ 完整排行抽屉
 */
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { explainRadarGrade, getRadarCockpit, getRadarItem, getRadarScopes } from '@/api/productSales'
import { PRODUCT_RADAR_SELECTION_PERMISSION, PRODUCT_RADAR_TREND_PERMISSION } from '@/config/navigation'
import { useAuthStore } from '@/stores/auth'
import { parseApiDateTime } from '@/utils/datetime'
import { errorMessage as toErrorMessage } from '@/utils/errors'
import { useRadarDrilldown } from './useRadarDrilldown'

export const WINDOW_OPTIONS = [30, 60, 90, 180].map(value => ({ value, label: `近 ${value} 天` }))
export const GRADE_OPTIONS = [
  { value: 'ALL', label: '全部大类' },
  { value: 'B1', label: 'B1' },
  { value: 'B3', label: 'B3' },
  { value: '50', label: '50%幅度' },
]
const ROLE_VIEW_OPTIONS = [
  { value: 'sales', label: '选品风向', permission: PRODUCT_RADAR_SELECTION_PERMISSION },
  { value: 'supervisor', label: '趋势与备货', permission: PRODUCT_RADAR_TREND_PERMISSION },
]
export const DIMENSIONS = [
  { value: 'spec', label: '规格' },
  { value: 'color', label: '颜色' },
  { value: 'size', label: '尺寸' },
]
export const VIEW_OPTIONS = [
  { value: 'sku', label: '全部 SKU', dims: ['spec', 'color', 'size'] },
  { value: 'color', label: '颜色', dims: ['color'] },
  { value: 'size', label: '尺寸', dims: ['size'] },
  { value: 'spec', label: '规格', dims: ['spec'] },
]
export const QUICK_FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'up', label: '上涨' },
  { value: 'down', label: '下跌' },
  { value: 'new', label: '新上榜' },
  { value: 'opportunity', label: '我未卖过' },
]

const VALID_GRADES = new Set(GRADE_OPTIONS.map(g => g.value))
const VALID_WINDOWS = new Set(WINDOW_OPTIONS.map(w => w.value))
const VALID_VIEWS = new Set(VIEW_OPTIONS.map(v => v.value))

export function isNewAppearance(row) {
  return row && Number(row.kg) > 0 && Number(row.prev_kg || 0) <= 0
}

function readInitialFilters(query, roleView) {
  const grade = VALID_GRADES.has(String(query?.grade || '')) ? String(query.grade) : 'ALL'
  const rawWindow = Number(query?.window)
  const window = VALID_WINDOWS.has(rawWindow) ? rawWindow : 90
  const view = VALID_VIEWS.has(String(query?.view || '')) ? String(query.view) : 'sku'
  const onlyMine = String(query?.mine || '') === '1'
  return { grade, window, view, roleView, onlyMine }
}

export function useProductRadar() {
  const route = useRoute()
  const router = useRouter()
  const auth = useAuthStore()
  const roleViews = computed(() => ROLE_VIEW_OPTIONS.filter(option => auth.hasPermission(option.permission)))
  function permittedRoleView(mode) {
    if (roleViews.value.some(option => option.value === mode)) return mode
    const prefersTrend = auth.hasPermission('stock:read') || auth.hasPermission('product_sales:read_all')
    if (prefersTrend && roleViews.value.some(option => option.value === 'supervisor')) return 'supervisor'
    return roleViews.value[0]?.value || ''
  }

  const initial = readInitialFilters(route?.query, permittedRoleView(route?.query?.mode))
  const filters = reactive({
    roleView: initial.roleView,
    grade: initial.grade,
    window: initial.window,
    view: initial.view,
    onlyMine: initial.onlyMine,
    // 统一单选份额值：''=我 / 'team:<name>' / 'user:<id>'
    scopeKey: '',
  })

  const radar = ref(null)
  const loading = ref(false)
  const loadingKind = ref('scope') // 'scope' | 'view'
  const error = ref('')
  const scopes = ref({ teams: [], users: [] })
  const rankingVisible = ref(false)
  const table = reactive({
    keyword: '',
    quickFilter: 'all',
    page: 1,
    pageSize: 20,
    sortProp: 'kg',
    sortOrder: 'descending',
  })
  let latest = 0

  const scopeLoading = computed(() => loading.value && loadingKind.value === 'scope')
  const viewLoading = computed(() => loading.value && loadingKind.value === 'view')
  const dims = computed(() => VIEW_OPTIONS.find(v => v.value === filters.view)?.dims || ['spec', 'color', 'size'])

  const scopeParams = () => {
    const key = String(filters.scopeKey || '')
    if (key.startsWith('user:')) return { user_id: key.slice(5) }
    if (key.startsWith('team:')) return { team: key.slice(5) }
    return {}
  }

  function syncUrl() {
    if (!router || !route || route.path !== '/customer-hub/product-radar' || !filters.roleView) return
    const next = {
      mode: filters.roleView,
      grade: filters.grade,
      window: String(filters.window),
      view: filters.view,
      ...(filters.onlyMine ? { mine: '1' } : {}),
    }
    const cur = route.query || {}
    const same = cur.mode === next.mode && cur.grade === next.grade
      && cur.window === next.window && cur.view === next.view
      && (cur.mine || undefined) === next.mine
    if (!same) router.replace({ query: next }).catch(() => {})
  }

  async function load(kind = 'scope') {
    if (!filters.roleView) {
      error.value = '当前账号无权查看产品风向标'
      return
    }
    syncUrl()
    const requestId = ++latest
    loadingKind.value = kind
    loading.value = true
    error.value = ''
    try {
      const data = await getRadarCockpit({
        grade: filters.grade,
        window: filters.window,
        dim: filters.view,
        only_mine: filters.onlyMine,
        ...scopeParams(),
      }, { suppressToast: true })
      if (requestId === latest) {
        const switched = !radar.value || radar.value.grade !== data.grade || radar.value.window.days !== data.window.days
        radar.value = data
        table.page = 1
        if (table.sortProp?.startsWith('dim:') && !data.dims.includes(table.sortProp.slice(4))) {
          table.sortProp = 'kg'
          table.sortOrder = 'descending'
        }
        if ((data.summary?.my_kg === null || data.only_mine) && table.quickFilter === 'opportunity') {
          table.quickFilter = 'all'
        }
        if (switched && !insight.loading) {
          Object.assign(insight, { data: data.insight || null, error: '' })
        }
      }
    } catch (failure) {
      if (requestId === latest) error.value = toErrorMessage(failure)
    } finally {
      if (requestId === latest) loading.value = false
    }
  }

  async function loadScopes() {
    try {
      scopes.value = await getRadarScopes({ window: filters.window }, { suppressToast: true })
      if (filters.scopeKey) {
        const validTeam = filters.scopeKey.startsWith('team:') && scopes.value.teams.includes(filters.scopeKey.slice(5))
        const validUser = filters.scopeKey.startsWith('user:') && scopes.value.users.some(u => String(u.user_id) === filters.scopeKey.slice(5))
        if (!validTeam && !validUser) {
          filters.scopeKey = ''
          load('scope')
        }
      }
    } catch { scopes.value = { teams: [], users: [] } }
  }

  const comparable = computed(() => !!radar.value?.credibility?.comparable)
  const rankingRows = computed(() => radar.value?.selection?.rows || [])

  const quickFilterCounts = computed(() => {
    const all = rankingRows.value
    let up = 0; let down = 0; let fresh = 0; let opportunity = 0
    for (const row of all) {
      if (row.delta_kg > 0) up += 1
      else if (row.delta_kg < 0) down += 1
      if (row.rank && !row.prev_rank) fresh += 1
      if (row.kg > 0 && row.my_kg === 0) opportunity += 1
    }
    return { all: all.length, up, down, new: fresh, opportunity }
  })

  const filteredRows = computed(() => {
    const keyword = table.keyword.trim().toLowerCase()
    const qf = table.quickFilter
    const rows = rankingRows.value.filter(row => {
      if (keyword && !row.key.toLowerCase().includes(keyword)) return false
      if (qf === 'up') return row.delta_kg > 0
      if (qf === 'down') return row.delta_kg < 0
      if (qf === 'new') return Boolean(row.rank && !row.prev_rank)
      if (qf === 'opportunity') return row.kg > 0 && row.my_kg === 0
      return true
    })
    const { sortProp, sortOrder } = table
    if (!sortProp || !sortOrder) return rows
    const sign = sortOrder === 'ascending' ? 1 : -1
    if (sortProp.startsWith('dim:')) {
      const dim = sortProp.slice(4)
      return [...rows].sort((a, b) => {
        const left = a.values?.[dim] ?? ''
        const right = b.values?.[dim] ?? ''
        if (!left && !right) return 0
        if (!left) return 1
        if (!right) return -1
        return String(left).localeCompare(String(right), 'zh-CN', { numeric: true }) * sign
      })
    }
    const value = row => (row[sortProp] === null || row[sortProp] === undefined ? null : row[sortProp])
    return [...rows].sort((a, b) => {
      const left = value(a)
      const right = value(b)
      if (left === right) return 0
      if (left === null) return 1
      if (right === null) return -1
      return (left - right) * sign
    })
  })

  const pagedRows = computed(() => filteredRows.value.slice((table.page - 1) * table.pageSize, table.page * table.pageSize))

  function onSort({ prop, order }) {
    if (!order) {
      Object.assign(table, { sortProp: 'kg', sortOrder: 'descending', page: 1 })
      return
    }
    Object.assign(table, { sortProp: prop, sortOrder: order, page: 1 })
  }

  function resetTableFilters() {
    table.keyword = ''
    table.quickFilter = 'all'
    table.page = 1
  }

  function openRanking(quickFilter = 'all') {
    table.quickFilter = quickFilter
    table.page = 1
    rankingVisible.value = true
  }

  // 详情抽屉：支持下钻栈与列表上一项/下一项切换
  const detail = reactive({
    visible: false,
    loading: false,
    error: '',
    data: null,
    values: null,
    grade: 'ALL',
    history: [],
    navList: [],
    navIndex: -1,
  })
  let detailSeq = 0

  async function fetchDetail(values, { preserveData = false, grade = null } = {}) {
    if (!radar.value) return
    const seq = ++detailSeq
    const targetGrade = grade || detail.grade || radar.value.grade
    Object.assign(detail, {
      visible: true,
      loading: true,
      error: '',
      values,
      grade: targetGrade,
      ...(preserveData ? {} : { data: null }),
    })
    try {
      const data = await getRadarItem({ grade: targetGrade, window: radar.value.window.days, ...values, ...scopeParams() }, { suppressToast: true })
      if (seq === detailSeq) detail.data = data
    } catch (failure) {
      if (seq === detailSeq) detail.error = toErrorMessage(failure)
    } finally {
      if (seq === detailSeq) detail.loading = false
    }
  }

  async function openItem(row, navList = null) {
    if (loading.value || !radar.value) return
    const seq = ++detailSeq
    const list = Array.isArray(navList) ? navList : filteredRows.value
    const idx = row.key ? list.findIndex(item => item.key === row.key) : -1
    const targetGrade = row.grade || radar.value.grade
    Object.assign(detail, {
      visible: true,
      loading: true,
      error: '',
      data: null,
      values: row.values,
      grade: targetGrade,
      history: [],
      navList: list,
      navIndex: idx,
    })
    try {
      const data = await getRadarItem({ grade: radar.value.grade, window: radar.value.window.days, ...row.values, ...scopeParams() }, { suppressToast: true })
      if (seq === detailSeq) detail.data = data
    } catch (failure) {
      if (seq === detailSeq) detail.error = toErrorMessage(failure)
    } finally {
      if (seq === detailSeq) detail.loading = false
    }
  }

  function drillDown(dim, name) {
    if (!detail.values || !radar.value) return
    detail.history = [...detail.history, detail.values]
    fetchDetail({ ...detail.values, [dim]: name }, { preserveData: true })
  }

  function drillBack() {
    if (!detail.history.length) return
    const prev = detail.history[detail.history.length - 1]
    detail.history = detail.history.slice(0, -1)
    fetchDetail(prev, { preserveData: true })
  }

  function stepDetail(delta) {
    if (detail.history.length || detail.navIndex < 0) return
    const nextIdx = detail.navIndex + delta
    if (nextIdx < 0 || nextIdx >= detail.navList.length) return
    detail.navIndex = nextIdx
    fetchDetail(detail.navList[nextIdx].values, { preserveData: true, grade: detail.navList[nextIdx].grade || radar.value?.grade })
  }

  function pivotToSpecFilter() {
    if (!detail.values || !radar.value?.selection) return
    const nonSpec = Object.entries(detail.values).filter(([k]) => k !== 'spec')
    filters.view = 'sku'
    table.keyword = nonSpec.map(([, v]) => v).join(' ')
    table.quickFilter = 'all'
    detail.visible = false
    rankingVisible.value = true
    load('view')
  }

  const insight = reactive({ loading: false, error: '', data: null, expanded: false })
  let insightSeq = 0

  const nowTick = ref(Date.now())
  const tickTimer = setInterval(() => { nowTick.value = Date.now() }, 15000)
  onBeforeUnmount(() => clearInterval(tickTimer))

  const cooldownRemainingSeconds = computed(() => {
    const until = parseApiDateTime(insight.data?.cooldown_until)
    if (!until) return 0
    return Math.max(0, Math.ceil((until.getTime() - nowTick.value) / 1000))
  })
  const inCooldown = computed(() => cooldownRemainingSeconds.value > 0)

  async function explain() {
    if (loading.value || !radar.value) return
    if (radar.value.grade === 'ALL') return
    if (insight.data && inCooldown.value) return
    const seq = ++insightSeq
    const target = { grade: radar.value.grade, window: radar.value.window.days }
    const refresh = !!insight.data
    Object.assign(insight, { loading: true, error: '', expanded: true })
    try {
      const data = await explainRadarGrade({ ...target, refresh })
      if (seq === insightSeq && target.grade === radar.value?.grade && target.window === radar.value?.window.days) {
        insight.data = data
        nowTick.value = Date.now()
      }
    } catch (failure) {
      if (seq === insightSeq) insight.error = toErrorMessage(failure, '分析失败，请稍后重试')
    } finally {
      if (seq === insightSeq) insight.loading = false
    }
  }

  const tabs = ref({ days: null, items: [] })
  const canReadAll = ref(false)
  watch(radar, value => {
    if (!value) return
    tabs.value = { days: value.window.days, items: value.tabs }
    canReadAll.value = !!value.share_scope?.can_read_all
  })

  const {
    segment, stockCell, openSegment, changeSegmentDim, openStockCell, resetDrilldowns,
  } = useRadarDrilldown({ radar, loading, scopeParams })

  function switchScope() {
    insightSeq += 1
    Object.assign(insight, { loading: false, error: '' })
    detail.visible = false
    resetDrilldowns()
  }

  function setRoleView(mode) {
    filters.roleView = permittedRoleView(mode)
    syncUrl()
  }

  watch(() => route.query.mode, mode => {
    if (route.path === '/customer-hub/product-radar') setRoleView(mode)
  })
  watch([
    ...ROLE_VIEW_OPTIONS.map(option => () => auth.hasPermission(option.permission)),
    () => auth.hasPermission('stock:read'),
    () => auth.hasPermission('product_sales:read_all'),
  ], () => {
    latest += 1
    detailSeq += 1
    loading.value = false
    radar.value = null
    tabs.value = { days: null, items: [] }
    canReadAll.value = false
    filters.scopeKey = ''
    scopes.value = { teams: [], users: [] }
    rankingVisible.value = false
    switchScope()
    resetDrilldowns({ clearData: true })
    insight.data = null
    detail.data = null
    setRoleView(filters.roleView)
    load().then(() => {
      if (radar.value?.share_scope?.can_read_all) loadScopes()
    })
  })

  return {
    filters, roleViews, dims, radar, tabs, canReadAll, loading, scopeLoading, viewLoading, error, scopes, comparable,
    rankingVisible, table, quickFilterCounts, filteredRows, pagedRows, onSort, resetTableFilters, openRanking,
    detail, segment, stockCell, insight, inCooldown, cooldownRemainingSeconds,
    load, loadScopes, openItem, drillDown, drillBack, stepDetail, pivotToSpecFilter,
    openSegment, changeSegmentDim, openStockCell, explain, switchScope, setRoleView,
  }
}
