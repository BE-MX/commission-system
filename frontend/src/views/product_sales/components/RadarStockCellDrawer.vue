<!--
  备货分层矩阵（按销量 × 稳定性）单格下钻抽屉：
  点击任意分层格子查看该分类下全部 SKU 的销量、可用库存、生产在途、可售天数与周转明细。
-->
<template>
  <DetailDrawer :model-value="stockCell.visible" :title="drawerTitle" :width="980" :loading="false" @update:model-value="$emit('update:visible', $event)">
    <ListPageStatus v-if="stockCell.error" :error="stockCell.error" :loading="stockCell.loading" :has-data="!!stockCell.data" :paged="false" @retry="$emit('retry')" />

    <div v-if="stockCell.loading && !stockCell.data" class="sc-skeleton" aria-busy="true">
      <div class="sk-line sk-w-70" />
      <div v-for="n in 6" :key="n" class="sk-line sk-row" />
    </div>

    <div v-else-if="stockCell.data" class="sc-body" :class="{ 'is-busy': stockCell.loading }">
      <div class="sc-banner" :class="`sc-banner--${meta.tone}`">
        <strong>{{ meta.title }}（{{ stockCell.data.cell }}）· {{ meta.action }}</strong>
        <p>{{ meta.desc }}</p>
      </div>

      <div class="sc-toolbar">
        <div class="sc-stats">
          <span>共 <b>{{ stockCell.data.total }}</b> 款</span>
          <span>近 {{ stockCell.data.window.days }} 天售 <b>{{ kg(stockCell.data.total_sales_kg) }}</b></span>
          <span>可用 <b>{{ count(stockCell.data.total_enable_qty) }}</b> 件</span>
          <span>在途 <b>{{ count(stockCell.data.total_in_transit_qty) }}</b> 件</span>
        </div>
        <div class="sc-actions">
          <el-input v-model="keyword" clearable placeholder="搜索规格 / 颜色 / 尺寸" class="sc-search" @input="page = 1" />
          <GlassButton variant="secondary" left-icon="Box" @click="$emit('go-stock')">去销量备货一览</GlassButton>
        </div>
      </div>

      <el-table
        v-sticky-scrollbar
        :data="pagedItems"
        row-key="key"
        border
        class="list-table sc-table"
        row-class-name="rank-row"
        :default-sort="{ prop: 'sales_kg', order: 'descending' }"
        @sort-change="onSort"
        @row-click="row => $emit('open-item', row, sortedItems)"
      >
        <template #empty><p class="empty-tip">{{ keyword ? '没有匹配的 SKU' : '该分层当前暂无产品' }}</p></template>

        <el-table-column prop="grade_label" label="大类" min-width="82" sortable="custom" />
        <el-table-column prop="spec" label="规格" min-width="160" sortable="custom" show-overflow-tooltip />
        <el-table-column prop="color" label="颜色" min-width="104" sortable="custom" show-overflow-tooltip />
        <el-table-column prop="size" label="尺寸" min-width="72" sortable="custom" />
        <el-table-column prop="sales_kg" label="销量 kg" min-width="92" align="right" sortable="custom">
          <template #default="{ row }">{{ num(row.sales_kg, 1) }}</template>
        </el-table-column>
        <el-table-column prop="sales_qty" label="件数" min-width="78" align="right" sortable="custom">
          <template #default="{ row }">{{ count(row.sales_qty) }}</template>
        </el-table-column>
        <el-table-column prop="enable_count" label="可用库存" min-width="92" align="right" sortable="custom">
          <template #default="{ row }">{{ count(row.enable_count) }}</template>
        </el-table-column>
        <el-table-column prop="in_transit_qty" label="生产在途" min-width="92" align="right" sortable="custom">
          <template #default="{ row }">{{ count(row.in_transit_qty) }}</template>
        </el-table-column>
        <el-table-column prop="dos" label="可售天数" min-width="96" align="right" sortable="custom">
          <template #default="{ row }">
            <span v-if="row.dos !== null" :class="dosClass(row)">{{ row.dos }} 天</span>
            <span v-else class="is-muted">无动销</span>
          </template>
        </el-table-column>
        <el-table-column prop="annualized_turnover" label="年化周转" min-width="96" align="right" sortable="custom">
          <template #default="{ row }">
            <span v-if="row.sold_out" class="is-danger">已售罄</span>
            <span v-else-if="row.annualized_turnover !== null">{{ row.annualized_turnover }}×</span>
            <span v-else class="is-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="suggested_qty" label="建议补货" min-width="92" align="right" sortable="custom">
          <template #default="{ row }">
            <b v-if="row.suggested_qty > 0" class="is-danger">+{{ count(row.suggested_qty) }}</b>
            <span v-else class="is-muted">0</span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-if="sortedItems.length > 20"
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[20, 50, 100]"
        :total="sortedItems.length"
        layout="total, sizes, prev, pager, next"
        class="sc-pager"
        @size-change="page = 1"
      />
    </div>
  </DetailDrawer>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

