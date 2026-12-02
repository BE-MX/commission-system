<template>
  <main ref="boardStart" class="report-board">
    <div v-if="loading" class="report-board-state" role="status">正在读取报告…</div>
    <div v-else-if="loadError" class="report-board-state" role="alert">
      <p>{{ loadError }}</p>
      <el-button @click="loadReport">重新加载</el-button>
    </div>
    <template v-else-if="report">
      <el-alert v-if="report.notice" :title="report.notice" type="info" :closable="false" show-icon />
      <template v-if="node">
        <nav v-if="breadcrumbs.length > 1" class="report-board-breadcrumb" aria-label="报告范围">
          <button v-for="(entry, index) in breadcrumbs" :key="entry.key" :disabled="index === breadcrumbs.length - 1" @click="goToDepth(index)">{{ entry.name }}</button>
        </nav>
        <header class="report-board-header">
          <h1>{{ node.period_label }}</h1>
          <p ref="scopeHeading" class="report-board-scope" tabindex="-1">{{ node.scope_name }} · 绩效报告</p>
          <p>{{ node.start }} 至 {{ node.end }}</p>
          <p>统计截止 {{ node.as_of }}<template v-if="node.time_progress != null"> · 时间进度 {{ boardRate(node.time_progress) }}</template></p>
        </header>
        <section aria-labelledby="report-board-metrics-title">
          <h2 id="report-board-metrics-title" ref="overviewHeading" class="report-board-scroll-target" tabindex="-1">业绩概览</h2>
          <div class="report-board-metrics">
            <button v-for="metric in METRICS" :key="metric.key" class="report-board-metric" :class="{ 'is-complete': node.metrics?.[metric.key]?.rate >= 1, 'is-selected': selectedMetric === metric.key }" :aria-expanded="selectedMetric === metric.key" @click="openMetric(metric.key)">
              <span class="report-board-metric-label">{{ metric.name }} <span aria-hidden="true">›</span></span>
              <strong>{{ boardMetricValue(metric.key, node.metrics?.[metric.key]?.achieved, { compact: true }) }}</strong>
              <span>完成率 <b>{{ boardRate(node.metrics?.[metric.key]?.rate) }}</b></span>
              <span class="report-board-bar" aria-hidden="true"><i :style="{ width: `${boardProgress(node.metrics?.[metric.key]?.rate)}%` }"></i></span>
              <span class="report-board-card-foot"><span>{{ boardTargetText(metric.key, node.metrics?.[metric.key]) }}</span><span>{{ selectedMetric === metric.key ? '收起' : '明细 ›' }}</span></span>
              <span v-if="node.attainment?.[metric.key]" class="report-board-attainment">
                <template v-if="node.attainment[metric.key].total">
                  <i class="report-board-attainment-pie" aria-hidden="true" :style="{ '--attainment-share': `${node.attainment[metric.key].achieved / node.attainment[metric.key].total * 100}%` }"></i>
                  <span>达标 {{ node.attainment[metric.key].achieved }} / {{ node.attainment[metric.key].total }} 人 <b>{{ node.attainment[metric.key].percentage.toFixed(1) }}%</b></span>
                </template>
                <template v-else>暂无可统计人员</template>
              </span>
            </button>
          </div>
          <p v-if="gaps.length" class="report-board-gaps">{{ gaps.join('；') }}。</p>
        </section>
        <section v-if="selectedMetric || salesRows.length" class="report-board-section" aria-labelledby="report-board-sales-title">
          <div class="report-board-rank-heading">
            <h2 id="report-board-sales-title" ref="salesHeading" class="report-board-scroll-target" tabindex="-1">业务员明细数据</h2>
            <button v-if="selectedMetric" class="report-board-back" @click="closeMetric">返回概览</button>
            <label>
              <span id="report-board-sales-metric">指标</span>
              <select aria-labelledby="report-board-sales-metric" :value="rankMetric" @change="selectMetric($event.target.value)">
                <option v-for="metric in METRICS" :key="metric.key" :value="metric.key">{{ metric.name }}</option>
              </select>
            </label>
          </div>
          <template v-if="salesRows.length">
            <p v-if="node.scope !== 'person'" class="report-board-rank-caption">按完成值从高到低排名</p>
            <ul class="report-board-sales-list" role="list">
              <li v-for="row in salesRows" :key="row.id" class="report-board-sales-row">
                <div class="report-board-sales-name">
                  <span v-if="row.rank !== null" class="report-board-sales-rank">第 {{ row.rank }} 名</span>
                  <strong>{{ row.name }}</strong>
                  <span v-if="node.scope === 'company' && row.team">{{ row.team }}</span>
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
        </section>
        <section v-if="teamRank.rows.length" class="report-board-section" aria-labelledby="report-board-teams-title">
          <h2 id="report-board-teams-title">战队表现</h2>
          <div class="report-board-rank-group">
            <div class="report-board-rank-caption"><span>{{ metricMeta(rankMetric).name }} · 按完成值排序</span><span>{{ metricMeta(rankMetric).money ? '万美元 / USD' : '个' }}</span></div>
            <button v-for="(row, index) in teamRank.rows" :key="boardNodeKey(row.node)" class="report-board-rank-row" @click="openChild(row.node)">
              <span class="report-board-rank-name"><small>{{ String(index + 1).padStart(2, '0') }}</small><span>{{ row.node.scope_name }}</span></span>
              <span v-if="row.known" class="report-board-rank-bar" aria-hidden="true"><i class="report-board-rank-zero" :style="{ left: `${teamRank.zero}%` }"></i><i class="report-board-rank-fill" :class="{ 'is-negative': row.value < 0 }" :style="{ left: `${row.left}%`, width: `${row.width}%` }"></i></span><span v-else class="report-board-rank-missing">数据缺失</span>
              <strong>{{ boardMetricValue(rankMetric, row.value, { compact: true }) }} <span aria-hidden="true">›</span></strong>
            </button>
          </div>
        </section>
      </template>
      <div v-else class="report-board-state">此报告没有可用的看板数据。</div>
      <details v-if="report.content_md" class="report-board-original">
        <summary>查看原始报告文字</summary>
        <pre>{{ report.content_md }}</pre>
      </details>
    </template>
  </main>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { perfGoalApi } from '@/api/perfGoal'
