<template>
  <div class="page-container public-reactivation">
    <div class="page-header">
      <div>
        <h2 class="page-title">公海激活</h2>
        <p class="page-desc">池内客户的人工七轮序列：审批草稿、打卡记录联系，客户回复后升入私海。</p>
      </div>
      <div class="header-actions">
        <el-button v-permission="'public_reactivation:write'" type="primary" @click="openEnroll">入册客户</el-button>
        <el-button disabled title="后续阶段开放">批量一键背调（后续阶段）</el-button>
      </div>
    </div>

    <div class="kpi-row">
      <div v-for="card in kpiCards" :key="card.key" class="kpi-card" :class="`kpi-${card.key}`">
        <span class="kpi-label">{{ card.label }}</span>
        <span class="kpi-value">{{ card.value }}</span>
      </div>
    </div>

    <div class="overdue-panel">
      <div class="panel-head">
        <span class="panel-title">延误待处理</span>
        <span class="panel-meta">{{ overview.overdue_total }} 轮超期未打卡</span>
      </div>
      <p v-if="!overview.overdue_steps.length" class="hint">当前没有延误轮次。</p>
      <ul v-else class="overdue-list">
        <li v-for="row in overview.overdue_steps" :key="`${row.item_id}-${row.step_no}`">
          <el-button link type="primary" @click="openDetail(row.item_id)">
            客户 {{ row.customer_id }} · 第 {{ row.step_no }} 轮 · 计划 {{ row.planned_date }}
          </el-button>
        </li>
      </ul>
    </div>

    <div class="filter-bar">
      <el-radio-group v-model="statusTab" @change="applyTab">
        <el-radio-button label="">全部</el-radio-button>
        <el-radio-button v-for="s in ITEM_STATUSES" :key="s" :label="s">{{ s }}</el-radio-button>
      </el-radio-group>
      <el-input-number v-model="batchFilter" :min="1" controls-position="right" placeholder="批次ID" class="filter-field" @change="search" />
      <el-button @click="resetBatch">重置</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" class="mb-12" />

    <el-table v-loading="loading" :data="list" border class="list-table" v-sticky-scrollbar>
      <el-table-column prop="customer_id" label="客户ID" min-width="120" />
      <el-table-column prop="batch_id" label="批次ID" min-width="110" />
      <el-table-column label="状态" min-width="120">
        <template #default="{ row }">
          <el-tag :type="STATUS_TYPE[row.status] || 'info'" size="small">{{ row.status }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="序列起始" min-width="130">
        <template #default="{ row }">{{ row.sequence_started_on || '—' }}</template>
      </el-table-column>
      <el-table-column label="升入私海" min-width="170">
        <template #default="{ row }">{{ row.upgraded_at ? formatBeijingDateTime(row.upgraded_at) : '—' }}</template>
      </el-table-column>
      <el-table-column label="操作" min-width="100" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openDetail(row.id)">查看</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pagination-wrap">
      <el-pagination
        v-model:current-page="page" v-model:page-size="pageSize" :total="total"
        :page-sizes="[20, 50, 100]" layout="total,sizes,prev,pager,next"
        class="pager" @current-change="handlePageChange" @size-change="handleSizeChange"
      />
    </div>

    <el-dialog v-model="enrollVisible" title="入册客户" width="480" :close-on-click-modal="false">
      <el-form label-position="top">
        <el-form-item label="选择公海批次" required>
          <el-select v-model="enrollForm.batch_id" placeholder="选择已完成的批次" class="full-width" @change="onBatchChange">
            <el-option v-for="b in batchOptions" :key="b.batch_id" :label="`批次 ${b.batch_date}（#${b.batch_id}）`" :value="b.batch_id" />
          </el-select>
        </el-form-item>
        <el-form-item label="选择客户" required>
          <el-select v-model="enrollForm.customer_id" placeholder="先选择批次" class="full-width" :disabled="!enrollForm.batch_id" :loading="membersLoading" filterable>
            <el-option
              v-for="m in batchMembers" :key="m.customer_id"
              :label="m.enrolled ? `${m.display_name}（已入册）` : m.display_name"
              :value="m.customer_id" :disabled="m.enrolled"
            />
          </el-select>
        </el-form-item>
        <p class="hint">只显示所选批次入选的客户。已入册的客户由首位入册的同事负责，不能重复入册。</p>
      </el-form>
      <template #footer>
        <el-button @click="enrollVisible = false">取消</el-button>
        <el-button type="primary" :loading="enrolling" @click="submitEnroll">入册</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" :title="`激活条目 #${detail?.id ?? ''}`" size="640" destroy-on-close>
      <div v-if="detailLoading" class="drawer-loading">加载中…</div>
      <template v-else-if="detail">
        <div class="detail-head">
          <el-tag :type="STATUS_TYPE[detail.status] || 'info'">{{ detail.status }}</el-tag>
          <span class="detail-meta">客户ID {{ detail.customer_id }} · 批次 {{ detail.batch_id }}</span>
        </div>

        <div v-if="canQualify" class="action-block">
          <p class="hint">人工资格复核（试点阶段的升舱前置）：确认该客户可以进入公海认领。</p>
          <el-input v-model="qualifyNote" maxlength="1000" show-word-limit placeholder="复核说明（可空）" />
          <el-button v-permission="'sales_automation:admin'" type="success" :loading="actionBusy" @click="qualify">记录资格复核通过</el-button>
        </div>

        <div v-if="detail.status === '待激活'" class="action-block">
          <p class="hint">开始七轮序列：首轮从所选日期起，按工作日顺延排期。</p>
          <el-date-picker v-model="startDate" type="date" value-format="YYYY-MM-DD" placeholder="首轮日期" />
          <el-button v-permission="'public_reactivation:write'" type="primary" :loading="actionBusy" @click="startSequence">开始序列</el-button>
        </div>

        <el-table v-if="detail.steps?.length" :data="detail.steps" border class="list-table steps-table" v-sticky-scrollbar>
          <el-table-column label="轮次" prop="step_no" min-width="64" />
          <el-table-column label="计划日期" prop="planned_date" min-width="118" />
          <el-table-column label="状态" min-width="90">
            <template #default="{ row }">
              <el-tag :type="STEP_TYPE[row.status] || 'info'" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" min-width="200">
            <template #default="{ row }">
              <el-button v-if="canEditStep(row)" link type="primary" @click="toggleEditor(row)">
                {{ editingStepId === row.id ? '收起' : (row.content ? '修改草稿' : '写草稿') }}
              </el-button>
              <el-button v-if="canCheckIn(row)" link type="success" @click="checkIn(row)">打卡（已联系）</el-button>
              <span v-if="row.checked_in_at" class="detail-meta">{{ formatBeijingDateTime(row.checked_in_at) }}</span>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="editingStepId" class="editor">
          <el-input v-model="draftContent" type="textarea" :rows="6" maxlength="4000" show-word-limit placeholder="本轮草稿正文（人工撰写，审批后方可打卡）" />
          <div class="editor-actions">
            <el-button type="primary" :loading="actionBusy" :disabled="!draftContent.trim()" @click="approve">审批草稿</el-button>
          </div>
        </div>

        <div v-if="detail.status === '序列中'" class="upgrade-block">
          <p class="hint">客户已回复：升入私海后，未打卡的剩余轮次会取消。需先有资格复核通过，否则会提示原因。</p>
          <el-button v-permission="'public_reactivation:write'" type="warning" :loading="actionBusy" @click="confirmUpgrade">客户已回复，升入私海</el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, reactive, ref, onMounted } from 'vue'
