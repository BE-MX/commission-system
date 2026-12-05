import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { portalAdminApi } from '@/api/portal'
import { confirmAction, isFeedbackCancelled, msgError, msgSuccess, msgWithAction } from '@/utils/feedback'
import { CATALOG_GRADES, groupKey, groupLabel, matchesCatalogFilters, UNCLASSIFIED } from './catalogAccessDraft.mjs'
import { createAccessMutation } from './customerAccess.mjs'
import { draftTokens, effective, parsePrice, planBatch, priceImpact, relative, specific, stagePrice, suggestedRate, typicalMarkups } from './priceWorkbench.mjs'

const emptyFilters = () => ({ keyword: '', family: '', grade: '', length: '', weight: '', color_type: '' })
const conflicts = new Set(['VERSION_CONFLICT', 'PRICE_BASIS_CHANGED', 'PRICE_RISK_CHANGED', 'IDENTITY_REVIEW_REQUIRED'])

export function usePriceWorkbench(props, emit) {
  const auth = useAuthStore()
  const data = ref(null), state = ref('idle'), loading = ref(false), error = ref(''), failure = ref('')
  const draft = shallowRef(new Map()), invalid = shallowRef(new Map()), pending = shallowRef(new Map())
  const selected = shallowRef(new Set()), undoStack = shallowRef([])
  const filters = ref(emptyFilters()), tab = ref('all'), narrowed = ref('')
  const overview = ref(window.matchMedia('(min-width: 760px) and (min-height: 820px)').matches)
  const batch = ref(null), batchPanel = ref(null), recoveryBanner = ref(null), priceTable = ref(null)
  const confirmOpen = ref(false), acknowledged = ref(false), confirmError = ref(''), reason = ref('')
  const mutation = createAccessMutation(value => portalAdminApi.accessMutation(value))
  const sending = computed(() => state.value === 'sending')
  const recovery = computed(() => ['uncertain', 'conflict'].includes(state.value))
  const closeLocked = computed(() => sending.value || state.value === 'uncertain')
  const frozen = computed(() => loading.value || sending.value || recovery.value || confirmOpen.value)
  const editable = computed(() => Boolean(data.value?.can_manage && auth.hasPermission('portal_access:admin')))
  const items = computed(() => data.value?.items || [])
  const visible = computed(() => items.value.filter(row => row.status === 'published'))
  const hasRule = computed(() => Boolean(data.value?.rule || data.value?.rule_unavailable))
  const defaultLabel = computed(() => hasRule.value ? '客户规则' : '标准价')
  const typical = computed(() => typicalMarkups(items.value))
  const recentIds = computed(() => new Set(props.start.itemIds || []))
  const savedMissing = computed(() => data.value?.can_view_price && !hasRule.value
    && visible.value.some(row => row.unit_price != null)
    ? visible.value.filter(row => row.unit_price == null && row.quote_amount != null) : [])
  const missing = computed(() => savedMissing.value.filter(row => !draft.value.has(row.id)))
  const missingIds = computed(() => new Set(savedMissing.value.map(row => row.id)))
  const driftRows = computed(() => visible.value.filter(row => row.percentage_drift && !draft.value.has(row.id)))
  const suggestedMissing = computed(() => suggestedRate(missing.value, typical.value))
  const base = computed(() => items.value.filter(row => matchesCatalogFilters(row, filters.value)
    && (narrowed.value !== 'recent' || (recentIds.value.has(row.id) && row.unit_price == null && row.status === 'published'))
    && (narrowed.value !== 'missing' || missingIds.value.has(row.id))
    && (narrowed.value !== 'drift' || (row.status === 'published' && row.percentage_drift))))
  const views = computed(() => {
    const rows = base.value
    const unavailable = rows.filter(row => effective(row, draft.value) == null)
    return [
      { key: 'all', label: '全部', rows },
      { key: 'specific', label: '已设专属价', rows: rows.filter(row => specific(row, draft.value) != null) },
      { key: 'default', label: `按${defaultLabel.value}`, rows: rows.filter(row => specific(row, draft.value) == null) },
      ...(unavailable.length || tab.value === 'unavailable' ? [{ key: 'unavailable', label: '无法报价', rows: unavailable }] : []),
      ...(editable.value ? [{ key: 'changed', label: '本次改动', rows: rows.filter(row => draft.value.has(row.id)) }] : []),
    ]
  })
  const rows = computed(() => views.value.find(view => view.key === tab.value)?.rows || [])
  const currentIds = computed(() => new Set(rows.value.map(row => row.id)))
  const selectedRows = computed(() => items.value.filter(row => selected.value.has(row.id)))
  const selectedOutside = computed(() => selectedRows.value.filter(row => !currentIds.value.has(row.id)).length)
  const scope = computed(() => selected.value.size ? selectedRows.value : rows.value)
  const scopedSpecific = computed(() => scope.value.filter(row => specific(row, draft.value) != null).length)
  const filterOptions = computed(() => {
    const list = key => [...new Set(items.value.map(row => String(row[key] ?? '')).filter(Boolean))]
      .sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true })).map(value => [value, value])
    return [
      { key: 'family', label: '系列', options: [...new Map(items.value.map(row => [groupKey(row), groupLabel(row)]))] },
      { key: 'grade', label: '等级', options: Object.entries(CATALOG_GRADES) },
      ...[['length', '长度'], ['weight', '克重'], ['color_type', '颜色类型']]
        .map(([key, label]) => ({ key, label, options: list(key) })),
    ]
  })
  const filterChips = computed(() => [
    { key: 'keyword', label: filters.value.keyword },
    ...filterOptions.value.map(field => ({ key: field.key, label: field.options.find(([value]) => value === filters.value[field.key])?.[1] })),
  ].filter(field => field.label))
  const resetKey = computed(() => JSON.stringify([tab.value, narrowed.value, filters.value]))
  const impact = computed(() => priceImpact(items.value, draft.value, data.value?.open_requests))
  const canSave = computed(() => Boolean(draft.value.size || pending.value.size))
  const plan = computed(() => batch.value && planBatch(scope.value, draft.value, batch.value.mode, batch.value.value))
  const scopeTypical = computed(() => [...new Set(scope.value.filter(row => row.status === 'published').map(groupKey))]
    .map(code => typical.value.get(code)).filter(Boolean))
  const overviewGroups = computed(() => {
    const groups = new Map()
    const mixed = data.value?.can_view_price && !hasRule.value && impact.value.specific > 0
    for (const row of visible.value) {
      const key = groupKey(row)
      const group = groups.get(key) || { code: key === UNCLASSIFIED ? null : key, name: groupLabel(row), status: row.family_status, cells: {} }
      const grade = row.grade || 'unclassified'
      const cell = group.cells[grade] || { granted: 0, total: 0, rates: [], changed: 0, unavailable: 0, missing: 0 }
      const quote = effective(row, draft.value)
      const price = specific(row, draft.value)
      cell.total++
      if (price != null) cell.granted++
      else if (mixed && quote != null) cell.missing++
      if (quote == null) cell.unavailable++
      else if (price != null) {
        const rate = relative(quote, row.standard_price)
        if (rate != null) cell.rates.push(rate)
      }
      if (draft.value.has(row.id)) cell.changed++
      group.cells[grade] = cell
      groups.set(key, group)
    }
    return [...groups.values()]
  })
  const unavailableCount = computed(() => visible.value.filter(row => effective(row, draft.value) == null).length)

  let generation = 0, controller, toast, overviewBefore
  function clearDraft() {
    draft.value = new Map(); invalid.value = new Map(); pending.value = new Map()
    undoStack.value = []; selected.value = new Set(); reason.value = ''; acknowledged.value = false
    toast?.close()
  }
  function resetFilters() {
    filters.value = emptyFilters(); selected.value = new Set(); narrowed.value = ''
  }
  function focusRecovery() { void nextTick(() => recoveryBanner.value?.focus()) }
  function hideDenied(fault) {
    if (![401, 403, 404].includes(fault?.response?.status)) return false
    data.value = null; clearDraft(); resetFilters(); closeBatch(); confirmOpen.value = false
    state.value = 'denied'
    error.value = '当前无法查看此客户的商品价格，请核对登录状态和客户归属。'
    emit('denied')
    return true
  }
  async function load() {
    if (sending.value || loading.value) return
    const current = ++generation, recovering = recovery.value
    controller?.abort(); controller = new AbortController()
    loading.value = true; error.value = ''
    try {
      const result = await portalAdminApi.customerPrices(props.access.id, controller.signal)
      if (current !== generation) return
      if (result?.id !== props.access.id || !Number.isSafeInteger(result.row_version)
        || !Array.isArray(result.items) || !Array.isArray(result.open_requests)) throw new Error('商品价格回执不完整。')
      data.value = result
      clearDraft(); resetFilters(); closeBatch(); mutation.clear()
      state.value = 'idle'
      tab.value = 'all'
      if (!recovering && props.start.missing && editable.value) showMissing(false)
      if (!recovering && recentIds.value.size && editable.value) {
        narrowed.value = 'recent'
        const startRate = suggestedRate(rows.value, typical.value)
        if (rows.value.length) openBatch('standard', startRate ?? '')
      }
      if (recovering) emit('changed', '已读取当前价格并放弃草稿，请核对保存结果。',
        result.items.filter(row => row.unit_price != null).map(row => row.id))
    } catch (fault) {
      if (current !== generation || hideDenied(fault)) return
      error.value = '读取商品价格失败，请重新读取。'
      msgError(error.value, fault)
      if (recovering) focusRecovery()
    } finally {
      if (current === generation) loading.value = false
    }
  }

  function openBatch(mode = 'standard', value = '') {
    if (!batch.value) overviewBefore = overview.value
    overview.value = false; batch.value = { mode, value: String(value) }
    void nextTick(scrollToApply)
  }
  function scrollToApply() { batchPanel.value?.querySelector('[data-batch-apply]')?.scrollIntoView({ block: 'nearest' }) }
  watch(() => [plan.value?.error, plan.value?.changes.length], scrollToApply, { flush: 'post' })
  function closeBatch() {
    if (batch.value) overview.value = overviewBefore
    batch.value = null
  }
  function showMissing(apply) {
    closeBatch()
    resetFilters(); narrowed.value = 'missing'; tab.value = 'default'
    if (apply) openBatch('standard', suggestedMissing.value ?? '')
  }
  function showDrift() { closeBatch(); resetFilters(); narrowed.value = 'drift'; tab.value = 'all' }
  function showChanged() { resetFilters(); tab.value = 'changed'; closeBatch() }
  function setMatrixFilters(family, grade) {
    filters.value.family = family; filters.value.grade = grade
  }
  function select(values, checked) {
    if (!editable.value || frozen.value) return
    const next = new Set(selected.value)
    for (const row of values) checked ? next.add(row.id) : next.delete(row.id)
    selected.value = next
  }
  function keepInScope() { selected.value = new Set([...selected.value].filter(id => currentIds.value.has(id))) }
  function stage(entries, feedback = '') {
    if (!editable.value || frozen.value) return
    const next = new Map(draft.value), errors = new Map(invalid.value)
    let changed = false
    for (const { row, change } of entries) {
      stagePrice(next, row, change)
      changed ||= draftTokens(row, next.get(row.id)) !== draftTokens(row, draft.value.get(row.id))
      changed = errors.delete(row.id) || changed
    }
    if (!changed) return
    const step = { draft: draft.value, invalid: invalid.value }
    undoStack.value = [...undoStack.value.slice(-29), step]
    draft.value = next; invalid.value = errors
    toast?.close()
    if (feedback) toast = msgWithAction(feedback, '撤销', () => { if (step === undoStack.value.at(-1)) undo() })
  }
  function undo() {
    const step = undoStack.value.at(-1)
    if (frozen.value || !step) return
    draft.value = step.draft; invalid.value = step.invalid
    undoStack.value = undoStack.value.slice(0, -1)
    toast?.close()
  }
  function edit(row, raw) {
    if (!editable.value || frozen.value) return
    pending.value = new Map(pending.value).set(row.id, raw)
    toast?.close()
  }
  function commit(row) {
    if (!pending.value.has(row.id) || frozen.value) return
    const raw = pending.value.get(row.id), parsed = parsePrice(raw)
    const next = new Map(pending.value); next.delete(row.id); pending.value = next
    if (parsed.reason) invalid.value = new Map(invalid.value).set(row.id, { raw, reason: parsed.reason })
    else if (parsed.value !== specific(row, draft.value) || invalid.value.has(row.id)) {
      stage([{ row, change: parsed.value === specific(row, draft.value) && draft.value.has(row.id)
        ? draft.value.get(row.id) : { unit_price: parsed.value } }])
    }
  }
  function applyBatch() {
    if (!plan.value?.changes.length || plan.value.error) return
    stage(plan.value.changes, `已标记 ${plan.value.changes.length} 个商品改价（未保存）`)
    closeBatch()
  }
  function openConfirm() {
    if (!editable.value || frozen.value) return
    for (const row of items.value) commit(row)
    if (invalid.value.size) {
      msgError(`有 ${invalid.value.size} 个单价格式有误，请先改正。`)
      const first = items.value.find(row => invalid.value.has(row.id))
      closeBatch(); resetFilters(); tab.value = 'all'; filters.value.keyword = first.model_name
      void nextTick(() => priceTable.value?.focusPrice(first.id))
      return
    }
    if (!draft.value.size) return
    toast?.close(); closeBatch(); acknowledged.value = false; confirmError.value = ''; confirmOpen.value = true
  }
  async function save() {
    if (!confirmOpen.value || sending.value || !editable.value || !draft.value.size || (impact.value.risky && !acknowledged.value)) return
    const current = generation
    confirmError.value = ''
    try {
      const operation = mutation.execute({
        action: 'prices', id: props.access.id, version: data.value.row_version,
        body: { reason: reason.value, risk_confirmed: acknowledged.value,
          confirmed_requests: impact.value.requests.map(request => request.confirmation),
          items: items.value.filter(row => draft.value.has(row.id)).map(row => ({
            item_id: row.id, basis_hash: row.basis_hash, ...draft.value.get(row.id),
          })),
        },
      })
      state.value = 'sending'
      const result = await operation
      if (current !== generation || !result) return
      const pricedIds = items.value.filter(row => specific(row, draft.value) != null).map(row => row.id)
      state.value = 'idle'; clearDraft(); confirmOpen.value = false
      msgSuccess('保存商品价格')
      emit('changed', `已保存 ${result.changed_count} 个商品价格${result.expired_quotes ? `，${result.expired_quotes} 份有效报价已失效` : ''}。`, pricedIds)
      emit('close')
    } catch (fault) {
      if (current !== generation || hideDenied(fault)) return
      const code = fault?.response?.data?.data?.error_code
      failure.value = fault?.response?.data?.message || '保存价格失败。'
      state.value = mutation.state === 'uncertain' ? 'uncertain' : conflicts.has(code) ? 'conflict' : 'idle'
      if (recovery.value) {
        confirmOpen.value = false; closeBatch(); toast?.close(); focusRecovery()
      } else confirmError.value = failure.value
    }
  }
  async function allowDiscard() {
    if (closeLocked.value) return false
    if (!draft.value.size && !invalid.value.size && !pending.value.size) return true
    try {
      await confirmAction('当前有未保存的价格改动。', '放弃草稿', { confirmButtonText: '放弃改动', cancelButtonText: '继续编辑' })
      return true
    } catch (fault) {
      if (!isFeedbackCancelled(fault)) msgError('无法打开关闭确认。', fault)
      return false
    }
  }
  async function close() { if (!confirmOpen.value && await allowDiscard()) emit('close') }
  async function beforeClose(done) { if (!confirmOpen.value && await allowDiscard()) done() }
  async function discard() { if (await allowDiscard()) clearDraft() }
  function beforeUnload(event) {
    if (!closeLocked.value && !draft.value.size && !invalid.value.size && !pending.value.size) return
    event.preventDefault()
    event.returnValue = ''
  }
  watch(() => [auth.accessToken, auth.user], () => { ++generation; data.value = null; clearDraft(); emit('close') })
  onBeforeRouteLeave(allowDiscard)
  onMounted(() => { window.addEventListener('beforeunload', beforeUnload); load() })
  onBeforeUnmount(() => {
    ++generation; controller?.abort(); mutation.clear(); toast?.close()
    window.removeEventListener('beforeunload', beforeUnload)
  })
  return { data, state, loading, error, failure, draft, invalid, pending, selected, undoStack, filters, tab, narrowed,
    overview, batch, batchPanel, recoveryBanner, priceTable, confirmOpen, acknowledged, confirmError, reason, sending, recovery,
    closeLocked, frozen, editable, items, visible, hasRule, defaultLabel, typical, missing, driftRows, suggestedMissing,
    views, rows, selectedOutside, scope, scopedSpecific, filterOptions, filterChips, resetKey, impact,
    canSave, plan, scopeTypical, overviewGroups, unavailableCount, load, resetFilters, openBatch, closeBatch,
    showMissing, showDrift, showChanged, setMatrixFilters, select, keepInScope, stage, undo, edit, commit, applyBatch, openConfirm,
    save, close, beforeClose, discard }
}
