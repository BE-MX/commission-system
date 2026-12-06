<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { portalAdminApi } from '@/api/portal'
import { confirmAction, isFeedbackCancelled, msgError, msgSuccess, msgWithAction } from '@/utils/feedback'
import CatalogAccessConfirm from './CatalogAccessConfirm.vue'
import CatalogAccessMatrix from './CatalogAccessMatrix.vue'
import CatalogAccessTable from './CatalogAccessTable.vue'
import { createAccessMutation } from './customerAccess.mjs'
import { CATALOG_GRADES, UNCLASSIFIED, canChangeGrant, catalogImpact, changeDraft, desiredGrant, groupKey, matchesCatalogFilters } from './catalogAccessDraft.mjs'

const props = defineProps({ access: { type: Object, required: true } })
const emit = defineEmits(['close', 'changed', 'denied', 'price-setup'])
const preferenceKey = 'ark.portal.catalog-overview'
const overviewOpen = ref(window.matchMedia('(min-width: 760px) and (min-height: 820px)').matches)
const storedPreference = localStorage.getItem(preferenceKey)
if (storedPreference !== null) overviewOpen.value = storedPreference === 'open'
function toggleOverview() {
  overviewOpen.value = !overviewOpen.value
  localStorage.setItem(preferenceKey, overviewOpen.value ? 'open' : 'closed')
}
const auth = useAuthStore()
const data = ref(null), loading = ref(false), state = ref('idle'), error = ref('')
const recoveryBanner = ref(null), errorBanner = ref(null), workspace = ref(null)
const confirmOpen = ref(false), confirmError = ref(''), reason = ref('')
const mutation = createAccessMutation(value => portalAdminApi.accessMutation(value))
const sending = computed(() => state.value === 'sending')
const recovery = computed(() => ['uncertain', 'conflict'].includes(state.value))
const closeLocked = computed(() => sending.value || state.value === 'uncertain')
const editable = computed(() => Boolean(data.value?.can_manage && auth.hasPermission('portal_access:admin')))
const frozen = computed(() => loading.value || sending.value || recovery.value)
const draft = ref(new Map()), selected = ref(new Set()), undoStack = shallowRef([])
const emptyFilters = () => ({ keyword: '', family: '', grade: '', length: '', weight: '', color_type: '' })
const filters = ref(emptyFilters()), tab = ref('all')
const items = computed(() => data.value?.items || [])
const publishedCount = computed(() => items.value.filter(item => item.status === 'published').length)
const impact = computed(() => catalogImpact(items.value, draft.value))
const filtered = computed(() => items.value.filter(item => matchesCatalogFilters(item, filters.value)))
const views = computed(() => [
  { key: 'all', label: '全部', rows: filtered.value },
  { key: 'granted', label: '已授权', rows: filtered.value.filter(item => desiredGrant(item, draft.value)) },
  { key: 'ungranted', label: '未授权', rows: filtered.value.filter(item => !desiredGrant(item, draft.value)) },
  ...(editable.value ? [{ key: 'changed', label: '本次改动', rows: filtered.value.filter(item => draft.value.has(item.id)) }] : []),
])
const rows = computed(() => views.value.find(view => view.key === tab.value)?.rows || [])
const inScope = computed(() => new Set(rows.value.map(item => item.id)))
const selectedRows = computed(() => items.value.filter(item => selected.value.has(item.id)))
const selectedOutside = computed(() => selectedRows.value.filter(item => !inScope.value.has(item.id)).length)
const scope = computed(() => selected.value.size ? selectedRows.value : rows.value)
const assignCount = computed(() => scope.value.filter(item => canChangeGrant(item, true, draft.value)).length)
const removeCount = computed(() => scope.value.filter(item => canChangeGrant(item, false, draft.value)).length)
const selectedInScope = computed(() => selected.value.size - selectedOutside.value)
const resetKey = computed(() => JSON.stringify([tab.value, filters.value]))
const hasFilters = computed(() => Object.values(filters.value).some(Boolean))
const filteredLabels = computed(() => [
  { key: 'keyword', label: filters.value.keyword },
  { key: 'family', label: filterOptions.value[0].options.find(([code]) => code === filters.value.family)?.[1] },
  { key: 'grade', label: CATALOG_GRADES[filters.value.grade] },
  ...['length', 'weight', 'color_type'].map(key => ({ key, label: filters.value[key] })),
].filter(field => field.label))
const filterOptions = computed(() => {
  const values = key => [...new Set(items.value.map(item => String(item[key] ?? '')).filter(Boolean))]
    .sort((left, right) => left.localeCompare(right, 'zh-CN', { numeric: true }))
  const families = new Map(items.value.map(item => [groupKey(item), item.family_name || UNCLASSIFIED]))
  return [
    { key: 'family', label: '系列', options: [...families] },
    { key: 'grade', label: '等级', options: Object.entries(CATALOG_GRADES) },
    ...[['length', '长度'], ['weight', '克重'], ['color_type', '颜色类型']]
      .map(([key, label]) => ({ key, label, options: values(key).map(value => [value, value]) })),
  ]
})
const collapsedSummary = computed(() => (data.value?.families || []).map(group => {
  const cells = Object.values(group.cells)
  return { name: group.name, granted: cells.reduce((total, cell) => total + cell.granted, 0),
    total: cells.reduce((total, cell) => total + cell.total, 0) }
}).sort((left, right) => right.granted - left.granted).slice(0, 2)
  .map(group => `${group.name} ${group.granted}/${group.total}`).join(' · '))