import { publicReactivationApi } from '@/api/publicReactivation'
import { useListPage } from '@/composables/useListPage'
import { currentBeijingDate, formatBeijingDateTime } from '@/utils/datetime'
import { msgSuccess, msgError, confirmAction } from '@/utils/feedback'
import { useAuthStore } from '@/stores/auth'

const ITEM_STATUSES = ['待激活', '序列中', '已升舱']
const STATUS_TYPE = { 待激活: 'info', 序列中: 'primary', 已升舱: 'success' }
const STEP_TYPE = { 草稿: 'info', 已审批: 'primary', 已打卡: 'success', 延误: 'danger', 已取消: 'info' }

const auth = useAuthStore()
const hasPermission = code => auth.hasPermission(code)

const overview = reactive({ status_counts: {}, overdue_total: 0, overdue_steps: [] })
const kpiCards = computed(() => [
  { key: 'pending', label: '待激活', value: overview.status_counts['待激活'] ?? 0 },
  { key: 'sequence', label: '序列中', value: overview.status_counts['序列中'] ?? 0 },
  { key: 'upgraded', label: '已升入私海', value: overview.status_counts['已升舱'] ?? 0 },
  { key: 'overdue', label: '延误轮次', value: overview.overdue_total },
])

async function loadOverview() {
  try {
    Object.assign(overview, await publicReactivationApi.overview({ suppressToast: true }))
  } catch (error) {
    msgError('概览加载失败', error)
  }
}

