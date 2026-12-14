<template>
  <el-form label-position="top" inline-message :disabled="disabled" @submit.prevent>
    <div class="grid">
      <el-form-item label="运输服务" class="wide" required :error="errors.service">
        <el-select v-model="draft.service">
          <el-option v-for="[value, label] in waybillServices[data.carrier]" :key="value" :value="value" :label="label" />
        </el-select>
      </el-form-item>
      <el-form-item label="寄件日期" class="wide" required :error="errors.ship_date">
        <el-date-picker v-model="draft.ship_date" type="date" value-format="YYYY-MM-DD" class="ship-date" :clearable="false" />
      </el-form-item>
    </div>
    <section v-for="[role, title] in parties" :key="role">
      <h3>{{ title }}</h3>
      <p v-if="role === 'recipient'" class="source">订单原地址　{{ data.source_address || '未填写' }}</p>
      <div class="grid">
        <el-form-item v-for="[key, label, columns, placeholder] in partyFields" :key="key"
          :label="label" :class="{ wide: columns === 2 }" :required="partyRequired(draft[role], key)"
          :error="errors[role + '.' + key]">
          <el-input v-model="draft[role][key]" :placeholder="placeholder" :aria-label="title + label"
            :inputmode="key === 'phone' ? 'tel' : key === 'email' ? 'email' : 'text'" />
        </el-form-item>
      </div>
    </section>
    <h3>包裹</h3>
    <div class="grid">
      <el-form-item v-for="[key, label] in parcelFields" :key="key" :label="label" :error="errors[key]" required>
        <el-input v-model="draft[key]" :inputmode="key === 'weight_kg' ? 'decimal' : 'numeric'" />
      </el-form-item>
    </div>
    <div class="line">
      <h3>本票商品</h3>
      <el-form-item label="币种" required :error="errors.currency" class="currency">
        <el-input v-model="draft.currency" readonly />
      </el-form-item>
    </div>
    <el-alert v-if="errors.items" :title="errors.items" type="error" :closable="false" />
    <section v-for="(item, index) in draft.items" :key="index">
      <div class="line">
        <strong>商品 {{ index + 1 }}</strong>
        <el-button v-if="draft.items.length > 1" link type="danger" :aria-label="'移除商品 ' + (index + 1)"
          @click="remove(index)">移除</el-button>
      </div>
      <div class="grid">
        <el-form-item v-for="[key, label, mode] in itemFields" :key="key" :label="label"
          :required="key !== 'hs_code'" :class="{ wide: key === 'description' || key === 'weight_kg' }"
          :error="errors['items.' + index + '.' + key]">
          <el-input v-model="item[key]" :inputmode="mode" :placeholder="key === 'origin' ? '如 CN' : undefined" />
        </el-form-item>
      </div>
    </section>
    <GlassButton v-if="draft.items.length < 99" :disabled="disabled" @click="append">添加商品</GlassButton>
  </el-form>
</template>

<script setup>
import { partyFields, partyRequired, waybillServices } from '../composables/invoiceWaybill'

const draft = defineModel({ type: Object, required: true })
const errors = defineModel('errors', { type: Object, required: true })
defineProps({ data: Object, disabled: Boolean })
const parties = [['recipient', '收件人'], ['shipper', '寄件人']]
const parcelFields = [['weight_kg', '毛重 (kg)'], ['length_cm', '长 (cm)'], ['width_cm', '宽 (cm)'], ['height_cm', '高 (cm)']]
const itemFields = [
  ['description', '英文品名', 'text'], ['hs_code', 'HS 编码', 'numeric'], ['origin', '原产国代码', 'text'],
  ['quantity', '数量', 'numeric'], ['unit_price', '单价', 'decimal'], ['weight_kg', '整行净重 (kg)', 'decimal'],
]
function append() {
  draft.value.items.push({ description: '', hs_code: '', origin: '', quantity: 1, unit_price: '', weight_kg: '' })
  errors.value = {}
}
function remove(index) {
  draft.value.items.splice(index, 1)
  errors.value = {}
}
</script>

<style scoped>
h3 { font: 700 15px var(--font-display); margin: 8px 0 12px; }
.source { margin: 0 0 12px; color: var(--text-secondary); line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); column-gap: 14px; }
.grid .wide { grid-column: span 2; }
.line { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.currency { width: 116px; }
.ship-date { width: 100%; }
.el-form-item { min-width: 0; margin-bottom: 16px; }
@media (max-width: 640px) {
  .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 10px; }
  .el-form-item { --el-component-size: 44px; }
  .el-form-item :deep(input) { font-size: 16px; }
}
</style>
