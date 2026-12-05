<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { formatBeijingDate } from '@/utils/datetime'
import { groupLabel } from './catalogAccessDraft.mjs'
import { displayedPercentage, effective, money, percentText, PRICE_REASONS, priceComparison, priceReason, relative, specific } from './priceWorkbench.mjs'

const props = defineProps({
  rows: { type: Array, required: true },
  draft: { type: Map, required: true },
  selected: { type: Set, required: true },
  invalid: { type: Map, required: true },
  pending: { type: Map, required: true },
  editable: Boolean, frozen: Boolean, hasRule: Boolean, badRule: Boolean,
  mixed: Boolean, resetKey: String, changedTab: Boolean,
})
const emit = defineEmits(['edit', 'commit', 'select', 'clear', 'revert', 'recalculate'])
const size = ref(50), page = ref(1), sort = ref(null)
const sortColumns = { price: '客户单价 USD', rate: '相对标准价', standard: '标准价' }
const sorted = computed(() => {
  if (!sort.value) return props.rows
  const key = {
    price: row => effective(row, props.draft),
    rate: row => relative(effective(row, props.draft), row.standard_price),
    standard: row => row.standard_price,
  }[sort.value.column]
  return props.rows.map(row => [row, key(row)]).sort(([, a], [, b]) =>
    a == null ? (b == null ? 0 : 1) : b == null ? -1 : (Number(a) - Number(b)) * sort.value.direction
  ).map(([row]) => row)
})
const pages = computed(() => Math.max(1, Math.ceil(sorted.value.length / size.value)))
const shown = computed(() => sorted.value.slice((page.value - 1) * size.value, page.value * size.value))
const rendered = computed(() => shown.value.map(row => ({
  row, comparison: priceComparison(row, props.draft), percentage: displayedPercentage(row, props.draft),
  reason: priceReason(row, props.draft),
})))
const allSelected = computed(() => Boolean(shown.value.length && shown.value.every(row => props.selected.has(row.id))))
const someSelected = computed(() => shown.value.some(row => props.selected.has(row.id)) && !allSelected.value)
watch(() => props.resetKey, () => { page.value = 1 })
watch(pages, value => { page.value = Math.min(page.value, value) })
function toggleSort(column) {
  const previous = sort.value
  sort.value = previous?.column === column
    ? previous.direction === 1 ? { column, direction: -1 } : null
    : { column, direction: 1 }
  page.value = 1
}
async function focusPrice(id) {
  const index = sorted.value.findIndex(row => row.id === id)
  if (index < 0) return
  page.value = Math.floor(index / size.value) + 1
  await nextTick()
  document.getElementById(`customer-unit-price-${id}`)?.focus()
}
defineExpose({ focusPrice })

function movement(comparison) {
  const delta = Math.abs(relative(comparison.after, comparison.before))
  return `${comparison.direction > 0 ? '↑' : '↓'} ${delta ? `${delta}%` : '不足 0.1%'}`
}
const label = row => [row.model_name, row.color_name, row.length, row.weight].filter(Boolean).join(' ')
function status(row, comparison) {
  if (props.draft.has(row.id)) {
    if (!comparison.priceChanged) return '待同步比例'
    return specific(row, props.draft) == null ? '待清除' : '待改价'
  }
  if (row.unit_price != null) return '专属价'
  if (props.hasRule) return props.badRule ? '客户规则（需核对）' : '客户规则'
  if (row.quote_reason) return null
  return props.mixed && row.quote_amount != null ? '按标准价 · 未设' : '标准价'
}
</script>

