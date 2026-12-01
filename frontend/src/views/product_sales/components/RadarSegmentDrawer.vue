<!--
  大区 / 国家 / 渠道偏好排行下钻抽屉：
  点击任意大区、国家或渠道卡片打开，支持抽屉内切换 颜色 / 规格 / 尺寸 / 全部 SKU，
  展示销量、区域占比、偏好倍数（Lift）、环比涨跌与现货灯；点击任一行可继续查看单款 12 个月走势。
-->
<template>
  <DetailDrawer :model-value="segment.visible" :title="drawerTitle" :width="920" :loading="false" @update:model-value="$emit('update:visible', $event)">
    <ListPageStatus v-if="segment.error" :error="segment.error" :loading="segment.loading" :has-data="!!segment.data" :paged="false" @retry="$emit('retry')" />

    <div v-if="segment.loading && !segment.data" class="seg-skeleton" aria-busy="true">
      <div class="sk-line sk-w-60" />
      <div class="sk-line" />
      <div v-for="n in 6" :key="n" class="sk-line sk-row" />
    </div>

    <div v-else-if="segment.data" class="seg-body" :class="{ 'is-busy': segment.loading }">
      <div class="seg-summary">
        <span>{{ segment.data.grade_label }} · 近 {{ segment.data.window.days }} 天 <b>{{ kg(segment.data.summary.kg) }}</b>（占全盘 {{ pct(segment.data.summary.share_of_total) }}）</span>
        <span v-if="segment.data.summary.growth !== null" :class="deltaClass(segment.data.summary.delta_kg)">
          较上期 {{ deltaText(segment.data.summary.delta_kg) }}（{{ pctSigned(segment.data.summary.growth) }}）
        </span>
        <span v-if="segment.data.summary.my_kg !== null">
          {{ segment.data.share_scope.label }}占 <b>{{ pct(segment.data.summary.my_share) }}</b>（{{ kg(segment.data.summary.my_kg) }}）
        </span>
      </div>

      <div class="seg-toolbar">
        <SegmentedControl
          :model-value="segment.dim"
          :options="DIM_TABS"
          size="sm"
          aria-label="下钻维度"
          @change="$emit('change-dim', $event)"
        />
        <el-input v-model="keyword" clearable placeholder="搜索关键词" class="seg-search" @input="page = 1" />
      </div>

      <el-table
        v-sticky-scrollbar
        :data="pagedRows"
        row-key="key"
        border
        class="list-table seg-table"
        row-class-name="rank-row"
        :default-sort="{ prop: 'kg', order: 'descending' }"
        @sort-change="onSort"
        @row-click="row => $emit('open-item', row, sortedRows)"
      >
        <template #empty><p class="empty-tip">{{ keyword ? '没有匹配项' : '该细分下暂无可统计的销量' }}</p></template>

        <el-table-column prop="rank" label="排名" min-width="76" sortable="custom">
          <template #default="{ row }"><span class="rank">{{ row.rank ?? '—' }}</span></template>
        </el-table-column>
        <el-table-column
          v-for="d in segment.data.dims"
          :key="d"
          :prop="`dim:${d}`"
          :label="segment.data.dim_labels[d]"
          :min-width="d === 'spec' ? 170 : d === 'color' ? 116 : 76"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="{ row }">{{ row.values[d] }}</template>
        </el-table-column>
        <el-table-column prop="kg" label="销量 kg" min-width="96" align="right" sortable="custom">
          <template #default="{ row }">{{ num(row.kg, 1) }}</template>
        </el-table-column>
        <el-table-column prop="segment_share" label="内部占比" min-width="92" align="right" sortable="custom">
          <template #default="{ row }">{{ pct(row.segment_share) }}</template>
        </el-table-column>
        <el-table-column prop="lift" label="偏好倍数" min-width="102" align="right" sortable="custom">
          <template #default="{ row }">
            <span v-if="row.lift !== null" class="lift-badge" :class="{ 'is-strong': row.lift >= 1.25 }">{{ row.lift }}×</span>
            <span v-else class="is-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="delta_kg" label="环比变化" min-width="112" align="right" sortable="custom">
          <template #default="{ row }"><span :class="deltaClass(row.delta_kg)">{{ deltaText(row.delta_kg) }}</span></template>
        </el-table-column>
        <el-table-column v-if="segment.data.summary.my_kg !== null && !segment.data.only_mine" prop="my_share" :label="`${segment.data.share_scope.label}占`" min-width="82" align="right" sortable="custom">
          <template #default="{ row }">{{ row.my_share === null ? '—' : pct(row.my_share) }}</template>
        </el-table-column>
        <el-table-column :sortable="false" label="现货" min-width="72">
          <template #default="{ row }">
            <span v-if="row.stock_light && row.stock_light !== 'unknown'" class="light-tag" :class="`light-tag--${row.stock_light}`">{{ LIGHT_LABELS[row.stock_light] }}</span>
            <span v-else class="is-muted">—</span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-if="sortedRows.length > 20"
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[20, 50, 100]"
        :total="sortedRows.length"
        layout="total, sizes, prev, pager, next"
        class="seg-pager"
        @size-change="page = 1"
      />
    </div>
  </DetailDrawer>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

