<template>
  <div class="report-daily-chart">
    <figure v-if="plot.valid">
      <svg viewBox="0 0 340 192" role="img" :aria-label="`${metricMeta(metric).name}日贡献，金色为正数，红色为负数，横线为零`">
        <text x="4" y="12" class="chart-label">{{ boardMetricValue(metric, plot.max, { compact: true }) }}</text>
        <line x1="7" x2="333" :y1="plot.zero" :y2="plot.zero" class="zero-line" />
        <text x="335" :y="plot.zero - 3" text-anchor="end" class="chart-label">0</text>
        <g v-for="point in plot.points" :key="point.date">
          <rect v-if="point.finite && point.achieved !== 0" :x="point.x - plot.barWidth / 2" :y="point.y" :width="plot.barWidth" :height="Math.max(point.height, 1)" :class="point.achieved < 0 ? 'negative-bar' : 'positive-bar'">
            <title>{{ point.date }}：{{ boardMetricValue(metric, point.achieved) }}</title>
          </rect>
          <circle v-else-if="point.finite" :cx="point.x" :cy="plot.zero" r="2" class="zero-dot"><title>{{ point.date }}：0</title></circle>
          <text v-else :x="point.x" :y="plot.zero - 4" text-anchor="middle" class="missing-mark"><title>{{ point.date }}：数据缺失</title>?</text>
        </g>
        <text v-if="plot.min < 0" x="4" y="168" class="chart-label">{{ boardMetricValue(metric, plot.min, { compact: true }) }}</text>
        <text x="8" y="186" class="chart-label">{{ plot.rows[0].date.slice(5) }}</text>
        <text x="332" y="186" text-anchor="end" class="chart-label">{{ plot.rows.at(-1).date.slice(5) }}</text>
      </svg>
      <figcaption>正数 <span class="positive-key"></span>　负数 <span class="negative-key"></span>　圆点为 0，? 为缺项；未列日期不补 0。</figcaption>
    </figure>
    <p v-else>日明细没有有效数值，暂时无法绘图。</p>
    <label class="day-picker">查看某日
      <select v-model="selectedDate" aria-label="选择贡献日期">
        <option v-for="row in plot.rows" :key="row.date" :value="row.date">{{ row.date }}</option>
      </select>
    </label>
    <p class="selected-day" aria-live="polite">{{ selectedDate }} <strong>{{ selected?.achieved == null ? '数据缺失' : boardMetricValue(metric, selected?.achieved) }}</strong></p>
    <details>
      <summary>展开原始日明细（{{ rows.length }} 天）</summary>
      <ul><li v-for="row in plot.rows" :key="row.date"><span>{{ row.date }}</span><strong>{{ boardMetricValue(metric, row.achieved) }}</strong></li></ul>
    </details>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { metricMeta } from '../helpers.js'
import { boardDailyPlot, boardMetricValue } from '../reportBoardState.js'
const props = defineProps({ rows: { type: Array, required: true }, metric: { type: String, required: true } })
const plot = computed(() => boardDailyPlot(props.rows))
const selectedDate = ref('')
watch(() => [props.rows, props.metric], () => { selectedDate.value = plot.value.rows[0]?.date || '' }, { immediate: true })
const selected = computed(() => plot.value.rows.find(row => row.date === selectedDate.value))
</script>

<style scoped>
.report-daily-chart { padding: 12px; background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 12px; }
figure { margin: 0; }
svg { display: block; width: 100%; height: auto; overflow: visible; }
.chart-label { fill: var(--text-secondary); font-size: 10px; font-family: inherit; }
.zero-line { stroke: var(--text-secondary); stroke-width: 1; }
.positive-bar, .zero-dot { fill: var(--color-primary); }
.negative-bar { fill: var(--button-danger); }
.missing-mark { fill: var(--text-secondary); font-size: 12px; }
figcaption { font-size: 11px; color: var(--text-secondary); line-height: 1.7; }
.positive-key, .negative-key { display: inline-block; width: 9px; height: 9px; background: var(--color-primary); }
.negative-key { background: var(--button-danger); }
.day-picker { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 10px; font-size: 12px; }
select { min-height: 44px; max-width: 70%; padding: 8px; color: var(--text-primary); background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 8px; font: inherit; }
.selected-day { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; font-size: 13px; }
summary { min-height: 44px; display: list-item; align-content: center; cursor: pointer; font-size: 12px; color: var(--text-secondary); }
ul { padding: 0; margin: 0; list-style: none; }
li { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 10px 0; font-size: 12px; border-top: 1px solid var(--border-color); }
</style>
