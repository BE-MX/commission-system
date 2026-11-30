<template>
  <section class="owner-aliases">
    <h3>业务员资料归属</h3>
    <p>按 AW 负责人显示名原文精确匹配。业务员只能查看归属于自己的资料；未映射的负责人资料不会开放给业务员。</p>
    <el-form label-position="top" :disabled="disabled" @submit.prevent="save">
      <div v-for="(row, index) in rows" :key="index" class="alias-row">
        <el-form-item label="AW 负责人显示名" required>
          <el-select v-model="row.name" filterable allow-create default-first-option :disabled="isPilot(row)" placeholder="选择已采集的负责人，或输入完整原文">
            <el-option v-if="row.name" :value="row.name" :label="row.name" />
            <el-option v-for="name in availableNames" :key="name" :value="name" :label="name" />
          </el-select>
        </el-form-item>
        <el-form-item label="方舟业务员" required>
          <el-select v-model="row.userId" filterable :disabled="isPilot(row)" placeholder="选择业务员">
            <el-option v-if="row.userId && !staff.some(user => user.id === row.userId)" :value="row.userId" :label="'原业务员（已停用或不再符合条件） · ' + row.userId" disabled />
            <el-option v-for="user in staff" :key="user.id" :value="user.id" :label="user.real_name ? user.real_name + ' · ' + user.username : user.username" />
          </el-select>
        </el-form-item>
        <GlassButton :disabled="disabled || isPilot(row)" variant="danger" @click="rows.splice(index, 1)">移除</GlassButton>
      </div>
      <p v-if="pilot.owner_alias">“{{ pilot.owner_alias }}”用于独立试点，须在店铺配置中调整。</p>
      <el-alert v-if="validation" :title="validation" type="warning" :closable="false" />
      <div class="alias-actions">
        <GlassButton :disabled="disabled" @click="rows.push({ name: '', userId: null })">添加负责人映射</GlassButton>
        <GlassButton native-type="submit" variant="primary" :disabled="disabled || !dirty || !!validation" :loading="saving">保存资料归属</GlassButton>
      </div>
    </el-form>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { aliasRows, validateAliases } from './ownerAliases'
const props = defineProps({ pilot: { type: Object, required: true }, disabled: Boolean, saving: Boolean })
const emit = defineEmits(['save'])
const rows = ref([])
watch(() => props.pilot, value => { rows.value = aliasRows(value.source?.owner_aliases) }, { immediate: true })
const staff = computed(() => props.pilot.staff || [])
const availableNames = computed(() => (props.pilot.owner_names || []).filter(name => !rows.value.some(row => row.name === name)))
const validation = computed(() => validateAliases(rows.value, props.pilot))
const dirty = computed(() => JSON.stringify(rows.value) !== JSON.stringify(aliasRows(props.pilot.source?.owner_aliases)))
function isPilot(row) { return !!props.pilot.owner_alias && row.name === props.pilot.owner_alias }
function save() {
  if (!props.disabled && dirty.value && !validation.value) emit('save', Object.fromEntries(rows.value.map(row => [row.name, row.userId])))
}
</script>

<style scoped>
.owner-aliases { margin-top: 24px; border-top: 1px solid var(--border-color); padding-top: 16px; }
h3 { font-size: 15px; margin: 0 0 8px; }
p { color: var(--text-secondary); font-size: 13px; }
.alias-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto; gap: 12px; align-items: center; }
.el-select { width: 100%; }
.alias-actions { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 12px; }
@media (max-width: 640px) { .alias-row { grid-template-columns: minmax(0, 1fr); gap: 0; margin-bottom: 20px; } }
</style>
