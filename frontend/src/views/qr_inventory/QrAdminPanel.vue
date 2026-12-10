<template>
  <div class="qr-admin">
    <div class="table-card">
      <div class="toolbar">
        <el-select v-model="warehouseId" placeholder="选择仓库" @change="loadAll">
          <el-option v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
        </el-select>
        <el-tag :type="qrEnabled ? 'success' : 'warning'" effect="plain">
          {{ qrEnabled ? '本地库存账已启用' : '待切换至本地库存账' }}
        </el-tag>
        <div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap">
          <el-button @click="runInvariantCheck">核对账实不变量</el-button>
          <el-button type="primary" @click="router.push('/inventory/scanner')">打开扫码仓工作台</el-button>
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

        <!-- 产品卡 -->
        <el-tab-pane label="产品卡码" name="cards">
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

        <!-- 盲盘差异审批 -->
        <el-tab-pane label="盲盘与审批" name="counts">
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

        <!-- 打印审计 -->
        <el-tab-pane label="打印记录" name="prints">
          <el-table :data="printJobs" class="list-table" border v-sticky-scrollbar>
            <el-table-column prop="id" label="批次" min-width="90" max-width="120" />
            <el-table-column label="用途" min-width="110" max-width="150">
              <template #default="{ row }">{{ PRINT_REASON_TEXT[row.reason] || row.reason }}</template>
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
                <div v-if="RETRYABLE.has(row.status)" v-permission="'inventory:print'" class="table-actions">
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
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  checkInvariants,
  createPlace,
  createSkuCard,
  decideBlindCount,
  getCounts,
  getPlaces,
  getPrintJobs,
  getQrStatus,
  getPrinterStatus,
  getSkuCards,
  retryPrintJob,
} from '@/api/qrInventory'
import { FINAL_STATUSES, RETRYABLE_STATUSES, jobStatusText, jobStatusTone, queuedCopy } from './composables/printJobCopy.js'
import { getProducts } from '@/api/catalog'
import { formatBeijingDateTime } from '@/utils/datetime'
import { confirmAction, msgError, msgSuccess } from '@/utils/feedback'

const router = useRouter()
const subTab = ref('places')
const saving = ref(false)
const decidingId = ref(null)
const qrEnabled = ref(false)
const warehouses = ref([])
const warehouseId = ref(null)
const places = ref([])
const skuCards = ref([])
const skuOptions = ref([])
const selectedSkuId = ref(null)
const counts = ref([])
const printJobs = ref([])
const printerState = ref('unknown')
const retryingId = ref(null)
const RETRYABLE = RETRYABLE_STATUSES
const PRINT_REASON_TEXT = { inbound: '入库打标', reprint: '补打换码', opening: '期初标签', place: '库位码', sku_card: '产品卡' }

function printedMessage(what) {
  return queuedCopy(what, printerState.value).title
}

async function onRetryPrint(row) {
  const confirmCopy = {
    printed: [`这批 ${row.label_count} 张标签已经交给打印机，重打会多出同样的标签。确定没拿到再重打。`, '重打这批标签？'],
    uncertain: [`这批 ${row.label_count} 张标签不确定打出了没有。请先看一眼打印机，一张都没出再重打；缺几张请用补打换码。`, '确认没有出纸？'],
  }[row.status]
  if (confirmCopy) {
    try {
      await confirmAction(confirmCopy[0], confirmCopy[1], { confirmButtonText: '重打', cancelButtonText: '取消', type: 'warning' })
    } catch {
      return
    }
  }
  retryingId.value = row.id
  try {
    await retryPrintJob(row.id, {
      expected_status: row.status,
      expected_attempt: row.attempt_count || 0,
      confirm_duplicate: row.status === 'printed',
    })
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

function countStatusText(st) {
  return { completed: '无差异归档', pending_approval: '待主管审批', approved: '已审批过账', rejected: '已驳回' }[st] || st
}
function countTagType(st) {
  return { completed: 'success', pending_approval: 'warning', approved: 'success', rejected: 'danger' }[st] || 'info'
}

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
  const unsettled = printJobs.value.some(job => !FINAL_STATUSES.has(job.status))
  if (subTab.value !== 'prints' || !unsettled) return
  printLogTimer = setTimeout(async () => {
    if (document.visibilityState === 'visible') await loadPrintJobs()
    schedulePrintLog()
  }, 5000)
}
watch([subTab, printJobs], schedulePrintLog)
onBeforeUnmount(() => clearTimeout(printLogTimer))

async function loadAll() {
  if (!warehouseId.value) return
  try {
    const wh = warehouseId.value
    const [pRes, cRes, cntRes, pjRes, psRes] = await Promise.all([
      getPlaces({ warehouse_id: wh }),
      getSkuCards({ warehouse_id: wh }),
      getCounts({ warehouse_id: wh }),
      getPrintJobs({ warehouse_id: wh }),
      getPrinterStatus(wh).catch(() => null),
    ])
    // Another warehouse was picked while this one loaded: its rows must not land in the new view.
    if (wh !== warehouseId.value) return
    printerState.value = psRes?.data?.state || 'unknown'
    places.value = pRes.data || []
    skuCards.value = cRes.data || []
    counts.value = cntRes.data || []
    printJobs.value = pjRes.data || []
  } catch (err) {
    msgError(err?.response?.data?.detail || '加载扫码仓管理数据失败')
  }
}

async function init() {
  try {
    const [stRes, prodRes] = await Promise.all([getQrStatus(), getProducts({ page: 1, page_size: 100, active: true })])
    qrEnabled.value = Boolean(stRes.data?.enabled)
    warehouses.value = stRes.data?.warehouses || []
    if (warehouses.value.length) warehouseId.value = warehouses.value[0].id
    const items = prodRes.data?.items || []
    skuOptions.value = items.flatMap(p =>
      (p.skus || []).filter(s => s.active).map(s => ({
        id: s.id,
        unit: s.unit,
        label: `${p.display_name || p.name} ${s.size || ''} ${s.color || ''} (${s.code})`.trim(),
      })),
    )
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

async function onCreateSkuCard() {
  if (!warehouseId.value || !selectedSkuId.value) return msgError('请先选择 SKU')
  saving.value = true
  try {
    const res = await createSkuCard({ warehouse_id: warehouseId.value, sku_id: selectedSkuId.value })
    msgSuccess(`产品卡 ${res.data.code}：${printedMessage('产品卡')}`)
    await loadAll()
  } catch (err) {
    msgError(err?.response?.data?.detail || '生成产品卡失败')
  } finally {
    saving.value = false
  }
}

async function onDecideCount(countId, approve) {
  if (decidingId.value === countId) return
  decidingId.value = countId
  try {
    await decideBlindCount(countId, {
      approve,
      idempotency_key: `qr-cnt-${countId}-${approve ? 'approve' : 'reject'}`,
      remark: approve ? '主管审批通过' : '主管驳回重盘',
    })
    msgSuccess(approve ? '已审批并过账调整单' : '已驳回盘点单')
    await loadAll()
  } catch (err) {
    msgError(err?.response?.data?.detail || '操作失败')
  } finally {
    decidingId.value = null
  }
}

async function runInvariantCheck() {
  if (!warehouseId.value) return
  try {
    const res = await checkInvariants(warehouseId.value)
    if (res.data?.ok) msgSuccess('账实不变量核对通过：所有在库标签合计数与库存余额一致')
    else msgError(`发现 ${res.data?.mismatches?.length || 0} 个 SKU 账实不一致，请检查盘点与单据`)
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
