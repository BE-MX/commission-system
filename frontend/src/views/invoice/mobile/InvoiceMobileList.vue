<template>
  <main class="mobile-list">
    <header class="mobile-heading">
      <h2>订单发票</h2>
      <el-dropdown
        v-permission="'invoice:write'"
        trigger="click"
        @command="editor.openCreate"
      >
        <GlassButton variant="primary" left-icon="Plus">新建订单</GlassButton>
        <template #dropdown
          ><el-dropdown-menu
            ><el-dropdown-item command="stock">库存单</el-dropdown-item
            ><el-dropdown-item command="production">生产单</el-dropdown-item
            ><el-dropdown-item
              command="presale"
              :disabled="!shipmentCapabilities.enabled"
              >预售单</el-dropdown-item
            ></el-dropdown-menu
          ></template
        >
      </el-dropdown>
    </header>
    <el-alert
      v-if="!shipmentCapabilities.enabled"
      :title="shipmentCapabilities.reason || '预售出库暂未启用'"
      :closable="false"
    />
    <section class="mobile-card mobile-overview">
      <div class="mobile-heading">
        <strong>订单概览</strong
        ><el-button
          @click="collapsed = !collapsed"
          :aria-expanded="!collapsed"
          >{{ collapsed ? '展开' : '收起' }}</el-button
        ><el-button @click="$emit('stock-monthly')">库存月报</el-button>
      </div>
      <div class="mobile-date-range">
        <el-date-picker
          v-model="rangeDraft[0]"
          type="date"
          value-format="YYYY-MM-DD"
          :clearable="false"
          aria-label="开始日期"
          :disabled-date="(d) => rangeDraft[1] && pickerDay(d) > rangeDraft[1]"
          @change="applyRange"
        /><span>至</span
        ><el-date-picker
          v-model="rangeDraft[1]"
          type="date"
          value-format="YYYY-MM-DD"
          :clearable="false"
          aria-label="结束日期"
          :disabled-date="(d) => rangeDraft[0] && pickerDay(d) < rangeDraft[0]"
          @change="applyRange"
        />
      </div>
      <el-alert
        v-if="p.summaryError"
        :title="p.summaryError"
        type="error"
        :closable="false"
      />
      <div
        v-show="!collapsed"
        v-loading="p.summaryLoading"
        class="mobile-metrics"
      >
        <div>
          <small>GMV · USD</small
          ><strong>{{ p.summary ? p.money(p.summary.gmv) : '—' }}</strong>
        </div>
        <div>
          <small>总下单数</small
          ><strong>{{ p.summary?.order_count ?? '—' }}</strong>
        </div>
        <div>
          <small>应收 · USD</small
          ><strong>{{
            p.summary?.receivable_amount == null
              ? '—'
              : p.money(p.summary.receivable_amount)
          }}</strong>
        </div>
        <div>
          <small>回款 · USD</small
          ><strong>{{
            p.summary?.received_amount == null
              ? '—'
              : p.money(p.summary.received_amount)
          }}</strong>
        </div>
        <button type="button"
          v-for="metric in metrics"
          :key="metric.key"
          :aria-pressed="p.summaryMetric === metric.key"
          @click="p.toggleSummaryMetric(metric.key)"
        >
          <small>{{ metric.label }} ↗</small
          ><strong>{{ p.summary?.[metric.field] ?? '—' }}</strong>
        </button>
      </div>
      <small
        >当前账号可见 · 已同步 · 排除取消中及已取消 · 按下单日期 · GMV
        不含手续费</small
      >
      <p v-if="p.summary?.non_usd_count">
        {{ p.summary.non_usd_count }} 张非 USD 发票仅参与数量统计。
      </p>
      <p v-if="p.summary?.received_amount_partial">
        回款仅汇总当前可查看且已核验的部分订单。
      </p>
      <p v-else-if="p.summary && p.summary.received_amount == null">
        暂无已核验回款金额。
      </p>
      <p v-if="p.summary?.unknown_new_sign_count">
        {{ p.summary.unknown_new_sign_count }} 张历史发票缺少新成交标记。
      </p>
    </section>
    <form class="mobile-search" @submit.prevent="p.handleSearch">
      <el-input
        v-model="p.filters.keyword"
        clearable
        placeholder="搜索发票号 / 客户"
        aria-label="搜索发票号或客户"
        inputmode="search"
        @clear="p.handleSearch"
      />
      <el-button native-type="submit">搜索</el-button
      ><el-button @click="filterOpen = true">筛选</el-button>
    </form>
    <div class="mobile-tags">
      <el-tag
        v-for="tag in tags"
        :key="tag.key"
        closable
        @close="clearTag(tag.key)"
        >{{ tag.label }}</el-tag
      ><el-tag
        v-if="p.summaryMetric"
        closable
        @close="p.toggleSummaryMetric(p.summaryMetric)"
        >{{ p.summaryMetric === 'new_sign' ? '新签订单' : '首返订单' }}</el-tag
      >
    </div>
    <div class="mobile-heading">
      <small>共 {{ p.total }} 张订单</small>
      <div class="mobile-inline">
        <el-select :model-value="sortKey" aria-label="订单排序"
          placeholder="默认排序" @change="sort"
          ><el-option label="默认排序" value="" /><el-option
            v-for="column in p.columnDefs.filter((c) => c.sortable !== false)"
            :key="column.key"
            :label="column.label"
            :value="column.prop || (column.key === 'created_by' ? 'created_by_name' : column.key)"
        /></el-select>
        <el-button
          :disabled="!sortKey"
          :aria-label="sortOrder === 'descending' ? '切换为升序' : '切换为降序'"
          @click="toggleSortOrder"
          >{{ sortOrder === 'descending' ? '↓' : '↑' }}</el-button
        >
        <el-button @click="settingsOpen = true" aria-label="列表设置"
          >⋯</el-button
        >
      </div>
    </div>
    <ListPageStatus
      v-if="p.listErrorMessage || !rows.length"
      :error="p.listErrorMessage"
      :loading="p.loading || !p.hasLoaded"
      :has-data="!!rows.length"
      @retry="p.loadInvoices"
    >
      <el-empty
        v-if="!p.loading && !rows.length"
        :description="p.hasActiveFilters ? '没有符合条件的订单' : '暂无订单'"
        :image-size="64"
        ><el-button v-if="p.hasActiveFilters" @click="p.resetFilters"
          >重置筛选</el-button
        ></el-empty
      >
    </ListPageStatus>
    <article v-for="row in rows" :key="row.id" class="mobile-card mobile-order">
      <div class="mobile-heading">
        <button type="button" class="mobile-order-number" @click="$emit('detail', row)">
          {{ row.invoice_no }}</button
        ><el-button
          aria-label="复制发票号"
          @click="$emit('copy', row.invoice_no)"
          ><el-icon><CopyDocument /></el-icon
        ></el-button>
      </div>
      <button type="button" class="mobile-order-body" @click="$emit('detail', row)">
        <div class="mobile-heading">
          <strong>{{ row.customer_name }}</strong
          ><StatusBadge :type="p.orderTypeTone(row.order_type)">{{
            orderTypeLabel(row.order_type)
          }}</StatusBadge>
        </div>
        <small
          >{{ row.invoice_date }} · {{ row.item_count ?? '—' }} 型 /
          {{ row.total_quantity ?? '—' }} 件</small
        >
        <div class="mobile-order-money">
          <span
            >GMV <b>{{ row.currency }} {{ p.money(row.order_amount) }}</b></span
          ><span
            >应付 <b>{{ p.money(row.total_amount) }}</b></span
          ><span
            :class="`received-${receivedAmountTone(row.received_amount, row.receipt_payable_amount ?? row.total_amount)}`"
            >回款
            <b>{{
              row.received_amount == null ? '—' : p.money(row.received_amount)
            }}</b></span
          >
        </div>
        <StatusBadge :type="p.statusType(row.status)">{{
          invoiceIsLocal(row)
            ? businessLabel(row.commerce_status)
            : p.statusText(row.status)
        }}</StatusBadge>
        <span class="mobile-sync-label">{{
          invoiceIsLocal(row)
            ? '无需小满同步'
            : `小满：${p.syncText(row.sync_status)}`
        }}</span>
        <small v-if="p.visibleKeys.includes('created_by')">
          · {{ row.created_by_name || '—' }}</small
        ><small v-if="p.visibleKeys.includes('created_at')">
          · {{ p.formatDateTime(row.created_at) }}</small
        >
      </button>
      <p v-if="row.sync_error && ['sync_failed', 'sync_uncertain'].includes(row.sync_status)" class="mobile-order-error">{{ row.sync_error }}</p>
      <InvoiceAnomalyBadge :anomalies="row.anomalies || []" />
      <InvoiceSyncTaskStatus
        v-if="!invoiceIsLocal(row) && row.sync_task"
        :invoice-id="row.id"
        :task="row.sync_task"
        compact
        @updated="row.sync_task = $event"
        @finished="p.refreshUpdate"
      />
      <InvoiceMobileOrderActions
        :row="row"
        :page="page"
        :editor="editor"
        :shipment-capabilities="shipmentCapabilities"
        @shipment="$emit('shipment', $event)"
        @waybill="$emit('waybill', $event)"
        @declaration="$emit('declaration', $event)"
        @reconcile="$emit('reconcile', $event)"
        @lifecycle="$emit('lifecycle', $event)"
      />
    </article>
    <el-button
      v-if="rows.length < p.total"
      class="mobile-load-more"
      :loading="p.loading"
      @click="loadMore"
      >加载更多（已显示 {{ rows.length }}）</el-button
    >
    <el-drawer
      v-model="filterOpen"
      title="筛选订单"
      direction="btt"
      size="640"
      append-to-body
      class="invoice-mobile-sheet"
    >
      <el-form label-position="top"
        ><el-form-item label="订单 ID"
          ><el-input v-model="p.filters.order_id" clearable /></el-form-item
        ><el-form-item label="订单类型"
          ><el-select v-model="p.filters.order_type" clearable
            ><el-option
              v-for="type in ['stock', 'production', 'presale']"
              :key="type"
              :label="orderTypeLabel(type)"
              :value="type" /></el-select></el-form-item
        ><el-form-item label="状态"
          ><el-select v-model="p.filters.status" clearable
            ><el-option
              v-for="item in p.statusOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value" /></el-select></el-form-item
      ></el-form>
      <template #footer
        ><el-button
          @click="resetSearch"
          >重置</el-button
        ><el-button
          type="primary"
          @click="applySearch"
          >应用筛选</el-button
        ></template
      >
    </el-drawer>
    <el-dialog v-model="settingsOpen" title="列表设置" append-to-body
      ><el-checkbox
        :model-value="p.visibleKeys.includes('created_by')"
        @change="(value) => toggleColumn('created_by', value)"
        >显示创建人</el-checkbox
      ><el-checkbox
        :model-value="p.visibleKeys.includes('created_at')"
        @change="(value) => toggleColumn('created_at', value)"
        >显示创建时间</el-checkbox
      ><template #footer
        ><el-button
          @click="refreshList"
          >刷新列表</el-button
        ></template
      ></el-dialog
    >
  </main>
