<template>
  <div class="perf-goal-page">
    <div class="pg-push-grid">
      <ReportRuleCard :schedule="schedule" />
      <ReportTimeline :schedule="schedule" />
    </div>

    <DeliveryLedger ref="ledger" @preview="openPreview" @resent="refreshPreview" />

    <el-drawer v-model="previewVisible" class="pg-report-drawer" title="报告预览" size="640px" destroy-on-close>
      <div v-loading="previewLoading">
        <ReportPreviewCard v-if="preview" :report="preview" />
        <el-empty v-else-if="!previewLoading" description="报告内容加载失败" :image-size="96" />
        <div v-if="preview" style="margin-top:16px;display:flex;justify-content:flex-end;gap:10px">
          <el-button type="primary" :loading="resending" @click="resend">补发此报告</el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { notifyFeedback } from '@/utils/feedback'
import { perfGoalApi } from '@/api/perfGoal'
import { resendReportWithFeedback } from './reportDelivery.js'
import ReportRuleCard from './components/ReportRuleCard.vue'
import ReportTimeline from './components/ReportTimeline.vue'
import ReportPreviewCard from './components/ReportPreviewCard.vue'
import DeliveryLedger from './components/DeliveryLedger.vue'

const schedule = ref(null)
const ledger = ref(null)
const previewVisible = ref(false), previewLoading = ref(false), resending = ref(false)
const preview = ref(null)
let previewRequest = 0

async function loadSchedule() {
  try {
    schedule.value = await perfGoalApi.reportSchedule({ suppressToast: true })
  } catch {
    schedule.value = null
  }
}
async function openPreview(row) {
  const request = ++previewRequest
  previewVisible.value = true
  previewLoading.value = true
  preview.value = null
  try {
    const report = await perfGoalApi.report(row.id, { suppressToast: true })
    if (request === previewRequest) preview.value = report
  } catch { /* 空态由 drawer 内展示 */ } finally {
    if (request === previewRequest) previewLoading.value = false
  }
}
async function resend() {
  if (!preview.value?.id) return
  resending.value = true
  try {
    const id = preview.value.id
    await resendReportWithFeedback(id, perfGoalApi, notifyFeedback)
    await Promise.all([ledger.value?.reload(), refreshPreview(id)])
  } finally {
    resending.value = false
  }
}
async function refreshPreview(id) {
  if (previewVisible.value && preview.value?.id === id) await openPreview({ id })
}
onMounted(loadSchedule)
</script>

<style src="./perf-goal.css"></style>
