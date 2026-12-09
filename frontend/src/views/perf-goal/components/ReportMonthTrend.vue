<template>
  <section v-if="bars.length > 1" class="report-board-block" aria-labelledby="report-board-trend-title">
    <div class="report-board-section-head">
      <h2 id="report-board-trend-title">每月完成情况</h2>
      <span>浅色是当月目标<template v-if="bars.length"> · 单位：{{ bars[0].unit }}</template></span>
    </div>
    <div class="report-board-card report-board-trend">
      <div class="report-board-metric-tabs" role="group" aria-label="选择指标">
        <button v-for="metric in METRICS" :key="metric.key" type="button"
          :aria-pressed="selected === metric.key" @click="selected = metric.key">{{ metric.name }}</button>
      </div>
      <ol class="report-board-trend-bars" role="list">
        <li v-for="bar in bars" :key="bar.month" :class="['is-' + bar.level, { 'is-open': !bar.complete }]"
          :aria-label="`${bar.month}月 完成 ${bar.label} ${bar.unit}，目标 ${bar.targetLabel}，完成率 ${bar.rate}${bar.complete ? '' : '（本月进行中）'}`">
          <span class="report-board-trend-value" :class="{ 'is-negative': bar.negative }" aria-hidden="true">{{ bar.label }}</span>
          <span class="report-board-trend-plot" aria-hidden="true">
            <i v-if="bar.target != null" class="report-board-trend-target" :style="{ height: bar.target + '%' }"></i>
            <i class="report-board-trend-actual" :style="{ height: bar.actual + '%' }"></i>
          </span>
          <span class="report-board-trend-month" aria-hidden="true">{{ bar.month }}月</span>
          <span class="report-board-trend-dot" aria-hidden="true"></span>
        </li>
      </ol>
      <p class="report-board-legend">
        <span class="is-green">达标</span><span class="is-amber">差一点</span><span class="is-red">不到 80%</span>
      </p>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import { METRICS, boardTrend } from '../reportBoardState.js'

const props = defineProps({ node: { type: Object, required: true } })
const selected = ref('new_sign')
const bars = computed(() => boardTrend(props.node, selected.value))
</script>
