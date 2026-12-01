/**
 * 权限矩阵编排 composable。
 *
 * 数据源: GET /api/auth/permissions/list (adminClient, 已过滤 legacy、已按 sort 排序)
 * 分类与命名源: ./permissionCatalog.js (12 个对齐侧栏的业务域 + 全部中文模块名)
 *
 * 用法:
 *   const matrix = usePermissionMatrix()                 // 可编辑 (角色权限抽屉)
 *   const matrix = usePermissionMatrix({ readonly: true }) // 只读 (用户有效权限预览)
 *   await matrix.loadPermissions()
 *   matrix.initSelection(role.permission_ids)
 */
import { computed, reactive, ref } from 'vue'
import { useAsyncResource } from '@/composables/useAsyncResource'
import { adminClient } from '@/api/clients'
import { ROLE_TEMPLATES } from '@/config/roleTemplates'
import {
  ACTION_LABELS,
  CODE_ACTION_LABELS,
  KIND_LABELS,
  MATRIX_COLUMNS,
  PAGE_PARENTS,
  PERMISSION_GROUPS,
  PREFIX_LABELS,
  formatPermissionSummary,
  isDataScopePerm,
  specialChipLabel,
} from './permissionCatalog'

export {
  ACTION_LABELS,
  CODE_ACTION_LABELS,
  KIND_LABELS,
  MATRIX_COLUMNS,
  PAGE_PARENTS,
  PERMISSION_GROUPS,
  PREFIX_LABELS,
  formatPermissionSummary,
  isDataScopePerm,
  specialChipLabel,
}

/** action → 标准列；数据范围权限或非标准 action → null (进专项列) */
function columnOf(perm) {
  if (isDataScopePerm(perm)) return null
  if (perm.action === 'read') return 'view'
  if (perm.action === 'write') return 'edit'
  if (perm.action === 'delete') return 'del'
  if (perm.action === 'admin' || perm.action === 'manage') return 'admin'
  return null
}

