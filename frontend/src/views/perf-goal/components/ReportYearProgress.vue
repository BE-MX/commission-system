<template>
  <section v-if="rows.length" class="report-board-block" aria-labelledby="report-board-year-title">
    <div class="report-board-section-head">
      <h2 id="report-board-year-title">全年进度</h2>
      <span>竖线是按计划此时应到的位置</span>
    </div>
    <ul class="report-board-card report-board-year" role="list">
      <li v-for="row in rows" :key="row.key" :class="'is-' + row.level">
        <div class="report-board-year-head">
          <strong>{{ row.name }}</strong>
          <span>{{ row.achieved }} / {{ row.target }}</span>
          <b class="report-board-level-text">{{ row.rate }}</b>
        </div>
        <span class="report-board-year-bar" aria-hidden="true">
          <i :style="{ width: row.progress + '%' }"></i>
          <em v-if="row.plan != null" :style="{ left: row.plan + '%' }"></em>
        </span>
        <p v-if="row.planText" class="report-board-year-plan">{{ row.planText }}</p>
      </li>
    </ul>

    <div class="report-board-section-head report-board-subhead">
      <h2>剩余目标</h2>
      <span>{{ monthsLeftText }}</span>
    </div>
    <ul class="report-board-remaining" role="list">
      <li v-for="row in rows" :key="row.key" class="report-board-card">
        <span>{{ row.name }}</span>
        <strong>{{ row.remaining }}</strong>
        <small v-if="row.done">全年目标已完成</small>
        <small v-else-if="row.monthlyNeed">每月需完成 <b>{{ row.monthlyNeed }}</b></small>
        <small v-else>今年已结束，目标未完成</small>
      </li>
    </ul>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { boardYearRows } from '../reportBoardState.js'

const props = defineProps({ node: { type: Object, required: true } })
const rows = computed(() => boardYearRows(props.node))
const monthsLeftText = computed(() => {
  const left = props.node.progress?.months_left
  if (!left) return '今年已结束'
  const open = props.node.as_of !== props.node.end
  return open ? `含本月还剩 ${left} 个月` : `今年还剩 ${left} 个月`
})
</script>
