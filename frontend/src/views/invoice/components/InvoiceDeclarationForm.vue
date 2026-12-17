<template>
  <el-form label-position="top" :disabled="disabled" @submit.prevent>
    <div class="fields">
      <el-form-item class="wide" :label="selected.kind === '9610' ? '平台订单号' : '订单号'" :required="selected.kind === '9610'">
        <el-input v-model="form.order_no" maxlength="80" />
      </el-form-item>
      <el-form-item label="币种" :required="!selected.manual">
        <el-input :model-value="form.currency" readonly />
      </el-form-item>
      <el-form-item label="毛重 (kg)" :required="!selected.manual">
        <el-input v-model="form.weight_kg" inputmode="decimal" />
      </el-form-item>
    </div>
    <section v-for="(group, index) in groups" :key="index">
      <template v-if="index">
        <div class="line">
          <h3>商品 {{ index }}</h3>
          <GlassButton v-if="editable && form.items.length > 1" :disabled="disabled"
            @click="form.items.splice(index - 1, 1)">移除</GlassButton>
        </div>
        <div class="fields">
          <el-form-item class="wide" label="中文品名" :required="!selected.manual"><el-input v-model="group.name_cn">
            <template v-if="hsRows.has(group)" #append>
              <el-button :disabled="disabled" @click="hsRows.get(group).search(true)">查编码</el-button>
            </template>
          </el-input></el-form-item>
          <el-form-item class="wide" label="英文品名" :required="!selected.manual"><el-input v-model="group.description" /></el-form-item>
          <el-form-item class="wide" label="HS 编码" :required="!selected.manual"><el-input v-model.trim="group.hs_code" inputmode="numeric"
            :placeholder="hsRows.has(group) ? '输入至少 4 位，满 10 位自动查询' : ''">
            <template v-if="hsRows.has(group)" #append>
              <el-button :disabled="disabled" @click="hsRows.get(group).search()">查询</el-button>
            </template>
          </el-input></el-form-item>
          <el-form-item label="原产国代码" :required="!selected.manual"><el-input v-model="group.origin" placeholder="如 CN" /></el-form-item>
          <el-form-item label="数量" :required="!selected.manual"><el-input v-model="group.quantity" inputmode="numeric" /></el-form-item>
          <el-form-item class="wide" :label="'单价 ' + form.currency" :required="!selected.manual">
            <el-input v-model="group.unit_price" inputmode="decimal" />
          </el-form-item>
          <el-form-item class="wide" label="整行净重 (kg)" :required="!selected.manual">
            <el-input v-model="group.weight_kg" inputmode="decimal" />
          </el-form-item>
        </div>
        <InvoiceDeclarationHs v-if="hsRows.has(group)" :row="hsRows.get(group)" :item="group" :disabled="disabled" />
      </template>
      <div class="fields">
        <el-form-item v-for="field in selected.fields.filter(f => !!f.item === !!index && !(hsRows.has(group) && f.key === 'model'))" :key="field.key"
          class="wide" :label="field.label" :required="declarationRequired(field, selected, form)">
          <el-select-v2 v-if="field.options?.length > 50" v-model="group.extra[field.key]" :options="field.options"
            :aria-label="field.label" placeholder="搜索代码或名称" filterable clearable value-on-clear="" />
          <el-select v-else-if="field.options?.length" v-model="group.extra[field.key]" clearable value-on-clear="">
            <el-option v-for="option in field.options" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
          <el-input v-else v-model="group.extra[field.key]" />
          <small v-if="field.help">{{ field.help }}</small>
        </el-form-item>
      </div>
    </section>
    <GlassButton v-if="editable && form.items.length < 99" :disabled="disabled" @click="append">添加商品</GlassButton>
  </el-form>
</template>

<script setup>
import { computed } from 'vue'
import { declarationRequired } from '../composables/useInvoiceDeclaration'
import InvoiceDeclarationHs from './InvoiceDeclarationHs.vue'
const form = defineModel({ type: Object, required: true })
const props = defineProps({ selected: Object, hsRows: Map, editable: Boolean, disabled: Boolean })
const groups = computed(() => [form.value, ...form.value.items])
function append() {
  const extra = Object.fromEntries(props.selected.fields.filter(field => field.item).map(field => [field.key, field.default || '']))
  form.value.items.push({ name_cn: '', description: '', hs_code: '', origin: '', quantity: 1, unit_price: '', weight_kg: '', extra })
}
</script>

<style scoped>
.fields { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); column-gap: 14px; }
.wide { grid-column: span 2; }
.line { display: flex; justify-content: space-between; align-items: center; margin: 6px 0 12px; }
h3 { margin: 0; font: 700 15px var(--font-display); }
small { color: var(--text-secondary); line-height: 1.5; }
.el-form-item { min-width: 0; margin-bottom: 14px; }
@media (max-width: 640px) {
  .fields { grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 10px; }
  .el-form-item { --el-component-size: 44px; }
  .el-form-item :deep(input) { font-size: 16px; }
}
</style>
