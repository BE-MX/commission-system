<template>
  <div class="stock-overview-page">
    <!-- 金色极光背景（纯装饰；与工作台同源 styles/liquid-glass.css） -->
    <div class="stock-overview-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <!-- 统计卡：再次点击已选中的卡片取消筛选；数字未读到时显示「—」，不把加载中/失败误报成 0 -->
    <div class="stats-row">
      <button v-for="card in statCards" :key="card.status" type="button" class="stat-card lg-card" :class="[card.status, { 'is-active': isStatusCardActive(card.status) }]"
        :aria-pressed="isStatusCardActive(card.status)" @click="applyStatusFilter(card.status)">
        <div class="stat-icon-bg" aria-hidden="true">
          <el-icon :size="28"><component :is="card.icon" /></el-icon>
        </div>
        <div class="stat-info">
          <div class="stat-label">{{ card.label }}</div>
          <div class="stat-value">{{ summaryLoaded ? summary[`${card.status}_count`] : '—' }}</div>
          <div class="stat-sub">{{ card.sub }}</div>
        </div>
        <StatusBadge class="stat-badge" size="small" :type="card.badgeType" effect="dark">{{ card.badge }}</StatusBadge>
        <el-icon v-if="isStatusCardActive(card.status)" class="stat-active-mark" aria-hidden="true"><CircleCheckFilled /></el-icon>
      </button>
    </div>

    <!-- 表格卡片：筛选区 + 操作行 + 表格 + 分页（List Page Spec / Action Bar Spec） -->
    <div ref="panelRef" class="table-card stock-panel">
      <el-alert v-if="optionsResource.error.value" class="options-alert" type="warning" :closable="false" show-icon title="筛选项加载失败">
        <p>型号、类型、尺寸等下拉选项暂时无法选择，列表数据不受影响。{{ optionsResource.errorMessage.value }}</p>
        <GlassButton :left-icon="RefreshRight" :loading="optionsResource.loading.value" @click="loadFilterOptions">重新加载筛选项</GlassButton>
      </el-alert>
      <FilterBar :pending="listState.hasPendingSearch.value" @search="applyFilters" @reset="resetFilters">
        <el-input v-model="filters.keyword" placeholder="搜索产品名或型号" :prefix-icon="Search" clearable class="filter-w-md" />
        <el-select v-model="filters.status" multiple placeholder="全部状态" collapse-tags collapse-tags-tooltip class="filter-w-sm" clearable>
          <el-option label="紧缺" value="shortage" /><el-option label="预警" value="warning" /><el-option label="充足" value="sufficient" /><el-option label="未设置" value="unset" />
        </el-select>
        <el-select v-model="filters.model" multiple placeholder="全部型号" clearable filterable class="filter-w-sm"><el-option v-for="value in filterOptions.models" :key="value" :label="value" :value="value" /></el-select>
        <el-select v-model="filters.product_type" multiple placeholder="全部类型" clearable filterable class="filter-w-sm"><el-option v-for="value in filterOptions.types" :key="value" :label="value" :value="value" /></el-select>
        <template #advanced>
        <el-select v-model="filters.size" multiple placeholder="全部尺寸" clearable filterable class="filter-w-sm"><el-option v-for="value in filterOptions.sizes" :key="value" :label="value" :value="value" /></el-select>
        <el-select v-model="filters.color" multiple placeholder="全部颜色" clearable filterable class="filter-w-sm"><el-option v-for="value in filterOptions.colors" :key="value" :label="value" :value="value" /></el-select>
        <el-select v-model="filters.weight" multiple placeholder="全部克重" clearable filterable class="filter-w-sm"><el-option v-for="value in filterOptions.weights" :key="value" :label="value" :value="value" /></el-select>
        </template>
      </FilterBar>

      <!-- 操作行：本页无页面级主操作，右侧 TableTools 四图标（Action Bar Spec） -->
      <div class="action-bar">
        <TableTools
          v-model:visible-keys="visibleKeys"
          v-model:density="density"
          :columns="columnDefs"
          :fullscreen="isFullscreen"
          @refresh="loadData"
          @fullscreen="toggleFullscreen"
        />
      </div>

      <ListPageStatus v-if="listState.hasData.value" :error="listState.errorMessage.value" :loading="loading" :has-data="true" :data-page="listState.dataPage.value" @retry="loadData" />
      <el-table :data="tableData" style="width:100%" v-loading="loading"
        :row-class-name="rowClassName" @sort-change="handleSortChange" border class="list-table" :class="densityClass"
        :max-height="isFullscreen ? undefined : 640" v-sticky-scrollbar>
        <template #empty>
          <ListPageStatus :error="listState.errorMessage.value" :loading="loading" @retry="loadData" />
          <el-empty v-if="listState.isEmpty.value" :image-size="96" :description="hasActiveFilters ? '没有符合条件的记录' : '暂无可备货的产品'">
            <GlassButton v-if="hasActiveFilters" :left-icon="RefreshRight" @click="resetFilters">重置筛选</GlassButton>
            <GlassButton v-else :left-icon="RefreshRight" @click="loadData">重新加载</GlassButton>
          </el-empty>
        </template>
        <el-table-column type="index" label="#" min-width="64" />
        <el-table-column v-if="visibleKeys.includes('model')" label="型号" prop="model" min-width="190" sortable="custom" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="sku-cell">
              <span class="sku-model">{{ row.model || '—' }}</span>
              <span v-if="skuSpec(row.product_name)" class="sku-spec">{{ skuSpec(row.product_name) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('type')" label="类型" min-width="110" show-overflow-tooltip prop="type" sortable="custom">
          <template #default="{ row }">{{ parseProductName(row.product_name).type }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('size')" label="尺寸" min-width="110" show-overflow-tooltip prop="size" sortable="custom">
          <template #default="{ row }">{{ parseProductName(row.product_name).size }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('color')" label="颜色" prop="color" min-width="110" show-overflow-tooltip sortable="custom">
          <template #default="{ row }">{{ parseProductName(row.product_name).color }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('weight')" label="克重" min-width="110" show-overflow-tooltip prop="weight" sortable="custom">
          <template #default="{ row }">{{ parseProductName(row.product_name).weight }}</template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('sales-30d')" label="30天销量" prop="sales_30d" min-width="128" sortable="custom">
          <template #default="{ row }"><span class="value-strong">{{ row.sales_30d }}</span></template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('sales-90d')" label="90天销量" prop="sales_90d" min-width="128" sortable="custom">
          <template #default="{ row }"><span class="value-secondary">{{ row.sales_90d }}</span></template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('avg-daily-sales')" label="日均销量" prop="avg_daily_sales_30d" min-width="125" sortable="custom">
          <template #default="{ row }">
            <span class="avg-badge">{{ row.avg_daily_sales_30d?.toFixed(1) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('effective-enable-count')" label="可用库存" prop="effective_enable_count" min-width="125" sortable="custom">
          <template #default="{ row }">
            <span :class="getStockClass(row)">{{ Math.round(row.effective_enable_count ?? row.enable_count) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('free-stock')" label="自由库存" prop="free_stock" min-width="110" :sortable="false">
          <template #header>
            <el-tooltip content="小满同步的现货可用库存扣除尚未被小满占库的待出库订单保留，不含生产在途。" placement="top">
              <span>自由库存</span>
            </el-tooltip>
          </template>
          <template #default="{ row }">
            <el-tooltip :content="row.free_stock_synced_at ? `库存同步时间：${row.free_stock_synced_at.replace('T', ' ')}（北京时间）` : '库存同步或占用证据不足'" placement="top">
              <span v-if="row.free_stock != null">{{ Math.round(row.free_stock) }}</span>
              <span v-else class="text-muted">待核对</span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('enable-count')" label="可用库存(小满)" prop="enable_count" min-width="165" sortable="custom">
          <template #default="{ row }">
            <span>{{ Math.round(row.enable_count || 0) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('real-count')" label="实时库存(小满)" prop="real_count" min-width="165" sortable="custom">
          <template #default="{ row }">
            <span>{{ Math.round(row.real_count || 0) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('production-in-transit')" label="生产在途" prop="production_in_transit" min-width="125" sortable="custom">
          <template #default="{ row }">
            <span :class="['in-transit-value', row.production_in_transit > 0 ? 'in-transit-active' : '']">
              {{ row.production_in_transit || 0 }}
            </span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('safety-stock')" label="安全库存" prop="safety_stock" min-width="125" sortable="custom">
          <template #default="{ row }">
            <span v-if="row.safety_stock" class="value-secondary">{{ row.safety_stock }}</span>
            <StatusBadge v-else size="small" type="info">未设置</StatusBadge>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('suggested-qty')" label="建议备货量" min-width="140" prop="suggested_qty" sortable="custom">
          <template #default="{ row }">
            <span :class="row.suggested_qty > 0 ? 'value-danger' : 'text-muted'">{{ row.suggested_qty > 0 ? row.suggested_qty : '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('stock-status')" label="备货状态" min-width="125" prop="stock_status" sortable="custom">
          <template #default="{ row }">
            <button
              v-if="row.stock_status"
              type="button"
              :class="['stock-status-label', row.stock_status === '加急中' ? 'stock-status-urgent' : 'stock-status-normal']"
              @click="openStockStatusDialog(row)"
            >
              {{ row.stock_status }}
            </button>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('status')" label="状态" min-width="130" fixed="right" prop="status" sortable="custom">
          <template #default="{ row }">
            <StatusBadge :type="statusTagType(row.status)" size="small" effect="dark" class="status-tag">
              <el-icon :size="12" class="status-tag-icon"><component :is="statusIcon(row.status)" /></el-icon>
              {{ statusLabel(row.status) }}
            </StatusBadge>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('source')" label="来源" min-width="110" prop="safety_stock_source" sortable="custom">
          <template #default="{ row }">
            <StatusBadge v-if="row.safety_stock_source" size="small" :type="sourceTagType(row.safety_stock_source)">{{ sourceLabel(row.safety_stock_source) }}</StatusBadge>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canSyncInventory" label="操作" min-width="140" fixed="right" class-name="table-action-column">
          <template #default="{ row }">
            <GlassButton v-permission="'stock:write'" variant="link" :left-icon="RefreshRight"
              :loading="syncingProducts.has(row.product_id)"
              :disabled="!/^\d+$/.test(String(row.product_id))"
              @click="syncInventory(row)">
              {{ syncingProducts.has(row.product_id) ? '同步中…' : '库存同步' }}
            </GlassButton>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination v-model:current-page="pagination.page" v-model:page-size="pagination.page_size" :total="pagination.total"
        :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next" class="pager"
        @size-change="handleSizeChange" @current-change="loadData" />
    </div>

    <!-- 备货明细弹窗 -->
    <el-dialog v-model="stockStatusDialogVisible" title="备货明细" width="760px" align-center>
      <div v-if="currentStockStatusRow" class="stock-status-dialog">
        <div class="stock-status-header">
          <span class="stock-status-product">{{ currentStockStatusRow.product_name }}</span>
          <StatusBadge :type="currentStockStatusRow.stock_status === '加急中' ? 'danger' : 'success'" size="small">
            {{ currentStockStatusRow.stock_status }}
          </StatusBadge>
        </div>
        <el-table v-if="(currentStockStatusRow.stock_items || []).length > 0" :data="currentStockStatusRow.stock_items || []" style="width:100%" border class="list-table" v-sticky-scrollbar>
          <!-- 操作放第一列：手机上全站取消固定列，放末列要横向滑到底才看得到 -->
          <el-table-column v-if="canViewProgress" class-name="table-action-column" label="操作" min-width="104">
            <template #default="{ row }">
              <GlassButton variant="link" :left-icon="TrendCharts" @click="openProgressDialog(row)">进度</GlassButton>
            </template>
          </el-table-column>
          <el-table-column label="生产单号" prop="order_no" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <div class="order-cell">
                <span class="order-no">{{ row.order_no || '—' }}<StatusBadge v-if="row.is_urgent" type="danger" size="small" class="urgent-badge">加急</StatusBadge></span>
                <span class="order-batch">批次 {{ row.batch_no || '—' }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="已入库/下单" prop="received_qty" min-width="145">
            <template #default="{ row }"><span class="value-strong">{{ row.received_qty ?? 0 }}</span><span class="value-secondary"> / {{ row.order_qty ?? 0 }}</span></template>
          </el-table-column>
          <el-table-column label="在途" prop="in_transit_qty" min-width="100" />
          <el-table-column label="预计交期" prop="expected_delivery_date" min-width="125">
            <template #default="{ row }">{{ row.expected_delivery_date || '—' }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else :image-size="72" description="暂无备货明细" />
      </div>
    </el-dialog>

    <!-- 工序进度弹窗 -->
    <el-dialog v-model="progressDialogVisible" title="工序进度" width="640px" align-center>
      <p v-if="progressDialogRow" class="progress-context">
        <strong>{{ currentStockStatusRow?.product_name || '当前产品' }}</strong>
        <span>生产单 {{ progressDialogRow.order_no || '—' }} · 批次 {{ progressDialogRow.batch_no || '—' }}</span>
      </p>
      <ListPageStatus title="工序进度加载失败" :error="progressResource.errorMessage.value" :loading="progressResource.loading.value" @retry="progressResource.load()">
        <div v-if="progressData?.steps?.length" class="progress-body">
          <div class="progress-summary">
            <el-progress :percentage="progressData.completion_rate || 0" :stroke-width="12" :show-text="false" />
            <span class="progress-count">
              {{ progressData.completed_steps || 0 }}/{{ progressData.total_steps || 0 }} 道工序完成
              <StatusBadge v-if="progressData.all_completed" type="success" size="small">全部完成</StatusBadge>
            </span>
          </div>
          <ol class="progress-steps">
            <li v-for="step in progressData.steps" :key="step.id" class="progress-step" :class="stepState(step)">
              <span class="step-order" aria-hidden="true">
                <el-icon v-if="step.status === 1"><Check /></el-icon>
                <template v-else>{{ step.step_order }}</template>
              </span>
              <span class="step-name">{{ step.process_name }}</span>
              <span class="step-meta">
                <template v-if="step.status === 1">{{ step.completed_at || '—' }} · {{ step.completed_by_user_name || '未记录报工人' }}</template>
                <template v-else-if="stepState(step) === 'is-current'">当前工序，待完成</template>
                <template v-else>未开始</template>
              </span>
            </li>
          </ol>
        </div>
        <el-empty v-else-if="progressEmpty" :image-size="72" :description="progressEmptyDescriptions[progressEmpty]">
          <template v-if="progressEmpty === PROGRESS_EMPTY.UNBOUND">
            <router-link v-if="canBindRoute" to="/production/products" class="empty-link">去产品管理绑定工序路线</router-link>
            <span v-else class="empty-hint">请联系生产管理员绑定工序路线</span>
          </template>
          <span v-else-if="progressEmpty === PROGRESS_EMPTY.NO_STEPS" class="empty-hint">请联系生产管理员配置工序</span>
        </el-empty>
      </ListPageStatus>
    </el-dialog>
  </div>
</template>

<script setup>import { ref, reactive, computed, onMounted } from 'vue'

import {
  WarningFilled, Timer, CircleCheckFilled, QuestionFilled,
  Search, RefreshRight, TrendCharts, Check,
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { getStockOverview } from '@/api/stock'
import { useTableSort } from '@/composables/useTableSort'
import { useListPage } from '@/composables/useListPage'
import { useAsyncResource } from '@/composables/useAsyncResource'
import { loadStockFilterOptions, loadStockProgressState, PROGRESS_EMPTY } from './composables/stockResources'

import { useStockOverviewTable } from './composables/useStockOverviewTable'
import { useProductInventorySync } from './composables/useProductInventorySync'
import TableTools from '@/components/TableTools.vue'

// 表格视图状态（列显隐/密度/全屏），columnDefs 仅供 TableTools 列显隐面板
const { columnDefs, density, densityClass, visibleKeys, panelRef, isFullscreen, toggleFullscreen } = useStockOverviewTable()

const authStore = useAuthStore()
const canSyncInventory = computed(() => authStore.hasPermission('stock:write'))
// 进度接口要 production:read；没有的账号不给一个点了必报错的按钮
const canViewProgress = computed(() => authStore.hasPermission('production:read'))
const canBindRoute = computed(() => authStore.hasPermission('production_product:read') && authStore.hasPermission('production:write'))

const summary = reactive({ shortage_count: 0, warning_count: 0, sufficient_count: 0, unset_count: 0 })
const summaryLoaded = ref(false)
const statCards = [
  { status: 'shortage', label: '紧缺 SKU', sub: '低于安全库存', badge: '需立即补货', badgeType: 'danger', icon: WarningFilled },
  { status: 'warning', label: '预警 SKU', sub: '低于安全库存 × 1.5', badge: '建议备货', badgeType: 'warning', icon: Timer },
  { status: 'sufficient', label: '充足 SKU', sub: '库存安全', badge: '库存健康', badgeType: 'success', icon: CircleCheckFilled },
]
const { sortParams, onSortChange, reset: resetSort } = useTableSort('sales_30d', 'desc')
function handleSortChange(sortInfo) {
  onSortChange(sortInfo)
  return listState.handleSortChange({ sort: sortParams.value.sort_field, order: sortParams.value.sort_order })
}
const initialFilters = {
  status: [],
  keyword: '',
  model: [],
  product_type: [],
  size: [],
  color: [],
  weight: [],
}
const listState = useListPage(fetchStockList, { searchForm: initialFilters, sortParams: { sort: 'sales_30d', order: 'desc' } })
const { syncingProducts, syncInventory } = useProductInventorySync(listState)
const filters = listState.searchForm
const loading = listState.loading; const tableData = listState.list
const pagination = reactive({ total: listState.total, page: listState.page, page_size: listState.pageSize })

const hasActiveFilters = computed(() => Boolean(
  filters.status.length || filters.keyword || filters.model.length ||
  filters.product_type.length || filters.size.length || filters.color.length || filters.weight.length
))

const optionsResource = useAsyncResource(loadStockFilterOptions)
const allFilterOptions = computed(() => optionsResource.data.value || { models: [], types: [], sizes: [], colors: [], weights: [] })

const filterOptions = computed(() => allFilterOptions.value)

function parseProductName(name) {
  if (!name) return { type: '', size: '', color: '', weight: '' }
  const parts = name.split('/')
  const n = parts.length
  const type = parts[0] || ''
  const size = parts[1] || ''
  const color = (n >= 5 && parts[n - 3].startsWith('#'))
    ? `${parts[n - 3]}/${parts[n - 2]}`
    : (parts[n - 2] || '')
  const weight = parts[n - 1] || ''
  return { type, size, color, weight }
}

// 型号只到系列，同一型号下有很多 SKU：第二行补上尺寸 · 颜色 · 克重，一眼能分清是哪一个
function skuSpec(name) {
  const { size, color, weight } = parseProductName(name)
  return [size, color, weight].filter(Boolean).join(' · ')
}

const statusTagType = (s) => ({ shortage: 'danger', warning: 'warning', sufficient: 'success', unset: 'info' })[s] || 'info'
const statusLabel = (s) => ({ shortage: '紧缺', warning: '预警', sufficient: '充足', unset: '未设置' })[s] || s
const statusIcon = (s) => ({ shortage: 'WarningFilled', warning: 'Timer', sufficient: 'CircleCheckFilled', unset: 'QuestionFilled' })[s] || 'QuestionFilled'
const sourceTagType = (s) => ({ '': 'info', manual: 'primary', formula: 'warning', tft: 'success' })[s] || 'info'
const sourceLabel = (s) => ({ '': '未设置', manual: '手动', formula: '公式', tft: 'TFT' })[s] || s

const stockStatusDialogVisible = ref(false)
const currentStockStatusRow = ref(null)

function openStockStatusDialog(row) {
  if (!row.stock_status) return
  currentStockStatusRow.value = row
  stockStatusDialogVisible.value = true
}

// ── 工序进度弹窗 ──────────────────────────
const progressDialogVisible = ref(false)
const progressDialogRow = ref(null)
const progressResource = useAsyncResource(loadStockProgressState)
const progressData = computed(() => progressResource.data.value?.progress)
const progressEmpty = computed(() => progressResource.data.value?.empty)
const progressEmptyDescriptions = {
  [PROGRESS_EMPTY.UNBOUND]: '该产品还没有绑定工序路线',
  [PROGRESS_EMPTY.NO_STEPS]: '已绑定的工序路线尚未配置工序',
  [PROGRESS_EMPTY.NOT_STARTED]: '该产品在本单中还没有开始记录工序进度',
}

function stepState(step) {
  if (step.status === 1) return 'is-done'
  const firstPending = progressData.value?.steps?.find(item => item.status === 0)
  return firstPending && step.id === firstPending.id ? 'is-current' : 'is-pending'
}

async function openProgressDialog(row) {
  if (!row.item_id) return
  progressDialogRow.value = row
  progressDialogVisible.value = true
  return progressResource.load(row.item_id, { clear: true })
}

function getStockClass(row) {
  const effective = row.effective_enable_count ?? row.enable_count
  if (!row.safety_stock) return ''
  if (effective < row.safety_stock) return 'stock-shortage'
  if (effective < row.safety_stock * 1.5) return 'stock-warning'
  return 'stock-sufficient'
}

function rowClassName({ row }) {
  return row.data_anomaly ? 'anomaly-row' : ''
}

async function fetchStockList(params, { signal, isCurrent }) {
    const res = await getStockOverview({ ...params,
      status: params.status.join(',') || undefined,
      keyword: params.keyword || undefined,
      ...Object.fromEntries(['model', 'product_type', 'size', 'color', 'weight'].map(key => [key, params[key].length ? params[key].join(',') : undefined])),
    }, { signal, suppressToast: true })
    const d = res.data
    const items = (d.items || []).map(i => ({
      ...i,
      stock_status: i.stock_status || '',
      stock_items: i.stock_items || [],
    }))
    if (isCurrent() && d.summary) {
      Object.assign(summary, d.summary)
      summaryLoaded.value = true
    }
    return { items, total: d.total || 0 }
}

const loadData = listState.fetchList
const applyFilters = listState.handleSearch
const handleSizeChange = listState.handleSizeChange
function resetFilters() { resetSort(); return listState.handleReset({ sortParams: { sort: 'sales_30d', order: 'desc' } }) }
function isStatusCardActive(status) { return filters.status.length === 1 && filters.status[0] === status }
// 再点一次已选中的卡片＝取消这个状态筛选，其余筛选条件保留
function applyStatusFilter(status) {
  filters.status = isStatusCardActive(status) ? [] : [status]
  return applyFilters()
}

const loadFilterOptions = () => optionsResource.load()
onMounted(loadFilterOptions)

</script>

<style scoped src="./stock-overview.css"></style>
