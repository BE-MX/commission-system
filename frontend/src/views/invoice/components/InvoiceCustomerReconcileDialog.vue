<template>
  <el-dialog :model-value="true" title="从小满同步客户" width="640px" append-to-body
    :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @close="$emit('close')">
    <p v-if="loading" role="status">正在核对原订单、回款和出库单…</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <template v-if="preview">
      <p class="reconcile-documents">订单 {{ preview.order_no }} · 回款 {{ preview.receipt_nos.join('、') }} · 出库 {{ preview.outbound_no }}</p>
      <el-table v-sticky-scrollbar :data="preview.fields" border class="list-table reconcile-fields">
        <el-table-column prop="label" label="资料" min-width="84" :sortable="false" />
        <el-table-column label="当前"><template #default="{ row }">{{ row.before || '未填写' }}</template></el-table-column>
        <el-table-column label="更新后"><template #default="{ row }"><strong v-if="row.cleared">清空</strong><span v-else>{{ row.after || '未填写' }}</span></template></el-table-column>
      </el-table>
      <el-alert :title="preview.photos.message" :type="preview.photos.mode === 'recheck' ? 'warning' : 'info'" :closable="false" show-icon />
      <p>{{ preview.message }}</p>
      <p v-if="preview.fields.some(row => row.cleared)">清空项缺少可核实的本单资料，请核对后确认。</p>
    </template>
    <template #footer>
      <el-button :disabled="busy" @click="$emit('close')">取消</el-button>
      <el-button v-if="!preview" :loading="loading" :disabled="saving" @click="load">重新预览</el-button>
      <span v-permission="'invoice:write'"><span v-permission="'receipt:admin'"><span v-permission="'shipping_inspection:admin'">
        <el-button v-if="preview" type="primary" :loading="saving" :disabled="loading" @click="confirm">确认更新方舟</el-button>
      </span></span></span>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { previewInvoiceCustomerReconcile, confirmInvoiceCustomerReconcile } from '@/api/invoice'
import { msgSuccessText } from '@/utils/feedback'

const props = defineProps({ invoiceId: { type: Number, required: true } })
const emit = defineEmits(['close', 'saved'])
const preview = ref(null)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const busy = computed(() => loading.value || saving.value)
const message = (failure, phase = 'preview') => {
  if (failure?.response?.data?.detail) return failure.response.data.detail
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(failure?.code)) {
    return phase === 'confirm'
      ? '确认请求等待超时，结果暂不能确认。请先刷新订单核对，再决定是否重试。'
      : '预览等待超时，请稍后重新预览。'
  }
  return failure?.message || '核对失败，请重新预览'
}
async function load() {
  if (busy.value) return
  preview.value = null
  error.value = ''
  loading.value = true
  try { preview.value = await previewInvoiceCustomerReconcile(props.invoiceId) }
  catch (failure) { error.value = message(failure) }
  finally { loading.value = false }
}
async function confirm() {
  if (busy.value || !preview.value) return
  saving.value = true
  error.value = ''
  try {
    const result = await confirmInvoiceCustomerReconcile(props.invoiceId, preview.value.confirmation)
    msgSuccessText(`${result.message}；${result.photos}`)
    emit('saved')
    emit('close')
  } catch (failure) {
    error.value = message(failure, 'confirm')
    // No background retry. A failed/uncertain response is read again by a fresh
    // preview, while a repeated original confirmation is idempotent server-side.
    preview.value = null
  } finally { saving.value = false }
}
onMounted(load)
</script>

<style scoped>
.reconcile-documents { overflow-wrap: anywhere; }
.reconcile-fields { margin-block: 16px; }
.reconcile-fields.list-table :deep(.cell) {
  white-space: pre-wrap !important;
  word-break: normal !important;
  overflow-wrap: anywhere;
  text-overflow: clip;
  padding-inline: 0;
}
p { line-height: 1.6; }
</style>