let generation = 0, controller, toast
const message = fault => fault?.response?.data?.message || fault?.message || '商品授权读取失败。'
async function focusAfterRender(target, identity = generation) {
  await nextTick()
  if (identity === generation) target.value?.focus()
}
function clearDraft() {
  draft.value = new Map()
  selected.value = new Set()
  undoStack.value = []
  reason.value = ''
  toast?.close()
}
function hideDenied(fault) {
  if (![401, 403, 404].includes(fault?.response?.status)) return false
  data.value = null
  clearDraft()
  filters.value = emptyFilters()
  confirmOpen.value = false
  state.value = 'denied'
  error.value = '当前无法查看此客户的商品授权，请核对登录状态和客户归属。'
  emit('denied')
  void focusAfterRender(errorBanner)
  return true
}
async function load() {
  if (sending.value || loading.value) return
  const identity = ++generation
  const recovering = recovery.value
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = ''
  try {
    const result = await portalAdminApi.customerCatalogWorkspace(props.access.id, controller.signal)
    if (identity !== generation) return
    if (result?.id !== props.access.id || !Number.isSafeInteger(result.row_version)
      || !Array.isArray(result.items) || !Array.isArray(result.families)) throw new Error('商品授权回执不完整。')
    data.value = result
    clearDraft()
    mutation.clear()
    state.value = 'idle'
    filters.value = emptyFilters()
    tab.value = result.items.some(item => item.granted) ? 'all' : 'granted'
    if (recovering) {
      msgSuccess('读取当前授权')
      emit('changed', '已读取当前授权并放弃草稿，请核对授权结果。')
      void focusAfterRender(workspace, identity)
    }
  } catch (fault) {
    if (identity !== generation || hideDenied(fault)) return
    error.value = '商品授权读取失败，请重新读取。'
    msgError(error.value, fault)
    void focusAfterRender(errorBanner, identity)
  } finally {
    if (identity === generation) loading.value = false
  }
}
function selectRows(values, add) {
  if (!editable.value || frozen.value) return
  const next = new Set(selected.value)
  for (const item of values) add ? next.add(item.id) : next.delete(item.id)
  selected.value = next
}
function setMatrixFilters(family, grade) {
  filters.value.family = family
  filters.value.grade = grade
}
function stage(values, target) {
  if (!editable.value || frozen.value) return
  const affected = values.filter(item => target === undefined ? draft.value.has(item.id) : canChangeGrant(item, target, draft.value))
  if (!affected.length) return
  const step = { before: draft.value }
  undoStack.value = [...undoStack.value, step]
  draft.value = changeDraft(draft.value, affected, target)
  selected.value = new Set()
  const action = target === undefined ? '已撤销' : target ? '已标记授权' : '已标记取消授权'
  toast?.close()
  toast = msgWithAction(`${action} ${affected.length} 个商品（未保存）`, '撤销', () => {
    if (undoStack.value.at(-1) === step) undo()
  })
}
function undo() {
  if (frozen.value || !undoStack.value.length) return
  draft.value = undoStack.value.at(-1).before
  undoStack.value = undoStack.value.slice(0, -1)
  toast?.close()
}
function changeOne(item) {
  stage([item], draft.value.has(item.id) ? undefined : !item.granted)
}
async function save() {
  if (!confirmOpen.value || !editable.value || frozen.value || !draft.value.size || !reason.value.trim()) return
  const identity = generation
  confirmError.value = ''
  try {
    const pending = mutation.execute({ action: 'catalog', id: props.access.id, version: data.value.row_version,
      body: { catalog_item_ids: items.value.filter(item => desiredGrant(item, draft.value)).map(item => item.id), reason: reason.value.trim() } })
    state.value = 'sending'
    const result = await pending
    if (identity !== generation || !result) return
    state.value = 'idle'
    clearDraft()
    msgSuccess('保存商品授权')
    emit('changed', '商品授权已更新，客户需要重新登录并获取新的报价。')
    emit('price-setup', { id: props.access.id, itemIds: result.price_setup_ids || [], restored: result.restored_price_count || 0 })
    emit('close')
  } catch (fault) {
    if (identity !== generation || hideDenied(fault)) return
    const code = fault?.response?.data?.data?.error_code
    state.value = mutation.state === 'uncertain' ? 'uncertain' : code === 'VERSION_CONFLICT' ? 'conflict' : 'idle'
    if (recovery.value) {
      confirmOpen.value = false
      toast?.close()
      void focusAfterRender(recoveryBanner, identity)
    } else {
      confirmError.value = message(fault)
    }
  }
}
async function allowDiscard() {
  if (closeLocked.value) return false
  if (!draft.value.size) return true
  try {
    await confirmAction('当前有未保存的商品授权改动。', '放弃草稿', { confirmButtonText: '放弃改动', cancelButtonText: '继续编辑' })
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
  if (!closeLocked.value && !draft.value.size) return
  event.preventDefault()
  event.returnValue = ''
}
watch(() => [auth.accessToken, auth.user], () => {
  ++generation
  data.value = null
  clearDraft()
  emit('close')
})
onBeforeRouteLeave(allowDiscard)
onMounted(() => { window.addEventListener('beforeunload', beforeUnload); load() })
onBeforeUnmount(() => {
  ++generation
  controller?.abort()
  mutation.clear()
  toast?.close()
  window.removeEventListener('beforeunload', beforeUnload)
})
</script>

<template>
  <el-dialog :model-value="true" :title="state === 'denied' ? '商品授权 · 权限需要核对' : `${editable ? '商品授权' : '查看商品授权'} · ${access.company_display_name}`"
    width="1120px" append-to-body class="portal-catalog-access" :close-on-click-modal="false"
    :close-on-press-escape="!confirmOpen && !closeLocked" :show-close="!closeLocked"
    :before-close="beforeClose" @update:model-value="value => { if (!value) emit('close') }">
    <div ref="workspace" class="catalog-workspace" tabindex="-1" :aria-busy="loading || sending || undefined">
      <div v-if="recovery" ref="recoveryBanner" class="catalog-banner" role="alert" tabindex="-1">
        <el-alert :title="state === 'uncertain' ? '保存结果不确定，编辑已冻结。请读取当前授权核对。' : '这个客户的授权刚被别人改过。请读取最新授权。'"
          type="error" show-icon :closable="false" />
        <GlassButton :loading="loading" @click="load">{{ state === 'uncertain' ? '读取当前授权并放弃草稿' : '读取最新授权' }}</GlassButton>
      </div>
      <div v-if="error" ref="errorBanner" class="catalog-banner" role="alert" tabindex="-1">
        <el-alert :title="error" type="error" show-icon :closable="false" />
        <GlassButton v-if="state !== 'denied' && !recovery" :loading="loading" @click="load">重新读取</GlassButton>
      </div>
      <template v-if="loading && !data">
        <p role="status">正在读取当前商品授权…</p>
        <el-skeleton :rows="6" />
      </template>
      <template v-if="data">
        <el-alert v-if="!editable" :title="data.status === 'review_required' ? '客户身份待复核，完成复核后才能调整授权。' : '你可以筛选和查看商品授权。'"
          type="info" :closable="false" />
        <section class="catalog-overview" aria-label="授权概览">
          <div class="overview-head">
            <div><strong>{{ draft.size ? '保存后客户可见' : '客户可见' }} {{ impact.visible }} 个</strong><span v-if="impact.retained"> · 另保留 {{ impact.retained }} 个已下架</span><span> · 在售共 {{ publishedCount }} 个</span></div>
            <GlassButton variant="link" :aria-expanded="overviewOpen" @click="toggleOverview">{{ overviewOpen ? '收起概览' : '展开概览' }}</GlassButton>
          </div>
          <CatalogAccessMatrix v-if="overviewOpen" :families="data.families" :family="filters.family" :grade="filters.grade"
            :delta="impact.matrixDelta" interactive @filter="setMatrixFilters" />
          <p v-else-if="collapsedSummary" class="overview-summary" :title="collapsedSummary">{{ collapsedSummary }}</p>
        </section>
        <nav class="catalog-tabs" aria-label="按授权状态筛选">
          <GlassButton v-for="view in views" :key="view.key" :variant="tab === view.key ? 'primary' : 'ghost'"
            :aria-pressed="tab === view.key" @click="tab = view.key">{{ view.label }} {{ view.rows.length }}</GlassButton>
        </nav>
        <div class="catalog-filters">
          <el-input v-model="filters.keyword" class="catalog-keyword" clearable placeholder="搜索型号、色号或系列" aria-label="搜索商品" />
          <el-select v-for="field in filterOptions" :key="field.key" v-model="filters[field.key]" clearable
            :value-on-clear="''" :placeholder="field.label" :aria-label="field.label">
            <el-option v-for="[value, label] in field.options" :key="value" :value="value" :label="label" />
          </el-select>
        </div>
        <div v-if="hasFilters" class="catalog-action-bar">
          <el-tag v-for="field in filteredLabels" :key="field.key" closable effect="plain" @close="filters[field.key] = ''">{{ field.label }}</el-tag>
          <GlassButton variant="link" @click="filters = emptyFilters()">清空条件</GlassButton>
        </div>
        <div v-if="editable && !recovery" class="catalog-action-bar" aria-label="批量授权操作">
          <template v-if="selected.size">
            <strong>已选 {{ selected.size }} 个</strong>
            <span v-if="selectedOutside">其中 {{ selectedOutside }} 个不在当前筛选里</span>
            <GlassButton v-if="selectedOutside" variant="link" @click="selected = new Set(selectedRows.filter(item => inScope.has(item.id)).map(item => item.id))">只保留当前筛选里的</GlassButton>
            <GlassButton v-if="selectedInScope < rows.length" variant="link" @click="selectRows(rows, true)">选择全部 {{ rows.length }} 个筛选结果</GlassButton>
            <GlassButton :disabled="!assignCount" @click="stage(scope, true)">授权 {{ assignCount }} 个</GlassButton>
            <GlassButton :disabled="!removeCount" variant="danger" @click="stage(scope, false)">取消授权 {{ removeCount }} 个</GlassButton>
            <GlassButton variant="link" @click="selected = new Set()">取消选择</GlassButton>
          </template>
          <template v-else-if="tab === 'changed'">
            <strong>本次还没保存的 {{ rows.length }} 个改动</strong>
            <GlassButton :disabled="!rows.length" @click="stage(rows)">全部撤销这些改动（{{ rows.length }}）</GlassButton>
          </template>
          <template v-else-if="hasFilters || tab !== 'all'">
            <span>筛选出 {{ rows.length }} 个，其中已授权 {{ rows.length - assignCount }} 个</span>
            <GlassButton :disabled="!assignCount" @click="stage(scope, true)">全部授权（{{ assignCount }}）</GlassButton>
            <GlassButton :disabled="!removeCount" variant="danger" @click="stage(scope, false)">全部取消授权（{{ removeCount }}）</GlassButton>
          </template>
          <span v-else>筛选或勾选商品后，可批量调整授权。</span>
        </div>
        <CatalogAccessTable :rows="rows" :draft="draft" :selected="selected" :editable="editable" :frozen="frozen"
          :reset-key="resetKey" @select="selectRows" @change="changeOne">
          <div class="catalog-empty">
            <template v-if="hasFilters">
              <span>没有符合条件的商品</span><GlassButton variant="link" @click="filters = emptyFilters()">清空条件</GlassButton>
            </template>
            <template v-else-if="tab === 'granted'">
              <span>{{ editable ? '暂无已授权商品，可切换到全部商品开始授权。' : '暂无已授权商品，有管理权限的同事可为此客户授权。' }}</span>
              <GlassButton v-if="editable" variant="link" @click="tab = 'all'">查看全部商品</GlassButton>
            </template>
            <span v-else>{{ tab === 'changed' ? '尚无待保存的改动' : tab === 'ungranted' ? '暂无未授权商品' : '暂无在售商品' }}</span>
          </div>
        </CatalogAccessTable>
      </template>
    </div>
    <template #footer>
      <div class="catalog-footer">
        <div v-if="editable && draft.size" class="catalog-action-bar">
          <strong><span class="grant-add">+{{ impact.added }} 授权</span> · <span class="grant-remove">−{{ impact.removed }} 取消授权</span></strong>
          <GlassButton variant="link" @click="tab = 'changed'; filters = emptyFilters()">查看</GlassButton>
          <GlassButton variant="link" :disabled="frozen" @click="undo">撤销上一步</GlassButton>
          <GlassButton variant="link" :disabled="frozen" @click="discard">放弃全部改动</GlassButton>
        </div>
        <GlassButton v-else-if="editable && undoStack.length" variant="link" :disabled="frozen" @click="undo">撤销上一步</GlassButton>
        <div class="catalog-action-bar catalog-footer-buttons">
          <GlassButton :disabled="closeLocked" @click="close">关闭</GlassButton>
          <GlassButton v-if="editable" variant="primary" :disabled="frozen || !draft.size" @click="confirmOpen = true; confirmError = ''">保存授权（{{ draft.size }}）</GlassButton>
        </div>
      </div>
    </template>
  </el-dialog>
  <CatalogAccessConfirm v-if="confirmOpen" v-model:reason="reason" :data="data" :impact="impact"
    :sending="sending" :error="confirmError" @cancel="confirmOpen = false" @save="save" />
</template>

<style scoped>
.catalog-workspace { min-width: 0; min-height: 0; display: flex; flex: 1 1 0; flex-direction: column; gap: 8px; }
.catalog-overview { background: var(--color-primary-light); border-radius: var(--card-radius); padding: 6px 10px; }
.overview-head { display: flex; gap: 6px; align-items: center; justify-content: space-between; color: var(--text-secondary); }
.overview-head strong { color: var(--text-primary); }
.overview-head > div { min-width: 0; }
.overview-head > button { flex-shrink: 0; }
.overview-summary { margin: 0 0 4px; color: var(--text-secondary); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.catalog-filters { display: grid; grid-template-columns: minmax(150px, 2fr) repeat(5, minmax(0, 1fr)); gap: 8px; }
.catalog-banner, .catalog-action-bar, .catalog-tabs, .catalog-footer { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.catalog-banner .el-alert { flex: 1 1 250px; }
.catalog-action-bar { min-height: 34px; color: var(--text-secondary); }
.catalog-empty { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; padding: 16px; }
.catalog-footer { justify-content: space-between; }
.catalog-footer-buttons { margin-left: auto; }
.grant-add { color: var(--color-success-text); }
.grant-remove { color: var(--color-danger-text); }
@media (max-width: 760px) {
  .catalog-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .catalog-keyword { grid-column: 1 / -1; }
  .catalog-tabs { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
<style>
.portal-catalog-access.el-dialog:has(.catalog-table-wrap) { height: calc(100dvh - 32px); margin-top: 16px; margin-bottom: 16px; }
.portal-catalog-access .el-dialog__body { display: flex; flex: 1 1 auto; min-height: 0; padding-top: 12px; padding-bottom: 8px; }
.portal-catalog-access .el-dialog__header { padding-bottom: 6px; }
.portal-catalog-access .el-dialog__footer { padding-top: 8px; }
.portal-catalog-access .catalog-footer button { margin-left: 0; }
.ark-feedback-action { color: var(--color-primary-text); cursor: pointer; border: 0; background: transparent; font: inherit; text-decoration: underline; }
@media (max-width: 760px) {
  .portal-catalog-access .el-dialog__body, .portal-catalog-access .el-dialog__header, .portal-catalog-access .el-dialog__footer {
    padding-left: 12px;
    padding-right: 12px;
  }
}
</style>
