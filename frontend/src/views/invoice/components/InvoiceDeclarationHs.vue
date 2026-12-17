<template>
  <div class="lookup">
    <div v-if="row.pending" role="status">正在查询 HS 编码…</div>
    <el-alert v-if="row.error" type="error" :title="row.error" :closable="false" />
    <div v-if="row.candidates.length" class="candidates">
      <button v-for="entry in row.candidates" :key="entry.hs_code" type="button" :disabled="disabled"
        @click="choose(entry)">{{ entry.hs_code }} · {{ entry.name_cn }}{{ entry.restricted ? '（受限）' : '' }}</button>
    </div>
    <template v-if="row.match">
      <strong>{{ row.match.name_cn }} · {{ units }}</strong>
      <el-alert v-if="row.match.restricted" type="error" title="该编码受限，无法提交申报。" :closable="false" />
      <template v-else-if="values.length > row.match.elements.length">
        <el-alert type="warning" title="草稿要素多于当前编码要求，请核对后移除多出的内容。" :closable="false" />
        <el-input v-model="item.extra.model" aria-label="原申报要素" />
      </template>
      <div v-else class="elements">
        <el-form-item v-for="(field, index) in row.match.elements" :key="field.key" :required="field.required" :label="field.label">
          <el-select v-if="field.options?.length" :model-value="values[index]" clearable value-on-clear=""
            @update:model-value="row.edit(index, $event)">
            <el-option v-for="option in field.options" :key="option.value" :value="String(option.value)" :label="option.label" />
          </el-select>
          <el-input v-else :model-value="row.invalid[index] ?? values[index]" @update:model-value="row.edit(index, $event)" />
        </el-form-item>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
const props = defineProps({ item: Object, row: Object, disabled: Boolean })
const values = computed(() => (props.item.extra.model || '').split('|'))
const units = computed(() => {
  const match = props.row.match
  return ['unit1', 'unit2'].filter(key => match[key]).map(key => [match[key], match[key + '_name']].join(' ')).join(' / ')
})
function choose(entry) {
  if (props.item.hs_code === entry.hs_code) props.row.search()
  else props.item.hs_code = entry.hs_code
}
</script>

<style scoped>
.lookup { display: grid; gap: 10px; margin-bottom: 14px; grid-template-columns: minmax(0, 1fr); }
.lookup:empty { display: none; }
.candidates { max-height: 220px; overflow-y: auto; }
.candidates button {
  display: block; width: 100%; text-align: left; cursor: pointer; min-height: 44px; font: inherit;
  background: var(--el-fill-color-light); border: 0; color: var(--text-primary); padding: 8px;
}
.candidates button:hover { background: var(--el-fill-color-dark); }
.elements { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.el-form-item { margin: 0; min-width: 0; }
@media (max-width: 640px) {
  .elements { grid-template-columns: minmax(0, 1fr); }
  .el-form-item { --el-component-size: 44px; }
}
</style>
