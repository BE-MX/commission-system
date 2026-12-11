<template>
  <el-drawer
    :model-value="true"
    direction="btt"
    size="760"
    title="编辑产品明细"
    append-to-body
    class="invoice-mobile-sheet"
    @close="$emit('close')"
  >
    <div class="mobile-heading">
      <el-button
        :disabled="index === 0"
        @click="$emit('navigate', rows[index - 1])"
        >‹ 上一行</el-button
      ><span>{{ index + 1 }} / {{ rows.length }}</span
      ><el-button
        :disabled="index === rows.length - 1"
        @click="$emit('navigate', rows[index + 1])"
        >下一行 ›</el-button
      >
    </div>
    <el-form @submit.prevent
      label-position="top"
      :disabled="e.editorBusy || invoiceSyncTaskBlocked(e.form.sync_task)"
    >
      <el-form-item v-if="e.isProduction" label="产品系列"
        ><el-select
          v-model="row.product_display"
          filterable
          allow-create
          default-first-option
          @change="e.onCustomFieldChange(row)"
          ><el-option
            v-for="value in e.entryOptions.displays"
            :key="value"
            :value="value"
            :label="value" /></el-select
      ></el-form-item>
      <el-form-item
        v-for="field in fields"
        :key="field.key"
        :label="field.label"
      >
        <el-select
          v-model="row[field.key]"
          filterable
          :allow-create="e.isProduction"
          :default-first-option="e.isProduction"
          @visible-change="
            (visible) => visible && !e.isProduction && e.loadLineOptions(row)
          "
          @change="
            e.isProduction
              ? e.onCustomFieldChange(row)
              : e.onLineFilterChange(row)
          "
        >
          <template v-for="group in groups(field)" :key="group.label"
            ><el-option-group :label="group.label"
              ><el-option
                v-for="value in group.options"
                :key="value"
                :label="String(value)"
                :value="value" /></el-option-group
          ></template>
        </el-select>
      </el-form-item>
      <small v-if="row.matching || row.pricing">正在匹配产品与客户价…</small
      ><el-alert
        v-if="row.stock_warning"
        :title="row.stock_warning"
        type="warning"
        :closable="false"
      />
      <div class="mobile-pair">
        <el-form-item label="客户价"
          ><el-input-number
            v-model="row.price_per_piece"
            :min="0"
            :precision="2"
            :controls="false"
            :disabled="row.matching || row.pricing"
            @change="e.onPriceInput(row)"
            @blur="e.onPriceInput(row)" /></el-form-item
        ><el-form-item
          label="数量"
          :error="e.quantityErrorRow === row ? '请填写正整数数量' : ''"
          ><el-input-number
            v-model="row.quantity"
            :min="1"
            :precision="0"
            :controls="false"
            @change="onQuantityChange(row)"
        /></el-form-item>
      </div>
      <el-form-item label="Curl（选填）"
        ><el-select
          v-model="row.curl"
          clearable
          filterable
          allow-create
          default-first-option
          @change="
            e.isProduction
              ? e.onCustomFieldChange(row)
              : e.onLineFilterChange(row)
          "
          ><el-option
            v-for="value in CURL_OPTIONS"
            :key="value"
            :value="value"
            :label="value" /></el-select
      ></el-form-item>
      <el-form-item label="行折扣（选填）"
        ><el-input-number
          v-model="row.discount_amount"
          :precision="2"
          :controls="false"
          @change="e.onLineDiscountChange(row)"
      /></el-form-item>
      <div v-if="e.isProduction">
        <el-checkbox
          v-model="row.semifinished_enabled"
          :disabled="!row.product_id"
          @change="(enabled) => onSemifinishedToggle(row, enabled)"
          >使用半成品库存</el-checkbox
        >
        <div
          v-for="(material, i) in row.semifinished_plan || []"
          :key="material.material_id"
          class="mobile-heading"
        >
          <span
            >{{ material.size }} / {{ material.color_code }} · 可用
            {{ material.available_grams }} g</span
          ><el-input-number
            v-model="material.quantity_grams"
            :min="0"
            :precision="3"
            :controls="false"
          /><el-button @click="row.semifinished_plan.splice(i, 1)"
            >移除</el-button
          >
        </div>
      </div>
      <p>
        标准价
        {{ row.standard_price == null ? '—' : money(row.standard_price) }} ·
        小计 {{ money(row.total_price) }}
      </p>
    </el-form>
    <template #footer
      ><el-button type="primary" @click="$emit('close')"
        >完成</el-button
      ></template
    >
  </el-drawer>
</template>
<script setup>
import { computed, reactive } from 'vue'
import { invoiceSyncTaskBlocked } from '../composables/invoiceSyncTaskState'
import { CURL_OPTIONS } from '../composables/useInvoiceEditor'
import { useInvoiceProductionMaterials } from '../composables/useInvoiceProductionMaterials'
const props = defineProps({
  row: Object,
  rows: Array,
  editor: Object,
  money: Function,
})
defineEmits(['close', 'navigate'])
const e = reactive(props.editor)
const index = computed(() => props.rows.indexOf(props.row))
const { onQuantityChange, onSemifinishedToggle } =
  useInvoiceProductionMaterials((row) => e.updateLineTotal(row))
const fields = [
  { key: 'model', options: 'models', label: '型号' },
  { key: 'color', options: 'colors', label: '色号' },
  { key: 'length', options: 'sizes', label: '长度' },
  { key: 'net_weight_grams', options: 'units', label: '克重' },
]
function groups(field) {
  if (e.isProduction)
    return [
      { label: field.label, options: e.entryOptions[field.options] || [] },
    ]
  const options = props.row.options || {},
    matched = options[field.options] || [],
    set = new Set(matched)
  const rest = (options[`all_${field.options}`] || []).filter(
    (value) => !set.has(value),
  )
  return [
    { label: '匹配当前组合', options: matched },
    { label: `全部${field.label}`, options: rest },
  ].filter((group) => group.options.length)
}
</script>