</template>
<script setup>
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { CopyDocument } from '@element-plus/icons-vue'
import { formatCalendarDate } from '@/utils/datetime'
import { msgWarning } from '@/utils/feedback'
// 保证开始不晚于结束（桌面范围选择器自带此约束）；选择器格子是日历标签，与 value-format 同口径比较
const pickerDay = (d) => formatCalendarDate(d)
import ListPageStatus from '@/components/ListPageStatus.vue'
import InvoiceMobileOrderActions from './InvoiceMobileOrderActions.vue'
import InvoiceAnomalyBadge from '../components/InvoiceAnomalyBadge.vue'
import InvoiceSyncTaskStatus from '../components/InvoiceSyncTaskStatus.vue'
import {
  invoiceIsLocal,
  businessLabel,
} from '@/views/commerce-transition/routeState'
import { orderTypeLabel } from '../composables/useInvoiceShipments'
import { receivedAmountTone } from '../invoiceListPresentation'
const props = defineProps({
  page: Object,
  editor: Object,
  shipmentCapabilities: Object,
})
defineEmits([
  'detail',
  'copy',
  'stock-monthly',
  'shipment',
  'waybill',
  'declaration',
  'reconcile',
  'lifecycle',
])
const p = reactive(props.page)
// 日期先写草稿，双端齐全且开始不晚于结束才写回共享范围并刷新；键盘提交禁用格或清空输入时回退（桌面范围选择器自带此约束）
const rangeDraft = reactive([...p.summaryDateRange])
watch(() => [...p.summaryDateRange], (range) => { rangeDraft.splice(0, 2, ...range) })
function applyRange() {
  const [start, end] = rangeDraft
  if (!start || !end || start > end) {
    rangeDraft.splice(0, 2, ...p.summaryDateRange)
    msgWarning(!start || !end ? '请选择完整的开始和结束日期' : '开始日期不能晚于结束日期')
    return
  }
  p.summaryDateRange.splice(0, 2, start, end)
  p.handleDateRangeChange()
}
const collapsed = ref(false),
  filterOpen = ref(false),
  settingsOpen = ref(false)
