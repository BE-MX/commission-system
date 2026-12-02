<template>
  <main class="report-board">
    <div ref="boardStart" class="report-board-shell">
      <div class="report-board-masthead">
        <span class="report-board-logo"><img :src="logo" alt="LeShine" width="76" height="27" /></span>
        <span>绩效战报</span>
      </div>
      <p v-if="loading" class="report-board-state" role="status">正在读取报告…</p>
      <div v-else-if="loadError" class="report-board-state" role="alert">
        <p>{{ loadError }}</p>
        <button class="report-board-retry" type="button" @click="loadReport">重新加载</button>
      </div>
      <template v-else-if="report">
        <nav v-if="breadcrumbs.length > 1" class="report-board-breadcrumb" aria-label="报告范围">
          <button v-for="(entry, index) in breadcrumbs" :key="entry.key" type="button"
            :aria-current="index === breadcrumbs.length - 1 ? 'page' : undefined"
            :disabled="index === breadcrumbs.length - 1" @click="goToDepth(index)">{{ entry.name }}</button>
        </nav>
        <template v-if="node">
          <header class="report-board-header">
            <p ref="scopeHeading" class="report-board-scope" tabindex="-1">{{ node.scope_name }}</p>
            <h1>{{ node.period_label }}业绩战报</h1>
            <p class="report-board-period">{{ node.start }} 至 {{ node.end }}</p>
            <p v-if="node.as_of !== node.end" class="report-board-cutoff">
              截至 {{ node.as_of }}<template v-if="node.time_progress != null"> · 时间进度 {{ boardRate(node.time_progress) }}</template>
            </p>
          </header>
          <p v-if="report.notice" class="report-board-notice">{{ report.notice }}</p>
          <section aria-labelledby="report-board-metrics-title">
            <div class="report-board-section-head">
              <h2 id="report-board-metrics-title">业绩概览</h2>
              <span>点指标查看明细</span>
            </div>
            <div class="report-board-metrics">
              <button v-for="metric in cards" :key="metric.key" type="button" class="report-board-metric"
                :class="{ 'is-complete': metric.cell?.rate >= 1 }" aria-haspopup="dialog"
                :aria-expanded="selectedMetric === metric.key" aria-controls="report-board-sales-sheet"
                @click="openMetric(metric.key)">
                <span class="report-board-metric-label">{{ metric.name }} <i class="report-board-chevron" aria-hidden="true"></i></span>
                <span class="report-board-figure">
                  <strong>{{ metric.value }}</strong><small v-if="metric.unit">{{ metric.unit }}</small>
                </span>
                <span class="report-board-card-foot">
                  <span>{{ boardTargetText(metric.key, metric.cell) }}</span>
                  <b>{{ boardRate(metric.cell?.rate) }}</b>
                </span>
                <span v-if="metric.cell?.rate != null" class="report-board-bar" aria-hidden="true">
                  <i :style="{ width: scaleWidth(metric.cell.rate) }"></i>
                </span>
                <span v-if="metric.attainment" class="report-board-attainment">
                  <template v-if="metric.attainment.total">
                    <i class="report-board-attainment-pie" aria-hidden="true" :style="{ '--attainment-share': metric.attainment.achieved / metric.attainment.total * 100 + '%' }"></i>
                    <span>达标 <b>{{ metric.attainment.achieved }}/{{ metric.attainment.total }} 人</b> · {{ metric.attainment.percentage.toFixed(1) }}%</span>
                  </template>
                  <template v-else>暂无可统计人员</template>
                </span>
              </button>
            </div>
          </section>

          <ReportAchievement v-if="node.highlight" :key="boardNodeKey(node)"
            :highlight="node.highlight" :period-label="node.period_label" :as-of="node.as_of"
            :scope-name="node.scope_name" :logo="logo" />

          <section v-if="teamRank.rows.length" class="report-board-teams" aria-labelledby="report-board-teams-title">
            <div class="report-board-section-head">
              <h2 id="report-board-teams-title">战队表现</h2>
              <span>{{ metricMeta(rankMetric).name }} · 按完成值排序</span>
            </div>
            <div class="report-board-rank-group">
              <button v-for="(row, index) in teamRank.rows" :key="boardNodeKey(row.node)" type="button"
                class="report-board-rank-row" @click="openChild(row.node)">
                <span class="report-board-rank-name"><small>{{ index + 1 }}</small>{{ row.node.scope_name }}</span>
                <span v-if="row.known" class="report-board-rank-bar" aria-hidden="true">
                  <i class="report-board-rank-zero" :style="{ left: teamRank.zero + '%' }"></i>
                  <i class="report-board-rank-fill" :class="{ 'is-negative': row.value < 0 }" :style="{ left: row.left + '%', width: row.width + '%' }"></i>
                </span>
                <span v-else class="report-board-rank-missing">数据缺失</span>
                <strong>{{ boardMetricValue(rankMetric, row.value, { compact: true }) }} <i class="report-board-chevron" aria-hidden="true"></i></strong>
              </button>
            </div>
          </section>
        </template>
        <p v-else class="report-board-state">此报告没有可用的看板数据。</p>
        <details v-if="report.content_md" class="report-board-original">
          <summary>查看原始报告文字</summary>
          <pre>{{ report.content_md }}</pre>
        </details>
      </template>
    </div>

    <dialog id="report-board-sales-sheet" ref="salesDialog" class="report-board-sheet"
      aria-labelledby="report-board-sales-title" @click.self="salesDialog.close()" @close="selectedMetric = null">
      <div class="report-board-sheet-content">
        <header class="report-board-sheet-head">
          <div class="report-board-section-head">
            <h2 id="report-board-sales-title" tabindex="-1">业务员明细数据</h2>
            <button type="button" class="report-board-close" aria-label="关闭明细" autofocus @click="salesDialog.close()">×</button>
          </div>
          <div class="report-board-metric-tabs" role="group" aria-label="对比指标">
            <button v-for="metric in METRICS" :key="metric.key" type="button"
              :aria-pressed="rankMetric === metric.key" @click="selectMetric(metric.key)">{{ metric.name }}</button>
          </div>
        </header>
        <template v-if="salesRows.length">
          <p v-if="node?.scope !== 'person'" class="report-board-rank-caption">按完成值从高到低排名</p>
          <ul class="report-board-sales-list" role="list">
            <li v-for="row in salesRows" :key="row.id" class="report-board-sales-row">
              <div class="report-board-sales-name">
                <span v-if="row.rank !== null" class="report-board-sales-rank">第 {{ row.rank }} 名</span>
                <strong>{{ row.name }}</strong>
                <span v-if="node?.scope === 'company' && row.team">{{ row.team }}</span>
              </div>
              <dl>
                <div><dt>完成值</dt><dd>{{ boardMetricValue(rankMetric, row.cell?.achieved, { compact: true }) }}</dd></div>
                <div><dt>目标值</dt><dd>{{ row.cell?.target == null ? '未设目标' : boardMetricValue(rankMetric, row.cell.target, { compact: true }) }}</dd></div>
                <div><dt>完成率</dt><dd>{{ boardRate(row.cell?.rate) }}</dd></div>
              </dl>
            </li>
          </ul>
        </template>
        <p v-else class="report-board-state">此报告未保存业务员明细数据。</p>
      </div>
    </dialog>
  </main>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { perfGoalApi } from '@/api/perfGoal'
