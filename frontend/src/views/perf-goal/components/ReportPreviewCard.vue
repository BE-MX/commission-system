<template>
  <div class="pg-dd-card">
    <div class="pg-dd-head" :style="{ background: headColor }">
      <span class="pg-dd-robot">🤖</span>
      <div class="pg-dd-app">绩效战报<small>个人工作通知 · {{ scopeLabel }}</small></div>
      <span class="pg-dd-time">{{ report?.slot || '' }}</span>
    </div>
    <div class="pg-dd-body">
      <h3>{{ title }}</h3>
      <!-- eslint-disable-next-line vue/no-v-html -->
      <div class="pg-dd-md" v-html="html"></div>
    </div>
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
import { computed } from 'vue'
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

function deliveryText(d) {
  const at = d.sent_at ? ` ${formatBeijingDateTime(d.sent_at)}` : ''
  const retry = d.attempts > 1 ? `（第 ${d.attempts} 次）` : ''
  return `${d.status === 'sent' ? '✓' : '⚠'} ${deliverySummary(d)}${retry}${at}`
}
const deliveryClass = d => (d.status === 'sent' ? 'pg-ok' : 'pg-warn')
</script>
