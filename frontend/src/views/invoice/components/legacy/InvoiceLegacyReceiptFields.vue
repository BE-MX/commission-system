<template>
  <section v-if="showOpeningReceipt || form.id" class="head-section receipt-section">
    <template v-if="showOpeningReceipt">
    <div class="col-title">本次回款 <StatusBadge effect="plain" type="warning">选填</StatusBadge></div>
    <p>{{ intentHint }}</p>
    <ReceiptFields v-if="form.receipt_draft" :form="form.receipt_draft" :currency="form.currency"
      :readonly="frozen" :optional="!frozen || noAutoReceipt" :hide-proofs="hideReceiptProofs" :hide-remark="canEditProofs" @uploading="v => form.receipt_uploading = v" />
    <InvoiceConvertedProofs v-if="canEditProofs" :key="`${form.receipt_draft.receipt_id}:${form.receipt_draft.receipt_version}`" :receipt-id="form.receipt_draft.receipt_id"
      :locked="locked || form.receipt_action_open || form.receipt_action_busy"
      @saved="(id, ids) => { if (form.receipt_draft?.receipt_id === id) form.receipt_draft.attachment_ids = ids }"
      @updated="row => applySubmittedReceipt(form, row)"
      @remark-editing="value => form.receipt_remark_editing = value"
      @remark-saving="value => form.receipt_remark_saving = value"
      @uploading="value => form.receipt_uploading = value"
      @dirty="value => form.receipt_proof_dirty = value" />
    <p v-if="form.receipt_draft?.last_error" role="alert">{{ form.receipt_draft.last_error }}</p>
    <p v-if="noAutoReceipt && !form.receipt_scope_blocked">本单已跳过首次回款；后续实际到账请在下方补登记，订单须先完成同步。</p>
    </template>
    <InvoiceReceiptActions v-if="form.id" :form="form" :total="total" :locked="locked" @sync="$emit('sync')" />
  </section>
</template>
<script setup>
import { computed, watch } from 'vue'
import ReceiptFields from '@/views/receipt/ReceiptFields.vue'
import InvoiceConvertedProofs from '../InvoiceConvertedProofs.vue'
import InvoiceReceiptActions from '../InvoiceReceiptActions.vue'
import { applySubmittedReceipt, supportsOpeningReceipt } from '../../composables/invoiceReceiptState'
import { useAuthStore } from '@/stores/auth'
import { currentBeijingDate } from '@/utils/datetime'

// 旧版下单抽屉的回款区（HEAD 版原样保留，过渡期使用）：回款方式独立下拉小满回款方式
const props = defineProps({ form: { type: Object, required: true }, total: Number, locked: Boolean })
defineEmits(['sync'])
const showOpeningReceipt = computed(() => props.form.order_type !== 'presale' && supportsOpeningReceipt(props.form))
const noAutoReceipt = computed(() => props.form.receipt_draft?.eligible === false && !Number(props.form.receipt_draft?.amount || 0))
const intentHint = computed(() => {
  if (props.form.receipt_draft?.status === 'converted') return '本次回款已生成，订单重新同步不会重复建款。'
  if (props.form.receipt_scope_blocked) return noAutoReceipt.value
    ? '本单已跳过首次回款。'
    : '回款金额默认为 0。有实际首次回款时，请填写金额、日期、方式，到账截图选填。'
  return '回款金额默认 0，可留空；为 0 时不生成回款单，后续可补登记回款。有实际回款时请填写日期、方式，到账截图选填。'
})
const frozen = computed(() => noAutoReceipt.value || (props.form.receipt_draft?.status && props.form.receipt_draft.status !== 'draft'))
const auth = useAuthStore()
const canEditProofs = computed(() => !limitedReceiptScope.value && props.form.receipt_draft?.status === 'converted' &&
  props.form.receipt_draft?.receipt_status === 'active' && props.form.receipt_draft?.receipt_id && auth.hasPermission('receipt:write'))
const limitedReceiptScope = computed(() => props.form.receipt_scope_blocked || props.form.receipt_registration_only)
const hideReceiptProofs = computed(() => canEditProofs.value ||
  (limitedReceiptScope.value && props.form.receipt_draft?.status === 'converted'))
watch([showOpeningReceipt, () => props.form.receipt_draft], ([show, value]) => {
  if (show && !value) props.form.receipt_draft = { amount: 0,
    collection_date: currentBeijingDate(), payment_type: '', attachment_ids: [], remark: '', status: 'draft' }
}, { immediate: true })
</script>
<style scoped>
.receipt-section p{font-size:12px;color:var(--text-secondary);line-height:1.8}.receipt-section{border-top:1px solid var(--border-color);padding-top:16px}
.head-section { max-width: 1400px; padding-bottom: 2px; margin: 18px 0 10px; border-bottom: 1px solid var(--border-color); }
.col-title { margin: 2px 0 10px; color: var(--text-secondary); font-size: 14px; font-weight: 700; }
</style>