const listPage = useListPage(
  async ({ page, page_size, status, batch_id }, { signal }) => {
    const params = { page, page_size }
    if (status) params.status = status
    if (batch_id) params.batch_id = batch_id
    const res = await publicReactivationApi.items(params, { signal, suppressToast: true })
    return res || {}
  },
  { searchForm: { status: '', batch_id: undefined } },
)
const {
  loading, list, total, page, pageSize, searchForm, errorMessage,
  handleSearch: search, handlePageChange, handleSizeChange,
  fetchList: refreshList,
} = listPage

const statusTab = ref('')
const batchFilter = ref(undefined)

function applyTab() {
  searchForm.status = statusTab.value
  search()
}

function resetBatch() {
  batchFilter.value = undefined
  searchForm.batch_id = undefined
  search()
}

async function refreshAll() {
  await Promise.all([refreshList(), loadOverview()])
}

const enrollVisible = ref(false)
const enrolling = ref(false)
const enrollForm = reactive({ batch_id: undefined, customer_id: undefined })

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)
const actionBusy = ref(false)
const startDate = ref(currentBeijingDate())
const editingStepId = ref(null)
const draftContent = ref('')
const qualifyNote = ref('')

const canQualify = computed(() =>
  !!detail.value && ['待激活', '序列中'].includes(detail.value.status) && hasPermission('sales_automation:admin'),
)
const canEditStep = row => ['草稿', '已审批', '延误'].includes(row.status) && detail.value?.status === '序列中'
const canCheckIn = row => ['已审批', '延误'].includes(row.status) && row.approved_at && detail.value?.status === '序列中'

const batchOptions = ref([])
const batchMembers = ref([])
const membersLoading = ref(false)

async function openEnroll() {
  enrollForm.batch_id = undefined
  enrollForm.customer_id = undefined
  batchMembers.value = []
  enrollVisible.value = true
  try {
    const res = await publicReactivationApi.batches({ suppressToast: true })
    batchOptions.value = res?.items ?? []
  } catch (error) {
    msgError('批次加载失败', error)
  }
}

async function onBatchChange(batchId) {
  enrollForm.customer_id = undefined
  batchMembers.value = []
  if (!batchId) return
  membersLoading.value = true
  try {
    const res = await publicReactivationApi.batchMembers(batchId, { suppressToast: true })
    batchMembers.value = res?.items ?? []
  } catch (error) {
    msgError('客户加载失败', error)
  } finally {
    membersLoading.value = false
  }
}

async function submitEnroll() {
  if (!enrollForm.batch_id || !enrollForm.customer_id) {
    msgError('请选择批次和客户')
    return
  }
  enrolling.value = true
  try {
    await publicReactivationApi.enroll({ batch_id: enrollForm.batch_id, customer_id: enrollForm.customer_id })
    msgSuccess('入册')
    enrollVisible.value = false
    await refreshAll()
  } catch {
    // 拦截器已提示
  } finally {
    enrolling.value = false
  }
}