<template>
  <div v-if="rows.length" class="price-table-scroll" tabindex="0" aria-label="商品价格表格">
    <table class="price-table">
      <colgroup>
        <col v-if="editable" class="tick-col" /><col class="product-col" /><col class="price-col" />
        <col class="rate-col" /><col class="standard-col" /><col class="status-col" /><col class="date-col" />
        <col v-if="editable" class="action-col" />
      </colgroup>
      <thead><tr>
        <th v-if="editable" scope="col">
          <input type="checkbox" :checked="allSelected" :indeterminate.prop="someSelected" :disabled="frozen"
            aria-label="选择本页" @change="emit('select', shown, $event.target.checked)" />
        </th>
        <th scope="col">商品</th>
        <th v-for="(title, column) in sortColumns" :key="column" scope="col"
          :aria-sort="sort?.column === column ? sort.direction > 0 ? 'ascending' : 'descending' : 'none'">
          <button type="button" class="sort-price" @click="toggleSort(column)">{{ title }}<span v-if="sort?.column === column" aria-hidden="true">{{ sort.direction > 0 ? ' ↑' : ' ↓' }}</span></button>
        </th>
        <th scope="col">定价</th><th scope="col">专属价设于</th><th v-if="editable" scope="col">操作</th>
      </tr></thead>
      <tbody>
        <tr v-for="{ row, comparison, percentage, reason } in rendered" :key="row.id" :class="{ selected: selected.has(row.id) }">
          <td v-if="editable"><input type="checkbox" :aria-label="`选择 ${label(row)}`" :checked="selected.has(row.id)"
            :disabled="frozen" @change="emit('select', [row], $event.target.checked)" /></td>
          <td class="product-cell">
            <strong>{{ row.model_name }}</strong>
            <small>{{ [groupLabel(row), row.color_name, row.length && `${row.length} 寸`, row.weight, row.sale_unit].filter(Boolean).join(' · ') }}</small>
          </td>
          <td class="num">
            <input v-if="editable" :id="`customer-unit-price-${row.id}`" type="text" class="price-input" inputmode="decimal"
              :class="{ changed: draft.has(row.id) }" :disabled="frozen" :aria-label="`${label(row)} 客户单价`"
              :aria-invalid="invalid.has(row.id) || undefined" :aria-describedby="invalid.has(row.id) ? `price-error-${row.id}` : undefined"
              :value="pending.get(row.id) ?? invalid.get(row.id)?.raw ?? (specific(row, draft) == null ? '' : money(specific(row, draft)))"
              :placeholder="row.default_amount == null ? '无法报价' : `${row.default_source === 'rule' ? '规则' : '标准'} ${money(row.default_amount)}`"
              @input="emit('edit', row, $event.target.value)" @blur="emit('commit', row)" @keydown.enter.prevent="$event.target.blur()" />
            <strong v-else>{{ comparison.after == null ? '无法报价' : money(comparison.after) }}</strong>
            <small v-if="invalid.has(row.id)" :id="`price-error-${row.id}`" class="danger">{{ invalid.get(row.id).reason }}</small>
            <small v-else-if="draft.has(row.id) && comparison.direction"><s>{{ money(comparison.before) }}</s> {{ movement(comparison) }}</small>
            <small v-if="reason" class="danger">{{ editable ? '无法报价 · ' : '' }}{{ PRICE_REASONS[reason] }}</small>
          </td>
          <td class="num">{{ percentText(relative(comparison.after, row.standard_price)) }}<small v-if="comparison.below" class="warning">低于标准价</small></td>
          <td class="num">{{ money(row.standard_price) }}</td>
          <td>
            <span v-if="status(row, comparison)" class="state-pill" :class="{ changed: draft.has(row.id) }">{{ status(row, comparison) }}</span>
            <small v-if="reason" class="danger">无法报价</small>
            <small v-if="percentage" :title="`设价时标准价 USD ${money(percentage.applied_standard)}`">
              {{ percentage.mode === 'standard' ? '按标准价' : '按当时现价' }} {{ percentText(Number(percentage.percent)) }}
            </small>
            <small v-if="row.percentage_drift && !draft.has(row.id)" class="warning">
              已偏离设定比例<template v-if="row.recalculated_price == null"> · 重算结果超出单价范围</template>
            </small>
            <small v-if="row.status !== 'published'" class="warning">已下架</small>
          </td>
          <td><small>{{ comparison.priceChanged ? (specific(row, draft) == null ? '保存后清空' : '保存后记录') : row.unit_price_set_at ? formatBeijingDate(row.unit_price_set_at, { fallback: '—' }) : row.unit_price ? '历史未记录' : '—' }}</small></td>
          <td v-if="editable">
            <GlassButton v-if="draft.has(row.id) || invalid.has(row.id)" variant="link" :disabled="frozen" @click="emit('revert', row)">撤销</GlassButton>
            <template v-else>
              <GlassButton v-if="row.percentage_drift && row.recalculated_price != null" variant="link" :disabled="frozen"
                @click="emit('recalculate', row)">按原比例重算</GlassButton>
              <GlassButton v-if="row.unit_price != null" variant="link" :disabled="frozen" @click="emit('clear', row)">清除专属价</GlassButton>
            </template>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
  <el-empty v-else :image-size="52" :description="changedTab ? '本次还没有改动' : '没有符合条件的商品'" />
  <div v-if="rows.length" class="price-page">
    <span>共 {{ rows.length }} 个</span>
    <select v-model.number="size" aria-label="每页条数" @change="page = 1"><option v-for="count in [20, 50, 100]" :key="count">{{ count }}</option></select>
    <GlassButton :disabled="page <= 1" aria-label="上一页" @click="page--">‹</GlassButton>
    <span>{{ page }} / {{ pages }}</span>
    <GlassButton :disabled="page >= pages" aria-label="下一页" @click="page++">›</GlassButton>
  </div>
