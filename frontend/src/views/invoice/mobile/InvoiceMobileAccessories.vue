<template>
  <section>
    <div class="mobile-heading">
      <h3>3 配件明细</h3>
      <el-button @click="e.addAccessory">＋ 添加配件</el-button>
    </div>
    <div class="mobile-heading">
      <small>仅可选择已配置标准价的真实 OKKI SKU</small>
      <span v-if="!selecting"
        ><el-button :disabled="!e.accessoryItems.length" @click="selecting = true"
          >选择多行</el-button
        ><el-button :disabled="!e.accessoryItems.length" @click="clearAll"
          >清空配件</el-button
        ></span
      >
    </div>
    <div v-if="selecting" class="mobile-heading">
      <span>已选 {{ selected.size }} 行</span>
      <span
        ><el-button @click="toggleAll">{{
          selected.size === e.accessoryItems.length ? '取消全选' : '全选'
        }}</el-button
        ><el-button type="danger" :disabled="!selected.size" @click="removeSelected"
          >删除所选</el-button
        ><el-button @click="exitSelect">完成</el-button></span
      >
    </div>
    <article
      v-for="(row, index) in e.accessoryItems"
      :key="row._key || row.id || index"
      class="mobile-line-card"
    >
      <el-checkbox
        v-if="selecting"
        :model-value="selected.has(row)"
        @change="toggle(row)"
        >选择配件 {{ index + 1 }}</el-checkbox
      >
      <el-form-item :label="`配件 ${index + 1}`"
        ><el-select
          :model-value="identity(row)"
          filterable
          remote
          reserve-keyword
          :remote-method="e.searchAccessoryOptions"
          :loading="e.accessoryLoading"
          placeholder="搜索已配置配件"
          @change="(key) => choose(row, key)"
          ><el-option
            v-for="option in rowOptions(row)"
            :key="identity(option)"
            :label="option.accessory_name"
            :value="identity(option)"
            ><span
              >{{ option.accessory_name }} / {{ option.accessory_model }} /
              {{ option.accessory_color }}</span
            ></el-option
          ></el-select
        ></el-form-item
      >
      <small
        >{{ row.model || '—' }} / {{ row.color || '—' }} · SKU
        {{ row.sku_id || '—' }} · 标准价
        {{
          row.standard_price == null
            ? accessoryStandardPriceState(row) === 'invalid'
              ? '需重新配置'
              : '—'
            : precise(row.standard_price)
        }}</small
      >
      <div class="mobile-pair">
        <el-form-item
          :label="row.price_source === 'manual' ? '客户价 · 已手改' : '客户价'"
          ><el-input-number
            v-model="row.price_per_piece"
            :min="0"
            :precision="2"
            :controls="false"
            :disabled="row.standard_price == null"
            @change="commitPrice(row)"
            @blur="commitPrice(row)"
          /><small
            >规则价
            {{
              row.customer_price == null ? '—' : precise(row.customer_price)
            }}</small
          ></el-form-item
        ><el-form-item
          label="数量"
          :error="row === e.quantityErrorRow ? '请填写正整数数量' : ''"
          ><el-input-number
            v-model="row.quantity"
            :min="1"
            :precision="0"
            :controls="false"
            @change="e.updateAccessoryTotal(row)"
        /></el-form-item>
      </div>
      <el-form-item label="行折扣（选填）"
        ><el-input-number
          v-model="row.discount_amount"
          :precision="2"
          :controls="false"
          @change="e.updateAccessoryTotal(row)"
      /></el-form-item>
      <div class="mobile-heading">
        <strong>小计 {{ money(row.total_price) }}</strong
        ><el-button @click="e.removeAccessory(row)">移除</el-button>
      </div>
    </article>
    <small v-if="!e.accessoryItems.length">没有配件，可按需添加。</small>
  </section>
</template>
<script setup>
import { reactive, ref, watch } from 'vue'
import { accessoryStandardPriceState } from '../composables/accessoryPricing'
import {
  hiddenPricePrecision,
  snapPriceToRule,
} from '../composables/invoiceSettlement'
import { confirmDanger, isFeedbackCancelled } from '@/utils/feedback'
const props = defineProps({ editor: Object, money: Function })
const e = reactive(props.editor)
const identity = (option) =>
  option.product_id && option.sku_id
    ? `${option.product_id}:${option.sku_id}`
    : null
const precise = (value) => hiddenPricePrecision(value) || props.money(value)
function rowOptions(row) {
  if (
    !identity(row) ||
    e.accessoryOptions.some((option) => identity(option) === identity(row))
  )
    return e.accessoryOptions
  return [
    {
      ...row,
      accessory_name: row.product_name,
      accessory_model: row.model,
      accessory_color: row.color,
    },
    ...e.accessoryOptions,
  ]
}
function choose(row, key) {
  const option = rowOptions(row).find((item) => identity(item) === key)
  if (option) e.selectAccessory(row, option)
}
function commitPrice(row) {
  row.price_per_piece = snapPriceToRule(row.price_per_piece, row.customer_price)
  e.updateAccessoryTotal(row)
}
// 与桌面 InvoiceAccessoryTable 一致：勾选后删除所选、清空前二次确认
const selecting = ref(false)
const selected = ref(new Set())
// 与桌面 useLineSelection 一致：配件行被单独移除或清空后，丢掉已不存在的勾选
watch(() => [...e.accessoryItems], (rows) => {
  const live = new Set(rows)
  if ([...selected.value].some((row) => !live.has(row))) selected.value = new Set([...selected.value].filter((row) => live.has(row)))
  if (!rows.length) selecting.value = false
})
function toggle(row) {
  const next = new Set(selected.value)
  next.has(row) ? next.delete(row) : next.add(row)
  selected.value = next
}
function toggleAll() {
  selected.value = selected.value.size === e.accessoryItems.length ? new Set() : new Set(e.accessoryItems)
}
function exitSelect() {
  selecting.value = false
  selected.value = new Set()
}
async function removeSelected() {
  const rows = e.accessoryItems.filter((row) => selected.value.has(row))
  try {
    await confirmDanger('删除', `所选 ${rows.length} 行配件`, '删除后可重新添加，但本行录入内容会丢失。')
  } catch (error) {
    if (!isFeedbackCancelled(error)) throw error
    return
  }
  e.removeAccessories(rows)
  exitSelect()
}
async function clearAll() {
  try {
    await confirmDanger('清空', `全部 ${e.accessoryItems.length} 行配件`, '清空后可重新添加，但已录入内容会丢失。')
    e.removeAccessories([...e.accessoryItems])
  } catch (error) {
    if (!isFeedbackCancelled(error)) throw error
  }
}
</script>
