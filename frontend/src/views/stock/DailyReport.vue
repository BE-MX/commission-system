<template>
  <div class="daily-report-page">
    <!-- 金色极光背景（纯装饰；与工作台同源 styles/liquid-glass.css） -->
    <div class="daily-report-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <!-- 深色头部 -->
    <div class="report-header-card">
      <div class="header-content">
        <div class="header-left">
          <div class="header-icon">
            <el-icon :size="24" color="#fff"><Document /></el-icon>
          </div>
          <div>
            <div class="header-title">安全库存日报</div>
            <div class="header-subtitle">{{ reportData ? `日报日期 ${reportData.report_date} · ` : '' }}每日 08:30 自动生成</div>
          </div>
        </div>
        <FilterBar :pending="pendingDate" @search="loadData" @reset="resetDate">
          <el-date-picker v-model="selectedDate" type="date" placeholder="选择日期" format="YYYY-MM-DD"
            value-format="YYYY-MM-DD" :clearable="false" style="width:160px" />
        </FilterBar>
        <div v-if="reportData" class="dingtalk-area">
          <div class="dingtalk-status">
            <el-icon :size="16" :color="reportData.dingtalk_sent ? '#27ae60' : '#ccc'">
              <component :is="reportData.dingtalk_sent ? 'CircleCheckFilled' : 'WarningFilled'" />
            </el-icon>
            <span class="ding-label">钉钉推送</span>
            <StatusBadge :type="reportData.dingtalk_sent ? 'success' : 'info'" size="small" effect="dark">
              {{ reportData.dingtalk_sent ? '已发送' : '未发送' }}
            </StatusBadge>
            <span v-if="reportData.dingtalk_sent && reportData.sent_at" class="ding-time">
              {{ formatTime(reportData.sent_at) }}
            </span>
          </div>
          <GlassButton
            v-if="authStore.hasPermission('stock:admin')"
            variant="warning"
            size="sm"
            :left-icon="Promotion"
            :loading="pushLoading"
            @click="pushDingTalk"
          >推送钉钉</GlassButton>
        </div>
      </div>
    </div>

    <ListPageStatus :error="reportResource.errorMessage.value" :loading="loading" :has-data="!!reportData" @retry="reportResource.load()" />

    <!-- 统计卡 -->
    <div v-if="reportData" class="stats-row">
      <div class="stat-card lg-card shortage">
        <div class="stat-bg-icon"><el-icon :size="60" color="rgba(231,76,60,0.06)"><WarningFilled /></el-icon></div>
        <div class="stat-inner">
          <div style="margin-bottom:8px;"><StatusBadge size="small" type="danger" effect="dark">● 紧缺</StatusBadge></div>
          <div class="stat-value">{{ reportData.shortage_count }}</div>
          <div class="stat-unit">个 SKU 低于安全库存</div>
        </div>
      </div>
      <div class="stat-card lg-card warning">
        <div class="stat-bg-icon"><el-icon :size="60" color="rgba(243,156,18,0.06)"><Timer /></el-icon></div>
        <div class="stat-inner">
          <div style="margin-bottom:8px;"><StatusBadge size="small" type="warning" effect="dark">● 预警</StatusBadge></div>
          <div class="stat-value">{{ reportData.warning_count }}</div>
          <div class="stat-unit">个 SKU 低于安全库存 × 1.5</div>
        </div>
      </div>
      <div class="stat-card lg-card sufficient">
        <div class="stat-bg-icon"><el-icon :size="60" color="rgba(39,174,96,0.06)"><CircleCheckFilled /></el-icon></div>
        <div class="stat-inner">
          <div style="margin-bottom:8px;"><StatusBadge size="small" type="success" effect="dark">● 充足</StatusBadge></div>
          <div class="stat-value">{{ reportData.sufficient_count }}</div>
          <div class="stat-unit">个 SKU 库存安全</div>
        </div>
      </div>
    </div>

    <!-- 空数据 -->
    <div v-else-if="!loading && !reportResource.error.value" class="no-data-card lg-card">
      <el-empty description="该日期暂无日报数据">
        <GlassButton v-if="authStore.hasPermission('stock:admin')" variant="primary" :loading="generateLoading" @click="generateToday">
          手动生成日报
        </GlassButton>
      </el-empty>
    </div>

    <!-- 紧缺 SKU 表 -->
    <div v-if="reportData && reportData.shortage_skus?.length" class="table-section">
      <div class="section-header shortage-header">
        <div class="section-title">
          <el-icon :size="18" color="#e74c3c"><WarningFilled /></el-icon>
          <span>紧缺 SKU 列表</span>
          <StatusBadge size="small" type="danger">{{ reportData.shortage_skus.length }} 条</StatusBadge>
        </div>
      </div>
      <div class="card" style="border-radius:0 0 16px 16px;">
        <el-table :data="reportData.shortage_skus" style="width:100%" :header-cell-style="shortageHeaderStyle" border class="list-table" v-sticky-scrollbar>
          <el-table-column type="index" label="#" min-width="50" />
          <el-table-column label="产品名" prop="product_name" min-width="180" show-overflow-tooltip sortable>
            <template #default="{ row }">
              <div class="product-name-cell">
                <div class="product-name">{{ row.product_name }}</div>
                <div class="product-id">ID: {{ row.product_id }}</div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="型号" prop="model" min-width="120" show-overflow-tooltip sortable />
          <el-table-column prop="enable_count" label="可用库存" min-width="100" sortable>
            <template #default="{ row }"><span class="cell-danger">{{ Math.round(row.enable_count) }} 件</span></template>
          </el-table-column>
          <el-table-column prop="safety_stock" label="安全库存" min-width="100" sortable>
            <template #default="{ row }"><span class="cell-normal">{{ row.safety_stock }} 件</span></template>
          </el-table-column>
          <el-table-column prop="avg_daily_sales" label="日均销量" min-width="100" sortable>
            <template #default="{ row }"><span class="cell-gold">{{ row.avg_daily_sales }}/天</span></template>
          </el-table-column>
          <el-table-column prop="suggested_qty" label="建议备货量" min-width="110" sortable>
            <template #default="{ row }"><span class="cell-suggest">{{ row.suggested_qty }} 件</span></template>
          </el-table-column>
          <el-table-column label="缺口" min-width="100" sortable>
            <template #default="{ row }">
              <StatusBadge size="small" type="danger" effect="dark">-{{ row.safety_stock - row.enable_count }}</StatusBadge>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 预警 SKU 表 -->
    <div v-if="reportData && reportData.warning_skus?.length" class="table-section">
      <div class="section-header warning-header">
        <div class="section-title">
          <el-icon :size="18" color="#f39c12"><Timer /></el-icon>
          <span>预警 SKU 列表</span>
          <StatusBadge size="small" type="warning">{{ reportData.warning_skus.length }} 条</StatusBadge>
        </div>
      </div>
      <div class="card" style="border-radius:0 0 16px 16px;">
        <el-table :data="reportData.warning_skus" style="width:100%" :header-cell-style="warningHeaderStyle" border class="list-table" v-sticky-scrollbar>
          <el-table-column type="index" label="#" min-width="50" />
          <el-table-column label="产品名" prop="product_name" min-width="180" show-overflow-tooltip sortable>
            <template #default="{ row }">
              <div class="product-name-cell">
                <div class="product-name">{{ row.product_name }}</div>
                <div class="product-id">ID: {{ row.product_id }}</div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="型号" prop="model" min-width="120" show-overflow-tooltip sortable />
          <el-table-column prop="enable_count" label="可用库存" min-width="100" sortable>
            <template #default="{ row }"><span class="cell-warning">{{ Math.round(row.enable_count) }} 件</span></template>
          </el-table-column>
          <el-table-column prop="safety_stock" label="安全库存" min-width="100" sortable>
            <template #default="{ row }"><span class="cell-normal">{{ row.safety_stock }} 件</span></template>
          </el-table-column>
          <el-table-column prop="avg_daily_sales" label="日均销量" min-width="100" sortable>
            <template #default="{ row }"><span class="cell-gold">{{ row.avg_daily_sales }}/天</span></template>
          </el-table-column>
          <el-table-column prop="suggested_qty" label="建议备货量" min-width="110" sortable>
            <template #default="{ row }"><span class="cell-suggest">{{ row.suggested_qty }} 件</span></template>
          </el-table-column>
          <el-table-column label="余量" min-width="100" sortable>
            <template #default="{ row }">
              <StatusBadge size="small" type="warning">{{ Math.round(row.enable_count - row.safety_stock) }}</StatusBadge>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { confirmDanger, isFeedbackCancelled, msgError, msgInfo, msgSuccess, msgSuccessText } from '@/utils/feedback'