async function loadDetail(id) {
  detailLoading.value = true
  try {
    detail.value = await publicReactivationApi.item(id, { suppressToast: true })
  } catch (error) {
    detail.value = null
    msgError('加载失败', error)
  } finally {
    detailLoading.value = false
  }
}

function openDetail(id) {
  editingStepId.value = null
  qualifyNote.value = ''
  detailVisible.value = true
  loadDetail(id)
}

function toggleEditor(row) {
  if (editingStepId.value === row.id) {
    editingStepId.value = null
    return
  }
  editingStepId.value = row.id
  draftContent.value = row.content || ''
}

async function runAction(task, successText) {
  actionBusy.value = true
  try {
    await task()
    msgSuccess(successText)
    await loadDetail(detail.value.id)
    await refreshAll()
    return true
  } catch {
    // 拦截器已提示；保留当前状态，允许修正后重试
    return false
  } finally {
    actionBusy.value = false
  }
}

function qualify() {
  // 幂等键由客户端生成：同一次点击的重试会命中同一结果
  const key = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`
  runAction(
    () => publicReactivationApi.qualify(detail.value.id, {
      decision_request_key: key,
      reason_text: qualifyNote.value.trim() || null,
    }),
    '已记录资格复核',
  )
}

function startSequence() {
  if (!startDate.value) {
    msgError('请选择首轮日期')
    return
  }
  runAction(() => publicReactivationApi.startSequence(detail.value.id, { start_date: startDate.value }), '序列已生成')
}

async function approve() {
  const stepId = editingStepId.value
  const ok = await runAction(
    () => publicReactivationApi.approveStep(stepId, { content: draftContent.value.trim() }),
    '草稿已审批',
  )
  if (ok) editingStepId.value = null
}

function checkIn(row) {
  runAction(() => publicReactivationApi.checkInStep(row.id, { note: null }), '已记录打卡')
}

async function confirmUpgrade() {
  try {
    await confirmAction(
      '升入私海后，未打卡的剩余轮次会取消，且不可撤回。确认客户已回复？',
      '升入私海',
      { confirmButtonText: '确认升入', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  runAction(() => publicReactivationApi.upgrade(detail.value.id), '已升入私海')
}

onMounted(loadOverview)
</script>

<style scoped>
.public-reactivation .page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }
.header-actions { display: flex; gap: 8px; }
.page-title { margin: 0; font-size: 20px; color: var(--text-primary); }
.page-desc { margin: 4px 0 0; color: var(--text-secondary); font-size: 13px; }
.kpi-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
.kpi-card { display: flex; flex-direction: column; gap: 4px; padding: 12px 16px; border-radius: 8px; background: var(--card-bg); border: 1px solid var(--border-color); }
.kpi-label { font-size: 12px; color: var(--text-secondary); }
.kpi-value { font-size: 22px; font-weight: 600; color: var(--text-primary); }
.kpi-overdue .kpi-value { color: var(--button-danger-text); }
.overdue-panel { margin-bottom: 12px; padding: 12px 16px; border-radius: 8px; border: 1px solid var(--border-color); }
.panel-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }
.panel-title { font-weight: 600; color: var(--text-primary); }
.panel-meta { font-size: 12px; color: var(--text-secondary); }
.overdue-list { margin: 0; padding-left: 16px; }
.filter-bar { display: flex; gap: 12px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
.filter-field { width: 160px; }
.full-width { width: 100%; }
.pagination-wrap { display: flex; justify-content: flex-end; margin-top: 12px; }
.mb-12 { margin-bottom: 12px; }
.hint { color: var(--text-secondary); font-size: 13px; margin: 0 0 8px; }
.detail-head { display: flex; gap: 12px; align-items: center; margin-bottom: 16px; }
.detail-meta { color: var(--text-secondary); font-size: 12px; margin-left: 8px; }
.action-block, .upgrade-block { margin: 12px 0; display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.steps-table { margin-top: 12px; }
.editor { margin-top: 12px; }
.editor-actions { margin-top: 8px; display: flex; justify-content: flex-end; }
.drawer-loading { color: var(--text-secondary); padding: 24px 0; }
</style>