import logo from '@/assets/leshine-logo-gold.png'
import { metricMeta } from './helpers.js'
import { METRICS, boardMetricValue, boardRate, boardProgress, boardNodeAt, boardNodeKey, boardTargetText, boardTeamRanking, boardSalesRows } from './reportBoardState.js'
import ReportAchievement from './components/ReportAchievement.vue'

const route = useRoute()
const report = ref(null)
const loading = ref(false)
const loadError = ref('')
const path = ref([])
const selectedMetric = ref(null)
const rankMetric = ref('gmv')
const boardStart = ref(null)
const scopeHeading = ref(null)
const salesDialog = ref(null)
let requestId = 0
const node = computed(() => boardNodeAt(report.value?.root, path.value))
const salesRows = computed(() => boardSalesRows(node.value, rankMetric.value))
const teamRank = computed(() => boardTeamRanking(node.value, rankMetric.value))
const cards = computed(() => METRICS.map(metric => {
  const cell = node.value?.metrics?.[metric.key]
  const [value, unit] = boardMetricValue(metric.key, cell?.achieved, { compact: true }).split(' ')
  return { ...metric, cell, value, unit, attainment: node.value?.attainment?.[metric.key] }
}))
const scaleWidth = rate => boardProgress(rate) + '%'
const breadcrumbs = computed(() => {
  if (!report.value?.root) return []
  const entries = [{ key: 'root', name: report.value.root.scope_name }]
  for (let depth = 1; depth <= path.value.length; depth += 1) {
    const child = boardNodeAt(report.value.root, path.value.slice(0, depth))
    if (child) entries.push({ key: path.value.slice(0, depth).join('/'), name: child.scope_name })
  }
  return entries
})

async function loadReport() {
  const current = ++requestId
  if (salesDialog.value?.open) salesDialog.value.close()
  loading.value = true
  loadError.value = ''
  report.value = null
  path.value = []
  selectedMetric.value = null
  rankMetric.value = 'gmv'
  try {
    const data = await perfGoalApi.reportBoard(route.params.id, { suppressToast: true })
    if (current === requestId) report.value = data
  } catch (error) {
    if (current === requestId) {
      const status = error?.response?.status
      loadError.value = status === 403 ? '你没有权限查看此报告。' : status === 404 ? '报告不存在或已不可访问。' : '报告读取失败，请重新加载。'
    }
  } finally {
    if (current === requestId) loading.value = false
  }
}
function openMetric(key) {
  selectMetric(key)
  salesDialog.value.showModal()
}
function selectMetric(key) {
  selectedMetric.value = key
  rankMetric.value = key
}
async function changeScope(newPath) {
  path.value = newPath
  await nextTick()
  scopeHeading.value?.focus({ preventScroll: true })
  boardStart.value?.scrollIntoView({ block: 'start' })
}
function openChild(child) {
  return changeScope([...path.value, boardNodeKey(child)])
}
function goToDepth(depth) {
  return changeScope(path.value.slice(0, depth))
}
watch(() => route.params.id, loadReport, { immediate: true })
onBeforeUnmount(() => { requestId += 1 })
</script>

<style src="./report-board.css"></style>