import { ref, onMounted, computed } from 'vue'
import { useAsyncResource } from '@/composables/useAsyncResource'

import { Document, WarningFilled, Timer, CircleCheckFilled, Promotion } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { getLatestDailyReport, getDailyReportByDate, triggerDailyReport, pushDailyReport } from '@/api/stock'
import { currentBeijingDate, formatBeijingTime } from '@/utils/datetime'
import { errorMessage } from '@/utils/errors'

const authStore = useAuthStore()
const pushLoading = ref(false)
const generateLoading = ref(false)
const selectedDate = ref(currentBeijingDate())
const appliedDate = ref(selectedDate.value)
const reportResource = useAsyncResource(async (date, { signal }) => {
  try {
    const config = { signal, suppressToast: true }
    const response = date ? await getDailyReportByDate(date, config) : await getLatestDailyReport(config)
    return response.data
  } catch (error) {
    if (error.response?.status === 404) return null
    throw error
  }
})
const loading = reportResource.loading
const reportData = reportResource.data
const pendingDate = computed(() => selectedDate.value !== appliedDate.value)

function formatTime(iso) {
  return formatBeijingTime(iso, { fallback: iso || '' })
}

function shortageHeaderStyle() {
  return { background: '#fef5f5', fontWeight: 600, color: '#5a2020' }
}
function warningHeaderStyle() {
  return { background: '#fefcf5', fontWeight: 600, color: '#5a3a10' }
}

