<template>
  <div class="detailed-queue">
    <p class="hint">初步背调已完成的客户在这里等待你确认。勾选「详细背调」才会产生完整背调费用，每个批次最多 {{ detailedLimit }} 家。</p>

    <div class="toolbar">
      <el-select v-model="batchId" placeholder="选择公海批次" class="batch-select" @change="loadAwaiting">
        <el-option v-for="batch in batches" :key="batch.id" :label="`批次 #${batch.id} · ${batch.batch_date}`" :value="batch.id" />
      </el-select>
      <el-button :disabled="!batchId" :loading="loading" @click="loadAwaiting">刷新</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" class="mb-12" />

    <el-table v-loading="loading" :data="items" border class="list-table" v-sticky-scrollbar>
      <el-table-column label="客户" min-width="200">
        <template #default="{ row }">{{ row.display_name }}</template>
      </el-table-column>
      <el-table-column label="业务类型" min-width="130">
        <template #default="{ row }">{{ BUSINESS_TYPE_LABEL[row.business_type] || '未判定' }}</template>
      </el-table-column>
      <el-table-column label="行业相关性" min-width="120">
        <template #default="{ row }">{{ RELEVANCE_LABEL[row.industry_relevance] || '—' }}</template>
      </el-table-column>
      <el-table-column label="操作" min-width="140" fixed="right">
        <template #default="{ row }">
          <el-button v-permission="'sales_automation:write'" link type="primary" :loading="triggering === row.research_task_id" @click="triggerDetailed(row)">详细背调</el-button>
        </template>
      </el-table-column>
    </el-table>

    <p v-if="batchId && !loading && !items.length && !errorMessage" class="hint">该批次暂无等待详细背调的客户。</p>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { publicPoolDetailedApi } from '@/api/publicPoolDetailed'
import { confirmAction, msgError, msgSuccess } from '@/utils/feedback'

const BUSINESS_TYPE_LABEL = {
  hair_stylist: '个人发型师', salon: '沙龙', wholesaler: '批发商', retailer: '零售商', other: '其他',
}
const RELEVANCE_LABEL = { core: '核心', adjacent: '相关', uncertain: '待确认' }

const batches = ref([])
const batchId = ref(null)
const items = ref([])
const detailedLimit = ref(20)
const loading = ref(false)
const errorMessage = ref('')
const triggering = ref(null)

async function loadBatches() {
  try {
    const res = await publicPoolDetailedApi.batches({ page: 1, page_size: 50 })
    batches.value = res?.data?.items ?? res?.items ?? []
    if (!batchId.value && batches.value.length) {
      batchId.value = batches.value[0].id
      await loadAwaiting()
    }
  } catch (error) {
    msgError('批次加载失败', error)
  }
}

async function loadAwaiting() {
  if (!batchId.value) return
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await publicPoolDetailedApi.awaiting(batchId.value)
    const data = res?.data ?? res ?? {}
    items.value = data.items ?? []
    detailedLimit.value = data.detailed_limit ?? 20
  } catch (error) {
    items.value = []
    errorMessage.value = error?.message || '加载失败'
  } finally {
    loading.value = false
  }
}

async function triggerDetailed(row) {
  try {
    await confirmAction(
      `将对「${row.display_name}」执行完整背调，产生费用，确认执行？`,
      '详细背调',
      { confirmButtonText: '确认执行', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  triggering.value = row.research_task_id
  try {
    await publicPoolDetailedApi.trigger(row.research_task_id)
    msgSuccess('已加入详细背调')
    await loadAwaiting()
  } catch {
    // 拦截器已提示，例如批次已达上限
  } finally {
    triggering.value = null
  }
}

onMounted(loadBatches)
</script>

<style scoped>
.detailed-queue { display: flex; flex-direction: column; gap: 12px; }
.hint { color: var(--text-secondary); font-size: 13px; margin: 0; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.batch-select { width: 280px; }
.mb-12 { margin-bottom: 12px; }
</style>
