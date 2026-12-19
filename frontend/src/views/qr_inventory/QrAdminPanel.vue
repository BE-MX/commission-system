<template>
  <div class="qr-admin">
    <div class="table-card">
      <div class="toolbar">
        <el-select v-model="warehouseId" placeholder="选择仓库" @change="onWarehouseChange">
          <el-option v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
        </el-select>
        <el-tag :type="lotTracked ? 'success' : 'warning'" effect="plain">
          {{ lotTracked ? '批次管理已启用' : qrEnabled ? '待建立期初库存' : '待小满订单和库存切换至方舟' }}
        </el-tag>
        <div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap">
          <el-button v-if="lotTracked" v-permission="'inventory:admin'" @click="runInvariantCheck">核对批次库存</el-button>
          <el-button type="primary" @click="router.push({ path: '/inventory/scanner', query: { warehouse: warehouseId } })">打开扫码仓工作台</el-button>
        </div>
      </div>

      <el-tabs v-model="subTab" style="padding:0 16px 16px">
        <!-- 库位管理 -->
        <el-tab-pane label="库位码" name="places">
          <div v-permission="'inventory:admin'" class="action-bar qr-admin-bar">
            <el-input v-model="placeForm.name" class="qr-admin-input-md" placeholder="库位名称（如 A-01 货架 1 层）" />
            <el-input v-model="placeForm.zone" class="qr-admin-input-sm" placeholder="区域（选填）" />
            <el-button type="primary" :loading="saving" @click="onCreatePlace">新增库位并生成库位码</el-button>
          </div>
          <el-table :data="places" class="list-table" border v-sticky-scrollbar>
            <el-table-column prop="code" label="库位码" min-width="160" max-width="220" show-overflow-tooltip />
            <el-table-column prop="name" label="库位名称" min-width="180" max-width="320" show-overflow-tooltip />
            <el-table-column prop="zone" label="区域" min-width="120" max-width="180" show-overflow-tooltip />
            <el-table-column label="创建时间" min-width="170" max-width="220">
              <template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane v-if="lotTracked" label="批次库存" name="lots">
          <el-table :data="lotRows" class="list-table" border v-sticky-scrollbar>
            <el-table-column prop="product_name" label="产品" min-width="160" show-overflow-tooltip />
            <el-table-column prop="batch_no" label="生产批次" min-width="142">
              <template #default="{ row }"><el-button link type="primary" @click="showLotHistory(row)">{{ row.batch_no }}</el-button></template>
            </el-table-column>
            <el-table-column prop="place_name" label="仓位" min-width="100" show-overflow-tooltip />
            <el-table-column prop="on_hand" label="在库" min-width="99" />
            <el-table-column prop="frozen" label="冻结" min-width="99" />
            <el-table-column prop="picked" label="已拣待发" min-width="125" />
            <el-table-column prop="available" label="批次可出" min-width="125" />
          </el-table>
          <el-button v-if="lotMore" @click="loadLots(lotRows.at(-1)?.id)">加载更多</el-button>
          <div v-if="selectedLot">
            <h3>{{ selectedLot.batch_no }} · 批次流水</h3>
            <el-table :data="lotHistory" class="list-table" border v-sticky-scrollbar>
              <el-table-column prop="reason" label="操作" min-width="180" show-overflow-tooltip />
              <el-table-column prop="quantity" label="在库变化" min-width="125" />
              <el-table-column prop="frozen_delta" label="冻结变化" min-width="125" />
              <el-table-column prop="picked_delta" label="已拣变化" min-width="125" />
              <el-table-column label="出库单号" min-width="135">
                <template #default="{ row }">{{ row.outbound_no || '—' }}</template>
              </el-table-column>
              <el-table-column label="时间" min-width="165"><template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template></el-table-column>
            </el-table>
            <el-button v-if="lotHistoryMore" @click="showLotHistory(selectedLot, lotHistory.at(-1)?.id)">加载更多流水</el-button>
          </div>
        </el-tab-pane>

        <!-- 产品卡 --><!--
        <el-tab-pane v-if="!lotTracked" label="产品卡码" name="cards">
          <div v-permission="'inventory:print'" class="action-bar qr-admin-bar">
            <el-select v-model="selectedSkuId" class="qr-admin-select-lg" filterable placeholder="选择 SKU 生成产品卡">
              <el-option v-for="s in skuOptions" :key="s.id" :label="`${s.label}（${s.unit === 'gram' ? '按克批次' : '按件单件'}）`" :value="s.id" />
            </el-select>
            <el-button type="primary" :loading="saving" @click="onCreateSkuCard">生成 / 打印产品卡</el-button>
          </div>
          <el-table :data="skuCards" class="list-table" border v-sticky-scrollbar>
            <el-table-column prop="code" label="产品卡码" min-width="160" max-width="220" show-overflow-tooltip />
            <el-table-column label="产品与规格" min-width="220" max-width="360" show-overflow-tooltip>
              <template #default="{ row }">{{ row.sku?.display_name || row.sku_id }}</template>
            </el-table-column>
            <el-table-column label="管理方式" min-width="120" max-width="160">
              <template #default="{ row }">
                <el-tag :type="row.sku?.is_lot ? 'warning' : 'success'" effect="plain">
                  {{ row.sku?.is_lot ? '一对多（批次克）' : '一对一（单件）' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>


-->
<!-- 盲盘差异审批 --><!--
        <el-tab-pane v-if="!lotTracked" label="盲盘与审批" name="counts">
          <el-table :data="counts" class="list-table" border v-sticky-scrollbar>
            <el-table-column prop="id" label="盘点单" min-width="90" max-width="120" />
            <el-table-column prop="place_name" label="库位" min-width="160" max-width="240" show-overflow-tooltip />
            <el-table-column prop="variance_count" label="差异项" min-width="100" max-width="130" />
            <el-table-column label="状态" min-width="120" max-width="160">
              <template #default="{ row }">
                <el-tag :type="countTagType(row.status)" effect="plain">{{ countStatusText(row.status) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="提交时间" min-width="170" max-width="220">
              <template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" class-name="table-action-column" min-width="180" max-width="240">
              <template #default="{ row }">
                <div v-if="row.status === 'pending_approval'" v-permission="'inventory:admin'" class="table-actions">
                  <el-button link type="success" :disabled="decidingId === row.id" @click="onDecideCount(row.id, true)">审批过账</el-button>
                  <el-button link type="danger" :disabled="decidingId === row.id" @click="onDecideCount(row.id, false)">驳回</el-button>
                </div>
                <span v-else>{{ row.document_id ? `调整单 #${row.document_id}` : '—' }}</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
-->
        <!-- 打印审计 -->
        <el-tab-pane label="打印记录" name="prints">
          <el-table :data="printJobs" class="list-table" border v-sticky-scrollbar>
            <el-table-column prop="id" label="批次" min-width="90" max-width="120" />
            <el-table-column label="用途" min-width="110" max-width="150">
              <template #default="{ row }">{{ PRINT_REASON_TEXT[row.reason] || '历史标签' }}</template>
            </el-table-column>
            <el-table-column prop="label_count" label="张数" min-width="90" max-width="120" />
            <el-table-column label="打印结果" min-width="140" max-width="260" show-overflow-tooltip>
              <template #default="{ row }">
                <el-tag :type="jobStatusTone(row.status)" effect="plain">{{ jobStatusText(row.status) }}</el-tag>
                <span v-if="row.last_error" class="print-error">{{ row.last_error }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="remark" label="说明" min-width="200" max-width="340" show-overflow-tooltip />
            <el-table-column label="时间" min-width="170" max-width="220">
              <template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" class-name="table-action-column" min-width="100" max-width="140">
              <template #default="{ row }">
                <div v-if="row.retryable" v-permission="'inventory:print'" class="table-actions">
                  <el-button link type="primary" :disabled="retryingId === row.id" @click="onRetryPrint(row)">重打</el-button>
                </div>
                <span v-else>—</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  // checkInvariants,
  createPlace,
  // createSkuCard,
  // decideBlindCount,
  // getCounts,
  getPlaces,
  getPrintJobs,
  // getQrStatus,
  getPrinterStatus,
  // getSkuCards,
  retryPrintJob,
} from '@/api/qrInventory'
import { FINAL_STATUSES, PRINT_REASON_TEXT, retryConfirmCopy, retryRequestBody, jobStatusText, jobStatusTone, queuedCopy } from './composables/printJobCopy.js'
import { lotInventory } from '@/api/lotInventory'
// import { getProducts } from '@/api/catalog'
import { formatBeijingDateTime } from '@/utils/datetime'
import { confirmAction, msgError, msgSuccess } from '@/utils/feedback'

const router = useRouter()
const subTab = ref('places')
const saving = ref(false)
// const decidingId = ref(null)
const qrEnabled = ref(false)
const warehouses = ref([])
const warehouseId = ref(null)
const places = ref([])
// const skuCards = ref([])
// const skuOptions = ref([])
// const selectedSkuId = ref(null)
// const counts = ref([])
const printJobs = ref([])
const lotRows = ref([]), lotHistory = ref([]), selectedLot = ref(null), lotMore = ref(false), lotHistoryMore = ref(false)
const lotTracked = computed(() => Boolean(warehouses.value.find(warehouse => warehouse.id === warehouseId.value)?.tracked))
async function loadLots(before) {
  const wh = warehouseId.value
  try {
    const { data } = await lotInventory.balances(wh, { before })
    if (wh !== warehouseId.value) return
    lotRows.value = before ? [...lotRows.value, ...data] : data
    lotMore.value = data.length === 50
  } catch (err) { msgError(err?.response?.data?.detail || '读取批次库存失败') }
}
async function showLotHistory(row, before) {
  const wh = warehouseId.value
  selectedLot.value = row
  try {
    const { data } = await lotInventory.history(wh, { lot_id: row.lot_id, before })
    if (wh !== warehouseId.value || selectedLot.value?.lot_id !== row.lot_id) return
    lotHistory.value = before ? [...lotHistory.value, ...data] : data
    lotHistoryMore.value = data.length === 50
  } catch (err) { msgError(err?.response?.data?.detail || '读取批次流水失败') }
}
const printerState = ref('unknown')
const retryingId = ref(null)

function printedMessage(what) {
  return queuedCopy(what, printerState.value).title
}

async function onRetryPrint(row) {
  const confirmCopy = retryConfirmCopy(row)
  if (confirmCopy) {
    try {
      await confirmAction(confirmCopy.message, confirmCopy.title, { confirmButtonText: '重打', cancelButtonText: '取消', type: 'warning' })
    } catch {
      return
    }
  }
  retryingId.value = row.id
  try {
    await retryPrintJob(row.id, retryRequestBody(row))
    msgSuccess(printedMessage(`${row.label_count} 张标签`))
    await loadAll()
  } catch (err) {
    msgError(err?.response?.data?.detail || '重打失败')
    await loadPrintJobs()
  } finally {
    retryingId.value = null
  }
}
const placeForm = reactive({ name: '', zone: '' })

// function countStatusText(st) {
//   return { completed: '无差异归档', pending_approval: '待主管审批', approved: '已审批过账', rejected: '已驳回' }[st] || st
// }
// function countTagType(st) {
//   return { completed: 'success', pending_approval: 'warning', approved: 'success', rejected: 'danger' }[st] || 'info'
// }

// While the print log is open, refresh it until every batch has a final result.
let printLogTimer = null
async function loadPrintJobs() {
  if (!warehouseId.value) return
  const wh = warehouseId.value
  try {
    const res = await getPrintJobs({ warehouse_id: wh })
    if (wh === warehouseId.value) printJobs.value = res.data || []
  } catch {
    // The next refresh retries; the table keeps the last known rows.
  }
}
function schedulePrintLog() {
  clearTimeout(printLogTimer)
  const unsettled = printJobs.value.some(job => PRINT_REASON_TEXT[job.reason] && !FINAL_STATUSES.has(job.status))
  if (subTab.value !== 'prints' || !unsettled) return
  printLogTimer = setTimeout(async () => {
    if (document.visibilityState === 'visible') await loadPrintJobs()
    schedulePrintLog()
  }, 5000)
}
watch([subTab, printJobs], schedulePrintLog)
watch(subTab, value => { if (value === 'lots') void loadLots() })
onBeforeUnmount(() => clearTimeout(printLogTimer))

// Clear the old warehouse's rows at once so nothing from it can be acted on while the new one loads.
function onWarehouseChange() {
  places.value = []
//   skuCards.value = []
//   counts.value = []
  printJobs.value = []
  printerState.value = 'unknown'
  lotRows.value = []; lotHistory.value = []; selectedLot.value = null; subTab.value = 'places'
  loadAll()
}

async function loadAll() {
  if (!warehouseId.value) return
  try {
    const wh = warehouseId.value
    const [pRes, pjRes, psRes] = await Promise.all([
      getPlaces({ warehouse_id: wh }),
//       getSkuCards({ warehouse_id: wh }),
//       getCounts({ warehouse_id: wh }),
      getPrintJobs({ warehouse_id: wh }),
      getPrinterStatus(wh).catch(() => null),
    ])
    // Another warehouse was picked while this one loaded: its rows must not land in the new view.
    if (wh !== warehouseId.value) return
    printerState.value = psRes?.data?.state || 'unknown'
    places.value = pRes.data || []
//     skuCards.value = cRes.data || []
//     counts.value = cntRes.data || []
    printJobs.value = pjRes.data || []
  } catch (err) {
    msgError(err?.response?.data?.detail || '加载扫码仓管理数据失败')
  }
}

async function init() {
  try {
    const stRes = await lotInventory.station()
    qrEnabled.value = stRes.data?.phase === 'local_only'
    warehouses.value = stRes.data?.warehouses || []
    if (warehouses.value.length) warehouseId.value = warehouses.value[0].id
//     const items = prodRes.data?.items || []
//     skuOptions.value = items.flatMap(p =>
//       (p.skus || []).filter(s => s.active).map(s => ({
//         id: s.id,
//         unit: s.unit,
//         label: `${p.display_name || p.name} ${s.size || ''} ${s.color || ''} (${s.code})`.trim(),
//       })),
//     )
    await loadAll()
  } catch (err) {
    msgError(err?.response?.data?.detail || '初始化失败')
  }
}

async function onCreatePlace() {
  if (!warehouseId.value || !placeForm.name.trim()) return msgError('请填写库位名称')
  saving.value = true
  try {
    const res = await createPlace({ warehouse_id: warehouseId.value, name: placeForm.name.trim(), zone: placeForm.zone.trim() || null })
    msgSuccess(`已创建库位 ${res.data.code}，${printedMessage('库位码')}`)
    placeForm.name = ''
    placeForm.zone = ''
    await loadAll()
  } catch (err) {
    msgError(err?.response?.data?.detail || '创建库位失败')
  } finally {
    saving.value = false
  }
}

// async function onCreateSkuCard() {
//   if (!warehouseId.value || !selectedSkuId.value) return msgError('请先选择 SKU')
//   saving.value = true
//   try {
//     const res = await createSkuCard({ warehouse_id: warehouseId.value, sku_id: selectedSkuId.value })
//     msgSuccess(`产品卡 ${res.data.code}：${printedMessage('产品卡')}`)
//     await loadAll()
//   } catch (err) {
//     msgError(err?.response?.data?.detail || '生成产品卡失败')
//   } finally {
//     saving.value = false
//   }
// }

// async function onDecideCount(countId, approve) {
//   if (decidingId.value === countId) return
//   decidingId.value = countId
//   try {
//     await decideBlindCount(countId, {
//       approve,
//       idempotency_key: `qr-cnt-${countId}-${approve ? 'approve' : 'reject'}`,
//       remark: approve ? '主管审批通过' : '主管驳回重盘',
//     })
//     msgSuccess(approve ? '已审批并过账调整单' : '已驳回盘点单')
//     await loadAll()
//   } catch (err) {
//     msgError(err?.response?.data?.detail || '操作失败')
//   } finally {
//     decidingId.value = null
//   }
// }

async function runInvariantCheck() {
  if (!lotTracked.value) return
  try {
    const { data } = await lotInventory.reconcile(warehouseId.value)
    if (data.ok) msgSuccess('批次库存、订单占用及拣货对账一致')
    else msgError(`发现 ${data.issues.length} 处批次库存差异`)
//     const res = await checkInvariants(warehouseId.value)
//     if (res.data?.ok) msgSuccess('账实不变量核对通过：所有在库标签合计数与库存余额一致')
//     else msgError(`发现 ${res.data?.mismatches?.length || 0} 个 SKU 账实不一致，请检查盘点与单据`)
  } catch (err) {
    msgError(err?.response?.data?.detail || '核对失败')
  }
}

onMounted(init)
</script>

<style scoped>
.qr-admin-bar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.qr-admin-input-md {
  max-width: 240px;
}
.qr-admin-input-sm {
  max-width: 160px;
}
.qr-admin-select-lg {
  min-width: 280px;
}
.print-error {
  margin-left: 8px;
  color: var(--text-secondary);
  font-size: 12px;
}
</style>