export function usePermissionMatrix({ readonly = false, defaultStatusFilter = 'all' } = {}) {
  const permissionsResource = useAsyncResource(async (_, { signal }) => {
    const res = await adminClient.get('/permissions/list', { signal, suppressToast: true })
    return (res.data || []).flatMap(group => group.permissions || [])
  }, { initialData: [] })

  const loading = permissionsResource.loading
  const allPerms = permissionsResource.data // 扁平权限列表 [{id, code, label, action, kind, sort}]
  const selectedIds = ref(new Set())        // 当前勾选集合（每次变更整体替换以触发响应）
  const initialIds = ref(new Set())         // 打开时的初始集合（差异条基准）
  const legacySelectedCount = ref(0)        // 角色已勾选但已下架的权限数（保存时自动移除）
  const searchText = ref('')
  const templateKey = ref('')
  const activeGroupKey = ref('all')         // 左侧业务域切换 ('all' 或 group.key)
  const statusFilter = ref(defaultStatusFilter) // 'all' | 'selected' | 'unselected' | 'changed'
  const showCodes = ref(false)              // 是否在模块行与芯片旁显示权限码
  const focusedPrefix = ref('')             // 从“按导航预览”跳转过来时短暂高亮定位的模块前缀

  const permById = computed(() => {
    const m = new Map()
    allPerms.value.forEach(p => m.set(Number(p.id), p))
    return m
  })
  const permByCode = computed(() => {
    const m = new Map()
    allPerms.value.forEach(p => m.set(p.code, p))
    return m
  })

  /** code → 中文展示名（供导航反查 tab 与变更确认显示） */
  const codeLabelMap = computed(() => {
    const m = {}
    allPerms.value.forEach(p => { m[p.code] = p.label })
    return m
  })

  function loadPermissions() { return permissionsResource.load() }

  /** 用角色/用户的 permission_ids 初始化勾选集合；不在列表内的 id 视为 legacy */
  function initSelection(permissionIds = []) {
    const known = new Set()
    let legacy = 0
    permissionIds.map(Number).forEach(id => {
      if (permById.value.has(id)) known.add(id)
      else legacy += 1
    })
    selectedIds.value = known
    initialIds.value = new Set(known)
    legacySelectedCount.value = legacy
    templateKey.value = ''
    searchText.value = ''
    activeGroupKey.value = 'all'
    statusFilter.value = defaultStatusFilter
    focusedPrefix.value = ''
  }

  // ── 勾选与变更态查询 ───────────────────────────────────
  function isSelected(perm) {
    return !!perm && selectedIds.value.has(Number(perm.id))
  }

  function permDiffState(perm) {
    if (!perm || readonly) return ''
    const id = Number(perm.id)
    const nowOn = selectedIds.value.has(id)
    const initOn = initialIds.value.has(id)
    if (nowOn && !initOn) return 'added'
    if (!nowOn && initOn) return 'removed'
    return ''
  }

  function rowSelectedCount(row) {
    return row.perms.filter(p => selectedIds.value.has(Number(p.id))).length
  }

  function rowChangedCount(row) {
    if (readonly) return 0
    return row.perms.filter(p => permDiffState(p) !== '').length
  }

  function rowHasChanges(row) {
    return rowChangedCount(row) > 0
  }

  // ── 行与分组构建 ───────────────────────────────────────
  const prefixGroupMap = computed(() => {
    const map = new Map()
    for (const g of PERMISSION_GROUPS) {
      for (const pf of g.prefixes) map.set(pf, g)
    }
    return map
  })

  const groupedRows = computed(() => {
    const byPrefix = new Map()
    for (const p of allPerms.value) {
      const prefix = p.code.split(':')[0]
      if (!byPrefix.has(prefix)) {
        const groupMeta = prefixGroupMap.value.get(prefix)
        byPrefix.set(prefix, {
          prefix,
          label: PREFIX_LABELS[prefix] || prefix,
          groupKey: groupMeta?.key || '_other',
          groupLabel: groupMeta?.label || '未分类',
          cells: { view: null, edit: null, del: null, admin: null },
          specials: [],
          perms: [],
        })
      }
      const row = byPrefix.get(prefix)
      row.perms.push(p)
      const col = columnOf(p)
      if (col && !row.cells[col]) row.cells[col] = p
      else row.specials.push(p)
    }

    const groups = []
    const used = new Set()
    for (const g of PERMISSION_GROUPS) {
      const rows = g.prefixes
        .filter(pf => byPrefix.has(pf))
        .map(pf => {
          used.add(pf)
          return byPrefix.get(pf)
        })
      if (rows.length) {
        groups.push({
          key: g.key,
          label: g.label,
          shortLabel: g.shortLabel || g.label,
          rows,
        })
      }
    }
    const rest = [...byPrefix.keys()].filter(pf => !used.has(pf)).map(pf => byPrefix.get(pf))
    if (rest.length) {
      groups.push({ key: '_other', label: '未分类', shortLabel: '未分类', rows: rest })
    }
    return groups
  })

  const flatRows = computed(() => groupedRows.value.flatMap(g => g.rows))

  function matchesSearch(row, q) {
    if (!q) return true
    if (row.label.toLowerCase().includes(q)) return true
    if (row.prefix.toLowerCase().includes(q)) return true
    if (row.groupLabel.toLowerCase().includes(q)) return true
    return row.perms.some(p =>
      p.code.toLowerCase().includes(q)
      || (p.label || '').toLowerCase().includes(q)
      || specialChipLabel(p).toLowerCase().includes(q))
  }

  function matchesStatus(row, filter) {
    if (filter === 'all') return true
    if (filter === 'selected') return rowSelectedCount(row) > 0
    if (filter === 'unselected') return rowSelectedCount(row) < row.perms.length
    if (filter === 'changed') return rowHasChanges(row)
    return true
  }

  /**
   * 过滤后的全量分组（用于左侧分类导航显示每个域的命中数与已选数）。
   * 保留父子上下文：若子行命中搜索/状态筛选，同时保留其父行方便理解归属。
   */
  const searchFilteredGroups = computed(() => {
    const q = searchText.value.trim().toLowerCase()
    const filter = statusFilter.value
    if (!q && filter === 'all') return groupedRows.value

    return groupedRows.value
      .map(g => {
        const matchedPrefixes = new Set()
        for (const r of g.rows) {
          if (matchesSearch(r, q) && matchesStatus(r, filter)) {
            matchedPrefixes.add(r.prefix)
            const parent = PAGE_PARENTS[r.prefix]
            if (parent) matchedPrefixes.add(parent)
          }
        }
        return {
          ...g,
          rows: g.rows.filter(r => matchedPrefixes.has(r.prefix)),
        }
      })
      .filter(g => g.rows.length > 0)
  })

  /** 左侧业务域导航统计（基于完整 groupedRows，同时给出当前筛选后的命中行数） */
  const categoryStats = computed(() => {
    const matchedMap = new Map(searchFilteredGroups.value.map(g => [g.key, g.rows.length]))
    return groupedRows.value.map(g => {
      const total = g.rows.reduce((sum, r) => sum + r.perms.length, 0)
      const selected = g.rows.reduce((sum, r) => sum + rowSelectedCount(r), 0)
      const changed = g.rows.reduce((sum, r) => sum + rowChangedCount(r), 0)
      return {
        key: g.key,
        label: g.label,
        shortLabel: g.shortLabel,
        rowCount: g.rows.length,
        matchedRows: matchedMap.get(g.key) || 0,
        total,
        selected,
        changed,
      }
    })
  })

  /** 当前右侧矩阵实际展示的分组 */
  const filteredGroups = computed(() => {
    const groups = searchFilteredGroups.value
    if (activeGroupKey.value === 'all') return groups
    const active = groups.filter(g => g.key === activeGroupKey.value)
    // 搜索/筛选导致当前选中域为空时，自动展示所有命中域，避免“搜到却看不到”
    if (!active.length && (searchText.value.trim() || statusFilter.value !== 'all')) {
      return groups
    }
    return active
  })

  const visibleRows = computed(() => filteredGroups.value.flatMap(g => g.rows))

  // ── 三态计算 ───────────────────────────────────────────
  function triState(perms) {
    const list = perms.filter(Boolean)
    if (!list.length) return ''
    const n = list.filter(p => selectedIds.value.has(Number(p.id))).length
    if (n === 0) return ''
    return n === list.length ? 'on' : 'half'
  }

  function rowState(row) { return triState(row.perms) }
  function rowsState(rows) { return triState(rows.flatMap(r => r.perms)) }
  function colState(colKey, rows = visibleRows.value) { return triState(rows.map(r => r.cells[colKey])) }
  const allState = computed(() => triState(visibleRows.value.flatMap(r => r.perms)))

  // ── 勾选操作（readonly 模式全部 no-op） ────────────────
  function mutate(fn) {
    if (readonly) return
    const next = new Set(selectedIds.value)
    fn(next)
    selectedIds.value = next
  }

  function toggleCell(perm) {
    if (!perm) return
    mutate(next => {
      const id = Number(perm.id)
      if (next.has(id)) next.delete(id)
      else next.add(id)
    })
  }

  function toggleByCode(code) {
    const perm = permByCode.value.get(code)
    if (perm) toggleCell(perm)
  }

  function toggleGroup(perms) {
    const list = perms.filter(Boolean)
    if (!list.length) return
    const allOn = list.every(p => selectedIds.value.has(Number(p.id)))
    mutate(next => {
      list.forEach(p => { allOn ? next.delete(Number(p.id)) : next.add(Number(p.id)) })
    })
  }

  function toggleRow(row) { toggleGroup(row.perms) }
  function toggleRows(rows) { toggleGroup(rows.flatMap(r => r.perms)) }
  function toggleCol(colKey, rows = visibleRows.value) { toggleGroup(rows.map(r => r.cells[colKey])) }
  function toggleAll() { toggleGroup(visibleRows.value.flatMap(r => r.perms)) }

  function resetChanges() {
    if (readonly) return
    selectedIds.value = new Set(initialIds.value)
    templateKey.value = ''
    if (statusFilter.value === 'changed') statusFilter.value = 'all'
  }

  function locatePermission(code) {
    const prefix = String(code || '').split(':')[0]
    const group = prefixGroupMap.value.get(prefix)
    statusFilter.value = 'all'
    searchText.value = ''
    activeGroupKey.value = group?.key || 'all'
    focusedPrefix.value = prefix
  }

  // ── 角色模板 ───────────────────────────────────────────
  const activeTemplate = computed(() => ROLE_TEMPLATES.find(t => t.key === templateKey.value) || null)
  const templateCodeSet = computed(() => {
    const tpl = activeTemplate.value
    if (!tpl) return null
    if (tpl.all) return new Set(allPerms.value.map(p => p.code))
    return new Set(tpl.codes)
  })

  function applyTemplate(key) {
    if (readonly) return
    templateKey.value = key
    const tpl = activeTemplate.value
    if (!tpl) return
    const ids = tpl.all
      ? allPerms.value.map(p => Number(p.id))
      : tpl.codes.map(c => permByCode.value.get(c)).filter(Boolean).map(p => Number(p.id))
    selectedIds.value = new Set(ids)
  }

  /** 模板差异：套用模板后，当前多勾（模板外）的格子金边高亮 */
  function isTemplateDiff(perm) {
    const codes = templateCodeSet.value
    if (!codes || !perm) return false
    return selectedIds.value.has(Number(perm.id)) && !codes.has(perm.code)
  }

  // ── 变更差异（相对打开时的初始集合） ───────────────────
  function buildDiffItem(id) {
    const perm = permById.value.get(id)
    if (!perm) return null
    const prefix = perm.code.split(':')[0]
    const groupMeta = prefixGroupMap.value.get(prefix)
    return {
      id: perm.id,
      code: perm.code,
      label: perm.label || specialChipLabel(perm),
      moduleLabel: PREFIX_LABELS[prefix] || prefix,
      groupLabel: groupMeta?.label || '未分类',
      summary: formatPermissionSummary(perm),
      isDataScope: isDataScopePerm(perm),
    }
  }

  const addedItems = computed(() =>
    [...selectedIds.value].filter(id => !initialIds.value.has(id)).map(buildDiffItem).filter(Boolean))
  const removedItems = computed(() =>
    [...initialIds.value].filter(id => !selectedIds.value.has(id)).map(buildDiffItem).filter(Boolean))
  const addedCodes = computed(() => addedItems.value.map(item => item.code))
  const removedCodes = computed(() => removedItems.value.map(item => item.code))
  const changedCount = computed(() => addedItems.value.length + removedItems.value.length)
  const hasChanges = computed(() =>
    addedItems.value.length > 0 || removedItems.value.length > 0 || legacySelectedCount.value > 0)

  const totalCount = computed(() => allPerms.value.length)
  const selectedCount = computed(() => selectedIds.value.size)
  const selectedCodesList = computed(() =>
    [...selectedIds.value].map(id => permById.value.get(id)?.code).filter(Boolean))
  /** 保存用 payload */
  const selectedIdList = computed(() => [...selectedIds.value])

  return reactive({
    error: permissionsResource.error,
    errorMessage: permissionsResource.errorMessage,
    hasLoaded: permissionsResource.hasLoaded,
    readonly,
    loading,
    allPerms,
    selectedIds,
    legacySelectedCount,
    searchText,
    templateKey,
    activeGroupKey,
    statusFilter,
    showCodes,
    focusedPrefix,
    codeLabelMap,
    groupedRows,
    categoryStats,
    filteredGroups,
    visibleRows,
    allState,
    totalCount,
    loadPermissions,
    initSelection,
    isSelected,
    permDiffState,
    rowState,
    rowSelectedCount,
    rowChangedCount,
    rowHasChanges,
    rowsState,
    colState,
    toggleCell,
    toggleByCode,
    toggleRow,
    toggleRows,
    toggleCol,
    toggleAll,
    resetChanges,
    locatePermission,
    activeTemplate,
    applyTemplate,
    isTemplateDiff,
    addedItems,
    removedItems,
    addedCodes,
    removedCodes,
    changedCount,
    hasChanges,
    selectedCount,
    selectedCodesList,
    selectedIdList,
  })
}