function loadData() {
  const clear = appliedDate.value !== selectedDate.value
  appliedDate.value = selectedDate.value
  return reportResource.load(appliedDate.value, { clear })
}
function resetDate() { selectedDate.value = currentBeijingDate(); return loadData() }

async function generateToday() {
  if (generateLoading.value || loading.value) return
  const date = appliedDate.value
  generateLoading.value = true
  try {
    await triggerDailyReport({
      report_date: date || undefined,
      push_dingtalk: false,
    })
    msgSuccess('生成日报')
    if (appliedDate.value === date) await reportResource.load(date)
  } catch (err) {
    msgError(errorMessage(err, '生成日报失败'), err)
  } finally {
    generateLoading.value = false
  }
}

async function pushDingTalk() {
  if (pushLoading.value) return
  const report = reportData.value
  const date = report?.report_date
  if (!date) return
  if (report.dingtalk_sent) {
    msgInfo(`${date} 的日报已推送钉钉。`)
    return
  }

  pushLoading.value = true
  try {
    await confirmDanger('推送钉钉', `${date} 的安全库存日报`, '确认后将发送钉钉通知。')
    const res = await pushDailyReport({ report_date: date })
    msgSuccessText(res.message || '钉钉推送已发送')
    if (reportData.value?.report_date === date) {
      reportData.value.dingtalk_sent = true
      await reportResource.load()
    }
  } catch (err) {
    if (isFeedbackCancelled(err)) return
    if (err.response?.status === 409) {
      msgInfo(`${date} 的日报已推送钉钉。`)
      if (reportData.value?.report_date === date) await reportResource.load()
      return
    }
    msgError(errorMessage(err, '推送日报失败'), err)
  } finally {
    pushLoading.value = false
  }
}

onMounted(() => {
  loadData()
})
</script>

<style scoped>
.daily-report-page { display: flex; flex-direction: column; gap: 20px; position: relative; }

/* 极光外溢一圈，盖住 main-content 的 24/28 padding 环（同工作台） */
.daily-report-aurora { inset: -24px -28px; }

/* 内容压到极光之上。点名内容块，不能用 > :not(.lg-aurora) 通配——
   el-dialog 默认就地渲染（append-to-body=false），通配会覆盖
   .el-overlay 的 position: fixed，弹窗打开后看不见 */
.daily-report-page .report-header-card,
.daily-report-page .stats-row,
.daily-report-page .no-data-card,
.daily-report-page .table-section {
  position: relative;
  z-index: 1;
}

