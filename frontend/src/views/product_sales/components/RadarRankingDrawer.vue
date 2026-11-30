<!--
  下沉的完整排行抽屉：主页面保持结论驾驶舱的简洁，需要搜索、全列排序或翻阅长列表时按需打开。
-->
<template>
  <DetailDrawer :model-value="visible" :title="`${dimTitle} · 完整销量排行`" :width="960" :loading="false" @update:model-value="$emit('update:visible', $event)">
    <div class="rd-toolbar">
      <div class="quick-pills" role="group" aria-label="快捷筛选">
        <button
          v-for="qf in visibleQuickFilters"
          :key="qf.value"
          type="button"
          class="quick-pill"
          :class="{ 'is-active': table.quickFilter === qf.value }"
          :aria-pressed="table.quickFilter === qf.value"
          @click="setFilter(qf.value)"
        >
          {{ qf.label }}<small v-if="qf.value !== 'all'">{{ quickFilterCounts[qf.value] }}</small>
        </button>
      </div>
      <el-input v-model="table.keyword" clearable placeholder="搜索规格 / 颜色 / 尺寸" class="rd-search" @input="table.page = 1" />
    </div>

    <el-table
      v-sticky-scrollbar
      :data="pagedRows"
      row-key="key"
      border
      class="list-table rd-table"
      row-class-name="rank-row"
      :default-sort="{ prop: 'kg', order: 'descending' }"
      @sort-change="$emit('sort', $event)"
      @row-click="row => $emit('open-item', row, filteredRows)"
    >
      <template #empty>
        <div class="rd-empty">
          <p>{{ hasFilter ? '当前筛选条件下没有匹配项' : '本期暂无可展示的数据' }}</p>
          <GlassButton v-if="hasFilter" @click="$emit('reset')">清除筛选</GlassButton>
        </div>
      </template>

      <el-table-column prop="rank" label="排名" min-width="92" sortable="custom">
        <template #default="{ row }"><span class="rank">{{ row.rank ?? '—' }}</span><small class="rank-move">{{ rankMove(row) }}</small></template>
      </el-table-column>
      <el-table-column
        v-for="d in dims"
        :key="d"
        :prop="`dim:${d}`"
        :label="dimLabels[d]"
        :min-width="d === 'spec' ? 180 : d === 'color' ? 120 : 80"
        sortable="custom"
        show-overflow-tooltip
      >
        <template #default="{ row }">{{ row.values[d] }}</template>
      </el-table-column>
      <el-table-column prop="kg" label="本期 kg" min-width="104" align="right" sortable="custom"><template #default="{ row }">{{ num(row.kg, 1) }}</template></el-table-column>
      <el-table-column prop="quantity" label="件数" min-width="84" align="right" sortable="custom"><template #default="{ row }">{{ count(row.quantity) }}</template></el-table-column>
      <el-table-column prop="delta_kg" label="变化" min-width="120" align="right" sortable="custom"><template #default="{ row }"><span :class="deltaClass(row.delta_kg)">{{ deltaText(row.delta_kg) }}</span></template></el-table-column>
      <el-table-column prop="growth" label="增长" min-width="88" align="right" sortable="custom"><template #default="{ row }"><span :class="deltaClass(row.delta_kg)">{{ growthText(row) }}</span></template></el-table-column>
      <el-table-column v-if="showMyShare" prop="my_share" :label="`${shareLabel}占`" min-width="84" align="right" sortable="custom">
        <template #default="{ row }">{{ row.my_share === null ? '—' : percent(row.my_share) }}</template>
      </el-table-column>
      <el-table-column :sortable="false" label="现货" min-width="74">
        <template #default="{ row }">
          <span v-if="row.stock_light && row.stock_light !== 'unknown'" class="light-tag" :class="`light-tag--${row.stock_light}`">{{ LIGHT_LABELS[row.stock_light] }}</span>
          <span v-else class="is-muted">—</span>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-if="filteredRows.length > 20"
      v-model:current-page="table.page"
      v-model:page-size="table.pageSize"
      :page-sizes="[20, 50, 100]"
      :total="filteredRows.length"
      layout="total, sizes, prev, pager, next"
      class="rd-pager"
      @size-change="table.page = 1"
    />
  </DetailDrawer>