import { formatMoney } from '@/utils/money'
import { STOCK_MATRIX_META } from '../composables/stockMatrixMeta'

const props = defineProps({
  stockCell: { type: Object, required: true },
})
defineEmits(['update:visible', 'retry', 'open-item', 'go-stock'])

const keyword = ref('')
const page = ref(1)
const pageSize = ref(20)
const sortProp = ref('sales_kg')
const sortOrder = ref('descending')

const meta = computed(() => STOCK_MATRIX_META[props.stockCell.cell] || { title: props.stockCell.cell, action: '', desc: '', tone: 'neutral' })
const drawerTitle = computed(() => `${meta.value.title}（${props.stockCell.cell || ''}）· 产品明细`)

const num = (v, d) => formatMoney(v, d)
const kg = v => `${formatMoney(v, 1)} kg`
const count = v => formatMoney(v, 0)
const dosClass = row => (row.dos < row.lead_time_days ? 'is-danger' : row.dos > 180 ? 'is-warn' : '')

const sortedItems = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const list = (props.stockCell.data?.items || []).filter(r => !kw || r.key.toLowerCase().includes(kw) || r.grade_label.toLowerCase().includes(kw))
  if (!sortProp.value || !sortOrder.value) return list
  const sign = sortOrder.value === 'ascending' ? 1 : -1
  if (['grade_label', 'spec', 'color', 'size'].includes(sortProp.value)) {
    return [...list].sort((a, b) => String(a[sortProp.value] || '').localeCompare(String(b[sortProp.value] || ''), 'zh-CN', { numeric: true }) * sign)
  }
  return [...list].sort((a, b) => {
    const l = a[sortProp.value]
    const r = b[sortProp.value]
    if (l === r) return 0
    if (l === null || l === undefined) return 1
    if (r === null || r === undefined) return -1
    return (l - r) * sign
  })
})
const pagedItems = computed(() => sortedItems.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))

function onSort({ prop, order }) {
  sortProp.value = order ? prop : 'sales_kg'
  sortOrder.value = order || 'descending'
  page.value = 1
}

watch(() => [props.stockCell.cell, props.stockCell.visible], () => {
  page.value = 1
  if (!props.stockCell.visible) keyword.value = ''
})
</script>

<style scoped>
.sc-body { display: flex; flex-direction: column; gap: 12px; transition: opacity var(--motion-fast) var(--ease-out-strong); }
.sc-body.is-busy { opacity: 0.55; transition-delay: 120ms; pointer-events: none; }
.sc-banner { padding: 10px 14px; border-radius: 10px; border: 1px solid var(--border-color); }
.sc-banner--gold { background: var(--tag-gold-bg); border-color: var(--tag-gold-border); }
.sc-banner--success { background: var(--tag-success-bg); border-color: var(--tag-success-border); }
.sc-banner--warn { background: var(--tag-warning-bg); border-color: var(--tag-warning-border); }
.sc-banner--neutral { background: var(--tag-neutral-bg); }
.sc-banner strong { font-family: var(--font-display); font-size: 14px; color: var(--text-primary); }
.sc-banner p { margin: 4px 0 0; font-size: 12px; color: var(--text-secondary); }

.sc-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
.sc-stats { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 13px; color: var(--text-secondary); font-variant-numeric: tabular-nums; }
.sc-stats b { color: var(--text-primary); }
.sc-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.sc-search { width: 200px; }
.sc-table { width: 100%; font-variant-numeric: tabular-nums; }
.sc-table :deep(.rank-row) { cursor: pointer; }
.is-danger { color: var(--color-danger); font-weight: 600; }
.is-warn { color: var(--tag-warning-text); font-weight: 600; }
.is-muted { color: var(--text-secondary); }
.empty-tip { margin: 20px 0; color: var(--text-secondary); font-size: 13px; }
.sc-pager { justify-content: flex-end; }
.sc-skeleton { display: flex; flex-direction: column; gap: 12px; padding: 6px 0; }
.sk-line { height: 16px; border-radius: 6px; background: var(--border-color); opacity: 0.5; animation: sc-pulse 1.4s ease-in-out infinite; }
.sk-w-70 { width: 70%; }
.sk-row { height: 34px; }
@keyframes sc-pulse { 0%, 100% { opacity: 0.35; } 50% { opacity: 0.7; } }
@media (prefers-reduced-motion: reduce) {
  .sc-body.is-busy { transition-delay: 0ms; }
  .sk-line { animation: none; opacity: 0.45; }
}
</style>