/* 深色头部 */
.report-header-card {
  background: linear-gradient(135deg, #1e1e2d 0%, #2d2b45 50%, #25253a 100%);
  border-radius: 16px; padding: 24px 28px; box-shadow: 0 4px 20px rgba(30,30,45,0.2);
  position: relative; overflow: hidden;
}
.report-header-card::after {
  content: ''; position: absolute; top: -50%; right: -10%; width: 300px; height: 300px;
  background: radial-gradient(circle, rgba(212,175,110,0.08) 0%, transparent 70%); pointer-events: none;
}
.header-content { display: flex; flex-wrap: wrap; gap: 16px; align-items: center; justify-content: space-between; position: relative; z-index: 1; }
.header-left { display: flex; align-items: center; gap: 14px; }
.header-icon { width: 48px; height: 48px; border-radius: 14px; background: linear-gradient(135deg, #d4af6e, #c9a05c); display: flex; align-items: center; justify-content: center; box-shadow: 0 4px 15px rgba(212,175,110,0.3); }
.header-title { font-size: 20px; font-weight: 600; color: #fff; }
.header-subtitle { font-size: 13px; color: #8888a0; margin-top: 4px; }
.dingtalk-area { display: flex; align-items: center; gap: 12px; }
.dingtalk-status { display: flex; align-items: center; gap: 8px; background: rgba(255,255,255,0.06); padding: 10px 18px; border-radius: 10px; }
.ding-label { font-size: 13px; color: #aaa; }
.ding-time { font-size: 12px; color: #8888a0; font-family: monospace; }

@media (max-width: 720px) {
  .report-header-card { padding: 16px; }
  .header-content { align-items: stretch; flex-direction: column; }
  .dingtalk-area { flex-wrap: wrap; }
}

/* 统计卡 */
.stats-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; }
/* 统计卡：玻璃质感由 .lg-card 提供，这里只留布局 */
.stat-card { padding: 24px; display: flex; align-items: center; position: relative; overflow: hidden; }
.stat-bg-icon { position: absolute; right: 20px; top: 50%; transform: translateY(-50%); }
.stat-inner { position: relative; z-index: 1; }
.stat-value { font-size: 28px; font-weight: 700; color: #1e1e2d; line-height: 1.2; }
.stat-unit { font-size: 13px; color: #888; margin-top: 4px; }

/* 板块头 */
.table-section { display: flex; flex-direction: column; gap: 14px; }
.section-header { display: flex; align-items: center; justify-content: space-between; padding: 16px 20px; border-radius: 12px 12px 0 0; margin-bottom: -8px; }
.shortage-header { background: linear-gradient(90deg, #fef5f5, #fff); border-bottom: 2px solid #e74c3c; }
.warning-header { background: linear-gradient(90deg, #fefcf5, #fff); border-bottom: 2px solid #f39c12; }
.section-title { display: flex; align-items: center; gap: 10px; font-size: 16px; font-weight: 600; color: #1e1e2d; }

/* 空数据：玻璃质感由 .lg-card 提供，这里只留布局 */
.no-data-card { padding: 60px 24px; text-align: center; }

/* 卡片和表格通用：表格面板同款渐变玻璃（模板内联 style 把上圆角收平与板块头相接） */
.card {
  padding: 24px;
  border: 1px solid var(--dash-glass-border);
  border-radius: var(--dash-card-radius);
  background: var(--dash-glass-bg);
  box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight);
  overflow: hidden;
}

/* 表格融进玻璃：行/表头半透明，透出极光；hover 用更实的白 */
.card :deep(.el-table) {
  --el-table-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-header-bg-color: rgba(255, 255, 255, 0.5);
  --el-table-row-hover-bg-color: rgba(255, 255, 255, 0.7);
  background: transparent;
}
.product-name-cell { display: flex; flex-direction: column; }
.product-name { font-weight: 500; color: #1e1e2d; font-size: 14px; }
.product-id { font-size: 12px; color: #999; margin-top: 2px; }
.cell-danger { color: #e74c3c; font-weight: 600; }
.cell-warning { color: #f39c12; font-weight: 600; }
.cell-normal { color: #666; }
.cell-gold { color: #d4af6e; font-weight: 500; }
.cell-suggest { color: #e74c3c; font-weight: 600; }
</style>