</template>

<style scoped>
.price-table-scroll { min-height: 210px; flex: 1 0 210px; max-width: 100%; overflow: auto; border: 1px solid var(--border-color); border-radius: var(--card-radius); }
.price-table { width: 100%; min-width: 895px; table-layout: fixed; border-collapse: separate; border-spacing: 0; font-size: 13px; }
.tick-col { width: 36px; }.product-col { width: 208px; }.price-col { width: 152px; }.rate-col { width: 114px; }.standard-col { width: 84px; }.status-col { width: 128px; }.date-col { width: 105px; }.action-col { width: 108px; }
th, td { padding: 8px 9px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--border-color); background: var(--card-bg); }
th { position: sticky; top: 0; z-index: 1; background: var(--table-head-bg, var(--card-bg)); color: var(--text-secondary); white-space: nowrap; }
td:last-child { overflow-wrap: anywhere; }
.selected td { background: var(--color-primary-light); }
.product-cell { overflow-wrap: anywhere; }
small { display: block; font-size: 12px; color: var(--text-secondary); line-height: 1.4; margin-top: 3px; }
.num { font-variant-numeric: tabular-nums; }
.sort-price { color: inherit; background: transparent; border: 0; padding: 0; font: inherit; cursor: pointer; }
.price-input { box-sizing: border-box; width: 100%; min-width: 0; height: 33px; padding: 4px 7px; border: 1px solid var(--border-color); border-radius: 7px; background: var(--card-bg); color: var(--text-primary); font: inherit; }
.price-input.changed { border-color: var(--color-primary); background: var(--color-primary-light); }
.price-input[aria-invalid="true"] { border-color: var(--color-danger-text); }
input[type="checkbox"] { accent-color: var(--color-primary); }
.state-pill { display: inline-block; padding: 1px 7px; border-radius: 10px; color: var(--text-secondary); background: var(--row-hover); }
.state-pill.changed { color: var(--color-primary-text); background: var(--color-primary-light); }
.warning { color: var(--color-warning-text); }.danger { color: var(--color-danger-text); }
.price-page { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 8px; color: var(--text-secondary); font-size: 12px; }
.price-page select { background: var(--card-bg); color: var(--text-primary); border: 1px solid var(--border-color); border-radius: 6px; padding: 3px; }
@media (max-width: 760px) {
  .price-table { width: 808px; min-width: 808px; }
  .tick-col { width: 32px; }.product-col { width: 134px; }.price-col { width: 134px; }
  th, td { padding: 7px 6px; }
  .price-input { font-size: 16px; }
}
</style>
