<template>
  <section v-if="!warehouse.count_frozen" class="lot-opening">
    <p>暂停可售库存出入库后，再盘点全仓实物。</p>
    <p v-if="error" role="alert" class="lot-feedback lot-feedback-error">{{ error }}</p>
    <button type="button" class="lot-primary" :disabled="busy" @click="freeze(true)">暂停出入库，开始盘点</button>
  </section>
  <form v-else class="lot-opening" @submit.prevent="submit">
    <label>盘点日期<input v-model="countedDate" type="date" required :disabled="busy || !!pendingIntent" /></label>
    <p>全仓盘点后，可粘贴表格四列「SKU ID、生产批次号、实盘数、仓位 ID」。批次号留空时按盘点日期生成。已有库存的 SKU 实盘为零时也要录入。</p>
    <details><summary>查看仓位 ID</summary><ul><li v-for="row in places" :key="row.id">{{ row.name }} · {{ row.id }}</li></ul></details>
    <label>盘点明细<textarea v-model="input" rows="5" :disabled="busy || !!pendingIntent" placeholder="每行用制表符或英文逗号分隔" /></label>
    <label class="lot-check"><input v-model="confirmed" type="checkbox" :disabled="busy || !!pendingIntent" />已完成全仓盘点并暂停出入库</label>
    <label class="lot-check"><input v-model="voidOldJobs" type="checkbox" :disabled="busy || !!pendingIntent" />作废尚未开始的旧货品标签任务</label>
    <p v-if="error" role="alert" class="lot-feedback lot-feedback-error">{{ error }}</p>
    <button type="button" class="lot-link" :disabled="busy || !!pendingIntent" @click="freeze(false)">结束盘点并恢复出入库</button>
    <button type="submit" class="lot-primary" :disabled="busy || !confirmed">{{ busy ? '正在核对…' : pendingIntent ? '重试上次提交' : '核对并启用批次管理' }}</button>
  </form>
</template>
<script setup>
import { ref } from 'vue'
import { lotInventory } from '@/api/lotInventory'
import { newRequestKey } from '@/utils/requestKey'
const props = defineProps({ warehouse: Object, places: Array })
const emit = defineEmits(['ready'])
const input = ref(''), confirmed = ref(false), voidOldJobs = ref(false), error = ref(''), busy = ref(false)
const countedDate = ref(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const pendingIntent = ref(null)
async function freeze(value) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await lotInventory.freezeForOpening({ warehouse_id: props.warehouse.id, expected_version: props.warehouse.version, freeze: value })
    emit('ready')
  } catch (cause) { error.value = cause.response?.data?.detail || cause.message }
  finally { busy.value = false }
}
async function submit() {
  busy.value = true
  error.value = ''
  try {
    const rows = input.value.trim().split(/\r?\n/).filter(Boolean).map((line, index) => {
      const fields = line.split(/[,\t]/).map(field => field.trim())
      if (fields.length !== 4 || !/^\d+$/.test(fields[0]) || !/^\d+$/.test(fields[2]) || !/^\d+$/.test(fields[3])) {
        throw new Error(`第 ${index + 1} 行格式不正确，请核对 SKU ID、数量和仓位 ID`)
      }
      return { sku_id: Number(fields[0]), batch_no: fields[1] || null, quantity: Number(fields[2]), place_id: Number(fields[3]) }
    })
    pendingIntent.value ||= { rows, counted_date: countedDate.value, warehouse_id: props.warehouse.id, expected_version: props.warehouse.version,
      request_key: newRequestKey(), void_queued_legacy_jobs: voidOldJobs.value }
    await lotInventory.cutover(pendingIntent.value)
    emit('ready')
  } catch (cause) {
    const status = cause.response?.status
    if (!cause.isAxiosError || (status >= 400 && status < 500)) pendingIntent.value = null
    error.value = pendingIntent.value ? '上次开通结果未确认，请重试上次提交' : (cause.response?.data?.detail || cause.message)
  } finally { busy.value = false }
}
</script>
