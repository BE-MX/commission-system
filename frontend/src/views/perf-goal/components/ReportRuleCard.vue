<template>
  <div class="pg-card" style="margin-bottom:0">
    <div class="pg-card-title"><h2>推送规则</h2></div>
    <div class="pg-rule-line">
      <span class="pg-big">{{ cronText }}</span>
      <span class="pg-badge pg-blue"><span class="pg-dot"></span>AI 智能评估与建议</span>
    </div>
    <div class="pg-countdown" v-if="schedule?.next_run_at">
      下次推送：<b>{{ formatBeijingDateTime(schedule.next_run_at) }}</b>（{{ remainText }}） · 10日/20日统计当月，1日统计上月全月 · 北京时间
    </div>
    <div class="pg-countdown" v-else>推送计划未配置或后端尚未接入。</div>
    <div class="pg-countdown">仅通过钉钉个人工作通知发送；未绑定钉钉账号时不发送，请先绑定账号。</div>
    <div class="pg-role-cards">
      <div class="pg-role-card">
        <h4><span class="pg-r-ico" style="background:var(--pg-primary)">员</span>业务员</h4>
        <p>① 已设置年度目标人员的本人月度目标完成情况（新签、GMV、复购客户、复购金额）；② AI 评估与建议。</p>
      </div>
      <div class="pg-role-card">
        <h4><span class="pg-r-ico" style="background:var(--pg-purple)">组</span>组长（队长）</h4>
        <p>① 已设置年度目标时展示本人完成情况；② 所属战队整体汇总；③ 已设置年度目标的战队成员明细；④ AI 评估与建议。</p>
      </div>
      <div class="pg-role-card">
        <h4><span class="pg-r-ico" style="background:var(--pg-teal)">管</span>管理层</h4>
        <p>管理员、主管和人资行政接收公司战报，内容包括公司和各战队的完成情况、已设置年度目标人员的个人明细及 AI 评估与建议。</p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatBeijingDateTime } from '@/utils/datetime'

const props = defineProps({
  schedule: { type: Object, default: null },
})
const cronText = computed(() => {
  const cron = props.schedule?.cron
  if (!cron) return '每月 1 / 10 / 20 日 09:00 自动生成并推送'
  return cronTextMap(cron)
})
function cronTextMap(cron) {
  if (cron === '0 9 1,10,20 * *') return '每月 1 / 10 / 20 日 09:00 自动生成并推送'
  return `推送计划：${cron}`
}
const remainText = computed(() => {
  const at = props.schedule?.next_run_at
  if (!at) return ''
  const diff = new Date(at).getTime() - Date.now()
  if (diff <= 0) return '即将推送'
  const days = Math.floor(diff / 86400000)
  const hours = Math.floor((diff % 86400000) / 3600000)
  return days > 0 ? `距今 ${days} 天 ${hours} 小时` : `距今 ${hours} 小时`
})
</script>
