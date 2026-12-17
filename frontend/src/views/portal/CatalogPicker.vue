<script setup>
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { useListPage } from '@/composables/useListPage'
import { portalAdminApi } from '@/api/portal'
import PortalProductFilters from './PortalProductFilters.vue'
import { standardSpec } from './mappingDraft.mjs'
const props = defineProps({ modelValue: { type: Array, required: true }, disabled: Boolean, title: { type: String, default: '初始商品授权' } })
const emit = defineEmits(['update:modelValue', 'denied'])
const error = ref(''), errorSummary = ref(null), facets = ref({})
let controller, sequence = 0, disposed = false, errorSequence = 0
async function showError(value) {
  const current = ++errorSequence
  error.value = value
  await nextTick()
  if (!disposed && current === errorSequence && error.value === value) errorSummary.value?.$el?.focus()
}
const { list, total, page, pageSize, loading, searchForm, appliedSearchForm, hasPendingSearch, fetchList, handleSearch, handlePageChange, handleSizeChange } = useListPage(async params => {
  const current = ++sequence
  controller?.abort(); controller = new AbortController(); list.value = []; total.value = 0; error.value = ''
  try {
    const result = await portalAdminApi.onboardingCatalog(params, controller.signal)
    if (disposed || current !== sequence) return { items: [], total: 0 }
    facets.value = result.facets || {}
    return result
  } catch (e) { if (!disposed && current === sequence) { if ([401, 403, 404].includes(e?.response?.status)) emit('denied', e.response.status); void showError(e?.response?.data?.message || '商品选项读取失败。') }; return { items: [], total: 0 } }
}, { searchForm: { models: [], color: '', length: '', weight: '', grade: '', color_type: '' } })
const filtered = computed(() => Object.values(appliedSearchForm.value).some(value => String(value ?? '').trim()))
function selected(id) { return props.modelValue.some(item => item.id === id) }
const MAX_SELECTED = 5000, BATCH = 100
const selectingAll = ref(false)
let selectAllController
function toggle(item, checked) {
  if (props.disabled) return
  if (checked && !selected(item.id)) {
    if (props.modelValue.length >= MAX_SELECTED) { void showError('最多选择 5000 个商品规格。'); return }
    emit('update:modelValue', [...props.modelValue, { ...item }])
  } else if (!checked) emit('update:modelValue', props.modelValue.filter(row => row.id !== item.id))
}
// Pages through every published item matching the applied filters, so the
// selection never depends on the visible page size.
async function selectAll() {
  if (props.disabled || selectingAll.value) return
  selectingAll.value = true; error.value = ''
  selectAllController?.abort(); selectAllController = new AbortController()
  const filters = { ...appliedSearchForm.value }, found = []
  try {
    for (let current = 1; ; current++) {
      const result = await portalAdminApi.onboardingCatalog({ ...filters, page: current, page_size: BATCH }, selectAllController.signal)
      if (disposed) return
      found.push(...result.items)
      if (found.length > MAX_SELECTED) { void showError(`匹配商品超过 ${MAX_SELECTED} 个，请先缩小筛选范围。`); return }
      if (!result.items.length || found.length >= result.total) break
    }
    const known = new Set(props.modelValue.map(item => item.id))
    const merged = [...props.modelValue, ...found.filter(item => !known.has(item.id)).map(item => ({ ...item }))]
    if (merged.length > MAX_SELECTED) { void showError(`合并后超过 ${MAX_SELECTED} 个商品规格，请先缩小筛选范围。`); return }
    emit('update:modelValue', merged)
  } catch (e) {
    if (disposed || e?.name === 'CanceledError') return
    if ([401, 403, 404].includes(e?.response?.status)) emit('denied', e.response.status)
    void showError(e?.response?.data?.message || '全选商品读取失败，未修改已选内容。')
  } finally { if (!disposed) selectingAll.value = false }
}
function clearAll() { if (!props.disabled && !selectingAll.value) emit('update:modelValue', []) }
onBeforeUnmount(() => { disposed = true; sequence++; errorSequence++; controller?.abort(); selectAllController?.abort() })
</script>

