<template>
  <div id="mobile-customer" class="mobile-section">
    <InvoiceRouteField
      v-if="!e.form.delegate_portal_followup"
      mobile
      :form="e.form"
      :dirty="e.hasUnsavedChanges"
      @changed="e.openEdit(e.form.id)"
      @default-applied="e.acceptAutomaticDefault"
    />
    <InvoiceOrderCustomerFields
      v-model:contact-details-expanded="e.contactDetailsExpanded"
      :contact-details-complete="e.contactDetailsComplete"
      v-model:selected-customer="e.selectedCustomer"
      :active="e.drawerVisible"
      v-model:private-only-company="e.privateOnlyCompany"
      :form="e.form"
      :validation-errors="e.validationErrors"
      :sales-user-options="e.salesUserOptions"
      :customer-options="e.customerOptions"
      :customer-loading="e.customerLoading"
      :customer-has-more="e.customerHasMore"
      :okki-bound="e.okkiBound"
      :can-toggle-private="e.canTogglePrivate"
      :customer-rule="e.customerRule"
      :last-order-date="e.lastOrderDate"
      :invoice-no-taken="e.invoiceNoTaken"
      :previous-invoice-no="e.previousInvoiceNo"
      :on-sales-user-change="e.onSalesUserChange"
      :search-customers="e.searchCustomers"
      :on-customer-change="e.onCustomerChange"
      :load-more-customers="e.loadMoreCustomers"
      :select-synced-customer="e.selectSyncedCustomer"
      :mark-customer-grade-touched="e.markCustomerGradeTouched"
      :on-invoice-no-input="e.onInvoiceNoInput"
      :on-invoice-no-blur="e.onInvoiceNoBlur"
      :on-currency-change="e.onCurrencyChange"
      :mark-okki-flag-touched="e.markOkkiFlagTouched"
      @open-whole-order-paste="$emit('whole-paste')"
    />
  </div>
  <slot />
  <div id="mobile-logistics" class="mobile-section">
    <!-- 卡片 4：物流与备注（快递渠道 → 运费/包装 → 指定跟单员 → 备注） -->
    <section class="form-card">
      <div class="card-title"><span class="step">4</span>物流与备注</div>
      <el-form-item
        label="快递渠道"
        required
        data-invoice-field="express_channel"
        :error="e.validationErrors.express_channel"
      >
        <InvoiceExpressChannelPicker
          v-model="e.form.express_channel"
          :payment-method="e.form.internal_payment_method"
          :notice="e.expressChannelNotice"
        />
      </el-form-item>
      <div class="fgrid logistics-fees-row">
        <el-form-item label="运费">
          <el-input-number
            v-model="e.form.shipping_fee"
            :disabled="e.form.order_type === 'presale'"
            :min="0"
            :precision="2"
            controls-position="right"
          />
        </el-form-item>
        <el-form-item label="包装数量">
          <el-input-number
            v-model="e.form.packaging_quantity"
            :min="0"
            :precision="0"
            controls-position="right"
          />
        </el-form-item>
        <el-form-item label="包装费用">
          <el-input-number
            v-model="e.form.internal_accessory"
            :min="0"
            :precision="2"
            controls-position="right"
          />
        </el-form-item>
      </div>
      <el-form-item label="指定跟单员">
        <el-select
          v-model="e.form.merchandiser_id"
          clearable
          filterable
          placeholder="选择具有「跟单员」角色的用户"
        >
          <el-option
            v-for="user in e.merchandiserOptions"
            :key="user.id"
            :label="`${user.real_name}（${user.username}）`"
            :value="user.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="备注" class="remark-gold-item">
        <el-input
          v-model="e.form.remark"
          type="textarea"
          class="remark-gold"
          :autosize="{ minRows: 2, maxRows: 4 }"
          maxlength="500"
        />
        <div class="field-tip">备注内容将自动带入到出库单中</div>
      </el-form-item>
    </section>
  </div>
</template>
<script setup>
import { reactive } from 'vue'
import InvoiceRouteField from '@/views/commerce-transition/InvoiceRouteField.vue'
import InvoiceOrderCustomerFields from '../components/InvoiceOrderCustomerFields.vue'
import InvoiceExpressChannelPicker from '../components/InvoiceExpressChannelPicker.vue'
const props = defineProps({ editor: Object })
defineEmits(['whole-paste'])
const e = reactive(props.editor)
</script>