import { formatMoney } from '@/utils/money'
import SegmentedControl from './SegmentedControl.vue'

const DIM_TABS = [
  { value: 'color', label: '颜色' },
  { value: 'spec', label: '规格' },
  { value: 'size', label: '尺寸' },
  { value: 'sku', label: '全部 SKU' },
]
const LIGHT_LABELS = { ok: '充足', tight: '偏紧', shortage: '紧缺' }

const props = defineProps({
  segment: { type: Object, required: true },
})
defineEmits(['update:visible', 'change-dim', 'retry', 'open-item'])

const keyword = ref('')
const page = ref(1)
const pageSize = ref(20)
const sortProp = ref('kg')
const sortOrder = ref('descending')

const drawerTitle = computed(() => {
  const label = props.segment.data?.segment_label || props.segment.label || '细分市场'
  return `${label} · 偏好排行明细`
})

const num = (v, d) => formatMoney(v, d)
const kg = v => `${formatMoney(v, 1)} kg`
const pct = v => `${formatMoney((Number(v) || 0) * 100, 0)}%`
const pctSigned = v => `${v > 0 ? '+' : ''}${formatMoney(v * 100, 0)}%`
const deltaText = v => `${v > 0 ? '+' : ''}${formatMoney(v, 1)} kg`
const deltaClass = v => (!props.segment.data?.comparable ? 'is-ref' : v > 0 ? 'is-up' : v < 0 ? 'is-down' : '')

const sortedRows = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const rows = (props.segment.data?.rows || []).filter(r => !kw || r.key.toLowerCase().includes(kw))
  if (!sortProp.value || !sortOrder.value) return rows
  const sign = sortOrder.value === 'ascending' ? 1 : -1
  if (sortProp.value.startsWith('dim:')) {
    const dim = sortProp.value.slice(4)
    return [...rows].sort((a, b) => String(a.values?.[dim] || '').localeCompare(String(b.values?.[dim] || ''), 'zh-CN', { numeric: true }) * sign)
  }
  return [...rows].sort((a, b) => {
    const l = a[sortProp.value]
    const r = b[sortProp.value]
    if (l === r) return 0
    if (l === null || l === undefined) return 1
    if (r === null || r === undefined) return -1
    return (l - r) * sign
  })
})
const pagedRows = computed(() => sortedRows.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))

function onSort({ prop, order }) {
  sortProp.value = order ? prop : 'kg'
  sortOrder.value = order || 'descending'
  page.value = 1
}

watch(() => [props.segment.value, props.segment.dim, props.segment.visible], () => {
  page.value = 1
  if (!props.segment.visible) keyword.value = ''
})
</script>

<style scoped>
.seg-body { display: flex; flex-direction: column; gap: 12px; transition: opacity var(--motion-fast) var(--ease-out-strong); }
.seg-body.is-busy { opacity: 0.55; transition-delay: 120ms; pointer-events: none; }
.seg-summary { display: flex; flex-wrap: wrap; gap: 6px 14px; padding: 10px 12px; border-radius: 10px; background: var(--toolbar-bg); border: 1px solid var(--border-color); font-size: 13px; color: var(--text-secondary); font-variant-numeric: tabular-nums; }
.seg-summary b { color: var(--text-primary); }
.seg-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
.seg-search { width: 200px; }
.seg-table { width: 100%; font-variant-numeric: tabular-nums; }
.seg-table :deep(.rank-row) { cursor: pointer; }
.rank { font-weight: 600; }
.lift-badge { padding: 1px 7px; border-radius: 999px; background: var(--tag-neutral-bg); color: var(--tag-neutral-text); font-size: 12px; font-weight: 600; }
.lift-badge.is-strong { background: var(--tag-gold-bg); color: var(--tag-gold-text); }
.light-tag { padding: 1px 6px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.light-tag--ok { background: var(--tag-success-bg); color: var(--tag-success-text); }
.light-tag--tight { background: var(--tag-warning-bg); color: var(--tag-warning-text); }
.light-tag--shortage { background: var(--tag-danger-bg); color: var(--tag-danger-text); }
.is-up { color: var(--color-success-text); }
.is-down { color: var(--color-danger); }
.is-ref, .is-muted { color: var(--text-secondary); }
.empty-tip { margin: 20px 0; color: var(--text-secondary); font-size: 13px; }
.seg-pager { justify-content: flex-end; }
.seg-skeleton { display: flex; flex-direction: column; gap: 12px; padding: 6px 0; }
.sk-line { height: 16px; border-radius: 6px; background: var(--border-color); opacity: 0.5; animation: seg-pulse 1.4s ease-in-out infinite; }
.sk-w-60 { width: 60%; }
.sk-row { height: 34px; }
@keyframes seg-pulse { 0%, 100% { opacity: 0.35; } 50% { opacity: 0.7; } }
@media (prefers-reduced-motion: reduce) {
  .seg-body.is-busy { transition-delay: 0ms; }
  .sk-line { animation: none; opacity: 0.45; }
}
</style>
