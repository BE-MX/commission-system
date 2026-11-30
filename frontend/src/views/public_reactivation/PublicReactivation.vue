<template>
  <div class="page-container public-reactivation">
    <div class="page-header">
      <div>
        <h2 class="page-title">公海激活</h2>
        <p class="page-desc">池内客户的人工七轮序列：审批草稿、打卡记录联系，客户回复后升入私海。</p>
      </div>
      <el-button v-permission="'public_reactivation:write'" type="primary" @click="openEnroll">入册客户</el-button>
    </div>

    <div class="filter-bar">
      <el-select v-model="searchForm.status" clearable placeholder="状态" class="filter-field" @change="search">
        <el-option v-for="s in ITEM_STATUSES" :key="s" :label="s" :value="s" />
      </el-select>
      <el-input-number v-model="searchForm.batch_id" :min="1" controls-position="right" placeholder="批次ID" class="filter-field" @change="search" />
      <el-button @click="resetFilters">重置</el-button>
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
        :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next"
        class="pager" @current-change="handlePageChange" @size-change="handleSizeChange"
      />
    </div>

    <el-dialog v-model="enrollVisible" title="入册客户" width="480" :close-on-click-modal="false">
      <el-form label-position="top">
        <el-form-item label="公海批次ID" required>
          <el-input-number v-model="enrollForm.batch_id" :min="1" controls-position="right" class="full-width" />
        </el-form-item>
        <el-form-item label="统一客户ID" required>
          <el-input-number v-model="enrollForm.customer_id" :min="1" controls-position="right" class="full-width" />
        </el-form-item>
        <p class="hint">只能入册所选批次已入选的客户；同一客户由首位入册的同事负责。</p>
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
              <template v-if="canEditStep(row)">
                <el-button link type="primary" @click="toggleEditor(row)">{{ editingStepId === row.id ? '收起' : (row.content ? '修改草稿' : '写草稿') }}</el-button>
              </template>
              <el-button
                v-if="canCheckIn(row)"
                link
                type="success"
                @click="checkIn(row)"
              >打卡（已联系）</el-button>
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
          <p class="hint">客户已回复：升入私海后，未打卡的剩余轮次会取消。升舱需满足客户域的资格与勿扰规则，不满足时会给出原因。</p>
          <el-button v-permission="'public_reactivation:write'" type="warning" :loading="actionBusy" @click="confirmUpgrade">客户已回复，升入私海</el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { publicReactivationApi } from '@/api/publicReactivation'
import { useListPage } from '@/composables/useListPage'
import { currentBeijingDate, formatBeijingDateTime } from '@/utils/datetime'
import { msgSuccess, msgError, confirmAction } from '@/utils/feedback'

const ITEM_STATUSES = ['待激活', '序列中', '已升舱']
const STATUS_TYPE = { 待激活: 'info', 序列中: 'primary', 已升舱: 'success' }
const STEP_TYPE = { 草稿: 'info', 已审批: 'primary', 已打卡: 'success', 延误: 'danger', 已取消: 'info' }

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
  handleSearch: search, handleReset: resetFilters, handlePageChange, handleSizeChange,
  fetchList: refreshList,
} = listPage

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

const canEditStep = row => ['草稿', '已审批', '延误'].includes(row.status) && detail.value?.status === '序列中'
const canCheckIn = row => ['已审批', '延误'].includes(row.status) && row.approved_at && detail.value?.status === '序列中'

function openEnroll() {
  enrollForm.batch_id = undefined
  enrollForm.customer_id = undefined
  enrollVisible.value = true
}

async function submitEnroll() {
  if (!enrollForm.batch_id || !enrollForm.customer_id) {
    msgError('请填写批次ID和客户ID')
    return
  }
  enrolling.value = true
  try {
    await publicReactivationApi.enroll({ batch_id: enrollForm.batch_id, customer_id: enrollForm.customer_id })
    msgSuccess('入册')
    enrollVisible.value = false
    await refreshList()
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
    await refreshList()
    return true
  } catch {
    // 拦截器已提示；保留当前状态，允许修正后重试
    return false
  } finally {
    actionBusy.value = false
  }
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
</script>

<style scoped>
.public-reactivation .page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }
.page-title { margin: 0; font-size: 20px; color: var(--text-primary); }
.page-desc { margin: 4px 0 0; color: var(--text-secondary); font-size: 13px; }
.filter-bar { display: flex; gap: 12px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
.pagination-wrap { display: flex; justify-content: flex-end; margin-top: 12px; }
.mb-12 { margin-bottom: 12px; }
.filter-field { width: 160px; }
.full-width { width: 100%; }
.hint { color: var(--text-secondary); font-size: 13px; margin: 0 0 8px; }
.detail-head { display: flex; gap: 12px; align-items: center; margin-bottom: 16px; }
.detail-meta { color: var(--text-secondary); font-size: 12px; margin-left: 8px; }
.action-block, .upgrade-block { margin: 12px 0; display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.steps-table { margin-top: 12px; }
.editor { margin-top: 12px; }
.editor-actions { margin-top: 8px; display: flex; justify-content: flex-end; }
.drawer-loading { color: var(--text-secondary); padding: 24px 0; }
</style>
