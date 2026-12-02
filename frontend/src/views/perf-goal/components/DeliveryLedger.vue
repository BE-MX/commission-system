<template>
  <div class="pg-card">
    <div class="pg-card-title"><h2>投递台账</h2><span class="pg-note">每期每接收人一行；支持预览与补发</span></div>
    <div class="pg-filter-bar">
      <label>期次</label>
      <el-input v-model="slotFilter" clearable placeholder="如 2026-10-20" class="pg-w-150" @change="search" />
      <label>范围</label>
      <el-select v-model="scopeFilter" clearable placeholder="全部" class="pg-w-130" @change="search">
        <el-option label="业务员" value="person" />
        <el-option label="组长/战队" value="leader" />
        <el-option label="管理层/整体" value="company" />
      </el-select>
      <span class="pg-sum">共 <b>{{ total }}</b> 条投递记录</span>
    </div>
    <div class="pg-table-wrap" v-loading="loading">
      <table class="pg-tbl">
        <thead>
          <tr>
            <th>期次</th><th>报告类型</th><th>接收人</th><th>战队</th><th>生成时间</th><th>生成状态</th><th>投递状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id">
            <td>{{ r.slot }}</td>
            <td>{{ scopeLabel(r.scope) }}</td>
            <td>{{ r.user_name || '—' }}</td>
            <td>{{ r.team_name || '—' }}</td>
            <td>{{ r.created_at ? formatBeijingDateTime(r.created_at) : '—' }}</td>
            <td><span class="pg-tag" :class="statusClass(r.status)">{{ statusText(r.status) }}</span></td>
            <td class="pg-delivery-status">
              <div v-for="(d, index) in r.deliveries || []" :key="index" :class="d.status === 'failed' ? 'pg-cell-difference' : 'pg-note'">{{ deliverySummary(d) }}</div>
              <span v-if="!r.deliveries?.length" class="pg-note">暂无投递记录</span>
            </td>
            <td>
              <el-button @click="$emit('preview', r)">预览</el-button>
              <el-button :loading="resending === r.id" @click="resend(r)">补发</el-button>
            </td>
          </tr>
          <tr v-if="!rows.length && !loading"><td colspan="8" class="pg-empty">暂无投递记录</td></tr>
        </tbody>
      </table>
    </div>
    <div class="pg-pager">
      <span>每页 {{ pageSize }} 条 · 共 {{ total }} 条</span>
      <button :disabled="page <= 1" @click="changePage(page - 1)">‹</button>
      <button :disabled="page >= pages" @click="changePage(page + 1)">›</button>
    </div>
    <div class="pg-footnote">仅通过钉钉个人工作通知发送；未绑定钉钉账号时不发送，请先绑定账号。群通道记录仅供查看历史。</div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { notifyFeedback } from '@/utils/feedback'
import { perfGoalApi } from '@/api/perfGoal'
import { formatBeijingDateTime } from '@/utils/datetime'
import { deliverySummary, resendReportWithFeedback } from '../reportDelivery.js'

const emit = defineEmits(['preview', 'resent'])

const rows = ref([]), total = ref(0), loading = ref(false)
const page = ref(1), pageSize = 15
const slotFilter = ref(''), scopeFilter = ref('')
const resending = ref(null)

const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const scopeLabel = s => ({ person: '业务员报告', leader: '组长报告', team: '组长报告', company: '管理层报告' }[s] || s || '—')
const statusText = s => ({ generated: '已生成', sent: '已发送', failed: '失败', pending: '待发送', sending: '发送中', degraded: '历史群提醒', uncertain: '状态待核对' }[s] || s || '—')
const statusClass = s => ({ generated: 'pg-green', sent: 'pg-green', degraded: 'pg-amber', failed: 'pg-orange', uncertain: 'pg-orange' }[s] || 'pg-gray')

async function load() {
  loading.value = true
  try {
    const res = await perfGoalApi.reports({
      slot: slotFilter.value || undefined,
      scope: scopeFilter.value || undefined,
      page: page.value,
      page_size: pageSize,
    }, { suppressToast: true })
    rows.value = res.rows || []
    total.value = res.total ?? rows.value.length
  } catch {
    rows.value = []; total.value = 0
  } finally {
    loading.value = false
  }
}
function search() { page.value = 1; load() }
function changePage(p) { if (p >= 1 && p <= pages.value) { page.value = p; load() } }
async function resend(r) {
  resending.value = r.id
  try {
    await resendReportWithFeedback(r.id, perfGoalApi, notifyFeedback)
    emit('resent', r.id)
    await load()
  } finally {
    resending.value = null
  }
}
onMounted(load)
defineExpose({ reload: load })
</script>
