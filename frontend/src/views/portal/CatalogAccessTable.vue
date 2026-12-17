<script setup>
import { computed, ref, watch } from 'vue'
import { sortTableRows } from '@/utils/tableSort'
import { CATALOG_ACCESS_STATUS } from './portalStatus'
import { CATALOG_GRADES, accessStatus, groupLabel } from './catalogAccessDraft.mjs'

const props = defineProps({
  rows: { type: Array, required: true },
  draft: { type: Map, required: true },
  selected: { type: Set, required: true },
  editable: Boolean,
  frozen: Boolean,
  resetKey: { type: String, required: true },
})
const emit = defineEmits(['select', 'change'])
const page = ref(1), pageSize = ref(50), order = ref({})
const sorted = computed(() => sortTableRows(props.rows, order.value.prop, order.value.order,
  order.value.prop === 'authorization' ? rowState : undefined))
const visible = computed(() => sorted.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const selectedOnPage = computed(() => visible.value.filter(row => props.selected.has(row.id)).length)
watch(() => props.resetKey, () => { page.value = 1 })
watch([() => props.rows.length, pageSize], () => {
  page.value = Math.min(page.value, Math.max(1, Math.ceil(props.rows.length / pageSize.value)))
})
function sort(ordering) {
  order.value = ordering
  page.value = 1
}
const rowState = item => accessStatus(item, props.draft)
const actions = { on: '取消授权', off: '授权', add: '撤销授权', remove: '保留',
  'remove-withdrawn': '保留', withdrawn: '取消授权' }
</script>

<template>
  <div class="catalog-table-wrap">
    <el-table :data="visible" row-key="id" border height="100%" class="list-table density-compact" v-sticky-scrollbar @sort-change="sort">
      <el-table-column v-if="editable" min-width="56" max-width="68" :sortable="false">
        <template #header>
          <el-checkbox :model-value="Boolean(visible.length && selectedOnPage === visible.length)"
            :indeterminate="selectedOnPage > 0 && selectedOnPage < visible.length" :disabled="frozen || !visible.length"
            aria-label="选择本页商品" @change="value => emit('select', visible, value)" />
        </template>
        <template #default="{ row }">
          <el-checkbox :model-value="selected.has(row.id)" :disabled="frozen" :aria-label="`选择 ${row.model_name} ${row.color_name}`"
            @change="value => emit('select', [row], value)" />
        </template>
      </el-table-column>
      <el-table-column prop="authorization" label="授权状态" min-width="166" sortable="custom">
        <template #default="{ row }"><StatusBadge :value="rowState(row)" :dictionary="CATALOG_ACCESS_STATUS" effect="plain" /></template>
      </el-table-column>
      <el-table-column prop="model_name" label="标准型号 / 系列" min-width="200" sortable="custom">
        <template #default="{ row }">
          <span :class="{ 'withdrawn-model': draft.get(row.id) === false }">{{ row.model_name }}</span>
          <small>{{ groupLabel(row) }}<template v-if="row.grade"> · {{ CATALOG_GRADES[row.grade] }}</template></small>
        </template>
      </el-table-column>
      <el-table-column prop="color_name" label="颜色 / 类型" min-width="154" sortable="custom">
        <template #default="{ row }">{{ row.color_name }} <small>{{ row.color_type }}</small></template>
      </el-table-column>
      <el-table-column prop="length" label="长度" min-width="100" sortable="custom"><template #default="{ row }">{{ row.length || '—' }}</template></el-table-column>
      <el-table-column prop="weight" label="克重" min-width="100" sortable="custom"><template #default="{ row }">{{ row.weight || '—' }}</template></el-table-column>
      <el-table-column v-if="editable" label="操作" min-width="130" :sortable="false">
        <template #default="{ row }">
          <GlassButton variant="link" :disabled="frozen"
            :aria-label="draft.get(row.id) === false ? '撤销取消，保留授权' : undefined"
            @click="emit('change', row)">{{ actions[rowState(row)] }}</GlassButton>
        </template>
      </el-table-column>
      <template #empty><slot /></template>
    </el-table>
  </div>
  <el-pagination v-if="rows.length" v-model:current-page="page" v-model:page-size="pageSize"
    class="catalog-pager" :total="rows.length" :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next"
    @size-change="page = 1" />
</template>

<style scoped>
.catalog-table-wrap { flex: 1 0 210px; min-width: 0; overflow: hidden; }
small { display: block; color: var(--text-secondary); overflow-wrap: anywhere; }
.withdrawn-model { text-decoration: line-through; }
.catalog-pager { max-width: 100%; flex-wrap: wrap; justify-content: flex-end; min-height: 34px; height: auto; margin-top: 0; }
</style>
