<template>
  <section v-if="showOpeningReceipt || form.id" class="receipt-card">
    <template v-if="showOpeningReceipt">
    <div class="card-title">{{ form.order_type === 'presale' ? '首次收款' : '本次回款' }} <StatusBadge effect="plain" type="warning" size="small">{{ intentLabel }}</StatusBadge></div>
    <p class="receipt-hint">{{ intentHint }}</p>
    <!-- 小满回款方式在其接口中非必填，且口径与内部付款方式不同；自动回款单统一按 Other 提交 -->
    <p class="method-note">小满回款方式默认按 Other 提交（小满侧非必填），无需选择。</p>
    <template v-if="form.order_type === 'presale' && form.receipt_draft">
      <el-form-item label="收款用途" required><el-select v-model="form.receipt_draft.purpose" :disabled="frozen">
        <el-option value="presale_advance" label="预付货款 · 每批商品款和运费均可扣减" />
        <el-option value="presale_deposit" label="定金 · 仅人工确认最后一批时抵扣" />
      </el-select></el-form-item>
      <p class="receipt-hint">产品未确定时可先保存预售单并登记实际到账款，发货前填写本批明细。原回款不会因修改明细而重复生成或重新计算手续费。</p>
    </template>
    <ReceiptFields v-if="form.receipt_draft" :form="form.receipt_draft" :currency="form.currency"
      :readonly="frozen" :optional="!frozen || noAutoReceipt" :hide-proofs="hideReceiptProofs" :hide-remark="canEditProofs" :show-charge="form.order_type === 'presale'" hide-payment-type @uploading="v => form.receipt_uploading = v" />
    <InvoiceConvertedProofs v-if="canEditProofs" :key="`${form.receipt_draft.receipt_id}:${form.receipt_draft.receipt_version}`" :receipt-id="form.receipt_draft.receipt_id"
      :locked="locked || form.receipt_action_open || form.receipt_action_busy"
      @saved="(id, ids) => { if (form.receipt_draft?.receipt_id === id) form.receipt_draft.attachment_ids = ids }"
      @updated="row => applySubmittedReceipt(form, row)"
      @remark-editing="value => form.receipt_remark_editing = value"
      @remark-saving="value => form.receipt_remark_saving = value"
      @uploading="value => form.receipt_uploading = value"
      @dirty="value => form.receipt_proof_dirty = value" />
    <p v-if="form.receipt_draft?.last_error" class="receipt-error" role="alert">{{ form.receipt_draft.last_error }}</p>
    </template>
    <InvoiceReceiptActions v-if="form.id && !form.delegate_read_only && !form.delegate_portal_followup" :form="form" :total="total" :locked="locked" @sync="$emit('sync')" />
  </section>
</template>
<script setup>
import { computed, watch } from 'vue'
import ReceiptFields from '@/views/receipt/ReceiptFields.vue'
import InvoiceConvertedProofs from './InvoiceConvertedProofs.vue'
import InvoiceReceiptActions from './InvoiceReceiptActions.vue'
import { applySubmittedReceipt, supportsOpeningReceipt } from '../composables/invoiceReceiptState'
import { useAuthStore } from '@/stores/auth'
import { currentBeijingDate } from '@/utils/datetime'
const props = defineProps({ form: { type: Object, required: true }, total: { type: Number, required: true }, locked: Boolean })
defineEmits(['sync'])
const showOpeningReceipt = computed(() => supportsOpeningReceipt(props.form))
const noAutoReceipt = computed(() => props.form.receipt_draft?.eligible === false && !Number(props.form.receipt_draft?.amount || 0))
const frozen = computed(() => noAutoReceipt.value || (props.form.receipt_draft?.status && props.form.receipt_draft.status !== 'draft'))
const intentLabel = computed(() => ({ armed: '订单同步中', ready: '等待生成回款', converted: '原回款已生成' })[props.form.receipt_draft?.status] || '选填')
const intentHint = computed(() => {
  if (noAutoReceipt.value) return props.form.receipt_scope_blocked
    ? '本单已跳过首次回款。'
    : '本单已跳过首次回款；后续实际到账请在下方补登记，订单须先完成同步。'
  const statusHint = {
    armed: '订单同步正在处理或等待恢复，暂不能修改首次回款，请先查看订单同步结果。',
    ready: '首次回款正在等待生成，请稍后刷新。',
    converted: '本次回款已生成，订单重新同步不会重复建款。',
  }[props.form.receipt_draft?.status]
  if (statusHint) return statusHint
  return props.form.receipt_scope_blocked
    ? '回款金额默认为 0。有实际首次回款时，请填写金额、日期，到账截图选填。'
    : '回款金额默认 0，可留空；为 0 时不生成回款单，后续可补登记回款。有实际回款时请填写金额、日期，到账截图选填。'
})
const auth = useAuthStore()
const canEditProofs = computed(() => !limitedReceiptScope.value && !props.form.delegate_read_only && !props.form.delegate_portal_followup && props.form.receipt_draft?.status === 'converted' &&
  props.form.receipt_draft?.receipt_status === 'active' && props.form.receipt_draft?.receipt_id && auth.hasPermission('receipt:write'))
const limitedReceiptScope = computed(() => props.form.receipt_scope_blocked || props.form.receipt_registration_only)
const hideReceiptProofs = computed(() => canEditProofs.value ||
  (limitedReceiptScope.value && props.form.receipt_draft?.status === 'converted'))
watch([showOpeningReceipt, () => props.form.receipt_draft], ([show, value]) => {
  if (show && !value) props.form.receipt_draft = { amount: 0,
    collection_date: currentBeijingDate(), payment_type: 'Other',
    purpose: props.form.order_type === 'presale' ? 'presale_advance' : 'ordinary',
    bank_charge: 0, attachment_ids: [], remark: '', status: 'draft' }
}, { immediate: true })
</script>
<style scoped>
.receipt-card { display: block; }
.card-title { display: flex; align-items: center; gap: 8px; margin: 0 0 10px; font-size: 14px; font-weight: 700; color: var(--text-primary); }
.receipt-hint { margin: 0 0 10px; font-size: 12px; color: var(--text-secondary); line-height: 1.6; }
.method-note { margin: 0 0 12px; font-size: 12px; color: var(--text-muted); line-height: 1.6; padding: 6px 10px; border-radius: 8px; background: var(--table-header-bg); }
.receipt-error { margin: 8px 0 0; font-size: 12px; color: var(--color-danger); line-height: 1.6; }
</style>
