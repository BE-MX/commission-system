<script setup>
import { computed, ref } from 'vue'
import { portalAdminApi } from '@/api/portal'
import { msgSuccessText } from '@/utils/feedback'
import { assignBody, gradeLabels, isAccessory } from './familyConfiguration.mjs'
const props = defineProps({ items: { type: Array, required: true }, families: { type: Array, required: true } })
const emit = defineEmits(['close', 'changed'])
const form = ref({ family_code: '', grade: 'super', option_values: [], clear: false, reason: '' }), saving = ref(false), error = ref('')
const selectedFamily = computed(() => props.families.find(family => family.code === form.value.family_code))
const previewItems = computed(() => props.items.slice(0, 10))
function resetOptions() {
  form.value.option_values = []
  error.value = ''
}
const units = [...new Set(props.items.map(item => item.sale_unit))]
async function save() {
  if (saving.value) return
  let body
  try { body = assignBody({ ...form.value, option_axes: selectedFamily.value?.option_axes, item_ids: props.items.map(item => item.id) }) } catch (e) { error.value = e.message; return }
  saving.value = true; error.value = ''
  try {
    const result = await portalAdminApi.assignCatalogFamily(body)
    msgSuccessText(`已处理 ${result.assigned} 个商品，影响 ${result.affected_customers} 个客户`); emit('changed'); emit('close')
  } catch (e) { error.value = e?.response?.data?.message || '归类失败，请刷新后重试。' }
  finally { saving.value = false }
}
</script>

<template>
  <el-dialog :model-value="true" :title="`归入产品族（${items.length} 个商品）`" width="640px" class="portal-assign-dialog" :close-on-click-modal="false" @update:model-value="v => { if (!v && !saving) emit('close') }">
    <el-alert title="商品会继承产品族的起订量、步长和无货阈值。类别、单位或规格不符时，整批不生效。" type="info" :closable="false" />
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <p class="units">所选商品销售单位：{{ units.join('、') }}</p>
    <ul class="selected-items" aria-label="所选商品名称和色号" tabindex="0">
      <li v-for="item in previewItems" :key="item.id">{{ item.display_name }} · {{ item.color_name }}</li>
    </ul>
    <el-form label-position="top" :disabled="saving">
      <el-form-item><el-checkbox v-model="form.clear">移出产品族（保留商品当前规则）</el-checkbox></el-form-item>
      <template v-if="!form.clear">
        <el-form-item label="产品族"><el-select v-model="form.family_code" placeholder="选择产品族" aria-label="产品族" @change="resetOptions"><el-option v-for="family in families" :key="family.code" :label="`${family.display_name}（${family.sale_unit || '按商品单位'}）`" :value="family.code" /></el-select></el-form-item>
        <template v-if="isAccessory(selectedFamily)">
          <el-form-item v-for="(axis, index) in selectedFamily.option_axes" :key="axis.label" :label="axis.label">
            <el-radio-group v-model="form.option_values[index]" :aria-label="axis.label">
              <el-radio v-for="value in axis.values" :key="value" :value="value">{{ value }}</el-radio>
            </el-radio-group>
          </el-form-item>
        </template>
        <el-form-item v-else label="工艺档"><el-radio-group v-model="form.grade"><el-radio v-for="(label, grade) in gradeLabels" :key="grade" :value="grade">{{ label }}</el-radio></el-radio-group></el-form-item>
      </template>
      <el-form-item label="操作原因"><el-input v-model="form.reason" maxlength="500" /></el-form-item>
    </el-form>
    <template #footer><GlassButton :disabled="saving" @click="emit('close')">取消</GlassButton><GlassButton v-permission="'portal_site:admin'" variant="primary" :disabled="saving" @click="save">确认</GlassButton></template>
  </el-dialog>
</template>

<style scoped>
.el-alert { margin-bottom: 12px; }
.units { color: var(--text-secondary); }
.selected-items { max-height: 10lh; line-height: 1.6; overflow: auto; overflow-wrap: anywhere; list-style: none; padding: 0; }
.el-select { width: 100%; }
.el-radio-group { display: flex; flex-wrap: wrap; }
</style>
<style>.portal-assign-dialog { max-width: calc(100vw - 24px); }</style>
