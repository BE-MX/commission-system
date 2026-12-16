<template>
  <el-dialog
    v-model="e.drawerVisible"
    fullscreen
    append-to-body
    :title="`${e.form.id ? '编辑' : '新建'}${orderTypeLabel(e.form.order_type)}`"
    class="invoice-mobile-editor"
    :before-close="e.beforeEditorClose"
    :close-on-click-modal="false"
    destroy-on-close
  >
    <template #header
      ><div class="mobile-heading">
        <el-button @click="e.closeEditor">‹ 返回</el-button
        ><strong
          >{{ e.form.id ? '编辑' : '新建'
          }}{{ orderTypeLabel(e.form.order_type) }}</strong
        ><el-dropdown trigger="click"
          ><el-button aria-label="更多编辑操作">⋯</el-button
          ><template #dropdown
            ><el-dropdown-menu
              ><div v-permission="'invoice:write'">
                <el-dropdown-item
                  :disabled="formLocked"
                  @click="$emit('whole-paste')"
                  >整单粘贴</el-dropdown-item
                ><el-dropdown-item
                  :disabled="formLocked || !pasteEnabled"
                  @click="$emit('paste')"
                  >从 Excel 粘贴</el-dropdown-item
                >
              </div></el-dropdown-menu
            ></template
          ></el-dropdown
        >
      </div></template
    >
    <nav class="mobile-section-index" aria-label="订单编辑区块">
      <button type="button"
        v-for="section in sections"
        :key="section.id"
        @click="jump(section.id)"
      >
        {{ section.label }}
      </button>
    </nav>
    <el-form @submit.prevent
      label-position="top"
      :model="e.form"
      :disabled="formLocked"
      class="mobile-invoice-form"
    >
      <el-alert
        v-if="e.form.presale_edit_blocked_reason"
        :title="e.form.presale_edit_blocked_reason"
        type="warning"
        :closable="false"
      />
      <InvoiceSyncTaskStatus
        v-if="!invoiceIsLocal(e.form) && e.form.sync_task"
        :invoice-id="e.form.id"
        :task="e.form.sync_task"
        :active="e.drawerVisible"
        @updated="e.form.sync_task = $event"
        @finished="e.refreshSyncTask"
      />
      <LinkedSyncResult
        v-if="!invoiceIsLocal(e.form)"
        :operation="e.linkedOperation"
        :followup-only="e.form.delegate_portal_followup"
        :busy="e.linkedBusy"
        :refreshing="e.linkedLoading"
        active
        @refresh="e.refreshLinked"
        @retry="e.retryLinked"
        @recheck="e.recheckLinked"
        @close="e.closeLinked"
        @resolve="e.resolveLinked"
      />
      <InvoiceMobileEditorFields
        :editor="editor"
        @whole-paste="$emit('whole-paste')"
      >
        <div id="mobile-lines" class="mobile-section">
          <LocalInvoiceLines
            v-if="invoiceIsLocal(e.form)"
            :form="e.form"
            mobile
          /><InvoiceMobileHairLines
            v-else
            :editor="editor"
            :money="money"
            :can-paste-import="canPasteImport"
            :paste-import-disabled-reason="pasteImportDisabledReason"
            @paste="$emit('paste')"
          />
        </div>
        <div
          v-if="!invoiceIsLocal(e.form)"
          id="mobile-accessories"
          class="mobile-section"
        >
          <InvoiceMobileAccessories :editor="editor" :money="money" />
        </div>
      </InvoiceMobileEditorFields>
      <section id="mobile-settlement" class="mobile-section">
        <InvoiceSummaryCard
          :form="e.form"
          :total="e.formTotal"
          :base-amount="e.formBaseAmount"
          :hair-amount="e.formHairPrice"
          :hair-discount="e.formLineDiscountTotal"
          :accessory-amount="e.formAccessoryAmount"
          :accessory-discount="e.formAccessoryDiscount"
          :money="money"
        />
        <InvoiceSettlementFields
          :validation-errors="e.validationErrors"
          :form="e.form"
          :total="e.formTotal"
          :settlement-error="e.settlementError"
          :total-discount="e.formHairDiscountAbs"
          :money="money"
          :on-payment-method-change="e.onPaymentMethodChange"
          :on-handling-fee-input="e.markHandlingFeeTouched"
          :on-recalculate-handling-fee="e.recalculateHandlingFee"
          :on-total-discount-change="e.applyTotalDiscount"
        />
      </section>
      <section
        v-if="!invoiceIsLocal(e.form) && !e.form.delegate_portal_followup"
        id="mobile-receipt"
        class="mobile-section"
      >
        <InvoiceReceiptFields
          :form="e.form"
          :total="e.formTotal"
          :locked="e.receiptLocked"
          @sync="e.saveAndSync"
        />
      </section>
    </el-form>
    <template #footer
      ><InvoiceTotalsFooter
        :form="e.form"
        :total="e.formTotal"
        :base-amount="e.formBaseAmount"
        :money="money"
        :syncing="e.saveAndSyncSubmitting"
        :sync-blocked="linkedTaskActive"
        sync-blocked-reason="请先处理未结束的关联同步任务"
        @cancel="e.closeEditor"
        @save="e.saveDraft"
        @sync="e.saveAndSync"
    /></template>
  </el-dialog>
</template>
<script setup>
import { computed, reactive } from 'vue'
import { invoiceIsLocal } from '@/views/commerce-transition/routeState'
import LocalInvoiceLines from '@/views/commerce-transition/LocalInvoiceLines.vue'
import { orderTypeLabel } from '../composables/useInvoiceShipments'
import { invoiceSyncTaskBlocked } from '../composables/invoiceSyncTaskState'
import InvoiceSyncTaskStatus from '../components/InvoiceSyncTaskStatus.vue'
import LinkedSyncResult from '../components/LinkedSyncResult.vue'
import InvoiceSummaryCard from '../components/InvoiceSummaryCard.vue'
import InvoiceSettlementFields from '../components/InvoiceSettlementFields.vue'
import InvoiceReceiptFields from '../components/InvoiceReceiptFields.vue'
import InvoiceTotalsFooter from '../components/InvoiceTotalsFooter.vue'
import InvoiceMobileEditorFields from './InvoiceMobileEditorFields.vue'
import InvoiceMobileHairLines from './InvoiceMobileHairLines.vue'
import InvoiceMobileAccessories from './InvoiceMobileAccessories.vue'
const props = defineProps({
  editor: Object,
  money: Function,
  canPasteImport: Boolean,
  pasteImportDisabledReason: String,
  linkedTaskActive: Boolean,
})
defineEmits(['paste', 'whole-paste'])
const e = reactive(props.editor)
const formLocked = computed(() => Boolean(e.editorBusy || invoiceSyncTaskBlocked(e.form.sync_task)))
const pasteEnabled = computed(
  () =>
    props.canPasteImport &&
    e.form.item_groups.some((group) => group.key === e.activeGroupKey) &&
    !invoiceIsLocal(e.form),
)
const sections = computed(() => [
  { id: 'customer', label: '1 客户' },
  { id: 'lines', label: '2 明细' },
  ...(!invoiceIsLocal(e.form) ? [{ id: 'accessories', label: '3 配件' }] : []),
  { id: 'logistics', label: '4 物流' },
  { id: 'settlement', label: '5 结算' },
  ...(!invoiceIsLocal(e.form) && !e.form.delegate_portal_followup
    ? [{ id: 'receipt', label: '6 回款' }]
    : []),
])
function jump(id) {
  document.getElementById(`mobile-${id}`)?.scrollIntoView({ block: 'start' })
}
</script>