import { metricMeta } from './helpers.js'
import { METRICS, boardMetricValue, boardRate, boardProgress, boardNodeAt, boardNodeKey, boardTargetText, boardGapText, boardTeamRanking, boardSalesRows } from './reportBoardState.js'

const route = useRoute()
const report = ref(null)
const loading = ref(false)
const loadError = ref('')
const path = ref([])
const selectedMetric = ref(null)
const rankMetric = ref('gmv')
const boardStart = ref(null)
const scopeHeading = ref(null)
const overviewHeading = ref(null)
const salesHeading = ref(null)
let requestId = 0
const node = computed(() => boardNodeAt(report.value?.root, path.value))
const salesRows = computed(() => boardSalesRows(node.value, rankMetric.value))
const teamRank = computed(() => boardTeamRanking(node.value, rankMetric.value))
const gaps = computed(() => METRICS.map(metric => {
  const cell = node.value?.metrics?.[metric.key]
  const text = boardGapText(metric.key, cell)
  return text && cell.achieved < cell.target ? `${metric.name}${text}` : ''
}).filter(Boolean))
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
async function reveal(heading, scrollTarget = heading) {
  await nextTick()
  heading.value?.focus({ preventScroll: true })
  scrollTarget.value?.scrollIntoView({ block: 'start' })
}
function openMetric(key) {
  if (selectedMetric.value === key) {
    selectedMetric.value = null
    return
  }
  selectMetric(key)
  return reveal(salesHeading)
}
function selectMetric(key) {
  selectedMetric.value = key
  rankMetric.value = key
}
function closeMetric() {
  selectedMetric.value = null
  return reveal(overviewHeading)
}
function changeScope(newPath) {
  path.value = newPath
  selectedMetric.value = null
  return reveal(scopeHeading, boardStart)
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

<style scoped>
.report-board { box-sizing: border-box; width: 100%; min-width: 0; max-width: 1200px; margin-inline: auto; padding: 16px max(16px, env(safe-area-inset-right)) max(24px, env(safe-area-inset-bottom)) max(16px, env(safe-area-inset-left)); color: var(--text-primary); font-variant-numeric: tabular-nums; }
.report-board h1 { font-size: 25px; line-height: 1.35; margin: 8px 0; overflow-wrap: anywhere; }
.report-board h2 { font-size: 15px; margin: 0 0 12px; }
.report-board header p { color: var(--text-secondary); font-size: 12px; margin: 4px 0; overflow-wrap: anywhere; }
.report-board-header { margin-bottom: 16px; }
.report-board .report-board-scope { font-size: 13px; color: var(--text-primary); margin-bottom: 8px; }
.report-board button { font: inherit; color: inherit; cursor: pointer; }
.report-board-breadcrumb { display: flex; flex-wrap: wrap; gap: 8px; margin-block: 12px; }
.report-board-breadcrumb button { min-height: 44px; padding: 8px 12px; border: 1px solid var(--border-color); border-radius: 8px; background: var(--card-bg); }
.report-board-breadcrumb button:disabled { cursor: default; font-weight: 600; }
.report-board-metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.report-board-metric { display: flex; flex-direction: column; align-items: stretch; gap: 8px; min-width: 0; text-align: left; padding: 14px 12px; background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 12px; overflow-wrap: anywhere; }
.report-board-metric { font-size: 12px; box-shadow: 0 2px 6px rgb(26 26 46 / 3%); }
.report-board-metric-label { display: flex; justify-content: space-between; color: var(--text-secondary); }
.report-board-metric strong { font-size: clamp(19px, 5vw, 28px); line-height: 1.25; letter-spacing: -.5px; }
.report-board-metric > span:not(.report-board-bar) { line-height: 1.4; }
.report-board-card-foot { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px; color: var(--text-secondary); font-size: 11px; }
.report-board-card-foot > span:last-child { color: var(--tag-gold-text); }
.report-board-attainment { display: flex; align-items: center; gap: 8px; padding-top: 8px; border-top: 1px solid var(--border-color); color: var(--text-secondary); font-size: 11px; }
.report-board-attainment-pie { flex: 0 0 32px; height: 32px; border-radius: 50%; background: conic-gradient(var(--button-success) 0 var(--attainment-share), var(--border-color) var(--attainment-share) 100%); }
.report-board-attainment b { display: block; color: var(--text-primary); font-size: 13px; }
.report-board-metric.is-selected { border-color: var(--color-primary); }
.report-board button:focus-visible { outline: 3px solid var(--color-primary); outline-offset: 3px; }
.report-board-metric.is-complete .report-board-bar i { background: var(--button-success); }
.report-board-bar { display: block; height: 5px; background: var(--page-bg); border-radius: 4px; overflow: hidden; }
.report-board-bar i { display: block; height: 100%; background: var(--color-primary); }
.report-board-section { margin-top: 20px; }
.report-board-scroll-target { scroll-margin-top: 16px; }
.report-board .report-board-back { min-height: 44px; padding: 4px 8px; border: 0; background: transparent; color: var(--tag-gold-text); font-size: 12px; }
.report-board-gaps { color: var(--text-secondary); font-size: 12px; line-height: 1.7; margin: 10px 0 0; }
.report-board-rank-heading { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.report-board-rank-heading h2 { margin: 0; }
.report-board-rank-heading label { display: flex; align-items: center; gap: 8px; font-size: 11px; color: var(--text-secondary); }
.report-board-rank-heading select { min-height: 44px; padding: 8px; background: var(--card-bg); color: var(--text-primary); border: 1px solid var(--border-color); border-radius: 8px; font: inherit; }
.report-board-rank-group { padding: 12px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg); margin-bottom: 10px; }
.report-board-rank-caption { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; color: var(--text-secondary); font-size: 10px; margin-bottom: 4px; }
.report-board-sales-list { display: grid; gap: 8px; margin: 8px 0 0; padding: 0; list-style: none; }
.report-board-sales-row { padding: 12px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg); }
.report-board-sales-name { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; font-size: 13px; overflow-wrap: anywhere; }
.report-board-sales-name span { color: var(--text-secondary); font-size: 12px; }
.report-board-sales-name .report-board-sales-rank { color: var(--tag-gold-text); font-weight: 600; }
.report-board-sales-row dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 10px 0 0; }
.report-board-sales-row dt { font-size: 11px; color: var(--text-secondary); }
.report-board-sales-row dd { margin: 4px 0 0; font-size: 13px; font-weight: 600; overflow-wrap: anywhere; }
.report-board-rank-row { display: grid; grid-template-columns: minmax(66px, .9fr) minmax(30px, 1fr) minmax(100px, 1.3fr); align-items: center; gap: 8px; min-height: 44px; width: 100%; padding: 7px 0; border: 0; text-align: left; background: transparent; }
.report-board-rank-name { display: flex; gap: 6px; min-width: 0; font-size: 12px; }
.report-board-rank-name small { color: var(--text-secondary); font-size: 10px; }
.report-board-rank-name > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.report-board-rank-row strong { text-align: right; font-size: 11px; overflow-wrap: anywhere; }
.report-board-rank-bar { display: block; position: relative; height: 6px; background: var(--page-bg); border-radius: 4px; }
.report-board-rank-fill { position: absolute; top: 0; height: 100%; background: var(--color-primary); border-radius: 4px; }
.report-board-rank-fill.is-negative { background: var(--button-danger); }
.report-board-rank-zero { position: absolute; top: -3px; height: 12px; width: 1px; background: var(--text-secondary); }
.report-board-rank-missing { color: var(--text-secondary); font-size: 10px; }
.report-board-state { padding: 20px 0; }
.report-board-original { margin-top: 24px; }
.report-board-original summary { cursor: pointer; min-height: 44px; }
.report-board-original pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.6; }
@media (min-width: 768px) { .report-board-metrics { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
</style>