</template>

<script setup>
import { computed } from 'vue'

import { formatMoney } from '@/utils/money'
import { QUICK_FILTERS, isNewAppearance } from '../composables/useProductRadar'

const LIGHT_LABELS = { ok: '充足', tight: '偏紧', shortage: '紧缺' }

const props = defineProps({
  visible: { type: Boolean, default: false },
  dimTitle: { type: String, default: '' },
  dims: { type: Array, default: () => [] },
  dimLabels: { type: Object, default: () => ({}) },
  table: { type: Object, required: true },
  quickFilterCounts: { type: Object, required: true },
  filteredRows: { type: Array, default: () => [] },
  pagedRows: { type: Array, default: () => [] },
  comparable: { type: Boolean, default: true },
  showMyShare: { type: Boolean, default: false },
  onlyMine: { type: Boolean, default: false },
  shareLabel: { type: String, default: '我' },
})
defineEmits(['update:visible', 'sort', 'reset', 'open-item'])

const num = (v, d) => formatMoney(v, d)
const count = v => formatMoney(v, 0)
const percent = v => `${formatMoney((Number(v) || 0) * 100, 0)}%`
const deltaText = v => `${v > 0 ? '+' : ''}${formatMoney(v, 1)} kg`
const deltaClass = v => (!props.comparable ? 'is-ref' : v > 0 ? 'is-up' : v < 0 ? 'is-down' : '')
const growthText = row => {
  if (row.growth === null || row.growth === undefined) return isNewAppearance(row) ? '新出现' : '—'
  return `${row.growth > 0 ? '+' : ''}${formatMoney(row.growth * 100, 0)}%`
}
const rankMove = row => {
  if (!row.rank) return '本期无'
  if (!row.prev_rank) return '新'
  const diff = row.prev_rank - row.rank
  return diff > 0 ? `↑${diff}` : diff < 0 ? `↓${-diff}` : '—'
}

const visibleQuickFilters = computed(() => QUICK_FILTERS.filter(f => f.value !== 'opportunity' || (props.showMyShare && !props.onlyMine)))
const hasFilter = computed(() => Boolean(props.table.keyword.trim() || props.table.quickFilter !== 'all'))
function setFilter(val) {
  props.table.quickFilter = props.table.quickFilter === val && val !== 'all' ? 'all' : val
  props.table.page = 1
}
</script>

<style scoped>
.rd-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
.quick-pills { display: inline-flex; flex-wrap: wrap; gap: 6px; }
.quick-pill { display: inline-flex; align-items: center; gap: 4px; height: 28px; padding: 0 10px; border: 1px solid var(--border-color); border-radius: 999px; background: var(--card-bg); color: var(--text-secondary); font-size: 12px; cursor: pointer; font-variant-numeric: tabular-nums; transition: background-color var(--motion-fast) ease, border-color var(--motion-fast) ease, color var(--motion-fast) ease; }
.quick-pill small { color: var(--text-muted); font-size: 11px; }
.quick-pill.is-active { border-color: var(--tag-gold-border); background: var(--tag-gold-bg); color: var(--tag-gold-text); font-weight: 600; }
.rd-search { width: 220px; }
.rd-table { width: 100%; font-variant-numeric: tabular-nums; }
.rd-table :deep(.rank-row) { cursor: pointer; }
.rank { font-weight: 600; }
.rank-move { margin-left: 6px; color: var(--text-muted); font-size: 11px; }
.is-up { color: var(--color-success-text); }
.is-down { color: var(--color-danger); }
.is-ref, .is-muted { color: var(--text-secondary); }
.light-tag { padding: 1px 6px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.light-tag--ok { background: var(--tag-success-bg); color: var(--tag-success-text); }
.light-tag--tight { background: var(--tag-warning-bg); color: var(--tag-warning-text); }
.light-tag--shortage { background: var(--tag-danger-bg); color: var(--tag-danger-text); }
.rd-empty { display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 24px 0; color: var(--text-secondary); }
.rd-empty p { margin: 0; }
.rd-pager { justify-content: flex-end; margin-top: 12px; }
</style>