<template>
  <section class="catalog-picker" :aria-busy="loading || undefined">
    <h3>{{ title }} · 已选 {{ modelValue.length }} 项</h3>
    <p>仅选择已发布的标准规格。客户不会自动获得整个目录，已下架的历史授权只能保留或移除。</p>
    <div class="picker-search"><PortalProductFilters class="picker-filters" :filters="searchForm" :facets="facets" :disabled="disabled" @submit="handleSearch" /><GlassButton :disabled="disabled || loading" @click="handleSearch">搜索商品</GlassButton><GlassButton :disabled="disabled || loading" @click="fetchList">刷新商品</GlassButton></div>
    <div class="picker-bulk"><GlassButton variant="primary" :loading="selectingAll" :disabled="disabled || loading || hasPendingSearch || !total" @click="selectAll">{{ filtered ? `全选筛选结果（${total}）` : `全选全部商品（${total}）` }}</GlassButton><GlassButton :disabled="disabled || selectingAll || !modelValue.length" @click="clearAll">清空已选</GlassButton><span>{{ hasPendingSearch ? '筛选条件已修改，请先点「搜索商品」再全选。' : '全选会按当前筛选结果选中所有已发布商品，不限于当前页。' }}</span></div>
    <p v-if="loading" role="status">正在读取可授权商品…</p>
    <el-alert v-if="error" ref="errorSummary" tabindex="-1" :title="error" type="error" :closable="false" />
    <el-table :scrollbar-tabindex="0" v-loading="loading" :data="list" border class="list-table" v-sticky-scrollbar><template #empty><el-empty :image-size="72" description="没有匹配的已发布商品，请先完成站点商品配置" /></template>
      <el-table-column label="授权" min-width="80"><template #default="{ row }"><el-checkbox :model-value="selected(row.id)" :disabled="disabled" :aria-label="`授权 ${row.model_name} ${row.color_name} ${row.id}`" @change="value => toggle(row, value)" /></template></el-table-column>
      <el-table-column prop="model_name" label="标准型号" min-width="150" /><el-table-column prop="color_name" label="标准颜色" min-width="130" />
      <el-table-column label="规格" min-width="200"><template #default="{ row }">{{ standardSpec(row, row.sale_unit) || '—' }}</template></el-table-column>
    </el-table>
    <el-pagination :disabled="disabled" :current-page="page" :page-size="pageSize" :total="total" :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next" @current-change="handlePageChange" @size-change="handleSizeChange" />
    <details v-if="modelValue.length"><summary>查看已选规格（{{ modelValue.length }}）</summary><div class="selected-items"><el-tag v-for="item in modelValue" :key="item.id"><span class="selected-label">{{ [`${item.model_name} / ${item.color_name}`, item.length, item.weight, item.sale_unit].filter(Boolean).join(' · ') }}{{ item.status && item.status !== 'published' ? ' · 已下架' : '' }}</span><button type="button" class="selected-remove" :disabled="disabled" :aria-label="`移除授权规格 ${item.model_name} ${item.color_name} ${item.id}`" @click="toggle(item, false)"><span aria-hidden="true">×</span></button></el-tag></div></details>
  </section>
</template>

<style scoped>
.picker-search { display: flex; gap: 8px; margin: 12px 0; flex-wrap: wrap; }
.picker-filters { flex: 1 1 100%; }
.picker-bulk { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0 0 12px; }
.picker-bulk span { color: var(--text-secondary); font-size: 13px; }
.el-alert { margin-bottom: 12px; }
.el-alert:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.el-pagination { padding: 12px 0; overflow-x: auto; }
.selected-items { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.el-tag { height: auto; max-width: 100%; white-space: normal; padding: 6px 10px; }
:deep(.selected-items .el-tag__content) { display: flex; align-items: flex-start; gap: 8px; min-width: 0; white-space: normal; overflow-wrap: anywhere; }
.selected-label { min-width: 0; overflow-wrap: anywhere; }
.selected-remove { flex-shrink: 0; padding: 2px 6px; border: 1px solid var(--border-color); border-radius: 4px; background: transparent; color: var(--text-secondary); cursor: pointer; }
.selected-remove:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.selected-remove:disabled { cursor: default; opacity: 0.5; }
:deep(.list-table .cell) { white-space: normal !important; overflow-wrap: anywhere; word-break: normal; }
p { color: var(--text-secondary); }
</style>
