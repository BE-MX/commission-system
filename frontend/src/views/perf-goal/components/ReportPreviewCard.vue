<template>
  <div class="pg-dd-card">
    <div class="pg-dd-head" :style="{ background: headColor }">
      <div class="pg-dd-app">绩效战报<small>个人工作通知 · {{ scopeLabel }}</small></div>
      <span class="pg-dd-time">{{ report?.slot || '' }}</span>
    </div>
    <div class="pg-dd-body">
      <h3>{{ title }}</h3>
      <img v-if="imageUrl" class="pg-notice-image" :src="imageUrl" :alt="title + '关键指标截图'">
      <p v-else role="status">{{ imageState }}</p>
      <router-link :to="{ name: 'PerfReportBoard', params: { id: report.id } }" class="pg-notice-link">
        查看当期看板与数据明细
      </router-link>
    </div>
    <details v-if="report?.content_md" class="pg-report-text">
      <summary>查看当期分析原文</summary>
      <!-- eslint-disable-next-line vue/no-v-html -->
      <div class="pg-dd-md" v-html="html"></div>
    </details>
    <div class="pg-dd-foot">
      <template v-if="report?.deliveries?.length">
        <span v-for="(d, i) in report.deliveries" :key="i" :class="deliveryClass(d)">
          {{ deliveryText(d) }}
        </span>
      </template>
      <span v-else>暂无投递记录</span>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { perfGoalApi } from '@/api/perfGoal'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { formatBeijingDateTime } from '@/utils/datetime'
import { deliverySummary } from '../reportDelivery.js'

marked.setOptions({ gfm: true, breaks: true })

const props = defineProps({
  report: { type: Object, default: null },
})
const scopeLabel = computed(() => ({ person: '业务员版', leader: '组长版', team: '组长版', company: '管理层版' }[props.report?.scope] || props.report?.scope || '报告'))
const headColor = computed(() => ({ person: 'var(--pg-dd-blue)', leader: 'var(--pg-purple)', team: 'var(--pg-purple)', company: 'var(--pg-teal)' }[props.report?.scope] || 'var(--pg-dd-blue)'))
const title = computed(() => {
  const r = props.report
  if (!r) return '绩效战报'
  const target = r.scope === 'company' ? '公司整体' : r.scope === 'leader' ? [r.team_name, r.user_name].filter(Boolean).join(' · ') || '组长' : r.user_name || r.team_name || '业务员'
  return `绩效战报 · ${target} · ${r.slot || ''}`
})
const html = computed(() => DOMPurify.sanitize(marked.parse(props.report?.content_md || '*暂无内容*')))
const imageUrl = ref('')
const imageState = ref('')
watch(() => props.report?.id, async (id, _, onCleanup) => {
  const controller = new AbortController()
  let url = ''
  onCleanup(() => {
    controller.abort()
    if (url) URL.revokeObjectURL(url)
  })
  imageUrl.value = ''
  if (!id) return
  imageState.value = '正在加载看板截图…'
  try {
    const blob = await perfGoalApi.reportBoardImage(id, { signal: controller.signal, suppressToast: true })
    if (controller.signal.aborted) return
    if (!blob?.type?.startsWith('image/')) throw new Error('Unrecognized report image')
    url = URL.createObjectURL(blob)
    imageUrl.value = url
  } catch {
    if (!controller.signal.aborted) imageState.value = '截图暂时无法显示，可打开当期看板或查看原文。'
  }
}, { immediate: true })

function deliveryText(d) {
  const at = d.sent_at ? ` ${formatBeijingDateTime(d.sent_at)}` : ''
  const retry = d.attempts > 1 ? `（第 ${d.attempts} 次）` : ''
  return `${d.status === 'sent' ? '✓' : '⚠'} ${deliverySummary(d)}${retry}${at}`
}
const deliveryClass = d => (d.status === 'sent' ? 'pg-ok' : 'pg-warn')
</script>