const sortKey = ref(p.appliedSort.sort_field || ''),
  sortOrder = ref(
    p.appliedSort.sort_order === 'asc' ? 'ascending' : 'descending',
  )
const metrics = [
  { key: 'new_sign', label: '新签个数', field: 'new_sign_count' },
  { key: 'first_return', label: '首返个数', field: 'first_return_count' },
]
const pages = ref(new Map())
let appending = false
// Only cache successfully applied pages. Query/sort refreshes replace the first page.
watch(
  () => p.invoices,
  (value) => {
    if (!value.length) {
      pages.value = new Map()
      return
    }
    if (!appending && p.dataPage > 1) {
      pages.value = new Map()
      p.handlePageChange(1)
      return
    }
    if (p.dataPage === 1) pages.value = new Map()
    pages.value.set(p.dataPage, value)
  },
  { immediate: true, flush: 'post' },
)
const rows = computed(() => [
  ...new Map(
    [...pages.value.entries()]
      .sort(([a], [b]) => a - b)
      .flatMap(([, rows]) => rows)
      .map((row) => [row.id, row]),
  ).values(),
])
const tags = computed(() =>
  Object.entries(p.appliedSearchForm)
    .filter(([, value]) => value)
    .map(([key, value]) => ({
      key,
      label:
        key === 'order_type'
          ? orderTypeLabel(value)
          : key === 'status'
            ? p.statusText(value)
            : value,
    })),
)
async function loadMore() {
  if (p.loading) return
  appending = true
  try {
    await p.handlePageChange(p.dataPage + 1)
    await nextTick()
  } finally {
    appending = false
  }
}
function toggleSortOrder() { sortOrder.value = sortOrder.value === 'descending' ? 'ascending' : 'descending'; sort(sortKey.value) }
function resetSearch() { p.resetFilters(); filterOpen.value = false }
function applySearch() { p.handleSearch(); filterOpen.value = false }
function refreshList() { p.loadInvoices(); settingsOpen.value = false }
function clearTag(key) {
  p.filters[key] = ''
  p.handleSearch()
}
function sort(key) {
  sortKey.value = key
  p.handleTableSort({ prop: key, order: key ? sortOrder.value : null })
}
function toggleColumn(key, visible) {
  p.visibleKeys = visible
    ? [...new Set([...p.visibleKeys, key])]
    : p.visibleKeys.filter((value) => value !== key)
}
</script>
